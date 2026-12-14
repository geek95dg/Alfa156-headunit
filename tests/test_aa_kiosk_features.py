"""Unit and integration tests for AA auto-restart and kiosk restart features."""

import json
import os
import signal
import subprocess
import threading
import time
import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.multimedia.openauto import OpenAutoController
from src.dashboard.i18n import t, STRINGS


class TestAAAutoRestartController:
    """Tests for OpenAutoController auto-restart and connection watchdog."""

    def setup_method(self):
        self.bus = EventBus()
        self.config = BCMConfig(platform_override="x86")
        # Prevent unit tests from overwriting real config YAML on disk
        self.config.save = lambda path=None: None
        self.ctrl = OpenAutoController(self.config, self.bus)

    def test_default_config_values(self):
        assert self.ctrl.auto_restart_enabled is True
        assert self.ctrl._connection_timeout == 90
        assert self.ctrl._max_connection_restarts == 3
        assert self.ctrl._connection_restart_count == 0

    def test_property_getter_and_setter(self):
        events = []
        self.bus.subscribe("multimedia.aa_auto_restart", lambda t, v, ts: events.append(v))

        self.ctrl.auto_restart_enabled = False
        assert self.ctrl.auto_restart_enabled is False
        assert self.config.get("multimedia.aa_auto_restart") is False
        assert False in events

        self.ctrl.auto_restart_enabled = True
        assert self.ctrl.auto_restart_enabled is True
        assert self.config.get("multimedia.aa_auto_restart") is True
        assert True in events

    def test_event_bus_remote_toggle(self):
        assert self.ctrl.auto_restart_enabled is True
        self.bus.publish("multimedia.set_auto_restart", False)
        assert self.ctrl.auto_restart_enabled is False
        self.bus.publish("multimedia.set_auto_restart", True)
        assert self.ctrl.auto_restart_enabled is True

    def test_manual_restart_request_via_event_bus(self, openauto_sandbox):
        # Publishing multimedia.restart_request triggers restart() in a
        # thread. The conftest sandbox stands in for pgrep/fuser/kill and
        # bluetoothctl, and the thread is joined before the test ends so it
        # can never outlive the sandbox.
        events = []
        self.bus.subscribe("multimedia.openauto_status", lambda t, v, ts: events.append(v))
        self.bus.publish("multimedia.restart_request", True)
        _join_threads("aa-bus-restart")
        # Without binary, start returns False and status is unavailable/stopped
        assert "unavailable" in events or "stopped" in events
        assert openauto_sandbox.kills == []
        assert not self.ctrl.restart_in_progress

    def test_bt_connected_arms_timer_and_resets_restart_count(self):
        self.ctrl._connection_restart_count = 2
        self.ctrl._connection_exhausted = True
        self.ctrl._running = True

        self.bus.publish("bt.connected", {"address": "11:22:33:44:55:66", "name": "Phone"})
        assert self.ctrl._connection_restart_count == 0
        assert self.ctrl._connection_exhausted is False
        assert self.ctrl._last_start_or_trigger_time > 0

    def test_bt_disconnected_clears_connected_state(self):
        self.ctrl._device_connected.set()
        self.bus.publish("bt.disconnected", {"address": "11:22:33:44:55:66"})
        assert not self.ctrl._device_connected.is_set()

    def test_watchdog_does_not_restart_when_disabled(self, monkeypatch):
        # One real _connection_watchdog pass with auto-restart off and the
        # connection timeout long gone: no stop()/start(), then the loop
        # ends when _running drops (set by the fake sleep).
        from src.multimedia import openauto

        class _Alive:
            pid = 4242

            def poll(self):
                return None

        self.ctrl.auto_restart_enabled = False
        self.ctrl._running = True
        self.ctrl._process = _Alive()
        self.ctrl._connection_timeout = 0.1
        self.ctrl._last_start_or_trigger_time = time.time() - 10
        calls = []
        monkeypatch.setattr(self.ctrl, "stop", lambda: calls.append("stop"))
        monkeypatch.setattr(self.ctrl, "start", lambda: calls.append("start"))
        sleeps = []

        def _sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 3:
                self.ctrl._running = False

        monkeypatch.setattr(openauto, "time", type("T", (), {
            "time": staticmethod(time.time), "monotonic": staticmethod(time.monotonic),
            "sleep": staticmethod(_sleep)}))
        self.ctrl._connection_watchdog()
        assert calls == []
        assert len(sleeps) == 3

    def test_connection_watchdog_survives_its_own_restarts(self, monkeypatch):
        # Regression: the watchdog's own auto-restart calls stop(); start()
        # from inside the watchdog thread. start() only spawns a watchdog when
        # none is alive, so the watchdog has to keep looping afterwards —
        # otherwise only one of the max_connection_restarts attempts happens.
        from src.multimedia import openauto

        class _Proc:
            pid = 4242
            returncode = None
            stdout = None

            def poll(self):
                return None

            def send_signal(self, sig):
                self.returncode = 0

            def wait(self, timeout=None):
                return 0

        ctrl = self.ctrl
        ctrl._binary = "/bin/true"
        for name in ("_wait_for_mic_state", "_take_geometry_snapshot", "_write_ini",
                     "_kill_stale", "_stop_xvfb", "_force_fullscreen_window",
                     "_read_logs", "_watchdog"):
            monkeypatch.setattr(ctrl, name, lambda *a, **k: None)
        monkeypatch.setattr(ctrl, "_start_xvfb", lambda *a, **k: ":99")
        monkeypatch.setattr(openauto.subprocess, "Popen", lambda *a, **k: _Proc())
        ctrl._connection_timeout = 0.05
        ctrl._max_connection_restarts = 3
        failed = []
        self.bus.subscribe("multimedia.aa_connection_failed",
                           lambda t, v, ts: failed.append(v))
        try:
            assert ctrl.start()
            deadline = time.monotonic() + 5
            while not ctrl._connection_exhausted and time.monotonic() < deadline:
                time.sleep(0.01)
            assert ctrl._connection_restart_count == 3
            assert ctrl._connection_exhausted is True
            assert failed == [True]
            wd = ctrl._connection_watchdog_thread
            assert wd is not None and wd.is_alive()
            assert sum(th.name == "aa-connection-watchdog"
                       for th in threading.enumerate()) == 1
            # A BT connect re-arms the same (still running) watchdog.
            self.bus.publish("bt.connected", {"address": "11:22:33:44:55:66",
                                              "name": "Phone"})
            deadline = time.monotonic() + 5
            while ctrl._connection_restart_count < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert ctrl._connection_restart_count >= 1
        finally:
            ctrl.auto_restart_enabled = False
            ctrl.stop()
            _join_threads("aa-connection-watchdog")


def _join_threads(name: str, timeout: float = 5.0) -> None:
    """Wait for every live thread called ``name`` (fails if one hangs)."""
    deadline = time.monotonic() + timeout
    for thread in [th for th in threading.enumerate() if th.name == name]:
        thread.join(max(0.0, deadline - time.monotonic()))
        assert not thread.is_alive(), f"{name} thread did not finish"


class TestAARestartSafety:
    """restart() concurrency, the cleanup helpers' argv, and the PID guard.

    Replaces the old root-level test_aa_restart.py, which ran the real
    _kill_stale()/_reset_bt_adapter()/_kill_processes_on_port() (pgrep +
    SIGKILL, Bluetooth power cycle) on whatever machine ran it. Everything
    here goes through the conftest ``openauto_sandbox``.
    """

    def setup_method(self):
        self.bus = EventBus()
        self.config = BCMConfig(platform_override="x86")
        self.config.save = lambda path=None: None
        self.ctrl = OpenAutoController(self.config, self.bus)

    def test_concurrent_restart_runs_once(self, monkeypatch):
        entered = threading.Event()
        release = threading.Event()
        stop_calls = []

        def blocking_stop():
            stop_calls.append(1)
            entered.set()
            release.wait(5)

        monkeypatch.setattr(self.ctrl, "stop", blocking_stop)
        monkeypatch.setattr(self.ctrl, "start", lambda: True)
        results = []
        first = threading.Thread(target=lambda: results.append(self.ctrl.restart()))
        first.start()
        try:
            assert entered.wait(5), "first restart() never reached stop()"
            assert self.ctrl.restart_in_progress is True
            # Second request while the first is stuck in stop(): refused at
            # once, without calling stop() again.
            assert self.ctrl.restart() is False
        finally:
            release.set()
            first.join(5)
        assert results == [True]
        assert stop_calls == [1]
        assert self.ctrl.restart_in_progress is False
        # The lock is free again: a later restart runs normally.
        assert self.ctrl.restart() is True
        assert stop_calls == [1, 1]

    def test_fuser_gets_port_slash_tcp_and_never_our_pid(self, openauto_sandbox):
        own = os.getpid()

        def handler(argv, kwargs):
            if argv[0] == "fuser":
                return subprocess.CompletedProcess(
                    argv, 0, stdout=f" {own} 4242c 4242 junk\n", stderr="5000/tcp:")
            return None

        openauto_sandbox.handler = handler
        self.ctrl._kill_processes_on_port(5000)
        assert ["fuser", "5000/tcp"] in openauto_sandbox.calls
        assert openauto_sandbox.kills == [(4242, signal.SIGKILL)]

    def test_ss_fallback_matches_exact_port_and_skips_own_pid(self, openauto_sandbox):
        own = os.getpid()
        ss_out = (
            "State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
            'LISTEN 0 5 0.0.0.0:5000 0.0.0.0:* users:(("btservice",pid=777,fd=3))\n'
            f'LISTEN 0 5 0.0.0.0:5000 0.0.0.0:* users:(("python3",pid={own},fd=9))\n'
            'LISTEN 0 5 0.0.0.0:50000 0.0.0.0:* users:(("other",pid=888,fd=3))\n'
        )

        def handler(argv, kwargs):
            if argv[0] == "fuser":
                raise FileNotFoundError("fuser")
            if argv[0] == "ss":
                return subprocess.CompletedProcess(argv, 0, stdout=ss_out, stderr="")
            return None

        openauto_sandbox.handler = handler
        self.ctrl._kill_processes_on_port(5000)
        assert openauto_sandbox.kills == [(777, signal.SIGKILL)]

    def test_kill_stale_terminates_matches_but_not_us(self, openauto_sandbox):
        own = os.getpid()

        def handler(argv, kwargs):
            if argv[:2] == ["pgrep", "-f"]:
                return subprocess.CompletedProcess(argv, 0, stdout=f"{own}\n31337\n", stderr="")
            return None

        openauto_sandbox.handler = handler
        self.ctrl._kill_stale()
        pids = {pid for pid, _sig in openauto_sandbox.kills}
        assert pids == {31337}
        assert (31337, signal.SIGTERM) in openauto_sandbox.kills
        assert (31337, signal.SIGKILL) in openauto_sandbox.kills
        assert openauto_sandbox.ran("pgrep", "-f", "autoapp")
        assert openauto_sandbox.ran("pgrep", "-f", "btservice")
        assert ["fuser", "5000/tcp"] in openauto_sandbox.calls

    def test_bt_reset_commands_are_recorded_not_run(self, openauto_sandbox):
        def handler(argv, kwargs):
            if argv == ["bluetoothctl", "list"]:
                return subprocess.CompletedProcess(
                    argv, 0, stdout="Controller AA:BB:CC:DD:EE:FF hci0 [default]\n", stderr="")
            return None

        openauto_sandbox.handler = handler
        self.ctrl._reset_bt_adapter()
        assert ["bluetoothctl", "power", "off"] in openauto_sandbox.calls
        assert ["bluetoothctl", "power", "on"] in openauto_sandbox.calls

    def test_real_kill_guard_refuses_own_and_special_pids(self, openauto_sandbox):
        # Signal 0 only probes — harmless even if the guard were broken.
        real = openauto_sandbox.real_kill_pid
        assert real(os.getpid(), 0) is False
        assert real(0, 0) is False
        assert real(-1, 0) is False
        assert real(1, 0) is False

    def test_xvfb_start_publishes_stream_epoch_once(self, openauto_sandbox, monkeypatch):
        epochs = []
        self.bus.subscribe("multimedia.aa_stream_epoch", lambda t, v, ts: epochs.append(v))

        class _FakeXvfb:
            pid = 4321
            stderr = None

            def poll(self):
                return None

        openauto_sandbox.subprocess.Popen = lambda *a, **k: _FakeXvfb()
        monkeypatch.setattr(OpenAutoController, "_cleanup_stale_xvfb",
                            staticmethod(lambda display: None))
        monkeypatch.setattr(self.ctrl, "_start_window_manager", lambda display: None)
        assert self.ctrl._start_xvfb() == ":99"
        assert len(epochs) == 1 and epochs[0] > 0
        # Already running: same X server, the open streams are still valid.
        assert self.ctrl._start_xvfb() == ":99"
        assert len(epochs) == 1
        self.ctrl._xvfb_process = None


class TestI18nNewKeys:
    """Verify all new i18n keys exist and match across Polish and English."""

    def test_aa_and_kiosk_keys_in_pl(self):
        assert "aa_auto_restart" in STRINGS["pl"]
        assert "aa_auto_restart_desc" in STRINGS["pl"]
        assert "aa_restart" in STRINGS["pl"]
        assert "kiosk_restart" in STRINGS["pl"]
        assert "kiosk_restart_confirm" in STRINGS["pl"]
        assert "system_reboot" in STRINGS["pl"]
        assert "system_reboot_confirm" in STRINGS["pl"]
        assert "system_rebooting" in STRINGS["pl"]
        assert "system_reboot_desc" in STRINGS["pl"]
        assert "system_control" in STRINGS["pl"]

    def test_aa_and_kiosk_keys_in_en(self):
        assert "aa_auto_restart" in STRINGS["en"]
        assert "aa_auto_restart_desc" in STRINGS["en"]
        assert "aa_restart" in STRINGS["en"]
        assert "kiosk_restart" in STRINGS["en"]
        assert "kiosk_restart_confirm" in STRINGS["en"]
        assert "system_reboot" in STRINGS["en"]
        assert "system_reboot_confirm" in STRINGS["en"]
        assert "system_rebooting" in STRINGS["en"]
        assert "system_reboot_desc" in STRINGS["en"]
        assert "system_control" in STRINGS["en"]

    def test_translations_return_strings(self):
        assert t("kiosk_restart", "pl") == "Restart kiosku"
        assert t("kiosk_restart", "en") == "Restart Kiosk"
        assert t("aa_restart", "pl") == "Restartuj AA"
        assert t("aa_restart", "en") == "Restart AA"
        assert t("system_reboot", "pl") == "Restart komputera"
        assert t("system_reboot", "en") == "Reboot System"


class TestWebViewerAPI:
    """Test web viewer endpoints for AA config, AA restart, and kiosk restart."""

    @pytest.fixture
    def test_client(self):
        from flask import Flask
        from src.dashboard.web_viewer import WebViewer

        bus = EventBus()
        cfg = BCMConfig(platform_override="x86")
        cfg.save = lambda path=None: None
        ctrl = OpenAutoController(cfg, bus)
        viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)

        # Create a Flask test client using viewer routes
        from flask import jsonify, request
        app = Flask(__name__)

        # Replicate routes from web_viewer for testing
        def _get_openauto():
            return ctrl

        @app.route("/api/config", methods=["GET"])
        def api_config_get():
            return jsonify({
                "theme": cfg.get("display.dashboard.theme", "heritage"),
                "aa_auto_restart": cfg.get("multimedia.aa_auto_restart", True),
            })

        @app.route("/api/config", methods=["POST"])
        def api_config_set():
            data = request.get_json(silent=True) or {}
            if "aa_auto_restart" in data:
                cfg.set("multimedia.aa_auto_restart", data["aa_auto_restart"])
                ctrl.auto_restart_enabled = bool(data["aa_auto_restart"])
            return jsonify({"ok": True})

        @app.route("/api/aa/config", methods=["GET"])
        def aa_config_get():
            return jsonify({
                "auto_restart": ctrl.auto_restart_enabled,
                "timeout": ctrl._connection_timeout,
                "status": "unavailable",
            })

        @app.route("/api/aa/config", methods=["POST"])
        def aa_config_set():
            data = request.get_json(silent=True) or {}
            if "auto_restart" in data:
                ctrl.auto_restart_enabled = bool(data["auto_restart"])
                return jsonify({"ok": True, "auto_restart": ctrl.auto_restart_enabled})
            return jsonify({"error": "missing auto_restart"}), 400

        @app.route("/api/aa/restart", methods=["POST"])
        def aa_restart():
            ctrl.restart()
            return jsonify({"ok": True, "status": "restarting"})

        @app.route("/api/kiosk/restart", methods=["POST"])
        def kiosk_restart():
            return jsonify({"ok": True, "message": "kiosk restarting"})

        @app.route("/api/system/reboot", methods=["POST"])
        def api_system_reboot():
            if viewer._event_bus:
                viewer._event_bus.publish("power.shutting_down", True)
            return jsonify({"ok": True, "message": "system reboot initiated"})

        return app.test_client(), ctrl, cfg, bus, viewer

    def test_aa_config_get(self, test_client):
        client, ctrl, cfg, bus, viewer = test_client
        res = client.get("/api/aa/config")
        assert res.status_code == 200
        data = res.get_json()
        assert data["auto_restart"] is True
        assert data["timeout"] == 90

    def test_aa_config_set(self, test_client):
        client, ctrl, cfg, bus, viewer = test_client
        res = client.post("/api/aa/config", json={"auto_restart": False})
        assert res.status_code == 200
        data = res.get_json()
        assert data["ok"] is True
        assert data["auto_restart"] is False
        assert ctrl.auto_restart_enabled is False

    def test_aa_restart_endpoint(self, test_client, openauto_sandbox):
        # The replicated route runs the real restart() synchronously — safe
        # only because the sandbox records pgrep/fuser/bluetoothctl.
        client, ctrl, cfg, bus, viewer = test_client
        res = client.post("/api/aa/restart")
        assert res.status_code == 200
        data = res.get_json()
        assert data["ok"] is True
        assert data["status"] == "restarting"
        assert openauto_sandbox.kills == []

    def test_kiosk_restart_endpoint(self, test_client):
        client, ctrl, cfg, bus, viewer = test_client
        res = client.post("/api/kiosk/restart", json={"scope": "kiosk"})
        assert res.status_code == 200
        data = res.get_json()
        assert data["ok"] is True
        assert data["message"] == "kiosk restarting"

    def test_system_reboot_endpoint(self, test_client):
        client, ctrl, cfg, bus, viewer = test_client
        events = []
        bus.subscribe("power.shutting_down", lambda t, v, ts: events.append(v))

        res = client.post("/api/system/reboot")
        assert res.status_code == 200
        data = res.get_json()
        assert data["ok"] is True
        assert data["message"] == "system reboot initiated"
        assert True in events

    def test_dashboard_data_includes_aa_auto_restart(self, test_client):
        client, ctrl, cfg, bus, viewer = test_client
        data = viewer._get_dashboard_data()
        assert "aa_auto_restart" in data
        assert data["aa_auto_restart"] is True


class _FakeClock:
    """Stands in for ``time`` inside openauto.py: sleep() advances the clock."""

    def __init__(self):
        self.now = 1000.0
        self.slept = 0.0
        self.on_sleep = None

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        seconds = max(0.0, float(seconds))
        self.now += seconds
        self.slept += seconds
        if self.on_sleep:
            self.on_sleep()


class _DeadProc:
    """An autoapp that has already exited."""

    pid = 31337

    def __init__(self, code=134):
        self.returncode = code

    def poll(self):
        return self.returncode


class TestAACrashWatchdog:
    """GitHub #12: crash restarts back off and stop after N in a row.

    The counter used to be a local of _watchdog() while every crash restart
    started a new _watchdog thread, so it never passed 1: restarts every
    3 s forever and the "failed" branch was dead code.
    """

    def setup_method(self):
        self.bus = EventBus()
        self.config = BCMConfig(platform_override="x86")
        self.config.save = lambda path=None: None
        self.ctrl = OpenAutoController(self.config, self.bus)
        self.events = []
        for topic in ("multimedia.openauto_status", "multimedia.openauto_error",
                      "audio.source_available"):
            self.bus.subscribe(topic, lambda t, v, ts: self.events.append((t, v)))

    def _wire(self, monkeypatch, lifetime=1.0):
        """Fake clock + a start() that launches an autoapp dying after ``lifetime`` s."""
        from src.multimedia import openauto
        clock = _FakeClock()
        monkeypatch.setattr(openauto, "time", clock)
        monkeypatch.setattr(self.ctrl, "_stop_xvfb", lambda: None)
        self.kills = []
        monkeypatch.setattr(self.ctrl, "_kill_stale", lambda: self.kills.append(1))
        self.starts = []
        self.delays = []
        self._last_slept = 0.0

        def fake_start():
            self.delays.append(round(clock.slept - self._last_slept))
            self._last_slept = clock.slept
            self.starts.append(clock.now)
            self.ctrl._running = True
            self.ctrl._launch_monotonic = clock.now
            clock.now += lifetime          # it runs this long, then dies
            self.ctrl._process = _DeadProc()
            self._last_slept = clock.slept
            return True

        monkeypatch.setattr(self.ctrl, "start", fake_start)
        return clock

    def _run_watchdogs(self, limit=50):
        """What the chain of watchdog threads does, run inline."""
        for _ in range(limit):
            if not (self.ctrl._running and self.ctrl._process is not None):
                return
            self.ctrl._watchdog(self.ctrl._process)
        raise AssertionError("watchdog never gave up")

    def test_backoff_sequence(self):
        from src.multimedia.openauto import _crash_backoff_s
        assert [_crash_backoff_s(n) for n in range(1, 9)] == [3, 6, 12, 24, 48, 60, 60, 60]
        assert _crash_backoff_s(0) == 3
        assert _crash_backoff_s(1000) == 60

    def test_gives_up_after_max_restarts(self, monkeypatch):
        self._wire(monkeypatch)
        self.ctrl._max_crash_restarts = 5
        self.ctrl._running = True
        self.ctrl._launch_monotonic = 1000.0
        self.ctrl._process = _DeadProc()
        self._run_watchdogs()

        assert len(self.starts) == 5
        assert self.delays == [3, 6, 12, 24, 48]
        assert self.ctrl._running is False
        assert ("multimedia.openauto_status", "failed") in self.events
        errors = [v for t, v in self.events if t == "multimedia.openauto_error"]
        assert errors and errors[-1]["reason"] == "crash"
        assert errors[-1]["crashes"] == 6
        assert errors[-1]["exit_code"] == 134
        assert ("audio.source_available",
                {"source": "android_auto", "available": False}) in self.events

    def test_default_max_from_config(self):
        assert self.ctrl._max_crash_restarts == 5
        self.config.set("multimedia.aa_max_crash_restarts", 2)
        ctrl = OpenAutoController(self.config, EventBus())
        assert ctrl._max_crash_restarts == 2

    def test_long_run_resets_counter(self, monkeypatch):
        self._wire(monkeypatch, lifetime=120.0)   # each run is "stable"
        self.ctrl._max_crash_restarts = 2
        self.ctrl._running = True
        self.ctrl._launch_monotonic = 1000.0
        self.ctrl._process = _DeadProc()
        for _ in range(6):
            self.ctrl._watchdog(self.ctrl._process)
        assert self.ctrl._crash_count == 1
        assert len(self.starts) == 6
        assert set(self.delays) == {3}
        assert ("multimedia.openauto_status", "failed") not in self.events

    def test_stop_during_backoff_aborts_restart(self, monkeypatch):
        clock = self._wire(monkeypatch)
        self.ctrl._running = True
        self.ctrl._crash_count = 4                 # next delay: 48 s
        self.ctrl._launch_monotonic = clock.now
        self.ctrl._process = _DeadProc()

        def stop_after_two_seconds():
            if clock.slept >= 2:
                self.ctrl._running = False
        clock.on_sleep = stop_after_two_seconds
        self.ctrl._watchdog(self.ctrl._process)
        assert self.starts == []
        assert clock.slept < 5

    def test_stale_watchdog_leaves_new_process_alone(self, monkeypatch):
        self._wire(monkeypatch)
        self.ctrl._running = True
        old = _DeadProc()
        self.ctrl._process = _DeadProc()            # a newer launch
        self.ctrl._watchdog(old)
        assert self.starts == [] and self.ctrl._crash_count == 0

    def test_rfcomm_busy_kills_stale_before_retry(self, monkeypatch):
        self._wire(monkeypatch)
        self.ctrl._running = True
        self.ctrl._launch_monotonic = 1000.0
        self.ctrl._last_error_reason = "bt_rfcomm_busy"
        self.ctrl._process = _DeadProc()
        self.ctrl._watchdog(self.ctrl._process)
        assert self.kills == [1] and len(self.starts) == 1

    def test_manual_restart_resets_counter(self, monkeypatch):
        self.ctrl._crash_count = 6
        self.ctrl._last_error_reason = "aa_tcp_transfer"
        monkeypatch.setattr(self.ctrl, "stop", lambda: None)
        monkeypatch.setattr(self.ctrl, "_kill_stale", lambda: None)
        monkeypatch.setattr(self.ctrl, "_reset_bt_adapter", lambda: None)
        monkeypatch.setattr(self.ctrl, "start", lambda: True)
        self.ctrl.restart()
        assert self.ctrl._crash_count == 0
        assert self.ctrl._last_error_reason is None
        assert ("multimedia.openauto_error", None) in self.events

    def test_log_reader_classifies_and_resets_on_connect(self):
        lines = [b"[btservice] Server start failed. bind: Address already in use\n",
                 b"[btservice] Server start failed again\n",
                 b"Device Connected usb\n"]

        class _Proc:
            stdout = iter(lines)
        self.ctrl._process = _Proc()
        self.ctrl._running = True
        self.ctrl._crash_count = 3
        self.ctrl._read_logs()
        errors = [v for t, v in self.events if t == "multimedia.openauto_error"]
        # Published once per new reason, cleared when the phone connects.
        assert errors == [{"reason": "bt_rfcomm_busy"}, None]
        assert self.ctrl._crash_count == 0


class TestAutoappLogClassifier:
    @pytest.mark.parametrize("line,reason", [
        ("[btservice] Server start failed. bind: Address already in use", "bt_rfcomm_busy"),
        ("bind: Address already in use", "bt_rfcomm_busy"),
        ("AaSdk error code: 33 (TCP_TRANSFER), native code: 2", "aa_tcp_transfer"),
        ("Failed to connect to pulseaudio server", "no_pulse"),
        ("PulseAudio: connection refused", "no_pulse"),
        ("Device Connected", None),
        ("[AA] SocketInfoRequest Sent", None),
    ])
    def test_classify(self, line, reason):
        from src.multimedia.openauto import _classify_autoapp_line
        assert _classify_autoapp_line(line) == reason


class TestAAErrorI18n:
    KEYS = ("aa_failed", "aa_failed_msg", "aa_restarting_msg", "aa_unavailable",
            "aa_err_crash", "aa_err_bt_rfcomm_busy", "aa_err_aa_tcp_transfer",
            "aa_err_no_pulse")

    def test_keys_in_both_languages(self):
        for lang in ("pl", "en"):
            for key in self.KEYS:
                assert STRINGS[lang].get(key), (lang, key)
