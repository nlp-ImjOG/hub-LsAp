# Week 12 作业 2：SQL Agent 双框架实现

本作业包含两份按标准 Python 项目组织的实现：

- `ref/00-sql-agent`：参考项目，使用 OpenAI Agents SDK。
- `langchain-sql-agent`：LangChain 复刻项目，使用相同 Chinook 数据库和 SQL Agent 阶段设计。

LangChain 版按 `src` 布局组织代码：`agents/` 封装四个结构化 LLM 节点，`db/` 负责 schema、SQL 校验和只读执行，`workflow.py` 负责编排和有限修复，`cli.py` 提供命令行入口。

## 安装

```powershell
cd D:\Study\26\hub-LsAp\李文涛\week12\作业2\langchain-sql-agent
python -m pip install -e .
```

## 配置与运行

```powershell
$env:OPENAI_API_KEY = "你的 API Key"
$env:OPENAI_BASE_URL = "https://api.deepseek.com"
$env:SQL_AGENT_MODEL = "deepseek-chat"
$env:SQL_AGENT_SUMMARY_MODEL = "deepseek-chat"
sql-agent-langchain "总共有多少张专辑？"
```

也可以在项目目录执行 `python -m langchain_sql_agent "总共有多少张专辑？"`。默认数据库路径指向 `ref/00-sql-agent/ref/chinook.db`；可用 `SQL_AGENT_DB` 指定其他 SQLite 文件。API Key 只从环境变量读取。

## 模块对应

| 模块 | 职责 |
| --- | --- |
| `src/langchain_sql_agent/agents/table_selector.py` | 选择最少必要数据表 |
| `src/langchain_sql_agent/agents/sql_generator.py` | 生成 SQLite 查询 |
| `src/langchain_sql_agent/db/validator.py` | 安全检查和 EXPLAIN 编译校验 |
| `src/langchain_sql_agent/db/executor.py` | 只读执行、超时和行数限制 |
| `src/langchain_sql_agent/agents/sql_rewriter.py` | 根据校验或执行错误修复 SQL |
| `src/langchain_sql_agent/agents/result_summarizer.py` | 根据查询结果生成中文答案 |
| `src/langchain_sql_agent/workflow.py` | 控制阶段顺序、重试和最终输出 |

两个框架版本均由代码控制流程和安全校验，模型不直接访问数据库。数据库连接只读，写操作、非单条语句和非 SELECT 查询会被拒绝。
