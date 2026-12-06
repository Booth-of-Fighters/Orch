"""Claude Code sessions backed by a Windows pseudoconsole."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


STATES = ("starting", "ready", "listening", "responding", "awaiting_approval", "exited")
APPROVAL_PATTERNS = [
    r"\bDo you want to\b", r"❯\s*1\.\s*Yes\b", r"\bAllow\b", r"\(y/n\)", r"允许",
]
_ANSI = re.compile(
    r"(?:\x1b\]|\x9d)[^\x1b\x07\x9c]*(?:\x07|\x1b\\|\x9c)"
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])[^\x1b\x9c]*(?:\x1b\\|\x9c)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[ -/]*[0-~]"
)


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text)


def _has_approval(text: str) -> bool:
    return any(re.search(pattern, text[-1500:], re.IGNORECASE) for pattern in APPROVAL_PATTERNS)


def detect_state(tail: str, *, alive: bool, last_input_at: float | None,
                 last_output_at: float | None, now: float) -> str:
    if not alive:
        return "exited"
    if last_output_at is None:
        return "starting"
    quiet = now - last_output_at
    if quiet >= 0.8 and _has_approval(strip_ansi(tail)):
        return "awaiting_approval"
    if last_input_at is not None and now - last_input_at < 1.2:
        return "listening"
    return "responding" if quiet < 0.8 else "ready"


def build_claude_cmd(claude_path: str, resume: bool) -> list[str]:
    return [claude_path, "--continue"] if resume else [claude_path]


def build_external_cmd(root: str, claude_path: str, wt_path: str | None) -> list[str]:
    if wt_path:
        return [wt_path, "-d", root, claude_path]
    return ["cmd", "/c", "start", "", "/D", root, "powershell", "-NoExit", "-Command", claude_path]


class RingBuffer:
    def __init__(self, cap: int = 256 * 1024):
        self._cap = max(0, cap)
        self._text = ""
        self._seq = 0
        self._changed = threading.Condition()

    def append(self, text: str) -> int:
        with self._changed:
            self._seq += len(text)
            self._text = (self._text + text)[-self._cap:] if self._cap else ""
            self._changed.notify_all()
            return self._seq

    def since(self, seq: int) -> tuple[str, int]:
        with self._changed:
            start = max(0, seq - (self._seq - len(self._text)))
            return self._text[start:], self._seq


def _winpty():
    try:
        from winpty import Backend, PtyProcess
    except Exception:
        return None
    return PtyProcess, Backend.ConPTY


def _spawn_conpty(argv, *, cwd, dimensions):
    backend = _winpty()
    if backend is None:
        raise RuntimeError("内置终端不可用（pywinpty）")
    process, conpty = backend
    env = None
    if Path(argv[0]).suffix.lower() in (".cmd", ".bat"):
        # CreateProcess needs an executable. Expand the quoted shim path once in cmd.
        env = {**os.environ, "ORCH_CLAUDE_SHIM": f'"{argv[0]}"'}
        args = subprocess.list2cmdline(argv[1:])
        argv = ["cmd.exe", "/d", "/s", "/v:off", "/c", f"%ORCH_CLAUDE_SHIM% {args}"]
    # The library uses `backend or ...`, so pass the ConPTY selector 0 as a string.
    return process.spawn(argv, cwd=cwd, env=env, dimensions=dimensions, backend=str(conpty))


class ConsoleSession:
    def __init__(self, project_id: str, root: str, cmd: list[str], cols: int = 100, rows: int = 30,
                 spawn=None):
        self.project_id = project_id
        self.root = root
        self.cmd = list(cmd)
        self.buffer = RingBuffer()
        self.started_at: float | None = None
        self.last_input_at: float | None = None
        self.last_output_at: float | None = None
        self._dimensions = rows, cols
        self._spawn = _spawn_conpty if spawn is None else spawn
        self._process = None
        self._lock = threading.Lock()
        self._reader_done = threading.Event()
        self._state_from = 0
        self._clear_state_on_output = False

    def start(self) -> None:
        with self._lock:
            if self.started_at is not None:
                return
            process = self._spawn(self.cmd, cwd=self.root, dimensions=self._dimensions)
            self._process = process
            self.started_at = time.time()
            threading.Thread(target=self._read, args=(process,), daemon=True,
                             name=f"orch-console-{self.project_id}").start()

    def _read(self, process):
        try:
            while True:
                data = process.read(8192)
                if data:
                    with self.buffer._changed:
                        if self._clear_state_on_output:
                            self._state_from = self.buffer._seq
                            self._clear_state_on_output = False
                        self.last_output_at = time.time()
                        self.buffer.append(data)
        except (EOFError, OSError):
            pass
        finally:
            with self.buffer._changed:
                if not process.isalive():
                    # Release the PTY after EOF while keeping the replay buffer.
                    self._process = None
                self._reader_done.set()
                self.buffer._changed.notify_all()

    def write(self, data: str) -> None:
        with self._lock:
            process = self._process
            if process is None or not process.isalive():
                return
            with self.buffer._changed:
                self.last_input_at = time.time()
                if data == "\x1b" or any(key in data for key in ("\r", "\n", "\x03")):
                    # A subsequent redraw can dismiss the old approval prompt.
                    self._clear_state_on_output = True
            process.write(data)

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            self._dimensions = rows, cols
            process = self._process
            if process is not None and process.isalive():
                process.setwinsize(rows, cols)

    def alive(self) -> bool:
        process = self._process
        return bool(process is not None and process.isalive())

    def state(self, now: float | None = None) -> str:
        with self.buffer._changed:
            tail, _ = self.buffer.since(self._state_from)
            return detect_state(tail, alive=self.alive(), last_input_at=self.last_input_at,
                                last_output_at=self.last_output_at, now=time.time() if now is None else now)

    def _poll(self, seq: int, timeout: float) -> tuple[str, int]:
        with self.buffer._changed:
            self.buffer._changed.wait_for(
                lambda: self.buffer._seq != seq or self._reader_done.is_set(), timeout)
            return self.buffer.since(seq)

    def _request_exit(self, process, deadline: float):
        tail, seq = self.buffer.since(self._state_from)
        if _has_approval(strip_ansi(tail)):
            # Enter can select Yes in the permission prompt. Wait for the input prompt after Escape.
            process.write("\x1b")
            while self.alive() and (remaining := deadline - time.monotonic()) > 0:
                output, _ = self._poll(seq, remaining)
                visible = strip_ansi(output)
                if not _has_approval(visible) and re.search(r"(?:^|[\r\n])\s*[❯>]\s*$", visible):
                    break
                if self._reader_done.wait(min(0.05, remaining)):
                    return
            else:
                return
        process.write("\x15/exit\r")

    def stop(self, timeout: float = 3.0) -> None:
        with self._lock:
            process = self._process
            if process is None:
                return
            if self.alive():
                deadline = time.monotonic() + max(0, timeout)
                try:
                    self._request_exit(process, deadline)
                except (EOFError, OSError):
                    pass
                while self.alive() and (remaining := deadline - time.monotonic()) > 0:
                    time.sleep(min(0.05, remaining))
            if self.alive():
                if os.name == "nt" and process.pid:
                    from orch import kill_tree

                    try:
                        kill_tree(process.pid)
                    except OSError:
                        pass
                if self.alive():
                    process.terminate(force=True)
            if self._reader_done.wait(0.25) and not self.alive():
                self._process = None


class ConsolePool:
    def __init__(self, max_live: int = 3, idle_minutes: int = 30, spawn=None, claude_path=None, chat_spawn=None):
        self._max_live = max_live
        self._idle_seconds = idle_minutes * 60
        self._spawn = spawn
        self._chat_spawn = chat_spawn
        self._claude_path = claude_path
        self._sessions: dict[str, ConsoleSession] = {}
        self._lock = threading.RLock()

    def _command(self) -> str | None:
        return self._claude_path or shutil.which("claude")

    def available(self, chat: bool = False) -> tuple[bool, str]:
        if not self._command():
            return False, "找不到 claude 命令"
        if chat:                    # 聊天模式走管道，不需要 pywinpty
            return True, ""
        if self._spawn is None and _winpty() is None:
            return False, "内置终端不可用（pywinpty）"
        return True, ""

    def get(self, project_id: str) -> ConsoleSession | None:
        with self._lock:
            return self._sessions.get(project_id)

    def start(self, project_id: str, root: str, resume: bool = True, chat: bool = False) -> ConsoleSession:
        with self._lock:
            current = self._sessions.get(project_id)
            if current is not None and current.alive():
                return current
            claude = self._command()
            if not claude:
                raise RuntimeError("找不到 claude 命令")
            live = [session for session in self._sessions.values() if session.alive()]
            if len(live) >= self._max_live:
                now = time.time()
                idle = []
                for session in live:
                    activity = max(session.last_input_at or 0, session.last_output_at or 0) or session.started_at
                    if now - activity >= self._idle_seconds and session.state(now) not in (
                        "awaiting_approval", "responding", "exited",
                    ):
                        idle.append((activity, session))
                if idle:
                    min(idle, key=lambda item: item[0])[1].stop()
            if chat:
                from chat import ChatSession, build_chat_cmd
                session = ChatSession(project_id, root, build_chat_cmd(claude, resume), spawn=self._chat_spawn)
            else:
                session = ConsoleSession(project_id, root, build_claude_cmd(claude, resume), spawn=self._spawn)
            session.start()
            self._sessions[project_id] = session
            return session

    def stop(self, project_id: str) -> None:
        with self._lock:
            session = self._sessions.get(project_id)
            if session is not None:
                session.stop()

    def summary(self) -> dict[str, dict]:
        with self._lock:
            result = {}
            for key, session in self._sessions.items():
                state = session.state()
                result[key] = {"state": state, "root": session.root, "alive": state != "exited",
                               "started_at": session.started_at, "kind": getattr(session, "kind", "terminal")}
            return result

    def shutdown_all(self, timeout: float = 3.0) -> int:
        with self._lock:
            live = [session for session in self._sessions.values() if session.alive()]
            if live:
                with ThreadPoolExecutor(max_workers=len(live)) as workers:
                    list(workers.map(lambda session: session.stop(timeout), live))
            return sum(not session.alive() for session in live)
