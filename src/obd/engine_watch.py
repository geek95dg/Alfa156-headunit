"""Engine readings that are out of the ordinary (``modules.engine_watch``).

Listens to what the engine ECU says over K-Line (``obd.*``) and warns with a
toast and a spoken message (``voice.announce``, category ``system``) when a
value is wrong for long enough to be a fault and not a moment of driving:

=================  =========================================================
``coolant_hot``    coolant above ``a1_gauges.coolant.hot_above_c`` (105 °C)
``coolant_warm``   coolant above ``a1_gauges.coolant.warn_above_c`` (100 °C)
``coolant_cold``   still below 70 °C after 20 minutes at 40 km/h or more
``charging_low``   below 13 V with the engine running
``charging_high``  above 15 V
``boost_low``      0.3 bar less boost than the ECU asks for, under load
``boost_high``     0.3 bar more than it asks for
``rail``           fuel pressure away from the one the ECU asks for
``air_low``        much less air than the ECU asks for. More air is not a
                   fault here: a blocked EGR valve does just that
``dtc``            a trouble code that was not there before
=================  =========================================================

The limits are common sense for the 1.9 JTD, not Bosch's own numbers.

Trouble codes are read shortly after the link comes up and then every
:data:`DTC_EVERY_S`. The codes found by the very first read, those left right
after "Skasuj błędy" and those in ``engine_watch.ignore_codes`` (the EGR ones)
are not announced; the known ones are kept in ``engine_watch.state_path``.

Publishes ``engine.alerts``: the list of what is wrong now, ``{key, severity,
title, desc}``, for the Service screen. Empty once the link is gone.
"""

from __future__ import annotations

import json
import math
import threading
import time
from typing import Any, Callable, Iterable, Optional

from src.audio import announce_api
from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger
from src.core.notifications import publish_notification

log = get_logger("obd.watch")

TOPIC = "engine.alerts"
#: Readings older than this are not compared with a new one.
FRESH_S = 5.0
RAIL_FRESH_S = 10.0         # both are slow values, read one after the other
#: Silence this long = a new session with the ECU.
SESSION_GAP_S = 30.0
#: A fault must be gone this long before its warning is taken back.
CLEAR_S = 20.0
#: The same warning again: at most this often.
REPEAT_S = {"danger": 300.0, "warning": 1800.0}

RUNNING_RPM = 600.0
#: After the start the glow plugs and the battery take what they need.
CHARGE_AFTER_S = 120.0
CHARGE_LOW_V, CHARGE_HIGH_V = 13.0, 15.0
COLD_BELOW_C, COLD_AFTER_S, COLD_KMH = 70.0, 1200.0, 40.0
BOOST_OFF_BAR, BOOST_ASKED_BAR = 0.3, 0.5
RAIL_OFF, RAIL_OFF_BAR = 0.25, 80.0
AIR_SHARE = 0.65
#: Slow values: this many wrong readings in a row.
HITS = 5
DTC_FIRST_S, DTC_EVERY_S = 20.0, 900.0
DEFAULT_IGNORED = ("P0400", "P0401", "P0402", "P0403", "P0404")

#: key → (severity, icon, title, what to do, what to say)
TEXTS: dict[str, tuple[str, str, str, str, str]] = {
    "coolant_hot": ("danger", "device_thermostat", "Silnik się przegrzewa",
                    "Zatrzymaj się bezpiecznie i zgaś silnik.",
                    "Uwaga, silnik się przegrzewa. Zatrzymaj się bezpiecznie i zgaś silnik."),
    "coolant_warm": ("warning", "device_thermostat", "Wysoka temperatura silnika",
                     "Zwolnij i obserwuj temperaturę.",
                     "Wysoka temperatura silnika. Zwolnij i obserwuj wskaźnik."),
    "coolant_cold": ("warning", "ac_unit", "Silnik się nie dogrzewa",
                     "Po 20 minutach jazdy nadal poniżej 70 °C. Sprawdź termostat.",
                     "Silnik się nie dogrzewa. Sprawdź termostat."),
    "charging_low": ("warning", "battery_alert", "Słabe ładowanie",
                     "Sprawdź alternator, pasek i akumulator.",
                     "Słabe ładowanie akumulatora. Sprawdź alternator."),
    "charging_high": ("danger", "battery_alert", "Za wysokie napięcie ładowania",
                      "Regulator alternatora. Może uszkodzić elektronikę.",
                      "Uwaga, za wysokie napięcie ładowania. Sprawdź alternator."),
    "boost_low": ("warning", "speed", "Za niskie doładowanie",
                  "Mniej, niż chce sterownik. Sprawdź dolot, wężyki i turbinę.",
                  "Za niskie doładowanie. Sprawdź dolot i turbinę."),
    "boost_high": ("danger", "speed", "Za wysokie doładowanie",
                   "Odpuść gaz. Sprawdź sterowanie turbiną.",
                   "Uwaga, za wysokie doładowanie. Odpuść gaz."),
    "rail": ("warning", "local_gas_station", "Ciśnienie paliwa poza normą",
             "Różni się od zadanego. Sprawdź filtr paliwa i regulator ciśnienia.",
             "Ciśnienie paliwa poza normą. Sprawdź filtr paliwa."),
    "air_low": ("warning", "air", "Za mało powietrza w dolocie",
                "Sprawdź filtr powietrza, przepływomierz i szczelność dolotu.",
                "Za mało powietrza w dolocie. Sprawdź filtr powietrza i przepływomierz."),
}


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


class _Rule:
    """How long one thing has been wrong."""

    def __init__(self) -> None:
        self.bad_since: Optional[float] = None
        self.ok_since: Optional[float] = None
        self.seen: Optional[float] = None
        self.hits = 0


class EngineWatch:
    def __init__(self, event_bus: Any, config: Any = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.bus = event_bus
        self._clock = clock
        cfg = (lambda k, d: config.get(k, d)) if config is not None else (lambda k, d: d)
        self.state_path = str(cfg("engine_watch.state_path", "data/engine_watch.json"))
        ignored = cfg("engine_watch.ignore_codes", list(DEFAULT_IGNORED))
        self.ignored = {str(c).upper() for c in ignored} if isinstance(ignored, list) \
            else set(DEFAULT_IGNORED)
        warm = _finite(cfg("a1_gauges.coolant.warn_above_c", 100))
        hot = _finite(cfg("a1_gauges.coolant.hot_above_c", 105))
        self.warm_c, self.hot_c = (warm, hot) if warm and hot and 80 <= warm < hot <= 130 \
            else (100.0, 105.0)
        self._lock = threading.Lock()
        self._last: dict[str, tuple[float, float]] = {}     # topic → value, time
        self._said: dict[str, float] = {}                   # key → time of the last message
        self._active: dict[str, dict] = {}
        self._known: Optional[set] = self._load()           # None = never read
        self._baseline = False      # the next codes are what is left after clearing
        self._new_session(None)

    # ── state ────────────────────────────────────────────────────────────

    def _new_session(self, now: Optional[float]) -> None:
        self._last.clear()
        self._rules: dict[str, _Rule] = {}
        self._running_since: Optional[float] = None
        self._driven_s = 0.0
        self._rpm_at = now
        self._next_dtc = None if now is None else now + DTC_FIRST_S

    def _load(self) -> Optional[set]:
        try:
            with open(self.state_path, encoding="utf-8") as f:
                codes = json.load(f)["codes"]
            return {str(c) for c in codes} if isinstance(codes, list) else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("Lista znanych kodów nieczytelna (%s) — zaczynam od nowa", e)
            return None

    def _fresh(self, topic: str, now: float, age: float = FRESH_S) -> Optional[float]:
        value = self._last.get(topic)
        return value[0] if value is not None and now - value[1] <= age else None

    # ── rules ────────────────────────────────────────────────────────────

    def _judge(self, out: list, key: str, bad: bool, now: float, *, hold: float = 0.0,
               hits: int = 1, gap: float = 30.0, latch: bool = False, value: str = "") -> None:
        """One verdict. ``latch``: the warning stays until the link is gone
        (a fault that shows only under load)."""
        rule = self._rules.setdefault(key, _Rule())
        if hold and rule.seen is not None and now - rule.seen > gap:
            rule.bad_since, rule.hits = None, 0
        rule.seen = now
        if not bad:
            rule.bad_since, rule.hits = None, 0
            if key in self._active and not latch:
                rule.ok_since = now if rule.ok_since is None else rule.ok_since
                if now - rule.ok_since >= CLEAR_S:
                    del self._active[key]
                    out.append(None)
            return
        rule.ok_since = None
        rule.bad_since = now if rule.bad_since is None else rule.bad_since
        rule.hits += 1
        if now - rule.bad_since >= hold and rule.hits >= hits:
            severity, icon, title, desc, spoken = TEXTS[key]
            self._raise(out, key, severity, icon, title + (f": {value}" if value else ""),
                        desc, spoken, now)

    def _raise(self, out: list, key: str, severity: str, icon: str, title: str, desc: str,
               spoken: str, now: float) -> None:
        entry = {"key": key, "severity": severity, "title": title, "desc": desc}
        new = key not in self._active
        self._active[key] = entry
        said = self._said.get(key)
        # A danger that lasts is said again; a warning only when it comes back
        if (new or severity == "danger") and (said is None or now - said >= REPEAT_S[severity]):
            self._said[key] = now
            out.append({**entry, "icon": icon, "spoken": spoken})
        elif new:
            out.append(None)

    def _check(self, topic: str, value: float, now: float, out: list) -> None:
        rpm = self._fresh("obd.rpm", now) or 0.0
        running = self._running_since is not None
        if topic == "obd.coolant_temp":
            shown = f"{value:.0f} °C"
            self._judge(out, "coolant_hot", value > self.hot_c, now, hold=5, value=shown)
            self._judge(out, "coolant_warm", self.warm_c < value <= self.hot_c, now, hold=30,
                        value=shown)
            self._judge(out, "coolant_cold",
                        value < COLD_BELOW_C and self._driven_s >= COLD_AFTER_S, now, value=shown)
        elif topic == "obd.battery_voltage":
            charging = running and now - self._running_since >= CHARGE_AFTER_S
            shown = f"{value:.1f} V".replace(".", ",")
            self._judge(out, "charging_low", charging and value < CHARGE_LOW_V, now, hold=60,
                        value=shown)
            self._judge(out, "charging_high", running and value > CHARGE_HIGH_V, now, hold=20,
                        value=shown)
        elif topic == "obd.boost":
            asked = self._fresh("obd.boost_wanted", now)
            if asked is None:
                return
            self._judge(out, "boost_low", rpm >= 2000 and asked >= BOOST_ASKED_BAR
                        and value < asked - BOOST_OFF_BAR, now, hold=4, gap=3, latch=True)
            self._judge(out, "boost_high", rpm >= 1500 and value > asked + BOOST_OFF_BAR, now,
                        hold=4, gap=3, latch=True)
        elif topic == "obd.rail_pressure" and running:
            asked = self._fresh("obd.rail_wanted", now, RAIL_FRESH_S)
            if asked:
                self._judge(out, "rail", abs(value - asked) > max(RAIL_OFF * asked, RAIL_OFF_BAR),
                            now, hits=HITS, latch=True)
        elif topic == "obd.air_mass" and rpm >= 1800:
            asked = self._fresh("obd.air_wanted", now, RAIL_FRESH_S)
            if asked:
                self._judge(out, "air_low", value < AIR_SHARE * asked, now, hits=HITS, latch=True)

    # ── events ───────────────────────────────────────────────────────────

    def _on_value(self, topic: str, value: Any, ts: Any = None) -> None:
        number = _finite(value)
        if number is None:
            return
        now = self._clock()
        out: list = []
        read_codes = False
        with self._lock:
            before = self._last.get(topic)
            if topic == "obd.rpm":
                if self._rpm_at is None or now - self._rpm_at > SESSION_GAP_S:
                    self._new_session(now)
                self._rpm_at = now
                if number < RUNNING_RPM:
                    self._running_since = None
                elif self._running_since is None:
                    self._running_since = now
                if self._next_dtc is not None and now >= self._next_dtc:
                    self._next_dtc = now + DTC_EVERY_S
                    read_codes = True
            elif topic == "obd.speed" and before is not None and number >= COLD_KMH \
                    and self._running_since is not None:
                self._driven_s += min(now - before[1], FRESH_S)
            self._last[topic] = (number, now)
            self._check(topic, number, now, out)
            alerts = list(self._active.values())
        if read_codes:
            self.bus.publish("obd.dtc.read_request", True)
        self._tell(out, alerts)

    def _on_fuel_rate(self, topic: str, value: Any, ts: Any = None) -> None:
        """None = the reader lost the ECU: nothing is known any more."""
        if value is not None:
            return
        with self._lock:
            had, self._active = bool(self._active), {}
            self._new_session(None)
        if had:
            self.bus.publish(TOPIC, [])

    def _on_cleared(self, topic: str, value: Any, ts: Any = None) -> None:
        with self._lock:
            self._baseline = self._baseline or value is True

    def _on_codes(self, topic: str, value: Any, ts: Any = None) -> None:
        if not isinstance(value, list):
            return                      # the ECU did not answer
        found = {c["code"]: c for c in value if isinstance(c, dict)
                 and isinstance(c.get("code"), str) and c.get("state") != "pending"}
        now = self._clock()
        out: list = []
        with self._lock:
            silent = self._known is None or self._baseline
            new = [] if silent else sorted(set(found) - self._known - self.ignored)
            changed = self._known != set(found)
            self._known, self._baseline = set(found), False
            for key in [k for k in self._active if k.startswith("dtc:") and k[4:] not in found]:
                del self._active[key]
                out.append(None)
            for code in new:
                name = str(found[code].get("name") or code)
                self._raise(out, f"dtc:{code}", "warning", "car_crash",
                            f"Nowy błąd silnika {code}", name,
                            f"Nowy błąd silnika. {name}. Szczegóły na ekranie Serwis.", now)
            alerts = list(self._active.values())
        if changed:
            try:
                atomic_write_json(self.state_path, {"codes": sorted(found)}, mode=0o600)
            except OSError as e:
                log.warning("Lista znanych kodów niezapisana: %s", e)
        self._tell(out, alerts)

    def _tell(self, out: Iterable[Optional[dict]], alerts: list) -> None:
        """``out``: messages to give, None = only the list changed."""
        out = list(out)
        if not out:
            return
        self.bus.publish(TOPIC, alerts)
        for a in filter(None, out):
            log.warning("Ostrzeżenie: %s (%s)", a["title"], a["desc"])
            publish_notification(self.bus, a["title"], a["desc"], severity=a["severity"],
                                 icon=a["icon"], ttl=10, key=f"engine_{a['key']}")
            announce_api.request_announcement(
                self.bus, "system", a["spoken"], key=f"engine_{a['key']}",
                priority="high" if a["severity"] == "danger" else "normal", ttl_s=60)

    # ── lifecycle ────────────────────────────────────────────────────────

    def _topics(self) -> dict[str, Callable]:
        values = ("obd.rpm", "obd.speed", "obd.coolant_temp", "obd.battery_voltage",
                  "obd.boost", "obd.boost_wanted", "obd.rail_pressure", "obd.rail_wanted",
                  "obd.air_mass", "obd.air_wanted")
        return {**{t: self._on_value for t in values}, "obd.fuel_rate": self._on_fuel_rate,
                "obd.dtc.codes": self._on_codes, "obd.dtc.cleared": self._on_cleared}

    def start(self) -> None:
        for topic, handler in self._topics().items():
            self.bus.subscribe(topic, handler)
        log.info("Nadzór parametrów silnika włączony")

    def stop(self) -> None:
        for topic, handler in self._topics().items():
            self.bus.unsubscribe(topic, handler)


def start_engine_watch(config=None, event_bus=None, hal=None, **kwargs):
    watch = EngineWatch(event_bus, config)
    watch.start()
    return watch
