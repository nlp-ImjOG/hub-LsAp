"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);
  const DEFAULT_DISCLAIMER = "本建议基于本场转写与评分结果，用于练习复盘，不构成录用结论。";

  function appendEvaluationList(parent, heading, items) {
    if (!items || !items.length) return;
    const section = makeNode("section", "evaluation-section");
    section.appendChild(makeNode("h3", "", heading));
    const list = makeNode("ul", "evaluation-list");
    items.forEach(item => list.appendChild(makeNode("li", "", item)));
    section.appendChild(list);
    parent.appendChild(section);
  }

  // 面试教练建议区块；同一容器内重复渲染时先移除旧块（重试/历史切换场景）。
  function renderAdvice(advice, container) {
    if (!advice || !container) return null;
    container.querySelectorAll(".coach-advice").forEach(node => node.remove());
    const section = makeNode("section", "evaluation-section coach-advice");
    section.appendChild(makeNode("h3", "", "面试教练建议"));
    if (!advice.available) {
      section.appendChild(makeNode("p", "jev-meta warning", advice.error || "面试教练建议未生成。"));
      section.appendChild(makeNode("p", "report-caveat", advice.disclaimer || DEFAULT_DISCLAIMER));
      container.appendChild(section);
      return section;
    }
    if (advice.evaluation_available === false) {
      section.appendChild(makeNode("p", "jev-meta warning", "本次评分不可用，建议基于对话内容本身。"));
    }
    if (advice.overall_summary) section.appendChild(makeNode("p", "report-summary", advice.overall_summary));
    appendEvaluationList(section, "表现亮点", advice.strengths);
    appendEvaluationList(section, "提升建议", advice.improvements);

    const questionAdvice = advice.question_advice || [];
    if (questionAdvice.length) {
      // 逐题建议默认收起（FR2-13）。
      const details = makeNode("details", "question-advice");
      details.appendChild(makeNode("summary", "", "逐题建议（" + questionAdvice.length + " 题）"));
      questionAdvice.forEach(item => {
        const row = makeNode("article", "question-result");
        const label = "Q" + item.index + (item.asked === false ? " · 未提问" : "");
        row.appendChild(makeNode("strong", "", label));
        if (item.what_worked) row.appendChild(makeNode("p", "", "做得好：" + item.what_worked));
        if (item.what_to_improve) row.appendChild(makeNode("p", "", "可改进：" + item.what_to_improve));
        if (item.example_answer_points && item.example_answer_points.length) {
          row.appendChild(makeNode("p", "result-missing", "答题思路：" + item.example_answer_points.join("；")));
        }
        details.appendChild(row);
      });
      section.appendChild(details);
    }
    appendEvaluationList(section, "后续练习计划", advice.practice_plan);
    section.appendChild(makeNode("p", "report-caveat", advice.disclaimer || DEFAULT_DISCLAIMER));
    container.appendChild(section);
    return section;
  }

  // 建议生成失败态：显示原因并提供重新生成入口（FR2-2）。
  function renderAdviceError(message, container, onRetry) {
    if (!container) return null;
    container.querySelectorAll(".coach-advice").forEach(node => node.remove());
    const section = makeNode("section", "evaluation-section coach-advice");
    section.appendChild(makeNode("h3", "", "面试教练建议"));
    section.appendChild(makeNode("p", "jev-meta warning", "建议生成失败：" + (message || "未知错误")));
    if (typeof onRetry === "function") {
      const retry = makeNode("button", "secondary-btn", "重新生成建议");
      retry.type = "button";
      retry.addEventListener("click", onRetry);
      section.appendChild(retry);
    }
    container.appendChild(section);
    return section;
  }

  function render(report, elements) {
    const root = makeNode("div", "final-report");
    const score = makeNode("div", "final-score");
    score.append(makeNode("strong", "", String(report.overall_score ?? "—")), makeNode("span", "", "/ 100 五维加权分"));
    root.append(score);
    if (report.jev?.available) {
      const confidence = report.jev.scores?.overall?.confidence || 0;
      const partial = report.jev.partial ? " · 部分状态或评分项暂不可用" : "";
      root.appendChild(makeNode("p", "jev-meta", `JEV ${report.jev.model || "模型"} · 置信度 ${Math.round(confidence * 100)}%${partial}`));
    } else {
      root.appendChild(makeNode("p", "jev-meta warning", report.jev?.error || "JEV 未返回评分，题目状态待确认"));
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
          answered: "已回答", partial: "部分回答", unanswered: "已提问未回答",
          not_asked: "未提问", insufficient_evidence: "证据不足", unknown: "状态待确认",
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
    root.appendChild(makeNode("p", "report-caveat", "评价仅基于本次转写证据，用于练习复盘。"));
    elements.evaluationContent.replaceChildren(root);
    elements.evaluationStatus.textContent = "面试后报告已生成";
  }

  window.InterviewReport = { render, renderAdvice, renderAdviceError };
})();
