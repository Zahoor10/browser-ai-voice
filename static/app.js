/* Browser AI Voice (front end)
 * Speech in  : MediaRecorder -> POST /api/transcribe (Groq Whisper)
 * Brain      : POST /api/chat  -> Python backend
 * Speech out : Web Speech API (speechSynthesis)
 */
(function () {
  "use strict";

  var chat = document.getElementById("chat");
  var emptyState = document.getElementById("emptyState");
  var form = document.getElementById("form");
  var input = document.getElementById("textInput");
  var sendBtn = document.getElementById("sendBtn");
  var micBtn = document.getElementById("micBtn");
  var muteBtn = document.getElementById("muteBtn");
  var banner = document.getElementById("banner");
  var badge = document.getElementById("providerBadge");

  var history = [];            // [{role, content}] sent back to the API for context
  var busy = false;
  var muted = false;
  var listening = false;
  var recorder = null;         // MediaRecorder for the current clip
  var chunks = [];             // recorded blobs
  var limitTimer = null;       // auto-stop for a long recording

  /* ---------------- small helpers ---------------- */
  function showBanner(text) {
    banner.textContent = text;
    banner.classList.remove("hidden");
  }

  function hideBanner() {
    banner.classList.add("hidden");
  }

  function scrollToEnd() {
    chat.scrollTop = chat.scrollHeight;
  }

  function addMessage(role, text) {
    if (emptyState && emptyState.parentNode) emptyState.remove();

    var row = document.createElement("div");
    row.className = "msg " + (role === "user" ? "user" : "bot");

    var avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = role === "user" ? "YOU" : "AI";

    var wrap = document.createElement("div");
    var who = document.createElement("div");
    who.className = "who";
    who.textContent = role === "user" ? "You" : "Browser AI Voice";
    var bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;

    wrap.appendChild(who);
    wrap.appendChild(bubble);
    row.appendChild(avatar);
    row.appendChild(wrap);
    chat.appendChild(row);
    scrollToEnd();
    return bubble;
  }

  function addTyping() {
    if (emptyState && emptyState.parentNode) emptyState.remove();
    var row = document.createElement("div");
    row.className = "msg bot";
    row.id = "typingRow";

    var avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = "AI";

    var wrap = document.createElement("div");
    var who = document.createElement("div");
    who.className = "who";
    who.textContent = "Browser AI Voice";
    var bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.innerHTML = '<span class="typing"><span></span><span></span><span></span></span>';

    wrap.appendChild(who);
    wrap.appendChild(bubble);
    row.appendChild(avatar);
    row.appendChild(wrap);
    chat.appendChild(row);
    scrollToEnd();
    return row;
  }

  function removeTyping() {
    var row = document.getElementById("typingRow");
    if (row) row.remove();
  }

  /* ---------------- speech out ---------------- */
  function pickVoice() {
    if (!window.speechSynthesis) return null;
    var voices = window.speechSynthesis.getVoices() || [];
    var wanted = ["en-IN", "en-GB", "en-US", "en-AU"];
    for (var i = 0; i < wanted.length; i++) {
      for (var j = 0; j < voices.length; j++) {
        if (voices[j].lang && voices[j].lang.replace("_", "-").indexOf(wanted[i]) === 0) {
          return voices[j];
        }
      }
    }
    return voices.length ? voices[0] : null;
  }

  function speak(text, bubble) {
    if (muted || !window.speechSynthesis || !text) return;
    window.speechSynthesis.cancel();
    var utterance = new SpeechSynthesisUtterance(text);
    var voice = pickVoice();
    if (voice) utterance.voice = voice;
    utterance.lang = voice && voice.lang ? voice.lang : "en-IN";
    utterance.rate = 1.0;
    utterance.pitch = 1.0;
    utterance.onstart = function () { if (bubble) bubble.classList.add("speaking"); };
    utterance.onend = function () { if (bubble) bubble.classList.remove("speaking"); };
    utterance.onerror = function () { if (bubble) bubble.classList.remove("speaking"); };
    window.speechSynthesis.speak(utterance);
  }

  if (window.speechSynthesis) {
    // Voices load asynchronously in Chrome; this warms the list.
    window.speechSynthesis.onvoiceschanged = function () {};
    pickVoice();
  }

  /* ---------------- chat turn ---------------- */
  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    micBtn.classList.toggle("busy", value);
  }

  function send(text) {
    var message = (text || "").trim();
    if (!message || busy) return;

    hideBanner();
    addMessage("user", message);
    history.push({ role: "user", content: message });
    input.value = "";
    setBusy(true);
    addTyping();

    fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: message, history: history.slice(-6) })
    })
      .then(function (response) {
        if (!response.ok) throw new Error("server returned " + response.status);
        return response.json();
      })
      .then(function (data) {
        removeTyping();
        var bubble = addMessage("bot", data.reply);
        history.push({ role: "assistant", content: data.reply });
        if (data.provider) badge.textContent = label(data.provider);
        speak(data.reply, bubble);
      })
      .catch(function (error) {
        removeTyping();
        var bubble = addMessage("bot", "I could not reach the server. Is python run.py still running?");
        showBanner("Request failed: " + error.message);
        if (bubble) bubble.classList.add("error");
      })
      .then(function () {
        setBusy(false);
        input.focus();
      });
  }

  function label(provider) {
    if (!provider) return "brain: ?";
    if (provider.indexOf("mock") === 0) return "offline brain";
    if (provider.indexOf("rate_limited") === 0) return "rate limited";
    return provider.replace("openai_compat", "LLM");
  }

  /* ---------------- speech in: record a clip, transcribe it server side ---------------- */
  var RECORD_LIMIT_MS = 60000;

  function setListening(value) {
    listening = value;
    micBtn.setAttribute("aria-pressed", value ? "true" : "false");
    micBtn.title = value ? "Stop recording" : "Speak (records a short clip)";
  }

  function pickMimeType() {
    var candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return "";
    for (var i = 0; i < candidates.length; i++) {
      if (MediaRecorder.isTypeSupported(candidates[i])) return candidates[i];
    }
    return "";
  }

  function startListening() {
    if (busy) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      showBanner("This browser cannot record audio. Type your question below instead.");
      return;
    }
    hideBanner();
    if (window.speechSynthesis) window.speechSynthesis.cancel();

    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      chunks = [];
      var mime = pickMimeType();
      recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      recorder.ondataavailable = function (event) {
        if (event.data && event.data.size) chunks.push(event.data);
      };
      recorder.onstop = function () {
        stream.getTracks().forEach(function (track) { track.stop(); });
        uploadClip();
      };
      recorder.start();
      setListening(true);
      input.placeholder = "Listening... tap the mic again to stop";
      limitTimer = window.setTimeout(stopListening, RECORD_LIMIT_MS);
    }).catch(function (error) {
      setListening(false);
      showBanner("Microphone is blocked or unavailable (" + error.name + "). Type your question instead.");
    });
  }

  function stopListening() {
    if (limitTimer) { window.clearTimeout(limitTimer); limitTimer = null; }
    if (recorder && recorder.state === "recording") {
      try { recorder.stop(); } catch (error) { /* already stopped */ }
    }
    setListening(false);
    input.placeholder = "Type a message, or tap the mic";
  }

  function uploadClip() {
    var blob = new Blob(chunks, { type: (recorder && recorder.mimeType) || "audio/webm" });
    chunks = [];
    if (!blob.size) {
      showBanner("I did not hear anything. Tap the mic and try again, or type instead.");
      return;
    }
    setBusy(true);
    showBanner("Transcribing your question...");
    fetch("/api/transcribe", {
      method: "POST",
      headers: { "Content-Type": blob.type || "audio/webm" },
      body: blob
    })
      .then(function (response) {
        return response.json().then(function (data) {
          if (!response.ok) {
            throw new Error(data.message || data.error || ("server returned " + response.status));
          }
          return data;
        });
      })
      .then(function (data) {
        setBusy(false);
        if (!data.text) {
          showBanner(data.message || "I could not make out words in that. Try again, or type instead.");
          return;
        }
        hideBanner();
        send(data.text);
      })
      .catch(function (error) {
        setBusy(false);
        showBanner("Transcription failed: " + error.message + ". You can type instead.");
      });
  }

  /* ---------------- wiring ---------------- */
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    send(input.value);
  });

  micBtn.addEventListener("click", function () {
    if (window.speechSynthesis && window.speechSynthesis.speaking) {
      window.speechSynthesis.cancel();
    }
    if (listening) stopListening();
    else startListening();
  });

  muteBtn.addEventListener("click", function () {
    muted = !muted;
    muteBtn.setAttribute("aria-pressed", muted ? "true" : "false");
    muteBtn.title = muted ? "Unmute spoken replies" : "Mute spoken replies";
    if (muted && window.speechSynthesis) window.speechSynthesis.cancel();
  });

  Array.prototype.forEach.call(document.querySelectorAll(".chip"), function (chip) {
    chip.addEventListener("click", function () {
      send(chip.getAttribute("data-prompt"));
    });
  });

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
    micBtn.disabled = true;
    micBtn.title = "This browser cannot record audio - type instead";
    showBanner("This browser cannot record audio. Type your question below and it works the same way.");
  } else if (!window.isSecureContext) {
    micBtn.disabled = true;
    showBanner("The microphone needs https:// or localhost. Type your question instead.");
  }

  fetch("/api/health")
    .then(function (response) { return response.json(); })
    .then(function (data) {
      badge.textContent = label(data.provider);
      badge.title = "Brain: " + data.provider + (data.model ? " (" + data.model + ")" : "");
    })
    .catch(function () {
      badge.textContent = "brain: offline";
    });

  input.focus();
})();
