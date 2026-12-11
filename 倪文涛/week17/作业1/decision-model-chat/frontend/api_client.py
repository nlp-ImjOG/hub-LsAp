"""POST/SSE client used by Streamlit; never reads cloud credentials."""

import json
import math
import os
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ApiError(Exception):
    def __init__(self, message, retryable=True):
        super().__init__(message)
        self.retryable = retryable


def iter_sse(response):
    event, data, size = "message", [], 0
    first = True
    while True:
        raw = response.readline(1_048_577)
        if not raw:
            if data:
                raise ValueError("Incomplete SSE event")
            return
        size += len(raw)
        if size > 1_048_576:
            raise ValueError("SSE event too large")
        line = raw.decode("utf-8").rstrip("\r\n")
        if first:
            line = line.removeprefix("\ufeff")
            first = False
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data, size = "message", [], 0
        elif not line.startswith(":"):
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                event = value
            elif field == "data":
                data.append(value)


def stream_chat(payload, backend_url=None):
    url = (backend_url or os.getenv("BACKEND_URL", "http://127.0.0.1:8000")).rstrip("/") + "/api/chat"
    try:
        timeout = float(os.getenv("BACKEND_TIMEOUT_SECONDS", "75"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError
    except ValueError:
        raise ApiError("BACKEND_TIMEOUT_SECONDS 必须为正数。", False) from None
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), method="POST",
                      headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    seen_meta, seen_text = False, False
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "text/event-stream":
                raise ValueError("Expected SSE")
            for event, raw in iter_sse(response):
                data = json.loads(raw)
                if not isinstance(data, dict) or data.get("turn_id") != payload["turn_id"]:
                    raise ValueError("Invalid turn")
                if event == "meta":
                    if seen_meta or data.get("route") not in {"presales", "aftersales", "logistics", "returns", "non_shopping", "clarify"}:
                        raise ValueError("Invalid meta")
                    seen_meta = True
                elif event == "delta":
                    if not seen_meta or not isinstance(data.get("text"), str):
                        raise ValueError("Invalid delta")
                    seen_text = seen_text or bool(data["text"])
                elif event == "done":
                    if not seen_meta or not seen_text or data.get("status") not in {"completed", "needs_clarification"}:
                        raise ValueError("Invalid completion")
                    context = data.get("context")
                    if not isinstance(context, dict) or not {"current_order_id", "pending_query"} <= context.keys():
                        raise ValueError("Invalid context")
                    yield event, data
                    return
                elif event == "error":
                    raise ApiError(str(data.get("message", "回复未完成，请重试。")), bool(data.get("retryable", True)))
                else:
                    raise ValueError("Unknown event")
                yield event, data
            raise ApiError("连接已中断，回复未完成，请重试。")
    except HTTPError as exc:
        message, retryable = "后端请求失败，请检查服务状态。", exc.code != 422
        try:
            body = json.loads(exc.read(65536))
            if isinstance(body, dict) and isinstance(body.get("message"), str):
                message, retryable = body["message"], bool(body.get("retryable", retryable))
            elif exc.code == 422:
                message = "输入或会话数据不合法，请修改问题或新建会话。"
        except (ValueError, OSError):
            pass
        finally:
            exc.close()
        raise ApiError(message, retryable) from None
    except (URLError, OSError, HTTPException):
        raise ApiError("无法连接后端或连接已超时；当前回复未完成，请检查后端后重试。") from None
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise ApiError("后端流数据异常，回复未完成，请重试。") from None
