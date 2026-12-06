"""0.7 角色自定义（规范 §8）。"""
from __future__ import annotations

import shutil
import sys
import tempfile
import tomllib
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

AGENTS = {"claude": {"cmd": ["claude"]}, "gemini": {"cmd": ["agy"]}, "codex": {"cmd": ["codex"]},
          "deepseek": {"cmd": ["dsh"]}, "claude-review": {"cmd": ["claude", "-p"]}}

TOML = """# 用户写的注释，必须原样保留
[settings]
commander = "claude"  # 行尾注释

[agents.claude]
cmd = ["claude"]

# 中间的注释
[agents.codex]
cmd = ["codex"]
"""


class TestRoles(unittest.TestCase):
    def setUp(self):
        import roles
        self.r = roles
        try:
            self.tmp = Path(tempfile.mkdtemp())
            (self.tmp / "probe").write_text("", encoding="utf-8")
        except PermissionError:  # DSH 沙箱：mkdtemp 建出的 0700 目录读不了
            self.tmp = ROOT / ".tmp-test" / f"roles-{uuid.uuid4().hex[:8]}"
            self.tmp.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_defaults(self):
        self.assertEqual(self.r.ROLE_KEYS, ("commander", "deputy", "primary", "fallback", "reviewer"))
        self.assertEqual(self.r.load_roles({}), self.r.DEFAULT_ROLES)
        self.assertEqual(self.r.DEFAULT_ROLES["commander"], "claude")

    def test_partial_roles_filled(self):
        roles = self.r.load_roles({"roles": {"commander": "codex"}})
        self.assertEqual(roles["commander"], "codex")
        self.assertEqual(roles["primary"], "codex")

    def test_validate(self):
        self.assertEqual(self.r.validate_roles(self.r.DEFAULT_ROLES, AGENTS), [])
        bad = dict(self.r.DEFAULT_ROLES, commander="nobody")
        self.assertTrue(self.r.validate_roles(bad, AGENTS))
        self.assertTrue(self.r.validate_roles(dict(self.r.DEFAULT_ROLES, primary=""), AGENTS))
        self.assertEqual(self.r.validate_roles(dict(self.r.DEFAULT_ROLES, deputy=""), AGENTS), [])

    def test_derive_lanes(self):
        lanes = self.r.derive_lanes(self.r.DEFAULT_ROLES)
        self.assertEqual(lanes["complex"], ["codex", "@commander"])
        self.assertEqual(lanes["simple"], ["codex", "deepseek"])
        self.assertEqual(lanes["research"], ["codex", "gemini+deepseek"])
        self.assertEqual(lanes["default"], ["codex", "@commander"])
        swapped = self.r.derive_lanes(dict(self.r.DEFAULT_ROLES, primary="deepseek", fallback="codex", deputy=""))
        self.assertEqual(swapped["simple"], ["deepseek", "codex"])
        self.assertEqual(swapped["research"], ["deepseek", "codex"])

    def test_write_roles_keeps_other_text(self):
        path = self.tmp / "agents.toml"
        path.write_text(TOML, encoding="utf-8")
        roles = dict(self.r.DEFAULT_ROLES, commander="codex")
        self.r.write_roles(path, roles, sync_lanes=True)
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(TOML.rstrip("\n")), "原有内容必须逐字节保留")
        data = tomllib.loads(text)
        self.assertEqual(data["roles"]["commander"], "codex")
        self.assertEqual(data["settings"]["lanes"]["simple"], ["codex", "deepseek"])
        # 再写一次不会重复追加
        self.r.write_roles(path, dict(roles, commander="claude"), sync_lanes=True)
        text2 = path.read_text(encoding="utf-8")
        self.assertEqual(text2.count("[roles]"), 1)
        self.assertEqual(tomllib.loads(text2)["roles"]["commander"], "claude")

    def test_instruction_file(self):
        self.assertEqual(self.r.instruction_file("claude"), "CLAUDE.md")
        self.assertEqual(self.r.instruction_file("codex"), "AGENTS.md")
        self.assertEqual(self.r.instruction_file("agy"), "GEMINI.md")
        self.assertEqual(self.r.instruction_file("whatever"), "AGENTS.md")

    def test_sync_instruction_files_only_touches_block(self):
        md = self.tmp / "CLAUDE.md"
        md.write_text("我手写的开头\n\n<!-- orch:start -->\n旧内容\n<!-- orch:end -->\n\n我手写的结尾\n", encoding="utf-8")
        labels = {"claude": "Claude", "gemini": "Gemini", "codex": "ChatGPT (Codex)", "deepseek": "DeepSeek",
                  "claude-review": "Claude Review"}
        self.r.sync_instruction_files(self.tmp, self.r.DEFAULT_ROLES, labels)
        text = md.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("我手写的开头\n\n<!-- orch:start -->"))
        self.assertTrue(text.endswith("<!-- orch:end -->\n\n我手写的结尾\n"))
        self.assertNotIn("旧内容", text)
        self.assertIn("Claude", text)

    def test_section_follows_commander(self):
        labels = {"claude": "Claude", "gemini": "Gemini", "codex": "ChatGPT (Codex)", "deepseek": "DeepSeek",
                  "claude-review": "Claude Review"}
        text = self.r.render_workflow_section(dict(self.r.DEFAULT_ROLES, commander="codex", primary="deepseek"), labels)
        self.assertIn("ChatGPT (Codex)", text)
        self.assertIn("总指挥", text)


if __name__ == "__main__":
    unittest.main()
