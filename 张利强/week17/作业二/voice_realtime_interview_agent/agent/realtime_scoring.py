"""Stateless per-window realtime scoring used during the live interview."""
from models import JEVInterviewState, JEVQuestionDefinition, JEVStageResult

from .post_interview_scoring import DIMENSION_LABELS, DIMENSIONS, normalize_score_answers
from utils.time import now_iso


LOW_SCORE_THRESHOLD = 70
HIGH_SCORE_THRESHOLD = 80

TEMPLATE_ADVICE = {
    "job_match": "对照岗位要求补充最相关的项目经历，说明职责、结果与岗位的对应关系。",
    "professional_skill": "把关键方案、技术取舍和边界条件讲清楚，再补上结果。",
    "evidence": "补充具体数据、本人行动和可核实的细节，避免只给结论。",
    "structure": "按背景—行动—结果组织回答，先给结论再展开。",
    "communication": "先给结论，再分层说明，减少重复和无关铺垫。",
}


class RealtimeScoringError(RuntimeError):
    """Raised when a realtime scoring window cannot produce usable scores."""


def build_realtime_questions() -> dict[str, JEVQuestionDefinition]:
    """Build the same five dimension questions used by the final report."""
    questions = {}
    for key, dimension in DIMENSIONS.items():
        questions[key] = JEVQuestionDefinition(
            type="score",
            instructions=dimension["instruction"] + "只依据本次窗口内可观察到的岗位相关表现，不考虑个人敏感属性。",
            criteria=dimension["criteria"],
        )
    return questions


def score_realtime(*, client, state, api_key: str) -> JEVStageResult:
    """Score five dimensions from one transcript window with a single JEV call."""
    normalized_state = JEVInterviewState.model_validate(state)
    payload, error = client.request(
        state=normalized_state,
        questions=build_realtime_questions(),
        api_key=api_key,
    )
    if error:
        return JEVStageResult(errors=[error], aborted=True)
    result = JEVStageResult(scores=normalize_score_answers(payload.answers))
    result.model = payload.model or getattr(client, "model", None)
    if payload.request_id:
        result.request_ids.append(payload.request_id)
    if payload.latency_ms is not None:
        result.latencies.append(payload.latency_ms)
    missing = sorted(set(DIMENSIONS) - set(result.scores))
    if missing:
        result.errors.append("缺少评分项：" + ", ".join(DIMENSION_LABELS[key] for key in missing))
    return result


def _score_value(score) -> float:
    value = getattr(score, "score", score)
    return float(value)


def template_comment(scores: dict) -> str:
    """Describe the weakest or strongest dimension without calling a text model."""
    if not scores:
        return "本轮暂无可用评分，继续围绕岗位要求展开。"
    values = {key: _score_value(value) for key, value in scores.items() if key in DIMENSION_LABELS}
    if not values:
        return "本轮暂无可用评分，继续围绕岗位要求展开。"
    lowest_key = min(values, key=values.get)
    lowest = values[lowest_key]
    if lowest < LOW_SCORE_THRESHOLD:
        return (
            f"本轮「{DIMENSION_LABELS[lowest_key]}」偏弱（{lowest:g}）："
            f"{TEMPLATE_ADVICE[lowest_key]}"
        )
    highest_key = max(values, key=values.get)
    highest = values[highest_key]
    if highest >= HIGH_SCORE_THRESHOLD:
        return f"本轮「{DIMENSION_LABELS[highest_key]}」表现较好（{highest:g}），保持这个节奏。"
    overall = round(sum(values.values()) / len(values), 1)
    return f"本轮整体平稳（{overall:g}），继续围绕岗位要求展开。"


def build_realtime_record(*, index: int, entries: list[dict], stage: JEVStageResult, ts: str | None = None) -> dict:
    """Turn one JEV stage result into the record persisted to live_scores.jsonl."""
    entries = entries or []
    scores = []
    for key, label in DIMENSION_LABELS.items():
        if key in stage.scores:
            scores.append({"key": key, "label": label, "score": stage.scores[key].score})
    values = [item["score"] for item in scores if item["score"] is not None]
    overall = round(sum(values) / len(values), 1) if values else None
    start_ts = entries[0].get("ts", "") if entries else ""
    end_ts = entries[-1].get("ts", "") if entries else ""
    return {
        "index": index,
        "ts": ts or now_iso(),
        "window_entries": len(entries),
        "window_start_ts": start_ts,
        "window_end_ts": end_ts,
        "scores": scores,
        "overall": overall,
        "comment": template_comment(stage.scores),
        "comment_source": "template",
        "partial": bool(set(DIMENSIONS) - set(stage.scores) or stage.errors),
        "error": "; ".join(stage.errors),
    }


class RealtimeScorer:
    """Score one incremental transcript window against the interview context."""

    def __init__(
        self,
        *,
        client,
        api_key: str,
        job_description: str = "",
        candidate_resume: str = "",
        evaluation_criteria: str = "",
        min_entries: int = 2,
    ):
        self.client = client
        self.api_key = api_key
        self.job_description = job_description
        self.candidate_resume = candidate_resume
        self.evaluation_criteria = evaluation_criteria
        self.min_entries = max(1, int(min_entries or 1))

    def score_window(self, entries: list[dict], index: int = 1) -> dict:
        entries = entries or []
        candidate_turns = [item for item in entries if item.get("role") == "user"]
        if len(candidate_turns) < self.min_entries:
            raise RealtimeScoringError("窗口内候选人发言不足")
        stage = score_realtime(
            client=self.client,
            state=JEVInterviewState(
                job_description=self.job_description,
                candidate_resume=self.candidate_resume,
                evaluation_criteria=self.evaluation_criteria,
                transcript=entries,
            ),
            api_key=self.api_key,
        )
        if not stage.scores:
            raise RealtimeScoringError("; ".join(stage.errors) or "JEV 未返回可用维度评分")
        return build_realtime_record(index=index, entries=entries, stage=stage)


__all__ = [
    "RealtimeScorer",
    "RealtimeScoringError",
    "build_realtime_questions",
    "build_realtime_record",
    "score_realtime",
    "template_comment",
]
