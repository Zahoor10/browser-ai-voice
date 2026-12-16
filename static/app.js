/* Browser AI Voice (front end)
 * Speech in  : Web Speech API (SpeechRecognition)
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
  var recognition = null;
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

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

  /* ---------------- speech in ---------------- */
  function setListening(value) {
    listening = value;
    micBtn.setAttribute("aria-pressed", value ? "true" : "false");
    micBtn.title = value ? "Stop listening" : "Speak (Chrome or Edge)";
  }

  function startListening() {
    if (!Recognition || busy) return;
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    hideBanner();

    recognition = recognition || new Recognition();
    recognition.lang = (navigator.language || "en-IN").indexOf("en") === 0 ? navigator.language : "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    var finalText = "";

    recognition.onstart = function () {
      setListening(true);
      input.placeholder = "Listening... speak now";
    };

    recognition.onresult = function (event) {
      var interim = "";
      for (var i = event.resultIndex; i < event.results.length; i++) {
        var chunk = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalText += chunk;
        else interim += chunk;
      }
      input.value = (finalText + interim).trim();
      if (finalText) input.value = finalText.trim();
    };

    recognition.onerror = function (event) {
      setListening(false);
      input.placeholder = "Type a message, or tap the mic";
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        showBanner("Microphone is blocked. Click the mic/lock icon in the address bar, allow the microphone, then try again.");
      } else if (event.error === "no-speech") {
        showBanner("I did not hear anything. Tap the mic and try again.");
      } else if (event.error === "network") {
        showBanner("Chrome's speech recognition needs an internet connection. Check your network, or type instead.");
      } else if (event.error !== "aborted") {
        showBanner("Speech recognition stopped: " + event.error + ". You can type instead.");
      }
    };

    recognition.onend = function () {
      setListening(false);
      input.placeholder = "Type a message, or tap the mic";
      var text = input.value.trim();
      if (text) send(text);
    };

    try {
      recognition.start();
    } catch (error) {
      setListening(false);
      showBanner("Could not start the microphone: " + error.message);
    }
  }

  function stopListening() {
    if (recognition && listening) {
      try { recognition.stop(); } catch (error) { /* already stopped */ }
    }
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

  if (!Recognition) {
    micBtn.disabled = true;
    micBtn.title = "Speech recognition needs Chrome or Edge - type instead";
    showBanner("This browser cannot do speech recognition. Open the page in Chrome or Edge to talk, or just type below.");
  } else if (!window.isSecureContext && location.hostname !== "localhost" && location.hostname !== "127.0.0.1") {
    micBtn.disabled = true;
    showBanner("The microphone needs https:// or localhost. Open http://127.0.0.1:8000 instead.");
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
