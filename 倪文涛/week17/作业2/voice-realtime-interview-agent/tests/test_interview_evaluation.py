"""Run with: conda run -n badou_env3.12 python -m unittest discover -s tests -v

Synthetic data only; all provider calls are replaced with deterministic fakes.
"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent.interview_advice import InterviewAdviceAgent
from agent.post_interview_evaluator import PostInterviewEvaluator
from agent.post_interview_scoring import DIMENSION_LABELS
from models import (
    ArchivedSessionConfig, DuplexSessionConfig, EvaluateInterviewRequest, InterviewAdvice,
    InterviewEvaluationReport, InterviewQuestion, JEVInterviewState, JEVResponse, JEVResult,
)
from service import evaluation
from service.live_evaluation import LiveEvaluation
from storage.archive import SessionArchive


TRANSCRIPT = [
    {"role": "assistant", "text": "请说明你怎样优化接口性能。", "ts": "2026-12-10T00:00:00Z"},
    {"role": "user", "text": "我先定位慢查询，再增加索引并用压测验证。", "ts": "2026-12-10T00:00:20Z"},
]
QUESTIONS = [InterviewQuestion(question="怎样优化接口性能？", category="technical", focus="性能优化", expected_points=["验证方法"])]
ADVICE = InterviewAdvice(
    summary="可以补充优化前后的真实指标。", strengths=[],
    improvements=[{"title": "补充验证指标", "observation": "回答提到了压测，但没有提供指标。", "action": "补充真实基线和测试结果。",
                   "evidence": [{"turn_id": 2, "quote": "用压测验证"}]}],
    question_advice=[], exercises=["用两分钟复述优化过程并说明真实指标。"],
)


def scored_result():
    return JEVResult(available=True, scores={key: {"score": 75} for key in [*DIMENSION_LABELS, "overall", "q1"]},
                     answer_statuses={"q1": {"status": "answered"}})


def wait_for(predicate):
    deadline = time.monotonic() + 3
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("background job did not finish")
        time.sleep(0.01)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root_patch = patch("storage.archive.ARCHIVE_ROOT", Path(self.temp.name))
        self.root_patch.start()
        self.archive = SessionArchive.create(metadata={"status": "completed"})
        self.archive.write_json("session_config.json", ArchivedSessionConfig(questions=QUESTIONS))
        self.archive.write_transcript(TRANSCRIPT)
        self.key_patch = patch("service.evaluation.openai_env", return_value=("test-key", "", "test-model"))
        self.key_patch.start()

    def tearDown(self):
        wait_for(lambda: self.archive.id not in evaluation._jobs)
        self.key_patch.stop()
        self.root_patch.stop()
        self.temp.cleanup()

    def request(self, retry=None):
        return evaluation.evaluate_interview(EvaluateInterviewRequest(session_id=self.archive.id, retry=retry))

    def finished(self):
        wait_for(lambda: self.archive.id not in evaluation._jobs)
        return self.request()

    def session(self):
        established = threading.Event()
        established.set()
        return SimpleNamespace(id=self.archive.id, archive=self.archive, closed=threading.Event(),
                               established=established, established_at=0,
                               config=DuplexSessionConfig(api_key="test", questions=QUESTIONS),
                               transcript_snapshot=Mock(return_value=TRANSCRIPT.copy()), emit=Mock())

    def test_background_dedup_and_early_score_without_archive_lock(self):
        entered, release = threading.Event(), threading.Event()
        def advice(**_):
            entered.set()
            self.assertTrue(release.wait(2))
            return ADVICE
        with patch.object(evaluation.PostInterviewEvaluator, "evaluate", return_value=scored_result()) as score, \
             patch.object(evaluation.InterviewAdviceAgent, "generate_advice", side_effect=advice) as coach:
            try:
                self.assertEqual(self.request().status, "running")
                self.assertTrue(entered.wait(2))
                for _ in range(3):
                    result = self.request()
                    self.assertEqual(result.answers.overall_score, 75)
                    self.assertEqual(result.answers.advice_status, "running")
                self.assertTrue(self.archive._lock.acquire(blocking=False))
                self.archive._lock.release()
                self.assertEqual(score.call_count, 1)
            finally:
                release.set()
            self.assertEqual(self.finished().answers.advice, ADVICE)
            self.assertEqual(coach.call_count, 1)
            self.assertEqual(score.call_count, 1)
            self.request()
            self.assertEqual(coach.call_count, 1)
            summary = self.archive.read_text("summary.md")
            self.assertIn("补充验证指标", summary)
            self.assertIn("转写 #2", summary)

    def test_advice_failure_and_retry_never_repeat_score(self):
        with patch.object(evaluation.PostInterviewEvaluator, "evaluate", return_value=scored_result()) as score, \
             patch.object(evaluation.InterviewAdviceAgent, "generate_advice", side_effect=[RuntimeError("secret must not persist"), ADVICE]) as coach:
            self.request()
            report = self.finished().answers
            self.assertEqual(report.advice_status, "failed")
            self.assertEqual(report.overall_score, 75)
            self.assertNotIn("secret", self.archive.read_text("report.json"))
            self.request()
            self.assertEqual(coach.call_count, 1)
            self.request("advice")
            self.assertEqual(self.finished().answers.advice_status, "completed")
            self.assertEqual(score.call_count, 1)
            self.assertEqual(coach.call_count, 2)

    def test_score_failure_does_not_block_advice_and_retries_independently(self):
        with patch.object(evaluation.PostInterviewEvaluator, "evaluate", side_effect=[JEVResult(available=False, error="test outage"), scored_result()]) as score, \
             patch.object(evaluation.InterviewAdviceAgent, "generate_advice", return_value=ADVICE) as coach:
            self.request()
            report = self.finished().answers
            self.assertIsNone(report.overall_score)
            self.assertEqual(report.advice_status, "completed")
            self.assertEqual(score.call_count, 1)
            self.request("score")
            self.assertEqual(self.finished().answers.overall_score, 75)
            self.assertEqual(score.call_count, 2)
            # Updated final evidence requires fresh advice, rather than stale advice.
            self.assertEqual(coach.call_count, 2)

    def test_no_candidate_answer_does_not_call_models(self):
        self.archive.write_transcript(TRANSCRIPT[:1])
        with patch.object(evaluation.PostInterviewEvaluator, "evaluate") as score, \
             patch.object(evaluation.InterviewAdviceAgent, "generate_advice") as coach:
            self.request()
            report = self.finished().answers
            self.assertIsNone(report.overall_score)
            self.assertEqual(report.advice_status, "unavailable")
            score.assert_not_called()
            coach.assert_not_called()

    def test_session_finish_starts_report_without_browser(self):
        from service.session import SessionState
        registry = SessionState()
        session = self.session()
        registry.sessions[session.id] = session
        with patch("service.session.threading.Timer"), \
             patch.object(evaluation.PostInterviewEvaluator, "evaluate", return_value=scored_result()) as score, \
             patch.object(evaluation.InterviewAdviceAgent, "generate_advice", return_value=ADVICE):
            registry._mark_finished(session)
            wait_for(lambda: session.id not in evaluation._jobs)
            report = self.archive.read_json("report.json", model_type=InterviewEvaluationReport)
            self.assertEqual(report.advice_status, "completed")
            self.assertEqual(score.call_count, 1)
            self.assertNotIn(session.id, registry.sessions)

    def test_live_cumulative_snapshot_skip_and_close_discard(self):
        session = self.session()
        worker = LiveEvaluation(session)
        with patch("service.live_evaluation.PostInterviewEvaluator.evaluate", return_value=scored_result()) as score:
            worker.evaluate_tick(60)
            worker.evaluate_tick(120)
            self.assertEqual(score.call_count, 1)
            session.transcript_snapshot.return_value = TRANSCRIPT + [{"role": "user", "text": "补充上一分钟回答：我还对比了吞吐量。"}]
            worker.evaluate_tick(180)
            self.assertEqual(len(score.call_args.kwargs["state"].transcript), 3)
            self.assertEqual(score.call_args.kwargs["state"].phase, "live")
            records = self.archive.read_jsonl("live_evaluations.jsonl")
            self.assertEqual([r["status"] for r in records], ["completed", "skipped", "completed"])
            def close_during_request(**_):
                session.closed.set()
                return scored_result()
            score.side_effect = close_during_request
            session.transcript_snapshot.return_value += [{"role": "user", "text": "再补充"}]
            worker.evaluate_tick(240)
            self.assertEqual(len(self.archive.read_jsonl("live_evaluations.jsonl")), 3)
            self.assertFalse((self.archive.path / "report.json").exists())

    def test_slow_live_requests_keep_fixed_deadlines_and_skip_overlap(self):
        session = self.session()
        clock = [0.0]
        class StopAtFourMinutes:
            def is_set(self):
                return clock[0] >= 240
            def wait(self, timeout):
                clock[0] += timeout
                return self.is_set()
        session.closed = StopAtFourMinutes()
        worker = LiveEvaluation(session)
        def slow_tick(_elapsed):
            if clock[0] == 60:
                clock[0] += 75
        with patch("service.live_evaluation.time.monotonic", side_effect=lambda: clock[0]), \
             patch.object(worker, "evaluate_tick", side_effect=slow_tick) as tick:
            worker.run()
        self.assertEqual([c.args[0] for c in tick.call_args_list], [60, 180])
        skipped = self.archive.read_jsonl("live_evaluations.jsonl")
        self.assertEqual(skipped[0]["elapsed_seconds"], 120)
        self.assertEqual(skipped[0]["status"], "skipped")

    def test_http_poll_history_and_summary(self):
        from fastapi.testclient import TestClient
        from router.app import create_app
        with patch("router.app.ENV", {}), \
             patch.object(evaluation.PostInterviewEvaluator, "evaluate", return_value=scored_result()), \
             patch.object(evaluation.InterviewAdviceAgent, "generate_advice", return_value=ADVICE), \
             TestClient(create_app()) as client:
            response = client.post("/api/extract", json={"session_id": self.archive.id})
            self.assertEqual(response.status_code, 200)
            self.finished()
            response = client.post("/voice-interview/api/extract", json={"session_id": self.archive.id})
            self.assertEqual(response.json()["answers"]["advice_status"], "completed")
            history = client.get(f"/api/history/{self.archive.id}").json()
            self.assertEqual(history["report"]["advice"]["summary"], ADVICE.summary)
            summary = client.get(f"/api/history/{self.archive.id}/file", params={"name": "summary.md"})
            self.assertIn("后续练习", summary.text)
            self.archive.update_metadata(status="active")
            self.assertEqual(client.post("/api/extract", json={"session_id": self.archive.id}).status_code, 400)


class EvaluationPolicyTest(unittest.TestCase):
    def test_unassessed_dimensions_remain_unavailable_not_zero(self):
        def request(**kwargs):
            return JEVResponse(answers={key: {"type": "choice", "choice": "insufficient_evidence"}
                                        for key in kwargs["questions"]}), ""
        client = Mock(model="fake", request=Mock(side_effect=request))
        result = PostInterviewEvaluator(client=client, api_key="fake").evaluate(
            state=JEVInterviewState(phase="live", transcript=TRANSCRIPT), questions=[])
        self.assertFalse(result.available)
        self.assertEqual(result.scores, {})
        self.assertFalse(result.partial)
        self.assertEqual(result.error, "")
        self.assertEqual(client.request.call_count, 1)

    def test_live_20_questions_batch_limit_and_evidence_gate(self):
        batches = []
        def request(**kwargs):
            questions = kwargs["questions"]
            batches.append(questions)
            answers = {}
            for key, definition in questions.items():
                if key.startswith("evidence_"):
                    answers[key] = {"type": "choice", "choice": "available" if key == "evidence_structure" else "insufficient_evidence"}
                elif definition.type == "choice":
                    answers[key] = {"type": "choice", "choice": "not_asked" if key == "q20" else "answered"}
                else:
                    answers[key] = {"type": "score", "score": 2.5}
            return JEVResponse(answers=answers), ""
        client = SimpleNamespace(request=request, model="fake")
        result = PostInterviewEvaluator(client=client, api_key="fake").evaluate(
            state=JEVInterviewState(phase="live", transcript=TRANSCRIPT), questions=QUESTIONS * 20)
        self.assertEqual(len(batches), 4)
        self.assertTrue(all(len(batch) <= 16 for batch in batches))
        self.assertEqual(result.scores["structure"].score, 62.5)
        self.assertNotIn("job_match", result.scores)
        self.assertNotIn("q20", result.scores)
        self.assertEqual(result.answer_statuses["q20"].status, "not_asked")
        self.assertFalse(result.partial)

    def test_close_during_status_prevents_more_requests(self):
        closed = threading.Event()
        def request(**_):
            closed.set()
            return JEVResponse(), ""
        client = Mock(model="fake", request=Mock(side_effect=request))
        result = PostInterviewEvaluator(client=client, api_key="fake").evaluate(
            state=JEVInterviewState(phase="live"), questions=QUESTIONS * 20, cancelled=closed.is_set)
        self.assertFalse(result.available)
        self.assertEqual(client.request.call_count, 1)

    def test_advice_rejects_fabricated_evidence_and_accepts_real_quotes(self):
        llm = Mock()
        llm.run_structured.return_value = ADVICE
        agent = InterviewAdviceAgent(llm_client=llm)
        args = dict(state=JEVInterviewState(transcript=TRANSCRIPT), questions=QUESTIONS, report=InterviewEvaluationReport())
        self.assertEqual(agent.generate_advice(**args), ADVICE)
        forged = ADVICE.model_copy(deep=True)
        forged.improvements[0].evidence[0].quote = "延迟降低了90%"
        llm.run_structured.return_value = forged
        with self.assertRaises(ValueError):
            agent.generate_advice(**args)


if __name__ == "__main__":
    unittest.main()
