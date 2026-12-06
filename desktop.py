"""orch 桌面外壳：pywebview 原生窗口 + pystray 托盘。

只做外壳：看板页面在 dashboard.html，本地服务与接口在 orch.py。
`import desktop` 没有副作用；窗口、托盘、服务都在 main() 里才启动。
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from functools import wraps
from pathlib import Path

from console import ConsolePool, ConsoleSession, build_external_cmd

DEFAULT_PORT = 8765
MIN_W, MIN_H = 960, 640
DEFAULT_W, DEFAULT_H = 1440, 880
MUTEX_NAME = r"Local\OrchDesktopV1"
BG = "#0D0F14"
IDLE_COLOR = "#3FC8B4"
DECISION_COLOR = "#F2C46D"
APPROVED_COLOR = "#7BD88F"
ERROR_COLOR = "#F06A6A"
TERMINAL_RUN_STATUSES = {"done", "failed", "lost", "stopped"}
APPROVAL_TITLE = "Claude 等你确认操作"
_AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

_MUTEX_HANDLE = None
_INSTANCE_OWNER = False


def _log(msg: str) -> None:
    try:
        print(f"[desktop] {msg}", file=sys.stderr)
    except Exception:
        pass


# ───────────────────────── 纯函数（测试直接调用） ─────────────────────────

def clamp_geometry(geom: dict, work_areas: list[tuple[int, int, int, int]]) -> dict:
    """把窗口尺寸/位置夹到可用工作区；左上角不在任何屏上时回主屏居中。"""
    geom = geom or {}
    try:
        w = int(geom.get("w", DEFAULT_W))
    except (TypeError, ValueError):
        w = DEFAULT_W
    try:
        h = int(geom.get("h", DEFAULT_H))
    except (TypeError, ValueError):
        h = DEFAULT_H
    try:
        x = int(geom.get("x", 0))
    except (TypeError, ValueError):
        x = 0
    try:
        y = int(geom.get("y", 0))
    except (TypeError, ValueError):
        y = 0
    w, h = max(MIN_W, w), max(MIN_H, h)
    areas = [a for a in (work_areas or []) if len(a) == 4]
    if areas:
        left, top, right, bottom = areas[0]
        inside = any(l <= x < r and t <= y < b for l, t, r, b in areas)
        if not inside:
            x = (left + right - w) // 2
            y = (top + bottom - h) // 2
    return {"x": x, "y": y, "w": w, "h": h}


def autostart_command(exe_path) -> str:
    return f'"{exe_path}" --tray'


def _approval_sessions(console: dict | None) -> dict:
    return {key: session for key, session in (console or {}).get("sessions", {}).items()
            if session.get("state") == "awaiting_approval"}


def _session_project_name(session: dict) -> str:
    return Path(session.get("root") or "").name or "未选择项目"


def tray_state(workflow: dict, console: dict | None = None) -> str:
    """托盘图标四态：执行中 > 异常 > 等拍板 > 待命。"""
    if _approval_sessions(console):
        return "decision"
    wf = workflow or {}
    try:
        active = int(wf.get("active_count") or 0)
    except (TypeError, ValueError):
        active = 0
    if active > 0:
        return "busy"
    stage = wf.get("stage")
    if stage == "error":
        return "error"
    if stage in ("waiting_decision", "approved", "changes_requested"):
        return "decision"
    return "idle"


def tray_detail(workflow: dict, console: dict | None = None) -> str:
    """按托盘四态返回悬停提示，可通过 workflow['project'] 附上项目名。"""
    pending = next(iter(_approval_sessions(console).values()), None)
    if pending is not None:
        return f"orch · {APPROVAL_TITLE}（{_session_project_name(pending)}）"
    wf = workflow or {}
    state = tray_state(wf)
    if state == "busy":
        count = int(wf["active_count"])
        project = wf.get("project") or "未选择项目"
        return f"orch · {count} 项执行中（{project}）"
    if state == "decision":
        return {
            "approved": "orch · 审查通过，可以合并",
            "changes_requested": "orch · 审查提出修改意见，等你查看",
        }.get(wf.get("stage"), "orch · 两份方案已就位，等你拍板")
    if state == "error":
        return "orch · 有任务执行受挫，点此查看日志"
    return "orch · 待命中"


def _took(rec: dict) -> str:
    """「，用时 6 分 24 秒」；算不出来就返回空串。"""
    try:
        start = dt.datetime.fromisoformat(str(rec.get("started") or rec.get("created")))
        end = dt.datetime.fromisoformat(str(rec.get("ended")))
        secs = int((end - start).total_seconds())
    except (TypeError, ValueError):
        return ""
    if secs < 0:
        return ""
    if secs < 60:
        return f"，用时 {secs} 秒"
    if secs < 3600:
        return f"，用时 {secs // 60} 分 {secs % 60} 秒"
    return f"，用时 {secs // 3600} 小时 {secs % 3600 // 60} 分"


def _is_acceptance(rec: dict) -> bool:
    """和 orch.classify_run 里「验收」的判断保持一致。"""
    if rec.get("kind") != "run":
        return False
    title = str(rec.get("title") or "")
    return str(rec.get("out") or "").startswith("reviews/") or "验收" in title or "accept" in title.lower()


def notify_events(runs: list[dict], seen: set, project: str, done: bool = True) -> list[tuple[str, str]]:
    """通知四类事：方案就位 / 审查结论 / 失败或失联 / 任务完成（派活交回、验收做完）。同一个 run 只返回一次。

    done=False 时不通知「任务完成」这一类（agents.toml 的 notify_done = false）。
    """
    out: list[tuple[str, str]] = []
    name = str(project or "")
    prefix = f"{name} · " if name else ""
    for rec in runs or []:
        rid = str(rec.get("id") or "")
        if not rid or rid in seen:
            continue
        status = rec.get("status")
        kind = rec.get("kind")
        title = str(rec.get("title") or "")
        if kind == "plan" and status == "done":
            out.append(("两份方案已就位，等你拍板",
                        f"{prefix}副指挥已完成并列方案，请回指挥台拍板。"))
        elif kind == "review" and status == "done" and rec.get("verdict") in ("APPROVE", "REQUEST_CHANGES"):
            branch = str(rec.get("branch") or "")
            br = f"{branch} " if branch else ""
            try:
                rnd = int(rec.get("round") or 1)
            except (TypeError, ValueError):
                rnd = 1
            if rec.get("verdict") == "APPROVE":
                out.append(("审查通过，可以合并 (๑•̀ㅂ•́)و✧",
                            f"{prefix}{br}第 {rnd} 轮审查通过。"))
            else:
                out.append(("审查提出修改意见",
                            f"{prefix}{br}需要返工，请回指挥台查看审查意见。"))
        elif status in ("failed", "lost") and not rec.get("handed_to"):
            who = str(rec.get("agent") or "agent")
            if status == "lost":
                body = f"{prefix}「{title}」进程失联，请回指挥台查看日志。"
            else:
                body = f"{prefix}「{title}」退出异常，请回指挥台查看日志。"
            out.append((f"{who} 执行受挫", body))
        elif done and kind == "dispatch" and status == "done":
            who = str(rec.get("agent") or "agent")
            receipt = rec.get("receipt_status")
            if receipt == "partial":
                out.append((f"{who} 只完成了一部分", f"{prefix}「{title}」有没做完的部分，回执里写了原因。"))
            elif receipt == "blocked":
                out.append((f"{who} 卡住了", f"{prefix}「{title}」没法继续，回执里写了原因。"))
            elif rec.get("warning"):
                # orch 在收尾时写的提醒：没写回执，或回执不是合法的 JSON
                out.append((f"{who} 结束了，但回执有问题", f"{prefix}「{title}」：{rec['warning']}。可能没做完，请回指挥台看日志。"))
            else:
                out.append((f"{who} 交付了", f"{prefix}「{title}」已完成{_took(rec)}，等你验收。"))
        elif done and status == "done" and _is_acceptance(rec):
            who = str(rec.get("agent") or "agent")
            out.append((f"{who} 验收完了", f"{prefix}「{title}」已做完{_took(rec)}，结论在报告里。"))
        else:
            continue
        seen.add(rid)
    return out


def _brand_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assets" / "brand" / name


def _legacy_tray_image(state: str, color: str):
    """品牌底图不可用时，保留原来的几何标和状态点。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    base = "#E8E6E1"
    draw.rounded_rectangle((6, 4, 54, 52), radius=13, outline=base, width=4)
    draw.ellipse((19, 13, 41, 35), outline=base, width=4)
    draw.line((30, 35, 30, 45), fill=base, width=4)
    draw.line((22, 45, 38, 45), fill=base, width=4)
    if state != "idle":
        dot = color or IDLE_COLOR
        if state == "error":
            dot = ERROR_COLOR
        draw.ellipse((40, 40, 62, 62), fill=dot, outline=BG, width=3)
    return img


def _tint_tray_lights(img, arc_color: str, dot_color: str | None = None):
    from PIL import ImageColor

    arc = ImageColor.getrgb(arc_color)
    dots = ImageColor.getrgb(dot_color) if dot_color else None
    # build/gen_icon.py 的四枚星点色；宽容少量缩放混色。
    dot_palette = ((224, 122, 85), (201, 195, 240), (155, 123, 255), (62, 111, 219))
    pixels = img.load()
    for y in range(img.height):
        for x in range(img.width):
            r, g, b, a = pixels[x, y]
            if not a:
                continue
            accent = None
            if dots and any(abs(r - dr) + abs(g - dg) + abs(b - db) <= 36 for dr, dg, db in dot_palette):
                accent = dots
            elif abs(r - 239) + abs(g - 197) + abs(b - 141) <= 40:
                accent = arc
            if accent:
                peak = max(r, g, b)
                pixels[x, y] = (*(round(channel * peak / 255) for channel in accent), a)


def make_tray_image(state: str, color: str):
    """合成 64×64 RGBA 品牌徽章与托盘状态角标。"""
    from PIL import Image, ImageDraw, ImageEnhance

    try:
        with Image.open(_brand_path("tray-base.png")) as base:
            img = base.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return _legacy_tray_image(state, color)

    if state == "idle":
        _tint_tray_lights(img, "#A0DCD5")
        return img
    draw = ImageDraw.Draw(img)
    ink = "#F5E6C8"
    if state == "busy":
        accent = color or IDLE_COLOR
        _tint_tray_lights(img, accent, accent)
        draw.ellipse((34, 34, 63, 63), fill=accent, outline=BG, width=4)
        draw.polygon(((43, 40), (57, 48), (43, 57)), fill=ink, outline=BG, width=2)
    elif state == "decision":
        accent = (color or DECISION_COLOR).upper()
        if accent == APPROVED_COLOR:
            mark = ((36, 49), (44, 57), (59, 40))
            draw.line(mark, fill=BG, width=12, joint="curve")
            draw.line(mark, fill=accent, width=6, joint="curve")
        elif accent == ERROR_COLOR:
            draw.rounded_rectangle((42, 33, 56, 54), radius=4, fill=BG)
            draw.rounded_rectangle((46, 36, 52, 51), radius=2, fill=accent)
            draw.ellipse((43, 52, 55, 63), fill=BG)
            draw.ellipse((46, 55, 52, 61), fill=accent)
        else:
            draw.polygon(((48, 32), (63, 48), (48, 63), (33, 48)), fill=DECISION_COLOR, outline=BG, width=4)
    elif state == "error":
        img = ImageEnhance.Brightness(img).enhance(.65)
        draw = ImageDraw.Draw(img)
        draw.ellipse((34, 34, 63, 63), fill=ERROR_COLOR, outline=BG, width=4)
        cross = (((43, 43), (54, 54)), ((54, 43), (43, 54)))
        for fill, width in ((BG, 8), (ink, 4)):
            for mark in cross:
                draw.line(mark, fill=fill, width=width)
    return img


# ───────────────────────── Windows 小工具 ─────────────────────────

def _work_areas() -> list[tuple[int, int, int, int]]:
    """所有显示器的工作区，主屏排第一。"""
    if os.name != "nt":
        return [(0, 0, 1920, 1040)]
    import ctypes

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT),
                    ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]

    areas: list[tuple[int, int, int, int, bool]] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.POINTER(RECT), ctypes.c_void_p)

    def callback(hmon, hdc, lprc, data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcWork
            areas.append((r.left, r.top, r.right, r.bottom, bool(info.dwFlags & 1)))
        return 1

    try:
        user32.EnumDisplayMonitors(None, None, proc(callback), None)
    except Exception:
        areas = []
    if not areas:
        return [(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))]
    areas.sort(key=lambda a: (not a[4], a[0], a[1]))
    return [(a[0], a[1], a[2], a[3]) for a in areas]


def _hwnd_matches_pid(hwnd: int) -> bool:
    import ctypes

    user32 = ctypes.windll.user32
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return pid.value == os.getpid()


def _find_hwnd(window) -> int | None:
    """先从 pywebview 的 native 句柄拿，拿不到再按进程 + 标题找。"""
    native = getattr(window, "native", None)
    for attr in ("Handle", "handle"):
        try:
            h = getattr(native, attr, None)
            if h is not None:
                return int(h.ToInt64()) if hasattr(h, "ToInt64") else int(h)
        except Exception:
            continue
    if os.name != "nt":
        return None
    import ctypes

    user32 = ctypes.windll.user32
    try:
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.FindWindowW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        title = str(getattr(window, "title", "") or "")
        if title:
            h = user32.FindWindowW(None, title)
            if h:
                return int(h)
    except Exception:
        pass
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd, data):
        if user32.IsWindowVisible(hwnd) and _hwnd_matches_pid(int(hwnd)):
            found.append(int(hwnd))
        return 1

    try:
        user32.EnumWindows(proc(callback), None)
    except Exception:
        return None
    return found[0] if found else None


def _apply_dark_titlebar(hwnd: int | None, color: str = BG) -> None:
    if os.name != "nt" or not hwnd:
        return
    try:
        import ctypes

        dwm = ctypes.windll.dwmapi
        on = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(on), ctypes.sizeof(on))
        rgb = color.lstrip("#")
        if len(rgb) == 6:
            r, g, b = int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16)
            value = ctypes.c_int(b << 16 | g << 8 | r)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35,
                                      ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def _apply_window_icon(hwnd: int | None) -> list[int]:
    if os.name != "nt" or not hwnd:
        return []
    path = _brand_path("orch.ico")
    if not path.is_file():
        return []
    import ctypes

    user32 = ctypes.windll.user32
    load = user32.LoadImageW
    load.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                     ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    load.restype = ctypes.c_void_p
    send = user32.SendMessageW
    send.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
    send.restype = ctypes.c_ssize_t
    image_icon, lr_loadfromfile, wm_seticon = 1, 0x0010, 0x0080
    icons = []
    # ICON_SMALL / ICON_BIG，尺寸取 Windows 的小图标与标准图标度量。
    for kind, x_metric, y_metric in ((0, 49, 50), (1, 11, 12)):
        icon = load(None, str(path), image_icon, user32.GetSystemMetrics(x_metric),
                    user32.GetSystemMetrics(y_metric), lr_loadfromfile)
        if icon:
            send(hwnd, wm_seticon, kind, icon)
            icons.append(icon)
    return icons


def _foreground_is(hwnd: int | None) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes

        return int(ctypes.windll.user32.GetForegroundWindow()) == int(hwnd)
    except Exception:
        return False


def _post_json(url: str, payload: dict, timeout: float = 2.0) -> dict | None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"X-Orch": "1", "X-Orch-Client": "desktop",
                                          "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8") or "null")


def _evaluate_js_async(window, script: str, name: str = "orch-js") -> None:
    """在另一条线程里让页面执行一段脚本，不等结果。

    pywebview 的 evaluate_js 要等窗口线程把结果送回来。closing 事件的回调本身就跑在窗口线程上，
    在那里直接调用等于自己等自己：脚本已经发给页面（对话框会弹出来），窗口线程却永远卡在等待上。
    凡是可能在窗口线程上执行的地方，都走这里。
    """
    if window is None:
        return

    def run():
        try:
            window.evaluate_js(script)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True, name=name).start()


_memory_target_warned = False


PAGE_REPLY_TIMEOUT = 4.0      # 向页面取值最多等几秒


def _evaluate_js_wait(window, script: str, timeout: float | None = None, name: str = "orch-js"):
    """向页面取值，最多等 timeout 秒；到点没回话返回 None。

    pywebview 的 evaluate_js 没有时限：页面卡住、或者渲染进程崩了，它就一直等下去，调用它的线程
    （托盘线程、退出流程）也跟着卡住。这里放到守护线程里去取，自己只等有限的时间。
    """
    if window is None:
        return None
    box, done = [], threading.Event()

    def run():
        try:
            box.append(window.evaluate_js(script))
        except Exception as exc:
            _log(f"页面脚本执行失败（{name}）：{exc}")
        finally:
            done.set()

    threading.Thread(target=run, daemon=True, name=name).start()
    limit = PAGE_REPLY_TIMEOUT if timeout is None else timeout
    if not done.wait(limit):
        _log(f"页面 {limit:g} 秒没有回应（{name}）")
        return None
    return box[0] if box else None


def _exit_watchdog(code: int, grace: float = 8.0, hard_exit=os._exit) -> None:
    """窗口都关了、收尾也做完了，保证进程真的退出。

    pywebview 把函数返回值送回页面用的线程不是守护线程，而且没有时限：页面已经没了、或渲染进程崩了，
    这种线程会一直等下去，Python 解释器就一直等它，进程退不掉。进程不退，单实例的互斥量也不释放，
    下次启动会以为 orch 还开着、去找那个已经没有窗口的进程，结果就是打不开。
    这里留几秒给正常收尾，到点还没退就强制结束。派出去的后台 agent 是独立进程，不受影响。
    """
    def kill():
        time.sleep(max(0.0, grace))
        hard_exit(code)

    threading.Thread(target=kill, daemon=True, name="orch-exit-watchdog").start()


def _window_pinned(window) -> bool:
    """窗口现在是不是置顶的。优先看我们自己记的那一笔（_set_window_on_top 记的），没有再问 pywebview。"""
    mark = getattr(window, "_orch_pinned", None)
    if mark is not None:
        return bool(mark)
    try:
        return bool(window.on_top)
    except Exception:
        return False


def _set_window_on_top(window, pinned: bool) -> None:
    """把窗口设成置顶 / 取消置顶。

    不能直接写 window.on_top = …：pywebview 在 Windows 上会从「调用它的那个线程」直接去改窗口的 TopMost
    （别的窗口操作——显示、隐藏、最小化、移动、改大小——它都会先切回窗口线程，唯独这个没有）。
    我们是在页面的 js_api 调用线程、或本机 HTTP 钩子的线程里调的，跨线程改窗口会让程序卡死或崩掉。
    这里自己用 BeginInvoke 把这一下投递到窗口线程，不等结果，所以也不会卡住调用方。
    """
    pinned = bool(pinned)
    try:
        window._orch_pinned = pinned
    except Exception:
        pass
    form = getattr(window, "native", None) if os.name == "nt" else None
    if form is None:                       # 不是 Windows，或者窗口还没建出来：交给 pywebview（这时它不会碰窗口线程）
        try:
            window.on_top = pinned
        except Exception as exc:
            _log(f"置顶切换失败：{exc}")
        return
    try:
        import clr  # noqa: F401  pythonnet；pywebview 已经加载过
        from System import Action

        def apply():
            try:
                form.TopMost = pinned
            except Exception as exc:       # 在窗口线程里抛出去会弹未处理异常，必须就地吞掉
                _log(f"置顶切换失败：{exc}")

        form.BeginInvoke(Action(apply))
    except Exception as exc:
        _log(f"置顶切换没能交给窗口线程：{exc}")


def _set_webview_memory_target(window, low: bool) -> bool:
    """窗口看不见时请 WebView2 把内存占用目标调低，回来时调回正常。返回这次有没有把请求交出去。

    走的是 WebView2 自己的 MemoryUsageTargetLevel（微软文档：尽力而为，脚本照常运行；
    回到前台时要由应用自己调回 Normal）。要穿过 pywebview 去拿底层控件，拿不到、版本不支持、
    设置失败都只记一次日志，不影响别的功能。用 BeginInvoke 投递到窗口线程，不等结果，所以不会卡住调用方。
    """
    global _memory_target_warned
    if os.name != "nt" or window is None:
        return False
    try:
        form = getattr(window, "native", None)
        control = getattr(getattr(form, "browser", None), "webview", None)
        if form is None or control is None:
            return False
        import clr  # noqa: F401  pythonnet；pywebview 已经加载过，这里只是保证下面两行能导入
        from System import Action
        from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level

        def apply():
            global _memory_target_warned
            try:
                core = control.CoreWebView2
                if core is not None:
                    core.MemoryUsageTargetLevel = Level.Low if low else Level.Normal
            except Exception as exc:       # 在窗口线程里抛出去会弹未处理异常，必须就地吞掉
                if not _memory_target_warned:
                    _memory_target_warned = True
                    _log(f"调整 WebView2 内存目标失败：{exc}")

        form.BeginInvoke(Action(apply))
        return True
    except Exception as exc:
        if not _memory_target_warned:
            _memory_target_warned = True
            _log(f"调整 WebView2 内存目标失败：{exc}")
        return False


def _same_path(a, b) -> bool:
    try:
        return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(os.path.normpath(str(b)))
    except Exception:
        return False


# ───────────────────────── 桌面外壳 ─────────────────────────

class Api:
    """暴露给页面的 window.pywebview.api.*。"""

    def __init__(self, shell: "Shell"):
        self._shell = shell
        self._bridge = threading.local()

    def _bind_window(self, window, *, commander=False):
        # The shared Api has an independent terminal selection for each calling window.
        target = [None]

        def bind(method):
            @wraps(method)
            def call(*args):
                self._bridge.target = target
                try:
                    return method(*args)
                finally:
                    del self._bridge.target
            return call

        window.expose(*(bind(method) for method in (
            self.console_start, self.console_write, self.console_resize,
            self.console_poll, self.console_stop, self.console_restart,
        )))
        if commander:
            def toggle_pin():
                return self._shell.toggle_pin(window)

            window.expose(toggle_pin)

    def _terminal_ctx(self):
        binding = getattr(self._bridge, "target", None)
        if binding is None:
            return self._shell.current_ctx()
        if binding[0] is None:
            binding[0] = self._shell.current_ctx()
        return binding[0]

    def _terminal_session(self):
        return self._shell.console_for(self._terminal_ctx())

    def pick_folder(self):
        try:
            import webview

            win = self._shell.window or (webview.windows[0] if webview.windows else None)
            if win is None:
                return None
            start = ""
            ctx = self._shell.current_ctx()
            if ctx is not None:
                start = str(ctx.root)
            picked = win.create_file_dialog(webview.FOLDER_DIALOG, directory=start)
            if not picked:
                return None
            return str(picked[0])
        except Exception as exc:
            _log(f"pick_folder 失败：{exc}")
            return None

    def open_in_browser(self):
        self._shell.open_in_browser()
        return True

    def copy_url(self):
        return self._shell.url

    def reveal(self, path):
        try:
            p = Path(str(path))
            if p.is_dir():
                os.startfile(str(p))
            else:
                subprocess.Popen(["explorer", "/select,", str(p)])
            return True
        except Exception as exc:
            _log(f"reveal 失败：{exc}")
            return False

    def open_file(self, path):
        try:
            os.startfile(str(path))
            return True
        except Exception as exc:
            _log(f"open_file 失败：{exc}")
            return False

    def close_choice(self, choice, remember=False):
        self._shell.close_choice(str(choice), bool(remember))
        return True

    def quit(self):
        self._shell.quit()
        return True

    def toggle_pin(self):
        return self._shell.toggle_pin()

    def console_start(self, project_id=None, resume=None):
        ctx = self._shell.current_ctx()
        if project_id is not None and self._shell.state is not None:
            if ctx is None or project_id != self._shell.orch.project_id(ctx.root):
                ctx = self._shell.state.ctx_for(project_id)
        result = self._shell.start_console(ctx, resume)
        binding = getattr(self._bridge, "target", None)
        if result["ok"] and binding is not None:
            binding[0] = ctx
        return result

    def console_write(self, data):
        _, session = self._terminal_session()
        if self._shell.quitting or not isinstance(data, str) or session is None or not session.alive():
            return False
        try:
            session.write(data)
        except (EOFError, OSError):
            return False
        return True

    def console_resize(self, cols, rows):
        _, session = self._terminal_session()
        if session is None or any(type(n) is not int or not 1 <= n <= 32767 for n in (cols, rows)):
            return False
        try:
            session.resize(cols, rows)
        except (EOFError, OSError):
            return False
        return True

    def console_poll(self, since, wait_ms=400):
        project_id, session = self._terminal_session()
        available, reason = self._shell.console_pool.available(self._shell.chat_mode()
                                                               or getattr(session, "kind", "") == "chat")
        data, seq, state = "", 0, "exited"
        if session is not None:
            cursor = max(0, since) if type(since) is int else 0
            timeout = min(max(0, wait_ms), int(threading.TIMEOUT_MAX * 1000)) / 1000 if type(wait_ms) is int else 0
            data, seq = session._poll(cursor, timeout)
            state = session.state()
        return {"data": data, "seq": seq, "state": state, "project_id": project_id,
                "available": available, "reason": reason,
                "kind": getattr(session, "kind", "terminal") if session is not None else ""}

    # ── 聊天模式 ──────────────────────────────────────────────
    # 和终端一样只走这条窗口内部通道：没有能发消息或回答确认的 HTTP 接口。
    def _chat_session(self):
        project_id, session = self._terminal_session()
        if session is None or getattr(session, "kind", "") != "chat":
            return project_id, None
        return project_id, session

    def chat_poll(self, since, wait_ms=800):
        project_id, session = self._chat_session()
        if session is None:
            return {"chat": False, "events": [], "seq": 0, "reset": False, "state": "exited",
                    "project_id": project_id}
        cursor = max(0, since) if type(since) is int else 0
        timeout = min(max(0, wait_ms), 5000) / 1000 if type(wait_ms) is int else 0
        events, seq, reset = session.events_since(cursor, timeout)
        return {"chat": True, "events": events, "seq": seq, "reset": reset, "state": session.state(),
                "project_id": project_id}

    def chat_send(self, text):
        _, session = self._chat_session()
        if self._shell.quitting or session is None or not isinstance(text, str) or len(text) > 200_000:
            return False
        return session.send(text)

    def chat_decide(self, request_id, allow, message="", answers=None):
        """用户在窗口里点了「允许这一次」或「拒绝」，或回答了 Claude 的提问。"""
        _, session = self._chat_session()
        if self._shell.quitting or session is None or not isinstance(request_id, str) or type(allow) is not bool:
            return False
        if not isinstance(message, str) or len(message) > 2000:
            return False
        if answers is not None and not isinstance(answers, dict):
            return False
        return session.decide(request_id, allow, message, answers)

    def chat_interrupt(self):
        _, session = self._chat_session()
        return bool(session is not None and session.interrupt())

    def console_stop(self):
        with self._shell._console_lock:
            project_id, session = self._terminal_session()
            if session is None:
                return False
            self._shell.console_pool.stop(project_id)
            return not session.alive()

    def console_restart(self, resume=False):
        with self._shell._console_lock:
            ctx = self._terminal_ctx()
            if ctx is not None:
                self._shell.console_pool.stop(self._shell.orch.project_id(ctx.root))
            return self._shell.start_console(ctx, resume)

    def console_external(self):
        return self._shell.external_console(self._shell.current_ctx())

    def open_console_window(self):
        return self._shell.open_console_window()

    def dock_console_window(self):
        return self._shell.dock_console_window()


class Shell:
    def __init__(self, orch, root: str | None, *, tray_only: bool = False):
        self.orch = orch
        self.root = root
        self.app = orch.AppState()
        self.state = None
        self.server = None
        self.port = DEFAULT_PORT
        self.url = ""
        self.window = None
        self.console_window = None
        self.tray_only = tray_only
        self.tray = None
        self.console_pool = ConsolePool()
        self._console_lock = threading.RLock()
        self._external_opened: set[str] = set()
        self._console_window_lock = threading.Lock()
        self.api = Api(self)
        self.quitting = False
        self.owns_instance = False
        self.seen: set = set()
        self.hwnd: int | None = None
        self._window_icons: list[int] = []
        self._geometry_saved = 0.0
        self._title = ""
        self._console_title = ""

    # ── 项目 ──
    def current_ctx(self):
        try:
            return self.state.ctx if self.state is not None else None
        except Exception:
            return None

    def project_name(self) -> str:
        ctx = self.current_ctx()
        if ctx is None:
            return ""
        try:
            return ctx.root.name
        except Exception:
            return ""

    def _initial_ctx(self):
        orch = self.orch
        root = self.root
        if root:
            p = Path(root).expanduser()
            if p.is_dir():
                return orch.Ctx(p)
        if self.app.settings()["restore_last_project"]:
            try:
                saved = self.app.data.get("active_project")
                if saved and (Path(saved) / "agents.toml").is_file():
                    return orch.Ctx(Path(saved))
            except (OSError, TypeError, ValueError):
                pass
        try:
            cwd = Path.cwd()
            if (cwd / "agents.toml").is_file():
                return orch.Ctx(cwd)
        except Exception:
            pass
        return None

    def console_for(self, ctx):
        if ctx is None:
            return None, None
        key = self.orch.project_id(ctx.root)
        return key, self.console_pool.get(key)

    def console_summary(self) -> dict:
        available, _ = self.console_pool.available(self.chat_mode())
        return {"available": available, "sessions": self.console_pool.summary()}

    def chat_mode(self) -> bool:
        """指挥席是聊天界面还是内置终端。改设置后，对下一次启动的会话生效。"""
        try:
            return self.app.settings().get("launch_claude") == "chat"
        except Exception:
            return False

    def start_console(self, ctx, resume=None) -> dict:
        with self._console_lock:
            if self.quitting or ctx is None or not (ctx.root / "agents.toml").is_file():
                return {"ok": False, "reason": "请先打开项目"}
            chat = self.chat_mode()
            available, reason = self.console_pool.available(chat)
            if not available:
                return {"ok": False, "reason": reason}
            if resume is None:
                resume = self.app.settings()["console_resume"]
            try:
                session = self.console_pool.start(self.orch.project_id(ctx.root), str(ctx.root), resume, chat)
            except Exception as exc:
                _log(f"启动 Claude 失败：{exc}")
                return {"ok": False, "reason": f"启动 Claude 失败：{exc}"}
            return {"ok": True, "project_id": session.project_id}

    def external_console(self, ctx, *, automatic: bool = False) -> dict:
        with self._console_lock:
            if self.quitting or ctx is None or not (ctx.root / "agents.toml").is_file():
                return {"ok": False, "reason": "请先打开项目"}
            key = self.orch.project_id(ctx.root)
            if automatic and key in self._external_opened:
                return {"ok": True}
            claude = shutil.which("claude")
            if not claude:
                return {"ok": False, "reason": "找不到 claude 命令"}
            root = str(ctx.root)
            wt = shutil.which("wt.exe")
            command = build_external_cmd(root, claude, wt)
            env = None
            if not wt or Path(claude).suffix.lower() in (".cmd", ".bat"):
                # PowerShell can invoke an npm shim or an executable whose path contains spaces.
                script = "& '" + claude.replace("'", "''") + "'"
                encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
                if wt:
                    command[3:] = ["powershell.exe", "-NoExit", "-EncodedCommand", encoded]
                else:
                    command[-2:] = ["-EncodedCommand", encoded]
                    # cmd expands the variable exactly once and receives the quoted directory.
                    env = {**os.environ, "ORCH_CLAUDE_ROOT": f'"{root}"'}
                    command[5] = "%ORCH_CLAUDE_ROOT%"
            try:
                subprocess.Popen(command, cwd=root, env=env,
                                 creationflags=self.orch.CREATE_NO_WINDOW if os.name == "nt" else 0)
            except OSError as exc:
                _log(f"打开外部终端失败：{exc}")
                return {"ok": False, "reason": f"打开外部终端失败：{exc}"}
            self._external_opened.add(key)
            return {"ok": True}

    def _project_opened(self, ctx):
        if ctx is None or ctx.root.name.casefold() == "demo-project" or self.current_ctx() is not ctx:
            return
        settings = self.app.settings()
        if settings["launch_claude"] in ("chat", "embedded"):
            self.start_console(ctx, settings["console_resume"])
        elif settings["launch_claude"] == "external":
            self.external_console(ctx, automatic=True)

    def _settings_changed(self, settings):
        if not self.orch.is_frozen() or os.name != "nt":
            _log("源码运行时跳过系统开机自启设置")
            return
        import winreg

        try:
            if settings["autostart_tray"]:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "Orch", 0, winreg.REG_SZ, autostart_command(sys.executable))
            else:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, "Orch")
        except FileNotFoundError:
            if settings["autostart_tray"]:
                raise

    def preferred_port(self) -> int:
        try:
            port = int(self.app.data.get("preferred_port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        return port if 1 <= port <= 65535 else DEFAULT_PORT

    # ── 启动 ──
    def start(self) -> int:
        import webview

        ctx = self._initial_ctx()
        self.state = self.orch.DashboardState(ctx, mode="desktop", app=self.app)
        self.state.hooks["focus"] = self._focus_hook
        self.state.hooks["mode"] = self._mode_hook
        self.state.hooks["console_summary"] = self.console_summary
        self.state.hooks["project_opened"] = self._project_opened
        self.state.hooks["settings_changed"] = self._settings_changed
        if not self.tray_only and ctx is not None and (ctx.root / "agents.toml").is_file():
            self.app._touch_project(ctx.root, activate=True)
        try:
            self._take_over_web_dashboard(self.preferred_port())
            self.server, self.port = self.orch.start_server(self.state, self.preferred_port())
        except Exception as exc:
            _log(f"本地服务启动失败：{exc}")
            return 1
        self.state.port = self.port
        self.url = f"http://127.0.0.1:{self.port}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self._write_instance()

        geom = clamp_geometry(self.app.data.get("window") or {}, _work_areas())
        win_state = self.app.data.get("window") or {}
        title = self._window_title()
        self.window = webview.create_window(
            title, self.url, js_api=self.api,
            width=geom["w"], height=geom["h"], x=geom["x"], y=geom["y"],
            min_size=(MIN_W, MIN_H), background_color=BG,
            maximized=bool(win_state.get("maximized")),
            on_top=bool(win_state.get("pinned")),
            hidden=self.tray_only,
        )
        self.api._bind_window(self.window)
        self.window.events.loaded += self._on_loaded
        self.window.events.closing += self._on_closing
        self.window.events.moved += self._on_geometry_event
        self.window.events.resized += self._on_geometry_event
        self.window.events.maximized += self._on_geometry_event
        self.window.events.restored += self._on_geometry_event
        # 老版本 pywebview 没有 minimized 事件；没有就只靠页面自己的可见性判断。
        minimized = getattr(self.window.events, "minimized", None)
        if minimized is not None:
            minimized += lambda *args: self._notify_window_hidden(True)
        self.window.events.restored += lambda *args: self._notify_window_hidden(False)

        self._start_tray()
        try:
            webview.start(gui="edgechromium", func=self._after_start)
        except Exception as exc:
            _log(f"WebView2 启动失败：{exc}")
            self._fallback_browser(exc)
        return 0

    def _take_over_web_dashboard(self, port: int):
        """端口上是网页版 orch 看板（比如 CLI 自动拉起的）→ 请它退出，把端口让给桌面版。"""
        info = self.orch.probe_orch(port)
        if not info or info.get("mode") != "web":
            return
        try:
            _post_json(f"http://127.0.0.1:{port}/api/shutdown", {})
        except Exception as exc:
            _log(f"接管网页版看板失败：{exc}")
            return
        for _ in range(30):  # 最多等 3 秒端口空出来
            if self.orch.probe_orch(port, timeout=0.2) is None:
                time.sleep(0.2)  # 再等一下，让监听 socket 真正关掉
                return
            time.sleep(0.1)

    def _after_start(self):
        threading.Thread(target=self._apply_titlebar_loop, daemon=True).start()
        if not self.tray_only:
            self._project_opened(self.current_ctx())

    def _apply_titlebar_loop(self):
        for _ in range(50):
            if self.window is None:
                return
            hwnd = _find_hwnd(self.window)
            if hwnd:
                self.hwnd = hwnd
                _apply_dark_titlebar(hwnd)
                try:
                    self._window_icons = _apply_window_icon(hwnd)
                except Exception as exc:
                    _log(f"设置窗口图标失败：{exc}")
                return
            time.sleep(0.2)

    def _on_loaded(self, *args):
        if self.hwnd is None:
            self.hwnd = _find_hwnd(self.window)
        _apply_dark_titlebar(self.hwnd)

    # ── 单实例 / 实例文件 ──
    def _instance_file(self) -> Path:
        return self.orch.app_dir() / "instance.json"

    def _write_instance(self):
        try:
            path = self._instance_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"pid": os.getpid(), "port": self.port}), encoding="utf-8")
            tmp.replace(path)
            self.owns_instance = True
            global _INSTANCE_OWNER
            _INSTANCE_OWNER = True
        except Exception as exc:
            _log(f"写 instance.json 失败：{exc}")

    def _remove_instance(self):
        if not self.owns_instance:
            return
        try:
            self._instance_file().unlink()
        except FileNotFoundError:
            pass
        except Exception as exc:
            _log(f"删 instance.json 失败：{exc}")

    # ── 窗口 ──
    def _window_title(self) -> str:
        name = self.project_name()
        return f"orch · {name}" if name else "orch"

    def _console_window_title(self) -> str:
        name = self.project_name()
        return f"orch · 指挥席（{name}）" if name else "orch · 指挥席"

    def _sync_title(self):
        title = self._window_title()
        if self.window is not None and title != self._title:
            self._title = title
            try:
                self.window.set_title(title)
            except Exception:
                pass
        window = self.console_window
        if window is not None:
            title = self._console_window_title()
            if title != self._console_title:
                try:
                    window.set_title(title)
                except Exception:
                    pass
                else:
                    if window is self.console_window:
                        self._console_title = title

    def show_window(self):
        self._show_window(self.window, self.hwnd)
        self._sync_title()
        self._notify_window_hidden(False)

    def _notify_window_hidden(self, hidden: bool):
        """告诉页面主窗口看不见了（或回来了），页面据此释放或重建星图画布。

        不指望 WebView2 自己的可见性事件一定会到。放在线程里跑，不挡住关窗和托盘的操作；
        页面还没加载好或调用失败都不要紧，页面收到真实输入时会自己恢复。
        """
        script = ("window.orchDesk && window.orchDesk.windowHidden && "
                  f"window.orchDesk.windowHidden({'true' if hidden else 'false'})")
        _evaluate_js_async(self.window, script, "orch-window-visibility")
        self._memory_low = _set_webview_memory_target(self.window, hidden) and hidden

    def restore_memory_target_if_visible(self, focused: bool):
        """保险：窗口已经在前台，内存目标却还是低档（某条显示窗口的路径没通知到）时调回来。"""
        if focused and getattr(self, "_memory_low", False):
            self._memory_low = False
            _set_webview_memory_target(self.window, False)
            _evaluate_js_async(self.window, "window.orchDesk && window.orchDesk.windowHidden && "
                               "window.orchDesk.windowHidden(false)", "orch-window-visibility")

    def _show_window(self, window, hwnd=None):
        if window is None:
            return
        try:
            window.show()
        except Exception:
            pass
        hwnd = hwnd or _find_hwnd(window)
        if hwnd and os.name == "nt":
            try:
                import ctypes

                user32 = ctypes.windll.user32
                user32.ShowWindow(ctypes.c_void_p(hwnd), 9)
                user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
            except Exception:
                pass

    def open_console_window(self):
        with self._console_window_lock:
            if self.quitting or self.window is None or not self.url:
                return False
            window = self.console_window
            if window is None:
                try:
                    import webview

                    title = self._console_window_title()
                    window = webview.create_window(title, self.url + "?view=commander",
                                                   js_api=self.api, width=520, height=680,
                                                   min_size=(400, 480), background_color=BG)
                except Exception as exc:
                    _log(f"打开独立指挥席失败：{exc}")
                    return False
                if window is None:
                    return False
                self.api._bind_window(window, commander=True)
                self._console_title = title
                self.console_window = window
                window.events.closed += lambda: self._console_window_closed(window)
                return True
        self._show_window(window)
        return True

    def _console_window_closed(self, window):
        with self._console_window_lock:
            if window is not self.console_window:
                return
            self.console_window = None
        if not self.quitting:
            self.show_window()
            # 这个回调跑在 pywebview 的事件线程里（不是守护线程），在这里等页面回话，页面卡住时进程就退不掉
            _evaluate_js_async(self.window, "window.dispatchEvent(new StorageEvent('storage', {key: 'orch.commanderDock'}))",
                               "orch-commander-dock")

    def dock_console_window(self):
        window = self.console_window
        if window is not None:
            window.destroy()
        else:
            self.show_window()
        return True

    def _hide_window(self):
        if self.window is not None:
            try:
                self.window.hide()
            except Exception as exc:
                _log(f"隐藏窗口失败：{exc}")
            else:
                self._notify_window_hidden(True)

    def open_in_browser(self):
        try:
            webbrowser.open(self.url)
        except Exception as exc:
            _log(f"打开浏览器失败：{exc}")

    def toggle_pin(self, window=None) -> bool:
        persist = window is None
        if persist:
            window = self.window
        if window is None:
            return False
        pinned = not _window_pinned(window)
        _set_window_on_top(window, pinned)
        if persist:
            try:
                win = self.app.data.setdefault("window", {})
                win["pinned"] = pinned
                self.app.save()
            except Exception:
                pass
        return pinned

    def _focus_hook(self, path=None, run_id=None):
        if path:
            try:
                self.state.switch(path)
            except Exception:
                pass
        self.show_window()
        if run_id and self.window is not None:
            _evaluate_js_async(self.window, "window.orchOpenRun && window.orchOpenRun(%s)" % json.dumps(str(run_id)),
                               "orch-open-run")
        return {"ok": True}

    def _mode_hook(self, payload):
        payload = payload or {}
        result = {"pinned": _window_pinned(self.window) if self.window is not None else False}
        if "pinned" in payload and self.window is not None:
            _set_window_on_top(self.window, bool(payload["pinned"]))
            result["pinned"] = _window_pinned(self.window)
            try:
                win = self.app.data.setdefault("window", {})
                win["pinned"] = result["pinned"]
                self.app.save()
            except Exception:
                pass
        return result

    # ── 关闭与退出 ──
    def _active_count(self) -> int:
        ctx = self.current_ctx()
        if ctx is None:
            return 0
        try:
            return sum(1 for run in ctx.list_runs()
                       if str(run.get("status") or "") in ("queued", "running"))
        except Exception:
            return 0

    def request_quit(self):
        """有后台任务或活跃 Claude 会话时，先询问再退出。"""
        count = self._active_count()
        consoles = self._active_console_count()
        if (count or consoles) and self.window is not None:
            self.show_window()
            description = ""
            if consoles and count:
                description = (f"当前有 {count} 项后台任务在跑，且 {consoles} 个项目里还有活跃的 Claude 会话。"
                               "退出后，后台派出的 agent 会继续完成，内置 Claude 会话会优雅结束"
                               "（下次可用「继续上次对话」接上）。")
            elif consoles:
                description = (f"当前有 {consoles} 个活跃的 Claude 会话，退出后将优雅结束。"
                               "对话记录已由 Claude Code 保存，下次可继续。")
            # 页面卡住时不能一直等：到点没回话，就按「页面里的确认框没打开」处理，走下面的原生对话框
            opened = _evaluate_js_wait(self.window, f"""(() => {{
                const ui = window.orchDesk;
                if (!ui || typeof ui.askQuit !== 'function') return false;
                ui.askQuit({count}, {consoles});
                const description = document.getElementById('quit-desc');
                if ({consoles} && description) description.textContent = {json.dumps(description)};
                return true;
            }})()""", name="orch-ask-quit")
            if opened:
                return
            if consoles:
                try:
                    if not self.window.create_confirmation_dialog("退出 orch？", description):
                        return
                except Exception as exc:
                    _log(f"退出确认失败：{exc}")
                    return
        self.quit()

    def _active_console_count(self) -> int:
        return sum(item["alive"] for item in self.console_pool.summary().values())

    def _on_closing(self, *args):
        if self.quitting:
            self._save_geometry()
            return True
        behavior = str(self.app.data.get("close_behavior") or "ask")
        self._save_geometry()
        if behavior == "tray":
            self._hide_window()
            return False
        if behavior == "quit":
            # 一律交给 request_quit 在别的线程里做，这里先不关窗：
            # · 数后台任务要读盘、数 Claude 会话要拿会话池的锁（停会话时那把锁会被占住几秒），都不该在窗口线程上做；
            # · 原来「没有任务就在这里把 quitting 置上、直接放行」会跳过 quit() 的收尾：独立指挥席窗口开着时，
            #   主窗口关了它还在，托盘里的「退出」又因为 quitting 已经是真而什么都不做。
            threading.Thread(target=self.request_quit, daemon=True, name="orch-quit").start()
            return False
        # 这个回调跑在窗口线程上，不能在这里等页面的返回值（见 _evaluate_js_async 的说明）。
        _evaluate_js_async(self.window, "window.orchDesk && window.orchDesk.askClose()", "orch-ask-close")
        return False

    def close_choice(self, choice: str, remember: bool):
        if choice not in ("tray", "quit"):
            return
        if remember:
            try:
                self.app.data["close_behavior"] = choice
                self.app.save()
            except Exception:
                pass
        if choice == "tray":
            self._hide_window()
        else:
            self.request_quit()

    def quit(self):
        with self._console_lock:
            if self.quitting:
                return
            self.quitting = True
        self.console_pool.shutdown_all(3.0)
        self._save_geometry()
        if self.tray is not None:
            self.tray.stop()
        if self.console_window is not None:
            try:
                self.console_window.destroy()
            except Exception:
                pass
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
        threading.Thread(target=self._stop_server, daemon=True).start()

    def _stop_server(self):
        try:
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
        except Exception:
            pass

    # ── 窗口状态 ──
    def _save_geometry(self):
        if self.window is None:
            return
        try:
            x, y = int(self.window.x), int(self.window.y)
            w, h = int(self.window.width), int(self.window.height)
        except Exception:
            return
        if x < -10000 or y < -10000 or w < 200 or h < 200:
            return
        try:
            win = self.app.data.setdefault("window", {})
            win.update({"x": x, "y": y, "w": w, "h": h,
                        "maximized": bool(self.window.maximized)})
            self.app.save()
            self._geometry_saved = time.time()
        except Exception:
            pass

    def _on_geometry_event(self, *args):
        if time.time() - self._geometry_saved < 3:
            return
        self._save_geometry()

    # ── 托盘 ──
    def _start_tray(self):
        try:
            import pystray
        except Exception as exc:
            _log(f"pystray 不可用，跳过托盘：{exc}")
            return
        try:
            self.tray = Tray(self, pystray)
            self.tray.start()
        except Exception as exc:
            _log(f"托盘启动失败：{exc}")
            self.tray = None

    def _fallback_browser(self, exc: Exception):
        notice = "需要 Microsoft Edge WebView2 才能显示窗口。已在浏览器里打开看板。"
        if not self.tray_only:
            _log(notice)
            self.open_in_browser()
        if self.tray is not None and not self.tray_only:
            try:
                self.tray.set_notice(notice)
            except Exception:
                pass
        elif self.tray is None:
            _log("托盘也不可用，按 Ctrl+C 退出")
        try:
            while not self.quitting:
                time.sleep(0.5)
        except KeyboardInterrupt:
            self.quit()

    # ── 清理 ──
    def cleanup(self):
        with self._console_lock:
            self.quitting = True
            self.console_pool.shutdown_all(3.0)
        self._save_geometry()
        if self._window_icons:
            import ctypes

            for icon in self._window_icons:
                ctypes.windll.user32.DestroyIcon(ctypes.c_void_p(icon))
        self._window_icons.clear()
        if self.tray is not None:
            self.tray.stop()
        self._stop_server()
        self._remove_instance()


class Tray:
    """pystray 托盘跑在子线程；主线程留给 pywebview。"""

    def __init__(self, shell: Shell, pystray):
        self.shell = shell
        self.pystray = pystray
        self.icon = None
        self.notice = ""
        self.seen: set = set()
        self._seen_root = ""
        self._stop = threading.Event()
        self._image_state = ""
        self._color = ""
        self._approval_notified: set[tuple[str, float | None]] = set()
        self._approval_notice_root = None

    def start(self):
        pystray = self.pystray
        self._prime_seen(self.shell.current_ctx())
        self.icon = pystray.Icon("orch", make_tray_image("idle", IDLE_COLOR),
                                 tray_detail({}), menu=self._menu())
        self._bind_notification_click()
        threading.Thread(target=self.icon.run, daemon=True, name="orch-tray").start()
        threading.Thread(target=self._loop, daemon=True, name="orch-tray-loop").start()

    def _prime_seen(self, ctx):
        """把当前项目已有的终态 run 记为已通知，避免启动/切换时补发历史通知。"""
        if ctx is None:
            return
        try:
            root = str(ctx.root)
            runs = ctx.list_runs()
        except (Exception, SystemExit) as exc:
            _log(f"托盘通知基线读取失败：{exc}")
            return
        for rec in runs or []:
            rid = str(rec.get("id") or "")
            if rid and rec.get("status") in TERMINAL_RUN_STATUSES:
                self.seen.add(rid)
        self._seen_root = root

    def stop(self):
        self._stop.set()
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass

    def set_notice(self, text: str):
        self.notice = text
        if self.icon is not None:
            try:
                self.icon.title = text
                self._approval_notice_root = None
                self.icon.notify(text, "orch")
            except Exception:
                pass

    def _menu(self):
        pystray = self.pystray
        shell = self.shell
        port = shell.port
        items = [
            pystray.MenuItem("打开指挥台", lambda: shell.show_window(), default=True),
            pystray.MenuItem("打开独立指挥席", lambda: shell.open_console_window()),
            pystray.MenuItem(f"在终端打开 Claude（{shell.project_name() or '未选择项目'}）",
                             lambda: shell.api.console_external(), enabled=shell.current_ctx() is not None),
            pystray.MenuItem(f"在浏览器打开 (:{port})", lambda: shell.open_in_browser()),
            pystray.MenuItem("切换项目", pystray.Menu(*self._project_items())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出 orch", lambda: shell.request_quit()),
        ]
        return pystray.Menu(*items)

    def _bind_notification_click(self):
        if os.name != "nt" or not hasattr(self.icon, "_message_handlers"):
            return
        try:
            from pystray._util.win32 import WM_NOTIFY
        except ImportError:
            return

        handlers = self.icon._message_handlers
        original = handlers.get(WM_NOTIFY)
        if original is None:
            return

        def on_notify(wparam, lparam):
            # Win32 NIN_BALLOONUSERCLICK, delivered through pystray's icon callback.
            root = self._approval_notice_root
            if (lparam & 0xFFFF) == 0x405 and root:
                threading.Thread(target=self._open_approval, args=(root,), daemon=True).start()
            else:
                original(wparam, lparam)

        handlers[WM_NOTIFY] = on_notify

    def _open_approval(self, root):
        shell = self.shell
        if shell.quitting:
            return
        existing = shell.console_window
        ctx = shell.current_ctx()
        if ctx is None or not _same_path(ctx.root, root):
            try:
                if not shell.state.switch(root).get("ok"):
                    return
            except (OSError, RuntimeError, ValueError) as exc:
                _log(f"打开待确认项目失败：{exc}")
                return
        if shell.open_console_window():
            if existing is not None and existing is shell.console_window:
                # A notification is an explicit switch, including from a locked commander window.
                shell.api._bind_window(existing, commander=True)
                existing.load_url(shell.url + "?view=commander")
        else:
            shell.show_window()

    def _notify_approval(self, pending, focused) -> bool:
        waiting = {(key, session.get("started_at")): session for key, session in pending.items()}
        self._approval_notified.intersection_update(waiting)
        if focused:
            return False
        for episode, session in waiting.items():
            if episode in self._approval_notified:
                continue
            name = _session_project_name(session)
            self._approval_notice_root = session.get("root")
            try:
                self.icon.notify(f"{name} · 指挥席里有待批准的步骤，点此返回确认。", APPROVAL_TITLE)
            except Exception:
                self._approval_notice_root = None
                return False
            self._approval_notified.add(episode)
            return True
        return False

    def _project_items(self):
        pystray = self.pystray
        shell = self.shell
        try:
            recent = shell.app.recent()
        except Exception:
            recent = []
        ctx = shell.current_ctx()
        current = str(ctx.root) if ctx is not None else ""
        items = []
        for item in recent[:5]:
            path = str(item.get("path") or "")
            name = str(item.get("name") or Path(path).name or path)
            item_checked = _same_path(path, current)

            # pystray 要求回调最多 2 个参数（icon, item），用工厂函数把 path 关进闭包
            def make_action(p):
                return lambda icon, entry: self._switch(p)

            action = make_action(path)
            items.append(pystray.MenuItem(
                name, action, checked=(lambda item, c=item_checked: c),
                enabled=bool(item.get("valid", True)),
            ))
        if not items:
            items.append(pystray.MenuItem("（还没有项目）", None, enabled=False))
        return items

    def _switch(self, path: str):
        shell = self.shell
        try:
            _post_json(f"http://127.0.0.1:{shell.port}/api/projects/switch", {"path": path})
        except Exception as exc:
            _log(f"托盘切换项目失败：{exc}")
        shell.show_window()

    def _workflow(self, ctx):
        try:
            runs = ctx.list_runs()
            return self.shell.orch.compute_workflow(
                ctx.agents(), runs, ctx.cfg.get("settings", {}),
                dt.datetime.now().astimezone())
        except (Exception, SystemExit):
            return {}

    def _loop(self):
        while not self._stop.wait(2.0):
            try:
                self._tick()
            except (Exception, SystemExit) as exc:
                _log(f"托盘刷新失败：{exc}")

    def _tick(self):
        shell = self.shell
        if shell.quitting:
            return
        ctx = shell.current_ctx()
        root = str(ctx.root) if ctx is not None else ""
        if root != self._seen_root:
            if ctx is None:
                self._seen_root = ""
            else:
                self._prime_seen(ctx)
        wf = self._workflow(ctx) if ctx is not None else {}
        console = shell.console_summary()
        pending = _approval_sessions(console)
        state = tray_state(wf, console)
        color = IDLE_COLOR
        if state == "busy":
            try:
                active = [r for r in ctx.list_runs() if r.get("status") in ("queued", "running")]
                if active:
                    agent = active[0].get("agent") or ""
                    configured = ctx.agents().get(agent) or getattr(self.shell.orch, "INTERNAL_AGENTS", {}).get(agent)
                    color = shell.orch.agent_color(agent, configured)
            except (Exception, SystemExit):
                pass
        elif state == "decision":
            color = DECISION_COLOR if pending else {
                "approved": APPROVED_COLOR, "changes_requested": ERROR_COLOR,
            }.get(wf.get("stage"), DECISION_COLOR)
        elif state == "error":
            color = ERROR_COLOR
        if (state, color) != (self._image_state, self._color):
            self._image_state, self._color = state, color
            image = make_tray_image(state, color)
            try:
                self.icon.icon = image
            except Exception:
                pass
        name = shell.project_name()
        tip = tray_detail({**wf, "project": name}, console)
        self.notice = tip
        try:
            self.icon.title = tip
        except Exception:
            pass
        shell._sync_title()
        try:
            self.icon.menu = self._menu()
            self.icon.update_menu()
        except Exception:
            pass
        focused = _foreground_is(shell.hwnd)
        shell.restore_memory_target_if_visible(focused)
        if shell.console_window is not None and not focused:
            focused = _foreground_is(_find_hwnd(shell.console_window))
        if self._notify_approval(pending, focused):
            return
        if ctx is not None and not pending:
            runs = ctx.list_runs()
            try:
                want_done = bool(ctx.setting("notify_done", True))
            except (Exception, SystemExit):
                want_done = True
            events = notify_events(runs, self.seen, name, done=want_done)
            if events:
                if not (focused and getattr(shell.window, "visible", True)):
                    for title, body in events:
                        try:
                            self._approval_notice_root = None
                            self.icon.notify(body, title)
                        except Exception:
                            pass


# ───────────────────────── 入口 ─────────────────────────

def _parse(argv: list[str]):
    parser = argparse.ArgumentParser(prog="orch-desk", add_help=True,
                                     description="orch 桌面指挥台")
    parser.add_argument("--root", default=None, help="项目目录")
    parser.add_argument("--smoke", action="store_true", help="起服务并确认 /api/runtime 后退出")
    parser.add_argument("--tray", action="store_true", help="在系统托盘启动")
    parser.add_argument("--console-selftest", action="store_true", help="验证内置终端能启动并读取输出")
    return parser.parse_args(argv)


def _smoke(orch, root: str | None) -> int:
    for name in ("DashboardState", "start_server", "Ctx", "AppState", "probe_orch"):
        if not hasattr(orch, name):
            print(f"[desktop] orch.{name} 还没实现，冒烟测试无法进行（等 desktop-core）",
                  file=sys.stderr)
            return 2
    ctx = None
    try:
        if root:
            ctx = orch.Ctx(Path(root))
        elif (Path.cwd() / "agents.toml").is_file():
            ctx = orch.Ctx(Path.cwd())
        else:
            saved = orch.AppState().data.get("active_project")
            if saved and Path(str(saved)).is_dir():
                ctx = orch.Ctx(Path(str(saved)))
    except Exception as exc:
        print(f"[desktop] 项目解析失败：{exc}", file=sys.stderr)
        return 1
    server = None
    try:
        state = orch.DashboardState(ctx, mode="desktop", app=orch.AppState())
        server, port = orch.start_server(state, DEFAULT_PORT)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{port}/"
        deadline = time.time() + 30
        while time.time() < deadline:
            if orch.probe_orch(port, timeout=1.0) is not None:
                print(f"orch desktop smoke ok: {url}")
                return 0
            time.sleep(0.2)
        print("[desktop] 服务已启动，但 /api/runtime 在 30 秒内没有就绪", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[desktop] 冒烟测试失败：{exc}", file=sys.stderr)
        return 1
    finally:
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass


def _focus_existing(orch, root: str | None) -> int:
    path = Path(orch.app_dir()) / "instance.json"
    payload = {"path": str(root) if root else None}
    for _ in range(20):
        try:
            port = int(json.loads(path.read_text(encoding="utf-8")).get("port"))
        except Exception:
            time.sleep(0.25)
            continue
        try:
            _post_json(f"http://127.0.0.1:{port}/api/window/focus", payload)
            return 0
        except Exception:
            time.sleep(0.25)
    _log("已有实例在运行，但没能唤回窗口")
    return 0


def _chat_selftest() -> int:
    """聊天通道自检：用一段 PowerShell 冒充 Claude，只回握手那一句。验证打包后管道、编码和读取线程都通。"""
    import base64

    from chat import ChatSession

    script = ("$line = [Console]::In.ReadLine(); $req = $line | ConvertFrom-Json; "
              "$reply = @{type='control_response'; response=@{subtype='success'; request_id=$req.request_id; "
              "response=@{}}} | ConvertTo-Json -Compress -Depth 5; "
              "[Console]::Out.WriteLine($reply); [Console]::Out.Flush(); [Console]::In.ReadLine() | Out-Null")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    session = ChatSession("selftest", str(Path.cwd()),
                          ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded])
    try:
        session.start()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            state = session.state()
            if state == "ready":
                return 0
            if state == "exited":
                break
            time.sleep(0.05)
        _log("聊天通道自检失败：没有完成握手")
    except Exception as exc:
        _log(f"聊天通道自检失败：{exc}")
    finally:
        session.stop(timeout=1)
    return 1


def _console_selftest() -> int:
    session = ConsoleSession("selftest", str(Path.cwd()), ["cmd", "/c", "echo orch-pty-ok"])
    try:
        session.start()
        deadline = time.monotonic() + 10
        seq = 0
        while (remaining := deadline - time.monotonic()) > 0:
            _, seq = session._poll(seq, remaining)
            if "orch-pty-ok" in session.buffer.since(0)[0]:
                return _chat_selftest()
            if session._reader_done.is_set():
                break
        _log("内置终端自检失败：未读回 orch-pty-ok")
    except Exception as exc:
        _log(f"内置终端自检失败：{exc}")
    finally:
        session.stop(timeout=0.5)
    return 1


def _acquire_mutex():
    global _MUTEX_HANDLE
    if os.name != "nt":
        return True, False
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        err = ctypes.get_last_error()
        if not handle:
            _log(f"CreateMutexW 失败（错误码 {err}）")
            return False, False
        _MUTEX_HANDLE = handle
        if err == 183:  # ERROR_ALREADY_EXISTS
            return True, True
        return True, False
    except Exception as exc:
        _log(f"单实例检查失败：{exc}")
        return True, False


def main(root: str | None = None, argv: list[str] | None = None) -> int:
    args = _parse(list(sys.argv[1:] if argv is None else argv))
    root = root or args.root
    if args.console_selftest:
        return _console_selftest()
    import orch

    if args.smoke:
        return _smoke(orch, root)

    ok, already = _acquire_mutex()
    if not ok:
        return 1
    if already:
        return 0 if args.tray else _focus_existing(orch, root)

    shell = Shell(orch, root, tray_only=args.tray)
    code = 1
    try:
        code = shell.start()
        return code
    except Exception as exc:
        _log(f"启动失败：{exc}")
        return 1
    finally:
        shell.cleanup()
        _exit_watchdog(code if isinstance(code, int) else 1)


if __name__ == "__main__":
    sys.exit(main())
