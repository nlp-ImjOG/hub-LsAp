"""SQL 错误修复节点。"""

from .common import structured_call
from ..models import SQLAttempt, SQLDraft, ValidationResult

SYSTEM = """你是 SQLite SQL 修复专家。根据校验或执行错误最小化修复，保持问题意图，只用给定 schema。
不得重复失败 SQL；无法修复时设置 cannot_fix=true 并解释原因。"""


def rewrite_sql(question: str, schema: str, sql: str, error: ValidationResult,
                history: list[SQLAttempt], attempt: int, max_attempts: int) -> SQLDraft:
    tried = "\n".join(f"- {item.sql} | {item.code}: {item.error}" for item in history)
    prompt = (f"问题：{question}\nSchema：\n{schema}\n当前失败 SQL：\n{sql}\n"
              f"错误码：{error.code}\n错误信息：{error.message}\n修复轮次：{attempt}/{max_attempts}\n"
              f"已尝试 SQL：\n{tried}")
    return structured_call(SQLDraft, SYSTEM, prompt)
