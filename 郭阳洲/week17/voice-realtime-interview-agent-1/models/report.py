"""Interview evaluation report data models."""
from typing import Any, Literal, Optional, Union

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


class LiveInterviewScore(BaseModel):
    minute: int = Field(ge=1)
    status: Literal["scored", "no_new_answer", "unavailable"]
    overall_score: float | None = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    partial: bool = False


class CoachingStrength(BaseModel):
    observation: str
    evidence: str


class CoachingImprovement(CoachingStrength):
    action: str


class InterviewCoaching(BaseModel):
    strengths: list[CoachingStrength]
    improvements: list[CoachingImprovement]
    practice_question: str


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None
    coaching: InterviewCoaching | None = None


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

