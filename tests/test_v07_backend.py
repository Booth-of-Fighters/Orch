"""0.7 后端：派活监督器、SSE、运行时子命令（规范 §5.1 §5.3 §3）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import orch  # noqa: E402

SRC = (ROOT / "orch.py").read_text(encoding="utf-8")


class TestRuntime(unittest.TestCase):
    def test_runtime_subcommand(self):
        parser = orch.build_parser() if hasattr(orch, "build_parser") else None
        self.assertIn('"runtime"', SRC)
        if parser is not None:
            self.assertEqual(parser.parse_args(["runtime"]).cmd, "runtime")

    def test_supervisor_class(self):
        sup = getattr(orch, "RunSupervisor", None)
        self.assertIsNotNone(sup)
        for name in ("submit", "stop", "active_count", "shutdown"):
            self.assertTrue(callable(getattr(sup, name, None)), name)

    def test_sse_route(self):
        self.assertIn("/api/events", SRC)
        self.assertIn("text/event-stream", SRC)

    def test_runtime_dispatch_needs_token(self):
        self.assertIn("/api/runtime/dispatch", SRC)
        self.assertIn("X-Orch-Runtime-Token", SRC)

    def test_launch_setting_migrated(self):
        self.assertIn("harness", orch._SETTING_CHOICES["launch_claude"])
        self.assertNotIn("embedded", orch._SETTING_CHOICES["launch_claude"])
        self.assertEqual(orch._SETTING_DEFAULTS["launch_claude"], "harness")


if __name__ == "__main__":
    unittest.main()
