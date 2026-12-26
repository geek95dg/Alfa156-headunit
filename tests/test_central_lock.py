"""Tests for the always-on Nano JSON bridge (src/vehicle/central_lock.py).

Exercises the JSON line protocol without any real serial port. Most tests
never start() the module, so ``_serial`` stays None and ``_send`` runs in mock
mode; the reconnect tests start it with fake ports.
"""

import json
import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
import yaml

import src.vehicle.central_lock as central_lock
from src.core.event_bus import EventBus
from src.vehicle.central_lock import CentralLockModule

ROOT = Path(__file__).resolve().parent.parent


class _Config:
    def get(self, key, default=None):
        return default


@pytest.fixture()
def module():
    bus = EventBus()
    mod = CentralLockModule(_Config(), bus, hal=None)
    events: list[tuple[str, object]] = []
    for topic in (
        "vehicle.window",
        "vehicle.window_denied",
        "vehicle.trunk",
        "vehicle.trunk_denied",
        "vehicle.ble_learned",
        "vehicle.window_code_learned",
        "vehicle.rf_unknown",
    ):
        bus.subscribe(topic, lambda t, v, ts: events.append((t, v)))
    mod._test_events = events
    return mod


def _feed(module, payload: dict):
    """Simulate a JSON line arriving from the Nano."""
    module._handle_response(json.loads(json.dumps(payload)))


class TestInboundEvents:
    def test_window_press(self, module):
        _feed(module, {"event": "window", "slot": "FL_DOWN"})
        assert module._test_events == [
            ("vehicle.window", {"slot": "FL_DOWN", "phase": "press"}),
        ]

    def test_window_release(self, module):
        _feed(module, {"event": "window_release", "slot": "FL_DOWN"})
        assert module._test_events == [
            ("vehicle.window", {"slot": "FL_DOWN", "phase": "release"}),
        ]

    def test_window_denied(self, module):
        _feed(module, {"event": "window_denied", "reason": "no_key"})
        assert module._test_events == [("vehicle.window_denied", {"reason": "no_key"})]

    @pytest.mark.parametrize("raw", [b"\xff\xfe\x00garbage\n", b"[1,2]\n", b"42\n", b"null\n",
                                     b'"window"\n', b"\n", b"[" * 500 + b"\n"])
    def test_line_noise_ignored(self, module, raw):
        module._handle_line(raw)
        assert module._test_events == []

    def test_trunk_opened(self, module):
        _feed(module, {"event": "trunk", "rssi": -62})
        assert module._test_events == [
            ("vehicle.trunk", {"opened": True, "rssi": -62}),
        ]

    def test_trunk_denied(self, module):
        _feed(module, {"event": "trunk_denied", "reason": "ble_far", "rssi": -95})
        topic, value = module._test_events[0]
        assert topic == "vehicle.trunk_denied"
        assert value["reason"] == "ble_far"
        assert value["rssi"] == -95

    def test_ble_learned(self, module):
        _feed(module, {"event": "ble_learned", "mac": "AABBCCDDEEFF", "rssi": -55})
        assert module._test_events == [
            ("vehicle.ble_learned", {"mac": "AABBCCDDEEFF", "rssi": -55}),
        ]

    def test_window_code_learned(self, module):
        _feed(module, {"event": "learned", "slot": "RR_UP", "code": 123456})
        assert module._test_events == [
            ("vehicle.window_code_learned", {"slot": "RR_UP", "code": 123456}),
        ]

    def test_rf_unknown(self, module):
        _feed(module, {"event": "rf_unknown", "code": 987654})
        assert module._test_events == [("vehicle.rf_unknown", 987654)]

    def test_ready_publishes_nothing(self, module):
        _feed(module, {"event": "ready", "fw": "1.2.3"})
        assert module._test_events == []

    def test_error_publishes_nothing(self, module):
        _feed(module, {"event": "error", "msg": "boom"})
        assert module._test_events == []

    def test_unknown_event_ignored(self, module):
        _feed(module, {"event": "totally_new_thing"})
        assert module._test_events == []

    def test_missing_event_key_ignored(self, module):
        _feed(module, {"foo": "bar"})
        assert module._test_events == []


class TestOutboundCommands:
    @pytest.fixture()
    def sent(self, module, monkeypatch):
        commands: list[dict] = []
        monkeypatch.setattr(module, "_send", commands.append)
        return commands

    def test_learn_window(self, module, sent):
        module.learn_window("FL_DOWN")
        assert sent == [{"cmd": "learn_window", "slot": "FL_DOWN"}]

    def test_learn_window_empty_slot_not_sent(self, module, sent):
        module.learn_window("")
        assert sent == []

    def test_learn_ble(self, module, sent):
        module.learn_ble()
        assert sent == [{"cmd": "learn_ble"}]

    def test_set_ble_mac(self, module, sent):
        module.set_ble_mac("AABBCCDDEEFF")
        assert sent == [{"cmd": "set_ble_mac", "mac": "AABBCCDDEEFF"}]

    def test_set_ble_mac_rejects_bad_length(self, module, sent):
        module.set_ble_mac("AABB")
        module.set_ble_mac("")
        module.set_ble_mac("AABBCCDDEEFG")
        assert sent == []

    @pytest.mark.parametrize("bad", ["loud", 200, -5, -300, [1], float("inf")])
    def test_set_ble_rssi_rejects_bad_values(self, module, sent, bad):
        module.bus.publish("vehicle.cmd.set_ble_rssi", bad)
        assert sent == []

    def test_set_policy_via_event_bus(self, module, sent):
        module.bus.publish("vehicle.cmd.set_nano_policy", {"trunk_ble": False})
        assert sent == [{"cmd": "set_policy", "trunk_ble": False}]

    @pytest.mark.parametrize("bad", [{}, {"trunk_ble": "no"}, {"window_down_needs_tag": 0}, "off"])
    def test_set_policy_rejects_non_bool(self, module, sent, bad):
        module.bus.publish("vehicle.cmd.set_nano_policy", bad)
        assert sent == []

    def test_set_ble_rssi(self, module, sent):
        module.set_ble_rssi(-70)
        assert sent == [{"cmd": "set_ble_rssi", "threshold": -70}]

    def test_backlight_event_forwarded(self, module, sent):
        module.bus.publish("power.backlight_brightness",
                           {"display": "small", "brightness": 80})
        assert sent == [
            {"cmd": "backlight", "display": "small", "brightness": 80},
        ]

    def test_backlight_event_malformed_ignored(self, module, sent):
        module.bus.publish("power.backlight_brightness", "not-a-dict")
        module.bus.publish("power.backlight_brightness", {"display": "small"})
        module.bus.publish("power.backlight_brightness", {"display": "small", "brightness": "x"})
        assert sent == []

    def test_backlight_resent_after_nano_reset(self, module, sent):
        # Opening the port resets the Nano; its PWM starts at 0 (dark screens).
        for display, value in (("small", 80), ("both", 10), ("large", 40), ("large", 50)):
            module.bus.publish("power.backlight_brightness",
                               {"display": display, "brightness": value})
        sent.clear()
        _feed(module, {"event": "ready", "fw": "x"})
        assert [(c["display"], c["brightness"]) for c in sent] == [("both", 10), ("large", 50)]

    def test_learn_window_via_event_bus(self, module, sent):
        module.bus.publish("vehicle.cmd.learn_window", "RL_UP")
        assert sent == [{"cmd": "learn_window", "slot": "RL_UP"}]

    def test_send_without_serial_does_not_raise(self, module):
        # _serial is None (never started) — mock mode must be silent
        module.ping()


class _Port:
    """Fake serial port: hands out ``chunks``, then raises or idles."""

    def __init__(self, chunks, die=True):
        self.chunks = list(chunks)
        self.die = die
        self.closed = threading.Event()
        self.written = []

    def readline(self, limit=-1):
        if self.chunks:
            return self.chunks.pop(0)
        if self.die:
            raise OSError("device disconnected")
        time.sleep(0.005)
        return b""

    def write(self, data):
        self.written.append(data)

    def close(self):
        self.closed.set()


class TestReconnect:
    @pytest.fixture()
    def run(self, monkeypatch):
        monkeypatch.setattr(central_lock, "RECONNECT_MIN_S", 0.01)
        monkeypatch.setattr(central_lock, "RECONNECT_MAX_S", 0.02)
        started = []

        def _run(ports):
            """ports: _Port to open, or an exception to raise from open()."""
            queue = list(ports)

            def factory(port, baud, **kwargs):
                item = queue.pop(0) if queue else OSError("gone")
                if isinstance(item, Exception):
                    raise item
                return item

            bus = EventBus()
            mod = CentralLockModule(_Config(), bus, hal=None, serial_factory=factory)
            slots = []
            done = threading.Event()

            def on_window(_topic, value, _ts):
                slots.append(value["slot"])
                if value["slot"] == "LAST":
                    done.set()

            bus.subscribe("vehicle.window", on_window)
            mod.start()
            started.append(mod)
            return mod, slots, done

        yield _run
        for mod in started:
            mod.stop()

    @staticmethod
    def _line(slot):
        return json.dumps({"event": "window", "slot": slot}).encode() + b"\n"

    def test_reopens_after_unplug(self, run):
        first = _Port([self._line("FL_UP")])
        second = _Port([self._line("LAST")], die=False)
        mod, slots, done = run([first, OSError("no node"), OSError("no node"), second])
        assert done.wait(5)
        assert slots == ["FL_UP", "LAST"]
        assert first.closed.is_set()            # the dead handle is not kept
        mod.ping()                              # commands go to the new port
        assert second.written == [b'{"cmd": "ping"}\n']
        mod.stop()
        assert second.closed.is_set() and mod._serial is None

    def test_line_split_by_the_read_timeout(self, run):
        line = self._line("LAST")
        port = _Port([line[:10], b"", line[10:]], die=False)
        _mod, slots, done = run([port])
        assert done.wait(5)
        assert slots == ["LAST"]

    def test_bad_byte_does_not_drop_the_port(self, run):
        port = _Port([b"\xff\xfe\n", self._line("LAST")], die=False)
        _mod, _slots, done = run([port])
        assert done.wait(5)
        assert not port.closed.is_set()

    def test_one_warning_per_outage(self, run, caplog):
        with caplog.at_level(logging.WARNING, logger=central_lock.log.name):
            caplog.handler.setLevel(logging.WARNING)
            central_lock.log.addHandler(caplog.handler)
            try:
                _mod, _slots, done = run([OSError("x")] * 5
                                         + [_Port([self._line("LAST")], die=False)])
                assert done.wait(5)
            finally:
                central_lock.log.removeHandler(caplog.handler)
        assert len({id(r) for r in caplog.records if "retrying" in r.getMessage()}) == 1

    def test_write_error_does_not_raise(self, module):
        class Broken:
            def write(self, data):
                raise OSError("stalled")
        module._serial = Broken()
        module.ping()


class TestPort:
    def test_same_port_in_code_config_and_udev(self):
        assert central_lock.DEFAULT_PORT == "/dev/ttyBCM_NANO"
        for name in ("bcm_config.yaml", "bcm_config_test.yaml", "bcm_config_temp.yaml"):
            cfg = yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))
            assert cfg["central_lock"]["port"] == central_lock.DEFAULT_PORT, name
        rule = [ln for ln in (ROOT / "config/udev/99-bcm-nano-output.rules")
                .read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
        assert len(rule) == 1
        assert 'SYMLINK+="ttyBCM_NANO"' in rule[0]
        assert 'ENV{ID_PATH}=="UZUPELNIJ' in rule[0]     # inert until filled in


def test_firmware_logic_host_harness(tmp_path):
    """make -C arduino output_controller-test, run from pytest so CI executes it."""
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    exe = tmp_path / "test_output_logic"
    src = ROOT / "arduino/output_controller/test/test_output_logic.cpp"
    build = subprocess.run([gxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-o", str(exe), str(src)],
                           capture_output=True, text=True, timeout=120)
    assert build.returncode == 0, build.stderr
    res = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert "output_logic: OK" in res.stdout


def test_firmware_sketch_timing_rules():
    """Issue #161: relay level before direction; no absolute millis() deadlines."""
    ino = (ROOT / "arduino/output_controller/output_controller.ino").read_text(encoding="utf-8")
    assert ino.index("digitalWrite(relays[i], RELAY_INACTIVE)") < ino.index("pinMode(relays[i], OUTPUT)")
    assert ino.count("= millis()") == 1        # one clock reading per loop()
    assert "millis() +" not in ino
