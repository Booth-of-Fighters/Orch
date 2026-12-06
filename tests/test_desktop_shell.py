"""看板页面与桌面外壳入口的验收测试（python -m unittest tests.test_desktop_shell -v）。

规范：plans/2026-12-06-v07-spec.md §4、§7。页面只认 window.orchHost。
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


class DashboardHtmlTest(unittest.TestCase):
    def test_new_structure(self):
        for i in ("proj", "palette", "welcome", "init-card", "screen-pill", "close-dialog",
                  "doctor-bar", "pin-btn"):
            self.assertRegex(HTML, rf'id="{i}"', i)

    def test_runtime_and_client_header(self):
        for s in ("/api/runtime", "/api/projects", "/api/projects/switch", "/api/projects/init",
                  "/api/doctor", "window.orchHost", "pickFolder", "openFile", "setPinned",
                  "X-Orch-Client", "window.orchDesk", "askClose", "askQuit"):
            self.assertIn(s, HTML, s)
        self.assertNotIn("pywebview", HTML)

    def test_ctrl_k(self):
        self.assertRegex(HTML, r"ctrlKey|metaKey")
        self.assertRegex(HTML, r"""["']k["']""")
        self.assertIn("Escape", HTML)

    def test_copy(self):
        for s in ("选一座项目，点亮你的协作星图", "选择项目目录", "初始化并进入", "换个目录",
                  "关闭窗口后要保留指挥台吗？", "收进托盘", "直接退出", "记住这次选择",
                  "已随桌面切换至", "锁定原项目",
                  "已与 orch 指挥台断开连接", "在浏览器打开", "复制地址", "agents.toml 解析失败",
                  "退出 orch 不会停止它们", "对话只能在桌面版里进行，这里只显示状态"):
            self.assertIn(s, HTML, s)
        self.assertNotIn("终端里的 dashboard", HTML)

    def test_no_external_links_and_reduced_motion(self):
        self.assertIsNone(re.search(r"https?://", HTML))
        self.assertIn("prefers-reduced-motion", HTML)


if __name__ == "__main__":
    unittest.main()
