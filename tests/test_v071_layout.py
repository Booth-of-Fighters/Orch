"""0.7.1 布局规范 §2 的静态检查。"""
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

UI = Path(__file__).resolve().parents[1] / "ui"
VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class LayoutMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.by_id = {}
        self.event_tab = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parent = self.stack[-1][1] if self.stack else {}
        if "id" in attrs:
            self.by_id[attrs["id"]] = (attrs, parent)
        if tag == "button" and attrs.get("data-view") == "events":
            self.event_tab = parent.get("id")
        if tag not in VOID_TAGS:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


class TestV071Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = LayoutMarkup()
        cls.markup.feed((UI / "index.html").read_text(encoding="utf-8"))
        cls.ids = cls.markup.by_id
        cls.app = (UI / "js" / "app.js").read_text(encoding="utf-8")

    def test_stage_structure(self):
        for name in ("flow-fold", "split-stage"):
            self.assertIn("console", self.ids[name][1]["class"].split())
        self.assertEqual(self.ids["split-stage"][0]["data-panes"], "both")
        for name in ("harness", "split-resizer", "tasks-pane"):
            self.assertEqual(self.ids[name][1]["id"], "split-stage")
        self.assertIn("workspace", self.ids["tasks-pane"][0]["class"].split())
        self.assertEqual(self.ids["harness-board"][1]["id"], "harness")
        self.assertEqual(self.ids["harness-board-grid"][1]["id"], "harness-board")
        for name in ("harness-resize", "harness-flow-compact", "harness-board-toggle"):
            self.assertNotIn(name, self.ids)

    def test_keyboard_shortcuts(self):
        for name, key in (("pane-chat-toggle", "1"), ("pane-tasks-toggle", "2"), ("harness-grid-toggle", "H")):
            self.assertEqual(self.ids[name][0]["aria-keyshortcuts"], f"Alt+{key}")
        self.assertIn("event.altKey", self.app)
        self.assertRegex(self.app, re.compile(r'"1":paneToggles\.chat, "2":paneToggles\.tasks, h:\$\("harness-grid-toggle"\)'))
        self.assertEqual(self.ids["flow-compact-toggle"][0]["aria-controls"], "flow-fold")

    def test_events_tab(self):
        self.assertEqual(self.markup.event_tab, "view-seg")
        self.assertIn("events", self.ids)

    def test_split_separator(self):
        attrs = self.ids["split-resizer"][0]
        self.assertEqual(attrs["role"], "separator")
        self.assertEqual(attrs["aria-orientation"], "vertical")
        self.assertEqual(attrs["tabindex"], "0")


if __name__ == "__main__":
    unittest.main()
