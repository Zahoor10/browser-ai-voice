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

from app.llm import MockLLM  # noqa: E402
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
        self.assertIn("Voice Agent Chat Box", body)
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


if __name__ == "__main__":
    unittest.main()
