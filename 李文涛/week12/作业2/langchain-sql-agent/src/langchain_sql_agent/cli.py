"""命令行入口。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from .config import settings
from .logging_config import configure_logging
from .workflow import SQLAgentWorkflow


def main() -> None:
    parser = argparse.ArgumentParser(description="LangChain Chinook SQL Agent")
    parser.add_argument("text", nargs="*", help="自然语言查询问题")
    parser.add_argument("--log-level", default=os.getenv("SQL_AGENT_LOG_LEVEL", "INFO"),
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = parser.parse_args()
    configure_logging(args.log_level)
    if not os.getenv("OPENAI_API_KEY"):
        parser.error("缺少 OPENAI_API_KEY 环境变量")
    question = " ".join(args.text) if args.text else sys.stdin.read().strip()
    result = asyncio.run(SQLAgentWorkflow().run(question))
    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))
    if result.error:
        raise SystemExit(1)
