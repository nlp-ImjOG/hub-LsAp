"""配置加载与校验。

所有密钥、模型名、端点、阈值集中于 .env（参照 .env.example），代码零硬编码密钥。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

# ---- 百炼决策模型（Jev / System One）----
# 作业约定变量名 LLM_API_KEY；兼容课程使用的 DASHSCOPE_API_KEY。
DASHSCOPE_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
DECISION_MODEL = os.getenv("DECISION_MODEL", "decision-model")
DECISION_ENDPOINT = os.getenv(
    "DECISION_ENDPOINT",
    "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone",
)
DECISION_TIMEOUT = float(os.getenv("DECISION_TIMEOUT", "30"))

# ---- 路由阈值 ----
SHOPPING_THRESHOLD = float(os.getenv("SHOPPING_THRESHOLD", "0.5"))
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))

# ---- 回复生成模型（OPENAI 兼容接口）----
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY") or DASHSCOPE_API_KEY
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL") or None
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "qwen-plus")

# ---- 运行开关 ----
DEBUG = os.getenv("DEBUG", "1") == "1"
NO_REVIEWER = os.getenv("NO_REVIEWER", "0") == "1"


def validate() -> None:
    """启动即校验关键配置，缺失时 fail-fast，避免跑到一半才发现没配 Key。"""
    if not DASHSCOPE_API_KEY:
        raise SystemExit(
            "缺少配置 LLM_API_KEY（或 DASHSCOPE_API_KEY），"
            "请参照 .env.example 填写 .env 后重试。"
        )
    if not OPENAI_API_KEY:
        raise SystemExit(
            "缺少配置 OPENAI_API_KEY，请参照 .env.example 填写 .env 后重试。"
        )
