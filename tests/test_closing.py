"""关窗时弹「最小化还是退出」的对话框，不能把窗口线程卡死。"""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import desktop  # noqa: E402


class AsyncJsTest(unittest.TestCase):
    def test_async_helper_returns_before_the_page_answers(self):
        release, started = threading.Event(), threading.Event()

        class SlowWindow:
            def evaluate_js(self, script):
                started.set()
                release.wait(5)

        desktop._evaluate_js_async(SlowWindow(), "1")      # 页面一直不回答也不能卡住调用方
        self.assertTrue(started.wait(2))
        release.set()
        desktop._evaluate_js_async(None, "1")              # 没有窗口时什么都不做



class ClosingHandlerTest(unittest.TestCase):
    """关窗回调跑在窗口线程上。页面脚本的结果要靠这条线程送回来，所以回调里不能等它。"""

    class WindowThreadBoundWindow:
        """模拟 pywebview：evaluate_js 要等「窗口线程」（这里是调用关窗回调的线程）空出来才能返回。"""

        def __init__(self):
            self.handler_returned = threading.Event()
            self.finished = threading.Event()
            self.scripts, self.threads, self.deadlocked = [], [], False

        def evaluate_js(self, script):
            self.scripts.append(script)
            self.threads.append(threading.get_ident())
            if not self.handler_returned.wait(2):
                self.deadlocked = True
            self.finished.set()

    def shell(self, window, behavior=None):
        data = {} if behavior is None else {"close_behavior": behavior}
        return SimpleNamespace(quitting=False, window=window, app=SimpleNamespace(data=data),
                               _save_geometry=lambda: None)

    def test_ask_dialog_does_not_wait_on_the_window_thread(self):
        window = self.WindowThreadBoundWindow()
        result = desktop.Shell._on_closing(self.shell(window))
        window.handler_returned.set()                       # 回调返回，「窗口线程」空出来了
        self.assertIs(result, False)                        # 先不关窗，等用户在页面里选
        self.assertTrue(window.finished.wait(3))
        self.assertFalse(window.deadlocked)
        self.assertEqual(window.scripts, ["window.orchDesk && window.orchDesk.askClose()"])
        self.assertNotEqual(window.threads[0], threading.get_ident())

    def test_closing_handler_never_calls_evaluate_js_directly(self):
        import ast
        tree = ast.parse((ROOT / "desktop.py").read_text(encoding="utf-8"))
        shell = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Shell")
        handler = next(n for n in shell.body if isinstance(n, ast.FunctionDef) and n.name == "_on_closing")
        direct = [n for n in ast.walk(handler) if isinstance(n, ast.Attribute) and n.attr == "evaluate_js"]
        self.assertEqual(direct, [])

    def test_quitting_still_closes(self):
        ns = self.shell(None)
        ns.quitting = True
        self.assertIs(desktop.Shell._on_closing(ns), True)


if __name__ == "__main__":
    unittest.main()
