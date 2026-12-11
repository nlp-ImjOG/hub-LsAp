"""One sequential background scorer per call, anchored to 60-second deadlines."""
import threading
import time

from agent.base.jev_client import JEVClient
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key
from models import ArchivedEvaluationRecord, JEVInterviewState
from utils.time import now_iso

from .report import assemble_interview_report


class LiveEvaluation:
    INTERVAL_SECONDS = 60

    def __init__(self, session):
        self.session = session
        self.last_user_count = 0

    def start(self):
        threading.Thread(target=self.run, daemon=True, name=f"live-score-{self.session.id[:8]}").start()

    def publish(self, record):
        # No network call runs with the transcript/archive lock held.
        if self.session.closed.is_set():
            return
        self.session.archive.append_jsonl("live_evaluations.jsonl", record)
        if not self.session.closed.is_set():
            self.session.emit("local.evaluation", {"evaluation": record.model_dump(mode="json")})

    def evaluate_tick(self, elapsed_seconds):
        session = self.session
        if session.closed.is_set():
            return
        snapshot = session.transcript_snapshot()
        record = ArchivedEvaluationRecord(ts=now_iso(), elapsed_seconds=elapsed_seconds,
                                          transcript_count=len(snapshot))
        user_count = sum(item["role"] == "user" for item in snapshot)
        if user_count <= self.last_user_count:
            record.status, record.message = "skipped", "暂无新增回答，保留上次阶段评分"
            self.publish(record)
            return
        self.last_user_count = user_count
        session.emit("local.evaluation", {"evaluation": record.model_copy(update={"status": "running", "message": "正在生成阶段评分"}).model_dump(mode="json")})
        try:
            result = PostInterviewEvaluator(
                client=JEVClient(url=JEV_URL, model=JEV_MODEL), api_key=jev_api_key(),
            ).evaluate(state=JEVInterviewState(
                phase="live", job_description=session.config.topic, candidate_resume=session.config.resume,
                evaluation_criteria=session.config.evaluation_criteria, transcript=snapshot,
            ), questions=session.config.questions, cancelled=session.closed.is_set)
            report = assemble_interview_report(session.config.questions, result)
            record.evaluation = report.model_dump(mode="json", exclude={"advice", "advice_status", "advice_error"})
            record.status = "failed" if result.error and not result.available else "completed"
            record.message = result.error or ("" if result.available else "当前回答证据不足，暂不评分")
        except Exception:
            record.status, record.message = "failed", "阶段评分失败，将在有新回答的下一周期重试"
        self.publish(record)

    def run(self):
        session = self.session
        while not session.established.wait(0.5):
            if session.closed.is_set():
                return
        deadline = session.established_at + self.INTERVAL_SECONDS
        while not session.closed.wait(max(0, deadline - time.monotonic())):
            try:
                self.evaluate_tick(round(deadline - session.established_at, 1))
                deadline += self.INTERVAL_SECONDS
                # Slow calls never overlap or cause a burst of catch-up requests.
                while deadline <= time.monotonic() and not session.closed.is_set():
                    self.publish(ArchivedEvaluationRecord(
                        ts=now_iso(), elapsed_seconds=round(deadline - session.established_at, 1),
                        status="skipped", message="上一轮评分耗时较长，本周期跳过",
                    ))
                    deadline += self.INTERVAL_SECONDS
            except Exception:
                # Persistence failures must not kill the audio session or spin the worker.
                deadline = time.monotonic() + self.INTERVAL_SECONDS
