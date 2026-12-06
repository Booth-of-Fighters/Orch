"""指挥席的聊天模式：不起终端，让 Claude Code 用结构化消息（stream-json）对话。

和 console.py 里的 ConsoleSession 长得一样（state / alive / stop / started_at …），所以会话池、托盘提示、
角色联动、退出确认都不用改；多出来的是一条事件流（events_since）和几个动作（send / decide / interrupt）。

线上格式照着官方 Claude Agent SDK（Python，0.2.190）的做法写，只用标准库：
  启动   claude --output-format stream-json --verbose --input-format stream-json
                --permission-prompt-tool stdio --include-partial-messages [--continue]
  握手   → {"type":"control_request","request_id":…,"request":{"subtype":"initialize","hooks":null}}
  发言   → {"type":"user","message":{"role":"user","content":…},"parent_tool_use_id":null,"session_id":"default"}
  确认   ← {"type":"control_request","request_id":…,"request":{"subtype":"can_use_tool","tool_name":…,"input":…}}
         → {"type":"control_response","response":{"subtype":"success","request_id":…,
            "response":{"behavior":"allow","updatedInput":…} 或 {"behavior":"deny","message":…}}}
  打断   → {"type":"control_request","request_id":…,"request":{"subtype":"interrupt"}}

权限上的规矩：
  - 不加任何放宽权限的参数。--permission-prompt-tool stdio 只是把「要不要允许」这句话从终端改道送到这里。
  - 这里从不替用户回答确认。每一条 can_use_tool 都进待确认队列，只有 decide() 被调用（用户在窗口里点了按钮）才回复。
  - 不认识的控制请求一律回错误，不猜。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path

from console import RingBuffer

MAX_EVENTS = 4000            # 事件流只留最近这么多条；页面落后太多时会收到 reset
MAX_TOOL_TEXT = 6000         # 工具输出在聊天里最多显示这么多字符，完整内容在 Claude 自己的记录里
STARTUP_GRACE = 12.0         # 带 --continue 启动后这么多秒内就退出，当作「没有可继续的对话」，自动开新会话重试一次
DEFAULT_DENY = "用户拒绝了这次操作"


def build_chat_cmd(claude_path: str, resume: bool) -> list[str]:
    cmd = [claude_path, "--output-format", "stream-json", "--verbose", "--input-format", "stream-json",
           "--permission-prompt-tool", "stdio", "--include-partial-messages"]
    return cmd + ["--continue"] if resume else cmd


PROXY_HINT = ("Claude Code 只认 http:// 或 https:// 开头的代理地址，不支持 SOCKS。"
              "请把环境变量 HTTPS_PROXY / HTTP_PROXY（或 ~/.claude/settings.json 里 env 的同名项）"
              "改成代理工具的 HTTP 端口或混合端口，例如 http://127.0.0.1:7890，然后彻底退出 orch 再打开。")


def proxy_env_fixes(environ) -> tuple[dict, list[str]]:
    """检查会被 Claude Code 读到的代理环境变量，返回 (要改写的变量, 给用户看的说明)。

    Claude Code 按 https_proxy、HTTPS_PROXY、http_proxy、HTTP_PROXY 的顺序取第一个设了的。
    - 只写了 host:port、没写 http:// 的：在终端里启动时能用，用管道启动（聊天模式）时会报
      UnsupportedProxyProtocol。这里替它补上 http://，只影响这次启动的 Claude 进程。
    - socks 开头的：Claude Code 不支持，没法替用户改，只给出说明。
    说明里不带变量的值，代理地址里可能有账号密码。
    """
    fixes, notes = {}, []
    for key, value in environ.items():
        if key.lower() not in ("https_proxy", "http_proxy"):
            continue
        value = (value or "").strip()
        if not value:
            continue
        if "://" not in value:
            fixes[key] = "http://" + value
            notes.append(f"代理环境变量 {key} 没有写 http://，这次启动已自动补上。建议把它改成完整写法。")
        elif value.split("://", 1)[0].lower().startswith("socks"):
            notes.append(f"代理环境变量 {key} 是 SOCKS 代理。" + PROXY_HINT)
    return fixes, notes


def _spawn_pipes(argv, *, cwd, env_overrides=None):
    env = {**os.environ, **env_overrides} if env_overrides else None
    if Path(argv[0]).suffix.lower() in (".cmd", ".bat"):
        # npm 装的 claude 是 .cmd 垫片，要经 cmd 才能带管道启动。路径放进环境变量，避免引号问题。
        env = {**(env or os.environ), "ORCH_CLAUDE_SHIM": f'"{argv[0]}"'}
        argv = ["cmd.exe", "/d", "/s", "/v:off", "/c", "%ORCH_CLAUDE_SHIM% " + subprocess.list2cmdline(argv[1:])]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    return subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            bufsize=1, creationflags=flags)


def _clip(text, limit=MAX_TOOL_TEXT) -> str:
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"\n…（后面还有 {len(text) - limit} 个字符）"


def _result_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif isinstance(block, dict):
                parts.append(f"[{block.get('type') or '内容'}]")
        return "\n".join(parts)
    return "" if content is None else json.dumps(content, ensure_ascii=False)


class ChatSession:
    kind = "chat"

    def __init__(self, project_id: str, root: str, cmd: list[str], spawn=None):
        self.project_id = project_id
        self.root = root
        self.cmd = list(cmd)
        self.buffer = RingBuffer(0)          # 终端那条通道在聊天模式下是空的，留着只为接口一致
        self.started_at: float | None = None
        self.last_input_at: float | None = None
        self.last_output_at: float | None = None
        self._spawn = _spawn_pipes if spawn is None else spawn
        self._process = None
        self._lock = threading.RLock()
        self._changed = threading.Condition(self._lock)
        self._events: list[dict] = []
        self._seq = 0
        self._pending: dict[str, dict] = {}      # request_id → 待确认的请求
        self._requests = 0
        self._ready = False                      # 握手完成
        self._busy = False                       # 这一轮还没出 result
        self._ended = threading.Event()
        self._stopping = False
        self._retried = False
        self._stderr_tail: list[str] = []
        self._draft = False                      # 这一条回复有没有流式片段

    # ── 和 ConsoleSession 一致的部分 ───────────────────────────
    def start(self) -> None:
        with self._lock:
            if self.started_at is not None:
                return
            self.started_at = time.time()
            self._launch()

    def _launch(self) -> None:
        fixes, notes = proxy_env_fixes(os.environ)
        for note in notes:
            self._emit({"type": "note", "text": note})
        self._proxy_hinted = any("SOCKS" in note for note in notes)
        process = self._spawn(self.cmd, cwd=self.root, **({"env_overrides": fixes} if fixes else {}))
        self._process = process
        threading.Thread(target=self._read, args=(process,), daemon=True,
                         name=f"orch-chat-{self.project_id}").start()
        threading.Thread(target=self._read_stderr, args=(process,), daemon=True,
                         name=f"orch-chat-err-{self.project_id}").start()
        self._control({"subtype": "initialize", "hooks": None}, process)

    def write(self, data: str) -> None:      # 终端按键：聊天模式下没有意义
        return None

    def resize(self, cols: int, rows: int) -> None:
        return None

    def alive(self) -> bool:
        process = self._process
        return bool(process is not None and process.poll() is None)

    def state(self, now: float | None = None) -> str:
        with self._lock:
            if not self.alive():
                return "exited"
            if self._pending:
                return "awaiting_approval"
            if not self._ready:
                return "starting"
            return "responding" if self._busy else "ready"

    def _poll(self, seq: int, timeout: float) -> tuple[str, int]:
        self._ended.wait(max(0.0, timeout))
        return "", 0

    def stop(self, timeout: float = 3.0) -> None:
        with self._lock:
            process = self._process
            self._stopping = True
            cancelled = list(self._pending)
            self._pending.clear()
            for request_id in cancelled:
                self._emit({"type": "approval_done", "id": request_id, "behavior": "cancelled"})
        if process is None:
            return
        if process.poll() is None:
            try:
                process.stdin.close()            # 输入一结束，Claude Code 会取消没回答的确认并自己退出
            except (OSError, ValueError):
                pass
            try:
                process.wait(max(0.0, timeout))
            except Exception:
                pass
        if process.poll() is None:
            try:
                if os.name == "nt" and process.pid:
                    from orch import kill_tree
                    kill_tree(process.pid)
                else:
                    process.kill()
            except OSError:
                pass
            try:
                process.wait(1.0)
            except Exception:
                pass

    # ── 聊天多出来的部分 ───────────────────────────────────────
    def events_since(self, seq: int, timeout: float = 0.0) -> tuple[list[dict], int, bool]:
        """返回 (新事件, 最新序号, 是否要求页面清空重来)。"""
        with self._changed:
            if seq == self._seq and timeout > 0 and not self._ended.is_set():
                self._changed.wait(timeout)
            first = self._events[0]["seq"] if self._events else self._seq + 1
            if seq > self._seq or seq < first - 1:
                return list(self._events), self._seq, True
            return [event for event in self._events if event["seq"] > seq], self._seq, False

    def send(self, text: str) -> bool:
        text = text.strip() if isinstance(text, str) else ""
        if not text or not self.alive():
            return False
        message = {"type": "user", "message": {"role": "user", "content": text},
                   "parent_tool_use_id": None, "session_id": "default"}
        with self._lock:
            if not self._write(message):
                return False
            self.last_input_at = time.time()
            self._busy = True
            self._emit({"type": "user", "text": text})
        return True

    def decide(self, request_id: str, allow: bool, message: str = "", answers: dict | None = None) -> bool:
        """用户对一条确认或提问的回答。只有这里会回复 can_use_tool。"""
        with self._lock:
            request = self._pending.get(request_id)
            if request is None:
                return False
            if allow:
                updated = request["input"]
                if request["tool"] == "AskUserQuestion":
                    if not isinstance(answers, dict) or not answers:
                        return False
                    updated = {"questions": request["input"].get("questions", []),
                               "answers": {str(k): v for k, v in answers.items()}}
                response = {"behavior": "allow", "updatedInput": updated}
            else:
                response = {"behavior": "deny", "message": (message or "").strip() or DEFAULT_DENY}
            if not self._write({"type": "control_response", "response": {
                    "subtype": "success", "request_id": request_id, "response": response}}):
                return False
            del self._pending[request_id]
            self.last_input_at = time.time()
            self._emit({"type": "approval_done", "id": request_id, "behavior": response["behavior"],
                        "message": response.get("message", ""),
                        "answers": answers if allow and request["tool"] == "AskUserQuestion" else None})
        return True

    def interrupt(self) -> bool:
        with self._lock:
            if not self.alive() or not self._ready:
                return False
            return self._control({"subtype": "interrupt"}) is not None

    # ── 内部 ───────────────────────────────────────────────────
    def _emit(self, event: dict) -> None:
        with self._changed:
            self._seq += 1
            event["seq"] = self._seq
            event["at"] = time.time()
            self._events.append(event)
            if len(self._events) > MAX_EVENTS:
                del self._events[:len(self._events) - MAX_EVENTS]
            self._changed.notify_all()

    def _write(self, payload: dict, process=None) -> bool:
        process = process or self._process
        if process is None or process.poll() is not None:
            return False
        try:
            process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _control(self, request: dict, process=None) -> str | None:
        with self._lock:
            self._requests += 1
            request_id = f"req_{self._requests}_{os.urandom(4).hex()}"
            ok = self._write({"type": "control_request", "request_id": request_id, "request": request}, process)
            return request_id if ok else None

    def _read_stderr(self, process) -> None:
        try:
            for line in process.stderr:
                line = line.rstrip()
                if line:
                    with self._lock:
                        self._stderr_tail = (self._stderr_tail + [line])[-12:]
        except (OSError, ValueError):
            pass

    def _read(self, process) -> None:
        try:
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue                     # 不是 JSON 的行（启动时偶尔有提示）直接略过
                if isinstance(message, dict):
                    with self._lock:
                        if process is not self._process:
                            return
                        self.last_output_at = time.time()
                        try:
                            self._handle(message)
                        except Exception as exc:  # 一条消息解析不了，不能把整条读取线程带走
                            self._emit({"type": "error", "text": f"有一条消息没能解析：{exc}"})
        except (OSError, ValueError):
            pass
        finally:
            self._finish(process)

    def _finish(self, process) -> None:
        try:
            code = process.wait(2.0)
        except Exception:
            code = None
        with self._lock:
            if process is not self._process:
                return
            quick = self.started_at is not None and time.time() - self.started_at < STARTUP_GRACE
            if (not self._stopping and not self._ready and quick and not self._retried
                    and "--continue" in self.cmd):
                # 多半是这个项目还没有可以继续的对话：换成新会话再试一次
                self._retried = True
                self.cmd = [part for part in self.cmd if part != "--continue"]
                self._stderr_tail = []
                self._emit({"type": "note", "text": "没有找到可以继续的对话，已开启新会话。"})
                try:
                    self._launch()
                    return
                except Exception as exc:
                    self._emit({"type": "error", "text": f"启动 Claude 失败：{exc}"})
            for request_id in list(self._pending):
                self._emit({"type": "approval_done", "id": request_id, "behavior": "cancelled"})
            self._pending.clear()
            self._busy = False
            detail = "\n".join(self._stderr_tail[-6:])
            if not self._stopping and (code not in (0, None) or not self._ready):
                self._emit({"type": "error", "text": "Claude 会话意外结束" + (f"（退出码 {code}）" if code else "")
                            + (("：\n" + detail) if detail else "")})
            self._emit({"type": "exit", "code": code})
            self._ended.set()

    def _proxy_hint(self, text) -> None:
        if isinstance(text, str) and "UnsupportedProxyProtocol" in text and not getattr(self, "_proxy_hinted", False):
            self._proxy_hinted = True
            self._emit({"type": "note", "text": "这个报错是代理地址的写法问题。" + PROXY_HINT})

    def _handle(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "control_response":
            response = message.get("response") or {}
            if not self._ready:
                if response.get("subtype") == "error":
                    self._emit({"type": "error", "text": f"和 Claude 握手失败：{response.get('error')}"})
                else:
                    self._ready = True
                    self._emit({"type": "ready"})
            return
        if kind == "control_request":
            self._handle_control(message)
            return
        if kind == "control_cancel_request":
            request_id = str(message.get("request_id") or "")
            if self._pending.pop(request_id, None) is not None:
                self._emit({"type": "approval_done", "id": request_id, "behavior": "cancelled"})
            return
        if message.get("parent_tool_use_id"):
            return                               # 子代理内部的消息不进主对话，结果会由工具结果带回来
        if kind == "stream_event":
            event = message.get("event") or {}
            if event.get("type") == "message_start":
                self._draft = False
            delta = event.get("delta") or {}
            if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
                self._draft = True
                self._emit({"type": "delta", "index": int(event.get("index") or 0), "text": delta["text"]})
            return
        if kind == "assistant":
            blocks = []
            for block in (message.get("message") or {}).get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and block.get("text"):
                    blocks.append({"type": "text", "text": block["text"]})
                elif block.get("type") == "tool_use":
                    blocks.append({"type": "tool_use", "id": str(block.get("id") or ""),
                                   "name": str(block.get("name") or ""), "input": block.get("input") or {}})
            if blocks:
                self._emit({"type": "assistant", "blocks": blocks, "streamed": self._draft})
                for block in blocks:
                    self._proxy_hint(block.get("text"))
            self._draft = False
            return
        if kind == "user":
            content = (message.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    self._emit({"type": "tool_result", "tool_use_id": str(block.get("tool_use_id") or ""),
                                "text": _clip(_result_text(block.get("content"))),
                                "is_error": bool(block.get("is_error"))})
            return
        if kind == "result":
            self._busy = False
            self._emit({"type": "result", "subtype": str(message.get("subtype") or ""),
                        "is_error": bool(message.get("is_error")),
                        "duration_ms": message.get("duration_ms"),
                        "text": str(message.get("result") or "") if message.get("is_error") else ""})
            self._proxy_hint(message.get("result"))
            return
        if kind == "system" and message.get("subtype") == "init":
            self._emit({"type": "init", "model": str(message.get("model") or ""),
                        "permission_mode": str(message.get("permissionMode") or "")})

    def _handle_control(self, message: dict) -> None:
        request_id = str(message.get("request_id") or "")
        request = message.get("request") or {}
        if request.get("subtype") != "can_use_tool" or not request_id:
            self._write({"type": "control_response", "response": {
                "subtype": "error", "request_id": request_id,
                "error": f"Unsupported control request subtype: {request.get('subtype')}"}})
            return
        tool = str(request.get("tool_name") or "")
        tool_input = request.get("input") if isinstance(request.get("input"), dict) else {}
        self._pending[request_id] = {"tool": tool, "input": tool_input}
        if tool == "AskUserQuestion":
            self._emit({"type": "question", "id": request_id, "questions": tool_input.get("questions") or []})
        else:
            self._emit({"type": "approval", "id": request_id, "tool": tool, "input": tool_input,
                        "tool_use_id": str(request.get("tool_use_id") or ""),
                        "title": str(request.get("title") or ""),
                        "description": str(request.get("description") or ""),
                        "blocked_path": str(request.get("blocked_path") or "")})
