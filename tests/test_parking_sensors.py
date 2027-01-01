"""Parking sensors on their own Nano (src/parking/sensors.py): made-up or old
distances must never reach the screen, and silence is never free space."""

import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from src.core.event_bus import EventBus
from src.core.modules_catalog import MODULES
from src.parking import sensors as ps

ROOT = Path(__file__).resolve().parents[1]
PULSE = {"width_us": 200, "count": 1, "gap_us": 0, "blank_us": 1200}


class Cfg:
    platform = "x86"

    def __init__(self, **parking):
        self._d = {"parking": parking}

    def get(self, key, default=None):
        node = self._d
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


class Board:
    """The firmware's side of the protocol. ``reading`` None = mute."""

    def __init__(self, hello=b"READY:PDC,1\n", reading=b"PDC:83,-,E,120\n"):
        self.out = bytearray(hello)
        self.reading = reading
        self.sent: list[str] = []
        self.run = self.cfg = False
        self.pong = True

    def write(self, data):
        for line in data.decode().splitlines():
            self.sent.append(line)
            if line == "PING" and self.pong:
                self.out += b"PONG:PDC,1\n"
            elif line.startswith("CFG:"):
                self.cfg = True
                self.out += b"CFG:OK\n"
            elif line.startswith("RUN:"):
                self.run = line == "RUN:1" and self.cfg

    def readline(self, limit=-1):
        if not self.out and self.run and self.reading:
            self.out += self.reading
        time.sleep(0.005)
        end = self.out.find(b"\n") + 1
        line = bytes(self.out[:end])
        del self.out[:end]
        return line

    def close(self):
        pass


def wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def run():
    made = []

    def _run(board, **parking):
        bus = EventBus()
        mod = ps.ParkingSensors(Cfg(**parking), bus, serial_factory=lambda: board)
        made.append(mod)
        mod.start()
        return bus, mod
    yield _run
    for mod in made:
        mod.stop()


def last(bus, topic):
    got = bus.get_last(topic)
    return got[0] if got else None


@pytest.mark.parametrize("line,want", [
    ("PDC:83,-,E,S", [0.83, "clear", "fault", "fault"]),
    ("PDC:0,1,2,3", [0.01, 0.01, 0.02, 0.03]),
    ("PDC:83,-,E", None), ("PDC:83,-,E,", None), ("PDC:1,2,3,-5", None),
    ("PDC:1,2,3,²", None), ("PDC:1,2,3,9999", None), ("PARK:FL=1", None),
])
def test_parse_distances(line, want):
    assert ps.parse_distances(line) == want


def test_pulse_command():
    assert ps.pulse_command(Cfg(pulse=PULSE)) == "CFG:200,1,0,1200"
    assert ps.pulse_command(Cfg()) is None
    for bad in ({"width_us": True}, {"width_us": 9999}, {"width_us": "200"},
                {"count": 3}, {"count": 2, "gap_us": 0}, {"blank_us": 10}):
        assert ps.pulse_command(Cfg(pulse={**PULSE, **bad})) is None


def test_order():
    assert ps.channel_order(Cfg(order=[4, 3, 2, 1])) == (3, 2, 1, 0)
    assert ps.channel_order(Cfg(order=[1, 1, 2, 3])) == (0, 1, 2, 3)


def test_filter_silence_is_a_fault_not_free_space():
    f = ps.SensorFilter()
    assert f.feed([0.5] * 4)[0] == {"m": 0.5, "state": "ok"}
    assert f.feed([ps.FAULT] * 4)[0]["m"] == 0.5          # one miss: keep
    f.feed([ps.FAULT] * 4)
    assert f.feed([ps.FAULT] * 4)[0] == {"m": None, "state": "fault"}
    assert f.feed([ps.CLEAR] * 4)[0] == {"m": ps.CLEAR_M, "state": "clear"}


def test_filter_drops_a_single_spike():
    f = ps.SensorFilter()
    for value in (1.0, 1.0, 0.1):
        out = f.feed([value] * 4)
    assert out[0]["m"] == 1.0


def test_measures_only_in_reverse(run):
    board = Board()
    bus, _ = run(board, pulse=PULSE, order=[4, 3, 2, 1])
    assert wait(lambda: last(bus, "parking.state")["status"] == "ok")
    assert last(bus, "parking.distances") == [None] * 4
    assert "RUN:1" not in board.sent and not last(bus, "parking.active")

    bus.publish("hal.reverse_gear", True)
    assert wait(lambda: last(bus, "parking.state")["sensors"] == ["ok", "fault", "clear", "ok"])
    assert last(bus, "parking.distances") == [1.2, None, ps.CLEAR_M, 0.83]
    assert last(bus, "parking.min_distance") == 0.83
    assert last(bus, "parking.active") is True

    bus.publish("hal.reverse_gear", False)
    assert wait(lambda: last(bus, "parking.active") is False)
    assert wait(lambda: last(bus, "parking.distances") == [None] * 4)
    assert not board.run


def test_old_distances_disappear(run, monkeypatch):
    monkeypatch.setattr(ps, "STALE_S", 0.1)
    board = Board()
    bus, _ = run(board, pulse=PULSE)
    bus.publish("power.reverse_gear", True)
    assert wait(lambda: last(bus, "parking.active") is True)
    board.reading = None
    assert wait(lambda: last(bus, "parking.distances") == [None] * 4)
    assert last(bus, "parking.active") is False


def test_without_calibration_nothing_is_measured(run):
    board = Board()
    bus, _ = run(board)
    bus.publish("hal.reverse_gear", True)
    assert wait(lambda: last(bus, "parking.state")["status"] == "uncalibrated")
    assert wait(lambda: "PING" in board.sent)
    assert not any(s.startswith(("CFG", "RUN:1")) for s in board.sent)
    assert last(bus, "parking.distances") == [None] * 4


def test_foreign_board_gets_only_ping(run, monkeypatch):
    monkeypatch.setattr(ps, "HELLO_TIMEOUT_S", 2.3)
    board = Board(hello=b"READY:SEAT,1\n")
    board.pong = False
    bus, _ = run(board, pulse=PULSE)
    assert wait(lambda: last(bus, "parking.state")["status"] == "offline" and board.sent)
    assert set(board.sent) == {"PING"}


def test_restarted_board_gets_its_settings_again(run):
    board = Board()
    bus, _ = run(board, pulse=PULSE)
    assert wait(lambda: last(bus, "parking.state")["status"] == "ok")
    board.out += b"READY:PDC,1\n"
    assert wait(lambda: board.sent.count("CFG:200,1,0,1200") == 2)
    assert wait(lambda: last(bus, "parking.state")["status"] == "ok")


def test_simulator_only_when_asked_for():
    assert ps.resolve_source(Cfg()) == "serial"
    assert ps.resolve_source(Cfg(source="nonsense")) == "serial"
    assert ps.resolve_source(Cfg(source="simulator")) == "simulator"
    bus = EventBus()
    ps.start_parking(Cfg(), bus)            # no port: no thread, no numbers
    assert last(bus, "parking.state")["status"] == "no_port"
    assert last(bus, "parking.distances") == [None] * 4


def test_registry_and_shipped_config():
    assert MODULES["parking"]["entry"] == ("src.parking.sensors", "start_parking")
    cfg = yaml.safe_load((ROOT / "config/bcm_config.yaml").read_text(encoding="utf-8"))
    assert cfg["parking"]["source"] == "auto" and cfg["parking"]["port"] == ""
    assert cfg["parking"]["pulse"]["width_us"] == 0       # no guessed timing


@pytest.mark.parametrize("name", ["99-bcm-parking.rules", "99-bcm-rear-module.rules"])
def test_udev_template_is_inert(name):
    text = (ROOT / "config/udev" / name).read_text(encoding="utf-8")
    rules = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
    assert len(rules) == 1 and "UZUPELNIJ" in rules[0]


def test_firmware_limits_match_bcm():
    logic = (ROOT / "arduino/parking_sensors/parking_logic.h").read_text(encoding="utf-8")
    ino = (ROOT / "arduino/parking_sensors/parking_sensors.ino").read_text(encoding="utf-8")
    keep = int(re.search(r"PDC_RUN_KEEP_MS (\d+)", logic).group(1)) / 1000
    assert ps.KEEP_S * 2 < keep
    assert int(re.search(r"PDC_MAX_CM\s+(\d+)", logic).group(1)) / 100 < ps.CLEAR_M
    for hello in ps.HELLO:
        assert hello in ino


def test_rear_module_speaks_the_same_protocol():
    """ESP32-S3 replaces the Nano without BCM noticing. The Arduino IDE cannot
    include from another sketch's folder, so the logic header is a copy."""
    nano, rear = ROOT / "arduino/parking_sensors", ROOT / "arduino/rear_module"
    assert (rear / "parking_logic.h").read_bytes() == (nano / "parking_logic.h").read_bytes()
    a = (nano / "parking_sensors.ino").read_text(encoding="utf-8")
    b = (rear / "rear_module.ino").read_text(encoding="utf-8")
    for hello in ps.HELLO:
        assert hello in b
    shots = [re.sub(r"\s", "", re.search(r"SCAN_SHOTS\[\]\[3\][^=]*= \{(.*?)\};", t, re.S).group(1))
             for t in (a, b)]
    assert shots[0] == shots[1]


def test_rear_module_never_opens_by_address_alone():
    ino = (ROOT / "arduino/rear_module/rear_module.ino").read_text(encoding="utf-8")
    assert "WRITE_ENC" in ino and "WRITE_AUTHEN" in ino
    assert ino.count("digitalWrite(PIN_RELAY, HIGH)") == 1    # only behind trunkDecide
    assert "setSecurityPasskey" not in ino                    # a fixed code is no code


@pytest.mark.skipif(not (shutil.which("g++") and shutil.which("make")), reason="needs g++ and make")
@pytest.mark.parametrize("target", ["parking_sensors-test", "rear_module-test"])
def test_logic_host_harness(tmp_path, target):
    res = subprocess.run(["make", "-C", str(ROOT / "arduino"), target,
                          f"VARIANTS_BUILD_DIR={tmp_path}"], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_reverse_view_in_a_browser():
    res = subprocess.run(["node", str(ROOT / "tests/js/reverse_pdc_browser_smoke.js")],
                         capture_output=True, text=True, timeout=55)
    assert res.returncode == 0, res.stdout + res.stderr
    if res.stdout.startswith("SKIP"):
        pytest.skip(res.stdout.strip())
