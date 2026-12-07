# Chinook SQL Agent

基于 Streamlit、SQLite 和兼容 OpenAI Chat Completions API 的自然语言数据查询演示。默认读取课程提供的 `chinook.db`，也可以在侧栏切换数据库文件。

## 功能流程

1. **数据库解析**：读取表、字段、字段类型、主键、外键、行数、字段 distinct/null/min/max 统计和最多 3 行样例。
2. **Table 选择**：模型根据用户问题、表字段及外键关系选择必要的数据表。
3. **SQL 生成**：根据选中表的结构与样例生成 SQLite 查询。
4. **SQL 校验**：只允许单条 `SELECT` 或 `WITH` 查询；在只读连接中用 `EXPLAIN QUERY PLAN` 预检。
5. **SQL 改写**：预检或执行失败时，将错误反馈给模型并尝试最多两次修复。
6. **SQL 执行**：只读连接执行查询，结果最多返回 500 行。
7. **结果汇总**：模型结合 SQL 与结果生成中文回答；界面同时展示 SQL、结果表和 CSV 下载。

## 安装与运行

需要 Python 3.10 或更新版本。

```powershell
cd "D:\Study\26\hub-LsAp\李文涛\week11\作业1"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

项目根目录已提供 `.env` 配置文件，也可从 `.env.example` 复制模板。使用文本编辑器打开 `.env`，填写你自己的 API key、服务地址和模型名：

```dotenv
OPENAI_API_KEY=你的真实密钥
OPENAI_BASE_URL=https://你的兼容服务地址/v1
OPENAI_MODEL=你的模型名
```

若使用 OpenAI 官方 API，可将 `OPENAI_BASE_URL` 留空。然后启动：

```powershell
streamlit run app.py
```

`.env` 已加入 `.gitignore`，可存放本机密钥。不要把真实密钥写入代码或提交到版本库。项目不会复用参考 notebook 中的密钥。

## 数据库路径

默认路径指向 `D:\Study\26\第11周-ChatBI数据智能问答\Week11\04_SQL-Code-Agent-Demo\chinook.db`。如果数据库放在其他位置，可在侧栏的路径框中修改。

## 文件

- `app.py`：Streamlit 界面、数据库解析及 Agent 完整流程。
- `.env.example`：API 配置模板。
- `requirements.txt`：运行依赖。
