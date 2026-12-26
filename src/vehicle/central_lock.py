"""Always-on Nano (Domain A) serial bridge.

Talks to the always-on Arduino Nano running
``arduino/output_controller/output_controller.ino`` over USB serial
(``/dev/ttyBCM_NANO`` by default, 9600 baud, JSON lines). That name comes
from ``config/udev/99-bcm-nano-output.rules``: both Nanos have the same
CH340 chip, so a bare ``/dev/ttyUSBn`` could be the sensor hub.

The module is named ``central_lock`` for historical reasons — the
original concept replaced the OEM Alfa 156 central lock. That has been
dropped: the original lock system stays untouched. This module now
handles the smaller set of features the Nano actually owns:

  - Display backlight PWM (forwarded from ``power.backlight_brightness``
    events, which originate in ``src/power/brightness.py``).
  - Window remote events from the secondary 433 MHz keyfob.
  - BLE-gated trunk events.
  - Window code / BLE tag learning (driven from the Settings screen or
    a console one-shot).

A lost port (cable, CH340 reset, USB re-enumeration) is closed and reopened
with a 1 -> 30 s backoff. Opening the port resets the Nano through DTR and its
backlight PWM starts at 0, so the last brightness is sent again after every
``ready`` event.
"""

import json
import re
import threading
import time

from src.core.logger import get_logger

log = get_logger("nano_bridge")

DEFAULT_PORT = "/dev/ttyBCM_NANO"
DEFAULT_BAUD = 9600
READ_TIMEOUT_S = 1.0        # read() timeout, also bounds how long stop() waits
WRITE_TIMEOUT_S = 1.0       # a stalled adapter must not block the event bus
RECONNECT_MIN_S = 1.0
RECONNECT_MAX_S = 30.0
STABLE_SESSION_S = 60.0     # a session at least this long resets the backoff
MAX_LINE_BYTES = 512        # the longest real line (status) is ~250 bytes

_MAC_RE = re.compile(r"[0-9A-Fa-f]{12}")
#: Same range as BLE_RSSI_MIN/MAX in arduino/output_controller/output_logic.h
RSSI_MIN, RSSI_MAX = -120, -20


class CentralLockModule:
    """Serial bridge to the always-on Nano (Domain A).

    Event bus subscriptions
    -----------------------
    - ``power.backlight_brightness`` (dict ``{display, brightness}``) →
      forwarded to the Nano as ``{"cmd":"backlight",…}``.
    - ``vehicle.cmd.trunk`` → no-op (the Nano fires its trunk relay
      autonomously when the BLE-gated button is pressed). Kept as a
      subscription so legacy callers don't blow up.
    - ``vehicle.cmd.learn_window`` (str slot, e.g. ``"FL_DOWN"``) →
      sends ``{"cmd":"learn_window","slot":…}``.
    - ``vehicle.cmd.learn_ble`` → sends ``{"cmd":"learn_ble"}``.
    - ``vehicle.cmd.set_ble_mac`` (str 12 hex chars) → sends
      ``{"cmd":"set_ble_mac","mac":…}``.
    - ``vehicle.cmd.set_ble_rssi`` (int dBm) → sends
      ``{"cmd":"set_ble_rssi","threshold":…}``.
    - ``vehicle.cmd.set_nano_policy`` (dict with ``window_down_needs_tag``
      and/or ``trunk_ble``, both bool) → sends ``{"cmd":"set_policy",…}``.

    Events published
    ----------------
    - ``vehicle.window`` ({"slot": str, "phase": "press"|"release"})
    - ``vehicle.window_denied`` (dict {"reason": str}) — lowering refused,
      no BLE tag nearby
    - ``vehicle.trunk`` (dict {"opened": True, "rssi": int})
    - ``vehicle.trunk_denied`` (dict {"reason": str, "rssi": int|None})
    - ``vehicle.ble_learned`` (dict {"mac": str, "rssi": int})
    - ``vehicle.window_code_learned`` (dict {"slot": str, "code": int})
    - ``vehicle.rf_unknown`` (int code)
    """

    def __init__(self, config, event_bus, hal, serial_factory=None):
        self.config = config
        self.bus = event_bus
        self.hal = hal
        self._stop_event = threading.Event()
        self._thread = None
        self._serial = None
        self._serial_factory = serial_factory
        self._port = config.get("central_lock.port", DEFAULT_PORT)
        self._baud = config.get("central_lock.baudrate", DEFAULT_BAUD)
        self._write_lock = threading.Lock()
        self._backlight = {}        # display → last brightness, for "ready"

        # Backlight: forward from the BrightnessController's events
        self.bus.subscribe("power.backlight_brightness", self._on_backlight)

        # Configuration / learning entry points (driven from Settings UI)
        self.bus.subscribe(
            "vehicle.cmd.learn_window",
            lambda t, v, ts: self.learn_window(v if isinstance(v, str) else ""),
        )
        self.bus.subscribe(
            "vehicle.cmd.learn_ble",
            lambda t, v, ts: self.learn_ble(),
        )
        self.bus.subscribe(
            "vehicle.cmd.set_ble_mac",
            lambda t, v, ts: self.set_ble_mac(v if isinstance(v, str) else ""),
        )
        self.bus.subscribe(
            "vehicle.cmd.set_ble_rssi",
            lambda t, v, ts: self.set_ble_rssi(v if v is not None else -80),
        )
        self.bus.subscribe(
            "vehicle.cmd.set_nano_policy",
            lambda t, v, ts: self.set_policy(**v) if isinstance(v, dict) else None,
        )

    def start(self):
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._read_loop,
                                        name="nano-bridge", daemon=True)
        self._thread.start()
        log.info("Nano bridge started (port %s)", self._port)

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            # The reader closes the port itself; read() returns within 1 s.
            thread.join(timeout=READ_TIMEOUT_S + WRITE_TIMEOUT_S + 1)
        self._thread = None

    # ------------------------------------------------------------------
    # Serial plumbing
    # ------------------------------------------------------------------
    def _open(self):
        factory = self._serial_factory
        if factory is None:
            import serial
            factory = serial.Serial
        return factory(self._port, self._baud, timeout=READ_TIMEOUT_S,
                       write_timeout=WRITE_TIMEOUT_S)

    def _send(self, cmd_dict):
        with self._write_lock:
            ser = self._serial
            if ser is None:
                log.debug("Nano cmd (mock): %s", cmd_dict)
                return
            try:
                ser.write((json.dumps(cmd_dict) + "\n").encode())
            except Exception as e:      # SerialTimeoutException, OSError
                # The reader sees the dead port on its next read and reopens it.
                log.warning("Nano cmd %s not sent: %s",
                            cmd_dict.get("cmd"), type(e).__name__)
                return
        log.debug("Nano cmd: %s", cmd_dict)

    def _read_loop(self):
        """Open → read until error → close → wait (1 → 30 s) → reopen."""
        delay = RECONNECT_MIN_S
        warned = False              # one warning per outage, the rest is debug
        while not self._stop_event.is_set():
            opened_at = time.monotonic()
            ser = None
            try:
                ser = self._open()
                with self._write_lock:
                    self._serial = ser
                (log.debug if warned else log.info)(
                    "Connected to Nano on %s", self._port)
                self._read_session(ser)
            except Exception as e:      # SerialException, OSError, no pyserial
                if ser is not None and time.monotonic() - opened_at >= STABLE_SESSION_S:
                    delay = RECONNECT_MIN_S
                    warned = False
                (log.debug if warned else log.warning)(
                    "Nano %s on %s: %s — retrying in %.0f s",
                    "lost" if ser is not None else "not available",
                    self._port, e, delay)
                warned = True
            finally:
                with self._write_lock:
                    self._serial = None
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass
            if self._stop_event.wait(delay):
                break
            delay = min(delay * 2, RECONNECT_MAX_S)

    def _read_session(self, ser):
        """Read lines until stop() or a port error (raised to the caller).

        Bytes are collected here: readline() returns HALF a line when its
        timeout falls in the middle of one, and both halves would be lost.
        """
        buf = bytearray()
        while not self._stop_event.is_set():
            chunk = ser.readline(MAX_LINE_BYTES)
            if not chunk:
                continue
            buf += chunk
            if buf.endswith(b"\n"):
                self._handle_line(bytes(buf))
                buf.clear()
            elif len(buf) > MAX_LINE_BYTES:
                buf.clear()             # noise without line ends

    def _handle_line(self, raw):
        """One serial line → event. Line noise never breaks the session."""
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except (ValueError, RecursionError):
            return
        if not isinstance(data, dict):
            return
        try:
            self._handle_response(data)
        except Exception:
            log.exception("Nano event failed: %.64r", data)

    # ------------------------------------------------------------------
    # Inbound event dispatch
    # ------------------------------------------------------------------
    def _handle_response(self, data):
        event = data.get("event")
        if event == "window":
            self.bus.publish("vehicle.window", {
                "slot": data.get("slot"), "phase": "press",
            })
        elif event == "window_release":
            self.bus.publish("vehicle.window", {
                "slot": data.get("slot"), "phase": "release",
            })
        elif event == "window_denied":
            self.bus.publish("vehicle.window_denied", {
                "reason": data.get("reason"),
            })
        elif event == "trunk":
            self.bus.publish("vehicle.trunk", {
                "opened": True, "rssi": data.get("rssi"),
            })
        elif event == "trunk_denied":
            self.bus.publish("vehicle.trunk_denied", {
                "reason": data.get("reason"),
                "rssi": data.get("rssi"),
            })
        elif event == "ble_learned":
            self.bus.publish("vehicle.ble_learned", {
                "mac": data.get("mac"),
                "rssi": data.get("rssi"),
            })
            log.info("BLE tag learned: %s (RSSI %s)",
                     data.get("mac"), data.get("rssi"))
        elif event == "learned":
            self.bus.publish("vehicle.window_code_learned", {
                "slot": data.get("slot"),
                "code": data.get("code"),
            })
            log.info("Window code learned: %s = %s",
                     data.get("slot"), data.get("code"))
        elif event == "rf_unknown":
            self.bus.publish("vehicle.rf_unknown", data.get("code"))
        elif event == "ready":
            log.info("Nano ready: %s", data.get("fw"))
            for display, brightness in list(self._backlight.items()):
                self._send_backlight(display, brightness)
        elif event == "error":
            log.warning("Nano error: %s", data.get("msg"))

    # ------------------------------------------------------------------
    # Event-bus → Nano forwarders
    # ------------------------------------------------------------------
    def _on_backlight(self, topic, value, timestamp):
        if isinstance(value, dict):
            display = value.get("display")
            try:
                brightness = int(value.get("brightness"))
            except (TypeError, ValueError, OverflowError):
                return
            if display:
                if display in ("both", "all"):
                    self._backlight.clear()
                self._backlight[display] = brightness
                self._send_backlight(display, brightness)

    def _send_backlight(self, display, brightness):
        self._send({
            "cmd": "backlight",
            "display": display,
            "brightness": brightness,
        })

    # ------------------------------------------------------------------
    # Public API (also driven via cmd.* event bus topics above)
    # ------------------------------------------------------------------
    def learn_window(self, slot):
        if not slot:
            log.warning("learn_window called with empty slot")
            return
        self._send({"cmd": "learn_window", "slot": slot})

    def learn_ble(self):
        self._send({"cmd": "learn_ble"})

    def set_ble_mac(self, mac):
        if not _MAC_RE.fullmatch(mac or ""):
            log.warning("set_ble_mac requires 12 hex chars, got %r", mac)
            return
        self._send({"cmd": "set_ble_mac", "mac": mac})

    def set_ble_rssi(self, threshold):
        try:
            value = int(threshold)
        except (TypeError, ValueError, OverflowError):
            value = 0
        if not RSSI_MIN <= value <= RSSI_MAX:
            log.warning("set_ble_rssi requires %d..%d dBm, got %r",
                        RSSI_MIN, RSSI_MAX, threshold)
            return
        self._send({"cmd": "set_ble_rssi", "threshold": value})

    def set_policy(self, window_down_needs_tag=None, trunk_ble=None):
        """Change the Nano's protection switches; None leaves one as it is."""
        policy = {k: v for k, v in (("window_down_needs_tag", window_down_needs_tag),
                                    ("trunk_ble", trunk_ble)) if v is not None}
        if not policy or not all(isinstance(v, bool) for v in policy.values()):
            log.warning("set_policy requires true/false, got %r", policy)
            return
        self._send({"cmd": "set_policy", **policy})

    def ping(self):
        self._send({"cmd": "ping"})


def start_central_lock(config, event_bus, hal, **kwargs):
    """Module registry entry point."""
    mod = CentralLockModule(config, event_bus, hal)
    mod.start()
    return mod
