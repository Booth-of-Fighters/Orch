"use strict";
function renderFirstRun() {
  $("first-run").hidden = !state.projectId || state.runs.length > 0;
  if (selftestProject === state.projectId && state.runs.some(run => run.agent === "selftest")) {
    selftestProject = "";
  }
  const btn = $("first-run-selftest");
  btn.disabled = !!selftestProject && selftestProject === state.projectId;
  btn.textContent = btn.disabled ? "正在启动试音…" : "跑一次连通试音";
}
async function startSelftest() {
  const project = state.projectId;
  if (!project || $("first-run").hidden || selftestProject === project) return;
  selftestProject = project;
  renderFirstRun();
  try {
    const {ok, data} = await req("/api/selftest", {method:"POST", body:{project}});
    if (!ok || !data?.ok || typeof data.id !== "string" || !data.id) throw new Error("selftest");
    await poll(true);
  } catch (e) {
    if (selftestProject === project) selftestProject = "";
    if (state.projectId === project && !$("first-run").hidden) {
      renderFirstRun();
      showToast("启动试音失败，请重试");
    }
  }
}
const installPending = new Set(), downloadOpened = new Set();
let installTools = [], installs = {}, doctorAgents = [], installSignature = "", installEpoch = 0;
let doctorRequest = null, installTimer = 0, readyTimer = 0, doctorMissing = null;

function installStatus(tool) {
  return installs[tool.id] || tool.install;
}
function installing(status) {
  return status?.state === "queued" || status?.state === "running";
}
function installElapsed(status) {
  const start = parseTime(status?.started);
  const end = parseTime(status?.ended) || Date.now();
  const seconds = start ? Math.max(0, Math.floor((end - start) / 1000)) : 0;
  return pad2(Math.floor(seconds / 60)) + ":" + pad2(seconds % 60);
}
function installError(text) {
  if (/eacces|access is denied|elevation|0x800704c7|cancel(?:l)?ed|权限|拒绝访问/i.test(text)) {
    return "系统取消了权限确认，如需继续请重新点击「安装」";
  }
  if (/econn|enotfound|etimedout|network|proxy|connect|下载失败|网络|代理/i.test(text)) {
    return "无法连接下载源，请检查网络或代理设置后重试";
  }
  return "";
}
function setExpanded(panel, trigger, open) {
  panel.toggleAttribute("data-collapsed", !open);
  panel.inert = !open;
  trigger.setAttribute("aria-expanded", String(open));
}
function setDoctorDetail(open) {
  const btn = $("doctor-more");
  setExpanded($("doctor-detail"), btn, open);
  btn.textContent = open ? "收起详情" : "展开详情";
}
function hideInstallCenter() {
  clearTimeout(readyTimer);
  readyTimer = 0;
  const bar = $("doctor-bar");
  if (bar.contains(document.activeElement)) $("more-toggle").focus();
  bar.hidden = true;
  setDoctorDetail(false);
}
function openInstallCenter(kind) {
  doctorDismissed = false;
  $("doctor-bar").hidden = false;
  setDoctorDetail(true);
  renderInstallCenter();
  if (kind) {
    const row = [...$("doctor-tools").querySelectorAll(".d-row")].find(el => el.dataset.tool === kind);
    if (row) { row.scrollIntoView({block:"nearest"}); row.focus({preventScroll:true}); }
  }
}
function renderInstallCenter() {
  const missing = installTools.filter(tool => !tool.ok);
  const scriptMissing = missing.filter(tool => tool.can_install && tool.mode === "script");
  const checkingInstall = installPending.size > 0 || installTools.some(tool => installing(installStatus(tool)));
  const all = $("doctor-all");
  const single = missing.length === 1 ? missing[0] : null;
  all.hidden = missing.length < 1;
  all.textContent = single ? "安装 " + single.label : "全部安装";
  if (single) all.dataset.tool = single.id;
  else delete all.dataset.tool;
  all.disabled = installPending.size > 0 || (single
    ? installing(installStatus(single)) || !single.can_install
    : !scriptMissing.some(tool => !installing(installStatus(tool))));
  const summary = !installTools.length ? "未能读取工具状态，请重新检测。" : missing.length
    ? "已就绪 " + (installTools.length - missing.length) + "/" + installTools.length + " 项 · 缺少 " +
      missing.map(tool => tool.label).join("、") + "，点右侧直接安装"
    : "全部 " + installTools.length + " 项工具已就绪，随时可以开工";
  if ($("doctor-text").textContent !== summary) $("doctor-text").textContent = summary;
  const extra = [...new Set(doctorAgents.filter(agent => !agent.ok && !agent.install_kind)
    .map(agent => agent.missing || agent.name))];
  const sig = JSON.stringify([installTools, installs, [...installPending], [...downloadOpened], extra]);
  const box = $("doctor-tools");
  if (sig !== installSignature) {
    const focused = box.contains(document.activeElement) ? document.activeElement.closest(".d-row")?.dataset.tool : null;
    const scroll = box.scrollTop;
    installSignature = sig;
    box.innerHTML = [["base","基础环境"],["agent","AI 成员"]].map(([group, label]) =>
      '<h3>' + label + '</h3><ul class="doctor-guide">' + installTools.filter(tool => tool.group === group).map(tool => {
        const status = installStatus(tool);
        const busy = installPending.has(tool.id) || installing(status);
        const login = tool.ok && LOGIN_TOOLS.has(tool.id);
        const action = busy ? "安装中…" : login ? "去登录" : tool.ok ? "已就绪"
          : tool.mode === "page" ? "打开下载页" : status?.state === "failed" ? "重试安装" : "安装";
        const disabled = busy || (!login && (tool.ok || !tool.can_install));
        const done = !busy && status?.state === "done";
        const phase = done ? "安装完成" : INSTALL_PHASE[status?.stage] || (busy ? INSTALL_PHASE["准备环境"] : status?.stage);
        const log = Array.isArray(status?.log_tail) ? stripAnsi(status.log_tail.slice(-3).join("\n")) : "";
        const failure = status?.state === "failed" ? installError(log) || INSTALL_FAILED : "";
        const needsNode = !tool.ok && !busy && tool.depends_on?.includes("node") && missing.some(item => item.id === "node");
        return '<li class="d-row" tabindex="-1" data-tool="' + esc(tool.id) + '"><span class="doctor-role">' +
          '<span class="install-dot" aria-hidden="true"' + (tool.ok ? " data-ok" : busy ? " data-busy" : "") + '></span>' +
          esc(tool.label) + '</span><span class="install-version">' + esc(tool.version || "—") + '</span>' +
          '<button type="button" data-install-action="' + (login ? "login" : "install") + '"' + (disabled ? " disabled" : "") + '>' + action + '</button>' +
          (needsNode ? '<p class="install-dependency">安装 ' + esc(tool.label) + ' 需要 Node.js，将自动按顺序一并安装。</p>' : "") +
          (downloadOpened.has(tool.id) && !tool.ok ? '<p class="install-progress">' + INSTALL_PAGE + '</p>' : "") +
          (busy || status ? '<div class="install-progress">' + esc(failure ? "安装未完成" : phase || "") +
            (failure ? ' · ' + esc(failure) : "") + ' · <span class="install-elapsed">' + installElapsed(status) + '</span>' +
            (log ? '<pre class="install-log">' + esc(log) + '</pre>' : "") + '</div>' : "") + '</li>';
      }).join("") + '</ul>').join("") + (extra.length ? '<p>其他项目命令未找到：' + esc(extra.join("、")) + '</p>' : "");
    box.scrollTop = scroll;
    if (focused && !$("doctor-detail").inert) {
      const row = [...box.querySelectorAll(".d-row")].find(el => el.dataset.tool === focused);
      (row?.querySelector("button:enabled") || row)?.focus({preventScroll:true});
    }
  }
  if (missing.length || !installTools.length || checkingInstall) { clearTimeout(readyTimer); readyTimer = 0; }
  else if (!$("doctor-bar").hidden && !readyTimer) {
    readyTimer = setTimeout(() => { doctorDismissed = true; hideInstallCenter(); }, 3000);
  }
}
function tickInstallCenter() {
  for (const time of $("doctor-tools").querySelectorAll(".install-elapsed")) {
    const tool = installTools.find(item => item.id === time.closest(".d-row").dataset.tool);
    const elapsed = installElapsed(installStatus(tool));
    if (time.textContent !== elapsed) time.textContent = elapsed;
  }
}
function loadDoctor(fresh = false) {
  const project = state.projectId, epoch = installEpoch;
  if (!project || !$("welcome").hidden || !$("state-card").hidden) return Promise.resolve(null);
  if (!fresh && doctorRequest?.project === project && doctorRequest.epoch === epoch) return doctorRequest.promise;
  clearTimeout(installTimer);
  const started = doctorAt = Date.now(), query = "?project=" + encodeURIComponent(project);
  const request = {project, epoch};
  doctorRequest = request;
  request.promise = Promise.allSettled([req("/api/install" + query), req("/api/doctor" + query)])
    .then(([installResult, doctorResult]) => {
      if (doctorRequest !== request || state.projectId !== project || !$("welcome").hidden || !$("state-card").hidden) return null;
      const report = installResult.value?.data, doctor = doctorResult.value?.data;
      if (Array.isArray(doctor?.agents)) doctorAgents = doctor.agents;
      if (Array.isArray(report?.tools)) {
        installTools = report.tools;
        installs = report.installs || {};
        const missing = installTools.filter(tool => !tool.ok).length;
        const installingNow = Object.values(installs).some(installing) || installTools.some(tool => installing(tool.install));
        const recovered = doctorMissing !== null && doctorMissing > 0 && missing === 0;
        doctorMissing = missing;
        for (const tool of installTools) if (tool.ok) downloadOpened.delete(tool.id);
        if (!doctorDismissed && (missing > 0 || installingNow || recovered)) $("doctor-bar").hidden = false;
      }
      renderInstallCenter();
      renderCharacters(false);
      return Array.isArray(report?.tools) ? installTools.filter(tool => !tool.ok).length : null;
    }).finally(() => {
      if (doctorRequest !== request) return;
      doctorRequest = null;
      if (Object.values(installs).some(installing) || installTools.some(tool => installing(tool.install))) {
        installTimer = setTimeout(loadDoctor, Math.max(0, 1500 - (Date.now() - started)));
      }
    });
  return request.promise;
}
async function requestInstall(kind) {
  const tool = installTools.find(item => item.id === kind);
  if (installPending.has("all") || installPending.has(kind) ||
      (kind !== "all" && (!tool?.can_install || tool.ok || installing(installStatus(tool))))) return;
  installPending.add(kind);
  renderInstallCenter();
  renderCharacters(false);
  try {
    const response = await req("/api/install", {method:"POST", body:{tool:kind}});
    const data = response.data;
    if (!response.ok || !data?.ok) throw new Error(data?.error || "");
    if (data.mode === "page") {
      downloadOpened.add(kind);
      showToast(INSTALL_PAGE);
    } else {
      for (const queued of data.queue || []) {
        if (!installing(installs[queued])) installs[queued] = {state:"queued",stage:"准备环境"};
      }
    }
  } catch (e) {
    showToast(installError(e.message) || e.message || "安装未启动，请重试");
  } finally {
    installPending.delete(kind);
    ++installEpoch;
    renderInstallCenter();
    renderCharacters(false);
    loadDoctor();
  }
}
