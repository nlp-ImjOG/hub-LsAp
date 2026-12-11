import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import iterate_in_threadpool

from backend.api.schemas import ChatRequest
from backend.integrations.aliyun_client import ServiceError
from backend.services import chat_service

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)


@router.get("/health")
def health():
    return {"status": "ok"}


@router.post("/chat", response_class=StreamingResponse,
             responses={200: {"content": {"text/event-stream": {}}}})
def chat(payload: ChatRequest, request: Request):
    try:
        plan = chat_service.prepare(payload)
    except ServiceError as exc:
        return JSONResponse(exc.payload(payload.turn_id), status_code=exc.http_status)
    except Exception:
        logger.error("Unexpected preparation failure for turn %s", payload.turn_id)
        error = ServiceError("INTERNAL_ERROR", "服务暂不可用，请重试。", 500)
        return JSONResponse(error.payload(payload.turn_id), status_code=500)
    source = chat_service.events(plan)

    async def body():
        try:
            async for event, data in iterate_in_threadpool(source):
                if await request.is_disconnected():
                    break
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
        finally:
            source.close()

    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
