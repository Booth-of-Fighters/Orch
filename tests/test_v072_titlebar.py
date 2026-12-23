"""0.7.2 窗口按钮区与顶栏缩排（规范 §2）。"""
import re
import unittest

from _ui import ROOT, UI
from test_v071_layout import LayoutMarkup


class TestV072Titlebar(unittest.TestCase):
    def test_caption_inset_has_a_windows_fallback(self):
        main = (ROOT / "electron" / "main.js").read_text(encoding="utf-8")
        layout = re.search(r"const layoutCSS = `(.*?)`;", main, re.S)
        self.assertIsNotNone(layout)
        self.assertRegex(layout[1], r"--wco-right:\s*\$\{windowsOverlay\s*\?\s*WINDOWS_CAPTION_WIDTH")
        self.assertIn('setProperty("--wco-right"', main)
        self.assertIn('screen.on("display-metrics-changed", updateOverlayInsets)', main)
        self.assertIn('"maximize", "unmaximize", "restore"', main)

        base = (UI / "css" / "base.css").read_text(encoding="utf-8")
        self.assertRegex(base, r"--topbar-native-right:\s*clamp\(\s*var\(--wco-right")
        self.assertIn("env(titlebar-area-width,100vw)", base)
        self.assertRegex(base, r"padding-inline-end:[^;]*var\(--topbar-native-right\)")

    def test_whole_topbar_drags_the_window_except_controls(self):
        """只让空白占位可拖时，占位高度是 0，窗口就拖不动。"""
        main = (ROOT / "electron" / "main.js").read_text(encoding="utf-8")
        self.assertIn("html body .topbar-content { align-self: stretch; app-region: drag; }", main)
        self.assertEqual(main.count("app-region: drag"), 1)          # 写在 .topbar 上会被反光层继承，盖住按钮
        controls = re.search(r"([^\n]*)\{ app-region: no-drag; \}", main)[1]
        for tag in ("button", "a", "input", "select"):
            self.assertIn(f".topbar {tag}", controls)

    def test_topbar_compacts_in_priority_order(self):
        css = (UI / "css" / "bays.css").read_text(encoding="utf-8")
        modes = re.findall(r"@container topbar \(max-width:(\d+)px\)\{\n(.*?)^\}", css, re.M | re.S)
        status, project_name = modes
        self.assertGreater(int(status[0]), int(project_name[0]))
        self.assertRegex(status[1], r"\.sync-label\{display:none\}")
        self.assertRegex(project_name[1], r"\.proj\{max-width:")
        self.assertNotIn("flex-direction", status[1] + project_name[1])  # 0.7.5 起顶栏始终一行
        tokens = (UI / "css" / "tokens.css").read_text(encoding="utf-8")
        main = (ROOT / "electron" / "main.js").read_text(encoding="utf-8")
        height = re.search(r"--topbar-h:(\d+)px", tokens)[1]
        self.assertIn(f"const TITLEBAR_HEIGHT = {height};", main)    # 窗口按钮和顶栏一样高
        project = (UI / "css" / "dialogs.css").read_text(encoding="utf-8")
        self.assertRegex(project, r"\.proj \.proj-name\{[^}]*text-overflow:ellipsis")

    def test_rail_buttons_keep_accessible_names_and_tooltips(self):
        markup = LayoutMarkup()
        markup.feed((UI / "index.html").read_text(encoding="utf-8"))
        for button_id in ("accounts-open", "theme-toggle", "more-toggle"):
            with self.subTest(button=button_id):
                attrs, parent = markup.by_id[button_id]
                self.assertEqual(parent["id"], "page-rail")
                self.assertTrue(attrs["title"])
        self.assertIn("Alt+C", markup.by_id["stage-toggle"][0]["title"])
