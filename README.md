# Nova - Voice Agent Chat Box

A small voice assistant you can talk to in the browser. You speak, it understands, it answers out loud.

![Nova voice agent chat box](docs/screenshot.png)

Built as a portfolio project: **speech in -> Python API -> language model -> speech out**, with a chat UI that looks and behaves like a real product.

No API key, no paid service and no third-party Python package is needed to run it. It works offline out of the box.

---

## What it does

1. **Speak** (or type) into the chat box.
2. The browser turns your speech into text with the Web Speech API.
3. The text goes to a Python HTTP API (`POST /api/chat`) with the last few turns of the conversation for context.
4. The backend gets a reply from a language model. By default that is a built-in rule-based "offline brain", so the demo always works. Point it at Groq or Ollama and the same code answers with a real LLM.
5. The reply appears in the chat and is read out loud by the browser's speech synthesis.

```
   mic ──► SpeechRecognition (browser) ──► text
                                            │
                                            ▼
                              POST /api/chat  {message, history}
                                            │
                                            ▼
                          app/llm.py  (MockLLM | OpenAI-compatible)
                                            │
                                            ▼
                              reply ──► chat bubble + speechSynthesis
```

---

## Requirements

- **Python 3.9 or newer** (that is all the backend needs - standard library only)
- **Google Chrome or Microsoft Edge** for the microphone. Firefox and Safari do not support the speech recognition API; the app still works there if you type.

---

## Run it

```bash
cd voice-agent-chatbox
python run.py
```

Open **http://127.0.0.1:8000** and tap the mic.

Other options:

```bash
python run.py --port 5000     # different port
python run.py --open          # open the browser automatically
```

On Windows use `python run.py` (or `py run.py`) from the project folder. To stop the server press `Ctrl+C`.

> Use `127.0.0.1` or `localhost`. Chrome only allows microphone access on `https://` or `localhost`, so opening `index.html` directly as a file will not give you the mic.

---

## Using it

| Control | What it does |
| --- | --- |
| Mic button (left) | Start / stop listening. Speak, pause, and the transcript is sent automatically. |
| Text box | Type instead of talking. `Enter` sends. |
| Speaker button (top right) | Mute or unmute the spoken replies. |
| Suggestion chips | Quick prompts to try on first load. |

If the microphone is blocked, click the mic icon in Chrome's address bar, choose **Allow**, and tap the mic button again.

---

## Connect a real language model (optional)

The default brain is rule based. To get real answers, copy `.env.example` to `.env` and fill in one option. No code changes.

**Option A - Groq (free tier, very fast, needs internet)**

1. Create a free key at https://console.groq.com/keys
2. In `.env`:

```env
VOICE_LLM_PROVIDER=openai_compat
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=llama-3.1-8b-instant
LLM_API_KEY=your_key_here
```

**Option B - Ollama (free, runs on your own laptop, works offline)**

1. Install from https://ollama.com and run `ollama pull llama3.2`
2. In `.env`:

```env
VOICE_LLM_PROVIDER=openai_compat
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.2
LLM_API_KEY=ollama
```

Restart `python run.py`. The badge in the header shows which brain is active (`offline brain` or the model name). If the provider is unreachable the server falls back to the offline brain instead of crashing, and the reply still comes back.

Because the backend speaks the OpenAI `/chat/completions` format, the same code also works with OpenRouter, Together, LM Studio or any other compatible endpoint - only the three values in `.env` change.

---

## Project structure

```
voice-agent-chatbox/
├── run.py                 # entry point: args, .env, start server
├── app/
│   ├── llm.py             # MockLLM + OpenAI-compatible provider + factory
│   └── server.py          # stdlib HTTP server, routes, validation
├── static/
│   ├── index.html         # chat UI
│   ├── styles.css         # dark theme, mic states, responsive
│   └── app.js             # speech in, fetch to API, speech out
├── tests/
│   ├── test_llm.py        # provider and factory tests
│   └── test_server.py     # end-to-end tests against a live server
├── docs/
│   └── screenshot.png
├── .env.example
└── README.md
```

### API

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/api/health` | - | `{"status":"ok","provider":"mock","model":"rule-based"}` |
| POST | `/api/chat` | `{"message":"hi","history":[{"role":"user","content":"..."}]}` | `{"reply":"...","provider":"mock","latency_ms":1}` |

---

## Tests

```bash
python -m unittest discover -s tests -v
```

19 tests: reply generation, provider selection, the HTTP routes, input validation (empty message, bad JSON, oversized body), path-traversal protection and the 404 path. They run against a real server on a random port, so no mocking of the HTTP layer.

---

## How it is built

- **Two speech APIs, one pipeline.** `SpeechRecognition` for speech-to-text and `speechSynthesis` for text-to-speech, both built into the browser. Interim transcripts are shown live while you talk; only the final transcript is sent.
- **Provider abstraction.** `app/llm.py` defines one interface with two implementations: a deterministic rule-based fallback and an OpenAI-compatible client. `build_llm()` chooses from environment variables, so the app never depends on a paid key to demo.
- **Graceful degradation.** No mic support, blocked permission, no network, provider down, empty model reply - each case has a specific message in the UI and the conversation keeps working by typing.
- **Zero dependencies on purpose.** The server is `http.server` with a small router; the LLM call is `urllib`. Nothing to install, so it runs on any machine with Python.
- **Safety and hygiene.** Request bodies capped at 64 KB, messages at 2000 characters, history trimmed to 20 turns, static file paths normalised and checked so `../` cannot escape the `static/` folder, and replies rendered with `textContent` so model output cannot inject HTML.

### Things to try next

- Stream the reply token by token instead of waiting for the full answer.
- Add a wake word ("Hey Nova") with continuous recognition.
- Swap browser speech-to-text for Whisper and text-to-speech for Piper to work in any browser.
- Store conversations in SQLite and add a sidebar of past chats.

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Microphone is blocked" | Allow the microphone for `127.0.0.1` in Chrome's address-bar permissions, then tap the mic again. |
| Mic button greyed out | You are in Firefox/Safari or on a non-localhost `http://` address. Use Chrome/Edge at `127.0.0.1`, or type. |
| "Chrome's speech recognition needs an internet connection" | Speech recognition is a cloud service in Chrome. Connect, or type instead. |
| `Address already in use` | Another process holds port 8000: `python run.py --port 8001`. |
| Header says "offline brain" but I set a key | `.env` is not being read: check the file is next to `run.py`, and that `LLM_BASE_URL` is filled in. |
| No sound | Unmute the speaker button in the header, and check the system volume. Chrome also needs a user click before it will speak - the first reply comes after your click, so it works. |
