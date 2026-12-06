"""协作流转图：两列成员、横平竖直的连线、流程进度条。"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()
LAYOUT = HTML[HTML.index("function layoutNodes("):HTML.index("function roundedPath(")]
ROUTING = HTML[HTML.index("function pathFor("):HTML.index("// 统计模式下每个节点第二行写的内容")]
FLOW_JS = HTML[HTML.index("function layoutNodes("):HTML.index("function renderFlow()")]


class LayoutTest(unittest.TestCase):
    def test_members_are_grouped_into_two_columns_by_role(self):
        self.assertIn("const gate = rest.filter(nd => nd.key === roles.plan || nd.key === roles.review);", LAYOUT)
        self.assertIn('captions = ["方案 · 验收 · 审查", "执行"];', LAYOUT)
        self.assertIn("} else if (n >= 4) {", LAYOUT)                     # 分不出角色时，4 个起对半分

    def test_rows_never_overlap(self):
        for pitch in map(int, re.search(r"rows <= 2 \? (\d+) : rows === 3 \? (\d+) : (\d+);", LAYOUT).groups()):
            self.assertGreater(pitch, 60)                                 # 节点高 60

    def test_columns_fit_the_canvas_and_leave_room_for_the_buses(self):
        left, right = map(int, re.search(r"cols\.length === 2 \? \[(\d+), (\d+)\]", LAYOUT).groups())
        self.assertGreaterEqual((right - 120) - (left + 120), 30)        # 两列之间放得下一条竖线
        self.assertLessEqual(right + 120, 1192)
        self.assertGreaterEqual((left - 120) - (420 + 120), 100)         # 总指挥右边放得下一条竖线和标签

    def test_viewbox_follows_the_content(self):
        self.assertIn("flowView.top = top - 30 - FLOW_PAD_TOP;", LAYOUT)
        viewport = FLOW_JS[FLOW_JS.index("function fitFlowViewport()"):FLOW_JS.index("function buildFlow(")]
        self.assertIn("height = flowView.bottom - y", viewport)
        self.assertIn("flowEl.clientWidth / flowEl.clientHeight", viewport)
        self.assertIn('flowEl.setAttribute("viewBox", [x, y, width, height].join(" "));', viewport)
        self.assertFalse(re.search(r"\b29[24] - ", FLOW_JS))             # 不再按 0–300 的固定画布算
        self.assertEqual(list(map(int, re.findall(r"--flow-h:(\d+)px", HTML))), [232, 248, 272])


class RoutingTest(unittest.TestCase):
    """每个成员一条自己的路，互不共用。"""

    def test_right_column_members_use_separate_channels_around_the_left_column(self):
        # 通道自上而下：左列上方、各行之间的空隙、左列下方
        self.assertIn("[aYs[0] - 30 - 26].concat(aYs.slice(1).map((y, i) => (y + aYs[i]) / 2), [aYs[aYs.length - 1] + 30 + 18])", LAYOUT)
        self.assertIn("Math.round(i * (channels.length - 1) / (b.length - 1))", LAYOUT)     # 右列各行各占一条

    def test_three_groups_leave_the_commander_from_three_sides(self):
        self.assertIn('const exit = aYs.length && t === channels[0] ? "top" : aYs.length && t === channels[channels.length - 1] ? "bottom" : "right";', LAYOUT)
        self.assertIn('if (l.exit === "top") pts = [P(l.portX, 120), P(l.portX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];', LAYOUT)
        self.assertIn('else if (l.exit === "bottom") pts = [P(l.portX, 180), P(l.portX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];', LAYOUT)

    def test_staves_of_different_members_keep_their_distance(self):
        # 五线谱宽 11.3：相邻两条的出口、拐弯处、两列之间的竖段都要隔得比它宽
        step = int(re.search(r"const step = Math\.min\((\d+), 28 / list\.length\);", LAYOUT).group(1))
        turn = int(re.search(r"l\.turnX = 558 \+ j \* (\d+);", LAYOUT).group(1))
        between = int(re.search(r"\(b\.length - 1\) / 2\) \* (\d+);", LAYOUT).group(1))
        port = int(re.search(r"l\.portX = 480 - j \* (\d+);", LAYOUT).group(1))
        rim = float(re.search(r"\.staff-l\.s1\{stroke-width:([\d.]+)\}", HTML).group(1))
        for spacing in (step, turn, between, port):
            self.assertGreaterEqual(spacing, rim)

    def test_farthest_route_takes_the_outermost_port_and_turns_first(self):
        self.assertIn("l.dy = sign * (list.length - j) * step;", LAYOUT)
        self.assertIn("fan(side.filter(l => l.t < 150).sort((p, q) => p.t - q.t), -1);", LAYOUT)
        self.assertIn("fan(side.filter(l => l.t > 150).sort((p, q) => q.t - p.t), 1);", LAYOUT)

    def test_staff_ends_sit_on_the_node_edges(self):
        self.assertIn("first.x = 420 + 90 + Math.sqrt(Math.max(0, 900 - (first.y - 150) * (first.y - 150)));", ROUTING)

    def test_no_shared_trunk_or_lanes_remain(self):
        for gone in ("busA", "gapY", "FLOW_LANES", "assignLanes", "e.lane"):
            self.assertFalse(gone in FLOW_JS, gone)

    def test_one_staff_per_member_and_nothing_between_members(self):
        self.assertIn("else if (a.col === \"cmd\" && member(b)) pts = along(e.to);", ROUTING)
        self.assertIn("else if (member(a) && b.col === \"cmd\") pts = along(e.from).reverse();", ROUTING)
        self.assertIn("return pts && pts.length > 1 ? roundedPath(pts) : null;", ROUTING)
        self.assertFalse("lowY" in ROUTING)                       # 不再有绕到「你」那里的线
        render = HTML[HTML.index("function renderFlow() {"):HTML.index("function setHover(")]
        self.assertFalse("active_edges || []).forEach(e => edges.push" in render)   # 任务不再各画一条线



class ScoreTest(unittest.TestCase):
    """每条连线是一条五线谱；有任务时音符沿着谱线往任务的方向走。"""

    FLOWS = HTML[HTML.index("function noteFlows(wf) {"):HTML.index("// ── 交付：一页乐谱飞回去")]
    NOTES = HTML[HTML.index("function addNotes(g, e, path) {"):HTML.index("// 谱线上什么时候有音符")]

    def test_staves_only_carry_tasks_in_progress(self):
        # 谱线上只有总指挥派出去、还在进行的任务；交付不走谱线
        self.assertIn("for (const e of wf.active_edges || []) {", self.FLOWS)
        self.assertFalse("recent_edges" in self.FLOWS)
        render = HTML[HTML.index("function renderFlow() {"):HTML.index("function setHover(")]
        self.assertIn("if (!e.need && flows.has(e.to)) e.flow = flows.get(e.to);", render)
        self.assertFalse("[e.from, e.to] = [e.to, e.from]" in HTML)       # 不再有倒着走的谱线

    def test_staff_is_five_evenly_spaced_lines(self):
        # 同一条路径叠五层：线、底、线、底、线。宽度是 4d+t、4d−t、2d+t、2d−t、t，五根线才等距、等粗。
        w = {k: float(v) for k, v in re.findall(r"\.staff-[lg]\.(s1|g1|s2|g2|s3)\{stroke-width:([\d.]+)\}", HTML)}
        t = w["s3"]
        d = (w["s1"] - t) / 4
        self.assertAlmostEqual(w["g1"], 4 * d - t, places=6)
        self.assertAlmostEqual(w["s2"], 2 * d + t, places=6)
        self.assertAlmostEqual(w["g2"], 2 * d - t, places=6)
        self.assertIn("'<path class=\"staff-l s1\" d=\"' + d + '\"/><path class=\"staff-g g1\" d=\"' + d + '\"/>'", HTML)

    def test_notes_only_on_staves_with_a_task(self):
        self.assertIn("if (len > 0 && e.flow) addNotes(g, e, path);", HTML)

    def test_notes_keep_the_same_density_and_speed_on_any_staff(self):
        self.assertIn("const count = Math.max(1, Math.round(span / 46));", self.NOTES)
        self.assertIn("const gap = span / count;", self.NOTES)
        self.assertIn("const beat = Math.max(1, Math.round(gap / 60 * 1000));", self.NOTES)

    RECIPES = HTML[HTML.index("const NOTE_RECIPES = {"):HTML.index("function noteShape(id, r, down) {")]
    KINDS = re.findall(r"^  (\w+): +\{heads:", RECIPES, re.M)

    def test_notes_above_the_middle_line_have_stems_down(self):
        self.assertIn('(lift < 0 ? "d" : "")', self.NOTES)
        # 每种音符都生成朝上、朝下两个形状
        self.assertIn("noteShape(id, r, false) + noteShape(id, r, true)", HTML)
        self.assertIn("""'<g id="flow-note-' + id + (down ? "d" : "") + '" class="note-shape">'""", HTML)
        lifts = [float(x) for x in re.search(r"const NOTE_LIFTS = \[([^\]]+)\]", HTML).group(1).split(",")]
        self.assertTrue(all(abs(x) <= 2.6 and x != 0 for x in lifts))               # 都落在谱内，也不悬在正中分不出朝向

    def test_there_are_many_kinds_of_notes(self):
        self.assertGreaterEqual(len(self.KINDS), 12)
        self.assertEqual(len(self.KINDS), len(set(self.KINDS)))
        for needed in ("hollow: true", "stem: false", "flags: 2", "beams: 2", "dot: true", 'sign: "sharp"', 'sign: "flat"'):
            self.assertIn(needed, self.RECIPES)       # 空心的、没符干的、十六分、双符杠、附点、升降号都有

    def test_kind_ids_cannot_collide_with_the_stems_down_suffix(self):
        # 朝下的形状 id 是「种类 + d」。种类里要是有个 bd，就会和 b 朝下的撞上。
        for kind in self.KINDS:
            self.assertFalse(kind + "d" in self.KINDS, kind)

    def test_melody_only_uses_kinds_that_exist_and_rarely_repeats(self):
        melody = re.findall(r'"(\w+)"', re.search(r"const NOTE_KINDS = \[([^\]]+)\]", HTML).group(1))
        self.assertTrue(set(melody) <= set(self.KINDS))
        self.assertEqual(set(melody), set(self.KINDS))                   # 每种都用上了
        self.assertTrue(all(a != b for a, b in zip(melody, melody[1:] + melody[:1])))   # 相邻两个不重样（首尾相接也算）

    def test_note_shapes_are_styled_where_use_can_see_them(self):
        # <use> 引用的形状只认 defs 里原件上的选择器，写成 .note ellipse 不生效（音符会变成黑的、没有符干）
        self.assertIn(".note-shape ellipse,.note-shape polygon,.note-shape circle{fill:currentColor}", HTML)
        self.assertIn(".note-shape ellipse.hollow{fill:none;stroke:currentColor;stroke-width:1.5}", HTML)
        self.assertFalse(".note ellipse" in HTML)

    def test_notes_move_without_script_and_stand_still_under_reduced_motion(self):
        self.assertIn('svgEl("animateMotion")', self.NOTES)
        self.assertIn("if (reduced) {", self.NOTES)
        self.assertIn("const pt = track.getPointAtLength((i + 0.5) * gap);", self.NOTES)
        build = HTML[HTML.index("function buildFlow(wf, edges) {"):HTML.index("function addBuoy(")]
        self.assertFalse("dotRefs.push" in build)

    def test_notes_stop_and_fade_at_the_final_barline(self):
        # 音符走的路截到终止线前；细的那道终止线在离终点 8.2 处，符头半宽 3.4
        stop = float(re.search(r"const NOTE_STOP = ([\d.]+);", HTML).group(1))
        self.assertGreaterEqual(stop, 8.2 + 3.4)
        self.assertIn("const reach = e.len - NOTE_STOP;", self.NOTES)
        self.assertIn('along.setAttribute("href", "#" + track.id);', self.NOTES)      # 音符引用截短的那条路，不是整条谱线
        self.assertIn('fade.setAttribute("values", "0;1;1;0");', self.NOTES)
        self.assertIn('fade.setAttribute("keyTimes", "0;" + fadeIn + ";" + fadeOut + ";1");', self.NOTES)

    def test_notes_carry_no_trail(self):
        # 残影和流光都试过，按真实速度看还是干净的音符好看：谱线上只有音符
        for gone in ("NOTE_GHOSTS", "note-ghost", "NOTE_TAILS", "note-tail", "stroke-dashoffset"):
            self.assertFalse(gone in HTML, gone)

    def test_there_are_no_arrowheads(self):
        build = HTML[HTML.index("function buildFlow(wf, edges) {"):HTML.index("function addBuoy(")]
        self.assertFalse("<marker" in build)
        self.assertFalse("marker-end" in HTML)

    def test_notes_share_one_beat(self):
        # 一圈 = beat × count，开始时间都是整毫秒：音符之间的间隔不会算出误差
        self.assertIn("const lap = beat * count;", self.NOTES)
        self.assertEqual(self.NOTES.count('setAttribute("dur", sec(lap));'), 2)          # 走和淡入淡出同一个周期
        self.assertIn('const sec = ms => (ms / 1000).toFixed(3) + "s";', self.NOTES)
        self.assertIn('const begin = "-" + sec(beat * i);', self.NOTES)

    def test_destination_end_has_a_final_barline(self):
        self.assertIn('if (e.len > 24) { bar(e.len - 8.2, "barline"); bar(e.len - 3.4, "barline thick"); }', self.NOTES)
        self.assertIn("nx = -Math.sin(a) * 5.65, ny = Math.cos(a) * 5.65;", self.NOTES)     # 垂直于谱线，刚好跨过五根线
        self.assertIn(".barline{fill:none;stroke:var(--c);stroke-width:.9}.barline.thick{stroke-width:2.8}", HTML)

    def test_light_theme_has_light_paper_and_darker_notes(self):
        self.assertIn('[data-theme="lumen"] .staff-g{stroke:#F3F1FB}', HTML)
        self.assertIn('[data-theme="lumen"] .note{color:color-mix(in srgb,var(--c) 68%,#2A2450)}', HTML)

    def test_saver_mode_drops_the_glow(self):
        self.assertIn(':root[data-vram="saver"] .note{filter:none}', HTML)

    def test_stats_mode_shows_counts_not_live_status(self):
        self.assertEqual(HTML.count("flowLive = statsMode ? new Map() : liveByNode(wf, flowEvents(wf));"), 2)


class StatusTest(unittest.TestCase):
    """线上不放标签：每个成员手上的事写在它自己的节点里。"""

    def test_no_labels_are_put_on_the_lines(self):
        build = HTML[HTML.index("function buildFlow(wf, edges) {"):HTML.index("function addBuoy(")]
        self.assertFalse("addBuoy(e, path, len)" in build)
        self.assertIn("liveByNode(wf, flowEvents(wf))", build)

    def test_status_belongs_to_the_member_and_prefers_running_work(self):
        live = HTML[HTML.index("function liveByNode(wf, edges) {"):HTML.index("function liveText(e) {")]
        self.assertIn("const key = e.from === wf.commander ? e.to : e.from;", live)
        self.assertIn("if (!had || (e.active && !had.active)) out.set(key, e);", live)
        self.assertIn('if (key === "user" || key === wf.commander) continue;', live)

    def test_status_text_is_escaped_by_construction_and_fits_the_node(self):
        paint = HTML[HTML.index("function paintNodeStatus() {"):HTML.index("function buildFlow(wf, edges) {")]
        self.assertIn("fitText(liveText(e), 12, 200)", paint)
        self.assertIn("role.textContent = text", paint)                   # 任务标题是别人写的，只当文字放
        self.assertFalse("innerHTML" in paint)

    def test_duration_keeps_ticking_and_node_opens_the_run(self):
        tick = HTML[HTML.index("function tickClock() {"):HTML.index("function tickClock() {") + 900]
        self.assertIn("paintNodeStatus();", tick)
        action = FLOW_JS[FLOW_JS.index("function activateFlowNode("):FLOW_JS.index("function fitFlowViewport(")]
        self.assertIn("bindActivate(g, () => activateFlowNode(g));", FLOW_JS)
        self.assertIn("if (node.dataset.run) openRun(node.dataset.run);", action)
        self.assertIn("if (active) openRun(active.id);", action)
        self.assertIn("else window.orchHarness.focusMember(key);", action)

    def test_stats_live_inside_the_nodes(self):
        self.assertIn("statsMode && flowStats.has(n.key) ? flowStats.get(n.key) : n.role", HTML)
        render = HTML[HTML.index("function renderFlow() {"):HTML.index("function setHover(")]
        self.assertFalse("edges.concat(statsEdges())" in render)


class StepsTest(unittest.TestCase):
    def test_strip_lists_the_six_steps_in_order(self):
        steps = re.findall(r'<li data-step="(\w+)">([^<]+)</li>', HTML)
        self.assertEqual(steps, [("need", "需求"), ("plan", "方案"), ("decide", "裁定"),
                                 ("dispatch", "派活"), ("accept", "验收"), ("review", "审查")])
        self.assertIn('const FLOW_STEPS = ["need","plan","decide","dispatch","accept","review"];', HTML)

    def test_backend_stages_all_map_to_a_step(self):
        mapping = HTML[HTML.index("function flowStep(wf) {"):HTML.index("const FLOW_STEP_TIP")]
        for stage in ("planning", "waiting_decision", "dispatching", "working", "accepting", "reviewing",
                      "changes_requested", "approved"):
            self.assertIn(stage + ":", mapping)
        self.assertIn('wf.stage === "error"', mapping)

    def test_state_is_not_colour_only(self):
        self.assertIn('li.setAttribute("aria-current", "step")', HTML)
        self.assertIn('.flow-steps li.is-done::after{content:"✓"', HTML)
        self.assertIn("li.title = mine ? FLOW_STEP_TIP[mine] : \"\";", HTML)



class DeliveryTest(unittest.TestCase):
    """交付不占谱线：一页乐谱从交付的人直接飞到接收的人那里。"""

    FLIGHT = HTML[HTML.index("// ── 交付：一页乐谱飞回去"):HTML.index("function flowEvents(wf) {")]

    def test_sheet_flies_from_the_member_to_whoever_receives_it(self):
        # 接收的人就是事件里的 to：总指挥、「你」（呈交裁定、审查通过）或执行的人（返工）
        self.assertIn("const a = flowPos.get(e.from), b = flowPos.get(e.to);", self.FLIGHT)
        self.assertIn("flowPos = pos;", HTML)

    def test_arc_stays_inside_the_diagram(self):
        self.assertIn("cy = Math.max(flowView.top + 4, Math.min(a.y, b.y) - rise);", self.FLIGHT)

    def test_each_delivery_flies_once(self):
        # 「刚交付」的状态保留 8 秒、页面 1.5 秒刷新一次：同一次交付只起飞一次
        self.assertIn('return (e.id || "back") + "@" + (e.run_id || e.from) + "@" + (e.ended || "");', self.FLIGHT)
        self.assertIn("if (!flightSeen.has(key)) flightSeen.set(key, now);", self.FLIGHT)
        self.assertIn("if (flying.has(key) || (!reduced && elapsed >= FLIGHT_MS)) continue;", self.FLIGHT)

    def test_flight_survives_a_redraw(self):
        # 图重画会把乐谱那一层清掉：补回来时从已经飞过的时间接着飞，不从头再来
        self.assertIn('const begin = (flowEl.getCurrentTime() - elapsed / 1000).toFixed(3) + "s"', self.FLIGHT)
        render = HTML[HTML.index("function renderFlow() {"):HTML.index("function setHover(")]
        self.assertEqual(render.count("paintFlights(wf);"), 1)
        self.assertTrue(render.rstrip().endswith("paintFlights(wf);\n}"))            # 重画和不重画两条路都会走到

    def test_sheet_flies_above_staves_and_nodes(self):
        self.assertIn("flowEl.appendChild(layer);", self.FLIGHT)
        self.assertIn(".flight{color:var(--c);pointer-events:none;", HTML)             # 飞过节点时不挡点击

    def test_receiver_lights_up_on_arrival(self):
        self.assertIn("setTimeout(() => pulseNode(e.to), Math.max(0, FLIGHT_MS * 0.86 - elapsed));", self.FLIGHT)
        self.assertIn(".node.got rect{animation:nodeGot .8s ease-out}", HTML)

    def test_reduced_motion_parks_the_sheet_near_the_receiver(self):
        self.assertIn("const pt = arc.at(0.8);", self.FLIGHT)
        self.assertIn('layer.querySelectorAll(".flight").forEach(g => { if (!keys.has(g.dataset.flight)) g.remove(); });', self.FLIGHT)

    def test_stats_mode_has_no_flights(self):
        self.assertIn("const recent = statsMode ? [] : (wf.recent_edges || []);", self.FLIGHT)

    def test_failed_delivery_is_marked(self):
        self.assertIn('"flight" + (e.id === "failed" ? " bad" : "")', self.FLIGHT)
        self.assertIn(".flight.bad{color:var(--bad)}", HTML)

    def test_saver_mode_drops_the_glow(self):
        self.assertIn(':root[data-vram="saver"] .flight{filter:none}', HTML)


if __name__ == "__main__":
    unittest.main()
