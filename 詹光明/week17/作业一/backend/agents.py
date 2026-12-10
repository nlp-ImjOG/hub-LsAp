"""四个购物 Agent 的定义与 Qwen 调用。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from langchain_core.messages import BaseMessage, SystemMessage

from .config import Settings
from .prompts import (
    AFTERSALES_PROMPT,
    LOGISTICS_PROMPT,
    PRESALES_PROMPT,
    RETURNS_PROMPT,
)


class AgentError(RuntimeError):
    """Agent 生成回复失败。"""


@dataclass(frozen=True)
class AgentSpec:
    key: str
    label: str
    system_prompt: str


AGENTS: dict[str, AgentSpec] = {
    "presales": AgentSpec("presales", "售前", PRESALES_PROMPT),
    "aftersales": AgentSpec("aftersales", "售后", AFTERSALES_PROMPT),
    "logistics": AgentSpec("logistics", "物流", LOGISTICS_PROMPT),
    "returns": AgentSpec("returns", "退换货", RETURNS_PROMPT),
}


class AgentResponder(Protocol):
    def respond(self, agent_key: str, messages: Sequence[BaseMessage]) -> str:
        """基于会话历史生成回复；失败时抛 AgentError。"""


class QwenAgentResponder:
    """通过 langchain-openai 调用千问的 OpenAI 兼容接口。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = None

    def _get_client(self):
        if self._client is None:
            from langchain_openai import ChatOpenAI

            self._client = ChatOpenAI(
                model=self._settings.qwen_model,
                base_url=self._settings.qwen_base_url,
                api_key=self._settings.api_key,
                temperature=self._settings.qwen_temperature,
                timeout=self._settings.qwen_timeout_seconds,
                max_retries=self._settings.qwen_max_retries,
            )
        return self._client

    def respond(self, agent_key: str, messages: Sequence[BaseMessage]) -> str:
        spec = AGENTS.get(agent_key)
        if spec is None:
            raise AgentError(f"未知的 Agent：{agent_key!r}")

        history = list(messages)
        if self._settings.max_history_messages > 0:
            history = history[-self._settings.max_history_messages :]

        prompt = [SystemMessage(content=spec.system_prompt), *history]
        try:
            response = self._get_client().invoke(prompt)
        except Exception as exc:  # noqa: BLE001 - 统一转成 AgentError 供图节点处理
            raise AgentError(f"Qwen 调用失败：{exc}") from exc

        text = _content_to_text(response.content).strip()
        if not text:
            raise AgentError("Qwen 返回了空回复")
        return text


def _content_to_text(content: object) -> str:
    """兼容字符串和 OpenAI 内容块列表两种返回格式。"""

    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content)
