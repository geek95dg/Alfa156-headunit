"""Pro Micro keys: every evdev node is read, one press = one action.

Regression (2026-12-16): the Pro Micro shows up as several input nodes
(Keyboard + Consumer Control …). arduino_hid opened only the first one in
/dev/input order; when that was the keyboard node, NEXT/PREV never reached
evdev and only worked while Chromium had focus (after a tap on the screen).
"""

from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.input import action_dispatch as ad
from src.input import arduino_hid


class _FakeDev:
    def __init__(self, path, name, vendor=0x2341, keys=True):
        self.path, self.name = path, name
        self.info = SimpleNamespace(vendor=vendor)
        self._keys = keys
        self.closed = False

    def capabilities(self):
        return {1: [163]} if self._keys else {3: [0]}

    def close(self):
        self.closed = True


@pytest.fixture
def fake_evdev(monkeypatch):
    devs = {
        "/dev/input/event7": _FakeDev("/dev/input/event7", "Arduino LLC Arduino Leonardo Consumer Control"),
        "/dev/input/event3": _FakeDev("/dev/input/event3", "AT Translated Set 2 keyboard", vendor=0x1),
        "/dev/input/event5": _FakeDev("/dev/input/event5", "Arduino LLC Arduino Leonardo Keyboard"),
        "/dev/input/event6": _FakeDev("/dev/input/event6", "Arduino LLC Arduino Leonardo Mouse", keys=False),
    }
    fake = SimpleNamespace(list_devices=lambda: list(devs), InputDevice=lambda p: devs[p])
    monkeypatch.setattr(arduino_hid, "_EVDEV_AVAILABLE", True)
    monkeypatch.setattr(arduino_hid, "evdev", fake, raising=False)
    monkeypatch.setattr(arduino_hid, "ecodes", SimpleNamespace(EV_KEY=1), raising=False)
    return devs


def test_all_arduino_key_nodes_are_found(fake_evdev):
    found = arduino_hid.find_arduino_devices()
    assert [d.path for d in found] == ["/dev/input/event5", "/dev/input/event7"]
    # Not ours / no keys: closed again at once.
    assert fake_evdev["/dev/input/event3"].closed
    assert fake_evdev["/dev/input/event6"].closed


def test_listener_reports_every_node(fake_evdev):
    listener = arduino_hid.ArduinoHidListener(EventBus())
    assert listener.available
    assert "Consumer Control" in listener.device_name and "Keyboard" in listener.device_name


def test_lost_board_is_reopened(fake_evdev, monkeypatch):
    """After a suspend / USB glitch the nodes come back: keys must too."""
    import queue
    import time

    def readable(dev):
        dev.q = queue.Queue()

        def read_loop():
            while True:
                ev = dev.q.get()
                if ev is None:
                    raise OSError("No such device")
                yield ev
        dev.read_loop = read_loop
        return dev

    def until(cond):
        end = time.monotonic() + 5
        while not cond() and time.monotonic() < end:
            time.sleep(0.01)
        assert cond()

    key = SimpleNamespace(type=1, code=163, value=1)
    fake_evdev.pop("/dev/input/event3")
    fake_evdev.pop("/dev/input/event6")
    old = [readable(d) for d in fake_evdev.values()]
    monkeypatch.setattr(arduino_hid, "RESCAN_MIN_S", 0.02)
    bus, seen = EventBus(), []
    bus.subscribe("input.raw_keycode", lambda t, v, ts: seen.append(v))
    listener = arduino_hid.ArduinoHidListener(bus)
    listener.start()
    try:
        assert listener.listening
        fake_evdev.clear()
        for d in old:
            d.q.put(None)
        until(lambda: not listener.listening and all(d.closed for d in old))
        # Back, one node after the other, on the SAME path as before.
        kbd = readable(_FakeDev("/dev/input/event5", "Arduino Leonardo Keyboard"))
        fake_evdev[kbd.path] = kbd
        until(lambda: listener.listening)
        media = readable(_FakeDev("/dev/input/event9", "Arduino Leonardo Consumer Control"))
        media.q.put(key)
        fake_evdev[media.path] = media
        until(lambda: seen == [163])
        assert len(listener._threads) == 2
    finally:
        listener._running = False
        for d in list(fake_evdev.values()):
            d.q.put(None)
        listener.stop()


class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def _dispatcher():
    bus = EventBus()
    clock = _Clock()
    seen = []
    bus.subscribe("input.next_track", lambda *a: seen.append("next"))
    bus.subscribe("input.mute", lambda *a: seen.append("mute"))
    d = ad.ActionDispatcher(bus, echo_filter=ad.KeyEchoFilter(clock=clock))
    return d, clock, seen


def _wait(seen, n):
    import time
    for _ in range(100):
        if len(seen) >= n:
            return
        time.sleep(0.01)


class TestKeyEcho:
    def test_evdev_and_browser_copy_count_once(self):
        d, clock, seen = _dispatcher()
        assert d.dispatch_keycode(ad.KEY_NEXTSONG, "evdev")
        clock.t += 0.2
        assert d.dispatch_keyname("n", "browser")   # consumed as the echo
        clock.t += 0.2
        d.dispatch_keycode(ad.KEY_MUTE, "browser")
        clock.t += 0.1
        d.dispatch_keycode(ad.KEY_MUTE, "evdev")    # browser came first
        _wait(seen, 2)
        assert seen == ["next", "mute"]

    def test_fast_double_press_from_one_source_counts_twice(self):
        d, clock, seen = _dispatcher()
        d.dispatch_keycode(ad.KEY_NEXTSONG, "evdev")
        clock.t += 0.1
        d.dispatch_keycode(ad.KEY_NEXTSONG, "evdev")
        clock.t += 0.1
        d.dispatch_keyname("n", "browser")
        d.dispatch_keyname("n", "browser")
        _wait(seen, 2)
        assert seen == ["next", "next"]

    def test_browser_alone_and_late_copies_count(self):
        d, clock, seen = _dispatcher()
        d.dispatch_keyname("n", "browser")          # bench keyboard, no HID
        clock.t += ad.KEY_ECHO_WINDOW_S + 0.1
        d.dispatch_keycode(ad.KEY_NEXTSONG, "evdev")
        _wait(seen, 2)
        assert seen == ["next", "next"]

    def test_remote_keys_never_filtered(self):
        f = ad.KeyEchoFilter(clock=_Clock())
        assert f.counts(ad.KEY_NEXTSONG, "evdev")
        assert f.counts(ad.KEY_NEXTSONG, "remote")
        assert not f.counts(ad.KEY_NEXTSONG, "browser")
