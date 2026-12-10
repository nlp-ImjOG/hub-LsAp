# -*- coding: utf-8 -*-
"""作业1：基于 Jev（阿里云云端 · TypeSafe System One 决策模型）构建购物客服对话机器人。

需求：
  1. 用户可以输入购物相关提问；如果不是购物相关，回答「不知道」。
  2. 购物相关的提问，需要判断为 售前 / 售后 / 物流 / 退换货 四种类型之一。
  3. 为每一种购物提问的类型单独定义一个 Agent 进行回复。

实现要点：
  - 意图分类用 Jev（决策模型）完成，一次请求同时问两个问题：
      · is_shopping（Noul）："这是否是一个购物相关的提问？" -> 概率 0~1，低于阈值直接回「不知道」；
      · category（Choice）：在 售前/售后/物流/退换货 四类中选一，并返回每类概率与置信度；
  - 未配置 TYPESAFE_API_KEY 或 Jev 调用失败时，自动降级为关键词规则（离线也能跑全链路）；
  - 四种购物类型各对应一个独立的 openai-agents Agent（生成式回复，指令、职责各不相同），
    由通义千问 / DeepSeek 等生成式模型产出自然语言回复，失败退模板回复。

运行：
    pip install -r requirements.txt
    python shopping_bot.py                               # 交互模式
    python shopping_bot.py --demo                        # 内置演示样例
    python shopping_bot.py --text "这个手机多少钱？"      # 非交互，可重复 --text
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from typing import Literal

# Windows 控制台默认 GBK，可能打印不了部分字符，统一改为 UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# openai-agents / openai 为可选项：未安装时四类回复退化为模板回复。
# Jev 分类走标准库 urllib，不依赖任何第三方包。
try:
    from agents import (
        Agent,
        Runner,
        set_default_openai_api,
        set_default_openai_client,
        set_tracing_disabled,
    )
    from openai import AsyncOpenAI

    HAS_SDK = True
except Exception:  # pragma: no cover - 未安装依赖
    HAS_SDK = False

try:  # python-dotenv 也是可选项
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    def load_dotenv(*args, **kwargs):  # type: ignore[misc]
        return False

load_dotenv()

# ============================================================
# 0. 类型与配置
# ============================================================
# 四种购物类型 + 一个「非购物」兜底类型
Category = Literal["unknown", "pre_sales", "after_sales", "logistics", "returns"]

VALID_CATEGORIES = {"unknown", "pre_sales", "after_sales", "logistics", "returns"}

CATEGORY_LABEL = {
    "unknown": "非购物",
    "pre_sales": "售前",
    "after_sales": "售后",
    "logistics": "物流",
    "returns": "退换货",
}


def _first_env(*names: str) -> str | None:
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return None


_config: dict | None = None


def get_config() -> dict:
    """集中读取配置（环境变量 / .env）。

    两把钥匙各管一段：
      - TYPESAFE_API_KEY   -> Jev 决策模型（意图分类 / 路由）
      - OPENAI_API_KEY ... -> 生成式模型（四类 Agent 的自然语言回复）
    """
    global _config
    if _config is not None:
        return _config

    deepseek_key = _first_env("DEEPSEEK_API_KEY")
    api_key = _first_env("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY")
    base_url = _first_env("OPENAI_BASE_URL", "LLM_BASE_URL")
    model = _first_env("OPENAI_MODEL", "LLM_MODEL")

    # 只填 DEEPSEEK_API_KEY 时自动补全地址与模型
    if base_url is None and deepseek_key and api_key == deepseek_key:
        base_url = "https://api.deepseek.com/v1"
        model = model or "deepseek-chat"

    try:
        timeout = float(_first_env("LLM_TIMEOUT") or "60")
    except ValueError:
        timeout = 60.0

    _config = {
        "api_key": api_key,
        "base_url": base_url,
        "model": model or "gpt-4o-mini",
        "timeout": timeout,
        "llm_enabled": bool(api_key),
        # Jev（决策模型）配置
        "typesafe_api_key": _first_env("TYPESAFE_API_KEY"),
        "jev_model": _first_env("TYPESAFE_MODEL", "JEV_MODEL") or "jev-latest",
        "jev_endpoint": _first_env("TYPESAFE_ENDPOINT", "JEV_ENDPOINT")
        or "https://api.typesafe.ai/v1/systemone",
    }
    return _config


# ============================================================
# 1. 意图分类：Jev（决策模型） -> 关键词规则（离线兜底）
# ============================================================
# 关键词规则（离线兜底）。顺序即优先级：退换货 > 物流 > 售后 > 售前。
RULE_KEYWORDS: list[tuple[Category, list[str]]] = [
    ("returns", ["退货", "退款", "换货", "退换", "七天无理由", "无理由", "拒收", "寄回", "补差价"]),
    ("logistics", ["发货", "快递", "物流", "配送", "到哪", "到货", "送到", "运费", "单号",
                   "签收", "包裹", "什么时候到", "多久到", "还没收到", "没收到", "到付"]),
    ("after_sales", ["售后", "坏了", "故障", "用不了", "维修", "保修", "质量", "投诉", "异常",
                     "闪退", "死机", "开不了机", "怎么用", "怎么设置", "不能用", "出问题", "漏发",
                     "没声音", "黑屏", "卡顿", "打不开", "连不上", "充不进", "发烫", "耗电"]),
    ("pre_sales", ["多少钱", "价格", "优惠", "折扣", "有货", "库存", "参数", "配置", "介绍",
                   "推荐", "适合", "对比", "区别", "型号", "颜色", "尺码", "规格", "包邮"]),
]


def rule_classify(text: str) -> Category:
    """纯关键词规则分类，无需任何依赖 / 密钥。"""
    t = (text or "").lower()
    for category, keywords in RULE_KEYWORDS:
        if any(k.lower() in t for k in keywords):
            return category
    return "unknown"


class JevClassifier:
    """用 Jev（TypeSafe 的 System One 决策模型）做意图分类。

    一次请求同时问两个问题（并行、隔离求值）：
      - is_shopping：Noul  "这是否是一个购物相关的提问？" -> 概率 0~1
      - category：    Choice "这个购物提问属于哪一类？"（售前/售后/物流/退换货）

    文档：https://docs.typesafe.ai
    端点：POST https://api.typesafe.ai/v1/systemone，Bearer <TYPESAFE_API_KEY>。
    """

    DEFAULT_ENDPOINT = "https://api.typesafe.ai/v1/systemone"
    DEFAULT_MODEL = "jev-latest"
    SHOPPING_THRESHOLD = 0.5  # 「是否购物」概率低于此值视为非购物

    def __init__(self, cfg: dict):
        self.url = cfg.get("jev_endpoint") or self.DEFAULT_ENDPOINT
        self.key = cfg.get("typesafe_api_key")
        self.model = cfg.get("jev_model") or self.DEFAULT_MODEL

    def enabled(self) -> bool:
        return bool(self.url and self.key)

    @staticmethod
    def _questions() -> dict:
        return {
            "is_shopping": {
                "type": "noul",
                "instructions": "这是否是一个购物相关的提问？（例如咨询商品、订单、发货、退换货等）",
            },
            "category": {
                "type": "choice",
                "instructions": "这个购物提问属于哪一类？",
                "criteria": {
                    "pre_sales": "售前：购买前的咨询，如价格、优惠、库存、参数、推荐、对比",
                    "after_sales": "售后：购买后的使用或质量问题，如故障、维修、保修、投诉、操作指导",
                    "logistics": "物流：发货、配送进度、运费、收货等",
                    "returns": "退换货：退货、退款、换货、七天无理由、寄回流程",
                },
            },
        }

    def classify(self, text: str) -> dict | None:
        """返回 Jev 决策结果 dict，或 None（未配置 / 调用失败）。

        成功时返回：
            {"category": Category, "noul": float,
             "confidence": float | None, "probabilities": dict | None}
        """
        body = json.dumps(
            {"model": self.model, "state": text, "questions": self._questions()},
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

        answers = data.get("answers", {})
        is_shopping = float(answers.get("is_shopping", {}).get("noul", 0.0))
        cat_answer = answers.get("category", {})

        if is_shopping < self.SHOPPING_THRESHOLD:
            category: Category = "unknown"
        else:
            choice = str(cat_answer.get("choice", "")).strip().lower()
            category = choice if choice in VALID_CATEGORIES else "unknown"

        probabilities = cat_answer.get("probabilities")
        if not isinstance(probabilities, dict):
            probabilities = None

        return {
            "category": category,
            "noul": is_shopping,
            "confidence": cat_answer.get("confidence"),
            "probabilities": probabilities,
        }


_jev_classifier: JevClassifier | None = None


def classify(text: str) -> tuple[Category, str, dict | None]:
    """意图分类入口，按优先级：Jev（决策模型） -> 关键词规则。

    返回 (category, source, detail)：
      - source ∈ {"jev", "rule"}；
      - detail 为 Jev 的完整决策结果（source == "jev" 时非空，供展示概率/置信度）。
    """
    global _jev_classifier
    if _jev_classifier is None:
        _jev_classifier = JevClassifier(get_config())
    if _jev_classifier.enabled():
        detail = _jev_classifier.classify(text)
        if detail is not None:
            return detail["category"], "jev", detail

    return rule_classify(text), "rule", None


# ============================================================
# 2. 四类购物 Agent（每种类型单独定义一个 Agent）
# ============================================================
_SPECIALIST_INSTRUCTIONS: dict[Category, str] = {
    "pre_sales": (
        "你是电商平台的售前客服，负责解答用户购买前的咨询：商品价格、优惠活动、库存/是否有货、"
        "规格参数、功能特点、使用场景，以及与其他商品的对比和推荐。"
        "回答要专业、准确、热情，可以引导下单，但不要虚构不存在的优惠或库存。"
        "直接回答用户，不要提及系统内部细节。"
    ),
    "after_sales": (
        "你是电商平台的售后客服，负责处理用户购买后的使用与质量问题：商品故障、无法使用、"
        "保修维修、质量投诉、操作指导等。先表达理解，再给出可执行的排查步骤或售后处理建议。"
        "需要确认订单或具体型号时，引导用户补充信息。直接回答用户，不要提及系统内部细节。"
    ),
    "logistics": (
        "你是电商平台的物流客服，负责解答发货与配送相关问题：是否发货、快递单号、配送进度、"
        "预计到货时间、运费、收货地址等。回答要简洁清晰；涉及具体订单时引导用户提供订单号或收件人信息。"
        "直接回答用户，不要提及系统内部细节。"
    ),
    "returns": (
        "你是电商平台的退换货客服，负责处理退货、退款、换货、七天无理由、寄回流程、运费承担等问题。"
        "先说明退换货条件与流程，再给出下一步操作。语气耐心、合规，不要承诺不存在的政策。"
        "直接回答用户，不要提及系统内部细节。"
    ),
}

_TEMPLATE_REPLIES: dict[Category, str] = {
    "pre_sales": "（售前·模板回复）您好，关于商品您可以咨询价格、优惠、库存、参数等问题；"
                 "告诉我预算和用途，我也可以为您推荐～",
    "after_sales": "（售后·模板回复）您好，很抱歉给您带来不便。请描述一下具体现象（故障表现、操作步骤），"
                   "我会协助您排查或安排售后处理。",
    "logistics": "（物流·模板回复）您好，物流问题请提供订单号或收件人信息，我会帮您查询发货与配送进度。",
    "returns": "（退换货·模板回复）您好，退换货请先确认商品符合退换条件（如七天无理由、不影响二次销售），"
               "我会指导您提交申请并寄回。",
}

_specialist_agents: dict[Category, object] = {}


def _get_specialist(category: Category):
    """每种类型只创建一个 Agent 实例（懒加载、复用）。"""
    agent = _specialist_agents.get(category)
    if agent is None and HAS_SDK:
        configure_agents()
        agent = Agent(
            name=f"shopping_{category}",
            instructions=_SPECIALIST_INSTRUCTIONS[category],
            model=get_config()["model"],
        )
        _specialist_agents[category] = agent
    return agent


# ============================================================
# 3. 运行时配置 + 主流程
# ============================================================
_configured = False


def configure_agents() -> None:
    """openai-agents SDK 全局配置：自定义 base_url、强制 Chat Completions、关闭 tracing。"""
    global _configured
    if _configured or not HAS_SDK:
        return
    set_tracing_disabled(True)
    cfg = get_config()
    if cfg["llm_enabled"]:
        client = AsyncOpenAI(
            api_key=cfg["api_key"],
            base_url=cfg["base_url"],
            timeout=cfg["timeout"],
            max_retries=1,
        )
        set_default_openai_client(client, use_for_tracing=False)
        # 国产模型与大部分兼容服务只实现了 Chat Completions
        set_default_openai_api("chat_completions")
    _configured = True


def _format_classify(label: str, source: str, detail: dict | None) -> str:
    if source == "jev" and detail:
        extra = f"，是否购物={detail.get('noul', 0.0):.2f}"
        probabilities = detail.get("probabilities")
        if probabilities:
            extra += "，概率=" + json.dumps(
                {k: round(v, 3) for k, v in probabilities.items()}, ensure_ascii=False
            )
        if detail.get("confidence") is not None:
            extra += f"，置信度={detail['confidence']:.2f}"
        return f"  [分类] {label} (source={source}{extra})"
    return f"  [分类] {label} (source={source})"


def reply(text: str, *, verbose: bool = True) -> str:
    """一次完整回复：分类 -> （非购物回「不知道」）-> 对应类型 Agent 生成回复。"""
    text = (text or "").strip()
    if not text:
        return "（请输入问题）"

    category, source, detail = classify(text)
    label = CATEGORY_LABEL.get(category, category)
    if verbose:
        print(_format_classify(label, source, detail))

    if category == "unknown":
        return "不知道"

    if get_config()["llm_enabled"] and HAS_SDK:
        try:
            result = Runner.run_sync(_get_specialist(category), text, max_turns=4)
            answer = str(result.final_output or "").strip()
            if answer:
                return answer
        except Exception:
            pass

    return _TEMPLATE_REPLIES[category]


# ============================================================
# 4. CLI 入口
# ============================================================
DEMO_QUESTIONS = [
    "这款手机现在多少钱？有什么优惠？",   # 售前
    "我买的耳机突然没声音了，怎么回事？",  # 售后
    "我的快递到哪了？什么时候能送到？",    # 物流
    "衣服尺码不合适，能退货吗？",          # 退换货
    "今天天气怎么样？",                    # 非购物 -> 不知道
]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="购物客服对话机器人（售前/售后/物流/退换货 多 Agent）")
    parser.add_argument("--text", action="append", metavar="TEXT",
                        help="非交互模式：处理一条输入后退出，可重复指定")
    parser.add_argument("--demo", action="store_true", help="运行内置演示样例（覆盖全部类型）")
    return parser.parse_args(argv)


def run_one(text: str) -> None:
    print(f"用户：{text}")
    print(f"机器人：{reply(text)}")
    print()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)

    if args.demo:
        for q in DEMO_QUESTIONS:
            run_one(q)
        return

    if args.text:
        for q in args.text:
            run_one(q)
        return

    print("购物客服机器人（输入 quit / exit 退出）")
    print("示例：这款手机多少钱？ / 我的快递到哪了？ / 今天天气怎么样？")
    while True:
        try:
            text = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"quit", "exit", "退出"}:
            break
        if not text:
            continue
        print(f"机器人：{reply(text)}")


if __name__ == "__main__":
    main()
