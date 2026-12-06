"""置顶窗口：切换要投递到窗口线程去做，不能从调用线程直接改窗口。

pywebview 的 window.on_top = … 在 Windows 上直接从调用线程改 WinForms 窗口的 TopMost，
是它唯一一个没切回窗口线程的窗口操作。我们从 js_api 线程调它，点「置顶窗口」程序就崩。
"""
import os
import re
import sys
import threading
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desktop  # noqa: E402

SOURCE = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "desktop.py"), encoding="utf-8").read()


class FakeForm:
    """假的 WinForms 窗口：记下 TopMost 是在哪个线程上改的，BeginInvoke 只排队不执行。"""

    def __init__(self):
        self.queue = []
        self.set_on = []
        self._top = False

    @property
    def TopMost(self):
        return self._top

    @TopMost.setter
    def TopMost(self, value):
        self.set_on.append(threading.current_thread().name)
        self._top = value

    def BeginInvoke(self, action):
        self.queue.append(action)

    def run_queue(self):
        while self.queue:
            self.queue.pop(0)()


class FakeWindow:
    """假的 pywebview 窗口：有人直接写 on_top 就记下来（在 Windows 上这是不允许的）。"""

    def __init__(self, form=None, on_top=False):
        self.native = form
        self.direct_sets = []
        self._on_top = on_top

    @property
    def on_top(self):
        return self._on_top

    @on_top.setter
    def on_top(self, value):
        self.direct_sets.append(value)
        self._on_top = value


class OnWindows(unittest.TestCase):
    def setUp(self):
        self._name = desktop.os.name
        self._mods = {k: sys.modules.get(k) for k in ("clr", "System")}
        desktop.os.name = "nt"
        sys.modules["clr"] = types.ModuleType("clr")
        system = types.ModuleType("System")
        system.Action = lambda fn: fn
        sys.modules["System"] = system

    def tearDown(self):
        desktop.os.name = self._name
        for k, v in self._mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def test_change_is_posted_to_the_window_thread_not_done_by_the_caller(self):
        form = FakeForm()
        window = FakeWindow(form)
        worker = threading.Thread(target=desktop._set_window_on_top, args=(window, True), name="js-api")
        worker.start()
        worker.join(2)
        self.assertEqual(form.set_on, [])                 # 调用线程没有碰窗口
        self.assertEqual(window.direct_sets, [])          # 也没有走 pywebview 那个不切线程的写法
        self.assertEqual(len(form.queue), 1)              # 只是排了一个任务
        form.run_queue()                                  # 窗口线程来执行
        self.assertTrue(form.TopMost)
        self.assertEqual(form.set_on, [threading.current_thread().name])

    def test_caller_gets_the_new_state_without_waiting(self):
        form = FakeForm()
        window = FakeWindow(form)
        desktop._set_window_on_top(window, True)
        self.assertTrue(desktop._window_pinned(window))   # 任务还没执行，状态已经记下了
        desktop._set_window_on_top(window, False)
        self.assertFalse(desktop._window_pinned(window))
        form.run_queue()
        self.assertFalse(form.TopMost)

    def test_error_on_the_window_thread_is_swallowed(self):
        class Broken(FakeForm):
            @property
            def TopMost(self):
                return False

            @TopMost.setter
            def TopMost(self, value):
                raise RuntimeError("窗口已经销毁")

        form = Broken()
        desktop._set_window_on_top(FakeWindow(form), True)
        form.run_queue()                                  # 不抛出来：抛到窗口线程里会弹未处理异常

    def test_failing_to_post_does_not_fall_back_to_the_unsafe_way(self):
        class NoHandle(FakeForm):
            def BeginInvoke(self, action):
                raise RuntimeError("句柄还没建")

        window = FakeWindow(NoHandle())
        desktop._set_window_on_top(window, True)
        self.assertEqual(window.direct_sets, [])


class Elsewhere(unittest.TestCase):
    def test_without_a_native_window_it_uses_pywebview(self):
        window = FakeWindow(None)
        desktop._set_window_on_top(window, True)
        self.assertEqual(window.direct_sets, [True])
        self.assertTrue(desktop._window_pinned(window))

    def test_initial_state_comes_from_pywebview(self):
        self.assertTrue(desktop._window_pinned(FakeWindow(None, on_top=True)))
        self.assertFalse(desktop._window_pinned(FakeWindow(None, on_top=False)))


class ShellTest(unittest.TestCase):
    def shell(self, window):
        saved = []
        app = types.SimpleNamespace(data={}, save=lambda: saved.append(dict(app.data.get("window", {}))))
        return types.SimpleNamespace(window=window, app=app), saved

    def test_toggle_flips_and_remembers_for_the_main_window(self):
        window = FakeWindow(None)
        shell, saved = self.shell(window)
        self.assertTrue(desktop.Shell.toggle_pin(shell))
        self.assertFalse(desktop.Shell.toggle_pin(shell))
        self.assertEqual(saved, [{"pinned": True}, {"pinned": False}])

    def test_commander_window_toggles_without_touching_the_saved_setting(self):
        main, commander = FakeWindow(None), FakeWindow(None)
        shell, saved = self.shell(main)
        self.assertTrue(desktop.Shell.toggle_pin(shell, commander))
        self.assertEqual(saved, [])
        self.assertFalse(desktop._window_pinned(main))

    def test_mode_hook_goes_through_the_same_path(self):
        window = FakeWindow(None)
        shell, saved = self.shell(window)
        self.assertEqual(desktop.Shell._mode_hook(shell, {"pinned": True}), {"pinned": True})
        self.assertEqual(desktop.Shell._mode_hook(shell, {}), {"pinned": True})
        self.assertEqual(saved, [{"pinned": True}])


class SourceTest(unittest.TestCase):
    def test_nothing_else_assigns_on_top_directly(self):
        helper = SOURCE[SOURCE.index("def _set_window_on_top"):SOURCE.index("def _set_webview_memory_target")]
        rest = SOURCE.replace(helper, "")
        self.assertEqual(re.findall(r"\.on_top\s*=[^=]", rest), [])

    def test_request_is_posted_not_awaited(self):
        helper = SOURCE[SOURCE.index("def _set_window_on_top"):SOURCE.index("def _set_webview_memory_target")]
        self.assertIn("form.BeginInvoke(Action(apply))", helper)
        self.assertFalse("form.Invoke(" in helper)        # 等结果的 Invoke 会把调用线程和窗口线程互相卡住


if __name__ == "__main__":
    unittest.main()
