"use strict";
/* ── 指挥席：设置与 Harness 入口 ─────────────────
   0.7 起对话由 Harness 接管，旧的内置终端 / 聊天已经从页面移除。
   这里只保留设置、主题、Markdown 渲染（Harness 复用）和「指挥席」按钮。 */
const commanderDefaultSettings = {
  restore_last_project:true, autostart_tray:false, close_behavior:"ask",
  auto_model:false, theme:"twilight", starfield:"dynamic", vram:"standard"
};
const commander = {
  settings:{...commanderDefaultSettings},
  settingsRequested:false
};
const commanderProject = () => state.projectId
  ? {id:state.projectId, name:state.project, path:state.projectPath}
  : null;

// 项目切换时把 Harness 里正在看的对话同步过去。
function syncCommanderProject(project) {
  window.orchHarness?.sync(project?.id || "");
}

/* ── Markdown → DOM ───────────────────────────────
   Harness 的消息也走这里。模型输出一律用 textContent / DOM 节点拼出来，
   不把它当 HTML 解析。 */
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
// 代码块交给 codeBlock(正文, 语言) 来建；不给就是一段普通的 pre
function chatMarkdown(text, codeBlock) {
  const out = document.createDocumentFragment();
  const parts = String(text).split(/^```([^\n]*)\n?/m);
  // split 带捕获组：偶数位是正文，之后每两项是（语言, 代码或正文）交替
  let inCode = false, language = "";
  for (let i = 0; i < parts.length; i++) {
    if (i % 2 === 1) { inCode = !inCode; if (inCode) language = parts[i].trim().split(/\s+/)[0]; continue; }
    const body = parts[i];
    if (!body) continue;
    if (inCode) {
      const code = body.replace(/\n$/, "");
      if (codeBlock) { out.append(codeBlock(code, language)); continue; }
      const pre = chatNode("pre", "chat-code");
      pre.append(chatNode("code", "", code));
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

function bindCommander() {
  const toggle = () => window.orchHarness?.focusCommander();
  document.addEventListener("keydown", event => {
    if (!event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
        (event.code !== "Backquote" && event.key !== "`") || document.querySelector("dialog[open]")) return;
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) toggle();
  }, true);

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
  $("settings-cancel").onclick = () => $("settings-dialog").close();
  $("settings-dialog").addEventListener("close", () => $("more-toggle").focus());
  $("settings-dialog").addEventListener("cancel", event => {
    if ($("settings-save").disabled) event.preventDefault();
  });
}
