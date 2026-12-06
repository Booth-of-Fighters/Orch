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

    def test_topbar_compacts_in_priority_order(self):
        css = (UI / "css" / "bays.css").read_text(encoding="utf-8")
        modes = re.findall(r"@container topbar \(max-width:(\d+)px\)\{\n(.*?)^\}", css, re.M | re.S)
        status, labels, rows, *_ = modes
        self.assertGreater(int(status[0]), int(labels[0]))
        self.assertGreater(int(labels[0]), int(rows[0]))
        for selector in (".badge", ".sync-label", ".clock"):
            self.assertIn(selector, status[1])
        self.assertIn("display:none", status[1])
        self.assertRegex(labels[1], r"\.toggle-label[^{}]*\{display:none\}")
        self.assertIn("flex-direction:column", rows[1])
        project = (UI / "css" / "dialogs.css").read_text(encoding="utf-8")
        self.assertRegex(project, r"\.proj \.proj-name\{[^}]*text-overflow:ellipsis")

    def test_icon_buttons_keep_accessible_names_and_tooltips(self):
        markup = LayoutMarkup()
        markup.feed((UI / "index.html").read_text(encoding="utf-8"))
        for button_id, name, shortcut in (
            ("stage-toggle", "角色舞台", "Alt+C"),
            ("commander-toggle", "指挥席", "Ctrl+`"),
        ):
            with self.subTest(button=button_id):
                attrs, _ = markup.by_id[button_id]
                self.assertEqual(attrs["aria-label"], name)
                self.assertIn(shortcut, attrs["title"])
