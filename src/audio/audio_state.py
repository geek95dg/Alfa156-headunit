"""Audio settings that survive a restart, and the pure maths behind them.

Three things live here because they are small, pure and shared by
pipewire_ctrl.py, volume.py and the web API:

* :func:`fader_balance_gains` — the fader/balance gain law for the four
  output channels (FL FR RL RR) of the EQ filter-chain graph;
* :func:`compute_startup_volume` — which volume the head unit starts at
  (``audio.startup_volume`` / ``audio.startup_volume_mode`` /
  ``audio.startup_volume_max``, backward compatible with
  ``audio.master_volume``);
* :class:`AudioStateSaver` — debounced persistence of the user's audio
  settings into the local config overlay (``config/local.yaml``).

Why debounced: the car has NO buffered power right now, so every engine-off
is a hard power cut. ``BCMConfig.save`` is atomic (temp file + rename, the
previous good file kept as ``.bak``), so a cut mid-save never leaves a broken
file — but a knob turned through 20 steps must not mean 20 flash writes, and
an event-bus callback must never block on disk I/O. Changes are therefore
written to the in-memory config at once and saved from a timer thread a few
seconds after the last change (bounded by ``max_wait_s`` so a knob turned
for a long time still gets saved), and flushed on ``power.shutting_down``.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Optional

from src.core.logger import get_logger

log = get_logger("audio.state")

# ── Ranges (shared with the web API validation) ─────────────────────────────

FADER_MIN, FADER_MAX = -10, 10
BALANCE_MIN, BALANCE_MAX = -10, 10
TONE_MIN, TONE_MAX = -12, 12          # bass / treble / EQ band gain, dB
EQ_BANDS = 10
VOLUME_MIN, VOLUME_MAX = 0, 100

STARTUP_MODES = ("default", "last")
#: Used when neither ``audio.startup_volume`` nor ``audio.master_volume`` is set.
DEFAULT_STARTUP_VOLUME = 25
#: Safety cap for ``startup_volume_mode: last`` when the key is missing —
#: restoring "full blast" from yesterday at engine start is a hearing risk.
DEFAULT_STARTUP_VOLUME_MAX = 45

#: Fader/balance attenuation at the far end of the scale (±10). -40 dB is
#: practically silent on a car amplifier but, unlike a hard 0, keeps the
#: taper smooth; position ±10 maps to exactly 0.0 (fully off) below.
FADER_MAX_ATTEN_DB = -40.0

#: Keys this module persists (all under ``audio.``).
PERSISTED_KEYS = ("eq_preset", "eq_custom_gains", "bass", "treble",
                  "fader", "balance", "last_volume")

SAVE_DELAY_S = 3.0
SAVE_MAX_WAIT_S = 10.0


# ── Validation helpers ──────────────────────────────────────────────────────

def clamp_int(value: Any, lo: int, hi: int, default: Optional[int] = None) -> Optional[int]:
    """``value`` as an int clamped to [lo, hi]; ``default`` for garbage.

    bool is NOT a number here (``True`` would otherwise become 1), strings are
    not parsed (the web API converts explicitly), floats must be finite and
    are rounded.
    """
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return max(lo, min(hi, value))
    if isinstance(value, float) and math.isfinite(value):
        return max(lo, min(hi, int(round(value))))
    return default


def clamp_float(value: Any, lo: float, hi: float, default: float) -> float:
    """``value`` as a finite float clamped to [lo, hi]; ``default`` otherwise."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    if not math.isfinite(value):
        return default
    return max(lo, min(hi, value))


def validate_custom_gains(value: Any) -> Optional[list[int]]:
    """Exactly ``EQ_BANDS`` integer gains in [TONE_MIN, TONE_MAX], or None.

    Shorter lists are padded with 0, longer ones truncated; any non-numeric
    entry rejects the whole list (a hand-edited local.yaml with garbage must
    not half-apply).
    """
    if not isinstance(value, (list, tuple)) or len(value) > 64:
        return None
    out: list[int] = []
    for g in list(value)[:EQ_BANDS]:
        v = clamp_int(g, TONE_MIN, TONE_MAX)
        if v is None:
            return None
        out.append(v)
    while len(out) < EQ_BANDS:
        out.append(0)
    return out


# ── Fader / balance gain law ────────────────────────────────────────────────

def _side_gain(pos: int, taper_db: bool) -> float:
    """Gain of the side being turned DOWN at ``pos`` steps (1..10) away."""
    if pos <= 0:
        return 1.0
    if pos >= 10:
        return 0.0
    if not taper_db:
        return 1.0 - pos / 10.0
    # Equal dB steps: 10 positions from 0 dB to FADER_MAX_ATTEN_DB.
    return 10.0 ** (FADER_MAX_ATTEN_DB * (pos / 10.0) / 20.0)


def fader_balance_gains(fader: Any, balance: Any, *, taper_db: bool = True) -> dict[str, float]:
    """Linear gains (0..1) of the four outputs for a fader/balance position.

    * ``fader``: -10 (rear only) .. 0 (even) .. +10 (front only)
    * ``balance``: -10 (left only) .. 0 (centre) .. +10 (right only)

    Attenuation-only ("constant max") law: the side the knob moves towards
    stays at 1.0 and only the opposite side is turned down, so no channel is
    ever boosted and the amplifier cannot clip because of fader/balance.
    The channel gain is the product of its front/rear and left/right gains.

    ``taper_db`` (default) turns the opposite side down in equal dB steps
    (0 → -40 dB, then fully off at ±10), which sounds even to the ear; with
    ``taper_db=False`` the steps are linear in amplitude (most of the audible
    change then happens in the last two or three steps).

    Garbage in (None, bool, NaN, strings) counts as 0; out-of-range values
    are clamped to ±10.
    """
    f = clamp_int(fader, FADER_MIN, FADER_MAX, 0)
    b = clamp_int(balance, BALANCE_MIN, BALANCE_MAX, 0)
    front = _side_gain(-f, taper_db)     # fader < 0 turns the FRONT down
    rear = _side_gain(f, taper_db)       # fader > 0 turns the REAR down
    left = _side_gain(b, taper_db)       # balance > 0 turns the LEFT down
    right = _side_gain(-b, taper_db)     # balance < 0 turns the RIGHT down
    return {
        "fl": front * left,
        "fr": front * right,
        "rl": rear * left,
        "rr": rear * right,
    }


# ── Startup volume ──────────────────────────────────────────────────────────

def compute_startup_volume(config: Any) -> int:
    """The volume to start at, from the config.

    * ``audio.startup_volume_mode: default`` (or anything unknown) →
      ``audio.startup_volume`` (editable in the UI);
    * ``audio.startup_volume_mode: last`` → ``audio.last_volume`` (saved by
      :class:`AudioStateSaver`), capped at ``audio.startup_volume_max``;
      without a saved last volume the default is used.

    Backward compatible: a config without ``audio.startup_volume`` falls
    back to the old ``audio.master_volume``, then to DEFAULT_STARTUP_VOLUME.
    """
    default = clamp_int(config.get("audio.startup_volume"), VOLUME_MIN, VOLUME_MAX)
    if default is None:
        default = clamp_int(config.get("audio.master_volume"), VOLUME_MIN, VOLUME_MAX)
    if default is None:
        default = DEFAULT_STARTUP_VOLUME
    mode = config.get("audio.startup_volume_mode", "default")
    if isinstance(mode, str) and mode.strip().lower() == "last":
        last = clamp_int(config.get("audio.last_volume"), VOLUME_MIN, VOLUME_MAX)
        if last is not None:
            cap = clamp_int(config.get("audio.startup_volume_max"), VOLUME_MIN,
                            VOLUME_MAX, DEFAULT_STARTUP_VOLUME_MAX)
            return min(last, cap)
    return default


# ── Debounced saver ─────────────────────────────────────────────────────────

class AudioStateSaver:
    """Write ``audio.<key>`` into the config now, save it to disk later.

    ``update()`` is cheap and non-blocking (an in-memory ``config.set`` and a
    timer (re)start), so it may be called from event-bus callbacks and Flask
    handlers. The disk write (``config.save()``) happens on a timer thread
    ``delay_s`` after the last change, but never later than ``max_wait_s``
    after the first unsaved one. ``flush()`` saves synchronously (shutdown).

    ``timer_factory`` and ``clock`` are seams for the tests (a fake timer
    that is fired by hand, a fake monotonic clock).

    A config without ``set``/``save`` (test doubles, a config with no local
    overlay) simply makes this a no-op — persistence is a convenience, never
    a reason for the audio module to fail.
    """

    def __init__(self, config: Any, *, delay_s: float = SAVE_DELAY_S,
                 max_wait_s: float = SAVE_MAX_WAIT_S,
                 timer_factory: Callable[..., Any] = threading.Timer,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._delay = max(0.0, float(delay_s))
        self._max_wait = max(self._delay, float(max_wait_s))
        self._timer_factory = timer_factory
        self._clock = clock
        self._lock = threading.Lock()
        self._timer: Any = None
        self._first_dirty: Optional[float] = None
        self._dirty = False
        self._closed = False
        self.saves = 0          # successful disk saves (diagnostics / tests)

    @property
    def enabled(self) -> bool:
        return callable(getattr(self._config, "set", None)) and \
            callable(getattr(self._config, "save", None))

    @property
    def pending(self) -> bool:
        return self._dirty

    def update(self, key: str, value: Any) -> None:
        """Record ``audio.<key> = value`` and schedule a save."""
        if key not in PERSISTED_KEYS or not self.enabled:
            return
        try:
            if self._config.get(f"audio.{key}") == value:
                return          # nothing changed: no write scheduled
            self._config.set(f"audio.{key}", value)
        except Exception:
            log.debug("Audio state: config.set(audio.%s) failed", key, exc_info=True)
            return
        with self._lock:
            if self._closed:
                return
            now = self._clock()
            if not self._dirty:
                self._first_dirty = now
            self._dirty = True
            waited = now - (self._first_dirty if self._first_dirty is not None else now)
            delay = max(0.0, min(self._delay, self._max_wait - waited))
            if self._timer is not None:
                try:
                    self._timer.cancel()
                except Exception:
                    pass
            timer = self._timer_factory(delay, self._on_timer)
            try:
                timer.daemon = True
            except Exception:
                pass
            self._timer = timer
            timer.start()

    def _on_timer(self) -> None:
        self._save()

    def flush(self) -> bool:
        """Save now if anything is pending; True when nothing is left unsaved."""
        with self._lock:
            if self._timer is not None:
                try:
                    self._timer.cancel()
                except Exception:
                    pass
                self._timer = None
        return self._save()

    def close(self) -> bool:
        """Flush and refuse further updates (power.shutting_down)."""
        ok = self.flush()
        with self._lock:
            self._closed = True
        return ok

    def _save(self) -> bool:
        with self._lock:
            if not self._dirty:
                return True
            self._dirty = False
            self._first_dirty = None
            self._timer = None
        try:
            ok = bool(self._config.save())
        except Exception:
            log.exception("Audio state: saving the config failed")
            ok = False
        if ok:
            self.saves += 1
            log.debug("Audio settings saved")
        else:
            log.warning("Audio settings not persisted (config save failed or disabled)")
        return ok
