"""购物问答机器人 — Streamlit 单页界面。"""

from __future__ import annotations

import uuid

import streamlit as st

from backend.config import get_settings
from backend.schemas import CATEGORY_LABELS, ROUTE_LABELS
from backend.service import ChatService

st.set_page_config(page_title="购物问答机器人", page_icon="🛒", layout="centered")

settings = get_settings()

if not settings.has_api_key:
    st.title("🛒 购物问答机器人")
    st.error("未检测到 `DASHSCOPE_API_KEY`，无法调用 Jev 决策模型和 Qwen 聊天模型。")
    st.markdown(
        "请复制 `.env` 为 `.env`，填入千问AI平台的 API Key："
    )
    st.code("DASHSCOPE_API_KEY=sk-你的Key", language="bash")
    st.stop()


@st.cache_resource(show_spinner=False)
def get_service() -> ChatService:
    return ChatService(settings)


service = get_service()

if "session_id" not in st.session_state:
    st.session_state.session_id = uuid.uuid4().hex
if "history" not in st.session_state:
    st.session_state.history = []


def render_meta(meta: dict | None) -> None:
    """展示分类详情：是否购物、类型、置信度、概率、耗时。"""

    if not meta:
        return

    classification = meta.get("classification")
    route = meta.get("route", "")
    error = meta.get("error")

    with st.expander("分类详情", expanded=False):
        if classification:
            probability = classification["shopping_probability"]
            threshold = classification["threshold"]
            st.markdown(
                f"- 购物相关概率：**{probability:.2%}**（阈值 {threshold:.0%}）"
            )

            if classification.get("is_shopping"):
                category = classification.get("category")
                category_label = CATEGORY_LABELS.get(category, category or "—")
                confidence = classification.get("category_confidence")
                confidence_text = (
                    f"{confidence:.2%}" if confidence is not None else "—"
                )
                st.markdown(
                    f"- 问题类型：**{category_label}**（置信度 {confidence_text}）"
                )

                probabilities = classification.get("category_probabilities") or {}
                if probabilities:
                    ordered = sorted(
                        probabilities.items(), key=lambda item: item[1], reverse=True
                    )
                    detail = " · ".join(
                        f"{CATEGORY_LABELS.get(key, key)} {value:.1%}"
                        for key, value in ordered
                    )
                    st.markdown(f"- 各类别概率：{detail}")
            else:
                st.markdown("- 问题类型：未采用（非购物问题）")

            latency = classification.get("latency_ms")
            if latency is not None:
                st.markdown(f"- Jev 耗时：{latency:.0f} ms")
        else:
            st.markdown("- 分类结果：**未获得**")

        st.markdown(f"- 路由：**{ROUTE_LABELS.get(route, route)}**")
        if error:
            st.markdown(f"- 错误：`{error}`")


with st.sidebar:
    st.header("配置")
    st.caption(f"Jev 模型：`{settings.jev_model}`")
    st.caption(f"回复模型：`{settings.qwen_model}`")
    st.caption(f"购物判定阈值：{settings.jev_shopping_threshold:.0%}")
    if st.button("清空会话", use_container_width=True):
        st.session_state.session_id = uuid.uuid4().hex
        st.session_state.history = []
        st.rerun()
    st.divider()
    st.caption("非购物问题固定回答「不知道」。")

st.title("🛒 购物问答机器人")
st.caption("先由 Jev 判断是否购物相关并分类，再交给售前 / 售后 / 物流 / 退换货 Agent 回复。")

for item in st.session_state.history:
    with st.chat_message(item["role"]):
        st.markdown(item["content"])
        if item["role"] == "assistant":
            render_meta(item.get("meta"))

prompt = st.chat_input("输入购物相关问题，例如：这款耳机支持降噪吗？")
if prompt:
    st.session_state.history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("正在判断问题类型并生成回复..."):
            result = service.chat(st.session_state.session_id, prompt)
        st.markdown(result.reply)
        meta = result.model_dump()
        render_meta(meta)

    st.session_state.history.append(
        {"role": "assistant", "content": result.reply, "meta": meta}
    )
