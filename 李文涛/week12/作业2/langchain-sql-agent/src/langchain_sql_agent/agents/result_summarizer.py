"""查询结果汇总节点。"""

import json

from .common import structured_call
from ..config import settings
from ..models import ExecutionResult, FinalAnswer

SYSTEM = """你是数据分析助手。只依据 SQL 查询结果回答，不编造或外推。用中文简洁回答，列出证据；
若结果截断，说明只展示部分数据。"""


def summarize_result(question: str, sql: str, result: ExecutionResult) -> FinalAnswer:
    prompt = (f"问题：{question}\nSQL：{sql}\n列：{json.dumps(result.columns, ensure_ascii=False)}\n"
              f"行数：{result.row_count}\n截断：{result.truncated}\n"
              f"结果：{json.dumps(result.rows[:settings.max_summary_rows], ensure_ascii=False)}")
    return structured_call(FinalAnswer, SYSTEM, prompt, summary=True)
