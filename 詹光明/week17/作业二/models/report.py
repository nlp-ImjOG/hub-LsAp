"""Interview evaluation report data models."""
from typing import Any, Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel
from .jev import JEVResult


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class InterviewQuestionResult(BaseModel):
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None
    advice: Optional[str] = None


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None

    # 面试结束后建议 Agent 的结构化输出
    summary: Optional[str] = None
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    practice_plan: list[str] = Field(default_factory=list)
    recommendation: Optional[str] = None
    advice_available: bool = False
    advice_error: Optional[str] = None


class LiveEvaluation(FlexibleModel):
    """一次实时评分的原始结果，成功时才写入归档。"""

    available: bool
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    latency_ms: Optional[Union[int, float]] = None
    error: str = ""


class LiveEvaluationRecord(FlexibleModel):
    """写入 live_evaluations.jsonl 的一条分钟级评分记录。"""

    ts: str
    minute: int
    elapsed_seconds: float
    turn_count: int
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    latency_ms: Optional[Union[int, float]] = None


class InterviewQuestionAdvice(BaseModel):
    index: int
    advice: str


class InterviewAdvice(BaseModel):
    """建议 Agent 的结构化输出。"""

    summary: str
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    practice_plan: list[str] = Field(default_factory=list)
    recommendation: str = ""
    question_advice: list[InterviewQuestionAdvice] = Field(default_factory=list)


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

