"""Service reminder (src/vehicle/service_plan.py) and its form's API."""

import json

import pytest

from src.core.event_bus import EventBus
from src.dashboard.web_viewer import WebViewer, _service_plan_summary
from src.vehicle import service_plan as sp

T0 = 1_790_000_000.0


class Car:
    def __init__(self, path):
        self.now, self.bus, self.said = T0, EventBus(), []
        self.bus.subscribe("voice.announce", lambda t, v, ts: self.said.append(v["text"]))
        config = type("C", (), {"get": lambda _, k, d=None: str(path)})()
        self.plan = sp.ServicePlan(self.bus, config, wall_clock=lambda: self.now,
                                   clock=lambda: self.now)
        self.plan.start()

    def drive(self, odometer, days=0.0):
        self.now += days * sp.DAY_S + 60
        self.bus.publish("fuel.stats", {"odometer_now_est": odometer})

    def item(self):
        return self.bus.get_last("service.plan")[0]["items"][0]


OIL = {"item": "oil", "last_km": "100000", "months_ago": "0", "every_km": "15000", "every_months": 12}


@pytest.fixture
def car(tmp_path):
    return Car(tmp_path / "plan.json")


def test_kilometres_reminder_once_a_week_then_daily_when_overdue(car):
    assert car.plan.set_item(OIL) == {"ok": True}
    car.drive(101_000)
    assert (car.item()["km_left"], car.item()["level"], car.said) == (14_000, "ok", [])
    assert car.bus.get_last("service.km_remaining")[0] == 14_000
    car.drive(114_200)
    car.drive(114_300, days=2)
    assert car.said == ["Zbliża się wymiana oleju i filtrów. Zostało 800 kilometrów."]
    car.drive(114_400, days=6)
    assert len(car.said) == 2
    car.drive(115_100)
    car.drive(115_110, days=0.5)
    assert car.said[2:] == ["Serwis po terminie: wymiana oleju i filtrów."]
    assert car.bus.get_last("system.notifications")[0][-1]["desc"] == "Po terminie o 100 km."
    car.drive(115_120, days=0.6)
    assert len(car.said) == 4


def test_time_alone_works_without_the_odometer(car):
    car.plan.set_item({**OIL, "months_ago": "11,5"})
    car.drive(None)
    one = car.item()
    assert one["km_left"] is None and one["by"] == "days" and 10 <= one["days_left"] <= 16
    assert one["level"] == "soon" and "dni" in car.said[0]
    assert car.bus.get_last("service.km_remaining") is None


def test_the_reminder_survives_a_restart(car, tmp_path):
    car.plan.set_item(OIL)
    car.drive(114_500)
    again = Car(tmp_path / "plan.json")
    again.now = car.now
    again.drive(114_510)
    assert again.item()["km_left"] == 490 and again.said == []


def test_nothing_is_said_while_the_bcm_starts(car):
    car.plan.set_item(OIL)
    car.now += 5
    car.bus.publish("fuel.stats", {"odometer_now_est": 114_500})
    assert car.said == []


def test_done_now_starts_over_and_the_urgent_one_comes_first(car):
    car.plan.set_item(OIL)
    car.plan.set_item({"item": "belt", "last_km": 0, "months_ago": 50, "every_km": 120000, "every_months": 60})
    car.drive(114_500)
    assert car.item()["id"] == "oil"
    car.plan.set_item({**OIL, "last_km": 114_500})
    assert car.item()["id"] == "belt" and car.item()["km_left"] == 5_500


@pytest.mark.parametrize("change, error", [
    ({"item": "x"}, "bad_request"), ({"item": ["oil"]}, "bad_request"),
    ({"last_km": ""}, "last_km_range"), ({"last_km": "1e5"}, "last_km_range"),
    ({"months_ago": -1}, "months_ago_range"), ({"every_km": 10}, "every_km_range"),
    ({"every_months": 0}, "every_months_range")])
def test_bad_input_is_refused(car, change, error):
    assert car.plan.set_item({**OIL, **change}) == {"ok": False, "error": error}
    assert car.plan.plan()["items"] == []


@pytest.mark.parametrize("text", ["{", "[]", '{"items": {"oil": {"last_km": "x"}, "z": 1}}'])
def test_broken_file_is_an_empty_plan(tmp_path, text):
    (tmp_path / "plan.json").write_text(text)
    assert Car(tmp_path / "plan.json").plan.plan()["items"] == []


def test_failed_write_keeps_the_old_entry(car, monkeypatch):
    car.plan.set_item(OIL)

    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(sp, "atomic_write_json", full)
    assert car.plan.set_item({**OIL, "last_km": 1})["error"] == "write_failed"
    assert car.plan.plan()["items"][0]["last_km"] == 100_000


def test_summary_keeps_only_known_fields():
    good = sp.status("oil", {"last_km": 1, "last_ts": T0, "every_km": 15000, "every_months": 12}, 5.0, T0)
    out = _service_plan_summary({"odometer": 5, "items": [good, {"id": "<b>"}, "x", {**good, "last_ts": None}]})
    assert [i["id"] for i in out["items"]] == ["oil"] and "share" not in out["items"][0]
    assert _service_plan_summary(None) == {"odometer": None, "items": []}


def test_api_is_for_the_kiosk_only(car, tmp_path):
    client = WebViewer(event_bus=car.bus)._build_app().test_client()
    local = {"base_url": "http://127.0.0.1:5002"}
    assert client.post("/api/service/plan", json=OIL, **local).status_code == 409   # not running
    car.bus.publish(sp.INTERNALS_TOPIC, {"plan": car.plan})
    assert client.post("/api/service/plan", json=OIL, **local).get_json() == {"ok": True}
    assert json.loads((tmp_path / "plan.json").read_text())["items"]["oil"]["every_km"] == 15000
    bad = client.post("/api/service/plan", json={**OIL, "every_km": 1}, **local)
    assert (bad.status_code, bad.get_json()["error"]) == (400, "every_km_range")
    assert client.post("/api/service/plan", data="x", **local).status_code == 400
    away = client.post("/api/service/plan", json=OIL, environ_base={"REMOTE_ADDR": "10.0.0.7"}, **local)
    assert away.status_code == 403
