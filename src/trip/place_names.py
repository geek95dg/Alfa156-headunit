"""Street addresses for the places of the trip history (A3, /trips).

The trip history (src/trip/trip_history.py) clusters journey endpoints into
places called "Dom", A, B, C… — without addresses, because it never sent a
coordinate out of the car. The driver asked for real addresses ("miejsce A
= ul. Długa 5, Kraków"), so this module adds them, OPT-IN:
``trip_history.addresses: true`` (default false in code).

How
---
* Reverse geocoding with OpenRouteService's Pelias (``/pelias/v1/reverse``
  at HeiGIT, the same key as the route planner, ``travel.openrouteservice_key``
  ← ``BCM_ORS_API_KEY``). Only the place's CENTRE (mean of its endpoints) is
  sent, rounded to 4 decimals (~10 m), and only once: the answer is kept in
  ``trip_history.addresses_path`` (JSON, 0600, atomic) and every later lookup
  within :data:`MATCH_RADIUS_KM` reuses it.
* :meth:`PlaceNames.lookup` never blocks the web request: a known address is
  returned at once, an unknown point goes to a small queue and a background
  thread asks the service — the next refresh of A3 shows it. At most one
  request per :data:`MIN_INTERVAL_S`, at most :data:`DAILY_LIMIT` a day;
  after a network error it waits :data:`NETWORK_BACKOFF_S`, after 401/403
  (wrong key) it stops until BCM restarts. Every outcome goes to
  ``net_services.record("ors", …)`` so the Settings row "Internet i usługi"
  shows a broken key.
* The key travels in the ``Authorization`` header only; logs carry the
  result code, never the key or a coordinate.

The label is short, for one line on the screen: "Długa 5, Kraków",
"Galeria Krakowska, Kraków" (a venue), "Długa, Kraków" (no house number).
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections import deque
from typing import Any, Callable, Optional
from urllib.parse import urlencode

from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger
from src.network import net_services as _net

log = get_logger("trip.place_names")

ORS_REVERSE = "https://api.heigit.org/pelias/v1/reverse"
DEFAULT_PATH = "data/place_names.json"
#: A cached address is reused for any point this close (the centre of a
#: place drifts a little as new endpoints join it).
MATCH_RADIUS_KM = 0.15
#: Pelias looks this far around the point for an address.
SEARCH_RADIUS_KM = 0.25
#: Spacing of requests and the daily budget (ORS free plan: 1000/day for
#: reverse; the rest stays for the route planner).
MIN_INTERVAL_S = 1.5
DAILY_LIMIT = 300
NETWORK_BACKOFF_S = 60.0
#: Cache size (each entry ~100 bytes; half a year of places is far less).
MAX_ENTRIES = 3000
#: Pending lookups kept (older ones fall off; they come back on next view).
MAX_QUEUE = 100
MAX_LABEL = 80


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _point(value: Any) -> Optional[tuple[float, float]]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    lat, lon = _finite(value[0]), _finite(value[1])
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180 \
            or (lat == 0.0 and lon == 0.0):
        return None
    return (round(lat, 4), round(lon, 4))


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def _clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = "".join(ch if ch.isprintable() else " " for ch in value)
    return " ".join(text.split())


def short_label(props: Any) -> Optional[str]:
    """Pelias feature ``properties`` → "Street 5, Town" (None if nothing usable).

    A venue (shop, school…) keeps its name; an address its street and number;
    a bare street its name. The town is ``locality`` (city/village), else
    ``localadmin`` (gmina) or ``county``. Fields are the service's text: only
    printable characters, one line, at most :data:`MAX_LABEL` characters.
    """
    if not isinstance(props, dict):
        return None
    layer = props.get("layer")
    street = _clean(props.get("street"))
    number = _clean(props.get("housenumber"))
    name = _clean(props.get("name"))
    if layer == "venue" and name:
        first = name
    elif street:
        first = f"{street} {number}".strip()
    else:
        first = name
    town = ""
    for key in ("locality", "localadmin", "county"):
        town = _clean(props.get(key))
        if town:
            break
    parts = [p for p in (first, town) if p]
    if first and town and town.lower() in first.lower():
        parts = [first]
    label = ", ".join(parts)[:MAX_LABEL]
    return label or None


class PlaceNames:
    """Cached reverse geocoding with a background worker (thread-safe).

    ``key_fn()`` returns the ORS key ("" = none: nothing is ever sent).
    ``http`` is :func:`src.network.net_services.default_http` (test seam);
    ``clock`` the monotonic clock for spacing/backoff, ``wall`` the time
    stored with an entry. ``autostart=False`` (tests) keeps the worker off —
    call :meth:`process_one` instead.
    """

    def __init__(self, path: str = DEFAULT_PATH, key_fn: Callable[[], str] = lambda: "",
                 *, http: Callable[..., Any] = _net.default_http,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 lang: str = "pl", autostart: bool = True):
        self.path = path
        self._key_fn = key_fn
        self._http = http
        self._clock = clock
        self._wall = wall
        self._lang = lang if isinstance(lang, str) and lang.isalpha() and len(lang) <= 3 else "pl"
        self._autostart = autostart
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._entries: list[dict] = self._load()
        self._queue: deque = deque()
        self._next_at = 0.0
        self._day = None
        self._day_count = 0
        self._stopped_reason = ""       # "key" after 401/403: no more requests
        self._thread: Optional[threading.Thread] = None

    # -- storage --
    def _load(self) -> list[dict]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            log.warning("Place names: %s unreadable (%s) — starting empty", self.path, e)
            return []
        out = []
        for e in (raw.get("places") if isinstance(raw, dict) else None) or []:
            if not isinstance(e, dict):
                continue
            p = _point((e.get("lat"), e.get("lon")))
            label = e.get("label")
            if p is None or not (label is None or isinstance(label, str)):
                continue
            out.append({"lat": p[0], "lon": p[1],
                        "label": _clean(label)[:MAX_LABEL] if label else None,
                        "ts": e.get("ts") if isinstance(e.get("ts"), (int, float)) else 0})
        return out[-MAX_ENTRIES:]

    def _save_locked(self) -> None:
        try:
            atomic_write_json(self.path, {"version": 1, "places": self._entries}, mode=0o600)
        except OSError:
            log.exception("Place names: saving %s failed", self.path)

    # -- lookups --
    def _cached_locked(self, p: tuple[float, float]) -> Optional[dict]:
        best, best_d = None, MATCH_RADIUS_KM
        for e in self._entries:
            if abs(e["lat"] - p[0]) > 0.01 or abs(e["lon"] - p[1]) > 0.02:
                continue                # cheap prefilter (~1 km box)
            d = _km(p, (e["lat"], e["lon"]))
            if d <= best_d:
                best, best_d = e, d
        return best

    def lookup(self, point: Any) -> Optional[str]:
        """The address of ``point`` if known; otherwise queue it and return
        None (never blocks, never raises). A point the service had no
        address for stays None without being asked again."""
        p = _point(point)
        if p is None:
            return None
        with self._lock:
            hit = self._cached_locked(p)
            if hit is not None:
                return hit["label"]
            if self._stopped_reason or not self._key_fn():
                return None
            if not any(_km(p, q) <= MATCH_RADIUS_KM for q in self._queue):
                self._queue.append(p)
                while len(self._queue) > MAX_QUEUE:
                    self._queue.popleft()
        self._ensure_worker()
        self._wake.set()
        return None

    def pending(self) -> int:
        with self._lock:
            return len(self._queue)

    # -- worker --
    def _ensure_worker(self) -> None:
        if not self._autostart:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="place-names", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            wait = self.process_one()
            if wait is None:
                self._wake.wait(300)
                self._wake.clear()
            elif wait > 0:
                time.sleep(min(wait, NETWORK_BACKOFF_S))

    def process_one(self) -> Optional[float]:
        """Ask the service for the oldest queued point.

        Returns None when the queue is empty (or lookups are stopped),
        else the seconds to wait before the next call (0 = go on)."""
        now = self._clock()
        with self._lock:
            if not self._queue or self._stopped_reason:
                return None
            if now < self._next_at:
                return self._next_at - now
            today = time.strftime("%Y-%m-%d", time.localtime(self._wall()))
            if self._day != today:
                self._day, self._day_count = today, 0
            if self._day_count >= DAILY_LIMIT:
                return NETWORK_BACKOFF_S
            p = self._queue.popleft()
            self._day_count += 1
            self._next_at = now + MIN_INTERVAL_S
        key = self._key_fn()
        if not key:
            return None
        query = urlencode({"point.lat": f"{p[0]:.4f}", "point.lon": f"{p[1]:.4f}",
                           "size": 1, "layers": "venue,address,street",
                           "boundary.circle.radius": SEARCH_RADIUS_KM, "lang": self._lang})
        try:
            status, body = self._http("GET", f"{ORS_REVERSE}?{query}",
                                      {"Authorization": key, "Accept": "application/json"},
                                      _net.TIMEOUT_S)
        except Exception as e:
            result, code = _net.classify_error(e)
            _net.record("ors", result, code, source="places")
            with self._lock:
                self._queue.appendleft(p)
                self._next_at = self._clock() + NETWORK_BACKOFF_S
            return NETWORK_BACKOFF_S
        if not isinstance(status, int) or status >= 300:
            _net.record("ors", "http", status, source="places")
            with self._lock:
                if status in (401, 403):
                    self._stopped_reason = "key"
                    self._queue.clear()
                    log.warning("Place names: ORS refused the key (%s) — addresses off "
                                "until restart", status)
                    return None
                if isinstance(status, int) and 400 <= status < 500 and status != 429:
                    # The service dislikes THIS point: to the back of the
                    # queue, or it would block all the others for good.
                    self._queue.append(p)
                else:
                    self._queue.appendleft(p)
                self._next_at = self._clock() + NETWORK_BACKOFF_S
            return NETWORK_BACKOFF_S
        try:
            data = json.loads((body or b"").decode("utf-8", "replace"))
            feats = data.get("features") if isinstance(data, dict) else None
            if not isinstance(feats, list):
                raise ValueError("no features")
        except ValueError:
            _net.record("ors", "bad_response", source="places")
            return 0.0                  # dropped: it comes back on the next view
        _net.record("ors", "ok", source="places")
        label = None
        if feats and isinstance(feats[0], dict):
            label = short_label(feats[0].get("properties"))
        with self._lock:
            # Stored even when None: "no address here" is not asked again.
            self._entries.append({"lat": p[0], "lon": p[1], "label": label,
                                  "ts": int(self._wall())})
            self._entries = self._entries[-MAX_ENTRIES:]
            self._save_locked()
        return 0.0


def from_config(config: Any) -> Optional[PlaceNames]:
    """``trip_history.addresses`` on → a PlaceNames, else None."""
    def get(key, default=None):
        try:
            v = config.get(key, default) if config is not None else default
        except Exception:
            return default
        return default if v is None else v

    if get("trip_history.addresses", False) is not True:
        return None
    path = get("trip_history.addresses_path", DEFAULT_PATH)
    if not isinstance(path, str) or not path.strip():
        path = DEFAULT_PATH
    lang = get("language", "pl")        # the UI language (Settings → Język)

    def key_fn() -> str:
        v = get(_net.KEY_PATHS["ors"], "")
        return v.strip() if isinstance(v, str) else ""

    return PlaceNames(path.strip(), key_fn, lang=lang if isinstance(lang, str) else "pl")
