"""JEV decision-model 的请求与响应模型（只保留 choice 分类所需字段）。"""
from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class JEVQuestion(BaseModel):
    """一道判定题：choice 用于枚举分类，score 用于打分。"""

    type: str
    instructions: str
    criteria: Union[list[str], dict[str, str]]


class JEVRequest(BaseModel):
    model: str
    state: dict[str, Any]
    questions: dict[str, JEVQuestion]


class JEVRawAnswer(BaseModel):
    """单题原始答案；上游可能返回额外字段，统一忽略。"""

    model_config = ConfigDict(extra="ignore")

    type: Optional[str] = None
    choice: Optional[str] = None
    score: Optional[float] = None
    confidence: Optional[float] = None
    probabilities: Any = None


class JEVResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    answers: dict[str, JEVRawAnswer] = Field(default_factory=dict)
    model: Optional[str] = None
    request_id: Optional[str] = None
    latency_ms: Optional[Union[int, float]] = None
