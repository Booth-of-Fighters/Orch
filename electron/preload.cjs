"use strict";

const { contextBridge, ipcRenderer } = require("electron");

const invoke = (action, ...args) => ipcRenderer.invoke(`orch:${action}`, ...args);
const isRuntimeMethod = method =>
  typeof method === "string" && (method.startsWith("harness.") || method.startsWith("app."));

contextBridge.exposeInMainWorld("orchHost", {
  call(method, params = {}) {
    if (!isRuntimeMethod(method)) return Promise.reject(new Error("方法不在运行时白名单中"));
    return invoke("call", method, params);
  },
  onEvent(callback) {
    const listener = (_event, message) => callback(message);
    ipcRenderer.on("orch:event", listener);
    return () => ipcRenderer.removeListener("orch:event", listener);
  },
  pickFolder: () => invoke("pickFolder"),
  reveal: target => invoke("reveal", target),
  openFile: target => invoke("openFile", target),
  openExternal: url => invoke("openExternal", url),
  openClaude: sessionId => invoke("openClaude", sessionId),
  setPinned: pinned => invoke("setPinned", pinned),
  copyText: value => invoke("copyText", value),
  openTerminal: (project, agent) => invoke("openTerminal", project, agent),
  platform: process.platform,
  version: (process.argv.find(arg => arg.startsWith("--orch-shell-version=")) || "").split("=")[1] || ""
});

// The dashboard already exposes these preferences as root attributes.
function trackAppearance() {
  const root = document.documentElement;
  if (!root) return;
  const update = records => {
    const changed = attribute => records.some(record => record.attributeName === attribute);
    const theme = changed("data-theme") ? root.dataset.theme : undefined;
    const vram = changed("data-vram") ? root.dataset.vram || "standard" : undefined;
    if (theme || vram) invoke("appearance", { theme, vram }).catch(() => {});
  };
  new MutationObserver(update).observe(root, {
    attributes: true,
    attributeFilter: ["data-theme", "data-vram"]
  });
}

window.addEventListener("DOMContentLoaded", trackAppearance, { once: true });
