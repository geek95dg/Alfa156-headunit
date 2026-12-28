"""Module ``voice_assistant``: "Hej Alfa, włącz grzanie foteli".

    microphone → listener.py → worker.py (wake words, offline commands)
        a command (phrases.py, understand.py) → actions.py → spoken answer
        anything else                         → chat.py: web search, Bielik
                          (with a Gemini key: → gemini.py instead)

The answer is a ``voice.announce`` request of category "assistant"
(src/audio/voice_announce.py speaks it) and a line in the kiosk's bubble
(topic :data:`TOPIC`, components/assistant_bubble.js). While it listens and
thinks, ``audio.voice_listening`` keeps the music low.

The microphone is ignored while BCM itself speaks, and closed completely
during a phone call, without a microphone and with
``voice_assistant.enabled: false``. After an answer that ends with a
question, the driver can reply without "Hej Alfa" (``follow_up``).
"""

from __future__ import annotations

import queue
import re
import threading
import time
from typing import Any, Callable, Optional

from src.assistant.actions import Actions
from src.assistant.chat import Chat, is_question
from src.assistant.gemini import Gemini
from src.assistant.listener import DEFAULT_LIBRARY, DEFAULT_MODEL, Listener
from src.assistant.understand import about_car, decide
from src.audio.announce_api import CANCEL_TOPIC, MAX_TEXT, request_announcement
from src.core.logger import get_logger
from src.core.notifications import clean_text, publish_notification

log = get_logger("assistant")

TOPIC = "voice.assistant"
LISTENING_TOPIC = "audio.voice_listening"
#: Pressed on the bubble (web_viewer POST /api/assistant/stop).
STOP_TOPIC = "voice.assistant_stop"
STATES = ("idle", "listening", "thinking", "answer")
NOT_UNDERSTOOD = "Nie zrozumiałem."
_CALL_IDLE = ("", "idle", "ended", "disconnected", "none")
MAX_CHUNKS = 3
#: The answer has to start (cloud voice: up to 8 s) and to end within these.
SPEECH_START_S = 12.0
SPEECH_END_S = 40.0
#: The bubble stays this long after the answer.
SHOW_S = 6.0


def split_speech(text: str) -> list[str]:
    """An answer in pieces an announcement can carry, cut between sentences."""
    chunks: list[str] = []
    for sentence in re.split(r"(?<=[.!?…])\s+", text.strip()):
        if chunks and len(chunks[-1]) + 1 + len(sentence) <= MAX_TEXT:
            chunks[-1] += " " + sentence
        elif sentence:
            chunks.append(clean_text(sentence, MAX_TEXT))
    return chunks[:MAX_CHUNKS]


class VoiceAssistant:
    """``listener`` / ``actions`` / ``chat`` / ``gemini`` / ``clock`` = test seams."""

    def __init__(self, config: Any, event_bus: Any, *, listener: Any = None,
                 actions: Any = None, chat: Any = None, gemini: Any = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._bus = event_bus
        self._clock = clock
        self.actions = actions or Actions(config, event_bus)
        self.chat = chat or Chat(config)
        self.gemini = gemini or Gemini(config, self.actions.run)
        self._events: queue.Queue = queue.Queue()

        def path(name: str, default: str) -> str:
            value = config.get(f"voice_assistant.{name}", default)
            return value if isinstance(value, str) and value.startswith("/") else default
        self.listener = listener or Listener(
            self._events.put, library=path("library", DEFAULT_LIBRARY),
            model=path("model", DEFAULT_MODEL))
        self._stopping = False
        self._call = False
        self._call_bus = False
        self._problem_told = False
        self._speaking = False          # BCM's voice, any announcement
        # An answer being read: pieces left, and when to stop waiting for it.
        self._stopped = False           # "stop" pressed while an answer was made
        self._pieces = 0
        self._deadline: Optional[float] = None
        self._ask_back = False
        self._hide_at: Optional[float] = None
        self._state = "idle"
        self._subs = [("bt.call_state", self._on_call_state), ("audio.phone_call", self._on_phone_call),
                      ("audio.voice_announcement", self._on_voice),
                      (STOP_TOPIC, self._on_stop), ("power.shutting_down", self._on_shutdown)]

    # ── lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> None:
        for topic, callback in self._subs:
            self._bus.subscribe(topic, callback)
        call = self._bus.get_last("bt.call_state")
        if call is not None:
            self._on_call_state("bt.call_state", *call)
        threading.Thread(target=self._loop, daemon=True, name="voice-assistant").start()
        log.info("Voice assistant started (questions: %s)",
                 self.gemini.model if self.gemini.ready else "web search and Bielik")

    def stop(self) -> None:
        self._stopping = True
        for topic, callback in self._subs:
            self._bus.unsubscribe(topic, callback)
        self.listener.stop()
        self._events.put({"t": "stop"})

    # Bus callbacks only pass the news on: one thread owns the state.
    def _on_shutdown(self, topic: str, value: Any, ts: float = 0) -> None:
        if value:
            self.stop()

    def _on_call_state(self, topic: str, value: Any, ts: float = 0) -> None:
        state = value.get("state") if isinstance(value, dict) else value
        self._call = isinstance(state, str) and state.strip().lower() not in _CALL_IDLE
        self._events.put({"t": "check"})

    def _on_phone_call(self, topic: str, value: Any, ts: float = 0) -> None:
        self._call_bus = bool(value)
        self._events.put({"t": "check"})

    def _on_stop(self, topic: str, value: Any, ts: float = 0) -> None:
        """The stop button on the bubble. The voice goes silent at once; an
        answer still being looked up is thrown away when it comes."""
        self._stopped = True
        self._bus.publish(CANCEL_TOPIC, "assistant")
        if self._state == "thinking":
            self._show("idle")          # the state's thread is waiting for the answer
        self._events.put({"t": "stop_answer"})

    def _on_voice(self, topic: str, value: Any, ts: float = 0) -> None:
        self._events.put({"t": "voice", "on": bool(value)})

    def _loop(self) -> None:
        while not self._stopping:
            try:
                event = self._events.get(timeout=0.5)
            except queue.Empty:
                event = {"t": "check"}
            try:
                self.handle(event)
            except Exception:
                log.exception("Voice assistant failed")
                self._finish()

    # ── events ────────────────────────────────────────────────────────────

    def handle(self, event: dict) -> None:
        kind = event.get("t")
        if kind == "check":
            self._check()
        elif kind == "voice":
            self._voice(event["on"])
        elif kind == "stop_answer":
            if self._state != "idle":
                self._pieces = 0
                self._finish()
        elif not self._allowed():
            return                      # what was said before the call began
        elif kind in ("wake", "listening"):
            self._show("listening")
        elif kind == "cancel":
            if self._state == "listening":
                self._finish()
        elif kind == "ready":
            log.info("Speech recognition ready")
            if self._speaking:
                self.listener.send("M")
        elif kind == "final":
            self._sentence(event)

    def _allowed(self) -> bool:
        if self._stopping or self._call or self._call_bus \
                or self._config.get("voice_assistant.enabled", True) is False:
            return False
        mic = self._bus.get_last("audio.mic_state")
        return not (mic and isinstance(mic[0], dict) and mic[0].get("state") == "none")

    def _check(self) -> None:
        """Twice a second: run the recognizer or not, and the timeouts."""
        if not self._allowed():
            if self.listener.running:
                log.info("Voice assistant: microphone closed")
                self.listener.stop()
            if self._state != "idle":
                self._idle()
            return
        if not self.listener.running:
            problem = self.listener.problem()
            if not problem:
                self.listener.start()
            elif not self._problem_told:
                self._problem_told = True
                log.error("Voice assistant cannot listen: %s", problem)
                publish_notification(
                    self._bus, "„Hej Alfa” nie działa",
                    "Brak rozpoznawania mowy — uruchom config/scripts/install-vosk.sh"
                    if problem == "no_engine" else "Brak programu pw-record (PipeWire)",
                    icon="mic_off", key="voice_assistant", ttl=20)
        now = self._clock()
        if self._deadline is not None and now >= self._deadline:
            self._spoken()              # no voice module, reversing, no engine
        if self._hide_at is not None and now >= self._hide_at and self._state == "answer":
            self._show("idle")

    def _sentence(self, event: dict) -> None:
        self._stopped = False
        self._show("thinking")
        wav, text = event.get("wav"), event.get("text")
        command = decide(event.get("words"), text)
        if command is not None:
            log.info("Voice command: %s %s", *command)
            answer = "" if command[0] == "nothing" else self.actions.run(*command)
        elif event.get("sure") is not True and not is_question(text):
            # "Hej, Ala, chodź": somebody talked, and not to the car.
            log.info("Voice assistant: probably not meant for it")
            answer = ""
        elif self.gemini.ready and isinstance(wav, str):
            city = self._bus.get_last("weather.city")
            answer = self.gemini.ask(wav, city[0] if city and isinstance(city[0], str) else "")
        else:
            answer = self.chat.ask(text, self.actions.facts() if about_car(text) else "") or NOT_UNDERSTOOD
        if self._stopped:
            self._finish()
        elif self._allowed():
            self._answer(answer)

    # ── the answer ────────────────────────────────────────────────────────

    def _answer(self, text: str) -> None:
        if not text:                    # done, and the driver sees or hears it
            self._finish()
            return
        self._show("answer", text)
        self._ask_back = text.rstrip().endswith("?") \
            and self._config.get("voice_assistant.follow_up", True) is not False
        voice = self._bus.get_last("voice.status")
        if not (voice and isinstance(voice[0], dict) and voice[0].get("enabled")):
            self._spoken()              # nobody will read it: the bubble is the answer
            return
        chunks = split_speech(text)
        for chunk in chunks:
            request_announcement(self._bus, "assistant", chunk, priority="high", ttl_s=30)
        self._pieces = len(chunks)
        self._deadline = self._clock() + SPEECH_START_S

    def _voice(self, on: bool) -> None:
        """BCM starts or stops speaking (an answer or a warning)."""
        self._speaking = on
        if on:
            if self._state == "listening":
                self._show("idle")      # a warning cut in; the question is lost
            self.listener.send("M")
            if self._deadline is not None:
                self._deadline = self._clock() + SPEECH_END_S
        elif self._deadline is not None:
            self._pieces -= 1
            self._deadline = self._clock() + SPEECH_START_S
            if self._pieces <= 0:
                self._spoken()
        elif self._state != "thinking":
            self.listener.send("U")

    def _spoken(self) -> None:
        self._deadline = None
        if self._ask_back:
            self._ask_back = False
            self._show("listening", keep_text=True)
            self.listener.send("L")
        else:
            self._hide_at = self._clock() + SHOW_S
            self.listener.send("U")

    def _finish(self) -> None:
        self._idle()
        self.listener.send("U")

    def _idle(self) -> None:
        self._deadline = None
        self._ask_back = False
        self._show("idle")

    def _show(self, state: str, text: str = "", keep_text: bool = False) -> None:
        """Publish the bubble's state and keep the music low meanwhile."""
        if keep_text:
            last = self._bus.get_last(TOPIC)
            text = last[0].get("text", "") if last else ""
        low = state in ("listening", "thinking")
        if low != (self._state in ("listening", "thinking")):
            self._bus.publish(LISTENING_TOPIC, low)
        self._state = state
        self._hide_at = None
        self._bus.publish(TOPIC, {"state": state, "text": text})


def start_voice_assistant(config: Any = None, event_bus: Any = None, hal: Any = None,
                          **_kwargs: Any) -> VoiceAssistant:
    """Entry point of the module registry (modules_catalog ``voice_assistant``)."""
    module = VoiceAssistant(config, event_bus)
    module.start()
    return module
