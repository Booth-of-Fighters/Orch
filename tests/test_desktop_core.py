"""桌面版后端接口的验收测试（python -m unittest tests.test_desktop_core -v）。

规范：plans/2026-12-06-v07-spec.md §7。只用标准库，不需要浏览器或 Electron。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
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

TOML = """\
[settings]
default_dispatch_to = "deepseek"

[agents.deepseek]
label = "DeepSeek"
cmd = ["{py}"]

[agents.ghost]
label = "Ghost"
cmd = ["definitely-not-a-real-command-xyz"]
""".replace("{py}", sys.executable.replace("\\", "/"))


def make_project(base: Path, name: str, toml: str | None = TOML) -> Path:
    d = base / name
    d.mkdir(parents=True)
    if toml is not None:
        (d / "agents.toml").write_text(toml, encoding="utf-8")
    return d


class TempAppDir(unittest.TestCase):
    """每个测试一个独立的 app 目录，不碰真的 %LOCALAPPDATA%/orch。"""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"ORCH_APP_DIR": str(self.base / "app")})
        self.env.start()

    def tearDown(self):
        self.env.stop()


# ───────────────────────── 纯函数 ─────────────────────────

class SelfArgvTest(unittest.TestCase):
    def test_source(self):
        argv = orch.self_argv("_worker", "x", frozen=False, exe="C:/Py/python.exe", script="C:/p/orch.py")
        self.assertEqual(argv, ["C:/Py/python.exe", "C:/p/orch.py", "_worker", "x"])

    def test_frozen_cli(self):
        argv = orch.self_argv("--root", "R", "_worker", "x", frozen=True, exe=r"C:\Orch\orch.exe", script="ignored")
        self.assertEqual(argv, [r"C:\Orch\orch.exe", "--root", "R", "_worker", "x"])
        self.assertNotIn("ignored", argv)

    def test_frozen_desktop_uses_sibling_cli(self):
        argv = orch.self_argv("dashboard", frozen=True, exe=r"C:\Orch\orch-desk.exe", script="ignored")
        self.assertEqual(Path(argv[0]), Path(r"C:\Orch\orch.exe"))
        self.assertEqual(argv[1:], ["dashboard"])

    def test_spawn_bg_uses_self_argv(self):
        ctx = orch.Ctx(make_project(Path(tempfile.mkdtemp()), "p"))
        with mock.patch.object(orch, "self_argv", return_value=["X"]) as sa, \
                mock.patch.object(orch.subprocess, "Popen") as po:
            orch.spawn_bg(ctx, "rid-1")
        self.assertIn("_worker", sa.call_args.args)
        self.assertIn("rid-1", sa.call_args.args)
        self.assertEqual(po.call_args.args[0], ["X"])


class AppStateTest(TempAppDir):
    def test_app_dir_env(self):
        self.assertEqual(orch.app_dir(), self.base / "app")
        self.assertTrue(orch.app_dir().is_dir())

    def test_project_id_stable(self):
        p = make_project(self.base, "Proj")
        self.assertEqual(orch.project_id(p), orch.project_id(str(p) + os.sep))
        self.assertEqual(len(orch.project_id(p)), 10)
        if os.name == "nt":
            self.assertEqual(orch.project_id(str(p).upper()), orch.project_id(str(p).lower()))

    def test_roundtrip_and_order(self):
        a, b = make_project(self.base, "a"), make_project(self.base, "b")
        st = orch.AppState()
        st.touch_project(a)
        st.touch_project(b)
        st.save()
        st2 = orch.AppState()
        names = [x["name"] for x in st2.recent()]
        self.assertEqual(names, ["b", "a"])
        item = st2.recent()[0]
        for k in ("id", "name", "path", "valid", "pinned", "last_opened"):
            self.assertIn(k, item)
        self.assertTrue(item["valid"])

    def test_limit_keeps_pinned(self):
        st = orch.AppState()
        first = make_project(self.base, "keep")
        st.touch_project(first)
        st.data["recent_projects"][0]["pinned"] = True
        for i in range(12):
            st.touch_project(make_project(self.base, f"p{i}"))
        rec = st.recent()
        self.assertLessEqual(len(rec), 10)
        self.assertEqual(rec[0]["name"], "keep")

    def test_remove_and_invalid(self):
        a = make_project(self.base, "a")
        gone = make_project(self.base, "gone")
        st = orch.AppState()
        st.touch_project(a)
        st.touch_project(gone)
        (gone / "agents.toml").unlink()
        self.assertFalse([x for x in st.recent() if x["name"] == "gone"][0]["valid"])
        self.assertTrue(st.remove_project(orch.project_id(gone)))
        self.assertEqual([x["name"] for x in st.recent()], ["a"])

    def test_corrupt_file_is_empty(self):
        (self.base / "app").mkdir(parents=True, exist_ok=True)
        (self.base / "app" / "state.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(orch.AppState().recent(), [])


class PortTest(unittest.TestCase):
    def test_find_free_port_skips_busy(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        busy = s.getsockname()[1]
        try:
            port = orch.find_free_port(busy, span=5)
            self.assertNotEqual(port, busy)
            self.assertGreater(port, busy)
        finally:
            s.close()

    def test_probe_non_orch(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        try:
            self.assertIsNone(orch.probe_orch(s.getsockname()[1], timeout=0.3))
        finally:
            s.close()


class DoctorAndInitTest(TempAppDir):
    def test_doctor_report(self):
        ctx = orch.Ctx(make_project(self.base, "p"))
        rep = orch.doctor_report(ctx)
        self.assertFalse(rep["ok"])
        by = {a["name"]: a for a in rep["agents"]}
        self.assertTrue(by["deepseek"]["ok"])
        self.assertFalse(by["ghost"]["ok"])
        self.assertEqual(by["ghost"]["missing"], "definitely-not-a-real-command-xyz")
        self.assertIn("git", rep)

    def test_init_project(self):
        d = make_project(self.base, "fresh", toml=None)
        made = orch.init_project(d)
        self.assertIn("agents.toml", made)
        self.assertTrue((d / "agents.toml").exists())
        self.assertTrue((d / "tasks" / "_TEMPLATE.md").exists())
        self.assertEqual(orch.init_project(d), [])  # 第二次什么都不用做


# ───────────────────────── HTTP ─────────────────────────

class ServerTest(TempAppDir):
    def setUp(self):
        super().setUp()
        self.a = make_project(self.base, "projA")
        self.b = make_project(self.base, "projB")
        self.empty = make_project(self.base, "projEmpty", toml=None)
        self.state = orch.DashboardState(orch.Ctx(self.a), mode="web")
        self.state.app.touch_project(self.a)
        self.srv, self.port = orch.start_server(self.state, 0, strict=True)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, method, path, body=None, headers=None):
        h = {"X-Orch": "1"} if method == "POST" else {}
        h.update(headers or {})
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        if body is not None:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base_url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw.decode("utf-8", "replace")

    def test_runtime(self):
        code, j = self.req("GET", "/api/runtime")
        self.assertEqual(code, 200)
        self.assertEqual(j["app"], "orch")
        self.assertEqual(j["mode"], "web")
        self.assertEqual(j["port"], self.port)
        self.assertEqual(j["version"], orch.APP_VERSION)
        self.assertEqual(j["active_project"]["name"], "projA")
        self.assertEqual(j["active_project"]["id"], orch.project_id(self.a))
        self.assertIsNotNone(orch.probe_orch(self.port))

    def test_switch_and_lock(self):
        id_a = orch.project_id(self.a)
        self.assertEqual(self.req("GET", "/api/runs")[1]["project"], "projA")
        code, j = self.req("POST", "/api/projects/switch", {"path": str(self.b)})
        self.assertEqual(code, 200)
        self.assertTrue(j["ok"])
        runs = self.req("GET", "/api/runs")[1]
        self.assertEqual(runs["project"], "projB")
        self.assertEqual(runs["project_id"], orch.project_id(self.b))
        # 浏览器锁定在 A
        self.assertEqual(self.req("GET", f"/api/runs?project={id_a}")[1]["project"], "projA")
        names = [x["name"] for x in self.req("GET", "/api/projects")[1]["items"]]
        self.assertEqual(set(names), {"projA", "projB"})

    def test_unknown_project_404(self):
        self.assertEqual(self.req("GET", "/api/runs?project=0000000000")[0], 404)

    def test_needs_init_then_init(self):
        code, j = self.req("POST", "/api/projects/switch", {"path": str(self.empty)})
        self.assertEqual(code, 200)
        self.assertFalse(j["ok"])
        self.assertTrue(j["needs_init"])
        code, j = self.req("POST", "/api/projects/switch", {"path": str(self.base / "nope")})
        self.assertEqual(j.get("error"), "not_found")
        code, j = self.req("POST", "/api/projects/init", {"path": str(self.empty)})
        self.assertTrue(j["ok"])
        self.assertIn("agents.toml", j["created"])
        self.assertEqual(self.req("GET", "/api/runs")[1]["project"], "projEmpty")

    def test_remove_and_pin(self):
        self.req("POST", "/api/projects/switch", {"path": str(self.b)})
        id_b = orch.project_id(self.b)
        self.assertTrue(self.req("POST", "/api/projects/pin", {"id": id_b, "pinned": True})[1]["ok"])
        self.assertEqual(self.req("GET", "/api/projects")[1]["items"][0]["id"], id_b)
        self.assertTrue(self.req("POST", "/api/projects/remove", {"id": orch.project_id(self.a)})[1]["ok"])
        self.assertTrue((self.a / "agents.toml").exists())  # 只删记录
        ids = [x["id"] for x in self.req("GET", "/api/projects")[1]["items"]]
        self.assertNotIn(orch.project_id(self.a), ids)

    def test_post_requires_header(self):
        for path in ("/api/projects/switch", "/api/projects/init", "/api/projects/remove",
                     "/api/projects/pin"):
            r = urllib.request.Request(self.base_url + path, data=b"{}", method="POST",
                                       headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError, msg=path) as cm:
                urllib.request.urlopen(r, timeout=5)
            self.assertEqual(cm.exception.code, 403, path)

    def test_file_confined_per_project(self):
        (self.b / "plans").mkdir()
        (self.b / "plans" / "x.md").write_text("B_PLAN", encoding="utf-8")
        id_b = orch.project_id(self.b)
        self.state.app.touch_project(self.b)
        code, j = self.req("GET", f"/api/file?project={id_b}&path=plans/x.md")
        self.assertEqual((code, j.get("text")), (200, "B_PLAN"))
        self.assertEqual(self.req("GET", "/api/file?path=plans/x.md")[0], 404)  # A 里没有
        self.assertEqual(self.req("GET", f"/api/file?project={id_b}&path=../projA/agents.toml")[0], 403)

    def test_window_api_removed(self):
        # 0.7 起窗口控制走 Electron 主进程，旧 HTTP 接口必须消失。
        self.assertEqual(self.req("POST", "/api/window/focus", {})[0], 404)
        self.assertEqual(self.req("POST", "/api/window/mode", {"pinned": True})[0], 404)
        self.state.mode = "desktop"
        self.assertEqual(self.req("POST", "/api/window/focus", {"run_id": "r1"})[0], 404)
        self.assertEqual(self.req("GET", "/api/runtime")[1]["mode"], "desktop")

    def test_shutdown_desktop_refuses(self):
        self.state.mode = "desktop"
        self.assertEqual(self.req("POST", "/api/shutdown", {})[0], 409)

    def test_shutdown_web_mode(self):
        code, j = self.req("POST", "/api/shutdown", {})
        self.assertEqual((code, j["ok"]), (200, True))
        for _ in range(30):
            if orch.probe_orch(self.port, timeout=0.2) is None:
                break
            threading.Event().wait(0.1)
        self.assertIsNone(orch.probe_orch(self.port, timeout=0.2))
        self.srv.shutdown = lambda: None  # 已经停了，tearDown 不要再等

    def test_web_clients(self):
        self.req("GET", "/api/runs", headers={"X-Orch-Client": "tab-1"})
        self.req("GET", "/api/runs", headers={"X-Orch-Client": "tab-2"})
        self.req("GET", "/api/runs", headers={"X-Orch-Client": "desktop"})
        self.assertEqual(self.req("GET", "/api/runtime")[1]["web_clients"], 2)

    def test_doctor_api(self):
        code, j = self.req("GET", "/api/doctor")
        self.assertEqual(code, 200)
        self.assertIn("ghost", [a["name"] for a in j["agents"]])

    def test_bad_config(self):
        (self.b / "agents.toml").write_text("[settings\nbroken = ", encoding="utf-8")
        self.req("POST", "/api/projects/switch", {"path": str(self.b)})
        code, j = self.req("GET", "/api/runs")
        self.assertEqual(code, 422)
        self.assertEqual(j["error"], "bad_config")
        ap = self.req("GET", "/api/runtime")[1]["active_project"]
        self.assertFalse(ap["valid"])
        self.assertRegex(ap["error"], r"第 \d+ 行")

    def test_root_html_always(self):
        self.state.ctx = None
        r = urllib.request.urlopen(self.base_url + "/", timeout=5)
        self.assertEqual(r.status, 200)
        self.assertEqual(self.req("GET", "/api/runs")[0], 409)
        self.assertIsNone(self.req("GET", "/api/runtime")[1]["active_project"])


class StartServerTest(TempAppDir):
    def test_strict_and_rollover(self):
        st = orch.DashboardState(None)
        s1, p1 = orch.start_server(st, 0, strict=True)
        try:
            with self.assertRaises(OSError):
                orch.start_server(orch.DashboardState(None), p1, strict=True)
            s2, p2 = orch.start_server(orch.DashboardState(None), p1, strict=False)
            self.assertNotEqual(p1, p2)
            s2.server_close()
        finally:
            s1.server_close()

    def test_make_handler_accepts_ctx(self):
        ctx = orch.Ctx(make_project(self.base, "legacy"))
        self.assertTrue(callable(orch.make_handler(ctx)))


class ZeroDepsTest(unittest.TestCase):
    def test_import_without_gui_libs(self):
        code = ("import sys; sys.modules['webview']=None; sys.modules['pystray']=None; "
                "sys.modules['PIL']=None; sys.path.insert(0, r'%s'); import orch; "
                "print(orch.APP_VERSION)") % ROOT
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_version_flag(self):
        r = subprocess.run([sys.executable, str(ROOT / "orch.py"), "--version"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(orch.APP_VERSION if hasattr(orch, "APP_VERSION") else "?", r.stdout)


if __name__ == "__main__":
    unittest.main()
