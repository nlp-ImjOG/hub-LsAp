"""真实 API 冒烟测试：需要 .env 中配置 DASHSCOPE_API_KEY。

用法：
    python scripts/smoke_test.py
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import get_settings  # noqa: E402
from backend.schemas import ROUTE_LABELS  # noqa: E402
from backend.service import ChatService  # noqa: E402

SINGLE_CASES = [
    "今天天气怎么样？",
    "这款耳机支持降噪吗？",
    "买了两天就坏了怎么办？",
    "我的快递到哪了？",
    "怎么退货，运费谁出？",
]

MULTI_TURN_CASES = [
    "怎么退货，运费谁出？",
    "那退款要几天？",
]


def run_case(service: ChatService, session_id: str, question: str) -> None:
    result = service.chat(session_id, question)
    classification = result.classification

    print(f"\n用户：{question}")
    print(f"路由：{ROUTE_LABELS.get(result.route, result.route)}")
    if classification is not None:
        print(
            "Jev："
            f"购物相关概率={classification.shopping_probability:.2%}，"
            f"类型={classification.category}，"
            f"置信度={classification.category_confidence}"
        )
    else:
        print("Jev：未返回分类结果")
    if result.error:
        print(f"错误：{result.error}")
    print(f"助手：{result.reply}")


def main() -> int:
    settings = get_settings()
    if not settings.has_api_key:
        print("未配置 DASHSCOPE_API_KEY，请先复制 .env 为 .env 并填写。")
        return 1

    service = ChatService(settings)

    print("=" * 60)
    print("单轮用例（每个问题使用独立会话）")
    print("=" * 60)
    for question in SINGLE_CASES:
        run_case(service, uuid.uuid4().hex, question)

    print("\n" + "=" * 60)
    print("多轮用例（同一个会话）")
    print("=" * 60)
    session_id = uuid.uuid4().hex
    for question in MULTI_TURN_CASES:
        run_case(service, session_id, question)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
