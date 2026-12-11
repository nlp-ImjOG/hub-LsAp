"""Interview evaluation report data models."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel
from .jev import JEVResult


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class AdviceEvidence(BaseModel):
    turn_id: int = Field(ge=1)
    quote: str = Field(min_length=1)


class InterviewAdviceItem(BaseModel):
    title: str
    observation: str
    action: str
    evidence: list[AdviceEvidence] = Field(min_length=1)


class InterviewQuestionAdvice(BaseModel):
    question_index: int = Field(ge=1)
    missing_points: list[str]
    answer_outline: str
    evidence: list[AdviceEvidence] = Field(min_length=1)


class InterviewAdvice(BaseModel):
    summary: str
    strengths: list[InterviewAdviceItem]
    improvements: list[InterviewAdviceItem] = Field(max_length=3)
    question_advice: list[InterviewQuestionAdvice]
    exercises: list[str]


class InterviewQuestionResult(BaseModel):
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None
    advice: Optional[InterviewAdvice] = None
    advice_status: Literal["pending", "running", "completed", "failed", "unavailable"] = "pending"
    advice_error: str = ""


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)
    elapsed_seconds: float = 0
    transcript_count: int = 0
    status: str = "completed"
    message: str = ""

