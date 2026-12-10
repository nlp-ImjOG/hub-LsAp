"""Score the cumulative transcript on fixed deadlines off the voice path."""
import logging
import threading
import time

from agent.base.jev_client import JEVClient
from agent.post_interview_scoring import DIMENSION_LABELS, score_live_dimensions
from config import JEV_BYPASS_PROXY, JEV_MODEL, JEV_URL, jev_api_key
from models import ArchivedEvaluationRecord, JEVInterviewState, LiveInterviewScore
from utils.time import now_iso
from .report import summarize_dimension_scores


logger = logging.getLogger(__name__)
LIVE_SCORE_INTERVAL_SECONDS = 60


def start_live_evaluation(session, started_at: float) -> None:
    worker = threading.Thread(target=_run_live_evaluation, args=(session, started_at), daemon=True)
    try:
        worker.start()
    except RuntimeError:
        logger.exception("Could not start live evaluation for session %s", session.id)


def _run_live_evaluation(session, started_at: float) -> None:
    client = JEVClient(url=JEV_URL, model=JEV_MODEL, bypass_proxy=JEV_BYPASS_PROXY)
    api_key = jev_api_key()
    minute = 1
    previous_answer_count = 0
    while True:
        deadline = started_at + minute * LIVE_SCORE_INTERVAL_SECONDS
        if session.closed.wait(max(0, deadline - time.monotonic())):
            return

        transcript = session.completed_transcript(deadline)
        answer_count = sum(item.role == "user" for item in transcript)
        if answer_count == previous_answer_count:
            stage = LiveInterviewScore(minute=minute, status="no_new_answer")
        else:
            stage = _evaluate_minute(
                minute=minute, state=JEVInterviewState(
                    job_description=session.config.topic,
                    evaluation_criteria=session.config.evaluation_criteria,
                    transcript=transcript,
                ),
                client=client, api_key=api_key,
            )
        previous_answer_count = answer_count

        payload = stage.model_dump(mode="json")
        record = ArchivedEvaluationRecord(ts=now_iso(), evaluation=payload)
        try:
            session.archive.append_jsonl("live_evaluations.jsonl", record)
        except OSError:
            logger.exception("Could not archive live evaluation for session %s", session.id)
        if not session.closed.is_set():
            session.emit("local.live_score", {"score": payload})
        minute += 1


def _evaluate_minute(*, minute: int, state: JEVInterviewState, client: JEVClient, api_key: str) -> LiveInterviewScore:
    try:
        scores = score_live_dimensions(client=client, state=state, api_key=api_key)
        dimensions, overall = summarize_dimension_scores(scores)
    except Exception as exc:
        logger.warning("Live evaluation request failed (%s)", type(exc).__name__)
        return LiveInterviewScore(minute=minute, status="unavailable")
    if overall is None:
        return LiveInterviewScore(minute=minute, status="unavailable")
    return LiveInterviewScore(
        minute=minute,
        status="scored",
        overall_score=overall,
        dimension_scores=dimensions,
        partial=len(dimensions) < len(DIMENSION_LABELS),
    )
