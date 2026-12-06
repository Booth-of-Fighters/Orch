"""协作流转图：两列成员、横平竖直的连线、流程进度条。"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "dashboard.html").read_text(encoding="utf-8")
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
        self.assertIn('flowEl.setAttribute("viewBox", "0 " + flowView.top + " 1200 " + (flowView.bottom - flowView.top));', HTML)
        self.assertFalse(re.search(r"\b29[24] - ", FLOW_JS))             # 不再按 0–300 的固定画布算
        self.assertEqual(list(map(int, re.findall(r"--flow-h:(\d+)px", HTML))), [232, 248, 272])


class RoutingTest(unittest.TestCase):
    """每个成员一条自己的路，互不共用。"""

    def test_right_column_members_use_separate_channels_around_the_left_column(self):
        # 通道自上而下：左列上方、各行之间的空隙、左列下方
        self.assertIn("[aYs[0] - 30 - 26].concat(aYs.slice(1).map((y, i) => (y + aYs[i]) / 2), [aYs[aYs.length - 1] + 30 + 12])", LAYOUT)
        self.assertIn("Math.round(i * (channels.length - 1) / (b.length - 1))", LAYOUT)     # 右列各行各占一条

    def test_three_groups_leave_the_commander_from_three_sides(self):
        self.assertIn('const exit = aYs.length && t === channels[0] ? "top" : aYs.length && t === channels[channels.length - 1] ? "bottom" : "right";', LAYOUT)
        self.assertIn('if (l.exit === "top") pts = [P(l.portX, 120), P(l.portX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];', LAYOUT)
        self.assertIn('else if (l.exit === "bottom") pts = [P(l.portX, 180), P(l.portX, l.t), P(bx, l.t), P(bx, l.y), P(inX, l.y)];', LAYOUT)

    def test_pipes_of_different_members_keep_their_distance(self):
        # 管道外圈宽 11：相邻两根的出口、拐弯处、两列之间的竖段都要隔得比它宽
        step = int(re.search(r"const step = Math\.min\((\d+), 28 / list\.length\);", LAYOUT).group(1))
        turn = int(re.search(r"l\.turnX = 558 \+ j \* (\d+);", LAYOUT).group(1))
        between = int(re.search(r"\(b\.length - 1\) / 2\) \* (\d+);", LAYOUT).group(1))
        port = int(re.search(r"l\.portX = 480 - j \* (\d+);", LAYOUT).group(1))
        rim = float(re.search(r"\.pipe-rim\{stroke:[^;]+;stroke-width:([\d.]+)", HTML).group(1))
        for spacing in (step, turn, between, port):
            self.assertGreaterEqual(spacing, rim)

    def test_farthest_route_takes_the_outermost_port_and_turns_first(self):
        self.assertIn("l.dy = sign * (list.length - j) * step;", LAYOUT)
        self.assertIn("fan(side.filter(l => l.t < 150).sort((p, q) => p.t - q.t), -1);", LAYOUT)
        self.assertIn("fan(side.filter(l => l.t > 150).sort((p, q) => q.t - p.t), 1);", LAYOUT)

    def test_pipe_ends_sit_on_the_node_edges(self):
        self.assertIn("first.x = 420 + 90 + Math.sqrt(Math.max(0, 900 - (first.y - 150) * (first.y - 150)));", ROUTING)

    def test_no_shared_trunk_or_lanes_remain(self):
        for gone in ("busA", "gapY", "FLOW_LANES", "assignLanes", "e.lane"):
            self.assertFalse(gone in FLOW_JS, gone)

    def test_one_pipe_per_member_and_nothing_between_members(self):
        self.assertIn("else if (a.col === \"cmd\" && member(b)) pts = along(e.to);", ROUTING)
        self.assertIn("else if (member(a) && b.col === \"cmd\") pts = along(e.from).reverse();", ROUTING)
        self.assertIn("return pts && pts.length > 1 ? roundedPath(pts) : null;", ROUTING)
        self.assertFalse("lowY" in ROUTING)                       # 不再有绕到「你」那里的线
        render = HTML[HTML.index("function renderFlow() {"):HTML.index("function setHover(")]
        self.assertFalse("active_edges || []).forEach(e => edges.push" in render)   # 任务不再各画一条线



class WaterTest(unittest.TestCase):
    """有任务时，管道里的水往任务的方向流。"""

    FLOWS = HTML[HTML.index("function pipeFlows(wf) {"):HTML.index("function flowEvents(wf) {")]

    def test_dispatch_flows_out_and_hand_in_flows_back(self):
        self.assertIn('set(e.to, "out", e, true);', self.FLOWS)
        self.assertIn('set(e.from, "back", e, false);', self.FLOWS)
        self.assertIn("if (!had || (active && !had.active))", self.FLOWS)          # 正在进行的优先于刚结束的

    def test_hand_backs_to_the_user_and_rework_go_through_the_commander(self):
        self.assertIn('if (e.to === "user") flows.set("user", flows.get("user") || {dir: "back"', self.FLOWS)
        self.assertIn('else if (e.to && e.to !== wf.commander) flows.set(e.to, flows.get(e.to) || {dir: "out"', self.FLOWS)

    def test_backward_flow_is_drawn_by_reversing_the_pipe(self):
        self.assertIn('if (flow.dir === "back") [e.from, e.to] = [e.to, e.from];', HTML)

    def test_pipe_has_rim_core_and_flow(self):
        self.assertIn("'<path class=\"pipe-rim\" d=\"' + d + '\"/><path class=\"pipe-core\" d=\"' + d + '\"/>'", HTML)
        self.assertIn(".pipe-flow{stroke:var(--c);stroke-width:4.6;opacity:0}", HTML)   # 没任务时管腔是空的

    def test_animation_loops_seamlessly_and_respects_reduced_motion(self):
        dash = list(map(int, re.search(r"\.edge\.flowing \.pipe-flow\{opacity:1;stroke-dasharray:([\d ]+);", HTML).group(1).split()))
        offset = int(re.search(r"@keyframes pipeFlow\{to\{stroke-dashoffset:-(\d+)\}\}", HTML).group(1))
        self.assertEqual(sum(dash), offset)                       # 位移等于一组虚线的总长，循环时不跳
        self.assertIn("@media (prefers-reduced-motion:reduce){.edge.flowing .pipe-flow{animation:none;stroke-dasharray:none}}", HTML)

    def test_direction_is_not_motion_only(self):
        self.assertIn('e.marker = e.flow ? markerId(e.color) : "";', HTML)        # 下游那头有箭头，关掉动效也看得出方向

    def test_stats_mode_shows_counts_not_live_status(self):
        self.assertEqual(HTML.count("flowLive = statsMode ? new Map() : liveByNode(wf, flowEvents(wf));"), 2)

    def test_light_theme_has_a_light_pipe(self):
        self.assertIn('[data-theme="lumen"] .pipe-core{stroke:#F3F1FB}', HTML)

    def test_saver_mode_drops_the_glow(self):
        self.assertIn(':root[data-vram="saver"] .edge.flowing .pipe-flow{filter:none}', HTML)

    def test_no_per_frame_script_animation_is_left(self):
        build = HTML[HTML.index("function buildFlow(wf, edges) {"):HTML.index("function addBuoy(")]
        self.assertFalse("dotRefs.push" in build)                 # 水流用 CSS 动画，不再每帧用脚本挪光点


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
        self.assertIn('g.addEventListener("click", () => { if (g.dataset.run) openRun(g.dataset.run); });', HTML)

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


if __name__ == "__main__":
    unittest.main()
