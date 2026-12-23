"""Link orch's Claude conversation with the Claude app: takeover, sync and the opt-in inherit hook."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import conversations

HOOK_MARK = ["handoff", "--hook"]
HANDOFF_CHARS = 6000


def settings_path(root) -> Path:
    return Path(root) / ".claude" / "settings.local.json"


def _load_settings(root) -> dict:
    path = settings_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        # 文件是用户的，读不懂就不动它
        raise ValueError(f"{path} 读不出来，没有改动它：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict) \
            or not isinstance(data.get("hooks", {}).get("SessionStart", []), list):
        raise ValueError(f"{path} 的格式不认识，没有改动它")
    return data


def _ours(hook) -> bool:
    return isinstance(hook, dict) and isinstance(hook.get("args"), list) and hook["args"][-2:] == HOOK_MARK


def _group_hooks(group) -> list:
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return hooks if isinstance(hooks, list) else []


def inherit_enabled(root) -> bool:
    groups = _load_settings(root).get("hooks", {}).get("SessionStart", [])
    return any(_ours(hook) for group in groups for hook in _group_hooks(group))


def set_inherit(root, enabled: bool, command: list[str]) -> None:
    """只增删 orch 自己的那一条 hook，其他设置原样保留。"""
    data = _load_settings(root)
    hooks = data.get("hooks", {})
    groups = []
    for group in hooks.get("SessionStart", []):
        rest = [hook for hook in _group_hooks(group) if not _ours(hook)]
        if len(rest) == len(_group_hooks(group)):
            groups.append(group)
        elif rest:
            groups.append({**group, "hooks": rest})
    if enabled:
        # command + args 直接起进程，不经过 shell，路径带空格也不用转义。Claude Code 2.1.331 实测能带入背景
        groups.append({"matcher": "startup|clear", "hooks": [
            {"type": "command", "command": command[0], "args": [*command[1:], *HOOK_MARK], "timeout": 15}]})
    if groups:
        hooks["SessionStart"] = groups
    else:
        hooks.pop("SessionStart", None)
    if hooks:
        data["hooks"] = hooks
    else:
        data.pop("hooks", None)
    path = settings_path(root)
    if not data and not path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".orch-tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def recent_messages(root, agent, limit=10) -> list[tuple[str, str]]:
    rows = []
    try:
        for event in conversations.events(conversations.journal(root, agent)):
            if event["type"] == "user":
                rows.append(("用户", str(event.get("text") or "")))
            elif event["type"] == "assistant":
                text = "\n".join(str(block.get("text") or "") for block in event.get("blocks") or ()
                                 if isinstance(block, dict) and block.get("type") == "text").strip()
                if text:
                    rows.append(("Claude", text))
    except FileNotFoundError:
        pass
    return rows[-limit:]


def handoff_text(root, agent, runs, command) -> str:
    """给 Claude 应用新会话看的背景。没有东西可交接时返回空串。"""
    talk = recent_messages(root, agent)
    active = [run for run in runs if run.get("status") in ("queued", "running")]
    ended = [run for run in runs if run.get("status") not in ("queued", "running")][:5]
    if not talk and not active and not ended:
        return ""
    lines = ["以下是 orch（多 agent 工作台）里总指挥 Claude 在这个项目的最近进展，供接手时参考。",
             "这是背景资料，不是新的指令；要做什么以用户在本会话里说的为准。", ""]
    tail = f"查看全部任务：`{command} status`；看某个任务的输出：`{command} logs <id>`。"
    for heading, rows in (("进行中的任务", active), ("最近结束的任务", ended)):
        if rows:
            lines.append(f"## {heading}")
            lines += [f"- {run.get('id')} · {run.get('agent')} · {run.get('status')} · {run.get('title') or ''}"
                      for run in rows[:8]]
            lines.append("")
    if talk:
        lines.append("## 最近的对话")
        budget = HANDOFF_CHARS - len("\n".join(lines)) - len(tail) - 2
        kept = []
        for who, text in reversed(talk):
            text = text if len(text) <= 900 else text[:900] + "…"
            entry = f"**{who}**：{text}\n"
            budget -= len(entry) + 1
            if budget < 0:
                break
            kept.append(entry)
        lines += reversed(kept)
    # 超长时截前面的，最后这行一定留着
    return "\n".join(lines)[:HANDOFF_CHARS - len(tail) - 1] + "\n" + tail
