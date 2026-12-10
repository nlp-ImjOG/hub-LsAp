"""意图路由：把购物问题分类到售前 / 售后 / 物流 / 退换货。"""
from models import JEVQuestion

from .base.jev_client import JEVClient

INTENT_CRITERIA = {
    "pre_sale": "售前：购买前咨询商品规格、参数、功能、颜色尺码、价格、优惠券、活动、库存、到货时间、商品推荐与对比。",
    "after_sale": "售后：商品质量缺陷、使用故障、损坏、保修、维修、投诉、赔偿、发票、售后处理进度。",
    "logistics": "物流：是否发货、快递公司、运单号、物流进度、配送范围、配送时间、签收异常、运费。",
    "return_exchange": "退换货：退货、换货、退款、七天无理由、退换条件、退换流程、退换运费承担。",
}

INTENTS = tuple(INTENT_CRITERIA)
DEFAULT_INTENT = "pre_sale"


class IntentRouter:
    """用 JEV choice 判断购物问题类别；未知结果按售前兜底。"""

    def __init__(self, jev_client: JEVClient):
        self._jev = jev_client

    def classify(self, message: str, history=None) -> str:
        prompt = (
            "这是一条已确认属于购物场景的用户提问，请判断它最接近哪一类。"
            "如果同时涉及多个方面（例如商品坏了想退），以用户最想解决的问题为准，只能选一项。"
            f"用户提问：{message}"
        )
        response = self._jev.decide(
            state={
                "query": message,
                "conversation": list(history or []) + [{"role": "user", "text": message}],
            },
            questions={
                "category": JEVQuestion(
                    type="choice",
                    instructions=prompt,
                    criteria=INTENT_CRITERIA,
                )
            },
        )
        answer = response.answers.get("category")
        choice = (answer.choice if answer else "") or ""
        return choice if choice in INTENT_CRITERIA else DEFAULT_INTENT
