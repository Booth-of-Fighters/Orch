"""Codex app-server and isolated exec turns."""
from __future__ import annotations

import json

from ._rpc import CLIENT, RpcSession
from .attachments import image_paths
from .base import Session, error_text

_COMMAND = "item/commandExecution/requestApproval"
_FILE = "item/fileChange/requestApproval"
_PERMISSIONS = "item/permissions/requestApproval"
_QUESTION = "item/tool/requestUserInput"


class CodexSession(RpcSession):
    agent = executable = "codex"
    rpc_version = False

    def _stream_command(self):
        return [self.command, *self._model_config(), "app-server", "--stdio"]

    def _model_config(self):
        # Dispatch commands include prompt and sandbox flags. Only carry model
        # selection into Harness; permission always comes from the session.
        config = {}
        args = iter(self.configured_args)
        for arg in args:
            if arg in ("-m", "--model"):
                model = next(args, None)
                if isinstance(model, str) and model:
                    config["model"] = json.dumps(model)
            elif arg in ("-c", "--config"):
                override = next(args, "")
                key, separator, value = override.partition("=")
                if separator and key in ("model", "model_provider", "model_reasoning_effort"):
                    config[key] = value
        if self.model is not None:
            config["model"] = json.dumps(self.model)
        return [part for key, value in config.items() for part in ("-c", f"{key}={value}")]

    def _reset_stream(self):
        self._thread = self._turn = None
        self._file_changes = {}
        self._deltas = set()
        self._completed_messages = set()
        self._prompt_token = None

    def _initialize(self):
        self._handshake("initialize", {"clientInfo": {**CLIENT, "title": "Orch"}, "capabilities": None},
                        self._initialized)

    def _initialized(self, result, error):
        if error or not self._notify("initialized"):
            self._startup_failed(error_text(error) or "无法写入 initialized")
            return
        previous = self._session_ids.get("codex") if self._resume else None
        self._list_models()
        self._open_thread(previous)

    def _list_models(self, cursor=None, entries=None):
        params = {"cursor": cursor} if cursor else {}

        def listed(result, error):
            data = result.get("data")
            if error or not isinstance(data, list):
                return
            models = [*(entries or []), *data]
            next_cursor = result.get("nextCursor")
            if next_cursor and next_cursor != cursor:
                self._list_models(next_cursor, models)
            else:
                self._report_models(models, "model", "displayName")

        self._request("model/list", params, listed)

    def _open_thread(self, thread=None):
        full = self.permission == "full"
        params = {"cwd": self.root, "sandbox": "danger-full-access" if full else "workspace-write",
                  "approvalPolicy": "never" if full else "untrusted", "approvalsReviewer": "user"}
        if self.model is not None:
            params["model"] = self.model
        if thread:
            params.update(threadId=thread, excludeTurns=True)
        else:
            params["ephemeral"] = False

        def opened(result, error):
            self._thread = (result.get("thread") or {}).get("id")
            if error or not self._thread:
                if thread:
                    self._emit({"type": "note", "text": "Codex 上次对话无法恢复，已开启新会话。"})
                    self._open_thread()
                else:
                    detail = error_text(error) or "未收到 thread.id"
                    if self.model is not None and error:
                        Session._startup_failed(self, detail)
                    else:
                        self._startup_failed(detail)
                return
            self._init_event("codex", self._thread, model=result.get("model") or "")
            self._mark_ready()

        self._handshake("thread/resume" if thread else "thread/start", params, opened)

    def _prepare_turn(self):
        self._exec_thread = self._session_ids.get("codex") if self._resume else None

    def _send_prompt(self, text, attachments=None):
        self._turn = None
        self._file_changes.clear()
        self._deltas.clear()
        self._completed_messages.clear()
        images = list(image_paths(self.root, attachments))
        if self.protocol == "turn":
            return self._exec(text, images)
        token = self._prompt_token = object()
        inputs = [{"type": "text", "text": text, "text_elements": []}]
        inputs.extend({"type": "localImage", "path": str(path)} for path, _ in images)
        params = {"threadId": self._thread, "input": inputs}
        return self._request("turn/start", params, lambda result, error: self._turn_started(token, result, error))

    def _exec(self, text, images):
        argv = [self.command, *self._model_config()]
        full = self.permission == "full"
        if not full:
            argv += ["-a", "never"]
        argv += ["exec"]
        if self._exec_thread:
            argv += ["resume", self._exec_thread]
        argv += ["--json"]
        if full:
            argv += ["--dangerously-bypass-approvals-and-sandbox"]
        elif self._exec_thread:
            argv += ["-c", 'sandbox_mode="workspace-write"']
        else:
            argv += ["-s", "workspace-write"]
        if not self._exec_thread:
            argv += ["-C", self.root]
        argv.extend(f"--image={path}" for path, _ in images)
        return self._turn_process([*argv, "-"], text)

    def _turn_started(self, token, result, error):
        if token is not self._prompt_token:
            return
        if error:
            self._turn_error(error)
        elif self._busy:
            self._set_turn((result.get("turn") or {}).get("id"))

    def _set_turn(self, turn):
        known = self._turn
        self._turn = turn or self._turn
        if self._interrupted and not known and self._turn:
            self._interrupt_turn()

    def _interrupt(self):
        if self.protocol == "turn":
            return super()._interrupt()
        return self._interrupt_turn() if self._turn else True

    def _interrupt_turn(self):
        def interrupted(result, error):
            if error and self._turn == turn:
                self._interrupted = False
                self._emit({"type": "error", "text": error_text(error)})

        turn = self._turn
        return self._request("turn/interrupt", {"threadId": self._thread, "turnId": turn}, interrupted)

    def _notification(self, method, params):
        if params.get("threadId") not in (None, self._thread):
            return
        if method == "serverRequest/resolved":
            self._cancel_approval(params.get("requestId"))
            self._drain()
            self._sync_state()
            return
        if not self._busy:
            return
        if method == "turn/started":
            self._set_turn((params.get("turn") or {}).get("id"))
        elif method == "item/agentMessage/delta":
            delta = params.get("delta")
            if delta:
                self._deltas.add(params.get("itemId"))
                self._emit({"type": "delta", "index": 0, "text": delta})
        elif method == "item/fileChange/patchUpdated":
            self._file_changes[params.get("itemId")] = params.get("changes") or []
        elif method in ("item/started", "item/completed"):
            self._item(params.get("item") or {}, method == "item/completed")
        elif method == "turn/completed":
            turn = params.get("turn") or {}
            if self._turn and turn.get("id") not in (None, self._turn):
                return
            self._turn = None
            self._prompt_token = None
            for item in turn.get("items") or []:
                if item.get("type") == "agentMessage":
                    self._item(item, True)
            status = turn.get("status") or "completed"
            detail = error_text(turn.get("error"))
            if status == "failed" and detail:
                self._emit({"type": "error", "text": detail})
            self._finish_turn(status, is_error=status == "failed", text=detail,
                              duration_ms=turn.get("durationMs"))
        elif method == "error" and not params.get("willRetry"):
            self._emit({"type": "error", "text": error_text(params.get("error"))})

    @staticmethod
    def _patch_input(changes):
        paths = [change.get("path") if isinstance(change, dict) else None for change in changes]
        return {"changes": changes, "paths": paths}

    def _item(self, item, complete):
        tool_id = str(item.get("id") or "")
        kind = item.get("type")
        if kind in ("agentMessage", "agent_message"):
            if complete and (not tool_id or tool_id not in self._completed_messages):
                if tool_id:
                    self._completed_messages.add(tool_id)
                self._assistant(item.get("text") or "", streamed=tool_id in self._deltas)
            return
        if kind in ("commandExecution", "command_execution"):
            tool, tool_input = "exec_command", {"command": item.get("command"), "cwd": item.get("cwd")}
            output = item.get("aggregatedOutput") or item.get("aggregated_output") or ""
        elif kind in ("fileChange", "file_change"):
            changes = item.get("changes") or self._file_changes.get(tool_id) or []
            self._file_changes[tool_id] = changes
            tool, tool_input, output = "apply_patch", self._patch_input(changes), changes
        elif kind in ("mcpToolCall", "mcp_tool_call", "dynamicToolCall"):
            tool = item.get("tool") or kind
            tool_input = item.get("arguments") or {}
            output = item.get("result") or item.get("error") or ""
        else:
            return
        if tool_id not in self._tools:
            self._tool_use(tool_id, tool, tool_input)
        if complete:
            self._tool_result(tool_id, output,
                              item.get("status") in ("failed", "declined", "interrupted")
                              or item.get("exitCode", item.get("exit_code")) not in (0, None))

    def _server_request(self, request_id, method, params):
        if params.get("threadId") not in (None, self._thread):
            self._reply_error(request_id, "Unknown thread", -32602)
            return
        tool_id = str(params.get("itemId") or "")
        questions = blocked_path = None
        remember = True
        if method == _COMMAND:
            tool = "exec_command"
            tool_input = {name: params[name] for name in ("command", "cwd") if name in params}
            remember = params.get("kind") in ("command", None)
        elif method == _FILE:
            tool = "apply_patch"
            tool_input = self._patch_input(self._file_changes.get(tool_id) or params.get("changes") or [])
            blocked_path = params.get("grantRoot")
        elif method == _PERMISSIONS:
            tool, tool_input = "permissions", params.get("permissions") or {}
            remember = False
        elif method == _QUESTION:
            tool, tool_input, questions = "AskUserQuestion", {}, params.get("questions") or []
        else:
            super()._server_request(request_id, method, params)
            return

        def reply(decision, reason, answers):
            allowed = decision in ("allow_once", "allow_session")
            if method == _PERMISSIONS:
                data = {"permissions": tool_input if allowed else {}, "scope": "turn"}
            elif method == _QUESTION:
                data = {"answers": {
                    str(key): {"answers": value if isinstance(value, list) else [value]}
                    for key, value in (answers or {}).items()
                } if allowed else {}}
            else:
                data = {"decision": "accept" if allowed else ("cancel" if decision == "cancelled" else "decline")}
            return self._reply(request_id, data)

        self._approval(request_id, tool, tool_input, reply, description=params.get("reason") or "",
                       blocked_path=blocked_path or "", tool_use_id=tool_id, questions=questions, remember=remember)

    def _handle_turn(self, message):
        kind = message.get("type")
        if kind == "thread.started":
            self._exec_thread = message.get("thread_id")
            self._init_event("codex", self._exec_thread)
        elif kind in ("item.started", "item.updated", "item.completed"):
            self._item(message.get("item") or {}, kind == "item.completed")
        elif kind == "turn.completed":
            self._finish_turn("completed")
        elif kind in ("turn.failed", "error"):
            self._turn_error(message.get("error") or message.get("message"))
