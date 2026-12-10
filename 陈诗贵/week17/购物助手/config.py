"""集中读取运行配置：复用工作区 .env，供 DeepSeek 与千问 JEV 使用。"""
import os

from dotenv import find_dotenv, load_dotenv

# 自动向上查找 .env（先项目目录，再逐级到工作区根目录），进程环境变量优先。
_DOTENV_PATH = find_dotenv(usecwd=False)
if _DOTENV_PATH:
    load_dotenv(_DOTENV_PATH, override=False)


def _setting(name, default=""):
    return os.getenv(name) or default


class Settings:
    """购物助手全部可配置项，构造时从环境变量解析一次。"""

    def __init__(self):
        # 回复生成：DeepSeek（兼容任何 OpenAI 协议端点）。
        self.llm_api_key = _setting("DS_API_KEY") or _setting("OPENAI_API_KEY")
        self.llm_base_url = (
            _setting("LLM_BASE_URL")
            or _setting("OPENAI_BASE_URL")
            or "https://api.deepseek.com/v1"
        )
        self.llm_model = _setting("LLM_MODEL") or _setting("OPENAI_MODEL") or "deepseek-chat"
        # 分类判断：千问 JEV decision-model。
        self.jev_api_key = _setting("DASHSCOPE_API_KEY")
        self.jev_url = (
            _setting("JEV_URL")
            or "https://maas.qianwenaiapi.com/compatible-mode/v1/systemone"
        )
        self.jev_model = _setting("JEV_MODEL") or "decision-model"
        # 购物助手独立的数据目录，避免与面试项目共用 ./data。
        self.data_dir = _setting("SHOP_DATA_DIR") or "./data"
        self.max_message_len = int(_setting("MAX_MESSAGE_LEN", "2000"))
        self.history_limit = int(_setting("HISTORY_LIMIT", "10"))


settings = Settings()
