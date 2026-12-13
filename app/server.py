"""HTTP server for the voice agent chat box.

Stdlib only (http.server), so the project runs with nothing but Python 3.9+.

Routes
    GET  /            -> chat UI
    GET  /static/*    -> css / js
    GET  /api/health  -> {"status", "provider", "model"}
    POST /api/chat    -> {"message", "history"} => {"reply", "provider", "latency_ms"}
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .llm import LLMError, MockLLM, build_llm

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
MAX_BODY_BYTES = 64 * 1024
MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 20

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")


class ChatHandler(BaseHTTPRequestHandler):
    server_version = "VoiceAgentChatBox/1.0"
    protocol_version = "HTTP/1.1"

    # -- helpers ---------------------------------------------------------
    @property
    def llm(self):
        return self.server.llm  # type: ignore[attr-defined]

    def _send(self, status, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status, payload: dict) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _send_file(self, path: str) -> None:
        if not os.path.isfile(path):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as handle:
            self._send(HTTPStatus.OK, handle.read(), ctype)

    def log_message(self, fmt, *args):  # quieter, one line per request
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    # -- routes ----------------------------------------------------------
    def do_GET(self):  # noqa: N802
        route = self.path.split("?", 1)[0]
        if route in ("/", "/index.html"):
            self._send_file(os.path.join(STATIC_DIR, "index.html"))
            return
        if route == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {"status": "ok", "provider": self.llm.name, "model": getattr(self.llm, "model", "")},
            )
            return
        if route == "/favicon.ico":
            self._send(HTTPStatus.NO_CONTENT, b"", "image/x-icon")
            return
        if route.startswith("/static/"):
            candidate = os.path.normpath(os.path.join(STATIC_DIR, route[len("/static/"):]))
            if not candidate.startswith(STATIC_DIR + os.sep):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
                return
            self._send_file(candidate)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    do_HEAD = do_GET

    def do_POST(self):  # noqa: N802
        route = self.path.split("?", 1)[0]
        if route != "/api/chat":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "empty body"})
            return
        if length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "body too large"})
            return

        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
            return
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "expected a JSON object"})
            return

        message = payload.get("message")
        if not isinstance(message, str) or not message.strip():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'message' must be a non-empty string"})
            return
        message = message.strip()[:MAX_MESSAGE_CHARS]

        history = payload.get("history") or []
        if not isinstance(history, list):
            history = []
        clean_history = [
            {"role": turn["role"], "content": str(turn.get("content", ""))[:MAX_MESSAGE_CHARS]}
            for turn in history[-MAX_HISTORY_TURNS:]
            if isinstance(turn, dict) and turn.get("role") in ("user", "assistant")
        ]

        started = time.time()
        provider = self.llm.name
        try:
            reply = self.llm.reply(message, clean_history)
        except LLMError as exc:
            print("[warn] provider failed, using offline brain: %s" % exc)
            reply = MockLLM().reply(message, clean_history)
            provider = "mock (fallback)"

        self._send_json(
            HTTPStatus.OK,
            {"reply": reply, "provider": provider, "latency_ms": int((time.time() - started) * 1000)},
        )


def create_server(host: str = "127.0.0.1", port: int = 8000, llm=None):
    """Build (but do not start) the HTTP server. Used by run.py and the tests."""
    server = ThreadingHTTPServer((host, port), ChatHandler)
    server.daemon_threads = True
    server.llm = llm or build_llm()
    return server
