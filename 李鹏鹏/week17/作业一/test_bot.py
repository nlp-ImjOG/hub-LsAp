"""离线自检：不连网、不花 token，只验证路由与兜底逻辑。python test_bot.py"""
import agents
import bot

calls: list[tuple[str, str]] = []


class FakeJev:
    def __init__(self, p_shopping: float, choice: str):
        self.p_shopping, self.choice = p_shopping, choice

    def decide(self, state, questions):
        assert set(questions) == {"is_shopping", "category"}, questions
        return {
            "is_shopping": {"type": "noul", "noul": self.p_shopping},
            "category": {"type": "choice", "choice": self.choice, "confidence": 0.9},
        }


# 用假 Agent 顶替真实 LLM 调用
agents.answer = lambda category, question, history=None: (
    calls.append((category, question)) or f"{category} 的回复"
)


def run(p_shopping: float, choice: str, question: str = "这个尺码偏大吗"):
    calls.clear()
    return bot.ShoppingBot(jev=FakeJev(p_shopping, choice)).ask(question)


# 1. 非购物相关 → 不知道，且不调用任何 Agent
assert run(0.02, "presale", "帮我写个快排") == (None, bot.UNKNOWN_REPLY), "非购物问题应回答不知道"
assert calls == [], "非购物问题不应触发 Agent"

# 2. 四类购物问题各自路由到自己的 Agent
for category in agents.PROMPTS:
    assert run(0.98, category) == (category, f"{category} 的回复"), category
    assert calls == [(category, "这个尺码偏大吗")], category

# 3. other / 未知类别 → 售后兜底
assert run(0.98, "other")[0] == bot.FALLBACK_CATEGORY, "other 应兜底到售后"
assert run(0.98, "unknown_key")[0] == bot.FALLBACK_CATEGORY, "未知类别应兜底到售后"

# 4. 阈值边界：等于阈值按购物处理
assert run(0.5, "logistics")[0] == "logistics", "noul == threshold 应视为购物相关"

# 5. 多轮：history 累积，且追问时把上一轮问题带给 Jev
shopping_bot = bot.ShoppingBot(jev=FakeJev(0.98, "returns"))
shopping_bot.ask("耳机能退吗")
assert len(shopping_bot.history) == 2
assert "previous_question" in shopping_bot._state("那运费谁出"), "追问应携带上一轮问题"

print("全部 10 项断言通过")
