"""玻璃看板 + 角色舱的静态验收（python -m unittest tests.test_glass_ui -v）。

规范：plans/2026-11-30-avatars-final.md §4。只查结构、文案和关键规则，视觉靠截图验收。
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()


class CharacterBayTest(unittest.TestCase):
    def test_four_bays_in_order(self):
        for key in ("claude", "gemini", "chatgpt", "deepseek"):
            self.assertRegex(HTML, rf'data-char="{key}"', key)
        self.assertRegex(HTML, r'id="rail-left"')
        self.assertRegex(HTML, r'id="rail-right"')
        left = HTML.index('id="rail-left"')
        right = HTML.index('id="rail-right"')
        self.assertLess(left, HTML.index('data-char="claude"'))
        self.assertLess(HTML.index('data-char="claude"'), HTML.index('data-char="gemini"'))
        self.assertLess(right, HTML.index('data-char="chatgpt"'))
        self.assertLess(HTML.index('data-char="chatgpt"'), HTML.index('data-char="deepseek"'))

    def test_states_and_assets(self):
        self.assertIn("/assets/characters/", HTML)
        for s in ("idle", "working", "done", "failed"):
            self.assertIn(f'"{s}"', HTML, s)
        self.assertIn("characters", HTML)  # 用后端算好的 characters 字段

    def test_nameplate_copy(self):
        for s in ("总指挥", "执行·优先", "副指挥", "执行·后备", "待命", "交付了", "失败了"):
            self.assertIn(s, HTML, s)

    def test_lines(self):
        for s in ("架构就绪，静候下一条指令", "银龙工坊静待派单", "有新需求吗？我脑子里已经转出三版了",
                  "甲板整洁，随时可以顶班", "抱歉出了点岔子，日志已经整理好了"):
            self.assertIn(s, HTML, s)

    def test_breathing_periods(self):
        for p in ("4.8s", "5.4s", "3.7s", "4.2s"):
            self.assertIn(p, HTML, p)

    def test_alt_c(self):
        self.assertRegex(HTML, r"altKey")
        self.assertRegex(HTML, r"""["'](c|C|KeyC)["']""")


class GlassTest(unittest.TestCase):
    def test_glass_and_specular(self):
        self.assertIn("backdrop-filter", HTML)
        self.assertIn("--mx", HTML)
        self.assertIn("--my", HTML)
        self.assertIn("pointermove", HTML)
        self.assertIn("requestAnimationFrame", HTML)
        self.assertIn("DeviceOrientationEvent", HTML)
        self.assertIn("orch.glass", HTML)  # 手动降级开关

    def test_reduced_motion_not_blanket(self):
        self.assertIn("prefers-reduced-motion", HTML)
        self.assertIsNone(re.search(r"\*\s*\{[^}]*animation\s*:\s*none\s*!important", HTML),
                          "不要用一刀切的 *{animation:none!important}")

    def test_fonts(self):
        self.assertIn('font-family:"Exo 2"', HTML)
        self.assertIn("HarmonyOS Sans SC", HTML)
        self.assertIn("Noto Sans SC", HTML)
        self.assertNotRegex(HTML, r"font-weight\s*:\s*(600|700|800|900|bold)\b", "最粗只用 500")

    def test_no_external_links(self):
        self.assertIsNone(re.search(r"https?://", HTML))


class HistoryUiTest(unittest.TestCase):
    def test_menu_and_dialog(self):
        for i in ("more-menu", "history-dialog", "history-clear", "undo-toast"):
            self.assertRegex(HTML, rf'id="{i}"', i)
        for s in ("清空历史记录…", "清空历史", "取消", "撤销", "暂无已结束的历史记录",
                  "/api/history/count", "/api/history/clear", "/api/history/restore"):
            self.assertIn(s, HTML, s)


class DesktopDefaultTest(unittest.TestCase):
    def test_default_window(self):
        src = (ROOT / "desktop.py").read_text(encoding="utf-8")
        self.assertRegex(src, r"DEFAULT_W\s*,\s*DEFAULT_H\s*=\s*1440\s*,\s*880")


if __name__ == "__main__":
    unittest.main()
