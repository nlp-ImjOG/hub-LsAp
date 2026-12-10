"use strict";

(() => {
  const CATEGORY_LABELS = {
    out_of_scope: "非购物",
    pre_sale: "售前咨询",
    after_sale: "售后问题",
    logistics: "物流配送",
    return_exchange: "退换货",
  };

  const messagesEl = document.getElementById("messages");
  const inputEl = document.getElementById("input");
  const sendBtn = document.getElementById("send");
  const statusEl = document.getElementById("status");
  const listEl = document.getElementById("session-list");
  const formEl = document.getElementById("composer");
  const newChatBtn = document.getElementById("new-chat");

  let sessionId = "";

  function setStatus(text, cls = "") {
    statusEl.textContent = text;
    statusEl.className = "status " + cls;
  }

  function addMessage(role, text, meta = {}) {
    const wrap = document.createElement("div");
    wrap.className = "msg " + (role === "user" ? "user" : "bot");

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    wrap.appendChild(bubble);

    if (role === "assistant" && meta.category) {
      const metaEl = document.createElement("div");
      metaEl.className = "meta";
      const label = CATEGORY_LABELS[meta.category] || meta.category;
      metaEl.innerHTML =
        `<span class="tag ${meta.category}">${label}</span>` +
        (meta.agent && meta.agent !== "-" ? `${meta.agent} · ` : "") +
        (meta.latency_ms != null ? `${meta.latency_ms}ms` : "");
      wrap.appendChild(metaEl);
    }

    messagesEl.appendChild(wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  async function send() {
    const text = inputEl.value.trim();
    if (!text || sendBtn.disabled) return;

    addMessage("user", text);
    inputEl.value = "";
    inputEl.style.height = "auto";
    sendBtn.disabled = true;
    setStatus("思考中…", "busy");

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, session_id: sessionId }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.error || `请求失败（${resp.status}）`);
      }
      sessionId = data.session_id;
      addMessage("assistant", data.answer, data);
      setStatus("就绪");
      loadSessions();
    } catch (err) {
      addMessage("assistant", "抱歉，服务暂时不可用，请稍后重试。\n" + err.message, { category: "out_of_scope" });
      setStatus("出错", "error");
    } finally {
      sendBtn.disabled = false;
      inputEl.focus();
    }
  }

  async function loadSessions() {
    try {
      const resp = await fetch("/api/history");
      const data = await resp.json();
      listEl.innerHTML = "";
      (data.items || []).forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item.last_message || item.session_id.slice(0, 8);
        li.title = `${item.message_count} 条 · ${item.updated_at}`;
        li.addEventListener("click", () => openSession(item.session_id));
        listEl.appendChild(li);
      });
    } catch (_) {
      /* 历史加载失败不影响对话 */
    }
  }

  async function openSession(id) {
    try {
      const resp = await fetch("/api/history/" + id);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "加载失败");
      sessionId = id;
      messagesEl.innerHTML = "";
      (data.messages || []).forEach((m) => {
        addMessage(m.role === "user" ? "user" : "assistant", m.text, m);
      });
      setStatus("已载入历史会话");
    } catch (err) {
      setStatus("加载历史失败", "error");
    }
  }

  formEl.addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });

  inputEl.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  });

  inputEl.addEventListener("input", () => {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 140) + "px";
  });

  newChatBtn.addEventListener("click", () => {
    sessionId = "";
    messagesEl.innerHTML = "";
    setStatus("就绪");
    inputEl.focus();
  });

  addMessage(
    "assistant",
    "你好，我是购物助手。可以问我商品、售后、物流或退换货问题。\n如果问题与购物无关，我只会回答“不知道”。",
    { category: "pre_sale" }
  );
  loadSessions();
  inputEl.focus();
})();
