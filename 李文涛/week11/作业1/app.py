from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from openai import OpenAI


ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT.parent.parent.parent.parent / "第11周-ChatBI数据智能问答" / "Week11" / "04_SQL-Code-Agent-Demo" / "chinook.db"
MAX_ROWS = 500
MAX_REWRITES = 2


def load_settings() -> None:
    """Load user-editable local credentials; process environment takes precedence."""
    load_dotenv(ROOT / ".env", override=False)


def open_database(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def inspect_database(path: str) -> dict[str, Any]:
    with open_database(path) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        tables: dict[str, Any] = {}
        relationships = []
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            cols = [dict(row) for row in conn.execute(f"PRAGMA table_info({quoted})")]
            for col in cols:
                qcol = '"' + col["name"].replace('"', '""') + '"'
                col["distinct_count"] = conn.execute(f"SELECT COUNT(DISTINCT {qcol}) FROM {quoted}").fetchone()[0]
                col["null_count"] = conn.execute(f"SELECT COUNT(*) FROM {quoted} WHERE {qcol} IS NULL").fetchone()[0]
                col["min_value"] = conn.execute(f"SELECT MIN({qcol}) FROM {quoted}").fetchone()[0]
                col["max_value"] = conn.execute(f"SELECT MAX({qcol}) FROM {quoted}").fetchone()[0]
            fks = [dict(row) for row in conn.execute(f"PRAGMA foreign_key_list({quoted})")]
            relationships.extend({"table": name, **fk} for fk in fks)
            count = conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
            sample = [dict(r) for r in conn.execute(f"SELECT * FROM {quoted} LIMIT 3")]
            tables[name] = {"columns": cols, "foreign_keys": fks, "row_count": count, "sample": sample}
        return {"tables": tables, "relationships": relationships}


def call_model(messages: list[dict[str, str]], *, json_mode: bool = False) -> str:
    load_settings()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("请先在项目根目录 .env 文件中填写 OPENAI_API_KEY。")
    kwargs: dict[str, Any] = {"api_key": api_key}
    base_url = os.getenv("OPENAI_BASE_URL", "").strip()
    if base_url:
        kwargs["base_url"] = base_url
    client = OpenAI(**kwargs)
    model = os.getenv("OPENAI_MODEL", "deepseek-v4-flash").strip()
    params: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0.1}
    if json_mode:
        params["response_format"] = {"type": "json_object"}
    response = client.chat.completions.create(**params)
    return response.choices[0].message.content or ""


def schema_context(schema: dict[str, Any], selected: list[str] | None = None) -> str:
    tables = schema["tables"]
    if selected:
        tables = {name: value for name, value in tables.items() if name in selected}
    return json.dumps({"tables": tables, "relationships": schema["relationships"]}, ensure_ascii=False, default=str)


def choose_tables(question: str, schema: dict[str, Any]) -> tuple[list[str], str]:
    catalog = {name: {"columns": [{"name": c["name"], "type": c["type"]} for c in info["columns"]], "description": ""} for name, info in schema["tables"].items()}
    raw = call_model([
        {"role": "system", "content": "你是数据库分析师。依据用户问题选择回答所需的最少表，并说明关联路径。只能选择给定表。返回JSON：tables为表名数组，reason为简短中文说明。"},
        {"role": "user", "content": f"数据库表与字段：{json.dumps(catalog, ensure_ascii=False)}\n外键：{json.dumps(schema['relationships'], ensure_ascii=False)}\n问题：{question}"},
    ], json_mode=True)
    data = json.loads(raw)
    valid = set(schema["tables"])
    tables = [x for x in data.get("tables", []) if x in valid]
    if not tables:
        raise ValueError("模型未选出有效数据表，请调整问题后重试。")
    return tables, str(data.get("reason", ""))


def generate_sql(question: str, context: str) -> str:
    raw = call_model([
        {"role": "system", "content": "你是 SQLite 专家。只生成一条只读 SELECT 或 WITH...SELECT 查询，不要 Markdown 或解释。只使用提供的表与字段；需要时用明确 JOIN；避免 SELECT *。"},
        {"role": "user", "content": f"数据库结构与样例：\n{context}\n\n用户问题：{question}"},
    ])
    return clean_sql(raw)


def clean_sql(text: str) -> str:
    text = re.sub(r"^\s*```(?:sql)?\s*|\s*```\s*$", "", text.strip(), flags=re.I)
    return text.strip().rstrip(";").strip() + ";"


def validate_sql(sql: str) -> None:
    normalized = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip()
    if not re.match(r"^(SELECT|WITH)\b", normalized, re.I):
        raise ValueError("仅允许 SELECT 或 WITH 查询。")
    if ";" in normalized.rstrip(";"):
        raise ValueError("只允许执行一条 SQL 语句。")
    forbidden = re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b", normalized, re.I)
    if forbidden:
        raise ValueError(f"检测到不允许的 SQL 操作：{forbidden.group(1)}")


def check_sql(path: str, sql: str) -> None:
    validate_sql(sql)
    with open_database(path) as conn:
        conn.execute("EXPLAIN QUERY PLAN " + sql)


def execute_sql(path: str, sql: str) -> tuple[list[str], list[tuple[Any, ...]], bool]:
    validate_sql(sql)
    with open_database(path) as conn:
        cur = conn.execute(sql)
        columns = [c[0] for c in cur.description or []]
        rows = cur.fetchmany(MAX_ROWS + 1)
        truncated = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        return columns, [tuple(row) for row in rows], truncated


def rewrite_sql(question: str, sql: str, error: str, context: str) -> str:
    raw = call_model([
        {"role": "system", "content": "你是 SQLite SQL 修复专家。根据错误修复 SQL，只输出一条只读 SELECT 或 WITH 查询，不要 Markdown 或解释。"},
        {"role": "user", "content": f"用户问题：{question}\n可用数据库结构：{context}\n出错SQL：{sql}\n校验/执行错误：{error}"},
    ])
    return clean_sql(raw)


def summarize(question: str, sql: str, columns: list[str], rows: list[tuple[Any, ...]], truncated: bool) -> str:
    payload = {"columns": columns, "rows": rows[:100], "truncated": truncated}
    return call_model([
        {"role": "system", "content": "你是数据分析助手。依据给定查询结果，用中文直接回答用户问题，说明关键数值与单位；如果结果为空要如实说明，不能推断结果中没有的数据。"},
        {"role": "user", "content": f"问题：{question}\nSQL：{sql}\n查询结果（最多100行）：{json.dumps(payload, ensure_ascii=False, default=str)}"},
    ])


def run_workflow(question: str, path: str) -> dict[str, Any]:
    schema = inspect_database(path)
    tables, reason = choose_tables(question, schema)
    context = schema_context(schema, tables)
    sql = generate_sql(question, context)
    attempts = []
    query_result = None
    for attempt in range(MAX_REWRITES + 1):
        try:
            check_sql(path, sql)
            columns, rows, truncated = execute_sql(path, sql)
            attempts.append({"attempt": attempt + 1, "sql": sql, "status": "成功"})
            query_result = (columns, rows, truncated)
            break
        except Exception as exc:
            attempts.append({"attempt": attempt + 1, "sql": sql, "status": "需要改写", "error": str(exc)})
            if attempt >= MAX_REWRITES:
                raise RuntimeError(f"SQL 在 {MAX_REWRITES} 次改写后仍无法执行。\n" + "\n".join(a.get("error", "") for a in attempts)) from exc
            sql = rewrite_sql(question, sql, str(exc), context)
    if query_result is None:
        raise RuntimeError("SQL Agent 流程未能完成。")
    columns, rows, truncated = query_result
    answer = summarize(question, sql, columns, rows, truncated)
    return {"schema": schema, "tables": tables, "reason": reason, "sql": sql, "columns": columns, "rows": rows, "truncated": truncated, "answer": answer, "attempts": attempts}


st.set_page_config(page_title="Chinook SQL Agent", page_icon="🎵", layout="wide")
st.title("🎵 Chinook SQL Agent")
st.caption("自然语言查询 → 数据库解析 → 表选择 → SQL 生成 → 安全校验与改写 → 执行 → 结果总结")
load_settings()

with st.sidebar:
    st.header("数据源与模型")
    db_path = st.text_input("SQLite 数据库路径", value=str(DEFAULT_DB))
    st.caption(f"模型：{os.getenv('OPENAI_MODEL', 'gpt-4o-mini')} · 配置文件：项目根目录 .env")
    if st.button("解析数据库"):
        try:
            st.session_state["schema"] = inspect_database(db_path)
        except Exception as exc:
            st.error(f"数据库解析失败：{exc}")

if Path(db_path).is_file() and "schema" not in st.session_state:
    try:
        st.session_state["schema"] = inspect_database(db_path)
    except Exception as exc:
        st.error(f"数据库解析失败：{exc}")

schema = st.session_state.get("schema")
if schema:
    st.subheader("数据库解析")
    c1, c2 = st.columns(2)
    c1.metric("数据表", len(schema["tables"]))
    c2.metric("外键关系", len(schema["relationships"]))
    with st.expander("查看表结构、字段统计与样例", expanded=False):
        for name, info in schema["tables"].items():
            st.markdown(f"**{name}** · {info['row_count']:,} 行")
            st.dataframe(pd.DataFrame(info["columns"]), use_container_width=True, hide_index=True)
            if info["sample"]:
                st.dataframe(pd.DataFrame(info["sample"]), use_container_width=True, hide_index=True)
        if schema["relationships"]:
            st.markdown("**外键关系**")
            st.dataframe(pd.DataFrame(schema["relationships"]), use_container_width=True, hide_index=True)

st.subheader("提出问题")
question = st.text_area("用自然语言描述你想查询的内容", placeholder="例如：每位客户消费总额最高的是谁？", height=95)
if st.button("生成答案", type="primary", disabled=not (schema and question.strip())):
    try:
        with st.spinner("Agent 正在解析、选择数据表、生成并校验 SQL…"):
            result = run_workflow(question.strip(), db_path)
        st.session_state["result"] = result
    except Exception as exc:
        st.error(str(exc))

result = st.session_state.get("result")
if result:
    st.subheader("结果汇总")
    st.write(result["answer"])
    st.markdown("**选择的数据表：** " + ", ".join(f"`{t}`" for t in result["tables"]))
    if result["reason"]:
        st.caption(result["reason"])
    st.subheader("SQL 与执行结果")
    st.code(result["sql"], language="sql")
    frame = pd.DataFrame(result["rows"], columns=result["columns"])
    st.dataframe(frame, use_container_width=True, hide_index=True)
    if result["truncated"]:
        st.info(f"结果最多展示 {MAX_ROWS} 行；摘要基于前 100 行数据。")
    st.download_button("下载 CSV", frame.to_csv(index=False).encode("utf-8-sig"), "query_result.csv", "text/csv")
    with st.expander("SQL 校验与改写记录"):
        for entry in result["attempts"]:
            st.markdown(f"第 {entry['attempt']} 次：{entry['status']}")
            if entry.get("error"):
                st.code(entry["error"])
