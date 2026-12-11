"""接口层测试：用 TestClient + 打桩，不产生真实网络调用。"""

import pytest
from fastapi.testclient import TestClient

import app as backend


DECISION = {
    "answers": {
        "is_shopping": {"type": "choice", "choice": "购物相关", "confidence": 0.98,
                        "probabilities": {"购物相关": 0.99, "非购物": 0.01}},
        "category": {"type": "choice", "choice": "售前", "confidence": 0.95},
    }
}
NON_SHOPPING = {"answers": {"is_shopping": {"type": "choice", "choice": "非购物", "confidence": 0.9,
                                            "probabilities": {"购物相关": 0.02, "非购物": 0.98}}}}
LOW_CONFIDENCE = {
    "answers": {
        "is_shopping": {"type": "choice", "probabilities": {"购物相关": 0.99}},
        "category": {"type": "choice", "choice": "售前", "confidence": 0.5},
    }
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")
    backend._sessions.clear()
    monkeypatch.setattr("chatbot.ShoppingChatbot._post_json", lambda self, url, payload: DECISION)
    monkeypatch.setattr("chatbot.ShoppingChatbot._create_chat", lambda self, messages: "这是回复")
    return TestClient(backend.app)


def test_health_reports_key_state(client):
    body = client.get("/api/health").json()
    assert body["ok"] is True
    assert body["key_set"] is True


def test_chat_returns_reply_category_and_status(client):
    response = client.post("/api/chat", json={"message": "这个耳机有货吗？"})
    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "这是回复"
    assert body["category"] == "售前"
    assert body["status"] == "shopping"
    assert body["session_id"]


def test_same_session_keeps_history(client):
    first = client.post("/api/chat", json={"message": "这个耳机有货吗？"}).json()
    sid = first["session_id"]
    client.post("/api/chat", json={"message": "那多少钱", "session_id": sid})
    assert len(backend._sessions[sid].history) == 4


def test_non_shopping_returns_fixed_line(client, monkeypatch):
    monkeypatch.setattr("chatbot.ShoppingChatbot._post_json", lambda self, url, payload: NON_SHOPPING)
    body = client.post("/api/chat", json={"message": "今天天气怎么样？"}).json()
    assert body["reply"] == "不知道，我只能回答购物相关问题"
    assert body["status"] == "non_shopping"
    assert body["category"] is None


def test_low_confidence_returns_retry_line(client, monkeypatch):
    monkeypatch.setattr("chatbot.ShoppingChatbot._post_json", lambda self, url, payload: LOW_CONFIDENCE)
    body = client.post("/api/chat", json={"message": "随便问问"}).json()
    assert body["reply"] == "请换个说法"
    assert body["status"] == "low_confidence"


def test_upstream_error_returns_busy_status(client, monkeypatch):
    def boom(self, url, payload):
        raise RuntimeError("upstream 500")

    monkeypatch.setattr("chatbot.ShoppingChatbot._post_json", boom)
    body = client.post("/api/chat", json={"message": "这个耳机有货吗？"}).json()
    assert body["status"] == "busy"
    assert "服务繁忙" in body["reply"]


def test_blank_message_is_rejected(client):
    assert client.post("/api/chat", json={"message": "   "}).status_code == 422


def test_missing_key_returns_503(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setattr(backend.config, "API_KEY", None)
    backend._sessions.clear()
    client = TestClient(backend.app)
    assert client.post("/api/chat", json={"message": "你好"}).status_code == 503
