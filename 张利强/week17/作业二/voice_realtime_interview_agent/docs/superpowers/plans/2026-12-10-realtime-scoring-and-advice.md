# 实时打分 + 面试后建议 Agent 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 面试中每 60 秒用 JEV 给 5 维实时分并通过 SSE 展示，面试结束后用 LLM 生成带原话引用的结构化建议，实时分与建议都进入归档和历史详情页。

**Architecture:** 新增 `agent/realtime_scoring.py`（纯评分与模板评语）和 `agent/post_interview_advisor.py`（建议生成 + 引用校验）；`RealtimeInterviewerAgent` 增加独立打分线程（增量窗口、失败不阻塞音频）；`service/evaluation.py` 在既有 JEV 终评后附加实时分与建议；前端新增共用渲染模块 `static/js/report-render.js`，通话页、评估面板、历史详情三处复用。

**Tech Stack:** Python 3.12（conda `py312`）、FastAPI、Pydantic v2、OpenAI Agents SDK、原生 JS（无构建步骤）、pytest。

**Spec:** `docs/superpowers/specs/2026-12-10-realtime-scoring-and-advice-design.md`

## Global Constraints

- 只在 `张利强/week17/作业二/voice_realtime_interview_agent/` 内改代码；不读、不改其他作业目录。
- Python 一律用 `/opt/anaconda3/envs/py312/bin/python`，禁止 `python3` / 3.13。
- 不引入新依赖；测试用已安装的 pytest（9.1.1），不写入 `requirements.txt`。
- 请求流保持 `router → service → agent`；JEV 传输只在 `agent/base/jev_client.py`，评分策略在 `agent/`。
- JEV 单请求最多 16 个 typed question；实时评分 5 维恰好 1 次请求。
- 实时评分失败不得中断录音/播放/SSE；不得用 LLM 冒充 JEV 分数。
- 引用只允许来自候选人（`role == "user"`）原话；面试官的话一律不可引用。
- 建议 LLM 调用不得在 `archive.exclusive()` 内执行；调用超时默认 60 秒。
- 不打印、不提交任何 API Key；`.env` 只保留本地，不进入索引。
- 评估只基于岗位相关证据，不推断敏感个人属性；练习分不得表述为录用结论。
- `agent/` 不得改名为 `agents/`。
- 实时评分 `interval <= 0` 或 JEV 缺配置时完全关闭，前端隐藏分数区。

## Review Focus

- JEV 只返回部分维度：`overall` 必须用可用维度等权重算，缺失维度不展示且标 `partial=true`，不能报 0 分。
- 窗口内只有面试官发言：不得产出分数卡（`REALTIME_SCORE_MIN_ENTRIES` 只数 `user` 轮次）。
- 关闭会话时打分线程仍在请求中：`close()` 与 `_run` 收尾都要 join 线程（≤5 秒），确保 `/api/extract` 能读到最后的 `live_scores.jsonl`。
- 建议模型超时或输出结构非法：报告仍返回，`InterviewAdvice(available=false, error=...)`，不得让 `/api/extract` 500。
- 引用是编造的或来自面试官：必须被丢弃并计入 `citations_dropped`，正文保留。

---

## 文件结构

新增：

- `agent/realtime_scoring.py` — 5 维实时评分、等权 overall、模板评语、`RealtimeScorer`。
- `agent/post_interview_advisor.py` — 结构化建议生成与引用校验。
- `static/js/report-render.js` — 趋势图/建议/实时分数卡的共用 DOM 渲染。
- `tests/conftest.py`、`tests/test_realtime_scoring.py`、`tests/test_realtime_loop.py`、`tests/test_advice.py`、`tests/test_report_assembly.py`。
- `.gitignore` — 忽略 `__pycache__/`、`.env`、`data/`、`.DS_Store`。

修改：

- `models/report.py`、`models/http.py`、`models/__init__.py`
- `config.py`
- `agent/realtime_interviewer.py`
- `service/session.py`、`service/session_creation.py`
- `service/evaluation.py`、`service/summary.py`
- `static/index.html`、`static/js/app.js`、`static/js/report.js`、`static/js/history.js`、`static/style.css`
- `AGENTS.md`（同步新增约定）

---

### Task 1: 数据模型、配置、会话响应字段

**Files:**
- Modify: `models/report.py`
- Modify: `models/http.py`
- Modify: `models/__init__.py`
- Modify: `config.py`
- Create: `.gitignore`
- Test: `tests/test_realtime_scoring.py`（只建文件与第一个模型测试）、`tests/conftest.py`

**Interfaces:**
- Consumes: 无。
- Produces:
  - `RealtimeScoreDimension(key: str, label: str, score: Optional[Union[int,float]])`
  - `InterviewRealtimeScore(index:int, ts:str, window_entries:int, window_start_ts:str, window_end_ts:str, scores:list[RealtimeScoreDimension], overall, comment:str, comment_source:str, partial:bool, error:str)`
  - `AdviceQuote(ts:str, text:str)`、`AdviceItem(title:str, detail:str, action:str, quotes:list[AdviceQuote])`
  - `InterviewAdvice(available:bool, summary:str, strengths:list[AdviceItem], improvements:list[AdviceItem], next_steps:list[AdviceItem], citations_dropped:int, evidence_basis:Literal["full","transcript_only"], model:str, error:str)`
  - `InterviewEvaluationReport.advice: Optional[InterviewAdvice]`、`.realtime_scores: list[InterviewRealtimeScore]`
  - `RealtimeScoringStatus(enabled:bool, interval:int)`；`CreateVoiceSessionResponse.realtime_scoring: RealtimeScoringStatus`
  - `config.REALTIME_SCORE_INTERVAL_SECONDS:int`（默认 60）、`config.REALTIME_SCORE_MIN_ENTRIES:int`（默认 2）、`config.ADVICE_TIMEOUT_SECONDS:int`（默认 60）、`config.realtime_scoring_enabled() -> bool`

- [ ] **Step 1: 写失败的模型与配置测试**

`tests/conftest.py`：

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
```

`tests/test_realtime_scoring.py` 先写：

```python
from models import CreateVoiceSessionResponse, InterviewEvaluationReport, InterviewRealtimeScore


def test_report_defaults_have_no_realtime_or_advice():
    report = InterviewEvaluationReport()
    assert report.realtime_scores == []
    assert report.advice is None


def test_realtime_score_record_round_trip():
    record = InterviewRealtimeScore(
        index=1,
        ts="2026-12-10T10:00:00Z",
        window_entries=4,
        scores=[{"key": "job_match", "label": "岗位匹配度", "score": 62.5}],
        overall=62.5,
        comment="本轮「岗位匹配度」偏弱（62.5）",
    )
    assert record.comment_source == "template"
    assert record.partial is False
    assert record.scores[0].score == 62.5


def test_session_response_exposes_realtime_status():
    response = CreateVoiceSessionResponse(session_id="a" * 32, has_env_key=True)
    assert response.realtime_scoring.enabled is False
    assert response.realtime_scoring.interval == 0
```

- [ ] **Step 2: 运行测试确认失败**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_scoring.py -v`
Expected: FAIL（`ImportError: cannot import name 'InterviewRealtimeScore'`）

- [ ] **Step 3: 实现模型、配置与 .gitignore**

`models/report.py` 增加上面 Interfaces 里的四个类字段；`InterviewEvaluationReport` 追加两个字段。`models/http.py` 增加 `RealtimeScoringStatus` 与响应字段。`models/__init__.py` 导入并加入 `__all__`。

`config.py` 末尾增加三个常量和：

```python
def realtime_scoring_enabled():
    return (
        REALTIME_SCORE_INTERVAL_SECONDS > 0
        and bool(jev_api_key())
        and bool(JEV_URL)
        and bool(JEV_MODEL)
    )
```

`.gitignore`：

```
__pycache__/
*.pyc
.env
data/
.DS_Store
node_modules/
```

- [ ] **Step 4: 运行测试确认通过**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_scoring.py -v`
Expected: PASS（3 passed）

- [ ] **Step 5: 提交**

```bash
git add config.py models/report.py models/http.py models/__init__.py tests/conftest.py tests/test_realtime_scoring.py .gitignore
git commit -m "feat: add realtime score and advice models"
```

---

### Task 2: 实时 5 维评分与模板评语

**Files:**
- Create: `agent/realtime_scoring.py`
- Modify: `agent/post_interview_scoring.py`（暴露公开归一化函数）
- Test: `tests/test_realtime_scoring.py`

**Interfaces:**
- Consumes: `DIMENSIONS`、`JEVClient`、`JEVStageResult`、`normalize_score_answers`（本任务新增）。
- Produces:
  - `build_realtime_questions() -> dict[str, JEVQuestionDefinition]`
  - `score_realtime(*, client, state: JEVInterviewState, api_key: str) -> JEVStageResult`
  - `template_comment(scores: dict[str, float]) -> str`
  - `build_realtime_record(*, index: int, entries: list[dict], stage: JEVStageResult, ts: str) -> dict`
  - `RealtimeScorer(client, api_key, job_description="", candidate_resume="", evaluation_criteria="", min_entries=2)`，方法 `score_window(entries: list[dict], index: int) -> dict`，失败抛 `RealtimeScoringError`。

- [ ] **Step 1: 写失败的测试**

在 `tests/test_realtime_scoring.py` 追加（用假 client，不发网络请求）：

```python
import pytest

from agent.realtime_scoring import (
    RealtimeScoringError,
    RealtimeScorer,
    build_realtime_questions,
    build_realtime_record,
    score_realtime,
    template_comment,
)
from models import JEVRawAnswer, JEVResponse, JEVStageResult


class FakeClient:
    def __init__(self, answers):
        self.answers = answers
        self.calls = 0

    def request(self, *, state, questions, api_key):
        self.calls += 1
        assert set(questions) == {"job_match", "professional_skill", "evidence", "structure", "communication"}
        return JEVResponse(answers=self.answers), ""


def test_build_realtime_questions_covers_exactly_five_dimensions():
    questions = build_realtime_questions()
    assert list(questions) == ["job_match", "professional_skill", "evidence", "structure", "communication"]
    assert all(item.type == "score" for item in questions.values())


def test_score_realtime_normalizes_and_computes_equal_weight_overall():
    stage = score_realtime(
        client=FakeClient({
            "job_match": {"type": "score", "score": 3.0, "confidence": 0.8},
            "professional_skill": {"type": "score", "score": 4.0, "confidence": 0.7},
        }),
        state={"transcript": []},
        api_key="k",
    )
    assert stage.scores["job_match"].score == 75.0
    assert stage.scores["professional_skill"].score == 100.0
    record = build_realtime_record(index=1, entries=[{"role": "user", "text": "x", "ts": "t"}], stage=stage, ts="now")
    assert record["overall"] == 87.5
    assert record["partial"] is True
    assert [item["key"] for item in record["scores"]] == ["job_match", "professional_skill"]


def test_template_comment_prefers_weakest_dimension():
    comment = template_comment({"job_match": 62.0, "professional_skill": 88.0})
    assert "岗位匹配度" in comment
    assert "62" in comment


def test_template_comment_is_steady_when_all_mid_range():
    assert "整体平稳" in template_comment({"job_match": 70.0, "professional_skill": 79.0})


def test_scorer_raises_when_jev_returns_nothing():
    scorer = RealtimeScorer(client=FakeClient({}), api_key="k")
    with pytest.raises(RealtimeScoringError):
        scorer.score_window([{"role": "user", "text": "你好", "ts": "t"}], index=1)
```

- [ ] **Step 2: 运行确认失败**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_scoring.py -v`
Expected: FAIL（`ModuleNotFoundError: agent.realtime_scoring`）

- [ ] **Step 3: 实现评分模块**

`agent/post_interview_scoring.py` 把 `_normalize_scores` 改名为公开 `normalize_score_answers`，原函数保留为一行别名，避免破坏现有调用。

`agent/realtime_scoring.py` 关键规则：

- `build_realtime_questions()` 用 `DIMENSIONS` 的 `instruction + "只依据本次窗口内可观察到的岗位相关表现，不考虑个人敏感属性。"` 与 `criteria`。
- `score_realtime` 调 1 次 `client.request`；错误返回 `JEVStageResult(errors=[error], aborted=True)`；成功用 `normalize_score_answers(payload.answers)`。
- `build_realtime_record`：`overall = round(sum(可用分)/数量, 1)`（无可用分时为 `None`）；`partial = 缺失维度>0 or stage.errors`；`scores` 按 `DIMENSIONS` 顺序输出，只含可用维度；`comment=template_comment(...)`、`comment_source="template"`。
- `template_comment` 规则：最低分 `< 70` → `本轮「{label}」偏弱（{score}）：{TEMPLATE_ADVICE[key]}`；否则最高分 `>= 80` → `本轮「{label}」表现较好（{score}），保持这个节奏`；否则 → `本轮整体平稳（{overall}），继续围绕岗位要求展开`。
- `TEMPLATE_ADVICE` 为五个维度各一句固定建议（岗位匹配度补 JD 对应项目、专业能力补技术细节、证据补数据与本人贡献、结构用背景-行动-结果、表达先结论后细节）。
- `RealtimeScorer.score_window` 校验 `len([e for e in entries if e.get("role") == "user"]) >= min_entries`，否则抛 `RealtimeScoringError("窗口内候选人发言不足")`；把 `entries` 包成 `JEVInterviewState(transcript=entries, job_description=..., candidate_resume=..., evaluation_criteria=...)`。

- [ ] **Step 4: 运行测试确认通过**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_scoring.py -v`
Expected: PASS（8 passed）

- [ ] **Step 5: 提交**

```bash
git add agent/realtime_scoring.py agent/post_interview_scoring.py tests/test_realtime_scoring.py
git commit -m "feat: add realtime five-dimension JEV scoring"
```

---

### Task 3: 面试官会话内的打分线程

**Files:**
- Modify: `agent/realtime_interviewer.py`
- Test: `tests/test_realtime_loop.py`

**Interfaces:**
- Consumes: `RealtimeScorer.score_window`、`InterviewRealtimeScore`、`archive.append_jsonl`。
- Produces:
  - `RealtimeInterviewerAgent.__init__(..., scorer=None, score_interval=0, score_min_entries=2)`
  - 属性 `live_scores: list[dict]`、`_scored_index: int`
  - 方法 `_score_loop()`、`_stop_scoring()`
  - SSE 事件 `local.realtime_score`（payload 为 `{"record": 一条记录}`，避免记录里的 `ts` 与事件信封 `ts` 冲突）与 `local.realtime_score_failed`（`{index, error, abandoned}`）。

- [ ] **Step 1: 写失败的循环测试**

`tests/test_realtime_loop.py`：

```python
import threading
import time

from agent.realtime_interviewer import RealtimeInterviewerAgent
from models import DuplexSessionConfig


class MemoryArchive:
    id = "b" * 32

    def __init__(self):
        self.records = []

    def update_metadata(self, **updates):
        pass

    def write_transcript(self, transcript):
        pass

    def append_jsonl(self, name, value):
        self.records.append((name, value))


class FakeScorer:
    def __init__(self, fail_times=0):
        self.fail_times = fail_times
        self.calls = 0

    def score_window(self, entries, index):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("jev down")
        return {"index": index, "overall": 80.0, "scores": [], "ts": "t", "window_entries": len(entries)}


def make_agent(scorer, interval=0.01, min_entries=1):
    spec = DuplexSessionConfig(api_key="k", archive_id="b" * 32, questions=[], instructions="i")
    agent = RealtimeInterviewerAgent(spec, archive=MemoryArchive(), scorer=scorer,
                                     score_interval=interval, score_min_entries=min_entries)
    agent.ready.set()
    return agent


def wait_for(predicate, timeout=2.0):
    done = threading.Event()
    timer = threading.Timer(timeout, done.set)
    timer.start()
    while not done.is_set():
        if predicate():
            timer.cancel()
            return True
        time.sleep(0.01)
    return False


def test_loop_scores_user_speech_and_persists():
    scorer = FakeScorer()
    agent = make_agent(scorer)
    agent._record_transcript("user", "我负责了一个推荐系统项目")
    agent._score_thread = threading.Thread(target=agent._score_loop, daemon=True)
    agent._score_thread.start()
    assert wait_for(lambda: len(agent.live_scores) == 1)
    agent._stop_scoring()
    assert agent.archive.records[0][0] == "live_scores.jsonl"
    assert agent._scored_index == 1


def test_loop_skips_windows_without_enough_candidate_turns():
    scorer = FakeScorer()
    agent = make_agent(scorer, min_entries=2)
    agent._record_transcript("assistant", "请介绍一下自己")
    agent._score_thread = threading.Thread(target=agent._score_loop, daemon=True)
    agent._score_thread.start()
    time.sleep(0.1)
    agent._stop_scoring()
    assert scorer.calls == 0
    assert agent._scored_index == 0


def test_failed_window_is_retried_then_abandoned():
    scorer = FakeScorer(fail_times=3)
    agent = make_agent(scorer)
    agent._record_transcript("user", "你好")
    agent._score_thread = threading.Thread(target=agent._score_loop, daemon=True)
    agent._score_thread.start()
    assert wait_for(lambda: scorer.calls == 3)
    assert wait_for(lambda: agent._score_failures == 0 and agent._scored_index == 1)
    agent._stop_scoring()
```

- [ ] **Step 2: 运行确认失败**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_loop.py -v`
Expected: FAIL（`TypeError: __init__() got an unexpected keyword argument 'scorer'`）

- [ ] **Step 3: 实现线程**

`agent/realtime_interviewer.py`：

- `__init__` 接收新参数，初始化 `self.scorer`、`self.score_interval`、`self.score_min_entries`、`self.live_scores=[]`、`self._scored_index=0`、`self._score_failures=0`、`self._score_thread=None`。
- `start()` 在启动 `_run` 后，若 `self.scorer and self.score_interval > 0` 启动 `_score_loop` 守护线程。
- `_score_loop`：

```python
def _score_loop(self):
    while not self.closed.wait(self.score_interval):
        snapshot = self.transcript_snapshot()
        window = snapshot[self._scored_index:]
        if len([item for item in window if item.get("role") == "user"]) < self.score_min_entries:
            continue
        try:
            record = self.scorer.score_window(window, len(self.live_scores) + 1)
        except Exception as exc:
            self._score_failures += 1
            abandoned = self._score_failures >= 3
            self.emit("local.realtime_score_failed", {
                "index": len(self.live_scores) + 1,
                "error": str(exc),
                "abandoned": abandoned,
            })
            if abandoned:
                self._scored_index = len(snapshot)
                self._score_failures = 0
            continue
        self._score_failures = 0
        self._scored_index = len(snapshot)
        self.live_scores.append(record)
        self.archive.append_jsonl("live_scores.jsonl", record)
        self.emit("local.realtime_score", {"record": record})
```

- `_stop_scoring()`：`thread = self._score_thread`；若存在且不是当前线程，`thread.join(timeout=5)`；随后置 `None`。
- `_run` 的 `finally` 在 `self.closed.set()` 之后调用 `self._stop_scoring()`（放在 `_on_finished` 之前）。
- `close()` 在 `self.closed.set()` 之后调用 `self._stop_scoring()`。

- [ ] **Step 4: 运行测试确认通过**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_loop.py -v`
Expected: PASS（3 passed）

- [ ] **Step 5: 提交**

```bash
git add agent/realtime_interviewer.py tests/test_realtime_loop.py
git commit -m "feat: score interview transcript every interval"
```

---

### Task 4: 会话创建接线与开关状态

**Files:**
- Modify: `service/session.py`
- Modify: `service/session_creation.py`
- Test: `tests/test_realtime_loop.py` 追加、`tests/test_report_assembly.py`（新建）

**Interfaces:**
- Consumes: Task 2 `RealtimeScorer`、Task 1 `RealtimeScoringStatus`、`config.realtime_scoring_enabled`。
- Produces:
  - `SessionState.create(config, *, scorer=None, score_interval=0, score_min_entries=2)`
  - `create_voice_session` 返回的 `CreateVoiceSessionResponse.realtime_scoring` 正确反映开关。

- [ ] **Step 1: 写失败的接线测试**

`tests/test_report_assembly.py`：

```python
import config


def test_realtime_scoring_disabled_without_jev_config(monkeypatch):
    monkeypatch.setattr(config, "REALTIME_SCORE_INTERVAL_SECONDS", 60)
    monkeypatch.setattr(config, "JEV_URL", "")
    monkeypatch.setattr(config, "JEV_MODEL", "")
    monkeypatch.setattr(config, "jev_api_key", lambda: "")
    assert config.realtime_scoring_enabled() is False


def test_realtime_scoring_disabled_when_interval_zero(monkeypatch):
    monkeypatch.setattr(config, "REALTIME_SCORE_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(config, "JEV_URL", "u")
    monkeypatch.setattr(config, "JEV_MODEL", "m")
    monkeypatch.setattr(config, "jev_api_key", lambda: "k")
    assert config.realtime_scoring_enabled() is False
```

（说明：`create_voice_session` 需要真实归档与 STATE，完整调用放到 Task 6 的端到端测试；本任务先锁定“配置缺失即关闭”的纯函数行为，以及 STATE 透传参数。）

再追加一个透传测试到 `tests/test_realtime_loop.py`：

```python
def test_state_create_passes_scorer_to_agent(monkeypatch):
    from service.session import SessionState
    captured = {}

    class FakeAgent:
        id = "c" * 32

        def __init__(self, config, *, archive, scorer=None, score_interval=0, score_min_entries=2, on_finished=None):
            captured["scorer"] = scorer
            captured["interval"] = score_interval
            captured["min_entries"] = score_min_entries

        def start(self):
            pass

    monkeypatch.setattr("service.session.RealtimeInterviewerAgent", FakeAgent)
    monkeypatch.setattr("service.session.SessionArchive.create", lambda archive_id: type("A", (), {"id": archive_id})())
    state = SessionState()
    scorer = object()
    state.create({"api_key": "k", "questions": [], "instructions": "i"}, scorer=scorer, score_interval=60, score_min_entries=2)
    assert captured == {"scorer": scorer, "interval": 60, "min_entries": 2}
```

- [ ] **Step 2: 运行确认失败**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_loop.py tests/test_report_assembly.py -v`
Expected: FAIL（`SessionState.create() got an unexpected keyword argument 'scorer'`）

- [ ] **Step 3: 实现接线**

`service/session.py` 的 `create` 增加三个关键字参数并原样传给 `RealtimeInterviewerAgent`。

`service/session_creation.py` 顶部导入 `JEV_MODEL, JEV_URL, REALTIME_SCORE_INTERVAL_SECONDS, REALTIME_SCORE_MIN_ENTRIES, jev_api_key, realtime_scoring_enabled`、`JEVClient`、`RealtimeScorer`。在 `STATE.create(...)` 之前：

```python
scorer = None
if realtime_scoring_enabled():
    scorer = RealtimeScorer(
        client=JEVClient(url=JEV_URL, model=JEV_MODEL),
        api_key=jev_api_key(),
        job_description=topic,
        candidate_resume=request.resume,
        evaluation_criteria=request.evaluation_criteria,
        min_entries=REALTIME_SCORE_MIN_ENTRIES,
    )
session = STATE.create(
    session_config,
    scorer=scorer,
    score_interval=REALTIME_SCORE_INTERVAL_SECONDS,
    score_min_entries=REALTIME_SCORE_MIN_ENTRIES,
)
return CreateVoiceSessionResponse(
    session_id=session.id,
    has_env_key=bool(env_api_key()),
    realtime_scoring=RealtimeScoringStatus(
        enabled=scorer is not None,
        interval=REALTIME_SCORE_INTERVAL_SECONDS if scorer else 0,
    ),
)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_realtime_loop.py tests/test_report_assembly.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add service/session.py service/session_creation.py tests/test_realtime_loop.py tests/test_report_assembly.py
git commit -m "feat: wire realtime scorer into voice sessions"
```

---

### Task 5: 面试后建议 Agent 与引用校验

**Files:**
- Create: `agent/post_interview_advisor.py`
- Test: `tests/test_advice.py`

**Interfaces:**
- Consumes: `LLMClient.run_structured`、`InterviewTranscriptEntry`、`InterviewEvaluationReport`、`InterviewAdvice/AdviceItem/AdviceQuote`。
- Produces:
  - `InterviewAdviceOutput(summary, strengths, improvements, next_steps)`
  - `validate_citations(items, transcript, *, max_per_item=2, max_chars=120) -> tuple[list[AdviceItem], int]`
  - `format_transcript(transcript: list[InterviewTranscriptEntry]) -> str`
  - `PostInterviewAdvisor(llm_client, *, timeout_seconds=60)`，方法 `generate(*, job_description, candidate_resume, transcript, report, timeout_seconds=None) -> InterviewAdvice`（`None` 时用实例默认值）

- [ ] **Step 1: 写失败的测试**

`tests/test_advice.py`：

```python
from agent.post_interview_advisor import (
    InterviewAdviceOutput,
    PostInterviewAdvisor,
    validate_citations,
)
from models import AdviceItem, AdviceQuote, InterviewAdvice, InterviewTranscriptEntry, InterviewEvaluationReport


class FakeLLM:
    def __init__(self, output):
        self.output = output
        self.model = "fake-model"
        self.prompts = []

    def run_structured(self, *, name, instructions, output_type, prompt="", input_content=None):
        self.prompts.append(prompt)
        return self.output


TRANSCRIPT = [
    InterviewTranscriptEntry(role="user", text="我在上一家公司负责推荐系统的排序模块，点击率提升了 12%。", ts="2026-12-10T10:01:00Z"),
    InterviewTranscriptEntry(role="assistant", text="请具体说说你负责的部分。", ts="2026-12-10T10:01:05Z"),
]


def test_validate_citations_keeps_only_candidate_quotes_and_backfills_ts():
    items = [AdviceItem(
        title="项目证据具体",
        detail="能说明个人贡献和结果",
        quotes=[
            AdviceQuote(ts="", text="点击率提升了 12%"),
            AdviceQuote(ts="", text="请具体说说你负责的部分。"),
            AdviceQuote(ts="", text="完全编造的一句话"),
        ],
    )]
    kept, dropped = validate_citations(items, TRANSCRIPT)
    assert dropped == 2
    assert kept[0].quotes == [AdviceQuote(ts="2026-12-10T10:01:00Z", text="点击率提升了 12%")]


def test_validate_citations_limits_quotes_per_item():
    item = AdviceItem(title="t", detail="d", quotes=[
        AdviceQuote(ts="", text="排序模块"),
        AdviceQuote(ts="", text="点击率提升了 12%"),
    ])
    kept, dropped = validate_citations([item], TRANSCRIPT, max_per_item=1)
    assert len(kept[0].quotes) == 1
    assert dropped == 1


def test_generate_returns_available_advice_with_model_name():
    output = InterviewAdviceOutput(
        summary="整体有项目经验，但证据不够量化。",
        improvements=[AdviceItem(title="补充量化结果", detail="缺少指标口径", action="补充前后对比", quotes=[AdviceQuote(ts="", text="排序模块")])],
    )
    advisor = PostInterviewAdvisor(FakeLLM(output))
    advice = advisor.generate(
        job_description="推荐算法工程师",
        candidate_resume="简历",
        transcript=TRANSCRIPT,
        report=InterviewEvaluationReport(),
    )
    assert advice.available is True
    assert advice.evidence_basis == "transcript_only"
    assert advice.improvements[0].quotes[0].ts == "2026-12-10T10:01:00Z"


def test_generate_degrades_when_llm_raises():
    class Broken:
        def run_structured(self, **kwargs):
            raise TimeoutError("model timeout")

    advice = PostInterviewAdvisor(Broken()).generate(
        job_description="", candidate_resume="", transcript=TRANSCRIPT,
        report=InterviewEvaluationReport(), timeout_seconds=1,
    )
    assert advice.available is False
    assert "timeout" in advice.error


def test_format_transcript_labels_roles():
    text = __import__("agent.post_interview_advisor", fromlist=["format_transcript"]).format_transcript(TRANSCRIPT)
    assert "候选人" in text and "面试官" in text
    assert "2026-12-10T10:01:00Z" in text
```

- [ ] **Step 2: 运行确认失败**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_advice.py -v`
Expected: FAIL（`ModuleNotFoundError: agent.post_interview_advisor`）

- [ ] **Step 3: 实现建议 Agent**

`agent/post_interview_advisor.py`：

- `InterviewAdviceOutput(BaseModel)` 四个字段，默认空列表。
- `format_transcript`：每行 `[{ts}] {候选人|面试官}: {text}`。
- `validate_citations`：
  - 只遍历 `role == "user"` 条目；
  - 用 `"".join(text.split())` 归一化，quote 同样归一化后做子串匹配；
  - 命中后输出 `AdviceQuote(ts=entry.ts or "", text=原文片段)`，片段取 `quote.strip()[:120]`；未命中计数丢弃；
  - 每条 `AdviceItem` 最多保留 `max_per_item` 条，超出计入 dropped。
- `PostInterviewAdvisor.generate`：
  - 拼 prompt：JD、简历、评分摘要（`report.jev.available` 时列 5 维分与 overall；否则写「评分不可用，仅依据转写」）、完整转写。
  - `instructions` 明确：只基于证据、不推断敏感属性、练习非录用结论、每条建议尽量引用候选人原话（逐字摘录）、优势/改进/下一步各不超过 3 条。
  - 用 `concurrent.futures.ThreadPoolExecutor(max_workers=1)` 调 `run_structured(name="interview_advisor", output_type=InterviewAdviceOutput, ...)`，`future.result(timeout=timeout_seconds)`；`finally` 中必须 `executor.shutdown(wait=False)`，否则上下文管理器会在超时后继续等待挂住的线程，超时形同虚设。
  - 成功：`validate_citations` 三个列表，构造 `InterviewAdvice(available=True, evidence_basis="full" if report.jev and report.jev.available else "transcript_only", model=llm_client.model, ...)`。
  - 任何异常：返回 `InterviewAdvice(available=False, evidence_basis="transcript_only", error=str(exc))`。

- [ ] **Step 4: 运行测试确认通过**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_advice.py -v`
Expected: PASS（5 passed）

- [ ] **Step 5: 提交**

```bash
git add agent/post_interview_advisor.py tests/test_advice.py
git commit -m "feat: add post-interview advice agent with citation checks"
```

---

### Task 6: 评估流程附加实时分与建议

**Files:**
- Modify: `service/evaluation.py`
- Modify: `service/summary.py`
- Test: `tests/test_report_assembly.py`

**Interfaces:**
- Consumes: Task 1 报告字段、Task 5 `PostInterviewAdvisor`、`storage.archive.SessionArchive.read_jsonl/read_json/write_json`。
- Produces:
  - `evaluate_interview` 返回的 `report.realtime_scores` 来自 `live_scores.jsonl`；
  - `report.advice` 来自已有 `advice.json` 或本次生成；
  - `summary.md` 含「实时分数趋势」与「面试建议」两节。

- [ ] **Step 1: 写失败的测试**

在 `tests/test_report_assembly.py` 追加（直接构造临时归档，不调网络）：

```python
import json
import threading

from agent.post_interview_advisor import PostInterviewAdvisor
from models import InterviewAdvice
from service.evaluation import evaluate_interview
from models import EvaluateInterviewRequest
from storage.archive import SessionArchive


class FakeAdvisor:
    def __init__(self, advice):
        self.advice = advice
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        return self.advice


def make_archive(tmp_path, monkeypatch):
    monkeypatch.setattr("storage.archive.ARCHIVE_ROOT", tmp_path)
    archive = SessionArchive.create(None, {"status": "completed", "title": "测试面试"})
    archive.write_text("job_description.txt", "岗位")
    archive.write_text("resume.txt", "简历")
    archive.write_json("session_config.json", {"title": "测试面试", "questions": ["请自我介绍"], "evaluation_criteria": ""})
    archive.write_transcript([
        {"role": "user", "text": "你好", "ts": "2026-12-10T10:00:00Z"},
        {"role": "assistant", "text": "请自我介绍", "ts": "2026-12-10T10:00:05Z"},
    ])
    archive.write_json("report.json", {
        "overall_score": 70.0,
        "dimension_scores": [],
        "question_results": [{"question": "请自我介绍", "status": "answered", "score": 70.0}],
        "jev": {"available": True, "scores": {}, "answer_statuses": {}},
    })
    archive.append_jsonl("live_scores.jsonl", {
        "index": 1, "ts": "2026-12-10T10:01:00Z", "window_entries": 2,
        "scores": [{"key": "job_match", "label": "岗位匹配度", "score": 60.0}],
        "overall": 60.0, "comment": "本轮「岗位匹配度」偏弱", "comment_source": "template",
    })
    return archive


def test_evaluation_attaches_realtime_scores_and_advice(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch)
    advice = InterviewAdvice(available=True, summary="继续练习", evidence_basis="transcript_only")
    fake = FakeAdvisor(advice)
    monkeypatch.setattr("service.evaluation.build_advisor", lambda: fake)
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.realtime_scores[0].overall == 60.0
    assert result.answers.advice.summary == "继续练习"
    assert fake.calls == 1
    assert archive.read_json("advice.json")["summary"] == "继续练习"
    assert "面试建议" in archive.read_text("summary.md")


def test_evaluation_reuses_existing_advice(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch)
    archive.write_json("advice.json", {"available": True, "summary": "已存在"})
    fake = FakeAdvisor(InterviewAdvice(available=True, summary="不应调用"))
    monkeypatch.setattr("service.evaluation.build_advisor", lambda: fake)
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.advice.summary == "已存在"
    assert fake.calls == 0


def test_advice_is_generated_outside_archive_lock(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch)
    acquired = []

    class LockProbeAdvisor:
        def generate(self, **kwargs):
            def probe():
                got = archive._lock.acquire(timeout=1.0)
                acquired.append(got)
                if got:
                    archive._lock.release()
            thread = threading.Thread(target=probe)
            thread.start()
            thread.join()
            return InterviewAdvice(available=True, summary="ok")

    monkeypatch.setattr("service.evaluation.build_advisor", lambda: LockProbeAdvisor())
    evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert acquired == [True]
```

另加一个“建议失败不影响报告”的测试：

```python
def test_evaluation_survives_advisor_failure(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch)

    class BrokenAdvisor:
        def generate(self, **kwargs):
            return InterviewAdvice(available=False, error="model down")

    monkeypatch.setattr("service.evaluation.build_advisor", lambda: BrokenAdvisor())
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.advice.available is False
    assert result.answers.overall_score == 70.0
```

- [ ] **Step 2: 运行确认失败**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_report_assembly.py -v`
Expected: FAIL（`ImportError: cannot import name 'build_advisor'` / `AttributeError: advice`）

- [ ] **Step 3: 实现评估接线**

`service/evaluation.py`：

- 新增模块级工厂（无 key 时返回 `None`，让调用方与测试都不依赖真实密钥）：

```python
def build_advisor():
    from config import ADVICE_TIMEOUT_SECONDS, openai_env
    from agent.base.llm_client import LLMClient
    from agent.post_interview_advisor import PostInterviewAdvisor
    api_key, base_url, model = openai_env()
    if not api_key:
        return None
    return PostInterviewAdvisor(
        LLMClient(model=model, api_key=api_key, base_url=base_url),
        timeout_seconds=ADVICE_TIMEOUT_SECONDS,
    )
```

（`PostInterviewAdvisor` 构造函数已支持 `timeout_seconds`；Task 6 的 `build_advisor()` 用它传入 `ADVICE_TIMEOUT_SECONDS`，`generate` 不传超时参数时用实例值。Task 5 测试里的 `generate(..., timeout_seconds=1)` 仍可覆盖。）

- 报告构建块保持原逻辑，但在 `archive.write_json("report.json", report)` 之前：

```python
report.realtime_scores = [
    InterviewRealtimeScore.model_validate(item)
    for item in archive.read_jsonl("live_scores.jsonl")
]
```

- 归档锁内只做：读取/构建报告、附加实时分、写 `report.json`、读取已有 `advice.json`（必须用 `model_type=InterviewAdvice`，否则后续 `advice.available` 会在 dict 上崩）。
- 退出锁后：

```python
advice = existing_advice_or_none
advisor = build_advisor()
if advice is None and advisor is not None:
    advice = advisor.generate(
        job_description=archive.read_text("job_description.txt"),
        candidate_resume=archive.read_text("resume.txt"),
        transcript=transcript,
        report=report,
    )
if advice is not None:
    with archive.exclusive():
        if not archive.read_json("advice.json"):
            archive.write_json("advice.json", advice)
        report.advice = archive.read_json("advice.json", model_type=InterviewAdvice) or advice
        archive.write_json("report.json", report)
```

- 最后在锁内写 `summary.md`（传入含 `advice` 的 `report`）。
- `report` 为 None 且 JEV 不可用时，`assemble_interview_report` 仍会产出 `available=False` 的报告；建议照常生成。
- 不做旧档案补生成：`advice.json` 已存在则复用，不存在且本次评估才生成。

`service/summary.py` 追加：

- `## 实时分数趋势`：遍历 `report.realtime_scores`，每行 `- 第 N 分钟：{overall} 分 · {comment}`；无记录写「本次未产生实时分数」。
- `## 面试建议`：`report.advice` 为 None 写「未生成」；`available=False` 写原因；可用时写 summary、优势、改进、下一步，每条引用写成 `> {ts} · “{text}”`；`evidence_basis == "transcript_only"` 时加一句「本次无可用 JEV 分数，建议仅依据转写」。

- [ ] **Step 4: 运行测试确认通过**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests/test_report_assembly.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add service/evaluation.py service/summary.py tests/test_report_assembly.py
git commit -m "feat: attach realtime scores and advice to report"
```

---

### Task 7: 前端实时分数卡、趋势图、建议与历史详情

**Files:**
- Modify: `static/index.html`
- Create: `static/js/report-render.js`
- Modify: `static/js/report.js`
- Modify: `static/js/history.js`
- Modify: `static/js/app.js`
- Modify: `static/style.css`

**Interfaces:**
- Consumes: 会话响应 `realtime_scoring`；SSE `local.realtime_score` / `local.realtime_score_failed`；报告字段 `realtime_scores`、`advice`。
- Produces: `window.InterviewReportRender = { renderLiveScoreCard, renderRealtimeTrend, renderAdvice }`。

- [ ] **Step 1: 写失败的 DOM 结构检查**

前端无测试框架；用构建/静态检查代替。先改 `static/index.html`：在 `call-qa-panel` 内、`#messages` 之前加入：

```html
<div id="liveScores" class="live-scores" hidden aria-live="polite">
  <div class="live-scores-head"><strong>实时评分</strong><span>每 60 秒更新</span></div>
  <div id="liveScoreCards" class="live-score-cards"></div>
</div>
```

并在 `report.js` 之前加入 `<script src="js/report-render.js"></script>`。

- [ ] **Step 2: 运行确认失败**

Run: `grep -n "report-render.js" static/index.html`
Expected: 无输出（脚本尚未加入）——先不加入，直接写模块再统一加。

- [ ] **Step 3: 实现共用渲染与接线**

`static/js/report-render.js`：

- `renderLiveScoreCard(record, container)`：创建 `article.live-score-card`，含标题「第 N 分钟 · 综合 X 分」、5 条维度分数条（复用 `dimension-row`/`dimension-meter` 类）、`p.dimension-comment` 评语、`span.live-score-tag` 标注「模板评语」；`container.prepend(card)`（最新在上）。
- `renderRealtimeTrend(report, parent)`：`report.realtime_scores` 为空返回 null；创建 `section.evaluation-section`，标题「实时分数趋势」，用内联 SVG（宽 100%、高 120）画 polyline，x 按序号均分、y 按 0–100 映射；下方列出每分钟综合分与评语。
- `renderAdvice(report, parent)`：`report.advice` 为空返回 null；`available=false` 显示原因；可用时显示 summary、优势/改进/下一步三个列表，每项 `title`、`detail`、`action`，引用渲染为 `blockquote`：`{ts} · “{text}”`；`evidence_basis === "transcript_only"` 时加提示「本次无可用 JEV 分数，建议仅依据转写」。

`static/js/report.js` 的 `render` 末尾（`report-caveat` 之前）调用：

```js
window.InterviewReportRender.renderRealtimeTrend(report, root);
window.InterviewReportRender.renderAdvice(report, root);
```

`static/js/history.js` 的 `renderHistoryDetail` 在最终评价 `section` 内追加同样两个调用（`parent=section`）。

`static/js/app.js`：

- `els` 增加 `liveScores: $("liveScores"), liveScoreCards: $("liveScoreCards")`。
- 会话创建成功后：
```js
const liveEnabled = Boolean(data.realtime_scoring && data.realtime_scoring.enabled);
els.liveScores.hidden = !liveEnabled;
els.liveScoreCards.replaceChildren();
```
- SSE 分支（`local.closed` 之前）：
```js
if (msg.type === "local.realtime_score") {
  els.liveScores.hidden = false;
  window.InterviewReportRender.renderLiveScoreCard(msg.record, els.liveScoreCards);
}
if (msg.type === "local.realtime_score_failed") {
  els.liveScores.hidden = false;
  addSystemMsg(msg.abandoned ? "实时评分已暂停，面试继续。" : "实时评分暂不可用，下一分钟重试。");
}
```
- `setStatus` 等处不额外改动。

`static/style.css` 追加 `.live-scores`、`.live-score-card`、`.live-score-tag`、`.realtime-trend`、`.advice-*`、`.advice-quote` 样式，沿用现有卡片/圆角/浅色边框变量。

- [ ] **Step 4: 验证页面脚本可加载**

Run: `node --check static/js/report-render.js && node --check static/js/report.js && node --check static/js/history.js && node --check static/js/app.js`
Expected: 四条命令均无输出、退出码 0。

再用临时静态服务检查引用顺序：

Run: `grep -n "js/" static/index.html`
Expected: `report-render.js` 出现在 `report.js` 与 `history.js` 之前。

- [ ] **Step 5: 提交**

```bash
git add static/index.html static/js/report-render.js static/js/report.js static/js/history.js static/js/app.js static/style.css
git commit -m "feat: show live scores, trend and advice in UI"
```

---

### Task 8: 文档、全量验证与清理

**Files:**
- Modify: `AGENTS.md`
- Modify: `.gitignore`（如 Task 1 未覆盖）
- Verify: 全部测试与真实接口降级路径

**Interfaces:**
- Consumes: 前七个任务。
- Produces: 可运行、可提交的最终状态。

- [ ] **Step 1: 更新 `AGENTS.md`**

在「Important implementation details」追加：

- 实时评分：每 `REALTIME_SCORE_INTERVAL_SECONDS` 秒取新增转写窗口，1 次 JEV 出 5 维，模板评语，写 `live_scores.jsonl` 并经 SSE `local.realtime_score` 推送；窗口内候选人轮次不足 `REALTIME_SCORE_MIN_ENTRIES` 时跳过。
- 实时评分失败只发 `local.realtime_score_failed`，不推进窗口；连续 3 次后放弃该窗口。
- 面试后建议：`PostInterviewAdvisor` 用 `OPENAI_*` 生成结构化建议；引用只接受候选人原话并由程序校验回填 `ts`；建议在归档锁外生成，超时不阻塞报告。
- 报告字段：`report.realtime_scores` 与 `report.advice` 同时通过 `/api/extract` 和 `/api/history/<id>` 返回。

- [ ] **Step 2: 全量测试**

Run: `/opt/anaconda3/envs/py312/bin/python -m pytest tests -v`
Expected: 全部 PASS（约 17 条）。

- [ ] **Step 3: 真实 JEV 窗口抽查（一次性）**

用本地 `.env` 的 `DASHSCOPE_API_KEY`、`JEV_URL`、`JEV_MODEL`，构造 6 条转写调用 `score_realtime`：

Run: `/opt/anaconda3/envs/py312/bin/python -c "from agent.realtime_scoring import RealtimeScorer; from agent.base.jev_client import JEVClient; from config import JEV_URL, JEV_MODEL, jev_api_key; s=RealtimeScorer(client=JEVClient(url=JEV_URL, model=JEV_MODEL), api_key=jev_api_key()); print(s.score_window([{'role':'user','text':'我负责推荐系统的排序模块，点击率提升12%。','ts':'t'},{'role':'assistant','text':'请展开。','ts':'t'}], 1)['overall'])"`
Expected: 输出一个 0–100 的数字，或明确错误（不打印 key）。

- [ ] **Step 4: 启动服务做冒烟检查（可选但推荐）**

Run: `/opt/anaconda3/envs/py312/bin/python main_server.py --host 127.0.0.1 --port 8790`（后台）
Expected: 服务启动无异常；`curl -s http://127.0.0.1:8790/api/history` 返回 `{"ok": true, ...}`。

- [ ] **Step 5: 清理缓存并提交**

```bash
git rm -r --cached __pycache__ agent/__pycache__ api/__pycache__ models/__pycache__ router/__pycache__ service/__pycache__ storage/__pycache__ utils/__pycache__ 2>/dev/null || true
git rm --cached .env 2>/dev/null || true
git add AGENTS.md .gitignore
git add agent service models static tests config.py
git commit -m "docs: document realtime scoring and advice pipeline"
```

（若 `git rm --cached .env` 影响本地运行，`.env` 文件仍在磁盘上，只是不再提交。）

---

## Self-Review 记录

- 规格覆盖：实时评分（Task 2/3/4）、SSE 与卡片（Task 3/7）、模板评语（Task 2）、`live_scores.jsonl`（Task 3）、报告趋势（Task 6/7）、建议 Agent（Task 5/6）、引用校验（Task 5）、历史详情（Task 7）、降级（Task 4/6/7）、测试（每任务）。
- 类型一致性：`InterviewRealtimeScore` 在 Task 1 定义，Task 2 用 dict 构建、Task 6 用 `model_validate`；`PostInterviewAdvisor` 在 Task 5 定义，Task 6 通过 `build_advisor()` 注入。
- 已知取舍：Task 7 无前端自动化测试，以 `node --check` 与页面冒烟替代；这是项目现状，不新增构建链。
