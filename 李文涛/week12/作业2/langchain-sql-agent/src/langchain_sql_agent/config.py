"""运行配置。API Key 只从环境变量读取。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = PROJECT_ROOT.parent / "ref" / "00-sql-agent" / "ref" / "chinook.db"


@dataclass(frozen=True)
class Settings:
    db_path: Path = DEFAULT_DB
    primary_model: str = "deepseek-chat"
    summary_model: str = "deepseek-chat"
    base_url: str = "https://api.deepseek.com"
    max_repair_attempts: int = 3
    max_result_rows: int = 200
    max_summary_rows: int = 50
    max_cell_chars: int = 2000
    query_timeout_seconds: float = 5.0

    @classmethod
    def from_env(cls) -> "Settings":
        db = Path(os.getenv("SQL_AGENT_DB", str(cls.db_path)))
        if not db.is_absolute():
            db = PROJECT_ROOT / db
        return cls(
            db_path=db,
            primary_model=os.getenv("SQL_AGENT_MODEL", cls.primary_model),
            summary_model=os.getenv("SQL_AGENT_SUMMARY_MODEL", cls.summary_model),
            base_url=os.getenv("OPENAI_BASE_URL", cls.base_url),
            max_repair_attempts=int(os.getenv("SQL_AGENT_MAX_REPAIR_ATTEMPTS", "3")),
            max_result_rows=int(os.getenv("SQL_AGENT_MAX_ROWS", "200")),
            max_summary_rows=int(os.getenv("SQL_AGENT_MAX_SUMMARY_ROWS", "50")),
            max_cell_chars=int(os.getenv("SQL_AGENT_MAX_CELL_CHARS", "2000")),
            query_timeout_seconds=float(os.getenv("SQL_AGENT_QUERY_TIMEOUT", "5")),
        )


settings = Settings.from_env()
