"""作业1：基于 Jev 决策模型（阿里云云端）构建购物客服对话机器人

流程：
1. Jev 决策模型一次判断：①是否为购物相关提问 ②若相关，属于售前/售后/物流/退换货哪一类。
2. 不是购物相关 -> 直接回复"不知道"，不调用任何领域 Agent。
3. 是购物相关 -> Python 按分类结果把问题交给对应的领域 Agent，由该 Agent 生成回复。

依赖安装：
    pip install -U langchain langchain-openai python-dotenv

运行前编辑本脚本同目录的 .env（可从 ../jev模型/.env 复制），至少填写：
    DASHSCOPE_API_KEY=你的百炼 API Key
    OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL  用于驱动领域 Agent 的对话模型

运行：
    python .\01_购物客服机器人.py

领域 Agent 里的知识工具内容是固定的演示文本；接入真实业务时，应替换为经过审核的
知识库或业务接口。这个示例只生成回复建议，不会真的下单、改物流或执行退换货操作。
"""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_openai import ChatOpenAI


# 本脚本和 .env 位于 hw 目录下；若未单独配置，可直接复用 jev模型 目录的 .env。
PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(PROJECT_ROOT.parent / "jev模型" / ".env")

DECISION_MODEL = "decision-model-preview"
CHAT_MODEL = os.getenv("DASHSCOPE_CHAT_MODEL", "qwen4-max")

# 不是购物相关问题时，低于该置信度就不再调用领域 Agent，直接回复"不知道"。
SHOPPING_CONFIDENCE_THRESHOLD = 0.5

UNKNOWN_REPLY = "不知道"


@tool
def get_presale_playbook() -> str:
    """读取售前咨询（选购、比价、库存、优惠）问题的示例处理规范。"""
    return (
        "示例规范：确认用户关心的商品型号、规格和使用场景；未接入真实商品库时，"
        "不要编造具体库存数量、价格或优惠券金额，可以说明典型选购建议并引导用户查看商品详情页。"
    )


@tool
def get_aftersale_playbook() -> str:
    """读取售后咨询（使用问题、质量投诉、保修）问题的示例处理规范。"""
    return (
        "示例规范：先确认商品订单号、购买时间和具体问题现象；未连接售后系统时，"
        "不要声称已受理保修或已安排维修，先给出常见原因排查建议，再说明官方售后入口。"
    )


@tool
def get_logistics_playbook() -> str:
    """读取物流咨询（发货、运输、配送时效）问题的示例处理规范。"""
    return (
        "示例规范：确认订单号和收货地址是否正确；未连接物流系统时，不要编造物流单号"
        "或具体到达时间，应说明一般的发货/配送时效，并引导用户通过官方渠道查询实时物流状态。"
    )


@tool
def get_return_exchange_playbook() -> str:
    """读取退换货问题的示例处理规范。"""
    return (
        "示例规范：确认订单号、退换货原因和商品状态是否符合规则；未连接订单系统时，"
        "不要声称退款或换货已经完成，应说明退换货的一般条件和流程，并提示预计到账/收货时间以官方记录为准。"
    )


def classify_ticket(question: str, api_key: str) -> dict:
    """通过 Jev 决策模型 HTTP 接口，一次判断是否购物相关及具体分类。"""
    url = (
        f"https://cn-beijing.maas.qianwenaiapi.com"
        "/compatible-mode/v1/systemone"
    )
    payload = {
        "model": DECISION_MODEL,
        "state": {"question": question},
        "questions": {
            "is_shopping": {
                "type": "noul",
                "instructions": "这条用户提问是否与购物（选购、下单、物流、售后、退换货等）相关？",
                "criteria": {
                    "true": "提问围绕商品选购、订单、物流配送、售后或退换货等购物场景",
                    "false": "提问与购物无关，例如闲聊、其他领域的知识问题等",
                },
            },
            "category": {
                "type": "choice",
                "instructions": "若与购物相关，判断这条提问最主要属于哪个购物服务类型；"
                "与购物无关时选择 other。",
                "criteria": {
                    "presale": "售前：选购咨询、商品信息、比价、库存、优惠活动",
                    "aftersale": "售后：商品质量、使用问题、投诉、保修",
                    "logistics": "物流：发货、运输、配送进度与时效",
                    "return_exchange": "退换货：退货、换货、退款相关诉求",
                    "other": "与购物无关，或无法归入以上四类",
                },
            },
        },
    }

    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Jev 决策模型请求失败（HTTP {error.code}）：{body}") from error
    except URLError as error:
        raise RuntimeError(f"无法连接百炼服务：{error.reason}") from error


def create_chat_model() -> ChatOpenAI:
    return ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "qwen4-max"),
        api_key=os.getenv("OPENAI_API_KEY"),
        base_url=os.getenv("OPENAI_BASE_URL") or None,
        temperature=0.2,
        # 关闭思考模式，便于本例专注于工具调用。
        extra_body={"enable_thinking": False},
    )


def create_agents(model: ChatOpenAI) -> dict:
    """为售前/售后/物流/退换货四个购物问题类型分别创建专属 Agent。"""
    return {
        "presale": create_agent(
            model=model,
            tools=[get_presale_playbook],
            system_prompt=(
                "你是购物售前咨询 Agent，专门回答选购、比价、库存和优惠类问题。"
                "先读取示例处理规范，再结合用户问题给出简洁实用的选购建议。"
                "没有真实商品数据时不要编造具体价格、库存或优惠券信息。"
            ),
        ),
        "aftersale": create_agent(
            model=model,
            tools=[get_aftersale_playbook],
            system_prompt=(
                "你是购物售后咨询 Agent，专门处理商品质量、使用问题和保修投诉。"
                "先读取示例处理规范，再给出排查建议和官方售后处理方式。"
                "不要声称已经受理保修或已安排维修。"
            ),
        ),
        "logistics": create_agent(
            model=model,
            tools=[get_logistics_playbook],
            system_prompt=(
                "你是购物物流咨询 Agent，专门处理发货、运输和配送时效问题。"
                "先读取示例处理规范，再说明一般时效和查询方式。"
                "不要编造具体物流单号或到达时间。"
            ),
        ),
        "return_exchange": create_agent(
            model=model,
            tools=[get_return_exchange_playbook],
            system_prompt=(
                "你是购物退换货 Agent，专门处理退货、换货和退款诉求。"
                "先读取示例处理规范，再说明退换货的一般条件和流程。"
                "不要声称退款或换货已经完成。"
            ),
        ),
    }


def get_agent_text(agent_result: dict) -> str:
    """取出 LangChain Agent 最后一条 AI 消息。"""
    for message in reversed(agent_result.get("messages", [])):
        if getattr(message, "type", None) == "ai":
            content = message.content
            if isinstance(content, str):
                return content
            return json.dumps(content, ensure_ascii=False)
    raise ValueError("Agent 没有返回 AI 消息。")


CATEGORY_LABELS = {
    "presale": "售前",
    "aftersale": "售后",
    "logistics": "物流",
    "return_exchange": "退换货",
    "other": "其他",
}


def answer_question(question: str, api_key: str, specialists: dict) -> str:
    """对单条用户提问完成分类并路由到对应 Agent，返回最终回复文本。"""
    classification = classify_ticket(question, api_key)
    answers = classification["answers"]
    is_shopping_prob = answers["is_shopping"]["noul"]
    category_answer = answers["category"]
    category = category_answer["choice"]

    print(f"  -> 购物相关概率 P(yes): {is_shopping_prob:.3f}")
    print(f"  -> 分类: {CATEGORY_LABELS.get(category, category)}"
          f"（置信度: {category_answer.get('confidence')}）")

    # 两道判断任一指向"非购物"，都直接回答不知道，不再调用领域 Agent。
    if is_shopping_prob < SHOPPING_CONFIDENCE_THRESHOLD or category == "other":
        return UNKNOWN_REPLY

    specialist = specialists[category]
    specialist_input = (
        f"用户提问：{question}\n"
        f"决策模型识别的购物类型：{CATEGORY_LABELS.get(category, category)}\n"
        "请结合你可用的示例处理规范，直接给用户一段简洁的中文回复。"
    )
    result = specialist.invoke(
        {"messages": [{"role": "user", "content": specialist_input}]}
    )
    return get_agent_text(result)


def main() -> None:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请在 .env 中填写 DASHSCOPE_API_KEY。")

    chat_model = create_chat_model()
    specialists = create_agents(chat_model)

    # 覆盖购物四类场景和一个非购物问题，用于验证路由效果。
    demo_questions = [
        "这款吸尘器现在有优惠活动吗，跟旁边那款比哪个性价比高？",   # 售前
        "我买的耳机用了两天就没声音了，这是质量问题吗，能保修吗？",  # 售后
        "我的包裹显示已发货三天了，为什么物流信息一直没更新？",       # 物流
        "收到的衣服尺码不对，想换一件大一号的，怎么申请换货？",       # 退换货
        "今天北京天气怎么样？",                                     # 非购物
    ]

    for question in demo_questions:
        print("=" * 60)
        print("用户提问:", question)
        reply = answer_question(question, api_key, specialists)
        print("机器人回复:", reply)


if __name__ == "__main__":
    main()
