"""config 单元测试：阈值解析、fail-fast 校验。对应设计文档 §8.2 A4。"""

import importlib

import pytest

import config


def test_threshold_parsing(monkeypatch):
    monkeypatch.setenv("SHOPPING_THRESHOLD", "0.7")
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.8")
    reloaded = importlib.reload(config)
    assert reloaded.SHOPPING_THRESHOLD == pytest.approx(0.7)
    assert reloaded.CONFIDENCE_THRESHOLD == pytest.approx(0.8)
    importlib.reload(config)  # 恢复 .env 取值，避免影响其他用例


def test_validate_fail_fast_on_missing_key(monkeypatch):
    monkeypatch.setattr(config, "DASHSCOPE_API_KEY", None)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "openai-key")
    with pytest.raises(SystemExit, match="LLM_API_KEY"):
        config.validate()


def test_validate_fail_fast_on_missing_openai_key(monkeypatch):
    monkeypatch.setattr(config, "DASHSCOPE_API_KEY", "bailian-key")
    monkeypatch.setattr(config, "OPENAI_API_KEY", None)
    with pytest.raises(SystemExit, match="OPENAI_API_KEY"):
        config.validate()


def test_validate_passes_with_keys(monkeypatch):
    monkeypatch.setattr(config, "DASHSCOPE_API_KEY", "bailian-key")
    monkeypatch.setattr(config, "OPENAI_API_KEY", "openai-key")
    config.validate()  # 不抛异常即通过
