"""Claude Code stream-json session."""
from __future__ import annotations

import json
import os
import uuid

from .attachments import encoded_images
from .base import Session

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



class ClaudeSession(Session):
    agent = executable = "claude"

    def _start_stream(self):
        self._continuing = self._resume
        self._draft = False
        self._launch_claude()

    def _launch_claude(self):
        argv = [self.command, "--output-format", "stream-json", "--verbose",
                "--input-format", "stream-json", "--permission-prompt-tool", "stdio",
                "--include-partial-messages"]
        if self.model is not None:
            argv += ["--model", self.model]
        if self.permission == "full":
            argv += ["--permission-mode", "bypassPermissions", "--dangerously-skip-permissions"]
        if self._continuing:
            session_id = self._session_ids.get("claude")
            argv += ["--resume", session_id] if session_id else ["--continue"]
            if session_id and self._fork:
                argv.append("--fork-session")      # 从 Claude 应用接来的会话：另开分支，原会话不动
        fixes, notes = proxy_env_fixes({**os.environ, **self.env})
        for note in notes:
            self._emit({"type": "note", "text": note})
        self._proxy_hinted = any("SOCKS" in note for note in notes)
        try:
            self._launch(argv, env={**fixes, "ORCH_SESSION": "1"})
        except OSError as exc:
            self._continuing = False
            self._startup_failed(str(exc))
            return
        self._initialize_id = self._control("initialize", hooks=None)
        if self._initialize_id is None:
            self._startup_failed("无法写入 initialize")
        else:
            self._arm_timer()

    def _startup_failed(self, detail):
        self._proxy_hint(detail)
        if self._continuing:
            self._retire_child()
            self._continuing = False
            self._rules.clear()
            self._emit({"type": "note", "text": "没有找到可以继续的对话，已开启新会话。"})
            self._launch_claude()
        else:
            super()._startup_failed(detail)

    def _control(self, subtype, **fields):
        request_id = f"req_{uuid.uuid4().hex}"
        sent = self._write({"type": "control_request", "request_id": request_id,
                            "request": {"subtype": subtype, **fields}})
        return request_id if sent else None

    def _send_prompt(self, text, attachments=None):
        self._draft = False
        images = [{"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
                  for mime, data in encoded_images(self.root, attachments)]
        content = [{"type": "text", "text": text}, *images] if images else text
        return self._write({"type": "user", "message": {"role": "user", "content": content},
                            "parent_tool_use_id": None, "session_id": "default"})

    def _interrupt(self):
        return self._control("interrupt") is not None

    def _on_exit(self, child, code):
        self._proxy_hint("\n".join(child.tail))
        super()._on_exit(child, code)

    def _proxy_hint(self, text):
        if isinstance(text, str) and "UnsupportedProxyProtocol" in text and not self._proxy_hinted:
            self._proxy_hinted = True
            self._emit({"type": "note", "text": "这个报错是代理地址的写法问题。" + PROXY_HINT})

    def _handle(self, message):
        kind = message.get("type")
        if kind == "control_response":
            response = message.get("response") or {}
            if not self._ready and response.get("request_id") == self._initialize_id:
                if response.get("subtype") == "success":
                    self._mark_ready()
                else:
                    self._startup_failed(response.get("error") or "initialize 被拒绝")
        elif kind == "control_request":
            self._handle_control(message)
        elif kind == "control_cancel_request":
            self._cancel_approval(message.get("request_id"))
            self._drain()
            self._sync_state()
        elif message.get("parent_tool_use_id"):
            return
        elif kind == "stream_event":
            event = message.get("event") or {}
            if event.get("type") == "message_start":
                self._draft = False
            delta = event.get("delta") or {}
            if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
                self._draft = True
                self._emit({"type": "delta", "index": int(event.get("index") or 0), "text": delta["text"]})
        elif kind == "assistant":
            blocks = []
            for block in (message.get("message") or {}).get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and block.get("text"):
                    blocks.append({"type": "text", "text": block["text"]})
                    self._proxy_hint(block["text"])
                elif block.get("type") == "tool_use":
                    tool_id, name = str(block.get("id") or ""), str(block.get("name") or "")
                    tool_input = block.get("input") or {}
                    self._tools[tool_id] = (name, tool_input)
                    blocks.append({"type": "tool_use", "id": tool_id, "name": name, "input": tool_input})
            if blocks:
                self._emit({"type": "assistant", "blocks": blocks, "streamed": self._draft})
            self._draft = False
        elif kind == "user":
            content = (message.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    self._tool_result(str(block.get("tool_use_id") or ""), _result_text(block.get("content")),
                                      bool(block.get("is_error")))
        elif kind == "result":
            result = message.get("result") or ""
            errors = message.get("errors") or []
            self._proxy_hint(result or "\n".join(str(error) for error in errors))
            self._finish_turn(str(message.get("subtype") or ""), is_error=bool(message.get("is_error")),
                              duration_ms=message.get("duration_ms"),
                              text=str(result or "\n".join(map(str, errors))) if message.get("is_error") else "")
        elif kind == "system" and message.get("subtype") == "init":
            self._init_event("claude", message.get("session_id"), model=str(message.get("model") or ""),
                             permission_mode=str(message.get("permissionMode") or ""))

    def _handle_control(self, message):
        request_id = message.get("request_id")
        request = message.get("request") or {}

        def respond(subtype, **fields):
            return self._write({"type": "control_response", "response": {
                "subtype": subtype, "request_id": request_id, **fields}})

        if request.get("subtype") != "can_use_tool" or not request_id:
            respond("error", error=f"Unsupported control request subtype: {request.get('subtype')}")
            return
        tool = str(request.get("tool_name") or "")
        tool_input = request.get("input") if isinstance(request.get("input"), dict) else {}
        questions = (tool_input.get("questions") or []) if tool == "AskUserQuestion" else None

        def reply(decision, reason, answers):
            if decision in ("deny", "cancelled"):
                response = {"behavior": "deny", "message": reason or "操作已取消"}
            else:
                updated = tool_input if questions is None else {"questions": questions, "answers": answers}
                response = {"behavior": "allow", "updatedInput": updated}
            return respond("success", response=response)

        self._approval(request_id, tool, tool_input, reply, questions=questions,
                       tool_use_id=str(request.get("tool_use_id") or ""),
                       title=str(request.get("title") or ""), description=str(request.get("description") or ""),
                       blocked_path=str(request.get("blocked_path") or ""))
