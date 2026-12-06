"""0.7.1 §3 输入行、模型铭牌和默认模型的静态验收。"""
import re
import unittest
from html.parser import HTMLParser

from _ui import UI, ui_files, ui_source


class PermissionDialog(HTMLParser):
    """收集权限确认框内按钮的属性和可见文字。"""

    def __init__(self, html):
        super().__init__()
        self.in_dialog = False
        self.button = None
        self.buttons = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "dialog":
            self.in_dialog = attrs.get("id") == "harness-permission-dialog"
        if tag == "button" and self.in_dialog:
            self.button = (attrs, "")

    def handle_data(self, text):
        if self.button is not None:
            attrs, label = self.button
            self.button = (attrs, label + text)

    def handle_endtag(self, tag):
        if tag == "button" and self.button is not None:
            self.buttons.append(self.button)
            self.button = None
        if tag == "dialog":
            self.in_dialog = False


class TestCompose(unittest.TestCase):
    def test_switch_in_shared_composer(self):
        harness = (UI / "js" / "harness.js").read_text(encoding="utf-8")
        view = harness.split("function makeView(s, compact)", 1)[1].split("function getView(", 1)[0]
        self.assertIn('view.form = el("form", "harness-compose")', view)
        self.assertIn('"harness-permission"', view)
        self.assertIn('view.permission.setAttribute("role", "switch")', view)
        self.assertIn('inputRow.append(view.attach, view.input)', view)
        self.assertIn('view.form.append(inputRow, view.permission, actions)', view)
        self.assertNotRegex(view, r"tools\.(append|prepend)\([^)]*view\.permission")
        self.assertIn('actions.append(view.stop, view.interrupt, view.send)', view)
        self.assertIn('view.permission.setAttribute("aria-checked"', harness)
        self.assertIn('view.permission.setAttribute("aria-disabled"', harness)

    def test_permission_copy_and_focus(self):
        source = ui_source()
        for text in (
            "完全权限：关", "完全权限：开", "切换中…",
            "完全权限已关：改文件、跑命令前会先问你。点击开启",
            "完全权限已开：改文件、跑命令不再询问。点击关闭",
            " 已关闭完全权限，之后改文件、跑命令前会先问你",
            "开启 ${name} 的完全权限？",
        ):
            with self.subTest(text=text):
                self.assertIn(text, source)
        html = (UI / "index.html").read_text(encoding="utf-8")
        copy = re.search(r'<p id="harness-permission-copy"[^>]*>(.*?)</p>', html).group(1)
        self.assertEqual(re.sub(r"<[^>]+>", "", copy),
                         "开启后， 在这个项目里改文件、跑命令都不再问你，直到你把开关拨回「关」。"
                         "切换会重启会话并接着上次对话；已经改的文件、已经跑的命令无法自动撤销。"
                         "如果它正在回复或等你确认，这一轮会先中止。")
        buttons = PermissionDialog(html).buttons
        self.assertEqual([label for _, label in buttons], ["保持关闭", "开启完全权限"])
        self.assertEqual([label for attrs, label in buttons if "autofocus" in attrs], ["保持关闭"])
        for path in ui_files():
            with self.subTest(path=path.name):
                self.assertNotIn("逐条确认", path.read_text(encoding="utf-8"))

    def test_model_picker_copy_and_roles(self):
        source = (UI / "js" / "harness.js").read_text(encoding="utf-8")
        self.assertIn('list.setAttribute("role", "listbox")', source)
        self.assertIn('option.setAttribute("role", "option")', source)
        self.assertIn("document.body.append(popup)", source)
        for text in (
            "默认模型", "搜索或输入任意模型名…", "使用自定义模型「${typed}」", "✓",
            '"默认"', "CLI 实报", "最近", "设为 ${cliNames[info.cli]} 默认",
            "恢复 CLI 自带默认", "跟随默认", " 下次发消息时会用 ${next}",
            "已换成 ${next}，正在接着上次对话",
            " 正在处理这一轮，现在换成 ${next} 会先中止这一轮再重启。",
            "暂不切换", "中止并切换", "恢复为 ${entry.previous}",
            "无法用「${model}」启动 ${member(s.agent).label}，模型名可能不对，或者当前账号没有权限。",
        ):
            with self.subTest(text=text):
                self.assertIn(text, source)

    def test_model_search_highlights_first_match_and_enter_uses_highlight(self):
        source = (UI / "js" / "harness.js").read_text(encoding="utf-8")
        options = source.split("function renderModelOptions(", 1)[1].split("async function toggleModelPicker(", 1)[0]
        keyboard = source.split('event.key === "Enter"', 1)[1].split("requestModel(picker, choice.id);", 1)[0]
        self.assertIn("highlightModel(picker, typed && picker.options.length ? 0 : -1);", options)
        self.assertIn("const choice = picker.options[picker.index] || picker.options[0];", keyboard)
        self.assertNotIn(".find(", keyboard)

    def test_model_check_uses_selected_when_current_is_missing(self):
        source = (UI / "js" / "harness.js").read_text(encoding="utf-8")
        options = source.split("function renderModelOptions(", 1)[1].split("async function toggleModelPicker(", 1)[0]
        self.assertIn("const activeModel = info.current ?? info.selected;", options)
        self.assertIn("const currentModel = activeModel !== null && id === activeModel;", options)
        self.assertIn('option.setAttribute("aria-selected", String(currentModel));', options)
        self.assertIn('currentModel ? "✓" : ""', options)

    def test_model_switch_confirms_only_when_busy_and_effective_model_changes(self):
        source = (UI / "js" / "harness.js").read_text(encoding="utf-8")
        request = source.split("function requestModel(", 1)[1].split("async function setModel(", 1)[0]
        self.assertIn("const nextModel = model ?? info.default;", request)
        self.assertIn("const activeModel = s.model ?? info.current ?? info.selected;", request)
        self.assertRegex(request, r"if \(\(model === info\.override \|\| "
                         r"\(info\.override === null && model === info\.default\)\) && nextModel === activeModel\) "
                         r"\{\s*closeModelPicker\(true\);\s*return;")
        self.assertRegex(request, r"if \(!\(busy\(s\) && nextModel !== activeModel\)\) "
                         r"\{\s*apply\(\);\s*return;\s*\}[\s\S]*?confirm\.hidden = false;")

    def test_default_model_settings_copy(self):
        source = ui_source()
        for text in (
            "对话默认模型", "Claude", "ChatGPT (Codex)", "Gemini (agy)", "DeepSeek (dsh)",
            "跟随 CLI 自带默认", 'type="submit" disabled>保存</button>',
            "这里决定新开对话时用哪个模型，所有项目通用；留空就用各 CLI 自带的默认。"
            "后台派活（dispatch）的模型不受这里影响。",
            'document.createElement("datalist")', 'input.setAttribute("list", suggestions.id)',
        ):
            with self.subTest(text=text):
                self.assertIn(text, source)


if __name__ == "__main__":
    unittest.main()
