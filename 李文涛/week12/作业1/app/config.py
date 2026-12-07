"""Application configuration loaded from environment variables."""

import os
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


class Settings:
    app_name = "楼道消防安全识别"
    deepseek_api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    deepseek_base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
    deepseek_model = os.getenv("DEEPSEEK_MODEL", "deepseek-flash").strip()
    max_upload_bytes = _positive_int("MAX_UPLOAD_MB", 10) * 1024 * 1024
    image_max_side = _positive_int("IMAGE_MAX_SIDE", 1800)
    model_timeout_seconds = _positive_int("MODEL_TIMEOUT_SECONDS", 60)


settings = Settings()
