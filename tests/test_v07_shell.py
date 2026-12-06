"""0.7 Electron 外壳和运行时控制协议（规范 §1 §3 §4 §5.5）。"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ELECTRON = ROOT / "electron"


def _read(name: str) -> str:
    return (ELECTRON / name).read_text(encoding="utf-8")


class TestElectronFiles(unittest.TestCase):
    def test_files_exist(self):
        for name in ("package.json", "main.js", "preload.cjs", "runtime.js", "tray.js"):
            self.assertTrue((ELECTRON / name).is_file(), name)

    def test_package(self):
        pkg = json.loads(_read("package.json"))
        self.assertEqual(pkg["main"], "main.js")
        self.assertIn("electron", pkg.get("devDependencies", {}))

    def test_window_security_and_memory(self):
        main = _read("main.js")
        for needle in ("contextIsolation: true", "sandbox: true", "nodeIntegration: false",
                       "spellcheck: false", "backgroundThrottling: true", "requestSingleInstanceLock",
                       'titleBarStyle: "hidden"', "titleBarOverlay", "disable-features"):
            self.assertIn(needle, main, needle)

    def test_preload_whitelist(self):
        pre = _read("preload.cjs")
        self.assertIn("contextBridge.exposeInMainWorld(\"orchHost\"", pre.replace("'", "\""))
        self.assertRegex(pre, r"harness\.")
        self.assertRegex(pre, r"app\.")
        self.assertNotIn("ipcRenderer.sendSync", pre)
        main = _read("main.js")
        self.assertRegex(main, r"https?:", "openExternal 要限制只允许 http(s)")

    def test_no_powershell_in_shell(self):
        for name in ("main.js", "runtime.js", "tray.js", "preload.cjs"):
            self.assertNotRegex(_read(name), re.compile(r"powershell|pwsh|shell:\s*true", re.I), name)


class TestBridge(unittest.TestCase):
    def setUp(self):
        from runtime_bridge import Bridge
        self.lines: list[dict] = []
        self.calls = []

        def send(text, mode="send", project=None, agent=None):
            self.calls.append((project, agent, text, mode))
            return {"ok": True}

        def boom(**_):
            raise RuntimeError("坏了")

        self.bridge = Bridge(lambda line: self.lines.append(json.loads(line)),
                             {"harness.send": send, "harness.boom": boom})

    def test_call_and_reply(self):
        self.bridge.handle_line(json.dumps({"id": 1, "method": "harness.send",
                                            "params": {"project": "p", "agent": "codex", "text": "hi"}}))
        self.assertEqual(self.calls, [("p", "codex", "hi", "send")])
        self.assertEqual(self.lines, [{"id": 1, "result": {"ok": True}}])

    def test_errors(self):
        self.bridge.handle_line(json.dumps({"id": 2, "method": "nope", "params": {}}))
        self.bridge.handle_line(json.dumps({"id": 3, "method": "harness.send", "params": {"bogus": 1}}))
        self.bridge.handle_line(json.dumps({"id": 4, "method": "harness.boom", "params": {}}))
        self.bridge.handle_line("{坏 json")
        codes = [(m["id"], m["error"]["code"]) for m in self.lines]
        self.assertEqual(codes, [(2, "unknown_method"), (3, "bad_params"), (4, "failed")])

    def test_emit(self):
        self.bridge.emit("harness.event", {"agent": "codex"})
        self.assertEqual(self.lines, [{"event": "harness.event", "data": {"agent": "codex"}}])


class TestHttpHasNoChatWrites(unittest.TestCase):
    """发消息、回答确认、改权限只走 stdio，HTTP 上不能有。"""

    def test_no_harness_write_routes(self):
        src = (ROOT / "orch.py").read_text(encoding="utf-8")
        for route in ("/api/harness/send", "/api/harness/decide", "/api/harness/permission",
                      "/api/harness/interrupt", "/api/chat"):
            self.assertNotIn(route, src, route)


if __name__ == "__main__":
    unittest.main()
