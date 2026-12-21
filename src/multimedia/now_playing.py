"""Who plays right now: the phone, the local MP3 player or the jw.org video.

Three things can be the music source of BCM, and only one of them owns the
"now playing" cards and the media keys at a time:

* ``video`` — the jw.org video on the BCM screen (``video.state``,
  src/dashboard/web_music.py ``MusicService``),
* ``local`` — the local MP3 player (``music.state``,
  src/multimedia/local_player.py),
* ``bt`` — the phone (AVRCP topics ``bt.media_*``; Android Auto and plain
  Bluetooth alike — both are the phone).

Every screen (main dashboard, second display, the ESP32 in the cluster) and
every consumer of ``bt.cmd.media`` asks THIS module, so none of them can say
"phone" while the sound comes from BCM. Memory only: the bus's last values.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Optional

#: ``{active, playing, title, artist, album, position (s), duration (s)}``.
TOPIC_LOCAL = "music.state"
TOPIC_VIDEO = "video.state"
#: A media command for the PHONE only ("pause"). Unlike ``bt.cmd.media`` it is
#: never re-routed to the source that owns the keys: BCM's own players use it
#: to silence the phone when they start. (With the asynchronous event bus a
#: "pause" on ``bt.cmd.media`` was delivered after the local player had taken
#: the keys: it paused itself and the phone kept playing.)
TOPIC_PHONE_CMD = "bt.cmd.media_phone"

SOURCE_VIDEO = "video"
SOURCE_LOCAL = "local"
SOURCE_PHONE = "bt"


def _last(get_last: Callable[[str], Any], topic: str) -> Any:
    try:
        got = get_last(topic)
    except Exception:
        return None
    return got[0] if isinstance(got, tuple) and got else None


def _active(state: Any) -> bool:
    return isinstance(state, dict) and state.get("active") is True


def source(get_last: Callable[[str], Any]) -> str:
    """The current owner; the video wins over a (paused) MP3 player."""
    if _active(_last(get_last, TOPIC_VIDEO)):
        return SOURCE_VIDEO
    if _active(_last(get_last, TOPIC_LOCAL)):
        return SOURCE_LOCAL
    return SOURCE_PHONE


def _ms(seconds: Any) -> int:
    """Seconds (mpv, <video>) → the milliseconds of the AVRCP fields."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return 0
    return round(seconds * 1000) if math.isfinite(seconds) and seconds > 0 else 0


def snapshot(get_last: Callable[[str], Any]) -> dict:
    """``{source, title, artist, album, playing, position, duration}`` of the
    current owner; ``position`` / ``duration`` always in ms."""
    src = source(get_last)
    if src != SOURCE_PHONE:
        st = _last(get_last, TOPIC_VIDEO if src == SOURCE_VIDEO else TOPIC_LOCAL)
        return {"source": src, "playing": st.get("playing") is True,
                **{k: st.get(k) if isinstance(st.get(k), str) else ""
                   for k in ("title", "artist", "album")},
                "position": _ms(st.get("position")), "duration": _ms(st.get("duration"))}

    def phone(topic: str, default: Any) -> Any:
        v: Optional[Any] = _last(get_last, topic)
        return default if v is None else v

    return {"source": src, "playing": phone("bt.media_playing", False) is True,
            "title": phone("bt.media_title", ""), "artist": phone("bt.media_artist", ""),
            "album": phone("bt.media_album", ""),
            "position": phone("bt.media_position", 0),
            "duration": phone("bt.media_duration", 0)}
