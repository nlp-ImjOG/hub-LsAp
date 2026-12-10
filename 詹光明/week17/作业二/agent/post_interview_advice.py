"""面试结束后的结构化建议 Agent。"""
from __future__ import annotations

from typing import Sequence, Union

from models import (
    InterviewAdvice,
    InterviewEvaluationReport,
    InterviewQuestion,
    InterviewTranscriptEntry,
)

from .base.llm_client import LLMClient


def _question_values(item: Union[InterviewQuestion, str]) -> tuple[str, str, str, list[str]]:
    if isinstance(item, InterviewQuestion):
        return item.question, item.category, item.focus, list(item.expected_points)
    if isinstance(item, dict):
        data = item
    elif hasattr(item, "model_dump"):
        data = item.model_dump(mode="python")
    else:
        return str(item or ""), "", "", []
    return (
        str(data.get("question") or ""),
        str(data.get("category") or ""),
        str(data.get("focus") or ""),
        [str(point) for point in data.get("expected_points", []) if point],
    )


def _format_questions(questions: Sequence[Union[InterviewQuestion, str]]) -> str:
    lines = []
    for index, item in enumerate(questions, 1):
        question, category, focus, points = _question_values(item)
        category_label = "技术题" if category == "technical" else ("非技术题" if category == "non_technical" else "面试题")
        line = f"Q{index}【{category_label}】{question}"
        if focus:
            line += f"；考察重点：{focus}"
        if points:
            line += "；参考要点：" + "、".join(points)
        lines.append(line)
    return "\n".join(lines) if lines else "（无预设题目）"


def _format_transcript(transcript: Sequence[InterviewTranscriptEntry]) -> str:
    lines = []
    for entry in transcript:
        speaker = "候选人" if entry.role == "user" else "面试官"
        lines.append(f"{speaker}：{entry.text}")
    return "\n".join(lines) if lines else "（没有转写记录）"


def _format_report(report: InterviewEvaluationReport) -> str:
    lines = []
    if report.overall_score is not None:
        lines.append(f"五维均分：{report.overall_score} / 100")
    if report.model_overall_score is not None:
        lines.append(f"JEV 独立综合分：{report.model_overall_score} / 100（仅供参考）")
    if report.dimension_scores:
        lines.append("维度得分：")
        lines.extend(
            f"- {item.dimension}：{item.score if item.score is not None else '—'}"
            for item in report.dimension_scores
        )
    if report.question_results:
        lines.append("逐题状态与得分：")
        for index, item in enumerate(report.question_results, 1):
            score = item.score if item.score is not None else "—"
            lines.append(f"- Q{index}：{item.status}，{score} 分；题目：{item.question}")
    if report.jev and report.jev.error:
        lines.append(f"JEV 提示：{report.jev.error}")
    return "\n".join(lines) if lines else "（JEV 未返回评分）"


class PostInterviewAdviceAgent:
    """根据面试材料和 JEV 结果生成结构化改进建议。"""

    def __init__(self, *, llm_client: LLMClient):
        self._llm_client = llm_client

    def generate_advice(
        self,
        *,
        job_description: str,
        resume: str,
        questions: Sequence[Union[InterviewQuestion, str]],
        transcript: Sequence[InterviewTranscriptEntry],
        report: InterviewEvaluationReport,
    ) -> InterviewAdvice:
        instructions = """你是一名资深面试教练。请根据本场模拟面试的岗位介绍、候选人简历、预设题目、完整转写和 JEV 评分，给候选人一份具体、可执行的复盘建议。

【证据边界】
- 只使用提供的材料，不编造候选人的项目、数据、经历或公司信息。
- 只评价岗位相关能力与本次表现，不评价年龄、性别、民族、婚育、健康等敏感个人属性。
- 不把练习分数描述为录用决定，也不承诺面试结果。

【建议要求】
- summary：2–4 句总评，指出整体表现和最关键的问题。
- strengths：2–4 条表现亮点，尽量引用具体回答或题目。
- improvements：3–5 条可执行的改进建议，优先针对较弱维度或状态为 partial / insufficient_evidence 的题目；写清楚“下次怎么做”。
- practice_plan：2–4 条下一步练习计划，例如按 STAR 重写某个项目、补一次模拟追问、录音复盘语速等。
- recommendation：1–2 句总结性建议。
- question_advice：为每一道预设题给一条建议，index 从 1 开始，与题目序号一致；本次未涉及的题目说明“本次未涉及，建议自行准备”。

【表达】
- 中文输出，简洁具体，避免空泛套话。
- 不要复述完整转写，不要给分项打分，不要编造 JEV 没有给出的结论。"""

        prompt = f"""请基于以下材料生成面试建议。

【岗位介绍】
{job_description.strip() or "（未提供）"}

【候选人简历】
{resume.strip() or "（未提供）"}

【预设题目】
{_format_questions(questions)}

【JEV 评分】
{_format_report(report)}

【完整转写】
{_format_transcript(transcript)}
"""

        advice = self._llm_client.run_structured(
            name="Post Interview Advice Agent",
            instructions=instructions,
            output_type=InterviewAdvice,
            prompt=prompt,
        )
        if not isinstance(advice, InterviewAdvice):
            advice = InterviewAdvice.model_validate(advice)
        return advice


__all__ = ["PostInterviewAdviceAgent"]
