"""实时评分：基于当前完整转写调用 JEV 的 score 阶段。"""
from __future__ import annotations

from models import (
    DuplexSessionConfig,
    InterviewTranscriptEntry,
    JEVInterviewState,
    LiveEvaluation,
)

from .post_interview_scoring import (
    DIMENSION_LABELS,
    aggregate_dimension_scores,
    score_interview,
)


class LiveInterviewEvaluator:
    """只评 overall + 五个维度，不判断逐题状态，也不评逐题得分。"""

    def __init__(self, *, client, api_key: str):
        self._client = client
        self._api_key = api_key

    def evaluate(self, *, config: DuplexSessionConfig, transcript) -> LiveEvaluation:
        if not self._api_key:
            return LiveEvaluation(
                available=False,
                error="未配置 DASHSCOPE_API_KEY，实时评分不可用",
            )

        try:
            entries = [
                InterviewTranscriptEntry.model_validate(item)
                for item in transcript
            ]
            state = JEVInterviewState(
                job_description=config.topic,
                candidate_resume=config.resume,
                evaluation_criteria=config.evaluation_criteria,
                transcript=entries,
            )
            stage = score_interview(
                client=self._client,
                state=state,
                questions=[],
                statuses={},
                api_key=self._api_key,
                include_questions=False,
            )
        except Exception as exc:  # noqa: BLE001 - 实时评分失败不能影响通话
            return LiveEvaluation(
                available=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        dimension_scores = [
            {"dimension": label, "score": stage.scores[key].score}
            for key, label in DIMENSION_LABELS.items()
            if key in stage.scores
        ]
        model_overall = stage.scores.get("overall")
        overall_score = aggregate_dimension_scores(stage.scores)
        available = bool(dimension_scores)
        error = "; ".join(stage.errors) if stage.errors else ""
        if not available and not error:
            error = "JEV 未返回可用维度评分"

        return LiveEvaluation(
            available=available,
            overall_score=overall_score,
            model_overall_score=model_overall.score if model_overall else None,
            dimension_scores=dimension_scores,
            latency_ms=sum(stage.latencies) if stage.latencies else None,
            error=error,
        )


__all__ = ["LiveInterviewEvaluator"]
