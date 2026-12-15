"""Quad output, fader/balance, live EQ updates, persistence, startup volume.

src/audio/audio_state.py, the quad parts of src/audio/pipewire_ctrl.py,
volume.py and the /api/audio/* routes. Nothing here runs PipeWire: every
command goes through a fake ``_run_cmd`` and timers are fired by hand.
"""

import json
import math
import re
import threading
from types import SimpleNamespace

import pytest

from src.audio import audio_state as ast
from src.audio import pipewire_ctrl as pc
from src.audio.audio_state import (
    AudioStateSaver, compute_startup_volume, fader_balance_gains,
    validate_custom_gains,
)
from src.audio.pipewire_ctrl import (
    EQ_PRESETS, EQ_SINK_NAME, PipeWireController, _build_filter_chain_conf,
    pick_card_profile,
)
from src.audio.volume import VOLUME_STEP, VolumeController
from src.core.event_bus import EventBus


class Cfg:
    """Minimal config double: get/set/save over a flat dict."""

    def __init__(self, data=None, save_ok=True):
        self.data = dict(data or {})
        self.saves = 0
        self.save_ok = save_ok

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        self.saves += 1
        return self.save_ok


@pytest.fixture(autouse=True)
def _restore_presets():
    saved = {k: list(v) for k, v in EQ_PRESETS.items()}
    yield
    EQ_PRESETS.clear()
    EQ_PRESETS.update(saved)


def _ctrl(monkeypatch, cfg=None, runner=None):
    """A controller that believes PipeWire is up, with every command faked."""
    calls = []

    def default_runner(argv, timeout=5.0):
        calls.append(list(argv))
        return (0, "", "")

    run = runner or default_runner
    monkeypatch.setattr(pc, "_run_cmd", lambda argv, timeout=5.0: run(argv, timeout))
    c = PipeWireController(cfg or Cfg({"audio.channels": 4}), EventBus())
    c._available = True
    c._sleep = lambda s: None
    return c, calls


class AliveProc:
    pid = 4242

    def poll(self):
        return None


# ── conf rendering ─────────────────────────────────────────────────────────

class TestFilterChainQuad:
    def _section(self, conf, name):
        m = re.search(name + r" = \{(.*?)\n      \}", conf, re.S)
        assert m, name
        return m.group(1)

    def test_quad_capture_stereo_playback_four(self):
        conf = _build_filter_chain_conf([0] * 10, "alsa_output.usb-X.analog-surround-40",
                                        channels=4)
        cap = self._section(conf, "capture.props")
        play = self._section(conf, "playback.props")
        assert "audio.channels = 2" in cap and "audio.position = [ FL FR ]" in cap
        assert f'node.name = "{EQ_SINK_NAME}"' in cap
        assert "audio.channels = 4" in play
        assert "audio.position = [ FL FR RL RR ]" in play
        assert 'target.object = "alsa_output.usb-X.analog-surround-40"' in play

    def test_quad_graph_nodes_and_fanout(self):
        conf = _build_filter_chain_conf(EQ_PRESETS["rock"], None, channels=4)
        assert conf.count("label = bq_") == 20
        assert conf.count("label = mixer") == 4
        for side in ("L", "R"):
            for i in range(1, 11):
                assert f"name = eq{side}_{i} " in conf
        # Fan-out: each EQ side feeds its front AND rear gain node.
        assert '{ output = "eqL_10:Out" input = "g_fl:In 1" }' in conf
        assert '{ output = "eqL_10:Out" input = "g_rl:In 1" }' in conf
        assert '{ output = "eqR_10:Out" input = "g_fr:In 1" }' in conf
        assert '{ output = "eqR_10:Out" input = "g_rr:In 1" }' in conf
        assert 'inputs = [ "eqL_1:In" "eqR_1:In" ]' in conf
        assert 'outputs = [ "g_fl:Out" "g_fr:Out" "g_rl:Out" "g_rr:Out" ]' in conf

    def test_stereo_graph_has_balance_gains_only(self):
        conf = _build_filter_chain_conf([0] * 10, "alsa_output.x", channels=2,
                                        channel_gains={"fl": 0.5, "fr": 1.0,
                                                       "rl": 0.1, "rr": 0.1})
        assert conf.count("label = mixer") == 2
        assert "g_rl" not in conf and "g_rr" not in conf
        assert 'outputs = [ "g_fl:Out" "g_fr:Out" ]' in conf
        play = self._section(conf, "playback.props")
        assert "audio.channels = 2" in play and "[ FL FR ]" in play
        assert '"Gain 1" = 0.500000' in conf

    def test_channel_gains_rendered_and_clamped(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4, channel_gains={
            "fl": 1.0, "fr": 0.25, "rl": 7.0, "rr": float("nan")})
        assert re.search(r'name = g_fr label = mixer control = \{ "Gain 1" = 0.250000', conf)
        assert re.search(r'name = g_rl label = mixer control = \{ "Gain 1" = 1.000000', conf)
        # NaN -> neutral 1.0, never "nan" in the config
        assert "nan" not in conf.lower()

    def test_band_gains_in_both_chains(self):
        conf = _build_filter_chain_conf([5, 0, 0, 0, 0, 0, 0, 0, 0, -3], None, channels=4)
        assert conf.count('"Freq" = 31.0 "Q" = 0.7071 "Gain" = 5.0') == 2
        assert conf.count('"Freq" = 16000.0 "Q" = 0.7071 "Gain" = -3.0') == 2

    def test_unsafe_target_is_refused(self):
        conf = _build_filter_chain_conf([0] * 10, 'evil" } ]', channels=4)
        assert "target.object" not in conf


# ── gain law ───────────────────────────────────────────────────────────────

class TestGainLaw:
    def test_centre_is_unity(self):
        assert fader_balance_gains(0, 0) == {"fl": 1.0, "fr": 1.0, "rl": 1.0, "rr": 1.0}

    def test_fader_extremes(self):
        g = fader_balance_gains(10, 0)
        assert g["fl"] == g["fr"] == 1.0 and g["rl"] == g["rr"] == 0.0
        g = fader_balance_gains(-10, 0)
        assert g["rl"] == g["rr"] == 1.0 and g["fl"] == g["fr"] == 0.0

    def test_balance_extremes(self):
        g = fader_balance_gains(0, -10)
        assert g["fl"] == g["rl"] == 1.0 and g["fr"] == g["rr"] == 0.0
        g = fader_balance_gains(0, 10)
        assert g["fr"] == g["rr"] == 1.0 and g["fl"] == g["rl"] == 0.0

    def test_attenuation_only_and_monotonic(self):
        prev = 1.0
        for f in range(0, 11):
            g = fader_balance_gains(f, 0)
            assert g["fl"] == 1.0
            assert 0.0 <= g["rl"] <= prev
            prev = g["rl"]
        for f in range(-10, 11):
            for b in range(-10, 11):
                assert all(0.0 <= v <= 1.0 for v in fader_balance_gains(f, b).values())

    def test_db_taper_step(self):
        g = fader_balance_gains(1, 0)
        assert math.isclose(20 * math.log10(g["rl"]), -4.0, abs_tol=1e-6)
        lin = fader_balance_gains(5, 0, taper_db=False)
        assert math.isclose(lin["rl"], 0.5)

    def test_product_of_axes(self):
        g = fader_balance_gains(3, 4)
        rear = fader_balance_gains(3, 0)["rl"]
        left = fader_balance_gains(0, 4)["fl"]
        assert math.isclose(g["rl"], rear * left)

    def test_garbage_and_clamping(self):
        assert fader_balance_gains(None, "x") == fader_balance_gains(0, 0)
        assert fader_balance_gains(True, float("nan")) == fader_balance_gains(0, 0)
        assert fader_balance_gains(99, -99) == fader_balance_gains(10, -10)


# ── card profile ───────────────────────────────────────────────────────────

def _profiles(*names, unavailable=()):
    return [{"index": i, "name": n, "available": "no" if n in unavailable else "yes",
             "priority": 100 - i, "description": ""} for i, n in enumerate(names)]


SB_PROFILES = _profiles(
    "off", "output:analog-stereo", "output:analog-stereo+input:analog-stereo",
    "output:analog-surround-40", "output:analog-surround-40+input:analog-stereo",
    "output:analog-surround-51", "output:iec958-stereo",
)


class TestPickCardProfile:
    def test_prefers_output_only_when_current_has_no_input(self):
        p = pick_card_profile(SB_PROFILES, "output:analog-surround-40", "output:analog-stereo")
        assert p["name"] == "output:analog-surround-40"

    def test_keeps_duplex_input(self):
        p = pick_card_profile(SB_PROFILES, "output:analog-surround-40",
                              "output:analog-stereo+input:analog-stereo")
        assert p["name"] == "output:analog-surround-40+input:analog-stereo"

    def test_falls_back_to_surround51(self):
        profs = _profiles("output:analog-stereo", "output:analog-surround-51")
        assert pick_card_profile(profs, "output:analog-surround-40", "")["name"] \
            == "output:analog-surround-51"

    def test_unavailable_never_chosen(self):
        profs = _profiles("output:analog-surround-40", unavailable=("output:analog-surround-40",))
        assert pick_card_profile(profs, "output:analog-surround-40", "") is None

    def test_value_without_output_prefix(self):
        p = pick_card_profile(SB_PROFILES, "analog-surround-40", "output:analog-stereo")
        assert p["name"] == "output:analog-surround-40"

    def test_nothing_or_empty(self):
        assert pick_card_profile(_profiles("output:analog-stereo"),
                                 "output:analog-surround-40", "") is None
        assert pick_card_profile(SB_PROFILES, "", "") is None


def _card_dump(profile="output:analog-stereo", name="alsa_card.usb-Card-00",
               profiles=SB_PROFILES, sinks=()):
    objs = [{
        "id": 51, "type": "PipeWire:Interface:Device",
        "info": {"props": {"device.api": "alsa", "media.class": "Audio/Device",
                           "device.name": name},
                 "params": {"EnumProfile": profiles,
                            "Profile": [{"name": profile, "index": 1}]}}},
        {"id": 7, "type": "PipeWire:Interface:Device",
         "info": {"props": {"device.api": "bluez5", "media.class": "Audio/Device"},
                  "params": {"EnumProfile": SB_PROFILES}}},
    ]
    for sid, sname, ch in sinks:
        objs.append({"id": sid, "type": "PipeWire:Interface:Node",
                     "info": {"props": {"media.class": "Audio/Sink", "node.name": sname,
                                        "audio.channels": ch}}})
    return json.dumps(objs)


class TestEnsureCardProfile:
    def test_switches_and_waits_for_new_sink(self, monkeypatch):
        state = {"switched": False}
        calls = []

        def runner(argv, timeout):
            calls.append(list(argv))
            if argv[:2] == ["wpctl", "set-profile"]:
                state["switched"] = True
                return (0, "", "")
            if argv == ["pw-dump"]:
                sinks = [(60, "alsa_output.usb-Card-00.analog-surround-40", 4)] \
                    if state["switched"] else [(59, "alsa_output.usb-Card-00.analog-stereo", 2)]
                return (0, _card_dump(sinks=sinks), "")
            return (0, "", "")

        c, _ = _ctrl(monkeypatch, Cfg({"audio.card_profile": "output:analog-surround-40",
                                       "audio.sink": "alsa_output.usb-",
                                       "audio.channels": 4}), runner)
        assert c.ensure_card_profile() is True
        assert ["wpctl", "set-profile", "51", "3"] in calls
        # prepare_output then picks the NEW 4-channel sink
        assert c.prepare_output() == "alsa_output.usb-Card-00.analog-surround-40"
        assert c._hw_sink_channels == 4
        assert c._wanted_channels() == 4

    def test_already_in_profile(self, monkeypatch):
        calls = []

        def runner(argv, timeout):
            calls.append(list(argv))
            return (0, _card_dump(profile="output:analog-surround-40"), "") \
                if argv == ["pw-dump"] else (0, "", "")

        c, _ = _ctrl(monkeypatch, Cfg({"audio.card_profile": "output:analog-surround-40"}),
                     runner)
        assert c.ensure_card_profile() is False
        assert not any(a[:2] == ["wpctl", "set-profile"] for a in calls)

    def test_empty_config_touches_nothing(self, monkeypatch):
        calls = []
        c, _ = _ctrl(monkeypatch, Cfg({"audio.card_profile": ""}),
                     lambda argv, t: (calls.append(argv), (0, "", ""))[1])
        calls.clear()                    # the constructor's availability probe
        assert c.ensure_card_profile() is False
        assert calls == []

    def test_missing_profile_leaves_card(self, monkeypatch):
        calls = []

        def runner(argv, timeout):
            calls.append(list(argv))
            return (0, _card_dump(profiles=_profiles("output:analog-stereo")), "") \
                if argv == ["pw-dump"] else (0, "", "")

        c, _ = _ctrl(monkeypatch, Cfg({"audio.card_profile": "output:analog-surround-40"}),
                     runner)
        assert c.ensure_card_profile() is False
        assert not any(a[:2] == ["wpctl", "set-profile"] for a in calls)

    def test_stereo_sink_after_failed_switch_means_stereo_graph(self, monkeypatch):
        c, _ = _ctrl(monkeypatch)
        c._hw_sink_channels = 2
        assert c._wanted_channels() == 2
        c._hw_sink_channels = 0          # unknown: trust the config
        assert c._wanted_channels() == 4
        c._eq_target_override = "bcm_aec_ref"
        assert c._wanted_channels() == 2

    def test_amixer_unmutes_rear_controls(self, monkeypatch):
        c, calls = _ctrl(monkeypatch)
        c._amixer_unmute("2")
        touched = {a[5] for a in calls if len(a) > 5 and a[4] == "sset"}
        assert {"Surround", "Rear", "Center", "LFE", "Front"} <= touched


# ── live parameters ────────────────────────────────────────────────────────

def _eq_node_dump(node_id=42):
    return json.dumps([{"id": node_id, "type": "PipeWire:Interface:Node",
                        "info": {"props": {"node.name": EQ_SINK_NAME,
                                           "media.class": "Audio/Sink"}}}])


class TestLiveParams:
    def _live(self, monkeypatch, pw_cli_rc=0):
        calls = []

        def runner(argv, timeout):
            calls.append(list(argv))
            if argv == ["pw-dump"]:
                return (0, _eq_node_dump(), "")
            if argv[0] == "pw-cli":
                return (pw_cli_rc, "", "" if pw_cli_rc == 0 else "error")
            return (0, "", "")

        c, _ = _ctrl(monkeypatch, runner=runner)
        c._eq_proc = AliveProc()
        c._eq_running_channels = 4
        restarts = []
        monkeypatch.setattr(c, "_apply_eq_dsp", lambda gains: restarts.append(list(gains)))
        return c, calls, restarts

    def test_fader_argv(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        assert c.set_fader(10)
        cli = [a for a in calls if a[0] == "pw-cli"]
        assert cli == [["pw-cli", "set-param", "42", "Props",
                        '{ params = [ "g_fl:Gain 1" 1.000000 "g_fr:Gain 1" 1.000000 '
                        '"g_rl:Gain 1" 0.000000 "g_rr:Gain 1" 0.000000 ] }']]
        assert restarts == []

    def test_node_id_cached_per_child(self, monkeypatch):
        c, calls, _ = self._live(monkeypatch)
        c.set_balance(3)
        c.set_balance(4)
        assert sum(1 for a in calls if a == ["pw-dump"]) == 1

    def test_eq_preset_updates_both_chains_live(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        c._bass = 2
        assert c.apply_eq_preset("rock")
        pod = [a for a in calls if a[0] == "pw-cli"][-1][4]
        assert '"eqL_1:Gain" 6.000000' in pod and '"eqR_1:Gain" 6.000000' in pod
        assert '"eqL_10:Gain" 3.000000' in pod
        assert '"g_rr:Gain 1"' in pod
        assert restarts == []

    def test_set_param_failure_falls_back_to_restart(self, monkeypatch):
        c, _, restarts = self._live(monkeypatch, pw_cli_rc=1)
        c.set_bass_treble(3, -2)
        assert len(restarts) == 1
        assert restarts[0][0] == max(-12, min(12, EQ_PRESETS[c.current_eq_preset][0] + 3))

    def test_dead_child_restarts(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        c._eq_proc = None
        c.set_fader(2)
        assert len(restarts) == 1
        assert not any(a[0] == "pw-cli" for a in calls)

    def test_layout_change_restarts(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        c._eq_running_channels = 2      # running stereo, quad wanted
        c.set_fader(1)
        assert len(restarts) == 1

    def test_unavailable_only_stores(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        c._available = False
        calls.clear()
        assert c.set_fader(-4) and c.fader == -4
        assert calls == [] and restarts == []

    def test_rejects_garbage_values(self, monkeypatch):
        c, calls, _ = self._live(monkeypatch)
        assert c.set_fader("10; rm -rf /") is False
        assert c.set_balance(None) is False
        assert c.set_bass_treble(float("inf"), 0) is False
        assert c.set_custom_gains(["a"] * 10) is False
        assert not any(a[0] == "pw-cli" for a in calls)
        assert c._set_graph_params([("eqL_1:Gain; x", 1.0)]) is False
        assert c._set_graph_params([("eqL_1:Gain", float("nan"))]) is False

    def test_values_clamped_in_argv(self, monkeypatch):
        c, calls, _ = self._live(monkeypatch)
        assert c._set_graph_params([("eqL_1:Gain", 99.0), ("g_fl:Gain 1", 5.0)])
        pod = [a for a in calls if a[0] == "pw-cli"][-1][4]
        assert '"eqL_1:Gain" 24.000000' in pod and '"g_fl:Gain 1" 1.000000' in pod


# ── quad start failure falls back to stereo ────────────────────────────────

class TestQuadFallback:
    def test_dead_quad_child_restarts_as_stereo(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, calls = _ctrl(monkeypatch)
        c._dsp_enabled = False      # plain-graph fallback (DSP: test_audio_dsp.py)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        c._hw_sink_id = "60"
        started = []
        done = threading.Event()

        class DeadProc:
            pid = 1

            def poll(self):
                return 1

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 1

        def popen(argv, **kw):
            started.append(open(str(tmp_path / "eq.conf")).read())
            if len(started) >= 2:
                done.set()
            return DeadProc()

        monkeypatch.setattr(pc.subprocess, "Popen", popen)
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        c._apply_eq_dsp([0] * 10)
        assert done.wait(5)
        assert "audio.channels = 4" in started[0]
        assert c._quad_failed is True
        assert "g_rl" not in started[1]          # second start is stereo
        c._stopping = True

    def test_alive_quad_child_without_default_keeps_quad(self, monkeypatch, tmp_path):
        """A slow `wpctl status` at boot is not a broken 4-channel graph."""
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, calls = _ctrl(monkeypatch)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        c._hw_sink_id = "60"
        done = threading.Event()
        starts = []

        class LiveProc:
            pid = 2

            def poll(self):
                return None

            def terminate(self):
                done.set()

            def wait(self, timeout=None):
                return 0

        monkeypatch.setattr(pc.subprocess, "Popen",
                            lambda argv, **kw: starts.append(argv) or LiveProc())
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: False)
        c._apply_eq_dsp([0] * 10)
        assert done.wait(5)                     # error path stopped the child
        for _ in range(100):
            if ["wpctl", "set-default", "60"] in calls:
                break
            threading.Event().wait(0.01)
        assert c._quad_failed is False and len(starts) == 1
        assert ["wpctl", "set-default", "60"] in calls
        assert c._eq_running_channels == 0       # nothing runs any more
        c._stopping = True

    def test_fallback_uses_current_gains(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, _ = _ctrl(monkeypatch)
        c._dsp_enabled = False      # plain-graph fallback (DSP: test_audio_dsp.py)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        started = []
        done = threading.Event()
        gate = threading.Event()

        class DeadProc:
            pid = 1

            def poll(self):
                gate.wait(5)
                return 1

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 1

        def popen(argv, **kw):
            started.append(open(str(tmp_path / "eq.conf")).read())
            if len(started) >= 2:
                done.set()
            return DeadProc()

        monkeypatch.setattr(pc.subprocess, "Popen", popen)
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        c._apply_eq_dsp([0] * 10)
        c._bass = 6                     # changed while the quad child dies
        gate.set()
        assert done.wait(5)
        assert c._quad_failed is True
        first_band = c._effective_gains(EQ_PRESETS[c.current_eq_preset])[0]
        assert first_band != EQ_PRESETS[c.current_eq_preset][0]
        m = re.search(r'name = eqL_1 .*?"Gain" = ([-0-9.]+)', started[1])
        assert m and float(m.group(1)) == pytest.approx(first_band)
        c._stopping = True

    def test_stop_waits_for_restart_and_blocks_new_child(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, _ = _ctrl(monkeypatch)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        spawned = []
        monkeypatch.setattr(pc.subprocess, "Popen",
                            lambda argv, **kw: spawned.append(argv) or AliveProc())
        with c._eq_lock:                # a restart holds the lock …
            t = threading.Thread(target=c.stop)
            t.start()
            t.join(0.2)
            assert t.is_alive()         # … stop() waits for it
        t.join(5)
        c._apply_eq_dsp([0] * 10)       # passed the pre-check before _stopping
        assert spawned == []


# ── _settle_levels fix ─────────────────────────────────────────────────────

class TestSettleLevels:
    def test_reapplies_user_volume_not_config(self, monkeypatch):
        c, calls = _ctrl(monkeypatch, Cfg({"audio.master_volume": 70,
                                           "audio.startup_volume": 25,
                                           "audio.hw_volume": 100}))
        c._hw_sink_id = "60"
        got = []
        c._event_bus.subscribe("audio.volume", lambda t, v, ts: got.append(v))
        c.set_volume(35)
        calls.clear()
        c._settle_levels()
        assert ["wpctl", "set-volume", "60", "1.00"] in calls
        assert ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.35"] in calls
        assert got[-1] == 35

    def test_before_any_set_uses_startup_volume(self, monkeypatch):
        c, calls = _ctrl(monkeypatch, Cfg({"audio.master_volume": 70,
                                           "audio.startup_volume": 25}))
        c._settle_levels()
        assert ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.25"] in calls

    def test_mute_survives_restart(self, monkeypatch):
        c, calls = _ctrl(monkeypatch)
        c.set_mute(True)
        calls.clear()
        c._settle_levels()
        assert ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"] in calls


# ── volume step bug ────────────────────────────────────────────────────────

class TestVolumeStep:
    def _vol(self, saver=None, initial=50):
        bus = EventBus()
        pw = PipeWireController(Cfg(), bus)
        return VolumeController(pw, bus, initial_volume=initial, saver=saver), bus

    def test_bool_payload_is_not_a_step(self):
        vol, bus = self._vol()
        bus.publish("input.volume_up", True)
        assert vol.volume == 50 + VOLUME_STEP
        bus.publish("input.volume_down", True)
        bus.publish("input.volume_down", False)
        assert vol.volume == 50 - VOLUME_STEP

    def test_odd_payloads_use_default_step(self):
        vol, bus = self._vol()
        for payload in (0, -3, 2.5, "7", {"x": 1}):
            bus.publish("input.volume_up", payload)
        assert vol.volume == min(100, 50 + 5 * VOLUME_STEP)

    def test_garbage_volume_ignored(self):
        vol, _ = self._vol()
        vol.set_volume(None)
        vol.set_volume(float("nan"))
        vol.set_volume(True)
        assert vol.volume == 50

    def test_last_volume_saved_debounced(self):
        cfg = Cfg()
        timers = FakeTimers()
        now = {"t": 0.0}
        saver = AudioStateSaver(cfg, timer_factory=timers.factory, clock=lambda: now["t"])
        vol, bus = self._vol(saver=saver)
        assert cfg.data.get("audio.last_volume") is None      # init is not "last"
        vol.set_volume(60)
        vol.set_volume(65)
        assert cfg.data["audio.last_volume"] == 65 and cfg.saves == 0
        now["t"] = 60.0
        timers.fire_last()
        assert cfg.saves == 1


# ── persistence ────────────────────────────────────────────────────────────

class FakeTimers:
    def __init__(self):
        self.made = []

    def factory(self, delay, fn):
        t = SimpleNamespace(delay=delay, fn=fn, cancelled=False, started=False,
                            fired=False)
        t.cancel = lambda: setattr(t, "cancelled", True)
        t.start = lambda: setattr(t, "started", True)
        self.made.append(t)
        return t

    def live(self):
        return [t for t in self.made if t.started and not t.cancelled and not t.fired]

    def fire_last(self):
        live = self.live()
        assert live, "no pending timer"
        live[-1].fired = True
        live[-1].fn()


class TestAudioStateSaver:
    def _saver(self, cfg=None, now=None):
        clock = {"t": 0.0} if now is None else now
        timers = FakeTimers()
        cfg = cfg or Cfg()
        s = AudioStateSaver(cfg, delay_s=3.0, max_wait_s=10.0,
                            timer_factory=timers.factory, clock=lambda: clock["t"])
        return s, cfg, timers, clock

    def test_debounce_coalesces(self):
        s, cfg, timers, clock = self._saver()
        for i in range(5):
            clock["t"] = float(i)
            s.update("fader", i)
        # One timer for the whole knob spin, not one thread per step.
        assert cfg.saves == 0 and len(timers.made) == 1
        assert timers.live()[0].delay == 3.0
        clock["t"] = 3.0
        timers.fire_last()              # early: the deadline moved to t=7
        assert cfg.saves == 0
        assert timers.live()[-1].delay == pytest.approx(4.0)
        clock["t"] = 7.0
        timers.fire_last()
        assert cfg.saves == 1 and cfg.data["audio.fader"] == 4
        assert not s.pending and timers.live() == []

    def test_max_wait_bounds_the_delay(self):
        s, cfg, timers, clock = self._saver()
        s.update("bass", 1)
        clock["t"] = 9.0
        s.update("bass", 2)
        clock["t"] = 3.0                # the first timer fires at t=3 …
        timers.fire_last()
        assert timers.live()[-1].delay == pytest.approx(7.0)   # … max_wait: t=10
        clock["t"] = 10.0
        s.update("bass", 3)             # past max_wait: no further delay
        timers.fire_last()
        assert cfg.saves == 1 and cfg.data["audio.bass"] == 3

    def test_stale_timer_after_flush_does_nothing(self):
        s, cfg, timers, _ = self._saver()
        s.update("fader", 1)
        stale = timers.made[-1]
        assert s.flush() is True and cfg.saves == 1
        s.update("fader", 2)
        stale.fn()                      # a cancelled timer that ran anyway
        assert cfg.saves == 1 and s.pending

    def test_flush_and_close(self):
        s, cfg, timers, _ = self._saver()
        s.update("treble", -2)
        assert s.close() is True
        assert cfg.saves == 1 and timers.live() == []
        s.update("treble", 5)                 # after close: in memory only
        assert cfg.saves == 1 and timers.live() == []

    def test_unchanged_value_schedules_nothing(self):
        s, cfg, timers, _ = self._saver(Cfg({"audio.balance": 0}))
        s.update("balance", 0)
        assert timers.made == [] and s.flush() is True and cfg.saves == 0

    def test_unknown_key_ignored(self):
        # (hw_volume is persisted since the output modes own it; the sink
        # choice is still never written by the audio state saver.)
        s, cfg, timers, _ = self._saver()
        s.update("sink", "alsa_output.x")
        assert "audio.sink" not in cfg.data and timers.made == []

    def test_config_without_save_is_noop(self):
        s = AudioStateSaver(SimpleNamespace(get=lambda k, d=None: d))
        assert not s.enabled
        s.update("fader", 3)
        assert s.flush() is True

    def test_failed_save_reported(self):
        s, cfg, timers, _ = self._saver(Cfg(save_ok=False))
        s.update("fader", 1)
        assert s.flush() is False
        assert s.pending                        # the change is NOT forgotten
        assert s.flush() is False and cfg.saves == 2
        cfg.save_ok = True
        assert s.flush() is True and cfg.saves == 3
        assert not s.pending and s.flush() is True and cfg.saves == 3

    def test_failed_timer_save_retries_with_backoff(self):
        s, cfg, timers, clock = self._saver(Cfg(save_ok=False))
        s.update("fader", 1)
        clock["t"] = 3.0
        timers.fire_last()
        assert cfg.saves == 1 and s.pending
        retry = timers.live()[-1]
        assert retry.delay == pytest.approx(6.0)   # 2 × delay
        cfg.save_ok = True
        clock["t"] = 9.0
        timers.fire_last()
        assert cfg.saves == 2 and not s.pending and s.saves == 1
        assert timers.live() == []

    def test_retry_backoff_capped_and_limited(self):
        s, cfg, timers, clock = self._saver(Cfg(save_ok=False))
        s.update("fader", 1)
        delays = []
        for _ in range(ast.SAVE_RETRY_LIMIT + 3):
            live = timers.live()
            if not live:
                break
            clock["t"] += live[-1].delay
            delays.append(live[-1].delay)
            timers.fire_last()
        assert max(delays) == ast.SAVE_RETRY_MAX_S
        assert timers.live() == [] and s.pending       # gave up timing, kept pending
        cfg.save_ok = True
        assert s.flush() is True

    def test_no_timed_retry_without_overlay(self):
        cfg = Cfg(save_ok=False)
        cfg.local_path = None                   # BCMConfig without local.yaml
        s, cfg, timers, clock = self._saver(cfg)
        s.update("fader", 1)
        clock["t"] = 3.0
        timers.fire_last()
        assert cfg.saves == 1 and timers.live() == [] and s.pending

    def test_close_after_failure_stops_retrying(self):
        s, cfg, timers, _ = self._saver(Cfg(save_ok=False))
        s.update("fader", 1)
        assert s.close() is False
        assert timers.live() == []

    def test_flush_waits_for_save_in_progress(self):
        started, release = threading.Event(), threading.Event()

        class SlowCfg(Cfg):
            def save(self):
                started.set()
                release.wait(5)
                return super().save()

        cfg = SlowCfg()
        s = AudioStateSaver(cfg, timer_factory=FakeTimers().factory)
        s.update("fader", 3)
        th = threading.Thread(target=s._save)       # the timer's save
        th.start()
        assert started.wait(5)
        result = {}
        fl = threading.Thread(target=lambda: result.setdefault("ok", s.flush()))
        fl.start()
        fl.join(0.2)
        assert fl.is_alive()            # flush blocks while the write runs
        release.set()
        th.join(5)
        fl.join(5)
        assert result["ok"] is True and cfg.saves == 1

    def test_real_timer_saves(self):
        cfg = Cfg()
        s = AudioStateSaver(cfg, delay_s=0.01)
        s.update("fader", 2)
        deadline = threading.Event()
        for _ in range(200):
            if cfg.saves:
                break
            deadline.wait(0.01)
        assert cfg.saves == 1

    def test_controller_persists_everything(self, monkeypatch):
        c, _ = _ctrl(monkeypatch, Cfg({"audio.channels": 2}))
        c._available = False
        s, cfg, timers, clock = self._saver(c._config)
        c.set_state_saver(s)
        c.set_custom_gains([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        c.set_bass_treble(4, -4)
        c.set_fader(-3)
        c.set_balance(2)
        d = cfg.data
        assert d["audio.eq_custom_gains"] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        assert d["audio.eq_preset"] == "custom"
        assert (d["audio.bass"], d["audio.treble"]) == (4, -4)
        assert (d["audio.fader"], d["audio.balance"]) == (-3, 2)
        assert cfg.saves == 0
        clock["t"] = 60.0
        timers.fire_last()
        assert cfg.saves == 1


class TestLoadAtStartup:
    def test_custom_gains_and_values_loaded(self):
        cfg = Cfg({"audio.eq_custom_gains": [1, -2, 3, 0, 0, 0, 0, 0, 0, 99],
                   "audio.eq_preset": "custom", "audio.fader": 4, "audio.balance": -50,
                   "audio.bass": "loud"})
        c = PipeWireController(cfg, EventBus())
        assert EQ_PRESETS["custom"] == [1, -2, 3, 0, 0, 0, 0, 0, 0, 12]
        assert c.current_eq_preset == "custom"
        assert (c.fader, c.balance, c.bass) == (4, -10, 0)

    def test_garbage_is_ignored(self):
        before = list(EQ_PRESETS["custom"])
        c = PipeWireController(Cfg({"audio.eq_custom_gains": ["x"],
                                    "audio.eq_preset": "../../etc"}), EventBus())
        assert EQ_PRESETS["custom"] == before
        assert c.current_eq_preset == "flat"

    def test_validate_custom_gains(self):
        assert validate_custom_gains([1, 2]) == [1, 2] + [0] * 8
        assert validate_custom_gains([True] * 10) is None
        assert validate_custom_gains("1,2,3") is None
        assert validate_custom_gains(list(range(100))) is None


# ── startup volume ─────────────────────────────────────────────────────────

class TestStartupVolume:
    def test_default_mode(self):
        assert compute_startup_volume(Cfg({"audio.startup_volume": 22,
                                           "audio.last_volume": 80})) == 22

    def test_last_mode_capped(self):
        cfg = Cfg({"audio.startup_volume": 22, "audio.startup_volume_mode": "last",
                   "audio.last_volume": 80, "audio.startup_volume_max": 45})
        assert compute_startup_volume(cfg) == 45
        cfg.data["audio.last_volume"] = 30
        assert compute_startup_volume(cfg) == 30

    def test_last_mode_without_saved_volume_uses_default(self):
        assert compute_startup_volume(Cfg({"audio.startup_volume": 22,
                                           "audio.startup_volume_mode": "last"})) == 22

    def test_last_mode_default_cap(self):
        cfg = Cfg({"audio.startup_volume_mode": "last", "audio.last_volume": 100})
        assert compute_startup_volume(cfg) == ast.DEFAULT_STARTUP_VOLUME_MAX

    def test_backward_compatible_master_volume(self):
        assert compute_startup_volume(Cfg({"audio.master_volume": 70})) == 70
        assert compute_startup_volume(Cfg()) == ast.DEFAULT_STARTUP_VOLUME

    def test_overlay_master_volume_beats_base_startup_volume(self, tmp_path):
        from src.core.config import BCMConfig
        local = tmp_path / "local.yaml"
        local.write_text("audio:\n  master_volume: 60\n")
        cfg = BCMConfig(config_path="config/bcm_config.yaml", platform_override="x86",
                        local_path=str(local), env={})
        assert cfg.get("audio.startup_volume") == 25       # from the base
        assert compute_startup_volume(cfg) == 60
        cfg.set("audio.startup_volume", 30)                 # set on the Audio screen
        assert compute_startup_volume(cfg) == 30

    def test_overlay_without_master_volume_uses_startup_volume(self, tmp_path):
        from src.core.config import BCMConfig
        cfg = BCMConfig(config_path="config/bcm_config.yaml", platform_override="x86",
                        local_path=str(tmp_path / "local.yaml"), env={})
        assert compute_startup_volume(cfg) == 25

    def test_garbage(self):
        cfg = Cfg({"audio.startup_volume": "loud", "audio.master_volume": 300,
                   "audio.startup_volume_mode": ["last"]})
        assert compute_startup_volume(cfg) == 100

    def test_start_audio_uses_it_and_flushes_on_shutdown(self, monkeypatch):
        from unittest import mock
        from src.audio import volume
        pw_ctrl = mock.MagicMock(available=False, hardware_sink=None)
        monkeypatch.setattr(volume, "PipeWireController", lambda c, b: pw_ctrl)
        cfg = Cfg({"audio.spectrum_enabled": False, "audio.mic_router": False,
                   "audio.startup_volume": 33, "audio.master_volume": 70})
        bus = EventBus()
        volume.start_audio(cfg, bus)
        internals = bus.get_last("audio._internals")[0]
        assert internals["volume"].volume == 33
        saver = internals["state_saver"]
        pw_ctrl.set_state_saver.assert_called_once_with(saver)
        internals["volume"].set_volume(40)
        assert cfg.saves == 0 and saver.pending
        bus.publish("power.shutting_down", True)
        for _ in range(200):
            if cfg.saves:
                break
            threading.Event().wait(0.01)
        assert cfg.saves == 1 and cfg.data["audio.last_volume"] == 40


# ── web API ────────────────────────────────────────────────────────────────

class TestAudioApi:
    @pytest.fixture
    def env(self, monkeypatch):
        from src.core.config import BCMConfig
        from src.dashboard.web_viewer import WebViewer
        bus = EventBus()
        cfg = BCMConfig(platform_override="x86")
        cfg.saves = 0

        def fake_save(path=None):
            cfg.saves += 1
            return True

        cfg.save = fake_save
        cfg._data.pop("dashboard", None)
        pw = PipeWireController(Cfg({"audio.channels": 4}), bus)
        vol = VolumeController(pw, bus, initial_volume=30)
        bus.publish("audio._internals", {"pipewire": pw, "volume": vol})
        viewer = WebViewer(host="127.0.0.1", port=5098, event_bus=bus, config=cfg)
        client = viewer._build_app().test_client()
        return SimpleNamespace(client=client, cfg=cfg, pw=pw, vol=vol, bus=bus, viewer=viewer)

    def test_get_has_new_fields(self, env):
        body = env.client.get("/api/audio/eq").get_json()
        for key in ("fader", "balance", "custom_gains", "channels", "startup_volume",
                    "startup_volume_mode", "startup_volume_max", "volume"):
            assert key in body
        assert body["channels"]["configured"] == 4
        assert body["volume"] == 30

    def test_post_fader_balance(self, env):
        res = env.client.post("/api/audio/eq", json={"fader": 15, "balance": -3,
                                                     "evil": "x"})
        assert res.status_code == 200 and res.get_json()["ok"] is True
        assert (env.pw.fader, env.pw.balance) == (10, -3)

    def test_post_rejects_invalid_without_applying(self, env):
        res = env.client.post("/api/audio/eq", json={"fader": 2, "balance": "left"})
        assert res.status_code == 400
        assert res.get_json()["fields"] == ["balance"]
        assert env.pw.fader == 0
        for bad in ({"preset": "../x"}, {"gains": "1,2"}, {"bass": True},
                    {"startup_volume_mode": "max"}, {"startup_volume": None}):
            assert env.client.post("/api/audio/eq", json=bad).status_code == 400
        assert env.client.post("/api/audio/eq", json=[1, 2]).status_code == 400

    def test_post_startup_settings_persisted(self, env):
        res = env.client.post("/api/audio/eq", json={
            "startup_volume": 140, "startup_volume_mode": "last", "startup_volume_max": 40})
        body = res.get_json()
        assert res.status_code == 200 and body["persisted"] is True
        assert env.cfg.get("audio.startup_volume") == 100
        assert env.cfg.get("audio.startup_volume_mode") == "last"
        assert env.cfg.saves == 1
        got = env.client.get("/api/audio/eq").get_json()
        assert (got["startup_volume"], got["startup_volume_mode"],
                got["startup_volume_max"]) == (100, "last", 40)

    def test_post_startup_volume_keeps_legacy_master_volume_in_step(self, env):
        env.cfg.set("audio.master_volume", 60)     # an old local.yaml override
        assert env.client.get("/api/audio/eq").get_json()["startup_volume"] == 60
        res = env.client.post("/api/audio/eq", json={"startup_volume": 25})
        assert res.status_code == 200
        assert env.cfg.get("audio.master_volume") == 25
        assert env.client.get("/api/audio/eq").get_json()["startup_volume"] == 25

    def test_mixed_request_without_audio_changes_nothing(self, env, monkeypatch):
        bus = EventBus()
        from src.dashboard.web_viewer import WebViewer
        viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=env.cfg)
        client = viewer._build_app().test_client()
        before = env.cfg.get("audio.startup_volume")
        res = client.post("/api/audio/eq", json={"startup_volume": 77, "fader": 3})
        assert res.status_code == 503
        assert res.get_json() == {"ok": False, "error": "audio not available"}
        assert env.cfg.get("audio.startup_volume") == before and env.cfg.saves == 0
        # Startup settings alone still work without the audio controller.
        assert client.post("/api/audio/eq", json={"startup_volume": 77}).status_code == 200
        assert env.cfg.get("audio.startup_volume") == 77

    def test_get_channels_reason(self, env):
        env.pw._eq_target_override = "aec_sink"
        ch = env.client.get("/api/audio/eq").get_json()["channels"]
        assert ch["active"] == 2 and ch["reason"] == "aec"

    def test_post_too_large(self, env):
        res = env.client.post("/api/audio/eq", data="x" * 5000,
                              content_type="application/json")
        assert res.status_code == 413

    def test_volume_route_validates(self, env):
        assert env.client.post("/api/audio/volume", json={"volume": 55}).status_code == 200
        assert env.vol.volume == 55
        assert env.client.post("/api/audio/volume", json={"volume": "55"}).status_code == 400
        assert env.client.post("/api/audio/volume", json={"mute": "yes"}).status_code == 400
        assert env.client.post("/api/audio/volume", json={"mute": True}).status_code == 200
