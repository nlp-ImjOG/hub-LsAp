"""管理单场实时语音会话、上游连接、前端事件队列与完整转写。"""
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4

from agent.realtime_interviewer_prompt import DEFAULT_INSTRUCTIONS
from models import DuplexSessionConfig, InterviewTranscriptEntry, SessionEvent

from config import (
    AUDIO_IDLE_SECONDS,
    MAX_CALL_GRACE_SECONDS,
    MAX_CALL_SECONDS,
)
from api.doubao import DoubaoSeeduplexClient, WebSocketError
from utils.time import now_iso


ASR_PREFIX = "conversation.item.input_audio_transcription."
ASR_EVENTS = {ASR_PREFIX + kind for kind in ("started", "delta", "completed", "failed")}
ASR_IDLE_SECONDS = 12
ASR_COMMIT_GRACE_SECONDS = 4


@dataclass
class CandidateTranscription:
    deadline: float
    turn_id: str = field(default_factory=lambda: uuid4().hex)
    text: str = ""
    committed: bool = False
    archive_index: int | None = None
    done: threading.Event = field(default_factory=threading.Event)


class TranscriptArchive(Protocol):
    """Minimal persistence contract required by one live interviewer session."""

    id: str

    def update_metadata(self, **updates): ...

    def write_transcript(self, transcript): ...


class RealtimeInterviewerAgent:
    """将浏览器音频接入上游 Seeduplex，并在后台线程持续处理双向事件。"""

    def __init__(self, config, *, archive: TranscriptArchive, on_started=None, on_finished=None):
        self.config = DuplexSessionConfig.model_validate(config)
        self.id = str(self.config.archive_id or archive.id)
        self.archive = archive
        self.events = queue.Queue()
        self.transcript: list[InterviewTranscriptEntry] = []
        self._transcript_completed_at: list[float] = []
        self.transcript_lock = threading.RLock()
        self.client = None
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.started_at = time.time()
        self.last_audio_at = self.started_at
        self.muted = False
        self.close_reason = ""
        self.usage = {}
        self._on_started = on_started
        self._on_finished = on_finished
        self._candidate_transcriptions: dict[str, CandidateTranscription] = {}
        self._response_start = None
        self.archive.update_metadata(
            status="active",
            started_at=now_iso(),
            title=self.config.title,
            question_count=len(self.config.questions),
        )
        self.archive.write_transcript(self.transcript)

    def start(self):
        """在会话已登记到 SessionState 后启动上游接收和超时监控线程。"""
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        threading.Thread(target=self._watch, daemon=True).start()

    def emit(self, event_type, payload):
        """把上游或本地状态事件放入队列，由 SSE 请求线程转发给浏览器。"""
        event = SessionEvent(type=event_type, ts=time.time(), **payload)
        self.events.put(event.model_dump(mode="json", exclude_unset=True))

    def _record_transcript(self, role, text, timestamp=None, *, partial=False, replace_at=None):
        """追加一条有效转写，并在锁内同步更新归档，保证评估读取完整快照。"""
        text = str(text or "").strip()
        if not text:
            return
        entry = InterviewTranscriptEntry(role=role, text=text, ts=timestamp or now_iso())
        if partial:
            entry.partial = True
        with self.transcript_lock:
            if replace_at is None:
                replace_at = len(self.transcript)
                self.transcript.append(entry)
                self._transcript_completed_at.append(time.monotonic())
            else:
                previous = self.transcript[replace_at]
                entry.ts = previous.ts
                self.transcript[replace_at] = entry
            self.archive.write_transcript(list(self.transcript))
        return replace_at

    def _pending_candidate_transcription(self):
        return next(
            (turn for turn in reversed(self._candidate_transcriptions.values()) if not turn.done.is_set()),
            None,
        )

    def _mark_candidate_committed(self):
        with self.transcript_lock:
            turn = self._pending_candidate_transcription()
            if turn:
                turn.committed = True
                turn.deadline = min(turn.deadline, time.monotonic() + ASR_COMMIT_GRACE_SECONDS)
            return turn

    def _emit_candidate_transcription(self, turn, status, *, partial=False):
        self.emit("local.user_transcription", {
            "turn_id": turn.turn_id, "status": status, "text": turn.text, "partial": partial,
        })

    def _finish_candidate_transcription(self, turn, text, *, partial=False):
        if turn.done.is_set() and (partial or not text):
            return
        turn.text = text
        if text:
            turn.archive_index = self._record_transcript(
                "user", text, partial=partial, replace_at=turn.archive_index,
            )
        turn.done.set()
        self._emit_candidate_transcription(turn, "completed" if text else "unavailable", partial=bool(text and partial))

    def _handle_candidate_transcription(self, event):
        kind = event["type"].removeprefix(ASR_PREFIX)
        item_id = str(event.get("item_id") or "")
        now = time.monotonic()
        with self.transcript_lock:
            turn = self._candidate_transcriptions.get(item_id)
            pending = self._pending_candidate_transcription()
            if turn is None and item_id and pending is not None and pending is self._candidate_transcriptions.get(""):
                turn = self._candidate_transcriptions.pop("")
                self._candidate_transcriptions[item_id] = turn
            elif not item_id and kind != "started" and pending is not None:
                turn = pending
            if turn is None or (not item_id and kind == "started" and turn.done.is_set()):
                turn = CandidateTranscription(deadline=now + ASR_IDLE_SECONDS)
                self._candidate_transcriptions[item_id] = turn

            if kind == "completed":
                final = str(event.get("text") or event.get("transcript") or "").strip()
                self._finish_candidate_transcription(turn, final or turn.text, partial=not final)
            elif kind == "failed":
                self._finish_candidate_transcription(turn, turn.text, partial=True)
            elif not turn.done.is_set():
                if kind == "delta" and isinstance(event.get("delta"), str):
                    # Seeduplex sends the full current hypothesis, including revisions.
                    turn.text = event["delta"].strip() or turn.text
                if not turn.committed:
                    turn.deadline = now + ASR_IDLE_SECONDS
                self._emit_candidate_transcription(turn, "pending")

    def _settle_candidate_transcriptions(self, *, closing=False):
        with self.transcript_lock:
            now = time.monotonic()
            for turn in self._candidate_transcriptions.values():
                if not turn.done.is_set() and (closing or turn.deadline <= now):
                    self._finish_candidate_transcription(turn, turn.text, partial=True)

    def transcript_snapshot(self):
        """在锁内复制转写列表，避免评估期间与后台接收线程发生竞争。"""
        with self.transcript_lock:
            return [item.model_dump(mode="json", exclude_unset=True) for item in self.transcript]

    def completed_transcript(self, cutoff: float) -> list[InterviewTranscriptEntry]:
        """Copy completed turns through a monotonic scoring deadline."""
        with self.transcript_lock:
            return [
                item for item, completed_at in zip(self.transcript, self._transcript_completed_at)
                if completed_at <= cutoff
            ]

    def _run(self):
        """建立上游 WebSocket 会话，并将转写、用量和连接状态事件归档。"""
        try:
            self.client = DoubaoSeeduplexClient(api_key=self.config.api_key, connect_id=self.id)
            self.client.connect()
            self.emit("local.connected", {"session_id": self.id, "logid": self.client.response_header("X-Tt-Logid")})
            session_create = self.client.session_create_event(
                self.config,
                instructions=self.config.instructions or DEFAULT_INSTRUCTIONS,
            )
            self.emit("local.outgoing", {"event": session_create})
            self.client.send_event(session_create)
            self.started_at = self.last_audio_at = time.time()
            self.ready.set()
            # 由单一接收线程按上游顺序处理事件；HTTP 线程只负责发送控制/音频帧。
            confirmed = False
            while not self.closed.is_set():
                msg = self.client.receive_event()
                recv_at = time.time()
                self.emit("upstream.event", {"event": msg})
                mtype = msg.get("type")
                if mtype == "session.created":
                    if not confirmed:
                        confirmed = True
                        if self._on_started:
                            self._on_started(self, time.monotonic())
                    opening = self.config.opening.strip()
                    if opening:
                        self.speak(opening)
                if mtype in ASR_EVENTS:
                    self._handle_candidate_transcription(msg)
                if mtype == "input_audio_buffer.committed":
                    self._mark_candidate_committed()
                if mtype == "response.output_audio.started":
                    self._response_start = recv_at
                if mtype == "response.output_audio.done":
                    t0 = self._response_start
                    elapsed = f"{recv_at - t0:.2f}s" if t0 else "?"
                    print(f"[session {self.id[:8]}] response.audio.done elapsed={elapsed}", flush=True)
                    self._response_start = None
                # 只在文本片段完成时记入面试官转写，避免将流式增量重复保存；音频块仍只推给浏览器播放。
                if mtype == "response.output_text.done":
                    text = str(msg.get("text") or (msg.get("delta") or {}).get("text") or "").strip()
                    if text:
                        self._record_transcript("assistant", text, now_iso())
                if mtype == "response.done":
                    self._add_usage(msg.get("usage") or {})
                if mtype in ("session.closed", "error"):
                    if mtype == "error":
                        self.close_reason = self.close_reason or "upstream_error"
                        self.archive.update_metadata(status="failed", last_error=str(msg.get("message") or msg))
                    break
        except Exception as exc:
            if not self.closed.is_set():
                self.close_reason = self.close_reason or "upstream_error"
                self.archive.update_metadata(status="failed", last_error=str(exc))
                self.emit("local.error", {"message": str(exc)})
        finally:
            self.closed.set()
            self.ready.set()
            if self.client:
                self.client.close()
            self._settle_candidate_transcriptions(closing=True)
            duration = round(time.time() - self.started_at, 1)
            reason = self.close_reason or "upstream"
            self.archive.update_metadata(
                status="failed" if reason == "upstream_error" else "completed",
                ended_at=now_iso(),
                close_reason=reason,
                duration_seconds=duration,
                usage=self.usage,
                turn_count=len(self.transcript_snapshot()),
            )
            print(f"[session {self.id}] closed reason={reason} duration={duration}s usage={self.usage}", flush=True)
            # 先移出活动集合并放入短暂的终态事件缓存，再通知 SSE 消费者。
            if self._on_finished:
                self._on_finished(self)
            self.emit("local.closed", {"reason": reason, "duration": duration, "usage": self.usage})

    def _add_usage(self, usage, prefix=""):
        # 上游用量对象可能嵌套多层；压平成点分路径后累加，便于多轮响应统一归档。
        for key, value in usage.items():
            name = prefix + key
            if isinstance(value, dict):
                self._add_usage(value, name + ".")
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                self.usage[name] = self.usage.get(name, 0) + value

    def _watch(self):
        """服务端超时兜底：客户端失联、长时间无音频或通话超时均主动结束。"""
        self.ready.wait()
        while not self.closed.wait(1):
            self._settle_candidate_transcriptions()
            now = time.time()
            if now - self.started_at > MAX_CALL_SECONDS + MAX_CALL_GRACE_SECONDS:
                reason = "max_duration"
            elif not self.muted and now - self.last_audio_at > AUDIO_IDLE_SECONDS:
                reason = "audio_idle"
            else:
                continue
            self.emit("local.warning", {"message": f"服务端强制结束会话：{reason}"})
            self.close(reason)
            return

    def _wait_ready(self):
        self.ready.wait(timeout=30)

    def send_audio(self, audio_b64):
        """向上游追加一帧 Base64 PCM 音频，并刷新最近音频时间。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.append_audio(audio_b64)
        self.last_audio_at = time.time()

    def send_audio_bytes(self, audio):
        """向上游追加一帧二进制 PCM 音频，并刷新最近音频时间。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.append_audio_bytes(audio)
        self.last_audio_at = time.time()

    def set_muted(self, muted):
        """切换上行静音状态，停止发送音频帧并通知上游，不持续上传静音帧。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.set_muted(muted)
        self.muted = muted
        # 静音期间不会上传音频；切换状态时刷新计时，避免解除静音后立刻触发空闲超时。
        self.last_audio_at = time.time()

    def speak(self, text):
        """直接请求上游 TTS 播报固定文本，不触发模型生成回答。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.speak(text)
        self._record_transcript("assistant", text)

    def commit_audio(self):
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self._mark_candidate_committed()
        self.client.commit_audio()

    def send_text(self, text):
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.send_text(text)

    def close(self, reason="client"):
        if self.closed.is_set():
            return
        self.close_reason = self.close_reason or reason
        self._wait_ready()
        if reason == "client":
            turn = self._mark_candidate_committed()
            if turn:
                turn.done.wait(ASR_COMMIT_GRACE_SECONDS)
        if self.client:
            try:
                self.client.close_session()
            except (WebSocketError, OSError):
                pass
        self.closed.set()


