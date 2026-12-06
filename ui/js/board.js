"use strict";
/* ── 泳道 ───────────────────────────────────── */
const TIER_COPY = {light:["轻","轻量"],standard:["中","标准"],heavy:["重","重载"]};
function tierBadge(run) {
  const tier = TIER_COPY[run?.tier];
  if (!tier) return "";
  const from = TIER_COPY[run.tier_from];
  const model = run.resolved_model || "默认模型";
  const effort = run.resolved_effort || "默认推理强度";
  const tip = "任务档位：" + tier[1] + " · 已自动分配 " + model + "（" + effort + "）以节省 token" +
    (from ? "（由" + from[1] + "自动升档）" : "");
  return '<span class="tag tier-badge" title="' + esc(tip) + '">' + (from ? from[0] + " → " : "") + tier[0] + '</span>';
}
function tags(r) {
  let out = '<span class="tag">' + KIND[kindOf(r)] + '</span>';
  out += tierBadge(r);
  if (r.verdict) {
    const ok = r.verdict === "APPROVE", bad = r.verdict === "REQUEST_CHANGES";
    out += '<span class="tag ' + (ok ? "ok" : bad ? "bad" : "") + '">' +
      (ok ? "审查通过" : bad ? "需返工" : "结论待定") + '</span>';
  }
  if (r.receipt_status) {
    const m = {done:["已交付","ok"], partial:["部分完成","warn"], blocked:["受阻","bad"]}[r.receipt_status] || [r.receipt_status, ""];
    out += '<span class="tag ' + m[1] + '">回执 · ' + esc(m[0]) + '</span>';
  }
  if (r.warning) out += '<span class="tag warn" title="' + esc(r.warning) + '">⚠ 注意</span>';
  return out;
}
function renderLanes() {
  const wf = state.workflow;
  if (!wf) return;
  const nodes = (wf.nodes || []).filter(n => n.key !== "user");
  const scroller = $("lanes");
  const gridTop = scroller.scrollTop;
  const scrolls = {};
  const reflections = new Map();
  document.querySelectorAll(".lane").forEach(l => {
    const c = l.querySelector(".cards");
    if (c) scrolls[l.dataset.key] = c.scrollTop;
    reflections.set(l.dataset.key, l.querySelector(".glass-optics"));
  });

  scroller.innerHTML = nodes.map(n => {
    const all = state.runs.filter(r => r.agent === n.key);
    const cur = all.find(r => r.status === "running") || all.find(r => r.status === "queued");
    const focus = cur
      ? '<div class="focus live" style="--c:' + n.color + '">' +
          '<div class="focus-k">' + (cur.status === "queued" ? "排队中" : "正在做") + '</div>' +
          '<div class="focus-t" title="' + esc(cur.title) + '">' + esc(cur.title) + '</div>' +
          '<div class="focus-d"><span data-live="' + esc(cur.started || cur.created || "") + '">' + fmtDur(cur.started || cur.created) + '</span> · ' + esc(STATUS_PLAIN[cur.status] || cur.status) + '</div>' +
        '</div>'
      : '<div class="focus idle">(｡-ω-)zzz 待命中</div>';
    const cards = all.slice(0, 40).map(r => {
      const dur = r.status === "running"
        ? '<span data-live="' + esc(r.started || r.created) + '">' + fmtDur(r.started || r.created) + '</span>'
        : fmtDur(r.started || r.created, r.ended);
      return '<div class="card ' + esc(r.status) + (sel === r.id ? " sel" : "") + '" data-id="' + esc(r.id) + '" tabindex="0" role="button" style="--c:' + n.color + '" title="' + esc(r.title) + '">' +
        '<div class="card-title">' + esc(r.title) + '</div>' +
        '<div class="card-meta"><div class="card-tags">' + tags(r) + '</div>' +
        '<div class="card-time">' + hm(r.started || r.created) + ' · ' + dur + '</div></div>' +
      '</div>';
    }).join("");
    const empty = all.length ? "" : '<div class="empty">' +
      (n.key === wf.commander ? "主控在终端里指挥 · 派出的活见其他席位" : "还没有出场记录") + '</div>';
    return '<section class="lane glass" data-key="' + esc(n.key) + '" style="--c:' + n.color + '">' +
      '<div class="lane-head"><div class="lane-name" title="' + esc(n.label) + '">' + esc(n.label) + '</div>' +
      '<div class="lane-role" title="' + esc(n.role) + '">' + esc(n.role) + '</div>' +
      '<span class="chip" title="任务数">' + all.length + '</span></div>' +
      focus + '<div class="cards">' + cards + empty + '</div><span class="lane-light" aria-hidden="true"></span></section>';
  }).join("");

  scroller.querySelectorAll(".card").forEach(el => {
    bindActivate(el, () => openRun(el.dataset.id));
  });
  scroller.querySelectorAll(".lane").forEach(l => {
    const reflection = reflections.get(l.dataset.key);
    if (reflection) l.append(reflection);
    else addOptics(l);
    const c = l.querySelector(".cards");
    if (c && scrolls[l.dataset.key] != null) c.scrollTop = scrolls[l.dataset.key];
    l.addEventListener("mouseenter", () => setHover(l.dataset.key));
    l.addEventListener("mouseleave", () => setHover(null));
  });
  scroller.scrollTop = gridTop;
  paintHighlight();
  // Reuse the reflections between polls and refresh their geometry on the next input.
  opticsRects = null;
}

/* ── 账号与额度 ─────────────────────────────── */
const ACC_STATE = {in:"已登录", out:"未登录", missing:"未安装", unknown:"查不到"};
const MONEY = {CNY:"¥", USD:"$"};
let accountsSeq = 0;
function accSetCommand(env, platform) {
  return platform === "windows" ? 'setx ' + env + ' "把 key 粘贴到这里"' : 'export ' + env + '="把 key 粘贴到这里"';
}
function renderAccounts(d) {
  const accounts = (d.accounts || []).map(a => {
    const quota = (a.quota || []).map(q =>
      '<div>' + esc(q.label) + ' ' + q.used + '%　' + hm(q.resets) + ' 重置</div>' +
      '<div class="acc-meter' + (q.used >= 80 ? " hot" : "") + '"><i style="width:' + Math.min(100, q.used) + '%"></i></div>').join("");
    const who = [a.detail, a.account].filter(Boolean).map(esc).join('</span><span class="acc-sub">');
    const btn = a.state === "missing" ? "" :
      '<button type="button" data-login="' + esc(a.kind) + '">' + (a.state === "in" ? "重新登录" : "登录") + '</button>';
    return '<div class="acc-row" style="--c:' + esc(a.color || "") + '">' +
      '<span><span class="acc-name">' + esc(a.label) + '</span><span class="acc-sub">' + esc((a.agents || []).join("、")) + '</span></span>' +
      '<span><span class="acc-state ' + esc(a.state) + '">' + (ACC_STATE[a.state] || esc(a.state)) + '</span>' +
        (who ? '<span class="acc-sub">' + who + '</span>' : "") + '</span>' +
      '<span class="acc-quota">' + (quota || (a.blocked ? "" : "这家查不到额度")) +
        (a.blocked ? '<div style="color:var(--warn)">' + esc(a.blocked) + '</div>' : "") + '</span>' +
      '<span>' + btn + '</span></div>';
  }).join("");
  const providers = (d.providers || []).map(p => {
    let money = "";
    const b = p.balance;
    if (b && b.ok) {
      money = (b.items || []).map(it => (MONEY[it.currency] || it.currency + " ") + esc(it.total) +
        '<span class="acc-sub">充值 ' + esc(it.topped_up) + '，赠送 ' + esc(it.granted) + '</span>').join("") || "没有余额信息";
      if (!b.available) money += '<div style="color:var(--warn)">余额不足，接口暂时调不了</div>';
    } else if (b) {
      money = '<span style="color:var(--warn)">' + esc(b.error) + '</span>';
    } else if (p.configured) {
      money = "这家不支持查余额";
    }
    const cmd = accSetCommand(p.key_env, d.platform);
    return '<div class="acc-row">' +
      '<span><span class="acc-name">' + esc(p.label) + '</span><span class="acc-sub"><code>' + esc(p.key_env) + '</code></span></span>' +
      '<span><span class="acc-state ' + (p.configured ? "in" : "out") + '">' + (p.configured ? "已配置" : "未配置") + '</span>' +
        '<span class="acc-sub">' + (p.configured ? (p.tail ? "尾号 " + esc(p.tail) : "") : "在终端里设好这个环境变量，再重启看板") + '</span></span>' +
      '<span class="acc-quota">' + money + '</span>' +
      '<span>' + (p.configured ? "" : '<button type="button" data-acc-copy="' + esc(cmd) + '">复制设置命令</button>') + '</span></div>';
  }).join("");
  const usage = (d.usage || []).map(u =>
    '<span class="acc-name" style="--c:' + agentColor(u.agent) + '">' + esc(u.agent) + '</span>' +
    '<span>' + u.runs + ' 次</span><span>' + (u.failed ? u.failed + " 次失败" : "没有失败") + '</span><span>' + (fmtSec(u.seconds) || "0s") + '</span>').join("");
  $("accounts-body").innerHTML =
    '<div class="acc-section"><h3>订阅账号</h3>' + (accounts || '<div class="empty">这个项目的成员里没有需要登录的命令行工具。</div>') + '</div>' +
    '<div class="acc-section"><h3>API key</h3>' + (providers || '<div class="empty">agents.toml 里没有配置 [providers]。</div>') + '</div>' +
    '<div class="acc-section"><h3>这个项目近 7 天</h3>' + (usage ? '<div class="acc-usage">' + usage + '</div>' : '<div class="empty">近 7 天没有派过活。</div>') + '</div>';
  $("accounts-checked").textContent = d.checked ? "检测于 " + hms(d.checked) : "";
}
const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
const focusTraps = new WeakMap();
function trapFocus(layer) {
  const active = !layer.hidden, handler = focusTraps.get(layer);
  if (active && !handler) {
    const onKey = ev => {
      if (ev.key !== "Tab" || layer.hidden) return;
      const items = [...layer.querySelectorAll(FOCUSABLE)]
        .filter(el => el.getClientRects().length && !el.closest("[inert]"));
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (!layer.contains(document.activeElement)) {
        ev.preventDefault();
        (ev.shiftKey ? last : first).focus();
      } else if (ev.shiftKey && document.activeElement === first) {
        ev.preventDefault(); last.focus();
      } else if (!ev.shiftKey && document.activeElement === last) {
        ev.preventDefault(); first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    focusTraps.set(layer, onKey);
  } else if (!active && handler) {
    document.removeEventListener("keydown", handler, true);
    focusTraps.delete(layer);
  }
}
function setLayerHidden(layer, hidden) {
  layer.hidden = hidden;
  trapFocus(layer);
}

async function loadAccounts(fresh) {
  const project = state.projectId, seq = ++accountsSeq;
  const body = $("accounts-body");
  if (!body.childElementCount) body.innerHTML = '<div class="empty">正在检查各家的登录状态…</div>';
  $("accounts-refresh").disabled = true;
  let r = null;
  try { r = await req("/api/accounts?project=" + encodeURIComponent(project || "") + (fresh ? "&fresh=1" : "")); } catch (e) {}
  if (seq !== accountsSeq) return;
  $("accounts-refresh").disabled = false;
  if (!r || !r.ok || !Array.isArray(r.data && r.data.accounts)) {
    body.innerHTML = '<div class="empty">没能读到账号状态。看板服务可能还是旧版本，重启看板后再试。</div>';
    return;
  }
  renderAccounts(r.data);
}
function openAccounts() {
  $("accounts-dialog").hidden = false;
  trapFocus($("accounts-dialog"));
  $("accounts-close").focus();
  loadAccounts(false);
}
function closeAccounts() {
  if ($("accounts-dialog").hidden) return;
  $("accounts-dialog").hidden = true;
  trapFocus($("accounts-dialog"));
  accountsSeq++;
  $("accounts-open").focus();
}
async function loginTool(kind) {
  try {
    const r = await req("/api/accounts/login", {method:"POST", body:{kind}});
    if (r.data?.ok) showToast("已打开终端。在里面完成登录后，回来点「重新检测」");
    else showToast(r.data?.error || "打开终端失败");
  } catch (e) { showToast("打开终端失败"); }
}
$("accounts-open").onclick = openAccounts;
$("accounts-close").onclick = closeAccounts;
$("accounts-refresh").onclick = () => loadAccounts(true);
$("accounts-dialog").addEventListener("click", async ev => {
  if (ev.target === $("accounts-dialog")) return closeAccounts();
  const copy = ev.target.closest("[data-acc-copy]");
  if (copy) {
    showToast(await copyText(copy.dataset.accCopy) ? "已复制。把里面的占位文字换成你的 key 再运行" : "复制失败，请手动输入：" + copy.dataset.accCopy);
    return;
  }
  const login = ev.target.closest("[data-login]");
  if (!login) return;
  login.disabled = true;
  await loginTool(login.dataset.login);
  login.disabled = false;
});
document.addEventListener("keydown", ev => {
  if (ev.key === "Escape" && !$("accounts-dialog").hidden) { ev.stopPropagation(); closeAccounts(); }
}, true);

/* ── 按任务看 ───────────────────────────────── */
const THREAD_STATUS = {
  running:["进行中",""], pass:["通过","ok"], rework:["待返工","warn"], reviewed:["已验收",""],
  unreviewed:["待验收","warn"], attention:["需要处理","bad"]
};
const OUTCOME = {
  running:["进行中",""], delivered:["已交付","✓"], pass:["通过","✓"], rework:["被退回","↺"],
  reviewed:["验收完，结论看报告","≡"], partial:["部分完成","◐"], blocked:["受阻","!"],
  noreceipt:["结束了但没写回执","?"], handed:["额度用完，已交接","↪"],
  failed:["执行受挫","✕"], lost:["进程失联","✕"], stopped:["已手动中止","■"]
};
const storedBoardView = lsGet("orch.boardView");
let boardView = ["agents", "tasks", "events"].includes(storedBoardView) ? storedBoardView : "agents";
let laneView = boardView === "tasks" ? "tasks" : "agents";
let sideEvents = lsGet("orch.sideEvents") === "1";
let unreadEvents = "";
const eventsTab = $("view-seg").querySelector('[data-view="events"]');
const sideEventsToggle = $("side-events-toggle");
function fmtSec(s) {
  if (!s) return "";
  if (s >= 3600) return Math.floor(s / 3600) + "h" + pad2(Math.floor((s % 3600) / 60)) + "m";
  return s >= 60 ? Math.floor(s / 60) + "m" + pad2(s % 60) + "s" : s + "s";
}
// 线段长度按用时取对数：太短放不下名字，太长占地方。
function stepWidth(s) {
  const a = parseTime(s.started || s.created);
  const b = s.ended ? parseTime(s.ended) : new Date();
  const sec = a && b ? Math.max(0, (b - a) / 1000) : 0;
  return Math.round(Math.min(190, Math.max(92, 54 + 21 * Math.log2(1 + sec / 20))));
}
function eventsTabVisible() {
  return !$("events-panel").hidden && !$("tasks-pane").inert;
}
function paintEventBadge() {
  if (eventsTabVisible()) unreadEvents = "";
  eventsTab.dataset.unread = unreadEvents;
  if (unreadEvents) eventsTab.setAttribute("aria-label", unreadEvents === "bad" ? "事件流，有新异常" : "事件流，有新结束记录");
  else eventsTab.removeAttribute("aria-label");
}
function syncSideEvents(animate = false) {
  const available = splitStage.dataset.panes === "tasks" && splitStage.clientWidth >= 1080;
  const side = available && sideEvents && boardView !== "events";
  if (!available && document.activeElement === sideEventsToggle) $("accounts-open").focus();
  sideEventsToggle.hidden = !available;
  sideEventsToggle.setAttribute("aria-pressed", String(side));
  $("tasks-pane").classList.toggle("has-side-events", side);
  $("events-panel").hidden = !(side || boardView === "events");
  $("events-panel-title").hidden = !side;
  paintEventBadge();
  if (!$("tasks-pane").inert) moveSegment($("view-seg"), animate);
}
function applyBoardView(animate = false) {
  $("lanes").hidden = boardView !== "agents";
  $("threads").hidden = boardView !== "tasks";
  document.querySelectorAll("#view-seg button").forEach(b => {
    const on = b.dataset.view === boardView;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  $("view-hint").textContent = boardView === "tasks" ? "一行一个任务，从派出到收货" : "";
  if (boardView === "tasks") renderThreads();
  syncSideEvents(animate);
}
function renderThreads() {
  const box = $("threads");
  if (!box || box.hidden) return;
  const data = state.threads;
  if (!data) {
    box.innerHTML = '<div class="empty">看板服务还是旧版本，没有按任务分组的数据。重启看板后再看。</div>';
    return;
  }
  const top = box.scrollTop;
  const wf = state.workflow || {};
  const boss = (state.agents.find(a => a.key === wf.commander) || {}).key || "主控";
  const rows = (data.threads || []).map(th => {
    const chain = th.steps.map(s => {
      const o = OUTCOME[s.outcome] || [s.outcome, ""];
      const live = s.outcome === "running";
      const dur = live ? fmtDur(s.started || s.created) : (s.ended ? fmtDur(s.started || s.created, s.ended) : "");
      const label = s.agent + " " + (KIND[s.kind] || "调用") + "，" + o[0] + (dur ? "，用时 " + dur : "") +
        (s.inferred ? "（没写明对应哪张单，按时间推测归到这里）" : "");
      return '<button type="button" class="th-step ' + esc(s.kind) + ' o-' + esc(s.outcome) + (s.inferred ? " inferred" : "") +
        (sel === s.id ? " sel" : "") + '" data-id="' + esc(s.id) + '" style="--c:' + agentColor(s.agent) + ';width:' + stepWidth(s) + 'px"' +
        ' aria-label="' + esc(label) + '" title="' + esc(label) + '">' +
        '<span class="th-rail"></span><span class="th-stop">' + o[1] + '</span>' +
        '<span class="th-cap"><b>' + esc(s.agent) + '</b><span' + (live ? ' data-live="' + esc(s.started || s.created || "") + '"' : "") + '>' + dur + '</span>' +
        tierBadge(runById(s.id)) + '</span></button>';
    }).join("");
    const st = THREAD_STATUS[th.status] || [th.status, ""];
    return '<article class="thread">' +
      '<div><div class="th-title" title="' + esc(th.title) + '">' + esc(th.title) + '</div>' +
        '<div class="th-meta">' + (th.task ? '<span>' + esc(th.task) + '</span>' : "") +
        (th.rounds > 1 ? '<span>第 ' + th.rounds + ' 轮</span>' : "") + '<span>' + hm(th.updated) + '</span></div></div>' +
      '<div class="th-chain"><div class="th-origin"><span>' + esc(boss) + '</span><i></i></div>' + chain + '</div>' +
      '<div class="th-end"><span class="tag ' + st[1] + '">' + st[0] + '</span>' +
        '<div class="th-total">' + (th.seconds ? "共 " + fmtSec(th.seconds) : "") + '</div></div>' +
    '</article>';
  }).join("");
  const loose = (data.loose || []).map(runById).filter(Boolean).slice(0, 30).map(r =>
    '<button type="button" class="loose-row" data-id="' + esc(r.id) + '" style="--c:' + agentColor(r.agent) + '" title="' + esc(r.title) + '">' +
      '<span class="lr-time">' + hm(r.started || r.created) + '</span><span class="lr-agent">' + esc(r.agent) + '</span>' +
      '<span class="tag">' + KIND[kindOf(r)] + '</span><span class="lr-title">' + esc(r.title) + ' ' + tierBadge(r) + '</span></button>').join("");
  box.innerHTML =
    (rows || '<div class="empty">还没有派过活。派活单发出去之后，这里会按任务显示它经过了谁。</div>') +
    (loose ? '<div class="loose-head">没有对应派活单的调用（方案、分支审查、试音等）</div>' + loose : "") +
    (rows ? '<p class="th-legend">线的颜色代表谁在做，实线是派活，虚线是验收，线越长用时越久。端点是结果：✓ 交回了，实心 ✓ 通过，↺ 被退回，✕ 失败。颜色变淡的验收是按时间推测归进来的，验收时加 <code>--task</code> 可以写明。点任意一段看日志和回执。</p>' : "");
  box.querySelectorAll("[data-id]").forEach(el => { el.onclick = () => openRun(el.dataset.id); });
  box.scrollTop = top;
}
document.querySelectorAll("#view-seg button").forEach(b => {
  b.onclick = () => {
    boardView = b.dataset.view;
    if (boardView !== "events") laneView = boardView;
    lsSet("orch.boardView", boardView);
    applyBoardView(true);
  };
});
sideEventsToggle.onclick = () => {
  sideEvents = sideEventsToggle.getAttribute("aria-pressed") !== "true";
  lsSet("orch.sideEvents", sideEvents ? "1" : "0");
  if (sideEvents && boardView === "events") {
    boardView = laneView;
    lsSet("orch.boardView", boardView);
  }
  applyBoardView(true);
};
applyBoardView();

/* ── 事件流 ─────────────────────────────────── */
function renderEvents(previous) {
  const wf = state.workflow || {commander:"claude"};
  const evs = [];
  if (!previous) unreadEvents = "";
  for (const r of state.runs) {
    const started = parseTime(r.started || r.created);
    if (started) evs.push({t:started, r, type:"start"});
    const ended = parseTime(r.ended);
    if (ended) {
      evs.push({t:ended, r, type:"end"});
      if (previous && previous.get(r.id) !== r.status && !eventsTabVisible()) {
        if (r.status !== "done" && r.status !== "stopped") unreadEvents = "bad";
        else if (!unreadEvents) unreadEvents = "end";
      }
    }
  }
  paintEventBadge();
  evs.sort((a, b) => b.t - a.t);
  const rows = evs.slice(0, 30).map(e => {
    const r = e.r;
    if (e.type === "start") {
      const from = wf.commander || "claude";
      return '<div class="ev start" data-run="' + esc(r.id) + '" tabindex="0" role="button">' +
        '<span class="ev-time">' + hms(e.t.toISOString()) + '</span><span class="ev-icon">▶</span>' +
        '<span class="ev-text"><span class="an" style="--c:' + agentColor(from) + '">' + esc(from) + '</span> → ' +
        '<span class="an" style="--c:' + agentColor(r.agent) + '">' + esc(r.agent) + '</span> · ' +
        WF_LABEL[kindOf(r)] + ' · ' + esc(r.title) + '</span></div>';
    }
    const st = r.status;
    const icon = st === "done" ? "✓" : st === "stopped" ? "■" : "✗";
    const cls = st === "done" ? "ok" : st === "stopped" ? "stop" : "bad";
    return '<div class="ev end ' + cls + '" data-run="' + esc(r.id) + '" tabindex="0" role="button">' +
      '<span class="ev-time">' + hms(e.t.toISOString()) + '</span><span class="ev-icon">' + icon + '</span>' +
      '<span class="ev-text"><span class="an" style="--c:' + agentColor(r.agent) + '">' + esc(r.agent) + '</span> · ' +
      esc(STATUS_PLAIN[st] || st) + '</span></div>';
  });
  const empty = '<div class="empty empty-action"><div>还没有任务记录。在终端运行「orch plan &quot;你的需求&quot; --bg」发起第一份方案</div>' +
    '<button type="button" data-copy-plan>复制命令</button></div>';
  paintEventList($("events"), rows.join("") || empty);
  paintEventList($("flow-events"), rows.slice(0, 8).join("") || '<p class="empty">还没有任务记录</p>');
}
const eventListMarkup = new WeakMap();
function paintEventList(box, markup) {
  if (eventListMarkup.get(box) === markup) return;
  eventListMarkup.set(box, markup);
  const top = box.scrollTop;
  const active = box.contains(document.activeElement) ? document.activeElement : null;
  const focusIndex = active ? [...box.children].indexOf(active) : -1;
  box.innerHTML = markup;
  const copy = box.querySelector("[data-copy-plan]");
  if (copy) copy.onclick = async () => {
    await copyText('orch plan "你的需求" --bg');
    copy.textContent = "已复制 ✓";
    setTimeout(() => { copy.textContent = "复制命令"; }, 1500);
  };
  box.querySelectorAll(".ev").forEach(el => { bindActivate(el, () => openRun(el.dataset.run)); });
  if (focusIndex >= 0) {
    const match = [...box.children].find(el => el.className === active.className && el.dataset.run === active.dataset.run);
    (match || box.children[focusIndex])?.focus({preventScroll:true});
  }
  box.scrollTop = top;
}

