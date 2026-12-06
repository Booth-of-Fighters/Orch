import unittest

from test_v07_harness_codex import HarnessCase
from harness.dsh import DshSession


class TestDshDriver(HarnessCase, unittest.TestCase):
    driver = DshSession

    def initialize(self, f, approval_requests=True):
        init = f.request("initialize")
        self.assertEqual(init["params"]["cwd"], self.root)
        self.assertEqual(init["params"]["approvalRequests"], approval_requests)
        f.respond(init, {"serverInfo": {"name": "deepseek-harness-sdk-runtime"}})

    def handshake(self, s, f):
        self.initialize(f)
        self.assertEqual(self.event(s, "ready")["protocol"], "stream")
        s.send("one")
        prompt = f.request("session/prompt")
        f.respond(prompt, {"messageId": "m1"})
        return prompt["params"]["sessionId"]

    def sdk(self, f, sid, kind, **data):
        f.notify("session.event", sessionId=sid, event={"type": kind, "data": data})

    def test_sdk_committed_blocks_and_interrupt_resume(self):
        s, f = self.make()
        sid = self.handshake(s, f)
        self.sdk(f, sid, "assistant/message", message={"content": [{"type": "text", "text": "OK"}]})
        self.sdk(f, sid, "turn/end", reason={"kind": "completed"})
        self.assertEqual(self.event(s, "assistant")["blocks"][0]["text"], "OK")
        self.assertEqual(self.event(s, "result")["subtype"], "completed")
        s.send("two")
        f.request("session/prompt", 2)
        self.assertTrue(s.send("three", mode="interrupt"))
        self.assertEqual(self.event(s, "result", 2)["subtype"], "aborted")
        restarted = self.process(2)
        self.initialize(restarted)
        resume = restarted.request("session/resume")
        self.assertEqual(resume["params"], {"sessionId": sid, "permissionMode": "workspace-write"})
        restarted.respond(resume)
        self.assertEqual(restarted.request("session/prompt")["params"]["contentBlocks"][0]["text"], "three")

    def test_approval_scopes_using_tool_call_content(self):
        s, f = self.make()
        sid = self.handshake(s, f)

        def ask(rid, command):
            import json

            self.sdk(f, sid, "tool/call", name="shell", callId=f"call-{rid}",
                     arguments=json.dumps({"cmd": command}))
            f.say({"id": rid, "method": "approval/request",
                   "params": {"sessionId": sid, "toolName": "shell", "callId": f"call-{rid}", "reason": "review"}})

        self.approvals(s, ask, lambda rid, allowed: self.assertEqual(
            f.reply(rid), {"outcome": "allowed-once" if allowed else "rejected"}))

    def test_question_requires_user_input_and_uses_native_answer_shape(self):
        s, f = self.make()
        sid = self.handshake(s, f)
        f.say({"id": 17, "method": "user-question/ask", "params": {
            "sessionId": sid, "requestId": "question1", "questions": [
                {"id": "q1", "question": "Which?", "options": [{"label": "A"}]}]}})
        self.assertEqual(self.event(s, "question")["id"], "question1")
        self.assertFalse(s.decide("question1", "allow_once"))
        self.assertTrue(s.decide("question1", "allow_once", answers={"q1": "A"}))
        self.assertEqual(f.reply(17), {"answers": [{"id": "q1", "selected": ["A"]}]})

    def test_headless_fallback_applies_patch_and_reuses_session(self):
        s, f = self.make()
        f.respond(f.request("initialize"), error={"message": "sdk missing"})
        self.assertEqual(self.event(s, "ready")["protocol"], "turn")
        self.assertTrue(s.send("one"))
        turn = self.process(2)
        self.assertIn("workspace-write", turn.argv)
        self.assertIn("ask", turn.argv)
        self.assertTrue(turn.argv[turn.argv.index("--patch") + 1].endswith("dsh-headless.patch.yml"))
        self.assertNotIn("--session-id", turn.argv)
        turn.say({"type": "session", "sessionId": "dsh-headless1"})
        turn.say({"type": "text", "text": "OK"})
        turn.say({"type": "final", "sessionId": "dsh-headless1", "reason": {"kind": "completed"}, "text": "OK"})
        turn.finish()
        self.assertEqual(self.event(s, "assistant")["blocks"][0]["text"], "OK")
        self.assertEqual(self.event(s, "result")["subtype"], "completed")
        self.assertTrue(s.send("two"))
        self.assertIn("dsh-headless1", self.process(3).argv)

    def test_full_permission_preset(self):
        s, f = self.make("full")
        self.assertEqual(f.env["DSH_PERMISSION_MODE"], "danger-full-access")
        self.initialize(f, approval_requests=False)
        self.event(s, "ready")
