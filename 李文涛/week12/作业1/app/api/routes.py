"""HTTP endpoints for health checks and image analysis."""

import logging

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.config import settings
from app.schemas import RiskAssessment
from app.workflows.analyze_image import analyze_uploaded_image

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "corridor-safety"}


@router.post("/analyze", response_model=RiskAssessment)
async def analyze(image: UploadFile = File(...)) -> RiskAssessment:
    if image.content_type and not image.content_type.startswith("image/"):
        await image.close()
        raise HTTPException(status_code=415, detail={"code": "UNSUPPORTED_MEDIA", "message": "请上传图片文件"})
    try:
        return await analyze_uploaded_image(image)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_IMAGE", "message": str(exc)}) from exc
    except RuntimeError as exc:
        message = str(exc)
        logger.warning("Image analysis failed: %s", message)
        status_code = 503 if "尚未配置" in message or "无法连接" in message else 502
        raise HTTPException(status_code=status_code, detail={"code": "MODEL_ERROR", "message": message}) from exc
    except Exception as exc:
        # Do not return exception details that could expose credentials or internals.
        logger.exception("Unexpected error while processing image analysis request")
        raise HTTPException(status_code=502, detail={"code": "MODEL_ERROR", "message": "识别服务暂时不可用，请稍后重试"}) from exc
