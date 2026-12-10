"""Interview evaluation report data models."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel
from .jev import JEVResult


MINUTE_SCORES_FILE = "minute_scores.jsonl"


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class InterviewQuestionResult(BaseModel):
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None


class InterviewMinuteScore(BaseModel):
    elapsed_seconds: int
    status: Literal["scored", "partial", "no_new_answer", "unavailable", "interrupted"]
    overall_score: Optional[float] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)


class InterviewAdviceItem(BaseModel):
    title: str
    observation: str
    practice: str
    evidence: str
    evidence_at: Optional[str] = None


class InterviewAdvice(BaseModel):
    status: Literal["generated", "insufficient_evidence", "unavailable"]
    items: list[InterviewAdviceItem] = Field(default_factory=list)


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    minute_scores: list[InterviewMinuteScore] = Field(default_factory=list)
    advice: Optional[InterviewAdvice] = None
    jev: Optional[JEVResult] = None


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

