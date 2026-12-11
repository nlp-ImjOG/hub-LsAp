"""Final interview evaluation orchestration and archive persistence."""
from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewAdvice,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewRealtimeScore,
    InterviewTranscriptEntry,
    JEVInterviewState,
)

from agent.base.jev_client import JEVClient
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key
from storage.archive import SessionArchive
from utils.time import now_iso
from .report import assemble_interview_report
from .summary import render_interview_summary


def build_advisor():
    """Build the advice client only when the generation model is configured."""
    from config import ADVICE_TIMEOUT_SECONDS, openai_env
    from agent.base.llm_client import LLMClient
    from agent.post_interview_advisor import PostInterviewAdvisor

    api_key, base_url, model = openai_env()
    if not api_key:
        return None
    return PostInterviewAdvisor(
        LLMClient(model=model, api_key=api_key, base_url=base_url),
        timeout_seconds=ADVICE_TIMEOUT_SECONDS,
    )


def _load_realtime_scores(archive: SessionArchive) -> list[InterviewRealtimeScore]:
    # read_jsonl skips malformed or schema-invalid lines, so one bad record cannot break extract.
    return [
        InterviewRealtimeScore.model_validate(item)
        for item in archive.read_jsonl("live_scores.jsonl", model_type=InterviewRealtimeScore)
    ]


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    try:
        archive = SessionArchive(request.session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")

    advice = None
    report_existed = False
    # 归档是评估输入与结果的唯一持久来源；锁覆盖缓存检查到写回，避免并发重复计分。
    with archive.exclusive():
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        report_existed = report is not None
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
            result = evaluator.evaluate(
                state=JEVInterviewState(
                    job_description=archive.read_text("job_description.txt"),
                    candidate_resume=archive.read_text("resume.txt"),
                    evaluation_criteria=config.evaluation_criteria,
                    transcript=transcript,
                ),
                questions=config.questions,
            )
            report = assemble_interview_report(config.questions, result)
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
            archive.update_metadata(overall_score=report.overall_score)
        report.realtime_scores = _load_realtime_scores(archive)
        archive.write_json("report.json", report)
        advice = archive.read_json("advice.json", model_type=InterviewAdvice)
        if advice is not None:
            report.advice = advice
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
            session_id=archive.id,
            created_at="",
            updated_at="",
        )

    # 建议只在本次新生成报告时调用；旧档案缺 advice.json 时保持原样，不补生成。
    if advice is None and not report_existed:
        advisor = build_advisor()
        if advisor is None:
            generated = InterviewAdvice(
                available=False,
                error="未配置 OPENAI_API_KEY，无法生成建议",
            )
        else:
            try:
                generated = advisor.generate(
                    job_description=archive.read_text("job_description.txt"),
                    candidate_resume=archive.read_text("resume.txt"),
                    transcript=transcript,
                    report=report,
                )
            except Exception as exc:
                generated = InterviewAdvice(available=False, error=str(exc) or type(exc).__name__)
        with archive.exclusive():
            stored = archive.read_json("advice.json", model_type=InterviewAdvice)
            if stored is None:
                archive.write_json("advice.json", generated)
                stored = generated
            report.advice = stored
            archive.write_json("report.json", report)

    with archive.exclusive():
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata,
            config=config,
            job_description=archive.read_text("job_description.txt"),
            role_summary=archive.read_text("role_summary.txt"),
            transcript=transcript,
            report=report,
        ))
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))
