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
``boost_high``     0.3 bar more than it asks for, under load. With the foot
                   off the gas the ECU asks for nothing and what is left in
                   the pipes is not a fault
``rail``           fuel pressure away from the one the ECU asks for
``dtc``            a trouble code that was not there before
=================  =========================================================

The limits are common sense for the 1.9 JTD, not Bosch's own numbers.

Air mass is not compared: at a healthy warm idle this ECU reports 280 asked
(21 3A) against 51.5 measured (21 3B), and MES shows the same two numbers, so
they are not in the same unit.

The driver can switch a warning off (``set_muted``, from the toast or the
Service screen): it is then neither shown nor spoken until switched on again.
The choice is kept in ``state_path``. ``coolant_hot`` cannot be switched off.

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
import re
import threading
import time
from typing import Any, Callable, Iterable, Optional

from src.audio import announce_api
from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger
from src.core.notifications import publish_notification

log = get_logger("obd.watch")

TOPIC = "engine.alerts"
INTERNALS_TOPIC = "engine_watch._internals"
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
}
#: Ignoring this one costs the engine.
ALWAYS_ON = frozenset({"coolant_hot"})
_DTC_KEY_RE = re.compile(r"dtc:[PCBU][0-9A-F]{4}")


def can_mute(key: Any) -> bool:
    return isinstance(key, str) and key not in ALWAYS_ON \
        and (key in TEXTS or _DTC_KEY_RE.fullmatch(key) is not None)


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
        #: Codes seen before (None = never read) and the warnings switched off
        self._known: Optional[set]
        self._known, self._muted = self._load()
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

    def _load(self) -> tuple[Optional[set], set]:
        try:
            with open(self.state_path, encoding="utf-8") as f:
                state = json.load(f)
            codes, muted = state.get("codes"), state.get("muted")
        except FileNotFoundError:
            return None, set()
        except (OSError, ValueError, AttributeError) as e:
            log.warning("Lista znanych kodów nieczytelna (%s) — zaczynam od nowa", e)
            return None, set()
        return ({str(c) for c in codes} if isinstance(codes, list) else None,
                {k for k in muted if can_mute(k)} if isinstance(muted, list) else set())

    def _save(self) -> bool:
        """Call with the lock held: two writers must not mix their halves."""
        state = {"codes": None if self._known is None else sorted(self._known),
                 "muted": sorted(self._muted)}
        try:
            atomic_write_json(self.state_path, state, mode=0o600)
        except OSError as e:
            log.warning("Stan ostrzeżeń silnika niezapisany: %s", e)
            return False
        return True

    def _fresh(self, topic: str, now: float, age: float = FRESH_S) -> Optional[float]:
        value = self._last.get(topic)
        return value[0] if value is not None and now - value[1] <= age else None

    # ── switching warnings off ───────────────────────────────────────────

    def warnings(self) -> list[dict]:
        """Every warning there is, for the list on the Service screen: the
        fixed ones, then the trouble codes that are active or switched off."""
        with self._lock:
            codes = sorted(k for k in {*self._active, *self._muted} if k.startswith("dtc:"))
            return [{"key": key,
                     "title": TEXTS[key][2] if key in TEXTS else f"Błąd silnika {key[4:]}",
                     "active": key in self._active, "muted": key in self._muted,
                     "can_mute": can_mute(key)} for key in [*TEXTS, *codes]]

    def set_muted(self, key: Any, muted: Any) -> dict:
        """Switch one warning off or on again. Kept over restarts."""
        if not can_mute(key) or not isinstance(muted, bool):
            return {"ok": False, "error": "bad_request"}
        with self._lock:
            before = set(self._muted)
            (self._muted.add if muted else self._muted.discard)(key)
            if self._muted != before and not self._save():
                self._muted = before
                return {"ok": False, "error": "write_failed"}
            gone = muted and self._active.pop(key, None) is not None
            if not muted:
                self._said.pop(key, None)       # switched on: say it at once if it is wrong
            alerts = list(self._active.values())
        log.info("Ostrzeżenie %s: %s", key, "wyłączone" if muted else "włączone")
        if gone:
            self.bus.publish(TOPIC, alerts)
        return {"ok": True}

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
        if key in self._muted:
            return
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
            load = asked >= BOOST_ASKED_BAR
            # Both numbers in the message: they tell a real fault from a false alarm
            shown = f"{value:.1f} zamiast {asked:.1f} bar".replace(".", ",")
            self._judge(out, "boost_low", rpm >= 2000 and load and value < asked - BOOST_OFF_BAR,
                        now, hold=4, gap=3, latch=True, value=shown)
            self._judge(out, "boost_high", rpm >= 1500 and load and value > asked + BOOST_OFF_BAR,
                        now, hold=4, gap=3, latch=True, value=shown)
        elif topic == "obd.rail_pressure" and running:
            asked = self._fresh("obd.rail_wanted", now, RAIL_FRESH_S)
            if asked:
                self._judge(out, "rail", abs(value - asked) > max(RAIL_OFF * asked, RAIL_OFF_BAR),
                            now, hits=HITS, latch=True)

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
                self._save()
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
                                 icon=a["icon"], ttl=10, key=f"engine_{a['key']}",
                                 mute_key=a["key"] if can_mute(a["key"]) else None)
            announce_api.request_announcement(
                self.bus, "system", a["spoken"], key=f"engine_{a['key']}",
                priority="high" if a["severity"] == "danger" else "normal", ttl_s=60)

    # ── lifecycle ────────────────────────────────────────────────────────

    def _topics(self) -> dict[str, Callable]:
        values = ("obd.rpm", "obd.speed", "obd.coolant_temp", "obd.battery_voltage",
                  "obd.boost", "obd.boost_wanted", "obd.rail_pressure", "obd.rail_wanted")
        return {**{t: self._on_value for t in values}, "obd.fuel_rate": self._on_fuel_rate,
                "obd.dtc.codes": self._on_codes, "obd.dtc.cleared": self._on_cleared}

    def start(self) -> None:
        for topic, handler in self._topics().items():
            self.bus.subscribe(topic, handler)
        log.info("Nadzór parametrów silnika włączony")

    def stop(self) -> None:
        for topic, handler in self._topics().items():
            self.bus.unsubscribe(topic, handler)


def get_engine_watch(event_bus: Any) -> Optional[EngineWatch]:
    last = event_bus.get_last(INTERNALS_TOPIC) if event_bus is not None else None
    return last[0].get("watch") if last and isinstance(last[0], dict) else None


def start_engine_watch(config=None, event_bus=None, hal=None, **kwargs):
    watch = EngineWatch(event_bus, config)
    watch.start()
    event_bus.publish(INTERNALS_TOPIC, {"watch": watch})
    return watch
