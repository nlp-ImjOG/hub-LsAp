
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI


def load_env():
    here = Path(__file__).resolve().parent
    for path in (
        here / ".env",
        here.parent / ".env",
        here.parent / "jev模型" / ".env",
        here.parent.parent / ".env",
    ):
        if path.exists():
            load_dotenv(path)
            return


load_env()

JEV_URL = os.getenv(
    "JEV_URL",
    "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone",
)
JEV_MODEL = os.getenv("JEV_MODEL", "decision-model")


def classify(text, api_key):
    payload = {
        "model": JEV_MODEL,
        "state": text,
        "questions": {
            "shopping": {
                "type": "noul",
                "instructions": "用户这句话是否与购物、商品、订单或商店服务相关？",
                "criteria": {
                    "true": "询问商品、价格、优惠、下单、支付、订单、售后、物流或退换货",
                    "false": "与购物无关的闲聊、学习、天气等问题",
                },
            },
            "intent": {
                "type": "choice",
                "instructions": "这句话属于哪类购物问题？",
                "criteria": {
                    "pre_sale": "购买前咨询：商品信息、价格、优惠、规格、是否适合",
                    "after_sale": "购买后服务：故障、维修、投诉、客服、订单异常",
                    "logistics": "物流配送：快递、发货、时效、签收、地址",
                    "returns": "退换货与退款：退货、换货、退款、售后政策",
                    "other": "不属于以上类别",
                },
            },
        },
    }
    request = Request(
        JEV_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"JEV 请求失败（HTTP {error.code}）：{body}") from error
    except URLError as error:
        raise RuntimeError(f"无法连接 JEV：{error.reason}") from error
    return result["answers"]


def create_chat_model():
    return ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "qwen4-max"),
        api_key=os.getenv("OPENAI_API_KEY") or os.getenv("DASHSCOPE_API_KEY"),
        base_url=os.getenv("OPENAI_BASE_URL")
        or "https://dashscope.aliyuncs.com/compatible-mode/v1",
        temperature=0.3,
    )


def create_agents():
    model = create_chat_model()
    prompts = {
        "pre_sale": (
            "你是售前客服 Agent。只回答商品咨询、价格、优惠、规格和选购建议。"
            "不编造库存、价格或活动信息；信息不足时主动追问。"
        ),
        "after_sale": (
            "你是售后客服 Agent。只回答故障、维修、投诉和订单异常处理建议。"
            "不要声称已查询系统、已退款或已完成维修。"
        ),
        "logistics": (
            "你是物流客服 Agent。只回答发货、快递、时效、签收和地址问题。"
            "不要编造运单号或承诺具体到达时间。"
        ),
        "returns": (
            "你是退换货 Agent。只回答退货、换货、退款条件和流程。"
            "不要声称已提交申请或已完成退款。"
        ),
    }
    return {
        key: create_agent(model=model, tools=[], system_prompt=prompt)
        for key, prompt in prompts.items()
    }


def last_text(result):
    for message in reversed(result.get("messages", [])):
        if getattr(message, "type", None) == "ai":
            content = message.content
            if isinstance(content, str):
                return content
            return json.dumps(content, ensure_ascii=False)
    return ""


def main():
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请在 .env 中设置 DASHSCOPE_API_KEY。")

    text = input("请输入购物问题：").strip()
    if not text:
        raise SystemExit("输入为空。")

    answers = classify(text, api_key)
    shopping_probability = float(answers["shopping"]["noul"])
    if shopping_probability < 0.5:
        print("不知道")
        return

    intent = answers["intent"]["choice"]
    agent = create_agents().get(intent)
    if agent is None:
        print("不知道")
        return

    result = agent.invoke({"messages": [{"role": "user", "content": text}]})
    print(f"类型：{intent}")
    print(last_text(result))


if __name__ == "__main__":
    main()
