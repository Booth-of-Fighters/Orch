"""省显存的三处改动：星图按真实缩放比例建画布、看板外层不重复模糊、看不见时释放画布。"""
from __future__ import annotations

import re
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import desktop  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()


class StarfieldBackingTest(unittest.TestCase):
    def test_ratio_is_not_rounded_up_to_whole_numbers(self):
        self.assertNotIn("Math.ceil(clamp(devicePixelRatio,1,2))", HTML)
        # 取到 1/8：图集格子 56×24 乘上去仍是整数
        self.assertIn("Math.ceil(clamp(devicePixelRatio,1,2) * 8) / 8", HTML)
        for percent in (100, 110, 125, 150, 175, 200, 250):
            ratio = -(-min(max(percent / 100, 1), 2) * 8 // 1) / 8
            self.assertGreaterEqual(ratio, min(percent / 100, 2))
            self.assertEqual((56 * ratio) % 1, 0)
            self.assertEqual((24 * ratio) % 1, 0)

    def test_canvas_is_released_when_not_visible(self):
        release = re.search(r"function release\(\) \{(.*?)\n  \}", HTML, re.S)
        self.assertIsNotNone(release)
        self.assertIn("canvas.width = canvas.height = 0", release.group(1))
        self.assertIn("atlas.width = atlas.height = 0", release.group(1))
        visibility = re.search(r"function visibility\(\) \{(.*?)\n  \}", HTML, re.S).group(1)
        self.assertIn("release()", visibility)
        self.assertRegex(HTML, r"if \(canvas\.hidden \|\| !visible\(\)\) \{[^}]*release\(\)")   # 关闭模式也释放
        self.assertRegex(HTML, r"function paint\(now, dt\) \{\s*if \(released\) return;")

    def test_stars_are_kept_across_a_release(self):
        # 只有尺寸真的变了（或还没有星星）才重新撒星；只是释放过的话原样重画
        self.assertRegex(HTML, r"if \(resized \|\| !stars\.length\) \{\s*geometryDirty = true;\s*seedStars\(\);")

    def test_shell_hook_and_self_recovery(self):
        self.assertRegex(HTML, r"window\.orchDesk = \{[^}]*windowHidden: flag => starfield\.hostHidden\(flag\)")
        self.assertIn("!hostHidden", HTML)
        self.assertRegex(HTML, r"if \(hostHidden && event\) \{ hostHidden = false; visibility\(\); \}")


class GlassBudgetTest(unittest.TestCase):
    def test_board_container_has_no_blur_of_its_own(self):
        for rule in re.findall(r"([^{}]+)\{[^{}]*backdrop-filter:[^{}]*\}", HTML):
            selectors = [s.strip() for s in rule.split(",")]
            self.assertNotIn(".lanes", selectors, rule.strip()[:80])

    def test_lanes_keep_their_own_blur(self):
        self.assertRegex(HTML, r"\.lane\.glass,\.threads,\.events-panel\{[^}]*backdrop-filter:var\(--work-blur\)")


class FakeWindow:
    def __init__(self, fail=False):
        self.calls, self.fail, self.done = [], fail, threading.Event()

    def evaluate_js(self, script):
        self.calls.append(script)
        self.done.set()
        if self.fail:
            raise RuntimeError("页面还没加载好")


class NotifyWindowHiddenTest(unittest.TestCase):
    def notify(self, window, hidden):
        desktop.Shell._notify_window_hidden(SimpleNamespace(window=window), hidden)

    def test_tells_the_page_and_does_not_block(self):
        for hidden, word in ((True, "true"), (False, "false")):
            window = FakeWindow()
            self.notify(window, hidden)
            self.assertTrue(window.done.wait(2))
            self.assertEqual(len(window.calls), 1)
            self.assertIn(f"window.orchDesk.windowHidden({word})", window.calls[0])
            self.assertTrue(window.calls[0].startswith("window.orchDesk && window.orchDesk.windowHidden && "))

    def test_missing_window_or_failing_page_is_harmless(self):
        self.notify(None, True)
        window = FakeWindow(fail=True)
        self.notify(window, True)
        self.assertTrue(window.done.wait(2))

    def test_hide_show_and_minimize_are_wired(self):
        source = (ROOT / "desktop.py").read_text(encoding="utf-8")
        hide = source[source.index("    def _hide_window(self):"):]
        self.assertIn("self._notify_window_hidden(True)", hide[:400])
        show = source[source.index("    def show_window(self):"):]
        self.assertIn("self._notify_window_hidden(False)", show[:250])
        self.assertIn('getattr(self.window.events, "minimized", None)', source)


class SaverSettingTest(unittest.TestCase):
    def test_backend_accepts_the_setting(self):
        import orch
        self.assertEqual(orch._SETTING_DEFAULTS["vram"], "standard")      # 默认保持原来的观感
        self.assertTrue(orch._valid_setting("vram", "saver"))
        self.assertTrue(orch._valid_setting("vram", "standard"))
        self.assertFalse(orch._valid_setting("vram", "off"))
        self.assertFalse(orch._valid_setting("vram", True))

    def test_settings_dialog_has_the_field(self):
        self.assertRegex(HTML, r'<input type="radio" name="vram" value="standard" checked>')
        self.assertRegex(HTML, r'<input type="radio" name="vram" value="saver">')
        self.assertRegex(HTML, r'vram:"standard"')                       # 页面默认值和后端一致
        self.assertIn('if ("vram" in changes) applyVram(changes.vram);', HTML)
        self.assertIn("applyVram(commander.settings.vram);", HTML)

    def test_saver_only_touches_the_work_layer_and_the_starfield(self):
        rule = re.search(r':root\[data-vram="saver"\]\{([^}]*)\}', HTML).group(1)
        self.assertIn("--work-blur:none", rule)
        self.assertNotIn("--glass-blur", rule)                            # 氛围层（顶栏、播报条、驾驶舱）的模糊不动
        self.assertNotIn("--glass-float-blur", rule)
        self.assertRegex(HTML, r"const backingRatio = \(\) => saver \? 1 : ")
        # 底色调实，弥补没有模糊：两套主题都要有
        self.assertRegex(rule, r"--panel-work:rgba\(18,18,40,\.8\d\)")
        self.assertRegex(HTML, r':root\[data-vram="saver"\]\[data-theme="lumen"\]\{--panel-work:rgba\(249,248,253,\.8\d\)\}')

    def test_changing_only_the_ratio_keeps_the_stars(self):
        self.assertIn("const resized = width !== innerWidth || height !== innerHeight;", HTML)
        self.assertIn("if (resized || released || pixelRatio !== ratio) {", HTML)


class MemoryTargetTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._orig = desktop._set_webview_memory_target
        desktop._set_webview_memory_target = lambda window, low: self.calls.append(low) or True
        self._orig_js = desktop._evaluate_js_async
        desktop._evaluate_js_async = lambda *a, **k: None

    def tearDown(self):
        desktop._set_webview_memory_target = self._orig
        desktop._evaluate_js_async = self._orig_js

    def test_low_when_hidden_normal_when_back(self):
        shell = SimpleNamespace(window=object())
        desktop.Shell._notify_window_hidden(shell, True)
        self.assertEqual((self.calls, shell._memory_low), ([True], True))
        desktop.Shell._notify_window_hidden(shell, False)
        self.assertEqual((self.calls, shell._memory_low), ([True, False], False))

    def test_safety_net_restores_once_when_the_window_is_in_front(self):
        shell = SimpleNamespace(window=object(), _memory_low=True)
        desktop.Shell.restore_memory_target_if_visible(shell, False)      # 不在前台：不动
        self.assertEqual(self.calls, [])
        desktop.Shell.restore_memory_target_if_visible(shell, True)
        desktop.Shell.restore_memory_target_if_visible(shell, True)       # 第二次不重复设
        self.assertEqual((self.calls, shell._memory_low), ([False], False))

    def test_real_function_is_harmless_without_a_webview(self):
        real = self._orig
        self.assertIs(real(None, True), False)
        self.assertIs(real(SimpleNamespace(), True), False)               # 没有 native：不是 pywebview 的窗口
        self.assertIs(real(SimpleNamespace(native=SimpleNamespace(browser=None)), False), False)

    def test_request_is_posted_not_awaited(self):
        source = (ROOT / "desktop.py").read_text(encoding="utf-8")
        body = source[source.index("def _set_webview_memory_target"):source.index("def _same_path")]
        self.assertIn("form.BeginInvoke(Action(apply))", body)            # 投递，不等结果
        self.assertNotIn("form.Invoke(", body)
        self.assertNotIn("evaluate_js", body)


if __name__ == "__main__":
    unittest.main()
