"""A3 trip history: the day view and the most frequent routes
(src/trip/trip_history.py), the tracker's read methods it uses
(src/location/tracker.py trips_between / neighbour_starts) and the two
endpoints (/api/trips/day, /api/trips/frequent in web_viewer)."""

import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.location.tracker import GPSTracker
from src.trip import trip_history as th

HOME = (50.0600, 19.9400)
WORK = (50.0900, 19.9900)          # ~4.9 km from HOME
SHOP = (50.0300, 19.9000)
NEAR_HOME = (50.0615, 19.9410)     # ~180 m from HOME: the same place


def _ts(day, hh, mm=0):
    return datetime(day.year, day.month, day.day, hh, mm).timestamp()


def _trip(t0, t1, km, start=HOME, end=WORK, is_open=False):
    return {"start_ts": t0, "end_ts": t1, "distance_km": km,
            "start": start, "end": end, "open": is_open}


D = date(2026, 12, 10)


@pytest.fixture
def warsaw_tz(monkeypatch):
    """Local time = Europe/Warsaw (the car's), restored after the test."""
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


# ── parse_day ────────────────────────────────────────────────────────────

class TestParseDay:
    TODAY = date(2026, 12, 15)

    def test_missing_or_empty_is_today(self):
        assert th.parse_day(None, self.TODAY) == (self.TODAY, None)
        assert th.parse_day("", self.TODAY) == (self.TODAY, None)

    def test_valid(self):
        assert th.parse_day("2026-12-01", self.TODAY) == (date(2026, 12, 1), None)
        assert th.parse_day("2026-12-15", self.TODAY) == (self.TODAY, None)
        assert th.parse_day("2000-01-01", self.TODAY) == (date(2000, 1, 1), None)

    @pytest.mark.parametrize("raw", [
        "2026-1-05", "2026-13-01", "2026-02-30", "2026-12-15x", " 2026-12-15",
        "2026/12/15", "15-12-2026", "２０２６-１２-１５", "2026-1٢-15", "0000-00-00",
        "20261215", "2026-12-15T00:00", "9" * 40, 20261215, ["2026-12-15"],
    ])
    def test_bad_format(self, raw):
        assert th.parse_day(raw, self.TODAY) == (None, "bad_date")

    @pytest.mark.parametrize("raw", ["2026-12-16", "2999-01-01", "1999-12-31", "1970-01-01"])
    def test_out_of_range(self, raw):
        assert th.parse_day(raw, self.TODAY) == (None, "date_out_of_range")


def test_day_bounds_follow_dst(warsaw_tz):
    lo, hi = th.day_bounds(date(2026, 3, 29))       # clocks forward: 23 h
    assert hi - lo == 23 * 3600
    lo, hi = th.day_bounds(date(2026, 10, 25))      # clocks back: 25 h
    assert hi - lo == 25 * 3600
    lo, hi = th.day_bounds(D)
    assert hi - lo == 24 * 3600 and datetime.fromtimestamp(lo).hour == 0


# ── merge_journeys ───────────────────────────────────────────────────────

class TestMergeJourneys:
    def test_short_stop_merges_long_stop_splits(self):
        t = _ts(D, 8)
        trips = [_trip(t, t + 600, 5.0, HOME, SHOP),
                 # 2 min at a red light / level crossing: same journey
                 _trip(t + 720, t + 1500, 6.0, SHOP, WORK),
                 # 20 min stop: a new journey
                 _trip(t + 2700, t + 3300, 4.0, WORK, HOME)]
        js = th.merge_journeys(list(reversed(trips)))          # any order
        assert len(js) == 2
        assert js[0]["segments"] == 2 and js[0]["distance_km"] == 11.0
        assert js[0]["drive_s"] == 600 + 780                    # stop not counted
        assert js[0]["start"] == HOME and js[0]["end"] == WORK
        assert js[0]["end_ts"] == t + 1500
        assert js[1]["start"] == WORK and js[1]["end"] == HOME

    def test_segment_without_points_keeps_known_endpoints(self):
        t = _ts(D, 8)
        js = th.merge_journeys([_trip(t, t + 600, 5.0, HOME, SHOP),
                                _trip(t + 660, t + 900, 1.0, None, None)])
        assert len(js) == 1 and js[0]["start"] == HOME and js[0]["end"] == SHOP

    def test_garbage_is_skipped(self):
        t = _ts(D, 8)
        js = th.merge_journeys([None, "x", {"start_ts": None}, {"start_ts": True},
                                {"start_ts": t, "end_ts": t - 50, "distance_km": -3,
                                 "start": (999, 0), "end": (float("nan"), 1)}])
        assert len(js) == 1
        j = js[0]
        assert j["end_ts"] == t and j["distance_km"] == 0.0 and j["start"] is None


# ── fuel basis ───────────────────────────────────────────────────────────

def _fuel_stats(avg=6.5, source="measured", intervals=None):
    return {"avg_l100_effective": avg, "consumption_source": source,
            "intervals": intervals or {}}


class TestFuelBasis:
    def test_interval_wins_inside_avg_outside(self):
        t = _ts(D, 0)
        refuels = [{"id": 3, "ts": t + 86400, "full": True},
                   {"id": 2, "ts": t - 86400, "full": False},
                   {"id": 1, "ts": t - 5 * 86400, "full": True}]
        stats = _fuel_stats(6.5, intervals={3: {"l100": 8.0, "usable": True}})
        basis = th.fuel_basis(refuels, stats)
        assert basis["intervals"] == [(t - 5 * 86400, t + 86400, 8.0)]
        assert th.l100_at(basis, t) == (8.0, "interval")
        assert th.l100_at(basis, t + 2 * 86400) == (6.5, "avg")

    def test_unusable_interval_and_string_keys(self):
        t = _ts(D, 0)
        refuels = [{"id": 1, "ts": t - 86400, "full": True}, {"id": 2, "ts": t + 86400, "full": True}]
        basis = th.fuel_basis(refuels, _fuel_stats(6.5, intervals={"2": {"l100": 40, "usable": False}}))
        assert basis["intervals"] == []
        basis = th.fuel_basis(refuels, _fuel_stats(6.5, intervals={"2": {"l100": 7.0, "usable": True}}))
        assert th.l100_at(basis, t) == (7.0, "interval")

    def test_manual_and_none(self):
        assert th.l100_at(th.fuel_basis([], _fuel_stats(5.5, "manual")), 0) == (5.5, "manual")
        assert th.l100_at(th.fuel_basis([], _fuel_stats(None, None)), 0) == (None, None)
        assert th.l100_at(th.fuel_basis(None, None), 0) == (None, None)
        assert th.l100_at(None, 0) == (None, None)


# ── day view ─────────────────────────────────────────────────────────────

def _commute_days(n, start_day, km=5.0):
    """n days of home → work (07:30) and work → home (16:00)."""
    trips = []
    for i in range(n):
        d = start_day + timedelta(days=i)
        trips.append(_trip(_ts(d, 7, 30), _ts(d, 7, 50), km, HOME, WORK))
        trips.append(_trip(_ts(d, 16), _ts(d, 16, 25), km + 0.4, WORK, NEAR_HOME))
    return trips


class TestDayView:
    def test_totals_and_rows(self):
        trips = _commute_days(5, D - timedelta(days=4))
        places = th.Places(th.merge_journeys(trips))
        basis = th.fuel_basis([], _fuel_stats(6.0))
        out = th.day_view(trips, D, basis, places)
        assert out["date"] == "2026-12-10"
        tot = out["totals"]
        assert tot["trips"] == 2 and tot["distance_km"] == 10.4
        assert tot["drive_s"] == 20 * 60 + 25 * 60
        assert tot["fuel_l"] == round(10.4 * 0.06, 1) and tot["l100"] == 6.0
        assert tot["fuel_source"] == "avg" and tot["fuel_estimated"] is True
        a, b = out["trips"]
        assert (a["from"], a["to"]) == ("home", "A")
        assert (b["from"], b["to"]) == ("A", "home")        # NEAR_HOME = home
        assert a["fuel_l"] == 0.3 and a["l100"] == 6.0 and a["gps"] is True
        assert a["start_ts"] < b["start_ts"]

    def test_midnight_crossing_counts_on_the_start_day(self):
        trips = [_trip(_ts(D, 23, 40), _ts(D, 23, 55), 12.0, HOME, SHOP),
                 # 7 min later, after midnight: same journey, still day D
                 _trip(_ts(D + timedelta(days=1), 0, 2), _ts(D + timedelta(days=1), 0, 20),
                       15.0, SHOP, WORK),
                 _trip(_ts(D + timedelta(days=1), 9), _ts(D + timedelta(days=1), 9, 30),
                       20.0, WORK, HOME)]
        day = th.day_view(trips, D)
        assert day["totals"]["trips"] == 1 and day["totals"]["distance_km"] == 27.0
        assert day["trips"][0]["segments"] == 2
        nxt = th.day_view(trips, D + timedelta(days=1))
        assert nxt["totals"]["trips"] == 1 and nxt["totals"]["distance_km"] == 20.0

    def test_no_gps_trip(self):
        t = _ts(D, 12)
        out = th.day_view([_trip(t, t + 900, 7.0, None, None)], D,
                          th.fuel_basis([], _fuel_stats(None)), th.Places([]))
        row = out["trips"][0]
        assert row["gps"] is False and row["from"] is None and row["to"] is None
        assert out["totals"]["fuel_l"] is None and out["totals"]["l100"] is None
        assert out["totals"]["fuel_source"] is None

    def test_single_trip_and_empty_day(self):
        t = _ts(D, 12)
        out = th.day_view([_trip(t, t + 900, 7.0, HOME, SHOP)], D, None, None)
        assert out["totals"]["trips"] == 1 and out["trips"][0]["from"] is None
        empty = th.day_view([], D)
        assert empty["trips"] == [] and empty["totals"]["trips"] == 0
        assert empty["totals"]["fuel_l"] is None

    def test_ongoing_trip(self):
        t = _ts(D, 12)
        out = th.day_view([_trip(t, t + 300, 2.0, HOME, SHOP, is_open=True)], D)
        assert out["trips"][0]["ongoing"] is True

    def test_mixed_fuel_sources(self):
        refuels = [{"id": 1, "ts": _ts(D, 0), "full": True}, {"id": 2, "ts": _ts(D, 12), "full": True}]
        basis = th.fuel_basis(refuels, _fuel_stats(6.0, intervals={2: {"l100": 8.0, "usable": True}}))
        trips = [_trip(_ts(D, 8), _ts(D, 8, 30), 10.0), _trip(_ts(D, 14), _ts(D, 14, 30), 10.0)]
        out = th.day_view(trips, D, basis)
        assert [r["fuel_source"] for r in out["trips"]] == ["interval", "avg"]
        assert out["totals"]["fuel_source"] == "mixed" and out["totals"]["fuel_l"] == 1.4
        assert out["totals"]["l100"] == 7.0


# ── places + frequent routes ─────────────────────────────────────────────

class TestFrequentRoutes:
    def test_directions_are_separate_and_home_is_named(self):
        trips = _commute_days(4, D - timedelta(days=3))
        trips.append(_trip(_ts(D, 18), _ts(D, 18, 20), 3.0, NEAR_HOME, SHOP))
        trips.append(_trip(_ts(D, 19), _ts(D, 19, 20), 3.0, SHOP, HOME))
        js = th.merge_journeys(trips)
        places = th.Places(js)
        assert places.label(HOME) == "home" and places.label(NEAR_HOME) == "home"
        assert places.label(WORK) == "A"
        assert places.label(SHOP) == "B"                       # 2 visits
        out = th.frequent_routes(js, places, th.fuel_basis([], _fuel_stats(6.0)))
        routes = {(r["from"], r["to"]): r for r in out["routes"]}
        assert set(routes) == {("home", "A"), ("A", "home")}   # shop route: once each way
        hw = routes[("home", "A")]
        assert hw["count"] == 4 and hw["avg_km"] == 5.0 and hw["avg_drive_s"] == 1200
        assert hw["usual_departure_min"] == 7 * 60 + 30 and hw["avg_l100"] == 6.0
        assert routes[("A", "home")]["avg_km"] == 5.4
        assert out["journeys"] == 10 and out["no_gps"] == 0 and out["loops"] == 0

    def test_identical_endpoints_are_a_loop(self):
        t = _ts(D, 10)
        trips = [_trip(t + i * 86400, t + i * 86400 + 1800, 25.0, HOME, NEAR_HOME)
                 for i in range(3)]
        js = th.merge_journeys(trips)
        out = th.frequent_routes(js, th.Places(js))
        assert out["routes"] == [] and out["loops"] == 3

    def test_same_coordinates_repeat_route(self):
        t = _ts(D, 10)
        trips = [_trip(t, t + 600, 4.0, HOME, WORK), _trip(t + 86400, t + 87000, 4.2, HOME, WORK)]
        js = th.merge_journeys(trips)
        out = th.frequent_routes(js, th.Places(js), None)
        assert len(out["routes"]) == 1
        r = out["routes"][0]
        assert r["count"] == 2 and r["avg_km"] == 4.1 and r["avg_l100"] is None
        # Two nights are not enough for "home": letters only.
        assert (r["from"], r["to"]) == ("A", "B")

    def test_no_gps_single_trip_and_open_trip(self):
        t = _ts(D, 10)
        js = th.merge_journeys([_trip(t, t + 600, 4.0, None, None),
                                _trip(t + 86400, t + 87000, 4.0, HOME, WORK),
                                _trip(t + 2 * 86400, t + 2 * 86400 + 300, 1.0, HOME, WORK,
                                      is_open=True)])
        out = th.frequent_routes(js, th.Places(js))
        assert out["routes"] == [] and out["no_gps"] == 1 and out["journeys"] == 2

    def test_top_n_and_order(self):
        trips = []
        t = _ts(D - timedelta(days=60), 9)
        far = [(50.0 + i * 0.05, 19.0) for i in range(9)]
        for i in range(8):
            for k in range(i + 2):                  # route i driven i+2 times
                s = t + (i * 20 + k) * 86400 / 4
                trips.append(_trip(s, s + 600, 10.0, far[0], far[i + 1]))
        js = th.merge_journeys(trips)
        out = th.frequent_routes(js, th.Places(js))
        assert len(out["routes"]) == th.FREQUENT_TOP
        counts = [r["count"] for r in out["routes"]]
        assert counts == sorted(counts, reverse=True) and counts[0] == 9

    def test_place_clustering_radius(self):
        js = th.merge_journeys([_trip(_ts(D, 8), _ts(D, 9), 1.0, HOME, (50.0640, 19.9400))])
        # 445 m apart: two places
        assert len(th.Places(js)) == 2
        js = th.merge_journeys([_trip(_ts(D, 8), _ts(D, 9), 1.0, HOME, (50.0620, 19.9400))])
        assert len(th.Places(js)) == 1                         # 222 m: one


# ── the tracker's read methods (real SQLite) ─────────────────────────────

class _Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class _Wall:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def tracker(tmp_path):
    bus = EventBus()
    wall = _Wall(_ts(D, 8))
    mono = _Wall(1000.0)
    trk = GPSTracker(bus, config=_Cfg({
        "tracking.db_path": str(tmp_path / "gps_tracks.db"),
        "tracking.interval_sec": 0, "tracking.trip_end_idle_sec": 0}),
        clock=mono, wall_clock=wall)
    trk.start()
    trk.wall, trk.mono = wall, mono
    yield trk
    trk.stop()


def _drive(trk, at, start, end, park=True):
    trk.wall.t = at
    pts = [start, ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2), end]
    for p in pts:
        trk.bus.publish("gps.position", {"lat": p[0], "lon": p[1], "speed": 40.0})
        trk.wall.t += 60
        trk.mono.t += 60
    if park:
        for _ in range(2):
            trk.bus.publish("gps.position", {"lat": end[0], "lon": end[1], "speed": 0.0})
            trk.wall.t += 1
            trk.mono.t += 1


class TestTrackerReads:
    def test_trips_between_endpoints_and_open_trip(self, tracker):
        _drive(tracker, _ts(D, 8), HOME, WORK)
        _drive(tracker, _ts(D, 16), WORK, HOME, park=False)       # still driving
        got = tracker.trips_between(_ts(D, 0), _ts(D + timedelta(days=1), 0))
        assert [t["open"] for t in got] == [False, True]
        first, cur = got
        assert first["start"] == HOME and first["end"] == WORK and first["distance_km"] > 4
        assert cur["end_ts"] is not None and cur["end_ts"] > cur["start_ts"]
        assert cur["distance_km"] > 4 and cur["end"] == HOME
        assert tracker.trips_between(_ts(D, 9), _ts(D, 10)) == []
        assert tracker.trips_between(_ts(D, 10), _ts(D, 9)) == []
        assert tracker.trips_between("x", None) == []
        assert len(tracker.trips_between(_ts(D, 0), _ts(D, 23), limit=1)) == 1

    def test_neighbour_starts(self, tracker):
        _drive(tracker, _ts(D - timedelta(days=3), 8), HOME, WORK)
        _drive(tracker, _ts(D + timedelta(days=2), 8), HOME, WORK)
        lo, hi = th.day_bounds(D)
        before, after = tracker.neighbour_starts(lo, hi)
        assert th.local_date(before) == D - timedelta(days=3)
        assert th.local_date(after) == D + timedelta(days=2)
        assert tracker.neighbour_starts(None, hi) == (None, None)

    def test_history_day_and_frequent(self, tracker):
        for i in range(4):
            d = D - timedelta(days=3 - i)
            _drive(tracker, _ts(d, 7, 30), HOME, WORK)
            _drive(tracker, _ts(d, 16), WORK, HOME)
        hist = th.TripHistory(lambda: tracker,
                              lambda: ([], _fuel_stats(6.0)),
                              clock=lambda: _ts(D, 20))
        day = hist.day(D)
        assert day["today"] == "2026-12-10" and day["next_date"] is None
        assert day["prev_date"] == "2026-12-09"
        assert day["totals"]["trips"] == 2
        assert [(r["from"], r["to"]) for r in day["trips"]] == [("home", "A"), ("A", "home")]
        old = hist.day(D - timedelta(days=3))
        assert old["prev_date"] is None and old["next_date"] == "2026-12-08"
        freq = hist.frequent()
        # Same count: the one driven most recently (16:00 home) first.
        assert [(r["from"], r["to"], r["count"]) for r in freq["routes"]] == \
            [("A", "home", 4), ("home", "A", 4)]

    def test_prev_next_skip_a_day_with_only_a_journey_tail(self, tracker, warsaw_tz):
        """A journey crossing midnight with a short stop leaves a logger
        trip on the next day, but the day view lists the journey on its
        first day only: ‹ › must not land on that empty day."""
        d0, d1 = D - timedelta(days=2), D - timedelta(days=1)
        _drive(tracker, _ts(d0, 23, 52), HOME, SHOP)
        _drive(tracker, _ts(d1, 0, 1), SHOP, WORK)        # < 10 min later
        _drive(tracker, _ts(D, 8), WORK, HOME)
        hist = th.TripHistory(lambda: tracker, lambda: ([], _fuel_stats(6.0)),
                              clock=lambda: _ts(D, 20))
        first = hist.day(d0)
        assert first["totals"]["trips"] == 1 and first["trips"][0]["segments"] == 2
        assert first["next_date"] == D.isoformat()
        assert hist.day(d1)["totals"]["trips"] == 0
        assert hist.day(D)["prev_date"] == d0.isoformat()
        # Only tails further back: nothing to go to.
        assert hist.day(d0)["prev_date"] is None

    def test_neighbour_walk_is_capped(self, warsaw_tz):
        """A tracker whose every neighbour day is empty in the merged view
        stops after NEIGHBOUR_MAX_STEPS and reports no neighbour."""
        class _Endless:
            calls = 0

            def trips_between(self, lo, hi, limit=5000):
                return []

            def neighbour_starts(self, lo, hi):
                self.calls += 1
                return (lo - 3600.0, hi + 3600.0)

        fake = _Endless()
        hist = th.TripHistory(lambda: fake, clock=lambda: _ts(D + timedelta(days=90), 12))
        out = hist.day(D)
        assert out["prev_date"] is None and out["next_date"] is None
        assert fake.calls == 2 * th.NEIGHBOUR_MAX_STEPS

    def test_history_without_tracker(self):
        hist = th.TripHistory(lambda: None)
        assert hist.day(D) is None and hist.frequent() is None


# ── web endpoints ────────────────────────────────────────────────────────

@pytest.fixture
def web(tmp_path):
    from src.core.config import BCMConfig
    from src.dashboard.web_viewer import WebViewer
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86")
    cfg.save = lambda path=None: None
    cfg._data.pop("dashboard", None)
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    return SimpleNamespace(bus=bus, cfg=cfg, viewer=viewer,
                           client=viewer._build_app().test_client())


class _FakeTracker:
    def __init__(self, trips=None, fail=False):
        self.trips = trips or []
        self.calls = []
        self.fail = fail

    def trips_between(self, lo, hi, limit=5000):
        if self.fail:
            raise RuntimeError("disk I/O error")
        self.calls.append((lo, hi))
        return [t for t in self.trips if lo <= t["start_ts"] < hi]

    def neighbour_starts(self, lo, hi):
        return (None, None)


class TestEndpoints:
    def test_503_without_tracker(self, web):
        for url in ("/api/trips/day", "/api/trips/frequent"):
            res = web.client.get(url)
            assert res.status_code == 503 and res.get_json() == {"ok": False, "error": "not_running"}

    @pytest.mark.parametrize("raw", ["2026-1-5", "x", "2026-02-30", "%27%3B--", "1e9",
                                     "2026-12-15%00"])
    def test_bad_date_is_400(self, web, raw):
        fake = _FakeTracker()
        web.bus.publish("tracking._internals", {"tracker": fake})
        res = web.client.get("/api/trips/day?date=" + raw)
        assert res.status_code == 400 and res.get_json()["error"] == "bad_date"
        assert fake.calls == []

    def test_future_and_ancient_dates_are_400(self, web):
        web.bus.publish("tracking._internals", {"tracker": _FakeTracker()})
        tomorrow = (date.today() + timedelta(days=2)).isoformat()
        for raw in (tomorrow, "1999-12-31"):
            res = web.client.get("/api/trips/day?date=" + raw)
            assert res.status_code == 400 and res.get_json()["error"] == "date_out_of_range"

    def test_day_and_frequent_json(self, web):
        today = date.today()
        t = _ts(today, 0) + 60       # just after midnight: always "today"
        fake = _FakeTracker([_trip(t, t + 600, 5.0, HOME, WORK)])
        web.bus.publish("tracking._internals", {"tracker": fake})
        res = web.client.get("/api/trips/day")
        assert res.status_code == 200 and res.headers["Cache-Control"] == "no-store"
        body = res.get_json()
        assert body["ok"] is True and body["date"] == today.isoformat()
        assert body["totals"]["trips"] == 1 and body["trips"][0]["distance_km"] == 5.0
        # Coordinates never leave in the JSON: only place letters.
        assert "50.06" not in res.get_data(as_text=True)
        res = web.client.get("/api/trips/day?date=" + today.isoformat())
        assert res.status_code == 200
        res = web.client.get("/api/trips/frequent")
        assert res.status_code == 200 and res.get_json()["ok"] is True
        assert res.get_json()["routes"] == []

    def test_fuel_uses_the_interval_of_the_real_refuel_log(self, web, tmp_path):
        """With a running FuelLog the journey gets the l/100 of the
        full-to-full interval it was driven in, not the lifetime average.
        (The bus copy of fuel.stats has no "intervals" — the endpoint must
        not use it.)"""
        from src.trip import fuel_log as fl

        class _FuelCfg(dict):
            def get(self, key, default=None):
                return super().get(key, default)

        day = date.today() - timedelta(days=5)
        wall = _Wall(_ts(day - timedelta(days=2), 12))
        flog = fl.FuelLog(web.bus, _FuelCfg({"fuel_log.db_path": str(tmp_path / "f.db"),
                                             "fuel_sender.tank_capacity_litres": 58}),
                          wall_clock=wall)
        flog.start()
        try:
            web.bus.publish(fl.INTERNALS_TOPIC, {"fuel_log": flog})
            # 1000 → 1500 km: 35 l = 7.0; 1500 → 2000 km: 50 l = 10.0; avg 8.5.
            assert flog.add({"litres": 50, "odometer_km": 1000})["ok"]
            wall.t = _ts(day - timedelta(days=1), 12)
            assert flog.add({"litres": 35, "odometer_km": 1500})["ok"]
            wall.t = _ts(day + timedelta(days=1), 12)
            assert flog.add({"litres": 50, "odometer_km": 2000})["ok"]
            flog.publish_stats()
            got = web.bus.get_last(fl.STATS_TOPIC)
            assert got and "intervals" not in got[0]      # what the bus carries
            t = _ts(day, 8)
            web.bus.publish("tracking._internals",
                            {"tracker": _FakeTracker([_trip(t, t + 900, 20.0)])})
            res = web.client.get("/api/trips/day?date=" + day.isoformat())
            assert res.status_code == 200
            row = res.get_json()["trips"][0]
            assert row["fuel_source"] == "interval" and row["l100"] == 10.0
            assert row["fuel_l"] == 2.0
            assert res.get_json()["totals"]["fuel_source"] == "interval"
        finally:
            flog.stop()

    def test_database_error_is_503(self, web):
        web.bus.publish("tracking._internals", {"tracker": _FakeTracker(fail=True)})
        res = web.client.get("/api/trips/day")
        assert res.status_code == 503 and res.get_json()["error"] == "db_unavailable"

    def test_refused_from_the_network_in_tracking_mode(self, web):
        web.cfg.set("dashboard.remote_access", "tracking")
        client = web.viewer._build_app().test_client()
        web.bus.publish("tracking._internals", {"tracker": _FakeTracker()})
        phone = {"environ_base": {"REMOTE_ADDR": "10.0.0.23"},
                 "environ_overrides": {"HTTP_HOST": "10.0.0.1:5002"}}
        assert client.get("/api/trips/day", **phone).status_code == 403
        assert client.get("/api/trips/frequent", **phone).status_code == 403
        assert client.get("/api/trips/day").status_code == 200        # kiosk
