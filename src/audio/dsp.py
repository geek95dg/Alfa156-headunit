"""JVC-style sound processing: the pure maths behind the filter graph.

Everything here is pure (no PipeWire, no I/O) and shared by
pipewire_ctrl.py (graph rendering, live updates), audio_state.py
(persistence) and the web API (validation). The feature set follows the
audio menu of a typical JVC single-DIN head unit (KD-X382BT style) — preset
EQ, EASY EQ, loudness, bass boost, volume-linked EQ, sound response, sound
lift, space enhance, high-pass filters, digital time alignment (DTA) and a
per-source volume adjust — tuned for THIS car (see car acoustics below).

Car acoustics (from the owner, authoritative)
---------------------------------------------
Alfa Romeo 156 sedan, left-hand drive (driver = FRONT LEFT). Four 16.5 cm
coaxials in the four DOORS (rear speakers in the rear doors, not on a parcel
shelf). The stock tweeters sit in the A-pillars on the SAME front channel as
the front door speakers (passive, only the stock in-harness parts). No
subwoofer. Four channels FL FR RL RR from a TDA7850 through the ISO harness.

Consequences for every default below:

* there is no subwoofer to take the lowest octave — the door speakers must
  not be fed deep bass at high level (excursion, door-panel rattle), hence
  the gentle high-pass and the capped bass effects;
* the front channel drives two drivers at different places (A-pillar
  tweeter high up, door woofer low down) — the "front distance" of the time
  alignment is an effective point between them (see DTA below), and every
  treble boost on the front goes into passive, fragile stock tweeters, hence
  the treble caps;
* doors are leaky, unsealed "enclosures": what a door speaker produces below
  ~50 Hz is mostly excursion, not sound pressure.

Signal chain (the filter graph, ``pipewire_ctrl._build_filter_chain_conf``
with ``dsp``)::

    in L ─ pre_l ─ eqL_1..10 ─ fxl_l ─ fxm_l ─ fxh_l ─┬──────────────── bus L
    in R ─ pre_r ─ eqR_1..10 ─ fxl_r ─ fxm_r ─ fxh_r ─┼──────────────── bus R
            │        │           │      │      │      │
            │        │           │      │      │      └ inv_l / inv_r (−L / −R)
            │        │           │      │      └ high shelf 8 kHz: loudness +
            │        │           │      │        vol-link treble
            │        │           │      └ peak 2.5 kHz: sound response
            │        │           └ low shelf 80 Hz: bass boost + loudness +
            │        │             vol-link + sound response bass (capped)
            │        └ 10-band EQ: preset + EASY EQ bass / mid / treble
            └ preamp: per-source volume adjust − attenuation (live; the
              volume-aware headroom, see "preamp headroom" below)

    FRONT (fl shown, fr mirrored):
      bus L ─┬──────────────────────────────── sw_l:In 1 ─┐   (gain 1)
             └ sd_l (L·s + (−R)·s) ─ sh_l (HPF 160 Hz) ─ sw_l:In 2   (space
                                                          │          enhance)
      sw_l ─ lc_fl (dip 500 Hz) ─ lp_fl (peak 4 kHz)  [sound lift]
           ─ hpa_fl ─ hpb_fl                          [HPF front]
           ─ td_fl                                    [DTA delay]
           ─ g_fl                                     [fader × balance × DTA gain]
           ─ lim_f (LADSPA, optional, stereo-linked fl+fr) [peak limiter] → FL

    REAR (rl shown, rr mirrored; the existing ambience matrix):
      bus L → mx_rl:In 1, inv_r → mx_rl:In 2 ─ hc_rl (7 kHz shelf)
           ─ hpa_rl ─ hpb_rl                          [HPF rear]
           ─ dl_rl                                    [ambience Haas delay]
           ─ td_rl                                    [DTA delay]
           ─ g_rl                                     [fader × balance × DTA gain]
           ─ lim_r (LADSPA, optional, rl+rr)          [peak limiter] → RL

Without the builtin ``invert`` (PipeWire < 1.0, or the matrix graph failed)
the space-enhance and matrix nodes are left out: the front takes the bus
directly and the rear is the plain mirror (bus → hpa → hpb → td → g). In the
stereo graph (``audio.channels: 2``, also the JVC (AUX) output mode) only
the front exists. The limiter nodes (``audio.limiter: auto`` with the
swh-plugins LADSPA file installed, see "peak limiter" below) are the only
non-builtin part; without them the gain nodes are the outputs.

The topology is FIXED for a given layout: every setting in this module is a
control value (``pw-cli set-param``), never a different graph — no restart,
no dropout. "Off" is always the neutral value of the same node (0 dB shelf,
gain 1 / 0, delay 0, the high-pass at :data:`HPF_THROUGH_HZ`).

CPU (quad graph with the matrix): 62 nodes — 42 biquads, 12 mixers, 6
delay lines (4 DTA + 2 ambience) and 2 inverters (stereo graph: 40 nodes,
quad mirror graph: 48). A biquad is 5 multiply-adds per sample: 42 x 5 x
48 000 ≈ 10 M multiply-adds per second — well under 1 % of one core of the
target PC (estimate; check with ``pw-top`` on the car, the EQ child's
"BUSY" column).

Builtin plugin facts this relies on (checked against the PipeWire 0.3.65,
1.0.5 and 1.4.2 sources of ``builtin_plugin.c`` / ``biquad.c``):

* ``bq_lowshelf`` / ``bq_highshelf`` / ``bq_peaking`` / ``bq_highpass``:
  controls ``Freq`` (Hz), ``Q``, ``Gain`` (dB, -120..20), all live;
* ``bq_highpass`` with ``Q = 0`` is a 2nd-order BUTTERWORTH in every one of
  those releases: up to 1.0.x ``Q`` is a resonance in dB (0 dB = Butterworth),
  in 1.4.x it is the RBJ Q and ``Q <= 0`` selects 1/sqrt(2). Any other value
  would mean different filters on different releases, hence Q = 0 always;
* shelves: up to 1.0.x ``Q`` is ignored (slope S = 1); in 1.4.x Q = 0.7071 is
  the same S = 1 shape — so the effect shelves use 0.7071 everywhere;
* ``mixer``: ``In 1..8`` / ``Gain 1..8``, gains 0..10 (no negative gain, hence
  ``invert``); an input with gain 0 is skipped;
* ``delay``: control ``Delay (s)``, buffer sized once from config
  ``max-delay`` (a larger value is clamped to the buffer);
* ``invert`` (and ``linear``) exist only from PipeWire 1.0 on;
* a changed biquad control recomputes the coefficients AND clears the filter
  state (``x1 = x2 = 0`` in 1.4.x) — on a low shelf carrying loud bass that is
  an audible pop. The volume-linked shelves are therefore quantised to whole
  dB (:data:`FX_QUANT_DB`) and only re-sent once the volume knob has been
  idle for a moment (controller: ``DYNAMIC_DELAY_S`` / ``DYNAMIC_MAX_WAIT_S``),
  so a turn of the knob costs at most a few biquad updates, not one per step.
  A fully click-free alternative (fixed-gain shelves cross-faded by mixer
  gains, which do not reset any state) would cost two more nodes per side
  and per shelf; kept as an option should the pops still be audible.
* a changed ``mixer`` gain (preamp, fader, space) is applied as one
  unramped step, but does not reset any state: no pop, at most a step in
  level (e.g. a source switch with a different VOLUME ADJUST);
* a changed ``Delay (s)`` moves the delay line's read pointer — a DTA
  distance change may tick once (the controller debounces them).
"""

from __future__ import annotations

import cmath
import math
from typing import Any, Optional

# ── basic validation (local copies: audio_state imports this module) ──────


def _clamp_int(value: Any, lo: int, hi: int, default: Optional[int] = None) -> Optional[int]:
    """``value`` as an int clamped to [lo, hi]; ``default`` for garbage
    (bool, str, None, NaN/inf). Same rules as audio_state.clamp_int."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return max(lo, min(hi, value))
    if isinstance(value, float) and math.isfinite(value):
        return max(lo, min(hi, int(round(value))))
    return default


def _finite(value: Any, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    return value if math.isfinite(value) else default


# ── EQ presets (10 bands: 31 62 125 250 500 1k 2k 4k 8k 16k Hz) ────────────
#
# JVC-like preset names. Every curve is shaped for THIS car: 16.5 cm door
# coaxials, no subwoofer, a 50 Hz high-pass in front of them, road noise.
#
# * The bass lives in the 62 / 125 Hz bands. The 31 Hz band is a low shelf
#   that lifts everything below ~45 Hz — the default 50 Hz high-pass removes
#   it again and the doors cannot play it, so the presets leave it at 0 (it
#   is still there for the custom curve).
# * Every preset moves some point of 80 Hz - 8 kHz by at least 3 dB from
#   flat, with the car's 50 Hz high-pass in place (checked by the tests on
#   the rendered graph): a curve has to be heard while driving, not only
#   seen.
#   The previous set (≤ 2-3.8 dB, most of it at 31 Hz and 16 kHz, plus
#   500 Hz - 1 kHz cuts) mostly sounded "quieter" rather than different.
# * No band above +5 dB, no cut below -2 dB: large boosts only make the
#   doors rattle and cost level at high volume (the anti-clip preamp has
#   to take every dB of boost away again near full volume — see "Preamp
#   headroom" below). The real peaks stay ≤ ~5 dB (6.2 dB for drive_3).
#
# drive_1..3 ("DRVN" on JVC): road-noise compensation. Tyre/road noise in a
# car masks mainly the low range (below ~250 Hz) and, with wind noise, the
# presence range (2-4 kHz) — the music loses bass and intelligibility first.
# Each step lifts both a little more and keeps the boxy 500 Hz region flat
# or slightly down so the stage does not get muddy.
#
# The old names (flat, rock, jazz, bass_boost, custom) stay valid: they may
# be saved in a user's config/local.yaml (audio.eq_preset); only the curve
# values changed, a saved name keeps working.
JVC_PRESETS: dict[str, list[int]] = {
    "flat": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "drive_1": [0, 3, 3, 1, 0, 0, 1, 2, 2, 0],
    "drive_2": [0, 4, 4, 1, 0, 0, 2, 3, 2, 1],
    "drive_3": [0, 5, 5, 2, -1, 0, 3, 4, 3, 1],
    "hard_rock": [0, 4, 3, 0, -2, -1, 1, 4, 4, 2],
    "hip_hop": [0, 5, 4, 1, -1, -1, 0, 1, 2, 1],
    "jazz": [0, 2, 3, 2, 0, -1, -1, 1, 3, 2],
    "pop": [0, -1, 0, 2, 3, 2, 0, -1, 1, 1],
    "rnb": [0, 4, 4, 1, -1, 0, 1, 2, 3, 1],
    "classical": [0, 1, 2, 1, 0, -1, -1, 1, 3, 3],
}
#: Presets kept for configs saved before the JVC set: they still load and
#: apply, but GET /api/audio/eq lists them as buttons only while one is
#: selected (no near-duplicates next to hard_rock / the BASS BOOST effect).
LEGACY_PRESETS: dict[str, list[int]] = {
    "rock": [4, 3, 1, -1, -2, 0, 2, 3, 4, 3],
    "bass_boost": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
}
#: Alternative names accepted from the API / config ("USER" on JVC is our
#: "custom": the user's own 10-band curve).
PRESET_ALIASES = {"user": "custom"}


def canonical_preset(name: Any) -> Any:
    """``name`` with :data:`PRESET_ALIASES` applied (anything else unchanged)."""
    if isinstance(name, str):
        return PRESET_ALIASES.get(name, name)
    return name


# ── EASY EQ: mid ────────────────────────────────────────────────────────────
#
# JVC's EASY EQ has BASS / MID / TRE on a -9..+9 scale. Here the units are
# deliberately MIXED, for backward compatibility:
#
# * bass / treble exist since long before (audio.bass / audio.treble) and stay
#   in dB, -12..+12 (:data:`TONE_UNIT`), folded into EQ bands 31-125 Hz /
#   4-16 kHz — saved values keep their meaning;
# * MID is new: -9..+9 STEPS (the JVC scale). One step adds MID_STEP_DB = 1 dB
#   to EACH of the 500 Hz, 1 kHz and 2 kHz bands (Q 1.4). The three bands
#   overlap, so the real response is a broad ~350 Hz - 3 kHz bell that peaks
#   HIGHER than the per-band value: +9 steps peak at about +12.6 dB at
#   1 kHz (:data:`MID_PEAK_AT_MAX_DB`, measured with
#   :func:`chain_peak_db`, checked by the tests). ±9 steps at most: the
#   midrange is where the ear is most sensitive, and big mid boosts are what
#   makes a car tiring.
#
# GET /api/audio/eq reports the units (``tone_unit``, ``mid_step_db``).
MID_MIN, MID_MAX = -9, 9
MID_STEP_DB = 1.0
MID_BANDS = (4, 5, 6)
#: Real peak (dB) of the three mid bands at +9 steps (see above).
MID_PEAK_AT_MAX_DB = 12.6
#: Unit of audio.bass / audio.treble (unchanged, dB).
TONE_UNIT = "dB"


def mid_db(step: Any) -> float:
    """EASY EQ mid step (-9..+9) → dB added to :data:`MID_BANDS`."""
    return float(_clamp_int(step, MID_MIN, MID_MAX, 0)) * MID_STEP_DB


# ── effects: shelves and peaks of the stereo bus ────────────────────────────

#: One low shelf per side carries every bass effect (bass boost, loudness,
#: vol-link, sound response): 80 Hz is the top of what the 16.5 cm door
#: coaxials can still do well in this car and where cabin gain starts; one
#: node instead of four keeps the graph small and makes the TOTAL easy to cap.
FX_LOW_FREQ_HZ = 80.0
#: The effect high shelf (loudness and vol-link treble): above 8 kHz is
#: "air", mostly the A-pillar tweeters.
FX_HIGH_FREQ_HZ = 8000.0
#: Sound response's upper-mid lift ("punch" / attack of compressed music).
FX_MID_FREQ_HZ = 2500.0
FX_MID_Q = 1.0
#: Q of the effect shelves: S = 1 on every PipeWire release (module docstring).
FX_SHELF_Q = 0.7071
#: Q of the ten EQ bands: the eight peaks are one octave wide (Q 1.4, the
#: bands are an octave apart); the 31 Hz / 16 kHz shelves use the same
#: S = 1 shape as the effect shelves. A Q 1.4 shelf (the old value) rings:
#: on PipeWire 1.4 it overshoots past its corner, so a +3 dB 16 kHz band
#: became +3.8 dB at 18 kHz (and the preamp paid for it) and a 31 Hz cut
#: put a bump above 45 Hz.
EQ_PEAK_Q = 1.4
EQ_SHELF_Q = FX_SHELF_Q
#: Caps of the summed effects (dB). The low shelf: +9 dB at 80 Hz is already
#: 8x the power in the lowest octave the doors play; more only buys rattle
#: and excursion without a sub. The treble: the stock A-pillar tweeters are
#: passive and fragile, +4 dB above 8 kHz is the most they should get from
#: the automatic effects (the user's own EQ / treble is not capped here, the
#: preamp keeps it from clipping).
FX_LOW_MAX_DB = 9.0
FX_HIGH_MAX_DB = 4.0
FX_MID_MAX_DB = 2.0
#: Volume-dependent gains are rounded to this step: a changed biquad clears
#: its state (an audible pop on a shelf carrying loud bass, see the module
#: docstring), so the effects follow the volume in whole-dB steps instead of
#: with every 1 % of the knob — LOUDNESS 2 over its whole range is then about
#: 7 low-shelf and 3 high-shelf changes, each sent only once the knob is idle.
FX_QUANT_DB = 1.0

#: BASS BOOST OFF/+1..+5 → low-shelf gain (dB) at 80 Hz.
#: Why it stops at +6 dB: every +6 dB doubles the cone excursion at the
#: same level, and a 16.5 cm coaxial in an unsealed door without a sub runs
#: out of excursion first (audible as a "flapping" bass and door rattle, not
#: as more bass). +6 dB on top of a default 50 Hz high-pass makes a bump
#: around 70-100 Hz — the range the doors can actually reproduce — and the
#: total of all bass effects is capped anyway (FX_LOW_MAX_DB).
BASS_BOOST_DB = (0.0, 2.0, 3.0, 4.0, 5.0, 6.0)
BASS_BOOST_MAX = len(BASS_BOOST_DB) - 1

#: LOUDNESS OFF/1/2 → (bass dB, treble dB) at LOW volume. The ear loses
#: sensitivity to lows (and a little to highs) at low listening levels
#: (equal-loudness contours), so loudness lifts them when quiet and fades
#: out towards high volume (see :func:`loudness_amount`).
LOUDNESS_DB = ((0.0, 0.0), (4.0, 2.0), (7.0, 3.0))
LOUDNESS_MAX = len(LOUDNESS_DB) - 1
#: Loudness amount: full at or below this volume (dB of the EQ sink volume,
#: :func:`volume_db`; -36 dB ≈ 25 %), none at or above LOUDNESS_ZERO_DB
#: (-9 dB ≈ 71 %), linear in dB in between.
LOUDNESS_FULL_DB = -36.0
LOUDNESS_ZERO_DB = -9.0

#: VOL LINK EQ: road-noise compensation. A driver turns the volume up when
#: the car gets louder (speed, road surface), and road noise masks the lows
#: first, so the lows (and a little of the highs) rise WITH the volume: none
#: at or below VOL_LINK_START_DB (-30 dB ≈ 32 %), full at or above
#: VOL_LINK_FULL_DB (-6 dB ≈ 79 %). Small on purpose (+3 / +1 dB): it acts
#: exactly when the doors already work hardest.
VOL_LINK_DB = (3.0, 1.0)
VOL_LINK_START_DB = -30.0
VOL_LINK_FULL_DB = -6.0

#: SOUND RESPONSE OFF/1..3 → (low shelf dB, 2.5 kHz peak dB). "Punch":
#: compressed music (streaming, radio) has lost its dynamic low end and
#: attack; a mild bass shelf plus a small upper-mid lift brings some back.
SOUND_RESPONSE_DB = ((0.0, 0.0), (1.5, 1.0), (3.0, 1.5), (4.0, 2.0))
SOUND_RESPONSE_MAX = len(SOUND_RESPONSE_DB) - 1

#: SOUND LIFT (front only): raises the perceived height of the stage towards
#: the A-pillar tweeters. Two peaks on each FRONT channel: a presence lift
#: at 4 kHz (where the passive crossover hands over to the A-pillar tweeter
#: — more energy from up there pulls the image up) and a small dip at
#: 500 Hz (the "low, in the door" region of the woofer). Capped at +3 dB
#: (LIFT_MAX_BOOST_DB): the stock tweeters are passive and fragile.
SOUND_LIFT_LEVELS = ("off", "low", "middle", "high")
SOUND_LIFT_DB = {"off": (0.0, 0.0), "low": (1.0, -1.0), "middle": (2.0, -1.5),
                 "high": (3.0, -2.0)}
LIFT_PRESENCE_HZ = 4000.0
LIFT_PRESENCE_Q = 0.9
LIFT_DIP_HZ = 500.0
LIFT_DIP_Q = 1.0
LIFT_MAX_BOOST_DB = 3.0
LIFT_MAX_CUT_DB = -6.0

#: SPACE ENHANCE (front only, needs the builtin "invert", PipeWire >= 1.0):
#: mid/side widening of the front pair::
#:
#:     FL = L + s * HP(L - R)        FR = R + s * HP(R - L)
#:
#: s = side gain of the level, HP a 160 Hz high-pass on the side signal. Why:
#:
#: * the direct path stays at UNITY (no compensation gain): centred (mono)
#:   content has no side part, so it — and everything below the side
#:   high-pass, i.e. the bass — keeps exactly its level and the front/rear
#:   fader balance does not move when the effect is switched on. Only the
#:   difference signal is added: above 160 Hz a hard-panned instrument rises
#:   by up to 20*log10(1+s) dB on its side, pure anti-phase content by
#:   20*log10(1+2s) (+1.2..+6 dB) — that worst case is added to the preamp
#:   headroom (:func:`space_overshoot_db`), so it cannot clip.
#: * bass stays mono: below ~150-200 Hz the wavelengths (> 1.7 m) are longer
#:   than the distance between the front doors, the ear cannot localise them
#:   in a car anyway, and an anti-phase bass difference between the doors
#:   only cancels in the cabin (thinner bass) while costing excursion. The
#:   side high-pass at 160 Hz (12 dB/oct) removes it.
SPACE_LEVELS = ("off", "small", "medium", "large")
SPACE_SIDE_GAIN = {"off": 0.0, "small": 0.15, "medium": 0.3, "large": 0.5}
SPACE_SIDE_HPF_HZ = 160.0

# ── high-pass filters (front pair / rear pair) ──────────────────────────────

#: Selectable HPF corners (Hz), as on the JVC; 0 = THROUGH (no HPF).
HPF_FREQS = (30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 180, 220, 250)
HPF_THROUGH = 0
HPF_CHOICES = (HPF_THROUGH,) + HPF_FREQS
#: Slopes in dB/octave: 12 = one 2nd-order Butterworth, 24 = two cascaded
#: (Linkwitz-Riley 4th order, -6 dB at the corner).
HPF_SLOPES = (12, 24)
#: "Unused" biquad of the pair (12 dB/oct) and both biquads at THROUGH sit
#: here: a 10 Hz high-pass is inaudible (-0.3 dB at 20 Hz per stage) and
#: doubles as a subsonic/DC guard for the door speakers. Keeping the nodes
#: (instead of bypassing them) is what keeps the topology fixed.
HPF_THROUGH_HZ = 10.0
#: Q sent to every bq_highpass: Butterworth on every PipeWire release (see
#: the module docstring — the meaning of Q changed between 1.0 and 1.4).
HPF_Q = 0.0
#: Car defaults (config/bcm_config.yaml explains them; bench: THROUGH).
DEFAULT_HPF_HZ = HPF_THROUGH
DEFAULT_HPF_SLOPE = 12


def valid_hpf_hz(value: Any, default: Optional[int] = DEFAULT_HPF_HZ) -> Optional[int]:
    """``value`` if it is one of :data:`HPF_CHOICES` (an int, not bool)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if value in HPF_CHOICES else default


def valid_hpf_slope(value: Any, default: Optional[int] = DEFAULT_HPF_SLOPE) -> Optional[int]:
    """``value`` if it is one of :data:`HPF_SLOPES` (an int, not bool)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if value in HPF_SLOPES else default


def hpf_node_freqs(freq_hz: Any, slope: Any) -> tuple[float, float]:
    """``Freq`` of the two cascaded bq_highpass nodes (a, b) of one pair.

    * THROUGH → (10, 10) Hz: both inaudible (subsonic guard only);
    * 12 dB/oct → (f, 10): one Butterworth at f, the second one parked;
    * 24 dB/oct → (f, f): Linkwitz-Riley 4th order at f.
    Garbage → THROUGH / 12 dB.
    """
    f = valid_hpf_hz(freq_hz)
    s = valid_hpf_slope(slope)
    if f == HPF_THROUGH:
        return HPF_THROUGH_HZ, HPF_THROUGH_HZ
    if s == 24:
        return float(f), float(f)
    return float(f), HPF_THROUGH_HZ


# ── DTA: digital time alignment ─────────────────────────────────────────────

SPEAKERS = ("fl", "fr", "rl", "rr")
DTA_POSITIONS = ("off", "driver", "passenger", "front_all")
#: The positions that carry a table of distances / gains ("off" has none).
DTA_TABLE_POSITIONS = ("driver", "passenger", "front_all")
#: Distance of a speaker from the listening position, cm (JVC: 0..610).
DTA_DIST_MIN_CM, DTA_DIST_MAX_CM = 0, 610
#: Per-speaker level trim, dB (JVC: -8..0, attenuation only).
DTA_GAIN_MIN_DB, DTA_GAIN_MAX_DB = -8, 0
SPEED_OF_SOUND_M_S = 343.0
#: Longest possible DTA delay: (610 - 0) cm at 343 m/s ≈ 17.8 ms.
DTA_MAX_DELAY_S = (DTA_DIST_MAX_CM / 100.0) / SPEED_OF_SOUND_M_S
#: Buffer of the DTA delay nodes (config max-delay, allocated once): a bit
#: more than DTA_MAX_DELAY_S. The ambience Haas delay has its own node.
DTA_DELAY_NODE_MAX_S = 0.02

#: Car presets ("CAR TYPE"): distances in cm from the listener's head to
#: each speaker, per listening position. ESTIMATES for an Alfa Romeo 156
#: sedan (LHD) — measure them with a tape (docs/WDROZENIE_M910Q.md §14.3).
#: The FRONT distance is to an effective point between the A-pillar tweeter
#: and the door woofer: both play on the same channel through the passive
#: crossover, the woofer carries everything up to a few kHz (most of what
#: localises a voice) and the tweeter the rest, so the point lies on the
#: line between them, closer to the woofer — measure both and take roughly
#: (2 x woofer + tweeter) / 3.
#: driver = front left seat; passenger = the mirror image; front_all = the
#: point between the two front seats (both front distances equal).
DTA_CAR_PRESETS: dict[str, dict[str, dict[str, int]]] = {
    "alfa156_sedan": {
        "driver": {"fl": 75, "fr": 130, "rl": 105, "rr": 150},
        "passenger": {"fl": 130, "fr": 75, "rl": 150, "rr": 105},
        "front_all": {"fl": 95, "fr": 95, "rl": 125, "rr": 125},
    },
}
DEFAULT_DTA_CAR = "alfa156_sedan"
DEFAULT_DTA_POSITION = "off"


def valid_choice(value: Any, choices: tuple, default: Any) -> Any:
    """``value`` if it is one of ``choices`` (exact str match), else ``default``."""
    return value if isinstance(value, str) and value in choices else default


def default_dta_distances(car: Any = DEFAULT_DTA_CAR) -> dict[str, dict[str, int]]:
    """A fresh copy of the car preset's distance table."""
    preset = DTA_CAR_PRESETS.get(car) if isinstance(car, str) else None
    preset = preset or DTA_CAR_PRESETS[DEFAULT_DTA_CAR]
    return {pos: dict(preset[pos]) for pos in DTA_TABLE_POSITIONS}


def default_dta_gains() -> dict[str, dict[str, int]]:
    return {pos: {sp: 0 for sp in SPEAKERS} for pos in DTA_TABLE_POSITIONS}


def validate_dta_table(value: Any, lo: int, hi: int,
                       defaults: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    """A full {position: {speaker: int}} table from a (saved) value.

    Load-time repair, never raises: unknown positions / speakers are
    dropped, missing or garbage entries take the value from ``defaults``,
    numbers are clamped to [lo, hi]. ``defaults`` is not modified.
    """
    src = value if isinstance(value, dict) else {}
    out: dict[str, dict[str, int]] = {}
    for pos in DTA_TABLE_POSITIONS:
        row = src.get(pos)
        row = row if isinstance(row, dict) else {}
        out[pos] = {}
        for sp in SPEAKERS:
            out[pos][sp] = _clamp_int(row.get(sp), lo, hi, defaults[pos][sp])
    return out


def parse_dta_patch(value: Any, lo: int, hi: int) -> Optional[dict[str, dict[str, int]]]:
    """A PARTIAL table from the web API, or None when anything is wrong.

    Strict (unlike :func:`validate_dta_table`): the value must be a dict of
    known positions → dicts of known speakers → numbers (bool / str / NaN
    rejected); numbers are clamped. An unknown key rejects the whole patch.
    """
    if not isinstance(value, dict) or not value or len(value) > len(DTA_TABLE_POSITIONS):
        return None
    out: dict[str, dict[str, int]] = {}
    for pos, row in value.items():
        if pos not in DTA_TABLE_POSITIONS or not isinstance(row, dict) or not row \
                or len(row) > len(SPEAKERS):
            return None
        out[pos] = {}
        for sp, v in row.items():
            if sp not in SPEAKERS:
                return None
            n = _clamp_int(v, lo, hi)
            if n is None:
                return None
            out[pos][sp] = n
    return out


def dta_delays_s(distances_cm: dict[str, Any]) -> dict[str, float]:
    """Delay of each speaker so all arrive together at the listener.

    The FARTHEST speaker gets 0, every other one waits for it:
    ``delay = (max distance - own distance) / speed of sound``. Clamped to
    the node buffer (:data:`DTA_DELAY_NODE_MAX_S`).
    """
    d = {sp: _clamp_int(distances_cm.get(sp) if isinstance(distances_cm, dict) else None,
                        DTA_DIST_MIN_CM, DTA_DIST_MAX_CM, 0) for sp in SPEAKERS}
    far = max(d.values())
    return {sp: min(DTA_DELAY_NODE_MAX_S, (far - d[sp]) / 100.0 / SPEED_OF_SOUND_M_S)
            for sp in SPEAKERS}


def dta_params(position: Any, distances: Any, gains: Any) -> dict[str, dict[str, float]]:
    """``{"delay_s": {sp: s}, "gain": {sp: linear 0..1}}`` for a position.

    ``off`` (or garbage) = all delays 0 and all gains 1.0 (the exact
    identity). ``distances`` / ``gains`` are full tables (validated).
    """
    pos = valid_choice(position, DTA_POSITIONS, "off")
    if pos == "off" or not isinstance(distances, dict) or not isinstance(gains, dict):
        return {"delay_s": {sp: 0.0 for sp in SPEAKERS}, "gain": {sp: 1.0 for sp in SPEAKERS}}
    row_g = gains.get(pos) if isinstance(gains.get(pos), dict) else {}
    lin = {}
    for sp in SPEAKERS:
        db = _clamp_int(row_g.get(sp), DTA_GAIN_MIN_DB, DTA_GAIN_MAX_DB, 0)
        lin[sp] = 10.0 ** (db / 20.0)
    return {"delay_s": dta_delays_s(distances.get(pos) or {}), "gain": lin}


# ── per-source volume adjust ────────────────────────────────────────────────

#: Sources with a VOLUME ADJUST of their own (AudioSource values,
#: src/audio/source_manager.py). How the active one is known: see
#: :func:`resolve_active_source`. BCM's own players (MP3, video) have
#: none and play with 0 dB, like anything not detected.
#: ``fm_radio`` is RESERVED: there is no FM radio module in this code base
#: yet, nothing publishes it as available, so SourceManager never selects it
#: and its adjust is never active today. It is kept so the setting (and a
#: saved value) is ready when a radio module arrives.
VOLUME_ADJUST_SOURCES = ("android_auto", "bluetooth", "fm_radio")
VOLUME_ADJUST_MIN_DB, VOLUME_ADJUST_MAX_DB = -15, 6


def default_volume_adjust() -> dict[str, int]:
    return {src: 0 for src in VOLUME_ADJUST_SOURCES}


def validate_volume_adjust(value: Any) -> dict[str, int]:
    """Load-time repair of ``audio.volume_adjust`` (never raises)."""
    src = value if isinstance(value, dict) else {}
    return {s: _clamp_int(src.get(s), VOLUME_ADJUST_MIN_DB, VOLUME_ADJUST_MAX_DB, 0)
            for s in VOLUME_ADJUST_SOURCES}


def parse_volume_adjust_patch(value: Any) -> Optional[dict[str, int]]:
    """A partial ``{source: dB}`` from the web API, or None (strict)."""
    if not isinstance(value, dict) or not value or len(value) > len(VOLUME_ADJUST_SOURCES):
        return None
    out = {}
    for src, v in value.items():
        if src not in VOLUME_ADJUST_SOURCES:
            return None
        n = _clamp_int(v, VOLUME_ADJUST_MIN_DB, VOLUME_ADJUST_MAX_DB)
        if n is None:
            return None
        out[src] = n
    return out


def resolve_active_source(aa_connected: bool, bt_playing: bool,
                          selected: Any, own_playing: bool = False) -> Optional[str]:
    """Which source the music comes from right now (None = unknown → 0 dB).

    Detected from the event bus (no extra probing):

    * BCM's own player (``own_playing``: the local MP3 player or the jw.org
      video) — None: it has no adjust of its own, and Android Auto's or
      Bluetooth's must not be applied to it;
    * ``android_auto`` — ``multimedia.openauto_status == "connected"`` (a
      phone is projecting; its media then plays through Android Auto);
    * ``bluetooth`` — ``bt.media_playing`` True (A2DP stream from the phone);
    * otherwise the source picked with the source button
      (``audio.source_changed`` from SourceManager) — only if it is one of
      :data:`VOLUME_ADJUST_SOURCES` (``fm_radio`` is reserved, see there).

    Android Auto wins over Bluetooth: with AA connected the phone's media
    goes through AA, and a stale "playing" flag from A2DP must not apply the
    wrong offset.
    """
    if own_playing:
        return None
    if aa_connected:
        return "android_auto"
    if bt_playing:
        return "bluetooth"
    if isinstance(selected, str) and selected in VOLUME_ADJUST_SOURCES:
        return selected
    return None


# ── volume-dependent effects ────────────────────────────────────────────────

def volume_db(volume_pct: Any) -> float:
    """The EQ sink volume (0..100 %) in dB.

    ``wpctl set-volume`` works on the CUBIC mixer scale (the percentage
    pavucontrol shows), so the linear gain is (pct/100)**3:
    dB = 60 * log10(pct / 100). 0 % → -120 dB (floor).
    """
    pct = _finite(volume_pct, 0.0)
    pct = max(0.0, min(100.0, pct))
    if pct <= 0.0:
        return -120.0
    return max(-120.0, 60.0 * math.log10(pct / 100.0))


#: Spoken announcements in an output mode with ``voice_follow_volume`` (tda):
#: they play straight into the card, past the EQ sink and so past the volume
#: knob. With a power amplifier behind the card that is full output whatever
#: the knob says, so the voice level is computed from the knob instead.
#: +6 dB over the knob: the relation the voice has in jvc_aux at its usual
#: ~80 % (-5.8 dB music, 0 dB voice). The floor keeps a warning audible
#: with the music turned right down.
VOICE_OVER_MUSIC_DB = 6.0
VOICE_FLOOR_DB = -24.0


def voice_follow_gain(volume_pct: Any) -> float:
    """Linear gain (0..1) of an announcement at this knob position."""
    db = volume_db(volume_pct) + VOICE_OVER_MUSIC_DB
    return 10.0 ** (max(VOICE_FLOOR_DB, min(0.0, db)) / 20.0)


def _ramp(x: float, x0: float, x1: float) -> float:
    """0 at x0, 1 at x1, linear in between, clamped (x0 != x1)."""
    t = (x - x0) / (x1 - x0)
    return max(0.0, min(1.0, t))


#: Range of the "reference offset" of the volume-linked effects (see
#: :func:`effect_gains`): an output mode whose amplifier sits behind a
#: second volume stage (JVC over AUX) runs the BCM volume higher for the
#: same loudness in the car.
REF_OFFSET_MIN_DB, REF_OFFSET_MAX_DB = -24.0, 0.0


def _ref_db(volume_pct: Any, ref_offset_db: Any) -> float:
    """The volume in dB as the loudness / vol-link ramps see it:
    :func:`volume_db` plus the output mode's reference offset (≤ 0)."""
    off = max(REF_OFFSET_MIN_DB, min(REF_OFFSET_MAX_DB, _finite(ref_offset_db, 0.0)))
    return volume_db(volume_pct) + off


def loudness_amount(volume_pct: Any, ref_offset_db: Any = 0.0) -> float:
    """1.0 at low volume, fading to 0.0 towards high volume (see LOUDNESS_*).

    ``ref_offset_db`` (≤ 0, the output profile's ``volume_ref_offset_db``)
    shifts the volume the ramp sees: in the JVC (AUX) mode the BCM plays
    ~12 dB higher for the same loudness in the car, and without the shift
    loudness would fade out completely at normal listening levels."""
    return _ramp(_ref_db(volume_pct, ref_offset_db), LOUDNESS_ZERO_DB, LOUDNESS_FULL_DB)


def vol_link_amount(volume_pct: Any, ref_offset_db: Any = 0.0) -> float:
    """0.0 at low volume, rising to 1.0 towards high volume (see VOL_LINK_*;
    ``ref_offset_db`` as in :func:`loudness_amount`)."""
    return _ramp(_ref_db(volume_pct, ref_offset_db), VOL_LINK_START_DB, VOL_LINK_FULL_DB)


def _quant(db: float) -> float:
    return round(db / FX_QUANT_DB) * FX_QUANT_DB


def effect_gains(settings: dict[str, Any], volume_pct: Any,
                 ref_offset_db: Any = 0.0) -> dict[str, float]:
    """dB of the three effect nodes of the stereo bus for a volume.

    ``settings``: loudness (0..2), bass_boost (0..5), vol_link (bool),
    sound_response (0..3) — validated here again. Returns ``low_db`` (80 Hz
    shelf, capped at FX_LOW_MAX_DB), ``mid_db`` (2.5 kHz peak), ``high_db``
    (8 kHz shelf, capped at FX_HIGH_MAX_DB), all quantised to FX_QUANT_DB,
    plus the loudness / vol-link amounts (0..1) for diagnostics.

    ``ref_offset_db``: the output mode's reference offset, used ONLY by the
    loudness / vol-link ramps (see :func:`loudness_amount`); the preamp and
    the limiter always work with the true digital level.
    """
    s = settings if isinstance(settings, dict) else {}
    loud = _clamp_int(s.get("loudness"), 0, LOUDNESS_MAX, 0)
    boost = _clamp_int(s.get("bass_boost"), 0, BASS_BOOST_MAX, 0)
    resp = _clamp_int(s.get("sound_response"), 0, SOUND_RESPONSE_MAX, 0)
    vlink = s.get("vol_link") is True
    la = loudness_amount(volume_pct, ref_offset_db) if loud else 0.0
    va = vol_link_amount(volume_pct, ref_offset_db) if vlink else 0.0
    low = (BASS_BOOST_DB[boost] + LOUDNESS_DB[loud][0] * la + VOL_LINK_DB[0] * va
           + SOUND_RESPONSE_DB[resp][0])
    high = LOUDNESS_DB[loud][1] * la + VOL_LINK_DB[1] * va
    mid = SOUND_RESPONSE_DB[resp][1]
    return {
        "low_db": min(FX_LOW_MAX_DB, _quant(low)),
        "mid_db": min(FX_MID_MAX_DB, _quant(mid)),
        "high_db": min(FX_HIGH_MAX_DB, _quant(high)),
        "loudness_amount": la,
        "vol_link_amount": va,
    }


def sound_lift_db(level: Any) -> tuple[float, float]:
    """(presence dB at 4 kHz, dip dB at 500 Hz) of a SOUND LIFT level."""
    presence, dip = SOUND_LIFT_DB[valid_choice(level, SOUND_LIFT_LEVELS, "off")]
    return min(LIFT_MAX_BOOST_DB, presence), max(LIFT_MAX_CUT_DB, dip)


def space_params(level: Any) -> dict[str, float]:
    """``{"side": s, "comp": 1.0}`` of a SPACE ENHANCE level (off = 0 / 1).

    ``comp`` is the gain of the direct path and of the added side signal in
    the widened-front mixer: always unity (see SPACE_SIDE_GAIN)."""
    s = SPACE_SIDE_GAIN[valid_choice(level, SPACE_LEVELS, "off")]
    return {"side": s, "comp": 1.0}


def space_overshoot_db(level: Any) -> float:
    """Worst-case level rise of the widened front (pure anti-phase content:
    L - R = 2L, so FL = L * (1 + 2s))."""
    s = SPACE_SIDE_GAIN[valid_choice(level, SPACE_LEVELS, "off")]
    return 20.0 * math.log10(1.0 + 2.0 * s)


# ── preamp headroom ─────────────────────────────────────────────────────────
#
# Boosting anything in a float graph is fine until the result goes to the
# card: there it is clipped at 0 dBFS. A mastered track already peaks near
# 0 dBFS, so every positive EQ / effect gain must be paid for by turning the
# signal down BEFORE the boost — that is the preamp at the very start of the
# chain.
#
# 1. The chain PEAK: the largest gain of the whole chain over frequency. The
#    magnitude response of the actual biquads (RBJ formulas as in PipeWire,
#    at 48 kHz) is evaluated on a log grid and the highest point taken —
#    summing band gains would wildly over-estimate overlapping bands, taking
#    the largest band would under-estimate them. It is computed per OUTPUT
#    PAIR: front = stereo bus + sound lift (+ space-enhance overshoot) + the
#    front high-passes; rear = stereo bus + the rear 7 kHz shelf + the rear
#    high-passes (the high-passes matter: a bass boost that peaks at 30 Hz
#    is mostly removed by an 80 Hz HPF and must not cost output level). The
#    peak is rounded UP to 0.5 dB (:func:`headroom_db`) so it does not
#    jitter.
# 2. The VOLUME: ``wpctl set-volume`` on bcm_eq_sink is applied in the
#    capture side of the filter-chain, BEFORE the graph. At 25 % the signal
#    entering the graph is already -36 dB down and nothing can clip, so the
#    preamp only takes away what would exceed 0 dBFS at the CURRENT volume
#    (and with the current per-source adjust, which acts in the same place):
#    :func:`preamp_attenuation_db`. That is what keeps LOUDNESS from
#    defeating itself (a -7 dB preamp against its +7 dB bass shelf at low
#    volume) and keeps any effect from making the car quieter. Near the top
#    of the volume range the preamp therefore follows the volume: past the
#    point where the chain would clip, turning up no longer raises the level
#    (the output stays at the 0 dBFS limit instead of clipping).
#
# The preamp is ONE flat gain in front of the EQ: it never changes the
# shape of the curve, only its level. A +5 dB band is always 5 dB above the
# rest (tests: TestGraphResponse). Near full volume, though, it cannot be
# louder than flat without clipping, so there the EQ lowers everything else
# instead — the UI says so next to the preamp value. Above 16 kHz the
# response counts with a reduced weight (HEADROOM_AIR_ALLOWANCE_DB), and the
# EQ's shelves use the non-ringing S = 1 shape, so no level is given away
# for overshoot nobody hears.
#
# Timing: when the volume RISES, the controller sends the new preamp at once
# (timer thread, no debounce) computed for the larger of the effect gains
# already in the graph and the new ones, so the short window before the
# debounced shelf update cannot clip either.

HEADROOM_FS = 48000.0
HEADROOM_STEP_DB = 0.5
#: Cap of the settings headroom. The largest reachable chain peak (all ten
#: bands at +12, effects at their caps, sound lift high, space large with
#: its anti-phase worst case) is about 28.6 dB (checked by the tests), so
#: 32 dB covers every combination.
HEADROOM_MAX_DB = 32.0
#: Largest fixed EQ headroom reserve of an output profile
#: (``audio.output_profiles.<mode>.eq_headroom_db``, see "EQ headroom
#: reserve" below).
EQ_RESERVE_MAX_DB = 12.0
#: Largest preamp attenuation: the settings headroom plus the largest
#: positive per-source adjust that it may have to cancel, plus the largest
#: fixed reserve.
PREAMP_MAX_ATTEN_DB = HEADROOM_MAX_DB + float(VOLUME_ADJUST_MAX_DB) + EQ_RESERVE_MAX_DB
#: Resolution of the volume-dependent attenuation (rounded UP): small enough
#: that turning up never makes it audibly quieter, coarse enough not to
#: re-send float noise.
PREAMP_STEP_DB = 0.1
#: Upper end of the full-weight headroom grid. Above the top EQ band
#: (16 kHz) a high shelf keeps rising towards its full gain, but music
#: carries far less energy there (cymbal "air" sits 20-30 dB below the bass
#: and vocal peaks) and the door tweeters hardly reproduce it. Counting
#: 16-20 kHz at full weight made the preamp take up to ~2 dB of level away
#: from EVERY frequency for gain nobody can hear (owner's report: "the EQ
#: only makes it quieter").
HEADROOM_F_MAX_HZ = 16000.0
#: ... but ignoring 16-20 kHz entirely let a CUSTOM treble boost through
#: uncounted (+12 dB at 16 kHz is +11.3 dB at 20 kHz but only +6 dB at
#: 16 kHz). The grid therefore still runs to 20 kHz, and above
#: HEADROOM_F_MAX_HZ the response counts minus this allowance: content up
#: there is assumed to be at least this far below the full-scale peaks. For
#: every JVC preset (effects at their caps included) the 16-20 kHz excess is
#: ≤ ~1.3 dB, well inside it, so the presets keep their level; a custom
#: boost of more than ~6 dB above 16 kHz is counted again. A full-scale
#: test tone above 16 kHz with a large treble boost can still clip at the
#: top of the volume range — by design (tests: TestHeadroom).
HEADROOM_AIR_ALLOWANCE_DB = 6.0
_GRID_POINTS = 72
#: 20 Hz .. 20 kHz, log spaced, plus every centre frequency used. Points
#: above HEADROOM_F_MAX_HZ get HEADROOM_AIR_ALLOWANCE_DB subtracted.
_GRID = sorted(set(
    [20.0 * (1000.0 ** (i / (_GRID_POINTS - 1))) for i in range(_GRID_POINTS)]
    + [31.0, 62.0, 80.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 2500.0, 4000.0,
       8000.0, 16000.0]))
#: (frequency, dB subtracted from the chain response there) for every grid point.
_GRID_WEIGHTED = [(f, HEADROOM_AIR_ALLOWANCE_DB if f > HEADROOM_F_MAX_HZ + 1e-6 else 0.0)
                  for f in _GRID]
#: Kinds whose response does not depend on a gain (never skipped at 0 dB).
_GAINLESS_KINDS = ("highpass",)


def _biquad(kind: str, f0: float, q: float, gain_db: float) -> tuple:
    """Normalised RBJ coefficients (b0, b1, b2, a1, a2) as PipeWire 1.4.

    ``highpass`` ignores the gain; its Q <= 0 is the Butterworth 1/sqrt(2)
    (what HPF_Q = 0 means on every release, see the module docstring).
    """
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * f0 / HEADROOM_FS
    cw, sw = math.cos(w0), math.sin(w0)
    q = q if q > 0 else 0.7071067811865476
    alpha = sw / (2.0 * q)
    if kind == "peaking":
        b0, b1, b2 = 1 + alpha * a, -2 * cw, 1 - alpha * a
        a0, a1, a2 = 1 + alpha / a, -2 * cw, 1 - alpha / a
    elif kind == "lowshelf":
        k2 = 2 * math.sqrt(a) * alpha
        b0 = a * ((a + 1) - (a - 1) * cw + k2)
        b1 = 2 * a * ((a - 1) - (a + 1) * cw)
        b2 = a * ((a + 1) - (a - 1) * cw - k2)
        a0 = (a + 1) + (a - 1) * cw + k2
        a1 = -2 * ((a - 1) + (a + 1) * cw)
        a2 = (a + 1) + (a - 1) * cw - k2
    elif kind == "highshelf":
        k2 = 2 * math.sqrt(a) * alpha
        b0 = a * ((a + 1) + (a - 1) * cw + k2)
        b1 = -2 * a * ((a - 1) + (a + 1) * cw)
        b2 = a * ((a + 1) + (a - 1) * cw - k2)
        a0 = (a + 1) - (a - 1) * cw + k2
        a1 = 2 * ((a - 1) - (a + 1) * cw)
        a2 = (a + 1) - (a - 1) * cw - k2
    elif kind == "highpass":
        b0 = (1 + cw) / 2
        b1 = -(1 + cw)
        b2 = (1 + cw) / 2
        a0, a1, a2 = 1 + alpha, -2 * cw, 1 - alpha
    else:
        raise ValueError(kind)
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def _response_db(filters: list[tuple[str, float, float, float]], freq: float) -> float:
    """Summed magnitude (dB) of a chain of (kind, f0, Q, gain dB) at ``freq``."""
    total = 0.0
    z1 = cmath.exp(-1j * 2.0 * math.pi * freq / HEADROOM_FS)
    z2 = z1 * z1
    for kind, f0, q, g in filters:
        if g == 0.0 and kind not in _GAINLESS_KINDS:
            continue
        b0, b1, b2, a1, a2 = _biquad(kind, f0, q, g)
        h = (b0 + b1 * z1 + b2 * z2) / (1 + a1 * z1 + a2 * z2)
        total += 20.0 * math.log10(max(abs(h), 1e-9))
    return total


def eq_filters(band_gains: list[float], freqs: list[float], q: float = EQ_PEAK_Q,
               shelf_q: float = EQ_SHELF_Q) -> list[tuple]:
    """The 10-band EQ as filter tuples (31 Hz low shelf, peaks, 16 kHz high
    shelf) — the same Q values the graph renders (pipewire_ctrl._eq_nodes)."""
    out = []
    last = len(freqs) - 1
    for i, f in enumerate(freqs):
        g = _finite(band_gains[i] if i < len(band_gains) else 0.0, 0.0)
        kind = "lowshelf" if i == 0 else "highshelf" if i == last else "peaking"
        out.append((kind, float(f), q if kind == "peaking" else shelf_q, g))
    return out


def hpf_filters(freq_hz: Any, slope: Any) -> list[tuple]:
    """The two cascaded high-passes of one output pair as filter tuples."""
    a, b = hpf_node_freqs(freq_hz, slope)
    return [("highpass", a, HPF_Q, 0.0), ("highpass", b, HPF_Q, 0.0)]


def chain_peak_db(stereo: list[tuple], front: list[tuple], front_extra_db: float = 0.0,
                  rear: Optional[list[tuple]] = None) -> float:
    """Highest gain (dB) at any output: the bus + front stages (+ the
    front-only overshoot), and the bus + rear stages when ``rear`` is given.

    Without ``rear`` the bare bus counts as well (callers that do not model
    the outputs, e.g. the tests of single filters)."""
    peak = -120.0
    for f, allowance in _GRID_WEIGHTED:
        bus = _response_db(stereo, f) - allowance
        peak = max(peak, bus + _response_db(front, f) + front_extra_db)
        if rear is None:
            peak = max(peak, bus)
        else:
            peak = max(peak, bus + _response_db(rear, f))
    return peak


def headroom_db(peak_db: float) -> float:
    """Settings headroom for a chain peak: ≥ 0, rounded UP to 0.5 dB, capped."""
    peak = _finite(peak_db, 0.0)
    if peak <= 1e-6:
        return 0.0
    steps = math.ceil(peak / HEADROOM_STEP_DB - 1e-9)
    return min(HEADROOM_MAX_DB, steps * HEADROOM_STEP_DB)


def valid_eq_reserve(value: Any) -> float:
    """``eq_headroom_db`` of an output profile clamped to
    0..EQ_RESERVE_MAX_DB; 0 for garbage (bool, strings, NaN) — garbage
    never makes the car quieter."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return max(0.0, min(EQ_RESERVE_MAX_DB, _finite(value, 0.0)))


def preamp_attenuation_db(peak_db: Any, volume_pct: Any, adjust_db: Any = 0.0,
                          drive_db: Any = 0.0, reserve_db: Any = 0.0) -> float:
    """Attenuation (dB, ≥ 0) the preamp needs so nothing exceeds 0 dBFS.

    The signal entering the graph is at ``volume_db(volume) + adjust``
    (both applied before the boosts), the chain adds at most
    ``headroom_db(peak)``; only the part above 0 dB is taken away. Rounded
    UP to PREAMP_STEP_DB, capped at PREAMP_MAX_ATTEN_DB.

    ``drive_db`` (0..LIMITER_DRIVE_MAX_DB): with the peak limiter at the
    end of the graph (see "peak limiter" below) the preamp lets this much
    of the boost through on purpose — the limiter catches those peaks at
    LIMITER_CEILING_DB instead of the whole signal being turned down. 0 =
    without the limiter, exactly the old behaviour.

    ``reserve_db`` (0..EQ_RESERVE_MAX_DB, the output profile's
    ``eq_headroom_db``, see "EQ headroom reserve" below): a FIXED part of
    the attenuation, the same for every EQ curve and every volume. Boosts
    up to ``reserve + drive`` are then never paid for by turning the rest
    down, even at full volume; only what goes beyond is (the old rule on
    top of the reserve). 0 = exactly the old behaviour. A cut never lowers
    the attenuation below the reserve, so a cut is never "compensated"
    upward either.
    """
    adj = max(float(VOLUME_ADJUST_MIN_DB),
              min(float(VOLUME_ADJUST_MAX_DB), _finite(adjust_db, 0.0)))
    drive = max(0.0, min(LIMITER_DRIVE_MAX_DB, _finite(drive_db, 0.0)))
    reserve = valid_eq_reserve(reserve_db)
    need = headroom_db(peak_db) + volume_db(volume_pct) + adj - drive - reserve
    if need <= 1e-6:
        return reserve
    steps = math.ceil(need / PREAMP_STEP_DB - 1e-6)
    return min(PREAMP_MAX_ATTEN_DB, reserve + steps * PREAMP_STEP_DB)


# ── peak limiter ────────────────────────────────────────────────────────────
#
# PipeWire's filter-chain has no builtin compressor / limiter (only a hard
# ``clamp``), so the optional limiter at the very end of the graph is the
# LADSPA "Fast Lookahead limiter" of swh-plugins (pipewire_ctrl: probe,
# rendering, fallback). It is stereo-linked, 5 ms lookahead, and holds the
# sample peaks at LIMITER_CEILING_DB. What it buys: the preamp may leave
# LIMITER_DRIVE_DB of the boost un-paid (``drive_db`` above), so near the
# top of the volume range a bass boost or a preset is still heard as a
# CHANGE of the sound instead of "everything else got quieter"; the rare
# peaks above the ceiling are reduced by the limiter for a few ms only.
# Without the plugin everything stays exactly as before (drive 0).

#: Output ceiling of the limiter (dBFS). -1 dB also covers the ~0.5 dB a
#: sample-peak limiter may miss between samples (it is not true-peak) and a
#: 0 dBFS master at full volume.
LIMITER_CEILING_DB = -1.0
#: Release time (s): short enough not to duck the next beat, long enough
#: not to distort the bass (a 50 Hz period is 20 ms).
LIMITER_RELEASE_S = 0.2
#: Boost (dB) the preamp leaves to the limiter (config
#: ``audio.limiter_drive_db``, 0..LIMITER_DRIVE_MAX_DB). 4 dB = a bass
#: boost of +4..+5 dB is audible as such at full volume; more drive means
#: more audible pumping on dense masters. 0 = the limiter is a safety net
#: only.
LIMITER_DRIVE_DB = 4.0
LIMITER_DRIVE_MAX_DB = 6.0


def valid_limiter_drive(value: Any) -> float:
    """``audio.limiter_drive_db`` clamped to 0..LIMITER_DRIVE_MAX_DB;
    LIMITER_DRIVE_DB for garbage (bool, strings, NaN)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return LIMITER_DRIVE_DB
    v = _finite(value, LIMITER_DRIVE_DB)
    return max(0.0, min(LIMITER_DRIVE_MAX_DB, v))


# ── EQ headroom reserve (output profile ``eq_headroom_db``) ─────────────────
#
# OPTIONAL, off by default in every profile (0 dB). What it does and — as
# important — what it does NOT do:
#
# * The preamp and the limiter both act on the whole band, so the TILT a
#   band creates (bass against mids) is always the band gain, with or
#   without a reserve. The reserve cannot make an "inaudible" EQ audible;
#   an EQ that changes nothing is a routing matter (music reaching the
#   card past bcm_eq_sink, or the phone playing to the JVC over its own
#   Bluetooth) — see PipeWireController._check_routing and docs § 14.3.
# * What it changes is the overall LEVEL when a curve changes. Without it,
#   near the top of the knob (JVC mode runs BCM at 60-100 %), a boost is
#   paid for by turning everything down: +6 dB at 62 Hz at 100 % = the bass
#   ~+3 dB, 1 kHz ~-2.6 dB (with the limiter, a kick-heavy master) — the
#   same ~6 dB tilt, but heard as "the EQ makes it quieter". A fixed
#   reserve keeps the flat reference ``reserve`` dB lower so boosts up to
#   reserve + limiter drive leave the rest where it is, and the limiter
#   works less hard on the boosted bass.
#
# Cost: the whole output is ``reserve`` dB quieter (the JVC is then set
# that much higher, its hiss / an alternator whine come that much closer
# to the music). It is exactly the same as running BCM's knob ``reserve``
# dB lower, so it is a loudness-compensation preference, not a fix — hence
# 0 by default; ``audio.output_profiles.jvc_aux.eq_headroom_db: 6`` in
# config/local.yaml turns it on (docs § 14.4). Clipping safety is the same
# either way: beyond the reserve the volume-aware rule and the limiter
# take over.

#: Preamp gain range (linear): the mixer allows 0..10; +6 dB is the largest
#: per-source boost (VOLUME_ADJUST_MAX_DB).
PREAMP_MAX_LIN = 10.0 ** (VOLUME_ADJUST_MAX_DB / 20.0)


def preamp_gain(attenuation: Any, adjust_db: Any) -> float:
    """Linear preamp gain: per-source adjust - attenuation (anti-clipping).

    ``attenuation`` comes from :func:`preamp_attenuation_db`, which already
    counts the adjust: a positive adjust (a quiet source) raises the level
    only as far as the chain still stays below 0 dBFS at the current volume
    — at full volume with boosts it is cancelled, it never clips.
    """
    h = max(0.0, min(PREAMP_MAX_ATTEN_DB, _finite(attenuation, 0.0)))
    adj = max(float(VOLUME_ADJUST_MIN_DB),
              min(float(VOLUME_ADJUST_MAX_DB), _finite(adjust_db, 0.0)))
    return min(PREAMP_MAX_LIN, 10.0 ** ((adj - h) / 20.0))
