"use strict";

const { app, BrowserWindow, clipboard, dialog, ipcMain, screen, shell } = require("electron");
const { existsSync, mkdirSync } = require("node:fs");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { Runtime } = require("./runtime");
const { openTerminal } = require("./terminal");
const { DesktopTray } = require("./tray");

app.commandLine.appendSwitch("disable-features",
  "CalculateNativeWinOcclusion,MediaSessionService,HardwareMediaKeyHandling,SpareRendererForSitePerProcess");

const smoke = process.argv.includes("--smoke");
const startInTray = process.argv.includes("--tray") && !smoke;
if (!app.isPackaged && process.env.ORCH_USER_DATA) {
  const profile = path.resolve(process.env.ORCH_USER_DATA);
  mkdirSync(profile, { recursive: true });
  app.setPath("userData", profile);
}

const TITLEBAR_HEIGHT = 44;
// Electron's Windows overlay uses three 45-DIP caption buttons and two 1-DIP gaps.
const WINDOWS_CAPTION_WIDTH = 3 * 45 + 2;
const windowsOverlay = process.platform === "win32";
const palettes = {
  twilight: { background: "#161630", foreground: "#E8E6F4" },
  lumen: { background: "#F9F8FD", foreground: "#231E3A" }
};
const acrylicSupported = process.platform === "win32" && Number(os.release().split(".")[2]) >= 22621;
const layoutCSS = `
  html {
    --wco-right: ${windowsOverlay ? WINDOWS_CAPTION_WIDTH : 0}px;
    --wco-right-limit: ${windowsOverlay ? "calc(var(--wco-right) + var(--space-2))" : "100vw"};
    --wco-height: ${windowsOverlay ? TITLEBAR_HEIGHT : 0}px;
    --wco-inset-top: max(var(--wco-height), env(titlebar-area-height, 0px));
  }
  html .drawer { top: var(--wco-inset-top); }
  html .dialog-layer { padding-top: max(var(--space-6), var(--wco-inset-top)); }
  html .dialog-layer .dialog-card { max-height: 100%; overflow: auto; }
  html dialog:is(.shatter-dialog, #history-dialog, #settings-dialog) {
    inset-block-start: var(--wco-inset-top);
    max-height: calc(100% - var(--wco-inset-top) - 2 * var(--space-4));
  }
  /* app-region 会继承：写在 .topbar 上，反光层也变成可拖，还会盖住按钮。 */
  html body .topbar-content { align-self: stretch; app-region: drag; }
  html body .topbar button, html body .topbar a, html body .topbar input, html body .topbar select { app-region: no-drag; }
`;
const runtime = new Runtime({ packaged: app.isPackaged, resourcesPath: process.resourcesPath });
const settings = { close_behavior: "ask", theme: "twilight", vram: "standard" };

let win;
let tray;
let connection;
let smokeTimer;
let quitting = false;
let quitCheck;
let quitPrompt;
let closePrompt;
let saveTimer;
let pendingSave;
let lastAppearance;
let lastVisibility;
let lastLoginSetting;
let restoreMaximized = false;
let showWhenLoaded = !startInTray && !smoke;

const profileFile = () => path.join(app.getPath("userData"), "window.json");
function brandPath() {
  if (!app.isPackaged) return path.join(__dirname, "..", "assets", "brand");
  const assets = path.join(process.resourcesPath, "assets", "brand");
  return existsSync(assets) ? assets : path.join(process.resourcesPath, "runtime", "_internal", "assets", "brand");
}

function dashboardUrl(url) {
  if (!connection || typeof url !== "string") return false;
  return url.split("#", 1)[0] === connection.url;
}

function httpUrl(value) {
  if (typeof value !== "string" || !/^https?:\/\//i.test(value)) return null;
  try {
    const url = new URL(value);
    return url.hostname && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

async function openExternal(value) {
  const url = httpUrl(value);
  if (!url) throw new Error("外部链接须使用 HTTP 或 HTTPS");
  return shell.openExternal(url);
}

// 只开这一种 claude:// 链接：按会话 id 续上一段对话。
async function openClaude(sessionId) {
  if (typeof sessionId !== "string" || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(sessionId)) {
    throw new Error("会话编号无效");
  }
  if (!app.getApplicationNameForProtocol("claude://")) throw new Error("这台电脑没有安装 Claude 应用");
  return shell.openExternal(`claude://resume?session=${sessionId}`);
}

function openLinkInBrowser(url) {
  if (httpUrl(url)) openExternal(url).catch(error => console.error(error.message));
}

function overlay(theme, vram) {
  const { background, foreground } = palettes[theme];
  return {
    color: acrylicSupported && vram !== "saver" ? "#00000000" : background,
    symbolColor: foreground,
    height: TITLEBAR_HEIGHT
  };
}

function overlayInsets(window, contents) {
  const { scaleFactor } = screen.getDisplayMatching(window.getBounds());
  const cssPixels = dips => Math.ceil(dips * scaleFactor) / scaleFactor / contents.getZoomFactor();
  return [cssPixels(WINDOWS_CAPTION_WIDTH), cssPixels(TITLEBAR_HEIGHT)];
}

function applyAppearance() {
  const { theme, vram } = settings;
  const appearance = `${theme}/${vram}`;
  if (appearance === lastAppearance) return;
  lastAppearance = appearance;
  if (process.platform !== "darwin") win.setTitleBarOverlay(overlay(theme, vram));
  const acrylic = acrylicSupported && vram !== "saver";
  if (acrylicSupported) win.setBackgroundMaterial(acrylic ? "acrylic" : "none");
  win.setBackgroundColor(acrylic ? "#00000000" : palettes[theme].background);
}

function updateSettings(next) {
  if (["ask", "tray", "quit"].includes(next.close_behavior)) settings.close_behavior = next.close_behavior;
  if (Object.hasOwn(palettes, next.theme)) settings.theme = next.theme;
  if (["standard", "saver"].includes(next.vram)) settings.vram = next.vram;
  applyAppearance();

  if (app.isPackaged && process.platform === "win32" && typeof next.autostart_tray === "boolean" &&
      next.autostart_tray !== lastLoginSetting) {
    app.setLoginItemSettings({
      openAtLogin: next.autostart_tray,
      path: process.execPath,
      args: ["--tray"],
      name: "Orch"
    });
    lastLoginSetting = next.autostart_tray;
  }
}

function windowBounds(saved) {
  const keys = ["x", "y", "width", "height"];
  const bounds = saved && keys.every(key => Number.isSafeInteger(saved[key])) ? saved : null;
  const work = (bounds ? screen.getDisplayMatching(bounds) : screen.getPrimaryDisplay()).workArea;
  const width = Math.min(work.width, Math.max(640, bounds?.width ?? 1440));
  const height = Math.min(work.height, Math.max(480, bounds?.height ?? 900));
  return {
    width, height,
    x: Math.max(work.x, Math.min(bounds?.x ?? work.x + Math.round((work.width - width) / 2),
      work.x + work.width - width)),
    y: Math.max(work.y, Math.min(bounds?.y ?? work.y + Math.round((work.height - height) / 2),
      work.y + work.height - height))
  };
}

async function saveWindow() {
  if (smoke || !win || win.isDestroyed()) return;
  const file = profileFile();
  const data = {
    ...win.getNormalBounds(), pinned: win.isAlwaysOnTop(), maximized: win.isMaximized() || restoreMaximized
  };
  // Serialize pending writes so a late resize write cannot replace the final geometry.
  const previous = pendingSave;
  pendingSave = (async () => {
    await previous;
    await fs.writeFile(`${file}.tmp`, JSON.stringify(data), "utf8");
    await fs.rename(`${file}.tmp`, file);
  })().catch(error => console.error("保存窗口位置失败", error.message));
  await pendingSave;
}

function queueSave() {
  if (quitting || smoke) return;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveWindow, 300);
}

function showWindow() {
  showWhenLoaded = true;
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  if (restoreMaximized) {
    restoreMaximized = false;
    win.maximize();
  }
  win.show();
  win.focus();
}

function updateVisibility() {
  if (!dashboardUrl(win.webContents.getURL())) return;
  const hidden = !win.isVisible() || win.isMinimized();
  if (hidden === lastVisibility) return;
  lastVisibility = hidden;
  win.webContents.executeJavaScript(
    `window.orchDesk && orchDesk.windowHidden(${hidden})`
  ).catch(() => {});
}

function setPinned(pinned) {
  win.setAlwaysOnTop(pinned);
  tray?.updateMenu();
  queueSave();
  return win.isAlwaysOnTop();
}

function within(promise, milliseconds, fallback) {
  let timeout;
  return Promise.race([
    promise,
    new Promise(resolve => { timeout = setTimeout(resolve, milliseconds, fallback); })
  ]).finally(() => clearTimeout(timeout));
}

async function showPageDialog(method, args) {
  if (!dashboardUrl(win.webContents.getURL())) return false;
  const deadline = Date.now() + 4_000;
  const script = `(() => {
    if (Date.now() >= ${deadline} || typeof window.orchDesk?.${method} !== "function") return false;
    const result = window.orchDesk.${method}(...${JSON.stringify(args)});
    const dialog = document.getElementById(${JSON.stringify(method === "askClose" ? "close-dialog" : "quit-dialog")});
    return result !== false && (!dialog || (!dialog.hidden &&
      (dialog.tagName !== "DIALOG" || dialog.open)));
  })()`;
  return within(win.webContents.executeJavaScript(script).catch(() => false), 4_000, false);
}

async function finish(code) {
  if (quitting) return;
  quitting = true;
  clearTimeout(smokeTimer);
  clearTimeout(saveTimer);
  disconnect();
  await Promise.all([runtime.stop(), saveWindow()]);
  tray?.destroy();
  app.exit(code);
}

function requestQuit() {
  if (quitting || quitCheck) return;
  quitCheck = (async () => {
    quitPrompt = null;
    let counts;
    if (!connection && !runtime.child) return finish(0);
    try {
      counts = await within(runtime.call("app.quit_check"), 4_000, null);
    } catch (error) {
      console.error("检查运行中任务失败", error.message);
    }
    const runs = Number.isSafeInteger(counts?.runs) && counts.runs >= 0 ? counts.runs : null;
    const sessions = Number.isSafeInteger(counts?.sessions) && counts.sessions >= 0 ? counts.sessions : null;
    const checked = runs !== null && sessions !== null;
    if (checked && runs === 0 && sessions === 0) return finish(0);

    showWindow();
    if (checked) {
      quitPrompt = "page";
      if (await showPageDialog("askQuit", [runs, sessions])) return;
    }
    if (quitting) return;
    quitPrompt = "native";
    const { response } = await dialog.showMessageBox(win, {
      type: "warning",
      title: "退出 orch？",
      message: checked ? "退出会停止当前派活和会话" : "暂时无法检查运行中的派活和会话",
      detail: checked ? `当前有 ${runs} 项派活和 ${sessions} 个会话在运行。`
        : "退出会关闭运行时。选择取消可保留当前运行状态。",
      buttons: ["取消", "退出"],
      cancelId: 0,
      defaultId: 0
    });
    quitPrompt = null;
    if (response === 1) await finish(0);
  })().catch(error => console.error("退出确认失败", error.message))
    .finally(() => { quitCheck = null; });
}

function applyCloseChoice(choice) {
  quitPrompt = null;
  if (choice === "tray") win.hide();
  else requestQuit();
}

function requestClose() {
  if (closePrompt || quitCheck || quitting) return;
  closePrompt = (async () => {
    if (!connection && !runtime.child) return finish(0);
    if (settings.close_behavior !== "ask") return applyCloseChoice(settings.close_behavior);
    if (await showPageDialog("askClose", [])) return;
    const { response } = await dialog.showMessageBox(win, {
      type: "question",
      title: "关闭 orch 窗口",
      message: "收进托盘可继续运行派活与会话。",
      buttons: ["取消", "收进托盘", "退出"],
      cancelId: 0,
      defaultId: 1
    });
    if (response > 0) applyCloseChoice(response === 1 ? "tray" : "quit");
  })().catch(error => console.error("关窗确认失败", error.message))
    .finally(() => { closePrompt = null; });
}

async function requestJson(current, route) {
  if (!current) throw new Error("运行时尚未就绪");
  const response = await fetch(new URL(route, current.url), {
    redirect: "error",
    signal: AbortSignal.any([current.abort.signal, AbortSignal.timeout(2_000)])
  });
  if (!response.ok) throw new Error(`运行时 HTTP ${response.status}（${route}）`);
  return response.json();
}

async function refreshSettings(current) {
  try {
    const revision = ++current.settingsRevision;
    const next = await requestJson(current, "/api/settings");
    if (current === connection && revision === current.settingsRevision) updateSettings(next);
  } catch (error) {
    if (current === connection) console.error("读取桌面设置失败", error.message);
  }
}

async function refreshTray(current) {
  if (!tray || current !== connection) return;
  if (current.refreshing) {
    current.refreshAgain = true;
    return;
  }
  current.refreshing = true;
  try {
    const projects = await requestJson(current, "/api/projects");
    const board = projects.active_id
      ? await requestJson(current, `/api/runs?project=${encodeURIComponent(projects.active_id)}`).catch(() => null)
      : null;
    if (current === connection) tray.runs(projects, board);
  } catch {
    // The SSE connection or fallback refresh will retry.
  } finally {
    current.refreshing = false;
    if (current.refreshAgain) {
      current.refreshAgain = false;
      void refreshTray(current);
    }
  }
}

async function watchTray(current) {
  const refresh = () => { void refreshTray(current); };
  refresh();
  let fallback = setInterval(refresh, 5_000);
  try {
    const response = await fetch(new URL("/api/events", current.url), {
      redirect: "error", signal: current.abort.signal
    });
    if (!response.ok || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
      await response.body?.cancel();
      return;
    }
    clearInterval(fallback);
    refresh(); // Cover any change between the first snapshot and the SSE connection.
    let buffer = "";
    for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
      buffer += chunk;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        try {
          const { type } = JSON.parse(line.slice(5));
          if (type === "runs" || type === "projects") refresh();
        } catch {
          // Ignore a malformed status event.
        }
      }
    }
  } catch {
    // A disconnected or older runtime is covered by the fallback refresh.
  } finally {
    if (current === connection) {
      clearInterval(fallback);
      fallback = setInterval(refresh, 5_000);
    }
    if (current.abort.signal.aborted) clearInterval(fallback);
    else current.abort.signal.addEventListener("abort", () => clearInterval(fallback), { once: true });
  }
}

function disconnect() {
  connection?.abort.abort();
  connection = null;
  quitPrompt = null;
}

function showMessage(title, detail, next = "") {
  const escaped = text => String(text).replace(/[&<>]/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[char]);
  const { background, foreground } = palettes[settings.theme];
  const html = `<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>orch</title><style>
      body{margin:0;background:${background};color:${foreground};font:16px/1.55 "Segoe UI Variable Text","Microsoft YaHei UI",sans-serif}
      main{padding:64px 32px;max-width:640px}h1{font-size:24px}p{overflow-wrap:anywhere}
    </style><main><h1>${escaped(title)}</h1><p>${escaped(detail)}</p><p>${escaped(next)}</p></main></html>`;
  return win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`).catch(() => {});
}

async function connect(ready) {
  disconnect();
  const current = {
    url: new URL(`http://127.0.0.1:${ready.port}/`).href,
    ready,
    abort: new AbortController(),
    settingsRevision: 0
  };
  connection = current;
  tray?.setOffline(false);
  if (!smoke) {
    await refreshSettings(current);
    if (current !== connection || quitting) return;
    void watchTray(current);
  }
  try {
    await win.loadURL(current.url);
  } catch (error) {
    if (current !== connection || quitting) return;
    console.error("加载看板失败", error.message);
    if (smoke) await finish(1);
    else {
      disconnect();
      tray?.setOffline(true);
      await showMessage("看板加载失败", error.message, "退出 orch，再打开一次。");
      if (showWhenLoaded) showWindow();
    }
  }
}

async function createWindow() {
  const saved = await fs.readFile(profileFile(), "utf8").then(JSON.parse).catch(() => null);
  win = new BrowserWindow({
    ...windowBounds(saved),
    show: false,
    title: "orch",
    frame: false,
    titleBarStyle: "hidden",
    titleBarOverlay: overlay(settings.theme, settings.vram),
    backgroundMaterial: acrylicSupported ? "acrylic" : "none",
    backgroundColor: palettes[settings.theme].background,
    minWidth: 640,
    minHeight: 480,
    alwaysOnTop: saved?.pinned === true,
    icon: path.join(brandPath(), "orch.ico"),
    webPreferences: {
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      spellcheck: false,
      backgroundThrottling: true,
      preload: path.join(__dirname, "preload.cjs"),
      // 设置页底部显示外壳版本，并和运行时版本对照（规范 0.7.2 §3）。
      additionalArguments: [`--orch-shell-version=${app.getVersion()}`]
    }
  });
  restoreMaximized = saved?.maximized === true;
  const window = win;
  const contents = win.webContents;
  let lastInsets;
  function updateOverlayInsets() {
    if (!windowsOverlay || smoke || contents.isDestroyed() || !dashboardUrl(contents.getURL())) return;
    const [right, height] = overlayInsets(window, contents);
    const insets = `${right}/${height}`;
    if (insets === lastInsets) return;
    lastInsets = insets;
    contents.executeJavaScript(`{
      const style = document.documentElement.style;
      style.setProperty("--wco-right", "${right}px");
      style.setProperty("--wco-height", "${height}px");
    }`).catch(() => {
      if (lastInsets === insets) lastInsets = undefined;
    });
  }
  contents.session.setPermissionRequestHandler((_contents, _permission, respond) => respond(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.session.webRequest.onCompleted({ urls: ["http://127.0.0.1/*"] }, details => {
    const current = connection;
    if (current && details.webContentsId === contents.id &&
        details.url === new URL("/api/settings", current.url).href &&
        details.method === "POST" && details.statusCode >= 200 && details.statusCode < 300) {
      void refreshSettings(current);
    }
  });
  contents.on("will-frame-navigate", event => {
    if (event.isMainFrame && dashboardUrl(event.url)) return;
    event.preventDefault();
    if (event.isMainFrame) openLinkInBrowser(event.url);
  });
  contents.on("will-redirect", event => {
    if (!event.isMainFrame || !dashboardUrl(event.url)) event.preventDefault();
  });
  contents.setWindowOpenHandler(({ url }) => {
    if (dashboardUrl(contents.getURL())) openLinkInBrowser(url);
    return { action: "deny" };
  });
  contents.on("dom-ready", () => {
    if (!smoke && dashboardUrl(contents.getURL())) {
      contents.insertCSS(layoutCSS).catch(error => console.error(error.message));
      lastInsets = undefined;
      updateOverlayInsets();
    }
  });
  contents.on("render-process-gone", (_event, details) => {
    if (smoke && !quitting) {
      console.error("看板渲染进程未能运行", details.reason, details.exitCode);
      void finish(1);
    }
  });
  contents.on("did-finish-load", () => {
    if (!dashboardUrl(contents.getURL())) return;
    if (smoke) {
      void finish(0);
      return;
    }
    contents.send("orch:event", { event: "ready", data: connection.ready });
    lastVisibility = undefined;
    if (showWhenLoaded) showWindow();
    updateVisibility();
  });

  win.on("close", event => {
    if (quitting) return;
    event.preventDefault();
    requestClose();
  });
  for (const event of ["show", "hide", "restore", "minimize"]) win.on(event, updateVisibility);
  for (const event of ["move", "resize", "maximize", "unmaximize"]) win.on(event, queueSave);
  if (windowsOverlay) {
    for (const event of ["move", "resize", "maximize", "unmaximize", "restore"]) {
      window.on(event, updateOverlayInsets);
    }
    contents.on("zoom-changed", updateOverlayInsets);
    screen.on("display-metrics-changed", updateOverlayInsets);
    window.once("closed", () => screen.off("display-metrics-changed", updateOverlayInsets));
  }
}

async function localFile(target) {
  if (typeof target !== "string" || !path.isAbsolute(target) || /^[\\/]{2}/.test(target)) {
    throw new Error("需要本机绝对路径");
  }
  const real = await fs.realpath(target);
  if (/^[\\/]{2}/.test(real)) throw new Error("需要本机绝对路径");
  return [real, await fs.stat(real)];
}

function registerIPC() {
  const handle = (action, handler) => ipcMain.handle(`orch:${action}`, (event, ...args) => {
    if (quitting || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !dashboardUrl(event.senderFrame?.url)) throw new Error("外壳接口只允许看板主页面调用");
    return handler(...args);
  });
  handle("call", async (method, params = {}) => {
    if (typeof method !== "string" || !(method.startsWith("harness.") || method.startsWith("app."))) {
      throw new Error("方法不在运行时白名单中");
    }
    if (!params || typeof params !== "object" || Array.isArray(params)) throw new Error("参数须为对象");
    // Confirmation of the page's quit dialog is handled by the window, not the runtime.
    if (method === "app.quit") {
      if (quitPrompt === "page") void finish(0);
      else requestQuit();
      return { ok: true };
    }
    if (method !== "app.close_choice") return runtime.call(method, params);
    const { choice, remember } = params;
    if (!["tray", "quit"].includes(choice) || typeof remember !== "boolean") {
      throw new Error("关闭方式或记住选择的参数无效");
    }
    const result = await runtime.call(method, { choice, remember });
    if (result?.ok) {
      if (remember) settings.close_behavior = choice;
      if (choice === "quit" && quitPrompt === "page") void finish(0);
      else applyCloseChoice(choice);
    }
    return result;
  });
  handle("appearance", ({ theme, vram }) => updateSettings({ theme, vram }));
  handle("pickFolder", async () => {
    const selection = await dialog.showOpenDialog(win, { properties: ["openDirectory"] });
    return selection.canceled ? null : selection.filePaths[0] ?? null;
  });
  handle("openExternal", openExternal);
  handle("openClaude", openClaude);
  handle("reveal", async target => {
    const [real, info] = await localFile(target);
    if (info.isDirectory()) return shell.openPath(real);
    shell.showItemInFolder(real);
    return "";
  });
  handle("openFile", async target => {
    const [real, info] = await localFile(target);
    if (!info.isFile()) throw new Error("请选择文件");
    if (/\.(?:app|bat|cmd|com|desktop|exe|hta|js|jse|lnk|msc|msi|ps1|reg|scr|url|vbs|wsf)$/i.test(real)) {
      throw new Error("请打开所在文件夹，并在那里处理可执行文件");
    }
    return shell.openPath(real);
  });
  handle("setPinned", pinned => {
    if (typeof pinned !== "boolean") throw new Error("置顶须为布尔值");
    return setPinned(pinned);
  });
  handle("copyText", text => {
    if (typeof text !== "string") throw new Error("剪贴板内容须为文本");
    clipboard.writeText(text);
  });
  handle("openTerminal", async (project, agent) => {
    if (typeof project !== "string") throw new Error("请先打开项目");
    const active = connection;
    const projects = await requestJson(active, "/api/projects");
    const known = projects.items?.find(item => item.id === project || item.path === project);
    if (active !== connection || !known) throw new Error("找不到该项目");
    const [folder, info] = await localFile(known.path);
    if (!info.isDirectory()) throw new Error("找不到项目目录");
    return openTerminal(folder, agent);
  });
}

async function start() {
  if (process.platform === "win32") app.setAppUserModelId("io.github.nitrobenzene05.orch");
  if (smoke) smokeTimer = setTimeout(() => { void finish(1); }, 10_000);
  await createWindow();
  if (quitting) return;
  registerIPC();
  if (!smoke) {
    tray = new DesktopTray(brandPath(), {
      show: showWindow, pin: setPinned, quit: requestQuit,
      isPinned: () => win.isAlwaysOnTop(), isFocused: () => win.isFocused() && win.isVisible()
    });
    if (showWhenLoaded) {
      void showMessage("正在启动 orch", "正在等待本地运行时。");
      showWindow();
    }
  }
  runtime.on("ready", ready => { void connect(ready); });
  runtime.on("event", message => {
    tray?.runtimeEvent(message);
    if (message.event !== "ready" && dashboardUrl(win.webContents.getURL())) {
      win.webContents.send("orch:event", message);
    }
  });
  runtime.on("disconnected", error => {
    disconnect();
    tray?.setOffline(true);
    win.webContents.stop();
    if (!runtime.restarted && !smoke) {
      console.error("正在重启运行时", error.message);
      void showMessage("正在重启 orch 运行时", "运行时意外退出，正在尝试恢复。");
    }
  });
  runtime.on("fatal", error => {
    console.error(error.message);
    if (smoke) void finish(1);
    else {
      void showMessage("orch 运行时启动失败", error.message, "检查运行时日志后，退出 orch 并重新打开。");
      showWindow();
    }
  });
  runtime.start();
}

if (!app.requestSingleInstanceLock()) {
  app.exit(smoke ? 1 : 0);
} else {
  app.on("second-instance", showWindow);
  app.on("activate", showWindow);
  app.on("before-quit", event => {
    if (quitting) return;
    event.preventDefault();
    if (win) requestQuit();
    else void finish(0);
  });
  app.whenReady().then(start).catch(error => {
    console.error(error);
    void finish(1);
  });
}
