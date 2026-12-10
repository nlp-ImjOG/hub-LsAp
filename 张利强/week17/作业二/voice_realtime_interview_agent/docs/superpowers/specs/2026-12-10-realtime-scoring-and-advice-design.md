# 实时打分 + 面试后建议 Agent — 设计

日期：2026-12-10
范围：`voice-realtime-interview-agent`

## 1. 意图与为什么

现状：面试过程中只有对话与转写，评分与复盘全部发生在通话结束后的 JEV 阶段（`/api/extract`）。候选人/面试官在通话中看不到任何进展信号。

本次要解决两件事：

1. **面试期间每分钟给一次分**：让候选人在通话页实时看到 5 个维度的当前分数，形成过程反馈。
2. **面试结束后多一个建议 Agent**：不只给分数，还给出「优势 / 不足 / 可执行建议」，每条尽量引用候选人原话，便于复盘。

用户已确认的取舍：

| 决策点 | 选择 |
|---|---|
| 实时打分模型 | 仅 JEV（不额外调用生成模型） |
| 实时评语 | 模板评语（按最低/最高维度套预设话术，不调 LLM） |
| 打分窗口 | 最近 60 秒（按窗口增量取转写） |
| 实时维度 | 沿用现有 5 维：岗位匹配度 / 专业能力 / 项目事实证据 / 回答结构 / 表达清晰度 |
| 展示与存档 | 通话页分数卡 + `live_scores.jsonl` 存档 + 报告页趋势图 |
| 后端建议 Agent | LLM 生成结构化建议（复用 `OPENAI_*` 配置） |
| 建议展示位置 | 通话结束的评估面板 + 历史记录详情页，两处都显示实时趋势与建议 |
| JEV 不可用时的建议 | 仍按转写生成建议，并在报告中标注「无分数依据」 |
| 旧档案补生成 | 不做；建议只在本场通话结束那次生成，失败即显示不可用，不提供重试/补生成入口 |
| 引用真实性 | 只允许引用候选人（`role == "user"`）原话，程序校验并回填时间点，编造的引用直接剔除 |

## 2. 目标 / 非目标

**目标**

- 通话中每 `REALTIME_SCORE_INTERVAL_SECONDS`（默认 60）产出一次 5 维分 + 模板评语，经 SSE 推到通话页。
- 实时打分不阻塞音频链路，任何失败都不打断面试。
- 实时分数落盘到该场面试的归档目录，报告页可按时间轴画趋势。
- 面试结束（报告生成）后自动产出结构化建议，失败不影响报告本身。
- 建议中的每条引用都能在 `transcript` 中找到原文，时间点由程序回填。

**非目标**

- 实时分数不回流到面试官 prompt，不影响出题/追问/难度。
- 实时卡片不含 LLM 自然语言评语。
- 不改 JEV 的最终评分口径、阈值或报告聚合方式。
- 不改豆包实时语音链路与音频节拍。

## 3. 约束

- 请求流保持 `router → service → agent`；JEV 传输留在 `agent/base/jev_client.py`，评分策略在 `agent/`。
- 面试期间不得阻塞上游接收线程与音频发送；实时打分必须独立线程。
- JEV 单请求最多 16 个问题；5 维恰好 1 次请求。
- JEV 不可用时显式降级（本次跳过 + 前端提示），不得用 LLM 冒充评分。
- 简历/JD 不写浏览器 localStorage；API Key 不落库、不打印。
- 评估只基于岗位相关证据，不推断敏感个人属性；练习分不得表述为录用结论。
- `agent/` 不能改名 `agents/`。
- 沿用现有 Pydantic 模型与归档工具（`storage/archive.py`），不引入新依赖（不加 LLM SDK 之外的包）。

## 4. 方案取舍（已选 + 为什么）

**实时评分来源**

- A. 每分钟 1 次 JEV（5 维）→ 与最终报告同口径，趋势能接到终评。**选它**：用户明确要 5 维一致。
- B. 每分钟 1 次 LLM 出分 → 便宜但两套分数不可比，且和「终评只信 JEV」冲突。
- C. 纯本地规则估分 → 不可信。

**窗口**

- A. 只取上次打点之后新增的转写（等价最近 60 秒）→ 增量、便宜、贴合「一分钟一次」。**选它**。
- B. 全程累计 → 每分钟成本线性上升，且对「最近表现」不敏感。
- C. 全程打分、最近评语 → 需要两套输入，复杂度不划算。

**评语**

- 模板评语的生成规则（程序内确定）：
  - 最低维度 < 70：`本轮「{维度}」偏弱（{分}）：{该维度固定建议句}`
  - 否则最高维度 ≥ 80：`本轮「{维度}」表现较好（{分}），保持这个节奏`
  - 否则：`本轮整体平稳（{综合分}），继续围绕岗位要求展开`
  - 记录 `comment_source="template"`，前端标注「模板」。
- 配置关闭实时评分（interval=0）或 JEV 缺配置时，不产出卡片，SSE 发失败事件一次。

**建议 Agent**

- A. LLM 结构化输出（`OPENAI_*`，复用 `LLMClient.run_structured`）→ 能给出针对性建议。**选它**。
- B. 模板拼装 → 无法针对内容，价值低。

**引用校验**

- A. 程序校验 → 引用必须能在 `transcript` 中按子串匹配，命中后把 `ts` 回填为真实条目时间，未命中的引用丢弃。**选它**。
- B. 信任模型自写引用 → 会编造。

## 5. 设计

### 5.1 配置（`config.py` + `.env.example`）

新增：

- `REALTIME_SCORE_INTERVAL_SECONDS`，默认 `60`；`0` 表示关闭实时评分。
- `REALTIME_SCORE_MIN_ENTRIES`，默认 `2`（窗口内候选人 `role == "user"` 条目少于 2 条不打分，避免用面试官提问凑出一张低分卡）。
- 复用 `jev_api_key()`、`JEV_URL`、`JEV_MODEL`、`openai_env()`。
- `CreateVoiceSessionResponse` 新增 `realtime_scoring: {enabled: bool, interval: int}`：前端在通话开始即知道应显示分数区还是隐藏；JEV 配置缺失时 `enabled=false`，不再等 60 秒才报错。

### 5.2 实时评分（新增 `agent/realtime_scoring.py`）

- `build_realtime_questions()`：用 `post_interview_scoring.DIMENSIONS` 的同一套 criteria 生成 5 个 `JEVQuestionDefinition`（key 与终评一致）。
- `score_realtime(...) -> RealtimeScoreStage`：
  - 输入：`window_entries`、`job_description`、`candidate_resume`、`evaluation_criteria`、`api_key`。
  - `state = JEVInterviewState(...)`，`transcript=window_entries`。
  - 1 次 JEV 请求，归一化 5 维分数；`overall = 可用维度等权平均`（与 `service/report.py` 完全一致）。
  - 返回分数、缺失维度、错误；不做文本生成。
- `template_comment(scores)`：纯函数，按第 4 节规则产出 `comment` + `lowest`/`highest`。
- 不感知会话、不写盘（保持 stateless，便于单测）。

### 5.3 打点循环（改 `agent/realtime_interviewer.py`）

- 构造参数新增可选 `scorer`（默认 `None`），`SessionState.create` 在有 JEV 配置时注入；`interval<=0` 不注入。
- 会话启动后新增 `_score_loop` 守护线程：
  - `while not self.closed.wait(interval)`；
  - 取 `self.transcript_snapshot()[self._scored_index:]`；
  - 窗口内候选人（`role == "user"`）条目不足 `REALTIME_SCORE_MIN_ENTRIES` → 跳过（不推进索引）；
  - 调 `scorer`，成功则推进索引、记录 `self.live_scores`、`archive.append_jsonl("live_scores.jsonl", record)`、`emit("local.realtime_score", record)`；
  - 失败 → `emit("local.realtime_score_failed", {"index": n, "error": ...})`，不推进索引（下个窗口覆盖同一段，避免丢分），最多连续失败 3 次后放弃该窗口。
- JD / 简历 / `evaluation_criteria` 在会话创建时从归档读一次并缓存，避免每分钟读盘。
- 会话结束时线程随 `closed` 退出；`close()` 在置位 `closed` 后 join 打分线程（上限 5 秒），确保 `/api/extract` 读 `live_scores.jsonl` 前在途记录已落盘。最后不足一分钟的尾段不单独打分（由结束后的建议覆盖）。

### 5.4 记录结构

`live_scores.jsonl` 每条：

```json
{"index": 1, "ts": "...", "window_entries": 6, "window_start_ts": "...", "window_end_ts": "...",
 "scores": [{"key": "job_match", "label": "岗位匹配度", "score": 62.5}, ...],
 "overall": 68.3, "comment": "本轮「岗位匹配度」偏弱（62.5）：...", "comment_source": "template"}
```

同时把全部记录挂到内存 `session.live_scores`，供归档与报告复用。

### 5.5 建议 Agent（新增 `agent/post_interview_advisor.py`）

- `PostInterviewAdvisor(llm_client).generate(*, state, questions, report) -> InterviewAdvice`
  - 输入：JD、简历、完整 transcript、题目（focus/expected_points 仅作内部依据）、JEV 分数与逐题状态。
  - 指令要求：只基于证据；不得推断敏感属性；不得把练习分说成录用结论；引用必须是候选人原话。
  - 结构化输出 `InterviewAdvice`（见 5.6）。
- 校验（程序，`validate_citations`）：
  - 只在候选人轮次（`role == "user"`）中匹配；面试官的话不可被引用，匹配范围排除 assistant 条目。
  - 对每条 quote，在候选人文段中按去空白子串匹配；命中条目取其 `ts`，并把 text 截取为命中条目内的原文片段（≤120 字）。
  - 未命中 → 丢弃该条；条目本身保留但 `quotes=[]`。
  - 结果写入 `citations_dropped` 计数，便于观察模型质量。
- JEV 评分不可用时仍按转写生成建议：输入中分数/状态标记为缺失，`InterviewAdvice.evidence_basis="transcript_only"`，报告中明确标注「无分数依据」，不因 JEV 故障跳过建议。
- 失败/无 `OPENAI_API_KEY` → `InterviewAdvice(available=false, error=...)`，不影响报告。

### 5.6 模型（`models/report.py`）

新增：

- `RealtimeScoreDimension{key, label, score}`
- `InterviewRealtimeScore{index, ts, window_entries, window_start_ts, window_end_ts, scores, overall, comment, comment_source}`
- `AdviceQuote{ts, text}`
- `AdviceItem{title, detail, action, quotes}`
- `InterviewAdvice{available, summary, strengths, improvements, next_steps, citations_dropped, evidence_basis, model, error}`（`evidence_basis` 取 `"full"` 或 `"transcript_only"`）

`InterviewEvaluationReport` 增加：

- `advice: Optional[InterviewAdvice] = None`
- `realtime_scores: list[InterviewRealtimeScore] = []`

### 5.7 接线（`service/evaluation.py`）

- 现有流程（JEV → `report.json`）保持不变。
- 报告写盘前：读取 `live_scores.jsonl` 填 `realtime_scores`（无文件则空）。
- 建议生成与归档锁：
  - LLM 调用放在 `archive.exclusive()` 之外，避免模型延迟阻塞 `GET /api/history/<id>` 与并发 extract；
  - 仅在「检查 `advice.json` 是否存在 / 写入 `advice.json` 与 `report.json`」时短暂进锁；
  - 建议调用设超时（默认 60 秒），超时按失败处理，报告照常返回；
  - `advice.json` 已存在则复用，保证幂等；
  - 不做旧档案补生成：`report.json` 已存在但没有 `advice.json` 的归档保持原样，不新增触发入口。
- JEV 不可用时仍生成建议：`report.jev.available == false` 也调用建议 Agent，`evidence_basis="transcript_only"`，生成结果正常写盘；无 `OPENAI_API_KEY` 才降级 `available=false`。
- `summary.md` 增加「实时分数趋势摘要」与「改进建议」两节。

### 5.8 前端

- `static/index.html`：通话页新增实时分数区（`#live-scores` 卡片容器 + `#live-trend` SVG 容器）；评估面板沿用 `#evaluation-content`。
- `static/js/app.js`：SSE 分支新增
  - `local.realtime_score` → 渲染卡片（5 维分数条 + 模板评语标签）、更新趋势图（polyline，x=分钟序号，y=综合分）；
  - `local.realtime_score_failed` → 首次出现时在分数区显示「实时评分暂不可用」；
  - 会话创建返回 `realtime_scoring.enabled=false` 时直接隐藏整个分数区，不等待事件。
- 新增共用渲染模块 `static/js/report-render.js`：把「实时趋势」与「面试建议」两块的渲染逻辑抽成纯函数（输入报告对象 + 容器元素），供评估面板与历史详情页复用。
- `static/js/report.js`：调用共用模块渲染当前通话报告；`available=false` 时显示原因，`evidence_basis="transcript_only"` 时显示「无分数依据」标注。
- `static/js/history.js`：历史详情页调用同一 `report-render.js`，数据来自 `GET /api/history/<id>` 的 `report.advice` / `report.realtime_scores`；后端历史详情响应必须原样带上这两个字段。
- `static/style.css`：卡片、分数条、趋势图、建议区块样式；沿用现有设计语言。

### 5.9 测试（新增 `tests/`）

pytest（py312 已装，不写进 requirements，属于开发依赖）：

- `test_realtime_scoring.py`：窗口构建、5 维归一化、overall 等权、缺失维度、JEV 错误降级、模板评语三种分支。
- `test_advice.py`：引用命中回填 ts、只匹配候选人轮次（面试官原话不通过）、编造引用被丢弃、JEV 不可用时仍生成并标注 `transcript_only`、无 key 降级、结构校验。
- `test_realtime_loop.py`：用假 scorer 驱动 `RealtimeInterviewerAgent` 的窗口推进（不建网络、不起线程或短 interval 模拟），验证跳过短窗口、失败不推进索引、记录写盘、`close()` 后线程已 join。
- `test_report_assembly.py`：报告含 `realtime_scores` 与 `advice`；历史详情响应带这两个字段。

真实接口校验（一次性，不提交）：用 `DASHSCOPE_API_KEY` + `JEV_URL/JEV_MODEL` 打一段 6 条转写的窗口，确认 5 维分数能返回；`OPENAI_*` 未配置时只验证降级路径。

## 6. 失败与降级

| 场景 | 行为 |
|---|---|
| JEV 缺 URL/模型或超时 | 该窗口记失败事件；连续 3 次后停止尝试，面试继续 |
| 窗口内候选人轮次过少（< `MIN_ENTRIES`） | 跳过，不产出空卡片 |
| JEV 返回部分维度 | 用可用维度算 overall，缺失维度不展示并标注 |
| 实时评分关闭（interval=0）或 JEV 缺配置 | `realtime_scoring.enabled=false`，不启线程，前端不显示分数区 |
| 无 `OPENAI_API_KEY` | 报告正常，建议区显示「未配置，无法生成建议」 |
| 最终 JEV 不可用但建议模型可用 | 仍生成建议，标注「无分数依据」（`transcript_only`） |
| 建议模型输出结构不合法 / 超时 | 降级 `available=false`，记录错误；报告保留 |
| 引用无法校验或来自面试官 | 丢弃引用并计数，建议正文保留 |
| 旧档案缺 `advice.json` | 不补生成，保持原样 |

## 7. 影响文件

新增：`agent/realtime_scoring.py`、`agent/post_interview_advisor.py`、`static/js/report-render.js`、`tests/*`、`docs/superpowers/specs/2026-12-10-realtime-scoring-and-advice-design.md`
修改：`config.py`、`.env.example`、`agent/realtime_interviewer.py`、`service/session_creation.py`（注入 scorer + 响应字段）、`service/session.py`（如需传参）、`service/evaluation.py`、`service/report.py`（历史响应带字段如需）、`models/report.py`、`models/http.py`（`CreateVoiceSessionResponse`）、`models/__init__.py`、`static/index.html`、`static/js/app.js`、`static/js/report.js`、`static/js/history.js`、`static/style.css`、`AGENTS.md`/`CLAUDE.md`（新增约定的说明）

## 8. 留给实现者的决定（已按最小惊讶原则选定）

- 打点从「上游 `session.created` 就绪」起算，第一个分数在约 60 秒时出现；尾段不补。
- 实时卡片位置：通话页转写区上方，按分钟倒序（最新在最上）。
- 趋势图：x=分钟序号，y=综合分 0–100，不画各维度线（避免噪声）。
- 建议条数上限：优势 3 条、改进 3 条、下一步 3 条；每条引用最多 2 处。
