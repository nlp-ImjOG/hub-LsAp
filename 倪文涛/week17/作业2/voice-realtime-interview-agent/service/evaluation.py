"""Idempotent background final scoring and independent, retryable coaching."""
import threading

from agent.base.jev_client import JEVClient
from agent.base.llm_client import LLMClient
from agent.interview_advice import InterviewAdviceAgent
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key, openai_env
from models import (
    ArchivedSessionConfig, EvaluateInterviewRequest, EvaluateInterviewResponse,
    InterviewArchiveMetadata, InterviewEvaluationReport, JEVInterviewState, JEVResult,
)
from storage.archive import SessionArchive
from utils.time import now_iso

from .report import assemble_interview_report
from .summary import render_interview_summary


# ponytail: in-process deduplication matches the live-session registry. Multiple
# server processes would require a shared job store/lock for both registries.
_jobs_lock = threading.Lock()
_jobs: set[str] = set()


def _save_report(archive, config, state, report):
    with archive.exclusive():
        archive.write_json("report.json", report)
        archive.update_metadata(report_generated_at=now_iso(), overall_score=report.overall_score, report_available=True)
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata, config=config, job_description=state.job_description,
            role_summary=archive.read_text("role_summary.txt"), transcript=state.transcript, report=report,
            live_evaluations=archive.read_jsonl("live_evaluations.jsonl"),
        ))


def _generate_report(archive, retry):
    try:
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
        if config is None:
            raise ValueError("session archive configuration not found")
        state = JEVInterviewState(
            job_description=archive.read_text("job_description.txt"),
            candidate_resume=archive.read_text("resume.txt"),
            evaluation_criteria=config.evaluation_criteria,
            transcript=archive.read_json("transcript.json", []),
        )
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        if report is None or retry == "score":
            if not any(entry.role == "user" and entry.text.strip() for entry in state.transcript):
                result = JEVResult(available=False, error="没有候选人回答，无法评分")
            else:
                try:
                    result = PostInterviewEvaluator(
                        client=JEVClient(url=JEV_URL, model=JEV_MODEL), api_key=jev_api_key(),
                    ).evaluate(state=state, questions=config.questions)
                except Exception:
                    result = JEVResult(available=False, error="JEV 评分失败，请重试")
            report = assemble_interview_report(config.questions, result)
            _save_report(archive, config, state, report)
        elif report.model_overall_score is None and report.jev and report.jev.scores.get("overall"):
            # Upgrade older aggregates without discarding saved coaching.
            rebuilt = assemble_interview_report(config.questions, report.jev)
            report = report.model_copy(update={"overall_score": rebuilt.overall_score,
                                               "model_overall_score": rebuilt.model_overall_score})

        if report.advice_status in {"pending", "running"} or retry == "advice":
            if not any(entry.role == "user" and entry.text.strip() for entry in state.transcript):
                report.advice_status, report.advice_error = "unavailable", "没有候选人回答，无法生成有依据的建议"
            else:
                report.advice_status, report.advice_error = "running", ""
                _save_report(archive, config, state, report)
                try:
                    api_key, base_url, model = openai_env()
                    if not api_key:
                        raise ValueError("missing model key")
                    report.advice = InterviewAdviceAgent(llm_client=LLMClient(
                        model=model, api_key=api_key, base_url=base_url,
                    )).generate_advice(state=state, questions=config.questions, report=report)
                    report.advice_status = "completed"
                except Exception:
                    # Do not persist provider exceptions containing request data/credentials.
                    report.advice_status = "failed"
                    report.advice_error = "建议生成失败，请检查模型配置或稍后单独重试建议"
        _save_report(archive, config, state, report)
        archive.update_metadata(evaluation_status="completed", evaluation_error="")
    except Exception:
        archive.update_metadata(evaluation_status="failed", evaluation_error="报告生成失败，请检查归档配置并重试")
    finally:
        with _jobs_lock:
            _jobs.discard(archive.id)


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    """Start/resume once, then return immediately so the UI can poll progress."""
    archive = SessionArchive(request.session_id)
    if not archive.exists():
        raise ValueError("session not found")
    with _jobs_lock:
        metadata = archive.read_json("metadata.json", {})
        if metadata.get("status") not in ("completed", "failed"):
            raise ValueError("interview has not finished")
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        status = metadata.get("evaluation_status") or ""
        error = metadata.get("evaluation_error", "")
        retry = request.retry
        if retry == "advice" and report is None:
            raise ValueError("请先生成评分报告")
        # Explicit retries only affect a failed/partial stage. Polling never retries it.
        if retry == "advice" and report.advice_status != "failed":
            retry = None
        if retry == "score" and status != "failed" and report and report.jev and report.jev.available and not report.jev.partial:
            retry = None
        needs_work = bool(retry) or status not in {"completed", "failed"}
        if report and report.advice_status == "pending" and status != "failed":
            needs_work = True
        if archive.id in _jobs:
            status = "running"
        elif needs_work:
            archive.update_metadata(evaluation_status="running", evaluation_error="")
            _jobs.add(archive.id)
            try:
                threading.Thread(target=_generate_report, args=(archive, retry), daemon=True,
                                 name=f"final-report-{archive.id[:8]}").start()
            except Exception:
                _jobs.discard(archive.id)
                archive.update_metadata(evaluation_status="failed", evaluation_error="无法启动报告任务，请重试")
                raise
            status, error = "running", ""
        return EvaluateInterviewResponse(
            answers=report, turn_count=metadata.get("turn_count", 0), status=status or "completed", error=error,
        )
