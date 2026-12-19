"""jw.org videos (JW Broadcasting and the whole video library) for the BCM
screen: a catalogue to browse, and a stream URL for the kiosk's <video>.

Source: the site's own public "mediator" API (``b.jw-cdn.org/apis/
mediator/v1/categories/<lang>/<key>``) — the one tv.jw.org and the JW
Library apps use. Categories form a tree: ``container`` categories hold
subcategories, ``ondemand`` ones hold videos. Every video has progressive
MP4 files in several qualities on jw.org's CDN; the kiosk streams one of
them directly (nothing is saved on the BCM disk).

jw.org has no real live channel today: JW Broadcasting is published as
monthly programs on demand (category ``StudioMonthlyPrograms``), which is
offered first in the UI.

Safety: category keys and languages are checked against strict patterns
before they reach a URL; only ``https`` URLs on jw.org's own CDN hosts
(:func:`src.multimedia.music_library._jw_host_ok`) are ever passed on —
for video files and for poster images alike; titles are plain text (the
UI inserts them with ``textContent``). Answers are cached for 10 minutes.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import urlencode

from src.core.logger import get_logger
from src.multimedia.music_library import _jw_host_ok, default_fetch

log = get_logger("multimedia.jw_video")

MEDIATOR_API = "https://b.jw-cdn.org/apis/mediator/v1/categories"
#: Category keys look like "VODStudio", "StudioMonthlyPrograms", "LatestVideos".
_KEY_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_LANG_RE = re.compile(r"[A-Z]{1,4}")
#: Where the catalogue starts: shortcuts first, then the whole video library.
ROOTS = (
    {"key": "StudioMonthlyPrograms", "name": "JW Broadcasting — audycje miesięczne"},
    {"key": "LatestVideos", "name": "Najnowsze"},
    {"key": "VideoOnDemand", "name": "Wszystkie kategorie"},
)
#: Highest quality picked for the car screen (a 720p stream is ~1.5 Mbit/s
#: over LTE; anything higher only costs data on a 7–10" panel).
MAX_HEIGHT = 720
#: A category lists at most this many videos / subcategories.
MAX_ITEMS = 300
MAX_TEXT = 160


def _text(v: Any) -> str:
    return " ".join(str(v).split())[:MAX_TEXT] if isinstance(v, (str, int, float)) else ""


def _height(label: Any) -> int:
    """"720p" → 720 (0 = unknown)."""
    m = re.fullmatch(r"(\d{3,4})p", label) if isinstance(label, str) else None
    return int(m.group(1)) if m else 0


def pick_file(files: Any, max_height: int = MAX_HEIGHT) -> dict:
    """The best MP4 at most ``max_height`` high (the smallest one when all
    are higher). ``{}`` when the video has no usable file."""
    ok = []
    for f in files if isinstance(files, list) else []:
        if not isinstance(f, dict):
            continue
        url = f.get("progressiveDownloadURL")
        if f.get("mimetype") != "video/mp4" or not _jw_host_ok(url):
            continue
        ok.append((_height(f.get("label")), url, f.get("subtitled") is True))
    if not ok:
        return {}
    # Prefer files without burnt-in subtitles at the same height.
    ok.sort(key=lambda t: (t[0], not t[2]))
    fitting = [t for t in ok if t[0] <= max_height]
    h, url, _sub = fitting[-1] if fitting else ok[0]
    return {"url": url, "height": h}


def _poster(images: Any) -> str:
    """A 16:9 poster URL on jw.org's CDN, or ""."""
    if not isinstance(images, dict):
        return ""
    for kind, size in (("wss", "sm"), ("lss", "lg"), ("wss", "lg"), ("lsr", "xl")):
        url = (images.get(kind) or {}).get(size) if isinstance(images.get(kind), dict) else None
        if _jw_host_ok(url):
            return url
    return ""


class JwVideo:
    """Catalogue of jw.org videos. ``fetch`` (url → bytes) is a test seam."""

    CACHE_S = 600.0

    def __init__(self, fetch: Callable[[str], bytes] = default_fetch,
                 clock: Callable[[], float] = time.monotonic):
        self._fetch = fetch
        self._clock = clock
        self._cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def category(self, key: Any, lang: Any = "P") -> dict:
        """``{"ok": True, "key", "name", "subcategories": [{key, name}],
        "videos": [{id, title, duration, poster, url, height}]}`` or
        ``{"ok": False, "error": "bad_key" | "bad_lang" | "network" |
        "bad_response" | "not_found"}``. ``key`` "" = the start list."""
        if key in (None, ""):
            return {"ok": True, "key": "", "name": "Wideo jw.org",
                    "subcategories": [dict(r) for r in ROOTS], "videos": []}
        if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
            return {"ok": False, "error": "bad_key"}
        if not isinstance(lang, str) or not _LANG_RE.fullmatch(lang):
            return {"ok": False, "error": "bad_lang"}
        now = self._clock()
        with self._lock:
            hit = self._cache.get((key, lang))
            if hit is not None and 0 <= now - hit[0] < self.CACHE_S:
                return hit[1]
        url = f"{MEDIATOR_API}/{lang}/{key}?" + urlencode({"detailed": "1", "clientType": "www"})
        try:
            body = self._fetch(url)
            data = json.loads(body)
        except ValueError:
            return {"ok": False, "error": "bad_response"}
        except Exception as e:
            log.warning("jw.org video: category %s/%s failed: %s", key, lang, type(e).__name__)
            return {"ok": False, "error": "network"}
        out = self.parse(data, key)
        if out.get("ok"):
            with self._lock:
                self._cache[(key, lang)] = (now, out)
        return out

    @staticmethod
    def parse(data: Any, key: str) -> dict:
        cat = data.get("category") if isinstance(data, dict) else None
        if not isinstance(cat, dict):
            # The API answers an unknown key with a list of errors.
            return {"ok": False, "error": "not_found"}
        subs = []
        for s in cat.get("subcategories") or []:
            if isinstance(s, dict) and isinstance(s.get("key"), str) \
                    and _KEY_RE.fullmatch(s["key"]):
                subs.append({"key": s["key"], "name": _text(s.get("name")) or s["key"]})
            if len(subs) >= MAX_ITEMS:
                break
        videos = []
        for m in cat.get("media") or []:
            if not isinstance(m, dict) or m.get("type") != "video":
                continue
            f = pick_file(m.get("files"))
            if not f:
                continue
            dur = m.get("duration")
            videos.append({
                "id": _text(m.get("naturalKey") or m.get("guid")),
                "title": _text(m.get("title")) or "—",
                "duration": round(float(dur)) if isinstance(dur, (int, float)) else None,
                "poster": _poster(m.get("images")),
                **f,
            })
            if len(videos) >= MAX_ITEMS:
                break
        return {"ok": True, "key": key, "name": _text(cat.get("name")) or key,
                "subcategories": subs, "videos": videos}
