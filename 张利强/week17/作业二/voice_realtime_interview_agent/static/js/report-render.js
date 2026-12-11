"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);
  const SVG_NS = "http://www.w3.org/2000/svg";

  function renderLiveScoreCard(record, container) {
    if (!record || !container) return null;
    const card = makeNode("article", "live-score-card");
    const head = makeNode("div", "live-score-card-head");
    head.append(
      makeNode("strong", "", `第 ${record.index ?? "—"} 分钟`),
      makeNode("span", "live-score-overall", `${record.overall ?? "—"} 分`),
    );
    card.appendChild(head);
    (record.scores || []).forEach(item => {
      const row = makeNode("div", "dimension-row");
      const label = makeNode("div", "dimension-label");
      label.append(
        makeNode("strong", "", item.label || item.key || "维度"),
        makeNode("span", "", String(item.score ?? "—")),
      );
      const meter = makeNode("div", "dimension-meter");
      const fill = makeNode("i", "");
      fill.style.width = Math.max(0, Math.min(100, Number(item.score) || 0)) + "%";
      meter.appendChild(fill);
      row.append(label, meter);
      card.appendChild(row);
    });
    if (record.comment) card.appendChild(makeNode("p", "dimension-comment", record.comment));
    if (record.comment_source === "template") {
      card.appendChild(makeNode("span", "live-score-tag", "模板评语"));
    }
    if (record.partial) {
      card.appendChild(makeNode("span", "live-score-tag warning", "部分维度暂不可用"));
    }
    container.prepend(card);
    return card;
  }

  function buildTrendSvg(records) {
    const width = 600;
    const height = 120;
    const padding = 16;
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("class", "realtime-trend-chart");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "实时综合分趋势");
    const maxX = Math.max(records.length - 1, 1);
    const points = records.map((record, index) => {
      const value = Number.isFinite(Number(record.overall)) ? Number(record.overall) : 0;
      const x = padding + (width - 2 * padding) * (index / maxX);
      const y = height - padding - (height - 2 * padding) * (Math.max(0, Math.min(100, value)) / 100);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    const polyline = document.createElementNS(SVG_NS, "polyline");
    polyline.setAttribute("points", points);
    polyline.setAttribute("fill", "none");
    polyline.setAttribute("stroke", "#4f7cff");
    polyline.setAttribute("stroke-width", "2.5");
    polyline.setAttribute("stroke-linejoin", "round");
    svg.appendChild(polyline);
    return svg;
  }

  function renderLiveTrend(records, container) {
    if (!records || !records.length || !container) return null;
    const svg = buildTrendSvg(records);
    container.replaceChildren(svg);
    return svg;
  }

  function renderRealtimeTrend(report, parent) {
    const records = (report && report.realtime_scores) || [];
    if (!records.length || !parent) return null;
    const section = makeNode("section", "evaluation-section realtime-trend");
    section.appendChild(makeNode("h3", "", "实时分数趋势"));
    section.appendChild(buildTrendSvg(records));

    const list = makeNode("ul", "realtime-trend-list");
    records.forEach(record => {
      const comment = record.comment ? " · " + record.comment : "";
      list.appendChild(makeNode("li", "", `第 ${record.index} 分钟：${record.overall ?? "—"} 分${comment}`));
    });
    section.appendChild(list);
    parent.appendChild(section);
    return section;
  }

  function renderAdvice(report, parent) {
    const advice = report && report.advice;
    if (!advice || !parent) return null;
    const section = makeNode("section", "evaluation-section advice-section");
    section.appendChild(makeNode("h3", "", "面试建议"));
    if (!advice.available) {
      section.appendChild(makeNode("p", "jev-meta warning", advice.error || "建议暂不可用"));
      parent.appendChild(section);
      return section;
    }
    if (advice.evidence_basis === "transcript_only") {
      section.appendChild(makeNode("p", "advice-note", "本次无可用 JEV 分数，建议仅依据转写。"));
    }
    if (advice.summary) section.appendChild(makeNode("p", "report-summary", advice.summary));

    const groups = [
      ["优势", advice.strengths || []],
      ["改进", advice.improvements || []],
      ["下一步", advice.next_steps || []],
    ];
    groups.forEach(([heading, items]) => {
      if (!items.length) return;
      const group = makeNode("div", "advice-group");
      group.appendChild(makeNode("h4", "", heading));
      items.forEach(item => {
        const article = makeNode("article", "advice-item");
        if (item.title) article.appendChild(makeNode("strong", "", item.title));
        if (item.detail) article.appendChild(makeNode("p", "", item.detail));
        if (item.action) article.appendChild(makeNode("p", "advice-action", "行动：" + item.action));
        (item.quotes || []).forEach(quote => {
          article.appendChild(makeNode("blockquote", "advice-quote", `${quote.ts || "时间未知"} · “${quote.text}”`));
        });
        group.appendChild(article);
      });
      section.appendChild(group);
    });
    parent.appendChild(section);
    return section;
  }

  window.InterviewReportRender = { renderLiveScoreCard, renderLiveTrend, renderRealtimeTrend, renderAdvice };
})();
