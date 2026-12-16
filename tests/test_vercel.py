"""Tests for the Vercel adapter, driven over real HTTP like the deploy does.

Run: python -m unittest discover -s tests -v
"""

import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import vercel  # noqa: E402
from app.llm import MockLLM  # noqa: E402
from app.vercel import ChatHandler, HealthHandler  # noqa: E402


def _serve(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d" % server.server_address[1]


class VercelAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # No network in tests: the adapter reads its provider from this module global.
        cls.original_llm = vercel.LLM
        vercel.LLM = MockLLM()
        cls.health_server, cls.health_base = _serve(HealthHandler)
        cls.chat_server, cls.chat_base = _serve(ChatHandler)

    @classmethod
    def tearDownClass(cls):
        for server in (cls.health_server, cls.chat_server):
            server.shutdown()
            server.server_close()
        vercel.LLM = cls.original_llm

    def _post(self, payload, raw=None):
        data = raw if raw is not None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.chat_base + "/api/chat",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_health_function(self):
        with urllib.request.urlopen(self.health_base + "/api/health", timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["provider"], "mock")

    def test_chat_function_round_trip(self):
        status, payload = self._post({"message": "what can you do"})
        self.assertEqual(status, 200)
        self.assertIn("speech", payload["reply"].lower())
        self.assertEqual(payload["provider"], "mock")
        self.assertIsInstance(payload["latency_ms"], int)

    def test_chat_function_rejects_bad_input(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post({"message": "   "})
        self.assertEqual(ctx.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post(None, raw=b"not json")
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
