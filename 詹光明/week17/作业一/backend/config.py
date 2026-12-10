"""后端统一配置。

所有配置从环境变量（或项目根目录的 ``.env``）读取；
API Key 只放 ``.env``，不写进代码，也不提交到仓库。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"


def _load_dotenv() -> None:
    """可选加载项目根目录 .env；没装 python-dotenv 时静默跳过。"""

    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - .env 只是可选便利功能
        return
    load_dotenv(PROJECT_ROOT / ".env", override=False)


_load_dotenv()


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    """运行配置。默认值对应千问AI平台的 OpenAI 兼容接口。"""

    api_key: str = ""

    # Jev 决策模型
    jev_base_url: str = DEFAULT_BASE_URL
    jev_model: str = "decision-model"
    jev_shopping_threshold: float = 0.5
    jev_timeout_seconds: float = 20.0
    jev_max_retries: int = 2

    # Qwen 聊天模型
    qwen_base_url: str = DEFAULT_BASE_URL
    qwen_model: str = "qwen-plus"
    qwen_timeout_seconds: float = 60.0
    qwen_max_retries: int = 1
    qwen_temperature: float = 0.7

    # 会话
    max_history_messages: int = 12

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        api_key=_env_str("DASHSCOPE_API_KEY", ""),
        jev_base_url=_env_str("JEV_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
        jev_model=_env_str("JEV_MODEL", "decision-model"),
        jev_shopping_threshold=_env_float("JEV_SHOPPING_THRESHOLD", 0.5),
        jev_timeout_seconds=_env_float("JEV_TIMEOUT_SECONDS", 20.0),
        jev_max_retries=_env_int("JEV_MAX_RETRIES", 2),
        qwen_base_url=_env_str("QWEN_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
        qwen_model=_env_str("QWEN_MODEL", "qwen-plus"),
        qwen_timeout_seconds=_env_float("QWEN_TIMEOUT_SECONDS", 60.0),
        qwen_max_retries=_env_int("QWEN_MAX_RETRIES", 1),
        qwen_temperature=_env_float("QWEN_TEMPERATURE", 0.7),
        max_history_messages=_env_int("MAX_HISTORY_MESSAGES", 12),
    )
