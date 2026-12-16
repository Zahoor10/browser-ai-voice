# Browser AI Voice

A small voice assistant you can talk to in the browser. You speak, it understands, it answers out loud.

![Browser AI Voice answering two questions, with the model badge in the header](docs/screenshot.png)

Built as a portfolio project: **speech in -> Python API -> language model -> speech out**, with a chat UI that looks and behaves like a real product.

**Live demo: https://browser-ai-voice.vercel.app/** - type a question, or tap the mic and speak (any browser with a microphone; Chrome, Edge, Firefox and Safari all work).

It runs on a Groq API key: the microphone is transcribed by Groq Whisper (`whisper-large-v3-turbo`), the answer comes from `openai/gpt-oss-120b` through one OpenAI-compatible client, and the browser speaks the reply. Set the key and it answers real questions.

With no key, or when the provider fails, it degrades to a small built-in rule-based brain: the page still loads, the chat still replies, and the badge says `offline brain` rather than pretending. That fallback is deliberate - a visitor never hits a dead end, and a broken key never looks like a broken project.

The backend is Python's standard library only: no framework, no third-party package, nothing to install.

---

## What it does

1. **Speak** (or type) into the chat box.
2. The browser records a short clip with `MediaRecorder` and posts it to `POST /api/transcribe`, which transcribes it with Groq Whisper (`whisper-large-v3-turbo`). Typing skips this step and goes straight to the same endpoint as before.
3. The text goes to a Python HTTP API (`POST /api/chat`) with the last few turns of the conversation for context.
4. The backend gets a reply from `openai/gpt-oss-120b` on Groq (or any OpenAI-compatible endpoint). With no key configured it replies from the built-in rule-based brain instead, and the header says so.
5. The reply appears in the chat and is read out loud by the browser's speech synthesis.

```
   mic ──► MediaRecorder (browser) ──► POST /api/transcribe ──► text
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
- **A browser with `MediaRecorder`** for the microphone (Chrome, Edge, Firefox and Safari all have it). Typing works everywhere, and speech to text needs a Groq key configured - see below.

---

## Run it

```bash
cd browser-ai-voice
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
| Mic button (left) | Start / stop recording. Speak, tap again, and the transcript is sent. Recordings stop on their own at 60 seconds. |
| Text box | Type instead of talking. `Enter` sends. |
| Speaker button (top right) | Mute or unmute the spoken replies. |
| Suggestion chips | Quick prompts to try on first load. |

If the microphone is blocked, click the mic icon in Chrome's address bar, choose **Allow**, and tap the mic button again.

---

## Configure the model (needed for real answers)

Out of the box the app answers from the rule-based brain only, because a real model needs a key. To get real answers, copy `.env.example` to `.env` and fill in one option - the deployed demo uses Groq with `openai/gpt-oss-120b`. No code changes: the backend speaks the OpenAI `/chat/completions` format, so Groq, Gemini, OpenRouter, Together, LM Studio and Ollama all work, and only the values change.

**Option A - Google Gemini (free tier, OpenAI-compatible endpoint)**

1. Create a free key at https://aistudio.google.com/apikey
2. In `.env`:

```env
VOICE_LLM_PROVIDER=openai_compat
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-3.5-flash-lite
LLM_API_KEY=your_key_here
```

**Option B - Groq (free tier, very fast, needs internet)**

1. Create a free key at https://console.groq.com/keys
2. In `.env`:

```env
VOICE_LLM_PROVIDER=openai_compat
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-20b
LLM_API_KEY=your_key_here
```

> Groq retired `llama-3.1-8b-instant` for free and developer tiers on 16 August 2026. If you copied an older version of this file, use `openai/gpt-oss-20b` instead.

**Option C - Ollama (free, runs on your own laptop, works offline)**

1. Install from https://ollama.com and run `ollama pull llama3.2`
2. In `.env`:

```env
VOICE_LLM_PROVIDER=openai_compat
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.2
LLM_API_KEY=ollama
```

Restart `python run.py`. The badge in the header shows which brain is active (`offline brain` or the model name). If the provider is unreachable the server falls back to the offline brain instead of crashing, and the reply still comes back.

---

## Deploy it

The repo deploys to Vercel as-is: the static UI is served from `static/`, and `api/chat.py` and `api/health.py` become serverless functions. `app/vercel.py` holds the two handler classes, and they call the same validation and reply helpers as the local server in `app/server.py`, so local and deployed behave the same.

1. Import the repository on Vercel (framework preset: **Other**, no build command).
2. Add environment variables: `VOICE_LLM_PROVIDER=openai_compat`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, and optionally `LLM_MAX_TOKENS` and `LLM_REASONING_EFFORT`.
3. Deploy. The app is live at `https://<project>.vercel.app`.

`render.yaml` is also included for Render: a free Python web service that starts `python run.py --host 0.0.0.0 --port $PORT` with a health check on `/api/health`. A Render free instance sleeps after 15 minutes without traffic and takes about a minute to wake.

Never commit `.env` or an API key; both hosts read the key from their own environment variables.

---

## Project structure

```
browser-ai-voice/
├── run.py                 # entry point: args, .env, start the local server
├── app/
│   ├── llm.py             # MockLLM + OpenAI-compatible provider + factory
│   ├── server.py          # stdlib HTTP server, routes, shared request helpers
│   ├── stt.py             # Groq Whisper transcription, stdlib multipart
│   └── vercel.py          # serverless handler classes for Vercel
├── api/
│   ├── chat.py            # POST /api/chat       (Vercel function)
│   ├── health.py          # GET  /api/health     (Vercel function)
│   └── transcribe.py      # POST /api/transcribe (Vercel function)
├── static/
│   ├── index.html         # chat UI
│   ├── styles.css         # dark theme, mic states, responsive
│   └── app.js             # speech in, fetch to API, speech out
├── tests/
│   ├── test_llm.py        # provider and factory tests
│   ├── test_server.py     # end-to-end tests against a live server
│   ├── test_stt.py        # transcription client, endpoint and caps
│   └── test_vercel.py     # the serverless handlers, over real HTTP
├── docs/
│   └── screenshot.png     # the live app answering real questions
├── og-image.jpg           # 1200x630 social card
├── vercel.json
├── render.yaml
├── .env.example
├── LICENSE
└── README.md
```

### API

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/api/health` | - | `{"status":"ok","provider":"mock","model":"rule-based","stt":{...}}` |
| POST | `/api/transcribe` | raw audio body (`audio/webm`) | `{"text":"...","duration":2.4,"latency_ms":380}` |
| POST | `/api/chat` | `{"message":"hi","history":[{"role":"user","content":"..."}]}` | `{"reply":"...","provider":"mock","latency_ms":1}` |

---

## Tests

```bash
python -m unittest discover -s tests -v
```

45 tests: reply generation, provider selection, the HTTP routes, the Vercel handlers, input validation (empty message, bad JSON, oversized body), path-traversal protection and the 404 path. They run against real servers on random ports, so no mocking of the HTTP layer.

---

## How it is built

- **Recorded audio, transcribed server side.** The mic records with `MediaRecorder` and posts the clip to the API, which forwards it to Groq Whisper as a hand-built multipart request. `speechSynthesis` still speaks the answer back in the browser. The typed path stays first-class, because it always works.
- **Provider abstraction.** `app/llm.py` defines one interface with two implementations: a deterministic rule-based fallback and an OpenAI-compatible client. `build_llm()` chooses from environment variables, so a missing or failing key degrades to the rule-based brain instead of an error. The output cap, timeout and optional `reasoning_effort` are per-provider settings (`LLM_MAX_TOKENS`, `LLM_TIMEOUT`, `LLM_REASONING_EFFORT`) because reasoning models spend part of the cap before they answer.
- **One request path, two hosts.** The validation, history trimming and fallback logic live in `app/server.py` and are called by both the local server and the Vercel functions, so the deployed app cannot drift from the tested one.
- **Graceful degradation.** No mic support, blocked permission, no network, provider down, empty model reply - each case has a specific message in the UI and the conversation keeps working by typing.
- **Zero dependencies on purpose.** The server is `http.server` with a small router; the LLM call is `urllib`. Nothing to install, so it runs on any machine with Python.
- **Safety and hygiene.** Request bodies capped at 64 KB, messages at 2000 characters, history trimmed to 20 turns, static file paths normalised and checked so `../` cannot escape the `static/` folder, and replies rendered with `textContent` so model output cannot inject HTML.

### Things to try next

- Stream the reply token by token instead of waiting for the full answer.
- Add a wake word with continuous recognition.
- Swap browser speech-to-text for Whisper and text-to-speech for Piper to work in any browser.
- Store conversations in SQLite and add a sidebar of past chats.

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Microphone is blocked or unavailable" | Allow the microphone for the site in the browser's address-bar permissions, then tap the mic again. Typing always works. |
| Mic button greyed out | The page is on a plain `http://` address that is not localhost, or the browser has no `MediaRecorder`. Use `127.0.0.1` or the deployed `https://` URL, or type instead. |
| "Transcription failed" or "Speech to text is not configured" | No Groq key is set for the transcription endpoint, or the provider refused the call. Type the question instead; the answer path is the same. |
| `Address already in use` | Another process holds port 8000: `python run.py --port 8001`. |
| Header says "offline brain" but I set a key | `.env` is not being read: check the file is next to `run.py`, that `LLM_BASE_URL` is filled in, and that the model name exists for that provider. On Vercel, check the environment variables are set for the deployment. |
| No sound | Unmute the speaker button in the header, and check the system volume. Chrome also needs a user click before it will speak - the first reply comes after your click, so it works. |

---

MIT licensed. See [LICENSE](LICENSE).
