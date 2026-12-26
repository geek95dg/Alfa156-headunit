"""Settings → "Restart kiosku": BCM and the whole X session come back.

Owner's report: the button removed the GUI and nothing started again. The
endpoint killed Chromium, which ~/.xinitrc starts only once. Nothing real is
run here: systemd-run / systemctl / pkill are fakes.
"""

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.dashboard import web_viewer
from src.power import kiosk_watchdog

SCRIPT = Path(__file__).resolve().parent.parent / "config/scripts/bcm-kiosk-restart.sh"


@pytest.fixture
def post(monkeypatch):
    """POST /api/kiosk/restart with the worker thread run in place; returns
    the commands it ran. ``codes``: exit code (or exception) per program."""
    def _post(codes=None):
        calls = []

        def run(cmd, **_kw):
            calls.append(cmd)
            code = (codes or {}).get(cmd[0], 0)
            if isinstance(code, Exception):
                raise code
            return SimpleNamespace(returncode=code, stdout="", stderr="no")

        class InlineThread:
            def __init__(self, target, **_kw):
                self.start = target

        client = web_viewer.WebViewer(event_bus=EventBus())._build_app().test_client()
        monkeypatch.setattr(web_viewer, "subprocess", SimpleNamespace(
            run=run, SubprocessError=subprocess.SubprocessError))
        monkeypatch.setattr(web_viewer, "threading", SimpleNamespace(Thread=InlineThread))
        monkeypatch.setattr(web_viewer.time, "sleep", lambda _s: None)
        res = client.post("/api/kiosk/restart")
        assert res.status_code == 200 and res.get_json()["ok"] is True
        return calls
    return _post


def test_endpoint_runs_the_script_outside_the_bcm_unit(post):
    calls = post()
    assert len(calls) == 1
    assert calls[0][0] == "systemd-run"
    assert calls[0][-2:] == ["/bin/bash", str(SCRIPT)]


@pytest.mark.parametrize("failure", [1, FileNotFoundError("systemd-run")])
def test_endpoint_falls_back_to_a_plain_bcm_restart(post, failure):
    calls = post({"systemd-run": failure})
    assert calls[1:] == [["systemctl", "restart", "--no-block", "bcm-headunit.service"]]


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not installed")
class TestScript:
    def _run(self, tmp_path, *args, autologin=True, xinit=True, bcm_rc=0):
        exec_start = "/sbin/agetty " + ("--autologin abner tty1" if autologin else "tty1")
        fakes = {
            "systemctl": f'case "$1" in show) echo "{exec_start}";; '
                         f'*) echo "systemctl $*" >> "$LOG"; '
                         f'case "$2" in bcm-*) exit {bcm_rc};; esac;; esac',
            "pkill": f'echo "pkill $*" >> "$LOG"; exit {0 if xinit else 1}',
        }
        for name, body in fakes.items():
            path = tmp_path / name
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)
        log = tmp_path / "log"
        res = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=10,
                             env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "LOG": str(log)})
        assert res.returncode == 0, res.stderr
        return log.read_text().splitlines()

    @pytest.mark.parametrize("bcm_rc", [0, 1])
    def test_bcm_first_then_the_x_session(self, tmp_path, bcm_rc):
        # Also when BCM's restart fails: systemd retries it, the screen waits.
        assert self._run(tmp_path, bcm_rc=bcm_rc) == [
            "systemctl restart bcm-headunit.service", "pkill -TERM -x xinit"]

    def test_no_session_gets_a_fresh_login(self, tmp_path):
        assert self._run(tmp_path, xinit=False)[-1] == "systemctl restart getty@tty1.service"

    def test_session_nothing_would_restart_is_left_alone(self, tmp_path):
        assert self._run(tmp_path, autologin=False) == [
            "systemctl restart bcm-headunit.service"]

    def test_screen_only_leaves_bcm_running(self, tmp_path):
        assert self._run(tmp_path, "--screen-only") == ["pkill -TERM -x xinit"]


class TestWatchdog:
    """Owner's report: black screen also after suspend + wake, music on."""

    @pytest.fixture
    def car(self, monkeypatch):
        car = SimpleNamespace(browser=True, xinit=True, now=100.0, restarts=0,
                              dog=kiosk_watchdog.KioskWatchdog())

        def run(cmd, **_kw):
            if cmd[0] == "pgrep":
                up = car.xinit if cmd[-1] == "xinit" else car.browser
                return SimpleNamespace(returncode=2 if up is None else int(not up))
            assert cmd == ["/bin/bash", str(SCRIPT), "--screen-only"]
            car.restarts += 1
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        def watch(seconds):
            for _ in range(int(seconds / 5)):
                car.now += 5
                car.dog.check()
            return car.restarts

        car.watch = watch
        monkeypatch.setattr(kiosk_watchdog, "subprocess", SimpleNamespace(
            run=run, DEVNULL=None, SubprocessError=subprocess.SubprocessError))
        monkeypatch.setattr(kiosk_watchdog, "time", SimpleNamespace(monotonic=lambda: car.now))
        return car

    def test_dead_browser_brings_the_screen_back(self, car):
        assert car.watch(60) == 0
        car.browser = False
        assert car.watch(25) == 0            # ~/.xinitrc may still be starting it
        assert car.watch(10) == 1

    def test_gives_up_until_the_browser_was_seen_again(self, car):
        car.browser = False
        assert car.watch(600) == kiosk_watchdog.MAX_ATTEMPTS
        car.browser = True
        car.watch(5)
        car.browser = False
        assert car.watch(35) == kiosk_watchdog.MAX_ATTEMPTS + 1

    @pytest.mark.parametrize("browser, xinit", [(False, False), (None, True)])
    def test_no_session_or_unknown_is_left_alone(self, car, browser, xinit):
        car.browser, car.xinit = browser, xinit
        assert car.watch(300) == 0
