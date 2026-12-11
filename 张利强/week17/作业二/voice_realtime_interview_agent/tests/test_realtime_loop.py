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
    agent = RealtimeInterviewerAgent(
        spec,
        archive=MemoryArchive(),
        scorer=scorer,
        score_interval=interval,
        score_min_entries=min_entries,
    )
    agent.ready.set()
    return agent


def wait_for(predicate, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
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
    agent.closed.set()
    agent._stop_scoring()
    assert agent.archive.records[0][0] == "live_scores.jsonl"
    assert agent._scored_index == 1
    events = []
    while not agent.events.empty():
        events.append(agent.events.get_nowait())
    score_events = [item for item in events if item.get("type") == "local.realtime_score"]
    assert score_events
    assert "record" in score_events[0] and score_events[0]["record"]["index"] == 1


def test_loop_skips_windows_without_enough_candidate_turns():
    scorer = FakeScorer()
    agent = make_agent(scorer, min_entries=2)
    agent._record_transcript("assistant", "请介绍一下自己")
    agent._score_thread = threading.Thread(target=agent._score_loop, daemon=True)
    agent._score_thread.start()
    time.sleep(0.1)
    agent.closed.set()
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
    agent.closed.set()
    agent._stop_scoring()


def test_close_joins_the_scoring_thread():
    agent = make_agent(FakeScorer(), interval=60)
    agent._score_thread = threading.Thread(target=agent._score_loop, daemon=True)
    agent._score_thread.start()
    thread = agent._score_thread
    agent.close("test")
    assert not thread.is_alive()
    assert agent._score_thread is None
    assert agent.closed.is_set()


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
    monkeypatch.setattr(
        "service.session.SessionArchive.create",
        lambda archive_id: type("A", (), {"id": archive_id})(),
    )
    state = SessionState()
    scorer = object()
    state.create(
        {"api_key": "k", "questions": [], "instructions": "i"},
        scorer=scorer,
        score_interval=60,
        score_min_entries=2,
    )
    assert captured == {"scorer": scorer, "interval": 60, "min_entries": 2}
