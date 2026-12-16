"""Arduino USB HID input — listen for key events from Arduino Pro Micro.

The Arduino reads two resistor-ladder button pods (SWC + music panel)
and sends keycodes as a USB HID keyboard. We listen via evdev and
forward to the ActionDispatcher.

One Pro Micro = SEVERAL evdev nodes. The firmware (HID-Project) sends
``Keyboard`` reports (F13/F14, arrows) and ``Consumer`` reports (NEXT /
PREV / PLAY / VOL± / MUTE) on one USB interface; the kernel (hid-generic,
one input device per HID application) turns that into separate nodes,
e.g. "... Keyboard" and "... Consumer Control" (often also "System
Control" / "Mouse"). This listener used to open only the FIRST matching
node, and the order of /dev/input/event* is not fixed: on a boot where
that was the keyboard node, the music keys never reached evdev and only
worked through the kiosk browser — i.e. only while Chromium had keyboard
focus (after a tap on the screen). Now every node of the Arduino is read,
each by its own thread.

Falls back gracefully if evdev is not available or no device found.
"""

import threading
from typing import Any, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger

log = get_logger("input.arduino_hid")

try:
    import evdev
    from evdev import InputDevice, categorize, ecodes  # noqa: F401 — availability probe
    _EVDEV_AVAILABLE = True
except ImportError:
    _EVDEV_AVAILABLE = False
    log.info("evdev not installed — Arduino HID will be simulated")

# Arduino Pro Micro identifies with these USB IDs
ARDUINO_VENDOR_IDS = [0x2341, 0x1B4F, 0x2A03]  # Arduino, SparkFun, Arduino.org
ARDUINO_DEVICE_NAME_PATTERNS = ["Arduino", "Pro Micro", "Leonardo", "ATmega32U4"]


def _is_arduino(dev: Any) -> str:
    """Why ``dev`` is the Arduino ("name" / "vendor"), or "" if it is not."""
    name = str(getattr(dev, "name", "") or "")
    if any(pat.lower() in name.lower() for pat in ARDUINO_DEVICE_NAME_PATTERNS):
        return "name"
    info = getattr(dev, "info", None)
    if getattr(info, "vendor", None) in ARDUINO_VENDOR_IDS:
        return "vendor"
    return ""


def _has_keys(dev: Any) -> bool:
    """Does the node report EV_KEY at all? (Nodes without keys — e.g. a
    pure relative/absolute axis node — are skipped.) Unknown = yes."""
    try:
        caps = dev.capabilities()
    except Exception:
        return True
    return ecodes.EV_KEY in caps if isinstance(caps, dict) else True


def find_arduino_devices() -> list[Any]:
    """All evdev nodes of the Arduino (keyboard, consumer control, …),
    sorted by path so the log reads the same on every boot."""
    if not _EVDEV_AVAILABLE:
        return []
    found: list[Any] = []
    try:
        for path in sorted(evdev.list_devices()):
            try:
                dev = evdev.InputDevice(path)
            except Exception as e:
                log.debug("Cannot open %s: %s", path, e)
                continue
            why = _is_arduino(dev)
            if why and _has_keys(dev):
                log.info("Arduino found by %s: %s (%s)", why, dev.name, dev.path)
                found.append(dev)
            else:
                # Not ours: release the file descriptor at once.
                try:
                    dev.close()
                except Exception:
                    pass
        if not found:
            log.info("No Arduino HID device found")
    except Exception as e:
        log.warning("Error scanning input devices: %s", e)
    return found


def find_arduino_device() -> Optional[Any]:
    """The first Arduino node (kept for callers that want one device)."""
    devices = find_arduino_devices()
    for extra in devices[1:]:
        try:
            extra.close()
        except Exception:
            pass
    return devices[0] if devices else None


class ArduinoHidListener:
    """Listens for USB HID key events from the Arduino button controller.

    The Arduino reads two resistor-ladder pods and physical buttons,
    encoding each as a USB HID keycode. This listener captures those
    events via evdev (on EVERY input node of the Arduino, see the module
    docstring) and publishes raw keycodes to the event bus.
    """

    def __init__(self, event_bus: EventBus):
        self._event_bus = event_bus
        self._devices: list[Any] = find_arduino_devices()
        self._running = False
        self._threads: list[threading.Thread] = []

    @property
    def available(self) -> bool:
        return bool(self._devices)

    @property
    def listening(self) -> bool:
        """At least one node is open AND its reader thread still runs (a
        device lost mid-drive ends its thread; ``available`` stays True)."""
        return bool(self._running and self.available
                    and any(t.is_alive() for t in self._threads))

    @property
    def device_name(self) -> str:
        if not self._devices:
            return "none"
        return ", ".join(str(getattr(d, "name", "?")) for d in self._devices)

    def start(self) -> None:
        """Start listening for Arduino HID events (one thread per node)."""
        if self._running:
            return

        self._running = True

        if self.available:
            for dev in self._devices:
                t = threading.Thread(target=self._listen_loop, args=(dev,),
                                     name="arduino-hid", daemon=True)
                t.start()
                self._threads.append(t)
            log.info("Arduino HID listener started: %s", self.device_name)
        else:
            log.info("Arduino HID: no device (use keyboard fallback)")

    def stop(self) -> None:
        """Stop listening."""
        self._running = False
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []

    def _listen_loop(self, device: Any) -> None:
        """Read key presses from one input node."""
        try:
            for event in device.read_loop():
                if not self._running:
                    break
                if event.type == ecodes.EV_KEY and event.value == 1:  # Key press
                    self._event_bus.publish("input.raw_keycode", event.code)
                    log.debug("Arduino key: %d (%s)", event.code,
                              getattr(device, "name", "?"))
        except OSError as e:
            log.error("Arduino device lost (%s): %s", getattr(device, "name", "?"), e)
        except Exception as e:
            log.error("Arduino HID listener error (%s): %s", getattr(device, "name", "?"), e)
