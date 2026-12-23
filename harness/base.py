"""Shared session lifecycle, journal, and per-conversation approval rules."""
from __future__ import annotations

import io
import json
import ntpath
import os
import re
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import procs
from .attachments import size_label

SHELL_TOOLS = {"Bash", "shell", "exec_command", "run_shell_command", "local_shell"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch", "write_file", "replace", "edit_file"}
MAX_EVENTS = 4000
REPLAY_EVENTS = 2000
STARTUP_TIMEOUT = 12.0
DEFAULT_DENY = "用户拒绝了这次操作"


class PermissionRules:
    def __init__(self):
        self._keys = set()

    @staticmethod
    def key(tool: str, tool_input: dict) -> tuple | None:
        if tool in SHELL_TOOLS:
            command = next((tool_input[name] for name in ("command", "cmd", "argv")
                            if tool_input.get(name)), None)
            if isinstance(command, (list, tuple)) and all(isinstance(arg, str) for arg in command):
                if any(re.search(r"[;|&\r\n]", arg) for arg in command):
                    return None
                words = command
            elif isinstance(command, str) and not re.search(r"[;|&\r\n]", command):
                words = command.split()
            else:
                return None
            program = next((word for word in words if not re.match(r"^[A-Za-z_]\w*=", word)), "")
            if program.startswith(('"', "'")) and not program.endswith(program[0]):
                return None
            program = ntpath.basename(program.strip("\"'")).lower().removesuffix(".exe")
            return (tool, program) if program else None
        if tool in EDIT_TOOLS:
            paths = tool_input.get("paths")
            if paths is None:
                paths = [tool_input.get("file_path") or tool_input.get("path")]
            if not isinstance(paths, (list, tuple)) or not all(isinstance(path, str) and path for path in paths):
                return None
            directories = {ntpath.normpath(ntpath.dirname(ntpath.normpath(path))) for path in paths}
            return (tool, directories.pop()) if len(directories) == 1 else None
        return (tool,) if tool else None

    def add(self, tool: str, tool_input: dict) -> None:
        key = self.key(tool, tool_input)
        if key is not None:
            self._keys.add(key)

    def allows(self, tool: str, tool_input: dict) -> bool:
        return self.key(tool, tool_input) in self._keys

    def clear(self) -> None:
        self._keys.clear()


def _spawn_pipes(argv, *, cwd, env_overrides=None):
    env = {**os.environ, **env_overrides} if env_overrides else None
    job = procs.Job()
    try:
        process = procs.spawn(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, job=job)
    except BaseException:
        job.close()
        raise
    process._harness_job = job
    process.stdin = io.TextIOWrapper(process.stdin, encoding="utf-8", newline="\n")
    process.stdout = io.TextIOWrapper(process.stdout, encoding="utf-8", errors="replace")
    process.stderr = io.TextIOWrapper(process.stderr, encoding="utf-8", errors="replace")
    return process


def clip(content) -> str:
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return text if len(text) <= 6000 else text[:6000] + f"\n…（后面还有 {len(text) - 6000} 个字符）"


def merge_queued(texts) -> str:
    """把忙碌期间陆续排进来的几条消息合成一条；只有一条时原样返回。"""
    if len(texts) == 1:
        return texts[0]
    items = "\n\n".join(f"{i}. {text}" for i, text in enumerate(texts, 1))
    return f"（你忙的时候我陆续补充了 {len(texts)} 条，按时间先后，请一起考虑）\n\n{items}"


def error_text(error) -> str:
    return str(error.get("message") or error) if isinstance(error, dict) else str(error or "")


@dataclass
class _Child:
    process: object
    tail: deque
    one_shot: bool


@dataclass
class _Approval:
    tool: str
    tool_input: dict
    reply: object
    questions: list | None
    remember: bool


class Session:
    agent: str
    executable: str
    protocol = "stream"

    def __init__(self, project_id: str, root: str, *, permission: str = "ask",
                 model: str | None = None, spawn=None):
        if permission not in ("ask", "full"):
            raise ValueError(f"无效的 Harness 权限：{permission}")
        self.project_id = project_id
        self.root = str(root)
        self.permission = permission
        self.model = model
        self.current_model = None
        self.available_models = []
        self.on_model_info = None
        self.command = self.executable
        self.configured_args = ()
        self.env = {}
        self._spawn = _spawn_pipes if spawn is None else spawn
        self._lock = threading.RLock()
        self._changed = threading.Condition(self._lock)
        self._events = deque(maxlen=MAX_EVENTS)
        self._seq = 0
        self._journal = None
        self._journal_error = False
        self._journal_needs_newline = False
        self._state = "exited"
        self._child = None
        self._timer = None
        self._queue = deque()
        self._pending = {}
        self._rules = PermissionRules()
        self._tools = {}
        self._reviewed_tools = set()
        self._ready = self._busy = self._interrupted = self._stopping = False
        self._one_shot_result = None
        self._session_ids = {}
        self._fresh = self._fork = False
        self.last_activity_at = time.time()

    def _load_journal(self):
        if self._journal is not None:
            return
        if not self.agent or self.agent in (".", "..") or re.search(r'[\\/:*?"<>|\x00-\x1f]', self.agent):
            raise ValueError("无效的 Harness 成员名称")
        self._journal = Path(self.root) / ".orch" / "harness" / f"{self.agent}.jsonl"
        replay = deque(maxlen=REPLAY_EVENTS)
        try:
            with self._journal.open(encoding="utf-8", errors="replace") as source:
                for line in source:
                    self._journal_needs_newline = not line.endswith("\n")
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if (not isinstance(event, dict) or not isinstance(event.get("type"), str)
                            or type(event.get("seq")) is not int):
                        continue
                    replay.append(event)
                    self._seq = max(self._seq, event["seq"])
                    if event["type"] == "conversation":
                        self._fresh = bool(event.get("fresh"))
                    elif event["type"] == "init" and event.get("backend") and event.get("session_id"):
                        self._session_ids[event["backend"]] = event["session_id"]
                        self._fresh, self._fork = False, bool(event.get("fork"))
        except FileNotFoundError:
            pass
        except OSError as exc:
            self._journal_error = True
            self._record({"type": "error", "text": f"无法读取对话记录：{exc}"})
        self._events.extendleft(reversed(replay))

    def events_since(self, seq: int, timeout: float = 0.0) -> tuple[list[dict], int, bool]:
        with self._changed:
            self._load_journal()
            if seq == self._seq and timeout > 0 and self._state not in ("sleeping", "exited"):
                self._changed.wait_for(lambda: self._seq != seq, timeout)
            first = self._events[0]["seq"] if self._events else self._seq + 1
            if seq > self._seq or seq < first - 1:
                return list(self._events), self._seq, True
            return [event for event in self._events if event["seq"] > seq], self._seq, False

    def import_messages(self, messages) -> int:
        """把在别处（Claude 应用）进行的几轮补进记录；只记录，不会再发给 CLI。"""
        from .conversations import message_event

        with self._lock:
            self._load_journal()
            for item in messages:
                self._emit(message_event(item))
            return len(messages)

    def _record(self, event):
        self._seq += 1
        stored = {**event, "seq": self._seq, "at": time.time()}
        self._events.append(stored)
        self._changed.notify_all()
        return stored

    def _emit(self, event: dict) -> None:
        with self._changed:
            self._load_journal()
            stored = self._record(event)
            try:
                self._journal.parent.mkdir(parents=True, exist_ok=True)
                with self._journal.open("a", encoding="utf-8") as output:
                    prefix = "\n" if self._journal_needs_newline else ""
                    output.write(prefix + json.dumps(stored, ensure_ascii=False) + "\n")
                self._journal_needs_newline = False
            except OSError as exc:
                if not self._journal_error:
                    self._journal_error = True
                    self._record({"type": "error", "text": f"无法保存对话记录：{exc}"})

    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def resumable(self) -> bool:
        with self._lock:
            self._load_journal()
            return bool(self._session_ids or any(event["type"] == "user" for event in self._events))

    def _set_state(self, state):
        if state != self._state:
            self._state = state
            self.last_activity_at = time.time()
            self._emit({"type": "state", "state": state})

    def _sync_state(self):
        if self._stopping:
            return
        if self._pending:
            self._set_state("awaiting_approval")
        elif not self._ready:
            self._set_state("starting")
        else:
            self._set_state("responding" if self._busy else "ready")

    def start(self, resume: bool) -> None:
        with self._lock:
            if self._stopping or self._state not in ("exited", "sleeping"):
                return
            self._load_journal()
            self.protocol = "stream"
            self._rules.clear()
            self._tools.clear()
            self._reviewed_tools.clear()
            self._ready = self._busy = self._interrupted = False
            self._resume = resume and not self._fresh
            self._set_state("starting")
            self._start_stream()

    def _start_stream(self):
        raise NotImplementedError

    def _init_event(self, backend, session_id=None, **fields):
        if session_id:
            self._session_ids[backend] = session_id
            self._fresh = self._fork = False
        model = fields.get("model")
        if isinstance(model, str) and model:
            self.current_model = model
        self._emit({"type": "init", "backend": backend, "session_id": session_id, **fields})

    def _report_models(self, entries, id_field, label_field):
        self.available_models = [
            {"id": entry[id_field], "label": entry.get(label_field) or entry[id_field]}
            for entry in entries if isinstance(entry, dict)
            and isinstance(entry.get(id_field), str) and entry[id_field]
        ]
        if self.on_model_info is not None:
            self.on_model_info(available_models=self.available_models)

    def _mark_ready(self):
        self._cancel_timer()
        self._ready = True
        self._emit({"type": "ready", "protocol": self.protocol})
        self._drain()
        self._sync_state()

    def send(self, text: str, mode: str = "send", attachments=None) -> bool:
        text = text.strip() if isinstance(text, str) else ""
        if not (text or attachments) or mode not in ("send", "queue", "interrupt"):
            return False
        attachments = [{key: item[key] for key in ("path", "name", "mime", "size", "kind")}
                       for item in attachments or ()]
        with self._lock:
            if self._stopping or self._state in ("exited", "sleeping"):
                return False
            if self._ready and not self._busy and not self._pending:
                return self._send(text, attachments)
            if mode == "interrupt":
                if (self._busy or self._pending) and not self.interrupt():
                    return False
                self._queue.appendleft((text, True, attachments))
            else:
                self._queue.append((text, False, attachments))
            if mode == "queue":
                self._emit({"type": "queued", "text": text,
                            **({"attachments": attachments} if attachments else {})})
            return True

    def _send(self, text, attachments):
        prompt = text
        if attachments:
            lines = ["附件（已保存在项目里，可以直接读取）："]
            lines.extend(f"- {item['path']}（{item['name']}，{size_label(item['size'])}）"
                         for item in attachments)
            prompt = "\n\n".join(filter(None, (text, "\n".join(lines))))
        self._busy = True
        self._tools.clear()
        self._reviewed_tools.clear()
        self._one_shot_result = None
        sent = self._send_prompt(prompt, attachments) if attachments else self._send_prompt(prompt)
        if not sent:
            self._busy = False
            self._sync_state()
            return False
        self.last_activity_at = time.time()
        self._emit({"type": "user", "text": text,
                    **({"attachments": attachments} if attachments else {})})
        self._sync_state()
        return True

    def _drain(self):
        while self._ready and not (self._busy or self._pending or self._stopping) and self._queue:
            if not self._send(*self._next_queued()):
                self._emit({"type": "error", "text": "排队消息发送失败"})

    def _next_queued(self):
        """取出下一轮要发的内容。「打断并发送」的那条单独发；
        普通排队的几条合成一条，免得每条补充都单独占一轮、送到时已经过时。"""
        text, urgent, attachments = self._queue.popleft()
        if urgent:
            return text, attachments
        texts = [text]
        merged = attachments.copy()
        while self._queue and not self._queue[0][1]:
            next_text, _, next_attachments = self._queue.popleft()
            texts.append(next_text)
            merged.extend(next_attachments)
        texts = [text for text in texts if text]
        return merge_queued(texts) if texts else "", merged

    def _send_prompt(self, text, attachments=None):
        raise NotImplementedError

    def interrupt(self) -> bool:
        with self._lock:
            if self._stopping or not (self._busy or self._pending) or not self._child:
                return False
            if self._interrupted:
                return True
            self._interrupted = True
            if not self._interrupt():
                self._interrupted = False
                return False
            self._cancel_approvals(reply=True)
            return True

    def _interrupt(self):
        return self._kill(self._child.process)

    def _finish_turn(self, subtype, *, is_error=False, text="", duration_ms=None):
        if self._interrupted and is_error:
            # 用户主动打断的那一轮：CLI 会报 error_during_execution 之类，统一成「已打断」，不当错误显示
            subtype, is_error, text = "interrupted", False, ""
        event = {"type": "result", "subtype": subtype, "text": text,
                 "is_error": is_error, "duration_ms": duration_ms}
        if self._child is not None and self._child.one_shot:
            self._one_shot_result = event
        else:
            self._complete_turn(event)

    def _complete_turn(self, event):
        self._interrupted = self._busy = False
        self._cancel_approvals()
        # 「上次成功的模型」只在一轮正常结束后记：模型名写错时 CLI 照样发 init，到回合才报错
        if not event.get("is_error") and self.current_model and self.on_model_info is not None:
            self.on_model_info(model=self.current_model)
        self._emit(event)
        self._drain()
        self._sync_state()

    def _assistant(self, text, *, streamed=False):
        if text:
            self._emit({"type": "assistant", "blocks": [{"type": "text", "text": text}], "streamed": streamed})

    def _tool_use(self, tool_id, tool, tool_input):
        self._tools[tool_id] = (tool, tool_input)
        self._emit({"type": "assistant", "blocks": [
            {"type": "tool_use", "id": tool_id, "name": tool, "input": tool_input}], "streamed": False})

    def _tool_result(self, tool_id, content, is_error=False):
        use = self._tools.pop(tool_id, None)
        if use and self.permission == "full" and not is_error and tool_id not in self._reviewed_tools:
            self._auto(*use, reason="full")
        self._emit({"type": "tool_result", "tool_use_id": tool_id,
                    "text": clip(content), "is_error": is_error})

    def _auto(self, tool, tool_input, reason):
        summary = next((tool_input[name] for name in ("command", "cmd", "argv", "file_path", "path", "paths")
                        if tool_input.get(name)), tool)
        self._emit({"type": "approval_auto", "tool": tool, "summary": clip(summary), "reason": reason})

    def _approval(self, request_id, tool, tool_input, reply, *, title="", description="",
                  blocked_path="", tool_use_id="", questions=None, remember=True):
        request_id = str(request_id)
        if request_id in self._pending:
            return
        if tool_use_id:
            self._reviewed_tools.add(tool_use_id)
        if self._interrupted:
            reply("cancelled", "", None)
            return
        if questions is None and remember and self._rules.allows(tool, tool_input):
            if reply("allow_once", "", None):
                self._auto(tool, tool_input, reason="session")
                return
        self._pending[request_id] = _Approval(tool, tool_input, reply, questions, remember)
        if questions is None:
            self._emit({"type": "approval", "id": request_id, "tool": tool, "input": tool_input,
                        "title": title, "description": description, "blocked_path": blocked_path,
                        "tool_use_id": tool_use_id})
        else:
            self._emit({"type": "question", "id": request_id, "questions": questions})
        self._sync_state()

    def decide(self, request_id: str, decision: str, message: str = "", answers: dict | None = None) -> bool:
        with self._lock:
            request_id = str(request_id)
            pending = self._pending.get(request_id)
            if not pending or decision not in ("deny", "allow_once", "allow_session"):
                return False
            allowed = decision != "deny"
            if allowed and pending.questions is not None and not (isinstance(answers, dict) and answers):
                return False
            message = "" if allowed else (message or "").strip() or DEFAULT_DENY
            if not pending.reply(decision, message, answers):
                return False
            del self._pending[request_id]
            remembered = (decision == "allow_session" and pending.remember and pending.questions is None
                          and self._rules.key(pending.tool, pending.tool_input) is not None)
            if remembered:
                self._rules.add(pending.tool, pending.tool_input)
            self.last_activity_at = time.time()
            self._emit({"type": "approval_done", "id": request_id, "message": message,
                        "behavior": "allow" if allowed else "deny",
                        "scope": "session" if remembered else ("once" if allowed else None),
                        "answers": answers if allowed and pending.questions is not None else None})
            self._drain()
            self._sync_state()
            return True

    def _cancel_approval(self, request_id, *, reply=False):
        request_id = str(request_id)
        pending = self._pending.pop(request_id, None)
        if pending is not None:
            if reply:
                pending.reply("cancelled", "", None)
            self._emit({"type": "approval_done", "id": request_id, "behavior": "cancelled",
                        "scope": None, "message": ""})

    def _cancel_approvals(self, *, reply=False):
        for request_id in list(self._pending):
            self._cancel_approval(request_id, reply=reply)

    def _launch(self, argv, *, env=None, one_shot=False):
        process = self._spawn(argv, cwd=self.root, env_overrides={**self.env, **(env or {})} or None)
        child = self._child = _Child(process, deque(maxlen=12), one_shot)
        stderr = threading.Thread(target=self._read_stderr, args=(child,), daemon=True)
        stderr.start()
        threading.Thread(target=self._read, args=(child, stderr), daemon=True).start()

    def _write_raw(self, data):
        if self._child is None:
            return False
        process = self._child.process
        if process.poll() is not None:
            return False
        try:
            process.stdin.write(data)
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _write(self, payload):
        return self._write_raw(json.dumps(payload, ensure_ascii=False) + "\n")

    def _turn_process(self, argv, text, *, env=None):
        try:
            self._launch(argv, env=env, one_shot=True)
        except OSError as exc:
            self._emit({"type": "error", "text": f"启动 {self.command} 失败：{exc}"})
            return False
        process = self._child.process
        try:
            self._write_raw(text)
            process.stdin.close()
        except (OSError, ValueError):
            self._kill(process)
        return True

    def _read_stderr(self, child):
        try:
            for line in child.process.stderr:
                if line.strip():
                    child.tail.append(line.rstrip())
        except (OSError, ValueError):
            pass

    def _read(self, child, stderr):
        process = child.process
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    with self._lock:
                        if child is not self._child or self._stopping:
                            return
                        try:
                            self._handle(message)
                        except (KeyError, TypeError, ValueError, AttributeError) as exc:
                            self._emit({"type": "error", "text": f"{self.command} 消息解析失败：{exc}"})
        except (OSError, ValueError):
            pass
        finally:
            try:
                code = process.wait(2.0)
            except (OSError, subprocess.TimeoutExpired):
                self._kill(process)
                code = process.poll()
            self._close_job(process)
            stderr.join(0.3)
            with self._lock:
                if child is self._child and not self._stopping:
                    self._child = None
                    self._on_exit(child, code)

    def _on_exit(self, child, code):
        detail = "\n".join(list(child.tail)[-6:])
        if not self._ready:
            self._startup_failed(detail or f"进程在握手时退出（{code}）")
        elif child.one_shot:
            if self._interrupted:
                result = {"type": "result", "subtype": "interrupted", "is_error": False, "text": "",
                          "duration_ms": None}
            else:
                result = self._one_shot_result
                if result is None or code not in (0, None):
                    error = (result or {}).get("text") or detail or f"{self.command} 回合异常退出（{code}）"
                    if result is None or not result["is_error"]:
                        self._emit({"type": "error", "text": error})
                    result = {"type": "result", "subtype": "error", "is_error": True, "text": error,
                              "duration_ms": (result or {}).get("duration_ms")}
            self._complete_turn(result)
        else:
            if self._busy or code:
                self._emit({"type": "error", "text": f"{self.command} 会话异常退出（{code}）"
                            + (f"\n{detail}" if detail else "")})
            self._exit(code)

    def _arm_timer(self):
        self._cancel_timer()
        timer = None

        def expired():
            with self._lock:
                if timer is self._timer and not self._ready and not self._stopping:
                    self._startup_failed("握手超时")

        timer = self._timer = threading.Timer(STARTUP_TIMEOUT, expired)
        timer.daemon = True
        timer.start()

    def _cancel_timer(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _startup_failed(self, detail):
        self._emit({"type": "error", "text": f"{self.command} 启动失败：{detail}"})
        self._retire_child()
        self._exit(None)

    def _retire_child(self):
        self._cancel_timer()
        if self._child is not None:
            process = self._child.process
            self._child = None
            self._kill(process)

    @staticmethod
    def _close_job(process):
        job = getattr(process, "_harness_job", None)
        if job is not None:
            job.close()

    @staticmethod
    def _kill(process):
        try:
            if process.poll() is None:
                job = getattr(process, "_harness_job", None)
                if job is not None:
                    try:
                        job.terminate()
                        return True
                    except OSError:
                        pass
                process.kill()
            return True
        except OSError:
            return False

    def _exit(self, code, state="exited"):
        self._cancel_timer()
        self._cancel_approvals()
        self._rules.clear()
        self._queue.clear()
        self._ready = self._busy = self._interrupted = False
        self.current_model = None
        self._emit({"type": "exit", "code": code})
        self._set_state(state)

    def _begin_stop(self):
        self._stopping = True
        self._cancel_timer()
        self._cancel_approvals(reply=True)
        return self._child.process if self._child is not None else None

    def _stop_process(self, process, timeout, state):
        code = None
        if process is not None:
            try:
                process.stdin.close()
                code = process.wait(max(0.0, timeout))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                self._kill(process)
                try:
                    code = process.wait(1.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        with self._changed:
            self._child = None
            self._exit(code, state)
            self._stopping = False
            self._changed.notify_all()

    def stop(self, timeout: float = 3.0) -> None:
        with self._changed:
            if self._stopping:
                self._changed.wait_for(lambda: not self._stopping)
            if self._state in ("exited", "sleeping"):
                return
            process = self._begin_stop()
        self._stop_process(process, timeout, "exited")

    def _sleep_if_idle(self, cutoff) -> bool:
        with self._lock:
            if self._stopping or self._state != "ready" or self.last_activity_at > cutoff:
                return False
            process = self._begin_stop()
        self._stop_process(process, 3.0, "sleeping")
        return True
