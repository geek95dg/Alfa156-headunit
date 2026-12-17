"""JVC-style DSP: effects, HPF, time alignment, per-source volume adjust.

src/audio/dsp.py (the maths), the DSP graph of
pipewire_ctrl._build_filter_chain_conf, the live ``pw-cli set-param``
updates of PipeWireController (set_dsp, set_mid, the debounced
volume/source-dependent update), persistence (audio_state), the
/api/audio/dsp and /api/audio/eq routes, the knob targets, configs, i18n
and docs. Nothing here runs PipeWire: every command goes through a fake
``_run_cmd`` and timers are fired by hand.
"""

import math
import re
import threading
from pathlib import Path

import pytest
import yaml

from src.audio import audio_state as ast
from src.audio import dsp
from src.audio import pipewire_ctrl as pc
from src.audio.audio_state import AudioStateSaver, rear_matrix_params
from src.audio.pipewire_ctrl import EQ_PRESETS, _build_filter_chain_conf
from src.input.knob_focus import TARGETS, valid_target
from tests import test_audio_quad as quad_tests
from tests.test_audio_quad import (  # noqa: F401  (_restore_presets: autouse fixture)
    AliveProc, Cfg, FakeTimers, _ctrl, _eq_node_dump, _restore_presets,
)

REPO = Path(__file__).resolve().parent.parent
PW_142 = "pipewire\nCompiled with libpipewire 1.4.2\nLinked with libpipewire 1.4.2\n"
AMBIENCE_60 = rear_matrix_params("ambience", 60, 10)

# Ports and controls of the builtin filter-chain plugins this graph uses,
# copied from PipeWire's builtin_plugin.c (identical in 0.3.65, 1.0.5 and
# 1.4.2 for these labels; "invert" exists from 1.0 on). Control ranges:
# mixer Gain 0..10, bq Gain -120..20 dB, Delay (s) 0..100.
BUILTIN = {
    "mixer": {"in": {f"In {i}" for i in range(1, 9)},
              "controls": {f"Gain {i}" for i in range(1, 9)}},
    "bq_lowshelf": {"in": {"In"}, "controls": {"Freq", "Q", "Gain"}},
    "bq_highshelf": {"in": {"In"}, "controls": {"Freq", "Q", "Gain"}},
    "bq_peaking": {"in": {"In"}, "controls": {"Freq", "Q", "Gain"}},
    "bq_highpass": {"in": {"In"}, "controls": {"Freq", "Q", "Gain"}},
    "delay": {"in": {"In"}, "controls": {"Delay (s)"}, "config": {"max-delay"}},
    "invert": {"in": {"In"}, "controls": set()},
}


# ── helpers ────────────────────────────────────────────────────────────────

def _parse(conf):
    """{name: (label, {control: value}, {config: value})}, links, inputs, outputs."""
    nodes = {}
    for m in re.finditer(r"\{ type = builtin name = (\S+) label = (\S+) (.*?)\}\s*$",
                         conf, re.M):
        name, label, rest = m.group(1), m.group(2), m.group(3)
        ctl = {}
        cm = re.search(r"control = \{ (.*?) \}", rest)
        if cm:
            for k, v in re.findall(r'"([^"]+)" = (-?[0-9.]+)', cm.group(1)):
                ctl[k] = float(v)
        cfg = {}
        gm = re.search(r"config = \{ (.*?) \}", rest)
        if gm:
            for k, v in re.findall(r'"([^"]+)" = (-?[0-9.]+)', gm.group(1)):
                cfg[k] = float(v)
        nodes[name] = (label, ctl, cfg)
    links = re.findall(r'\{ output = "([^"]+)" input = "([^"]+)" \}', conf)
    inputs = re.findall(r'"([^"]+)"', re.search(r"inputs = \[ (.*?) \]", conf).group(1))
    outputs = re.findall(r'"([^"]+)"', re.search(r"outputs = \[ (.*?) \]", conf).group(1))
    return nodes, links, inputs, outputs


def _controller(monkeypatch, cfg=None, version=PW_142, pw_cli_rc=0, calls=None):
    calls = [] if calls is None else calls

    def run(argv, timeout):
        calls.append(list(argv))
        if argv == ["pipewire", "--version"]:
            return (0, version, "")
        if argv == ["pw-dump"]:
            return (0, _eq_node_dump(), "")
        if argv[0] == "pw-cli":
            return (pw_cli_rc, "", "" if pw_cli_rc == 0 else "error")
        return (0, "", "")

    c, _ = _ctrl(monkeypatch, cfg, runner=run)
    return c, calls


def _live(monkeypatch, cfg=None, matrix=True, pw_cli_rc=0):
    c, calls = _controller(monkeypatch, cfg, pw_cli_rc=pw_cli_rc)
    c._eq_proc = AliveProc()
    c._eq_running_channels = 4
    c._eq_running_matrix = matrix
    c._eq_running_dsp = True
    c._pw_version = (1, 4, 2)
    restarts = []
    monkeypatch.setattr(c, "_apply_eq_dsp", lambda gains: restarts.append(list(gains)))
    timers = FakeTimers()
    c._timer_factory = timers.factory
    clock = {"t": 0.0}
    c._clock = lambda: clock["t"]
    return c, calls, restarts, timers, clock


def _pods(calls):
    return [a[4] for a in calls if a[0] == "pw-cli"]


def _pod_names(pod):
    return re.findall(r'"([^"]+)" -?[0-9.]+', pod)


def _pod_value(pod, name):
    m = re.search(re.escape(f'"{name}"') + r" (-?[0-9.]+)", pod)
    return float(m.group(1)) if m else None


def _dsp_conf(c, channels=4, matrix=True):
    values = dict(c._dsp_params(quad=channels == 4, matrix=matrix))
    return _build_filter_chain_conf([0] * 10, None, channels=channels,
                                    channel_gains=c.channel_gains(),
                                    rear=AMBIENCE_60 if matrix else None,
                                    dsp_values=values)


# ── presets / EASY EQ mid ──────────────────────────────────────────────────

class TestPresets:
    def test_jvc_and_legacy_names(self):
        for name in ("flat", "drive_1", "drive_2", "drive_3", "hard_rock", "hip_hop",
                     "jazz", "pop", "rnb", "classical", "custom"):
            assert name in EQ_PRESETS, name
        # Names a user's local.yaml may still hold keep working.
        for name in ("rock", "jazz", "bass_boost", "flat", "custom"):
            assert name in EQ_PRESETS, name
        assert list(EQ_PRESETS)[0] == "flat" and list(EQ_PRESETS)[-1] == "custom"

    def test_curves_are_gentle_and_valid(self):
        for name, gains in dsp.JVC_PRESETS.items():
            assert len(gains) == 10 and all(isinstance(g, int) for g in gains), name
            assert max(gains) <= 5 and min(gains) >= -3, name
        # Each drive step lifts the lows at least as much as the previous one.
        d = [dsp.JVC_PRESETS[f"drive_{i}"] for i in (1, 2, 3)]
        assert sum(d[0][:3]) < sum(d[1][:3]) < sum(d[2][:3])
        assert dsp.JVC_PRESETS["flat"] == [0] * 10

    def test_user_alias(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        assert c.apply_eq_preset("user") and c.current_eq_preset == "custom"
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.eq_preset": "user"}))
        assert c.current_eq_preset == "custom"
        assert dsp.canonical_preset("user") == "custom"
        assert dsp.canonical_preset(5) == 5

    @pytest.mark.parametrize("name", ["rock", "bass_boost", "drive_2", "rnb"])
    def test_saved_names_load(self, monkeypatch, name):
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.eq_preset": name}))
        assert c.current_eq_preset == name


class TestMid:
    def test_mapping(self):
        assert dsp.mid_db(3) == 3.0 and dsp.mid_db(-9) == -9.0
        assert dsp.mid_db(40) == 9.0 and dsp.mid_db("x") == 0.0 and dsp.mid_db(True) == 0.0
        assert dsp.MID_BANDS == (4, 5, 6)
        assert [pc.EQ_FREQUENCIES[i] for i in dsp.MID_BANDS] == [500, 1000, 2000]

    def test_documented_peak(self):
        # The three Q 1.4 bands overlap: +9 steps peak well above +9 dB.
        gains = [0] * 10
        for i in dsp.MID_BANDS:
            gains[i] = dsp.mid_db(dsp.MID_MAX)
        peak = dsp.chain_peak_db(dsp.eq_filters(gains, pc.EQ_FREQUENCIES, 1.4), [])
        assert peak == pytest.approx(dsp.MID_PEAK_AT_MAX_DB, abs=0.1)
        assert dsp.TONE_UNIT == "dB" and dsp.MID_STEP_DB == 1.0

    def test_folded_into_mid_bands(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        c._mid = 4
        eff = c._effective_gains([0, 0, 0, 0, 10, 0, 0, 0, 0, 0])
        assert eff == [0, 0, 0, 0, 12, 4, 4, 0, 0, 0]       # clamped at +12

    def test_set_mid_live_and_persisted(self, monkeypatch):
        c, calls, restarts, _, _ = _live(monkeypatch)
        saver = AudioStateSaver(c._config, timer_factory=FakeTimers().factory)
        c.set_state_saver(saver)
        assert c.set_mid(15) and c.mid == 9
        pod = _pods(calls)[-1]
        assert _pod_value(pod, "eqL_5:Gain") == 9.0 and _pod_value(pod, "eqR_7:Gain") == 9.0
        assert _pod_value(pod, "eqL_4:Gain") == 0.0
        assert c._config.data["audio.mid"] == 9 and restarts == []
        assert c.set_mid("9") is False and c.set_mid(None) is False and c.mid == 9

    def test_loaded_and_clamped(self, monkeypatch):
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.mid": -40}))
        assert c.mid == -9
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.mid": "loud"}))
        assert c.mid == 0


# ── effect curves ──────────────────────────────────────────────────────────

class TestEffectCurves:
    def test_volume_db_is_cubic(self):
        assert dsp.volume_db(100) == 0.0
        assert dsp.volume_db(50) == pytest.approx(60 * math.log10(0.5))
        assert dsp.volume_db(0) == -120.0 and dsp.volume_db("x") == -120.0

    def test_loudness_fades_out_with_volume(self):
        assert dsp.loudness_amount(10) == 1.0 and dsp.loudness_amount(25) == 1.0
        assert dsp.loudness_amount(72) == 0.0 and dsp.loudness_amount(100) == 0.0
        prev = 1.0
        for v in range(0, 101):
            a = dsp.loudness_amount(v)
            assert 0.0 <= a <= prev + 1e-12
            prev = a
        assert 0.0 < dsp.loudness_amount(50) < 1.0

    def test_vol_link_rises_with_volume(self):
        assert dsp.vol_link_amount(30) == 0.0 and dsp.vol_link_amount(80) == 1.0
        prev = 0.0
        for v in range(0, 101):
            a = dsp.vol_link_amount(v)
            assert prev - 1e-12 <= a <= 1.0
            prev = a

    def test_bass_boost_table(self):
        assert dsp.BASS_BOOST_DB == (0.0, 2.0, 3.0, 4.0, 5.0, 6.0)
        for level, db in enumerate(dsp.BASS_BOOST_DB):
            assert dsp.effect_gains({"bass_boost": level}, 50)["low_db"] == db

    def test_loudness_values(self):
        low = dsp.effect_gains({"loudness": 2}, 10)
        assert (low["low_db"], low["high_db"]) == (7.0, 3.0)
        assert dsp.effect_gains({"loudness": 1}, 10)["low_db"] == 4.0
        high = dsp.effect_gains({"loudness": 2}, 90)
        assert (high["low_db"], high["high_db"]) == (0.0, 0.0)

    def test_vol_link_values(self):
        assert dsp.effect_gains({"vol_link": True}, 20)["low_db"] == 0.0
        full = dsp.effect_gains({"vol_link": True}, 95)
        assert (full["low_db"], full["high_db"]) == (3.0, 1.0)
        assert dsp.effect_gains({"vol_link": 1}, 95)["low_db"] == 0.0   # bool only

    def test_sound_response(self):
        g = dsp.effect_gains({"sound_response": 3}, 50)
        assert (g["low_db"], g["mid_db"]) == (4.0, 2.0)

    def test_caps_and_quantisation(self):
        everything = {"loudness": 2, "bass_boost": 5, "vol_link": True, "sound_response": 3}
        for v in range(0, 101, 3):
            g = dsp.effect_gains(everything, v)
            assert 0.0 <= g["low_db"] <= dsp.FX_LOW_MAX_DB
            assert 0.0 <= g["high_db"] <= dsp.FX_HIGH_MAX_DB
            assert 0.0 <= g["mid_db"] <= dsp.FX_MID_MAX_DB
            for k in ("low_db", "mid_db", "high_db"):
                assert (g[k] / dsp.FX_QUANT_DB) == pytest.approx(round(g[k] / dsp.FX_QUANT_DB))
        assert dsp.effect_gains(everything, 10)["low_db"] == dsp.FX_LOW_MAX_DB

    def test_garbage_settings(self):
        g = dsp.effect_gains({"loudness": "max", "bass_boost": 99, "vol_link": "yes"}, 50)
        assert g["low_db"] == 6.0 and g["high_db"] == 0.0
        assert dsp.effect_gains(None, None)["low_db"] == 0.0

    def test_sound_lift(self):
        assert dsp.sound_lift_db("off") == (0.0, 0.0)
        assert dsp.sound_lift_db("high") == (3.0, -2.0)
        assert dsp.sound_lift_db("HIGH") == (0.0, 0.0)
        assert max(p for p, _ in dsp.SOUND_LIFT_DB.values()) <= dsp.LIFT_MAX_BOOST_DB

    @pytest.mark.parametrize("level", dsp.SPACE_LEVELS)
    def test_space_compensation(self, level):
        p = dsp.space_params(level)
        s, c = p["side"], p["comp"]
        # The direct path stays at unity: mono (centred) content and the bass
        # below the side high-pass keep exactly their level.
        assert c == 1.0
        assert c * (1 + s * (1 - 1)) == 1.0
        assert dsp.space_overshoot_db(level) == pytest.approx(20 * math.log10(1 + 2 * s))
        # Every mix of L / R stays within the overshoot the headroom covers.
        limit = 10 ** (dsp.space_overshoot_db(level) / 20)
        for left, right in ((1, 0), (0, 1), (1, 1), (1, 0.3), (0.2, 1),
                            (0.5, -0.2), (1, -1), (-0.3, 0.9)):
            out = c * left + s * (left - right)
            assert abs(out) <= max(abs(left), abs(right)) * limit * (1 + 1e-9)

    def test_space_off_is_identity(self):
        assert dsp.space_params("off") == {"side": 0.0, "comp": 1.0}
        assert dsp.space_overshoot_db("off") == 0.0
        assert dsp.space_params("huge") == {"side": 0.0, "comp": 1.0}


# ── preamp headroom ────────────────────────────────────────────────────────

class TestGraphResponse:
    """The frequency response of the graph the controller RENDERS.

    The rendered config is parsed (_parse), and the graph is walked from
    the left input to the front-left output port with the PipeWire 1.4
    biquad formulas (dsp._biquad), the mixer gains (preamp, matrix,
    channel gains) and the inverters — no model of what the code is
    supposed to do, only of the builtin plugins. This is what the owner
    hears (owner's report: "EQ changes make no audible difference, the
    sound only gets quieter")."""

    FREQS = (62.0, 80.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0)

    @staticmethod
    def _walk(conf, out_port="g_fl:Out"):
        """{freq: dB} at ``out_port`` for a signal on the LEFT input only."""
        nodes, links, inputs, _ = _parse(conf)
        into = {}
        for o, i in links:
            into.setdefault(i, []).append(o)
        left, right = inputs[0], inputs[1]

        def response(freq):
            z1 = complex(math.cos(-2 * math.pi * freq / dsp.HEADROOM_FS),
                         math.sin(-2 * math.pi * freq / dsp.HEADROOM_FS))
            z2 = z1 * z1
            memo = {}

            def at_input(port):
                if port == left:
                    return 1.0 + 0j
                if port == right:
                    return 0j
                return sum((node_out(o.split(":")[0]) for o in into.get(port, [])), 0j)

            def node_out(name):
                if name in memo:
                    return memo[name]
                label, ctl, _cfg = nodes[name]
                if label == "mixer":
                    h = sum((ctl.get(f"Gain {k}", 1.0) * at_input(f"{name}:In {k}")
                             for k in range(1, 9)), 0j)
                elif label == "invert":
                    h = -at_input(f"{name}:In")
                elif label == "delay":
                    h = at_input(f"{name}:In")          # magnitude only
                else:
                    kind = label[3:]                    # bq_peaking -> peaking
                    b0, b1, b2, a1, a2 = dsp._biquad(kind, ctl["Freq"], ctl["Q"],
                                                     ctl.get("Gain", 0.0))
                    h = at_input(f"{name}:In") * (b0 + b1 * z1 + b2 * z2) / (1 + a1 * z1 + a2 * z2)
                memo[name] = h
                return h

            return 20 * math.log10(max(abs(node_out(out_port.split(":")[0])), 1e-9))

        return {f: response(f) for f in TestGraphResponse.FREQS}

    @staticmethod
    def _render(monkeypatch, preset, volume, custom=None, **extra):
        cfg = {"audio.channels": 4, "audio.eq_preset": preset}
        cfg.update({f"audio.{k}": v for k, v in extra.items()})
        c, _ = _controller(monkeypatch, Cfg(cfg))
        if custom is not None:
            EQ_PRESETS["custom"] = list(custom)      # restored by _restore_presets
        c._current_eq = preset
        c._user_volume = volume
        gains = c._effective_gains(EQ_PRESETS[preset])
        values = dict(c._dsp_params(quad=True, matrix=True))
        conf = _build_filter_chain_conf(gains, None, channels=4,
                                        channel_gains=c.channel_gains(),
                                        rear=c._rear_params(), dsp_values=values)
        return c, conf

    def test_band_gains_shape_the_response(self, monkeypatch):
        # +10 dB at 62 Hz, -10 dB at 4 kHz, no HPF, normal volume: the
        # output is exactly that curve (relative to 1 kHz and absolute).
        _, conf = self._render(monkeypatch, "custom", 45, [0, 10, 0, 0, 0, 0, 0, -10, 0, 0],
                               hpf_front_hz=0, hpf_rear_hz=0)
        r = self._walk(conf)
        assert r[1000.0] == pytest.approx(0.0, abs=0.5)
        assert r[62.0] - r[1000.0] == pytest.approx(10.0, abs=0.6)
        assert r[4000.0] - r[1000.0] == pytest.approx(-10.0, abs=0.6)
        assert abs(r[500.0]) < 1.0 and abs(r[250.0]) < 1.0
        # A cut alone needs no preamp: nothing else changes.
        _, conf = self._render(monkeypatch, "custom", 100, [0, 0, 0, 0, 0, 0, 0, -10, 0, 0],
                               hpf_front_hz=0, hpf_rear_hz=0)
        r = self._walk(conf)
        assert r[1000.0] == pytest.approx(0.0, abs=0.5)
        assert r[4000.0] == pytest.approx(-10.0, abs=0.6)

    def test_car_hpf_keeps_the_62hz_band(self, monkeypatch):
        # The car's 50 Hz / 12 dB high-pass costs the 62 Hz band ~1.5 dB.
        _, conf = self._render(monkeypatch, "custom", 45, [0, 10, 0, 0, 0, 0, 0, 0, 0, 0],
                               hpf_front_hz=50, hpf_front_slope=12)
        r = self._walk(conf)
        assert r[62.0] - r[1000.0] > 8.0

    @pytest.mark.parametrize("preset", ["jazz", "hard_rock", "drive_3"])
    def test_preamp_never_changes_the_shape(self, monkeypatch, preset):
        # Near full volume the anti-clip preamp lowers the level, but the
        # curve (every band relative to 1 kHz) is the same as at 30 %.
        c, low = self._render(monkeypatch, preset, 30)
        assert c.dsp_status["attenuation_db"] == 0.0
        c, high = self._render(monkeypatch, preset, 100)
        att = c.dsp_status["attenuation_db"]
        assert att > 0.0
        lo, hi = self._walk(low), self._walk(high)
        for f in self.FREQS:
            assert hi[f] - hi[1000.0] == pytest.approx(lo[f] - lo[1000.0], abs=0.05), f
            assert hi[f] == pytest.approx(lo[f] - att, abs=0.05), f

    @pytest.mark.parametrize("preset", [n for n in dsp.JVC_PRESETS if n != "flat"])
    def test_presets_are_audible(self, monkeypatch, preset):
        # With the car's 50 Hz high-pass, every preset moves some point of
        # 80 Hz - 8 kHz by at least 3 dB from flat (the old set: 1.7-3.8,
        # most of its boosts at 31 Hz / 16 kHz where nothing is heard).
        car = {"hpf_front_hz": 50, "hpf_front_slope": 12}
        _, flat = self._render(monkeypatch, "flat", 45, **car)
        _, conf = self._render(monkeypatch, preset, 45, **car)
        f0, p = self._walk(flat), self._walk(conf)
        dev = [p[f] - f0[f] for f in self.FREQS if 80.0 <= f <= 8000.0]
        assert max(abs(d) for d in dev) >= 3.0, (preset, dev)
        assert dsp.JVC_PRESETS[preset][0] == 0, "31 Hz is below the HPF"

    @pytest.mark.parametrize("preset", [n for n in dsp.JVC_PRESETS if n != "flat"])
    def test_preamp_only_takes_what_is_boosted(self, monkeypatch, preset):
        # At 100 % the preamp takes away the audible boost and no more: the
        # loudest band of the curve still reaches ~0 dB (full scale).
        c, conf = self._render(monkeypatch, preset, 100, hpf_front_hz=50, hpf_front_slope=12)
        r = self._walk(conf)
        assert max(r.values()) >= -dsp.HEADROOM_STEP_DB - 0.6, (preset, r)
        assert max(r.values()) <= 1e-6

    def test_headroom_ignores_inaudible_shelf_top(self):
        # A +6 dB 16 kHz shelf reaches ~+5.5 dB only far above 16 kHz; with
        # the air allowance there the headroom counts what it does up to
        # 16 kHz (~+3 dB).
        peak = dsp.chain_peak_db(dsp.eq_filters([0] * 9 + [6], pc.EQ_FREQUENCIES), [])
        assert 2.5 < peak < 3.5
        assert dsp.HEADROOM_F_MAX_HZ == 16000.0
        assert max(dsp._GRID) == pytest.approx(20000.0)

    def test_large_custom_treble_boost_is_counted(self):
        # +12 dB at 16 kHz: +6 dB at 16 kHz, ~+11.3 dB at 20 kHz. Ignoring
        # 16-20 kHz entirely counted only 6 dB; now the part above 16 kHz
        # counts minus the air allowance, so the uncounted gain is bounded.
        eq = dsp.eq_filters([0] * 9 + [12], pc.EQ_FREQUENCIES)
        peak = dsp.chain_peak_db(eq, [])
        true_peak = max(dsp._response_db(eq, f) for f in dsp._GRID)
        assert true_peak > 11.0
        assert peak >= true_peak - dsp.HEADROOM_AIR_ALLOWANCE_DB - 1e-9
        assert peak > 5.0

    @pytest.mark.parametrize("preset", [n for n in dsp.JVC_PRESETS if n != "flat"])
    def test_air_allowance_bounds_uncounted_gain_of_presets(self, preset):
        # Every JVC preset, with the bass and treble effects at their caps:
        # the gain above 16 kHz that the full-weight grid does not see is
        # small (<= 1.5 dB) — far inside the allowance, so the allowance
        # never costs a preset any level, and what it leaves uncounted for
        # the presets is bounded.
        eq = dsp.eq_filters(dsp.JVC_PRESETS[preset], pc.EQ_FREQUENCIES)
        fx = [("lowshelf", dsp.FX_LOW_FREQ_HZ, dsp.FX_SHELF_Q, dsp.FX_LOW_MAX_DB),
              ("highshelf", dsp.FX_HIGH_FREQ_HZ, dsp.FX_SHELF_Q, dsp.FX_HIGH_MAX_DB)]
        for chain in (eq, eq + fx):
            audible = max(dsp._response_db(chain, f) for f in dsp._GRID
                          if f <= dsp.HEADROOM_F_MAX_HZ + 1e-6)
            air = max(dsp._response_db(chain, f) for f in dsp._GRID
                      if f > dsp.HEADROOM_F_MAX_HZ + 1e-6)
            assert air - audible <= 1.5, (preset, air, audible)
            assert dsp.chain_peak_db(chain, []) == pytest.approx(max(audible, 0.0)), preset

    def test_rendered_q_matches_the_model(self, monkeypatch):
        _, conf = self._render(monkeypatch, "jazz", 45)
        nodes = _parse(conf)[0]
        model = dsp.eq_filters([0] * 10, pc.EQ_FREQUENCIES)
        for i, (_kind, freq, q, _g) in enumerate(model):
            label, ctl, _ = nodes[f"eqL_{i + 1}"]
            assert ctl["Freq"] == freq and ctl["Q"] == pytest.approx(q), label
        assert nodes["eqL_1"][0] == "bq_lowshelf" and nodes["eqL_1"][1]["Q"] == 0.7071
        assert nodes["eqL_5"][1]["Q"] == 1.4


class TestHeadroom:
    def test_single_filters(self):
        assert dsp._response_db([("peaking", 1000.0, 1.4, 6.0)], 1000.0) == pytest.approx(6.0)
        assert dsp._response_db([("lowshelf", 80.0, 0.7071, 5.0)], 20.0) == \
            pytest.approx(5.0, abs=0.2)
        assert dsp._response_db([("highshelf", 8000.0, 0.7071, 3.0)], 20000.0) == \
            pytest.approx(3.0, abs=0.2)
        assert dsp._response_db([("peaking", 1000.0, 1.4, 6.0)], 100.0) < 0.5

    def test_flat_is_zero(self):
        stereo = dsp.eq_filters([0] * 10, pc.EQ_FREQUENCIES, 1.4)
        assert dsp.headroom_db(dsp.chain_peak_db(stereo, [])) == 0.0

    def test_overlapping_bands(self):
        gains = [0, 0, 0, 0, 4, 4, 4, 0, 0, 0]
        peak = dsp.chain_peak_db(dsp.eq_filters(gains, pc.EQ_FREQUENCIES, 1.4), [])
        # More than one band (they overlap), far less than their sum.
        assert 4.0 < peak < 12.0

    def test_cuts_need_no_headroom(self):
        gains = [0] + [-6] * 8 + [0]
        peak = dsp.chain_peak_db(dsp.eq_filters(gains, pc.EQ_FREQUENCIES, 1.4), [])
        assert dsp.headroom_db(peak) == 0.0

    def test_shelf_overshoot_is_counted(self):
        # A Q 1.4 shelf overshoots on the other side of its corner: a -6 dB
        # cut has a real bump of ~+1.4 dB above it, and it is counted.
        peak = dsp.chain_peak_db(dsp.eq_filters([-6] + [0] * 9, pc.EQ_FREQUENCIES,
                                                shelf_q=1.4), [])
        assert 1.0 < peak < 2.0 and dsp.headroom_db(peak) == 1.5
        # The EQ's own shelves are S = 1 (Q 0.7071): no bump, no headroom.
        assert dsp.EQ_SHELF_Q == dsp.FX_SHELF_Q == 0.7071
        peak = dsp.chain_peak_db(dsp.eq_filters([-6] + [0] * 9, pc.EQ_FREQUENCIES), [])
        assert dsp.headroom_db(peak) == 0.0

    def test_front_stages_count(self):
        bus = dsp.eq_filters([0] * 10, pc.EQ_FREQUENCIES, 1.4)
        front = [("peaking", 4000.0, 0.9, 3.0)]
        assert dsp.chain_peak_db(bus, front) == pytest.approx(3.0, abs=0.05)
        assert dsp.chain_peak_db(bus, [], 2.0) == pytest.approx(2.0)

    def test_rounding_and_cap(self):
        assert dsp.headroom_db(0.1) == 0.5 and dsp.headroom_db(3.0) == 3.0
        assert dsp.headroom_db(3.01) == 3.5 and dsp.headroom_db(99) == dsp.HEADROOM_MAX_DB
        assert dsp.headroom_db(-4) == 0.0 and dsp.headroom_db(float("nan")) == 0.0

    def test_preamp_gain(self):
        assert dsp.preamp_gain(0, 0) == 1.0
        assert 20 * math.log10(dsp.preamp_gain(6, 0)) == pytest.approx(-6.0)
        assert 20 * math.log10(dsp.preamp_gain(3, -5)) == pytest.approx(-8.0)
        assert 20 * math.log10(dsp.preamp_gain(0, 6)) == pytest.approx(6.0)
        assert dsp.preamp_gain(0, 99) == pytest.approx(dsp.PREAMP_MAX_LIN)
        assert dsp.preamp_gain("x", None) == 1.0

    def test_controller_headroom_covers_the_boosts(self, monkeypatch):
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.bass_boost": 5,
                                             "audio.vol_link": True}))
        c._user_volume = 100
        st = c.dsp_status
        assert st["effects_db"]["low"] == 9.0
        # (the 10 Hz subsonic guard takes a little of the 20 Hz plateau)
        assert st["attenuation_db"] >= st["headroom_db"] >= st["peak_db"] >= 9.0 - 0.5
        assert st["preamp_db"] == -st["attenuation_db"]

    def test_low_volume_needs_no_attenuation(self, monkeypatch):
        # The sink volume acts BEFORE the graph: at 25 % the signal is already
        # -36 dB down, loudness cannot clip and must not be undone by the
        # preamp (it would make the mids quieter instead of the bass louder).
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.loudness": 2}))
        c._user_volume = 25
        st = c.dsp_status
        assert st["effects_db"]["low"] == 7.0 and st["peak_db"] > 6.0
        assert st["attenuation_db"] == 0.0 and st["preamp_db"] == 0.0
        flat, _ = _controller(monkeypatch, Cfg({"audio.channels": 4}))
        for v in (20, 25):
            c._user_volume = flat._user_volume = v
            assert c.dsp_status["attenuation_db"] == flat.dsp_status["attenuation_db"] == 0.0

    def test_full_volume_attenuation_covers_the_peak(self):
        for peak in (0.3, 4.0, 9.2, 20.0):
            assert dsp.preamp_attenuation_db(peak, 100) >= peak
            assert dsp.preamp_attenuation_db(peak, 100) == dsp.headroom_db(peak)
        # Partly: only what would go above 0 dBFS at that volume.
        v = 80                                   # about -5.8 dB
        assert dsp.preamp_attenuation_db(9.0, v) == pytest.approx(
            9.0 + dsp.volume_db(v), abs=dsp.PREAMP_STEP_DB)
        assert dsp.preamp_attenuation_db(0.0, 100) == 0.0
        assert dsp.preamp_attenuation_db("x", None) == 0.0

    def test_positive_source_adjust_never_clips(self):
        # +6 dB for a quiet source: full effect where there is room, cancelled
        # where it would push the chain above 0 dBFS.
        for peak in (0.0, 3.0, 12.0):
            for v in (10, 50, 80, 100):
                att = dsp.preamp_attenuation_db(peak, v, 6)
                pre_db = 20 * math.log10(dsp.preamp_gain(att, 6))
                out = dsp.volume_db(v) + pre_db + dsp.headroom_db(peak)
                assert out <= 1e-6, (peak, v)
        assert 20 * math.log10(dsp.preamp_gain(
            dsp.preamp_attenuation_db(0.0, 50, 6), 6)) == pytest.approx(6.0)
        assert dsp.preamp_attenuation_db(0.0, 100, 6) == 6.0

    def test_maximal_settings_are_covered(self):
        # Every band +12 (custom EQ, or bass / treble folded in up to the
        # band clamp), effects at their caps, lift high, space large.
        stereo = dsp.eq_filters([12] * 10, pc.EQ_FREQUENCIES, 1.4) + [
            ("lowshelf", dsp.FX_LOW_FREQ_HZ, dsp.FX_SHELF_Q, dsp.FX_LOW_MAX_DB),
            ("peaking", dsp.FX_MID_FREQ_HZ, dsp.FX_MID_Q, dsp.FX_MID_MAX_DB),
            ("highshelf", dsp.FX_HIGH_FREQ_HZ, dsp.FX_SHELF_Q, dsp.FX_HIGH_MAX_DB)]
        presence, dip = dsp.sound_lift_db("high")
        front = [("peaking", dsp.LIFT_DIP_HZ, dsp.LIFT_DIP_Q, dip),
                 ("peaking", dsp.LIFT_PRESENCE_HZ, dsp.LIFT_PRESENCE_Q, presence)]
        peak = dsp.chain_peak_db(stereo, front, dsp.space_overshoot_db("large"),
                                 rear=dsp.hpf_filters(0, 12))
        assert peak > 24.0
        assert peak == pytest.approx(28.6, abs=0.3) and peak < dsp.HEADROOM_MAX_DB
        assert dsp.headroom_db(peak) >= peak
        assert dsp.preamp_attenuation_db(peak, 100, 6) >= peak + 6.0

    def test_hpf_lowers_the_needed_headroom(self):
        # hip hop + bass boost 5 peaks low; an 80 Hz / 24 dB HPF on both
        # pairs removes most of it, so it must cost less level.
        stereo = dsp.eq_filters(dsp.JVC_PRESETS["hip_hop"], pc.EQ_FREQUENCIES, 1.4) + [
            ("lowshelf", dsp.FX_LOW_FREQ_HZ, dsp.FX_SHELF_Q, 6.0)]
        through = dsp.chain_peak_db(stereo, dsp.hpf_filters(0, 12),
                                    rear=dsp.hpf_filters(0, 12))
        hpf = dsp.chain_peak_db(stereo, dsp.hpf_filters(80, 24), rear=dsp.hpf_filters(80, 24))
        assert dsp.headroom_db(hpf) < dsp.headroom_db(through) - 1.0
        # One pair at THROUGH still counts.
        mixed = dsp.chain_peak_db(stereo, dsp.hpf_filters(80, 24), rear=dsp.hpf_filters(0, 12))
        assert mixed == pytest.approx(through, abs=0.05)

    def test_highpass_response(self):
        assert dsp._response_db([("highpass", 80.0, 0.0, 0.0)], 80.0) == \
            pytest.approx(-3.01, abs=0.05)
        assert dsp._response_db([("highpass", 80.0, 0.0, 0.0)], 1000.0) == \
            pytest.approx(0.0, abs=0.05)
        assert dsp._response_db(dsp.hpf_filters(80, 24), 80.0) == pytest.approx(-6.02, abs=0.1)

    def test_controller_counts_the_hpf(self, monkeypatch):
        base = {"audio.channels": 4, "audio.eq_preset": "hip_hop", "audio.bass_boost": 5}
        c, _ = _controller(monkeypatch, Cfg(base))
        h, _ = _controller(monkeypatch, Cfg(dict(base, **{
            "audio.hpf_front_hz": 80, "audio.hpf_front_slope": 24,
            "audio.hpf_rear_hz": 80, "audio.hpf_rear_slope": 24})))
        c._user_volume = h._user_volume = 100
        assert h.dsp_status["headroom_db"] < c.dsp_status["headroom_db"]

    def test_level_stays_monotonic_with_volume(self, monkeypatch):
        # Loudness / vol-link and the volume change the attenuation: the
        # 1 kHz level (volume - attenuation) must never fall when turning up,
        # and the output never exceeds 0 dBFS.
        for extra in ({"audio.loudness": 2}, {"audio.vol_link": True},
                      {"audio.loudness": 2, "audio.vol_link": True, "audio.bass_boost": 5},
                      {"audio.eq_preset": "hip_hop", "audio.treble": 8}):
            c, _ = _controller(monkeypatch, Cfg(dict({"audio.channels": 4}, **extra)))
            prev = -999.0
            for v in range(5, 101, 1):
                c._user_volume = v
                st = c.dsp_status
                level = dsp.volume_db(v) - st["attenuation_db"]
                # A vol-link step near the top raises the bass shelf by one
                # quantum: the preamp must then take that much more away.
                assert level >= prev - dsp.FX_QUANT_DB, (extra, v)
                assert level + st["peak_db"] <= 1e-6, (extra, v)
                prev = level


# ── HPF / DTA / sources ────────────────────────────────────────────────────

class TestHpf:
    def test_mapping(self):
        assert dsp.hpf_node_freqs(0, 12) == (10.0, 10.0)
        assert dsp.hpf_node_freqs(0, 24) == (10.0, 10.0)
        assert dsp.hpf_node_freqs(50, 12) == (50.0, 10.0)
        assert dsp.hpf_node_freqs(80, 24) == (80.0, 80.0)
        assert dsp.hpf_node_freqs(55, 24) == (10.0, 10.0)        # not a choice
        assert dsp.hpf_node_freqs(True, 12) == (10.0, 10.0)
        assert dsp.hpf_node_freqs(250, "24") == (250.0, 10.0)    # bad slope -> 12

    def test_choices_match_jvc(self):
        assert dsp.HPF_FREQS == (30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 180, 220, 250)
        assert dsp.HPF_SLOPES == (12, 24) and dsp.HPF_THROUGH == 0

    def test_through_is_inaudible(self):
        # A 2nd-order Butterworth at 10 Hz: < 0.3 dB down at 20 Hz per stage.
        w = 20.0 / dsp.HPF_THROUGH_HZ
        assert -20 * math.log10(1 / math.sqrt(1 + w ** -4)) < 0.3

    def test_q_is_butterworth_everywhere(self):
        assert dsp.HPF_Q == 0.0


class TestDta:
    def test_formula(self):
        d = dsp.dta_delays_s({"fl": 75, "fr": 130, "rl": 105, "rr": 150})
        assert d["rr"] == 0.0
        assert d["fl"] == pytest.approx(0.75 / 343.0)
        assert d["fr"] == pytest.approx(0.20 / 343.0)
        assert d["rl"] == pytest.approx(0.45 / 343.0)

    def test_presets(self):
        p = dsp.DTA_CAR_PRESETS["alfa156_sedan"]
        assert p["driver"] == {"fl": 75, "fr": 130, "rl": 105, "rr": 150}
        assert p["passenger"] == {"fl": 130, "fr": 75, "rl": 150, "rr": 105}
        assert p["front_all"] == {"fl": 95, "fr": 95, "rl": 125, "rr": 125}
        # Passenger is the mirror image of the driver.
        mirror = {"fl": "fr", "fr": "fl", "rl": "rr", "rr": "rl"}
        assert {mirror[k]: v for k, v in p["driver"].items()} == p["passenger"]

    def test_max_delay_fits_the_node(self):
        d = dsp.dta_delays_s({"fl": 0, "fr": 610, "rl": 610, "rr": 610})
        assert d["fl"] == pytest.approx(6.10 / 343.0)
        assert dsp.DTA_MAX_DELAY_S < dsp.DTA_DELAY_NODE_MAX_S
        d = dsp.dta_delays_s({"fl": -50, "fr": 9999, "rl": "x", "rr": None})
        assert all(0.0 <= v <= dsp.DTA_DELAY_NODE_MAX_S for v in d.values())

    def test_params_off_is_identity(self):
        t = dsp.default_dta_distances()
        g = dsp.default_dta_gains()
        p = dsp.dta_params("off", t, g)
        assert set(p["delay_s"].values()) == {0.0} and set(p["gain"].values()) == {1.0}
        assert dsp.dta_params("cabin", t, g) == p

    def test_params_gain(self):
        t = dsp.default_dta_distances()
        g = dsp.default_dta_gains()
        g["driver"]["fl"] = -6
        p = dsp.dta_params("driver", t, g)
        assert 20 * math.log10(p["gain"]["fl"]) == pytest.approx(-6.0)
        assert p["gain"]["rr"] == 1.0

    def test_validate_table(self):
        defaults = dsp.default_dta_distances()
        out = dsp.validate_dta_table({"driver": {"fl": 9999, "fr": "x", "zz": 4},
                                      "boot": {}, "passenger": 7}, 0, 610, defaults)
        assert out["driver"] == {"fl": 610, "fr": 130, "rl": 105, "rr": 150}
        assert out["passenger"] == defaults["passenger"]
        assert set(out) == set(dsp.DTA_TABLE_POSITIONS)
        assert defaults["driver"]["fl"] == 75          # not modified

    @pytest.mark.parametrize("bad", [
        None, [], {}, {"boot": {"fl": 1}}, {"driver": {"sub": 1}}, {"driver": {"fl": "1"}},
        {"driver": {"fl": True}}, {"driver": {"fl": float("nan")}}, {"driver": []},
        {"driver": {}},
    ])
    def test_patch_strict(self, bad):
        assert dsp.parse_dta_patch(bad, 0, 610) is None

    def test_patch_clamps(self):
        assert dsp.parse_dta_patch({"driver": {"fl": 700, "rr": -3}}, 0, 610) == {
            "driver": {"fl": 610, "rr": 0}}


class TestSources:
    def test_resolve(self):
        assert dsp.resolve_active_source(True, True, "fm_radio") == "android_auto"
        assert dsp.resolve_active_source(False, True, "fm_radio") == "bluetooth"
        assert dsp.resolve_active_source(False, False, "fm_radio") == "fm_radio"
        assert dsp.resolve_active_source(False, False, "system") is None
        assert dsp.resolve_active_source(False, False, None) is None

    def test_volume_adjust_validation(self):
        assert dsp.validate_volume_adjust({"bluetooth": -40, "android_auto": 9,
                                           "aux": 3}) == {
            "android_auto": 6, "bluetooth": -15, "fm_radio": 0}
        assert dsp.validate_volume_adjust("x") == dsp.default_volume_adjust()
        assert dsp.parse_volume_adjust_patch({"aux": 1}) is None
        assert dsp.parse_volume_adjust_patch({"bluetooth": "3"}) is None
        assert dsp.parse_volume_adjust_patch({"bluetooth": 9}) == {"bluetooth": 6}


# ── graph rendering ────────────────────────────────────────────────────────

class TestDspGraph:
    @pytest.mark.parametrize("channels,matrix,count", [(4, True, 62), (4, False, 48),
                                                       (2, False, 40)])
    def test_structure(self, monkeypatch, channels, matrix, count):
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": channels}))
        conf = _dsp_conf(c, channels, matrix)
        nodes, links, inputs, outputs = _parse(conf)
        assert len(nodes) == count
        assert "JVC DSP" in conf.splitlines()[0]
        assert inputs == ["pre_l:In 1", "pre_r:In 1"]
        used = ("fl", "fr", "rl", "rr") if channels == 4 else ("fl", "fr")
        assert outputs == [f"g_{ch}:Out" for ch in used]
        # Every node is a known builtin and uses only its own controls.
        for name, (label, ctl, cfg) in nodes.items():
            assert label in BUILTIN, (name, label)
            assert set(ctl) <= BUILTIN[label]["controls"], (name, ctl)
            assert set(cfg) <= BUILTIN[label].get("config", set()), (name, cfg)
        assert ("invert" in {lbl for lbl, _, _ in nodes.values()}) == matrix
        # Every link joins existing ports; every input port has ONE source.
        targets = []
        for out, inp in links:
            on, op = out.split(":", 1)
            inn, ip = inp.split(":", 1)
            assert on in nodes and op == "Out", out
            assert inn in nodes and ip in BUILTIN[nodes[inn][0]]["in"], inp
            targets.append(inp)
        assert len(targets) == len(set(targets))
        assert not set(targets) & set(inputs)
        # Every node is fed (by a link or a graph input) and feeds something.
        fed = {t.split(":")[0] for t in targets} | {i.split(":")[0] for i in inputs}
        feeds = {o.split(":")[0] for o, _ in links} | {o.split(":")[0] for o in outputs}
        assert fed == set(nodes) and feeds == set(nodes)
        # Acyclic, and every output reachable from the inputs.
        succ = {}
        for out, inp in links:
            succ.setdefault(out.split(":")[0], set()).add(inp.split(":")[0])
        seen, stack = set(), [i.split(":")[0] for i in inputs]
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(succ.get(n, ()))
        assert seen == set(nodes)
        order, temp, done = [], set(), set()

        def visit(n):
            assert n not in temp, f"cycle at {n}"
            if n in done:
                return
            temp.add(n)
            for m in succ.get(n, ()):
                visit(m)
            temp.discard(n)
            done.add(n)
        for n in nodes:
            visit(n)

    def test_chain_order(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        _, links, _, _ = _parse(_dsp_conf(c))
        for chain in (("pre_l:Out", "eqL_1:In"), ("eqL_10:Out", "fxl_l:In"),
                      ("fxl_l:Out", "fxm_l:In"), ("fxm_l:Out", "fxh_l:In"),
                      ("fxh_l:Out", "inv_l:In"), ("fxh_l:Out", "sd_l:In 1"),
                      ("inv_r:Out", "sd_l:In 2"), ("sd_l:Out", "sh_l:In"),
                      ("fxh_l:Out", "sw_l:In 1"), ("sh_l:Out", "sw_l:In 2"),
                      ("sw_l:Out", "lc_fl:In"), ("lc_fl:Out", "lp_fl:In"),
                      ("lp_fl:Out", "hpa_fl:In"), ("hpa_fl:Out", "hpb_fl:In"),
                      ("hpb_fl:Out", "td_fl:In"), ("td_fl:Out", "g_fl:In 1"),
                      ("fxh_l:Out", "mx_rl:In 1"), ("inv_r:Out", "mx_rl:In 2"),
                      ("mx_rl:Out", "hc_rl:In"), ("hc_rl:Out", "hpa_rl:In"),
                      ("hpb_rl:Out", "dl_rl:In"), ("dl_rl:Out", "td_rl:In"),
                      ("td_rl:Out", "g_rl:In 1"), ("sw_r:Out", "lc_fr:In")):
            assert chain in links, chain

    def test_mirror_and_stereo_chains(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        _, links, _, _ = _parse(_dsp_conf(c, 4, False))
        assert ("fxh_l:Out", "lc_fl:In") in links and ("fxh_l:Out", "hpa_rl:In") in links
        assert ("hpb_rl:Out", "td_rl:In") in links
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 2}))
        conf = _dsp_conf(c, 2, False)
        for name in ("g_rl", "td_rl", "hpa_rr", "sd_l", "inv_l", "mx_rl"):
            assert f"name = {name} " not in conf

    def test_fixed_topology(self, monkeypatch):
        neutral, _ = _controller(monkeypatch)
        busy, _ = _controller(monkeypatch, Cfg({
            "audio.channels": 4, "audio.loudness": 2, "audio.bass_boost": 5,
            "audio.vol_link": True, "audio.sound_response": 3, "audio.sound_lift": "high",
            "audio.space_enhance": "large", "audio.hpf_front_hz": 120,
            "audio.hpf_front_slope": 24, "audio.hpf_rear_hz": 80, "audio.dta_position": "driver",
            "audio.volume_adjust": {"bluetooth": 6}, "audio.fader": 3, "audio.mid": 5}))
        a = _parse(_dsp_conf(neutral))
        b = _parse(_dsp_conf(busy))
        assert {k: v[0] for k, v in a[0].items()} == {k: v[0] for k, v in b[0].items()}
        assert a[1:] == b[1:]

    def test_neutral_values(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        nodes, _, _, _ = _parse(_dsp_conf(c))
        assert nodes["pre_l"][1] == {"Gain 1": 1.0}
        for n in ("fxl_l", "fxm_r", "fxh_l", "lc_fl", "lp_fr"):
            assert nodes[n][1]["Gain"] == 0.0, n
        assert nodes["sd_l"][1] == {"Gain 1": 0.0, "Gain 2": 0.0}
        assert nodes["sw_r"][1] == {"Gain 1": 1.0, "Gain 2": 1.0}
        for ch in ("fl", "fr", "rl", "rr"):
            assert nodes[f"hpa_{ch}"][1]["Freq"] == dsp.HPF_THROUGH_HZ
            assert nodes[f"hpb_{ch}"][1]["Freq"] == dsp.HPF_THROUGH_HZ
            assert nodes[f"hpa_{ch}"][1]["Q"] == 0.0
            assert nodes[f"td_{ch}"][1] == {"Delay (s)": 0.0}
            assert nodes[f"td_{ch}"][2] == {"max-delay": dsp.DTA_DELAY_NODE_MAX_S}
            assert nodes[f"g_{ch}"][1] == {"Gain 1": 1.0}

    def test_fixed_frequencies(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        nodes, _, _, _ = _parse(_dsp_conf(c))
        assert nodes["fxl_l"][0] == "bq_lowshelf" and nodes["fxl_l"][1]["Freq"] == 80.0
        assert nodes["fxh_r"][0] == "bq_highshelf" and nodes["fxh_r"][1]["Freq"] == 8000.0
        assert nodes["fxm_l"][0] == "bq_peaking" and nodes["fxm_l"][1]["Freq"] == 2500.0
        assert nodes["sh_l"][0] == "bq_highpass" and nodes["sh_l"][1]["Freq"] == 160.0
        assert nodes["sh_l"][1]["Q"] == 0.0
        assert nodes["lp_fl"][1]["Freq"] == 4000.0 and nodes["lc_fr"][1]["Freq"] == 500.0
        assert nodes["dl_rl"][2] == {"max-delay": pc.REAR_MAX_DELAY_S}

    def test_values_rendered(self, monkeypatch):
        c, _ = _controller(monkeypatch, Cfg({
            "audio.channels": 4, "audio.hpf_front_hz": 80, "audio.hpf_front_slope": 24,
            "audio.hpf_rear_hz": 50, "audio.dta_position": "driver",
            "audio.space_enhance": "medium", "audio.sound_lift": "middle",
            "audio.dta_gains": {"driver": {"rr": -4}}}))
        nodes, _, _, _ = _parse(_dsp_conf(c))
        assert nodes["hpa_fl"][1]["Freq"] == 80.0 and nodes["hpb_fr"][1]["Freq"] == 80.0
        assert nodes["hpa_rl"][1]["Freq"] == 50.0 and nodes["hpb_rr"][1]["Freq"] == 10.0
        assert nodes["td_fl"][1]["Delay (s)"] == pytest.approx(0.75 / 343, abs=1e-6)
        assert nodes["td_rr"][1]["Delay (s)"] == 0.0
        assert nodes["g_rr"][1]["Gain 1"] == pytest.approx(10 ** (-4 / 20), abs=1e-6)
        assert nodes["sd_l"][1]["Gain 1"] == pytest.approx(0.3)
        assert nodes["sw_l"][1]["Gain 1"] == 1.0 and nodes["sw_r"][1]["Gain 2"] == 1.0
        assert nodes["lp_fl"][1]["Gain"] == 2.0 and nodes["lc_fr"][1]["Gain"] == -1.5

    def test_garbage_values_clamped(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4, rear=AMBIENCE_60,
                                        dsp_values={"pre_l:Gain 1": 99.0,
                                                    "fxl_l:Gain": 50.0,
                                                    "fxh_r:Gain": float("nan"),
                                                    "td_fl:Delay (s)": 5.0,
                                                    "hpa_fl:Freq": 1.0,
                                                    "lp_fl:Gain": 12.0,
                                                    "sd_l:Gain 1": -3.0})
        nodes, _, _, _ = _parse(conf)
        assert "nan" not in conf.lower()
        assert nodes["pre_l"][1]["Gain 1"] == pytest.approx(dsp.PREAMP_MAX_LIN, abs=1e-6)
        assert nodes["fxl_l"][1]["Gain"] == dsp.FX_LOW_MAX_DB
        assert nodes["fxh_r"][1]["Gain"] == 0.0
        assert nodes["td_fl"][1]["Delay (s)"] == dsp.DTA_DELAY_NODE_MAX_S
        assert nodes["hpa_fl"][1]["Freq"] == dsp.HPF_THROUGH_HZ
        assert nodes["lp_fl"][1]["Gain"] == dsp.LIFT_MAX_BOOST_DB
        assert nodes["sd_l"][1]["Gain 1"] == 0.0

    def test_every_live_param_is_whitelisted_and_exists(self, monkeypatch):
        for channels, matrix in ((4, True), (4, False), (2, False)):
            c, _ = _controller(monkeypatch, Cfg({"audio.channels": channels}))
            nodes, _, _, _ = _parse(_dsp_conf(c, channels, matrix))
            c._eq_running_channels = channels
            c._eq_running_matrix = matrix
            for name, _value in c._graph_params():
                assert pc._PARAM_NAME_RE.match(name), name
                node, control = name.split(":", 1)
                assert node in nodes, name
                assert control in BUILTIN[nodes[node][0]]["controls"], name

    def test_whitelist_rejects(self):
        for bad in ("pre_l:Gain 2", "fxl_l:Freq", "sh_l:Freq", "sd_l:Gain 3", "lc_rl:Gain",
                    "hpa_fl:Q", "td_fl:Delay", "td_xx:Delay (s)", "inv_l:Gain 1",
                    'pre_l:Gain 1" 1 "x', "fxq_l:Gain"):
            assert not pc._PARAM_NAME_RE.match(bad), bad

    def test_plain_graph_unchanged_without_dsp(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4, rear=AMBIENCE_60)
        assert "pre_l" not in conf and "td_fl" not in conf and "JVC" not in conf


# ── controller: start, fallback, live updates ──────────────────────────────

class TestControllerStart:
    def _start(self, monkeypatch, tmp_path, cfg=None):
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, calls = _controller(monkeypatch, cfg)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        started = []
        monkeypatch.setattr(pc.subprocess, "Popen",
                            lambda argv, **kw: started.append(
                                open(str(tmp_path / "eq.conf")).read()) or AliveProc())
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: True)
        monkeypatch.setattr(c, "_settle_levels", lambda: None)
        c._apply_eq_dsp(c._effective_gains(EQ_PRESETS[c.current_eq_preset]))
        return c, started

    def test_starts_with_dsp_and_current_values(self, monkeypatch, tmp_path):
        c, started = self._start(monkeypatch, tmp_path, Cfg({
            "audio.channels": 4, "audio.hpf_front_hz": 60, "audio.dta_position": "driver"}))
        nodes, _, _, _ = _parse(started[0])
        assert "JVC DSP" in started[0].splitlines()[0] and "label = invert" in started[0]
        assert nodes["hpa_fl"][1]["Freq"] == 60.0 and nodes["td_fl"][1]["Delay (s)"] > 0
        assert c._eq_running_dsp is True
        assert c.channels_info["dsp"] is True and c.channels_info["dsp_reason"] == ""
        assert set(c._dyn_sent) == {"pre_l:Gain 1", "pre_r:Gain 1", "fxl_l:Gain",
                                    "fxl_r:Gain", "fxh_l:Gain", "fxh_r:Gain",
                                    "td_fl:Delay (s)", "td_fr:Delay (s)",
                                    "td_rl:Delay (s)", "td_rr:Delay (s)"}

    def test_kill_switch(self, monkeypatch, tmp_path):
        c, started = self._start(monkeypatch, tmp_path, Cfg({
            "audio.channels": 4, "audio.dsp_enabled": False}))
        assert "pre_l" not in started[0] and "JVC" not in started[0]
        assert c.channels_info["dsp"] is False
        assert c.channels_info["dsp_reason"] == "disabled"
        assert not any(n.startswith(("pre_", "td_")) for n, _ in c._graph_params())

    def _start_dying(self, monkeypatch, tmp_path, dies):
        """Start the chain; ``dies(text, n)`` says whether the n-th child
        (rendered config ``text``) exits at once. Returns (c, started)
        once a child lives."""
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, _ = _controller(monkeypatch)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        c._hw_sink_id = "60"
        started = []
        done = threading.Event()

        class Dead:
            pid = 1

            def poll(self):
                return 1

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 1

        def popen(argv, **kw):
            text = open(str(tmp_path / "eq.conf")).read()
            started.append(text)
            if dies(text, len(started)):
                return Dead()
            done.set()
            return AliveProc()

        monkeypatch.setattr(pc.subprocess, "Popen", popen)
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: True)
        monkeypatch.setattr(c, "_settle_levels", lambda: None)
        c._apply_eq_dsp([0] * 10)
        assert done.wait(5)
        return c, started

    def test_dead_dsp_graph_keeps_the_layout(self, monkeypatch, tmp_path):
        # The DSP is dropped FIRST: quad + rear matrix + fader survive.
        c, started = self._start_dying(monkeypatch, tmp_path,
                                       lambda text, n: "JVC DSP" in text)
        assert len(started) == 3                       # DSP, DSP retry, plain
        assert all("JVC DSP" in t for t in started[:2]) and "JVC DSP" not in started[2]
        assert all("quad" in t.splitlines()[0] and "rear matrix" in t.splitlines()[0]
                   for t in started)
        assert c._dsp_failed is True and c._matrix_failed is False
        assert c._quad_failed is False
        assert c._eq_running_channels == 4 and c._eq_running_matrix is True
        assert c.channels_info["dsp_reason"] == "dsp_failed"
        c._stopping = True

    def test_one_dsp_hiccup_keeps_the_dsp(self, monkeypatch, tmp_path):
        c, started = self._start_dying(monkeypatch, tmp_path, lambda text, n: n == 1)
        assert len(started) == 2 and all("JVC DSP" in t for t in started)
        assert c._dsp_failed is False and c._eq_running_dsp is True
        c._stopping = True

    def test_dead_plain_graph_still_falls_back(self, monkeypatch, tmp_path):
        # Without the DSP the old order holds: matrix, matrix, mirror, stereo.
        c, started = self._start_dying(
            monkeypatch, tmp_path,
            lambda text, n: "JVC DSP" in text or "quad" in text.splitlines()[0])
        assert len(started) == 2 + 4             # DSP x2, then matrix x2, mirror, stereo
        assert "JVC DSP" not in started[2] and "quad" not in started[-1].splitlines()[0]
        assert c._dsp_failed and c._matrix_failed and c._quad_failed
        c._stopping = True


class TestLiveDsp:
    @pytest.mark.parametrize("change,prefixes", [
        ({"loudness": 2}, ("pre_", "fxl_", "fxh_")),
        ({"bass_boost": 3}, ("pre_", "fxl_")),
        ({"vol_link": True}, ("pre_", "fxl_", "fxh_")),
        ({"sound_response": 2}, ("pre_", "fxl_", "fxm_")),
        ({"sound_lift": "high"}, ("pre_", "lc_", "lp_")),
        ({"space_enhance": "large"}, ("pre_", "sd_", "sw_")),
        ({"hpf_front_hz": 80}, ("pre_", "hpa_f", "hpb_f")),
        ({"hpf_rear_slope": 24, "hpf_rear_hz": 60}, ("pre_", "hpa_r", "hpb_r")),
        ({"dta_position": "driver"}, ("pre_", "td_", "g_")),
        ({"dta_distances": {"driver": {"fl": 80}}}, ("pre_", "td_")),
        ({"dta_gains": {"driver": {"rl": -3}}}, ("pre_", "g_")),
        ({"volume_adjust": {"bluetooth": -4}}, ("pre_",)),
    ])
    def test_only_affected_controls(self, monkeypatch, change, prefixes):
        c, calls, restarts, _, _ = _live(monkeypatch)
        assert c.set_dsp(**change)
        pods = _pods(calls)
        assert len(pods) == 1 and restarts == []
        names = _pod_names(pods[0])
        assert names and all(n.startswith(prefixes) for n in names), names
        assert [a[:4] for a in calls if a[0] == "pw-cli"] == [
            ["pw-cli", "set-param", "42", "Props"]]

    def test_argv_values(self, monkeypatch):
        c, calls, _, timers, clock = _live(monkeypatch)
        c._user_volume = 10
        c.set_dsp(hpf_front_hz=80, hpf_front_slope=24)
        pod = _pods(calls)[-1]
        assert '"hpa_fl:Freq" 80.000000' in pod and '"hpb_fr:Freq" 80.000000' in pod
        c.set_dsp(loudness=2)
        pod = _pods(calls)[-1]
        assert '"fxl_l:Gain" 7.000000' in pod and '"fxh_r:Gain" 3.000000' in pod
        # 10 % volume: -60 dB before the graph, nothing to take away.
        assert _pod_value(pod, "pre_l:Gain 1") == 1.0
        c.set_dsp(dta_position="driver")
        assert _pod_value(_pods(calls)[-1], "td_fl:Delay (s)") is None   # debounced
        clock["t"] = 1.0
        timers.fire_last()
        pod = _pods(calls)[-1]
        assert _pod_value(pod, "td_fl:Delay (s)") == pytest.approx(0.75 / 343, abs=1e-6)
        assert _pod_value(pod, "td_rr:Delay (s)") == 0.0
        c.set_dsp(space_enhance="small")
        pod = _pods(calls)[-1]
        assert '"sd_l:Gain 1" 0.150000' in pod and '"sw_r:Gain 2" 1.000000' in pod

    def test_dta_distance_is_debounced(self, monkeypatch):
        # A distance knob sends every 1 cm step; the delay line ticks on each
        # change, so only the resting value goes out.
        c, calls, restarts, timers, clock = _live(monkeypatch)
        c.set_dsp(dta_position="driver")
        clock["t"] = 1.0
        timers.fire_last()
        calls.clear()
        for cm in range(76, 86):
            clock["t"] += 0.05
            assert c.set_dsp(dta_distances={"driver": {"fl": cm}})
        assert not any("td_" in p for p in _pods(calls)) and restarts == []
        clock["t"] += 1.0
        timers.fire_last()
        td = [p for p in _pods(calls) if "td_" in p]
        assert len(td) == 1
        assert _pod_names(td[0]) == ["td_fl:Delay (s)"]       # only what changed
        assert _pod_value(td[0], "td_fl:Delay (s)") == pytest.approx(
            (1.50 - 0.85) / 343, abs=1e-6)

    def test_dta_gain_multiplies_fader(self, monkeypatch):
        c, calls, _, _, _ = _live(monkeypatch)
        c.set_dsp(dta_position="driver", dta_gains={"driver": {"fl": -6}})
        c.set_fader(-1)                 # fronts -4 dB
        pod = _pods(calls)[-1]
        assert _pod_value(pod, "g_fl:Gain 1") == pytest.approx(10 ** (-10 / 20), abs=1e-5)
        assert _pod_value(pod, "g_fr:Gain 1") == pytest.approx(10 ** (-4 / 20), abs=1e-5)
        assert _pod_value(pod, "g_rl:Gain 1") == 1.0

    def test_rear_delays_add_up(self, monkeypatch):
        c, calls, _, _, _ = _live(monkeypatch)
        c.set_rear("ambience", 60, 10)
        c.set_dsp(dta_position="driver")
        names = {n: v for n, v in c._graph_params()}
        # Ambience Haas delay and DTA delay are separate nodes in series.
        assert names["dl_rl:Delay (s)"] == pytest.approx(0.010)
        assert names["td_rl:Delay (s)"] == pytest.approx(0.45 / 343)

    def test_space_without_matrix_sends_nothing_for_it(self, monkeypatch):
        c, calls, restarts, _, _ = _live(monkeypatch, cfg=Cfg({"audio.channels": 4}),
                                         matrix=False)
        c._pw_version = (0, 3, 65)
        assert c.set_dsp(space_enhance="large")
        assert restarts == []
        assert not any(n.startswith(("sd_", "sw_")) for n in _pod_names(_pods(calls)[-1]))
        assert c.dsp_status["space_available"] is False

    @pytest.mark.parametrize("bad", [
        {"loudness": "2"}, {"bass_boost": True}, {"vol_link": 1}, {"sound_lift": "max"},
        {"space_enhance": None}, {"hpf_front_hz": 55}, {"hpf_rear_slope": 18},
        {"dta_position": "trunk"}, {"dta_car": "fiat"}, {"dta_distances": {"x": {}}},
        {"dta_gains": {"driver": {"fl": "-3"}}}, {"volume_adjust": {"aux": 2}},
        {"unknown": 1}, {"loudness": 1, "hpf_front_hz": 33},
    ])
    def test_rejects_garbage_without_change(self, monkeypatch, bad):
        c, calls, restarts, _, _ = _live(monkeypatch)
        before = c.dsp_settings
        assert c.set_dsp(**bad) is False
        assert c.dsp_settings == before and not _pods(calls) and restarts == []

    def test_clamped(self, monkeypatch):
        c, _, _, _, _ = _live(monkeypatch)
        assert c.set_dsp(loudness=7, bass_boost=-2, dta_distances={"driver": {"fl": 9000}},
                         dta_gains={"passenger": {"rr": 5}}, volume_adjust={"bluetooth": -99})
        s = c.dsp_settings
        assert (s["loudness"], s["bass_boost"]) == (2, 0)
        assert s["dta_distances"]["driver"]["fl"] == 610
        assert s["dta_gains"]["passenger"]["rr"] == 0
        assert s["volume_adjust"]["bluetooth"] == -15

    def test_dta_reset(self, monkeypatch):
        c, _, _, _, _ = _live(monkeypatch)
        c.set_dsp(dta_position="passenger", dta_distances={"passenger": {"fl": 10, "rr": 400}},
                  dta_gains={"passenger": {"fl": -5}, "driver": {"fl": -2}})
        assert c.dta_reset()
        s = c.dsp_settings
        assert s["dta_distances"]["passenger"] == {"fl": 130, "fr": 75, "rl": 150, "rr": 105}
        assert s["dta_gains"]["passenger"] == {"fl": 0, "fr": 0, "rl": 0, "rr": 0}
        assert s["dta_gains"]["driver"]["fl"] == -2           # other positions kept
        c.set_dsp(dta_position="off")
        assert c.dta_reset()

    def test_settings_are_copies(self, monkeypatch):
        c, _, _, _, _ = _live(monkeypatch)
        s = c.dsp_settings
        s["dta_distances"]["driver"]["fl"] = 1
        assert c.dsp_settings["dta_distances"]["driver"]["fl"] == 75

    def test_unavailable_only_stores(self, monkeypatch):
        c, calls, restarts, _, _ = _live(monkeypatch)
        c._available = False
        calls.clear()
        assert c.set_dsp(loudness=1) and c.dsp_settings["loudness"] == 1
        assert calls == [] and restarts == []

    def test_event_published(self, monkeypatch):
        c, _, _, _, _ = _live(monkeypatch)
        c.set_dsp(sound_lift="low")
        assert c._event_bus.get_last("audio.dsp")[0]["sound_lift"] == "low"


def _fire(timers, name):
    """Fire the newest live timer whose callback is the method ``name``."""
    live = [t for t in timers.live() if t.fn.__name__ == name]
    assert live, f"no pending {name}"
    live[-1].fired = True
    live[-1].fn()


class TestVolumeLinked:
    def test_volume_change_is_debounced_and_partial(self, monkeypatch):
        c, calls, restarts, timers, clock = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.loudness": 2}))
        c._user_volume = 80
        c._dyn_sent = dict((n, v) for n, v in c._graph_params()
                           if n.startswith(pc._DYNAMIC_PREFIXES))
        calls.clear()
        for v in (60, 40, 20):             # turning DOWN: nothing urgent
            c.set_volume(v)
        # No pw-cli from the set_volume path itself; one pending timer.
        assert not _pods(calls) and len(timers.live()) == 1
        clock["t"] = 1.0
        timers.fire_last()
        pods = _pods(calls)
        assert len(pods) == 1 and restarts == []
        names = _pod_names(pods[0])
        assert names and all(n.startswith(("pre_", "fxl_", "fxh_")) for n in names)
        # Nothing changed since: the next fire sends nothing.
        c.set_volume(20)
        clock["t"] = 2.0
        timers.fire_last()
        assert len(_pods(calls)) == 1

    def test_volume_rise_sends_the_preamp_at_once(self, monkeypatch):
        c, calls, restarts, timers, clock = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.loudness": 2, "audio.bass_boost": 3}))
        c._user_volume = 10
        c._dyn_sent = dict((n, v) for n, v in c._graph_params()
                           if n.startswith(pc._DYNAMIC_PREFIXES))
        assert c._dyn_sent["fxl_l:Gain"] == 9.0 and c._dyn_sent["pre_l:Gain 1"] == 1.0
        calls.clear()
        c.set_volume(100)
        c.set_volume(100)                  # a burst: still one preamp update
        assert not _pods(calls)
        assert sorted(t.fn.__name__ for t in timers.live()) == [
            "_on_dynamic_timer", "_on_preamp_timer"]
        assert [t.delay for t in timers.live() if t.fn.__name__ == "_on_preamp_timer"] == [0.0]
        _fire(timers, "_on_preamp_timer")
        pod = _pods(calls)[-1]
        assert all(n.startswith("pre_") for n in _pod_names(pod))
        # Covers the 9 dB shelf still in the graph (not yet the new 3 dB).
        urgent = 20 * math.log10(_pod_value(pod, "pre_l:Gain 1"))
        assert urgent <= -9.0 + 0.5
        clock["t"] = 5.0
        _fire(timers, "_on_dynamic_timer")
        pod = _pods(calls)[-1]
        assert _pod_value(pod, "fxl_l:Gain") == dsp.BASS_BOOST_DB[3]     # loudness gone
        settled = 20 * math.log10(_pod_value(pod, "pre_l:Gain 1"))
        assert urgent < settled <= -dsp.BASS_BOOST_DB[3] + 0.5 and restarts == []

    def test_deadline_moves_then_bounded(self, monkeypatch):
        c, calls, _, timers, clock = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.vol_link": True}))
        c._user_volume = 100
        c.set_volume(90)
        clock["t"] = 0.2
        c.set_volume(85)
        timers.fire_last()                 # fired early: re-armed, nothing sent
        assert not _pods(calls) and len(timers.live()) == 1
        clock["t"] = 0.6
        timers.fire_last()
        assert len(_pods(calls)) == 1
        assert _pod_value(_pods(calls)[0], "fxl_l:Gain") == 3.0

    def test_turning_the_knob_costs_few_shelf_updates(self, monkeypatch):
        # A changed shelf gain resets a biquad (a pop): 30 knob steps, 0.2 s
        # apart, must not mean 30 shelf updates.
        everything = {"loudness": 2, "vol_link": True, "bass_boost": 2}
        sweep = list(range(70, 10, -2))
        assert len(sweep) == 30
        lows = [dsp.effect_gains(everything, v)["low_db"] for v in sweep]
        assert sum(1 for a, b in zip(lows, lows[1:]) if a != b) <= 8
        c, calls, _, timers, clock = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.loudness": 2, "audio.vol_link": True,
            "audio.bass_boost": 2}))
        c._user_volume = 72
        c._dyn_sent = dict((n, v) for n, v in c._graph_params()
                           if n.startswith(pc._DYNAMIC_PREFIXES))
        calls.clear()
        for v in sweep:
            clock["t"] += 0.2
            c.set_volume(v)
            if any(t.fn.__name__ == "_on_dynamic_timer" for t in timers.live()):
                _fire(timers, "_on_dynamic_timer")     # wakes early: re-arms
        clock["t"] += 5.0
        _fire(timers, "_on_dynamic_timer")
        shelf = [p for p in _pods(calls) if "fxl_" in p]
        assert 1 <= len(shelf) <= 3, len(shelf)

    def test_no_effect_no_timer(self, monkeypatch):
        c, calls, _, timers, _ = _live(monkeypatch)
        c.set_volume(70)
        assert timers.made == [] and not _pods(calls)

    def test_child_down_does_not_restart(self, monkeypatch):
        c, calls, restarts, timers, clock = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.loudness": 1}))
        c._eq_proc = None
        c.set_volume(30)
        clock["t"] = 1.0
        timers.fire_last()
        assert restarts == [] and not _pods(calls)


class TestSourceSwitching:
    def test_sources_switch_the_preamp(self, monkeypatch):
        c, calls, _, timers, clock = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4,
            "audio.volume_adjust": {"android_auto": -6, "bluetooth": 4, "fm_radio": 2}}))
        bus = c._event_bus

        def fire():
            clock["t"] += 5.0
            timers.fire_last()
            return _pod_value(_pods(calls)[-1], "pre_l:Gain 1")

        bus.publish("bt.media_playing", True)
        assert c.active_source == "bluetooth"
        assert 20 * math.log10(fire()) == pytest.approx(4.0, abs=1e-4)
        bus.publish("multimedia.openauto_status", "connected")
        assert c.active_source == "android_auto"
        assert 20 * math.log10(fire()) == pytest.approx(-6.0, abs=1e-4)
        bus.publish("multimedia.openauto_status", "running")
        bus.publish("bt.media_playing", False)
        bus.publish("audio.source_changed", "fm_radio")
        assert c.active_source == "fm_radio"
        assert 20 * math.log10(fire()) == pytest.approx(2.0, abs=1e-4)
        bus.publish("audio.source_changed", "system")
        assert c.active_source is None
        assert fire() == pytest.approx(1.0)
        assert c.dsp_status["source"] is None and c.dsp_status["source_adjust_db"] == 0

    def test_source_switch_is_not_debounced(self, monkeypatch):
        c, calls, _, timers, _ = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.volume_adjust": {"bluetooth": -9}}))
        c._event_bus.publish("bt.media_playing", True)
        assert [t.delay for t in timers.live()] == [0.0]
        _fire(timers, "_on_preamp_timer")
        pod = _pods(calls)[-1]
        assert _pod_names(pod) == ["pre_l:Gain 1", "pre_r:Gain 1"]
        assert 20 * math.log10(_pod_value(pod, "pre_l:Gain 1")) == pytest.approx(-9.0, abs=1e-4)

    def test_call_disables_the_source_adjust(self, monkeypatch):
        c, calls, _, timers, _ = _live(monkeypatch, cfg=Cfg({
            "audio.channels": 4, "audio.volume_adjust": {"android_auto": 6}}))
        monkeypatch.setattr(c, "_call_route_worker", lambda: c._call_check_lock.release())
        c._user_volume = 30
        c._event_bus.publish("multimedia.openauto_status", "connected")
        _fire(timers, "_on_preamp_timer")
        assert c.dsp_status["source_adjust_db"] == 6
        c._event_bus.publish("bt.call_state", "active")
        assert c.dsp_status["source_adjust_db"] == 0 and c.dsp_status["call_active"]
        _fire(timers, "_on_preamp_timer")
        assert _pod_value(_pods(calls)[-1], "pre_l:Gain 1") == pytest.approx(1.0)
        c._event_bus.publish("bt.call_state", "idle")
        assert c.dsp_status["source_adjust_db"] == 6

    def test_state_seeded_from_the_bus(self, monkeypatch):
        # The audio module may (re)start after AA connected / A2DP started.
        from src.core.event_bus import EventBus
        bus = EventBus()
        bus.publish("bt.media_playing", True)
        bus.publish("bt.call_state", "active")
        monkeypatch.setattr(pc, "_run_cmd", lambda argv, timeout=5.0: (1, "", ""))
        c = pc.PipeWireController(Cfg({"audio.channels": 4,
                                       "audio.volume_adjust": {"bluetooth": -5}}), bus)
        assert c.active_source == "bluetooth" and c._call_busy is True
        bus.publish("bt.call_state", "idle")
        assert c._source_adjust_db() == -5
        bus2 = EventBus()
        bus2.publish("multimedia.openauto_status", "connected")
        c2 = pc.PipeWireController(Cfg({"audio.channels": 4}), bus2)
        assert c2.active_source == "android_auto"

    def test_seeding_tolerates_a_bus_without_get_last(self, monkeypatch):
        class Bus:
            def subscribe(self, *a):
                pass

            def publish(self, *a):
                pass

        monkeypatch.setattr(pc, "_run_cmd", lambda argv, timeout=5.0: (1, "", ""))
        c = pc.PipeWireController(Cfg({"audio.channels": 4}), Bus())
        assert c.active_source is None

    def test_garbage_source_payloads(self, monkeypatch):
        c, _, _, _, _ = _live(monkeypatch)
        c._event_bus.publish("audio.source_changed", {"x": 1})
        c._event_bus.publish("bt.media_playing", "yes")
        c._event_bus.publish("multimedia.openauto_status", None)
        assert c.active_source is None

    def test_callbacks_never_call_pipewire(self, monkeypatch):
        c, calls, _, _, _ = _live(monkeypatch)
        calls.clear()
        c._event_bus.publish("bt.media_playing", True)
        c._event_bus.publish("multimedia.openauto_status", "connected")
        assert calls == []


# ── persistence / config ───────────────────────────────────────────────────

class TestPersistence:
    def test_keys_whitelisted(self):
        for key in ast.DSP_KEYS + ("mid",):
            assert key in ast.PERSISTED_KEYS

    def test_limiter_round_trip(self):
        assert "limiter" in ast.DSP_KEYS
        for raw, want in ((None, "off"), ("auto", "auto"), ("off", "off"), ("on", "auto"), (1, "auto")):
            assert ast.load_dsp_settings(Cfg({"audio.limiter": raw}))["limiter"] == want, raw
        assert ast.parse_dsp_changes({"limiter": "off"}) == {"limiter": "off"}
        assert ast.dsp_change_errors({"limiter": "on"}) == ["limiter"]

    def test_controller_persists_copies(self, monkeypatch):
        c, _ = _controller(monkeypatch)
        c._available = False
        timers = FakeTimers()
        clock = {"t": 0.0}
        c.set_state_saver(AudioStateSaver(c._config, timer_factory=timers.factory,
                                          clock=lambda: clock["t"]))
        c.set_dsp(dta_distances={"driver": {"fl": 70}}, loudness=1)
        d = c._config.data
        assert d["audio.loudness"] == 1
        assert d["audio.dta_distances"]["driver"]["fl"] == 70
        # A copy: a later change is a real change for the saver.
        c.set_dsp(dta_distances={"driver": {"fl": 72}})
        assert d["audio.dta_distances"]["driver"]["fl"] == 72
        clock["t"] = 60.0
        timers.fire_last()
        assert c._config.saves == 1

    def test_load_repairs_garbage(self):
        s = ast.load_dsp_settings(Cfg({
            "audio.loudness": 9, "audio.bass_boost": "lots", "audio.vol_link": "true",
            "audio.sound_lift": "HIGH", "audio.space_enhance": ["large"],
            "audio.hpf_front_hz": 55, "audio.hpf_front_slope": 36, "audio.hpf_rear_hz": 120,
            "audio.dta_position": "back", "audio.dta_car": "fiat",
            "audio.dta_distances": "x", "audio.dta_gains": {"driver": {"fl": -99}},
            "audio.volume_adjust": {"bluetooth": 30}}))
        assert s["loudness"] == 2 and s["bass_boost"] == 0 and s["vol_link"] is False
        assert s["sound_lift"] == "off" and s["space_enhance"] == "off"
        assert (s["hpf_front_hz"], s["hpf_front_slope"], s["hpf_rear_hz"]) == (0, 12, 120)
        assert s["dta_position"] == "off" and s["dta_car"] == "alfa156_sedan"
        assert s["dta_distances"] == dsp.default_dta_distances()
        assert s["dta_gains"]["driver"]["fl"] == -8
        assert s["volume_adjust"] == {"android_auto": 0, "bluetooth": 6, "fm_radio": 0}
        assert ast.load_dsp_settings(None)["loudness"] == 0

    def test_parse_changes(self):
        assert ast.parse_dsp_changes({}) == {}
        assert ast.parse_dsp_changes([]) is None
        assert ast.dsp_change_errors({"loudness": "x", "hpf_front_hz": 50, "z": 1}) == [
            "loudness", "z"]

    def test_car_config(self):
        audio = yaml.safe_load((REPO / "config" / "bcm_config.yaml").read_text())["audio"]
        assert audio["dsp_enabled"] is True
        assert (audio["hpf_front_hz"], audio["hpf_front_slope"]) == (50, 12)
        assert (audio["hpf_rear_hz"], audio["hpf_rear_slope"]) == (50, 12)
        assert audio["dta_car"] == "alfa156_sedan" and audio["dta_position"] == "driver"
        assert audio["dta_distances"] == dsp.DTA_CAR_PRESETS["alfa156_sedan"]
        s = ast.load_dsp_settings(Cfg({f"audio.{k}": v for k, v in audio.items()}))
        for key in ast.DSP_KEYS:
            assert s[key] == audio[key], key
        assert audio["mid"] == 0 and audio["loudness"] == 0 and audio["sound_lift"] == "off"
        # The peak limiter (§ 14.4) is on in the car; it round-trips like
        # every DSP key.
        assert audio["limiter"] == "auto" and s["limiter"] == "auto"

    def test_bench_config_is_neutral(self):
        audio = yaml.safe_load((REPO / "config" / "bcm_config_test.yaml").read_text())["audio"]
        s = ast.load_dsp_settings(Cfg({f"audio.{k}": v for k, v in audio.items()}))
        assert s["hpf_front_hz"] == 0 and s["hpf_rear_hz"] == 0
        assert s["dta_position"] == "off" and s["loudness"] == 0 and s["bass_boost"] == 0
        assert s["vol_link"] is False and s["space_enhance"] == "off"
        assert set(s["volume_adjust"].values()) == {0}
        # No key = the code default: no limiter (graph tests must not
        # depend on swh-plugins being installed on the host).
        assert "limiter" not in audio and s["limiter"] == "off"


# ── web API ────────────────────────────────────────────────────────────────

class TestDspApi:
    env = quad_tests.TestAudioApi.env

    def test_get(self, env):
        body = env.client.get("/api/audio/dsp").get_json()
        for key in ast.DSP_KEYS:
            assert key in body, key
        assert body["status"]["enabled"] is True
        assert body["choices"]["hpf_hz"][0] == 0 and 250 in body["choices"]["hpf_hz"]
        assert body["choices"]["volume_adjust_sources"] == list(dsp.VOLUME_ADJUST_SOURCES)

    def test_post_applies_and_clamps(self, env):
        res = env.client.post("/api/audio/dsp", json={
            "loudness": 5, "hpf_front_hz": 80, "hpf_front_slope": 24,
            "dta_position": "driver", "dta_distances": {"driver": {"fl": 700}},
            "volume_adjust": {"bluetooth": -20}, "evil": "<x>"})
        assert res.status_code == 200 and res.get_json()["ok"] is True
        s = env.pw.dsp_settings
        assert s["loudness"] == 2 and s["hpf_front_hz"] == 80 and s["hpf_front_slope"] == 24
        assert s["dta_distances"]["driver"]["fl"] == 610
        assert s["volume_adjust"]["bluetooth"] == -15
        got = env.client.get("/api/audio/dsp").get_json()
        assert got["dta_position"] == "driver" and got["loudness"] == 2

    @pytest.mark.parametrize("bad,fields", [
        ({"loudness": "1"}, ["loudness"]), ({"vol_link": "on"}, ["vol_link"]),
        ({"hpf_rear_hz": 65}, ["hpf_rear_hz"]), ({"space_enhance": "<b>"}, ["space_enhance"]),
        ({"dta_distances": {"driver": {"sub": 1}}}, ["dta_distances"]),
        ({"dta_reset": "yes"}, ["dta_reset"]),
        ({"sound_lift": "low", "hpf_front_slope": 6}, ["hpf_front_slope"]),
    ])
    def test_post_rejects_garbage(self, env, bad, fields):
        before = env.pw.dsp_settings
        res = env.client.post("/api/audio/dsp", json=bad)
        assert res.status_code == 400 and res.get_json()["fields"] == fields
        assert env.pw.dsp_settings == before

    def test_eq_reserve_round_trip(self, env):
        """Audio → Głośność → "Zapas na korektor" (whole dB 0..12)."""
        body = env.client.get("/api/audio/dsp").get_json()
        assert body["eq_headroom_db"] == 0 and body["eq_headroom_max"] == 12
        res = env.client.post("/api/audio/dsp", json={"eq_headroom_db": 6})
        assert res.status_code == 200 and res.get_json()["ok"] is True
        assert env.pw.eq_reserve_db == 6.0
        assert env.client.get("/api/audio/dsp").get_json()["eq_headroom_db"] == 6
        env.client.post("/api/audio/dsp", json={"eq_headroom_db": 0})
        assert env.pw.eq_reserve_db == 0.0

    @pytest.mark.parametrize("bad", [True, "6", None, -1, 13, 2.5, [6], {"x": 1}])
    def test_eq_reserve_rejects_garbage(self, env, bad):
        before = env.pw.eq_reserve_db
        res = env.client.post("/api/audio/dsp", json={"eq_headroom_db": bad, "loudness": 1})
        assert res.status_code == 400 and res.get_json()["fields"] == ["eq_headroom_db"]
        assert env.pw.eq_reserve_db == before

    def test_post_reset(self, env):
        env.client.post("/api/audio/dsp", json={"dta_position": "driver",
                                                "dta_gains": {"driver": {"fl": -4}}})
        res = env.client.post("/api/audio/dsp", json={"dta_reset": True})
        assert res.status_code == 200
        assert env.pw.dsp_settings["dta_gains"]["driver"]["fl"] == 0

    def test_too_large_and_bad_body(self, env):
        assert env.client.post("/api/audio/dsp", data="x" * 5000,
                               content_type="application/json").status_code == 413
        assert env.client.post("/api/audio/dsp", json=[1]).status_code == 400

    def test_without_audio_is_503(self, env):
        from src.core.event_bus import EventBus
        from src.dashboard.web_viewer import WebViewer
        viewer = WebViewer(host="127.0.0.1", port=5096, event_bus=EventBus(), config=env.cfg)
        client = viewer._build_app().test_client()
        assert client.post("/api/audio/dsp", json={"loudness": 1}).status_code == 503
        body = client.get("/api/audio/dsp").get_json()
        assert body["status"] is None and body["loudness"] == 0

    def test_eq_route_mid_and_user_preset(self, env):
        res = env.client.post("/api/audio/eq", json={"mid": 12, "preset": "user"})
        assert res.status_code == 200
        assert env.pw.mid == 9 and env.pw.current_eq_preset == "custom"
        got = env.client.get("/api/audio/eq").get_json()
        assert got["mid"] == 9 and "drive_1" in got["presets"]
        res = env.client.post("/api/audio/eq", json={"mid": "x"})
        assert res.status_code == 400 and res.get_json()["fields"] == ["mid"]

    def test_eq_get_units_and_preset_list(self, env):
        got = env.client.get("/api/audio/eq").get_json()
        assert got["tone_unit"] == "dB" and got["mid_step_db"] == 1.0
        # JVC set + custom only; the legacy names stay out of the buttons...
        assert got["presets"] == [p for p in EQ_PRESETS if p not in dsp.LEGACY_PRESETS]
        assert "custom" in got["presets"] and "hard_rock" in got["presets"]
        # ... but still load / apply, and show up while one is selected.
        for legacy in dsp.LEGACY_PRESETS:
            res = env.client.post("/api/audio/eq", json={"preset": legacy})
            assert res.status_code == 200 and env.pw.current_eq_preset == legacy
            got = env.client.get("/api/audio/eq").get_json()
            assert got["preset"] == legacy and legacy in got["presets"]
            assert [p for p in got["presets"] if p in dsp.LEGACY_PRESETS] == [legacy]


# ── knob targets, i18n, docs ───────────────────────────────────────────────

class TestKnobTargets:
    def test_new_continuous_targets(self):
        for t in ("mid", "dta_dist_fl", "dta_dist_rr", "dta_gain_fr", "dta_gain_rl",
                  "vol_adj_android_auto", "vol_adj_bluetooth", "vol_adj_fm_radio"):
            assert t in TARGETS and valid_target(t), t
        assert {t[len("dta_dist_"):] for t in TARGETS if t.startswith("dta_dist_")} == \
            set(dsp.SPEAKERS)
        assert {t[len("vol_adj_"):] for t in TARGETS if t.startswith("vol_adj_")} == \
            set(dsp.VOLUME_ADJUST_SOURCES)

    def test_discrete_selectors_are_not_targets(self):
        for t in ("loudness", "bass_boost", "vol_link", "sound_lift", "space_enhance",
                  "hpf_front_hz", "dta_position", "dta_reset", "volume_adjust"):
            assert not valid_target(t), t


def test_i18n():
    from src.dashboard.i18n import STRINGS
    keys = ["mid", "loudness", "bass_boost_fx", "vol_link", "sound_response", "sound_lift",
            "space_enhance", "hpf_front", "hpf_rear", "hpf_through", "dta_title",
            "dta_reset", "volume_adjust", "dsp_reason_disabled", "dsp_reason_failed"]
    keys += [f"preset_{p}" for p in EQ_PRESETS]
    keys += [f"dta_position_{p}" for p in dsp.DTA_POSITIONS]
    keys += [f"source_{s}" for s in dsp.VOLUME_ADJUST_SOURCES]
    keys += [f"dta_car_{c}" for c in dsp.DTA_CAR_PRESETS]
    for lang in ("pl", "en"):
        for key in keys:
            assert STRINGS[lang].get(key), (lang, key)


def test_docs():
    doc = (REPO / "docs" / "WDROZENIE_M910Q.md").read_text(encoding="utf-8")
    # DTA tuning direction: a SMALLER distance means MORE delay of that
    # speaker (delay = (max - own) / c). Never pair "increase the distance"
    # with "more delay".
    low = " ".join(doc.lower().split())          # line breaks do not matter
    assert not re.search(r"zwiększ odległość.{0,80}więcej opóźnienia", low)
    assert "mniejsza odległość = większe opóźnienie tego głośnika" in low
    assert "fm_radio" not in doc or "zarezerwowane" in doc
    assert "Ustawienia dźwięku w stylu JVC" in doc
    for key in ("`dsp_enabled`", "`hpf_front_hz`", "`dta_position`", "`volume_adjust`",
                "`loudness`", "`space_enhance`", "/api/audio/dsp"):
        assert key in doc, key
