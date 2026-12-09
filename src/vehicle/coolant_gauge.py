"""Coolant temperature from the centre-console gauge's sender wire
(``modules.coolant_gauge``) — until OBD / K-Line is connected.

Input: ``vehicle.gauge_ratio`` from the Pro Micro (src/input/promicro_serial
— ``coolant`` = T/V, the sender-wire voltage as a fraction of the gauge
supply; ratiometric, so the 12-14.5 V swing cancels out).

Model
-----
The sender is an NTC thermistor; the gauge in series with it forms a
divider, so with ``x = ln(r / (1 - r))`` (r = the ratio) the Beta model of
the NTC is a straight line in ``1/T``::

    1/T[K] = a + b · x

(NTC to ground: ``x = ln(R_ntc / R_gauge)`` and ``b = 1/Beta`` > 0 — a
higher ratio means colder. If the wire is wired the other way round, the
fitted ``b`` simply comes out negative.)

Calibration (``coolant_gauge.cold`` / ``coolant_gauge.warm`` in
config/local.yaml, ``{ratio, temp_c, ts}``):

* COLD point — the engine has been off for at least ``cold_soak_h`` (6) h,
  so the coolant is at ambient temperature. Detected by itself: a small
  file (``state_path``) keeps the wall time BCM was last alive (rewritten
  every 2 min — every engine stop is a hard power cut); at the next start
  with a gap of >= 6 h, the median ratio of the first minute is taken and,
  as soon as an outside temperature is known (``env.temperature`` sensor,
  else the live/cached weather — the same rule as the top bar), stored with
  it. No outside temperature within 30 min → nothing is stored. Settings
  "Zimny silnik" does the same by hand (only after a long stop!).
* WARM point — ``warm_c`` (88 °C: the thermostat holds the coolant there in
  normal driving). By hand: Settings "Silnik rozgrzany" when the needle
  stands where it always does after a long drive. Automatic (``auto_warm``,
  OFF by default): after >= ``auto_warm_after_min`` (15) min with the gauge
  powered and the ratio stable within ``auto_warm_band`` for
  ``auto_warm_stable_min`` (5) min, only while no warm point exists. Off by
  default on purpose: a diesel idling in frost can sit stable at 70 °C —
  storing 88 °C then would read ~18 °C too high for good. The 2-point fit
  is accepted only if the Beta it implies is plausible
  (:data:`BETA_MIN`..:data:`BETA_MAX`) and the points are far enough apart.
* Only a COLD point: the curve uses ``default_beta`` (3500 K) and
  ``ntc_to_ground`` for its direction — the reading is marked approximate
  (``calibration: "cold"``).

Output: ``vehicle.coolant_temp`` (°C, float) for every reading while a
curve exists, ``vehicle.coolant_gauge`` (state for Settings). OBD has
priority: web_viewer shows ``obd.coolant_temp`` whenever it is fresh and
this value only otherwise (source ``gauge``). Nothing here raises alarms —
no existing warning system consumes the coolant temperature (the A1 bar /
A5 colours are display only), and a calibrated estimate must not start
one.
"""

from __future__ import annotations

import math
import os
import statistics
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger

log = get_logger("vehicle.coolant_gauge")

CFG = "coolant_gauge"
TOPIC_TEMP = "vehicle.coolant_temp"
TOPIC_STATE = "vehicle.coolant_gauge"
K0 = 273.15
#: Plausible Beta of a coolant NTC (K); a 2-point fit outside → refused.
BETA_MIN, BETA_MAX = 1500.0, 8000.0
#: The two points must be at least this far apart in x and in °C.
MIN_DX = 0.05
MIN_DT_C = 25.0
#: Ratios outside this cannot be turned into x (open / shorted sender).
R_MIN, R_MAX = 0.005, 0.995
#: Published range (outside: no value — a broken wire, not a temperature).
T_PUBLISH_MIN, T_PUBLISH_MAX = -40.0, 150.0
T_REJECT_MIN, T_REJECT_MAX = -50.0, 170.0
AMBIENT_MIN, AMBIENT_MAX = -35.0, 45.0
#: Readings for one manual / automatic point.
POINT_WINDOW_S = 60.0
POINT_MIN_SAMPLES = 10
#: Cold start: median of the first minute of readings ...
COLD_WINDOW_S = 60.0
#: ... and an outside temperature must turn up within this (s from start).
AMBIENT_WAIT_S = 1800.0
#: env.temperature older than this does not count (same as the top bar).
AMBIENT_SENSOR_FRESH_S = 300.0
#: Weather (live or the disk cache) older than this does not count for a
#: cold point: a cached temperature from days ago is not the ambient now.
AMBIENT_WEATHER_FRESH_S = 3 * 3600.0
#: The weather disk cache is loaded only when younger than this
#: (src/weather/weather.py _load_cache) — its age is not published.
WEATHER_CACHE_MAX_AGE_S = 3600.0
#: A new cold point whose ratio reads more than this above the ambient on
#: the existing curve is a warm engine (BCM was off while it ran, or the
#: "Zimny silnik" tap after a short stop) — refused, the old point stays.
COLD_MAX_ABOVE_AMBIENT_C = 20.0
#: The first-minute readings of an automatic cold point must stay within
#: this band of x (a warming engine moves; a soaked one does not).
COLD_STABLE_BAND = 0.1
#: OBD coolant newer than this = OBD is the source.
OBD_FRESH_S = 10.0
#: The "last alive" stamp is rewritten this often.
ALIVE_EVERY_S = 120.0
#: Smoothing of x (s).
TAU_S = 10.0
#: A reading older than this: no state ratio / temperature shown.
FRESH_S = 10.0
TICK_S = 5.0
#: A gap in the gauge readings longer than this restarts the auto-warm timer.
GAP_RESET_S = 30.0


def ratio_to_x(r: Any) -> Optional[float]:
    if isinstance(r, bool) or not isinstance(r, (int, float)) or not math.isfinite(r) \
            or not R_MIN <= r <= R_MAX:
        return None
    return math.log(r / (1.0 - r))


def fit_two_point(cold: tuple[float, float], warm: tuple[float, float]
                  ) -> Optional[tuple[float, float]]:
    """``(x, °C)`` × 2 → ``(a, b)`` of ``1/T = a + b·x``, or None when the
    points are too close or the implied Beta is implausible."""
    (x1, t1), (x2, t2) = cold, warm
    if abs(x1 - x2) < MIN_DX or abs(t1 - t2) < MIN_DT_C:
        return None
    i1, i2 = 1.0 / (t1 + K0), 1.0 / (t2 + K0)
    b = (i1 - i2) / (x1 - x2)
    if b == 0 or not BETA_MIN <= 1.0 / abs(b) <= BETA_MAX:
        return None
    return i1 - b * x1, b


def fit_one_point(cold: tuple[float, float], beta: float, ntc_to_ground: bool
                  ) -> tuple[float, float]:
    x1, t1 = cold
    b = (1.0 / beta) if ntc_to_ground else -(1.0 / beta)
    return 1.0 / (t1 + K0) - b * x1, b


def temp_from_x(x: float, ab: tuple[float, float]) -> Optional[float]:
    a, b = ab
    inv = a + b * x
    if inv <= 0:
        return None
    t = 1.0 / inv - K0
    if not T_REJECT_MIN <= t <= T_REJECT_MAX:
        return None
    return max(T_PUBLISH_MIN, min(T_PUBLISH_MAX, t))


def _num(v: Any, lo: float, hi: float) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
            or not lo <= v <= hi:
        return None
    return float(v)


def parse_point(raw: Any) -> Optional[dict]:
    """A stored point ``{ratio, temp_c, ts?, auto?}`` or None."""
    if not isinstance(raw, dict):
        return None
    r = _num(raw.get("ratio"), R_MIN, R_MAX)
    t = _num(raw.get("temp_c"), -40.0, 130.0)
    if r is None or t is None:
        return None
    ts = _num(raw.get("ts"), 0, 1e11)
    return {"ratio": round(r, 4), "temp_c": round(t, 1),
            "ts": int(ts) if ts is not None else None, "auto": raw.get("auto") is True}


def ambient_from(sensor_last: Any, weather_current: Any, weather_status: Any,
                 wall_now: float, weather_at: Optional[float] = None) -> Optional[float]:
    """Outside temperature: a fresh ``env.temperature`` (DS18B20), else the
    live / cached weather — the rule of web_viewer._ext_temp, plus an age
    limit for the weather (:data:`AMBIENT_WEATHER_FRESH_S`): ``weather_at``
    is the wall time ``weather.current`` arrived (a cache loaded at start
    may already be up to :data:`WEATHER_CACHE_MAX_AGE_S` old), and a
    ``last_ok_ts`` in the status must be fresh too. Unknown age → None."""
    if isinstance(sensor_last, tuple) and len(sensor_last) == 2:
        value, ts = sensor_last
        v = _num(value, AMBIENT_MIN, AMBIENT_MAX)
        if v is not None and _num(ts, 0, 1e11) is not None \
                and 0 <= wall_now - ts <= AMBIENT_SENSOR_FRESH_S:
            return v
    if isinstance(weather_status, dict) and weather_status.get("source") in ("live", "cache") \
            and isinstance(weather_current, dict):
        at = _num(weather_at, 0, 1e11)
        if at is None:
            return None
        age = wall_now - at
        if weather_status.get("source") == "cache":
            age += WEATHER_CACHE_MAX_AGE_S
        ok_ts = _num(weather_status.get("last_ok_ts"), 0, 1e11)
        if ok_ts is not None:
            age = max(age, wall_now - ok_ts)
        if age > AMBIENT_WEATHER_FRESH_S or wall_now < at:
            return None
        return _num(weather_current.get("temp"), AMBIENT_MIN, AMBIENT_MAX)
    return None


class CoolantGauge:
    """See the module docstring. ``clock`` = monotonic, ``wall`` = epoch
    seconds (the cold-soak gap across power cuts)."""

    def __init__(self, config: Any, event_bus: EventBus, *,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 state_path: Optional[str] = None) -> None:
        self._config = config
        self._bus = event_bus
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        def get(key: str, default: Any = None) -> Any:
            try:
                v = config.get(f"{CFG}.{key}", None) if config is not None else None
            except Exception:
                v = None
            return default if v is None else v

        def num(key: str, default: float, lo: float, hi: float) -> float:
            v = _num(get(key), lo, hi)
            if v is None and get(key) is not None:
                log.warning("%s.%s=%r is not %g..%g — using %g", CFG, key, get(key), lo, hi,
                            default)
            return default if v is None else v

        self.warm_c = num("warm_c", 88.0, 70.0, 105.0)
        self.cold_soak_s = num("cold_soak_h", 6.0, 3.0, 48.0) * 3600.0
        self.default_beta = num("default_beta", 3500.0, BETA_MIN, BETA_MAX)
        self.ntc_to_ground = get("ntc_to_ground", True) is not False
        self.auto_warm = get("auto_warm", False) is True
        self.auto_warm_after_s = num("auto_warm_after_min", 15.0, 5.0, 120.0) * 60.0
        self.auto_warm_stable_s = num("auto_warm_stable_min", 5.0, 2.0, 30.0) * 60.0
        self.auto_warm_band = num("auto_warm_band", 0.03, 0.005, 0.2)
        path = state_path if state_path is not None else get("state_path",
                                                             "data/coolant_gauge.json")
        self._state_path = path if isinstance(path, str) and path else "data/coolant_gauge.json"

        self._cold = parse_point(get("cold"))
        self._warm = parse_point(get("warm"))
        self._curve: Optional[tuple[float, float]] = None
        self._calibration = "none"
        self._rebuild_locked()

        self._started = clock()
        self._recent: deque = deque(maxlen=400)       # (t, ratio)
        self._x_ema: Optional[float] = None
        self._x_t: Optional[float] = None
        self._temp: Optional[float] = None
        self._powered_since: Optional[float] = None
        self._sensor_last: Any = None
        self._weather_current: Any = None
        self._weather_at: Optional[float] = None
        self._weather_status: Any = None
        self._obd_at: Optional[float] = None
        self._alive_at: Optional[float] = None
        self._to_save: list = []
        self._published: Optional[dict] = None
        # Cold start: decided from the stamp file at the first tick.
        self._cold_start: Optional[bool] = None
        self._pending = ""          # "" | cold_window | wait_ambient
        self._cold_ratio: Optional[float] = None
        self._first_reading_at: Optional[float] = None

        for topic, cb in self._subscriptions():
            event_bus.subscribe(topic, cb)

    def _subscriptions(self) -> tuple:
        return (("vehicle.gauge_ratio", self._on_ratio),
                ("obd.coolant_temp", self._on_obd),
                ("env.temperature", self._on_env),
                ("weather.current", self._on_weather),
                ("weather.status", self._on_weather_status))

    # ── curve ─────────────────────────────────────────────────────────────

    def _rebuild_locked(self) -> None:
        self._curve, self._calibration = None, "none"
        cold, warm = self._cold, self._warm
        if cold and warm:
            xc, xw = ratio_to_x(cold["ratio"]), ratio_to_x(warm["ratio"])
            if xc is not None and xw is not None:
                ab = fit_two_point((xc, cold["temp_c"]), (xw, warm["temp_c"]))
                if ab is not None:
                    self._curve, self._calibration = ab, "full"
                    return
                log.warning("Coolant gauge: the cold and warm points do not make a plausible "
                            "NTC curve — using the cold point only")
        if cold:
            xc = ratio_to_x(cold["ratio"])
            if xc is not None:
                self._curve = fit_one_point((xc, cold["temp_c"]), self.default_beta,
                                            self.ntc_to_ground)
                self._calibration = "cold"
        elif warm:
            xw = ratio_to_x(warm["ratio"])
            if xw is not None:
                self._curve = fit_one_point((xw, warm["temp_c"]), self.default_beta,
                                            self.ntc_to_ground)
                self._calibration = "warm"

    # ── inputs (bus dispatcher: record only) ──────────────────────────────

    def _on_ratio(self, topic: str, value: Any, ts: float = 0) -> None:
        if isinstance(value, dict):
            self.update_ratio(value.get("coolant"))

    def _on_obd(self, topic: str, value: Any, ts: float = 0) -> None:
        if _num(value, -40, 150) is not None:
            with self._lock:
                self._obd_at = self._clock()

    def _on_env(self, topic: str, value: Any, ts: float = 0) -> None:
        with self._lock:
            self._sensor_last = (value, self._wall())

    def _on_weather(self, topic: str, value: Any, ts: float = 0) -> None:
        with self._lock:
            self._weather_current = value
            self._weather_at = self._wall()

    def _on_weather_status(self, topic: str, value: Any, ts: float = 0) -> None:
        with self._lock:
            self._weather_status = value

    def update_ratio(self, ratio: Any) -> Optional[float]:
        """One T/V reading → the published °C (or None)."""
        x = ratio_to_x(ratio)
        if x is None:
            return None
        now = self._clock()
        with self._lock:
            if self._recent and now - self._recent[-1][0] > GAP_RESET_S:
                self._powered_since = None
            if self._powered_since is None:
                self._powered_since = now
            if self._first_reading_at is None:
                self._first_reading_at = now
            self._recent.append((now, float(ratio)))
            if self._x_ema is None or self._x_t is None:
                self._x_ema = x
            else:
                alpha = 1.0 - math.exp(-max(0.0, now - self._x_t) / TAU_S)
                self._x_ema += (x - self._x_ema) * alpha
            self._x_t = now
            temp = temp_from_x(self._x_ema, self._curve) if self._curve else None
            self._temp = temp
            state = self._state_locked(now)
        if temp is not None:
            self._bus.publish(TOPIC_TEMP, round(temp, 1))
        self._publish_state(state)
        return temp

    # ── points ────────────────────────────────────────────────────────────

    def _median_locked(self, now: float, window: float, since: Optional[float] = None
                       ) -> Optional[float]:
        vals = [r for t, r in self._recent if 0 <= now - t <= window
                and (since is None or t >= since)]
        if len(vals) < POINT_MIN_SAMPLES:
            return None
        return statistics.median(vals)

    def _ambient_locked(self) -> Optional[float]:
        return ambient_from(self._sensor_last, self._weather_current, self._weather_status,
                            self._wall(), self._weather_at)

    def _too_warm_for_cold_locked(self, ratio: float, ambient: float) -> Optional[float]:
        """The temperature the EXISTING curve gives ``ratio`` when that is
        more than :data:`COLD_MAX_ABOVE_AMBIENT_C` above ``ambient`` (the
        engine is not cold — keep the old point), else None. Without any
        curve nothing can be checked."""
        x = ratio_to_x(ratio)
        if self._curve is None or x is None:
            return None
        t = temp_from_x(x, self._curve)
        if t is not None and t - ambient > COLD_MAX_ABOVE_AMBIENT_C:
            return t
        return None

    def _set_point_locked(self, which: str, ratio: float, temp_c: float, auto: bool) -> dict:
        point = {"ratio": round(ratio, 4), "temp_c": round(temp_c, 1),
                 "ts": int(self._wall()), "auto": auto}
        old = (self._cold, self._warm)
        if which == "cold":
            self._cold = point
        else:
            self._warm = point
        if self._cold and self._warm:
            xc, xw = ratio_to_x(self._cold["ratio"]), ratio_to_x(self._warm["ratio"])
            if xc is None or xw is None or fit_two_point(
                    (xc, self._cold["temp_c"]), (xw, self._warm["temp_c"])) is None:
                self._cold, self._warm = old
                return {"ok": False, "error": "implausible"}
        self._rebuild_locked()
        return {"ok": True, "point": dict(point)}

    def record(self, action: Any) -> dict:
        """Settings: ``cold`` (median of the last minute at the outside
        temperature — only after a long stop), ``warm`` (at ``warm_c``) or
        ``clear``. Returns ``{ok, error?, cold, warm}``; the caller saves
        ``cold`` / ``warm`` to config/local.yaml. Errors: bad_action,
        no_reading, no_ambient, implausible."""
        if action not in ("cold", "warm", "clear"):
            return {"ok": False, "error": "bad_action"}
        now = self._clock()
        with self._lock:
            if action == "clear":
                self._cold = self._warm = None
                self._rebuild_locked()
                res: dict = {"ok": True}
            else:
                ratio = self._median_locked(now, POINT_WINDOW_S)
                if ratio is None:
                    return {"ok": False, "error": "no_reading"}
                if action == "cold":
                    amb = self._ambient_locked()
                    if amb is None:
                        return {"ok": False, "error": "no_ambient"}
                    hot = self._too_warm_for_cold_locked(ratio, amb)
                    if hot is not None:
                        log.warning("Coolant gauge: manual cold point refused — the gauge "
                                    "reads ~%.0f °C, outside %.0f °C (engine not cold)", hot, amb)
                        return {"ok": False, "error": "not_cold"}
                    res = self._set_point_locked("cold", ratio, amb, False)
                else:
                    res = self._set_point_locked("warm", ratio, self.warm_c, False)
                if not res.get("ok"):
                    return res
            res["cold"] = dict(self._cold) if self._cold else None
            res["warm"] = dict(self._warm) if self._warm else None
            state = self._state_locked(now)
        log.info("Coolant gauge: %s (calibration %s)", action, self._calibration)
        self._publish_state(state)
        return res

    # ── tick (own thread): stamp file, cold start, auto warm, saving ─────

    def tick(self, now: Optional[float] = None) -> None:
        now = self._clock() if now is None else now
        wall = self._wall()
        with self._lock:
            if self._cold_start is None:
                self._cold_start = self._decide_cold_start(wall)
                if self._cold_start:
                    self._pending = "cold_window"
                    log.info("Coolant gauge: engine off for >= %.0f h — taking the cold point "
                             "(ambient) from the first minute", self.cold_soak_s / 3600)
            self._tick_cold_locked(now)
            self._tick_auto_warm_locked(now)
            to_save = self._to_save
            self._to_save = []
            write_alive = self._alive_at is None or now - self._alive_at >= ALIVE_EVERY_S
            if write_alive:
                self._alive_at = now
            state = self._state_locked(now)
        if write_alive:
            self._write_alive(wall)
        for key, value in to_save:
            self._save(key, value)
        self._publish_state(state)

    def _decide_cold_start(self, wall: float) -> bool:
        try:
            import json
            with open(self._state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return False            # first run: unknown — not assumed cold
        except Exception:
            log.debug("Coolant gauge: unreadable %s", self._state_path, exc_info=True)
            return False
        last = _num(data.get("last_alive") if isinstance(data, dict) else None, 0, 1e11)
        if last is None or wall < last:
            return False            # clock behind the stamp: cannot tell
        return wall - last >= self.cold_soak_s

    def _tick_cold_locked(self, now: float) -> None:
        if self._pending == "cold_window":
            first = self._first_reading_at
            if first is not None and now - first >= COLD_WINDOW_S:
                ratio = self._median_locked(now, COLD_WINDOW_S + 5.0, since=first)
                xs = [ratio_to_x(r) for t, r in self._recent
                      if t >= first and 0 <= now - t <= COLD_WINDOW_S + 5.0]
                xs = [x for x in xs if x is not None]
                if ratio is None:
                    log.info("Coolant gauge: too few readings in the first minute — no cold "
                             "point this time")
                    self._pending = ""
                elif not xs or max(xs) - min(xs) > COLD_STABLE_BAND:
                    log.info("Coolant gauge: the needle moved in the first minute (engine "
                             "warming?) — no cold point this time")
                    self._pending = ""
                else:
                    self._cold_ratio = ratio
                    self._pending = "wait_ambient"
            elif now - self._started > AMBIENT_WAIT_S:
                self._pending = ""
        if self._pending == "wait_ambient":
            amb = self._ambient_locked()
            if amb is not None and self._cold_ratio is not None:
                hot = self._too_warm_for_cold_locked(self._cold_ratio, amb)
                self._pending = ""
                if hot is not None:
                    # BCM was off while the engine ran (the "last alive"
                    # stamp says 6 h, the gauge says warm): keep the old point.
                    log.warning("Coolant gauge: automatic cold point refused — the gauge reads "
                                "~%.0f °C, outside %.0f °C (engine not cold)", hot, amb)
                    return
                res = self._set_point_locked("cold", self._cold_ratio, amb, True)
                if res.get("ok"):
                    self._to_save.append((f"{CFG}.cold", dict(self._cold)))
                    log.info("Coolant gauge: cold point %.4f at %.1f °C (outside)",
                             self._cold_ratio, amb)
                else:
                    log.warning("Coolant gauge: cold point %.4f at %.1f °C does not fit the "
                                "warm point — not stored", self._cold_ratio, amb)
            elif now - self._started > AMBIENT_WAIT_S:
                log.info("Coolant gauge: no outside temperature within %.0f min — no cold "
                         "point this time", AMBIENT_WAIT_S / 60)
                self._pending = ""

    def _tick_auto_warm_locked(self, now: float) -> None:
        if not self.auto_warm or self._warm is not None or self._powered_since is None:
            return
        if self._obd_at is not None and now - self._obd_at <= OBD_FRESH_S:
            return                  # OBD knows the real temperature
        if now - self._powered_since < self.auto_warm_after_s:
            return
        window = [(t, r) for t, r in self._recent if 0 <= now - t <= self.auto_warm_stable_s]
        expected = self.auto_warm_stable_s / 2.0          # GAUGE: every 2 s
        if len(window) < 0.8 * expected or window[0][0] - (now - self.auto_warm_stable_s) > 10:
            return
        xs = [ratio_to_x(r) for _t, r in window]
        if any(x is None for x in xs) or max(xs) - min(xs) > self.auto_warm_band:
            return
        ratio = statistics.median(r for _t, r in window)
        if self._cold is not None:
            xc = ratio_to_x(self._cold["ratio"])
            xw = ratio_to_x(ratio)
            # It must have moved the way an NTC to ground moves when it
            # warms (lower ratio), and far enough — else the engine is not
            # warm (or the wiring is the other way round: leave it to the
            # owner's tap).
            if xc is None or xw is None or (xc - xw) < MIN_DX:
                return
        res = self._set_point_locked("warm", ratio, self.warm_c, True)
        if res.get("ok"):
            self._to_save.append((f"{CFG}.warm", dict(self._warm)))
            log.info("Coolant gauge: warm point %.4f at %.0f °C (automatic, stable for "
                     "%.0f min)", ratio, self.warm_c, self.auto_warm_stable_s / 60)

    def _write_alive(self, wall: float) -> None:
        try:
            from src.core.fsutil import atomic_write_json
            d = os.path.dirname(self._state_path)
            if d:
                os.makedirs(d, exist_ok=True)
            # fsync off: one small file every 2 min; losing the last stamp
            # to a power cut only shortens the measured gap by <= 2 min.
            atomic_write_json(self._state_path, {"version": 1, "last_alive": int(wall)},
                              fsync=False)
        except Exception:
            log.debug("Coolant gauge: writing %s failed", self._state_path, exc_info=True)

    def _save(self, key: str, value: Any) -> None:
        cfg = self._config
        try:
            cfg.set(key, value)
            if callable(getattr(cfg, "save", None)):
                cfg.save()
        except Exception:
            log.exception("Coolant gauge: saving %s failed", key)

    # ── state ─────────────────────────────────────────────────────────────

    def _state_locked(self, now: float) -> dict:
        fresh = bool(self._recent) and 0 <= now - self._recent[-1][0] <= FRESH_S
        ratio = self._recent[-1][1] if fresh else None
        obd = self._obd_at is not None and 0 <= now - self._obd_at <= OBD_FRESH_S

        def pt(p: Optional[dict]) -> Optional[dict]:
            return {"temp_c": p["temp_c"], "ts": p["ts"], "auto": p["auto"]} if p else None

        return {
            "calibration": self._calibration,
            "temp_c": round(self._temp, 1) if fresh and self._temp is not None else None,
            "ratio": round(ratio, 4) if ratio is not None else None,
            "cold": pt(self._cold),
            "warm": pt(self._warm),
            "warm_c": self.warm_c,
            "auto_warm": self.auto_warm,
            "pending": self._pending,
            "obd": obd,
        }

    def state(self) -> dict:
        with self._lock:
            return self._state_locked(self._clock())

    def _publish_state(self, state: dict) -> None:
        if state != self._published:
            self._published = state
            self._bus.publish(TOPIC_STATE, dict(state))

    # ── lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="coolant-gauge")
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("Coolant gauge: tick failed")
            if self._stop.wait(TICK_S):
                break

    def stop(self) -> None:
        global _INSTANCE
        self._stop.set()
        with _INSTANCE_LOCK:
            if _INSTANCE is self:
                _INSTANCE = None
        for topic, cb in self._subscriptions():
            try:
                self._bus.unsubscribe(topic, cb)
            except Exception:
                pass


_INSTANCE: Optional[CoolantGauge] = None
_INSTANCE_LOCK = threading.Lock()


def get_coolant_gauge() -> Optional[CoolantGauge]:
    with _INSTANCE_LOCK:
        return _INSTANCE


def start_coolant_gauge(config=None, event_bus=None, hal=None, **kwargs) -> CoolantGauge:
    """Module entry point (``modules.coolant_gauge``)."""
    global _INSTANCE
    cg = CoolantGauge(config, event_bus)
    with _INSTANCE_LOCK:
        _INSTANCE = cg
    cg.start()
    log.info("Coolant gauge: running (calibration %s, warm %.0f °C, auto warm %s)",
             cg._calibration, cg.warm_c, "on" if cg.auto_warm else "off")
    return cg
