"""指挥席聊天界面：页面和外壳上的几条硬规矩。"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import desktop  # noqa: E402
import orch  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()
CHAT_JS = HTML[HTML.index("/* ── 指挥席 · 聊天界面"):HTML.index("function scheduleCommanderPoll(")]


class PageTest(unittest.TestCase):
    def test_model_output_never_goes_through_innerhtml(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertFalse(banned in CHAT_JS, banned)

    def test_links_only_http_and_open_outside(self):
        self.assertIn(r"\[[^\]\n]+\]\(https?:\/\/[^)\s]+\)", CHAT_JS)        # 只认 http(s) 链接
        self.assertIn('link.rel = "noreferrer noopener"', CHAT_JS)

    def test_approval_card_has_exactly_allow_once_and_deny(self):
        card = CHAT_JS[CHAT_JS.index("function chatApproval("):CHAT_JS.index("function chatQuestion(")]
        self.assertIn('"允许这一次"', card)
        self.assertIn('"拒绝"', card)
        for banned in ("始终允许", "以后都", "不再询问", "always", "updatedPermissions"):
            self.assertFalse(banned in card, banned)
        self.assertFalse(".focus()" in card)                                 # 不把焦点放到「允许」上
        self.assertFalse("autofocus" in card)
        self.assertEqual(card.count("chatDecide("), 2)                       # 只有两个按钮会回答

    def test_decisions_only_come_from_clicks(self):
        calls = [m.start() for m in re.finditer(r"chatDecide\(", CHAT_JS)]
        definition = CHAT_JS.index("async function chatDecide(")
        for at in calls:
            if at == definition + len("async function "):
                continue
            before = CHAT_JS[max(0, at - 900):at]            # 每一处调用都在某个按钮的 onclick 里面
            handler = before.rfind(".onclick = () =>")
            self.assertGreater(handler, before.rfind("\nfunction "), CHAT_JS[at - 60:at + 30])
        self.assertEqual(CHAT_JS.count('commanderApi("chat_decide"'), 1)

    def test_enter_does_not_send_during_ime_composition(self):
        self.assertIn("!event.isComposing && event.keyCode !== 229", CHAT_JS)

    def test_settings_offer_chat_and_terminal(self):
        self.assertRegex(HTML, r'<option value="chat">聊天界面（推荐）</option>\s*<option value="embedded">内置终端</option>')
        self.assertIn('launch_claude:"chat"', HTML)

    def test_reduced_motion_and_weights(self):
        self.assertRegex(HTML, r"@media \(prefers-reduced-motion:reduce\)\{\.chat-claude\.is-draft::after\{animation:none\}")
        css = HTML[HTML.index("/* 聊天界面：结构是聊天"):HTML.index("@media (prefers-reduced-motion:reduce){.chat-claude.is-draft")]
        for weight in re.findall(r"font-weight:(\d+)", css):
            self.assertLessEqual(int(weight), 500)

    def test_terminal_assets_are_not_loaded_for_chat(self):
        poll = HTML[HTML.index("async function pollCommander()"):HTML.index("async function runCommanderAction(")]
        chat_branch = poll[poll.index('if (commander.kind === "chat") {'):poll.index("} else if (result.state !== \"exited\" || result.data) {")]
        self.assertFalse("openCommanderTerminal" in chat_branch)


class BackendTest(unittest.TestCase):
    def test_default_and_choices(self):
        self.assertEqual(orch._SETTING_DEFAULTS["launch_claude"], "harness")
        for value in ("harness", "external", "manual"):
            self.assertTrue(orch._valid_setting("launch_claude", value))
        self.assertFalse(orch._valid_setting("launch_claude", "auto-approve"))

    def test_no_http_route_can_talk_to_the_chat(self):
        source = (ROOT / "orch.py").read_text(encoding="utf-8")
        for needle in ("/api/chat", "chat_send", "chat_decide", "chat_interrupt", "ChatSession"):
            self.assertNotIn(needle, source)

    def test_api_refuses_malformed_decisions(self):
        calls = []
        session = SimpleNamespace(kind="chat", decide=lambda *a: calls.append(a) or True,
                                  send=lambda text: calls.append(("send", text)) or True)
        api = SimpleNamespace(_shell=SimpleNamespace(quitting=False), _terminal_session=lambda: ("p1", session))
        api._chat_session = lambda: desktop.Api._chat_session(api)
        decide = lambda *a: desktop.Api.chat_decide(api, *a)                 # noqa: E731
        self.assertFalse(decide("r1", "yes"))                                # allow 必须是真正的布尔值
        self.assertFalse(decide("r1", 1))
        self.assertFalse(decide(None, True))
        self.assertFalse(decide("r1", True, "x" * 2001))
        self.assertFalse(decide("r1", True, "", ["not", "a", "dict"]))
        self.assertEqual(calls, [])
        self.assertTrue(decide("r1", False, "不行"))
        self.assertEqual(calls, [("r1", False, "不行", None)])
        self.assertFalse(desktop.Api.chat_send(api, 123))
        api._shell.quitting = True
        self.assertFalse(decide("r1", True))                                 # 正在退出时不再放行任何东西

    def test_terminal_sessions_are_not_reachable_through_chat_calls(self):
        terminal = SimpleNamespace(kind="terminal")
        api = SimpleNamespace(_shell=SimpleNamespace(quitting=False), _terminal_session=lambda: ("p1", terminal))
        api._chat_session = lambda: desktop.Api._chat_session(api)
        self.assertFalse(desktop.Api.chat_send(api, "hi"))
        self.assertFalse(desktop.Api.chat_decide(api, "r1", True))
        self.assertEqual(desktop.Api.chat_poll(api, 0, 0)["chat"], False)


if __name__ == "__main__":
    unittest.main()
