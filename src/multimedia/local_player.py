"""Local MP3 player: plays files from the music library with mpv.

mpv runs once, idle, without video, and is driven over its JSON IPC socket
(``--input-ipc-server``). It plays into the kiosk user's PipeWire session
(the same environment as the voice announcements, src/audio/voice_announce.py
``_player_env`` — without BCM's secrets), so the music goes through the
same EQ / DAC chain as Android Auto and Bluetooth.

Who owns the media keys
-----------------------
The steering-wheel NEXT/PREV/PLAY and the now-playing cards send
``bt.cmd.media`` (AVRCP to the phone). While the local player OWNS the
music (:attr:`LocalPlayer.active`: the driver started something here and
the phone has not started playing since), it takes those commands and
BluetoothManager leaves them alone (it checks ``music.state``). When the
phone starts playing (``bt.media_playing`` → True), the local player pauses
and gives the keys back. While the jw.org video plays (``video.state``) the
keys are the video's. A phone call pauses the player and its end resumes it
(the phone pauses its own music by itself, mpv would play over the caller).

State for the screens: ``music.state`` = ``{active, playing, title,
artist, album, position, duration, index, count, folder, file}``. The
dashboard payload maps it onto the ``bt_media_*`` fields while active, so
every now-playing card (A1, the top-bar chip) shows the local track.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from src.core.logger import get_logger
from src.multimedia import now_playing

log = get_logger("multimedia.local_player")

TOPIC_STATE = now_playing.TOPIC_LOCAL
IPC_PATH = "/run/bcm-mpv.sock"
#: Properties mirrored from mpv into music.state.
_OBSERVED = ("pause", "media-title", "time-pos", "duration", "playlist-pos",
             "playlist-count", "path", "metadata", "idle-active")
#: music.state is republished at most this often for time-pos ticks.
STATE_MIN_INTERVAL_S = 1.0
#: Longest playlist sent to mpv (each track is one IPC command).
MAX_PLAYLIST = 5000


def _player_env() -> dict:
    try:
        from src.audio.voice_announce import _player_env as env
        return env()
    except Exception:
        return {k: v for k, v in os.environ.items() if not k.startswith("BCM_")}


class LocalPlayer:
    """mpv wrapper. ``popen`` / ``connect`` are test seams."""

    def __init__(self, event_bus: Any, library_root: Path, *,
                 ipc_path: str = IPC_PATH,
                 popen: Callable[..., Any] = subprocess.Popen,
                 connect: Optional[Callable[[str], Any]] = None,
                 clock: Callable[[], float] = time.monotonic):
        self._bus = event_bus
        self._root = Path(library_root)
        self._ipc_path = ipc_path
        self._popen = popen
        self._connect = connect or self._unix_connect
        self._clock = clock
        self._lock = threading.Lock()
        self._proc: Any = None
        self._sock: Any = None
        self._reader: Optional[threading.Thread] = None
        self._req = 0
        self._props: dict[str, Any] = {}
        self._active = False
        self._folder = ""
        #: The playlist as sent to mpv (absolute paths), for "Następne".
        self._queue: list[str] = []
        #: Shuffle on/off and repeat "off" / "all" (playlist) / "one" (track).
        self._shuffle = False
        self._repeat = "off"
        self._last_pub = 0.0
        self._paused_by_call = False
        if event_bus is not None:
            event_bus.subscribe("bt.cmd.media", self._on_media_cmd)
            event_bus.subscribe("bt.media_playing", self._on_bt_playing)
            event_bus.subscribe("audio.phone_call", self._on_phone_call)

    # ── mpv process + socket ─────────────────────────────────────────
    @staticmethod
    def _unix_connect(path: str):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2.0)
        s.connect(path)
        s.settimeout(None)
        return s

    def _ensure(self) -> bool:
        """Start mpv and connect the IPC socket if needed."""
        with self._lock:
            if self._sock is not None and self._proc is not None and self._proc.poll() is None:
                return True
            self._close_locked()
            try:
                if os.path.exists(self._ipc_path):
                    os.unlink(self._ipc_path)
            except OSError:
                pass
            argv = ["mpv", "--idle=yes", "--no-video", "--no-terminal", "--really-quiet",
                    "--audio-display=no", "--input-ipc-server=" + self._ipc_path,
                    "--audio-client-name=bcm-music", "--replaygain=track",
                    "--gapless-audio=weak", "--volume=100"]
            try:
                self._proc = self._popen(argv, env=_player_env(), stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as e:
                log.warning("mpv could not start: %s", e)
                self._proc = None
                return False
            sock = None
            for _ in range(50):
                try:
                    sock = self._connect(self._ipc_path)
                    break
                except OSError:
                    time.sleep(0.1)
            if sock is None:
                log.warning("mpv IPC socket did not come up")
                self._close_locked()
                return False
            self._sock = sock
            # A new mpv starts in order and without repeat; after a crash the
            # screen would otherwise show the modes of the dead one.
            self._shuffle = False
            self._repeat = "off"
            for i, prop in enumerate(_OBSERVED, start=1):
                self._send_locked({"command": ["observe_property", i, prop]})
            self._reader = threading.Thread(target=self._read_loop, args=(sock,),
                                            name="mpv-ipc", daemon=True)
            self._reader.start()
            log.info("mpv started (local music player)")
            return True

    def _close_locked(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        self._proc = None

    def _send_locked(self, msg: dict) -> bool:
        if self._sock is None:
            return False
        self._req += 1
        msg = dict(msg, request_id=self._req)
        try:
            self._sock.sendall((json.dumps(msg) + "\n").encode("utf-8"))
            return True
        except OSError:
            return False

    def _command(self, *args: Any) -> bool:
        if not self._ensure():
            return False
        with self._lock:
            return self._send_locked({"command": list(args)})

    def _read_loop(self, sock: Any) -> None:
        buf = b""
        while True:
            try:
                chunk = sock.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    self.handle_event(msg)
        log.info("mpv IPC closed")
        with self._lock:
            if self._sock is sock:
                self._sock = None
        self._props["pause"] = True
        self._publish(force=True)

    def handle_event(self, msg: dict) -> None:
        """One message from mpv (property change / end of file)."""
        if msg.get("event") == "property-change":
            name = msg.get("name")
            if name in _OBSERVED:
                self._props[name] = msg.get("data")
                self._publish(force=name != "time-pos")
        elif msg.get("event") in ("idle", "end-file"):
            self._publish(force=True)

    # ── state ────────────────────────────────────────────────────────
    @property
    def active(self) -> bool:
        return self._active

    def state(self) -> dict:
        p = self._props
        meta = p.get("metadata") if isinstance(p.get("metadata"), dict) else {}
        low = {str(k).lower(): v for k, v in meta.items()}

        def text(v: Any) -> str:
            return " ".join(str(v).split())[:120] if isinstance(v, (str, int, float)) else ""

        path = p.get("path") if isinstance(p.get("path"), str) else ""
        rel = ""
        if path:
            try:
                rel = Path(path).resolve().relative_to(self._root.resolve()).as_posix()
            except (ValueError, OSError):
                rel = ""
        idle = p.get("idle-active") is True or not path
        title = text(low.get("title")) or text(p.get("media-title")) or (Path(path).stem if path else "")

        def num(v):
            return round(float(v), 1) if isinstance(v, (int, float)) and v == v else 0.0

        pos = p.get("playlist-pos")
        return {
            "active": self._active and not idle,
            "playing": self._active and not idle and p.get("pause") is False,
            "title": title,
            "artist": text(low.get("artist")) or text(low.get("album_artist")),
            "album": text(low.get("album")) or (Path(rel).parent.name if rel else ""),
            "position": num(p.get("time-pos")),
            "duration": num(p.get("duration")),
            "index": pos if isinstance(pos, int) and pos >= 0 else None,
            "count": p.get("playlist-count") if isinstance(p.get("playlist-count"), int) else 0,
            "folder": self._folder,
            "file": rel,
            "shuffle": self._shuffle,
            "repeat": self._repeat,
        }

    def up_next(self, limit: int = 5) -> Optional[dict]:
        """The next tracks of the playlist for the player screen:
        ``{"shuffle": bool, "items": [{"title", "file"}]}`` (``file``
        relative to the library). None = nothing is playing here.

        With shuffle on, mpv has reordered its playlist and only mpv knows
        the new order, so no list is given (the screen says "losowo").
        With repeat "all" the list wraps around to the start.
        """
        st = self.state()
        if not st["active"] or not self._queue:
            return None
        if self._shuffle:
            return {"shuffle": True, "items": []}
        idx = st["index"] if isinstance(st["index"], int) else -1
        items = []
        n = len(self._queue)
        for k in range(1, max(0, min(int(limit), 20)) + 1):
            i = idx + k
            if i >= n:
                if self._repeat != "all":
                    break
                i %= n
            if i == idx:
                break
            p = Path(self._queue[i])
            try:
                rel = p.relative_to(self._root.resolve()).as_posix()
            except ValueError:
                rel = ""
            items.append({"title": p.stem, "file": rel})
        return {"shuffle": False, "items": items}

    def _publish(self, force: bool = False) -> None:
        now = self._clock()
        if not force and now - self._last_pub < STATE_MIN_INTERVAL_S:
            return
        self._last_pub = now
        if self._bus is not None:
            self._bus.publish(TOPIC_STATE, self.state())

    # ── commands ─────────────────────────────────────────────────────
    def play_files(self, paths: list, start: int = 0, folder: str = "") -> bool:
        """Replace the playlist with ``paths`` (absolute, already checked to
        be inside the library) and start at ``start``."""
        files = [str(p) for p in paths]
        if not files:
            return False
        start = start if isinstance(start, int) and 0 <= start < len(files) else 0
        if len(files) > MAX_PLAYLIST:
            # Keep a window around the chosen track, never cut it off.
            first = max(0, min(start - MAX_PLAYLIST // 2, len(files) - MAX_PLAYLIST))
            files, start = files[first:first + MAX_PLAYLIST], start - first
        if not self._command("loadfile", files[0], "replace"):
            return False
        for f in files[1:]:
            self._command("loadfile", f, "append")
        if start:
            self._command("set_property", "playlist-pos", start)
        self._command("set_property", "pause", False)
        if self._bus is not None and not self._active:
            # The phone stops (AVRCP): two players at once would mix. On the
            # phone's own topic — on bt.cmd.media it would come back here.
            self._bus.publish(now_playing.TOPIC_PHONE_CMD, "pause")
        self._active = True
        self._paused_by_call = False
        self._folder = folder if isinstance(folder, str) else ""
        self._queue = files
        if self._shuffle:
            # A new playlist starts in order: mpv's shuffle was of the old one.
            self._shuffle = False
        self._publish(force=True)
        return True

    #: The order "repeat" cycles through (a CD player's repeat button).
    REPEAT_CYCLE = {"off": "all", "all": "one", "one": "off"}

    def control(self, action: str) -> bool:
        """play / pause / playpause / next / previous / stop / seek:+N
        (relative s) / seekto:N (absolute s) / shuffle / repeat."""
        self._paused_by_call = False      # the driver decided: no auto-resume
        if action == "stop":
            ok = self._command("stop")
            self._active = False
            self._publish(force=True)
            return ok
        if self._proc is None:
            return False
        if action in ("play", "pause", "playpause"):
            if action == "playpause":
                return self._command("cycle", "pause")
            return self._command("set_property", "pause", action == "pause")
        if action == "next":
            return self._command("playlist-next", "weak")
        if action == "previous":
            # Like a CD player: more than 3 s in → back to the start.
            if isinstance(self._props.get("time-pos"), (int, float)) and self._props["time-pos"] > 3:
                return self._command("seek", 0, "absolute")
            return self._command("playlist-prev", "weak")
        if action == "shuffle":
            # mpv reorders the playlist in place; unshuffle restores it.
            ok = self._command("playlist-unshuffle" if self._shuffle else "playlist-shuffle")
            if ok:
                self._shuffle = not self._shuffle
                self._publish(force=True)
            return ok
        if action == "repeat":
            nxt = self.REPEAT_CYCLE.get(self._repeat, "off")
            ok = (self._command("set_property", "loop-playlist", "inf" if nxt == "all" else "no")
                  and self._command("set_property", "loop-file", "inf" if nxt == "one" else "no"))
            if ok:
                self._repeat = nxt
                self._publish(force=True)
            return ok
        if action.startswith("seekto:"):
            try:
                sec = max(0, min(36000, int(action[7:])))
            except ValueError:
                return False
            return self._command("seek", sec, "absolute")
        if action.startswith("seek:"):
            try:
                sec = max(-600, min(600, int(action[5:])))
            except ValueError:
                return False
            return self._command("seek", sec, "relative")
        return False

    def shutdown(self) -> None:
        with self._lock:
            self._close_locked()

    # ── bus ──────────────────────────────────────────────────────────
    def _owns_keys(self) -> bool:
        return self._active and now_playing.source(self._bus.get_last) != now_playing.SOURCE_VIDEO

    def _on_media_cmd(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, str) and self._owns_keys():
            self.control(value.strip().lower())

    def _on_bt_playing(self, topic: str, value: Any, timestamp: float) -> None:
        # The phone started playing (AA or BT): hand the keys back.
        if value is True and self._active:
            self._command("set_property", "pause", True)
            self._active = False
            self._paused_by_call = False
            self._publish(force=True)

    def _on_phone_call(self, topic: str, value: Any, timestamp: float) -> None:
        if value and self.state()["playing"]:
            self._paused_by_call = self._command("set_property", "pause", True)
        elif not value and self._paused_by_call:
            self._paused_by_call = False
            if self._active:
                self._command("set_property", "pause", False)
