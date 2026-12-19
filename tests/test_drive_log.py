"""tools/bcm-drive-log.sh — the always-on drive recorder (--auto) and its unit."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools" / "bcm-drive-log.sh"
UNIT = REPO / "config" / "systemd" / "bcm-drive-log.service"


def _text(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


class TestUnitAndInstall:
    def test_unit_runs_auto_mode_quietly(self):
        unit = UNIT.read_text(encoding="utf-8")
        assert "ExecStart=/bin/bash /opt/bcm/tools/bcm-drive-log.sh --auto" in unit
        assert "StandardInput=null" in unit
        assert "Nice=10" in unit and "IOSchedulingClass=idle" in unit
        assert "WantedBy=multi-user.target" in unit

    @pytest.mark.parametrize("script", ["config/scripts/apply-fixes.sh",
                                        "config/scripts/setup-x86.sh"])
    def test_setup_scripts_install_and_enable_it(self, script):
        text = _text(script)
        assert ('install -m 0644 "$BCM_DIR/config/systemd/bcm-drive-log.service" '
                "/etc/systemd/system/bcm-drive-log.service") in text
        assert "systemctl enable bcm-drive-log.service" in text

    def test_script_options(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for opt in ('"--auto"', '"--mark"', '"--pack"'):
            assert opt in text
        # auto mode: rotation + free-space guard, no packing on stop,
        # MockGPIO noise filtered from the live BCM journal
        assert "BCM_DRIVE_KEEP" in text and "MIN_FREE_MB=300" in text
        assert '[ "$AUTO" -eq 0 ] && pack "$DIR"' in text
        assert "grep --line-buffered -v 'MockGPIO pin'" in text


def _run_env(tmp_path):
    env = dict(os.environ)
    env.update(BCM_DRIVE_BASE=str(tmp_path / "dl"), BCM_DRIVE_INTERVAL="1",
               BCM_DRIVE_KEEP="3", BCM_USER="root", BCM_DIR=str(tmp_path / "nobcm"))
    return env


@pytest.mark.skipif(shutil.which("bash") is None or os.geteuid() != 0,
                    reason="needs bash and root (the script refuses to run without sudo)")
class TestAutoMode:
    def test_rotates_marks_and_packs(self, tmp_path):
        env = _run_env(tmp_path)
        base = tmp_path / "dl"
        for i in range(3):
            (base / f"20200101-00000{i}").mkdir(parents=True)
        proc = subprocess.Popen(["bash", str(SCRIPT), "--auto"], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.time() + 15
            def started():
                return any((not p.name.startswith("20200101")) and (p / "snap.log").exists()
                           for p in base.iterdir())
            while time.time() < deadline and not started():
                time.sleep(0.2)
            runs = sorted(p.name for p in base.iterdir())
            # KEEP=3: two old runs stay, the oldest is gone, a new one started
            assert len(runs) == 3 and "20200101-000000" not in runs
            mark = subprocess.run(["bash", str(SCRIPT), "--mark", "ścinka"], env=env,
                                  capture_output=True, text=True, timeout=10)
            assert mark.returncode == 0, mark.stdout + mark.stderr
        finally:
            proc.send_signal(signal.SIGTERM)
            out, _ = proc.communicate(timeout=20)
        newest = base / sorted(p.name for p in base.iterdir())[-1]
        assert "ZNACZNIK" in (newest / "snap.log").read_text() and "ścinka" in (newest / "snap.log").read_text()
        assert (newest / "end.txt").exists()
        assert "Paczka" not in out                      # auto mode: no packing on stop

        packed = subprocess.run(["bash", str(SCRIPT), "--pack", "2"], env=env,
                                capture_output=True, text=True, timeout=30)
        assert packed.returncode == 0, packed.stdout + packed.stderr
        archive = Path(packed.stdout.split("Paczka do wysłania: ")[1].split(" (")[0])
        try:
            names = subprocess.run(["tar", "-tzf", str(archive)], capture_output=True,
                                   text=True, check=True).stdout
            assert newest.name in names and "20200101-000002" in names
        finally:
            archive.unlink(missing_ok=True)

    def test_bad_pack_count_is_refused(self, tmp_path):
        r = subprocess.run(["bash", str(SCRIPT), "--pack", "x"], env=_run_env(tmp_path),
                           capture_output=True, text=True, timeout=10)
        assert r.returncode == 2
