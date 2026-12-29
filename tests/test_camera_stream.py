"""Shared MJPEG feed (src/camera/stream.py) and the endpoints' device rules."""

import threading
import time

import pytest

from src.camera import ahd_grabber, stream
from src.camera.ahd_grabber import AHDGrabber
from src.camera.camera_controller import CameraController
from src.core.event_bus import EventBus


class FakeCap:
    """Delivers numbered frames; ``broken`` = the camera was unplugged."""

    def __init__(self):
        self.n = 0
        self.broken = False
        self.released = False

    def read(self):
        time.sleep(0.005)
        if self.broken:
            return False, None
        self.n += 1
        return True, self.n

    def release(self):
        self.released = True


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(stream, "_encode", lambda f, flip=None: b"frame-%d" % f)
    monkeypatch.setattr(stream, "no_signal_jpeg", lambda: b"NOSIGNAL")
    monkeypatch.setattr(stream, "STALL_S", 0.1)
    monkeypatch.setattr(stream, "REOPEN_S", 0.02)
    monkeypatch.setattr(stream, "LINGER_S", 0.1)
    yield
    # Reader threads must end while the fake encoder is still in place.
    monkeypatch.setattr(stream, "LINGER_S", 0.0)
    _wait(lambda: not any(t.name == "camera-feed" for t in threading.enumerate()))


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timeout"
        time.sleep(0.005)


def _feed(caps):
    def opener(device, size):
        caps.append(FakeCap())
        return caps[-1]
    return stream.CameraFeed("/dev/video9", (1280, 720), opener)


def test_two_clients_share_one_open_device(fast):
    caps = []
    feed = _feed(caps)
    a, b = feed.frames(lambda: True), feed.frames(lambda: True)
    assert next(a).startswith(b"frame-") and next(b).startswith(b"frame-")
    assert len(caps) == 1
    a.close()
    assert next(b).startswith(b"frame-")        # the other one goes on
    b.close()
    _wait(lambda: caps[0].released)
    assert not feed.active


def test_quick_return_keeps_the_device_open_then_reopens(fast, monkeypatch):
    monkeypatch.setattr(stream, "LINGER_S", 0.5)
    caps = []
    feed = _feed(caps)
    for _ in range(2):                          # R → D → R
        g = feed.frames(lambda: True)
        next(g)
        g.close()
    assert len(caps) == 1
    _wait(lambda: caps[0].released)
    g = feed.frames(lambda: True)
    assert next(g).startswith(b"frame-") and len(caps) == 2
    g.close()


def test_lost_camera_shows_no_signal_and_comes_back(fast, monkeypatch):
    monkeypatch.setattr(stream, "REOPEN_S", 0.3)
    caps = []
    g = _feed(caps).frames(lambda: True)
    next(g)
    caps[0].broken = True
    got = [next(g) for _ in range(200) if len(caps) < 2]
    assert b"NOSIGNAL" in got                   # never the last good frame
    assert next(g).startswith(b"frame-")
    g.close()


def test_stops_with_the_server(fast):
    on = threading.Event()
    on.set()
    g = _feed([]).frames(on.is_set)
    next(g)
    on.clear()
    assert list(g) == []                        # ends instead of blocking


def test_role_device_never_substitutes(tmp_path, monkeypatch):
    cfg = {"camera.rear_device": "/dev/null", "camera.left_device": "/dev/no-such",
           "camera.front_device": "", "camera.right_device": "/dev/../etc/passwd"}
    assert stream.role_device(cfg, "rear") == "/dev/null"
    for role in ("left", "front", "right"):
        assert stream.role_device(cfg, role) is None
    assert stream.role_device(None, "rear") is None


@pytest.mark.parametrize("w,h,want", [(1920, 1080, (1920, 1080)), ("x", 720, (1280, 720)),
                                      (99999, 720, (1280, 720)), (None, None, (1280, 720))])
def test_frame_size(w, h, want):
    assert stream.frame_size({"camera.width": w, "camera.height": h}) == want


def test_flip_setting():
    for value, want in (("h", 1), ("v", 0), (180, -1), ("", None), ("x", None), (None, None)):
        assert stream.flip_code({"camera.rear_flip": value}, "rear") == want


# ── grabber and controller ─────────────────────────────────────────────────

@pytest.fixture
def one_usb_camera(tmp_path, monkeypatch):
    """/dev/video0 only, with a by-id style link to it."""
    link = tmp_path / "usb-AHD-video-index0"
    link.symlink_to("/dev/video0")
    monkeypatch.setattr(ahd_grabber, "list_video_devices", lambda: ["/dev/video0"])
    monkeypatch.setattr(ahd_grabber, "_probe_v4l2_device", lambda d: {"device": d})
    return str(link)


def test_stable_name_is_the_rear_camera_and_not_the_front(one_usb_camera):
    g = AHDGrabber({"camera.front_device": "", "camera.rear_device": one_usb_camera}, EventBus())
    assert g.rear_device == one_usb_camera
    assert not g.has_front                      # else the dashcam takes the device


def test_front_fallback_skips_a_device_in_use(one_usb_camera):
    g = AHDGrabber({"camera.front_device": "/dev/video7",
                    "camera.rear_device": one_usb_camera}, EventBus())
    assert g.has_rear and not g.has_front


def test_raw_reverse_signal_shows_the_rear_camera():
    """modules.power is off in the car: hal.reverse_gear has to be enough."""
    bus = EventBus()
    CameraController({}, bus, AHDGrabber({}, bus))
    seen = []
    bus.subscribe("camera.active_feed", lambda t, v, ts: seen.append(v))
    for value in (True, True, False):
        bus.publish("hal.reverse_gear", value)
    assert seen == ["rear", None]
