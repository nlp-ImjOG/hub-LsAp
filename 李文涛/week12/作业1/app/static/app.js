const input = document.querySelector("#image-input");
const preview = document.querySelector("#preview");
const previewWrap = document.querySelector("#preview-wrap");
const fileName = document.querySelector("#file-name");
const analyzeButton = document.querySelector("#analyze-button");
const statusText = document.querySelector("#status");
const resultPanel = document.querySelector("#result");
const dropzone = document.querySelector("#dropzone");
let selectedFile = null;
let previewUrl = null;

function setStatus(message = "", isError = false) {
  statusText.textContent = message;
  statusText.classList.toggle("error", isError);
}

function selectFile(file) {
  if (!file) return;
  const allowed = ["image/jpeg", "image/png", "image/webp"];
  if (!allowed.includes(file.type)) {
    setStatus("仅支持 JPEG、PNG、WebP 格式图片。", true);
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    setStatus("图片超过 10 MB，请压缩后重试。", true);
    return;
  }
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  selectedFile = file;
  previewUrl = URL.createObjectURL(file);
  preview.src = previewUrl;
  fileName.textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} MB`;
  previewWrap.hidden = false;
  dropzone.hidden = true;
  analyzeButton.disabled = false;
  resultPanel.hidden = true;
  setStatus();
}

input.addEventListener("change", () => selectFile(input.files[0]));
document.querySelector("#remove-button").addEventListener("click", () => {
  selectedFile = null;
  input.value = "";
  previewWrap.hidden = true;
  dropzone.hidden = false;
  analyzeButton.disabled = true;
  resultPanel.hidden = true;
  setStatus();
});

for (const eventName of ["dragenter", "dragover"]) {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.add("dragover");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragover");
  });
}
dropzone.addEventListener("drop", (event) => selectFile(event.dataTransfer.files[0]));

function fillList(target, values, fallback) {
  target.replaceChildren();
  const items = values?.length ? values : [fallback];
  for (const value of items) {
    const item = document.createElement("li");
    item.textContent = value;
    target.append(item);
  }
}

function showResult(data) {
  const levels = { high: "risk-high", medium: "risk-medium", low: "risk-low", none: "risk-none", not_applicable: "risk-na" };
  resultPanel.className = `panel result-panel ${levels[data.risk_level] || "risk-na"}`;
  document.querySelector("#risk-label").textContent = data.risk_label;
  document.querySelector("#confidence").textContent = `判断把握度 ${Math.round(data.confidence * 100)}%`;
  document.querySelector("#summary").textContent = data.summary;
  fillList(document.querySelector("#evidence"), data.evidence, "未发现明确可描述的风险证据");
  fillList(document.querySelector("#recommendations"), data.recommendations, "保持通道整洁，定期检查");
  document.querySelector("#review-note").hidden = !data.needs_manual_review;
  resultPanel.hidden = false;
}

analyzeButton.addEventListener("click", async () => {
  if (!selectedFile) return;
  const body = new FormData();
  body.append("image", selectedFile);
  analyzeButton.disabled = true;
  setStatus("正在上传并分析，请稍候…");
  resultPanel.hidden = true;
  try {
    const response = await fetch("/api/analyze", { method: "POST", body });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail?.message || "识别失败，请稍后重试");
    showResult(payload);
    setStatus("识别完成");
  } catch (error) {
    setStatus(error.message || "网络连接失败，请重试。", true);
  } finally {
    analyzeButton.disabled = false;
  }
});
