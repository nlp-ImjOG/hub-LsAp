"""面试建议生成、错误兜底与报告合并。"""
from __future__ import annotations

from typing import Sequence, Union

from agent.base.llm_client import LLMClient
from agent.post_interview_advice import PostInterviewAdviceAgent
from config import openai_env
from models import (
    InterviewAdvice,
    InterviewEvaluationReport,
    InterviewQuestion,
    InterviewTranscriptEntry,
)


def attach_advice(
    report: InterviewEvaluationReport,
    advice: InterviewAdvice,
) -> InterviewEvaluationReport:
    """把建议字段和逐题建议合并进报告，不改变 JEV 评分。"""
    question_results = list(report.question_results)
    for item in advice.question_advice:
        if 1 <= item.index <= len(question_results):
            question_results[item.index - 1] = question_results[item.index - 1].model_copy(
                update={"advice": item.advice}
            )
    return report.model_copy(
        update={
            "summary": advice.summary or None,
            "strengths": list(advice.strengths),
            "improvements": list(advice.improvements),
            "practice_plan": list(advice.practice_plan),
            "recommendation": advice.recommendation or None,
            "advice_available": True,
            "advice_error": None,
            "question_results": question_results,
        }
    )


def generate_and_attach_advice(
    *,
    report: InterviewEvaluationReport,
    questions: Sequence[Union[InterviewQuestion, str]],
    job_description: str,
    resume: str,
    transcript: Sequence[InterviewTranscriptEntry],
) -> InterviewEvaluationReport:
    """调用建议 Agent；任何失败都只记入 advice_error，不影响 JEV 报告。"""
    api_key, base_url, model = openai_env()
    if not api_key:
        return report.model_copy(
            update={"advice_error": "未配置 OPENAI_API_KEY，未生成面试建议"}
        )

    try:
        agent = PostInterviewAdviceAgent(
            llm_client=LLMClient(model=model, api_key=api_key, base_url=base_url)
        )
        advice = agent.generate_advice(
            job_description=job_description,
            resume=resume,
            questions=questions,
            transcript=transcript,
            report=report,
        )
        return attach_advice(report, advice)
    except Exception as exc:  # noqa: BLE001 - 建议失败不能阻塞最终报告
        return report.model_copy(
            update={"advice_error": f"{type(exc).__name__}: {exc}"}
        )


__all__ = ["attach_advice", "generate_and_attach_advice"]
