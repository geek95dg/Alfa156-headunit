"""Rear of the quad graph: mirror vs ambience matrix + rear delay.

audio_state.rear_matrix_params (the maths), the matrix topology in
pipewire_ctrl._build_filter_chain_conf, the PipeWire version guard, the
live ``pw-cli set-param`` updates, the matrix -> mirror -> stereo fallback,
persistence, the /api/audio/eq fields and the knob targets. Nothing here
runs PipeWire: every command goes through a fake ``_run_cmd``.
"""

import re
import threading
from pathlib import Path

import pytest
import yaml

from src.audio import audio_state as ast
from src.audio import pipewire_ctrl as pc
from src.audio.audio_state import AudioStateSaver, rear_matrix_params
from src.audio.pipewire_ctrl import (
    EQ_PRESETS, PipeWireController, _build_filter_chain_conf, parse_pipewire_version,
)
from src.core.event_bus import EventBus
from src.input.knob_focus import TARGETS, valid_target
from tests import test_audio_quad as quad_tests
from tests.test_audio_quad import (  # noqa: F401  (_restore_presets: autouse fixture)
    AliveProc, Cfg, FakeTimers, _ctrl, _eq_node_dump, _restore_presets,
)

REPO = Path(__file__).resolve().parent.parent

PW_142 = "pipewire\nCompiled with libpipewire 1.4.2\nLinked with libpipewire 1.4.2\n"
PW_0365 = "pipewire\nCompiled with libpipewire 0.3.65\nLinked with libpipewire 0.3.65\n"


def _runner(version_out=PW_142, version_rc=0, pw_cli_rc=0, calls=None):
    calls = [] if calls is None else calls

    def run(argv, timeout):
        calls.append(list(argv))
        if argv == ["pipewire", "--version"]:
            return (version_rc, version_out, "")
        if argv == ["pw-dump"]:
            return (0, _eq_node_dump(), "")
        if argv[0] == "pw-cli":
            return (pw_cli_rc, "", "" if pw_cli_rc == 0 else "error")
        return (0, "", "")
    return run, calls


AMBIENCE_60 = rear_matrix_params("ambience", 60, 10)


# ── maths ──────────────────────────────────────────────────────────────────

class TestRearMatrixParams:
    def test_mirror_is_identity(self):
        assert rear_matrix_params("mirror", 80, 25) == {
            "own": 1.0, "cross": 0.0, "shelf_db": 0.0, "delay_s": 0.0}

    def test_ambience_zero_is_identity(self):
        assert rear_matrix_params("ambience", 0, 0) == {
            "own": 1.0, "cross": 0.0, "shelf_db": 0.0, "delay_s": 0.0}

    def test_ambience_defaults(self):
        p = rear_matrix_params("ambience", 60, 10)
        assert p["own"] == pytest.approx(1 / 1.6)
        assert p["cross"] == pytest.approx(0.6 / 1.6)
        assert p["shelf_db"] == pytest.approx(-3.6)
        assert p["delay_s"] == pytest.approx(0.010)

    @pytest.mark.parametrize("width", [0, 10, 33, 60, 100])
    def test_compensation_never_exceeds_input(self, width):
        p = rear_matrix_params("ambience", width, 0)
        # |own*L - cross*R| <= (own + cross) * max(|L|, |R|) and own+cross == 1.
        assert p["own"] + p["cross"] == pytest.approx(1.0)
        for left, right in ((1.0, -1.0), (1.0, 1.0), (1.0, 0.0), (-0.3, 0.9)):
            rear = p["own"] * left - p["cross"] * right
            assert abs(rear) <= max(abs(left), abs(right)) + 1e-9

    def test_centre_cancels_with_width(self):
        # Mono content (L == R) in the rear: (1 - w) / (1 + w).
        for width, expected in ((0, 1.0), (60, 0.25), (100, 0.0)):
            p = rear_matrix_params("ambience", width, 0)
            assert p["own"] - p["cross"] == pytest.approx(expected)

    def test_clamping_and_garbage(self):
        hi = rear_matrix_params("ambience", 500, 99)
        assert hi["cross"] == pytest.approx(0.5) and hi["delay_s"] == pytest.approx(0.030)
        lo = rear_matrix_params("ambience", -5, -1)
        assert lo["cross"] == 0.0 and lo["delay_s"] == 0.0
        junk = rear_matrix_params("ambience", "wide", float("nan"))
        assert junk == rear_matrix_params("ambience", ast.DEFAULT_REAR_WIDTH,
                                          ast.DEFAULT_REAR_DELAY_MS)
        for mode in (None, "AMBIENCE", "surround", 1, True):
            assert rear_matrix_params(mode, 60, 10)["cross"] == 0.0

    def test_valid_rear_mode(self):
        assert ast.valid_rear_mode("ambience") == "ambience"
        assert ast.valid_rear_mode("x") == "mirror"
        assert ast.valid_rear_mode(["mirror"], None) is None


class TestVersionParsing:
    @pytest.mark.parametrize("text,expected", [
        (PW_142, (1, 4, 2)),
        (PW_0365, (0, 3, 65)),
        ("pipewire\nCompiled with libpipewire 1.0.5\nLinked with libpipewire 1.2.7\n", (1, 2, 7)),
        ("pipewire\nCompiled with libpipewire 0.3.48\n", (0, 3, 48)),
        ("", None), ("garbage", None), (None, None), (b"1.4.2", None),
    ])
    def test_parse(self, text, expected):
        assert parse_pipewire_version(text) == expected


# ── conf rendering ─────────────────────────────────────────────────────────

def _links(conf):
    return re.findall(r'\{ output = "([^"]+)" input = "([^"]+)" \}', conf)


class TestRearConf:
    def test_mirror_quad_unchanged(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4)
        assert "label = invert" not in conf and "label = delay" not in conf
        assert ("eqL_10:Out", "g_rl:In 1") in _links(conf)
        assert ("eqR_10:Out", "g_rr:In 1") in _links(conf)
        assert "rear mirror" in conf.splitlines()[0]

    def test_matrix_topology(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4, rear=AMBIENCE_60)
        links = _links(conf)
        assert conf.count("label = invert") == 2
        assert conf.count("label = delay") == 2
        assert conf.count("label = mixer") == 6          # 4 gains + 2 matrix
        assert conf.count("label = bq_") == 22           # 20 EQ + 2 rear shelves
        # Rear left = L (In 1) and inverted R (In 2), then shelf, delay, fader.
        for chain in (("eqL_10:Out", "mx_rl:In 1"), ("eqR_10:Out", "inv_r:In"),
                      ("inv_r:Out", "mx_rl:In 2"), ("mx_rl:Out", "hc_rl:In"),
                      ("hc_rl:Out", "dl_rl:In"), ("dl_rl:Out", "g_rl:In 1"),
                      ("eqR_10:Out", "mx_rr:In 1"), ("eqL_10:Out", "inv_l:In"),
                      ("inv_l:Out", "mx_rr:In 2"), ("dl_rr:Out", "g_rr:In 1"),
                      ("eqL_10:Out", "g_fl:In 1"), ("eqR_10:Out", "g_fr:In 1")):
            assert chain in links, chain
        # The front is untouched and the rear gains are NOT fed by the EQ directly.
        assert ("eqL_10:Out", "g_rl:In 1") not in links
        assert 'outputs = [ "g_fl:Out" "g_fr:Out" "g_rl:Out" "g_rr:Out" ]' in conf
        # Every input port has exactly one link (no implicit sum).
        inputs = [i for _, i in links]
        assert len(inputs) == len(set(inputs))
        assert "rear matrix" in conf.splitlines()[0]

    def test_matrix_values_and_control_names(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4, rear=AMBIENCE_60)
        assert re.search(r'name = mx_rl label = mixer control = \{ "Gain 1" = 0\.625000 '
                         r'"Gain 2" = 0\.375000 \}', conf)
        assert re.search(r'name = hc_rr label = bq_highshelf control = \{ "Freq" = 7000\.0 '
                         r'"Q" = 0\.7 "Gain" = -3\.600000 \}', conf)
        assert re.search(r'name = dl_rl label = delay config = \{ "max-delay" = 0\.05 \} '
                         r'control = \{ "Delay \(s\)" = 0\.010000 \}', conf)

    def test_neutral_matrix_is_mirror(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4,
                                        rear=rear_matrix_params("mirror", 60, 10))
        assert '"Gain 1" = 1.000000 "Gain 2" = 0.000000' in conf
        assert '"Delay (s)" = 0.000000' in conf

    def test_stereo_ignores_rear(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=2, rear=AMBIENCE_60)
        for name in ("inv_l", "mx_rl", "dl_rl", "hc_rl", "g_rl"):
            assert name not in conf

    def test_garbage_rear_values_clamped(self):
        conf = _build_filter_chain_conf([0] * 10, None, channels=4, rear={
            "own": float("nan"), "cross": 7.0, "shelf_db": 12.0, "delay_s": 5.0})
        assert "nan" not in conf.lower()
        assert '"Gain 1" = 1.000000 "Gain 2" = 1.000000' in conf
        assert '"Gain" = 0.000000' in conf                 # the shelf never boosts
        assert '"Delay (s)" = 0.030000' in conf            # 30 ms cap

    def test_control_names_match_pipewire_builtins(self):
        """The names sent live must be ports of the builtin plugins."""
        assert pc.DELAY_CONTROL == "Delay (s)"
        for name in ("mx_rl:Gain 1", "mx_rr:Gain 2", "hc_rl:Gain", "dl_rr:Delay (s)",
                     "g_rl:Gain 1", "eqL_3:Gain"):
            assert pc._PARAM_NAME_RE.match(name), name
        for bad in ("mx_rl:Gain 3", "inv_l:In", "dl_rl:Delay", "dl_fl:Delay (s)",
                    "hc_rl:Freq", 'dl_rl:Delay (s)" 1 "x'):
            assert not pc._PARAM_NAME_RE.match(bad), bad


# ── version guard / start-up ───────────────────────────────────────────────

class TestVersionGuard:
    def _start(self, monkeypatch, tmp_path, version_out, version_rc=0, cfg=None):
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        run, calls = _runner(version_out, version_rc)
        c, _ = _ctrl(monkeypatch, cfg, runner=run)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        started = []
        monkeypatch.setattr(pc.subprocess, "Popen",
                            lambda argv, **kw: started.append(
                                open(str(tmp_path / "eq.conf")).read()) or AliveProc())
        # The routing thread finds the sink at once and returns.
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: True)
        monkeypatch.setattr(c, "_settle_levels", lambda: None)
        c._apply_eq_dsp([0] * 10)
        return c, calls, started

    def test_new_pipewire_builds_matrix(self, monkeypatch, tmp_path):
        c, calls, started = self._start(monkeypatch, tmp_path, PW_142)
        assert "label = invert" in started[0] and c._eq_running_matrix is True
        info = c.channels_info
        assert info["rear_matrix"] is True and info["rear_reason"] == ""

    def test_old_pipewire_builds_mirror(self, monkeypatch, tmp_path):
        c, calls, started = self._start(monkeypatch, tmp_path, PW_0365)
        assert "label = invert" not in started[0] and "g_rl" in started[0]
        assert c._eq_running_matrix is False
        info = c.channels_info
        assert info["rear_matrix"] is False and info["rear_reason"] == "pipewire_old"

    def test_unknown_version_builds_mirror(self, monkeypatch, tmp_path):
        c, calls, started = self._start(monkeypatch, tmp_path, "", version_rc=-1)
        assert "label = invert" not in started[0]
        assert c.channels_info["rear_reason"] == "pipewire_unknown"

    def test_version_probed_once(self, monkeypatch, tmp_path):
        c, calls, _ = self._start(monkeypatch, tmp_path, PW_142)
        c._apply_eq_dsp([0] * 10)
        c._update_dsp()
        assert calls.count(["pipewire", "--version"]) == 1

    def test_stereo_never_probes(self, monkeypatch, tmp_path):
        c, calls, started = self._start(monkeypatch, tmp_path, PW_142,
                                        cfg=Cfg({"audio.channels": 2}))
        assert ["pipewire", "--version"] not in calls
        assert "inv_l" not in started[0]

    def test_api_info_does_not_probe(self, monkeypatch):
        run, calls = _runner(PW_142)
        c, _ = _ctrl(monkeypatch, runner=run)
        c.channels_info
        assert ["pipewire", "--version"] not in calls

    def test_unprobed_is_pending_not_unavailable(self, monkeypatch):
        # Screen opened before the first quad child (start race / child
        # down): "not known yet", never "ambience unavailable".
        run, _ = _runner(PW_142)
        c, _ = _ctrl(monkeypatch, runner=run)
        info = c.channels_info
        assert info["active"] == 4
        assert info["rear_matrix"] is None and info["rear_reason"] == "pending"

    def test_unprobed_stereo_is_not_pending(self, monkeypatch):
        run, _ = _runner(PW_142)
        c, _ = _ctrl(monkeypatch, Cfg({"audio.channels": 2}), runner=run)
        info = c.channels_info
        assert info["rear_matrix"] is False and info["rear_reason"] == ""

    def test_start_publishes_channels(self, monkeypatch, tmp_path):
        c, _, _ = self._start(monkeypatch, tmp_path, PW_142)
        got = c._event_bus.get_last("audio.channels")[0]
        assert got["active"] == 4 and got["rear_matrix"] is True and got["rear_reason"] == ""
        c, _, _ = self._start(monkeypatch, tmp_path, PW_0365)
        got = c._event_bus.get_last("audio.channels")[0]
        assert got["rear_matrix"] is False and got["rear_reason"] == "pipewire_old"

    def test_unknown_version_log_names_the_requirement(self, monkeypatch, tmp_path, caplog):
        import logging
        caplog.set_level(logging.INFO)
        self._start(monkeypatch, tmp_path, "", version_rc=-1)
        assert "rear ambience needs PipeWire >= 1.0" in caplog.text


class _DeadProc:
    pid = 1

    def poll(self):
        return 1

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 1


class TestMatrixFallback:
    def _setup(self, monkeypatch, tmp_path, alive_from=None, stop_after=4):
        """Children die until start number ``alive_from`` (1-based; None =
        all die); waits for ``stop_after`` starts."""
        monkeypatch.setattr(pc, "EQ_FILTER_CONF", str(tmp_path / "eq.conf"))
        run, _ = _runner(PW_142)
        c, _ = _ctrl(monkeypatch, runner=run)
        # The layout fallbacks of the PLAIN graph (a dead DSP graph first
        # drops the DSP stages: tests/test_audio_dsp.py).
        c._dsp_enabled = False
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        c._hw_sink_id = "60"
        started = []
        done = threading.Event()

        def popen(argv, **kw):
            started.append(open(str(tmp_path / "eq.conf")).read())
            if len(started) >= stop_after:
                done.set()
            if alive_from is not None and len(started) >= alive_from:
                return AliveProc()
            return _DeadProc()

        monkeypatch.setattr(pc.subprocess, "Popen", popen)
        monkeypatch.setattr(pc.time, "sleep", lambda s: None)
        monkeypatch.setattr(c, "_set_default_sink_by_name", lambda name: True)
        monkeypatch.setattr(c, "_settle_levels", lambda: None)
        return c, started, done

    def test_dead_matrix_child_retries_matrix_then_mirror_then_stereo(self, monkeypatch, tmp_path):
        c, started, done = self._setup(monkeypatch, tmp_path)
        c._apply_eq_dsp([0] * 10)
        assert done.wait(5)
        assert "label = invert" in started[0]                 # 1: quad + matrix
        assert "label = invert" in started[1]                 # 2: matrix once more
        assert "label = invert" not in started[2]             # 3: quad mirror
        assert "audio.channels = 4" in started[2] and "g_rl" in started[2]
        assert "g_rl" not in started[3]                       # 4: stereo
        assert c._matrix_failed is True and c._quad_failed is True
        assert c._matrix_fail_count == pc.MATRIX_MAX_FAILS
        assert c.channels_info["rear_reason"] == "matrix_failed"
        c._stopping = True

    def test_one_hiccup_keeps_ambience(self, monkeypatch, tmp_path):
        # The first matrix child dies (e.g. the USB card dropped out for a
        # moment), the retry comes up: ambience stays on for the run.
        c, started, done = self._setup(monkeypatch, tmp_path, alive_from=2, stop_after=2)
        c._apply_eq_dsp([0] * 10)
        assert done.wait(5)
        # Generous: the restart computes the DSP values under the EQ lock,
        # a loaded test machine must not make this flaky.
        for _ in range(500):
            if c._eq_running_matrix:
                break
            threading.Event().wait(0.01)
        assert len(started) == 2 and all("label = invert" in t for t in started)
        assert c._matrix_failed is False and c._matrix_fail_count == 1
        assert c._eq_running_matrix is True
        info = c.channels_info
        assert info["rear_matrix"] is True and info["rear_reason"] == ""
        c._stopping = True

    def _sink(self, name, sid):
        return {"name": name, "id": sid, "channels": 4}

    def test_new_hw_sink_resets_the_failure(self, monkeypatch):
        c, _ = _ctrl(monkeypatch)
        c._hw_sink = "alsa_output.usb-Old-00.analog-surround-40"
        c._matrix_failed = True
        c._matrix_fail_count = pc.MATRIX_MAX_FAILS
        monkeypatch.setattr(c, "ensure_card_profile", lambda: True)
        monkeypatch.setattr(c, "pick_hardware_sink",
                            lambda: self._sink("alsa_output.usb-New-00.analog-surround-40", "61"))
        c.prepare_output()
        assert c._matrix_failed is False and c._matrix_fail_count == 0

    def test_same_hw_sink_keeps_the_failure(self, monkeypatch):
        c, _ = _ctrl(monkeypatch)
        c._hw_sink = "alsa_output.usb-Card-00.analog-surround-40"
        c._matrix_failed = True
        c._matrix_fail_count = pc.MATRIX_MAX_FAILS
        monkeypatch.setattr(c, "ensure_card_profile", lambda: True)
        monkeypatch.setattr(c, "pick_hardware_sink",
                            lambda: self._sink("alsa_output.usb-Card-00.analog-surround-40", "60"))
        c.prepare_output()
        assert c._matrix_failed is True


# ── live updates ───────────────────────────────────────────────────────────

class TestRearLive:
    def _live(self, monkeypatch, matrix=True, version=PW_142, pw_cli_rc=0):
        run, calls = _runner(version, pw_cli_rc=pw_cli_rc)
        c, _ = _ctrl(monkeypatch, runner=run)
        c._eq_proc = AliveProc()
        c._eq_running_channels = 4
        c._eq_running_matrix = matrix
        restarts = []
        monkeypatch.setattr(c, "_apply_eq_dsp", lambda gains: restarts.append(list(gains)))
        return c, calls, restarts

    def _pods(self, calls):
        return [a[4] for a in calls if a[0] == "pw-cli"]

    def test_width_and_delay_argv(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        assert c.set_rear("ambience", 60, 10)
        pods = self._pods(calls)
        assert pods == ['{ params = [ "mx_rl:Gain 1" 0.625000 "mx_rl:Gain 2" 0.375000 '
                        '"hc_rl:Gain" -3.600000 "dl_rl:Delay (s)" 0.010000 '
                        '"mx_rr:Gain 1" 0.625000 "mx_rr:Gain 2" 0.375000 '
                        '"hc_rr:Gain" -3.600000 "dl_rr:Delay (s)" 0.010000 ] }']
        assert [a[:4] for a in calls if a[0] == "pw-cli"] == [
            ["pw-cli", "set-param", "42", "Props"]]
        assert restarts == []

    def test_mirror_mode_sends_neutral_values(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        c.set_rear("ambience", 80, 20)
        assert c.set_rear("mirror")
        pod = self._pods(calls)[-1]
        assert '"mx_rl:Gain 1" 1.000000 "mx_rl:Gain 2" 0.000000' in pod
        assert '"hc_rr:Gain" 0.000000' in pod and '"dl_rr:Delay (s)" 0.000000' in pod
        assert c.rear_settings == {"mode": "mirror", "width": 80, "delay_ms": 20}
        assert restarts == []

    def test_partial_update_keeps_other_values(self, monkeypatch):
        c, calls, _ = self._live(monkeypatch)
        c.set_rear("ambience", 40, 12)
        c.set_rear(delay_ms=5)
        assert c.rear_settings == {"mode": "ambience", "width": 40, "delay_ms": 5}
        assert '"dl_rl:Delay (s)" 0.005000' in self._pods(calls)[-1]

    def test_rear_only_in_rear_updates(self, monkeypatch):
        c, calls, _ = self._live(monkeypatch)
        c.set_fader(3)
        assert "mx_" not in self._pods(calls)[-1]
        c.set_rear(width=20)
        assert "g_fl" not in self._pods(calls)[-1] and "eqL_1" not in self._pods(calls)[-1]
        # A full update (EQ preset) carries the rear values too.
        c.apply_eq_preset("rock")
        assert '"mx_rl:Gain 2"' in self._pods(calls)[-1]

    def test_clamped_values(self, monkeypatch):
        c, calls, _ = self._live(monkeypatch)
        assert c.set_rear("ambience", 150, 99)
        assert c.rear_settings == {"mode": "ambience", "width": 100, "delay_ms": 30}
        assert '"dl_rl:Delay (s)" 0.030000' in self._pods(calls)[-1]
        assert c._set_graph_params([("dl_rl:Delay (s)", 2.0), ("hc_rl:Gain", 6.0),
                                    ("mx_rl:Gain 2", 3.0)])
        pod = self._pods(calls)[-1]
        assert ('"dl_rl:Delay (s)" 0.030000' in pod and '"hc_rl:Gain" 0.000000' in pod
                and '"mx_rl:Gain 2" 1.000000' in pod)

    @pytest.mark.parametrize("kwargs", [
        {"mode": "surround"}, {"mode": 1}, {"width": "60"}, {"width": True},
        {"delay_ms": float("inf")}, {"delay_ms": None, "width": [1]},
        {"mode": "ambience", "width": 50, "delay_ms": "x"},
    ])
    def test_rejects_garbage_without_change(self, monkeypatch, kwargs):
        c, calls, restarts = self._live(monkeypatch)
        before = c.rear_settings
        assert c.set_rear(**kwargs) is False
        assert c.rear_settings == before
        assert not self._pods(calls) and restarts == []

    def test_mirror_graph_takes_settings_without_restart(self, monkeypatch):
        # Old PipeWire: the running graph has no matrix; the values are kept.
        c, calls, restarts = self._live(monkeypatch, matrix=False, version=PW_0365)
        assert c.set_rear("ambience", 70, 15)
        assert not self._pods(calls) and restarts == []
        assert c.rear_settings["width"] == 70

    def test_topology_mismatch_restarts(self, monkeypatch):
        # Running a mirror quad graph although the matrix is possible.
        c, calls, restarts = self._live(monkeypatch, matrix=False, version=PW_142)
        c.set_rear(width=30)
        assert len(restarts) == 1

    def test_set_param_failure_restarts(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch, pw_cli_rc=1)
        c.set_rear(width=30)
        assert len(restarts) == 1

    def test_unavailable_only_stores(self, monkeypatch):
        c, calls, restarts = self._live(monkeypatch)
        c._available = False
        calls.clear()
        assert c.set_rear("ambience", 10, 3)
        assert calls == [] and restarts == []

    def test_event_published(self, monkeypatch):
        c, _, _ = self._live(monkeypatch)
        c.set_rear("ambience", 55, 9)
        assert c._event_bus.get_last("audio.rear")[0] == {
            "mode": "ambience", "width": 55, "delay_ms": 9}


# ── persistence / config ───────────────────────────────────────────────────

class TestRearPersistence:
    def test_keys_whitelisted(self):
        for key in ("rear_mode", "rear_width", "rear_delay_ms"):
            assert key in ast.PERSISTED_KEYS

    def test_controller_persists_rear(self, monkeypatch):
        c, _ = _ctrl(monkeypatch, Cfg({"audio.channels": 4}))
        c._available = False
        timers = FakeTimers()
        clock = {"t": 0.0}
        saver = AudioStateSaver(c._config, timer_factory=timers.factory,
                                clock=lambda: clock["t"])
        c.set_state_saver(saver)
        c.set_rear("ambience", 45, 12)
        d = c._config.data
        assert (d["audio.rear_mode"], d["audio.rear_width"], d["audio.rear_delay_ms"]) == (
            "ambience", 45, 12)
        c.set_rear(width=50)
        assert d["audio.rear_width"] == 50
        clock["t"] = 60.0
        timers.fire_last()
        assert c._config.saves == 1

    def test_loaded_and_validated(self, monkeypatch):
        c, _ = _ctrl(monkeypatch, Cfg({"audio.rear_mode": "ambience",
                                       "audio.rear_width": 250, "audio.rear_delay_ms": 7}))
        assert c.rear_settings == {"mode": "ambience", "width": 100, "delay_ms": 7}
        c, _ = _ctrl(monkeypatch, Cfg({"audio.rear_mode": "quad!", "audio.rear_width": "x",
                                       "audio.rear_delay_ms": None}))
        assert c.rear_settings == {"mode": "mirror", "width": ast.DEFAULT_REAR_WIDTH,
                                   "delay_ms": ast.DEFAULT_REAR_DELAY_MS}

    @pytest.mark.parametrize("name", ["bcm_config.yaml", "bcm_config_test.yaml"])
    def test_configs_define_rear(self, name):
        audio = yaml.safe_load((REPO / "config" / name).read_text())["audio"]
        assert audio["rear_mode"] == "ambience"
        assert audio["rear_width"] == 60 and audio["rear_delay_ms"] == 10
        assert ast.REAR_DELAY_MIN_MS <= audio["rear_delay_ms"] <= ast.REAR_DELAY_MAX_MS


# ── web API ────────────────────────────────────────────────────────────────

class TestRearApi:
    env = quad_tests.TestAudioApi.env

    def test_get_has_rear_fields(self, env):
        body = env.client.get("/api/audio/eq").get_json()
        assert body["rear_mode"] in ("mirror", "ambience")
        assert body["rear_width"] == ast.DEFAULT_REAR_WIDTH
        assert body["rear_delay_ms"] == ast.DEFAULT_REAR_DELAY_MS
        assert "rear_matrix" in body["channels"] and "rear_reason" in body["channels"]

    def test_post_applies_and_clamps(self, env):
        res = env.client.post("/api/audio/eq", json={
            "rear_mode": "ambience", "rear_width": 140, "rear_delay_ms": 12})
        assert res.status_code == 200 and res.get_json()["ok"] is True
        assert env.pw.rear_settings == {"mode": "ambience", "width": 100, "delay_ms": 12}
        got = env.client.get("/api/audio/eq").get_json()
        assert (got["rear_mode"], got["rear_width"], got["rear_delay_ms"]) == (
            "ambience", 100, 12)
        assert env.client.post("/api/audio/eq", json={"rear_delay_ms": -4}).status_code == 200
        assert env.pw.rear_settings["delay_ms"] == 0

    @pytest.mark.parametrize("bad,field", [
        ({"rear_mode": "surround"}, "rear_mode"), ({"rear_mode": None}, "rear_mode"),
        ({"rear_mode": ["ambience"]}, "rear_mode"), ({"rear_width": "60"}, "rear_width"),
        ({"rear_width": True}, "rear_width"), ({"rear_delay_ms": {"x": 1}}, "rear_delay_ms"),
    ])
    def test_post_rejects_garbage(self, env, bad, field):
        before = env.pw.rear_settings
        res = env.client.post("/api/audio/eq", json=dict(bad, fader=3))
        assert res.status_code == 400 and res.get_json()["fields"] == [field]
        assert env.pw.rear_settings == before and env.pw.fader == 0

    def test_payload_carries_rear_and_channels(self, env):
        data = env.viewer._get_dashboard_data()
        assert data["audio_rear"] is None and data["audio_channels"] is None
        env.client.post("/api/audio/eq", json={"rear_mode": "ambience", "rear_width": 63})
        env.bus.publish("audio.channels", env.pw.channels_info)
        data = env.viewer._get_dashboard_data()
        assert data["audio_rear"] == {"mode": "ambience", "width": 63,
                                      "delay_ms": ast.DEFAULT_REAR_DELAY_MS}
        assert data["audio_channels"] == {"active": 4, "quad_failed": False,
                                          "rear_matrix": None, "rear_reason": "pending",
                                          "output_mode": "tda"}

    def test_payload_summaries_whitelist(self):
        from src.dashboard import web_viewer as wv
        assert wv._audio_rear_summary("x") is None
        assert wv._audio_rear_summary({"mode": "<b>", "width": True, "delay_ms": 99}) == {
            "mode": "mirror", "width": ast.DEFAULT_REAR_WIDTH, "delay_ms": ast.REAR_DELAY_MAX_MS}
        assert wv._audio_channels_summary(None) is None
        out = wv._audio_channels_summary({"active": "4", "quad_failed": 1,
                                          "rear_matrix": "yes", "rear_reason": "<img>",
                                          "card_profile": "secret"})
        assert out == {"active": 2, "quad_failed": False, "rear_matrix": None, "rear_reason": "",
                       "output_mode": "tda"}
        assert wv._audio_channels_summary({"active": 4, "rear_matrix": False,
                                           "rear_reason": "pipewire_old"})["rear_reason"] == \
            "pipewire_old"

    def test_post_without_audio_is_503(self, env):
        from src.dashboard.web_viewer import WebViewer
        viewer = WebViewer(host="127.0.0.1", port=5097, event_bus=EventBus(), config=env.cfg)
        client = viewer._build_app().test_client()
        res = client.post("/api/audio/eq", json={"rear_width": 20})
        assert res.status_code == 503


# ── knob targets ───────────────────────────────────────────────────────────

class TestRearKnobTargets:
    def test_backend_whitelist(self):
        assert "rear_width" in TARGETS and "rear_delay" in TARGETS
        assert valid_target("rear_width") and valid_target("rear_delay")
        assert not valid_target("rear_delay_ms") and not valid_target("rear")

    def test_frontend_whitelists_match_backend(self):
        web = REPO / "src" / "dashboard" / "web" / "js"
        for path in (web / "components" / "knob_focus.js", web / "websocket.js"):
            text = path.read_text()
            m = re.search(r"/\^\((bass\|[^)]*)\)\$/", text)
            assert m, path
            js = m.group(1).replace("eq[0-9]", "|".join(f"eq{i}" for i in range(10)))
            assert set(js.split("|")) == set(TARGETS), path


def test_preset_fixture_untouched():
    # Sanity: the shared autouse fixture restores the presets between tests.
    assert "custom" in EQ_PRESETS
