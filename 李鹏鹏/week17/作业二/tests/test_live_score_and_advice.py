"""Self-checks for during-call scoring and the post-interview advice agent."""
import threading
import time
import unittest
from types import SimpleNamespace

from agent.base.llm_client import LLMClient
from agent.interview_advisor import InterviewAdvice, InterviewAdvisor
from agent.live_interview_evaluator import LiveInterviewEvaluator
from models import (
    DuplexSessionConfig,
    InterviewDimensionScore,
    InterviewEvaluationReport,
    InterviewQuestionResult,
    InterviewTranscriptEntry,
    JEVRawAnswer,
    JEVResponse,
    SessionEvent,
)
from service.report import attach_advice


class FakeJEVClient:
    """Stand-in for JEVClient returning one fixed five-level score per question."""

    def __init__(self, level=3):
        self.level = level
        self.calls = []

    def request(self, *, state, questions, api_key):
        self.calls.append(questions)
        answers = {
            key: JEVRawAnswer(type="score", score=self.level, confidence=0.9)
            for key in questions
        }
        return JEVResponse(answers=answers, request_id="req-1", latency_ms=12, model="fake-jev"), ""


class FakeArchive:
    def __init__(self):
        self.records = []

    def append_jsonl(self, name, value):
        self.records.append((name, value))


class FakeLLM(LLMClient):
    def __init__(self, advice):
        super().__init__(model="fake", api_key="fake")
        self.advice = advice
        self.calls = []

    def run_structured(self, *, name, instructions, output_type, prompt="", input_content=None):
        self.calls.append(instructions)
        return output_type(**self.advice)


def make_evaluator(client, snapshot, interval=60.0, api_key="k", closed=None):
    events = []
    archive = FakeArchive()
    evaluator = LiveInterviewEvaluator(
        archive=archive,
        config=DuplexSessionConfig(
            api_key="k",
            archive_id="a" * 32,
            topic="需要 Redis 经验",
            resume="三年后端",
            evaluation_criteria="岗位匹配度",
        ),
        snapshot=lambda: list(snapshot),
        # 复现会话 emit 的真实构造，防止事件体与信封字段（如 ts）同名冲突。
        emit=lambda event_type, payload: events.append(SessionEvent(type=event_type, ts=time.time(), **payload)),
        closed=closed or threading.Event(),
        interval=interval,
        client=client,
        api_key=api_key,
    )
    return evaluator, archive, events


class LiveScoreTests(unittest.TestCase):
    def test_scores_dimensions_once_per_new_transcript(self):
        snapshot = [
            {"role": "assistant", "text": "请介绍一下自己"},
            {"role": "user", "text": "我做过缓存设计"},
        ]
        client = FakeJEVClient()
        evaluator, archive, events = make_evaluator(client, snapshot)

        evaluator.score_once()

        self.assertEqual(len(client.calls), 1)
        self.assertEqual(
            set(client.calls[0]),
            {"overall", "job_match", "professional_skill", "evidence", "structure", "communication"},
        )
        self.assertEqual(len(archive.records), 1)
        name, record = archive.records[0]
        self.assertEqual(name, "live_evaluations.jsonl")
        self.assertEqual(record.evaluation["overall"], 75.0)
        self.assertEqual(len(record.evaluation["dimensions"]), 5)
        self.assertEqual(events[0].type, "local.live_score")
        self.assertEqual(events[0].overall, 75.0)

        # 同一段转写不重复计分。
        evaluator.score_once()
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(archive.records), 1)

    def test_skips_before_candidate_speaks(self):
        client = FakeJEVClient()
        evaluator, archive, events = make_evaluator(client, [{"role": "assistant", "text": "你好"}])

        evaluator.score_once()

        self.assertEqual(client.calls, [])
        self.assertEqual(archive.records, [])
        self.assertEqual(events, [])

    def test_start_is_disabled_without_api_key(self):
        evaluator, _, _ = make_evaluator(FakeJEVClient(), [], api_key="")

        self.assertFalse(evaluator.start())

    def test_loop_scores_until_session_closes(self):
        snapshot = [{"role": "user", "text": "我做过缓存"}]
        client = FakeJEVClient()
        closed = threading.Event()
        evaluator, _, _ = make_evaluator(client, snapshot, interval=0.01, closed=closed)

        self.assertTrue(evaluator.start())
        time.sleep(0.05)
        snapshot.append({"role": "user", "text": "再补充一点证据"})
        deadline = time.time() + 2
        while len(client.calls) < 2 and time.time() < deadline:
            time.sleep(0.01)
        self.assertGreaterEqual(len(client.calls), 2)

        closed.set()
        time.sleep(0.05)
        calls_at_close = len(client.calls)
        snapshot.append({"role": "user", "text": "结束后不应再计分"})
        time.sleep(0.1)
        self.assertEqual(len(client.calls), calls_at_close)


class AdviceTests(unittest.TestCase):
    def test_advice_prompt_carries_transcript_and_scores(self):
        llm = FakeLLM({
            "summary": "总体扎实",
            "strengths": ["项目证据具体"],
            "improvements": ["补充量化结果"],
            "recommendation": "继续练习系统设计题",
        })
        report = InterviewEvaluationReport(
            overall_score=72.5,
            dimension_scores=[InterviewDimensionScore(dimension="专业能力", score=70)],
            question_results=[InterviewQuestionResult(question="讲讲缓存设计", status="answered", score=70)],
        )

        advice = InterviewAdvisor(llm_client=llm).advise(
            job_description="需要 Redis 经验",
            resume="三年后端",
            transcript=[InterviewTranscriptEntry(role="user", text="我用 Redis 做热点缓存")],
            report=report,
        )

        self.assertEqual(advice.improvements, ["补充量化结果"])
        self.assertIn("我用 Redis 做热点缓存", llm.calls[0])
        self.assertIn("72.5", llm.calls[0])

    def test_advice_merge_keeps_jev_scores(self):
        report = InterviewEvaluationReport(overall_score=72.5)
        advice = InterviewAdvice(
            summary="总体扎实",
            strengths=["项目证据具体"],
            improvements=["补充量化结果"],
            recommendation="继续练习系统设计题",
        )

        merged = attach_advice(
            report,
            advisor=SimpleNamespace(advise=lambda **_: advice),
            job_description="",
            resume="",
            transcript=[],
        )

        self.assertEqual(merged.summary, "总体扎实")
        self.assertEqual(merged.improvements, ["补充量化结果"])
        self.assertEqual(merged.overall_score, 72.5)
        self.assertIsNone(merged.advice_error)

    def test_advice_failure_keeps_report(self):
        def boom(**_):
            raise RuntimeError("llm down")

        report = InterviewEvaluationReport(overall_score=72.5)
        merged = attach_advice(
            report,
            advisor=SimpleNamespace(advise=boom),
            job_description="",
            resume="",
            transcript=[],
        )

        self.assertEqual(merged.overall_score, 72.5)
        self.assertIn("llm down", merged.advice_error or "")


if __name__ == "__main__":
    unittest.main()
