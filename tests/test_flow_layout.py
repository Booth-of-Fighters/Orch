"""协作流转图：节点画得够大，视口跟着图的实际范围走。"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "dashboard.html").read_text(encoding="utf-8")
LAYOUT = HTML[HTML.index("function layoutNodes("):HTML.index("function pathFor(")]


class FlowLayoutTest(unittest.TestCase):
    def test_two_columns_from_four_members(self):
        self.assertIn("if (n >= 1 && n <= 3) {", LAYOUT)
        self.assertIn("} else if (n > 3) {", LAYOUT)
        self.assertIn("const pitch = rows => rows <= 2 ? 92 : rows === 3 ? 76 : 66;", LAYOUT)

    def test_rows_never_overlap(self):
        # 节点高 60：行距必须大于 60
        for pitch in map(int, re.search(r"rows <= 2 \? (\d+) : rows === 3 \? (\d+) : (\d+);", LAYOUT).groups()):
            self.assertGreater(pitch, 60)

    def test_columns_fit_the_canvas_and_do_not_touch(self):
        left, right = map(int, re.search(r"col === 0 \? (\d+) : (\d+), rowY", LAYOUT).groups())
        self.assertGreaterEqual((right - 120) - (left + 120), 30)       # 两列之间的空隙
        self.assertLessEqual(right + 120, 1192)                          # 右列不出画布
        self.assertGreaterEqual((left - 120) - (420 + 120), 100)         # 总指挥到左列之间留给连线

    def test_viewbox_follows_the_content(self):
        self.assertIn("flowView.top = top - 30 - FLOW_PAD;", LAYOUT)
        self.assertIn("flowView.bottom = bottom + 30 + FLOW_PAD;", LAYOUT)
        self.assertIn('flowEl.setAttribute("viewBox", "0 " + flowView.top + " 1200 " + (flowView.bottom - flowView.top));', HTML)

    def test_edges_and_stat_cards_use_the_same_bounds(self):
        flow_js = HTML[HTML.index("function layoutNodes("):HTML.index("function renderFlow()")]
        self.assertFalse(re.search(r"\b29[24] - ", flow_js))             # 不再按 0–300 的固定画布算
        self.assertIn("flowView.bottom - 8 - edgeY", flow_js)
        self.assertIn("const minY = flowView.top + 6;", flow_js)
        self.assertIn("flowView.bottom - 6 - g.h", flow_js)

    def test_panel_height(self):
        heights = list(map(int, re.findall(r"--flow-h:(\d+)px", HTML)))
        self.assertEqual(heights, [232, 248, 272])


if __name__ == "__main__":
    unittest.main()
