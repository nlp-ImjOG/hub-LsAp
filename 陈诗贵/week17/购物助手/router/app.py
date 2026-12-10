"""FastAPI 应用：对话、历史查询与静态页面。"""
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from agent.base import JEVError, LLMError
from config import settings
from models import ChatRequest, ChatResponse, HistoryDetail, HistoryList
from service.chat import build_default_service
from storage.archive import SessionArchive, archive_root, list_sessions

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def create_app(service=None, static_dir: str | Path | None = None) -> FastAPI:
    """组装应用；service 可注入，便于测试。"""
    app = FastAPI(title="Shopping Assistant", docs_url=None, redoc_url=None, openapi_url=None)
    chat_service = service or build_default_service()
    root = archive_root(settings.data_dir)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        message = "; ".join(str(item.get("msg", "参数无效")) for item in exc.errors())
        return JSONResponse(status_code=400, content={"ok": False, "error": message or "参数无效"})

    @app.exception_handler(ValueError)
    async def value_error(_request: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc) or "参数无效"})

    @app.exception_handler(JEVError)
    async def jev_error(_request: Request, exc: JEVError):
        return JSONResponse(status_code=503, content={"ok": False, "error": f"分类服务暂不可用：{exc}"})

    @app.exception_handler(LLMError)
    async def llm_error(_request: Request, exc: LLMError):
        return JSONResponse(status_code=502, content={"ok": False, "error": f"回复服务暂不可用：{exc}"})

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(payload: ChatRequest):
        return chat_service.handle(payload.message, payload.session_id)

    @app.get("/api/history", response_model=HistoryList)
    def history():
        return HistoryList(items=list_sessions(root))

    @app.get("/api/history/{session_id}", response_model=HistoryDetail)
    def history_detail(session_id: str):
        try:
            archive = SessionArchive(root, session_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="会话 ID 非法") from exc
        if not archive.exists():
            raise HTTPException(status_code=404, detail="会话不存在")
        return HistoryDetail(session_id=session_id, messages=archive.messages())

    static_root = Path(static_dir or PROJECT_ROOT / "static").resolve()
    app.mount("/", StaticFiles(directory=str(static_root), html=True), name="static")
    return app


app = create_app()
