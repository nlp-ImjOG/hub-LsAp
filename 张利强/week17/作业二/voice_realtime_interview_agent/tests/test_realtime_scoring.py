import pytest

from agent.realtime_scoring import (
    RealtimeScoringError,
    RealtimeScorer,
    build_realtime_questions,
    build_realtime_record,
    score_realtime,
    template_comment,
)
from models import (
    CreateVoiceSessionResponse,
    InterviewEvaluationReport,
    InterviewRealtimeScore,
    JEVResponse,
)


class FakeClient:
    def __init__(self, answers):
        self.answers = answers
        self.calls = 0

    def request(self, *, state, questions, api_key):
        self.calls += 1
        assert set(questions) == {"job_match", "professional_skill", "evidence", "structure", "communication"}
        return JEVResponse(answers=self.answers), ""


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
