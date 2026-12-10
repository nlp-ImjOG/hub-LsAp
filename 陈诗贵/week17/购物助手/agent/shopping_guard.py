"""购物相关性门禁：用 JEV choice 判断用户问题是否属于购物场景。"""
from models import JEVQuestion

from .base.jev_client import JEVClient

# JEV 返回的 choice 值必须与这里的 key 一致。
SHOPPING_CRITERIA = {
    "shopping": "用户正在咨询与购物相关的事项：商品信息、规格、价格、优惠、库存、下单、订单、支付、发货、快递、配送、签收、售后、质量问题、保修、退货、换货、退款。",
    "not_shopping": "与购物无关：闲聊、问候、天气、新闻、编程、学习、写作、情感、娱乐、常识问答等。",
}

_NOT_SHOPPING_REPLY = "不知道"


class ShoppingGuard:
    """判断一条提问是否命中购物场景；非购物问题由调用方直接回复「不知道」。"""

    def __init__(self, jev_client: JEVClient):
        self._jev = jev_client

    def is_shopping(self, message: str, history=None) -> bool:
        prompt = (
            "只判断用户最新这句话是否属于购物相关咨询。"
            "结合上下文时，仍以最新这句的意图为准；如果只是闲聊或与商品交易无关，选 not_shopping。"
            f"用户最新提问：{message}"
        )
        response = self._jev.decide(
            state={
                "query": message,
                "conversation": list(history or []) + [{"role": "user", "text": message}],
            },
            questions={
                "is_shopping": JEVQuestion(
                    type="choice",
                    instructions=prompt,
                    criteria=SHOPPING_CRITERIA,
                )
            },
        )
        answer = response.answers.get("is_shopping")
        return bool(answer and answer.choice == "shopping")


def not_shopping_reply() -> str:
    """非购物问题的统一回复。"""
    return _NOT_SHOPPING_REPLY
