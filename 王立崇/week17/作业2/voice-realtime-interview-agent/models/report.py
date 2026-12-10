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


class InterviewAdvice(BaseModel):
    """面试后建议 Agent 的结构化输出（面向候选人本人）。"""

    summary: str = Field(default="", description="一两句话概括本次面试整体表现")
    strengths: list[str] = Field(default_factory=list, description="表现较好的方面（2~4 条）")
    improvements: list[str] = Field(default_factory=list, description="需要改进的方面（2~4 条）")
    recommendation: str = Field(default="", description="给候选人的整体改进建议")


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None
    # 面试后建议（由 PostInterviewAdvisor 生成，未生成时为空）
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    recommendation: str = ""


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

