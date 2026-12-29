"""Local bridge for the FocusGate browser extension.

The extension posts the active tab address and title to http://127.0.0.1:8765/tab.
The server listens on the loopback interface only and keeps just the latest report
in memory. Nothing is written to disk.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger(__name__)

MAX_BODY = 16 * 1024


class BrowserBridge:
    def __init__(self, port: int = 8765, host: str = "127.0.0.1") -> None:
        self.host = host
        self.port = int(port)
        self._lock = threading.Lock()
        self._latest: dict | None = None
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        # Optional callback: (url, title) -> {"action": "allow" | "block", "reason": str}
        self.tab_verdict_fn = None

    # ------------------------------------------------------------------ server
    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> bool:
        if self._server is not None:
            return True
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "FocusGateBridge/1.0"

            def log_message(self, fmt, *args) -> None:  # noqa: A003 - silence request logs
                return

            def _send(self, status: int, payload: dict | None = None) -> None:
                body = json.dumps(payload or {}).encode("utf-8") if payload is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_OPTIONS(self) -> None:  # noqa: N802
                self._send(204, None)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/") in ("/ping", "/v1/ping"):
                    self._send(200, {"ok": True, "app": "FocusGate", "bridge": "browser"})
                else:
                    self._send(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                if self.path.rstrip("/") not in ("/tab", "/v1/tab"):
                    self._send(404, {"ok": False, "error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                except ValueError:
                    length = 0
                if length <= 0 or length > MAX_BODY:
                    self._send(400, {"ok": False, "error": "bad length"})
                    return
                try:
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send(400, {"ok": False, "error": "bad json"})
                    return
                if not isinstance(data, dict):
                    self._send(400, {"ok": False, "error": "bad json"})
                    return
                url = str(data.get("url", "") or "").strip()[:2000]
                title = str(data.get("title", "") or "").strip()[:500]
                if not url:
                    self._send(400, {"ok": False, "error": "missing url"})
                    return
                bridge.store(url, title)
                reply: dict = {"ok": True, "action": "allow"}
                fn = bridge.tab_verdict_fn
                if fn is not None:
                    try:
                        verdict = fn(url, title) or {}
                        action = str(verdict.get("action", "allow"))
                        reply["action"] = "block" if action == "block" else "allow"
                        if verdict.get("reason"):
                            reply["reason"] = str(verdict["reason"])[:200]
                        if verdict.get("site"):
                            reply["site"] = str(verdict["site"])[:120]
                        if verdict.get("until_s") is not None:
                            reply["until_s"] = float(verdict["until_s"])
                    except Exception:
                        log.exception("Tab verdict failed")
                self._send(200, reply)

        try:
            server = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError as exc:
            log.warning("Browser bridge could not listen on %s:%s: %s", self.host, self.port, exc)
            return False
        server.daemon_threads = True
        self.port = int(server.server_address[1])
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, name="FocusGateBridge", daemon=True)
        self._thread.start()
        log.info("Browser bridge listening on http://%s:%s", self.host, self.port)
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        self._thread = None

    # ------------------------------------------------------------------ state
    def store(self, url: str, title: str = "", ts: float | None = None) -> None:
        with self._lock:
            self._latest = {"url": url[:2000], "title": title[:500], "ts": float(ts if ts is not None else time.time())}

    def latest(self, max_age_s: float = 20.0, now: float | None = None) -> dict | None:
        with self._lock:
            report = dict(self._latest) if self._latest else None
        if report is None:
            return None
        current = time.time() if now is None else now
        if current - report["ts"] > max_age_s or report["ts"] - current > 5.0:
            return None
        return report
