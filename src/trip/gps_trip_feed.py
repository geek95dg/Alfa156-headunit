"""Komputer podróży (tryb ``--frontend``): ze sterownika silnika, inaczej z GPS.

Ekran trasy (A3) czyta ``trip.distance``, ``trip.avg_speed``,
``trip.time_str``, ``trip.avg_consumption`` i ``trip.estimated_range``, a
w trybie frontend publikuje je tylko ten moduł.

Źródła, najlepsze pierwsze:
* sterownik silnika po K-Line (src/obd/): dystans to PRZYROST
  ``obd.odometer`` (sam stan różni się od zegarów i cofa się co 4 km,
  src/obd/ecu_odometer.py), prędkość ``obd.speed``,
  paliwo ``obd.fuel_used`` / ``obd.fuel_rate`` (z dawki wtrysku), poprawione
  o ``ecu_fuel_factor`` i ``ecu_factor`` z dziennika tankowań. Działa bez GPS;
* GPS (``gps.position``), gdy sterownik milczy dłużej niż :data:`ECU_FRESH_S`.
  Kilometry policzone z GPS w przerwie są odejmowane od przyrostu licznika
  po powrocie sterownika, więc nic nie liczy się dwa razy;
* średnie spalanie bez sterownika (i przez pierwszy kilometr) oraz zasięg:
  dziennik tankowań (``fuel.stats``, src/trip/fuel_log.py).
Czego nikt nie zmierzył, to ``None`` (ekran pokazuje „—”): zmyślona liczba
byłaby gorsza niż kreska.

Jazda:
* zaczyna się, gdy prędkość przekroczy ``tracking.trip_start_kmh`` (5 km/h),
  a poprzednia jazda stała dłużej niż :data:`NEW_TRIP_AFTER_S` (postój na
  światłach czy na stacji nie zaczyna nowej jazdy);
* dystans to suma odcinków między pozycjami; odcinek z prędkością
  wynikającą > :data:`MAX_JUMP_KMH` (skok pozycji) albo po przerwie
  > :data:`MAX_GAP_S` (tunel, brak GPS) nie jest liczony, a drobne
  przesunięcia na postoju (dryf GPS) też nie;
* czas to czas od startu jazdy (z krótkimi postojami); po długim postoju
  zatrzymuje się na chwili zaparkowania i jazda czeka na następną;
* średnia prędkość = dystans / czas.

Auto testowe nie ma zasilania buforowanego, więc każde zgaszenie silnika
restartuje BCM — nowa jazda zaczyna się wtedy sama.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Optional

from src.core.logger import get_logger
from src.obd.ecu_odometer import EcuOdometer

log = get_logger("trip.gps_feed")

#: Parked longer than this → the next drive is a new trip.
NEW_TRIP_AFTER_S = 600.0
#: A segment faster than this is a GPS jump, not driving.
MAX_JUMP_KMH = 250.0
#: Positions further apart in time: the path between is unknown.
MAX_GAP_S = 120.0
#: Below the stop speed, moves shorter than this are GPS drift (km).
DRIFT_KM = 0.03
#: trip.* at most this often (positions come at 1–2 Hz).
PUBLISH_EVERY_S = 1.0
#: The engine ECU counts as silent after this long; GPS takes over then.
ECU_FRESH_S = 15.0
#: Odometer growth beyond what the time allows plus this (km) is an error.
ODO_SLACK_KM = 0.3
#: The trip's own average needs this much road with a known fuel flow (km).
MIN_AVG_KM = 1.0
#: Slower than this, l/100 km means nothing (idling): no instant value.
MIN_INSTANT_KMH = 5.0
#: The driving style follows the consumption of about the last half minute on
#: the move: the instant value itself jumps between 0 and 20 with the pedal.
STYLE_WINDOW_S = 30.0
STYLE_MIN_KM = 0.1


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):     # 400-digit int from the bus
        return None
    return value if math.isfinite(value) else None


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))


def format_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


class GpsTripFeed:
    """Publishes the current trip's ``trip.*`` (see the module docstring)."""

    def __init__(self, event_bus, config=None,
                 clock: Callable[[], float] = time.monotonic):
        self.bus = event_bus
        cfg = (lambda k, d: config.get(k, d)) if config is not None else (lambda k, d: d)
        start = _finite(cfg("tracking.trip_start_kmh", 5))
        stop = _finite(cfg("tracking.trip_end_kmh", 2))
        self.start_kmh = start if start is not None and 0 < start < 50 else 5.0
        self.stop_kmh = stop if stop is not None and 0 <= stop < self.start_kmh else 2.0
        self._clock = clock
        self._lock = threading.Lock()
        self._started: Optional[float] = None     # monotonic start of the trip
        self._parked_since: Optional[float] = None
        self._last: Optional[tuple[float, float, float]] = None   # lat, lon, t
        self.distance_km = 0.0
        self._last_publish: Optional[float] = None
        self._l100: Optional[float] = None
        self._range: Optional[float] = None
        # Engine ECU
        self._speed: Optional[tuple[float, float]] = None       # km/h, time
        self._rate: Optional[tuple[float, float]] = None        # l/h, time
        self._odo: Optional[tuple[float, float]] = None         # km, time
        self._road = EcuOdometer()
        self._gps_since_odo = 0.0       # km GPS added after that reading
        self._used: Optional[float] = None                      # last obd.fuel_used
        self._fuel_l = 0.0              # burnt on this trip
        self._fuel_new = 0.0            # part of it since the last odometer step
        self._avg_l = self._avg_km = 0.0    # road with a known flow
        self._km_factor = self._fuel_factor = 1.0
        self._style_l = self._style_km = 0.0        # fading sums, see _follow_style
        self._style_at: Optional[float] = None

    def start(self) -> None:
        self.bus.subscribe("gps.position", self._on_position)
        self.bus.subscribe("fuel.stats", self._on_fuel_stats)
        for topic, handler in self._ecu_topics().items():
            self.bus.subscribe(topic, handler)
        last = self.bus.get_last("fuel.stats")
        if last is not None:
            self._take_fuel(last[0])
        self._publish(force=True)

    def stop(self) -> None:
        self.bus.unsubscribe("gps.position", self._on_position)
        self.bus.unsubscribe("fuel.stats", self._on_fuel_stats)
        for topic, handler in self._ecu_topics().items():
            self.bus.unsubscribe(topic, handler)

    def _ecu_topics(self) -> dict[str, Callable]:
        return {"obd.odometer": self._on_odometer, "obd.speed": self._on_speed,
                "obd.fuel_used": self._on_fuel_used, "obd.fuel_rate": self._on_fuel_rate}

    # ── inputs ───────────────────────────────────────────────────────────

    def _take_fuel(self, stats: Any) -> None:
        if not isinstance(stats, dict):
            return
        # The log's effective consumption (measured, else the driver's
        # manual value); older payloads without it: overall, then last.
        avg = _finite(stats.get("avg_l100_effective"))
        if avg is None:
            avg = _finite(stats.get("avg_l100_overall"))
        if avg is None:
            avg = _finite(stats.get("avg_l100_last"))
        rng = _finite(stats.get("est_range_km"))
        km_factor = _finite(stats.get("ecu_factor"))
        fuel_factor = _finite(stats.get("ecu_fuel_factor"))
        with self._lock:
            self._l100 = round(avg, 1) if avg is not None and 0 < avg < 100 else None
            self._range = round(rng) if rng is not None and 0 <= rng < 5000 else None
            if km_factor is not None and 0.5 <= km_factor <= 2.0:
                self._km_factor = km_factor
            if fuel_factor is not None and 0.5 <= fuel_factor <= 2.0:
                self._fuel_factor = fuel_factor

    def _on_odometer(self, topic, value, ts=None) -> None:
        km = _finite(value)
        if km is None or km < 0:
            return
        now = self._clock()
        with self._lock:
            before, self._odo = self._odo, (km, now)
            step = self._road.step(km)
            gps_km, self._gps_since_odo = self._gps_since_odo, 0.0
            if before is None:
                self._fuel_new = 0.0
                return
            dt = now - before[1]
            if step == 0 and dt <= ECU_FRESH_S:
                self._gps_since_odo = gps_km
                return
            if step > ODO_SLACK_KM + MAX_JUMP_KMH * dt / 3600.0:
                self._fuel_new = 0.0
                return
            step *= self._km_factor
            if self._started is None or self._ended(now):
                return                  # not driving; the fuel waits for the trip
            self.distance_km += max(0.0, step - gps_km)
            if dt <= ECU_FRESH_S and self._used is not None:
                self._avg_km += step
                self._avg_l += self._fuel_new
            self._fuel_new = 0.0
        self._publish()

    def _on_speed(self, topic, value, ts=None) -> None:
        v = _finite(value)
        if v is None or not 0 <= v < MAX_JUMP_KMH:
            return
        now = self._clock()
        with self._lock:
            self._speed = (v, now)
            self._motion(now, v)
        self._publish()

    def _on_fuel_used(self, topic, value, ts=None) -> None:
        litres = _finite(value)
        if litres is None or litres < 0:
            return
        now = self._clock()
        with self._lock:
            before, self._used = self._used, litres
            # A parked car's fuel belongs to no trip; warming up before the
            # first one does count. A lower value = the reader started anew.
            if before is not None and litres > before and not self._ended(now):
                self._fuel_l += litres - before
                self._fuel_new += litres - before

    def _on_fuel_rate(self, topic, value, ts=None) -> None:
        rate = _finite(value)
        with self._lock:
            now = self._clock()
            self._rate = (rate, now) if rate is not None and rate >= 0 else None
            self._follow_style(now)
        self._publish(force=rate is None)       # gone: the screen must not keep it

    def _follow_style(self, now: float) -> None:
        """Add the newest flow to the fading sums; standing still changes nothing."""
        before, self._style_at = self._style_at, now
        if self._rate is None:
            self._style_l = self._style_km = 0.0
            self._style_at = None
            return
        speed = self._ecu(self._speed, now)
        if before is None or speed is None or speed < MIN_INSTANT_KMH or now - before > 5.0:
            return
        dt = now - before
        keep = math.exp(-dt / STYLE_WINDOW_S)
        self._style_l = self._style_l * keep + self._rate[0] * dt / 3600.0
        self._style_km = self._style_km * keep + speed * dt / 3600.0

    def _ecu(self, reading: Optional[tuple[float, float]], now: float) -> Optional[float]:
        """The value of a reading that is still fresh, else None."""
        return reading[0] if reading is not None and now - reading[1] <= ECU_FRESH_S else None

    def _motion(self, now: float, v: Optional[float]) -> bool:
        """Start / park / end the trip at speed ``v``; True = a new trip."""
        new = False
        if v is not None and v > self.start_kmh:
            if self._started is None or self._ended(now):
                if self._started is not None:
                    self._fuel_l = self._fuel_new = 0.0
                self._started = now
                self.distance_km = self._avg_l = self._avg_km = 0.0
                new = True
                log.info("Nowa jazda")
            self._parked_since = None
        elif v is not None and v <= self.stop_kmh and self._started is not None \
                and self._parked_since is None:
            self._parked_since = now
        return new

    def _on_fuel_stats(self, topic, value, ts=None) -> None:
        self._take_fuel(value)
        self._publish(force=True)

    def _on_position(self, topic, pos, ts=None) -> None:
        if not isinstance(pos, dict) or pos.get("fix") is False:
            return
        lat, lon = _finite(pos.get("lat")), _finite(pos.get("lon"))
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180 \
                or (lat == 0.0 and lon == 0.0):
            return
        now = self._clock()
        speed = _finite(pos.get("speed"))
        with self._lock:
            seg_km, implied = 0.0, None
            if self._last is not None:
                dt = now - self._last[2]
                if dt > 0:
                    seg_km = _haversine_km(self._last[0], self._last[1], lat, lon)
                    implied = seg_km / (dt / 3600.0)
                    if dt > MAX_GAP_S or implied > MAX_JUMP_KMH:
                        seg_km = 0.0
                else:
                    seg_km = 0.0
            v = speed if speed is not None else implied
            stopped = v is not None and v <= self.stop_kmh
            # The ECU's speed decides while it is known: no drift, no lost fix
            if self._ecu(self._speed, now) is None and self._motion(now, v):
                seg_km = 0.0               # the first segment belongs to the stop
            if self._started is not None and not self._ended(now) \
                    and self._ecu(self._odo, now) is None:
                if not (stopped and seg_km < DRIFT_KM):
                    self.distance_km += seg_km
                    self._gps_since_odo += seg_km
            self._last = (lat, lon, now)
        self._publish()

    def _ended(self, now: float) -> bool:
        return self._parked_since is not None and now - self._parked_since >= NEW_TRIP_AFTER_S

    # ── output ───────────────────────────────────────────────────────────

    def snapshot(self) -> dict:
        now = self._clock()
        with self._lock:
            if self._started is None:
                elapsed = 0.0
            elif self._ended(now):
                elapsed = self._parked_since - self._started
            else:
                elapsed = now - self._started
            dist = self.distance_km
            avg = dist / (elapsed / 3600.0) if elapsed >= 60 else 0.0
            rate, speed = self._ecu(self._rate, now), self._ecu(self._speed, now)
            if rate is not None:
                rate *= self._fuel_factor
            instant = rate / speed * 100.0 if rate is not None and speed is not None \
                and speed >= MIN_INSTANT_KMH else None
            measured = self._avg_km >= MIN_AVG_KM
            l100 = round(self._avg_l * self._fuel_factor / self._avg_km * 100.0, 1) \
                if measured else self._l100
            return {"distance": round(dist, 2), "avg_speed": round(avg, 1),
                    "time_str": format_duration(elapsed),
                    "avg_consumption": l100, "estimated_range": self._range,
                    "avg_source": "ecu" if measured else "log" if l100 is not None else None,
                    "fuel_used": round(self._fuel_l * self._fuel_factor, 2)
                    if self._used is not None else None,
                    "instant_consumption": round(min(instant, 99.9), 1)
                    if instant is not None else None,
                    "style_l100": round(min(self._style_l * self._fuel_factor
                                            / self._style_km * 100.0, 99.9), 1)
                    if self._style_km >= STYLE_MIN_KM else None,
                    "fuel_rate": round(rate, 1) if rate is not None else None}

    def _publish(self, force: bool = False) -> None:
        now = self._clock()
        if not force and self._last_publish is not None \
                and 0 <= now - self._last_publish < PUBLISH_EVERY_S:
            return
        self._last_publish = now
        snap = self.snapshot()
        for key, value in snap.items():
            self.bus.publish(f"trip.{key}", value)
