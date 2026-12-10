"""Jev（百炼决策模型 System One）调用与路由决策。

- classify_question: 构造 payload → POST systemone → 解析 answers
- decide_route:      纯函数路由决策（无 IO，重点单测对象）

决策模型不生成文本、只输出结构化判定；本模块一次请求携带两问：
is_shopping（noul 门控）与 category（choice 四分类），
先看门控结果，通过后才采信分类结果（设计文档 D1/D7）。
"""

import json
from dataclasses import dataclass, field
from enum import Enum
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import config


class Route(str, Enum):
    """单轮问询的路由出口。"""

    NON_SHOPPING = "non_shopping"      # → 固定回复"不知道"
    CLARIFY = "clarify"                # → 澄清话术（低置信/白名单外）
    PRE_SALE = "pre_sale"
    AFTER_SALE = "after_sale"
    LOGISTICS = "logistics"
    RETURN_EXCHANGE = "return_exchange"


# choice 白名单 → 领域路由（严格四类，不加 other 兜底，设计文档 D6）
CATEGORY_ROUTES = {
    "pre_sale": Route.PRE_SALE,
    "after_sale": Route.AFTER_SALE,
    "logistics": Route.LOGISTICS,
    "return_exchange": Route.RETURN_EXCHANGE,
}


class ClassifierError(RuntimeError):
    """决策模型调用异常，message 面向用户友好展示，status 为 HTTP 状态码。"""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


@dataclass
class ClassificationResult:
    """一次决策模型调用的解析结果（字段映射见设计文档 §5）。"""

    is_shopping: float           # answers.is_shopping.noul，P(yes) ∈ [0,1]
    category: str                # answers.category.choice
    confidence: float | None     # answers.category.confidence
    probabilities: dict | None   # answers.category.probabilities
    request_id: str | None
    latency_ms: int | None
    raw: dict = field(default_factory=dict, repr=False)  # 完整原始响应，debug 用


@dataclass
class TurnResult:
    """一轮问询的编排结果（main.py 消费）。"""

    route: Route | None
    reply: str | None
    classification: ClassificationResult | None
    need_reinput: bool = False


def build_payload(user_input: str) -> dict:
    """构造 systemone 请求体：state + 两问（noul 门控 / choice 四分类）。"""
    return {
        "model": config.DECISION_MODEL,
        "state": {"user_input": user_input},
        "questions": {
            "is_shopping": {
                "type": "noul",
                "instructions": (
                    "判断用户的提问是否与购物"
                    "（商品购买、使用、物流、退换货等电商场景）相关。"
                ),
                "criteria": {
                    "true": "是购物相关提问",
                    "false": "与购物无关的闲聊或其他领域提问",
                },
            },
            "category": {
                "type": "choice",
                "instructions": "若为购物相关提问，判断其最主要的咨询类型。",
                "criteria": {
                    "pre_sale": "购买前咨询：商品参数、价格、库存、优惠、功能支持",
                    "after_sale": "购买后问题：商品故障、维修、使用方法、质保",
                    "logistics": "发货与配送：发货时间、物流查询、配送时效、地址修改",
                    "return_exchange": (
                        "退货、换货、退款：七天无理由、换尺码、退款进度、运费承担"
                    ),
                },
            },
        },
    }


def parse_response(result: dict) -> ClassificationResult:
    """解析 systemone 响应；缺失字段按防御式默认值处理并告警。"""
    answers = result.get("answers", {})
    shopping_answer = answers.get("is_shopping", {})
    category_answer = answers.get("category", {})

    is_shopping = shopping_answer.get("noul")
    if is_shopping is None:
        print("[警告] 响应缺少 is_shopping.noul，按 0.0 处理。")
        is_shopping = 0.0

    return ClassificationResult(
        is_shopping=float(is_shopping),
        category=category_answer.get("choice") or "",
        confidence=category_answer.get("confidence"),
        probabilities=category_answer.get("probabilities"),
        request_id=result.get("request_id"),
        latency_ms=result.get("latency_ms"),
        raw=result,
    )


def classify_question(user_input: str) -> ClassificationResult:
    """调用决策模型并解析；HTTP/网络异常统一包装为 ClassifierError。"""
    payload = build_payload(user_input)
    request = Request(
        config.DECISION_ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {config.DASHSCOPE_API_KEY}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=config.DECISION_TIMEOUT) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise ClassifierError(
            f"决策服务返回错误（HTTP {error.code}）：{body[:200]}",
            status=error.code,
        ) from error
    except URLError as error:
        raise ClassifierError(f"网络异常，无法连接决策服务：{error.reason}") from error
    except TimeoutError as error:
        raise ClassifierError("网络异常，决策服务请求超时。") from error

    return parse_response(result)


def decide_route(
    result: ClassificationResult,
    shopping_th: float | None = None,
    confidence_th: float | None = None,
) -> Route:
    """路由决策（纯函数）：
    1. P(购物) 低于门控阈值            → NON_SHOPPING
    2. category 不在四类白名单内        → CLARIFY
    3. confidence 低于置信阈值（缺失按 1.0）→ CLARIFY
    4. 其余                            → 对应领域 Route
    """
    shopping_th = config.SHOPPING_THRESHOLD if shopping_th is None else shopping_th
    confidence_th = (
        config.CONFIDENCE_THRESHOLD if confidence_th is None else confidence_th
    )

    if result.is_shopping < shopping_th:
        return Route.NON_SHOPPING

    route = CATEGORY_ROUTES.get(result.category)
    if route is None:
        return Route.CLARIFY

    confidence = result.confidence if result.confidence is not None else 1.0
    if confidence < confidence_th:
        return Route.CLARIFY

    return route
