"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  function appendEvaluationList(parent, heading, items) {
    if (!items || !items.length) return;
    const section = makeNode("section", "evaluation-section");
    section.appendChild(makeNode("h3", "", heading));
    const list = makeNode("ul", "evaluation-list");
    items.forEach(item => list.appendChild(makeNode("li", "", item)));
    section.appendChild(list);
    parent.appendChild(section);
  }

  function appendAdvice(root, report) {
    const section = makeNode("section", "evaluation-section interview-advice");
    section.appendChild(makeNode("h3", "", "面试后建议"));
    const advice = report.advice;
    if (!advice) {
      section.appendChild(makeNode("p", "jev-meta", report.advice_error || "建议生成中…"));
    } else {
      section.appendChild(makeNode("p", "report-summary", advice.summary));
      const addEvidence = (parent, evidence) => (evidence || []).forEach(item => {
        parent.appendChild(makeNode("blockquote", "evaluation-evidence", `转写 #${item.turn_id}：“${item.quote}”`));
      });
      [["表现亮点", advice.strengths], ["优先改进", advice.improvements]].forEach(([heading, items]) => {
        if (!items?.length) return;
        section.appendChild(makeNode("h4", "", heading));
        items.forEach(item => {
          const row = makeNode("article", "question-result");
          row.append(makeNode("strong", "", item.title), makeNode("p", "", item.observation), makeNode("p", "", "行动：" + item.action));
          addEvidence(row, item.evidence);
          section.appendChild(row);
        });
      });
      (advice.question_advice || []).forEach(item => {
        const row = makeNode("article", "question-result");
        row.append(makeNode("h4", "", `Q${item.question_index} 回答建议`), makeNode("p", "", "可补充：" + item.missing_points.join("、")), makeNode("p", "", item.answer_outline));
        addEvidence(row, item.evidence);
        section.appendChild(row);
      });
      appendEvaluationList(section, "后续练习", advice.exercises || []);
    }
    root.appendChild(section);
  }

  function appendTimeline(root, records) {
    if (!records?.length) return;
    const section = makeNode("section", "evaluation-section");
    section.appendChild(makeNode("h4", "", "阶段评分记录"));
    section.appendChild(makeNode("p", "jev-meta", "每次评估截至当时的累计对话；最终评分独立计算。"));
    records.forEach(item => {
      const details = makeNode("details", "question-result");
      const label = {completed: "已完成", skipped: "已跳过", failed: "失败"}[item.status] || item.status;
      details.appendChild(makeNode("summary", "", `${Math.floor((item.elapsed_seconds || 0) / 60)} 分钟 · ${item.evaluation?.overall_score ?? "—"} 分 · ${label}`));
      if (item.message) details.appendChild(makeNode("p", "jev-meta", item.message));
      if (item.evaluation?.jev) {
        const content = makeNode("div", "");
        render(item.evaluation, {evaluationContent: content, evaluationStatus: makeNode("p", "")}, {live: true, cutoff: item.ts});
        details.appendChild(content);
      }
      section.appendChild(details);
    });
    root.appendChild(section);
  }

  function render(report, elements, {live = false, cutoff = "", onRetry = null, busy = false} = {}) {
    const root = makeNode("div", "final-report");
    const score = makeNode("div", "final-score");
    score.append(makeNode("strong", "", String(report.overall_score ?? "—")), makeNode("span", "", live ? "/ 100 阶段评分" : "/ 100 五维加权分"));
    root.append(score);
    if (live) root.appendChild(makeNode("p", "jev-meta", `截至 ${cutoff ? new Date(cutoff).toLocaleTimeString("zh-CN", {hour12: false}) : "当前"} 的累计对话；尚未覆盖的维度不计分。`));
    if (report.jev?.available) {
      const confidence = report.jev.scores?.overall?.confidence || 0;
      const partial = report.jev.partial ? " · 部分状态或评分项暂不可用" : "";
      root.appendChild(makeNode("p", "jev-meta", `JEV ${report.jev.model || "模型"} · 置信度 ${Math.round(confidence * 100)}%${partial}`));
    } else {
      root.appendChild(makeNode("p", "jev-meta warning", report.jev?.error || (live ? "当前回答证据不足，暂不评分" : "JEV 未返回评分，题目状态待确认")));
    }
    const modelOverallScore = report.model_overall_score ?? report.jev?.scores?.overall?.score;
    if (modelOverallScore != null) {
      const delta = report.overall_score == null ? "" : `；与五维加权分相差 ${Math.abs(Number(report.overall_score) - Number(modelOverallScore)).toFixed(1)} 分`;
      root.appendChild(makeNode("p", "jev-meta", `五维加权分按各维度等权计算；JEV 独立综合评分 ${modelOverallScore} 分，用于交叉验证${delta}。`));
    }
    if (report.summary) root.appendChild(makeNode("p", "report-summary", report.summary));
    appendEvaluationList(root, "表现亮点", report.strengths || []);
    appendEvaluationList(root, "提升建议", report.improvements || []);

    const dimensions = report.dimension_scores || [];
    if (dimensions.length) {
      const section = makeNode("section", "evaluation-section");
      section.appendChild(makeNode("h3", "", "能力维度"));
      dimensions.forEach(item => {
        const row = makeNode("div", "dimension-row");
        const label = makeNode("div", "dimension-label");
        label.append(makeNode("strong", "", item.dimension || "能力"), makeNode("span", "", String(item.score ?? "—")));
        const meter = makeNode("div", "dimension-meter");
        const fill = makeNode("i", "");
        fill.style.width = Math.max(0, Math.min(100, Number(item.score) || 0)) + "%";
        meter.appendChild(fill);
        row.append(label, meter);
        if (item.comment) row.appendChild(makeNode("p", "dimension-comment", item.comment));
        section.appendChild(row);
      });
      root.appendChild(section);
    }

    const results = report.question_results || [];
    if (results.length) {
      const section = makeNode("section", "evaluation-section question-results");
      section.appendChild(makeNode("h3", "", "逐题复盘"));
      results.forEach((item, index) => {
        const row = makeNode("article", "question-result");
        const category = item.category === "technical" ? "技术" : (item.category === "non_technical" ? "非技术" : "面试题");
        const statusLabels = {
          answered: "已回答", partial: "部分回答", unanswered: live ? "暂未作答" : "已提问未回答",
          not_asked: live ? "尚未提问" : "未提问", insufficient_evidence: "证据不足", unknown: "状态待确认",
        };
        const statusLabel = statusLabels[item.status] || "状态待确认";
        row.append(
          makeNode("strong", "", `Q${index + 1} · ${category} · ${statusLabel} · ${item.score ?? "—"} 分`),
          makeNode("p", "", item.question || ""),
        );
        if (item.answer_summary) row.appendChild(makeNode("p", "result-answer", item.answer_summary));
        if (item.evidence) row.appendChild(makeNode("blockquote", "evaluation-evidence", "“" + item.evidence + "”"));
        if (item.missing_points?.length) row.appendChild(makeNode("p", "result-missing", "可补充：" + item.missing_points.join("、")));
        section.appendChild(row);
      });
      root.appendChild(section);
    }
    if (report.recommendation) root.appendChild(makeNode("p", "report-recommendation", report.recommendation));
    if (!live) {
      appendAdvice(root, report);
      if (onRetry && !busy) {
        const addRetry = (kind, label) => {
          const button = makeNode("button", "evaluation-retry", label);
          button.type = "button";
          button.addEventListener("click", () => { button.disabled = true; onRetry(kind); });
          root.appendChild(button);
        };
        if (!report.jev?.available || report.jev?.partial) addRetry("score", "重试 JEV 评分");
        if (report.advice_status === "failed") addRetry("advice", "单独重试建议");
      }
    }
    root.appendChild(makeNode("p", "report-caveat", "评价仅基于本次转写证据，用于练习复盘。"));
    elements.evaluationContent.replaceChildren(root);
    elements.evaluationStatus.textContent = live ? "阶段评分 · 每分钟更新" : (busy ? "评分已显示，报告生成中…" : "面试后报告已生成");
  }

  window.InterviewReport = { render, appendTimeline };
})();
