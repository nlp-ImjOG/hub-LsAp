"""pytest 公共 fixture：canned 决策模型响应与分类结果构造器。"""

import pytest

from classifier import ClassificationResult


@pytest.fixture
def canned_response() -> dict:
    """标准两问响应（门控 0.93 / 分类 return_exchange 置信 0.87）。"""
    return {
        "model": "decision-model",
        "request_id": "req-123",
        "latency_ms": 320,
        "answers": {
            "is_shopping": {"type": "noul", "noul": 0.93},
            "category": {
                "type": "choice",
                "choice": "return_exchange",
                "confidence": 0.87,
                "probabilities": {
                    "pre_sale": 0.02,
                    "after_sale": 0.03,
                    "logistics": 0.08,
                    "return_exchange": 0.87,
                },
            },
        },
        "usage": {"input_tokens": 279},
    }


@pytest.fixture
def make_classification():
    """分类结果构造器（路由决策测试用，无需网络）。"""

    def _make(
        is_shopping: float = 0.95,
        category: str = "pre_sale",
        confidence: float | None = 0.9,
    ) -> ClassificationResult:
        return ClassificationResult(
            is_shopping=is_shopping,
            category=category,
            confidence=confidence,
            probabilities=None,
            request_id="req-test",
            latency_ms=100,
            raw={},
        )

    return _make
