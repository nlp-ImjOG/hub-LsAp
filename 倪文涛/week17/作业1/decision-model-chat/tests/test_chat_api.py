"""Loopback HTTP + upstream SSE + Streamlit tests, without any cloud calls."""

import json
import os
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import uvicorn

from frontend.api_client import ApiError, stream_chat
from tests.test_chat_service import answers, chunk


class FakeCloud(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(payload)
        if self.path == "/systemone":
            state = payload["state"]
            text = state["message"]
            if self.server.mode == "decision_error":
                self.send_error(500, "provider-private-detail")
                return
            if self.server.mode == "bad_decision":
                result = {"answers": answers("unknown")}
            else:
                pending = state["context"].get("pending_query")
                if text.startswith("DEMO") and text.strip().isalnum() and pending:
                    route, need = pending["route"], pending["data_need"]
                elif "诗" in text:
                    route, need = "non_shopping", "none"
                elif "退" in text:
                    route, need = "returns", "return_status" if "进度" in text or "处理到哪" in text else "none"
                elif "快递" in text or "物流" in text or "它到哪" in text:
                    route, need = "logistics", "logistics_status"
                elif "订单详情" in text:
                    route, need = "aftersales", "order_details"
                elif "耳机" in text:
                    route, need = "aftersales", "none"
                else:
                    route, need = "presales", "none"
                if self.server.mode == "irrelevant_query":
                    need = "order_details"
                result = {"answers": answers(route, need)}
            data = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def emit(value):
            body = "data: " + (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)) + "\n\n"
            # Split inside UTF-8 characters and event boundaries deliberately.
            raw = body.encode()
            for i in range(0, len(raw), 7):
                self.wfile.write(raw[i:i + 7])
                self.wfile.flush()
        try:
            emit({"choices": [{"delta": {"role": "assistant", "reasoning_content": "PRIVATE"}, "finish_reason": None}]})
            emit(chunk("【演示数据】第一段，"))
            self.server.first_piece.set()
            if self.server.gate is not None:
                self.server.gate.wait(5)
            if self.server.mode == "broken_stream":
                return
            if self.server.mode == "truncated":
                emit(chunk(None, "length"))
                emit("[DONE]")
                return
            emit(chunk("第二段。"))
            emit(chunk(None, "stop"))
            emit({"choices": [], "usage": {"total_tokens": 10}})
            emit("[DONE]")
        except (BrokenPipeError, ConnectionResetError):
            pass


class ChatApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader = patch("backend.integrations.aliyun_client.read_env_file", return_value={})
        loader.start()
        cls.addClassCleanup(loader.stop)
        cls.cloud = ThreadingHTTPServer(("127.0.0.1", 0), FakeCloud)
        cls.cloud.mode, cls.cloud.gate, cls.cloud.calls = "ok", None, []
        cls.cloud.first_piece = threading.Event()
        cls.cloud_thread = threading.Thread(target=cls.cloud.serve_forever, daemon=True)
        cls.cloud_thread.start()
        cloud_url = f"http://127.0.0.1:{cls.cloud.server_port}"
        cls.environment = patch.dict(os.environ, {"DASHSCOPE_API_KEY": "test-only-not-real",
            "JEV_API_URL": cloud_url + "/systemone", "CHAT_API_URL": cloud_url + "/chat/completions",
            "MODEL_TIMEOUT_SECONDS": "3", "BACKEND_TIMEOUT_SECONDS": "5"})
        cls.environment.start()
        cls.sock = socket.socket()
        cls.sock.bind(("127.0.0.1", 0))
        cls.url = f"http://127.0.0.1:{cls.sock.getsockname()[1]}"
        os.environ["BACKEND_URL"] = cls.url
        cls.server = uvicorn.Server(uvicorn.Config("backend.main:app", log_level="critical", access_log=False, lifespan="off"))
        cls.backend_thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [cls.sock]}, daemon=True)
        cls.backend_thread.start()
        deadline = time.monotonic() + 5
        while not cls.server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        if not cls.server.started:
            raise RuntimeError("Test backend did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.cloud.gate:
            cls.cloud.gate.set()
        cls.server.should_exit = True
        cls.backend_thread.join(5)
        cls.sock.close()
        cls.cloud.shutdown()
        cls.cloud.server_close()
        cls.environment.stop()

    def setUp(self):
        self.cloud.mode, self.cloud.gate, self.cloud.calls = "ok", None, []
        self.cloud.first_piece.clear()

    def payload(self, message="DEMO1002 的快递到哪了？", context=None):
        return {"turn_id": "api-test", "message": message, "history": [],
                "context": context or {"current_order_id": None, "pending_query": None}}

    def test_health_and_schema_validation(self):
        with urlopen(self.url + "/api/health") as response:
            self.assertEqual(json.load(response), {"status": "ok"})
        payload = self.payload("  ")
        req = Request(self.url + "/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        with self.assertRaises(HTTPError) as caught:
            urlopen(req)
        self.assertEqual(caught.exception.code, 422)
        caught.exception.close()
        self.assertEqual(self.cloud.calls, [])

    def test_first_delta_arrives_before_provider_finishes(self):
        self.cloud.gate = threading.Event()
        source = stream_chat(self.payload(), self.url)
        try:
            meta = next(source)
            first = next(source)
            self.assertEqual(meta[0], "meta")
            self.assertEqual(meta[1]["agent"], "LogisticsAgent")
            self.assertEqual(first, ("delta", {"turn_id": "api-test", "text": "【演示数据】第一段，"}))
            self.assertFalse(self.cloud.gate.is_set())
            self.cloud.gate.set()
            remaining = list(source)
            self.assertEqual([e for e, _ in remaining], ["delta", "done"])
            self.assertEqual(remaining[-1][1]["context"]["current_order_id"], "DEMO1002")
            self.assertEqual(len(self.cloud.calls), 2)
            self.assertTrue(self.cloud.calls[1]["stream"])
        finally:
            self.cloud.gate.set()
            source.close()

    def test_fixed_reply_and_followup_query(self):
        refusal = list(stream_chat(self.payload("帮我写首诗。"), self.url))
        self.assertEqual(refusal[1][1]["text"], "不知道")
        self.assertEqual(len(self.cloud.calls), 1)
        first = list(stream_chat(self.payload("我的快递到哪了？"), self.url))
        self.assertEqual(first[-1][1]["status"], "needs_clarification")
        second = list(stream_chat(self.payload("DEMO1002", first[-1][1]["context"]), self.url))
        self.assertEqual(second[-1][1]["context"]["current_order_id"], "DEMO1002")

    def test_nonshopping_with_conflicting_query_returns_only_unknown(self):
        self.cloud.mode = "irrelevant_query"
        result = list(stream_chat(self.payload("帮我写首诗。"), self.url))
        self.assertEqual([event for event, _ in result], ["meta", "delta", "done"])
        self.assertEqual("".join(data["text"] for event, data in result if event == "delta"), "不知道")
        self.assertIsNone(result[0][1]["agent"])
        self.assertEqual(result[-1][1]["status"], "completed")
        self.assertEqual(len(self.cloud.calls), 1)

    def test_pre_stream_and_mid_stream_errors(self):
        for mode in ("decision_error", "bad_decision", "broken_stream", "truncated"):
            self.cloud.mode = mode
            with self.subTest(mode=mode):
                received = []
                with self.assertRaises(ApiError) as caught:
                    for event in stream_chat(self.payload(), self.url):
                        received.append(event)
                self.assertNotIn("provider-private-detail", str(caught.exception))
                self.assertNotIn("done", [e for e, _ in received])
                if mode in {"broken_stream", "truncated"}:
                    self.assertEqual([e for e, _ in received], ["meta", "delta"])

    def test_streamlit_full_conversation_reset_and_retry(self):
        from streamlit.testing.v1 import AppTest
        path = Path(__file__).resolve().parents[1] / "frontend" / "app.py"
        page = AppTest.from_file(str(path), default_timeout=15).run()
        self.assertEqual(len(page.exception), 0)
        page.chat_input[0].set_value("DEMO1002 的快递到哪了？").run()
        self.assertEqual(len(page.exception), 0)
        self.assertEqual(page.session_state["context"]["current_order_id"], "DEMO1002")
        self.assertEqual(page.session_state["turns"][0]["text"], "【演示数据】第一段，第二段。")
        self.cloud.mode = "broken_stream"
        page.chat_input[0].set_value("DEMO1004 的退换货进度").run()
        failed = page.session_state["turns"][-1]
        self.assertIsNone(failed["done"])
        self.assertTrue(failed["error"])
        self.assertEqual(page.session_state["context"]["current_order_id"], "DEMO1002")
        self.assertEqual(len(failed["payload"]["history"]), 2)
        original_turn_id = failed["payload"]["turn_id"]
        self.cloud.mode = "ok"
        page.button(key="retry_1").click().run()
        self.assertEqual(len(page.exception), 0)
        self.assertEqual(len(page.session_state["turns"]), 2)
        retried = page.session_state["turns"][-1]
        self.assertEqual(retried["payload"]["turn_id"], original_turn_id)
        self.assertEqual(retried["text"], "【演示数据】第一段，第二段。")
        self.assertIsNotNone(retried["done"])
        self.assertEqual(retried["meta"]["route"], "returns")
        self.assertEqual(page.session_state["context"]["current_order_id"], "DEMO1004")
        page.button(key="new_session").click().run()
        self.assertEqual(page.session_state["turns"], [])
        self.assertIsNone(page.session_state["context"]["current_order_id"])

    def test_missing_configuration_is_explicit_and_never_uses_fake_fallback(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": ""}):
            with self.assertRaises(ApiError) as caught:
                list(stream_chat(self.payload(), self.url))
            self.assertIn("DASHSCOPE_API_KEY", str(caught.exception))
        self.assertEqual(self.cloud.calls, [])


if __name__ == "__main__":
    unittest.main()
