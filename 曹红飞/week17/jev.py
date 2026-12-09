"""基于阿里云百炼（Jev）意图识别 + 多 Agent 的购物客服机器人。

流程：
1. 决策模型一次判断问题是否与购物相关，以及购物意图属于售前/售后/物流/退换货中的哪一类。
2. 非购物问题直接回答“不知道”。
3. 购物问题按类型交给对应的领域 Agent 回复。


运行前在项目根目录的 .env 中填写 DASHSCOPE_API_KEY、DASHSCOPE_WORKSPACE_ID，
并确认 DASHSCOPE_CHAT_MODEL 是当前空间可用的模型。
运行：
    python .\jev.py
输入“退出”“结束”或 exit/quit/q 可结束对话。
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


PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

DECISION_MODEL = "decision-model"

INTENT_NAMES = {
    "presale": "售前",
    "aftersale": "售后",
    "logistics": "物流",
    "returns": "退换货",
}


@tool
def get_presale_playbook() -> str:
    """读取售前咨询的示例处理规范。"""
    return (
        "示例规范：先确认用户关注商品的款式、规格、价格、优惠和库存；"
        "不确定参数时引导用户查看商品详情页或提供商品链接，"
        "不要编造库存、价格或促销活动，也不要声称已为用户锁定优惠。"
    )


@tool
def get_aftersale_playbook() -> str:
    """读取售后服务的示例处理规范。"""
    return (
        "示例规范：先询问订单号、购买时间、商品状态和具体问题；"
        "涉及维修、质保、补发或赔偿时，说明通常需要提供的凭证和官方处理渠道，"
        "不要声称已查询订单、已安排上门或已完成赔付。"
    )


@tool
def get_logistics_playbook() -> str:
    """读取物流配送的示例处理规范。"""
    return (
        "示例规范：先询问订单号、收货地区、发货时间和快递公司；"
        "说明可通过官方订单页面或快递官网查询最新轨迹，"
        "不要编造运单号、物流节点或承诺具体送达时间。"
    )


@tool
def get_returns_playbook() -> str:
    """读取退换货的示例处理规范。"""
    return (
        "示例规范：先确认订单号、商品是否签收、是否在退换货期限内、商品是否影响二次销售；"
        "说明退换货一般需通过官方售后入口申请并等待审核，"
        "不要声称已受理申请、已退款或已生成退货单。"
    )


def build_history_text(history: list[dict[str, str]]) -> str:
    """把最近几轮对话拼成文本，供分类和 Agent 参考。"""
    if not history:
        return "无历史对话。"
    return "\n".join(
        f"用户：{item['question']}\n客服：{item['answer']}"
        for item in history
    )


def classify_question(
    question: str,
    api_key: str,
    workspace_id: str,
    history: list[dict[str, str]],
) -> dict:
    """通过百炼决策模型判断是否为购物问题及其购物意图。"""
    url = (
        f"https://{workspace_id}.cn-beijing.maas.aliyuncs.com"
        "/compatible-mode/v1/systemone"
    )
    payload = {
        "model": DECISION_MODEL,
        "state": {
            "question": question,
            "history": build_history_text(history),
        },
        "questions": {
            "shopping": {
                "type": "choice",
                "instructions": "判断用户当前问题是否属于购物相关场景。",
                "criteria": {
                    "yes": (
                        "商品选购、价格优惠、商品信息、下单支付、订单、售后、"
                        "物流配送、退换货等与购物直接相关的问题"
                    ),
                    "no": "与购物无关的闲聊、百科、学习、编程、医疗、天气等问题",
                },
            },
            "intent": {
                "type": "choice",
                "instructions": "在购物相关前提下，识别用户当前最主要的购物服务意图。",
                "criteria": {
                    "presale": (
                        "售前咨询：购买前的商品参数、价格优惠、规格选择、库存、"
                        "搭配推荐、是否适合等"
                    ),
                    "aftersale": (
                        "售后：购买后的使用咨询、故障维修、质保、补发、发票、评价、"
                        "投诉或纯支付退款问题（非退货换货）"
                    ),
                    "logistics": (
                        "物流：发货时间、快递单号、运输进度、派送异常、收货地址修改、"
                        "签收问题等"
                    ),
                    "returns": (
                        "退换货：退货、换货、七天无理由、退换货政策、退货运费、"
                        "退换货流程和进度等"
                    ),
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
        raise RuntimeError(f"意图识别请求失败（HTTP {error.code}）：{body}") from error
    except URLError as error:
        raise RuntimeError(f"无法连接百炼服务：{error.reason}") from error


def create_chat_model() -> ChatOpenAI:
    """创建用于领域 Agent 的聊天模型。"""
    workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID")
    return ChatOpenAI(
        model=os.getenv("DASHSCOPE_CHAT_MODEL", "qwen-plus"),
        api_key=os.getenv("DASHSCOPE_API_KEY"),
        base_url=f"https://{workspace_id}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        temperature=0.2,
        extra_body={"enable_thinking": False},
    )


def create_agents(model: ChatOpenAI) -> dict:
    """为四类购物意图分别创建领域 Agent。"""
    return {
        "presale": create_agent(
            model=model,
            tools=[get_presale_playbook],
            system_prompt=(
                "你是售前导购 Agent。先使用售前示例规范，再结合用户问题和历史对话，"
                "给出简洁、有帮助的中文选购建议。不要编造库存、价格、优惠或商品参数，"
                "不确定时引导用户查看商品详情或补充商品链接。"
            ),
        ),
        "aftersale": create_agent(
            model=model,
            tools=[get_aftersale_playbook],
            system_prompt=(
                "你是售后服务 Agent。先使用售后示例规范，再结合用户问题和历史对话，"
                "给出简洁的中文处理建议，并列出需要用户补充的关键信息。"
                "不要声称已查询订单、已维修、已补发或已完成赔付。"
            ),
        ),
        "logistics": create_agent(
            model=model,
            tools=[get_logistics_playbook],
            system_prompt=(
                "你是物流配送 Agent。先使用物流示例规范，再结合用户问题和历史对话，"
                "说明可行的查询方式和异常处理建议。不要编造运单号、物流节点或送达时间。"
            ),
        ),
        "returns": create_agent(
            model=model,
            tools=[get_returns_playbook],
            system_prompt=(
                "你是退换货 Agent。先使用退换货示例规范，再结合用户问题和历史对话，"
                "说明退换货条件、所需信息和官方申请路径。"
                "不要声称已受理申请、已退款或已生成退货单。"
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


def reply(question: str, history: list[dict[str, str]], specialists: dict, api_key: str, workspace_id: str) -> str:
    """对单轮用户问题完成分类并生成回复。"""
    classification = classify_question(question, api_key, workspace_id, history)
    answers = classification.get("answers", {})
    shopping = answers.get("shopping", {}).get("choice")
    if shopping != "yes":
        return "不知道"

    intent = answers.get("intent", {}).get("choice")
    agent = specialists.get(intent)
    if agent is None:
        return "不知道"

    specialist_input = (
        f"用户当前问题：{question}\n"
        f"历史对话：\n{build_history_text(history)}\n"
        f"决策模型识别的购物意图：{INTENT_NAMES[intent]}（{intent}）\n"
        "请先阅读你可用的示例规范，再给出可直接发给用户的简洁中文回复。"
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": specialist_input}]}
    )
    return get_agent_text(result)


def main() -> None:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID")
    if not api_key:
        raise SystemExit("请在项目根目录 .env 中填写 DASHSCOPE_API_KEY。")
    if not workspace_id:
        raise SystemExit("请在项目根目录 .env 中填写 DASHSCOPE_WORKSPACE_ID。")

    specialists = create_agents(create_chat_model())
    history: list[dict[str, str]] = []

    print("购物客服机器人已启动，输入“退出”“结束”或 exit/quit/q 结束对话。")
    while True:
        try:
            question = input("你：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n机器人：再见")
            break

        if not question:
            continue
        if question.lower() in {"exit", "quit", "q"} or question in {"退出", "结束"}:
            print("机器人：再见")
            break

        try:
            answer = reply(question, history, specialists, api_key, workspace_id)
        except Exception as error:
            answer = f"处理失败：{error}"

        print(f"机器人：{answer}")
        history.append({"question": question, "answer": answer})
        history = history[-5:]


if __name__ == "__main__":
    main()
