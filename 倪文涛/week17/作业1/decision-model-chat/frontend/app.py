import copy
import uuid
from contextlib import closing

import streamlit as st

from frontend.api_client import ApiError, stream_chat

LABELS = {"presales": "售前", "aftersales": "售后", "logistics": "物流",
          "returns": "退换货", "non_shopping": "非购物", "clarify": "待澄清"}
EMPTY_CONTEXT = {"current_order_id": None, "pending_query": None}

st.set_page_config(page_title="Jev 购物助手", page_icon="🛍️", layout="centered")


def reset():
    st.session_state.turns = []
    st.session_state.context = copy.deepcopy(EMPTY_CONTEXT)
    st.session_state.pending = None


def submit(message):
    history = []
    for turn in st.session_state.turns:
        if turn.get("done"):
            history.extend([{"role": "user", "content": turn["payload"]["message"]},
                            {"role": "assistant", "content": turn["text"]}])
    payload = {"turn_id": uuid.uuid4().hex, "message": message, "history": history[-20:],
               "context": copy.deepcopy(st.session_state.context)}
    st.session_state.turns.append({"payload": payload, "text": "", "meta": None,
                                   "done": None, "error": None, "retryable": True})
    st.session_state.pending = len(st.session_state.turns) - 1


def retry(index):
    turn = st.session_state.turns[index]
    turn.update(text="", meta=None, done=None, error=None)
    st.session_state.pending = index


if "turns" not in st.session_state:
    reset()

busy = st.session_state.pending is not None
st.title("🛍️ Jev 购物助手")
st.caption("课程演示 · Jev 决策路由 · 四类服务 Agent · 流式回复")
st.info("提供通用购物建议；订单、物流和退换货查询均为演示数据，不执行真实交易。")

with st.sidebar:
    st.header("当前会话")
    st.button("新建会话", key="new_session", disabled=busy, on_click=reset, use_container_width=True)
    st.caption(f"当前示例订单：{st.session_state.context['current_order_id'] or '尚未选择'}")
    st.subheader("试着问问")
    examples = [
        ("👟 售前选购", "预算 500 元，想买日常跑步鞋，怎么选？"),
        ("🎧 售后排查", "新买的蓝牙耳机没有声音，怎么排查？"),
        ("🚚 查询物流", "DEMO1002 的快递到哪了？"),
        ("↩️ 退换货进度", "DEMO1004 的退换货处理到哪了？"),
        ("💬 非购物问题", "帮我写首诗。"),
    ]
    for i, (label, question) in enumerate(examples):
        st.button(label, key=f"example_{i}", disabled=busy, on_click=submit,
                  args=(question,), use_container_width=True)
    st.subheader("示例订单")
    for order_id, status in [("DEMO1001", "待发货"), ("DEMO1002", "运输中"),
                             ("DEMO1003", "已签收"), ("DEMO1004", "退换货中")]:
        st.button(f"{order_id} · {status}", key=order_id, disabled=busy, on_click=submit,
                  args=(f"查询 {order_id} 的订单详情",), use_container_width=True)
    st.caption("会话只保存在内存中，刷新页面可能清空历史。")

processed = False
for index, turn in enumerate(st.session_state.turns):
    with st.chat_message("user"):
        st.write(turn["payload"]["message"])
    with st.chat_message("assistant"):
        label = st.empty()
        if st.session_state.pending == index:
            label.caption("正在识别问题…")

            def text_chunks():
                with closing(stream_chat(turn["payload"])) as source:
                    for event, data in source:
                        if event == "meta":
                            turn["meta"] = data
                            label.caption(f"{LABELS[data['route']]} · {data['agent'] or '系统固定回复'} · 生成中")
                        elif event == "delta":
                            turn["text"] += data["text"]
                            yield data["text"]
                        elif event == "done":
                            turn["done"] = data
                            st.session_state.context = copy.deepcopy(data["context"])

            try:
                st.write_stream(text_chunks())
            except ApiError as exc:
                turn.update(error=str(exc), retryable=exc.retryable)
            except Exception:
                turn.update(error="页面处理异常，当前回复未完成，请重试。", retryable=True)
            finally:
                st.session_state.pending = None
            processed = True
        else:
            if turn["text"]:
                st.markdown(turn["text"])
        if turn["meta"]:
            meta = turn["meta"]
            status = "已完成" if turn["done"] else "未完成"
            label.caption(f"{LABELS[meta['route']]} · {meta['agent'] or '系统固定回复'} · {status}")
            with st.expander("查看路由与演示数据"):
                st.json(meta["debug"])
        if turn["error"]:
            label.caption("未完成")
            st.error(turn["error"])
            if index == len(st.session_state.turns) - 1:
                st.button("重试本轮", key=f"retry_{index}", on_click=retry, args=(index,),
                          disabled=busy or not turn["retryable"])

if processed:
    st.rerun()

if message := st.chat_input("输入购物问题，或选择左侧示例", disabled=busy, max_chars=4000):
    if message.strip():
        submit(message)
        st.rerun()
