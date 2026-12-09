"""Configurable volume step (audio.volume_step), optional knob acceleration
(audio.volume_accel) and the volume-key echo filter (one detent = one step).
"""

import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from src.audio import audio_state as ast
from src.audio.pipewire_ctrl import PipeWireController
from src.audio.volume import VOLUME_STEP, VolumeController, _step
from src.core.event_bus import EventBus
from src.input.action_dispatch import (
    ActionDispatcher, KEY_VOLUMEDOWN, KEY_VOLUMEUP,
)
from src.input.knob_focus import VOLUME_ECHO_MAX_S, KnobFocus

ROOT = Path(__file__).resolve().parents[1]


class Cfg:
    """Minimal config double: get/set/save over a flat dict."""

    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        return True


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


def _vol(cfg=None, initial=50, clock=None):
    bus = EventBus()
    pw = PipeWireController(Cfg(), bus)
    vol = VolumeController(pw, bus, initial_volume=initial, config=cfg,
                           clock=clock or Clock())
    return vol, bus


# ── helpers ────────────────────────────────────────────────────────────────

class TestStepHelpers:
    def test_whitelist(self):
        for s in ast.VOLUME_STEPS:
            assert ast.valid_volume_step(s) == s
        for bad in (0, 6, 7, 11, -5, 100, True, False, 2.0, "2", None, [5]):
            assert ast.valid_volume_step(bad) == ast.DEFAULT_VOLUME_STEP
            assert ast.valid_volume_step(bad, None) is None

    def test_default_is_unchanged_behaviour(self):
        assert ast.DEFAULT_VOLUME_STEP == 5 == VOLUME_STEP

    def test_counts(self):
        assert [ast.volume_step_count(s) for s in ast.VOLUME_STEPS] == [100, 50, 34, 25, 20, 10]
        assert ast.volume_step_count("x") == 20

    def test_from_config(self):
        assert ast.volume_step_from_config(None) == 5
        assert ast.volume_step_from_config(Cfg()) == 5
        assert ast.volume_step_from_config(Cfg({"audio.volume_step": 2})) == 2
        assert ast.volume_step_from_config(Cfg({"audio.volume_step": 8})) == 5

        class Broken:
            def get(self, *a):
                raise RuntimeError("x")
        assert ast.volume_step_from_config(Broken()) == 5

    def test_accel_config(self):
        assert ast.volume_accel_from_config(None) == (False, 0.2)
        assert ast.volume_accel_from_config(Cfg({"audio.volume_accel": True})) == (True, 0.2)
        # Only a real True turns it on; the window is clamped.
        assert ast.volume_accel_from_config(Cfg({"audio.volume_accel": "yes"}))[0] is False
        assert ast.volume_accel_from_config(
            Cfg({"audio.volume_accel": True, "audio.volume_accel_ms": 5000})) == (True, 0.4)
        assert ast.volume_accel_from_config(
            Cfg({"audio.volume_accel": True, "audio.volume_accel_ms": 10})) == (True, 0.08)

    def test_accel_step_caps(self):
        assert [ast.accel_step(1, n) for n in range(9)] == [1, 1, 2, 2, 3, 3, 4, 4, 4]
        # Never more than 10 % a press — or the plain step if larger.
        assert ast.accel_step(5, 8) == 10
        assert ast.accel_step(10, 8) == 10
        assert ast.accel_step(3, 100) == 10
        assert ast.accel_step(2, -1) == 2

    def test_explicit_payload_helper(self):
        assert _step(None, 2) == 2 and _step(True, 2) == 2 and _step(10, 2) == 10


# ── VolumeController ───────────────────────────────────────────────────────

class TestVolumeControllerStep:
    @pytest.mark.parametrize("step", ast.VOLUME_STEPS)
    def test_configured_step(self, step):
        vol, bus = _vol(Cfg({"audio.volume_step": step}))
        bus.publish("input.volume_up", True)
        assert vol.volume == 50 + step
        bus.publish("input.volume_down", None)
        assert vol.volume == 50

    def test_read_live(self):
        cfg = Cfg()
        vol, bus = _vol(cfg)
        bus.publish("input.volume_up", True)
        assert vol.volume == 55
        cfg.set("audio.volume_step", 1)          # the Audio screen, no restart
        assert vol.volume_step == 1
        bus.publish("input.volume_up", True)
        assert vol.volume == 56

    def test_invalid_config_falls_back(self):
        vol, bus = _vol(Cfg({"audio.volume_step": 7}))
        bus.publish("input.volume_up", True)
        assert vol.volume == 55

    def test_no_config_is_default(self):
        vol, bus = _vol(None)
        bus.publish("input.volume_down", True)
        assert vol.volume == 45

    def test_explicit_payload_wins(self):
        vol, bus = _vol(Cfg({"audio.volume_step": 1}))
        bus.publish("input.volume_up", 10)
        assert vol.volume == 60
        bus.publish("input.volume_down", 3)
        assert vol.volume == 57

    @pytest.mark.parametrize("step", ast.VOLUME_STEPS)
    def test_ends_reachable_from_off_grid(self, step):
        vol, bus = _vol(Cfg({"audio.volume_step": step}), initial=3)
        for _ in range(ast.volume_step_count(step) + 1):
            bus.publish("input.volume_down", True)
        assert vol.volume == 0
        for _ in range(ast.volume_step_count(step)):
            bus.publish("input.volume_up", True)
        assert vol.volume == 100
        bus.publish("input.volume_up", True)
        assert vol.volume == 100

    def test_step_count_presses_cover_range(self):
        vol, bus = _vol(Cfg({"audio.volume_step": 3}), initial=0)
        for _ in range(33):
            bus.publish("input.volume_up", True)
        assert vol.volume == 99
        bus.publish("input.volume_up", True)
        assert vol.volume == 100

    def test_volume_stays_int(self):
        vol, bus = _vol(Cfg({"audio.volume_step": 3}), initial=25)
        bus.publish("input.volume_up", True)
        assert vol.volume == 28 and isinstance(vol.volume, int)

    def test_up_unmutes(self):
        vol, bus = _vol(Cfg({"audio.volume_step": 2}))
        vol.mute()
        bus.publish("input.volume_up", True)
        assert vol.volume == 52 and vol._muted is False

    def test_concurrent_presses_never_lose_a_step(self):
        # evdev listener, /ws/input and Flask reach the handlers from
        # different threads: the read-modify-write must be atomic.
        vol, bus = _vol(Cfg(), initial=0)
        pushed = []
        real = vol._pw.set_volume

        def slow_set(v):
            pushed.append(v)
            return real(v)

        vol._pw.set_volume = slow_set
        start = threading.Barrier(8)

        def worker():
            start.wait()
            for _ in range(25):
                bus.publish("input.volume_up", 1)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        assert vol.volume == 100
        # Levels reached PipeWire in order: never a stale one after a newer.
        assert pushed == sorted(pushed) and pushed[-1] == 100


class TestStartAudioWiring:
    def test_start_audio_passes_config(self, monkeypatch):
        """start_audio() must hand the config to VolumeController, or every
        press silently falls back to the 5 % default."""
        import src.audio.mic_router as mic_router
        import src.audio.volume as volmod

        class FakePw:
            available = False
            hardware_sink = None

            def __init__(self, *a, **k):
                self.levels = []

            def set_state_saver(self, saver):
                pass

            def start_output(self):
                pass

            def set_volume(self, v):
                self.levels.append(v)

            def set_mute(self, m):
                pass

            def stop(self):
                pass

        class FakeSaver:
            def __init__(self, *a, **k):
                pass

            def update(self, *a):
                pass

            def close(self):
                pass

        class FakeMic:
            def __init__(self, *a, **k):
                pass

            def start(self):
                pass

        monkeypatch.setattr(volmod, "PipeWireController", FakePw)
        monkeypatch.setattr(volmod, "AudioStateSaver", FakeSaver)
        monkeypatch.setattr(volmod, "_restore_duck_leftovers", lambda *a: None)
        monkeypatch.setattr(mic_router, "MicRouter", FakeMic)
        bus = EventBus()
        internals = []
        bus.subscribe("audio._internals", lambda t, v, ts: internals.append(v))
        cfg = Cfg({"audio.volume_step": 2, "audio.startup_volume": 30,
                   "audio.spectrum_enabled": False})
        volmod.start_audio(cfg, bus)
        vol = internals[-1]["volume"]
        assert vol.volume == 30
        bus.publish("input.volume_up", True)
        assert vol.volume == 32


class TestAcceleration:
    def _env(self, step=1, accel=True, ms=None):
        data = {"audio.volume_step": step, "audio.volume_accel": accel}
        if ms is not None:
            data["audio.volume_accel_ms"] = ms
        clock = Clock()
        vol, bus = _vol(Cfg(data), initial=10, clock=clock)
        return vol, bus, clock

    def _spin(self, bus, clock, n, dt, topic="input.volume_up"):
        for _ in range(n):
            bus.publish(topic, True)
            clock.advance(dt)

    def test_off_by_default(self):
        clock = Clock()
        vol, bus = _vol(Cfg({"audio.volume_step": 1}), initial=10, clock=clock)
        self._spin(bus, clock, 8, 0.05)
        assert vol.volume == 18

    def test_slow_turn_not_accelerated(self):
        vol, bus, clock = self._env()
        self._spin(bus, clock, 8, 0.3)
        assert vol.volume == 18

    def test_fast_turn_accelerates_with_cap(self):
        vol, bus, clock = self._env()
        # Steps: 1,1,2,2,3,3,4,4,4,4 = 28
        self._spin(bus, clock, 10, 0.12)
        assert vol.volume == 10 + 28

    def test_direction_change_resets(self):
        vol, bus, clock = self._env()
        self._spin(bus, clock, 6, 0.12)            # 1+1+2+2+3+3 = 12
        assert vol.volume == 22
        self._spin(bus, clock, 1, 0.12, "input.volume_down")
        assert vol.volume == 21                    # new streak: plain step

    def test_pause_resets(self):
        vol, bus, clock = self._env()
        self._spin(bus, clock, 4, 0.12)            # 1+1+2+2
        clock.advance(1.0)
        self._spin(bus, clock, 1, 0.12)
        assert vol.volume == 10 + 6 + 1

    def test_window_configurable(self):
        vol, bus, clock = self._env(ms=80)
        self._spin(bus, clock, 6, 0.12)            # slower than 80 ms: plain
        assert vol.volume == 16

    def test_large_step_capped_at_10(self):
        vol, bus, clock = self._env(step=5)
        self._spin(bus, clock, 6, 0.12)            # 5,5,10,10,10,10
        assert vol.volume == 10 + 50

    def test_explicit_payload_never_accelerated(self):
        vol, bus, clock = self._env()
        for _ in range(6):
            bus.publish("input.volume_up", 2)
            clock.advance(0.05)
        assert vol.volume == 22

    def test_clock_going_backwards_is_not_fast(self):
        vol, bus, clock = self._env()
        self._spin(bus, clock, 3, 0.12)            # 1+1+2
        clock.advance(-5.0)
        self._spin(bus, clock, 1, 0.12)
        assert vol.volume == 10 + 4 + 1


# ── echo filter: one detent = one step ─────────────────────────────────────

class Env:
    def __init__(self, prefer_evdev=True, accel=False):
        self.bus = EventBus()
        self.clock = Clock()
        self.prefer = prefer_evdev
        self.knob = KnobFocus(self.bus, clock=self.clock,
                              prefer_evdev=lambda: self.prefer)
        self.disp = ActionDispatcher(self.bus, knob_focus=self.knob)
        self.vol = VolumeController(PipeWireController(Cfg(), self.bus), self.bus,
                                    initial_volume=50,
                                    config=Cfg({"audio.volume_step": 2,
                                                "audio.volume_accel": accel}),
                                    clock=self.clock)


class TestVolumeEcho:
    def test_detent_with_both_copies_counts_once(self):
        e = Env()
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        e.clock.advance(0.3)                        # a slow kiosk copy
        e.disp.dispatch_keyname("+", "browser")
        assert e.vol.volume == 52

    def test_fast_spin_with_lagging_browser_copies(self):
        e = Env()
        # evdev every 120 ms, browser copies 200 ms behind (interleaved).
        events = []
        for i in range(5):
            events.append((i * 0.12, "evdev"))
            events.append((i * 0.12 + 0.2, "browser"))
        events.sort()
        t0 = e.clock.t
        for t, src in events:
            e.clock.t = t0 + t
            if src == "evdev":
                e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
            else:
                e.disp.dispatch_keyname("+", "browser")
        assert e.vol.volume == 50 + 5 * 2

    def test_lone_browser_key_counts(self):
        # A keyboard on the bench while the Pro Micro is plugged in.
        e = Env()
        e.disp.dispatch_keyname("-", "browser")
        assert e.vol.volume == 48
        e.clock.advance(VOLUME_ECHO_MAX_S + 0.01)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        e.clock.advance(VOLUME_ECHO_MAX_S + 0.01)
        e.disp.dispatch_keyname("+", "browser")
        assert e.vol.volume == 52

    def test_without_hid_short_window_only(self):
        e = Env(prefer_evdev=False)
        e.disp.dispatch_keyname("+", "browser")
        e.clock.advance(0.05)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")   # echo within 150 ms
        assert e.vol.volume == 52
        e.clock.advance(0.3)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        assert e.vol.volume == 54

    def test_accel_with_hid_ignores_late_browser_copy(self):
        # Car: the Pro Micro is there, the late kiosk copy is swallowed and
        # cannot start a streak; two slow detents stay plain steps.
        e = Env(prefer_evdev=True, accel=True)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        e.clock.advance(0.16)
        e.disp.dispatch_keyname("+", "browser")
        e.clock.advance(0.14)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        assert e.vol.volume == 54

    def test_accel_without_hid_late_copy_counts(self):
        # Bench, no HID: a browser copy 160 ms late is past the 150 ms
        # dedup window, so it counts as a second press and joins the streak
        # (documented: acceleration assumes the Pro Micro/evdev path).
        e = Env(prefer_evdev=False, accel=True)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        e.clock.advance(0.16)
        e.disp.dispatch_keyname("+", "browser")
        assert e.vol.volume == 54                   # 2 + 2 (streak 1: plain)
        # The next real detent, 170 ms after the copy (past the dedup
        # window, inside the 200 ms accel window): streak 2, doubled.
        e.clock.advance(0.17)
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        assert e.vol.volume == 58

    def test_opposite_direction_and_same_source_count(self):
        e = Env()
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        e.disp.dispatch_keyname("-", "browser")
        assert e.vol.volume == 52

    def test_remote_keys_never_filtered(self):
        e = Env()
        e.disp.dispatch_keycode(KEY_VOLUMEDOWN, "evdev")
        e.bus.publish("input.raw_keyname_remote", "-")
        assert e.vol.volume == 46

    def test_lease_still_gates(self):
        e = Env()
        assert e.knob.set("bass")
        e.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        assert e.vol.volume == 50

    def test_volume_key_ignores_unknown(self):
        k = KnobFocus(None, clock=Clock())
        assert k.volume_key(2, "evdev") is True
        assert k.volume_key(1, "remote") is True

    def test_broken_filter_never_blocks_volume(self):
        class Knob:
            def active(self):
                return False

            def volume_key(self, *a):
                raise RuntimeError("x")
        bus = EventBus()
        disp = ActionDispatcher(bus, knob_focus=Knob())
        got = []
        bus.subscribe("input.volume_up", lambda t, v, ts: got.append(v))
        assert disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        assert got == [True]


# ── API ────────────────────────────────────────────────────────────────────

class TestVolumeStepApi:
    @pytest.fixture
    def env(self):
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
        vol = VolumeController(pw, bus, initial_volume=30, config=cfg)
        bus.publish("audio._internals", {"pipewire": pw, "volume": vol})
        viewer = WebViewer(host="127.0.0.1", port=5097, event_bus=bus, config=cfg)
        client = viewer._build_app().test_client()
        return SimpleNamespace(client=client, cfg=cfg, vol=vol, bus=bus)

    def test_get(self, env):
        body = env.client.get("/api/audio/eq").get_json()
        assert body["volume_step"] == 5
        assert body["volume_steps"] == [1, 2, 3, 4, 5, 10]

    def test_get_sanitises_config(self, env):
        env.cfg.set("audio.volume_step", "<b>")
        assert env.client.get("/api/audio/eq").get_json()["volume_step"] == 5

    def test_post_applies_live_and_persists(self, env):
        res = env.client.post("/api/audio/eq", json={"volume_step": 2})
        body = res.get_json()
        assert res.status_code == 200 and body["ok"] is True and body["persisted"] is True
        assert env.cfg.get("audio.volume_step") == 2 and env.cfg.saves == 1
        assert env.client.get("/api/audio/eq").get_json()["volume_step"] == 2
        env.bus.publish("input.volume_up", True)
        assert env.vol.volume == 32

    def test_post_reports_not_persisted(self, env):
        # The UI warns that the step reverts at engine off (audio.js).
        env.cfg.save = lambda path=None: False
        body = env.client.post("/api/audio/eq", json={"volume_step": 3}).get_json()
        assert body["ok"] is True and body["persisted"] is False
        env.bus.publish("input.volume_up", True)
        assert env.vol.volume == 33

    @pytest.mark.parametrize("bad", [0, 6, 11, -1, 2.0, 2.5, "2", True, None, [2], {"v": 2}])
    def test_post_rejects(self, env, bad):
        res = env.client.post("/api/audio/eq", json={"volume_step": bad, "startup_volume": 40})
        assert res.status_code == 400
        assert res.get_json()["fields"] == ["volume_step"]
        assert env.cfg.saves == 0
        assert env.cfg.get("audio.volume_step") == 5

    def test_post_without_audio_controller(self, env):
        from src.dashboard.web_viewer import WebViewer
        viewer = WebViewer(host="127.0.0.1", port=5096, event_bus=EventBus(), config=env.cfg)
        client = viewer._build_app().test_client()
        assert client.post("/api/audio/eq", json={"volume_step": 10}).status_code == 200
        assert env.cfg.get("audio.volume_step") == 10


# ── configs, i18n, docs ────────────────────────────────────────────────────

class TestConfigsAndText:
    @pytest.mark.parametrize("name", ["bcm_config.yaml", "bcm_config_test.yaml"])
    def test_configs(self, name):
        text = (ROOT / "config" / name).read_text(encoding="utf-8")
        audio = yaml.safe_load(text)["audio"]
        assert audio["volume_step"] == 5
        assert audio["volume_accel"] is False
        assert ast.ACCEL_MS_RANGE[0] <= audio["volume_accel_ms"] <= ast.ACCEL_MS_RANGE[1]
        # The Polish step <-> count table matches the code.
        for step in ast.VOLUME_STEPS:
            count = ast.volume_step_count(step)
            assert re.search(rf"krok +{step} % = +{count} krok", text), (step, count)

    def test_i18n(self):
        from src.dashboard.i18n import STRINGS as TRANSLATIONS
        for lang in ("pl", "en"):
            for key in ("volume_step", "volume_step_one", "volume_step_few",
                        "volume_step_many", "volume_step_hint",
                        "audio_not_persisted"):
                assert TRANSLATIONS[lang][key], (lang, key)

    def test_docs(self):
        doc = (ROOT / "docs" / "WDROZENIE_M910Q.md").read_text(encoding="utf-8")
        for key in ("`volume_step`", "`volume_accel`", "`volume_accel_ms`"):
            assert key in doc
