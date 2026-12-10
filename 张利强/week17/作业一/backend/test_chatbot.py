"""购物对话机器人行为测试：全部网络调用均被替换，不需要有效 API Key。"""

import pytest

import config
import prompts
from chatbot import ShoppingChatbot

NON_SHOPPING_REPLY = "不知道，我只能回答购物相关问题"
RETRY_REPLY = "请换个说法"
BUSY_REPLY = "服务繁忙，请稍后再试"


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")


def make_bot(decision, reply="已生成回复"):
    """构造机器人，并把决策模型与回复生成替换成本地假实现。"""
    bot = ShoppingChatbot()
    calls = {"generate": []}

    def fake_post(url, payload):
        if callable(decision):
            return decision(url, payload)
        return decision

    def fake_generate(messages):
        calls["generate"].append(messages)
        return reply

    bot._post_json = fake_post
    bot._create_chat = fake_generate
    return bot, calls


def decision_payload(noul=0.9, category="售前", confidence=0.9):
    return {"is_shopping": {"noul": noul}, "category": {"choice": category, "confidence": confidence}}


def test_non_shopping_question_returns_fixed_line():
    bot, calls = make_bot(decision_payload(noul=0.2))
    assert bot.handle("今天天气怎么样？", []) == NON_SHOPPING_REPLY
    assert calls["generate"] == []


def test_low_confidence_returns_retry_line():
    bot, calls = make_bot(decision_payload(confidence=0.5))
    assert bot.handle("随便问问", []) == RETRY_REPLY
    assert calls["generate"] == []


def test_missing_category_returns_retry_line():
    bot, calls = make_bot({"is_shopping": {"noul": 0.9}})
    assert bot.handle("随便问问", []) == RETRY_REPLY
    assert calls["generate"] == []


def test_out_of_range_confidence_is_treated_as_missing():
    bot, calls = make_bot(decision_payload(confidence=1.4))
    assert bot.handle("随便问问", []) == RETRY_REPLY
    assert calls["generate"] == []


def test_confident_category_is_routed_to_its_agent():
    bot, calls = make_bot(decision_payload(category="物流", confidence=0.92), reply="物流回复")
    assert bot.handle("我的快递到哪了", []) == "物流回复"
    assert len(calls["generate"]) == 1
    assert "物流" in calls["generate"][0][0]["content"]


def test_decision_model_failure_returns_busy_line():
    def boom(url, payload):
        raise TimeoutError("timeout")

    bot, _ = make_bot(boom)
    assert bot.handle("这个耳机有货吗？", []) == BUSY_REPLY


def test_reply_generation_failure_returns_busy_line():
    bot, _ = make_bot(decision_payload())

    def boom(messages):
        raise RuntimeError("upstream 500")

    bot._create_chat = boom
    assert bot.handle("这个耳机有货吗？", []) == BUSY_REPLY


def test_decision_request_carries_questions_and_current_message_only():
    seen = {}
    bot, _ = make_bot(lambda url, payload: seen.update(payload) or decision_payload())
    bot.handle("这个耳机有货吗？", [{"role": "user", "content": "你好"}])
    assert set(seen["questions"]) == {"is_shopping", "category"}
    assert seen["state"]["history"] == [{"role": "user", "content": "这个耳机有货吗？"}]


def test_decision_history_can_be_enabled_by_config(monkeypatch):
    monkeypatch.setattr(config, "DECISION_HISTORY_TURNS", 2)
    seen = {}
    bot, _ = make_bot(lambda url, payload: seen.update(payload) or decision_payload())
    bot.handle("这个耳机有货吗？", [{"role": "user", "content": "你好"}])
    assert [m["content"] for m in seen["state"]["history"]] == ["你好", "这个耳机有货吗？"]


def test_generate_reply_message_order_is_system_history_user():
    seen = {}
    bot = ShoppingChatbot()
    bot._create_chat = lambda messages: seen.setdefault("messages", messages) and "ok"
    history = [
        {"role": "user", "content": "这个耳机有货吗？"},
        {"role": "assistant", "content": "有货"},
    ]
    bot.generate_reply("售前", "那多少钱", history)
    messages = seen["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[-1]["content"] == "那多少钱"
    assert messages[0]["content"] == prompts.CATEGORY_PROMPTS["售前"]


def test_chat_feeds_previous_turns_to_reply_generation():
    bot, calls = make_bot(decision_payload())
    bot.chat("这个耳机有货吗？")
    bot.chat("那多少钱")
    messages = calls["generate"][1]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == "这个耳机有货吗？"
    assert messages[2]["content"] == "已生成回复"
    assert messages[3]["content"] == "那多少钱"


def test_chat_trims_history_to_max_turns():
    bot, _ = make_bot(decision_payload())
    for i in range(config.MAX_HISTORY_TURNS + 5):
        bot.chat(f"第{i}轮")
    assert len(bot.history) == config.MAX_HISTORY_TURNS * 2


def test_missing_api_key_fails_fast(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        ShoppingChatbot()


def test_real_response_with_answers_wrapper_is_parsed():
    bot, calls = make_bot({
        "answers": {
            "is_shopping": {"type": "choice", "choice": "购物相关", "confidence": 0.98,
                            "probabilities": {"购物相关": 0.99, "非购物": 0.01}},
            "category": {"type": "choice", "choice": "物流", "confidence": 0.97},
        }
    }, reply="物流回复")
    assert bot.handle("我的快递到哪了", []) == "物流回复"


def test_noul_answer_still_parsed():
    bot, _ = make_bot({"answers": {"is_shopping": {"type": "noul", "noul": 0.1}}})
    assert bot.handle("今天天气怎么样？", []) == NON_SHOPPING_REPLY


def test_shopping_question_sends_criteria_in_configured_mode():
    seen = {}
    bot, _ = make_bot(lambda url, payload: seen.update(payload) or decision_payload())
    bot.handle("这个耳机有货吗？", [])
    question = seen["questions"]["is_shopping"]
    assert question["type"] == config.IS_SHOPPING_QUESTION
    if question["type"] == "noul":
        assert set(question["noul"]["criteria"]) == {"true", "false"}
    else:
        assert set(question["criteria"]) == set(prompts.SHOPPING_CRITERIA)
    assert set(seen["questions"]["category"]["criteria"]) == set(prompts.CATEGORY_CRITERIA)


def test_busy_reply_keeps_last_error_for_diagnosis():
    def boom(url, payload):
        raise RuntimeError("401 invalid_api_key")

    bot, _ = make_bot(boom)
    assert bot.handle("这个耳机有货吗？", []) == BUSY_REPLY
    assert "401" in bot.last_error


def test_explicit_config_api_key_is_used_before_env(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-env")
    monkeypatch.setattr(config, "API_KEY", "sk-config")
    assert ShoppingChatbot().api_key == "sk-config"


def test_env_file_overrides_stale_shell_variable(monkeypatch, tmp_path):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-stale")
    env_file = tmp_path / ".env"
    env_file.write_text('DASHSCOPE_API_KEY="sk-from-file"\n# 注释\nOTHER=1\n', encoding="utf-8")

    config.load_env_file(str(env_file))
    import os

    assert os.environ["DASHSCOPE_API_KEY"] == "sk-from-file"
    assert os.environ["OTHER"] == "1"
