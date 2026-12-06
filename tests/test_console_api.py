"""指挥席的后端接口和桌面外壳纯函数（python -m unittest tests.test_console_api -v）。规范：final §2、§3。"""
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
    mode = "web"

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"ORCH_APP_DIR": str(self.base / "app"), "ORCH_NO_DASHBOARD": "1"})
        self.env.start()
        p = self.base / "p"
        p.mkdir()
        (p / "agents.toml").write_text('[agents.x]\ncmd = ["x"]\n', encoding="utf-8")
        self.state = orch.DashboardState(orch.Ctx(p), mode=self.mode)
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
        self.assertEqual(j["console_resume"], True)
        self.assertEqual(j["autostart_tray"], False)
        self.assertEqual(j["console_width"], 420)
        self.assertIn("close_behavior", j)

    def test_save_validates_and_calls_hook(self):
        calls = []
        self.state.hooks["settings_changed"] = lambda s: calls.append(dict(s))
        self.assertEqual(self.post("/api/settings", {"launch_claude": "manual"}, header=False)[0], 403)
        self.assertEqual(self.post("/api/settings", {"launch_claude": "rm -rf"})[0], 400)
        self.assertEqual(self.post("/api/settings", {"console_width": "wide"})[0], 400)
        self.assertEqual(self.post("/api/settings", {"unknown_key": 1})[0], 400)
        code, j = self.post("/api/settings", {"launch_claude": "external", "autostart_tray": True})
        self.assertEqual(code, 200)
        self.assertEqual(self.get("/api/settings")[1]["launch_claude"], "external")
        self.assertTrue(calls and calls[-1]["autostart_tray"] is True)


class ConsoleStateTest(ServerBase):
    def test_web_mode_console_is_null(self):
        self.assertIsNone(self.get("/api/runs")[1]["console"])
        self.assertIsNone(self.get("/api/console/state")[1]["console"])

    def test_desktop_mode_uses_hook(self):
        self.state.mode = "desktop"
        self.state.hooks["console_summary"] = lambda: {"available": True, "sessions": {"abc": {"state": "ready"}}}
        c = self.get("/api/runs")[1]["console"]
        self.assertTrue(c["available"])
        self.assertEqual(c["sessions"]["abc"]["state"], "ready")

    def test_no_http_write_to_terminal(self):
        for path in ("/api/console/input", "/api/console/write", "/api/console/start", "/api/console/resize",
                     "/api/commander/input", "/api/commander/start"):
            code, _ = self.post(path, {"data": "dir\r"})
            self.assertEqual(code, 404, path)

    def test_vendor_whitelist(self):
        code, body = self.get("/assets/vendor/xterm/xterm.js")
        self.assertEqual(code, 200)
        self.assertTrue(len(body) > 1000)
        for bad in ("/assets/vendor/xterm/LICENSE-xterm.txt", "/assets/vendor/xterm/../../../orch.py",
                    "/assets/vendor/other.js"):
            self.assertEqual(self.get(bad)[0], 404, bad)


class DesktopPureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desktop
        cls.d = desktop

    def test_autostart_command(self):
        cmd = self.d.autostart_command(r"C:\Users\x\AppData\Local\Programs\Orch\orch-desk.exe")
        self.assertEqual(cmd, '"C:\\Users\\x\\AppData\\Local\\Programs\\Orch\\orch-desk.exe" --tray')

    def test_tray_state_awaiting(self):
        wf = {"stage": "idle", "active_count": 0}
        console = {"available": True, "sessions": {"a": {"state": "awaiting_approval", "root": "D:/proj"}}}
        self.assertEqual(self.d.tray_state(wf, console), "decision")
        self.assertIn("Claude 等你确认操作", self.d.tray_detail(wf, console))
        self.assertEqual(self.d.tray_state(wf), "idle")   # 不传 console 时行为不变


if __name__ == "__main__":
    unittest.main()
