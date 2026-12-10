"""Render a readable Markdown recap from one archived interview."""
from typing import Any, Optional

from models import (
    ArchivedSessionConfig,
    InterviewAdvice,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
)

from storage.archive import SessionArchive


STATUS_LABELS = {
    "answered": "已回答",
    "partial": "部分回答",
    "unanswered": "已提问未回答",
    "not_asked": "未提问",
    "insufficient_evidence": "证据不足",
    "unknown": "待确认",
}
CATEGORY_LABELS = {"technical": "技术题", "non_technical": "非技术题"}


def _score(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _table_cell(value: Any) -> str:
    return str(value if value is not None else "—").replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def _quote(value: str) -> str:
    lines = str(value or "").strip().splitlines()
    if not lines:
        return "> （无内容）"
    return "\n".join("> " + line if line else ">" for line in lines)


def _question_values(item: Any):
    if hasattr(item, "model_dump"):
        item = item.model_dump(mode="python")
    if isinstance(item, dict):
        return (
            str(item.get("question") or "").strip(),
            str(item.get("category") or ""),
            str(item.get("focus") or "").strip(),
            [str(point).strip() for point in item.get("expected_points", []) if str(point).strip()],
        )
    return str(item or "").strip(), "", "", []


def _duration(seconds: Any) -> str:
    if seconds is None:
        return "—"
    try:
        seconds = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return str(seconds)
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes} 分 {remainder} 秒" if minutes else f"{remainder} 秒"


def _timestamp(value: Any) -> str:
    return str(value or "时间未知").replace("T", " ").replace("Z", " UTC")


def _progress_minute(seconds: Any) -> str:
    try:
        value = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return "—"
    return f"第 {-(-value // 60) or 1} 分钟"


def _progress_trajectory_lines(progress_scores: Optional[list]) -> list[str]:
    """把过程性评分轨迹渲染成紧凑表格；失败轮次保留原因。"""
    if not progress_scores:
        return []
    lines = ["## 过程性评分轨迹", "", "| 时刻 | 过程性加权分 | 说明 |", "| --- | ---: | --- |"]
    for record in progress_scores:
        if not isinstance(record, dict):
            continue
        available = bool(record.get("available"))
        overall = _score(record.get("overall")) if available else "—"
        note = "—" if available else _table_cell(str(record.get("error") or "本轮不可用"))
        lines.append(f"| {_progress_minute(record.get('elapsed_seconds'))} | {overall} / 100 | {note} |")
    lines.append("")
    return lines


def _advice_lines(advice: Optional[InterviewAdvice]) -> list[str]:
    """面试教练建议章节；未生成时保留一行原因，不静默缺失。"""
    lines = ["## 面试教练建议", ""]
    if advice is None or not advice.available:
        reason = f"（未生成建议：{advice.error}）" if advice and advice.error else "（未生成建议）"
        lines.extend([reason, ""])
        return lines
    if advice.overall_summary:
        lines.extend([advice.overall_summary, ""])
    if advice.evaluation_available is False:
        lines.extend(["> 本次评分不可用，建议基于对话内容本身。", ""])
    if advice.strengths:
        lines.extend(["**表现亮点**", ""])
        lines.extend(f"- {item}" for item in advice.strengths)
        lines.append("")
    if advice.improvements:
        lines.extend(["**提升建议**", ""])
        lines.extend(f"- {item}" for item in advice.improvements)
        lines.append("")
    if advice.question_advice:
        lines.extend(["**逐题建议**", ""])
        for item in advice.question_advice:
            asked_note = "" if item.asked else "（未提问）"
            lines.extend([f"### Q{item.index}{asked_note}", ""])
            if item.question:
                lines.extend([_quote(item.question), ""])
            if item.what_worked:
                lines.extend([f"**做得好：** {item.what_worked}", ""])
            if item.what_to_improve:
                lines.extend([f"**可改进：** {item.what_to_improve}", ""])
            if item.example_answer_points:
                lines.extend(["**答题思路要点：**", ""])
                lines.extend(f"- {point}" for point in item.example_answer_points)
                lines.append("")
    if advice.practice_plan:
        lines.extend(["**后续练习计划**", ""])
        lines.extend(f"- {item}" for item in advice.practice_plan)
        lines.append("")
    lines.extend([f"> {advice.disclaimer}", ""])
    return lines


def render_interview_summary(
    *,
    metadata: InterviewArchiveMetadata,
    config: ArchivedSessionConfig,
    job_description: str,
    role_summary: str,
    transcript: list[InterviewTranscriptEntry],
    report: InterviewEvaluationReport,
    advice: Optional[InterviewAdvice] = None,
    progress_scores: Optional[list] = None,
) -> str:
    """Build the downloadable per-session Markdown summary."""
    jev = report.jev
    if jev is None:
        jev_status = "未返回 JEV 结果"
    elif not jev.available:
        jev_status = "不可用"
    elif jev.partial:
        jev_status = "部分结果"
    else:
        jev_status = "完整结果"

    lines = [
        f"# {metadata.title or config.title or '模拟面试'} · 面试总结",
        "",
        f"> 面试时间：{_timestamp(metadata.started_at or metadata.created_at)}  ",
        f"> 面试时长：{_duration(metadata.duration_seconds)}  ",
        f"> 评价状态：{jev_status}" + (f" · JEV 模型：{jev.model}" if jev and jev.model else ""),
        "",
        "---",
        "",
        "## 评价摘要",
        "",
        f"**五维加权分：{_score(report.overall_score)} / 100**（五个能力维度等权；缺少维度时按可用维度重归一）",
        "",
    ]
    model_overall_score = report.model_overall_score
    if model_overall_score is None and jev and jev.scores.get("overall"):
        model_overall_score = jev.scores["overall"].score
    if model_overall_score is not None:
        difference = (
            f"；与五维加权分相差 {abs(float(report.overall_score) - float(model_overall_score)):.1f} 分"
            if report.overall_score is not None else ""
        )
        lines.extend([f"JEV 独立综合评分：{_score(model_overall_score)} / 100（交叉验证{difference}）。", ""])
    if jev and jev.error:
        lines.extend([f"> JEV 提示：{jev.error}", ""])

    lines.extend(["## 岗位说明", ""])
    if role_summary.strip():
        lines.extend(["**岗位摘要**", "", _quote(role_summary), ""])
    lines.extend(["**原始岗位信息**", "", _quote(job_description), ""])

    lines.extend(["## 面试问题与回答要点", ""])
    if not config.questions:
        lines.extend(["未找到归档的面试问题。", ""])
    else:
        results = report.question_results
        for index, item in enumerate(config.questions, 1):
            question, category, focus, expected_points = _question_values(item)
            result = results[index - 1] if index <= len(results) else None
            category_label = CATEGORY_LABELS.get(category, "面试题")
            lines.extend([f"### Q{index} · {category_label}", "", _quote(question), ""])
            if focus:
                lines.extend([f"**考察重点：** {focus}", ""])
            if expected_points:
                lines.extend(["**回答参考要点：**", ""])
                lines.extend(f"- {point}" for point in expected_points)
                lines.append("")
            if result:
                status = STATUS_LABELS.get(result.status, STATUS_LABELS["unknown"])
                lines.append(f"**JEV 判断：** {status}　**得分：** {_score(result.score)} / 100")
                lines.append("")

    lines.extend(["## JEV 评分明细", ""])
    lines.extend([
        "| 评分项 | 得分 | 评价 |",
        "| --- | ---: | --- |",
        f"| 五维加权分 | {_score(report.overall_score)} / 100 | 各能力维度等权，JEV 独立综合分仅作交叉验证 |",
    ])
    for dimension in report.dimension_scores:
        lines.append(
            f"| {_table_cell(dimension.dimension)} | {_score(dimension.score)} / 100 | {_table_cell(dimension.comment or '—')} |"
        )
    if jev:
        for index, result in enumerate(report.question_results, 1):
            score = jev.scores.get(f"q{index}")
            confidence = f"置信度 {_score(score.confidence * 100)}%" if score and score.confidence else "—"
            status = STATUS_LABELS.get(result.status, STATUS_LABELS["unknown"])
            lines.append(
                f"| Q{index} · {_table_cell(result.question)} | {_score(result.score)} / 100 | {status}；{confidence} |"
            )
    lines.append("")
    if jev and jev.latency_ms is not None:
        lines.extend([f"JEV 累计响应时间：{_score(jev.latency_ms)} ms。", ""])

    lines.extend(_progress_trajectory_lines(progress_scores))
    lines.extend(_advice_lines(advice))

    lines.extend([f"## 面试对话记忆（完整转写，共 {len(transcript)} 条）", ""])
    if not transcript:
        lines.extend(["没有可用的语音转写记录。", ""])
    else:
        for entry in transcript:
            speaker = "候选人" if entry.role == "user" else "面试官"
            lines.extend([f"### {speaker} · {_timestamp(entry.ts)}", "", _quote(entry.text), ""])

    lines.extend(["---", "", "*本总结由本场面试归档、语音转写与 JEV 评价结果生成。*", ""])
    return "\n".join(lines)


def refresh_interview_summary(archive: SessionArchive) -> None:
    """按归档当前内容重渲染 summary.md；评估服务与建议服务共用。"""
    metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) \
        or InterviewArchiveMetadata(session_id=archive.id, created_at="", updated_at="")
    config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
    transcript = [
        InterviewTranscriptEntry.model_validate(item)
        for item in archive.read_json("transcript.json", []) or []
    ]
    archive.write_text("summary.md", render_interview_summary(
        metadata=metadata,
        config=config,
        job_description=archive.read_text("job_description.txt"),
        role_summary=archive.read_text("role_summary.txt"),
        transcript=transcript,
        report=archive.read_json("report.json", model_type=InterviewEvaluationReport) or InterviewEvaluationReport(),
        advice=archive.read_json("advice.json", model_type=InterviewAdvice),
        progress_scores=archive.read_json("progress_scores.json", []) or [],
    ))
