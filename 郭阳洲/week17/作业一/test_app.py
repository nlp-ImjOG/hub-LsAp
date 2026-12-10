"""离线验证 Jev 请求和客服路由。"""

import io
import json
import unittest
from unittest.mock import Mock, patch

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from agents import create_specialists
from app import BASE_URL, DecisionError, respond


def decision_response(intent: str) -> io.BytesIO:
    return io.BytesIO(
        json.dumps({"answers": {"intent": {"choice": intent, "confidence": 0.9}}}).encode()
    )


class ShoppingBotTest(unittest.TestCase):
    def setUp(self) -> None:
        model = FakeListChatModel(responses=["模拟客服回复"])
        self.agents = {
            intent: Mock(wraps=agent)
            for intent, agent in create_specialists(model).items()
        }

    @patch("app.urlopen")
    def test_shopping_questions_call_one_specialist(self, urlopen: Mock) -> None:
        examples = {
            "presales": "这款鞋有 42 码吗？",
            "aftersales": "刚买的耳机只有一边有声音，怎么排查？",
            "logistics": "快递显示签收了，但我没有收到，怎么办？",
            "returns": "耳机只有一边有声音，我想换一副。",
        }
        for intent, question in examples.items():
            with self.subTest(intent=intent):
                for agent in self.agents.values():
                    agent.reset_mock()
                urlopen.reset_mock()
                urlopen.return_value = decision_response(intent)

                decision, reply = respond(question, "test-key", self.agents)

                self.assertEqual(decision.intent, intent)
                self.assertEqual(reply, "模拟客服回复")
                urlopen.assert_called_once()
                request = urlopen.call_args.args[0]
                payload = json.loads(request.data)
                self.assertEqual(request.full_url, f"{BASE_URL}/systemone")
                self.assertEqual(payload["model"], "decision-model")
                self.assertEqual(payload["state"]["user_question"], question)
                self.assertEqual(payload["questions"]["intent"]["type"], "choice")
                self.assertEqual(
                    set(payload["questions"]["intent"]["criteria"]),
                    {*examples, "other"},
                )
                for name, agent in self.agents.items():
                    self.assertEqual(agent.invoke.call_count, int(name == intent))

    @patch("app.urlopen")
    def test_non_shopping_bypasses_all_agents(self, urlopen: Mock) -> None:
        urlopen.return_value = decision_response("other")

        decision, reply = respond("北京明天会下雨吗？", "test-key", self.agents)

        self.assertEqual(decision.intent, "other")
        self.assertEqual(reply, "不知道")
        for agent in self.agents.values():
            agent.invoke.assert_not_called()

    @patch("app.urlopen")
    def test_unknown_intent_is_a_decision_error(self, urlopen: Mock) -> None:
        urlopen.return_value = decision_response("unexpected")

        with self.assertRaises(DecisionError):
            respond("这款鞋有 42 码吗？", "test-key", self.agents)

        for agent in self.agents.values():
            agent.invoke.assert_not_called()


if __name__ == "__main__":
    unittest.main()
