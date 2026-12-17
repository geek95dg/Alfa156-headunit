"""Knob focus: let the panel knob move one audio slider instead of the volume.

The knob on the Pro Micro panel sends HID consumer VOLUME_UP/DOWN — the same
codes as the steering-wheel pod — and every detent reaches BCM twice:

    (1) evdev:  ArduinoHidListener → input.raw_keycode 115/114
    (2) kiosk:  Chromium sees the same key → /ws/input keydown → web_viewer
                → input.raw_keyname "+"/"-"

Both paths meet in :meth:`ActionDispatcher.dispatch_keycode`, so the gate
lives there, not in the kiosk (which cannot suppress path 1) and not in
VolumeController (which cannot tell the sources apart).

While a *lease* is held — the kiosk tapped a slider on the Audio screen and
sent ``{"type": "knob_focus", "target": "bass"}`` over /ws/input — a
VOL+/VOL- becomes a *knob step* instead of ``input.volume_up/down``. Steps
are counted in a cumulative counter (``seq`` names the lease, ``steps`` is
the running sum) that the dashboard payload carries every frame; the kiosk
applies the difference to its slider and commits the value itself (debounced
POST /api/audio/eq). A counter, not an edge-triggered flag: the payload goes
out at ~15 FPS and two detents in one frame must not merge into one.

Safety — the volume knob must never stay captured:

* the lease expires on its own after ``ttl_s`` (5 s) without a step, so a
  kiosk that reloads or crashes cannot leave the knob dead while driving;
* it is released at once (and refused) during a phone call
  (``bt.call_state`` busy), a crash SMS countdown / send
  (``crash.sms_state`` armed / pending / sending), a live 112 call
  (``crash.call112_state``) and on ``power.shutting_down``;
* web_viewer releases it when the kiosk's /ws/input socket closes.

De-duplication of the two copies of one detent: while the Arduino HID
device is present (``prefer_evdev()``) only the evdev copy counts and the
browser copy is swallowed (still not a volume change). Without it (x86 dev,
HID missing) the browser copy counts. On top of that a step in the same
direction from the OTHER source within ``dedup_s`` of the last counted step
is treated as its echo. 150 ms by default: the browser copy travels
X → Chromium → /ws/input → bus and can easily lag the evdev copy by more
than 70 ms on a busy kiosk. The window only compares DIFFERENT sources, so
fast detents from one source (the panel's ladder confirms a detent after
SWC_CONFIRM_MS = 60 ms in the firmware; the real detent interval has not
been measured yet) all still count.

Keys from non-loopback /ws/input clients (a phone on the AP) never reach
this class: the dispatcher passes their source "remote" straight through
as plain volume keys.

Plain volume keys (no lease) have the same two copies, and both used to
change the volume — one detent moved it by TWO steps (10 % with the
default 5 % step, i.e. only 10 detents from silence to full).
:meth:`KnobFocus.volume_key` drops the echo: a key in the same direction
from the OTHER source within ``dedup_s`` of the last counted one, and,
while the Arduino HID is listening, a browser copy within
VOLUME_ECHO_MAX_S of an evdev key (the browser copy may lag well behind on
a busy kiosk; a fast spin is a stream of evdev keys, so the last browser
copy is still near one). A lone browser key (a keyboard on the bench) still
counts — unlike under a lease, the browser copy is not dropped blindly,
because a lost volume key is worse than a lost slider step.

Note: the wheel's VOL buttons send the same codes, so while a slider holds
the lease they move the slider too (for at most ``ttl_s`` after the last
step). Volume works again as soon as the lease ends.
"""

import threading
import time
from typing import Any, Callable, Hashable, Optional

from src.audio.dsp import SPEAKERS, VOLUME_ADJUST_SOURCES
from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.input.input_bridge import BUSY_CALL_STATES, LIVE_112_STATES

log = get_logger("input.knob_focus")

#: Sliders the knob may drive (the Audio screen). A whitelist: the target
#: comes from a /ws/input message and goes back out in the payload.
#: Continuous controls only — the JVC-style ones (src/audio/dsp.py): EASY
#: EQ mid, the DTA distance / gain of each speaker (of the selected
#: listening position) and the volume adjust of each source. Discrete
#: selectors (loudness, bass boost, HPF, positions…) are not knob targets.
#: Speakers and sources come from src/audio/dsp.py so the lists cannot
#: drift (the JS regexes in knob_focus.js / websocket.js must match them).
#: The startup volume and its cap ("Głośność" tab) are continuous sliders
#: too; the knob only moves the SAVED number there, never the live volume.
#: "preamp_reserve" is the output mode profile's fixed EQ reserve (whole dB, same tab).
TARGETS: tuple[str, ...] = ("bass", "treble", "fader", "balance") + tuple(
    f"eq{i}" for i in range(10)) + ("rear_width", "rear_delay", "mid") + tuple(
    f"dta_dist_{sp}" for sp in SPEAKERS) + tuple(
    f"dta_gain_{sp}" for sp in SPEAKERS) + tuple(
    f"vol_adj_{src}" for src in VOLUME_ADJUST_SOURCES) + (
    "startup_volume", "startup_volume_max", "preamp_reserve")
#: Idle time after which the lease ends by itself (seconds).
DEFAULT_TTL_S = 5.0
#: Cross-source echo window (seconds), see the module docstring.
DEFAULT_DEDUP_S = 0.15
#: Bounds for the config values (swc.knob_focus_ttl_s / swc.knob_dedup_ms).
TTL_RANGE_S = (1.0, 30.0)
DEDUP_RANGE_S = (0.0, 0.3)
#: Echo window of a browser volume key while the Arduino HID is listening
#: (seconds), see the module docstring.
VOLUME_ECHO_MAX_S = 0.5
#: crash.sms_state states during which the knob must stay the volume knob.
SMS_BUSY_STATES = ("armed", "pending", "sending")
#: Step sources (ActionDispatcher): the evdev listeners and the kiosk.
SOURCES = ("evdev", "browser")
#: Bus topic with the lease state (for diagnostics / other listeners).
TOPIC_STATE = "input.knob_state"


def _bounded(value: Any, lo: float, hi: float, default: float) -> float:
    """A finite number within [lo, hi], else ``default``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    v = float(value)
    if v != v:  # NaN
        return default
    return min(hi, max(lo, v))


def ttl_from_config(config: Any) -> float:
    """``swc.knob_focus_ttl_s`` (seconds), bounded; default 5 s."""
    get = getattr(config, "get", None)
    raw = get("swc.knob_focus_ttl_s", DEFAULT_TTL_S) if callable(get) else None
    return _bounded(raw, *TTL_RANGE_S, DEFAULT_TTL_S)


def dedup_from_config(config: Any) -> float:
    """``swc.knob_dedup_ms`` converted to seconds, bounded; default 150 ms."""
    get = getattr(config, "get", None)
    raw = get("swc.knob_dedup_ms", DEFAULT_DEDUP_S * 1000) if callable(get) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return DEFAULT_DEDUP_S
    return _bounded(raw / 1000.0, *DEDUP_RANGE_S, DEFAULT_DEDUP_S)


def valid_target(target: Any) -> bool:
    """Is ``target`` one of :data:`TARGETS` (exact string match)?"""
    return isinstance(target, str) and target in TARGETS


class KnobFocus:
    """The knob lease: which slider (if any) the VOL keys drive right now.

    Thread-safe: steps arrive on the bus dispatcher, set/release on the
    /ws/input threads, state() on the broadcast loop.
    """

    def __init__(self, event_bus: Optional[EventBus],
                 clock: Callable[[], float] = time.monotonic,
                 ttl_s: float = DEFAULT_TTL_S,
                 dedup_s: float = DEFAULT_DEDUP_S,
                 prefer_evdev: Optional[Callable[[], bool]] = None):
        self._bus = event_bus
        self._clock = clock
        self._ttl = _bounded(ttl_s, *TTL_RANGE_S, DEFAULT_TTL_S)
        self._dedup = _bounded(dedup_s, *DEDUP_RANGE_S, DEFAULT_DEDUP_S)
        self._prefer_evdev = prefer_evdev or (lambda: False)
        self._lock = threading.RLock()
        self._target: Optional[str] = None
        self._owner: Optional[Hashable] = None
        self._seq = 0
        self._steps = 0
        self._last_activity = 0.0
        # (direction, source, time) of the last counted step — echo filter.
        self._last_step: Optional[tuple[int, str, float]] = None
        # The same for plain volume keys (no lease), see volume_key().
        self._last_volume_key: Optional[tuple[int, str, float]] = None
        if event_bus is not None:
            event_bus.subscribe("bt.call_state", self._on_call_state)
            event_bus.subscribe("crash.sms_state", self._on_sms_state)
            event_bus.subscribe("crash.call112_state", self._on_call112_state)
            event_bus.subscribe("power.shutting_down", self._on_shutdown)

    # ── properties ────────────────────────────────────────────────────

    @property
    def ttl_s(self) -> float:
        return self._ttl

    @property
    def dedup_s(self) -> float:
        return self._dedup

    # ── lease ─────────────────────────────────────────────────────────

    def set(self, target: Any, owner: Optional[Hashable] = None) -> bool:
        """Start (or renew) the lease for ``target``. False if refused.

        A new target starts a new lease (``seq`` + 1, ``steps`` = 0); the
        same target only renews the idle timer, so a kiosk that re-sends its
        focus keeps its counter.
        """
        if not valid_target(target):
            return False
        reason = self.blocked_reason()
        if reason:
            log.info("Knob focus refused: %s", reason)
            self.release(reason)
            return False
        with self._lock:
            now = self._clock()
            if self._target != target or not self._alive(now):
                self._seq += 1
                self._steps = 0
                self._last_step = None
                log.info("Knob focus: %s", target)
            self._target = target
            self._owner = owner
            self._last_activity = now
            state = self._state_locked()
        self._publish(state)
        return True

    def release(self, reason: str = "", owner: Optional[Hashable] = None) -> bool:
        """End the lease. With ``owner``, only if that client holds it.

        Returns True if a lease was ended.
        """
        with self._lock:
            if self._target is None:
                return False
            if owner is not None and owner != self._owner:
                return False
            log.info("Knob focus released (%s)", reason or "request")
            self._target = None
            self._owner = None
            self._last_step = None
            state = self._state_locked()
        self._publish(state)
        return True

    def active(self) -> bool:
        """Is a lease held right now? Ends an expired / blocked one."""
        with self._lock:
            if self._target is None:
                return False
            expired = not self._alive(self._clock())
        if expired:
            self.release("idle timeout")
            return False
        reason = self.blocked_reason()
        if reason:
            self.release(reason)
            return False
        return True

    def step(self, delta: int, source: str = "evdev") -> bool:
        """Count one knob detent. True if it was counted.

        Call only while :meth:`active` (the dispatcher does); a False return
        means the step was swallowed as a duplicate — the caller must still
        not turn it into a volume change.
        """
        if delta not in (1, -1) or source not in SOURCES:
            return False
        if not self.active():
            return False
        with self._lock:
            now = self._clock()
            if source == "browser" and self._prefer_evdev_safe():
                return False
            last = self._last_step
            if (last is not None and last[0] == delta and last[1] != source
                    and 0.0 <= now - last[2] < self._dedup):
                return False
            self._steps += delta
            self._last_step = (delta, source, now)
            self._last_activity = now
            state = self._state_locked()
        self._publish(state)
        return True

    def volume_key(self, delta: int, source: str = "evdev") -> bool:
        """Should this plain VOL+/VOL- (no lease) change the volume?

        False = it is the second copy of a key already counted (see the
        module docstring). Anything this filter does not know (another
        source, another delta) counts.
        """
        if delta not in (1, -1) or source not in SOURCES:
            return True
        with self._lock:
            now = self._clock()
            window = self._dedup
            if source == "browser" and self._prefer_evdev_safe():
                window = max(window, VOLUME_ECHO_MAX_S)
            last = self._last_volume_key
            if (last is not None and last[0] == delta and last[1] != source
                    and 0.0 <= now - last[2] < window):
                return False
            self._last_volume_key = (delta, source, now)
            return True

    def state(self) -> dict:
        """``{"target": str|None, "seq": int, "steps": int}`` for the payload.

        ``target`` is None once the lease expired (checked here, so expiry
        shows up in the next frame without a timer thread).
        """
        self.active()
        with self._lock:
            return self._state_locked()

    def blocked_reason(self) -> str:
        """Why the knob must stay the volume knob now ('' = it may not)."""
        call = self._last("bt.call_state")
        state = call.get("state") if isinstance(call, dict) else call
        if isinstance(state, str) and state.lower() in BUSY_CALL_STATES:
            return "phone call"
        sms = self._last("crash.sms_state")
        if isinstance(sms, dict) and sms.get("state") in SMS_BUSY_STATES:
            return "crash SMS"
        c112 = self._last("crash.call112_state")
        if isinstance(c112, dict) and c112.get("state") in LIVE_112_STATES:
            return "112 call"
        if self._last("power.shutting_down") is True:
            return "shutting down"
        return ""

    # ── internals ─────────────────────────────────────────────────────

    def _alive(self, now: float) -> bool:
        return 0.0 <= now - self._last_activity < self._ttl

    def _state_locked(self) -> dict:
        return {"target": self._target, "seq": self._seq, "steps": self._steps}

    def _prefer_evdev_safe(self) -> bool:
        try:
            return bool(self._prefer_evdev())
        except Exception:
            return False

    def _last(self, topic: str) -> Any:
        if self._bus is None:
            return None
        try:
            last = self._bus.get_last(topic)
        except Exception:
            return None
        return last[0] if isinstance(last, tuple) and last else None

    def _publish(self, state: dict) -> None:
        if self._bus is None:
            return
        try:
            self._bus.publish(TOPIC_STATE, dict(state))
        except Exception:
            log.debug("Publishing %s failed", TOPIC_STATE, exc_info=True)

    # Release triggers (bus callbacks). Each only releases; whether a NEW
    # lease may start is decided by blocked_reason() at set() time.
    def _on_call_state(self, topic: str, value: Any, timestamp: float) -> None:
        state = value.get("state") if isinstance(value, dict) else value
        if isinstance(state, str) and state.lower() in BUSY_CALL_STATES:
            self.release("phone call")

    def _on_sms_state(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, dict) and value.get("state") in SMS_BUSY_STATES:
            self.release("crash SMS")

    def _on_call112_state(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, dict) and value.get("state") in LIVE_112_STATES:
            self.release("112 call")

    def _on_shutdown(self, topic: str, value: Any, timestamp: float) -> None:
        if value is True:
            self.release("shutting down")
