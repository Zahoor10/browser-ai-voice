"""Speech to text through Groq's OpenAI-compatible audio endpoint.

Standard library only, like the rest of the backend: the multipart body is
built by hand and the request goes out through urllib. webm/opus from the
browser's MediaRecorder is on Groq's accepted file-type list, so the recording
is uploaded as-is with no conversion.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid

from .llm import USER_AGENT

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "whisper-large-v3-turbo"
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_AUDIO_SECONDS = 60


class STTError(RuntimeError):
    """Raised when transcription fails."""


class STTRateLimited(STTError):
    """Raised when the transcription endpoint answers 429."""


def _multipart(fields, file_field, filename, content_type, audio):
    boundary = "----BrowserAIVoice" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
             % (boundary, name, value)).encode("utf-8")
        )
    parts.append(
        ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
         "Content-Type: %s\r\n\r\n" % (boundary, file_field, filename, content_type)).encode("utf-8")
    )
    parts.append(audio)
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(parts), "multipart/form-data; boundary=%s" % boundary


class GroqWhisper:
    """Transcribes a recorded clip with Groq's Whisper models."""

    name = "groq_whisper"

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        api_key: str = "",
        timeout: int = 60,
        max_bytes: int = MAX_AUDIO_BYTES,
    ):
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or DEFAULT_MODEL
        self.api_key = api_key
        self.timeout = timeout
        self.max_bytes = max_bytes

    def transcribe(self, audio: bytes, content_type: str = "audio/webm", filename: str = "clip.webm") -> dict:
        if not self.api_key:
            raise STTError("no API key is configured for transcription")
        if not audio:
            raise STTError("the recording was empty")
        if len(audio) > self.max_bytes:
            raise STTError("the recording is larger than %d bytes" % self.max_bytes)

        body, ctype = _multipart(
            {"model": self.model, "response_format": "verbose_json"},
            "file",
            filename,
            content_type or "audio/webm",
            audio,
        )
        request = urllib.request.Request(
            self.base_url + "/audio/transcriptions",
            data=body,
            headers={
                "Content-Type": ctype,
                "Accept": "application/json",
                # Groq's edge rejects the default Python-urllib signature with
                # HTTP 403 / error 1010, exactly like the chat endpoint.
                "User-Agent": USER_AGENT,
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )

        started = time.time()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if exc.code == 429:
                raise STTRateLimited("HTTP 429 from transcription: %s" % detail) from exc
            raise STTError("HTTP %s from transcription: %s" % (exc.code, detail)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise STTError("could not reach the transcription endpoint: %s" % exc) from exc
        except ValueError as exc:
            raise STTError("transcription endpoint returned invalid JSON") from exc

        if not isinstance(payload, dict):
            raise STTError("unexpected transcription response shape")

        return {
            "text": (payload.get("text") or "").strip(),
            "duration": payload.get("duration"),
            "model": self.model,
            "latency_ms": int((time.time() - started) * 1000),
        }


def _int_env(env, key: str, default: int) -> int:
    try:
        value = int(str(env.get(key) or "").strip())
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def build_stt(env=None):
    """Return the transcription client, or None when no key is configured."""
    env = os.environ if env is None else env
    api_key = (env.get("STT_API_KEY") or env.get("LLM_API_KEY") or "").strip()
    if not api_key:
        return None
    return GroqWhisper(
        base_url=(env.get("STT_BASE_URL") or DEFAULT_BASE_URL).strip(),
        model=(env.get("STT_MODEL") or DEFAULT_MODEL).strip(),
        api_key=api_key,
        timeout=_int_env(env, "STT_TIMEOUT", 60),
        max_bytes=_int_env(env, "STT_MAX_BYTES", MAX_AUDIO_BYTES),
    )
