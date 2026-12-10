import json
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from time import monotonic, sleep
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from models import InterviewEvaluationReport, InterviewTranscriptEntry, JEVResponse
from router.app import create_app
from service.session import STATE
from storage.archive import SessionArchive


TRANSCRIPT = [
    InterviewTranscriptEntry(role="assistant", text="说说你的个人贡献。"),
    InterviewTranscriptEntry(role="user", text="我们把缓存命中率提高到了 90%。", ts="2026-12-10T00:01:00+00:00"),
]
SUGGESTION = {
    "title": "补充个人贡献",
    "transcript_turn": 2,
    "observation": "给了团队指标，个人职责还不清楚。",
    "practice": "用两句话分别说自己做了哪项改动，以及怎样测出 90%。",
}


class InterviewAdviceTests(unittest.TestCase):
    def test_agent_uses_candidate_evidence_from_transcript(self):
        from agent.post_interview_advice import PostInterviewAdviceAgent

        llm = Mock()
        llm.run_structured.return_value = {"items": [SUGGESTION]}
        result = PostInterviewAdviceAgent(llm_client=llm).generate(
            job_description="后端工程师", transcript=TRANSCRIPT,
            report=InterviewEvaluationReport(overall_score=78),
        )

        prompt_data = json.loads(llm.run_structured.call_args.kwargs["prompt"])
        self.assertEqual(prompt_data["job_description"], "后端工程师")
        self.assertEqual(prompt_data["evaluation"]["overall_score"], 78)
        self.assertEqual(result.status, "generated")
        self.assertEqual(result.items[0].evidence, TRANSCRIPT[1].text)
        self.assertEqual(result.items[0].evidence_at, TRANSCRIPT[1].ts)

    def test_agent_rejects_evidence_that_points_to_the_interviewer(self):
        from agent.post_interview_advice import PostInterviewAdviceAgent

        llm = Mock()
        llm.run_structured.return_value = {"items": [{**SUGGESTION, "transcript_turn": 1}]}
        agent = PostInterviewAdviceAgent(llm_client=llm)
        with self.assertRaises(ValueError):
            agent.generate(job_description="", transcript=TRANSCRIPT, report=InterviewEvaluationReport())

    def test_agent_rejects_an_invented_quote_even_with_valid_turn_id(self):
        from agent.post_interview_advice import PostInterviewAdviceAgent

        llm = Mock()
        llm.run_structured.return_value = {"items": [{**SUGGESTION, "observation": "你说过“我管理百人团队”。"}]}
        with self.assertRaises(ValueError):
            PostInterviewAdviceAgent(llm_client=llm).generate(
                job_description="", transcript=TRANSCRIPT, report=InterviewEvaluationReport(),
            )

    def test_api_retries_advice_without_scoring_again_and_exports_both_sections(self):
        with (
            tempfile.TemporaryDirectory(prefix=".voice-test-", dir=Path(__file__).absolute().parent) as temp,
            patch("storage.archive.ARCHIVE_ROOT", Path(temp)),
        ):
            archive = SessionArchive.create(metadata={"status": "completed"})
            archive.write_json("report.json", InterviewEvaluationReport(overall_score=81))
            archive.write_transcript(TRANSCRIPT)
            archive.append_jsonl("minute_scores.jsonl", {
                "elapsed_seconds": 60, "status": "scored", "overall_score": 75,
            })
            with (
                patch("service.evaluation.openai_env", return_value=("test-key", "", "test-model")),
                patch("service.evaluation.PostInterviewEvaluator") as final_evaluator,
                patch("agent.base.llm_client.LLMClient.run_structured",
                      side_effect=[TimeoutError(), {"items": [SUGGESTION]}]) as llm,
                TestClient(create_app()) as client,
            ):
                payload = {"session_id": archive.id}
                first_response = client.post("/api/extract", json=payload)
                cached_response = client.post("/api/extract", json=payload)
                retried = client.post("/api/extract", json={**payload, "retry_advice": True})
                final_evaluator.assert_not_called()
                self.assertEqual(llm.call_count, 2)

            self.assertEqual(first_response.status_code, 200)
            self.assertEqual(first_response.json()["answers"]["advice"]["status"], "unavailable")
            self.assertEqual(cached_response.json()["answers"]["advice"]["status"], "unavailable")
            self.assertEqual(retried.status_code, 200)
            answers = retried.json()["answers"]
            self.assertEqual(answers["overall_score"], 81)
            self.assertEqual(answers["minute_scores"][0]["overall_score"], 75)
            self.assertEqual(answers["advice"]["items"][0]["evidence"], TRANSCRIPT[1].text)
            markdown = (archive.path / "summary.md").read_text(encoding="utf-8")
            self.assertIn("面试期间评分", markdown)
            self.assertIn("补充个人贡献", markdown)

    def test_voice_session_archives_minutes_then_builds_report_and_advice(self):
        upstream_events = Queue()
        upstream_events.put({"type": "session.created"})
        upstream_events.put({"type": "response.output_text.done", "text": TRANSCRIPT[0].text})
        upstream_events.put({"type": "conversation.item.input_audio_transcription.completed", "text": TRANSCRIPT[1].text})
        voice = Mock()
        voice.response_header.return_value = ""
        voice.session_create_event.return_value = {"type": "session.create"}
        voice.receive_event.side_effect = lambda: upstream_events.get(timeout=4)
        voice.close_session.side_effect = lambda: upstream_events.put({"type": "session.closed"})

        jev_calls = []

        def jev_response(_client, *, state, questions, api_key):
            jev_calls.append((state, list(questions)))
            answers = {
                key: {"type": "choice", "choice": "answered"} if question.type == "choice"
                else {"type": "score", "score": 3.0}
                for key, question in questions.items()
            }
            return JEVResponse(answers=answers), ""

        with (
            tempfile.TemporaryDirectory(prefix=".voice-test-", dir=Path(__file__).absolute().parent) as temp,
            patch("storage.archive.ARCHIVE_ROOT", Path(temp)),
            patch("router.app.ENV", {}),
            patch("agent.realtime_interviewer.DoubaoSeeduplexClient", return_value=voice),
            patch("agent.live_interview_scoring.SCORE_INTERVAL_SECONDS", 1),
            patch("agent.realtime_interviewer.jev_api_key", return_value="test-key"),
            patch("service.evaluation.jev_api_key", return_value="test-key"),
            patch("service.evaluation.openai_env", return_value=("test-key", "", "test-model")),
            patch("agent.base.jev_client.JEVClient.request", autospec=True, side_effect=jev_response),
            patch("agent.base.llm_client.LLMClient.run_structured", return_value={"items": [SUGGESTION]}),
            TestClient(create_app()) as client,
        ):
            opened = client.post("/api/session", json={
                "api_key": "test-key", "topic": "后端面试", "questions": [TRANSCRIPT[0].text],
            })
            self.assertEqual(opened.status_code, 200)
            session_id = opened.json()["session_id"]
            session = STATE.get(session_id)
            archive = SessionArchive(session_id)
            try:
                deadline = monotonic() + 3
                while not archive.read_jsonl("minute_scores.jsonl") and monotonic() < deadline:
                    sleep(0.01)
                self.assertEqual(archive.read_jsonl("minute_scores.jsonl")[0]["overall_score"], 75)
            finally:
                client.post("/api/close", json={"session_id": session_id})
                session.thread.join(timeout=2)
            self.assertFalse(session.thread.is_alive())
            history = client.get(f"/api/history/{session_id}").json()
            self.assertIsNone(history["report"])
            self.assertEqual(history["minute_scores"][0]["overall_score"], 75)
            reply = client.post("/api/extract", json={"session_id": session_id})
            self.assertEqual(reply.status_code, 200)

        answers = reply.json()["answers"]
        self.assertEqual(len(jev_calls), 3)
        self.assertEqual(len(jev_calls[0][1]), 5)
        self.assertEqual([turn.text for turn in jev_calls[0][0].transcript], [turn.text for turn in TRANSCRIPT])
        self.assertEqual(answers["overall_score"], 75)
        self.assertEqual(answers["minute_scores"][0]["overall_score"], 75)
        self.assertEqual(answers["advice"]["items"][0]["evidence"], TRANSCRIPT[1].text)


if __name__ == "__main__":
    unittest.main()
