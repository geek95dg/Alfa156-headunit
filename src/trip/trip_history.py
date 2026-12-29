"""Trip history for the A3 screen: the day view and the most frequent routes.

What is stored and where
------------------------
Nothing new: every drive is already in the route logger's SQLite file
(``tracking.db_path``, src/location/tracker.py — table ``trips`` plus a
point every ``tracking.interval_sec`` in ``tracks``). This module only READS
it, through :meth:`GPSTracker.trips_between` (under the tracker's lock), and
the refuel log (src/trip/fuel_log.py) for the consumption. The logger never
deletes anything, so the day view can go back to the first recorded trip.

Logger trips → journeys
-----------------------
The logger closes a trip after ``tracking.trip_end_idle_sec`` (60 s) below
``trip_end_kmh`` — every long red light, a level crossing or a queue at the
petrol station ends one. A list of those would be noise, so consecutive
logger trips less than :data:`NEW_JOURNEY_AFTER_S` apart are merged into
one *journey* — the same 10-minute rule the live trip computer on A3 uses
(src/trip/gps_trip_feed.py ``NEW_TRIP_AFTER_S``), so "a trip" means the same
thing on the whole screen. Merging happens here, at read time; the database
keeps the logger's own split.

A journey belongs to the day it STARTED on (local time): 23:50 → 00:20 is
counted once, on the first day, with all its kilometres.

Places and names
----------------
By default there is no reverse geocoding: coordinates never leave the car
for this feature. With ``trip_history.addresses: true`` the CENTRE of each
place is turned into a street address once (src/trip/place_names.py, ORS
Pelias, cached on disk) and every journey / route also carries
``from_addr`` / ``to_addr`` (None until the address is known). Journey endpoints within :data:`PLACE_RADIUS_KM` (300 m — GPS
error, both sides of a street, a different car park) are clustered into
places. The place where the car most often spends the night (last stop of
one day = first start of the next, at least :data:`HOME_MIN_NIGHTS` nights
and more than half of all known nights) is called ``home``; every other
place visited at least twice gets a letter, A, B, C… by number of visits.
A place visited once has no name ("—" on the screen).

Most frequent routes
--------------------
Journeys of the last :data:`FREQUENT_DAYS` days grouped by (start place,
end place). The two directions are SEPARATE routes: home → work in the
morning and work → home in the evening differ in traffic, time and
consumption, and the driver wants to know both. A journey that ends where it
started (a loop: a drive round the block, a long errand) is not an A → B
route and is left out (counted in ``loops``). A journey without GPS points
has no endpoints and cannot be placed (``no_gps``). Note that the logger
only records while the GPS (the phone in the car) has a fix: a drive with
no GPS at all is not in the database.

Consumption
-----------
The car has no OBD fuel rate, so there is no measured consumption per
trip. A journey's fuel is ESTIMATED from the refuel log: the l/100 of the
full-to-full interval the journey falls into when that interval is usable
(``interval``), else the log's effective average (``avg``, or ``manual``
when that is the driver's own number). Every fuel number here is therefore
flagged ``fuel_estimated`` and shown with "≈".
"""

from __future__ import annotations

import math
import re
import threading
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime
from typing import Any, Callable, Optional

from src.trip.fuel_log import EcuFuel
from src.trip.gps_trip_feed import NEW_TRIP_AFTER_S

#: Logger trips closer than this are one journey (see the module docstring).
NEW_JOURNEY_AFTER_S = NEW_TRIP_AFTER_S
#: Endpoints this close are one place.
PLACE_RADIUS_KM = 0.3
#: The frequent routes (and the place names) look at this many days back.
FREQUENT_DAYS = 180
#: At most this many routes are listed; a route needs this many journeys.
FREQUENT_TOP = 6
FREQUENT_MIN_COUNT = 2
#: Place letters A..Z; further places have no name.
MAX_PLACE_LABELS = 26
#: "home" needs this many nights there (and a majority of the known nights).
HOME_MIN_NIGHTS = 3
#: A stop at least this long that crosses a local date change is a night.
OVERNIGHT_GAP_S = 4 * 3600.0
#: The day view loads this much before/after the day to merge journeys
#: that cross its bounds (a chain of short stops longer than this is not
#: a real case).
DAY_MARGIN_S = 12 * 3600.0
#: ‹ › skip at most this many days that hold only the tail of a journey
#: from the day before (see TripHistory._neighbour_day).
NEIGHBOUR_MAX_STEPS = 31
#: The places / frequent routes are recomputed at most this often.
CACHE_TTL_S = 120.0
#: Oldest date the day view accepts (the logger did not exist before).
MIN_DAY = date(2000, 1, 1)
#: Strict ``YYYY-MM-DD`` (ASCII digits only — ``\\d`` would accept others).
_DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

FUEL_SOURCES = ("interval", "avg", "manual")


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _point(value: Any) -> Optional[tuple[float, float]]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    lat, lon = _finite(value[0]), _finite(value[1])
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180 \
            or (lat == 0.0 and lon == 0.0):
        return None
    return (lat, lon)


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


# ── days ─────────────────────────────────────────────────────────────────

def parse_day(text: Any, today: date) -> tuple[Optional[date], Optional[str]]:
    """``?date=`` → (date, None) or (None, error code).

    None / "" = today. Only ``YYYY-MM-DD`` with ASCII digits, a real
    calendar date, from :data:`MIN_DAY` to ``today`` (the future has no
    trips; a far past is a typo or a probe)."""
    if text is None or text == "":
        return today, None
    if not isinstance(text, str) or not _DAY_RE.fullmatch(text):
        return None, "bad_date"
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return None, "bad_date"
    if day < MIN_DAY or day > today:
        return None, "date_out_of_range"
    return day, None


def day_bounds(day: date) -> tuple[float, float]:
    """Local midnight → next local midnight, as epoch seconds (a DST day is
    23 or 25 hours long — computed from the calendar, not + 86400)."""
    start = datetime.combine(day, dtime()).timestamp()
    end = datetime.combine(day + timedelta(days=1), dtime()).timestamp()
    return start, end


def local_date(ts: float) -> Optional[date]:
    try:
        return datetime.fromtimestamp(ts).date()
    except (OverflowError, OSError, ValueError):
        return None


# ── journeys ─────────────────────────────────────────────────────────────

def merge_journeys(trips: list, gap_s: float = NEW_JOURNEY_AFTER_S) -> list:
    """Logger trips (any order) → journeys, oldest first.

    A trip that starts less than ``gap_s`` after the previous one ended
    continues that journey. ``drive_s`` sums the trips' own durations (the
    stops between them are not driving); ``start``/``end`` are the first /
    last known point (a trip without points does not erase them)."""
    clean = []
    for t in trips or []:
        if not isinstance(t, dict):
            continue
        t0, t1 = _finite(t.get("start_ts")), _finite(t.get("end_ts"))
        if t0 is None:
            continue
        if t1 is None or t1 < t0:
            t1 = t0
        clean.append((t0, t1, t))
    clean.sort(key=lambda x: (x[0], x[1]))
    out: list = []
    cur: Optional[dict] = None
    for t0, t1, t in clean:
        dist = _finite(t.get("distance_km"))
        dist = dist if dist is not None and dist >= 0 else 0.0
        start, end = _point(t.get("start")), _point(t.get("end"))
        if cur is not None and t0 - cur["end_ts"] < gap_s:
            cur["end_ts"] = max(cur["end_ts"], t1)
            cur["distance_km"] += dist
            cur["drive_s"] += t1 - t0
            cur["segments"] += 1
            cur["open"] = cur["open"] or t.get("open") is True
            if cur["start"] is None:
                cur["start"] = start
            if end is not None:
                cur["end"] = end
            elif cur["end"] is None:
                cur["end"] = start
            continue
        cur = {"start_ts": t0, "end_ts": t1, "distance_km": dist, "drive_s": t1 - t0,
               "segments": 1, "open": t.get("open") is True,
               "start": start, "end": end if end is not None else start}
        out.append(cur)
    return out


# ── consumption ──────────────────────────────────────────────────────────

#: A journey's fuel comes from the engine ECU when it saw this share of it.
ECU_COVER = 0.7


def fuel_basis(refuels: Any, stats: Any, ecu_fuel: Optional[list] = None) -> dict:
    """What the journeys' fuel estimate uses, from the refuel log.

    ``refuels``: FuelLog.list_refuels rows (``id``, ``ts``, ``full``, any
    order); ``stats``: compute_stats' dict (``intervals`` keyed by the
    closing refuel's id, ``avg_l100_effective``, ``consumption_source``).
    ``ecu_fuel``: FuelLog.ecu_fuel_rows, the litres the engine ECU injected.
    → ``{"intervals": [(start_ts, end_ts, l100)], "avg", "avg_source", "ecu",
    "ecu_km_factor", "ecu_fuel_factor"}``.
    """
    stats = stats if isinstance(stats, dict) else {}
    intervals = stats.get("intervals") if isinstance(stats.get("intervals"), dict) else {}
    rows = sorted((r for r in refuels or [] if isinstance(r, dict)
                   and _finite(r.get("ts")) is not None),
                  key=lambda r: (r["ts"], r.get("id") or 0))
    spans = []
    prev_full = None
    for r in rows:
        if not r.get("full"):
            continue
        if prev_full is not None:
            info = intervals.get(r.get("id"))
            if info is None:
                info = intervals.get(str(r.get("id")))
            l100 = _finite(info.get("l100")) if isinstance(info, dict) else None
            if info and info.get("usable") is True and l100 is not None and 0 < l100 < 100:
                spans.append((float(prev_full["ts"]), float(r["ts"]), l100))
        prev_full = r
    avg = _finite(stats.get("avg_l100_effective"))
    if avg is None or not 0 < avg < 100:
        avg = None
    src = {"manual": "manual", "ecu": "ecu_avg"}.get(stats.get("consumption_source"), "avg")
    return {"intervals": spans, "avg": avg, "avg_source": src if avg is not None else None,
            "ecu": EcuFuel(ecu_fuel or []),
            "ecu_km_factor": _finite(stats.get("ecu_factor")) or 1.0,
            "ecu_fuel_factor": _finite(stats.get("ecu_fuel_factor")) or 1.0}


def l100_at(basis: Optional[dict], ts: float) -> tuple[Optional[float], Optional[str]]:
    """The l/100 a journey that started at ``ts`` is estimated with."""
    if not basis:
        return None, None
    for a, b, l100 in basis.get("intervals") or []:
        if a <= ts < b:
            return l100, "interval"
    if basis.get("avg") is not None:
        return basis["avg"], basis.get("avg_source") or "avg"
    return None, None


# ── places ───────────────────────────────────────────────────────────────

class Places:
    """Journey endpoints clustered into places, with names (see the module
    docstring). Leader clustering in time order: a point joins the nearest
    place within ``radius_km`` (whose centre moves to the mean of its
    points), else starts a new one — deterministic for the same journeys."""

    def __init__(self, journeys: list, radius_km: float = PLACE_RADIUS_KM):
        self.radius_km = radius_km
        self._centres: list[list[float]] = []    # [lat_sum, lon_sum, n, first_ts]
        # Grid of radius-sized cells → place indexes (by the cell of the
        # place's first point): a lookup checks 5x5 cells instead of every
        # place — half a year of endpoints is thousands of points. Two cells
        # each way cover the radius plus the centre's drift as points join.
        # The longitude cell assumes cos(lat) >= 0.25 (|lat| < 75°).
        self._cell_lat = radius_km / 111.2
        self._cell_lon = radius_km / (111.32 * 0.25)
        self._grid: dict[tuple[int, int], list[int]] = {}
        for j in journeys:
            for key, ts in (("start", j.get("start_ts")), ("end", j.get("end_ts"))):
                p = _point(j.get(key))
                if p is not None:
                    self._add(p, _finite(ts) or 0.0)
        self.labels: dict[int, str] = {}
        self._name(journeys)

    def _centre(self, i: int) -> tuple[float, float]:
        c = self._centres[i]
        return (c[0] / c[2], c[1] / c[2])

    def _cell(self, p: tuple[float, float]) -> tuple[int, int]:
        return (math.floor(p[0] / self._cell_lat), math.floor(p[1] / self._cell_lon))

    def nearest(self, point: Any) -> Optional[int]:
        """Index of the nearest place within the radius, or None."""
        p = _point(point)
        if p is None:
            return None
        cy, cx = self._cell(p)
        best, best_d = None, self.radius_km
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                for i in self._grid.get((cy + dy, cx + dx), ()):
                    d = haversine_km(p, self._centre(i))
                    if d < best_d or (d == best_d and best is not None and i < best):
                        best, best_d = i, d
        return best

    def _add(self, p: tuple[float, float], ts: float) -> None:
        i = self.nearest(p)
        if i is None:
            self._grid.setdefault(self._cell(p), []).append(len(self._centres))
            self._centres.append([p[0], p[1], 1, ts])
        else:
            c = self._centres[i]
            c[0] += p[0]
            c[1] += p[1]
            c[2] += 1

    def visits(self, i: int) -> int:
        return int(self._centres[i][2])

    def __len__(self) -> int:
        return len(self._centres)

    def _name(self, journeys: list) -> None:
        nights: dict[int, int] = {}
        total = 0
        done = [j for j in journeys if not j.get("open")]
        for j1, j2 in zip(done, done[1:]):
            gap = j2["start_ts"] - j1["end_ts"]
            d1, d2 = local_date(j1["end_ts"]), local_date(j2["start_ts"])
            if gap < OVERNIGHT_GAP_S or d1 is None or d2 is None or d1 == d2:
                continue
            a, b = self.nearest(j1.get("end")), self.nearest(j2.get("start"))
            if a is None or b is None:
                continue
            total += 1
            if a == b:
                nights[a] = nights.get(a, 0) + 1
        home = None
        if nights:
            cand = max(nights, key=lambda i: (nights[i], self.visits(i)))
            if nights[cand] >= HOME_MIN_NIGHTS and nights[cand] * 2 > total:
                home = cand
                self.labels[cand] = "home"
        rest = sorted((i for i in range(len(self._centres))
                       if i != home and self.visits(i) >= 2),
                      key=lambda i: (-self.visits(i), self._centres[i][3]))
        for n, i in enumerate(rest[:MAX_PLACE_LABELS]):
            self.labels[i] = chr(ord("A") + n)

    def label(self, point: Any) -> Optional[str]:
        """``home``, a letter, or None (unknown / visited once / no GPS)."""
        i = self.nearest(point)
        return self.labels.get(i) if i is not None else None

    def centre(self, point: Any) -> Optional[tuple[float, float]]:
        """Centre of the place ``point`` belongs to (the point itself when
        it is in no place) — what gets an address, so every visit of one
        place shows the same one."""
        i = self.nearest(point)
        return self._centre(i) if i is not None else _point(point)


# ── views ────────────────────────────────────────────────────────────────

def _r(value: Optional[float], places: int) -> Optional[float]:
    return round(value, places) if value is not None else None


def _fuel(j: dict, basis: Optional[dict]) -> tuple[Optional[float], Optional[str]]:
    """(litres, source): what the engine ECU injected, else the refuel log's l/100."""
    ecu = basis.get("ecu") if basis else None
    if ecu is not None and j["distance_km"] >= 0.5:
        # The last kilometre before switching off is stored with the next one
        km, litres = ecu.between(j["start_ts"], j["end_ts"] + 60.0)
        km *= basis["ecu_km_factor"]
        if km >= ECU_COVER * j["distance_km"]:
            return litres * basis["ecu_fuel_factor"] * j["distance_km"] / km, "ecu"
    l100, src = l100_at(basis, j["start_ts"])
    if l100 is None:
        return None, None
    return j["distance_km"] * l100 / 100.0, src


def _sources(srcs: list) -> Optional[str]:
    """One label for several journeys' fuel sources ("mixed" when they differ)."""
    found = {s for s in srcs if s is not None}
    if not found:
        return None
    return found.pop() if len(found) == 1 else "mixed"


AddressFn = Callable[[tuple[float, float]], Optional[str]]


def _addr(address: Optional[AddressFn], places: Optional[Places], point: Any) -> Optional[str]:
    """Street address of the place around ``point`` (None: off / unknown yet)."""
    if address is None or point is None:
        return None
    centre = places.centre(point) if places is not None else _point(point)
    if centre is None:
        return None
    try:
        return address(centre)
    except Exception:
        return None


def day_view(trips: list, day: date, basis: Optional[dict] = None,
             places: Optional[Places] = None,
             address: Optional[AddressFn] = None) -> dict:
    """All journeys that started on ``day`` (local) with the day's totals.

    ``trips``: logger trips covering at least the day ± :data:`DAY_MARGIN_S`
    (so a journey crossing a bound is merged correctly). ``address``: the
    optional reverse geocoder (src/trip/place_names.py ``lookup``)."""
    lo, hi = day_bounds(day)
    items = []
    total_km = total_s = total_fuel = 0.0
    fuel_known = True
    fuel_srcs = []
    for j in merge_journeys(trips):
        if not lo <= j["start_ts"] < hi:
            continue
        fuel, src = _fuel(j, basis)
        fuel_srcs.append(src)
        if fuel is None and j["distance_km"] > 0:
            fuel_known = False
        total_km += j["distance_km"]
        total_s += j["drive_s"]
        total_fuel += fuel or 0.0
        km = j["distance_km"]
        has_gps = j["start"] is not None
        items.append({
            "start_ts": round(j["start_ts"], 1), "end_ts": round(j["end_ts"], 1),
            "drive_s": round(j["drive_s"]), "distance_km": round(km, 2),
            "from": places.label(j["start"]) if places and has_gps else None,
            "to": places.label(j["end"]) if places and has_gps else None,
            "from_addr": _addr(address, places, j["start"]) if has_gps else None,
            "to_addr": _addr(address, places, j["end"]) if has_gps else None,
            "gps": has_gps, "ongoing": j["open"], "segments": j["segments"],
            "fuel_l": _r(fuel, 2),
            "l100": _r(fuel / km * 100.0, 1) if fuel is not None and km >= 0.5 else None,
            "fuel_source": src,
        })
    fuel_total = total_fuel if fuel_known and items else None
    return {
        "date": day.isoformat(),
        "trips": items,
        "totals": {
            "trips": len(items),
            "distance_km": round(total_km, 1),
            "drive_s": round(total_s),
            "fuel_l": _r(fuel_total, 1),
            "l100": (round(fuel_total / total_km * 100.0, 1)
                     if fuel_total is not None and total_km >= 0.5 else None),
            "fuel_source": _sources(fuel_srcs) if fuel_total is not None else None,
            "fuel_estimated": True,
        },
    }


def frequent_routes(journeys: list, places: Places, basis: Optional[dict] = None,
                    top: int = FREQUENT_TOP, min_count: int = FREQUENT_MIN_COUNT,
                    address: Optional[AddressFn] = None) -> dict:
    """The most driven (start place → end place) pairs, directions apart
    (see the module docstring). Open (still driving) journeys are left out."""
    groups: dict[tuple[int, int], list] = {}
    no_gps = loops = 0
    done = [j for j in journeys if not j.get("open")]
    for j in done:
        a, b = places.nearest(j.get("start")), places.nearest(j.get("end"))
        if a is None or b is None:
            no_gps += 1
            continue
        if a == b:
            loops += 1
            continue
        groups.setdefault((a, b), []).append(j)
    routes = []
    for (a, b), js in groups.items():
        if len(js) < min_count:
            continue
        n = len(js)
        km = sum(j["distance_km"] for j in js)
        fuels = [_fuel(j, basis) for j in js]
        known = [f for f, _s in fuels if f is not None]
        fuel_sum = sum(known) if len(known) == n else None
        # Usual departure: the median minute of the day (local).
        mins = sorted(datetime.fromtimestamp(j["start_ts"]).hour * 60
                      + datetime.fromtimestamp(j["start_ts"]).minute for j in js)
        routes.append({
            "from": places.labels.get(a), "to": places.labels.get(b),
            "from_addr": _addr(address, None, places._centre(a)),
            "to_addr": _addr(address, None, places._centre(b)),
            "count": n,
            "avg_km": round(km / n, 1),
            "avg_drive_s": round(sum(j["drive_s"] for j in js) / n),
            "avg_l100": (round(fuel_sum / km * 100.0, 1)
                         if fuel_sum is not None and km >= 0.5 else None),
            "fuel_source": _sources([s for _f, s in fuels]) if fuel_sum is not None else None,
            "usual_departure_min": mins[(n - 1) // 2],
            "last_ts": round(max(j["start_ts"] for j in js), 1),
        })
    routes.sort(key=lambda r: (-r["count"], -r["last_ts"]))
    return {"routes": routes[:max(1, int(top))], "journeys": len(done),
            "no_gps": no_gps, "loops": loops, "places": len(places.labels),
            "days": FREQUENT_DAYS, "fuel_estimated": True}


class TripHistory:
    """The A3 views over the running logger and refuel log.

    ``tracker_fn()`` → the GPSTracker or None; ``fuel_fn()`` →
    ``(refuels, stats[, ecu_fuel])`` or None. The places and frequent routes are cached
    for :data:`CACHE_TTL_S` (they read half a year of trips); a day is read
    fresh every time (one day is a handful of rows)."""

    def __init__(self, tracker_fn: Callable[[], Any],
                 fuel_fn: Optional[Callable[[], Any]] = None,
                 clock: Callable[[], float] = time.time,
                 address: Optional[AddressFn] = None):
        self._tracker_fn = tracker_fn
        self._fuel_fn = fuel_fn
        self._address = address
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: Optional[tuple[float, int, Places, list, dict]] = None

    def today(self) -> date:
        return local_date(self._clock()) or date.today()

    def _basis(self) -> Optional[dict]:
        if self._fuel_fn is None:
            return None
        got = self._fuel_fn()
        if not got:
            return None
        return fuel_basis(*got)

    def _index(self, tracker: Any) -> tuple[Places, list, dict]:
        """(places, journeys of the window, fuel basis) — cached."""
        now = self._clock()
        with self._lock:
            c = self._cache
            if c is not None and c[1] == id(tracker) and 0 <= now - c[0] < CACHE_TTL_S:
                return c[2], c[3], c[4]
        lo = now - FREQUENT_DAYS * 86400.0
        journeys = merge_journeys(tracker.trips_between(lo, now + 3600.0))
        places = Places(journeys)
        basis = self._basis()
        with self._lock:
            self._cache = (now, id(tracker), places, journeys, basis)
        return places, journeys, basis

    def last_to(self, point: tuple[float, float], radius_km: float) -> Optional[dict]:
        """The newest finished journey that ended within ``radius_km`` of
        ``point`` and began outside it → ``{start_ts, distance_km, litres}``
        (``litres`` None = unknown), or None."""
        tracker = self._tracker_fn()
        if tracker is None:
            return None
        _places, journeys, basis = self._index(tracker)
        for j in reversed(journeys):
            if not j["open"] and j["start"] and j["end"] and j["distance_km"] >= 1.0 \
                    and haversine_km(j["end"], point) <= radius_km \
                    < haversine_km(j["start"], point):
                return {"start_ts": j["start_ts"], "distance_km": j["distance_km"],
                        "litres": _fuel(j, basis)[0]}
        return None

    def last_position(self) -> Optional[tuple[float, float]]:
        """Where the newest journey ended: the car's place without a GPS fix."""
        tracker = self._tracker_fn()
        if tracker is None:
            return None
        return next((j["end"] for j in reversed(self._index(tracker)[1]) if j["end"]), None)

    def day(self, day: date) -> Optional[dict]:
        """The day view, or None when the logger does not run."""
        tracker = self._tracker_fn()
        if tracker is None:
            return None
        places, _journeys, basis = self._index(tracker)
        lo, hi = day_bounds(day)
        trips = tracker.trips_between(lo - DAY_MARGIN_S, hi + DAY_MARGIN_S)
        out = day_view(trips, day, basis, places, self._address)
        today = self.today()
        prev_d = self._neighbour_day(tracker, day, forward=False)
        next_d = self._neighbour_day(tracker, day, forward=True)
        if next_d is not None and next_d > today:
            next_d = None
        out["prev_date"] = prev_d.isoformat() if prev_d and prev_d < day else None
        out["next_date"] = next_d.isoformat() if next_d and next_d > day else None
        out["today"] = today.isoformat()
        return out

    @staticmethod
    def _neighbour_day(tracker: Any, day: date, forward: bool) -> Optional[date]:
        """The nearest day before/after ``day`` that the day view shows at
        least one journey on, or None.

        tracker.neighbour_starts looks at raw logger trips, but a journey
        belongs to the day its FIRST logger trip started on. A journey that
        crosses midnight with a short stop (23:52 → stop → 00:01) leaves a
        logger trip on the next day that day_view does not list there, so
        ‹ › would land on an empty "no trips" page. Each candidate day is
        therefore checked with the same merge as day_view, and skipped when
        no journey starts on it. Such days are rare, so the walk is capped
        at :data:`NEIGHBOUR_MAX_STEPS` (past that: None, never a wrong
        empty page)."""
        lo, hi = day_bounds(day)
        for _ in range(NEIGHBOUR_MAX_STEPS):
            before, after = tracker.neighbour_starts(lo, hi)
            ts = after if forward else before
            cand = local_date(ts) if ts is not None else None
            if cand is None or (cand <= day if forward else cand >= day):
                return None
            lo, hi = day_bounds(cand)
            trips = tracker.trips_between(lo - DAY_MARGIN_S, hi + DAY_MARGIN_S)
            if any(lo <= j["start_ts"] < hi for j in merge_journeys(trips)):
                return cand
            # Nothing starts on ``cand``: look past it (lo/hi now bound it,
            # so the next neighbour_starts is strictly further away).
        return None

    def frequent(self) -> Optional[dict]:
        tracker = self._tracker_fn()
        if tracker is None:
            return None
        places, journeys, basis = self._index(tracker)
        return frequent_routes(journeys, places, basis, address=self._address)
