"""Jev 决策模型客户端。

一次 systemone 请求同时问两个问题：

- ``is_shopping``：noul，返回「是」的概率；
- ``category``：choice，四选一（售前 / 售后 / 物流 / 退换货）。

决策模型只返回结构化结果，不生成文本。
"""

from __future__ import annotations

import time
from typing import Any, Protocol

import httpx

from .schemas import CATEGORY_LABELS, Classification


class JevError(RuntimeError):
    """Jev 调用失败或响应结构不符合预期。"""


class JevClassifier(Protocol):
    def classify(self, recent_dialogue: str, latest_question: str) -> Classification:
        """返回一次分类结果；失败时抛 JevError。"""


_IS_SHOPPING_INSTRUCTIONS = (
    "用户最新问题是否与购物相关？购物相关包括商品咨询、价格、购买、"
    "订单、物流、售后、退换货等；闲聊、常识、新闻、天气、编程等一律不算。"
)

_CATEGORY_INSTRUCTIONS = (
    "若问题与购物相关，将其分到唯一类型；判断时优先看用户最新问题，"
    "必要时结合最近对话。"
)

_CATEGORY_CRITERIA = {
    "presales": "售前：商品功能、规格、价格、优惠、库存、购买建议",
    "aftersales": "售后：已购商品的质量、使用、维修、投诉",
    "logistics": "物流：发货、配送时效、快递单号、签收异常",
    "returns": "退换货：退货、换货、退款、七天无理由、运费",
}


class HttpJevClassifier:
    """基于 httpx 的 Jev 客户端，失败时按指数退避重试。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        threshold: float,
        timeout_seconds: float,
        max_retries: int,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/systemone"
        self._api_key = api_key
        self._model = model
        self._threshold = threshold
        self._timeout = timeout_seconds
        self._max_retries = max(0, max_retries)

    def classify(self, recent_dialogue: str, latest_question: str) -> Classification:
        body = {
            "model": self._model,
            "state": {
                "recent_dialogue": recent_dialogue,
                "latest_question": latest_question,
            },
            "questions": {
                "is_shopping": {
                    "type": "noul",
                    "instructions": _IS_SHOPPING_INSTRUCTIONS,
                },
                "category": {
                    "type": "choice",
                    "instructions": _CATEGORY_INSTRUCTIONS,
                    "criteria": _CATEGORY_CRITERIA,
                },
            },
        }

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = httpx.post(
                    self._url,
                    json=body,
                    headers=headers,
                    timeout=self._timeout,
                )
                response.raise_for_status()
                return self._parse(response.json())
            except httpx.HTTPStatusError as exc:
                last_error = exc
                status = exc.response.status_code
                # 4xx 通常是 Key/参数问题，重试没有意义；429 限流除外。
                if 400 <= status < 500 and status != 429:
                    break
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                last_error = exc

            if attempt < self._max_retries:
                time.sleep(0.5 * (2**attempt))

        raise JevError(
            f"Jev 调用失败（{type(last_error).__name__}）：{last_error}"
        ) from last_error

    def _parse(self, data: Any) -> Classification:
        if not isinstance(data, dict):
            raise JevError("Jev 响应不是 JSON 对象")

        answers = data.get("answers")
        if not isinstance(answers, dict):
            raise JevError("Jev 响应缺少 answers")

        shopping_answer = answers.get("is_shopping")
        category_answer = answers.get("category")
        if not isinstance(shopping_answer, dict):
            raise JevError("Jev 响应缺少 is_shopping")
        if not isinstance(category_answer, dict):
            raise JevError("Jev 响应缺少 category")

        probability = float(shopping_answer["noul"])
        if not 0.0 <= probability <= 1.0:
            raise JevError(f"is_shopping 概率超出范围：{probability}")

        category = category_answer.get("choice")
        if category not in CATEGORY_LABELS:
            raise JevError(f"非法分类结果：{category!r}")

        confidence = category_answer.get("confidence")
        confidence = float(confidence) if confidence is not None else None

        raw_probabilities = category_answer.get("probabilities") or {}
        if not isinstance(raw_probabilities, dict):
            raise JevError("category.probabilities 格式错误")
        probabilities = {
            key: float(value)
            for key, value in raw_probabilities.items()
            if key in CATEGORY_LABELS
        }

        latency = data.get("latency_ms")
        latency = float(latency) if isinstance(latency, (int, float)) else None

        return Classification(
            shopping_probability=probability,
            is_shopping=probability >= self._threshold,
            threshold=self._threshold,
            category=category,
            category_confidence=confidence,
            category_probabilities=probabilities,
            latency_ms=latency,
        )
