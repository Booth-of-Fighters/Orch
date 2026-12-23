"use strict";
/* ── 对话页侧栏：历史对话、Claude 应用、项目文件 ── */
(() => {
  const harness = window.orchHarness;
  const page = $("page-chat"), side = $("chat-side"), toggle = $("chat-side-toggle");
  if (!harness?.desktop) {        // 网页副屏只能看：没有对话记录，也不读项目文件
    side.hidden = toggle.hidden = $("fold-seg").hidden = true;
    return;
  }
  const narrow = window.matchMedia("(max-width: 959px)");
  let open = lsGet("orch.chatSide") !== "0" && !narrow.matches;
  let pane = lsGet("orch.chatPane") === "files" ? "files" : "history";
  let project = "", rows = null, listing = 0, switching = false, listTimer = 0;
  let treeProject = "", previewSeq = 0, previewPath = "", newsSeq = 0, sessionsOpen = false, sessionsSeq = 0;

  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text != null) el.textContent = text;
    return el;
  };
  const fail = error => showToast(String(error?.message || error || "操作没有完成，请重试"));
  const ask = (method, params = {}) => harness.call(method, {project, ...params});

  function applySide(save) {
    if (!open && side.contains(document.activeElement)) toggle.focus({preventScroll:true});
    side.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (save && !narrow.matches) lsSet("orch.chatSide", open ? "1" : "0");
    if (open) requestAnimationFrame(() => moveSegment($("side-seg"), false));
  }
  function applyPane(save) {
    document.querySelectorAll("#side-seg button").forEach(button => {
      button.classList.toggle("on", button.dataset.side === pane);
      button.setAttribute("aria-pressed", String(button.dataset.side === pane));
    });
    $("side-history").hidden = pane !== "history";
    $("side-files").hidden = pane !== "files";
    moveSegment($("side-seg"), save);
    if (save) lsSet("orch.chatPane", pane);
    if (pane === "files") void openTree();
  }

  function failed(text, again) {
    const button = node("button", "", "重试");
    button.type = "button";
    button.onclick = again;
    return [node("p", "side-empty", text), button];
  }
  /* 四栏要的宽度不够时，先关文件预览，再临时收起侧栏（不改用户记住的开合） */
  function makeRoom(width) {
    const room = $("harness");
    if (room.clientWidth >= width) return;
    closeFile();
    if (room.clientWidth < width && open) { open = false; applySide(false); }
  }

  /* 历史对话 */
  async function loadList() {
    if (!project) return;
    const seq = ++listing, from = project;
    let next;
    try { next = await ask("harness.conversations"); }
    catch (error) {
      if (seq === listing && from === project && !rows) $("conversation-list").replaceChildren(...failed("没能读到历史对话。", loadList));
      return;
    }
    if (seq !== listing || from !== project) return;
    rows = Array.isArray(next) ? next : [];
    paintList();
  }
  function refreshSoon() {
    clearTimeout(listTimer);
    listTimer = setTimeout(loadList, 400);
  }
  const shortTime = seconds => {
    const at = new Date(seconds * 1000), days = (Date.now() - at) / 864e5;
    return days < 1 && at.getDate() === new Date().getDate()
      ? pad2(at.getHours()) + ":" + pad2(at.getMinutes())
      : (at.getMonth() + 1) + "/" + at.getDate();
  };
  function bucket(seconds) {
    const at = new Date(seconds * 1000), today = new Date();
    const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    const days = Math.ceil((start - at) / 864e5);
    return days <= 0 ? "今天" : days === 1 ? "昨天" : days <= 7 ? "7 天内" : days <= 30 ? "30 天内"
      : at.getFullYear() + "年" + (at.getMonth() + 1) + "月";
  }
  function paintList() {
    if (!rows) return;
    const agent = harness.currentAgent();
    const box = $("conversation-list"), top = box.scrollTop;
    const focused = box.contains(document.activeElement) ? document.activeElement.dataset.key : "";
    if (!rows.length) {
      box.replaceChildren(node("p", "side-empty", "还没有对话。在右边发第一条消息，这里就会留下记录。"));
      return;
    }
    const out = [];
    let label = "";
    for (const row of [...rows].sort((a, b) => b.updated - a.updated)) {
      const next = bucket(row.updated);
      if (next !== label) out.push(node("h3", "side-day", label = next));
      const info = harness.member(row.agent);
      const button = node("button", "conversation");
      button.type = "button";
      button.dataset.key = row.agent + "/" + row.id;
      button.style.setProperty("--c", agentColor(row.agent));
      button.title = row.title + "\n" + info.label + " · " + row.turns + " 轮";
      if (row.current && row.agent === agent) button.setAttribute("aria-current", "true");
      button.append(node("span", "conversation-title", row.title),
        node("span", "conversation-meta", info.label + (row.current ? " · 当前" : "")),
        node("span", "conversation-time", shortTime(row.updated)));
      button.onclick = () => openConversation(row);
      out.push(button);
    }
    box.replaceChildren(...out);
    box.scrollTop = top;
    if (focused) [...box.querySelectorAll(".conversation")].find(el => el.dataset.key === focused)?.focus({preventScroll:true});
  }

  async function change(agent, action) {
    if (switching) return false;
    switching = true;
    page.dataset.switching = "";
    const from = project;
    try {
      await action();
      if (from !== project) return false;
      await harness.reload(agent);
      return true;
    } catch (error) {
      fail(error);
      return false;
    } finally {
      switching = false;
      delete page.dataset.switching;
      void loadList();
      void checkNews();
    }
  }
  async function openConversation(row) {
    if (!row.current && !await change(row.agent, () => ask("harness.open_conversation", {agent:row.agent, id:row.id}))) return;
    if (narrow.matches) { open = false; applySide(false); }
    harness.focusMember(row.agent);
  }
  async function newConversation() {
    const agent = harness.currentAgent();
    if (!await change(agent, () => ask("harness.new_conversation", {agent}))) return;
    if (narrow.matches) { open = false; applySide(false); }
    harness.focusMember(agent);
  }

  /* 和 Claude 应用互通 */
  const claudeAgent = () => { const agent = harness.currentAgent(); return harness.cli(agent) === "claude" ? agent : ""; };
  async function handoff() {
    const agent = claudeAgent();
    if (!agent) return;
    const button = $("claude-handoff");
    button.disabled = true;
    try {
      const {session_id, command} = await ask("harness.handoff", {agent});
      try {
        await window.orchHost.openClaude(session_id);
        showToast("已交给 Claude 应用。回来后点「同步过来」就能接上", {duration:6000});
      } catch (error) {
        await copyText(command);
        showToast("没能打开 Claude 应用。已复制命令，在项目目录的终端里粘贴就能接着聊", {duration:8000});
      }
    } catch (error) { fail(error); }
    finally { button.disabled = false; }
  }
  async function loadAppSessions() {
    const agent = claudeAgent(), box = $("claude-sessions"), seq = ++sessionsSeq;
    if (!agent) return;
    if (!box.childElementCount) box.replaceChildren(node("p", "side-empty", "正在读取…"));
    let list;
    try { list = await ask("harness.app_sessions", {agent}); }
    catch (error) { list = null; }
    if (seq !== sessionsSeq) return;
    if (!list) { box.replaceChildren(...failed("没能读到 Claude 应用的会话。", loadAppSessions)); return; }
    if (!list.length) { box.replaceChildren(node("p", "side-empty", "这个项目在 Claude 应用里没有别的会话。")); return; }
    box.replaceChildren(...list.map(row => {
      const button = node("button", "conversation");
      button.type = "button";
      button.style.setProperty("--c", agentColor(agent));
      button.title = row.title;
      button.append(node("span", "conversation-title", row.title), node("span", "conversation-meta", "复制副本继续"),
        node("span", "conversation-time", shortTime(row.updated)));
      button.onclick = async () => {
        if (!await change(agent, () => ask("harness.adopt", {agent, session_id:row.id}))) return;
        sessionsOpen = false;
        paintAppSessions();
        harness.focusMember(agent);
        showToast("已接过来。原来的会话不受影响，这里从它的副本继续");
      };
      return button;
    }));
  }
  function paintAppSessions() {
    $("claude-sessions-toggle").setAttribute("aria-expanded", String(sessionsOpen));
    $("claude-sessions").hidden = !sessionsOpen;
    if (sessionsOpen) void loadAppSessions();
    else $("claude-sessions").replaceChildren();
  }
  async function checkNews() {
    const agent = claudeAgent(), seq = ++newsSeq, from = project;
    let count = 0;
    if (agent && project && pageActive("chat") && !document.hidden) {
      try { count = (await ask("harness.app_progress", {agent}))?.count || 0; } catch (error) {}
    }
    if (seq !== newsSeq || from !== project) return;
    $("claude-news").hidden = !count;
    if (count) $("claude-news-text").textContent = "这段对话在 Claude 应用里又多了 " + count + " 条消息";
  }
  async function syncNews() {
    const agent = claudeAgent(), button = $("claude-news-sync");
    if (!agent) return;
    button.disabled = true;
    try {
      await ask("harness.sync_app", {agent});
      await harness.reload(agent);
      $("claude-news").hidden = true;
      void loadList();
    } catch (error) { fail(error); }
    finally { button.disabled = false; }
  }
  async function loadInherit() {
    const box = $("claude-inherit"), from = project;
    try {
      const result = await ask("harness.inherit");
      if (from === project) box.checked = !!result?.enabled;
    } catch (error) {}
  }

  /* 项目文件：只读，点开一层才读一层 */
  const fileSize = bytes => bytes < 1024 ? bytes + " B" : bytes < 1048576 ? Math.round(bytes / 1024) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
  async function fillFolder(list, path) {
    const from = project;
    let result;
    try { result = await ask("harness.files", {path}); }
    catch (error) {
      if (from === project) list.replaceChildren(node("li", "side-empty", String(error?.message || "没能读到这个文件夹")));
      return false;
    }
    if (from !== project) return false;
    const items = result.entries.map(entry => {
      const item = node("li"), button = node("button", "file-row");
      button.type = "button";
      button.dataset.kind = entry.kind;
      button.title = entry.path;
      button.append(node("span", "file-mark"), node("span", "file-name", entry.name));
      if (entry.kind === "dir") {
        button.setAttribute("aria-expanded", "false");
        const children = node("ul");
        children.hidden = true;
        button.onclick = async () => {
          const show = children.hidden;
          button.setAttribute("aria-expanded", String(show));
          children.hidden = !show;
          if (show && !children.childElementCount) {
            children.append(node("li", "side-empty", "正在读取…"));
            await fillFolder(children, entry.path);
          }
        };
        item.append(button, children);
      } else {
        button.onclick = () => openFile(entry.path);
        if (entry.path === previewPath) button.setAttribute("aria-current", "true");
        item.append(button);
      }
      return item;
    });
    if (!items.length) items.push(node("li", "side-empty", "空文件夹"));
    if (result.truncated) items.push(node("li", "side-empty", "内容太多，只列出前 500 项"));
    list.replaceChildren(...items);
    return true;
  }
  async function openTree() {
    if (!project || treeProject === project) return;
    treeProject = project;
    const list = node("ul", "file-tree");
    list.append(node("li", "side-empty", "正在读取…"));
    $("file-tree").replaceChildren(list);
    if (!await fillFolder(list, "") && treeProject === project) treeProject = "";
  }
  async function openFile(path) {
    const seq = ++previewSeq;
    let result;
    try { result = await ask("harness.file", {path}); }
    catch (error) { return fail(error); }
    if (seq !== previewSeq) return;
    previewPath = path;
    const note = {secret:"这类文件常放密钥，不在这里显示内容。", binary:"这不是文本文件，不能预览。"}[result.kind]
      || (result.truncated ? "文件太大，只显示开头 200 KB（共 " + fileSize(result.size) + "）。" : "");
    $("file-path").textContent = path;
    $("file-path").title = path;
    $("file-note").textContent = note;
    $("file-note").hidden = !note;
    $("file-body").textContent = result.text;
    $("file-body").hidden = result.kind !== "text";
    $("file-body").scrollTop = 0;
    const opening = $("file-preview").hidden;
    $("file-preview").hidden = false;
    markFile();
    if (opening) animateUI($("file-preview"), [{opacity:0,transform:"translateX(24px)"},{opacity:1,transform:"none"}], 220, "--ease-out");
  }
  function closeFile() {
    if ($("file-preview").hidden) return;
    const back = $("file-preview").contains(document.activeElement);
    previewSeq++;
    $("file-preview").hidden = true;
    $("file-body").textContent = "";
    const row = $("file-tree").querySelector('[aria-current="true"]');
    previewPath = "";
    markFile();
    if (back) (row?.offsetWidth ? row : toggle).focus({preventScroll:true});
  }
  function markFile() {
    $("file-tree").querySelectorAll('.file-row[data-kind="file"]').forEach(row => {
      if (row.title === previewPath) row.setAttribute("aria-current", "true");
      else row.removeAttribute("aria-current");
    });
  }

  function selected() {
    const agent = harness.currentAgent();
    $("conversation-new").textContent = "＋ 新对话 · " + harness.member(agent).label;
    const isClaude = !!claudeAgent();
    if ($("side-claude").hidden === isClaude) {
      $("side-claude").hidden = !isClaude;
      sessionsOpen = false;
      paintAppSessions();
    }
    paintList();
    void checkNews();
  }
  function shown() {
    if (!project) return;
    moveSegment($("side-seg"), false);
    moveSegment($("fold-seg"), false);
    selected();
    void loadList();
    void loadInherit();
    if (pane === "files") void openTree();
  }

  $("conversation-new").onclick = newConversation;
  toggle.onclick = () => { open = !open; applySide(true); };
  document.querySelectorAll("#side-seg button").forEach(button => {
    button.onclick = () => { if (pane !== button.dataset.side) { pane = button.dataset.side; applyPane(true); } };
  });
  $("claude-handoff").onclick = handoff;
  $("claude-sessions-toggle").onclick = () => { sessionsOpen = !sessionsOpen; paintAppSessions(); };
  $("claude-news-sync").onclick = syncNews;
  $("claude-inherit").onchange = async event => {
    const box = event.target, enabled = box.checked;
    box.disabled = true;
    try {
      await ask("harness.set_inherit", {enabled});
      showToast(enabled ? "已开启。在 Claude 应用里开新会话时，会自动带上 orch 的进展" : "已关闭，配置里的那一条也删掉了");
    } catch (error) { box.checked = !enabled; fail(error); }
    finally { box.disabled = false; }
  };
  $("file-close").onclick = closeFile;
  $("file-cite").onclick = () => harness.cite(previewPath);
  narrow.addEventListener("change", () => {
    open = !narrow.matches && lsGet("orch.chatSide") !== "0";
    applySide(false);
  });
  window.addEventListener("focus", () => void checkNews());
  document.addEventListener("keydown", event => {
    if (!pageActive("chat") || event.defaultPrevented || document.querySelector("dialog[open],.welcome:not([hidden]),#state-card:not([hidden])")) return;
    if (event.key === "Escape" && !$("file-preview").hidden) { event.preventDefault(); closeFile(); return; }
    if (!event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.code === "Digit1") { event.preventDefault(); toggle.click(); }
    else if (event.code === "KeyH" && !$("harness-grid-toggle").hidden) { event.preventDefault(); $("harness-grid-toggle").click(); }
    else if (event.code === "Digit2") {
      event.preventDefault();
      if (!$("file-preview").hidden) closeFile();
      else { open = true; pane = "files"; applySide(true); applyPane(true); }
    }
  });
  applySide(false);
  applyPane(false);

  window.orchConversations = {
    selected, shown, makeRoom, changed:refreshSoon,
    setProject(next) {
      if (next === project) return;
      project = next;
      rows = null;
      listing++; newsSeq++; previewSeq++;
      treeProject = "";
      sessionsOpen = false;
      paintAppSessions();
      closeFile();
      $("claude-news").hidden = true;
      $("conversation-list").replaceChildren();
      $("file-tree").replaceChildren();
      if (pageActive("chat")) shown();
    }
  };
})();
