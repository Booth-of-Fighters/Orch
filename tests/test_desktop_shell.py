"""桌面外壳和看板页面的验收测试（python -m unittest tests.test_desktop_shell -v）。

规范：plans/2026-11-29-desktop-final.md §4、§5。需要 pywebview / pystray / Pillow。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()


class DashboardHtmlTest(unittest.TestCase):
    def test_new_structure(self):
        for i in ("proj", "palette", "welcome", "init-card", "screen-pill", "close-dialog",
                  "doctor-bar", "pin-btn"):
            self.assertRegex(HTML, rf'id="{i}"', i)

    def test_runtime_and_client_header(self):
        for s in ("/api/runtime", "/api/projects", "/api/projects/switch", "/api/projects/init",
                  "/api/doctor", "/api/window/focus", "X-Orch-Client", "window.orchDesk",
                  "askClose", "askQuit", "pywebview"):
            self.assertIn(s, HTML, s)

    def test_ctrl_k(self):
        self.assertRegex(HTML, r"ctrlKey|metaKey")
        self.assertRegex(HTML, r"""["']k["']""")
        self.assertIn("Escape", HTML)

    def test_copy(self):
        for s in ("选一座项目，点亮你的协作星图", "选择项目目录", "初始化并进入", "换个目录",
                  "关闭窗口后要保留指挥台吗？", "收进托盘", "直接退出", "记住这次选择",
                  "桌面主机在线 · 唤回窗口", "已随桌面切换至", "锁定原项目",
                  "已与 orch 指挥台断开连接", "在浏览器打开", "复制地址", "agents.toml 解析失败",
                  "退出 orch 不会停止它们"):
            self.assertIn(s, HTML, s)
        self.assertNotIn("终端里的 dashboard", HTML)

    def test_no_external_links_and_reduced_motion(self):
        self.assertIsNone(re.search(r"https?://", HTML))
        self.assertIn("prefers-reduced-motion", HTML)


class DesktopPureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desktop  # noqa: F401  导入本身不能开窗口、不能起服务
        cls.d = desktop

    def test_clamp_geometry(self):
        work = [(0, 0, 1920, 1040)]
        self.assertEqual(self.d.clamp_geometry({"x": 100, "y": 80, "w": 1280, "h": 820}, work),
                         {"x": 100, "y": 80, "w": 1280, "h": 820})
        g = self.d.clamp_geometry({"x": 99999, "y": 50, "w": 1280, "h": 820}, work)
        self.assertEqual((g["x"], g["y"]), ((1920 - 1280) // 2, (1040 - 820) // 2))
        g = self.d.clamp_geometry({"x": 0, "y": 0, "w": 400, "h": 300}, work)
        self.assertEqual((g["w"], g["h"]), (960, 640))  # 不小于最小尺寸

    def test_tray_state(self):
        self.assertEqual(self.d.tray_state({"stage": "idle", "active_count": 0}), "idle")
        self.assertEqual(self.d.tray_state({"stage": "dispatching", "active_count": 1}), "busy")
        self.assertEqual(self.d.tray_state({"stage": "waiting_decision", "active_count": 0}), "decision")
        self.assertEqual(self.d.tray_state({"stage": "approved", "active_count": 0}), "decision")
        self.assertEqual(self.d.tray_state({"stage": "error", "active_count": 0}), "error")

    RUNS = [
        {"id": "p1", "kind": "plan", "status": "done", "title": "方案"},
        {"id": "d1", "kind": "dispatch", "status": "done", "agent": "codex", "title": "接口",
         "receipt": "receipts/api.json", "receipt_status": "done",
         "started": "2026-12-05T10:00:00+09:00", "ended": "2026-12-05T10:06:24+09:00"},
        {"id": "r1", "kind": "review", "status": "done", "verdict": "APPROVE", "title": "审查",
         "branch": "feat", "round": 1},
        {"id": "f1", "kind": "dispatch", "status": "failed", "agent": "codex", "title": "坏了"},
        {"id": "q1", "kind": "dispatch", "status": "running", "title": "还在跑"},
    ]

    def test_notify_events_once_per_run(self):
        seen: set = set()
        ev = self.d.notify_events(self.RUNS, seen, project="demo")
        titles = [t for t, _ in ev]
        self.assertEqual(len(ev), 4, titles)
        self.assertTrue(any("两份方案已就位" in t for t in titles))
        self.assertTrue(any("审查通过" in t for t in titles))
        self.assertTrue(any("执行受挫" in t for t in titles))
        self.assertIn(("codex 交付了", "demo · 「接口」已完成，用时 6 分 24 秒，等你验收。"), ev)
        self.assertEqual(self.d.notify_events(self.RUNS, seen, project="demo"), [])  # 同一个 run 只通知一次
        self.assertNotIn("q1", seen)                                                  # 还在跑的以后还能通知

    def test_notify_done_can_be_switched_off(self):
        seen: set = set()
        ev = self.d.notify_events(self.RUNS, seen, project="demo", done=False)
        titles = [t for t, _ in ev]
        self.assertEqual(len(ev), 3, titles)                       # 关掉后回到原来的三类
        self.assertFalse(any("交付" in t for t in titles))
        self.assertNotIn("d1", seen)

    def test_notify_done_reflects_the_receipt(self):
        def one(**kw):
            rec = {"id": "x", "kind": "dispatch", "status": "done", "agent": "deepseek", "title": "注释",
                   "receipt": "receipts/x.json"}
            rec.update(kw)
            ev = self.d.notify_events([rec], set(), project="")
            self.assertEqual(len(ev), 1)
            return ev[0]
        self.assertEqual(one(receipt_status="partial")[0], "deepseek 只完成了一部分")
        self.assertEqual(one(receipt_status="blocked")[0], "deepseek 卡住了")
        # 该写回执却没写：不能说成交付
        self.assertEqual(one(warning="agent 正常结束，但没有写回执"),
                         ("deepseek 结束了，但回执有问题", "「注释」：agent 正常结束，但没有写回执。可能没做完，请回指挥台看日志。"))
        self.assertEqual(one(warning="回执不是合法的 JSON")[0], "deepseek 结束了，但回执有问题")
        self.assertEqual(one(receipt=None)[0], "deepseek 交付了")            # 本来就不要回执的
        self.assertEqual(one(receipt_status="ok")[0], "deepseek 交付了")     # 回执写了别的状态词：当作交付
        self.assertEqual(one(receipt_status="done"), ("deepseek 交付了", "「注释」已完成，等你验收。"))  # 没有时间也不出错

    def test_notify_acceptance_but_not_plain_calls(self):
        runs = [
            {"id": "a1", "kind": "run", "status": "done", "agent": "gemini", "title": "验收：交互和文案",
             "out": "reviews/2026-12-05-x-gemini.md",
             "started": "2026-12-05T10:00:00+09:00", "ended": "2026-12-05T10:00:48+09:00"},
            {"id": "c1", "kind": "run", "status": "done", "agent": "claude", "title": "连通测试 claude"},
            {"id": "s1", "kind": "run", "status": "done", "agent": "selftest", "title": "试音"},
            {"id": "a2", "kind": "run", "status": "running", "agent": "gemini", "title": "验收：还没完"},
        ]
        ev = self.d.notify_events(runs, set(), project="demo")
        self.assertEqual(ev, [("gemini 验收完了", "demo · 「验收：交互和文案」已做完，用时 48 秒，结论在报告里。")])
        self.assertEqual(self.d.notify_events(runs, set(), project="demo", done=False), [])

    def test_took_formats(self):
        def took(a, b):
            return self.d._took({"started": a, "ended": b})
        self.assertEqual(took("2026-12-05T10:00:00+09:00", "2026-12-05T10:00:05+09:00"), "，用时 5 秒")
        self.assertEqual(took("2026-12-05T10:00:00+09:00", "2026-12-05T11:02:30+09:00"), "，用时 1 小时 2 分")
        self.assertEqual(took(None, None), "")
        self.assertEqual(took("2026-12-05T10:00:00+09:00", "坏的"), "")
        self.assertEqual(took("2026-12-05T10:00:05+09:00", "2026-12-05T10:00:00+09:00"), "")

    def test_handed_off_failure_is_quiet(self):
        runs = [{"id": "h1", "kind": "dispatch", "status": "failed", "agent": "codex",
                 "handed_to": "h2", "title": "交接了"}]
        self.assertEqual(self.d.notify_events(runs, set(), project="demo"), [])

    def test_tray_image(self):
        for st in ("idle", "busy", "decision", "error"):
            img = self.d.make_tray_image(st, "#3FC8B4")
            self.assertEqual(img.size, (64, 64))


class SmokeTest(unittest.TestCase):
    def test_smoke(self):
        base = Path(tempfile.mkdtemp())
        proj = base / "p"
        proj.mkdir()
        (proj / "agents.toml").write_text('[agents.x]\ncmd = ["x"]\n', encoding="utf-8")
        env = dict(os.environ, ORCH_APP_DIR=str(base / "app"))
        r = subprocess.run([sys.executable, str(ROOT / "desktop.py"), "--smoke", "--root", str(proj)],
                           capture_output=True, text=True, timeout=90, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
