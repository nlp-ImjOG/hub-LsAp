"""对话编排：购物门禁 → 意图分类 → 分派 Agent → 归档。"""
import time

from agent import CATEGORY_LABELS, IntentRouter, ShoppingGuard, build_agents, not_shopping_reply
from agent.base import ChatLLM, JEVClient
from config import settings
from models import ChatResponse
from storage.archive import SessionArchive, archive_root, new_session_id


class ChatService:
    """一次问答的完整业务链路，依赖通过构造注入，便于测试替换。"""

    def __init__(self, *, guard, intent_router, agents, root, history_limit: int = 10):
        self._guard = guard
        self._router = intent_router
        self._agents = agents
        self._root = root
        self._history_limit = history_limit

    def handle(self, message: str, session_id: str = "") -> ChatResponse:
        message = str(message or "").strip()
        if not message:
            raise ValueError("消息不能为空")
        session_id = (session_id or "").strip() or new_session_id()
        archive = SessionArchive(self._root, session_id)

        history = [
            {"role": item.get("role"), "text": item.get("text")}
            for item in archive.messages()[-self._history_limit:]
        ]
        archive.append(role="user", text=message)

        started = time.time()
        if not self._guard.is_shopping(message, history):
            answer = not_shopping_reply()
            category = "out_of_scope"
            agent_name = ""
        else:
            category = self._router.classify(message, history)
            agent = self._agents[category]
            answer = agent.reply(message, history)
            agent_name = agent.name

        latency_ms = int((time.time() - started) * 1000)
        archive.append(
            role="assistant",
            text=answer,
            category=category,
            agent=agent_name,
            latency_ms=latency_ms,
        )
        return ChatResponse(
            session_id=session_id,
            answer=answer,
            is_shopping=category != "out_of_scope",
            category=category,
            agent=agent_name or "-",
            latency_ms=latency_ms,
        )


def build_default_service() -> ChatService:
    """按 .env 配置组装真实的 JEV、DeepSeek 与四类 Agent。"""
    jev = JEVClient(
        url=settings.jev_url,
        model=settings.jev_model,
        api_key=settings.jev_api_key,
    )
    llm = ChatLLM(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
    )
    return ChatService(
        guard=ShoppingGuard(jev),
        intent_router=IntentRouter(jev),
        agents=build_agents(llm, history_limit=settings.history_limit),
        root=archive_root(settings.data_dir),
        history_limit=settings.history_limit,
    )


__all__ = ["CATEGORY_LABELS", "ChatService", "build_default_service"]
