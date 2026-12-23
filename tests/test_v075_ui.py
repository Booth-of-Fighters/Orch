"""0.7.5 对话页：折叠、流式定稿、Claude 应用链接（规范 §3、§5）。"""
import json
import re
import shutil
import subprocess
import unittest

from _ui import ROOT, UI

HARNESS = (UI / "js" / "harness.js").read_text(encoding="utf-8")
COMMANDER = (UI / "js" / "commander.js").read_text(encoding="utf-8")


def function(source, name):
    match = re.search(rf"^( *)function {name}\(.*?^\1\}}", source, re.M | re.S)
    return match[0]


def node(script):
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(shutil.which("node"), "需要 node")
class StreamTest(unittest.TestCase):
    def settled(self, text, start=0):
        return node(function(HARNESS, "settled") + f"\nconsole.log(settled({json.dumps(text)}, {start}))")

    def test_a_growing_paragraph_is_not_final(self):
        self.assertEqual(self.settled("还在写"), 0)
        self.assertEqual(self.settled("一行\n还在写"), 0)

    def test_a_blank_line_finishes_the_paragraph(self):
        self.assertEqual(self.settled("第一段\n\n第二"), len("第一段\n\n"))

    def test_blank_lines_inside_an_open_code_block_do_not_split_it(self):
        self.assertEqual(self.settled("说明\n\n```py\na = 1\n\nb"), len("说明\n\n"))
        done = "```py\na = 1\n\nb\n```\n"
        self.assertEqual(self.settled(done + "后"), len(done))

    def test_continues_from_where_it_stopped(self):
        text = "甲\n\n乙\n\n丙"
        self.assertEqual(self.settled(text, 3), 6)

    def test_code_blocks_carry_their_language(self):
        script = r"""
const out = [];
const make = () => ({children:[], append(...x) { this.children.push(...x); }});
const document = {createDocumentFragment:make};
const chatNode = make, chatInline = () => {};
""" + function(COMMANDER, "chatMarkdown") + r"""
chatMarkdown("前\n```python title=x\na\nb\n```\n后\n```\nc\n```", (code, language) => { out.push([code, language]); return make(); });
console.log(JSON.stringify(out));"""
        self.assertEqual(node(script), [["a\nb", "python"], ["c", ""]])


class WiringTest(unittest.TestCase):
    def test_every_called_function_exists(self):
        """各脚本共用全局函数，没有打包器检查：漏搬一个，点到才报错。"""
        import builtins_js
        source = "\n".join((UI / "js" / name).read_text(encoding="utf-8")
                           for name in re.findall(r'/ui/js/(\w+\.js)"', (UI / "index.html").read_text(encoding="utf-8")))
        self.assertEqual(builtins_js.undefined_calls(source), [])

    def test_vanished_runs_do_not_break_the_poll(self):
        app = (UI / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (!run || before === run.status) continue;", app)


class FoldTest(unittest.TestCase):
    def test_three_modes_and_the_default(self):
        self.assertIn('const FOLDS = ["text", "code", "all"];', HARNESS)
        self.assertIn('lsGet("orch.fold") : "code"', HARNESS)
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'data-fold="(\w+)"', html), ["text", "code", "all"])

    def test_only_steps_are_folded_away(self):
        """确认、提问、报错和中断不算步骤：「只看文字」也要看得见。"""
        self.assertIn('const isStep = entry => entry.kind === "tool" || entry.kind === "read" || entry.auto;', HARNESS)
        self.assertEqual(HARNESS.count("auto:true"), 1)


class ClaudeLinkTest(unittest.TestCase):
    def test_shell_opens_only_a_validated_session(self):
        main = (ROOT / "electron" / "main.js").read_text(encoding="utf-8")
        opener = main[main.index("async function openClaude("):main.index("function openLinkInBrowser(")]
        self.assertIn("{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(sessionId)", opener)
        self.assertLess(opener.index("throw new Error"), opener.index("shell.openExternal"))
        self.assertEqual(main.count("claude://resume?session="), 1)
        self.assertIn('invoke("openClaude", sessionId)', (ROOT / "electron" / "preload.cjs").read_text(encoding="utf-8"))

    def test_page_only_calls_methods_the_runtime_has(self):
        page = (UI / "js" / "conversations.js").read_text(encoding="utf-8")
        listed = (ROOT / "orch.py").read_text(encoding="utf-8")
        listed = listed[listed.index("_HARNESS_METHODS"):][:4000]
        for method in set(re.findall(r'"harness\.(\w+)"', page)):
            self.assertIn(f'"{method}"', listed)


if __name__ == "__main__":
    unittest.main()
