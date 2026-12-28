"""Microphone → recognizer child (worker.py) → events for the assistant.

``pw-record`` (else ``parec``) records PipeWire's default source, the one
src/audio/mic_router.py keeps on the right microphone, and is piped straight
into the worker: the audio never passes through BCM's interpreter. Android
Auto may record at the same time — PipeWire shares the source.

Either child ending (PipeWire restart, crash) ends both; they come back
after a growing pause. :meth:`stop` ends them, e.g. for a phone call.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Optional

from src.assistant import phrases
from src.audio.pipewire_ctrl import _pipewire_env
from src.core.logger import get_logger

log = get_logger("assistant.listener")

DEFAULT_LIBRARY = "/opt/bcm/vosk/lib/libvosk.so"
DEFAULT_MODEL = "/opt/bcm/vosk/model"
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
RATE = 16000
RETRY_S = (2.0, 5.0, 15.0, 60.0)
#: A run this long was healthy: the next failure starts from the short pause.
HEALTHY_S = 120.0
#: One ``final`` line: 14.5 s of audio in base64 is about 0.6 MB.
MAX_LINE = 2 * 1024 * 1024


def record_argv(which: Callable[[str], Optional[str]] = shutil.which) -> Optional[list[str]]:
    if which("pw-record"):
        return ["pw-record", "-P", "{ node.name=bcm_assistant_mic }", "--format", "s16",
                "--rate", str(RATE), "--channels", "1", "-"]
    if which("parec"):
        return ["parec", "--format=s16le", f"--rate={RATE}", "--channels=1", "--raw",
                "--client-name=bcm_assistant_mic", "--latency-msec=50"]
    return None


def _clean_env(env: Any) -> dict:
    """BCM's secrets (BCM_*) are none of the children's business."""
    return {k: v for k, v in env.items() if not k.startswith("BCM_")}


class Listener:
    """``on_event(dict)`` gets the worker's messages, on the reader thread."""

    def __init__(self, on_event: Callable[[dict], None], *, library: str = DEFAULT_LIBRARY,
                 model: str = DEFAULT_MODEL, popen: Callable[..., Any] = subprocess.Popen,
                 which: Callable[[str], Optional[str]] = shutil.which) -> None:
        self._on_event = on_event
        self.library = library
        self.model = model
        self._popen = popen
        self._which = which
        self._lock = threading.Lock()
        self._procs: list[Any] = []
        self._control_fd: Optional[int] = None
        self._stop: Optional[threading.Event] = None    # of the current run

    def problem(self) -> str:
        """Why it cannot run ('' = it can)."""
        if not os.path.isfile(self.library) or not os.path.isdir(self.model):
            return "no_engine"
        if record_argv(self._which) is None:
            return "no_recorder"
        return ""

    @property
    def running(self) -> bool:
        return self._stop is not None

    def start(self) -> None:
        with self._lock:
            if self._stop is not None:
                return
            stop = self._stop = threading.Event()
        threading.Thread(target=self._run, args=(stop,), daemon=True,
                         name="assistant-listener").start()

    def stop(self) -> None:
        with self._lock:
            if self._stop is None:
                return
            self._stop.set()
            self._stop = None
            procs = list(self._procs)
        for proc in procs:
            proc.terminate()

    def send(self, byte: str) -> None:
        """L = listen without the wake words, M = mute, U = wait for them."""
        with self._lock:
            if self._control_fd is not None:
                try:
                    os.write(self._control_fd, byte.encode("ascii"))
                except OSError:
                    log.debug("recognizer control failed", exc_info=True)

    def _run(self, stop: threading.Event) -> None:
        fd, grammar = tempfile.mkstemp(prefix="bcm-grammar.", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(phrases.grammar(), fh, ensure_ascii=False)
        attempt = 0
        try:
            while not stop.is_set():
                began = time.monotonic()
                try:
                    self._session(stop, grammar)
                except Exception:
                    log.exception("Speech recognition failed")
                if stop.is_set():
                    return
                if time.monotonic() - began > HEALTHY_S:
                    attempt = 0
                pause = RETRY_S[min(attempt, len(RETRY_S) - 1)]
                log.warning("Speech recognition ended — again in %.0f s", pause)
                attempt += 1
                self._on_event({"t": "cancel"})
                stop.wait(pause)
        finally:
            os.unlink(grammar)

    def _session(self, stop: threading.Event, grammar: str) -> None:
        argv = record_argv(self._which)
        if argv is None:
            return
        read_fd, write_fd = os.pipe()
        procs: list[Any] = []
        try:
            recorder = self._popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=_clean_env(_pipewire_env()))
            procs.append(recorder)
            worker = self._popen([sys.executable, "-I", WORKER, self.library, self.model,
                                  grammar, str(read_fd)], stdin=recorder.stdout,
                                 stdout=subprocess.PIPE, pass_fds=(read_fd,),
                                 env=_clean_env(os.environ))
            procs.append(worker)
            recorder.stdout.close()         # the worker's end keeps it open
            with self._lock:
                self._procs, self._control_fd = procs, write_fd
            if stop.is_set():
                return
            while True:
                line = worker.stdout.readline(MAX_LINE)
                if not line or stop.is_set():
                    return
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self._on_event(event)
        finally:
            with self._lock:
                self._procs, self._control_fd = [], None
            for proc in procs:
                proc.terminate()
            for proc in procs:
                try:
                    proc.wait(3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            os.close(read_fd)
            os.close(write_fd)
