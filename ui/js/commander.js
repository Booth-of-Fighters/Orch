"use strict";
/* ── 指挥席：项目绑定、终端与设置 ──────────────── */
// 桌面外壳用 ?view=commander 打开同一页面里的独立副窗。
const commanderWindow = new URLSearchParams(location.search).get("view") === "commander";
const commanderPane = $("commander-pane");
const commanderDefaultSettings = {
  restore_last_project:true, launch_claude:"chat", console_resume:true,
  autostart_tray:false, console_width:420, close_behavior:"ask",
  auto_model:false, theme:"twilight", starfield:"dynamic", vram:"standard"
};
const commanderLabels = {
  starting:"正在唤醒 Claude…", ready:"待命 · 可直接输入指令", listening:"倾听中",
  responding:"回应中", awaiting_approval:"等你确认操作", exited:"会话已结束"
};
const commanderLines = {
  ready:"总指挥已就位，直接说你想做什么 (ง •̀_•́)ง",
  responding:["收到，先看下相关代码。", "明白，正在整理思路。"],
  awaiting_approval:"这一步需要你点头放行，我在指挥席等你。",
  done:"回复好了，看看要不要调整。",
  exited:"刚才连接断了，点「继续上次对话」我马上回来。"
};
const commander = {
  open:commanderWindow, desktopOpenInitialized:false,
  settings:{...commanderDefaultSettings}, width:420, project:null, pinned:false, held:false, detached:false,
  summary:null, seq:0, epoch:0, attached:null, session:null, state:null, available:null, kind:"terminal",
  reason:"", error:"", term:null, fit:null, loading:null, busy:false, cancelStart:false, pollTimer:0, polling:false,
  writeQueue:Promise.resolve(), pendingWrites:0, size:null, fitFrame:0, attachAttempt:null,
  lastInput:-Infinity, listenAfter:Infinity, listeningTimer:0, responseAt:0,
  responded:0, announced:false, bubble:"", bubbleUntil:0, doneUntil:0, avatarToken:0,
  widthSave:Promise.resolve()
};
const hasCommanderBridge = () => typeof window.pywebview?.api?.console_poll === "function";
const commanderBlocked = () => !commanderWindow && (!$("welcome").hidden || !$("state-card").hidden);
const commanderIsOpen = () => commander.open && !commanderBlocked();
const commanderFocused = () => $("commander-term").contains(document.activeElement) ||
  $("commander-chat").contains(document.activeElement);
const commanderProtectsInput = () => commanderIsOpen() && (
  commanderFocused() || commander.pendingWrites > 0 || performance.now() - commander.lastInput < 2000
);
const commanderSession = id => commander.summary?.sessions?.[id];
const waitingProject = id => commanderSession(id)?.state === "awaiting_approval";
const commanderProject = () => state.projectId
  ? {id:state.projectId, name:state.project, path:state.projectPath}
  : null;
const commanderElapsed = since => {
  const seconds = Math.max(0, Math.floor((Date.now() - since) / 1000));
  return pad2(Math.floor(seconds / 60)) + ":" + pad2(seconds % 60);
};

async function commanderApi(method, ...args) {
  const api = window.pywebview?.api;
  if (typeof api?.[method] !== "function") throw new Error("桌面接口暂不可用");
  const result = await api[method](...args);
  if (result === false || result?.ok === false) throw new Error(result?.reason || result?.error || "桌面操作失败");
  return result;
}

function resetCommanderStream() {
  commander.epoch++;
  commander.seq = 0;
  commander.size = null;
  commander.attached = null;
  commander.term?.write("\x1bc");
  if (chat.bound) resetCommanderChat();
}

function setCommanderProject(project) {
  if (commander.project?.id === project?.id) {
    commander.project = project;
    return;
  }
  const previous = commander.project;
  commander.project = project;
  if (commanderWindow) {
    const encoded = JSON.stringify(project);
    lsSet("orch.commanderDetachedProject", encoded);
    try { sessionStorage.setItem("orch.commanderProject", encoded); } catch (e) {}
  }
  commander.attachAttempt = null;
  commander.session = null;
  commander.state = null;
  commander.available = null;
  commander.reason = commander.error = "";
  commander.announced = false;
  commander.lastInput = -Infinity;
  commander.listenAfter = Infinity;
  commander.responseAt = commander.doneUntil = commander.bubbleUntil = 0;
  if (previous && project) commander.projectLine = "已切到「" + project.name + "」，上下文对齐完毕。";
  else commander.projectLine = "";
  resetCommanderStream();
  renderCommander();
  scheduleCommanderPoll();
}

function syncCommanderProject(project, activity) {
  if (commander.handoff && project) {
    commander.held = commander.handoff.id !== project.id;
    setCommanderProject(commander.handoff);
    commander.handoff = null;
  }
  if (!commander.pinned && !commander.held && commander.project && project?.id !== commander.project.id &&
      activity && commanderProtectsInput()) {
    commander.held = true;
  }
  if (activity && commander.held && project?.id !== commander.project?.id) showCommanderFollow(project);
  if (!commander.pinned && !commander.held) setCommanderProject(project);
  if (commander.held && project?.id === commander.project?.id) commander.held = false;
  renderCommander();
}

function showCommanderFollow(project) {
  if (!project) return;
  $("follow-text").textContent = `「${project.name}」有新任务`;
  const button = $("follow-lock");
  button.hidden = false;
  button.textContent = "切过去看";
  button.onclick = followCommanderCurrent;
  $("follow-toast").classList.add("show");
  clearTimeout(followTimer);
  followTimer = setTimeout(() => $("follow-toast").classList.remove("show"), 6000);
}

function focusCommander() {
  if (commander.term && !$("commander-term").hidden && !$("commander-term").inert) commander.term.focus();
  else if (!$("commander-chat").hidden && !$("commander-chat").inert) $("chat-input").focus();
  else {
    const action = !$("commander-card").hidden && $("commander-card-actions").querySelector("button");
    (action || $(commanderWindow ? "commander-window" : "commander-hide")).focus();
  }
}

function followCommanderCurrent() {
  const project = commanderProject();
  if (!project) return;
  commander.held = false;
  setCommanderProject(project);
  $("follow-toast").classList.remove("show");
  if (commanderIsOpen()) focusCommander();
}

function setCommanderOpen(open, focus = false, save = true) {
  commander.open = commanderWindow || open;
  if (!commander.open && commanderPane.contains(document.activeElement)) $("commander-toggle").focus();
  if (!commander.open && commander.held) {
    commander.held = false;
    setCommanderProject(commanderProject());
  }
  if (!commanderWindow && desktopUI && save) lsSet("orch.commanderOpen", commander.open ? "1" : "0");
  if (deckTrigger) closeCharacterDeck(false);
  renderCommander();
  invalidateOptics();
  scheduleCommanderPoll();
  if (focus && commanderIsOpen()) focusCommander();
}

function commanderSay(line, duration = 3500) {
  commander.bubble = line;
  commander.bubbleUntil = Date.now() + duration;
  const bay = bays.find(bay => bay.key === "claude");
  speak(bay);
}

function setCommanderState(next) {
  const previous = commander.state;
  if (next === previous) return;
  commander.state = next;
  if (next === "responding") {
    if (!commander.responseAt) {
      commander.responseAt = Date.now();
      commanderSay(commanderLines.responding[commander.responded++ % 2]);
    }
    commander.doneUntil = 0;
  } else if (next === "awaiting_approval") {
    commanderSay(commanderLines.awaiting_approval);
  } else if (next === "ready") {
    if (commander.responseAt && Date.now() - commander.responseAt > 10000) {
      commander.doneUntil = Date.now() + 15000;
      commanderSay(commanderLines.done);
      const bay = bays.find(bay => bay.key === "claude");
      if (!reduced && !document.hidden) {
        bay.el.classList.add("is-celebrating");
        clearTimeout(bay.celebration);
        bay.celebration = setTimeout(() => bay.el.classList.remove("is-celebrating"), 420);
      }
    } else if (!commander.announced) {
      commanderSay(commander.projectLine || commanderLines.ready);
      commander.projectLine = "";
    }
    commander.announced = true;
    commander.responseAt = 0;
  } else if (next === "exited" && previous && previous !== "starting") {
    commander.responseAt = 0;
    commanderSay(commanderLines.exited);
  }
}

function liveCommanderState() {
  const session = commanderSession(commander.project?.id);
  return commander.state || (session && session.state) || null;
}

function commanderDisplayState() {
  const current = liveCommanderState();
  if (current === "awaiting_approval" || current === "exited" || current === "starting" || !current) return current;
  const now = performance.now();
  if (now >= commander.listenAfter && now - commander.lastInput < 1200) return "listening";
  if (current === "listening" && now - commander.lastInput < 180) return "ready";
  return current;
}

function setCommanderCard(key, title, copy, actions = [], command = "") {
  const card = $("commander-card");
  card.hidden = !key;
  commanderPane.classList.toggle("has-card", !!key);
  if (!key || (card.dataset.kind === key && $("commander-card-copy").textContent === copy)) return;
  card.dataset.kind = key;
  for (const [id, value] of [["title", title], ["copy", copy], ["command", command]]) {
    const node = $("commander-card-" + id);
    node.textContent = value;
    node.hidden = !value;
  }
  const buttons = $("commander-card-actions");
  buttons.replaceChildren(...actions.map(([label, action], index) => actionButton(label, action, index === 0)));
  buttons.hidden = !actions.length;
}

function renderCommander() {
  const desktop = desktopUI && detectDesktop();
  const project = commander.project;
  const stateName = commanderDisplayState();
  const status = $(commanderWindow ? "commander-mini-status" : "commander-status");
  const unavailable = (commander.available ?? commander.summary?.available) === false;
  const cliMissing = /(?:找不到|未找到|not found|missing|未安装|PATH)/i.test(commander.reason) &&
    /claude|PATH/i.test(commander.reason) && !/pywinpty|ConPTY/i.test(commander.reason);
  let label = commanderLabels[stateName] || "待命";
  if (stateName === "responding") label += " · " + commanderElapsed(commander.responseAt || Date.now());
  if (!desktop) {
    const pose = state.characters.claude?.state || "idle";
    label = "Claude · " + (CHAR_STATUS[pose] || "待命");
  } else if (unavailable) label = cliMissing ? "未检测到 Claude" : "内置终端不可用";
  if (status.textContent !== label) status.textContent = label;
  commanderPane.dataset.state = stateName || "";
  const blocked = commanderBlocked();
  const open = commander.open && !blocked;
  paintCommanderVisibility(open);
  $("commander-toggle").setAttribute("aria-expanded", String(open));
  $("commander-toggle").disabled = blocked;
  $("commander-resize").hidden = !desktop || commanderWindow;
  const projectName = project?.name || "未选择项目";
  if (commanderWindow) $("commander-title").textContent = desktop ? projectName : "指挥席";
  else $("commander-project").textContent = desktop ? projectName : "";
  $("commander-follow-current").hidden = !desktop || !commander.held || !commanderProject();
  $("commander-controls").hidden = !desktop && commanderWindow;
  for (const id of ["commander-window", "commander-external", "commander-restart"]) $(id).hidden = !desktop;
  $("commander-window").textContent = commanderWindow ? "收回主窗" : "拆出副窗";
  $("commander-hide").hidden = commanderWindow;
  $("commander-pin").hidden = $("commander-lock").hidden = !desktop || !commanderWindow;
  const offProject = commander.route && commander.route !== project?.id;
  $("commander-external").disabled = !project || commander.busy || project.id !== state.projectId;
  $("commander-restart").disabled = commander.busy || !project || !["ready","listening","responding","awaiting_approval"].includes(stateName);
  $("commander-lock").disabled = !project;
  $("commander-lock").setAttribute("aria-pressed", String(commander.pinned));
  $("commander-lock").title = commander.pinned ? "恢复跟随当前项目" : "锁定项目";
  $("commander-lock").setAttribute("aria-label", $("commander-lock").title);
  $("commander-cancel-start").hidden = !desktop || !project || stateName !== "starting";
  $("proj-decision").hidden = !desktop || !Object.values(commander.summary?.sessions || {}).some(session => session.state === "awaiting_approval");
  if (commanderWindow) document.title = project ? "orch · 指挥席（" + project.name + "）" : "orch · 指挥席";
  $("commander-cancel-start").disabled = commander.cancelStart;
  $("commander-cancel-start").textContent = commander.cancelStart ? "正在停止…" : "停止启动";
  const busyCard = () => setCommanderCard("starting", "", "正在唤醒 Claude…");
  const start = () => runCommanderAction("console_start");
  const restart = resume => runCommanderAction(offProject ? "console_start" : "console_restart", resume);
  const external = () => runCommanderAction("console_external");
  if (!desktop) setCommanderCard("web", "", "在桌面版里使用指挥席");
  else if (blocked) setCommanderCard("");
  else if (!project) setCommanderCard("project", "选一个项目，Claude 就会在这就位",
    "指挥席会绑定当前项目目录，方便直接读取 CLAUDE.md 并调用 orch 派活。",
    [["选择项目目录", openOtherDir], ["打开示例项目", openDemo]]);
  else if (cliMissing && unavailable) {
    const command = "npm install -g @anthropic-ai/claude-code";
    setCommanderCard("cli", "找不到 claude 命令",
      "本机 PATH 里没有检测到 Claude Code CLI。安装并登录后，点「重新检测」即可在指挥席对话。",
      [["一键安装 Claude Code", () => requestInstall("claude")], ["复制安装命令", () => copyCommand(command)], ["重新检测", start]], command);
  } else if (commander.error || (unavailable && commander.reason)) {
    setCommanderCard("engine", "内置指挥席未能启动",
      "终端引擎初始化失败（" + (commander.error || commander.reason) + "）。你可以改用 Windows Terminal 打开，看板仍会实时同步进度。",
      [["在 Windows Terminal 打开 Claude", external], ["重试内置终端", start]]);
  } else if (offProject && (commander.held || commander.pinned)) {
    setCommanderCard("held", "指挥席保持在原项目",
      "看板已切换项目。切回原项目后，即可继续输入。",
      [["切回原项目", () => switchProject(project.path)], ["跟随当前项目", () => {
        commander.pinned = commander.held = false;
        setCommanderProject(commanderProject());
      }]]);
  } else if (stateName === "exited" && (commander.session || commanderSession(project.id) || commander.announced)) {
    setCommanderCard("exited", "本次 Claude 会话已结束",
      commander.kind === "chat" && chat.error
        ? "会话没能正常运行：" + chat.error.slice(0, 400) + "\n可以重试；一直不行的话，在「指挥台设置」里把启动方式改成「内置终端」。"
        : "之前的对话已由 Claude Code 本地保存，可继续上次对话，或开启新会话。",
      [["继续上次对话", () => restart(true)], ["开启新会话", () => restart(false)]]);
  } else if (stateName === "starting" || commander.busy || !commander.attached && commanderSession(project.id)?.alive) busyCard();
  else if (!commander.session && !commanderSession(project.id)?.alive) {
    if (project.name === "demo-project" || folderName(project.path) === "demo-project") {
      setCommanderCard("demo", "示例项目仅用于试音体验",
        "避免误耗账号额度，示例项目默认不自动启动 Claude。切到你自己的项目目录即可开聊。",
        [["切换项目", commanderWindow ? openOtherDir : openPalette], ["仍在此处启动 Claude", start]]);
    } else {
      setCommanderCard("manual", "指挥席待命", "启动 Claude 后即可在当前项目里对话。", [["启动 Claude", start]]);
    }
  } else if (commander.kind === "chat" ? !chat.open : !commander.term) busyCard();
  else setCommanderCard("");

  const terminal = desktop && !!project && (commanderSession(project.id)?.alive || !!commander.session) &&
    !unavailable && !commander.error && stateName !== "exited";
  const chatting = commander.kind === "chat";
  $("commander-term").hidden = !terminal || chatting;
  $("commander-term").inert = !terminal || chatting || !!offProject;
  $("commander-chat").hidden = !terminal || !chatting || !chat.open;
  $("commander-chat").inert = !terminal || !chatting || !!offProject;
  if (chatting && chat.bound) paintChatControls();
  if (terminal && stateName === "starting" && (chatting ? chat.open : commander.term) && !offProject) setCommanderCard("");
  $("commander-chips").hidden = !terminal;
  for (const button of $("commander-chips").children) {
    button.disabled = commander.busy || commander.attached !== project?.id || !["ready","listening"].includes(stateName);
  }
  const run = desktop && project?.id === state.projectId ? state.runs.find(run => ["running","queued"].includes(run.status)) : null;
  const progress = $("commander-progress");
  progress.hidden = !run;
  if (run) {
    progress.textContent = "▶ " + run.agent + (run.status === "queued" ? " 排队中" : " 施工中") +
      " · " + commanderElapsed(parseTime(run.started || run.created) || Date.now()) + " · 查看日志";
    progress.onclick = () => openRun(run.id);
  }
}

let commanderPaneVisible = false;
function paintCommanderVisibility(open) {
  if (open === commanderPaneVisible) return;
  commanderPaneVisible = open;
  const layout = show => $("stage").classList.toggle("has-commander", show && !commanderWindow);
  if (commanderWindow || document.hidden || commanderBlocked()) {
    commanderPane.hidden = !open;
    commanderPane.inert = !open;
    layout(open);
    return;
  }
  const initial = commanderPane.hidden ? null : getComputedStyle(commanderPane);
  const opacity = initial ? Number(initial.opacity) : 0;
  const transform = initial?.transform === "none" && !opacity ? "translateX(-18px)" : initial?.transform || "translateX(-18px)";
  commanderPane.inert = !open;
  if (open) {
    commanderPane.hidden = false;
    layout(true);
    animateUI(commanderPane, [{opacity,transform},{opacity:1,transform:"none"}],260,"--ease-out",150);
    animateUI(commanderPane.querySelector(".commander-body"), [{opacity:0},{opacity:1}],225,"--ease-out",150,35);
  } else {
    animateUI(commanderPane, [{opacity,transform},{opacity:0,transform:"translateX(-18px)"}],200,"--ease-in",150)
      .finished.then(() => {
        if (commanderPaneVisible) return;
        commanderPane.hidden = true;
        layout(false);
      }, () => {});
  }
  starfield.geometry();
}

function loadCommanderAsset(tag, url) {
  return new Promise((resolve, reject) => {
    const asset = document.createElement(tag);
    if (tag === "link") { asset.rel = "stylesheet"; asset.href = url; }
    else asset.src = url;
    asset.onload = resolve;
    asset.onerror = () => { asset.remove(); reject(new Error("本地终端组件加载失败")); };
    document.head.append(asset);
  });
}

async function openCommanderTerminal() {
  if (commander.term) return;
  if (!commander.loading) {
    commander.loading = Promise.all([
      document.querySelector('link[href="/assets/vendor/xterm/xterm.css"]') ||
        loadCommanderAsset("link", "/assets/vendor/xterm/xterm.css"),
      window.Terminal || loadCommanderAsset("script", "/assets/vendor/xterm/xterm.js"),
      window.FitAddon || loadCommanderAsset("script", "/assets/vendor/xterm/addon-fit.js")
    ]).finally(() => { commander.loading = null; });
  }
  await commander.loading;
  if (commander.term) return;
  const term = new window.Terminal({
    theme:terminalTheme(), fontFamily:'"Cascadia Code", Consolas, "Microsoft YaHei UI", monospace',
    fontSize:13, fontWeight:400, fontWeightBold:500, scrollback:10000, cursorBlink:false,
    screenReaderMode:true
  });
  commander.fit = new window.FitAddon.FitAddon();
  term.loadAddon(commander.fit);
  term.open($("commander-term"));
  commander.term = term;
  term.textarea?.setAttribute("aria-label", "Claude 终端输入");
  term.onData(writeCommander);
  term.onResize(scheduleCommanderFit);
  term.attachCustomKeyEventHandler(event => {
    if (event.type !== "keydown") return true;
    if (event.key === "Escape") event.stopPropagation();
    if (event.ctrlKey && !event.altKey && event.key.toLowerCase() === "c" && term.hasSelection()) {
      event.preventDefault();
      copyText(term.getSelection());
      return false;
    }
    return true;
  });
  scheduleCommanderFit();
}

function scheduleCommanderFit() {
  if (!commander.term || commander.fitFrame) return;
  commander.fitFrame = requestAnimationFrame(() => {
    commander.fitFrame = 0;
    const host = $("commander-term");
    if (!commanderIsOpen() || !host.clientWidth || !host.clientHeight || document.hidden) return;
    commander.fit.fit();
    const {cols, rows} = commander.term;
    const size = cols + "x" + rows;
    if (commander.attached !== commander.project?.id || !commander.attached || commander.busy || size === commander.size) return;
    const epoch = commander.epoch;
    commander.size = size;
    withCommanderProject(commander.attached, () => commanderApi("console_resize", cols, rows)).catch(() => {
      if (commander.epoch === epoch && commander.size === size) commander.size = null;
    });
  });
}

function writeCommander(data) {
  const id = commander.project?.id;
  if (!commanderIsOpen() || !id || commander.attached !== id || commander.busy || !data) return;
  const now = performance.now();
  if (now - commander.lastInput > 1200) commander.listenAfter = now + 180;
  commander.lastInput = now;
  clearTimeout(commander.listeningTimer);
  commander.listeningTimer = setTimeout(tickCommander, Math.max(0, commander.listenAfter - now));
  const epoch = commander.epoch;
  commander.pendingWrites++;
  commander.writeQueue = commander.writeQueue.then(async () => {
    if (epoch === commander.epoch && commander.attached === id) {
      await withCommanderProject(id, () => commanderApi("console_write", data));
    }
  }).catch(() => showToast("终端输入发送失败，请检查会话状态")).finally(() => {
    commander.pendingWrites--;
  });
}

async function withCommanderProject(id, action) {
  const route = await commanderApi("console_poll", commander.seq, 0);
  if (route?.project_id !== id || commander.project?.id !== id) {
    if (commander.project?.id === id) {
      commander.route = route?.project_id || null;
      commander.attached = null;
      renderCommander();
    }
    throw new Error("指挥席项目已变更");
  }
  return action();
}

/* ── 指挥席 · 聊天界面 ─────────────────────────────
   消息来自 chat.py 的事件流（window.pywebview.api.chat_poll）。模型输出一律用 textContent / DOM 节点拼出来，
   不把它当 HTML 解析。确认卡上没有默认聚焦的「允许」按钮，免得按一下回车就放行。 */
const chat = {open:false, bound:false, seq:0, epoch:0, polling:false, timer:0, draft:null, draftText:"",
  draftFrame:0, tools:new Map(), cards:new Map(), error:""};
const chatLog = () => $("chat-log");
function chatNode(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}
function chatInline(text, parent) {
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\(https?:\/\/[^)\s]+\))/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) parent.append(text.slice(last, match.index));
    const token = match[0];
    if (token[0] === "`") parent.append(chatNode("code", "", token.slice(1, -1)));
    else if (token[0] === "*") parent.append(chatNode("strong", "", token.slice(2, -2)));
    else {
      const split = token.indexOf("](");
      const link = chatNode("a", "", token.slice(1, split));
      link.href = token.slice(split + 2, -1);
      link.target = "_blank";
      link.rel = "noreferrer noopener";
      parent.append(link);
    }
    last = match.index + token.length;
  }
  if (last < text.length) parent.append(text.slice(last));
}
function chatMarkdown(text) {
  const out = document.createDocumentFragment();
  const parts = String(text).split(/^```([^\n]*)\n?/m);
  // split 带捕获组：偶数位是正文，之后每两项是（语言, 代码或正文）交替
  let inCode = false;
  for (let i = 0; i < parts.length; i++) {
    if (i % 2 === 1) { inCode = !inCode; continue; }
    const body = parts[i];
    if (!body) continue;
    if (inCode) {
      const pre = chatNode("pre", "chat-code");
      pre.append(chatNode("code", "", body.replace(/\n$/, "")));
      out.append(pre);
      continue;
    }
    let list = null, para = [];
    const flush = () => {
      if (para.length) {
        const p = chatNode("p");
        chatInline(para.join("\n"), p);
        out.append(p);
        para = [];
      }
    };
    for (const line of body.split("\n")) {
      const heading = /^(#{1,4})\s+(.*)$/.exec(line), item = /^\s*(?:[-*]|\d+[.)])\s+(.*)$/.exec(line);
      if (heading) {
        flush(); list = null;
        const h = chatNode("p", "chat-heading");
        chatInline(heading[2], h);
        out.append(h);
      } else if (item) {
        flush();
        const ordered = /^\s*\d/.test(line);
        if (!list || list.tagName !== (ordered ? "OL" : "UL")) { list = chatNode(ordered ? "ol" : "ul"); out.append(list); }
        const li = chatNode("li");
        chatInline(item[1], li);
        list.append(li);
      } else if (!line.trim()) { flush(); list = null; }
      else { list = null; para.push(line); }
    }
    flush();
  }
  return out;
}
function chatAppend(node) {
  const log = chatLog();
  const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 90;
  log.append(node);
  if (stick) log.scrollTop = log.scrollHeight;
  return node;
}
function chatScrollIfNear() {
  const log = chatLog();
  if (log.scrollHeight - log.scrollTop - log.clientHeight < 140) log.scrollTop = log.scrollHeight;
}
function chatNote(text, className = "") {
  return chatAppend(chatNode("p", "chat-note " + className, text));
}
function chatToolLabel(name, input) {
  const first = value => String(value || "").split("\n")[0];
  const short = (value, n = 72) => { value = first(value); return value.length > n ? value.slice(0, n) + "…" : value; };
  const file = value => String(value || "").split(/[\\/]/).pop();
  if (name === "Bash") {
    const command = first(input.command);
    const orch = /(?:^|\s|[\\/])orch(?:\.py)?\s+(dispatch|plan|run|review|wait|status|quota|doctor)\b/.exec(command);
    return [orch ? "调度" : "运行", short(command), !!orch];
  }
  if (name === "Read") return ["读取", file(input.file_path), false];
  if (name === "Write") return ["写入", file(input.file_path), false];
  if (name === "Edit" || name === "MultiEdit" || name === "NotebookEdit") return ["修改", file(input.file_path || input.notebook_path), false];
  if (name === "Glob" || name === "Grep") return ["搜索", short(input.pattern), false];
  if (name === "Task" || name === "Agent") return ["子代理", short(input.description || input.prompt), false];
  if (name === "TodoWrite") return ["更新任务清单", "", false];
  if (name === "WebFetch" || name === "WebSearch") return ["上网", short(input.url || input.query), false];
  return [name || "工具", "", false];
}
function chatInputText(name, input) {
  if (name === "Bash") return String(input.command || "") + (input.description ? "\n\n# " + input.description : "");
  if (name === "Write") return String(input.file_path || "") + "\n\n" + String(input.content ?? "");
  if (name === "Edit") {
    return String(input.file_path || "") + "\n\n" +
      String(input.old_string ?? "").split("\n").map(line => "- " + line).join("\n") + "\n" +
      String(input.new_string ?? "").split("\n").map(line => "+ " + line).join("\n");
  }
  return JSON.stringify(input, null, 2);
}
function chatTool(block) {
  const [verb, detail, isOrch] = chatToolLabel(block.name, block.input || {});
  const row = chatNode("details", "chat-tool" + (isOrch ? " is-orch" : ""));
  const summary = chatNode("summary");
  summary.append(chatNode("span", "chat-tool-verb", verb));
  if (detail) summary.append(chatNode("code", "", detail));
  summary.append(chatNode("span", "chat-tool-state", "进行中"));
  row.append(summary, chatNode("pre", "chat-code", chatInputText(block.name, block.input || {})));
  chat.tools.set(block.id, row);
  chatAppend(row);
}
function chatResolveCard(id, text, className) {
  const card = chat.cards.get(id);
  if (!card) return;
  chat.cards.delete(id);
  card.querySelectorAll("button,input,textarea").forEach(control => control.remove());
  card.querySelectorAll(".chat-actions,.chat-reason,.chat-options").forEach(node => node.remove());
  card.classList.add("is-resolved");
  card.append(chatNode("p", "chat-verdict " + (className || ""), text));
}
async function chatDecide(id, allow, message, answers) {
  const card = chat.cards.get(id);
  const project = commander.project?.id;
  card?.querySelectorAll("button").forEach(button => { button.disabled = true; });
  try {
    await withCommanderProject(project, () => commanderApi("chat_decide", id, allow, message || "", answers || null));
  } catch (e) {
    card?.querySelectorAll("button").forEach(button => { button.disabled = false; });
    showToast("这次回答没有送到 Claude，请再试一次");
  }
}
function chatApproval(event) {
  const card = chatNode("section", "chat-approval");
  card.tabIndex = -1;
  card.setAttribute("aria-label", "需要你确认：" + event.tool);
  card.append(chatNode("h4", "", "需要你确认 · " + chatToolLabel(event.tool, event.input || {})[0]));
  const about = event.description || event.title || (event.blocked_path ? "涉及路径：" + event.blocked_path : "");
  if (about) card.append(chatNode("p", "chat-approval-about", about));
  card.append(chatNode("pre", "chat-code", chatInputText(event.tool, event.input || {})));
  const reason = chatNode("label", "chat-reason", "拒绝的话，可以告诉 Claude 原因（可不填）");
  const input = chatNode("input");
  input.type = "text";
  input.maxLength = 500;
  reason.append(input);
  const actions = chatNode("div", "chat-actions");
  const deny = chatNode("button", "", "拒绝"), allow = chatNode("button", "btn-primary", "允许这一次");
  deny.type = allow.type = "button";
  deny.onclick = () => chatDecide(event.id, false, input.value);
  allow.onclick = () => chatDecide(event.id, true);
  actions.append(deny, allow);
  card.append(reason, actions);
  chat.cards.set(event.id, card);
  chatAppend(card);
  chatLog().scrollTop = chatLog().scrollHeight;
}
function chatQuestion(event) {
  const card = chatNode("section", "chat-approval chat-question");
  card.tabIndex = -1;
  card.append(chatNode("h4", "", "Claude 想问你"));
  const fields = [];
  for (const question of event.questions || []) {
    const group = chatNode("fieldset", "chat-options");
    group.append(chatNode("legend", "", question.question || ""));
    const name = "chat-q-" + event.id + "-" + fields.length;
    const controls = [];
    for (const option of question.options || []) {
      const label = chatNode("label");
      const box = chatNode("input");
      box.type = question.multiSelect ? "checkbox" : "radio";
      box.name = name;
      box.value = option.label || "";
      label.append(box, chatNode("span", "", option.label || ""));
      if (option.description) label.append(chatNode("small", "", option.description));
      group.append(label);
      controls.push(box);
    }
    const other = chatNode("input", "chat-other");
    other.type = "text";
    other.placeholder = "其他（自己写）";
    other.maxLength = 500;
    other.setAttribute("aria-label", "其他回答");
    group.append(other);
    card.append(group);
    fields.push({question, controls, other});
  }
  const actions = chatNode("div", "chat-actions");
  const skip = chatNode("button", "", "先不回答"), send = chatNode("button", "btn-primary", "回答");
  skip.type = send.type = "button";
  skip.onclick = () => chatDecide(event.id, false, "用户暂时不想回答这个问题");
  send.onclick = () => {
    const answers = {};
    for (const {question, controls, other} of fields) {
      const picked = controls.filter(control => control.checked).map(control => control.value);
      const typed = other.value.trim();
      const value = typed ? (question.multiSelect ? [...picked, typed].join(", ") : typed) : picked.join(", ");
      if (!value) { showToast("还有问题没有选"); return; }
      answers[question.question] = value;
    }
    chatDecide(event.id, true, "", answers);
  };
  actions.append(skip, send);
  card.append(actions);
  chat.cards.set(event.id, card);
  chatAppend(card);
  chatLog().scrollTop = chatLog().scrollHeight;
}
function chatDropDraft() {
  cancelAnimationFrame(chat.draftFrame);
  chat.draftFrame = 0;
  chat.draft?.remove();
  chat.draft = null;
  chat.draftText = "";
}
function renderChatEvent(event) {
  $("chat-empty")?.remove();
  if (event.type === "user") {
    chatDropDraft();
    chatAppend(chatNode("div", "chat-msg chat-user", event.text));
    chatLog().scrollTop = chatLog().scrollHeight;
  } else if (event.type === "delta") {
    if (!chat.draft) chat.draft = chatAppend(chatNode("div", "chat-msg chat-claude is-draft"));
    chat.draftText += event.text;
    if (!chat.draftFrame) chat.draftFrame = requestAnimationFrame(() => {
      chat.draftFrame = 0;
      if (!chat.draft) return;
      chat.draft.replaceChildren(chatMarkdown(chat.draftText));
      chatScrollIfNear();
    });
  } else if (event.type === "assistant") {
    chatDropDraft();
    for (const block of event.blocks || []) {
      if (block.type === "text") chatAppend(chatNode("div", "chat-msg chat-claude")).append(chatMarkdown(block.text));
      else if (block.type === "tool_use") chatTool(block);
    }
  } else if (event.type === "tool_result") {
    const row = chat.tools.get(event.tool_use_id);
    if (row) {
      chat.tools.delete(event.tool_use_id);
      row.classList.toggle("is-error", !!event.is_error);
      row.querySelector(".chat-tool-state").textContent = event.is_error ? "出错" : "完成";
      if (event.text) row.append(chatNode("pre", "chat-code chat-tool-output", event.text));
    }
  } else if (event.type === "approval") chatApproval(event);
  else if (event.type === "question") chatQuestion(event);
  else if (event.type === "approval_done") {
    if (event.behavior === "allow") chatResolveCard(event.id, event.answers ? "已回答" : "已允许这一次", "is-allow");
    else if (event.behavior === "deny") chatResolveCard(event.id, "已拒绝" + (event.message ? "：" + event.message : ""), "is-deny");
    else chatResolveCard(event.id, "已取消", "");
  } else if (event.type === "result") {
    chatDropDraft();
    for (const row of chat.tools.values()) row.querySelector(".chat-tool-state").textContent = "已结束";
    chat.tools.clear();
    if (event.is_error && event.text) chatNote(event.text, "is-error");
  } else if (event.type === "note") chatNote(event.text);
  else if (event.type === "error") { chat.error = event.text; chatNote(event.text, "is-error"); }
  else if (event.type === "init" && event.model) chatNote("已连接 Claude · " + event.model);
  else if (event.type === "exit") { chatDropDraft(); chatNote("会话已结束"); }
}
function resetCommanderChat() {
  chat.epoch++;
  chat.seq = 0;
  chat.error = "";
  chatDropDraft();
  chat.tools.clear();
  chat.cards.clear();
  const empty = chatNode("p", "chat-note", "说出你的需求。Claude 会按项目里 CLAUDE.md 的流程出方案、派活和验收；需要你确认的操作会在这里等你点。");
  empty.id = "chat-empty";
  chatLog().replaceChildren(empty);
}
function scheduleChatPoll(delay = 0) {
  clearTimeout(chat.timer);
  if (chat.open && commanderIsOpen() && hasCommanderBridge() && commander.project && !chat.polling && !document.hidden) {
    chat.timer = setTimeout(pollChat, delay);
  }
}
async function pollChat() {
  if (chat.polling || commander.kind !== "chat") return;
  chat.polling = true;
  const epoch = chat.epoch, project = commander.project?.id;
  let delay = 30;
  try {
    const result = await commanderApi("chat_poll", chat.seq, 800);
    if (epoch !== chat.epoch || project !== commander.project?.id) return;
    if (!result.chat || result.project_id !== project) { delay = 500; return; }
    if (result.reset) {
      resetCommanderChat();
      for (const event of result.events) renderChatEvent(event);
      chat.seq = result.seq;
      return;
    }
    for (const event of result.events) renderChatEvent(event);
    chat.seq = result.seq;
    if (result.state === "exited") delay = 600;
  } catch (e) {
    delay = 900;
  } finally {
    chat.polling = false;
    scheduleChatPoll(delay);
  }
}
async function sendChat(text) {
  text = String(text || "").trim();
  const project = commander.project?.id;
  if (!text || !project || commander.attached !== project) return false;
  try {
    await withCommanderProject(project, () => commanderApi("chat_send", text));
    commander.lastInput = performance.now();
    return true;
  } catch (e) {
    showToast("消息没有发出去，请检查会话状态");
    return false;
  }
}
function growChatInput() {
  const input = $("chat-input");
  input.style.height = "auto";
  input.style.height = Math.min(168, input.scrollHeight + 2) + "px";
}
function paintChatControls() {
  const working = ["responding","awaiting_approval"].includes(commander.state);
  $("chat-stop").hidden = commander.state !== "responding";
  $("chat-send").disabled = commander.attached !== commander.project?.id || commander.state === "starting";
  $("chat-input").placeholder = working ? "Claude 正在处理，也可以现在补充说明…" : "给 Claude 发消息（Enter 发送，Shift+Enter 换行）";
}
function openCommanderChat() {
  if (!chat.bound) {
    chat.bound = true;
    const form = $("chat-form"), input = $("chat-input");
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const text = input.value;
      if (!text.trim()) return;
      input.value = "";
      growChatInput();
      if (!await sendChat(text)) { input.value = text; growChatInput(); }
    });
    input.addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    input.addEventListener("input", growChatInput);
    $("chat-stop").onclick = () => commanderApi("chat_interrupt").catch(() => showToast("没能打断，请再试一次"));
    resetCommanderChat();
  }
  if (!chat.open) {
    chat.open = true;
    scheduleChatPoll();
  }
}

function scheduleCommanderPoll(delay = 0) {
  clearTimeout(commander.pollTimer);
  if (commanderIsOpen() && desktopUI && hasCommanderBridge() && commander.project &&
      !commander.polling && !commander.busy && !document.hidden) {
    commander.pollTimer = setTimeout(pollCommander, delay);
  }
}

async function pollCommander() {
  const project = commander.project;
  if (!project || !commanderIsOpen() || commander.polling || commander.busy) return;
  commander.polling = true;
  let delay = 40;
  let epoch = commander.epoch;
  try {
    const summary = commanderSession(project.id);
    if (summary?.started_at && commander.session && commander.session !== summary.started_at &&
        commander.session !== project.id) {
      resetCommanderStream();
      epoch = commander.epoch;
    }
    const result = await commanderApi("console_poll", commander.seq, 400);
    if (epoch !== commander.epoch || project.id !== commander.project?.id) return;
    if (!result) throw new Error("终端连接断开");
    commander.error = "";
    commander.route = result.project_id;
    commander.available = result?.available ?? null;
    commander.reason = result?.reason || "";
    if (result?.project_id !== project.id) {
      commander.attached = null;
      if (summary?.alive && result.available && commander.attachAttempt !== summary.started_at) {
        commander.attachAttempt = summary.started_at;
        await commanderApi("console_start", project.id);
        delay = 80;
      } else {
        if (summary?.state) setCommanderState(summary.state);
        delay = 400;
      }
      return;
    }
    const oldSeq = commander.seq;
    if (Number.isFinite(result.seq) && result.seq < oldSeq) {
      resetCommanderStream();
      epoch = commander.epoch;
      return;
    }
    if (result.available && (result.state !== "exited" || result.seq > 0 || summary?.started_at)) {
      commander.attached = project.id;
      commander.session = summary?.started_at || commander.session || project.id;
      commander.kind = result.kind || "terminal";
      setCommanderState(result.state);
      renderCommander();
      if (commander.kind === "chat") {
        if (result.state !== "exited") openCommanderChat();
        scheduleChatPoll();
      } else if (result.state !== "exited" || result.data) {
        await openCommanderTerminal();
        if (epoch !== commander.epoch) return;
        if (result.data) commander.term.write(result.data);
        scheduleCommanderFit();
      }
    } else if (result.available && result.state === "exited" && commander.state === "starting") {
      commander.error = "Claude 会话未启动";
      setCommanderState("exited");
    }
    if (Number.isFinite(result.seq)) commander.seq = result.seq;
    if (!commander.attached || result.state === "exited") delay = 400;
  } catch (e) {
    if (epoch === commander.epoch) commander.error = e.message || "终端连接断开";
    delay = 900;
  } finally {
    commander.polling = false;
    tickCommander();
    scheduleCommanderPoll(delay);
  }
}

async function runCommanderAction(method, resume) {
  const project = commander.project;
  if (!project || !hasCommanderBridge() || commander.busy) return;
  commander.busy = true;
  const external = method === "console_external";
  const before = commander.state;
  try {
    await commander.writeQueue;
    if (project.id !== commander.project?.id) return;
    if (!external) {
      commander.error = commander.reason = "";
      commander.available = null;
      commander.announced = false;
      commander.session = method === "console_stop" ? (commander.session || project.id) : null;
      resetCommanderStream();
      setCommanderState(method === "console_stop" ? null : "starting");
    }
    renderCommander();
    if (external && state.projectId !== project.id) throw new Error("请先切回指挥席所绑定的项目");
    const result = method === "console_start" ? await commanderApi(method, project.id, resume ?? null)
      : external ? await commanderApi(method)
      : await withCommanderProject(project.id, () => method === "console_restart" ? commanderApi(method, resume) : commanderApi(method));
    if (project.id !== commander.project?.id) return;
    if (result?.available === false) {
      commander.available = false;
      commander.reason = result.reason || "终端引擎不可用";
      setCommanderState(null);
    } else if (method === "console_stop" || commander.cancelStart) {
      if (method !== "console_stop") await withCommanderProject(project.id, () => commanderApi("console_stop"));
      commander.session ||= project.id;
      setCommanderState("exited");
    }
  } catch (e) {
    if (project.id !== commander.project?.id) return;
    if (external) showToast(e.message || "打开终端失败，请确认 Claude Code CLI 已安装");
    else {
      if (method === "console_start" && /找不到 claude|未找到 claude|not found|PATH/i.test(e.message)) {
        commander.available = false;
        commander.reason = e.message;
      } else commander.error = e.message || "桌面操作失败";
      setCommanderState(before);
    }
  } finally {
    commander.busy = false;
    commander.cancelStart = false;
    renderCommander();
    scheduleCommanderPoll();
  }
}

function tickCommander() {
  renderCommander();
  tickCharacters();
}

function paintCommanderCharacter(bay) {
  const live = commanderDisplayState();
  const finished = commander.doneUntil > Date.now();
  const focused = commanderFocused() && commanderIsOpen();
  const dispatching = state.runs.some(run => ["running","queued"].includes(run.status));
  const pose = live === "awaiting_approval" || live === "responding" ? "working"
    : finished ? "done" : bay.view.state;
  const signal = live === "awaiting_approval" || live === "responding" || live === "listening"
    ? live : focused ? "focused" : "";
  for (const el of [bay.el, bay.badge]) {
    if (signal) el.dataset.console = signal;
    else delete el.dataset.console;
    el.dataset.state = pose;
  }
  bay.light.classList.toggle("is-working", pose === "working");
  bay.indicator.textContent = live === "awaiting_approval" ? "◆" : CHAR_GLYPH[pose];
  const label = live === "awaiting_approval" ? "等你确认"
    : live === "responding" && !dispatching ? "回应中 · " + commanderElapsed(commander.responseAt || Date.now())
    : live === "listening" ? "倾听中" : finished ? "待命" : "";
  if (label && bay.status.textContent !== label) bay.status.textContent = label;
  if (live === "awaiting_approval") bay.bubble.textContent = commanderLines.awaiting_approval;
  else if (commander.bubbleUntil > Date.now() && live !== "listening") bay.bubble.textContent = commander.bubble;
  if (bay.commanderPose !== pose) {
    bay.commanderPose = pose;
    showPortrait(bay, pose);
    if (commanderWindow) {
      const avatarToken = ++commander.avatarToken;
      portrait("claude", pose).then(url => {
        if (avatarToken !== commander.avatarToken) return;
        const avatar = $("commander-avatar");
        if (url) avatar.src = url;
        avatar.hidden = !url;
      });
    }
  }
}

function bindCommander() {
  document.body.classList.toggle("commander-window", commanderWindow);
  const readHandoff = key => {
    try { return JSON.parse(lsGet(key)); } catch (e) { return null; }
  };
  if (commanderWindow) {
    commander.handoff = readHandoff("orch.commanderTransfer");
    try {
      commander.handoff ||= JSON.parse(sessionStorage.getItem("orch.commanderProject"));
      commander.pinned = !!commander.handoff && sessionStorage.getItem("orch.commanderPinned") === "1";
    } catch (e) {}
    lsSet("orch.commanderTransfer", "null");
    lsSet("orch.commanderDetachedProject", "null");
  }
  setCommanderWidth(commander.settings.console_width);
  const toggle = async () => {
    if (commanderBlocked()) return;
    if (commander.detached) {
      try {
        await commanderApi("dock_console_window");
      } catch (e) { showToast("收回主窗失败，请重试"); }
    } else setCommanderOpen(!commander.open, true);
  };
  $("commander-toggle").onclick = toggle;
  $("commander-hide").onclick = () => setCommanderOpen(false);
  $("commander-follow-current").onclick = followCommanderCurrent;
  $("commander-window").onclick = async () => {
    const button = $("commander-window");
    button.disabled = true;
    try {
      if (commanderWindow) {
        await commanderApi("dock_console_window");
        lsSet("orch.commanderDock", String(Date.now()));
      } else {
        lsSet("orch.commanderTransfer", JSON.stringify(commander.project));
        await commanderApi("open_console_window");
        commander.detached = true;
        lsSet("orch.commanderOpen", "1");
        setCommanderOpen(false, false, false);
      }
    } catch (e) {
      if (!commanderWindow) lsSet("orch.commanderTransfer", "null");
      showToast(commanderWindow ? "收回主窗失败，请重试" : "打开独立指挥席失败，请重试");
    } finally {
      button.disabled = false;
    }
  };
  const dock = () => {
    if (commanderWindow) return;
    commander.detached = false;
    const project = readHandoff("orch.commanderDetachedProject");
    lsSet("orch.commanderDetachedProject", "null");
    if (project) {
      commander.held = project.id !== state.projectId;
      setCommanderProject(project);
    }
    setCommanderOpen(true);
  };
  window.addEventListener("storage", event => { if (event.key === "orch.commanderDock") dock(); });
  $("commander-pin").onclick = async () => {
    const pinned = await callDesk("toggle_pin");
    if (pinned != null) setPin(pinned);
  };
  $("commander-lock").onclick = () => {
    commander.pinned = !commander.pinned;
    commander.held = false;
    try { sessionStorage.setItem("orch.commanderPinned", commander.pinned ? "1" : "0"); } catch (e) {}
    syncCommanderProject(commanderProject(), false);
  };
  $("commander-external").onclick = () => runCommanderAction("console_external");
  const restartDialog = $("commander-restart-dialog");
  $("commander-restart").onclick = () => {
    restartDialog.returnValue = "";
    restartDialog.showModal();
  };
  restartDialog.addEventListener("close", () => {
    if (restartDialog.returnValue !== "confirm") $("commander-restart").focus();
  });
  $("commander-restart-cancel").onclick = () => restartDialog.close();
  $("commander-restart-confirm").onclick = () => {
    restartDialog.close("confirm");
    runCommanderAction("console_restart", false);
  };
  $("commander-cancel-start").onclick = () => {
    if (commander.busy) {
      commander.cancelStart = true;
      renderCommander();
    } else runCommanderAction("console_stop");
  };
  $("commander-chips").onclick = event => {
    const button = event.target.closest("button[data-command]");
    if (!button || button.disabled) return;
    if (commander.kind === "chat") {
      if (button.hasAttribute("data-submit")) sendChat(button.dataset.command);
      else {
        const input = $("chat-input");
        input.value = button.dataset.command;
        growChatInput();
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      }
      return;
    }
    if (!commander.term) return;
    commander.term.focus();
    if (button.hasAttribute("data-submit") && button.dataset.command === "/compact") {
      writeCommander("/compact\r");
    } else {
      commander.term.paste(button.dataset.command);
      if (button.hasAttribute("data-submit")) writeCommander("\r");
    }
  };
  document.addEventListener("keydown", event => {
    if (!event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
        (event.code !== "Backquote" && event.key !== "`") || document.querySelector("dialog[open]")) return;
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat && !commanderWindow) toggle();
  }, true);
  commanderPane.addEventListener("focusin", tickCommander);
  commanderPane.addEventListener("focusout", () => setTimeout(tickCommander, 0));
  document.addEventListener("visibilitychange", () => {
    commander.size = null;
    scheduleCommanderPoll();
    scheduleChatPoll();
    scheduleCommanderFit();
  });
  new ResizeObserver(scheduleCommanderFit).observe($("commander-term"));
  const grip = $("commander-resize");
  let drag = null;
  grip.onpointerdown = event => {
    if (!desktopUI || event.button !== 0) return;
    drag = {x:event.clientX, width:commander.width};
    grip.setPointerCapture(event.pointerId);
  };
  grip.onpointermove = event => {
    if (drag) setCommanderWidth(drag.width + event.clientX - drag.x);
  };
  grip.onlostpointercapture = () => {
    if (!drag) return;
    drag = null;
    saveCommanderWidth();
  };
  grip.onkeydown = event => {
    const steps = {ArrowLeft:-16, ArrowRight:16, Home:360 - commander.width, End:640 - commander.width};
    if (!desktopUI || !Object.hasOwn(steps, event.key)) return;
    event.preventDefault();
    setCommanderWidth(commander.width + steps[event.key]);
    saveCommanderWidth();
  };
  $("settings-menu-item").onclick = openSettings;
  $("settings-form").onsubmit = submitSettings;
  $("theme-toggle").onclick = toggleTheme;
  $("tier-guide-toggle").onclick = event => {
    const panel = $("tier-guide");
    setExpanded(panel, event.currentTarget, panel.inert);
  };
  $("settings-form").elements.namedItem("auto_model").onchange = event => {
    $("auto-model-off").toggleAttribute("data-collapsed", event.target.checked);
    $("auto-model-off").inert = event.target.checked;
    if (event.target.checked) animateUI($("auto-model-help"), [{opacity:.55},{opacity:1}], 180, "--ease-out");
    if (!reduced) {
      event.target.animate([{transform:"scaleX(1)"},{transform:"scaleX(1.12)",offset:.55},{transform:"scaleX(1)"}],
        {duration:180,easing:"cubic-bezier(.2,.9,.3,1.1)",pseudoElement:"::after",composite:"add"});
    }
  };
  $("settings-form").elements.namedItem("console_width").oninput = event => {
    $("settings-width").value = event.target.value + " px";
  };
  $("settings-cancel").onclick = () => $("settings-dialog").close();
  $("settings-dialog").addEventListener("close", () => $("more-toggle").focus());
  $("settings-dialog").addEventListener("cancel", event => {
    if ($("settings-save").disabled) event.preventDefault();
  });
  renderCommander();
}

