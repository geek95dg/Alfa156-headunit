"""PipeWire control interface — pick the output, unmute it, manage EQ profiles.

Uses pw-dump / pw-cli / wpctl command-line tools to control PipeWire. There is
no per-platform branching here: the same code runs on x86 and OPi, and which
device the sound comes out of is decided by ``audio.sink`` in the config.

Startup order matters and is deliberate (v8.5.3):

  1. pick a hardware sink   — ``audio.sink: auto`` prefers the analog output
                              and explicitly avoids HDMI
  2. make it the default, unmute it, set ``audio.hw_volume``
  3. only then bring up the EQ filter-chain, with its playback side **pinned**
     to that sink via ``target.object``
  4. make the EQ sink the default so apps land on it

Before v8.5.3 step 1-2 did not exist and step 3 had no pin. The only place
that ever wrote a default sink pointed it at the EQ chain, so a manual
``wpctl set-default <analog>`` was undone 0.3-3 s after BCM started, and on a
machine with HDMI connected the chain would happily play into HDMI. Nothing
ever unmuted anything, so a freshly installed Realtek with Auto-Mute Mode on
stayed silent no matter what. That is what "no sound on the front jack" was.

Audio hardware chain (target build, quad):
  USB 5.1 sound card in its ``analog-surround-40`` profile (front jack =
  FL/FR, rear jack = RL/RR) → 4-channel car amplifier → 4 speakers.

``audio.channels: 4`` makes the EQ filter-chain play 4 channels with a
fader/balance gain per channel (the rear either a copy of the front or the
"ambience" matrix + delay, ``audio.rear_*``, PipeWire >= 1.0); ``audio.card_profile`` selects the card
profile before the sink is chosen (see prepare_output). ``audio.channels: 2``
is the stereo variant (any stereo DAC / on-board jack, balance only).

The amplifier is a bought unit powered straight from the starter battery on
its own fused branch, not from the buffered bus — see
docs/ZASILANIE_BUFOROWANE.md and schematics/audio_system.svg. Nothing here
depends on which amplifier it is.

Output mode (``audio.output_mode``, audio_state.py, docs § 14.4): ``tda`` is
the layout above; ``jvc_aux`` plays the stereo graph into the same card
(front jack = line into the AUX input of a JVC head unit, which has its
own volume / fader / amplifier): the fader and the time alignment are
masked, the mode-owned flat keys (channels, HPF front, startup volume …)
come from the mode's profile. :meth:`PipeWireController.set_output_mode`
switches live (one EQ child restart, no BCM restart).

Peak limiter (``audio.limiter``): the LADSPA "Fast Lookahead limiter" of
swh-plugins after the gain nodes of the DSP graph, when installed
(:func:`find_ladspa_limiter`); it lets the preamp leave a few dB of boost
to it (dsp.LIMITER_DRIVE_DB). A graph with the limiter that does not start
is retried once, then the limiter is dropped first — never the DSP stages
or the layout.
"""

import copy
import json
import math
import os
import re
import subprocess
import threading
import time
from typing import Any, Optional

from src.audio.audio_state import (
    BALANCE_MAX, BALANCE_MIN, DEFAULT_REAR_DELAY_MS, DEFAULT_REAR_WIDTH, EQ_BANDS,
    FADER_MAX, FADER_MIN, REAR_DELAY_MAX_MS, REAR_DELAY_MIN_MS, REAR_SHELF_FREQ_HZ,
    REAR_WIDTH_MAX, REAR_WIDTH_MIN, TONE_MAX, TONE_MIN, clamp_float, clamp_int,
    compute_startup_volume, default_startup_volume, effective_output_mode, eq_reserve_key,
    fader_balance_gains,
    load_dsp_settings, output_mode_changes, output_profile, parse_dsp_changes,
    rear_matrix_params, valid_output_mode, valid_rear_mode, validate_custom_gains,
    write_audio_changes,
)
from src.audio import dsp
from src.audio.ducking import DUCK_LEVELS, Priority
from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.multimedia import now_playing

log = get_logger("audio.pipewire")

# EQ preset definitions (10-band parametric): the JVC-like set (flat,
# drive_1..3, hard_rock, hip_hop, jazz, pop, rnb, classical — curves and
# their reasoning in src/audio/dsp.py), then the older names that may be
# saved in a user's local.yaml (rock, bass_boost), then "custom" = JVC
# "USER" (the API also accepts "user" for it, dsp.PRESET_ALIASES). The order
# is the order of the preset buttons.
EQ_PRESETS = {name: list(gains) for name, gains in dsp.JVC_PRESETS.items()}
EQ_PRESETS.update({name: list(gains) for name, gains in dsp.LEGACY_PRESETS.items()})
EQ_PRESETS["custom"] = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]

# Standard 10-band center frequencies (Hz)
EQ_FREQUENCIES = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]

# Where the generated filter-chain config lives (tmpfs — regenerated
# on every preset change and at audio module start).
EQ_FILTER_CONF = "/tmp/bcm_eq_filter.conf"
EQ_SINK_NAME = "bcm_eq_sink"

# Sink picking. "auto" walks these in order and takes the first match.
# HDMI is excluded outright — on the M910q it is almost always present and
# almost never what you want to hear the car through.
#
# USB comes first because that is the documented hardware chain (USB DAC ->
# RCA -> car amp). The on-board Realtek jack is the fallback, not the target:
# on the M910q it is a front headphone socket whose "Headphone" ALSA control
# ships muted at 0%, so preferring it meant "auto" picked the one output that
# needs extra coaxing to make a sound.
_SINK_PREFER = (
    r"alsa_output\.usb-.*",            # karta/DAC USB — docelowe wyjście
    r"alsa_output\..*analog-stereo",   # wbudowane wyjście analogowe (Realtek)
    r"alsa_output\..*\.analog",
    r"alsa_output\..*",
)
_SINK_EXCLUDE = re.compile(r"hdmi|displayport|iec958", re.I)

# Ile razy i jak często dopytywać o PipeWire w tle, gdy nie było go przy
# starcie modułu. 60 × 2 s ≈ 2 minuty — z zapasem na wolny autologin.
PW_BACKGROUND_ATTEMPTS = 60
PW_BACKGROUND_DELAY = 2.0

# Profil, w którym musi być podłączony telefon, żeby jego muzyka do nas
# dotarła: "audio-gateway" = telefon jest źródłem A2DP i bramką HSP/HFP, a BCM
# odbiornikiem. Obejmuje media i rozmowy naraz, więc nie wybieramy między
# muzyką a dzwonieniem.
BT_AUDIO_PROFILE = "audio-gateway"
BT_SOURCE_PREFIX = "bluez_input."
# Węzeł źródła pojawia się dopiero po przełączeniu profilu, z opóźnieniem
# zależnym od telefonu — 10 × 1 s wystarcza z zapasem.
BT_ATTACH_ATTEMPTS = 10
BT_ATTACH_DELAY = 1.0
#: The stream of BCM's own player (the kiosk's Chromium, mpv) shows up a
#: moment after "playing": how often / how long to look for it.
OWN_STREAM_ATTEMPTS = 8
OWN_STREAM_DELAY = 1.0
# Po bt.call_state=active węzły SCO pojawiają się z opóźnieniem — tyle czekamy
# na nie, zanim zgłosimy w logu, że rozmowa nie jest podłączona.
CALL_ROUTE_WAIT_S = 3.0


#: Output channel order of the quad graph; also the order of the gain nodes.
QUAD_POSITIONS = ("FL", "FR", "RL", "RR")
#: Gain node per output channel inside the filter graph (builtin ``mixer``,
#: one input used, control ``"Gain 1"``). Live-updated with pw-cli set-param.
GAIN_NODES = {"fl": "g_fl", "fr": "g_fr", "rl": "g_rl", "rr": "g_rr"}
#: Control of the gain nodes. The builtin ``mixer`` and its ``"Gain N"``
#: controls exist unchanged in every PipeWire release from 0.3.60 on (the
#: minimum this graph is written for); the newer ``linear``/``Mult`` builtin
#: is not used on purpose, older Debian/Ubuntu PipeWire builds lack it.
GAIN_CONTROL = "Gain 1"

# Rear ambience matrix (quad graph only, see _build_filter_chain_conf and
# audio_state.rear_matrix_params). Per rear channel:
#   own EQ side -> mx_rX "In 1" (Gain 1 = own)
#   other EQ side -> inv_Y (builtin invert) -> mx_rX "In 2" (Gain 2 = cross)
#   mx_rX -> hc_rX (bq_highshelf) -> dl_rX (builtin delay) -> g_rX (fader)
# The builtin mixer's gains are 0..10 in every PipeWire release (no negative
# gain), hence the separate invert node; "invert" only exists from PipeWire
# 1.0 on — older builds get the plain mirror graph (see REAR_MATRIX_MIN_PW).
#: Matrix mixer node per rear channel; its "Gain 1" / "Gain 2" are live.
REAR_MIX_NODES = {"rl": "mx_rl", "rr": "mx_rr"}
#: Inverted copy of each EQ side ("inv_l" = -L feeds the RIGHT rear mixer).
REAR_INV_NODES = {"L": "inv_l", "R": "inv_r"}
#: Rear high-shelf (live "Gain", dB) and delay (live "Delay (s)") nodes.
REAR_SHELF_NODES = {"rl": "hc_rl", "rr": "hc_rr"}
REAR_DELAY_NODES = {"rl": "dl_rl", "rr": "dl_rr"}
#: Control name of the builtin delay (identical in 0.3.65, 1.0.x and 1.4.x).
DELAY_CONTROL = "Delay (s)"
#: Delay line length. The plugin allocates max-delay * rate samples once at
#: start; a value above it would be clamped silently, so it is a bit more
#: than the largest delay the UI allows (30 ms).
REAR_MAX_DELAY_S = 0.05
#: Q of the rear high-shelf (gentle, no overshoot around the corner).
REAR_SHELF_Q = 0.7
#: First PipeWire release whose filter-chain has the builtin "invert".
REAR_MATRIX_MIN_PW = (1, 0, 0)
#: Controls that depend on the volume / the active source (preamp: headroom
#: and source adjust; effect shelves: loudness / vol-link) plus the DTA
#: delays (a distance knob turned 1 cm at a time): re-sent by the debounced
#: update, and only when their value changed.
_DYNAMIC_PREFIXES = ("pre_", "fxl_", "fxh_", "td_")
#: Debounce of that update after the last volume / source / distance change
#: (seconds).
DYNAMIC_DELAY_S = 0.3
#: ... but never later than this after the first unsent change. Long on
#: purpose: every changed shelf gain resets a biquad (a pop, see
#: src/audio/dsp.py), so the shelves should follow the knob once it rests,
#: not while it turns. The preamp does not wait for this when the volume
#: rises (see _schedule_preamp_now).
DYNAMIC_MAX_WAIT_S = 3.0
#: Delay of the routing check (_check_routing) after the EQ sink became
#: the default / the phone was attached: WirePlumber moves the streams to
#: the new default within a moment, an A2DP stream may take a second more.
ROUTING_CHECK_DELAY_S = 4.0
#: A DSP graph that died at start is retried once with the DSP (a one-off
#: hiccup such as the USB card dropping out), the DSP_MAX_FAILS-th death
#: drops the DSP stages for the run (same layout, plain graph).
DSP_MAX_FAILS = 2

# JVC-style DSP stages (audio.dsp_enabled, see the signal chain in
# src/audio/dsp.py). Node names; every live control is listed in
# _PARAM_NAME_RE below.
#: Preamp per side (builtin mixer, "Gain 1" = -headroom + source adjust).
PREAMP_NODES = {"L": "pre_l", "R": "pre_r"}
#: Effect nodes per side: 80 Hz low shelf, 2.5 kHz peak, 8 kHz high shelf.
FX_LOW_NODES = {"L": "fxl_l", "R": "fxl_r"}
FX_MID_NODES = {"L": "fxm_l", "R": "fxm_r"}
FX_HIGH_NODES = {"L": "fxh_l", "R": "fxh_r"}
#: Space enhance (matrix graph only): side difference mixer, side high-pass,
#: widened front mixer — per front side.
SPACE_DIFF_NODES = {"L": "sd_l", "R": "sd_r"}
SPACE_HP_NODES = {"L": "sh_l", "R": "sh_r"}
SPACE_WIDE_NODES = {"L": "sw_l", "R": "sw_r"}
#: Sound lift (front only): 500 Hz dip and 4 kHz presence peak.
LIFT_DIP_NODES = {"fl": "lc_fl", "fr": "lc_fr"}
LIFT_PRESENCE_NODES = {"fl": "lp_fl", "fr": "lp_fr"}
#: Two cascaded high-passes per output channel (see dsp.hpf_node_freqs).
HPF_A_NODES = {ch: f"hpa_{ch}" for ch in ("fl", "fr", "rl", "rr")}
HPF_B_NODES = {ch: f"hpb_{ch}" for ch in ("fl", "fr", "rl", "rr")}
#: DTA delay per output channel. Separate from the rear ambience delay
#: (dl_rl / dl_rr): on the rear both run in series, so the ambience Haas
#: delay is ADDED on top of the DTA delay.
DTA_DELAY_NODES = {ch: f"td_{ch}" for ch in ("fl", "fr", "rl", "rr")}

# Peak limiter (audio.limiter, see "peak limiter" in src/audio/dsp.py): the
# LADSPA "Fast Lookahead limiter" of swh-plugins (Debian package
# swh-plugins, plugin id 1913). PipeWire's filter-chain has no builtin
# limiter or compressor (1.4: only the hard "clamp"). Stereo-linked, 5 ms
# lookahead (the same latency on the front and the rear pair, so the time
# alignment is kept). No control of it is live: _PARAM_NAME_RE stays.
#: Limiter node per output pair: front = g_fl/g_fr, rear (quad) = g_rl/g_rr.
LIMITER_NODES = {"front": "lim_f", "rear": "lim_r"}
#: LADSPA label and file of the plugin (fast_lookahead_limiter_1913.xml).
LIMITER_LABEL = "fastLookaheadLimiter"
LIMITER_PLUGIN_FILE = "fast_lookahead_limiter_1913.so"
#: Its control inputs (exact port names) and audio ports.
LIMITER_CTL_INPUT_GAIN = "Input gain (dB)"
LIMITER_CTL_LIMIT = "Limit (dB)"
LIMITER_CTL_RELEASE = "Release time (s)"
LIMITER_INPUTS = ("Input 1", "Input 2")
LIMITER_OUTPUTS = ("Output 1", "Output 2")
#: A graph WITH the limiter that died at start is retried once; the
#: LIMITER_MAX_FAILS-th death drops the limiter for the run (same layout,
#: same DSP stages) — before any DSP / matrix / quad fallback.
LIMITER_MAX_FAILS = 2
#: Where the plugin file is looked for (after LADSPA_PATH): the dirs the
#: PipeWire LADSPA loader searches plus the Debian multiarch ones.
LADSPA_DIRS = ("/usr/lib/ladspa", "/usr/lib64/ladspa", "/usr/local/lib/ladspa",
               "/usr/lib/x86_64-linux-gnu/ladspa", "/usr/lib/aarch64-linux-gnu/ladspa")
#: SPA plugin dirs. PipeWire >= 1.4 loads LADSPA through a filter-graph
#: plugin library in <spa dir>/filter-graph/; older releases have the
#: loader inside the filter-chain module (no such directory).
SPA_PLUGIN_DIRS = ("/usr/lib/x86_64-linux-gnu/spa-0.2", "/usr/lib/aarch64-linux-gnu/spa-0.2",
                   "/usr/lib/spa-0.2", "/usr/lib64/spa-0.2")
FILTER_GRAPH_LADSPA = "libspa-filter-graph-plugin-ladspa.so"
#: The plugin path goes into the generated config between quotes.
_SAFE_PLUGIN_PATH = re.compile(r"^[A-Za-z0-9_./+-]{1,255}$")


def find_ladspa_limiter(env: Any = None, exists: Any = os.path.exists) -> Optional[str]:
    """Absolute path of the limiter plugin when the EQ child can load it.

    ``env`` (os.environ or a dict): ``LADSPA_PATH`` entries are searched
    first, then :data:`LADSPA_DIRS`, for :data:`LIMITER_PLUGIN_FILE`.
    PipeWire >= 1.4 also needs its LADSPA filter-graph plugin: if any
    ``<spa dir>/filter-graph/`` exists (``SPA_PLUGIN_DIR`` and
    :data:`SPA_PLUGIN_DIRS`), ``libspa-filter-graph-plugin-ladspa.so`` must
    be in one of them; without such a directory (PipeWire <= 1.2) the
    plugin file alone is enough. The path must be "safe" (it goes into the
    config between quotes), else None and a warning. Cheap (a few stat
    calls): probed again at every EQ child start, so an ``apt install``
    is picked up by the next restart. ``exists`` is the seam for tests.
    """
    env = env if env is not None else {}
    try:
        ladspa_path = str(env.get("LADSPA_PATH", "") or "")
        spa_env = str(env.get("SPA_PLUGIN_DIR", "") or "")
    except Exception:
        ladspa_path, spa_env = "", ""
    dirs = [d for d in ladspa_path.split(":") if d.startswith("/")] + list(LADSPA_DIRS)
    plugin = next((os.path.join(d, LIMITER_PLUGIN_FILE) for d in dirs
                   if exists(os.path.join(d, LIMITER_PLUGIN_FILE))), None)
    if plugin is None:
        return None
    spa_dirs = [d for d in spa_env.split(":") if d.startswith("/")] + list(SPA_PLUGIN_DIRS)
    graph_dirs = [os.path.join(d, "filter-graph") for d in spa_dirs]
    present = [d for d in graph_dirs if exists(d)]
    if present and not any(exists(os.path.join(d, FILTER_GRAPH_LADSPA)) for d in present):
        return None     # PipeWire 1.4 without its LADSPA loader: cannot load it
    if not _SAFE_PLUGIN_PATH.match(plugin):
        log.warning("Limiter: unsafe plugin path refused (not put into the filter config)")
        return None
    return plugin


# Graph controls the live update may touch (see _set_graph_params) — and
# nothing else; the names go into a pw-cli argument.
_PARAM_NAME_RE = re.compile(
    r"^(eq[LR]_(10|[1-9]):Gain|g_(fl|fr|rl|rr):Gain 1"
    r"|mx_(rl|rr):Gain [12]|hc_(rl|rr):Gain|dl_(rl|rr):Delay \(s\)"
    r"|pre_[lr]:Gain 1|fx[lmh]_[lr]:Gain|s[dw]_[lr]:Gain [12]"
    r"|l[cp]_(fl|fr):Gain|hp[ab]_(fl|fr|rl|rr):Freq|td_(fl|fr|rl|rr):Delay \(s\))$")
# `pipewire --version`: "Compiled with libpipewire 1.4.2" / "Linked with ...".
_PW_LINKED_RE = re.compile(r"Linked with libpipewire\s+(\d+)\.(\d+)\.(\d+)")
_PW_ANY_VERSION_RE = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,4})\b")


#: Graph nodes each JVC-style setting changes (set_dsp sends only those;
#: the preamp always goes with them because its headroom follows the boosts).
_DSP_KEY_PREFIXES: dict[str, tuple[str, ...]] = {
    "loudness": ("fxl_", "fxh_"), "bass_boost": ("fxl_",), "vol_link": ("fxl_", "fxh_"),
    "sound_response": ("fxl_", "fxm_"), "sound_lift": ("lc_", "lp_"),
    "space_enhance": ("sd_", "sw_"),
    "hpf_front_hz": ("hpa_f", "hpb_f"), "hpf_front_slope": ("hpa_f", "hpb_f"),
    "hpf_rear_hz": ("hpa_r", "hpb_r"), "hpf_rear_slope": ("hpa_r", "hpb_r"),
    "dta_position": ("td_", "g_"), "dta_car": ("td_", "g_"),
    "dta_distances": ("td_",), "dta_gains": ("g_",), "volume_adjust": (),
    # The limiter is a topology change (a restart, see set_dsp).
    "limiter": (),
}


def _dsp_prefixes(keys: list[str]) -> tuple[str, ...]:
    out: list[str] = ["pre_"]
    for key in keys:
        for prefix in _DSP_KEY_PREFIXES.get(key, ()):
            if prefix not in out:
                out.append(prefix)
    return tuple(out)


def parse_pipewire_version(text: Any) -> Optional[tuple[int, int, int]]:
    """``(major, minor, micro)`` from ``pipewire --version`` output, or None.

    The "Linked with" line wins (that is the library the ``pipewire -c``
    child actually runs with, so the filter-chain plugins it has); otherwise
    the first x.y.z in the text ("Compiled with ..." on older builds).
    """
    if not isinstance(text, str) or not text:
        return None
    m = _PW_LINKED_RE.search(text) or _PW_ANY_VERSION_RE.search(text)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _param_range(name: str) -> tuple[float, float]:
    """Allowed value range of a (whitelisted) graph control."""
    if name.startswith(("g_", "mx_", "sd_", "sw_")):
        return 0.0, 1.0                     # attenuation-only gains
    if name.startswith("hc_"):
        return -24.0, 0.0                   # the rear shelf only cuts
    if name.startswith("dl_"):
        return 0.0, REAR_DELAY_MAX_MS / 1000.0
    if name.startswith("pre_"):
        return 0.0, dsp.PREAMP_MAX_LIN      # -inf .. +6 dB (source adjust)
    if name.startswith("fxl_"):
        return 0.0, dsp.FX_LOW_MAX_DB       # the effects only boost, capped
    if name.startswith("fxm_"):
        return 0.0, dsp.FX_MID_MAX_DB
    if name.startswith("fxh_"):
        return 0.0, dsp.FX_HIGH_MAX_DB      # fragile stock tweeters
    if name.startswith("lp_"):
        return 0.0, dsp.LIFT_MAX_BOOST_DB
    if name.startswith("lc_"):
        return dsp.LIFT_MAX_CUT_DB, 0.0
    if name.startswith("hp"):
        return dsp.HPF_THROUGH_HZ, float(max(dsp.HPF_FREQS))
    if name.startswith("td_"):
        return 0.0, dsp.DTA_DELAY_NODE_MAX_S   # the node's max-delay
    return -24.0, 24.0                      # EQ bands
# A sink name goes into the generated config between quotes — anything with
# quotes, braces or whitespace is refused rather than escaped.
_SAFE_CONF_NAME = re.compile(r"^[A-Za-z0-9_.:@+-]{1,255}$")


def _eq_label(i: int) -> str:
    if i == 0:
        return "bq_lowshelf"
    if i == len(EQ_FREQUENCIES) - 1:
        return "bq_highshelf"
    return "bq_peaking"


def _build_filter_chain_conf(gains: list[float],
                             target_sink: Optional[str] = None,
                             *, channels: int = 2,
                             channel_gains: Optional[dict[str, float]] = None,
                             rear: Optional[dict[str, float]] = None,
                             dsp_values: Optional[dict[str, float]] = None,
                             limiter: Optional[str] = None) -> str:
    """Render a PipeWire filter-chain config: 10-band EQ + per-channel gains.

    Graph (explicit per channel, never PipeWire's implicit per-channel copy):

        In FL -> eqL_1 .. eqL_10 (lowshelf 31 Hz, 8x peaking, highshelf 16 kHz)
        In FR -> eqR_1 .. eqR_10
        stereo (channels=2): eqL_10 -> g_fl -> FL,  eqR_10 -> g_fr -> FR
        quad, mirror (channels=4, rear=None):
                             eqL_10 -> g_fl -> FL and -> g_rl -> RL  (fan-out)
                             eqR_10 -> g_fr -> FR and -> g_rr -> RR
        quad, matrix (channels=4, rear={...}, PipeWire >= 1.0):
                             eqL_10 -> g_fl -> FL,  eqR_10 -> g_fr -> FR
                             eqL_10 -> mx_rl:In 1 ; eqR_10 -> inv_r -> mx_rl:In 2
                             mx_rl -> hc_rl -> dl_rl -> g_rl -> RL
                             (RR the same with the sides swapped)

    ``dsp_values`` (a dict "node:control" -> value, from
    ``PipeWireController._dsp_params``) adds the JVC-style DSP stages around
    the same EQ — preamp, effect shelves, space enhance (matrix graph only),
    sound lift, high-pass filters and DTA delays; the full signal chain is
    drawn in src/audio/dsp.py. Missing values start neutral. Without it the
    graph is exactly the one above (``audio.dsp_enabled: false``, or the
    DSP graph failed to start).

    ``limiter`` (the absolute path from :func:`find_ladspa_limiter`, DSP
    graph only): the LADSPA peak limiter after the gain nodes — ``lim_f``
    (g_fl / g_fr) and, quad, ``lim_r`` (g_rl / g_rr); the graph outputs are
    then its outputs. None = no limiter (the plain graph never has one).

    ``rear`` (from :func:`rear_matrix_params`: own / cross / shelf_db /
    delay_s) selects the matrix topology and its start values. The topology
    is the same for every width, delay and for "mirror" (own 1, cross 0,
    0 dB, 0 s), so all of them change live with ``pw-cli set-param`` — no
    restart, no dropout. Without ``rear`` (PipeWire < 1.0 has no "invert"
    node, or the matrix graph failed) the rear is the plain mirror fan-out.

    The capture side (the sink apps play into, ``bcm_eq_sink``) is ALWAYS
    2-channel FL FR: the A2DP pw-links (``_link_stereo``), the spectrum
    analyser (2-channel monitor), the voice module and the ducker see the
    same sink as before. Only the playback side becomes 4-channel
    (FL FR RL RR) in quad mode, aimed at the card's surround-40 sink.

    ``channel_gains`` (``fl``/``fr``/``rl``/``rr`` → 0..1, from
    :func:`fader_balance_gains`, times the DTA gain with the DSP) sets the
    start values of the gain nodes; they are later changed live with
    ``pw-cli set-param`` (see ``PipeWireController._set_graph_params``). In
    stereo mode the rear gains are ignored and the balance still works
    through g_fl/g_fr.

    ``target_sink`` pins the chain's playback side to a specific hardware
    sink. Without it the chain follows whatever WirePlumber currently calls
    default — which, once we then make the EQ sink itself the default, is a
    good way to end up feeding HDMI.
    """
    quad = channels == 4
    matrix = quad and isinstance(rear, dict)
    if limiter is not None and not (isinstance(limiter, str)
                                    and limiter.startswith("/")
                                    and _SAFE_PLUGIN_PATH.match(limiter)):
        log.warning("EQ: refusing an unsafe limiter plugin path in the filter config")
        limiter = None
    if not isinstance(dsp_values, dict):
        limiter = None
    if isinstance(dsp_values, dict):
        nodes, links, inputs, outputs = _dsp_graph(
            gains, quad=quad, matrix=matrix, channel_gains=channel_gains or {},
            rear=rear if matrix else None, values=dsp_values, limiter=limiter)
    else:
        nodes, links, inputs, outputs = _plain_graph(
            gains, quad=quad, matrix=matrix, channel_gains=channel_gains or {},
            rear=rear if matrix else None)
    out_positions = " ".join(QUAD_POSITIONS if quad else QUAD_POSITIONS[:2])
    nodes_s = "\n".join(nodes)
    links_s = "\n".join(links)
    # Pin the playback side to a named sink when we know which one we want.
    if target_sink and not _SAFE_CONF_NAME.match(str(target_sink)):
        log.warning("EQ: refusing unsafe target sink name in the filter config")
        target_sink = None
    target_s = (f'\n        target.object = "{target_sink}"'
                if target_sink else "")
    mode = ("quad FL FR RL RR, rear matrix" if matrix else
            "quad FL FR RL RR, rear mirror" if quad else "stereo")
    if isinstance(dsp_values, dict):
        mode += ", JVC DSP"
    if limiter:
        mode += ", limiter"
    return f"""# BCM — generated 10-band EQ, {mode} (do not edit; regenerated on change)
context.properties = {{ log.level = 0 }}

# Bez tej mapy filter-chain nie znajdzie audioconvert i sink w ogóle się nie
# pojawi — a wtedy kod ma tylko wpis w logu i cichy komputer.
context.spa-libs = {{
  audio.convert.* = audioconvert/libspa-audioconvert
  support.*       = support/libspa-support
}}

context.modules = [
  {{ name = libpipewire-module-rt
    args = {{ nice.level = -11 }}
    flags = [ ifexists nofail ] }}
  {{ name = libpipewire-module-protocol-native }}
  {{ name = libpipewire-module-client-node }}
  {{ name = libpipewire-module-adapter }}
  {{ name = libpipewire-module-filter-chain
    args = {{
      node.description = "BCM 10-band EQ"
      media.name = "BCM EQ"
      filter.graph = {{
        nodes = [
{nodes_s}
        ]
        links = [
{links_s}
        ]
        inputs = [ {inputs} ]
        outputs = [ {outputs} ]
      }}
      capture.props = {{
        node.name = "{EQ_SINK_NAME}"
        media.class = Audio/Sink
        audio.channels = 2
        audio.position = [ FL FR ]
      }}
      playback.props = {{
        node.name = "{EQ_SINK_NAME}_output"
        node.passive = true
        audio.channels = {4 if quad else 2}
        audio.position = [ {out_positions} ]{target_s}
      }}
    }}
  }}
]
"""


def _eq_nodes(gains: list[float], nodes: list[str], links: list[str]) -> None:
    """The 10-band EQ of both sides (eqL_1..10, eqR_1..10), chained."""
    for side in ("L", "R"):
        for i, freq in enumerate(EQ_FREQUENCIES):
            gain = gains[i] if i < len(gains) else 0.0
            # Peaks Q 1.4 (one octave), the two shelves Q 0.7071 (S = 1, no
            # overshoot) — the same values dsp.eq_filters models for the
            # headroom, so the preamp is computed for exactly this curve.
            q = dsp.EQ_PEAK_Q if _eq_label(i) == "bq_peaking" else dsp.EQ_SHELF_Q
            nodes.append(
                f'          {{ type = builtin name = eq{side}_{i + 1} label = {_eq_label(i)} '
                f'control = {{ "Freq" = {float(freq)} "Q" = {q} '
                f'"Gain" = {clamp_float(gain, -24.0, 24.0, 0.0)} }} }}'
            )
            if i > 0:
                links.append(
                    f'          {{ output = "eq{side}_{i}:Out" input = "eq{side}_{i + 1}:In" }}'
                )


def _rear_values(rear: dict[str, float]) -> tuple[float, float, float, float]:
    own = clamp_float(rear.get("own"), 0.0, 1.0, 1.0)
    cross = clamp_float(rear.get("cross"), 0.0, 1.0, 0.0)
    shelf = clamp_float(rear.get("shelf_db"), -24.0, 0.0, 0.0)
    delay = clamp_float(rear.get("delay_s"), 0.0, REAR_DELAY_MAX_MS / 1000.0, 0.0)
    return own, cross, shelf, delay


def _plain_graph(gains: list[float], *, quad: bool, matrix: bool,
                 channel_gains: dict[str, float], rear: Optional[dict[str, float]]):
    """Nodes / links / inputs / outputs of the graph without the DSP stages."""
    cg = channel_gains
    nodes: list[str] = []
    links: list[str] = []
    _eq_nodes(gains, nodes, links)
    last = len(EQ_FREQUENCIES)
    used = ("fl", "fr", "rl", "rr") if quad else ("fl", "fr")
    if matrix and rear is not None:
        own, cross, shelf, delay = _rear_values(rear)
        for side, inv in REAR_INV_NODES.items():
            nodes.append(f'          {{ type = builtin name = {inv} label = invert }}')
            links.append(f'          {{ output = "eq{side}_{last}:Out" input = "{inv}:In" }}')
        for ch, own_side, other_side in (("rl", "L", "R"), ("rr", "R", "L")):
            mx, hc, dl = REAR_MIX_NODES[ch], REAR_SHELF_NODES[ch], REAR_DELAY_NODES[ch]
            nodes.append(
                f'          {{ type = builtin name = {mx} label = mixer '
                f'control = {{ "Gain 1" = {own:.6f} "Gain 2" = {cross:.6f} }} }}')
            nodes.append(
                f'          {{ type = builtin name = {hc} label = bq_highshelf '
                f'control = {{ "Freq" = {REAR_SHELF_FREQ_HZ} "Q" = {REAR_SHELF_Q} '
                f'"Gain" = {shelf:.6f} }} }}')
            nodes.append(
                f'          {{ type = builtin name = {dl} label = delay '
                f'config = {{ "max-delay" = {REAR_MAX_DELAY_S} }} '
                f'control = {{ "{DELAY_CONTROL}" = {delay:.6f} }} }}')
            links.append(f'          {{ output = "eq{own_side}_{last}:Out" input = "{mx}:In 1" }}')
            links.append(
                f'          {{ output = "{REAR_INV_NODES[other_side]}:Out" input = "{mx}:In 2" }}')
            links.append(f'          {{ output = "{mx}:Out" input = "{hc}:In" }}')
            links.append(f'          {{ output = "{hc}:Out" input = "{dl}:In" }}')
    for ch in used:
        node = GAIN_NODES[ch]
        value = clamp_float(cg.get(ch, 1.0), 0.0, 1.0, 1.0)
        nodes.append(
            f'          {{ type = builtin name = {node} label = mixer '
            f'control = {{ "{GAIN_CONTROL}" = {value:.6f} }} }}'
        )
        if matrix and ch in REAR_DELAY_NODES:
            src = f"{REAR_DELAY_NODES[ch]}:Out"
        else:
            side = "L" if ch.endswith("l") else "R"
            src = f"eq{side}_{last}:Out"
        links.append(f'          {{ output = "{src}" input = "{node}:In 1" }}')
    inputs = '"eqL_1:In" "eqR_1:In"'
    outputs = " ".join(f'"{GAIN_NODES[ch]}:Out"' for ch in used)
    return nodes, links, inputs, outputs


def _dsp_graph(gains: list[float], *, quad: bool, matrix: bool,
               channel_gains: dict[str, float], rear: Optional[dict[str, float]],
               values: dict[str, float], limiter: Optional[str] = None):
    """Nodes / links / inputs / outputs of the graph WITH the DSP stages.

    The signal chain and the reasoning behind every stage are in
    src/audio/dsp.py. Every control that a setting changes is a live
    control (``_PARAM_NAME_RE``); the frequencies / Q that never change are
    constants here. Each input port gets exactly one link.
    """
    nodes: list[str] = []
    links: list[str] = []

    def val(name: str, default: float) -> float:
        lo, hi = _param_range(name)
        return clamp_float(values.get(name, default), lo, hi, default)

    def node(name: str, label: str, controls: str = "", config: str = "") -> None:
        cfg = f"config = {{ {config} }} " if config else ""
        ctl = f"control = {{ {controls} }} " if controls else ""
        nodes.append(f"          {{ type = builtin name = {name} label = {label} {cfg}{ctl}}}")

    def link(out: str, inp: str) -> None:
        links.append(f'          {{ output = "{out}" input = "{inp}" }}')

    def bq(name: str, label: str, freq: float, q: float, gain: float = 0.0) -> None:
        node(name, label, f'"Freq" = {float(freq)} "Q" = {float(q)} "Gain" = {gain:.6f}')

    # Stereo bus: preamp -> 10-band EQ -> effect shelves / peak.
    _eq_nodes(gains, nodes, links)
    last = len(EQ_FREQUENCIES)
    bus: dict[str, str] = {}
    for side in ("L", "R"):
        pre = PREAMP_NODES[side]
        node(pre, "mixer", f'"Gain 1" = {val(f"{pre}:Gain 1", 1.0):.6f}')
        link(f"{pre}:Out", f"eq{side}_1:In")
        lo, mid, hi = FX_LOW_NODES[side], FX_MID_NODES[side], FX_HIGH_NODES[side]
        bq(lo, "bq_lowshelf", dsp.FX_LOW_FREQ_HZ, dsp.FX_SHELF_Q, val(f"{lo}:Gain", 0.0))
        bq(mid, "bq_peaking", dsp.FX_MID_FREQ_HZ, dsp.FX_MID_Q, val(f"{mid}:Gain", 0.0))
        bq(hi, "bq_highshelf", dsp.FX_HIGH_FREQ_HZ, dsp.FX_SHELF_Q, val(f"{hi}:Gain", 0.0))
        link(f"eq{side}_{last}:Out", f"{lo}:In")
        link(f"{lo}:Out", f"{mid}:In")
        link(f"{mid}:Out", f"{hi}:In")
        bus[side] = f"{hi}:Out"

    # Where each output channel's own chain starts.
    start = {"fl": bus["L"], "fr": bus["R"], "rl": bus["L"], "rr": bus["R"]}
    if matrix and rear is not None:
        for side, inv in REAR_INV_NODES.items():
            node(inv, "invert")
            link(bus[side], f"{inv}:In")
        # Space enhance: c * (own + s * HP(own - other)) on each front side.
        for side, other in (("L", "R"), ("R", "L")):
            sd, sh, sw = SPACE_DIFF_NODES[side], SPACE_HP_NODES[side], SPACE_WIDE_NODES[side]
            node(sd, "mixer", f'"Gain 1" = {val(f"{sd}:Gain 1", 0.0):.6f} '
                              f'"Gain 2" = {val(f"{sd}:Gain 2", 0.0):.6f}')
            bq(sh, "bq_highpass", dsp.SPACE_SIDE_HPF_HZ, dsp.HPF_Q)
            node(sw, "mixer", f'"Gain 1" = {val(f"{sw}:Gain 1", 1.0):.6f} '
                              f'"Gain 2" = {val(f"{sw}:Gain 2", 1.0):.6f}')
            link(bus[side], f"{sd}:In 1")
            link(f"{REAR_INV_NODES[other]}:Out", f"{sd}:In 2")
            link(f"{sd}:Out", f"{sh}:In")
            link(bus[side], f"{sw}:In 1")
            link(f"{sh}:Out", f"{sw}:In 2")
            start["fl" if side == "L" else "fr"] = f"{sw}:Out"
        # Rear ambience matrix (as without the DSP), up to its 7 kHz shelf.
        own, cross, shelf, _delay = _rear_values(rear)
        for ch, own_side, other_side in (("rl", "L", "R"), ("rr", "R", "L")):
            mx, hc = REAR_MIX_NODES[ch], REAR_SHELF_NODES[ch]
            node(mx, "mixer", f'"Gain 1" = {own:.6f} "Gain 2" = {cross:.6f}')
            node(hc, "bq_highshelf", f'"Freq" = {REAR_SHELF_FREQ_HZ} "Q" = {REAR_SHELF_Q} '
                                     f'"Gain" = {shelf:.6f}')
            link(bus[own_side], f"{mx}:In 1")
            link(f"{REAR_INV_NODES[other_side]}:Out", f"{mx}:In 2")
            link(f"{mx}:Out", f"{hc}:In")
            start[ch] = f"{hc}:Out"

    used = ("fl", "fr", "rl", "rr") if quad else ("fl", "fr")
    for ch in used:
        chain: list[str] = []
        if ch in LIFT_DIP_NODES:
            lc, lp = LIFT_DIP_NODES[ch], LIFT_PRESENCE_NODES[ch]
            bq(lc, "bq_peaking", dsp.LIFT_DIP_HZ, dsp.LIFT_DIP_Q, val(f"{lc}:Gain", 0.0))
            bq(lp, "bq_peaking", dsp.LIFT_PRESENCE_HZ, dsp.LIFT_PRESENCE_Q,
               val(f"{lp}:Gain", 0.0))
            chain += [lc, lp]
        for hp in (HPF_A_NODES[ch], HPF_B_NODES[ch]):
            bq(hp, "bq_highpass", val(f"{hp}:Freq", dsp.HPF_THROUGH_HZ), dsp.HPF_Q)
            chain.append(hp)
        if matrix and rear is not None and ch in REAR_DELAY_NODES:
            # Ambience (Haas) delay, then the DTA delay: they add up.
            dl = REAR_DELAY_NODES[ch]
            _own, _cross, _shelf, delay = _rear_values(rear)
            node(dl, "delay", f'"{DELAY_CONTROL}" = {delay:.6f}',
                 f'"max-delay" = {REAR_MAX_DELAY_S}')
            chain.append(dl)
        td = DTA_DELAY_NODES[ch]
        node(td, "delay", f'"{DELAY_CONTROL}" = {val(f"{td}:{DELAY_CONTROL}", 0.0):.6f}',
             f'"max-delay" = {dsp.DTA_DELAY_NODE_MAX_S}')
        chain.append(td)
        g = GAIN_NODES[ch]
        value = clamp_float(channel_gains.get(ch, 1.0), 0.0, 1.0, 1.0)
        node(g, "mixer", f'"{GAIN_CONTROL}" = {value:.6f}')
        link(start[ch], f"{chain[0]}:In")
        for a, b in zip(chain, chain[1:]):
            link(f"{a}:Out", f"{b}:In")
        link(f"{chain[-1]}:Out", f"{g}:In 1")
    inputs = " ".join(f'"{PREAMP_NODES[s]}:In 1"' for s in ("L", "R"))
    outputs = " ".join(f'"{GAIN_NODES[ch]}:Out"' for ch in used)
    if limiter:
        # Peak limiter per output pair, after the gain nodes (so it also
        # holds what the fader / DTA gains leave). Front and rear are NOT
        # linked to each other: a loud front must not duck the rear; both
        # have the same 5 ms lookahead, so the DTA delays stay exact.
        pairs = [("front", ("fl", "fr"))] + ([("rear", ("rl", "rr"))] if quad else [])
        outs: list[str] = []
        for pair, chs in pairs:
            lim = LIMITER_NODES[pair]
            nodes.append(
                f'          {{ type = ladspa name = {lim} plugin = "{limiter}" '
                f'label = {LIMITER_LABEL} control = {{ '
                f'"{LIMITER_CTL_INPUT_GAIN}" = 0.0 '
                f'"{LIMITER_CTL_LIMIT}" = {dsp.LIMITER_CEILING_DB:.1f} '
                f'"{LIMITER_CTL_RELEASE}" = {dsp.LIMITER_RELEASE_S} }} }}')
            for ch, port_in, port_out in zip(chs, LIMITER_INPUTS, LIMITER_OUTPUTS):
                link(f"{GAIN_NODES[ch]}:Out", f"{lim}:{port_in}")
                outs.append(f'"{lim}:{port_out}"')
        # Output order FL FR (RL RR) as the playback positions.
        outputs = " ".join(outs)
    return nodes, links, inputs, outputs


def _pipewire_env() -> dict:
    """Build env vars so wpctl/pw-cli reach the user's PipeWire socket.

    bcm-headunit runs as root via systemd, but PipeWire/wireplumber
    live in user session 1000. Without XDG_RUNTIME_DIR pointing at
    the user's runtime dir, `wpctl status` fails with rc=1 and BCM
    falls back to simulated audio — volume/mute/sink-switch are no-ops
    until this is fixed. PIPEWIRE_RUNTIME_DIR is also honored by some
    pipewire versions; setting both is safe.
    """
    import os
    env = os.environ.copy()
    for uid in (1000, os.getuid()):
        runtime = f"/run/user/{uid}"
        if os.path.isdir(f"{runtime}/pipewire-0") or os.path.exists(
                f"{runtime}/pipewire-0"):
            env["XDG_RUNTIME_DIR"] = runtime
            env["PIPEWIRE_RUNTIME_DIR"] = runtime
            return env
    # Fallback — XDG_RUNTIME_DIR set but socket may not exist
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return env


def _pw_dump_objects(text: str) -> list[dict]:
    """Parse ``pw-dump`` output into its list of objects; [] on garbage.

    pw-dump prints one JSON array. Anything else (empty output, a
    truncated dump after a timeout, an error message) is treated as "no
    objects" rather than raised — callers then simply find nothing.
    """
    if not text or not text.strip():
        return []
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [obj for obj in data if isinstance(obj, dict)]


def _obj_props(obj: dict) -> dict:
    """``info.props`` of a pw-dump object, always a dict."""
    info = obj.get("info")
    props = info.get("props") if isinstance(info, dict) else None
    return props if isinstance(props, dict) else {}


def _parse_enum_profiles(info: Any) -> list[dict[str, Any]]:
    """The ``EnumProfile`` params of a pw-dump Device ``info`` block.

    Returns ``[{index, name, available, priority, description}]``, skipping
    entries without a name or index. Shared by the Bluetooth card handling
    below and by src/audio/mic_router.py (ALSA card output-only/duplex
    profiles), so both read the same structure the same way.
    """
    if not isinstance(info, dict):
        return []
    params = info.get("params")
    entries = params.get("EnumProfile") if isinstance(params, dict) else None
    out = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        name, index = entry.get("name"), entry.get("index")
        if not isinstance(name, str) or not isinstance(index, int) or isinstance(index, bool):
            continue
        priority = entry.get("priority", 0)
        out.append({
            "index": index,
            "name": name,
            "available": str(entry.get("available", "unknown")),
            "priority": priority if isinstance(priority, int) else 0,
            "description": str(entry.get("description", "")),
        })
    return out


#: Profile used when ``audio.card_profile`` asks for surround-40 and the card
#: does not offer it: 5.1 also drives the front and rear jacks (FL FR RL RR),
#: centre/LFE simply stay silent.
CARD_PROFILE_FALLBACK = "surround-51"


def _profile_output(name: str) -> str:
    """``output:analog-surround-40+input:analog-stereo`` -> its output part."""
    return name.split("+", 1)[0] if name.startswith("output:") else ""


def _profile_input(name: str) -> str:
    return name.split("+", 1)[1] if "+" in name else ""


def pick_card_profile(profiles: list[dict], wanted: str,
                      current: str = "") -> Optional[dict]:
    """The card profile to switch to for ``audio.card_profile`` = ``wanted``.

    * candidates: profiles whose OUTPUT part starts with ``wanted`` (so
      ``output:analog-surround-40`` also matches its ``+input:…`` duplex
      variants); ``available: no`` is never chosen;
    * none, and ``wanted`` asks for surround: profiles whose output part
      contains ``surround-51`` (5.1 also has FL FR RL RR);
    * the current profile's input part is kept when it has one (the mic may
      be on this card — the mic router later switches to output-only when
      the mic turns out to be elsewhere), otherwise output-only is preferred;
    * then the highest priority.

    Returns None when nothing matches. The caller skips the switch when the
    returned profile is the current one.
    """
    wanted = (wanted or "").strip()
    if not wanted:
        return None
    # Profiles are named "output:analog-surround-40[+input:…]"; accept the
    # value the way the sink name reads it too ("analog-surround-40").
    if not wanted.startswith(("output:", "pro-audio", "off")):
        wanted = "output:" + wanted
    usable = [p for p in profiles
              if isinstance(p, dict) and isinstance(p.get("name"), str)
              and p.get("available") != "no"]
    cands = [p for p in usable if _profile_output(p["name"]).startswith(wanted)]
    if not cands and "surround" in wanted:
        cands = [p for p in usable if CARD_PROFILE_FALLBACK in _profile_output(p["name"])]
    if not cands:
        return None
    cur_in = _profile_input(current or "")

    def rank(p: dict) -> tuple:
        p_in = _profile_input(p["name"])
        if cur_in:
            keep = 2 if p_in == cur_in else (1 if p_in else 0)
        else:
            keep = 2 if not p_in else 0
        return (keep, p.get("priority", 0), -p.get("index", 0))

    return max(cands, key=rank)


def _alsa_cards(objects: list[dict]) -> list[dict[str, Any]]:
    """ALSA ``Audio/Device`` objects of a pw-dump: ``[{id, name, profile, profiles}]``."""
    cards = []
    for obj in objects:
        if not str(obj.get("type", "")).endswith("Interface:Device"):
            continue
        oid = obj.get("id")
        if isinstance(oid, bool) or not isinstance(oid, int) or oid < 0:
            continue
        props = _obj_props(obj)
        if props.get("device.api") != "alsa" or props.get("media.class") != "Audio/Device":
            continue
        info = obj.get("info") if isinstance(obj.get("info"), dict) else {}
        params = info.get("params") if isinstance(info.get("params"), dict) else {}
        active = ""
        for entry in params.get("Profile") or []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                active = entry["name"]
                break
        cards.append({
            "id": oid,
            "name": str(props.get("device.name") or ""),
            "profile": active,
            "profiles": _parse_enum_profiles(info),
        })
    return cards


def _is_a2dp_node(props: dict) -> bool:
    """True for a Bluetooth A2DP node, False for SCO (HFP/HSP) and unknowns.

    PipeWire sets ``api.bluez5.profile`` on every bluez node (``a2dp-source``,
    ``a2dp-sink``, ``headset-audio-gateway``, ``headset-head-unit`` …). The
    factory name is the fallback for builds that do not. Anything that cannot
    be positively identified as A2DP counts as "not A2DP": linking a SCO node
    by hand next to WirePlumber's own link doubles the call audio.
    """
    profile = str(props.get("api.bluez5.profile") or "").lower()
    if profile:
        return profile.startswith("a2dp")
    factory = str(props.get("factory.name") or "").lower()
    if factory:
        return "a2dp" in factory
    return "a2dp" in str(props.get("node.name") or "").lower()


#: ``bluez5.hw-volume`` role that covers a phone playing to us. PipeWire
#: matches the list against the REMOTE device's role (bluez5-dbus.c:
#: ``transport->profile = swap_profile(UUID)``), and the phone is the A2DP
#: source. See config/wireplumber/wireplumber.conf.d/52-bcm-bt-volume.conf.
BT_HW_VOLUME_ROLE = "a2dp_source"


def bt_input_hw_volume(objects: list[dict], source: dict) -> Optional[bool]:
    """Is the A2DP ``source`` node's volume still AVRCP hardware volume?

    ``objects`` is a pw-dump, ``source`` an entry of _list_source_nodes().
    True = hardware volume is (or may be) on: setting the node's volume
    would send AVRCP SetAbsoluteVolume to the phone. False = a plain local
    software volume, safe to pin. None = cannot tell (no device found).

    Two facts from the node's bluez5 device, both must say "off":
      * ``bluez5.hw-volume`` in the device props — WirePlumber puts it there
        from the 52-bcm-bt-volume.conf rule. Missing = PipeWire's default,
        which includes the A2DP roles = on. Listed with ``a2dp_source`` = on.
      * the device's Route for this node: PipeWire adds a ``volumeStep`` to
        the route props only while the transport volume is hardware
        (bluez5-device.c, ``t_volume->active``) — catches a drop-in that is
        installed but not yet applied (phone connected before the restart).
    """
    props = source.get("props") or {}
    device_id = props.get("device.id")
    device = None
    for obj in objects:
        if str(obj.get("id")) == str(device_id) and device_id is not None:
            device = obj
            break
    if device is None:
        return None
    dev_props = _obj_props(device)
    roles = dev_props.get("bluez5.hw-volume")
    if roles is None:
        return True
    if BT_HW_VOLUME_ROLE in re.findall(r"[a-z0-9_]+", str(roles).lower()):
        return True
    profile_device = props.get("card.profile.device")
    info = device.get("info") if isinstance(device.get("info"), dict) else {}
    params = info.get("params") if isinstance(info.get("params"), dict) else {}
    for route in params.get("Route") or []:
        if not isinstance(route, dict):
            continue
        if profile_device is not None and str(route.get("device")) != str(profile_device):
            continue
        route_props = route.get("props")
        if isinstance(route_props, dict) and "volumeStep" in route_props:
            return True
    return False


def _is_sco_node(props: dict) -> bool:
    """True for a Bluetooth SCO (HFP/HSP call audio) node.

    Only bluez nodes carry ``api.bluez5.profile`` (``headset-audio-gateway``
    / ``headset-head-unit`` for SCO); the factory name
    (``api.bluez5.sco.source`` / ``.sink``) is the fallback.
    """
    profile = str(props.get("api.bluez5.profile") or "").lower()
    if profile:
        return profile.startswith("headset")
    factory = str(props.get("factory.name") or "").lower()
    return "bluez5.sco" in factory


def _call_route(objects: list[dict]) -> dict[str, Any]:
    """What WirePlumber linked for a phone call, from one pw-dump.

    With the phone as audio gateway, PipeWire exposes the call as two
    streams: the downlink (caller's voice, ``Stream/Output/Audio``, played
    like an app into the default sink) and the uplink (our microphone,
    ``Stream/Input/Audio``, recording from the default source). WirePlumber
    links both by itself. Returns ``{downlink, uplink, linked,
    downlink_peers, uplink_peers}`` with node names; ``linked`` is True only
    when both directions have at least one link.
    """
    names: dict[int, str] = {}
    sco: list[tuple[int, dict]] = []
    links: list[tuple[int, int]] = []
    for obj in objects:
        otype = str(obj.get("type", ""))
        oid = obj.get("id")
        if otype.endswith("Interface:Node") and isinstance(oid, int):
            props = _obj_props(obj)
            names[oid] = str(props.get("node.name") or oid)
            if _is_sco_node(props):
                sco.append((oid, props))
        elif otype.endswith("Interface:Link"):
            info = obj.get("info") or {}
            out_id, in_id = info.get("output-node-id"), info.get("input-node-id")
            if isinstance(out_id, int) and isinstance(in_id, int):
                links.append((out_id, in_id))

    down = up = None
    for oid, props in sco:
        mclass = str(props.get("media.class") or "")
        # Output stream / source = audio coming FROM the phone.
        if down is None and (mclass.startswith("Stream/Output") or mclass.startswith("Audio/Source")):
            down = oid
        elif up is None and (mclass.startswith("Stream/Input") or mclass.startswith("Audio/Sink")):
            up = oid
    down_peers = sorted({names.get(i, str(i)) for o, i in links if o == down}) if down is not None else []
    up_peers = sorted({names.get(o, str(o)) for o, i in links if i == up}) if up is not None else []
    return {
        "downlink": names.get(down, "") if down is not None else "",
        "uplink": names.get(up, "") if up is not None else "",
        "linked": bool(down_peers and up_peers),
        "downlink_peers": down_peers,
        "uplink_peers": up_peers,
    }


def sink_node_id(objects: list[dict], name: str) -> Optional[str]:
    """Id of the ``Audio/Sink`` node whose node.name is EXACTLY ``name``.

    Exact on purpose: the EQ child also has ``bcm_eq_sink_output`` (a
    Stream/Output/Audio). A substring match on ``wpctl status`` output could
    pick that stream's id first (the order of a link group's nodes is not
    guaranteed); ``wpctl set-default`` then refuses it (not a device node),
    the routing step gives up, tears the EQ child down and sends everything
    straight to the card — "the EQ does nothing"."""
    for obj in objects:
        if not str(obj.get("type", "")).endswith("Interface:Node"):
            continue
        oid = obj.get("id")
        if isinstance(oid, bool) or not isinstance(oid, int) or oid < 0:
            continue
        props = _obj_props(obj)
        if props.get("node.name") == name and props.get("media.class") == "Audio/Sink":
            return str(oid)
    return None


def default_sink_name(objects: list[dict]) -> Optional[str]:
    """``default.audio.sink`` (what WirePlumber really uses, not only what
    was configured) from the "default" metadata of a pw-dump; None when
    the dump has no such entry."""
    for obj in objects:
        if not str(obj.get("type", "")).endswith("Interface:Metadata"):
            continue
        # pw-dump prints a Metadata object's props at the top level (not
        # under "info" like a node's).
        props = obj.get("props") if isinstance(obj.get("props"), dict) else _obj_props(obj)
        if props.get("metadata.name") != "default":
            continue
        entries = obj.get("metadata")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("key") != "default.audio.sink":
                continue
            value = entry.get("value")
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError:
                    value = None
            if isinstance(value, dict) and isinstance(value.get("name"), str):
                return value["name"]
    return None


#: Longest list of bypassing streams reported (log, API).
EQ_BYPASS_MAX = 8
_BYPASS_LABEL_RE = re.compile(r"[^A-Za-z0-9 _.:@()+-]")


def _dump_graph(objects: list[dict]) -> tuple[dict[int, dict], list[tuple[int, int, int]]]:
    """Nodes ``{id: props}`` and links ``[(link_id, out_node, in_node)]``
    of a pw-dump (one entry per port link: a stereo pair is two links)."""
    nodes: dict[int, dict] = {}
    links: list[tuple[int, int, int]] = []
    for obj in objects:
        otype = str(obj.get("type", ""))
        oid = obj.get("id")
        if isinstance(oid, bool) or not isinstance(oid, int):
            continue
        if otype.endswith("Interface:Node"):
            nodes[oid] = _obj_props(obj)
        elif otype.endswith("Interface:Link"):
            info = obj.get("info") or {}
            out_id, in_id = info.get("output-node-id"), info.get("input-node-id")
            if (isinstance(out_id, int) and isinstance(in_id, int)
                    and not isinstance(out_id, bool) and not isinstance(in_id, bool)):
                links.append((oid, out_id, in_id))
    return nodes, links


def _is_bt_music_source(props: dict) -> bool:
    """The phone's A2DP input (``bluez_input.*``, an ``Audio/Source``):
    BCM links it into the EQ sink itself (_link_bt_sources). SCO (call
    audio) never counts — WirePlumber routes the call."""
    name = props.get("node.name")
    return (props.get("media.class") == "Audio/Source" and isinstance(name, str)
            and name.startswith(BT_SOURCE_PREFIX) and _is_a2dp_node(props)
            and not _is_sco_node(props))


def eq_bypass_streams(objects: list[dict], direct_sinks: Any) -> list[str]:
    """Music that plays STRAIGHT into ``direct_sinks`` (the hardware sink,
    or the echo canceller's reference sink while it is the EQ's target)
    instead of into ``bcm_eq_sink`` — the EQ, the effects, the preamp and
    the volume slider do not apply to it.

    Two kinds: application streams (``Stream/Output/Audio``: Android Auto,
    a player) and the phone's A2DP input (``bluez_input.*``, an
    ``Audio/Source`` — a device node, linked by BCM or, during an EQ
    restart, possibly by the session policy). The A2DP input linked to the
    card AND to the EQ sink counts too: the dry copy on the card masks the
    EQ ("I move the sliders and nothing changes").

    Left out: BCM's own nodes (``bcm_*``: the EQ output, the AEC playback,
    the voice), the spoken announcements, phone calls (SCO, media.role
    Phone / Communication — WirePlumber routes those itself). Labels are
    node.name (application.name when the name is odd), sanitised, sorted,
    at most EQ_BYPASS_MAX."""
    names = {n for n in (direct_sinks or ()) if isinstance(n, str) and n}
    if not names:
        return []
    nodes, links = _dump_graph(objects)
    targets = {oid for oid, p in nodes.items() if p.get("node.name") in names}
    found: set[str] = set()
    for _link_id, out_id, in_id in links:
        if in_id not in targets:
            continue
        props = nodes.get(out_id)
        if not props:
            continue
        if props.get("media.class") != "Stream/Output/Audio" and not _is_bt_music_source(props):
            continue
        name = props.get("node.name")
        name = name if isinstance(name, str) else ""
        if name.startswith(_INTERNAL_NODE_PREFIX) or _is_voice_node(props) or _is_sco_node(props):
            continue
        role = props.get("media.role")
        if isinstance(role, str) and role.lower() in _NO_DUCK_ROLES:
            continue
        label = name if _NODE_NAME_RE.match(name) else str(props.get("application.name") or "?")
        found.add(_BYPASS_LABEL_RE.sub("", label)[:48] or "?")
    return sorted(found)[:EQ_BYPASS_MAX]


def own_player_streams(objects: list[dict], topic: str) -> list[dict[str, Any]]:
    """Playback streams of BCM's own player ``topic``: the kiosk's Chromium
    (jw.org video) or mpv (local MP3).

    ``[{"id": "88", "name": "Chromium", "volume": 0.02, "muted": False}]`` —
    ``volume`` is the lowest channel (linear), None when PipeWire does not
    say."""
    wanted = ("chromium", "chrome") if topic == now_playing.TOPIC_VIDEO else ("mpv", "bcm-music")
    out: list[dict[str, Any]] = []
    for obj in objects:
        oid = obj.get("id")
        if not str(obj.get("type", "")).endswith("Interface:Node") \
                or isinstance(oid, bool) or not isinstance(oid, int) or oid < 0:
            continue
        props = _obj_props(obj)
        if props.get("media.class") != "Stream/Output/Audio":
            continue
        labels = " ".join(str(props.get(k) or "") for k in (
            "application.name", "application.process.binary", "node.name")).lower()
        if not any(w in labels for w in wanted):
            continue
        volume, muted = None, False
        info = obj.get("info") if isinstance(obj.get("info"), dict) else {}
        params = info.get("params") if isinstance(info.get("params"), dict) else {}
        for entry in params.get("Props") or []:
            if not isinstance(entry, dict):
                continue
            channels = [float(v) for v in entry.get("channelVolumes") or []
                        if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if channels:
                volume = min(channels)
            if entry.get("mute") is True:
                muted = True
        name = _BYPASS_LABEL_RE.sub("", str(props.get("application.name") or ""))[:48]
        out.append({"id": str(oid), "name": name or "?", "volume": volume, "muted": muted})
    return out


def bt_direct_links(objects: list[dict], direct_sinks: Any) -> list[dict[str, Any]]:
    """Links from the phone's A2DP input straight into ``direct_sinks``.

    ``[{"link_id": "123", "source": "bluez_input…", "via_eq": bool}]`` —
    ``via_eq``: the same source is ALSO linked into ``bcm_eq_sink`` (then
    the direct link is a pure dry copy and can go without a gap)."""
    names = {n for n in (direct_sinks or ()) if isinstance(n, str) and n}
    if not names:
        return []
    nodes, links = _dump_graph(objects)
    targets = {oid for oid, p in nodes.items() if p.get("node.name") in names}
    eq_ids = {oid for oid, p in nodes.items()
              if p.get("node.name") == EQ_SINK_NAME and p.get("media.class") == "Audio/Sink"}
    via_eq = {out_id for _lid, out_id, in_id in links if in_id in eq_ids}
    found = []
    for link_id, out_id, in_id in links:
        props = nodes.get(out_id)
        if in_id not in targets or not props or not _is_bt_music_source(props):
            continue
        found.append({"link_id": str(link_id), "source": str(props.get("node.name")),
                      "via_eq": out_id in via_eq})
    return found


def _as_channels(value: Any) -> int:
    """``audio.channels`` of a pw-dump node as an int (0 = unknown)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if 0 < value <= 64 else 0
    if isinstance(value, str) and value.isdigit():
        n = int(value)
        return n if 0 < n <= 64 else 0
    return 0


def _run_cmd(cmd: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    """Run a shell command and return (returncode, stdout, stderr)."""
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            env=_pipewire_env(),
        )
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return -1, "", f"Command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return -2, "", f"Command timed out: {' '.join(cmd)}"


#: Sentinel: the PipeWire version has not been probed yet.
_UNPROBED = object()
# Matrix graphs that may die at start before the run falls back to the plain
# mirror quad graph (the first death is retried with the matrix).
MATRIX_MAX_FAILS = 2


class PipeWireController:
    """Controls PipeWire audio routing and EQ.

    Wraps pw-cli, pw-link, and wpctl for audio management.
    Falls back gracefully if PipeWire is not available (x86 dev without PW).
    """

    def __init__(self, config: Any, event_bus: EventBus):
        self._config = config
        self._event_bus = event_bus
        self._available = False
        self._default_sink: Optional[str] = None
        # User settings. Saved values come back through the config (the
        # local overlay, see audio_state.AudioStateSaver); a hand-edited or
        # broken value falls back to neutral instead of crashing the module.
        preset = dsp.canonical_preset(config.get("audio.eq_preset", "flat"))
        self._current_eq: str = preset if isinstance(preset, str) and preset in EQ_PRESETS \
            else "flat"
        custom = validate_custom_gains(config.get("audio.eq_custom_gains"))
        if custom is not None:
            EQ_PRESETS["custom"] = custom
        self._bass: int = clamp_int(config.get("audio.bass", 0), TONE_MIN, TONE_MAX, 0)
        self._treble: int = clamp_int(config.get("audio.treble", 0), TONE_MIN, TONE_MAX, 0)
        # EASY EQ mid (JVC -9..+9 steps, dsp.mid_db), folded into the EQ like
        # bass / treble — works with and without the DSP stages.
        self._mid: int = clamp_int(config.get("audio.mid", 0), dsp.MID_MIN, dsp.MID_MAX, 0)
        self._fader: int = clamp_int(config.get("audio.fader", 0), FADER_MIN, FADER_MAX, 0)
        self._balance: int = clamp_int(config.get("audio.balance", 0),
                                       BALANCE_MIN, BALANCE_MAX, 0)
        # Rear of the quad graph: mirror (copy of the front) or ambience
        # (matrix + delay), see audio_state.rear_matrix_params.
        self._rear_mode: str = valid_rear_mode(config.get("audio.rear_mode"))
        self._rear_width: int = clamp_int(config.get("audio.rear_width", DEFAULT_REAR_WIDTH),
                                          REAR_WIDTH_MIN, REAR_WIDTH_MAX, DEFAULT_REAR_WIDTH)
        self._rear_delay_ms: int = clamp_int(
            config.get("audio.rear_delay_ms", DEFAULT_REAR_DELAY_MS),
            REAR_DELAY_MIN_MS, REAR_DELAY_MAX_MS, DEFAULT_REAR_DELAY_MS)
        # JVC-style DSP stages (src/audio/dsp.py): settings validated at load,
        # a garbage value in local.yaml falls back to neutral.
        self._dsp = load_dsp_settings(config)
        # audio.dsp_enabled: false = the graph without the DSP stages (kill
        # switch). _dsp_failed: the DSP graph did not start even as stereo
        # this run — the last fallback is the plain graph (see _route).
        self._dsp_enabled: bool = config.get("audio.dsp_enabled", True) is not False
        self._dsp_failed = False
        self._dsp_fail_count = 0         # DSP graphs that died at start (DSP_MAX_FAILS)
        # Output mode (audio_state.py "Output mode"): jvc_aux / tda; an
        # absent audio.output_mode is the legacy behaviour = "tda" (the tda
        # profile masks nothing). The profile's flags mask the fader / DTA
        # and shift the loudness ramps; the mode-owned flat keys (channels,
        # HPF front, …) were brought to this mode by start_audio
        # (ensure_output_mode_applied) before this constructor ran.
        self._output_mode: str = effective_output_mode(config)
        self._profile: dict[str, Any] = output_profile(config, self._output_mode)
        # Was the last switch saved to disk (for the web API)?
        self.output_mode_persisted = True
        # Re-link the phone's A2DP input once the EQ child of a mode switch
        # has its sink up (_route).
        self._attach_bt_after_route = False
        # Peak limiter (audio.limiter = self._dsp["limiter"]): the plugin
        # path (_UNPROBED until first needed, None = not installed), probed
        # again at every child start; _limiter_failed after
        # LIMITER_MAX_FAILS deaths of a graph with it (this run).
        self._limiter_drive = dsp.valid_limiter_drive(
            config.get("audio.limiter_drive_db", dsp.LIMITER_DRIVE_DB))
        self._limiter_path: Any = _UNPROBED
        self._limiter_failed = False
        self._limiter_fail_count = 0
        self._eq_running_limiter = False    # the running child has the limiter
        # Seam for the tests: the probe (never the host's files in a test).
        self._find_limiter = lambda: find_ladspa_limiter(os.environ)
        # Active music source for the per-source volume adjust (see
        # dsp.resolve_active_source); recorded in the bus callbacks, seeded
        # from the bus's last values at start (a source already playing).
        self._aa_connected = False
        self._bt_playing = False
        self._selected_source: Optional[str] = None
        # BCM's own players that own the music (now_playing.py topics).
        self._own_playing: set[str] = set()
        # ... and those really sounding now (not paused): _pin_own_player_unity.
        self._own_sounding: set[str] = set()
        # A phone call is active (HFP audio goes through bcm_eq_sink too):
        # no per-source adjust meanwhile, the caller is not a music source.
        self._call_busy = False
        # A preamp-only update is pending on the timer thread (volume rose /
        # source switched — see _schedule_preamp_now).
        self._pre_pending = False
        # Last values sent of the volume/source-dependent controls (preamp,
        # effect shelves) — the debounced update sends only what changed.
        self._dyn_sent: dict[str, float] = {}
        self._dyn_timer: Any = None
        self._dyn_deadline = 0.0
        self._dyn_first = 0.0
        self._dyn_lock = threading.Lock()
        self._timer_factory = threading.Timer      # seams for the tests
        self._clock = time.monotonic
        # Debounced persistence (audio_state.AudioStateSaver), attached by
        # start_audio. None = nothing is saved (tests, simulated audio).
        self._saver: Any = None
        # The level the user last asked for (VolumeController → set_volume).
        # _settle_levels re-applies THIS after an EQ restart, not the config.
        self._user_volume: Optional[int] = None
        self._muted = False

        # Output layout: audio.channels 4 = quad graph (FL FR RL RR) with a
        # fader, 2 = stereo graph (balance only). _quad_failed is set when the
        # 4-channel graph did not come up — from then on this run plays
        # stereo, so a PipeWire without the needed features never means
        # silence.
        self._channels_cfg: int = 4 if clamp_int(config.get("audio.channels", 2),
                                                  1, 8, 2) == 4 else 2
        self._quad_failed = False
        # Rear matrix graph: needs the builtin "invert" (PipeWire >= 1.0).
        # _pw_version is probed once (None = unknown, _UNPROBED = not yet).
        # _matrix_fail_count counts matrix graphs that died at start; the
        # first death is retried with the matrix (a one-off hiccup such as
        # the USB card dropping out must not cost ambience for the whole
        # run), the MATRIX_MAX_FAILS-th sets _matrix_failed — the next start
        # is the plain mirror quad graph (and only if THAT dies, stereo).
        # Both reset when prepare_output picks a different hardware sink.
        self._pw_version: Any = _UNPROBED
        self._matrix_failed = False
        self._matrix_fail_count = 0
        self._eq_running_matrix = False  # the running child has the matrix nodes
        self._eq_running_dsp = False     # ... and the JVC DSP stages
        self._hw_sink_channels = 0      # channel count of the chosen hw sink, 0 = unknown
        self._eq_running_channels = 0   # what the running EQ child was built with
        # Live control updates (pw-cli set-param) need the EQ node id; cached
        # per EQ child (pid) so a knob turn is one pw-cli call, not a pw-dump.
        self._eq_node_cache: tuple[Optional[int], Optional[str]] = (None, None)
        self._eq_lock = threading.RLock()
        self._eq_gen = 0                # bumped on every EQ child (re)start
        self._sleep = time.sleep        # seam for the tests (profile wait)

        # The hardware sink we decided to play through. Everything else hangs
        # off this: the EQ chain is pinned to it, unmute targets it, and if the
        # EQ fails to come up we fall back to it.
        self._hw_sink: Optional[str] = None
        self._hw_sink_id: Optional[str] = None

        # Real EQ DSP: a `pipewire -c <generated conf>` child process
        # hosting a filter-chain sink. None while PW unavailable or
        # audio.eq_dsp_enabled=false.
        self._eq_proc: Optional[subprocess.Popen] = None
        self._eq_dsp_enabled: bool = bool(config.get("audio.eq_dsp_enabled", True))
        self._stopping = False
        # Where the EQ chain's output goes instead of the hardware sink —
        # set by the mic router while echo cancellation is running (the
        # canceller needs to hear what the speakers play). None = hw sink.
        self._eq_target_override: Optional[str] = None
        # Music streams found playing straight into the card instead of the
        # EQ sink (_check_routing; status.eq_bypass for the Audio screen).
        self._eq_bypass: list[str] = []
        # Its own timer seam: the DSP timers (_timer_factory) are counted
        # and fired one by one in the tests.
        self._routing_timer_factory = threading.Timer
        # Set once _configure_output() has finished (sink chosen, unmuted,
        # levelled, EQ started). The mic router waits for it before it
        # switches a card profile, which recreates the sink under a new id.
        self.output_configured = threading.Event()

        # A phone that connects later needs its card taken out of the "off"
        # profile and wired to our sink — see attach_bt_audio().
        self._event_bus.subscribe("bt.connected", self._on_bt_connected)
        # One warning per run when the BT input cannot be pinned to 1.0
        # (52-bcm-bt-volume.conf missing, see _pin_bt_input_unity).
        self._bt_unity_warned = False
        # Last verdict of bt_input_hw_volume() for the phone's A2DP input:
        # None = not checked yet / unknown, True = AVRCP hardware volume.
        self.bt_input_hw_volume: Optional[bool] = None

        # Calls: only VERIFY what WirePlumber linked (see _check_call_route).
        # One check at a time — a flapping call state must not pile up
        # pw-dump workers.
        self._call_check_lock = threading.Lock()
        self._event_bus.subscribe("bt.call_state", self._on_call_state)

        # Which source plays (VOLUME ADJUST per source). The callbacks only
        # record and schedule; the pw-cli call runs on a timer thread.
        self._event_bus.subscribe("audio.source_changed", self._on_source_changed)
        self._event_bus.subscribe("multimedia.openauto_status", self._on_openauto_status)
        self._event_bus.subscribe("bt.media_playing", self._on_bt_media_playing)
        for topic in (now_playing.TOPIC_LOCAL, now_playing.TOPIC_VIDEO):
            self._event_bus.subscribe(topic, self._on_own_player)
        self._seed_source_state()

        self._check_availability()

    # ------------------------------------------------------------------ #
    # Availability                                                        #
    # ------------------------------------------------------------------ #

    def _check_availability(self) -> bool:
        """Probe PipeWire once. Returns True when wpctl answers."""
        rc, _, _ = _run_cmd(["wpctl", "status"])
        self._available = rc == 0
        if self._available:
            log.info("PipeWire detected and running")
            self._detect_default_sink()
        return self._available

    def wait_for_pipewire(self, attempts: int = 3, delay: float = 0.5) -> bool:
        """Retry the availability probe a few times, synchronously.

        bcm-headunit starts as root from systemd, while PipeWire lives in the
        user session. The unit does not wait for that session, so on a cold
        boot the very first probe can lose the race. Before v8.5.3 that single
        failed probe was final for the life of the process and every wpctl call
        silently became a no-op — the log line "audio control will be
        simulated" was the only hint.

        Kept short on purpose: this runs inside module startup, and a head unit
        that takes an extra 20 s to show a screen is worse than one whose sound
        arrives a few seconds late. The long wait lives in the background
        retry started by start_output().
        """
        if self._available:
            return True
        for i in range(max(1, attempts)):
            if self._check_availability():
                return True
            if i < attempts - 1:
                time.sleep(delay)
        return False

    def _detect_default_sink(self) -> None:
        """Detect the default audio sink."""
        rc, out, _ = _run_cmd(["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"])
        if rc == 0:
            # Parse sink name from output
            for line in out.splitlines():
                if "node.name" in line:
                    self._default_sink = line.split("=")[-1].strip().strip('"')
                    break
            log.info("Default sink: %s", self._default_sink)
        else:
            log.warning("Could not detect default audio sink")

    # ------------------------------------------------------------------ #
    # Sink discovery and selection                                        #
    # ------------------------------------------------------------------ #

    def list_sink_nodes(self) -> list[dict[str, str]]:
        """Enumerate Audio/Sink nodes as [{id, name, description}].

        pw-dump gives structured JSON, which beats scraping `wpctl status`:
        that output is localised, changes between versions, and only shows
        node.name when --name is supported. wpctl remains the fallback.
        """
        rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
        if rc == 0 and out.strip():
            try:
                sinks = []
                for obj in json.loads(out):
                    info = obj.get("info") or {}
                    props = info.get("props") or {}
                    if props.get("media.class") != "Audio/Sink":
                        continue
                    name = props.get("node.name")
                    if not name:
                        continue
                    sinks.append({
                        "id": str(obj.get("id", "")),
                        "name": name,
                        "description": props.get("node.description", ""),
                        # ALSA card index — needed to aim amixer at the right
                        # card. Without it the unmute pass hits card 0.
                        "card": str(props.get("alsa.card",
                                              props.get("api.alsa.card", ""))),
                        # 4 for a surround-40 sink; 0 = not reported.
                        "channels": _as_channels(props.get("audio.channels")),
                    })
                if sinks:
                    return sinks
            except (ValueError, TypeError) as e:
                log.debug("pw-dump parse failed (%s) — falling back to wpctl", e)

        # Fallback: `wpctl status --name` lists "   42. node.name  [vol: ...]"
        rc, out, _ = _run_cmd(["wpctl", "status", "--name"])
        if rc != 0:
            return []
        sinks, in_sinks = [], False
        for line in out.splitlines():
            stripped = line.strip(" │├─└*")
            if "Sinks:" in line:
                in_sinks = True
                continue
            if in_sinks and (":" in line and "Sinks:" not in line
                             and not stripped[:1].isdigit()):
                break
            m = re.match(r"(\d+)\.\s+(\S+)", stripped)
            if in_sinks and m:
                sinks.append({"id": m.group(1), "name": m.group(2),
                              "description": ""})
        return sinks

    def pick_hardware_sink(self) -> Optional[dict[str, str]]:
        """Choose the sink to play through, honouring ``audio.sink``.

        ``auto`` prefers the built-in analog output and skips HDMI outright.
        Any other value is matched against node.name as a substring, so a
        partial name from `wpctl status --name` is enough.
        """
        wanted = str(self._config.get("audio.sink", "auto") or "auto").strip()
        sinks = [s for s in self.list_sink_nodes()
                 if s["name"] != EQ_SINK_NAME]
        if not sinks:
            log.error("No hardware audio sinks found — is the codec driver loaded?")
            return None

        if wanted.lower() != "auto":
            for s in sinks:
                if wanted in s["name"]:
                    return s
            log.error(
                "audio.sink=%r matches none of the available sinks: %s — "
                "falling back to auto-detection",
                wanted, ", ".join(s["name"] for s in sinks),
            )

        usable = [s for s in sinks if not _SINK_EXCLUDE.search(s["name"])]
        for pattern in _SINK_PREFER:
            for s in usable:
                if re.match(pattern, s["name"]):
                    return s
        if usable:
            return usable[0]

        log.warning("Only HDMI-like sinks available — using %s", sinks[0]["name"])
        return sinks[0]

    def _amixer_unmute(self, card: Optional[str] = None) -> None:
        """Best-effort ALSA-level unmute of the card we actually play through.

        PipeWire's set-mute does not reach every ALSA control. A fresh Realtek
        typically ships with Auto-Mute Mode on and Headphone muted at 0%, which
        keeps the jack silent no matter what the PipeWire volume says.

        ``card`` is the ALSA card index of the chosen sink. It matters: without
        it every amixer call defaulted to card 0, so on a machine where card 0
        is a USB adapter and card 1 the on-board codec (the normal order once a
        USB card is plugged in) the codec's muted Headphone control was never
        touched — the jack stayed dead while the log claimed an unmute had run.

        Controls that do not exist on a given card fail harmlessly; that is
        expected and stays at debug level. Playback level is raised to 100%
        alongside the unmute because a control can also be "on" at 0%, which
        sounds exactly like a mute.
        """
        base = ["amixer", "-q"]
        if card:
            base += ["-c", str(card)]
        # Surround/Rear/Center/LFE: a USB 5.1 card in a surround profile has
        # separate controls for its rear (and centre/LFE) jacks; left muted,
        # the rear speakers stay silent whatever the fader says.
        for ctl in ("Master", "Headphone", "Speaker", "PCM", "Front",
                    "Surround", "Rear", "Center", "LFE"):
            rc, _, err = _run_cmd(base + ["sset", ctl, "unmute"])
            if rc != 0:
                log.debug("amixer sset %s unmute: %s", ctl, err.strip())
                continue
            rc, _, err = _run_cmd(base + ["sset", ctl, "100%"])
            if rc != 0:
                log.debug("amixer sset %s 100%%: %s", ctl, err.strip())
        _run_cmd(base + ["sset", "Auto-Mute Mode", "Disabled"])

    def ensure_card_profile(self) -> bool:
        """Put the output card into ``audio.card_profile``; True if switched.

        ``audio.card_profile`` (e.g. ``output:analog-surround-40``) is a
        prefix of the profile name; '' leaves every card alone. The card is
        the ALSA device offering such a profile — when several do, the one
        whose ``device.name`` matches ``audio.sink`` (``alsa_output.X`` ->
        ``alsa_card.X``) wins. See :func:`pick_card_profile` for the
        surround-51 fallback and for keeping a duplex ``+input`` variant.

        After a switch the card's sinks are recreated; this waits (bounded,
        ~3 s) until a sink with the new output name shows up, so the caller
        picks the NEW sink.
        """
        wanted = self._config.get("audio.card_profile", "")
        if not isinstance(wanted, str) or not wanted.strip():
            return False
        wanted = wanted.strip()
        rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
        if rc != 0:
            log.warning("audio.card_profile: pw-dump failed — profile left as is")
            return False
        cards = [c for c in _alsa_cards(_pw_dump_objects(out))
                 if pick_card_profile(c["profiles"], wanted, c["profile"]) is not None]
        if not cards:
            log.warning("audio.card_profile=%r: no sound card offers it (nor %s) — "
                        "profile left as is, output stays as the card set it",
                        wanted, CARD_PROFILE_FALLBACK)
            return False
        hint = str(self._config.get("audio.sink", "auto") or "auto").strip()
        card_hint = hint.replace("alsa_output.", "alsa_card.", 1) \
            if hint.lower() != "auto" else ""
        cards.sort(key=lambda c: (not (card_hint and card_hint in c["name"]), c["id"]))
        card = cards[0]
        target = pick_card_profile(card["profiles"], wanted, card["profile"])
        if target is None or target["name"] == card["profile"]:
            log.info("Card %d already in profile %s", card["id"], card["profile"])
            return False
        rc, _, err = _run_cmd(["wpctl", "set-profile", str(card["id"]),
                               str(target["index"])])
        if rc != 0:
            log.warning("Card %d: could not switch %s -> %s: %s", card["id"],
                        card["profile"] or "?", target["name"], err.strip())
            return False
        log.info("Card %d profile %s -> %s (audio.card_profile)", card["id"],
                 card["profile"] or "?", target["name"])
        out_part = _profile_output(target["name"]).split(":", 1)[-1]
        for _ in range(10):
            if any(out_part and s_["name"].endswith(out_part)
                   for s_ in self.list_sink_nodes()):
                break
            self._sleep(0.3)
        else:
            log.warning("No %s sink appeared after the profile switch", out_part)
        return True

    def prepare_output(self) -> Optional[str]:
        """Pick, select, unmute and level the hardware sink. Returns its name.

        This is the step that never existed before v8.5.3, which is why the
        front-panel jack stayed silent: nothing chose the analog output and
        nothing ever unmuted anything.
        """
        if not self._available:
            return None

        # Card profile first: switching it recreates the card's sinks under
        # new names/ids, so the sink is chosen only afterwards.
        try:
            self.ensure_card_profile()
        except Exception:
            log.warning("Card profile selection failed — keeping the current one",
                        exc_info=True)

        sink = self.pick_hardware_sink()
        if sink is None:
            return None

        if self._hw_sink is not None and sink["name"] != self._hw_sink:
            # Another card / output: an earlier matrix failure says nothing
            # about this one, give ambience a fresh chance.
            self._matrix_failed = False
            self._matrix_fail_count = 0
        self._hw_sink = sink["name"]
        self._hw_sink_id = sink["id"] or None
        self._hw_sink_channels = _as_channels(sink.get("channels"))
        target = self._hw_sink_id or self._hw_sink

        if self._hw_sink_id:
            rc, _, err = _run_cmd(["wpctl", "set-default", self._hw_sink_id])
            if rc != 0:
                log.error("Could not select sink %s: %s", self._hw_sink, err.strip())
            else:
                log.info("Hardware sink -> %s", self._hw_sink)

        if self._config.get("audio.force_unmute", True):
            _run_cmd(["wpctl", "set-mute", str(target), "0"])
            self._amixer_unmute(sink.get("card") or None)

        hw_vol = int(self._config.get("audio.hw_volume", 100))
        hw_vol = max(0, min(100, hw_vol))
        _run_cmd(["wpctl", "set-volume", str(target), f"{hw_vol / 100.0:.2f}"])

        self._default_sink = self._hw_sink
        self._event_bus.publish("audio.output_sink", self._hw_sink)
        return self._hw_sink

    def start_output(self) -> None:
        """Select the output and bring the EQ up; never blocks for long.

        If PipeWire is not up yet we hand the job to a background thread and
        let the rest of BCM start. The session usually appears within seconds
        of the graphical login, and audio then configures itself without a
        service restart.
        """
        if self.wait_for_pipewire():
            self._configure_output()
            return

        log.warning(
            "PipeWire not up yet — continuing startup and retrying in the "
            "background (audio stays simulated until it appears)"
        )

        def _late():
            for _ in range(PW_BACKGROUND_ATTEMPTS):
                time.sleep(PW_BACKGROUND_DELAY)
                if self._stopping:
                    return
                if self._check_availability():
                    log.info("PipeWire appeared — configuring audio output now")
                    self._configure_output()
                    return
            log.error(
                "PipeWire never appeared (%d attempts over ~%d s) — there will "
                "be no sound. Check XDG_RUNTIME_DIR for the BCM process and "
                "whether the user session with pipewire-0 is running.",
                PW_BACKGROUND_ATTEMPTS,
                int(PW_BACKGROUND_ATTEMPTS * PW_BACKGROUND_DELAY),
            )

        threading.Thread(target=_late, daemon=True,
                         name="pipewire-wait").start()

    def _configure_output(self) -> None:
        """Pick the sink and start the EQ. Safe to call once PipeWire is up."""
        try:
            self.prepare_output()
            if self._eq_dsp_enabled:
                self.apply_eq_preset(self._current_eq)
            # A phone paired before BCM started is already connected by now,
            # so do not wait for a bt.connected edge that will never come.
            self.attach_bt_audio()
        finally:
            self.output_configured.set()

    # ------------------------------------------------------------------ #
    # Bluetooth media audio (phone -> BCM speakers)                       #
    # ------------------------------------------------------------------ #

    def _on_bt_connected(self, topic: str, value: Any, timestamp: float) -> None:
        self.attach_bt_audio()

    def attach_bt_audio(self) -> None:
        """Put connected phones into the audio profile and route them to output.

        Two separate things have to be true before music started on the phone
        comes out of the car speakers, and neither happened by itself:

          1. The phone's ``bluez_card`` has to be in the ``audio-gateway``
             profile. WirePlumber leaves it at ``off`` when nothing has ever
             asked for its audio, and a card in ``off`` exposes no nodes at all
             — there is nothing to route, which reads exactly like "Bluetooth
             is connected but silent".
          2. The resulting ``bluez_input.*`` source is a device source, not an
             application stream, so the session policy does not necessarily
             link it anywhere. We link it to the EQ sink ourselves, which puts
             phone audio under the same volume slider and EQ as everything else.

        Runs on a worker thread: it polls for the source node to appear, and
        this is called straight from an event-bus callback.
        """
        if not self._available:
            return
        threading.Thread(target=self._attach_bt_audio_worker, daemon=True,
                         name="pipewire-bt-attach").start()

    def _bluez_cards(self) -> list[dict[str, Any]]:
        """Return connected bluez5 Audio/Device cards with their profiles."""
        rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
        if rc != 0:
            return []

        cards = []
        for obj in _pw_dump_objects(out):
            info = obj.get("info") or {}
            props = _obj_props(obj)
            if props.get("device.api") != "bluez5":
                continue
            if props.get("media.class") != "Audio/Device":
                continue
            profiles = {p["name"]: p["index"] for p in _parse_enum_profiles(info)}
            cards.append({
                "id": obj.get("id"),
                "alias": props.get("device.alias", ""),
                "profile": props.get("bluez5.profile", ""),
                "profiles": profiles,
            })
        return cards

    def _attach_bt_audio_worker(self) -> None:
        for card in self._bluez_cards():
            if card["profile"] != BT_AUDIO_PROFILE:
                index = card["profiles"].get(BT_AUDIO_PROFILE)
                if index is None:
                    log.info(
                        "BT %s exposes no %r profile (has: %s) — no media "
                        "audio from this device",
                        card["alias"] or card["id"], BT_AUDIO_PROFILE,
                        ", ".join(card["profiles"]) or "none",
                    )
                    continue
                rc, _, err = _run_cmd(
                    ["wpctl", "set-profile", str(card["id"]), str(index)])
                if rc != 0:
                    log.warning("BT %s: could not select %s profile: %s",
                                card["alias"] or card["id"],
                                BT_AUDIO_PROFILE, err.strip())
                    continue
                log.info("BT %s -> %s profile", card["alias"] or card["id"],
                         BT_AUDIO_PROFILE)
        self._link_bt_sources()

    def _link_bt_sources(self) -> None:
        """Link every bluez A2DP source's output to our sink, once it shows up.

        A2DP only. During a call the phone also exposes SCO nodes, and
        WirePlumber 0.5 links those itself (downlink -> default sink, uplink
        <- default source); a second, hand-made pw-link would play the caller
        twice. :func:`_is_a2dp_node` refuses anything it cannot positively
        identify as A2DP.
        """
        target = EQ_SINK_NAME if self._eq_proc is not None else self._hw_sink
        if not target:
            return

        for _ in range(BT_ATTACH_ATTEMPTS):
            if self._stopping:
                return
            sources = [s for s in self._list_source_nodes()
                       if s["name"].startswith(BT_SOURCE_PREFIX)
                       and _is_a2dp_node(s.get("props") or {})]
            if sources:
                for src in sources:
                    self._link_stereo(src["name"], target)
                    self._pin_bt_input_unity(src)
                self._schedule_routing_check()
                return
            time.sleep(BT_ATTACH_DELAY)
        log.debug("No %s* source appeared — phone may not be streaming yet",
                  BT_SOURCE_PREFIX)

    def _pin_bt_input_unity(self, src: dict[str, Any]) -> None:
        """Set the phone's A2DP source node to volume 1.0 (audio.bt_input_unity).

        The phone's stream should reach the EQ at full level; the car's
        volume is the master volume (which the phone slider now drives via
        bt.phone_volume, see VolumeController). Only safe once the node's
        volume is a local software volume (52-bcm-bt-volume.conf). While
        PipeWire still treats it as AVRCP hardware volume, 1.0 would be sent
        to the phone as SetAbsoluteVolume 127 and push its slider to max —
        so then nothing is set and one warning says how to fix it.
        Never raises (runs on the bt-attach worker).
        """
        try:
            node_id = str(src.get("id") or "")
            if not node_id:
                return
            rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
            hw = bt_input_hw_volume(_pw_dump_objects(out) if rc == 0 else [], src)
            # Read by VolumeController: while the phone slider is still
            # PipeWire's hardware volume, following it on the master volume
            # too would apply it twice.
            self.bt_input_hw_volume = hw
            if not self._config.get("audio.bt_input_unity", True):
                return
            if hw is not False:
                if not self._bt_unity_warned:
                    self._bt_unity_warned = True
                    log.warning(
                        "BT %s: input volume NOT set to 100%% — %s. Re-run "
                        "config/scripts/setup-x86.sh (or copy "
                        "52-bcm-bt-volume.conf to /etc/wireplumber/"
                        "wireplumber.conf.d/, restart wireplumber as the "
                        "kiosk user and reconnect the phone).",
                        src.get("name"),
                        "AVRCP hardware volume is still on for this stream "
                        "(setting it would push the phone's slider to max)"
                        if hw else "cannot tell whether AVRCP hardware volume "
                        "is off")
                return
            rc, _, err = _run_cmd(["wpctl", "set-volume", node_id, "1.0"])
            if rc == 0:
                log.info("BT %s: input volume pinned to 1.0", src.get("name"))
            else:
                log.warning("BT %s: wpctl set-volume 1.0 failed: %s",
                            src.get("name"), err.strip())
        except Exception:
            log.warning("BT input volume pin failed", exc_info=True)

    def _list_source_nodes(self) -> list[dict[str, Any]]:
        """Enumerate Audio/Source nodes as [{id, name, props}]."""
        rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
        if rc != 0:
            return []
        sources = []
        for obj in _pw_dump_objects(out):
            props = _obj_props(obj)
            if props.get("media.class") != "Audio/Source":
                continue
            name = props.get("node.name")
            if name:
                sources.append({"id": str(obj.get("id", "")), "name": name,
                                "props": props})
        return sources

    def _link_stereo(self, source: str, sink: str) -> None:
        """pw-link both channels of ``source`` into ``sink``.

        A link that already exists makes pw-link fail; that is the normal case
        when the session policy got there first, so it is not an error.
        """
        for src_port, dst_port in (("output_FL", "playback_FL"),
                                   ("output_FR", "playback_FR")):
            rc, _, err = _run_cmd(
                ["pw-link", f"{source}:{src_port}", f"{sink}:{dst_port}"])
            if rc == 0:
                log.info("Linked %s:%s -> %s:%s",
                         source, src_port, sink, dst_port)
            else:
                log.debug("pw-link %s -> %s: %s", source, sink, err.strip())

    # ------------------------------------------------------------------ #
    # Phone calls (HFP/SCO) — verify only                                 #
    # ------------------------------------------------------------------ #

    def _on_call_state(self, topic: str, value: Any, timestamp: float) -> None:
        # Per-source volume adjust: off for the duration of a call (record
        # and schedule only — no pipewire call on the bus thread).
        state = value.strip().lower() if isinstance(value, str) else ""
        busy = state not in _CALL_IDLE_STATES
        if busy != self._call_busy:
            self._call_busy = busy
            self._schedule_preamp_now()
        if value != "active" or not self._available:
            return
        if not self._call_check_lock.acquire(blocking=False):
            return  # a check is already running for this call
        threading.Thread(target=self._call_route_worker, daemon=True,
                         name="pipewire-call-route").start()

    def _call_route_worker(self) -> None:
        try:
            self._check_call_route()
        except Exception:
            log.exception("Call route check failed")
        finally:
            self._call_check_lock.release()

    def _check_call_route(self, wait_s: float = CALL_ROUTE_WAIT_S,
                          poll_s: float = 0.5) -> dict[str, Any]:
        """Log (and publish) how the call audio is wired. Never links anything.

        WirePlumber 0.5 links the SCO streams itself: downlink -> default
        sink (bcm_eq_sink), uplink <- default source (the mic router's
        choice). Adding our own pw-link here would only double the audio.
        What this does is make a broken call diagnosable from the log: the
        SCO nodes may take a moment to appear after the call goes active, so
        it polls for up to ``wait_s`` seconds, then publishes
        ``audio.call_route`` and warns when either direction is unlinked.
        """
        deadline = time.monotonic() + max(0.0, wait_s)
        route: dict[str, Any] = {"downlink": "", "uplink": "", "linked": False,
                                 "downlink_peers": [], "uplink_peers": []}
        while True:
            rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
            if rc == 0:
                route = _call_route(_pw_dump_objects(out))
                if route["linked"]:
                    break
            if self._stopping or time.monotonic() >= deadline:
                break
            time.sleep(poll_s)

        self._event_bus.publish("audio.call_route", route)
        if route["linked"]:
            log.info("Call audio: downlink %s -> %s; uplink %s <- %s",
                     route["downlink"], ", ".join(route["downlink_peers"]),
                     route["uplink"], ", ".join(route["uplink_peers"]))
        elif not route["downlink"] and not route["uplink"]:
            log.warning(
                "Call active but no Bluetooth SCO nodes in PipeWire after %.0f s "
                "— call audio stays on the phone. Check that WirePlumber uses the "
                "oFono backend (51-bcm-hfp-ofono.conf) and the D-Bus policy "
                "bcm-ofono-pipewire.conf; tools/bcm-audio-diag.sh shows both.",
                wait_s)
        else:
            log.warning(
                "Call audio NOT fully linked: downlink %s -> [%s], uplink %s <- [%s]. "
                "WirePlumber normally links SCO by itself — see "
                "tools/bcm-audio-diag.sh (default source, oFono agent).",
                route["downlink"] or "-", ", ".join(route["downlink_peers"]),
                route["uplink"] or "-", ", ".join(route["uplink_peers"]))
        return route

    # ------------------------------------------------------------------ #
    # Hooks for src/audio/mic_router.py                                   #
    # ------------------------------------------------------------------ #

    def refresh_hw_sink_id(self) -> Optional[str]:
        """Re-resolve the hardware sink's node id after a card profile change.

        Switching a card's profile recreates its nodes under new ids. The EQ
        chain targets the sink by NAME, so it follows by itself; the cached
        ``_hw_sink_id`` (volume, unmute, fallback default) is what would go
        stale. Returns the new id, or None if the sink is not there (yet).
        """
        if not (self._available and self._hw_sink):
            return None
        for sink in self.list_sink_nodes():
            if sink["name"] == self._hw_sink:
                if sink["id"] and sink["id"] != self._hw_sink_id:
                    log.info("Hardware sink %s now id %s (was %s)",
                             self._hw_sink, sink["id"], self._hw_sink_id)
                    self._hw_sink_id = sink["id"]
                    # prepare_output()/_settle_levels() may have unmuted and
                    # levelled the OLD node (rc ignored) — re-apply on the new.
                    self._apply_hw_levels(self._hw_sink_id)
                return self._hw_sink_id
        return None

    def _apply_hw_levels(self, target: str) -> None:
        """audio.force_unmute + audio.hw_volume on the hardware sink node."""
        if self._config.get("audio.force_unmute", True):
            _run_cmd(["wpctl", "set-mute", str(target), "0"])
        hw_vol = max(0, min(100, int(self._config.get("audio.hw_volume", 100))))
        _run_cmd(["wpctl", "set-volume", str(target), f"{hw_vol / 100.0:.2f}"])

    def set_eq_output_target(self, target: Optional[str]) -> bool:
        """Point the EQ chain's output at ``target`` (None = hardware sink).

        Used by the echo canceller, whose reference sink must receive what
        the speakers play. Restarts the EQ child with the current gains.
        Returns True when the target changed.
        """
        target = target or None
        if target == self._eq_target_override:
            return False
        self._eq_target_override = target
        log.info("EQ output -> %s", target or self._hw_sink or "default")
        if target and self._channels_cfg == 4:
            log.info("EQ graph forced to stereo while echo cancellation is on "
                     "(rear speakers get the front signal, fader inactive)")
        if self._available and self._eq_dsp_enabled:
            self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
        return True

    @property
    def hardware_sink(self) -> Optional[str]:
        return self._hw_sink

    def voice_sink(self) -> Optional[str]:
        """Where spoken announcements go (src/audio/voice_announce.py).

        The sink the EQ chain plays INTO, never ``bcm_eq_sink`` itself:
        ducking turns down the EQ chain's output stream, so a voice played
        through the EQ would be ducked together with the music. While echo
        cancellation runs (mic router) that is the canceller's reference
        sink — it must hear the voice too, or the voice leaks into the
        microphone — otherwise the hardware sink.
        """
        return self._eq_target_override or self._hw_sink

    def voice_gain(self) -> float:
        """Extra linear gain (0..1) for spoken announcements.

        They bypass ``bcm_eq_sink`` and its volume (see :meth:`voice_sink`).
        1.0 in jvc_aux, where the JVC's own volume limits them; in a mode
        with ``voice_follow_volume`` (tda: a power amplifier right behind the
        card) the level follows the user's volume, dsp.voice_follow_gain.
        """
        if not self._profile.get("voice_follow_volume", False):
            return 1.0
        return dsp.voice_follow_gain(self._fallback_volume())

    def music_sink(self) -> Optional[str]:
        """The sink the music is played into — what the spectrum listens to.

        ``bcm_eq_sink`` while the EQ child is alive (apps and the A2DP links
        go there), otherwise the hardware sink. The EQ child is restarted on
        every preset/gain change and AEC retarget; the spectrum analyser
        notices the node being replaced and relaunches its capture itself.
        """
        proc = self._eq_proc
        if proc is not None and proc.poll() is None:
            return EQ_SINK_NAME
        return self._hw_sink

    @property
    def available(self) -> bool:
        return self._available

    @property
    def default_sink(self) -> Optional[str]:
        return self._default_sink

    def set_state_saver(self, saver: Any) -> None:
        """Attach the debounced persistence (audio_state.AudioStateSaver)."""
        self._saver = saver

    def _persist(self, key: str, value: Any) -> None:
        saver = self._saver
        if saver is None:
            return
        try:
            saver.update(key, value)
        except Exception:
            log.debug("Audio state: persisting %s failed", key, exc_info=True)

    def set_volume(self, volume_pct: int) -> bool:
        """Set master volume (0-100%).

        Args:
            volume_pct: Volume percentage 0-100.

        Returns:
            True if successful.
        """
        volume_pct = clamp_int(volume_pct, 0, 100)
        if volume_pct is None:
            log.warning("Ignoring a non-numeric volume")
            return False
        previous = self._fallback_volume()
        self._user_volume = volume_pct
        volume_frac = volume_pct / 100.0
        # Loudness / vol-link and the preamp follow the volume (the sink
        # volume acts BEFORE the graph, see the headroom notes in
        # src/audio/dsp.py): re-sent from a timer (only the changed
        # controls), never from this call path — it may run inside an
        # event-bus callback (the knob). Louder: the preamp goes at once (it
        # may have to take more away); the shelves wait until the knob rests.
        if self._dsp_active() and (self._dsp.get("loudness") or self._dsp.get("vol_link")
                                   or self._settings_peak_db() > 0.0):
            if volume_pct > previous:
                self._schedule_preamp_now()
            self._schedule_dynamic()

        if not self._available:
            log.debug("Simulated volume: %d%%", volume_pct)
            self._event_bus.publish("audio.volume_changed", volume_pct)
            return True

        rc, _, err = _run_cmd(
            ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{volume_frac:.2f}"]
        )
        if rc == 0:
            log.info("Volume set to %d%%", volume_pct)
            self._event_bus.publish("audio.volume_changed", volume_pct)
            return True
        else:
            log.error("Failed to set volume: %s", err)
            return False

    def _fallback_volume(self) -> int:
        if self._user_volume is not None:
            return self._user_volume
        return compute_startup_volume(self._config)

    def get_volume(self) -> int:
        """Get current master volume percentage."""
        if not self._available:
            return self._fallback_volume()

        rc, out, _ = _run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if rc == 0:
            # Output format: "Volume: 0.70"
            try:
                vol_str = out.strip().split(":")[-1].strip().split()[0]
                return int(round(float(vol_str) * 100))
            except (ValueError, IndexError):
                pass
        return self._fallback_volume()

    def set_mute(self, mute: bool) -> bool:
        """Set or unset mute on default sink."""
        mute = bool(mute)
        self._muted = mute
        if not self._available:
            log.debug("Simulated mute: %s", mute)
            self._event_bus.publish("audio.mute_changed", mute)
            return True

        action = "1" if mute else "0"
        rc, _, err = _run_cmd(
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", action]
        )
        if rc == 0:
            self._event_bus.publish("audio.mute_changed", mute)
            return True
        log.error("Failed to set mute: %s", err)
        return False

    def apply_eq_preset(self, preset_name: str) -> bool:
        """Apply an EQ preset.

        Args:
            preset_name: A key of EQ_PRESETS (or an alias, e.g. "user").

        Returns:
            True if successful.
        """
        preset_name = dsp.canonical_preset(preset_name)     # "user" -> "custom"
        if not isinstance(preset_name, str) or preset_name not in EQ_PRESETS:
            log.error("Unknown EQ preset: %r", str(preset_name)[:40])
            return False

        gains = list(EQ_PRESETS[preset_name])
        self._current_eq = preset_name

        # Apply the gains to the actual audio path (filter-chain DSP): live
        # when the chain runs, a (re)start otherwise. Simulated (event-only)
        # when PipeWire is absent — x86 dev.
        self._update_dsp()

        log.info("EQ preset applied: %s %s", preset_name, gains)
        self._event_bus.publish("audio.eq_changed", {
            "preset": preset_name,
            "gains": gains,
            "frequencies": EQ_FREQUENCIES,
        })
        self._event_bus.publish("audio.eq_preset", preset_name)
        self._event_bus.publish("audio.eq_gains", gains)
        self._persist("eq_preset", preset_name)
        return True

    def set_custom_gains(self, gains: list[int]) -> bool:
        """Set individual band gains and switch to 'custom' preset."""
        valid = validate_custom_gains(gains)
        if valid is None:
            log.warning("Ignoring invalid custom EQ gains")
            return False
        EQ_PRESETS["custom"] = list(valid)
        self._persist("eq_custom_gains", list(valid))
        return self.apply_eq_preset("custom")

    def set_bass_treble(self, bass: int, treble: int) -> bool:
        """Shortcut: adjusts low bands (0-2) for bass and high bands (7-9) for treble."""
        bass = clamp_int(bass, TONE_MIN, TONE_MAX)
        treble = clamp_int(treble, TONE_MIN, TONE_MAX)
        if bass is None or treble is None:
            log.warning("Ignoring non-numeric bass/treble")
            return False
        self._bass = bass
        self._treble = treble
        # Fold bass/treble into the running DSP chain (live when possible).
        self._update_dsp()
        self._event_bus.publish("audio.bass", bass)
        self._event_bus.publish("audio.treble", treble)
        self._persist("bass", bass)
        self._persist("treble", treble)
        log.info("Bass/Treble: %+d / %+d", bass, treble)
        return True

    # ------------------------------------------------------------------
    # EQ DSP — PipeWire filter-chain child process
    # ------------------------------------------------------------------

    def set_mid(self, mid: int) -> bool:
        """EASY EQ mid, -9..+9 steps (1 step = 1 dB on the 500 Hz / 1 kHz /
        2 kHz bands, see dsp.MID_*), applied live."""
        mid = clamp_int(mid, dsp.MID_MIN, dsp.MID_MAX)
        if mid is None:
            log.warning("Ignoring a non-numeric mid value")
            return False
        self._mid = mid
        self._update_dsp()
        self._event_bus.publish("audio.mid", mid)
        self._persist("mid", mid)
        log.info("Mid: %+d", mid)
        return True

    def _effective_gains(self, gains: list[float]) -> list[float]:
        """Preset gains with bass (bands 0-2), mid (bands 4-6, EASY EQ) and
        treble (bands 7-9) folded in, each band clamped to ±12 dB."""
        eff = list(gains)
        for i in (0, 1, 2):
            eff[i] = max(-12, min(12, eff[i] + self._bass))
        mid = dsp.mid_db(self._mid)
        if mid:
            for i in dsp.MID_BANDS:
                eff[i] = max(-12, min(12, eff[i] + mid))
        for i in (7, 8, 9):
            eff[i] = max(-12, min(12, eff[i] + self._treble))
        return eff

    def channel_gains(self) -> dict[str, float]:
        """Current gains of the four outputs (fl/fr/rl/rr): fader/balance,
        times the DTA per-speaker gain while the DSP stages run (both only
        attenuate, so the product stays within 0..1).

        An output profile without the fader (jvc_aux: the JVC has its own)
        uses fader 0 here — the saved value is kept for the TDA mode. That
        matters: a negative fader also turns the FRONT down."""
        fader = self._fader if self._profile.get("fader", True) else 0
        gains = fader_balance_gains(fader, self._balance)
        if self._dsp_active():
            dta = self._dta()["gain"]
            gains = {ch: g * dta[ch] for ch, g in gains.items()}
        return gains

    def _wanted_channels(self) -> int:
        """Channels the EQ graph should be built with right now.

        4 only when configured, not failed earlier in this run, not playing
        into the echo canceller's (stereo) reference sink, and the chosen
        hardware sink does not report fewer than 4 channels (the card profile
        switch failed) — playing 4 channels into a stereo sink would only
        downmix the rear into the front and make the fader meaningless.
        """
        if self._channels_cfg != 4 or self._quad_failed or self._eq_target_override:
            return 2
        if 0 < self._hw_sink_channels < 4:
            return 2
        return 4

    def _stereo_reason(self) -> str:
        # Also jvc_aux: its profile configures 2 channels (the UI says why
        # from output_mode, not from this reason).
        if self._channels_cfg != 4:
            return ""
        if self._eq_target_override:
            return "aec"            # the echo canceller's reference sink is stereo
        if self._quad_failed:
            return "quad_failed"
        if 0 < self._hw_sink_channels < 4:
            return "hw_sink_stereo"
        return ""

    def _probe_pw_version(self) -> Optional[tuple[int, int, int]]:
        """Version of the ``pipewire`` binary the EQ child runs (probed once).

        ``pipewire --version`` of the very binary started as ``pipewire -c``
        — its filter-chain plugins are what the graph can use; the version
        of the running server does not matter here. None = unknown.
        """
        if self._pw_version is _UNPROBED:
            rc, out, _ = _run_cmd(["pipewire", "--version"], timeout=3.0)
            self._pw_version = parse_pipewire_version(out) if rc == 0 else None
            if self._pw_version is None:
                log.info("PipeWire version unknown — rear ambience matrix off: "
                         "rear ambience needs PipeWire >= 1.0 (plain front copy "
                         "in the rear)")
            elif self._pw_version < REAR_MATRIX_MIN_PW:
                log.info("PipeWire %s has no filter-chain 'invert' node — rear "
                         "ambience needs PipeWire >= 1.0, the rear plays a copy "
                         "of the front", ".".join(map(str, self._pw_version)))
        return self._pw_version

    def _matrix_possible(self, *, probe: bool = True) -> bool:
        """Can the quad graph carry the rear matrix (version, no failure)?

        An unknown version counts as "no": the mirror graph is known to work
        everywhere, and a Debian 13 box always answers ``--version``.
        ``probe=False`` (web API) only looks at an earlier probe.
        """
        if self._matrix_failed:
            return False
        version = self._probe_pw_version() if probe else self._pw_version
        if version is _UNPROBED or version is None:
            return False
        return version >= REAR_MATRIX_MIN_PW

    def _wanted_matrix(self) -> bool:
        """Should the graph built now have the rear matrix nodes?

        Whenever the graph is quad and the matrix is possible — also in
        "mirror" mode (neutral values), so switching mode, width or delay is
        always a live control change, never a restart.
        """
        return self._wanted_channels() == 4 and self._matrix_possible()

    def _rear_params(self) -> dict[str, float]:
        return rear_matrix_params(self._rear_mode, self._rear_width, self._rear_delay_ms)

    @property
    def channels_info(self) -> dict[str, Any]:
        """For the web API: configured vs active output layout."""
        version = self._pw_version
        matrix: Optional[bool]
        if self._eq_running_channels == 4:
            matrix = bool(self._eq_running_matrix)
        elif (version is _UNPROBED and not self._matrix_failed
              and self._wanted_channels() == 4):
            # No quad child yet and the version not probed (start race, or
            # the child is down): not known yet — a transient state the UI
            # must not show as "ambience unavailable".
            matrix = None
        else:
            matrix = self._wanted_channels() == 4 and self._matrix_possible(probe=False)
        if matrix is None:
            reason = "pending"
        elif self._matrix_failed:
            reason = "matrix_failed"
        elif isinstance(version, tuple) and version < REAR_MATRIX_MIN_PW:
            reason = "pipewire_old"
        elif version is None:
            reason = "pipewire_unknown"
        else:
            reason = ""
        return {
            "configured": self._channels_cfg,
            "active": self._eq_running_channels or self._wanted_channels(),
            "quad_failed": self._quad_failed,
            # The rear matrix (ambience) is in the graph: True / False (the
            # rear is a plain copy whatever rear_mode says) / None (not known
            # yet, rear_reason "pending").
            "rear_matrix": matrix,
            # Why ambience cannot work: "" = it can, "pending" = not known yet.
            "rear_reason": reason,
            # Why the graph is stereo although 4 channels are configured.
            "reason": self._stereo_reason(),
            # The JVC-style DSP stages are (to be) in the graph; "" / "disabled"
            # (audio.dsp_enabled: false) / "dsp_failed" (did not start this run).
            "dsp": self._dsp_active(),
            "dsp_reason": ("disabled" if not self._dsp_enabled else
                           "dsp_failed" if self._dsp_failed else ""),
            "card_profile": str(self._config.get("audio.card_profile", "") or ""),
            # Output mode and what its profile leaves to BCM (False = masked,
            # set on the JVC: fader / time alignment).
            "output_mode": self._output_mode,
            "fader": bool(self._profile.get("fader", True)),
            "dta": bool(self._profile.get("dta", True)),
        }

    # ------------------------------------------------------------------
    # Output mode: JVC (AUX) / TDA (audio_state.py, docs § 14.4)
    # ------------------------------------------------------------------

    @property
    def output_mode(self) -> str:
        """The active output mode ("jvc_aux" / "tda"; legacy = "tda")."""
        return self._output_mode

    @property
    def output_profile(self) -> dict[str, Any]:
        """The active mode's profile (a copy)."""
        return dict(self._profile)

    @property
    def output_start_volume(self) -> int:
        """The active mode's start volume as the user has it (the flat
        ``audio.startup_volume``; the profile value only until changed) —
        also the cap a switch back to this mode gets."""
        return default_startup_volume(self._config)

    def set_output_mode(self, mode: Any) -> bool:
        """Switch the output mode live; True when ``mode`` is active after it.

        Under the EQ lock: the mode-owned flat keys are swapped
        (audio_state.output_mode_changes: this mode's tweaks to the store,
        the other mode's values in) and saved AT ONCE (a deliberate, rare
        action — one atomic save, not the debounced one), the in-memory
        state follows (profile masks, channel layout, HPF front), and the EQ
        child is restarted: the topology changes (stereo <-> quad), a
        dropout of ~0.3-3 s. _settle_levels then re-applies hw_volume (mode
        owned) and the user's volume; once the new sink is routed the
        phone's A2DP input is linked to it again (attach_bt_audio).

        The caller clamps the volume BEFORE this (VolumeController.
        switch_output_mode: never louder after a switch); this method does
        not touch the volume. _quad_failed / _matrix_failed stay: they are
        facts about this PipeWire for the run. A repeated call with the
        active mode is a no-op.
        """
        new = valid_output_mode(mode)
        if new is None:
            log.warning("Ignoring an unknown output mode")
            return False
        with self._eq_lock:
            old = self._output_mode
            if new == old:
                return True
            changes = output_mode_changes(self._config, old, new)
            if not changes:
                return False
            self.output_mode_persisted = write_audio_changes(self._config, changes,
                                                             self._saver)
            self._output_mode = new
            self._profile = output_profile(self._config, new)
            self._channels_cfg = 4 if changes.get("channels") == 4 else 2
            self._dsp["hpf_front_hz"] = dsp.valid_hpf_hz(changes.get("hpf_front_hz"))
            self._dsp["hpf_front_slope"] = dsp.valid_hpf_slope(changes.get("hpf_front_slope"))
            self._attach_bt_after_route = True
            log.info("Output mode %s -> %s (%d ch%s)", old, new, self._channels_cfg,
                     "" if self.output_mode_persisted else ", not saved yet")
            # A new topology: always a restart (never a live update).
            self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
        self._event_bus.publish("audio.output_mode", new)
        self._event_bus.publish("audio.dsp", self.dsp_settings)
        if not (self._available and self._eq_dsp_enabled):
            self._publish_channels()        # no child: still tell the UI
        return True

    # ------------------------------------------------------------------
    # Peak limiter (LADSPA, see "peak limiter" in src/audio/dsp.py)
    # ------------------------------------------------------------------

    def _probe_limiter(self) -> Optional[str]:
        """Look for the plugin now (cheap); remembers the answer."""
        try:
            path = self._find_limiter()
        except Exception:
            log.debug("Limiter probe failed", exc_info=True)
            path = None
        path = path if isinstance(path, str) and path else None
        # Logged when the answer changes (first probe included), and only
        # when the limiter is wanted at all.
        if path != self._limiter_path and self._dsp.get("limiter") == "auto":
            if path:
                log.info("Limiter: %s found", path)
            else:
                log.info("Limiter: LADSPA %s not installed (or no PipeWire LADSPA "
                         "loader) — playing without it; Fix: sudo apt-get install "
                         "swh-plugins", LIMITER_PLUGIN_FILE)
        self._limiter_path = path
        return path

    def _limiter_available(self) -> Optional[str]:
        """The plugin path (probed once if not yet), None = not installed."""
        if self._limiter_path is _UNPROBED:
            return self._probe_limiter()
        return self._limiter_path

    def _wanted_limiter(self) -> bool:
        """Should the graph built now carry the limiter?"""
        return (self._dsp_active() and self._dsp.get("limiter") == "auto"
                and not self._limiter_failed and self._limiter_available() is not None)

    def _limiter_in_graph(self) -> bool:
        """The limiter is in the running child (or, nothing running, would
        be in the graph built now) — the preamp counts on it only then."""
        if self._eq_running_channels:
            return bool(self._eq_running_limiter)
        return self._wanted_limiter()

    def _limiter_status(self) -> dict[str, Any]:
        mode = self._dsp.get("limiter", "off")
        path = self._limiter_available()
        if mode != "auto":
            reason = "off"
        elif not self._dsp_active():
            reason = "no_dsp"
        elif self._limiter_failed:
            reason = "failed"
        elif path is None:
            reason = "missing_plugin"
        else:
            reason = ""
        return {"mode": mode, "available": path is not None,
                "active": bool(self._eq_running_limiter),
                "reason": reason, "ceiling_db": dsp.LIMITER_CEILING_DB,
                "drive_db": self._limiter_drive}

    # ------------------------------------------------------------------
    # JVC-style DSP stages (src/audio/dsp.py)
    # ------------------------------------------------------------------

    def _dsp_active(self) -> bool:
        """Are the DSP stages part of the graph (built now / running)?

        Fixed for a run except for the last-resort fallback (_dsp_failed),
        which only changes together with a restart of the child — so the
        running child and the live parameters always agree."""
        return self._dsp_enabled and not self._dsp_failed

    def _dta(self) -> dict[str, dict[str, float]]:
        """Delays / gains of the time alignment. An output profile without
        DTA (jvc_aux: the JVC plays one L/R line on front AND rear) uses
        position "off" — the saved position and tables are kept."""
        d = self._dsp
        position = d["dta_position"] if self._profile.get("dta", True) else "off"
        return dsp.dta_params(position, d["dta_distances"], d["dta_gains"])

    def _effects(self) -> dict[str, float]:
        # The profile's reference offset shifts only the loudness / vol-link
        # ramps (jvc_aux plays ~12 dB higher for the same loudness).
        return dsp.effect_gains(self._dsp, self._fallback_volume(),
                                self._profile.get("volume_ref_offset_db", 0.0))

    @property
    def active_source(self) -> Optional[str]:
        """The source the per-source volume adjust applies to (None = 0 dB)."""
        return dsp.resolve_active_source(self._aa_connected, self._bt_playing,
                                         self._selected_source,
                                         own_playing=bool(self._own_playing))

    @property
    def call_active(self) -> bool:
        """A phone call is up: no music-source volume adjust applies."""
        return bool(self._call_busy)

    def _source_adjust_db(self) -> int:
        if self._call_busy:
            return 0        # call audio: not a music source
        src = self.active_source
        return int(self._dsp["volume_adjust"].get(src, 0)) if src else 0

    def _space_in_graph(self) -> bool:
        """Space enhance needs the matrix graph (the builtin "invert"): the
        running child, or — nothing running — the graph that would be built."""
        return self._layout()[1]

    def _layout(self) -> tuple[bool, bool]:
        """(quad, matrix) of the running child, or — nothing running — of
        the graph that would be built."""
        if self._eq_running_channels:
            quad = self._eq_running_channels == 4
            return quad, quad and self._eq_running_matrix
        quad = self._wanted_channels() == 4
        return quad, quad and self._matrix_possible(probe=False)

    def _headroom(self, effects: dict[str, float], *, quad: bool,
                  matrix: bool, limiter: Optional[bool] = None) -> dict[str, float]:
        """Chain peak, settings headroom and the preamp attenuation (dB) for
        the current settings, volume and source (see src/audio/dsp.py).

        The peak is taken per output pair: front = bus + sound lift (+ the
        space-enhance overshoot with the matrix) + front HPF; rear (quad
        only) = bus + rear shelf (matrix) + rear HPF.

        ``limiter`` (None = :meth:`_limiter_in_graph`): with the limiter in
        the graph the preamp leaves the drive (dsp.LIMITER_DRIVE_DB or
        audio.limiter_drive_db) to it. The output profile's fixed EQ
        reserve (``eq_headroom_db``, :meth:`_eq_reserve_db`) is part of
        ``attenuation_db`` and reported as ``reserve_db``."""
        d = self._dsp
        eq = self._effective_gains(EQ_PRESETS.get(self._current_eq, [0] * EQ_BANDS))
        stereo = dsp.eq_filters(eq, EQ_FREQUENCIES) + [
            ("lowshelf", dsp.FX_LOW_FREQ_HZ, dsp.FX_SHELF_Q, effects["low_db"]),
            ("peaking", dsp.FX_MID_FREQ_HZ, dsp.FX_MID_Q, effects["mid_db"]),
            ("highshelf", dsp.FX_HIGH_FREQ_HZ, dsp.FX_SHELF_Q, effects["high_db"]),
        ]
        presence, dip = dsp.sound_lift_db(d["sound_lift"])
        front = [("peaking", dsp.LIFT_DIP_HZ, dsp.LIFT_DIP_Q, dip),
                 ("peaking", dsp.LIFT_PRESENCE_HZ, dsp.LIFT_PRESENCE_Q, presence)]
        front += dsp.hpf_filters(d["hpf_front_hz"], d["hpf_front_slope"])
        extra = dsp.space_overshoot_db(d["space_enhance"]) if matrix else 0.0
        rear = None
        if quad:
            # The rear never boosts (matrix normalised, shelf only cuts); it
            # still counts because its HPF may differ from the front one.
            rear = dsp.hpf_filters(d["hpf_rear_hz"], d["hpf_rear_slope"])
            if matrix:
                rear.append(("highshelf", REAR_SHELF_FREQ_HZ, REAR_SHELF_Q,
                             self._rear_params()["shelf_db"]))
        peak = dsp.chain_peak_db(stereo, front, extra, rear=rear)
        adjust = self._source_adjust_db()
        if limiter is None:
            limiter = self._limiter_in_graph()
        drive = self._limiter_drive if limiter else 0.0
        reserve = self._eq_reserve_db()
        return {"peak_db": peak, "headroom_db": dsp.headroom_db(peak),
                "adjust_db": adjust, "drive_db": drive, "reserve_db": reserve,
                "attenuation_db": dsp.preamp_attenuation_db(
                    peak, self._fallback_volume(), adjust, drive, reserve)}

    def _eq_reserve_db(self) -> float:
        """The output profile's fixed EQ headroom reserve (dB; 0 in both
        built-in profiles, opt-in via local.yaml — see "EQ headroom
        reserve" in src/audio/dsp.py: it moves the level, not the tilt). Only with
        the DSP stages: the reserve lives in their preamp node, the plain
        graph has none (0 then, nothing to report)."""
        if not self._dsp_active():
            return 0.0
        return dsp.valid_eq_reserve(self._profile.get("eq_headroom_db", 0.0))

    def _settings_peak_db(self) -> float:
        """Chain peak of the current settings (cheap enough for the knob
        path: ~1 ms). > 0 means the preamp depends on the volume."""
        quad, matrix = self._layout()
        return self._headroom(self._effects(), quad=quad, matrix=matrix)["peak_db"]

    def _dsp_params(self, *, quad: bool, matrix: bool, cover_sent: bool = False,
                    limiter: Optional[bool] = None) -> list[tuple[str, float]]:
        """Every live DSP control with its current value, for a graph layout
        (quad / matrix as built). Rendering and live updates use this same
        list, so a restarted child starts exactly where the live one was.

        ``cover_sent`` (a preamp-only update while the shelves still hold
        older values): the headroom is computed for the larger of the shelf
        gains in the graph and the current ones, so the preamp is right for
        both until the debounced shelf update follows. ``limiter``: the
        graph has the limiter (None = :meth:`_limiter_in_graph`)."""
        d = self._dsp
        fx = self._effects()
        head_fx = dict(fx)
        if cover_sent:
            for key, nodes in (("low_db", FX_LOW_NODES), ("high_db", FX_HIGH_NODES)):
                for node in nodes.values():
                    sent = self._dyn_sent.get(f"{node}:Gain")
                    if sent is not None:
                        head_fx[key] = max(head_fx[key], sent)
        head = self._headroom(head_fx, quad=quad, matrix=matrix, limiter=limiter)
        pre = dsp.preamp_gain(head["attenuation_db"], head["adjust_db"])
        params: list[tuple[str, float]] = []
        for side in ("L", "R"):
            params.append((f"{PREAMP_NODES[side]}:Gain 1", pre))
            params.append((f"{FX_LOW_NODES[side]}:Gain", fx["low_db"]))
            params.append((f"{FX_MID_NODES[side]}:Gain", fx["mid_db"]))
            params.append((f"{FX_HIGH_NODES[side]}:Gain", fx["high_db"]))
        if matrix:
            sp = dsp.space_params(d["space_enhance"])
            for side in ("L", "R"):
                params.append((f"{SPACE_DIFF_NODES[side]}:Gain 1", sp["side"]))
                params.append((f"{SPACE_DIFF_NODES[side]}:Gain 2", sp["side"]))
                params.append((f"{SPACE_WIDE_NODES[side]}:Gain 1", sp["comp"]))
                params.append((f"{SPACE_WIDE_NODES[side]}:Gain 2", sp["comp"]))
        presence, dip = dsp.sound_lift_db(d["sound_lift"])
        for ch in ("fl", "fr"):
            params.append((f"{LIFT_DIP_NODES[ch]}:Gain", dip))
            params.append((f"{LIFT_PRESENCE_NODES[ch]}:Gain", presence))
        delays = self._dta()["delay_s"]
        used = ("fl", "fr", "rl", "rr") if quad else ("fl", "fr")
        for ch in used:
            pair = "front" if ch in ("fl", "fr") else "rear"
            a, b = dsp.hpf_node_freqs(d[f"hpf_{pair}_hz"], d[f"hpf_{pair}_slope"])
            params.append((f"{HPF_A_NODES[ch]}:Freq", a))
            params.append((f"{HPF_B_NODES[ch]}:Freq", b))
            params.append((f"{DTA_DELAY_NODES[ch]}:{DELAY_CONTROL}", delays[ch]))
        return params

    def _graph_params(self, *, cover_sent: bool = False) -> list[tuple[str, float]]:
        """Every live control of the graph with its current value
        (``cover_sent``: see _dsp_params)."""
        gains = self._effective_gains(EQ_PRESETS.get(self._current_eq, [0] * EQ_BANDS))
        params: list[tuple[str, float]] = []
        for side in ("L", "R"):
            for i, g in enumerate(gains[:EQ_BANDS]):
                params.append((f"eq{side}_{i + 1}:Gain", float(g)))
        cg = self.channel_gains()
        used = ("fl", "fr", "rl", "rr") if self._eq_running_channels == 4 else ("fl", "fr")
        for ch in used:
            params.append((f"{GAIN_NODES[ch]}:{GAIN_CONTROL}", cg[ch]))
        if self._eq_running_channels == 4 and self._eq_running_matrix:
            rear = self._rear_params()
            for ch in ("rl", "rr"):
                params.append((f"{REAR_MIX_NODES[ch]}:Gain 1", rear["own"]))
                params.append((f"{REAR_MIX_NODES[ch]}:Gain 2", rear["cross"]))
                params.append((f"{REAR_SHELF_NODES[ch]}:Gain", rear["shelf_db"]))
                params.append((f"{REAR_DELAY_NODES[ch]}:{DELAY_CONTROL}", rear["delay_s"]))
        if self._dsp_active():
            params += self._dsp_params(
                quad=self._eq_running_channels == 4,
                matrix=self._eq_running_channels == 4 and self._eq_running_matrix,
                cover_sent=cover_sent, limiter=bool(self._eq_running_limiter))
        return params

    def _eq_child_alive(self) -> bool:
        proc = self._eq_proc
        return proc is not None and proc.poll() is None

    def _eq_node_id(self) -> Optional[str]:
        """Node id of ``bcm_eq_sink`` for the running child (cached per pid)."""
        proc = self._eq_proc
        pid = getattr(proc, "pid", None)
        cached_pid, cached_id = self._eq_node_cache
        if cached_id is not None and cached_pid == pid:
            return cached_id
        rc, out, _ = _run_cmd(["pw-dump"], timeout=3.0)
        if rc != 0:
            return None
        for obj in _pw_dump_objects(out):
            if not str(obj.get("type", "")).endswith("Interface:Node"):
                continue
            oid = obj.get("id")
            if isinstance(oid, bool) or not isinstance(oid, int) or oid < 0:
                continue
            if _obj_props(obj).get("node.name") == EQ_SINK_NAME:
                self._eq_node_cache = (pid, str(oid))
                return str(oid)
        return None

    def _set_graph_params(self, params: list[tuple[str, float]]) -> bool:
        """Change filter-graph controls live with ``pw-cli set-param``.

        One call, no shell (argv list): ``pw-cli set-param <id> Props
        '{ params = [ "eqL_1:Gain" 2.000000 "g_fl:Gain 1" 0.500000 ] }'``.
        Names are checked against a whitelist pattern and values must be
        finite (EQ gains clamped to ±24 dB, channel and matrix gains to
        0..1, the rear shelf to -24..0 dB, the rear delay to 0..30 ms), so
        nothing from a web request reaches pw-cli unchecked. False when the
        child is not running, the node is not found or pw-cli failed — the
        caller then restarts the child instead.
        """
        if not (self._available and self._eq_dsp_enabled) or self._stopping:
            return False
        if not self._eq_child_alive():
            return False
        parts = []
        for name, value in params:
            if not _PARAM_NAME_RE.match(name):
                log.warning("EQ: refusing graph control name %r", name[:40])
                return False
            lo, hi = _param_range(name)
            v = clamp_float(value, lo, hi, float("nan"))
            if v != v:          # NaN: not a finite number
                return False
            parts.append(f'"{name}" {v:.6f}')
        if not parts:
            return True
        node_id = self._eq_node_id()
        if node_id is None or not _NODE_ID_RE.match(node_id):
            return False
        pod = "{ params = [ " + " ".join(parts) + " ] }"
        rc, _, err = _run_cmd(["pw-cli", "set-param", node_id, "Props", pod])
        if rc != 0:
            log.info("EQ live update failed (%s) — restarting the chain instead",
                     err.strip()[:200])
            self._eq_node_cache = (None, None)
            return False
        return True

    def _update_dsp(self, *, only_channels: bool = False, only_rear: bool = False,
                    only: Optional[tuple[str, ...]] = None,
                    changed_only: bool = False, cover_sent: bool = False) -> None:
        """Push the current EQ/tone/fader/rear/DSP state to the audio path.

        Live (``pw-cli set-param``) while the EQ child runs in the right
        layout (channels and rear topology); otherwise — or if that fails —
        the existing restart of the child with a freshly rendered config.
        ``only_channels`` / ``only_rear`` send just the fader/balance gains
        or just the rear matrix controls; ``only`` (node name prefixes) any
        other subset. ``changed_only`` (the volume/source-dependent update)
        skips controls whose value was already sent to this child, and does
        nothing at all while no child runs in the right layout (the next
        start renders the current values anyway). ``cover_sent``: see
        _dsp_params (the preamp-only update).
        """
        if not (self._available and self._eq_dsp_enabled) or self._stopping:
            return
        with self._eq_lock:
            wanted = self._wanted_channels()
            if (self._eq_child_alive() and self._eq_running_channels == wanted
                    and (wanted != 4 or self._eq_running_matrix == self._wanted_matrix())
                    and bool(self._eq_running_limiter) == self._wanted_limiter()):
                params = self._graph_params(cover_sent=cover_sent)
                if only_channels:
                    params = [p for p in params if p[0].startswith("g_")]
                elif only_rear:
                    params = [p for p in params if p[0].startswith(("mx_", "hc_", "dl_"))]
                elif only is not None:
                    params = [p for p in params if p[0].startswith(only)]
                if changed_only:
                    params = [p for p in params
                              if p[0] not in self._dyn_sent
                              or abs(self._dyn_sent[p[0]] - p[1]) > 1e-6]
                if self._set_graph_params(params):
                    for name, value in params:
                        if name.startswith(_DYNAMIC_PREFIXES):
                            self._dyn_sent[name] = float(value)
                    return
            elif changed_only:
                return
            self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))

    def _apply_eq_dsp(self, gains: list[float]) -> None:
        """(Re)start the filter-chain process with the given band gains.

        Used for the first start, a dead child, a layout or target change
        and as the fallback when a live update (``_set_graph_params``) fails.
        The sink appears as 'bcm_eq_sink'; source_manager routes audio into
        it. If a 4-channel graph does not come up, the chain is restarted as
        stereo (``_quad_failed``) — a quad problem must never mean silence.
        """
        if not (self._available and self._eq_dsp_enabled) or self._stopping:
            # _stopping: a late caller (mic router, preset change) must not
            # start a fresh `pipewire -c` child that outlives BCM.
            return

        with self._eq_lock:
            # stop() may have run while we waited for the lock: re-check so
            # no fresh child is spawned after it killed the old one.
            if self._stopping:
                return
            # Make sure we know where the sound is supposed to come out before
            # building a chain that has to point at it.
            if self._hw_sink is None:
                self.prepare_output()

            target = self._eq_target_override or self._hw_sink
            channels = self._wanted_channels()
            matrix = channels == 4 and self._wanted_matrix()
            with_dsp = self._dsp_active()
            # Re-probe the limiter plugin at every start (an apt install
            # since the last one is picked up now).
            if with_dsp and self._dsp.get("limiter") == "auto":
                self._probe_limiter()
            with_limiter = self._wanted_limiter()
            limiter_path = self._limiter_path if with_limiter else None
            dsp_values = (dict(self._dsp_params(quad=channels == 4, matrix=matrix,
                                                limiter=with_limiter))
                          if with_dsp else None)
            try:
                with open(EQ_FILTER_CONF, "w") as f:
                    f.write(_build_filter_chain_conf(
                        gains, target, channels=channels,
                        channel_gains=self.channel_gains(),
                        rear=self._rear_params() if matrix else None,
                        dsp_values=dsp_values, limiter=limiter_path))
            except OSError as e:
                log.error("EQ: cannot write filter config: %s", e)
                return

            self._stop_eq_dsp()
            try:
                self._eq_proc = subprocess.Popen(
                    ["pipewire", "-c", EQ_FILTER_CONF],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env=_pipewire_env(),
                )
                log.info("EQ filter-chain started (pid=%d, sink=%s, target=%s, %d ch%s%s%s)",
                         self._eq_proc.pid, EQ_SINK_NAME, target or "default", channels,
                         ", rear matrix" if matrix else "", ", JVC DSP" if with_dsp else "",
                         ", limiter" if with_limiter else "")
            except FileNotFoundError:
                log.warning("EQ: pipewire binary not found — DSP disabled")
                self._eq_proc = None
                return
            self._eq_running_channels = channels
            self._eq_running_matrix = matrix
            self._eq_running_dsp = with_dsp
            self._eq_running_limiter = with_limiter
            self._eq_node_cache = (None, None)
            # The new child starts with the current values: remember them so
            # the volume-dependent update sends only real changes.
            self._dyn_sent = {k: float(v) for k, v in (dsp_values or {}).items()
                              if k.startswith(_DYNAMIC_PREFIXES)}
            self._publish_channels()
            self._eq_gen += 1
            gen = self._eq_gen
            proc = self._eq_proc

        # Route everything through the EQ by making bcm_eq_sink the default,
        # but only once it actually exists. If it never shows up we put the
        # hardware sink back — leaving the default pointing at a chain that
        # failed to start is how you get a machine that is simply silent.
        def _route():
            died = False
            for _ in range(10):
                time.sleep(0.3)
                if self._stopping or gen != self._eq_gen:
                    return      # stopping, or a newer restart owns the routing
                if proc.poll() is not None:
                    died = True
                    break       # the child died (e.g. a graph it cannot build)
                if self._set_default_sink_by_name(EQ_SINK_NAME):
                    log.info("Default sink -> %s (EQ in path, out via %s)",
                             EQ_SINK_NAME, self._hw_sink or "default")
                    self._settle_levels()
                    if self._attach_bt_after_route:
                        # After an output mode switch: the phone's A2DP
                        # input was linked to the old child's sink.
                        self._attach_bt_after_route = False
                        self.attach_bt_audio()
                    # Streams that stayed on the card while the EQ sink was
                    # away (the restart window) would bypass the EQ: check.
                    self._schedule_routing_check()
                    return
            if self._stopping or gen != self._eq_gen:
                return
            # Only a child that EXITED proves the 4-channel graph cannot be
            # built. A live child whose sink was just slow to show up in
            # `wpctl status` (busy boot) is not a reason to give up quad for
            # the whole run — that case takes the generic path below.
            # A dead graph WITH the limiter is checked first of all: the
            # LADSPA plugin is the newest external part (its package, the
            # PipeWire LADSPA loader) and must never cost the DSP stages or
            # the layout. Retried once, then dropped for the run.
            if died and with_limiter:
                self._limiter_fail_count += 1
                if self._limiter_fail_count < LIMITER_MAX_FAILS:
                    log.warning(
                        "EQ graph with the limiter did not start — retrying it once "
                        "(attempt %d of %d)", self._limiter_fail_count + 1, LIMITER_MAX_FAILS)
                else:
                    log.warning(
                        "EQ graph with the limiter did not start — playing without it "
                        "(audio.limiter: off skips it for good). Check `pipewire -c %s` "
                        "by hand.", EQ_FILTER_CONF)
                    self._limiter_failed = True
                self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
                return
            # A dead DSP graph is checked next: the DSP stages are the newest
            # builtin part and the most version-dependent, and dropping them keeps
            # the layout (quad, rear matrix, fader). Only a child built WITHOUT
            # the DSP that also dies goes on to the layout fallbacks below.
            if died and with_dsp:
                self._dsp_fail_count += 1
                if self._dsp_fail_count < DSP_MAX_FAILS:
                    log.warning(
                        "EQ graph with the JVC DSP stages did not start — retrying "
                        "it once (attempt %d of %d)",
                        self._dsp_fail_count + 1, DSP_MAX_FAILS)
                else:
                    # A PipeWire whose builtins differ from the ones the DSP
                    # graph was written for must not cost the fader / rear.
                    log.warning(
                        "EQ graph with the JVC DSP stages did not start — retrying "
                        "the same layout without them (set audio.dsp_enabled: false "
                        "to skip them for good). Check `pipewire -c %s` by hand.",
                        EQ_FILTER_CONF)
                    self._dsp_failed = True
                self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
                return
            # A dead MATRIX graph first falls back to the plain mirror quad
            # graph (the fader keeps working); only a dead mirror graph means
            # stereo.
            if channels == 4 and died and matrix:
                self._matrix_fail_count += 1
                if self._matrix_fail_count < MATRIX_MAX_FAILS:
                    log.warning(
                        "4-channel EQ graph with the rear matrix did not start — "
                        "retrying it once (attempt %d of %d)",
                        self._matrix_fail_count + 1, MATRIX_MAX_FAILS)
                else:
                    log.warning(
                        "4-channel EQ graph with the rear matrix did not start — "
                        "retrying with the rear as a plain copy of the front. "
                        "Check `pipewire -c %s` by hand.", EQ_FILTER_CONF)
                    self._matrix_failed = True
                self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
                return
            if channels == 4 and died:
                log.warning(
                    "4-channel EQ graph did not start — falling back to stereo "
                    "(front/rear get the same signal through the card, no fader). "
                    "Needs PipeWire >= 0.3.60; check `pipewire -c %s` by hand.",
                    EQ_FILTER_CONF)
                self._quad_failed = True
                # Current gains, not the ones captured at spawn: tone/EQ
                # changes made meanwhile went live to the dying child only.
                self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
                return
            log.error(
                "EQ sink %s did not appear (%s) — restoring %s as default so "
                "there is still sound. Check `pipewire -c %s` by hand.",
                EQ_SINK_NAME, "child exited" if died else "default not set",
                self._hw_sink or "the hardware sink", EQ_FILTER_CONF,
            )
            with self._eq_lock:
                if self._stopping or gen != self._eq_gen:
                    return      # a newer restart owns the child now
                self._stop_eq_dsp()
                self._publish_channels()
            if self._hw_sink_id:
                _run_cmd(["wpctl", "set-default", self._hw_sink_id])

        threading.Thread(target=_route, daemon=True).start()

    def _publish_channels(self) -> None:
        """``audio.channels`` = :attr:`channels_info` after the graph changed
        (a child started / stopped), so an open Audio screen sees the rear
        matrix appear or go away without a reload (web_viewer payload
        ``audio_channels``). Never raises: a UI hint must not break audio."""
        try:
            self._event_bus.publish("audio.channels", self.channels_info)
        except Exception:
            log.debug("audio.channels publish failed", exc_info=True)

    def _settle_levels(self) -> None:
        """Re-apply hw_volume and the user's volume once the EQ sink is default.

        Both levels are set during startup, but the EQ sink only becomes the
        default 0.3-3 s later, from the routing thread above. Until then
        ``@DEFAULT_AUDIO_SINK@`` still means the hardware sink, so
        VolumeController's initial master volume lands on the hardware stage:
        the card ends up attenuated to the master level while the EQ sink sits
        at 100%.

        Re-applying in this order — hardware first, then the new default — puts
        each level on the node it was meant for without a volume jump.

        The level re-applied is the CURRENT user volume (the last
        set_volume), not a config value: this also runs after every EQ
        child restart, and resetting to ``audio.master_volume`` there made
        any EQ change jump the volume back. It is published as
        ``audio.volume`` so the UI slider stays in sync, and a mute is
        re-applied too (the restarted sink node comes up unmuted).
        """
        if self._hw_sink_id or self._hw_sink:
            target = self._hw_sink_id or self._hw_sink
            hw_vol = max(0, min(100, int(self._config.get("audio.hw_volume", 100))))
            _run_cmd(["wpctl", "set-volume", str(target), f"{hw_vol / 100.0:.2f}"])
        volume = self._fallback_volume()
        self.set_volume(volume)
        self._event_bus.publish("audio.volume", volume)
        if self._muted:
            self.set_mute(True)

    def _set_default_sink_by_name(self, name: str) -> bool:
        """Make the ``Audio/Sink`` called EXACTLY ``name`` the default.

        The id comes from pw-dump (exact node.name AND media.class, see
        :func:`sink_node_id`); ``wpctl status --name`` is only the fallback
        when pw-dump does not answer, and there too the name must be a whole
        token — ``bcm_eq_sink`` must never match ``bcm_eq_sink_output``.
        """
        sink_id = None
        rc, out, _ = _run_cmd(["pw-dump"], timeout=3.0)
        objects = _pw_dump_objects(out) if rc == 0 else []
        if objects:
            sink_id = sink_node_id(objects, name)
        else:
            rc, out, _ = _run_cmd(["wpctl", "status", "--name"])
            if rc != 0:
                return False
            for line in out.splitlines():
                toks = line.replace("*", " ").replace("│", " ").split()
                if name not in toks:
                    continue
                pos = toks.index(name)
                if pos > 0 and toks[pos - 1].endswith(".") and toks[pos - 1][:-1].isdigit():
                    sink_id = toks[pos - 1][:-1]
                    break
        if sink_id is None or not _NODE_ID_RE.match(sink_id):
            return False
        rc2, _, _ = _run_cmd(["wpctl", "set-default", sink_id])
        return rc2 == 0

    # ------------------------------------------------------------------
    # Routing check: does the music really go through the EQ?
    # ------------------------------------------------------------------

    def _schedule_routing_check(self, delay: Optional[float] = None,
                                relink: bool = True) -> None:
        """Check the routing once, ``delay`` s from now (timer thread).

        Called after the EQ sink became the default, after the phone's A2DP
        input was attached and when Android Auto connects — the moments a
        stream may end up linked straight to the card. Cheap: one pw-dump."""
        if not (self._available and self._eq_dsp_enabled) or self._stopping:
            return
        delay = ROUTING_CHECK_DELAY_S if delay is None else delay
        try:
            timer = self._routing_timer_factory(
                delay, self._check_routing if relink else self._recheck_routing)
            timer.daemon = True
            timer.start()
        except Exception:
            log.debug("Routing check not scheduled", exc_info=True)

    def _check_routing(self, relink: bool = True) -> None:
        """Is ``bcm_eq_sink`` the default, and does no music stream play
        straight into the card? Never raises (timer thread).

        * The default sink is not the EQ sink while the EQ child runs
          (something else made another sink the default): put it back —
          the same step the routing after a start does — and say so.
        * Streams linked straight to the hardware sink (or to the echo
          canceller's reference sink, the EQ's target while AEC runs):
          one WARNING per new set, kept for GET /api/audio/dsp
          (``status.eq_bypass``) — the EQ, effects and volume do not apply
          to them. Not moved by force: a stream pinned to the card (e.g. an
          app started with an explicit device) is a configuration matter.
        * The phone's A2DP input (``bluez_input.*``) linked straight to the
          card: BCM owns that linking (_link_bt_sources), so the dry link
          is removed (:meth:`_fix_bt_direct_links`). ``relink`` False = the
          one follow-up check: it still removes a dry copy whose EQ link
          now exists, but links nothing new (no loop of re-checks).
        """
        try:
            if self._stopping or not self._eq_child_alive():
                self._eq_bypass = []
                return
            rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
            if rc != 0:
                return
            objects = _pw_dump_objects(out)
            if not objects:
                return
            default = default_sink_name(objects)
            if (default is not None and default != EQ_SINK_NAME
                    and sink_node_id(objects, EQ_SINK_NAME) is not None):
                log.warning("Default sink is %s, not %s — music would skip the EQ; "
                            "making %s the default again", default, EQ_SINK_NAME,
                            EQ_SINK_NAME)
                self._set_default_sink_by_name(EQ_SINK_NAME)
            direct = [n for n in (self._hw_sink, self._eq_target_override) if n]
            if self._fix_bt_direct_links(objects, direct, relink):
                # Links changed: judge the graph as it is now.
                rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
                fresh = _pw_dump_objects(out) if rc == 0 else []
                objects = fresh or objects
            bypass = eq_bypass_streams(objects, direct)
            if bypass and bypass != self._eq_bypass:
                log.warning(
                    "EQ bypassed: %s play(s) straight into %s, not into %s — the "
                    "EQ, effects and BCM volume do not reach it. Check `pw-link -l` "
                    "and `pw-dump | grep -n target.object` (docs § 14.3).",
                    ", ".join(bypass), " / ".join(direct), EQ_SINK_NAME)
            elif not bypass and self._eq_bypass:
                log.info("EQ routing OK again: no stream bypasses %s", EQ_SINK_NAME)
            self._eq_bypass = bypass
        except Exception:
            log.debug("Routing check failed", exc_info=True)

    def _recheck_routing(self) -> None:
        """The one follow-up check after a re-link (links nothing new)."""
        self._check_routing(relink=False)

    def _fix_bt_direct_links(self, objects: list[dict], direct: list[str],
                             relink: bool) -> bool:
        """Remove the phone's A2DP input -> card links (a dry copy past the
        EQ). Returns True when a link was changed.

        Happens when the session policy linked ``bluez_input.*`` to the card
        while the EQ sink was away (EQ child restart on a mode switch) and
        _link_bt_sources then added the EQ link next to it: the phone plays
        twice, once dry — the EQ seems to do nothing.

        * The source is ALSO linked into ``bcm_eq_sink``: the direct link is
          removed (``pw-link -d <link id>``; the id is a pw-dump integer,
          checked again). No gap: the EQ path keeps playing.
        * Only the direct link: link it into the EQ sink first and leave
          the direct one to a single follow-up check — removing it before
          the EQ link exists would silence the phone.
        Only while the EQ sink exists (the caller checked the child is
        alive); never touches SCO, application streams or BCM's own nodes.
        """
        if sink_node_id(objects, EQ_SINK_NAME) is None:
            return False
        changed = False
        relinked: set[str] = set()
        for link in bt_direct_links(objects, direct):
            src, link_id = link["source"], link["link_id"]
            if not _NODE_NAME_RE.match(src) or not _NODE_ID_RE.match(link_id):
                continue
            if link["via_eq"]:
                rc, _, err = _run_cmd(["pw-link", "-d", link_id])
                if rc == 0:
                    changed = True
                    log.warning("EQ bypass removed: %s was linked straight into the "
                                "card next to %s (link %s, a dry copy that masks "
                                "the EQ)", src, EQ_SINK_NAME, link_id)
                else:
                    log.debug("pw-link -d %s: %s", link_id, err.strip())
            elif relink and src not in relinked:
                relinked.add(src)
                self._link_stereo(src, EQ_SINK_NAME)
                changed = True
        if relinked:
            self._schedule_routing_check(relink=False)
        return changed

    def _stop_eq_dsp(self) -> None:
        if self._eq_proc is None:
            return
        try:
            self._eq_proc.terminate()
            try:
                self._eq_proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._eq_proc.kill()
                self._eq_proc.wait(timeout=2)
        except Exception:
            pass
        self._eq_proc = None
        # Nothing runs now: the API must not report the old layout as active.
        self._eq_running_channels = 0
        self._eq_running_matrix = False
        self._eq_running_dsp = False
        self._eq_running_limiter = False
        self._eq_node_cache = (None, None)

    def stop(self) -> None:
        """Cleanup — stop the EQ DSP child and hand the output back.

        Without this the `pipewire -c` child outlives BCM and WirePlumber is
        left with a default sink that points at a node about to disappear.
        """
        self._stopping = True
        # Under the lock: a restart that passed its _stopping check before
        # we set it finishes first (and its re-check stops the next one).
        with self._eq_lock:
            self._stop_eq_dsp()
        if self._available and self._hw_sink_id:
            _run_cmd(["wpctl", "set-default", self._hw_sink_id])

    def set_fader(self, fader: int) -> bool:
        """Front/rear fader, -10 (rear only) .. +10 (front only), applied live.

        Real only with ``audio.channels: 4`` (quad graph). In the jvc_aux
        output mode it is masked (the JVC has its own fader): kept and saved
        for the TDA mode. Careful with a legacy ``channels: 2`` config: there
        a NEGATIVE fader still turns the front (= everything) down.
        """
        fader = clamp_int(fader, FADER_MIN, FADER_MAX)
        if fader is None:
            log.warning("Ignoring a non-numeric fader value")
            return False
        self._fader = fader
        self._update_dsp(only_channels=True)
        self._event_bus.publish("audio.fader", fader)
        self._persist("fader", fader)
        log.info("Fader: %+d", fader)
        return True

    def set_balance(self, balance: int) -> bool:
        """Left/right balance, -10 (left only) .. +10 (right only), applied live."""
        balance = clamp_int(balance, BALANCE_MIN, BALANCE_MAX)
        if balance is None:
            log.warning("Ignoring a non-numeric balance value")
            return False
        self._balance = balance
        self._update_dsp(only_channels=True)
        self._event_bus.publish("audio.balance", balance)
        self._persist("balance", balance)
        log.info("Balance: %+d", balance)
        return True

    def set_rear(self, mode: Any = None, width: Any = None, delay_ms: Any = None) -> bool:
        """Rear of the quad graph: mode / width (%) / delay (ms), applied live.

        Any argument left as None keeps its value. All given values are
        validated before anything changes (an unknown mode or a non-number
        rejects the whole call); numbers are clamped. Takes effect only on a
        running quad graph with the rear matrix (PipeWire >= 1.0); otherwise
        the values are kept and saved, and the rear stays a copy of the front.
        """
        if mode is not None and valid_rear_mode(mode, None) is None:
            log.warning("Ignoring an unknown rear mode")
            return False
        w = d = None
        if width is not None:
            w = clamp_int(width, REAR_WIDTH_MIN, REAR_WIDTH_MAX)
            if w is None:
                log.warning("Ignoring a non-numeric rear width")
                return False
        if delay_ms is not None:
            d = clamp_int(delay_ms, REAR_DELAY_MIN_MS, REAR_DELAY_MAX_MS)
            if d is None:
                log.warning("Ignoring a non-numeric rear delay")
                return False
        if mode is not None:
            self._rear_mode = mode
        if w is not None:
            self._rear_width = w
        if d is not None:
            self._rear_delay_ms = d
        self._update_dsp(only_rear=True)
        self._event_bus.publish("audio.rear", self.rear_settings)
        if mode is not None:
            self._persist("rear_mode", self._rear_mode)
        if w is not None:
            self._persist("rear_width", self._rear_width)
        if d is not None:
            self._persist("rear_delay_ms", self._rear_delay_ms)
        log.info("Rear: %s, width %d%%, delay %d ms",
                 self._rear_mode, self._rear_width, self._rear_delay_ms)
        return True

    @property
    def rear_settings(self) -> dict[str, Any]:
        """``{"mode", "width", "delay_ms"}`` as set (the API / UI values)."""
        return {"mode": self._rear_mode, "width": self._rear_width,
                "delay_ms": self._rear_delay_ms}

    # ------------------------------------------------------------------
    # JVC-style settings (effects, HPF, DTA, per-source volume adjust)
    # ------------------------------------------------------------------

    def set_dsp(self, **changes: Any) -> bool:
        """Change JVC-style settings, applied live; True when applied.

        Keys (all optional, see audio_state.DSP_KEYS): loudness 0..2,
        bass_boost 0..5, vol_link bool, sound_response 0..3, sound_lift
        off/low/middle/high, space_enhance off/small/medium/large,
        hpf_front_hz / hpf_rear_hz (dsp.HPF_CHOICES, 0 = THROUGH),
        hpf_front_slope / hpf_rear_slope 12|24, dta_position, dta_car,
        dta_distances / dta_gains (partial {position: {speaker: n}}),
        volume_adjust (partial {source: dB}), limiter auto|off.

        Everything is validated BEFORE anything changes (an unknown key or
        a bad value rejects the whole call); numbers are clamped. Only the
        graph controls a change affects are sent (always with the preamp,
        whose headroom follows the boosts).
        """
        parsed = parse_dsp_changes(changes)
        if parsed is None:
            log.warning("Ignoring invalid DSP settings")
            return False
        if not parsed:
            return True
        new = copy.deepcopy(self._dsp)
        for key, value in parsed.items():
            if key in ("dta_distances", "dta_gains"):
                for pos, row in value.items():
                    new[key][pos].update(row)
            elif key == "volume_adjust":
                new[key].update(value)
            else:
                new[key] = value
        if "dta_car" in parsed and parsed["dta_car"] != self._dsp["dta_car"] \
                and "dta_distances" not in parsed:
            # A different car type brings its own distance table.
            new["dta_distances"] = dsp.default_dta_distances(parsed["dta_car"])
        changed = [k for k in new if new[k] != self._dsp[k]]
        self._dsp = new
        if "limiter" in changed:
            if new["limiter"] == "auto":
                # A deliberate "on" is a fresh chance (after installing the
                # plugin, or a one-off failure).
                self._limiter_failed = False
                self._limiter_fail_count = 0
            # The limiter nodes are a topology change: restart the child
            # (it renders every other changed value too).
            self._apply_eq_dsp(self._effective_gains(EQ_PRESETS[self._current_eq]))
        elif changed:
            prefixes = _dsp_prefixes(changed)
            # The DTA delays go through the debounced update: a changed
            # "Delay (s)" moves the delay line's read pointer (a tick), and
            # the distances are knob targets sent on every 1 cm step.
            self._update_dsp(only=tuple(p for p in prefixes if p != "td_"))
            if "td_" in prefixes:
                self._schedule_dynamic()
        self._event_bus.publish("audio.dsp", self.dsp_settings)
        for key in changed:
            self._persist(key, copy.deepcopy(new[key]))
        log.info("DSP settings changed: %s", ", ".join(changed) or "nothing")
        return True

    @property
    def eq_reserve_db(self) -> float:
        """The active output mode's fixed EQ reserve as configured (dB,
        whole steps; shown on the Audio screen even while the DSP stages
        are off — :meth:`_eq_reserve_db` is what the graph uses)."""
        return dsp.valid_eq_reserve(self._profile.get("eq_headroom_db", 0.0))

    def set_eq_reserve(self, value: Any) -> bool:
        """Audio → Głośność → "Zapas na korektor": the active output mode's
        fixed EQ reserve (``eq_headroom_db``, see "EQ headroom reserve" in
        src/audio/dsp.py), applied live and saved; True when applied.

        Only a whole number 0..dsp.EQ_RESERVE_MAX_DB is accepted (bool,
        text, NaN, fractions or out-of-range values are refused, nothing
        changes). The value is stored as the per-mode profile override
        ``audio.output_profiles.<mode>.eq_headroom_db`` (the local.yaml
        place a hand edit uses), so a switch to the other mode and back
        finds it again. Only the preamp moves: a reserve shifts the level,
        never the tilt of the EQ (the bands stay as they are).
        """
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or float(value) != int(value) \
                or not 0 <= value <= dsp.EQ_RESERVE_MAX_DB:
            log.warning("Ignoring an invalid EQ reserve")
            return False
        new = float(int(value))
        if self._profile.get("eq_headroom_db") == new:
            return True
        self._profile["eq_headroom_db"] = new
        # Preamp only (pre_ is always in the update; no other prefix).
        self._update_dsp(only=_dsp_prefixes([]))
        self._persist(eq_reserve_key(self._output_mode), new)
        self._event_bus.publish("audio.dsp", self.dsp_settings)
        log.info("EQ reserve (%s): %.0f dB", self._output_mode, new)
        return True

    def dta_reset(self) -> bool:
        """DTA RESET: the car preset's distances and 0 dB gains for the
        selected listening position (nothing to reset with "off")."""
        pos = self._dsp["dta_position"]
        if pos not in dsp.DTA_TABLE_POSITIONS:
            return True
        preset = dsp.default_dta_distances(self._dsp["dta_car"])
        return self.set_dsp(dta_distances={pos: preset[pos]},
                            dta_gains={pos: {sp: 0 for sp in dsp.SPEAKERS}})

    @property
    def dsp_settings(self) -> dict[str, Any]:
        """The JVC-style settings as set (a deep copy, API / UI values)."""
        return copy.deepcopy(self._dsp)

    @property
    def dsp_status(self) -> dict[str, Any]:
        """What the DSP does right now (computed values, for the API)."""
        fx = self._effects()
        quad, space = self._layout()
        head = self._headroom(fx, quad=quad, matrix=space)
        adjust = head["adjust_db"]
        dta = self._dta()
        return {
            "enabled": self._dsp_enabled,
            "active": self._dsp_active(),
            "running": bool(self._eq_running_dsp),
            "reason": ("disabled" if not self._dsp_enabled else
                       "dsp_failed" if self._dsp_failed else ""),
            "space_available": space,
            "effects_db": {"low": fx["low_db"], "mid": fx["mid_db"], "high": fx["high_db"]},
            "loudness_amount": round(fx["loudness_amount"], 3),
            "vol_link_amount": round(fx["vol_link_amount"], 3),
            "peak_db": round(head["peak_db"], 2),
            # headroom_db: what the settings need at full scale;
            # attenuation_db: what the preamp takes away at this volume,
            # reserve_db (the profile's fixed EQ reserve) included — the
            # part above the reserve is what the EQ costs at this volume.
            "headroom_db": head["headroom_db"],
            "attenuation_db": head["attenuation_db"],
            "reserve_db": head["reserve_db"],
            # Music streams playing straight into the card (the EQ does not
            # reach them), from the last routing check; [] = none seen.
            "eq_bypass": list(self._eq_bypass),
            "source": self.active_source,
            "source_adjust_db": adjust,
            "call_active": self._call_busy,
            "preamp_db": round(adjust - head["attenuation_db"], 2),
            "dta_delay_ms": {ch: round(v * 1000.0, 3) for ch, v in dta["delay_s"].items()},
            "dta_gain_db": {ch: round(20.0 * math.log10(max(v, 1e-6)), 2)
                            for ch, v in dta["gain"].items()},
            "hpf_nodes_hz": {pair: list(dsp.hpf_node_freqs(self._dsp[f"hpf_{pair}_hz"],
                                                           self._dsp[f"hpf_{pair}_slope"]))
                             for pair in ("front", "rear")},
            # The peak limiter: mode, plugin found, in the running graph,
            # why not ("" / off / missing_plugin / failed / no_dsp).
            "limiter": self._limiter_status(),
            "output_mode": self._output_mode,
        }

    # Volume / source dependent controls: debounced, off the bus thread.

    def _schedule_dynamic(self) -> None:
        """(Re)arm the debounced update of the preamp and effect shelves.

        Cheap and non-blocking (safe in an event-bus callback): one timer at
        a time, a later call only moves the deadline (bounded by
        DYNAMIC_MAX_WAIT_S), the timer re-arms itself when it fires early."""
        if not (self._available and self._eq_dsp_enabled and self._dsp_active()):
            return
        with self._dyn_lock:
            now = self._clock()
            if self._dyn_timer is None:
                self._dyn_first = now
                self._dyn_deadline = now + DYNAMIC_DELAY_S
                self._arm_dynamic_locked(DYNAMIC_DELAY_S)
            else:
                self._dyn_deadline = min(now + DYNAMIC_DELAY_S,
                                         self._dyn_first + DYNAMIC_MAX_WAIT_S)

    def _schedule_preamp_now(self) -> None:
        """Send the preamp alone, now, from a timer thread (no debounce).

        For changes that may need MORE attenuation right away (the volume
        rose) or that the listener should hear at once (a source switch, a
        call): source events are rare and the volume path only calls this
        when turning up. One pending update at a time; it reads the state
        when it runs, so a burst of calls is one pw-cli call. The value is
        sent as one unramped mixer step (no biquad reset, no pop)."""
        if not (self._available and self._eq_dsp_enabled and self._dsp_active()):
            return
        with self._dyn_lock:
            if self._pre_pending:
                return
            self._pre_pending = True
        timer = self._timer_factory(0.0, self._on_preamp_timer)
        try:
            timer.daemon = True
        except Exception:
            pass
        timer.start()

    def _on_preamp_timer(self) -> None:
        with self._dyn_lock:
            self._pre_pending = False
        try:
            self._update_dsp(only=("pre_",), changed_only=True, cover_sent=True)
        except Exception:
            log.exception("DSP: preamp update failed")

    def _arm_dynamic_locked(self, delay: float) -> None:
        timer = self._timer_factory(max(0.0, delay), self._on_dynamic_timer)
        try:
            timer.daemon = True
        except Exception:
            pass
        self._dyn_timer = timer
        timer.start()

    def _on_dynamic_timer(self) -> None:
        with self._dyn_lock:
            remaining = self._dyn_deadline - self._clock()
            if remaining > 1e-3:
                self._arm_dynamic_locked(remaining)    # the deadline moved
                return
            self._dyn_timer = None
        try:
            self._update_dsp(only=_DYNAMIC_PREFIXES, changed_only=True)
        except Exception:
            log.exception("DSP: volume-linked update failed")

    # Source callbacks: record, then send the preamp at once (rare events;
    # the new source should not start at the old source's offset).

    def _on_source_changed(self, topic: str, value: Any, timestamp: float) -> None:
        self._selected_source = value if isinstance(value, str) and \
            value in dsp.VOLUME_ADJUST_SOURCES + ("system",) else None
        self._schedule_preamp_now()

    def _on_openauto_status(self, topic: str, value: Any, timestamp: float) -> None:
        connected = value == "connected"
        if connected != self._aa_connected:
            self._aa_connected = connected
            self._schedule_preamp_now()
            if connected:
                # AA's audio stream appears now: is it on the EQ sink?
                self._schedule_routing_check()

    def _on_bt_media_playing(self, topic: str, value: Any, timestamp: float) -> None:
        playing = value is True
        if playing != self._bt_playing:
            self._bt_playing = playing
            self._schedule_preamp_now()
            if playing:
                # The phone's A2DP stream plays: is it on the EQ sink?
                self._schedule_routing_check()

    def _on_own_player(self, topic: str, value: Any, timestamp: float) -> None:
        # Published about once a second while playing: act on changes only.
        playing = isinstance(value, dict) and value.get("playing") is True
        if playing != (topic in self._own_sounding):
            (self._own_sounding.add if playing else self._own_sounding.discard)(topic)
            if playing:
                threading.Thread(target=self._pin_own_player_unity, args=(topic,),
                                 daemon=True, name="own-player-volume").start()
        active = isinstance(value, dict) and value.get("active") is True
        if active == (topic in self._own_playing):
            return
        (self._own_playing.add if active else self._own_playing.discard)(topic)
        self._schedule_preamp_now()

    def _pin_own_player_unity(self, topic: str) -> None:
        """Set the stream of BCM's own player to volume 1.0 (100 %).

        WirePlumber remembers a volume per application and gives it to every
        new stream of that application. A value that once got low (ducked
        when BCM was killed, changed in a mixer) would keep the video quiet
        for ever: there is no slider for it anywhere in BCM. The car's volume
        is the master volume, so this one always belongs at 100 %.
        Runs on its own thread; never raises.
        """
        try:
            for attempt in range(OWN_STREAM_ATTEMPTS):
                if attempt:
                    time.sleep(OWN_STREAM_DELAY)
                if self._stopping or topic not in self._own_sounding:
                    return
                if self._eq_proc is None and self._music_ducked():
                    continue        # no EQ: MusicDucker is holding this very stream down
                rc, out, _ = _run_cmd(["pw-dump"], timeout=8.0)
                streams = own_player_streams(_pw_dump_objects(out) if rc == 0 else [], topic)
                if not streams:
                    continue
                for st in streams:
                    if st["muted"]:
                        _run_cmd(["wpctl", "set-mute", st["id"], "0"])
                    if st["volume"] is not None and abs(st["volume"] - 1.0) < 0.01:
                        continue
                    rc, _, err = _run_cmd(["wpctl", "set-volume", st["id"], "1.0"])
                    if rc != 0:
                        log.warning("%s: wpctl set-volume 1.0 failed: %s",
                                    st["name"], err.strip())
                    else:
                        log.info("%s: stream volume %s -> 1.0", st["name"],
                                 "?" if st["volume"] is None else f"{st['volume']:.3f}")
                return
        except Exception:
            log.warning("Own player volume pin failed", exc_info=True)

    def _music_ducked(self) -> bool:
        """DuckingManager holds the music down right now (a spoken warning)."""
        get_last = getattr(self._event_bus, "get_last", None)
        last = get_last("audio.music_gain") if callable(get_last) else None
        return bool(last) and db_to_gain(last[0]) < 0.999

    def _seed_source_state(self) -> None:
        """Take the source state from the bus's last values: the audio
        module may (re)start after Android Auto connected or A2DP started
        playing, and the offset must apply now, not at the next event."""
        get_last = getattr(self._event_bus, "get_last", None)
        if not callable(get_last):
            return              # a test double without it
        for topic, cb in (("multimedia.openauto_status", self._on_openauto_status),
                          ("bt.media_playing", self._on_bt_media_playing),
                          (now_playing.TOPIC_LOCAL, self._on_own_player),
                          (now_playing.TOPIC_VIDEO, self._on_own_player),
                          ("audio.source_changed", self._on_source_changed)):
            try:
                last = get_last(topic)
                if last:
                    cb(topic, last[0], last[1])
            except Exception:
                log.debug("DSP: cannot seed %s from the bus", topic, exc_info=True)
        try:
            # Only the flag: _on_call_state would also start a route check.
            last = get_last("bt.call_state")
            if last:
                state = last[0].strip().lower() if isinstance(last[0], str) else ""
                self._call_busy = state not in _CALL_IDLE_STATES
        except Exception:
            log.debug("DSP: cannot seed the call state from the bus", exc_info=True)

    @property
    def bass(self) -> int:
        return self._bass

    @property
    def treble(self) -> int:
        return self._treble

    @property
    def mid(self) -> int:
        return self._mid

    @property
    def fader(self) -> int:
        return self._fader

    @property
    def balance(self) -> int:
        return self._balance

    @property
    def current_eq_preset(self) -> str:
        return self._current_eq

    def list_sinks(self) -> list[dict[str, str]]:
        """List available audio sinks."""
        if not self._available:
            return [{"id": "0", "name": "simulated_sink", "description": "Simulated Output"}]

        sinks = []
        rc, out, _ = _run_cmd(["pw-cli", "list-objects", "Node"])
        if rc == 0:
            # Simplified parsing — in production would use pw-dump JSON
            for line in out.splitlines():
                if "node.name" in line:
                    name = line.split("=")[-1].strip().strip('"')
                    sinks.append({"name": name})
        return sinks


# ── Real ducking (Partia 12, src/audio/voice_announce.py) ───────────────────
#
# DuckingManager (src/audio/ducking.py) has always computed how far the music
# should go down (VOICE -12 dB, PARKING -18 dB, PHONE -15 dB) and published
# ``audio.music_gain`` — and nothing applied it. MusicDucker does, without
# touching the driver's volume:
#
# * EQ chain running (the normal case): the volume of the chain's OUTPUT
#   stream ``bcm_eq_sink_output``. It sits after the user's level (which
#   lives on bcm_eq_sink, the default sink), so the two multiply and the
#   volume slider never jumps. Everything that plays music — Android Auto,
#   Bluetooth A2DP, mpv — goes through the chain, the voice does not
#   (PipeWireController.voice_sink()), so only the music goes down.
# * No EQ chain: every playback stream except ours (node.name / application
#   name ``bcm_voice``), except call streams (media.role Phone /
#   Communication) and except BCM's own internal streams (``bcm_*``: the
#   echo canceller's playback, which carries the voice while the AEC runs,
#   and a chain output in a restart window — ducking them would duck the
#   voice or the music twice).
#
# Volumes go through ``wpctl set-volume``, whose number is on the CUBIC
# mixer scale (the percentage pavucontrol / GNOME show), not linear
# amplitude: linear gain g is sent as g ** (1/3) — otherwise -12 dB would
# land at about -36 dB and the parking -18 dB at about -54 dB (silence).
#
# After a call the fade-back DuckingManager publishes for PHONE (it starts
# at -15 dB) is ignored: the music was never ducked during the call, so
# following it would make an audible dip just as the call ends.
#
# Never during a phone call: the HFP downlink is routed into bcm_eq_sink as
# well, so ducking the chain would make the caller 15 dB quieter. A call
# forces gain 1.0 (and the voice module never speaks during one anyway).
#
# Restoring to 1.0 is the important half: at the end of every ducking
# episode, on stop(), and at start-up for what a crashed BCM left behind
# (WirePlumber's restore-stream would otherwise remember a ducked volume
# for the next session) — the names ducked are kept in a small state file.

VOICE_NODE_NAME = "bcm_voice"
EQ_OUTPUT_NODE = f"{EQ_SINK_NAME}_output"
DUCK_STATE_PATH = "data/voice_duck_state.json"
#: How long resolved node ids are reused within one ducking episode (the
#: fade-back publishes 20 steps a second — not 20 pw-dumps).
DUCK_RESOLVE_TTL_S = 2.0
#: Below -60 dB is silence anyway; DuckingManager never goes under -18 dB.
_DUCK_MIN_DB = -60.0
#: A restore to 1.0 that failed (busy PipeWire, wpctl timeout) is retried
#: after these pauses, then given up on (the state file stays for the next
#: start-up restore) — never a stuck, quiet music path without a retry.
DUCK_RESTORE_BACKOFF_S = (1.0, 2.0, 4.0, 8.0)
#: DuckingManager's PHONE level — see the block above.
_PHONE_DUCK_DB = DUCK_LEVELS[Priority.PHONE]
_INTERNAL_NODE_PREFIX = "bcm_"
_CALL_IDLE_STATES = ("", "idle", "ended", "disconnected", "none")
_NO_DUCK_ROLES = ("phone", "communication")
_NODE_NAME_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,128}$")
_NODE_ID_RE = re.compile(r"^[0-9]{1,9}$")


def db_to_gain(db: Any) -> float:
    """``audio.music_gain`` (dB, ≤ 0) → linear volume 0..1; garbage → 1.0."""
    import math
    if isinstance(db, bool) or not isinstance(db, (int, float)):
        return 1.0
    db = float(db)
    if not math.isfinite(db):
        return 1.0
    db = max(_DUCK_MIN_DB, min(0.0, db))
    return 10.0 ** (db / 20.0)


def _is_voice_node(props: dict) -> bool:
    return any(props.get(k) == VOICE_NODE_NAME
               for k in ("node.name", "application.name", "media.name"))


def duck_targets(objects: list[dict], eq_running: bool) -> list[tuple[str, str]]:
    """``[(node id, node.name)]`` that carry the music (see the block above)."""
    out: list[tuple[str, str]] = []
    for obj in objects:
        if obj.get("type") != "PipeWire:Interface:Node":
            continue
        oid = obj.get("id")
        if isinstance(oid, bool) or not isinstance(oid, int) or oid < 0:
            continue
        props = _obj_props(obj)
        name = props.get("node.name")
        name = name if isinstance(name, str) and _NODE_NAME_RE.match(name) else ""
        if eq_running:
            if name == EQ_OUTPUT_NODE:
                out.append((str(oid), name))
            continue
        if props.get("media.class") != "Stream/Output/Audio" or _is_voice_node(props):
            continue
        if name.startswith(_INTERNAL_NODE_PREFIX):
            continue
        role = props.get("media.role")
        if isinstance(role, str) and role.lower() in _NO_DUCK_ROLES:
            continue
        out.append((str(oid), name))
    return out


class MusicDucker:
    """Applies ``audio.music_gain`` to the music path (see the block above).

    The bus callbacks only record the wanted gain; one worker thread runs
    pw-dump / wpctl and always applies the NEWEST value (a fade step that is
    already outdated is skipped, so a slow PipeWire never builds a backlog).
    ``runner`` is ``_run_cmd``'s signature — the seam the tests use.
    """

    def __init__(self, controller: Any, event_bus: Any, *, runner=None,
                 state_path: Optional[str] = DUCK_STATE_PATH,
                 clock=time.monotonic, startup_wait_s: float = 30.0):
        self._pw = controller
        self._bus = event_bus
        self._run = runner or _run_cmd
        self._state_path = state_path
        self._clock = clock
        self._startup_wait_s = startup_wait_s
        self._cond = threading.Condition()
        # apply() / restore_all() run in the worker AND in stop() (a worker
        # stuck in a slow wpctl): one at a time.
        self._apply_lock = threading.RLock()
        self._target = 1.0
        self._pending = False
        self._call_bus = False        # audio.phone_call
        self._call_state = False      # bt.call_state
        self._stopping = False
        self._thread: Optional[threading.Thread] = None
        self._ducked: dict[str, str] = {}      # node id -> node.name
        self._resolved_at: Optional[float] = None
        self._applied = 1.0
        self._restore_attempts = 0              # failed restores retried so far
        self._phone_level = False               # audio.duck_level == PHONE level
        self._subs = (("audio.music_gain", self._on_gain),
                      ("audio.duck_level", self._on_duck_level),
                      ("audio.phone_call", self._on_phone_call),
                      ("bt.call_state", self._on_call_state))

    # -- bus callbacks (publisher's thread: record and wake only) ----------
    def _on_gain(self, topic: str, value: Any, timestamp: float) -> None:
        with self._cond:
            self._target = db_to_gain(value)
            self._pending = True
            self._cond.notify_all()

    def _on_duck_level(self, topic: str, value: Any, timestamp: float) -> None:
        # While DuckingManager's level is the PHONE one (the call itself and
        # its fade-back afterwards) the music stays at 1.0 — see the block
        # above. Any other level (parking still on, a voice) ends that.
        phone = (not isinstance(value, bool) and isinstance(value, (int, float))
                 and abs(float(value) - _PHONE_DUCK_DB) < 1e-6)
        with self._cond:
            self._phone_level = phone
            self._pending = True
            self._cond.notify_all()

    def _on_phone_call(self, topic: str, value: Any, timestamp: float) -> None:
        with self._cond:
            self._call_bus = bool(value)
            self._pending = True
            self._cond.notify_all()

    def _on_call_state(self, topic: str, value: Any, timestamp: float) -> None:
        state = value.strip().lower() if isinstance(value, str) else ""
        with self._cond:
            self._call_state = state not in _CALL_IDLE_STATES
            self._pending = True
            self._cond.notify_all()

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        for topic, cb in self._subs:
            self._bus.subscribe(topic, cb)
        self._thread = threading.Thread(target=self._loop, name="bcm-music-ducker",
                                        daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        """Unsubscribe, end the worker and put every ducked node back to 1.0."""
        for topic, cb in self._subs:
            try:
                self._bus.unsubscribe(topic, cb)
            except Exception:
                pass
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        # The worker restores on its way out; this covers a worker that is
        # stuck in a slow wpctl (restore twice is harmless: 1.0 is 1.0).
        self.restore_all()

    @property
    def applied_gain(self) -> float:
        return self._applied

    @property
    def mode(self) -> str:
        """'eq' (chain output), 'streams' (no EQ chain) or 'off' (no PipeWire)."""
        if not getattr(self._pw, "available", False):
            return "off"
        return "eq" if self._eq_running() else "streams"

    # -- worker ------------------------------------------------------------
    def _loop(self) -> None:
        try:
            self.restore_leftovers()
        except Exception:
            log.exception("Ducking: start-up restore failed")
        while True:
            retry = False
            with self._cond:
                while not self._pending and not self._stopping:
                    pause = self._retry_pause()
                    if pause is None:
                        self._cond.wait()
                    elif not self._cond.wait(pause):
                        retry = True            # a failed restore is due again
                        break
                if self._stopping:
                    break
                if not retry:
                    self._pending = False
                    call = self._call_bus or self._call_state or self._phone_level
                    gain = 1.0 if call else self._target
            try:
                if retry:
                    self._retry_restore()
                else:
                    self.apply(gain)
            except Exception:
                log.exception("Ducking: applying gain failed")
        self.restore_all()

    def _retry_pause(self) -> Optional[float]:
        """Seconds until the next retry of a failed restore, or None."""
        if not self._ducked or self._applied < 0.999 \
                or self._restore_attempts >= len(DUCK_RESTORE_BACKOFF_S):
            return None
        return DUCK_RESTORE_BACKOFF_S[self._restore_attempts]

    def _eq_running(self) -> bool:
        try:
            return self._pw.music_sink() == EQ_SINK_NAME
        except Exception:
            return False

    def _dump(self) -> list[dict]:
        rc, out, _err = self._run(["pw-dump"], timeout=3.0)
        return _pw_dump_objects(out) if rc == 0 else []

    def _set(self, node_id: str, gain: float) -> bool:
        if not _NODE_ID_RE.match(node_id):
            return False
        # wpctl set-volume takes the CUBIC mixer scale (wpctl switches the
        # mixer API to it), so linear amplitude g is sent as g ** (1/3);
        # sending g itself would duck -12 dB to about -36 dB.
        vol = max(0.0, min(1.0, float(gain))) ** (1.0 / 3.0)
        rc, _out, _err = self._run(["wpctl", "set-volume", node_id, f"{vol:.3f}"])
        return rc == 0

    def _nodes_named(self, names: set[str]) -> Optional[list[tuple[str, str]]]:
        """``[(id, name)]`` of the nodes called ``names`` in a fresh pw-dump;
        None when pw-dump itself failed (unknown is not the same as gone)."""
        rc, out, _err = self._run(["pw-dump"], timeout=3.0)
        if rc != 0:
            return None
        found: list[tuple[str, str]] = []
        for obj in _pw_dump_objects(out):
            if obj.get("type") != "PipeWire:Interface:Node":
                continue
            oid = obj.get("id")
            if isinstance(oid, bool) or not isinstance(oid, int) or oid < 0:
                continue
            name = _obj_props(obj).get("node.name")
            if isinstance(name, str) and name in names:
                found.append((str(oid), name))
        return found

    def apply(self, gain: float) -> None:
        """Set the music path to ``gain`` (1.0 = restore everything)."""
        gain = max(0.0, min(1.0, float(gain)))
        if gain >= 0.999:
            self.restore_all()
            return
        if not getattr(self._pw, "available", False):
            return
        with self._apply_lock:
            self._apply_locked(gain)

    def _apply_locked(self, gain: float) -> None:
        now = self._clock()
        if self._ducked and self._resolved_at is not None \
                and now - self._resolved_at < DUCK_RESOLVE_TTL_S:
            targets = list(self._ducked.items())
        else:
            targets = duck_targets(self._dump(), self._eq_running())
            self._resolved_at = now
            # The mode can flip mid-episode (EQ child started or died while
            # ducked: streams ↔ eq). Nodes ducked under the old mode are not
            # in the new targets — put them back to 1.0 now, or they would
            # stay turned down with nothing left that remembers them. A
            # failed restore means the node is gone (nothing to restore).
            new_ids = {node_id for node_id, _name in targets}
            for node_id, name in list(self._ducked.items()):
                if node_id not in new_ids and not self._set(node_id, 1.0):
                    log.debug("Ducking: stale node %s (%s) already gone", node_id, name)
        ok: dict[str, str] = {}
        failed = False
        for node_id, name in targets:
            if self._set(node_id, gain):
                ok[node_id] = name
            else:
                failed = True
        # A node that failed is gone (EQ child restarted by a preset change,
        # stream ended): resolve afresh on the next step.
        if failed:
            self._resolved_at = None
        self._ducked = ok
        self._applied = gain
        self._restore_attempts = 0
        self._save_state()

    def restore_all(self) -> bool:
        """Every node this ducker turned down back to 1.0; clears the state.

        A node whose restore failed stays listed (and in the state file) so
        the worker retries it (``DUCK_RESTORE_BACKOFF_S``) — False then."""
        with self._apply_lock:
            failed = {nid: name for nid, name in list(self._ducked.items())
                      if not self._set(nid, 1.0)}
            self._resolved_at = None
            self._applied = 1.0
            self._restore_attempts = 0
            if failed:
                log.warning("Ducking: restoring %d node(s) failed, will retry",
                            len(failed))
                self._ducked = failed
                self._save_state()
                with self._cond:
                    self._cond.notify_all()     # the worker picks up the retry
                return False
            self._ducked = {}
            self._clear_state()
            return True

    def _retry_restore(self) -> None:
        """One retry of a failed restore, re-resolved by node.name (ids of a
        restarted EQ child or a re-opened stream are new)."""
        with self._apply_lock:
            if not self._ducked or self._applied < 0.999:
                return                          # a new duck took over
            self._restore_attempts += 1
            names = {n for n in self._ducked.values() if n}
            if self._eq_running():
                names.add(EQ_OUTPUT_NODE)
            nodes = self._nodes_named(names)
            if nodes is None:                   # pw-dump failed: still unknown
                failed = dict(self._ducked)
            else:
                # A name no longer in the graph is gone, i.e. not ducked.
                failed = {nid: name for nid, name in nodes if not self._set(nid, 1.0)}
            if not failed:
                self._ducked = {}
                self._restore_attempts = 0
                self._clear_state()
                return
            self._ducked = failed
            self._save_state()
            if self._restore_attempts >= len(DUCK_RESTORE_BACKOFF_S):
                # Given up for this run; the state file stays, so the next
                # start-up restore (restore_leftovers) still covers it.
                log.warning("Ducking: restoring %d node(s) failed %d times, giving up "
                            "until the next start", len(failed), self._restore_attempts)
                self._ducked = {}
                self._restore_attempts = 0

    def restore_leftovers(self) -> None:
        """After a crash: the chain output and the streams named in the state
        file back to 1.0. Waits (bounded) for the audio output to be set up,
        so the EQ child of THIS run exists."""
        ev = getattr(self._pw, "output_configured", None)
        if ev is not None and hasattr(ev, "wait"):
            ev.wait(self._startup_wait_s)
        names = set(self._load_state())
        names.add(EQ_OUTPUT_NODE)
        if getattr(self._pw, "available", False):
            nodes = self._nodes_named(names)
            if nodes is None:
                return          # pw-dump failed: keep the file for the next try
            for oid, _name in nodes:
                self._set(oid, 1.0)
        self._clear_state()

    # -- state file (names only; ids do not survive a restart) --------------
    def _load_state(self) -> list[str]:
        if not self._state_path:
            return []
        try:
            with open(self._state_path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return []
        names = data.get("names") if isinstance(data, dict) else None
        if not isinstance(names, list):
            return []
        return [n for n in names[:32] if isinstance(n, str) and _NODE_NAME_RE.match(n)]

    def _save_state(self) -> None:
        if not self._state_path:
            return
        import os
        names = sorted({n for n in self._ducked.values() if n})
        try:
            d = os.path.dirname(self._state_path)
            if d:
                os.makedirs(d, exist_ok=True)
            tmp = f"{self._state_path}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"names": names[:32]}, fh)
            os.replace(tmp, self._state_path)
        except OSError:
            log.debug("Ducking: cannot write %s", self._state_path, exc_info=True)

    def _clear_state(self) -> None:
        if not self._state_path:
            return
        import os
        try:
            os.unlink(self._state_path)
        except FileNotFoundError:
            pass
        except OSError:
            log.debug("Ducking: cannot remove %s", self._state_path, exc_info=True)


def restore_duck_leftovers(controller: Any, event_bus: Any, *, runner=None,
                           state_path: Optional[str] = DUCK_STATE_PATH
                           ) -> Optional[threading.Thread]:
    """Crash restore of a ducked music path when no MusicDucker will run.

    Called by start_audio while modules.voice_announce is OFF: a BCM that
    died mid-duck and then had the module switched off would otherwise keep
    the music turned down for good (nothing else touches the chain output).
    Runs in a daemon thread (restore_leftovers waits for the output to be
    set up); the ducker is never start()ed, so it subscribes to nothing.
    """
    import os
    # No state file = nothing was ducked by an earlier run: a production
    # start (module never on) stays exactly as before, no pw-dump / wpctl.
    if not state_path or not os.path.exists(state_path):
        return None
    if not getattr(controller, "available", False):
        return None
    ducker = MusicDucker(controller, event_bus, runner=runner, state_path=state_path)

    def _run() -> None:
        try:
            ducker.restore_leftovers()
        except Exception:
            log.warning("Ducking: start-up restore of leftovers failed", exc_info=True)

    thread = threading.Thread(target=_run, name="bcm-duck-restore", daemon=True)
    thread.start()
    return thread
