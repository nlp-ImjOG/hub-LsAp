# 语音模拟面试：实时评分与面试建议 Agent — 设计文档

- 日期：2026-12-10
- 项目：week17 作业二（voice-realtime-interview-agent 副本）
- 状态：已与用户确认

## 1. 背景与目标

现有项目是一个中文语音模拟面试助手：准备阶段生成面试题，通话阶段由豆包 Seeduplex 实时语音模型面试，结束后由 JEV 决策模型对完整转写做一次性评价。本次增加两项能力：

1. **面试期间每 1 分钟评分一次**：基于当前完整转写，用 JEV 评五维表现和综合分，实时展示分数走势并归档。
2. **面试结束后增加建议 Agent**：基于岗位、简历、完整转写和 JEV 评价，生成结构化改进建议，展示在报告和历史记录中。

## 2. 范围与非目标

### 在范围内

- 实时评分的触发、JEV 请求、归一化、SSE 推送、JSONL 归档、前端走势和历史回看。
- 面试结束后的结构化建议 Agent、报告合并、前端渲染、Markdown 总结。
- 离线的单元测试（假 JEV / 假 LLM，不访问网络）。
- 配置项与项目文档更新。

### 非目标

- 不改变最终 JEV 评价的两阶段策略、五档标准、五维等权汇总规则。
- 不做逐题实时评分；实时评分只含五维 + 综合。
- 不做实时建议；建议只在面试结束后生成一次。
- 不新增 HTTP 接口；实时评分复用现有 SSE 通道。
- 不引入数据库、消息队列或新的外部服务。
- 不自动补生成历史旧报告的实时评分或建议。
- 不实现实时分数的编辑、导出或人工修正。

## 3. 术语

| 术语 | 含义 |
| --- | --- |
| 五维均分 `overall_score` | 五个能力维度等权平均；缺失维度时按可用维度重归一，与最终报告一致 |
| JEV 独立综合分 `model_overall_score` | JEV 对整体胜任度的独立判断，只用于交叉验证 |
| 实时评分 | 通话期间每分钟对当前完整转写执行一次 JEV `score` |
| 建议 Agent | 面试结束后调用普通聊天模型生成结构化建议的 `PostInterviewAdviceAgent` |

## 4. 总体架构

```
通话中
┌─────────────────────────────────────────────────────────────┐
│ RealtimeInterviewerAgent                                    │
│  ├─ _run        上游事件 / 转写（已有）                      │
│  ├─ _watch      超时监控（已有）                             │
│  └─ _score_loop 实时评分（新增，守护线程）                    │
│       每 LIVE_EVALUATION_INTERVAL_SECONDS 检查一次            │
│       ├─ 无新候选人发言 → 跳过                               │
│       └─ 有新发言 → LiveInterviewEvaluator                   │
│                        → JEV score（overall + 五维）         │
│                        → 写 live_evaluations.jsonl           │
│                        → emit local.evaluation               │
└─────────────────────────────────────────────────────────────┘
                              │ SSE
                              ▼
                     Streamlit 不适用：本项目是原生页面
                     右侧「面试评价」面板显示实时走势

通话结束
POST /api/extract
  ├─ 原有 JEV 两阶段评价（状态 + 五维 + 逐题）
  ├─ 新增 PostInterviewAdviceAgent（结构化建议）
  └─ 合并写入 report.json / summary.md
        → 前端最终报告 + 历史详情
```

## 5. 实时评分设计

### 5.1 触发与线程

- 配置：`LIVE_EVALUATION_INTERVAL_SECONDS`，默认 `60`；`<= 0` 时关闭实时评分。
- `RealtimeInterviewerAgent.start()` 在启动上游接收线程和超时监控线程后，再启动一个守护线程 `_score_loop`。
- 循环使用 `self.closed.wait(interval)`：
  - 返回 `True` 表示会话已关闭，立即退出；
  - 返回 `False` 表示到达下一个检查点。
- 每次检查：
  1. 取转写快照（`transcript_snapshot()`，锁内复制）。
  2. 若没有任何 `role == "user"` 的条目，跳过。
  3. 若快照条数不大于上次评分尝试时的条数，跳过（避免重复评分）。
  4. 更新“上次尝试条数”，调用实时评估器。
- 评分在独立线程执行，不阻塞音频收发；评分耗时不会导致音频丢帧。
- 评分失败不关闭通话，不影响 `_run` / `_watch`。
- 会话关闭后不再发出实时评分事件。

### 5.2 JEV 请求

复用 `agent/post_interview_scoring.py` 的五档标准和维度定义，给 `score_interview()` 增加参数 `include_questions: bool = True`；实时评分传 `False`。

请求包含：

- `state`：
  - `job_description = config.topic`
  - `candidate_resume = config.resume`
  - `evaluation_criteria = config.evaluation_criteria`
  - `transcript = 当前完整转写`
  - `question_answer_statuses = {}`（实时阶段不判断逐题状态）
- `questions` 固定 6 个 `score`：
  - `overall`：JEV 独立综合判断；
  - `job_match`、`professional_skill`、`evidence`、`structure`、`communication`：五个维度。
- 一次请求 6 题，低于 JEV 单次 16 题上限。

### 5.3 归一化与汇总

- JEV `score` 是 0–4 的概率加权期望，按 `score * 100 / 4` 归一化到 0–100，保留 1 位小数（沿用现有逻辑）。
- `overall_score`（五维均分）：
  - 取本次成功返回的维度分；
  - 五个维度等权；
  - 缺失维度时按可用维度重归一；
  - 全部缺失时为 `None`。
- `model_overall_score`：JEV `overall` 分数的归一化值，仅作交叉验证。
- `available = True` 当且仅当至少返回一个维度分。
- `error` 保存 JEV 阶段错误（若有），`latency_ms` 为本次请求耗时。

### 5.4 事件与归档

新增 SSE 事件（沿用 `RealtimeInterviewerAgent.emit()`）：

```json
{
  "type": "local.evaluation",
  "ts": 1760000000.0,
  "minute": 2,
  "evaluation": {
    "available": true,
    "overall_score": 62.5,
    "model_overall_score": 65.0,
    "dimension_scores": [
      {"dimension": "岗位匹配度", "score": 60.0},
      {"dimension": "专业能力", "score": 70.0},
      {"dimension": "项目事实证据", "score": 58.0},
      {"dimension": "回答结构", "score": 64.0},
      {"dimension": "表达清晰度", "score": 60.5}
    ],
    "latency_ms": 180,
    "error": ""
  }
}
```

失败事件：

```json
{"type": "local.evaluation_error", "ts": 1760000000.0, "minute": 2, "error": "JEV 请求失败：..."}
```

成功评分写入 `DATA_DIR/<session-id>/live_evaluations.jsonl`，每行一条：

```json
{
  "ts": "2026-12-10T12:34:56Z",
  "minute": 2,
  "elapsed_seconds": 118.3,
  "turn_count": 9,
  "overall_score": 62.5,
  "model_overall_score": 65.0,
  "dimension_scores": [{"dimension": "岗位匹配度", "score": 60.0}],
  "latency_ms": 180
}
```

- `minute = max(1, int(elapsed_seconds // 60))`。
- 只写成功记录；失败只发事件，不落盘。
- JEV 未配置时：在第一次满足评分条件时发一次 `local.evaluation_error`，之后不再重复刷屏；通话继续。

## 6. 实时评分前端

### 6.1 页面结构

在右侧评价面板头部与 `evaluationContent` 之间新增：

```html
<section id="liveEvaluation" class="live-evaluation" hidden>
  <div class="live-eval-head">
    <strong>实时评分</strong>
    <span id="liveEvalStatus">等待评分…</span>
  </div>
  <div id="liveEvalCurrent" class="live-eval-current"></div>
  <ol id="liveEvalTimeline" class="live-eval-timeline"></ol>
</section>
```

### 6.2 行为

- 收到 `local.evaluation`：
  - 显示区块；
  - 更新状态为「第 N 分钟 · 五维均分 X」；
  - 渲染五维分数条（复用 `.dimension-row` / `.dimension-meter` 样式）；
  - 展示 JEV 独立综合分作为次要信息；
  - 时间线按分钟倒序插入一条「第 N 分钟 · 均分 X」。
- 收到 `local.evaluation_error`：
  - 状态显示「实时评分暂不可用」，保留已有分数；
  - 不清空时间线。
- 开始新通话时重置：隐藏区块、清空当前分和时间线。
- 通话结束生成最终报告时，实时评分区块保留在最终报告上方，形成“过程 + 结果”的对照。
- 复用现有 `evaluation-content` 的滚动区域，避免右侧面板出现独立滚动条。

## 7. 建议 Agent 设计

### 7.1 Agent 与模型

新增 `agent/post_interview_advice.py`：

```python
class PostInterviewAdviceAgent:
    def __init__(self, *, llm_client: LLMClient): ...
    def generate_advice(
        self,
        *,
        job_description: str,
        resume: str,
        questions: list[InterviewQuestion],
        transcript: list[InterviewTranscriptEntry],
        report: InterviewEvaluationReport,
    ) -> InterviewAdvice: ...
```

- 复用 `agent/base/llm_client.py` 的 `LLMClient` 和 `agents` SDK 结构化输出。
- 模型配置使用现有 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`，不新增密钥。
- 一次 `/api/extract` 只调用一次。

### 7.2 输出模型

```python
class InterviewQuestionAdvice(BaseModel):
    index: int          # 1-based，对应预设题序号
    advice: str         # 针对该题的具体改进建议

class InterviewAdvice(BaseModel):
    summary: str                    # 2–4 句总评
    strengths: list[str]            # 2–4 条表现亮点
    improvements: list[str]         # 3–5 条可执行改进建议
    practice_plan: list[str]        # 2–4 条下一步练习计划
    recommendation: str             # 1–2 句总结性建议
    question_advice: list[InterviewQuestionAdvice]
```

### 7.3 提示词约束

输入包含岗位介绍、简历、全部预设题（含 category / focus / expected_points）、完整转写、JEV 评价结果（五维分、逐题状态与得分）。

要求：

- 只基于本次转写中可观察到的证据，不编造项目、数据或经历。
- 亮点、改进项要引用具体表现或题目，避免空泛套话。
- 改进建议必须可执行，优先对应较弱维度或状态为 `partial` / `insufficient_evidence` 的题目。
- 逐题建议覆盖每道预设题；未被问到的题说明“本次未涉及，可自行准备”。
- 不评价年龄、性别、民族、婚育、健康等敏感个人属性。
- 不把练习分数描述为录用决定。
- 中文输出，简洁具体。

### 7.4 生成时机、失败与缓存

- 在 `service/evaluation.py` 首次生成报告时：
  1. 完成原有 JEV 两阶段评价；
  2. 组装基础报告；
  3. 调用建议 Agent；
  4. 合并建议后一次性写入 `report.json`。
- 即使 JEV 不可用，也基于转写和题目生成建议。
- 建议生成失败（未配置 Key、超时、结构化输出校验失败等）：
  - 捕获异常；
  - 报告写入 `advice_error`；
  - 其余字段正常保存和返回；
  - 不阻塞、不调用其他模型兜底。
- 已存在 `report.json` 时保持现有缓存行为，不重复生成建议；本次改动前的旧报告不自动补建议。
- JEV 最终评价失败的处理逻辑不变。

### 7.5 报告字段

`InterviewEvaluationReport` 新增：

- `summary: str | None`
- `strengths: list[str]`
- `improvements: list[str]`
- `practice_plan: list[str]`
- `recommendation: str | None`
- `advice_available: bool`
- `advice_error: str | None`

`InterviewQuestionResult` 新增：

- `advice: str | None`

合并规则：

- 按 `index` 将 `question_advice` 填入对应 `question_results[index-1].advice`；
- 越界或重复 index 忽略；
- 缺失建议的题目保持 `None`。

### 7.6 前端与 Markdown

- `static/js/report.js`：
  - 渲染 `summary`、`strengths`、`improvements`、`practice_plan`、`recommendation`；
  - 每题渲染 `advice`；
  - `advice_error` 显示为警告；
  - 保留原有 JEV 元信息和分数。
- `static/js/history.js`：
  - 历史详情展示 `live_evaluations` 时间线；
  - 展示建议字段和逐题建议。
- `service/summary.py`：
  - 新增「实时评分记录」章节：分钟、五维均分、JEV 综合分；
  - 新增「面试建议」章节：总评、亮点、改进建议、练习计划、逐题建议；
  - 建议不可用时写明原因。

## 8. 数据模型

### 8.1 实时评分

```python
class LiveEvaluation(FlexibleModel):
    available: bool
    overall_score: float | None = None
    model_overall_score: float | None = None
    dimension_scores: list[InterviewDimensionScore] = []
    latency_ms: float | None = None
    error: str = ""

class LiveEvaluationRecord(FlexibleModel):
    ts: str
    minute: int
    elapsed_seconds: float
    turn_count: int
    overall_score: float | None = None
    model_overall_score: float | None = None
    dimension_scores: list[InterviewDimensionScore] = []
    latency_ms: float | None = None
```

- `InterviewArchiveDetail.live_evaluations` 改为 `list[LiveEvaluationRecord]`。
- 旧数据中没有 `live_evaluations.jsonl` 时返回空列表。

### 8.2 建议

`InterviewAdvice` 与 `InterviewQuestionAdvice` 放在 `models/report.py`，由 `models/__init__.py` 导出。

## 9. 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LIVE_EVALUATION_INTERVAL_SECONDS` | `60` | 实时评分检查间隔；`<= 0` 关闭 |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | 已有 | 建议 Agent 复用 |
| `DASHSCOPE_API_KEY` / `JEV_URL` / `JEV_MODEL` | 已有 | 实时评分复用 |

`.env` 增加 `LIVE_EVALUATION_INTERVAL_SECONDS=60` 及注释。

## 10. 涉及文件

| 文件 | 改动 |
| --- | --- |
| `config.py` | 读取实时评分间隔 |
| `.env` | 新增配置项 |
| `models/report.py` | 实时评分、建议、报告字段 |
| `models/archive.py` | 历史详情实时评分类型 |
| `models/__init__.py` | 导出新模型 |
| `agent/post_interview_scoring.py` | `include_questions` 参数、五维均分辅助函数 |
| `agent/live_interview_evaluator.py`（新增） | 实时评分请求与归一化 |
| `agent/post_interview_advice.py`（新增） | 建议 Agent 与提示词 |
| `agent/realtime_interviewer.py` | 实时评分线程 |
| `service/advice.py`（新增） | 建议生成编排与合并 |
| `service/evaluation.py` | 报告生成后调用建议 Agent |
| `service/report.py` | 复用 `agent/post_interview_scoring.py` 的五维均分辅助函数；建议合并由 `service/advice.py` 负责 |
| `service/summary.py` | 实时评分与建议章节 |
| `storage/archive.py` | 解析实时评分 JSONL |
| `static/index.html` | 实时评分区块 |
| `static/style.css` | 实时评分样式 |
| `static/js/live-evaluation.js`（新增） | 实时评分渲染 |
| `static/js/app.js` | SSE 事件处理、重置 |
| `static/js/report.js` | 建议渲染 |
| `static/js/history.js` | 实时评分与建议渲染 |
| `CLAUDE.md` / `AGENTS.md` | 更新功能说明 |
| `tests/`（新增） | 离线单元测试 |

## 11. 错误处理矩阵

| 场景 | 行为 |
| --- | --- |
| 实时评分没有新候选人发言 | 跳过，不发事件、不写文件 |
| 实时评分 JEV 请求失败 | 发 `local.evaluation_error`；不写 JSONL；通话继续 |
| 实时评分缺少 JEV 配置 | 首次满足条件时发一次错误事件；之后不重复；通话继续 |
| 实时评分线程异常 | 捕获并结束该线程；不影响 `_run` / `_watch` |
| 会话在评分途中关闭 | 不再 emit；线程退出 |
| 建议 Agent 未配置 Key | 报告写入 `advice_error`；JEV 报告正常返回 |
| 建议 Agent 超时/输出校验失败 | 同上 |
| JEV 最终评价失败 | 保持原有行为；建议仍可基于转写生成 |
| `live_evaluations.jsonl` 损坏 | `read_jsonl` 跳过坏行，返回可解析记录 |
| 旧报告没有建议字段 | 正常返回，前端不渲染建议区块 |

## 12. 测试与验收

### 12.1 离线单元测试

新增 `tests/`，使用 `unittest`，不访问网络：

1. `score_interview(include_questions=False)`：
   - 只发送 `overall` + 五个维度共 6 个 `score` 题；
   - 不包含逐题得分项和回答状态。
2. 五维均分：
   - 五维齐全时等权平均；
   - 缺失维度时按可用维度重归一；
   - 全部缺失时为 `None`。
3. `LiveInterviewEvaluator`：
   - 假 JEV 返回固定分数，`available=True`，字段完整；
   - JEV 返回错误时 `available=False`，`error` 非空；
   - 缺少 API Key 时不发请求。
4. 建议 Agent：
   - 假 `LLMClient` 返回 `InterviewAdvice`，Agent 原样返回；
   - 假 `LLMClient` 抛异常时，编排层生成带 `advice_error` 的报告。
5. 建议合并：
   - 按 `index` 填充逐题建议；
   - 越界 index 被忽略；
   - 报告其余字段不变。
6. `LiveEvaluationRecord` 序列化 / 反序列化往返。

运行：

```bash
python -m unittest discover -s tests -v
```

### 12.2 人工验收

- 开始通话后第 1 分钟起，有新候选人发言时右侧出现实时评分；没有新发言的分钟不增加记录。
- 实时评分显示五维分、五维均分和 JEV 综合分；时间线逐分钟增加。
- 结束通话后最终报告正常生成，且包含总评、亮点、改进建议、练习计划、逐题建议。
- 历史详情能看到实时评分时间线和面试建议。
- 建议生成失败（例如临时去掉 `OPENAI_API_KEY`）时，JEV 报告仍正常显示，并提示建议不可用。
- 原有准备、通话、最终 JEV 评价、历史下载行为不回归。

### 12.3 完成标准

- 离线测试全部通过。
- 配置真实 Key 后，人工完成一场 ≥3 分钟的通话，能看到至少 2 次实时评分和最终建议。
- `summary.md`、`report.json`、历史详情三处内容一致。

## 13. 风险与说明

- **实时评分成本**：每分钟一次 JEV 请求；通过“有新发言才评 + 只问 6 个题”控制，20 分钟通话最多约 20 次。
- **建议 Agent 成本**：每场面试结束后一次 LLM 调用；失败不阻塞报告。
- **分数口径**：实时分与最终分都使用五维等权、缺失重归一；实时分是阶段性快照，不替代最终评价。
- **异步顺序**：实时评分在独立线程执行，事件通过现有队列进入 SSE；不改变音频事件顺序。
- **旧数据**：旧 `report.json` 没有建议字段，前端按“无建议”处理；不自动补生成。
- **外部依赖**：真实验收需要豆包、LLM、JEV 三套 Key；离线测试不依赖任何 Key。
