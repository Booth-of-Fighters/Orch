"""Store and resolve project-local Harness attachments."""
from __future__ import annotations

import base64
import binascii
import re
import secrets
import time
from pathlib import Path

MAX_SIZE = 20 * 1024 * 1024
MAX_ATTACHMENTS = 8
TOO_LARGE = "单个文件不能超过 20 MB"
IMAGE_MIMES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_INVALID_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f\ud800-\udfff]')
_MIME = re.compile(r"[a-z0-9][a-z0-9.+_-]*/[a-z0-9][a-z0-9.+_-]*")


def size_label(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _safe_name(name: str) -> str:
    name = _INVALID_NAME.sub("_", name).rstrip(" .")
    # Leave room for the storage prefix and the filesystem's filename limit.
    if len(name.encode("utf-8", errors="replace")) > 200:
        suffix = Path(name).suffix
        tail = suffix if len(suffix.encode("utf-8", errors="replace")) <= 24 else ""
        stem = name[:-len(tail)] if tail else name
        name = stem.encode("utf-8", errors="replace")[:176].decode("utf-8", errors="ignore") + tail
    return name or "attachment"


def _uploads(root) -> Path:
    directory = Path(root).resolve() / ".orch" / "uploads"
    if directory.resolve() != directory:
        raise ValueError("附件目录已被重定向")
    return directory


def _metadata(path: Path, name: str, mime: str, size: int) -> dict:
    mime = mime.strip().lower()[:127]
    if not _MIME.fullmatch(mime):
        mime = "application/octet-stream"
    return {"path": str(path), "name": name, "mime": mime, "size": size,
            "kind": "image" if mime in IMAGE_MIMES else "file"}


def store_upload(root, name, mime, data) -> dict:
    try:
        if not all(isinstance(value, str) for value in (name, mime, data)):
            raise ValueError("附件参数无效")
        if len(data) > 4 * ((MAX_SIZE + 2) // 3):
            raise ValueError(TOO_LARGE)
        try:
            body = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("附件编码无效") from None
        if len(body) > MAX_SIZE:
            raise ValueError(TOO_LARGE)
        safe = _safe_name(name)
        directory = _uploads(root)
        directory.mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        while True:
            path = directory / f"{timestamp}-{secrets.token_hex(2)}-{safe}"
            try:
                stream = path.open("xb")
            except FileExistsError:
                continue
            try:
                with stream:
                    stream.write(body)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            return {"ok": True, "attachment": _metadata(path, safe, mime, len(body))}
    except (OSError, RuntimeError, ValueError) as exc:
        return {"ok": False, "error": f"无法保存附件：{exc}" if isinstance(exc, OSError) else str(exc)}


def upload_path(root, name) -> Path:
    if not isinstance(name, str) or not name or name != name.rstrip(" .") or _INVALID_NAME.search(name):
        raise ValueError("附件路径无效")
    directory = _uploads(root)
    path = directory / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("附件路径无效")
    return path


def validate_uploads(root, attachments) -> list[dict]:
    valid = []
    if not isinstance(attachments, list):
        return valid
    for attachment in attachments[:MAX_ATTACHMENTS]:
        if not isinstance(attachment, dict) or not isinstance(attachment.get("path"), str):
            continue
        try:
            supplied = Path(attachment["path"])
            path = upload_path(root, supplied.name)
            if supplied != path:
                continue
            size = path.stat().st_size
            if size > MAX_SIZE:
                continue
            fields = path.name.split("-", 3)
            name = fields[3] if len(fields) == 4 else path.name
            mime = attachment.get("mime")
            valid.append(_metadata(path, name, mime if isinstance(mime, str) else "", size))
        except (OSError, RuntimeError, ValueError):
            continue
    return valid


def image_mime(body: bytes) -> str | None:
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if body.startswith(b"RIFF") and body[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_paths(root, attachments):
    for attachment in attachments or ():
        if attachment["kind"] != "image":
            continue
        try:
            path = upload_path(root, Path(attachment["path"]).name)
            if path == Path(attachment["path"]) and path.stat().st_size <= MAX_SIZE:
                yield path, attachment["mime"]
        except (OSError, RuntimeError, ValueError):
            continue


def encoded_images(root, attachments):
    for path, mime in image_paths(root, attachments):
        try:
            with path.open("rb") as source:
                body = source.read(MAX_SIZE + 1)
            if len(body) <= MAX_SIZE:
                yield mime, base64.b64encode(body).decode("ascii")
        except OSError:
            continue
