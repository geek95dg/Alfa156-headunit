"""Consumption, distance and temperatures taken from the engine ECU (K-Line)."""

import time
from datetime import date, datetime

import pytest

from src.core.event_bus import EventBus
from src.dashboard.web_viewer import _fuel_log_summary, _live_metrics, a1_fuel_range
from src.obd.ecu_odometer import EcuOdometer
from src.obd.edc15c7 import EDC15C7Reader, FuelMeter, fuel_rate_lph, load_live_pids
from src.performance import timer
from src.trip import fuel_log as fl
from src.trip import trip_history as th
from src.trip.gps_trip_feed import NEW_TRIP_AFTER_S, GpsTripFeed
from src.trip.route_planner import RoutePlanner

T0 = 1_790_000_000.0


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


# ── fuel flow ────────────────────────────────────────────────────────────

def test_flow_at_idle_and_on_the_road():
    assert fuel_rate_lph(5.60, 850) == pytest.approx(0.68, abs=0.01)     # as recorded in the car
    assert fuel_rate_lph(7.0, 2100) / 50 * 100 == pytest.approx(4.2, abs=0.1)
    assert fuel_rate_lph(0.0, 3000) == 0.0                               # overrun


def test_litres_add_up_and_a_gap_adds_nothing():
    clock = Clock()
    meter = FuelMeter(clock)
    assert meter.take("obd.injector_qty", 5.6) == {}        # no engine speed yet
    for _ in range(3601):
        meter.take("obd.rpm", 850)
        out = meter.take("obd.injector_qty", 5.6)
        clock.now += 1
    assert out["obd.fuel_used"] == pytest.approx(fuel_rate_lph(5.6, 850), rel=1e-3)
    clock.now += 600
    assert meter.take("obd.injector_qty", 5.6) == {}        # the old engine speed is no use
    meter.take("obd.rpm", 850)
    assert meter.take("obd.injector_qty", 5.6)["obd.fuel_used"] == out["obd.fuel_used"]
    assert meter.lost() == {"obd.fuel_rate": None} and meter.lost() == {}


class FakeKwp:
    last_nrc = None

    def __init__(self, answers):
        self.answers = answers

    def tester_present(self):
        return True

    def read_local_id(self, local_id):
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.mark.parametrize("end", [None, OSError("adapter unplugged")])
def test_reader_publishes_the_flow_and_takes_it_back(end):
    bus = EventBus()
    seen = []
    bus.subscribe("obd.fuel_rate", lambda t, v, ts: seen.append(v))
    pids = load_live_pids([{"topic": "obd.rpm", "id": 0x30, "bytes": 2},
                           {"topic": "obd.injector_qty", "id": 0x61, "bytes": 2, "scale": 0.01}])
    reader = EDC15C7Reader(FakeKwp([b"\x03\x52", b"\x02\x30", end]), bus, live_pids=pids)
    reader._poll_interval = 0
    if end is None:
        reader.poll_until_lost(lambda: True)
    else:
        with pytest.raises(OSError):
            reader.poll_until_lost(lambda: True)
    assert seen == [0.68, None]


# ── the current trip ─────────────────────────────────────────────────────

@pytest.fixture
def trip():
    bus, clock = EventBus(), Clock()
    feed = GpsTripFeed(bus, None, clock=clock)
    feed.start()

    def drive(seconds, kmh, lph=4.0, gps=None):
        """One reading of everything a second; ``gps``: position speed instead."""
        for _ in range(seconds):
            clock.now += 1
            drive.lat += kmh / 3600 / 111.19
            if gps:
                bus.publish("gps.position", {"lat": drive.lat, "lon": 20.0, "speed": kmh})
            drive.km += kmh / 3600
            if gps != "only":
                drive.litres += lph / 3600
                bus.publish("obd.speed", kmh)
                bus.publish("obd.fuel_rate", lph)
                bus.publish("obd.fuel_used", drive.litres)
                bus.publish("obd.odometer", int(drive.km * 10) / 10)
    drive.km, drive.litres, drive.lat = 262_206.3, 0.0, 50.0
    drive.bus, drive.clock, drive.feed = bus, clock, feed
    return drive


def test_trip_from_the_ecu_without_gps(trip):
    trip(1800, 60, lph=4.2)
    snap = trip.feed.snapshot()
    assert snap["distance"] == pytest.approx(30, abs=0.2)
    assert snap["avg_speed"] == pytest.approx(60, abs=0.5)
    assert snap["fuel_used"] == pytest.approx(2.1, abs=0.01)
    assert snap["avg_consumption"] == pytest.approx(7.0, abs=0.1)
    assert snap["avg_source"] == "ecu" and snap["instant_consumption"] == 7.0
    trip(5, 0, lph=0.7)
    assert trip.bus.get_last("trip.instant_consumption")[0] is None     # standing
    assert trip.bus.get_last("trip.fuel_rate")[0] == 0.7


def test_gps_and_ecu_never_count_the_same_road_twice(trip):
    trip(600, 60, gps="both")
    assert trip.feed.distance_km == pytest.approx(10, abs=0.2)
    trip(600, 60, gps="only")                       # cable out: GPS goes on
    assert trip.feed.distance_km == pytest.approx(20, abs=0.5)
    trip(600, 60, gps="both")                       # back: the odometer knows it all
    assert trip.feed.distance_km == pytest.approx(30, abs=0.2)


def test_average_of_the_log_until_the_first_kilometre_and_its_corrections(trip):
    trip.bus.publish("fuel.stats", {"avg_l100_effective": 6.5, "ecu_factor": 1.05,
                                    "ecu_fuel_factor": 1.1})
    trip(30, 60, lph=4.2)
    snap = trip.feed.snapshot()
    assert (snap["avg_consumption"], snap["avg_source"]) == (6.5, "log")
    trip(1770, 60, lph=4.2)
    snap = trip.feed.snapshot()
    assert snap["distance"] == pytest.approx(31.5, abs=0.2)
    assert snap["fuel_used"] == pytest.approx(2.31, abs=0.01)
    assert snap["avg_consumption"] == pytest.approx(7.0 * 1.1 / 1.05, abs=0.1)


def test_new_trip_after_a_long_stop_starts_from_zero(trip):
    trip(600, 60)
    trip(int(NEW_TRIP_AFTER_S) + 60, 0, lph=0.7)
    trip(60, 60, lph=4.2)
    snap = trip.feed.snapshot()
    assert snap["distance"] == pytest.approx(1.0, abs=0.15)
    assert snap["fuel_used"] == pytest.approx(0.07, abs=0.01)


def test_lost_link_clears_the_instant_value_at_once(trip):
    trip(10, 60)
    assert trip.bus.get_last("trip.instant_consumption")[0] is not None
    trip.bus.publish("obd.fuel_rate", None)
    assert trip.bus.get_last("trip.instant_consumption")[0] is None


def test_driving_style_follows_the_last_half_minute(trip):
    trip(300, 90, lph=4.5)
    assert trip.feed.snapshot()["style_l100"] == 5.0
    trip(3, 90, lph=25.0)                           # one push on the pedal
    assert trip.feed.snapshot()["style_l100"] < 8
    trip(90, 90, lph=13.5)                          # a hurry
    assert trip.feed.snapshot()["style_l100"] > 13
    assert trip.feed.snapshot()["avg_consumption"] < 9
    trip(60, 0, lph=0.7)                            # red light: nothing new
    assert trip.feed.snapshot()["style_l100"] > 13
    trip.bus.publish("obd.fuel_rate", None)
    assert trip.feed.snapshot()["style_l100"] is None


def test_impossible_odometer_jump_is_ignored(trip):
    trip(60, 60)
    before = trip.feed.distance_km
    trip.bus.publish("obd.odometer", 900_000.0)
    trip.bus.publish("obd.odometer", trip.km)
    trip.bus.publish("obd.odometer", "x")
    assert trip.feed.distance_km == before


# ── the refuel log ───────────────────────────────────────────────────────

def refuel(id_, ts, litres):
    return {"id": id_, "ts": ts, "litres": litres, "price_per_l": None, "odometer_km": None,
            "full": True, "lat": None, "lon": None, "note": None}


def road(km, l100, start=T0, first=1000.0):
    """One kilometre a minute → (odometer points, fuel rows)."""
    points = [(start + i * 60.0, first + i) for i in range(km + 1)]
    return points, [(ts, 1.0, l100 / 100) for ts, _ in points[1:]]


def test_ecu_consumption_before_two_full_fills():
    points, fuel = road(200, 6.0)
    s = fl.compute_stats([refuel(1, T0, 50)], None, ecu_points=points, ecu_fuel=fuel,
                         manual_l100=9.0, now=points[-1][0])
    assert (s["status"], s["consumption_source"], s["avg_l100_effective"]) == ("ecu", "ecu", 6.0)
    assert s["litres_used_est"] == 12.0 and s["est_range_km"] == 850
    shown = _fuel_log_summary(None, s)
    assert shown["status"] == "ecu" and shown["ecu_l100"] == 6.0
    assert a1_fuel_range(30.0, shown)["range_basis"] == "ecu"
    bus = EventBus()
    bus.publish("fuel.stats", s)
    assert RoutePlanner({}, bus)._consumption(None) == (6.0, "ecu")


def test_too_little_road_says_nothing():
    points, fuel = road(15, 6.0)
    s = fl.compute_stats([refuel(1, T0, 50)], None, ecu_points=points, ecu_fuel=fuel,
                         manual_l100=9.0, now=points[-1][0])
    assert s["consumption_source"] == "manual" and s["ecu_l100"] is None


def test_refuels_correct_the_ecu_and_real_litres_are_used_since_the_fill():
    points, fuel = road(400, 6.0)                       # the ECU says 24 l...
    fill = points[-1][0]
    later, more = road(100, 9.0, start=fill, first=points[-1][1])   # then a harder road
    s = fl.compute_stats([refuel(1, T0, 50), refuel(2, fill, 26.4)], None,     # ...26.4 went in
                         ecu_points=points + later[1:], ecu_fuel=fuel + more, now=later[-1][0])
    assert s["ecu_fuel_factor"] == 1.1
    assert s["consumption_source"] == "measured" and s["avg_l100_effective"] == 6.6
    assert s["litres_used_est"] == 9.9                  # not 100 km x 6.6 l


def test_half_seen_interval_corrects_nothing():
    points, fuel = road(400, 6.0)
    s = fl.compute_stats([refuel(1, T0, 50), refuel(2, points[-1][0], 30)], None,
                         ecu_points=points, ecu_fuel=fuel[:200], now=points[-1][0])
    assert s["ecu_fuel_factor"] == 1.0


def test_log_pairs_the_fuel_with_the_road(tmp_path):
    bus, clock, wall = EventBus(), Clock(), Clock(T0)

    class Cfg:
        def get(self, key, default=None):
            return str(tmp_path / "fuel.db") if key == "fuel_log.db_path" else default

    log = fl.FuelLog(bus, Cfg(), wall_clock=wall, clock=clock)
    litres = 0.0

    def go(steps, seconds=6):
        nonlocal litres
        for _ in range(steps):
            go.km = round(go.km + 0.1, 1)
            litres += 0.006
            clock.now += seconds
            wall.now += seconds
            log._on_ecu_fuel("", litres)
            log._on_ecu_odometer("", go.km)
    go.km = 1000.0
    try:
        go(31)
        go(1, seconds=600)          # cable out: nothing is known of that stretch
        go(10)
        log._on_ecu_fuel("", 0.0)   # the reader started anew
        litres = 0.0
        go(11)
        log._store_ecu()
        rows = log.ecu_fuel_rows()
        assert [round(km, 3) for _, km, _ in rows] == [1.0] * 5
        assert all(used == pytest.approx(0.06) for _, _, used in rows)
    finally:
        log.stop()


# ── the ECU's odometer is a sawtooth (src/obd/ecu_odometer.py) ───────────

class CarOdometer:
    """What EDC15C7 answers: below 4 km it counts on, the rest of the number
    is the one from the last ignition."""

    def __init__(self, km):
        self.km = km
        self.ignition()

    def ignition(self):
        self.base = self.km // 4 * 4

    def read(self, km):
        self.km += km
        return int(round((self.base + self.km % 4) * 10, 6)) / 10


def test_the_recorded_step_back_is_a_hundred_metres():
    road = EcuOdometer()
    recorded = (262206.3, 262207.9, 262204.0, 262204.1, 262204.3, 262205.0)    # MES, 2026-12-27
    assert [round(road.step(km), 1) for km in recorded] == [0, 1.6, 0.1, 0.1, 0.2, 0.7]


def test_long_drives_restarts_and_broken_readings():
    car, road = CarOdometer(262_206.3), EcuOdometer()
    driven = road.step(car.read(0))
    for _ in range(3):
        for _ in range(1500):
            driven += road.step(car.read(0.1))
        car.ignition()                      # the number catches up: no new road
        car.read(1.5)                       # the BCM is still booting
    driven += road.step(car.read(0))
    assert driven == pytest.approx(454.5, abs=0.2)
    assert road.step(900_000.0) == 0 and road.step(car.read(0)) == 0
    assert road.step(car.read(0.5)) == pytest.approx(0.5, abs=0.11)


def test_current_trip_does_not_lose_the_steps(trip):
    car = CarOdometer(262_206.3)
    trip(1, 60)
    trip.bus.unsubscribe("obd.odometer", trip.feed._on_odometer)
    for _ in range(3600):
        trip(1, 60)
        trip.feed._on_odometer("", car.read(1 / 60))
    assert trip.feed.distance_km == pytest.approx(60, abs=0.3)


@pytest.fixture
def daily(tmp_path):
    """A week of a car whose dashboard shows 3 % more than the ECU counts."""
    bus, clock, wall = EventBus(), Clock(), Clock(T0)
    config = type("C", (), {"get": lambda _, k, d=None: str(tmp_path / "f.db")
                            if k == "fuel_log.db_path" else d})()
    car = CarOdometer(262_206.3)

    class Daily:
        dash, litres, used, log = 258_000.0, 0.0, 0.0, None

        def boot(self):
            if self.log is not None:
                self.log._db.close()            # the power is simply gone
            self.log, self.used = fl.FuelLog(bus, config, wall_clock=wall, clock=clock), 0.0
            car.ignition()

        def drive(self, km, l100=6.0, step=0.1, seconds=6):
            for i in range(round(km / step) if step else 60):
                clock.now += seconds
                wall.now += seconds
                self.dash += step * 1.03
                burnt = step * l100 / 100 if step else 0.7 / 3600 * seconds
                self.used += burnt
                self.litres += burnt
                self.log._on_ecu_fuel("", self.used)
                self.log._on_ecu_odometer("", car.read(step))
                if i % 10 == 9:
                    self.log._store_ecu()

        def idle(self, minutes):
            for _ in range(minutes // 6):
                self.drive(0, step=0)

        def park(self, hours):
            clock.now += hours * 3600
            wall.now += hours * 3600
    d = Daily()
    d.boot()
    yield d
    d.log.stop()


def test_odometer_and_tank_stay_right_for_a_week(daily):
    daily.drive(3)
    assert daily.log.add({"litres": 40, "odometer_km": int(daily.dash)})["ok"]
    start = daily.litres
    for day in range(14):
        daily.drive(11.7)
        daily.idle(12)
        daily.park(8)
        daily.boot()
        if day == 6:
            assert daily.log.add_odometer({"odometer_km": int(daily.dash)})["ok"]
    stats = daily.log.stats()
    assert stats["ecu_factor"] == pytest.approx(1.03, abs=0.02)
    assert stats["odometer_now_est"] == pytest.approx(daily.dash, abs=2)
    assert stats["litres_used_est"] == pytest.approx(daily.litres - start, abs=0.3)
    assert daily.litres - start > 11


def test_records_from_before_the_fix_are_read_right():
    car, points = CarOdometer(262_206.3), []
    for i in range(200):
        points.append((T0 + i * 60.0, car.read(1.0)))
    ecu = fl.EcuDistance(points, [(T0, 258_000.0), (T0 + 199 * 60.0, 258_205.0)])
    assert ecu.factor == pytest.approx(205 / 199, abs=0.002)


def test_journey_fuel_from_the_ecu():
    start = datetime(2026, 12, 27, 12, 0).timestamp()
    _, fuel = road(30, 5.0, start=start)
    trips = [{"start_ts": start, "end_ts": start + 1800, "distance_km": 30.0, "open": False,
              "start": None, "end": None}]
    stats = {"avg_l100_effective": 8.0, "consumption_source": "measured", "ecu_fuel_factor": 1.1}
    day = th.day_view(trips, date(2026, 12, 27), th.fuel_basis([], stats, fuel))
    assert day["trips"][0]["fuel_source"] == "ecu" and day["trips"][0]["l100"] == 5.5
    day = th.day_view(trips, date(2026, 12, 27), th.fuel_basis([], stats, fuel[:10]))
    assert day["trips"][0]["fuel_source"] == "avg" and day["trips"][0]["l100"] == 8.0


# ── screens ──────────────────────────────────────────────────────────────

def test_live_values_for_the_performance_screen():
    now = time.time()
    values = {"obd.intake_air_temp": (21.4, now), "obd.fuel_rate": (None, now),
              "obd.coolant_temp": (88.2, now), "vehicle.coolant_temp": (70.0, now),
              "performance.timer_result": (11.2, now), "performance.timer_source": ("obd", now)}
    live = _live_metrics(values.get, False, now)
    assert live["intake"] == {"v": 21.4, "src": "obd"} and live["fuel_flow"] is None
    assert live["coolant"] == {"v": 88.2, "src": "obd"}     # the ECU before the gauge
    assert live["timer_last"] == {"v": 11.2, "src": "obd"}


def test_small_display_shows_no_invented_values():
    from src.dashboard.small_viewer import SmallDisplayServer
    bus = EventBus()
    small = SmallDisplayServer(event_bus=bus)
    data = small._get_data()
    assert data["fuel_level"] is None and data["coolant_temp"] is None
    bus.publish("vehicle.coolant_temp", 71.0)
    assert small._get_data()["coolant_temp"] == 71
    bus.publish("obd.coolant_temp", 88.4)
    assert small._get_data()["coolant_temp"] == 88


# ── 0-100 ────────────────────────────────────────────────────────────────

@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(timer.PerformanceTracker, "HISTORY_FILE", str(tmp_path / "h.json"))
    clock, bus = Clock(), EventBus()
    monkeypatch.setattr(timer.time, "time", clock)
    tracker = timer.PerformanceTracker(bus)

    def feed(topic, speeds, step):
        for v in speeds:
            clock.now += step
            tracker._on_speed(topic, v)
    feed.result = lambda: [h["time"] for h in tracker._history]
    feed.bus = bus
    return feed


@pytest.mark.parametrize("topic,step", [("obd.speed", 0.7), ("gps.speed", 1.0)])
def test_time_is_interpolated_between_readings(run, topic, step):
    # 10 km/h a second: 3 → 100 takes 9.7 s, whatever the readings hit
    run(topic, [0, 0] + [step * 10 * i for i in range(1, 16)], step)
    assert run.result() == [9.7]
    assert run.bus.get_last("performance.timer_source")[0] == topic.split(".")[0]


def test_slowing_down_or_a_gap_is_no_start(run):
    run("obd.speed", [50, 20, 8, 30, 60, 101], 0.7)
    assert run.result() == []
    run("obd.speed", [0, 20], 0.7)
    run("obd.speed", [110], 60)
    assert run.result() == []


def test_gps_waits_while_the_ecu_answers(run):
    for v in range(0, 110, 5):
        run("obd.speed", [v], 0.4)
        run("gps.speed", [0], 0.1)
    assert run.result() == [9.7]


def test_last_100_km_and_since_the_last_refuel():
    points, fuel = road(150, 6.0)
    more_points, more = road(60, 8.0, start=points[-1][0], first=points[-1][1])
    points, fuel = points + more_points[1:], fuel + more
    partial = {**refuel(2, points[150][0], 20), "full": False}      # a partial one counts
    s = fl.compute_stats([refuel(1, T0, 50), partial], None, ecu_points=points,
                         ecu_fuel=fuel, now=points[-1][0])
    assert s["ecu_recent"] == {"km": 100.0, "litres": 7.2, "l100": 7.2}     # 40 x 6 + 60 x 8
    assert s["ecu_since_refuel"] == {"km": 60.0, "litres": 4.8, "l100": 8.0}
    shown = _fuel_log_summary(None, s)
    assert shown["ecu_recent"]["l100"] == 7.2 and shown["ecu_since_refuel"]["km"] == 60.0


def test_last_100_km_waits_for_the_whole_distance():
    points, fuel = road(99, 6.0)
    s = fl.compute_stats([], None, ecu_points=points, ecu_fuel=fuel, now=points[-1][0])
    assert s["ecu_recent"] == {"km": 99.0, "litres": 5.94, "l100": None}
    assert s["ecu_since_refuel"] is None                            # nothing refuelled
    s = fl.compute_stats([refuel(1, points[-5][0], 40)], None, ecu_points=points,
                         ecu_fuel=fuel, now=points[-1][0])
    assert s["ecu_since_refuel"] == {"km": 4.0, "litres": 0.24, "l100": None}
    # Real kilometre steps are not round: their sum must still reach 100 km
    s = fl.compute_stats([], None, ecu_fuel=[(T0 + i, 1.1, 0.066) for i in range(200)], now=T0)
    assert s["ecu_recent"]["l100"] == 6.0 and 100 <= s["ecu_recent"]["km"] < 101.2


def test_last_100_km_are_dash_kilometres_and_refuelled_litres():
    points, fuel = road(400, 6.0)
    fills = [{**refuel(1, T0, 50), "odometer_km": 5000.0},
             {**refuel(2, points[-1][0], 26.4), "odometer_km": 5420.0}]     # dash: 5 % more
    s = fl.compute_stats(fills, None, ecu_points=points, ecu_fuel=fuel, now=points[-1][0])
    assert (s["ecu_factor"], s["ecu_fuel_factor"]) == (1.05, 1.1)
    assert 100 <= s["ecu_recent"]["km"] < 101.1
    assert s["ecu_recent"]["l100"] == pytest.approx(6.0 * 1.1 / 1.05, abs=0.01)
    assert s["ecu_since_refuel"] == {"km": 0.0, "litres": 0.0, "l100": None}


@pytest.mark.parametrize("bad", ["x", {}, {"km": "1", "litres": 2}, {"km": -1, "litres": 2}])
def test_bad_stretches_never_reach_the_screen(bad):
    shown = _fuel_log_summary(None, {"ecu_recent": bad, "ecu_since_refuel": bad})
    assert shown["ecu_recent"] is None and shown["ecu_since_refuel"] is None


# ── with and without the air conditioning ────────────────────────────────

def climate(km, l100, kmh, ac):
    return [(1.0, l100 / 100, 3600.0 / kmh, ac)] * km


def test_climate_is_compared_at_the_same_speed():
    # A/C mostly on the motorway: the plain averages would say it saves fuel
    rows = climate(10, 8.5, 40, 1) + climate(200, 5.5, 100, 1) \
        + climate(200, 8.0, 40, 0) + climate(30, 5.0, 100, 0)
    out = fl.compare_climate(rows)
    assert (out["km_on"], out["km_off"], out["matched_km"]) == (210, 230, 40)
    assert out["diff"] == pytest.approx(0.5) and out["with"] > out["without"]
    assert fl.compare_climate(rows, km_factor=1.05, fuel_factor=1.1)["diff"] == pytest.approx(0.52, abs=0.01)


def test_climate_waits_for_enough_road_of_both_kinds():
    out = fl.compare_climate(climate(500, 6.0, 80, 0) + climate(15, 7.0, 80, 1))
    assert out["diff"] is None and (out["km_on"], out["km_off"]) == (15, 500)
    assert fl.compare_climate([])["km_on"] == 0


def test_log_records_only_warm_kilometres_driven_one_way(tmp_path):
    clock, wall, bus = Clock(), Clock(T0), EventBus()
    config = type("C", (), {"get": lambda _, k, d=None: str(tmp_path / "f.db")
                            if k == "fuel_log.db_path" else d})()
    log = fl.FuelLog(bus, config, wall_clock=wall, clock=clock)
    state = {"km": 1000.0, "l": 0.0}

    def drive(km, ac, temp=88.0):
        """60 km/h, everything read every 6 s; ``ac``: function of the time."""
        for i in range(km * 10):
            clock.now += 6
            wall.now += 6
            state["km"] += 0.1
            state["l"] += 0.006
            log._on_coolant("", temp)
            log._on_ac("", ac(clock.now))
            log._on_ecu_fuel("", state["l"])
            log._on_ecu_odometer("", round(state["km"], 1))

    drive(5, lambda t: False, temp=40.0)            # cold
    drive(10, lambda t: False)
    drive(10, lambda t: t % 60 < 30)                # the compressor cycles: still "on"
    log._store_ecu()
    rows = log._climate_rows()
    on = [r for r in rows if r[3]]
    assert 8 <= len(on) <= 10 and 8 <= len(rows) - len(on) <= 10
    assert all(km / s * 3600 == pytest.approx(60, abs=1) for km, _, s, _ in rows)
    assert log.stats()["climate"]["km_on"] == pytest.approx(len(on), abs=0.2)
    shown = _fuel_log_summary(None, log.stats())["climate"]
    assert shown["diff"] is None and shown["km_off"] > 0
    assert _fuel_log_summary(None, {"climate": {"km_on": "x"}})["climate"] is None
