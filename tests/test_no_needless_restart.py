"""Regressions for "BCM restarts after the phone connects, although it runs".

Owner report: the phone connects over BT, everything plays, then
DISCONNECTED appears and the screen looks like BCM booted again.

* openauto: the AA connection watchdog only knew a session was up from the
  literal "Device Connected". The openDsh autoapp prints
  "[App] Wireless Device connected." (wireless) / "[App] USB Device
  connected.", so on a working wireless session the watchdog tore AA down
  (autoapp + Xvfb) 90 s after the phone's BT connect. Its timer also ran on
  the wall clock, which bcm-timesync can step.
* web_viewer: every frame carries the backend process id, so the kiosk can
  tell a real restart from a socket drop (splash.js, tests/js/
  splash_reconnect_smoke.js); the /ws snapshot is sent before the socket
  is registered for broadcasts (two unlocked senders could interleave).
* ignition watcher: liveness only restarts a unit that really ended and says
  why in ONE "Restart BCM:" line.
* systemd unit: ExecStopPost logs "BCM ended abnormally" (how it ended, no
  claim that a restart follows); no start limit, a crash loop is slowed by
  RestartSteps= back-off instead, so BCM never stays "failed" for good; the
  liveness check clears a failed state before starting the unit.
"""

from __future__ import annotations

import configparser
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.multimedia import openauto
from src.multimedia.openauto import (
    OpenAutoController,
    _autoapp_line_means_connected,
    _autoapp_line_means_disconnected,
)

REPO = Path(__file__).resolve().parent.parent


# ── autoapp log markers ───────────────────────────────────────────────────

@pytest.mark.parametrize("line", [
    # What openDsh openauto (develop, openauto/App.cpp) really prints:
    "[2026-12-14 10:00:00.000] [info] [App] Wireless Device connected.",
    "[App] USB Device connected.",
    "[AndroidAutoEntity] Auth completed.",
    # The old marker keeps working.
    "Device Connected usb",
])
def test_autoapp_connected_markers(line):
    assert _autoapp_line_means_connected(line)
    assert not _autoapp_line_means_disconnected(line)


@pytest.mark.parametrize("line", [
    "[App] quit.",
    "Device Disconnected",
    "[AA] connection lost",
])
def test_autoapp_disconnected_markers(line):
    assert _autoapp_line_means_disconnected(line)
    assert not _autoapp_line_means_connected(line)


@pytest.mark.parametrize("line", [
    "[App] Waiting for Wireless device...",
    "[App] Waiting for USB device...",
    "[AndroidAutoEntity] start.",
])
def test_autoapp_neutral_lines(line):
    assert not _autoapp_line_means_connected(line)
    assert not _autoapp_line_means_disconnected(line)


def _ctrl():
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86")
    cfg.save = lambda path=None: None
    ctrl = OpenAutoController(cfg, bus)
    events = []
    bus.subscribe("multimedia.openauto_status", lambda t, v, ts: events.append(v))
    return ctrl, bus, events


def test_wireless_session_line_sets_connected_once():
    ctrl, _bus, events = _ctrl()

    class _Proc:
        stdout = iter([b"[App] Waiting for Wireless device...\n",
                       b"[App] Wireless Device connected.\n",
                       b"[AndroidAutoEntity] Auth completed.\n"])
    ctrl._process = _Proc()
    ctrl._running = True
    ctrl._read_logs()
    assert ctrl._device_connected.is_set()
    assert events.count("connected") == 1


def test_aa_quit_clears_connected():
    ctrl, _bus, events = _ctrl()

    class _Proc:
        stdout = iter([b"[App] Wireless Device connected.\n", b"[App] quit.\n"])
    ctrl._process = _Proc()
    ctrl._running = True
    ctrl._read_logs()
    assert not ctrl._device_connected.is_set()
    assert events[-1] == "running"


class _Clock:
    """Fake time for the openauto module: wall clock and monotonic apart."""

    def __init__(self):
        self.mono = 1000.0
        self.wall = 1_800_000_000.0
        self.on_sleep = None

    def monotonic(self):
        return self.mono

    def time(self):
        return self.wall

    def sleep(self, s):
        self.mono += s
        self.wall += s
        if self.on_sleep:
            self.on_sleep()


class _Alive:
    pid = 4242

    def poll(self):
        return None


def _run_watchdog(monkeypatch, ctrl, clock, until_s):
    calls = []
    monkeypatch.setattr(openauto, "time", clock)
    monkeypatch.setattr(ctrl, "stop", lambda: calls.append("stop"))
    monkeypatch.setattr(ctrl, "start", lambda: calls.append("start"))
    end = clock.mono + until_s

    def tick():
        if clock.mono >= end:
            ctrl._running = False
    clock.on_sleep = tick
    ctrl._connection_watchdog()
    return calls


def test_watchdog_leaves_a_working_wireless_session_alone(monkeypatch):
    """The reported case: BT connect arms the timer, AA comes up wirelessly
    and plays; 5 minutes later the watchdog must not have restarted it."""
    ctrl, bus, _ = _ctrl()
    clock = _Clock()
    monkeypatch.setattr(openauto, "time", clock)
    ctrl._running = True
    ctrl._process = _Alive()
    ctrl._auto_restart_enabled = True
    bus.publish("bt.connected", {"address": "11:22:33:44:55:66", "name": "Phone"})

    class _Proc:
        stdout = iter([b"[App] Wireless Device connected.\n"])
    ctrl._process = _Proc()
    ctrl._read_logs()
    ctrl._process = _Alive()
    assert _run_watchdog(monkeypatch, ctrl, clock, 300) == []


def test_watchdog_still_restarts_a_stalled_bootstrap(monkeypatch):
    """No session at all: the watchdog keeps doing its job (with a line that
    says why)."""
    ctrl, _bus, _ = _ctrl()
    clock = _Clock()
    ctrl._running = True
    ctrl._process = _Alive()
    ctrl._auto_restart_enabled = True
    ctrl._last_start_or_trigger_time = clock.mono
    calls = _run_watchdog(monkeypatch, ctrl, clock, 100)
    assert calls[:2] == ["stop", "start"]


def test_watchdog_ignores_wall_clock_step(monkeypatch):
    """bcm-timesync stepping the clock +3 h must not fire the watchdog."""
    ctrl, _bus, _ = _ctrl()
    clock = _Clock()
    ctrl._running = True
    ctrl._process = _Alive()
    ctrl._auto_restart_enabled = True
    ctrl._last_start_or_trigger_time = clock.mono
    clock.wall += 3 * 3600
    assert _run_watchdog(monkeypatch, ctrl, clock, 30) == []


# ── web_viewer ────────────────────────────────────────────────────────────

def test_dashboard_data_carries_server_instance():
    from src.dashboard import web_viewer as wv
    viewer = wv.WebViewer(host="127.0.0.1", port=5099, event_bus=EventBus(),
                          config=BCMConfig(platform_override="x86"))
    data = viewer._get_dashboard_data()
    assert data["_server_instance"] == wv.SERVER_INSTANCE
    assert wv.SERVER_INSTANCE.split("-")[0].isdigit()


def test_ws_snapshot_is_sent_before_broadcast_registration():
    """The broadcast thread must not see the socket until the snapshot is
    out — two unlocked send()s on one socket can interleave frames."""
    from src.dashboard import web_viewer as wv
    viewer = wv.WebViewer(host="127.0.0.1", port=5099, event_bus=EventBus(),
                          config=BCMConfig(platform_override="x86"))
    viewer._running = True
    app = viewer._build_app()
    handler = app.view_functions["ws_data_handler"]
    seen = []

    class _WS:
        def send(self, payload):
            with viewer._ws_lock:
                seen.append(self in viewer._ws_clients)

        def receive(self, timeout=None):
            viewer._running = False
            return None

    with app.test_request_context("/ws", headers={"Origin": "http://localhost",
                                                  "Host": "localhost"}):
        # flask-sock wraps the handler; call the original if exposed.
        inner = getattr(handler, "__wrapped__", None)
        if inner is None:
            pytest.skip("flask-sock does not expose the wrapped handler")
        inner(_WS())
    assert seen == [False]


# ── ignition watcher ──────────────────────────────────────────────────────

@pytest.mark.parametrize("state,dead", [
    ("active", False), ("activating", False), ("deactivating", False),
    ("reloading", False), ("", False), ("inactive", True), ("failed", True),
])
def test_liveness_only_restarts_a_unit_that_ended(state, dead):
    from src.power.ignition_watcher import service_is_dead
    assert service_is_dead(state) is dead


def test_unit_exit_reason_formats_systemd_props(monkeypatch):
    from src.power import ignition_watcher as iw

    def fake_run(argv, **kw):
        assert argv[:3] == ["systemctl", "show", "bcm-headunit.service"]
        return SimpleNamespace(stdout="Result=signal\nExecMainCode=2\nExecMainStatus=11\n")
    monkeypatch.setattr(iw.subprocess, "run", fake_run)
    assert iw.unit_exit_reason("bcm-headunit.service") == (
        "Result=signal, ExecMainCode=2, ExecMainStatus=11")


# ── systemd unit ──────────────────────────────────────────────────────────

def _unit():
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    cp.read(REPO / "config" / "systemd" / "bcm-headunit-x86.service", encoding="utf-8")
    return cp


def test_crash_loop_is_slowed_not_capped():
    cp = _unit()
    # No start limit (0 = off), in [Unit] where systemd reads it: N quick
    # crashes can never leave the unit permanently failed (start-limit-hit).
    assert cp.get("Unit", "StartLimitIntervalSec") == "0"
    assert not cp.has_option("Service", "StartLimitIntervalSec")
    assert not cp.has_option("Service", "StartLimitBurst")
    assert cp.get("Service", "Restart") == "on-failure"
    assert cp.get("Service", "RestartSec") == "3"
    assert int(cp.get("Service", "RestartSteps")) > 0
    assert cp.get("Service", "RestartMaxDelaySec") == "60"


def test_unit_file_verifies_cleanly():
    import shutil
    if not shutil.which("systemd-analyze"):
        pytest.skip("no systemd-analyze")
    out = subprocess.run(
        ["systemd-analyze", "verify", "--man=no",
         str(REPO / "config" / "systemd" / "bcm-headunit-x86.service")],
        capture_output=True, text=True)
    text = out.stdout + out.stderr
    assert "Unknown key" not in text, text
    if "RestartSteps" in text:          # systemd < 254 on the test host
        pytest.skip(text)


def test_liveness_resets_failed_before_start():
    src = (REPO / "src" / "power" / "ignition_watcher.py").read_text(encoding="utf-8")
    block = src[src.index("# --- Liveness:"):]
    reset = block.index('systemctl("reset-failed", service)')
    start = block.index('systemctl("start", service)')
    assert reset < start


def _stop_post_script():
    line = _unit().get("Service", "ExecStopPost")
    assert line.startswith("-/bin/bash -c '") and line.endswith("'")
    # systemd turns "$$" into "$" before bash sees it.
    script = line[len("-/bin/bash -c '"):-1].replace("$$", "$")
    return script.replace("logger ", "echo ")


def test_exec_stop_post_logs_how_it_ended_only_on_failure():
    script = _stop_post_script()
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env={"SERVICE_RESULT": "signal", "EXIT_CODE": "killed",
                              "EXIT_STATUS": "SEGV", "PATH": "/usr/bin:/bin"})
    assert "BCM ended abnormally (result=signal, killed=SEGV)" in out.stdout
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env={"SERVICE_RESULT": "success", "PATH": "/usr/bin:/bin"})
    assert out.stdout == "" and out.returncode == 0


def test_exec_stop_post_never_claims_a_restart():
    # A stop that timed out (SIGKILL after TimeoutStopSec) also lands here,
    # and systemd does not restart a stop job: the line must not say it does
    # nor use the "Restart BCM:" prefix the owner greps for real restarts.
    script = _stop_post_script()
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env={"SERVICE_RESULT": "timeout", "EXIT_CODE": "killed",
                              "EXIT_STATUS": "KILL", "PATH": "/usr/bin:/bin"})
    assert "BCM ended abnormally (result=timeout, killed=KILL)" in out.stdout
    assert "Restart BCM" not in out.stdout
    assert "restart" not in out.stdout.lower()


def test_main_enables_faulthandler():
    text = (REPO / "main.py").read_text(encoding="utf-8")
    assert "faulthandler.enable(all_threads=True)" in text
