"""面试进行中的 JEV 五维过程性评分；口径与最终评分一致，仅作用于部分转写。"""
from models import JEVInterviewState, ProgressDimensionScore, ProgressScoresRecord

from .base.jev_client import JEVClient
from .post_interview_scoring import (
    DIMENSIONS,
    equal_weight_overall,
    normalize_scores,
    score_item,
)

# 部分转写评分的口径说明：避免 JEV 因对话不完整而套用最低档。
PROGRESS_SCORE_INSTRUCTION_PREFIX = (
    "这是面试进行中的过程性评分，只基于当前已完成的部分对话。面试尚未结束、多数题目可能还没问到，"
    "不要因为对话不完整就套用最低档；只就已有回答所能体现的水平打分。"
)


def progress_score_questions():
    """五个维度的 typed score questions；单次请求 5 题，远低于 JEV 16 题上限。"""
    return {
        key: score_item(
            PROGRESS_SCORE_INSTRUCTION_PREFIX
            + dimension["instruction"]
            + "只依据转写中可观察到的岗位相关表现，不考虑个人敏感属性。",
            dimension["criteria"],
        )
        for key, dimension in DIMENSIONS.items()
    }


def score_transcript_progress(
    *,
    client: JEVClient,
    state: JEVInterviewState,
    api_key: str,
    elapsed_seconds: float,
    interval_seconds: int,
) -> ProgressScoresRecord:
    """对部分转写做一轮过程性评分；请求失败返回 available=False 的记录而非抛异常。"""
    payload, error = client.request(state=state, questions=progress_score_questions(), api_key=api_key)
    if error:
        return ProgressScoresRecord(
            available=False,
            error=error,
            elapsed_seconds=elapsed_seconds,
            interval_seconds=interval_seconds,
        )
    scores = normalize_scores(payload.answers)
    return ProgressScoresRecord(
        available=bool(scores),
        overall=equal_weight_overall(scores),
        scores={
            key: ProgressDimensionScore(score=item.score, confidence=item.confidence)
            for key, item in scores.items()
        },
        model=payload.model or "",
        request_id=payload.request_id or "",
        elapsed_seconds=elapsed_seconds,
        interval_seconds=interval_seconds,
        error="" if scores else "JEV 未返回可用维度评分",
    )


__all__ = ["PROGRESS_SCORE_INSTRUCTION_PREFIX", "progress_score_questions", "score_transcript_progress"]
