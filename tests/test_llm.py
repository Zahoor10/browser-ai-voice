"""Unit tests for the reply providers. Run: python -m unittest discover -s tests -v"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.llm import MockLLM, OpenAICompatLLM, LLMError, build_llm, SYSTEM_PROMPT  # noqa: E402


class MockLLMTests(unittest.TestCase):
    def setUp(self):
        self.llm = MockLLM()

    def test_reply_is_always_non_empty_text(self):
        for prompt in ["", "   ", "hello", "what is kafka", "asdfghjkl", "bye"]:
            reply = self.llm.reply(prompt)
            self.assertIsInstance(reply, str)
            self.assertTrue(reply.strip())

    def test_identity(self):
        self.assertIn("browser ai voice", self.llm.reply("who are you").lower())

    def test_greeting(self):
        reply = self.llm.reply("Hi there").lower()
        self.assertTrue("browser ai voice" in reply or "listening" in reply, reply)

    def test_capabilities(self):
        self.assertIn("speech", self.llm.reply("what can you do").lower())

    def test_unknown_question_mentions_the_topic(self):
        reply = self.llm.reply("explain quantum tunnelling")
        self.assertIn("quantum tunnelling", reply.lower())

    def test_history_is_accepted(self):
        history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
        self.assertTrue(self.llm.reply("thanks", history).strip())


class FactoryTests(unittest.TestCase):
    def test_defaults_to_mock(self):
        self.assertEqual(build_llm({}).name, "mock")

    def test_openai_compat_needs_base_url(self):
        llm = build_llm({"VOICE_LLM_PROVIDER": "openai_compat"})
        self.assertEqual(llm.name, "mock")

    def test_openai_compat_built_from_env(self):
        llm = build_llm(
            {
                "VOICE_LLM_PROVIDER": "openai_compat",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1/",
                "LLM_MODEL": "llama-3.1-8b-instant",
                "LLM_API_KEY": "test-key",
            }
        )
        self.assertIsInstance(llm, OpenAICompatLLM)
        self.assertEqual(llm.base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(llm.model, "llama-3.1-8b-instant")

    def test_missing_base_url_raises(self):
        with self.assertRaises(LLMError):
            OpenAICompatLLM("", "model")

    def test_system_prompt_is_voice_friendly(self):
        self.assertIn("voice", SYSTEM_PROMPT.lower())


class PayloadTests(unittest.TestCase):
    def test_payload_respects_token_cap_and_reasoning_effort(self):
        llm = OpenAICompatLLM(
            "https://api.groq.com/openai/v1",
            "openai/gpt-oss-120b",
            "key",
            max_tokens=512,
            reasoning_effort="low",
        )
        payload = llm.build_payload(
            "hi",
            [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hey"}],
        )
        self.assertEqual(payload["max_tokens"], 512)
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(payload["messages"][-1], {"role": "user", "content": "hi"})
        self.assertEqual(len(payload["messages"]), 4)

    def test_payload_omits_reasoning_effort_when_unset(self):
        llm = OpenAICompatLLM("https://api.groq.com/openai/v1", "openai/gpt-oss-120b")
        self.assertNotIn("reasoning_effort", llm.build_payload("hi"))

    def test_factory_reads_token_timeout_and_reasoning_settings(self):
        llm = build_llm(
            {
                "VOICE_LLM_PROVIDER": "openai_compat",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                "LLM_MODEL": "openai/gpt-oss-120b",
                "LLM_MAX_TOKENS": "640",
                "LLM_TIMEOUT": "12",
                "LLM_REASONING_EFFORT": "Low",
            }
        )
        self.assertEqual(llm.max_tokens, 640)
        self.assertEqual(llm.timeout, 12)
        self.assertEqual(llm.reasoning_effort, "low")

    def test_factory_ignores_junk_limits(self):
        llm = build_llm(
            {
                "VOICE_LLM_PROVIDER": "openai_compat",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                "LLM_MAX_TOKENS": "lots",
                "LLM_TIMEOUT": "-3",
            }
        )
        self.assertEqual(llm.max_tokens, 400)
        self.assertEqual(llm.timeout, 30)


if __name__ == "__main__":
    unittest.main()
