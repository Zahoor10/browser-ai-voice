"""HTTP server for the voice agent chat box.

Stdlib only (http.server), so the project runs with nothing but Python 3.9+.

Routes
    GET  /            -> chat UI
    GET  /static/*    -> css / js
    GET  /api/health  -> {"status", "provider", "model"}
    POST /api/chat    -> {"message", "history"} => {"reply", "provider", "latency_ms"}

The validation and reply helpers at the top are shared with the Vercel
functions in ``app/vercel.py``, so the deployed app and a local
``python run.py`` answer through exactly the same code.
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .llm import LLMError, LLMRateLimited, MockLLM, build_llm
from .stt import MAX_AUDIO_SECONDS, STTError, build_stt

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
MAX_BODY_BYTES = 64 * 1024
MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 6

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")


# --------------------------------------------------------------------------
# Shared request handling (local server and Vercel functions)
# --------------------------------------------------------------------------
def health_payload(llm, stt=None) -> dict:
    payload = {"status": "ok", "provider": llm.name, "model": getattr(llm, "model", "")}
    payload["stt"] = (
        {"provider": stt.name, "model": stt.model, "max_seconds": MAX_AUDIO_SECONDS}
        if stt is not None
        else {"provider": None, "model": None, "max_seconds": MAX_AUDIO_SECONDS}
    )
    return payload


def clean_history(history) -> list:
    """Keep only well-formed user/assistant turns, trimmed and capped."""
    if not isinstance(history, list):
        return []
    return [
        {"role": turn["role"], "content": str(turn.get("content", ""))[:MAX_MESSAGE_CHARS]}
        for turn in history[-MAX_HISTORY_TURNS:]
        if isinstance(turn, dict) and turn.get("role") in ("user", "assistant")
    ]


RATE_LIMIT_REPLY = (
    "The model is rate limited right now, so I cannot answer this second. "
    "Try again in a minute."
)
RATE_LIMIT_RETRY_SECONDS = 1.5


def reply_payload(llm, message: str, history=None) -> dict:
    """Ask the provider for a reply.

    A busy provider is retried once and then reported as busy, because a visitor
    should never be told the model is unavailable when it is only throttled.
    Only a genuine provider failure falls back to the offline brain.
    """
    started = time.time()
    provider = llm.name
    turns = clean_history(history)
    try:
        try:
            reply = llm.reply(message, turns)
        except LLMRateLimited:
            time.sleep(RATE_LIMIT_RETRY_SECONDS)
            reply = llm.reply(message, turns)
    except LLMRateLimited as exc:
        print("[warn] provider rate limited: %s" % exc, flush=True)
        return {
            "reply": RATE_LIMIT_REPLY,
            "provider": "rate_limited",
            "latency_ms": int((time.time() - started) * 1000),
            "error": "rate_limited",
        }
    except LLMError as exc:
        print("[warn] provider failed, using offline brain: %s" % exc, flush=True)
        reply = MockLLM().reply(message, turns)
        provider = "mock (fallback)"
    return {"reply": reply, "provider": provider, "latency_ms": int((time.time() - started) * 1000)}


def chat_response(llm, raw: bytes):
    """Validate a raw POST /api/chat body and answer it. Returns (status, payload)."""
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"}
    if not isinstance(payload, dict):
        return HTTPStatus.BAD_REQUEST, {"error": "expected a JSON object"}

    message = payload.get("message")
    if not isinstance(message, str) or not message.strip():
        return HTTPStatus.BAD_REQUEST, {"error": "'message' must be a non-empty string"}
    message = message.strip()[:MAX_MESSAGE_CHARS]

    return HTTPStatus.OK, reply_payload(llm, message, payload.get("history") or [])


TRANSCRIBE_TOO_BIG = (
    "That recording is too long to send. Keep it under about a minute, "
    "or type your question instead."
)


def transcribe_response(stt, raw: bytes, content_type: str = "audio/webm"):
    """Validate a recorded clip and transcribe it. Returns (status, payload)."""
    if stt is None:
        return HTTPStatus.SERVICE_UNAVAILABLE, {
            "error": "transcription_unavailable",
            "message": "Speech to text is not configured here. Type your question instead.",
        }
    if not raw:
        return HTTPStatus.BAD_REQUEST, {
            "error": "empty_audio",
            "message": "I did not hear anything. Tap the mic and try again.",
        }
    if len(raw) > stt.max_bytes:
        return HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {
            "error": "audio_too_large",
            "message": TRANSCRIBE_TOO_BIG,
            "max_bytes": stt.max_bytes,
            "max_seconds": MAX_AUDIO_SECONDS,
        }
    try:
        result = stt.transcribe(raw, content_type=content_type or "audio/webm")
    except STTError as exc:
        print("[warn] transcription failed: %s" % exc, flush=True)
        return HTTPStatus.BAD_GATEWAY, {
            "error": "transcription_failed",
            "message": "I could not transcribe that. Try again, or type your question instead.",
        }
    if not result.get("text"):
        return HTTPStatus.OK, {
            "error": "no_speech",
            "message": "I could not make out words in that. Try again, or type instead.",
            "text": "",
            "duration": result.get("duration"),
            "latency_ms": result.get("latency_ms"),
        }
    return HTTPStatus.OK, result


# --------------------------------------------------------------------------
# Local server
# --------------------------------------------------------------------------
class ChatHandler(BaseHTTPRequestHandler):
    server_version = "BrowserAIVoice/1.1"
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
            self._send_json(HTTPStatus.OK, health_payload(self.llm, getattr(self.server, "stt", None)))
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
        if route == "/api/transcribe":
            self._handle_transcribe()
            return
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

        status, payload = chat_response(self.llm, self.rfile.read(length))
        self._send_json(status, payload)

    def _handle_transcribe(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "empty_audio", "message": "I did not hear anything."})
            return
        stt = getattr(self.server, "stt", None)
        if stt is not None and length > stt.max_bytes:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": "audio_too_large", "message": TRANSCRIBE_TOO_BIG, "max_bytes": stt.max_bytes},
            )
            return
        raw = self.rfile.read(length)
        status, payload = transcribe_response(stt, raw, self.headers.get("Content-Type", "audio/webm"))
        self._send_json(status, payload)


def create_server(host: str = "127.0.0.1", port: int = 8000, llm=None, stt=None):
    """Build (but do not start) the HTTP server. Used by run.py and the tests."""
    server = ThreadingHTTPServer((host, port), ChatHandler)
    server.daemon_threads = True
    server.llm = llm or build_llm()
    server.stt = stt if stt is not None else build_stt()
    return server
