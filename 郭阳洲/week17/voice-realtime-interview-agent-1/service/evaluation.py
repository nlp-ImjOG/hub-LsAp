"""Final interview evaluation orchestration and archive persistence."""
import logging

from models import (
    ArchivedSessionConfig,
    CoachInterviewResponse,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
    SessionRequest,
)

from agent.base.jev_client import JEVClient
from agent.base.llm_client import LLMClient
from agent.post_interview_coach import PostInterviewCoach
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_BYPASS_PROXY, JEV_MODEL, JEV_URL, jev_api_key, openai_env
from storage.archive import SessionArchive
from utils.time import now_iso
from .report import assemble_interview_report
from .summary import render_interview_summary


logger = logging.getLogger(__name__)


def _evaluation_archive(session_id: str) -> SessionArchive:
    try:
        archive = SessionArchive(session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")
    return archive


def _read_transcript(archive: SessionArchive) -> list[InterviewTranscriptEntry]:
    return [InterviewTranscriptEntry.model_validate(item) for item in archive.read_json("transcript.json", [])]


def _write_summary(archive, *, config, job_description, transcript, report):
    metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
        session_id=archive.id,
        created_at="",
        updated_at="",
    )
    archive.write_text("summary.md", render_interview_summary(
        metadata=metadata,
        config=config,
        job_description=job_description,
        role_summary=archive.read_text("role_summary.txt"),
        transcript=transcript,
        report=report,
    ))


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    archive = _evaluation_archive(request.session_id)
    # 归档是评估输入与结果的唯一持久来源；锁覆盖缓存检查到写回，避免并发重复计分。
    with archive.exclusive():
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        transcript = _read_transcript(archive)
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
        job_description = archive.read_text("job_description.txt")
        if report is None or (report.jev is not None and not report.jev.available):
            metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
            if metadata is None or metadata.status not in ("completed", "failed"):
                raise ValueError("interview has not finished")
            if config is None:
                raise ValueError("session archive configuration not found")
            if not transcript:
                raise ValueError("no transcript recorded for this session")

            evaluator = PostInterviewEvaluator(
                client=JEVClient(url=JEV_URL, model=JEV_MODEL, bypass_proxy=JEV_BYPASS_PROXY),
                api_key=jev_api_key(),
            )
            result = evaluator.evaluate(
                state=JEVInterviewState(
                    job_description=job_description,
                    candidate_resume=archive.read_text("resume.txt"),
                    evaluation_criteria=config.evaluation_criteria,
                    transcript=transcript,
                ),
                questions=config.questions,
            )
            scored_report = assemble_interview_report(config.questions, result)
            if report is None:
                report = scored_report
            else:
                score_fields = {field: getattr(scored_report, field) for field in scored_report.model_fields_set}
                report = report.model_copy(update=score_fields)
            archive.write_json("report.json", report)
            archive.update_metadata(
                report_generated_at=now_iso(),
                overall_score=report.overall_score,
                report_available=True,
            )
        config = config or ArchivedSessionConfig()
        # Reports written before the programmatic aggregate was introduced stored
        # JEV's independent overall score in `overall_score`. Rebuild those reports
        # from their saved dimension scores so history uses the same aggregation.
        if (
            report.model_overall_score is None
            and report.jev is not None
            and report.jev.scores.get("overall") is not None
        ):
            rebuilt = assemble_interview_report(config.questions, report.jev)
            report = report.model_copy(update={field: getattr(rebuilt, field) for field in rebuilt.model_fields_set})
            archive.write_json("report.json", report)
            archive.update_metadata(overall_score=report.overall_score)
        _write_summary(
            archive,
            config=config,
            job_description=job_description,
            transcript=transcript,
            report=report,
        )
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))


def coach_interview(request: SessionRequest) -> CoachInterviewResponse:
    archive = _evaluation_archive(request.session_id)
    with archive.exclusive():
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        if report is None:
            raise ValueError("请先生成面试评分报告")
        if report.coaching is not None:
            return CoachInterviewResponse(coaching=report.coaching)

        transcript = _read_transcript(archive)
        if not any(item.role == "user" and item.text.strip() for item in transcript):
            return CoachInterviewResponse(message="没有可复盘的候选人回答。")

        api_key, base_url, model = openai_env()
        if not api_key:
            return CoachInterviewResponse(message="未配置建议模型的 API 密钥。", retryable=True)

        job_description = archive.read_text("job_description.txt")
        coach = PostInterviewCoach(llm_client=LLMClient(model=model, api_key=api_key, base_url=base_url))
        try:
            coaching = coach.generate(job_description=job_description, transcript=transcript, report=report)
        except Exception as exc:
            logger.warning("Coaching request failed for session %s (%s)", archive.id, type(exc).__name__)
            return CoachInterviewResponse(message="建议暂时生成失败，请重试。", retryable=True)

        report.coaching = coaching
        archive.write_json("report.json", report)
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
        _write_summary(archive, config=config, job_description=job_description, transcript=transcript, report=report)
        return CoachInterviewResponse(coaching=coaching)
