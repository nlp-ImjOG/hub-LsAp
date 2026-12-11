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


import threading

from models import (
    CreateVoiceSessionRequest,
    EvaluateInterviewRequest,
    InterviewAdvice,
    JEVNormalizedAnswerStatus,
    JEVNormalizedScore,
    JEVResult,
)
from service.evaluation import evaluate_interview
from service.session_creation import create_voice_session
from storage.archive import SessionArchive


class FakeAdvisor:
    def __init__(self, advice):
        self.advice = advice
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        return self.advice


class FakeEvaluator:
    def __init__(self, **kwargs):
        pass

    def evaluate(self, *, state, questions):
        return JEVResult(
            available=True,
            scores={"job_match": JEVNormalizedScore(score=70.0), "overall": JEVNormalizedScore(score=68.0)},
            answer_statuses={"q1": JEVNormalizedAnswerStatus(status="answered")},
        )


def make_archive(tmp_path, monkeypatch, *, with_report=True):
    monkeypatch.setattr("storage.archive.ARCHIVE_ROOT", tmp_path)
    archive = SessionArchive.create(None, {"status": "completed", "title": "测试面试"})
    archive.write_text("job_description.txt", "岗位")
    archive.write_text("resume.txt", "简历")
    archive.write_json("session_config.json", {
        "title": "测试面试",
        "questions": ["请自我介绍"],
        "evaluation_criteria": "",
    })
    archive.write_transcript([
        {"role": "user", "text": "你好", "ts": "2026-12-10T10:00:00Z"},
        {"role": "assistant", "text": "请自我介绍", "ts": "2026-12-10T10:00:05Z"},
    ])
    if with_report:
        archive.write_json("report.json", {
            "overall_score": 70.0,
            "dimension_scores": [],
            "question_results": [{"question": "请自我介绍", "status": "answered", "score": 70.0}],
            "jev": {"available": True, "scores": {}, "answer_statuses": {}},
        })
    archive.append_jsonl("live_scores.jsonl", {
        "index": 1,
        "ts": "2026-12-10T10:01:00Z",
        "window_entries": 2,
        "scores": [{"key": "job_match", "label": "岗位匹配度", "score": 60.0}],
        "overall": 60.0,
        "comment": "本轮「岗位匹配度」偏弱",
        "comment_source": "template",
    })
    return archive


def test_old_archive_gets_realtime_scores_but_no_backfilled_advice(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch)
    fake = FakeAdvisor(InterviewAdvice(available=True, summary="不应调用"))
    monkeypatch.setattr("service.evaluation.build_advisor", lambda: fake)
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.realtime_scores[0].overall == 60.0
    assert result.answers.advice is None
    assert fake.calls == 0
    assert archive.read_json("advice.json") is None


def test_new_report_generates_advice(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch, with_report=False)
    advice = InterviewAdvice(available=True, summary="继续练习", evidence_basis="transcript_only")
    fake = FakeAdvisor(advice)
    monkeypatch.setattr("service.evaluation.PostInterviewEvaluator", FakeEvaluator)
    monkeypatch.setattr("service.evaluation.build_advisor", lambda: fake)
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.realtime_scores[0].overall == 60.0
    assert result.answers.advice.summary == "继续练习"
    assert fake.calls == 1
    assert archive.read_json("advice.json")["summary"] == "继续练习"
    assert archive.read_json("report.json")["advice"]["summary"] == "继续练习"
    assert archive.read_json("report.json")["realtime_scores"][0]["overall"] == 60.0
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
    archive = make_archive(tmp_path, monkeypatch, with_report=False)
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

    monkeypatch.setattr("service.evaluation.PostInterviewEvaluator", FakeEvaluator)
    monkeypatch.setattr("service.evaluation.build_advisor", lambda: LockProbeAdvisor())
    evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert acquired == [True]


def test_evaluation_survives_advisor_failure(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch, with_report=False)
    monkeypatch.setattr("service.evaluation.PostInterviewEvaluator", FakeEvaluator)

    class BrokenAdvisor:
        def generate(self, **kwargs):
            return InterviewAdvice(available=False, error="model down")

    monkeypatch.setattr("service.evaluation.build_advisor", lambda: BrokenAdvisor())
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.advice.available is False
    assert result.answers.overall_score == 70.0


def test_new_report_without_openai_key_records_unavailable_advice(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch, with_report=False)
    monkeypatch.setattr("service.evaluation.PostInterviewEvaluator", FakeEvaluator)
    monkeypatch.setattr("service.evaluation.build_advisor", lambda: None)
    result = evaluate_interview(EvaluateInterviewRequest(session_id=archive.id))
    assert result.answers.advice.available is False
    assert "OPENAI_API_KEY" in result.answers.advice.error
    assert archive.read_json("advice.json")["available"] is False


def test_create_voice_session_uses_archived_context(tmp_path, monkeypatch):
    archive = make_archive(tmp_path, monkeypatch)
    archive.update_metadata(status="prepared")
    archive.write_text("job_description.txt", "归档岗位")
    archive.write_text("resume.txt", "归档简历")
    archive.write_text("evaluation_criteria.txt", "归档标准")
    captured = {}

    class FakeScorer:
        def __init__(self, **kwargs):
            captured["scorer"] = kwargs

    class FakeState:
        def create(self, config, **kwargs):
            captured["config"] = config
            captured["state"] = kwargs
            return type("Session", (), {"id": "x" * 32})()

    monkeypatch.setattr("service.session_creation.env_api_key", lambda: "voice-key")
    monkeypatch.setattr("service.session_creation.realtime_scoring_enabled", lambda: True)
    monkeypatch.setattr("service.session_creation.RealtimeScorer", FakeScorer)
    monkeypatch.setattr("service.session_creation.JEVClient", lambda **kwargs: object())
    monkeypatch.setattr("service.session_creation.STATE", FakeState())

    response = create_voice_session(CreateVoiceSessionRequest(
        archive_id=archive.id,
        questions=["请自我介绍"],
        opening="开场",
        closing="结束",
    ))
    assert captured["scorer"]["job_description"] == "归档岗位"
    assert captured["scorer"]["candidate_resume"] == "归档简历"
    assert captured["scorer"]["evaluation_criteria"] == "归档标准"
    assert captured["config"].topic == "归档岗位"
    assert captured["config"].resume == "归档简历"
    assert captured["config"].evaluation_criteria == "归档标准"
    assert response.realtime_scoring.enabled is True
