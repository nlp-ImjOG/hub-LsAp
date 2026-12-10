"""Evaluate cumulative transcript snapshots during an active voice interview."""
import logging
from itertools import count
from threading import Lock
from time import monotonic

from models import InterviewDimensionScore, InterviewMinuteScore, JEVInterviewState

from .post_interview_scoring import DIMENSION_LABELS, score_live_dimensions


SCORE_INTERVAL_SECONDS = 60
SCORE_TIMEOUT_SECONDS = 12
logger = logging.getLogger(__name__)


class MinuteScoreRecorder:
    """Ensure that every started checkpoint is archived before a session closes."""

    def __init__(self, save):
        self._save = save
        self._lock = Lock()
        self._pending = None
        self._finished = False

    def begin(self, elapsed_seconds):
        with self._lock:
            if self._finished:
                return False
            self._pending = elapsed_seconds
            return True

    def publish(self, row):
        with self._lock:
            if self._finished:
                return
            self._pending = None
            self._write(row)

    def finish(self):
        with self._lock:
            self._finished = True
            if self._pending is not None:
                self._write(InterviewMinuteScore(elapsed_seconds=self._pending, status="interrupted"))
                self._pending = None

    def _write(self, row):
        try:
            self._save(row)
        except OSError as exc:
            logger.warning("Could not archive minute score (%s)", type(exc).__name__)


def record_minute_scores(*, started_at, closed, snapshot, recorder, state, client, api_key):
    """Run on a dedicated thread and archive at most one result per checkpoint."""
    candidate_turns = 0
    for elapsed_seconds in count(SCORE_INTERVAL_SECONDS, SCORE_INTERVAL_SECONDS):
        cutoff = started_at + elapsed_seconds
        if closed.wait(max(0, cutoff - monotonic())) or not recorder.begin(elapsed_seconds):
            return

        transcript = snapshot(cutoff)
        new_candidate_turns = sum(row["role"] == "user" for row in transcript)
        if new_candidate_turns == candidate_turns:
            recorder.publish(InterviewMinuteScore(elapsed_seconds=elapsed_seconds, status="no_new_answer"))
            continue
        candidate_turns = new_candidate_turns

        scores = {}
        if api_key:
            request_state = JEVInterviewState(
                job_description=state.job_description,
                candidate_resume=state.candidate_resume,
                evaluation_criteria=state.evaluation_criteria,
                transcript=transcript,
            )
            try:
                scores = score_live_dimensions(client=client, state=request_state, api_key=api_key)
            except (OSError, ValueError) as exc:
                logger.warning("Could not evaluate minute score (%s)", type(exc).__name__)
        dimensions = [
            InterviewDimensionScore(dimension=label, score=scores[key].score)
            for key, label in DIMENSION_LABELS.items() if key in scores
        ]
        complete = len(dimensions) == len(DIMENSION_LABELS)
        recorder.publish(InterviewMinuteScore(
            elapsed_seconds=elapsed_seconds,
            status="scored" if complete else "partial" if dimensions else "unavailable",
            overall_score=round(sum(item.score for item in dimensions) / len(dimensions), 1) if complete else None,
            dimension_scores=dimensions,
        ))
