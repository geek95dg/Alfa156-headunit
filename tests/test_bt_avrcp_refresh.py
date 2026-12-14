"""A1 now-playing: AVRCP track re-read and poll (src/multimedia/bluetooth.py).

Regression: the A1 media keys worked (direct MediaPlayer1 method calls) but
the title/artist stayed old — the track only came from PropertiesChanged
signals. Now a transport command re-reads the track, and _monitor_loop polls
it every ``bluetooth.avrcp_poll_s``. dbus-python is not in the test venv, so
a fake ``dbus`` module stands in for BlueZ.
"""

import logging
import sys
import types

import pytest

from src.core.event_bus import EventBus
from src.multimedia import bluetooth as bt
from src.multimedia.bluetooth import BluetoothManager

ADDR = "AA:BB:CC:DD:EE:01"
DEV = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01"
OTHER_DEV = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_02"


class _Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


def _player(title, artist="Artist", status="playing", position=0):
    return {"org.bluez.MediaPlayer1": {
        "Track": {"Title": title, "Artist": artist, "Album": "", "Duration": 1000},
        "Status": status,
        "Position": position,
    }}


class _FakeBlueZ:
    """Holds the managed objects and records method calls on players."""

    def __init__(self, objects):
        self.objects = objects
        self.calls = []

    def module(self):
        fake = self
        mod = types.ModuleType("dbus")

        class Bus:
            def get_object(self, service, path):
                return path

        class Interface:
            def __init__(self, obj, iface):
                self.obj, self.iface = obj, iface

            def __getattr__(self, method):
                def call(*args, **kwargs):
                    if method == "GetManagedObjects":
                        return fake.objects
                    fake.calls.append((self.obj, method))
                    return None
                return call

        mod.SystemBus = Bus
        mod.Interface = Interface
        return mod


@pytest.fixture
def env(monkeypatch):
    def make(objects, cfg=None, connected=True):
        fake = _FakeBlueZ(objects)
        monkeypatch.setitem(sys.modules, "dbus", fake.module())
        monkeypatch.setattr(bt, "HAS_DBUS", True)
        bus = EventBus()
        titles = []
        bus.subscribe("bt.media_title", lambda t, v, ts: titles.append(v))
        mgr = BluetoothManager(_Cfg(cfg or {}), bus)
        if connected:
            mgr._connected_device = {"address": ADDR, "name": "Phone"}
        # Run the post-command re-reads synchronously instead of on timers.
        monkeypatch.setattr(mgr, "_schedule_media_refresh",
                            lambda: mgr._refresh_media_from_bus("command"))
        return mgr, fake, bus, titles
    return make


def _last(bus, topic):
    entry = bus.get_last(topic)
    return entry[0] if entry else None


class TestCommandReRead:
    def test_next_publishes_new_title_without_signal(self, env, monkeypatch):
        mgr, fake, bus, titles = env({DEV + "/player0": _player("Song A")})
        mgr._refresh_media_from_bus("seed")
        assert _last(bus, "bt.media_title") == "Song A"

        # The phone skips; BlueZ's Track property changes, but no
        # PropertiesChanged signal reaches BCM.
        fake.objects = {DEV + "/player0": _player("Song B", artist="Artist B")}
        mgr._avrcp_control("next")

        assert (DEV + "/player0", "Next") in fake.calls
        assert _last(bus, "bt.media_title") == "Song B"
        assert _last(bus, "bt.media_artist") == "Artist B"

    def test_failed_command_schedules_no_refresh(self, env, monkeypatch):
        mgr, fake, bus, titles = env({})
        called = []
        monkeypatch.setattr(mgr, "_schedule_media_refresh", lambda: called.append(1))
        mgr._avrcp_control("next")             # no player at all
        assert called == []

    def test_real_timers_are_daemon(self, monkeypatch):
        started = []

        class _Timer:
            def __init__(self, delay, fn, args=()):
                self.delay = delay
                self.daemon = False

            def start(self):
                started.append((self.delay, self.daemon))

        monkeypatch.setattr(bt.threading, "Timer", _Timer)
        BluetoothManager(_Cfg(), EventBus())._schedule_media_refresh()
        assert [d for d, _ in started] == list(BluetoothManager._AVRCP_REFRESH_DELAYS_S)
        assert all(daemon for _, daemon in started)


class TestPoll:
    def test_publishes_only_on_change(self, env):
        mgr, fake, bus, titles = env({DEV + "/player0": _player("Song A")})
        mgr._refresh_media_from_bus("poll")
        mgr._refresh_media_from_bus("poll")
        assert titles == ["Song A"]
        fake.objects = {DEV + "/player0": _player("Song B")}
        mgr._refresh_media_from_bus("poll")
        mgr._refresh_media_from_bus("poll")
        assert titles == ["Song A", "Song B"]

    def test_status_change_alone_is_published(self, env):
        mgr, fake, bus, titles = env({DEV + "/player0": _player("Song A")})
        mgr._refresh_media_from_bus("poll")
        fake.objects = {DEV + "/player0": _player("Song A", status="paused")}
        mgr._refresh_media_from_bus("poll")
        assert _last(bus, "bt.media_playing") is False
        assert titles == ["Song A"]

    def test_picks_connected_phones_player(self, env):
        mgr, fake, bus, titles = env({
            OTHER_DEV + "/player0": _player("Other phone"),
            DEV + "/player0": _player("Our phone"),
        })
        mgr._refresh_media_from_bus("poll")
        assert _last(bus, "bt.media_title") == "Our phone"
        mgr._avrcp_control("next")
        assert (DEV + "/player0", "Next") in fake.calls
        assert not any(obj.startswith(OTHER_DEV) for obj, _ in fake.calls)

    def test_prefers_player_named_by_media_control(self, env):
        objects = {
            DEV + "/player0": _player("Old app"),
            DEV + "/player1": _player("Active app"),
            DEV: {"org.bluez.MediaControl1": {"Player": DEV + "/player1"}},
        }
        mgr, fake, bus, titles = env(objects)
        mgr._refresh_media_from_bus("poll")
        assert _last(bus, "bt.media_title") == "Active app"

    def test_rate_limited_and_configurable(self, env, monkeypatch):
        mgr, fake, bus, titles = env({DEV + "/player0": _player("Song A")},
                                     cfg={"bluetooth.avrcp_poll_s": 5})
        reads = []
        monkeypatch.setattr(mgr, "_refresh_media_from_bus", lambda r="poll": reads.append(r))
        clock = [1000.0]
        monkeypatch.setattr(bt.time, "monotonic", lambda: clock[0])
        mgr._maybe_poll_media_player()
        mgr._maybe_poll_media_player()          # same instant: skipped
        clock[0] += 5.1
        mgr._maybe_poll_media_player()
        assert reads == ["poll", "poll"]

    def test_zero_turns_poll_off(self, env, monkeypatch):
        mgr, fake, bus, titles = env({DEV + "/player0": _player("Song A")},
                                     cfg={"bluetooth.avrcp_poll_s": 0})
        mgr._maybe_poll_media_player()
        assert titles == []

    def test_bad_config_falls_back_to_default(self, env):
        mgr, *_ = env({}, cfg={"bluetooth.avrcp_poll_s": "abc"})
        assert mgr._media_poll_interval() == BluetoothManager._AVRCP_POLL_DEFAULT_S

    def test_no_dbus_is_a_no_op(self, monkeypatch):
        monkeypatch.setattr(bt, "HAS_DBUS", False)
        mgr = BluetoothManager(_Cfg(), EventBus())
        mgr._refresh_media_from_bus("poll")    # must not raise
        mgr._maybe_poll_media_player()

    def test_dbus_error_never_raises(self, env, monkeypatch):
        mgr, fake, bus, titles = env({})
        fake.objects = None                    # .items() on None → AttributeError
        mgr._refresh_media_from_bus("poll")
        assert titles == []


class TestPathFilter:
    def test_other_devices_player_is_ignored(self, env):
        mgr, *_ = env({})
        assert mgr._media_path_is_ours(DEV + "/player0")
        assert not mgr._media_path_is_ours(OTHER_DEV + "/player0")

    def test_unknown_device_accepts_any(self, env):
        mgr, *_ = env({}, connected=False)
        assert mgr._media_path_is_ours(OTHER_DEV + "/player0")


class TestMonitorFailureVisible:
    def test_monitor_failure_logged_as_warning(self, monkeypatch, caplog):
        # HAS_DBUS says yes, but the imports inside the thread fail
        # (no dbus-python / gi in the test venv).
        monkeypatch.setattr(bt, "HAS_DBUS", True)
        monkeypatch.setitem(sys.modules, "dbus", None)

        class _SyncThread:
            def __init__(self, target, daemon=None, name=None):
                self.target = target

            def start(self):
                self.target()

        monkeypatch.setattr(bt.threading, "Thread", _SyncThread)
        mgr = BluetoothManager(_Cfg(), EventBus())
        with caplog.at_level(logging.WARNING, logger="bcm.multimedia.bluetooth"):
            mgr._start_media_monitor()
        assert any("AVRCP media monitor failed" in r.message
                   and r.levelno == logging.WARNING for r in caplog.records)
