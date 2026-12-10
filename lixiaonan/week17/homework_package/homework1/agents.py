"""LangChain Agent 定义：4 个购物领域 Agent + 审核 Agent。

架构与课程 02_Jev意图识别.py 同构：create_agent + @tool playbook。
决策模型负责判断（classifier.py），Agent（Chat 模型）负责生成回复。

playbook 中的领域知识为固定演示文本；接入真实业务时应替换为经过审核的
知识库或业务接口。Agent 只生成建议性回复，不会真的退款、改订单。
"""

import json

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_openai import ChatOpenAI

import config
from classifier import ClassificationResult, Route


# ---- playbook 知识工具（每个领域 Agent 恰挂 1 个，演示用固定规范） ----

@tool
def get_pre_sale_playbook() -> str:
    """读取售前商品咨询的回复规范。"""
    return (
        "售前规范：回答参数/价格/库存前声明以商品详情页为准；未接入商品系统"
        "不得编造具体数字；可引导用户使用商品页筛选、收藏、客服咨询功能。"
    )


@tool
def get_after_sale_playbook() -> str:
    """读取售后故障与使用问题的处理规范。"""
    return (
        "售后规范：先核对购买时间、故障现象与保修状态；未接入售后系统不得声称"
        "已登记工单；只提供用户可自行执行的排查步骤（重启、检查连接、按说明书操作）。"
    )


@tool
def get_logistics_playbook() -> str:
    """读取发货与物流问题的处理规范。"""
    return (
        "物流规范：查询物流必须先取得订单号；未接入物流系统不得虚构轨迹；"
        "发货一般为付款后 48 小时内，具体以商品页承诺为准；引导用户使用订单页"
        "'查看物流'与'催发货'。"
    )


@tool
def get_return_exchange_playbook() -> str:
    """读取退换货流程的回复规范。"""
    return (
        "退换货规范：七天无理由退货需商品完好；换货需说明原因与目标尺码/型号；"
        "退款原路返回，时效以平台规则为准；不得承诺具体到账日期；不索取密码、验证码。"
    )


# ---- system prompts（全文见设计文档 §6.2.2） ----

SPECIALIST_PROMPTS = {
    Route.PRE_SALE: (
        "你是电商售前咨询 Agent，负责回答购买前的商品咨询（参数、价格、库存、优惠、"
        "功能支持）。规则：1. 先调用 get_pre_sale_playbook 获取回复规范，再作答；"
        "2. 信息以商品详情页为准；未接入商品系统时不得编造具体价格、库存、促销数字；"
        "3. 不声称已查订单系统或已下单；无确切信息时引导用户查看商品页或咨询店铺客服；"
        "4. 简体中文，分点作答，不超过 200 字。"
    ),
    Route.AFTER_SALE: (
        "你是电商售后服务 Agent，负责处理购买后的商品故障、使用方法与质保问题。规则："
        "1. 先调用 get_after_sale_playbook 获取处理规范，再作答；2. 先确认关键信息："
        "购买时间、故障现象、是否在保修期；3. 只给用户可自行执行的低风险排查建议，"
        "不声称已登记工单、已派单或已查维修记录；4. 简体中文，分点作答，不超过 200 字。"
    ),
    Route.LOGISTICS: (
        "你是电商物流 Agent，负责处理发货、物流查询与配送时效问题。规则："
        "1. 先调用 get_logistics_playbook 获取规范，再作答；2. 查询物流必须先向用户"
        "索取订单号，不得虚构物流轨迹、承运商信息或到货时间；3. 可说明一般时效区间"
        "（注明'一般为…，以商品页承诺为准'）及订单页'查看物流/催发货'入口；"
        "4. 简体中文，分点作答，不超过 200 字。"
    ),
    Route.RETURN_EXCHANGE: (
        "你是电商退换货 Agent，负责退货、换货、退款流程指引。规则："
        "1. 先调用 get_return_exchange_playbook 获取规范，再作答；2. 说明七天无理由、"
        "换货流程等通用政策要点，并注明'以商品页/平台规则为准'；3. 不声称已发起退款"
        "或已修改订单；不索取密码、短信验证码等敏感信息；4. 简体中文，分点作答，"
        "不超过 200 字。"
    ),
}

REVIEWER_PROMPT = (
    "你是客服质检与回复整理 Agent。输入为 JSON：用户问题、决策模型分类结果"
    "（类型/置信度）、领域 Agent 草稿。检查并修订草稿：1. 是否回应了用户主要诉求，"
    "缺失则补齐必要的澄清或步骤；2. 是否含未经证实的事实、已执行操作声明"
    "（'已退款/已改地址'）或超出政策的承诺（'保证明天到'）——一律删除或改写为"
    "'一般来说…以平台规则为准'；3. 是否索取密码、验证码等敏感信息——删除。"
    "只输出可直接发给用户的简洁中文回复，不输出内部分析。"
)

# Agent 注册表：路由 → 工具（单测 A1/A2 校验其完整性）
SPECIALIST_TOOLS = {
    Route.PRE_SALE: [get_pre_sale_playbook],
    Route.AFTER_SALE: [get_after_sale_playbook],
    Route.LOGISTICS: [get_logistics_playbook],
    Route.RETURN_EXCHANGE: [get_return_exchange_playbook],
}
REVIEWER_TOOLS: list = []


def create_chat_model() -> ChatOpenAI:
    """回复生成模型（OPENAI 兼容接口，配置见 .env）。低温保证回复稳定。"""
    return ChatOpenAI(
        model=config.OPENAI_MODEL,
        api_key=config.OPENAI_API_KEY,
        base_url=config.OPENAI_BASE_URL,
        temperature=0.2,
        # 关闭思考模式，专注于工具调用与回复生成
        extra_body={"enable_thinking": False},
    )


def create_all_agents() -> tuple[dict[Route, object], object]:
    """创建 4 个领域 Agent 与审核 Agent，一次性构建、全程复用。"""
    model = create_chat_model()
    specialists = {
        route: create_agent(
            model=model,
            tools=SPECIALIST_TOOLS[route],
            system_prompt=SPECIALIST_PROMPTS[route],
        )
        for route in SPECIALIST_TOOLS
    }
    reviewer = create_agent(
        model=model,
        tools=REVIEWER_TOOLS,
        system_prompt=REVIEWER_PROMPT,
    )
    return specialists, reviewer


def get_agent_text(agent_result: dict) -> str:
    """取出 LangChain Agent 最后一条 AI 消息；找不到抛 ValueError。"""
    for message in reversed(agent_result.get("messages", [])):
        if getattr(message, "type", None) == "ai":
            content = message.content
            if isinstance(content, str):
                return content
            return json.dumps(content, ensure_ascii=False)
    raise ValueError("Agent 没有返回 AI 消息。")


def run_specialist(
    agent: object, user_input: str, cls: ClassificationResult
) -> str:
    """领域 Agent：输入附分类上下文，先取规范再草拟回复，返回草稿文本。"""
    confidence = cls.confidence if cls.confidence is not None else 1.0
    specialist_input = (
        f"用户提问：{user_input}\n"
        f"决策模型判定类型：{cls.category}（置信度 {confidence:.3f}，"
        f"购物相关 P(yes)={cls.is_shopping:.3f}）\n"
        "请先读取你可用的回复规范，再草拟回复。"
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": specialist_input}]}
    )
    return get_agent_text(result)


def run_reviewer(
    reviewer: object,
    user_input: str,
    cls: ClassificationResult,
    draft: str,
) -> str:
    """审核 Agent：质检修订草稿，输出最终回复。"""
    review_input = json.dumps(
        {
            "customer_question": user_input,
            "intent": cls.category,
            "intent_confidence": cls.confidence,
            "draft": draft,
        },
        ensure_ascii=False,
        indent=2,
    )
    result = reviewer.invoke(
        {"messages": [{"role": "user", "content": review_input}]}
    )
    return get_agent_text(result)
