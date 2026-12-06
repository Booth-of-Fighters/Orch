"""orch 0.6 界面静态验收（规范：plans/2026-12-06-v06-spec.md §1 §2.2 §3 前端）。

只检查能从源码确定的契约；视觉效果由截图验收。
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()
CSS = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", HTML, re.S))


class TestThemeAndFont(unittest.TestCase):
    def test_two_themes(self):
        self.assertRegex(HTML, r'<html[^>]*data-theme="twilight"')
        self.assertIn('[data-theme="lumen"]', CSS)

    def test_not_pure_dark_any_more(self):
        self.assertNotIn("--stage-bg:#0A0C12", CSS.replace(" ", ""))

    def test_exo2_local_only(self):
        self.assertIn("@font-face", CSS)
        self.assertIn("Exo 2", CSS)
        self.assertIn("/assets/fonts/Exo2-Variable.woff2", CSS)
        self.assertIn("unicode-range", CSS)
        for host in ("fonts.googleapis.com", "fonts.gstatic.com", "cdn.jsdelivr", "unpkg.com"):
            self.assertNotIn(host, HTML)

    def test_font_files_exist(self):
        self.assertTrue((ROOT / "assets/fonts/Exo2-Variable.woff2").is_file())
        self.assertTrue((ROOT / "assets/fonts/OFL.txt").is_file())


class TestStarfield(unittest.TestCase):
    def test_canvas(self):
        self.assertRegex(HTML, r'<canvas[^>]*id="starfield"[^>]*aria-hidden="true"|<canvas[^>]*aria-hidden="true"[^>]*id="starfield"')

    def test_power_guards(self):
        self.assertIn("visibilitychange", HTML)
        self.assertIn("prefers-reduced-motion", HTML)
        self.assertIn("drawImage", HTML)          # 离屏图集贴图


class TestMotionRules(unittest.TestCase):
    def test_no_transition_all(self):
        self.assertIsNone(re.search(r"transition\s*:\s*all\b", CSS))

    def test_reduced_motion_block(self):
        self.assertRegex(CSS, r"@media\s*\(prefers-reduced-motion:\s*reduce\)")


class TestUninstalledBay(unittest.TestCase):
    def test_copy_and_states(self):
        self.assertIn("尚未安装Agent", HTML)
        self.assertIn("点击自动安装", HTML)
        self.assertIn("一键安装", HTML)
        for state in ("uninstalled", "installing", "install_failed"):
            self.assertIn(state, HTML)
        self.assertIn("安装未完成", HTML)
        self.assertIn("重试安装", HTML)

    def test_neon_triangle_svg(self):
        self.assertRegex(HTML, r'class="[^"]*neon-tri[^"]*"')
        self.assertIn("#FF4D7D", HTML)

    def test_install_api_used(self):
        self.assertIn("/api/install", HTML)


class TestEnvCheck(unittest.TestCase):
    def test_env_bar(self):
        self.assertIn("环境自检", HTML)
        self.assertIn("全部安装", HTML)
        self.assertNotIn("乐团点名", HTML)


class TestAutoModelUI(unittest.TestCase):
    def test_settings_controls(self):
        self.assertIn("自动按任务大小选模型", HTML)
        self.assertRegex(HTML, r'name="auto_model"')
        self.assertRegex(HTML, r'name="theme"')
        self.assertRegex(HTML, r'name="starfield"')
        self.assertIn("晨曦星穹", HTML)
        self.assertIn("暮色星穹", HTML)

    def test_tier_badge(self):
        self.assertIn("tier_from", HTML)
        self.assertIn("tier-badge", HTML)


if __name__ == "__main__":
    unittest.main()
