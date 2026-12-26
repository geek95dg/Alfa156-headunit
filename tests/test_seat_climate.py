"""Seats: src/vehicle/seat_climate.py, the side bars' geometry
(src/core/seat_bars.py), POST /api/seats and the kiosk (Chromium harness).
The heating cut-offs live in the firmware: make -C arduino
seat_controller-test. No serial port is opened, no thread is started."""

import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import modules_catalog, seat_bars
from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.dashboard import web_viewer as wv
from src.dashboard.i18n import STRINGS
from src.dashboard.web_viewer import WebViewer
from src.multimedia import openauto
from src.vehicle import seat_climate as sc

REPO = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
OK_L = "ST:L,0,0,215,0,0,0,0,OK"


def _cfg(tmp_path, **values):
    base = tmp_path / "bcm_config.yaml"
    shutil.copy(REPO / "config" / "bcm_config.yaml", base)
    cfg = BCMConfig(config_path=str(base), platform_override="x86",
                    local_path=str(tmp_path / "local.yaml"), env={})
    for key, value in values.items():
        cfg.set(key.replace("__", "."), value)
    return cfg


class Port:
    """A serial port fed by the test."""

    def __init__(self, *lines):
        self.lines = [line.encode() + b"\n" for line in lines]
        self.sent = []

    def readline(self, limit=-1):
        return self.lines.pop(0) if self.lines else b""

    def write(self, data):
        self.sent.append(data.decode())


@pytest.fixture
def env(tmp_path):
    bus = EventBus()
    clock = SimpleNamespace(t=1000.0)
    m = sc.SeatClimate(_cfg(tmp_path), bus, clock=lambda: clock.t, serial_factory=lambda: None)
    m._set_status("ok")

    def tick(seconds):
        end = clock.t + seconds
        while clock.t < end:
            clock.t = min(end, clock.t + 1.0)
            m._tick(clock.t)
    tick(1)
    return SimpleNamespace(m=m, bus=bus, clock=clock, tick=tick)


# ── protocol ──────────────────────────────────────────────────────────────

def test_parse_status():
    assert sc.parse_status("ST:P,2,100,315,40,70,4800,8400,OK") == ("right", {
        "heat": 2, "duty": 100, "temp": 31.5, "fans": [40, 70], "rpm": [4800, 8400], "fault": ""})
    assert sc.parse_status("ST:L,0,0,-,0,0,0,0,SENSOR")[1]["temp"] is None
    for bad in ("", "ST:", "ST:X,0,0,1,0,0,0,0,OK", "ST:L,4,0,1,0,0,0,0,OK", "ST:L,0,0,1,0,101,0,0,OK",
                "ST:L,0,0,1,0,0,0,-1,OK", "ST:L,0,0,1,0,0,0,0,EVIL", "ST:L,0,0,1,0,0,OK", "ST:L,a,0,1,0,0,0,0,OK"):
        assert sc.parse_status(bad) is None, bad


def test_firmware_and_module_speak_the_same_protocol():
    logic = (REPO / "arduino/seat_controller/seat_logic.h").read_text(encoding="utf-8")
    names = set(re.findall(r'return "([A-Z_]+)";', logic))
    assert names - {"OK"} == set(sc.FAULTS)
    ino = (REPO / "arduino/seat_controller/seat_controller.ino").read_text(encoding="utf-8")
    assert all(f'"{hello}"' in ino for hello in sc.HELLO)
    # Timer0 carries a fan PWM there: these would be silently wrong.
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", ino, flags=re.S)
    assert not re.search(r"\b(millis|micros|delay|analogWrite)\s*\(", code)


def test_command_line_zones_are_independent(env):
    env.m.set_levels("left", {"back": 1})
    env.m.set_levels("left", {"cushion": 3})
    env.m.set_levels("right", {"heat": 2})
    assert env.m.command_line() == "SET:0,40,100,2,0,0\n"


@pytest.mark.parametrize("value,expected", [
    ([30, 50, 90], (30, 50, 90)), ([90, 50, 30], (40, 70, 100)), ([10, 50, 90], (40, 70, 100)),
    ("x", (40, 70, 100)), (None, (40, 70, 100)), ([True, 50, 90], (40, 70, 100))])
def test_vent_percent(value, expected):
    assert sc.parse_vent_percent(value) == expected


# ── levels ────────────────────────────────────────────────────────────────

def test_heat_and_ventilation_exclude_each_other(env):
    env.m.set_levels("left", {"back": 2, "cushion": 2})
    env.m.set_levels("left", {"heat": 3})
    assert env.m.state()["left"] | {} == {"heat": 3, "back": 0, "cushion": 0, "temp": None,
                                          "fault": "", "heat_left_min": 30}
    env.m.set_levels("left", {"cushion": 1})        # one zone is enough
    left = env.m.state()["left"]
    assert (left["heat"], left["back"], left["cushion"], left["heat_left_min"]) == (0, 0, 1, None)
    env.m.set_levels("left", {"heat": 0})           # off never disturbs the other
    assert env.m.state()["left"]["cushion"] == 1


@pytest.mark.parametrize("seat,levels", [
    ("rear", {"heat": 1}), (None, {"heat": 1}), ("left", None), ("left", {}), ("left", {"vent": 1}),
    ("left", {"heat": 4}), ("left", {"heat": -1}), ("left", {"heat": True}), ("left", {"heat": "1"}),
    ("left", {"heat": 1, "back": 1}), ([], {"heat": 1})])
def test_bad_requests_change_nothing(env, seat, levels):
    assert env.m.set_levels(seat, levels) == {"ok": False, "error": "bad_request"}
    assert env.m.command_line() == "SET:0,0,0,0,0,0\n"


def test_offline_refuses_on_accepts_off(env):
    env.m.set_levels("left", {"heat": 2})
    env.m._set_status("offline")
    assert env.m.state()["left"]["heat"] == 0       # forgotten, not resumed
    assert env.m.set_levels("left", {"heat": 1})["error"] == "offline"
    assert env.m.set_levels("left", {"heat": 0}) == {"ok": True}
    env.m._set_status("ok")
    assert env.m.command_line() == "SET:0,0,0,0,0,0\n"


def test_heat_timeout_counts_from_the_last_heat_tap(env):
    env.m.set_levels("left", {"heat": 2})
    env.tick(29 * 60)
    env.m.set_levels("left", {"heat": 1})
    env.tick(29 * 60)
    assert env.m.state()["left"]["heat"] == 1
    env.tick(70)
    assert env.m.state()["left"]["heat"] == 0


def test_ventilation_has_no_timeout(env):
    env.m.set_levels("left", {"back": 1})
    env.tick(3600)
    assert env.m.state()["left"]["back"] == 1


def test_sleep_gap_switches_everything_off(env):
    env.m.set_levels("left", {"heat": 2})
    env.m.set_levels("right", {"back": 2})
    env.clock.t += 600
    env.m._tick(env.clock.t)
    assert env.m.command_line() == "SET:0,0,0,0,0,0\n"


def test_ignition_off(env):
    env.m.set_levels("left", {"heat": 2})
    env.m._on_ignition("vehicle.ignition", False)
    env.tick(5)
    env.m._on_ignition("vehicle.ignition", True)    # engine start
    env.tick(30)
    assert env.m.state()["left"]["heat"] == 2
    env.m._on_ignition("vehicle.ignition", False)
    env.tick(12)
    assert env.m.state()["left"]["heat"] == 0


def test_heat_fault_ends_heating_and_stays_shown(env):
    env.m.set_levels("left", {"heat": 2})
    env.m._handle_line("ST:L,0,0,460,0,0,0,0,HOT")
    env.m._handle_line(OK_L)                        # the board cleared its latch
    left = env.m.state()["left"]
    assert (left["heat"], left["fault"]) == (0, "HOT")
    env.m.set_levels("left", {"heat": 1})
    assert env.m.state()["left"]["fault"] == ""


@pytest.mark.parametrize("fault", ["LOWV", "FAN_BACK", "FAN_CUSHION", "FAN_BOTH"])
def test_warnings_do_not_end_anything(env, fault):
    env.m.set_levels("left", {"heat": 2})
    env.m._handle_line(f"ST:L,2,0,300,0,0,0,0,{fault}")
    assert env.m.state()["left"]["heat"] == 2 and env.m.state()["left"]["fault"] == fault


def test_board_restart_switches_off(env):
    env.m.set_levels("left", {"heat": 2})
    env.m._handle_line("READY:SEAT,1")
    assert env.m.state()["left"]["heat"] == 0


# ── link ──────────────────────────────────────────────────────────────────

def test_no_set_before_the_board_introduced_itself(env):
    env.m.set_levels("left", {"heat": 2})
    port = Port("READY:SENSORHUB", "garbage")

    def readline(limit=-1, _read=port.readline):
        env.clock.t += 0.5
        return _read()
    port.readline = readline
    with pytest.raises(OSError):
        env.m._handshake(port)
    assert port.sent and set(port.sent) == {"PING\n"}


def test_handshake_joins_split_lines(env):
    port = Port()
    port.lines = [b"READY:S", b"EAT,1\n"]
    env.m._handshake(port)
    assert port.sent == []


def test_silent_board_ends_the_session(env):
    port = Port(OK_L)

    def readline(limit=-1, _read=port.readline):
        env.clock.t += 0.5
        return _read()
    port.readline = readline
    with pytest.raises(OSError, match="silent"):
        env.m._session(port)
    assert all(line.startswith("SET:") for line in port.sent)


def test_simulated_board_answers_like_the_firmware(tmp_path):
    clock = SimpleNamespace(t=0.0)
    cfg = _cfg(tmp_path, seat_climate__simulation=True)
    m = sc.SeatClimate(cfg, EventBus(), clock=lambda: clock.t)
    board = m._open_port()
    m._handshake(board)
    m._set_status("simulation")
    assert m.set_levels("left", {"heat": 3})["ok"]
    m.set_levels("right", {"back": 2})
    for _ in range(60):
        board.write(m.command_line().encode())
        clock.t += 1.0
        for _ in range(3):
            assert m._handle_line(board.readline().decode().strip())
    state = m.state()
    assert state["left"]["temp"] >= 38 and state["left"]["fault"] == ""
    assert m._board["right"]["fans"] == [70, 0] and state["vbat"] == 13.8


def test_bad_port_is_not_opened(tmp_path):
    m = sc.SeatClimate(_cfg(tmp_path, seat_climate__port="../evil"), EventBus())
    m.start()
    assert m.state()["status"] == "no_port" and m._thread is None


# ── side bars ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("size,mode,bar,content", [
    ((1520, 720), "fixed", 120, (1280, 720)),
    ((1540, 720), "fixed", 130, (1280, 720)),
    ((1024, 600), "slide", 104, (1024, 600)),
    ((1280, 800), "slide", 104, (1280, 800))])
def test_bar_layout(tmp_path, monkeypatch, size, mode, bar, content):
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(seat_bars.display_profile, "panel_size", lambda c: size)
    assert seat_bars.layout(cfg) == {"mode": "off", "width": 0}
    assert seat_bars.content_size(cfg, *size) == size
    # Toggle just switched off, module still running: the bars stay.
    assert seat_bars.layout(cfg, running=True)["mode"] == mode
    cfg.set("modules.seat_climate", True)
    assert seat_bars.layout(cfg) == {"mode": mode, "width": bar}
    assert seat_bars.content_size(cfg, *size) == content


def test_android_auto_fits_between_the_bars(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, display__width=1520, display__height=720)
    monkeypatch.setattr(openauto._display_profile, "panel_size", lambda c: (1520, 720))
    assert tuple(openauto._aa_panel_size(cfg)) == (1520, 720)
    cfg.set("modules.seat_climate", True)
    assert tuple(openauto._aa_panel_size(cfg)) == (1280, 720)


def test_inject_into_html():
    page = '<html lang="en"><body>'
    assert seat_bars.inject_into_html(page, {"mode": "off", "width": 0}) == page
    assert seat_bars.inject_into_html(page, {"mode": '"><script>', "width": 1}) == page
    assert seat_bars.inject_into_html(page, {"mode": "fixed", "width": 120}) == \
        '<html lang="en" data-seat-bars="fixed" data-seat-bars-w="120"><body>'


# ── web ───────────────────────────────────────────────────────────────────

@pytest.fixture
def web(env, tmp_path, monkeypatch):
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=env.bus, config=_cfg(tmp_path))
    monkeypatch.setattr(sc, "_instance", env.m)
    return SimpleNamespace(client=viewer._build_app().test_client(), viewer=viewer, m=env.m)


def test_route(web, monkeypatch):
    post = web.client.post
    res = post("/api/seats", json={"seat": "right", "levels": {"back": 1, "cushion": 2}})
    assert res.status_code == 200 and res.get_json() == {"ok": True}
    assert web.m.command_line() == "SET:0,0,0,0,40,70\n"
    assert post("/api/seats", json={"seat": "right"}).status_code == 400
    assert post("/api/seats", data="x").status_code == 400
    web.m._set_status("offline")
    assert post("/api/seats", json={"seat": "left", "levels": {"heat": 1}}).status_code == 409
    monkeypatch.setattr(sc, "_instance", None)
    assert post("/api/seats", json={"seat": "left", "levels": {"heat": 0}}).status_code == 409


def test_route_only_from_the_kiosk(web):
    body = {"seat": "left", "levels": {"heat": 3}}
    for kw in ({"environ_base": {"REMOTE_ADDR": "192.168.4.20"}},
               {"headers": {"Origin": "http://evil.example"}},
               {"headers": {"Host": "evil.example"}}):
        assert web.client.post("/api/seats", json=body, **kw).status_code == 403
    assert web.m.state()["left"]["heat"] == 0


def test_page_and_payload(web):
    assert 'data-seat-bars="' in web.client.get("/").get_data(as_text=True)
    summary = wv._seats_summary(web.m.state())
    assert summary["status"] == "ok" and "vbat" not in summary
    assert set(summary["left"]) == {"heat", "back", "cushion", "temp", "heat_left_min", "fault"}
    assert wv._seats_summary(None) is None
    assert wv._seats_summary({"status": "<b>"}) is None
    bad = {"status": "ok", "left": {"heat": 9, "temp": "x", "fault": "<b>"}, "right": {}}
    assert wv._seats_summary(bad)["left"] == {"heat": 0, "back": 0, "cushion": 0, "temp": None,
                                              "heat_left_min": None, "fault": ""}


def test_module_is_off_by_default():
    assert modules_catalog.MODULES["seat_climate"]["default"] is False


def test_texts_translated():
    js = (REPO / "src/dashboard/web/js/components/seat_bars.js").read_text(encoding="utf-8")
    used = dict(re.findall(r'\["(seat_\w+)", "([^"]+)"\]', js))
    for key, text in used.items():
        assert STRINGS["pl"][key] == text and STRINGS["en"][key]
    faults = set(re.findall(r"^        ([A-Z_]+): \[", js, re.M))
    assert faults == set(sc.FAULTS)


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_seat_bars_in_chromium():
    res = subprocess.run([NODE, str(REPO / "tests/js/seat_bars_browser_smoke.js")],
                         capture_output=True, text=True, timeout=180)
    out = res.stdout.strip()
    if res.returncode == 0 and out.startswith("SKIP:"):
        pytest.skip(out[5:].strip())
    assert res.returncode == 0, res.stderr or res.stdout
    assert out.endswith("ok"), out
