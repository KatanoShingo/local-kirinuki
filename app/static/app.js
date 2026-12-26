const form = document.getElementById("analyze-form");
const analyzeBtn = document.getElementById("analyze-btn");
const progressEl = document.getElementById("progress");
const resultPanel = document.getElementById("result-panel");
const historyEl = document.getElementById("history");
let currentVideoId = null;
let currentJobId = null;
let retrying = false;
let pollTimer = null;
let estimateTimer = null;
let pollFailures = 0;
const SERVER_LOST = "サーバーに接続できません。start.bat が動いているか確認して、ページを再読み込みしてください。";
const cancelBtn = document.getElementById("cancel-btn");
const cancelDialog = document.getElementById("cancel-dialog");
const DEVICE_KEY = "whisperDevice";
const deviceSelect = document.getElementById("device");
const platformSelect = document.getElementById("platform");
const PLATFORM_PLACEHOLDERS = {
  youtube: "https://www.youtube.com/watch?v=...",
  twitch: "https://www.twitch.tv/videos/...",
};
const deviceLabels = { cuda: "GPU", cpu: "CPU" };
const modelLabels = {
  tiny: "tiny（速い・粗い）",
  base: "base",
  small: "small",
  medium: "medium",
  "large-v3": "large-v3（高精度）",
  "large-v3-turbo": "large-v3-turbo（標準）",
};

function setBusy(busy) {
  analyzeBtn.disabled = busy;
  analyzeBtn.textContent = busy ? "解析中" : "解析する";
  cancelBtn.hidden = !busy;
  cancelBtn.disabled = false;
  if (!busy) {
    currentJobId = null;
    retrying = false;
    cancelDialog.hidden = true;
  }
}

function watchJob(jobId) {
  currentJobId = jobId;
  pollFailures = 0;
  clearInterval(pollTimer);
  setBusy(true);
  pollTimer = setInterval(() => pollJob(jobId), 1000);
  pollJob(jobId);
}

function openCancelDialog() {
  if (!currentJobId) return;
  const text = document.getElementById("cancel-dialog-text");
  if (text) {
    text.textContent = retrying
      ? "再取得をやめます。保存済みの結果はそのまま残ります。"
      : "途中までの結果は保存されません。";
  }
  cancelDialog.hidden = false;
}

function closeCancelDialog() {
  cancelDialog.hidden = true;
}

async function confirmCancel() {
  if (!currentJobId) return;
  cancelBtn.disabled = true;
  closeCancelDialog();
  progressEl.hidden = false;
  progressEl.textContent = "解析を中断しています";
  const response = await fetch(`/api/jobs/${currentJobId}/cancel`, { method: "POST" });
  const payload = await response.json();
  if (!response.ok) {
    cancelBtn.disabled = false;
    const detail = payload.detail || "";
    progressEl.textContent = !detail || detail === "Not Found"
      ? "中断できませんでした。ページを再読み込みしてから、もう一度試してください。"
      : detail;
    return;
  }
  pollJob(currentJobId);
}

function statusLabel(entry) {
  if (!entry) return "不明";
  if (entry.status === "ok") return entry.detail || "取得できました";
  if (entry.status === "failed") return entry.detail || "取得できませんでした";
  if (entry.status === "skipped") return entry.detail || "対象外です";
  return entry.detail || entry.status;
}

function analysisPlatform(data) {
  if (data && data.platform) return data.platform;
  if (data && String(data.video_id || "").startsWith("twitch-")) return "twitch";
  if (currentAnalysis && currentAnalysis.platform) return currentAnalysis.platform;
  return "youtube";
}

function twitchOffset(seconds) {
  const total = Math.max(0, Math.floor(seconds || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return `${hours ? `${hours}h` : ""}${minutes ? `${minutes}m` : ""}${secs}s`;
}

function watchUrl(videoId, start, platform) {
  const t = Math.max(0, Math.floor(start || 0));
  const chosen = platform || analysisPlatform({ video_id: videoId, platform: (currentAnalysis || {}).platform });
  if (chosen === "twitch") {
    const vodId = String(videoId || "").replace(/^twitch-/, "");
    return `https://www.twitch.tv/videos/${vodId}?t=${twitchOffset(t)}`;
  }
  return `https://www.youtube.com/watch?v=${videoId}&t=${t}s`;
}

function applyPlatformForm() {
  const platform = platformSelect.value || "youtube";
  document.getElementById("url").placeholder = PLATFORM_PLACEHOLDERS[platform];
  document.getElementById("comments-field").hidden = platform === "twitch";
}

function formatStreamDate(value) {
  const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  return match ? `${match[1]}/${match[2]}/${match[3]}` : "";
}

function historyMeta(item) {
  const platform = item.platform === "twitch" ? "Twitch" : "YouTube";
  return [formatStreamDate(item.streamed_at), platform].filter(Boolean).join(" / ");
}

async function loadHistory() {
  const items = await fetch("/api/analyses").then((res) => res.json());
  if (!items.length) {
    historyEl.innerHTML = `<p class="hint">まだ解析結果はありません。</p>`;
    return;
  }
  historyEl.innerHTML = items.map((item) => `
    <div class="history-item">
      <div>
        <strong>${escapeHtml(item.title || item.video_id)}</strong>
        <div class="meta">${escapeHtml(historyMeta(item))}</div>
        ${item.channel ? `<div class="meta">${escapeHtml(item.channel)}</div>` : ""}
      </div>
      <div class="row">
        <button type="button" class="small" data-open="${item.video_id}">開く</button>
        <button type="button" class="small ghost" data-delete="${item.video_id}">削除</button>
      </div>
    </div>
  `).join("");
}

function renderResult(data) {
  currentVideoId = data.video_id;
  resultPanel.hidden = false;
  document.getElementById("result-title").textContent = data.title || data.video_id;
  const platform = analysisPlatform(data);
  document.getElementById("result-meta").textContent = [
    platform === "twitch" ? "Twitch" : "YouTube",
    data.channel,
    data.model_info ? `文字起こし: ${data.model_info}` : "文字起こしなし",
  ].filter(Boolean).join(" / ");
  const openVideo = document.getElementById("open-video");
  openVideo.href = data.watch_url || watchUrl(data.video_id, 0, platform);
  openVideo.textContent = platform === "twitch" ? "Twitchで開く" : "YouTubeで開く";
  document.getElementById("paid-heading").textContent = platform === "twitch" ? "ビッツ" : "スーパーチャット";
  document.getElementById("legend-paid").textContent = platform === "twitch" ? "ビッツ" : "スーパーチャット";
  document.getElementById("search-scope-comments").hidden = platform === "twitch";
  if (platform === "twitch" && document.getElementById("search-scope").value === "comments") {
    document.getElementById("search-scope").value = "all";
  }

  const labels = { audio: "音声", chat: "チャット", comments: "通常コメント", transcript: "文字起こし" };
  document.getElementById("source-status").innerHTML = Object.entries(labels).filter(([key]) => {
    return !(platform === "twitch" && key === "comments");
  }).map(([key, label]) => {
    const entry = (data.source_status || {})[key] || {};
    const retry = entry.status === "failed"
      ? `<button type="button" class="small" data-retry="${key}">再取得</button>`
      : "";
    return `<div class="chip ${entry.status || ""}"><strong>${label}</strong><div class="meta">${escapeHtml(statusLabel(entry))}</div>${retry}</div>`;
  }).join("");

  currentAnalysis = data;
  updateTranscriptPanel();
  renderChatChart(data);
  renderSuperchats(data);
  if (
    !data.superchat_checked
    && ((data.source_status || {}).chat || {}).status === "ok"
    && !superchatAttempted.has(data.video_id)
  ) {
    refreshSuperchats(data.video_id);
  }

  renderHighlights(data);
}

function renderHighlights(data) {
  const highlights = data.highlights || [];
  const hasChat = ((data.chat_timeline || {}).bins || []).length > 0;
  document.getElementById("highlight-basis").textContent = [
    `${highlights.length}件`,
    hasChat && chartInterval ? `${formatInterval(chartInterval)}間隔で計算` : "",
  ].filter(Boolean).join(" / ");
  document.getElementById("highlights").innerHTML = highlights.length
    ? highlights.map((item) => cardHtml(data.video_id, item, true)).join("")
    : `<p class="hint">見どころ候補は見つかりませんでした。</p>`;
}

const TRANSCRIPT_OPEN_KEY = "transcriptOpen";
const layoutEl = document.querySelector(".layout");
const transcriptPanel = document.getElementById("transcript-panel");
const transcriptToggle = document.getElementById("transcript-toggle");
const transcriptList = document.getElementById("transcript-list");
const TRANSCRIPT_MODE_KEY = "transcriptMode";
const TRANSCRIPT_TIMES_KEY = "transcriptTimes";
const transcriptCopy = document.getElementById("transcript-copy");
const transcriptText = document.getElementById("transcript-text");
const transcriptTimes = document.getElementById("transcript-times");
const transcriptCopyAll = document.getElementById("transcript-copy-all");
let transcriptOpen = localStorage.getItem(TRANSCRIPT_OPEN_KEY) === "1";
let transcriptMode = localStorage.getItem(TRANSCRIPT_MODE_KEY) === "copy" ? "copy" : "play";
let transcriptVideoId = null;
let copyLabelTimer = null;
transcriptTimes.checked = localStorage.getItem(TRANSCRIPT_TIMES_KEY) === "1";

function updateTranscriptPanel() {
  const visible = transcriptOpen && !resultPanel.hidden;
  transcriptPanel.hidden = !visible;
  layoutEl.classList.toggle("with-transcript", visible);
  transcriptToggle.textContent = transcriptOpen ? "文字起こしを閉じる" : "文字起こしを開く";
  transcriptToggle.setAttribute("aria-expanded", String(transcriptOpen));
  if (visible) renderTranscript(currentAnalysis);
}

function renderTranscript(data) {
  const segments = data.transcript || [];
  const scrollTop = transcriptVideoId === data.video_id ? transcriptList.scrollTop : 0;
  transcriptVideoId = data.video_id;
  document.getElementById("transcript-count").textContent = segments.length ? `${segments.length} 区間` : "";
  transcriptList.innerHTML = segments.length
    ? segments.map((seg) => `
      <a class="line" href="${watchUrl(data.video_id, seg.start)}" target="_blank" rel="noreferrer">
        <span class="line-time">${formatClock(seg.start)}</span>
        <span>${escapeHtml(seg.text)}</span>
      </a>`).join("")
    : `<p class="hint">文字起こしはありません。</p>`;
  renderTranscriptText(data);
  showTranscriptMode();
  transcriptList.scrollTop = scrollTop;
}

function renderTranscriptText(data) {
  const text = (data.transcript || []).map((seg) => {
    const body = String(seg.text || "").trim();
    return transcriptTimes.checked ? `${formatClock(seg.start)} ${body}` : body;
  }).join("\n");
  if (transcriptText.value !== text) transcriptText.value = text;
  transcriptText.placeholder = "文字起こしはありません。";
  transcriptCopyAll.disabled = !text;
}

function showTranscriptMode() {
  transcriptList.hidden = transcriptMode !== "play";
  transcriptCopy.hidden = transcriptMode !== "copy";
  document.querySelectorAll("[data-transcript-mode]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.transcriptMode === transcriptMode));
  });
}

function flashCopyLabel(text) {
  clearTimeout(copyLabelTimer);
  transcriptCopyAll.textContent = text;
  copyLabelTimer = setTimeout(() => { transcriptCopyAll.textContent = "全文をコピー"; }, 2000);
}

document.querySelectorAll("[data-transcript-mode]").forEach((button) => {
  button.addEventListener("click", () => {
    transcriptMode = button.dataset.transcriptMode;
    localStorage.setItem(TRANSCRIPT_MODE_KEY, transcriptMode);
    showTranscriptMode();
  });
});

transcriptTimes.addEventListener("change", () => {
  localStorage.setItem(TRANSCRIPT_TIMES_KEY, transcriptTimes.checked ? "1" : "0");
  if (currentAnalysis) renderTranscriptText(currentAnalysis);
});

transcriptCopyAll.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(transcriptText.value);
    flashCopyLabel("コピーしました");
  } catch {
    transcriptText.focus();
    transcriptText.select();
    flashCopyLabel("Ctrl+Cでコピー");
  }
});

function setTranscriptOpen(open) {
  transcriptOpen = open;
  localStorage.setItem(TRANSCRIPT_OPEN_KEY, open ? "1" : "0");
  updateTranscriptPanel();
  if (currentAnalysis && !resultPanel.hidden) renderChatChart(currentAnalysis);
}

transcriptToggle.addEventListener("click", () => setTranscriptOpen(!transcriptOpen));
document.getElementById("transcript-close").addEventListener("click", () => {
  setTranscriptOpen(false);
  transcriptToggle.focus({ preventScroll: true });
});

function renderSuperchats(data) {
  const list = document.getElementById("superchats");
  const countEl = document.getElementById("superchat-count");
  const items = data.superchats || [];
  const paidLabel = analysisPlatform(data) === "twitch" ? "ビッツ" : "スーパーチャット";
  if (!data.superchat_checked) {
    countEl.textContent = "";
    const failure = superchatFailures.get(data.video_id);
    if (failure) {
      showSuperchatFailure(data.video_id, failure);
    } else {
      list.innerHTML = `<p class="hint">${paidLabel}の情報を確認しています…</p>`;
    }
    return;
  }
  countEl.textContent = items.length ? `${items.length} 件` : "";
  if (!items.length) {
    list.innerHTML = `<p class="hint">このアーカイブに${paidLabel}はありません。</p>`;
    return;
  }
  list.innerHTML = items.map((item) => `
    <a class="super" href="${watchUrl(data.video_id, item.t - CHAT_LAG_SEC)}" target="_blank" rel="noreferrer">
      <span class="super-time">${formatClock(item.t)}</span>
      <span class="super-amount ${superchatTier(item.amount)}">${escapeHtml(item.amount || "金額不明")}</span>
      <span class="super-text">${escapeHtml(item.text)}</span>
    </a>`).join("");
}

const SUPERCHAT_TIERS_JPY = [
  [10000, "sc-red"],
  [5000, "sc-magenta"],
  [2000, "sc-orange"],
  [1000, "sc-yellow"],
  [500, "sc-green"],
  [200, "sc-lightblue"],
  [0, "sc-blue"],
];
const SUPERCHAT_TIERS_USD = [
  [100, "sc-red"],
  [50, "sc-magenta"],
  [20, "sc-orange"],
  [10, "sc-yellow"],
  [5, "sc-green"],
  [2, "sc-lightblue"],
  [0, "sc-blue"],
];

function superchatTier(amount) {
  const text = String(amount || "").normalize("NFKC").replace(/,/g, "");
  const match = text.match(/\d+(?:\.\d+)?/);
  if (!match) return "sc-unknown";
  const value = Number(match[0]);
  let tiers = null;
  if (/[¥￥円]|JPY/i.test(text)) tiers = SUPERCHAT_TIERS_JPY;
  else if (/\$|US/.test(text)) tiers = SUPERCHAT_TIERS_USD;
  else if (/bits?/i.test(text)) {
    if (value >= 10000) return "sc-red";
    if (value >= 5000) return "sc-magenta";
    if (value >= 1000) return "sc-orange";
    if (value >= 100) return "sc-yellow";
    return "sc-blue";
  }
  if (!tiers) return "sc-unknown";
  return tiers.find(([min]) => value >= min)[1];
}

const superchatAttempted = new Set();
const superchatFailures = new Map();

function showSuperchatFailure(videoId, message) {
  const list = document.getElementById("superchats");
  list.innerHTML = `
    <div class="notice">
      <p>${escapeHtml(message)}</p>
      <button type="button" class="small" id="superchat-retry">再試行</button>
    </div>`;
  document.getElementById("superchat-retry").addEventListener("click", () => refreshSuperchats(videoId));
}

async function refreshSuperchats(videoId) {
  const list = document.getElementById("superchats");
  superchatAttempted.add(videoId);
  superchatFailures.delete(videoId);
  const paidLabel = analysisPlatform(currentAnalysis) === "twitch" ? "ビッツ" : "スーパーチャット";
  list.innerHTML = `<p class="hint">${paidLabel}の情報を確認しています…</p>`;
  const response = await fetch(`/api/analyses/${videoId}/chat/refresh`, { method: "POST" });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    superchatFailures.set(videoId, payload.detail || `${paidLabel}を確認できませんでした`);
    if (currentVideoId === videoId) showSuperchatFailure(videoId, superchatFailures.get(videoId));
    return;
  }
  if (currentVideoId !== videoId) return;
  const data = await fetchAnalysis(videoId);
  if (currentVideoId !== videoId) return;
  renderResult(data);
}

const CHART_HEIGHT = 190;
const CHAT_LAG_SEC = 10;
const CHART_LABELED_RANKS = 5;
let currentAnalysis = null;

const CHART_INTERVAL_KEY = "chartInterval";
const INTERVAL_MIN_SEC = 30;
const INTERVAL_MAX_SEC = 3600;
const intervalEl = document.getElementById("interval");
const intervalInput = document.getElementById("interval-minutes");
const intervalStatus = document.getElementById("interval-status");
let chartInterval = validInterval(Number(localStorage.getItem(CHART_INTERVAL_KEY)));
let intervalRequest = 0;

function validInterval(seconds) {
  return seconds >= INTERVAL_MIN_SEC && seconds <= INTERVAL_MAX_SEC ? Math.round(seconds) : 0;
}

function formatInterval(seconds) {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes ? `${minutes}分` : ""}${rest ? `${rest}秒` : ""}`;
}

async function fetchAnalysis(videoId) {
  const query = chartInterval ? `?bin_sec=${chartInterval}` : "";
  const response = await fetch(`/api/analyses/${videoId}${query}`);
  if (!response.ok) throw new Error("解析結果を読み込めませんでした");
  return response.json();
}

function updateIntervalControls() {
  let preset = false;
  intervalEl.querySelectorAll("[data-interval]").forEach((button) => {
    const active = Number(button.dataset.interval) === chartInterval;
    button.setAttribute("aria-pressed", String(active));
    preset = preset || active;
  });
  intervalInput.value = preset ? "" : String(Number((chartInterval / 60).toFixed(2)));
}

async function setChartInterval(seconds) {
  chartInterval = seconds;
  localStorage.setItem(CHART_INTERVAL_KEY, String(seconds));
  updateIntervalControls();
  const videoId = currentVideoId;
  if (!videoId) return;
  const request = ++intervalRequest;
  intervalStatus.textContent = "計算しています…";
  try {
    const data = await fetchAnalysis(videoId);
    if (request !== intervalRequest || currentVideoId !== videoId) return;
    currentAnalysis.chat_timeline = data.chat_timeline;
    currentAnalysis.highlights = data.highlights;
    renderChatChart(currentAnalysis);
    renderHighlights(currentAnalysis);
    intervalStatus.textContent = "";
  } catch (error) {
    if (request === intervalRequest) intervalStatus.textContent = "更新できませんでした。サーバーが動いているか確認してください。";
  }
}

intervalEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-interval]");
  if (button) setChartInterval(Number(button.dataset.interval));
});
intervalInput.addEventListener("change", () => {
  if (!intervalInput.value) {
    updateIntervalControls();
    return;
  }
  const seconds = validInterval(Number(intervalInput.value) * 60);
  if (seconds) setChartInterval(seconds);
  else intervalStatus.textContent = "0.5〜60分で入力してください";
});
updateIntervalControls();

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(s).padStart(2, "0")}`;
}

function niceMax(value) {
  if (value <= 0) return 1;
  const exp = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 5, 10].find((n) => n * exp >= value);
  return step * exp;
}

function renderChatChart(data) {
  const el = document.getElementById("chat-chart");
  const timeline = data.chat_timeline || {};
  const bins = timeline.bins || [];
  const binSec = timeline.bin_sec || 0;
  intervalEl.hidden = !bins.length;
  if (!bins.length || !binSec) {
    el.innerHTML = `<p class="hint">チャットが取得できていないため、グラフはありません。</p>`;
    return;
  }

  const width = Math.max(320, el.clientWidth);
  const pad = { l: 40, r: 10, t: 20, b: 24 };
  const span = Math.max(bins[bins.length - 1].t + 1, Math.min(bins.length * binSec, Number(data.duration) || Infinity));
  const binEnd = (bin) => Math.min(bin.t + binSec, span);
  const yMax = niceMax(Math.max(...bins.map((b) => b.count)));
  const x = (t) => pad.l + (t / span) * (width - pad.l - pad.r);
  const y = (v) => pad.t + (1 - v / yMax) * (CHART_HEIGHT - pad.t - pad.b);
  const base = y(0);

  const areaPath = (key) => {
    const points = bins.map((b) => `${x((b.t + binEnd(b)) / 2).toFixed(1)},${y(b[key]).toFixed(1)}`);
    points.unshift(`${x(0)},${y(bins[0][key]).toFixed(1)}`);
    points.push(`${x(span)},${y(bins[bins.length - 1][key]).toFixed(1)}`);
    return `M${x(0)},${base} L${points.join(" L")} L${x(span)},${base} Z`;
  };

  const yTicks = [0, yMax / 2, yMax].map((v) => `
    <line class="grid" x1="${pad.l}" x2="${width - pad.r}" y1="${y(v)}" y2="${y(v)}" />
    <text class="axis" x="${pad.l - 6}" y="${y(v) + 4}" text-anchor="end">${Math.round(v)}</text>`).join("");

  const xStep = [300, 600, 900, 1800, 3600, 7200].find((s) => span / s <= 8) || 7200;
  const xTicks = [];
  for (let t = 0; t <= span; t += xStep) {
    xTicks.push(`<text class="axis" x="${x(t)}" y="${CHART_HEIGHT - 6}" text-anchor="middle">${formatClock(t)}</text>`);
  }

  const markers = (data.highlights || []).map((item) => {
    const at = item.peak ?? item.start ?? 0;
    const top = item.rank <= CHART_LABELED_RANKS;
    return `
      <g class="marker${top ? " top" : ""}" data-start="${item.start ?? at}">
        <title>#${item.rank} ${escapeHtml(item.label || "")}</title>
        <line x1="${x(at)}" x2="${x(at)}" y1="${pad.t - 4}" y2="${base}" />
        ${top ? `<text x="${x(at)}" y="${pad.t - 8}" text-anchor="middle">${item.rank}</text>` : ""}
      </g>`;
  }).join("");

  const supers = (data.superchats || []).map((item) => {
    const cx = x(Math.min(item.t, span));
    return `
      <g class="super-marker" data-t="${item.t}">
        <title>${formatClock(item.t)} ${escapeHtml(item.amount || "")} ${escapeHtml(item.text)}</title>
        <path class="${superchatTier(item.amount)}" d="M${cx},${base - 9} L${cx + 5},${base - 4} L${cx},${base + 1} L${cx - 5},${base - 4} Z" />
      </g>`;
  }).join("");

  el.innerHTML = `
    <svg width="${width}" height="${CHART_HEIGHT}" role="img" aria-label="チャット数の推移">
      ${yTicks}
      <path class="area-count" d="${areaPath("count")}" />
      <path class="area-react" d="${areaPath("reactions")}" />
      ${xTicks.join("")}
      ${markers}
      ${supers}
      <line class="cursor" y1="${pad.t}" y2="${base}" hidden />
    </svg>
    <div class="chart-tip" hidden></div>
    <p class="chart-note">${formatInterval(binSec)}ごとの件数です。グラフをクリックすると、その少し前から${analysisPlatform(data) === "twitch" ? "Twitch" : "YouTube"}で再生します。</p>
  `;

  const svg = el.querySelector("svg");
  const cursor = el.querySelector(".cursor");
  const tip = el.querySelector(".chart-tip");
  const binAt = (event) => {
    const rect = svg.getBoundingClientRect();
    const t = ((event.clientX - rect.left - pad.l) / (width - pad.l - pad.r)) * span;
    if (t < 0 || t > span) return null;
    return bins[Math.min(bins.length - 1, Math.floor(t / binSec))];
  };

  svg.addEventListener("mousemove", (event) => {
    const bin = binAt(event);
    if (!bin) {
      cursor.setAttribute("hidden", "");
      tip.hidden = true;
      return;
    }
    const cx = x((bin.t + binEnd(bin)) / 2);
    cursor.removeAttribute("hidden");
    cursor.setAttribute("x1", cx);
    cursor.setAttribute("x2", cx);
    tip.hidden = false;
    tip.innerHTML = `<strong>${formatClock(bin.t)}〜${formatClock(binEnd(bin))}</strong> チャット ${bin.count} 件 / 反応 ${bin.reactions} 件`;
    const tipWidth = tip.offsetWidth;
    tip.style.left = `${Math.min(Math.max(cx - tipWidth / 2, 0), width - tipWidth)}px`;
  });
  svg.addEventListener("mouseleave", () => {
    cursor.setAttribute("hidden", "");
    tip.hidden = true;
  });
  svg.addEventListener("click", (event) => {
    const superMarker = event.target.closest(".super-marker");
    if (superMarker) {
      window.open(watchUrl(data.video_id, Number(superMarker.dataset.t) - CHAT_LAG_SEC), "_blank", "noreferrer");
      return;
    }
    const marker = event.target.closest(".marker");
    if (marker) {
      window.open(watchUrl(data.video_id, Number(marker.dataset.start)), "_blank", "noreferrer");
      return;
    }
    const bin = binAt(event);
    if (bin) window.open(watchUrl(data.video_id, bin.t - CHAT_LAG_SEC), "_blank", "noreferrer");
  });
}

let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (currentAnalysis && !resultPanel.hidden) renderChatChart(currentAnalysis);
  }, 150);
});

function cardHtml(videoId, item, ranked) {
  const start = item.start == null ? 0 : (item.start ?? Math.max(0, (item.peak ?? item.start) - 15));
  const url = watchUrl(videoId, start);
  const reasons = (item.reasons || []).map((reason) => `<span>${escapeHtml(reason)}</span>`).join("");
  const transcript = (item.transcript || []).map((seg) => `<div><span class="ts">${escapeHtml(seg.label || "")}</span>${escapeHtml(seg.text)}</div>`).join("");
  const isComment = item.source === "comments";
  const body = isComment ? linkTimestamps(videoId, item.text) : escapeHtml(item.text);
  const text = item.text ? `<div>${body}</div>` : transcript;
  return `
    <article class="hit">
      <div class="hit-time">
        ${ranked ? `<span class="hit-rank">#${item.rank}</span>` : ""}
        <a class="hit-ts" href="${url}" target="_blank" rel="noreferrer">${escapeHtml(item.label || "")}</a>
        ${item.source ? `<span class="hit-source">${sourceLabel(item.source)}</span>` : ""}
      </div>
      <div class="hit-body">
        ${reasons ? `<div class="reasons">${reasons}</div>` : ""}
        ${text ? `<div class="quote${isComment ? " comment" : ""}">${text}</div>` : ""}
        <div class="hit-actions"><a class="button small" href="${url}" target="_blank" rel="noreferrer">${analysisPlatform(currentAnalysis) === "twitch" ? "Twitch" : "YouTube"}で確認</a></div>
      </div>
    </article>
  `;
}

const TIMESTAMP_RE = /(?<!\d)(?:(\d{1,2}):([0-5]\d):([0-5]\d)|(\d{1,3}):([0-5]\d))(?!\d)/g;

function linkTimestamps(videoId, value) {
  const text = String(value ?? "");
  const duration = Number((currentAnalysis || {}).duration) || Infinity;
  let html = "";
  let last = 0;
  for (const match of text.matchAll(TIMESTAMP_RE)) {
    const [stamp, h, m, s, mm, ss] = match;
    const seconds = h !== undefined
      ? Number(h) * 3600 + Number(m) * 60 + Number(s)
      : Number(mm) * 60 + Number(ss);
    if (seconds > duration + 1) continue;
    html += escapeHtml(text.slice(last, match.index));
    html += `<a class="stamp" href="${watchUrl(videoId, seconds)}" target="_blank" rel="noreferrer">${stamp}</a>`;
    last = match.index + stamp.length;
  }
  return html + escapeHtml(text.slice(last));
}

function sourceLabel(source) {
  return { transcript: "文字起こし", comments: "コメント欄", chat: "チャット" }[source] || source;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function notePollFailure() {
  pollFailures += 1;
  if (pollFailures < 3) return;
  clearInterval(pollTimer);
  setBusy(false);
  progressEl.textContent = SERVER_LOST;
}

async function pollJob(jobId) {
  let response;
  try {
    response = await fetch(`/api/jobs/${jobId}`);
  } catch {
    notePollFailure();
    return;
  }
  let job;
  try {
    job = await response.json();
  } catch {
    notePollFailure();
    return;
  }
  if (!response.ok) {
    clearInterval(pollTimer);
    setBusy(false);
    progressEl.textContent = job.detail || "進捗を確認できません。ページを再読み込みしてください。";
    return;
  }
  pollFailures = 0;
  progressEl.hidden = false;
  progressEl.textContent = job.message || job.stage;
  if (job.status === "done") {
    clearInterval(pollTimer);
    setBusy(false);
    const data = await fetchAnalysis(job.video_id);
    renderResult(data);
    await loadHistory();
    return;
  }
  if (job.status === "error") {
    clearInterval(pollTimer);
    setBusy(false);
    progressEl.textContent = `失敗: ${job.message}`;
    return;
  }
  if (job.status === "cancelled") {
    clearInterval(pollTimer);
    setBusy(false);
    progressEl.textContent = job.message || "解析を中断しました";
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = new FormData();
  body.append("url", document.getElementById("url").value.trim());
  body.append("model", document.getElementById("model").value);
  body.append("device", deviceSelect.value);
  body.append("platform", platformSelect.value || "youtube");
  const uploadKeys = platformSelect.value === "twitch" ? ["audio", "chat"] : ["audio", "chat", "comments"];
  for (const key of uploadKeys) {
    const file = document.getElementById(key).files[0];
    if (file) body.append(key, file);
  }
  progressEl.hidden = false;
  progressEl.textContent = "解析を開始しています";
  setBusy(true);
  try {
    const response = await fetch("/api/analyze", { method: "POST", body });
    const payload = await response.json();
    if (!response.ok) {
      setBusy(false);
      progressEl.textContent = payload.detail || "開始できませんでした";
      return;
    }
    if (payload.already_running) {
      progressEl.textContent = payload.message || "いま別の解析が進んでいます";
    }
    watchJob(payload.job_id);
  } catch {
    setBusy(false);
    progressEl.textContent = SERVER_LOST;
  }
});

document.getElementById("search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!currentVideoId) return;
  const q = document.getElementById("query").value.trim();
  const scope = document.getElementById("search-scope").value;
  const note = document.getElementById("comment-search-note");
  const twitchResult = analysisPlatform(currentAnalysis) === "twitch";
  if (!twitchResult && (scope === "comments" || scope === "all") && currentVideoId) {
    const current = await fetch(`/api/analyses/${currentVideoId}`).then((res) => res.json());
    if (!current.comment_texts || !current.comment_texts.length) {
      note.hidden = false;
      note.textContent = "コメント欄全体を取得しています";
      const refreshed = await fetch(`/api/analyses/${currentVideoId}/comments/refresh`, { method: "POST" });
      const refreshedPayload = await refreshed.json();
      if (!refreshed.ok) {
        note.textContent = refreshedPayload.detail || "コメント欄を取得できませんでした。保存済みの時刻付きコメントだけ検索します。";
      } else {
        note.textContent = refreshedPayload.detail || `コメント ${refreshedPayload.count} 件を保存しました`;
      }
    } else {
      note.hidden = true;
    }
  } else {
    note.hidden = true;
  }
  const data = await fetch(`/api/analyses/${currentVideoId}/search?q=${encodeURIComponent(q)}&scope=${encodeURIComponent(scope)}`).then((res) => res.json());
  const hits = data.hits || [];
  document.getElementById("search-hits").innerHTML = hits.length
    ? hits.map((hit) => cardHtml(currentVideoId, { ...hit, reasons: [`一致: ${(hit.queries || []).join(", ")}`] }, false)).join("")
    : `<p class="hint">一致するコメントや発言はありません。</p>`;
});

document.getElementById("source-status").addEventListener("click", async (event) => {
  const source = event.target.dataset.retry;
  if (!source || !currentVideoId) return;
  const body = new FormData();
  body.append("source", source);
  body.append("model", document.getElementById("model").value);
  body.append("device", deviceSelect.value);
  progressEl.hidden = false;
  progressEl.textContent = "再取得を開始しています";
  retrying = true;
  setBusy(true);
  try {
    const response = await fetch(`/api/analyses/${currentVideoId}/retry`, { method: "POST", body });
    const payload = await response.json();
    if (!response.ok) {
      setBusy(false);
      progressEl.textContent = payload.detail || "再取得を開始できませんでした";
      return;
    }
    if (payload.already_running) {
      progressEl.textContent = payload.message || "いま別の解析が進んでいます";
    }
    watchJob(payload.job_id);
  } catch {
    setBusy(false);
    progressEl.textContent = SERVER_LOST;
  }
});

historyEl.addEventListener("click", async (event) => {
  const openId = event.target.dataset.open;
  const deleteId = event.target.dataset.delete;
  if (openId) {
    const data = await fetchAnalysis(openId);
    renderResult(data);
  }
  if (deleteId) {
    await fetch(`/api/analyses/${deleteId}`, { method: "DELETE" });
    if (currentVideoId === deleteId) {
      resultPanel.hidden = true;
      updateTranscriptPanel();
    }
    await loadHistory();
  }
});

async function loadSystemInfo() {
  const info = await fetch("/api/system").then((res) => res.json());
  document.getElementById("gpu-label").textContent = info.label || info.gpu_name || "不明";
  const select = document.getElementById("model");
  select.innerHTML = (info.models || []).map((name) => {
    const selected = name === info.default_model ? " selected" : "";
    return `<option value="${name}"${selected}>${modelLabels[name] || name}</option>`;
  }).join("");
  setupDevices(info);
}

function setupDevices(info) {
  const hasGpu = info.device === "cuda";
  const gpuOption = deviceSelect.querySelector('option[value="cuda"]');
  gpuOption.disabled = !hasGpu;
  gpuOption.textContent = hasGpu ? `GPU（${info.gpu_name}）` : "GPU（使えません）";
  deviceSelect.value = hasGpu && localStorage.getItem(DEVICE_KEY) !== "cpu" ? "cuda" : "cpu";
}

async function refreshEstimate() {
  const url = document.getElementById("url").value.trim();
  const model = document.getElementById("model").value;
  const etaEl = document.getElementById("eta-label");
  if (!url) {
    etaEl.textContent = "URLを入れると表示します";
    return;
  }
  etaEl.textContent = "予測時間を計算しています";
  const platform = platformSelect.value || "youtube";
  const response = await fetch(`/api/estimate?url=${encodeURIComponent(url)}&model=${encodeURIComponent(model)}&device=${deviceSelect.value}&platform=${encodeURIComponent(platform)}`);
  const payload = await response.json();
  if (!response.ok) {
    etaEl.textContent = payload.detail || "予測できませんでした";
    return;
  }
  const minutes = Math.round((payload.duration || 0) / 60);
  etaEl.textContent = `${payload.eta_label}（動画 ${minutes}分 / ${payload.model} / ${deviceLabels[payload.device] || payload.device}）`;
}

function scheduleEstimate() {
  clearTimeout(estimateTimer);
  estimateTimer = setTimeout(() => {
    refreshEstimate().catch(() => {
      document.getElementById("eta-label").textContent = "予測できませんでした";
    });
  }, 400);
}

document.getElementById("url").addEventListener("input", scheduleEstimate);
platformSelect.addEventListener("change", () => {
  applyPlatformForm();
  scheduleEstimate();
});
applyPlatformForm();
document.getElementById("model").addEventListener("change", scheduleEstimate);
deviceSelect.addEventListener("change", () => {
  localStorage.setItem(DEVICE_KEY, deviceSelect.value);
  scheduleEstimate();
});

async function resumeActiveJob() {
  const active = await fetch("/api/jobs/active").then((res) => res.json());
  if (active.job_id) {
    progressEl.hidden = false;
    progressEl.textContent = active.message || "解析中です";
    watchJob(active.job_id);
  }
}

cancelBtn.addEventListener("click", openCancelDialog);
document.getElementById("cancel-no").addEventListener("click", closeCancelDialog);
document.getElementById("cancel-yes").addEventListener("click", () => {
  confirmCancel().catch(() => {
    cancelBtn.disabled = false;
    progressEl.textContent = "中断できませんでした";
  });
});
cancelDialog.addEventListener("click", (event) => {
  if (event.target === cancelDialog) closeCancelDialog();
});

loadSystemInfo().catch(() => {
  document.getElementById("gpu-label").textContent = "GPU情報を取得できませんでした";
});
loadHistory();
resumeActiveJob();

const settingsPanel = document.getElementById("settings-panel");
const settingsStatus = document.getElementById("settings-status");

async function openSettings() {
  settingsPanel.hidden = false;
  settingsStatus.textContent = "";
  try {
    const config = await fetch("/api/mcp-config").then((res) => res.json());
    document.getElementById("mcp-cursor").value = config.cursor;
    document.getElementById("mcp-claude").value = config.claude_desktop;
    document.getElementById("mcp-codex").value = config.codex_toml;
    document.getElementById("mcp-chatgpt-command").textContent = config.chatgpt_desktop.command;
    document.getElementById("mcp-chatgpt-args").textContent = config.chatgpt_desktop.args.join(" ");
    document.getElementById("mcp-chatgpt-cwd").textContent = config.chatgpt_desktop.cwd;
  } catch (error) {
    settingsStatus.textContent = "設定文を読み込めませんでした。サーバーが動いているか確認してください。";
  }
}

document.getElementById("settings-open").addEventListener("click", openSettings);
document.getElementById("settings-close").addEventListener("click", () => {
  settingsPanel.hidden = true;
});
settingsPanel.addEventListener("click", async (event) => {
  if (event.target === settingsPanel) {
    settingsPanel.hidden = true;
    return;
  }
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  const source = document.getElementById(button.dataset.copy);
  try {
    await navigator.clipboard.writeText(source.value ?? source.textContent);
    settingsStatus.textContent = "コピーしました";
  } catch (error) {
    settingsStatus.textContent = "コピーできませんでした。文字を選んでコピーしてください。";
  }
});
