from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Route = Literal["presales", "aftersales", "logistics", "returns", "non_shopping", "clarify"]
DataNeed = Literal["none", "order_details", "logistics_status", "return_status"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Message(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class PendingQuery(StrictModel):
    route: Literal["aftersales", "logistics", "returns"]
    data_need: Literal["order_details", "logistics_status", "return_status"]

    @model_validator(mode="after")
    def check_permission(self):
        allowed = {
            "aftersales": {"order_details"},
            "logistics": {"order_details", "logistics_status"},
            "returns": {"order_details", "return_status"},
        }
        if self.data_need not in allowed[self.route]:
            raise ValueError("待补充查询与 Agent 权限不匹配")
        return self


class SessionContext(StrictModel):
    current_order_id: str | None = Field(default=None, pattern=r"^DEMO[0-9]{4,12}$")
    pending_query: PendingQuery | None = None


class ChatRequest(StrictModel):
    turn_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    message: str = Field(min_length=1, max_length=4000)
    history: list[Message] = Field(default_factory=list, max_length=200)
    context: SessionContext = Field(default_factory=SessionContext)

    @field_validator("message")
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("请输入问题")
        return value

    @field_validator("history")
    @classmethod
    def complete_turns(cls, value):
        if len(value) % 2 or any(m.role != ("user" if i % 2 == 0 else "assistant")
                                 for i, m in enumerate(value)):
            raise ValueError("历史必须由完整的 user/assistant 对话组成")
        return value[-20:]


class Decision(StrictModel):
    route: Route
    data_need: DataNeed
