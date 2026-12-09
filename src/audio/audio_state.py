"""Audio settings that survive a restart, and the pure maths behind them.

Three things live here because they are small, pure and shared by
pipewire_ctrl.py, volume.py and the web API:

* :func:`fader_balance_gains` — the fader/balance gain law for the four
  output channels (FL FR RL RR) of the EQ filter-chain graph;
* :func:`rear_matrix_params` — the rear "ambience" matrix (width, level
  compensation, high-shelf, delay) of the quad graph;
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

from src.audio import dsp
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

#: Allowed ``audio.volume_step`` values (percent per VOL+/VOL- press). A
#: whitelist rather than a 1..10 range: every value gives a distinct number
#: of presses across 0..100 (100, 50, 34, 25, 20, 10), which is what the
#: Audio screen offers; 6..9 % would only add near-duplicates of 5 and 10.
VOLUME_STEPS = (1, 2, 3, 4, 5, 10)
#: 5 % = 20 presses from silence to full: the behaviour before the setting.
DEFAULT_VOLUME_STEP = 5

#: Optional knob acceleration (``audio.volume_accel``). Presses of the same
#: direction closer than the window (``audio.volume_accel_ms``) form a
#: streak; every ACCEL_EVERY presses of the streak add one step, up to
#: ACCEL_MAX_MULT steps and never more than ACCEL_MAX_STEP % per press
#: (or the plain step, if that is larger). 200 ms is an estimate, not a
#: measured ladder detent interval (see docs/WDROZENIE_M910Q.md, "Krok
#: głośności"). Holding VOL+/VOL- does not accelerate: the firmware sends
#: one press per event and arduino_hid ignores evdev autorepeat (value 2).
#: The streak is per controller, not per source, so it assumes the Pro
#: Micro/evdev path (KnobFocus drops the browser copy there).
DEFAULT_ACCEL_MS = 200
ACCEL_MS_RANGE = (80, 400)
ACCEL_EVERY = 2
ACCEL_MAX_MULT = 4
ACCEL_MAX_STEP = 10

#: Fader/balance attenuation at the far end of the scale (±10). -40 dB is
#: practically silent on a car amplifier but, unlike a hard 0, keeps the
#: taper smooth; position ±10 maps to exactly 0.0 (fully off) below.
FADER_MAX_ATTEN_DB = -40.0

#: Rear channel modes of the quad graph: ``mirror`` = the rear plays exactly
#: the front signal (L/R copy), ``ambience`` = passive matrix + delay, see
#: :func:`rear_matrix_params`.
REAR_MODES = ("mirror", "ambience")
#: Rear width in percent (0 = plain copy of the front, 100 = pure L-R).
REAR_WIDTH_MIN, REAR_WIDTH_MAX = 0, 100
#: Rear delay in milliseconds. 30 ms is the top of the Haas (precedence)
#: window: later than that the rear starts to sound like a separate echo.
REAR_DELAY_MIN_MS, REAR_DELAY_MAX_MS = 0, 30
#: Defaults when the config has no (valid) value — the car config sets them
#: explicitly (see config/bcm_config.yaml for the reasoning).
DEFAULT_REAR_MODE = "mirror"
DEFAULT_REAR_WIDTH = 60
DEFAULT_REAR_DELAY_MS = 10
#: Rear high-shelf: corner frequency and its cut at FULL width (scaled
#: linearly with the width, so width 0 is a 0 dB shelf = no filter at all).
#: Why: the L-R difference carries mostly reverb, room and sibilance; Dolby
#: Surround's passive decoder band-limits its surround channel to ~7 kHz for
#: the same reason — sharp highs from behind pull vocals/cymbals backwards
#: and expose front-channel leakage. A gentle shelf, not a low-pass: the
#: rear passengers still get "air", it is only de-emphasised.
REAR_SHELF_FREQ_HZ = 7000.0
REAR_SHELF_MAX_CUT_DB = -6.0

#: JVC-style settings (src/audio/dsp.py), each saved as ``audio.<key>``.
DSP_KEYS = ("loudness", "bass_boost", "vol_link", "sound_response", "sound_lift",
            "space_enhance", "hpf_front_hz", "hpf_front_slope", "hpf_rear_hz",
            "hpf_rear_slope", "dta_position", "dta_car", "dta_distances", "dta_gains",
            "volume_adjust")

#: Keys this module persists (all under ``audio.``).
PERSISTED_KEYS = ("eq_preset", "eq_custom_gains", "bass", "treble",
                  "fader", "balance", "last_volume",
                  "rear_mode", "rear_width", "rear_delay_ms", "mid") + DSP_KEYS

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


# ── JVC-style DSP settings ──────────────────────────────────────────────────

def load_dsp_settings(config: Any) -> dict[str, Any]:
    """All :data:`DSP_KEYS` from the config, repaired (never raises).

    A missing or garbage value (a hand-edited local.yaml) falls back to the
    NEUTRAL default — effects off, HPF THROUGH / 12 dB, DTA off with the
    car preset's distances, 0 dB per source — never to something louder.
    Discrete selectors are whitelisted, numbers clamped.
    """
    get = getattr(config, "get", None)

    def raw(key: str) -> Any:
        if not callable(get):
            return None
        try:
            return get(f"audio.{key}")
        except Exception:
            return None

    car = dsp.valid_choice(raw("dta_car"), tuple(dsp.DTA_CAR_PRESETS), dsp.DEFAULT_DTA_CAR)
    return {
        "loudness": clamp_int(raw("loudness"), 0, dsp.LOUDNESS_MAX, 0),
        "bass_boost": clamp_int(raw("bass_boost"), 0, dsp.BASS_BOOST_MAX, 0),
        "vol_link": raw("vol_link") is True,
        "sound_response": clamp_int(raw("sound_response"), 0, dsp.SOUND_RESPONSE_MAX, 0),
        "sound_lift": dsp.valid_choice(raw("sound_lift"), dsp.SOUND_LIFT_LEVELS, "off"),
        "space_enhance": dsp.valid_choice(raw("space_enhance"), dsp.SPACE_LEVELS, "off"),
        "hpf_front_hz": dsp.valid_hpf_hz(raw("hpf_front_hz")),
        "hpf_front_slope": dsp.valid_hpf_slope(raw("hpf_front_slope")),
        "hpf_rear_hz": dsp.valid_hpf_hz(raw("hpf_rear_hz")),
        "hpf_rear_slope": dsp.valid_hpf_slope(raw("hpf_rear_slope")),
        "dta_position": dsp.valid_choice(raw("dta_position"), dsp.DTA_POSITIONS,
                                         dsp.DEFAULT_DTA_POSITION),
        "dta_car": car,
        "dta_distances": dsp.validate_dta_table(
            raw("dta_distances"), dsp.DTA_DIST_MIN_CM, dsp.DTA_DIST_MAX_CM,
            dsp.default_dta_distances(car)),
        "dta_gains": dsp.validate_dta_table(
            raw("dta_gains"), dsp.DTA_GAIN_MIN_DB, dsp.DTA_GAIN_MAX_DB,
            dsp.default_dta_gains()),
        "volume_adjust": dsp.validate_volume_adjust(raw("volume_adjust")),
    }


def parse_dsp_changes(changes: Any) -> Optional[dict[str, Any]]:
    """Validate a set of JVC-style changes (web API / set_dsp), strictly.

    Returns the cleaned changes ({} for none) or None when ANY key is
    unknown or ANY value is invalid — nothing may half-apply. Numbers of
    the level selectors and tables are clamped; strings, the HPF choices
    and slopes are whitelisted (55 Hz is rejected, not rounded); bools must
    be real bools. Use :func:`dsp_change_errors` for the failing field names.
    """
    errors, out = _dsp_changes(changes)
    return None if errors else out


def dsp_change_errors(changes: Any) -> list[str]:
    """The field names :func:`parse_dsp_changes` rejects (sorted as given)."""
    return _dsp_changes(changes)[0]


def _dsp_changes(changes: Any) -> tuple[list[str], dict[str, Any]]:
    if not isinstance(changes, dict):
        return ["body"], {}
    errors: list[str] = []
    out: dict[str, Any] = {}
    levels = {"loudness": dsp.LOUDNESS_MAX, "bass_boost": dsp.BASS_BOOST_MAX,
              "sound_response": dsp.SOUND_RESPONSE_MAX}
    choices = {"sound_lift": dsp.SOUND_LIFT_LEVELS, "space_enhance": dsp.SPACE_LEVELS,
               "dta_position": dsp.DTA_POSITIONS, "dta_car": tuple(dsp.DTA_CAR_PRESETS)}
    for key, value in changes.items():
        if key in levels:
            v = clamp_int(value, 0, levels[key])
        elif key == "vol_link":
            v = value if isinstance(value, bool) else None
        elif key in choices:
            v = dsp.valid_choice(value, choices[key], None)
        elif key in ("hpf_front_hz", "hpf_rear_hz"):
            v = dsp.valid_hpf_hz(value, None)
        elif key in ("hpf_front_slope", "hpf_rear_slope"):
            v = dsp.valid_hpf_slope(value, None)
        elif key == "dta_distances":
            v = dsp.parse_dta_patch(value, dsp.DTA_DIST_MIN_CM, dsp.DTA_DIST_MAX_CM)
        elif key == "dta_gains":
            v = dsp.parse_dta_patch(value, dsp.DTA_GAIN_MIN_DB, dsp.DTA_GAIN_MAX_DB)
        elif key == "volume_adjust":
            v = dsp.parse_volume_adjust_patch(value)
        else:
            v = None
        if v is None:
            errors.append(str(key)[:40])
        else:
            out[key] = v
    return errors, out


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


# ── Rear ambience matrix ────────────────────────────────────────────────────

def valid_rear_mode(value: Any, default: Optional[str] = DEFAULT_REAR_MODE) -> Optional[str]:
    """``value`` if it is one of :data:`REAR_MODES` (exact string), else ``default``."""
    return value if isinstance(value, str) and value in REAR_MODES else default


def rear_matrix_params(mode: Any, width_pct: Any, delay_ms: Any) -> dict[str, float]:
    """Control values of the rear matrix of the quad graph.

    Every source here (A2DP, Android Auto, radio, files) is stereo, so there
    is no "real" rear content to play. Instead of a plain copy the rear gets
    a passive matrix like a car head unit's ambience / surround mode::

        RL = (L - w*R) / (1 + w)        RR = (R - w*L) / (1 + w)

    ``w`` = width 0..1. What is common to L and R (vocals, the centre of the
    mix, most of the bass) is cancelled by ``(1 - w) / (1 + w)`` in the rear
    (-12 dB at w = 0.6); what differs (reverb, room, wide instruments) stays.
    So the stage stays in front and the rear adds space instead of a second
    copy of the singer behind your head.

    Level compensation 1/(1+w): the matrix output can never exceed the
    larger input sample, even for anti-phase content (L = -R would give
    (1+w)*x without it, +6 dB at w = 1) — no clipping in the float graph or
    the amplifier, whatever the width. The price: uncorrelated material in
    the rear ends up ~2.7 dB quieter at w = 0.6; the fader makes up for it
    and an ambience rear is meant to sit a little below the front anyway.
    The power-preserving 1/sqrt(1+w²) was rejected because it can still
    overshoot by +3 dB.

    Returns ``own`` (gain of the own channel), ``cross`` (gain of the
    inverted opposite channel), ``shelf_db`` (rear high-shelf gain) and
    ``delay_s``. ``mirror`` (or w = 0 and delay 0) is the exact identity:
    own 1, cross 0, shelf 0 dB, delay 0 — the old copy of the front.
    Garbage values fall back to the defaults, out-of-range ones are clamped.
    """
    if valid_rear_mode(mode, None) != "ambience":
        return {"own": 1.0, "cross": 0.0, "shelf_db": 0.0, "delay_s": 0.0}
    width = clamp_int(width_pct, REAR_WIDTH_MIN, REAR_WIDTH_MAX, DEFAULT_REAR_WIDTH)
    delay = clamp_int(delay_ms, REAR_DELAY_MIN_MS, REAR_DELAY_MAX_MS, DEFAULT_REAR_DELAY_MS)
    w = width / 100.0
    return {
        "own": 1.0 / (1.0 + w),
        "cross": w / (1.0 + w),
        "shelf_db": REAR_SHELF_MAX_CUT_DB * w,
        "delay_s": delay / 1000.0,
    }


# ── Volume step ─────────────────────────────────────────────────────────────

def valid_volume_step(value: Any, default: Optional[int] = DEFAULT_VOLUME_STEP) -> Optional[int]:
    """``value`` if it is one of VOLUME_STEPS (a real int, not bool), else
    ``default``. No clamping or rounding: 7 is not "almost 5"."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if value in VOLUME_STEPS else default


def volume_step_count(step: Any) -> int:
    """Presses from 0 to 100 % with ``step`` (the last one may be shorter:
    3 % → 34, because 99 + 3 is clamped to 100)."""
    step = valid_volume_step(step)
    return -(-VOLUME_MAX // step)


def volume_step_from_config(config: Any) -> int:
    """``audio.volume_step`` from the config, read live (no restart)."""
    if config is None:
        return DEFAULT_VOLUME_STEP
    try:
        return valid_volume_step(config.get("audio.volume_step", DEFAULT_VOLUME_STEP))
    except Exception:
        return DEFAULT_VOLUME_STEP


def volume_accel_from_config(config: Any) -> tuple[bool, float]:
    """``(audio.volume_accel, window in seconds)``; off for garbage."""
    if config is None:
        return False, DEFAULT_ACCEL_MS / 1000.0
    try:
        on = config.get("audio.volume_accel", False) is True
        ms = clamp_int(config.get("audio.volume_accel_ms", DEFAULT_ACCEL_MS),
                       ACCEL_MS_RANGE[0], ACCEL_MS_RANGE[1], DEFAULT_ACCEL_MS)
    except Exception:
        return False, DEFAULT_ACCEL_MS / 1000.0
    return on, ms / 1000.0


def accel_step(step: int, streak: int) -> int:
    """The step of the ``streak``-th fast press in a row (0 = not fast)."""
    mult = min(ACCEL_MAX_MULT, 1 + max(0, streak) // ACCEL_EVERY)
    return min(step * mult, max(step, ACCEL_MAX_STEP))


# ── Startup volume ──────────────────────────────────────────────────────────

def _overlay_audio(config: Any) -> dict:
    """The ``audio`` section of the user's local overlay ({} when unknown)."""
    fn = getattr(config, "overlay", None)
    if not callable(fn):
        return {}
    try:
        overlay = fn()
    except Exception:
        return {}
    audio = overlay.get("audio") if isinstance(overlay, dict) else None
    return audio if isinstance(audio, dict) else {}


def default_startup_volume(config: Any) -> int:
    """``audio.startup_volume``, backward compatible with ``audio.master_volume``.

    The base configs now always define ``startup_volume``, so an old
    ``config/local.yaml`` that only overrides ``master_volume`` would be
    silently ignored. Order therefore is:

    1. the overlay's ``startup_volume`` (set on the Audio screen / API);
    2. the overlay's old ``master_volume`` (a user override from before);
    3. the merged ``startup_volume``, then the merged ``master_volume``
       (configs without ``startup_volume``, e.g. bcm_config_temp.yaml);
    4. DEFAULT_STARTUP_VOLUME.
    """
    overlay = _overlay_audio(config)
    if "startup_volume" not in overlay:
        legacy = clamp_int(overlay.get("master_volume"), VOLUME_MIN, VOLUME_MAX)
        if legacy is not None:
            return legacy
    for key in ("audio.startup_volume", "audio.master_volume"):
        value = clamp_int(config.get(key), VOLUME_MIN, VOLUME_MAX)
        if value is not None:
            return value
    return DEFAULT_STARTUP_VOLUME


def compute_startup_volume(config: Any) -> int:
    """The volume to start at, from the config.

    * ``audio.startup_volume_mode: default`` (or anything unknown) →
      ``audio.startup_volume`` (editable in the UI);
    * ``audio.startup_volume_mode: last`` → ``audio.last_volume`` (saved by
      :class:`AudioStateSaver`), capped at ``audio.startup_volume_max``;
      without a saved last volume the default is used.

    The default part is :func:`default_startup_volume` (backward compatible
    with the old ``audio.master_volume``).
    """
    default = default_startup_volume(config)
    mode = config.get("audio.startup_volume_mode", "default")
    if isinstance(mode, str) and mode.strip().lower() == "last":
        last = clamp_int(config.get("audio.last_volume"), VOLUME_MIN, VOLUME_MAX)
        if last is not None:
            cap = clamp_int(config.get("audio.startup_volume_max"), VOLUME_MIN,
                            VOLUME_MAX, DEFAULT_STARTUP_VOLUME_MAX)
            return min(last, cap)
    return default


# ── Debounced saver ─────────────────────────────────────────────────────────

#: Retry back-off cap after a failed save (seconds).
SAVE_RETRY_MAX_S = 30.0
#: Timed retries after consecutive failed saves (then only on the next change
#: or flush) — a read-only flash must not mean a warning every 30 s forever.
SAVE_RETRY_LIMIT = 8


class AudioStateSaver:
    """Write ``audio.<key>`` into the config now, save it to disk later.

    ``update()`` is cheap and non-blocking (an in-memory ``config.set`` and,
    at most, one timer start), so it may be called from event-bus callbacks
    and Flask handlers. The disk write (``config.save()``) happens on a timer
    thread ``delay_s`` after the last change, but never later than
    ``max_wait_s`` after the first unsaved one. ``flush()`` saves
    synchronously (shutdown) and waits for a save already in progress.

    Only ONE timer is pending at a time: a later ``update()`` just moves the
    deadline, and the timer re-arms itself for the rest of it when it fires
    early. A fast knob spin therefore does not start a thread per step.

    A failed save (full / read-only flash, I/O error) keeps the change
    pending and schedules a retry with back-off (up to SAVE_RETRY_MAX_S);
    ``flush()`` then reports False honestly and retries on the next call.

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
        # _lock guards the dirty/timer state only (never held during I/O);
        # _save_lock serialises whole saves so flush() waits for a timer
        # save that is already writing. Order: _save_lock, then _lock.
        self._lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._timer: Any = None
        self._timer_gen = 0
        self._deadline = 0.0
        self._first_dirty: Optional[float] = None
        self._dirty = False
        self._closed = False
        self._failures = 0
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
            first = self._first_dirty if self._first_dirty is not None else now
            self._deadline = min(now + self._delay, first + self._max_wait)
            if self._timer is None:
                self._arm_locked(max(0.0, self._deadline - now))
            # else: the pending timer re-arms for the new deadline when it fires.

    def _arm_locked(self, delay: float) -> None:
        """Start the (single) save timer. Caller holds ``_lock``."""
        self._timer_gen += 1
        gen = self._timer_gen
        timer = self._timer_factory(delay, lambda: self._on_timer(gen))
        try:
            timer.daemon = True
        except Exception:
            pass
        self._timer = timer
        timer.start()

    def _cancel_timer_locked(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
        self._timer = None
        self._timer_gen += 1        # a timer already running becomes stale

    def _on_timer(self, gen: int) -> None:
        with self._lock:
            if gen != self._timer_gen:
                return              # cancelled or superseded
            self._timer = None
            if self._closed or not self._dirty:
                return
            remaining = self._deadline - self._clock()
            if remaining > 0.0:
                self._arm_locked(remaining)     # the deadline moved: wait more
                return
        self._save()

    def flush(self) -> bool:
        """Save now if anything is pending; True when nothing is left unsaved."""
        with self._lock:
            self._cancel_timer_locked()
        return self._save()

    def close(self) -> bool:
        """Flush and refuse further updates (power.shutting_down)."""
        ok = self.flush()
        with self._lock:
            self._closed = True
            self._cancel_timer_locked()
        return ok

    def _save(self) -> bool:
        with self._save_lock:
            with self._lock:
                if not self._dirty:
                    return True
                self._dirty = False
                self._first_dirty = None
            try:
                ok = bool(self._config.save())
            except Exception:
                log.exception("Audio state: saving the config failed")
                ok = False
            if ok:
                self.saves += 1
                with self._lock:
                    self._failures = 0
                log.debug("Audio settings saved")
                return True
            # Keep the change pending and retry later: with hard power cuts a
            # dropped save means the user's last setting is simply lost.
            # No timed retry when the config has no overlay at all (saving is
            # disabled for good) or after SAVE_RETRY_LIMIT failures in a row —
            # the change still stays pending for the next update()/flush().
            persistable = getattr(self._config, "local_path", True) is not None
            with self._lock:
                self._failures += 1
                failures = self._failures
                now = self._clock()
                if not self._dirty:
                    self._dirty = True
                    self._first_dirty = now
                retry = min(SAVE_RETRY_MAX_S,
                            max(self._delay, 1.0) * (2 ** min(failures, 5)))
                self._deadline = now + retry
                rearm = (persistable and failures <= SAVE_RETRY_LIMIT
                         and not self._closed and self._timer is None)
                if rearm:
                    self._arm_locked(retry)
            if failures == 1:
                log.warning("Audio settings not persisted (config save failed)%s",
                            f" — retry in {retry:.0f} s" if rearm else "")
            else:
                log.debug("Audio settings still not persisted (%d failures)", failures)
            return False
