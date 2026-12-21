"""Turn-by-turn from Android Auto (the phone's navigation) on the BCM bus.

autoapp built with ``config/scripts/openauto-patches/nav_events.py`` prints
one machine-readable line per navigation event of the AA projection
protocol (the channel OEM instrument clusters use):

    ... [NavigationStatusService] BCM nav status: 1
    ... [NavigationStatusService] BCM nav turn: {"street":"...","type":4,"dir":2,"exit":0,"angle":0}
    ... [NavigationStatusService] BCM nav distance: {"m":350,"s":40,"unit":1,"shown":350000}

:func:`parse_line` turns such a line into an event, :class:`NavTracker`
keeps the state of the current guidance and publishes:

* ``nav.active`` — bool: the phone is guiding (ACTIVE or REROUTING);
* ``nav.step`` — the NEXT maneuver, or None when nothing is guided::

      {"street": "al. Grunwaldzka",   # where the maneuver leads, "" unknown
       "maneuver": "roundabout",      # MANEUVERS value, see below
       "side": "right",               # "left" / "right" / "" (not given)
       "exit": 2,                     # roundabout exit number, 0 = n/a
       "angle": 0,                    # roundabout exit angle (raw), 0 = n/a
       "m": 350,                      # metres to the maneuver, None = no distance yet
       "s": 40,                       # seconds to the maneuver, None = unknown
       "rerouting": False}

What the protocol does NOT carry — and so nobody may assume it here: the
destination, the route geometry, the ETA to the destination, lanes. Each
step is "what comes next and how far", nothing more. Consumers
(src/trip/traffic_alerts.py, src/weather/weather_alerts.py, the ESP32
cluster display) check the bus timestamp of ``nav.step`` for freshness:
the phone sends a distance update about once a second while moving.

Everything here is pure (no I/O): the caller (OpenAutoController._read_logs)
feeds lines and the tracker publishes on the bus it was given. Values come
from the phone, i.e. from outside: every field is validated and bounded,
the street name stripped of control characters and capped.
"""

from __future__ import annotations

import json
from typing import Any, Optional

STATUS_TOPIC = "nav.active"
STEP_TOPIC = "nav.step"

#: Marker printed by the patch; everything after it is the payload. The
#: service tag is part of it: stock autoapp also logs the street name, and a
#: street called "BCM nav status: 1" must not pass for our line (in the
#: stock line the tag is followed by "Turn Event", never by the name).
_MARK = "[NavigationStatusService] BCM nav "
#: aasdk NavigationStatus.Enum
STATUS_UNAVAILABLE, STATUS_ACTIVE, STATUS_INACTIVE, STATUS_REROUTING = 0, 1, 2, 3
#: aasdk ManeuverType.Enum → our maneuver name. Roundabout ENTER / EXIT /
#: ENTER_AND_EXIT are one thing for a driver: "the roundabout, exit N".
MANEUVERS = {
    0: "unknown", 1: "depart", 2: "name_change", 3: "slight_turn", 4: "turn",
    5: "sharp_turn", 6: "u_turn", 7: "on_ramp", 8: "off_ramp", 9: "fork",
    10: "merge", 11: "roundabout", 12: "roundabout", 13: "roundabout",
    14: "straight", 16: "ferry", 17: "ferry", 19: "destination",
}
#: aasdk ManeuverDirection.Enum (UNSPECIFIED and UNKNOWN both mean "not said").
SIDES = {1: "left", 2: "right"}
#: Caps on what the phone may make us hold.
STREET_MAX = 80
METERS_MAX = 2_000_000          # 2000 km: no single step is longer
SECONDS_MAX = 7 * 24 * 3600
EXIT_MAX = 20
ANGLE_MAX = 360


def _int(value: Any, hi: int) -> Optional[int]:
    """A non-negative int no larger than ``hi`` (bools are not numbers)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= hi else None


def clean_street(value: Any) -> str:
    """Street name safe for any screen: no control characters, collapsed
    whitespace, at most :data:`STREET_MAX` characters."""
    if not isinstance(value, str):
        return ""
    text = "".join(ch if ch.isprintable() else " " for ch in value)
    text = " ".join(text.split())
    return text[:STREET_MAX].rstrip()


def parse_line(text: str) -> Optional[tuple[str, Any]]:
    """An autoapp log line → ``("status", int)``, ``("turn", dict)``,
    ``("distance", dict)`` or None (not ours, or malformed).

    Malformed payloads are dropped whole: half a step is worse than the
    previous one (which stays until the next valid event).
    """
    if not isinstance(text, str):
        return None
    i = text.find(_MARK)
    if i < 0:
        return None
    rest = text[i + len(_MARK):]
    kind, sep, payload = rest.partition(":")
    kind = kind.strip()
    if not sep:
        return None
    payload = payload.strip()
    if kind == "status":
        try:
            value = int(payload)
        except ValueError:
            return None
        return ("status", value) if 0 <= value <= 3 else None
    if kind not in ("turn", "distance") or not payload.startswith("{"):
        return None
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if kind == "turn":
        mtype = _int(data.get("type"), 100)
        if mtype is None:
            return None
        return ("turn", {
            "street": clean_street(data.get("street")),
            "maneuver": MANEUVERS.get(mtype, "unknown"),
            "side": SIDES.get(_int(data.get("dir"), 100) or 0, ""),
            "exit": _int(data.get("exit"), EXIT_MAX) or 0,
            "angle": _int(data.get("angle"), ANGLE_MAX) or 0,
        })
    meters = _int(data.get("m"), METERS_MAX)
    if meters is None:
        return None
    return ("distance", {"m": meters, "s": _int(data.get("s"), SECONDS_MAX)})


class NavTracker:
    """State of the phone's guidance; publishes ``nav.active`` / ``nav.step``.

    Publishes only on change (the phone repeats the same distance while
    standing at lights), so the bus timestamp of ``nav.step`` is the time
    of the last NEW information — consumers treat an old one as stale.
    """

    def __init__(self, bus: Any):
        self._bus = bus
        self._active = False
        self._rerouting = False
        self._turn: Optional[dict] = None
        self._distance: Optional[dict] = None
        self._published_active: Optional[bool] = None
        self._published_step: Any = ()      # () = never published

    @property
    def active(self) -> bool:
        return self._active

    def feed(self, event: tuple[str, Any]) -> None:
        kind, value = event
        if kind == "status":
            self._active = value in (STATUS_ACTIVE, STATUS_REROUTING)
            self._rerouting = value == STATUS_REROUTING
            if not self._active:
                self._turn = self._distance = None
        elif kind == "turn":
            # A turn event means guidance even if the status came first as
            # INACTIVE (phones differ in the order); the distance of the
            # previous maneuver does not belong to the new one.
            self._active = True
            if self._turn is None or value != self._turn:
                self._distance = None
            self._turn = value
        elif kind == "distance":
            if self._turn is None:
                return              # distance to what? wait for the turn event
            self._active = True
            self._distance = value
        else:
            return
        self._publish()

    def reset(self) -> None:
        """AA session over (phone disconnected, autoapp stopped)."""
        self._active = self._rerouting = False
        self._turn = self._distance = None
        self._publish()

    def step(self) -> Optional[dict]:
        if not self._active or self._turn is None:
            return None
        out = dict(self._turn)
        out["m"] = self._distance["m"] if self._distance else None
        out["s"] = self._distance["s"] if self._distance else None
        out["rerouting"] = self._rerouting
        return out

    def _publish(self) -> None:
        if self._active != self._published_active:
            self._published_active = self._active
            self._bus.publish(STATUS_TOPIC, self._active)
        step = self.step()
        if step != self._published_step:
            self._published_step = step
            self._bus.publish(STEP_TOPIC, step)


# ── helpers for consumers ───────────────────────────────────────────────

#: A ``nav.step`` older than this (bus timestamp) is not "the next maneuver"
#: any more: the phone sends distances about every second while moving.
STEP_MAX_AGE_S = 30.0

#: Change of course at the maneuver, degrees clockwise, by maneuver kind
#: for side "right" (mirrored for "left"). None: the course after it is
#: unknown (roundabout without a usable exit, destination, ferry).
_TURN_DEG = {
    "depart": 0.0, "name_change": 0.0, "straight": 0.0, "merge": 0.0,
    "slight_turn": 45.0, "turn": 90.0, "sharp_turn": 135.0, "u_turn": 180.0,
    "on_ramp": 30.0, "off_ramp": 30.0, "fork": 30.0,
}
#: Right-hand traffic roundabouts, exit N of a plain four-way: 1 = right,
#: 2 = straight on, 3 = left, 4 = back. Only a rough course; a real
#: roundabout may have 5 exits at odd angles.
_ROUNDABOUT_DEG = {1: 90.0, 2: 0.0, 3: -90.0, 4: 180.0}


def fresh_step(bus: Any, now_wall: float, max_age_s: float = STEP_MAX_AGE_S) -> Optional[dict]:
    """The current ``nav.step`` from the bus if it is fresh and has a
    distance, else None. Never raises (a bus without the topic is None)."""
    try:
        last = bus.get_last(STEP_TOPIC)
    except Exception:
        return None
    if not last:
        return None
    step, ts = last[0], last[1]
    if not isinstance(step, dict) or not isinstance(ts, (int, float)):
        return None
    if not 0 <= now_wall - ts <= max_age_s:
        return None
    if _int(step.get("m"), METERS_MAX) is None:
        return None
    return step


def turn_delta_deg(step: dict) -> Optional[float]:
    """Course change at the maneuver (+ right, − left), or None = unknown."""
    kind = step.get("maneuver")
    side = step.get("side")
    if kind == "roundabout":
        return _ROUNDABOUT_DEG.get(step.get("exit") or 0)
    deg = _TURN_DEG.get(kind)
    if deg is None:
        return None
    if deg == 0.0 or kind == "u_turn":
        return deg
    if side == "left":
        return -deg
    if side == "right":
        return deg
    return None if deg >= 90.0 else 0.0     # "keep" maneuvers without a side
