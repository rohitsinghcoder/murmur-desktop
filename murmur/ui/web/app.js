"use strict";

// Additional line symbols share the weight of the bundled Phosphor set.
const strokes = {
  letters: "M2 19 8 5l6 14M4 14h8M16 11q5-2 5 2v6m0-5c-8-1-7 7-1 4",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  speed: "M3 19a10 10 0 1 1 18 0H3ZM12 14l5-6M5 12h1m12 0h1M12 5v1M7 8l.7.7",
  flame: "M12 22c-5 0-8-3.5-8-8 0-3 1.5-5 3-6.5-.2 2 .7 3.5 1.6 4C11 8 12 5 11 2c5 2.5 9 7 9 12 0 4.5-3.5 8-8 8Zm0 0c-4 0-4-4 .5-8 4 4 3 8-.5 8Z",
  pause: "M9 6v12m6-12v12",
  play: "M7 5v14l11-7Z",
  wave: "M2 11v2m4-6v10m4-14v18m4-13v8m4-11v14m4-9v4",
};
const SIZES = {
  btn: 16, toast: 16, "row-lock": 20, "seg-icon": 16, "pair-arrow": 16, "panel-ic": 19,
  "retry-icon": 18, "mini-tag": 12, "stat-label": 18,
};

function svg(name, size = 18) {
  if (strokes[name]) {
    return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" stroke-width="${name === "pause" ? 2.6 : 1.8}" stroke-linejoin="round" stroke-linecap="round">
      <path d="${strokes[name]}"/></svg>`;
  }
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 256 256" fill="currentColor">${ICONS[name]}</svg>`;
}

const LOGO = `<svg aria-hidden="true" viewBox="0 0 34 34" fill="currentColor">
  <rect x="0" y="11" width="5" height="12" rx="2.5"/>
  <rect x="7" y="2" width="5" height="30" rx="2.5"/>
  <rect x="14" y="8" width="5" height="18" rx="2.5"/>
  <rect x="21" y="4" width="5" height="26" rx="2.5"/>
  <rect x="28" y="12" width="5" height="10" rx="2.5"/>
</svg>`;

// Friendlier names for the apps text was typed into.
const APPS = {
  chrome: "Chrome", msedge: "Edge", firefox: "Firefox", brave: "Brave", opera: "Opera", arc: "Arc",
  code: "VS Code", cursor: "Cursor", windsurf: "Windsurf", devenv: "Visual Studio", idea64: "IntelliJ",
  whatsapp: "WhatsApp", discord: "Discord", slack: "Slack", telegram: "Telegram", "ms-teams": "Teams",
  teams: "Teams", zoom: "Zoom", notepad: "Notepad", winword: "Word", excel: "Excel", powerpnt: "PowerPoint",
  outlook: "Outlook", onenote: "OneNote", notion: "Notion", obsidian: "Obsidian", claude: "Claude",
  chatgpt: "ChatGPT", explorer: "File Explorer", windowsterminal: "Terminal", powershell: "PowerShell",
  cmd: "Command Prompt", spotify: "Spotify", murmur: "Murmur",
};

// The page's title bar, which Windows treats as the window's caption (ui/frame.py).
const TITLEBAR_H = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--titlebar-h")) || 36;

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// A phrase as Murmur matches it: any case, spaces or hyphens between words (replace._key).
const phraseKey = (s) => s.toLowerCase().replace(/[\s-]+/g, " ").trim();
const tidy = (s) => s.trim().replace(/\s+/g, " ");
const byText = (a, b) => a.localeCompare(b, undefined, { sensitivity: "base" });
const sameList = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const short = (s, n = 28) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);

let bridge = null;
let state = {};
let entries = [];

function paintIcons(root = document) {
  $$("[data-icon]", root).forEach((el) => {
    const parentCls = el.parentElement ? [...el.parentElement.classList] : [];
    const cls = [...el.classList, ...parentCls].find((c) => SIZES[c]);
    el.innerHTML = svg(el.dataset.icon, SIZES[cls] || 17);
    el.style.display = "inline-flex";
  });
  $$("[data-logo]", root).forEach((el) => (el.innerHTML = LOGO));
}

function keycaps(labels) {
  return `<span class="keys">${labels.map((l) => `<kbd class="key">${esc(l)}</kbd>`).join('<span class="plus">+</span>')}</span>`;
}

// A short floating toast at the bottom. With `action` ("Undo"), Ctrl+Z triggers it too.
function toast(text, { icon = "check", action = null, onAction = null, ms = action ? 4000 : 1800 } = {}) {
  const t = $("[data-toast]");
  $("[data-toast-icon]").innerHTML = svg(icon, SIZES.toast);
  $("[data-toast-text]").textContent = text;
  const button = $("[data-toast-action]");
  button.hidden = !action;
  button.textContent = action || "";
  button.onclick = () => { hideToast(); onAction(); };
  toast.onUndo = action === "Undo" ? onAction : null;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(hideToast, ms);
}

function hideToast() {
  clearTimeout(toast.timer);
  toast.onUndo = null;
  $("[data-toast]").classList.remove("show");
}

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Good evening" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

// State from Murmur.

function applyState(s) {
  state = s;
  if (historyLoaded && !entries.length) renderHistory();
  $$("[data-hotkey]").forEach((el) => (el.innerHTML = keycaps(s.hotkey)));

  // Paused (from the tray, or here) outranks the model's status.
  const status = $("[data-status]");
  status.className = `status-pill ${s.paused ? "paused" : s.status}`;
  $("[data-status-text]").textContent = s.paused ? "Paused" : s.statusText;
  $("[data-resume]").hidden = !s.paused;
  $("[data-paused-hint]").hidden = !s.paused;
  $("[data-instruction]").hidden = s.paused;
  $("[data-practice]").hidden = s.paused;
  $("[data-practice]").disabled = s.status !== "ready";
  const toggle = $("[data-status-toggle]");
  toggle.disabled = s.status !== "ready" && !s.paused;
  toggle.innerHTML = svg(s.paused ? "play" : "pause", 17);
  toggle.title = s.paused ? "Resume dictation" : "Pause dictation";
  toggle.setAttribute("aria-label", toggle.title);
  const local = (s.offlineModelLabel || s.model).includes("Nemotron") ? "Nemotron 3.5" : "Parakeet v2";
  const engine = cloudName(s);
  $("[data-hero-mode]").textContent = s.cloudActive
    ? engine + " · Cloud"
    : local + (s.options.private_mode ? " · Private" : " · Offline");
  $("[data-engine-chip]").title = `${s.model} — Open engine settings`;
  $("[data-version]").textContent = `Version ${s.version} · ${s.cloudActive ? "Hybrid AI + local voice typing for Windows" : "Private on-device voice typing for Windows"}`;
  $("[data-version-title]").textContent = `Version ${s.version}`;
  $("[data-model]").textContent = s.model;
  $("[data-offline-model]").textContent = s.offlineModelLabel || s.model;
  $("[data-runs-on]").textContent = s.cloudActive ? engine + " + local CPU (sherpa-onnx)" : "Your CPU, with sherpa-onnx";
  $("[data-load]").textContent = s.cloudActive
    ? "Instant (Cloud)"
    : s.loadSecs != null ? `${s.loadSecs.toFixed(1)} s` : (s.status === "ready" ? "Ready" : "Loading…");
  const srcNote = s.lastSource ? ` · ${s.lastSource}` : "";
  $("[data-latency]").textContent = s.lastLatencyMs == null ? "None yet" : `${s.lastLatencyMs} ms${srcNote}`;
  $("[data-datadir]").textContent = s.dataDir;
  $("[data-reset]").hidden = s.isDefaultHotkey || recording;
  const hasAnyLocal = !!(s.models?.parakeet || s.models?.nemotron);
  $("[data-speed]").disabled = s.status !== "ready" || !hasAnyLocal || speedRunning;

  applyTheme(s.theme, s.resolvedTheme);
  $$("[data-startup]").forEach((b) => { if (!b.disabled) setSwitch(b, s.startup); });
  $$("[data-option]").forEach((b) => setSwitch(b, s.options[b.dataset.option]));
  renderSetup();
  renderRetryBanner(s);
  renderEngine(s);
  setRadios($('[data-radios="keep_history"]'), s.options.keep_history);
  showMic();
  renderWords();
  renderSnippets();
}

function renderRetryBanner(s) {
  const banner = $("[data-retry-banner]");
  const ms = s.pendingRetryMs;
  banner.hidden = !ms;
  if (!ms) return;
  $("[data-retry-title]").textContent = `Unsent recording (${(ms / 1000).toFixed(1)} s)`;
  $("[data-retry-go]").disabled = retryRunning;
  $("[data-retry-dismiss]").disabled = retryRunning;
}

const CLEANUP_SUMMARIES = {
  smart: "Remove fillers and correct mistakes while keeping your tone.",
  polish: "Refine grammar and formatting for messages and notes.",
  exact: "Keep the raw transcript. Skip commands, formatting, snippets and voice edits.",
};

const LANG_SUMMARIES = {
  en: "Use English for all dictations.",
  hi: "Speak Hindi with cloud recognition or local Nemotron.",
  hinglish: "Write Hindi in Latin letters and keep English terms. Experimental.",
  auto: "Detects language automatically when you switch.",
};

function cloudName(s) {
  if (s.route === "live") return "Gemini Live";
  if (s.route === "gemini") return "Gemini";
  return s.options.cloud_model === "fast" ? "Whisper Turbo" : "Whisper v3";
}

function renderPipeline(s) {
  const label = s.cloudActive ? cloudName(s) : (s.options.private_mode ? "Private" : "On device");
  $("[data-pipeline]").textContent = "Mic  →  " + label + "  →  Text";
}

function renderEngine(s) {
  const o = s.options || {};
  const hybrid = o.engine_mode !== "offline" && !o.private_mode;
  const provider = o.provider || "groq";
  const groq = s.route === "groq" || provider === "groq";
  const allowSmart = o.digits && o.voice_commands && o.remove_fillers;
  setRadios($('[data-radios="provider"]'), provider);
  $("[data-mode-row]").hidden = !!o.private_mode;
  $("[data-groq-model]").hidden = !hybrid || !["groq", "auto"].includes(provider);
  $("[data-provider-desc]").textContent = {
    auto: "Allow both services. Prefer Gemini for Smart and multilingual speech. Either can recover failed clips.",
    gemini: "Transcribe 1 handles speech and Smart formatting in one request for clips under a minute.",
    live: "Stream as you speak. Gemini Transcribe 1 can recover interrupted streams.",
    groq: "Use Whisper for speech recognition and Qwen for optional cleanup.",
  }[provider];
  const style = o.cleanup_style || "smart";
  const cloudModel = o.cloud_model || "accurate";
  const lang = o.language || "en";
  const offline = o.offline_model || "auto";

  setRadios($('[data-radios="engine_mode"]'), o.engine_mode || "hybrid");
  setRadios($('[data-radios="cleanup_style"]'), style);
  setRadios($('[data-radios="cloud_model"]'), cloudModel);
  setRadios($('[data-radios="language"]'), lang);
  setRadios($('[data-radios="offline_model"]'), offline);

  renderPipeline(s);

  $("[data-mode-desc]").textContent = hybrid
    ? (s.cloudActive ? "Use " + cloudName(s) + " with local recovery when available."
      : "Using your local model. Check the selected provider’s key and quota.")
    : "Transcribe on this PC without sending audio to a service.";

  $$("[data-cloud-only]").forEach((el) => (el.hidden = !hybrid));
  if (!hybrid) {
    for (const provider of ["gemini", "groq"]) {
      $("[data-" + provider + "-panel]").hidden = true;
      $("[data-" + provider + "-input]").value = "";
    }
  }
  $("[data-tone-row]").hidden = !hybrid || !groq || !allowSmart || style === "exact";
  $("[data-gemini-summary]").textContent = s.geminiKey ? "Key configured" : "Add a Google AI Studio key";
  $("[data-gemini-toggle-text]").textContent = s.geminiKey ? "Edit / Test" : "Add key";
  const usage = s.geminiUsage || {};
  const usageEl = $("[data-google-usage]");
  usageEl.title = "Local attempts since launch. Check Google quota for project limits.";
  usageEl.textContent = !s.geminiKey ? "" : usage.cooldown ? "Rate limited"
    : (usage.requests || 0) + " requests · " + (usage.streams || 0) + " live";

  const quotaEl = $("[data-quota-pills]");
  const qChips = [];
  if (s.quota?.stt != null) qChips.push(`<span class="quota-pill">${s.quota.stt.toLocaleString()} STT</span>`);
  if (s.quota?.llm != null) qChips.push(`<span class="quota-pill">${s.quota.llm.toLocaleString()} AI</span>`);
  quotaEl.innerHTML = qChips.join("");

  $("[data-google-info]").textContent = usage.liveCooldown
    ? "Live is busy. Standard Gemini handles recordings during the cooldown."
    : "Usage since launch. Check AI Studio for project limits.";
  const sumEl = $("[data-groq-summary]");
  sumEl.textContent = s.hasCloudKey ? `${s.maskedKey} · encrypted` : "Not set — add a free key to enable Groq Cloud";
  sumEl.classList.toggle("ok", !!s.hasCloudKey);
  sumEl.classList.toggle("warn", !s.hasCloudKey);
  $("[data-groq-toggle-text]").textContent = s.hasCloudKey ? "Edit / Test" : "Add key";

  $("[data-cleanup-desc]").textContent = style === "exact" ? CLEANUP_SUMMARIES.exact
    : !s.cloudActive || !allowSmart ? "Using local formatting to respect your text preferences."
    : style === "polish" && !groq ? "Gemini applies Smart formatting. Select Groq to use Polish."
    : CLEANUP_SUMMARIES[style];
  for (const key of ["digits", "voice_commands", "remove_fillers", "learn_fixes"]) {
    const el = $('[data-option="' + key + '"]');
    if (el) el.disabled = style === "exact" || (key === "learn_fixes" && o.private_mode);
  }
  $("[data-cloud-model-desc]").textContent = cloudModel === "fast"
    ? "Prefer Turbo and use Whisper v3 if needed."
    : "Prefer Whisper v3 and use Turbo if needed.";
  $("[data-lang-desc]").textContent = LANG_SUMMARIES[lang] || LANG_SUMMARIES.en;

  const hasP = !!s.models?.parakeet;
  const hasN = !!s.models?.nemotron;
  if (["hi", "hinglish"].includes(lang) && (!hasN || offline === "parakeet")) {
    $("[data-lang-desc]").textContent += " Offline use requires Nemotron.";
  }
  const dl = s.models?.downloading;
  const offlineNotes = [];
  if (hasP) offlineNotes.push("Parakeet v2 installed");
  if (hasN) offlineNotes.push("Nemotron 3.5 installed");
  $("[data-offline-desc]").textContent =
    (offline === "nemotron"
      ? "NVIDIA Nemotron 3.5 ASR 0.6B (40 languages incl. Hindi & English, ~800 MB RAM)"
      : offline === "parakeet"
        ? "NVIDIA Parakeet TDT 0.6B v2 (fastest & sharpest English with hotwords)"
        : "Auto uses Parakeet v2 for English and Nemotron 3.5 (0.6B) for Hindi & multilingual")
    + (offlineNotes.length ? ` · ${offlineNotes.join(", ")}.` : ".");

  const dlRow = $("[data-nemotron-download]");
  const dlBtn = $("[data-download-nemotron]");
  const dlMeter = $("[data-download-meter]");
  dlRow.hidden = hasN && dl !== "nemotron";
  dlBtn.disabled = !!dl;
  if (dl !== "nemotron") {
    dlMeter.hidden = true;
    $("[data-download-text]").textContent = "";
  }

  // Privacy card adapts honestly to active mode.
  const privCard = $("[data-privacy-card]");
  privCard.classList.toggle("cloud", !!s.cloudActive);
  $("[data-privacy-icon]").innerHTML = svg(s.cloudActive ? "cloud" : "lock", SIZES["row-lock"]);
  $("[data-privacy-title]").textContent = s.cloudActive
    ? "Hybrid cloud with automatic offline fallback"
    : "On-device transcription";
  $("[data-privacy-desc]").textContent = s.cloudActive
    ? "Your provider receives audio and vocabulary. Smart edits can include selections. " + (["groq", "auto"].includes(provider) ? "Groq cleanup can also use cursor text. " : "") +
      (provider !== "groq" ? "Google may use free-tier content to improve its products." : "")
    : o.private_mode ? "Private mode is on. New dictations stay on this device and out of history."
    : "Murmur transcribes your audio locally on this PC.";
}

// Settings saved as they change. Values go to Murmur as JSON.
function setOption(key, value) {
  state.options[key] = value;
  bridge.setOption(key, JSON.stringify(value), (ok) => {
    if (ok !== false) return;
    toast("Couldn't save that change", { icon: "alert" });
    loadState();
  });
}

function setSwitch(el, on) { el.setAttribute("aria-checked", !!on); }
const isOn = (el) => el.getAttribute("aria-checked") === "true";

function applyTheme(setting, resolved) {
  const root = document.documentElement;
  if (root.dataset.theme !== resolved) {
    // Paint controls and Windows frame together, even on software-rendered WebEngine.
    root.classList.add("instant");
    root.dataset.theme = resolved;
    void root.offsetWidth;
    root.classList.remove("instant");
    bridge.themeShown();
  }
  $$('[data-radios="theme"]').forEach((group) => setRadios(group, setting));
}

// Roving focus for segmented controls and the settings categories.
function wireRadios(group, pick) {
  const radios = $$('[role="radio"]', group);
  radios.forEach((r) => r.addEventListener("click", () => {
    setRadios(group, r.dataset.value);
    pick(r.dataset.value);
  }));
  group.addEventListener("keydown", (e) => {
    const at = radios.indexOf(document.activeElement);
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    const to = step ? (at + step + radios.length) % radios.length : e.key === "Home" ? 0 : e.key === "End" ? radios.length - 1 : -1;
    if (at < 0 || to < 0) return;
    e.preventDefault();
    radios[to].focus();
    radios[to].click();
  });
}

function setRadios(group, value) {
  if (!group) return;
  $$('[role="radio"]', group).forEach((r) => {
    const on = r.dataset.value === value;
    r.classList.toggle("active", on);
    r.setAttribute("aria-checked", on);
    r.tabIndex = on ? 0 : -1;
  });
}

function loadState() { bridge.state((json) => applyState(JSON.parse(json))); }

// Home: stats and history.
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function countUp(el, to) {
  const from = Number(el.dataset.value || 0);
  el.dataset.value = to;
  cancelAnimationFrame(el.counting);
  if (from === to || reducedMotion()) { el.textContent = to.toLocaleString(); return; }
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - start) / 600);
    const eased = 1 - Math.pow(1 - t, 3);
    el.textContent = Math.round(from + (to - from) * eased).toLocaleString();
    if (t < 1) el.counting = requestAnimationFrame(step);
  };
  el.counting = requestAnimationFrame(step);
}

function applyStats(s) {
  applyStats.last = s;
  for (const key of ["words", "wpm", "streak"]) countUp($(`[data-stat="${key}"]`), s[key]);
  $("[data-streak-label]").textContent = s.streak === 1 ? "day" : "days";
  const hours = Math.floor(s.minutesSaved / 60);
  $("[data-saved-text]").innerHTML = (hours ? `${hours.toLocaleString()} <small>h</small> ` : "")
    + `${s.minutesSaved % 60} <small>min</small>`;
  $("[data-saved]").title = "Estimated time saved compared with typing at 40 words per minute";
  $("[data-speed-stat]").title = s.timesFaster > 1 ? `${s.timesFaster.toFixed(1)}× faster than typing at 40 wpm` : "Average words per minute";
  $("[data-stats]").title = `Based on ${s.dictations.toLocaleString()} saved ${s.dictations === 1 ? "dictation" : "dictations"}`;
  $("[data-stats]").hidden = !s.dictations && !$("[data-setup]").hidden;
}

let historyLoaded = false;

function loadHistory() {
  bridge.history((json) => {
    const data = JSON.parse(json);
    const fresh = data.entries;
    const same = historyLoaded && fresh.length === entries.length
      && fresh.every((e, i) => e.time === entries[i].time && e.text === entries[i].text);
    const known = new Set(entries.map((e) => e.time));
    const dictated = historyLoaded && data.stats.dictations > (applyStats.last?.dictations ?? 0);
    const firstLoad = !historyLoaded;
    entries = fresh;
    historyLoaded = true;
    applyStats(data.stats);
    $("[data-greeting]").textContent = greeting();
    if (dictated && !setup.try) { setup.try = true; renderSetup(); }
    if (same && entries.length) return;
    const focused = document.activeElement?.closest?.(".entry")?.dataset.time;
    renderHistory(firstLoad ? () => true : (e) => !known.has(e.time));
    if (focused) $(`.entry[data-time="${focused}"]`)?.focus({ preventScroll: true });
  });
}

function dayLabel(d) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const day = new Date(d); day.setHours(0, 0, 0, 0);
  const diff = Math.round((today - day) / 86400000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
}

function appName(exe) {
  if (!exe) return "";
  const base = exe.replace(/\.exe$/i, "");
  return APPS[base.toLowerCase()] || base.charAt(0).toUpperCase() + base.slice(1);
}

function duration(ms) {
  const s = Math.max(1, Math.round(ms / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

let appFilter = "";
let appCounts = new Map();

function renderAppFilter() {
  appCounts = new Map();
  entries.forEach((e) => {
    const name = appName(e.app);
    if (name) appCounts.set(name, (appCounts.get(name) || 0) + 1);
  });
  if (appFilter && !appCounts.has(appFilter)) appFilter = "";
  const button = $("[data-app-filter]");
  button.hidden = appCounts.size < 2 && !appFilter;
  button.classList.toggle("on", !!appFilter);
  $("[data-app-name]").textContent = appFilter || "All apps";
}

function pickApp() {
  const choose = (name) => () => { appFilter = name; limit = PAGE; renderHistory(); };
  const items = [
    { label: "All apps", icon: appFilter ? null : "check", hint: entries.length.toLocaleString(), action: choose("") },
    ...[...appCounts].sort((a, b) => b[1] - a[1] || byText(a[0], b[0])).map(([name, n]) => (
      { label: name, icon: name === appFilter ? "check" : null, hint: n.toLocaleString(), action: choose(name) })),
  ];
  const r = $("[data-app-filter]").getBoundingClientRect();
  openMenu(r.right, r.bottom + 6, items, true);
}

const PAGE = 100;
let limit = PAGE;
let list = { shown: [], rendered: 0, re: null, lastDay: null, group: null, isNew: () => true };

function renderHistory(isNew = () => false) {
  const box = $("[data-history]");
  const query = $("[data-search]").value.trim();
  const re = query ? new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi") : null;
  renderAppFilter();
  const shown = entries.filter((e) => e.time !== pending?.entry.time
    && (!appFilter || appName(e.app) === appFilter) && (!re || e.text.search(re) >= 0));

  box.replaceChildren();
  list = { shown, rendered: 0, re, lastDay: null, group: null, isNew };

  if (!shown.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    const where = appFilter ? ` in ${appFilter}` : "";
    empty.innerHTML = query || appFilter
      ? `<div class="empty-title">No matches</div><div class="empty-sub">${query
        ? `Nothing you've dictated${esc(where)} contains "${esc(query)}".` : `Nothing dictated${esc(where)}.`}</div>`
      : state.options?.keep_history === "off"
        ? '<div class="empty-title">History is off</div><div class="empty-sub">Change how long to keep dictations in Settings.</div>'
        : `<div class="empty-icon">${svg("wave", 29)}</div>
           <div class="empty-title">No dictations yet</div>
           <div class="empty-sub">Dictate in another app to see your text here.</div>`;
    box.append(empty);
    return;
  }

  appendRows(limit);
}

function appendRows(upTo) {
  const box = $("[data-history]");
  $(".more", box)?.remove();
  const page = list.shown.slice(list.rendered, upTo);
  page.forEach((e, i) => {
    const when = new Date(e.time);
    const day = when.toDateString();
    if (day !== list.lastDay) {
      list.lastDay = day;
      const section = document.createElement("section");
      section.className = "day-group";
      const label = document.createElement("div");
      label.className = "day";
      label.textContent = dayLabel(when);
      list.group = document.createElement("div");
      list.group.className = "entries";
      section.append(label, list.group);
      box.append(section);
    }
    list.group.append(entryRow(e, when, i, list.re, list.isNew(e)));
  });
  list.rendered += page.length;
  list.isNew = () => false;

  const left = list.shown.length - list.rendered;
  if (left > 0) {
    const more = document.createElement("div");
    more.className = "more";
    more.innerHTML = `<button class="btn">Show more</button><span></span>`;
    $("span", more).textContent = `${left.toLocaleString()} older ${left === 1 ? "dictation" : "dictations"}`;
    $("button", more).onclick = (ev) => {
      const next = list.rendered;
      limit = next + PAGE;
      appendRows(limit);
      if (ev.detail === 0) $$(".entry", box)[next]?.focus();
    };
    box.append(more);
  }
}

function marked(text, re) {
  if (!re) return esc(text);
  let out = "", at = 0;
  for (const m of text.matchAll(re)) {
    out += `${esc(text.slice(at, m.index))}<mark>${esc(m[0])}</mark>`;
    at = m.index + m[0].length;
  }
  return out + esc(text.slice(at));
}

function fixTarget(el, x, y) {
  const sel = getSelection();
  let text = "";
  if (sel.rangeCount && !sel.isCollapsed && el.contains(sel.anchorNode) && el.contains(sel.focusNode)) {
    text = String(sel);
  } else if (x != null) {
    const r = document.caretRangeFromPoint?.(x, y);
    const node = r?.startContainer;
    if (node?.nodeType === Node.TEXT_NODE && el.contains(node)) {
      const t = node.textContent, inWord = (c) => /[\p{L}\p{N}'’-]/u.test(c || "");
      let a = r.startOffset, b = r.startOffset;
      while (a > 0 && inWord(t[a - 1])) a--;
      while (b < t.length && inWord(t[b])) b++;
      text = t.slice(a, b);
    }
  }
  text = tidy(text).replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
  return text.length <= 200 ? text : "";
}

function entryRow(e, when, i, re, enter = true) {
  const row = document.createElement("div");
  row.className = enter ? "entry enter" : "entry";
  row.dataset.time = e.time;
  row.tabIndex = 0;
  if (enter && i < 6) row.style.animationDelay = `${i * 18}ms`;
  row.innerHTML = `
    <div class="entry-icon">${svg("wave", 18)}</div>
    <div class="entry-body"><div class="entry-meta"></div><div class="entry-text"></div></div>
    <div class="entry-actions">
      <button class="icon-btn" data-act="copy" aria-label="Copy dictation" title="Copy" tabindex="-1">${svg("copy", 17)}</button>
      <button class="icon-btn" data-act="more" aria-label="More actions" title="More" tabindex="-1">${svg("more", 19)}</button>
    </div>`;
  const textEl = $(".entry-text", row);
  textEl.innerHTML = marked(e.text, re);
  const meta = $(".entry-meta", row);
  const time = when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const details = [time, appName(e.app), e.audioMs && duration(e.audioMs), e.source].filter(Boolean);
  meta.innerHTML = details.map((label) => `<span>${esc(label)}</span>`).join("");
  if (!re && (e.text.length > 300 || e.text.split("\n").length > 4)) {
    const expand = document.createElement("button");
    expand.className = "link expand";
    const toggle = (open) => {
      textEl.classList.toggle("clamped", !open);
      expand.textContent = open ? "Show less" : "Show more";
      expand.setAttribute("aria-expanded", open);
    };
    toggle(false);
    expand.onclick = () => toggle(expand.getAttribute("aria-expanded") !== "true");
    textEl.after(expand);
  }

  const copyBtn = $('[data-act="copy"]', row);
  const copy = (text = e.text) => {
    bridge.copy(text);
    copyBtn.classList.add("done");
    copyBtn.innerHTML = svg("check", 15);
    toast("Copied to clipboard");
    clearTimeout(row.copiedTimer);
    row.copiedTimer = setTimeout(() => { copyBtn.classList.remove("done"); copyBtn.innerHTML = svg("copy", 17); }, 1400);
  };
  const del = { label: "Delete", icon: "trash", danger: true, action: () => removeEntry(e, row) };
  const fixItem = (word, x, y) => ({
    label: word ? `Fix “${short(word)}”…` : "Fix a word…", icon: "edit", action: () => openFix(x, y, word),
  });
  const menu = (x, y, alignRight, word) => {
    const sel = String(getSelection()).trim();
    const selected = sel && textEl.contains(getSelection().anchorNode);
    openMenu(x, y, [
      selected ? { label: "Copy selection", icon: "copy", action: () => copy(sel) } : { label: "Copy", icon: "copy", action: () => copy() },
      fixItem(word, x, y),
      del,
    ], alignRight);
  };

  copyBtn.addEventListener("click", () => copy());
  $('[data-act="more"]', row).addEventListener("click", (ev) => {
    const r = ev.currentTarget.getBoundingClientRect();
    menu(r.right, r.bottom + 6, true, fixTarget(textEl));
  });
  row.addEventListener("contextmenu", (ev) => {
    ev.preventDefault();
    menu(ev.clientX, ev.clientY, false, fixTarget(textEl, ev.clientX, ev.clientY));
  });
  row.addEventListener("keydown", (ev) => {
    if (ev.target !== row) return;
    if (ev.key === "Enter") { ev.preventDefault(); copy(); }
    if (ev.key === "ContextMenu" || (ev.shiftKey && ev.key === "F10")) {
      ev.preventDefault();
      const r = row.getBoundingClientRect();
      menu(r.right - 12, r.top + 12, true, fixTarget(textEl));
    }
  });
  return row;
}

// Undoable row delete.
let pending = null;

function removeEntry(e, row) {
  commitDelete();
  pending = { entry: e, row, timer: setTimeout(commitDelete, 4000) };
  row.classList.add("removing");
  const hide = () => {
    if (pending?.row !== row) return;
    row.hidden = true;
    syncDay(row);
  };
  if (reducedMotion()) { hide(); } else {
    setTimeout(() => {
      if (pending?.row !== row) return;
      row.animate([{ height: `${row.offsetHeight}px` }, { height: "0px", paddingTop: "0px", paddingBottom: "0px" }],
        { duration: 200, easing: "ease-out" }).onfinish = hide;
    }, 200);
  }
  toast("Deleted", { icon: "trash", action: "Undo", onAction: undoDelete });
}

function commitDelete() {
  if (!pending) return;
  const { entry, row } = pending;
  clearTimeout(pending.timer);
  pending = null;
  entries = entries.filter((x) => x.time !== entry.time);
  const at = list.shown.findIndex((e) => e.time === entry.time);
  if (at >= 0) {
    list.shown.splice(at, 1);
    if (at < list.rendered) list.rendered--;
  }
  if (row.isConnected && !row.hidden) {
    row.getAnimations().forEach((a) => a.cancel());
    row.hidden = true;
    syncDay(row);
  }
  bridge.deleteEntry(entry.time);
  if (!list.shown.length) renderHistory();
  else renderAppFilter();
}

function undoDelete() {
  if (!pending) return;
  const { row } = pending;
  clearTimeout(pending.timer);
  pending = null;
  hideToast();
  if (!row.isConnected) { renderHistory(); return; }
  row.getAnimations().forEach((a) => a.cancel());
  row.hidden = false;
  syncDay(row);
  row.classList.remove("removing");
}

function syncDay(row) {
  const group = row.parentElement;
  group.parentElement.hidden = [...group.children].every((r) => r.hidden);
}

// Floating Context Menu.
let menuOpener = null;

function openMenu(x, y, items, alignRight = false) {
  closeFix();
  const menu = $("[data-menu]");
  const active = document.activeElement;
  menuOpener = active?.closest?.(".entry") || active;
  if (menuOpener?.hasAttribute?.("aria-haspopup")) menuOpener.setAttribute("aria-expanded", "true");
  menu.replaceChildren(...items.map((item) => {
    const b = document.createElement("button");
    b.setAttribute("role", "menuitem");
    if (item.danger) b.className = "danger";
    b.innerHTML = `${item.icon ? svg(item.icon, 16) : '<span class="menu-gap"></span>'}<span class="menu-label">${esc(item.label)}</span>`
      + (item.hint ? `<span class="menu-hint">${esc(item.hint)}</span>` : "");
    b.onclick = () => { closeMenu(true); item.action(); };
    return b;
  }));
  menu.hidden = false;
  place(menu, x, y, alignRight);
  menu.classList.remove("open");
  requestAnimationFrame(() => menu.classList.add("open"));
  menu.querySelector("button").focus();
}

function place(el, x, y, alignRight = false) {
  const width = el.offsetWidth, height = el.offsetHeight;
  const top = TITLEBAR_H + 4;
  const left = alignRight ? x - width : x;
  el.style.left = `${Math.max(8, Math.min(left, innerWidth - width - 8))}px`;
  el.style.top = `${Math.max(top, Math.min(y, innerHeight - height - 8))}px`;
}

function closeMenu(refocus = false) {
  const menu = $("[data-menu]");
  if (menu.hidden) return;
  const inside = menu.contains(document.activeElement);
  menu.hidden = true;
  menu.classList.remove("open");
  if (menuOpener?.hasAttribute?.("aria-haspopup")) menuOpener.setAttribute("aria-expanded", "false");
  if (refocus && inside && menuOpener?.isConnected) menuOpener.focus({ preventScroll: true });
}

// Home: fixing a word from History.
let fixFocus = null;

function openFix(x, y, heard) {
  closeMenu();
  const pop = $("[data-fix]");
  fixFocus = document.activeElement;
  $("[data-fix-heard]").value = heard;
  $("[data-fix-word]").value = heard;
  pop.hidden = false;
  place(pop, x, y);
  pop.classList.remove("open");
  requestAnimationFrame(() => pop.classList.add("open"));
  const field = heard ? $("[data-fix-word]") : $("[data-fix-heard]");
  field.focus();
  field.select();
}

function closeFix(refocus = false) {
  const pop = $("[data-fix]");
  if (pop.hidden) return;
  pop.hidden = true;
  pop.classList.remove("open");
  if (refocus && fixFocus?.isConnected) fixFocus.focus();
}

function wireFix() {
  const pop = $("[data-fix]"), heardIn = $("[data-fix-heard]"), wordIn = $("[data-fix-word]");
  pop.addEventListener("submit", (e) => {
    e.preventDefault();
    const heard = tidy(heardIn.value), word = tidy(wordIn.value);
    if (!heard) { heardIn.focus(); return; }
    if (!word) { wordIn.focus(); return; }
    putWord(word, [heard]);
    closeFix(true);
    toast(`Added “${short(word)}” to Dictionary`, { action: "View", onAction: () => { showPage("words"); flashWord(word); } });
  });
  $("[data-fix-cancel]").onclick = () => closeFix(true);
  pop.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); closeFix(true); } });
}

// Settings: the shortcut.
let recording = false;

function setRecording(on) {
  recording = on;
  $("[data-shortcut-idle]").hidden = on;
  $("[data-shortcut-recording]").hidden = !on;
  $("[data-shortcut-card]").classList.toggle("recording", on);
  $("[data-reset]").hidden = state.isDefaultHotkey || on;
}

function showError(text) {
  $("[data-error-text]").textContent = text || "";
  $("[data-shortcut-error]").hidden = !text;
}

function onRecorded(json) {
  const r = JSON.parse(json);
  if (!recording) return;
  setRecording(false);
  if (r.error) showError(r.error);
  else if (r.ok) { showError(""); toast(`Shortcut set to ${r.hotkeyText}`); }
}

// Speed test, Groq key editor, retry banner, and model downloads.
let speedRunning = false;
let retryRunning = false;

function onSpeed(text) {
  speedRunning = false;
  $("[data-speed-result]").textContent = text;
  $("[data-speed-progress]").hidden = true;
  const hasAnyLocal = !!(state.models?.parakeet || state.models?.nemotron);
  $("[data-speed]").disabled = state.status !== "ready" || !hasAnyLocal;
}

function wireKeyEditor(id, name, save, test, signal) {
  const el = suffix => $("[data-" + id + "-" + suffix + "]");
  const panel = el("panel"), input = el("input"), check = el("test");
  const hasKey = () => id === "gemini" ? state.geminiKey : state.hasCloudKey;
  function message(text, ok) {
    const status = el("status");
    status.textContent = text;
    status.hidden = !text;
    status.classList.toggle("ok", !!ok);
    status.classList.toggle("err", !ok && !!text);
  }
  function close() {
    panel.hidden = true;
    input.value = "";
    input.type = "password";
  }
  el("toggle").onclick = () => {
    if (!panel.hidden) return close();
    panel.hidden = false;
    el("reveal").innerHTML = svg("eye", 16);
    message("");
    input.placeholder = hasKey() ? "Test saved key or paste a replacement" : "Paste API key";
    input.focus();
  };
  el("reveal").onclick = () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    el("reveal").innerHTML = svg(show ? "eyeOff" : "eye", 16);
  };
  check.onclick = () => {
    if (!input.value.trim() && !hasKey()) return message("Enter a key first.");
    check.disabled = true;
    check.textContent = "Testing…";
    message("");
    test(input.value.trim() || "__stored__");
  };
  signal?.connect(json => {
    const r = JSON.parse(json);
    check.disabled = false;
    check.textContent = "Test key";
    message(r.message, r.ok);
  });
  el("save").onclick = () => {
    if (!input.value.trim()) return message("Paste a new key to save.");
    save(input.value.trim());
    close();
    toast(name + " API key saved");
  };
  el("clear").onclick = () => {
    save("");
    close();
    toast(name + " API key removed", { icon: "trash" });
  };
  input.onkeydown = e => {
    if (e.key === "Enter") { e.preventDefault(); el("save").click(); }
    if (e.key === "Escape") { e.preventDefault(); close(); }
  };
}

function onRetryResult(json) {
  const r = JSON.parse(json);
  retryRunning = false;
  $("[data-retry-go]").disabled = false;
  $("[data-retry-dismiss]").disabled = false;
  toast(r.message, { icon: r.ok ? "check" : "alert", ms: r.ok ? 2400 : 4000 });
}

function onModelProgress(json) {
  const r = JSON.parse(json);
  if (r.model !== "nemotron") return;
  const meter = $("[data-download-meter]");
  const txt = $("[data-download-text]");
  meter.hidden = false;
  $("i", meter).style.transform = `scaleX(${Math.max(0.02, (r.percent || 0) / 100)})`;
  txt.textContent = r.stage === "verifying"
    ? "Verifying checksum…"
    : r.stage === "unpacking"
      ? "Unpacking model…"
      : `Downloading… ${r.percent}%`;
}

function onModelDownloadDone(json) {
  const r = JSON.parse(json);
  $("[data-download-meter]").hidden = true;
  $("[data-download-text]").textContent = "";
  toast(r.message, { icon: r.ok ? "check" : "alert", ms: r.ok ? 2600 : 5000 });
}

// Settings: microphones.
let mics = { default: null, devices: [] };

function loadMics(then, refresh = false) {
  bridge.microphones(refresh, (json) => { mics = JSON.parse(json); showMic(); if (then) then(); });
}

function showMic() {
  const chosen = state.options?.microphone || "";
  const missing = chosen && !mics.devices.includes(chosen);
  $("[data-mic-name]").textContent = chosen || "System default";
  $("[data-mic]").title = chosen || mics.default || "";
  if (micTest.on) return;
  $("[data-mic-desc]").textContent = missing
    ? "Not connected right now, so Murmur is using the system default."
    : chosen ? "Murmur listens to this microphone." : "System default follows your Windows sound settings.";
  $("[data-mic-desc]").classList.toggle("warn", !!missing);
}

function pickMic() {
  const chosen = state.options.microphone || "";
  const pick = (name) => () => {
    setOption("microphone", name);
    showMic();
    if (micTest.on) startMicTest();
  };
  const items = [
    { label: mics.default ? `System default (${mics.default})` : "System default", icon: chosen ? null : "check", action: pick("") },
    ...mics.devices.map((name) => ({ label: name, icon: name === chosen ? "check" : null, action: pick(name) })),
  ];
  if (chosen && !mics.devices.includes(chosen)) {
    items.push({ label: `${chosen} (not connected)`, icon: "check", action: pick(chosen) });
  }
  const r = $("[data-mic]").getBoundingClientRect();
  openMenu(r.right, r.bottom + 6, items, true);
}

// Start with Windows.
function setStartup(on) {
  $$("[data-startup]").forEach((b) => { setSwitch(b, on); b.disabled = true; });
  bridge.setStartup(on);
}

function onStartup(error) {
  $$("[data-startup]").forEach((b) => (b.disabled = false));
  if (error) toast("Couldn't change the startup shortcut", { icon: "alert" });
  loadState();
}

// Lexicon: words & dictionary.
const MAX_TERM = 100;

function wordList(o = state.options) {
  const words = new Map();
  const get = (w) => words.get(w) || words.set(w, { word: w, heard: [], term: false }).get(w);
  o.vocabulary.forEach((t) => (get(t).term = true));
  o.dictionary.forEach(([h, w]) => get(w).heard.push(h));
  return [...words.values()].sort((a, b) => byText(a.word, b.word));
}

function putWord(word, heard, old = null) {
  const o = state.options, lower = word.toLowerCase();
  const all = wordList(o);
  const absorbed = all.filter((e) => e.word === old?.word || e.word.toLowerCase() === lower);
  const unique = new Map();
  [...heard, ...absorbed.filter((e) => e.word !== old?.word).flatMap((e) => e.heard)].forEach((h) => {
    const k = phraseKey(h);
    if (k && k !== phraseKey(word) && !unique.has(k)) unique.set(k, tidy(h));
  });
  const heardAs = [...unique.values()];
  const gone = new Set(absorbed.map((e) => e.word));
  const vocabulary = o.vocabulary.filter((t) => !gone.has(t));
  if (absorbed.some((e) => e.term) || !heardAs.length) vocabulary.push(word);
  const dictionary = o.dictionary.filter(([h, w]) => !gone.has(w) && !unique.has(phraseKey(h)))
    .concat(heardAs.map((h) => [h, word]));
  all.forEach((e) => {
    if (!gone.has(e.word) && !e.term && !dictionary.some(([, w]) => w === e.word) && e.word.length <= MAX_TERM) {
      vocabulary.push(e.word);
    }
  });
  commitWords(vocabulary, dictionary);
}

function commitWords(vocabulary, dictionary) {
  if (!sameList(vocabulary, state.options.vocabulary)) setOption("vocabulary", vocabulary);
  if (!sameList(dictionary, state.options.dictionary)) setOption("dictionary", dictionary);
  renderWords(true);
}

function removeWord(e) {
  const before = [state.options.vocabulary, state.options.dictionary];
  commitWords(state.options.vocabulary.filter((t) => t !== e.word), state.options.dictionary.filter(([, w]) => w !== e.word));
  toast(`Removed “${short(e.word)}”`, { icon: "trash", action: "Undo", onAction: () => { commitWords(...before); flashWord(e.word); } });
}

function renderWords(force = false) {
  const list = $("[data-word-list]");
  if (!force && $(".editing", list)) return;
  const learned = new Set(state.learnedWords || []);
  const words = wordList();
  $("[data-words-count]").textContent = words.length.toLocaleString();
  const key = JSON.stringify([words, [...learned]]);
  if (!force && key === list.dataset.key) return;
  list.dataset.key = key;
  list.replaceChildren(...words.map((e) => wordRow(e, learned.has(e.word))));
  list.hidden = !words.length;
}

function heardText(heard) {
  return heard.length ? `heard as ${heard.map((h) => `“${h}”`).join(", ")}` : "";
}

function wordRow(e, learned) {
  const row = document.createElement("div");
  row.className = "word";
  row.dataset.word = e.word;
  row.innerHTML = `
    <div class="word-main"><span class="word-text"></span>${learned ? '<span class="badge" title="Learned from a fix you made">Learned</span>' : ""}</div>
    <div class="word-heard"></div>
    <div class="row-actions">
      <button class="icon-btn" data-act="edit" title="Edit">${svg("edit", 15)}</button>
      <button class="icon-btn danger" data-act="remove" title="Remove">${svg("trash", 15)}</button>
    </div>`;
  $(".word-text", row).textContent = e.word;
  $(".word-heard", row).textContent = heardText(e.heard);
  row.title = e.word;
  $('[data-act="edit"]', row).setAttribute("aria-label", `Edit ${e.word}`);
  $('[data-act="remove"]', row).setAttribute("aria-label", `Remove ${e.word}`);
  $('[data-act="edit"]', row).onclick = () => editWord(row, e);
  $('[data-act="remove"]', row).onclick = () => removeWord(e);
  row.addEventListener("dblclick", (ev) => { if (!ev.target.closest("button")) editWord(row, e); });
  return row;
}

function editWord(row, e) {
  renderWords(true);
  row = $(`.word[data-word="${CSS.escape(e.word)}"]`, $("[data-word-list]"));
  const form = document.createElement("form");
  form.className = "word editing";
  form.innerHTML = `
    <input class="field" data-word maxlength="${MAX_TERM}" spellcheck="false" aria-label="Word or name">
    <input class="field" data-heard maxlength="200" spellcheck="false" placeholder="Heard as (optional)" aria-label="Heard as, optional" title="Separate several with commas.">
    <div class="row-actions"><button type="button" class="btn ghost sm" data-act="cancel">Cancel</button><button type="submit" class="btn primary sm">Save</button></div>`;
  const wordIn = $("[data-word]", form), heardIn = $("[data-heard]", form);
  wordIn.value = e.word;
  heardIn.value = e.heard.join(", ");
  const done = () => { renderWords(true); flashWord(e.word, false); };
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const word = tidy(wordIn.value);
    if (!word) { wordIn.focus(); return; }
    putWord(word, heardIn.value.split(",").map(tidy).filter(Boolean), e);
    flashWord(word);
  });
  $('[data-act="cancel"]', form).onclick = done;
  form.addEventListener("keydown", (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); done(); } });
  row.replaceWith(form);
  wordIn.focus();
  wordIn.select();
}

function flashWord(word, highlight = true) {
  const row = $$(".word", $("[data-word-list]")).find((r) => r.dataset.word === word);
  if (!row) return;
  row.scrollIntoView({ block: "nearest" });
  $('[data-act="edit"]', row)?.focus({ preventScroll: true });
  if (highlight) { row.classList.remove("flash"); void row.offsetWidth; row.classList.add("flash"); }
}

function wireWords() {
  const form = $("[data-word-form]"), wordIn = $("[data-word]", form), heardIn = $("[data-heard]", form);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const word = tidy(wordIn.value);
    if (!word) { wordIn.focus(); return; }
    putWord(word, heardIn.value.split(",").map(tidy).filter(Boolean));
    wordIn.value = heardIn.value = "";
    flashWord(word);
    wordIn.focus();
  });
}

// Lexicon: snippets.
function putSnippet(say, text, old = null) {
  const k = phraseKey(say);
  const pairs = state.options.snippets.filter(([f]) => phraseKey(f) !== k && f !== old?.[0]).concat([[say, text]]);
  setOption("snippets", pairs);
  renderSnippets(true);
}

function removeSnippet(pair) {
  const before = state.options.snippets;
  setOption("snippets", before.filter((p) => p[0] !== pair[0] || p[1] !== pair[1]));
  renderSnippets(true);
  toast(`Removed “${short(pair[0])}”`, { icon: "trash", action: "Undo", onAction: () => { setOption("snippets", before); renderSnippets(true); } });
}

function renderSnippets(force = false) {
  const list = $("[data-pair-list]", $("[data-snippets]"));
  if (!force && $(".editing", list)) return;
  const pairs = [...state.options.snippets].sort((a, b) => byText(a[0], b[0]));
  $("[data-snippets-count]").textContent = pairs.length.toLocaleString();
  const key = JSON.stringify(pairs);
  if (!force && key === list.dataset.key) return;
  list.dataset.key = key;
  list.replaceChildren(...pairs.map((pair) => snippetRow(pair)));
  list.hidden = !pairs.length;
}

function snippetRow(pair) {
  const [say, text] = pair;
  const row = document.createElement("div");
  row.className = "pair";
  row.innerHTML = `<span class="pair-from"></span><span class="pair-arrow">${svg("arrow", 14)}</span><span class="pair-to"></span>
    <div class="row-actions">
      <button class="icon-btn" data-act="edit" title="Edit">${svg("edit", 15)}</button>
      <button class="icon-btn danger" data-act="remove" title="Remove">${svg("trash", 15)}</button>
    </div>`;
  $(".pair-from", row).textContent = say;
  $(".pair-to", row).textContent = text;
  $('[data-act="edit"]', row).setAttribute("aria-label", `Edit ${say}`);
  $('[data-act="remove"]', row).setAttribute("aria-label", `Remove ${say}`);
  $('[data-act="edit"]', row).onclick = () => editSnippet(row, pair);
  $('[data-act="remove"]', row).onclick = () => removeSnippet(pair);
  row.addEventListener("dblclick", (ev) => { if (!ev.target.closest("button")) editSnippet(row, pair); });
  return row;
}

function editSnippet(row, pair) {
  const list = $("[data-pair-list]", $("[data-snippets]"));
  const at = $$(".pair", list).indexOf(row);
  renderSnippets(true);
  row = $$(".pair", list)[at];
  const form = document.createElement("form");
  form.className = "pair editing";
  form.innerHTML = `<input class="field" data-from maxlength="200" spellcheck="false" aria-label="When I say">
    <span class="pair-arrow">${svg("arrow", 14)}</span>
    <textarea class="field" data-to rows="1" maxlength="5000" spellcheck="false" aria-label="Text to insert"></textarea>
    <div class="row-actions"><button type="button" class="btn ghost sm" data-act="cancel">Cancel</button><button type="submit" class="btn primary sm" title="Save (Ctrl+Enter)">Save</button></div>`;
  const from = $("[data-from]", form), to = $("[data-to]", form);
  from.value = pair[0];
  to.value = pair[1];
  const save = () => {
    const say = tidy(from.value), text = to.value.trim();
    if (!say) { from.focus(); return; }
    if (!text) { to.focus(); return; }
    putSnippet(say, text, pair);
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); save(); });
  wireSnippetText(to, save);
  $('[data-act="cancel"]', form).onclick = () => renderSnippets(true);
  form.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); renderSnippets(true); } });
  row.replaceWith(form);
  to.dispatchEvent(new Event("input"));
  from.focus();
}

function wireSnippetText(to, save) {
  to.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); save(); } });
  to.addEventListener("input", () => { to.style.height = "auto"; to.style.height = `${to.scrollHeight + 2}px`; });
}

function wireSnippets() {
  const card = $("[data-snippets]");
  const form = $("[data-pair-form]", card), from = $("[data-from]", card), to = $("[data-to]", card);
  const add = () => {
    const say = tidy(from.value), text = to.value.trim();
    if (!say) { from.focus(); return; }
    if (!text) { to.focus(); return; }
    putSnippet(say, text);
    from.value = to.value = "";
    to.dispatchEvent(new Event("input"));
    from.focus();
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); add(); });
  from.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  wireSnippetText(to, add);
}

// Clear history inline confirm.
function confirmClear(on, focus = true) {
  $("[data-clear-idle]").hidden = on;
  $("[data-clear-confirm]").hidden = !on;
  const n = entries.length;
  $("[data-clear-desc]").textContent = on
    ? `Delete all ${n.toLocaleString()} ${n === 1 ? "dictation" : "dictations"}? This can't be undone.`
    : "Export as Markdown or plain text, or delete saved dictations.";
  if (focus) (on ? $("[data-clear-cancel]") : $("[data-clear]")).focus();
}

// First-run checklist & live mic level meter.
const setup = { mic: false, try: false };
const micTest = { on: false, timer: null, heard: 0 };
const MIC_TEST_MS = 10000;
let micCheck = "off";
let micRun = 0;

function renderSetup() {
  const card = $("[data-setup]");
  card.hidden = state.options.onboarded !== false || state.paused;
  $("[data-stats]").hidden = !card.hidden && !entries.length;
  const done = { ...setup, startup: !!state.startup };
  $$("[data-step]", card).forEach((step) => {
    const on = done[step.dataset.step];
    step.classList.toggle("done", on);
    $(".step-mark", step).innerHTML = on ? svg("check", 13) : `<span>${$$("[data-step]", card).indexOf(step) + 1}</span>`;
  });
  $("[data-setup-title]").textContent = setup.mic && setup.try ? "You’re all set" : "Get set up";
  $("[data-setup-close]").textContent = setup.mic && setup.try ? "Done" : "Skip setup";
  syncMicCheck();
}

const pageOn = (name) => $(`[data-page="${name}"]`).classList.contains("active");
const setupListening = () => !$("[data-setup]").hidden && !setup.mic && !state.paused && pageOn("home");

function syncMicCheck(restart = false) {
  const want = document.visibilityState === "visible" && (setupListening() || (micTest.on && pageOn("settings")));
  if (want && (micCheck === "off" || restart)) {
    micCheck = "starting";
    const run = ++micRun;
    bridge.startMicCheck((ok) => {
      if (run !== micRun) return;
      micCheck = ok ? "on" : "off";
      if (ok) return;
      const text = "Couldn't open the microphone. Check Windows microphone access.";
      if (setupListening()) $("[data-mic-check]").textContent = text;
      if (micTest.on) { stopMicTest(); $("[data-mic-desc]").textContent = text; $("[data-mic-desc]").classList.add("warn"); }
    });
  } else if (!want && micCheck !== "off") {
    micCheck = "off";
    micRun++;
    bridge.stopMicCheck();
    if (!setup.mic) $("[data-meter]").style.transform = "scaleX(0)";
  }
}

function startMicTest() {
  clearTimeout(micTest.timer);
  micTest.on = true;
  micTest.heard = 0;
  micTest.timer = setTimeout(stopMicTest, MIC_TEST_MS);
  $("[data-mic-test]").textContent = "Stop";
  $("[data-test-meter]").hidden = false;
  $("[data-test-meter] i").style.transform = "scaleX(0)";
  $("[data-test-meter]").classList.remove("good");
  $("[data-mic-desc]").textContent = "Say something. The meter should move as you talk.";
  $("[data-mic-desc]").classList.remove("warn");
  syncMicCheck(true);
}

function stopMicTest() {
  if (!micTest.on) return;
  clearTimeout(micTest.timer);
  micTest.on = false;
  $("[data-mic-test]").textContent = "Test";
  $("[data-test-meter]").hidden = true;
  showMic();
  syncMicCheck();
}

let heard = 0;
function onMicLevel(level) {
  if (micCheck !== "on") return;
  if (micTest.on) {
    $("[data-test-meter] i").style.transform = `scaleX(${Math.max(0.02, level)})`;
    micTest.heard = level > 0.3 ? micTest.heard + 1 : micTest.heard;
    if (micTest.heard === 4) {
      $("[data-mic-desc]").textContent = "Sounds good. Murmur can hear you.";
      $("[data-test-meter]").classList.add("good");
    }
  }
  if (!setupListening()) return;
  $("[data-meter]").style.transform = `scaleX(${Math.max(0.02, level)})`;
  heard = level > 0.3 ? heard + 1 : 0;
  if (heard >= 4) {
    setup.mic = true;
    $("[data-mic-check]").textContent = "Sounds good. Murmur can hear you.";
    $("[data-meter]").style.transform = "scaleX(1)";
    setTimeout(renderSetup, 1200);
  }
}

// Navigation and wiring.
const PAGES = ["home", "words", "settings", "about", "snippets"];

function showCategory(name) {
  if (name !== "general") {
    stopMicTest();
    if (recording) { bridge.cancelHotkey(); setRecording(false); }
  }
  confirmClear(false, false);
  setRadios($('[data-radios="category"]'), name);
  $$("[data-category]").forEach((el) => { el.hidden = el.dataset.category !== name; });
  $("main").scrollTop = 0;
}

function showPage(name) {
  closeMenu();
  closeFix();
  if (name !== "settings") { confirmClear(false, false); stopMicTest(); }
  if (name === "settings") loadMics();
  if (recording && name !== "settings") { bridge.cancelHotkey(); setRecording(false); }
  $$("[data-nav]").forEach((b) => {
    b.classList.toggle("active", b.dataset.nav === name);
    if (b.dataset.nav === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  $$("[data-page]").forEach((p) => p.classList.toggle("active", p.dataset.page === name));
  $("main").scrollTop = 0;
  syncMicCheck();
}

function wire() {
  $$("[data-window]").forEach((b) => (b.onclick = () => bridge.window(b.dataset.window)));
  addEventListener("wheel", (e) => { if (e.ctrlKey) e.preventDefault(); }, { passive: false });
  addEventListener("blur", () => {
    document.documentElement.classList.add("inactive");
    if (recording) { bridge.cancelHotkey(); setRecording(false); }
  });
  addEventListener("focus", () => document.documentElement.classList.remove("inactive"));
  $$("[data-nav]").forEach((b) => (b.onclick = () => showPage(b.dataset.nav)));

  wireRadios($('[data-radios="category"]'), showCategory);
  showCategory("general");
  $$('[data-radios="theme"]').forEach((group) => wireRadios(group, (theme) => bridge.setTheme(theme)));
  $("[data-status-toggle]").onclick = () => {
    if (state.status === "ready" || state.paused) {
      bridge.setPaused(!state.paused);
    }
  };
  $("[data-resume]").onclick = () => bridge.setPaused(false);
  $("[data-engine-chip]").onclick = () => { showPage("settings"); showCategory("engine"); };
  $("[data-edit-shortcut]").onclick = () => {
    showPage("settings");
    showCategory("general");
    $("[data-change]").focus();
  };

  let debounce;
  const search = () => { limit = PAGE; renderHistory(); };
  $("[data-search]").addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(search, 120); });
  $("[data-search]").addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.target.value = ""; search(); e.target.blur(); }
  });
  $("[data-app-filter]").onclick = pickApp;

  document.addEventListener("keydown", (e) => {
    if ($("[data-practice-dialog]").open) return;
    if (e.ctrlKey && e.key.toLowerCase() === "f") {
      e.preventDefault();
      showPage("home");
      $("[data-search]").focus();
    }
    const page = e.ctrlKey && !e.shiftKey && !e.altKey && PAGES[Number(e.key) - 1];
    if (page) {
      e.preventDefault();
      showPage(page);
    }
    if (e.ctrlKey && e.key.toLowerCase() === "z" && toast.onUndo && !e.target.closest("input, textarea")) {
      e.preventDefault();
      const undo = toast.onUndo;
      hideToast();
      undo();
    }
  });

  $("[data-change]").onclick = () => { showError(""); setRecording(true); bridge.recordHotkey(); };
  $("[data-cancel]").onclick = () => { bridge.cancelHotkey(); setRecording(false); };
  $("[data-reset]").onclick = () => { showError(""); bridge.resetHotkey(); toast("Shortcut set to Right Ctrl"); };
  $("[data-speed]").onclick = () => {
    speedRunning = true;
    $("[data-speed]").disabled = true;
    $("[data-speed-progress]").hidden = false;
    $("[data-speed-result]").textContent = "Transcribing a sample recording…";
    bridge.speedTest();
  };

  wireRadios($('[data-radios="engine_mode"]'), (v) => setOption("engine_mode", v));
  wireRadios($('[data-radios="cleanup_style"]'), (v) => setOption("cleanup_style", v));
  wireRadios($('[data-radios="cloud_model"]'), (v) => setOption("cloud_model", v));
  wireRadios($('[data-radios="language"]'), (v) => setOption("language", v));
  wireRadios($('[data-radios="offline_model"]'), (v) => setOption("offline_model", v));
  wireRadios($('[data-radios="keep_history"]'), (v) => setOption("keep_history", v));

  wireRadios($('[data-radios="provider"]'), v => setOption("provider", v));


  // Pending failed-recording retry banner.
  $("[data-retry-go]").onclick = () => {
    retryRunning = true;
    $("[data-retry-go]").disabled = true;
    $("[data-retry-dismiss]").disabled = true;
    bridge.retryFailed();
  };
  $("[data-retry-dismiss]").onclick = () => bridge.dismissRetry();
  $("[data-download-nemotron]").onclick = () => bridge.downloadModel("nemotron");

  $$("[data-startup]").forEach((b) => (b.onclick = () => setStartup(!isOn(b))));
  $("[data-mic]").onclick = () => loadMics(pickMic, true);
  $("[data-mic-test]").onclick = () => (micTest.on ? stopMicTest() : startMicTest());
  wireWords();
  wireSnippets();
  wireFix();
  $("[data-export]").onclick = () => bridge.exportHistory((message) => { if (message) toast(message); });
  $("[data-clear]").onclick = () => confirmClear(true);
  $("[data-clear-cancel]").onclick = () => confirmClear(false);
  $("[data-clear-yes]").onclick = () => {
    if (pending) { clearTimeout(pending.timer); pending = null; }
    bridge.clearHistory();
    confirmClear(false);
    toast("History cleared");
  };
  $$("[data-option]").forEach((b) => (b.onclick = () => { setSwitch(b, !isOn(b)); setOption(b.dataset.option, isOn(b)); }));
  $("[data-folder]").onclick = () => bridge.openDataFolder();
  $("[data-log]").onclick = () => bridge.openLog();
  $$("[data-link]").forEach((b) => (b.onclick = () => bridge.openLink(b.dataset.link)));
  $("[data-setup-close]").onclick = () => { setOption("onboarded", true); renderSetup(); };
  document.addEventListener("visibilitychange", () => syncMicCheck());
  $("[data-greeting]").textContent = greeting();

  const practice = $("[data-practice-dialog]");
  const tryBox = $("[data-try]");
  const copyPractice = $("[data-practice-copy]");
  $("[data-practice]").onclick = () => {
    practice.showModal();
    tryBox.focus();
  };
  $("[data-practice-close]").onclick = () => practice.close();
  practice.onclose = () => {
    tryBox.value = "";
    copyPractice.disabled = true;
  };
  tryBox.oninput = () => {
    copyPractice.disabled = !tryBox.value.trim();
    if (!copyPractice.disabled && !setup.try) { setup.try = true; renderSetup(); }
  };
  copyPractice.onclick = () => {
    bridge.copy(tryBox.value);
    practice.close();
    toast("Copied to clipboard");
  };

  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest("[data-menu]")) closeMenu();
    if (!e.target.closest("[data-fix], [data-menu]")) closeFix();
  });
  document.addEventListener("keydown", (e) => {
    const menu = $("[data-menu]");
    if (menu.hidden) return;
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); closeMenu(true); }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const buttons = $$("button", menu);
      const at = buttons.indexOf(document.activeElement);
      buttons[(at + (e.key === "ArrowDown" ? 1 : buttons.length - 1)) % buttons.length].focus();
    }
  });
  $("main").addEventListener("scroll", () => { closeMenu(); closeFix(); });
  window.addEventListener("blur", closeMenu);
  document.addEventListener("contextmenu", (e) => { if (!e.target.closest("textarea, input")) e.preventDefault(); });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => e.preventDefault());
}

function connect(b) {
  bridge = b;
  wireKeyEditor("groq", "Groq", k => bridge.setGroqApiKey(k), k => bridge.testGroqApiKey(k), bridge.groqTestResult);
  wireKeyEditor("gemini", "Gemini", k => bridge.setGeminiApiKey(k), k => bridge.testGeminiApiKey(k), bridge.geminiTestResult);
  b.stateChanged.connect(loadState);
  b.historyChanged.connect(loadHistory);
  b.hotkeyRecorded.connect(onRecorded);
  b.speedResult.connect(onSpeed);
  b.startupChanged.connect(onStartup);
  b.micLevel.connect(onMicLevel);
  b.retryResult?.connect(onRetryResult);
  b.modelProgress?.connect(onModelProgress);
  b.modelDownloadDone?.connect(onModelDownloadDone);
  b.maximizedChanged.connect((on) => {
    document.documentElement.classList.toggle("maximized", on);
    $('[data-window="maximize"]').title = on ? "Restore" : "Maximize";
    $('[data-window="maximize"]').setAttribute("aria-label", on ? "Restore" : "Maximize");
  });
  loadState();
  loadHistory();
}

// Standalone browser preview bridge.
function sampleBridge() {
  const signal = () => {
    const slots = [];
    return { connect: (f) => slots.push(f), emit: (...a) => slots.forEach((f) => f(...a)) };
  };
  const stateChanged = signal(), startupChanged = signal(), micLevel = signal();
  let geminiKey = false;
  const geminiTestResult = signal(), groqTestResult = signal(), retryResult = signal(), modelProgress = signal(), modelDownloadDone = signal();
  let micTimer = null;
  const light = matchMedia("(prefers-color-scheme: light)");
  const params = new URLSearchParams(location.search);
  let theme = params.get("theme") || "system", startup = false, paused = params.has("paused"), hasCloudKey = true, maskedKey = "gsk_4k••••9x2Q";
  const options = {
    private_mode: false, provider: "groq", engine_mode: "hybrid", cleanup_style: "smart", cloud_model: "accurate", auto_adapt_tone: true,
    language: "en", offline_model: "auto",
    remove_fillers: true, digits: true, voice_commands: true, sounds: false, save_memory: false, reduce_cpu: false, show_bar: true, microphone: "", onboarded: !params.has("setup"), keep_history: "forever",
    vocabulary: ["Kubernetes", "Wispr Flow", "Supabase", "QWebEngine", "JSON"], learn_fixes: true,
    dictionary: [["sherpa onnx", "sherpa-onnx"], ["rohid", "Rohit"], ["anirud", "Anirudh"], ["a nirudh", "Anirudh"]],
    snippets: [["my email", "rohit@example.com"], ["sign off", "Thanks,\nRohit"]],
  };
  const resolved = () => (theme === "system" ? (light.matches ? "light" : "dark") : theme);
  light.addEventListener("change", () => stateChanged.emit());
  const now = Date.now(), m = 60000, d = 86400000;
  const sample = params.has("setup") ? [] : [
    [now - 2 * m, "Can you send me the slides before the meeting at 3:30 PM? I want to go through them once.", 7200, "chrome.exe", "Cloud · Smart AI"],
    [now - 15 * m, "The build is failing because the model path is wrong. Let me fix it and push again.", 6100, "Code.exe", "Voice Edit"],
    [now - 50 * m, "Book a table for four at 8 PM tomorrow.", 2900, "WhatsApp.exe", "Offline · Parakeet v2"],
    [now - d - 8 * m, "Remind me to pay the electricity bill of ₹2,450 on Monday.", 4100, "chrome.exe", "Cloud · Smart AI"],
    [now - d - 70 * m, "Hey, I pushed the Windows version of Murmur to GitHub. Try it out and tell me what you think, Anirudh.", 6500, "Discord.exe", "Cloud · Smart AI"],
    [now - 3 * d, "Let’s review the Windows build before we send it out for testing.", 6800, "notepad.exe", "Offline · Nemotron 3.5"],
  ].map(([time, text, audioMs, app, source]) => ({ time, text, audioMs, app, source }));
  const stats = () => (sample.length
    ? { words: 1842, wpm: 152, dictations: 64, streak: 5, timesFaster: 3.8, minutesSaved: 34 }
    : { words: 0, wpm: 0, dictations: 0, streak: 0, timesFaster: 0, minutesSaved: 0 });
  return {
    stateChanged, historyChanged: signal(), hotkeyRecorded: signal(), speedResult: signal(), maximizedChanged: signal(), startupChanged, micLevel,
    geminiTestResult, groqTestResult, retryResult, modelProgress, modelDownloadDone,
    state: (cb) => cb(JSON.stringify({
      hotkey: ["Right Ctrl"], hotkeyText: "Right Ctrl", isDefaultHotkey: true, status: "ready", statusText: "Ready",
      version: "0.4.0", model: hasCloudKey && options.engine_mode === "hybrid" ? "Groq Whisper v3 + Smart AI (Qwen 3.8 27B)" : "NVIDIA Parakeet TDT 0.6B v2 (int8)",
      offlineModelLabel: "NVIDIA Parakeet TDT 0.6B v2 (int8)",
      cloudActive: !options.private_mode && (options.provider === "groq" ? hasCloudKey : geminiKey) && options.engine_mode === "hybrid",
      route: options.provider, geminiKey, hasCloudKey, maskedKey,
      quota: { stt: hasCloudKey ? 1984 : null, llm: hasCloudKey ? 992 : null },
      lastSource: hasCloudKey ? "Cloud · Whisper v3 + Smart" : "Offline · Parakeet v2",
      pendingRetryMs: null,
      models: { parakeet: true, nemotron: true, loaded: "parakeet", downloading: null },
      loadSecs: 2.5, lastLatencyMs: 140,
      dataDir: "C:\\Users\\you\\.murmur", theme, resolvedTheme: resolved(), startup, options, paused,
      learnedWords: ["Rohit", "JSON"].filter((w) => options.vocabulary.includes(w) || options.dictionary.some(([, x]) => x === w)),
    })),
    setOption(key, value, cb) { options[key] = JSON.parse(value); setTimeout(() => stateChanged.emit()); cb?.(true); },
    setGeminiApiKey(k) { geminiKey = !!k.trim(); stateChanged.emit(); },
    testGeminiApiKey() { geminiTestResult.emit(JSON.stringify({ ok: false, message: "Test in the desktop app." })); },
    setGroqApiKey(k) { hasCloudKey = !!k.trim(); maskedKey = hasCloudKey ? `${k.slice(0, 6)}••••${k.slice(-4)}` : "Not set"; stateChanged.emit(); },
    testGroqApiKey() { setTimeout(() => groqTestResult.emit(JSON.stringify({ ok: true, message: "Connected in 142 ms · Whisper v3 + Smart AI ready" })), 400); },
    retryFailed() { setTimeout(() => retryResult.emit(JSON.stringify({ ok: true, message: "Recovered and copied to clipboard" })), 400); },
    dismissRetry() { stateChanged.emit(); },
    downloadModel() { setTimeout(() => modelDownloadDone.emit(JSON.stringify({ model: "nemotron", ok: true, message: "Nemotron 3.5 ready" })), 400); },
    setTheme(t) { theme = t; stateChanged.emit(); },
    themeShown() {}, window() {},
    setPaused(p) { paused = p; stateChanged.emit(); },
    startMicCheck(cb) {
      clearInterval(micTimer);
      const t0 = Date.now();
      micTimer = setInterval(() => {
        const t = (Date.now() - t0) / 1000;
        micLevel.emit(t < 2 ? 0.02 : 0.25 + 0.35 * Math.abs(Math.sin(t * 5)));
      }, 50);
      cb(true);
    },
    stopMicCheck() { clearInterval(micTimer); },
    setStartup(on) { setTimeout(() => { startup = on; startupChanged.emit(""); }, 400); },
    history: (cb) => cb(JSON.stringify({ entries: sample, stats: stats() })),
    microphones: (refresh, cb) => cb(JSON.stringify({
      default: "Microphone Array (Realtek(R) Audio)",
      devices: ["Microphone Array (Realtek(R) Audio)", "Headset Microphone (Jabra Evolve2 65)"],
    })),
    exportHistory: (cb) => setTimeout(() => cb(`Exported ${sample.length} dictations`), 300),
    clearHistory() { sample.length = 0; this.historyChanged.emit(); },
    deleteEntry(time) {
      const at = sample.findIndex((entry) => entry.time === time);
      if (at !== -1) sample.splice(at, 1);
      this.historyChanged.emit();
    },
    copy() {}, recordHotkey() {}, cancelHotkey() {}, resetHotkey() {},
    speedTest() {}, openDataFolder() {}, openLog() {}, openLink() {},
  };
}

paintIcons();
wire();
if (window.qt && window.QWebChannel) new QWebChannel(qt.webChannelTransport, (ch) => connect(ch.objects.murmur));
else connect(sampleBridge());
