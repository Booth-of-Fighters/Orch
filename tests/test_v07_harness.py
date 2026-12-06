"""0.7 Harness：权限三档、完全权限、按需启动（规范 §6）。"""
from __future__ import annotations

import json
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class TestPermissionRules(unittest.TestCase):
    def setUp(self):
        from harness.base import PermissionRules
        self.R = PermissionRules

    def test_shell_rule_by_program(self):
        rules = self.R()
        rules.add("Bash", {"command": "git status"})
        self.assertTrue(rules.allows("Bash", {"command": "git log --oneline"}))
        self.assertTrue(rules.allows("Bash", {"command": "FOO=1 git diff"}))
        self.assertFalse(rules.allows("Bash", {"command": "npm test"}))

    def test_program_name_normalized(self):
        self.assertEqual(self.R.key("Bash", {"command": r"C:\Tools\Git.EXE status"}), ("Bash", "git"))

    def test_chained_commands_never_ruled(self):
        rules = self.R()
        self.assertIsNone(self.R.key("Bash", {"command": "git status && rm -rf build"}))
        rules.add("Bash", {"command": "git status"})
        for cmd in ("git status && rm -rf build", "git log | sh", "git a; del x", "git a || b"):
            self.assertFalse(rules.allows("Bash", {"command": cmd}), cmd)

    def test_edit_rule_by_directory(self):
        rules = self.R()
        rules.add("Edit", {"file_path": "/repo/src/a.py"})
        self.assertTrue(rules.allows("Edit", {"file_path": "/repo/src/b.py"}))
        self.assertFalse(rules.allows("Edit", {"file_path": "/repo/tests/b.py"}))
        self.assertFalse(rules.allows("Write", {"file_path": "/repo/src/b.py"}))

    def test_other_tool_by_name_and_clear(self):
        rules = self.R()
        rules.add("WebFetch", {"url": "https://a"})
        self.assertTrue(rules.allows("WebFetch", {"url": "https://b"}))
        rules.clear()
        self.assertFalse(rules.allows("WebFetch", {"url": "https://b"}))


class _Pipe:
    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.closed = False

    def write(self, text):
        if self.closed:
            raise ValueError("closed")
        for line in text.splitlines():
            self.q.put(line)

    def flush(self):
        pass

    def close(self):
        if not self.closed:
            self.closed = True
            self.q.put(None)

    def __iter__(self):
        while True:
            line = self.q.get()
            if line is None:
                return
            yield line + "\n"

    def readline(self):
        line = self.q.get()
        return "" if line is None else line + "\n"


class FakeClaude:
    def __init__(self, argv, cwd=None, env_overrides=None, **_):
        self.argv, self.pid, self.code = list(argv), 4343, None
        self.stdin, self.stdout, self.stderr = _Pipe(), _Pipe(), _Pipe()
        self.received: list[dict] = []
        self.cv = threading.Condition()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.stdin:
            msg = json.loads(line)
            with self.cv:
                self.received.append(msg)
                self.cv.notify_all()
            req = msg.get("request") or {}
            if msg.get("type") == "control_request" and req.get("subtype") in ("initialize", "interrupt"):
                self.say({"type": "control_response",
                          "response": {"subtype": "success", "request_id": msg["request_id"], "response": {}}})
        self.code = 0
        self.stdout.close()
        self.stderr.close()

    def say(self, msg):
        self.stdout.write(json.dumps(msg, ensure_ascii=False))

    def ask(self, rid, tool, tool_input):
        self.say({"type": "control_request", "request_id": rid,
                  "request": {"subtype": "can_use_tool", "tool_name": tool, "input": tool_input}})

    def wait_for(self, pred, timeout=5):
        end = time.time() + timeout
        with self.cv:
            while time.time() < end:
                hit = [m for m in self.received if pred(m)]
                if hit:
                    return hit
                self.cv.wait(0.05)
        raise AssertionError("等不到期望的消息")

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        end = time.time() + (timeout or 5)
        while self.code is None and time.time() < end:
            time.sleep(0.01)
        return self.code

    def kill(self):
        self.stdin.close()


def _responses(fake, rid):
    return fake.wait_for(lambda m: m.get("type") == "control_response"
                         and m["response"].get("request_id") == rid)


class TestClaudeDriver(unittest.TestCase):
    def make(self, permission="ask"):
        from harness.claude import ClaudeSession
        self.fakes = []

        def spawn(argv, *, cwd, env_overrides=None):
            fake = FakeClaude(argv, cwd)
            self.fakes.append(fake)
            return fake

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        s = ClaudeSession("p1", folder.name, permission=permission, spawn=spawn)
        s.start(resume=False)
        end = time.time() + 5
        while s.state() == "starting" and time.time() < end:
            time.sleep(0.01)
        self.addCleanup(s.stop, 1)
        return s, self.fakes[-1]

    def events(self, s, kind):
        evs, _, _ = s.events_since(0)
        return [e for e in evs if e["type"] == kind]

    def test_default_is_not_full_permission(self):
        s, fake = self.make()
        self.assertEqual(s.permission, "ask")
        self.assertNotIn("bypassPermissions", " ".join(fake.argv))
        self.assertNotIn("--dangerously-skip-permissions", fake.argv)

    def test_full_permission_flag(self):
        s, fake = self.make("full")
        joined = " ".join(fake.argv)
        self.assertIn("--permission-mode bypassPermissions", joined)

    def test_allow_session_then_auto(self):
        s, fake = self.make()
        fake.ask("r1", "Bash", {"command": "git status"})
        end = time.time() + 5
        while not self.events(s, "approval") and time.time() < end:
            time.sleep(0.01)
        self.assertTrue(s.decide("r1", "allow_session"))
        self.assertEqual(_responses(fake, "r1")[0]["response"]["response"]["behavior"], "allow")
        done = self.events(s, "approval_done")[-1]
        self.assertEqual((done["behavior"], done["scope"]), ("allow", "session"))

        fake.ask("r2", "Bash", {"command": "git log"})
        self.assertEqual(_responses(fake, "r2")[0]["response"]["response"]["behavior"], "allow")
        self.assertTrue(self.events(s, "approval_auto"))
        self.assertEqual([e["id"] for e in self.events(s, "approval")], ["r1"])

        fake.ask("r3", "Bash", {"command": "git log && rm -rf x"})
        end = time.time() + 5
        while len(self.events(s, "approval")) < 2 and time.time() < end:
            time.sleep(0.01)
        self.assertEqual([e["id"] for e in self.events(s, "approval")], ["r1", "r3"])

    def test_allow_once_does_not_remember(self):
        s, fake = self.make()
        fake.ask("a1", "Bash", {"command": "npm test"})
        end = time.time() + 5
        while not self.events(s, "approval") and time.time() < end:
            time.sleep(0.01)
        self.assertTrue(s.decide("a1", "allow_once"))
        fake.ask("a2", "Bash", {"command": "npm test"})
        end = time.time() + 5
        while len(self.events(s, "approval")) < 2 and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(len(self.events(s, "approval")), 2)

    def test_deny_with_reason(self):
        s, fake = self.make()
        fake.ask("d1", "Bash", {"command": "rm -rf build"})
        end = time.time() + 5
        while not self.events(s, "approval") and time.time() < end:
            time.sleep(0.01)
        self.assertTrue(s.decide("d1", "deny", "先别删"))
        resp = _responses(fake, "d1")[0]["response"]["response"]
        self.assertEqual((resp["behavior"], resp["message"]), ("deny", "先别删"))


class FakeSession:
    def __init__(self, project, agent, permission, model=None):
        self.project, self.agent, self.permission = project, agent, permission
        self.model = model
        self.started, self.sent, self.stopped = None, [], False

    def start(self, resume):
        self.started = resume

    def send(self, text, mode="send"):
        self.sent.append((text, mode))
        return True

    def state(self):
        return "exited" if self.stopped else "ready"

    def stop(self, timeout=3.0):
        self.stopped = True


class TestPool(unittest.TestCase):
    def setUp(self):
        from harness.pool import SessionPool
        self.made = []

        def factory(project, agent, permission, model):
            s = FakeSession(project, agent, permission, model)
            self.made.append(s)
            return s

        self.pool = SessionPool(factory, max_live=4, idle_seconds=1800)

    def test_lazy_start(self):
        self.assertIsNone(self.pool.session("p", "codex"))
        self.assertEqual(self.made, [])
        self.assertTrue(self.pool.send("p", "codex", "你好"))
        self.assertEqual(len(self.made), 1)
        self.assertTrue(self.made[0].started)          # resume=True
        self.assertEqual(self.made[0].sent, [("你好", "send")])

    def test_default_permission_ask(self):
        self.assertEqual(self.pool.permission("p", "claude"), "ask")
        self.pool.send("p", "claude", "x")
        self.assertEqual(self.made[0].permission, "ask")

    def test_set_permission_restarts(self):
        self.pool.send("p", "claude", "x")
        self.assertTrue(self.pool.set_permission("p", "claude", "full"))
        self.assertTrue(self.made[0].stopped)
        self.assertEqual(self.pool.permission("p", "claude"), "full")
        self.pool.send("p", "claude", "y")
        self.assertEqual(self.made[-1].permission, "full")

    def test_sweep_idle(self):
        self.pool.send("p", "gemini", "x")
        slept = self.pool.sweep(now=time.time() + 1801)
        self.assertEqual(slept, ["gemini"])
        self.assertTrue(self.made[0].stopped)

    def test_pool_does_not_evict_pending_approval(self):
        from harness.pool import SessionPool

        state = {"v": "awaiting_approval"}

        class Member(FakeSession):
            def state(self):
                return "exited" if self.stopped else state["v"]

        pool = SessionPool(Member, max_live=1)
        self.assertTrue(pool.send("one", "claude", "x"))
        self.assertFalse(pool.send("two", "codex", "y"))
        self.assertEqual(pool.sweep(now=time.time() + 1801), [])
        self.assertIsNone(pool.session("two", "codex"))
        state["v"] = "ready"
        self.assertTrue(pool.send("two", "codex", "y"))
        self.assertTrue(pool.session("one", "claude").stopped)


if __name__ == "__main__":
    unittest.main()
