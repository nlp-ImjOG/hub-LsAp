"""使用千问决策模型分流的购物客服机器人。"""

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from openai import APIError

from agents import AGENT_NAMES, create_specialists

BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
DECISION_MODEL = "decision-model"
DEFAULT_CHAT_MODEL = "qwen3.8-flash"
TIMEOUT_SECONDS = 30

INTENT_CRITERIA = {
    "presales": "下单前的商品规格、选购、库存、价格或优惠咨询。",
    "aftersales": "已购商品的使用咨询、故障排查、维修、保修或发票等售后问题。",
    "logistics": "发货时间、运单、配送进度、签收异常等物流问题。",
    "returns": "申请退货、换货、退款，或查询退换货、退货寄件及退款进度。",
    "other": "与商品购买或购物服务无关，例如天气、闲聊、百科、写代码。",
}

INTENT_INSTRUCTIONS = (
    "根据用户当前希望解决的主要问题，从五个类别中选择一个。"
    "询问故障怎么排查或维修归售后，明确要求退货、换货或退款归退换货。"
    "普通包裹的发货、派送或签收归物流，退货寄件或退换货进度归退换货。"
    "例如“耳机坏了怎么修”归售后，“耳机坏了想换一个”归退换货。"
)


@dataclass(frozen=True)
class Decision:
    intent: str
    confidence: float


class DecisionError(RuntimeError):
    """云端分类请求或响应异常。"""


def classify(question: str, api_key: str) -> Decision:
    payload = {
        "model": DECISION_MODEL,
        "state": {"user_question": question},
        "questions": {
            "intent": {
                "type": "choice",
                "instructions": INTENT_INSTRUCTIONS,
                "criteria": INTENT_CRITERIA,
            }
        },
    }
    request = Request(
        f"{BASE_URL}/systemone",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            answer = json.load(response)["answers"]["intent"]
            intent = answer["choice"]
            confidence = answer["confidence"]
    except HTTPError as error:
        error.close()
        raise DecisionError(f"分类接口返回 HTTP {error.code}") from error
    except TimeoutError as error:
        raise DecisionError("分类接口请求超时") from error
    except URLError as error:
        detail = "分类接口请求超时" if isinstance(error.reason, TimeoutError) else "无法连接分类接口"
        raise DecisionError(detail) from error
    except (KeyError, ValueError, TypeError) as error:
        raise DecisionError("分类接口返回的数据格式有误") from error

    if (
        not isinstance(intent, str)
        or intent not in INTENT_CRITERIA
        or type(confidence) not in (int, float)
        or not 0 <= confidence <= 1
    ):
        raise DecisionError("分类接口返回了未知意图或无效置信度")
    return Decision(intent, confidence)


def respond(question: str, api_key: str, agents: dict) -> tuple[Decision, str]:
    decision = classify(question, api_key)
    if decision.intent == "other":
        return decision, "不知道"

    result = agents[decision.intent].invoke(
        {"messages": [{"role": "user", "content": question}]}
    )
    reply = result["messages"][-1].text.strip()
    return decision, reply or "暂时无法生成回复，请稍后重试。"


def main() -> None:
    parser = argparse.ArgumentParser(description="Jev 购物客服机器人")
    parser.add_argument("--debug", action="store_true", help="显示分类、置信度和 Agent")
    args = parser.parse_args()

    project_dir = Path(__file__).resolve().parent
    load_dotenv(project_dir / ".env")
    load_dotenv(project_dir.parent / ".env")
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key or not api_key.strip():
        parser.error("请在环境变量或 .env 中设置 DASHSCOPE_API_KEY。")

    model = ChatOpenAI(
        model=os.getenv("DASHSCOPE_CHAT_MODEL") or DEFAULT_CHAT_MODEL,
        api_key=api_key,
        base_url=BASE_URL,
        timeout=TIMEOUT_SECONDS,
        max_retries=0,
        extra_body={"enable_thinking": False},
    )
    agents = create_specialists(model)

    print("购物客服已启动。输入 /exit 退出。")
    while True:
        try:
            question = input("你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return

        if question == "/exit":
            return
        if not question:
            continue

        try:
            decision, reply = respond(question, api_key, agents)
        except (APIError, DecisionError) as error:
            if args.debug:
                if isinstance(error, DecisionError):
                    detail = str(error)
                else:
                    detail = type(error).__name__
                print(f"[调试] {detail}")
            print("客服 > 服务暂时不可用，请稍后重试。")
            continue

        if args.debug:
            destination = AGENT_NAMES.get(decision.intent, "直接回复")
            print(f"[调试] {decision.intent} ({decision.confidence:.2f}) → {destination}")
        print(f"客服 > {reply}")


if __name__ == "__main__":
    main()
