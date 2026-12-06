"use strict";

const { spawn } = require("node:child_process");
const fs = require("node:fs/promises");
const path = require("node:path");

const agents = new Map([
  ["claude", ["claude", "@anthropic-ai/claude-code/cli.js"]],
  ["claude-review", ["claude", "@anthropic-ai/claude-code/cli.js"]],
  ["codex", ["codex", "@openai/codex/bin/codex.js"]],
  ["gemini", ["agy"]],
  ["agy", ["agy"]],
  ["deepseek", ["dsh"]],
  ["dsh", ["dsh"]]
]);

async function isFile(file) {
  return (await fs.stat(file).catch(() => null))?.isFile() ?? false;
}

async function findOnPath(filename) {
  for (const entry of (process.env.PATH || "").split(path.delimiter)) {
    const directory = entry.replace(/^"(.*)"$/, "$1");
    if (!path.isAbsolute(directory)) continue;
    const candidate = path.join(directory, filename);
    if (await isFile(candidate)) return candidate;
  }
  return null;
}

async function agentCommand(agent) {
  const [name, npmEntry] = agents.get(agent) || [];
  if (!name) throw new Error("未知的成员");
  const windows = process.platform === "win32";
  const executable = await findOnPath(windows ? `${name}.exe` : name);
  if (executable) return [executable];
  if (windows && npmEntry) {
    const shim = await findOnPath(`${name}.cmd`);
    if (shim) {
      const folder = path.dirname(shim);
      const script = path.join(folder, "node_modules", npmEntry);
      const adjacentNode = path.join(folder, "node.exe");
      const node = await isFile(adjacentNode) ? adjacentNode : await findOnPath("node.exe");
      if (node && await isFile(script)) return [node, script];
    }
  }
  throw new Error(`找不到可直接启动的 ${name}。请在安装中心检查该成员。`);
}

function launch(executable, args, cwd) {
  return new Promise((resolve, reject) => {
    const child = spawn(executable, args, { cwd, detached: true, stdio: "ignore" });
    child.once("error", reject);
    child.once("spawn", () => {
      child.unref();
      resolve({ ok: true });
    });
  });
}

async function openTerminal(project, agent) {
  const command = await agentCommand(agent);
  if (process.platform === "win32") {
    const terminal = await findOnPath("wt.exe");
    // Windows Terminal interprets semicolons as separators between subcommands.
    if (terminal && ![project, ...command].some(value => value.includes(";"))) {
      try {
        return await launch(terminal, ["-d", project, ...command], project);
      } catch (error) {
        if (error.code !== "ENOENT" && error.code !== "EACCES") throw error;
      }
    }
    const conhost = path.join(process.env.SystemRoot || "C:\\Windows", "System32", "conhost.exe");
    return launch(conhost, command, project);
  }
  if (process.platform === "linux") {
    const terminal = await findOnPath("x-terminal-emulator") || await findOnPath("xterm");
    if (terminal) return launch(terminal, ["-e", ...command], project);
  }
  throw new Error("当前系统找不到可用的外部终端");
}

module.exports = { openTerminal };
