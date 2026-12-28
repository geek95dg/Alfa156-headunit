"""Service reminder (``modules.service_plan``): oil and timing belt.

For each item the driver enters on the Service screen (A5, tile "Do serwisu")
when it was last done and how often it is due, in km and in months. The
odometer now is the refuel log's estimate (``fuel.stats`` ``odometer_now_est``:
the reading typed from the dash plus what the engine ECU or GPS counted since);
without it only the months are watched.

A toast and a spoken reminder come :data:`SOON_KM` km or :data:`SOON_DAYS`
days ahead, then once a week, and once a day when overdue. The time of the
last reminder is stored: every engine stop cuts the BCM's power.

Publishes ``service.plan`` (all items, the most urgent first) and
``service.km_remaining`` (the tile, the small display).
"""

from __future__ import annotations

import json
import math
import threading
import time
from typing import Any, Callable, Optional

from src.audio import announce_api
from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger
from src.core.notifications import publish_notification
from src.trip.fuel_log import ODOMETER_MAX, parse_number

log = get_logger("service_plan")

TOPIC = "service.plan"
INTERNALS_TOPIC = "service_plan._internals"
#: id → (name, spoken name, km, months). Starting values only: the driver sets their own.
ITEMS: dict[str, tuple[str, str, int, int]] = {
    "oil": ("Olej i filtry", "wymiana oleju i filtrów", 15000, 12),
    "belt": ("Pasek rozrządu", "wymiana paska rozrządu", 120000, 60),
}
EVERY_KM_MIN, EVERY_KM_MAX = 1000, 300000
MONTHS_MAX = 240
DAY_S = 86400.0
MONTH_S = 30.4375 * DAY_S
SOON_KM, SOON_DAYS = 1000, 30
REPEAT_S = {"soon": 7 * DAY_S, "over": DAY_S}
#: The voice module needs a while after the BCM starts.
QUIET_START_S = 45.0


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def validate(data: Any, now: float) -> tuple[Optional[str], Optional[dict], str]:
    """``{item, last_km, months_ago, every_km, every_months}`` (numbers or
    strings with ","/".") → (item, record, error code)."""
    if not isinstance(data, dict):
        return None, None, "bad_request"
    item = data.get("item")
    if not isinstance(item, str) or item not in ITEMS:
        return None, None, "bad_request"
    limits = {"last_km": (0, ODOMETER_MAX), "months_ago": (0, MONTHS_MAX),
              "every_km": (EVERY_KM_MIN, EVERY_KM_MAX), "every_months": (1, MONTHS_MAX)}
    out = {}
    for name, (low, high) in limits.items():
        value = parse_number(data.get(name))
        if value is None or not low <= value <= high:
            return None, None, f"{name}_range"
        out[name] = value
    return item, {"last_km": round(out["last_km"]), "last_ts": now - out["months_ago"] * MONTH_S,
                  "every_km": round(out["every_km"]),
                  "every_months": round(out["every_months"])}, ""


def status(item: str, record: dict, odometer: Optional[float], now: float) -> dict:
    """How much is left of one item: km (None without the odometer), days,
    ``level`` ok | soon | over and ``by``, the one of the two that runs out first."""
    km = round(record["last_km"] + record["every_km"] - odometer) if odometer is not None else None
    days = math.floor((record["last_ts"] + record["every_months"] * MONTH_S - now) / DAY_S)
    left_km = km / record["every_km"] if km is not None else math.inf
    left_time = days * DAY_S / (record["every_months"] * MONTH_S)
    if days < 0 or (km is not None and km < 0):
        level = "over"
    elif days <= SOON_DAYS or (km is not None and km <= SOON_KM):
        level = "soon"
    else:
        level = "ok"
    return {"id": item, "km_left": km, "days_left": days, "level": level,
            "by": "km" if left_km <= left_time else "days",
            "share": round(min(left_km, left_time), 4), **record}


def _days_pl(n: int) -> str:
    return "1 dzień" if n == 1 else f"{n} dni"


class ServicePlan:
    def __init__(self, event_bus: Any, config: Any = None,
                 wall_clock: Callable[[], float] = time.time,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.bus = event_bus
        self._wall, self._clock = wall_clock, clock
        self.path = str(config.get("service_plan.path", "data/service_plan.json")
                        if config is not None else "data/service_plan.json")
        self._lock = threading.Lock()
        self._started = clock()
        self._odometer: Optional[float] = None
        self._items: dict[str, dict] = {}
        self._told: dict[str, dict] = {}        # item → {"level", "ts"}
        self._load()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.error("Plan serwisowy nieczytelny (%s) — wpisz go jeszcze raz", e)
            return
        if not isinstance(stored, dict):
            return
        for name in ITEMS:
            record = (stored.get("items") or {}).get(name)
            if not isinstance(record, dict):
                continue
            clean = {k: _finite(record.get(k))
                     for k in ("last_km", "last_ts", "every_km", "every_months")}
            if None not in clean.values() and clean["every_km"] > 0 and clean["every_months"] > 0:
                self._items[name] = clean
                told = (stored.get("told") or {}).get(name)
                if isinstance(told, dict) and told.get("level") in REPEAT_S \
                        and _finite(told.get("ts")) is not None:
                    self._told[name] = {"level": told["level"], "ts": float(told["ts"])}

    def _save(self) -> None:
        """Caller holds the lock."""
        atomic_write_json(self.path, {"items": self._items, "told": self._told}, mode=0o600)

    def plan(self) -> dict:
        now = self._wall()
        with self._lock:
            items = [status(n, r, self._odometer, now) for n, r in self._items.items()]
            odometer = self._odometer
        return {"odometer": round(odometer) if odometer is not None else None,
                "items": sorted(items, key=lambda s: s["share"])}

    def set_item(self, data: Any) -> dict:
        """Store one item (also "done today") → ``{"ok"}`` or ``{"error"}``."""
        item, record, error = validate(data, self._wall())
        if error:
            return {"ok": False, "error": error}
        with self._lock:
            old, told = self._items.get(item), self._told.pop(item, None)
            self._items[item] = record
            try:
                self._save()
            except OSError as e:
                log.warning("Plan serwisowy niezapisany: %s", e)
                self._items.pop(item)
                if old is not None:
                    self._items[item] = old
                if told is not None:
                    self._told[item] = told
                return {"ok": False, "error": "write_failed"}
        log.info("Serwis zapisany: %s", ITEMS[item][0])
        self.refresh()
        return {"ok": True}

    def refresh(self) -> dict:
        """Publish the plan and remind of what is due."""
        plan = self.plan()
        self.bus.publish(TOPIC, plan)
        kms = [s["km_left"] for s in plan["items"] if s["km_left"] is not None]
        if kms:
            self.bus.publish("service.km_remaining", min(kms))
        if self._clock() - self._started >= QUIET_START_S:
            for one in plan["items"]:
                self._remind(one)
        return plan

    def _remind(self, one: dict) -> None:
        name, level, now = one["id"], one["level"], self._wall()
        with self._lock:
            told = self._told.get(name)
            if level == "ok" or (told is not None and told["level"] == level
                                 and 0 <= now - told["ts"] < REPEAT_S[level]):
                return
            self._told[name] = {"level": level, "ts": now}
            try:
                self._save()
            except OSError as e:
                log.warning("Plan serwisowy niezapisany: %s", e)
        title, spoken, _, _ = ITEMS[name]
        km, days = one["km_left"], one["days_left"]
        if level == "over":
            parts = ([f"{-km} km"] if km is not None and km < 0 else []) \
                + ([_days_pl(-days)] if days < 0 else [])
            desc = "Po terminie o " + " i ".join(parts) + "."
            say = f"Serwis po terminie: {spoken}."
        else:
            near_km = km is not None and km <= SOON_KM
            left = f"{km} km" if near_km else _days_pl(days)
            desc = f"Zostało {left}."
            say = f"Zbliża się {spoken}. Zostało " \
                + (f"{km} kilometrów." if near_km else f"{_days_pl(days)}.")
        publish_notification(self.bus, f"Serwis: {title}", desc, severity="warning",
                             icon="build", ttl=10, key=f"service_{name}")
        announce_api.request_announcement(self.bus, "system", say, key=f"service_{name}")
        log.info("Przypomnienie o serwisie: %s, %s", title, desc)

    def _on_stats(self, topic: str, stats: Any, ts: Any = None) -> None:
        """``fuel.stats`` comes at least once a minute: the clock of this module."""
        if not isinstance(stats, dict):
            return
        km = _finite(stats.get("odometer_now_est"))
        with self._lock:
            self._odometer = km
        self.refresh()

    def start(self) -> None:
        self.bus.subscribe("fuel.stats", self._on_stats)
        last = self.bus.get_last("fuel.stats")
        if last is not None:
            self._on_stats("fuel.stats", last[0])
        else:
            self.refresh()

    def stop(self) -> None:
        self.bus.unsubscribe("fuel.stats", self._on_stats)


def get_service_plan(event_bus: Any) -> Optional[ServicePlan]:
    last = event_bus.get_last(INTERNALS_TOPIC) if event_bus is not None else None
    return last[0].get("plan") if last and isinstance(last[0], dict) else None


def start_service_plan(config=None, event_bus=None, hal=None, **kwargs):
    plan = ServicePlan(event_bus, config)
    plan.start()
    event_bus.publish(INTERNALS_TOPIC, {"plan": plan})
    return plan
