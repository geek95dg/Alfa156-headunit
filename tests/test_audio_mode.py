"""Output mode JVC (AUX) / TDA and the peak limiter (docs/WDROZENIE_M910Q.md § 14.4).

* audio_state: the mode value, the profiles (built-in, base / overlay
  override, garbage repaired), the switch writes (only deviations stashed in
  ``audio.output_mode_store.<mode>``, a round trip restores both modes'
  tweaks, non-mode keys untouched, the master_volume mirror, legacy layout
  overrides not stashed), the first-start migration with the real base
  config and a tmp local.yaml, start_audio's order;
* the controller: the JVC masks (fader 0, DTA off — values kept), a stereo
  graph, TDA identical to the legacy (no key) behaviour, the live switch
  (one restart, saved at once, published, A2DP re-attached), the volume
  clamp in VolumeController BEFORE the switch;
* the limiter: rendered LADSPA nodes and links, the plugin probe, the
  status reasons, the preamp drive, the fallback (the limiter is dropped
  first), a limiter change restarts the child;
* the web API: GET fields, POST /api/audio/output_mode, the DSP limiter
  key, the payload whitelist.

Nothing touches the real system: commands and the EQ child are faked, the
plugin probe goes through the ``_find_limiter`` seam / an ``exists`` stub.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from unittest import mock

import pytest
import yaml

from src.audio import audio_state as ast
from src.audio import dsp
from src.audio import pipewire_ctrl as pc
from src.audio.pipewire_ctrl import _build_filter_chain_conf
from src.audio.volume import VolumeController
from src.core.event_bus import EventBus
from tests import test_audio_dsp as dsp_tests
from tests import test_audio_quad as quad_tests
from tests.test_audio_dsp import AMBIENCE_60, _controller, _live, _parse
from tests.test_audio_quad import (  # noqa: F401  (_restore_presets: autouse fixture)
    AliveProc, Cfg, FakeTimers, _restore_presets,
)

REPO = Path(__file__).resolve().parent.parent
BASE = REPO / "config" / "bcm_config.yaml"
PLUGIN = "/usr/lib/ladspa/fast_lookahead_limiter_1913.so"

TDA_FLAT = {"audio.channels": 4, "audio.hw_volume": 100, "audio.hpf_front_hz": 50,
            "audio.hpf_front_slope": 12, "audio.startup_volume": 25,
            "audio.startup_volume_max": 45}
JVC_FLAT = {"audio.channels": 2, "audio.hw_volume": 100, "audio.hpf_front_hz": 0,
            "audio.hpf_front_slope": 12, "audio.startup_volume": 55,
            "audio.startup_volume_max": 70}


class OverlayCfg(Cfg):
    """Cfg with a local overlay (for the master_volume rule)."""

    def __init__(self, data=None, overlay=None):
        super().__init__(data)
        self._overlay = overlay or {}

    def overlay(self):
        return {"audio": dict(self._overlay)}


def _apply(cfg, changes):
    for key, value in changes.items():
        cfg.data[f"audio.{key}"] = value


def _jvc_cfg(**extra):
    data = dict(JVC_FLAT, **{"audio.output_mode": "jvc_aux",
                             "audio.output_mode_applied": "jvc_aux"})
    data.update(extra)
    return Cfg(data)


def _bcm(local):
    from src.core.config import BCMConfig
    return BCMConfig(config_path=str(BASE), platform_override="x86",
                     local_path=str(local), env={})


@pytest.fixture(autouse=True)
def _fresh_warnings():
    ast._warned_modes.clear()
    yield
    ast._warned_modes.clear()


# ── audio_state: mode value and profiles ───────────────────────────────────

class TestModeValue:
    def test_valid_output_mode(self):
        assert ast.valid_output_mode("jvc_aux") == "jvc_aux"
        assert ast.valid_output_mode("tda") == "tda"
        for bad in ("JVC_AUX", " tda", None, 4, ["tda"], "evil"):
            assert ast.valid_output_mode(bad) is None, bad
        assert ast.valid_output_mode("evil", "tda") == "tda"

    def test_absent_is_legacy(self):
        assert ast.output_mode(Cfg()) is None
        assert ast.effective_output_mode(Cfg()) == "tda"

    def test_garbage_is_tda_with_one_warning(self, caplog):
        cfg = Cfg({"audio.output_mode": "jvc"})
        with caplog.at_level(logging.WARNING, logger=ast.log.name):
            assert ast.output_mode(cfg) == "tda"
            assert ast.output_mode(cfg) == "tda"
        assert sum("audio.output_mode" in r.getMessage() for r in caplog.records) == 1

    def test_profiles_builtin(self):
        jvc = ast.output_profile(Cfg(), "jvc_aux")
        assert jvc == {"channels": 2, "hw_volume": 100, "hpf_front_hz": 0, "hpf_front_slope": 12,
                       "startup_volume": 55, "startup_volume_max": 70, "fader": False,
                       "dta": False, "volume_ref_offset_db": -12.0, "eq_headroom_db": 0.0,
                       "voice_follow_volume": False}
        tda = ast.output_profile(Cfg(), "tda")
        assert tda == {"channels": 4, "hw_volume": 100, "hpf_front_hz": 50, "hpf_front_slope": 12,
                       "startup_volume": 25, "startup_volume_max": 45, "fader": True,
                       "dta": True, "volume_ref_offset_db": 0.0, "eq_headroom_db": 0.0,
                       "voice_follow_volume": True}
        assert ast.output_profile(Cfg(), "evil") == tda
        # A copy: callers may not change the built-in table.
        jvc["channels"] = 4
        assert ast.OUTPUT_PROFILES["jvc_aux"]["channels"] == 2

    def test_profile_override_and_repair(self):
        cfg = Cfg({"audio.output_profiles.jvc_aux": {
            "hw_volume": 85, "startup_volume": 60, "hpf_front_hz": 40,
            # garbage -> the built-in value, never something odd
            "channels": "four", "hpf_front_slope": 18, "fader": "no",
            "volume_ref_offset_db": 30, "evil": 1}})
        p = ast.output_profile(cfg, "jvc_aux")
        assert (p["hw_volume"], p["startup_volume"], p["hpf_front_hz"]) == (85, 60, 40)
        assert p["channels"] == 2 and p["hpf_front_slope"] == 12 and p["fader"] is False
        assert p["volume_ref_offset_db"] == 0.0          # clamped to -24..0
        assert "evil" not in p
        # The EQ reserve (opt-in, built-in 0): clamped to 0..12, garbage
        # keeps the built-in value.
        for raw, want in ((6, 6.0), (3, 3.0), (40, 12.0), (-5, 0.0), ("six", 0.0), (True, 0.0),
                          (float("nan"), 0.0)):
            cfg = Cfg({"audio.output_profiles.jvc_aux": {"eq_headroom_db": raw}})
            assert ast.output_profile(cfg, "jvc_aux")["eq_headroom_db"] == want, raw
        assert ast.output_profile(Cfg({"audio.output_profiles.tda": "x"}), "tda") == \
            ast.OUTPUT_PROFILES["tda"]

    def test_profile_override_from_local_yaml(self, tmp_path):
        local = tmp_path / "local.yaml"
        local.write_text("audio:\n  output_profiles:\n    jvc_aux:\n      hw_volume: 85\n")
        cfg = _bcm(local)
        p = ast.output_profile(cfg, "jvc_aux")
        assert p["hw_volume"] == 85 and p["startup_volume"] == 55     # rest from the base

    def test_mode_values_store_over_profile(self):
        cfg = Cfg({"audio.output_mode_store": {"tda": {"startup_volume": 30, "channels": 3,
                                                       "evil": 1},
                                               "bogus": {"startup_volume": 99}}})
        v = ast.mode_values(cfg, "tda")
        assert v["startup_volume"] == 30 and v["channels"] == 2     # 3 -> stereo (repaired)
        assert set(v) == set(ast.MODE_KEYS)


# ── audio_state: switching writes ───────────────────────────────────────────

class TestModeChanges:
    def test_legacy_to_jvc_stashes_only_deviations(self):
        cfg = Cfg(dict(TDA_FLAT, **{"audio.startup_volume": 30}))
        ch = ast.output_mode_changes(cfg, None, "jvc_aux")
        assert ch["output_mode_store"] == {"tda": {"startup_volume": 30}}
        for key in ast.MODE_KEYS:
            assert ch[key] == ast.OUTPUT_PROFILES["jvc_aux"][key], key
        assert ch["output_mode"] == ch["output_mode_applied"] == "jvc_aux"

    def test_no_deviation_no_store_row(self):
        ch = ast.output_mode_changes(Cfg(dict(TDA_FLAT)), "tda", "jvc_aux")
        assert ch["output_mode_store"] == {}

    def test_jvc_to_tda_restores_and_stashes(self):
        cfg = _jvc_cfg(**{"audio.hpf_front_hz": 40,
                          "audio.output_mode_store": {"tda": {"startup_volume": 30}}})
        ch = ast.output_mode_changes(cfg, "jvc_aux", "tda")
        assert ch["startup_volume"] == 30 and ch["channels"] == 4 and ch["hpf_front_hz"] == 50
        # store: tda removed (now active), the jvc tweak kept
        assert ch["output_mode_store"] == {"jvc_aux": {"hpf_front_hz": 40}}

    def test_round_trip_restores_both_modes(self):
        cfg = Cfg(dict(TDA_FLAT, **{"audio.startup_volume": 30, "audio.hpf_front_hz": 60}))
        _apply(cfg, ast.output_mode_changes(cfg, None, "jvc_aux"))
        cfg.data["audio.startup_volume"] = 65          # a JVC tweak
        cfg.data["audio.hpf_front_hz"] = 40
        _apply(cfg, ast.output_mode_changes(cfg, "jvc_aux", "tda"))
        assert cfg.data["audio.startup_volume"] == 30 and cfg.data["audio.hpf_front_hz"] == 60
        assert cfg.data["audio.channels"] == 4
        _apply(cfg, ast.output_mode_changes(cfg, "tda", "jvc_aux"))
        assert cfg.data["audio.startup_volume"] == 65 and cfg.data["audio.hpf_front_hz"] == 40
        assert cfg.data["audio.channels"] == 2
        assert cfg.data["audio.output_mode_store"] == {
            "tda": {"startup_volume": 30, "hpf_front_hz": 60}}

    def test_non_mode_keys_untouched(self):
        other = {"audio.eq_preset": "jazz", "audio.fader": -5, "audio.balance": 2,
                 "audio.rear_mode": "ambience", "audio.rear_width": 60,
                 "audio.dta_position": "driver", "audio.hpf_rear_hz": 50,
                 "audio.hpf_rear_slope": 24, "audio.loudness": 1, "audio.last_volume": 40,
                 "audio.limiter": "auto"}
        ch = ast.output_mode_changes(Cfg(dict(TDA_FLAT, **other)), "tda", "jvc_aux")
        allowed = set(ast.MODE_KEYS) | {"output_mode", "output_mode_applied",
                                        "output_mode_applied_profile",
                                        "output_mode_store", "master_volume"}
        assert set(ch) <= allowed
        assert "master_volume" not in ch                 # no overlay override

    def test_same_or_unknown_mode_is_nothing(self):
        assert ast.output_mode_changes(_jvc_cfg(), "jvc_aux", "jvc_aux") == {}
        assert ast.output_mode_changes(_jvc_cfg(), "jvc_aux", "evil") == {}
        assert ast.output_mode_changes(Cfg(TDA_FLAT), None, "tda") == {}

    def test_master_volume_mirror(self):
        # An old local.yaml master_volume would win over startup_volume
        # again: it follows the new start volume.
        cfg = OverlayCfg(dict(TDA_FLAT, **{"audio.master_volume": 33}),
                         overlay={"master_volume": 33})
        ch = ast.output_mode_changes(cfg, "tda", "jvc_aux")
        assert ch["master_volume"] == ch["startup_volume"] == 55
        # The overlay master_volume was the real start volume: stashed.
        assert ch["output_mode_store"] == {"tda": {"startup_volume": 33}}

    def test_legacy_layout_overrides_not_stashed(self, caplog):
        cfg = Cfg(dict(TDA_FLAT, **{"audio.channels": 2, "audio.hw_volume": 90}))
        with caplog.at_level(logging.WARNING, logger=ast.log.name):
            ch = ast.output_mode_changes(cfg, "tda", "jvc_aux", legacy_layout=True)
        assert ch["output_mode_store"] == {}
        assert sum("predates the output modes" in r.getMessage() for r in caplog.records) == 2
        # Not the first start: a layout tweak is a normal tweak.
        ch = ast.output_mode_changes(cfg, "tda", "jvc_aux")
        assert ch["output_mode_store"] == {"tda": {"channels": 2, "hw_volume": 90}}

    def test_write_through_saver_flushes(self):
        cfg = Cfg(dict(TDA_FLAT))
        saver = ast.AudioStateSaver(cfg, timer_factory=FakeTimers().factory)
        ch = ast.output_mode_changes(cfg, None, "jvc_aux")
        assert ast.write_audio_changes(cfg, ch, saver) is True
        assert cfg.saves == 1 and not saver.pending
        assert cfg.data["audio.output_mode_applied"] == "jvc_aux"
        assert ast.write_audio_changes(Cfg(save_ok=False), ch) is False
        assert ast.write_audio_changes(object(), ch) is False
        assert ast.write_audio_changes(cfg, {}) is True


# ── persistence: real base config + tmp local.yaml ──────────────────────────

class TestMigrationWithRealConfig:
    def test_first_start_moves_tda_values_to_the_store(self, tmp_path, caplog):
        local = tmp_path / "local.yaml"
        local.write_text("audio:\n  startup_volume: 30\n  eq_preset: rock\n")
        cfg = _bcm(local)
        with caplog.at_level(logging.INFO, logger=ast.log.name):
            assert ast.ensure_output_mode_applied(cfg) == ("tda", "jvc_aux")
        assert any("first start with output modes" in r.getMessage() for r in caplog.records)
        on_disk = yaml.safe_load(local.read_text())["audio"]
        assert on_disk["output_mode_applied"] == "jvc_aux"
        assert on_disk["output_mode_store"] == {"tda": {"startup_volume": 30}}
        assert on_disk["startup_volume"] == 55 and on_disk["channels"] == 2
        assert on_disk["hpf_front_hz"] == 0 and on_disk["eq_preset"] == "rock"
        # A reload gives the same values; nothing more to apply.
        again = _bcm(local)
        assert again.get("audio.startup_volume") == 55 and again.get("audio.channels") == 2
        assert ast.compute_startup_volume(again) == 55
        assert ast.ensure_output_mode_applied(again) is None

    def test_back_to_tda_leaves_no_layout_overrides(self, tmp_path):
        local = tmp_path / "local.yaml"
        cfg = _bcm(local)
        ast.ensure_output_mode_applied(cfg)
        ch = ast.output_mode_changes(cfg, "jvc_aux", "tda")
        assert ast.write_audio_changes(cfg, ch) is True
        on_disk = yaml.safe_load(local.read_text())["audio"]
        for key in ("channels", "hpf_front_hz", "hpf_front_slope", "startup_volume",
                    "startup_volume_max", "hw_volume"):
            assert key not in on_disk, key           # equal to the base = not written
        assert on_disk["output_mode"] == "tda" and on_disk["output_mode_applied"] == "tda"
        reloaded = _bcm(local)
        assert reloaded.get("audio.channels") == 4 and reloaded.get("audio.startup_volume") == 25
        assert ast.ensure_output_mode_applied(reloaded) is None

    @staticmethod
    def _edit_local(local, fn):
        raw = yaml.safe_load(local.read_text())
        fn(raw["audio"])
        local.write_text(yaml.safe_dump(raw))

    def test_profile_edit_after_the_migration_reaches_the_flat_keys(self, tmp_path):
        # Calibration § 14.4 step 3 is done AFTER the first start: the
        # override in local.yaml must reach the active mode on the restart.
        local = tmp_path / "local.yaml"
        ast.ensure_output_mode_applied(_bcm(local))
        assert yaml.safe_load(local.read_text())["audio"]["output_mode_applied_profile"] == \
            {k: ast.OUTPUT_PROFILES["jvc_aux"][k] for k in ast.MODE_KEYS}
        self._edit_local(local, lambda a: a.update(
            output_profiles={"jvc_aux": {"hw_volume": 85}}))
        cfg = _bcm(local)
        assert cfg.get("audio.hw_volume") == 100
        assert ast.ensure_output_mode_applied(cfg) is None          # no mode change
        assert cfg.get("audio.hw_volume") == 85
        reloaded = _bcm(local)
        assert reloaded.get("audio.hw_volume") == 85
        assert reloaded.get("audio.output_mode_applied_profile")["hw_volume"] == 85
        assert ast.output_profile_refresh_changes(reloaded, "jvc_aux") == {}
        # A switch to TDA does not stash the profile value as a user tweak,
        # and the way back gives the profile value again.
        assert ast.write_audio_changes(reloaded, ast.output_mode_changes(
            reloaded, "jvc_aux", "tda")) is True
        assert "jvc_aux" not in (reloaded.get("audio.output_mode_store") or {})
        assert reloaded.get("audio.hw_volume") == 100
        ast.write_audio_changes(reloaded, ast.output_mode_changes(reloaded, "tda", "jvc_aux"))
        assert reloaded.get("audio.hw_volume") == 85

    def test_profile_edit_keeps_the_users_own_value(self, tmp_path):
        local = tmp_path / "local.yaml"
        ast.ensure_output_mode_applied(_bcm(local))
        self._edit_local(local, lambda a: a.update(
            startup_volume=60, output_profiles={"jvc_aux": {"startup_volume": 50,
                                                            "hw_volume": 85}}))
        cfg = _bcm(local)
        ast.ensure_output_mode_applied(cfg)
        assert cfg.get("audio.startup_volume") == 60                # the user's
        assert cfg.get("audio.hw_volume") == 85                     # the profile's

    def test_profile_edit_without_a_snapshot_uses_the_builtin(self, tmp_path):
        # An install migrated before the snapshot existed.
        local = tmp_path / "local.yaml"
        ast.ensure_output_mode_applied(_bcm(local))
        self._edit_local(local, lambda a: (
            a.pop("output_mode_applied_profile"),
            a.update(output_profiles={"jvc_aux": {"hw_volume": 85}})))
        cfg = _bcm(local)
        ast.ensure_output_mode_applied(cfg)
        assert cfg.get("audio.hw_volume") == 85
        assert yaml.safe_load(local.read_text())["audio"][
            "output_mode_applied_profile"]["hw_volume"] == 85

    def test_legacy_config_without_the_key_is_untouched(self, tmp_path):
        base = tmp_path / "base.yaml"
        raw = yaml.safe_load(BASE.read_text())
        raw["audio"].pop("output_mode")
        base.write_text(yaml.safe_dump(raw))
        from src.core.config import BCMConfig
        cfg = BCMConfig(config_path=str(base), platform_override="x86",
                        local_path=str(tmp_path / "local.yaml"), env={})
        assert ast.ensure_output_mode_applied(cfg) is None
        assert not (tmp_path / "local.yaml").exists()

    def test_start_audio_migrates_before_the_controller(self, tmp_path, monkeypatch):
        from src.audio import volume
        cfg = _bcm(tmp_path / "local.yaml")
        cfg.set("audio.spectrum_enabled", False)
        cfg.set("audio.mic_router", False)
        seen = {}
        pw_ctrl = mock.MagicMock(available=False, hardware_sink=None)

        def make(c, b):
            seen["channels"] = c.get("audio.channels")
            seen["applied"] = c.get("audio.output_mode_applied")
            return pw_ctrl

        monkeypatch.setattr(volume, "PipeWireController", make)
        bus = EventBus()
        volume.start_audio(cfg, bus)
        assert seen == {"channels": 2, "applied": "jvc_aux"}
        # A fresh install starts at the JVC start volume.
        assert bus.get_last("audio._internals")[0]["volume"].volume == 55


# ── controller: masks, layout, live switch ──────────────────────────────────

def _start(monkeypatch, tmp_path, cfg, find=None):
    """A controller whose EQ child "starts" (Popen faked; the rendered
    configs are collected). Returns (c, started, bus)."""
    monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
    c, _ = _controller(monkeypatch, cfg)
    c._find_limiter = find or (lambda: None)
    c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
    started = []
    monkeypatch.setattr(pc.subprocess, "Popen",
                        lambda argv, **kw: started.append(
                            open(str(tmp_path / "eq.conf")).read()) or AliveProc())
    monkeypatch.setattr(pc.time, "sleep", lambda s: None)
    monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: True)
    monkeypatch.setattr(c, "_settle_levels", lambda: None)
    return c, started


class TestControllerModes:
    def test_jvc_masks_fader_and_dta(self, monkeypatch):
        c, _ = _controller(monkeypatch, _jvc_cfg(**{"audio.fader": -5,
                                                    "audio.dta_position": "driver"}))
        assert c.output_mode == "jvc_aux" and c._wanted_channels() == 2
        g = c.channel_gains()
        assert g["fl"] == g["fr"] == 1.0
        assert c._fader == -5                            # kept for TDA
        assert set(c._dta()["delay_s"].values()) == {0.0}
        assert c.dsp_settings["dta_position"] == "driver"
        info = c.channels_info
        assert info["output_mode"] == "jvc_aux" and info["fader"] is False and info["dta"] is False

    def test_jvc_renders_a_stereo_graph(self, monkeypatch, tmp_path):
        c, started = _start(monkeypatch, tmp_path, _jvc_cfg(**{"audio.dta_position": "driver"}))
        c._apply_eq_dsp([0] * 10)
        conf = started[0]
        assert "stereo" in conf.splitlines()[0] and "JVC DSP" in conf.splitlines()[0]
        assert "FL FR RL RR" not in conf
        for absent in ("mx_", "td_rl", "hpa_rl", "label = invert"):
            assert absent not in conf, absent
        nodes, _, _, outputs = _parse(conf)
        assert outputs == ["g_fl:Out", "g_fr:Out"]
        assert nodes["hpa_fl"][1]["Freq"] <= 10.0        # front HPF off in jvc_aux
        c._stopping = True

    def test_tda_equals_legacy(self, monkeypatch, tmp_path):
        base = dict(TDA_FLAT, **{"audio.fader": -5, "audio.dta_position": "driver",
                                 "audio.loudness": 1})
        legacy, s1 = _start(monkeypatch, tmp_path, Cfg(dict(base)))
        legacy._apply_eq_dsp([0] * 10)
        legacy._stopping = True
        tda, s2 = _start(monkeypatch, tmp_path, Cfg(dict(base, **{"audio.output_mode": "tda"})))
        tda._apply_eq_dsp([0] * 10)
        tda._stopping = True
        assert s1 == s2
        assert legacy.channel_gains() == tda.channel_gains()
        assert legacy._dta() == tda._dta()
        drop = ("output_mode",)
        st1 = {k: v for k, v in legacy.dsp_status.items() if k not in drop}
        st2 = {k: v for k, v in tda.dsp_status.items() if k not in drop}
        assert st1 == st2

    def test_live_switch_jvc_to_tda(self, monkeypatch, tmp_path):
        cfg = _jvc_cfg(**{"audio.output_mode_store": {"tda": {"startup_volume": 30}}})
        c, started = _start(monkeypatch, tmp_path, cfg)
        saver = ast.AudioStateSaver(cfg, timer_factory=FakeTimers().factory)
        c.set_state_saver(saver)
        attached = threading.Event()
        monkeypatch.setattr(c, "attach_bt_audio", attached.set)
        modes = []
        c._event_bus.subscribe("audio.output_mode", lambda t, v, ts: modes.append(v))
        assert c.set_output_mode("tda") is True
        assert len(started) == 1 and "quad" in started[0].splitlines()[0]
        assert c._eq_running_channels == 4
        for key, value in TDA_FLAT.items():
            want = 30 if key == "audio.startup_volume" else value
            assert cfg.data[key] == want, key
        assert cfg.data["audio.output_mode"] == "tda"
        assert cfg.data["audio.output_mode_store"] == {}
        assert cfg.saves == 1 and not saver.pending and c.output_mode_persisted is True
        assert modes == ["tda"]
        assert attached.wait(5), "A2DP not re-attached after routing"
        assert c._dsp["hpf_front_hz"] == 50
        # The same mode again: nothing (no restart, no save).
        assert c.set_output_mode("tda") is True
        assert len(started) == 1 and cfg.saves == 1
        assert c.set_output_mode("evil") is False
        c._stopping = True

    def test_switch_without_pipewire_still_saves_and_publishes(self, monkeypatch):
        c, _ = _controller(monkeypatch, _jvc_cfg())
        c._available = False
        published = []
        c._event_bus.subscribe("audio.channels", lambda t, v, ts: published.append(v))
        assert c.set_output_mode("tda") is True
        assert c._config.data["audio.channels"] == 4 and c._config.saves == 1
        assert published and published[-1]["output_mode"] == "tda"


class TestVolumeClamp:
    def _vol(self, monkeypatch, volume):
        c, _ = _controller(monkeypatch, _jvc_cfg())
        c._available = False
        seen = []
        monkeypatch.setattr(c, "set_output_mode",
                            lambda m: seen.append((m, vol.volume)) or True)
        monkeypatch.setattr(type(c), "output_mode", property(lambda self: "jvc_aux"))
        vol = VolumeController(c, EventBus(), initial_volume=volume)
        return vol, seen

    def test_80_lands_at_25_before_the_switch(self, monkeypatch):
        vol, seen = self._vol(monkeypatch, 80)
        res = vol.switch_output_mode("tda")
        assert seen == [("tda", 25)]                     # clamped BEFORE the switch
        assert res["changed"] is True and res["volume"] == 25 and vol.volume == 25

    def test_quiet_volume_stays(self, monkeypatch):
        vol, seen = self._vol(monkeypatch, 20)
        res = vol.switch_output_mode("tda")
        assert seen == [("tda", 20)] and res["volume"] == 20

    def test_same_or_unknown_mode_changes_nothing(self, monkeypatch):
        vol, seen = self._vol(monkeypatch, 80)
        assert vol.switch_output_mode("jvc_aux")["changed"] is False
        assert vol.switch_output_mode("evil")["changed"] is False
        assert seen == [] and vol.volume == 80


# ── limiter: graph, probe, status ───────────────────────────────────────────

def _lim_conf(monkeypatch, channels=2, limiter=PLUGIN, cfg=None):
    c, _ = _controller(monkeypatch, cfg or Cfg({"audio.channels": channels,
                                               "audio.limiter": "auto"}))
    matrix = channels == 4
    values = dict(c._dsp_params(quad=channels == 4, matrix=matrix, limiter=True))
    return _build_filter_chain_conf([0] * 10, None, channels=channels,
                                    channel_gains=c.channel_gains(),
                                    rear=AMBIENCE_60 if matrix else None,
                                    dsp_values=values, limiter=limiter)


class TestLimiterGraph:
    def test_stereo_nodes_and_links(self, monkeypatch):
        conf = _lim_conf(monkeypatch)
        assert re.search(r'\{ type = ladspa name = lim_f plugin = "' + re.escape(PLUGIN)
                         + r'" label = fastLookaheadLimiter control = \{ "Input gain \(dB\)" = 0\.0 '
                         r'"Limit \(dB\)" = -1\.0 "Release time \(s\)" = 0\.2 \} \}', conf), conf
        links = re.findall(r'\{ output = "([^"]+)" input = "([^"]+)" \}', conf)
        assert ("g_fl:Out", "lim_f:Input 1") in links and ("g_fr:Out", "lim_f:Input 2") in links
        outputs = re.findall(r'"([^"]+)"', re.search(r"outputs = \[ (.*?) \]", conf).group(1))
        assert outputs == ["lim_f:Output 1", "lim_f:Output 2"]
        assert "lim_r" not in conf and "limiter" in conf.splitlines()[0]
        # Every input port has exactly one source.
        targets = [inp for _, inp in links]
        assert len(targets) == len(set(targets))
        # The builtin part is unchanged (the existing structure checks).
        nodes, _, _, _ = _parse(conf)
        assert len(nodes) == 40

    def test_quad_adds_lim_r(self, monkeypatch):
        conf = _lim_conf(monkeypatch, channels=4)
        links = re.findall(r'\{ output = "([^"]+)" input = "([^"]+)" \}', conf)
        for src, dst in (("g_fl:Out", "lim_f:Input 1"), ("g_fr:Out", "lim_f:Input 2"),
                         ("g_rl:Out", "lim_r:Input 1"), ("g_rr:Out", "lim_r:Input 2")):
            assert (src, dst) in links
        outputs = re.findall(r'"([^"]+)"', re.search(r"outputs = \[ (.*?) \]", conf).group(1))
        assert outputs == ["lim_f:Output 1", "lim_f:Output 2", "lim_r:Output 1", "lim_r:Output 2"]
        targets = [inp for _, inp in links]
        assert len(targets) == len(set(targets))
        assert len(_parse(conf)[0]) == 62

    def test_plain_graph_and_unsafe_paths_have_no_limiter(self, monkeypatch):
        plain = _build_filter_chain_conf([0] * 10, None, channels=2, limiter=PLUGIN)
        assert "lim_" not in plain and "ladspa" not in plain
        for bad in ('/usr/lib/ladspa/x" evil.so', "relative/lim.so", "", 5):
            assert "lim_" not in _lim_conf(monkeypatch, limiter=bad), bad

    def test_find_ladspa_limiter(self):
        def exists_in(*paths):
            return lambda p: p in paths

        loader = "/usr/lib/x86_64-linux-gnu/spa-0.2/filter-graph/" + pc.FILTER_GRAPH_LADSPA
        fg = "/usr/lib/x86_64-linux-gnu/spa-0.2/filter-graph"
        # No filter-graph dir (PipeWire <= 1.2): the plugin file suffices.
        assert pc.find_ladspa_limiter({}, exists_in(PLUGIN)) == PLUGIN
        assert pc.find_ladspa_limiter({}, exists_in()) is None
        # LADSPA_PATH first (absolute entries only), then the system dirs.
        mine = "/opt/lad/" + pc.LIMITER_PLUGIN_FILE
        env = {"LADSPA_PATH": "rel/dir:/opt/lad"}
        assert pc.find_ladspa_limiter(env, exists_in(PLUGIN, mine)) == mine
        assert pc.find_ladspa_limiter({"LADSPA_PATH": "rel"},
                                      exists_in("rel/" + pc.LIMITER_PLUGIN_FILE)) is None
        # PipeWire 1.4: a filter-graph dir without the LADSPA loader = None.
        assert pc.find_ladspa_limiter({}, exists_in(PLUGIN, fg)) is None
        assert pc.find_ladspa_limiter({}, exists_in(PLUGIN, fg, loader)) == PLUGIN
        # SPA_PLUGIN_DIR is honoured too.
        spa = "/opt/spa"
        assert pc.find_ladspa_limiter({"SPA_PLUGIN_DIR": spa},
                                      exists_in(PLUGIN, spa + "/filter-graph",
                                                spa + "/filter-graph/" + pc.FILTER_GRAPH_LADSPA)) \
            == PLUGIN
        # An unsafe directory name is refused (it goes into the config).
        odd = '/opt/la d"x/' + pc.LIMITER_PLUGIN_FILE
        assert pc.find_ladspa_limiter({"LADSPA_PATH": '/opt/la d"x'}, exists_in(odd)) is None

    def test_status_reasons(self, monkeypatch):
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 2, "audio.limiter": "auto"}))
        c._find_limiter = lambda: PLUGIN
        st = c.dsp_status["limiter"]
        assert st == {"mode": "auto", "available": True, "active": False, "reason": "",
                      "ceiling_db": -1.0, "drive_db": 4.0}
        c2, _ = _controller(monkeypatch, Cfg({"audio.channels": 2, "audio.limiter": "auto"}))
        c2._find_limiter = lambda: None
        assert c2.dsp_status["limiter"]["reason"] == "missing_plugin"
        assert c2._wanted_limiter() is False
        c3, _ = _controller(monkeypatch, Cfg({"audio.channels": 2, "audio.limiter": "off"}))
        c3._find_limiter = lambda: PLUGIN
        assert c3.dsp_status["limiter"]["reason"] == "off" and c3._wanted_limiter() is False
        c4, _ = _controller(monkeypatch, Cfg({"audio.channels": 2}))      # no key = off
        c4._find_limiter = lambda: PLUGIN
        assert c4.dsp_status["limiter"]["mode"] == "off"
        c5, _ = _controller(monkeypatch, Cfg({"audio.channels": 2, "audio.limiter": "auto",
                                              "audio.dsp_enabled": False}))
        c5._find_limiter = lambda: PLUGIN
        assert c5.dsp_status["limiter"]["reason"] == "no_dsp"

    def test_started_graph_with_and_without_plugin(self, monkeypatch, tmp_path):
        cfg = Cfg({"audio.channels": 2, "audio.limiter": "auto"})
        c, started = _start(monkeypatch, tmp_path, cfg, find=lambda: PLUGIN)
        c._apply_eq_dsp([0] * 10)
        assert "name = lim_f" in started[0] and c._eq_running_limiter is True
        assert c.dsp_status["limiter"]["active"] is True
        c._stopping = True
        c2, started2 = _start(monkeypatch, tmp_path, Cfg(dict(cfg.data)), find=lambda: None)
        c2._apply_eq_dsp([0] * 10)
        assert "lim_" not in started2[0] and c2._eq_running_limiter is False
        c2._stopping = True


class TestLimiterPreamp:
    def test_drive_in_preamp_attenuation(self):
        assert dsp.preamp_attenuation_db(5.0, 100, 0.0) == 5.0
        assert dsp.preamp_attenuation_db(5.0, 100, 0.0, drive_db=4.0) == 1.0
        assert dsp.preamp_attenuation_db(5.0, 50, 0.0) == 0.0
        assert dsp.preamp_attenuation_db(5.0, 50, 0.0, drive_db=4.0) == 0.0
        # The drive is clamped to 0..6.
        assert dsp.preamp_attenuation_db(8.0, 100, 0.0, drive_db=99) == \
            dsp.preamp_attenuation_db(8.0, 100, 0.0, drive_db=6.0) == 2.0
        assert dsp.preamp_attenuation_db(5.0, 100, 0.0, drive_db=-3) == 5.0
        assert dsp.valid_limiter_drive("x") == dsp.LIMITER_DRIVE_DB
        assert dsp.valid_limiter_drive(9) == dsp.LIMITER_DRIVE_MAX_DB

    def test_status_follows_the_running_limiter(self, monkeypatch):
        cfg = Cfg({"audio.channels": 2, "audio.limiter": "auto", "audio.bass_boost": 5,
                   "audio.loudness": 2})
        c, _ = _controller(monkeypatch, cfg)
        c._find_limiter = lambda: PLUGIN
        c._volume_pct = 100
        monkeypatch.setattr(c, "_fallback_volume", lambda: 100)
        c._eq_running_channels = 2
        c._eq_running_limiter = False
        without = c.dsp_status["attenuation_db"]
        c._eq_running_limiter = True
        with_lim = c.dsp_status["attenuation_db"]
        assert without >= 4.0 and with_lim == pytest.approx(without - 4.0)

    def test_jvc_reference_offset_keeps_loudness_at_80(self, monkeypatch):
        assert dsp.loudness_amount(80, -12.0) > dsp.loudness_amount(80, 0.0)
        # Vol-link grows with the volume: the offset holds it back.
        assert dsp.vol_link_amount(80, -12.0) < dsp.vol_link_amount(80, 0.0)
        tda, _ = _controller(monkeypatch, Cfg(dict(TDA_FLAT, **{"audio.loudness": 1,
                                                                "audio.output_mode": "tda"})))
        jvc, _ = _controller(monkeypatch, _jvc_cfg(**{"audio.loudness": 1}))
        for c in (tda, jvc):
            monkeypatch.setattr(c, "_fallback_volume", lambda: 80)
        assert jvc._effects()["loudness_amount"] > tda._effects()["loudness_amount"]


class TestLimiterFallback:
    def test_dead_limiter_graph_is_dropped_first(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        c, _ = _controller(monkeypatch, Cfg({"audio.channels": 4, "audio.limiter": "auto"}))
        c._find_limiter = lambda: PLUGIN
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
            if "lim_f" in text:
                return Dead()
            done.set()
            return AliveProc()

        monkeypatch.setattr(pc.subprocess, "Popen", popen)
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: True)
        monkeypatch.setattr(c, "_settle_levels", lambda: None)
        c._apply_eq_dsp([0] * 10)
        assert done.wait(5)
        assert len(started) == 3                       # limiter, limiter retry, without
        assert all("lim_f" in t for t in started[:2]) and "lim_" not in started[2]
        # The DSP stages and the layout survive.
        assert all("JVC DSP" in t and "rear matrix" in t.splitlines()[0] for t in started)
        assert c._limiter_failed is True and c._dsp_failed is False
        assert c._eq_running_channels == 4 and c._eq_running_dsp is True
        assert c.dsp_status["limiter"]["reason"] == "failed"
        c._stopping = True

    def test_limiter_change_restarts_the_child(self, monkeypatch):
        c, calls, restarts, _, _ = _live(monkeypatch, Cfg({"audio.channels": 4,
                                                          "audio.limiter": "auto"}))
        c._find_limiter = lambda: PLUGIN
        c._limiter_failed = True
        calls.clear()
        assert c.set_dsp(limiter="off") is True
        assert len(restarts) == 1 and not any(a[0] == "pw-cli" for a in calls)
        assert c.dsp_settings["limiter"] == "off"
        assert c.set_dsp(limiter="auto") is True
        assert len(restarts) == 2 and c._limiter_failed is False   # a fresh chance
        # Any other key stays live (pw-cli, no restart).
        calls.clear()
        c._eq_running_limiter = c._wanted_limiter()
        assert c.set_dsp(loudness=1) is True
        assert len(restarts) == 2 and any(a[0] == "pw-cli" for a in calls)


# ── EQ headroom reserve (owner: "in JVC mode the EQ is not audible") ────────

def _reserve_cfg(db=6, **extra):
    """JVC mode with the optional EQ reserve turned on (local.yaml)."""
    return _jvc_cfg(**{"audio.output_profiles.jvc_aux": {"eq_headroom_db": db}}, **extra)


class TestEqReserve:
    """The optional fixed EQ reserve (dsp.py "EQ headroom reserve"; off by
    default, ``audio.output_profiles.<mode>.eq_headroom_db``).

    BCM runs at 60-100 % in the JVC mode; with the volume-aware preamp alone
    a boost near the top of the knob is paid for by turning the REST down.
    The reserve keeps the level steady — it does NOT change the tilt (bass
    against mids), which is the band gain either way
    (test_reserve_moves_the_level_not_the_tilt). These walk the graph the
    controller renders, like TestGraphResponse."""

    def _render(self, monkeypatch, cfg, volume, gains, limiter=False):
        c, _ = _controller(monkeypatch, cfg)
        c._find_limiter = lambda: PLUGIN
        pc.EQ_PRESETS["custom"] = list(gains)       # restored by _restore_presets
        c._current_eq = "custom"
        c._user_volume = volume
        quad = c._wanted_channels() == 4
        values = dict(c._dsp_params(quad=quad, matrix=False, limiter=limiter))
        conf = _build_filter_chain_conf(c._effective_gains(gains), None,
                                        channels=4 if quad else 2,
                                        channel_gains=c.channel_gains(), dsp_values=values,
                                        limiter=PLUGIN if limiter else None)
        return c, dsp_tests.TestGraphResponse._walk(conf)

    def test_formula(self):
        # Flat and cuts: exactly the reserve, at every volume (a cut is
        # never "compensated" upward, the reference never moves).
        for vol in (0, 30, 80, 100):
            assert dsp.preamp_attenuation_db(0.0, vol, 0.0, 4.0, 6.0) == 6.0
            assert dsp.preamp_attenuation_db(-10.0, vol, 0.0, 4.0, 6.0) == 6.0
        # A boost up to reserve + drive costs nothing even at 100 % ...
        assert dsp.preamp_attenuation_db(10.0, 100, 0.0, 4.0, 6.0) == 6.0
        assert dsp.preamp_attenuation_db(6.0, 100, 0.0, 0.0, 6.0) == 6.0
        # ... beyond it the old rule takes the rest (no clipping).
        assert dsp.preamp_attenuation_db(12.0, 100, 0.0, 4.0, 6.0) == 8.0
        assert dsp.preamp_attenuation_db(12.0, 100, 0.0, 0.0, 6.0) == 12.0
        # 0 = exactly the old behaviour; garbage = 0, clamped to 0..12.
        for peak, vol in ((5.0, 100), (9.0, 80), (0.0, 50)):
            assert dsp.preamp_attenuation_db(peak, vol, 0.0, 4.0, 0.0) == \
                dsp.preamp_attenuation_db(peak, vol, 0.0, 4.0)
        for bad in ("6", True, None, float("nan"), -3):
            assert dsp.valid_eq_reserve(bad) == 0.0, bad
        assert dsp.valid_eq_reserve(40) == dsp.EQ_RESERVE_MAX_DB
        assert dsp.preamp_gain(dsp.preamp_attenuation_db(32.0, 100, 6, 0.0, 12.0), 6) > 0.0

    def test_default_is_off(self, monkeypatch):
        # Built-in profiles: no reserve, the flat JVC reference is 0 dB.
        c, r0 = self._render(monkeypatch, _jvc_cfg(), 100, [0] * 10)
        assert c.dsp_status["reserve_db"] == 0.0
        assert r0[1000.0] == pytest.approx(0.0, abs=0.1)

    def test_reserve_moves_the_level_not_the_tilt(self, monkeypatch):
        # The review's point, kept as a test: the preamp acts on the whole
        # band, so what a boost does to bass-vs-mids is the same with and
        # without the reserve, at every JVC volume. Only the level moves.
        boost = [0, 12, 12, 0, 0, 0, 0, 0, 0, 0]
        for vol in (55, 80, 100):
            tilts, mids = [], []
            for cfg in (_jvc_cfg(), _reserve_cfg()):
                _, r = self._render(monkeypatch, cfg, vol, boost)
                tilts.append(r[62.0] - r[1000.0])
                mids.append(r[1000.0])
            assert tilts[0] == pytest.approx(tilts[1], abs=0.05), vol
            assert tilts[0] > 10.0, vol
            # ... only the level moves, and only where the volume-aware
            # rule did not already take more than the reserve (low in the
            # JVC range; at 80-100 % a +12 boost costs the same either way).
            if vol == 55:
                assert mids[1] < mids[0] - 0.5, mids
            else:
                assert mids[1] == pytest.approx(mids[0], abs=0.05), (vol, mids)

    def test_jvc_boost_is_a_real_boost_at_full_volume(self, monkeypatch):
        flat = [0] * 10
        boost = [0, 6, 0, 0, 0, 0, 0, 0, 0, 0]
        for limiter in (False, True):
            c, r0 = self._render(monkeypatch, _reserve_cfg(), 100, flat, limiter)
            _, r1 = self._render(monkeypatch, _reserve_cfg(), 100, boost, limiter)
            # The bass really gets ~6 dB louder, 1 kHz does not move: the
            # EQ is heard as a CHANGE, not as "everything else quieter".
            assert r1[62.0] - r0[62.0] == pytest.approx(6.0, abs=0.6), limiter
            assert r1[1000.0] - r0[1000.0] == pytest.approx(0.0, abs=0.1), limiter
            assert r0[1000.0] == pytest.approx(-6.0, abs=0.1)     # the reserve
            assert c.dsp_status["reserve_db"] == 6.0

    def test_jvc_cut_is_never_compensated_upward(self, monkeypatch):
        _, r0 = self._render(monkeypatch, _reserve_cfg(), 100, [0] * 10)
        _, r1 = self._render(monkeypatch, _reserve_cfg(), 100, [0, 0, 0, 0, 0, 0, 0, -10, 0, 0])
        # Far from the cut nothing moves (the preamp stays at the reserve).
        assert r1[250.0] == pytest.approx(r0[250.0], abs=0.1)
        assert r1[4000.0] - r0[4000.0] == pytest.approx(-10.0, abs=0.6)

    def test_jvc_never_clips(self, monkeypatch):
        # Beyond reserve + drive the preamp still pays: the peak at the
        # limiter input stays within its drive, without it within 0 dBFS.
        big = [0, 12, 12, 0, 0, 0, 0, 0, 0, 0]
        for cfg in (_jvc_cfg(), _reserve_cfg()):
            for limiter, allowed in ((False, 0.0), (True, dsp.LIMITER_DRIVE_DB)):
                _, r = self._render(monkeypatch, cfg, 100, big, limiter)
                assert max(r.values()) <= allowed + 0.05, (limiter, r)

    def test_tda_keeps_the_old_preamp(self, monkeypatch):
        # TDA (BCM = the last volume stage): no reserve, exactly as before.
        tda = Cfg(dict(TDA_FLAT, **{"audio.output_mode": "tda", "audio.hpf_front_hz": 0,
                                    "audio.hpf_rear_hz": 0}))
        c, r0 = self._render(monkeypatch, tda, 100, [0] * 10)
        assert r0[1000.0] == pytest.approx(0.0, abs=0.1)
        assert c.dsp_status["reserve_db"] == 0.0 and c.dsp_status["attenuation_db"] == 0.0

    def test_reserve_needs_the_dsp_stages(self, monkeypatch):
        c, _ = _controller(monkeypatch, _reserve_cfg(**{"audio.dsp_enabled": False}))
        assert c._eq_reserve_db() == 0.0
        c2, _ = _controller(monkeypatch, _reserve_cfg(3))
        assert c2._eq_reserve_db() == 3.0

    def test_live_eq_change_keeps_the_preamp(self, monkeypatch):
        # A slider move in the JVC mode at 100 %: the live update sends the
        # band gain and the SAME preamp as for flat (-6 dB = 0.501).
        # With the limiter (drive 4) the old rule sent -2 dB for the boost
        # and 0 dB for flat: the level of everything moved with the curve.
        c, calls, restarts, _, _ = _live(monkeypatch, _reserve_cfg(**{"audio.limiter": "auto"}),
                                         matrix=False)
        c._find_limiter = lambda: PLUGIN
        c._eq_running_channels = 2
        c._eq_running_limiter = True
        c._user_volume = 100
        calls.clear()
        assert c.set_custom_gains([0] * 10) is True
        assert c.set_custom_gains([0, 6, 0, 0, 0, 0, 0, 0, 0, 0]) is True
        pods = [a[4] for a in calls if a[0] == "pw-cli"]
        assert len(pods) == 2 and not restarts
        assert re.search(r'"eqL_2:Gain" 6\.000000', pods[1])
        for pod in pods:
            assert re.search(r'"pre_l:Gain 1" 0\.501187', pod), pod


# ── routing: does the music go through the EQ? ──────────────────────────────

def _node(oid, name, cls, **props):
    return {"id": oid, "type": "PipeWire:Interface:Node",
            "info": {"props": dict({"node.name": name, "media.class": cls}, **props)}}


def _link(oid, out_id, in_id):
    return {"id": oid, "type": "PipeWire:Interface:Link",
            "info": {"output-node-id": out_id, "input-node-id": in_id}}


def _default_meta(name):
    return {"id": 30, "type": "PipeWire:Interface:Metadata",
            "props": {"metadata.name": "default"},
            "metadata": [{"subject": 0, "key": "default.audio.sink", "type": "Spa:String:JSON",
                          "value": {"name": name}}]}


HW = "alsa_output.usb-Card-00.analog-surround-40"


class TestRouting:
    def _graph(self, default=pc.EQ_SINK_NAME, extra=()):
        # The EQ output stream has the LOWER id (ids are recycled): a
        # substring match would find it first.
        return [_default_meta(default),
                _node(40, "bcm_eq_sink_output", "Stream/Output/Audio"),
                _node(41, pc.EQ_SINK_NAME, "Audio/Sink"),
                _node(50, HW, "Audio/Sink"),
                _link(60, 40, 50)] + list(extra)

    def test_sink_node_id_is_exact(self):
        g = self._graph()
        assert pc.sink_node_id(g, pc.EQ_SINK_NAME) == "41"
        assert pc.sink_node_id(g, "bcm_eq") is None
        assert pc.sink_node_id(g, "bcm_eq_sink_output") is None      # a stream, not a sink
        assert pc.default_sink_name(g) == pc.EQ_SINK_NAME
        assert pc.default_sink_name(self._graph(default=HW)) == HW
        assert pc.default_sink_name([]) is None
        meta = _default_meta("x")
        meta["metadata"][0]["value"] = '{"name": "json-text"}'
        assert pc.default_sink_name([meta]) == "json-text"

    def test_set_default_uses_the_sink_not_the_output_stream(self, monkeypatch):
        calls = []
        dump = json.dumps(self._graph())

        def run(argv, timeout):
            calls.append(list(argv))
            return (0, dump, "") if argv == ["pw-dump"] else (0, "", "")

        c, _ = quad_tests._ctrl(monkeypatch, Cfg({"audio.channels": 2}), runner=run)
        assert c._set_default_sink_by_name(pc.EQ_SINK_NAME) is True
        assert ["wpctl", "set-default", "41"] in calls
        assert ["wpctl", "set-default", "40"] not in calls

    def test_wpctl_fallback_matches_the_whole_name(self, monkeypatch):
        # pw-dump unavailable: `wpctl status --name` with the output stream
        # listed first (the old substring match picked id 40 and wpctl
        # refused it — the EQ child was then torn down: no EQ at all).
        status = ("Audio\n ├─ Filters:\n │    - filter-chain-1-2\n"
                  " │      40. bcm_eq_sink_output   [Stream/Output/Audio]\n"
                  " │  *   41. bcm_eq_sink          [Audio/Sink]\n")
        calls = []

        def run(argv, timeout):
            calls.append(list(argv))
            if argv == ["pw-dump"]:
                return (1, "", "no")
            if argv == ["wpctl", "status", "--name"]:
                return (0, status, "")
            return (0, "", "")

        c, _ = quad_tests._ctrl(monkeypatch, Cfg({"audio.channels": 2}), runner=run)
        assert c._set_default_sink_by_name(pc.EQ_SINK_NAME) is True
        assert ["wpctl", "set-default", "41"] in calls
        assert not any(a[:2] == ["wpctl", "set-default"] and a[2] == "40" for a in calls)
        assert c._set_default_sink_by_name("bcm_eq") is False

    def test_bypass_streams(self):
        extra = [
            _node(70, "bluez_input.AA_BB.2", "Stream/Output/Audio"), _link(71, 70, 50),
            _node(72, "autoapp", "Stream/Output/Audio"), _link(73, 72, 41),       # via the EQ
            _node(74, "bcm_voice", "Stream/Output/Audio"), _link(75, 74, 50),     # the voice
            _node(76, "bluez_output.AA_BB.0", "Stream/Output/Audio",
                  **{"api.bluez5.profile": "headset-audio-gateway"}), _link(77, 76, 50),
            _node(78, "call", "Stream/Output/Audio", **{"media.role": "Phone"}), _link(79, 78, 50),
            _node(80, "x y<b>", "Stream/Output/Audio",
                  **{"application.name": "Qt <app>"}), _link(81, 80, 50),
        ]
        g = self._graph(extra=extra)
        assert pc.eq_bypass_streams(g, [HW]) == ["Qt app", "bluez_input.AA_BB.2"]
        assert pc.eq_bypass_streams(g, []) == []
        assert pc.eq_bypass_streams(g, ["bcm_aec_ref"]) == []

    def test_check_routing(self, monkeypatch, caplog):
        state = {"dump": self._graph(default=HW, extra=[
            _node(70, "autoapp", "Stream/Output/Audio"), _link(71, 70, 50)])}
        calls = []

        def run(argv, timeout):
            calls.append(list(argv))
            return (0, json.dumps(state["dump"]), "") if argv == ["pw-dump"] else (0, "", "")

        c, _ = quad_tests._ctrl(monkeypatch, Cfg({"audio.channels": 2}), runner=run)
        c._hw_sink = HW
        c._eq_proc = AliveProc()
        with caplog.at_level(logging.WARNING, logger=pc.log.name):
            c._check_routing()
        # The default is put back on the EQ sink, the bypass is reported.
        assert ["wpctl", "set-default", "41"] in calls
        assert c.dsp_status["eq_bypass"] == ["autoapp"]
        assert sum("EQ bypassed" in r.getMessage() for r in caplog.records) == 1
        with caplog.at_level(logging.WARNING, logger=pc.log.name):
            c._check_routing()                  # the same set: one warning only
        assert sum("EQ bypassed" in r.getMessage() for r in caplog.records) == 1
        state["dump"] = self._graph()
        calls.clear()
        c._check_routing()
        assert c.dsp_status["eq_bypass"] == [] and not any(a[0] == "wpctl" for a in calls)
        # No EQ child: nothing to check, nothing reported.
        c._eq_bypass = ["x"]
        c._eq_proc = None
        c._check_routing()
        assert c._eq_bypass == []

    # The phone's A2DP input is a device node (Audio/Source), not a stream:
    # the review's case — linked to the card (and maybe to the EQ sink too,
    # the dry copy then masks the EQ).
    BT = "bluez_input.00_00_00_00_00_00.2"

    def _bt(self, *targets, profile="a2dp-source", name=None):
        out = [_node(90, name or self.BT, "Audio/Source", **{"api.bluez5.profile": profile})]
        for i, t in enumerate(targets):
            out += [_link(91 + 2 * i, 90, t), _link(92 + 2 * i, 90, t)]   # FL + FR
        return out

    def test_bypass_reports_the_bt_source(self):
        # Card only, and card + EQ sink: both bypass (the dry copy).
        for targets in ((50,), (50, 41)):
            g = self._graph(extra=self._bt(*targets))
            assert pc.eq_bypass_streams(g, [HW]) == [self.BT], targets
        # Only into the EQ sink: fine.
        assert pc.eq_bypass_streams(self._graph(extra=self._bt(41)), [HW]) == []
        # SCO (call audio) and a non-bluez source (a mic) never count.
        assert pc.eq_bypass_streams(self._graph(extra=self._bt(
            50, profile="headset-audio-gateway")), [HW]) == []
        assert pc.eq_bypass_streams(self._graph(extra=[
            _node(90, "alsa_input.usb-Mic", "Audio/Source"), _link(91, 90, 50)]), [HW]) == []
        links = pc.bt_direct_links(self._graph(extra=self._bt(50, 41)), [HW])
        assert links == [{"link_id": "91", "source": self.BT, "via_eq": True},
                         {"link_id": "92", "source": self.BT, "via_eq": True}]
        assert [x["via_eq"] for x in pc.bt_direct_links(
            self._graph(extra=self._bt(50)), [HW])] == [False, False]

    def _routing_ctrl(self, monkeypatch, state):
        calls = []

        def run(argv, timeout):
            calls.append(list(argv))
            if argv == ["pw-dump"]:
                return 0, json.dumps(state["dump"]), ""
            if argv[:2] == ["pw-link", "-d"]:
                state["dump"] = [o for o in state["dump"] if str(o.get("id")) != argv[2]]
            return 0, "", ""

        c, _ = quad_tests._ctrl(monkeypatch, Cfg({"audio.channels": 2}), runner=run)
        c._hw_sink = HW
        c._eq_proc = AliveProc()
        made = []
        c._routing_timer_factory = lambda d, fn: made.append(fn.__name__) or mock.Mock()
        return c, calls, made

    def test_check_routing_removes_the_dry_bt_copy(self, monkeypatch, caplog):
        state = {"dump": self._graph(extra=self._bt(50, 41))}
        c, calls, made = self._routing_ctrl(monkeypatch, state)
        with caplog.at_level(logging.WARNING, logger=pc.log.name):
            c._check_routing()
        # Both direct port links removed by id; the EQ links untouched.
        assert [a for a in calls if a[:2] == ["pw-link", "-d"]] == \
            [["pw-link", "-d", "91"], ["pw-link", "-d", "92"]]
        assert c.dsp_status["eq_bypass"] == []           # judged after the fix
        assert any("EQ bypass removed" in r.getMessage() for r in caplog.records)
        assert not made                                  # nothing re-linked: no follow-up

    def test_check_routing_links_into_the_eq_before_unlinking(self, monkeypatch):
        # Only the direct link: removing it first would silence the phone.
        state = {"dump": self._graph(extra=self._bt(50))}
        c, calls, made = self._routing_ctrl(monkeypatch, state)
        c._check_routing()
        assert not any(a[:2] == ["pw-link", "-d"] for a in calls)
        assert ["pw-link", f"{self.BT}:output_FL", f"{pc.EQ_SINK_NAME}:playback_FL"] in calls
        assert c.dsp_status["eq_bypass"] == [self.BT]
        assert made == ["_recheck_routing"]              # one follow-up
        # The follow-up: the EQ link exists now -> the dry link goes.
        state["dump"] = self._graph(extra=self._bt(50, 41))
        calls.clear()
        c._recheck_routing()
        assert [a for a in calls if a[:2] == ["pw-link", "-d"]] == \
            [["pw-link", "-d", "91"], ["pw-link", "-d", "92"]]
        assert c.dsp_status["eq_bypass"] == []
        # A follow-up whose EQ link still failed only reports: no new
        # link, no further check (no loop).
        state["dump"] = self._graph(extra=self._bt(50))
        calls.clear()
        made.clear()
        c._recheck_routing()
        assert not any(a[0] == "pw-link" for a in calls) and not made
        assert c.dsp_status["eq_bypass"] == [self.BT]

    def test_check_routing_leaves_sco_and_streams_alone(self, monkeypatch):
        state = {"dump": self._graph(extra=self._bt(50, 41, profile="headset-audio-gateway") + [
            _node(70, "autoapp", "Stream/Output/Audio"), _link(71, 70, 50)])}
        c, calls, made = self._routing_ctrl(monkeypatch, state)
        c._check_routing()
        assert not any(a[0] == "pw-link" for a in calls) and not made
        assert c.dsp_status["eq_bypass"] == ["autoapp"]

    def test_route_schedules_the_check(self, monkeypatch, tmp_path):
        c, _ = _start(monkeypatch, tmp_path, _jvc_cfg())
        scheduled = threading.Event()
        monkeypatch.setattr(c, "_schedule_routing_check",
                            lambda delay=None: scheduled.set())
        c._apply_eq_dsp([0] * 10)
        assert scheduled.wait(5)
        c._stopping = True
        # A2DP starting / AA connecting check too (their streams appear then).
        c2, _ = _controller(monkeypatch, _jvc_cfg())
        made = []
        c2._routing_timer_factory = lambda d, fn: made.append((d, fn.__name__)) or \
            mock.Mock()
        c2._on_bt_media_playing("bt.media_playing", True, 0.0)
        c2._on_openauto_status("multimedia.openauto_status", "connected", 0.0)
        c2._on_bt_media_playing("bt.media_playing", False, 0.0)
        assert made == [(pc.ROUTING_CHECK_DELAY_S, "_check_routing")] * 2


# ── web API ─────────────────────────────────────────────────────────────────

class TestOutputModeApi:
    env = quad_tests.TestAudioApi.env

    def test_get_eq_has_the_output_mode(self, env):
        body = env.client.get("/api/audio/eq").get_json()
        assert body["output_mode"] == {"mode": "tda", "modes": ["jvc_aux", "tda"],
                                       "fader": True, "dta": True, "channels": 4,
                                       "volume_cap": 25}

    def test_post_switches(self, env):
        res = env.client.post("/api/audio/output_mode", json={"mode": "jvc_aux"})
        assert res.status_code == 200
        body = res.get_json()
        assert body == {"ok": True, "mode": "jvc_aux", "changed": True, "volume": 30,
                        "persisted": True}
        assert env.pw.output_mode == "jvc_aux"
        got = env.client.get("/api/audio/eq").get_json()["output_mode"]
        assert got["mode"] == "jvc_aux" and got["fader"] is False and got["channels"] == 2
        assert got["volume_cap"] == 55
        # Back to TDA from 30 %: capped at TDA's 25 %.
        body = env.client.post("/api/audio/output_mode", json={"mode": "tda"}).get_json()
        assert body["mode"] == "tda" and body["volume"] == 25 and env.vol.volume == 25
        again = env.client.post("/api/audio/output_mode", json={"mode": "tda"}).get_json()
        assert again["ok"] is True and again["changed"] is False

    def test_get_eq_reports_the_configured_layout(self, env, monkeypatch):
        # A legacy stereo config (the bench one: channels 2, no output_mode)
        # is not "4 kanały": the controller's configured layout is reported.
        monkeypatch.setattr(env.pw, "_channels_cfg", 2)
        body = env.client.get("/api/audio/eq").get_json()
        assert body["output_mode"]["mode"] == "tda"
        assert body["output_mode"]["channels"] == body["channels"]["configured"] == 2

    def test_volume_cap_is_the_users_start_volume(self, env):
        # The active mode's tweak sits in the flat key, not in the store.
        env.pw._config.data["audio.startup_volume"] = 30
        assert env.client.get("/api/audio/eq").get_json()["output_mode"]["volume_cap"] == 30

    @pytest.mark.parametrize("bad", [{"mode": "evil"}, {}, {"mode": 1}, {"mode": "TDA"}])
    def test_post_rejects_garbage(self, env, bad):
        res = env.client.post("/api/audio/output_mode", json=bad)
        assert res.status_code == 400 and res.get_json()["fields"] == ["mode"]
        assert env.pw.output_mode == "tda"

    def test_post_too_large(self, env):
        res = env.client.post("/api/audio/output_mode", data="x" * 5000,
                              content_type="application/json")
        assert res.status_code == 413

    def test_post_without_audio(self):
        from src.dashboard.web_viewer import WebViewer
        from src.core.config import BCMConfig
        viewer = WebViewer(host="127.0.0.1", port=5097, event_bus=EventBus(),
                           config=BCMConfig(platform_override="x86"))
        client = viewer._build_app().test_client()
        res = client.post("/api/audio/output_mode", json={"mode": "tda"})
        assert res.status_code == 503

    def test_dsp_limiter(self, env):
        body = env.client.get("/api/audio/dsp").get_json()
        assert body["limiter"] in ("auto", "off")
        assert body["choices"]["limiter"] == ["auto", "off"]
        assert set(body["status"]["limiter"]) >= {"mode", "available", "active", "reason"}
        res = env.client.post("/api/audio/dsp", json={"limiter": "on"})
        assert res.status_code == 400 and res.get_json()["fields"] == ["limiter"]
        res = env.client.post("/api/audio/dsp", json={"limiter": "auto"})
        assert res.status_code == 200 and env.pw.dsp_settings["limiter"] == "auto"

    def test_payload_whitelist(self):
        from src.dashboard import web_viewer as wv
        assert wv._audio_channels_summary({"active": 2, "output_mode": "jvc_aux"})[
            "output_mode"] == "jvc_aux"
        for bad in ("<b>", None, 4):
            assert wv._audio_channels_summary({"active": 4, "output_mode": bad})[
                "output_mode"] == "tda"
        assert wv._audio_channels_summary({"active": 4})["output_mode"] == "tda"


def test_base_config_mode_and_limiter():
    audio = yaml.safe_load(BASE.read_text())["audio"]
    assert audio["output_mode"] == "jvc_aux" and audio["limiter"] == "auto"
    cfg = Cfg({f"audio.{k}": v for k, v in audio.items() if k != "output_profiles"})
    for mode, row in audio["output_profiles"].items():
        cfg.data[f"audio.output_profiles.{mode}"] = row
        assert ast.valid_output_mode(mode) == mode
        # Every value in the base is valid (nothing repaired away).
        assert ast.output_profile(cfg, mode) == {k: row[k] for k in ast.OUTPUT_PROFILES[mode]}, mode
    # The flat keys are the TDA values (pre-mode installs keep working).
    assert {k: audio[k] for k in ast.MODE_KEYS} == {
        k: ast.OUTPUT_PROFILES["tda"][k] for k in ast.MODE_KEYS}



# ── EQ reserve from the Audio screen (owner: "dodaj to jako suwak") ─────────

class TestEqReserveSetting:
    """Audio → Głośność → "Zapas na korektor": set_eq_reserve() changes the
    active mode's reserve live (preamp only) and persists it as the
    per-mode profile override; the web API validates the same way."""

    def test_valid_value_applies_and_persists(self, monkeypatch):
        c, calls = _controller(monkeypatch, _jvc_cfg())
        saver = mock.Mock()
        c._saver = saver
        events = []
        c._event_bus.subscribe("audio.dsp", lambda *a, **k: events.append(a))
        assert c.eq_reserve_db == 0.0
        assert c.set_eq_reserve(6) is True
        assert c.eq_reserve_db == 6.0 and c.output_profile["eq_headroom_db"] == 6.0
        saver.update.assert_called_once_with("output_profiles.jvc_aux.eq_headroom_db", 6.0)
        assert events, "the Audio screen hears about it"
        # The same value again: nothing saved twice.
        assert c.set_eq_reserve(6.0) is True
        assert saver.update.call_count == 1

    @pytest.mark.parametrize("bad", [True, "6", None, float("nan"), float("inf"), -1, 13, 2.5, [6]])
    def test_invalid_value_changes_nothing(self, monkeypatch, bad):
        c, _ = _controller(monkeypatch, _reserve_cfg(3))
        c._saver = mock.Mock()
        assert c.set_eq_reserve(bad) is False
        assert c.eq_reserve_db == 3.0
        c._saver.update.assert_not_called()

    def test_key_is_persisted(self):
        assert "output_profiles.jvc_aux.eq_headroom_db" in ast.PERSISTED_KEYS
        assert "output_profiles.tda.eq_headroom_db" in ast.PERSISTED_KEYS
        assert ast.eq_reserve_key("tda") == "output_profiles.tda.eq_headroom_db"
        assert ast.eq_reserve_key("bogus") == f"output_profiles.{ast.LEGACY_MODE}.eq_headroom_db"

    def test_saved_override_is_read_back_and_only_the_diff_reaches_local_yaml(self, tmp_path):
        local = tmp_path / "local.yaml"
        cfg = _bcm(local)
        cfg.set("audio.output_profiles.jvc_aux.eq_headroom_db", 6.0)
        assert ast.output_profile(cfg, "jvc_aux")["eq_headroom_db"] == 6.0
        # The rest of the base profile is untouched in memory ...
        assert ast.output_profile(cfg, "jvc_aux")["volume_ref_offset_db"] == -12.0
        assert cfg.save() is True
        # ... and on disk only the changed value is in the overlay.
        saved = yaml.safe_load(local.read_text())
        assert saved["audio"]["output_profiles"] == {"jvc_aux": {"eq_headroom_db": 6.0}}
        assert ast.output_profile(_bcm(local), "jvc_aux")["eq_headroom_db"] == 6.0
