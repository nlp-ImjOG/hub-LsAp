"""云端调用层：Jev 决策模型（System One）与千问对话生成。

两条链路都走阿里云千问AI平台 / 百炼，同一个 base_url、同一个 API Key。
"""
from __future__ import annotations

import os
import time
from typing import Any

import requests
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()  # 必须在读取下面的环境变量之前执行

BASE_URL = os.getenv("QWEN_BASE_URL", "https://maas.qianwenaiapi.com/compatible-mode/v1")
DECISION_MODEL = os.getenv("DECISION_MODEL", "decision-model")
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3.8-flash")
TIMEOUT = 60


def api_key() -> str:
    key = os.getenv("DASHSCOPE_API_KEY")
    if not key:
        raise RuntimeError("未设置环境变量 DASHSCOPE_API_KEY（千问AI平台 API Key）")
    return key


def post_json(path: str, payload: dict) -> dict:
    """POST 到 base_url + path，429/529/5xx 退避重试。"""
    url = BASE_URL.rstrip("/") + path
    headers = {"Authorization": f"Bearer {api_key()}", "Content-Type": "application/json"}
    for attempt in range(3):
        resp = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT)
        if resp.status_code in (429, 500, 503, 529) and attempt < 2:
            time.sleep(2**attempt)
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"{url} 返回 {resp.status_code}: {resp.text[:500]}")
        return resp.json()
    raise RuntimeError(f"{url} 重试后仍失败")


class JevClient:
    """Jev / 决策模型客户端：一次前向返回多个类型化判定，不生成文本。"""

    def __init__(self, model: str = DECISION_MODEL):
        self.model = model

    def decide(self, state, questions: dict) -> dict:
        """返回 {问题id: 答案}，答案形如 {"type","choice|noul|score","confidence","probabilities"}。"""
        body = {"model": self.model, "state": state, "questions": questions}
        return post_json("/systemone", body)["answers"]


_client: OpenAI | None = None


def chat(messages: Any, temperature: float = 0.3) -> str:
    """千问对话生成（OpenAI 兼容协议），用于各 Agent 的回复。"""
    global _client
    if _client is None:
        _client = OpenAI(api_key=api_key(), base_url=BASE_URL)
    resp = _client.chat.completions.create(
        model=CHAT_MODEL, messages=messages, temperature=temperature
    )
    return resp.choices[0].message.content or ""
