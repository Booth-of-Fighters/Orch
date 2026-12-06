"""看板设置接口的验收测试（python -m unittest tests.test_settings_api -v）。

旧指挥席（内置终端 / 聊天）已移除，console_width、console_resume 这些设置
不再对外暴露；读到旧 state.json 里的同名键时直接忽略，不报错。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import orch  # noqa: E402


class ServerBase(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"ORCH_APP_DIR": str(self.base / "app"), "ORCH_NO_DASHBOARD": "1"})
        self.env.start()
        p = self.base / "p"
        p.mkdir()
        (p / "agents.toml").write_text('[agents.x]\ncmd = ["x"]\n', encoding="utf-8")
        self.state = orch.DashboardState(orch.Ctx(p))
        self.srv, self.port = orch.start_server(self.state, 0, strict=True)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.env.stop()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.url + path, timeout=5) as r:
                body = r.read()
                return r.status, (json.loads(body) if "json" in r.headers.get("Content-Type", "") else body)
        except urllib.error.HTTPError as e:
            return e.code, None

    def post(self, path, body, header=True):
        h = {"Content-Type": "application/json"}
        if header:
            h["X-Orch"] = "1"
        r = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), method="POST", headers=h)
        try:
            with urllib.request.urlopen(r, timeout=5) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, None


class SettingsTest(ServerBase):
    def test_defaults(self):
        code, j = self.get("/api/settings")
        self.assertEqual(code, 200)
        self.assertEqual(j["restore_last_project"], True)
        self.assertEqual(j["launch_claude"], "harness")
        self.assertEqual(j["autostart_tray"], False)
        self.assertIn("close_behavior", j)
        # 旧指挥席专用设置不再暴露
        self.assertNotIn("console_resume", j)
        self.assertNotIn("console_width", j)

    def test_save_validates_and_calls_hook(self):
        calls = []
        self.state.hooks["settings_changed"] = lambda s: calls.append(dict(s))
        self.assertEqual(self.post("/api/settings", {"launch_claude": "manual"}, header=False)[0], 403)
        self.assertEqual(self.post("/api/settings", {"launch_claude": "rm -rf"})[0], 400)
        self.assertEqual(self.post("/api/settings", {"console_resume": True})[0], 400)
        self.assertEqual(self.post("/api/settings", {"unknown_key": 1})[0], 400)
        code, j = self.post("/api/settings", {"launch_claude": "external", "autostart_tray": True})
        self.assertEqual(code, 200)
        self.assertEqual(self.get("/api/settings")[1]["launch_claude"], "external")
        self.assertTrue(calls and calls[-1]["autostart_tray"] is True)


class LegacyStateKeysTest(unittest.TestCase):
    def test_old_keys_are_ignored(self):
        base = Path(tempfile.mkdtemp())
        appdir = base / "app"
        appdir.mkdir()
        (appdir / "state.json").write_text(json.dumps({
            "console_width": 420, "console_resume": True, "theme": "lumen", "version": 1,
        }), encoding="utf-8")
        with mock.patch.dict(os.environ, {"ORCH_APP_DIR": str(appdir)}):
            settings = orch.AppState().settings()
        self.assertEqual(settings["theme"], "lumen")          # 还认识的键照常读
        self.assertNotIn("console_width", settings)           # 旧键静默忽略
        self.assertNotIn("console_resume", settings)


if __name__ == "__main__":
    unittest.main()
