"""Business agent for generating post-interview advice to the candidate."""
from models import InterviewAdvice, InterviewEvaluationReport

from .base.llm_client import LLMClient

_STATUS_LABELS = {
    "answered": "已回答",
    "partial": "部分回答",
    "unanswered": "已提问未回答",
    "not_asked": "未提问",
    "insufficient_evidence": "证据不足",
    "unknown": "状态待确认",
}

MAX_TRANSCRIPT_CHARS = 12000


def _render_transcript(transcript) -> str:
    """把转写压成适合塞进提示词的纯文本，超出长度时截断。"""
    lines = []
    for entry in transcript or []:
        if hasattr(entry, "role"):
            role, text = entry.role, entry.text
        else:
            role, text = entry.get("role"), entry.get("text")
        text = str(text or "").strip()
        if not text:
            continue
        speaker = "候选人" if role == "user" else "面试官"
        lines.append(f"{speaker}：{text}")
    text = "\n".join(lines)
    if len(text) > MAX_TRANSCRIPT_CHARS:
        text = text[:MAX_TRANSCRIPT_CHARS] + "\n…（转写过长，已截断）"
    return text or "（无转写）"


def _render_scores(report: InterviewEvaluationReport) -> str:
    lines = []
    if report.overall_score is not None:
        lines.append(f"- 五维加权总分：{report.overall_score} / 100")
    for dimension in report.dimension_scores:
        score = dimension.score if dimension.score is not None else "—"
        lines.append(f"- {dimension.dimension}：{score} / 100")
    return "\n".join(lines) or "（暂无评分）"


def _render_questions(report: InterviewEvaluationReport) -> str:
    lines = []
    for index, item in enumerate(report.question_results, 1):
        status = _STATUS_LABELS.get(item.status, item.status or "状态待确认")
        score = item.score if item.score is not None else "—"
        lines.append(f"Q{index}（{status}，{score} 分）：{item.question}")
    return "\n".join(lines) or "（暂无逐题结果）"


class PostInterviewAdvisor:
    """把 JEV 结构化评分 + 完整转写，转化为给候选人本人的面试后建议。"""

    def __init__(self, *, llm_client: LLMClient):
        self._llm_client = llm_client

    def advise(
        self,
        *,
        job_description: str,
        role_summary: str,
        transcript,
        report: InterviewEvaluationReport,
    ) -> InterviewAdvice:
        instructions = """你是资深职业教练，面向“候选人本人”给出面试后的复盘建议（不是面向面试官的评价）。
请依据 JEV 的结构化评分与完整面试转写，给出具体、可执行、有同理心的建议。
要求：
- summary：用一两句话概括本次面试的整体表现，先肯定再点出关键差距；
- strengths：列出 2~4 条表现较好的方面，尽量结合转写中的具体表现；
- improvements：列出 2~4 条最需要改进的方面，按影响程度排序；
- recommendation：给出 3~5 句整体建议，说明接下来最值得投入改进的方向和练习方法。
只依据转写中可观察到的岗位相关表现，不推断年龄、性别、婚育、健康等敏感属性，不把练习评分当作真实招聘结论。"""

        prompt = f"""请为候选人生成面试后建议。

【岗位信息】
{role_summary or job_description or "（无）"}

【面试评分】
{_render_scores(report)}

【逐题情况】
{_render_questions(report)}

【面试转写】
{_render_transcript(transcript)}
"""

        advice = self._llm_client.run_structured(
            name="Post-Interview Advisor",
            instructions=instructions,
            output_type=InterviewAdvice,
            prompt=prompt,
        )
        if not isinstance(advice, InterviewAdvice):
            advice = InterviewAdvice.model_validate(advice)
        return advice


__all__ = ["PostInterviewAdvisor"]
