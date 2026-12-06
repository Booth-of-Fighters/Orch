"""NDJSON control channel for the desktop runtime."""

import inspect
import json
import sys
import threading


class Bridge:
    def __init__(self, write_line, methods):
        self._write_line = write_line
        self._methods = methods
        self._write_lock = threading.Lock()

    def _send(self, message):
        line = json.dumps(message, ensure_ascii=True, allow_nan=False) + "\n"
        with self._write_lock:
            self._write_line(line)

    def _error(self, request_id, code, message):
        self._send({"id": request_id, "error": {"code": code, "message": message}})

    def handle_line(self, line):
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            print("orch runtime: 忽略无效的 JSON 请求", file=sys.stderr)
            return

        if not isinstance(request, dict) or type(request.get("id")) is not int:
            print("orch runtime: 忽略缺少整数 id 的请求", file=sys.stderr)
            return
        request_id = request["id"]
        name = request.get("method")
        method = self._methods.get(name) if isinstance(name, str) else None
        if method is None:
            self._error(request_id, "unknown_method", "未知的运行时方法")
            return

        params = request.get("params", {})
        if not isinstance(params, dict):
            self._error(request_id, "bad_params", "params 必须是 JSON 对象")
            return

        # Bind first so a TypeError from inside the method is reported as failed.
        try:
            signature = inspect.signature(method)
        except (ValueError, TypeError):
            signature = None
        if signature is not None:
            try:
                signature.bind(**params)
            except TypeError as exc:
                self._error(request_id, "bad_params", str(exc))
                return
        try:
            result = method(**params)
            self._send({"id": request_id, "result": result})
        except TypeError as exc:
            self._error(request_id, "bad_params" if signature is None else "failed", str(exc))
        except Exception as exc:
            self._error(request_id, "failed", str(exc))

    def emit(self, event, data):
        self._send({"event": event, "data": data})

    def serve(self, stdin):
        for line in stdin:
            self.handle_line(line)
