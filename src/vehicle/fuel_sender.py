"""Fuel level from the tank sender — two inputs, one calibration path each.

1. Nano #2 (sensor_hub ``FUEL:<adc>``, old path, unchanged): raw Arduino ADC
   of the resistive float sender read directly through a reference
   resistor. The Alfa Romeo 156 sender is approx 7-180 ohm::

       5V ──[Rref 330Ω]──┬── Fuel Sender ── GND (car chassis)
                          │
                       Arduino ADC

       ADC = 1023 × R_sender / (R_ref + R_sender)
         Full tank (7Ω):   ADC ≈ 21
         Empty tank (180Ω): ADC ≈ 361

   Calibration: ``fuel_sender.calibration`` ``[[adc, pct], …]`` (defaults
   below are estimates).

2. Pro Micro gauge tap (``GAUGE:`` → ``vehicle.gauge_ratio``, the gauges in
   the centre console are still installed): the voltage on the fuel gauge's
   sender wire as a FRACTION of the gauge supply (F/V, see
   src/input/promicro_serial.gauge_ratios). Ratiometric, so the 12-14.5 V
   swing of the car and the Pro Micro's USB 5 V cancel out. Nothing is
   assumed about which way the ratio moves with the level: the owner
   records points at known levels (Settings → "Wskaźniki": pusty / rezerwa
   / połowa / pełny — "pełny" right after a refuel to full), stored as
   ``fuel_sender.gauge_points`` ``{name: ratio}`` in config/local.yaml.
   Each point is the MEDIAN of the last :data:`POINT_WINDOW_S` seconds of
   readings (fuel sloshes). At least two points are needed, and the level
   must be strictly monotonic in the ratio (a point that breaks that is
   refused — a wrong button or a sloshing reading). Until then nothing is
   published (the A1 bar keeps the refuel-log estimate).

Both publish ``obd.fuel_level`` (%, the A1 bar's "sensor" source). The
gauge path also publishes ``vehicle.fuel_gauge`` (state for Settings).
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger

log = get_logger("vehicle.fuel_sender")

# Default calibration points: (ADC_value, fuel_percentage)
# Sorted by ADC ascending. Linear interpolation between points.
# Alfa 156 1.9 JTD sender: lower resistance = more fuel = lower ADC
DEFAULT_CALIBRATION = [
    (20, 100),   # Full tank (~7Ω)
    (50, 75),    # 3/4
    (120, 50),   # Half
    (220, 25),   # 1/4
    (360, 5),    # Reserve
    (400, 0),    # Empty / sender disconnected
]

#: Gauge calibration points the owner can record, and their level in %.
#: ``reserve`` = the reserve lamp just came on (fuel_sender.reserve_litres
#: of the tank — computed, see :func:`point_pct`).
GAUGE_POINTS = ("empty", "reserve", "half", "full")
GAUGE_POINTS_CFG = "fuel_sender.gauge_points"
#: Median of this many seconds of readings makes one point.
POINT_WINDOW_S = 30.0
#: ... and it needs at least this many readings (GAUGE: every 2 s).
POINT_MIN_SAMPLES = 5
#: Two points closer than this (ratio) cannot be told apart.
POINT_MIN_GAP = 0.02
RATIO_MIN, RATIO_MAX = 0.0, 1.05
#: A calibration point needs at least this ratio: ~0 means a shorted or
#: disconnected sender wire, not a level (and the loader drops it too).
POINT_RATIO_MIN = 0.01
#: ``obd.fuel_level`` is published again after this long even when the level
#: did not move: the A1 bar treats the sensor value as fresh for 120 s only
#: (parked with the ignition on, a traffic jam, a steady cruise).
REPUBLISH_S = 30.0
#: Exponential smoothing of the gauge ratio (s): the float swings in turns.
GAUGE_TAU_S = 20.0
#: A gauge reading older than this is not used for a point / the state.
GAUGE_FRESH_S = 10.0


def _finite(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def point_pct(name: str, config: Any) -> Optional[float]:
    """Level of a named gauge point in % (``reserve`` from the config's
    tank and reserve litres)."""
    if name == "empty":
        return 0.0
    if name == "half":
        return 50.0
    if name == "full":
        return 100.0
    if name == "reserve":
        from src.trip.fuel_log import reserve_litres, tank_capacity
        tank = tank_capacity(config)
        return round(100.0 * reserve_litres(config, tank) / tank, 1)
    return None


def parse_gauge_points(raw: Any) -> dict:
    """``fuel_sender.gauge_points`` from the config → ``{name: ratio}``
    (unknown names and bad ratios dropped)."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for name in GAUGE_POINTS:
        v = raw.get(name)
        if _finite(v) and POINT_RATIO_MIN <= v <= RATIO_MAX:
            out[name] = round(float(v), 4)
    return out


def gauge_curve(points: dict, config: Any) -> Optional[list]:
    """``{name: ratio}`` → ``[(ratio, pct), …]`` sorted by ratio, or None
    when it cannot be used: fewer than 2 points, two ratios closer than
    :data:`POINT_MIN_GAP`, or a level that is not strictly monotonic in the
    ratio (either direction is fine — the wiring decides it)."""
    pts = []
    for name, ratio in points.items():
        pct = point_pct(name, config)
        if pct is None:
            return None
        pts.append((float(ratio), float(pct)))
    if len(pts) < 2:
        return None
    pts.sort()
    for (r0, p0), (r1, p1) in zip(pts, pts[1:]):
        if r1 - r0 < POINT_MIN_GAP or p0 == p1:
            return None
    rising = pts[1][1] > pts[0][1]
    for (_r0, p0), (_r1, p1) in zip(pts, pts[1:]):
        if (p1 > p0) != rising:
            return None
    return pts


def interpolate(curve: list, x: float) -> float:
    """Piecewise linear, flat outside the points."""
    if x <= curve[0][0]:
        return curve[0][1]
    if x >= curve[-1][0]:
        return curve[-1][1]
    for (x0, y0), (x1, y1) in zip(curve, curve[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return curve[-1][1]


_INSTANCE: Optional["FuelSender"] = None
_INSTANCE_LOCK = threading.Lock()


def get_fuel_sender() -> Optional["FuelSender"]:
    """The running FuelSender (``modules.fuel_sender``), or None."""
    with _INSTANCE_LOCK:
        return _INSTANCE


class FuelSender:
    """Reads the raw fuel ADC (Nano) or the gauge ratio (Pro Micro) and
    publishes a calibrated percentage."""

    def __init__(self, config, event_bus: EventBus,
                 clock: Callable[[], float] = time.monotonic):
        global _INSTANCE
        self._bus = event_bus
        self._config = config
        self._clock = clock
        self._calibration = self._load_calibration(config)
        self._last_pct = -1.0
        self._last_pub_at: Optional[float] = None
        self._smoothed_adc = -1.0
        self._lock = threading.Lock()
        # Pro Micro gauge path
        self._points = parse_gauge_points(
            config.get(GAUGE_POINTS_CFG, None) if config is not None else None)
        self._curve = gauge_curve(self._points, config)
        self._recent: deque = deque(maxlen=64)       # (t, ratio)
        self._ema: Optional[float] = None
        self._ema_t: Optional[float] = None
        self._gauge_pct: Optional[float] = None
        self._published_state: Optional[dict] = None

        self._bus.subscribe("vehicle.fuel_raw", self._on_raw)
        self._bus.subscribe("vehicle.gauge_ratio", self._on_gauge)
        with _INSTANCE_LOCK:
            _INSTANCE = self
        log.info("FuelSender initialized (%d ADC calibration points, gauge points: %s)",
                 len(self._calibration), ", ".join(sorted(self._points)) or "none")

    def _load_calibration(self, config):
        points = config.get("fuel_sender.calibration", None)
        if points and isinstance(points, list):
            try:
                return sorted([(int(p[0]), float(p[1])) for p in points])
            except (ValueError, IndexError, TypeError):
                log.warning("Invalid fuel calibration in config, using defaults")
        return list(DEFAULT_CALIBRATION)

    # ── Nano raw ADC path (unchanged) ─────────────────────────────────────

    def _on_raw(self, topic: str, adc_value: int, ts: float = 0) -> None:
        if not _finite(adc_value) or not 0 <= adc_value <= 1023:
            return
        if self._smoothed_adc < 0:
            self._smoothed_adc = float(adc_value)
        else:
            self._smoothed_adc = self._smoothed_adc * 0.8 + adc_value * 0.2

        pct = self._adc_to_percent(self._smoothed_adc)
        self._publish_pct(pct)
        log.debug("Fuel: ADC=%d smoothed=%.0f → %.1f%%",
                  adc_value, self._smoothed_adc, pct)

    def _publish_pct(self, pct: float) -> None:
        """Publish on a change of more than 0.5 pp, and at least every
        :data:`REPUBLISH_S` with a steady level (keeps the A1 bar on the
        "sensor" source)."""
        pct = max(0.0, min(100.0, pct))
        now = self._clock()
        due = self._last_pub_at is None or not 0 <= now - self._last_pub_at < REPUBLISH_S
        if abs(pct - self._last_pct) > 0.5 or due:
            self._last_pct = pct
            self._last_pub_at = now
            self._bus.publish("obd.fuel_level", round(pct, 1))

    def _adc_to_percent(self, adc: float) -> float:
        cal = self._calibration
        if adc <= cal[0][0]:
            return cal[0][1]
        if adc >= cal[-1][0]:
            return cal[-1][1]
        for i in range(len(cal) - 1):
            a0, p0 = cal[i]
            a1, p1 = cal[i + 1]
            if a0 <= adc <= a1:
                frac = (adc - a0) / (a1 - a0)
                return p0 + frac * (p1 - p0)
        return 0.0

    # ── Pro Micro gauge ratio path ────────────────────────────────────────

    def _on_gauge(self, topic: str, value: Any, ts: float = 0) -> None:
        if not isinstance(value, dict):
            return
        self.update_ratio(value.get("fuel"))

    def update_ratio(self, ratio: Any) -> Optional[float]:
        """One F/V reading; returns the published % or None."""
        if not _finite(ratio) or not RATIO_MIN <= ratio <= RATIO_MAX:
            return None
        now = self._clock()
        with self._lock:
            self._recent.append((now, float(ratio)))
            if self._ema is None or self._ema_t is None:
                self._ema = float(ratio)
            else:
                dt = max(0.0, now - self._ema_t)
                alpha = 1.0 - math.exp(-dt / GAUGE_TAU_S)
                self._ema += (float(ratio) - self._ema) * alpha
            self._ema_t = now
            pct = None
            if self._curve is not None:
                pct = max(0.0, min(100.0, interpolate(self._curve, self._ema)))
                self._gauge_pct = pct
            state = self._state_locked(now)
        if pct is not None:
            self._publish_pct(pct)
        self._publish_state(state)
        return pct

    def _median_locked(self, now: float) -> Optional[float]:
        vals = [r for t, r in self._recent if 0 <= now - t <= POINT_WINDOW_S]
        if len(vals) < POINT_MIN_SAMPLES:
            return None
        return round(statistics.median(vals), 4)

    def record_point(self, name: Any) -> dict:
        """Settings "zapisz punkt": the median of the last 30 s becomes
        point ``name``. Returns ``{ok, error?, points, ratio?}``; the caller
        (web_viewer) saves ``points`` to ``fuel_sender.gauge_points``.
        Errors: bad_point, no_reading, low_ratio (~0: wire shorted /
        disconnected), not_monotonic (the new
        set would be unusable — nothing changes)."""
        if name not in GAUGE_POINTS:
            return {"ok": False, "error": "bad_point"}
        now = self._clock()
        with self._lock:
            ratio = self._median_locked(now)
            if ratio is None:
                return {"ok": False, "error": "no_reading"}
            if ratio < POINT_RATIO_MIN:
                # Shorted / disconnected sender wire: the loader would drop
                # this point after a restart (parse_gauge_points).
                return {"ok": False, "error": "low_ratio", "ratio": ratio}
            points = dict(self._points)
            points[name] = ratio
            if len(points) >= 2 and gauge_curve(points, self._config) is None:
                return {"ok": False, "error": "not_monotonic", "ratio": ratio}
            self._points = points
            self._curve = gauge_curve(points, self._config)
            state = self._state_locked(now)
        log.info("Fuel gauge: point %s = %.4f (%d points)", name, ratio, len(points))
        self._publish_state(state)
        return {"ok": True, "points": dict(points), "ratio": ratio}

    def clear_points(self) -> dict:
        with self._lock:
            self._points = {}
            self._curve = None
            self._gauge_pct = None
            state = self._state_locked(self._clock())
        log.info("Fuel gauge: calibration cleared")
        self._publish_state(state)
        return {"ok": True, "points": {}}

    def _state_locked(self, now: float) -> dict:
        fresh = bool(self._recent) and 0 <= now - self._recent[-1][0] <= GAUGE_FRESH_S
        return {
            "points": dict(self._points),
            "calibrated": self._curve is not None,
            "ratio": round(self._ema, 4) if fresh and self._ema is not None else None,
            "pct": round(self._gauge_pct, 1) if fresh and self._gauge_pct is not None
            else None,
        }

    def state(self) -> dict:
        with self._lock:
            return self._state_locked(self._clock())

    def _publish_state(self, state: dict) -> None:
        if state != self._published_state:
            self._published_state = state
            self._bus.publish("vehicle.fuel_gauge", dict(state))
