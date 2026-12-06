"""0.7 角色接口（规范 §8）：GET/POST /api/roles、/api/runs 带 roles、分道跟随角色。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import tomllib
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import orch  # noqa: E402

TOML = """# 用户写的注释，必须原样保留
[settings]
commander = "claude"

[settings.lanes]
complex = ["claude-review", "@commander"]

[roles]
commander = "claude"
deputy = "gemini"
primary = "codex"
fallback = "deepseek"
reviewer = "claude-review"

[agents.claude]
label = "Claude"
cmd = ["claude"]

[agents.gemini]
label = "Gemini"
cmd = ["agy"]

[agents.codex]
label = "ChatGPT (Codex)"
cmd = ["codex"]

[agents.deepseek]
label = "DeepSeek"
cmd = ["dsh"]

[agents.claude-review]
label = "Claude Review"
cmd = ["claude", "-p"]
"""


def temp_dir() -> Path:
    """DSH 沙箱里 tempfile.mkdtemp 建出的 0700 目录读不了，退回工作区里的临时目录。"""
    try:
        path = Path(tempfile.mkdtemp(prefix="orch-roles-"))
        (path / "probe").mkdir()
        (path / "probe").rmdir()
        return path
    except (PermissionError, OSError):
        path = ROOT / ".tmp-test" / f"roles-{uuid.uuid4().hex[:8]}"
        path.mkdir(parents=True)
        return path


class ServerBase(unittest.TestCase):
    toml = TOML

    def setUp(self):
        self.base = temp_dir()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.env = mock.patch.dict(os.environ, {"ORCH_APP_DIR": str(self.base / "app"),
                                                "ORCH_NO_DASHBOARD": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.project = self.base / "project"
        self.project.mkdir()
        self.config = self.project / "agents.toml"
        self.config.write_text(self.toml, encoding="utf-8")
        self.state = orch.DashboardState(orch.Ctx(self.project), mode="web")
        self.state.app.touch_project(self.project)
        self.pid = orch.project_id(self.project)
        self.srv, self.port = orch.start_server(self.state, 0, strict=True)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def get(self, path: str):
        try:
            with urllib.request.urlopen(self.url + path, timeout=5) as r:
                body = r.read()
                return r.status, (json.loads(body) if "json" in r.headers.get("Content-Type", "") else body)
        except urllib.error.HTTPError as e:
            body = e.read()
            return e.code, (json.loads(body) if body else None)

    def post(self, path: str, body, header=True):
        headers = {"Content-Type": "application/json"}
        if header:
            headers["X-Orch"] = "1"
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode("utf-8"),
                                     method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            body = e.read()
            return e.code, (json.loads(body) if body else None)

    def cfg(self) -> dict:
        return tomllib.loads(self.config.read_text(encoding="utf-8"))


class RolesGetTest(ServerBase):
    def test_get_roles(self):
        code, data = self.get(f"/api/roles?project={self.pid}")
        self.assertEqual(code, 200)
        self.assertEqual(data["roles"], {"commander": "claude", "deputy": "gemini", "primary": "codex",
                                         "fallback": "deepseek", "reviewer": "claude-review"})
        self.assertTrue(data["lanes_follow_roles"])
        names = {item["name"]: item for item in data["agents"]}
        self.assertEqual(set(names), {"claude", "gemini", "codex", "deepseek", "claude-review"})
        self.assertEqual(names["codex"]["label"], "ChatGPT (Codex)")
        for item in names.values():
            self.assertIsInstance(item["installed"], bool)

    def test_get_roles_unknown_project(self):
        code, _ = self.get("/api/roles?project=0000000000")
        self.assertEqual(code, 404)

    def test_get_roles_bad_config(self):
        self.config.write_text("[agents.claude\ncmd = [", encoding="utf-8")
        code, data = self.get(f"/api/roles?project={self.pid}")
        self.assertEqual(code, 422)
        self.assertEqual(data["error"], "bad_config")

    def test_get_roles_reports_switch_off(self):
        text = self.toml.replace('[settings]\ncommander = "claude"',
                                 '[settings]\ncommander = "claude"\nlanes_follow_roles = false')
        self.config.write_text(text, encoding="utf-8")
        code, data = self.get(f"/api/roles?project={self.pid}")
        self.assertEqual(code, 200)
        self.assertFalse(data["lanes_follow_roles"])


class RolesPostTest(ServerBase):
    def roles(self, **changes):
        base = {"commander": "claude", "deputy": "gemini", "primary": "codex",
                "fallback": "deepseek", "reviewer": "claude-review"}
        base.update(changes)
        return base

    def test_post_requires_header(self):
        code, _ = self.post("/api/roles", {"roles": self.roles()}, header=False)
        self.assertEqual(code, 403)

    def test_post_validates_roles(self):
        code, data = self.post("/api/roles", {"project": self.pid, "roles": self.roles(commander="nobody")})
        self.assertEqual(code, 400)
        self.assertIn("总指挥", data["error"])
        code, data = self.post("/api/roles", {"project": self.pid, "roles": self.roles(primary="")})
        self.assertEqual(code, 400)
        self.assertIn("执行·优先", data["error"])
        code, data = self.post("/api/roles", {"project": self.pid, "roles": ["claude"]})
        self.assertEqual(code, 400)
        self.assertIn("roles", data["error"])
        code, data = self.post("/api/roles", {"project": self.pid, "roles": self.roles(), "sync_lanes": "yes"})
        self.assertEqual(code, 400)
        self.assertIn("sync_lanes", data["error"])

    def test_post_saves_and_syncs(self):
        custom = self.project / "CLAUDE.md"
        custom.write_text("我手写的开头\n\n<!-- orch:start -->\n旧内容\n<!-- orch:end -->\n\n我手写的结尾\n",
                          encoding="utf-8")
        roles = self.roles(commander="codex", deputy="", primary="deepseek", fallback="codex")
        code, data = self.post("/api/roles", {"project": self.pid, "roles": roles, "sync_lanes": True})
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertIn("AGENTS.md", data["files"])
        self.assertIn("CLAUDE.md", data["files"])

        saved = self.cfg()
        self.assertEqual(saved["roles"]["commander"], "codex")
        self.assertEqual(saved["roles"]["deputy"], "")
        self.assertEqual(saved["settings"]["lanes"]["simple"], ["deepseek", "codex"])
        self.assertEqual(saved["settings"]["lanes"]["research"], ["deepseek", "codex"])
        self.assertTrue(self.config.read_text(encoding="utf-8").startswith("# 用户写的注释，必须原样保留"))

        agents = (self.project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("ChatGPT (Codex)", agents)
        self.assertIn("总指挥", agents)
        self.assertIn("<!-- orch:start -->", agents)
        text = custom.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("我手写的开头"))
        self.assertTrue(text.endswith("我手写的结尾\n"))
        self.assertNotIn("旧内容", text)

    def test_post_without_sync_keeps_lanes(self):
        roles = self.roles(commander="codex")
        code, data = self.post("/api/roles", {"project": self.pid, "roles": roles, "sync_lanes": False})
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(self.cfg()["settings"]["lanes"]["complex"], ["claude-review", "@commander"])

    def test_runs_returns_roles_and_follows_commander(self):
        code, _ = self.post("/api/roles", {"project": self.pid,
                                          "roles": self.roles(commander="codex", deputy="", primary="deepseek"),
                                          "sync_lanes": True})
        self.assertEqual(code, 200)
        code, data = self.get(f"/api/runs?project={self.pid}")
        self.assertEqual(code, 200)
        self.assertEqual(data["roles"]["commander"], "codex")
        self.assertEqual(data["workflow"]["commander"], "codex")
        self.assertEqual(data["workflow"]["roles"]["dispatch"], "deepseek")
        nodes = {node["key"]: node for node in data["workflow"]["nodes"]}
        self.assertEqual(nodes["codex"]["role"], "总指挥")
        self.assertEqual(nodes["claude"]["role"], "成员")


class LanesFollowRolesTest(unittest.TestCase):
    def cfg(self, **changes):
        base = {"roles": {"commander": "claude", "deputy": "gemini", "primary": "codex",
                          "fallback": "deepseek", "reviewer": "claude-review"},
                "settings": {"lanes": {"complex": ["claude-review", "@commander"]}}}
        base.update(changes)
        return base

    def test_handwritten_lane_wins(self):
        lanes = orch.effective_lanes(self.cfg())
        self.assertEqual(lanes["complex"], ["claude-review", "@commander"])
        self.assertEqual(lanes["simple"], ["codex", "deepseek"])
        self.assertEqual(lanes["research"], ["codex", "gemini+deepseek"])

    def test_roles_change_lanes(self):
        cfg = self.cfg()
        cfg["roles"] = dict(cfg["roles"], primary="deepseek", fallback="codex", deputy="")
        lanes = orch.effective_lanes(cfg)
        self.assertEqual(lanes["simple"], ["deepseek", "codex"])
        self.assertEqual(lanes["research"], ["deepseek", "codex"])

    def test_switch_off(self):
        cfg = self.cfg()
        cfg["settings"]["lanes_follow_roles"] = False
        lanes = orch.effective_lanes(cfg)
        self.assertEqual(lanes, {"complex": ["claude-review", "@commander"]})

    def test_no_roles_keeps_handwritten_only(self):
        cfg = {"settings": {"lanes": {"simple": ["codex"]}}}
        self.assertEqual(orch.effective_lanes(cfg), {"simple": ["codex"]})


if __name__ == "__main__":
    unittest.main()
