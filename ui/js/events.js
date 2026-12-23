"use strict";

let eventsPageFilter = {text:"", agent:"", type:"", status:""};
let eventsPageLimit = 200;
let eventsPageUnread = "";
let eventsPagePicked = "";          // 点的是哪一条：同一个任务有开始和结束两条，只亮一条
let eventsPageAgentSig = null;
const eventsPageMarkup = new WeakMap();
const EVENTS_PAGE_EMPTY =
  '<div class="empty empty-action"><div>还没有任务记录。到「对话」页向总指挥说你的需求，或在终端运行 orch plan &quot;你的需求&quot; --bg</div>' +
  '<button type="button" data-goto-chat>开始对话</button>' +
  '<button type="button" data-copy-plan>复制命令</button></div>';
const EVENTS_PAGE_FILTERED =
  '<div class="empty empty-action"><div>没有符合条件的事件</div>' +
  '<button type="button" data-clear-filter>清除筛选</button></div>';

const eventsStatus = r => {
  const s = r.status;
  if (s === "running" || s === "queued") return "running";
  if (s === "failed" || s === "lost") return "bad";
  if (s === "done" || s === "stopped") return s;
  return s || "";
};
const eventsPad2 = n => String(n).padStart(2, "0");

function buildEvents(runs, commander) {
  const from = commander || "claude";
  const evs = [];
  for (const r of runs || []) {
    const started = parseTime(r.started || r.created);
    if (started) evs.push({id:r.id + ":start", runId:r.id, type:"start", at:started, run:r, from});
    const ended = parseTime(r.ended);
    if (ended) evs.push({id:r.id + ":end", runId:r.id, type:"end", at:ended, run:r, from});
  }
  return evs.sort((a, b) => b.at - a.at);
}

function filterEvents(events, filter) {
  const f = filter || {};
  const words = String(f.text || "").toLowerCase().split(/\s+/).filter(Boolean);
  return (events || []).filter(e => {
    const r = e.run;
    if (f.agent && r.agent !== f.agent) return false;
    if (f.type && kindOf(r) !== f.type) return false;
    if (f.status && eventsStatus(r) !== f.status) return false;
    if (!words.length) return true;
    const hay = [r.title, r.agent, r.id].join(" ").toLowerCase();
    return words.every(w => hay.includes(w));
  });
}

function groupEventsByDay(events, now) {
  const base = now instanceof Date ? now : new Date(now || Date.now());
  const today = new Date(base.getFullYear(), base.getMonth(), base.getDate());
  const yest = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  const keyOf = d => d.getFullYear() + "-" + eventsPad2(d.getMonth() + 1) + "-" + eventsPad2(d.getDate());
  const todayKey = keyOf(today), yestKey = keyOf(yest);
  const groups = [], byKey = new Map();
  for (const e of events || []) {
    const key = keyOf(e.at);
    let g = byKey.get(key);
    if (!g) {
      const label = key === todayKey ? "今天"
        : key === yestKey ? "昨天"
        : e.at.getFullYear() === today.getFullYear()
          ? (e.at.getMonth() + 1) + "月" + e.at.getDate() + "日"
          : e.at.getFullYear() + "年" + (e.at.getMonth() + 1) + "月" + e.at.getDate() + "日";
      g = {key, label, events:[]};
      byKey.set(key, g);
      groups.push(g);
    }
    g.events.push(e);
  }
  return groups;
}

function eventsPageReadStored() {
  try {
    const saved = JSON.parse(lsGet("orch.events") || "null");
    if (saved && typeof saved === "object") {
      for (const k of ["text", "agent", "type", "status"]) {
        if (typeof saved[k] === "string") eventsPageFilter[k] = saved[k];
      }
    }
  } catch (e) {}
}

function eventsPageSyncControls() {
  for (const [id, key] of [["events-search", "text"], ["events-agent", "agent"], ["events-type", "type"], ["events-status", "status"]]) {
    const el = $(id);
    if (el) el.value = eventsPageFilter[key];
  }
}

function eventsPageSaveFilter() {
  lsSet("orch.events", JSON.stringify(eventsPageFilter));
}

function eventsPageSyncAgents() {
  const box = $("events-agent");
  if (!box) return;
  const agents = (state.agents || []).filter(a => a && a.key);
  const keys = agents.map(a => a.key);
  const sig = agents.map(a => a.key + "\u0002" + (a.label || "")).join("\u0001");
  if (sig === eventsPageAgentSig) return;
  eventsPageAgentSig = sig;
  box.innerHTML = '<option value="">全部成员</option>' +
    agents.map(a => '<option value="' + esc(a.key) + '">' + esc(a.label || a.key) + '</option>').join("");
  const cur = eventsPageFilter.agent || "";
  box.value = keys.includes(cur) ? cur : "";
  if (box.value !== cur) {
    eventsPageFilter.agent = box.value;
    eventsPageSaveFilter();
  }
}

function eventsPageEventMarkup(e, selected) {
  const r = e.run, on = selected === e.id;
  const time = hms(e.at.toISOString());
  if (e.type === "start") {
    return '<div class="ev start' + (on ? " sel" : "") + '" data-run="' + esc(r.id) + '" data-event="' + esc(e.id) + '" tabindex="0" role="button"' +
      (on ? ' aria-current="true"' : '') + '>' +
      '<span class="ev-time">' + time + '</span><span class="ev-icon">▶</span>' +
      '<span class="ev-text"><span class="an" style="--c:' + esc(agentColor(e.from)) + '">' + esc(e.from) + '</span> → ' +
      '<span class="an" style="--c:' + esc(agentColor(r.agent)) + '">' + esc(r.agent) + '</span> · ' +
      esc(WF_LABEL[kindOf(r)] || "") + ' · ' + esc(r.title) + '</span></div>';
  }
  const st = r.status;
  const icon = st === "done" ? "✓" : st === "stopped" ? "■" : "✗";
  const cls = st === "done" ? "ok" : st === "stopped" ? "stop" : "bad";
  return '<div class="ev end ' + cls + (on ? " sel" : "") + '" data-run="' + esc(r.id) + '" data-event="' + esc(e.id) + '" tabindex="0" role="button"' +
    (on ? ' aria-current="true"' : '') + '>' +
    '<span class="ev-time">' + time + '</span><span class="ev-icon">' + icon + '</span>' +
    '<span class="ev-text"><span class="an" style="--c:' + esc(agentColor(r.agent)) + '">' + esc(r.agent) + '</span> · ' +
    esc(STATUS_PLAIN[st] || st) + ' · ' + esc(r.title) + '</span></div>';
}

function eventsPageClearFilter() {
  eventsPageFilter = {text:"", agent:"", type:"", status:""};
  eventsPageLimit = 200;
  eventsPageSyncControls();
  eventsPageSaveFilter();
  paintEvents();
}

function eventsPageFilterChanged() {
  for (const [id, key] of [["events-search", "text"], ["events-agent", "agent"], ["events-type", "type"], ["events-status", "status"]]) {
    const el = $(id);
    if (el) eventsPageFilter[key] = el.value || "";
  }
  eventsPageLimit = 200;
  eventsPageSaveFilter();
  paintEvents();
}

function paintEventsList(box, markup) {
  if (!box || eventsPageMarkup.get(box) === markup) return;
  eventsPageMarkup.set(box, markup);
  const top = box.scrollTop;
  const focusSel = ".ev, [data-more], [data-clear-filter], [data-copy-plan]";
  const active = box.contains(document.activeElement) ? document.activeElement : null;
  const before = active ? [...box.querySelectorAll(focusSel)] : [];
  const focusIndex = active ? before.indexOf(active) : -1;
  box.innerHTML = markup;
  const copy = box.querySelector("[data-copy-plan]");
  if (copy) copy.onclick = async () => {
    await copyText('orch plan "你的需求" --bg');
    copy.textContent = "已复制 ✓";
    setTimeout(() => { copy.textContent = "复制命令"; }, 1500);
  };
  const chat = box.querySelector("[data-goto-chat]");
  if (chat) chat.onclick = () => showPage("chat");
  const clear = box.querySelector("[data-clear-filter]");
  if (clear) clear.onclick = eventsPageClearFilter;
  const more = box.querySelector("[data-more]");
  if (more) more.onclick = () => { eventsPageLimit += 200; paintEvents(); };
  box.querySelectorAll(".ev").forEach(el => { bindActivate(el, () => { eventsPagePicked = el.dataset.event; openRun(el.dataset.run); paintEvents(); }); });
  if (active) {
    const after = [...box.querySelectorAll(focusSel)];
    let match = null;
    if (active.classList && active.classList.contains("ev")) {
      match = after.find(el => el.dataset.event === active.dataset.event);
    } else if (active.hasAttribute && active.hasAttribute("data-more")) {
      match = box.querySelector("[data-more]");
    } else if (active.hasAttribute && active.hasAttribute("data-clear-filter")) {
      match = box.querySelector("[data-clear-filter]");
    } else if (active.hasAttribute && active.hasAttribute("data-copy-plan")) {
      match = box.querySelector("[data-copy-plan]");
    }
    if (!match && focusIndex >= 0 && after.length) match = after[Math.min(focusIndex, after.length - 1)] || null;
    if (match) match.focus({preventScroll:true});
  }
  box.scrollTop = top;
}

function paintEvents() {
  eventsPageSyncAgents();
  const wf = state.workflow || {commander:"claude"};
  const all = buildEvents(state.runs || [], wf.commander || "claude");
  const filtered = filterEvents(all, eventsPageFilter);
  const filtering = !!(eventsPageFilter.text.trim() || eventsPageFilter.agent || eventsPageFilter.type || eventsPageFilter.status);
  const count = $("events-count");
  if (count) count.textContent = filtering ? filtered.length + " / " + all.length + " 条" : all.length + " 条";
  const shown = filtered.slice(0, eventsPageLimit);
  const open = typeof sel !== "undefined" ? sel : null;
  const selected = open && (shown.find(e => e.runId === open && e.id === eventsPagePicked) || shown.find(e => e.runId === open))?.id;
  const groups = groupEventsByDay(shown, new Date());
  let markup = groups.map(g =>
    '<section class="ev-day"><h3>' + esc(g.label) + '</h3>' +
    g.events.map(e => eventsPageEventMarkup(e, selected)).join("") +
    '</section>').join("");
  if (!all.length) markup = EVENTS_PAGE_EMPTY;
  else if (!filtered.length) markup = EVENTS_PAGE_FILTERED;
  else if (filtered.length > eventsPageLimit) markup += '<button type="button" data-more>再显示 200 条</button>';
  paintEventsList($("events"), markup);
}

function renderEvents(previous) {
  const active = pageActive("events");
  if (!previous) eventsPageUnread = "";
  else if (!active) {
    for (const r of state.runs || []) {
      if (!parseTime(r.ended) || previous.get(r.id) === r.status) continue;
      if (r.status === "failed" || r.status === "lost") eventsPageUnread = "bad";
      else if (!eventsPageUnread) eventsPageUnread = "end";
    }
  }
  if (active) eventsPageUnread = "";
  setPageBadge("events", eventsPageUnread);
  if (active) paintEvents();
}

eventsPageReadStored();
eventsPageSyncControls();
const eventsSearchEl = $("events-search");
if (eventsSearchEl) eventsSearchEl.addEventListener("input", eventsPageFilterChanged);
for (const id of ["events-agent", "events-type", "events-status"]) {
  const el = $(id);
  if (el) el.addEventListener("change", eventsPageFilterChanged);
}
