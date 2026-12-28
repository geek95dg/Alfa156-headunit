"""Hints for the driver (``modules.driver_hints``): gear, speed, break, compass.

Four small things modern instrument clusters show, worked out from values the
BCM already has. Nothing here talks to the car.

* **Gear hint.** The engaged gear follows from road speed / engine speed: each
  gear has its own km/h per 1000 rpm, worked out from the gearbox and the
  tyres now on the car (``driver_hints.tyres``, switched in Settings).
  A higher gear is suggested when the engine would still pull well in it, a
  lower one when the engine labours. A clutch pressed, neutral or a slipping
  wheel fits no gear, so then there is no hint.
* **Speed warning** above ``driver_hints.speed.limit_kmh`` (0 = off), set by
  the driver. It is not the limit on the road: no source for that exists here.
* **Break reminder** after ``driver_hints.break.after_min`` of driving without
  a stop of ``break.stop_min``: a toast and a spoken message, then again every
  ``break.repeat_min``. The driven time is stored, because every engine stop
  cuts the BCM's power.
* **Compass** from the GPS course. Below :data:`COURSE_MIN_KMH` the course is
  noise, so the last good one stays.

Publishes, on change only: ``drive.gear`` and ``drive.gear_hint`` (int or
None), ``drive.speed_over`` (the limit being exceeded, or 0),
``drive.break_due`` (minutes driven, or 0) and ``drive.heading`` (0-359, None
until the first course).
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from src.audio import announce_api
from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger
from src.core.notifications import publish_notification

log = get_logger("driver_hints")

TICK_S = 0.5
#: A reading older than this says nothing about now.
FRESH_S = 3.0
QTY_FRESH_S = 5.0
MOVING_KMH = 5.0
COURSE_MIN_KMH = 8.0

#: 1.9 JTD 8V five-speed box. A different one: driver_hints.gear.kmh_per_1000.
GEARBOX, FINAL_DRIVE = (3.80, 2.24, 1.36, 0.97, 0.76), 3.35
#: The owner's two sets; driver_hints.tyres.
TYRES = {"winter": "195/65 R15", "summer": "205/55 R16"}
#: A loaded tyre rolls a little shorter than its outside diameter says.
ROLLING = 0.98
_TYRE_RE = re.compile(r"\s*(\d{3})\s*/\s*(\d{2})\s*Z?R\s*(\d{2})\s*", re.IGNORECASE)


def tyre_size(value: Any) -> Optional[tuple[int, int, int]]:
    """"205/55 R16" -> (205, 55, 16); None = not a car tyre."""
    match = _TYRE_RE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return None
    width, profile, rim = (int(part) for part in match.groups())
    return (width, profile, rim) if 125 <= width <= 355 and 25 <= profile <= 85 \
        and 12 <= rim <= 22 else None


def ratios_for(size: tuple[int, int, int]) -> tuple[float, ...]:
    """km/h per 1000 rpm in each gear on tyres of this size."""
    width, profile, rim = size
    metres = math.pi * (rim * 25.4 + 2 * width * profile / 100.0) / 1000.0 * ROLLING
    return tuple(round(metres * 60.0 / (gear * FINAL_DRIVE), 1) for gear in GEARBOX)


KMH_PER_1000 = ratios_for((195, 65, 15))
#: How far off a gear's own ratio still counts as that gear.
GEAR_TOLERANCE = 0.10
#: Upshift when the engine is past UP_RPM and would keep NEXT_MIN_RPM; with
#: the pedal well down (LOAD_MG injected) it may rev to UP_RPM_LOAD.
UP_RPM, UP_RPM_LOAD, NEXT_MIN_RPM = 2200.0, 3400.0, 1500.0
#: Downshift when it labours: slow engine and a heavy pedal.
DOWN_RPM, DOWN_NEXT_MAX_RPM = 1250.0, 2800.0
LOAD_MG = 25.0
#: The advice must hold this long before it is shown.
HINT_HOLD_S = 1.0

#: Over the limit by this much before warning (speedometer tolerance).
SPEED_MARGIN_KMH = 3.0
SPEED_HOLD_S = 1.0
SPEED_REPEAT_S = 30.0
LIMIT_MIN, LIMIT_MAX = 30, 250

SAVE_EVERY_S = 60.0


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _bounded(value: Any, default: float, low: float, high: float) -> float:
    number = _finite(value)
    return default if number is None else max(low, min(high, number))


@dataclass
class Settings:
    """``driver_hints.*``, clamped; read again on every ``config.changed``."""
    kmh_per_1000: tuple[float, ...] = KMH_PER_1000
    tyre_set: str = "winter"
    tyres: dict[str, str] = field(default_factory=lambda: dict(TYRES))
    gear: bool = True
    limit_kmh: int = 140
    speed_voice: bool = False
    break_on: bool = True
    break_voice: bool = True
    after_min: float = 120.0
    repeat_min: float = 30.0
    stop_min: float = 15.0


def clean_limit(value: Any) -> Optional[int]:
    """A limit the driver may set: 0 (off) or 30-250 km/h; None = not valid."""
    number = _finite(value)
    if number is None or number != int(number):
        return None
    number = int(number)
    return number if number == 0 or LIMIT_MIN <= number <= LIMIT_MAX else None


def load_settings(config: Any) -> Settings:
    if config is None:
        return Settings()

    def get(key: str, default: Any) -> Any:
        return config.get("driver_hints." + key, default)

    tyres = {}
    for name, default in TYRES.items():
        size = tyre_size(get(f"tyres.{name}", default))
        if size is None:
            log.warning("driver_hints.tyres.%s: oczekuję np. \"205/55 R16\", biorę %s", name, default)
            size = tyre_size(default)
        tyres[name] = "{}/{} R{}".format(*size)
    tyre_set = get("tyres.set", "winter")
    tyre_set = tyre_set if isinstance(tyre_set, str) and tyre_set in TYRES else "winter"
    ratios = get("gear.kmh_per_1000", None)
    values = [_finite(v) for v in ratios] if isinstance(ratios, (list, tuple)) else []
    if not (2 <= len(values) <= 8 and None not in values and values[0] > 0
            and all(a < b for a, b in zip(values, values[1:]))):
        if ratios is not None:
            log.warning("driver_hints.gear.kmh_per_1000: oczekuję rosnącej listy liczb, "
                        "biorę wartości dla skrzyni 1.9 JTD 8V")
        values = list(ratios_for(tyre_size(tyres[tyre_set])))
    limit = clean_limit(get("speed.limit_kmh", 140))
    return Settings(
        kmh_per_1000=tuple(values),
        tyre_set=tyre_set,
        tyres=tyres,
        gear=get("gear.enabled", True) is not False,
        limit_kmh=140 if limit is None else limit,
        speed_voice=get("speed.voice", False) is True,
        break_on=get("break.enabled", True) is not False,
        break_voice=get("break.voice", True) is not False,
        after_min=_bounded(get("break.after_min", 120), 120.0, 15.0, 600.0),
        repeat_min=_bounded(get("break.repeat_min", 30), 30.0, 5.0, 240.0),
        stop_min=_bounded(get("break.stop_min", 15), 15.0, 1.0, 120.0),
    )


def engaged_gear(speed: Optional[float], rpm: Optional[float],
                 ratios: tuple[float, ...]) -> Optional[int]:
    """1-based gear whose km/h per 1000 rpm fits, or None."""
    if speed is None or rpm is None or speed < MOVING_KMH or rpm < 700:
        return None
    ratio = speed / rpm * 1000.0
    gear = min(range(len(ratios)), key=lambda i: abs(ratio / ratios[i] - 1.0))
    return gear + 1 if abs(ratio / ratios[gear] - 1.0) <= GEAR_TOLERANCE else None


def advised_gear(gear: Optional[int], speed: Optional[float], rpm: Optional[float],
                 load_mg: Optional[float], ratios: tuple[float, ...]) -> Optional[int]:
    """The better gear, or None when the engaged one is fine (or unknown)."""
    if gear is None or speed is None or rpm is None:
        return None
    heavy = load_mg is not None and load_mg >= LOAD_MG
    if gear < len(ratios) and rpm >= (UP_RPM_LOAD if heavy else UP_RPM) \
            and speed / ratios[gear] * 1000.0 >= NEXT_MIN_RPM:
        return gear + 1
    if gear > 1 and heavy and rpm < DOWN_RPM \
            and speed / ratios[gear - 2] * 1000.0 <= DOWN_NEXT_MAX_RPM:
        return gear - 1
    return None


_HOURS_PL = {2: "godzinę", 3: "półtorej godziny", 4: "dwie godziny", 5: "dwie i pół godziny",
             6: "trzy godziny", 7: "trzy i pół godziny", 8: "cztery godziny",
             9: "cztery i pół godziny", 10: "pięć godzin"}


def spoken_time(minutes: float) -> str:
    """Driving time in words, to the half hour below (for the voice)."""
    halves = int(minutes // 30)
    return "kilka godzin" if halves > 10 else _HOURS_PL.get(halves, f"{int(minutes)} minut")


@dataclass
class _Held:
    """A value that counts only once it has stayed the same for a while."""
    value: Any = None
    since: float = 0.0
    shown: Any = field(default=None)

    def take(self, value: Any, now: float, hold_s: float) -> Any:
        if value != self.value:
            self.value, self.since = value, now
        # Withdrawing advice is immediate; giving it is not.
        if value is None or now - self.since >= hold_s:
            self.shown = value
        elif self.shown != value:
            self.shown = None
        return self.shown


class DriverHints:
    def __init__(self, event_bus: Any, config: Any = None,
                 wall_clock: Callable[[], float] = time.time) -> None:
        self.bus = event_bus
        self._config = config
        self._wall = wall_clock
        self.cfg = load_settings(config)
        self.path = str(config.get("driver_hints.state_path", "data/driver_hints.json")
                        if config is not None else "data/driver_hints.json")
        self._published: dict[str, Any] = {}
        self._hint = _Held()
        self._over = _Held()
        self._over_told: Optional[float] = None
        self._tick_at: Optional[float] = None
        # Driving since the last real stop: seconds, last moment on the move,
        # and the driven time at which the driver was last reminded.
        self._driven = 0.0
        self._moved_at: Optional[float] = None
        self._told_at = 0.0
        self._saved_at = 0.0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._load()

    # ── stored driving time ──────────────────────────────────────────────

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("Czas jazdy nieczytelny (%s), liczę od zera", e)
            return
        if not isinstance(stored, dict):
            return
        values = [_finite(stored.get(k)) for k in ("driven_s", "moved_at", "told_s")]
        if None not in values and 0 <= values[0] < 86400:
            self._driven, self._moved_at, self._told_at = values

    def _save(self, now: float) -> None:
        self._saved_at = now
        try:
            atomic_write_json(self.path, {"driven_s": round(self._driven, 1),
                                          "moved_at": self._moved_at,
                                          "told_s": round(self._told_at, 1)})
        except OSError as e:
            log.debug("Czas jazdy niezapisany: %s", e)

    # ── one step ─────────────────────────────────────────────────────────

    def _reading(self, topic: str, now: float, max_age: float = FRESH_S) -> Optional[float]:
        last = self.bus.get_last(topic)
        if last is None or not 0 <= now - last[1] <= max_age:
            return None
        return _finite(last[0])

    def _put(self, topic: str, value: Any) -> None:
        if topic not in self._published or self._published[topic] != value:
            self._published[topic] = value
            self.bus.publish(topic, value)

    def tick(self) -> None:
        now = self._wall()
        ecu = self._reading("obd.speed", now)
        gps = self._reading("gps.speed", now)
        speed = ecu if ecu is not None else gps
        self._gear(ecu, now)
        self._speed(speed, now)
        self._break(speed, now)
        # The course is judged by GPS's own speed: that is what it comes from.
        course = self._reading("gps.heading", now)
        if course is not None and gps is not None and gps >= COURSE_MIN_KMH:
            self._put("drive.heading", round(course) % 360)

    def _gear(self, speed: Optional[float], now: float) -> None:
        # Only the ECU's speed: GPS lags by a second and would show wrong
        # gears while accelerating.
        rpm = self._reading("obd.rpm", now) if self.cfg.gear else None
        ratios = self.cfg.kmh_per_1000
        gear = engaged_gear(speed, rpm, ratios)
        load = self._reading("obd.injector_qty", now, QTY_FRESH_S)
        self._put("drive.gear", gear)
        self._put("drive.gear_hint", self._hint.take(
            advised_gear(gear, speed, rpm, load, ratios), now, HINT_HOLD_S))

    def _speed(self, speed: Optional[float], now: float) -> None:
        limit = self.cfg.limit_kmh
        warned = bool(self._published.get("drive.speed_over"))
        if not limit or speed is None:
            over = None
        elif warned and speed > limit:          # leaves only at the limit itself
            over = limit
        else:
            over = limit if speed >= limit + SPEED_MARGIN_KMH else None
        shown = self._over.take(over, now, SPEED_HOLD_S) or 0
        self._put("drive.speed_over", shown)
        if shown and not warned and (self._over_told is None
                                     or not 0 <= now - self._over_told < SPEED_REPEAT_S):
            self._over_told = now
            publish_notification(self.bus, "Za szybko", f"Ustawiony próg: {limit} km/h.",
                                 severity="warning", icon="speed", ttl=6, key="speed_over")
            if self.cfg.speed_voice:
                announce_api.request_announcement(
                    self.bus, "system", f"Przekroczone {limit} kilometrów na godzinę.",
                    key="speed_over")

    def _break(self, speed: Optional[float], now: float) -> None:
        before, self._tick_at = self._tick_at, now
        if self._moved_at is not None and not 0 <= now - self._moved_at < self.cfg.stop_min * 60:
            if self._driven:
                log.info("Postój: licznik jazdy bez przerwy od zera")
            self._driven, self._told_at, self._moved_at = 0.0, 0.0, None
            self._save(now)
        if speed is not None and speed >= MOVING_KMH:
            if before is not None and 0 < now - before <= 5.0:
                self._driven += now - before
            self._moved_at = now
            if not 0 <= now - self._saved_at < SAVE_EVERY_S:
                self._save(now)
        minutes = self._driven / 60.0
        due = self.cfg.break_on and minutes >= self.cfg.after_min
        self._put("drive.break_due", int(minutes) if due else 0)
        if due and (not self._told_at
                    or self._driven - self._told_at >= self.cfg.repeat_min * 60):
            self._told_at = self._driven
            self._save(now)
            hours, rest = divmod(int(minutes), 60)
            publish_notification(self.bus, "Czas na przerwę",
                                 f"{hours} h {rest:02d} min jazdy bez postoju.",
                                 severity="warning", icon="coffee", ttl=15, key="break")
            if self.cfg.break_voice:
                announce_api.request_announcement(
                    self.bus, "system",
                    f"Jedziesz już {spoken_time(minutes)} bez przerwy. Zrób krótki postój.",
                    key=f"break_{int(minutes)}")
            log.info("Przypomnienie o przerwie po %d min jazdy", int(minutes))

    # ── life cycle ───────────────────────────────────────────────────────

    def _on_config(self, topic: str, value: Any, ts: Any = None) -> None:
        self.cfg = load_settings(self._config)

    def _loop(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:
                log.exception("Podpowiedzi dla kierowcy: błąd obrotu pętli")

    def start(self) -> None:
        if self._thread is not None:
            return
        self.bus.subscribe("config.changed", self._on_config)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="driver-hints")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self.bus.unsubscribe("config.changed", self._on_config)
        if self._moved_at is not None:
            self._save(self._wall())


def start_driver_hints(config=None, event_bus=None, hal=None, **kwargs):
    """Module registry entry point."""
    hints = DriverHints(event_bus, config)
    hints.start()
    return hints
