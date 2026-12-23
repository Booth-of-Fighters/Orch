(() => {
  "use strict";

  const host = window.orchHost;
  const desktop = !!host && typeof host.call === "function" && typeof host.onEvent === "function";
  const root = $("harness"), main = $("harness-main"), grid = $("harness-board-grid");
  const permissionDialog = $("harness-permission-dialog");
  const members = [
    {agent:"claude", label:"Claude", portrait:"claude", initials:"CL"},
    {agent:"gemini", label:"Gemini", portrait:"gemini", initials:"GM"},
    {agent:"codex", label:"Codex", portrait:"chatgpt", initials:"GP"},
    {agent:"deepseek", label:"DeepSeek", portrait:"deepseek", initials:"DS"}
  ];
  const labels = {
    sleeping:"待命", starting:"正在启动", ready:"就绪", responding:"回应中",
    awaiting_approval:"等你确认", exited:"会话已结束"
  };
  const cliNames = {claude:"Claude", codex:"ChatGPT (Codex)", agy:"Gemini (agy)", dsh:"DeepSeek (dsh)"};
  const FOLDS = ["text", "code", "all"];
  const WINDOW = 200;             // 长对话先画最近这么多条，往上翻再补
  let fold = FOLDS.includes(lsGet("orch.fold")) ? lsGet("orch.fold") : "code";
  const modelSources = {cli:"CLI 实报", config:"项目配置", builtin:"内置", recent:"最近"};
  const readTool = /^(?:read(?:_?file)?|grep|glob|list(?:_?(?:files|directory|dir))?)$/i;
  const shellTool = /^(?:bash|shell|exec_command|run_shell_command|local_shell)$/i;
  const editTool = /^(?:edit|write|multiedit|notebookedit|apply_patch|write_file|replace|edit_file)$/i;
  const turnHint = "这个 CLI 现在按单轮运行，不逐条弹确认；按它自己的沙箱规则执行，可以随时停止。";
  const maxAttachments = 8, maxAttachmentBytes = 20 * 1024 * 1024;
  const tooManyAttachments = "一次最多 8 个附件";
  const oversizedAttachment = "单个文件不能超过 20 MB";
  const sessions = new Map();
  const gridToggle = $("harness-grid-toggle");
  let projectId = "", commanderId = "claude", selection = "", boardSelection = "";
  let focused = false, boardOpen = false, roster = null, modal = null, modelPicker = null, layoutKey = "";

  function el(tag, className = "", value) {
    const node = document.createElement(tag);
    node.className = className;
    if (value != null) node.textContent = value;
    return node;
  }

  function button(label, click, className) {
    const node = el("button", className, label);
    node.type = "button";
    node.onclick = click;
    return node;
  }

  function member(agent) {
    const known = members.find(item => item.agent === agent);
    const configured = state.workflow?.nodes?.find(item => item.key === agent);
    if (known) return {...known, label:configured?.label || known.label};
    return {agent, label:configured?.label || agent, initials:agent.slice(0, 2).toUpperCase()};
  }

  function session(agent) {
    if (!sessions.has(agent)) sessions.set(agent, {
      agent, project:projectId, state:"sleeping", permission:"ask", protocol:"stream", seq:0,
      model:null, selected:null, defaultModel:null, modelVersion:0,
      entries:[], views:new Map(), pending:new Map(), tools:new Map(), draft:"", stream:null, read:null,
      attachments:[], uploadQueue:[], uploading:false,
      inbox:[], statusVersion:0, permissionVersion:0, revision:0, doneUntil:0
    });
    return sessions.get(agent);
  }

  function current(s) {
    return !!projectId && s.project === projectId && sessions.get(s.agent) === s;
  }

  function writable(s) {
    return desktop && current(s) && !!roster?.has(s.agent);
  }

  async function call(method, params) {
    const result = await host.call(method, params);
    if (result === false || result?.ok === false) throw new Error(result?.message || result?.error || "操作未完成，请重试");
    return result;
  }

  function rpc(s, method, params = {}) {
    return call(method, {project:s.project, agent:s.agent, ...params});
  }

  function report(error, persistent = false) {
    const message = String(error?.message || error || "连接失败，请重试");
    if (persistent) {
      $("harness-feedback").textContent = message;
      $("harness-feedback").hidden = false;
    } else showToast(message);
  }

  function status(s) {
    if (!desktop) {
      const pose = state.characters?.[member(s.agent).portrait]?.state;
      return {working:"responding", done:"ready", failed:"exited"}[pose] || "sleeping";
    }
    return s.pending.size ? "awaiting_approval" : s.state;
  }

  const busy = s => ["starting","responding","awaiting_approval"].includes(status(s));
  const clock = ms => {
    const t = Math.max(0, Math.floor(ms / 1000));
    return String(Math.floor(t / 60)).padStart(2, "0") + ":" + String(t % 60).padStart(2, "0");
  };
  setInterval(() => {
    for (const s of sessions.values()) if (status(s) === "responding") paintSession(s);
  }, 1000);

  function paint(view) {
    const {s} = view;
    const name = member(s.agent).label, phase = status(s);
    const active = writable(s);
    view.name.textContent = name;
    view.head.dataset.state = phase;
    view.head.dataset.exit = s.exitCode ? "bad" : "";
    view.state.textContent = labels[phase] || labels.sleeping;
    if (!desktop) return;
    view.protocol.hidden = s.protocol !== "turn";
    const fullPermission = s.permission === "full";
    view.form.dataset.permission = s.permission;
    view.permissionLabel.textContent = s.changingPermission ? "切换中…" : fullPermission ? "完全权限：开" : "完全权限：关";
    view.permission.title = fullPermission
      ? "完全权限已开：改文件、跑命令不再询问。点击关闭"
      : "完全权限已关：改文件、跑命令前会先问你。点击开启";
    view.permission.setAttribute("aria-checked", String(fullPermission));
    view.permission.setAttribute("aria-disabled", String(!!(s.changingPermission || s.changingModel)));
    paintModel(view, active);
    view.form.hidden = !active;
    const {target, text} = route(s);
    const running = busy(target);
    const recipient = member(target.agent).label;
    const full = running
      ? status(target) === "awaiting_approval"
        ? "先处理上面的确认卡；也可以接着写，发送时会排进下一条"
        : recipient + " 正在处理，可以接着写，发送时会排进下一条"
      : "给 " + recipient + " 下达指令（Enter 发送，Shift+Enter 换行）";
    view.input.placeholder = running ? full : "给 " + recipient + (view.compact ? " 发消息…" : " 发消息（Enter 发送）");
    view.input.title = full;
    view.send.textContent = running ? "排进下一条" : "发送";
    view.send.title = running ? "等本轮回应完再发（Enter）" : "发送（Enter）";
    const hasMessage = !!(text || s.attachments.length);
    view.send.disabled = !hasMessage || !!(s.uploading || s.sending || target.sending || target.changingModel);
    view.interrupt.hidden = !running || !hasMessage;
    view.interrupt.disabled = view.send.disabled;
    view.stop.hidden = !busy(s);
    view.stop.disabled = !!s.stopping;
    view.end.hidden = !active || phase !== "ready";
    view.end.disabled = !!s.ending;
    view.state.textContent = phase === "responding" && s.since
      ? labels.responding + " · " + clock(Date.now() - s.since)
      : phase === "exited" && s.exitCode ? "会话中断" : labels[phase] || labels.sleeping;
    view.empty.hidden = s.entries.length > 0 || !active;
    view.emptyTitle.textContent = name + " 待命中";
    view.emptyWelcome.hidden = view.compact || s.agent !== commanderId || phase !== "sleeping";
    view.unavailable.hidden = !projectId || active || roster === null;
  }

  function paintSession(s) {
    if (sessions.get(s.agent) !== s) return;
    for (const view of s.views.values()) paint(view);
  }

  function nearBottom(log) {
    return log.scrollHeight - log.clientHeight - log.scrollTop < 56;
  }

  function showLatest(view) {
    if (!view.log || !view.panel.isConnected || !view.log.clientHeight) return;
    const pending = [...view.s.pending.values()].pop();
    const card = pending && view.nodes.get(pending);
    if (card) revealCard(view.log, card);
    else view.log.scrollTop = view.log.scrollHeight;
  }

  // 确认卡比可视区高时对齐底部：按钮比标题更要紧
  function revealCard(log, card) {
    const box = log.getBoundingClientRect(), rect = card.getBoundingClientRect();
    log.scrollTop += rect.height > box.height - 16 ? rect.bottom - box.bottom + 8 : rect.top - box.top - 8;
  }

  function makeView(s, compact) {
    const panel = el("section", compact ? "harness-session glass" : "harness-session");
    panel.dataset.agent = s.agent;
    const head = el("header", "harness-head");
    head.tabIndex = -1;
    const heading = el("h3", "harness-name"), indicator = el("span", "harness-state");
    indicator.append(el("span", "harness-dot"));
    indicator.firstChild.setAttribute("aria-hidden", "true");
    const stateText = el("span");
    indicator.append(stateText);
    const tools = el("div", "harness-head-tools");
    head.append(heading, indicator, tools);
    panel.append(head);
    const view = {s, compact, panel, head, name:heading, state:stateText, nodes:new Map(), size:WINDOW};
    if (desktop) {
      view.protocol = el("span", "harness-protocol", "回合模式");
      view.protocol.dataset.hint = turnHint;
      view.protocol.setAttribute("aria-label", "回合模式：" + turnHint);
      view.protocol.tabIndex = 0;
      view.model = button("", () => toggleModelPicker(view), "harness-model");
      view.model.setAttribute("aria-haspopup", "listbox");
      view.model.setAttribute("aria-expanded", "false");
      view.modelLabel = el("span", "harness-model-label");
      const chevron = el("span", "", "▾");
      chevron.setAttribute("aria-hidden", "true");
      view.model.append(view.modelLabel, chevron);
      view.end = button("结束会话", () => stop(s), "harness-end");
      view.end.title = "结束这个成员的进程、释放内存；再发消息会自动继续上次对话";
      tools.append(view.model, view.protocol, view.end);
      view.empty = el("div", "harness-empty");
      view.emptyTitle = el("strong");
      view.emptyWelcome = el("p", "harness-welcome", "想先和谁开工？直接写需求，或用 @ 点名 (ง •̀_•́)ง");
      view.empty.append(view.emptyTitle, el("p", "", "发第一条消息时才会启动，不提前占内存。"), view.emptyWelcome);
      view.unavailable = el("p", "harness-empty", "此项目未配置这个成员的对话。");
      view.log = el("div", "harness-log");
      view.log.tabIndex = 0;
      view.log.setAttribute("role", "log");
      view.log.setAttribute("aria-label", member(s.agent).label + " 对话记录");
      view.log.append(view.empty, view.unavailable);
      view.form = el("form", "harness-compose");
      view.permission = button("", () => askPermission(s, view.permission), "harness-permission");
      view.permission.setAttribute("role", "switch");
      view.permission.setAttribute("aria-label", member(s.agent).label + " 的完全权限");
      const track = el("span", "harness-permission-track");
      track.setAttribute("aria-hidden", "true");
      view.permissionLabel = el("span");
      view.permission.append(track, view.permissionLabel);
      view.input = el("textarea");
      view.input.rows = 1;
      view.input.setAttribute("aria-label", "给 " + member(s.agent).label + " 发消息");
      view.input.value = s.draft;
      view.input.oninput = () => {
        s.draft = view.input.value;
        for (const other of s.views.values()) {
          if (other !== view) other.input.value = s.draft;
        }
        paintSession(s);
        updateBays();
      };
      view.input.onfocus = view.input.onblur = () => queueMicrotask(updateBays);
      view.input.onkeydown = event => {
        if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        send(s);
      };
      view.send = button("发送", null, compact ? "harness-send" : "btn-primary");
      view.send.type = "submit";
      view.interrupt = button("打断并改口", () => send(s, true));
      view.interrupt.title = "中止当前回应，立刻改发这段指令";
      view.stop = button("停止", () => interrupt(s), "danger");
      view.stop.title = "中止本轮回应，会话保留";
      const actions = el("div", "harness-actions");
      actions.append(view.stop, view.interrupt, view.send);
      mountAttachments(view);
      const inputRow = el("div", "harness-input-row");
      inputRow.append(view.attach, view.input);
      view.form.append(inputRow, view.permission, actions);
      view.form.onsubmit = event => { event.preventDefault(); send(s); };
      panel.append(view.log, view.form);
    }
    view.zoom = button(compact ? "⤢" : "← 返回四栏", () => compact ? zoom(view) : closeZoom(), "harness-zoom");
    view.zoom.title = compact ? "放大对话" : "返回四栏";
    view.zoom.setAttribute("aria-label", view.zoom.title);
    if (compact) {
      head.ondblclick = event => { if (!event.target.closest("button")) zoom(view); };
    }
    tools.append(view.zoom);
    s.views.set(compact ? "board" : "main", view);
    if (desktop) {
      paintAttachments(s);
      fillLog(view);
    }
    paint(view);
    return view;
  }

  function attachmentIcon(path) {
    const svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const shape = document.createElementNS(SVGNS, "path");
    shape.setAttribute("d", path);
    svg.append(shape);
    return svg;
  }

  function mountAttachments(view) {
    const {s, panel, form, input} = view;
    const picker = el("input");
    picker.type = "file";
    picker.multiple = true;
    picker.hidden = true;
    picker.onchange = () => {
      addAttachments(s, Array.from(picker.files));
      picker.value = "";
    };
    view.attach = button("", () => picker.click(), "harness-attach");
    view.attach.setAttribute("aria-label", "添加图片或文件");
    view.attach.title = "添加图片或文件";
    view.attach.append(attachmentIcon("M9 13.5l6-6a2 2 0 0 1 3 3l-8 8a4 4 0 0 1-6-6l9-9"));
    view.attachments = el("div", "harness-attachments harness-attachment-draft");
    view.uploadStatus = el("span", "harness-upload-status", "正在添加附件…");
    view.uploadStatus.setAttribute("role", "status");
    form.append(picker, view.attachments);
    input.onpaste = event => {
      const clipboard = event.clipboardData;
      if (!clipboard) return;
      const files = clipboard.files.length ? Array.from(clipboard.files) :
        Array.from(clipboard.items, item => item.getAsFile());
      const images = files.filter(file => file?.type.startsWith("image/"));
      if (!images.length) return;
      event.preventDefault();
      addAttachments(s, images);
    };

    const hint = el("div", "harness-drop-hint", "松开即可添加");
    hint.setAttribute("aria-hidden", "true");
    hint.hidden = true;
    panel.append(hint);
    let depth = 0;
    const hasFiles = event => Array.from(event.dataTransfer?.types || []).includes("Files");
    panel.ondragenter = event => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      if (writable(s)) {
        depth += 1;
        hint.hidden = false;
      }
    };
    panel.ondragover = event => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = writable(s) ? "copy" : "none";
    };
    panel.ondragleave = () => {
      depth = Math.max(0, depth - 1);
      if (!depth) hint.hidden = true;
    };
    panel.ondrop = event => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth = 0;
      hint.hidden = true;
      addAttachments(s, Array.from(event.dataTransfer.files));
    };
  }

  function readAttachment(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(",") + 1));
      reader.onerror = () => reject(new Error("无法读取附件，请重新选择"));
      reader.readAsDataURL(file);
    });
  }

  async function addAttachments(s, files) {
    if (!writable(s)) return;
    const available = maxAttachments - s.attachments.length - s.uploadQueue.length;
    const accepted = [];
    let oversized = false, exceeded = false;
    for (const file of files) {
      if (file.size > maxAttachmentBytes) oversized = true;
      else if (accepted.length >= available) exceeded = true;
      else accepted.push(file);
    }
    if (oversized || exceeded) {
      showToast([oversized && oversizedAttachment, exceeded && tooManyAttachments].filter(Boolean).join(" · "));
    }
    if (!accepted.length) return;
    s.uploadQueue.push(...accepted);
    if (s.uploading) return;
    s.uploading = true;
    paintAttachments(s);
    paintSession(s);
    while (current(s) && s.uploadQueue.length) {
      const file = s.uploadQueue[0];
      try {
        const data = await readAttachment(file);
        if (!current(s)) return;
        const {attachment} = await rpc(s, "harness.upload", {name:file.name, mime:file.type, data});
        if (!current(s)) return;
        s.attachments.push(attachment);
      } catch (error) {
        if (current(s)) report(error);
      }
      s.uploadQueue.shift();
      paintAttachments(s);
    }
    s.uploading = false;
    paintAttachments(s);
    paintSession(s);
  }

  function attachmentSize(size) {
    if (size < 1024) return size + " B";
    if (size < 1024 * 1024) return (size / 1024).toFixed(1) + " KB";
    return (size / (1024 * 1024)).toFixed(1) + " MB";
  }

  function attachmentTile(s, attachment, draft) {
    const tile = el("div", "harness-attachment");
    const label = attachment.name + " · " + attachmentSize(attachment.size);
    tile.title = label;
    if (attachment.kind === "image") {
      const name = attachment.path.split(/[\\/]/).pop();
      const params = new URLSearchParams({project:s.project, name});
      const url = "/api/harness/upload?" + params;
      const img = el("img");
      img.src = url;
      img.alt = attachment.name;
      if (draft) tile.append(img);
      else {
        const link = el("a", "harness-attachment-link");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener";
        link.title = attachment.name + " · 点击在新窗口查看原图";
        link.append(img);
        tile.append(link);
      }
    } else {
      tile.append(el("span", "harness-attachment-name", attachment.name));
      tile.append(el("span", "harness-attachment-size", "· " + attachmentSize(attachment.size)));
    }
    return tile;
  }

  function paintAttachments(s) {
    for (const view of s.views.values()) {
      const tiles = s.attachments.map((attachment, index) => {
        const tile = attachmentTile(s, attachment, true);
        const remove = button("", () => {
          s.attachments.splice(index, 1);
          paintAttachments(s);
          paintSession(s);
          const controls = view.attachments.querySelectorAll(".harness-attachment-remove");
          (controls[Math.min(index, controls.length - 1)] || view.attach).focus({preventScroll:true});
        }, "harness-attachment-remove");
        remove.title = "移除 " + attachment.name;
        remove.setAttribute("aria-label", remove.title);
        remove.append(attachmentIcon("M6 6l12 12M18 6L6 18"));
        tile.append(remove);
        return tile;
      });
      view.uploadStatus.hidden = !s.uploadQueue.length;
      view.attachments.replaceChildren(...tiles, view.uploadStatus);
      view.attachments.hidden = !(tiles.length || s.uploadQueue.length);
    }
  }

  function getView(agent, compact = false) {
    const s = session(agent);
    return s.views.get(compact ? "board" : "main") || makeView(s, compact);
  }

  function renderPeople(container, board) {
    const group = members.map(item => ({...member(item.agent), id:item.agent}));
    if (!board) {
      const lead = group.findIndex(item => item.agent === commanderId);
      if (lead >= 0) {
        const [chief] = group.splice(lead, 1);
        group.unshift({...chief, id:"", label:chief.label + " · 总指挥"});
      }
    }
    const existing = [...container.children];
    group.forEach(({agent,id,label,initials,portrait}, index) => {
      let chip = existing[index];
      const key = id + ":" + agent;
      if (chip && chip.dataset.key !== key) {
        chip.remove();
        chip = null;
      }
      if (!chip) {
        chip = button("", () => {
          if (board) {
            boardSelection = id;
            renderLayout();
            showLatest(getView(id, true));
          }
          else select(id);
        }, "harness-chip");
        if (initials) {
          const avatar = el("span", "harness-avatar char-" + portrait, initials);
          avatar.setAttribute("aria-hidden", "true");
          const picture = el("img");
          picture.alt = "";
          picture.hidden = true;
          picture.onload = () => { avatar.replaceChildren(picture); picture.hidden = false; };
          picture.src = "/assets/characters/" + portrait + "/idle.webp";
          chip.append(avatar);
        }
        chip.append(el("span"));
        chip.dataset.key = key;
        container.insertBefore(chip, container.children[index] || null);
      }
      chip.lastChild.textContent = label;
      chip.setAttribute("aria-pressed", String(board ? boardSelection === id : (selection || commanderId) === agent));
      chip.dataset.waiting = String(status(session(agent)) === "awaiting_approval");
    });
  }

  function renderLayout() {
    const gridVisible = boardOpen && !focused;
    $("harness-people").hidden = gridVisible;
    $("harness-board").hidden = !gridVisible;
    main.hidden = gridVisible;
    gridToggle.textContent = gridVisible ? "▢ 单栏" : "⊞ 四栏";
    gridToggle.title = gridVisible ? "回到单人对话（Alt+H）" : "四个成员的对话并排显示（Alt+H）";
    gridToggle.setAttribute("aria-pressed", String(gridVisible));
    renderPeople($("harness-people"), false);
    const chosen = getView(selection || commanderId);
    if (main.firstChild !== chosen.panel) {
      main.replaceChildren(chosen.panel);
      showLatest(chosen);
    }
    chosen.zoom.hidden = !focused;
    if (modelPicker && (modelPicker.view.compact !== gridVisible ||
        !modelPicker.view.model.getClientRects().length)) closeModelPicker();
    if (!gridVisible) return;
    if (!boardSelection) boardSelection = members.find(item => item.agent === (selection || commanderId))?.agent || members[0].agent;
    renderPeople($("harness-board-people"), true);
    for (const {agent} of members) {
      const view = getView(agent, true);
      if (view.panel.parentNode !== grid) grid.append(view.panel);
      view.panel.toggleAttribute("data-board-active", agent === boardSelection);
    }
  }

  function select(agent, focus = false) {
    selection = agent;
    renderLayout();
    window.orchConversations?.selected();
    const view = getView(selection || commanderId);
    if (!focus) return;
    root.scrollIntoView({block:"nearest"});
    (writable(view.s) ? view.input : view.head).focus({preventScroll:true});
  }

  function zoom(view) {
    focused = true;
    boardSelection = view.s.agent;
    select(view.s.agent, true);
  }

  function closeZoom() {
    if (!focused) return;
    focused = false;
    renderLayout();
    const view = getView(boardSelection, true);
    if (boardOpen && view.panel.offsetHeight) view.zoom.focus({preventScroll:true});
    else select(selection, true);
  }

  function showBoard(open) {
    const hiddenView = open ? main : $("harness-board");
    if (hiddenView.contains(document.activeElement)) gridToggle.focus({preventScroll:true});
    boardOpen = open;
    focused = false;
    renderLayout();
    if (open) requestAnimationFrame(() => {
      if (boardOpen && !focused) for (const {agent} of members) showLatest(getView(agent, true));
    });
  }

  function focusMember(agent) {
    const character = Object.values(CHARACTERS).find(bay => bay.agents.includes(agent));
    const hasDialog = key => roster?.has(key) ?? members.some(item => item.agent === key);
    const target = character && !hasDialog(agent) ? character.agents.find(hasDialog) || agent : agent;
    showPage("chat");
    showBoard(false);
    select(target, true);
    if (desktop && !roster) {
      const view = getView(target || commanderId);
      void refresh().then(() => {
        if (document.activeElement === view.head && writable(view.s)) view.input.focus({preventScroll:true});
      });
    }
  }

  function route(s) {
    const text = s.draft.trim();
    const mention = /^@(codex|gemini|deepseek|claude)(?:\s+|$)/i.exec(text);
    return mention ? {target:session(mention[1].toLowerCase()), text:text.slice(mention[0].length).trim()} : {target:s, text};
  }

  async function send(source, interrupt = false) {
    const {target, text} = route(source);
    if (!(text || source.attachments.length) || source.uploading || source.sending || target.sending || target.changingModel) return;
    if (!writable(target)) return report(new Error("此项目未配置这个成员的对话。"));
    const draft = source.draft;
    const attachments = source.attachments.slice();
    const mode = interrupt ? "interrupt" : busy(target) ? "queue" : "send";
    const version = target.statusVersion;
    source.sending = target.sending = true;
    paintSession(source);
    paintSession(target);
    try {
      await rpc(target, "harness.send", attachments.length ? {text, mode, attachments} : {text, mode});
      if (!current(target)) return;
      if (source.draft === draft) {
        source.draft = "";
        for (const view of source.views.values()) view.input.value = "";
      }
      source.attachments = source.attachments.filter(item => !attachments.includes(item));
      paintAttachments(source);
      if (target.statusVersion === version && mode !== "queue") target.state = "responding";
      if (source !== target) showToast("已发送给 " + member(target.agent).label);
    } catch (error) {
      if (current(source)) report(error);
    } finally {
      source.sending = target.sending = false;
      paintSession(source);
      paintSession(target);
      updateBays();
    }
  }

  async function interrupt(s) {
    if (!writable(s) || s.stopping) return;
    s.stopping = true;
    paintSession(s);
    try {
      await rpc(s, "harness.interrupt");
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      s.stopping = false;
      paintSession(s);
    }
  }

  async function stop(s) {
    if (!writable(s) || s.ending) return;
    s.ending = true;
    paintSession(s);
    try {
      await rpc(s, "harness.stop");
      if (current(s)) await refresh();
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      s.ending = false;
      paintSession(s);
    }
  }

  function askPermission(s, opener) {
    if (!writable(s) || s.changingPermission || s.changingModel) return;
    if (s.permission === "full") {
      setPermission(s, "ask");
      return;
    }
    const name = member(s.agent).label;
    modal = {s, opener};
    $("harness-permission-title").textContent = `开启 ${name} 的完全权限？`;
    $("harness-permission-member").textContent = name;
    permissionDialog.showModal();
  }

  async function setPermission(s, permission) {
    if (!writable(s) || s.changingPermission || s.changingModel || s.permission === permission) return;
    s.changingPermission = true;
    s.permissionVersion++;
    paintSession(s);
    try {
      const statusVersion = s.statusVersion;
      expectRestart(s);
      const result = await rpc(s, "harness.set_permission", {permission});
      if (!result?.restarted) s.restartExit = false;
      if (!current(s)) return;
      s.permission = permission;
      if (result?.restarted && s.statusVersion === statusVersion) activity(s, "starting");
      if (permission === "ask") showToast(`${member(s.agent).label} 已关闭完全权限，之后改文件、跑命令前会先问你`);
      void refresh();
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      s.permissionVersion++;
      s.changingPermission = false;
      paintSession(s);
    }
  }

  $("harness-permission-cancel").onclick = () => permissionDialog.close();
  $("harness-permission-confirm").onclick = () => {
    const s = modal?.s;
    permissionDialog.close();
    if (s) setPermission(s, "full");
  };
  permissionDialog.addEventListener("close", () => {
    const opener = modal?.opener;
    modal = null;
    if (opener?.isConnected && !opener.disabled) opener.focus({preventScroll:true});
  });

  function paintModel(view, active) {
    const {s} = view;
    const name = s.model ?? s.selected ?? "默认模型";
    const source = s.model ? "会话实报" : s.selected
      ? s.selected !== s.defaultModel ? "项目选择" : "本机默认"
      : "CLI 自带默认";
    view.model.hidden = !active;
    view.modelLabel.textContent = s.changingModel ? "切换中…" : name;
    view.model.title = name + " · " + source;
    view.model.setAttribute("aria-disabled", String(!!(s.changingModel || s.changingPermission)));
    view.model.toggleAttribute("data-override", s.selected !== s.defaultModel);
    const restore = view.nodes.get(s.recovery)?.querySelector("button");
    if (restore) {
      restore.hidden = s.selected !== s.recovery.model;
      restore.disabled = !active || busy(s) || !!(s.changingModel || s.changingPermission);
    }
  }

  function closeModelPicker(restoreFocus = false) {
    if (!modelPicker) return;
    const {view, popup} = modelPicker;
    modelPicker = null;
    popup.remove();
    view.model.setAttribute("aria-expanded", "false");
    view.model.removeAttribute("aria-controls");
    if (restoreFocus) view.model.focus({preventScroll:true});
  }

  function placeModelPicker(picker) {
    const {view, popup} = picker;
    if (!view.model.getClientRects().length) {
      closeModelPicker();
      return;
    }
    const rect = view.model.getBoundingClientRect();
    const gap = 8, margin = 12;
    const width = popup.offsetWidth;
    const left = Math.max(margin, Math.min(rect.left, innerWidth - width - margin));
    // 桌面版右上角有窗口按钮（外壳注入 --wco-right / --wco-height）。弹层横向伸进那一块时，
    // 顶边要落在按钮区下面，不然窗口矮的时候弹层顶部会被最小化 / 关闭按钮盖住。
    const root = getComputedStyle(document.documentElement);
    const wcoRight = parseFloat(root.getPropertyValue("--wco-right")) || 0;
    const wcoHeight = parseFloat(root.getPropertyValue("--wco-height")) || 0;
    const minTop = wcoRight && left + width > innerWidth - wcoRight ? Math.max(margin, wcoHeight + gap) : margin;
    popup.style.maxHeight = Math.max(0, innerHeight - minTop - margin) + "px";
    const height = popup.offsetHeight;
    const below = rect.bottom + gap;
    const above = rect.top - gap - height;
    const top = below + height <= innerHeight - margin || above < minTop ? below : above;
    popup.style.top = Math.max(minTop, Math.min(top, innerHeight - height - margin)) + "px";
    popup.style.left = left + "px";
  }

  function modelNameError(model) {
    return model !== null && !/^[A-Za-z0-9._:/@-]{1,200}$/.test(model)
      ? "模型名须为 1–200 个字符，可用字母、数字和 . _ : / @ -" : "";
  }

  async function saveDefaultModel(cli, model) {
    const problem = modelNameError(model);
    if (problem) throw new Error(problem);
    await call("harness.set_default_model", {cli, model});
    if (refreshPromise) await refreshPromise;
    await refresh();
  }

  function pickerError(picker, message = "") {
    picker.error.textContent = message;
    picker.error.hidden = !message;
    placeModelPicker(picker);
  }

  function renderPickerActions(picker) {
    const {info, actions} = picker;
    const candidate = info.selected ?? info.current;
    actions.replaceChildren();
    const save = model => async () => {
      if (picker.saving) return;
      picker.saving = true;
      for (const control of actions.children) control.disabled = true;
      pickerError(picker);
      try {
        await saveDefaultModel(info.cli, model);
        if (modelPicker === picker) {
          picker.info = await rpc(picker.view.s, "harness.models");
          if (modelPicker !== picker) return;
          renderModelOptions(picker);
          picker.input.focus({preventScroll:true});
          showToast(model ? "已设为 " + cliNames[info.cli] + " 默认" : "已恢复 CLI 自带默认");
        }
      } catch (error) {
        if (modelPicker === picker) {
          pickerError(picker, error.message);
          for (const control of actions.children) control.disabled = false;
        }
      } finally {
        picker.saving = false;
      }
    };
    if (candidate && candidate !== info.default) {
      const setDefault = button(`设为 ${cliNames[info.cli]} 默认`, save(candidate));
      setDefault.title = `将 ${candidate} 设为 ${cliNames[info.cli]} 默认`;
      actions.append(setDefault);
    }
    if (info.override !== null) actions.append(button("跟随默认", () => requestModel(picker, null)));
    if (info.default !== null) actions.append(button("恢复 CLI 自带默认", save(null), "harness-model-reset"));
    actions.hidden = !actions.childElementCount;
  }

  function highlightModel(picker, index) {
    picker.index = index;
    const active = picker.list.children[index];
    for (const option of picker.list.children) option.toggleAttribute("data-active", option === active);
    if (active) {
      picker.input.setAttribute("aria-activedescendant", active.id);
      active.scrollIntoView({block:"nearest"});
    } else picker.input.removeAttribute("aria-activedescendant");
  }

  function renderModelOptions(picker) {
    const {info, input, list, confirm} = picker;
    const typed = input.value.trim();
    const query = typed.toLowerCase();
    const activeModel = info.current ?? info.selected;
    const options = info.options.slice();
    for (const id of [info.current, info.selected, info.default]) {
      if (id && !options.some(option => option.id === id)) options.push({id, label:id});
    }
    picker.options = options.filter(({id, label}) =>
      id.toLowerCase().includes(query) || label.toLowerCase().includes(query));
    if (typed && !options.some(option => option.id === typed)) {
      picker.options.push({id:typed, label:`使用自定义模型「${typed}」`});
    }
    list.replaceChildren();
    picker.options.forEach(({id, label, source}, index) => {
      const option = el("div", "harness-model-option");
      option.setAttribute("role", "option");
      const currentModel = activeModel !== null && id === activeModel;
      option.setAttribute("aria-selected", String(currentModel));
      option.id = list.id + "-" + index;
      option.append(el("span", "harness-model-check", currentModel ? "✓" : ""),
        el("span", "harness-model-option-name", label));
      option.title = id;
      if (id === info.default) option.append(el("span", "harness-model-tag", "默认"));
      if (source === "cli" || source === "recent") option.append(el("span", "harness-model-tag", modelSources[source]));
      option.onclick = () => requestModel(picker, id);
      list.append(option);
    });
    picker.empty.hidden = !!picker.options.length;
    confirm.hidden = true;
    renderPickerActions(picker);
    highlightModel(picker, typed && picker.options.length ? 0 : -1);
    placeModelPicker(picker);
  }

  async function toggleModelPicker(view) {
    const {s, model} = view;
    if (!writable(s) || s.changingModel || s.changingPermission) return;
    if (modelPicker?.view === view) { closeModelPicker(true); return; }
    closeModelPicker();
    const popup = el("div", "harness-model-pop");
    const input = el("input", "harness-model-search");
    const list = el("div", "harness-model-list");
    const empty = el("p", "harness-model-message", "正在读取模型…");
    const actions = el("div", "harness-model-actions");
    const confirm = el("section", "harness-model-confirm");
    const error = el("p", "harness-model-message harness-error");
    const picker = {view, popup, input, list, empty, actions, confirm, error, index:-1, options:[]};
    modelPicker = picker;
    list.id = "harness-model-options";
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", member(s.agent).label + " 的模型");
    input.placeholder = "搜索或输入任意模型名…";
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-label", input.placeholder);
    input.setAttribute("aria-controls", list.id);
    input.setAttribute("aria-expanded", "true");
    input.setAttribute("aria-autocomplete", "list");
    input.autocomplete = "off";
    input.spellcheck = false;
    model.setAttribute("aria-expanded", "true");
    model.setAttribute("aria-controls", list.id);
    actions.hidden = confirm.hidden = error.hidden = true;
    empty.setAttribute("role", "status");
    error.setAttribute("role", "alert");
    popup.append(input, list, empty, actions, confirm, error);
    document.body.append(popup);
    placeModelPicker(picker);
    input.focus({preventScroll:true});
    input.oninput = () => {
      if (!picker.info || picker.saving) return;
      pickerError(picker);
      renderModelOptions(picker);
    };
    input.onkeydown = event => {
      if (event.isComposing || event.keyCode === 229 || !picker.options.length || picker.saving) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        const length = picker.options.length;
        highlightModel(picker, picker.index < 0 ? (step > 0 ? 0 : length - 1) : (picker.index + step + length) % length);
      } else if (event.key === "Enter") {
        event.preventDefault();
        const choice = picker.options[picker.index] || picker.options[0];
        requestModel(picker, choice.id);
      }
    };
    try {
      picker.info = await rpc(s, "harness.models");
      if (modelPicker !== picker) return;
      empty.textContent = "暂无候选模型，可以输入模型名。";
      renderModelOptions(picker);
    } catch (error) {
      if (modelPicker !== picker) return;
      empty.hidden = true;
      const message = String(error?.message || "无法读取模型清单").trim().replace(/[。.!！?？]+$/, "");
      pickerError(picker, /请重试|请重新打开模型列表/.test(message)
        ? `${message}。` : `${message}。请重新打开模型列表。`);
    }
  }

  function requestModel(picker, model) {
    const {view, info, confirm, input} = picker;
    const {s} = view;
    if (picker.saving || !writable(s) || s.changingModel || s.changingPermission) return;
    pickerError(picker, modelNameError(model));
    if (!picker.error.hidden) return;
    const nextModel = model ?? info.default;
    const activeModel = s.model ?? info.current ?? info.selected;
    if ((model === info.override || (info.override === null && model === info.default)) && nextModel === activeModel) {
      closeModelPicker(true);
      return;
    }
    const apply = () => {
      closeModelPicker(true);
      void setModel(s, model);
    };
    if (!(busy(s) && nextModel !== activeModel)) { apply(); return; }
    const next = nextModel ?? "CLI 自带默认";
    confirm.hidden = false;
    picker.actions.hidden = true;
    const cancel = button("暂不切换", () => {
      confirm.hidden = true;
      renderPickerActions(picker);
      placeModelPicker(picker);
      input.focus({preventScroll:true});
    });
    const controls = el("div", "harness-model-actions");
    controls.append(cancel, button("中止并切换", apply, "harness-model-interrupt"));
    confirm.replaceChildren(el("p", "", `${member(s.agent).label} 正在处理这一轮，现在换成 ${next} 会先中止这一轮再重启。`), controls);
    placeModelPicker(picker);
    cancel.focus({preventScroll:true});
  }

  // 换模型、切权限会先停掉旧进程再续接：旧进程那次正常退出是预期内的，
  // 不能把状态翻成「会话已结束」，也不追加那条提示。
  function expectRestart(s) {
    const phase = status(s);
    s.restartExit = phase !== "sleeping" && phase !== "exited";
  }

  async function setModel(s, model) {
    if (!writable(s) || s.changingModel || s.changingPermission) return;
    const phase = status(s);
    const version = s.statusVersion;
    s.changingModel = true;
    s.modelVersion++;
    s.modelFailure = null;
    afterEvents(s);
    try {
      expectRestart(s);
      const result = await rpc(s, "harness.set_model", {model});
      if (!result?.restarted) s.restartExit = false;
      if (!current(s)) return;
      s.selected = result.selected;
      if (s.recovery?.model !== s.selected) forgetModelRecovery(s);
      const name = member(s.agent).label;
      const next = result.selected ?? "CLI 自带默认";
      if (result.restarted) {
        if (s.statusVersion === version) activity(s, "starting");
        append(s, {kind:"note", text:`已换成 ${next}，正在接着上次对话`});
      } else if (phase === "sleeping" || phase === "exited") {
        showToast(`${name} 下次发消息时会用 ${next}`);
      }
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      s.modelVersion++;
      s.changingModel = false;
      if (current(s)) {
        afterEvents(s);
        if (refreshPromise) await refreshPromise;
        await refresh();
      }
    }
  }

  document.addEventListener("pointerdown", event => {
    if (modelPicker && !modelPicker.popup.contains(event.target) &&
        !modelPicker.view.model.contains(event.target)) closeModelPicker();
  });
  document.addEventListener("focusin", event => {
    if (modelPicker && !modelPicker.popup.contains(event.target) &&
        event.target !== modelPicker.view.model) closeModelPicker();
  });
  document.addEventListener("keydown", event => {
    if (!modelPicker || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    closeModelPicker(true);
  }, true);
  const repositionModelPicker = () => { if (modelPicker) placeModelPicker(modelPicker); };
  window.addEventListener("resize", repositionModelPicker);
  window.addEventListener("scroll", repositionModelPicker, true);

  function forgetModelRecovery(s) {
    if (!s.recovery) return;
    for (const view of s.views.values()) {
      const restore = view.nodes.get(s.recovery)?.querySelector("button");
      if (restore) restore.hidden = true;
    }
    s.recovery = null;
  }

  async function checkModelFailure(s) {
    const failure = s.modelFailure;
    if (!failure || failure.checked || s.changingModel || !writable(s)) return;
    failure.checked = true;
    try {
      const {previous, selected} = await rpc(s, "harness.models");
      if (!current(s) || s.modelFailure !== failure || !previous || previous === selected) return;
      if (s.recovery?.model === selected && s.recovery?.previous === previous) return;
      forgetModelRecovery(s);
      s.recovery = append(s, {kind:"model-failure", model:selected, previous});
      paintSession(s);
    } catch (error) {
      if (current(s) && s.modelFailure === failure) report(error);
    }
  }

  function blockText(value) {
    if (typeof value === "string") return value;
    return value == null ? "" : JSON.stringify(value, null, 2);
  }

  function markdown(node, text, owner, first = 0) {
    let index = first;
    node.append(chatMarkdown(text, (body, language) => codeBlock(owner, "code-" + index++, body, language)));
    return index;
  }

  // 流式回复逐段定稿：写完的段落不再重画（选中的文字不会丢），只重画最后还在长的一段。
  function settled(text, from) {
    let fence = false, safe = from, at = from;
    for (const line of text.slice(from).split("\n")) {
      const end = at + line.length + 1;
      if (end > text.length) break;
      if (line.startsWith("```")) { fence = !fence; if (!fence) safe = end; }
      else if (!fence && !line.trim()) safe = end;
      at = end;
    }
    return safe;
  }
  function paintStream(node, entry) {
    const flow = node.flow ||= {done:0, codes:0, tail:node.appendChild(el("div", "harness-tail"))};
    const next = settled(entry.text, flow.done);
    if (next > flow.done) {
      const part = document.createDocumentFragment();
      flow.codes = markdown(part, entry.text.slice(flow.done, next), entry, flow.codes);
      flow.tail.before(part);
      flow.done = next;
    }
    flow.tail.replaceChildren();
    markdown(flow.tail, entry.text.slice(flow.done), entry, flow.codes);
  }

  function code(text) {
    return el("pre", "harness-code", blockText(text));
  }

  function diff(text) {
    const pre = el("pre", "harness-code harness-diff");
    pre.setAttribute("aria-label", "文件改动");
    for (const line of text.split("\n")) {
      const kind = line[0] === "+" ? "is-added" : line[0] === "-" ? "is-removed" : "";
      pre.append(el("span", kind, line + "\n"));
    }
    return pre;
  }

  function toolContent(node, name, input, details = {}) {
    const path = input.file_path || input.path || details.blocked_path;
    const command = input.command || input.cmd || input.argv;
    if (shellTool.test(name) && command) {
      node.append(code(Array.isArray(command) ? command.join(" ") : command));
    } else if (editTool.test(name)) {
      if (path) node.append(el("code", "harness-path", path));
      const before = input.old_string ?? input.old_text;
      const after = input.new_string ?? input.new_text ?? input.content;
      const changes = input.diff || input.patch || details.diff || details.patch
        || (before != null || after != null ? [
          ...String(before ?? "").split("\n").filter((_, i) => i || before).map(line => "- " + line),
          ...String(after ?? "").split("\n").filter((_, i) => i || after).map(line => "+ " + line)
        ].join("\n") : "");
      if (changes) node.append(diff(blockText(changes)));
      else if (Object.keys(input).length) node.append(code(input));
    } else if (Object.keys(input).length) node.append(code(input));
  }

  function output(node, result) {
    if (!result) return;
    const text = blockText(result.text ?? result.output);
    if (!text) return;
    const lines = text.trimEnd().split("\n").length;
    if (lines > 20) {
      const details = el("details", "harness-output");
      details.append(el("summary", "", "输出 · " + lines + " 行"), code(text));
      node.append(details);
    } else node.append(code(text));
  }

  /* ── 折叠：只看文字 / 折叠代码 / 全部展开 ── */
  // 折叠块：默认开合由当前模式决定；手动点过的记在 owner.folds 里，流式刷新和重画都照它来。
  function foldable(owner, key, standard, summary, fill, className) {
    const details = el("details", className);
    details.foldState = {owner, key, standard};
    details.append(summary);
    let filled = false;
    const populate = () => {
      if (filled) return;
      filled = true;
      fill(details);
    };
    summary.addEventListener("click", () => {
      (owner.folds ||= new Map()).set(key, !details.open);
      if (!details.open) populate();
    });
    details.populate = populate;
    setFold(details);
    return details;
  }
  function setFold(details) {
    const {owner, key, standard} = details.foldState;
    const next = owner.folds?.has(key) ? owner.folds.get(key) : standard();
    if (next) details.populate();
    details.open = next;
  }

  function codeBlock(owner, key, text, language) {
    const lines = text.split("\n").length;
    const summary = el("summary");
    summary.append(el("span", "code-language", language || "代码"), el("span", "harness-subtle", "· " + lines + " 行"));
    const box = el("div", "code-block");
    const copy = button("复制", async () => {
      await copyText(text);
      copy.textContent = "已复制";
      setTimeout(() => { copy.textContent = "复制"; }, 1500);
    }, "code-copy");
    copy.setAttribute("aria-label", "复制这段" + (language || "代码"));
    box.append(foldable(owner, key, () => fold === "all" || fold === "code" && lines <= 8, summary, details => {
      const pre = el("pre", "chat-code");
      pre.append(el("code", "", text));
      details.append(pre);
    }), copy);
    return box;
  }

  function toolTarget({name, input, blocked_path}) {
    const path = input.file_path || input.path || blocked_path;
    const command = input.command || input.cmd || input.argv;
    const text = shellTool.test(name) && command ? (Array.isArray(command) ? command.join(" ") : command)
      : path || input.pattern || input.query || input.description || input.url || "";
    return String(text).trim().split("\n")[0];
  }

  function toolRow(tool, key = "tool", owner = tool) {
    const {name, input, result} = tool;
    const summary = el("summary");
    summary.append(el("strong", "", name), el("span", "tool-target", toolTarget(tool)));
    if (!result) summary.append(el("span", "harness-subtle", "进行中"));
    else if (result.is_error) summary.append(el("span", "harness-error", "出错"));
    return foldable(owner, key, () => fold === "all", summary, node => {
      toolContent(node, name, input, tool);
      if (editTool.test(name) && result?.diff) node.append(diff(blockText(result.diff)));
      output(node, result);
    }, "harness-tool");
  }

  const isStep = entry => entry.kind === "tool" || entry.kind === "read" || entry.auto;
  // 挨着的步骤收在一组里。组头只在「只看文字」时出现，点开能看到每一步。
  function place(view, entry, node) {
    if (!isStep(entry)) return view.log.append(node);
    let group = view.log.lastElementChild;
    if (!group?.classList.contains("harness-steps")) {
      group = el("div", "harness-steps");
      group.entries = [];
      const box = group;
      const head = button("", () => {
        const open = box.toggleAttribute("data-open");
        head.setAttribute("aria-expanded", String(open));
      }, "steps-head");
      head.setAttribute("aria-expanded", "false");
      group.append(head, el("div", "steps-body"));
      view.log.append(group);
    }
    group.entries.push(entry);
    group.lastChild.append(node);
    paintSteps(group);
  }
  function paintSteps(group) {
    const tools = group.entries.flatMap(entry => entry.kind === "read" ? entry.tools : entry.kind === "tool" ? [entry] : []);
    const failed = tools.filter(tool => tool.result?.is_error).length;
    const running = tools.some(tool => !tool.result);
    group.firstChild.textContent = (tools.length || group.entries.length) + " 个步骤" + (failed ? " · " + failed + " 个出错" : "") + (running ? " · 进行中" : "");
    group.toggleAttribute("data-failed", failed > 0);
  }

  function fillLog(view) {
    const {s, log} = view;
    view.nodes.clear();
    log.replaceChildren(view.empty, view.unavailable);
    const hidden = Math.max(0, s.entries.length - view.size);
    if (hidden) {
      log.append(button("显示更早的 " + Math.min(hidden, WINDOW) + " 条（还有 " + hidden + " 条）", () => {
        const fromEnd = log.scrollHeight - log.scrollTop;
        view.size += WINDOW;
        fillLog(view);
        log.scrollTop = log.scrollHeight - fromEnd;
        log.focus({preventScroll:true});
      }, "harness-earlier"));
    }
    for (const entry of s.entries.slice(hidden)) place(view, entry, makeEntry(view, entry));
  }

  function setFoldMode(next, play) {
    fold = next;
    root.dataset.fold = fold;
    document.querySelectorAll("#fold-seg button").forEach(control => {
      control.classList.toggle("on", control.dataset.fold === fold);
      control.setAttribute("aria-pressed", String(control.dataset.fold === fold));
    });
    moveSegment($("fold-seg"), play);
    if (!play) return;
    lsSet("orch.fold", fold);
    // 换模式就是重新说一遍想看多少：之前手动开合的不再算数
    for (const s of sessions.values()) {
      for (const entry of s.entries) {
        entry.folds = null;
        entry.tools?.forEach(tool => { tool.folds = null; });
      }
      for (const view of s.views.values()) {
        const follow = nearBottom(view.log);
        view.log.querySelectorAll("details").forEach(details => { if (details.foldState) setFold(details); });
        view.log.querySelectorAll(".harness-steps[data-open]").forEach(group => {
          group.removeAttribute("data-open");
          group.firstChild.setAttribute("aria-expanded", "false");
        });
        if (follow) view.log.scrollTop = view.log.scrollHeight;
      }
    }
  }

  function readGroup(entry) {
    const paths = new Set();
    let count = 0;
    for (const tool of entry.tools) {
      const path = tool.input.file_path || tool.input.path;
      const files = tool.result?.paths || tool.result?.files;
      if (Array.isArray(files)) files.filter(path => typeof path === "string").forEach(path => paths.add(path));
      else if (/^read/i.test(tool.name) && path) paths.add(path);
      else count += Number(tool.result?.file_count) || 0;
    }
    const files = paths.size + count;
    const label = files ? "查阅了 " + files + " 个文件" : "查阅文件";
    const time = entry.start && entry.end ? " · " + Math.max(0, entry.end - entry.start).toFixed(1) + "s" : "";
    return foldable(entry, "read", () => fold === "all", el("summary", "", label + time), details => {
      for (const tool of entry.tools) details.append(toolRow(tool));
    }, "harness-read-group");
  }

  function questionField(question, name) {
    const field = el("fieldset", "harness-options");
    field.append(el("legend", "", question.question || question.title || ""));
    const multiple = !!(question.multiSelect || question.multi_select);
    const controls = (question.options || []).map(option => {
      const choice = el("input");
      choice.type = multiple ? "checkbox" : "radio";
      choice.name = name;
      choice.value = typeof option === "string" ? option : option.label || option.value || "";
      const label = el("label");
      label.append(choice, el("span", "", choice.value));
      if (option.description) label.append(el("small", "harness-subtle", option.description));
      field.append(label);
      return choice;
    });
    const typed = el("input");
    typed.type = "text";
    typed.placeholder = "其他（自己写）";
    typed.setAttribute("aria-label", "自由填写");
    if (!multiple) {
      typed.oninput = () => { if (typed.value.trim()) controls.forEach(control => { control.checked = false; }); };
      controls.forEach(control => control.addEventListener("change", () => { typed.value = ""; }));
    }
    field.append(typed);
    return {field, question, controls, typed, multiple};
  }

  function decisionCard(view, entry) {
    const {s} = view;
    const {event, verdict} = entry;
    const question = entry.kind === "question";
    const card = el("section", "harness-confirm");
    card.tabIndex = -1;
    card.dataset.pending = String(!verdict);
    const title = question ? member(s.agent).label + " 想问你" : member(s.agent).label + " 想执行：" + event.tool;
    card.setAttribute("aria-label", title);
    card.append(el("h4", "", title));
    if (verdict) {
      const label = verdict.behavior === "allow"
        ? (question ? "已回答" : verdict.scope === "session" ? "已允许这次对话" : "已允许一次")
        : verdict.behavior === "deny" ? "已拒绝" : "已取消";
      card.append(el("p", "harness-subtle", label + (verdict.message ? " · " + verdict.message : "")));
      return card;
    }

    const actions = el("div", "harness-actions");
    if (question) {
      const form = el("form", "harness-question");
      const questions = event.questions?.length ? event.questions : [event];
      const fields = questions.map((item, i) => questionField(item, s.agent + "-" + i));
      for (const {field} of fields) form.append(field);
      const submit = button("提交回答", null, "btn-primary");
      submit.type = "submit";
      actions.append(submit);
      form.append(actions);
      form.onsubmit = e => {
        e.preventDefault();
        const answers = Object.create(null);
        for (const {question, controls, typed, multiple} of fields) {
          const selected = controls.filter(control => control.checked).map(control => control.value);
          const other = typed.value.trim();
          const answer = other && !multiple ? other : [...selected, other].filter(Boolean).join(", ");
          if (!answer) {
            report(new Error("请先作答。"));
            typed.focus();
            return;
          }
          answers[question.id || question.question || question.title || "answer"] = answer;
        }
        decide(s, entry, "allow_once", {answers});
      };
      card.append(form);
      return card;
    }
    const description = event.description || event.title;
    if (description) card.append(el("p", "harness-subtle", description));
    if (event.blocked_path) card.append(el("code", "harness-path", event.blocked_path));
    toolContent(card, event.tool, event.input || {}, event);
    const reason = el("input", "harness-reason");
    reason.type = "text";
    reason.setAttribute("aria-label", "拒绝理由");
    reason.placeholder = "可选：告诉它为什么拒绝，例如「先别跑测试」";
    actions.append(
      button("拒绝", () => decide(s, entry, "deny", {message:reason.value.trim()}), "danger harness-deny"),
      button("允许一次", () => decide(s, entry, "allow_once"), "harness-allow-once"),
      button("允许这次对话", () => decide(s, entry, "allow_session"), "harness-allow-session")
    );
    actions.lastChild.title = "这次对话里同类操作自动放行；会话重启或休眠后清空";
    card.append(reason, actions);
    return card;
  }

  async function decide(s, entry, decision, extra = {}) {
    if (!writable(s) || !s.pending.has(entry.event.id) || entry.deciding) return;
    entry.deciding = true;
    for (const view of s.views.values()) {
      view.nodes.get(entry)?.querySelectorAll("button").forEach(control => { control.disabled = true; });
    }
    try {
      await rpc(s, "harness.decide", {request_id:entry.event.id, decision, ...extra});
      if (current(s) && s.pending.get(entry.event.id) === entry) {
        finishDecision(s, entry, {behavior:decision === "deny" ? "deny" : "allow",
          scope:decision === "allow_session" ? "session" : "once", message:extra.message});
        afterEvents(s);
      }
    } catch (error) {
      if (current(s)) report(error);
      entry.deciding = false;
      for (const view of s.views.values()) {
        view.nodes.get(entry)?.querySelectorAll("button").forEach(control => { control.disabled = false; });
      }
    }
  }

  async function generateTask(s, entry) {
    if (!writable(s) || entry.task || entry.generating) return;
    entry.generating = true;
    updateTaskButtons(s, entry);
    try {
      const title = entry.text.trim().split("\n")[0].replace(/^#{1,6}\s*/, "").trim().slice(0, 100) || "对话任务";
      const result = await rpc(s, "harness.to_task", {title, body:entry.text});
      if (!current(s)) return;
      if (!/^tasks\/[^/\\]+\.md$/u.test(result?.path)) throw new Error("运行时未返回派活单路径");
      entry.task = result.path;
      showToast("已写入 " + entry.task, {action:"派出", onAction:() => dispatchTask(s, entry), duration:8000});
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      entry.generating = false;
      updateTaskButtons(s, entry);
    }
  }

  async function dispatchTask(s, entry) {
    const target = session(commanderId);
    if (!current(s) || !writable(target) || entry.dispatching || entry.dispatched) return;
    entry.dispatching = true;
    updateTaskButtons(s, entry);
    try {
      await rpc(target, "harness.send", {
        text:"请按项目工作流派出已写好的派活单 " + entry.task + "。",
        mode:busy(target) ? "queue" : "send"
      });
      entry.dispatched = true;
      if (current(s)) showToast("已交给总指挥派出");
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      entry.dispatching = false;
      updateTaskButtons(s, entry);
    }
  }

  function updateTaskButtons(s, entry) {
    for (const view of s.views.values()) {
      const control = view.nodes.get(entry)?.querySelector(".harness-task");
      if (control) paintTaskButton(control, entry);
    }
  }

  function paintTaskButton(control, entry) {
    control.textContent = entry.dispatched ? "已交给总指挥" : entry.task ? "派出" : "生成派活单";
    control.disabled = !!(entry.generating || entry.dispatching || entry.dispatched);
    if (entry.task) control.title = entry.task;
  }

  function makeEntry(view, entry) {
    const {s} = view;
    let node;
    switch (entry.kind) {
      case "approval":
      case "question":
        node = decisionCard(view, entry);
        break;
      case "read":
        node = readGroup(entry);
        break;
      case "tool":
        node = toolRow(entry);
        break;
      case "user":
        node = el("div", "harness-message harness-user");
        if (entry.text) node.append(el("div", "", entry.text));
        if (entry.attachments?.length) {
          const attachments = el("div", "harness-attachments harness-attachment-sent");
          for (const attachment of entry.attachments) attachments.append(attachmentTile(s, attachment, false));
          node.append(attachments);
        }
        break;
      case "reply":
      case "stream": {
        node = el("article", "harness-message harness-reply");
        if (entry.kind === "stream") paintStream(node, entry);
        else {
          markdown(node, entry.text, entry, entry.firstCode);
          if (entry.text.trim()) {
            const control = button("", () => entry.task ? dispatchTask(s, entry) : generateTask(s, entry), "harness-task");
            paintTaskButton(control, entry);
            node.append(control);
          }
        }
        break;
      }
      case "exit": {
        node = el("div", "harness-note harness-error");
        node.append(el("p", "", member(s.agent).label + " 会话中断（退出码 " + entry.code +
          "）。常见原因是代理或登录过期。先点「重启会话」；还不行就点「在外部终端打开」看原始输出。"));
        const restart = button("重启会话", async () => {
          restart.disabled = true;
          restart.textContent = "正在重启…";
          await resume(s);
          restart.disabled = false;
          restart.textContent = "重启会话";
        });
        node.append(
          restart,
          button("在外部终端打开", async () => {
            if (!writable(s)) return;
            try { await host.openTerminal(s.project, s.agent); }
            catch (error) { report(error); }
          })
        );
        break;
      }
      case "model-failure": {
        const model = entry.model ?? "CLI 自带默认";
        node = el("div", "harness-note harness-error");
        const restore = button(`恢复为 ${entry.previous}`, () => {
          if (s.recovery === entry && s.selected === entry.model && !busy(s)) void setModel(s, entry.previous);
        });
        restore.hidden = s.recovery !== entry;
        node.append(el("p", "", `无法用「${model}」启动 ${member(s.agent).label}，模型名可能不对，或者当前账号没有权限。`), restore);
        break;
      }
      default:
        node = el("p", "harness-note" + (entry.error ? " harness-error" : ""), entry.text);
    }
    view.nodes.set(entry, node);
    return node;
  }

  async function resume(s) {
    if (!writable(s) || busy(s) || s.resuming) return;
    s.resuming = true;
    try {
      const result = await rpc(s, "harness.start", {resume:true});
      if (current(s) && result?.state) void refresh();
    } catch (error) {
      if (current(s)) report(error);
    } finally {
      s.resuming = false;
    }
  }

  function append(s, entry) {
    // CLI 常把同一条报错连发几遍（error 事件 + 回合结果），紧挨着重复的只留一条
    const last = s.entries[s.entries.length - 1];
    if (entry.error && last?.error && last.text === entry.text) return last;
    s.entries.push(entry);
    if (s.bulk) return entry;     // 正在补历史：最后一次画齐
    for (const view of s.views.values()) {
      const follow = nearBottom(view.log);
      place(view, entry, makeEntry(view, entry));
      if (follow) view.log.scrollTop = view.log.scrollHeight;
    }
    return entry;
  }

  function updateEntry(s, entry) {
    for (const view of s.views.values()) {
      const before = view.nodes.get(entry);
      if (!before) continue;
      const follow = nearBottom(view.log);
      if (entry.kind === "stream") paintStream(before, entry);
      else {
        const wasFocused = before.contains(document.activeElement);
        const after = makeEntry(view, entry);
        before.replaceWith(after);
        const group = after.closest(".harness-steps");
        if (group) paintSteps(group);
        if (wasFocused && after.matches("details")) after.firstChild.focus({preventScroll:true});
        if (wasFocused && after.tabIndex === -1 && entry.verdict) after.focus({preventScroll:true});
      }
      if (follow) view.log.scrollTop = view.log.scrollHeight;
    }
  }

  // 一帧里来多少段增量都只画一次
  function queueStream(s) {
    if (s.painting) return;
    s.painting = true;
    requestAnimationFrame(() => {
      s.painting = false;
      if (s.stream && current(s)) updateEntry(s, s.stream);
    });
  }

  function endStream(s, keep) {
    if (!s.stream) return;
    const entry = s.stream;
    s.stream = null;
    if (keep) {
      entry.kind = "reply";
      updateEntry(s, entry);
    } else {
      s.entries.splice(s.entries.indexOf(entry), 1);
      for (const view of s.views.values()) {
        view.nodes.get(entry)?.remove();
        view.nodes.delete(entry);
      }
    }
  }

  function activity(s, next) {
    if (next === "responding" && s.state !== "responding" && s.state !== "awaiting_approval") s.since = Date.now();
    else if (!["responding","awaiting_approval"].includes(next)) s.since = 0;
    if (next !== "exited") s.exitCode = 0;
    if (next === "sleeping" || next === "exited" || next === "starting") s.model = null;
    s.state = next;
    s.statusVersion++;
  }

  function finishDecision(s, entry, verdict) {
    s.pending.delete(entry.event.id);
    entry.verdict = verdict;
    updateEntry(s, entry);
    if (!s.pending.size && s.state === "awaiting_approval") activity(s, "responding");
  }

  function addTool(s, block, at) {
    const tool = {name:block.name || block.tool || "工具", input:block.input || {}, diff:block.diff, patch:block.patch};
    let entry;
    if (readTool.test(tool.name)) {
      if (!s.read) s.read = append(s, {kind:"read", tools:[], start:at, end:at});
      entry = s.read;
      entry.tools.push(tool);
      entry.end = at ?? entry.end;
      updateEntry(s, entry);
    } else {
      s.read = null;
      entry = append(s, {kind:"tool", ...tool});
      if (block.id) s.tools.set(block.id, {entry, tool:entry});
      return;
    }
    if (block.id) s.tools.set(block.id, {entry, tool});
  }

  function applyEvent(s, event, live) {
    if (event.protocol === "turn" || event.protocol === "stream") s.protocol = event.protocol;
    switch (event.type) {
      case "state":
        if (Object.hasOwn(labels, event.state)) activity(s, event.state);
        break;
      case "ready":
      case "init":
        if (event.model) s.model = event.model;
        if (s.state !== "responding" && s.state !== "awaiting_approval") activity(s, "ready");
        break;
      case "user":
        s.modelFailure = null;
        endStream(s, true);
        s.read = null;
        append(s, {kind:"user", text:event.text || "", attachments:event.attachments});
        activity(s, "responding");
        break;
      case "delta":
        s.read = null;
        if (!s.stream) s.stream = append(s, {kind:"stream", text:""});
        s.stream.text += event.text || "";
        if (!s.bulk) queueStream(s);
        activity(s, "responding");
        break;
      case "assistant": {
        const blocks = event.blocks || [{type:"text", text:event.text}];
        const folds = s.stream?.folds;
        let codes = 0;         // 流式时代码块是连着编号的，分成几段后接着编，手动展开的才对得上
        endStream(s, !blocks.some(block => block.type === "text" && block.text));
        for (const block of blocks) {
          if (block.type === "tool_use") addTool(s, block, event.at);
          else if (block.type === "text" && block.text) {
            s.read = null;
            append(s, {kind:"reply", text:block.text, folds, firstCode:codes});
            codes += Math.ceil((block.text.match(/^```/gm) || []).length / 2);
          }
        }
        break;
      }
      case "tool_result": {
        const match = s.tools.get(event.tool_use_id);
        if (!match) {
          if (event.text || event.output || event.diff) {
            append(s, {kind:"tool", name:event.tool || "工具输出", input:{}, result:event});
          }
          break;
        }
        match.tool.result = event;
        if (match.entry.kind === "read") match.entry.end = event.at ?? match.entry.end;
        s.tools.delete(event.tool_use_id);
        updateEntry(s, match.entry);
        break;
      }
      case "approval":
      case "question":
        if (s.pending.has(event.id)) break;
        s.read = null;
        s.pending.set(event.id, append(s, {kind:event.type, event}));
        if (live) focusDecision(s, s.pending.get(event.id));
        break;
      case "approval_done": {
        const entry = s.pending.get(event.id);
        if (entry) finishDecision(s, entry, event);
        break;
      }
      case "approval_auto":
        append(s, {kind:"note", auto:true, text:(event.reason === "full" ? "完全权限：" : "已按「允许这次对话」放行：")
          + (event.summary || event.tool || "")});
        break;
      case "queued":
        append(s, {kind:"note", text:["已排队", event.text,
          event.attachments?.length ? `${event.attachments.length} 个附件` : ""].filter(Boolean).join(" · ")});
        break;
      case "result":
        endStream(s, true);
        s.read = null;
        for (const {entry, tool} of s.tools.values()) {      // 被打断的步骤等不到结果，别一直显示「进行中」
          tool.result = {};
          updateEntry(s, entry);
        }
        s.tools.clear();
        activity(s, "ready");
        s.modelFailure = event.is_error ? {} : null;
        if (event.subtype === "interrupted" || event.subtype === "cancelled") append(s, {kind:"note", text:"已打断本轮回应"});
        else if (event.is_error && event.text) append(s, {kind:"note", text:event.text, error:true});
        else if (!event.is_error) {
          forgetModelRecovery(s);
          if (live) {
            window.orchConversations?.changed();
            s.doneUntil = Date.now() + 900;
            setTimeout(updateBays, 920);
          }
        }
        break;
      case "exit":
        endStream(s, true);
        if (s.restartExit && !event.code) {
          s.restartExit = false;
          for (const entry of s.pending.values()) finishDecision(s, entry, {behavior:"cancelled"});
          break;
        }
        s.restartExit = false;
        activity(s, "exited");
        s.exitCode = event.code || 0;
        for (const entry of s.pending.values()) finishDecision(s, entry, {behavior:"cancelled"});
        if (event.code != null && event.code !== 0) {
          append(s, {kind:"exit", code:event.code});
          s.modelFailure = {};
        }
        else if (live) append(s, {kind:"note", text:"会话已结束 · 直接发消息会自动继续上次对话"});
        break;
      case "note":
      case "error":
        if (event.text || event.message) append(s, {kind:"note", text:event.text || event.message, error:event.type === "error"});
        break;
    }
  }

  function focusDecision(s, entry) {
    if (modelPicker || document.querySelector("dialog[open]") || document.hidden) return;
    const active = document.activeElement;
    const views = [...s.views.values()].filter(view => view.panel.isConnected && view.panel.offsetHeight);
    const view = views.find(view => view.panel.contains(active)) ||
      views.find(view => !view.compact) || views[0];
    if (!view) return;
    const node = view.nodes.get(entry);
    if (!node) return;
    revealCard(view.log, node);
    node.focus({preventScroll:true});
  }

  function signal(agents) {
    for (const agent of agents) {
      const s = sessions.get(agent);
      if (s && status(s) === "awaiting_approval") return "awaiting_approval";
    }
    for (const agent of agents) {
      const s = sessions.get(agent);
      if (!s) continue;
      if (s.state === "responding") return "responding";
      if ([...s.views.values()].some(view => view.input === document.activeElement)) return "listening";
      if (s.doneUntil > Date.now()) return "done";
    }
    return "";
  }

  function waiting() {
    for (const s of sessions.values()) if (s.pending.size) return {agent:s.agent, label:member(s.agent).label};
    return null;
  }

  let baySignals = "";
  function updateBays() {
    if (!desktop || typeof tickCharacters !== "function") return;
    const next = members.map(({agent}) => signal([agent])).join("/");
    if (next === baySignals) return;
    baySignals = next;
    tickCharacters();
    renderBroadcast();
  }

  function afterEvents(s) {
    paintSession(s);
    void checkModelFailure(s);
    for (const other of sessions.values()) {
      if (other !== s && other.draft.startsWith("@") && route(other).target === s) paintSession(other);
    }
    renderPeople($("harness-people"), false);
    if (boardOpen) renderPeople($("harness-board-people"), true);
    updateBays();
  }

  function accept(s, event, live) {
    if (Number.isInteger(event.seq)) {
      if (event.seq <= s.seq) return;
      s.seq = event.seq;
    }
    applyEvent(s, event, live);
  }

  function clearHistory(s) {
    s.seq = 0;
    s.entries = [];
    s.stream = s.read = null;
    s.modelFailure = s.recovery = null;
    s.doneUntil = 0;
    s.pending.clear();
    s.tools.clear();
    for (const view of s.views.values()) {
      view.size = WINDOW;
      fillLog(view);
    }
  }

  // 换了一段对话：服务端的事件从 1 重新编号，这边也从头读。
  async function reload(agent) {
    const s = session(agent);
    await s.loading?.catch(() => {});
    if (!current(s)) return;
    s.inbox.length = 0;
    clearHistory(s);
    activity(s, "sleeping");
    await catchUp(s);
    paintSession(s);
  }

  async function catchUp(s, snapshot) {
    if (s.loading) return s.loading;
    s.loading = (async () => {
      const since = s.seq;
      const pendingBefore = s.pending.size;
      const statusVersion = s.statusVersion, modelVersion = s.modelVersion;
      try {
        const history = await rpc(s, "harness.events", {since});
        if (!current(s)) return;
        const snapshotFresh = snapshot && !s.inbox.length &&
          s.statusVersion === statusVersion && s.modelVersion === modelVersion;
        if (history.reset || history.seq < since) clearHistory(s);
        s.bulk = true;
        try { for (const event of history.events || []) accept(s, event, false); }
        finally {
          s.bulk = false;
          for (const view of s.views.values()) if (history.events?.length) fillLog(view);
        }
        if (Number.isInteger(history.seq)) s.seq = Math.max(s.seq, history.seq);
        if (snapshotFresh && Object.hasOwn(labels, snapshot.state)) {
          activity(s, snapshot.state);
          s.model = snapshot.model ?? null;
          if (["sleeping","exited"].includes(snapshot.state)) {
            for (const entry of s.pending.values()) finishDecision(s, entry, {behavior:"cancelled"});
          }
        }
        if (since === 0 || history.reset) {
          for (const view of s.views.values()) showLatest(view);
        }
        if (!pendingBefore && s.pending.size && document.activeElement === document.body) {
          focusDecision(s, s.pending.values().next().value);
        }
      } finally {
        if (current(s)) {
          const waiting = s.inbox.splice(0).sort((a,b) => (a.seq || 0) - (b.seq || 0));
          for (const event of waiting) accept(s, event, true);
          afterEvents(s);
        }
      }
    })().finally(() => { s.loading = null; });
    return s.loading;
  }

  let refreshPromise = null, retryAfter = 0;
  function refresh() {
    const project = projectId;
    if (!project || !desktop) return Promise.resolve();
    if (refreshPromise) return refreshPromise;
    const versions = new Map([...sessions.values()].map(s => [s, {
      permission:s.permissionVersion, model:s.modelVersion, status:s.statusVersion
    }]));
    refreshPromise = (async () => {
      try {
        const rows = await call("harness.list", {project});
        if (project !== projectId || refreshPromise !== pending) return;
        if (!Array.isArray(rows)) throw new Error("无法读取会话列表");
        roster = new Set(rows.map(row => row.agent));
        const histories = [];
        for (const row of rows) {
          const s = session(row.agent);
          const version = versions.get(s) || {permission:0, model:0, status:0};
          const freshStatus = s.statusVersion === version.status;
          s.protocol = row.protocol;
          s.cli = row.cli;
          if (!s.changingPermission && s.permissionVersion === version.permission) {
            s.permission = row.permission === "full" ? "full" : "ask";
          }
          if (freshStatus && Object.hasOwn(labels, row.state)) activity(s, row.state);
          if (!s.changingModel && s.modelVersion === version.model) {
            if (freshStatus) s.model = row.model ?? null;
            s.selected = row.selected ?? null;
            s.defaultModel = row.default ?? null;
          }
          histories.push([s, freshStatus ? row : null]);
        }
        for (const s of sessions.values()) paintSession(s);
        window.orchConversations?.selected();
        const results = await Promise.allSettled(histories.map(([s, snapshot]) => catchUp(s, snapshot)));
        if (project !== projectId || refreshPromise !== pending) return;
        const failed = results.find(result => result.status === "rejected");
        if (failed) throw failed.reason;
        $("harness-feedback").hidden = true;
        retryAfter = 0;
      } catch (error) {
        if (project === projectId && refreshPromise === pending) {
          report(error, true);
          retryAfter = Date.now() + 5000;
        }
      } finally {
        if (refreshPromise === pending) refreshPromise = null;
      }
    })();
    const pending = refreshPromise;
    return pending;
  }

  function sync(project) {
    const changed = project !== projectId;
    const nextCommander = project ? state.workflow?.commander || "claude" : "claude";
    const nextLayout = (state.workflow?.nodes || []).map(({key,label}) => [key,label]).join("|");
    const rosterChanged = layoutKey !== nextLayout;
    if (changed) {
      projectId = project;
      refreshPromise = null;
      retryAfter = 0;
      roster = null;
      closeModelPicker();
      if (permissionDialog.open) permissionDialog.close();
      sessions.clear();
      main.replaceChildren();
      grid.replaceChildren();
      selection = boardSelection = "";
      focused = false;
      $("harness-feedback").hidden = true;
      updateBays();
      window.orchConversations?.setProject(project);
    }
    if (changed || commanderId !== nextCommander || rosterChanged) {
      commanderId = nextCommander;
      layoutKey = nextLayout;
      renderLayout();
    }
    if ((!desktop || changed) && project) {
      for (const s of sessions.values()) paintSession(s);
      if (!desktop) {
        renderPeople($("harness-people"), false);
        if (boardOpen) renderPeople($("harness-board-people"), true);
      }
    }
    if (changed || rosterChanged || retryAfter && Date.now() >= retryAfter) void refresh();
  }

  function receive(message) {
    if (message?.event === "ready") {
      void refresh();
      return;
    }
    if (message?.event !== "harness.event") return;
    const {project, agent, event} = message.data || {};
    if (!projectId || project !== projectId || typeof agent !== "string" || !event) return;
    const s = session(agent);
    if (s.loading || roster === null) s.inbox.push(event);
    else if (Number.isInteger(event.seq) && event.seq > s.seq + 1) {
      s.inbox.push(event);
      catchUp(s).catch(error => {
        if (current(s)) {
          report(error, true);
          retryAfter = Date.now() + 5000;
        }
      });
    } else {
      const before = s.state;
      accept(s, event, true);
      // 一段段的增量只改正文；状态没变就不用重画整个对话栏
      if (event.type !== "delta" || s.state !== before) afterEvents(s);
    }
  }

  gridToggle.onclick = () => {
    const opening = !boardOpen || focused;
    showPage("chat");
    if (opening) window.orchConversations?.makeRoom(1040);
    showBoard(opening);
  };
  $("harness-readonly").hidden = desktop;
  gridToggle.hidden = !desktop;
  document.querySelectorAll("#harness-readonly [data-goto]").forEach(button => { button.onclick = () => showPage(button.dataset.goto); });
  document.querySelectorAll("#fold-seg button").forEach(control => {
    control.onclick = () => { if (control.dataset.fold !== fold) setFoldMode(control.dataset.fold, true); };
  });
  setFoldMode(fold, false);
  renderLayout();
  if (desktop) {
    host.onEvent(receive);
    const connection = $("sync");
    let lost = connection.classList.contains("bad");
    new MutationObserver(() => {
      const nowLost = connection.classList.contains("bad");
      if (lost && !nowLost) void refresh();
      lost = nowLost;
    }).observe(connection, {attributes:true, attributeFilter:["class"]});
  }

  window.orchHarness = {
    desktop, sync, signal, showBoard, focusMember,
    cliNames, modelNameError, saveDefaultModel, waiting, call, reload, member,
    currentAgent:() => selection || commanderId,
    cli:agent => sessions.get(agent)?.cli || "",
    isEmpty:agent => !session(agent).entries.length,
    // 切到对话页：在别的页时没有高度，滚动位置现在才能定
    shown() {
      for (const s of sessions.values()) for (const view of s.views.values()) {
        if (!view.seen || nearBottom(view.log)) showLatest(view);
        view.seen = true;
      }
      window.orchConversations?.shown();
    },
    cite(path) {
      const s = session(boardOpen && !focused ? boardSelection || commanderId : selection || commanderId);
      if (!path || !writable(s)) return;
      s.draft = (s.draft.trimEnd() + " `" + path + "` ").trimStart();
      for (const view of s.views.values()) view.input.value = s.draft;
      paintSession(s);
      const view = [...s.views.values()].find(view => view.input.offsetWidth);
      view?.input.focus({preventScroll:true});
      view?.input.setSelectionRange(s.draft.length, s.draft.length);
    },
    focusCommander() { focusMember(""); }
  };
})();



