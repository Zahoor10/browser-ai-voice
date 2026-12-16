"""Reply generation.

Two providers, same interface:

* ``MockLLM``          - rule based fallback: no API key, no internet. Used
                         when no provider is configured or the provider fails.
* ``OpenAICompatLLM``  - any OpenAI-compatible endpoint (Groq, OpenRouter,
                         Together, Ollama, LM Studio) using only stdlib urllib.

Pick one with environment variables (see README):

    VOICE_LLM_PROVIDER = mock | openai_compat
    LLM_BASE_URL       = https://api.groq.com/openai/v1
    LLM_MODEL          = openai/gpt-oss-20b
    LLM_API_KEY        = <your key>          # not needed for Ollama
    LLM_MAX_TOKENS     = 400                 # output cap, reasoning tokens included
    LLM_TIMEOUT        = 30                  # seconds
    LLM_REASONING_EFFORT = low               # optional, for reasoning models
"""

from __future__ import annotations

import json
import os
import random
import re
import urllib.error
import urllib.request

USER_AGENT = "BrowserAIVoice/1.1 (+https://github.com/Zahoor10/browser-ai-voice)"

SYSTEM_PROMPT = (
    "You are Browser AI Voice, a friendly voice assistant inside a small demo chat box. "
    "Answers are spoken out loud, so keep replies under 60 words, use plain "
    "sentences, and avoid markdown, lists and emoji."
)


class LLMError(RuntimeError):
    """Raised when a remote provider fails."""


class LLMRateLimited(LLMError):
    """Raised when the provider answers 429: busy, not broken."""


# --------------------------------------------------------------------------
# Rule based fallback
# --------------------------------------------------------------------------
class MockLLM:
    """Deterministic, key-free replies. Good enough to demo and to unit test."""

    name = "mock"
    model = "rule-based"

    RULES = [
        (r"\b(hi|hello|hey|hai|vanakkam)\b",
         ["Hi! I am Browser AI Voice, your voice assistant. Ask me anything, or tap the mic and just talk.",
          "Hello! I am listening. Try asking what I can do."]),
        (r"\b(who are you|your name|what are you)\b",
         ["I am Browser AI Voice, a small voice agent built with Python, a chat UI and browser speech APIs.",
          "I am Browser AI Voice - speech in, text out of a language model, speech back to you."]),
        (r"\b(what can you do|help|features|capab\w*)\b",
         ["I turn your speech into text, send it to a language model, and read the answer back. "
          "Tap the mic to talk, type if you prefer, and use the speaker button to mute me."]),
        (r"\b(how are you|how's it going)\b",
         ["Running well, thank you. What would you like to talk about?"]),
        (r"\b(thanks|thank you|thx)\b",
         ["You are welcome.", "Anytime."]),
        (r"\b(bye|goodbye|see you|exit|quit)\b",
         ["Goodbye! Refresh the page whenever you want to talk again."]),
        (r"\b(weather|temperature|rain)\b",
         ["I do not have a weather feed in this demo. Connect a weather API and I can answer that properly."]),
        (r"\b(time|date|day|today)\b", ["__CLOCK__"]),
        (r"\b(joke|funny)\b",
         ["Why did the neural network go to therapy? Too many hidden layers."]),
        (r"\b(project|resume|cv|interview)\b",
         ["This project is a good interview story: speech recognition in the browser, a Python API, "
          "a pluggable language model layer, and speech synthesis on the way back."]),
        (r"\b(what is|what's|define|explain|difference between)\b", ["__EXPLAIN__"]),
    ]

    def __init__(self, clock=None):
        self._clock = clock

    def _now_text(self) -> str:
        import datetime as _dt

        now = self._clock() if self._clock else _dt.datetime.now()
        return now.strftime("It is %I:%M %p on %A, %d %B %Y.")

    def reply(self, message: str, history=None) -> str:
        text = (message or "").strip()
        if not text:
            return "I did not catch that. Try again, or type your question."
        low = text.lower()
        for pattern, answers in self.RULES:
            if re.search(pattern, low):
                answer = random.choice(answers)
                if answer == "__CLOCK__":
                    return self._now_text()
                if answer == "__EXPLAIN__":
                    return self._explain(text)
                return answer
        return (
            "I am running on the built-in offline brain, so my answers are simple. "
            "You asked about \"%s\". Connect a language model (see the README) and I will answer properly."
            % _shorten(text, 60)
        )

    @staticmethod
    def _explain(text: str) -> str:
        topic = re.sub(r"^(what is|what's|define|explain|difference between)\s+", "", text.strip(), flags=re.I)
        topic = topic.strip(" ?.!")
        return (
            "On the offline brain I can only give a placeholder for \"%s\". "
            "With a language model connected I would answer it properly." % _shorten(topic, 50)
        )


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


# --------------------------------------------------------------------------
# OpenAI-compatible provider
# --------------------------------------------------------------------------
class OpenAICompatLLM:
    """Works with Groq, OpenRouter, Together, Ollama, LM Studio, vLLM..."""

    name = "openai_compat"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: int = 30,
        max_tokens: int = 400,
        reasoning_effort: str = "",
    ):
        if not base_url:
            raise LLMError("LLM_BASE_URL is not set")
        self.base_url = base_url.rstrip("/")
        self.model = model or "openai/gpt-oss-20b"
        self.api_key = api_key
        self.timeout = timeout
        # Reasoning models (gpt-oss, Gemini thinking modes) spend part of this
        # cap before they emit any text, so it is configurable per provider.
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort

    def build_payload(self, message: str, history=None) -> dict:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        for turn in (history or [])[-8:]:
            role = turn.get("role")
            content = (turn.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:2000]})
        messages.append({"role": "user", "content": message})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.6,
            "max_tokens": self.max_tokens,
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        return payload

    def reply(self, message: str, history=None) -> str:
        payload = json.dumps(self.build_payload(message, history)).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Some providers sit behind a bot filter that rejects the default
            # "Python-urllib/3.x" signature with HTTP 403 / error 1010, so the
            # request identifies itself like any other API client.
            "User-Agent": USER_AGENT,
        }
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key

        request = urllib.request.Request(
            self.base_url + "/chat/completions", data=payload, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if exc.code == 429:
                raise LLMRateLimited("HTTP 429 from provider: %s" % detail) from exc
            raise LLMError("HTTP %s from provider: %s" % (exc.code, detail)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError("Could not reach the model endpoint: %s" % exc) from exc
        except ValueError as exc:
            raise LLMError("Provider returned invalid JSON") from exc

        try:
            choice = body["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("Unexpected provider response shape") from exc
        finish_reason = choice.get("finish_reason")
        content = (content or "").strip()
        if not content:
            if finish_reason == "length":
                raise LLMError(
                    "provider used all %d tokens before answering - raise LLM_MAX_TOKENS"
                    % self.max_tokens
                )
            raise LLMError("Provider returned an empty reply")
        return content


# --------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------
def _int_env(env, key: str, default: int) -> int:
    """Read a positive integer from the environment, ignoring junk."""
    try:
        value = int(str(env.get(key) or "").strip())
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def build_llm(env=None):
    """Return the configured provider. Falls back to MockLLM with a note."""
    env = os.environ if env is None else env
    provider = (env.get("VOICE_LLM_PROVIDER") or "mock").strip().lower()

    if provider in ("openai_compat", "openai", "groq", "ollama"):
        base_url = (env.get("LLM_BASE_URL") or "").strip()
        model = (env.get("LLM_MODEL") or "").strip()
        api_key = (env.get("LLM_API_KEY") or "").strip()
        max_tokens = _int_env(env, "LLM_MAX_TOKENS", 400)
        timeout = _int_env(env, "LLM_TIMEOUT", 30)
        reasoning_effort = (env.get("LLM_REASONING_EFFORT") or "").strip().lower()
        if base_url:
            return OpenAICompatLLM(
                base_url,
                model,
                api_key,
                timeout=timeout,
                max_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
            )
        print("[warn] VOICE_LLM_PROVIDER=%s but LLM_BASE_URL is empty - using the offline brain." % provider, flush=True)
    return MockLLM()


def load_dotenv(path: str = ".env") -> None:
    """Tiny .env loader so the project needs no python-dotenv dependency."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
