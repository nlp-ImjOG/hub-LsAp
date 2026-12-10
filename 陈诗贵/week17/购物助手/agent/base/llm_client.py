"""DeepSeek（OpenAI 协议）聊天客户端，供四类回复 Agent 共用。"""
from openai import OpenAI


class LLMError(RuntimeError):
    """大模型调用失败时抛出。"""


class ChatLLM:
    """对 openai SDK 的最小封装：一次调用返回一段回复文本。"""

    def __init__(self, *, api_key: str, base_url: str, model: str, timeout: float = 60):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.timeout = timeout

    def chat(self, *, system_prompt: str, question: str, history=None) -> str:
        """按「系统提示 + 历史 + 本轮问题」生成回复。"""
        if not self.api_key:
            raise LLMError("未配置 DS_API_KEY / OPENAI_API_KEY")
        messages = [{"role": "system", "content": system_prompt}]
        for item in history or []:
            role = "assistant" if item.get("role") == "assistant" else "user"
            text = str(item.get("text") or "").strip()
            if text:
                messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": question})

        try:
            client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)
            result = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.5,
            )
        except Exception as exc:  # 网络、鉴权、限流等统一收敛
            raise LLMError(f"大模型调用失败：{exc}") from exc

        content = (result.choices[0].message.content or "").strip()
        if not content:
            raise LLMError("大模型返回了空回复")
        return content
