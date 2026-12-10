"""对外统一入口：ChatService.chat(session_id, text)。"""

from __future__ import annotations

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from .agents import AgentResponder, QwenAgentResponder
from .config import Settings, get_settings
from .graph import build_graph
from .jev import HttpJevClassifier, JevClassifier
from .schemas import SERVICE_ERROR_REPLY, ChatResult, Classification


class ChatService:
    """把 Jev 分类、LangGraph 路由和 Qwen 回复组装成一个同步接口。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        jev: JevClassifier | None = None,
        responder: AgentResponder | None = None,
        checkpointer: object | None = None,
    ) -> None:
        self.settings = settings or get_settings()

        if jev is None:
            jev = HttpJevClassifier(
                base_url=self.settings.jev_base_url,
                api_key=self.settings.api_key,
                model=self.settings.jev_model,
                threshold=self.settings.jev_shopping_threshold,
                timeout_seconds=self.settings.jev_timeout_seconds,
                max_retries=self.settings.jev_max_retries,
            )
        if responder is None:
            responder = QwenAgentResponder(self.settings)

        self._graph = build_graph(
            jev=jev,
            responder=responder,
            max_history_messages=self.settings.max_history_messages,
            checkpointer=checkpointer or InMemorySaver(),
        )

    def chat(self, session_id: str, text: str) -> ChatResult:
        text = (text or "").strip()
        if not text:
            return ChatResult(reply="请输入问题。", route="error", error="空输入")
        if not session_id:
            return ChatResult(
                reply=SERVICE_ERROR_REPLY, route="error", error="缺少 session_id"
            )

        try:
            final = self._graph.invoke(
                {"messages": [HumanMessage(content=text)]},
                config={"configurable": {"thread_id": session_id}},
            )
        except Exception as exc:  # noqa: BLE001 - 保证界面拿到可读结果
            return ChatResult(
                reply=SERVICE_ERROR_REPLY,
                route="error",
                error=f"{type(exc).__name__}: {exc}",
            )

        classification: Classification | None = None
        raw_classification = final.get("classification")
        if raw_classification:
            try:
                classification = Classification(**raw_classification)
            except Exception:  # noqa: BLE001 - 契约异常不影响主回复
                classification = None

        return ChatResult(
            reply=final.get("reply") or SERVICE_ERROR_REPLY,
            route=final.get("route") or "error",
            classification=classification,
            error=final.get("error"),
        )
