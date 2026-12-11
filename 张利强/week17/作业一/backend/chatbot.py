"""购物对话机器人：意图判断 → 分类路由 → 分类 Agent 生成回复。"""

import os

import requests
from openai import OpenAI

import config
import prompts


def _find_value(data, key):
    """在可能嵌套的响应里找到第一个 key 对应的值。"""
    if isinstance(data, dict):
        if key in data:
            return data[key]
        for value in data.values():
            found = _find_value(value, key)
            if found is not None:
                return found
    elif isinstance(data, list):
        for item in data:
            found = _find_value(item, key)
            if found is not None:
                return found
    return None


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_shopping(raw):
    """兼容 noul（概率浮点）与 choice（choice + probabilities）两种返回。"""
    if raw is None:
        return None
    if isinstance(raw, dict):
        if raw.get("noul") is not None:
            return _to_float(raw.get("noul"))
        probabilities = raw.get("probabilities")
        if isinstance(probabilities, dict) and config.SHOPPING_LABEL in probabilities:
            return _to_float(probabilities[config.SHOPPING_LABEL])
        if isinstance(raw.get("choice"), bool):
            return 1.0 if raw["choice"] else 0.0
        return None
    return _to_float(raw)


def _parse_decision(data):
    """把决策模型响应归一化为 (is_shopping, category, confidence)。"""
    shopping = _parse_shopping(_find_value(data, "is_shopping"))

    raw_category = _find_value(data, "category")
    category = confidence = None
    if isinstance(raw_category, dict):
        category = raw_category.get("choice")
        confidence = _to_float(raw_category.get("confidence"))
    elif isinstance(raw_category, str):
        category = raw_category

    return shopping, category, confidence


class ShoppingChatbot:
    def __init__(self, api_key=None, history=None):
        self.api_key = api_key or config.API_KEY or os.environ.get(config.API_KEY_ENV)
        self.last_error = None
        self.last_status = None
        self.last_category = None
        if not self.api_key:
            raise RuntimeError(f"缺少环境变量 {config.API_KEY_ENV}，请先 export 有效的 API Key")
        self.history = list(history or [])

    # ---- 外部调用（测试中被替换，不产生真实网络请求）----
    def _post_json(self, url, payload):
        response = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            timeout=config.REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        return response.json()

    def _create_chat(self, messages):
        client = OpenAI(api_key=self.api_key, base_url=config.DEEPSEEK_BASE)
        completion = client.chat.completions.create(
            model=config.DEEPSEEK_MODEL,
            messages=messages,
            temperature=0.7,
        )
        return (completion.choices[0].message.content or "").strip()

    # ---- 决策模型 ----
    def _shopping_question(self):
        """按配置构造「是否购物相关」问题。"""
        if config.IS_SHOPPING_QUESTION == "noul":
            return {"type": "noul", "noul": {"criteria": prompts.NOUL_CRITERIA}}
        return {"type": "choice", "criteria": prompts.SHOPPING_CRITERIA}

    def call_decision(self, user_input, history):
        messages = []
        if config.DECISION_HISTORY_TURNS:
            messages.extend(history[-config.DECISION_HISTORY_TURNS * 2:])
        messages.append({"role": "user", "content": user_input})
        payload = {
            "model": config.DECISION_MODEL,
            "state": {"history": messages},
            "questions": {
                "is_shopping": self._shopping_question(),
                "category": {"type": "choice", "criteria": prompts.CATEGORY_CRITERIA},
            },
        }
        return _parse_decision(self._post_json(config.DECISION_URL, payload))

    # ---- 分类 Agent ----
    def generate_reply(self, category, user_input, history):
        messages = [{"role": "system", "content": prompts.CATEGORY_PROMPTS[category]}]
        messages.extend({"role": item["role"], "content": item["content"]} for item in history)
        messages.append({"role": "user", "content": user_input})
        return self._create_chat(messages)

    # ---- 主流程 ----
    def handle(self, user_input, history):
        self.last_error = None
        self.last_status = None
        self.last_category = None
        try:
            shopping, category, confidence = self.call_decision(user_input, history)
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_status = "busy"
            return config.BUSY_REPLY

        if shopping is None:
            self.last_status = "busy"
            return config.BUSY_REPLY
        if shopping < config.SHOPPING_THRESHOLD:
            self.last_status = "non_shopping"
            return config.NON_SHOPPING_REPLY

        if category not in prompts.CATEGORY_PROMPTS:
            self.last_status = "low_confidence"
            return config.RETRY_REPLY
        if confidence is None or not (0.0 <= confidence <= 1.0):
            self.last_status = "low_confidence"
            return config.RETRY_REPLY
        if confidence < config.CATEGORY_THRESHOLD:
            self.last_status = "low_confidence"
            return config.RETRY_REPLY

        try:
            reply = self.generate_reply(category, user_input, history)
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_status = "busy"
            return config.BUSY_REPLY

        self.last_status = "shopping"
        self.last_category = category
        return reply

    def chat(self, user_input):
        reply = self.handle(user_input, self.history)
        self.history.append({"role": "user", "content": user_input})
        self.history.append({"role": "assistant", "content": reply})
        self.history = self.history[-config.MAX_HISTORY_TURNS * 2:]
        return reply
