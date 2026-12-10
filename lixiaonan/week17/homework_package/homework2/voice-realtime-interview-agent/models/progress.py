"""进程内评分的归档记录与 SSE 事件载荷模型。"""
from typing import Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel


class ProgressDimensionScore(BaseModel):
    """单个维度的一次过程性评分（0–100 归一化）。"""
    score: Union[int, float]
    confidence: float = 0.0


class ProgressScoresRecord(FlexibleModel):
    """一轮过程性评分；既是 progress_scores.json 的列表项，也是 local.progress_score 事件载荷。"""
    ts: Optional[Union[int, float]] = None
    elapsed_seconds: Union[int, float] = 0
    interval_seconds: int = 60
    available: bool = False
    overall: Optional[Union[int, float]] = None
    scores: dict[str, ProgressDimensionScore] = Field(default_factory=dict)
    model: Optional[str] = None
    request_id: str = ""
    error: str = ""
