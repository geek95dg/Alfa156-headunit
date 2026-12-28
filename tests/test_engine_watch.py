"""Warnings about engine readings out of the ordinary (src/obd/engine_watch.py)."""

import json

import pytest

from src.audio.announce_api import validate_request
from src.core.event_bus import EventBus
from src.dashboard.web_viewer import _engine_alerts_json
from src.obd.engine_watch import EngineWatch


class Car:
    """One round of readings a second, as the ECU sends them."""

    def __init__(self, path, config=None):
        self.now, self.bus = 1000.0, EventBus()
        self.said, self.toasts, self.asked = [], [], 0
        settings = {"engine_watch.state_path": str(path), **(config or {})}
        self.config = type("C", (), {"get": lambda _, k, d=None: settings.get(k, d)})()
        self.bus.subscribe("voice.announce", lambda t, v, ts: self.said.append(v))
        self.bus.subscribe("obd.dtc.read_request", self._asked)
        self.watch = EngineWatch(self.bus, self.config, clock=lambda: self.now)
        self.watch.start()

    def _asked(self, *_):
        self.asked += 1

    def run(self, seconds, rpm=2500, **values):
        good = {"speed": 90.0, "coolant_temp": 88.0, "battery_voltage": 14.0,
                "boost_wanted": 0.8, "boost": 0.8, "rail_wanted": 600.0, "rail_pressure": 600.0,
                "air_wanted": 500.0, "air_mass": 500.0, **values}
        for _ in range(seconds):
            self.now += 1
            self.bus.publish("obd.rpm", rpm)
            for name, value in good.items():
                self.bus.publish(f"obd.{name}", value)

    def codes(self, *codes, state="present"):
        self.bus.publish("obd.dtc.codes", [{"code": c, "name": f"Opis {c}", "state": state}
                                           for c in codes])

    @property
    def alerts(self):
        last = self.bus.get_last("engine.alerts")
        return [a["key"] for a in last[0]] if last else []


@pytest.fixture
def car(tmp_path):
    return Car(tmp_path / "watch.json")


def test_a_healthy_engine_says_nothing(car):
    car.run(60, rpm=850, speed=0.0, coolant_temp=20.0, battery_voltage=12.4)   # just started
    car.run(3000)
    car.run(60, rpm=850, speed=0.0, boost_wanted=0.0, boost=0.0, rail_wanted=280, rail_pressure=290)
    assert car.said == [] and car.alerts == []


@pytest.mark.parametrize("values, key, priority", [
    ({"coolant_temp": 108.0}, "coolant_hot", "high"),
    ({"coolant_temp": 102.0}, "coolant_warm", "normal"),
    ({"battery_voltage": 12.6}, "charging_low", "normal"),
    ({"battery_voltage": 15.6}, "charging_high", "high"),
    ({"boost": 0.4}, "boost_low", "normal"),
    ({"boost": 1.2}, "boost_high", "high"),
    ({"rail_pressure": 420.0}, "rail", "normal"),
    ({"rail_pressure": 800.0}, "rail", "normal"),
    ({"air_mass": 300.0}, "air_low", "normal"),
])
def test_a_lasting_fault_is_shown_and_spoken_once(car, values, key, priority):
    car.run(200)
    car.run(120, **values)
    assert car.alerts == [key] and len(car.said) == 1
    assert car.said[0]["priority"] == priority and validate_request(car.said[0]) is not None
    toast = car.bus.get_last("system.notifications")[0][-1]
    assert toast["key"] == f"engine_{key}" and toast["desc"]


@pytest.mark.parametrize("values, seconds", [
    ({"boost": 0.1}, 3), ({"boost": 1.5}, 3), ({"coolant_temp": 108.0}, 4),
    ({"battery_voltage": 12.0}, 50), ({"rail_pressure": 300.0}, 4), ({"air_mass": 100.0}, 4)])
def test_a_moment_is_not_a_fault(car, values, seconds):
    car.run(200)
    for _ in range(5):
        car.run(seconds, **values)
        car.run(5)
    assert car.said == []


def test_more_air_than_asked_is_what_a_blocked_egr_does(car):
    car.run(300, air_mass=900.0)
    assert car.said == []


def test_low_voltage_right_after_the_start_and_with_the_engine_off(car):
    car.run(110, rpm=900, battery_voltage=12.2)
    car.run(600, rpm=0, battery_voltage=12.2)
    assert car.said == []


def test_low_boost_does_not_count_without_load(car):
    car.run(100, rpm=1200, boost_wanted=0.6, boost=0.1)
    car.run(100, rpm=2500, boost_wanted=0.4, boost=0.0)
    assert car.said == []


def test_a_cold_engine_after_twenty_minutes_on_the_road(car):
    car.run(1100, coolant_temp=62.0)
    assert car.said == []
    car.run(150, coolant_temp=62.0)
    assert car.alerts == ["coolant_cold"] and len(car.said) == 1


def test_warning_goes_away_and_danger_is_repeated(car):
    car.run(200)
    car.run(700, coolant_temp=110.0)
    assert len(car.said) == 3                       # at once, then every five minutes
    car.run(30)
    assert car.alerts == []
    car.run(60, coolant_temp=110.0)                 # said a moment ago
    assert car.alerts == ["coolant_hot"] and len(car.said) == 3


def test_lost_link_takes_everything_back(car):
    car.run(200)
    car.run(10, rail_pressure=300.0)
    assert car.alerts == ["rail"]
    car.bus.publish("obd.fuel_rate", None)
    assert car.alerts == []


def test_limits_come_from_the_a1_bar(tmp_path):
    car = Car(tmp_path / "w.json", {"a1_gauges.coolant.warn_above_c": 95,
                                    "a1_gauges.coolant.hot_above_c": 98})
    car.run(20, coolant_temp=99.0)
    assert car.alerts == ["coolant_hot"]


def test_codes_are_read_once_the_link_is_up_and_then_now_and_again(car):
    car.run(15)
    assert car.asked == 0
    car.run(10)
    assert car.asked == 1
    car.run(1000)
    assert car.asked == 2


def test_only_new_codes_are_announced(car, tmp_path):
    car.codes("P0380")                              # the first read ever: what the car has
    assert car.said == []
    car.codes("P0380", "P0299", "P0401")            # the EGR is on the ignore list
    assert car.alerts == ["dtc:P0299"] and len(car.said) == 1
    assert "Opis P0299" in car.said[0]["text"]
    car.codes("P0380", "P0299", "P0401")
    assert len(car.said) == 1
    assert json.loads((tmp_path / "watch.json").read_text())["codes"] == ["P0299", "P0380", "P0401"]
    later = Car(tmp_path / "watch.json")            # the next drive
    later.codes("P0380", "P0299")
    assert later.said == []
    later.codes("P0380", "P0299", "P0100", state="pending")
    assert later.said == []


def test_codes_left_after_clearing_are_known_but_a_later_one_is_new(car):
    car.codes("P0299")
    car.bus.publish("obd.dtc.cleared", True)
    car.codes("P0335")                              # on screen already
    car.codes("P0335")
    assert car.said == []
    car.codes("P0335", "P0299")
    assert car.alerts == ["dtc:P0299"]


def test_no_answer_changes_nothing(car):
    car.codes("P0299")
    car.bus.publish("obd.dtc.codes", None)
    car.codes("P0299")
    assert car.said == []


def test_broken_state_file_starts_anew(tmp_path):
    (tmp_path / "w.json").write_text("{")
    car = Car(tmp_path / "w.json")
    car.codes("P0299")
    assert car.said == []


def test_only_clean_alerts_reach_the_screen():
    out = _engine_alerts_json([{"severity": "x", "title": "a\nb", "desc": None}, "x"])
    assert out == [{"severity": "warning", "title": "a b", "desc": ""}]
    assert _engine_alerts_json("x") == []
