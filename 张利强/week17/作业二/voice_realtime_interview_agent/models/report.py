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


class RealtimeScoreDimension(BaseModel):
    """One dimension's score inside a per-minute realtime score record."""

    key: str
    label: str
    score: Optional[Union[int, float]] = None


class InterviewRealtimeScore(FlexibleModel):
    """One realtime scoring tick produced during the live interview."""

    index: int
    ts: str = ""
    window_entries: int = 0
    window_start_ts: str = ""
    window_end_ts: str = ""
    scores: list[RealtimeScoreDimension] = Field(default_factory=list)
    overall: Optional[Union[int, float]] = None
    comment: str = ""
    comment_source: str = "template"
    partial: bool = False
    error: str = ""


class AdviceQuote(BaseModel):
    """A candidate quote whose timestamp was verified against the transcript."""

    ts: str = ""
    text: str


class AdviceItem(BaseModel):
    title: str
    detail: str
    action: str = ""
    quotes: list[AdviceQuote] = Field(default_factory=list)


class InterviewAdvice(FlexibleModel):
    """Post-interview coaching advice generated from the transcript."""

    available: bool = False
    summary: str = ""
    strengths: list[AdviceItem] = Field(default_factory=list)
    improvements: list[AdviceItem] = Field(default_factory=list)
    next_steps: list[AdviceItem] = Field(default_factory=list)
    citations_dropped: int = 0
    evidence_basis: Literal["full", "transcript_only"] = "transcript_only"
    model: str = ""
    error: str = ""


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None
    advice: Optional[InterviewAdvice] = None
    realtime_scores: list[InterviewRealtimeScore] = Field(default_factory=list)


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

