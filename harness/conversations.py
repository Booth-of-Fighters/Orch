"""Archived Harness conversations: list, start fresh, reopen."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

CURRENT = "current"
UNTITLED = "未命名对话"
_ID = re.compile(r"\d{8}-\d{6}(?:-\d+)?")
_cache: dict[str, tuple[tuple[int, int], dict]] = {}


def journal(root, agent) -> Path:
    if not isinstance(agent, str) or agent in ("", ".", "..") or re.search(r'[\\/:*?"<>|\x00-\x1f]', agent):
        raise ValueError("无效的 Harness 成员名称")
    return Path(root) / ".orch" / "harness" / f"{agent}.jsonl"


def history(root, agent) -> Path:
    return journal(root, agent).parent / "history" / agent


def events(path):
    with Path(path).open(encoding="utf-8", errors="replace") as source:
        for line in source:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and isinstance(event.get("type"), str):
                yield event


def describe(path) -> dict:
    """标题、轮数、最后活动时间和会话 id。按文件大小和修改时间缓存：对话记录可能有几 MB。"""
    path = Path(path)
    stat = path.stat()
    stamp, key = (stat.st_mtime_ns, stat.st_size), os.path.normcase(str(path))
    cached = _cache.get(key)
    if cached and cached[0] == stamp:
        return dict(cached[1])
    title, turns, updated, session_id = "", 0, 0.0, None
    for event in events(path):
        kind = event["type"]
        if kind == "user":
            turns += 1
            if not title:
                title = " ".join(str(event.get("text") or "").split())[:60]
        elif kind == "conversation" and event.get("title"):
            title = str(event["title"])[:60]
        elif kind == "init" and event.get("session_id"):
            session_id = event["session_id"]
        if kind in ("user", "assistant", "conversation") and isinstance(event.get("at"), (int, float)):
            updated = max(updated, event["at"])
    info = {"title": title or UNTITLED, "turns": turns, "updated": updated or stat.st_mtime,
            "session_id": session_id}
    _cache[key] = stamp, info
    return dict(info)


def listing(root, agent) -> list[dict]:
    rows = []
    current = journal(root, agent)
    archived = history(root, agent)
    paths = [(CURRENT, current)]
    if archived.is_dir():
        paths += [(path.stem, path) for path in archived.glob("*.jsonl") if _ID.fullmatch(path.stem)]
    for name, path in paths:
        try:
            info = describe(path)
        except OSError:
            continue
        if name == CURRENT and not info["turns"] and not info["session_id"]:
            continue
        rows.append({"id": name, "agent": agent, "current": name == CURRENT, **info})
    return sorted(rows, key=lambda row: (row["current"], row["updated"]), reverse=True)


def start_fresh(root, agent, *, title=None, session_id=None, messages=()) -> None:
    """把当前对话收进历史，换上一份空的。

    空的那份也要落一条记录：没有它，Claude 会用 --continue 接到这个目录里最近的别的会话。
    """
    current = journal(root, agent)
    _archive(root, agent)
    now = time.time()
    records = [{"type": "conversation", "fresh": True, **({"title": title} if title else {})}]
    if session_id:
        records.append({"type": "init", "backend": "claude", "session_id": session_id, "fork": True})
    records.extend(messages)
    _write(current, [{**record, "seq": seq, "at": now}
                     for seq, record in enumerate(records, 1)])


def reopen(root, agent, name) -> None:
    if not isinstance(name, str) or not _ID.fullmatch(name):
        raise ValueError("找不到这段对话")
    source = history(root, agent) / f"{name}.jsonl"
    if not source.is_file():
        raise ValueError("找不到这段对话")
    _archive(root, agent)
    os.replace(source, journal(root, agent))


def message_event(item) -> dict:
    if item["role"] == "user":
        return {"type": "user", "text": item["text"], "imported": True}
    return {"type": "assistant", "blocks": [{"type": "text", "text": item["text"]}], "streamed": False,
            "imported": True}


def _archive(root, agent):
    current = journal(root, agent)
    try:
        info = describe(current)
    except FileNotFoundError:
        return
    if not info["turns"] and not info["session_id"]:
        current.unlink()
        return
    folder = history(root, agent)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(info["updated"]))
    name, index = stamp, 1
    while (folder / f"{name}.jsonl").exists():
        index += 1
        name = f"{stamp}-{index}"
    os.replace(current, folder / f"{name}.jsonl")


def _write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
                         encoding="utf-8")
    os.replace(temporary, path)
