"""指挥席界面的静态验收（python -m unittest tests.test_console_ui -v）。规范：final §4。"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()


class CommanderPaneTest(unittest.TestCase):
    def test_structure(self):
        for i in ("commander-pane", "commander-term", "commander-chips", "settings-dialog"):
            self.assertRegex(HTML, rf'id="{i}"', i)
        self.assertLess(HTML.index('id="rail-left"'), HTML.index('id="commander-pane"'))
        self.assertIn("view=commander", HTML)

    def test_uses_local_xterm_and_js_api_only(self):
        self.assertIn("/assets/vendor/xterm/xterm.js", HTML)
        self.assertIn("/assets/vendor/xterm/addon-fit.js", HTML)
        for api in ("console_poll", "console_write", "console_resize", "console_start", "console_restart",
                    "console_external", "open_console_window", "dock_console_window"):
            self.assertIn(api, HTML, api)
        self.assertNotRegex(HTML, r"/api/(console|commander)/(input|write|start|resize)")

    def test_copy(self):
        for s in ("指挥席", "拆出副窗", "收回主窗", "在终端打开", "重启会话", "规划新需求", "查看进度", "压缩上下文",
                  "等你确认操作", "倾听中", "找不到 claude 命令", "指挥台设置", "继续上次对话",
                  "在桌面版里使用指挥席", "/compact"):
            self.assertIn(s, HTML, s)

    def test_terminal_theme_and_shortcut(self):
        self.assertIn("--reading-bg:#100F24", HTML)
        self.assertIn("--reading-bg:#16142B", HTML)
        self.assertIn('background:cssValue("--reading-bg")', HTML)
        self.assertIn('cursor:"cursor"', HTML)
        self.assertIn("--term-cursor:var(--char-claude)", HTML)
        self.assertRegex(HTML, r"Backquote|['\"]`['\"]")

    def test_still_offline_and_light(self):
        self.assertIsNone(re.search(r"https?://", HTML))
        self.assertNotRegex(HTML, r"font-weight\s*:\s*(600|700|800|900|bold)\b")


if __name__ == "__main__":
    unittest.main()
