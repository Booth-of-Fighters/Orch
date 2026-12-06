"use strict";
function setCommanderWidth(value) {
  commander.width = clamp(Math.round(Number(value) || 420), 360, 640);
  document.documentElement.style.setProperty("--commander-width", commander.width + "px");
  $("commander-resize").setAttribute("aria-valuenow", String(commander.width));
}

let settingsWrite = Promise.resolve(), settingsRevision = 0;
let themeTransition = null, themeChoice = "twilight";

function cssValue(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
function terminalTheme() {
  const theme = {background:cssValue("--reading-bg"),cursorAccent:cssValue("--reading-bg")};
  const colors = {
    foreground:"fg", cursor:"cursor", selectionBackground:"select", black:"black", red:"red",
    green:"green", yellow:"yellow", blue:"blue", magenta:"magenta", cyan:"cyan", white:"fg"
  };
  for (const [key, value] of Object.entries(colors)) theme[key] = cssValue("--term-" + value);
  return theme;
}
function setTheme(next, origin) {
  if (!["twilight","lumen"].includes(next)) return;
  themeChoice = next;
  const root = document.documentElement;
  themeTransition?.skipTransition();
  themeTransition = null;
  if (root.dataset.theme === next) return;
  const applyTheme = () => {
    if (themeChoice !== next) return;
    root.dataset.theme = next;
    const button = $("theme-toggle");
    button.textContent = next === "lumen" ? "☾" : "☼";
    button.title = next === "lumen" ? "切换至暮色星穹（暗色）" : "切换至晨曦星穹（亮色）";
    button.setAttribute("aria-label", button.title);
    if (commander.term) commander.term.options.theme = terminalTheme();
    starfield.recolor();
  };
  if (!origin || document.hidden) { applyTheme(); return; }
  if (!reduced && document.startViewTransition) {
    const transition = document.startViewTransition(applyTheme);
    themeTransition = transition;
    transition.ready.then(() => {
      const {x,y} = origin;
      const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
      root.animate({clipPath:["circle(0px at " + x + "px " + y + "px)",
        "circle(" + radius + "px at " + x + "px " + y + "px)"]},
        {duration:420,easing:"cubic-bezier(.22,1,.36,1)",pseudoElement:"::view-transition-new(root)"});
    }).catch(() => {});
    transition.finished.then(() => { if (themeTransition === transition) themeTransition = null; }, () => {});
    return;
  }
  document.querySelector(".theme-snapshot")?.remove();
  const previous = document.createElement("div");
  previous.className = "theme-snapshot";
  previous.setAttribute("aria-hidden", "true");
  previous.style.background = getComputedStyle(document.querySelector(".ambient")).backgroundImage;
  $("starfield").after(previous);
  applyTheme();
  const duration = reduced ? 150 : 240;
  animateUI(previous, [{opacity:1},{opacity:0}], duration, "--ease-out").finished.then(() => previous.remove(), () => previous.remove());
  animateUI($("stage"), [{opacity:.72},{opacity:1}], duration, "--ease-out");
}
function toggleTheme(event) {
  const next = themeChoice === "twilight" ? "lumen" : "twilight";
  const rect = event.currentTarget.getBoundingClientRect();
  const origin = event.detail ? {x:event.clientX,y:event.clientY} : {x:rect.left + rect.width/2,y:rect.top + rect.height/2};
  setTheme(next, origin);
  saveCommanderSettings({theme:next}).catch(() => {
    if (themeChoice === next) setTheme(commander.settings.theme, origin);
    showToast("保存设置失败，请重试");
  });
}
function applyVram(mode) {
  const saver = mode === "saver";
  if (saver) document.documentElement.dataset.vram = "saver";
  else delete document.documentElement.dataset.vram;
  starfield.setSaver(saver);
}
async function readCommanderSettings() {
  const revision = settingsRevision;
  await settingsWrite;
  const response = await req("/api/settings");
  if (!response.ok || !response.data) throw new Error("settings");
  if (revision !== settingsRevision) return commander.settings;
  commander.settings = {...commanderDefaultSettings, ...response.data};
  setCommanderWidth(commander.settings.console_width);
  setTheme(commander.settings.theme);
  starfield.setMode(commander.settings.starfield);
  applyVram(commander.settings.vram);
  return commander.settings;
}

function saveCommanderSettings(changes) {
  if (!Object.keys(changes).length) return Promise.resolve();
  ++settingsRevision;
  const write = settingsWrite.then(async () => {
    const response = await req("/api/settings", {method:"POST", body:changes});
    if (!response.ok) throw new Error("settings");
    Object.assign(commander.settings, changes);
  });
  settingsWrite = write.catch(() => {});
  return write;
}

async function openSettings() {
  closeMore(false);
  const dialog = $("settings-dialog"), form = $("settings-form");
  $("settings-error").hidden = true;
  try {
    const settings = await readCommanderSettings();
    for (const key of Object.keys(commanderDefaultSettings)) {
      const field = form.elements.namedItem(key);
      if (field.type === "checkbox") field.checked = settings[key];
      else field.value = settings[key];
    }
    $("auto-model-off").toggleAttribute("data-collapsed", settings.auto_model);
    $("auto-model-off").inert = settings.auto_model;
    $("settings-width").value = commander.width + " px";
    if (typeof showSettingsPage === "function") showSettingsPage("general");
    if (!dialog.open) dialog.showModal();
  } catch (e) {
    showToast("读取设置失败，请重试");
    $("more-toggle").focus();
  }
}

async function submitSettings(event) {
  event.preventDefault();
  const save = $("settings-save"), form = $("settings-form");
  if (save.disabled) return;
  const changes = {};
  for (const key of Object.keys(commanderDefaultSettings)) {
    const field = form.elements.namedItem(key);
    const value = field.type === "checkbox" ? field.checked : field.type === "range" ? Number(field.value) : field.value;
    if (value !== commander.settings[key]) changes[key] = value;
  }
  save.disabled = true;
  $("settings-error").hidden = true;
  try {
    await saveCommanderSettings(changes);
    if ("console_width" in changes) setCommanderWidth(changes.console_width);
    $("settings-dialog").close();
    if ("theme" in changes) {
      const button = $("theme-toggle").getBoundingClientRect();
      setTheme(changes.theme, {x:button.x + button.width / 2, y:button.y + button.height / 2});
    }
    if ("starfield" in changes) starfield.setMode(changes.starfield);
    if ("vram" in changes) applyVram(changes.vram);
    if ("auto_model" in changes) showToast(changes.auto_model
      ? "已开启自动选模型，后续派活将按任务大小省流分配"
      : "已关闭自动选模型，恢复使用各角色默认模型");
  } catch (e) {
    $("settings-error").textContent = "保存设置失败，请重试。";
    $("settings-error").hidden = false;
  } finally {
    save.disabled = false;
  }
}

function saveCommanderWidth() {
  const width = commander.width;
  commander.widthSave = commander.widthSave.then(async () => {
    if (width === commander.width && width !== commander.settings.console_width) {
      await saveCommanderSettings({console_width:width});
    }
  }).catch(() => {
    if (commander.width === width) setCommanderWidth(commander.settings.console_width);
    showToast("保存指挥席宽度失败，请重试");
  });
}

