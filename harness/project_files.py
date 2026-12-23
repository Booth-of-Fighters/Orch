"""Read-only browsing of project-local files for the desktop runtime."""
from __future__ import annotations

from pathlib import Path
from stat import S_ISDIR

ESCAPE = "路径不在这个项目里"
NOT_FOUND_DIR = "找不到这个文件夹"
NOT_FOUND_FILE = "找不到这个文件"
READ_ERROR = "无法读取这个文件"
MAX_ENTRIES = 500
MAX_TEXT = 200000
BINARY_PROBE = 8192
BLOCKED = {".git", ".orch", "node_modules", "__pycache__", ".venv", "venv",
           ".mypy_cache", ".pytest_cache", ".ruff_cache"}


class FileError(ValueError):
    """Error carrying a message shown to the user."""


def _blocked(parts) -> bool:
    return any(part.casefold() in BLOCKED for part in parts)


def _resolve(root, rel):
    if (not isinstance(rel, str) or "\0" in rel or "\\" in rel or ":" in rel
            or rel.startswith("/")):
        raise FileError(ESCAPE)
    parts = [] if rel == "" else rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise FileError(ESCAPE)
    root = Path(root).resolve()
    path = root.joinpath(*parts).resolve()
    try:
        inner = path.relative_to(root).parts
    except ValueError:
        raise FileError(ESCAPE) from None
    return root, path, parts, inner


def _secret(name: str) -> bool:
    name = name.casefold()
    if name in (".env.example", ".env.sample"):
        return False
    return (name == ".env" or name.startswith(".env.")
            or name.endswith((".pem", ".key", ".pfx", ".p12", ".p8", ".jks", ".keystore", ".ppk"))
            or name.startswith(("id_rsa", "id_ed25519"))
            or name in ("credentials.json", ".git-credentials", "settings.local.json", ".npmrc", ".pypirc", ".netrc") or name.startswith("secrets."))


def _decode(data: bytes, truncated: bool) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        if truncated:
            for cut in range(1, 4):
                if cut < len(data):
                    try:
                        return data[:-cut].decode("utf-8")
                    except UnicodeDecodeError:
                        continue
        return data.decode("utf-8", errors="replace")


def list_dir(root, rel="") -> dict:
    root, path, parts, inner = _resolve(root, rel)
    if _blocked(parts) or _blocked(inner) or not path.is_dir():
        raise FileError(NOT_FOUND_DIR)
    try:
        children = list(path.iterdir())
    except OSError:
        raise FileError(NOT_FOUND_DIR) from None
    dirs, files = [], []
    for child in children:
        if child.name.casefold() in BLOCKED:
            continue
        try:
            target = child.resolve()
            sub = target.relative_to(root).parts
            info = child.stat()
        except (OSError, ValueError):
            continue
        if _blocked(sub):
            continue
        is_dir = S_ISDIR(info.st_mode)
        entry = {"name": child.name, "path": "/".join((*parts, child.name)),
                 "kind": "dir" if is_dir else "file",
                 "size": None if is_dir else info.st_size}
        (dirs if is_dir else files).append(entry)
    key = lambda entry: (entry["name"].casefold(), entry["name"])
    dirs.sort(key=key)
    files.sort(key=key)
    entries = dirs + files
    truncated = len(entries) > MAX_ENTRIES
    if truncated:
        entries = entries[:MAX_ENTRIES]
    return {"path": rel, "entries": entries, "truncated": truncated}


def read_file(root, rel) -> dict:
    _, path, parts, inner = _resolve(root, rel)
    if _blocked(parts) or _blocked(inner) or not path.is_file():
        raise FileError(NOT_FOUND_FILE)
    try:
        size = path.stat().st_size
    except OSError:
        raise FileError(NOT_FOUND_FILE) from None
    result = {"path": rel, "size": size}
    if _secret(path.name):
        return {**result, "kind": "secret", "text": "", "truncated": False}
    try:
        with path.open("rb") as stream:
            head = stream.read(BINARY_PROBE)
            if b"\0" in head:
                return {**result, "kind": "binary", "text": "", "truncated": False}
            data = head + stream.read(MAX_TEXT + 1 - len(head))
    except OSError:
        raise FileError(READ_ERROR) from None
    truncated = len(data) > MAX_TEXT
    if truncated:
        data = data[:MAX_TEXT]
    return {**result, "kind": "text", "text": _decode(data, truncated), "truncated": truncated}
