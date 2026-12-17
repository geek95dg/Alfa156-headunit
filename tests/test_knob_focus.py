"""Knob focus (src/input/knob_focus.py) and its gate in ActionDispatcher.

The panel knob's VOL+/VOL- move an Audio slider while the kiosk holds a
lease: TTL with a fake clock, de-duplication of the evdev / kiosk copies,
the release triggers (calls, crash SMS, 112, shutdown, socket close), the
/ws/input message (loopback only) and the dashboard payload.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.core.event_bus import EventBus
from src.input import knob_focus as kf
from src.input.action_dispatch import (
    ActionDispatcher, KEY_MUTE, KEY_VOLUMEDOWN, KEY_VOLUMEUP, KEY_NEXTSONG,
)
from src.input.knob_focus import KnobFocus, TARGETS


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class Env:
    def __init__(self, prefer_evdev: bool = True):
        self.bus = EventBus()
        self.clock = Clock()
        self.prefer = prefer_evdev
        self.knob = KnobFocus(self.bus, clock=self.clock,
                              prefer_evdev=lambda: self.prefer)
        self.disp = ActionDispatcher(self.bus, knob_focus=self.knob)
        self.volume = []
        self.bus.subscribe("input.volume_up", lambda t, v, ts: self.volume.append("+"))
        self.bus.subscribe("input.volume_down", lambda t, v, ts: self.volume.append("-"))

    def evdev(self, code: int) -> None:
        self.bus.publish("input.raw_keycode", code)

    def browser(self, name: str) -> None:
        self.bus.publish("input.raw_keyname", name)

    def remote(self, name: str) -> None:
        # A non-loopback /ws/input client (web_viewer._handle_browser_key).
        self.bus.publish("input.raw_keyname_remote", name)


@pytest.fixture
def env():
    return Env()


# ── lease ────────────────────────────────────────────────────────────────

class TestLease:
    def test_targets_whitelist(self):
        assert set(TARGETS) == {"bass", "treble", "fader", "balance",
                                "rear_width", "rear_delay", "mid"} | {
            f"eq{i}" for i in range(10)} | {
            f"dta_{k}_{sp}" for k in ("dist", "gain")
            for sp in ("fl", "fr", "rl", "rr")} | {
            f"vol_adj_{src}" for src in ("android_auto", "bluetooth", "fm_radio")} | {
            "startup_volume", "startup_volume_max", "preamp_reserve"}
        assert "volume_startup" not in TARGETS and "volume" not in TARGETS

    @pytest.mark.parametrize("bad", [None, "", "volume", "eq10", "BASS", 3, ["bass"],
                                     "bass ", "x" * 500, {"t": "bass"}])
    def test_invalid_target_rejected(self, env, bad):
        assert env.knob.set(bad) is False
        assert env.knob.state()["target"] is None

    def test_set_and_step_instead_of_volume(self, env):
        assert env.knob.set("bass")
        env.evdev(KEY_VOLUMEUP)
        assert env.volume == []
        assert env.knob.state() == {"target": "bass", "seq": 1, "steps": 1}
        env.clock.advance(0.2)
        env.evdev(KEY_VOLUMEDOWN)
        env.clock.advance(0.2)
        env.evdev(KEY_VOLUMEDOWN)
        assert env.knob.state()["steps"] == -1
        assert env.volume == []

    def test_state_topic_published(self, env):
        got = []
        env.bus.subscribe(kf.TOPIC_STATE, lambda t, v, ts: got.append(v))
        env.knob.set("treble")
        env.evdev(KEY_VOLUMEUP)
        assert got[-1] == {"target": "treble", "seq": 1, "steps": 1}

    def test_ttl_expiry_restores_volume(self, env):
        env.knob.set("bass")
        env.clock.advance(5.1)
        assert env.knob.state()["target"] is None
        env.evdev(KEY_VOLUMEUP)
        assert env.volume == ["+"]

    def test_each_step_refreshes_ttl(self, env):
        env.knob.set("bass")
        env.clock.advance(4.0)
        env.evdev(KEY_VOLUMEUP)
        env.clock.advance(4.0)
        assert env.knob.active()
        env.evdev(KEY_VOLUMEUP)
        assert env.volume == []
        assert env.knob.state()["steps"] == 2

    def test_release_restores_volume_at_once(self, env):
        env.knob.set("fader")
        assert env.knob.release("test")
        env.evdev(KEY_VOLUMEUP)
        assert env.volume == ["+"]
        assert env.knob.release("again") is False

    def test_new_target_resets_steps_and_bumps_seq(self, env):
        env.knob.set("bass")
        env.evdev(KEY_VOLUMEUP)
        env.knob.set("eq3")
        assert env.knob.state() == {"target": "eq3", "seq": 2, "steps": 0}

    def test_same_target_renews_without_reset(self, env):
        env.knob.set("bass")
        env.evdev(KEY_VOLUMEUP)
        env.clock.advance(4.5)
        env.knob.set("bass")
        env.clock.advance(4.5)
        assert env.knob.state() == {"target": "bass", "seq": 1, "steps": 1}

    def test_same_target_after_expiry_is_a_new_lease(self, env):
        env.knob.set("bass")
        env.evdev(KEY_VOLUMEUP)
        env.clock.advance(6)
        env.knob.set("bass")
        assert env.knob.state() == {"target": "bass", "seq": 2, "steps": 0}

    def test_release_by_owner_only(self, env):
        env.knob.set("bass", owner="a")
        assert env.knob.release("x", owner="b") is False
        assert env.knob.state()["target"] == "bass"
        assert env.knob.release("x", owner="a") is True

    def test_mute_and_other_keys_unaffected(self, env):
        got = []
        env.bus.subscribe("input.mute", lambda t, v, ts: got.append(t))
        env.bus.subscribe("input.next_track", lambda t, v, ts: got.append(t))
        env.knob.set("bass")
        env.evdev(KEY_MUTE)
        env.evdev(KEY_NEXTSONG)
        assert got == ["input.mute", "input.next_track"]
        assert env.knob.state()["steps"] == 0

    def test_config_bounds(self):
        cfg = SimpleNamespace(get=lambda k, d=None: {"swc.knob_focus_ttl_s": 999,
                                                     "swc.knob_dedup_ms": 50}.get(k, d))
        assert kf.ttl_from_config(cfg) == 30.0
        assert kf.dedup_from_config(cfg) == pytest.approx(0.05)
        bad = SimpleNamespace(get=lambda k, d=None: "x")
        assert kf.ttl_from_config(bad) == kf.DEFAULT_TTL_S
        assert kf.dedup_from_config(bad) == kf.DEFAULT_DEDUP_S
        assert kf.ttl_from_config(None) == kf.DEFAULT_TTL_S

    def test_car_and_bench_config_values(self):
        from src.core.config import BCMConfig
        cfg = BCMConfig(platform_override="x86")
        assert kf.ttl_from_config(cfg) == 5.0
        assert kf.dedup_from_config(cfg) == pytest.approx(0.15)


# ── de-duplication ───────────────────────────────────────────────────────

class TestDedup:
    def test_browser_copy_dropped_when_evdev_present(self, env):
        env.knob.set("bass")
        env.browser("+")
        assert env.knob.state()["steps"] == 0
        assert env.volume == []           # swallowed, NOT a volume change
        env.evdev(KEY_VOLUMEUP)
        assert env.knob.state()["steps"] == 1

    def test_browser_counts_without_evdev(self):
        e = Env(prefer_evdev=False)
        e.knob.set("treble")
        e.browser("+")
        e.clock.advance(0.2)
        e.browser("audiovolumeup")
        assert e.knob.state()["steps"] == 2
        assert e.volume == []

    def test_cross_source_echo_collapses(self):
        e = Env(prefer_evdev=False)
        e.knob.set("treble")
        e.evdev(KEY_VOLUMEUP)          # e.g. BT remote
        e.clock.advance(0.03)
        e.browser("+")                 # the kiosk's copy of the same press
        assert e.knob.state()["steps"] == 1
        e.clock.advance(0.2)
        e.browser("+")                 # a real next detent
        assert e.knob.state()["steps"] == 2

    def test_delayed_browser_echo_collapses(self):
        # The kiosk copy travels X -> Chromium -> /ws/input and can lag the
        # evdev copy by > 70 ms on a busy kiosk: still one detent.
        e = Env(prefer_evdev=False)
        e.knob.set("treble")
        e.evdev(KEY_VOLUMEUP)
        e.clock.advance(0.10)
        e.browser("+")
        assert e.knob.state()["steps"] == 1
        # A fast second detent from the same source still counts, and its
        # delayed echo is dropped as well.
        e.clock.advance(0.02)
        e.evdev(KEY_VOLUMEUP)
        e.clock.advance(0.10)
        e.browser("+")
        assert e.knob.state()["steps"] == 2
        assert e.volume == []

    def test_opposite_direction_not_collapsed(self):
        e = Env(prefer_evdev=False)
        e.knob.set("treble")
        e.evdev(KEY_VOLUMEUP)
        e.clock.advance(0.03)
        e.browser("-")
        assert e.knob.state()["steps"] == 0

    def test_same_source_fast_detents_both_count(self, env):
        env.knob.set("bass")
        env.evdev(KEY_VOLUMEUP)
        env.clock.advance(0.03)
        env.evdev(KEY_VOLUMEUP)
        assert env.knob.state()["steps"] == 2

    def test_prefer_evdev_raising_falls_back_to_browser(self):
        bus = EventBus()

        def boom():
            raise RuntimeError("x")
        knob = KnobFocus(bus, clock=Clock(), prefer_evdev=boom)
        knob.set("bass")
        assert knob.step(1, "browser") is True

    def test_step_rejects_bad_input(self, env):
        env.knob.set("bass")
        assert env.knob.step(2, "evdev") is False
        assert env.knob.step(1, "usb") is False
        assert env.knob.step(1, "evdev") is True


# ── release triggers ─────────────────────────────────────────────────────

class TestReleaseTriggers:
    @pytest.mark.parametrize("topic, value", [
        ("bt.call_state", "incoming"),
        ("bt.call_state", {"state": "active"}),
        ("crash.sms_state", {"state": "armed"}),
        ("crash.sms_state", {"state": "pending"}),
        ("crash.sms_state", {"state": "sending"}),
        ("crash.call112_state", {"state": "dialing"}),
        ("crash.call112_state", {"state": "active"}),
        ("power.shutting_down", True),
    ])
    def test_releases_and_refuses(self, env, topic, value):
        env.knob.set("bass")
        env.bus.publish(topic, value)
        assert env.knob.state()["target"] is None
        env.evdev(KEY_VOLUMEUP)
        assert env.volume == ["+"]
        # ...and no new lease while it lasts.
        assert env.knob.set("bass") is False

    @pytest.mark.parametrize("topic, value", [
        ("bt.call_state", "idle"),
        ("crash.sms_state", {"state": "idle"}),
        ("crash.sms_state", {"state": "sent"}),
        ("crash.call112_state", {"state": "ended"}),
        ("power.shutting_down", False),
    ])
    def test_harmless_states_keep_lease(self, env, topic, value):
        env.knob.set("bass")
        env.bus.publish(topic, value)
        assert env.knob.state()["target"] == "bass"

    def test_call_ends_then_lease_allowed_again(self, env):
        env.bus.publish("bt.call_state", "active")
        assert env.knob.set("bass") is False
        env.bus.publish("bt.call_state", "idle")
        assert env.knob.set("bass") is True


# ── dispatcher regression ────────────────────────────────────────────────

class TestDispatcherGate:
    def test_without_knob_focus_volume_unchanged(self):
        bus = EventBus()
        disp = ActionDispatcher(bus)
        got = []
        bus.subscribe("input.volume_up", lambda t, v, ts: got.append(v))
        assert disp.dispatch_keycode(KEY_VOLUMEUP)
        assert disp.dispatch_keyname("+")
        assert got == [True, True]

    def test_inactive_knob_focus_passes_volume(self, env):
        assert env.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev")
        assert env.disp.dispatch_keyname("-", "browser")
        assert env.volume == ["+", "-"]

    def test_broken_knob_focus_never_blocks_volume(self):
        bus = EventBus()
        knob = MagicMock()
        knob.active.side_effect = RuntimeError("x")
        disp = ActionDispatcher(bus, knob_focus=knob)
        got = []
        bus.subscribe("input.volume_down", lambda t, v, ts: got.append(v))
        assert disp.dispatch_keycode(KEY_VOLUMEDOWN)
        assert got == [True]

    def test_both_sources_gated(self, env):
        env.knob.set("balance")
        assert env.disp.dispatch_keycode(KEY_VOLUMEUP, "evdev") is True
        assert env.disp.dispatch_keyname("+", "browser") is True
        assert env.volume == []

    def test_remote_client_keys_never_knob_steps(self, env):
        # A phone on the AP: its VOL keys stay volume keys even while the
        # kiosk holds a lease (HID present or not), and they do not take
        # part in the echo filter.
        for prefer in (True, False):
            env.prefer = prefer
            env.volume.clear()
            env.knob.set("bass")
            before = env.knob.state()["steps"]
            env.remote("+")
            env.remote("audiovolumedown")
            assert env.knob.state()["steps"] == before
            assert env.volume == ["+", "-"]
        # ...and a kiosk detent right after a remote key still counts.
        env.prefer = False
        env.remote("+")
        env.browser("+")
        assert env.knob.state()["steps"] == 1

    def test_remote_without_lease_is_plain_volume(self, env):
        env.remote("+")
        assert env.volume == ["+"]

    def test_volume_controller_untouched_while_focused(self, env):
        from src.audio.volume import VolumeController
        pw = MagicMock()
        vol = VolumeController(pw, env.bus, initial_volume=40)
        env.knob.set("eq5")
        for _ in range(6):
            env.clock.advance(0.15)
            env.evdev(KEY_VOLUMEUP)
            env.browser("+")
        assert vol.volume == 40
        assert env.knob.state()["steps"] == 6
        env.knob.release()
        env.evdev(KEY_VOLUMEUP)
        assert vol.volume > 40

    def test_start_input_wires_knob_focus(self, monkeypatch):
        from src.input import bt_remote
        from src.core.config import BCMConfig

        class _Dummy:
            available = False
            listening = False

            def __init__(self, *a, **kw):
                pass

            def start(self):
                pass
        monkeypatch.setattr(bt_remote, "ArduinoHidListener", _Dummy)
        monkeypatch.setattr(bt_remote, "ArduinoSerialListener", _Dummy)
        monkeypatch.setattr(bt_remote, "BTRemoteListener", _Dummy)
        monkeypatch.setattr(bt_remote, "VoiceAAHandler", _Dummy)
        bus = EventBus()
        bt_remote.start_input(BCMConfig(platform_override="x86"), bus)
        internals = bus.get_last("input._internals")[0]
        knob = internals["knob_focus"]
        assert isinstance(knob, KnobFocus)
        assert internals["dispatcher"].knob_focus is knob
        # No Arduino listening: the kiosk's copy counts.
        knob.set("bass")
        bus.publish("input.raw_keyname", "+")
        assert knob.state()["steps"] == 1


# ── web_viewer: /ws/input message and payload ────────────────────────────

@pytest.fixture
def web():
    from src.core.config import BCMConfig
    from src.dashboard.web_viewer import WebViewer
    e = Env()
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=e.bus,
                       config=BCMConfig(platform_override="x86"))
    e.bus.publish("input._internals", {"knob_focus": e.knob})
    return SimpleNamespace(env=e, viewer=viewer)


class TestWebViewer:
    def _msg(self, target):
        return json.dumps({"type": "knob_focus", "target": target})

    def test_loopback_sets_lease(self, web):
        v = web.viewer
        assert v._handle_input_message(self._msg("treble"), "k", local=True) is True
        assert web.env.knob.state()["target"] == "treble"

    def test_remote_client_refused(self, web):
        v = web.viewer
        assert v._handle_input_message(self._msg("treble"), "n", local=False) is False
        assert web.env.knob.state()["target"] is None
        # ...and cannot release the kiosk's lease either.
        v._handle_input_message(self._msg("bass"), "k", local=True)
        assert v._handle_input_message(self._msg(None), "n", local=False) is False
        assert web.env.knob.state()["target"] == "bass"

    @pytest.mark.parametrize("target", [123, "volume", "eq11", "x" * 4000, ["bass"], True])
    def test_bad_target_dropped(self, web, target):
        assert web.viewer._handle_input_message(
            {"type": "knob_focus", "target": target}, "k", local=True) is False
        assert web.env.knob.state()["target"] is None

    def test_null_releases_own_lease_only(self, web):
        v = web.viewer
        v._handle_input_message(self._msg("bass"), "k1", local=True)
        v._handle_input_message(self._msg(None), "k2", local=True)
        assert web.env.knob.state()["target"] == "bass"
        assert v._handle_input_message(self._msg(None), "k1", local=True) is True
        assert web.env.knob.state()["target"] is None

    def test_no_input_module(self):
        from src.dashboard.web_viewer import WebViewer
        v = WebViewer(event_bus=EventBus())
        assert v._handle_input_message(
            {"type": "knob_focus", "target": "bass"}, "k", local=True) is False
        assert v._get_dashboard_data()["knob_focus"] == {"target": None, "seq": 0, "steps": 0,
                                                         "ttl_ms": 5000}

    def test_payload_counter_and_expiry(self, web):
        v, e = web.viewer, web.env
        v._handle_input_message(self._msg("eq2"), "k", local=True)
        for _ in range(3):
            e.clock.advance(0.15)
            e.evdev(KEY_VOLUMEUP)
        assert v._get_dashboard_data()["knob_focus"] == {"target": "eq2", "seq": 1, "steps": 3,
                                                         "ttl_ms": 5000}
        # Not edge-triggered: the next frame still carries the same counter.
        assert v._get_dashboard_data()["knob_focus"]["steps"] == 3
        e.clock.advance(5.1)
        assert v._get_dashboard_data()["knob_focus"]["target"] is None

    def test_payload_ttl_follows_config(self, web):
        from src.dashboard.web_viewer import _knob_ttl_ms
        web.env.knob._ttl = 12.0
        assert web.viewer._get_dashboard_data()["knob_focus"]["ttl_ms"] == 12000
        for bad, want in ((None, 5000), ("7", 5000), (True, 5000), (float("nan"), 5000),
                          (0.2, 1000), (99, 30000), (2.5, 2500)):
            assert _knob_ttl_ms(bad) == want, bad

    def test_remote_keydown_does_not_move_kiosk_slider(self, web):
        v, e = web.viewer, web.env
        e.prefer = False                       # no HID: the kiosk copy counts
        v._handle_input_message(self._msg("bass"), "k", local=True)
        key = json.dumps({"type": "keydown", "key": "AudioVolumeUp"})
        assert v._handle_input_message(key, "phone", local=False) is True
        assert e.knob.state()["steps"] == 0
        assert e.volume == ["+"]
        e.clock.advance(0.5)
        assert v._handle_input_message(key, "k", local=True) is True
        assert e.knob.state()["steps"] == 1
        assert e.volume == ["+"]

    def test_socket_close_releases(self, web):
        v = web.viewer
        v._running = True

        class _WS:
            def __init__(self):
                self.n = 0

            def receive(self, timeout=None):
                self.n += 1
                if self.n == 1:
                    return json.dumps({"type": "knob_focus", "target": "fader"})
                raise ConnectionError("closed")
        ws = _WS()
        holder = {}
        orig = v._handle_input_message

        def spy(msg, client_key=None, local=False):
            r = orig(msg, client_key, local=local)
            holder["target"] = web.env.knob.state()["target"]
            return r
        v._handle_input_message = spy
        v._serve_input_ws(ws, local=True)
        assert holder["target"] == "fader"       # held while connected
        assert web.env.knob.state()["target"] is None
