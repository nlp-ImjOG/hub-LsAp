"""Post-interview coaching advice with program-verified candidate citations."""
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, Field

from models import AdviceItem, AdviceQuote, InterviewAdvice, InterviewEvaluationReport, InterviewTranscriptEntry


class InterviewAdviceOutput(BaseModel):
    """Structured output requested from the advice language model."""

    summary: str = ""
    strengths: list[AdviceItem] = Field(default_factory=list)
    improvements: list[AdviceItem] = Field(default_factory=list)
    next_steps: list[AdviceItem] = Field(default_factory=list)


def _normalized(text: str) -> str:
    return "".join(str(text or "").split()).lower()


def _collapsed_with_map(text: str) -> tuple[str, list[int]]:
    """Return whitespace-stripped lowercase text plus original index for each char."""
    chars = []
    mapping = []
    for index, char in enumerate(str(text or "")):
        if char.isspace():
            continue
        chars.append(char.lower())
        mapping.append(index)
    return "".join(chars), mapping


def _verbatim_slice(entry: InterviewTranscriptEntry, needle: str, max_chars: int) -> str | None:
    if not needle:
        return None
    collapsed, mapping = _collapsed_with_map(entry.text)
    position = collapsed.find(needle)
    if position < 0:
        return None
    start = mapping[position]
    end = mapping[position + len(needle) - 1] + 1
    return str(entry.text)[start:end].strip()[:max_chars]


def format_transcript(transcript: list[InterviewTranscriptEntry]) -> str:
    """Render the transcript with timestamps and speaker labels for the prompt."""
    lines = []
    for entry in transcript:
        speaker = "候选人" if entry.role == "user" else "面试官"
        stamp = entry.ts or "时间未知"
        lines.append(f"[{stamp}] {speaker}: {entry.text}")
    return "\n".join(lines)


def validate_citations(
    items: list[AdviceItem],
    transcript: list[InterviewTranscriptEntry],
    *,
    max_per_item: int = 2,
    max_chars: int = 120,
) -> tuple[list[AdviceItem], int]:
    """Keep only quotes found verbatim in candidate turns and backfill their timestamp."""
    candidate_turns = [entry for entry in transcript if entry.role == "user"]
    kept_items = []
    dropped = 0
    for item in items:
        kept_quotes = []
        for quote in item.quotes:
            needle = _normalized(quote.text)
            match = None
            snippet = None
            for entry in candidate_turns:
                snippet = _verbatim_slice(entry, needle, max_chars)
                if snippet is not None:
                    match = entry
                    break
            if match is None or len(kept_quotes) >= max_per_item:
                dropped += 1
                continue
            kept_quotes.append(AdviceQuote(
                ts=match.ts or "",
                text=snippet,
            ))
        kept_items.append(item.model_copy(update={"quotes": kept_quotes}))
    return kept_items, dropped


class PostInterviewAdvisor:
    """Generate evidence-based advice without blocking the evaluation lock."""

    def __init__(self, llm_client, *, timeout_seconds: int = 60):
        self._llm_client = llm_client
        self.timeout_seconds = timeout_seconds

    def generate(
        self,
        *,
        job_description: str,
        candidate_resume: str,
        transcript: list[InterviewTranscriptEntry],
        report: InterviewEvaluationReport,
        timeout_seconds: int | None = None,
    ) -> InterviewAdvice:
        timeout = timeout_seconds or self.timeout_seconds
        jev_available = bool(report.jev and report.jev.available)
        if jev_available:
            score_lines = [
                f"- {item.dimension}: {item.score}"
                for item in report.dimension_scores
            ]
            score_summary = "五维加权分：" + str(report.overall_score) + "\n" + "\n".join(score_lines)
        else:
            score_summary = "评分不可用，仅依据转写内容。"
        question_lines = [
            f"- Q{index}：{item.question}｜状态：{item.status}｜得分：{item.score if item.score is not None else '—'}"
            for index, item in enumerate(report.question_results or [], 1)
        ]
        if question_lines:
            score_summary += "\n逐题结果：\n" + "\n".join(question_lines)
        prompt = f"""岗位介绍：
{job_description or "（未提供）"}

候选人简历：
{candidate_resume or "（未提供）"}

评分摘要：
{score_summary}

完整转写：
{format_transcript(transcript)}
"""
        instructions = """你是面试复盘教练。请只依据上面的转写证据，为候选人写一份中文复盘建议。
要求：
1. 不推断年龄、性别、婚育、健康、籍贯等敏感个人属性，不把练习评分说成录用结论。
2. summary 用 2-3 句概括整体表现，必须与证据一致。
3. strengths、improvements、next_steps 各不超过 3 条；每条给出 title、detail、action。
4. 每条建议尽量引用候选人原话：quotes 中逐字摘录候选人说过的话，不要改写，不要引用面试官的话；至少给 1 条，最多 2 条。
5. 没有足够证据时明确说“本次未覆盖”，不要编造项目、数据或结果。"""
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(
                self._llm_client.run_structured,
                name="interview_advisor",
                instructions=instructions,
                output_type=InterviewAdviceOutput,
                prompt=prompt,
            )
            output = future.result(timeout=timeout)
        except Exception as exc:
            return InterviewAdvice(
                available=False,
                evidence_basis="full" if jev_available else "transcript_only",
                error=str(exc) or type(exc).__name__,
                model=getattr(self._llm_client, "model", ""),
            )
        finally:
            # 超时后不要等待挂住的模型线程，否则超时形同虚设。
            executor.shutdown(wait=False)

        strengths, dropped_strengths = validate_citations(output.strengths, transcript)
        improvements, dropped_improvements = validate_citations(output.improvements, transcript)
        next_steps, dropped_next = validate_citations(output.next_steps, transcript)
        return InterviewAdvice(
            available=True,
            summary=output.summary,
            strengths=strengths,
            improvements=improvements,
            next_steps=next_steps,
            citations_dropped=dropped_strengths + dropped_improvements + dropped_next,
            evidence_basis="full" if jev_available else "transcript_only",
            model=getattr(self._llm_client, "model", ""),
        )


__all__ = [
    "InterviewAdviceOutput",
    "PostInterviewAdvisor",
    "format_transcript",
    "validate_citations",
]
