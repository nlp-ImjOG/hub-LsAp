"""Live scoring agent: score the in-progress transcript once per interval."""

import threading

from config import JEV_MODEL, JEV_URL, LIVE_SCORE_SECONDS, jev_api_key
from models import ArchivedEvaluationRecord, JEVInterviewState
from utils.time import now_iso

from .base.jev_client import JEVClient
from .post_interview_scoring import DIMENSION_LABELS, score_interview


class LiveInterviewEvaluator:
    """按固定间隔对当前转写做一次 JEV 维度打分，结果推给前端并写入归档。

    只评整体和五个能力维度：通话中逐题回答状态尚不完整，逐题判断留到面试结束的
    完整评估。计分依赖归档的 append_jsonl 和会话的 emit/snapshot/closed。
    """

    def __init__(
        self,
        *,
        archive,
        config,
        snapshot,
        emit,
        closed,
        interval=None,
        client=None,
        api_key=None,
    ):
        self.archive = archive
        self.config = config
        self._snapshot = snapshot
        self._emit = emit
        self._closed = closed
        self._interval = float(LIVE_SCORE_SECONDS if interval is None else interval)
        self._scored_entries = 0
        self._api_key = jev_api_key() if api_key is None else api_key
        self._client = client or JEVClient(url=JEV_URL, model=JEV_MODEL)

    def start(self):
        if self._interval <= 0 or not self._api_key:
            print(
                f"[session {self.config.archive_id[:8]}] live scoring disabled",
                flush=True,
            )
            return False
        threading.Thread(target=self._loop, daemon=True).start()
        return True

    def _loop(self):
        # 先等满一个间隔：开场阶段还没有可评的候选人回答。
        while not self._closed.wait(self._interval):
            self.score_once()

    def score_once(self):
        """对当前转写打一次分；没有新的候选人发言时跳过，避免对同一段转写重复计分。"""
        transcript = self._snapshot()
        if (
            not any(item.get("role") == "user" for item in transcript)
            or len(transcript) <= self._scored_entries
        ):
            return
        # 先记录已计分长度：本次请求失败也要等新内容再重试，避免每分钟重发同一份报文。
        self._scored_entries = len(transcript)
        result = score_interview(
            client=self._client,
            state=JEVInterviewState(
                job_description=self.config.topic,
                candidate_resume=self.config.resume,
                evaluation_criteria=self.config.evaluation_criteria,
                transcript=transcript,
            ),
            questions=[],
            statuses={},
            api_key=self._api_key,
        )
        dimensions = {
            label: result.scores[key].score
            for key, label in DIMENSION_LABELS.items()
            if key in result.scores
        }
        if not dimensions:
            print(
                f"[session {self.config.archive_id[:8]}] live scoring failed: "
                f"{'; '.join(result.errors) or 'no scores'}",
                flush=True,
            )
            return
        # 与最终报告一致：五维等权平均；JEV 独立综合分只在结束后做交叉验证。
        # 事件体不能带 ts：会话 emit 自己会填时间戳，重复传会报关键字参数冲突。
        evaluation = {
            "turn_count": len(transcript),
            "overall": round(sum(dimensions.values()) / len(dimensions), 1),
            "dimensions": dimensions,
            "error": "; ".join(result.errors),
        }
        self.archive.append_jsonl(
            "live_evaluations.jsonl",
            ArchivedEvaluationRecord(ts=now_iso(), evaluation=evaluation),
        )
        self._emit("local.live_score", evaluation)
