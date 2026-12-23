"""Claude 应用存在本机的会话：列出、读取正文。规范 §7.2。"""
from __future__ import annotations

import json
import os
import re
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

UNTITLED = "未命名会话"
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def projects_dir() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "projects"


def project_slug(root) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(str(root)))


def session_file(root, session_id, base=None) -> Path | None:
    if not isinstance(session_id, str) or not _UUID.fullmatch(session_id):
        return None
    folder = Path(base) if base is not None else projects_dir()
    path = folder / project_slug(root) / f"{uuid.UUID(session_id)}.jsonl"
    return path if path.is_file() else None


def list_sessions(root, *, base=None, exclude=(), limit=30) -> list[dict]:
    if limit is not None and limit <= 0:
        return []
    folder = Path(base) if base is not None else projects_dir()
    directory = folder / project_slug(root)
    try:
        paths = [p for p in directory.iterdir() if p.suffix == ".jsonl" and p.is_file()]
        paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    skip = set(exclude or ())
    rows = []
    for path in paths:
        session_id = path.stem
        if session_id in skip:
            continue
        info = _scan(path, root)
        if info is None:
            continue
        rows.append({"id": session_id, **info})
        if limit is not None and len(rows) >= limit:
            break
    rows.sort(key=lambda row: row["updated"], reverse=True)
    return rows


def read_messages(path, *, after=0.0, limit=200) -> list[dict]:
    if limit is not None and limit <= 0:
        return []
    messages = deque(maxlen=limit)
    try:
        source = Path(path).open(encoding="utf-8", errors="replace")
    except OSError:
        return []
    with source:
        for line in source:
            row = _row(line)
            if row is None:
                continue
            role = row.get("type")
            if role not in ("user", "assistant") or row.get("isSidechain") or row.get("isMeta"):
                continue
            text = _text(row)
            if not text or (role == "user" and text.startswith("<")):
                continue
            at = _epoch(row.get("timestamp"))
            if at is None:
                at = 0.0
            if at <= after:
                continue
            messages.append({"role": role, "text": text, "at": at})
    return list(messages)


def _scan(path, root):
    want = os.path.normcase(os.path.normpath(os.path.abspath(str(root))))
    cwd = entrypoint = title = first_user = None
    count = 0
    updated = 0.0
    try:
        source = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return None
    with source:
        for line in source:
            row = _row(line)
            if row is None:
                continue
            if cwd is None and isinstance(row.get("cwd"), str):
                cwd = row["cwd"]
                if os.path.normcase(os.path.normpath(cwd)) != want:
                    return None
            if not entrypoint:
                value = row.get("entrypoint")
                if isinstance(value, str) and value:
                    entrypoint = value
            kind = row.get("type")
            if kind == "custom-title":
                value = row.get("customTitle")
                if isinstance(value, str) and value:
                    title = value
                continue
            if kind not in ("user", "assistant") or row.get("isSidechain") or row.get("isMeta"):
                continue
            text = _text(row)
            if not text or (kind == "user" and text.startswith("<")):
                continue
            count += 1
            at = _epoch(row.get("timestamp"))
            if at is not None:
                updated = at
            if kind == "user" and first_user is None:
                first_user = text
    if not count:
        return None
    if title is None:
        line = (first_user or "").split("\n", 1)[0].strip()
        title = line[:60] or UNTITLED
    return {"title": title, "updated": updated, "entrypoint": entrypoint or "", "messages": count}


def _row(line):
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return row if isinstance(row, dict) else None


def _text(row):
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(part["text"] for part in content
                     if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str))


def _epoch(value):
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return None
