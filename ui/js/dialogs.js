"use strict";
/* ── 桌面外壳：项目、浮层、欢迎页、对话框 ─── */
function detectDesktop() {
  return !!(window.pywebview && window.pywebview.api);
}
function setPin(on) {
  const btn = $("pin-btn");
  btn.classList.toggle("on", !!on);
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = on ? "取消置顶" : "置顶窗口";
  if (commanderWindow) {
    $("commander-pin").setAttribute("aria-pressed", String(!!on));
    $("commander-pin").title = btn.title;
    $("commander-pin").setAttribute("aria-label", btn.title);
  }
}
function activeProject() {
  if (lockedId) {
    const found = projects.find(x => x.id === lockedId);
    if (found) return found;
    return {id: lockedId, name: state.project || "该项目", path: state.projectPath || ""};
  }
  return (runtime && runtime.active_project) || null;
}
function applyRuntime() {
  if (!runtime) return;
  const pill = $("screen-pill"), dot = $("screen-dot"), text = $("screen-text");
  const clients = Number(runtime.web_clients || 0);
  if (desktopUI) {
    pill.hidden = false;
    pill.classList.add("mono");
    dot.hidden = clients <= 0;
    pill.classList.toggle("online", clients > 0);
    text.textContent = ":" + runtime.port + (clients > 0 ? " · " + clients : "");
    pill.title = "网页副屏" + (clients > 0 ? " · " + clients + " 个在线" : "");
  } else if (runtime.mode === "desktop") {
    pill.hidden = false;
    pill.classList.remove("mono");
    dot.hidden = true;
    pill.classList.remove("online");
    text.textContent = "桌面主机在线 · 唤回窗口";
    pill.title = "唤回桌面窗口";
  } else {
    pill.hidden = true;
  }
  $("pin-btn").hidden = !desktopUI;
  if (!commanderWindow) setPin(!!(runtime.window && runtime.window.pinned));
  $("welcome-pick").hidden = !desktopUI;
  syncWelcomeCopy();
  $("first-run-reveal").hidden = $("first-run-config").hidden = !desktopUI;
  $("palette-open").hidden = !desktopUI;
  $("palette-hint").hidden = desktopUI;
  updateCloseCopy();
  if (desktopUI && runtime.port && Number(runtime.port) !== 8765 && !portNoticeShown) {
    portNoticeShown = true;
    portNoticeUntil = Date.now() + 5000;
    renderBroadcast();
  }
  renderTop();
  renderPopSync();
  if (desktopUI && !commanderWindow && !commander.desktopOpenInitialized) {
    commander.desktopOpenInitialized = true;
    const saved = lsGet("orch.commanderOpen");
    commander.open = saved === null ? window.innerWidth >= 1200 : saved === "1";
  }
  if (!commander.settingsRequested) {
    commander.settingsRequested = true;
    readCommanderSettings().catch(() => { commander.settingsRequested = false; });
  }
  renderCommander();
  scheduleCommanderPoll();
}
async function refreshRuntime() {
  if (document.hidden) return;
  try {
    const r = await req("/api/runtime");
    if (r.ok && r.data && r.data.app === "orch") {
      runtime = r.data;
      applyRuntime();
    }
  } catch (e) {}
}
async function loadProjects() {
  try {
    const r = await req("/api/projects");
    if (r.ok && r.data) {
      projects = Array.isArray(r.data.items) ? r.data.items : [];
      projectsLoaded = Date.now();
    }
  } catch (e) {}
  renderWelcomeRecent();
  if (paletteOpen) renderPalette();
}
function syncWelcomeCopy() {
  $("welcome-copy").hidden = desktopUI || !projectsLoaded || !!projects.length;
}
function renderWelcomeRecent() {
  syncWelcomeCopy();
  const box = $("welcome-recent");
  if (!box) return;
  const items = projects.slice(0, 6);
  if (!items.length) { box.innerHTML = ""; return; }
  box.innerHTML = '<div class="recent-label">最近项目</div>' + items.map(p =>
    '<button class="recent-row" type="button" data-path="' + esc(p.path) + '"' + (p.valid ? "" : " disabled") + '>' +
      '<span class="p-main"><span class="p-name">' + esc(p.name) + '</span>' +
      '<span class="p-path">' + esc(shortPath(p.path)) + '</span></span>' +
      (p.valid ? (p.active_runs > 0 ? '<span class="p-badge">▶ ' + p.active_runs + '</span>' : '<span></span>')
               : '<span class="p-badge">失效</span>') +
    '</button>').join("");
  box.querySelectorAll(".recent-row").forEach(row => {
    row.onclick = () => switchProject(row.dataset.path);
  });
}
function showWelcome() {
  const already = !$("welcome").hidden;
  $("welcome").hidden = false;
  $("state-card").hidden = true;
  stateSig = "";
  $("welcome-pick").hidden = !desktopUI;
  syncWelcomeCopy();
  if (!lockedId) {
    $("proj-name").textContent = "未选择项目";
    $("proj-lock").hidden = true;
    $("proj").classList.remove("locked");
  }
  $("first-run").hidden = true;
  hideInstallCenter();
  $("install-menu-item").hidden = true;
  doctorAt = 0;
  if (!already) {
    renderWelcomeRecent();
    renderCommander();
  }
  if (!projectsLoaded) loadProjects();
}
function hideWelcome() {
  $("welcome").hidden = true;
}
function hideState() {
  $("state-card").hidden = true;
  stateSig = "";
}
function actionButton(text, fn, primary) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = text;
  if (primary) btn.className = "btn-primary";
  btn.onclick = fn;
  return btn;
}
function showState(kind, ap, detail) {
  hideWelcome();
  $("first-run").hidden = true;
  hideInstallCenter();
  $("install-menu-item").hidden = true;
  doctorAt = 0;
  const project = ap || activeProject() || {};
  let titleText = "", descText = "";
  if (kind === "config") {
    const info = parseBadDetail(detail || project.error);
    titleText = "agents.toml 解析失败";
    descText = info.line
      ? "第 " + info.line + " 行附近格式有误：" + info.err + "。修正后点击重新加载即可恢复。"
      : info.err + "。修正后点击重新加载即可恢复。";
  } else {
    const path = String(project.path || state.projectPath || "").trim();
    titleText = "找不到「" + (project.name || state.project || "该项目") + "」的目录或 agents.toml";
    descText = path ? "原路径 " + path + " 可能已被移动或删除。" : "原路径未知，可能已被移动或删除。";
  }
  const sig = kind + "|" + (desktopUI ? "desktop" : "web") + "|" + titleText + "|" + descText;
  if (!$("state-card").hidden && sig === stateSig) return;
  stateSig = sig;
  $("state-title").textContent = titleText;
  $("state-desc").textContent = descText;
  const actions = $("state-actions");
  actions.innerHTML = "";
  if (kind === "config") {
    if (desktopUI) {
      actions.appendChild(actionButton("打开配置文件", () => {
        const base = String(project.path || state.projectPath || "").replace(/[\\/]+$/, "");
        callDesk("open_file", base + "\\agents.toml");
      }));
    }
    actions.appendChild(actionButton("重新加载", () => boot(), true));
  } else {
    if (desktopUI) {
      actions.appendChild(actionButton("重新定位", async () => {
        const path = await callDesk("pick_folder");
        if (path) switchProject(path);
      }, true));
    }
    actions.appendChild(actionButton("从列表移除", async () => {
      const id = project.id || lockedId;
      if (id) await req("/api/projects/remove", {method: "POST", body: {id}});
      if (lockedId === id) clearLock(true);
      await boot();
    }, !desktopUI));
  }
  $("state-card").hidden = false;
  renderCommander();
}
function ensureView() {
  if (!runtime || lockedId) return;
  const ap = runtime.active_project;
  if (!ap) { showWelcome(); return; }
  if (ap.error) { showState(projectState(ap, ap.error), ap, ap.error); return; }
  if (!ap.valid) { showState("invalid", ap); return; }
  hideWelcome();
  hideState();
}
function showActivitySwitch(ls) {
  const to = (ls.to && ls.to.name) || "";
  const from = ls.from;
  $("follow-text").textContent = "「" + to + "」开始了新任务，已切换过去";
  const btn = $("follow-lock");
  btn.hidden = !from;
  if (from) {
    btn.textContent = "切回 " + from.name;
    btn.onclick = async () => {
      $("follow-toast").classList.remove("show");
      await req("/api/projects/switch", {method: "POST", body: {path: from.path}});
      suppressFollowOnce = true;
      poll(true);
    };
  }
  $("follow-toast").classList.add("show");
  clearTimeout(followTimer);
  followTimer = setTimeout(() => $("follow-toast").classList.remove("show"), 6000);
}
function showFollow(prevId, newName) {
  followPrevId = prevId;
  const btn = $("follow-lock");
  btn.hidden = false;
  btn.textContent = "锁定原项目";
  btn.onclick = () => lockTo(followPrevId);
  $("follow-text").textContent = "已随桌面切换至「" + (newName || "") + "」";
  $("follow-toast").classList.add("show");
  clearTimeout(followTimer);
  followTimer = setTimeout(() => $("follow-toast").classList.remove("show"), 3000);
}
function applyLockUrl() {
  const url = new URL(location.href);
  if (lockedId) url.searchParams.set("project", lockedId);
  else url.searchParams.delete("project");
  history.replaceState({}, "", url.pathname + (url.search || ""));
}
function lockTo(id) {
  if (!id || desktopUI) return;
  lockedId = id;
  applyLockUrl();
  $("follow-toast").classList.remove("show");
  renderTop();
  renderPopSync();
  poll();
}
function clearLock(silent) {
  lockedId = null;
  followPrevId = null;
  applyLockUrl();
  renderTop();
  renderPopSync();
  if (!silent) showToast("已恢复跟随桌面项目");
}
function togglePalette() {
  if (paletteOpen) closePalette();
  else openPalette();
}
function openPalette() {
  if (paletteOpen) return;
  paletteOpen = true;
  paletteSel = 0;
  $("palette").hidden = false;
  trapFocus($("palette"));
  $("proj").setAttribute("aria-expanded", "true");
  $("palette-search").value = "";
  $("palette-open").hidden = !desktopUI;
  $("palette-hint").hidden = desktopUI;
  $("palette-unlock").hidden = !lockedId;
  renderPalette();
  loadProjects();
  setTimeout(() => {
    $("palette-search").focus();
    $("palette-search").select();
  }, 0);
}
function closePalette() {
  if (!paletteOpen) return;
  paletteOpen = false;
  $("palette").hidden = true;
  trapFocus($("palette"));
  $("proj").setAttribute("aria-expanded", "false");
  try { $("proj").focus(); } catch (e) {}
}
function scrollPaletteSelection() {
  const row = $("palette-list").querySelector(".palette-row.sel");
  if (row) row.scrollIntoView({block: "nearest"});
}
function renderPalette() {
  const rawQ = String($("palette-search").value || "").trim();
  const q = rawQ.toLowerCase();
  const items = projects.filter(p => !q || (p.name + " " + p.path).toLowerCase().includes(q));
  paletteRows = items;
  if (paletteSel >= items.length) paletteSel = Math.max(0, items.length - 1);
  const box = $("palette-list");
  if (!items.length) {
    let emptyText;
    if (rawQ) {
      emptyText = desktopUI
        ? '没有匹配「' + esc(rawQ) + '」的项目。清空搜索词，或点下方按钮打开其他目录。'
        : '没有匹配「' + esc(rawQ) + '」的项目。清空搜索词查看全部最近项目。';
    } else if (!projects.length) {
      emptyText = desktopUI
        ? '还没有最近项目。点「打开其他目录…」选一个仓库。'
        : '还没有最近项目。在桌面版里打开目录，或在项目目录运行 orch dashboard。';
    } else {
      emptyText = '没有匹配的项目。';
    }
    box.innerHTML = '<div class="palette-empty">' + emptyText + '</div>';
    return;
  }
  const pinSvg = '<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M9.6 1.6 14.4 6.4 12.5 8.3 10.9 7.9 7.6 11.2 7.9 12.9 6.4 14.4 1.6 9.6 3.1 8.1 4.8 8.4 8.1 5.1 7.7 3.5 9.6 1.6Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M5.2 10.8 1.8 14.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';
  const current = lockedId || (runtime && runtime.active_project && runtime.active_project.id) || "";
  box.innerHTML = items.map((p, i) => {
    const badge = p.active_runs > 0 ? '<span class="p-badge">▶ ' + p.active_runs + '</span>'
      : (p.valid ? "" : '<span class="p-badge invalid">失效</span>');
    const decision = desktopUI && waitingProject(p.id) ? '<span class="commander-decision">◆ 待确认</span>' : "";
    const isCurrent = p.id === current;
    const cls = "palette-row" + (i === paletteSel ? " sel" : "") + (isCurrent ? " current" : "");
    return '<div class="' + cls + '" role="button" tabindex="' + (i === paletteSel ? "0" : "-1") + '"' +
      (isCurrent ? ' aria-current="true"' : '') + ' data-i="' + i + '" data-path="' + esc(p.path) + '">' +
      '<span class="p-main"><span class="p-name"><span class="p-name-text">' + esc(p.name) + '</span>' +
      (isCurrent ? '<span class="p-current">✓ 当前</span>' : '') + decision + '</span>' +
      '<span class="p-path">' + esc(shortPath(p.path)) + '</span></span>' + badge +
      '<button class="palette-pin' + (p.pinned ? " on" : "") + '" type="button" data-pin="' + esc(p.id) + '" ' +
      'title="' + (p.pinned ? "取消置顶" : "置顶项目") + '" aria-pressed="' + (!!p.pinned) + '">' + pinSvg + '</button>' +
      '</div>';
  }).join("");
  box.querySelectorAll(".palette-row").forEach(row => {
    row.onclick = ev => {
      if (ev.target.closest(".palette-pin")) return;
      const item = items[Number(row.dataset.i)];
      if (item) switchProject(item.path);
    };
    row.onkeydown = ev => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        const item = items[Number(row.dataset.i)];
        if (item) switchProject(item.path);
      }
    };
  });
  box.querySelectorAll(".palette-pin").forEach(btn => {
    btn.onclick = async ev => {
      ev.stopPropagation();
      const item = projects.find(x => x.id === btn.dataset.pin);
      if (!item) return;
      const r = await req("/api/projects/pin", {method: "POST", body: {id: item.id, pinned: !item.pinned}});
      if (r.ok) {
        item.pinned = !item.pinned;
        renderPalette();
        renderWelcomeRecent();
      } else {
        showToast("置顶失败，请重试");
      }
    };
  });
}
async function cleanInvalid() {
  const bad = projects.filter(p => !p.valid);
  if (!bad.length) { showToast("没有失效路径"); return; }
  let done = 0;
  for (const item of bad) {
    const r = await req("/api/projects/remove", {method: "POST", body: {id: item.id}});
    if (r.ok) done++;
  }
  if (lockedId && bad.some(p => p.id === lockedId)) clearLock(true);
  await loadProjects();
  showToast("已清理 " + done + " 条失效路径");
}
async function switchProject(path) {
  if (!path) return;
  let r = null;
  try { r = await req("/api/projects/switch", {method: "POST", body: {path}}); } catch (e) { r = null; }
  if (!r) { showToast("切换失败，请确认指挥台仍在运行"); return; }
  const data = r.data || {};
  if (data.ok) {
    await finishProjectSwitch();
    return;
  }
  if (data.needs_init) {
    closePalette();
    showInitCard(data.path || path);
    return;
  }
  if (data.error === "not_found") showToast("找不到这个目录，可能已被移动或删除");
  else showToast("切换失败，请重试");
}
async function finishProjectSwitch() {
  if (lockedId) clearLock(true);
  closePalette();
  suppressFollowOnce = true;
  commander.held = false;
  if (booting) await poll(true);
  else await boot();
}
async function openDemo() {
  const btn = $("welcome-demo");
  if (btn.disabled) return;
  btn.disabled = true;
  btn.textContent = "正在打开示例项目…";
  try {
    const {ok, data} = await req("/api/projects/demo", {method:"POST", body:{}});
    if (!ok || !data?.ok) throw new Error("demo");
    await finishProjectSwitch();
  } catch (e) {
    showToast("打开示例项目失败，请重试");
  } finally {
    btn.textContent = "打开示例项目（免配置试音）";
    btn.disabled = false;
  }
}
async function openOtherDir() {
  const path = await callDesk("pick_folder");
  if (!path) {
    if (!desktopUI) showToast("在桌面版里可以打开新目录");
    return;
  }
  closePalette();
  await switchProject(path);
}
function focusButton(id) {
  requestAnimationFrame(() => {
    const el = $(id);
    if (el) el.focus();
  });
}
function showInitCard(path) {
  pendingInitPath = path;
  $("init-title").textContent = "「" + folderName(path) + "」还没有初始化 orch";
  $("init-card").hidden = false;
  trapFocus($("init-card"));
  focusButton("init-confirm");
}
async function confirmInit() {
  const path = pendingInitPath;
  if (!path) return;
  const r = await req("/api/projects/init", {method: "POST", body: {path}});
  if (r.ok && r.data && r.data.ok) {
    $("init-card").hidden = true;
    trapFocus($("init-card"));
    pendingInitPath = "";
    if (lockedId) clearLock(true);
    suppressFollowOnce = true;
    await boot();
  } else {
    showToast("初始化失败，请检查目录权限后重试");
  }
}
function renderPopSync() {
  const label = $("pop-sync");
  if (!label) return;
  label.textContent = lockedId
    ? "已锁定「" + (state.project || "") + "」"
    : "副屏默认跟随当前项目，切换时可在浏览器单独锁定。";
}
function openScreenPop() {
  if (!desktopUI || !runtime) return;
  const pill = $("screen-pill").getBoundingClientRect();
  const pop = $("screen-pop");
  clearTimeout(popTimer);
  cancelAnimationFrame(popFrame);
  popOpen = true;
  pop.inert = false;
  pop.hidden = false;
  pop.style.left = Math.max(8, Math.min(window.innerWidth - 272, pill.right - 264)) + "px";
  pop.style.top = Math.round(pill.bottom + 8) + "px";
  $("pop-desc").textContent = "仅限本机访问，与桌面指挥台实时同步。当前在线副屏：" +
    Number(runtime.web_clients || 0) + " 个";
  $("pop-copy").textContent = "复制地址";
  renderPopSync();
  popFrame = requestAnimationFrame(() => { if (popOpen) pop.classList.add("show"); });
}
function closeScreenPop() {
  const pop = $("screen-pop");
  const returnFocus = pop.contains(document.activeElement);
  popOpen = false;
  cancelAnimationFrame(popFrame);
  pop.classList.remove("show");
  pop.inert = true;
  clearTimeout(popTimer);
  popTimer = setTimeout(() => { pop.hidden = true; }, reduced ? 120 : 130);
  if (returnFocus) focusButton("screen-pill");
}
async function copyAddress() {
  let url = runtime ? runtime.url : location.href;
  const fromDesk = await callDesk("copy_url");
  if (fromDesk) url = fromDesk;
  await copyText(url || location.href);
  const btn = $("pop-copy");
  btn.textContent = "已复制 ✓";
  setTimeout(() => { btn.textContent = "复制地址"; }, 1500);
}
const LOGIN_TOOLS = new Set(["claude", "codex", "agy"]);
const INSTALL_PHASE = {
  "准备环境":"正在准备环境…", "下载安装包":"正在下载安装包…",
  "写入命令路径":"正在写入命令路径…", "复检可用性":"正在复检可用性…"
};
const INSTALL_HELLO = {
  claude:"总指挥报到，星图已同步，直接说你的需求。",
  gemini:"灵感冒出来了——随时可以开两版方案给你挑。",
  chatgpt:"工坊点火完毕，把派活单交给我吧。",
  deepseek:"后备甲板就绪，随叫随到。"
};
const INSTALL_PAGE = "已打开下载页，装好后点「重新检测」";
const INSTALL_FAILED = "已保留完整输出，点开日志看具体报错。";
function updateCloseCopy() {
  $("close-desc").textContent = "收进系统托盘后，本地服务（127.0.0.1:" + (runtime.port || 8765) +
    "）、任务通知与当前 Claude 会话都会保持运行。后台已派出的 agent 无论选哪项都不会中断。";
}
function showCloseDialog() {
  if (!runtime) return;
  $("close-remember").checked = false;
  updateCloseCopy();
  $("close-dialog").hidden = false;
  trapFocus($("close-dialog"));
  focusButton("close-tray");
}
function chooseClose(choice) {
  const remember = !!$("close-remember").checked;
  $("close-dialog").hidden = true;
  trapFocus($("close-dialog"));
  callDesk("close_choice", choice, remember);
}
function askQuit(n, sessions) {
  const count = Math.max(0, parseInt(n, 10) || 0);
  const live = sessions ?? Object.values(commander.summary?.sessions || {}).filter(session => session.alive).length;
  $("quit-tray").hidden = !live;
  $("quit-desc").textContent = live && count
    ? "当前有 " + count + " 项后台任务在跑，且 " + live + " 个项目里还有活跃的 Claude 会话。退出后，后台派出的 agent 会继续完成，内置 Claude 会话会优雅结束（下次可用「继续上次对话」接上）。"
    : live ? "当前有 " + live + " 个活跃的 Claude 会话，退出后将优雅结束。对话记录已由 Claude Code 保存，下次可继续。"
    : count > 0
    ? "还有 " + count + " 个任务在跑。退出 orch 不会停止它们，它们会照常跑完并写回执。"
    : "退出 orch 后，网页副屏与任务通知会停止。";
  $("quit-dialog").hidden = false;
  trapFocus($("quit-dialog"));
  focusButton("quit-yes");
}

