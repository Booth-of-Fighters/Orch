"""0.7.5 读取 Claude 自己存的会话（规范 §7.2）。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"


def msg(role, content, at, **extra):
    return {"type": role, "message": {"role": role, "content": content},
            "timestamp": f"2026-12-23T10:00:{at:02d}.000Z", **extra}


T0 = 1798020000.0  # 2026-12-23T10:00:00Z


class ClaudeSessionsTest(unittest.TestCase):
    def setUp(self):
        from harness import claude_sessions
        self.m = claude_sessions
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / "projects"
        self.root = Path(self.tmp.name) / "my proj"
        self.root.mkdir()
        self.dir = self.base / self.m.project_slug(self.root)
        self.dir.mkdir(parents=True)

    def write(self, sid, rows, mtime=None):
        path = self.dir / f"{sid}.jsonl"
        path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                        encoding="utf-8")
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def test_slug(self):
        self.assertEqual(self.m.project_slug(r"C:\Users\zhang\Desktop\agent-workflow"),
                         "C--Users-zhang-Desktop-agent-workflow")

    def test_projects_dir_env(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.tmp.name}):
            self.assertEqual(self.m.projects_dir(), Path(self.tmp.name) / "projects")

    def test_list(self):
        cwd = str(self.root)
        self.write(A, [msg("user", "修一下登录\n第二行", 1, cwd=cwd, entrypoint="claude-desktop"),
                       msg("assistant", [{"type": "text", "text": "好"}], 2, cwd=cwd)], 100)
        self.write(B, [msg("user", "旧标题", 5, cwd=cwd), {"type": "custom-title", "customTitle": "甲"},
                       {"type": "custom-title", "customTitle": "乙"}], 200)
        self.write(C, [{"type": "summary"}, "坏行{"], 300)
        got = self.m.list_sessions(self.root, base=self.base)
        self.assertEqual([(s["id"], s["title"], s["messages"]) for s in got], [(B, "乙", 1), (A, "修一下登录", 2)])
        self.assertEqual((got[1]["entrypoint"], got[0]["entrypoint"]), ("claude-desktop", ""))
        self.assertAlmostEqual(got[1]["updated"], T0 + 2)
        self.assertEqual([s["id"] for s in self.m.list_sessions(self.root, base=self.base, exclude={B})], [A])
        self.assertEqual(len(self.m.list_sessions(self.root, base=self.base, limit=1)), 1)

    def test_other_cwd_is_skipped(self):
        self.write(A, [msg("user", "别的项目", 1, cwd=str(self.root.parent / "my-proj"))])
        self.assertEqual(self.m.list_sessions(self.root, base=self.base), [])

    def test_missing_directory(self):
        self.assertEqual(self.m.list_sessions(self.root / "none", base=self.base), [])

    def test_read_messages(self):
        path = self.write(A, [
            msg("user", "一", 1), msg("user", "<command-name>/x</command-name>", 2), msg("user", "侧", 3, isSidechain=True),
            msg("user", "元", 3, isMeta=True),
            msg("assistant", [{"type": "thinking", "thinking": "想"}], 4),
            msg("assistant", [{"type": "text", "text": "二"}, {"type": "tool_use", "id": "t"}, {"type": "text", "text": "三"}], 5),
            msg("user", [{"type": "tool_result", "content": "x"}], 6), "坏行", msg("user", "四", 7)])
        got = self.m.read_messages(path)
        self.assertEqual([(m["role"], m["text"]) for m in got], [("user", "一"), ("assistant", "二\n三"), ("user", "四")])
        self.assertAlmostEqual(got[0]["at"], T0 + 1)
        self.assertEqual([m["text"] for m in self.m.read_messages(path, after=T0 + 5)], ["四"])
        self.assertEqual([m["text"] for m in self.m.read_messages(path, limit=1)], ["四"])

    def test_session_file(self):
        path = self.write(A, [msg("user", "一", 1)])
        self.assertEqual(self.m.session_file(self.root, A, base=self.base), path)
        for bad in (B, "../x", "", None, A + "/.."):
            self.assertIsNone(self.m.session_file(self.root, bad, base=self.base), bad)


if __name__ == "__main__":
    unittest.main()
