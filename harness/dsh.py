"""DeepSeek Harness SDK with a headless process per fallback turn."""
from __future__ import annotations

import json
import tempfile
import uuid
from pathlib import Path

from ._rpc import RpcSession
from .attachments import encoded_images
from .base import error_text

_TOOL_NAMES = {
    "bash": "shell", "shell": "shell", "exec": "shell", "run_command": "shell",
    "write": "write_file", "edit": "edit_file", "apply_patch": "apply_patch",
}


class DshSession(RpcSession):
    agent = "deepseek"
    executable = "dsh"
    _headless_patch = None

    @property
    def _sdk_model(self):
        return self.model or "deepseek-flash"

    @property
    def _preset(self):
        return "danger-full-access" if self.permission == "full" else "workspace-write"

    @property
    def _policy(self):
        return "never" if self.permission == "full" else "ask"

    def _stream_command(self):
        return [self.command, "--profile", "sdk"]

    def _launch(self, argv, *, env=None, one_shot=False):
        super()._launch(argv, env={**(env or {}), "DSH_PERMISSION_MODE": self._preset}, one_shot=one_shot)

    def _reset_stream(self):
        self._session_id = None
        self._emitted_text = False
        self._prompt_token = None

    def _initialize(self):
        params = {"cwd": self.root, "provider": "deepseek-account", "model": self._sdk_model,
                  "reasoningEffort": "low", "approvalRequests": self.permission == "ask",
                  "capabilities": {"userQuestions": True}}
        self._handshake("initialize", params, self._initialized)

    def _initialized(self, result, error):
        if error or (result.get("serverInfo") or {}).get("name") != "deepseek-harness-sdk-runtime":
            self._startup_failed(error_text(error) or "未收到 DeepSeek SDK 标识")
            return
        previous = self._session_ids.get("dsh-sdk") if self._resume else None
        if previous:
            self._handshake("session/resume", {"sessionId": previous, "permissionMode": self._preset},
                            lambda reply, err: self._resumed(previous, err))
        else:
            self._resumed(None, None)

    def _resumed(self, previous, error):
        if error:
            self._emit({"type": "note", "text": "DeepSeek 上次 SDK 对话无法按当前权限恢复，已开启新会话。"})
        self._session_id = previous if previous and not error else f"session-{uuid.uuid4()}"
        if previous and not error:
            self._init_event("dsh-sdk", self._session_id, model=self._sdk_model, permission_mode=self._preset)
        self._mark_ready()

    def _prepare_turn(self):
        self._session_id = self._session_ids.get("dsh-headless") if self._resume else None

    def _send_prompt(self, text, attachments=None):
        self._emitted_text = False
        if self.protocol == "turn":
            return self._headless(text)
        token = self._prompt_token = object()
        plain = [{"type": "text", "text": text}]
        images = [{"type": "image", "data": data, "mimeType": mime}
                  for mime, data in encoded_images(self.root, attachments)]

        def request(blocks, callback):
            return self._request("session/prompt", {"sessionId": self._session_id, "contentBlocks": blocks},
                                 callback)

        def received(result, error):
            if token is not self._prompt_token:
                return
            # These errors reject the image before enqueue, so a path-only retry is safe.
            rejected = isinstance(error, dict) and (
                error.get("code") == -32602 or "SDK image prompt requires an attachment store" in error_text(error))
            if images and rejected and not self._interrupted:
                if request(plain, lambda _, err: self._prompt_received(token, err)):
                    return
            self._prompt_received(token, error)

        return request([*plain, *images], received)

    def _prompt_received(self, token, error):
        if token is not self._prompt_token:
            return
        if error:
            self._turn_error(error)
        elif self._session_ids.get("dsh-sdk") != self._session_id:
            self._init_event("dsh-sdk", self._session_id, model=self._sdk_model, permission_mode=self._preset)

    def _headless(self, text):
        from orch import resource_path

        argv = [self.command, "--profile", "headless", "--patch", str(resource_path("dsh-headless.patch.yml"))]
        if self.model is not None:
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="orch-dsh-model-",
                                                 suffix=".yml", delete=False) as patch:
                    self._headless_patch = Path(patch.name)
                    patch.write(f"- id: agent-default-model\n  config:\n    model: {json.dumps(self.model)}\n")
            except OSError as exc:
                self._remove_headless_patch()
                self._emit({"type": "error", "text": f"无法写入 DeepSeek 模型配置：{exc}"})
                return False
            argv += ["--patch", str(self._headless_patch)]
        argv += ["--json", "--permission-mode", self._preset, "--approval-policy", self._policy]
        if self._session_id:
            argv += ["--session-id", self._session_id]
        sent = self._turn_process([*argv, "-"], text)
        if not sent:
            self._remove_headless_patch()
        return sent

    def _remove_headless_patch(self):
        path, self._headless_patch = self._headless_patch, None
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                self._emit({"type": "error", "text": f"无法清理 DeepSeek 模型配置：{exc}"})

    def _exit(self, code, state="exited"):
        self._remove_headless_patch()
        super()._exit(code, state)

    def _on_exit(self, child, code):
        if child.one_shot:
            self._remove_headless_patch()
        if self.protocol == "stream" and self._interrupted:
            self._ready = False
            self._resolve_reason({"kind": "aborted"})
            self._rules.clear()
            self._resume = True
            self._start_stream()
        else:
            super()._on_exit(child, code)

    def _resolve_reason(self, reason):
        self._prompt_token = None
        kind = reason.get("kind") or "error"
        if kind == "error":
            self._turn_error(reason.get("error"))
        else:
            self._finish_turn(kind)

    @staticmethod
    def _tool_name(name):
        return _TOOL_NAMES.get(name.lower(), name)

    def _tool_started(self, data):
        tool_id = str(data.get("callId") or data.get("toolCallId") or data.get("id") or "")
        tool = data.get("toolName") or data.get("tool") or data.get("name")
        tool_input = data.get("input") or data.get("args") or data.get("arguments")
        if isinstance(tool_input, str):
            try:
                tool_input = json.loads(tool_input)
            except ValueError:
                tool_input = {}
        if not tool_id or not tool:
            return
        name = self._tool_name(tool)
        tool_input = tool_input if isinstance(tool_input, dict) else {}
        if tool_id not in self._tools:
            self._tool_use(tool_id, name, tool_input)
        elif tool_input:
            self._tools[tool_id] = (name, tool_input)

    def _tool_finished(self, data):
        message = data.get("message") or {}
        if message.get("role") == "user":
            for block in message.get("content") or []:
                if block.get("type") == "tool-result":
                    self._tool_finished(block)
            return
        data = {**data, **message}
        tool_id = str(data.get("callId") or data.get("toolCallId") or "")
        if tool_id:
            content = data.get("result", data.get("output", data.get("content") or data.get("error") or ""))
            if isinstance(content, list) and all(part.get("type") == "text" for part in content if isinstance(part, dict)):
                content = "\n".join(part["text"] for part in content if isinstance(part, dict) and part.get("text"))
            self._tool_result(tool_id, content, data.get("status") in ("failed", "error", "rejected")
                              or bool(data.get("isError") or data.get("error")))

    def _notification(self, method, params):
        if params.get("sessionId") != self._session_id:
            return
        if method == "user-question.cancelled":
            self._cancel_approval(params.get("requestId"))
            self._drain()
            self._sync_state()
        elif method == "session.event" and self._busy:
            event = params.get("event") or {}
            self._sdk_event(event.get("type"), event.get("data") or {})

    def _sdk_event(self, kind, data):
        if kind == "turn/start":
            if self._session_ids.get("dsh-sdk") != self._session_id:
                self._init_event("dsh-sdk", self._session_id, model=self._sdk_model, permission_mode=self._preset)
        elif kind == "assistant/message":
            blocks = (data.get("message") or {}).get("content") or []
            for block in blocks:
                if block.get("type") == "text":
                    text = block.get("text") or ""
                    self._assistant(text)
                    self._emitted_text = self._emitted_text or bool(text)
                elif block.get("type") in ("tool-call", "tool_call", "tool_use"):
                    self._tool_started(block)
                elif block.get("type") in ("tool-result", "tool_result"):
                    self._tool_finished(block)
        elif kind in ("tool/call", "tool/start"):
            self._tool_started(data)
        elif kind in ("tool/result", "tool/end"):
            self._tool_finished(data)
        elif kind == "turn/end" and not self._interrupted:
            self._resolve_reason(data.get("reason") or {})

    def _server_request(self, request_id, method, params):
        if params.get("sessionId") != self._session_id:
            super()._server_request(request_id, method, params)
            return
        if method == "user-question/ask":
            self._question(request_id, params)
            return
        if method != "approval/request":
            super()._server_request(request_id, method, params)
            return
        tool_id = str(params.get("callId") or "")
        tool = self._tool_name(str(params.get("toolName") or ""))
        registered_tool, registered_input = self._tools.get(tool_id, (tool, {}))
        raw = params.get("input")
        tool_input = raw if isinstance(raw, dict) else registered_input
        if not tool:
            tool = registered_tool

        def reply(decision, reason, answers):
            outcome = {"deny": "rejected", "cancelled": "cancelled"}.get(decision, "allowed-once")
            return self._reply(request_id, {"outcome": outcome})

        self._approval(request_id, tool, tool_input, reply, description=params.get("reason") or "",
                       tool_use_id=tool_id)

    def _question(self, rpc_id, params):
        questions = params.get("questions") or []

        def reply(decision, reason, answers):
            if decision in ("deny", "cancelled"):
                return self._reply(rpc_id, {"cancelled": True})
            submitted = []
            for question in questions:
                qid = question["id"]
                if not answers.get(qid):
                    return False
                labels = {option["label"] for option in question.get("options") or []}
                answer = answers[qid]
                values = answer if isinstance(answer, list) else [answer]
                if isinstance(answer, str) and answer not in labels and question.get("multiSelect"):
                    values = answer.split(", ")
                if not all(isinstance(value, str) for value in values):
                    return False
                selected = [value for value in values if value in labels]
                custom = ", ".join(value for value in values if value not in labels)
                if custom and not question.get("multiSelect"):
                    selected = []
                submitted.append({"id": qid, "selected": selected, **({"custom": custom} if custom else {})})
            return self._reply(rpc_id, {"answers": submitted})

        self._approval(params.get("requestId") or rpc_id, "AskUserQuestion", {}, reply, questions=questions)

    def _handle_turn(self, message):
        kind = message.get("type")
        if kind == "session":
            self._session_id = message.get("sessionId")
            self._headless_init(message)
        elif kind == "text":
            text = message.get("text") or ""
            self._assistant(text)
            self._emitted_text = self._emitted_text or bool(text)
        elif kind == "tool_call":
            self._tool_started(message)
        elif kind == "tool_result":
            self._tool_finished(message)
        elif kind == "final":
            self._session_id = message.get("sessionId") or self._session_id
            if self._session_id != self._session_ids.get("dsh-headless"):
                self._headless_init(message)
            if not self._emitted_text:
                self._assistant(message.get("text") or "")
            self._resolve_reason(message.get("reason") or {})
        elif kind == "error":
            self._turn_error(message.get("message"))

    def _headless_init(self, message):
        fields = {"permission_mode": self._preset}
        if message.get("model"):
            fields["model"] = message["model"]
        self._init_event("dsh-headless", self._session_id, **fields)
