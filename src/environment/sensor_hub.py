"""Outside temperature from the DS18B20 on Arduino Nano #2 (sensor_hub).

The Nano sends ``TEMP:4.2`` every 5 s; src/input/arduino_serial.py (module
``input``) publishes it untouched as ``vehicle.ext_temp_raw``. This bridge
checks the number and publishes ``env.temperature`` — the topic the top bar,
the A1 tile and the coolant-gauge calibration already prefer over the weather
temperature. When the readings stop, the consumers fall back to the weather
on their own (``EXT_TEMP_SENSOR_FRESH_S`` in src/dashboard/web_viewer.py).

Dropped readings:

* outside −50…60 °C, not a finite number;
* exactly 85.0 °C — the DS18B20's power-on value, sent when the sensor lost
  its supply for a moment (a loose plug), never a real outside temperature;
* a jump of more than :data:`MAX_JUMP_C` against a recent reading, until the
  next reading confirms it (one disturbed 1-Wire frame must not flash −30 °C).
"""

import math
import threading
import time
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger

log = get_logger("environment.sensor_hub")

RAW_TOPIC = "vehicle.ext_temp_raw"
TEMP_MIN_C = -50.0
TEMP_MAX_C = 60.0
POWER_ON_C = 85.0
MAX_JUMP_C = 8.0          # against the last accepted reading
CONFIRM_C = 2.0           # two readings this close confirm a jump
RECENT_S = 60.0           # an older reading no longer judges a new one
NO_DATA_WARN_S = 60.0     # nothing this long after the start = say it once


class SensorHubTemperature:
    """``vehicle.ext_temp_raw`` → ``env.temperature`` (°C, one decimal)."""

    def __init__(self, event_bus: EventBus,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._bus = event_bus
        self._clock = clock
        self._last: Optional[float] = None
        self._last_at = 0.0
        self._pending: Optional[float] = None
        self._timer: Optional[threading.Timer] = None

    def start(self) -> None:
        self._bus.subscribe(RAW_TOPIC, self._on_raw)
        self._timer = threading.Timer(NO_DATA_WARN_S, self.warn_if_silent)
        self._timer.daemon = True
        self._timer.start()

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._bus.unsubscribe(RAW_TOPIC, self._on_raw)

    def warn_if_silent(self) -> None:
        """The one line that tells the owner where to look."""
        if self._last is None:
            log.warning("Temperatura zewnętrzna: brak odczytu z DS18B20 — sprawdź "
                        "arduino.sensor_hub_port i czy Nano #2 wysyła TEMP:")

    def _on_raw(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) \
                or not TEMP_MIN_C <= value <= TEMP_MAX_C or value == POWER_ON_C:
            return
        now = self._clock()
        if self._last is not None and now - self._last_at <= RECENT_S \
                and abs(value - self._last) > MAX_JUMP_C:
            if self._pending is None or abs(value - self._pending) > CONFIRM_C:
                self._pending = float(value)
                return
        if self._last is None:
            log.info("Temperatura zewnętrzna: czujnik działa, %.1f °C", value)
        self._pending = None
        self._last = float(value)
        self._last_at = now
        self._bus.publish("env.temperature", round(self._last, 1))
