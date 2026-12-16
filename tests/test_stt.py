"""Tests for the speech-to-text path. Run: python -m unittest discover -s tests -v"""

import json
import os
import sys
import unittest
from http import HTTPStatus
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.server import health_payload, transcribe_response  # noqa: E402
from app.stt import STTError, GroqWhisper, _multipart, build_stt  # noqa: E402


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class MultipartTests(unittest.TestCase):
    def test_body_carries_model_and_audio(self):
        audio = b"OPUSDATA"
        body, content_type = _multipart({"model": "whisper-large-v3-turbo"}, "file", "clip.webm", "audio/webm", audio)
        self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="model"', body)
        self.assertIn(b"whisper-large-v3-turbo", body)
        self.assertIn(b'filename="clip.webm"', body)
        self.assertIn(b"Content-Type: audio/webm", body)
        self.assertIn(audio, body)
        self.assertTrue(body.endswith(b"--\r\n"))


class TranscribeTests(unittest.TestCase):
    def _client(self):
        return GroqWhisper("https://api.groq.com/openai/v1", "whisper-large-v3-turbo", "test-key")

    def test_transcribe_parses_verbose_json(self):
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse({"text": "  hello there ", "duration": 1.5})) as opened:
            result = self._client().transcribe(b"audio-bytes")
        self.assertEqual(result["text"], "hello there")
        self.assertEqual(result["duration"], 1.5)
        self.assertEqual(result["model"], "whisper-large-v3-turbo")
        self.assertIsInstance(result["latency_ms"], int)
        request = opened.call_args[0][0]
        self.assertEqual(request.full_url, "https://api.groq.com/openai/v1/audio/transcriptions")
        self.assertIn("multipart/form-data", request.get_header("Content-type"))
        self.assertTrue(request.get_header("User-agent").startswith("BrowserAIVoice/"))

    def test_no_key_is_an_error(self):
        with self.assertRaises(STTError):
            GroqWhisper(api_key="").transcribe(b"audio")

    def test_empty_audio_is_an_error(self):
        with self.assertRaises(STTError):
            self._client().transcribe(b"")

    def test_oversized_audio_is_an_error(self):
        client = GroqWhisper("https://api.groq.com/openai/v1", "m", "k", max_bytes=4)
        with self.assertRaises(STTError):
            client.transcribe(b"12345")


class FactoryTests(unittest.TestCase):
    def test_no_key_means_no_transcriber(self):
        self.assertIsNone(build_stt({}))

    def test_falls_back_to_the_chat_key(self):
        stt = build_stt({"LLM_API_KEY": "k"})
        self.assertEqual(stt.model, "whisper-large-v3-turbo")

    def test_settings_come_from_the_environment(self):
        stt = build_stt({"STT_API_KEY": "k", "STT_MODEL": "whisper-large-v3", "STT_MAX_BYTES": "1234"})
        self.assertEqual(stt.model, "whisper-large-v3")
        self.assertEqual(stt.max_bytes, 1234)


class _FakeSTT:
    name = "groq_whisper"
    model = "whisper-large-v3-turbo"
    max_bytes = 10

    def __init__(self, text="what is a vector database", fail=False):
        self.text = text
        self.fail = fail

    def transcribe(self, audio, content_type="audio/webm"):
        if self.fail:
            raise STTError("boom")
        return {"text": self.text, "duration": 2.0, "model": self.model, "latency_ms": 120}


class TranscribeResponseTests(unittest.TestCase):
    def test_success_returns_the_transcript(self):
        status, payload = transcribe_response(_FakeSTT(), b"audio")
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["text"], "what is a vector database")

    def test_unconfigured_transcription_is_a_readable_503(self):
        status, payload = transcribe_response(None, b"audio")
        self.assertEqual(status, HTTPStatus.SERVICE_UNAVAILABLE)
        self.assertIn("type", payload["message"].lower())

    def test_empty_clip_is_rejected(self):
        status, _ = transcribe_response(_FakeSTT(), b"")
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)

    def test_oversized_clip_is_rejected_with_a_readable_message(self):
        status, payload = transcribe_response(_FakeSTT(), b"x" * 50)
        self.assertEqual(status, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        self.assertIn("type your question", payload["message"].lower())

    def test_failure_is_readable_and_not_a_dead_end(self):
        status, payload = transcribe_response(_FakeSTT(fail=True), b"audio")
        self.assertEqual(status, HTTPStatus.BAD_GATEWAY)
        self.assertIn("type", payload["message"].lower())

    def test_silence_is_reported_without_an_error_status(self):
        status, payload = transcribe_response(_FakeSTT(text=""), b"audio")
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["error"], "no_speech")
        self.assertIn("type", payload["message"].lower())

    def test_health_reports_the_transcriber(self):
        from app.llm import MockLLM

        payload = health_payload(MockLLM(), _FakeSTT())
        self.assertEqual(payload["stt"]["model"], "whisper-large-v3-turbo")
        self.assertIsNone(health_payload(MockLLM())["stt"]["provider"])


if __name__ == "__main__":
    unittest.main()
