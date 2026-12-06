import json
import tempfile
import time
import unittest

from test_v07_harness import FakeClaude
from harness.codex import CodexSession


class RpcFake(FakeClaude):
    def _pump(self):
        for line in self.stdin:
            try:
                msg = json.loads(line)
            except ValueError:
                msg = {"stdin": line.rstrip()}
            with self.cv:
                self.received.append(msg)
                self.cv.notify_all()
            req = msg.get("request") or {}
            if msg.get("type") == "control_request" and req.get("subtype") in ("initialize", "interrupt"):
                if "--continue" not in self.argv and len(self.argv) > 1:
                    self.say({"type": "control_response", "response": {
                        "subtype": "success", "request_id": msg["request_id"], "response": {}}})
        if self.argv[-1] != "-":
            self.finish()

    def finish(self, code=0):
        if self.code is None:
            self.code = code
            self.stdin.close()
            self.stdout.close()
            self.stderr.close()

    def kill(self):
        self.finish(1)

    def respond(self, request, result=None, error=None):
        self.say({"id": request["id"], **({"error": error} if error else {"result": result or {}})})

    def request(self, method, count=1):
        end = time.monotonic() + 4
        with self.cv:
            while time.monotonic() < end:
                frames = [frame for frame in self.received if frame.get("method") == method]
                if len(frames) >= count:
                    return frames[count - 1]
                self.cv.wait(0.05)
        raise AssertionError(f"missing {method} {count}")

    def reply(self, rid):
        return self.wait_for(lambda frame: frame.get("id") == rid and "method" not in frame)[-1]["result"]

    def notify(self, method, **params):
        self.say({"method": method, "params": params})


class HarnessCase:
    driver = None

    def make(self, permission="ask", resume=False, model=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.fakes = []

        def spawn(argv, *, cwd, env_overrides=None):
            fake = RpcFake(argv, cwd)
            fake.env = env_overrides or {}
            self.fakes.append(fake)
            return fake

        self.spawn = spawn
        session = self.driver("p", self.root, spawn=spawn, permission=permission, model=model)
        self.addCleanup(session.stop, 0.2)
        session.start(resume=resume)
        return session, self.fakes[0]

    def event(self, session, kind, count=1):
        end = time.monotonic() + 4
        seq = 0
        seen = []
        while time.monotonic() < end:
            batch, seq, _ = session.events_since(seq, 0.05)
            seen.extend(event for event in batch if event["type"] == kind)
            if len(seen) >= count:
                return seen[count - 1]
            time.sleep(0.005)
        raise AssertionError(f"missing {kind} {count}: {session.events_since(0)[0][-8:]}")

    def process(self, count):
        end = time.monotonic() + 4
        while time.monotonic() < end:
            if len(self.fakes) >= count:
                return self.fakes[count - 1]
            time.sleep(0.01)
        raise AssertionError(f"missing subprocess {count}")

    def approvals(self, session, ask, check):
        for i, (decision, command) in enumerate((("deny", "git status"), ("allow_once", "git diff"),
                                                  ("allow_session", "git log")), 1):
            ask(f"r{i}", command)
            self.assertEqual(self.event(session, "approval", i)["id"], f"r{i}")
            self.assertTrue(session.decide(f"r{i}", decision, "别跑"))
            check(f"r{i}", decision != "deny")
            done = self.event(session, "approval_done", i)
            self.assertEqual(done["scope"], {1: None, 2: "once", 3: "session"}[i])
        ask("r4", "git show")
        check("r4", True)
        self.assertEqual(self.event(session, "approval_auto")["reason"], "session")
        ask("r5", "git status && git log")
        self.assertEqual(self.event(session, "approval", 4)["id"], "r5")


class TestCodexDriver(HarnessCase, unittest.TestCase):
    driver = CodexSession

    def handshake(self, s, f, *, full=False):
        init = f.request("initialize")
        self.assertNotIn("jsonrpc", init)
        f.respond(init, {"userAgent": "codex"})
        f.request("initialized")
        start = f.request("thread/start")
        self.assertEqual(start["params"]["sandbox"], "danger-full-access" if full else "workspace-write")
        self.assertEqual(start["params"]["approvalPolicy"], "never" if full else "untrusted")
        f.respond(start, {"thread": {"id": "thread1"}, "model": "test"})
        self.assertEqual(self.event(s, "ready")["protocol"], "stream")

    def test_stream_queue_and_interrupt(self):
        s, f = self.make()
        self.assertTrue(s.send("one"))
        self.handshake(s, f)
        start = f.request("turn/start")
        f.notify("turn/started", threadId="thread1", turn={"id": "turn1"})
        f.respond(start, {"turn": {"id": "turn1"}})
        f.notify("item/agentMessage/delta", threadId="thread1", itemId="text-1", delta="OK")
        f.notify("item/completed", item={"type": "agentMessage", "id": "text-1", "text": "OK"})
        self.assertEqual(self.event(s, "delta")["text"], "OK")
        self.assertTrue(self.event(s, "assistant")["streamed"])
        self.assertTrue(s.send("later", mode="queue"))
        self.assertEqual(self.event(s, "queued")["text"], "later")
        self.assertTrue(s.send("replacement", mode="interrupt"))
        self.assertEqual(f.request("turn/interrupt")["params"]["turnId"], "turn1")
        f.notify("turn/completed", turn={"id": "turn1", "status": "interrupted"})
        self.assertEqual(self.event(s, "result")["subtype"], "interrupted")
        self.assertEqual(f.request("turn/start", 2)["params"]["input"][0]["text"], "replacement")
        f.notify("turn/completed", turn={"id": "turn2", "status": "completed"})
        self.assertEqual(f.request("turn/start", 3)["params"]["input"][0]["text"], "later")

    def test_approval_scopes(self):
        s, f = self.make()
        self.handshake(s, f)

        def ask(rid, command):
            f.say({"id": rid, "method": "item/commandExecution/requestApproval",
                   "params": {"command": command, "threadId": "thread1"}})

        self.approvals(s, ask, lambda rid, allowed: self.assertEqual(
            f.reply(rid), {"decision": "accept" if allowed else "decline"}))

    def test_fallback_uses_single_sandboxed_process_per_turn_and_resumes(self):
        s, f = self.make()
        f.respond(f.request("initialize"), error={"message": "unavailable"})
        self.assertEqual(self.event(s, "ready")["protocol"], "turn")
        self.assertTrue(s.send("first"))
        turn = self.process(2)
        self.assertIn("workspace-write", turn.argv)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", turn.argv)
        turn.say({"type": "thread.started", "thread_id": "thread2"})
        turn.say({"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}})
        turn.say({"type": "turn.completed"})
        turn.finish()
        self.assertEqual(self.event(s, "assistant")["blocks"][0]["text"], "OK")
        self.assertEqual(self.event(s, "result")["subtype"], "completed")
        self.assertTrue(s.send("second"))
        self.assertIn("resume", self.process(3).argv)
        self.assertIn("thread2", self.process(3).argv)

    def test_full_handshake(self):
        s, f = self.make("full")
        self.handshake(s, f, full=True)

    def test_file_approval_requires_every_path_to_match_directory(self):
        s, f = self.make()
        self.handshake(s, f)
        s.send("one")
        f.request("turn/start")

        def ask(rid, paths):
            f.notify("item/started", item={"id": rid, "type": "fileChange",
                                          "changes": [{"path": path} for path in paths]})
            f.say({"id": rid, "method": "item/fileChange/requestApproval", "params": {"itemId": rid}})

        ask("a", ["src/a.py"])
        self.assertEqual(self.event(s, "approval")["input"]["paths"], ["src/a.py"])
        self.assertTrue(s.decide("a", "allow_session"))
        self.assertEqual(f.reply("a"), {"decision": "accept"})
        ask("b", ["src/b.py", "src/c.py"])
        self.assertEqual(f.reply("b"), {"decision": "accept"})
        ask("c", ["src/d.py", "test/d.py"])
        self.assertEqual(self.event(s, "approval", 2)["id"], "c")

    def test_factory_uses_launcher_and_keeps_member_name(self):
        from harness import make_session

        cfg = {"cmd": [r"C:\Tools\codex.cmd", "exec", "-m", "gpt-test", "-c", 'model_provider="openai"',
                       "-c", 'sandbox_mode="danger-full-access"', "--full-auto"]}
        session = make_session("p", "reviewer", ".", "ask", cfg)
        self.assertIsInstance(session, CodexSession)
        self.assertEqual((session.agent, session.command), ("reviewer", cfg["cmd"][0]))
        argv = session._stream_command()
        self.assertIn('model="gpt-test"', argv)
        self.assertIn('model_provider="openai"', argv)
        self.assertNotIn('sandbox_mode="danger-full-access"', argv)
        self.assertNotIn("--full-auto", argv)
