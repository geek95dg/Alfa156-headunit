"""Bluetooth steering wheel remote — listen for BT HID events via evdev.

Scans for paired BT HID input devices and forwards key events
to the ActionDispatcher via the event bus.

Entry point: start_input() in this module is called from main.py.
"""

import threading
from typing import Any, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.input.action_dispatch import ActionDispatcher
from src.input.arduino_hid import ArduinoHidListener
from src.input.arduino_serial import ArduinoSerialListener, owned_serial_ports
from src.input.voice_aa import VoiceAAHandler

log = get_logger("input.bt_remote")

try:
    import evdev
    from evdev import InputDevice, ecodes  # noqa: F401 — availability probe
    _EVDEV_AVAILABLE = True
except ImportError:
    _EVDEV_AVAILABLE = False

# BT HID remotes typically have "remote" or "bluetooth" in the name
BT_REMOTE_PATTERNS = ["remote", "bluetooth", "bt", "steering", "media"]


def find_bt_remote() -> Optional[Any]:
    """Find a BT HID remote among input devices."""
    if not _EVDEV_AVAILABLE:
        return None

    try:
        devices = [evdev.InputDevice(path) for path in evdev.list_devices()]
        for dev in devices:
            name_lower = dev.name.lower()
            # Skip Arduino devices (handled by arduino_hid)
            if any(p in name_lower for p in ["arduino", "pro micro", "leonardo"]):
                continue
            if any(pat in name_lower for pat in BT_REMOTE_PATTERNS):
                log.info("BT remote found: %s (%s)", dev.name, dev.path)
                return dev
        log.info("No BT HID remote found")
    except Exception as e:
        log.warning("Error scanning for BT remote: %s", e)
    return None


class BTRemoteListener:
    """Listens for Bluetooth HID remote key events.

    Publishes raw keycodes to the event bus for ActionDispatcher.
    """

    def __init__(self, event_bus: EventBus):
        self._event_bus = event_bus
        self._device: Optional[Any] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None

        self._device = find_bt_remote()

    @property
    def available(self) -> bool:
        return self._device is not None

    @property
    def device_name(self) -> str:
        if self._device:
            return self._device.name
        return "none"

    def start(self) -> None:
        """Start listening for BT remote events."""
        if self._running:
            return

        self._running = True

        if self.available:
            self._thread = threading.Thread(target=self._listen_loop, daemon=True)
            self._thread.start()
            log.info("BT remote listener started: %s", self.device_name)
        else:
            log.info("BT remote: no device paired")

    def stop(self) -> None:
        """Stop listening."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _listen_loop(self) -> None:
        """Read events from the BT HID device."""
        try:
            for event in self._device.read_loop():
                if not self._running:
                    break
                if event.type == ecodes.EV_KEY and event.value == 1:  # Key press
                    self._event_bus.publish("input.raw_keycode", event.code)
                    log.debug("BT remote key: %d", event.code)
        except OSError as e:
            log.error("BT remote device lost: %s", e)
            self._running = False
        except Exception as e:
            log.error("BT remote listener error: %s", e)
            self._running = False


def start_input(config: Any, event_bus: EventBus, hal: Any = None,
                **kwargs) -> None:
    """Entry point called from main.py to start the input module."""
    # Knob focus (src/input/knob_focus.py): while the kiosk's Audio screen
    # holds a lease, the panel knob's VOL+/VOL- move a slider instead of the
    # volume. prefer_evdev is late-bound: arduino_hid is created below, and
    # whether it is listening decides which copy of a detent counts (evdev
    # or the kiosk's).
    from src.input.knob_focus import KnobFocus, dedup_from_config, ttl_from_config
    hid_ref: dict = {}
    knob_focus = KnobFocus(
        event_bus,
        ttl_s=ttl_from_config(config),
        dedup_s=dedup_from_config(config),
        prefer_evdev=lambda: bool(getattr(hid_ref.get("hid"), "listening", False)),
    )

    # Action dispatcher (keycode → event bus actions)
    dispatcher = ActionDispatcher(event_bus, knob_focus=knob_focus)

    # Bridge orphaned SWC actions (media skip, phone answer/hangup) to their
    # real handlers. Without this the wheel next/prev/pickup/hangup do nothing.
    from src.input.input_bridge import InputBridge
    input_bridge = InputBridge(event_bus, config)

    # Arduino HID (resistor-ladder buttons → USB HID keycodes)
    arduino_hid = ArduinoHidListener(event_bus)
    arduino_hid.start()
    hid_ref["hid"] = arduino_hid

    # Arduino serial listener (light sensor, sensor_hub telemetry, BATT: +
    # debug). The config picks the port: arduino.sensor_hub_port, or probing
    # (arduino.probe_ports) that keeps away from ports of enabled modules.
    # Pro Micro CDC serial (v8.7: LUX:, GAUGE:, OSD: replies; whitelisted
    # OSD commands back) — its own port, found by udev symlink / by-id name.
    # Started first so the sensor_hub probe (if ever switched on) keeps
    # away from it.
    from src.input.promicro_serial import start_promicro_serial
    promicro = None
    try:
        promicro = start_promicro_serial(event_bus, config)
    except Exception:
        log.exception("Pro Micro serial failed to start (non-critical)")
    exclude = owned_serial_ports(config)
    if promicro is not None and promicro.port:
        exclude = exclude + [promicro.port]
    arduino_serial = ArduinoSerialListener(event_bus, config, exclude=exclude)
    arduino_serial.start()

    # Voice-AA handler (duck audio + tap AA mic on SWC voice button)
    voice_aa = VoiceAAHandler(config, event_bus)

    # BT steering wheel remote
    bt_remote = BTRemoteListener(event_bus)
    bt_remote.start()

    log.info("Input module running (arduino_hid=%s, light_sensor=%s, bt_remote=%s)",
             "active" if arduino_hid.available else "simulated",
             "active" if arduino_serial.available else "disabled",
             "active" if bt_remote.available else "simulated")

    event_bus.publish("input._internals", {
        "dispatcher": dispatcher,
        "input_bridge": input_bridge,
        "arduino_hid": arduino_hid,
        "arduino_serial": arduino_serial,
        "promicro_serial": promicro,
        "bt_remote": bt_remote,
        "voice_aa": voice_aa,
        "knob_focus": knob_focus,
    })
