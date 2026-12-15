"""setup-x86.sh must not strip the car when there is no internet.

Owner's report: the script removed the BCM services, autologin, ~/.xinitrc
and the venv (phase 1), then died at ``apt-get update`` without network —
the car was left with no BCM at all. Phase 0 now checks the network BEFORE
anything is touched. Only the Phase 0 block is executed here (in a sandbox
with stub commands on PATH); the rest of the script is never run.
"""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SETUP = (REPO / "config" / "scripts" / "setup-x86.sh").read_text(encoding="utf-8")
TETHER = REPO / "config" / "scripts" / "bcm-tether-up.sh"

PHASE0_START = SETUP.index("# ─── Phase 0: Network preflight")
PHASE1_START = SETUP.index("# ─── Phase 1: Cleanup")


def test_preflight_runs_before_any_cleanup():
    assert PHASE0_START < PHASE1_START
    before = SETUP[:PHASE0_START]
    # Nothing destructive before the network check.
    for cmd in ("rm -", "systemctl stop", "systemctl disable", "apt-get"):
        assert cmd not in before, cmd


def test_venv_removed_only_when_online():
    phase1 = SETUP[PHASE1_START:SETUP.index("# ─── Phase 2")]
    idx = phase1.index('rm -rf "$BCM_DIR/.venv"')
    assert 'if [ "$OFFLINE" -eq 0 ]; then' in phase1[max(0, idx - 120):idx]


def test_apt_and_pip_skipped_offline():
    phase2 = SETUP[SETUP.index("# ─── Phase 2"):SETUP.index("# ─── Phase 3")]
    assert 'apt-get install -y -qq "${APT_PKGS[@]}"' in phase2
    assert 'if [ "$OFFLINE" -eq 1 ]; then' in phase2
    phase3 = SETUP[SETUP.index("# ─── Phase 3"):SETUP.index("# ─── Phase 4")]
    pip = phase3.index("pip install")
    assert phase3.index('if [ "$OFFLINE" -eq 1 ]; then') < pip


def _run_phase0(tmp_path, *, net: bool, installed: bool, venv: bool):
    """Execute only the Phase 0 block with stubbed getent/timeout/dpkg-query."""
    stub = tmp_path / "bin"
    stub.mkdir()

    def make(name, body):
        p = stub / name
        p.write_text("#!/bin/bash\n" + body + "\n")
        p.chmod(0o755)

    make("getent", "exit 0" if net else "exit 2")
    make("timeout", "exit 0" if net else "exit 1")
    make("dpkg-query", "printf installed" if installed else "printf not-installed")
    bcm = tmp_path / "bcm"
    if venv:
        (bcm / ".venv" / "bin").mkdir(parents=True)
        py = bcm / ".venv" / "bin" / "python"
        py.write_text("#!/bin/bash\nexit 0\n")
        py.chmod(0o755)
    block = SETUP[PHASE0_START:PHASE1_START]
    script = (
        "set -euo pipefail\n"
        f'BCM_DIR="{bcm}"\nRED=""\nNC=""\n'
        'warn() { echo "WARN: $1"; }\n'
        + block +
        '\necho "RESULT OFFLINE=$OFFLINE"\n'
    )
    env = dict(os.environ, PATH=f"{stub}:{os.environ['PATH']}")
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          env=env, timeout=30)


@pytest.mark.parametrize("installed, venv", [(True, True), (False, True), (True, False)])
def test_online_is_normal_setup(tmp_path, installed, venv):
    r = _run_phase0(tmp_path, net=True, installed=installed, venv=venv)
    assert r.returncode == 0, r.stderr
    assert "RESULT OFFLINE=0" in r.stdout


def test_offline_with_everything_installed_keeps_venv(tmp_path):
    r = _run_phase0(tmp_path, net=False, installed=True, venv=True)
    assert r.returncode == 0, r.stderr
    assert "RESULT OFFLINE=1" in r.stdout


@pytest.mark.parametrize("installed, venv, why", [
    (False, True, "missing packages"),
    (True, False, "venv"),
])
def test_offline_without_prerequisites_stops_untouched(tmp_path, installed, venv, why):
    r = _run_phase0(tmp_path, net=False, installed=installed, venv=venv)
    assert r.returncode == 1
    assert "NOTHING was changed" in r.stdout
    assert why in r.stdout
    assert "RESULT" not in r.stdout
    assert "bcm-tether-up.sh" in r.stdout


def test_tether_helper_parses_and_is_executable():
    assert os.access(TETHER, os.X_OK)
    subprocess.run(["bash", "-n", str(TETHER)], check=True)
    text = TETHER.read_text(encoding="utf-8")
    # Uses BCM's own phone profile first and never edits profiles for good.
    assert "bcm-car-phone" in text
    assert "connection add" not in text and "connection modify" not in text
