"""0.7 角色配置（规范 §8）：总指挥 / 副指挥 / 执行优先 / 执行后备 / 审查都能换人。

只依赖标准库：读 TOML 用 ``tomllib``，回写用文本局部替换，不引入 toml 写库。
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROLE_KEYS = ("commander", "deputy", "primary", "fallback", "reviewer")
DEFAULT_ROLES = {"commander": "claude", "deputy": "gemini", "primary": "codex",
                 "fallback": "deepseek", "reviewer": "claude-review"}

_ROLE_LABELS = {"commander": "总指挥", "deputy": "副指挥", "primary": "执行·优先",
                "fallback": "执行·后备", "reviewer": "审查"}
# 角色里存的是 agents.toml 的 agent 名字；换指令文件时按命令名判断。
_AGENT_CMD = {"claude": "claude", "claude-review": "claude", "codex": "codex",
              "gemini": "agy", "deepseek": "dsh"}
_LANE_KEYS = ("complex", "simple", "research", "backend", "frontend", "default")
_TABLE_LINE = re.compile(r"^\s*\[\[?[^\[\]]+\]\]?\s*(?:#.*)?$")


# ───────────────────────── 读取与校验 ─────────────────────────

def load_roles(cfg: dict) -> dict:
    """读 ``cfg["roles"]``；缺的键用默认值，``deputy`` 允许写成 ""（不设副指挥）。"""
    raw = cfg.get("roles") if isinstance(cfg, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    roles = {}
    for key in ROLE_KEYS:
        value = raw.get(key, DEFAULT_ROLES[key])
        roles[key] = DEFAULT_ROLES[key] if value is None else str(value)
    return roles


def validate_roles(roles: dict, agents: dict) -> list[str]:
    """返回中文错误；总指挥和执行优先必填，且所有填了人的位置都必须是已配置的 agent。"""
    known = agents.keys() if hasattr(agents, "keys") else agents
    errors: list[str] = []
    for key in ("commander", "primary"):
        name = str(roles.get(key) or "").strip()
        if not name:
            errors.append(f"{_ROLE_LABELS[key]}不能为空")
        elif name not in known:
            errors.append(f"{_ROLE_LABELS[key]}「{name}」没有在 agents.toml 里配置")
    for key in ("deputy", "fallback", "reviewer"):
        name = str(roles.get(key) or "").strip()
        if name and name not in known:
            errors.append(f"{_ROLE_LABELS[key]}「{name}」没有在 agents.toml 里配置")
    return errors


# ───────────────────────── 分道 ─────────────────────────

def derive_lanes(roles: dict) -> dict[str, list[str]]:
    """按五个位置推导六条分道；``@commander`` 表示交还主控自己做。"""
    primary = str(roles.get("primary") or DEFAULT_ROLES["primary"])
    fallback = str(roles.get("fallback") or DEFAULT_ROLES["fallback"])
    deputy = roles.get("deputy", DEFAULT_ROLES["deputy"])
    deputy = "" if deputy is None else str(deputy)
    research = [primary, f"{deputy}+{fallback}"] if deputy else [primary, fallback]
    return {
        "complex": [primary, "@commander"],
        "simple": [primary, fallback],
        "research": research,
        "backend": [primary, "@commander"],
        "frontend": [primary, "@commander"],
        "default": [primary, "@commander"],
    }


# ───────────────────────── 写回 agents.toml ─────────────────────────

def _toml_str(value) -> str:
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def _toml_list(values) -> str:
    return "[" + ", ".join(_toml_str(item) for item in values) + "]"


def _render_roles(roles: dict) -> str:
    lines = ["[roles]"]
    for key in ROLE_KEYS:
        lines.append(f"{key} = {_toml_str(roles.get(key, DEFAULT_ROLES[key]))}")
    return "\n".join(lines) + "\n"


def _render_lanes(lanes: dict[str, list[str]]) -> str:
    lines = ["[settings.lanes]"]
    for key in _LANE_KEYS:
        lines.append(f"{key} = {_toml_list(lanes[key])}")
    return "\n".join(lines) + "\n"


def _detect_newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _replace_table(text: str, header: str, body: str) -> str:
    """只替换 ``header`` 这一段（到下一个表头或文件末尾），其余文本原样保留。"""
    nl = _detect_newline(text)
    if nl != "\n":
        body = body.replace("\n", nl)
    lines = text.splitlines(keepends=True)
    block = body.splitlines(keepends=True)
    for i, line in enumerate(lines):
        # 表头行允许行尾注释；"# [roles]" 这类整行注释不算。
        if line.split("#", 1)[0].strip() == header:
            end = len(lines)
            for j in range(i + 1, len(lines)):
                if _TABLE_LINE.match(lines[j]):
                    end = j
                    break
            # 段尾的空行不吞掉，保持下一段前的空行原样。
            tail = end
            while tail > i + 1 and not lines[tail - 1].strip():
                tail -= 1
            # 表头原样保留（含行尾注释）。
            original_header = line if line.endswith(("\n", "\r")) else line + nl
            block[0] = original_header
            return "".join(lines[:i] + block + lines[tail:end] + lines[end:])
    base = text
    if base and not base.endswith(("\n", "\r")):
        base += nl
    sep = nl if base.strip() else ""
    return base + sep + body


def _read_text(path: Path) -> str:
    if not path.exists():
        return ""
    with path.open("r", encoding="utf-8", newline="") as fh:
        return fh.read()


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def write_roles(toml_path: Path, roles: dict, sync_lanes: bool) -> None:
    """只改 ``[roles]``（没有就追加）和 ``sync_lanes`` 时的 ``[settings.lanes]``。"""
    path = Path(toml_path)
    text = _read_text(path)
    text = _replace_table(text, "[roles]", _render_roles(roles))
    if sync_lanes:
        text = _replace_table(text, "[settings.lanes]", _render_lanes(derive_lanes(roles)))
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"写回 {path.name} 后 TOML 无法解析：{exc}") from exc
    _write_text(path, text)


# ───────────────────────── 项目指令文件 ─────────────────────────

def instruction_file(commander_cmd: str) -> str:
    """总指挥的命令名决定它读哪个项目指令文件。"""
    name = Path(str(commander_cmd or "")).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return {"claude": "CLAUDE.md", "codex": "AGENTS.md", "agy": "GEMINI.md"}.get(name, "AGENTS.md")


WORKFLOW_TEMPLATE = """<!-- orch:start -->
## 多 agent 工作流（用 orch 调度）

分工：
- **%COMMANDER%（总指挥）**：搭大框架，负责审美和设计，定接口和验收标准，最后验收。
%DEPUTY_BULLET%- **%PRIMARY%（执行·优先）**：用 %PRIMARY% CLI 的默认模型和已登录账号，所有派活优先给它。
- **%PRIMARY% 未安装或额度不够时的分工**：%COMMANDER% 负责大方向决定和复杂逻辑的编程（自己做，不派活）；%RESEARCH_BUDDY%负责上网查询调研（并行各做一份）；%FALLBACK% 负责重复性、逻辑简单的代码。
- **用户（裁定）**：%VERDICT%

其他 agent 都通过 `python orch.py ...` 调用（在项目根目录执行）。
用户会在网页看板（`python orch.py dashboard`）上实时看每个 agent 在做什么。

### 流程
1. 用户说出需求 → %COMMANDER% 读代码（装了 Nowledge Mem 的话，先按下面「记忆」一节查一遍以前的决定），写大框架方案（架构 + 视觉/交互设计）到 `plans/<日期>-%COMMANDER_KEY%.md`。
%PLAN_STEP%3. %OPTIONS_STEP%
4. 裁定后，%COMMANDER% 写定设计规范、接口和验收标准（能自动化的先写成会失败的测试），
   照 `tasks/_TEMPLATE.md` 写派活单 `tasks/<名字>.md`，开头写明 `类型：复杂`、`类型：简单` 或 `类型：调研`。
   开了自动选模型时，派活单必须写档位和一句理由（规则见内置 skill `orch-conductor`）。
5. `python orch.py dispatch tasks/<名字>.md` 默认在后台派活，再用 `python orch.py wait <id>` 等结果。按 `agents.toml` 的 `[settings.lanes]` 分道：
   三种类型都是 %PRIMARY% 优先；%PRIMARY% 未安装或额度用完（派活前探测到，或运行中报额度错误）时：简单 → 自动交给 %FALLBACK%；%RESEARCH_LANE%；复杂 → `dispatch` 退出码 4 / `wait` 显示「交还主控」，**%COMMANDER% 直接在自己的会话里做**。`wait` 会跟到接手的任务。
   前后端可以同时各派一张并行干（会同时跑两个 %PRIMARY%，额度用得更快），但两边要改不同的文件。`python orch.py quota` 看额度。
6. 验收（%VERIFY_HEADING%）：
   - %COMMANDER%：读 `receipts/<名字>.json` 和 `git diff`，跑测试，截图看视觉效果。
%DEPUTY_VERIFY%   - 有问题就补充派活单，重新 dispatch（照样按类型分道）。
7. 通过后开 PR，运行 `python orch.py review` 做代码审查（默认由 %COMMANDER% 只读审查，每个分支最多 2 轮），处理意见后合并。

### 共享设计规范
- `agents.toml` 的 `skills_index` 默认用 `{builtin_skills}` 指向随 orch 分发的 skills 索引。plan/dispatch/run 会在任务末尾附上入口路径（`run --no-skills` 可关）。
- 做界面、视觉、动效、视频、图表或文案前，先读索引里的 `design` 入口。%COMMANDER% 写方案与派活单时注明用到的 skill，验收时对照设计检查清单。

### 记忆（Nowledge Mem，只有总指挥读写）
本机装了 Nowledge Mem 才做这一节。`nmem status` 连不上、也没有它的 MCP 工具时直接跳过，不要因此停下流程。
- **开工前查**：写方案前，用项目名和需求里的关键词搜以前的决定和踩过的坑（MCP 的 `memory_search`，或 `nmem --json m search "<关键词>"`）。
  用得上的写进方案的「背景」，并注明来自记忆。
- **派活单里带背景**：其他成员不读写记忆。执行者需要知道的旧决定、约定和坑，由 %COMMANDER% 摘成几句写进派活单。
  只摘和这张单有关的，不整段照搬；记忆里的私人信息不进派活单、方案或 prompt。
- **定下来就存**：用户裁定方案后、验收通过后，各存一条（MCP 的 `memory_add`，或 `nmem m add "<内容>" --title "<标题>" -l <项目名> -l orch`）：
  定了什么、为什么、放弃了什么、踩了什么坑。一条只说一件事。谁跑了几分钟这类流水不存，看板上有。
- 记忆可能过时。和代码现状对不上时以代码为准，并把那条记忆改正。

### 规则
- plan/run/review 的长任务加 `--bg`，然后用 `wait`（单次默认等 9 分钟）。
- 手动改派前先告诉用户。分道会自动跳过未安装的 CLI，并在额度用完时按配置交接。
- 不要把 API key、密码写进派活单、方案或 prompt。
- 省 %FALLBACK% token：一张派活单只交一件成块的东西（如一章），别串好几件；同一批并发不超过 3 个；范例给片段或要点，别让它整读长文件。orch 已自动附加省 token 规矩。
- `python orch.py status` 看所有任务；`python orch.py logs <id>` 看某个 agent 的完整输出。
<!-- orch:end -->
"""


def _role_value(roles: dict, key: str) -> str:
    value = roles.get(key, DEFAULT_ROLES[key])
    if value is None:
        value = DEFAULT_ROLES[key]
    return str(value)


def _label(value: str, labels: dict) -> str:
    return str(labels.get(value, value)) if value else ""


def render_workflow_section(roles: dict, labels: dict) -> str:
    """把 CLAUDE_SECTION 的称呼换成本次分工里的成员；没设副指挥时相应句子略作调整。"""
    labels = labels or {}
    commander_key = _role_value(roles, "commander") or DEFAULT_ROLES["commander"]
    primary_key = _role_value(roles, "primary") or DEFAULT_ROLES["primary"]
    fallback_key = _role_value(roles, "fallback") or DEFAULT_ROLES["fallback"]
    deputy_key = roles.get("deputy", DEFAULT_ROLES["deputy"])
    deputy_key = "" if deputy_key is None else str(deputy_key)

    commander = _label(commander_key, labels)
    primary = _label(primary_key, labels)
    fallback = _label(fallback_key, labels)
    deputy = _label(deputy_key, labels)

    if deputy:
        deputy_bullet = f"- **{deputy}（副指挥）**：提供设计灵感、润色文案，独立出一份并列方案；参与验收。\n"
        verdict = f"在 {commander} 和 {deputy} 的两份方案里拍板。"
        plan_step = (
            f'2. 同时运行 `python orch.py plan "<需求的完整描述>" --bg`，让 {deputy} 独立出并列方案（侧重设计灵感和文案），\n'
            "   再用 `python orch.py wait <id>` 等结果（输出在 `plans/` 里）。\n"
        )
        options_step = (
            f"把两份整理成 `plans/<日期>-options.md`：方案 A（{commander}）和方案 B（{deputy}）并排对比，\n"
            f"   列出关键差异和各自的取舍，可以附 {commander} 的推荐。然后**停下来，等用户裁定**（不要自己合并）。"
        )
        research_buddy = f"{deputy} 和 {fallback} "
        research_lane = (
            f"调研 → 自动交给 {deputy} 和 {fallback} 并行（结果在 `research/<单名>-<agent>.md`，"
            f"回执 `receipts/<单名>.<agent>.json`，由 {commander} 对照合并）"
        )
        verify_heading = "两人一起"
        deputy_verify = (
            f"   - {deputy}：`python orch.py run {deputy_key} -f <验收说明> "
            f"--out reviews/<日期>-<名字>-{deputy_key}.md --task tasks/<名字>.md "
            '--title "验收：交互和文案"`（`--task` 让看板把这次验收归到那张派活单名下）。\n'
        )
    else:
        deputy_bullet = ""
        verdict = f"在 {commander} 的方案上拍板。"
        plan_step = (
            '2. 需要第二份并列方案时，运行 `python orch.py plan "<需求的完整描述>" --bg` 让指定的 agent 出一份，\n'
            "   再用 `python orch.py wait <id>` 等结果（输出在 `plans/` 里）；未设副指挥，这步可以跳过。\n"
        )
        options_step = (
            f"把方案整理成 `plans/<日期>-options.md`：列出关键差异和各自的取舍，可以附 {commander} 的推荐。"
            "然后**停下来，等用户裁定**。"
        )
        research_buddy = f"{fallback} "
        research_lane = (
            f"调研 → 自动交给 {fallback}（结果在 `research/<单名>-<agent>.md`，"
            f"回执 `receipts/<单名>.<agent>.json`，由 {commander} 对照合并）"
        )
        verify_heading = "总指挥自己"
        deputy_verify = ""

    values = {
        "COMMANDER": commander,
        "COMMANDER_KEY": commander_key,
        "DEPUTY": deputy,
        "PRIMARY": primary,
        "FALLBACK": fallback,
        "DEPUTY_BULLET": deputy_bullet,
        "VERDICT": verdict,
        "PLAN_STEP": plan_step,
        "OPTIONS_STEP": options_step,
        "RESEARCH_BUDDY": research_buddy,
        "RESEARCH_LANE": research_lane,
        "VERIFY_HEADING": verify_heading,
        "DEPUTY_VERIFY": deputy_verify,
    }
    text = WORKFLOW_TEMPLATE
    for key, value in values.items():
        text = text.replace(f"%{key}%", value)
    return text


_BLOCK_RE = re.compile(r"<!-- orch:start -->.*?<!-- orch:end -->", re.S)
_INSTRUCTION_NAMES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")


def _sync_one(path: Path, section: str) -> bool:
    text = _read_text(path)
    nl = _detect_newline(text)
    body = section.rstrip("\r\n")
    if nl != "\n":
        body = body.replace("\n", nl)
    if _BLOCK_RE.search(text):
        fresh = _BLOCK_RE.sub(lambda _m: body, text, count=1)
    else:
        if not text:
            sep = ""
        elif text.endswith(nl * 2):
            sep = ""
        elif text.endswith(nl):
            sep = nl
        else:
            sep = nl * 2
        fresh = text + sep + body + nl
    if path.exists() and fresh == text:
        return False
    _write_text(path, fresh)
    return True


def sync_instruction_files(root: Path, roles: dict, labels: dict) -> list[Path]:
    """同步项目指令文件里的 orch 段落：只换标记块，块外内容一个字节都不动。"""
    root = Path(root)
    section = render_workflow_section(roles, labels)
    commander_key = _role_value(roles, "commander") or DEFAULT_ROLES["commander"]
    target = root / instruction_file(_AGENT_CMD.get(commander_key, commander_key))
    targets = [target]
    for name in _INSTRUCTION_NAMES:
        other = root / name
        if other.exists() and other not in targets:
            targets.append(other)
    written = []
    for path in targets:
        if _sync_one(path, section):
            written.append(path)
    return written
