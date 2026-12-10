"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  function create({ elements }) {
    function reset() {
      elements.liveEvaluation.hidden = true;
      elements.liveEvalStatus.textContent = "等待评分…";
      elements.liveEvalStatus.title = "";
      elements.liveEvalCurrent.replaceChildren();
      elements.liveEvalTimeline.replaceChildren();
    }

    function render({ minute, evaluation }) {
      if (!evaluation) return;

      elements.liveEvaluation.hidden = false;
      const overall = evaluation.overall_score;
      elements.liveEvalStatus.textContent =
        `第 ${minute} 分钟` + (overall != null ? ` · 五维均分 ${overall}` : "");
      elements.liveEvalStatus.title = "";

      const root = makeNode("div", "live-eval-current");
      const score = makeNode("div", "final-score");
      score.append(
        makeNode("strong", "", overall != null ? String(overall) : "—"),
        makeNode("span", "", "/ 100 五维均分"),
      );
      root.appendChild(score);

      if (evaluation.model_overall_score != null) {
        root.appendChild(makeNode(
          "p",
          "jev-meta",
          `JEV 独立综合分 ${evaluation.model_overall_score} 分（交叉验证）`,
        ));
      }

      (evaluation.dimension_scores || []).forEach(item => {
        const row = makeNode("div", "dimension-row");
        const label = makeNode("div", "dimension-label");
        label.append(
          makeNode("strong", "", item.dimension || "能力"),
          makeNode("span", "", String(item.score ?? "—")),
        );
        const meter = makeNode("div", "dimension-meter");
        const fill = makeNode("i", "");
        fill.style.width = Math.max(0, Math.min(100, Number(item.score) || 0)) + "%";
        meter.appendChild(fill);
        row.append(label, meter);
        root.appendChild(row);
      });
      elements.liveEvalCurrent.replaceChildren(root);

      if (elements.liveEvalTimeline.querySelector(`[data-minute="${minute}"]`)) {
        return;
      }
      const entry = makeNode("li", "");
      entry.dataset.minute = String(minute);
      entry.append(
        makeNode("span", "", `第 ${minute} 分钟`),
        makeNode("strong", "", overall != null ? `${overall} 分` : "—"),
      );
      elements.liveEvalTimeline.prepend(entry);
    }

    function renderError(error) {
      elements.liveEvaluation.hidden = false;
      elements.liveEvalStatus.textContent = "实时评分暂不可用";
      elements.liveEvalStatus.title = error || "";
    }

    return { reset, render, renderError };
  }

  window.InterviewLiveEvaluation = { create };
})();
