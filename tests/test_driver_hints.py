"""Gear advice, the driver's speed threshold, the break reminder, the compass
(src/vehicle/driver_hints.py)."""

import json

import pytest

from src.audio import announce_api
from src.core.event_bus import EventBus
from src.core.notifications import TOPIC as NOTICES
from src.dashboard.web_viewer import _validate_config_update
from src.vehicle import driver_hints as dh


class _Config:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


class Car:
    """A module with its own clock; readings are put on the bus with it."""

    def __init__(self, path, **config):
        self.t = 1_800_000_000.0
        self.bus = EventBus()
        self.config = _Config(**{"driver_hints.state_path": str(path), **config})
        self.said, self.toasts = [], []
        self.bus.subscribe(announce_api.TOPIC, lambda t, v, ts: self.said.append(v["text"]))
        self.bus.subscribe(NOTICES, lambda t, v, ts: self.toasts.append(v[-1]["title"]))
        self.restart()

    def restart(self):
        self.hints = dh.DriverHints(self.bus, self.config, wall_clock=lambda: self.t)

    def drive(self, seconds, step=0.5, **readings):
        topics = {"speed": "obd.speed", "rpm": "obd.rpm", "load": "obd.injector_qty",
                  "gps": "gps.speed", "course": "gps.heading"}
        end = self.t + seconds
        while self.t < end:
            self.t += step
            for name, value in readings.items():
                self.bus._last_values[topics[name]] = (value, self.t)
            self.hints.tick()

    def value(self, topic):
        last = self.bus.get_last(topic)
        return last[0] if last else None


@pytest.fixture()
def car(tmp_path):
    return Car(tmp_path / "hints.json")


R = dh.KMH_PER_1000


@pytest.mark.parametrize("speed, rpm, gear", [
    (R[0] * 2, 2000, 1), (R[2] * 2, 2000, 3), (R[4] * 2.5, 2500, 5),
    (50, 900, None),            # clutch pressed: no gear is that long
    (3, 900, None), (None, 2000, None), (60, None, None),
])
def test_engaged_gear(speed, rpm, gear):
    assert dh.engaged_gear(speed, rpm, R) == gear


@pytest.mark.parametrize("gear, rpm, load, advice", [
    (3, 2500, 10, 4),           # cruising: change up
    (3, 2500, 35, None),        # accelerating hard: let it rev
    (3, 3600, 35, 4),           # ...but not for ever
    (3, 1900, 10, None),
    (5, 3500, 10, None),        # there is no sixth
    (1, 2300, 10, None),        # second would drop below 1500
    (4, 1100, 35, 3),           # labouring
    (4, 1100, 5, None),         # slow but no load: coasting
    (3, 2500, None, 4),
])
def test_advised_gear(gear, rpm, load, advice):
    assert dh.advised_gear(gear, R[gear - 1] * rpm / 1000, rpm, load, R) == advice


def test_hint_needs_a_moment_and_goes_at_once(car):
    fast = {"speed": R[2] * 2.5, "rpm": 2500, "load": 10}
    car.drive(0.5, **fast)
    assert car.value("drive.gear") == 3 and car.value("drive.gear_hint") is None
    car.drive(1.5, **fast)
    assert car.value("drive.gear_hint") == 4
    car.drive(0.5, speed=R[3] * 1.78, rpm=1780, load=10)
    assert (car.value("drive.gear"), car.value("drive.gear_hint")) == (4, None)


def test_no_gear_from_gps_speed_alone(car):
    car.drive(3, gps=R[2] * 2.5, rpm=2500, load=10)
    assert car.value("drive.gear") is None


def test_speed_warning_once_per_crossing(car):
    car.drive(3, speed=142)                     # within the tolerance
    assert car.value("drive.speed_over") == 0
    car.drive(5, speed=146)
    assert car.value("drive.speed_over") == 140 and car.toasts == ["Za szybko"]
    car.drive(5, speed=141)                     # not below the limit yet
    assert car.value("drive.speed_over") == 140
    car.drive(1, speed=139)
    assert car.value("drive.speed_over") == 0
    car.drive(5, speed=146)                     # too soon for another toast
    assert car.value("drive.speed_over") == 140 and car.toasts == ["Za szybko"]
    assert car.said == []


def test_speed_warning_off_and_changed_live(car):
    car.config.values["driver_hints.speed.limit_kmh"] = 0
    car.hints._on_config("config.changed", None)
    car.drive(5, speed=200)
    assert car.value("drive.speed_over") == 0
    car.config.values["driver_hints.speed.limit_kmh"] = 90
    car.config.values["driver_hints.speed.voice"] = True
    car.hints._on_config("config.changed", None)
    car.drive(5, speed=100)
    assert car.value("drive.speed_over") == 90
    assert car.said == ["Przekroczone 90 kilometrów na godzinę."]


def test_break_after_two_hours_then_every_half_hour(car):
    car.drive(119 * 60, step=2, gps=90)
    assert car.said == [] and car.value("drive.break_due") == 0
    car.drive(2 * 60, step=2, gps=90)
    assert car.said == ["Jedziesz już dwie godziny bez przerwy. Zrób krótki postój."]
    assert car.toasts == ["Czas na przerwę"] and car.value("drive.break_due") >= 120
    car.drive(31 * 60, step=2, gps=90)
    assert car.said[1:] == ["Jedziesz już dwie i pół godziny bez przerwy. Zrób krótki postój."]


def test_a_short_stop_does_not_count_as_a_break(car):
    car.drive(110 * 60, step=2, gps=90)
    car.drive(10 * 60, step=2, gps=0)
    car.drive(11 * 60, step=2, gps=90)
    assert len(car.said) == 1


def test_a_real_stop_starts_over(car):
    car.drive(110 * 60, step=2, gps=90)
    car.drive(16 * 60, step=2, gps=0)
    car.drive(100 * 60, step=2, gps=90)
    assert car.said == []


def test_driving_time_survives_the_engine_stop(car):
    car.drive(115 * 60, step=2, gps=90)
    car.t += 5 * 60                             # refuelling, BCM without power
    car.restart()
    car.drive(8 * 60, step=2, gps=90)
    assert len(car.said) == 1
    car.t += 20 * 60                            # a proper break
    car.restart()
    car.drive(60, step=2, gps=90)
    assert car.value("drive.break_due") == 0


def test_break_switched_off(tmp_path):
    car = Car(tmp_path / "h.json", **{"driver_hints.break.enabled": False})
    car.drive(130 * 60, step=2, gps=90)
    assert car.said == [] and car.value("drive.break_due") == 0


@pytest.mark.parametrize("text", ["", "{", "[]", '{"driven_s": "x"}', '{"driven_s": 1e9}'])
def test_broken_state_file_starts_from_zero(tmp_path, text):
    path = tmp_path / "h.json"
    path.write_text(text)
    assert Car(path).hints._driven == 0


def test_course_is_kept_while_standing(car):
    car.drive(1, gps=50, course=359.7)
    assert car.value("drive.heading") == 0
    car.drive(1, gps=50, course=92.2)
    car.drive(5, gps=1, course=301.0)
    assert car.value("drive.heading") == 92


def test_bad_ratios_fall_back(tmp_path):
    for bad in ([5], [9, 8], ["a", "b"], [0, 5], "x"):
        assert dh.load_settings(_Config(**{"driver_hints.gear.kmh_per_1000": bad})
                                ).kmh_per_1000 == dh.KMH_PER_1000


@pytest.mark.parametrize("text, size", [
    ("205/55 R16", (205, 55, 16)), ("195/65r15", (195, 65, 15)), ("205/55 ZR16", (205, 55, 16)),
    ("205/55", None), ("999/55 R16", None), ("", None), (None, None), (195, None)])
def test_tyre_size(text, size):
    assert dh.tyre_size(text) == size


def test_ratios_follow_the_tyres_on_the_car(car):
    winter = dh.load_settings(car.config)
    assert (winter.tyre_set, winter.tyres["winter"]) == ("winter", "195/65 R15")
    assert winter.kmh_per_1000 == dh.ratios_for((195, 65, 15))
    car.config.values["driver_hints.tyres.set"] = "summer"
    car.hints._on_config("config.changed", None)
    assert car.hints.cfg.kmh_per_1000 == dh.ratios_for((205, 55, 16)) != winter.kmh_per_1000
    # The two sets differ by 0.4 %, so either finds the right gear.
    car.drive(1, speed=winter.kmh_per_1000[3] * 2, rpm=2000)
    assert car.value("drive.gear") == 4


def _days(*pairs):
    return [{"day": "x", "low": low, "high": high} for low, high in pairs]


COLD, MILD, WARM = _days((1, 8), (2, 9), (0, 7)), _days((5, 12), (6, 13), (4, 11)), _days((7, 18), (9, 20), (8, 17))


@pytest.mark.parametrize("tyres, forecast, month, wanted", [
    ("summer", COLD, 11, "winter"), ("summer", MILD, 11, None), ("summer", COLD, 5, None),
    ("winter", WARM, 4, "summer"), ("winter", MILD, 4, None), ("winter", WARM, 2, None),
    ("winter", COLD, 11, None), ("summer", WARM, 6, None),
    ("summer", COLD[:2], 11, None), ("summer", None, 11, None),
    ("summer", [None, 3, {}], 11, None), ("summer", _days((1, "x"), (1, 2), (1, 2)), 11, None)])
def test_tyres_wanted(tyres, forecast, month, wanted):
    assert dh.tyres_wanted(tyres, forecast, month) == wanted


class TestTyreReminder:
    @pytest.fixture()
    def autumn(self, car):
        car.t = 1_795_000_000.0                 # November 2026
        car.config.values["driver_hints.tyres.set"] = "summer"
        car.restart()
        self.weather(car, COLD)
        return car

    @staticmethod
    def weather(car, forecast, source="live", age=60, lat=52.0):
        for topic, value in {"weather.forecast": forecast, "weather.lat": lat, "weather.lon": 21.0,
                             "weather.status": {"source": source, "last_ok_ts": car.t - age},
                             "gps.lat": 52.1, "gps.lon": 21.1}.items():
            car.bus._last_values[topic] = (value, car.t)

    def test_once_a_week_until_changed(self, autumn):
        autumn.drive(200, step=2)
        assert autumn.toasts == ["Czas na zimowe opony"]
        assert autumn.said == ["Idą chłodne dni. Czas zmienić opony na zimowe."]
        autumn.t += 3 * 86400
        autumn.restart()                        # kept over the engine stop
        self.weather(autumn, COLD)
        autumn.drive(70, step=2)
        assert len(autumn.said) == 1
        autumn.t += 5 * 86400
        self.weather(autumn, COLD)
        autumn.drive(70, step=2)
        assert len(autumn.said) == 2
        autumn.config.values["driver_hints.tyres.set"] = "winter"
        autumn.hints._on_config("config.changed", None)
        autumn.t += 8 * 86400
        self.weather(autumn, COLD)
        autumn.drive(70, step=2)
        assert len(autumn.said) == 2

    @pytest.mark.parametrize("change", [{"source": "demo"}, {"age": 86400}, {"lat": 60.0}])
    def test_only_real_recent_local_weather(self, autumn, change):
        self.weather(autumn, COLD, **change)
        autumn.drive(70, step=2)
        assert autumn.said == []

    def test_switched_off(self, autumn):
        autumn.config.values["driver_hints.tyres.remind"] = False
        autumn.hints._on_config("config.changed", None)
        autumn.drive(70, step=2)
        assert autumn.said == []


def test_measured_ratios_win_and_bad_tyres_fall_back():
    own = [8, 14, 22, 30, 40]
    assert dh.load_settings(_Config(**{"driver_hints.gear.kmh_per_1000": own})).kmh_per_1000 == tuple(own)
    bad = dh.load_settings(_Config(**{"driver_hints.tyres.set": ["x"], "driver_hints.tyres.winter": "<b>"}))
    assert (bad.tyre_set, bad.tyres) == ("winter", dh.TYRES)


@pytest.mark.parametrize("value, ok", [("winter", True), ("summer", True), ("all", False), (["winter"], False)])
def test_tyre_choice_in_settings(value, ok):
    updates, error = _validate_config_update({"tyre_set": value})
    assert (error is None) is ok
    assert updates == ([("tyre_set", "driver_hints.tyres.set", value)] if ok else [])


@pytest.mark.parametrize("value, ok", [
    (0, True), (130, True), (90.0, True), (20, False), (300, False), (True, False),
    ("90", False), (None, False), (90.5, False)])
def test_settings_accept_only_sensible_limits(value, ok):
    updates, error = _validate_config_update({"speed_warn_kmh": value})
    assert (error is None) is ok
    if ok:
        assert updates == [("speed_warn_kmh", "driver_hints.speed.limit_kmh", int(value))]


def test_state_file_is_plain_json(car):
    car.drive(61, step=1, gps=90)
    car.hints._save(car.t)
    with open(car.hints.path, encoding="utf-8") as f:
        assert json.load(f)["driven_s"] > 50
