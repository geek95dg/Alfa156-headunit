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

The board can vanish and come back: after a suspend, a USB glitch or a
firmware upload the old nodes are dead and new ones appear. A watcher thread
then looks for them again (every RESCAN_MIN_S, slowing down to RESCAN_MAX_S),
also when the board was missing at BCM start.

Falls back gracefully if evdev is not available or no device found.
"""

import logging
import threading
from typing import Any, Iterable, Optional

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


#: Looking for a lost board (s): first pause, longest pause.
RESCAN_MIN_S = 2.0
RESCAN_MAX_S = 30.0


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


def find_arduino_devices(skip: Iterable[str] = (), quiet: bool = False) -> list[Any]:
    """All evdev nodes of the Arduino (keyboard, consumer control, …),
    sorted by path so the log reads the same on every boot. ``skip``: paths
    already being read; ``quiet``: a repeated scan, "none found" only as debug."""
    if not _EVDEV_AVAILABLE:
        return []
    found: list[Any] = []
    try:
        for path in sorted(set(evdev.list_devices()) - set(skip)):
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
            log.log(logging.DEBUG if quiet else logging.INFO, "No Arduino HID device found")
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
        self._stop_event = threading.Event()
        #: Reader threads by node path (a dead thread = a lost node).
        self._threads: dict[str, threading.Thread] = {}
        self._watcher: Optional[threading.Thread] = None

    @property
    def available(self) -> bool:
        return bool(self._devices)

    @property
    def listening(self) -> bool:
        """At least one node is open AND its reader thread still runs (a
        device lost mid-drive ends its thread; ``available`` stays True)."""
        return bool(self._running and self.available
                    and any(t.is_alive() for t in list(self._threads.values())))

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
        self._stop_event.clear()

        for dev in self._devices:
            self._read(dev)
        if _EVDEV_AVAILABLE:
            self._watcher = threading.Thread(target=self._watch_loop,
                                             name="arduino-hid-watch", daemon=True)
            self._watcher.start()
        if self.available:
            log.info("Arduino HID listener started: %s", self.device_name)
        else:
            log.info("Arduino HID: no device (use keyboard fallback)")

    def stop(self) -> None:
        """Stop listening."""
        self._running = False
        self._stop_event.set()
        if self._watcher is not None:
            self._watcher.join(timeout=2.0)
            self._watcher = None
        for t in self._threads.values():
            t.join(timeout=2.0)
        self._threads = {}

    def _read(self, dev: Any) -> None:
        """Start the reader thread of one node."""
        t = threading.Thread(target=self._listen_loop, args=(dev,),
                             name="arduino-hid", daemon=True)
        self._threads[dev.path] = t
        t.start()

    def _watch_loop(self) -> None:
        """Reopen the board after it was lost (or plugged in late)."""
        delay = RESCAN_MIN_S
        settled = bool(self._threads)
        while not self._stop_event.wait(delay):
            if settled and all(t.is_alive() for t in self._threads.values()):
                delay = RESCAN_MIN_S
                continue
            try:
                found = self.rescan()
            except Exception:
                log.exception("Arduino HID rescan failed")
                found = False
            # The board's nodes do not appear all at once: after a find look
            # once more, and rest only when a scan brings nothing new.
            settled = bool(self._threads) and not found
            delay = RESCAN_MIN_S if self._threads else min(delay * 2, RESCAN_MAX_S)

    def rescan(self) -> bool:
        """Drop dead nodes and open new ones. True = something was opened."""
        alive = {p for p, t in self._threads.items() if t.is_alive()}
        kept = []
        for dev in self._devices:
            if dev.path in alive:
                kept.append(dev)
                continue
            try:
                dev.close()
            except Exception:
                pass
        fresh = find_arduino_devices(skip=alive, quiet=True)
        self._threads = {p: t for p, t in self._threads.items() if p in alive}
        self._devices = kept + fresh
        for dev in fresh:
            self._read(dev)
        if fresh:
            log.info("Arduino HID listening again: %s", self.device_name)
        return bool(fresh)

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
