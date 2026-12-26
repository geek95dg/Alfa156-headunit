"""Pilot WWW — the driver's phone as a remote control, touchpad and keyboard.

What it is
----------
A small page at ``http://10.0.0.1:5002/pilot`` (the phone running Android
Auto is already in the head unit's Wi-Fi, P2P-GO 10.0.0.x; a passenger on
ALFA-NET reaches it the same way). The page has three tabs:

* **Przyciski** — the same actions as the steering-wheel buttons (volume,
  tracks, next screen, OK/back, voice assistant …). They go to the
  dispatcher exactly like a key from a phone on /ws/input:
  :data:`src.input.action_dispatch.TOPIC_REMOTE_KEYNAME` with source
  ``remote`` (never a knob step, never filtered as an echo).
* **Touchpad** — moves a real mouse pointer on the kiosk screen: relative
  moves, tap = click, two fingers = scroll, a "hold" button for dragging.
* **Klawiatura** — types text and special keys (Enter, Backspace, arrows).

The pointer and the keyboard are a VIRTUAL input device created through
``/dev/uinput`` (:class:`VirtualInput`). X (and any app on the screen, the
kiosk Chromium or a browser window with jw.org) sees it like a USB mouse and
keyboard plugged in — nothing depends on the window system or on xdotool.
BCM runs as root, so ``/dev/uinput`` is writable without udev rules.

Why pairing
-----------
``dashboard.remote_access`` is ``tracking`` in the car: from the network only
the trip list is reachable, nobody on the Wi-Fi can press buttons. The pilot
punches a narrow hole into that, so it has its own authentication:

1. the phone asks for pairing (``POST /api/pilot/pair/start``);
2. the KIOSK shows a 6-digit PIN for :data:`PIN_TTL_S` seconds — only the
   kiosk (loopback, :func:`web_viewer._kiosk_request`) can read it, it is
   never in ``/api/data`` or the ``/ws`` stream (``readonly`` mode exposes
   those to the network);
3. the phone sends the PIN (``POST /api/pilot/pair``) and gets a random
   256-bit token, which it keeps in ``localStorage``; BCM stores only its
   SHA-256 (``dashboard.pilot.devices_path``, mode 0600, atomic write).

Brute force: :data:`PIN_MAX_ATTEMPTS` wrong PINs burn the PIN; after
:data:`LOCKOUT_AFTER_BURNT` burnt PINs in a row pairing is locked for
:data:`LOCKOUT_S`; a new PIN at most every :data:`PIN_START_INTERVAL_S`.
Every PIN request is visible on the kiosk, so the driver notices someone
trying. "Odłącz wszystkie" in Settings (kiosk only) forgets every phone, and
open pilot sockets drop at their next message (the token is re-checked on
every message).

Every POST must be ``application/json`` and the authenticated ones carry the
token in an ``Authorization: Bearer`` header — both force a CORS preflight,
which this server never answers, so a foreign web page in the phone's
browser cannot send them (CSRF). The network policy (web_viewer
``_access_decision``) still applies first: allowed networks and an IP
address in ``Host`` (DNS rebinding), and ``remote_access: none`` closes the
pilot too.

Configuration (``dashboard.pilot``)::

    enabled: true            # off = the routes answer 404, nothing reachable
    devices_path: data/pilot_devices.json
    keyboard_layout: pl      # pl (Polish programmer's) or us; pl adds ą ć ę …
    pointer_speed: 1.0       # multiplier for touchpad moves (0.2 … 5)
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import secrets
import struct
import threading
import time
from typing import Any, Callable, Optional

from src.core.fsutil import atomic_write_json
from src.core.logger import get_logger

log = get_logger("dashboard.web_pilot")

# ── Pairing parameters ───────────────────────────────────────────────────
#: How long a PIN shown on the kiosk is valid.
PIN_TTL_S = 90.0
#: Digits of the PIN (10^6 combinations).
PIN_DIGITS = 6
#: Wrong PINs before the current PIN is burnt (a new one must be requested).
PIN_MAX_ATTEMPTS = 5
#: Minimum time between two PIN requests (a page cannot spin new PINs).
PIN_START_INTERVAL_S = 10.0
#: Burnt PINs in a row that lock pairing for :data:`LOCKOUT_S`.
LOCKOUT_AFTER_BURNT = 3
LOCKOUT_S = 600.0
#: Paired phones kept; pairing one more forgets the oldest.
MAX_DEVICES = 8
#: Length of the device name the phone may give (shown in Settings).
MAX_NAME_LEN = 40
DEFAULT_DEVICES_PATH = "data/pilot_devices.json"

# ── Message limits (WebSocket /ws/pilot) ─────────────────────────────────
#: Largest message accepted; a text message of MAX_TEXT_LEN chars fits.
MAX_MESSAGE_BYTES = 2048
#: Characters typed by one "txt" message.
MAX_TEXT_LEN = 200
#: One move message is clamped to this many pixels per axis.
MAX_MOVE_PX = 400
#: One wheel message is clamped to this many detents per axis.
MAX_WHEEL = 20
#: Seconds the phone has to authenticate after opening the socket.
AUTH_TIMEOUT_S = 5.0

#: Pilot action name → key name for the dispatcher (KEYBOARD_MAP in
#: src/input/action_dispatch.py). An ALLOW-list: power (F10) and sleep
#: (F13) are deliberately missing — a phone must not switch the car PC off.
ACTIONS: dict[str, str] = {
    "vol_up": "+",
    "vol_down": "-",
    "mute": "0",
    "next": "n",
    "prev": "p",
    "play_pause": "space",
    "up": "up",
    "down": "down",
    "ok": "enter",
    "back": "backspace",
    "home": "home",
    "media": "m",
    "screen_next": "f14",
    "voice": "f7",
    "navigate": "f8",
    "brightness": "f9",
    "phone_pickup": "f5",
    "phone_hangup": "f6",
}

# ── Linux input constants (linux/input-event-codes.h, linux/uinput.h) ───
EV_SYN, EV_KEY, EV_REL = 0x00, 0x01, 0x02
SYN_REPORT = 0
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
KEY_LEFTSHIFT, KEY_RIGHTALT = 42, 100
BUS_VIRTUAL = 0x06
UI_SET_EVBIT = 0x40045564      # _IOW('U', 100, int)
UI_SET_KEYBIT = 0x40045565     # _IOW('U', 101, int)
UI_SET_RELBIT = 0x40045566     # _IOW('U', 102, int)
UI_DEV_CREATE = 0x5501         # _IO('U', 1)
UI_DEV_DESTROY = 0x5502        # _IO('U', 2)
#: struct uinput_user_dev: name[80], input_id (4×u16), ff_effects_max (u32),
#: absmax/absmin/absfuzz/absflat (4×64 s32) — the legacy setup, supported by
#: every kernel (UI_DEV_SETUP needs 4.5+ and gains nothing here).
_UINPUT_USER_DEV = struct.Struct("<80sHHHHI256i")
#: struct input_event on 64-bit Linux: timeval (2×long), type, code, value.
_INPUT_EVENT = struct.Struct("@llHHi")
#: Name of the virtual device. Chosen so the BCM's own evdev readers never
#: take it for the Arduino or a BT remote (src/input/arduino_hid.py,
#: bt_remote.py match "arduino", "remote", "bt", "media" … in the name).
UINPUT_NAME = b"BCM Pilot WWW"

BUTTONS = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}
#: Special keys the keyboard tab may tap (name → keycode).
SPECIAL_KEYS: dict[str, int] = {
    "enter": 28, "backspace": 14, "esc": 1, "tab": 15, "space": 57,
    "up": 103, "down": 108, "left": 105, "right": 106,
    "home": 102, "end": 107, "pageup": 104, "pagedown": 109, "delete": 111,
}

_LETTERS = {c: k for c, k in zip(
    "qwertyuiop", range(16, 26))}
_LETTERS.update({c: k for c, k in zip("asdfghjkl", range(30, 39))})
_LETTERS.update({c: k for c, k in zip("zxcvbnm", range(44, 51))})
_DIGITS = {"1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11}
#: Unshifted / shifted symbols of the US (and Polish programmer's) layout.
_SYMBOLS = {" ": 57, "-": 12, "=": 13, "[": 26, "]": 27, ";": 39, "'": 40, "`": 41,
            "\\": 43, ",": 51, ".": 52, "/": 53, "\n": 28, "\t": 15}
_SHIFTED = {"!": 2, "@": 3, "#": 4, "$": 5, "%": 6, "^": 7, "&": 8, "*": 9, "(": 10,
            ")": 11, "_": 12, "+": 13, "{": 26, "}": 27, ":": 39, "\"": 40, "~": 41,
            "|": 43, "<": 51, ">": 52, "?": 53}
#: Polish letters on the Polish programmer's layout: AltGr + base letter.
_POLISH = {"ą": "a", "ć": "c", "ę": "e", "ł": "l", "ń": "n", "ó": "o",
           "ś": "s", "ź": "x", "ż": "z"}
KEYBOARD_LAYOUTS = ("pl", "us")


def char_to_keys(ch: str, layout: str = "pl") -> Optional[tuple[int, ...]]:
    """One character → (modifier keycodes …, keycode), or None if not typable.

    ``layout`` is the X keyboard layout of the kiosk: "us" types ASCII only;
    "pl" (Polish programmer's, an ASCII superset) adds ą ć ę ł ń ó ś ź ż and
    their capitals through AltGr (right Alt).
    """
    if not isinstance(ch, str) or len(ch) != 1:
        return None
    if ch in _LETTERS:
        return (_LETTERS[ch],)
    low = ch.lower()
    if ch != low and low in _LETTERS:
        return (KEY_LEFTSHIFT, _LETTERS[low])
    if ch in _DIGITS:
        return (_DIGITS[ch],)
    if ch in _SYMBOLS:
        return (_SYMBOLS[ch],)
    if ch in _SHIFTED:
        return (KEY_LEFTSHIFT, _SHIFTED[ch])
    if layout == "pl":
        if ch in _POLISH:
            return (KEY_RIGHTALT, _LETTERS[_POLISH[ch]])
        if low in _POLISH:
            return (KEY_RIGHTALT, KEY_LEFTSHIFT, _LETTERS[_POLISH[low]])
    return None


def _all_keycodes() -> list[int]:
    """Every key the virtual keyboard may press (declared at creation)."""
    codes = set(_LETTERS.values()) | set(_DIGITS.values()) | set(_SYMBOLS.values())
    codes |= set(_SHIFTED.values()) | set(SPECIAL_KEYS.values())
    codes |= {KEY_LEFTSHIFT, KEY_RIGHTALT}
    codes |= set(BUTTONS.values())
    return sorted(codes)


def hash_token(token: str) -> str:
    """SHA-256 hex of a token (tokens are 256-bit random: no salt needed)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def clean_name(value: Any) -> str:
    """The phone's device name: printable, single-line, short ("" if none)."""
    if not isinstance(value, str):
        return ""
    text = "".join(ch if ch.isprintable() else " " for ch in value)
    return " ".join(text.split())[:MAX_NAME_LEN]


# ── Pairing and paired devices ───────────────────────────────────────────
class PilotPairing:
    """PIN pairing and the list of paired phones (thread-safe).

    ``clock`` is monotonic (PIN expiry, rate limits); ``wall`` is only used
    for the ``created`` date shown in Settings. ``pin_factory`` and
    ``token_factory`` are test seams.
    """

    def __init__(self, path: str = DEFAULT_DEVICES_PATH, *,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 pin_factory: Optional[Callable[[], str]] = None,
                 token_factory: Optional[Callable[[], str]] = None):
        self.path = path
        self._clock = clock
        self._wall = wall
        self._pin_factory = pin_factory or (
            lambda: "".join(secrets.choice("0123456789") for _ in range(PIN_DIGITS)))
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(32))
        self._lock = threading.Lock()
        self._pin: Optional[str] = None
        self._pin_expires = 0.0
        self._pin_attempts = 0
        self._pin_seq = 0           # bumps with every new PIN (kiosk overlay key)
        self._last_start = None     # type: Optional[float]
        # Wrong PINs since the last successful pairing. Counted one by one,
        # not per burnt PIN: asking for a new PIN after 4 of 5 attempts would
        # otherwise never burn one and never reach the lockout.
        self._wrong_total = 0
        self._locked_until = 0.0
        self._devices: list[dict] = self._load()

    # -- storage --
    def _load(self) -> list[dict]:
        """Read the devices file; anything malformed is skipped, never fatal."""
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            log.warning("Pilot: %s unreadable (%s) — no paired phones", self.path, e)
            return []
        out = []
        for entry in (raw.get("devices") if isinstance(raw, dict) else None) or []:
            if not isinstance(entry, dict):
                continue
            digest = entry.get("hash")
            dev_id = entry.get("id")
            if (isinstance(digest, str) and len(digest) == 64
                    and all(c in "0123456789abcdef" for c in digest)
                    and isinstance(dev_id, str) and 0 < len(dev_id) <= 32):
                created = entry.get("created")
                out.append({"id": dev_id, "hash": digest,
                            "name": clean_name(entry.get("name")),
                            "created": created if isinstance(created, (int, float)) else 0})
        return out[-MAX_DEVICES:]

    def _save(self) -> None:
        """Persist the device list (0600: the hashes are credentials)."""
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        atomic_write_json(self.path, {"version": 1, "devices": self._devices}, mode=0o600)

    # -- pairing --
    def _pin_live(self, now: float) -> bool:
        return self._pin is not None and now < self._pin_expires

    def start(self) -> dict:
        """A phone asks to pair: make a PIN for the kiosk to show.

        Returns ``{"ok": True, "ttl": s}`` or ``{"ok": False, "error":
        "locked"|"wait", "retry_after": s}``. The PIN itself is never
        returned here (this is the network side); the kiosk reads it with
        :meth:`kiosk_pin`.
        """
        with self._lock:
            now = self._clock()
            if now < self._locked_until:
                return {"ok": False, "error": "locked",
                        "retry_after": int(self._locked_until - now) + 1}
            if self._last_start is not None and now - self._last_start < PIN_START_INTERVAL_S:
                return {"ok": False, "error": "wait",
                        "retry_after": int(PIN_START_INTERVAL_S - (now - self._last_start)) + 1}
            self._last_start = now
            self._pin = self._pin_factory()
            self._pin_expires = now + PIN_TTL_S
            self._pin_attempts = 0
            self._pin_seq += 1
            log.info("Pilot: pairing requested — PIN shown on the kiosk for %.0f s", PIN_TTL_S)
            return {"ok": True, "ttl": int(PIN_TTL_S)}

    def pair(self, pin: Any, name: Any = "") -> dict:
        """Check a PIN; on success register a new phone and return its token.

        ``{"ok": True, "token": t, "id": id}`` or ``{"ok": False, "error":
        "locked"|"no_pin"|"bad_pin", ...}``. The comparison is constant-time.
        """
        with self._lock:
            now = self._clock()
            if now < self._locked_until:
                return {"ok": False, "error": "locked",
                        "retry_after": int(self._locked_until - now) + 1}
            if not self._pin_live(now):
                self._pin = None
                return {"ok": False, "error": "no_pin"}
            given = pin if isinstance(pin, str) else ""
            if not hmac.compare_digest(given.strip().encode("utf-8"),
                                       self._pin.encode("utf-8")):
                self._pin_attempts += 1
                self._wrong_total += 1
                left = PIN_MAX_ATTEMPTS - self._pin_attempts
                if self._wrong_total >= LOCKOUT_AFTER_BURNT * PIN_MAX_ATTEMPTS:
                    self._pin = None
                    self._locked_until = now + LOCKOUT_S
                    self._wrong_total = 0
                    log.warning("Pilot: pairing locked for %.0f s", LOCKOUT_S)
                    return {"ok": False, "error": "locked", "retry_after": int(LOCKOUT_S)}
                if left <= 0:
                    self._pin = None
                    log.warning("Pilot: PIN burnt after %d wrong attempts (%d since the "
                                "last pairing)", PIN_MAX_ATTEMPTS, self._wrong_total)
                    return {"ok": False, "error": "no_pin"}
                return {"ok": False, "error": "bad_pin", "attempts_left": left}
            # Correct PIN: one use only.
            self._pin = None
            self._wrong_total = 0
            token = self._token_factory()
            dev_id = secrets.token_hex(6)
            self._devices.append({"id": dev_id, "hash": hash_token(token),
                                  "name": clean_name(name) or "telefon",
                                  "created": int(self._wall())})
            self._devices = self._devices[-MAX_DEVICES:]
            try:
                self._save()
            except OSError:
                # Still paired for this run; it just will not survive a restart.
                log.exception("Pilot: saving %s failed", self.path)
            log.info("Pilot: phone paired (%s)", dev_id)
            return {"ok": True, "token": token, "id": dev_id}

    def cancel(self) -> None:
        """The driver dismissed the PIN on the kiosk."""
        with self._lock:
            self._pin = None

    def kiosk_pin(self) -> Optional[dict]:
        """For the KIOSK only: the live PIN and its seconds left, or None."""
        with self._lock:
            now = self._clock()
            if not self._pin_live(now):
                return None
            return {"pin": self._pin, "expires_in": max(0, int(self._pin_expires - now)),
                    "seq": self._pin_seq}

    # -- tokens --
    def verify(self, token: Any) -> Optional[str]:
        """The device id a token belongs to, or None. Constant-time per entry."""
        if not isinstance(token, str) or not 20 <= len(token) <= 128:
            return None
        digest = hash_token(token)
        found = None
        with self._lock:
            for dev in self._devices:
                if hmac.compare_digest(dev["hash"], digest):
                    found = dev["id"]
        return found

    def forget(self, dev_id: str) -> bool:
        """Remove one phone (the phone's own "Odłącz")."""
        with self._lock:
            before = len(self._devices)
            self._devices = [d for d in self._devices if d["id"] != dev_id]
            changed = len(self._devices) != before
            if changed:
                try:
                    self._save()
                except OSError:
                    log.exception("Pilot: saving %s failed", self.path)
        return changed

    def forget_all(self) -> int:
        """Settings "Odłącz wszystkie" (kiosk only). Returns how many."""
        with self._lock:
            n = len(self._devices)
            self._devices = []
            self._pin = None
            try:
                self._save()
            except OSError:
                log.exception("Pilot: saving %s failed", self.path)
        log.info("Pilot: all %d paired phones forgotten", n)
        return n

    def summary(self) -> dict:
        """For the dashboard payload (network-visible in readonly): NO PIN,
        no hashes — the number of phones, their names and whether a PIN is
        being shown (the kiosk then fetches it from its loopback-only route)."""
        with self._lock:
            now = self._clock()
            return {
                "devices": len(self._devices),
                "names": [d["name"] for d in self._devices],
                "pairing": self._pin_live(now),
                "pairing_seq": self._pin_seq,
                "locked": now < self._locked_until,
            }


# ── Virtual mouse + keyboard (/dev/uinput) ───────────────────────────────
class VirtualInput:
    """A uinput device with relative pointer, wheel, 3 buttons and keys.

    Created lazily on the first use (:meth:`ensure`) and kept for the life of
    BCM. ``opener`` / ``ioctl`` / ``writer`` are test seams (``os.open``,
    ``fcntl.ioctl``, ``os.write``). Every method is safe to call from the
    web server's threads (one lock).
    """

    def __init__(self, path: str = "/dev/uinput", *,
                 opener: Callable[..., int] = os.open,
                 ioctl: Callable[..., Any] = fcntl.ioctl,
                 writer: Callable[[int, bytes], int] = os.write,
                 closer: Callable[[int], None] = os.close):
        self.path = path
        self._open = opener
        self._ioctl = ioctl
        self._write = writer
        self._close = closer
        self._fd: Optional[int] = None
        self._failed = False
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self._fd is not None

    def ensure(self) -> bool:
        """Create the device if needed. False = no uinput (logged once)."""
        with self._lock:
            if self._fd is not None:
                return True
            if self._failed:
                return False
            fd = None
            try:
                fd = self._open(self.path, os.O_WRONLY | os.O_NONBLOCK)
                for ev in (EV_SYN, EV_KEY, EV_REL):
                    self._ioctl(fd, UI_SET_EVBIT, ev)
                for code in _all_keycodes():
                    self._ioctl(fd, UI_SET_KEYBIT, code)
                for rel in (REL_X, REL_Y, REL_WHEEL, REL_HWHEEL):
                    self._ioctl(fd, UI_SET_RELBIT, rel)
                setup = _UINPUT_USER_DEV.pack(UINPUT_NAME, BUS_VIRTUAL, 0x1209, 0xBC01, 1,
                                              0, *([0] * 256))
                self._write(fd, setup)
                self._ioctl(fd, UI_DEV_CREATE)
            except OSError as e:
                self._failed = True
                log.warning("Pilot: virtual mouse/keyboard unavailable (%s: %s) — "
                            "buttons still work", self.path, e)
                if fd is not None:
                    try:
                        self._close(fd)
                    except OSError:
                        pass
                return False
            self._fd = fd
            log.info("Pilot: virtual mouse/keyboard %r created", UINPUT_NAME.decode())
            return True

    def close(self) -> None:
        with self._lock:
            fd, self._fd = self._fd, None
        if fd is not None:
            try:
                self._ioctl(fd, UI_DEV_DESTROY)
            except OSError:
                pass
            try:
                self._close(fd)
            except OSError:
                pass

    def _emit(self, events: list[tuple[int, int, int]]) -> bool:
        """Write events + SYN_REPORT in one write. False if the device is gone."""
        if not self.ensure():
            return False
        data = b"".join(_INPUT_EVENT.pack(0, 0, t, c, v) for t, c, v in events)
        data += _INPUT_EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0)
        with self._lock:
            fd = self._fd
            if fd is None:
                return False
            try:
                self._write(fd, data)
            except OSError as e:
                log.debug("Pilot: uinput write failed: %s", e)
                return False
        return True

    # -- pointer --
    def move(self, dx: int, dy: int) -> bool:
        events = []
        if dx:
            events.append((EV_REL, REL_X, dx))
        if dy:
            events.append((EV_REL, REL_Y, dy))
        return self._emit(events) if events else True

    def wheel(self, dy: int, dx: int = 0) -> bool:
        events = []
        if dy:
            events.append((EV_REL, REL_WHEEL, dy))
        if dx:
            events.append((EV_REL, REL_HWHEEL, dx))
        return self._emit(events) if events else True

    def button(self, code: int, down: bool) -> bool:
        return self._emit([(EV_KEY, code, 1 if down else 0)])

    def click(self, code: int) -> bool:
        return self.button(code, True) and self.button(code, False)

    # -- keyboard --
    def tap(self, keys: tuple[int, ...]) -> bool:
        """Press modifiers + key, then release in reverse order."""
        down = [(EV_KEY, k, 1) for k in keys]
        up = [(EV_KEY, k, 0) for k in reversed(keys)]
        return self._emit(down) and self._emit(up)


# ── One pilot connection ─────────────────────────────────────────────────
class PilotSession:
    """Message handling of one authenticated /ws/pilot socket.

    ``publish(topic, value)`` is the event bus; ``vinput`` the shared
    :class:`VirtualInput`. :meth:`handle` never raises and returns the reply
    to send (or None). Buttons held by this phone are released by
    :meth:`close` (a dropped socket must not leave the mouse button down).
    """

    def __init__(self, pairing: PilotPairing, token: str, vinput: VirtualInput,
                 publish: Callable[[str, Any], None], *, layout: str = "pl",
                 speed: float = 1.0, remote_topic: str = "input.raw_keyname_remote"):
        self._pairing = pairing
        self._token = token
        self._vinput = vinput
        self._publish = publish
        self._layout = layout if layout in KEYBOARD_LAYOUTS else "pl"
        self._speed = speed
        self._topic = remote_topic
        self._held: set[int] = set()
        self._frac = [0.0, 0.0]     # sub-pixel remainder of scaled moves

    @staticmethod
    def _int(value: Any, limit: int) -> int:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return 0
        if value != value:          # NaN
            return 0
        return int(max(-limit, min(limit, value)))

    def handle(self, raw: Any) -> Optional[dict]:
        """One client message → side effect; returns a reply dict or None."""
        if isinstance(raw, bytes):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError:
                return None
        if not isinstance(raw, str) or len(raw) > MAX_MESSAGE_BYTES:
            return None
        try:
            msg = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(msg, dict):
            return None
        # Re-check the token on every message: "Odłącz wszystkie" on the
        # kiosk must stop a phone that is already connected.
        if self._pairing.verify(self._token) is None:
            return {"t": "unpaired"}
        kind = msg.get("t")
        try:
            if kind == "ping":
                return {"t": "pong"}
            if kind == "a":
                key = ACTIONS.get(msg.get("a")) if isinstance(msg.get("a"), str) else None
                if key is None:
                    return {"t": "err", "e": "action"}
                self._publish(self._topic, key)
                return None
            if kind == "m":
                fx = self._frac[0] + self._int(msg.get("dx"), MAX_MOVE_PX) * self._speed
                fy = self._frac[1] + self._int(msg.get("dy"), MAX_MOVE_PX) * self._speed
                dx, dy = int(fx), int(fy)
                self._frac = [fx - dx, fy - dy]
                return self._ok(self._vinput.move(dx, dy))
            if kind == "w":
                return self._ok(self._vinput.wheel(self._int(msg.get("dy"), MAX_WHEEL),
                                                   self._int(msg.get("dx"), MAX_WHEEL)))
            if kind in ("c", "b"):
                code = BUTTONS.get(msg.get("b")) if isinstance(msg.get("b"), str) else None
                if code is None:
                    return {"t": "err", "e": "button"}
                if kind == "c":
                    return self._ok(self._vinput.click(code))
                down = msg.get("d") is True or msg.get("d") == 1
                ok = self._vinput.button(code, down)
                if ok:
                    (self._held.add if down else self._held.discard)(code)
                return self._ok(ok)
            if kind == "k":
                code = SPECIAL_KEYS.get(msg.get("k")) if isinstance(msg.get("k"), str) else None
                if code is None:
                    return {"t": "err", "e": "key"}
                return self._ok(self._vinput.tap((code,)))
            if kind == "txt":
                text = msg.get("s")
                if not isinstance(text, str) or len(text) > MAX_TEXT_LEN:
                    return {"t": "err", "e": "text"}
                skipped = 0
                for ch in text:
                    keys = char_to_keys(ch, self._layout)
                    if keys is None:
                        skipped += 1
                        continue
                    if not self._vinput.tap(keys):
                        return self._ok(False)
                return {"t": "typed", "skipped": skipped} if skipped else None
        except Exception:
            log.exception("Pilot: message %r failed", kind)
            return {"t": "err", "e": "internal"}
        return {"t": "err", "e": "type"}

    @staticmethod
    def _ok(ok: bool) -> Optional[dict]:
        return None if ok else {"t": "err", "e": "no_uinput"}

    def close(self) -> None:
        """Release every button this phone still holds."""
        for code in list(self._held):
            self._vinput.button(code, False)
        self._held.clear()


def load_settings(cfg: Any) -> dict:
    """``dashboard.pilot`` → validated settings (missing = disabled)."""
    def get(key, default):
        try:
            return cfg.get(key, default) if cfg is not None else default
        except Exception:
            return default

    enabled = get("dashboard.pilot.enabled", False) is True
    path = get("dashboard.pilot.devices_path", DEFAULT_DEVICES_PATH)
    if not isinstance(path, str) or not path.strip():
        path = DEFAULT_DEVICES_PATH
    layout = get("dashboard.pilot.keyboard_layout", "pl")
    if layout not in KEYBOARD_LAYOUTS:
        log.warning("dashboard.pilot.keyboard_layout=%r is not one of %s — using pl",
                    layout, "/".join(KEYBOARD_LAYOUTS))
        layout = "pl"
    speed = get("dashboard.pilot.pointer_speed", 1.0)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.2 <= speed <= 5:
        speed = 1.0
    return {"enabled": enabled, "devices_path": path.strip(), "keyboard_layout": layout,
            "pointer_speed": float(speed)}


# ── Routes (registered by web_viewer._build_app) ─────────────────────────
#: Files of the phone page (src/dashboard/web/pilot/); anything else is 404.
PAGE_FILES = ("pilot.js", "pilot.css", "music.js", "icons.ttf")
#: The page loads only its own files and talks only to this server.
#: img-src also allows jw.org's CDN: posters of the "▶ Wideo" tab (URLs
#: only ever come from the server's own jw.org catalogue, jw_video.py).
PAGE_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; font-src 'self'; img-src 'self' data: https://*.jw-cdn.org; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'self'")


def _bearer(header: Any) -> str:
    """``Authorization: Bearer <token>`` → token ("" when absent/malformed)."""
    if not isinstance(header, str):
        return ""
    scheme, _, token = header.strip().partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def register_routes(app: Any, sock: Any, *, settings: dict,
                    pairing: Optional[PilotPairing], vinput: VirtualInput,
                    publish: Callable[[str, Any], None], page_dir: str,
                    is_kiosk: Callable[[], bool], origin_ok: Callable[[], bool],
                    is_running: Callable[[], bool]) -> None:
    """Add the pilot's routes to the Flask app.

    ``is_kiosk`` / ``origin_ok`` evaluate the CURRENT request (web_viewer's
    ``_kiosk_request`` / ``_ws_origin_allowed``); ``is_running`` ends the
    socket loop when the viewer stops. With the pilot disabled every route
    answers 404, so nothing about it is reachable.
    """
    from flask import jsonify, request, send_from_directory

    from src.input.action_dispatch import TOPIC_REMOTE_KEYNAME

    enabled = bool(settings.get("enabled")) and pairing is not None

    def off():
        return jsonify({"ok": False, "error": "disabled"}), 404

    def json_body() -> Optional[dict]:
        """The body of a POST — only ``application/json`` (forces a CORS
        preflight, so no foreign page can send it), a small object."""
        if not request.is_json or (request.content_length or 0) > 4096:
            return None
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else None

    def secured(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    @app.route("/pilot")
    def pilot_page():
        if not enabled:
            return off()
        resp = send_from_directory(page_dir, "index.html")
        resp.headers["Content-Security-Policy"] = PAGE_CSP
        return secured(resp)

    @app.route("/pilot/<name>")
    def pilot_asset(name):
        if not enabled or name not in PAGE_FILES:
            return off()
        return secured(send_from_directory(page_dir, name))

    @app.route("/api/pilot/pair/start", methods=["POST"])
    def api_pilot_pair_start():
        if not enabled:
            return off()
        if json_body() is None:
            return jsonify({"ok": False, "error": "json"}), 400
        out = pairing.start()
        if out.get("ok"):
            publish("pilot.pairing", True)   # wakes the kiosk overlay at once
            return jsonify(out)
        return jsonify(out), 429

    @app.route("/api/pilot/pair", methods=["POST"])
    def api_pilot_pair():
        if not enabled:
            return off()
        body = json_body()
        if body is None:
            return jsonify({"ok": False, "error": "json"}), 400
        out = pairing.pair(body.get("pin"), body.get("name"))
        publish("pilot.pairing", False)
        if out.get("ok"):
            return secured(jsonify(out))
        return jsonify(out), (429 if out.get("error") == "locked" else 403)

    @app.route("/api/pilot/check")
    def api_pilot_check():
        if not enabled:
            return off()
        if is_kiosk():
            # The kiosk's own overlay (/pilot?kiosk=1): the music tab only.
            return secured(jsonify({"ok": True, "id": "kiosk", "kiosk": True,
                                    "actions": [], "mouse": False}))
        dev = pairing.verify(_bearer(request.headers.get("Authorization")))
        if dev is None:
            return jsonify({"ok": False, "error": "unpaired"}), 401
        return secured(jsonify({"ok": True, "id": dev, "actions": sorted(ACTIONS),
                                "mouse": vinput.ensure()}))

    @app.route("/api/pilot/unpair", methods=["POST"])
    def api_pilot_unpair():
        if not enabled:
            return off()
        dev = pairing.verify(_bearer(request.headers.get("Authorization")))
        if dev is None or json_body() is None:
            return jsonify({"ok": False, "error": "unpaired"}), 401
        pairing.forget(dev)
        return jsonify({"ok": True})

    # -- kiosk only (the PIN never leaves this machine) --
    @app.route("/api/pilot/kiosk")
    def api_pilot_kiosk():
        if not enabled:
            return off()
        if not is_kiosk():
            return jsonify({"ok": False, "error": "kiosk only"}), 403
        return secured(jsonify({"ok": True, "pin": pairing.kiosk_pin()}))

    @app.route("/api/pilot/kiosk/cancel", methods=["POST"])
    def api_pilot_kiosk_cancel():
        if not enabled:
            return off()
        if not is_kiosk():
            return jsonify({"ok": False, "error": "kiosk only"}), 403
        pairing.cancel()
        publish("pilot.pairing", False)
        return jsonify({"ok": True})

    @app.route("/api/pilot/kiosk/forget_all", methods=["POST"])
    def api_pilot_kiosk_forget_all():
        if not enabled:
            return off()
        if not is_kiosk():
            return jsonify({"ok": False, "error": "kiosk only"}), 403
        return jsonify({"ok": True, "forgotten": pairing.forget_all()})

    @sock.route("/ws/pilot")
    def ws_pilot_handler(ws):
        if not enabled or not origin_ok():
            return                      # closes the socket before any message
        # First message: {"t": "auth", "token": ...} within AUTH_TIMEOUT_S.
        try:
            first = ws.receive(timeout=AUTH_TIMEOUT_S)
        except Exception:
            return
        token = ""
        try:
            msg = json.loads(first) if isinstance(first, (str, bytes)) and \
                len(first) <= MAX_MESSAGE_BYTES else None
            if isinstance(msg, dict) and msg.get("t") == "auth":
                token = msg.get("token") if isinstance(msg.get("token"), str) else ""
        except ValueError:
            pass
        if pairing.verify(token) is None:
            try:
                ws.send(json.dumps({"t": "unpaired"}))
            except Exception:
                pass
            return
        session = PilotSession(pairing, token, vinput, publish,
                               layout=settings.get("keyboard_layout", "pl"),
                               speed=settings.get("pointer_speed", 1.0),
                               remote_topic=TOPIC_REMOTE_KEYNAME)
        log.info("Pilot: phone connected")
        try:
            ws.send(json.dumps({"t": "ready", "mouse": vinput.ensure()}))
            while is_running():
                try:
                    raw = ws.receive(timeout=5)
                except Exception:
                    break               # closed
                if raw is None:
                    continue
                reply = session.handle(raw)
                if reply is not None:
                    ws.send(json.dumps(reply))
                    if reply.get("t") == "unpaired":
                        break
        except Exception:
            log.debug("Pilot socket ended", exc_info=True)
        finally:
            session.close()
            log.info("Pilot: phone disconnected")

