"""LangGraph 编排：Jev 分类 → 按类型路由到对应 Agent → 组装回复。"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from .agents import AGENTS, AgentResponder
from .jev import JevClassifier, JevError
from .schemas import AGENT_ERROR_REPLY, SERVICE_ERROR_REPLY, UNKNOWN_REPLY


class ChatState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    classification: dict[str, Any] | None
    route: str
    reply: str
    error: str | None


def _content_to_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "".join(parts)
    return str(content)


def _format_dialogue(messages: list[BaseMessage]) -> str:
    lines: list[str] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            role = "用户"
        elif isinstance(message, AIMessage):
            role = "助手"
        else:
            role = "系统"
        lines.append(f"{role}：{_content_to_text(message.content)}")
    return "\n".join(lines)


def _error_state(reason: str) -> dict[str, Any]:
    return {
        "classification": None,
        "route": "error",
        "reply": SERVICE_ERROR_REPLY,
        "error": reason,
    }


def _make_classify(jev: JevClassifier, max_history_messages: int):
    def classify(state: ChatState) -> dict[str, Any]:
        messages = state.get("messages") or []
        if not messages:
            return _error_state("没有用户消息")

        latest_question = _content_to_text(messages[-1].content)
        history = messages[:-1]
        if max_history_messages > 0:
            history = history[-max_history_messages:]

        try:
            result = jev.classify(_format_dialogue(history), latest_question)
        except JevError as exc:
            return _error_state(str(exc))
        except Exception as exc:  # noqa: BLE001 - 图节点必须兜底，避免整页崩溃
            return _error_state(f"{type(exc).__name__}: {exc}")

        if not result.is_shopping:
            route = "unknown"
        elif result.category in AGENTS:
            route = result.category
        else:
            return _error_state(f"非法分类结果：{result.category!r}")

        return {
            "classification": result.model_dump(),
            "route": route,
            "error": None,
        }

    return classify


def _make_agent_node(responder: AgentResponder, agent_key: str):
    def run_agent(state: ChatState) -> dict[str, Any]:
        messages = state.get("messages") or []
        try:
            reply = responder.respond(agent_key, messages)
        except Exception as exc:  # noqa: BLE001
            return {
                "reply": AGENT_ERROR_REPLY,
                "error": f"{type(exc).__name__}: {exc}",
            }
        return {"reply": reply, "error": None}

    return run_agent


def _unknown_node(state: ChatState) -> dict[str, Any]:
    return {"reply": UNKNOWN_REPLY}


def _error_node(state: ChatState) -> dict[str, Any]:
    return {"reply": SERVICE_ERROR_REPLY}


def _finalize(state: ChatState) -> dict[str, Any]:
    reply = state.get("reply") or SERVICE_ERROR_REPLY
    return {"messages": [AIMessage(content=reply)]}


def _route_after_classify(state: ChatState) -> str:
    route = state.get("route") or "error"
    if route in AGENTS or route in {"unknown", "error"}:
        return route
    return "error"


def build_graph(
    *,
    jev: JevClassifier,
    responder: AgentResponder,
    max_history_messages: int = 12,
    checkpointer: object | None = None,
):
    """构建并编译状态图。

    依赖通过参数注入，测试时可以传入假 Jev / 假 Agent，无需访问网络。
    """

    builder = StateGraph(ChatState)

    builder.add_node("classify", _make_classify(jev, max_history_messages))
    builder.add_node("unknown", _unknown_node)
    builder.add_node("error", _error_node)
    for key in AGENTS:
        builder.add_node(key, _make_agent_node(responder, key))
    builder.add_node("finalize", _finalize)

    builder.add_edge(START, "classify")

    route_map = {key: key for key in AGENTS}
    route_map.update({"unknown": "unknown", "error": "error"})
    builder.add_conditional_edges("classify", _route_after_classify, route_map)

    for key in AGENTS:
        builder.add_edge(key, "finalize")
    builder.add_edge("unknown", "finalize")
    builder.add_edge("error", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer or InMemorySaver())
