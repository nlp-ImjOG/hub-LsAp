"""四类回复 Agent 的公共基类。"""
from ..base.llm_client import ChatLLM

# 所有回复 Agent 共享的输出约束，避免各文件重复维护。
COMMON_RULES = """
【回复要求】
- 用中文口语化简短回答，一般不超过 4 句话。
- 只回答与本次购物问题相关的内容；不知道的信息不要编造。
- 涉及具体订单、物流单号、退款金额等事实时，如果用户没提供，就请用户提供订单号或相关凭证。
- 不承诺平台政策之外的补偿，不做法律或医疗建议。
- 如果用户问题其实偏到别的购物环节，先回答能回答的部分，再提示可以继续询问对应问题。
""".strip()


class BaseReplyAgent:
    """一类购物问题的回复者：持有专属提示词，调用共享的 LLM 客户端。"""

    category = ""
    name = ""
    role_prompt = ""

    def __init__(self, llm: ChatLLM, history_limit: int = 10):
        self._llm = llm
        self._history_limit = history_limit

    @property
    def system_prompt(self) -> str:
        return f"{self.role_prompt.strip()}\n\n{COMMON_RULES}"

    def reply(self, question: str, history=None) -> str:
        recent = list(history or [])[-self._history_limit:]
        return self._llm.chat(
            system_prompt=self.system_prompt,
            question=question,
            history=recent,
        )
