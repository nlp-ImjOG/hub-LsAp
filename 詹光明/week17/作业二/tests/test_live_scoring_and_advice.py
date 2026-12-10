"""实时评分与面试建议的离线单元测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.live_interview_evaluator import LiveInterviewEvaluator  # noqa: E402
from agent.post_interview_advice import PostInterviewAdviceAgent  # noqa: E402
from agent.post_interview_scoring import (  # noqa: E402
    aggregate_dimension_scores,
    score_interview,
)
from models import (  # noqa: E402
    ArchivedSessionConfig,
    DuplexSessionConfig,
    InterviewAdvice,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewQuestion,
    InterviewQuestionAdvice,
    InterviewQuestionResult,
    InterviewTranscriptEntry,
    JEVInterviewQuestion,
    JEVNormalizedScore,
    JEVResponse,
    LiveEvaluationRecord,
)
from service.advice import attach_advice, generate_and_attach_advice  # noqa: E402
from service.summary import render_interview_summary  # noqa: E402

DIMENSION_KEYS = {
    "job_match",
    "professional_skill",
    "evidence",
    "structure",
    "communication",
}


class FakeJEVClient:
    def __init__(self, *, level: float = 2.0, error: str | None = None) -> None:
        self.level = level
        self.error = error
        self.calls = []

    def request(self, *, state, questions, api_key):
        self.calls.append({"state": state, "questions": questions, "api_key": api_key})
        if self.error:
            return None, self.error
        answers = {
            key: {
                "type": "score",
                "score": self.level,
                "confidence": 0.9,
                "probabilities": {},
            }
            for key, definition in questions.items()
            if definition.type == "score"
        }
        return (
            JEVResponse(
                answers=answers,
                model="decision-model",
                request_id="req-1",
                latency_ms=12.0,
            ),
            "",
        )


class FakeLLMClient:
    def __init__(self, *, advice=None, error: Exception | None = None) -> None:
        self.advice = advice
        self.error = error
        self.calls = []

    def run_structured(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.advice


def make_config() -> DuplexSessionConfig:
    return DuplexSessionConfig(
        api_key="speech-key",
        topic="岗位：后端工程师",
        resume="简历：三年 Python 经验",
        evaluation_criteria="岗位匹配度、专业能力、项目事实证据、回答结构、表达清晰度",
    )


def make_report() -> InterviewEvaluationReport:
    return InterviewEvaluationReport(
        overall_score=60.0,
        question_results=[
            InterviewQuestionResult(
                question="介绍一下你的项目",
                category="technical",
                status="answered",
                score=60.0,
            )
        ],
    )


def make_advice() -> InterviewAdvice:
    return InterviewAdvice(
        summary="整体表达清楚，但项目证据不够具体。",
        strengths=["能主动说明技术选型"],
        improvements=["补充项目结果数据", "按 STAR 组织回答"],
        practice_plan=["重写一个项目案例", "录一次模拟追问"],
        recommendation="下次回答先给结论，再补过程和结果。",
        question_advice=[
            InterviewQuestionAdvice(index=1, advice="补充你本人负责的部分和量化结果。")
        ],
    )


class LiveScoringTests(unittest.TestCase):
    def test_live_evaluation_requests_only_six_score_questions(self) -> None:
        client = FakeJEVClient(level=2.0)
        evaluator = LiveInterviewEvaluator(client=client, api_key="jev-key")

        result = evaluator.evaluate(
            config=make_config(),
            transcript=[InterviewTranscriptEntry(role="user", text="我负责了订单系统重构")],
        )

        self.assertTrue(result.available)
        self.assertEqual(result.overall_score, 50.0)
        self.assertEqual(result.model_overall_score, 50.0)
        self.assertEqual(len(result.dimension_scores), 5)

        sent_questions = client.calls[0]["questions"]
        self.assertEqual(set(sent_questions), {"overall"} | DIMENSION_KEYS)
        self.assertTrue(all(item.type == "score" for item in sent_questions.values()))

    def test_missing_api_key_does_not_call_jev(self) -> None:
        client = FakeJEVClient()
        evaluator = LiveInterviewEvaluator(client=client, api_key="")

        result = evaluator.evaluate(
            config=make_config(),
            transcript=[InterviewTranscriptEntry(role="user", text="回答")],
        )

        self.assertFalse(result.available)
        self.assertIn("未配置", result.error)
        self.assertEqual(client.calls, [])

    def test_jev_failure_returns_unavailable(self) -> None:
        client = FakeJEVClient(error="HTTP 500")
        evaluator = LiveInterviewEvaluator(client=client, api_key="jev-key")

        result = evaluator.evaluate(
            config=make_config(),
            transcript=[InterviewTranscriptEntry(role="user", text="回答")],
        )

        self.assertFalse(result.available)
        self.assertIn("HTTP 500", result.error)

    def test_aggregate_dimension_scores_renormalizes_missing_dimensions(self) -> None:
        scores = {
            "job_match": JEVNormalizedScore(score=80.0),
            "communication": JEVNormalizedScore(score=60.0),
        }
        self.assertEqual(aggregate_dimension_scores(scores), 70.0)
        self.assertIsNone(aggregate_dimension_scores({}))

    def test_score_interview_include_questions_false_skips_question_items(self) -> None:
        client = FakeJEVClient()
        result = score_interview(
            client=client,
            state={"transcript": []},
            questions=[
                # 实时评分不应使用逐题列表
                JEVInterviewQuestion(
                    index=1, question="Q1", focus="focus", expected_points=[]
                )
            ],
            statuses={},
            api_key="jev-key",
            include_questions=False,
        )

        sent_questions = client.calls[0]["questions"]
        self.assertEqual(set(sent_questions), {"overall"} | DIMENSION_KEYS)
        self.assertNotIn("q1", sent_questions)
        self.assertTrue(result.scores)


class AdviceTests(unittest.TestCase):
    def test_agent_returns_structured_advice(self) -> None:
        advice = make_advice()
        llm = FakeLLMClient(advice=advice)
        agent = PostInterviewAdviceAgent(llm_client=llm)

        result = agent.generate_advice(
            job_description="后端工程师",
            resume="三年 Python 经验",
            questions=[
                InterviewQuestion(
                    question="介绍一下你的项目",
                    category="technical",
                    focus="项目贡献",
                    expected_points=["个人职责", "结果"],
                )
            ],
            transcript=[InterviewTranscriptEntry(role="user", text="我负责订单系统")],
            report=make_report(),
        )

        self.assertIs(result, advice)
        self.assertEqual(len(llm.calls), 1)
        self.assertIn("介绍一下你的项目", llm.calls[0]["prompt"])

    def test_attach_advice_merges_fields_and_question_advice(self) -> None:
        report = make_report()
        updated = attach_advice(report, make_advice())

        self.assertTrue(updated.advice_available)
        self.assertEqual(updated.summary, "整体表达清楚，但项目证据不够具体。")
        self.assertEqual(updated.strengths, ["能主动说明技术选型"])
        self.assertEqual(updated.question_results[0].advice, "补充你本人负责的部分和量化结果。")
        self.assertEqual(report.question_results[0].advice, None)  # 原报告不被修改

    def test_attach_advice_ignores_out_of_range_index(self) -> None:
        advice = make_advice().model_copy(
            update={"question_advice": [InterviewQuestionAdvice(index=9, advice="越界")]}
        )
        updated = attach_advice(make_report(), advice)
        self.assertIsNone(updated.question_results[0].advice)

    def test_missing_llm_key_only_sets_advice_error(self) -> None:
        with patch("service.advice.openai_env", return_value=("", "", "model")):
            updated = generate_and_attach_advice(
                report=make_report(),
                questions=[],
                job_description="岗位",
                resume="简历",
                transcript=[],
            )

        self.assertIn("OPENAI_API_KEY", updated.advice_error or "")
        self.assertEqual(updated.overall_score, 60.0)

    def test_summary_contains_live_scores_and_advice(self) -> None:
        report = attach_advice(make_report(), make_advice())
        record = LiveEvaluationRecord(
            ts="2026-12-10T12:00:00Z",
            minute=1,
            elapsed_seconds=61.0,
            turn_count=3,
            overall_score=55.0,
            model_overall_score=57.0,
        )
        summary = render_interview_summary(
            metadata=InterviewArchiveMetadata(
                session_id="a" * 32,
                created_at="2026-12-10T11:00:00Z",
                updated_at="2026-12-10T12:00:00Z",
            ),
            config=ArchivedSessionConfig(),
            job_description="岗位",
            role_summary="",
            transcript=[],
            report=report,
            live_evaluations=[record.model_dump()],
        )

        self.assertIn("## 实时评分记录", summary)
        self.assertIn("## 面试建议", summary)
        self.assertIn("补充项目结果数据", summary)

    def test_live_evaluation_record_round_trip(self) -> None:
        record = LiveEvaluationRecord(
            ts="2026-12-10T12:00:00Z",
            minute=2,
            elapsed_seconds=121.5,
            turn_count=8,
            overall_score=62.5,
            model_overall_score=65.0,
            dimension_scores=[{"dimension": "岗位匹配度", "score": 60.0}],
            latency_ms=180.0,
        )
        restored = LiveEvaluationRecord.model_validate(record.model_dump())
        self.assertEqual(restored.minute, 2)
        self.assertEqual(restored.dimension_scores[0].dimension, "岗位匹配度")


if __name__ == "__main__":
    unittest.main()
