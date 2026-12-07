# 语种识别与双向翻译 Agent

使用 OpenAI Agents SDK 实现多 Agent 协作：先由语种与输入检查 Agent 判断语种及内容是否可处理，再按规则分流到中译英或非中文译中文 Agent，最后由结果整合 Agent 输出 JSON。输出字段为 `query`（原文）、`language`（识别语种）、`result`（译文）。

## 安装

```powershell
python -m pip install -r requirements.txt
```

设置 API Key 后运行（PowerShell）。默认配置为 DeepSeek 兼容接口；可用 `OPENAI_BASE_URL`、`OPENAI_MODEL` 覆盖：

```powershell
$env:OPENAI_API_KEY = "你的 API Key"
python .\translator_agent.py "Good morning"
```

也可以直接运行后在提示符输入文本：

```powershell
python .\translator_agent.py
```

脚本通过 Pydantic 模型定义每个 Agent 的 `output_type`：`LanguageCheck`、`TranslationDraft` 和 `TranslationResult`。环境变量默认值为 `https://api.deepseek.com` 和 `deepseek-v4-flash`；API Key 必须在运行环境中设置为 `OPENAI_API_KEY`，不要写入源码。
