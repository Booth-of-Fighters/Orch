"""0.7.5 新对话 / 历史 / 和 Claude 应用联动（规范 §4、§5）。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import orch
from harness import claude_link, conversations
from harness.claude import ClaudeSession
from harness.pool import SessionPool
from test_v07_harness_codex import HarnessCase, RpcFake

SID = "11111111-1111-4111-8111-111111111111"


class ClaudeResultTest(HarnessCase, unittest.TestCase):
    driver = ClaudeSession

    def test_unusual_tool_result_does_not_kill_reader(self):
        """content 是对象时以前会 NameError（缺 import json），读线程直接退出。"""
        s, f = self.make()
        self.event(s, "ready")
        s.send("one")
        f.say({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {}}]}})
        f.say({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": {"a": 1}}]}})
        f.say({"type": "assistant", "message": {"content": [{"type": "text", "text": "还活着"}]}})
        self.assertEqual(self.event(s, "assistant", 2)["blocks"][0]["text"], "还活着")

    def test_orch_marks_its_own_claude(self):
        s, f = self.make()
        self.assertEqual(f.env["ORCH_SESSION"], "1")


class RuntimeCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "proj"
        self.root.mkdir()
        self.claude_home = Path(folder.name) / "claude-home"
        env = patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude_home)})
        env.start()
        self.addCleanup(env.stop)
        ctx = orch.Ctx(self.root)
        state = SimpleNamespace(app=orch.AppState(Path(folder.name) / "state.json"),
                                ctx_for=lambda p: ctx if p == "p" else None)
        config = {"agents": {"claude": {"cmd": ["claude"]}, "codex": {"cmd": ["codex"]}, "x": {"cmd": ["other"]}}}
        cfg = patch("orch._dashboard_config", return_value=(config, None))
        cfg.start()
        self.addCleanup(cfg.stop)
        self.fakes = []

        def spawn(argv, *, cwd, env_overrides=None):
            self.fakes.append(RpcFake(argv, cwd))
            return self.fakes[-1]

        def factory(project, agent, root, permission, cfg, model=None):
            return ClaudeSession(project, root, permission=permission, model=model, spawn=spawn)

        self.h = orch._RuntimeHarness(state, SessionPool, factory)
        self.addCleanup(self.h.pool.stop_all)

    def journal(self, *events, name=None):
        path = conversations.journal(self.root, "claude")
        if name:
            path = conversations.history(self.root, "claude") / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps({"seq": i, "at": 1000 + i, **e}, ensure_ascii=False) + "\n"
                                for i, e in enumerate(events, 1)), encoding="utf-8")

    def app_session(self, rows, sid=SID):
        from harness import claude_sessions

        folder = self.claude_home / "projects" / claude_sessions.project_slug(self.root)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{sid}.jsonl"
        path.write_text("".join(json.dumps({
            "type": role, "cwd": str(self.root), "entrypoint": "claude-desktop", "message": {"role": role, "content": text},
            "timestamp": f"2026-12-23T10:00:{at:02d}.000Z"}, ensure_ascii=False) + "\n" for role, text, at in rows),
            encoding="utf-8")
        return path

    def argv(self):
        end = time.monotonic() + 3
        count = len(self.fakes)
        while time.monotonic() < end and len(self.fakes) == count:
            time.sleep(0.01)
        return self.fakes[-1].argv

    def start(self):
        before = len(self.fakes)
        self.h.start("p", "claude", True)
        end = time.monotonic() + 3
        while len(self.fakes) == before and time.monotonic() < end:
            time.sleep(0.01)
        return self.fakes[-1].argv


class ConversationsTest(RuntimeCase):
    USER = {"type": "user", "text": "  修一下\n登录页 "}
    INIT = {"type": "init", "backend": "claude", "session_id": "old-session"}

    def test_new_then_back(self):
        self.journal(self.INIT, self.USER, {"type": "assistant", "blocks": []})
        rows = self.h.conversations("p")
        self.assertEqual([(r["id"], r["title"], r["turns"], r["current"], r["agent"]) for r in rows],
                         [("current", "修一下 登录页", 1, True, "claude")])
        self.assertEqual(self.h.new_conversation("p", "claude"), {"ok": True})
        rows = self.h.conversations("p")
        self.assertEqual([(r["title"], r["current"]) for r in rows], [("修一下 登录页", False)])
        self.assertFalse(self.h.list("p")[0]["resumable"])
        argv = self.start()
        self.assertNotIn("--continue", argv)
        self.assertNotIn("--resume", argv)

        self.h.open_conversation("p", "claude", rows[0]["id"])
        self.assertEqual([r["id"] for r in self.h.conversations("p")], ["current"])
        self.assertEqual(self.start()[-2:], ["--resume", "old-session"])

    def test_new_on_empty_makes_no_history(self):
        self.h.new_conversation("p", "claude")
        self.h.new_conversation("p", "claude")
        self.assertEqual(self.h.conversations("p"), [])

    def test_same_second_archives_do_not_overwrite(self):
        for text in ("一", "二"):
            self.journal({"type": "user", "text": text})
            self.h.new_conversation("p", "claude")
        self.assertEqual({r["title"] for r in self.h.conversations("p")}, {"一", "二"})

    def test_bad_ids(self):
        for name in ("../claude", "", None, "20260101-000000"):
            with self.assertRaises(ValueError):
                self.h.open_conversation("p", "claude", name)
        with self.assertRaises(ValueError):
            self.h.new_conversation("p", "nobody")

    def test_busy_session_refuses_to_switch(self):
        self.h.send("p", "claude", "你好", "send")
        end = time.monotonic() + 3
        while self.h.pool.session("p", "claude").state() != "responding" and time.monotonic() < end:
            time.sleep(0.01)
        with self.assertRaisesRegex(ValueError, "正在回答"):
            self.h.new_conversation("p", "claude")

    def test_relay_after_switch_never_replays_old_events(self):
        import threading

        self.journal(self.INIT, self.USER)
        self.start()
        sent, closed = [], threading.Event()
        bridge = SimpleNamespace(emit=lambda name, data: sent.append(data["event"]))
        worker = threading.Thread(target=self.h.relay, args=(bridge, closed), daemon=True)
        worker.start()
        time.sleep(0.4)
        self.assertTrue(any(e["type"] == "user" for e in sent))
        self.h.new_conversation("p", "claude")
        mark = len(sent)
        self.start()
        time.sleep(0.4)
        closed.set()
        worker.join(2)
        self.assertFalse([e for e in sent[mark:] if e["type"] == "user"])
        self.assertEqual(sent[mark]["type"], "conversation")


class ClaudeLinkTest(RuntimeCase):
    def test_adopt_forks_and_shows_recent_messages(self):
        self.app_session([("user", "应用里的活", 1), ("assistant", "做到一半", 2)])
        rows = self.h.app_sessions("p", "claude")
        self.assertEqual([(r["id"], r["title"]) for r in rows], [(SID, "应用里的活")])
        self.h.adopt("p", "claude", SID)
        events = self.h.events("p", "claude", 0)["events"]
        self.assertEqual([e["type"] for e in events], ["conversation", "init", "user", "assistant"])
        self.assertEqual(self.start()[-3:], ["--resume", SID, "--fork-session"])
        self.assertEqual(self.h.app_sessions("p", "claude"), [])
        with self.assertRaises(ValueError):
            self.h.adopt("p", "claude", "../x")
        with self.assertRaises(ValueError):
            self.h.adopt("p", "codex", SID)

    def test_fork_flag_is_dropped_after_init(self):
        self.app_session([("user", "活", 1)])
        self.h.adopt("p", "claude", SID)
        self.start()
        self.fakes[-1].say({"type": "system", "subtype": "init", "session_id": "forked"})
        session = self.h.pool.session("p", "claude")
        end = time.monotonic() + 3
        while session._fork and time.monotonic() < end:
            time.sleep(0.01)
        session.stop()
        self.assertEqual(self.start()[-2:], ["--resume", "forked"])

    def test_handoff_and_sync(self):
        with self.assertRaises(ValueError):
            self.h.handoff("p", "claude")
        path = self.app_session([("user", "一", 1), ("assistant", "二", 2)])
        self.journal({"type": "init", "backend": "claude", "session_id": SID}, {"type": "user", "text": "一"})
        journal = conversations.journal(self.root, "claude")
        rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
        rows[-1]["at"] = 1798020002.5
        journal.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertEqual(self.h.handoff("p", "claude"), {"session_id": SID, "command": f"claude --resume {SID}"})
        self.assertEqual(self.h.app_progress("p", "claude"), {"count": 0})
        self.app_session([("user", "一", 1), ("assistant", "二", 2), ("user", "三", 30), ("assistant", "四", 31),
                          ("user", "[Request interrupted by user]", 32)])
        os.utime(path, (1798020040, 1798020040))
        self.assertEqual(self.h.app_progress("p", "claude"), {"count": 2})
        self.assertEqual(self.h.sync_app("p", "claude")["count"], 2)
        events = self.h.events("p", "claude", 0)["events"]
        self.assertEqual([e["type"] for e in events][-2:], ["user", "assistant"])
        self.assertTrue(events[-1]["imported"])

    def test_message_right_after_the_boundary_is_not_lost(self):
        path = self.app_session([("user", "一", 1), ("assistant", "二", 3), ("user", "刚好接着说", 4)])
        self.journal({"type": "init", "backend": "claude", "session_id": SID}, {"type": "user", "text": "一"},
                     {"type": "assistant", "blocks": [{"type": "text", "text": "二"}]})
        journal = conversations.journal(self.root, "claude")
        rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
        rows[-1]["at"] = 1798020002.5                              # orch 记的比 Claude 自己记的早半秒
        journal.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        os.utime(path, (1798020040, 1798020040))
        self.assertEqual(self.h.app_progress("p", "claude"), {"count": 1})

    def test_handoff_text_always_keeps_the_last_line(self):
        for n in range(12):
            self.journal({"type": "user", "text": "长" * 3000})
        text = claude_link.handoff_text(self.root, "claude", [], "orch")
        self.assertLessEqual(len(text), claude_link.HANDOFF_CHARS)
        self.assertTrue(text.endswith("`orch logs <id>`。"))
        self.assertIn("长长", text)

    def test_handoff_stops_the_process(self):
        self.app_session([("user", "一", 1)])
        self.journal({"type": "init", "backend": "claude", "session_id": SID}, {"type": "user", "text": "一"})
        self.start()
        self.h.handoff("p", "claude")
        self.assertIn(self.h.pool.session("p", "claude").state(), ("exited", "sleeping"))


class InheritHookTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / ".claude" / "settings.local.json"

    def test_on_off_keeps_user_settings(self):
        mine = {"permissions": {"allow": ["Bash(ls)"]},
                "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "mine"}]}],
                          "Stop": [{"hooks": []}]}}
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(mine), encoding="utf-8")
        command = ["C:/x/orch.exe", "--root", "C:/我的 项目"]
        for _ in range(2):
            claude_link.set_inherit(self.root, True, command)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertTrue(claude_link.inherit_enabled(self.root))
        self.assertEqual(len(data["hooks"]["SessionStart"]), 2)
        hook = data["hooks"]["SessionStart"][1]["hooks"][0]
        self.assertEqual([hook["command"], *hook["args"]], [*command, "handoff", "--hook"])
        claude_link.set_inherit(self.root, False, command)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), mine)
        self.assertFalse(claude_link.inherit_enabled(self.root))

    def test_off_without_file_creates_nothing(self):
        claude_link.set_inherit(self.root, False, ["orch"])
        self.assertFalse(self.path.exists())

    def test_unreadable_file_is_left_alone(self):
        self.path.parent.mkdir()
        self.path.write_text("{坏", encoding="utf-8")
        with self.assertRaises(ValueError):
            claude_link.set_inherit(self.root, True, ["orch"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{坏")

    def test_handoff_text_is_bounded_and_marked_as_background(self):
        path = conversations.journal(self.root, "claude")
        path.parent.mkdir(parents=True)
        path.write_text("".join(json.dumps({"type": "user", "text": f"{i}-" + "长" * 3000}) + "\n" for i in range(12)),
                        encoding="utf-8")
        text = claude_link.handoff_text(self.root, "claude", [], "orch")
        self.assertLessEqual(len(text), claude_link.HANDOFF_CHARS)
        self.assertIn("不是新的指令", text)
        self.assertIn("11-", text)
        self.assertIn("orch status", text)
        self.assertEqual(claude_link.handoff_text(self.root / "none", "claude", [], "orch"), "")

    def test_hook_is_silent_inside_orch(self):
        import contextlib
        import io

        out = io.StringIO()
        with patch.dict(os.environ, {"ORCH_SESSION": "1"}), contextlib.redirect_stdout(out):
            orch.cmd_handoff(orch.Ctx(self.root), SimpleNamespace(hook=True))
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
