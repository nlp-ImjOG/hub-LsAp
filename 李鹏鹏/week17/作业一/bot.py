"""购物问答机器人：先用 Jev 判断是否购物相关并分类，再分派给对应 Agent 回复。

判断和分类放在**同一次** Jev 请求里（两个问题并行返回），一次前向即可完成路由。
"""
from __future__ import annotations

import os

import agents
from api import JevClient

UNKNOWN_REPLY = "不知道"
FALLBACK_CATEGORY = "aftersale"  # 购物相关但落不进四类时，交给通用售后 Agent

QUESTIONS = {
    "is_shopping": {
        "type": "noul",
        "instructions": "用户的这句话是否在咨询或反馈网购购物相关的问题（商品、下单、支付、配送、售后、退换货等）？",
        "criteria": {
            "true": "在问购物相关的事，包括商品咨询、订单、支付、配送、质量、退换货",
            "false": "与购物无关，如闲聊、天气、编程、新闻、学习、常识问答",
        },
    },
    "category": {
        "type": "choice",
        "instructions": "若这句话与购物相关，它属于哪一类？先看用户诉求落在哪个环节。",
        "criteria": {
            "presale": "购买前咨询：商品参数、尺码、材质、库存、价格、优惠、推荐与对比",
            "aftersale": "下单后商品本身的问题：质量瑕疵、破损、少发错发、功能故障、使用方法、发票、保修、投诉",
            "logistics": "配送环节：什么时候发货、快递进度、物流停滞、修改地址、运费、签收异常",
            "returns": "退货、换货、退款、价保、取消订单、7 天无理由",
            "other": "与购物相关，但不属于以上四类，或无法判断具体环节",
        },
    },
}


class ShoppingBot:
    def __init__(self, jev=None, threshold: float | None = None):
        self.jev = jev or JevClient()
        self.threshold = (
            float(os.getenv("SHOPPING_THRESHOLD", "0.5")) if threshold is None else threshold
        )
        self.history: list[dict] = []

    def _state(self, question: str):
        """把上一轮用户提问一并送去判定，让"那退货要钱吗"这类追问能接上语境。"""
        previous = [m["content"] for m in self.history if m["role"] == "user"][-1:]
        return {"question": question, "previous_question": previous[0]} if previous else question

    def route(self, question: str) -> str | None:
        """返回 Agent 类别；非购物相关返回 None。"""
        answers = self.jev.decide(self._state(question), QUESTIONS)
        if answers["is_shopping"].get("noul", 0.0) < self.threshold:
            return None
        category = answers["category"].get("choice")
        return category if category in agents.PROMPTS else FALLBACK_CATEGORY

    def ask(self, question: str) -> tuple[str | None, str]:
        """返回 (类别, 回复)；类别为 None 表示判定为非购物相关问题。"""
        category = self.route(question)
        if category is None:
            reply = UNKNOWN_REPLY
        else:
            reply = agents.answer(category, question, self.history[-6:])
        self.history += [
            {"role": "user", "content": question},
            {"role": "assistant", "content": reply},
        ]
        return category, reply


def main() -> None:
    bot = ShoppingBot()
    print("购物问答机器人已启动。输入问题回车，输入 q 退出。")
    while True:
        try:
            question = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question or question.lower() in {"q", "quit", "exit"}:
            break
        category, reply = bot.ask(question)
        label = agents.LABELS[category] + " Agent" if category else "非购物相关，直接兜底"
        print(f"[路由] {label}\n机器人：{reply}")


if __name__ == "__main__":
    main()
