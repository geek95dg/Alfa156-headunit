"""Bring the kiosk screen back when its browser is gone.

``~/.xinitrc`` starts Chromium once. If it dies (crash, OOM kill), the X
session stays up with a black screen, and neither a BCM restart nor a
suspend/wake cycle helps: both leave X alone while the music plays on.

This thread checks every few seconds that a Chromium with the dashboard's
address runs. Missing for ``MISSING_S`` while xinit is alive, it ends the X
session through config/scripts/bcm-kiosk-restart.sh --screen-only (getty's
autologin starts a new one); BCM and Android Auto keep running.
"""

import subprocess
import threading
import time
from pathlib import Path

from src.core.logger import get_logger

log = get_logger("kiosk_watchdog")

SCRIPT = Path(__file__).resolve().parents[2] / "config/scripts/bcm-kiosk-restart.sh"
CHECK_S = 5.0
#: ~/.xinitrc needs a few seconds (display, touch) before it starts Chromium.
MISSING_S = 30.0
#: Attempts without the browser coming back; then stop flashing the screen.
MAX_ATTEMPTS = 3


def _running(*pgrep_args: str) -> bool | None:
    """True / False, or None when pgrep itself failed (unknown)."""
    try:
        code = subprocess.run(["pgrep", *pgrep_args], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(code)


class KioskWatchdog:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._missing_since: float | None = None
        self._attempts = 0

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="kiosk-watchdog").start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(CHECK_S):
            try:
                self.check()
            except Exception:
                log.exception("Kiosk watchdog check failed")

    def check(self) -> None:
        browser = _running("-f", "chrom.*localhost:5002")
        if browser:
            self._missing_since = None
            self._attempts = 0
            return
        # No X session (a new one is just starting) or unknown: not our case.
        if browser is None or not _running("-x", "xinit"):
            self._missing_since = None
            return
        # monotonic stands still during S3: sleeping is not "missing".
        now = time.monotonic()
        if self._missing_since is None:
            self._missing_since = now
        if now - self._missing_since < MISSING_S or self._attempts >= MAX_ATTEMPTS:
            return
        self._attempts += 1
        self._missing_since = None
        log.warning("Kiosk browser gone for %d s — restarting the screen "
                    "(attempt %d/%d)", int(MISSING_S), self._attempts, MAX_ATTEMPTS)
        res = subprocess.run(["/bin/bash", str(SCRIPT), "--screen-only"],
                             capture_output=True, text=True, timeout=30)
        log.info("Kiosk restart script: %s", (res.stdout + res.stderr).strip()[:300])
