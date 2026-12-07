"""Schema for a corridor fire-safety assessment."""

from typing import Literal

from pydantic import BaseModel, Field


class RiskAssessment(BaseModel):
    scene: Literal["corridor", "non_corridor", "uncertain"]
    risk_level: Literal["none", "low", "medium", "high", "not_applicable"]
    risk_label: str
    summary: str
    evidence: list[str] = Field(default_factory=list, max_length=8)
    recommendations: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)
    needs_manual_review: bool
