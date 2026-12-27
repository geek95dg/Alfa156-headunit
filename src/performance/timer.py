"""Performance timer — 0-100 km/h tracking + boost peak.

The speed comes from the engine ECU (``obd.speed``) while it answers, else
from GPS. Readings arrive about twice a second, so the moments of passing
3 and 100 km/h are interpolated between two of them.
"""

import json
import os
import time
from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger

log = get_logger("performance")


class PerformanceTracker:
    """Tracks 0-100 km/h times and boost peaks."""

    START_KMH, GOAL_KMH = 3.0, 100.0
    #: OBD speed older than this no longer keeps GPS out (s)
    OBD_FRESH_S = 3.0
    #: No reading for this long: the run cannot be timed any more (s)
    GAP_S = 3.0
    HISTORY_FILE = "data/performance_history.json"

    def __init__(self, event_bus):
        self.bus = event_bus
        self._timer_start = 0
        self._timer_running = False
        self._source = "gps"
        self._last = None               # (km/h, time) of the previous reading
        self._peak_boost = 0.0
        self._history = []
        self._load_history()

        self.bus.subscribe("gps.speed", self._on_speed)
        self.bus.subscribe("obd.speed", self._on_speed)
        self.bus.subscribe("obd.boost", self._on_boost)

    def _on_speed(self, topic, speed, ts=None):
        if isinstance(speed, bool) or not isinstance(speed, (int, float)):
            return
        source = "obd" if topic == "obd.speed" else "gps"
        now = time.time()
        if source != self._source:
            if source == "gps" and self._last is not None \
                    and now - self._last[1] <= self.OBD_FRESH_S:
                return
            # Never one run from two speedometers
            self._source, self._last = source, None
            if self._timer_running:
                self._timer_running = False
                self.bus.publish("performance.timer_running", False)
        before, self._last = self._last, (speed, now)
        if before is None:
            return
        if now - before[1] > self.GAP_S:        # nobody saw what happened meanwhile
            if self._timer_running:
                self._timer_running = False
                self.bus.publish("performance.timer_running", False)
            return

        def passed(limit):
            """When the car passed ``limit`` between the last two readings."""
            share = (limit - before[0]) / (speed - before[0]) if speed != before[0] else 1.0
            return before[1] + share * (now - before[1])

        if not self._timer_running and before[0] < self.START_KMH <= speed < self.GOAL_KMH:
            self._timer_running = True
            self._timer_start = passed(self.START_KMH)
            self.bus.publish("performance.timer_running", True)
            log.info("0-100 timer started")

        if self._timer_running and speed >= self.GOAL_KMH:
            elapsed = round(passed(self.GOAL_KMH) - self._timer_start, 1)
            self._timer_running = False
            self.bus.publish("performance.timer_running", False)
            self.bus.publish("performance.timer_source", source)
            self.bus.publish("performance.timer_result", elapsed)
            self._history.append({"time": elapsed, "ts": time.time()})
            self._history = self._history[-10:]  # Keep last 10
            self._save_history()
            log.info("0-100 result: %.1fs", elapsed)

        if self._timer_running and speed < 2:
            self._timer_running = False
            self.bus.publish("performance.timer_running", False)

    def _on_boost(self, topic, boost, ts):
        if boost > self._peak_boost:
            self._peak_boost = boost
            self.bus.publish("performance.boost_peak", self._peak_boost)

    def _load_history(self):
        try:
            if os.path.exists(self.HISTORY_FILE):
                with open(self.HISTORY_FILE) as f:
                    self._history = json.load(f)
        except Exception:
            self._history = []

    def _save_history(self):
        # Atomic: the result is saved right after a run, i.e. while driving,
        # when a power cut is most likely.
        try:
            atomic_write_json(self.HISTORY_FILE, self._history)
        except Exception as e:
            log.debug("Performance history save failed: %s", e)


def start_performance(config, event_bus, hal=None, **kwargs):
    """Module registry entry point."""
    tracker = PerformanceTracker(event_bus)
    log.info("Performance tracker started")
    return tracker
