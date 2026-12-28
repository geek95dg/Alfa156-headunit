"""Map keycodes to actions and dispatch to event bus.

Handles keycodes from:
    - Arduino USB HID (resistor-ladder buttons + SWC pods)
    - BT steering wheel remote (BT HID)
    - Keyboard fallback (x86 development)

Entry point: start_input() is called from main.py.
"""

import threading
import time
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger

log = get_logger("input.dispatch")

# evdev key code constants (from linux/input-event-codes.h)
# These match what Arduino Pro Micro sends as USB HID keyboard
KEY_UP = 103
KEY_DOWN = 108
KEY_ENTER = 28
KEY_HOME = 102
KEY_BACK = 158  # KEY_BACK
KEY_MEDIA = 226  # KEY_MEDIA (or a custom mapping)
KEY_VOLUMEUP = 115
KEY_VOLUMEDOWN = 114
KEY_MUTE = 113
KEY_NEXTSONG = 163
KEY_PREVIOUSSONG = 165
KEY_PLAYPAUSE = 164
KEY_PHONE = 169

# SWC-specific keycodes (Arduino sends F5-F8 for SWC phone/voice/source)
KEY_F5 = 63   # SWC phone pickup
KEY_F6 = 64   # SWC phone hangup
KEY_F7 = 65   # SWC voice assistant trigger
KEY_F8 = 66   # SWC audio source cycle
KEY_F9 = 67   # Stalk button: brightness cycle
KEY_F10 = 68  # SWC power toggle (BCM on/off)
# Pro Micro v8.6: long PLAY on the knob panel and the stalk button. F13/F14
# because Chromium (the kiosk) does nothing with them — F11 would toggle
# full screen.
KEY_F13 = 183  # long PLAY on the panel → put BCM to sleep (S3)
KEY_F14 = 184  # stalk button held → next main screen
KEY_F15 = 185  # stalk button, short press → next view of the cluster display

# Map evdev keycodes → event bus topics
KEYCODE_MAP: dict[int, str] = {
    KEY_UP: "input.menu_up",
    KEY_DOWN: "input.menu_down",
    KEY_ENTER: "input.menu_select",
    KEY_HOME: "input.home",
    KEY_BACK: "input.back",
    KEY_MEDIA: "input.media_button",
    KEY_VOLUMEUP: "input.volume_up",
    KEY_VOLUMEDOWN: "input.volume_down",
    KEY_MUTE: "input.mute",
    KEY_NEXTSONG: "input.next_track",
    KEY_PREVIOUSSONG: "input.prev_track",
    KEY_PLAYPAUSE: "input.play_pause",
    KEY_PHONE: "input.phone",
    # SWC-specific actions (via Arduino F-keys)
    KEY_F5: "input.phone_pickup",
    KEY_F6: "input.phone_hangup",
    KEY_F7: "input.voice_aa_trigger",
    KEY_F8: "input.navigate_aa",
    # Stalk button
    KEY_F9: "input.brightness_cycle",
    # SWC power toggle
    KEY_F10: "input.bcm_power_toggle",
    # Panel / stalk (Pro Micro v8.6)
    KEY_F13: "input.system_sleep",
    KEY_F14: "input.screen_next",
    KEY_F15: "input.esp_view_next",
}

#: Views the ESP32 cluster display can cycle through (int), published by
#: src/dashboard/esp32_link.py; 0 or nothing = no such display connected.
TOPIC_ESP_VIEWS = "esp32.views"

# Keyboard key names → keycodes (for x86 development without HID devices)
KEYBOARD_MAP: dict[str, int] = {
    "up": KEY_UP,
    "down": KEY_DOWN,
    "enter": KEY_ENTER,
    "home": KEY_HOME,
    "backspace": KEY_BACK,
    "m": KEY_MEDIA,
    "+": KEY_VOLUMEUP,
    "-": KEY_VOLUMEDOWN,
    "0": KEY_MUTE,
    "n": KEY_NEXTSONG,
    "p": KEY_PREVIOUSSONG,
    "space": KEY_PLAYPAUSE,
    # SWC simulation shortcuts
    "f5": KEY_F5,
    "f6": KEY_F6,
    "f7": KEY_F7,
    "f8": KEY_F8,
    # Brightness cycle simulation
    "f9": KEY_F9,
    # The kiosk browser sees the Pro Micro's F13/F14 too (no evdev grab):
    # both paths lead to the same action; the handlers are debounced.
    "f13": KEY_F13,
    "f14": KEY_F14,
    "f15": KEY_F15,
    # Browser/X names for HID consumer-page keys, as sent by the SWC pod via
    # the Arduino. dispatch_keyname() lowercases before lookup, hence these are
    # lowercase. Listed here as well as in web_viewer's _BROWSER_KEY_MAP so any
    # keyname source (main dashboard, small display) reaches the same actions.
    "mediatracknext": KEY_NEXTSONG,
    "mediatrackprevious": KEY_PREVIOUSSONG,
    "mediaplaypause": KEY_PLAYPAUSE,
    "audiovolumeup": KEY_VOLUMEUP,
    "audiovolumedown": KEY_VOLUMEDOWN,
    "audiovolumemute": KEY_MUTE,
}


#: Keycodes the knob focus (src/input/knob_focus.py) may turn into knob
#: steps: VOL+ = +1, VOL- = -1. Mute and every other key are never gated.
KNOB_STEP_KEYS: dict[int, int] = {KEY_VOLUMEUP: 1, KEY_VOLUMEDOWN: -1}

#: Bus topic with key names from NON-loopback /ws/input clients (published
#: by web_viewer). Kept apart from ``input.raw_keyname`` (the kiosk) so a
#: remote client can never move the kiosk's knob-focused slider.
TOPIC_REMOTE_KEYNAME = "input.raw_keyname_remote"
#: Sources the knob gate applies to; any other source ("remote") passes.
KNOB_GATED_SOURCES = ("evdev", "browser")

#: One press of a Pro Micro button reaches the dispatcher TWICE: from evdev
#: (src/input/arduino_hid.py) and as the kiosk browser's keydown copy
#: (/ws/input), when Chromium has keyboard focus. For volume the knob focus
#: filters that (knob_focus.volume_key); every other key is filtered by
#: :class:`KeyEchoFilter` — without it one NEXT skipped two tracks and one
#: MUTE muted and unmuted again.
ECHO_SOURCES = ("evdev", "browser")
#: A copy of the same key from the OTHER source within this many seconds
#: is the echo of the press already counted. The browser copy travels
#: X → Chromium → /ws/input → bus and can lag the evdev one by a few
#: hundred ms on a busy kiosk; a real second press of the same button
#: comes from the SAME source and is never compared against this window.
KEY_ECHO_WINDOW_S = 0.5


class KeyEchoFilter:
    """Drop the second copy (other source, same keycode) of one press.

    Only evdev and browser keys are compared; "remote" keys (a phone on
    the AP) always count. Same-source repeats always count, so a fast
    double press of NEXT still skips twice. Thread-safe: evdev keys come
    from the reader threads, browser keys from the web server.
    """

    def __init__(self, window_s: float = KEY_ECHO_WINDOW_S,
                 clock: Callable[[], float] = time.monotonic):
        self._window = float(window_s)
        self._clock = clock
        self._lock = threading.Lock()
        # keycode → (source, time) of the last COUNTED press
        self._last: dict[int, tuple[str, float]] = {}

    def counts(self, keycode: int, source: str) -> bool:
        """True = act on this key; False = it is the other source's echo."""
        if source not in ECHO_SOURCES:
            return True
        with self._lock:
            now = self._clock()
            last = self._last.get(keycode)
            if last is not None and last[0] != source and 0.0 <= now - last[1] < self._window:
                return False
            self._last[keycode] = (source, now)
            return True


class ActionDispatcher:
    """Maps input keycodes to event bus actions.

    Receives keycodes from rotary encoder, BT remote, or keyboard
    and publishes the corresponding action events.

    ``knob_focus`` (optional :class:`src.input.knob_focus.KnobFocus`): while
    it holds a lease, VOL+/VOL- from either source (evdev or the kiosk
    browser) become knob steps instead of ``input.volume_up/down``. Keys
    from non-loopback /ws/input clients (a phone on the AP) arrive on
    :data:`TOPIC_REMOTE_KEYNAME` with source "remote" and are never knob
    steps: they stay plain keys (volume) even while the kiosk holds a lease.
    """

    def __init__(self, event_bus: EventBus, knob_focus: Optional[Any] = None,
                 echo_filter: Optional[KeyEchoFilter] = None):
        self._event_bus = event_bus
        self._keymap = dict(KEYCODE_MAP)
        self._knob_focus = knob_focus
        # Non-volume keys: evdev + kiosk copy of one press → one action.
        self._echo = echo_filter or KeyEchoFilter()

        # Subscribe to raw keycode events from input devices
        self._event_bus.subscribe("input.raw_keycode", self._on_keycode)
        self._event_bus.subscribe("input.raw_keyname", self._on_keyname)
        self._event_bus.subscribe(TOPIC_REMOTE_KEYNAME, self._on_remote_keyname)

        log.info("ActionDispatcher initialized (%d mappings)", len(self._keymap))

    @property
    def knob_focus(self) -> Optional[Any]:
        return self._knob_focus

    def dispatch_keycode(self, keycode: int, source: str = "evdev") -> bool:
        """Dispatch an action for a keycode.

        Args:
            keycode: evdev keycode.
            source: "evdev" (Arduino HID / BT remote), "browser" (the
                kiosk's copy of the key via /ws/input) — used by the knob
                focus to drop the second copy of one detent — or "remote"
                (a non-loopback /ws/input client: never a knob step).

        Returns:
            True if the keycode was mapped to an action (or consumed as a
            knob step).
        """
        delta = KNOB_STEP_KEYS.get(keycode)
        knob = self._knob_focus
        if delta is not None and knob is not None and source in KNOB_GATED_SOURCES:
            try:
                captured = knob.active()
            except Exception:
                # A broken lease must never take the volume knob away.
                log.debug("Knob focus check failed", exc_info=True)
                captured = False
            if captured:
                # Consumed either way: a swallowed duplicate must not
                # change the volume either.
                counted = knob.step(delta, source)
                log.debug("Key %d (%s) → knob step %+d%s", keycode, source, delta,
                          "" if counted else " (duplicate)")
                return True
            # No lease: still a volume key, but each detent arrives twice
            # (evdev + the kiosk's copy) — count it once (knob_focus.py).
            try:
                counts = knob.volume_key(delta, source)
            except Exception:
                # The filter must never take the volume away.
                log.debug("Volume echo check failed", exc_info=True)
                counts = True
            if not counts:
                log.debug("Key %d (%s) → volume echo dropped", keycode, source)
                return True
        action = self._keymap.get(keycode)
        if action:
            # Volume keys were filtered above (knob focus); with no knob
            # focus configured they count as before.
            if delta is None and not self._echo.counts(keycode, source):
                log.debug("Key %d (%s) → echo of the other source dropped", keycode, source)
                return True
            if keycode == KEY_F15 and not self._esp_has_views():
                # No cluster display to switch: a short press must not be
                # dead, so it changes the main screen like a long one.
                action = KEYCODE_MAP[KEY_F14]
            self._event_bus.publish(action, True)
            log.debug("Key %d → %s", keycode, action)
            return True
        log.debug("Unmapped keycode: %d", keycode)
        return False

    def _esp_has_views(self) -> bool:
        """Is a cluster display connected that has views to switch?"""
        last = self._event_bus.get_last(TOPIC_ESP_VIEWS)
        return last is not None and isinstance(last[0], int) and last[0] > 1

    def dispatch_keyname(self, name: str, source: str = "browser") -> bool:
        """Dispatch an action for a key name (keyboard fallback).

        Args:
            name: Key name (e.g. 'up', 'enter', '+').
            source: see :meth:`dispatch_keycode`; key names come from the
                kiosk browser.

        Returns:
            True if mapped.
        """
        keycode = KEYBOARD_MAP.get(name.lower())
        if keycode is not None:
            return self.dispatch_keycode(keycode, source)
        return False

    def _on_keycode(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, int) and not isinstance(value, bool):
            self.dispatch_keycode(value, "evdev")

    def _on_keyname(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, str):
            self.dispatch_keyname(value, "browser")

    def _on_remote_keyname(self, topic: str, value: Any, timestamp: float) -> None:
        if isinstance(value, str):
            self.dispatch_keyname(value, "remote")
