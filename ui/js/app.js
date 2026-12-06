"use strict";

const $ = id => document.getElementById(id);
const flowEl = $("flow");
const SVGNS = flowEl.namespaceURI;
const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
const narrowStage = window.matchMedia("(max-width: 959px)");

const KIND = {call:"调用", plan:"方案", dispatch:"派活", review:"审查", accept:"验收"};
const WF_LABEL = {plan:"并列方案", dispatch:"派活执行", review:"代码审查", accept:"交互验收", call:"通用调用"};
const STATUS_KAO = {
  running:"(ง •̀_•́)ง 全力推进中", queued:"(・ω・) 排队候场",
  done:"(๑•̀ㅂ•́)و✧ 圆满交付", failed:"(；´Д｀) 执行受挫",
  stopped:"(－_－) 已手动中止", lost:"(・_・?) 进程失联"
};
const STATUS_PLAIN = {
  running:"全力推进中", queued:"排队候场", done:"圆满交付",
  failed:"执行受挫", stopped:"已手动中止", lost:"进程失联"
};
const RETURN_IDS = new Set(["proposal","receipt","approved","rework","accepted","result","failed"]);

let state = {project:"", agents:[], runs:[], workflow:null, characters:{}, roles:null};
let sel = null, tab = "log", logOff = 0, logText = "", logBusy = false;
let hoverKey = null, collapsed = true, statsMode = false, connected = true;
let stopUntil = 0, stopBusy = false, copyTimer = 0;
let flowSig = "", nodeRefs = new Map(), dotRefs = [], buoyRefs = [];
let rafId = 0, reduced = false, logSeq = 0;
let runtime = null, projects = [], lockedId = null, pendingInitPath = "";
let desktopUI = false, clientId = "", booting = false, pollBusy = false, pollAgain = false;
let projectsLoaded = 0, doctorDismissed = false, portNoticeShown = false, portNoticeUntil = 0, doctorAt = 0;
let selftestProject = "";
let paletteOpen = false, paletteSel = 0, paletteRows = [];
let followTimer = 0, followPrevId = null, toastTimer = 0, popTimer = 0, popFrame = 0, popOpen = false, suppressFollowOnce = false;
let lastSwitchId;  // undefined = 还没轮询过（首次加载时已有的切换记录不提示）
let stateSig = "";

const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const stripAnsi = s => String(s).replace(/\x1b\[[0-9;?]*[ -\/]*[@-~]/g, "").replace(/\x1b\][^\x07]*\x07/g, "");
const MISSING_FILE = "暂未生成该文件，任务完成后会自动出现";
const FILE_FORBIDDEN = "该路径不在可预览范围内";
const FILE_NET_ERR = "读取失败，请确认 orch 指挥台仍在运行";
const pad2 = n => String(n).padStart(2, "0");
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
const chars = s => Array.from(String(s ?? ""));
const cut = (s, n) => { const a = chars(s); return a.length > n ? a.slice(0, n).join("") + "…" : a.join(""); };
const fitText = (s, size, maxW, maxChars) => {
  const arr = chars(s);
  const limited = maxChars && arr.length > maxChars ? arr.slice(0, maxChars) : arr;
  const full = limited.join("");
  if (textWidth(full, size) <= maxW) return arr.length > limited.length ? full + "…" : full;
  const out = limited.slice();
  while (out.length && textWidth(out.join(""), size) + textWidth("…", size) > maxW) out.pop();
  return out.join("") + "…";
};
const lsGet = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };

/* ── 可中断的工作层过渡 ─────────────────────── */
const uiAnimations = new WeakMap();
const tabOutCopies = new Set();
function clearTabOutCopies() {
  for (const copy of tabOutCopies) copy.remove();
  tabOutCopies.clear();
}
function animateUI(el, frames, duration, curve, reducedDuration = 120, delay = 0) {
  uiAnimations.get(el)?.cancel();
  const animation = el.animate(reduced ? frames.map(({opacity}) => ({opacity})) : frames, {
    duration:reduced ? reducedDuration : duration, easing:cssValue(curve),
    delay:reduced ? 0 : delay, fill:"backwards"
  });
  uiAnimations.set(el, animation);
  return animation;
}
const tabIn = el => animateUI(el, [{opacity:0,transform:"translateY(6px)"},{opacity:1,transform:"none"}], 180, "--ease-move");
function tabOut(el, next, duration = 140, offset = "translateY(6px)") {
  const rect = el.getBoundingClientRect();
  if (!rect.width || !rect.height || document.hidden) return;
  clearTabOutCopies();
  const copy = el.cloneNode(true), css = getComputedStyle(el);
  copy.removeAttribute("id");
  copy.querySelectorAll("[id]").forEach(node => node.removeAttribute("id"));
  copy.classList.add("tab-out-copy");
  copy.inert = true;
  copy.setAttribute("aria-hidden", "true");
  Object.assign(copy.style, {
    left:rect.left + "px",top:rect.top + "px",width:rect.width + "px",height:rect.height + "px",
    background:css.background,color:css.color,font:css.font,padding:css.padding,whiteSpace:css.whiteSpace
  });
  (next || document.body).append(copy);
  tabOutCopies.add(copy);
  copy.scrollTop = el.scrollTop;
  copy.scrollLeft = el.scrollLeft;
  animateUI(copy, [{opacity:1,transform:"none"},{opacity:0,transform:offset}],
    duration, "--ease-in").finished.then(() => { copy.remove(); tabOutCopies.delete(copy); }, () => { copy.remove(); tabOutCopies.delete(copy); });
}
function bindActivate(el, fn) {
  el.onclick = fn;
  el.onkeydown = ev => {
    if (ev.key !== "Enter" && ev.key !== " " && ev.key !== "Spacebar") return;
    ev.preventDefault();
    fn();
  };
}
function moveSegment(container, play = true) {
  const chosen = container.querySelector("button.on");
  if (!chosen) return;
  let marker = container.querySelector(".seg-marker");
  const old = marker?.getBoundingClientRect();
  if (!marker) {
    marker = document.createElement("span");
    marker.className = "seg-marker";
    marker.setAttribute("aria-hidden", "true");
    container.prepend(marker);
  }
  marker.getAnimations().forEach(animation => animation.cancel());
  marker.style.left = chosen.offsetLeft + "px";
  marker.style.width = chosen.offsetWidth + "px";
  if (!container.classList.contains("tabs")) marker.style.height = chosen.offsetHeight + "px";
  if (old && old.width && play && !reduced) {
    const rect = marker.getBoundingClientRect();
    marker.animate([{transform:"translateX(" + (old.x - rect.x) + "px) scaleX(" + (old.width / rect.width) + ")"},{transform:"none"}],
      {duration:180,easing:cssValue("--ease-move")});
  }
}
function bindDialogMotion() {
  for (const dialog of document.querySelectorAll("dialog,.dialog-layer .dialog-card,.state-layer .dialog-card")) {
    if (dialog.matches("dialog")) dialog.classList.add("shatter-dialog");
    const glass = document.createElement("span");
    glass.className = "dialog-shards";
    glass.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 5; i++) glass.append(document.createElement("i"));
    dialog.prepend(glass);
  }
  const update = () => document.querySelectorAll(".seg,.tabs").forEach(el => moveSegment(el,false));
  window.addEventListener("resize", update);
  document.fonts?.ready.then(update);
}
function projectGlitch() {
  const stage = $("stage");
  document.querySelector(".project-glitch")?.remove();
  if (document.hidden) return;
  animateUI(stage, [{opacity:.45},{opacity:1}], 96, "--ease-out", 120, 80);
  if (reduced) return;
  const glitch = document.createElement("div");
  glitch.className = "project-glitch";
  glitch.setAttribute("aria-hidden", "true");
  for (let i = 0; i < 8; i++) {
    const stripe = document.createElement("i"), shift = (i % 2 ? -1 : 1) * (8 + i * 3);
    stripe.style.clipPath = "inset(" + (i * 12.5) + "% 0 " + (100 - (i + 1) * 12.5) + "% 0)";
    glitch.append(stripe);
    stripe.animate([{opacity:.22,transform:"translateX(" + shift + "px)"},
      {opacity:.12,transform:"translateX(" + -shift + "px)"},{opacity:0,transform:"none"}],
      {duration:81,easing:"steps(3,jump-end)"});
  }
  document.body.append(glitch);
  setTimeout(() => glitch.remove(),81);
}

/* ── 桌面外壳：请求 / 工具 ─────────────────── */
function clientHeader() {
  if (desktopUI) return "desktop";
  if (!clientId) {
    try { clientId = sessionStorage.getItem("orch.client") || ""; } catch (e) { clientId = ""; }
    if (!clientId) {
      clientId = "tab-" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      try { sessionStorage.setItem("orch.client", clientId); } catch (e) {}
    }
  }
  return clientId;
}
async function req(path, opts) {
  const method = (opts && opts.method) || "GET";
  const headers = {"X-Orch-Client": clientHeader()};
  if (method !== "GET") {
    headers["X-Orch"] = "1";
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, {
    method, headers, cache: "no-store",
    body: method === "GET" ? undefined : JSON.stringify(opts?.body ?? {})
  });
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  return {ok: res.ok, status: res.status, data};
}
async function callHost(name, ...args) {
  const api = window.orchHost;
  if (!api || typeof api !== "object") return null;
  try {
    if (name === "quit") {
      return typeof api.call === "function" ? await api.call("app.quit", {}) : null;
    }
    if (name === "close_choice") {
      return typeof api.call === "function"
        ? await api.call("app.close_choice", {choice: args[0], remember: !!args[1]})
        : null;
    }
    const method = {
      pick_folder:"pickFolder", open_file:"openFile", open_in_browser:"openExternal",
      toggle_pin:"setPinned", copy_url:"copyText", copyText:"copyText", reveal:"reveal"
    }[name];
    const fn = method && api[method];
    if (typeof fn !== "function") return null;
    const value = await fn.apply(api, args);
    // shell.openPath 成功时返回空串，失败时返回错误文本；统一成布尔值给页面。
    if (name === "open_file" || name === "reveal") return value === "";
    if (name === "open_in_browser") return true;
    return value;
  } catch (e) { return null; }
}
function folderName(path) {
  const parts = String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || String(path || "");
}
function shortPath(path) {
  const s = String(path || "").replace(/[\\/]+$/, "");
  const parts = s.split(/[\\/]/);
  if (parts.length <= 3) return s;
  return "…\\" + parts.slice(-2).join("\\");
}
function showToast(text, options = {}) {
  const box = $("toast");
  box.textContent = text;
  const duration = options.duration || (options.action ? 6000 : 2400);
  const hide = () => { toastTimer = setTimeout(() => box.classList.remove("show"), duration); };
  if (options.action) {
    const act = document.createElement("button");
    act.type = "button";
    act.textContent = options.action;
    act.onclick = () => { box.classList.remove("show"); options.onAction?.(); };
    box.append(act);
  }
  box.onmouseenter = options.action ? () => clearTimeout(toastTimer) : null;
  box.onmouseleave = options.action ? hide : null;
  box.classList.add("show");
  clearTimeout(toastTimer);
  hide();
}
function parseBadDetail(detail) {
  const s = String(detail || "配置格式有误").replace(/^agents\.toml\s*格式有误[：:]\s*/, "");
  const m = s.match(/第\s*(\d+)\s*行\s*[：:]\s*([\s\S]*)/);
  return m ? {line: m[1], err: (m[2] || "").trim() || s} : {line: "", err: s};
}
function isMissingToml(text) {
  return String(text || "").includes("找不到 agents.toml");
}
function projectState(ap, detail) {
  const err = detail || (ap && ap.error) || "";
  if (isMissingToml(err) || (ap && !ap.valid && !ap.error)) return "invalid";
  return "config";
}

function parseTime(s) {
  if (!s) return null;
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}
function fmtDur(start, end) {
  const a = parseTime(start);
  if (!a) return "-";
  const b = end ? parseTime(end) : new Date();
  let s = Math.max(0, Math.round(((b || a) - a) / 1000));
  if (s >= 3600) return Math.floor(s / 3600) + "h" + pad2(Math.floor((s % 3600) / 60)) + "m";
  return s >= 60 ? Math.floor(s / 60) + "m" + pad2(s % 60) + "s" : s + "s";
}
function hm(iso) {
  const d = parseTime(iso);
  return d ? pad2(d.getMonth() + 1) + "/" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) : "";
}
function hms(iso) {
  const d = parseTime(iso);
  return d ? pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()) : "";
}
function kindOf(r) {
  const kind = r.kind;
  if (kind === "plan" || kind === "dispatch" || kind === "review") return kind;
  if (kind === "run") {
    const title = String(r.title || "");
    if (String(r.out || "").startsWith("reviews/") || title.includes("验收") || title.toLowerCase().includes("accept")) return "accept";
  }
  return "call";
}
function runById(id) { return state.runs.find(r => r.id === id) || null; }
function agentColor(key) {
  const a = state.agents.find(x => x.key === key);
  if (a && a.color) return a.color;
  const n = ((state.workflow && state.workflow.nodes) || []).find(x => x.key === key);
  return (n && n.color) || "var(--agent-default)";
}
function textWidth(s, size) {
  let w = 0;
  for (const ch of String(s)) w += /[\u0000-\u00ff]/.test(ch) ? size * 0.56 : size;
  return w;
}

/* ── 顶栏 / 播报 ───────────────────────────── */
function setSync(ok) {
  const el = $("sync");
  el.classList.toggle("bad", !ok);
  el.title = "每 1.5 秒同步";
  el.lastElementChild.textContent = ok ? "同步" : "失联";
}
function showBroadcast(text, color, runId, fullText) {
  const bc = $("bc-text");
  if (bc.textContent !== text) {
    bc.parentElement.querySelector(".bc-old")?.remove();
    if (bc.textContent && !document.hidden) {
      const old = document.createElement("span");
      old.className = "bc-old";
      old.setAttribute("aria-hidden","true");
      old.textContent = bc.textContent;
      bc.before(old);
      animateUI(old,[{opacity:1,transform:"none"},{opacity:0,transform:"translateY(-8px)"}],130,"--ease-in")
        .finished.then(() => old.remove(), () => old.remove());
      animateUI(bc,[{opacity:0,transform:"translateY(8px)"},{opacity:1,transform:"none"}],200,"--ease-out");
    }
    bc.textContent = text;
  }
  bc.title = fullText || text;
  const dot = $("bc-dot");
  dot.style.background = color;
  dot.style.color = color;
  const bar = $("broadcast");
  bar.classList.toggle("clickable", !!runId);
  bar.onclick = runId ? event => { if (!event.target.closest("button")) openRun(runId); } : null;
}
function renderBroadcast() {
  if (Date.now() < portNoticeUntil) {
    return showBroadcast("端口 8765 已被占用，指挥台已改用 " + (runtime ? runtime.port : ""), "var(--warn)", null);
  }
  const wf = state.workflow;
  if (!wf) return showBroadcast("星穹指挥台待命中 — 等待下一条指令", "var(--faint)", null);
  const run = wf.stage_run ? runById(wf.stage_run) : null;
  const roles = wf.roles || {};
  let text = "星穹指挥台待命中 — 等待下一条指令", color = "var(--faint)", click = null, full = null;
  switch (wf.stage) {
    case "planning":
      text = "副指挥正在构思并列方案，完成后呈交你裁定";
      color = agentColor(roles.plan);
      break;
    case "waiting_decision":
      text = "两份方案已就位 — 等你拍板";
      color = "var(--warn)";
      break;
    case "dispatching":
      text = "派活单已下发，" + (run ? run.agent : roles.dispatch) + " 施工中";
      color = agentColor(run ? run.agent : roles.dispatch);
      break;
    case "accepting":
      text = "正在验收交互与文案";
      color = agentColor(run ? run.agent : roles.plan);
      break;
    case "reviewing":
      text = run && run.round ? "代码审查进行中（第 " + run.round + " 轮）" : "代码审查进行中";
      color = agentColor(run ? run.agent : roles.review);
      break;
    case "changes_requested":
      text = "审查提出修改意见，等待返工";
      color = "var(--bad)";
      break;
    case "approved":
      text = "审查通过，可以合并";
      color = "var(--ok)";
      break;
    case "working": {
      const who = run ? run.agent : "agent", title = run ? (run.title || "") : "";
      text = who + " 正在处理：" + cut(title, 36);
      full = who + " 正在处理：" + title;
      color = agentColor(run ? run.agent : "");
      break;
    }
    case "error":
      text = run ? run.agent + " 的任务失败了 — 点这里查看日志" : "最近一条任务失败了 — 点这里查看日志";
      color = "var(--bad)";
      click = wf.stage_run;
      break;
  }
  if (full == null) full = text;
  if (wf.active_count > 1 && !["idle","waiting_decision","approved","changes_requested","error"].includes(wf.stage)) {
    const more = " · 共 " + wf.active_count + " 项并行";
    text += more; full += more;
  }
  showBroadcast(text, color, click, full);
}
function renderTop() {
  const name = state.project || (runtime && runtime.active_project && runtime.active_project.name) || "";
  $("proj-name").textContent = name || "未选择项目";
  $("proj").title = name ? name + "（Ctrl+K 切换项目）" : "选择项目（Ctrl+K）";
  $("proj").classList.toggle("locked", !!lockedId);
  $("proj-lock").hidden = !lockedId;
  const c = {running:0, queued:0, done:0, failed:0, lost:0};
  for (const r of state.runs) if (Object.prototype.hasOwnProperty.call(c, r.status)) c[r.status]++;
  const abnormal = c.failed + c.lost;
  $("counts").innerHTML =
    '<div class="count"><b>' + c.running + '</b><span class="count-full">执行中</span><span class="count-short">执行</span></div>' +
    '<div class="count"><b>' + c.queued + '</b><span>排队</span></div>' +
    '<div class="count"><b>' + c.done + '</b><span class="count-full">已完成</span><span class="count-short">完成</span></div>' +
    '<div class="count"><b>' + abnormal + '</b><span>异常</span></div>';
}
function updateTabTitle() {
  const n = state.workflow ? state.workflow.active_count : 0;
  const name = state.project ? state.project + " · " : "";
  document.title = (n > 0 ? "▶ (" + n + ") " : "") + name + "orch · 指挥台";
}

/* ── 对话栏 / 任务栏 ────────────────────────── */
const splitStage = $("split-stage");
const splitResizer = $("split-resizer");
const paneToggles = {chat:$("pane-chat-toggle"), tasks:$("pane-tasks-toggle")};
const splitGripWidth = 12;
const defaultSplitRatio = .46;
let panes = {chat:true, tasks:true};
let paneProject = "", frontPane = "chat", tasksYielded = false;
let splitRatio = clamp(Number(lsGet("orch.splitRatio")) || defaultSplitRatio, .28, .72);

function splitLimits() {
  const width = splitStage.clientWidth - splitGripWidth;
  return {width, min:Math.max(.28, 300 / Math.max(600, width))};
}
function updateSplitRatio() {
  const {min} = splitLimits();
  splitStage.style.setProperty("--split-ratio", splitRatio);
  splitResizer.setAttribute("aria-valuemin", Math.round(min * 100));
  splitResizer.setAttribute("aria-valuemax", Math.round((1 - min) * 100));
  splitResizer.setAttribute("aria-valuenow", Math.round(clamp(splitRatio, min, 1 - min) * 100));
}
function saveSplitRatio(ratio) {
  const {min} = splitLimits();
  splitRatio = clamp(ratio, min, 1 - min);
  lsSet("orch.splitRatio", String(splitRatio));
  updateSplitRatio();
}
function applyPaneLayout() {
  const narrow = splitStage.clientWidth < 860;
  const tasksOpen = panes.tasks && !tasksYielded;
  const both = panes.chat && tasksOpen;
  const mode = both ? "both" : panes.chat ? "chat" : tasksOpen ? "tasks" : "none";
  const heroChanged = (mode === "none") !== (splitStage.dataset.panes === "none");
  splitStage.dataset.panes = mode;
  splitStage.dataset.foreground = frontPane;
  splitStage.toggleAttribute("data-narrow", narrow);
  const active = {
    chat:panes.chat && (!narrow || !both || frontPane === "chat"),
    tasks:tasksOpen && (!narrow || !both || frontPane === "tasks")
  };
  for (const name of ["chat", "tasks"]) {
    const button = paneToggles[name];
    const pane = $(button.getAttribute("aria-controls"));
    button.setAttribute("aria-pressed", String(active[name]));
    if (!active[name] && pane.contains(document.activeElement)) button.focus({preventScroll:true});
    pane.inert = !active[name];
  }
  if ((!both || narrow) && document.activeElement === splitResizer) paneToggles[frontPane].focus();
  splitResizer.inert = !both || narrow;
  updateSplitRatio();
  syncSideEvents();
  if (heroChanged) renderFlow();
  applyCollapsed();
}
function savePanes() {
  if (paneProject) lsSet("orch.panes." + paneProject, JSON.stringify(panes));
}
function syncPaneProject(project) {
  if (project === paneProject) return;
  paneProject = project;
  tasksYielded = false;
  frontPane = "chat";
  let saved;
  try { saved = JSON.parse(lsGet("orch.panes." + project)); } catch (err) {}
  panes = {chat:saved?.chat !== false, tasks:saved?.tasks !== false};
  applyPaneLayout();
}
function togglePane(name) {
  const pressed = paneToggles[name].getAttribute("aria-pressed") === "true";
  panes[name] = !pressed;
  if (!pressed) frontPane = name;
  if (name === "tasks" || !panes.chat) tasksYielded = false;
  savePanes();
  applyPaneLayout();
}
function openChatPane() {
  if (paneToggles.chat.getAttribute("aria-pressed") === "true") return;
  panes.chat = true;
  frontPane = "chat";
  savePanes();
  applyPaneLayout();
}
function setGridRoom(grid) {
  if (!grid && !tasksYielded) return;
  const {width, min} = splitLimits();
  const yieldTasks = grid && panes.chat && panes.tasks && !splitStage.hasAttribute("data-narrow") &&
    width * clamp(splitRatio, min, 1 - min) < 640;
  if (tasksYielded === yieldTasks) return;
  tasksYielded = yieldTasks;
  applyPaneLayout();
  if (yieldTasks) showToast("已展宽为四栏对话，切回单栏或点「任务」恢复双栏");
}
function bindSplitLayout() {
  for (const [name, button] of Object.entries(paneToggles)) button.onclick = () => togglePane(name);
  document.querySelectorAll("[data-restore-panes]").forEach(button => {
    button.onclick = () => {
      const mode = button.dataset.restorePanes;
      panes = {chat:mode !== "tasks", tasks:mode !== "chat"};
      frontPane = panes.chat ? "chat" : "tasks";
      tasksYielded = false;
      savePanes();
      applyPaneLayout();
      paneToggles[frontPane].focus({preventScroll:true});
    };
  });
  document.addEventListener("keydown", event => {
    if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat ||
        document.querySelector("dialog[open]") || !$("welcome").hidden || !$("state-card").hidden) return;
    const action = {"1":paneToggles.chat, "2":paneToggles.tasks, h:$("harness-grid-toggle")}[event.key.toLowerCase()];
    if (!action) return;
    event.preventDefault();
    action.click();
  });
  splitResizer.onpointerdown = event => {
    if (event.button !== 0) return;
    const start = event.clientX;
    const {width, min} = splitLimits();
    const initial = clamp(splitRatio, min, 1 - min);
    splitResizer.setPointerCapture(event.pointerId);
    splitStage.setAttribute("data-dragging", "");
    splitResizer.onpointermove = e => {
      const ratio = initial + (e.clientX - start) / width;
      saveSplitRatio(Math.abs(ratio - .5) <= .015 ? .5 : ratio);
    };
  };
  splitResizer.onlostpointercapture = () => {
    splitResizer.onpointermove = null;
    splitStage.removeAttribute("data-dragging");
  };
  splitResizer.ondblclick = () => saveSplitRatio(defaultSplitRatio);
  splitResizer.onkeydown = event => {
    const {min} = splitLimits();
    const ratio = clamp(splitRatio, min, 1 - min);
    const values = {ArrowLeft:ratio - .04, ArrowRight:ratio + .04, Home:min, End:1 - min, Enter:defaultSplitRatio};
    if (!Object.hasOwn(values, event.key)) return;
    event.preventDefault();
    saveSplitRatio(values[event.key]);
  };
  applyPaneLayout();
  let measuredWidth = splitStage.clientWidth;
  new ResizeObserver(() => {
    const width = splitStage.clientWidth;
    if (width === measuredWidth) return;
    measuredWidth = width;
    applyPaneLayout();
  }).observe(splitStage);
}

/* ── 折叠 / 统计 ────────────────────────────── */
function applyCollapsed() {
  const hero = splitStage.dataset.panes === "none";
  const folded = collapsed && !hero;
  const fold = $("flow-fold");
  const compact = $("flow-compact-toggle");
  compact.hidden = hero;
  if (folded && fold.contains(document.activeElement)) compact.focus({preventScroll:true});
  compact.setAttribute("aria-expanded", String(!folded));
  fold.classList.toggle("collapsed", folded);
  fold.inert = folded;
  $("flow-wrap").classList.toggle("is-hero", hero);
  $("flow-summary").hidden = !hero;
  invalidateOptics();
}
function applyStats(save) {
  if (save) tabOut(flowEl);
  document.querySelectorAll("#mode-seg button").forEach(b => b.classList.toggle("on", (b.dataset.mode === "stats") === statsMode));
  if (save) lsSet("orch.stats", statsMode ? "1" : "0");
  flowSig = "";
  renderFlow();
  moveSegment($("mode-seg"),save);
  if (save) tabIn(flowEl);
}
$("flow-compact-toggle").onclick = () => {
  collapsed = !collapsed;
  applyCollapsed();
  if (!collapsed) {
    renderFlow();
    moveSegment($("mode-seg"), false);
  }
};
document.querySelectorAll("#mode-seg button").forEach(b => {
  b.onclick = () => {
    const next = b.dataset.mode === "stats";
    if (next === statsMode) return;
    statsMode = next;
    applyStats(true);
  };
});

/* ── 时钟 ───────────────────────────────────── */
function tickClock() {
  const d = new Date();
  $("clock").textContent = pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  document.querySelectorAll("[data-live]").forEach(el => {
    if (el.dataset.live) el.textContent = fmtDur(el.dataset.live);
  });
  tickCharacters();
  tickInstallCenter();
  updateBuoys();
  paintNodeStatus();          // 节点里的「做了多久」每秒跟着走
  if (sel) renderDrawerHead();
}
setInterval(tickClock, 1000);

/* ── 抽屉 ───────────────────────────────────── */
function curRun() { return sel ? runById(sel) : null; }
let drawerFocusReturn = null;
function openRun(id) {
  if (!id || !runById(id)) return;
  if (!$("drawer").classList.contains("open")) {
    const current = document.activeElement;
    drawerFocusReturn = current && current !== document.body ? current : null;
  }
  sel = id;
  tab = "log"; logOff = 0; logText = ""; logBusy = false;
  $("d-body").textContent = "";
  $("drawer").classList.add("open");
  $("scrim").classList.add("open");
  $("drawer").setAttribute("aria-hidden", "false");
  $("drawer").inert = false;
  delete $("d-body").dataset.tabMotion;
  stopUntil = 0; stopBusy = false;
  document.querySelectorAll(".card,.th-step").forEach(c => c.classList.toggle("sel", c.dataset.id === id));
  renderDrawerHead(); renderTabs(); loadTab();
  $("d-close").focus({preventScroll:true});
}
function closeDrawer() {
  const wasOpen = $("drawer").classList.contains("open");
  $("drawer").classList.remove("open");
  $("scrim").classList.remove("open");
  $("drawer").setAttribute("aria-hidden", "true");
  $("drawer").inert = true;
  clearTabOutCopies();
  document.querySelectorAll(".card.sel,.th-step.sel").forEach(c => c.classList.remove("sel"));
  sel = null;
  clearCharacterHighlight();
  const target = drawerFocusReturn;
  drawerFocusReturn = null;
  if (wasOpen && target && target.isConnected && typeof target.focus === "function") target.focus({preventScroll:true});
}
function renderDrawerHead() {
  const r = curRun();
  if (!r) return;
  $("d-title").textContent = r.title || "（无标题）";
  const st = STATUS_KAO[r.status] || r.status;
  const elapsed = r.status === "running"
    ? '<span data-live="' + esc(r.started || "") + '">' + fmtDur(r.started) + '</span>'
    : fmtDur(r.started || r.created, r.ended);
  let sub = '<span class="num">' + esc(r.id) + '</span> · ' +
    '<span class="run-agent" style="--c:' + agentColor(r.agent) + '">' + esc(r.agent) + '</span> · ' +
    esc(st) + ' · 用时 ' + elapsed;
  if (r.exit_code != null) sub += ' · 退出码 ' + esc(r.exit_code);
  if (r.warning) sub += ' · <span style="color:var(--warn)">⚠ ' + esc(r.warning) + '</span>';
  if (r.error) sub += ' · <span style="color:var(--bad)">' + esc(r.error) + '</span>';
  $("d-sub").innerHTML = sub;
  const stop = $("d-stop");
  const active = r.status === "running" || r.status === "queued";
  stop.hidden = !active;
  stop.textContent = stopBusy ? "正在中止…" : (Date.now() < stopUntil ? "确认中止？" : "中止任务");
  $("d-bottom").hidden = tab !== "log";
}
function renderTabs() {
  const r = curRun();
  if (!r) return;
  const tabs = [["log","实时日志"], ["prompt","任务指令"]];
  if (r.out) tabs.push(["out","产出文档"]);
  if (r.receipt) tabs.push(["receipt","交付回执"]);
  if (r.task) tabs.push(["task","派活单"]);
  if (!tabs.some(t => t[0] === tab)) tab = "log";
  const seg = $("d-tabs"), sig = tabs.map(t => t[0]).join(",");
  if (seg.dataset.signature !== sig) {
    seg.dataset.signature = sig;
    seg.innerHTML = tabs.map(t => '<button data-k="' + t[0] + '">' + t[1] + '</button>').join("");
  }
  $("d-tabs").querySelectorAll("button").forEach(b => {
    b.classList.toggle("on", b.dataset.k === tab);
    b.setAttribute("aria-pressed", String(b.dataset.k === tab));
    b.onclick = async () => {
      if (tab === b.dataset.k) return;
      const body = $("d-body");
      tabOut(body);
      body.dataset.tabMotion = "";
      tab = b.dataset.k; logOff = 0; logText = ""; logBusy = false;
      body.textContent = "";
      renderDrawerHead(); renderTabs();
      const myTab = tab;
      await loadTab();
      if (tab === myTab && sel && body.isConnected) tabIn(body);
    };
  });
  moveSegment(seg);
  $("d-bottom").hidden = tab !== "log";
}
async function loadTab() {
  const r = curRun();
  if (!r) return;
  if (tab === "log") return loadLog(r);
  const path = {prompt:r.prompt_file, out:r.out, receipt:r.receipt, task:r.task}[tab];
  if (!path) return;
  const mySel = r.id, myTab = tab;
  let j = null, status = 0, netErr = false;
  try {
    const res = await fetch("/api/file?path=" + encodeURIComponent(path) +
      (lockedId ? "&project=" + encodeURIComponent(lockedId) : ""),
      {cache:"no-store", headers:{"X-Orch-Client":clientHeader()}});
    status = res.status;
    if (res.ok) j = await res.json();
  } catch (e) { netErr = true; }
  if (sel !== mySel || tab !== myTab) return;
  const body = $("d-body");
  if (!j || j.error || typeof j.text !== "string") {
    body.textContent = !netErr && status === 404 ? MISSING_FILE
      : !netErr && status === 403 ? FILE_FORBIDDEN
      : FILE_NET_ERR;
    return;
  }
  let text = j.text;
  if (tab === "receipt") { try { text = JSON.stringify(JSON.parse(text), null, 2); } catch (e) {} }
  body.textContent = text;
  body.scrollTop = 0;
}
async function loadLog(r) {
  if (!r || logBusy) return;
  logBusy = true;
  const mySel = r.id, seq = ++logSeq;
  const body = $("d-body");
  const isFirst = logOff === 0;
  const atBottom = body.scrollTop + body.clientHeight >= body.scrollHeight - 24;
  let j = null;
  try {
    const res = await fetch("/api/log?id=" + encodeURIComponent(r.id) + "&offset=" + logOff +
    (lockedId ? "&project=" + encodeURIComponent(lockedId) : ""),
    {cache:"no-store", headers:{"X-Orch-Client":clientHeader()}});
    j = await res.json();
  } catch (e) { j = null; }
  if (seq !== logSeq || sel !== mySel || tab !== "log") { logBusy = false; return; }
  if (!j || j.error) { logBusy = false; return; }
  if (logOff !== 0 && j.offset < logOff) {
    body.textContent = ""; logText = ""; logOff = 0;
  }
  if (logOff === 0) {
    body.textContent = ""; logText = "";
    if (j.truncated) {
      const note = "── 已省略较早日志，以下为最新输出 ──\n";
      body.innerHTML = '<span class="lg-note">' + esc(note) + '</span>';
      logText = note;
    }
  }
  if (j.text) appendLog(j.text);
  logOff = j.offset || 0;
  if (isFirst || (atBottom && j.text)) body.scrollTop = body.scrollHeight;
  logBusy = false;
}
function logLineHTML(line) {
  const m = line.match(/^(\[[^\]\n]{1,32}\])(.*)$/);
  if (m) {
    const name = m[1].slice(1, -1);
    return '<span class="lg-prefix" style="--c:' + agentColor(name) + '">' + esc(m[1]) + '</span>' + esc(m[2]);
  }
  if (/^[▶■]/.test(line)) return '<span class="lg-key">' + esc(line) + '</span>';
  return esc(line);
}
function appendLog(text) {
  const clean = stripAnsi(text).replace(/\r/g, "");
  logText += clean;
  $("d-body").insertAdjacentHTML("beforeend", clean.split("\n").map(logLineHTML).join("\n"));
}
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    const focused = document.activeElement;
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.readOnly = true;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { return document.execCommand("copy"); } catch (err) { return false; }
    finally {
      ta.remove();
      focused?.focus({preventScroll:true});
    }
  }
}
async function copyCommand(command) {
  showToast(await copyText(command) ? "已复制命令" : "复制失败，请重试");
}
$("d-copy").onclick = async () => {
  const text = tab === "log" ? logText : $("d-body").textContent;
  await copyText(text || "");
  const b = $("d-copy");
  b.textContent = "已复制 ✓";
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => { b.textContent = "复制"; }, 1500);
};
$("d-bottom").onclick = () => {
  const body = $("d-body");
  body.scrollTop = body.scrollHeight;
};
$("d-close").onclick = closeDrawer;
$("scrim").onclick = closeDrawer;
$("d-stop").onclick = async () => {
  const r = curRun();
  if (!r || stopBusy) return;
  const btn = $("d-stop");
  const now = Date.now();
  if (now < stopUntil) {
    stopBusy = true; stopUntil = 0;
    btn.textContent = "正在中止…";
    try {
      await req("/api/stop?id=" + encodeURIComponent(r.id) +
        (lockedId ? "&project=" + encodeURIComponent(lockedId) : ""), {method:"POST"});
    } catch (e) {}
    setTimeout(() => {
      stopBusy = false;
      if (curRun()) renderDrawerHead();
      poll();
    }, 700);
  } else {
    stopUntil = now + 3000;
    btn.textContent = "确认中止？";
    setTimeout(() => {
      if (!stopBusy && Date.now() >= stopUntil) {
        stopUntil = 0;
        if (curRun()) renderDrawerHead();
      }
    }, 3100);
  }
};

/* ── 历史归档 ───────────────────────────────── */
let historyMenuScope = null, historyConfirmScope = null, historyBusy = false;
let moreMenuOpen = false, moreMenuFrame = 0, moreMenuTimer = 0;
let undoTimer = 0, undoBatches = [], undoBusy = false;

function historyScope() {
  if (!$("welcome").hidden || !$("state-card").hidden) return null;
  const project = activeProject();
  const id = lockedId || state.projectId || project?.id;
  if (!id) return null;
  const name = project?.id === id ? project.name : state.project;
  return {id, name:name || "当前项目"};
}

function closeMore(restoreFocus) {
  if (!moreMenuOpen) return;
  const menu = $("more-menu");
  moreMenuOpen = false;
  $("more-toggle").setAttribute("aria-expanded", "false");
  historyMenuScope = null;
  if (restoreFocus) $("more-toggle").focus();
  menu.inert = true;
  cancelAnimationFrame(moreMenuFrame);
  moreMenuFrame = 0;
  if (menu.classList.contains("show")) {
    menu.classList.remove("show");
    moreMenuTimer = setTimeout(() => { menu.hidden = true; }, reduced ? 120 : 130);
  } else {
    menu.hidden = true;
  }
}

function setHistoryMenu(note, enabled) {
  $("history-menu-item").disabled = !enabled;
  $("history-menu-note").textContent = note;
  $("history-menu-note").hidden = !note;
}

async function readHistory() {
  const scope = historyScope();
  historyMenuScope = scope;
  if (!scope) { setHistoryMenu("打开项目后可清空历史", false); return; }
  const hasFinished = state.projectId === scope.id &&
    state.runs.some(run => ["done", "failed", "stopped", "lost"].includes(run.status));
  setHistoryMenu("", hasFinished);
  const loading = setTimeout(() => {
    if (historyMenuScope !== scope) return;
    if (document.activeElement === $("history-menu-item")) $("more-menu").focus();
    setHistoryMenu("正在读取历史记录…", false);
  }, 300);
  try {
    const {ok, data} = await req("/api/history/count?project=" + encodeURIComponent(scope.id));
    if (historyMenuScope !== scope) return;
    if (historyScope()?.id !== scope.id) { readHistory(); return; }
    if (!ok || !Number.isInteger(data?.finished) || !Number.isInteger(data?.active)) throw new Error("count");
    scope.finished = data.finished;
    scope.active = data.active;
    setHistoryMenu(scope.finished ? "" : "暂无已结束的历史记录", scope.finished > 0);
    if (scope.finished && scope.confirmRequested) openHistoryDialog();
    else if (scope.finished && document.activeElement === $("more-menu")) $("history-menu-item").focus();
  } catch (error) {
    if (historyMenuScope === scope) setHistoryMenu("读取历史失败，请重新打开菜单", false);
  } finally {
    clearTimeout(loading);
  }
}

function openHistoryDialog() {
  const scope = historyMenuScope;
  if (!moreMenuOpen || !scope || scope.id !== historyScope()?.id) return;
  if (scope.finished === undefined) { scope.confirmRequested = true; return; }
  if (!scope.finished) return;
  historyConfirmScope = scope;
  $("history-title").textContent = "清空「" + scope.name + "」的 " + scope.finished + " 条历史记录？";
  $("history-description").textContent = scope.active
    ? "将清空 " + scope.finished + " 条已结束任务和对应运行日志；正在运行的 " + scope.active + " 个任务不受影响，会继续执行。plans/ 等产出文档不会被删除。"
    : "将清空看板上的已结束任务和对应运行日志，四位角色回到待命状态。plans/、tasks/、receipts/、reviews/ 里的产出文档不会被删除。";
  $("history-feedback").hidden = true;
  closeMore(false);
  $("history-dialog").showModal();
}

function showHistoryUndo(scope, data) {
  undoBatches.push({id:data.batch, project:scope.id, archived:data.archived, kept:data.kept, expires:Date.now() + 10000});
  updateHistoryUndo();
}

function updateHistoryUndo() {
  if (undoBusy) return;
  clearTimeout(undoTimer);
  undoBatches = undoBatches.filter(batch => batch.expires > Date.now());
  const batch = undoBatches.at(-1);
  const box = $("undo-toast");
  if (!batch) {
    if (document.activeElement === $("history-undo")) $("more-toggle").focus();
    box.classList.remove("show");
    box.hidden = true;
    return;
  }
  $("undo-text").textContent = "已清空 " + batch.archived + " 条历史记录" +
    (batch.kept ? "，" + batch.kept + " 个运行中任务已保留" : "");
  box.hidden = false;
  box.classList.add("show");
  undoTimer = setTimeout(updateHistoryUndo, Math.max(0, batch.expires - Date.now()));
}

async function clearHistory() {
  if (historyBusy || !historyConfirmScope) return;
  const scope = historyConfirmScope;
  const btn = $("history-clear");
  historyBusy = true;
  btn.disabled = $("history-cancel").disabled = true;
  btn.textContent = "正在清空…";
  $("history-feedback").hidden = true;
  try {
    const {ok, data} = await req("/api/history/clear", {method:"POST", body:{project:scope.id}});
    if (!ok || !data?.ok) throw new Error("clear");
    $("history-dialog").close();
    if (data.archived && data.batch) showHistoryUndo(scope, data);
    else showToast("暂无已结束的历史记录");
    poll(true);
  } catch (error) {
    $("history-feedback").textContent = "清空历史失败，请确认指挥台仍在运行后重试";
    $("history-feedback").hidden = false;
  } finally {
    historyBusy = false;
    btn.disabled = $("history-cancel").disabled = false;
    btn.textContent = "清空历史";
  }
}

async function restoreHistory() {
  const batch = undoBatches.at(-1);
  if (undoBusy || !batch) return;
  if (Date.now() >= batch.expires) {
    updateHistoryUndo();
    showToast("这批记录已无法恢复");
    return;
  }
  const btn = $("history-undo");
  undoBusy = btn.disabled = true;
  btn.textContent = "正在撤销…";
  try {
    const {ok, data} = await req("/api/history/restore", {method:"POST", body:{batch:batch.id, project:batch.project}});
    if (!ok || !data?.ok) throw new Error("restore");
    showToast("已恢复 " + data.restored + " 条历史记录");
    poll(true);
  } catch (error) {
    showToast("这批记录已无法恢复");
  } finally {
    undoBusy = btn.disabled = false;
    btn.textContent = "撤销";
    undoBatches = undoBatches.filter(item => item !== batch);
    updateHistoryUndo();
  }
}

function placeMoreMenu() {
  if (!moreMenuOpen) return;
  const menu = $("more-menu");
  const toggle = $("more-toggle");
  const {right, bottom} = toggle.getBoundingClientRect();
  const topbarBottom = toggle.closest(".topbar").getBoundingClientRect().bottom;
  menu.style.setProperty("--more-anchor-bottom", Math.max(bottom, topbarBottom) + "px");
  menu.style.setProperty("--more-right", (document.documentElement.clientWidth - right) + "px");
}

function bindHistory() {
  const topbar = $("more-toggle").closest(".topbar-content");
  new ResizeObserver(placeMoreMenu).observe(topbar);
  window.addEventListener("resize", placeMoreMenu);
  $("more-toggle").onclick = () => {
    if (moreMenuOpen) { closeMore(true); return; }
    const menu = $("more-menu");
    moreMenuOpen = true;
    clearTimeout(moreMenuTimer);
    menu.inert = false;
    menu.hidden = false;
    placeMoreMenu();
    $("more-toggle").setAttribute("aria-expanded", "true");
    menu.focus();
    menu.getBoundingClientRect();
    moreMenuFrame = requestAnimationFrame(() => {
      moreMenuFrame = 0;
      menu.classList.add("show");
    });
    readHistory();
  };
  $("history-menu-item").onclick = openHistoryDialog;
  $("history-clear").onclick = clearHistory;
  $("history-cancel").onclick = () => $("history-dialog").close();
  $("history-dialog").addEventListener("cancel", event => {
    if (historyBusy) event.preventDefault();
  });
  $("history-dialog").addEventListener("close", () => {
    historyConfirmScope = null;
    $("more-toggle").focus();
  });
  $("history-undo").onclick = restoreHistory;
}

function bindShellUI() {
  $("proj").onclick = togglePalette;
  $("welcome-pick").onclick = openOtherDir;
  $("welcome-demo").onclick = openDemo;
  $("welcome-copy").onclick = () => copyCommand("orch init && orch dashboard");
  $("first-run-selftest").onclick = startSelftest;
  $("first-run-copy").onclick = () => copyCommand('cd /d "' + state.projectPath + '" && claude');
  $("first-run-reveal").onclick = async () => {
    if (!await callHost("reveal", state.projectPath)) showToast("打开项目目录失败，请确认目录仍存在");
  };
  $("first-run-config").onclick = async () => {
    const path = state.projectPath.replace(/[\\/]+$/, "") + "\\agents.toml";
    if (!await callHost("open_file", path)) showToast("打开 agents.toml 失败，请确认文件仍存在");
  };
  $("palette-open").onclick = openOtherDir;
  $("palette-clean").onclick = cleanInvalid;
  $("palette-unlock").onclick = () => { closePalette(); clearLock(false); poll(); };
  $("palette-search").oninput = () => { paletteSel = 0; renderPalette(); };
  $("palette-search").onkeydown = ev => {
    const rows = paletteRows;
    if (ev.key === "ArrowDown" && rows.length) {
      ev.preventDefault();
      paletteSel = Math.min(rows.length - 1, paletteSel + 1);
      renderPalette();
      scrollPaletteSelection();
    } else if (ev.key === "ArrowUp" && rows.length) {
      ev.preventDefault();
      paletteSel = Math.max(0, paletteSel - 1);
      renderPalette();
      scrollPaletteSelection();
    } else if (ev.key === "Enter" && rows[paletteSel]) {
      ev.preventDefault();
      switchProject(rows[paletteSel].path);
    }
  };
  $("palette").onclick = ev => {
    if (ev.target === $("palette")) closePalette();
  };
  $("screen-pill").onclick = () => {
    if (!runtime || !desktopUI) return;
    if (popOpen) closeScreenPop();
    else openScreenPop();
  };
  $("pop-open").onclick = async () => {
    const url = runtime ? runtime.url : location.href;
    const ok = await callHost("open_in_browser", url);
    if (ok == null) window.open(url, "_blank");
    closeScreenPop();
  };
  $("pop-copy").onclick = copyAddress;
  $("pin-btn").onclick = async () => {
    const next = !$("pin-btn").classList.contains("on");
    const pinned = await callHost("toggle_pin", next);
    if (pinned != null) setPin(!!pinned);
  };
  $("follow-lock").onclick = () => lockTo(followPrevId);
  $("doctor-more").onclick = () => setDoctorDetail($("doctor-detail").inert);
  $("doctor-all").onclick = () => requestInstall($("doctor-all").dataset.tool || "all");
  $("install-menu-item").onclick = () => {
    closeMore(false);
    openInstallCenter();
    $("doctor-more").focus();
    loadDoctor();
  };
  $("doctor-tools").onclick = async event => {
    const button = event.target.closest("[data-install-action]");
    if (!button) return;
    const kind = button.closest(".d-row").dataset.tool;
    if (button.dataset.installAction === "install") requestInstall(kind);
    else {
      button.disabled = true;
      await loginTool(kind);
      button.disabled = false;
    }
  };
  $("doctor-recheck").onclick = async () => {
    const btn = $("doctor-recheck");
    btn.disabled = true;
    btn.textContent = "检测中…";
    doctorDismissed = false;
    const started = doctorAt = Date.now();
    const missing = await loadDoctor(true);
    const rest = 220 - (Date.now() - started);
    if (rest > 0) await new Promise(resolve => setTimeout(resolve, rest));
    btn.textContent = "重新检测";
    btn.disabled = false;
    if (missing == null) { showToast("检测失败，请确认指挥台仍在运行"); return; }
    showToast(missing ? "检测完成，仍缺少 " + missing + " 项工具" : "环境检测通过，所有依赖命令均已就绪");
  };
  $("doctor-ignore").onclick = () => { doctorDismissed = true; hideInstallCenter(); };
  $("init-confirm").onclick = confirmInit;
  $("init-other").onclick = () => { setLayerHidden($("init-card"), true); openOtherDir(); };
  $("close-tray").onclick = () => chooseClose("tray");
  $("close-quit").onclick = () => chooseClose("quit");
  $("close-cancel").onclick = () => setLayerHidden($("close-dialog"), true);
  $("quit-yes").onclick = () => { setLayerHidden($("quit-dialog"), true); callHost("quit"); };
  $("quit-no").onclick = () => setLayerHidden($("quit-dialog"), true);
  $("quit-tray").onclick = () => {
    setLayerHidden($("quit-dialog"), true);
    callHost("close_choice", "tray", false);
  };
  for (const id of ["init-card", "close-dialog", "quit-dialog"]) {
    $(id).addEventListener("click", ev => {
      if (ev.target === $(id)) setLayerHidden($(id), true);
    });
  }
  document.addEventListener("keydown", ev => {
    if (document.querySelector("dialog[open]") || ev.defaultPrevented) return;
    if (ev.altKey && !ev.ctrlKey && !ev.metaKey && (ev.code === "KeyC" || ev.key === "c" || ev.key === "C")) {
      ev.preventDefault();
      if (!ev.repeat) toggleCharacterStage();
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && String(ev.key || "").toLowerCase() === "k") {
      ev.preventDefault();
      closeMore(false);
      closeCharacterDeck(false);
      togglePalette();
      return;
    }
    if (ev.key === "Escape") {
      if (!$("close-dialog").hidden) { setLayerHidden($("close-dialog"), true); return; }
      if (!$("quit-dialog").hidden) { setLayerHidden($("quit-dialog"), true); return; }
      if (!$("init-card").hidden) { setLayerHidden($("init-card"), true); return; }
      if (moreMenuOpen) { closeMore(true); return; }
      if (deckTrigger) { closeCharacterDeck(true); return; }
      if (paletteOpen) { ev.preventDefault(); closePalette(); return; }
      if (popOpen) { closeScreenPop(); return; }
    if (!$("doctor-detail").inert) {
      const focusedInGuide = $("doctor-detail").contains(document.activeElement);
      setDoctorDetail(false);
      if (focusedInGuide) $("doctor-more").focus();
      return;
    }
      if (sel) closeDrawer();
    }
  });
  document.addEventListener("mousedown", ev => {
    if (!$("more-menu").contains(ev.target) && !$("more-toggle").contains(ev.target)) closeMore(false);
    if (deckTrigger && !$("character-deck").contains(ev.target) && !$("char-badges").contains(ev.target)) closeCharacterDeck(false);
    const pop = $("screen-pop");
    if (popOpen && !pop.contains(ev.target) && !$("screen-pill").contains(ev.target)) closeScreenPop();
    if (!$("doctor-detail").inert && !$("doctor-bar").contains(ev.target) &&
        !ev.target.closest(".bay-actions")) setDoctorDetail(false);
  });
}


function animateRuns(previous) {
  if (!previous || document.hidden) return;
  const runs = new Map(state.runs.map(run => [run.id,run]));
  for (const el of $("lanes").querySelectorAll(".card")) {
    const run = runs.get(el.dataset.id), before = previous.get(run.id);
    if (before === run.status) continue;
    if (run.status === "done" && kindOf(run) === "dispatch") el.classList.add("is-delivered");
    else if (run.status === "failed") el.classList.add("run-failed");
    else animateUI(el,[{opacity:.45,transform:"translateY(4px)"},{opacity:1,transform:"none"}],220,"--ease-out",150);
  }
  for (const run of state.runs) {
    if (run.status !== "done" || kindOf(run) !== "dispatch" || !previous.has(run.id) || previous.get(run.id) === "done") continue;
    starfield.deliver(bays.find(bay => CHARACTERS[bay.key].agents.includes(run.agent)));
  }
}

function apply(data, activitySwitched) {
  const projectChanged = !!state.projectId && state.projectId !== data.project_id;
  const previous = state.projectId && !projectChanged ? new Map(state.runs.map(run => [run.id,run.status])) : null;
  if (projectChanged) {
    hoverKey = null;
    clearCharacterHighlight();
    closeCharacterDeck(false);
    doctorAgents = [];
    installTools = [];
    installs = {};
    doctorMissing = null;
    ++installEpoch;
    clearTimeout(installTimer);
    hideInstallCenter();
    projectGlitch();
  }
  state = {project:data.project || "", projectId:data.project_id || "", projectPath:data.project_path || "",
           agents:data.agents || [], runs:data.runs || [], workflow:data.workflow || null,
           threads:data.threads || null, characters:data.characters || {}, roles:data.roles || null};
  syncPaneProject(state.projectId);
  syncCommanderProject(commanderProject());
  if (sel && !curRun()) closeDrawer();
  renderTop();
  renderLanes();
  animateRuns(previous);
  renderThreads();
  renderFirstRun();
  renderCharacters(projectChanged);
  if (typeof renderRoles === "function") renderRoles();
  renderEvents(previous);
  renderFlow();
  renderBroadcast();
  $("install-menu-item").hidden = false;
  updateTabTitle();
  if (moreMenuOpen && historyMenuScope?.id !== historyScope()?.id) readHistory();
  if (sel) {
    renderDrawerHead();
    if (tab === "log") loadLog(curRun());
    else if ($("d-body").textContent === MISSING_FILE || $("d-body").textContent === FILE_NET_ERR) loadTab();
  }
}
function disconnect() {
  connected = false;
  setSync(false);
  showBroadcast("已与 orch 指挥台断开连接，正在重连…… 请确认桌面应用或 dashboard 仍在运行", "var(--bad)", null);
}
async function poll(refresh = false) {
  if (!runtime) return;
  if (pollBusy) { if (refresh) pollAgain = true; return; }
  pollBusy = true;
  let r = null;
  const requestedProject = lockedId;
  try {
    r = await req("/api/runs" + (requestedProject ? "?project=" + encodeURIComponent(requestedProject) : ""));
  } catch (e) {}
  pollBusy = false;
  if (pollAgain || requestedProject !== lockedId) { pollAgain = false; return poll(); }
  if (!r) { disconnect(); return; }
  if (r.status === 409) {
    setSync(true);
    if (lockedId) clearLock(true);
    showWelcome();
    syncCommanderProject(null, false);
    if (Date.now() - projectsLoaded > 3000) loadProjects();
    return;
  }
  if (r.status === 422) {
    setSync(true);
    const ap = activeProject();
    const detail = r.data && (r.data.detail || r.data.error);
    showState(projectState(ap, detail), ap, detail);
    syncCommanderProject(null, false);
    return;
  }
  if (r.status === 404) {
    setSync(true);
    showState("invalid", activeProject());
    syncCommanderProject(null, false);
    return;
  }
  if (!r.ok || !r.data) { disconnect(); return; }
  const data = r.data;
  const prevId = state.projectId, prevName = state.project;
  const shown = runtime && runtime.active_project;
  if (!lockedId && shown && (!shown.valid || shown.error)) {
    setSync(true);
    showState(projectState(shown, shown.error), shown, shown.error);
    syncCommanderProject(null, false);
    return;
  }
  connected = true;
  setSync(true);
  if (prevId && data.project_id && prevId !== data.project_id) {
    if (sel) closeDrawer();
    doctorDismissed = false;
    doctorAt = 0;
    $("doctor-bar").hidden = true;
    setDoctorDetail(false);
  }
  hideState();
  hideWelcome();
  // 别的项目开始了任务，看板自动切了过去：提示一下，并给「切回」按钮
  const ls = data.last_switch;
  let activitySwitched = false;
  if (ls && ls.id !== lastSwitchId) {
    const firstPoll = lastSwitchId === undefined;
    lastSwitchId = ls.id;
    if (!firstPoll && !lockedId && ls.to?.id === data.project_id && !suppressFollowOnce) {
      showActivitySwitch(ls);
      activitySwitched = true;
    }
  } else if (!ls && lastSwitchId === undefined) {
    lastSwitchId = null;
  }
  apply(data, activitySwitched);
  if (!desktopUI && !lockedId && prevId && data.project_id && prevId !== data.project_id) {
    if (!suppressFollowOnce && !activitySwitched) showFollow(prevId, data.project);
  }
  suppressFollowOnce = false;
  if (runtime && runtime.active_project && data.project_id === runtime.active_project.id) {
    runtime.active_project.name = data.project;
  }
  if (Date.now() - doctorAt > 30000) {
    doctorAt = Date.now();
    loadDoctor();
  }
}
async function boot() {
  if (booting) return;
  booting = true;
  try {
    if (!desktopUI) {
      const fromUrl = new URLSearchParams(location.search).get("project");
      if (fromUrl) lockedId = fromUrl;
    }
    let ok = false;
    try {
      const r = await req("/api/runtime");
      if (r.ok && r.data && r.data.app === "orch") {
        runtime = r.data;
        ok = true;
      }
    } catch (e) { ok = false; }
    if (!ok) { disconnect(); return; }
    applyRuntime();
    ensureView();
    await loadProjects();
    await poll();
  } finally {
    booting = false;
  }
}
async function start() {
  desktopUI = detectDesktop();
  clientHeader();
  bindShellUI();
  await boot();
  setInterval(() => { if (!runtime) boot(); else poll(); }, 1500);
  setInterval(refreshRuntime, 4000);
}
/* ── 启动 ───────────────────────────────────── */
function bootOrchPage() {
  window.orchDesk = {askClose: showCloseDialog, askQuit: askQuit, windowHidden: flag => starfield.hostHidden(flag)};
  window.orchOpenRun = id => openRun(id);
  reduced = motionPreference.matches;
  statsMode = lsGet("orch.stats") === "1";
  bindDialogMotion();
  starfield.bind();
  bindCharacters();
  bindCommander();
  bindOptics();
  bindHistory();
  bindSplitLayout();
  bindFlowViewport();
  applyStats(false);
  try {
    motionPreference.addEventListener("change", e => {
      reduced = e.matches;
      themeTransition?.skipTransition();
      starfield.motionChanged();
      syncOptics();
      bays.forEach(scheduleBlink);
      if (reduced) {
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      } else {
        startAnim();
      }
      flowSig = "";
      renderFlow();
    });
  } catch (e) {}
  tickClock();
  start();
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bootOrchPage, {once: true});
else bootOrchPage();
