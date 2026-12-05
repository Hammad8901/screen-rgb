"""Settings page for Screen RGB, served on 127.0.0.1 only.

Security: the server binds to loopback, rejects requests whose Host header is
not this machine (blocks DNS-rebinding), and every change needs a random token
that is only embedded in the page itself (blocks other websites from POSTing).
"""
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UI_FILE = Path(__file__).resolve().parent / "ui" / "index.html"
TOKEN = secrets.token_urlsafe(24)


def start(app):
    port = int(app.cfg.get("ui_port", 6750))
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the log quiet
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _ok_host(self):
            if self.headers.get("Host") not in allowed_hosts:
                self._send(403, {"error": "forbidden"})
                return False
            return True

        def do_GET(self):
            if not self._ok_host():
                return
            if self.path in ("/", "/index.html"):
                html = UI_FILE.read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
                self._send(200, html.encode(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                from screen_rgb import MODES, MAPPINGS, REGIONS
                self._send(200, {"config": app.cfg, "devices": app.devices_info, "status": app.status,
                                 "paused": app.paused.is_set(),
                                 "calibrating": app.calibrate[0] if app.calibrate else None,
                                 "modes": MODES, "mappings": MAPPINGS, "regions": REGIONS})
            elif self.path == "/api/live":
                self._send(200, {"devices": app.live(), "status": app.status, "paused": app.paused.is_set()})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._ok_host():
                return
            if self.headers.get("X-Token") != TOKEN:
                self._send(403, {"error": "bad token"})
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            except ValueError:
                self._send(400, {"error": "bad json"})
                return
            if self.path == "/api/config":
                app.update_config(body)
                self._send(200, {"ok": True})
            elif self.path == "/api/action":
                act = body.get("action")
                if act == "pause":
                    app.paused.set()
                elif act == "resume":
                    app.paused.clear()
                elif act == "calibrate":
                    app.start_calibration(body.get("zone"))
                elif act == "stop_calibrate":
                    app.start_calibration(None)
                elif act == "redetect":
                    app.dirty.set()
                elif act == "settings_closed":
                    app.settings_closed()
                else:
                    self._send(400, {"error": "unknown action"})
                    return
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": "not found"})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
