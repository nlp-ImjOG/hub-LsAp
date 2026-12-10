import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from models import DuplexSessionConfig, JEVInterviewState, JEVResponse


class MinuteScoringTests(unittest.TestCase):
    def test_fixed_checkpoints_score_cumulative_answers_and_skip_unchanged_input(self):
        from agent.live_interview_scoring import MinuteScoreRecorder, record_minute_scores

        first = {"role": "user", "text": "我负责缓存设计"}
        next_answer = {"role": "user", "text": "命中率从 70% 提高到 90%"}
        snapshot = Mock(side_effect=[[], [first], [first], [first, next_answer]])
        close_event = Mock()
        close_event.wait.side_effect = [False, False, False, False, True]
        rows = []
        client = Mock()
        keys = ("job_match", "professional_skill", "evidence", "structure", "communication")
        client.request.return_value = (JEVResponse(answers={
            key: {"type": "score", "score": 3.0} for key in keys
        }), "")

        with patch("agent.live_interview_scoring.monotonic", return_value=100):
            record_minute_scores(started_at=100, closed=close_event, snapshot=snapshot,
                                 recorder=MinuteScoreRecorder(rows.append), state=JEVInterviewState(job_description="后端开发"),
                                 client=client, api_key="test-key")

        self.assertEqual([call.args[0] for call in snapshot.call_args_list], [160, 220, 280, 340])
        self.assertEqual([row.elapsed_seconds for row in rows], [60, 120, 180, 240])
        self.assertEqual([row.status for row in rows], ["no_new_answer", "scored", "no_new_answer", "scored"])
        self.assertEqual([row.overall_score for row in rows], [None, 75.0, None, 75.0])
        sent = [call.kwargs for call in client.request.call_args_list]
        self.assertEqual(len(sent), 2)
        self.assertEqual(set(sent[0]["questions"]), set(keys))
        self.assertEqual([row.text for row in sent[1]["state"].transcript], [first["text"], next_answer["text"]])

    def test_failed_checkpoint_is_archived_and_later_checkpoint_can_score(self):
        from agent.live_interview_scoring import MinuteScoreRecorder, record_minute_scores

        snapshots = [[{"role": "user", "text": "第一条"}],
                     [{"role": "user", "text": "第一条"}, {"role": "user", "text": "第二条"}]]
        client = Mock()
        client.request.side_effect = [TimeoutError(), (JEVResponse(answers={
            "evidence": {"type": "score", "score": 0.0},
        }), "")]
        closed = Mock()
        closed.wait.side_effect = [False, False, True]
        rows = []
        record_minute_scores(started_at=0, closed=closed, snapshot=Mock(side_effect=snapshots),
                             recorder=MinuteScoreRecorder(rows.append), state=JEVInterviewState(),
                             client=client, api_key="test-key")

        self.assertEqual([row.status for row in rows], ["unavailable", "partial"])
        self.assertIsNone(rows[0].overall_score)
        self.assertIsNone(rows[1].overall_score)
        self.assertEqual(rows[1].dimension_scores[0].score, 0.0)

    def test_hangup_marks_started_checkpoint_and_ignores_late_result(self):
        from agent.live_interview_scoring import MinuteScoreRecorder
        from models import InterviewMinuteScore

        rows = []
        recorder = MinuteScoreRecorder(rows.append)
        self.assertTrue(recorder.begin(60))
        recorder.finish()
        recorder.finish()
        recorder.publish(InterviewMinuteScore(elapsed_seconds=60, status="scored", overall_score=75))
        self.assertFalse(recorder.begin(120))
        self.assertEqual([(row.elapsed_seconds, row.status) for row in rows], [(60, "interrupted")])

    def test_live_session_uses_only_transcript_completed_by_the_checkpoint(self):
        from agent.realtime_interviewer import RealtimeInterviewerAgent

        archive = Mock()
        archive.id = "sample"
        session = RealtimeInterviewerAgent(DuplexSessionConfig(api_key="test-key"), archive=archive)
        with patch("agent.realtime_interviewer.time.monotonic", side_effect=[158, 163]):
            session._record_transcript("assistant", "你负责什么？")
            session._record_transcript("user", "我负责缓存设计")

        self.assertEqual([entry["text"] for entry in session.transcript_snapshot(160)], ["你负责什么？"])
        self.assertEqual(len(session.transcript_snapshot()), 2)

    def test_report_reads_minute_scores_and_updates_cached_report(self):
        from service.evaluation import evaluate_interview

        from models import EvaluateInterviewRequest, InterviewEvaluationReport

        report = InterviewEvaluationReport(overall_score=82.0)
        archive = Mock()
        archive.exclusive.return_value = nullcontext()
        archive.read_json.side_effect = lambda name, *args, **kwargs: {
            "report.json": report, "transcript.json": [],
        }.get(name)
        archive.read_jsonl.return_value = [{"elapsed_seconds": 60, "status": "scored", "overall_score": 75.0}]
        archive.id = "sample"
        archive.read_text.return_value = ""
        with patch("service.evaluation.SessionArchive", return_value=archive):
            response = evaluate_interview(EvaluateInterviewRequest(session_id="sample"))

        self.assertEqual(response.answers.overall_score, 82.0)
        self.assertEqual(response.answers.minute_scores[0].overall_score, 75.0)
        self.assertTrue(any(call.args[0] == "report.json" for call in archive.write_json.call_args_list))
        self.assertIn("面试期间评分", archive.write_text.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
