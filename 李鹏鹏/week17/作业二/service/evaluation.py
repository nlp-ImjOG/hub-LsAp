"""Final interview evaluation orchestration and archive persistence."""
from agent.base.jev_client import JEVClient
from agent.base.llm_client import LLMClient
from agent.interview_advisor import InterviewAdvisor
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key, openai_env
from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
)
from storage.archive import SessionArchive
from utils.time import now_iso

from .report import assemble_interview_report, attach_advice
from .summary import render_interview_summary


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    try:
        archive = SessionArchive(request.session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")

    # 归档是评估输入与结果的唯一持久来源；锁覆盖缓存检查到写回，避免并发重复计分。
    with archive.exclusive():
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        transcript = [
            InterviewTranscriptEntry.model_validate(item)
            for item in archive.read_json("transcript.json", [])
        ]
        if report is None:
            metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
            if metadata is None or metadata.status not in ("completed", "failed"):
                raise ValueError("interview has not finished")
            config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
            if config is None:
                raise ValueError("session archive configuration not found")
            if not transcript:
                raise ValueError("no transcript recorded for this session")

            evaluator = PostInterviewEvaluator(
                client=JEVClient(url=JEV_URL, model=JEV_MODEL),
                api_key=jev_api_key(),
            )
            job_description = archive.read_text("job_description.txt")
            resume = archive.read_text("resume.txt")
            result = evaluator.evaluate(
                state=JEVInterviewState(
                    job_description=job_description,
                    candidate_resume=resume,
                    evaluation_criteria=config.evaluation_criteria,
                    transcript=transcript,
                ),
                questions=config.questions,
            )
            report = assemble_interview_report(config.questions, result)
            # 评分完成后由独立的建议 agent 生成候选人视角的改进建议。
            advisor = _advice_agent()
            if advisor is None:
                report = report.model_copy(update={"advice_error": "未配置 OPENAI_API_KEY，未生成改进建议"})
            else:
                report = attach_advice(
                    report,
                    advisor=advisor,
                    job_description=job_description,
                    resume=resume,
                    transcript=transcript,
                )
            archive.write_json("report.json", report)
            archive.update_metadata(
                report_generated_at=now_iso(),
                overall_score=report.overall_score,
                report_available=True,
            )
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
        # Reports written before the programmatic aggregate was introduced stored
        # JEV's independent overall score in `overall_score`. Rebuild those reports
        # from their saved dimension scores so history uses the same aggregation.
        if (
            report.model_overall_score is None
            and report.jev is not None
            and report.jev.scores.get("overall") is not None
        ):
            report = assemble_interview_report(config.questions, report.jev)
            archive.write_json("report.json", report)
            archive.update_metadata(overall_score=report.overall_score)
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
            session_id=archive.id,
            created_at="",
            updated_at="",
        )
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata,
            config=config,
            job_description=archive.read_text("job_description.txt"),
            role_summary=archive.read_text("role_summary.txt"),
            transcript=transcript,
            report=report,
        ))
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))


def _advice_agent():
    """建议 agent 复用准备阶段的大模型配置；未配置时返回 None。"""
    api_key, base_url, model = openai_env()
    if not api_key:
        return None
    return InterviewAdvisor(llm_client=LLMClient(model=model, api_key=api_key, base_url=base_url))
