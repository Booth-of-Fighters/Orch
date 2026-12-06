"use strict";
/* ── 成员与分工（规范 §8 §9） ───────────────── */
const ROLE_POSITIONS = [
  {key:"commander", label:"总指挥"},
  {key:"deputy", label:"副指挥", empty:"不设"},
  {key:"primary", label:"执行·优先"},
  {key:"fallback", label:"执行·后备"},
  {key:"reviewer", label:"审查"}
];
const ROLE_LABEL = Object.fromEntries(ROLE_POSITIONS.map(pos => [pos.key, pos.label]));
const ROLE_PERSON = {claude:"claude", gemini:"gemini", chatgpt:"codex", deepseek:"deepseek"};

let rolesData = null, rolesProjectId = null, rolesLoading = null, rolePop = null;
let modelSettings = null;

function rolePerson(bay) {
  return ROLE_PERSON[bay.key] || (CHARACTERS[bay.key] && CHARACTERS[bay.key].agents[0]) || bay.key;
}
function rolePositionOf(roles, person) {
  if (!roles || !person) return "";
  const hit = ROLE_POSITIONS.find(pos => roles[pos.key] === person);
  return hit ? hit.key : "";
}
function roleAgentLabel(name) {
  if (!name) return "不设";
  const live = (state.agents || []).find(item => item.key === name);
  const saved = (rolesData && rolesData.agents || []).find(item => item.name === name);
  return (live && (live.label || live.key)) || (saved && (saved.label || saved.name)) || name;
}
function roleFeedback(text) {
  const box = $("roles-feedback");
  box.textContent = text || "";
  box.hidden = !text;
}

/* ── 立绘名牌和流转图中心节点 ───────────────── */
function renderRoles() {
  const roles = state.roles;
  if (!roles) return;
  for (const bay of bays) {
    const tag = bay.el.querySelector(".char-role");
    if (!tag) continue;
    const position = rolePositionOf(roles, rolePerson(bay));
    const text = position ? ROLE_LABEL[position] : "成员";
    if (tag.textContent !== text) tag.textContent = text;
    tag.dataset.position = position;
    tag.setAttribute("aria-label", "职位 " + text + "，点击改派");
  }
}

function bindRoleTags() {
  for (const bay of bays) {
    const tag = bay.el.querySelector(".char-role");
    if (!tag || tag.dataset.bound) continue;
    tag.dataset.bound = "1";
    tag.addEventListener("click", event => {
      event.stopPropagation();
      openRolePopover(tag, bay);
    });
  }
}

/* ── 设置弹窗的分页 ─────────────────────────── */
function showSettingsPage(page, focusTab) {
  const general = page !== "roles";
  const form = $("settings-form"), rolesPage = $("settings-page-roles");
  const tabGeneral = $("settings-tab-general"), tabRoles = $("settings-tab-roles");
  form.hidden = !general;
  rolesPage.hidden = general;
  for (const [tab, on] of [[tabGeneral, general], [tabRoles, !general]]) {
    tab.classList.toggle("on", on);
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
  }
  $("settings-dialog").setAttribute("aria-labelledby", general ? "settings-tab-general" : "settings-tab-roles");
  $("settings-dialog").scrollTop = 0;
  if (!general && modelSettings?.project !== state.projectId) void loadModelSettings();
  if (focusTab) (general ? tabGeneral : tabRoles).focus();
}
function bindSettingsTabs() {
  const general = $("settings-tab-general"), rolesTab = $("settings-tab-roles");
  const pick = page => {
    showSettingsPage(page);
    if (page === "roles") loadRolesPage();
  };
  general.addEventListener("click", () => pick("general"));
  rolesTab.addEventListener("click", () => pick("roles"));
  for (const tab of [general, rolesTab]) {
    tab.addEventListener("keydown", event => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const page = tab === general ? "roles" : "general";
      showSettingsPage(page, true);
      if (page === "roles") loadRolesPage();
    });
  }
}

/* ── 对话默认模型 ───────────────────────────── */
function modelSettingsFeedback(text, error = false) {
  const feedback = $("roles-model-feedback");
  feedback.textContent = text;
  feedback.hidden = !text;
  feedback.classList.toggle("roles-feedback", error);
}

function updateModelSave(settings) {
  $("roles-model-save").disabled = settings.saving || !settings.fields.some(({input, saved}) =>
    saved !== undefined && input.value.trim() !== saved);
}

async function loadModelSettings() {
  const project = state.projectId;
  const settings = {project, fields:[], saving:false};
  modelSettings = settings;
  const harness = window.orchHarness;
  const rows = $("roles-model-rows"), retry = $("roles-model-retry");
  rows.replaceChildren();
  retry.hidden = true;
  for (const [cli, name] of Object.entries(harness.cliNames)) {
    const row = document.createElement("label");
    row.className = "roles-row";
    const caption = document.createElement("span");
    caption.textContent = name;
    const input = document.createElement("input");
    const suggestions = document.createElement("datalist");
    suggestions.id = "roles-models-" + cli;
    input.setAttribute("list", suggestions.id);
    input.setAttribute("aria-describedby", "roles-models-hint");
    input.placeholder = "跟随 CLI 自带默认";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.disabled = true;
    input.oninput = () => updateModelSave(settings);
    row.append(caption, input, suggestions);
    rows.append(row);
    settings.fields.push({cli, name, input, suggestions});
  }
  updateModelSave(settings);
  if (!harness.desktop || !project) {
    modelSettingsFeedback(harness.desktop ? "打开一个项目后即可读取对话默认模型。" : "请在桌面版设置对话默认模型。");
    return;
  }
  modelSettingsFeedback("正在读取对话默认模型…");
  rows.setAttribute("aria-busy", "true");
  try {
    const sessions = await window.orchHost.call("harness.list", {project});
    if (!Array.isArray(sessions)) throw new Error(sessions?.message || "无法读取对话成员");
    const results = await Promise.allSettled(settings.fields.map(async field => {
      const member = sessions.find(row => row.cli === field.cli);
      if (!member) return;
      const info = await window.orchHost.call("harness.models", {project, agent:member.agent});
      if (!Array.isArray(info?.options)) throw new Error(info?.message || "无法读取模型清单");
      field.saved = info.default ?? "";
      field.input.value = field.saved;
      for (const {id, label} of info.options) field.suggestions.append(new Option(label, id));
      field.input.disabled = false;
    }));
    if (modelSettings !== settings) return;
    const failed = results.some(result => result.status === "rejected");
    const missing = settings.fields.filter(field => field.saved === undefined).map(field => field.name);
    modelSettingsFeedback(missing.length ? "无法读取 " + missing.join("、") + " 的默认模型。" +
      (failed ? "请重试。" : "请打开配置了对应成员的项目。") : "", failed);
    retry.hidden = !failed;
  } catch (error) {
    if (modelSettings !== settings) return;
    const message = String(error?.message || "无法读取默认模型").trim().replace(/[。.!！?？]+$/, "");
    modelSettingsFeedback(message.includes("请重试") ? `${message}。` : `${message}，请点「重试」。`, true);
    retry.hidden = false;
  } finally {
    if (modelSettings === settings) rows.removeAttribute("aria-busy");
  }
}

async function saveModelSettings(event) {
  event.preventDefault();
  const settings = modelSettings;
  if (!settings || $("roles-model-save").disabled) return;
  const harness = window.orchHarness;
  const changes = settings.fields
    .filter(({input, saved}) => saved !== undefined && input.value.trim() !== saved)
    .map(field => ({field, model:field.input.value.trim() || null}));
  for (const {field, model} of changes) {
    const error = harness.modelNameError(model);
    if (error) {
      modelSettingsFeedback(field.name + " · " + error, true);
      field.input.focus();
      return;
    }
  }
  settings.saving = true;
  updateModelSave(settings);
  for (const {input} of settings.fields) input.disabled = true;
  $("roles-model-retry").disabled = true;
  modelSettingsFeedback("正在保存对话默认模型…");
  const results = await Promise.allSettled(changes.map(async ({field, model}) => {
    await harness.saveDefaultModel(field.cli, model);
    field.saved = model ?? "";
    field.input.value = field.saved;
  }));
  if (modelSettings !== settings) return;
  settings.saving = false;
  for (const field of settings.fields) field.input.disabled = field.saved === undefined;
  $("roles-model-retry").disabled = false;
  updateModelSave(settings);
  const errors = results.flatMap((result, i) => result.status === "rejected"
    ? [changes[i].field.name + " · " + (result.reason?.message || "保存失败，请重试")] : []);
  modelSettingsFeedback(errors.length ? errors.join("；") : "已保存对话默认模型。", !!errors.length);
}

/* ── 设置里的「成员与分工」 ─────────────────── */
function rolesRequest(body) {
  return req("/api/roles", {method:"POST", body});
}
function readRoleForm() {
  const roles = {};
  for (const field of $("roles-rows").querySelectorAll("select[data-role]")) roles[field.dataset.role] = field.value;
  return roles;
}
function roleFormError(roles) {
  if (!roles.commander) return "总指挥不能为空";
  if (!roles.primary) return "执行·优先不能为空";
  return "";
}

function renderRoleRows() {
  if (!rolesData) return;
  const rows = $("roles-rows");
  rows.innerHTML = "";
  const agents = rolesData.agents || [];
  const installed = agents.filter(agent => agent.installed !== false);
  const pool = installed.length ? installed : agents;
  for (const position of ROLE_POSITIONS) {
    const row = document.createElement("label");
    row.className = "roles-row";
    const caption = document.createElement("span");
    caption.textContent = position.label;
    const select = document.createElement("select");
    select.dataset.role = position.key;
    select.setAttribute("aria-label", position.label);
    if (position.key === "deputy") select.append(new Option("不设", ""));
    const current = (rolesData.roles || {})[position.key] || "";
    const choices = pool.slice();
    if (current && !choices.some(agent => agent.name === current)) {
      choices.push(agents.find(agent => agent.name === current) ||
                   {name:current, label:current + "（未安装）", installed:false});
    }
    for (const agent of choices) {
      const option = new Option(agent.label || agent.name, agent.name);
      if (agent.installed === false) option.textContent += "（未安装）";
      select.append(option);
    }
    if (!current && position.key !== "deputy") select.append(new Option("（未配置）", ""));
    select.value = current;
    row.append(caption, select);
    rows.append(row);
  }
}

function loadRolesPage(force) {
  if (!force && rolesData && rolesProjectId === state.projectId) {
    renderRoleRows();
    return Promise.resolve(rolesData);
  }
  if (rolesLoading) return rolesLoading;
  const rows = $("roles-rows"), apply = $("roles-apply");
  rows.setAttribute("aria-busy", "true");
  rows.innerHTML = '<p class="roles-desc">正在读取分工…</p>';
  roleFeedback("");
  apply.disabled = true;
  rolesLoading = req("/api/roles" + (state.projectId ? "?project=" + encodeURIComponent(state.projectId) : ""))
    .then(response => {
      if (!response.ok || !response.data || !response.data.roles) {
        throw new Error((response.data && (response.data.detail || response.data.error)) || "读取分工失败，请重试");
      }
      rolesData = response.data;
      rolesProjectId = state.projectId;
      $("roles-sync-lanes").checked = response.data.lanes_follow_roles !== false;
      renderRoleRows();
      return rolesData;
    })
    .catch(error => {
      rows.innerHTML = "";
      roleFeedback(error.message || "读取分工失败，请重试");
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "roles-retry";
      retry.textContent = "重试";
      retry.onclick = () => loadRolesPage(true);
      rows.append(retry);
      return null;
    })
    .finally(() => {
      rolesLoading = null;
      rows.setAttribute("aria-busy", "false");
      apply.disabled = !rolesData;
    });
  return rolesLoading;
}

async function applyRoles() {
  if (!rolesData) return;
  const apply = $("roles-apply");
  if (apply.disabled || apply.getAttribute("aria-busy") === "true") return;
  const roles = readRoleForm();
  const problem = roleFormError(roles);
  if (problem) { roleFeedback(problem); return; }
  const sync = $("roles-sync-lanes").checked;
  const before = Object.assign({}, rolesData.roles);
  apply.setAttribute("aria-busy", "true");
  apply.disabled = true;
  roleFeedback("");
  try {
    const response = await rolesRequest({project:state.projectId || undefined, roles, sync_lanes:sync});
    if (!response.ok || !response.data || !response.data.ok) {
      throw new Error((response.data && (response.data.error || response.data.detail)) || "保存分工失败，请重试");
    }
    rolesData.roles = roles;
    rolesData.lanes_follow_roles = sync;
    $("settings-dialog").close();
    showToast(before.commander !== roles.commander
      ? "分工已更新：" + roleAgentLabel(roles.commander) + " 担任总指挥"
      : "分工已更新（当前总指挥：" + roleAgentLabel(roles.commander) + "）");
    await poll(true);
  } catch (error) {
    roleFeedback(error.message || "保存分工失败，请重试");
  } finally {
    apply.removeAttribute("aria-busy");
    apply.disabled = false;
  }
}

/* ── 就地改派的小浮层 ───────────────────────── */
function closeRolePopover(restoreFocus) {
  if (!rolePop) return;
  const {el, anchor, previousFocus, outside, resize, onKey} = rolePop;
  rolePop = null;
  document.removeEventListener("mousedown", outside, true);
  window.removeEventListener("resize", resize);
  el.removeEventListener("keydown", onKey);
  for (const button of el.querySelectorAll("button")) button.disabled = true;
  const done = () => {
    el.remove();
    if (restoreFocus) (previousFocus || anchor).focus?.();
  };
  if (document.hidden) { done(); return; }
  const animation = animateUI(el, [
    {opacity:1, transform:"none"},
    {opacity:0, transform:"translateY(4px) scale(.98)"}
  ], 120, "--ease-in", 100);
  animation.finished.then(done, done);
}

function placeRolePopover(el, anchor) {
  const rect = anchor.getBoundingClientRect();
  const width = el.offsetWidth, height = el.offsetHeight;
  let left = rect.right + 8;
  if (left + width > innerWidth - 12) left = rect.left - width - 8;
  left = clamp(left, 12, Math.max(12, innerWidth - width - 12));
  const top = clamp(rect.top + rect.height / 2 - height / 2, 12, Math.max(12, innerHeight - height - 12));
  el.style.left = left + "px";
  el.style.top = top + "px";
  el.style.transformOrigin = left > rect.left ? "left center" : "right center";
}

async function openRolePopover(anchor, bay) {
  closeRolePopover(false);
  const loaded = await loadRolesPage();
  if (!loaded) {
    showToast("读取分工失败，请确认指挥台仍在运行后重试");
    return;
  }
  const roles = Object.assign({}, rolesData.roles);
  const person = rolePerson(bay);
  const current = rolePositionOf(roles, person);
  let selected = current || "commander";
  const el = document.createElement("div");
  el.className = "role-pop";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "false");
  el.setAttribute("aria-label", "改派职位");
  el.innerHTML =
    '<h3>' + esc(roleAgentLabel(person)) + ' 的职位</h3>' +
    '<p class="role-pop-sub">' + (current ? "选一个新位置，将与原任成员互换。" : "选一个位置，原任成员将退回普通成员。") + '</p>' +
    '<ul class="role-pop-list">' +
    ROLE_POSITIONS.map(position => {
      const occupant = roles[position.key] || "";
      const note = position.key === current ? "当前" : occupant ? roleAgentLabel(occupant)
        : (position.key === "deputy" ? "不设" : "未配置");
      return '<li><button class="role-pop-option" type="button" data-position="' + position.key +
        '" aria-pressed="' + (position.key === selected) + '"><span>' + esc(position.label) +
        '</span><span class="role-pop-person">' + esc(note) + '</span></button></li>';
    }).join("") +
    '</ul><p class="role-pop-error" hidden></p>' +
    '<div class="role-pop-actions"><button type="button" data-role-cancel>取消</button>' +
    '<button type="button" class="btn-primary" data-role-confirm>确认改派</button></div>';
  document.body.append(el);

  const error = el.querySelector(".role-pop-error");
  const confirm = el.querySelector("[data-role-confirm]");
  const cancel = el.querySelector("[data-role-cancel]");
  const pick = value => {
    selected = value;
    for (const option of el.querySelectorAll("[data-position]")) {
      option.setAttribute("aria-pressed", String(option.dataset.position === value));
    }
    confirm.disabled = value === current;
  };
  confirm.disabled = selected === current;
  const post = async () => {
    if (confirm.disabled) return;
    const displaced = roles[selected] || "";
    const next = Object.assign({}, roles);
    next[selected] = person;
    if (current && current !== selected) next[current] = displaced;
    const problem = roleFormError(next);
    if (problem) {
      error.textContent = problem + "；先让别人接替这个位置。";
      error.hidden = false;
      return;
    }
    error.hidden = true;
    confirm.disabled = cancel.disabled = true;
    confirm.setAttribute("aria-busy", "true");
    try {
      const response = await rolesRequest({project:state.projectId || undefined, roles:next,
                                           sync_lanes:rolesData.lanes_follow_roles !== false});
      if (!response.ok || !response.data || !response.data.ok) {
        throw new Error((response.data && (response.data.error || response.data.detail)) || "保存分工失败，请重试");
      }
      rolesData.roles = next;
      closeRolePopover(true);
      showToast(next.commander !== roles.commander
        ? "分工已更新：" + roleAgentLabel(next.commander) + " 担任总指挥"
        : "分工已更新：" + roleAgentLabel(person) + " 担任" + ROLE_LABEL[selected]);
      await poll(true);
    } catch (err) {
      error.textContent = err.message || "保存分工失败，请重试";
      error.hidden = false;
      confirm.disabled = cancel.disabled = false;
      confirm.removeAttribute("aria-busy");
    }
  };

  el.addEventListener("click", event => {
    const option = event.target.closest("[data-position]");
    if (option) { pick(option.dataset.position); return; }
    if (event.target.closest("[data-role-cancel]")) closeRolePopover(true);
    else if (event.target.closest("[data-role-confirm]")) post();
  });

  const outside = event => {
    if (rolePop && !el.contains(event.target) && !anchor.contains(event.target)) closeRolePopover(false);
  };
  const resize = () => closeRolePopover(false);
  const onKey = event => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeRolePopover(true);
      return;
    }
    if (event.key !== "Tab") return;
    const items = [...el.querySelectorAll("button:not(:disabled)")];
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  };
  rolePop = {el, anchor, previousFocus:document.activeElement, outside, resize, onKey};
  document.addEventListener("mousedown", outside, true);
  window.addEventListener("resize", resize);
  el.addEventListener("keydown", onKey);
  placeRolePopover(el, anchor);
  animateUI(el, [{opacity:0, transform:"translateY(4px) scale(.98)"}, {opacity:1, transform:"none"}],
            160, "--ease-out");
  (el.querySelector('[data-position="' + selected + '"]') || confirm).focus({preventScroll:true});
}

/* ── 启动 ───────────────────────────────────── */
function bootRoles() {
  bindRoleTags();
  bindSettingsTabs();
  $("roles-apply").addEventListener("click", applyRoles);
  $("roles-models").addEventListener("submit", saveModelSettings);
  $("roles-model-retry").onclick = loadModelSettings;
  $("settings-dialog").addEventListener("close", () => {
    modelSettings = null;
    $("roles-model-retry").disabled = false;
    $("roles-model-rows").removeAttribute("aria-busy");
  });
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bootRoles, {once:true});
else bootRoles();

$("roles-cancel").addEventListener("click", () => $("settings-dialog").close());
