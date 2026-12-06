"use strict";
/* ── 角色舱 ─────────────────────────────────── */
const CHARACTERS = {
  claude: {agents:["claude","claude-review"], lines:{
    idle:"架构就绪，静候下一条指令", working:"统筹推演中 · {N} 项并行",
    done:"边界与方案已就位，请检阅", failed:"链路出现异常，正在定位原因"
  }},
  gemini: {agents:["gemini"], lines:{
    idle:"有新需求吗？我脑子里已经转出三版了", working:"正在翻找反常识的解法……",
    done:"提案写好了，这次不落俗套", failed:"唔，刚才那步卡住了，帮我看看日志"
  }},
  chatgpt: {agents:["codex","chatgpt"], lines:{
    idle:"银龙工坊静待派单", working:"正在编织代码 · {elapsed}",
    done:"已按规约交付，回执就绪", failed:"执行受阻，已保留现场供排查"
  }},
  deepseek: {agents:["deepseek"], lines:{
    idle:"甲板整洁，随时可以顶班", working:"收到交接，全力施工中 · {elapsed}",
    done:"妥当收尾啦，请指挥官验收", failed:"抱歉出了点岔子，日志已经整理好了"
  }}
};
const CHAR_STATUS = {idle:"待命", working:"工作中", done:"交付了", failed:"失败了"};
const CHAR_GLYPH = {idle:"○", working:"▶", done:"✓", failed:"✗"};
const portraits = new Map();
const bays = [...document.querySelectorAll(".char-bay")].map(el => {
  const key = el.dataset.char;
  return {
    key, el, name:el.querySelector(".char-name").textContent,
    badge:document.querySelector('[data-badge="' + key + '"]'),
    light:document.querySelector(".ambient-light.char-" + key),
    layers:[...el.querySelectorAll(".char-still")], blink:el.querySelector(".char-blink"),
    art:el.querySelector(".char-art"), bubble:el.querySelector(".char-bubble"),
    trigger:el.querySelector(".bay-trigger"), actions:el.querySelector(".bay-actions"),
    logs:el.querySelector("[data-bay-log]"), retry:el.querySelector("[data-bay-retry]"),
    status:el.querySelector(".char-status"), indicator:el.querySelector(".char-indicator"),
    detail:el.querySelector(".char-detail"), task:el.querySelector(".char-task"),
    view:{state:"idle"}, layer:0, portraitToken:0, speaking:0, blinking:0, celebration:0
  };
});
let characterHighlight = null, characterHighlightTimer = 0;
let stageFolded = lsGet("orch.characters") === "1";
let deckTrigger = null;
let stageAnimation = null;

function portrait(key, pose) {
  const url = "/assets/characters/" + key + "/" + pose + ".webp";
  if (!portraits.has(url)) {
    portraits.set(url, new Promise(resolve => {
      const img = new Image();
      img.onload = () => resolve(url);
      img.onerror = () => resolve(null);
      img.src = url;
    }));
  }
  return portraits.get(url);
}

async function showPortrait(bay, pose) {
  const token = ++bay.portraitToken;
  const prev = bay.layers[bay.layer];
  const nextIndex = 1 - bay.layer;
  const next = bay.layers[nextIndex];
  const img = next.querySelector("img"), fallback = next.querySelector(".char-fallback");
  const url = await portrait(bay.key, pose);
  if (token !== bay.portraitToken) return;
  img.hidden = true;
  fallback.hidden = false;
  if (url) {
    img.src = url;
    const decoded = await img.decode().then(() => true, () => false);
    if (token !== bay.portraitToken) return;
    img.hidden = !decoded;
    fallback.hidden = decoded;
  } else {
    img.removeAttribute("src");
  }
  next.dataset.portrait = pose;
  next.classList.add("is-current");
  prev.classList.remove("is-current");
  bay.layer = nextIndex;
  scheduleBlink(bay);
}

function scheduleBlink(bay) {
  clearTimeout(bay.blinking);
  bay.blink.classList.remove("is-blinking");
  if (bay.installState || document.hidden || reduced || stageFolded || (narrowStage.matches && !deckTrigger) ||
      (bay.key === "claude" && bay.view.state === "done") ||
      bay.view.state === "failed" || bay.layers[bay.layer].querySelector("img").hidden) return;
  bay.blinking = setTimeout(() => {
    bay.blink.style.setProperty("--tilt", Math.random() < .5 ? "-.5deg" : ".5deg");
    bay.blink.classList.add("is-blinking");
    bay.blinking = setTimeout(() => scheduleBlink(bay), 240);
  }, 4500 + Math.random() * 2000);
}

function setCharacterText(el, value) {
  el.textContent = value || "";
  el.title = value || "";
  el.hidden = !value;
}

function tickCharacters() {
  for (const bay of bays) {
    if (bay.installState) {
      paintBayInstallCopy(bay);
      continue;
    }
    const {state:pose, since, detail} = bay.view;
    const started = parseTime(since);
    const seconds = started && Math.max(0, Math.floor((Date.now() - started) / 1000));
    const elapsed = seconds == null ? "—" : pad2(Math.floor(seconds / 60)) + ":" + pad2(seconds % 60);
    const status = CHAR_STATUS[pose] + (pose === "working" ? " · " + elapsed : "");
    let line = CHARACTERS[bay.key].lines[pose];
    if (bay.key === "claude" && pose === "working") {
      const parallel = String(detail || "").match(/(\d+)\s*项并行/);
      if (parallel && Number(parallel[1]) >= 2) line = line.replace("{N}", parallel[1]);
      else if (detail === "审查中") line = "正在审查变更与边界，请稍候";
      else if (detail === "执行中") line = "正在亲自处理任务 · {elapsed}";
      else line = "统筹推演中 · 1 项进行中";
    }
    line = line.replace("{elapsed}", elapsed);
    if (bay.status.textContent !== status) bay.status.textContent = status;
    if (bay.bubble.textContent !== line) bay.bubble.textContent = line;
    if (window.orchHarness?.desktop) paintHarnessCharacter(bay);
    if (bay.helloUntil > Date.now()) bay.bubble.textContent = INSTALL_HELLO[bay.key];
    bay.badge.title = bay.name + "，" + bay.status.textContent;
    bay.badge.setAttribute("aria-label", bay.badge.title);
  }
  const decision = $("proj-decision");
  if (decision) decision.hidden = !["claude","gemini","chatgpt","deepseek"].some(agent =>
    window.orchHarness?.signal([agent]) === "awaiting_approval");
  starfield.updateClusters();
}

function paintHarnessCharacter(bay) {
  const signal = window.orchHarness.signal(CHARACTERS[bay.key].agents);
  const phase = {listening:"倾听中", responding:"回应中", awaiting_approval:"等你确认", done:"回复好了"}[signal];
  const pose = signal === "done" ? "done" : signal === "responding" || signal === "awaiting_approval"
    ? "working" : bay.view.state;
  for (const node of [bay.el, bay.badge]) {
    if (signal) node.dataset.console = signal;
    else delete node.dataset.console;
    node.dataset.state = pose;
  }
  bay.light.classList.toggle("is-working", pose === "working");
  bay.indicator.textContent = signal === "awaiting_approval" ? "◆" : CHAR_GLYPH[pose];
  if (phase) bay.status.textContent = phase;
  if (signal === "awaiting_approval") bay.bubble.textContent = "这一步需要你点头放行。";
  if (bay.harnessPose !== pose) {
    bay.harnessPose = pose;
    showPortrait(bay, pose);
  }
  if (signal === "done" && bay.harnessSignal !== "done" && !reduced && !document.hidden) {
    clearTimeout(bay.celebration);
    bay.el.classList.add("is-celebrating");
    bay.celebration = setTimeout(() => bay.el.classList.remove("is-celebrating"), 420);
  }
  bay.harnessSignal = signal;
}

function paintBayInstallCopy(bay) {
  const {installState, tool, installer} = bay;
  const page = downloadOpened.has(tool?.id);
  const busy = installState === "installing", failed = installState === "install_failed";
  const status = busy ? "正在安装… · " + installElapsed(installer) : failed ? "安装未完成" : "尚未安装Agent";
  const canInstall = !!tool?.can_install;
  const detail = busy ? INSTALL_PHASE[installer?.stage] || INSTALL_PHASE["准备环境"]
    : failed ? "" : page ? INSTALL_PAGE : canInstall ? "点击自动安装" : "请在环境自检中查看";
  if (bay.status.textContent !== status) bay.status.textContent = status;
  if (bay.detail.textContent !== detail) setCharacterText(bay.detail, detail);
  // 三角形正下方的大字（名牌里的状态行在安装态下隐藏）
  const title = bay.el.querySelector(".bay-install-title"), hint = bay.el.querySelector(".bay-install-hint");
  if (title.textContent !== status) title.textContent = status;
  const hintText = failed ? INSTALL_FAILED : detail;
  if (hint.textContent !== hintText) hint.textContent = hintText;
  const task = failed ? INSTALL_FAILED : "";
  if (bay.task.textContent !== task) setCharacterText(bay.task, task);
  bay.indicator.textContent = busy ? "◌" : "!";
  bay.el.toggleAttribute("data-install-ready", canInstall && !page && !busy && !failed);
  bay.trigger.disabled = busy || failed;
  bay.trigger.setAttribute("aria-label", bay.name + "，" + status + (detail ? "，" + detail : ""));
  bay.actions.hidden = !(busy || failed || page);
  bay.logs.textContent = page ? "重新检测" : busy ? "查看安装日志" : "查看日志";
  bay.retry.hidden = !failed || !canInstall;
  bay.badge.title = bay.name + "，" + status;
  bay.badge.setAttribute("aria-label", bay.badge.title);
}

function updateBayInstall(bay, projectChanged) {
  // 先看驾驶舱自己的成员；正在展示的那条记录可能属于别人（例如 Claude 席位上显示 Gemini 的验收）
  const names = [...CHARACTERS[bay.key].agents, bay.view.agent].filter(Boolean);
  const agent = names.map(name => doctorAgents.find(item => item.name === name)).find(Boolean);
  const tool = installTools.find(item => item.id === agent?.install_kind);
  const status = tool && installStatus(tool), previous = bay.installState;
  bay.tool = tool;
  bay.installer = status;
  // The CLI can appear on PATH before its installer finishes verifying it.
  const busy = tool && (installing(status) || installPending.has(tool.id));
  bay.installState = busy ? "installing" : agent?.ok === false
    ? status?.state === "failed" ? "install_failed" : "uninstalled" : "";
  bay.el.toggleAttribute("data-install", !!bay.installState);
  if (bay.installState) {
    bay.el.dataset.state = bay.badge.dataset.state = bay.installState;
    bay.light.classList.remove("is-working");
    delete bay.el.dataset.console;
    delete bay.badge.dataset.console;
    if (!previous) {
      ++bay.portraitToken;
      scheduleBlink(bay);
    }
    paintBayInstallCopy(bay);
    return true;
  }
  bay.actions.hidden = true;
  bay.el.removeAttribute("data-install-ready");
  bay.trigger.disabled = false;
  bay.trigger.setAttribute("aria-label", bay.name + (activeCharacterRun(bay) ? "，查看正在执行的任务" : "，打开对话"));
  if (previous && agent?.ok && !projectChanged) {
    starfield.shatter(bay);
    bay.el.classList.add("is-arriving");
    setTimeout(() => bay.el.classList.remove("is-arriving"), reduced ? 120 : 450);
    const project = state.projectId;
    setTimeout(() => {
      if (bay.installState || project !== state.projectId) return;
      bay.helloUntil = Date.now() + 3500;
      tickCharacters();
      speak(bay);
    }, reduced ? 120 : 310);
    showToast((tool?.label || bay.name) + " 安装完成，已自动接入指挥台");
    bay.commanderPose = null;
    bay.portraitToken = 0;
    if (bay.actions.contains(document.activeElement)) bay.trigger.focus({preventScroll:true});
  }
  return false;
}

function speak(bay) {
  clearTimeout(bay.speaking);
  bay.el.classList.add("is-speaking");
  bay.speaking = setTimeout(() => bay.el.classList.remove("is-speaking"), 3500);
}

function characterLane(bay) {
  const aliases = CHARACTERS[bay.key].agents;
  const keys = (state.workflow?.nodes || []).map(node => node.key);
  return [bay.view.agent, ...aliases].find(key => aliases.includes(key) && keys.includes(key));
}

function activeCharacterRun(bay) {
  const aliases = CHARACTERS[bay.key].agents;
  return state.runs.find(run => run.status === "running" && aliases.includes(run.agent));
}

function clearCharacterHighlight() {
  clearTimeout(characterHighlightTimer);
  if (!characterHighlight) return;
  characterHighlight = null;
  paintHighlight();
}

function renderCharacters(projectChanged) {
  const lit = new Map();
  for (const bay of bays) {
    const info = state.characters[bay.key];
    const pose = info && Object.hasOwn(CHAR_STATUS, info.state) ? info.state : "idle";
    const was = bay.view.state;
    bay.view = {...info, state:pose};
    const color = "var(--char-" + bay.key + ")";
    if (updateBayInstall(bay, projectChanged)) continue;
    bay.el.dataset.state = bay.badge.dataset.state = pose;
    bay.light.classList.toggle("is-working", pose === "working");
    bay.indicator.textContent = CHAR_GLYPH[pose];
    const detailText = bay.view.detail && bay.view.detail !== CHAR_STATUS[pose] ? bay.view.detail : "";
    setCharacterText(bay.detail, detailText);
    setCharacterText(bay.task, bay.view.title);
    if (!window.orchHarness?.desktop &&
        (!bay.portraitToken || pose !== was)) showPortrait(bay, pose);
    if (projectChanged || pose !== was) {
      clearTimeout(bay.celebration);
      bay.el.classList.remove("is-celebrating");
      scheduleBlink(bay);
      if (projectChanged) {
        clearTimeout(bay.speaking);
        bay.el.classList.remove("is-speaking");
      } else {
        speak(bay);
        if (was === "working" && pose === "done" && !reduced && !document.hidden) {
          bay.el.classList.add("is-celebrating");
          bay.celebration = setTimeout(() => bay.el.classList.remove("is-celebrating"), 420);
        }
      }
    }
    const lane = characterLane(bay);
    if (lane && pose === "working") lit.set(lane, {color, side:bay.el.closest("#rail-right") ? "100%" : "0%"});
  }
  document.querySelectorAll(".lane").forEach(el => {
    const light = lit.get(el.dataset.key);
    el.classList.toggle("is-lit", !!light);
    if (light) {
      if (light.color) el.style.setProperty("--lane-light", light.color);
      el.style.setProperty("--light-origin", light.side);
    }
  });
  tickCharacters();
}

function closeCharacterDeck(restoreFocus) {
  if (!deckTrigger) return;
  deckTrigger.setAttribute("aria-expanded", "false");
  const deck = $("character-deck");
  if (!document.hidden) {
    const sides = narrowStage.matches ? [deck] : [$("rail-right")];
    for (const side of sides) tabOut(side, null, 130, "translateY(-4px) scale(.96)");
  }
  deck.classList.remove("is-open");
  if (restoreFocus) deckTrigger.focus();
  deckTrigger = null;
  starfield.geometry();
  invalidateOptics();
  bays.forEach(scheduleBlink);
}

function applyCharacterStage(save) {
  if (stageFolded && ($("character-deck").contains(document.activeElement) ||
      $("char-badges").contains(document.activeElement))) $("stage-toggle").focus();
  $("stage").classList.toggle("is-folded", stageFolded);
  $("char-badges").hidden = stageFolded;
  $("stage-toggle").setAttribute("aria-pressed", String(!stageFolded));
  if (stageFolded) closeCharacterDeck(false);
  if (save) lsSet("orch.characters", stageFolded ? "1" : "0");
  starfield.geometry();
  invalidateOptics();
  bays.forEach(scheduleBlink);
}

function toggleCharacterStage() {
  stageFolded = !stageFolded;
  stageAnimation?.cancel();
  const wings = $("character-deck");
  const wide = !narrowStage.matches;
  const center = document.querySelector(".console");
  const before = center.getBoundingClientRect();
  if (stageFolded && !document.hidden && wide) {
    clearTabOutCopies();
    for (const rail of wings.children) {
      const copy = rail.cloneNode(true), rect = rail.getBoundingClientRect();
      if (!rect.width) continue;
      const shift = rail.id === "rail-left" ? -14 : 14;
      copy.removeAttribute("id");
      copy.classList.add("tab-out-copy");
      copy.inert = true;
      copy.setAttribute("aria-hidden","true");
      Object.assign(copy.style,{left:rect.left + "px",top:rect.top + "px",width:rect.width + "px",height:rect.height + "px"});
      $("stage").after(copy);
      tabOutCopies.add(copy);
      animateUI(copy,[{opacity:1},{opacity:0,transform:"translateX(" + shift + "px)"}],160,"--ease-in")
        .finished.then(() => { copy.remove(); tabOutCopies.delete(copy); }, () => { copy.remove(); tabOutCopies.delete(copy); });
    }
  }
  applyCharacterStage(true);
  if (!wide || document.hidden) return;
  const after = center.getBoundingClientRect();
  if (!reduced && before.width && after.width) {
    stageAnimation = center.animate([{transformOrigin:"left center",transform:"translateX(" + (before.x-after.x) +
      "px) scaleX(" + before.width/after.width + ")"},{transformOrigin:"left center",transform:"none"}],
      {duration:stageFolded ? 160 : 220,easing:cssValue(stageFolded ? "--ease-in" : "--ease-out")});
  }
  if (!stageFolded) {
    for (const rail of wings.children) {
      const shift = rail.id === "rail-left" ? -14 : 14;
      animateUI(rail,[{opacity:0,transform:"translateX(" + shift + "px)"},{opacity:1,transform:"none"}],220,"--ease-out");
    }
  } else if (reduced) {
    animateUI(center,[{opacity:.85},{opacity:1}],160,"--ease-in");
  }
}

function bindCharacters() {
  $("stage-toggle").onclick = toggleCharacterStage;
  narrowStage.addEventListener("change", () => { closeCharacterDeck(false); applyCharacterStage(false); });
  for (const bay of bays) {
    bay.trigger.onclick = () => {
      if (bay.installState) {
        if (bay.tool?.can_install && !downloadOpened.has(bay.tool.id)) requestInstall(bay.tool.id);
        else { openInstallCenter(bay.tool?.id); loadDoctor(); }
        return;
      }
      speak(bay);
      const key = characterLane(bay);
      const aliases = CHARACTERS[bay.key].agents;
      const active = activeCharacterRun(bay);
      if (!active && state.projectId) {
        closeCharacterDeck(false);
        window.orchHarness.focusMember(key || aliases[0]);
        return;
      }
      const toggledOff = !!key && key === characterHighlight;
      clearTimeout(characterHighlightTimer);
      characterHighlight = toggledOff ? null : key;
      setHover(null);
      if (toggledOff) return;
      const lane = [...$("lanes").children].find(el => el.dataset.key === characterHighlight);
      if (lane) lane.scrollIntoView({block:"nearest", inline:"nearest"});
      const run = runById(bay.view.run_id) || active;
      if (run) { closeCharacterDeck(true); openRun(run.id); }
      else if (characterHighlight) characterHighlightTimer = setTimeout(clearCharacterHighlight, 2500);
    };
    bay.logs.onclick = () => {
      if (downloadOpened.has(bay.tool?.id)) { doctorDismissed = false; loadDoctor(true); }
      else { closeCharacterDeck(false); openInstallCenter(bay.tool?.id); }
    };
    bay.retry.onclick = () => requestInstall(bay.tool?.id);
    bay.badge.onclick = event => {
      event.stopPropagation();
      const wasOpen = deckTrigger === bay.badge;
      closeCharacterDeck(false);
      if (wasOpen) return;
      deckTrigger = bay.badge;
      deckTrigger.setAttribute("aria-expanded", "true");
      $("character-deck").classList.add("is-open");
      const deck = narrowStage.matches ? $("character-deck") : $("rail-right");
      animateUI(deck,[{opacity:0,transform:"translateY(-4px) scale(.96)"},{opacity:1,transform:"none"}],180,"--ease-out");
      (bay.trigger.disabled ? bay.logs : bay.trigger).focus({preventScroll:true});
      speak(bay);
      invalidateOptics();
      bays.forEach(scheduleBlink);
    };
  }
  applyCharacterStage(false);
  const preload = () => bays.forEach(bay => Object.keys(CHAR_STATUS).forEach(pose => portrait(bay.key, pose)));
  if (window.requestIdleCallback) window.requestIdleCallback(preload, {timeout:1000});
  else setTimeout(preload, 0);
}

