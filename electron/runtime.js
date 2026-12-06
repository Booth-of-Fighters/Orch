"use strict";

const { spawn } = require("node:child_process");
const { EventEmitter } = require("node:events");
const path = require("node:path");
const readline = require("node:readline");

const REQUEST_TIMEOUT = 30_000;
const SHUTDOWN_TIMEOUT = 3_000;

function runtimeCommand({ packaged, resourcesPath, override = process.env.ORCH_RUNTIME }) {
  if (packaged) return [path.join(resourcesPath, "runtime", "orch-runtime.exe"), "runtime"];
  if (!override) return ["python", "../orch.py", "runtime"];
  // JSON argv preserves empty arguments and is convenient for paths with spaces.
  if (override.trimStart().startsWith("[")) {
    const args = JSON.parse(override);
    if (!Array.isArray(args) || !args[0] || args.some(arg => typeof arg !== "string")) {
      throw new Error("ORCH_RUNTIME 需要一个包含可执行文件的 JSON 参数数组");
    }
    return args;
  }
  const words = override.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || [];
  if (!words.length) throw new Error("ORCH_RUNTIME 缺少可执行文件");
  return words.map(word => word.replace(/"([^"]*)"|'([^']*)'/g, (_, double, single) => double ?? single));
}

class Runtime extends EventEmitter {
  constructor(options) {
    super();
    this.options = options;
    this.pending = new Map();
    this.nextId = 0;
    this.restarted = false;
    this.port = null;
    this.child = null;
    this.stopping = false;
  }

  start() {
    if (this.child || this.stopping) return;
    let child;
    try {
      const [executable, ...args] = runtimeCommand(this.options);
      child = spawn(executable, args, {
        cwd: this.options.packaged ? this.options.resourcesPath : __dirname,
        env: { ...process.env, PYTHONIOENCODING: "utf-8" },
        stdio: ["pipe", "pipe", "pipe"],
        windowsHide: true
      });
    } catch (error) {
      this.disconnected(error);
      return;
    }
    this.child = child;
    const startup = setTimeout(() => {
      failure = new Error("运行时在 30 秒内没有发出 ready");
      child.kill("SIGKILL");
    }, REQUEST_TIMEOUT);
    this.clearStartup = () => clearTimeout(startup);
    let failure;

    const lines = readline.createInterface({ input: child.stdout, crlfDelay: Infinity });
    lines.on("line", line => this.receive(child, line));
    child.stderr.on("data", data => process.stderr.write(data));
    child.stdin.on("error", error => {
      if (!this.stopping && error.code !== "EPIPE") console.error("orch runtime stdin:", error);
    });
    child.on("error", error => { failure = error; });
    child.once("close", (code, signal) => {
      clearTimeout(startup);
      lines.close();
      this.child = null;
      this.disconnected(failure || new Error(`运行时已退出（${signal || code}）`));
    });
  }

  receive(child, line) {
    if (child !== this.child || this.stopping) return;
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      console.error("orch runtime: 忽略无效的协议行");
      return;
    }
    if (!message || typeof message !== "object") return;
    if (Number.isSafeInteger(message.id)) {
      const request = this.pending.get(message.id);
      if (!request) return;
      this.pending.delete(message.id);
      clearTimeout(request.timeout);
      if (message.error) {
        const error = new Error(message.error.message || "运行时请求失败");
        error.code = message.error.code;
        request.reject(error);
      } else if (Object.hasOwn(message, "result")) {
        request.resolve(message.result);
      } else {
        request.reject(new Error("运行时回复缺少 result 或 error"));
      }
      return;
    }
    if (typeof message.event !== "string") return;
    if (message.event === "ready") {
      const port = message.data?.port;
      if (this.port !== null || !Number.isInteger(port) || port < 1 || port > 65535) return;
      this.clearStartup();
      this.port = port;
      this.emit("ready", message.data);
    }
    this.emit("event", message);
  }

  disconnected(error) {
    this.port = null;
    for (const request of this.pending.values()) {
      clearTimeout(request.timeout);
      request.reject(error);
    }
    this.pending.clear();
    if (this.stopping) return;
    this.emit("disconnected", error);
    if (this.restarted) {
      this.emit("fatal", error);
      return;
    }
    this.restarted = true;
    this.start();
  }

  call(method, params = {}) {
    return new Promise((resolve, reject) => {
      const child = this.child;
      if (this.stopping || !this.port || !child?.stdin.writable) {
        reject(new Error("运行时尚未就绪"));
        return;
      }
      const id = ++this.nextId;
      const line = JSON.stringify({ id, method, params }) + "\n";
      const timeout = setTimeout(() => {
        this.pending.delete(id);
        const error = new Error(`运行时请求超时（${method}）`);
        error.code = "timeout";
        reject(error);
      }, REQUEST_TIMEOUT);
      this.pending.set(id, { resolve, reject, timeout });
      child.stdin.write(line, "utf8", error => {
        if (!error) return;
        clearTimeout(timeout);
        this.pending.delete(id);
        reject(error);
      });
    });
  }

  stop() {
    if (this.shutdown) return this.shutdown;
    this.stopping = true;
    this.clearStartup?.();
    const child = this.child;
    this.shutdown = new Promise(resolve => {
      if (!child) {
        resolve();
        return;
      }
      const deadline = setTimeout(() => child.kill("SIGKILL"), SHUTDOWN_TIMEOUT);
      child.once("close", () => {
        clearTimeout(deadline);
        resolve();
      });
      child.stdin.end();
    });
    return this.shutdown;
  }
}

module.exports = { Runtime, runtimeCommand };
