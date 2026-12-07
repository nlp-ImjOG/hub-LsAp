"""Image analysis workflow: validate, normalize, invoke agent, return result."""

from io import BytesIO

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.agents.corridor_safety_agent import build_agent
from app.config import settings
from app.schemas import RiskAssessment


ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


async def analyze_uploaded_image(upload: UploadFile) -> RiskAssessment:
    raw = await upload.read(settings.max_upload_bytes + 1)
    if not raw:
        raise ValueError("请选择一张图片后再识别")
    if len(raw) > settings.max_upload_bytes:
        max_mb = settings.max_upload_bytes // (1024 * 1024)
        raise ValueError(f"图片超过 {max_mb} MB，请压缩后重试")

    try:
        with Image.open(BytesIO(raw)) as source:
            image_format = (source.format or "").upper()
            if image_format not in ALLOWED_FORMATS:
                raise ValueError("仅支持 JPEG、PNG、WebP 格式图片")
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("图片无法读取，请选择有效的 JPEG、PNG 或 WebP 图片") from exc
    finally:
        await upload.close()

    image.thumbnail((settings.image_max_side, settings.image_max_side), Image.Resampling.LANCZOS)
    agent = build_agent()
    return agent.analyze(image)
