#!/usr/bin/env python3
"""Speech recognizer child of the voice assistant (started by listener.py).

A process of its own because libvosk is native code that runs all the time:
a crash there must not take BCM down, and decoding must not compete with the
dashboard for the interpreter. It imports nothing from BCM.

stdin   raw microphone audio, 16 kHz mono s16le
stdout  one JSON object per line:
          {"t": "ready"}      model loaded
          {"t": "wake"}       "Hej Alfa" heard, the command follows
          {"t": "listening"}  only "Hej Alfa" was said: waiting for the command
          {"t": "final", "words": [{"w", "c", "s"}], "text": str,
           "sure": bool, "wav": base64}
                              words: heard as commands (with certainty and
                              start time), text: the same sentence written
                              down with the whole dictionary; sure: that
                              one heard "Alfa" as well
          {"t": "cancel"}     false alarm, or nobody said anything
fd argv[4]  control bytes: L = listen now without "Hej Alfa" (follow-up
        question), M = ignore the microphone, U = listen for the wake words

PRIVACY: audio leaves this process ONLY in ``final``, i.e. what was said
after a confirmed "Hej Alfa" (or in a follow-up window). Nothing is written
to disk.

Two recognizers: a tiny one knows only the wake words and runs always; the
one with all the commands is created when the first reports "Hej Alfa", gets
the same audio again and has to hear the wake words too. Next to it runs a
third one without a phrase list, which writes free sentences down.
"""

import base64
import ctypes
import io
import json
import os
import sys
import wave

RATE = 16000
BYTES_PER_S = RATE * 2
CHUNK = BYTES_PER_S // 10               # 100 ms
WAKE = "hej alfa"
#: Audio before the detection handed to the second recognizer.
PREROLL_BYTES = int(2.5 * BYTES_PER_S)
MAX_COMMAND_S = 12.0
LISTEN_S = 7.0
STALL_S = 1.2
WAKE_CONFIDENCE = 0.6


class Vosk:
    """The few libvosk calls we need, through ctypes. The ``vosk`` Python
    package is not used: importing it pulls in requests, tqdm and srt."""

    def __init__(self, library: str, model: str) -> None:
        lib = ctypes.CDLL(library)
        ptr, text = ctypes.c_void_p, ctypes.c_char_p
        for name, res, args in (
                ("vosk_set_log_level", None, [ctypes.c_int]),
                ("vosk_model_new", ptr, [text]),
                ("vosk_recognizer_new", ptr, [ptr, ctypes.c_float]),
                ("vosk_recognizer_new_grm", ptr, [ptr, ctypes.c_float, text]),
                ("vosk_recognizer_set_words", None, [ptr, ctypes.c_int]),
                ("vosk_recognizer_accept_waveform", ctypes.c_int, [ptr, text, ctypes.c_int]),
                ("vosk_recognizer_result", text, [ptr]),
                ("vosk_recognizer_partial_result", text, [ptr]),
                ("vosk_recognizer_final_result", text, [ptr]),
                ("vosk_recognizer_free", None, [ptr])):
            func = getattr(lib, name)
            func.restype, func.argtypes = res, args
        lib.vosk_set_log_level(-1)
        self.lib = lib
        self.model = lib.vosk_model_new(model.encode())
        if not self.model:
            raise RuntimeError("the speech model cannot be loaded: " + model)

    def recognizer(self, phrases) -> "Recognizer":
        """``phrases`` None = the whole dictionary."""
        return Recognizer(self, phrases)


class Recognizer:
    def __init__(self, vosk: Vosk, phrases) -> None:
        self._lib = vosk.lib
        self._rec = self._lib.vosk_recognizer_new(vosk.model, float(RATE)) if phrases is None \
            else self._lib.vosk_recognizer_new_grm(
                vosk.model, float(RATE), json.dumps(phrases, ensure_ascii=False).encode())
        if not self._rec:
            raise RuntimeError("the recognizer cannot be created")
        self._lib.vosk_recognizer_set_words(self._rec, 1)

    def accept(self, pcm: bytes) -> bool:
        """True = the end of a sentence; read it with :meth:`result`."""
        return self._lib.vosk_recognizer_accept_waveform(self._rec, pcm, len(pcm)) == 1

    def partial(self) -> str:
        return json.loads(self._lib.vosk_recognizer_partial_result(self._rec)).get("partial", "")

    def result(self) -> list:
        return self._words(self._lib.vosk_recognizer_result(self._rec))

    def final(self) -> list:
        return self._words(self._lib.vosk_recognizer_final_result(self._rec))

    @staticmethod
    def _words(raw: bytes) -> list:
        return [{"w": r["word"], "c": round(r.get("conf", 0.0), 3),
                 "s": r.get("start", 0.0)}
                for r in json.loads(raw).get("result", [])]

    def close(self) -> None:
        if self._rec:
            self._lib.vosk_recognizer_free(self._rec)
            self._rec = None


def wav_base64(pcm: bytes) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class Engine:
    """The state machine; time is counted in audio, so tests need no clock.

    ``new_recognizer(phrases)`` → an object with accept / partial / result /
    final / close. ``emit(dict)`` sends one message to BCM.
    """

    def __init__(self, new_recognizer, phrases: list, emit) -> None:
        self._new = new_recognizer
        self._phrases = phrases
        self._emit = emit
        self._wake = new_recognizer([WAKE, "[unk]"])
        self._command = None
        self._free = None               # writes the same sentence down
        self._command_words = []
        self._free_words = []
        self._partial = ""              # what _free has so far, and since when
        self._changed = 0
        self._told_wake = False         # "wake" was sent for this command
        self._sure = False              # both recognizers heard "alfa"
        self._need_wake = True          # the command must start with "hej alfa"
        self._pcm = bytearray()
        self._heard = 0                 # bytes since the command state began
        self._muted = False

    def control(self, byte: str) -> None:
        if byte == "L":
            self._muted = False
            self._sure = True
            self._begin(need_wake=False)
        elif byte in "MU":
            self._muted = byte == "M"
            self._idle()

    def _close_command(self) -> None:
        for recognizer in (self._command, self._free):
            if recognizer is not None:
                recognizer.close()
        self._command = self._free = None
        self._command_words = []
        self._free_words = []

    def _idle(self) -> None:
        self._close_command()
        # A fresh recognizer: no words from before a mute or a command.
        self._wake.close()
        self._wake = self._new([WAKE, "[unk]"])
        self._pcm.clear()

    def _begin(self, need_wake: bool) -> None:
        self._close_command()
        self._command = self._new(self._phrases)
        self._free = self._new(None)
        self._need_wake = need_wake
        self._told_wake = False
        self._heard = self._changed = 0
        self._partial = ""
        if not need_wake:
            self._pcm.clear()

    def feed(self, pcm: bytes) -> None:
        if self._muted:
            return
        self._pcm += pcm
        if self._command is not None:
            self._feed_command(pcm)
            return
        del self._pcm[:-PREROLL_BYTES]
        ended = self._wake.accept(pcm)
        text = " ".join(w["w"] for w in self._wake.result()) if ended else self._wake.partial()
        if WAKE in text:
            self._begin(need_wake=True)
            self._feed_command(bytes(self._pcm))

    def _feed_command(self, pcm: bytes) -> None:
        self._heard += len(pcm)
        # The free recognizer decides when the sentence ends: to the one with
        # the phrases, words it does not know are as good as silence, and it
        # would cut "zaplanuj trasę do Gdańska" down to "anuluj trasę".
        if self._command.accept(pcm):
            self._command_words += self._command.result()
        ended = self._free.accept(pcm)
        if ended:
            self._free_words += self._free.result()
            partial = ""
        else:
            partial = self._free.partial()
        # Music under the voice hides the silence: no new word is an end too.
        if partial != self._partial:
            self._partial, self._changed = partial, self._heard
        ended = ended or (partial and self._heard - self._changed >= STALL_S * BYTES_PER_S)
        limit = MAX_COMMAND_S if self._need_wake or partial else LISTEN_S
        if ended or self._heard >= limit * BYTES_PER_S:
            self._finish(timed_out=not ended)
        elif self._need_wake and not self._told_wake and WAKE in self._command.partial():
            self._told_wake = True
            self._emit({"t": "wake"})

    def _finish(self, timed_out: bool = False) -> None:
        self._command_words += self._command.final()
        self._free_words += self._free.final()
        words, since = self._command_words, 0.0
        if self._need_wake:
            start = next((i for i in range(len(words) - 1)
                          if f"{words[i]['w']} {words[i + 1]['w']}" == WAKE), None)
            if start is None or min(w["c"] for w in words[start:start + 2]) < WAKE_CONFIDENCE:
                self._emit({"t": "cancel"})
                self._idle()
                return
            # Half of "alfa": the two recognizers may cut it differently.
            since = words[start + 1]["s"] + 0.15
            self._sure = any(w["w"].startswith("alf") and w["s"] <= since for w in self._free_words)
            words = words[start + 2:]
        text = " ".join(w["w"] for w in self._free_words if w["s"] >= since)
        if not words and not text:
            if self._need_wake:
                # Pressed on by a pause: the driver sees the bubble and
                # speaks on purpose.
                self._sure = True
                self._emit({"t": "listening"})
                self._begin(need_wake=False)
            elif timed_out:
                self._emit({"t": "cancel"})
                self._idle()
            return                      # a pause before the question: go on
        self._emit({"t": "final", "words": words, "text": text, "sure": self._sure,
                    "wav": wav_base64(bytes(self._pcm))})
        # BCM answers now; it says U or L when it is done.
        self._idle()
        self._muted = True


def main() -> int:
    library, model, grammar_path, control_fd = sys.argv[1:5]
    fd = int(control_fd)
    os.set_blocking(fd, False)
    # Below the audio path: recognition may lag, the music may not.
    os.nice(10)
    with open(grammar_path, encoding="utf-8") as fh:
        phrases = json.load(fh)

    def emit(message: dict) -> None:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    engine = Engine(Vosk(library, model).recognizer, phrases, emit)
    emit({"t": "ready"})
    while True:
        pcm = sys.stdin.buffer.read(CHUNK)
        if len(pcm) < CHUNK:
            return 0                    # the recorder ended
        try:
            for byte in os.read(fd, 64).decode("ascii", "replace"):
                engine.control(byte)
        except BlockingIOError:
            pass
        engine.feed(pcm)


if __name__ == "__main__":
    sys.exit(main())
