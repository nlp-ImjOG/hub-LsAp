"""agents 单元测试：注册表完整性、get_agent_text（不调真实 LLM）。

对应设计文档 §8.2 A1–A3。
"""

import pytest

import agents
import config
from classifier import Route


class Msg:
    """最小消息桩，模拟 LangChain 消息对象。"""

    def __init__(self, type_, content):
        self.type = type_
        self.content = content


@pytest.fixture
def agent_registry(monkeypatch):
    """构造 Agent 注册表（仅实例化，不发起网络请求）。"""
    monkeypatch.setattr(config, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(config, "OPENAI_BASE_URL", None)
    monkeypatch.setattr(config, "OPENAI_MODEL", "test-model")
    return agents.create_all_agents()


def test_a1_registry_has_exactly_four_domain_agents(agent_registry):
    specialists, _reviewer = agent_registry
    assert set(specialists) == {
        Route.PRE_SALE,
        Route.AFTER_SALE,
        Route.LOGISTICS,
        Route.RETURN_EXCHANGE,
    }


def test_a2_tool_binding_completeness():
    # 每个领域 Agent 恰挂 1 个 playbook 工具；reviewer 无工具
    assert set(agents.SPECIALIST_TOOLS) == {
        Route.PRE_SALE,
        Route.AFTER_SALE,
        Route.LOGISTICS,
        Route.RETURN_EXCHANGE,
    }
    for tools in agents.SPECIALIST_TOOLS.values():
        assert len(tools) == 1
    assert agents.REVIEWER_TOOLS == []


def test_a3_get_agent_text_extracts_last_ai_message():
    result = {"messages": [Msg("human", "q"), Msg("ai", "草稿文本")]}
    assert agents.get_agent_text(result) == "草稿文本"

    # 列表型 content 序列化为 JSON
    result2 = {"messages": [Msg("ai", [{"text": "x"}])]}
    assert "x" in agents.get_agent_text(result2)

    # 无 AI 消息 → ValueError
    with pytest.raises(ValueError):
        agents.get_agent_text({"messages": [Msg("human", "q")]})


def test_specialist_prompts_match_registry():
    # prompt 与工具注册表的领域键一致
    assert set(agents.SPECIALIST_PROMPTS) == set(agents.SPECIALIST_TOOLS)
    for route, prompt in agents.SPECIALIST_PROMPTS.items():
        tool_name = agents.SPECIALIST_TOOLS[route][0].name
        assert tool_name in prompt  # prompt 中明确指引调用对应工具
