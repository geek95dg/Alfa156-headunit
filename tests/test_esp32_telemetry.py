"""Pola protokołu ekraniku 2" (src/dashboard/esp32_telemetry.py)."""

import re
from pathlib import Path

import pytest

from src.core.event_bus import EventBus
from src.core.notifications import TOPIC as NOTICES
from src.core.notifications import publish_notification
from src.dashboard import esp32_telemetry as tel
from src.dashboard.esp32_link import KEY_ORDER, Esp32DisplayLink

NOW = 1_800_000_000.0
REPO = Path(__file__).resolve().parent.parent


class _Config:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def fields(values, age=0.0, config=None):
    """Pola z wartości, które przyszły ``age`` sekund temu."""
    bus = {topic: (value, NOW - age) for topic, value in values.items()}
    return tel.telemetry_fields(bus.get, config, now=NOW)


def test_every_key_is_there_and_empty_without_data():
    out = fields({})
    assert set(out) == set(tel.TELEMETRY_KEYS)
    known = {k: v for k, v in out.items() if v not in ("",)}
    assert known.pop("CLOCK").count(":") == 1
    assert known == {"THEME": "0", "STYLE": "0", "RUN": "0", "CALL": "0||"}


def test_numbers():
    out = fields({"trip.instant_consumption": 5.84, "trip.fuel_rate": 0.72, "trip.avg_consumption": 6.2,
                  "trip.estimated_range": 631.7, "obd.coolant_temp": 88.4, "obd.boost": -0.04,
                  "obd.boost_wanted": 1.02, "obd.battery_voltage": 14.13, "obd.speed": 87.4,
                  "gps.speed": 90, "obd.rpm": 2637, "env.temperature": -0.3,
                  "fuel.stats": {"ecu_recent": {"l100": 6.0}, "ecu_since_refuel": None},
                  "drive.gear": 4, "drive.gear_hint": 5, "drive.heading": 0, "drive.speed_over": 0})
    assert [out[k] for k in ("INST", "FLOW", "AVG", "AVG100", "AVGREF")] == ["5.8", "0.7", "6.2", "6.0", ""]
    assert [out[k] for k in ("RANGE", "COOL", "BOOST", "BOOSTW", "BATT")] == ["632", "88", "0.0", "1.0", "14.1"]
    assert [out[k] for k in ("SPEED", "RPM", "EXT")] == ["87", "2650", "0"]
    assert [out[k] for k in ("GEAR", "HINT", "HEAD", "OVER")] == ["4", "5", "0", ""]


@pytest.mark.parametrize("key, topic, value, age", [
    ("SPEED", "obd.speed", 87, 8), ("INST", "trip.instant_consumption", 5.8, 8),
    ("COOL", "obd.coolant_temp", 88, 90), ("RPM", "obd.rpm", 2000, 8),
    ("EXT", "env.temperature", 4, 400), ("STYLE", "trip.style_l100", 6, 20)])
def test_old_readings_disappear(key, topic, value, age):
    assert fields({topic: value})[key] not in ("", "0")
    assert fields({topic: value}, age=age)[key] in ("", "0")


def test_gps_speed_when_the_ecu_is_silent():
    bus = {"obd.speed": (50, NOW - 30), "gps.speed": (62.0, NOW)}
    assert tel.telemetry_fields(bus.get, None, now=NOW)["SPEED"] == "62"


@pytest.mark.parametrize("bad", [True, "88", float("nan"), None, [], 900])
def test_nonsense_is_not_shown(bad):
    out = fields({"obd.coolant_temp": bad, "fuel.stats": bad, "nav.step": bad, "bt.call_info": bad,
                  "drive.gear": bad, "weather.current": bad, "weather.status": bad, NOTICES: bad})
    assert (out["COOL"], out["GEAR"], out["NAV"], out["ALERT"], out["EXT"]) == ("",) * 5


@pytest.mark.parametrize("l100, style", [(4.9, "1"), (5.0, "2"), (7.0, "3"), (9.9, "3"), (10.0, "4")])
def test_style_uses_the_trip_screen_limits(l100, style):
    assert fields({"trip.style_l100": l100})["STYLE"] == style


def test_demo_weather_is_not_a_temperature():
    weather = {"temp": 7.6}
    assert fields({"weather.current": weather, "weather.status": {"source": "demo"}})["EXT"] == ""
    assert fields({"weather.current": weather, "weather.status": {"source": "live"}})["EXT"] == "8"


@pytest.mark.parametrize("step, arrow, label", [
    ({"maneuver": "turn", "side": "right"}, "right", "W prawo"),
    ({"maneuver": "turn", "side": ""}, "neutral", "Skręt"),
    ({"maneuver": "u_turn", "side": "left"}, "uturn", "Zawróć"),
    ({"maneuver": "roundabout", "exit": 2}, "rb_2", "Rondo, 2. zjazd"),
    ({"maneuver": "roundabout", "exit": 0}, "rb_0", "Rondo"),
    ({"maneuver": "unknown"}, "neutral", "Następny manewr"),
    ({"maneuver": ["x"]}, "neutral", "Następny manewr"),
    ({"maneuver": "turn", "side": "left", "rerouting": True}, "left", "Przeliczam trasę…")])
def test_navigation(step, arrow, label):
    out = tel.nav_fields(step)
    assert (out["NAV"], out["NAVTXT"]) == (arrow, label)


def test_navigation_details_and_end():
    out = tel.nav_fields({"maneuver": "straight", "street": "al. Grunwaldzka\n|x", "m": 350, "s": 40})
    assert (out["STREET"], out["NAVM"], out["NAVS"]) == ("al. Grunwaldzka x", "350", "40")
    assert set(tel.nav_fields(None).values()) == {""}


def test_every_arrow_exists_in_the_firmware():
    header = (REPO / "arduino/esp32_cluster/assets_icons.h").read_text(encoding="utf-8")
    drawn = set(re.findall(r'\{"([a-z0-9_]+)"', header))
    arrows = {arrow for sides in tel._SIDED.values() for arrow, _ in sides.values()}
    assert arrows | {"rb_0", "rb_1", "rb_2", "rb_3", "neutral"} <= drawn


def test_every_alert_icon_exists_in_the_firmware():
    header = (REPO / "arduino/esp32_cluster/assets_icons.h").read_text(encoding="utf-8")
    drawn = set(re.findall(r'\{"([a-z0-9_]+)"', header))
    assert {f"al_{name}" for name in tel._ALERT_ICONS.values()} <= drawn


def test_call():
    info = {"name": "Anna | Kowalska", "number": "600123456"}
    assert fields({"bt.call_state": "incoming", "bt.call_info": info})["CALL"] == "1|Anna Kowalska|600123456"
    assert fields({"bt.call_state": "active", "bt.call_info": {}})["CALL"] == "3||"
    assert fields({"bt.call_state": "idle", "bt.call_info": info})["CALL"] == "0||"


class TestAlerts:
    def _bus(self, *entries):
        bus = EventBus()
        for title, severity, icon, key in entries:
            publish_notification(bus, title, "opis", severity=severity, icon=icon, ttl=10, key=key, now=NOW)
        return bus

    def _alert(self, bus, now=NOW):
        return tel.telemetry_fields(bus.get_last, None, now=now)["ALERT"].split("|")

    def test_newest_of_the_most_serious(self):
        bus = self._bus(("Gorący silnik", "danger", "device_thermostat", "a"),
                        ("Czas na przerwę", "warning", "coffee", "b"))
        assert self._alert(bus)[1:] == ["2", "temp", "Gorący silnik", "opis"]

    def test_number_tells_two_alerts_apart(self):
        one = self._alert(self._bus(("A", "warning", "coffee", "a")))[0]
        two = self._alert(self._bus(("A", "warning", "coffee", "a")))[0]
        assert one.isdigit() and one != two

    @pytest.mark.parametrize("icon, key, level, drawn", [
        ("car_crash", "engine_dtc:P0401", "2", "engine"), ("ac_unit", "engine_coolant_cold", "1", "engine"),
        ("ac_unit", "weather_icing", "1", "snow"), ("build", "service_oil", "2", "wrench")])
    def test_icon_and_level(self, icon, key, level, drawn):
        assert self._alert(self._bus(("A", "warning", icon, key)))[1:3] == [level, drawn]

    def test_expires(self):
        assert self._alert(self._bus(("A", "warning", "coffee", "a")), NOW + 11) == [""]

    @pytest.mark.parametrize("entry", [
        ("Za szybko", "warning", "speed", "speed_over"), ("Brak mikrofonu", "warning", "mic_off", "v"),
        ("Zapisano tankowanie", "info", "local_gas_station", "f")])
    def test_not_for_the_cluster(self, entry):
        assert self._alert(self._bus(entry)) == [""]


def test_theme():
    for theme, code in (("corsa", "2"), ("studio", "1"), ("nieznany", "0"), (["x"], "0")):
        assert fields({}, config=_Config(**{"display.dashboard.theme": theme}))["THEME"] == code


def test_lines_fit_the_firmware_buffer():
    long = "ż" * 500
    out = fields({"nav.step": {"maneuver": "turn", "street": long},
                  "bt.call_state": "incoming", "bt.call_info": {"name": long, "number": long},
                  NOTICES: [{"id": "1", "severity": "danger", "icon": "build", "title": long,
                             "desc": long, "ts": NOW, "ttl": 9}]})
    header = (REPO / "arduino/esp32_cluster/protocol.h").read_text(encoding="utf-8")
    limit = int(re.search(r"PROTO_LINE_MAX\s*=\s*(\d+)", header).group(1))
    for key, value in out.items():
        assert len(f"{key}:{value}".encode()) < limit, key


def test_link_sends_telemetry_and_survives_its_failure(monkeypatch):
    link = Esp32DisplayLink(_Config(), EventBus())
    link.bus.publish("obd.speed", 87)
    assert "SPEED:87\n" in link.pending_lines()
    assert link.pending_lines() == []

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr("src.dashboard.esp32_link.telemetry_fields", boom)
    link.bus.publish("bt.media_title", "Nightcall")
    assert "TITLE:Nightcall\n" in link.pending_lines()
    assert set(KEY_ORDER) >= set(tel.TELEMETRY_KEYS)
