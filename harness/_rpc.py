"""JSON-RPC transport shared by the three drivers that support a turn fallback."""
from __future__ import annotations

from .base import Session, error_text

CLIENT = {"name": "orch", "version": "0.7.0"}


class RpcSession(Session):
    rpc_version = True

    def _start_stream(self):
        self._rpc_id = 0
        self._requests = {}
        self._reset_stream()
        try:
            self._launch(self._stream_command())
        except OSError as exc:
            if self.model is None:
                self._startup_failed(str(exc))
            else:
                super()._startup_failed(str(exc))
            return
        self._arm_timer()
        self._initialize()

    def _reset_stream(self):
        pass

    def _startup_failed(self, detail):
        self._retire_child()
        self._cancel_approvals()
        self._requests.clear()
        self._rules.clear()
        self.protocol = "turn"
        self._emit({"type": "note", "text": f"{self.command} 全双工握手失败，已切换到回合模式：{detail}"})
        self._prepare_turn()
        self._mark_ready()

    def _prepare_turn(self):
        pass

    def _rpc_write(self, **frame):
        if self.rpc_version:
            frame["jsonrpc"] = "2.0"
        return self._write(frame)

    def _request(self, method, params, callback=None):
        self._rpc_id += 1
        request_id = self._rpc_id
        if not self._rpc_write(id=request_id, method=method, params=params):
            return False
        if callback is not None:
            self._requests[request_id] = callback
        return True

    def _notify(self, method, params=None):
        return self._rpc_write(method=method, **({"params": params} if params is not None else {}))

    def _reply(self, request_id, result):
        return self._rpc_write(id=request_id, result=result)

    def _reply_error(self, request_id, message, code=-32601):
        return self._rpc_write(id=request_id, error={"code": code, "message": message})

    def _handshake(self, method, params, callback):
        if not self._request(method, params, callback):
            self._startup_failed(f"无法写入 {method}")

    def _handle(self, message):
        if self.protocol == "turn":
            self._handle_turn(message)
        elif "method" in message:
            method, params = message["method"], message.get("params") or {}
            if "id" in message:
                self._server_request(message["id"], method, params)
            else:
                self._notification(method, params)
        elif "id" in message:
            callback = self._requests.pop(message["id"], None)
            if callback is not None:
                callback(message.get("result") or {}, message.get("error"))

    def _server_request(self, request_id, method, params):
        self._reply_error(request_id, f"Unsupported method: {method}")

    def _notification(self, method, params):
        pass

    def _turn_error(self, error):
        text = error_text(error) or f"{self.command} 回合失败"
        self._emit({"type": "error", "text": text})
        self._finish_turn("error", is_error=True, text=text)
