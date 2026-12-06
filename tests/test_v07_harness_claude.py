import json
from pathlib import Path
import unittest

from test_v07_harness import _responses
from test_v07_harness_codex import HarnessCase
from harness.claude import ClaudeSession


class TestClaudeStreaming(HarnessCase, unittest.TestCase):
    driver = ClaudeSession

    def test_queue_interrupt_and_journal_replay(self):
        s, f = self.make()
        self.event(s, "ready")
        s.send("one")
        f.wait_for(lambda frame: frame.get("type") == "user")
        f.say({"type": "system", "subtype": "init", "session_id": "claude1"})
        f.say({"type": "stream_event", "event": {"type": "content_block_delta",
               "delta": {"type": "text_delta", "text": "OK"}}})
        f.say({"type": "assistant", "message": {"content": [{"type": "text", "text": "OK"}]}})
        self.assertEqual(self.event(s, "delta")["text"], "OK")
        self.assertTrue(self.event(s, "assistant")["streamed"])
        self.assertTrue(s.send("later", mode="queue"))
        self.assertEqual(self.event(s, "queued")["text"], "later")
        self.assertTrue(s.send("replacement", mode="interrupt"))
        f.wait_for(lambda frame: (frame.get("request") or {}).get("subtype") == "interrupt")
        self.assertEqual([frame["message"]["content"] for frame in f.received if frame["type"] == "user"], ["one"])
        f.say({"type": "result", "subtype": "success"})
        f.wait_for(lambda frame: (frame.get("message") or {}).get("content") == "replacement")
        f.say({"type": "result", "subtype": "success"})
        f.wait_for(lambda frame: (frame.get("message") or {}).get("content") == "later")
        s.stop()

        path = Path(self.root) / ".orch" / "harness" / "claude.jsonl"
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        reopened = self.driver("p", self.root, spawn=self.spawn)
        self.addCleanup(reopened.stop, 0.2)
        self.assertEqual(reopened.events_since(0), (events, events[-1]["seq"], False))
        reopened.start(resume=True)
        self.assertEqual(self.process(2).argv[-2:], ["--resume", "claude1"])

    def test_queued_messages_are_merged_into_one_turn(self):
        s, f = self.make()
        self.event(s, "ready")
        s.send("one")
        f.wait_for(lambda frame: frame.get("type") == "user")
        self.assertTrue(s.send("first extra", mode="queue"))
        self.assertTrue(s.send("second extra", mode="queue"))
        f.say({"type": "result", "subtype": "success"})
        f.wait_for(lambda frame: "second extra" in str((frame.get("message") or {}).get("content")))
        sent = [frame["message"]["content"] for frame in f.received if frame["type"] == "user"]
        self.assertEqual(len(sent), 2)
        self.assertIn("1. first extra", sent[1])
        self.assertIn("2. second extra", sent[1])
        s.stop()

    def test_merge_queued_keeps_single_message_unchanged(self):
        from harness.base import merge_queued
        self.assertEqual(merge_queued(["只有一条"]), "只有一条")
        merged = merge_queued(["a", "b", "c"])
        self.assertIn("3 条", merged)
        self.assertTrue(merged.endswith("1. a\n\n2. b\n\n3. c"))

    def test_permissions_three_scopes_and_question_requires_answers(self):
        s, f = self.make()
        self.event(s, "ready")
        self.approvals(s, lambda rid, command: f.ask(rid, "Bash", {"command": command}),
                       lambda rid, allowed: self.assertEqual(
                           _responses(f, rid)[0]["response"]["response"]["behavior"],
                           "allow" if allowed else "deny"))
        f.ask("q", "AskUserQuestion", {"questions": [{"question": "Which?"}]})
        self.assertEqual(self.event(s, "question")["id"], "q")
        self.assertFalse(s.decide("q", "allow_once"))
        self.assertTrue(s.decide("q", "allow_once", answers={"Which?": "A"}))
        question = _responses(f, "q")[0]["response"]["response"]
        self.assertEqual(question["updatedInput"]["answers"], {"Which?": "A"})

    def test_continue_failure_starts_fresh_and_forwards_stderr(self):
        from unittest.mock import patch

        with patch.dict("os.environ", {"HTTPS_PROXY": "127.0.0.1:7890"}):
            s, first = self.make(resume=True)
            self.assertIn("--continue", first.argv)
            self.assertEqual(first.env["HTTPS_PROXY"], "http://127.0.0.1:7890")
            # Withhold the handshake on the first attempt until it exits.
            first.finish(1)
            fresh = self.process(2)
            self.assertNotIn("--continue", fresh.argv)
            fresh.stderr.write("diagnostic from CLI\n")
            fresh.finish(1)
            self.assertIn("diagnostic from CLI", self.event(s, "error")["text"])

    def test_replays_at_most_2000_events_and_continues_sequence(self):
        s, _ = self.make()
        self.event(s, "ready")
        for number in range(2005):
            s._emit({"type": "note", "text": str(number)})
        s.stop()
        reopened = self.driver("p", self.root, spawn=self.spawn)
        events, seq, reset = reopened.events_since(0)
        self.assertTrue(reset)
        self.assertEqual(len(events), 2000)
        self.assertEqual(events[0]["seq"], seq - 1999)
        reopened._emit({"type": "note", "text": "next"})
        self.assertEqual(reopened.events_since(seq)[1], seq + 1)
