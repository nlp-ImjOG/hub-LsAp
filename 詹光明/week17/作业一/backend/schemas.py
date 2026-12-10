"""数据契约与固定文案。"""

from __future__ import annotations

from pydantic import BaseModel, Field

# 作业要求：非购物问题回答「不知道」。
UNKNOWN_REPLY = "不知道"
SERVICE_ERROR_REPLY = "抱歉，服务暂时不可用，请稍后再试。"
AGENT_ERROR_REPLY = "抱歉，回复生成失败，请稍后再试。"

CATEGORY_LABELS: dict[str, str] = {
    "presales": "售前",
    "aftersales": "售后",
    "logistics": "物流",
    "returns": "退换货",
}

ROUTE_LABELS: dict[str, str] = {
    **CATEGORY_LABELS,
    "unknown": "非购物",
    "error": "服务异常",
}


class Classification(BaseModel):
    """Jev 决策模型的分类结果。"""

    shopping_probability: float
    is_shopping: bool
    threshold: float
    category: str | None = None
    category_confidence: float | None = None
    category_probabilities: dict[str, float] = Field(default_factory=dict)
    latency_ms: float | None = None


class ChatResult(BaseModel):
    """一次对话调用的完整结果。"""

    reply: str
    route: str
    classification: Classification | None = None
    error: str | None = None
