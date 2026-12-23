#!/usr/bin/env python3
"""orch — 多 agent 小总控（macOS / Windows / Linux）

用 Claude Code 当主控，通过本程序调用 Gemini CLI、Codex CLI(DeepSeek) 等命令行 agent，
所有运行都记录在 .orch/ 里，并提供一个本地网页看板实时查看。

只用 Python 标准库，需要 Python 3.11+。

常用：
  python orch.py init                         # 在项目根目录初始化
  python orch.py doctor                       # 检查各个 CLI 装好没有
  python orch.py dashboard                    # 打开看板 http://127.0.0.1:8765
  python orch.py plan "需求描述" --bg          # 让 Gemini 独立出方案
  python orch.py dispatch tasks/xxx.md        # 派活（后台）：后端优先 Codex，额度不够交给 DeepSeek
  python orch.py quota                        # 看各 agent 的额度
  python orch.py review                       # 让 Claude (Opus 5) 审查当前分支（最多 2 轮）
  python orch.py run gemini "随便问点什么"      # 通用调用
  python orch.py status / logs <id> / wait <id> / stop <id>
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import csv
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import zlib
from contextlib import ExitStack, contextmanager, redirect_stdout
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if sys.version_info < (3, 11):
    sys.exit("orch 需要 Python 3.11 以上 (｡•́︿•̀｡)  当前版本: " + sys.version.split()[0])
import tomllib  # noqa: E402
import procs  # noqa: E402
import roles  # noqa: E402


def resource_path(name: str) -> Path:
    """随程序一起分发的文件：源码运行时在 orch.py 旁边，打包后在 PyInstaller 的资源目录里。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


try:
    APP_VERSION = resource_path("VERSION").read_text(encoding="utf-8").strip() or "0.4.0"
except (OSError, UnicodeError):
    APP_VERSION = "0.4.0"

IS_WIN = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
ACTIVE = ("queued", "running")
FINISHED = ("done", "failed", "stopped", "lost")
CHARACTERS = {"claude": ["claude", "claude-review"], "chatgpt": ["codex", "chatgpt"],
              "gemini": ["gemini"], "deepseek": ["deepseek"]}
ARCHIVE_BATCH = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{3}")
CHARACTER_ASSET = re.compile(
    r"/assets/characters/(claude|chatgpt|gemini|deepseek)/(idle|working|done|failed)\.(webp|png)"
)
BRAND_ASSET = re.compile(r"/assets/brand/((?:icon-(?:16|32|64|256)|tray-base)\.png|orch\.ico)")
FONT_ASSET = re.compile(r"/assets/fonts/([\w.-]+\.(woff2|txt))")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ───────────────────────── 默认文件内容 ─────────────────────────

DEFAULT_AGENTS_TOML = """\
# orch 的 agent 配置。每个 [agents.<名字>] 是一个可以调用的 agent。
# cmd   : 要执行的命令（列表写法，不经过 shell）。任务内容怎么传给 agent：
#         - 默认通过 stdin 传进去
#         - cmd 里写了 {prompt_file}：换成任务文件的路径（agent 自己去读），不再用 stdin
#         - cmd 里写了 {prompt}：直接换成任务全文（任务很长时不推荐，尤其是 Windows）
# label : 看板上显示的名字      role : 一句话说明它负责什么
# env   : （可选）额外的环境变量，例如 env = { NO_COLOR = "1" }
# 改完后运行  python orch.py doctor  检查。

[settings]
dashboard_port = 8765
max_review_rounds = 2      # 每个分支最多自动审查几轮
default_dispatch_to = "codex"   # 分道里没配 default 时才用它
default_plan_agent = "gemini"
default_review_agent = "claude-review"
commander = "claude"
quota_cooldown_minutes = 60   # 非 Codex 的 agent 报额度错误后，多久内不再派给它
quota_threshold = 100         # Codex 5 小时 / 每周额度用到这个百分比就先不派给它
auto_dashboard = true        # 调用 agent 时看板没开就自动在后台拉起来
skills_index = "{builtin_skills}"   # 随 orch 分发的 skills 索引
# notify_done = false            # 桌面版在任务完成时不弹通知（失败、方案就位、审查结论的通知不受影响）

# 分道：派活单里写「类型：复杂 / 简单 / 调研」（或 dispatch --lane），按顺序挑第一个已安装且额度够的；
# 运行中额度用完，orch 会把同一张派活单自动交给下一个。没写类型的走 default 这条道。
# 特殊写法："@commander" = 交还主控 Claude 在自己的会话里做；"gemini+deepseek" = 两人并行各做一份。
[settings.lanes]
# 平时优先 ChatGPT (Codex)。它未安装或额度不够时走下一项。
complex = ["codex", "@commander"]          # 大方向决定、复杂逻辑 → 主控 Claude
simple = ["codex", "deepseek"]             # 重复性、逻辑简单的代码 → DeepSeek
research = ["codex", "gemini+deepseek"]    # 上网查询调研 → Gemini 和 DeepSeek 并行
backend = ["codex", "@commander"]          # 旧写法「后端 / 前端」按复杂处理
frontend = ["codex", "@commander"]
default = ["codex", "@commander"]          # 派活单没写类型时按复杂处理

[agents.claude]
label = "Claude"
role = "总指挥：大框架 · 审美设计 · 验收"
color = "#E07A55"
cmd = ["claude", "-p"]

[agents.gemini]
label = "Gemini (Antigravity)"
role = "副指挥：设计灵感 · 文案润色 · 并列方案 · 验收"
color = "#9B7BFF"
# Gemini CLI 已不支持用 Google 账号登录，改用 Antigravity CLI (agy) 的 headless 模式。
# agy 从参数读任务，所以用 {prompt_file}：orch 会换成任务文件路径，让它自己去读。
cmd = ["agy", "-p", "Read the file {prompt_file} and carry out the task described in it."]

[agents.deepseek]
label = "DeepSeek"
role = "后备：调研 + 简单重复代码（Codex 额度不够时）"
color = "#3E6FDB"
# 通过 DeepSeek Harness (dsh) 的 headless 模式调用：做完一个任务就退出。
# {prompt_file} 会被换成任务文件路径，让 dsh 自己去读。模型在 dsh 自己的配置里选。
# {builtin_dsh_patch} 会换成随 orch 分发的 DeepSeek 配置补丁路径。
cmd = ["dsh", "--profile", "headless", "--patch", "{builtin_dsh_patch}", "Read the file {prompt_file} and carry out the task described in it."]

[agents.codex]
label = "ChatGPT (Codex)"
role = "执行：所有派活优先（用 ChatGPT 账号额度）"
color = "#C9C3F0"
# 运行 codex login 登录。"-" 表示从 stdin 读任务。
# 默认使用 Codex CLI 的模型。需要指定时，在 exec 后加 "-m", "<模型名>"。
cmd = ["codex", "exec", "-s", "workspace-write", "--color", "never", "-"]
quota_probe = "codex"   # 派活前读 ~/.codex/sessions 里最近的额度快照，用完了就直接跳到下一个

# 自动选模型的自定义档位。启用此表会整体覆盖内置档位参数。
# [agents.codex.tiers]
# light = ["-c", 'model_reasoning_effort="low"']
# standard = ["-c", 'model_reasoning_effort="medium"']
# heavy = ["-c", 'model_reasoning_effort="high"']

[agents.claude-review]
label = "Claude Review"
role = "审查 PR（只读）"
color = "#C9694A"
# 使用 Claude CLI 默认模型。diff 从 stdin 传入。
# 只给 Read/Grep/Glob（只读），不加载 MCP 和 skills 列表，effort 用 medium，不存会话。
cmd = ["claude", "-p", "--effort", "medium",
       "--tools", "Read,Grep,Glob", "--strict-mcp-config", "--disable-slash-commands",
       "--no-session-persistence"]

# ── API key：只用来在看板的「账号与额度」里查余额 ──
# orch 不保存 key，只读这里写的环境变量名。不写这一节时默认只有 DeepSeek。
# [providers.deepseek]
# label = "DeepSeek"
# key_env = "DEEPSEEK_API_KEY"
# balance = "deepseek"         # 余额查询方式，目前只支持 deepseek
#
# [providers.xai]
# label = "Grok"
# key_env = "XAI_API_KEY"       # 没写 balance 的只显示配没配
"""

TASK_TEMPLATE = """\
# 派活单：<标题>

类型：复杂   <!-- 可选复杂、简单或调研。优先派给 Codex。Codex 未安装或额度不够时，复杂交还主控，简单交给 DeepSeek，调研由 Gemini 和 DeepSeek 并行。 -->
档位：标准   <!-- 轻 / 中 / 重。开了「自动按任务大小选模型」时由 Claude 填，判定规则见 skills/orch-conductor -->

<!-- 写派活单时省 token 的规矩（写完可删掉这段注释）：
     - 一张派活单只交一件成块的东西（例如一章、一个模块），不要串好几件。
     - 要参考的范例只贴关键片段或写成要点，不要让它整读长文件。
     - 验证合成一条命令，写在「验收标准」里，让它最后跑一次。 -->

## 背景
（为什么要做，1~3 句话）

## 要做什么
-

## 接口（必须严格遵守）
```
函数签名 / API 路径 / 请求和返回的数据结构
```

## 设计规范
- 填写 `{builtin_skills}` 索引中用到的 skill，例如 `design-ui`。纯后端任务写「不涉及」。
- 偏离规范的地方要在回执 notes 里写理由

## 不要做
- 只改这张单需要的文件；和别的单并行时不要碰对方的文件
-

## 验收标准
- [ ] 测试命令：`pytest tests/test_xxx.py`，全部通过
- [ ]

## 相关文件
-
"""

CLAUDE_SECTION = """\
<!-- orch:start -->
## 多 agent 工作流（用 orch 调度）

分工：
- **Claude（总指挥）**：搭大框架，负责审美和设计，定接口和验收标准，最后验收。
- **Gemini（副指挥）**：提供设计灵感、润色文案，独立出一份并列方案；参与验收。
- **ChatGPT / Codex（执行·优先）**：用 Codex CLI 的默认模型和已登录账号，所有派活优先给它。
- **Codex 未安装或额度不够时的分工**：Claude 负责大方向决定和复杂逻辑的编程（自己做，不派活）；Gemini 和 DeepSeek 负责上网查询调研（并行各做一份）；DeepSeek 负责重复性、逻辑简单的代码。
- **用户（裁定）**：在 Claude 和 Gemini 的两份方案里拍板。

其他 agent 都通过 `python orch.py ...` 调用（在项目根目录执行）。
用户会在网页看板（`python orch.py dashboard`）上实时看每个 agent 在做什么。

### 流程
1. 用户说出需求 → Claude 读代码（装了 Nowledge Mem 的话，先按下面「记忆」一节查一遍以前的决定），写大框架方案（架构 + 视觉/交互设计）到 `plans/<日期>-claude.md`。
2. 同时运行 `python orch.py plan "<需求的完整描述>" --bg`，让 Gemini 独立出并列方案（侧重设计灵感和文案），
   再用 `python orch.py wait <id>` 等结果（输出在 `plans/` 里）。
3. 把两份整理成 `plans/<日期>-options.md`：方案 A（Claude）和方案 B（Gemini）并排对比，
   列出关键差异和各自的取舍，可以附 Claude 的推荐。然后**停下来，等用户裁定**（不要自己合并）。
4. 裁定后，Claude 写定设计规范、接口和验收标准（能自动化的先写成会失败的测试），
   照 `tasks/_TEMPLATE.md` 写派活单 `tasks/<名字>.md`，开头写明 `类型：复杂`、`类型：简单` 或 `类型：调研`。
   开了自动选模型时，派活单必须写档位和一句理由（规则见内置 skill `orch-conductor`）。
5. `python orch.py dispatch tasks/<名字>.md` 默认在后台派活，再用 `python orch.py wait <id>` 等结果。按 `agents.toml` 的 `[settings.lanes]` 分道：
   三种类型都是 Codex 优先；Codex 未安装或额度用完（派活前探测到，或运行中报额度错误）时：简单 → 自动交给 DeepSeek；调研 → 自动交给 Gemini 和 DeepSeek 并行（结果在 `research/<单名>-<agent>.md`，回执 `receipts/<单名>.<agent>.json`，由 Claude 对照合并）；复杂 → `dispatch` 退出码 4 / `wait` 显示「交还主控」，**Claude 直接在自己的会话里做**。`wait` 会跟到接手的任务。
   前后端可以同时各派一张并行干（会同时跑两个 Codex，额度用得更快），但两边要改不同的文件。`python orch.py quota` 看额度。
6. 验收（两人一起）：
   - Claude：读 `receipts/<名字>.json` 和 `git diff`，跑测试，截图看视觉效果。
   - Gemini：`python orch.py run gemini -f <验收说明> --out reviews/<日期>-<名字>-gemini.md --task tasks/<名字>.md --title "验收：交互和文案"`（`--task` 让看板把这次验收归到那张派活单名下）。
   - 有问题就补充派活单，重新 dispatch（照样按类型分道）。
7. 通过后开 PR，运行 `python orch.py review` 做代码审查（默认由 Claude 只读审查，每个分支最多 2 轮），处理意见后合并。

### 共享设计规范
- `agents.toml` 的 `skills_index` 默认用 `{builtin_skills}` 指向随 orch 分发的 skills 索引。plan/dispatch/run 会在任务末尾附上入口路径（`run --no-skills` 可关）。
- 做界面、视觉、动效、视频、图表或文案前，先读索引里的 `design` 入口。Claude 写方案与派活单时注明用到的 skill，验收时对照设计检查清单。

### 记忆（Nowledge Mem，只有总指挥读写）
本机装了 Nowledge Mem 才做这一节。`nmem status` 连不上、也没有它的 MCP 工具时直接跳过，不要因此停下流程。
- **开工前查**：写方案前，用项目名和需求里的关键词搜以前的决定和踩过的坑（MCP 的 `memory_search`，或 `nmem --json m search "<关键词>"`）。
  用得上的写进方案的「背景」，并注明来自记忆。
- **派活单里带背景**：其他成员不读写记忆。执行者需要知道的旧决定、约定和坑，由 Claude 摘成几句写进派活单。
  只摘和这张单有关的，不整段照搬；记忆里的私人信息不进派活单、方案或 prompt。
- **定下来就存**：用户裁定方案后、验收通过后，各存一条（MCP 的 `memory_add`，或 `nmem m add "<内容>" --title "<标题>" -l <项目名> -l orch`）：
  定了什么、为什么、放弃了什么、踩了什么坑。一条只说一件事。谁跑了几分钟这类流水不存，看板上有。
- 记忆可能过时。和代码现状对不上时以代码为准，并把那条记忆改正。

### 规则
- plan/run/review 的长任务加 `--bg`，然后用 `wait`（单次默认等 9 分钟）。
- 手动改派前先告诉用户。分道会自动跳过未安装的 CLI，并在额度用完时按配置交接。
- 不要把 API key、密码写进派活单、方案或 prompt。
- 省 DeepSeek token：一张派活单只交一件成块的东西（如一章），别串好几件；同一批并发不超过 3 个；范例给片段或要点，别让它整读长文件。orch 已自动附加省 token 规矩。
- `python orch.py status` 看所有任务；`python orch.py logs <id>` 看某个 agent 的完整输出。
<!-- orch:end -->
"""

PLAN_PROMPT = """\
你是这个项目的「副指挥」：负责设计灵感和文案润色。主控 Claude 也会独立出一份方案，两份会并排交给用户裁定。
请大胆给出和常规做法不同的设计思路（视觉、交互、文案），并把文案写成可以直接用的成品。
请阅读当前目录下的代码（只读，不要修改任何文件），针对下面的需求给出你的方案。

## 需求
<<REQ>>

## 输出要求（Markdown，直接输出方案正文）
1. 需求理解：你认为的目标和边界
2. 方案要点：分条编号，每条都能被单独采纳或拒绝
3. 涉及的文件 / 接口变更
4. 风险和不确定的地方
5. 建议的验收标准（尽量能写成自动化测试）
"""

DISPATCH_SUFFIX = """\

---
## 交付规则（由 orch 自动附加）
- 只改完成这张派活单所需的文件，不要顺手重构无关代码。
- 完成后运行派活单里写的测试命令。
- 最后把回执写到 `<<RECEIPT>>`（JSON，UTF-8 编码），格式如下：
```json
{"task": "<<TASK>>", "status": "done | partial | blocked", "files_changed": ["..."],
 "tests": {"command": "...", "passed": true, "summary": "..."},
 "notes": "需要主控注意的事、没做完的部分"}
```
- 就算没做完也要写回执，并在 status 和 notes 里说明原因。

## 省 token（由 orch 自动附加）
你每走一步，整段对话都会重发一遍，所以步数和上下文越小越省。
- 读文件先 grep 或只读需要的行段；同一个文件不要反复整读。范例、规范读一遍记住要点即可。
- 一次能做完的事合并成一条命令或一个脚本，不要一步只做一件小事。
- 改完一整块再统一跑验证，不要每改一处就跑一次；验证失败时只修报出来的问题。
- 图片只在确实需要看效果时才打开，看过就不要重复看。
- 派活单之外的探索（翻无关目录、读无关历史文件）不要做。
"""

SKILLS_NOTE = """\

---
## 共享 skills 库（由 orch 自动附加）
共享 skills 的入口是 `<<INDEX>>`，里面列出了可用的 skill 和用途。
- 涉及界面、视觉、动效、视频、图表或面向用户的文案：先读其中的 `design` 入口。
- 涉及作曲、配乐、音效、用代码生成音乐：索引中有 `music` 时，先读该入口。
**动手前先读入口**，再按索引读相关的 skill，并遵守其中的硬规则；和规范冲突时，在输出或回执里说明理由。
与这些都无关的任务（纯后端、纯脚本）可以跳过。
"""


def skills_note(ctx: "Ctx", prompt: str) -> str:
    """设计 skills 入口存在、且 prompt 里还没提到它时，返回要附加的说明；否则返回空串。"""
    idx = ctx.setting("skills_index")
    if idx == "{builtin_skills}":
        idx = resource_path("skills/README.md").resolve().as_posix()
    if not idx or not (ctx.root / idx).is_file() or idx in prompt:
        return ""
    return SKILLS_NOTE.replace("<<INDEX>>", idx)

REVIEW_PROMPT = """\
你是代码审查者（第 <<ROUND>>/<<MAX>> 轮）。请审查下面的 git diff（基准：<<BASE>>，分支：<<BRANCH>>）。
重点看：正确性 bug、安全问题、与接口/验收标准不符、缺少的测试。不要纠结代码风格。
这是只读审查：可以读文件核实上下文，但不要修改任何文件。

输出 Markdown：
- 第一行必须是 `VERDICT: APPROVE` 或 `VERDICT: REQUEST_CHANGES`
- 然后逐条列出问题：文件:行号、问题、建议改法、严重程度（高/中/低）

```diff
<<DIFF>>
```
"""


# ───────────────────────── 基础工具 ─────────────────────────

def die(msg: str, code: int = 1):
    print(f"✗ {msg}", file=sys.stderr)
    sys.exit(code)


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


@contextmanager
def _file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        if IS_WIN:
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # 关闭文件时释放锁


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def cli_name() -> str:
    """提示用户敲的命令：打包版是 orch，源码版是 python orch.py。"""
    return "orch" if is_frozen() else "python orch.py"


def self_argv(*args: str, frozen: bool | None = None, exe: str | None = None,
              script: str | None = None) -> list[str]:
    frozen = is_frozen() if frozen is None else frozen
    exe = sys.executable if exe is None else exe
    if not frozen:
        return [exe, script if script is not None else str(Path(__file__).resolve()), *args]
    if re.split(r"[/\\]", exe)[-1].lower() != "orch.exe":
        exe = re.sub(r"[^/\\]+$", "orch.exe", exe)
    return [exe, *args]


INTERNAL_AGENTS = {
    "selftest": {"label": "试音", "role": "内置连通测试（不花额度）",
                 "color": "#F5E6C8", "cmd": self_argv("_echo")},
}


def app_dir() -> Path:
    override = os.environ.get("ORCH_APP_DIR")
    exe_dir = Path(sys.executable).parent
    if override:
        path = Path(override)
    elif is_frozen() and (exe_dir / "orch.portable").is_file():
        path = exe_dir / ".orch-app"
    elif IS_WIN:
        path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "orch"
    else:
        path = Path.home() / ".local" / "share" / "orch"
    path.mkdir(parents=True, exist_ok=True)
    return path


def project_id(path: str | Path) -> str:
    return hashlib.sha1(os.path.normcase(str(Path(path).resolve())).encode("utf-8")).hexdigest()[:10]


_SETTING_DEFAULTS = {
    "restore_last_project": True,
    "launch_claude": "harness",
    "autostart_tray": False,
    "close_behavior": "ask",
    "auto_model": False,
    "theme": "twilight",
    "starfield": "dynamic",
    "vram": "standard",
}
_SETTING_CHOICES = {
    "launch_claude": ("harness", "external", "manual"),
    "close_behavior": ("ask", "tray", "quit"),
    "theme": ("twilight", "lumen"),
    "starfield": ("dynamic", "static", "off"),
    "vram": ("standard", "saver"),      # saver：工作区面板不模糊背景，星图按 100% 分辨率画
}


def _valid_setting(key: str, value) -> bool:
    if key not in _SETTING_DEFAULTS or type(value) is not type(_SETTING_DEFAULTS[key]):
        return False
    if key in _SETTING_CHOICES:
        return value in _SETTING_CHOICES[key]
    return True


class AppState:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else app_dir() / "state.json"
        self._mutex = threading.RLock()
        self.data = self._read()
        self._saved = copy.deepcopy(self.data)

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        if data.get("launch_claude") in ("embedded", "chat"):
            data["launch_claude"] = "harness"
        items = data.get("recent_projects")
        if not isinstance(items, list):
            items = []
        data["recent_projects"] = [item for item in items if isinstance(item, dict)
                                   and isinstance(item.get("path"), str) and item["path"]
                                   and "\0" not in item["path"]]
        return data

    @staticmethod
    def _merge(saved: dict, current: dict, disk: dict) -> dict:
        """把本实例的改动应用到最新的磁盘状态。"""
        merged = disk.copy()
        for key in saved.keys() - current.keys():
            merged.pop(key, None)
        for key, value in current.items():
            if key in saved and value == saved[key]:
                continue
            if isinstance(value, dict) and isinstance(saved.get(key, {}), dict):
                latest = merged.get(key)
                value = AppState._merge(saved.get(key, {}), value,
                                        latest if isinstance(latest, dict) else {})
            merged[key] = value
        return merged

    @staticmethod
    def _ordered(items) -> list[dict]:
        def order(item):
            value = item.get("last_opened")
            opened = (parse_iso(value) if isinstance(value, str) else None) or dt.datetime.min
            if opened.tzinfo is None:
                opened = opened.replace(tzinfo=dt.timezone.utc)
            return bool(item.get("pinned")), opened

        return sorted(items, key=order, reverse=True)

    def _refresh(self) -> None:
        disk = self._read()
        merged = self._merge(self._saved, self.data, disk)

        def by_path(data):
            return {os.path.normcase(os.path.normpath(item["path"])): item
                    for item in data.get("recent_projects", [])}

        items = self._merge(by_path(self._saved), by_path(self.data), by_path(disk))
        merged["recent_projects"] = list(items.values())
        for key in self.data.keys() - merged.keys():
            del self.data[key]
        for key, value in merged.items():
            if key not in self.data or self.data[key] != value:
                self.data[key] = value
        self._saved = copy.deepcopy(disk)

    def _write_lock(self):
        # 别的 CLI / 看板进程也可能同时更新 state.json。
        return _file_lock(self.path.with_suffix(".lock"))

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        self.data.setdefault("version", 1)
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        for _ in range(40):
            try:
                tmp.replace(self.path)
                break
            except PermissionError:  # Windows：别的进程正在读
                time.sleep(0.05)
        else:
            tmp.replace(self.path)
        self._saved = copy.deepcopy(self.data)

    def save(self) -> None:
        with self._mutex, self._write_lock():
            self._refresh()
            self._save()

    def _settings(self) -> dict:
        return {key: self.data[key] if _valid_setting(key, self.data.get(key)) else default
                for key, default in _SETTING_DEFAULTS.items()}

    def settings(self) -> dict:
        with self._mutex:
            self._refresh()
            return self._settings()

    def update_settings(self, changes: dict) -> dict:
        with self._mutex, self._write_lock():
            self._refresh()
            previous = {key: self.data[key] for key in changes if key in self.data}
            self.data.update(changes)
            try:
                self._save()
            except OSError:
                for key in changes:
                    self.data.pop(key, None)
                self.data.update(previous)
                raise
            return self._settings()

    def touch_project(self, path) -> dict:
        return self._touch_project(path)

    def _touch_project(self, path, *, activate: bool = False) -> dict:
        root = Path(path).resolve()
        key = project_id(root)
        with self._mutex, self._write_lock():
            self._refresh()
            items = self.data["recent_projects"]
            item = next((x for x in items if project_id(x["path"]) == key), None)
            if item is None:
                item = {"pinned": False}
            else:
                items.remove(item)
            item.update(path=str(root), last_opened=dt.datetime.now().astimezone().isoformat())
            items.insert(0, item)
            keep = max(10, sum(bool(x.get("pinned")) for x in items))
            retained = {id(x) for x in self._ordered(items)[:keep]}
            self.data["recent_projects"] = [x for x in items if id(x) in retained]
            if activate:
                self.data["active_project"] = str(root)
            self._save()
            return self._recent_item(item)

    def remove_project(self, path_or_id) -> bool:
        key = path_or_id if isinstance(path_or_id, str) and re.fullmatch(r"[0-9a-f]{10}", path_or_id) \
            else project_id(path_or_id)
        with self._mutex, self._write_lock():
            self._refresh()
            items = self.data["recent_projects"]
            remaining = [x for x in items if project_id(x["path"]) != key]
            if len(remaining) == len(items):
                return False
            self.data["recent_projects"] = remaining
            self._save()
            return True

    def _pin_project(self, key: str, pinned: bool) -> None:
        with self._mutex, self._write_lock():
            self._refresh()
            for item in self.data["recent_projects"]:
                if project_id(item["path"]) == key:
                    item["pinned"] = pinned
                    self._save()
                    break

    @staticmethod
    def _recent_item(item: dict) -> dict:
        path = Path(item["path"])
        return {"id": project_id(path), "name": path.name, "path": str(path),
                "valid": (path / "agents.toml").is_file(), "pinned": bool(item.get("pinned")),
                "last_opened": item.get("last_opened")}

    def recent(self) -> list[dict]:
        with self._mutex:
            self._refresh()
            return [self._recent_item(item) for item in self._ordered(self.data["recent_projects"])]


def find_free_port(start: int, span: int = 20) -> int:
    if not 0 <= start <= 65535:
        raise OSError(f"端口不在有效范围内：{start}")
    for port in range(start, min(start + span, 65536)):
        with socket.socket() as sock:
            if IS_WIN:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return sock.getsockname()[1]
    raise OSError(f"找不到可用端口（起始端口 {start}）")


def probe_orch(port: int, timeout: float = 0.5) -> dict | None:
    if not 1 <= port <= 65535:
        return None
    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/api/runtime")
        with conn.getresponse() as response:
            if response.status != 200:
                return None
            data = json.load(response)
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        conn.close()
    return data if isinstance(data, dict) and data.get("app") == "orch" else None


def parse_iso(s: str | None):
    try:
        return dt.datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def fmt_dur(rec: dict) -> str:
    a = parse_iso(rec.get("started"))
    if not a:
        return "-"
    b = parse_iso(rec.get("ended")) or dt.datetime.now().astimezone()
    s = int((b - a).total_seconds())
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


def pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if IS_WIN:
        return procs.windows_pid_alive(int(pid))
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill_tree(pid: int | None, job: procs.Job | None = None):
    if job is not None:
        try:
            job.terminate()
            return
        except OSError:
            pass
    if not pid or pid <= 0:
        return
    if IS_WIN:
        if procs.terminate_job(pid):
            return
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=CREATE_NO_WINDOW, shell=False)
        return
    try:
        os.killpg(int(pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    for _ in range(30):
        if not pid_alive(pid):
            return
        time.sleep(0.1)
    try:
        os.killpg(int(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def runtime_log(message: str) -> None:
    line = f"{now_iso()} {message}\n"
    sys.stderr.write(line)
    try:
        path = app_dir() / "logs" / "runtime.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(line)
    except OSError:
        pass


def git(root: Path, *args: str) -> str:
    try:
        r = subprocess.run(procs.resolve_command(["git", *args]), cwd=root, capture_output=True, shell=False)
    except FileNotFoundError:
        die("找不到 git，请先安装 git")
    if r.returncode != 0:
        die("git " + " ".join(args) + " 失败：" + r.stderr.decode("utf-8", "replace").strip())
    return r.stdout.decode("utf-8", "replace")


# ───────────────────────── 项目上下文 ─────────────────────────

class Ctx:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.orch = self.root / ".orch"
        self.runs = self.orch / "runs"
        self.logs = self.root / "logs"
        self.plans = self.root / "plans"
        self.tasks = self.root / "tasks"
        self.receipts = self.root / "receipts"
        self.reviews = self.root / "reviews"
        self._cfg = None

    @staticmethod
    def find(start: str | None = None) -> "Ctx":
        p = Path(start or Path.cwd()).resolve()
        for d in [p, *p.parents]:
            if (d / "agents.toml").exists():
                return Ctx(d)
        return Ctx(p)

    @property
    def cfg(self) -> dict:
        if self._cfg is None:
            p = self.root / "agents.toml"
            if not p.exists():
                die("找不到 agents.toml，先在项目根目录运行  python orch.py init")
            try:
                with p.open("rb") as f:
                    self._cfg = tomllib.load(f)
            except tomllib.TOMLDecodeError as e:
                die(f"agents.toml 格式有误：{e}")
        return self._cfg

    def setting(self, key: str, default=None):
        return self.cfg.get("settings", {}).get(key, default)

    def agents(self) -> dict:
        return self.cfg.get("agents", {})

    def agent(self, name: str) -> dict:
        a = self.agents().get(name, INTERNAL_AGENTS.get(name))
        if not a:
            die(f"agents.toml 里没有 agent「{name}」。现有：{', '.join(self.agents()) or '无'}")
        if not a.get("cmd"):
            die(f"agent「{name}」没有设置 cmd")
        return a

    def rel(self, p: Path) -> str:
        try:
            return p.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(p)

    # ---- run 记录 ----
    def run_path(self, rid: str) -> Path:
        return self.runs / f"{rid}.json"

    def save_run(self, rec: dict):
        self.runs.mkdir(parents=True, exist_ok=True)
        p = self.run_path(rec["id"])
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        for _ in range(40):
            try:
                os.replace(tmp, p)
                return
            except PermissionError:  # Windows：别的进程正在读
                time.sleep(0.05)
        os.replace(tmp, p)

    def load_run(self, rid: str) -> dict:
        p = self.run_path(rid)
        err = None
        for _ in range(10):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, PermissionError) as e:
                err = e
                time.sleep(0.05)
        raise RuntimeError(f"读取 {p} 失败：{err}")

    def resolve_id(self, prefix: str) -> str:
        if self.run_path(prefix).exists():
            return prefix
        hits = sorted(p.stem for p in self.runs.glob("*.json") if p.stem.startswith(prefix)) \
            if self.runs.exists() else []
        if not hits:
            die(f"找不到任务 {prefix}（用 python orch.py status 看列表）")
        if len(hits) > 1:
            die(f"{prefix} 对应多个任务：{', '.join(hits[:8])}，请写长一点")
        return hits[0]

    def reconcile(self, rec: dict) -> dict:
        """worker 进程已经不在了但状态还是 running/queued → 标记为 lost。"""
        if rec.get("status") not in ACTIVE:
            return rec
        if rec["status"] == "queued":
            created = parse_iso(rec.get("created"))
            young = created and (dt.datetime.now().astimezone() - created).total_seconds() < 60
            if young or pid_alive(rec.get("worker_pid")):
                return rec
        elif pid_alive(rec.get("worker_pid")):
            return rec
        try:
            latest = self.load_run(rec["id"])
        except Exception:
            return rec
        if latest.get("status") not in ACTIVE:
            return latest
        kill_tree(latest.get("pid"))  # 别留下没人管的子进程
        latest.update(status="lost", ended=latest.get("ended") or now_iso(),
                      error="worker 进程意外退出（电脑休眠/被关掉了？）")
        self.save_run(latest)
        return latest

    def list_runs(self, limit: int | None = None, *, cache: dict | None = None) -> list[dict]:
        recs = []
        seen = set()
        for p in self.runs.glob("*.json"):
            seen.add(p)
            try:
                if cache is None:
                    rec = json.loads(p.read_text(encoding="utf-8"))
                else:
                    mtime = p.stat().st_mtime_ns
                    cached = cache.get(p)
                    if cached is None or cached[0] != mtime:
                        cached = (mtime, json.loads(p.read_text(encoding="utf-8")))
                        cache[p] = cached
                    rec = cached[1].copy()
                recs.append(self.reconcile(rec))
            except Exception:
                continue
        if cache is not None:
            for path in cache.keys() - seen:
                del cache[path]
        recs.sort(key=lambda r: r.get("created", ""), reverse=True)
        return recs[:limit] if limit else recs


# ───────────────────────── 历史归档 ─────────────────────────

_HISTORY_PROTECTED = ("plans", "tasks", "receipts", "reviews")
_HISTORY_RUN_FILE = re.compile(r"[\w-]+\.(json|prompt\.md|stop)")


def _history_records(ctx: Ctx):
    # list_runs 会对账并写回 lost，历史接口只读原始状态。
    for path in ctx.runs.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            yield path, rec


def history_counts(ctx) -> dict:
    finished = active = 0
    for _, rec in _history_records(ctx):
        finished += rec.get("status") in FINISHED
        active += rec.get("status") in ACTIVE
    return {"finished": finished, "active": active}


def _history_log(ctx: Ctx, value, *, follow_links: bool = False) -> Path | None:
    if isinstance(value, str) and value:
        try:
            path = ctx.root / value
            resolved = path.resolve()
            if follow_links or resolved == Path(os.path.abspath(path)):
                return resolved
        except (OSError, RuntimeError, ValueError):
            pass
    return None


def _history_path_allowed(ctx: Ctx, path: Path, *, run_file: bool = False) -> bool:
    try:
        if not path.is_relative_to(ctx.root) or path.resolve() != path:
            return False
        if any(path.is_relative_to((ctx.root / name).resolve()) for name in _HISTORY_PROTECTED):
            return False
    except (OSError, RuntimeError, ValueError):
        return False
    rel = path.relative_to(ctx.root)
    if not rel.parts or rel.parts[0].lower() in _HISTORY_PROTECTED:
        return False
    if path.is_relative_to(ctx.runs):
        return run_file and path.parent == ctx.runs and bool(_HISTORY_RUN_FILE.fullmatch(path.name))
    if path.is_relative_to(ctx.orch / "archive") or path == ctx.orch / "history.lock":
        return False
    return True


def _archive_dir(ctx: Ctx) -> Path:
    path = ctx.orch / "archive"
    if path.resolve() != path:
        raise OSError("归档目录指向了其他位置")
    return path


def _move_history_file(source: Path, target: Path) -> bool:
    """搬文件时保留已有的同名目标。"""
    if target.exists() or target.is_symlink():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if IS_WIN:
            source.rename(target)  # Windows 的 rename 不覆盖目标。
        else:
            os.link(source, target)
            try:
                source.unlink()
            except OSError:
                target.unlink()
                raise
    except FileExistsError:
        return False
    return True


def clear_history(ctx) -> dict:
    archive = _archive_dir(ctx)
    with _file_lock(ctx.orch / "history.lock"):
        records = list(_history_records(ctx))
        active = sum(rec.get("status") in ACTIVE for _, rec in records)
        protected_logs = set()
        finished = []
        for path, rec in records:
            # worker 还要把后备任务的 ID 写回原记录。
            handing_off = (rec.get("handed_to_agent") and not rec.get("handed_to")
                           and rec.get("worker_pid") and pid_alive(rec["worker_pid"]))
            if rec.get("status") in FINISHED and not handing_off:
                finished.append((path, rec))
            else:
                protected_logs.add(_history_log(ctx, rec.get("log"), follow_links=True))

        created = dt.datetime.now().astimezone()
        while True:
            batch = f"{created:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:3]}"
            folder = archive / batch
            try:
                folder.mkdir(parents=True)
                break
            except FileExistsError:
                continue

        sources = {}
        archived = 0
        for path, rec in finished:
            if path in protected_logs or not _history_path_allowed(ctx, path, run_file=True) or not path.is_file():
                continue
            log = _history_log(ctx, rec.get("log"))
            if log and log not in protected_logs and _history_path_allowed(ctx, log) and log.is_file():
                sources[log] = None
            for suffix in (".prompt.md", ".stop"):
                companion = path.with_suffix(suffix)
                if (companion not in protected_logs and _history_path_allowed(ctx, companion, run_file=True)
                        and companion.is_file()):
                    sources[companion] = None
            sources[path] = None
            archived += 1

        moves = [(path, folder / "files" / path.relative_to(ctx.root)) for path in sources]
        manifest = {
            "batch": batch, "created": created.isoformat(timespec="seconds"),
            "items": [{"from": src.relative_to(ctx.root).as_posix(),
                       "to": dst.relative_to(ctx.root).as_posix()} for src, dst in moves],
        }
        (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
        moved = []
        try:
            for src, dst in moves:
                if not _move_history_file(src, dst):
                    raise FileExistsError(dst)
                moved.append((src, dst))
        except OSError:
            # 先回滚能搬回的文件。若回滚受阻，清单仍可用来继续恢复。
            for src, dst in reversed(moved):
                try:
                    _move_history_file(dst, src)
                except OSError:
                    pass
            raise
    prune_archive(ctx)
    return {"ok": True, "archived": archived, "kept": active, "batch": batch}


def _archive_manifest(folder: Path) -> dict | None:
    path = folder / "manifest.json"
    try:
        if folder.resolve() != folder or path.resolve() != path:
            return None
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, RuntimeError, ValueError):
        return None
    if isinstance(manifest, dict) and manifest.get("batch") == folder.name:
        return manifest
    return None


def restore_history(ctx, batch: str) -> dict:
    missing = {"ok": False, "error": "not_found"}
    if not isinstance(batch, str) or not ARCHIVE_BATCH.fullmatch(batch):
        return missing
    folder = _archive_dir(ctx) / batch
    if not folder.is_dir():
        return missing
    with _file_lock(ctx.orch / "history.lock"):
        manifest = _archive_manifest(folder)
        if manifest is None or not isinstance(manifest.get("items"), list):
            return missing
        moves = []
        for item in manifest["items"]:
            if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("from", "to")):
                return missing
            rel, archived = Path(item["from"]), Path(item["to"])
            if any(p.anchor or ".." in p.parts for p in (rel, archived)):
                return missing
            dest = ctx.root / rel
            source = ctx.root / archived
            if (not source.is_relative_to(folder) or source == folder / "manifest.json"
                    or source.resolve() != source):
                return missing
            moves.append((source, dest))
        restored = 0
        remaining = False
        for source, dest in moves:
            if not source.is_file():
                continue
            if not _history_path_allowed(ctx, dest, run_file=True) or not _move_history_file(source, dest):
                remaining = True
            elif dest.parent == ctx.runs and dest.suffix == ".json":
                restored += 1
        if not remaining:
            shutil.rmtree(folder)
    return {"ok": True, "restored": restored}


def prune_archive(ctx, days: int = 7) -> int:
    archive = ctx.orch / "archive"
    if not archive.is_dir() or archive.resolve() != archive:
        return 0
    cutoff = dt.datetime.now().astimezone() - dt.timedelta(days=days)
    pruned = 0
    with _file_lock(ctx.orch / "history.lock"):
        for folder in archive.iterdir():
            if not ARCHIVE_BATCH.fullmatch(folder.name) or not folder.is_dir():
                continue
            manifest = _archive_manifest(folder)
            created = manifest.get("created") if manifest else None
            stamp = _wf_dt(created, cutoff) if isinstance(created, str) else None
            if stamp is not None and stamp < cutoff:
                shutil.rmtree(folder)
                pruned += 1
    return pruned


# ───────────────────────── 分道与额度 ─────────────────────────
# 派活单按「类型」分道（lanes），每条道是一串 agent：排在前面的优先，
# 额度不够（启动前探测到，或运行中报额度错误）时自动交给下一个。

# 运行失败时，日志末尾出现这些字样就当作「额度不够」（agents.toml 里可用 quota_pattern 覆盖）
QUOTA_PATTERN = (r"usage limit|usage_limit_reached|rate_limit_reached|hit your (?:usage )?limit"
                 r"|insufficient_quota|exceeded your (?:current )?quota|Insufficient Balance"
                 r"|Too Many Requests")
LANE_WORDS = {"后端": "backend", "backend": "backend", "前端": "frontend", "frontend": "frontend",
              "复杂": "complex", "complex": "complex", "简单": "simple", "simple": "simple",
              "调研": "research", "research": "research"}
# 分道里的特殊写法：
#   "@commander"       交还主控（Claude 在自己的会话里做），不另起进程
#   "gemini+deepseek"  几个 agent 并行各做一份（各写各的回执和产出）
COMMANDER = "@commander"
COMMANDER_LABEL = "主控 Claude"

GROUP_NOTE = """\

---
## 并行分工（由 orch 自动附加）
这张单同时交给了 <<ALL>>，各自独立完成，你是 <<ME>>。不要看、也不要改别人的产出。
你的结果写到 `<<OUT>>`，回执写到上面「交付规则」里的路径。几份结果由主控对照合并。
"""

HANDOFF_NOTE = """\

---
## 接手说明（由 orch 自动附加）
这张派活单原本交给 <<PREV>>，它做到一半因为额度用完中断了。工作区里可能已经有它改了一半的文件：
先 `git status` / `git diff` 看一眼，能用的接着用，不对的改掉，然后照常完成并写回执。
"""


def task_lane(body: str) -> str | None:
    """从派活单里读「类型：复杂 / 简单 / 调研」（旧的「后端 / 前端」也认）。没写就返回 None。"""
    m = re.search(r"^[-*\s]*类型\s*[:：]\s*\**\s*(后端|前端|复杂|简单|调研|backend|frontend|complex|simple|research)",
                  body, re.M | re.I)
    return LANE_WORDS[m.group(1).lower()] if m else None


def effective_lanes(cfg: dict) -> dict[str, list[str]]:
    """实际使用的分道：用户手写的 ``[settings.lanes]`` 优先，其余道跟随 ``[roles]``。

    只有 agents.toml 里有 ``[roles]`` 且 ``[settings] lanes_follow_roles`` 不是 false 时才推导；
    没有 ``[roles]`` 的旧项目保持原样。
    """
    settings = cfg.get("settings") if isinstance(cfg, dict) else None
    settings = settings if isinstance(settings, dict) else {}
    hand = settings.get("lanes")
    hand = hand if isinstance(hand, dict) else {}
    lanes = {str(k): list(v) for k, v in hand.items() if isinstance(v, (list, tuple))}
    if isinstance(cfg, dict) and isinstance(cfg.get("roles"), dict) \
            and settings.get("lanes_follow_roles", True) is not False:
        for key, chain in roles.derive_lanes(roles.load_roles(cfg)).items():
            lanes.setdefault(key, chain)
    return lanes


def quota_file(ctx: "Ctx") -> Path:
    return ctx.orch / "quota.json"


def load_quota(ctx: "Ctx") -> dict:
    try:
        return json.loads(quota_file(ctx).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mark_quota(ctx: "Ctx", agent: str, until: dt.datetime, reason: str):
    q = load_quota(ctx)
    q[agent] = {"until": until.isoformat(timespec="seconds"), "reason": reason, "marked": now_iso()}
    ctx.orch.mkdir(parents=True, exist_ok=True)
    quota_file(ctx).write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")


def codex_rate_snapshot(home: Path | None = None) -> dict | None:
    """读 Codex 最近一次会话记录里的额度快照（primary=5 小时窗口，secondary=每周窗口）。"""
    home = home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    sessions = home / "sessions"
    if not sessions.is_dir():
        return None
    files = []
    days = sorted((p for p in sessions.glob("*/*/*") if p.is_dir()), reverse=True)
    for d in days[:3]:  # 只看最近三天的目录
        files += list(d.glob("*.jsonl"))
    if not files:
        return None
    newest = max(files, key=lambda p: p.stat().st_mtime)
    try:
        with open(newest, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400_000))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    pos = tail.rfind('"rate_limits":{')
    snap = {}
    if pos >= 0:
        blob = tail[pos:pos + 800]
        for win in ("primary", "secondary"):
            m = re.search(rf'"{win}":\{{"used_percent":([\d.]+),"window_minutes":(\d+),"resets_at":(\d+)', blob)
            if m:
                snap[win] = {"used_percent": float(m.group(1)), "window_minutes": int(m.group(2)),
                             "resets_at": int(m.group(3))}
    if not snap:
        return None
    snap["file"] = str(newest)
    return snap


def quota_block(ctx: "Ctx", agent: str, now: dt.datetime | None = None) -> str | None:
    """agent 当前额度不够就返回原因，否则返回 None。"""
    now = now or dt.datetime.now().astimezone()
    ent = load_quota(ctx).get(agent)
    if ent:
        until = parse_iso(ent.get("until"))
        if until is not None:
            if until.tzinfo is None:
                until = until.astimezone()
            if until > now:
                return f"{ent.get('reason') or '额度不够'}（预计 {until:%m-%d %H:%M} 恢复）"
    cfg = ctx.agents().get(agent, {})
    if cfg.get("quota_probe") == "codex":
        snap = codex_rate_snapshot()
        limit = float(ctx.setting("quota_threshold", 100))
        for win, name in (("primary", "5 小时额度"), ("secondary", "本周额度")):
            w = (snap or {}).get(win)
            if w and w["used_percent"] >= limit and w["resets_at"] > now.timestamp():
                reset = dt.datetime.fromtimestamp(w["resets_at"]).astimezone()
                return f"{name}已用 {w['used_percent']:.0f}%（{reset:%m-%d %H:%M} 重置）"
    return None


def chain_members(item: str) -> list[str]:
    """分道里的一项拆成真实的 agent 名：「a+b」→ [a, b]；「@commander」→ []。"""
    if item == COMMANDER:
        return []
    return [x.strip() for x in str(item).split("+") if x.strip()]


def cli_block(ctx: Ctx, agent: str) -> str | None:
    cmd0 = str(ctx.agent(agent)["cmd"][0])
    try:
        procs.resolve_launch(procs.project_argv([cmd0], ctx.root))
    except FileNotFoundError:
        return f"未安装命令 {cmd0}"
    except procs.UnresolvedShim:
        return f"无法直接运行命令 {cmd0}"
    return None


def pick_agent(ctx: "Ctx", chain: list[str]) -> tuple[str | None, list[str], list[str]]:
    """按顺序选第一个有可用 agent 的分道项，返回选中项、后续项和跳过原因。"""
    skipped = []
    for i, item in enumerate(chain):
        if item == COMMANDER:
            return item, chain[i + 1:], skipped
        ok = []
        for ag in chain_members(item):
            why = cli_block(ctx, ag) or quota_block(ctx, ag)
            if why is None:
                ok.append(ag)
            else:
                skipped.append(f"{ag}：{why}")
        if ok:
            return "+".join(ok), chain[i + 1:], skipped
    return None, [], skipped


def group_receipt(receipt_rel: str, agent: str) -> str:
    p = Path(receipt_rel)
    return str(p.with_name(f"{p.stem}.{agent}{p.suffix}")).replace("\\", "/")


def group_out(task_rel: str | None, agent: str) -> str:
    stem = Path(task_rel).stem if task_rel else "task"
    return f"research/{stem}-{agent}.md"


def group_prompt(prompt: str, receipt_rel: str | None, members: list[str], me: str,
                 task_rel: str | None) -> str:
    if receipt_rel:
        prompt = prompt.replace(receipt_rel, group_receipt(receipt_rel, me))
    return prompt + (GROUP_NOTE.replace("<<ALL>>", "、".join(members)).replace("<<ME>>", me)
                     .replace("<<OUT>>", group_out(task_rel, me)))


def quota_reset_time(ctx: "Ctx", agent: str) -> dt.datetime:
    """额度报错后，什么时候再试：Codex 用快照里的重置时间，其他用 quota_cooldown_minutes。"""
    now = dt.datetime.now().astimezone()
    if ctx.agents().get(agent, {}).get("quota_probe") == "codex":
        snap = codex_rate_snapshot() or {}
        resets = [w["resets_at"] for k in ("primary", "secondary")
                  if (w := snap.get(k)) and w["used_percent"] >= 99 and w["resets_at"] > now.timestamp()]
        if resets:
            return dt.datetime.fromtimestamp(max(resets)).astimezone()
    return now + dt.timedelta(minutes=int(ctx.setting("quota_cooldown_minutes", 60)))


def log_tail(path: Path, size: int = 4000) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - size))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


# ───────────────────────── 运行 agent ─────────────────────────

TIERS = ("light", "standard", "heavy")
_TIER_NAMES = {
    "轻": "light", "light": "light", "small": "light",
    "中": "standard", "标准": "standard", "standard": "standard", "medium": "standard",
    "重": "heavy", "heavy": "heavy", "large": "heavy",
}
DEFAULT_TIER_ARGS = {
    "codex": {tier: ["-c", f'model_reasoning_effort="{effort}"']
              for tier, effort in zip(TIERS, ("low", "medium", "high"))},
    "claude": {tier: ["--model", model, "--effort", effort]
               for tier, model, effort in zip(TIERS, ("haiku", "sonnet", "opus"), ("low", "medium", "high"))},
    "agy": {tier: ["--effort", effort] for tier, effort in zip(TIERS, ("low", "medium", "high"))},
}


def task_tier(text: str) -> str | None:
    for value in re.findall(r"^[^\S\r\n]*(?:档位|规模)[^\S\r\n]*[:：][^\S\r\n]*(\w+)[^\S\r\n]*(?=<!--|\r?$)",
                            text, re.M):
        tier = _TIER_NAMES.get(value.lower())
        if tier:
            return tier
    return None


def _command_name(cmd) -> str:
    if not cmd:
        return ""
    name = Path(str(cmd[0]).replace("\\", "/")).name.lower()
    return re.sub(r"\.(exe|cmd|bat|ps1)$", "", name)


def tier_args(agent: dict, tier: str) -> list[str]:
    table = agent.get("tiers", DEFAULT_TIER_ARGS.get(_command_name(agent.get("cmd")), {}))
    args = table.get(tier) if isinstance(table, dict) else None
    return list(args) if isinstance(args, list) and all(isinstance(arg, str) for arg in args) else []


def _cli_flag(args: list[str], index: int) -> tuple[str, str | None, int]:
    flag, equals, value = args[index].partition("=")
    flag = "--model" if flag == "-m" else flag
    if equals:
        return flag, value, 1
    if index + 1 < len(args) and not args[index + 1].startswith("-"):
        return flag, args[index + 1], 2
    return flag, None, 1


def _effort_config(value: str | None) -> str | None:
    key, equals, raw = (value or "").partition("=")
    if key.strip() == "model_reasoning_effort" and equals:
        return raw.strip().strip("\"'")
    return None


def apply_tier(cmd: list[str], args: list[str]) -> list[str]:
    if not args or not cmd:
        return cmd.copy()
    conflicts = {}
    effort_override = False
    for i, token in enumerate(args):
        if token == "--":
            break
        if token.startswith("-") and token != "-":
            flag, value, _ = _cli_flag(args, i)
            if flag == "-c" and _effort_config(value) is not None:
                effort_override = True
            else:
                conflicts[flag] = conflicts.get(flag, False) or value is not None

    pos = 2 if len(cmd) > 1 and not cmd[1].startswith("-") else 1
    result = [*cmd[:pos], *args]
    i = pos
    while i < len(cmd):
        if cmd[i] == "--":
            result.extend(cmd[i:])
            break
        flag, value, width = _cli_flag(cmd, i)
        if flag in conflicts:
            i += width if conflicts[flag] else 1
        elif effort_override and flag == "-c" and _effort_config(value) is not None:
            i += width
        else:
            result.append(cmd[i])
            i += 1
    return result


def _resolved_tier(cmd: list[str]) -> dict:
    model = effort = None
    for i, token in enumerate(cmd[1:], 1):
        if token == "--":
            break
        flag, value, _ = _cli_flag(cmd, i)
        if flag == "--model":
            model = value
        elif flag == "--effort":
            effort = value
        elif flag == "-c" and (configured := _effort_config(value)) is not None:
            effort = configured
    return {"resolved_model": model, "resolved_effort": effort}


def _tier_fields(agent: dict, tier: str | None) -> dict:
    args = tier_args(agent, tier) if tier else []
    return {"tier": tier, "tier_args": args} if args else {}


def new_id() -> str:
    return dt.datetime.now().strftime("%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:3]


def create_run(ctx: Ctx, agent: str, kind: str, title: str, prompt: str, *,
               out: Path | None = None, **extra) -> dict:
    config = ctx.agent(agent)
    rid = new_id()
    ctx.runs.mkdir(parents=True, exist_ok=True)
    (ctx.runs / f"{rid}.prompt.md").write_text(prompt, encoding="utf-8")
    rec = {
        "id": rid, "agent": agent, "kind": kind, "title": title[:120],
        "status": "queued", "created": now_iso(), "started": None, "ended": None,
        "exit_code": None, "pid": None, "worker_pid": None,
        "log": f"logs/{rid}-{agent}.log",
        "out": ctx.rel(out) if out else None,
        "prompt_file": f".orch/runs/{rid}.prompt.md",
    }
    rec.update({k: v for k, v in extra.items() if v is not None})
    if kind == "dispatch":
        cmd = apply_tier([str(c) for c in config["cmd"]], rec.get("tier_args") or [])
        rec.update(_resolved_tier(cmd))
    ctx.save_run(rec)
    return rec


def _escalate_dispatch(ctx: Ctx, rec: dict, agent: dict, prompt: str) -> str | None:
    tier = rec.get("tier")
    if (rec.get("kind") != "dispatch" or tier not in TIERS[:-1] or rec.get("tier_from")
            or rec.get("escalated_to") or rec.get("quota_exhausted") or rec.get("handed_to_agent")
            or rec.get("status") == "stopped"
            or (rec.get("status") != "failed" and rec.get("receipt_status") != "blocked")
            or not AppState().settings()["auto_model"]):
        return None
    fields = _tier_fields(agent, TIERS[TIERS.index(tier) + 1])
    if not fields:
        return None
    keep = {key: rec[key] for key in ("task", "receipt", "lane", "chain", "group") if key in rec}
    if rec.get("receipt"):
        receipt = ctx.root / rec["receipt"]
        archived = receipt.with_name(f"{receipt.stem}.{rec['id']}.old.json")
        try:
            receipt.rename(archived)
        except FileNotFoundError:
            pass
        else:
            rec["receipt"] = ctx.rel(archived)
    new = create_run(ctx, rec["agent"], "dispatch", rec["title"], prompt,
                     out=(ctx.root / rec["out"]) if rec.get("out") else None,
                     tier_from=tier, **fields, **keep)
    return new["id"]


def _claim_run(ctx: Ctx, rid: str) -> bool:
    # A lost HTTP acknowledgement can leave both a worker and the runtime
    # trying to start the same queued run.
    with _file_lock(ctx.orch / "run-claim.lock"):
        rec = ctx.load_run(rid)
        if rec["status"] != "queued":
            return False
        owner = rec.get("worker_pid")
        if owner != os.getpid() and pid_alive(owner):
            return False
        rec["worker_pid"] = os.getpid()
        ctx.save_run(rec)
        return True


class _RunExecution:
    """Shared preparation, logging and completion for both execution paths."""

    def __init__(self, ctx: Ctx, rid: str, echo: bool, files: ExitStack):
        self.ctx, self.rid, self.echo = ctx, rid, echo
        self.files = files
        self.flag = ctx.runs / f"{rid}.stop"
        rec = self.rec = ctx.load_run(rid)
        agent = self.agent = ctx.agent(rec["agent"])
        self.argv = argv = apply_tier([str(c) for c in agent["cmd"]], rec.get("tier_args") or [])
        self.cmd = cmd = argv.copy()
        self.log_path = ctx.root / rec["log"]
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_lock = threading.Lock()
        self.log = files.enter_context(self.log_path.open("ab"))
        self.out = None

        prompt_rel = rec.get("prompt_file") or f".orch/runs/{rid}.prompt.md"
        prompt_text = (ctx.root / prompt_rel).read_text(encoding="utf-8")
        use_stdin = True
        for i, c in enumerate(cmd):
            if "{builtin_dsh_patch}" in c:
                cmd[i] = c = c.replace("{builtin_dsh_patch}", str(resource_path("dsh-headless.patch.yml").resolve()))
            if "{prompt_file}" in c or "{prompt}" in c:
                use_stdin = False
                cmd[i] = c.replace("{prompt_file}", prompt_rel).replace("{prompt}", prompt_text)

        resolution = _resolved_tier(cmd) if rec.get("kind") == "dispatch" else {}

        self.prompt_text, self.resolution = prompt_text, resolution
        env = os.environ.copy()
        env.update({k: str(v) for k, v in agent.get("env", {}).items()})
        env["ORCH_RUN_ID"] = rid
        env.setdefault("PYTHONIOENCODING", "utf-8")
        kw: dict = dict(cwd=ctx.root, stdin=subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, env=env)

        self.kw = kw

    @property
    def stopped(self) -> bool:
        return self.flag.exists() or self.rec["status"] == "stopped"

    def logw(self, line: bytes, to_out: bool = False):
        with self._log_lock:
            self.log.write(line)
            self.log.flush()
            if to_out and self.out is not None:
                self.out.write(line)
                self.out.flush()
            if self.echo:
                try:
                    sys.stdout.buffer.write(line)
                    sys.stdout.flush()
                except (AttributeError, OSError, ValueError):
                    pass

    def started(self, pid: int) -> None:
        rec = self.rec
        rec.update(status="running", pid=pid, worker_pid=os.getpid(), started=now_iso(),
                   cmd=" ".join(self.argv), **self.resolution)
        self.ctx.save_run(rec)
        self.logw(f"▶ [{rec['agent']}] {rec['title']}\n  cmd: {rec['cmd']}\n  {rec['started']}\n\n".encode())
        if rec.get("out"):
            path = self.ctx.root / rec["out"]
            path.parent.mkdir(parents=True, exist_ok=True)
            self.out = self.files.enter_context(path.open("wb"))

    def finish(self, status: str, code, **kw):
        ctx, rid = self.ctx, self.rid
        latest = ctx.load_run(rid)
        if self.stopped:
            status = "stopped"
        latest.update(status=status, exit_code=code, ended=now_iso(), **self.resolution, **kw)
        if not latest.get("started"):
            latest["started"] = latest["ended"]
        try:
            escalated_to = _escalate_dispatch(ctx, latest, self.agent, self.prompt_text)
        except OSError as exc:
            escalated_to = None
            latest["warning"] = f"创建升档任务失败：{exc}"
        if escalated_to:
            latest["escalated_to"] = escalated_to
        ctx.save_run(latest)
        self.logw(f"\n■ {status}  exit={code}  {latest['ended']}\n".encode())
        return latest

    def follow_escalation(self, final: dict, code: int) -> tuple[int, str | None]:
        next_id = final.get("escalated_to")
        if not next_id:
            return code, None
        if self.echo:
            print(f"\n↪ {self.rec['agent']} 自动升档  id={next_id}\n", flush=True)
        return code, next_id

    def start_failed(self, exc: OSError) -> tuple[int, str | None]:
        missing = isinstance(exc, FileNotFoundError)
        code = 127 if missing else None
        error = f"启动失败：{exc}，请先安装或修改 agents.toml" if missing else f"启动失败：{exc}"
        final = self.finish("failed", code, error=error, worker_pid=os.getpid())
        return self.follow_escalation(final, code or 1)

    def complete(self, code: int, interrupted: bool, submit) -> tuple[int, str | None]:
        ctx, rid, echo = self.ctx, self.rid, self.echo
        rec, agent = self.rec, self.agent
        log_path, prompt_text = self.log_path, self.prompt_text
        if interrupted or self.stopped:
            status = "stopped"
        else:
            status = "done" if code == 0 else "failed"

        extra = {}
        if rec.get("receipt") and status == "done":
            rp = ctx.root / rec["receipt"]
            if not rp.exists():
                extra["warning"] = "agent 正常结束，但没有写回执"
            else:
                try:
                    r = json.loads(rp.read_text(encoding="utf-8"))
                    extra["receipt_status"] = r.get("status")
                except Exception:
                    extra["warning"] = "回执不是合法的 JSON"
        if rec.get("kind") == "review" and rec.get("out") and status == "done":
            try:
                txt = (ctx.root / rec["out"]).read_text(encoding="utf-8", errors="replace")
                m = re.search(r"VERDICT:\s*(APPROVE|REQUEST_CHANGES)", txt)
                extra["verdict"] = m.group(1) if m else "UNKNOWN"
            except OSError:
                pass

        # 额度不够：失败、或「正常结束但没写回执」，且日志末尾有额度报错
        no_receipt = bool(rec.get("receipt")) and status == "done" and "warning" in extra
        rest: list[str] = []
        if status == "failed" or no_receipt:
            pat = agent.get("quota_pattern") or QUOTA_PATTERN
            if re.search(pat, log_tail(log_path), re.I):
                until = quota_reset_time(ctx, rec["agent"])
                mark_quota(ctx, rec["agent"], until, "运行中报额度用完")
                status = "failed"
                extra["quota_exhausted"] = True
                extra["error"] = f"{rec['agent']} 额度用完（预计 {until:%m-%d %H:%M} 恢复）"
                nxt, rest, skipped = pick_agent(ctx, list(rec.get("chain") or []))
                if nxt == COMMANDER:
                    extra["handed_to_agent"] = COMMANDER_LABEL
                    extra["returned_to_commander"] = True
                    extra["error"] += "；按分工交还主控 Claude 自己做"
                elif nxt:
                    extra["handed_to_agent"] = nxt
                elif rec.get("chain"):
                    extra["error"] += "；后备 agent 都不可用：" + "；".join(skipped)
        final = self.finish(status, code, **extra)
        if final["status"] == "stopped":
            return code or 1, None

        if final.get("returned_to_commander"):
            if echo:
                print(f"\n↩ {rec['agent']} 额度用完：这张单按分工交还{COMMANDER_LABEL}自己做\n", flush=True)
            return code or 1, None
        if final.get("handed_to_agent"):
            nxt = final["handed_to_agent"]
            prompt2 = prompt_text + HANDOFF_NOTE.replace("<<PREV>>", rec["agent"])
            keep = {k: rec[k] for k in ("task", "receipt", "lane") if rec.get(k)}
            members = chain_members(nxt)
            if len(members) > 1:  # 并行分工：每人一条记录、一份回执，都放到后台
                ids = []
                for ag in members:
                    kw = dict(keep)
                    if rec.get("receipt"):
                        kw["receipt"] = group_receipt(rec["receipt"], ag)
                    p2 = group_prompt(prompt2, rec.get("receipt"), members, ag, rec.get("task"))
                    new = create_run(ctx, ag, rec.get("kind", "dispatch"), rec["title"], p2,
                                     chain=[], handed_from=rid, group=members, **kw)
                    ids.append(new["id"])
                latest = ctx.load_run(rid)
                latest.update(handed_to=ids[0], handed_to_all=ids)
                ctx.save_run(latest)
                for nid in ids:
                    submit(ctx, nid)
                if echo:
                    print(f"\n↪ {rec['agent']} 额度用完，已交给 {'、'.join(members)} 并行接手  "
                          f"id={' '.join(ids)}\n", flush=True)
                return code or 1, None
            new = create_run(ctx, nxt, rec.get("kind", "dispatch"), rec["title"], prompt2,
                             out=(ctx.root / rec["out"]) if rec.get("out") else None,
                             chain=rest, handed_from=rid, **keep)
            latest = ctx.load_run(rid)
            latest["handed_to"] = new["id"]
            ctx.save_run(latest)
            if echo:
                print(f"\n↪ {rec['agent']} 额度用完，已交给 {nxt} 接手  id={new['id']}\n", flush=True)
            return code or 1, new["id"]
        return self.follow_escalation(final, code if status == "done" else (code or 1))



def _execute_sync(run: _RunExecution) -> tuple[int, str | None]:
    with ExitStack() as resources:
        job = procs.Job()
        resources.callback(job.close)
        if run.stopped:
            run.finish("stopped", None)
            return 1, None
        try:
            proc = procs.spawn(run.cmd, job=job, **run.kw)
        except OSError as exc:
            return run.start_failed(exc)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                resources.callback(stream.close)

        def feed():
            try:
                with proc.stdin as pipe:
                    pipe.write(run.prompt_text.encode("utf-8"))
            except (OSError, ValueError):
                pass

        def pump(stream, to_out: bool):
            for line in iter(stream.readline, b""):
                run.logw(line, to_out)

        threads = [threading.Thread(target=pump, args=(proc.stdout, True), daemon=True),
                   threading.Thread(target=pump, args=(proc.stderr, False), daemon=True)]
        if proc.stdin is not None:
            threads.append(threading.Thread(target=feed, daemon=True))
        interrupted = False
        try:
            run.started(proc.pid)
            for thread in threads:
                thread.start()
            if run.stopped:
                kill_tree(proc.pid, job)
            try:
                code = proc.wait()
            except KeyboardInterrupt:
                interrupted = True
                kill_tree(proc.pid, job)
                code = proc.wait()
        finally:
            job.close()
            if proc.poll() is None:
                proc.wait()
            for thread in threads:
                if thread.ident is not None:
                    thread.join()
        return run.complete(code, interrupted, spawn_bg)


def execute(ctx: Ctx, rid: str, echo: bool) -> int:
    code = 0
    while rid is not None and _claim_run(ctx, rid):
        with ExitStack() as files:
            code, rid = _execute_sync(_RunExecution(ctx, rid, echo, files))
    return code


async def _execute_async(run: _RunExecution, jobs: dict[str, tuple[int, procs.Job]],
                         submit) -> tuple[int, str | None]:
    if run.stopped:
        run.finish("stopped", None)
        return 1, None
    job = procs.Job()
    proc = None
    try:
        try:
            cmd, extra = procs.resolve_launch(procs.project_argv(run.cmd, run.ctx.root))
            kw = dict(run.kw)
            if extra:
                kw["env"] = procs.launch_env(extra, kw.get("env"))
            proc = await asyncio.create_subprocess_exec(
                *cmd, **kw, **procs.spawn_options(job))
            procs.attach_job(job, proc.pid)
        except OSError as exc:
            if proc is not None and proc.returncode is None:
                proc.kill()
                await proc.communicate()
            return run.start_failed(exc)

        jobs[run.rid] = proc.pid, job
        run.started(proc.pid)
        if run.stopped:
            kill_tree(proc.pid, job)

        async def feed():
            try:
                proc.stdin.write(run.prompt_text.encode("utf-8"))
                await proc.stdin.drain()
            except (OSError, ValueError):
                pass
            finally:
                proc.stdin.close()

        async def pump(stream, to_out):
            # Stream long lines in pieces when they exceed the reader limit.
            while True:
                try:
                    line = await stream.readuntil(b"\n")
                except asyncio.LimitOverrunError as exc:
                    line = await stream.readexactly(exc.consumed)
                except asyncio.IncompleteReadError as exc:
                    if exc.partial:
                        run.logw(exc.partial, to_out)
                    break
                run.logw(line, to_out)

        async def wait_tree():
            # asyncio's wait can also wait for pipe EOF. Close the job when its
            # leader exits so descendants holding the pipes cannot prevent EOF.
            while proc.returncode is None:
                await asyncio.sleep(0.05)
            job.close()
            await proc.wait()

        async with asyncio.TaskGroup() as group:
            group.create_task(pump(proc.stdout, True))
            group.create_task(pump(proc.stderr, False))
            group.create_task(wait_tree())
            if proc.stdin is not None:
                group.create_task(feed())
        return run.complete(proc.returncode, False, submit)
    finally:
        jobs.pop(run.rid, None)
        job.close()
        if proc is not None and proc.returncode is None:
            await proc.communicate()


class RunSupervisor:
    """Run background dispatches on one event loop and own their jobs."""

    def __init__(self):
        self._lock = threading.Lock()
        self._runs: dict[str, Ctx] = {}
        self._jobs: dict[str, tuple[int, procs.Job]] = {}  # Event-loop thread only.
        self._closed = False
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._serve, name="orch-runs", daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            self._loop.run_forever()
        finally:
            tasks = asyncio.all_tasks(self._loop)
            for task in tasks:
                task.cancel()
            try:
                if tasks:
                    self._loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
            finally:
                self._loop.close()

    def submit(self, ctx, run_id: str) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("派活监督器正在关闭")
            if run_id in self._runs:
                return
            if not _claim_run(ctx, run_id):
                return
            self._runs[run_id] = ctx
            self._loop.call_soon_threadsafe(lambda: self._loop.create_task(self._run(ctx, run_id)))

    def _follow(self, ctx: Ctx, rid: str):
        try:
            self.submit(ctx, rid)
        except RuntimeError:
            rec = ctx.load_run(rid)
            rec.update(status="stopped", ended=now_iso())
            ctx.save_run(rec)

    async def _run(self, supplied_ctx: Ctx, rid: str):
        ctx = Ctx(supplied_ctx.root)
        try:
            with ExitStack() as files:
                run = _RunExecution(ctx, rid, False, files)
                _, next_id = await _execute_async(run, self._jobs, self._follow)
                if next_id:
                    self._follow(ctx, next_id)
        except (Exception, SystemExit, asyncio.CancelledError) as exc:
            try:
                rec = ctx.load_run(rid)
                if rec["status"] in ACTIVE:
                    stopped = (ctx.runs / f"{rid}.stop").exists() or isinstance(exc, asyncio.CancelledError)
                    rec.update(status="stopped" if stopped else "failed", ended=now_iso())
                    if not stopped:
                        rec["error"] = f"监督器异常：{exc}"
                    ctx.save_run(rec)
            except (OSError, RuntimeError) as write_error:
                runtime_log(f"无法保存派活 {rid} 状态：{write_error}")
        finally:
            with self._lock:
                self._runs.pop(rid, None)
                if self._closed and not self._runs:
                    self._loop.stop()

    def _terminate(self, run_id: str):
        target = self._jobs.get(run_id)
        if target is not None:
            kill_tree(*target)

    def stop(self, run_id: str) -> bool:
        with self._lock:
            ctx = self._runs.get(run_id)
            if ctx is None:
                return False
            (ctx.runs / f"{run_id}.stop").write_text(now_iso(), encoding="utf-8")
            self._loop.call_soon_threadsafe(self._terminate, run_id)
            return True

    def active_count(self) -> int:
        with self._lock:
            return len(self._runs)

    def shutdown(self, timeout: float = 3.0) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                for rid, ctx in self._runs.items():
                    try:
                        (ctx.runs / f"{rid}.stop").write_text(now_iso(), encoding="utf-8")
                        self._loop.call_soon_threadsafe(self._terminate, rid)
                    except OSError as exc:
                        runtime_log(f"无法停止派活 {rid}：{exc}")
                if not self._runs:
                    self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=max(0, timeout))


def spawn_bg(ctx: Ctx, rid: str):
    args = self_argv("--root", str(ctx.root), "_worker", rid)
    ctx.orch.mkdir(parents=True, exist_ok=True)
    errlog = open(ctx.orch / "worker-errors.log", "ab")
    kw: dict = dict(cwd=ctx.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errlog)
    try:
        if IS_WIN:
            base = subprocess.CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
            try:  # 同 ensure_dashboard：别让调用方结束时把后台任务一起杀掉
                subprocess.Popen(args, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, **kw)
            except OSError:
                subprocess.Popen(args, creationflags=base, **kw)
        else:
            subprocess.Popen(args, start_new_session=True, **kw)
    finally:
        errlog.close()


def notify_activity(port: int, root: Path) -> bool:
    """告诉已经在跑的看板：这个项目刚开始了一个任务（看板会切过去）。成功返回 True。"""
    import urllib.request
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/projects/activity",
        data=json.dumps({"path": str(root)}).encode("utf-8"), method="POST",
        headers={"X-Orch": "1", "X-Orch-Client": "cli", "Content-Type": "application/json"})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=1.5) as res:
            return bool(json.loads(res.read() or b"{}").get("ok"))
    except Exception:
        return False


def ensure_dashboard(ctx: Ctx) -> str | None:
    """看板没在跑就在后台拉起来（脱离当前终端，终端关了也不停）。返回看板地址。"""
    if not ctx.setting("auto_dashboard", True) or os.environ.get("ORCH_NO_DASHBOARD"):
        return None
    port = int(ctx.setting("dashboard_port", 8765))
    url = f"http://127.0.0.1:{port}"
    runtime = probe_orch(port)
    if runtime is not None:
        if not notify_activity(port, ctx.root):
            AppState().touch_project(ctx.root)
        return runtime.get("url", url)
    args = self_argv("--root", str(ctx.root), "dashboard", "--no-open")
    ctx.orch.mkdir(parents=True, exist_ok=True)
    errlog = open(ctx.orch / "dashboard-errors.log", "ab")
    kw: dict = dict(cwd=ctx.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=errlog, close_fds=True)
    try:
        if IS_WIN:
            base = subprocess.CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
            try:  # 跳出调用方的 job object，否则调用方（例如 Claude 的终端）结束时会被一起杀掉
                subprocess.Popen(args, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, **kw)
            except OSError:
                subprocess.Popen(args, creationflags=base, **kw)
        else:
            subprocess.Popen(args, start_new_session=True, **kw)
    except OSError:
        return None
    finally:
        errlog.close()
    return url


def _submit_to_runtime(ctx: Ctx, rid: str) -> int | None:
    conn = None
    try:
        app = app_dir()
        runtime = json.loads((app / "runtime.json").read_text(encoding="utf-8"))
        port, pid, token = runtime["port"], runtime["pid"], runtime["token"]
        if not (type(port) is int and 0 < port <= 65535 and type(pid) is int
                and 0 < pid <= 0xFFFFFFFF and isinstance(token, str) and token and pid_alive(pid)):
            return None
        # A CLI can dispatch from a project the runtime has never opened.
        state = AppState(app / "state.json")
        if all(item["path"] != str(ctx.root) for item in state.recent()):
            state.touch_project(ctx.root)
        conn = HTTPConnection("127.0.0.1", port, timeout=1.5)
        conn.request("POST", "/api/runtime/dispatch", body=json.dumps({"run_id": rid}),
                     headers={"X-Orch-Runtime-Token": token, "Content-Type": "application/json"})
        with conn.getresponse() as response:
            if response.status == 200 and json.loads(response.read()).get("ok") is True:
                return port
    except (OSError, ValueError, TypeError, KeyError, AttributeError, HTTPException, OverflowError):
        pass
    finally:
        if conn is not None:
            conn.close()
    return None


def launch(ctx: Ctx, rec: dict, bg: bool) -> int:
    port = _submit_to_runtime(ctx, rec["id"]) if bg and rec["kind"] == "dispatch" else None
    if port is None:
        url = ensure_dashboard(ctx)
    else:
        url = (f"http://127.0.0.1:{port}" if ctx.setting("auto_dashboard", True)
               and not os.environ.get("ORCH_NO_DASHBOARD") else None)
    if url:
        print(f"  看板：{url}")
    if bg:
        if port is None:
            spawn_bg(ctx, rec["id"])
        print(f"✓ 已在后台启动  id={rec['id']}  agent={rec['agent']}")
        me = cli_name()
        print(f"  查看：{me} logs {rec['id']} -f    等待：{me} wait {rec['id']}")
        return 0
    print(f"▶ id={rec['id']}  agent={rec['agent']}（Ctrl+C 中止）\n")
    code = execute(ctx, rec["id"], echo=True)
    final = ctx.load_run(rec["id"])
    if final.get("escalated_to"):
        final = ctx.load_run(final["escalated_to"])
    print_result(ctx, final)
    return code


def print_result(ctx: Ctx, rec: dict):
    icon = {"done": "✓", "failed": "✗", "stopped": "■", "lost": "?"}.get(rec["status"], "…")
    print(f"\n{icon} {rec['id']}  [{rec['agent']}]  {rec['status']}  用时 {fmt_dur(rec)}")
    for key, label in (("out", "输出"), ("receipt", "回执"), ("log", "日志")):
        if rec.get(key):
            print(f"  {label}：{rec[key]}")
    for key, label in (("receipt_status", "回执状态"), ("verdict", "审查结论"),
                       ("warning", "注意"), ("error", "错误")):
        if rec.get(key):
            print(f"  {label}：{rec[key]}")


# ───────────────────────── 命令实现 ─────────────────────────

def init_project(root: Path, update_claude: bool = False) -> list[str]:
    ctx = Ctx(root)
    root = ctx.root
    for d in (ctx.orch, ctx.runs, ctx.logs, ctx.plans, ctx.tasks, ctx.receipts, ctx.reviews):
        d.mkdir(parents=True, exist_ok=True)
    made = []
    if not (root / "agents.toml").exists():
        config = DEFAULT_AGENTS_TOML.replace("python orch.py doctor", f"{cli_name()} doctor")
        (root / "agents.toml").write_text(config, encoding="utf-8")
        made.append("agents.toml")
    tpl = ctx.tasks / "_TEMPLATE.md"
    if not tpl.exists():
        tpl.write_text(TASK_TEMPLATE, encoding="utf-8")
        made.append("tasks/_TEMPLATE.md")
    cm = root / "CLAUDE.md"
    existing = cm.read_text(encoding="utf-8") if cm.exists() else ""
    if "<!-- orch:start -->" not in existing:
        sep = "\n\n" if existing and not existing.endswith("\n\n") else ""
        section = CLAUDE_SECTION.replace("python orch.py", cli_name())
        cm.write_text(existing + sep + section, encoding="utf-8")
        made.append("CLAUDE.md")
    elif update_claude:
        # 只换两个标记之间的那一段，标记外面用户自己写的内容不动。
        section = CLAUDE_SECTION.replace("python orch.py", cli_name())
        fresh = re.sub(r"<!-- orch:start -->.*?<!-- orch:end -->\n?", lambda _m: section, existing, count=1, flags=re.S)
        if fresh != existing:
            cm.write_text(fresh, encoding="utf-8")
            made.append("CLAUDE.md（工作流说明已更新到当前版本）")
    gi = root / ".gitignore"
    gtxt = gi.read_text(encoding="utf-8") if gi.exists() else ""
    need = [x for x in (".orch/", "logs/") if x not in gtxt.splitlines()]
    if need:
        gi.write_text(gtxt + ("" if not gtxt or gtxt.endswith("\n") else "\n")
                      + "# orch\n" + "\n".join(need) + "\n", encoding="utf-8")
        made.append(".gitignore")
    return made


def cmd_init(ctx: Ctx, a):
    made = init_project(ctx.root, update_claude=getattr(a, "update_claude", False))
    print(f"✓ 初始化完成：{ctx.root}")
    for m in made:
        print(f"  + {m}" + ("（追加了工作流说明）" if m == "CLAUDE.md" else ""))
    print("下一步：orch doctor" if is_frozen() else "下一步：python orch.py doctor")


AGY_INSTALL_PS = "irm https://antigravity.google/cli/install.ps1 | iex"
AGY_INSTALL_PS_NOTICE = "这一步由官方 PowerShell 脚本完成"
INSTALLERS: dict[str, dict] = {
    "node": {"label": "Node.js", "group": "base", "exe": "node", "deps": [], "mode": "script",
             "script": "winget install --id OpenJS.NodeJS.LTS -e --accept-package-agreements --accept-source-agreements"},
    "git": {"label": "Git", "group": "base", "exe": "git", "deps": [], "mode": "script",
            "script": "winget install --id Git.Git -e --accept-package-agreements --accept-source-agreements"},
    "claude": {"label": "Claude Code", "group": "agent", "exe": "claude", "deps": ["node"], "mode": "script",
               "script": "npm install -g @anthropic-ai/claude-code"},
    "codex": {"label": "Codex", "group": "agent", "exe": "codex", "deps": ["node"], "mode": "script",
              "script": "npm install -g @openai/codex"},
    "agy": {"label": "Antigravity CLI", "group": "agent", "exe": "agy", "deps": [], "mode": "script",
            "script": AGY_INSTALL_PS},
    "dsh": {"label": "DeepSeek Harness", "group": "agent", "exe": "dsh", "deps": [], "mode": "page",
            "url": "https://www.deepseek.com/harness/"},
}
_path_lock = threading.Lock()
_install_lock = threading.Lock()
_install_queue: list[str] = []
_installs: dict[str, dict] = {}
_INSTALL_STAGES = (
    ("准备环境", r"initializ|prepar|准备"),
    ("下载安装包", r"download|fetch|extract|install|下载|安装"),
    ("写入命令路径", r"\bpath\b|shim|路径"),
    ("复检可用性", r"verif|复检"),
)


def refresh_path() -> None:
    if os.name != "nt":
        return
    import winreg

    with _path_lock:
        raw_paths = [os.environ.get("PATH", "")]
        for hive, key in (
            (winreg.HKEY_CURRENT_USER, r"Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(hive, key) as env:
                    value, _ = winreg.QueryValueEx(env, "Path")
                if isinstance(value, str):
                    raw_paths.append(value)
            except OSError:
                continue
        for var, parts in (
            ("APPDATA", ("npm",)),
            ("LOCALAPPDATA", ("agy", "bin")),
            ("ProgramFiles", ("nodejs",)),
            ("ProgramFiles", ("Git", "cmd")),
            ("LOCALAPPDATA", ("Programs", "DeepSeek Harness", "resources", "runtime", "cli", "bin")),
        ):
            if base := os.environ.get(var):
                directory = Path(base, *parts)
                try:
                    if directory.is_dir():
                        raw_paths.append(str(directory))
                except OSError:
                    continue
        paths = {}
        for raw in raw_paths:
            for item in os.path.expandvars(raw).split(os.pathsep):
                if item := item.strip().strip('"'):
                    paths.setdefault(os.path.normcase(os.path.normpath(item)), item)
        os.environ["PATH"] = os.pathsep.join(paths.values())


def _install_log(kind: str) -> Path:
    return app_dir() / "installs" / f"{kind}.log"


def _install_tail(kind: str) -> list[str]:
    return log_tail(_install_log(kind)).splitlines()[-3:]


def _install_snapshot() -> dict[str, dict]:
    with _install_lock:
        statuses = copy.deepcopy(_installs)
        for kind, row in statuses.items():
            if row["state"] != "running":
                continue
            lines = _install_tail(kind)
            row["log_tail"] = lines
            if row["stage"] != "复检可用性":
                row["stage"] = next(
                    (stage for stage, pattern in reversed(_INSTALL_STAGES)
                     if re.search(pattern, "\n".join(lines), re.I)), row["stage"]
                )
                if _installs[kind]["stage"] != row["stage"]:
                    _installs[kind]["stage"] = row["stage"]
                    _events.publish("install")
        return statuses


VERSION_TTL = 600     # 版本号缓存多少秒（跑一次 --version 要起一个子进程）
_version_cache: dict[str, tuple[float, str | None]] = {}
_version_lock = threading.Lock()


def tool_version(path: str) -> str | None:
    """取工具版本号，按完整路径缓存 VERSION_TTL 秒。"""
    now = time.monotonic()
    with _version_lock:
        hit = _version_cache.get(path)
        if hit and now - hit[0] < VERSION_TTL:
            return hit[1]
    code, out = _probe([path, "--version"], timeout=5.0)
    lines = out.strip().splitlines() if code == 0 else []
    version = lines[0] if lines else None
    with _version_lock:
        _version_cache[path] = (now, version)
    return version


def tools_report(ctx: Ctx | None) -> list[dict]:
    refresh_path()
    agents = ctx.agents() if ctx is not None else {}
    tools = []
    for kind, spec in INSTALLERS.items():
        path = shutil.which(spec["exe"])
        version = tool_version(path) if path else None
        tools.append({"id": kind, "label": spec["label"], "group": spec["group"],
                      "ok": bool(path), "version": version, "can_install": True,
                      "mode": spec["mode"], "depends_on": list(spec["deps"]),
                      "agents": [name for name, agent in agents.items()
                                 if _command_name(agent.get("cmd")) == spec["exe"]]})
    statuses = _install_snapshot()
    for tool in tools:
        tool["install"] = statuses.get(tool["id"])
    return tools


def _run_installer(kind: str) -> int:
    script = INSTALLERS[kind]["script"]
    log = _install_log(kind)
    log.parent.mkdir(parents=True, exist_ok=True)
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}
    with log.open("wb") as output:
        try:
            if kind == "agy":
                output.write((AGY_INSTALL_PS_NOTICE + "\n").encode("utf-8"))
                output.flush()
                argv = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", AGY_INSTALL_PS]
            else:
                argv = script.split()
                if argv[0] == "winget" and IS_WIN:
                    argv[0] = "winget.exe"
            result = subprocess.run(
                procs.resolve_command(argv), stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, shell=False, **kw,
            )
        except OSError as exc:
            output.write(f"{exc}\n".encode("utf-8"))
            return 127
    return result.returncode


def _install_worker() -> None:
    while True:
        with _install_lock:
            if not _install_queue:
                return
            kind = _install_queue[0]
            row = _installs[kind]
            row.update(state="running", stage="准备环境", started=now_iso())
            _events.publish("install")
        code = None
        ok = False
        try:
            refresh_path()
            code = _run_installer(kind)
            with _install_lock:
                row["stage"] = "复检可用性"
                _events.publish("install")
            refresh_path()
            ok = code == 0 and bool(shutil.which(INSTALLERS[kind]["exe"]))
            lines = _install_tail(kind)
        except OSError as exc:
            lines = [str(exc)]
        with _version_lock:
            _version_cache.clear()
        with _install_lock:
            row.update(state="done" if ok else "failed", stage="复检可用性", ended=now_iso(),
                       exit_code=code, log_tail=lines)
            _install_queue.pop(0)
            _events.publish("install")
            if not _install_queue:
                return


def _queue_install(kind: str) -> list[str]:
    refresh_path()
    with _install_lock:
        start = not _install_queue

        def add(tool: str):
            if tool in _install_queue:
                return
            spec = INSTALLERS[tool]
            for dep in spec["deps"]:
                if not shutil.which(INSTALLERS[dep]["exe"]):
                    add(dep)
            _install_queue.append(tool)
            _installs[tool] = {"state": "queued", "stage": "准备环境", "started": None,
                               "ended": None, "exit_code": None, "log_tail": []}
            _events.publish("install")

        if kind == "all":
            for tool, spec in INSTALLERS.items():
                if tool != "agy" and spec["mode"] == "script" and not shutil.which(spec["exe"]):
                    add(tool)
        else:
            add(kind)
        queue = _install_queue.copy()
        if start and queue:
            threading.Thread(target=_install_worker, daemon=True).start()
        return queue


def doctor_report(ctx: Ctx) -> dict:
    refresh_path()
    git_path = shutil.which("git")
    agents = []
    for name, ag in ctx.agents().items():
        cmd = ag.get("cmd") or []
        ok = bool(cmd) and cli_block(ctx, name) is None
        name_on_path = _command_name(cmd)
        install_kind = next((kind for kind, spec in INSTALLERS.items() if name_on_path == spec["exe"]), None)
        agents.append({"name": name, "label": ag.get("label", name), "ok": ok, "cmd": cmd,
                       "missing": None if ok else str(cmd[0]) if cmd else "?",
                        "install_kind": install_kind,
                       "quota": quota_block(ctx, name)})
    return {"ok": bool(git_path) and all(agent["ok"] for agent in agents),
            "git": {"ok": bool(git_path), "path": git_path}, "agents": agents,
            "lanes": effective_lanes(ctx.cfg)}


# ───────────────────────── 账号与额度 ─────────────────────
# 两条原则：
# 1. 登录走各家官方命令。Orch 不读它们的凭据文件，不碰密码和令牌，只运行官方的「查状态」命令。
# 2. API key 只从环境变量读。Orch 不保存 key，接口只回「配没配」和末 4 位，用来查余额。

ACCOUNT_KINDS = {
    "claude": {"label": "Claude", "status": ["auth", "status", "--json"], "login": ["auth", "login"]},
    "codex": {"label": "ChatGPT", "status": ["login", "status"], "login": ["login"]},
    # Antigravity 没有查询登录状态的命令；直接运行 agy 会在没登录时引导登录。
    "agy": {"label": "Gemini", "status": None, "login": []},
}
DEFAULT_PROVIDERS = {"deepseek": {"label": "DeepSeek", "key_env": "DEEPSEEK_API_KEY", "balance": "deepseek"}}
ACCOUNT_TTL = 60      # 登录状态缓存多少秒（查一次要起一个子进程）
BALANCE_TTL = 300     # 余额缓存多少秒
_account_cache: dict = {}
_account_lock = threading.Lock()


def account_kind(cmd) -> str | None:
    """agent 的命令属于哪家的账号体系（看可执行文件名）。"""
    name = _command_name(cmd)
    return name if name in ACCOUNT_KINDS else None


def mask_account(text: str | None) -> str | None:
    """邮箱只留头尾，看板可能被投屏或截图。"""
    if not text or "@" not in text:
        return text or None
    local, _, domain = text.partition("@")
    shown = local if len(local) <= 2 else local[:2] + "…" + local[-1]
    return f"{shown}@{domain}"


def _cached(key, ttl: float, fresh: bool, compute):
    now = time.monotonic()
    with _account_lock:
        hit = _account_cache.get(key)
        if hit and not fresh and now - hit[0] < ttl:
            return hit[1]
    value = compute()
    with _account_lock:
        _account_cache[key] = (now, value)
    return value


def _probe(args: list[str], timeout: float = 8.0) -> tuple[int | None, str]:
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        command, extra = procs.resolve_launch(args)
        p = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, env=procs.launch_env(extra),
                           timeout=timeout, encoding="utf-8", errors="replace", shell=False, **kw)
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def check_account(kind: str, exe: str) -> dict:
    """运行官方的状态命令，整理成 {state, detail, account}。state: in / out / unknown。"""
    status = ACCOUNT_KINDS[kind]["status"]
    if status is None:
        return {"state": "unknown", "detail": "它没有提供查询登录状态的命令，派一句话过去才知道", "account": None}
    code, out = _probe([exe, *status])
    if code is None:
        return {"state": "unknown", "detail": "状态命令没有响应", "account": None}
    if kind == "claude":
        try:
            data = json.loads(out[out.index("{"):out.rindex("}") + 1])
        except ValueError:
            return {"state": "unknown", "detail": "看不懂状态命令的输出，可能是版本太旧", "account": None}
        if not data.get("loggedIn"):
            return {"state": "out", "detail": "", "account": None}
        how = {"claude.ai": "订阅账号", "console": "API 账号", "api_key": "API key"}.get(
            str(data.get("authMethod") or ""), str(data.get("authMethod") or ""))
        plan = data.get("subscriptionType")
        detail = how + (f"（{plan}）" if plan else "")
        return {"state": "in", "detail": detail, "account": mask_account(data.get("email"))}
    low = out.lower()
    if "not logged in" in low or "logged out" in low:
        return {"state": "out", "detail": "", "account": None}
    if "logged in" in low:
        detail = "ChatGPT 账号" if "chatgpt" in low else "API key" if "api key" in low else ""
        return {"state": "in", "detail": detail, "account": None}
    return {"state": "unknown", "detail": "看不懂状态命令的输出", "account": None}


def deepseek_balance(key: str, url: str = "https://api.deepseek.com/user/balance") -> dict:
    req = Request(url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    try:
        with urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except HTTPError as e:
        return {"ok": False, "error": "key 无效或已停用" if e.code in (401, 403) else f"查询失败（HTTP {e.code}）"}
    except (OSError, ValueError):
        return {"ok": False, "error": "查询失败，可能是网络不通"}
    items = [{"currency": str(b.get("currency") or ""), "total": str(b.get("total_balance") or "0"),
              "granted": str(b.get("granted_balance") or "0"), "topped_up": str(b.get("topped_up_balance") or "0")}
             for b in data.get("balance_infos") or [] if isinstance(b, dict)]
    return {"ok": True, "available": bool(data.get("is_available")), "items": items}


def accounts_report(ctx: Ctx, fresh: bool = False, now: dt.datetime | None = None) -> dict:
    refresh_path()
    now = now or dt.datetime.now().astimezone()
    accounts: dict[str, dict] = {}
    for name, ag in ctx.agents().items():
        kind = account_kind(ag.get("cmd"))
        if not kind:
            continue
        row = accounts.get(kind)
        if row:
            row["agents"].append(name)          # claude 和 claude-review 用的是同一个登录
            continue
        exe = shutil.which(str(ag["cmd"][0]))
        row = {"kind": kind, "label": ACCOUNT_KINDS[kind]["label"], "agents": [name],
               "color": ag.get("color"), "can_login": bool(exe), "account": None, "quota": []}
        if exe:
            row.update(_cached(("account", kind, exe), ACCOUNT_TTL, fresh, lambda k=kind, e=exe: check_account(k, e)))
        else:
            row.update(state="missing", detail=f"没有找到命令 {ag['cmd'][0]}")
        if ag.get("quota_probe") == "codex":
            snap = codex_rate_snapshot() or {}
            for win, label in (("primary", "5 小时"), ("secondary", "本周")):
                w = snap.get(win)
                if w and w.get("resets_at", 0) > now.timestamp():
                    row["quota"].append({"label": label, "used": round(float(w["used_percent"])),
                                         "resets": dt.datetime.fromtimestamp(w["resets_at"]).astimezone().isoformat(timespec="minutes")})
        row["blocked"] = quota_block(ctx, name, now)
        accounts[kind] = row

    providers = []
    table = ctx.cfg.get("providers")
    for pid, conf in (table if isinstance(table, dict) and table else DEFAULT_PROVIDERS).items():
        if not isinstance(conf, dict) or not conf.get("key_env"):
            continue
        env = str(conf["key_env"])
        key = (os.environ.get(env) or "").strip()
        row = {"id": pid, "label": conf.get("label") or pid, "key_env": env, "configured": bool(key),
               "tail": key[-4:] if len(key) >= 12 else "", "balance": None}
        if key and conf.get("balance") == "deepseek":
            digest = hashlib.sha256(key.encode()).hexdigest()[:12]   # 缓存键不放 key 本身
            row["balance"] = _cached(("balance", pid, digest), BALANCE_TTL, fresh, lambda k=key: deepseek_balance(k))
        providers.append(row)

    since = now - dt.timedelta(days=7)
    usage: dict[str, dict] = {}
    for run in ctx.list_runs():
        created = parse_iso(run.get("created"))
        if not created or created < since or run.get("agent") == "selftest":
            continue
        u = usage.setdefault(run["agent"], {"agent": run["agent"], "runs": 0, "failed": 0, "seconds": 0})
        u["runs"] += 1
        u["failed"] += run.get("status") in ("failed", "lost") and not run.get("handed_to_agent")   # 额度交接不算失败
        a, b = parse_iso(run.get("started") or run.get("created")), parse_iso(run.get("ended"))
        if a and b:
            u["seconds"] += max(0, int((b - a).total_seconds()))
    return {"accounts": list(accounts.values()), "providers": providers,
            "usage": sorted(usage.values(), key=lambda u: -u["seconds"]),
            "platform": "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux",
            "checked": now.isoformat(timespec="seconds")}


def open_login_terminal(kind: str) -> dict:
    """新开一个终端窗口运行官方登录命令。命令只来自上面的固定表，不接受请求里传来的内容。"""
    spec = ACCOUNT_KINDS.get(kind)
    if not spec:
        return {"ok": False, "error": "不认识的账号类型"}
    refresh_path()
    words = [kind, *spec["login"]]
    line = " ".join(words)
    try:
        argv, extra = procs.resolve_launch(words)
        env = procs.launch_env(extra)
        if os.name == "nt":
            # Windows Terminal 的新标签页不继承这里的环境变量；垫片要求额外变量时直接开新控制台
            terminal = None if extra else shutil.which("wt.exe")
            if terminal:
                try:
                    subprocess.Popen([terminal, "new-tab", *argv], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, shell=False)
                except OSError:
                    terminal = None
            if not terminal:
                subprocess.Popen(argv, creationflags=subprocess.CREATE_NEW_CONSOLE, env=env, shell=False)
        elif sys.platform == "darwin":
            import shlex

            command = json.dumps(shlex.join(argv), ensure_ascii=False)
            subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script {command}',
                              "-e", 'tell application "Terminal" to activate'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
        else:
            term = next((t for t in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm") if shutil.which(t)), None)
            if not term:
                return {"ok": False, "error": f"没找到可用的终端程序，请自己打开终端运行：{line}", "command": line}
            subprocess.Popen([term, "--" if term == "gnome-terminal" else "-e", *argv],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
    except FileNotFoundError:
        return {"ok": False, "error": f"没有找到命令 {kind}，先安装它"}
    except OSError as e:
        return {"ok": False, "error": f"打开终端失败：{e}。请自己打开终端运行：{line}", "command": line}
    with _account_lock:      # 登录完要立刻看到新状态
        for key in [k for k in _account_cache if k[0] == "account" and k[1] == kind]:
            _account_cache.pop(key, None)
    return {"ok": True, "command": line}


def cmd_doctor(ctx: Ctx, a):
    print(f"Python  {sys.version.split()[0]}  ✓")
    print(f"项目    {ctx.root}")
    report = doctor_report(ctx)
    git_path = report["git"]["path"]
    print(f"git     {'✓ ' + git_path if git_path else '✗ 没找到'}")
    print("\nagents:")
    for agent in report["agents"]:
        name = agent["name"]
        mark = "✓" if agent["ok"] else "✗"
        print(f"  {mark} {name:<16} {ctx.agents()[name].get('role', '')}")
        print(f"      {' '.join(map(str, agent['cmd']))}")
        if not agent["ok"]:
            print(f"      → 没找到「{agent['missing']}」，请安装或检查 PATH")
        if agent["quota"]:
            print(f"      ⚠ 额度：{agent['quota']}")
    lanes = report["lanes"]
    if lanes:
        print("\n分道（派活单写「类型：复杂/简单/调研」，或 dispatch --lane）：")
        for ln, chain in lanes.items():
            print(f"  {ln:<10} {' → '.join(map(str, chain))}")
    print("\n" + ("全部就绪 (๑•̀ㅂ•́)و✧" if report["ok"] else "有东西没装好，按上面的提示处理 (；´Д｀)"))


def read_prompt(a) -> str:
    parts = []
    if getattr(a, "file", None):
        p = Path(a.file)
        if not p.exists():
            die(f"找不到文件 {a.file}")
        parts.append(p.read_text(encoding="utf-8"))
    if getattr(a, "prompt", None):
        parts.append(" ".join(a.prompt))
    if not parts and not sys.stdin.isatty():
        parts.append(sys.stdin.read())
    text = "\n\n".join(x for x in parts if x.strip())
    if not text.strip():
        die("没有任务内容：写在命令后面，或用 -f 指定文件")
    return text


def cmd_run(ctx: Ctx, a):
    prompt = read_prompt(a)
    title = a.title or prompt.strip().splitlines()[0][:60]
    out = Path(a.out) if a.out else None
    if not getattr(a, "no_skills", False):
        prompt += skills_note(ctx, prompt)
    task = None
    if getattr(a, "task", None):
        tp = Path(a.task)
        task = ctx.rel(tp) if tp.exists() else str(a.task).replace("\\", "/")
    rec = create_run(ctx, a.agent, "run", title, prompt, out=(ctx.root / out) if out else None, task=task)
    sys.exit(launch(ctx, rec, a.bg))


def cmd_plan(ctx: Ctx, a):
    req = read_prompt(a)
    agent = a.agent or ctx.setting("default_plan_agent", "gemini")
    out = ctx.plans / f"{dt.date.today():%Y%m%d}-{dt.datetime.now():%H%M}-{agent}.md"
    prompt = PLAN_PROMPT.replace("<<REQ>>", req)
    prompt += skills_note(ctx, prompt)
    rec = create_run(ctx, agent, "plan", "独立方案：" + req.strip().splitlines()[0][:50],
                     prompt, out=out)
    sys.exit(launch(ctx, rec, a.bg))


def cmd_dispatch(ctx: Ctx, a):
    tp = Path(a.task)
    if not tp.exists():
        die(f"找不到派活单 {a.task}")
    body = tp.read_text(encoding="utf-8")
    tier = task_tier(body)
    if tier and not AppState().settings()["auto_model"]:
        tier = None
    lane = getattr(a, "lane", None) or task_lane(body)
    lanes = effective_lanes(ctx.cfg)
    if a.to:
        chain = [a.to]          # 指定了 --to 就只用它，不自动换人
    elif lane and lanes.get(lane):
        chain = [str(x) for x in lanes[lane]]
    else:
        chain = [str(x) for x in lanes.get("default") or [ctx.setting("default_dispatch_to", "deepseek")]]
    for item in chain:
        for ag in chain_members(item):
            ctx.agent(ag)  # 校验
    if a.to:
        agent, rest, skipped = a.to, [], []
    else:
        agent, rest, skipped = pick_agent(ctx, chain)
    for s in skipped:
        print(f"↷ 跳过 {s}")
    if agent is None:
        die("这条道上的 agent 都不可用：" + "；".join(skipped)
            + f"\n  确实要派，用 --to <agent> 指定；或 {cli_name()} quota --clear <agent>", code=2)
    task_rel = ctx.rel(tp)
    if agent == COMMANDER:
        print(f"↩ 按分工交还{COMMANDER_LABEL}：{task_rel}（{lane or 'default'} 道）")
        print("  主控请在自己的会话里直接完成这张单。")
        sys.exit(4)
    receipt = ctx.receipts / f"{tp.stem}.json"
    for old_r in [receipt] + [receipt.with_name(f"{tp.stem}.{ag}.json") for ag in chain_members(agent)]:
        if old_r.exists():
            old_r.rename(old_r.with_name(f"{old_r.stem}.{dt.datetime.now():%m%d-%H%M%S}.old.json"))
    prompt = body + skills_note(ctx, body) + DISPATCH_SUFFIX.replace("<<RECEIPT>>", ctx.rel(receipt)).replace("<<TASK>>", task_rel)
    m = re.search(r"^#\s*(?:派活单[:：]\s*)?(.+)$", body, re.M)
    title = (m.group(1).strip() if m else tp.stem)[:60]
    if rest:
        print(f"  道：{lane}  {' → '.join([agent] + rest)}（额度不够时自动往后交）")
    members = chain_members(agent)
    if len(members) > 1:  # 并行分工：每人一条记录，都在后台跑
        for ag in members:
            rec = create_run(ctx, ag, "dispatch", title,
                             group_prompt(prompt, ctx.rel(receipt), members, ag, task_rel),
                             task=task_rel, receipt=group_receipt(ctx.rel(receipt), ag),
                              lane=lane, chain=[], group=members, **_tier_fields(ctx.agent(ag), tier))
            launch(ctx, rec, True)
        sys.exit(0)
    rec = create_run(ctx, agent, "dispatch", title, prompt, task=task_rel, receipt=ctx.rel(receipt),
                     lane=lane, chain=rest, **_tier_fields(ctx.agent(agent), tier))
    sys.exit(launch(ctx, rec, not a.fg))


def cmd_review(ctx: Ctx, a):
    agent = a.agent or ctx.setting("default_review_agent", "claude-review")
    branch = git(ctx.root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    base = a.base
    diff = git(ctx.root, "diff", f"{base}...HEAD") if not a.working else git(ctx.root, "diff", "HEAD")
    if not diff.strip():
        die(f"和 {base} 相比没有改动，不需要审查")
    max_r = int(ctx.setting("max_review_rounds", 2))
    done_rounds = [r for r in ctx.list_runs()
                   if r.get("kind") == "review" and r.get("branch") == branch and r["status"] == "done"]
    rnd = len(done_rounds) + 1
    if rnd > max_r and not a.force:
        die(f"分支 {branch} 已经审查了 {len(done_rounds)} 轮（上限 {max_r}）。"
            "请人工决定；确实要再审就加 --force", code=2)
    out = ctx.reviews / f"{dt.datetime.now():%Y%m%d-%H%M}-{re.sub(r'[^\w.-]', '_', branch)}-r{rnd}.md"
    prompt = (REVIEW_PROMPT.replace("<<ROUND>>", str(rnd)).replace("<<MAX>>", str(max_r))
              .replace("<<BASE>>", base).replace("<<BRANCH>>", branch).replace("<<DIFF>>", diff))
    rec = create_run(ctx, agent, "review", f"审查 {branch} 第{rnd}轮", prompt, out=out,
                     branch=branch, round=rnd)
    sys.exit(launch(ctx, rec, a.bg))


def cmd_status(ctx: Ctx, a):
    recs = ctx.list_runs(None if a.all else 15)
    if not recs:
        print("还没有任何任务。试试：python orch.py run gemini \"你好\"")
        return
    icon = {"queued": "…", "running": "▶", "done": "✓", "failed": "✗", "stopped": "■", "lost": "?"}
    print(f"{'ID':<18} {'AGENT':<16} {'类型':<8} {'状态':<10} {'用时':>7}  标题")
    for r in recs:
        st = f"{icon.get(r['status'], ' ')} {r['status']}"
        extra = ""
        if r.get("verdict"):
            extra = f"  [{r['verdict']}]"
        elif r.get("handed_to_agent"):
            extra = f"  ↪ 额度用完，交给 {r['handed_to_agent']}"
        elif r.get("warning"):
            extra = "  ⚠"
        print(f"{r['id']:<18} {r['agent']:<16} {r.get('kind', ''):<8} {st:<10} {fmt_dur(r):>7}  "
              f"{r.get('title', '')}{extra}")


def cmd_clear(ctx: Ctx, a):
    try:
        if a.restore is not None:
            if not ARCHIVE_BATCH.fullmatch(a.restore):
                die("归档批次格式应为 YYYYmmdd-HHMMSS-xxx")
            result = restore_history(ctx, a.restore)
            if not result["ok"]:
                die(f"找不到归档批次 {a.restore}")
            print(f"已恢复 {result['restored']} 条记录。")
            return
        if not a.yes:
            counts = history_counts(ctx)
            try:
                answer = input(f"会清掉 {counts['finished']} 条已结束的记录，"
                               f"正在运行的 {counts['active']} 个任务不受影响。继续？[y/N]")
            except EOFError:
                return
            if answer.strip().lower() not in ("y", "yes"):
                return
        result = clear_history(ctx)
    except OSError as e:
        die(f"处理历史归档失败：{e}")
    batch = result["batch"]
    print(f"已清空 {result['archived']} 条记录（归档 {batch}）。"
          f"要恢复：{cli_name()} clear --restore {batch}")


def cmd_logs(ctx: Ctx, a):
    rid = ctx.resolve_id(a.id)
    rec = ctx.load_run(rid)
    lp = ctx.root / rec["log"]
    for _ in range(50):
        if lp.exists():
            break
        time.sleep(0.1)
    if not lp.exists():
        die("还没有日志（任务可能还在排队）")
    with open(lp, "rb") as f:
        while True:
            chunk = f.read()
            if chunk:
                sys.stdout.buffer.write(chunk)
                sys.stdout.flush()
            if not a.follow:
                break
            if ctx.reconcile(ctx.load_run(rid))["status"] not in ACTIVE:
                rest = f.read()
                if rest:
                    sys.stdout.buffer.write(rest)
                break
            time.sleep(0.5)


def cmd_wait(ctx: Ctx, a):
    ids = [ctx.resolve_id(x) for x in a.ids]
    deadline = time.time() + a.timeout
    pending = set(ids)
    while pending and time.time() < deadline:
        for rid in list(pending):
            rec = ctx.reconcile(ctx.load_run(rid))
            if rec["status"] in ACTIVE:
                continue
            if rec.get("returned_to_commander"):
                pending.discard(rid)
                print(f"↩ {rid} [{rec['agent']}] 额度用完：按分工交还{COMMANDER_LABEL}，"
                      f"请主控自己完成 {rec.get('task') or '这张单'}")
                continue
            if rec.get("handed_to_agent") and not rec.get("handed_to"):
                continue  # 正在交接，新任务马上建好
            pending.discard(rid)
            if rec.get("handed_to"):  # 额度用完已交接：改等接手的那个（并行分工就等所有人）
                nids = rec.get("handed_to_all") or [rec["handed_to"]]
                print(f"↪ {rid} [{rec['agent']}] 额度用完，已交给 {rec['handed_to_agent']}  "
                      f"id={' '.join(nids)}")
            elif rec.get("escalated_to"):
                nids = [rec["escalated_to"]]
                print(f"↪ {rid} [{rec['agent']}] 自动升档  id={nids[0]}")
            else:
                continue
            pos = ids.index(rid)
            ids[pos:pos + 1] = nids
            pending.update(nids)
        if pending:
            time.sleep(1)
    worst = 0
    for rid in ids:
        rec = ctx.load_run(rid)
        if rec.get("returned_to_commander"):
            worst = max(worst, 4)
            continue
        if rid in pending:
            print(f"… {rid} 仍在运行（已用 {fmt_dur(rec)}），稍后再 wait")
            worst = max(worst, 3)
        else:
            print_result(ctx, rec)
            if rec["status"] != "done":
                worst = max(worst, 1)
    sys.exit(worst)


def cmd_quota(ctx: Ctx, a):
    if a.clear:
        q = load_quota(ctx)
        if q.pop(a.clear, None) is None:
            print(f"{a.clear} 没有额度记录")
        else:
            quota_file(ctx).write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"✓ 已清除 {a.clear} 的额度记录")
        return
    snap = codex_rate_snapshot()
    for name, cfg in ctx.agents().items():
        line = quota_block(ctx, name) or "可用"
        if cfg.get("quota_probe") == "codex" and snap:
            parts = []
            for win, label in (("primary", "5 小时"), ("secondary", "本周")):
                if w := snap.get(win):
                    reset = dt.datetime.fromtimestamp(w["resets_at"]).astimezone()
                    parts.append(f"{label} {w['used_percent']:.0f}%（{reset:%m-%d %H:%M} 重置）")
            line += "  ·  " + "，".join(parts)
        print(f"  {name:<16} {line}")


def cmd_stop(ctx: Ctx, a):
    rid = ctx.resolve_id(a.id)
    msg = stop_run(ctx, rid)
    print(msg)


def stop_run(ctx: Ctx, rid: str, supervisor: RunSupervisor | None = None) -> str:
    rec = ctx.reconcile(ctx.load_run(rid))
    if rec["status"] not in ACTIVE:
        return f"{rid} 已经是 {rec['status']}，不用停"
    if supervisor is None or not supervisor.stop(rid):
        (ctx.runs / f"{rid}.stop").write_text(now_iso(), encoding="utf-8")
        if rec.get("pid"):
            kill_tree(rec["pid"])
    for _ in range(30):
        if ctx.load_run(rid)["status"] not in ACTIVE:
            break
        time.sleep(0.1)
    rec = ctx.load_run(rid)
    if rec["status"] in ACTIVE:
        rec.update(status="stopped", ended=now_iso())
        ctx.save_run(rec)
    return f"■ 已停止 {rid}"


def cmd_worker(ctx: Ctx, a):
    try:
        execute(ctx, a.id, echo=False)
    except Exception as e:  # 记录下来，避免卡在 running
        try:
            rec = ctx.load_run(a.id)
            rec.update(status="failed", ended=now_iso(), error=f"worker 异常：{e!r}")
            ctx.save_run(rec)
        finally:
            raise


# ───────────────────────── 看板 ─────────────────────────

RECENT_SECONDS = 8
FALLBACK_COLORS = ["#E07A55", "#6E9BFF", "#3FC8B4", "#C792EA", "#F2C46D", "#F07F9C"]

WF_LABELS = {"plan": "并列方案", "dispatch": "派活执行", "review": "代码审查",
             "accept": "交互验收", "call": "通用调用"}


def agent_color(key: str, cfg: dict | None = None) -> str:
    """agents.toml 里配了 color 就用它，否则按 key 稳定地取一个备用色。"""
    c = str((cfg or {}).get("color") or "").strip()
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
        return c
    return FALLBACK_COLORS[zlib.crc32(key.encode("utf-8")) % len(FALLBACK_COLORS)]


def classify_run(rec: dict) -> str:
    """把一条任务归到看板流转图的去程边 id。"""
    kind = rec.get("kind")
    if kind == "plan":
        return "plan"
    if kind == "dispatch":
        return "dispatch"
    if kind == "review":
        return "review"
    if kind == "run":
        title = str(rec.get("title") or "")
        if str(rec.get("out") or "").startswith("reviews/") \
                or "验收" in title or "accept" in title.lower():
            return "accept"
    return "call"


_REWORK_SUFFIX = re.compile(r"[-_.](?:fix|rework|redo|返工|修复)[-_]?\d*$", re.I)
_TOKEN_NOISE = {"gemini", "claude", "codex", "chatgpt", "deepseek", "accept", "recheck", "review",
                "brief", "fix", "rework", "tasks", "reviews", "plans", "exec"}
THREAD_GUESS_HOURS = 12


def task_root(task: str | None) -> str | None:
    """派活单路径 → 这条任务线的名字。返工单（xxx-fix1.md）归到原单（xxx）名下。"""
    if not task:
        return None
    stem = Path(str(task).replace("\\", "/")).stem
    while True:
        cut = _REWORK_SUFFIX.sub("", stem)
        if cut == stem or not cut:
            return stem
        stem = cut


def _name_tokens(*texts) -> set[str]:
    out = set()
    for text in texts:
        for tok in re.findall(r"[a-z][a-z0-9]{2,}|[\u4e00-\u9fff]{2,}", str(text or "").lower()):
            if tok not in _TOKEN_NOISE:
                out.add(tok)
    return out


def _step_outcome(run: dict, kind: str) -> str:
    """一步的结果，看板按它画端点。"""
    status = run.get("status")
    if status in ("running", "queued"):
        return "running"
    if run.get("handed_to_agent"):
        return "handed"                      # 额度用完，交给了下一位
    if status != "done":
        return status or "failed"            # failed / lost / stopped
    if kind == "dispatch":
        receipt = run.get("receipt_status")
        if receipt == "done":
            return "delivered"
        if receipt in ("partial", "blocked"):
            return receipt
        return "noreceipt" if run.get("receipt") else "delivered"
    verdict = run.get("verdict")
    if verdict == "APPROVE":
        return "pass"
    if verdict == "REQUEST_CHANGES":
        return "rework"
    return "reviewed" if kind in ("accept", "review") else "delivered"


def _thread_status(steps: list[dict]) -> str:
    """一条任务线现在的状态，由最后一步决定。"""
    if any(s["outcome"] == "running" for s in steps):
        return "running"
    last = steps[-1]["outcome"]
    return {"pass": "pass", "rework": "rework", "reviewed": "reviewed",
            "delivered": "unreviewed"}.get(last, "attention")


def compute_threads(runs: list[dict]) -> dict:
    """把运行记录按任务归组：一条线 = 一张派活单从派出、验收到返工的全过程。

    归组依据，从可靠到不可靠：
    1. 派活记录里的 task（派活单路径）。返工单 xxx-fix1.md 归到 xxx 名下。
    2. run --task 显式写明是哪张单的验收。
    3. 没写明的验收：归到它开始前最近交付的那条线（12 小时内，名字有重合的优先），并标记为推测。
    方案、分支审查和其他调用没有对应的派活单，放进 loose。
    """
    ordered = sorted(runs, key=lambda r: r.get("created") or "")
    threads: dict[str, dict] = {}

    def add(root: str, run: dict, kind: str, inferred: bool = False):
        th = threads.setdefault(root, {"id": root, "title": run.get("title") or root,
                                       "task": run.get("task"), "steps": []})
        th["steps"].append({
            "id": run["id"], "agent": run.get("agent"), "kind": kind,
            "outcome": _step_outcome(run, kind), "status": run.get("status"),
            "created": run.get("created"), "started": run.get("started"), "ended": run.get("ended"),
            "task": run.get("task"), "inferred": inferred,
        })

    for run in ordered:
        if run.get("kind") == "dispatch":
            add(task_root(run.get("task")) or run["id"], run, "dispatch")

    loose: list[str] = []
    for run in ordered:
        if run.get("kind") == "dispatch":
            continue
        kind = classify_run(run)
        root = task_root(run.get("task"))
        if root:
            add(root, run, kind)
            continue
        if kind == "accept":
            guess = _guess_thread(run, threads)
            if guess:
                add(guess, run, kind, inferred=True)
                continue
        loose.append(run["id"])

    result = []
    for th in threads.values():
        steps = sorted(th["steps"], key=lambda s: s.get("created") or "")
        for i, step in enumerate(steps):
            # 验收没给出明确结论，但后面又派了返工单：按"被退回"显示。
            if step["outcome"] == "reviewed" and any(n["kind"] == "dispatch" for n in steps[i + 1:]):
                step["outcome"] = "rework"
        seconds = 0
        for step in steps:
            a, b = parse_iso(step.get("started") or step.get("created")), parse_iso(step.get("ended"))
            if a and b:
                seconds += max(0, int((b - a).total_seconds()))
        tasks = {s["task"] for s in steps if s["kind"] == "dispatch" and s.get("task")}
        result.append({
            "id": th["id"], "title": th["title"], "task": th["task"], "steps": steps,
            "status": _thread_status(steps), "rounds": max(1, len(tasks)), "seconds": seconds,
            "updated": max((s.get("ended") or s.get("started") or s.get("created") or "") for s in steps),
        })
    result.sort(key=lambda t: t["updated"], reverse=True)
    return {"threads": result, "loose": list(reversed(loose))}


def _guess_thread(run: dict, threads: dict[str, dict]) -> str | None:
    """没写明对应哪张单的验收：找它开始前最近交付的那条线。"""
    t0 = parse_iso(run.get("created"))
    if not t0:
        return None
    mine = _name_tokens(Path(str(run.get("out") or "")).stem, run.get("title"))
    best = None
    for root, th in threads.items():
        ends = []
        for s in th["steps"]:
            if s["kind"] != "dispatch":
                continue
            t = parse_iso(s.get("ended") or s.get("created"))
            if t and t <= t0 and (t0 - t).total_seconds() <= THREAD_GUESS_HOURS * 3600:
                ends.append(t)
        if not ends:
            continue
        overlap = bool(mine & _name_tokens(root, th.get("title")))
        key = (overlap, max(ends))
        if best is None or key > best[0]:
            best = (key, root)
    return best[1] if best else None


def _wf_dt(value, now: dt.datetime):
    d = parse_iso(value)
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=now.tzinfo)
    return d


def character_states(runs: list[dict], now: dt.datetime, hold_minutes: int = 60) -> dict[str, dict]:
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    active = [r for r in runs if r.get("status") in ACTIVE]
    finished = [r for r in runs if r.get("status") in FINISHED]
    epoch = dt.datetime.min.replace(tzinfo=now.tzinfo)
    hold = dt.timedelta(minutes=hold_minutes)

    def active_since(rec):
        return rec.get("started") or rec.get("created")

    def working_since(rec):
        return _wf_dt(active_since(rec), now) or epoch

    def ended_at(rec):
        return _wf_dt(rec.get("ended"), now) or epoch

    def state_info(state, rec=None, since=None, detail=""):
        rec = rec or {}
        return {"state": state, "agent": rec.get("agent"), "run_id": rec.get("id"),
                "title": rec.get("title") or "", "since": since, "detail": detail}

    states = {}
    for character, agents in CHARACTERS.items():
        own = max((r for r in active if r.get("agent") in agents), key=working_since, default=None)
        if own is not None:
            detail = "工作中"
            if character == "claude":
                is_review = own.get("agent") == "claude-review" or classify_run(own) == "review"
                detail = "审查中" if is_review else "执行中"
            states[character] = state_info("working", own, active_since(own), detail)
            continue
        if character == "claude" and active:
            run = max(active, key=working_since)
            states[character] = state_info("working", run, active_since(run), (f"统筹中 · {len(active)} 项并行" if len(active) > 1 else "统筹中 · 1 项进行中"))
            continue

        candidates = finished if character == "claude" else (r for r in finished if r.get("agent") in agents)
        run = max(candidates, key=ended_at, default=None)
        if run is None or run["status"] == "stopped" or ended_at(run) < now - hold:
            states[character] = state_info("idle")
            continue
        detail = ""
        status = run["status"]
        if status in ("failed", "lost"):
            handoff = run.get("handed_to_agent")
            if handoff:
                detail = f"额度用完，已交给 {handoff}"
            else:
                detail = run.get("error") or ("失联" if status == "lost" else "")
            status = "failed"
        elif character == "claude" and classify_run(run) == "review" and run.get("verdict") == "REQUEST_CHANGES":
            status, detail = "failed", "需要返工"
        states[character] = state_info(status, run, run.get("ended"), detail)
    return states


def compute_workflow(agents: dict, runs: list[dict], settings: dict,
                     now: dt.datetime) -> dict:
    """看板流转图的纯函数：节点、去程/回程边、阶段。见 plans/2026-11-24-final.md §1.1。"""
    settings = settings or {}
    commander = settings.get("commander", "claude")
    roles = {
        "plan": settings.get("default_plan_agent", "gemini"),
        "dispatch": settings.get("default_dispatch_to", "deepseek"),
        "review": settings.get("default_review_agent", "claude-review"),
    }
    active = [r for r in runs if r.get("status") in ACTIVE]
    counts = {"plan": 0, "dispatch": 0, "review": 0, "accept": 0, "call": 0}
    for r in runs:
        counts[classify_run(r)] += 1

    def edge_base(rec: dict, eid: str, to: str, label: str) -> dict:
        return {"id": eid, "from": rec.get("agent", ""), "to": to, "label": label,
                "run_id": rec.get("id", ""), "title": rec.get("title", ""),
                "status": rec.get("status", "")}

    active_edges = []
    for r in active:
        eid = classify_run(r)
        e = edge_base(r, eid, r.get("agent", ""), WF_LABELS[eid])
        e["from"] = commander
        e["started"] = r.get("started")
        active_edges.append(e)

    recent_edges = []
    for r in runs:
        st = r.get("status")
        if st not in ("done", "failed"):
            continue
        ended = _wf_dt(r.get("ended"), now)
        if ended is None or (now - ended).total_seconds() > RECENT_SECONDS:
            continue
        eid = classify_run(r)
        if st == "failed":
            back, to, label = "failed", commander, "失败"
        elif eid == "plan":
            back, to, label = "proposal", "user", "呈交裁定"
        elif eid == "dispatch":
            back, to, label = "receipt", commander, "交付回执"
        elif eid == "review":
            verdict = r.get("verdict")
            if verdict == "APPROVE":
                back, to, label = "approved", "user", "审查通过"
            elif verdict == "REQUEST_CHANGES":
                back, to, label = "rework", roles["dispatch"], "返工"
            else:
                continue
        elif eid == "accept":
            back, to, label = "accepted", commander, "验收结论"
        else:
            back, to, label = "result", commander, "返回结果"
        e = edge_base(r, back, to, label)
        e["ended"] = r.get("ended")
        recent_edges.append(e)

    stage, stage_run = "idle", None
    epoch = dt.datetime.min.replace(tzinfo=now.tzinfo)

    def stamp(rec: dict, key: str):
        return _wf_dt(rec.get(key), now) or epoch

    if active:
        newest = max(active, key=lambda r: stamp(r, "created"))
        stage = {"plan": "planning", "dispatch": "dispatching", "accept": "accepting",
                 "review": "reviewing", "call": "working"}[classify_run(newest)]
        stage_run = newest.get("id")
    else:
        finished = [r for r in runs
                    if r.get("status") not in ACTIVE and _wf_dt(r.get("ended"), now)]
        if finished:
            newest = max(finished, key=lambda r: stamp(r, "ended"))
            st, eid = newest.get("status"), classify_run(newest)
            if eid == "plan" and st == "done":
                stage = "waiting_decision"
            elif eid == "review" and newest.get("verdict") == "APPROVE":
                stage = "approved"
            elif eid == "review" and newest.get("verdict") == "REQUEST_CHANGES":
                stage = "changes_requested"
            elif st in ("failed", "lost"):
                stage = "error"
            if stage != "idle":
                stage_run = newest.get("id")

    nodes = [{"key": "user", "label": "你", "role": "需求 · 拍板", "busy": False,
              "color": "#E8E6E1"}]
    seen = set()
    if commander not in agents and commander != "user":
        nodes.append({"key": commander, "label": commander, "role": "主控",
                      "busy": bool(active), "color": agent_color(commander)})
        seen.add(commander)
    for k, v in agents.items():
        seen.add(k)
        nodes.append({"key": k, "label": v.get("label", k), "role": v.get("role", ""),
                      "busy": any(r.get("agent") == k for r in active),
                      "color": agent_color(k, v)})
    for r in runs:
        a = str(r.get("agent") or "")
        if a and a not in seen and a != "user":
            seen.add(a)
            nodes.append({"key": a, "label": a,
                          "role": "历史席位（已不在 agents.toml 中）",
                          "busy": any(x.get("agent") == a for x in active),
                          "color": agent_color(a)})
    for n in nodes:
        if n["key"] == commander:
            n["busy"] = bool(active)

    return {
        "commander": commander,
        "roles": roles,
        "nodes": nodes,
        "active_edges": active_edges,
        "recent_edges": recent_edges,
        "counts": counts,
        "stage": stage,
        "stage_run": stage_run,
        "active_count": len(active),
    }


VIEWABLE_DIRS = ("plans", "tasks", "receipts", "reviews", "logs")


class _DashboardEvents:
    def __init__(self):
        self.changed = threading.Condition()
        self.revision = 0
        self.latest: dict[str, int] = {}

    def publish(self, *kinds: str) -> None:
        with self.changed:
            for kind in kinds:
                self.revision += 1
                self.latest[kind] = self.revision
            self.changed.notify_all()

    def after(self, revision: int, closed: threading.Event, timeout: float) -> list[dict]:
        with self.changed:
            self.changed.wait_for(lambda: self.revision > revision or closed.is_set(), timeout=timeout)
            return [{"type": kind, "rev": rev}
                    for kind, rev in sorted(self.latest.items(), key=lambda item: item[1])
                    if rev > revision]


_events = _DashboardEvents()


def _dashboard_config(ctx: Ctx) -> tuple[dict | None, str | None]:
    try:
        source = (ctx.root / "agents.toml").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, "找不到 agents.toml"
    except (OSError, UnicodeError) as e:
        return None, f"读取 agents.toml 失败：{e}"
    try:
        return tomllib.loads(source), None
    except tomllib.TOMLDecodeError as e:
        reason, _, location = str(e).rpartition(" (")
        line = re.match(r"at line (\d+)", location)
        number = getattr(e, "lineno", int(line[1]) if line else source.count("\n") + 1)
        return None, f"第 {number} 行：{getattr(e, 'msg', reason or str(e))}"


def roles_report(ctx: Ctx, cfg: dict) -> dict:
    """GET /api/roles 的返回：当前分工、可选成员和「分道是否跟随分工」。"""
    settings = cfg.get("settings") if isinstance(cfg.get("settings"), dict) else {}
    agents_cfg = cfg.get("agents") if isinstance(cfg.get("agents"), dict) else {}
    agents = []
    for name, spec in agents_cfg.items():
        if not isinstance(spec, dict):
            continue
        try:
            installed = bool(spec.get("cmd")) and cli_block(ctx, name) is None
        except (SystemExit, OSError, KeyError, TypeError):
            installed = False
        agents.append({"name": name, "label": spec.get("label", name), "installed": installed})
    return {"roles": roles.load_roles(cfg), "agents": agents,
            "lanes_follow_roles": settings.get("lanes_follow_roles", True) is not False}


def _project_info(ctx: Ctx) -> dict:
    _, error = _dashboard_config(ctx)
    return {"id": project_id(ctx.root), "name": ctx.root.name, "path": str(ctx.root),
            "valid": error is None, "error": error}


def _active_runs(root: Path) -> int:
    count = 0
    for path in (root / ".orch" / "runs").glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("status") in ACTIVE:
            count += 1
    return count


class DashboardState:
    def __init__(self, ctx: Ctx | None, *, mode: str = "web", port: int = 0,
                 app: AppState | None = None):
        self.ctx = ctx
        self.mode = mode
        self.port = port
        self.app = app if app is not None else AppState()
        self.hooks: dict = {}
        self._clients: dict[str, float] = {}
        self._lock = threading.RLock()
        self._settings_lock = threading.Lock()
        self._run_cache_lock = threading.Lock()
        self._run_cache: dict[Path, dict] = {}
        self._runtime_token: str | None = None
        self.supervisor: RunSupervisor | None = None
        self.last_switch: dict | None = None   # 最近一次「别的项目开始任务 → 自动切过去」

    def run_records(self, ctx: Ctx, limit: int) -> list[dict]:
        with self._run_cache_lock:
            cache = self._run_cache.setdefault(ctx.root, {})
            return ctx.list_runs(limit, cache=cache)

    def _event_mtimes(self) -> dict[str, dict]:
        roots = {Path(item["path"]) for item in self.app.data["recent_projects"]}
        current = self.ctx
        if current is not None:
            roots.add(current.root)
        install_dir = self.app.path.parent / "installs"
        files = {"projects": [self.app.path], "runs": [], "quota": [],
                 "install": list(install_dir.glob("*.log"))}
        for root in roots:
            files["runs"].extend((root / ".orch" / "runs").glob("*.json"))
            files["runs"].extend((root / "receipts").glob("*.json"))
            files["quota"].append(root / ".orch" / "quota.json")
        mtimes: dict[str, dict] = {kind: {} for kind in files}
        for kind, paths in files.items():
            for path in paths:
                try:
                    mtimes[kind][path] = path.stat().st_mtime_ns
                except OSError:
                    pass
        return mtimes

    def scan_events(self, closed: threading.Event) -> None:
        previous = self._event_mtimes()
        while not closed.wait(2):
            current = self._event_mtimes()
            changed = [kind for kind in current if current[kind] != previous[kind]]
            if changed:
                _events.publish(*changed)
            previous = current

    def submit_dispatch(self, rid: str) -> Ctx | None:
        if self.supervisor is None:
            return None
        roots = [self.ctx.root] if self.ctx is not None else []
        roots.extend(Path(item["path"]) for item in self.app.recent() if item["valid"])
        for root in dict.fromkeys(roots):
            ctx = Ctx(root)
            if not ctx.run_path(rid).is_file():
                continue
            rec = ctx.load_run(rid)
            if rec.get("kind") != "dispatch":
                return None
            self.supervisor.submit(ctx, rid)
            return ctx
        return None

    def follow_activity(self, path) -> dict:
        """别的项目开始了任务：切过去，并记下从哪切来的，页面据此提示「切回」。"""
        root = Path(path).resolve()
        if not (root / "agents.toml").is_file():
            return {"ok": False, "error": "not_found"}
        prev = self.ctx
        if prev is not None and project_id(prev.root) == project_id(root):
            self.app.touch_project(root)
            return {"ok": True, "switched": False}
        if self.app.data.get("follow_activity") is False:  # 用户关掉了自动跟随
            self.app.touch_project(root)
            return {"ok": True, "switched": False}
        res = self.switch(root)
        if not res.get("ok"):
            return res
        with self._lock:
            self.last_switch = {
                "id": uuid.uuid4().hex[:8], "at": now_iso(),
                "to": {"id": project_id(root), "name": root.name, "path": str(root)},
                "from": ({"id": project_id(prev.root), "name": prev.root.name, "path": str(prev.root)}
                         if prev is not None else None)}
        return {"ok": True, "switched": True}

    def all_runs(self, current: "Ctx", limit: int = 100) -> list[dict]:
        """当前项目 + 最近项目里的任务记录，每条标上 project / project_id（角色状态跨项目汇总用）。"""
        seen, out = set(), []
        roots = [current.root] + [Path(x["path"]) for x in self.app.recent() if x.get("valid")]
        for root in roots:
            pid = project_id(root)
            if pid in seen:
                continue
            seen.add(pid)
            try:
                runs = self.run_records(current if root == current.root else Ctx(root), limit)
            except Exception:
                continue
            for r in runs:
                out.append({**r, "project": root.name, "project_id": pid})
        out.sort(key=lambda r: r.get("created", ""), reverse=True)
        return out

    def switch(self, path) -> dict:
        ctx = Ctx(Path(path))
        if not ctx.root.is_dir():
            return {"ok": False, "error": "not_found"}
        if not (ctx.root / "agents.toml").is_file():
            return {"ok": False, "needs_init": True, "path": str(ctx.root)}
        with self._lock:
            self.app._touch_project(ctx.root, activate=True)
            self.ctx = ctx
        _events.publish("projects", "runs", "quota")
        hook = self.hooks.get("project_opened")
        if hook is not None:
            hook(ctx)
        return {"ok": True, "project": _project_info(ctx)}

    def open_demo(self) -> dict:
        base = app_dir()
        demo = base / "demo-project"
        with _file_lock(base / "demo-project.lock"):
            if not demo.exists():
                with tempfile.TemporaryDirectory(prefix=".demo-", dir=base) as tmp:
                    staged = Path(tmp) / demo.name
                    shutil.copytree(resource_path("templates/demo-project"), staged)
                    if is_frozen():
                        config = staged / "agents.toml"
                        config.write_text(config.read_text(encoding="utf-8").replace(
                            "python orch.py doctor", f"{cli_name()} doctor"), encoding="utf-8")
                    staged.rename(demo)
        return self.switch(demo)

    def ctx_for(self, project_id: str | None) -> Ctx | None:
        if project_id is None:
            return self.ctx
        for item in self.app.recent():
            if item["id"] == project_id:
                return Ctx(Path(item["path"]))
        return None

    def note_client(self, client_id: str) -> None:
        if client_id and client_id != "desktop":
            with self._lock:
                self._clients[client_id] = time.monotonic()

    def web_clients(self) -> int:
        with self._lock:
            cutoff = time.monotonic() - 5
            self._clients = {key: seen for key, seen in self._clients.items() if seen > cutoff}
            return len(self._clients)


def make_handler(state_or_ctx):
    state = DashboardState(state_or_ctx) if isinstance(state_or_ctx, Ctx) else state_or_ctx

    class H(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str, *, cache="no-store", headers=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", str(len(body)))
            for key, value in headers:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _ui(self, relative: str):
            types = {".html": "text/html; charset=utf-8", ".css": "text/css",
                     ".js": "text/javascript", ".woff2": "font/woff2",
                     ".png": "image/png", ".svg": "image/svg+xml"}
            path = Path(relative)
            try:
                if (path.is_absolute() or path.drive or "\\" in relative or ":" in relative
                        or ".." in path.parts or "\0" in relative or path.suffix not in types):
                    raise ValueError
                root = resource_path("ui").resolve()
                file = (root / path).resolve()
                if not file.is_relative_to(root):
                    raise ValueError
                body = file.read_bytes()
            except (OSError, RuntimeError, ValueError):
                return self._send(404, b"not found", "text/plain")
            return self._send(200, body, types[path.suffix])

        def _event_stream(self):
            closed = getattr(self.server, "events_closed", threading.Event())
            with _events.changed:
                revision = _events.revision
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.connection.settimeout(15)
            try:
                self.wfile.write(b": connected\n\n")
                heartbeat = time.monotonic() + 15
                while not closed.is_set():
                    events = _events.after(revision, closed, max(0.0, heartbeat - time.monotonic()))
                    if closed.is_set():
                        return
                    if time.monotonic() >= heartbeat:
                        self.wfile.write(b": heartbeat\n\n")
                        heartbeat = time.monotonic() + 15
                    for event in events:
                        self.wfile.write(b"data: " + json.dumps(event).encode("utf-8") + b"\n\n")
                        revision = event["rev"]
            except OSError:
                pass

        def _ctx(self, query) -> Ctx | None:
            key = query.get("project", [None])[0]
            ctx = state.ctx_for(key)
            if ctx is None:
                if key is None:
                    self._json({"error": "no_project"}, 409)
                else:
                    self._json({"error": "not_found"}, 404)
            return ctx

        def _runtime(self):
            ctx = state.ctx
            port = state.port or self.server.server_port
            window = state.app.data.get("window")
            pinned = bool(window.get("pinned")) if isinstance(window, dict) else False
            return self._json({"app": "orch", "version": APP_VERSION, "mode": state.mode,
                               "port": port, "url": f"http://127.0.0.1:{port}",
                               "active_project": _project_info(ctx) if ctx else None,
                               "web_clients": state.web_clients(), "window": {"pinned": pinned}})

        def _harness_upload(self, query):
            from harness.attachments import MAX_SIZE, image_mime, upload_path

            if not query.get("project", [""])[0]:
                return self._send(404, b"not found", "text/plain")
            ctx = self._ctx(query)
            if ctx is None:
                return
            try:
                file = upload_path(ctx.root, query.get("name", [""])[0])
                with file.open("rb") as source:
                    body = source.read(MAX_SIZE + 1)
                if len(body) > MAX_SIZE:
                    raise ValueError
            except (OSError, RuntimeError, ValueError):
                return self._send(404, b"not found", "text/plain")
            headers = [("X-Content-Type-Options", "nosniff")]
            mime = image_mime(body)
            if mime is None:
                headers.append(("Content-Disposition", "attachment"))
            return self._send(200, body, mime or "application/octet-stream", headers=headers)

        def _projects(self):
            with state._lock:
                ctx = state.ctx
                items = state.app.recent()
            for item in items:
                item["active_runs"] = _active_runs(Path(item["path"]))
            return self._json({"active_id": project_id(ctx.root) if ctx else None, "items": items})

        def _read_json(self, *, required: bool = False) -> dict:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or (required and not size):
                raise ValueError
            data = json.loads(self.rfile.read(size)) if size else {}
            if not isinstance(data, dict):
                raise ValueError
            return data

        def _discard_body(self):
            # Windows may reset the connection if a small request body is left unread.
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if 0 < size <= 65_536:
                    self.connection.settimeout(0.5)
                    self.rfile.read(size)
            except (OSError, ValueError):
                pass

        def do_GET(self):
            u = urlparse(self.path)
            state.note_client(self.headers.get("X-Orch-Client", ""))
            if u.path == "/":
                return self._ui("index.html")
            if u.path.startswith("/ui/"):
                return self._ui(unquote(u.path[len("/ui/"):]))
            if u.path == "/api/events":
                return self._event_stream()
            if u.path == "/api/runtime":
                return self._runtime()
            if u.path == "/api/harness/upload":
                return self._harness_upload(parse_qs(u.query, keep_blank_values=True))
            if u.path == "/api/projects":
                return self._projects()
            if u.path == "/api/settings":
                return self._json(state.app.settings())
            if u.path == "/api/roles":
                q = parse_qs(u.query, keep_blank_values=True)
                ctx = self._ctx(q)
                if ctx is None:
                    return
                cfg, error = _dashboard_config(ctx)
                if error is not None:
                    return self._json({"error": "bad_config", "detail": error}, 422)
                return self._json(roles_report(ctx, cfg))
            if font := FONT_ASSET.fullmatch(u.path):
                try:
                    directory = resource_path("assets/fonts").resolve()
                    path = directory / font[1]
                    if path.resolve() != path:
                        return self._send(404, b"not found", "text/plain")
                    body = path.read_bytes()
                except (OSError, RuntimeError):
                    return self._send(404, b"not found", "text/plain")
                ctype = "font/woff2" if font[2] == "woff2" else "text/plain; charset=utf-8"
                return self._send(200, body, ctype, cache="public, max-age=86400")
            brand = BRAND_ASSET.fullmatch(u.path)
            if u.path == "/favicon.ico" or brand:
                name = brand[1] if brand else "orch.ico"
                try:
                    path = resource_path("assets").resolve() / "brand" / name
                    if path.resolve() != path:
                        return self._send(404, b"not found", "text/plain")
                    body = path.read_bytes()
                except (OSError, RuntimeError):
                    return self._send(404, b"not found", "text/plain")
                ctype = "image/png" if path.suffix == ".png" else "image/x-icon"
                return self._send(200, body, ctype, cache="public, max-age=3600")
            asset = CHARACTER_ASSET.fullmatch(u.path)
            if asset:
                character, pose, ext = asset.groups()
                try:
                    path = resource_path("assets").resolve() / "characters" / character / f"{pose}.{ext}"
                    if path.resolve() != path:
                        return self._send(404, b"not found", "text/plain")
                    body = path.read_bytes()
                except (OSError, RuntimeError):
                    return self._send(404, b"not found", "text/plain")
                return self._send(200, body, f"image/{ext}", cache="public, max-age=3600")
            if u.path == "/api/install":
                project = parse_qs(u.query, keep_blank_values=True).get("project", [None])[0]
                ctx = state.ctx_for(project)
                if project is not None and ctx is None:
                    return self._json({"error": "not_found"}, 404)
                if ctx is not None:
                    cfg, error = _dashboard_config(ctx)
                    if error is not None:
                        return self._json({"error": "bad_config", "detail": error}, 422)
                    ctx = Ctx(ctx.root)
                    ctx._cfg = cfg
                tools = tools_report(ctx)
                installs = {tool["id"]: tool["install"] for tool in tools if tool["install"] is not None}
                return self._json({"tools": tools, "installs": installs})
            if u.path not in ("/api/runs", "/api/log", "/api/file", "/api/doctor", "/api/history/count",
                              "/api/accounts"):
                return self._send(404, b"not found", "text/plain")
            q = parse_qs(u.query, keep_blank_values=True)
            ctx = self._ctx(q)
            if ctx is None:
                return
            if u.path == "/api/history/count":
                return self._json(history_counts(ctx))
            if u.path in ("/api/runs", "/api/doctor", "/api/accounts"):
                cfg, error = _dashboard_config(ctx)
                if error is not None:
                    return self._json({"error": "bad_config", "detail": error}, 422)
                if u.path == "/api/accounts":
                    ctx = Ctx(ctx.root)
                    ctx._cfg = cfg
                    return self._json(accounts_report(ctx, fresh=q.get("fresh", [""])[0] == "1"))
                if u.path == "/api/doctor":
                    ctx = Ctx(ctx.root)
                    ctx._cfg = cfg
                    return self._json(doctor_report(ctx))
                configured = cfg.get("agents", {}).copy()
                runs = state.run_records(ctx, 200)
                for run in runs:
                    name = run.get("agent")
                    if name in INTERNAL_AGENTS:
                        configured.setdefault(name, INTERNAL_AGENTS[name])
                agents = [{"key": k, "label": v.get("label", k), "role": v.get("role", ""),
                           "color": agent_color(k, v)}
                          for k, v in configured.items()]
                now = dt.datetime.now().astimezone()
                role_map = roles.load_roles(cfg)
                flow_settings = dict(cfg.get("settings") or {})
                if isinstance(cfg.get("roles"), dict):
                    # 中心节点与「方案 / 派活 / 审查」跟着 [roles] 走；旧项目没有 [roles] 时保持原设置。
                    flow_settings["commander"] = role_map["commander"]
                    flow_settings["default_plan_agent"] = role_map["deputy"] or role_map["primary"]
                    flow_settings["default_dispatch_to"] = role_map["primary"]
                    flow_settings["default_review_agent"] = role_map["reviewer"] or "claude-review"
                wf = compute_workflow(configured, runs, flow_settings, now)
                if isinstance(cfg.get("roles"), dict):
                    assigned = {role_map[key]: label for key, label in
                                (("commander", "总指挥"), ("deputy", "副指挥"), ("primary", "执行·优先"),
                                 ("fallback", "执行·后备"), ("reviewer", "审查")) if role_map.get(key)}
                    for node in wf.get("nodes", []):
                        if node.get("key") in assigned:
                            node["role"] = assigned[node["key"]]
                        elif node.get("key") in configured:
                            node["role"] = "成员"
                every = state.all_runs(ctx)
                chars = character_states(every, now)
                cur_id, by_id = project_id(ctx.root), {r["id"]: r for r in every}
                for info in chars.values():
                    run = by_id.get(info.get("run_id"))
                    info["project"] = run["project"] if run else None
                    if run and run["project_id"] != cur_id:
                        info["detail"] = " · ".join(x for x in (info.get("detail"), run["project"]) if x)
                return self._json({"project": ctx.root.name, "agents": agents, "roles": role_map,
                                   "runs": runs, "now": now.isoformat(timespec="seconds"), "workflow": wf,
                                   "threads": compute_threads(runs),
                                   "characters": chars, "last_switch": state.last_switch,
                                   "project_id": cur_id, "project_path": str(ctx.root)})
            if u.path == "/api/log":
                rid = q.get("id", [""])[0]
                try:
                    off = int(q.get("offset", ["0"])[0] or 0)
                except ValueError:
                    return self._json({"error": "日志偏移量无效"}, 400)
                if not re.fullmatch(r"[\w-]+", rid) or not ctx.run_path(rid).exists():
                    return self._json({"error": "no such run"}, 404)
                lp = ctx.root / ctx.load_run(rid)["log"]
                if not lp.exists():
                    return self._json({"text": "", "offset": 0, "size": 0})
                size = lp.stat().st_size
                if not 0 <= off <= size:
                    off = 0
                start = max(off, size - 400_000) if off == 0 else off
                with open(lp, "rb") as f:
                    f.seek(start)
                    data = f.read(1_000_000)
                return self._json({"text": data.decode("utf-8", "replace"),
                                   "offset": start + len(data), "size": size,
                                   "truncated": start > 0 and off == 0})
            if u.path == "/api/file":
                rel = q.get("path", [""])[0]
                try:
                    p = (ctx.root / rel).resolve()
                    top = p.relative_to(ctx.root).parts[0]
                except (OSError, RuntimeError, ValueError, IndexError):
                    return self._json({"error": "forbidden"}, 403)
                prompt_ok = bool(re.fullmatch(r"\.orch/runs/[\w-]+\.prompt\.md", rel)) \
                    and p.parent == ctx.runs.resolve()
                if top not in VIEWABLE_DIRS and not prompt_ok:
                    return self._json({"error": "forbidden"}, 403)
                if not p.is_file():
                    return self._json({"error": "还没有这个文件"}, 404)
                return self._json({"text": p.read_text(encoding="utf-8", errors="replace")[:500_000]})

        def do_POST(self):
            u = urlparse(self.path)
            state.note_client(self.headers.get("X-Orch-Client", ""))
            if u.path == "/api/runtime/dispatch":
                provided = self.headers.get("X-Orch-Runtime-Token", "").encode("latin-1")
                if not state._runtime_token or not secrets.compare_digest(provided, state._runtime_token.encode()):
                    self._discard_body()
                    return self._json({"error": "forbidden"}, 403)
                try:
                    data = self._read_json(required=True)
                    rid = data.get("run_id")
                    if not isinstance(rid, str) or not re.fullmatch(r"[\w-]+", rid):
                        return self._json({"error": "invalid_run_id"}, 400)
                    submitted = state.submit_dispatch(rid)
                except (ValueError, OverflowError):
                    return self._json({"error": "bad_params"}, 400)
                except (OSError, RuntimeError):
                    return self._json({"error": "unavailable"}, 503)
                if submitted is None:
                    return self._json({"error": "no such run"}, 404)
                try:
                    self._json({"ok": True})
                finally:
                    try:
                        state.follow_activity(submitted.root)
                    except (OSError, ValueError, RuntimeError) as exc:
                        runtime_log(f"派活已提交，切换项目失败：{exc}")
                return
            if self.headers.get("X-Orch") != "1":  # 防止其他网页跨站调用
                self._discard_body()
                return self._json({"error": "forbidden"}, 403)
            history_action = u.path in ("/api/history/clear", "/api/history/restore")
            try:
                data = self._read_json(required=history_action or u.path in ("/api/settings", "/api/roles"))
            except (ValueError, OverflowError):
                if u.path == "/api/install":
                    return self._json({"ok": False, "error": "请求体必须是 JSON 对象"}, 400)
                return self._json({"error": "请求体必须是 JSON 对象"}, 400)
            if u.path == "/api/install":
                kind = data.get("tool")
                if not isinstance(kind, str) or (kind != "all" and kind not in INSTALLERS):
                    return self._json({"ok": False, "error": "不认识的安装项"}, 400)
                spec = INSTALLERS.get(kind)
                if spec and spec["mode"] == "page":
                    webbrowser.open(spec["url"])
                    return self._json({"ok": True, "mode": "page", "url": spec["url"]})
                return self._json({"ok": True, "mode": "script", "queue": _queue_install(kind)})
            if u.path == "/api/settings":
                if any(not _valid_setting(key, value) for key, value in data.items()):
                    return self._json({"error": "设置项或取值无效"}, 400)
                try:
                    with state._settings_lock:
                        settings = state.app.update_settings(data)
                        hook = state.hooks.get("settings_changed")
                        if hook is not None:
                            hook(settings.copy())
                except OSError as exc:
                    return self._json({"error": f"保存设置失败：{exc}"}, 500)
                return self._json(settings)
            if u.path == "/api/roles":
                project = data.get("project")
                if project is not None and not isinstance(project, str):
                    return self._json({"ok": False, "error": "项目参数无效"}, 400)
                ctx = self._ctx({"project": [project]} if project else {})
                if ctx is None:
                    return
                cfg, error = _dashboard_config(ctx)
                if error is not None:
                    return self._json({"ok": False, "error": "bad_config", "detail": error}, 422)
                incoming = data.get("roles")
                if not isinstance(incoming, dict):
                    return self._json({"ok": False, "error": "roles 必须是对象"}, 400)
                merged = roles.load_roles({"roles": incoming})
                agents_cfg = cfg.get("agents") if isinstance(cfg.get("agents"), dict) else {}
                errors = roles.validate_roles(merged, agents_cfg)
                if errors:
                    return self._json({"ok": False, "error": "；".join(errors)}, 400)
                sync_lanes = data.get("sync_lanes", True)
                if not isinstance(sync_lanes, bool):
                    return self._json({"ok": False, "error": "sync_lanes 必须是布尔值"}, 400)
                labels = {name: spec.get("label", name)
                          for name, spec in agents_cfg.items() if isinstance(spec, dict)}
                try:
                    roles.write_roles(ctx.root / "agents.toml", merged, sync_lanes)
                    files = roles.sync_instruction_files(ctx.root, merged, labels)
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
                except OSError as exc:
                    return self._json({"ok": False, "error": f"保存分工失败：{exc}"}, 500)
                ctx._cfg = None  # 下一次 doctor / 分道读取拿到新文件
                return self._json({"ok": True, "files": [ctx.rel(path) for path in files]})
            if history_action:
                restoring = u.path == "/api/history/restore"
                batch = data.get("batch")
                if restoring and (not isinstance(batch, str) or not ARCHIVE_BATCH.fullmatch(batch)):
                    return self._json({"ok": False, "error": "invalid_batch"}, 400)
                q = parse_qs(u.query, keep_blank_values=True)
                if "project" in data:
                    if not isinstance(data["project"], str):
                        return self._json({"error": "not_found"}, 404)
                    q["project"] = [data["project"]]
                ctx = self._ctx(q)
                if ctx is None:
                    return
                try:
                    result = restore_history(ctx, batch) if restoring else clear_history(ctx)
                except OSError as e:
                    return self._json({"ok": False, "error": f"处理历史归档失败：{e}"}, 500)
                return self._json(result)
            if u.path == "/api/stop":
                q = parse_qs(u.query, keep_blank_values=True)
                ctx = self._ctx(q)
                if ctx is None:
                    return
                rid = data.get("id", q.get("id", [""])[0])
                if not isinstance(rid, str) or not re.fullmatch(r"[\w-]+", rid) or not ctx.run_path(rid).exists():
                    return self._json({"error": "no such run"}, 404)
                return self._json({"message": stop_run(ctx, rid, state.supervisor)})
            if u.path == "/api/accounts/login":
                kind = data.get("kind")
                if not isinstance(kind, str) or kind not in ACCOUNT_KINDS:
                    return self._json({"ok": False, "error": "不认识的账号类型"}, 400)
                return self._json(open_login_terminal(kind))
            if u.path == "/api/selftest":
                if "project" in data and not isinstance(data["project"], str):
                    return self._json({"error": "not_found"}, 404)
                ctx = self._ctx({"project": [data.get("project")]})
                if ctx is None:
                    return
                cfg, error = _dashboard_config(ctx)
                if error is not None:
                    return self._json({"error": "bad_config", "detail": error}, 422)
                ctx = Ctx(ctx.root)
                ctx._cfg = cfg
                rec = None
                try:
                    rec = create_run(ctx, "selftest", "run", "连通试音", "")
                    spawn_bg(ctx, rec["id"])
                except (OSError, SystemExit) as e:
                    error = f"启动试音失败：{e}"
                    if rec is not None:
                        rec.update(status="failed", ended=now_iso(), error=error)
                        ctx.save_run(rec)
                    return self._json({"ok": False, "error": error}, 500)
                return self._json({"ok": True, "id": rec["id"]})
            if u.path == "/api/projects/demo":
                try:
                    return self._json(state.open_demo())
                except (OSError, RuntimeError) as e:
                    return self._json({"ok": False, "error": f"打开示例项目失败：{e}"}, 500)
            if u.path == "/api/projects/switch":
                path = data.get("path")
                if not path:
                    key = data.get("id")
                    ctx = state.ctx_for(key) if isinstance(key, str) and key else None
                    path = ctx.root if ctx else None
                try:
                    if path:
                        return self._json(state.switch(path))
                except (OSError, RuntimeError, TypeError, ValueError):
                    pass
                return self._json({"ok": False, "error": "not_found"})
            if u.path == "/api/projects/init":
                path = data.get("path")
                if not isinstance(path, str) or not path:
                    return self._json({"ok": False, "error": "请提供项目目录"}, 400)
                try:
                    with state._lock:
                        created = init_project(Path(path))
                        result = state.switch(path)
                except (OSError, RuntimeError, ValueError) as e:
                    return self._json({"ok": False, "error": f"初始化项目失败：{e}"}, 400)
                return self._json({**result, "created": created})
            if u.path == "/api/projects/remove":
                key = data.get("id")
                if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{10}", key):
                    state.app.remove_project(key)
                    _events.publish("projects")
                return self._json({"ok": True})
            if u.path == "/api/projects/activity":
                path = data.get("path")
                if not isinstance(path, str) or not path:
                    return self._json({"ok": False, "error": "请提供项目目录"}, 400)
                try:
                    return self._json(state.follow_activity(path))
                except (OSError, RuntimeError, ValueError):
                    return self._json({"ok": False, "error": "not_found"})
            if u.path == "/api/projects/pin":
                if isinstance(data.get("pinned"), bool):
                    state.app._pin_project(data.get("id"), data["pinned"])
                    _events.publish("projects")
                return self._json({"ok": True})
            if u.path == "/api/shutdown":
                # 只有网页版看板可以被外部关掉；桌面运行时的生命周期归 Electron 管。
                if state.mode != "web":
                    return self._json({"ok": False, "error": "desktop_host"}, 409)
                self._json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            self._send(404, b"not found", "text/plain")

    return H


class _DashboardServer(ThreadingHTTPServer):
    allow_reuse_address = not IS_WIN

    def __init__(self, address, handler, state: DashboardState):
        self.events_closed = threading.Event()
        self.state = state
        super().__init__(address, handler)

    def serve_forever(self, poll_interval=0.5):
        scanner = threading.Thread(target=self.state.scan_events, args=(self.events_closed,),
                                   name="orch-events", daemon=True)
        scanner.start()
        try:
            super().serve_forever(poll_interval)
        finally:
            self.events_closed.set()
            with _events.changed:
                _events.changed.notify_all()
            scanner.join(timeout=0.2)

    def server_bind(self):
        if IS_WIN:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def start_server(state: DashboardState, port: int, strict: bool = False) -> tuple[ThreadingHTTPServer, int]:
    handler = make_handler(state)
    host = "127.0.0.1"
    if not 0 <= port <= 65535:
        raise OSError(f"端口不在有效范围内：{port}")
    if strict or port == 0:
        srv = _DashboardServer((host, port), handler, state)
    else:
        end = min(port + 20, 65536)
        while port < end:
            port = find_free_port(port, span=end - port)
            try:
                srv = _DashboardServer((host, port), handler, state)
                break
            except OSError:  # 探测和正式监听之间可能有别的进程抢到端口。
                port += 1
        else:
            raise OSError("找不到可用端口")
    try:
        if state.ctx is not None:
            state.app._touch_project(state.ctx.root, activate=True)
            prune_archive(state.ctx)
    except OSError:
        srv.server_close()
        raise
    state.port = srv.server_port
    return srv, state.port


def _dashboard_target(ctx: Ctx, app: AppState, port: int | None) -> tuple[Ctx | None, int]:
    if not (ctx.root / "agents.toml").is_file():
        path = app.data.get("active_project")
        ctx = Ctx(Path(path)) if isinstance(path, str) and path else None
    cfg, _ = _dashboard_config(ctx) if ctx is not None else (None, None)
    settings = (cfg or {}).get("settings", {})
    return ctx, port if port is not None else int(settings.get("dashboard_port", 8765))


def cmd_dashboard(ctx: Ctx, a):
    app = AppState()
    ctx, port = _dashboard_target(ctx, app, a.port)
    state = DashboardState(ctx, app=app)
    runtime = probe_orch(port)
    if runtime is None:
        try:
            srv, port = start_server(state, port, strict=True)
        except OSError:
            runtime = probe_orch(port)
            if runtime is None:
                command = "orch" if is_frozen() else "python orch.py"
                die(f"无法监听端口 {port}，换一个：{command} dashboard --port {port + 1}")
    url = f"http://127.0.0.1:{port}"
    if runtime is not None:
        url = runtime.get("url", url)
        print(f"看板已经在运行：{url}")
        if not a.no_open:
            webbrowser.open(url)
        return
    print(f"✓ 看板已启动：{url}   （Ctrl+C 关闭）")
    if not a.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n看板已关闭 ヾ(￣▽￣)Bye~")
    finally:
        srv.server_close()


def _publish_runtime(path: Path, port: int, token: str) -> None:
    # Restrict the temporary file before writing the token, then publish atomically.
    fd, name = tempfile.mkstemp(prefix=".runtime-", dir=path.parent)
    temp = Path(name)
    try:
        os.close(fd)
        if IS_WIN:
            system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
            sid_row = subprocess.run(procs.resolve_command([str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"]),
                                     capture_output=True, check=True, timeout=2, shell=False,
                                     creationflags=CREATE_NO_WINDOW).stdout
            sid = next(csv.reader(sid_row.decode("utf-8", "replace").splitlines()))[-1]
            if not re.fullmatch(r"S-\d+(?:-\d+)+", sid):
                raise OSError("无法识别当前用户 SID")
            # Some Windows workspaces grant these trustees access explicitly.
            other_trustees = ["*" + other for other in ("S-1-5-18", "S-1-5-32-544", "S-1-3-4") if sid != other]
            subprocess.run(procs.resolve_command([str(system / "icacls.exe"), str(temp), "/inheritance:r",
                                                 "/grant:r", f"*{sid}:(F)", "/remove:g", *other_trustees]),
                           capture_output=True, check=True, timeout=2, shell=False,
                           creationflags=CREATE_NO_WINDOW)
        else:
            temp.chmod(0o600)
        temp.write_text(json.dumps({"port": port, "pid": os.getpid(), "token": token}), encoding="utf-8")
        with _file_lock(path.with_suffix(".lock")):
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _remove_runtime(path: Path, token: str) -> None:
    try:
        with _file_lock(path.with_suffix(".lock")):
            if json.loads(path.read_text(encoding="utf-8")).get("token") == token:
                path.unlink()
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as exc:
        runtime_log(f"清理运行时发现文件失败：{exc}")


_HARNESS_METHODS = ("list", "start", "send", "upload", "decide", "interrupt", "stop", "set_permission",
                    "events", "to_task", "models", "set_model", "set_default_model",
                    "conversations", "new_conversation", "open_conversation", "files", "file",
                    "app_sessions", "adopt", "handoff", "app_progress", "sync_app", "inherit", "set_inherit")
_HARNESS_UNAVAILABLE = "会话驱动暂不可用"
_BAD_RUNTIME_PARAMS = "bad_params:"
_HARNESS_BUILTIN_MODELS = {
    "claude": ("opus", "sonnet", "haiku"),
    "codex": ("gpt-6.2-sol",),
    "agy": (),
    "dsh": ("deepseek-flash",),
}


class _StartOnly(str):
    pass


_START_ONLY = _StartOnly("start")


class _PoolSession:
    """Support explicit startup with pools that expose only lazy send()."""

    def __init__(self, session):
        self.session = session
        self.resume_override = None

    def __getattr__(self, name):
        return getattr(self.session, name)

    @property
    def permission(self):
        return self.session.permission

    @permission.setter
    def permission(self, value):
        self.session.permission = value

    def start(self, resume):
        override, self.resume_override = self.resume_override, None
        self.session.start(resume if override is None else override)

    def send(self, text, mode="send", attachments=None):
        if text is _START_ONLY:
            return True
        options = {"attachments": attachments} if attachments else {}
        return self.session.send(text, mode, **options)


class _RuntimeHarness:
    """Adapt the control protocol to the pool and persist Harness settings."""

    def __init__(self, state: DashboardState, pool_type, make_session):
        self.state = state
        self._keys: set[tuple[str, str]] = set()
        self._lock = threading.RLock()
        self._relay_lock = threading.Lock()
        self._make_session = make_session
        self.pool = pool_type(self._factory)
        self._pool_start = getattr(self.pool, "start", None)
        self._resume_request = None

    def _project(self, project: str) -> tuple[Ctx, dict]:
        if not isinstance(project, str) or not project:
            raise ValueError(_BAD_RUNTIME_PARAMS + "请提供项目 ID")
        ctx = self.state.ctx_for(project)
        if ctx is None:
            raise ValueError("找不到项目")
        cfg, error = _dashboard_config(ctx)
        if error:
            raise ValueError(error)
        return ctx, cfg.get("agents", {})

    def _factory(self, project, agent, permission, model=None):
        ctx, agents = self._project(project)
        if agent not in agents:
            raise ValueError("找不到会话成员")
        cfg = agents[agent]
        session = self._make_session(project, agent, str(ctx.root), permission, cfg, model=model)
        cli = _command_name(cfg.get("cmd"))
        session.on_model_info = lambda **info: self._remember_model_info(project, agent, cli, **info)
        if self._pool_start is None:
            session = _PoolSession(session)
            if self._resume_request is not None:
                requested_project, requested_agent, resume = self._resume_request
                if (project, agent) == (requested_project, requested_agent):
                    session.resume_override = resume
        return session

    def _permission(self, project, agent):
        app = self.state.app
        with app._mutex:
            app._refresh()
            mapping = app.data.get("harness_permission", {})
            saved = mapping.get(project, {}) if isinstance(mapping, dict) else {}
            return "full" if isinstance(saved, dict) and saved.get(agent) == "full" else "ask"

    def _track(self, project, agent):
        if not isinstance(agent, str) or not agent:
            raise ValueError(_BAD_RUNTIME_PARAMS + "请提供成员名称")
        ctx, agents = self._project(project)
        if agent not in agents:
            raise ValueError("找不到会话成员")
        self._keys.add((project, agent))
        session = self.pool.session(project, agent)
        if session is None:
            saved = self._permission(project, agent)
            if self.pool.permission(project, agent) != saved:
                self.pool.set_permission(project, agent, saved)
        self._stage_model(project, agent, _command_name(agents[agent].get("cmd")))
        return ctx

    def _stage_model(self, project, agent, cli):
        app = self.state.app
        with app._mutex:
            app._refresh()
            override, default = self._model_choices(app.data, project, agent, cli)
        self.pool.set_model(project, agent, override or default, restart=False)

    @staticmethod
    def _model_choices(data, project, agent, cli):
        return (data.get("harness_model", {}).get(project, {}).get(agent),
                data.get("harness_default_models", {}).get(cli))

    @staticmethod
    def _model_options(data, cli, cfg):
        catalog = data.get("harness_model_catalog", {}).get(cli, ())
        command = iter(cfg["cmd"][1:])
        configured = []
        for arg in command:
            flag, joined, value = arg.partition("=")
            if flag in ("-m", "--model"):
                value = value if joined else next(command, "")
                if value:
                    configured.append(value)
        options = {}
        for entry in catalog:
            options.setdefault(entry["id"], {**entry, "source": "cli"})
        for source, models in (("config", configured), ("builtin", _HARNESS_BUILTIN_MODELS[cli]),
                               ("recent", data.get("harness_recent_models", {}).get(cli, ()))):
            for model in models:
                options.setdefault(model, {"id": model, "label": model, "source": source})
        return list(options.values())

    @staticmethod
    def _validate_model(model):
        if model is None:
            return None
        if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9._:/@-]{1,200}", model.strip()):
            return model.strip()
        raise ValueError(_BAD_RUNTIME_PARAMS + "模型名无效")

    def _model_member(self, project, agent):
        if not isinstance(agent, str) or not agent:
            raise ValueError(_BAD_RUNTIME_PARAMS + "请提供成员名称")
        _, agents = self._project(project)
        if agent not in agents:
            raise ValueError("找不到会话成员")
        cfg = agents[agent]
        cli = _command_name(cfg.get("cmd"))
        if cli not in _HARNESS_BUILTIN_MODELS:
            raise ValueError(_BAD_RUNTIME_PARAMS + "成员的命令不支持 Harness")
        return cli, cfg

    def _remember_model_info(self, project, agent, cli, *, model=None, available_models=None):
        app = self.state.app
        try:
            with app._mutex, app._write_lock():
                app._refresh()
                changed = False
                if model is not None:
                    last = app.data.setdefault("harness_last_model", {}).setdefault(project, {})
                    changed = last.get(agent) != model
                    last[agent] = model
                if available_models is not None:
                    catalog = app.data.setdefault("harness_model_catalog", {})
                    changed = changed or catalog.get(cli) != available_models
                    catalog[cli] = available_models
                if changed:
                    app._save()
        except OSError as exc:
            runtime_log(f"保存会话模型失败：{exc}")

    def models(self, project, agent):
        cli, cfg = self._model_member(project, agent)
        session = self.pool.session(project, agent)
        app = self.state.app
        with app._mutex:
            app._refresh()
            override, default = self._model_choices(app.data, project, agent, cli)
            return {"cli": cli, "current": getattr(session, "current_model", None),
                    "selected": override or default, "default": default, "override": override,
                    "options": self._model_options(app.data, cli, cfg),
                    "previous": app.data.get("harness_last_model", {}).get(project, {}).get(agent)}

    def set_model(self, project, agent, model):
        model = self._validate_model(model)
        cli, cfg = self._model_member(project, agent)
        app = self.state.app
        with self._lock:
            with app._mutex, app._write_lock():
                app._refresh()
                overrides = app.data.setdefault("harness_model", {}).setdefault(project, {})
                if model is None:
                    overrides.pop(agent, None)
                else:
                    overrides[agent] = model
                    known = any(option["id"] == model and option["source"] != "recent"
                                for option in self._model_options(app.data, cli, cfg))
                    if not known:
                        recent = app.data.setdefault("harness_recent_models", {})
                        recent[cli] = [model, *(item for item in recent.get(cli, ()) if item != model)][:5]
                _, default = self._model_choices(app.data, project, agent, cli)
                selected = model or default
                app._save()
            restarted = self.pool.set_model(project, agent, selected)
        return {"ok": True, "restarted": restarted, "selected": selected}

    def set_default_model(self, cli, model):
        if not isinstance(cli, str) or cli not in _HARNESS_BUILTIN_MODELS:
            raise ValueError(_BAD_RUNTIME_PARAMS + "CLI 类型无效")
        model = self._validate_model(model)
        app = self.state.app
        with self._lock, app._mutex, app._write_lock():
            app._refresh()
            defaults = app.data.setdefault("harness_default_models", {})
            if model is None:
                defaults.pop(cli, None)
            else:
                defaults[cli] = model
            app._save()
        return {"ok": True}

    def list(self, project):
        ctx, agents = self._project(project)
        app = self.state.app
        with app._mutex:
            app._refresh()
            choices = {agent: self._model_choices(app.data, project, agent, _command_name(cfg.get("cmd")))
                       for agent, cfg in agents.items()}
        rows = []
        for agent, cfg in agents.items():
            cli = _command_name(cfg.get("cmd"))
            if cli not in _HARNESS_BUILTIN_MODELS:
                continue
            override, default = choices[agent]
            session = self.pool.session(project, agent)
            resumable = getattr(session, "resumable", False)
            if callable(resumable):
                resumable = resumable()
            rows.append({"agent": agent, "state": session.state() if session else "sleeping",
                         "permission": self._permission(project, agent),
                         "protocol": session.protocol if session else "stream",
                         "model": getattr(session, "current_model", None),
                         "selected": override or default, "default": default, "cli": cli,
                         "resumable": bool(resumable) or self._has_conversation(ctx, agent)})
        return rows

    def start(self, project, agent, resume):
        if type(resume) is not bool:
            raise ValueError(_BAD_RUNTIME_PARAMS + "resume 必须是布尔值")
        with self._lock:
            self._track(project, agent)
            if self._pool_start is not None:
                self._pool_start(project, agent, resume=resume)
            else:
                session = self.pool.session(project, agent)
                if session is None or session.state() in ("sleeping", "exited"):
                    self._resume_request = (project, agent, resume)
                    if session is not None:
                        session.resume_override = resume
                    try:
                        self.pool.send(project, agent, _START_ONLY)
                    finally:
                        self._resume_request = None
            return {"state": self.pool.session(project, agent).state()}

    def upload(self, project, agent, name, mime, data):
        from harness.attachments import store_upload

        ctx, agents = self._project(project)
        if not isinstance(agent, str) or agent not in agents:
            return {"ok": False, "error": "找不到会话成员"}
        return store_upload(ctx.root, name, mime, data)

    def send(self, project, agent, text, mode, attachments=None):
        from harness.attachments import validate_uploads

        if not isinstance(text, str) or mode not in ("send", "queue", "interrupt"):
            raise ValueError(_BAD_RUNTIME_PARAMS + "消息或发送模式无效")
        with self._lock:
            ctx = self._track(project, agent)
            verified = validate_uploads(ctx.root, attachments)
            options = {"attachments": verified} if verified else {}
            return {"ok": self.pool.send(project, agent, text, mode=mode, **options)}

    def decide(self, project, agent, request_id, decision, message="", answers=None):
        if decision not in ("deny", "allow_once", "allow_session"):
            raise ValueError(_BAD_RUNTIME_PARAMS + "确认选项无效")
        session = self.pool.session(project, agent)
        return {"ok": bool(session and session.decide(request_id, decision, message=message, answers=answers))}

    def interrupt(self, project, agent):
        session = self.pool.session(project, agent)
        return {"ok": bool(session and session.interrupt())}

    def stop(self, project, agent):
        session = self.pool.session(project, agent)
        if session is not None:
            session.stop()
        return {"ok": session is not None}

    def set_permission(self, project, agent, permission):
        if permission not in ("ask", "full"):
            raise ValueError(_BAD_RUNTIME_PARAMS + "权限选项无效")
        _, agents = self._project(project)
        if agent not in agents:
            raise ValueError("找不到会话成员")
        app = self.state.app
        with self._lock:
            with app._mutex, app._write_lock():
                app._refresh()
                app.data.setdefault("harness_permission", {}).setdefault(project, {})[agent] = permission
                app._save()
            self._stage_model(project, agent, _command_name(agents[agent].get("cmd")))
            restarted = self.pool.set_permission(project, agent, permission)
        return {"ok": True, "restarted": restarted}

    def events(self, project, agent, since):
        if type(since) is not int or since < 0:
            raise ValueError(_BAD_RUNTIME_PARAMS + "since 必须是非负整数")
        session = self.pool.session(project, agent)
        if session is None:
            ctx, agents = self._project(project)
            if agent not in agents or not (ctx.orch / "harness" / f"{agent}.jsonl").is_file():
                return {"events": [], "seq": 0, "reset": since > 0}
            session = self._factory(project, agent, self._permission(project, agent))
        events, seq, reset = session.events_since(since)
        return {"events": events, "seq": seq, "reset": reset}

    def to_task(self, project, agent, title, body, lane=None, tier=None):
        ctx, agents = self._project(project)
        if (agent not in agents or not isinstance(title, str) or not title.strip()
                or not isinstance(body, str) or (lane is not None and lane not in (*LANE_WORDS, "default"))
                or (tier is not None and tier not in _TIER_NAMES)):
            raise ValueError(_BAD_RUNTIME_PARAMS + "派活单参数无效")
        title = " ".join(title.split())
        slug = re.sub(r"[^\w-]+", "-", title.lower()).strip("-")[:40] or "task"
        fields = [f"# 派活单：{title}"]
        if lane:
            fields.append(f"类型：{lane}")
        if tier:
            fields.append(f"档位：{tier}")
        ctx.tasks.mkdir(parents=True, exist_ok=True)
        path = ctx.tasks / f"{new_id()}-{slug}.md"
        with path.open("x", encoding="utf-8") as output:
            output.write("\n\n".join([*fields, body.rstrip()]) + "\n")
        return {"path": ctx.rel(path)}

    # ── 对话与历史 ──

    @staticmethod
    def _has_conversation(ctx, agent):
        from harness import conversations

        try:
            info = conversations.describe(conversations.journal(ctx.root, agent))
        except OSError:
            return False
        return bool(info["turns"] or info["session_id"])

    def _member(self, project, agent):
        ctx, agents = self._project(project)
        if not isinstance(agent, str) or agent not in agents:
            raise ValueError("找不到会话成员")
        return ctx, agents[agent]

    def _claude_member(self, project, agent):
        ctx, cfg = self._member(project, agent)
        if _command_name(cfg.get("cmd")) != "claude":
            raise ValueError("只有 Claude 的对话能和 Claude 应用联动")
        return ctx

    def _switch(self, project, agent, change):
        """停下当前会话，换掉记录文件。转发线程同时停一下，免得旧会话的尾巴落进新对话。"""
        with self._lock:
            session = self.pool.session(project, agent)
            if session is not None and session.state() in ("starting", "responding", "awaiting_approval"):
                raise ValueError("正在回答，先等它说完或中断，再切换对话")
            if session is not None:
                session.stop()
            with self._relay_lock:
                if not self.pool.discard(project, agent):
                    raise ValueError("会话还没完全停下，请再试一次")
                self._keys.discard((project, agent))
                change()
        return {"ok": True}

    def conversations(self, project):
        from harness import conversations

        ctx, agents = self._project(project)
        return [row for agent, cfg in agents.items()
                if _command_name(cfg.get("cmd")) in _HARNESS_BUILTIN_MODELS
                for row in conversations.listing(ctx.root, agent)]

    def new_conversation(self, project, agent):
        from harness import conversations

        ctx, _ = self._member(project, agent)
        return self._switch(project, agent, lambda: conversations.start_fresh(ctx.root, agent))

    def open_conversation(self, project, agent, id):
        from harness import conversations

        ctx, _ = self._member(project, agent)
        if id == conversations.CURRENT:
            return {"ok": True}
        return self._switch(project, agent, lambda: conversations.reopen(ctx.root, agent, id))

    def files(self, project, path=""):
        from harness import project_files

        return project_files.list_dir(self._project(project)[0].root, path)

    def file(self, project, path):
        from harness import project_files

        return project_files.read_file(self._project(project)[0].root, path)

    # ── 和 Claude 应用联动 ──

    def app_sessions(self, project, agent):
        from harness import claude_sessions, conversations

        ctx = self._claude_member(project, agent)
        own = {row["session_id"] for row in conversations.listing(ctx.root, agent) if row["session_id"]}
        return [row for row in claude_sessions.list_sessions(ctx.root, exclude=own)
                if not row["entrypoint"].startswith("sdk")]

    def adopt(self, project, agent, session_id):
        from harness import claude_sessions, conversations

        ctx = self._claude_member(project, agent)
        path = claude_sessions.session_file(ctx.root, session_id)
        if path is None:
            raise ValueError("找不到这个 Claude 会话，可能已经被删掉了")
        title = next((row["title"] for row in claude_sessions.list_sessions(ctx.root, limit=200)
                      if row["id"] == session_id), None)
        recent = [conversations.message_event(item) for item in claude_sessions.read_messages(path, limit=20)]
        return self._switch(project, agent, lambda: conversations.start_fresh(
            ctx.root, agent, title=title, session_id=session_id, messages=recent))

    def _linked(self, project, agent):
        from harness import claude_sessions, conversations

        ctx = self._claude_member(project, agent)
        try:
            info = conversations.describe(conversations.journal(ctx.root, agent))
        except OSError:
            return ctx, None, None
        path = claude_sessions.session_file(ctx.root, info["session_id"])
        return ctx, info, path

    def handoff(self, project, agent):
        """把当前对话交给 Claude 应用：先停 orch 这边的进程，避免两边同时写同一个会话。"""
        with self._lock:
            _, info, path = self._linked(project, agent)
            if path is None:
                raise ValueError("这段对话还没有可以接手的内容，先在这里和 Claude 说一句")
            session = self.pool.session(project, agent)
            if session is not None:
                if session.state() in ("starting", "responding", "awaiting_approval"):
                    raise ValueError("Claude 正在回答，等它说完或中断后再交给应用")
                session.stop()
        return {"session_id": info["session_id"], "command": f"claude --resume {info['session_id']}"}

    def _app_news(self, project, agent):
        from harness import claude_link, claude_sessions

        ctx, info, path = self._linked(project, agent)
        session = self.pool.session(project, agent)
        if path is None or (session is not None and session.state() not in ("sleeping", "exited")):
            return []       # orch 自己的进程开着时，新内容就是它写的
        try:
            if path.stat().st_mtime <= info["updated"] + 2:
                return []
        except OSError:
            return []       # 刚在 Claude 应用里删掉
        # orch 自己最后那条，两边记的时间会差一点：刚过边界的按内容去重，不按时间丢
        own = {text.strip() for _, text in claude_link.recent_messages(ctx.root, agent, limit=4)}
        return [item for item in claude_sessions.read_messages(path, after=info["updated"])
                if not item["text"].startswith("[Request interrupted")
                and not (item["at"] <= info["updated"] + 2 and item["text"].strip() in own)]

    def app_progress(self, project, agent):
        return {"count": len(self._app_news(project, agent))}

    def sync_app(self, project, agent):
        with self._lock:
            news = self._app_news(project, agent)
            if news:
                self._track(project, agent)
                session = (self.pool.session(project, agent)
                           or self._factory(project, agent, self._permission(project, agent)))
                session.import_messages(news)
        return {"ok": True, "count": len(news)}

    def inherit(self, project):
        from harness import claude_link

        return {"enabled": claude_link.inherit_enabled(self._project(project)[0].root)}

    def set_inherit(self, project, enabled):
        from harness import claude_link

        if type(enabled) is not bool:
            raise ValueError(_BAD_RUNTIME_PARAMS + "enabled 必须是布尔值")
        root = self._project(project)[0].root
        claude_link.set_inherit(root, enabled, self_argv("--root", str(root)))
        return {"ok": True, "enabled": enabled}

    def _sessions(self):
        with self._lock:
            keys = tuple(self._keys)
        for project, agent in keys:
            session = self.pool.session(project, agent)
            if session is not None:
                yield project, agent, session

    def active_count(self):
        return sum(session.state() not in ("sleeping", "exited") for _, _, session in self._sessions())

    def relay(self, bridge, closed: threading.Event):
        cursors = {}
        next_sweep = time.monotonic()
        while not closed.wait(0.15):
            try:
                if time.monotonic() >= next_sweep:
                    self.pool.sweep()
                    next_sweep = time.monotonic() + 30
                current = {}
                for project, agent, session in self._sessions():
                    key = project, agent
                    with self._relay_lock:
                        if self.pool.session(project, agent) is not session:
                            continue
                        previous, since = cursors.get(key, (None, 0))
                        events, seq, reset = session.events_since(since)
                        if previous != id(session) and (reset or seq < since):
                            events, seq, _ = session.events_since(0)
                        current[key] = id(session), seq
                        for event in events:
                            bridge.emit("harness.event", {"project": project, "agent": agent, "event": event})
                cursors = current
            except BrokenPipeError:
                return
            except Exception as exc:
                runtime_log(f"转发会话事件失败：{exc}")


def cmd_handoff(ctx: Ctx, a):
    """打印 orch 里总指挥 Claude 的进展；--hook 是给 Claude 的 SessionStart hook 用的，出错也不能挡住会话。"""
    from harness import claude_link

    if a.hook and (os.environ.get("ORCH_SESSION") or os.environ.get("ORCH_RUN_ID")):
        return      # orch 自己起的 Claude 本来就在这段对话里
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        agents = ctx.cfg.get("agents", {})
        commander = roles.load_roles(ctx.cfg)["commander"]
        agent = commander if _command_name(agents.get(commander, {}).get("cmd")) == "claude" else \
            next((key for key, cfg in agents.items() if _command_name(cfg.get("cmd")) == "claude"), "claude")
        text = claude_link.handoff_text(ctx.root, agent, ctx.list_runs(50), cli_name())
    except Exception as exc:
        if not a.hook:
            raise
        runtime_log(f"生成交接内容失败：{exc}")
        return
    if text:
        print(text)
    elif not a.hook:
        print("orch 里还没有可以交接的内容。")


def cmd_runtime(ctx: Ctx, a):
    from runtime_bridge import Bridge

    class RuntimeBridge(Bridge):
        def _error(self, request_id, code, message):
            if code == "failed" and message == _HARNESS_UNAVAILABLE:
                code = "unavailable"
            elif code == "failed" and message.startswith(_BAD_RUNTIME_PARAMS):
                code, message = "bad_params", message.removeprefix(_BAD_RUNTIME_PARAMS)
            super()._error(request_id, code, message)

    def unavailable(**_):
        raise RuntimeError(_HARNESS_UNAVAILABLE)

    def close_choice(choice, remember):
        if choice not in ("tray", "quit") or type(remember) is not bool:
            raise ValueError(_BAD_RUNTIME_PARAMS + "关窗选项无效")
        if remember:
            state.app.update_settings({"close_behavior": choice})
        return {"ok": True}

    def quit_check():
        return {"runs": supervisor.active_count(), "sessions": harness.active_count() if harness else 0}

    stdout = sys.stdout
    for stream in (sys.stdin, stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    def write_line(line):
        stdout.write(line)
        stdout.flush()

    with redirect_stdout(sys.stderr):
        app = AppState()
        ctx, port = _dashboard_target(ctx, app, a.port)
        state = DashboardState(ctx, mode="desktop", app=app)
        state._runtime_token = token = secrets.token_urlsafe(24)
        srv, port = start_server(state, port)
        supervisor = state.supervisor = RunSupervisor()
        http = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1},
                                name="orch-http", daemon=True)
        http.start()
        path = app.path.with_name("runtime.json")
        published = False
        harness = None
        closed = threading.Event()
        try:
            try:
                _publish_runtime(path, port, token)
                published = True
            except (OSError, subprocess.SubprocessError, ValueError, StopIteration) as exc:
                runtime_log(f"无法发布运行时发现文件：{exc}")
            try:
                from harness import make_session
                from harness.pool import SessionPool
            except ImportError as exc:
                runtime_log(f"{_HARNESS_UNAVAILABLE}：{exc}")
            else:
                harness = _RuntimeHarness(state, SessionPool, make_session)
            methods = {"app.close_choice": close_choice, "app.quit_check": quit_check}
            for name in _HARNESS_METHODS:
                methods[f"harness.{name}"] = getattr(harness, name) if harness else unavailable
            bridge = RuntimeBridge(write_line, methods)
            bridge.emit("ready", {"port": port, "version": APP_VERSION})
            if harness:
                threading.Thread(target=harness.relay, args=(bridge, closed), name="orch-harness-events",
                                 daemon=True).start()
            bridge.serve(sys.stdin)
        finally:
            closed.set()
            deadline = time.monotonic() + 2.9
            if harness:
                sessions = threading.Thread(target=harness.pool.stop_all, name="orch-close-sessions", daemon=True)
                sessions.start()
            if published:
                _remove_runtime(path, token)
            srv.shutdown()
            srv.server_close()
            supervisor.shutdown(max(0.0, deadline - time.monotonic()))
            if harness:
                sessions.join(max(0.0, deadline - time.monotonic()))


# ───────────────────────── 命令行入口 ─────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="orch", description="多 agent 小总控 (ง •̀_•́)ง")
    p.add_argument("--version", action="version", version=f"orch {APP_VERSION}")
    p.add_argument("--root", help="项目根目录（默认：从当前目录向上找 agents.toml）")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="在当前目录初始化")
    s.add_argument("--update-claude", action="store_true",
                   help="CLAUDE.md 里已经有 orch 的工作流说明时，把它更新到当前版本（只换标记之间的部分）")
    sub.add_parser("doctor", help="检查配置和各个 CLI")

    s = sub.add_parser("run", help="通用调用某个 agent")
    s.add_argument("agent")
    s.add_argument("prompt", nargs="*", help="任务内容（也可以用 -f 或 stdin）")
    s.add_argument("-f", "--file", help="从文件读取任务内容")
    s.add_argument("--out", help="把 agent 的标准输出另存到这个文件")
    s.add_argument("--title", help="看板上显示的标题")
    s.add_argument("--task", help="这次调用对应哪张派活单（验收时写上，看板会把它归到那条任务线）")
    s.add_argument("--bg", action="store_true", help="后台运行")
    s.add_argument("--no-skills", action="store_true", help="不附加共享设计 skills 的说明")

    s = sub.add_parser("plan", help="让 agent 独立出一份方案（输出到 plans/）")
    s.add_argument("prompt", nargs="*", help="需求描述")
    s.add_argument("-f", "--file", help="从文件读取需求")
    s.add_argument("--agent", help="默认见 agents.toml 的 default_plan_agent")
    s.add_argument("--bg", action="store_true")

    s = sub.add_parser("dispatch", help="把派活单发给 agent（默认后台）")
    s.add_argument("task", help="派活单路径，例如 tasks/login-api.md")
    s.add_argument("--to", help="直接指定 agent（不走分道、不自动换人）")
    s.add_argument("--lane", choices=["complex", "simple", "research", "backend", "frontend"],
                   help="分道；不写就看派活单里的「类型：复杂/简单/调研」，没写类型就走 default 道")
    execution = s.add_mutually_exclusive_group()
    execution.add_argument("--fg", action="store_true", help="前台运行")
    execution.add_argument("--bg", action="store_false", dest="fg", help="后台运行（默认）")

    s = sub.add_parser("quota", help="查看各 agent 的额度状态")
    s.add_argument("--clear", metavar="AGENT", help="清除某个 agent 的「额度用完」记录")

    s = sub.add_parser("review", help="审查当前分支相对 base 的改动")
    s.add_argument("--base", default="main")
    s.add_argument("--working", action="store_true", help="审查未提交的改动（git diff HEAD）")
    s.add_argument("--agent")
    s.add_argument("--force", action="store_true", help="超过轮数上限也继续")
    s.add_argument("--bg", action="store_true")

    s = sub.add_parser("status", help="列出最近的任务")
    s.add_argument("-a", "--all", action="store_true")

    s = sub.add_parser("clear", help="清空或恢复已结束的历史记录")
    s.add_argument("--yes", action="store_true", help="跳过清空前的确认")
    s.add_argument("--restore", metavar="BATCH", help="恢复指定归档批次")

    s = sub.add_parser("logs", help="查看某个任务的输出")
    s.add_argument("id")
    s.add_argument("-f", "--follow", action="store_true", help="持续跟踪直到结束")

    s = sub.add_parser("wait", help="等待任务结束")
    s.add_argument("ids", nargs="+")
    s.add_argument("--timeout", type=int, default=540, help="秒，默认 540")

    s = sub.add_parser("stop", help="停止任务")
    s.add_argument("id")

    s = sub.add_parser("dashboard", help="打开网页看板")
    s.add_argument("--port", type=int)
    s.add_argument("--no-open", action="store_true", help="不自动打开浏览器")

    s = sub.add_parser("handoff", help="打印 orch 里总指挥 Claude 的进展，给新会话接手用")
    s.add_argument("--hook", action="store_true", help=argparse.SUPPRESS)

    s = sub.add_parser("runtime", help="启动桌面运行时")
    s.add_argument("--port", type=int)

    sub.metavar = "{" + ",".join(sub.choices) + "}"
    s = sub.add_parser("_worker")
    s.add_argument("id")
    sub.add_parser("_echo")

    return p


def main():
    a = build_parser().parse_args()
    if a.cmd == "_echo":
        for i, line in enumerate(("试音开始", "正在派活", "正在写回执", "试音完成 ✓")):
            if i:
                time.sleep(0.5)
            print(line, flush=True)
        return
    ctx = Ctx(Path(a.root)) if a.root else (Ctx(Path.cwd()) if a.cmd == "init" else Ctx.find())
    {
        "init": cmd_init, "doctor": cmd_doctor, "run": cmd_run, "plan": cmd_plan,
        "dispatch": cmd_dispatch, "review": cmd_review, "status": cmd_status,
        "logs": cmd_logs, "wait": cmd_wait, "stop": cmd_stop, "quota": cmd_quota,
        "dashboard": cmd_dashboard, "clear": cmd_clear, "runtime": cmd_runtime, "handoff": cmd_handoff, "_worker": cmd_worker,
    }[a.cmd](ctx, a)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # 例如 status | head
        try:
            sys.stdout = open(os.devnull, "w")
        except Exception:
            pass
    except KeyboardInterrupt:
        sys.exit(130)
