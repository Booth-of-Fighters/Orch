"""Antigravity ACP with a sandboxed NDJSON fallback."""
from __future__ import annotations

from ._rpc import CLIENT, RpcSession
from .attachments import encoded_images
from .base import Session, error_text


class AgySession(RpcSession):
    agent = "gemini"
    executable = "agy"

    def _stream_command(self):
        argv = [self.command]
        if self._model_via_flag:
            argv += ["--model", self.model]
        argv.append("acp")
        if self.permission == "full":
            argv.append("--dangerously-skip-permissions")
        return argv

    def _start_stream(self):
        self._model_via_flag = False
        super()._start_stream()

    def _reset_stream(self):
        self._session_id = None
        self._draft = []
        self._prompt_images = False

    def _initialize(self):
        self._handshake("initialize", {"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": CLIENT},
                        self._initialized)

    def _initialized(self, result, error):
        if error or result.get("protocolVersion") != 1:
            self._startup_failed(error_text(error) or "ACP protocolVersion 不匹配")
            return
        previous = self._session_ids.get("agy") if self._resume else None
        capabilities = result.get("agentCapabilities") or {}
        self._prompt_images = (capabilities.get("promptCapabilities") or {}).get("image") is True
        if previous and not capabilities.get("loadSession", capabilities.get("load_session", True)):
            self._emit({"type": "note", "text": "Antigravity 上次对话无法恢复，已开启新会话。"})
            previous = None
        self._open_session(previous)

    def _open_session(self, previous):
        params = {"cwd": self.root, "mcpServers": []}
        if previous:
            params["sessionId"] = previous

        def opened(result, error):
            self._session_id = result.get("sessionId") or (previous if not error else None)
            if error or not self._session_id:
                if previous:
                    self._emit({"type": "note", "text": "Antigravity 上次对话无法恢复，已开启新会话。"})
                    self._open_session(None)
                else:
                    detail = error_text(error) or "未收到 sessionId"
                    if self._model_via_flag and error:
                        Session._startup_failed(self, detail)
                    else:
                        self._startup_failed(detail)
                return
            models = result.get("models") or {}
            available = models.get("availableModels")
            if isinstance(available, list):
                self._report_models(available, "modelId", "name")
            permission_mode = (result.get("modes") or {}).get("currentModeId") or ""
            current = models.get("currentModelId")
            if self.model is None or self.model == current or self._model_via_flag:
                self._model_ready(current, permission_mode)
            else:
                self._select_model(result, permission_mode, previous)

        self._handshake("session/load" if previous else "session/new", params, opened)

    def _restart_with_model_flag(self):
        self._retire_child()
        self._model_via_flag = True
        super()._start_stream()

    def _model_ready(self, model, permission_mode):
        self._init_event("agy", self._session_id, model=model or "", permission_mode=permission_mode)
        self._mark_ready()

    def _select_model(self, opened, permission_mode, previous):
        config = next((option for option in opened.get("configOptions") or []
                       if option.get("category") == "model" and option.get("id")), None)

        def failed(error):
            if isinstance(error, dict) and error.get("code") == -32601:
                self._restart_with_model_flag()
            elif previous:
                self._emit({"type": "note", "text": "Antigravity 上次对话无法恢复，已开启新会话。"})
                self._open_session(None)
            else:
                Session._startup_failed(self, error_text(error))

        def configured(result, error):
            if isinstance(error, dict) and error.get("code") == -32602:
                self._restart_with_model_flag()
                return
            if error:
                failed(error)
                return
            current = next((option.get("currentValue") for option in result.get("configOptions") or []
                            if option.get("id") == config["id"]), None)
            self._model_ready(current or self.model, permission_mode)

        def selected(result, error):
            if isinstance(error, dict) and error.get("code") in (-32601, -32602) and config:
                self._handshake("session/set_config_option", {
                    "sessionId": self._session_id, "configId": config["id"], "value": self.model,
                }, configured)
            elif error:
                failed(error)
            else:
                current = (result.get("models") or {}).get("currentModelId") or result.get("currentModelId")
                self._model_ready(current or self.model, permission_mode)

        self._handshake("session/set_model", {"sessionId": self._session_id, "modelId": self.model}, selected)

    def _prepare_turn(self):
        self._session_id = self._session_ids.get("agy") if self._resume else None
        self._turn_needs_launch = True

    def _send_prompt(self, text, attachments=None):
        self._draft.clear()
        if self.protocol == "turn":
            if self._turn_needs_launch:
                argv = [self.command, "--input-format", "stream-json", "--output-format", "stream-json",
                        "--dangerously-skip-permissions" if self.permission == "full" else "--sandbox"]
                if self.model is not None:
                    argv += ["--model", self.model]
                if self._session_id:
                    argv += ["--conversation", self._session_id]
                try:
                    self._launch(argv)
                except OSError as exc:
                    self._emit({"type": "error", "text": f"启动 Antigravity 失败：{exc}"})
                    return False
                self._turn_needs_launch = False
            return self._write({"event": "user", "message": {"content": text}})
        prompt = [{"type": "text", "text": text}]
        if self._prompt_images:
            prompt.extend({"type": "image", "mimeType": mime, "data": data}
                          for mime, data in encoded_images(self.root, attachments))
        return self._request("session/prompt", {"sessionId": self._session_id,
                                                "prompt": prompt}, self._prompt_done)

    def _flush_draft(self):
        if self._draft:
            self._assistant("".join(self._draft), streamed=True)
            self._draft.clear()

    def _delta(self, text):
        if text:
            self._draft.append(text)
            self._emit({"type": "delta", "index": 0, "text": text})

    def _prompt_done(self, result, error):
        self._flush_draft()
        if error:
            self._turn_error(error)
            return
        reason = result.get("stopReason") or "end_turn"
        if reason == "refusal":
            self._turn_error("Antigravity 拒绝了这条消息")
        else:
            self._finish_turn("cancelled" if self._interrupted else reason)

    def _interrupt(self):
        if self.protocol == "turn":
            return super()._interrupt()
        return self._notify("session/cancel", {"sessionId": self._session_id})

    def _on_exit(self, child, code):
        if self.protocol == "turn" and self._interrupted:
            self._turn_needs_launch = True
            self._flush_draft()
            self._finish_turn("cancelled")
        else:
            super()._on_exit(child, code)

    @staticmethod
    def _tool(update):
        kind = update.get("kind") or "other"
        raw = update.get("rawInput")
        tool_input = dict(raw) if isinstance(raw, dict) else {}
        if kind == "execute":
            name = "run_shell_command"
            if isinstance(raw, str):
                tool_input["command"] = raw
        elif kind in ("edit", "delete", "move"):
            name = "edit_file"
            paths = [location.get("path") for location in update.get("locations") or []]
            if len(paths) > 1 or (paths and not (tool_input.get("file_path") or tool_input.get("path"))):
                tool_input["paths"] = paths
        else:
            name = update.get("name") or kind
        return name, tool_input

    def _notification(self, method, params):
        if method != "session/update" or not self._ready or not self._busy:
            return
        if params.get("sessionId") not in (None, self._session_id):
            return
        update = params.get("update") or {}
        kind = update.get("sessionUpdate")
        tool_id = str(update.get("toolCallId") or "")
        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            if content.get("type") == "text":
                self._delta(content.get("text"))
        elif kind == "tool_call":
            self._flush_draft()
            self._tool_use(tool_id, *self._tool(update))
        elif kind == "tool_call_update" and update.get("status") in ("completed", "failed"):
            self._tool_result(tool_id, update.get("rawOutput") or update.get("content") or "",
                              update["status"] == "failed")

    def _server_request(self, request_id, method, params):
        if method != "session/request_permission" or params.get("sessionId") not in (None, self._session_id):
            super()._server_request(request_id, method, params)
            return
        call = params.get("toolCall") or {}
        tool, tool_input = self._tool(call)
        tool_id = str(call.get("toolCallId") or "")
        if tool_id in self._tools:
            old_tool, old_input = self._tools[tool_id]
            tool = old_tool if tool == "other" else tool
            tool_input = {**old_input, **tool_input}
        options = {option["kind"]: option["optionId"] for option in params.get("options") or []}

        def reply(decision, reason, answers):
            if decision in ("allow_once", "allow_session"):
                if "allow_once" not in options:
                    return False
                selected = options["allow_once"]
            elif decision == "deny":
                selected = options.get("reject_once")
            else:
                selected = None
            outcome = {"outcome": "selected", "optionId": selected} if selected is not None else {"outcome": "cancelled"}
            return self._reply(request_id, {"outcome": outcome})

        self._approval(request_id, tool, tool_input, reply, title=call.get("title") or "", tool_use_id=tool_id)

    def _handle_turn(self, message):
        kind = message.get("event")
        data = message.get(kind) or {}
        if kind == "init":
            self._session_id = message.get("conversation_id")
            fields = {"permission_mode": data.get("permission_mode") or ""}
            if data.get("model"):
                fields["model"] = data["model"]
            self._init_event("agy", self._session_id, **fields)
        elif kind == "step_update":
            self._delta(data.get("text_delta"))
        elif kind == "result":
            if data.get("response"):
                self._assistant(data["response"], streamed=bool(self._draft))
                self._draft.clear()
            else:
                self._flush_draft()
            if data.get("status") == "ERROR":
                self._turn_error(data.get("error"))
            else:
                self._finish_turn(data.get("finished_reason") or "completed",
                                  duration_ms=round(data.get("duration_seconds", 0) * 1000))
