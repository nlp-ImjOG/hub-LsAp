"""Vision agent definition: prompt, model configuration and response parsing."""

import base64
import json
import logging
from io import BytesIO

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI
from PIL import Image

from app.config import settings
from app.schemas import RiskAssessment


SYSTEM_PROMPT = """你是楼道消防安全图像筛查助手。只依据图片中清楚可见的事实判断，不猜测被遮挡内容。
请判断图片是否为楼道、楼梯间或疏散通道，并按以下规则给出唯一风险等级：
- 高风险 high：楼道内有电动车、电瓶，飞线/违规充电，或明显直接起火风险。
- 中风险 medium：大量堆物明显影响通行，或大量纸箱、木家具等可燃物会阻碍疏散/助长火势。
- 低风险 low：有少量堆物但未明显影响通行，且未发现直接起火风险。
- 无隐患 none：属于楼道且干净、通行畅通，无明显堆物或充电风险。
- 非楼道 not_applicable：与楼道无关。scene 使用 non_corridor。
如果图片模糊、过暗、被遮挡或无法确认楼道场景，scene 使用 uncertain，needs_manual_review=true；不要把不确定情况说成无隐患。
高风险优先于其他等级。只将图片可见内容写入 evidence；建议应具体、简短且与风险相称。
confidence 是 0 到 1 的判断把握度。不要提供法律结论。"""

SYSTEM_PROMPT += """
必须返回一个 JSON 对象，且字段名严格使用以下键：
{"scene":"corridor|non_corridor|uncertain","risk_level":"none|low|medium|high|not_applicable","risk_label":"中文等级","summary":"简要判断","evidence":["可见证据"],"recommendations":["整改建议"],"confidence":0.0,"needs_manual_review":false}
不要使用 Markdown 代码块，不要在 JSON 前后添加解释文字。"""

LABELS = {
    "none": "无隐患",
    "low": "低风险",
    "medium": "中风险",
    "high": "高风险",
    "not_applicable": "非楼道",
}
logger = logging.getLogger(__name__)


def _as_string_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()][:8]
    return []


def _normalize_result(data: object) -> RiskAssessment:
    """Normalize common model variations; uncertain inputs require review."""
    if isinstance(data, dict):
        for key in ("result", "assessment", "analysis_result"):
            if isinstance(data.get(key), dict):
                data = data[key]
                break
    if not isinstance(data, dict):
        raise ValueError("模型结果不是 JSON 对象")

    raw_scene = str(data.get("scene", "")).strip().lower()
    scene_aliases = {
        "corridor": "corridor", "楼道": "corridor", "楼梯间": "corridor", "疏散通道": "corridor",
        "non_corridor": "non_corridor", "non-corridor": "non_corridor", "非楼道": "non_corridor", "其他": "non_corridor",
        "uncertain": "uncertain", "unknown": "uncertain", "无法确认": "uncertain", "不确定": "uncertain",
    }
    scene = scene_aliases.get(raw_scene, "uncertain")

    raw_level = str(data.get("risk_level", data.get("risk", data.get("risk_label", "")))).strip().lower()
    level_aliases = {
        "none": "none", "无隐患": "none", "无风险": "none",
        "low": "low", "低风险": "low",
        "medium": "medium", "中风险": "medium",
        "high": "high", "高风险": "high",
        "not_applicable": "not_applicable", "非楼道": "not_applicable",
    }
    risk_level = level_aliases.get(raw_level)
    needs_review = bool(data.get("needs_manual_review", data.get("manual_review", False)))
    if scene != "corridor":
        risk_level = "not_applicable"
        needs_review = needs_review or scene == "uncertain"
    elif risk_level not in {"none", "low", "medium", "high"}:
        scene = "uncertain"
        risk_level = "not_applicable"
        needs_review = True

    summary = data.get("summary", data.get("explanation", data.get("reason", "")))
    if not isinstance(summary, str) or not summary.strip():
        summary = "模型未提供明确判断，请人工复核图片。"
        needs_review = True

    confidence_value = data.get("confidence", data.get("confidence_score", 0.4))
    try:
        confidence = float(confidence_value)
        if confidence > 1 and confidence <= 100:
            confidence /= 100
        if not 0 <= confidence <= 1:
            raise ValueError("confidence 超出范围")
    except (TypeError, ValueError):
        confidence = 0.4
        needs_review = True

    return RiskAssessment(
        scene=scene,
        risk_level=risk_level,
        risk_label="无法确认" if scene == "uncertain" else LABELS[risk_level],
        summary=summary.strip(),
        evidence=_as_string_list(data.get("evidence", data.get("observations", []))),
        recommendations=_as_string_list(data.get("recommendations", data.get("suggestions", data.get("advice", [])))),
        confidence=confidence,
        needs_manual_review=needs_review or confidence < 0.45,
    )


class CorridorSafetyAgent:
    """Calls the configured vision model and returns a validated assessment."""

    def __init__(self) -> None:
        if not settings.deepseek_api_key:
            raise RuntimeError("服务端尚未配置 DEEPSEEK_API_KEY")
        self.client = OpenAI(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            timeout=settings.model_timeout_seconds,
            max_retries=0,
        )
        self.model = settings.deepseek_model

    def analyze(self, image: Image.Image) -> RiskAssessment:
        buffer = BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=88, optimize=True)
        image_url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "请按约定 JSON 字段分析这张楼道照片。"},
                            {"type": "image_url", "image_url": {"url": image_url}},
                        ],
                    },
                ],
                response_format={"type": "json_object"},
                temperature=0.1,
                max_tokens=900,
            )
        except APITimeoutError as exc:
            raise RuntimeError("模型请求超时，请稍后重试") from exc
        except APIConnectionError as exc:
            raise RuntimeError("无法连接 DeepSeek 服务，请检查网络或稍后重试") from exc
        except APIStatusError as exc:
            logger.warning(
                "DeepSeek API returned HTTP %s (request_id=%s)",
                exc.status_code,
                getattr(exc, "request_id", None),
            )
            if exc.status_code == 429:
                raise RuntimeError("模型服务繁忙或额度受限，请稍后重试") from exc
            raise RuntimeError(f"模型服务暂不可用（HTTP {exc.status_code}）") from exc

        content = response.choices[0].message.content if response.choices else None
        if not content:
            raise RuntimeError("模型未返回有效识别内容，请重试")
        try:
            clean_content = content.strip()
            if clean_content.startswith("```"):
                clean_content = clean_content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            data = json.loads(clean_content)
            result = _normalize_result(data)
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            logger.warning("Invalid model result structure (%s)", type(exc).__name__)
            raise RuntimeError("模型结果格式异常，请重试") from exc

        return result


def build_agent() -> CorridorSafetyAgent:
    return CorridorSafetyAgent()
