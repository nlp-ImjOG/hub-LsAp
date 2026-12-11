"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  function createHistory({ apiBase, elements }) {
    let selectedSessionId = "";
    let detailVersion = 0;
    let pollTimer = null;
    let lastDetail = "";
    function statusLabel(status) {
      return ({
        preparing: "准备中", prepared: "待面试", starting: "连接中", active: "进行中",
        completed: "已完成", preparation_failed: "准备失败", failed: "异常结束",
      })[status] || "已归档";
    }

    function dateLabel(value) {
      if (!value) return "时间未知";
      const date = new Date(value);
      return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
    }

    async function loadHistory() {
      elements.historyList.replaceChildren(makeNode("p", "history-placeholder", "正在读取本地记录…"));
      try {
        const response = await fetch(apiBase + "/api/history");
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || "HTTP " + response.status);
        const items = data.items || [];
        elements.historyList.replaceChildren();
        if (!items.length) {
          elements.historyList.appendChild(makeNode("p", "history-placeholder", "还没有保存的面试记录。"));
          elements.historyDetail.replaceChildren(makeNode("p", "history-placeholder", "准备面试后，记录会保存在本机 data 文件夹中。"));
          return;
        }
        items.forEach((item, index) => {
          const button = makeNode("button", "history-item");
          button.type = "button";
          button.dataset.sessionId = item.session_id;
          button.append(
            makeNode("strong", "", item.title || item.role_summary || "模拟面试"),
            makeNode("span", "", dateLabel(item.updated_at || item.created_at)),
            makeNode("small", "", `${statusLabel(item.status)} · ${item.question_count || 0} 道题`),
          );
          button.addEventListener("click", () => loadHistoryDetail(item.session_id));
          elements.historyList.appendChild(button);
          if (index === 0) loadHistoryDetail(item.session_id);
        });
      } catch (error) {
        elements.historyList.replaceChildren(makeNode("p", "history-error", "读取失败：" + error.message));
      }
    }

    async function loadHistoryDetail(sessionId, refresh = false) {
      clearTimeout(pollTimer);
      selectedSessionId = sessionId;
      const version = ++detailVersion;
      elements.historyList.querySelectorAll(".history-item").forEach(button => {
        button.classList.toggle("active", button.dataset.sessionId === sessionId);
      });
      if (!refresh) {
        lastDetail = "";
        elements.historyDetail.replaceChildren(makeNode("p", "history-placeholder", "正在读取对话和评价…"));
      }
      try {
        const response = await fetch(apiBase + "/api/history/" + encodeURIComponent(sessionId));
        const data = await response.json().catch(() => ({}));
        if (version !== detailVersion) return;
        if (!response.ok) throw new Error(data.error || "HTTP " + response.status);
        const serialized = JSON.stringify(data);
        if (serialized !== lastDetail) {
          const scrollTop = elements.historyDetail.scrollTop;
          renderHistoryDetail(data);
          if (refresh) elements.historyDetail.scrollTop = scrollTop;
          lastDetail = serialized;
        }
        if (data.metadata?.evaluation_status === "running" && !elements.historyModal.hidden) {
          // Also resumes interrupted jobs after a server restart; polling is idempotent.
          await fetch(apiBase + "/api/extract", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({session_id: sessionId})});
          if (version === detailVersion) pollTimer = setTimeout(() => loadHistoryDetail(sessionId, true), 2000);
        }
      } catch (error) {
        if (version !== detailVersion) return;
        elements.historyDetail.replaceChildren(makeNode("p", "history-error", "读取失败：" + error.message));
      }
    }

    function renderHistoryDetail(data) {
      const metadata = data.metadata || {};
      const root = makeNode("div", "history-record");
      const header = makeNode("header", "history-record-head");
      header.append(
        makeNode("h3", "", metadata.title || metadata.role_summary || "模拟面试"),
        makeNode("p", "", `${statusLabel(metadata.status)} · ${dateLabel(metadata.created_at)}`),
      );
      root.appendChild(header);

      const files = data.files || [];
      if (files.length) {
        const section = makeNode("section", "history-section");
        section.appendChild(makeNode("h4", "", "档案文件"));
        const fileList = makeNode("div", "history-files");
        files.forEach(name => {
          const link = makeNode("a", "", name);
          link.href = apiBase + "/api/history/" + encodeURIComponent(metadata.session_id) + "/file?name=" + encodeURIComponent(name);
          link.download = name;
          fileList.appendChild(link);
        });
        section.appendChild(fileList);
        root.appendChild(section);
      }

      const report = data.report;
      const busy = metadata.evaluation_status === "running";
      const retryReport = async kind => {
        try {
          const response = await fetch(apiBase + "/api/extract", {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({session_id: metadata.session_id, ...(kind ? {retry: kind} : {})}),
          });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error || "报告请求失败");
          if (selectedSessionId === metadata.session_id) loadHistoryDetail(metadata.session_id);
        } catch (error) {
          root.appendChild(makeNode("p", "history-error", error.message));
        }
      };
      if (report) {
        const section = makeNode("section", "history-section history-report");
        const status = makeNode("p", "jev-meta");
        const content = makeNode("div", "");
        window.InterviewReport.render(report, {evaluationContent: content, evaluationStatus: status}, {busy, onRetry: retryReport});
        section.append(makeNode("h4", "", "最终评价"), status, content);
        root.appendChild(section);
      }
      if (metadata.status === "completed" || metadata.status === "failed") {
        if (busy) root.appendChild(makeNode("p", "jev-meta", "报告生成中，本页自动更新…"));
        if (!report || metadata.evaluation_status === "failed" || !report.advice_status || report.advice_status === "pending") {
          const button = makeNode("button", "evaluation-retry", busy ? "报告生成中…" : "生成 / 重试完整报告");
          button.type = "button";
          button.disabled = busy;
          button.addEventListener("click", () => { button.disabled = true; retryReport(metadata.evaluation_status === "failed" ? "score" : null); });
          root.appendChild(button);
        }
      }
      window.InterviewReport.appendTimeline(root, data.live_evaluations);

      const transcript = data.transcript || [];
      const transcriptSection = makeNode("section", "history-section");
      transcriptSection.appendChild(makeNode("h4", "", `语音对话记录（${transcript.length}）`));
      if (!transcript.length) transcriptSection.appendChild(makeNode("p", "history-placeholder", "还没有语音转写记录。"));
      transcript.forEach((entry, index) => {
        const turn = makeNode("article", "history-turn " + (entry.role === "user" ? "candidate" : "interviewer"));
        const speaker = entry.role === "user" ? "候选人" : "面试官";
        turn.append(makeNode("div", "history-turn-meta", `#${index + 1} · ${speaker} · ${dateLabel(entry.ts)}`), makeNode("p", "", entry.text || ""));
        transcriptSection.appendChild(turn);
      });
      root.appendChild(transcriptSection);
      elements.historyDetail.replaceChildren(root);
    }

    function openHistory() {
      elements.historyModal.hidden = false;
      document.body.classList.add("history-open");
      loadHistory();
    }

    function closeHistory() {
      clearTimeout(pollTimer);
      detailVersion += 1;
      elements.historyModal.hidden = true;
      document.body.classList.remove("history-open");
    }

    elements.historyBtn.addEventListener("click", openHistory);
    elements.historyRefreshBtn.addEventListener("click", loadHistory);
    elements.historyCloseBtn.addEventListener("click", closeHistory);
    elements.historyModal.addEventListener("click", event => {
      if (event.target === elements.historyModal) closeHistory();
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !elements.historyModal.hidden) closeHistory();
    });
    return { loadHistory, openHistory, closeHistory };
  }

  window.InterviewHistory = { create: createHistory };
})();
