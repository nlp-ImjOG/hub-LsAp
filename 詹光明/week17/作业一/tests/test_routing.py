"""离线路由测试：用假 Jev / 假 Agent 验证分类阈值、路由和异常处理。"""

from __future__ import annotations

import unittest

from backend.config import Settings
from backend.jev import JevError
from backend.schemas import (
    AGENT_ERROR_REPLY,
    SERVICE_ERROR_REPLY,
    UNKNOWN_REPLY,
    Classification,
)
from backend.service import ChatService


class FakeJev:
    def __init__(
        self,
        *,
        probability: float = 0.9,
        category: str = "presales",
        error: Exception | None = None,
        probabilities: dict[str, float] | None = None,
    ) -> None:
        self.probability = probability
        self.category = category
        self.error = error
        self.calls: list[tuple[str, str]] = []
        self.probabilities = probabilities or {}

    def classify(self, recent_dialogue: str, latest_question: str) -> Classification:
        self.calls.append((recent_dialogue, latest_question))
        if self.error is not None:
            raise self.error
        return Classification(
            shopping_probability=self.probability,
            is_shopping=self.probability >= 0.5,
            threshold=0.5,
            category=self.category,
            category_confidence=0.9,
            category_probabilities=self.probabilities
            or {self.category: 0.9},
        )


class FakeResponder:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[str] = []

    def respond(self, agent_key: str, messages) -> str:
        self.calls.append(agent_key)
        if self.error is not None:
            raise self.error
        return f"{agent_key} 的回复"


def make_service(jev: FakeJev, responder: FakeResponder) -> ChatService:
    return ChatService(
        Settings(api_key="test-key"),
        jev=jev,
        responder=responder,
    )


class RoutingTests(unittest.TestCase):
    def test_non_shopping_replies_unknown(self) -> None:
        jev = FakeJev(probability=0.2)
        responder = FakeResponder()
        service = make_service(jev, responder)

        result = service.chat("s1", "今天天气怎么样？")

        self.assertEqual(result.reply, UNKNOWN_REPLY)
        self.assertEqual(result.route, "unknown")
        self.assertEqual(responder.calls, [])
        self.assertFalse(result.classification.is_shopping)
        self.assertAlmostEqual(
            result.classification.shopping_probability, 0.2
        )

    def test_probability_equal_to_threshold_is_shopping(self) -> None:
        jev = FakeJev(probability=0.5, category="presales")
        responder = FakeResponder()
        service = make_service(jev, responder)

        result = service.chat("s1", "推荐一款耳机")

        self.assertEqual(result.route, "presales")
        self.assertEqual(responder.calls, ["presales"])

    def test_each_category_routes_to_its_agent(self) -> None:
        for category in ("presales", "aftersales", "logistics", "returns"):
            with self.subTest(category=category):
                jev = FakeJev(probability=0.95, category=category)
                responder = FakeResponder()
                service = make_service(jev, responder)

                result = service.chat(f"session-{category}", "购物问题")

                self.assertEqual(result.route, category)
                self.assertEqual(result.reply, f"{category} 的回复")
                self.assertEqual(responder.calls, [category])

    def test_jev_error_does_not_reply_unknown(self) -> None:
        jev = FakeJev(error=JevError("网络错误"))
        responder = FakeResponder()
        service = make_service(jev, responder)

        result = service.chat("s1", "这款耳机好吗")

        self.assertEqual(result.route, "error")
        self.assertEqual(result.reply, SERVICE_ERROR_REPLY)
        self.assertNotEqual(result.reply, UNKNOWN_REPLY)
        self.assertIn("网络错误", result.error or "")
        self.assertEqual(responder.calls, [])

    def test_invalid_category_is_service_error(self) -> None:
        jev = FakeJev(probability=0.95, category="unknown_category")
        responder = FakeResponder()
        service = make_service(jev, responder)

        result = service.chat("s1", "购物问题")

        self.assertEqual(result.route, "error")
        self.assertEqual(result.reply, SERVICE_ERROR_REPLY)
        self.assertEqual(responder.calls, [])

    def test_agent_error_returns_readable_message(self) -> None:
        jev = FakeJev(probability=0.95, category="logistics")
        responder = FakeResponder(error=RuntimeError("模型超时"))
        service = make_service(jev, responder)

        result = service.chat("s1", "我的快递到哪了")

        self.assertEqual(result.route, "logistics")
        self.assertEqual(result.reply, AGENT_ERROR_REPLY)
        self.assertIn("模型超时", result.error or "")

    def test_multi_turn_context_is_passed_to_jev(self) -> None:
        jev = FakeJev(probability=0.95, category="returns")
        responder = FakeResponder()
        service = make_service(jev, responder)

        service.chat("same-session", "怎么退货，运费谁出？")
        service.chat("same-session", "那退款要几天？")

        self.assertEqual(len(jev.calls), 2)
        first_dialogue, first_question = jev.calls[0]
        second_dialogue, second_question = jev.calls[1]

        self.assertEqual(first_dialogue, "")
        self.assertEqual(first_question, "怎么退货，运费谁出？")
        self.assertIn("怎么退货，运费谁出？", second_dialogue)
        self.assertIn("的回复", second_dialogue)
        self.assertEqual(second_question, "那退款要几天？")

    def test_sessions_do_not_share_history(self) -> None:
        jev = FakeJev(probability=0.95, category="presales")
        responder = FakeResponder()
        service = make_service(jev, responder)

        service.chat("session-a", "第一个会话的问题")
        service.chat("session-b", "第二个会话的问题")

        second_dialogue, second_question = jev.calls[1]
        self.assertEqual(second_dialogue, "")
        self.assertEqual(second_question, "第二个会话的问题")


class JevParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        from backend.jev import HttpJevClassifier

        self.client = HttpJevClassifier(
            base_url="https://example.com/compatible-mode/v1",
            api_key="test",
            model="decision-model",
            threshold=0.5,
            timeout_seconds=1,
            max_retries=0,
        )

    def test_parse_valid_response(self) -> None:
        result = self.client._parse(
            {
                "answers": {
                    "is_shopping": {"type": "noul", "noul": 0.97},
                    "category": {
                        "type": "choice",
                        "choice": "presales",
                        "confidence": 0.93,
                        "probabilities": {
                            "presales": 0.93,
                            "aftersales": 0.01,
                            "logistics": 0.02,
                            "returns": 0.04,
                        },
                    },
                },
                "latency_ms": 48.2,
            }
        )

        self.assertTrue(result.is_shopping)
        self.assertEqual(result.category, "presales")
        self.assertAlmostEqual(result.category_confidence, 0.93)
        self.assertAlmostEqual(result.latency_ms, 48.2)

    def test_parse_rejects_missing_fields(self) -> None:
        with self.assertRaises(JevError):
            self.client._parse({"answers": {}})

    def test_parse_rejects_invalid_category(self) -> None:
        with self.assertRaises(JevError):
            self.client._parse(
                {
                    "answers": {
                        "is_shopping": {"type": "noul", "noul": 0.9},
                        "category": {
                            "type": "choice",
                            "choice": "not-a-category",
                            "confidence": 0.9,
                            "probabilities": {},
                        },
                    }
                }
            )


if __name__ == "__main__":
    unittest.main()
