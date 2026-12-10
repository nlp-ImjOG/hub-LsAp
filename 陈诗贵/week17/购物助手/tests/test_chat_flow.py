"""对话链路的单元测试：全部使用替身，不调用真实 API。"""
import tempfile
import unittest
from pathlib import Path

from agent import IntentRouter, ShoppingGuard, build_agents
from agent.base import JEVError
from agent.replies import AGENT_CLASSES
from service.chat import ChatService

VALID_SESSION = "0123456789abcdef0123456789abcdef"


class FakeAnswer:
    def __init__(self, choice):
        self.choice = choice


class FakeResponse:
    def __init__(self, answers):
        self.answers = answers


class FakeJEV:
    """按预设返回 is_shopping / category，并记录调用次数。"""

    def __init__(self, shopping="shopping", category="pre_sale", fail=False):
        self.shopping = shopping
        self.category = category
        self.fail = fail
        self.calls = []

    def decide(self, *, state, questions):
        if self.fail:
            raise JEVError("模拟 JEV 故障")
        self.calls.append(tuple(questions.keys()))
        if "is_shopping" in questions:
            return FakeResponse({"is_shopping": FakeAnswer(self.shopping)})
        return FakeResponse({"category": FakeAnswer(self.category)})


class FakeLLM:
    """记录每次调用看到的历史长度，返回可断言的前缀。"""

    def __init__(self):
        self.history_sizes = []
        self.prompts = []

    def chat(self, *, system_prompt, question, history=None):
        self.history_sizes.append(len(history or []))
        self.prompts.append(system_prompt)
        return f"回复::{question}"


class ChatServiceTest(unittest.TestCase):
    def build(self, shopping="shopping", category="pre_sale", fail=False, history_limit=10):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        jev = FakeJEV(shopping=shopping, category=category, fail=fail)
        llm = FakeLLM()
        service = ChatService(
            guard=ShoppingGuard(jev),
            intent_router=IntentRouter(jev),
            agents=build_agents(llm, history_limit=history_limit),
            root=Path(self.tmp.name),
            history_limit=history_limit,
        )
        return service, jev, llm

    def test_out_of_scope_replies_unknown_without_agent(self):
        service, jev, llm = self.build(shopping="not_shopping")
        result = service.handle("今天天气怎么样？")
        self.assertFalse(result.is_shopping)
        self.assertEqual(result.category, "out_of_scope")
        self.assertEqual(result.answer, "不知道")
        self.assertEqual(llm.history_sizes, [])
        self.assertEqual(jev.calls, [("is_shopping",)])

    def test_four_intents_dispatch_to_own_agent(self):
        for category in ("pre_sale", "after_sale", "logistics", "return_exchange"):
            with self.subTest(category=category):
                service, _, _ = self.build(category=category)
                result = service.handle("测试问题")
                self.assertEqual(result.category, category)
                self.assertEqual(result.agent, AGENT_CLASSES[category].name)
                self.assertTrue(result.answer.startswith("回复::"))
                self.assertEqual(len(service._router._jev.calls), 2)

    def test_unknown_choice_falls_back_to_pre_sale(self):
        service, _, _ = self.build(category="weird_value")
        result = service.handle("测试问题")
        self.assertEqual(result.category, "pre_sale")

    def test_empty_message_rejected(self):
        service, _, _ = self.build()
        with self.assertRaises(ValueError):
            service.handle("   ")

    def test_illegal_session_id_rejected(self):
        service, _, _ = self.build()
        with self.assertRaises(ValueError):
            service.handle("有现货吗", "../../etc/passwd")

    def test_archive_grows_and_history_is_passed(self):
        service, _, llm = self.build()
        first = service.handle("这款耳机有现货吗？", VALID_SESSION)
        self.assertEqual(llm.history_sizes[0], 0)
        second = service.handle("什么时候能发货？", VALID_SESSION)
        self.assertEqual(llm.history_sizes[1], 2)
        self.assertEqual(first.session_id, second.session_id)

        from storage.archive import SessionArchive
        messages = SessionArchive(Path(self.tmp.name), VALID_SESSION).messages()
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[0]["role"], "user")
        self.assertEqual(messages[1]["role"], "assistant")

    def test_history_limit_caps_context(self):
        service, _, llm = self.build(history_limit=2)
        for text in ("第一问", "第二问", "第三问"):
            service.handle(text, VALID_SESSION)
        self.assertEqual(llm.history_sizes, [0, 2, 2])

    def test_jev_failure_propagates(self):
        service, _, _ = self.build(fail=True)
        with self.assertRaises(JEVError):
            service.handle("有现货吗")


if __name__ == "__main__":
    unittest.main()
