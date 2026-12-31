"""Crash SMS and Traccar over the LTE modem (src/network/modem_agent.py).

No modem, no network: ``mmcli`` is a fake runner, HTTP a fake ``traccar_get``.
The agent's own logic is covered by test_bcm_agent*.py; here it is checked
that it runs inside BCM and reaches the modem — and nothing else.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.dashboard.web_viewer import _car_phone_agent_summary
from src.network import car_phone_agent as cpa
from src.network import modem_agent as ma
from src.safety import crash_detect as cd
from src.safety import crash_sms as cs

REPO = Path(__file__).resolve().parent.parent
NUM = "+48601234567"                    # a test value
EID = "ab" * 16
SMS = "/org/freedesktop/ModemManager1/SMS/{}"
POS = {"lat": 52.22968, "lon": 21.01223, "speed": 72.0, "heading": 90.0, "alt": 110.0,
       "fix": True, "source": "serial"}


def modem_json(state="connected", signal="64", **generic):
    return json.dumps({"modem": {"generic": {
        "state": state, "signal-quality": {"value": signal, "recent": "yes"}, **generic},
        "3gpp": {"registration-state": "home"}}})


class FakeMmcli:
    """ModemManager in miniature."""

    def __init__(self):
        self.calls = []
        self.modem = (0, modem_json(), "")
        self.send = (0, "successfully sent the SMS", "")
        self.objects = {}
        self.on_timeout = "unknown"     # what a timed-out SMS really became

    def __call__(self, argv, stdin, timeout):
        assert argv[0] == "mmcli", argv         # never su, termux-*, am …
        assert stdin is None and timeout > 0
        self.calls.append(list(argv))
        create = next((a for a in argv if a.startswith("--messaging-create-sms=")), None)
        if create:
            m = re.fullmatch(r'--messaging-create-sms=number="(\+\d+)",text="([^"]*)"', create)
            assert m, create
            path = SMS.format(len(self.objects))
            self.objects[path] = {"number": m[1], "text": m[2], "state": "unknown"}
            return 0, f"Successfully created new SMS: {path}", ""
        if "--send" in argv:
            path = argv[argv.index("-s") + 1]
            self.objects[path]["state"] = "sent" if self.send[0] == 0 else self.on_timeout
            return self.send
        if "-s" in argv:
            obj = self.objects[argv[argv.index("-s") + 1]]
            return 0, json.dumps({"sms": {"properties": {"state": obj["state"]}}}), ""
        assert argv == ["mmcli", "-m", "any", "-J"], argv
        return self.modem

    def sent(self):
        return [(o["number"], o["text"]) for o in self.objects.values() if o["state"] == "sent"]


class Clock:
    def __init__(self):
        self.mono, self.wall = 1000.0, 1_763_000_000.0

    def advance(self, s):
        self.mono += s
        self.wall += s


def make_config(**over):
    cfg = {"modules": {"modem_agent": True, "crash_sms": True, "traccar": False},
           "crash_detection": {"sms": {"recipients": [NUM], "dry_run": False,
                                       "allow_gps": True}}}
    cfg["modules"].update(over)
    return cfg


@pytest.fixture
def env(tmp_path):
    clock, bus, mm, urls = Clock(), EventBus(), FakeMmcli(), []

    def make(config=None):
        a = ma.ModemAgent(config or make_config(), bus, state_dir=str(tmp_path / "modem_agent"),
                          clock=lambda: clock.mono, wall_clock=lambda: clock.wall, runner=mm,
                          core_clock=lambda: clock.mono,
                          traccar_get=lambda url, t: (urls.append(url), (200, ""))[1])
        for topic, callback in a._subscriptions():
            bus.subscribe(topic, callback)
        a.poll()                        # health
        a.poll()                        # the config pushed, confirmed
        return a

    def run(agent, seconds):
        """The scheduler thread's work for ``seconds`` of fake time."""
        for _ in range(int(seconds)):
            for _ in range(8):
                agent.core.step()
            clock.advance(1)

    return SimpleNamespace(clock=clock, bus=bus, mm=mm, urls=urls, make=make, run=run)


class TestModemState:
    @pytest.mark.parametrize("answer, state, signal", [
        ((0, modem_json(), ""), "ok", 64),
        ((0, modem_json("registered"), ""), "ok", 64),
        ((0, modem_json("searching", "0"), ""), "searching", 0),
        ((0, modem_json("locked"), ""), "pin", 64),
        ((0, modem_json("failed", **{"state-failed-reason": "sim-missing"}), ""), "no_sim", 64),
        ((0, modem_json("failed", **{"state-failed-reason": "unknown"}), ""), "error", 64),
        ((1, "", "error: couldn't find modem"), "no_modem", None),
        ((1, "", "error: No modems were found"), "no_modem", None),
        ((127, "", "not found"), "no_mmcli", None),
        ((0, "garbage", ""), "error", None),
        ((0, "[]", ""), "error", None),
    ])
    def test_parse(self, answer, state, signal):
        assert ma.parse_modem(*answer) == (state, signal)

    def test_denied(self):
        obj = json.loads(modem_json("enabled"))
        obj["modem"]["3gpp"]["registration-state"] = "denied"
        assert ma.parse_modem(0, json.dumps(obj), "")[0] == "denied"


class TestSms:
    def test_real_test_sms_goes_out_and_is_verified(self, env):
        a = env.make()
        assert a.state["state"] == "ok"
        assert a.test_sms(real=True)["ok"] is True
        env.run(a, 60)
        sent = env.mm.sent()
        assert len(sent) == 1 and sent[0][0] == NUM
        assert a.core.health()["last_verified_test_ts"] is not None

    def test_dry_run_sends_nothing(self, env):
        cfg = make_config()
        cfg["crash_detection"]["sms"]["dry_run"] = True
        a = env.make(cfg)
        assert a.test_sms()["ok"] is True
        env.run(a, 60)
        assert env.mm.objects == {}

    def test_crash_from_gps_to_sms(self, env, tmp_path):
        """The whole way: a GPS-only event → countdown → SMS from the modem."""
        cfg = make_config()
        a = env.make(cfg)
        env.bus.publish("gps.position", POS)
        assert a.test_sms(real=True)["ok"] is True      # the owner's check first
        env.run(a, 60)
        a.poll()
        before = len(env.mm.sent())
        m = cs.CrashSms(cfg, env.bus, agent_getter=lambda: a, clock=lambda: env.clock.mono,
                        wall_clock=lambda: env.clock.wall, state_path=str(tmp_path / "c.json"))
        m.subscribe()
        m.run_once()
        env.bus.publish(cd.TOPIC_DETECTED, {
            "event_id": EID, "ts": env.clock.wall, "source": "gps", "sms_eligible": True,
            "lat": POS["lat"], "lon": POS["lon"], "fix_age_s": 1.0, "sats": 9,
            "speed_before_kmh": 72.0, "dv_kmh": 60.0, "peak_g": None, "heading": 90.0})
        m.run_once()
        state = env.bus.get_last(cs.TOPIC_STATE)
        state = state[0] if isinstance(state, tuple) else getattr(state, "value", state)
        assert state["state"] == "pending" and state["dry_run"] is False, state
        env.run(a, 10)
        assert len(env.mm.sent()) == before             # still counting down
        env.run(a, 120)
        crash = env.mm.sent()[before:]
        assert len(crash) == 1 and crash[0][0] == NUM and "52.2" in crash[0][1]

    def test_cancel_before_the_deadline_sends_nothing(self, env):
        a = env.make()
        assert a.arm_crash(EID, 30, POS["lat"], POS["lon"], 1.0, 72.0, 60.0, env.clock.wall)["ok"] is True
        env.run(a, 5)
        assert a.cancel(EID)["ok"] is True
        env.run(a, 120)
        assert env.mm.objects == {}

    def test_a_timeout_that_did_send_is_not_sent_twice(self, env):
        env.mm.send = (1, "", "error: couldn't send the SMS: 'Timeout was reached'")
        env.mm.on_timeout = "sent"
        a = env.make()
        a.test_sms(real=True)
        env.run(a, 300)
        assert len(env.mm.objects) == 1

    def test_a_refused_sms_is_tried_again(self, env):
        env.mm.send = (1, "", "error: couldn't send the SMS: 'network rejected'")
        env.mm.on_timeout = "unknown"
        a = env.make()
        a.test_sms(real=True)
        env.run(a, 200)
        assert len(env.mm.objects) > 1 and env.mm.sent() == []
        assert a.core.health()["last_verified_test_ts"] is None

    @pytest.mark.parametrize("num, text", [("601", "x"), (NUM + '",text="y', "x"),
                                           (NUM, 'a",number="+48500')])
    def test_nothing_can_be_injected_into_mmcli(self, env, num, text):
        a = env.make()
        env.mm.calls.clear()
        assert a.phone.send_sms(num, text, None)[0] is False
        assert env.mm.calls == []

    def test_only_mmcli_is_ever_run(self, env):
        # ``su`` exists on the head unit: the agent's Magisk probe must not
        # reach it (FakeMmcli asserts on anything but mmcli).
        a = env.make(make_config(call112=True))
        for argv in (["su", "-c", "id"], ["termux-sms-send"], []):
            assert a.phone._run(argv, None, 5)[0] == 127
        a.core.health()
        assert a.health_facts().get("call112_capable") is not True


class TestSettings:
    def test_payload_and_web_summary(self, env):
        a = env.make()
        a.phone.refresh()
        a.poll()
        row = _car_phone_agent_summary(a.state)
        assert (row["transport"], row["modem_state"], row["signal"]) == ("modem", "ok", 60)
        # Only whitelisted values reach the browser; the phone's row is unchanged.
        bad = _car_phone_agent_summary({"state": "ok", "transport": "modem",
                                        "modem_state": "<b>", "signal": True})
        assert bad["modem_state"] == "unknown" and bad["signal"] is None
        assert "transport" not in _car_phone_agent_summary({"state": "ok"})

    def test_phone_only_functions_are_forced_off(self, env):
        a = env.make(make_config(parking_guard=True, cabin_watch=True, remote_session=True))
        toggles = a.core.health()["toggles"]
        assert not toggles.get("parking_guard") and not toggles.get("cabin_watch")
        assert toggles["crash_sms"] is True

    def test_phone_agent_gives_way(self, monkeypatch):
        monkeypatch.setattr(cpa, "_INSTANCE", None)
        assert cpa.start_car_phone_agent(make_config(car_phone_agent=True), EventBus()) is None
        assert cpa.get_agent() is None

    def test_pairing_over_the_local_call_is_refused(self, env):
        a = env.make()
        assert a.core.call_local("POST", "/v1/pair", {})[0] == 404
        assert a.request_pair("123456")["ok"] is False


class TestShutdown:
    def test_pending_sms_keeps_the_threads(self, env):
        a = env.make()
        a.arm_crash(EID, 30, None, None, None, None, None, env.clock.wall)
        env.bus.publish("power.shutting_down", True)
        assert not a._stop.is_set() and not a._core_stop.is_set()

    def test_threads_start_and_stop(self, env):
        a = env.make()
        a.start()
        assert a._thread is not None and a._thread.is_alive()
        a.stop()
        assert a._core_stop.is_set()


class TestPosition:
    def test_fix(self):
        fix = ma.fix_from_position(POS, 3.4)
        assert fix["lat"] == POS["lat"] and fix["age_s"] == 3
        assert fix["speed_ms"] == pytest.approx(20.0) and fix["bearing"] == 90.0

    @pytest.mark.parametrize("change", [{"fix": False}, {"source": "demo"}, {"lat": None},
                                        {"lat": 95.0}, {"lat": 0.0, "lon": 0.0},
                                        {"lon": float("nan")}])
    def test_unusable(self, change):
        assert ma.fix_from_position({**POS, **change}, 0.0) is None

    def test_traccar_gets_bcm_position(self, env):
        cfg = make_config(traccar=True, crash_sms=False)
        cfg["traccar"] = {"url": "https://traccar.example.org", "device_id": "test-device-01"}
        a = env.make(cfg)
        env.bus.publish("gps.position", POS)
        for _ in range(30):
            a.core.traccar.step()
            env.clock.advance(5)
            env.bus.publish("gps.position", POS)
        assert env.urls and "lat=52.22968" in env.urls[0] and "test-device-01" in env.urls[0]


class TestGpsCrash:
    """``crash_detection.sms.allow_gps`` — the switch of the car without a phone."""

    @pytest.mark.parametrize("value, ok", [(True, True), (False, False), ("true", False),
                                           (1, False), (None, False)])
    def test_only_an_explicit_true(self, value, ok):
        assert cd.gps_sms_allowed({"crash_detection": {"sms": {"allow_gps": value}}}) is ok

    def test_shipped_configs(self):
        def load(name):
            return BCMConfig(config_path=str(REPO / "config" / name), platform_override="x86",
                             local_path=None, env={})
        car = load("bcm_config.yaml")
        assert cd.gps_sms_allowed(car) is True
        assert car.get("crash_detection.sms.dry_run") is True       # the owner switches it
        assert cd.gps_sms_allowed(load("bcm_config_test.yaml")) is False
