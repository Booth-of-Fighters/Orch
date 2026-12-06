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

    def test_quit_setting_hands_over_instead_of_working_on_the_window_thread(self):
        # 这个假外壳没有 _active_count / _active_console_count：关窗回调要是在窗口线程上去数任务、拿锁，这里就会报错
        called, here = threading.Event(), threading.get_ident()
        threads = []
        ns = self.shell(None, "quit")
        ns.request_quit = lambda: (threads.append(threading.get_ident()), called.set())
        self.assertIs(desktop.Shell._on_closing(ns), False)      # 先不关窗
        self.assertTrue(called.wait(2))
        self.assertNotEqual(threads[0], here)                    # 退出流程在别的线程里走
        self.assertFalse(ns.quitting)                            # quitting 留给 quit() 置，收尾才不会被跳过


class PageWaitTest(unittest.TestCase):
    """向页面取值要有时限：页面卡住或渲染进程崩了，不能把退出流程、托盘线程一起拖死。"""

    class SilentWindow:
        def __init__(self):
            self.release = threading.Event()

        def evaluate_js(self, script):
            self.release.wait(5)
            return "late"

    def test_returns_the_page_answer(self):
        window = SimpleNamespace(evaluate_js=lambda script: script.upper())
        self.assertEqual(desktop._evaluate_js_wait(window, "ok", 1), "OK")

    def test_gives_up_after_the_timeout(self):
        window = self.SilentWindow()
        started = __import__("time").monotonic()
        self.assertIsNone(desktop._evaluate_js_wait(window, "x", 0.15))
        self.assertLess(__import__("time").monotonic() - started, 1.5)
        window.release.set()

    def test_page_error_or_missing_window_is_harmless(self):
        def boom(script):
            raise RuntimeError("窗口没了")
        self.assertIsNone(desktop._evaluate_js_wait(SimpleNamespace(evaluate_js=boom), "x", 1))
        self.assertIsNone(desktop._evaluate_js_wait(None, "x", 1))

    def quitting_shell(self, window, count, consoles, confirm=True):
        calls = []
        window.create_confirmation_dialog = lambda title, text: (calls.append("native-dialog"), confirm)[1]
        return SimpleNamespace(window=window, _active_count=lambda: count, _active_console_count=lambda: consoles,
                               show_window=lambda: calls.append("show"), quit=lambda: calls.append("quit")), calls

    def test_quit_goes_on_when_the_page_does_not_answer(self):
        window = self.SilentWindow()
        shell, calls = self.quitting_shell(window, count=2, consoles=0)
        original, desktop.PAGE_REPLY_TIMEOUT = desktop.PAGE_REPLY_TIMEOUT, 0.15
        try:
            desktop.Shell.request_quit(shell)                    # 以前会在这里一直等下去
        finally:
            desktop.PAGE_REPLY_TIMEOUT = original
            window.release.set()
        self.assertEqual(calls, ["show", "quit"])

    def test_silent_page_falls_back_to_the_native_dialog_when_sessions_are_alive(self):
        window = self.SilentWindow()
        shell, calls = self.quitting_shell(window, count=0, consoles=1, confirm=False)
        original, desktop.PAGE_REPLY_TIMEOUT = desktop.PAGE_REPLY_TIMEOUT, 0.15
        try:
            desktop.Shell.request_quit(shell)
        finally:
            desktop.PAGE_REPLY_TIMEOUT = original
            window.release.set()
        self.assertEqual(calls, ["show", "native-dialog"])       # 用户在原生对话框里点了取消：不退出

    def test_page_dialog_still_wins_when_the_page_answers(self):
        window = SimpleNamespace(evaluate_js=lambda script: True)
        shell, calls = self.quitting_shell(window, count=1, consoles=1)
        desktop.Shell.request_quit(shell)
        self.assertEqual(calls, ["show"])

    def test_notifications_to_the_page_do_not_wait(self):
        # 只是通知页面、不需要返回值的两处：焦点钩子（HTTP 线程）和独立指挥席关掉后的回调（pywebview 的事件线程，不是守护线程）
        window = self.SilentWindow()
        shell = SimpleNamespace(window=window, show_window=lambda: None, state=SimpleNamespace(switch=lambda path: None))
        started = __import__("time").monotonic()
        self.assertEqual(desktop.Shell._focus_hook(shell, run_id="r1"), {"ok": True})
        closed = SimpleNamespace(window=window, console_window=None, quitting=False, show_window=lambda: None,
                                 _console_window_lock=threading.Lock())
        closed.console_window = marker = object()
        desktop.Shell._console_window_closed(closed, marker)
        self.assertLess(__import__("time").monotonic() - started, 1.0)
        window.release.set()

    def test_shell_never_calls_evaluate_js_outside_the_two_helpers(self):
        import ast
        tree = ast.parse((ROOT / "desktop.py").read_text(encoding="utf-8"))
        helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("_evaluate_js_async", "_evaluate_js_wait")]
        self.assertEqual(len(helpers), 2)
        inside = {id(n) for h in helpers for n in ast.walk(h)}
        offenders = [n.lineno for n in ast.walk(tree)
                     if isinstance(n, ast.Attribute) and n.attr == "evaluate_js" and id(n) not in inside]
        self.assertEqual(offenders, [])


class ExitWatchdogTest(unittest.TestCase):
    """窗口关了、收尾做完之后，进程必须真的退出（不然单实例的互斥量不放，下次打不开）。"""

    def test_forces_exit_after_the_grace_period(self):
        fired, codes = threading.Event(), []
        desktop._exit_watchdog(3, grace=0.05, hard_exit=lambda code: (codes.append(code), fired.set()))
        self.assertTrue(fired.wait(2))
        self.assertEqual(codes, [3])

    def test_does_not_fire_early_and_does_not_keep_the_process_alive(self):
        fired = threading.Event()
        before = {t.ident for t in threading.enumerate()}
        desktop._exit_watchdog(0, grace=30, hard_exit=lambda code: fired.set())
        self.assertFalse(fired.wait(0.2))
        new = [t for t in threading.enumerate() if t.ident not in before]
        self.assertTrue(new and all(t.daemon for t in new))      # 守护线程：正常退出时不会反过来拖住进程

    def test_main_arms_it_after_cleanup(self):
        source = (ROOT / "desktop.py").read_text(encoding="utf-8")
        main = source[source.index("def main(root"):]
        self.assertLess(main.index("shell.cleanup()"), main.index("_exit_watchdog("))


if __name__ == "__main__":
    unittest.main()
