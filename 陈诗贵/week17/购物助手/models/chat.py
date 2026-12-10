"""对话接口的请求/响应模型，以及历史查询结构。"""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["out_of_scope", "pre_sale", "after_sale", "logistics", "return_exchange"]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    session_id: str = ""


class ChatResponse(BaseModel):
    ok: bool = True
    session_id: str
    answer: str
    is_shopping: bool
    category: Category
    agent: str
    latency_ms: int


class HistoryItem(BaseModel):
    session_id: str
    updated_at: str
    message_count: int
    last_message: str


class HistoryList(BaseModel):
    ok: bool = True
    items: list[HistoryItem] = Field(default_factory=list)


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    category: Optional[str] = None
    agent: Optional[str] = None
    ts: Optional[str] = None
    latency_ms: Optional[int] = None


class HistoryDetail(BaseModel):
    ok: bool = True
    session_id: str
    messages: list[HistoryMessage] = Field(default_factory=list)
