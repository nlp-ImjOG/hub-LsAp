"""Interview advice orchestration and archive persistence."""
from models import (
    ArchivedSessionConfig,
    GenerateAdviceRequest,
    GenerateAdviceResponse,
    InterviewAdvice,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
)

from agent.base.llm_client import LLMClient
from agent.interview_advisor import InterviewAdvisorAgent
from config import openai_env
from storage.archive import SessionArchive
from utils.time import now_iso
from .summary import STATUS_LABELS, refresh_interview_summary


def _render_jev_summary_for_advice(report: InterviewEvaluationReport) -> str:
    """把 JEV 结构化结果渲染为文字摘要；刻意不含数值分数，避免分数进入建议输出。"""
    jev = report.jev if report else None
    if jev is None or not jev.available:
        return "（本次评分不可用，请仅依据对话内容本身给建议，并在建议中提示评分暂缺。）"
    lines = []
    dimension_scores = [
        item for item in (report.dimension_scores or [])
        if item.score is not None
    ]
    if dimension_scores:
        ranked = sorted(dimension_scores, key=lambda item: float(item.score), reverse=True)
        lines.append(
            "相对最强的维度是“" + ranked[0].dimension + "”，相对最弱的是“" + ranked[-1].dimension + "”。"
        )
    status_parts = []
    for index, result in enumerate(report.question_results or [], 1):
        status = STATUS_LABELS.get(result.status, STATUS_LABELS["unknown"])
        status_parts.append(f"Q{index} {status}")
    if status_parts:
        lines.append("逐题回答状态：" + "；".join(status_parts) + "。")
    if jev.error:
        lines.append("评估提示：" + jev.error)
    return "\n".join(lines)


def generate_interview_advice(request: GenerateAdviceRequest) -> GenerateAdviceResponse:
    api_key, base_url, model = openai_env()
    try:
        archive = SessionArchive(request.session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")

    # 与 /api/extract 共用归档锁，避免评估与建议并发读写同一批文件。
    with archive.exclusive():
        if not request.force:
            cached = archive.read_json("advice.json", model_type=InterviewAdvice)
            if cached and cached.available:
                return GenerateAdviceResponse(advice=cached, cached=True)

        transcript = [
            InterviewTranscriptEntry.model_validate(item)
            for item in archive.read_json("transcript.json", []) or []
        ]
        if not transcript:
            raise ValueError("no transcript recorded for this session")
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)

        if not api_key:
            # 可重试问题返回结果而非报错，前端据此展示原因并允许重试。
            return GenerateAdviceResponse(advice=InterviewAdvice(
                available=False,
                error="未配置建议生成模型（OPENAI_API_KEY）",
                generated_at=now_iso(),
            ))
        try:
            advice = InterviewAdvisorAgent(llm_client=LLMClient(
                model=model,
                api_key=api_key,
                base_url=base_url,
            )).generate_advice(
                job_description=archive.read_text("job_description.txt"),
                resume=archive.read_text("resume.txt"),
                questions=config.questions,
                transcript=transcript,
                report_summary=_render_jev_summary_for_advice(report),
                evaluation_available=bool(report and report.jev and report.jev.available),
            )
        except Exception as exc:
            # 失败结果不落盘缓存，下次调用自动重试；force 用于显式重生成已成功的建议。
            return GenerateAdviceResponse(advice=InterviewAdvice(
                available=False,
                error=f"建议生成失败：{exc}",
                generated_at=now_iso(),
            ))
        advice.model = advice.model or model
        advice.generated_at = advice.generated_at or now_iso()
        archive.write_json("advice.json", advice)
        refresh_interview_summary(archive)
        return GenerateAdviceResponse(advice=advice, cached=False)


__all__ = ["generate_interview_advice"]
