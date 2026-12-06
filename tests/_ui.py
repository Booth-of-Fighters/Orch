"""界面源码读取助手（规范：plans/2026-12-06-v07-spec.md §7.1）。

0.7 把 dashboard.html 拆成 ui/ 下的多个文件。静态测试统一用 ui_source() 取界面源码：
按 ui/index.html 里 <link rel="stylesheet"> 和 <script src> 的出现顺序，把 CSS 包进 <style>、JS 包进 <script>
拼回一整段文本，所以原来针对单文件写的正则（例如 <style[^>]*>(.*?)</style>）照样能用。
还没拆分时返回 dashboard.html 本身。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"

_ASSET = re.compile(r'<link\b[^>]*\bhref="(?:/ui/)?([^"]+\.css)"[^>]*>|<script\b[^>]*\bsrc="(?:/ui/)?([^"]+\.js)"[^>]*>\s*</script>')


@lru_cache(maxsize=1)
def ui_source() -> str:
    index = UI / "index.html"
    if not index.is_file():
        return (ROOT / "dashboard.html").read_text(encoding="utf-8")
    html = index.read_text(encoding="utf-8")

    def inline(match: re.Match) -> str:
        css, js = match.group(1), match.group(2)
        path = UI / (css or js)
        if not path.is_file():
            return match.group(0)
        text = path.read_text(encoding="utf-8")
        return f"<style>\n{text}\n</style>" if css else f"<script>\n{text}\n</script>"

    return _ASSET.sub(inline, html)


def ui_files() -> list[Path]:
    """ui/ 下所有源码文件（拆分后才有）。"""
    if not UI.is_dir():
        return []
    return sorted(p for p in UI.rglob("*") if p.suffix in (".html", ".css", ".js"))
