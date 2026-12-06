import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import orch
from harness import AgySession, ClaudeSession, CodexSession, DshSession, make_session
from harness.base import Session
from harness.pool import SessionPool
from test_v07_harness_codex import HarnessCase


class TestDriverModels(HarnessCase, unittest.TestCase):
    def test_factory_passes_model_by_executable(self):
        for cli, driver in (("claude", ClaudeSession), ("codex", CodexSession),
                            ("agy", AgySession), ("dsh", DshSession)):
            with self.subTest(cli=cli):
                cfg = {"cmd": [f"C:\\Tools\\{cli}.cmd"]}
                session = make_session("p", "member", ".", "ask", cfg, model="vendor/model")
                self.assertIsInstance(session, driver)
                self.assertEqual(session.model, "vendor/model")
                self.assertIsNone(make_session("p", "member", ".", "ask", cfg).model)

    def test_claude_model_and_resume_argv(self):
        self.driver = ClaudeSession
        base = ["claude", "--output-format", "stream-json", "--verbose", "--input-format", "stream-json",
                "--permission-prompt-tool", "stdio", "--include-partial-messages"]
        for model in (None, "haiku"):
            with self.subTest(model=model):
                session, fake = self.make(model=model)
                configured = ["--model", model] if model else []
                self.assertEqual(fake.argv, base + configured)
                fake.say({"type": "system", "subtype": "init", "session_id": "old",
                          "model": "claude-haiku-version"})
                self.event(session, "init")
                self.assertEqual(session.current_model, "claude-haiku-version")
                session.stop()
                self.assertIsNone(session.current_model)
                session.start(resume=True)
                self.assertEqual(self.process(2).argv, base + configured + ["--resume", "old"])

    def test_codex_model_and_catalog(self):
        for model in (None, "new-model"):
            with self.subTest(model=model):
                class ConfiguredCodex(CodexSession):
                    def __init__(self, *args, **kwargs):
                        super().__init__(*args, **kwargs)
                        self.configured_args = ("exec", "-m", "configured", "-c", 'model_provider="openai"')

                self.driver = ConfiguredCodex
                session, fake = self.make(model=model)
                self.assertEqual(fake.argv, ["codex", "-c", f'model="{model or "configured"}"',
                                             "-c", 'model_provider="openai"', "app-server", "--stdio"])
                fake.respond(fake.request("initialize"))
                thread = fake.request("thread/start")
                params = {"cwd": self.root, "sandbox": "workspace-write", "approvalPolicy": "untrusted",
                          "approvalsReviewer": "user", "ephemeral": False}
                if model:
                    params["model"] = model
                self.assertEqual(thread["params"], params)
                fake.respond(fake.request("model/list"), {
                    "data": [{"id": "picker-key", "model": "one", "displayName": "One"}], "nextCursor": "page2",
                })
                second = fake.request("model/list", 2)
                self.assertEqual(second["params"], {"cursor": "page2"})
                fake.respond(second, {"data": [{"id": "next-key", "model": "two", "displayName": "Two"}]})
                fake.respond(thread, {"thread": {"id": "old"}, "model": "actual"})
                self.event(session, "ready")
                self.assertEqual(session.current_model, "actual")
                self.assertEqual(session.available_models, [{"id": "one", "label": "One"},
                                                            {"id": "two", "label": "Two"}])
                session.stop()
                session.start(resume=True)
                resumed = self.process(2)
                resumed.respond(resumed.request("initialize"))
                resume = resumed.request("thread/resume")["params"]
                self.assertEqual(resume["threadId"], "old")
                self.assertEqual(resume.get("model"), model)

    def test_agy_model_uses_acp_and_reports_catalog(self):
        self.driver = AgySession
        for model, method in ((None, None), ("gemini-new", "session/set_model"),
                              ("gemini-config", "session/set_config_option")):
            with self.subTest(model=model):
                session, fake = self.make(model=model)
                self.assertEqual(fake.argv, ["agy", "acp"])
                fake.respond(fake.request("initialize"), {"protocolVersion": 1})
                fake.respond(fake.request("session/new"), {
                    "sessionId": "agy1",
                    "models": {"currentModelId": "gemini-old", "availableModels": [
                        {"modelId": "gemini-new", "name": "Gemini New"},
                    ]},
                    "configOptions": [{"category": "model", "id": "model"}],
                })
                if model:
                    select = fake.request("session/set_model")
                    self.assertEqual(select["params"], {"sessionId": "agy1", "modelId": model})
                    if method == "session/set_config_option":
                        fake.respond(select, error={"code": -32601, "message": "Method not found"})
                        select = fake.request(method)
                        self.assertEqual(select["params"], {"sessionId": "agy1", "configId": "model",
                                                            "value": model})
                    fake.respond(select)
                self.event(session, "ready")
                self.assertEqual(session.current_model, model or "gemini-old")
                self.assertEqual(session.available_models, [{"id": "gemini-new", "label": "Gemini New"}])
                if model is None:
                    self.assertFalse(any(m.get("method", "").startswith("session/set") for m in fake.received))

    def test_agy_switch_falls_back_to_cli_model_flag(self):
        self.driver = AgySession
        session, fake = self.make(model="chosen")
        fake.respond(fake.request("initialize"), {"protocolVersion": 1})
        fake.respond(fake.request("session/new"), {"sessionId": "first"})
        fake.respond(fake.request("session/set_model"), error={"code": -32601})
        restarted = self.process(2)
        self.assertEqual(restarted.argv, ["agy", "--model", "chosen", "acp"])
        restarted.respond(restarted.request("initialize"), {"protocolVersion": 1})
        restarted.respond(restarted.request("session/new"), {
            "sessionId": "second", "models": {"currentModelId": "chosen"},
        })
        self.assertEqual(self.event(session, "init")["model"], "chosen")

    def test_agy_rejected_model_exits_without_recording_init(self):
        self.driver = AgySession
        session, fake = self.make(model="invalid-model")
        fake.respond(fake.request("initialize"), {"protocolVersion": 1})
        fake.respond(fake.request("session/new"), {"sessionId": "agy1"})
        fake.respond(fake.request("session/set_model"), error={"code": -32602, "message": "Unknown model"})
        self.event(session, "exit")
        self.assertEqual(session.state(), "exited")
        self.assertIsNone(session.current_model)

    def test_dsh_model_in_sdk_and_headless_patch(self):
        self.driver = DshSession
        for model in (None, "custom/deepseek"):
            with self.subTest(model=model):
                session, fake = self.make(model=model)
                self.assertEqual(fake.argv, ["dsh", "--profile", "sdk"])
                init = fake.request("initialize")
                self.assertEqual(init["params"], {
                    "cwd": self.root, "provider": "deepseek-account", "model": model or "deepseek-flash",
                    "reasoningEffort": "low", "approvalRequests": True, "capabilities": {"userQuestions": True},
                })
                fake.respond(init, error={"message": "SDK unavailable"})
                self.assertEqual(self.event(session, "ready")["protocol"], "turn")
                self.assertTrue(session.send("OK"))
                turn = self.process(2)
                expected = ["dsh", "--profile", "headless", "--patch",
                            str(orch.resource_path("dsh-headless.patch.yml"))]
                if model:
                    overlay = Path(turn.argv[6])
                    expected += ["--patch", str(overlay)]
                    self.assertEqual(overlay.read_text(encoding="utf-8"),
                                     f'- id: agent-default-model\n  config:\n    model: "{model}"\n')
                self.assertEqual(turn.argv, expected + [
                    "--json", "--permission-mode", "workspace-write", "--approval-policy", "ask", "-",
                ])
                turn.say({"type": "session", "sessionId": "headless"})
                turn.say({"type": "final", "sessionId": "headless", "reason": {"kind": "completed"}})
                turn.finish()
                self.event(session, "result")
                if model:
                    self.assertFalse(overlay.exists())


class ModelSession(Session):
    executable = "fake"

    def _start_stream(self):
        self.started_with_resume = self._resume
        report = self.model or "cli-default"
        if report == "unavailable":
            self._startup_failed("model unavailable")
            return
        self._init_event(self.executable, "conversation", model=report)
        self._mark_ready()

    def _send_prompt(self, text):
        return True


class TestRuntimeModels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "state.json"
        self.ctx = orch.Ctx(self.root)
        state = SimpleNamespace(app=orch.AppState(self.path), ctx_for=lambda p: self.ctx if p == "p" else None)
        config = {"agents": {"chat": {"cmd": ["claude", "--model", "configured"]},
                             "review": {"cmd": ["claude", "-m", "external"]},
                             "gemini": {"cmd": [r"C:\Tools\agy.exe"]},
                             "unsupported": {"cmd": ["other"]}}}
        settings = patch("orch._dashboard_config", return_value=(config, None))
        settings.start()
        self.addCleanup(settings.stop)
        self.sessions = []

        def factory(project, agent, root, permission, cfg, model=None):
            session = ModelSession(project, root, permission=permission, model=model)
            session.agent = agent
            self.sessions.append(session)
            return session

        self.harness = orch._RuntimeHarness(state, SessionPool, factory)
        self.addCleanup(self.harness.pool.stop_all)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_persist_override_default_clear_and_validate(self):
        h = self.harness
        self.assertEqual(h.set_default_model("claude", " sonnet "), {"ok": True})
        self.assertEqual(h.set_model("p", "chat", " a.b_1:x/@- "), {
            "ok": True, "restarted": False, "selected": "a.b_1:x/@-",
        })
        self.assertEqual(self.saved()["harness_default_models"], {"claude": "sonnet"})
        self.assertEqual(self.saved()["harness_model"], {"p": {"chat": "a.b_1:x/@-"}})
        self.assertEqual(h.models("p", "chat")["override"], "a.b_1:x/@-")
        self.assertEqual(h.set_model("p", "chat", None)["selected"], "sonnet")
        self.assertNotIn("chat", self.saved()["harness_model"]["p"])
        self.assertEqual(h.set_default_model("claude", None), {"ok": True})
        self.assertNotIn("claude", self.saved()["harness_default_models"])
        self.assertIsNone(h.models("p", "chat")["selected"])
        self.assertEqual(self.sessions, [])
        for invalid in ("", "   ", "a" * 201, "a b", "日本語", "x;bad", 7, True, []):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "^bad_params:"):
                    h.set_model("p", "chat", invalid)
                with self.assertRaisesRegex(ValueError, "^bad_params:"):
                    h.set_default_model("claude", invalid)
        with self.assertRaisesRegex(ValueError, "^bad_params:"):
            h.set_default_model("gemini", "opus")

    def test_custom_recents_and_options_order_dedupe(self):
        h = self.harness
        h._remember_model_info("p", "chat", "claude", available_models=[
            {"id": "opus", "label": "Opus from CLI"},
            {"id": "from-cli", "label": "From CLI"},
            {"id": "opus", "label": "Duplicate"},
        ])
        for model in ("sonnet", "opus", "configured", "from-cli", "m0", "m1", "m2", "m3", "m4", "m5", "m2"):
            h.set_model("p", "chat", model)
        self.assertEqual(self.saved()["harness_recent_models"], {"claude": ["m2", "m5", "m4", "m3", "m1"]})
        self.assertEqual(h.models("p", "chat"), {
            "cli": "claude", "current": None, "selected": "m2", "default": None,
            "override": "m2", "previous": None, "options": [
                {"id": "opus", "label": "Opus from CLI", "source": "cli"},
                {"id": "from-cli", "label": "From CLI", "source": "cli"},
                {"id": "configured", "label": "configured", "source": "config"},
                {"id": "sonnet", "label": "sonnet", "source": "builtin"},
                {"id": "haiku", "label": "haiku", "source": "builtin"},
                *({"id": model, "label": model, "source": "recent"} for model in ("m2", "m5", "m4", "m3", "m1")),
            ],
        })
        self.assertEqual(self.sessions, [])

    def test_sleeping_defers_change_and_live_session_restarts(self):
        h = self.harness
        self.assertEqual(h.start("p", "chat", False), {"state": "ready"})
        first = self.sessions[0]
        self.assertEqual(h.pool.sweep(now=first.last_activity_at + 1900), ["chat"])
        self.assertEqual(first.state(), "sleeping")
        self.assertFalse(h.set_model("p", "chat", "opus")["restarted"])
        self.assertEqual(len(self.sessions), 1)
        self.assertIsNone(h.models("p", "chat")["current"])
        self.assertTrue(h.send("p", "chat", "OK", "send")["ok"])
        self.assertEqual(h.pool.model("p", "chat"), "opus")
        self.assertTrue(self.sessions[1].started_with_resume)
        self.assertTrue(h.set_model("p", "chat", "haiku")["restarted"])
        self.assertEqual((len(self.sessions), self.sessions[-1].model), (3, "haiku"))
        self.assertTrue(self.sessions[-1].started_with_resume)
        self.assertEqual(self.sessions[1].state(), "exited")
        # 只有一轮正常结束才算「上次成功的模型」；init 之后回合报错的不算
        self.assertIsNone(h.models("p", "chat")["previous"])
        self.sessions[-1]._busy = True
        self.sessions[-1]._complete_turn({"type": "result", "subtype": "success", "is_error": False})
        self.assertFalse(h.set_model("p", "chat", "unavailable")["restarted"])
        self.assertEqual(self.sessions[-1].state(), "exited")
        self.assertEqual(h.models("p", "chat")["previous"], "haiku")
        self.assertEqual(self.saved()["harness_last_model"], {"p": {"chat": "haiku"}})

    def test_defaults_leave_live_session_until_future_start_and_list_has_model_fields(self):
        h = self.harness
        h.start("p", "chat", False)
        h.set_default_model("claude", "sonnet")
        rows = {row["agent"]: row for row in h.list("p")}
        keys = ("model", "selected", "default", "cli")
        self.assertEqual(tuple(rows["chat"][key] for key in keys), ("cli-default", "sonnet", "sonnet", "claude"))
        self.assertEqual(tuple(rows["review"][key] for key in keys), (None, "sonnet", "sonnet", "claude"))
        self.assertEqual(tuple(rows["gemini"][key] for key in keys), (None, None, None, "agy"))
        self.assertNotIn("unsupported", rows)
        self.assertEqual(len(self.sessions), 1)
        h.stop("p", "chat")
        h.start("p", "chat", True)
        self.assertEqual(h.models("p", "chat")["current"], "sonnet")
        h.set_default_model("claude", "opus")
        h.set_permission("p", "chat", "full")
        self.assertEqual((self.sessions[-1].permission, self.sessions[-1].model), ("full", "opus"))
