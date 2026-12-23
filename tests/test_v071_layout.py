"""外壳布局的静态检查：0.7.5 起是三页（规范 plans/2026-12-23-v075-spec.md §1、§2）。"""
from html.parser import HTMLParser
from pathlib import Path
import unittest

UI = Path(__file__).resolve().parents[1] / "ui"
VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class LayoutMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.by_id = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parent = self.stack[-1][1] if self.stack else {}
        if "id" in attrs:
            self.by_id[attrs["id"]] = (attrs, parent)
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

    def test_each_feature_has_one_page(self):
        for page in ("stage", "page-chat", "page-events"):
            self.assertEqual(self.ids[page][1]["id"], "pages")
        for name in ("flow-fold", "tasks-pane"):
            self.assertIn("console", self.ids[name][1]["class"].split())
        for name, page in (("chat-side", "page-chat"), ("harness", "page-chat"), ("file-preview", "page-chat")):
            self.assertEqual(self.ids[name][1]["id"], page)
        self.assertEqual(self.ids["harness-board"][1]["id"], "harness")
        self.assertEqual(self.ids["harness-board-grid"][1]["id"], "harness-board")
        for name in ("split-stage", "split-resizer", "flow-summary", "commander-toggle", "clock"):
            self.assertNotIn(name, self.ids)

    def test_only_the_first_page_shows_before_scripts_run(self):
        self.assertNotIn("hidden", self.ids["stage"][0])
        for page in ("page-chat", "page-events"):
            self.assertIn("hidden", self.ids[page][0])

    def test_keyboard_shortcuts(self):
        for name, key in (("chat-side-toggle", "1"), ("file-close", "2"), ("harness-grid-toggle", "H")):
            self.assertEqual(self.ids[name][0]["aria-keyshortcuts"], f"Alt+{key}")
        pages = (UI / "js" / "pages.js").read_text(encoding="utf-8")
        self.assertIn('["Digit1","Digit2","Digit3"]', pages)
        self.assertIn("event.ctrlKey", pages)
        side = (UI / "js" / "conversations.js").read_text(encoding="utf-8")
        for code in ("Digit1", "Digit2", "KeyH"):
            self.assertIn(f'event.code === "{code}"', side)
        self.assertEqual(self.ids["flow-compact-toggle"][0]["aria-controls"], "flow-fold")

    def test_script_order(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        order = [html.index(f"/ui/js/{name}.js") for name in
                 ("app", "pages", "commander", "harness", "conversations", "board", "events", "flow", "bays")]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
