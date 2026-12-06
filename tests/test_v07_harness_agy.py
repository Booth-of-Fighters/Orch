import unittest

from test_v07_harness_codex import HarnessCase
from harness.agy import AgySession


class TestAgyDriver(HarnessCase, unittest.TestCase):
    driver = AgySession

    def handshake(self, s, f):
        init = f.request("initialize")
        self.assertEqual((init["jsonrpc"], init["params"]["protocolVersion"]), ("2.0", 1))
        f.respond(init, {"protocolVersion": 1})
        new = f.request("session/new")
        f.respond(new, {"sessionId": "agy1"})
        self.assertEqual(self.event(s, "ready")["protocol"], "stream")

    def test_stream_interrupt_and_load_without_replaying_history(self):
        s, f = self.make()
        self.handshake(s, f)
        s.send("one")
        prompt = f.request("session/prompt")
        f.notify("session/update", sessionId="agy1", update={
            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "OK"}})
        self.assertEqual(self.event(s, "delta")["text"], "OK")
        self.assertTrue(s.send("replacement", mode="interrupt"))
        cancel = f.request("session/cancel")
        self.assertNotIn("id", cancel)
        f.respond(prompt, {"stopReason": "cancelled"})
        self.assertEqual(self.event(s, "assistant")["blocks"][0]["text"], "OK")
        self.assertEqual(self.event(s, "result")["subtype"], "cancelled")
        f.request("session/prompt", 2)
        s.stop()
        s.start(resume=True)
        restored = self.process(2)
        restored.respond(restored.request("initialize"), {"protocolVersion": 1})
        load = restored.request("session/load")
        self.assertEqual(load["params"]["sessionId"], "agy1")
        restored.notify("session/update", sessionId="agy1", update={
            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "old"}})
        restored.respond(load, {"sessionId": "agy1"})
        self.event(s, "ready", 2)
        events, _, _ = s.events_since(0)
        self.assertEqual([entry["text"] for entry in events if entry["type"] == "delta"], ["OK"])

    def test_approval_scopes_use_option_kind_without_persistent_grants(self):
        s, f = self.make()
        self.handshake(s, f)

        def ask(rid, command):
            f.say({"id": rid, "method": "session/request_permission", "params": {
                "sessionId": "agy1", "toolCall": {"kind": "execute", "rawInput": {"command": command}},
                "options": [{"kind": "allow_always", "optionId": "permanent"},
                            {"kind": "reject_once", "optionId": "stop"},
                            {"kind": "allow_once", "optionId": "go"}]}})

        self.approvals(s, ask, lambda rid, allowed: self.assertEqual(
            f.reply(rid)["outcome"], {"outcome": "selected", "optionId": "go" if allowed else "stop"}))

    def test_turn_fallback_uses_event_field_and_sandbox(self):
        s, f = self.make()
        f.respond(f.request("initialize"), error={"message": "unsupported"})
        self.assertEqual(self.event(s, "ready")["protocol"], "turn")
        self.assertTrue(s.send("first"))
        turn = self.process(2)
        self.assertIn("--sandbox", turn.argv)
        self.assertNotIn("-p", turn.argv)
        self.assertEqual(turn.wait_for(lambda frame: frame.get("event") == "user")[0]["message"],
                         {"content": "first"})
        turn.say({"event": "init", "conversation_id": "turn-agy", "init": {}})
        turn.say({"event": "step_update", "step_update": {"text_delta": "OK"}})
        turn.say({"event": "result", "result": {"status": "SUCCESS", "response": "OK"}})
        self.assertEqual(self.event(s, "assistant")["blocks"][0]["text"], "OK")
        self.assertEqual(self.event(s, "result")["subtype"], "completed")
        s.send("two")
        turn.wait_for(lambda frame: frame.get("message", {}).get("content") == "two")
        self.assertTrue(s.send("three", mode="interrupt"))
        restarted = self.process(3)
        self.assertIn("turn-agy", restarted.argv)

    def test_full_flag(self):
        s, f = self.make("full")
        self.assertIn("--dangerously-skip-permissions", f.argv)
        self.handshake(s, f)
