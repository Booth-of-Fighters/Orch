"""0.7.5 项目文件只读浏览（规范 §7.1）。"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class ProjectFilesTest(unittest.TestCase):
    def setUp(self):
        from harness import project_files
        self.m = project_files
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "proj"
        (self.root / "src").mkdir(parents=True)
        (self.root / "Docs").mkdir()
        (self.root / ".git").mkdir()
        (self.root / "node_modules").mkdir()
        (self.root / "b.txt").write_text("你好\n", encoding="utf-8")
        (self.root / "A.py").write_text("print(1)\n", encoding="utf-8")
        (self.root / "src" / "x.js").write_text("1", encoding="utf-8")
        (self.root / ".env").write_text("KEY=abc", encoding="utf-8")
        (self.root / ".env.example").write_text("KEY=", encoding="utf-8")
        (self.root / "Server.PEM").write_text("abc", encoding="utf-8")
        (self.root / "bin.dat").write_bytes(b"a\0b")
        (base / "outside.txt").write_text("out", encoding="utf-8")

    def test_list_sorted_and_filtered(self):
        got = self.m.list_dir(self.root)
        names = [e["name"] for e in got["entries"]]
        self.assertEqual(names[:2], ["Docs", "src"])
        self.assertEqual(names[2:], sorted(names[2:], key=str.lower))
        self.assertNotIn(".git", names)
        self.assertNotIn("node_modules", names)
        self.assertFalse(got["truncated"])
        by = {e["name"]: e for e in got["entries"]}
        self.assertEqual((by["src"]["kind"], by["src"]["size"], by["src"]["path"]), ("dir", None, "src"))
        self.assertEqual((by["A.py"]["kind"], by["A.py"]["path"]), ("file", "A.py"))

    def test_nested_paths_use_slash(self):
        got = self.m.list_dir(str(self.root), "src")
        self.assertEqual((got["path"], got["entries"][0]["path"]), ("src", "src/x.js"))
        self.assertEqual(self.m.read_file(self.root, "src/x.js")["text"], "1")

    def test_escape_rejected(self):
        for rel in ("..", "../outside.txt", "src/../../outside.txt", str(self.root.parent / "outside.txt"),
                    "C:/Windows/win.ini", "C:x", "/etc/passwd", "\\\\host\\share", "a\0b"):
            for fn in (self.m.list_dir, self.m.read_file):
                with self.subTest(rel=rel, fn=fn.__name__), self.assertRaises(self.m.FileError) as ctx:
                    fn(self.root, rel)
                self.assertEqual(str(ctx.exception), "路径不在这个项目里")

    def test_hidden_directories_cannot_be_opened(self):
        (self.root / ".git" / "config").write_text("secret", encoding="utf-8")
        for call in (lambda: self.m.list_dir(self.root, ".git"),
                     lambda: self.m.read_file(self.root, ".git/config")):
            with self.assertRaises(self.m.FileError):
                call()

    def test_symlink_outside_rejected(self):
        link = self.root / "link.txt"
        try:
            link.symlink_to(self.root.parent / "outside.txt")
        except OSError:
            self.skipTest("没有创建符号链接的权限")
        self.assertNotIn("link.txt", [e["name"] for e in self.m.list_dir(self.root)["entries"]])
        with self.assertRaises(self.m.FileError):
            self.m.read_file(self.root, "link.txt")

    def test_read_kinds(self):
        self.assertEqual(self.m.read_file(self.root, "b.txt"),
                         {"path": "b.txt", "size": (self.root / "b.txt").stat().st_size, "kind": "text",
                          "text": (self.root / "b.txt").read_bytes().decode("utf-8"), "truncated": False})
        got = self.m.read_file(self.root, "bin.dat")
        self.assertEqual((got["kind"], got["text"]), ("binary", ""))
        for name in (".env", "Server.PEM"):
            got = self.m.read_file(self.root, name)
            self.assertEqual((got["kind"], got["text"]), ("secret", ""), name)
        self.assertEqual(self.m.read_file(self.root, ".env.example")["kind"], "text")

    def test_missing(self):
        with self.assertRaises(self.m.FileError) as ctx:
            self.m.read_file(self.root, "nope.txt")
        self.assertEqual(str(ctx.exception), "找不到这个文件")
        with self.assertRaises(self.m.FileError) as ctx:
            self.m.list_dir(self.root, "nope")
        self.assertEqual(str(ctx.exception), "找不到这个文件夹")

    def test_truncation_keeps_utf8_whole(self):
        (self.root / "big.txt").write_text("a" + "汉" * 100000, encoding="utf-8")
        got = self.m.read_file(self.root, "big.txt")
        self.assertTrue(got["truncated"])
        self.assertLessEqual(len(got["text"].encode("utf-8")), 200000)
        self.assertNotIn("\ufffd", got["text"])

    def test_list_truncated(self):
        many = self.root / "many"
        many.mkdir()
        for i in range(505):
            (many / f"{i:04}.txt").touch()
        got = self.m.list_dir(self.root, "many")
        self.assertEqual((len(got["entries"]), got["truncated"]), (500, True))


if __name__ == "__main__":
    unittest.main()
