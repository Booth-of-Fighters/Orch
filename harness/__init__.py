"""Harness driver selection from a project's configured executable."""
from __future__ import annotations

from pathlib import PureWindowsPath

from .agy import AgySession
from .claude import ClaudeSession
from .codex import CodexSession
from .dsh import DshSession

DRIVERS = {"claude": ClaudeSession, "codex": CodexSession, "gemini": AgySession, "deepseek": DshSession}
_EXECUTABLES = {driver.executable: driver for driver in DRIVERS.values()}


def make_session(project_id, agent, root, permission, agent_cfg, model=None):
    cmd = agent_cfg.get("cmd")
    if not isinstance(cmd, (list, tuple)) or not cmd or not isinstance(cmd[0], str):
        raise ValueError(f"{agent} 缺少 Harness 启动命令")
    name = PureWindowsPath(cmd[0]).name.lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1"):
        name = name.removesuffix(suffix)
    if name not in _EXECUTABLES:
        raise ValueError(f"{agent} 的命令不支持 Harness：{cmd[0]}")
    session = _EXECUTABLES[name](project_id, root, permission=permission, model=model)
    session.agent = agent
    session.command = cmd[0]
    session.configured_args = tuple(cmd[1:])
    session.env = dict(agent_cfg.get("env") or {})
    return session
