"""Separate Jev and Chat Completions adapters; no credentials in errors/logs."""

import json
import math
import os
import re
import shlex
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def read_env_file():
    """Read this project's .env without executing it or mutating os.environ."""
    try:
        lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError):
        raise ServiceError("CONFIG_INVALID", "无法读取项目根目录的 .env，请检查文件权限和编码。", 503, False) from None
    values = {}
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").strip()
        key, separator, value = line.partition("=")
        key = key.strip()
        try:
            if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                raise ValueError
            values[key] = " ".join(shlex.split(value, comments=True, posix=True))
        except ValueError:
            raise ServiceError("CONFIG_INVALID", f".env 第 {number} 行格式不正确，请使用 KEY=VALUE。", 503, False) from None
    return values


def iter_sse(response):
    """Read complete SSE events; readline joins fragmented network packets."""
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


class ServiceError(Exception):
    def __init__(self, code, message, http_status=502, retryable=True):
        super().__init__(message)
        self.code, self.message = code, message
        self.http_status, self.retryable = http_status, retryable

    def payload(self, turn_id):
        return {"turn_id": turn_id, "status": "error", "code": self.code,
                "message": self.message, "retryable": self.retryable}


def settings():
    env = {**read_env_file(), **os.environ}
    key = env.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise ServiceError("CONFIG_MISSING", "请在项目根目录 .env 或后端环境变量中配置 DASHSCOPE_API_KEY。", 503, False)
    try:
        timeout = float(env.get("MODEL_TIMEOUT_SECONDS", "30"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError
    except ValueError:
        raise ServiceError("CONFIG_INVALID", "MODEL_TIMEOUT_SECONDS 必须为正数。", 503, False) from None
    config = {
        "key": key, "timeout": timeout,
        "jev_url": env.get("JEV_API_URL", "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone"),
        "chat_url": env.get("CHAT_API_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"),
        "jev_model": env.get("JEV_MODEL", "decision-model-preview"),
        "chat_model": env.get("CHAT_MODEL", "qwen-plus"),
    }
    for name in ("jev_url", "chat_url"):
        url = urlsplit(config[name])
        if url.scheme not in {"http", "https"} or not url.netloc or url.username or url.password:
            raise ServiceError("CONFIG_INVALID", "请检查后端模型接口地址。", 503, False)
        if url.scheme == "http" and url.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ServiceError("CONFIG_INVALID", "远程模型接口必须使用 HTTPS。", 503, False)
    if not config["jev_model"] or not config["chat_model"]:
        raise ServiceError("CONFIG_INVALID", "模型名称不能为空。", 503, False)
    return config


def open_model(config, url, payload):
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), method="POST",
                      headers={"Authorization": f"Bearer {config['key']}",
                               "Content-Type": "application/json", "Accept": "text/event-stream, application/json"})
    return urlopen(request, timeout=config["timeout"])


def transport_error(error, stage):
    is_timeout = isinstance(error, TimeoutError) or (
        isinstance(error, URLError) and isinstance(error.reason, TimeoutError))
    label = "识别" if stage == "DECISION" else "回复生成"
    if isinstance(error, HTTPError):
        status = error.code
        error.close()
        return ServiceError(f"{stage}_HTTP_ERROR",
                            f"{label}服务返回 HTTP {status}，请检查模型权限、接口配置或稍后重试。",
                            502, status not in {400, 401, 403, 404})
    return ServiceError(f"{stage}_{'TIMEOUT' if is_timeout else 'UNAVAILABLE'}",
                        f"{label}{'超时' if is_timeout else '服务暂不可用'}，请重试。",
                        504 if is_timeout else 502)


def classify(state, questions):
    config = settings()
    try:
        with open_model(config, config["jev_url"], {"model": config["jev_model"],
                        "state": state, "questions": questions}) as response:
            result = json.load(response)
        if not isinstance(result, dict) or not isinstance(result.get("answers"), dict):
            raise ValueError
        return result["answers"]
    except (HTTPError, URLError, OSError, HTTPException) as exc:
        raise transport_error(exc, "DECISION") from None
    except (ValueError, TypeError, UnicodeError):
        raise ServiceError("DECISION_FORMAT", "识别服务返回格式不正确，请重试。") from None


def stream_chat(messages):
    config = settings()
    payload = {"model": config["chat_model"], "messages": messages, "stream": True,
               "max_tokens": 2048}
    finish_reason, has_text = None, False
    try:
        with open_model(config, config["chat_url"], payload) as response:
            if response.headers.get_content_type() != "text/event-stream":
                raise ValueError("Expected SSE")
            for _, data in iter_sse(response):
                if data == "[DONE]":
                    if finish_reason != "stop" or not has_text:
                        raise ServiceError("GENERATION_INCOMPLETE", "回复未完整生成，请重试。")
                    return
                chunk = json.loads(data)
                if not isinstance(chunk, dict) or "error" in chunk:
                    raise ValueError("Invalid chunk")
                choices = chunk.get("choices")
                if not isinstance(choices, list):
                    raise ValueError("Missing choices")
                if not choices:  # Usage-only chunk.
                    continue
                choice = choices[0]
                reason = choice.get("finish_reason")
                if reason is not None:
                    if reason != "stop":
                        raise ServiceError("GENERATION_INCOMPLETE", "回复被截断或未正常结束，请重试。")
                    finish_reason = reason
                delta = choice.get("delta", {})
                if delta.get("tool_calls"):
                    raise ServiceError("GENERATION_INCOMPLETE", "模型返回了不支持的工具调用，请重试。")
                text = delta.get("content")
                if text is not None and not isinstance(text, str):
                    raise ValueError("Invalid content")
                if text:
                    has_text = has_text or bool(text.strip())
                    yield text
            raise ServiceError("GENERATION_INTERRUPTED", "回复连接中断，当前内容未完成，请重试。")
    except (HTTPError, URLError, OSError, HTTPException) as exc:
        raise transport_error(exc, "GENERATION") from None
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
        raise ServiceError("GENERATION_FORMAT", "回复数据异常，当前内容未完成，请重试。") from None
