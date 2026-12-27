"""Engine trouble codes: Polish descriptions, clearing, answers of the API."""

import threading
import time

import pytest

from src.core.event_bus import EventBus
from src.dashboard.web_viewer import WebViewer
from src.obd.dtc import DTC_INFO, describe
from src.obd.edc15c7 import DTC_DESCRIPTIONS, EDC15C7Reader
from src.obd.kwp2000 import KWP2000


def test_description_of_an_egr_code():
    egr = describe("P0401", 0x62)
    assert egr["name"].startswith("EGR") and "zaślepionym" in egr["help"]
    assert egr["state"] == "present" and egr["cause"] == "Sygnał za niski"
    assert describe("P0401", 0x20)["state"] == "stored"
    assert describe("P0401", 0x00)["state"] == ""


def test_unknown_codes_are_not_guessed():
    assert describe("P1130", 0)["name"] == "Kod producenta (Fiat)"
    assert describe("P0999", 0)["name"] == "Kod bez opisu"
    assert set(DTC_DESCRIPTIONS) <= set(DTC_INFO)


@pytest.mark.parametrize("answers, nrc, groups, ok", [
    ([(0x54, b"")], None, [b"\xff\x00"], True),
    ([None, (0x54, b"")], 0x31, [b"\xff\x00", b"\x00\x00"], True),      # refused: its own group
    ([None, None], 0x22, [b"\xff\x00", b"\x00\x00"], False),
    ([None], None, [b"\xff\x00"], False)])                              # silence: no second try
def test_clear_request(monkeypatch, answers, nrc, groups, ok):
    kwp = KWP2000.__new__(KWP2000)
    kwp.last_nrc = nrc
    asked = []

    def send(sid, data=b""):
        assert sid == 0x14
        asked.append(data)
        return answers.pop(0)
    monkeypatch.setattr(kwp, "_send_request", send)
    assert kwp.clear_dtcs() is ok and asked == groups


class FakeKwp:
    """One EGR fault that is still there, one that is not."""
    last_nrc = None

    def __init__(self, ok=True):
        self.ok, self.codes, self.cleared = ok, [(0x0401, 0xE1), (0x0380, 0x20)], 0

    def read_dtcs(self):
        return self.codes

    def clear_dtcs(self):
        self.cleared += 1
        if self.ok:
            self.codes = self.codes[:1]
        return self.ok


@pytest.fixture
def car(request):
    bus, kwp = EventBus(), FakeKwp(getattr(request, "param", True))
    reader = EDC15C7Reader(kwp, bus, live_pids=[])
    stop = threading.Event()

    def poll():
        while not stop.wait(0.02):
            reader._service_dtc_requests()
    thread = threading.Thread(target=poll, daemon=True)
    thread.start()
    viewer = WebViewer(event_bus=bus)
    client = viewer._build_app().test_client()
    yield bus, kwp, client
    stop.set()
    thread.join(2)


def test_read_and_clear_through_the_api(car):
    _, _, client = car
    codes = client.get("/api/dtc/read").get_json()["codes"]
    assert [(c["code"], c["state"]) for c in codes] == [("P0401", "present"), ("P0380", "stored")]
    out = client.post("/api/dtc/clear").get_json()
    assert out["ok"] is True and [c["code"] for c in out["codes"]] == ["P0401"]


@pytest.mark.parametrize("car", [False], indirect=True)
def test_refused_clear(car):
    out = car[2].post("/api/dtc/clear").get_json()
    assert out == {"ok": False, "error": "refused"}


def test_never_while_driving(car):
    bus, kwp, client = car
    bus.publish("obd.speed", 40.0)
    answer = client.post("/api/dtc/clear")
    assert answer.status_code == 409 and answer.get_json()["error"] == "moving"
    time.sleep(0.1)
    assert kwp.cleared == 0
    bus.publish("obd.speed", 0.0)
    assert client.post("/api/dtc/clear").get_json()["ok"] is True
