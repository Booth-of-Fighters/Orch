"""Development-only runtime for exercising the shell before orch runtime lands."""

import json
import mimetypes
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from runtime_bridge import Bridge

SETTINGS = {
    "close_behavior": "ask",
    "theme": "twilight",
    "vram": "standard",
    "autostart_tray": False,
}


class Dashboard(BaseHTTPRequestHandler):
    def do_GET(self):
        route = unquote(urlsplit(self.path).path)
        if route == "/api/settings":
            return self.reply_json(SETTINGS)
        if route == "/api/runtime":
            port = self.server.server_port
            return self.reply_json({
                "app": "orch", "version": "0.7.0-dev", "mode": "desktop",
                "port": port, "url": f"http://127.0.0.1:{port}", "active_project": None,
                "web_clients": 0, "window": {"pinned": False},
            })
        if route == "/api/projects":
            return self.reply_json({"active_id": None, "items": []})
        if route == "/api/runs":
            return self.reply_json({"error": "no_project"}, 409)

        if route == "/":
            file = ROOT / "dashboard.html"
        elif route.startswith("/assets/"):
            file = (ROOT / route.lstrip("/")).resolve()
            if not file.is_relative_to(ROOT / "assets"):
                return self.send_error(404)
        else:
            return self.send_error(404)
        if not file.is_file():
            return self.send_error(404)
        self.reply(file.read_bytes(), mimetypes.guess_type(file)[0] or "application/octet-stream")

    def log_message(self, format, *args):
        if len(args) < 2 or str(args[1]) not in ("200", "404", "409"):
            super().log_message(format, *args)

    def reply_json(self, data, status=200):
        self.reply(json.dumps(data).encode("utf-8"), "application/json", status)

    def reply(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def close_choice(choice, remember):
    if remember:
        SETTINGS["close_behavior"] = choice
    return {"ok": True}


def write_line(line):
    sys.stdout.write(line)
    sys.stdout.flush()


def main():
    bridge = Bridge(write_line, {
        "app.close_choice": close_choice,
        "app.quit_check": lambda: {"runs": 0, "sessions": 0},
    })
    with ThreadingHTTPServer(("127.0.0.1", 0), Dashboard) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            bridge.emit("ready", {"port": server.server_port, "version": "0.7.0-dev"})
            bridge.serve(sys.stdin)
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
