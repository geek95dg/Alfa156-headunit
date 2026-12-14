"""Bluetooth phone volume: full-level A2DP input + phone slider → master volume.

* src/audio/pipewire_ctrl.py: after linking a bluez_input A2DP source, its
  node volume is pinned to 1.0 — but only when PipeWire no longer treats it
  as AVRCP hardware volume (52-bcm-bt-volume.conf), else 1.0 would be sent
  to the phone as SetAbsoluteVolume 127.
* src/multimedia/bluetooth.py: MediaTransport1.Volume → ``bt.phone_volume``.
* src/audio/volume.py: ``bt.phone_volume`` → master volume (one way).

No PipeWire, WirePlumber or BlueZ is touched: _run_cmd and dbus are fakes.
"""

import json
import logging
import re
import sys
import types
from pathlib import Path

import pytest

from src.audio import pipewire_ctrl as pc
from src.audio import volume as vol_mod
from src.audio.volume import VolumeController, phone_volume_to_percent
from src.core.event_bus import EventBus
from src.multimedia import bluetooth as bt
from src.multimedia.bluetooth import BluetoothManager

REPO = Path(__file__).resolve().parent.parent
DROPIN = REPO / "config" / "wireplumber" / "wireplumber.conf.d" / "52-bcm-bt-volume.conf"
ADDR = "AA:BB:CC:DD:EE:01"
DEV = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01"
OTHER = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_02"
A2DP_SNK = "0000110b-0000-1000-8000-00805f9b34fb"
SINK = "alsa_output.usb-Generic_USB_Audio-00.analog-stereo"


class Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


# ─── PipeWire: unity pin ────────────────────────────────────────────────────

SRC = {"id": "77", "name": "bluez_input.AA_BB.2",
       "props": {"api.bluez5.profile": "a2dp-source", "device.id": 60,
                 "card.profile.device": 2}}


def _device(hw_roles=None, route_props=None, route_device=2):
    props = {"device.api": "bluez5", "media.class": "Audio/Device"}
    if hw_roles is not None:
        props["bluez5.hw-volume"] = hw_roles
    route = {"index": 0, "direction": "Input", "device": route_device,
             "props": route_props or {"mute": False, "channelVolumes": [0.4, 0.4]}}
    return {"id": 60, "info": {"props": props, "params": {"Route": [route]}}}


DROPIN_ROLES = '["hfp_hf", "hsp_hs", "hfp_ag", "hsp_ag", "bap_sink", "bap_source"]'


class _Cmds:
    def __init__(self, dump):
        self.dump = dump
        self.calls = []

    def __call__(self, cmd, timeout=5.0):
        self.calls.append(list(cmd))
        if cmd[0] == "pw-dump":
            return 0, json.dumps(self.dump), ""
        return 0, "", ""

    @property
    def set_volume(self):
        return [c for c in self.calls if c[:2] == ["wpctl", "set-volume"]]


@pytest.fixture
def ctrl_with(monkeypatch):
    def make(dump, cfg=None):
        cmds = _Cmds(dump)
        monkeypatch.setattr(pc, "_run_cmd", cmds)
        ctrl = pc.PipeWireController(Cfg(cfg or {}), EventBus())
        return ctrl, cmds
    return make


class TestHwVolumeDetection:
    def test_dropin_applied_is_software_volume(self):
        assert pc.bt_input_hw_volume([_device(DROPIN_ROLES)], SRC) is False

    def test_no_property_means_pipewire_default_hw_volume(self):
        assert pc.bt_input_hw_volume([_device(None)], SRC) is True

    def test_role_listed_means_hw_volume(self):
        assert pc.bt_input_hw_volume([_device("[ hfp_ag a2dp_source ]")], SRC) is True

    def test_route_volume_step_means_hw_volume(self):
        # Rule in the props but the phone connected before WirePlumber was
        # restarted: the transport volume is still hardware.
        dev = _device(DROPIN_ROLES, {"channelVolumes": [1.0], "volumeStep": 0.0078})
        assert pc.bt_input_hw_volume([dev], SRC) is True

    def test_volume_step_of_another_route_is_ignored(self):
        dev = _device(DROPIN_ROLES, {"volumeStep": 0.0667}, route_device=0)  # SCO route
        assert pc.bt_input_hw_volume([dev], SRC) is False

    def test_unknown_device(self):
        assert pc.bt_input_hw_volume([], SRC) is None
        assert pc.bt_input_hw_volume([_device(DROPIN_ROLES)], {"props": {}}) is None


class TestUnityPin:
    def test_pinned_after_link(self, ctrl_with, monkeypatch):
        ctrl, cmds = ctrl_with([_device(DROPIN_ROLES)])
        ctrl._hw_sink = SINK
        monkeypatch.setattr(ctrl, "_list_source_nodes", lambda: [SRC])
        linked = []
        monkeypatch.setattr(ctrl, "_link_stereo", lambda s, t: linked.append(s))
        ctrl._link_bt_sources()
        assert linked == [SRC["name"]]
        assert cmds.set_volume == [["wpctl", "set-volume", "77", "1.0"]]
        assert ctrl.bt_input_hw_volume is False

    def test_hw_volume_on_skips_and_warns_once(self, ctrl_with, caplog):
        ctrl, cmds = ctrl_with([_device(None)])
        with caplog.at_level(logging.WARNING, logger="bcm.audio.pipewire"):
            ctrl._pin_bt_input_unity(SRC)
            ctrl._pin_bt_input_unity(SRC)
        assert cmds.set_volume == []
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "setup-x86.sh" in warnings[0].getMessage()
        assert ctrl.bt_input_hw_volume is True

    def test_unknown_device_skips(self, ctrl_with):
        ctrl, cmds = ctrl_with([])
        ctrl._pin_bt_input_unity(SRC)
        assert cmds.set_volume == []

    def test_disabled_flag(self, ctrl_with):
        ctrl, cmds = ctrl_with([_device(DROPIN_ROLES)], {"audio.bt_input_unity": False})
        ctrl._pin_bt_input_unity(SRC)
        assert cmds.set_volume == []
        assert ctrl.bt_input_hw_volume is False     # still detected for the sync

    def test_never_raises(self, ctrl_with, monkeypatch):
        ctrl, _ = ctrl_with([])

        def boom(*a, **k):
            raise RuntimeError("pw-dump exploded")
        monkeypatch.setattr(pc, "_run_cmd", boom)
        ctrl._pin_bt_input_unity(SRC)               # no exception


# ─── BlueZ: MediaTransport1.Volume → bt.phone_volume ───────────────────────

@pytest.fixture
def mgr(monkeypatch):
    monkeypatch.setattr(bt, "HAS_DBUS", False)       # no real D-Bus anywhere
    bus = EventBus()
    seen = []
    bus.subscribe("bt.phone_volume", lambda t, v, ts: seen.append(v))
    m = BluetoothManager(Cfg(), bus)
    m._connected_device = {"address": ADDR, "name": "Phone"}
    return m, seen


class TestTransportVolume:
    def test_first_value_is_initial_then_changes(self, mgr):
        m, seen = mgr
        m._on_transport_volume(DEV + "/sep1/fd0", 90, A2DP_SNK)
        m._on_transport_volume(DEV + "/sep1/fd0", 64)
        assert seen == [{"volume": 90, "address": ADDR, "initial": True},
                        {"volume": 64, "address": ADDR, "initial": False}]

    def test_identical_values_deduped(self, mgr):
        m, seen = mgr
        for v in (50, 50, 50, 51, 51):
            m._on_transport_volume(DEV + "/fd0", v)
        assert [s["volume"] for s in seen] == [50, 51]

    def test_other_device_and_non_a2dp_ignored(self, mgr):
        m, seen = mgr
        m._on_transport_volume(OTHER + "/fd0", 30)
        m._on_transport_volume(DEV + "/fd1", 30, "00001850-0000-1000-8000-00805f9b34fb")
        assert seen == []

    @pytest.mark.parametrize("bad", [None, True, -1, 128, "x", 3.5j])
    def test_garbage_swallowed(self, mgr, bad):
        m, seen = mgr
        m._on_transport_volume(DEV + "/fd0", bad)   # never raises
        assert seen == []

    def test_publish_failure_swallowed(self, mgr, monkeypatch):
        m, _ = mgr

        def boom(*a, **k):
            raise RuntimeError("subscriber broke")
        monkeypatch.setattr(m._event_bus, "publish", boom)
        m._on_transport_volume(DEV + "/fd0", 10)    # never raises

    def test_seed_from_managed_objects(self, mgr, monkeypatch):
        m, seen = mgr
        objects = {
            DEV + "/sep1/fd3": {"org.bluez.MediaTransport1":
                                {"UUID": A2DP_SNK, "Volume": 40, "State": "active"}},
            DEV + "/player0": {"org.bluez.MediaPlayer1": {}},
        }
        mod = types.ModuleType("dbus")

        class Bus:
            def get_object(self, service, path):
                return path

        class Interface:
            def __init__(self, obj, iface):
                pass

            def GetManagedObjects(self, timeout=None):
                return objects
        mod.SystemBus, mod.Interface = Bus, Interface
        monkeypatch.setitem(sys.modules, "dbus", mod)
        monkeypatch.setattr(bt, "HAS_DBUS", True)
        m._refresh_transport_volume()
        m._refresh_transport_volume()               # same value again: deduped
        assert seen == [{"volume": 40, "address": ADDR, "initial": True}]


# ─── VolumeController: bt.phone_volume → master volume ────────────────────

class FakePw:
    def __init__(self, hw=False):
        self.levels = []
        self.bt_input_hw_volume = hw

    def set_volume(self, v):
        self.levels.append(v)

    def set_mute(self, m):
        pass


def _vc(cfg=None, initial=30, hw=False):
    bus = EventBus()
    pw = FakePw(hw)
    vc = VolumeController(pw, bus, initial_volume=initial,
                          config=Cfg(cfg if cfg is not None else {"audio.startup_volume_max": 45}))
    vc._phone_spawn = lambda fn: fn()               # synchronous worker
    vc._phone_sleep = lambda s: None
    return vc, bus, pw


class TestPhoneVolumeSync:
    @pytest.mark.parametrize("raw, pct", [(0, 0), (64, 50), (127, 100), (1, 1), (126, 99)])
    def test_mapping(self, raw, pct):
        assert phone_volume_to_percent(raw) == pct

    @pytest.mark.parametrize("bad", [None, True, -1, 128, 50.0, "64"])
    def test_mapping_rejects(self, bad):
        assert phone_volume_to_percent(bad) is None

    @pytest.mark.parametrize("raw, pct", [(0, 0), (64, 50), (127, 100)])
    def test_slider_sets_master_volume(self, raw, pct):
        vc, bus, pw = _vc(initial=30)
        bus.publish("bt.phone_volume", {"volume": raw, "address": ADDR, "initial": False})
        assert vc.volume == pct
        assert bus.get_last("audio.volume")[0] == pct   # UI/OSD path

    def test_connect_value_never_applied(self):
        """Value at connect / stream reopen: neither blast (127) nor mute (0)."""
        vc, bus, pw = _vc(initial=30)
        bus.publish("bt.phone_volume", {"volume": 127, "initial": True})
        assert vc.volume == 30
        bus.publish("bt.phone_volume", {"volume": 0, "initial": True})
        assert vc.volume == 30
        bus.publish("bt.phone_volume", {"volume": 50, "initial": True})
        assert vc.volume == 30
        bus.publish("bt.phone_volume", {"volume": 127, "initial": False})  # user moved it
        assert vc.volume == 100

    def test_dedupe_does_not_touch_pipewire(self):
        vc, bus, pw = _vc(initial=30)
        before = len(pw.levels)
        for _ in range(3):
            bus.publish("bt.phone_volume", {"volume": 64, "initial": False})
        assert pw.levels[before:] == [50]

    def test_burst_coalesced_latest_wins(self):
        vc, bus, pw = _vc(initial=30)
        queued = []
        vc._phone_spawn = lambda fn: queued.append(fn)   # worker not run yet
        for raw in (10, 20, 30, 64):
            bus.publish("bt.phone_volume", {"volume": raw, "initial": False})
        assert len(queued) == 1                          # one worker for the burst
        before = len(pw.levels)
        queued[0]()
        assert pw.levels[before:] == [50]

    def test_disabled_flag(self):
        vc, bus, pw = _vc({"audio.bt_volume_sync": False}, initial=30)
        bus.publish("bt.phone_volume", {"volume": 64, "initial": False})
        assert vc.volume == 30

    def test_ignored_while_input_is_hw_volume(self):
        vc, bus, pw = _vc(initial=30, hw=True)
        bus.publish("bt.phone_volume", {"volume": 64, "initial": False})
        assert vc.volume == 30

    @pytest.mark.parametrize("bad", [None, 64, {"volume": "x"}, {"volume": 300}, {}])
    def test_garbage_ignored(self, bad):
        vc, bus, pw = _vc(initial=30)
        bus.publish("bt.phone_volume", bad)
        assert vc.volume == 30

    def test_apply_failure_swallowed(self, monkeypatch):
        vc, bus, pw = _vc(initial=30)

        def boom(v):
            raise RuntimeError("wpctl gone")
        monkeypatch.setattr(pw, "set_volume", boom)
        bus.publish("bt.phone_volume", {"volume": 64, "initial": False})
        assert vc._phone_busy is False                   # worker finished cleanly

    def test_never_echoes_to_phone(self):
        # The knob path publishes nothing for the phone (one-way sync).
        vc, bus, pw = _vc(initial=30)
        seen = []
        bus.subscribe("bt.phone_volume", lambda t, v, ts: seen.append(v))
        vc.set_volume(60)
        assert seen == []

    def test_min_interval_constant_is_small(self):
        assert 0 < vol_mod.PHONE_VOLUME_MIN_INTERVAL_S <= 0.25


# ─── Drop-in + install ─────────────────────────────────────────────────────

class TestDropIn:
    text = DROPIN.read_text(encoding="utf-8")

    def _code(self):
        return "\n".join(l.split("#", 1)[0] for l in self.text.splitlines())

    def test_device_rule_without_a2dp_hw_volume(self):
        code = self._code()
        assert "monitor.bluez.rules" in code            # device prop, not monitor prop
        assert 'device.name = "~bluez_card.*"' in code
        roles = re.search(r"bluez5\.hw-volume\s*=\s*\[([^\]]*)\]", code).group(1).split()
        assert pc.BT_HW_VOLUME_ROLE not in roles and "a2dp_sink" not in roles
        assert {"hfp_ag", "hsp_ag"} <= set(roles)        # calls unchanged

    @pytest.mark.parametrize("name", ["setup-x86.sh", "apply-fixes.sh"])
    def test_installed_by_scripts(self, name):
        text = (REPO / "config" / "scripts" / name).read_text(encoding="utf-8")
        assert ('52-bcm-bt-volume.conf" \\\n'
                "    /etc/wireplumber/wireplumber.conf.d/52-bcm-bt-volume.conf") in text
        # next to the ofono drop-in, before the user audio services restart
        assert (text.index("51-bcm-hfp-ofono.conf\" \\")
                < text.index("52-bcm-bt-volume.conf\" \\")
                < text.index('systemctl --user -M "$BCM_USER@" restart wireplumber'))

    @pytest.mark.parametrize("name", ["bcm_config.yaml", "bcm_config_test.yaml"])
    def test_config_defaults(self, name):
        import yaml
        audio = yaml.safe_load((REPO / "config" / name).read_text(encoding="utf-8"))["audio"]
        assert audio["bt_input_unity"] is True and audio["bt_volume_sync"] is True
