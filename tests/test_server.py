"""End-to-end tests against a real server on a random port.

Run: python -m unittest discover -s tests -v
"""

import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest import mock  # noqa: E402

from app.llm import LLMError, LLMRateLimited, MockLLM  # noqa: E402
from app.server import reply_payload  # noqa: E402
from app.server import create_server  # noqa: E402


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0, MockLLM())
        cls.port = cls.server.server_address[1]
        cls.base = "http://127.0.0.1:%d" % cls.port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _post(self, path, payload):
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def _get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as response:
            return response.status, response.read().decode("utf-8")

    def test_index_page_served(self):
        status, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("Browser AI Voice", body)
        self.assertIn("/static/app.js", body)

    def test_static_assets(self):
        for path, needle in [("/static/app.js", "speechSynthesis"), ("/static/styles.css", "--accent")]:
            status, body = self._get(path)
            self.assertEqual(status, 200)
            self.assertIn(needle, body)

    def test_health(self):
        status, body = self._get("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["provider"], "mock")

    def test_chat_round_trip(self):
        status, payload = self._post("/api/chat", {"message": "hello"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["reply"].strip())
        self.assertEqual(payload["provider"], "mock")
        self.assertIsInstance(payload["latency_ms"], int)

    def test_chat_uses_history(self):
        history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
        status, payload = self._post("/api/chat", {"message": "what can you do", "history": history})
        self.assertEqual(status, 200)
        self.assertIn("speech", payload["reply"].lower())

    def test_empty_message_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/chat", {"message": "   "})
        self.assertEqual(ctx.exception.code, 400)

    def test_bad_json_rejected(self):
        request = urllib.request.Request(
            self.base + "/api/chat", data=b"not json", headers={"Content-Type": "application/json"}, method="POST"
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(ctx.exception.code, 400)

    def test_unknown_route_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/nope")
        self.assertEqual(ctx.exception.code, 404)

    def test_path_traversal_blocked(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/static/../app/server.py")
        self.assertIn(ctx.exception.code, (403, 404))


class _BusyLLM:
    name = "openai_compat"

    def __init__(self, failures):
        self.failures = failures
        self.calls = 0

    def reply(self, message, history=None):
        self.calls += 1
        if self.calls <= self.failures:
            raise LLMRateLimited("HTTP 429 from provider: slow down")
        return "a real answer"


class ProviderFailureTests(unittest.TestCase):
    def test_one_429_is_retried_and_then_answers(self):
        llm = _BusyLLM(failures=1)
        with mock.patch("app.server.time.sleep"):
            payload = reply_payload(llm, "hello")
        self.assertEqual(payload["provider"], "openai_compat")
        self.assertEqual(payload["reply"], "a real answer")
        self.assertEqual(llm.calls, 2)

    def test_persistent_429_is_reported_not_masked_as_offline_brain(self):
        llm = _BusyLLM(failures=5)
        with mock.patch("app.server.time.sleep"):
            payload = reply_payload(llm, "hello")
        self.assertEqual(payload["provider"], "rate_limited")
        self.assertEqual(payload["error"], "rate_limited")
        self.assertIn("rate limited", payload["reply"].lower())
        self.assertNotIn("placeholder", payload["reply"].lower())

    def test_a_broken_provider_still_falls_back_to_the_offline_brain(self):
        class Broken:
            name = "openai_compat"

            def reply(self, message, history=None):
                raise LLMError("connection refused")

        payload = reply_payload(Broken(), "what can you do")
        self.assertEqual(payload["provider"], "mock (fallback)")
        self.assertIn("speech", payload["reply"].lower())


if __name__ == "__main__":
    unittest.main()
