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
