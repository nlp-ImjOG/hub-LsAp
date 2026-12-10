"""classifier 单元测试（mock HTTP，不依赖网络）。对应设计文档 §8.2 C1–C8。"""

import io
import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import pytest

import classifier
import config


def _bytes_response(payload: dict) -> io.BytesIO:
    return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


# ---- 请求构造 C1 / C2 ----

def test_c1_payload_structure():
    payload = classifier.build_payload("能换货吗")
    assert payload["model"] == config.DECISION_MODEL
    assert payload["state"]["user_input"] == "能换货吗"
    questions = payload["questions"]
    assert set(questions) == {"is_shopping", "category"}
    assert questions["is_shopping"]["type"] == "noul"
    assert questions["category"]["type"] == "choice"
    # choice criteria 恰为四类键（设计文档 D6：不加 other）
    assert set(questions["category"]["criteria"]) == {
        "pre_sale", "after_sale", "logistics", "return_exchange",
    }
    # ensure_ascii=False：中文直出
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "换货" in dumped


def test_c2_payload_unicode_and_quotes():
    payload = classifier.build_payload('带"引号"和 emoji 👍 的输入')
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")  # 不抛错
    assert "👍".encode("utf-8") in encoded


# ---- 响应解析 C3–C6 ----

def test_c3_parse_standard_and_request_inspection(canned_response):
    with patch.object(classifier, "urlopen", return_value=_bytes_response(canned_response)) as fake:
        result = classifier.classify_question("尺码大了能换吗")

    assert result.is_shopping == pytest.approx(0.93)
    assert result.category == "return_exchange"
    assert result.confidence == pytest.approx(0.87)
    assert result.request_id == "req-123"
    assert result.latency_ms == 320
    assert result.raw == canned_response

    # 校验实际发出的请求：URL、鉴权头、UTF-8 JSON body
    request = fake.call_args[0][0]
    assert request.full_url == config.DECISION_ENDPOINT
    assert request.headers["Authorization"].startswith("Bearer ")
    body = json.loads(request.data.decode("utf-8"))
    assert body["state"]["user_input"] == "尺码大了能换吗"
    assert body["questions"]["is_shopping"]["type"] == "noul"
    assert body["questions"]["category"]["type"] == "choice"


def test_c4_missing_is_shopping_defaults_zero(canned_response, capsys):
    canned_response["answers"].pop("is_shopping")
    with patch.object(classifier, "urlopen", return_value=_bytes_response(canned_response)):
        result = classifier.classify_question("hi")
    assert result.is_shopping == 0.0
    assert "is_shopping" in capsys.readouterr().out  # 告警可见


def test_c5_missing_confidence_is_none(canned_response):
    canned_response["answers"]["category"].pop("confidence")
    with patch.object(classifier, "urlopen", return_value=_bytes_response(canned_response)):
        result = classifier.classify_question("hi")
    assert result.confidence is None


def test_c6_category_outside_whitelist_parses(canned_response):
    canned_response["answers"]["category"]["choice"] = "other"
    with patch.object(classifier, "urlopen", return_value=_bytes_response(canned_response)):
        result = classifier.classify_question("hi")
    assert result.category == "other"  # 解析成功；路由层负责兜底（见 test_route R6）


# ---- 异常路径 C7 / C8 ----

def test_c7_http_error_wrapped():
    error = HTTPError(
        url="x", code=401, msg="Unauthorized", hdrs={},
        fp=io.BytesIO(b'{"error":"bad key"}'),
    )
    with patch.object(classifier, "urlopen", side_effect=error):
        with pytest.raises(classifier.ClassifierError) as exc_info:
            classifier.classify_question("hi")
    assert exc_info.value.status == 401
    assert "401" in str(exc_info.value)


def test_c8_network_error_wrapped():
    with patch.object(classifier, "urlopen", side_effect=URLError("connection refused")):
        with pytest.raises(classifier.ClassifierError) as exc_info:
            classifier.classify_question("hi")
    assert "网络异常" in str(exc_info.value)
