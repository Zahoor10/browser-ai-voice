"""Vercel serverless entry points.

Vercel runs every file in ``api/`` as its own function and loads a class named
``handler`` that inherits from ``BaseHTTPRequestHandler``. The two classes here
delegate to the same helpers the local stdlib server uses (``app/server.py``),
so a deployed visitor and a local ``python run.py`` get identical behaviour.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler

from .llm import build_llm
from .server import MAX_BODY_BYTES, chat_response, health_payload, transcribe_response
from .stt import build_stt

# Built once per cold start, not once per request.
LLM = build_llm()
STT = build_stt()


class _BaseHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, payload) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _body_length(self) -> int:
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return 0

    def log_message(self, fmt, *args):
        print("[vercel] %s" % (fmt % args), flush=True)


class HealthHandler(_BaseHandler):
    """GET /api/health"""

    def do_GET(self):  # noqa: N802
        self._send_json(HTTPStatus.OK, health_payload(LLM, STT))


class ChatHandler(_BaseHandler):
    """POST /api/chat"""

    def do_POST(self):  # noqa: N802
        length = self._body_length()
        if length <= 0:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "empty body"})
            return
        if length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "body too large"})
            return
        status, payload = chat_response(LLM, self.rfile.read(length))
        self._send_json(status, payload)


class TranscribeHandler(_BaseHandler):
    """POST /api/transcribe - a recorded clip in, a transcript out."""

    def do_POST(self):  # noqa: N802
        length = self._body_length()
        if length <= 0:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "empty_audio", "message": "I did not hear anything. Tap the mic and try again."},
            )
            return
        if STT is not None and length > STT.max_bytes:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {
                    "error": "audio_too_large",
                    "message": "That recording is too long to send. Keep it under about a minute, "
                               "or type your question instead.",
                    "max_bytes": STT.max_bytes,
                },
            )
            return
        status, payload = transcribe_response(STT, self.rfile.read(length), self.headers.get("Content-Type", "audio/webm"))
        self._send_json(status, payload)
