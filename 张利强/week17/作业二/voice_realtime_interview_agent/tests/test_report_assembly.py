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
