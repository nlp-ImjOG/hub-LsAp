"""FastAPI 接口层：给 Vue 前端提供 /api/chat 与 /api/health。"""

import os
import uuid
from threading import Lock

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import config
from chatbot import ShoppingChatbot


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    session_id: str | None = Field(default=None, max_length=64)


app = FastAPI(title="客服机器人 API", version="1.0.0")

# 前端开发服务器直连时也放行（正常走 vite proxy，不触发跨域）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 会话表：session_id -> ShoppingChatbot（内含该会话的 history）
_sessions: dict[str, ShoppingChatbot] = {}
_lock = Lock()


def _has_api_key():
    return bool(config.API_KEY or os.environ.get(config.API_KEY_ENV))


def _get_bot(session_id):
    with _lock:
        bot = _sessions.get(session_id)
        if bot is None:
            bot = ShoppingChatbot()
            _sessions[session_id] = bot
        return bot


@app.get("/api/health")
def health():
    return {"ok": True, "key_set": _has_api_key(), "sessions": len(_sessions)}


@app.post("/api/chat")
def chat(request: ChatRequest):
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="消息不能为空")
    if not _has_api_key():
        raise HTTPException(status_code=503, detail="后端未配置 DASHSCOPE_API_KEY")

    session_id = request.session_id or uuid.uuid4().hex
    bot = _get_bot(session_id)
    reply = bot.chat(message)
    return {
        "session_id": session_id,
        "reply": reply,
        "category": bot.last_category,
        "status": bot.last_status,
    }
