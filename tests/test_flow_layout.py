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
        self.assertIn("flowView.top = top - 30 - FLOW_PAD;", LAYOUT)
        self.assertIn('flowEl.setAttribute("viewBox", "0 " + flowView.top + " 1200 " + (flowView.bottom - flowView.top));', HTML)
        self.assertFalse(re.search(r"\b29[24] - ", FLOW_JS))             # 不再按 0–300 的固定画布算
        self.assertEqual(list(map(int, re.findall(r"--flow-h:(\d+)px", HTML))), [232, 248, 272])


class RoutingTest(unittest.TestCase):
    def test_edges_are_orthogonal_bus_routes(self):
        self.assertIn("if (pts) return roundedPath(pts);", ROUTING)
        self.assertIn("P(g.busA + o, g.gapY + o), P(g.busB + o, g.gapY + o)", ROUTING)   # 去右列：从左列的空隙穿过去
        self.assertFalse(" C" in ROUTING.split("if (e.from === e.to) {")[1].split("const g = flowGrid;")[1])  # 除自环外不再用曲线

    def test_highlighted_lines_get_their_own_lanes(self):
        lanes = list(map(int, re.search(r"const FLOW_LANES = \[([-\d, ]+)\];", HTML).group(1).split(",")))
        self.assertEqual(len(set(lanes)), len(lanes))
        self.assertEqual(lanes[0], 0)
        # 左列两行之间的空隙是 92 - 60 = 32：所有车道加上线宽要放得下
        self.assertLessEqual(max(lanes) - min(lanes) + 2, 32 - 4)
        self.assertGreaterEqual(min(abs(a - b) for a in lanes for b in lanes if a != b), 5)   # 并排的线之间看得出缝
        self.assertIn("e.lane = (e.active || e.recent) ? FLOW_LANES[i++ % FLOW_LANES.length] : 0;", HTML)
        self.assertIn("assignLanes(edges);", HTML)
        for call in ("fromCmd(a, b, lane)", "fromCmd(b, a, lane).reverse()", "fromCmd(cmd, a, lane).reverse().slice(0, -2)"):
            self.assertIn(call, ROUTING)

    def test_lines_take_the_member_colour(self):
        self.assertIn("const who = (e.stats || e.baseline || e.from === wf.commander) ? e.to : e.from;", HTML)

    def test_trunk_to_the_right_column_avoids_left_column_nodes(self):
        self.assertIn("if (ys.some(y => Math.abs(y - 150) < 31)) {", LAYOUT)      # 中线上有节点挡着，才需要绕
        self.assertIn(": ys[0] - 30 - 12;", LAYOUT)


class LabelTest(unittest.TestCase):
    def test_labels_are_short_and_keep_the_title_as_a_tooltip(self):
        text = HTML[HTML.index("function buoyText(e) {"):HTML.index("function buoyTip(e) {")]
        self.assertFalse("title" in text)
        self.assertIn("tip.textContent = buoyTip(e);", HTML)

    def test_labels_avoid_nodes_and_each_other(self):
        anchor = HTML[HTML.index("function buoyAnchor("):HTML.index("function edgeKey(") if "function edgeKey(" in HTML[HTML.index("function buoyAnchor("):] else None]
        self.assertIn("y: flat ? raw.y - (lane || 0) : raw.y", anchor)       # 横段上按通道中线摆
        self.assertIn("flowNodeBoxes.some(q => hit(box, q, 3))", anchor)
        self.assertIn("taken.some(q => hit(box, q, 4))", anchor)

    def test_stats_live_inside_the_nodes(self):
        self.assertIn("statsMode && flowStats.has(n.key) ? flowStats.get(n.key) : n.role", HTML)
        render = HTML[HTML.index("function renderFlow() {"):HTML.index("function setHover(")]
        self.assertFalse("edges.concat(statsEdges())" in render)          # 统计模式不再往线上堆标签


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
