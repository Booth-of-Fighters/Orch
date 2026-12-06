"use strict";
/* ── 流转图 ─────────────────────────────────── */
const FLOW_PAD = 28;
const flowView = {top: 0, bottom: 300};      // 当前这张图在 0–300 坐标里实际用到的上下边界
// 这张图的骨架：你 → 总指挥 → 两列成员。左列是把关的（出方案、验收、审查），右列是干活的。
// 每个成员有一条自己的路，互不共用：
//   左列的成员：从总指挥右边各自的出口出来，各拐各的弯，进自己的节点；
//   右列的成员：分别从左列的上方、左列两行之间的空隙、左列的下方过去，再各自拐进节点。
// 路线都是横平竖直的，不从任何节点背后穿过；同一个成员的去程和回程并排走在它自己的路上。
let flowGrid = {cols: [], captions: [], capYs: [], lowY: 196};
let flowRoutes = new Map();        // 成员 key → 从总指挥到它的拐点
let flowNodeBoxes = [];
const FLOW_PAD_TOP = 34;           // 上面要放下列标题和「从上方绕」的那条线
function layoutNodes(nodes, commander, roles) {
  const pos = new Map();
  const put = (key, x, y, col) => pos.set(key, {key, x, y, col});
  put("user", 130, 150, "user");
  put(commander, 420, 150, "cmd");
  const rest = nodes.filter(n => n.key !== "user" && n.key !== commander);
  const n = rest.length;
  roles = roles || {};
  const gate = rest.filter(nd => nd.key === roles.plan || nd.key === roles.review);
  const exec = rest.filter(nd => !gate.includes(nd));
  let cols, captions = [];
  if (n >= 2 && gate.length && exec.length) {
    cols = [gate, exec];
    captions = ["方案 · 验收 · 审查", "执行"];
  } else if (n >= 4) {
    cols = [rest.slice(0, Math.ceil(n / 2)), rest.slice(Math.ceil(n / 2))];
  } else {
    cols = [rest];
  }
  // 图的高度是固定的，行数越少节点就能画得越大。两列用同一个行距，行就能对齐（节点高 60）。
  const rows = Math.max(1, ...cols.map(c => c.length));
  const pitch = rows <= 2 ? 92 : rows === 3 ? 76 : 66;
  const xs = cols.length === 2 ? [785, 1068] : [920];
  const rowY = (i, cnt) => 150 + (i - (cnt - 1) / 2) * pitch;
  cols.forEach((col, ci) => col.forEach((nd, i) => put(nd.key, xs[ci], rowY(i, col.length), ci === 0 ? "A" : "B")));
  let top = 150, bottom = 150;
  for (const p of pos.values()) { top = Math.min(top, p.y); bottom = Math.max(bottom, p.y); }
  flowView.top = top - 30 - FLOW_PAD_TOP;
  flowView.bottom = Math.max(bottom + 30 + FLOW_PAD, 150 + 30 + 34);       // 下面留一条回到「你」的通道

  // 右列每个成员从左列的哪条通道过去：上方、各行之间的空隙、下方，自上而下各占一条
  const aYs = (cols[0] || []).map((nd, i) => rowY(i, cols[0].length));
  const channels = aYs.length
    ? [aYs[0] - 30 - 26].concat(aYs.slice(1).map((y, i) => (y + aYs[i]) / 2), [aYs[aYs.length - 1] + 30 + 18])
    : [150];
  const b = cols[1] || [];
  const channelOf = i => channels[b.length === 1 ? Math.floor((channels.length - 1) / 2)
    : Math.round(i * (channels.length - 1) / (b.length - 1))];
  // 每条路从总指挥的哪一边出来：
  //   绕左列上方的从顶边出，绕下方的从底边出，其余的（去左列的、穿空隙的）从右边出。
  // 这样三拨线一开始就分在三个方向上。每个成员的路要留出一条「带」的宽度（去程、回程、交回给你，各错开 4），
  // 所以右边的出口间隔 11、拐弯处间隔 16，带和带之间不会碰到。
  const legs = [];
  (cols[0] || []).forEach(nd => legs.push({key: nd.key, col: "A", y: pos.get(nd.key).y, t: pos.get(nd.key).y, exit: "right"}));
  b.forEach((nd, i) => {
    const t = channelOf(i);
    const exit = aYs.length && t === channels[0] ? "top" : aYs.length && t === channels[channels.length - 1] ? "bottom" : "right";
    legs.push({key: nd.key, col: "B", y: pos.get(nd.key).y, t, order: i, exit});
  });
  const side = legs.filter(l => l.exit === "right");
  const fan = (list, sign) => list.forEach((l, j) => {
    const step = Math.min(14, 28 / list.length);
    l.dy = sign * (list.length - j) * step;              // 走得最远的用最靠外的出口
    l.turnX = 558 + j * 16;                              // 而且最先拐弯，所以彼此不交叉
  });
  fan(side.filter(l => l.t < 150).sort((p, q) => p.t - q.t), -1);
  fan(side.filter(l => l.t > 150).sort((p, q) => q.t - p.t), 1);
  ["top", "bottom"].forEach(exit => legs.filter(l => l.exit === exit).forEach((l, j) => { l.portX = 480 - j * 18; }));
  const P = (x, y) => ({x, y});
  const gapX = xs.length === 2 ? (xs[0] + 120 + xs[1] - 120) / 2 : 0;
  flowRoutes = new Map();
  for (const l of legs) {
    const dy = l.dy || 0, turnX = l.turnX || 600;
    const inX = (l.col === "A" ? xs[0] : xs[1]) - 120;
    const bx = gapX + ((l.order || 0) - (b.length - 1) / 2) * 12;              // 两列之间各拐各的
    let pts;
    if (l.exit === "top") pts = [P(l.portX, 120), P(l.portX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];
    else if (l.exit === "bottom") pts = [P(l.portX, 180), P(l.portX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];
    else if (l.col === "A") pts = [P(540, 150 + dy), P(turnX, 150 + dy), P(turnX, l.y), P(inX, l.y)];
    else pts = [P(540, 150 + dy), P(turnX, 150 + dy), P(turnX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];
    flowRoutes.set(l.key, {pts, exit: l.exit, inX, t: l.t});
  }
  flowGrid = {cols: xs, captions, lowY: 150 + 30 + 16, gapX,
    capYs: cols.map(col => rowY(0, col.length) - 30 - 8)};                    // 每列的小标题贴在自己那一列的上方
  return pos;
}
// 把一串拐点连成带圆角的折线
function roundedPath(points) {
  const pts = points.filter((p, i) => i === 0 || p.x !== points[i - 1].x || p.y !== points[i - 1].y);
  let d = "M" + pts[0].x + "," + pts[0].y;
  for (let i = 1; i < pts.length; i++) {
    const p = pts[i], prev = pts[i - 1], next = pts[i + 1];
    if (!next || (prev.x === p.x && p.x === next.x) || (prev.y === p.y && p.y === next.y)) {
      d += " L" + p.x + "," + p.y;
      continue;
    }
    const inLen = Math.hypot(p.x - prev.x, p.y - prev.y), outLen = Math.hypot(next.x - p.x, next.y - p.y);
    const r = Math.min(10, inLen / 2, outLen / 2);
    const ax = p.x - (p.x - prev.x) / inLen * r, ay = p.y - (p.y - prev.y) / inLen * r;
    const bx = p.x + (next.x - p.x) / outLen * r, by = p.y + (next.y - p.y) / outLen * r;
    d += " L" + ax + "," + ay + " Q" + p.x + "," + p.y + " " + bx + "," + by;
  }
  return d;
}
function pathFor(e, pos) {
  const a = pos.get(e.from), b = pos.get(e.to);
  if (!a || !b) return null;
  if (e.from === e.to) {
    const right = a.x + 120 + 130 <= 1192;
    const dir = right ? 1 : -1;
    const sx = a.x + 120 * dir;
    const up = Math.min(60, Math.max(18, a.y - flowView.top - 8));
    const down = Math.min(60, Math.max(18, flowView.bottom - 8 - a.y));
    return "M" + sx + "," + (a.y - 12) + " C" + (sx + 110 * dir) + "," + (a.y - up) + " " +
      (sx + 110 * dir) + "," + (a.y + down) + " " + sx + "," + (a.y + 12);
  }
  const L = n => ({x: n.x - 120, y: n.y}), R = n => ({x: n.x + 120, y: n.y});
  const P = (x, y) => ({x, y});
  const member = n => n.col === "A" || n.col === "B";
  // 每个成员一条五线谱，沿它自己的路走。两头落在节点的边上：总指挥那头按出口所在的边对齐（右端是半圆）。
  const along = key => {
    const route = flowRoutes.get(key);
    if (!route) return [];
    const pts = route.pts.map(p => P(p.x, p.y));
    const first = pts[0];
    if (route.exit === "right") first.x = 420 + 90 + Math.sqrt(Math.max(0, 900 - (first.y - 150) * (first.y - 150)));
    return pts;
  };
  let pts = null;
  if (a.col === "user" && b.col === "cmd") pts = [R(a), L(b)];
  else if (a.col === "cmd" && b.col === "user") pts = [L(a), R(b)];
  else if (a.col === "cmd" && member(b)) pts = along(e.to);
  else if (member(a) && b.col === "cmd") pts = along(e.from).reverse();   // 倒着画，音符的方向就是往回
  return pts && pts.length > 1 ? roundedPath(pts) : null;      // 成员之间没有直通的谱线，都经总指挥
}
// 统计模式下每个节点第二行写的内容：这个成员各类任务做了几次。
let flowStats = new Map();
const WF_SHORT = {plan:"方案", dispatch:"派活", review:"审查", accept:"验收", call:"调用"};
function statsByNode(wf) {
  const out = new Map();
  let total = 0;
  for (const v of statsEdges()) {
    out.set(v.to, v.lines.join(" · "));
    total += v.total;
  }
  out.set(wf.commander, total ? "共派出 " + total + " 次" : "还没有派出任务");
  return out;
}
function statsEdges() {
  const wf = state.workflow;
  const order = ["plan","dispatch","review","accept","call"];
  const map = new Map();
  for (const r of state.runs) {
    if (r.agent === wf.commander) continue;
    if (!map.has(r.agent)) map.set(r.agent, {agent:r.agent, counts:{}});
    const mine = map.get(r.agent);
    const kind = kindOf(r);
    mine.counts[kind] = (mine.counts[kind] || 0) + 1;
  }
  return [...map.values()]
    .sort((a, b) => a.agent.localeCompare(b.agent))
    .map(v => {
      const lines = order.filter(k => v.counts[k]).map(k => WF_SHORT[k] + " ×" + v.counts[k]);
      return {
        total: order.reduce((sum, k) => sum + (v.counts[k] || 0), 0),
        id: "stats-" + v.agent, from: wf.commander, to: v.agent, stats: true,
        label: lines.join(" · "), lines
      };
    });
}
function edgeKey(e) {
  if (e.need) return "need@need";
  if (e.baseline) return "staff@" + e.to + "@" + (e.flow ? "on" : "idle");
  if (e.stats) return "stats@" + e.to + "@" + (e.label || "");
  if (e.baseline) return "base@" + e.to;
  return (e.id || "edge") + "@" + (e.run_id || "");
}
// 「做什么 · 多久」
function buoyText(e) {
  const fallback = e.run_id ? runById(e.run_id) : null;
  const started = e.started || (fallback && fallback.started);
  const ended = e.ended || (fallback && fallback.ended);
  const took = fmtDur(started, e.recent ? ended : null);
  return [e.label, took && took !== "-" ? took : ""].filter(Boolean).join(" · ");
}
// 音符的样子。原点在第一个符头的中心；符头比谱线的间距大，为的是看得清。
// 每种都有两个朝向：符干朝上（符头在中线以下时用）和朝下（符头在中线以上时用，id 后面加 d），和真的乐谱一样，
// 这样音符上下各占十来个单位，不会一边倒地往上戳进旁边的节点。
//   heads  符头的位置（几个连在一起的音符就有几个）   hollow 空心（二分、全音符）   stem  有没有符干
//   flags  符尾几条（八分 1、十六分 2）               beams  符杠几条（连在一起的）   dot   附点
//   sign   前面的升号 / 降号
const NOTE_RECIPES = {
  q:  {heads: [[0, 0]]},                                              // 四分音符
  e:  {heads: [[0, 0]], flags: 1},                                    // 八分音符
  s:  {heads: [[0, 0]], flags: 2},                                    // 十六分音符
  h:  {heads: [[0, 0]], hollow: true},                                // 二分音符
  w:  {heads: [[0, 0]], hollow: true, stem: false},                   // 全音符
  dq: {heads: [[0, 0]], dot: true},                                   // 附点四分音符
  de: {heads: [[0, 0]], flags: 1, dot: true},                         // 附点八分音符
  b:  {heads: [[0, 0], [9.6, -2.6]], beams: 1},                       // 两个八分连在一起
  bs: {heads: [[0, 0], [9.6, -1.3]], beams: 2},                       // 两个十六分连在一起
  t:  {heads: [[0, 0], [9.2, -1.3], [18.4, -2.6]], beams: 1},         // 三个八分连在一起
  bf: {heads: [[0, -2.6], [9.6, 0]], beams: 1},                       // 两个八分，往下走（不叫 bd：那是 b 朝下的 id）
  sq: {heads: [[0, 0]], sign: "sharp"},                               // 升号 + 四分音符
  fe: {heads: [[0, 0]], flags: 1, sign: "flat"},                      // 降号 + 八分音符
};
function noteShape(id, r, down) {
  const n = v => +v.toFixed(2);
  const dir = down ? 1 : -1;                                          // 符干往哪边长：朝上是 −y
  let out = '<g id="flow-note-' + id + (down ? "d" : "") + '" class="note-shape">';
  for (const [x, y] of r.heads) {
    out += r.hollow
      ? '<ellipse class="hollow" cx="' + x + '" cy="' + y + '" rx="' + (r.stem === false ? 3.7 : 3.1) + '" ry="2.2" transform="rotate(-22 ' + x + " " + y + ')"/>'
      : '<ellipse cx="' + x + '" cy="' + y + '" rx="3.4" ry="2.5" transform="rotate(-22 ' + x + " " + y + ')"/>';
  }
  if (r.stem !== false) {
    // 符干：朝上的在符头右边，朝下的在左边。连在一起的几个，符干都顶到同一条斜线（符杠）上。
    const side = down ? -3.1 : 3.1, first = r.heads[0], last = r.heads[r.heads.length - 1];
    const tipY = x => {
      if (r.heads.length < 2) return first[1] + dir * 13.5;
      const y0 = first[1] + dir * 13.5, y1 = last[1] + dir * 13.5;
      return y0 + (y1 - y0) * (x - first[0]) / (last[0] - first[0]);
    };
    let d = "";
    for (const [x, y] of r.heads) d += "M" + n(x + side) + " " + n(y + dir) + "V" + n(tipY(x));
    // 符尾：从符干的顶端往符头这边弯回来；第二条比第一条靠里 3.6
    for (let k = 0; k < (r.flags || 0); k++) {
      d += "M" + n(first[0] + side) + " " + n(tipY(first[0]) - dir * 3.6 * k) + "c.7 " + n(-dir * 3.4) + " 4.9 " + n(-dir * 3.9) + " 3.5 " + n(-dir * 8.6);
    }
    out += '<path d="' + d + '"/>';
    // 符杠：2.4 粗的斜条，贴着符干的顶端；第二条靠里 3.6
    for (let k = 0; k < (r.beams || 0); k++) {
      const x0 = first[0] + side - 0.6, x1 = last[0] + side + 0.6, in0 = -dir * 3.6 * k;
      const y0 = tipY(first[0]) + in0, y1 = tipY(last[0]) + in0;
      out += '<polygon points="' + [x0, n(y0 + dir * 0.9), x1, n(y1 + dir * 0.9), x1, n(y1 - dir * 1.5), x0, n(y0 - dir * 1.5)].join(",") + '"/>';
    }
  }
  if (r.dot) out += '<circle cx="6.6" cy="-1.3" r="1.15"/>';
  if (r.sign === "sharp") out += '<path d="M-10.4 -4.4V5.2M-7.6 -5.2V4.4M-12 -.5L-6 -2.3M-12 3L-6 1.2"/>';
  if (r.sign === "flat") out += '<path d="M-10.6 -8.4V3c2.4 -1 4.3 -2.5 4.1 -4.3c-.2 -1.7 -2.5 -1.6 -4.1 .3"/>';
  return out + "</g>";
}
const NOTE_DEFS = Object.entries(NOTE_RECIPES).map(([id, r]) => noteShape(id, r, false) + noteShape(id, r, true)).join("");
// 每个成员的旋律从这一串里按自己的起点往下取。相邻的尽量不重样，长的短的、单个的连着的穿插开。
const NOTE_KINDS = ["e", "q", "b", "h", "s", "dq", "t", "q", "fe", "bs", "e", "w", "sq", "bf", "de", "q", "b", "s", "h", "t"];
const NOTE_LIFTS = [-2.6, 1.3, -1.3, 2.6, 1.3, -2.6, -1.3];      // 高低错开，落在线上或线间（半个线距 1.3 一级）
// 在一条有任务的五线谱上放音符。大约隔 46 放一个，每秒走 60，所以谱线长短不同、音符的疏密和快慢是一样的。
// 用 SVG 自带的动画沿路径走，不用脚本每帧去挪；系统开了「减少动态效果」时音符停在谱线上不动。
// 不画箭头，也不加尾迹（残影、流光都试过，按真实速度看还是干净的音符好看）。方向靠音符自己在走，
// 加上终点那头的终止线（一细一粗两道竖线）：音符从起点淡入，只走到终止线前，在那里淡出，不穿过去。
const NOTE_STOP = 13;                                                       // 音符走到离终点多远为止（终止线的细线在 8.2）
let flowTrackSeq = 0;
function addNotes(g, e, path) {
  const svgEl = (name, cls) => { const el = document.createElementNS(SVGNS, name); if (cls) el.setAttribute("class", cls); return el; };
  const at = len => path.getPointAtLength(Math.max(0, Math.min(e.len, len)));
  const angle = len => { const p = at(len - 1), q = at(len + 1); return Math.atan2(q.y - p.y, q.x - p.x); };
  // 终止线：垂直于谱线，刚好跨过五根线。粗的贴着终点，细的在它前面一点。
  const bar = (len, cls) => {
    const p = at(len), a = angle(len), nx = -Math.sin(a) * 5.65, ny = Math.cos(a) * 5.65;
    const line = svgEl("path", cls);
    line.setAttribute("d", "M" + (p.x - nx).toFixed(1) + "," + (p.y - ny).toFixed(1) + " L" + (p.x + nx).toFixed(1) + "," + (p.y + ny).toFixed(1));
    g.appendChild(line);
  };
  if (e.len > 24) { bar(e.len - 8.2, "barline"); bar(e.len - 3.4, "barline thick"); }
  // 音符走的路：原路截到终止线前。这条路本身不画，音符用 <mpath> 引用它。
  const reach = e.len - NOTE_STOP;
  if (reach < 30) return;
  let run = "";
  for (let s = 0; s < reach; s += 1.5) { const p = at(s); run += (s ? " L" : "M") + p.x.toFixed(2) + "," + p.y.toFixed(2); }
  const last = at(reach);
  run += " L" + last.x.toFixed(2) + "," + last.y.toFixed(2);
  const track = svgEl("path", "note-track");
  track.id = "flow-track-" + (++flowTrackSeq);
  track.setAttribute("d", run);
  g.appendChild(track);
  const span = track.getTotalLength();
  const count = Math.max(1, Math.round(span / 46));
  const gap = span / count;                                                // 相邻两个音符实际隔多远
  // 走一个间隔用的毫秒数取整，一整圈就是它的整数倍：开始时间都是整毫秒，音符之间的间隔不会算出误差
  const beat = Math.max(1, Math.round(gap / 60 * 1000));
  const lap = beat * count;
  const sec = ms => (ms / 1000).toFixed(3) + "s";
  // 起点淡入、到终止线前淡出：各占十来个单位
  const fadeIn = Math.min(0.2, 10 / span).toFixed(4), fadeOut = (1 - Math.min(0.2, 12 / span)).toFixed(4);
  let seed = 0;
  for (const ch of g.dataset.key) seed += ch.charCodeAt(0);       // 每个成员一段自己的旋律，重画时不变
  for (let i = 0; i < count; i++) {
    const lift = NOTE_LIFTS[(seed + i * 3) % NOTE_LIFTS.length];
    const note = svgEl("g", "note");
    const use = svgEl("use");
    use.setAttribute("href", "#flow-note-" + NOTE_KINDS[(seed + i) % NOTE_KINDS.length] + (lift < 0 ? "d" : ""));
    use.setAttribute("y", lift);
    note.appendChild(use);
    if (reduced) {
      const pt = track.getPointAtLength((i + 0.5) * gap);
      note.setAttribute("transform", "translate(" + pt.x.toFixed(1) + " " + pt.y.toFixed(1) + ")");
    } else {
      const begin = "-" + sec(beat * i);
      const move = svgEl("animateMotion");
      move.setAttribute("dur", sec(lap));
      move.setAttribute("begin", begin);
      move.setAttribute("repeatCount", "indefinite");
      const along = svgEl("mpath");
      along.setAttribute("href", "#" + track.id);
      move.appendChild(along);
      note.appendChild(move);
      const fade = svgEl("animate");
      fade.setAttribute("attributeName", "opacity");
      fade.setAttribute("values", "0;1;1;0");
      fade.setAttribute("keyTimes", "0;" + fadeIn + ";" + fadeOut + ";1");
      fade.setAttribute("dur", sec(lap));
      fade.setAttribute("begin", begin);
      fade.setAttribute("repeatCount", "indefinite");
      note.appendChild(fade);
    }
    g.appendChild(note);
  }
}
// 谱线上什么时候有音符：只有总指挥派出去、还在进行的任务。每个成员一条五线谱，音符从总指挥走向成员。
// 交付（成员交回来的东西）不走谱线，见下面的「飞回去的乐谱」。
function noteFlows(wf) {
  const flows = new Map();
  for (const e of wf.active_edges || []) {
    if (e.to && e.to !== wf.commander && e.to !== "user" && !flows.has(e.to)) flows.set(e.to, {color: agentColor(e.to)});
  }
  return flows;
}
// ── 交付：一页乐谱飞回去 ─────────────────────────
// 成员交回来的东西（回执、方案、验收结论、审查结果、返工）不占谱线：一页乐谱从交付的成员那里起飞，
// 划一道弧线，直接落到接收的人那里——交给总指挥的落到总指挥，呈交裁定、审查通过的落到「你」，返工的落到执行的人。
// 这样同一个成员一边在干活、一边交回上一件，两件事都看得见。
const FLIGHT_MS = 2400;
const flightSeen = new Map();          // 每次交付第一次看到的时刻：只飞一次，图重画了也接着原来的位置飞
let flowPos = new Map();
const SHEET_DEF = '<g id="flow-sheet" class="sheet-shape"><g transform="rotate(-8)">' +
  '<path class="paper" d="M-12 -15H6L12 -9V15H-12Z"/><path class="fold" d="M6 -15V-9H12"/>' +
  '<path class="rule" d="M-8 -4H8M-8 -1H8M-8 2H8M-8 5H8M-8 8H8"/>' +
  '<ellipse cx="-3.5" cy="6.5" rx="2.4" ry="1.8" transform="rotate(-22 -3.5 6.5)"/><ellipse cx="3.5" cy="3.5" rx="2.4" ry="1.8" transform="rotate(-22 3.5 3.5)"/>' +
  '<path class="stem" d="M-1.3 6V-4.8M5.7 3V-7.8"/><polygon points="-1.9,-5.9 6.3,-8.9 6.3,-6.7 -1.9,-3.7"/></g></g>';
function flightKey(e) {
  return (e.id || "back") + "@" + (e.run_id || e.from) + "@" + (e.ended || "");
}
// 从交付的人到接收的人，一道往上拱的弧线（二次贝塞尔）。返回路径和「走到 t 时在哪」。
function flightArc(e) {
  const a = flowPos.get(e.from), b = flowPos.get(e.to);
  if (!a || !b || e.from === e.to) return null;
  const rise = Math.max(30, Math.min(84, Math.hypot(b.x - a.x, b.y - a.y) * 0.3));
  const cx = (a.x + b.x) / 2, cy = Math.max(flowView.top + 4, Math.min(a.y, b.y) - rise);      // 不飞出图的上沿
  return {
    d: "M" + a.x + "," + a.y + " Q" + cx + "," + cy + " " + b.x + "," + b.y,
    at: t => ({x: (1 - t) * (1 - t) * a.x + 2 * t * (1 - t) * cx + t * t * b.x, y: (1 - t) * (1 - t) * a.y + 2 * t * (1 - t) * cy + t * t * b.y}),
  };
}
function addFlight(layer, e, key, elapsed) {
  const arc = flightArc(e);
  if (!arc) return;
  const svgEl = name => document.createElementNS(SVGNS, name);
  const g = svgEl("g");
  g.setAttribute("class", "flight" + (e.id === "failed" ? " bad" : ""));
  g.dataset.flight = key;
  g.style.setProperty("--c", agentColor(e.from));
  const sheet = svgEl("g");
  const use = svgEl("use");
  use.setAttribute("href", "#flow-sheet");
  sheet.appendChild(use);
  g.appendChild(sheet);
  if (reduced) {
    // 不动的时候：乐谱停在快到接收人的地方，「刚交付」的这几秒里一直在
    const pt = arc.at(0.8);
    g.setAttribute("transform", "translate(" + pt.x.toFixed(1) + " " + pt.y.toFixed(1) + ")");
  } else {
    // 开始时间按「第一次看到它」算，所以中途图重画了，乐谱接着原来的位置飞，不会从头再来
    const begin = (flowEl.getCurrentTime() - elapsed / 1000).toFixed(3) + "s", dur = (FLIGHT_MS / 1000) + "s";
    const anim = (name, attrs) => { const el = svgEl(name); for (const k in attrs) el.setAttribute(k, attrs[k]); el.setAttribute("begin", begin); el.setAttribute("dur", dur); el.setAttribute("fill", "freeze"); return el; };
    g.setAttribute("opacity", "0");
    g.appendChild(anim("animateMotion", {path: arc.d, calcMode: "spline", keyPoints: "0;1", keyTimes: "0;1", keySplines: "0.45 0 0.25 1"}));      // 起飞慢、中间快、落下慢
    g.appendChild(anim("animate", {attributeName: "opacity", values: "0;1;1;0", keyTimes: "0;0.12;0.86;1"}));
    sheet.appendChild(anim("animateTransform", {attributeName: "transform", type: "scale", values: "0.5;1.1;1.1;0.55", keyTimes: "0;0.2;0.8;1"}));
    setTimeout(() => pulseNode(e.to), Math.max(0, FLIGHT_MS * 0.86 - elapsed));      // 落到的时候，接收的人亮一下
    setTimeout(() => g.remove(), Math.max(0, FLIGHT_MS - elapsed) + 200);
  }
  layer.appendChild(g);
}
function pulseNode(key) {
  const node = nodeRefs.get(key);
  if (!node) return;
  node.classList.remove("got");
  void node.getBoundingClientRect();      // 让动画能重新开始
  node.classList.add("got");
  setTimeout(() => node.classList.remove("got"), 900);
}
// 每次刷新都调：新出现的交付起飞；图重画过（乐谱那一层没了）就把还在飞的补回来；不再是「刚交付」的收掉。
function paintFlights(wf) {
  const now = performance.now();
  for (const [key, seen] of flightSeen) if (now - seen > 60000) flightSeen.delete(key);
  let layer = flowEl.querySelector(".flights");
  const recent = statsMode ? [] : (wf.recent_edges || []);
  if (!recent.length) { if (layer) layer.remove(); return; }
  if (!layer) {
    layer = document.createElementNS(SVGNS, "g");
    layer.setAttribute("class", "flights");
    flowEl.appendChild(layer);            // 放在最后：飞在谱线和节点的上面
  }
  const keys = new Set(recent.map(flightKey));
  layer.querySelectorAll(".flight").forEach(g => { if (!keys.has(g.dataset.flight)) g.remove(); });
  const flying = new Set([...layer.querySelectorAll(".flight")].map(g => g.dataset.flight));
  for (const e of recent) {
    const key = flightKey(e);
    if (!flightSeen.has(key)) flightSeen.set(key, now);
    const elapsed = now - flightSeen.get(key);
    if (flying.has(key) || (!reduced && elapsed >= FLIGHT_MS)) continue;
    addFlight(layer, e, key, elapsed);
  }
}
function flowEvents(wf) {
  return (wf.active_edges || []).map(e => Object.assign({}, e, {active: true}))
    .concat((wf.recent_edges || []).map(e => Object.assign({}, e, {recent: true})));
}
// 每个成员手上的事写在它自己的节点里，不放在线上：几条线并排走同一段时，线上的标签分不清是谁的，也没有地方摆。
// 一个成员同时有「正在做的」和「刚结束的」，先显示正在做的。
let flowLive = new Map();
function liveByNode(wf, edges) {
  const out = new Map();
  for (const e of edges) {
    if (!(e.active || e.recent) || e.need) continue;
    const key = e.from === wf.commander ? e.to : e.from;       // 这条线属于哪个成员
    if (key === "user" || key === wf.commander) continue;
    const had = out.get(key);
    if (!had || (e.active && !had.active)) out.set(key, e);
  }
  return out;
}
function liveText(e) {
  const fallback = e.run_id ? runById(e.run_id) : null;
  const title = e.title || (fallback && fallback.title) || "";
  return buoyText(e) + (title ? " · " + title : "");
}
function paintNodeStatus() {
  for (const [key, g] of nodeRefs) {
    const role = g.querySelector(".n-role");
    if (!role) continue;
    const e = flowLive.get(key);
    const text = e ? fitText(liveText(e), 12, 200) : role.dataset.role;
    if (role.textContent !== text) role.textContent = text;
    role.classList.toggle("n-live", !!e);
    g.classList.toggle("has-run", !!(e && e.run_id));
    g.dataset.run = e && e.run_id ? e.run_id : "";
    const interactive = (splitStage.dataset.panes === "none" && key !== "user") || !!g.dataset.run;
    if (interactive) {
      g.setAttribute("tabindex", "0");
      g.setAttribute("role", "button");
    } else {
      g.removeAttribute("tabindex");
      g.removeAttribute("role");
    }
    const tip = g.querySelector("title");
    if (tip) tip.textContent = e ? liveText(e) : g.dataset.tip;
  }
}
function activateFlowNode(node) {
  const key = node.dataset.key;
  if (splitStage.dataset.panes !== "none" || key === "user") {
    if (node.dataset.run) openRun(node.dataset.run);
    return;
  }
  const active = state.runs.find(run => run.agent === key && run.status === "running") ||
    state.runs.find(run => run.agent === key && run.status === "queued");
  if (active) openRun(active.id);
  else window.orchHarness.focusMember(key);
}
function fitFlowViewport() {
  let x = 0, y = flowView.top, width = 1200, height = flowView.bottom - y;
  if (splitStage.dataset.panes === "none" && flowNodeBoxes.length && flowEl.clientWidth && flowEl.clientHeight) {
    width = Math.max(...flowNodeBoxes.map(box => box.x + box.w)) + FLOW_PAD;
    const ratio = flowEl.clientWidth / flowEl.clientHeight;
    const viewWidth = Math.max(width, height * ratio);
    const viewHeight = Math.max(height, width / ratio);
    x -= (viewWidth - width) / 2;
    y -= (viewHeight - height) / 2;
    width = viewWidth;
    height = viewHeight;
  }
  flowEl.setAttribute("viewBox", [x, y, width, height].join(" "));
}
function bindFlowViewport() {
  new ResizeObserver(() => {
    fitFlowViewport();
    if (flowEl.clientWidth && !$("flow-fold").inert) moveSegment($("mode-seg"), false);
  }).observe(flowEl);
}
function buildFlow(wf, edges) {
  const focusedKey = flowEl.contains(document.activeElement) ? document.activeElement.dataset.key : "";
  const pos = layoutNodes(wf.nodes || [], wf.commander, wf.roles);
  flowPos = pos;
  flowNodeBoxes = [...pos.values()].map(p => ({x:p.x - 120, y:p.y - 30, w:240, h:60}));
  nodeRefs = new Map();
  dotRefs = [];
  buoyRefs = [];
  edges.forEach(e => {
    // 音符的颜色跟着成员走：这条谱线连的是谁，就用谁的颜色。
    const who = e.from === wf.commander || e.from === "user" ? e.to : e.from;
    e.color = e.flow ? e.flow.color : e.need ? "var(--user)" : agentColor(who);
    e.hlColor = e.color;
  });
  let svg = "<defs>" + NOTE_DEFS + SHEET_DEF + "</defs>";
  for (const e of edges) {
    const d = pathFor(e, pos);
    if (!d) continue;
    e.d = d;
    e.key = edgeKey(e);
    const cls = "edge staff" + (e.need ? " need" : "") + (e.flow ? " flowing on" : "");
    svg += '<g class="' + cls + '" data-key="' + esc(e.key) + '" data-from="' + esc(e.from) + '" data-to="' + esc(e.to) + '" style="--c:' + e.color + '">' +
      '<path class="staff-l s1" d="' + d + '"/><path class="staff-g g1" d="' + d + '"/>' +
      '<path class="staff-l s2" d="' + d + '"/><path class="staff-g g2" d="' + d + '"/>' +
      '<path class="edge-line staff-l s3" d="' + d + '"/></g>';
  }
  for (const n of wf.nodes || []) {
    const p = pos.get(n.key);
    if (!p) continue;
    const nameText = fitText(n.label, 16, 200, 18);
    const roleText = fitText(statsMode && flowStats.has(n.key) ? flowStats.get(n.key) : n.role, 12, 200);
    svg += '<g class="node' + (n.busy ? " busy" : "") + '" data-key="' + esc(n.key) + '" style="--c:' + n.color + '">' +
      "<title>" + esc(n.label) + " · " + esc(n.role) + "</title>" +
      '<rect x="' + (p.x - 120) + '" y="' + (p.y - 30) + '" width="240" height="60" rx="30"/>' +
      '<circle cx="' + (p.x - 104) + '" cy="' + p.y + '" r="5" fill="' + n.color + '"/>' +
      '<text class="n-name" x="' + (p.x - 86) + '" y="' + (p.y - 2) + '">' + esc(nameText) + '</text>' +
      '<text class="n-role" data-role="' + esc(roleText) + '" x="' + (p.x - 86) + '" y="' + (p.y + 17) + '">' + esc(roleText) + '</text></g>';
  }
  flowGrid.captions.forEach((text, i) => {
    svg += '<text class="col-cap" x="' + flowGrid.cols[i] + '" y="' + flowGrid.capYs[i] + '" text-anchor="middle">' + esc(text) + '</text>';
  });
  flowEl.innerHTML = svg;
  fitFlowViewport();

  flowEl.querySelectorAll(".node").forEach(g => {
    nodeRefs.set(g.dataset.key, g);
    g.dataset.tip = g.querySelector("title").textContent;
    bindActivate(g, () => activateFlowNode(g));
    g.addEventListener("mouseenter", () => setHover(g.dataset.key));
    g.addEventListener("mouseleave", () => setHover(null));
  });
  flowEl.querySelectorAll(".edge").forEach(g => {
    const e = edges.find(x => x.key === g.dataset.key);
    if (!e) return;
    const path = g.querySelector(".edge-line");
    let len = 0;
    try { len = path.getTotalLength(); } catch (err) { len = 0; }
    e.len = len;
    if (len > 0 && e.flow) addNotes(g, e, path);
  });
  flowLive = statsMode ? new Map() : liveByNode(wf, flowEvents(wf));
  paintNodeStatus();
  if (focusedKey) nodeRefs.get(focusedKey)?.focus({preventScroll:true});
  const need = edges.find(e => e.need);
  if (need && need.len > 0) {
    const g = flowEl.querySelector('[data-key="' + esc(need.key) + '"]');
    const path = g && g.querySelector(".edge-line");
    if (path) addStaticLabel(path, need.len, "需求");
  }
  if (statsMode) {
    const items = [];
    edges.filter(e => e.stats && e.len > 0).forEach(e => {
      const g = flowEl.querySelector('[data-key="' + esc(e.key) + '"]');
      const path = g && g.querySelector(".edge-line");
      if (path) items.push({path, len:e.len, lines:e.lines || []});
    });
    addStatCards(items, pos, wf.nodes || []);
  }
  paintHighlight();
  startAnim();
  updateBuoys();
}
function addBuoy(e, path, len) {
  const text = buoyText(e);
  const w = textWidth(text, 12) + 24;
  const mid = path.getPointAtLength(len / 2);
  const x = clamp(mid.x - w / 2, 6, Math.max(6, 1194 - w));
  const y = mid.y - 11;
  const g = document.createElementNS(SVGNS, "g");
  g.setAttribute("class", "buoy");
  g.style.setProperty("--c", e.color);
  const rect = document.createElementNS(SVGNS, "rect");
  rect.setAttribute("x", x); rect.setAttribute("y", y);
  rect.setAttribute("width", w); rect.setAttribute("height", "22");
  rect.setAttribute("rx", "11");
  const txt = document.createElementNS(SVGNS, "text");
  txt.setAttribute("x", x + 12); txt.setAttribute("y", y + 15);
  txt.textContent = text;
  g.appendChild(rect); g.appendChild(txt);
  if (e.run_id) {
    g.addEventListener("click", ev => { ev.stopPropagation(); openRun(e.run_id); });
    g.style.cursor = "pointer";
  }
  flowEl.appendChild(g);
  buoyRefs.push({edge:e, text, rect, textEl:txt, mid, w, x, y});
}
function addStaticLabel(path, len, text) {
  const mid = path.getPointAtLength(len / 2);
  const t = document.createElementNS(SVGNS, "text");
  t.setAttribute("class", "stat-label");
  t.setAttribute("x", mid.x);
  t.setAttribute("y", mid.y - 11);          // 五线谱半宽 5.6，字放在最上面那根线之上
  t.textContent = text;
  flowEl.appendChild(t);
}
const STAT_CARD_H = 24, STAT_CARD_GAP = 6, STAT_CARD_PAD = 8;
function statCardWidth(text) {
  return Math.ceil(textWidth(text, 12)) + STAT_CARD_PAD * 2 + 2;
}
function addStatCards(items, pos, nodes) {
  const nodeBoxes = [];
  for (const n of nodes) {
    const p = pos.get(n.key);
    if (p) nodeBoxes.push({x:p.x - 120, y:p.y - 30, w:240, h:60});
  }
  const hit = (a, b, vgap, hgap) =>
    a.x < b.x + b.w + hgap && b.x < a.x + a.w + hgap &&
    a.y < b.y + b.h + vgap && b.y < a.y + a.h + vgap;
  const groups = items.map(it => {
    const sizes = (it.lines.length ? it.lines : [""]).map(t => ({t, w:statCardWidth(t)}));
    const w = Math.max(...sizes.map(s => s.w));
    const h = sizes.length * STAT_CARD_H + (sizes.length - 1) * STAT_CARD_GAP;
    const pt = it.path.getPointAtLength(it.len * 0.4);
    return {sizes, w, h, ptx:pt.x, pty:pt.y};
  }).filter(g => g.sizes.length);
  groups.sort((a, b) => a.pty - b.pty || a.ptx - b.ptx);

  const placed = [];
  for (const g of groups) {
    // 上下边界跟着这张图实际的视口走（原来按 0–300 的画布算，视口收紧后会被裁掉）
    const minY = flowView.top + 6;
    const maxY = Math.max(minY, flowView.bottom - 6 - g.h);
    g.x = clamp(g.ptx - g.w / 2, 6, Math.max(6, 1194 - g.w));
    g.desired = clamp(g.pty - g.h / 2, minY, maxY);

    const findY = () => {
      const cands = [g.desired, minY, maxY];
      for (const q of placed.concat(nodeBoxes)) {
        if (g.x >= q.x + q.w + 2 || q.x >= g.x + g.w + 2) continue;
        cands.push(q.y - 6 - g.h, q.y + q.h + 6);
      }
      let best = null, bestCost = Infinity;
      for (const raw of cands) {
        if (raw < minY || raw > maxY) continue;
        const box = {x:g.x, y:raw, w:g.w, h:g.h};
        if (placed.some(q => hit(box, q, 6, 2))) continue;
        if (nodeBoxes.some(q => hit(box, q, 0, 2))) continue;
        const cost = (raw < g.desired ? 1e6 : 0) + Math.abs(raw - g.desired);
        if (cost < bestCost) { bestCost = cost; best = raw; }
      }
      return best;
    };
    let y = findY();
    if (y == null) {
      // 40% 处太挤时，沿 x 方向就近找一个能放下、且不压节点的列。
      const xs = [];
      for (let x = 6; x <= Math.max(6, 1194 - g.w); x += 10) xs.push(x);
      xs.sort((a, b) => Math.abs(a - g.x) - Math.abs(b - g.x) || a - b);
      for (const x of xs) {
        g.x = x;
        y = findY();
        if (y != null) break;
      }
    }
    if (y == null) { g.x = clamp(g.ptx - g.w / 2, 6, Math.max(6, 1194 - g.w)); y = g.desired; }
    g.y = y;
    placed.push({x:g.x, y:g.y, w:g.w, h:g.h});

    let cy = g.y;
    for (const s of g.sizes) {
      const grp = document.createElementNS(SVGNS, "g");
      grp.setAttribute("class", "stat-card");
      const rect = document.createElementNS(SVGNS, "rect");
      rect.setAttribute("x", g.x);
      rect.setAttribute("y", cy);
      rect.setAttribute("width", s.w);
      rect.setAttribute("height", STAT_CARD_H);
      rect.setAttribute("rx", 6);
      const txt = document.createElementNS(SVGNS, "text");
      txt.setAttribute("x", g.x + STAT_CARD_PAD);
      txt.setAttribute("y", cy + 16);
      txt.textContent = s.t;
      grp.appendChild(rect); grp.appendChild(txt);
      flowEl.appendChild(grp);
      cy += STAT_CARD_H + STAT_CARD_GAP;
    }
  }
}
function updateBuoys() {
  for (const b of buoyRefs) {
    const text = buoyText(b.edge);
    if (text === b.text) continue;
    b.text = text;
    b.textEl.textContent = text;
    b.w = textWidth(text, 12) + 24;
    const x = clamp(b.mid.x - b.w / 2, 6, Math.max(6, 1194 - b.w));
    b.x = x;
    b.rect.setAttribute("width", b.w);
    b.rect.setAttribute("x", x);
    b.textEl.setAttribute("x", x + 12);
  }
}
// 这一轮走到哪一步。后端只给出粗略的阶段，这里把「刚做完、下一步等谁」也补上。
const FLOW_STEPS = ["need","plan","decide","dispatch","accept","review"];
function flowStep(wf) {
  const by = {planning:["plan","now"], waiting_decision:["decide","wait"], dispatching:["dispatch","now"],
    working:["dispatch","now"], accepting:["accept","now"], reviewing:["review","now"],
    changes_requested:["review","bad"], approved:["done","done"]};
  if (by[wf.stage]) return by[wf.stage];
  const stepOf = {plan:"plan", dispatch:"dispatch", accept:"accept", review:"review"};
  const run = wf.stage_run ? runById(wf.stage_run) : null;
  if (wf.stage === "error") return [stepOf[run ? kindOf(run) : ""] || "dispatch", "bad"];
  // 空闲：看最近做完的是什么，下一步就是等着做的
  const last = state.runs.filter(r => r.ended && ["done","failed","lost","stopped"].includes(r.status))
    .sort((a, b) => String(b.ended).localeCompare(String(a.ended)))[0];
  const kind = last && last.status === "done" ? kindOf(last) : "";
  if (kind === "dispatch") return ["accept", "wait"];
  if (kind === "accept") return ["review", "wait"];
  return ["", ""];
}
const FLOW_STEP_TIP = {now:"正在进行", wait:"等着处理", bad:"这一步出了问题", done:"已完成"};
function paintFlowSteps(wf) {
  const [step, mode] = flowStep(wf);
  const at = step === "done" ? FLOW_STEPS.length : FLOW_STEPS.indexOf(step);
  $("flow-steps").querySelectorAll("li").forEach((li, i) => {
    if (!li.firstElementChild) { const span = document.createElement("span"); span.textContent = li.textContent; li.replaceChildren(span); }
    const mine = i === at ? mode : (at > i ? "done" : "");
    li.className = mine ? "is-" + mine : "";
    if (i === at) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
    li.title = mine ? FLOW_STEP_TIP[mine] : "";
  });
  const current = step && $("flow-steps").querySelector('[data-step="' + step + '"]');
  const compactStep = $("flow-compact-step");
  compactStep.textContent = current ? current.textContent : mode === "done" ? "已完成" : "待命";
  compactStep.dataset.mode = mode;
}
function renderFlow() {
  if (!state.workflow) return;
  const wf = state.workflow;
  paintFlowSteps(wf);
  $("flow-idle").hidden = splitStage.dataset.panes !== "none" ||
    state.runs.length > 0 || (wf.nodes || []).some(node => node.busy);
  let edges = [{id:"need", from:"user", to:wf.commander, label:"需求", need:true}];
  for (const n of wf.nodes || []) {
    if (n.key === "user" || n.key === wf.commander) continue;
    edges.push({id:"base", from:wf.commander, to:n.key, baseline:true});
  }
  const flows = statsMode ? new Map() : noteFlows(wf);
  for (const e of edges) {
    if (!e.need && flows.has(e.to)) e.flow = flows.get(e.to);
  }
  if (statsMode) flowStats = statsByNode(wf);      // 统计模式：次数写在各自的节点里，谱线上没有音符
  const sig = (wf.commander || "") + "@" +
    [wf.roles && wf.roles.plan, wf.roles && wf.roles.review, wf.roles && wf.roles.dispatch].join(",") + "#" +
    (wf.nodes || []).map(n => n.key + ":" + n.color + ":" + n.label).join("|") + "#" +
    edges.map(e => edgeKey(e)).join("|") + "#" +
    (statsMode ? "stats:" + [...flowStats].map(([k, v]) => k + "=" + v).join(";")
               : "live:" + [...flows].map(([k, f]) => k + f.color).join(";"));
  if (sig !== flowSig) {
    buildFlow(wf, edges);
    flowSig = sig;
  } else {
    for (const n of wf.nodes || []) {
      const g = nodeRefs.get(n.key);
      if (!g) continue;
      g.classList.toggle("busy", !!n.busy);
    }
    const byKey = new Map(edges.map(e => [edgeKey(e), e]));
    for (const b of buoyRefs) {
      const fresh = byKey.get(edgeKey(b.edge));
      if (fresh) b.edge = fresh;
    }
    updateBuoys();
    flowLive = statsMode ? new Map() : liveByNode(wf, flowEvents(wf));
    paintNodeStatus();
    paintHighlight();
  }
  paintFlights(wf);
}
function setHover(key) {
  hoverKey = key;
  paintHighlight();
}
function paintHighlight() {
  const key = hoverKey || characterHighlight;
  for (const [nodeKey, node] of nodeRefs) node.classList.toggle("hl", nodeKey === key);
  flowEl.querySelectorAll(".edge").forEach(g => {
    const on = !!key && (g.dataset.from === key || g.dataset.to === key);
    g.classList.toggle("hl", on);
  });
  document.querySelectorAll(".lane").forEach(l => {
    l.classList.toggle("is-highlighted", !!key && l.dataset.key === key);
  });
}

/* ── 光点动画 ───────────────────────────────── */
function frame() {
  rafId = 0;
  if (document.hidden || reduced) return;
  const t = performance.now();
  for (const d of dotRefs) {
    if (!d.el.isConnected) continue;
    const phase = (t / 2200 + d.off) % 1;
    const pt = d.path.getPointAtLength(phase * d.len);
    d.el.setAttribute("transform", "translate(" + pt.x + " " + pt.y + ")");
  }
  if (dotRefs.length) rafId = requestAnimationFrame(frame);
}
function startAnim() {
  if (!rafId && dotRefs.length && !reduced && !document.hidden) rafId = requestAnimationFrame(frame);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
  } else {
    startAnim();
  }
});

