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

    def test_bands_of_different_members_cannot_touch(self):
        # 每个成员的线最多错开 ±4（去程 0、回程 +4、交回给你 -4），所以一条带宽 8
        step = int(re.search(r"const step = Math\.min\((\d+), 24 / list\.length\);", LAYOUT).group(1))
        turn = int(re.search(r"l\.turnX = 558 \+ j \* (\d+);", LAYOUT).group(1))
        between = int(re.search(r"\(b\.length - 1\) / 2\) \* (\d+);", LAYOUT).group(1))
        port = int(re.search(r"l\.portX = 480 - j \* (\d+);", LAYOUT).group(1))
        for spacing in (step, turn, between, port):
            self.assertGreater(spacing, 8)
        self.assertIn("pts = along(e.from, 4).reverse();", ROUTING)
        self.assertIn("along(e.from, -4).reverse()", ROUTING)

    def test_farthest_route_takes_the_outermost_port_and_turns_first(self):
        self.assertIn("l.dy = sign * (list.length - j) * step;", LAYOUT)
        self.assertIn("fan(side.filter(l => l.t < 150).sort((p, q) => p.t - q.t), -1);", LAYOUT)
        self.assertIn("fan(side.filter(l => l.t > 150).sort((p, q) => q.t - p.t), 1);", LAYOUT)

    def test_line_ends_sit_on_the_node_edges(self):
        self.assertIn("first.x = 420 + 90 + Math.sqrt(Math.max(0, 900 - (first.y - 150) * (first.y - 150)));", ROUTING)
        self.assertIn('else first.y = route.exit === "top" ? 120 : 180;', ROUTING)
        self.assertIn("last.x = route.inX;", ROUTING)

    def test_hand_backs_to_the_user_each_take_their_own_height(self):
        self.assertIn("const clear = route && Math.abs(route.t - 150) > 34;", ROUTING)
        self.assertIn('P(b.x, route.exit === "top" ? b.y - 30 : b.y + 30)', ROUTING)
        self.assertIn("P(b.x, near.y < 150 ? b.y - 30 : b.y + 30)", ROUTING)

    def test_no_shared_trunk_or_lanes_remain(self):
        for gone in ("busA", "gapY", "FLOW_LANES", "assignLanes", "e.lane"):
            self.assertFalse(gone in FLOW_JS, gone)

    def test_routes_are_rounded_orthogonal_polylines(self):
        self.assertIn("pts = along(e.to, 0);", ROUTING)
        self.assertIn("if (pts && pts.length > 1) return roundedPath(pts);", ROUTING)

    def test_lines_take_the_member_colour(self):
        self.assertIn("const who = (e.stats || e.baseline || e.from === wf.commander) ? e.to : e.from;", HTML)


class StatusTest(unittest.TestCase):
    """线上不放标签：每个成员手上的事写在它自己的节点里。"""

    def test_no_labels_are_put_on_the_lines(self):
        build = HTML[HTML.index("function buildFlow(wf, edges) {"):HTML.index("function addBuoy(")]
        self.assertFalse("addBuoy(e, path, len)" in build)
        self.assertIn("flowLive = liveByNode(wf, edges);", build)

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
