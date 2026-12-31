"""Screen brightness through the main panel's OSD keys (backend ``osd`` of
src/power/brightness.py).

The car's main panel board ("10.1" LCD Display-G", 1540x720) changes its LED
backlight DIRECTLY with the Left/Up and Right/Down tact switches (no menu
opens; verified by the owner). The Pro Micro "presses" them through PC817
optocouplers (firmware v8.7, ``OSD UP|DN <n>``; docs/SCHEMATY_POLACZEN.md
§4.4.4). The board cannot tell BCM the backlight level, so this driver
COUNTS: it knows the level only after "homing" (more presses towards one
end than the panel has steps, or holding the key — the panel stops at its end), and from then
on adds up every press the board confirmed.

Rules (pure logic on an injected clock — tests/test_osd_brightness.py):

* Uncalibrated = off: ``osd_steps`` (how many presses the full range takes,
  counted by the owner — docs/TODO_2026-12-09.md) is 0 until set, and with 0
  this driver never sends anything (brightness.py keeps the css overlay).
* Homing: ``OSD DN <steps+2>`` (darkest end, level 0) or ``OSD UP
  <steps+2>`` (brightest end), then straight on to the target. ``osd_home:
  up`` (the default) always homes to the brightest end, so the driver never
  touches level 0 — the panel's minimum may switch the LED backlight OFF,
  which has not been checked yet. While the counted level is unknown or a
  home is running (and for the move straight after it) brightness.py keeps
  the css overlay on (:meth:`OsdDriver.overlay_needed`), so a night start
  does not glare. ``auto`` (towards the end nearer the target) and
  ``down`` are for a panel whose minimum is known to keep the backlight on.
* The firmware takes at most :data:`MAX_PRESSES` presses per command, so a
  longer home / release / move goes out in several commands (the owner's
  panel has 100 steps: 102 presses = 64 + 38). A home counts as done only
  after the last one.
* Holding a key makes the panel repeat the step by itself (checked by the
  owner). With ``osd_hold_full_s`` (measured: seconds from one end to the
  other while holding) and a board that reports ``OSD_HOLD``, homes and
  releases are one ``OSD HOLD`` of that time plus a margin instead of ~100
  presses. The repeat rate is not exact, so a hold is only ever used to
  reach an END of the range, where the panel stops; a move up to a target
  close to the top may go through the top the same way.
* The panel's brightness menu must be open first: with it closed, the first
  Right/Down press only opens it and changes nothing (measured by the
  owner; it closes by itself about 10 s after the last press). So with
  ``osd_menu_s`` > 0 every run starts with one uncounted Right/Down press
  ("wake") unless the menu is surely still open. Around the closing time
  (± :data:`MENU_MARGIN_S`) nobody knows whether it is open, and the press
  could count as a step — a move then waits until the menu is surely
  closed; a run to an end does not care.
* Floor: the target never goes below ``osd_min_step`` (>= 1) — the
  backlight is never driven to the panel's minimum by a brightness value.
* One command at a time: the next one only after ``OSD:IDLE`` for the
  previous one (and only after its ``OSD:ACK`` — a stale IDLE does not
  count). The level changes only on that confirmed IDLE.
* Anything uncertain → the level is UNKNOWN and the next move re-homes:
  ``OSD:STOP``, ``OSD:BUSY`` for our command, ``OSD:ERR``, a lost USB link
  (the firmware releases the keys by itself, and a reset leaves its pins
  Hi-Z), a ladder calibration on the board (``CAL:START``), no IDLE by the
  deadline (then one ``OSD?``, then give up), a new ``osd_steps`` /
  ``osd_brighter_key``, the owner's "Kalibruj (zeruj)".
* Re-home every ``osd_rehome_min`` (60) minutes of use, against slow drift
  from a press the panel did not register — but only when it is safe: the
  car stands still (``obd.speed`` / ``gps.speed`` < 3 km/h, fresh), or on
  the next manual change. Never as a timed sweep while driving.
* A new ``osd_steps`` / key from Settings waits :data:`SETTINGS_SETTLE_S`
  without further changes (each −1/+1 tap is its own POST) and lets a
  command the board is still pressing finish first.
* Rate / hysteresis: an automatic target must differ by ``osd_hysteresis_pp``
  (10 pp — twice the css step: every OSD move shows the panel's brightness
  bar) from the last one accepted, and moves are ``osd_min_interval_s``
  (15 s) apart; a manual value (slider, stalk) is applied at once.
* Leaving the backend: one ``OSD UP <steps+2>`` (full backlight) so the css
  overlay does not dim an already dimmed panel (like DDC's 100 % restore).
* Never ``OSD PWR``, never ``CAL``/``RESET`` — the command whitelist of
  src/input/promicro_serial.py refuses them anyway.

The driver does not run threads; brightness.py calls :meth:`OsdDriver.step`
on its ``brightness-hw`` worker (the only place a command is written — up to
~3 s blocking) and feeds bus events in from the dispatcher.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional

#: Most presses one firmware command takes (OSD_MAX_COUNT).
MAX_PRESSES = 64
#: Largest ``osd_steps`` (homing sends steps + 2 presses, split into
#: commands of at most MAX_PRESSES).
STEPS_MAX = 120
STEPS_MIN = 2
#: Firmware defaults (osd_logic.h): press 80 ms, gap 120 ms.
PRESS_MS_DEFAULT, GAP_MS_DEFAULT = 80, 120
PRESS_MS_RANGE = (30, 500)
GAP_MS_RANGE = (50, 2000)
#: ``osd_hold_full_s`` when set, and the firmware's OSD HOLD limits (ms).
HOLD_FULL_S_RANGE = (1.0, 15.0)
HOLD_MS_RANGE = (500, 20000)
#: ``osd_menu_s`` limits, and how inexact the measured value may be.
MENU_S_RANGE = (4.0, 120.0)
MENU_MARGIN_S = 2.0
#: Feature name of a firmware that knows ``OSD HOLD`` (FEAT: line).
HOLD_FEATURE = "OSD_HOLD"
#: … and of one built with OSD_SWAP_KEYS (its UP = the Left/Up key).
SWAP_FEATURE = "OSD_SWAP"
#: A move may overshoot to the top end by at most this part of the range.
HOLD_OVERSHOOT_MAX = 0.2
#: Extra wait for OSD:IDLE after the presses should be done (USB, loop).
DEADLINE_MARGIN_S = 3.0
#: After the deadline: one ``OSD?`` and this long for its answer.
QUERY_WAIT_S = 2.0
#: After a failure: wait before trying again (doubles up to the max).
BACKOFF_MIN_S = 5.0
BACKOFF_MAX_S = 120.0
#: ``OSD T`` gets no IDLE — its ACK (or nothing) within this.
TIMING_WAIT_S = 2.0
#: After the board (re)connects or the backend is chosen: wait this long
#: before the first press, so the first light reading (every 2 s) decides
#: where to home — not the boot-time slider value (a night start must not
#: sweep to a bright screen first).
SETTLE_S = 6.0
#: A new step count / key from Settings: wait this long without another
#: change before the re-home (the stepper sends one POST per tap).
SETTINGS_SETTLE_S = 3.0
#: ``OSD:BUSY`` answers to our own running command: wait at most this many
#: rounds (OSD? → BUSY → longer deadline) before giving up.
QUERY_ROUNDS_MAX = 4
#: Periodic re-home only while standing: speed below this, reported within
#: :data:`SPEED_FRESH_S`.
STATIONARY_KMH = 3.0
SPEED_FRESH_S = 10.0
#: How often the worker looks again while a re-home waits for a stop.
REHOME_POLL_S = 5.0

HOME_MODES = ("auto", "down", "up")
KEYS = ("right", "left")
STATES = ("off", "uncalibrated", "offline", "busy", "unknown", "homing", "moving",
          "ready", "error", "no_osd")


@dataclass(frozen=True)
class OsdSettings:
    """``display.auto_brightness.osd_*`` after validation."""
    steps: int = 0                  # 0 = not counted yet → driver inactive
    min_step: int = 1
    brighter_key: str = "right"     # which panel key brightens: right = Right/Down
    home: str = "up"
    press_ms: int = 0               # 0 = leave the firmware default (80)
    gap_ms: int = 0                 # 0 = firmware default (120)
    hold_full_s: float = 0.0        # end to end while holding a key; 0 = never hold
    menu_s: float = 0.0             # brightness menu closes after this; 0 = no menu
    min_interval_s: float = 15.0
    hysteresis_pp: int = 10
    rehome_s: float = 3600.0        # 0 = never periodically
    css_below_pct: int = 0          # css overlay below this %, panel at min_step
    floor_pct: int = 15             # display.auto_brightness.min_pct


def pct_to_step(pct: float, s: OsdSettings) -> int:
    """Brightness % → panel level. ``[lo, 100]`` maps linearly onto
    ``[min_step, steps]``, with ``lo`` = the larger of the brightness floor
    and ``css_below_pct`` (below it the css overlay dims further while the
    panel stays at ``min_step``)."""
    if s.steps <= 0:
        return 0
    lo = float(max(s.floor_pct, s.css_below_pct))
    lo = min(lo, 99.0)
    frac = (float(pct) - lo) / (100.0 - lo)
    frac = max(0.0, min(1.0, frac))
    step = s.min_step + int(math.floor(frac * (s.steps - s.min_step) + 0.5))
    return max(s.min_step, min(s.steps, step))


def step_time_s(s: OsdSettings) -> float:
    press = s.press_ms or PRESS_MS_DEFAULT
    gap = s.gap_ms or GAP_MS_DEFAULT
    return (press + gap) / 1000.0


def hold_ms(s: OsdSettings) -> int:
    """``OSD HOLD`` time that surely reaches the end from anywhere: the
    measured full sweep + 10 % + 0.5 s. 0 = holding is not configured."""
    if s.hold_full_s <= 0:
        return 0
    ms = int(math.ceil(round(s.hold_full_s * 1100.0 + 500.0, 3)))
    return max(HOLD_MS_RANGE[0], min(HOLD_MS_RANGE[1], ms))


class OsdDriver:
    """Counts the panel's backlight level and moves it with whitelisted
    ``OSD UP/DN <n>`` commands (see the module docstring).

    Args:
        settings: :class:`OsdSettings`.
        send: ``send(line) -> bool`` — ProMicroSerialListener.send_command
            (whitelisted there again); False = not written.
        clock: monotonic seconds.
    """

    def __init__(self, settings: OsdSettings, send: Callable[[str], bool],
                 clock: Callable[[], float]) -> None:
        self._s = settings
        self._send = send
        self._clock = clock
        self._lock = threading.Lock()
        self._connected = False
        self._busy = False
        self._no_osd = False
        self._can_hold = False         # the board reported OSD_HOLD
        self._swapped = False
        self._last_key_at: Optional[float] = None   # last confirmed press (menu open)
        self._level: Optional[int] = None
        self._want: Optional[int] = None
        self._want_pct: Optional[float] = None
        self._forced = False
        self._pending: Optional[dict] = None
        self._last_move_at: Optional[float] = None
        self._last_home_at: Optional[float] = None
        self._backoff_until: Optional[float] = None
        self._backoff_s = BACKOFF_MIN_S
        self._failures = 0
        self._timing_sent = False
        # Panel step count to release to full backlight (one ``OSD UP
        # <n+2>``) after leaving the backend; 0 = nothing to release. Kept
        # separately so ``osd_steps`` → 0 still releases with the OLD count.
        self._release = 0
        self._active = False
        self._not_before: Optional[float] = None
        self._settling = False          # home done, move to the target still due
        self._still_at: Optional[float] = None   # last "standing" speed sample
        self._moving_at: Optional[float] = None  # last "moving" speed sample

    # ── configuration / inputs (any thread) ───────────────────────────────

    @property
    def settings(self) -> OsdSettings:
        return self._s

    def update_settings(self, s: OsdSettings) -> None:
        """New osd_* values. A new step count or key mapping invalidates the
        counted level (re-home after :data:`SETTINGS_SETTLE_S` without
        another change); a command the board is still pressing is left to
        finish (its IDLE then only frees the queue). ``osd_steps`` → 0 while
        the panel is dimmed releases it with the old count. A new timing is
        sent again."""
        with self._lock:
            old = self._s
            self._s = s
            if old.steps > 0 and s.steps <= 0 and (self._active or self._release) \
                    and not self._no_osd:
                self._release = max(self._release, old.steps)
            if (s.steps, s.brighter_key, s.min_step) != (old.steps, old.brighter_key,
                                                         old.min_step):
                self._level = None
                self._settling = False
                if self._pending is not None:
                    self._pending["stale"] = True
                self._backoff_until = None
                self._backoff_s = BACKOFF_MIN_S
                self._failures = 0
                self._not_before = max(self._not_before or 0.0,
                                       self._clock() + SETTINGS_SETTLE_S)
                if self._want_pct is not None:
                    self._want = pct_to_step(self._want_pct, s) if s.steps else None
                    self._forced = True
            if (s.press_ms, s.gap_ms) != (old.press_ms, old.gap_ms):
                self._timing_sent = False

    def set_active(self, active: bool) -> None:
        """brightness.py selected (True) or left (False) this backend.
        Leaving with a known-or-unknown level schedules the full-backlight
        restore (one ``OSD UP <steps+2>``)."""
        with self._lock:
            if active == self._active:
                return
            self._active = active
            if active:
                self._release = 0
                self._not_before = self._clock() + SETTLE_S
            else:
                self._want = None
                self._want_pct = None
                self._settling = False
                if not self._no_osd:
                    self._release = max(self._release, max(0, self._s.steps))
                self._pending = None if self._pending and \
                    self._pending["kind"] == "timing" else self._pending

    def set_target(self, pct: Any, force: bool = False) -> bool:
        """Brightness % for the panel. Automatic targets closer than
        ``osd_hysteresis_pp`` to the last accepted one are ignored; a
        manual value (``force``) always counts. True = accepted."""
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not math.isfinite(pct):
            return False
        pct = max(0.0, min(100.0, float(pct)))
        with self._lock:
            if not self._active or self._s.steps <= 0:
                return False
            if not force and self._want_pct is not None \
                    and abs(pct - self._want_pct) < self._s.hysteresis_pp:
                return False
            self._want_pct = pct
            self._want = pct_to_step(pct, self._s)
            self._forced = self._forced or force
            return True

    def request_home(self) -> None:
        """"Kalibruj (zeruj)": forget the counted level, re-home on the next
        step (also clears a failure backoff)."""
        with self._lock:
            self._level = None
            self._settling = False
            self._pending = None
            self._backoff_until = None
            self._backoff_s = BACKOFF_MIN_S
            self._failures = 0
            self._forced = True

    def on_speed(self, kmh: Any) -> None:
        """``obd.speed`` / ``gps.speed`` (km/h): the periodic re-home runs
        only while the car stands (a full-range sweep while driving would
        black out or glare the navigation for seconds)."""
        if isinstance(kmh, bool) or not isinstance(kmh, (int, float)) or not math.isfinite(kmh):
            return
        with self._lock:
            if 0.0 <= kmh < STATIONARY_KMH:
                self._still_at = self._clock()
            elif kmh >= STATIONARY_KMH:
                self._moving_at = self._clock()

    def _stationary_locked(self, now: float) -> bool:
        """Standing: a fresh "below 3 km/h" sample and no "moving" one from
        any source (OBD and GPS may both report) within SPEED_FRESH_S."""
        if self._still_at is None or now - self._still_at > SPEED_FRESH_S:
            return False
        return self._moving_at is None or now - self._moving_at > SPEED_FRESH_S

    def overlay_needed(self) -> bool:
        """True while the panel may be brighter than the target and the
        css overlay should dim instead: level unknown (offline, error,
        no_osd, calibration on the board, not homed yet), a home/release
        sweep, or the move straight after a home."""
        with self._lock:
            if self._s.steps <= 0 or not self._connected or self._busy or self._no_osd:
                return True
            p = self._pending
            if self._level is None or self._settling:
                return True
            return p is not None and p["kind"] in ("home", "release")

    def on_link(self, connected: bool) -> None:
        """``promicro.connected``. Lost: the board released the keys by
        itself; whatever it did last is not known → re-home on return."""
        with self._lock:
            connected = bool(connected)
            if connected == self._connected:
                return
            self._connected = connected
            self._not_before = self._clock() + SETTLE_S if connected else None
            self._level = None
            self._settling = False
            self._pending = None
            self._timing_sent = False
            self._no_osd = False
            self._can_hold = False
            self._swapped = False
            self._last_key_at = None
            self._backoff_until = None
            self._backoff_s = BACKOFF_MIN_S
            self._forced = True

    def on_features(self, features: Any) -> None:
        """``promicro.features`` (list of str): may ``OSD HOLD`` be sent?"""
        if isinstance(features, (list, tuple)):
            with self._lock:
                self._can_hold = HOLD_FEATURE in features
                self._swapped = SWAP_FEATURE in features

    def on_busy(self, busy: bool) -> None:
        """``promicro.busy`` (ladder calibration on the board: it released
        the OSD outputs and answers nothing until CAL:END)."""
        with self._lock:
            busy = bool(busy)
            if busy == self._busy:
                return
            self._busy = busy
            self._pending = None
            self._level = None
            self._settling = False
            self._forced = True

    def on_status(self, value: Any) -> None:
        """``promicro.osd`` {state, key, n} (validated by the listener)."""
        if not isinstance(value, dict):
            return
        state, key, n = value.get("state"), value.get("key"), value.get("n")
        if not isinstance(n, int) or isinstance(n, bool):
            n = 0
        with self._lock:
            now = self._clock()
            p = self._pending
            if state == "ack":
                if p is not None and not p["acked"] and key == p["key"]:
                    p["acked"] = True
                    if p["kind"] == "timing":
                        self._timing_sent = True
                        self._pending = None
                return
            if state == "idle":
                if p is None or p["kind"] == "timing":
                    return
                if p["acked"]:
                    self._pending = None
                    self._last_key_at = now
                    if p["kind"] == "wake":
                        # Only opened the menu: no level change, no move.
                        if p["stale"]:
                            self._level = None
                        return
                    self._last_move_at = now
                    self._failures = 0
                    self._backoff_s = BACKOFF_MIN_S
                    if p.get("stale"):
                        # Started before a new step count / key: it only
                        # freed the board's queue, the level is not known.
                        self._level = None
                        return
                    if p["left"] > 0:
                        # One part of a long home / release: the rest is
                        # sent on the next step, the level stays unknown.
                        p["next"] = True
                        self._pending = p
                        return
                    self._level = p["result"]
                    if p["hold"]:
                        self._last_home_at = now     # stands at the end: as good as a home
                    if p["kind"] == "home":
                        self._last_home_at = now
                        self._settling = True
                    elif p["kind"] == "move":
                        self._settling = False
                    if p["kind"] == "release":
                        self._release = 0
                elif p["queried"]:
                    # Our command never got an ACK and the queue is idle:
                    # it was lost on the way — nothing is certain any more.
                    self._fail_locked(now)
                return
            if state == "busy":
                if p is not None and p["acked"] and p["queried"]:
                    # Our command, still pressing (slow loop / longer
                    # timing): wait for the rest, then ask again.
                    p["deadline"] = now + max(1, n) * step_time_s(self._s) + DEADLINE_MARGIN_S
                    p["queried"] = False
                elif p is not None and not p["acked"]:
                    # Refused: the board was busy with a queue we did not start.
                    self._fail_locked(now)
                return
            if state == "stop":
                self._pending = None
                self._level = None
                self._settling = False
                return
            if state == "err":
                if key == "OFF":
                    # Firmware built without FEATURE_OSD: nothing to do until
                    # the board is re-flashed (reconnect clears this).
                    self._no_osd = True
                    self._pending = None
                    self._level = None
                    self._settling = False
                elif p is not None:
                    self._fail_locked(now)

    # ── worker side ───────────────────────────────────────────────────────

    def has_work(self) -> bool:
        with self._lock:
            if not self._connected or self._busy or self._no_osd:
                return False
            if self._pending or (self._release and not self._active):
                return True
            return self._s.steps > 0 and self._active and self._want is not None

    def step(self, now: Optional[float] = None) -> Optional[float]:
        """At most one command. Returns 0 after sending (more may follow),
        the seconds until something is due, or None when idle."""
        now = self._clock() if now is None else now
        with self._lock:
            cmd, wait = self._next_locked(now)
        if cmd is None:
            return wait
        ok = False
        try:
            ok = bool(self._send(cmd))
        except Exception:
            ok = False
        if not ok:
            # Not written (port closed, board busy, host rate limit). A
            # failed ``OSD?`` needs nothing here: its deadline passes and
            # the command counts as failed then.
            with self._lock:
                p = self._pending
                if p is not None and p["cmd"] == cmd:
                    self._fail_locked(self._clock())
        return 0.0

    def _next_locked(self, now: float) -> tuple[Optional[str], Optional[float]]:
        s = self._s
        if not self._connected or self._busy or self._no_osd:
            return None, None
        p = self._pending
        if p is not None and p["next"]:
            if not p["stale"] and (p["kind"] == "release") != self._active:
                wake = self._wake_locked(now, exact=False)
                if wake is not None:
                    # Menu gone between two parts (a stalled worker): start over.
                    self._level = None
                    return wake
                return self._sweep_locked(p["kind"], p["up"], p["left"], p["result"], now), None
            # New settings / backend left or chosen in between: start over.
            self._pending = p = None
            self._level = None
        if p is not None:
            if now < p["deadline"]:
                return None, p["deadline"] - now
            if p["kind"] == "timing":
                # No ACK for OSD T (older firmware?): carry on with the
                # firmware's own timing.
                self._pending = None
                self._timing_sent = True
                return None, 0.0
            if not p["queried"] and p["queries"] < QUERY_ROUNDS_MAX:
                # Deadline passed: ask. OSD:IDLE (after our ACK) = done;
                # OSD:BUSY n (after our ACK) = still pressing, the deadline
                # is extended; no answer by QUERY_WAIT_S = failed.
                p["queried"] = True
                p["queries"] += 1
                p["deadline"] = now + QUERY_WAIT_S
                return "OSD?", None
            self._fail_locked(now)
            return None, 0.0
        if s.steps <= 0 and not (self._release and not self._active):
            return None, None
        if self._not_before is not None and now < self._not_before:
            return None, self._not_before - now
        self._not_before = None
        if self._backoff_until is not None and now < self._backoff_until:
            return None, self._backoff_until - now
        self._backoff_until = None
        if not self._timing_sent and (s.press_ms or s.gap_ms):
            press = s.press_ms or PRESS_MS_DEFAULT
            gap = s.gap_ms or GAP_MS_DEFAULT
            cmd = f"OSD T {press} {gap}"
            self._pending = self._pend(cmd, "timing", "T", None, now + TIMING_WAIT_S)
            return cmd, None
        if not self._timing_sent:
            self._timing_sent = True
        if self._release and not self._active:
            wake = self._wake_locked(now, exact=False)
            if wake is not None:
                return wake
            return self._sweep_locked("release", True, self._release + 2,
                                      s.steps if s.steps > 0 else None, now), None
        if not self._active or self._want is None or s.steps <= 0:
            return None, None
        want = max(s.min_step, min(s.steps, self._want))
        rehome_wait = None
        if s.rehome_s > 0 and self._last_home_at is not None \
                and now - self._last_home_at >= s.rehome_s:
            # Due — but only standing still or with a manual change (a
            # sweep while driving blacks out / glares the navigation).
            if self._stationary_locked(now) or self._forced:
                self._level = None
            else:
                rehome_wait = REHOME_POLL_S
        if self._level is None:
            up = s.home == "up" or (s.home == "auto" and want * 2 >= s.steps)
            wake = self._wake_locked(now, exact=False)
            if wake is not None:
                return wake
            self._forced = True         # straight on to the target afterwards
            return self._sweep_locked("home", up, s.steps + 2, s.steps if up else 0, now), None
        if want == self._level:
            self._forced = False
            self._settling = False
            if rehome_wait is not None:
                return None, rehome_wait
            if s.rehome_s > 0 and self._last_home_at is not None:
                return None, max(1.0, s.rehome_s - (now - self._last_home_at))
            return None, None
        if not self._forced and self._last_move_at is not None:
            left = s.min_interval_s - (now - self._last_move_at)
            if left > 0:
                return None, left
        wake = self._wake_locked(now, exact=True)
        if wake is not None:
            return wake
        delta = want - self._level
        over = s.steps - want
        if delta > 0 and self._can_hold and s.hold_full_s > 0 \
                and over <= s.steps * HOLD_OVERSHOOT_MAX \
                and hold_ms(s) / 1000.0 + over * step_time_s(s) < delta * step_time_s(s):
            # A long way up, ending near the top: hold to the top end, then
            # the few presses back.
            self._forced = over > 0
            return self._sweep_locked("move", True, delta, s.steps, now), None
        n = min(MAX_PRESSES, abs(delta))
        cmd = self._press_cmd(delta > 0, n)
        result = self._level + (n if delta > 0 else -n)
        self._pending = self._pend(cmd, "move", cmd.split()[1], result,
                                   now + n * step_time_s(s) + DEADLINE_MARGIN_S)
        self._forced = n < abs(delta)      # the rest follows without min_interval_s
        return cmd, None

    def _wake_locked(self, now: float,
                     exact: bool) -> Optional[tuple[Optional[str], Optional[float]]]:
        """What has to happen before the keys change the brightness: the
        ``(command, wait)`` that opens the panel's menu, or None when it is
        open (or the panel needs none). ``exact``: the level is counted, so
        do not press while the menu may be open or closed — wait it out."""
        s = self._s
        if s.menu_s <= 0:
            return None
        if self._last_key_at is not None:
            age = now - self._last_key_at
            if age < s.menu_s - MENU_MARGIN_S:
                return None
            closed_in = s.menu_s + MENU_MARGIN_S - age
            if exact and closed_in > 0:
                return None, closed_in
        # Always the physical Right/Down key, whichever one brightens.
        key = "DN" if self._swapped else "UP"
        cmd = f"OSD {key} 1"
        self._pending = self._pend(cmd, "wake", key, None,
                                   now + step_time_s(s) + DEADLINE_MARGIN_S)
        return cmd, None

    def _sweep_locked(self, kind: str, up: bool, n: int, result: Optional[int],
                      now: float) -> str:
        """Command for a run to one end of the range (``up`` = brighter):
        one ``OSD HOLD`` when it can be used, else ``n`` presses — at most
        MAX_PRESSES now, the rest (``left``) after the next IDLE."""
        s = self._s
        ms = hold_ms(s) if self._can_hold else 0
        if ms:
            words = self._press_cmd(up, 1).split()
            cmd = f"OSD HOLD {words[1]} {ms}"
            self._pending = self._pend(cmd, kind, "H" + words[1], result,
                                       now + ms / 1000.0 + DEADLINE_MARGIN_S)
            self._pending["hold"] = True
            return cmd
        part = min(MAX_PRESSES, n)
        cmd = self._press_cmd(up, part)
        self._pending = self._pend(cmd, kind, cmd.split()[1], result,
                                   now + part * step_time_s(s) + DEADLINE_MARGIN_S)
        self._pending.update(up=up, left=n - part)
        return cmd

    def _press_cmd(self, brighter: bool, n: int) -> str:
        """``OSD UP``/``OSD DN`` for brighter/darker. The firmware's UP is
        its D15 output = the panel's Right/Down key; ``osd_brighter_key:
        left`` swaps them here (use this OR the firmware's OSD_SWAP_KEYS,
        never both)."""
        up = brighter if self._s.brighter_key == "right" else not brighter
        return f"OSD {'UP' if up else 'DN'} {max(1, min(MAX_PRESSES, int(n)))}"

    @staticmethod
    def _pend(cmd: str, kind: str, key: str, result: Optional[int], deadline: float) -> dict:
        return {"cmd": cmd, "kind": kind, "key": key, "result": result, "deadline": deadline,
                "acked": False, "queried": False, "queries": 0, "stale": False,
                "up": False, "left": 0, "next": False, "hold": False}

    def _fail_locked(self, now: float) -> None:
        self._pending = None
        self._last_key_at = None
        self._level = None
        self._settling = False
        self._failures += 1
        self._backoff_until = now + self._backoff_s
        self._backoff_s = min(BACKOFF_MAX_S, self._backoff_s * 2)
        self._forced = True

    # ── state for the Settings row ────────────────────────────────────────

    def snapshot(self) -> dict:
        """``{state, level, steps, target}`` — state in :data:`STATES`."""
        with self._lock:
            s = self._s
            if s.steps <= 0 and not self._release:
                state = "uncalibrated"
            elif not self._active and not self._release:
                state = "off"
            elif self._no_osd:
                state = "no_osd"
            elif not self._connected:
                state = "offline"
            elif self._busy:
                state = "busy"
            elif self._pending is not None and (
                    self._pending["kind"] in ("home", "release")
                    or (self._pending["kind"] == "wake" and self._level is None)):
                state = "homing"
            elif self._pending is not None:
                state = "moving"
            elif self._backoff_until is not None and self._failures:
                state = "error"
            elif self._level is None:
                state = "unknown"
            else:
                state = "ready"
            return {"state": state, "level": self._level, "steps": s.steps,
                    "target": self._want}
