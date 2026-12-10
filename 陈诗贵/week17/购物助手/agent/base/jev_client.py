"""JEV decision-model 的 HTTP 客户端：只做请求与响应校验，不含业务规则。"""
import json
import urllib.error
import urllib.request

from pydantic import ValidationError

from models import JEVQuestion, JEVRequest, JEVResponse


class JEVError(RuntimeError):
    """JEV 不可用（网络、鉴权、响应格式异常）时抛出。"""


class JEVClient:
    """向千问 JEV 兼容端点发送 choice/score 判定请求。"""

    def __init__(self, *, url: str, model: str, api_key: str, timeout: float = 30):
        self.url = url
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def decide(self, *, state: dict, questions: dict[str, JEVQuestion]) -> JEVResponse:
        """发送一次判定请求，返回校验后的响应；失败统一抛 JEVError。"""
        if not self.url or not self.model:
            raise JEVError("缺少 JEV_URL 或 JEV_MODEL 配置")
        if not self.api_key:
            raise JEVError("未配置 DASHSCOPE_API_KEY")

        payload = JEVRequest(model=self.model, state=state, questions=questions)
        body = json.dumps(
            payload.model_dump(mode="json", exclude_none=True), ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return JEVResponse.model_validate(json.loads(response.read().decode("utf-8")))
        except urllib.error.HTTPError as exc:
            detail = exc.read(800).decode("utf-8", errors="replace")
            raise JEVError(f"JEV 请求失败（HTTP {exc.code}）：{detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise JEVError(f"JEV 网络异常：{exc}") from exc
        except (json.JSONDecodeError, ValidationError) as exc:
            raise JEVError(f"JEV 响应格式异常：{exc}") from exc
