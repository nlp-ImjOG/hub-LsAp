"""四类购物回复 Agent 的注册表。"""
from ..base.llm_client import ChatLLM
from .after_sale import AfterSaleAgent
from .base import BaseReplyAgent
from .logistics import LogisticsAgent
from .pre_sale import PreSaleAgent
from .return_exchange import ReturnExchangeAgent

# 意图 key → Agent 类；新增类型只需在这里注册。
AGENT_CLASSES = {
    "pre_sale": PreSaleAgent,
    "after_sale": AfterSaleAgent,
    "logistics": LogisticsAgent,
    "return_exchange": ReturnExchangeAgent,
}

CATEGORY_LABELS = {
    "out_of_scope": "非购物",
    "pre_sale": "售前咨询",
    "after_sale": "售后问题",
    "logistics": "物流配送",
    "return_exchange": "退换货",
}


def build_agents(llm: ChatLLM, history_limit: int = 10) -> dict[str, BaseReplyAgent]:
    """按意图实例化四类 Agent，供服务层按分类取用。"""
    return {key: cls(llm, history_limit=history_limit) for key, cls in AGENT_CLASSES.items()}


__all__ = ["AGENT_CLASSES", "CATEGORY_LABELS", "build_agents"]
