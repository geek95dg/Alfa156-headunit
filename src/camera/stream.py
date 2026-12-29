"""Shared live camera feed for the MJPEG endpoints.

A UVC grabber streams to ONE reader at a time, but two screens can ask for
the reverse camera at once (web_viewer.py and small_viewer.py), and a kiosk
page that reloads asks again before its old request ends. So each device
gets a single reader thread here and every request copies its latest JPEG.

What this does on purpose:

* **MJPG before the frame size.** USB 2.0 AHD adapters give 25-30 fps only as
  MJPG; the YUYV that OpenCV picks by default is about 5 fps at 1080p.
* **Latest frame only.** A slow client skips frames instead of queueing them:
  a delayed picture is worse than a jerky one while reversing.
* **No frozen picture.** No frame for :data:`STALL_S` → clients get a "no
  signal" card, because the browser would keep showing the last good frame
  as if it were live. The device is reopened in the background.
* **No substitute camera.** A configured camera that is missing stays
  missing; another one is never shown in its place.
"""

from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Callable, Iterator, Optional

from src.core.logger import get_logger

log = get_logger("camera.stream")

ROLES = ("front", "rear", "left", "right")
#: /dev/video0 or a stable name such as /dev/v4l/by-id/usb-…-video-index0.
_DEVICE_RE = re.compile(r"/dev/[A-Za-z0-9_.:/+@=-]{1,200}")

DEFAULT_WIDTH, DEFAULT_HEIGHT = 1280, 720
JPEG_QUALITY = 75
STALL_S = 1.0           # no frame for this long → "no signal" card
REOPEN_S = 1.0          # pause between attempts to reopen a lost device
#: Keep the device open this long after the last client: R → D → R while
#: parking then shows the picture at once (the AHD decoder locks for ~1 s).
LINGER_S = 15.0

BOUNDARY_MIME = "multipart/x-mixed-replace; boundary=frame"


def valid_device(path: Any) -> bool:
    return (isinstance(path, str) and _DEVICE_RE.fullmatch(path) is not None
            and ".." not in path)


def role_device(config: Any, role: str) -> Optional[str]:
    """Configured device of a role; None when unset, invalid or unplugged."""
    dev = config.get(f"camera.{role}_device", None) if config else None
    if not dev:
        return None
    if not valid_device(dev):
        log.warning("camera.%s_device is not a /dev/… path — ignored", role)
        return None
    return dev if os.path.exists(dev) else None


def frame_size(config: Any) -> tuple[int, int]:
    """``camera.width`` / ``camera.height``; the default when out of range."""
    try:
        w = int(config.get("camera.width", DEFAULT_WIDTH))
        h = int(config.get("camera.height", DEFAULT_HEIGHT))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_WIDTH, DEFAULT_HEIGHT
    if 160 <= w <= 1920 and 120 <= h <= 1080:
        return w, h
    return DEFAULT_WIDTH, DEFAULT_HEIGHT


def flip_code(config: Any, role: str) -> Optional[int]:
    """``camera.<role>_flip`` → cv2.flip code: h (mirror), v, 180; else None."""
    value = config.get(f"camera.{role}_flip", "") if config else ""
    return {"h": 1, "v": 0, "180": -1}.get(str(value).strip().lower())


def open_capture(device: str, size: tuple[int, int]) -> Any:
    """Open ``device`` with OpenCV, or None. Needs cv2."""
    import cv2

    cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap.release()
        return None
    # Order matters: the size is chosen from those of the current format.
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def _encode(frame: Any, flip: Optional[int] = None) -> Optional[bytes]:
    import cv2

    if flip is not None:
        frame = cv2.flip(frame, flip)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return buf.tobytes() if ok else None


def no_signal_jpeg() -> bytes:
    import cv2
    import numpy as np

    img = np.zeros((360, 640, 3), dtype=np.uint8)
    # cv2 fonts have no Polish letters
    cv2.putText(img, "BRAK OBRAZU Z KAMERY", (95, 190), cv2.FONT_HERSHEY_SIMPLEX,
                1.1, (80, 80, 235), 2, cv2.LINE_AA)
    return _encode(img) or b""


class CameraFeed:
    """One device, one reader thread, any number of clients."""

    def __init__(self, device: str, size: tuple[int, int],
                 opener: Callable[[str, tuple[int, int]], Any] = open_capture,
                 flip: Optional[int] = None) -> None:
        self.device = device
        self._flip = flip
        self._size = size
        self._opener = opener
        self._cond = threading.Condition()
        self._clients = 0
        self._idle_since = 0.0
        self._thread: Optional[threading.Thread] = None
        self._jpeg: Optional[bytes] = None
        self._seq = 0

    @property
    def active(self) -> bool:
        with self._cond:
            return self._thread is not None

    def _acquire(self) -> None:
        with self._cond:
            self._clients += 1
            if self._thread is None:
                self._jpeg = None
                self._thread = threading.Thread(
                    target=self._run, name="camera-feed", daemon=True)
                self._thread.start()

    def _release(self) -> None:
        with self._cond:
            self._clients -= 1
            self._idle_since = time.monotonic()
            self._cond.notify_all()

    def _finished(self) -> bool:
        """Reader thread: True (and the thread slot is freed) when unused."""
        with self._cond:
            if self._clients > 0 or time.monotonic() - self._idle_since < LINGER_S:
                return False
            self._thread = None
            return True

    def _run(self) -> None:
        cap = None
        reported = False
        try:
            while not self._finished():
                if cap is None:
                    cap = self._opener(self.device, self._size)
                    if cap is None:
                        if not reported:
                            log.warning("Camera %s does not open — retrying", self.device)
                            reported = True
                        time.sleep(REOPEN_S)
                        continue
                    log.info("Camera %s opened", self.device)
                    reported = False
                ok, frame = cap.read()
                jpeg = _encode(frame, self._flip) if ok else None
                if jpeg is None:
                    log.warning("Camera %s lost — reopening", self.device)
                    cap.release()
                    cap = None
                    time.sleep(REOPEN_S)
                    continue
                with self._cond:
                    self._jpeg = jpeg
                    self._seq += 1
                    self._cond.notify_all()
        except Exception:
            log.exception("Camera %s: reader stopped", self.device)
            with self._cond:
                self._thread = None     # the next request starts a new one
        finally:
            if cap is not None:
                cap.release()

    def frames(self, running: Callable[[], bool]) -> Iterator[bytes]:
        """Latest JPEGs until the client leaves or ``running()`` is False."""
        self._acquire()
        try:
            with self._cond:
                # Only frames from now on; a lingering one may be seconds old.
                seen = self._seq
            while running():
                with self._cond:
                    fresh = self._cond.wait_for(lambda: self._seq != seen, STALL_S)
                    seen, jpeg = self._seq, self._jpeg
                    dead = self._thread is None
                yield jpeg if fresh and jpeg else no_signal_jpeg()
                if dead:
                    return
        finally:
            self._release()


_feeds: dict[str, CameraFeed] = {}
_feeds_lock = threading.Lock()


def get_feed(device: str, size: tuple[int, int],
             flip: Optional[int] = None) -> CameraFeed:
    """The shared feed; two names of one device (by-id, videoN) share it."""
    key = os.path.realpath(device)
    with _feeds_lock:
        feed = _feeds.get(key)
        if feed is None:
            feed = _feeds[key] = CameraFeed(device, size, flip=flip)
        return feed


def mjpeg_parts(config: Any, role: str, device: str,
                running: Callable[[], bool]) -> Iterator[bytes]:
    """Body of a :data:`BOUNDARY_MIME` response."""
    # Generator of a generator: closing this one runs frames()' finally.
    frames = get_feed(device, frame_size(config), flip_code(config, role)).frames(running)
    try:
        for jpeg in frames:
            yield (b"--frame\r\nContent-Type: image/jpeg\r\n"
                   b"Content-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n"
                   + jpeg + b"\r\n")
    finally:
        frames.close()


def available(config: Any) -> dict[str, bool]:
    """Role → is there a camera that opens (one being streamed counts)."""
    result: dict[str, bool] = {}
    for role in ROLES:
        dev = role_device(config, role)
        if dev is None:
            result[role] = False
        elif get_feed(dev, frame_size(config), flip_code(config, role)).active:
            result[role] = True
        else:
            cap = open_capture(dev, frame_size(config))
            result[role] = cap is not None
            if cap is not None:
                cap.release()
    return result
