"use strict";
/* ── 三页外壳：总览 / 对话 / 事件 ─────────────── */
const PAGES = ["overview", "chat", "events"];
const pageNodes = Object.fromEntries(PAGES.map(name => [name, $("pages").querySelector('.page[data-page="' + name + '"]')]));
const pageButtons = Object.fromEntries(PAGES.map(name => [name, $("page-rail").querySelector('[data-page="' + name + '"]')]));
const eventsPreviewWide = window.matchMedia("(min-width: 1056px)");
let activePage = PAGES.includes(lsGet("orch.page")) ? lsGet("orch.page") : "overview";
let pageMotion = [], pageTurn = 0;

function pageActive(name) { return activePage === name; }

function setPageBadge(name, kind) {
  const button = pageButtons[name];
  if (!button || (button.dataset.badge || "") === kind) return;
  button.dataset.badge = kind;
  const label = {overview:"总览", chat:"对话", events:"事件"}[name];
  const note = {wait:"等你确认", end:"有新结果", bad:"有任务失败"}[kind];
  button.setAttribute("aria-label", note ? label + "，" + note : label);
}

/* 事件页够宽时，任务详情停靠在右边；别的页仍然是滑出的抽屉。 */
function drawerDocked() { return pageActive("events") && eventsPreviewWide.matches; }
function placeDrawer() {
  const drawer = $("drawer"), docked = drawerDocked(), home = docked ? $("events-preview") : document.body;
  if (drawer.parentNode === home) return;
  if (!docked && sel) closeDrawer();
  if (docked) {
    home.append(drawer);
    $("scrim").classList.remove("open");
    drawerFocusReturn = null;
  } else $("scrim").after(drawer);
}

function movePageMarker(play) {
  const marker = $("page-marker"), button = pageButtons[activePage];
  if (!button.offsetHeight) return;
  const old = marker.getBoundingClientRect();
  marker.getAnimations().forEach(animation => animation.cancel());
  marker.style.top = button.offsetTop + "px";
  marker.style.height = button.offsetHeight + "px";
  if (!play || reduced || !old.height) return;
  const next = marker.getBoundingClientRect(), shift = old.top - next.top;
  // 先朝目标拉长，再收回来：看得出是同一块光从旧页滑到了新页
  marker.animate([
    {transform:"translateY(" + shift + "px) scaleY(1)"},
    {transform:"translateY(" + shift * .35 + "px) scaleY(1.45)", offset:.42},
    {transform:"none"}
  ], {duration:300, easing:cssValue("--ease-move")});
}

function renderPage() {
  if (pageActive("overview")) {
    if (state.workflow) renderOverview();
    moveSegment($("view-seg"), false);
    moveSegment($("mode-seg"), false);
    starfield.geometry();
  } else if (pageActive("events")) renderEvents();
  else window.orchHarness?.shown?.();
  invalidateOptics();
}

/* 真正有玻璃底的是面板，不是整页。给整页加透明度会让面板的背景模糊在动画里消失、结束时跳一下，
   所以动的是每块面板自己。 */
function pagePanels(page) {
  if (page.dataset.page !== "overview") return [...page.children].filter(el => el.offsetWidth);
  return [$("rail-left"), ...page.querySelector(".console").children, $("rail-right")].filter(el => el && el.offsetHeight);
}

function playPageTurn(from, to, dir) {
  const turn = ++pageTurn;
  const finish = () => { if (turn === pageTurn) { from.hidden = true; from.inert = false; } };
  if (reduced || document.hidden) {
    finish();
    if (!document.hidden) pageMotion.push(to.animate([{opacity:0},{opacity:1}], {duration:120, easing:cssValue("--ease-out")}));
    return;
  }
  const out = pagePanels(from).map(el => el.animate(
    [{opacity:1, transform:"none"}, {opacity:0, transform:"translateY(" + -28 * dir + "px) scale(.985)"}],
    {duration:150, easing:cssValue("--ease-in"), fill:"forwards"}));
  const panels = pagePanels(to);
  if (dir < 0) panels.reverse();
  const enter = panels.map((el, i) => el.animate(
    [{opacity:0, transform:"translateY(" + 36 * dir + "px) scale(.985)"}, {opacity:1, transform:"none"}],
    {duration:280, delay:20 + Math.min(i, 3) * 20, easing:cssValue("--ease-out"), fill:"backwards"}));
  const sweep = $("page-sweep").animate([
    {opacity:0, transform:"translateY(" + 60 * dir + "%)"},
    {opacity:1, offset:.3},
    {opacity:0, transform:"translateY(" + -60 * dir + "%)"}
  ], {duration:340, easing:cssValue("--ease-move")});
  pageMotion = [...out, ...enter, sweep];
  starfield.warp(dir);
  // 用计时器而不是动画的 finished：窗口被挡住时动画会停在半路，旧页就一直不收起来
  setTimeout(() => {
    if (turn !== pageTurn) return;
    finish();
    out.forEach(animation => animation.cancel());
  }, 160);
}

function showPage(name) {
  if (!PAGES.includes(name) || name === activePage) return;
  const dir = PAGES.indexOf(name) > PAGES.indexOf(activePage) ? 1 : -1;
  const from = pageNodes[activePage], to = pageNodes[name];
  const hadFocus = from.contains(document.activeElement);
  // 连着切：上一次还没走完就直接到位，从现在的页重新出发
  pageMotion.forEach(animation => animation.cancel());
  pageMotion = [];
  clearTabOutCopies();
  activePage = name;
  lsSet("orch.page", name);
  for (const page of Object.values(pageNodes)) {
    page.hidden = page !== from && page !== to;
    page.inert = page === from;
  }
  paintPageRail(true);
  placeDrawer();
  if (hadFocus) pageButtons[name].focus({preventScroll:true});
  renderPage();
  playPageTurn(from, to, dir);
}

function paintPageRail(play) {
  for (const name of PAGES) {
    if (name === activePage) pageButtons[name].setAttribute("aria-current", "page");
    else pageButtons[name].removeAttribute("aria-current");
  }
  movePageMarker(play);
}

function bindPages() {
  for (const name of PAGES) {
    pageButtons[name].onclick = () => showPage(name);
    pageNodes[name].hidden = name !== activePage;
  }
  document.querySelectorAll("[data-goto-page]").forEach(button => {
    button.onclick = () => showPage(button.dataset.gotoPage);
  });
  document.addEventListener("keydown", event => {
    if (!event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || event.defaultPrevented) return;
    const name = PAGES[["Digit1","Digit2","Digit3"].indexOf(event.code)];
    if (!name || document.querySelector("dialog[open],.dialog-layer:not([hidden]),.palette-layer:not([hidden]),.welcome:not([hidden])")) return;
    event.preventDefault();
    if (!event.repeat) showPage(name);
  });
  eventsPreviewWide.addEventListener("change", placeDrawer);
  window.addEventListener("resize", () => movePageMarker(false));
  document.fonts?.ready.then(() => movePageMarker(false));
  paintPageRail(false);
  placeDrawer();
}
