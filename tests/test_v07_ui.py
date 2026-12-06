"""0.7 界面静态验收（规范 §4 §7 §9）。视觉由截图验收。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ui import ui_files, ui_source  # noqa: E402


class TestSplit(unittest.TestCase):
    def test_ui_dir_split(self):
        self.assertTrue((ROOT / "ui" / "index.html").is_file())
        names = {p.name for p in ui_files()}
        for name in ("tokens.css", "cosmos.css", "board.css", "app.js", "cosmos.js", "board.js"):
            self.assertIn(name, names)

    def test_no_bundler_no_modules(self):
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('type="module"', html)


class TestHostBridge(unittest.TestCase):
    def test_uses_orch_host_not_pywebview(self):
        src = ui_source()
        self.assertIn("window.orchHost", src)
        self.assertNotIn("pywebview", src)
        self.assertNotIn("commanderApi(", src)
        self.assertIn("window.orchDesk", src)      # 外壳 → 页面的入口保留

    def test_browser_readonly_copy(self):
        self.assertIn("对话只能在桌面版里进行，这里只显示状态", ui_source())


class TestHarnessUi(unittest.TestCase):
    def setUp(self):
        self.src = ui_source()

    def test_dialog_grid_toggle(self):
        for text in ("⊞ 四栏", "▢ 单栏", "四个成员的对话并排显示（Alt+H）", "回到单人对话（Alt+H）"):
            self.assertIn(text, self.src)

    def test_approval_buttons_order(self):
        i, j, k = (self.src.find(t) for t in ('"拒绝"', '"允许一次"', '"允许这次对话"'))
        self.assertTrue(i >= 0 and j >= 0 and k >= 0, "三个按钮文案都要有")
        self.assertTrue(i < j < k, "从左到右：拒绝 / 允许一次 / 允许这次对话")
        self.assertIn("allow_session", self.src)
        self.assertIn("allow_once", self.src)

    def test_permission_copy(self):
        for text in ("逐条确认", "完全权限", "给完全权限",
                     "它在这个项目里改文件、跑命令都不再问你，直到你切回「逐条确认」。会话会重启并继续上次对话。"):
            self.assertIn(text, self.src)

    def test_other_copy(self):
        for text in ("打断并改口", "生成派活单", "回合模式", "发第一条消息时才会启动，不提前占内存。",
                     "想先和谁开工？直接写需求，或用 @ 点名", "成员与分工", "应用新分工"):
            self.assertIn(text, self.src)

    def test_no_default_focus_on_allow(self):
        self.assertNotRegex(self.src, r"允许[^\n]{0,80}\.focus\(\)")
        self.assertNotRegex(self.src, r'autofocus[^>]{0,80}允许')

    def test_reduced_motion_kept(self):
        self.assertIn("prefers-reduced-motion", self.src)


if __name__ == "__main__":
    unittest.main()
