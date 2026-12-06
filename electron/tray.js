"use strict";

const path = require("node:path");
const { Menu, nativeImage, Notification, Tray } = require("electron");

const appearances = {
  idle: { label: "待命" },
  busy: { label: "工作中", color: [126, 227, 240] },
  decision: { label: "等你确认", color: [246, 203, 116] },
  error: { label: "出错", color: [255, 99, 132] }
};

function trayImages(brandPath) {
  const size = 64;
  const base = nativeImage.createFromPath(path.join(brandPath, "tray-base.png"))
    .resize({ width: size, height: size });
  return Object.fromEntries(Object.entries(appearances).map(([state, { color }]) => {
    if (!color || base.isEmpty()) return [state, base];
    const bitmap = base.toBitmap();
    for (let y = 34; y < size; y++) {
      for (let x = 34; x < size; x++) {
        const radius = Math.hypot(x - 48, y - 48);
        if (radius > 15) continue;
        const triangle = x >= 44 && x <= 55 && Math.abs(y - 48) <= (55 - x) * 0.6;
        const exclamation = Math.abs(x - 48) <= 1 && (y <= 48 || y >= 52) && y >= 41 && y <= 54;
        const cross = Math.abs(x - y) <= 1 || Math.abs(x + y - 96) <= 1;
        const mark = radius <= 8 && { busy: triangle, decision: exclamation, error: cross }[state];
        const [r, g, b] = mark || radius >= 13 ? [16, 15, 36] : color;
        const offset = (y * size + x) * 4;
        bitmap.set([b, g, r, 255], offset);
      }
    }
    return [state, nativeImage.createFromBitmap(bitmap, { width: size, height: size })];
  }));
}

class DesktopTray {
  constructor(brandPath, actions) {
    this.actions = actions;
    this.images = trayImages(brandPath);
    this.icon = new Tray(this.images.idle);
    this.icon.on("click", actions.show);
    this.notices = new Set();
    this.approvals = new Map();
    this.seenRuns = new Set();
    this.initializedProjects = new Set();
    this.activeCount = 0;
    this.stage = null;
    this.updateMenu();
    this.update();
  }

  updateMenu() {
    this.icon.setContextMenu(Menu.buildFromTemplate([
      { label: "打开 orch", click: this.actions.show },
      { label: "置顶", type: "checkbox", checked: this.actions.isPinned(),
        click: item => this.actions.pin(item.checked) },
      { type: "separator" },
      { label: "退出", click: this.actions.quit }
    ]));
  }

  update() {
    const state = this.offline ? "error"
      : this.approvals.size ? "decision"
      : this.activeCount ? "busy"
      : this.stage === "error" ? "error"
      : ["waiting_decision", "approved", "changes_requested"].includes(this.stage) ? "decision"
      : "idle";
    if (this.state !== state) this.icon.setImage(this.images[state]);
    this.state = state;
    const tip = `orch · ${appearances[state].label} · ${this.activeCount} 个任务进行中`;
    if (this.tip !== tip) this.icon.setToolTip(tip);
    this.tip = tip;
  }

  setOffline(offline) {
    this.offline = offline;
    if (offline) {
      this.approvals.clear();
      this.activeCount = 0;
      this.stage = null;
    }
    this.update();
  }

  notify(title, body) {
    if (this.actions.isFocused() || !Notification.isSupported()) return;
    const notification = new Notification({ title, body });
    this.notices.add(notification);
    notification.on("click", this.actions.show);
    for (const event of ["close", "failed"]) {
      notification.once(event, () => this.notices.delete(notification));
    }
    notification.show();
  }

  runtimeEvent({ event, data }) {
    if (event !== "harness.event" || !data?.event) return;
    const { project, agent, event: item } = data;
    const key = JSON.stringify([project, agent]);
    const type = item.type || item.event;
    const details = item.data || item;
    if (type === "approval" || type === "question") {
      const id = details.id ?? details.request_id ?? item.seq ?? type;
      if (this.approvals.get(key) !== id) {
        this.approvals.set(key, id);
        this.notify(`${agent} 等你确认`, details.title || "请回指挥台查看请求。");
      }
    } else if (type === "approval_done" || type === "exit" ||
               (type === "state" && details.state !== "awaiting_approval")) {
      this.approvals.delete(key);
    }
    this.update();
  }

  runs(projects, board) {
    const rows = Array.isArray(projects?.items) ? projects.items : [];
    this.activeCount = rows.reduce((total, project) => total + (Number(project.active_runs) || 0), 0);
    this.stage = board?.workflow?.stage;
    if (board && board.project_id === projects?.active_id) {
      this.activeCount = Math.max(this.activeCount, Number(board.workflow?.active_count) || 0);
    }
    const id = board?.project_id;
    if (id && Array.isArray(board.runs)) {
      for (const run of board.runs) {
        if (!run.id || !["done", "failed", "lost"].includes(run.status)) continue;
        const key = JSON.stringify([id, run.id, run.status]);
        if (this.seenRuns.has(key)) continue;
        this.seenRuns.add(key);
        if (!this.initializedProjects.has(id) || run.handed_to) continue;
        const title = run.title || run.id;
        if (run.status !== "done") this.notify("任务出错", `${title}。请回指挥台查看日志。`);
        else if (run.kind === "plan") this.notify("方案已就位，等你确认", title);
        else this.notify("任务完成", title);
      }
      this.initializedProjects.add(id);
    }
    this.update();
  }

  destroy() {
    for (const notification of this.notices) notification.close();
    this.icon.destroy();
  }
}

module.exports = { DesktopTray };
