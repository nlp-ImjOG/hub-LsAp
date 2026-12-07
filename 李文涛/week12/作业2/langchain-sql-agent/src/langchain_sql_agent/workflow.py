"""显式编排 LangChain 节点：选择 → 生成 → 校验/执行 → 修复 → 汇总。"""

from __future__ import annotations

import asyncio
import logging

from .agents import generate_sql, rewrite_sql, select_tables, summarize_result
from .config import settings
from .db.catalog import SchemaCatalog, get_catalog
from .db.executor import SQLExecutionError, SQLExecutor
from .db.validator import SQLValidator
from .models import (
    ErrorCode, FinalAnswer, QueryState, SQLAttempt, ValidationResult, WorkflowOutput,
)

logger = logging.getLogger(__name__)


class SQLAgentWorkflow:
    """工作流状态和重试由 Python 控制，LLM 只做语义决策。"""

    def __init__(self, catalog: SchemaCatalog | None = None,
                 validator: SQLValidator | None = None,
                 executor: SQLExecutor | None = None,
                 max_repair_attempts: int | None = None) -> None:
        self.catalog = catalog or get_catalog()
        self.validator = validator or SQLValidator(self.catalog.db_path)
        self.executor = executor or SQLExecutor(self.catalog.db_path)
        self.max_repair_attempts = (settings.max_repair_attempts if max_repair_attempts is None
                                    else max_repair_attempts)

    async def run(self, question: str) -> WorkflowOutput:
        question = question.strip()
        if not question:
            return WorkflowOutput(question="", answer="请输入要查询的问题。")
        try:
            return await asyncio.to_thread(self._run, question)
        except Exception as exc:  # noqa: BLE001
            logger.exception("SQL Agent workflow failed")
            return WorkflowOutput(question=question, answer=f"处理失败：{exc}", error=str(exc))

    def _run(self, question: str) -> WorkflowOutput:
        state = QueryState(question=question)
        selection = select_tables(question, self.catalog.render_catalog())
        state.selection = selection
        if selection.needs_clarification or not selection.tables:
            return WorkflowOutput(question=question,
                answer=selection.clarification_question or "无法确定回答该问题所需的数据表。",
                tables=selection.tables)
        problems = self._selection_problems(selection.tables)
        if problems:
            return WorkflowOutput(question=question, answer="；".join(problems), error="无效的表选择")

        state.schema_context = self.catalog.render_schema(selection.tables)
        draft = generate_sql(question, state.schema_context)
        sql = draft.sql
        state.attempts.append(SQLAttempt(sql=sql, source="generator"))
        execution = None

        for repair_index in range(self.max_repair_attempts + 1):
            validation = self.validator.validate(sql)
            if validation.ok:
                try:
                    execution = self.executor.execute(validation.normalized_sql)
                    sql = validation.normalized_sql
                    break
                except SQLExecutionError as exc:
                    validation = ValidationResult(ok=False, code=exc.code,
                                                  message=str(exc), normalized_sql=sql)
            state.attempts[-1].code = validation.code
            state.attempts[-1].error = validation.message
            if repair_index >= self.max_repair_attempts:
                return WorkflowOutput(question=question,
                    answer="无法生成可执行的 SQL，已达到最大修复次数。", sql=sql,
                    tables=selection.tables, repair_attempts=state.repair_attempts,
                    error=validation.message)
            draft = rewrite_sql(question, state.schema_context, sql, validation,
                                state.attempts, repair_index + 1, self.max_repair_attempts)
            if draft.cannot_fix:
                return WorkflowOutput(question=question,
                    answer=f"当前数据库无法回答该问题：{draft.explanation}", sql=sql,
                    tables=selection.tables, repair_attempts=state.repair_attempts,
                    error=validation.message)
            state.repair_attempts += 1
            sql = draft.sql
            state.attempts.append(SQLAttempt(sql=sql, source="rewriter"))

        if execution is None:
            return WorkflowOutput(question=question, answer="SQL 执行失败。", sql=sql,
                                  tables=selection.tables, error="未知执行错误")
        answer = (FinalAnswer(answer="未查询到符合条件的数据。", caveats=["查询结果为空。"])
                  if execution.row_count == 0 else summarize_result(question, sql, execution))
        return WorkflowOutput(question=question, answer=answer.answer, sql=sql,
            tables=selection.tables, row_count=execution.row_count,
            truncated=execution.truncated, repair_attempts=state.repair_attempts,
            evidence=answer.evidence, caveats=answer.caveats)

    def _selection_problems(self, tables: list[str]) -> list[str]:
        unknown = sorted(set(tables) - set(self.catalog.table_names))
        if unknown:
            return [f"不存在的表：{', '.join(unknown)}"]
        if not self.catalog.is_connected(tables):
            return ["所选表之间没有外键连接"]
        return []
