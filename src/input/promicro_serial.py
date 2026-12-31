"""Pro Micro (rotary_encoder.ino v8.7) USB CDC serial — telemetry in,
whitelisted OSD / query commands out.

The Pro Micro is the button board: its keys reach BCM as a USB HID keyboard
(src/input/arduino_hid.py). Since firmware v8.7 the same USB device also
carries a CDC serial port (115200) with telemetry and a tiny command set;
until now nothing on the host read it (``arduino_serial`` reads the Nano
sensor_hub on its own port). This module reads it.

Lines from the board (the protocol: the header of
arduino/rotary_encoder/rotary_encoder.ino) — every one is untrusted, length
capped, matched against a strict pattern and range-checked; anything else
publishes NOTHING:

    LUX:<lx>                 float, one decimal, 0..200000 → ``promicro.lux``
    LUXSENS:<chip>@0x<addr>  BH1750@0x23|0x5C, VEML7700@0x10, or NONE
                             → ``promicro.lux_sensor`` ("" = none)
    GAUGE:F=<a>,T=<a>,V=<a>  raw ADC 0..1023 (fuel, coolant, gauge supply)
                             → ``promicro.gauge`` and, when the supply is
                             plausible, ``vehicle.gauge_ratio`` (F/V, T/V)
    REV:0|1                  reverse gear (FEATURE_REVERSE, on change and
                             every 2 s) → ``hal.reverse_gear`` (bool; False
                             also when the link is lost while it was True)
    LIGHT:<0-1023>           LDR (FEATURE_LIGHT) → ``arduino.light_level``
                             (the same topic as the Nano LDR — brightness.py
                             treats it as the "arduino" source)
    OSD:ACK UP|DN|TEST|PWR <n>, OSD:ACK HUP|HDN <ms>, OSD:ACK T <p> <g>, OSD:BUSY <n>,
    OSD:IDLE 0, OSD:STOP <n>, OSD:ERR RANGE|OFF
                             → ``promicro.osd`` {state, key, n}
    CAL:START SWC|PANEL / CAL:END OK|ABORT
                             → ``promicro.busy`` (True / False): the board
                             is in a blocking ladder calibration and answers
                             nothing (the OSD backend waits)
    ERR:CMD|ARG|LONG|CHAR|RATE|OFF  → ``promicro.cmd_error`` (code) + debug log
    FEAT: SWC PANEL STALK OSD(SWAP) LUX GAUGES …
                             → ``promicro.features`` (list of the known
                             feature names, the answer to ``VER?`` which is
                             sent on every connect: the boot copy of the
                             line is lost, the CDC port drops what was sent
                             before it was opened). FEAT PANEL only means
                             "compiled in" — see src/core/knob_panel.py
    PANEL: <key>             a press on the knob panel (ladder #2) →
                             ``promicro.panel_seen`` True (once) + debug log
    SWC:/STALK:/CMD:/BCM v…/HELP text   → debug log only

Commands to the board (:meth:`ProMicroSerialListener.send_command`) — a
fixed whitelist, nothing else is ever written (:data:`_COMMAND_RE`):

    OSD UP <1-64>, OSD DN <1-64>, OSD STOP, OSD?, OSD T <30-500> <50-2000>,
    OSD HOLD UP|DN <500-20000> (ms; only a board with OSD_HOLD in FEAT:),
    LUX?, GAUGE?, VER?

Never ``CAL``/``CAL2``/``RESET``/``RESET2`` (EEPROM wear, the board blocks
for minutes), never ``OSD PWR`` (the panel's Power key — the screen could go
dark while driving), never ``OSD TEST``. The firmware enforces its own
whitelist and a 10 commands/s limit; this writer adds its own token bucket
(:data:`CMD_RATE_MAX` per :data:`CMD_RATE_WINDOW_S`) so a bug in a caller
cannot trip the board's ``ERR:RATE``.

Which port
----------
``arduino.promicro.port`` (e.g. ``/dev/ttyBCM_PROMICRO`` from
config/udev/99-bcm-promicro.rules) is used as-is. Empty: the first entry of
``/dev/serial/by-id/`` whose name looks like a 32U4 board (Arduino Micro /
Leonardo / SparkFun Pro Micro) — found by NAME, nothing is opened to probe.
The port is opened at 115200 only: a 1200 baud open would reboot a 32U4
into its bootloader. Opening the CDC port (DTR) does not reset the 32U4.

Failsafe: the firmware itself releases every OSD output when the host goes
away (``USBDevice.configured()``) and after a reset its pins are Hi-Z, so a
lost USB link never leaves a panel key "pressed". Here, a lost port only
publishes ``promicro.connected`` False; the OSD backend then treats its
assumed level as unknown and re-homes after the next connect.

Thread model: one reader thread (reconnect loop with backoff, like
arduino_serial). ``send_command`` may be called from any thread except the
bus dispatcher (bounded: lock wait + write timeout, ~3 s at worst).
"""

from __future__ import annotations

import glob
import os
import re
import threading
import time
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.input.arduino_serial import (
    LOG_TEXT_MAX, _cfg_get, _LogLimiter, _valid_serial_port,
)

log = get_logger("input.promicro_serial")

try:
    import serial
    _SERIAL_AVAILABLE = True
except ImportError:
    _SERIAL_AVAILABLE = False

BAUD_RATE = 115200          # never 1200: that reboots a 32U4 into the bootloader
READ_TIMEOUT_S = 1.0
MAX_LINE_BYTES = 128        # longest real line: "GAUGE:F=1023,T=1023,V=1023" (26)
RECONNECT_MIN_S = 1.0
RECONNECT_MAX_S = 30.0
STABLE_SESSION_S = 60.0
LOST_LOG_S = 300.0
NOISE_LOG_S = 60.0
WRITE_TIMEOUT_S = 1.0
WRITE_LOCK_S = 2.0
#: Host-side command rate (the firmware allows 10/s).
CMD_RATE_MAX = 5
CMD_RATE_WINDOW_S = 1.0
#: CAL / CAL2 on the board blocks it for minutes (30 s per button without a
#: press). Without CAL:END (USB lost mid-calibration) "busy" ends by itself.
BUSY_MAX_S = 600.0

#: by-id names of 32U4 boards (Arduino Micro / Leonardo, SparkFun Pro Micro
#: and its clones that keep the Arduino descriptors). Case-insensitive.
BY_ID_GLOB = "/dev/serial/by-id/usb-*"
_BY_ID_NAME_RE = re.compile(
    r"usb-(?:Arduino|SparkFun)[^/]*(?:Micro|Leonardo|ProMicro|Pro_Micro)[^/]*-if0\d",
    re.IGNORECASE)

LUX_MAX = 200000.0
ADC_MAX = 1023
#: GAUGE?: ADC >= this = the divider output is saturated (Zener clamp or
#: above the reference) — the value is not a measurement.
ADC_SATURATED = 1020
#: The gauge divider on all three channels: 100 kΩ / 33 kΩ
#: (docs/SCHEMATY_POLACZEN.md §4.4.6). Only used for the supply VOLTAGE
#: estimate (plausibility, display); the ratios do not need it.
GAUGE_DIVIDER = (100.0 + 33.0) / 33.0
#: The gauge supply must look like a running car's 12 V system before any
#: ratio is published (ignition off, a loose tap or a Zener-clamped input
#: would otherwise turn into a "fuel level").
SUPPLY_V_MIN = 9.0
SUPPLY_V_MAX = 16.0
#: A sender wire cannot sit (much) above the gauge supply.
RATIO_MAX = 1.05

LUX_SENSORS = ("BH1750", "VEML7700")
OSD_STATES = ("ack", "busy", "idle", "stop", "err")
OSD_KEYS = ("UP", "DN", "HUP", "HDN", "TEST", "PWR", "T", "")
CMD_ERRORS = ("CMD", "ARG", "LONG", "CHAR", "RATE", "OFF")
#: Feature names the firmware's printVersion() can print (FEAT: line).
FEATURES = ("SWC", "PANEL", "STALK", "OSD", "OSD_SWAP", "OSD_HOLD", "OSD_POWER", "LUX", "GAUGES", "REVERSE", "LIGHT",
            "ENCODER", "BUTTONS", "MUSIC")
#: Key names of the knob panel (PANEL_NAMES in the firmware; MUTE only in
#: builds from before HOME took its place).
PANEL_KEYS = ("VOL+", "VOL-", "PLAY", "NEXT", "PREV", "HOME", "MUTE", "PICKUP",
              "HANGUP", "VOICE")

_LUX_RE = re.compile(r"(0|[1-9][0-9]{0,5})\.([0-9])")
_LUXSENS_RE = re.compile(r"(?:(BH1750)@0x(23|5C)|(VEML7700)@0x(10)|(NONE))")
_GAUGE_RE = re.compile(r"F=(0|[1-9][0-9]{0,3}),T=(0|[1-9][0-9]{0,3}),V=(0|[1-9][0-9]{0,3})")
_ADC_RE = re.compile(r"(0|[1-9][0-9]{0,3})")
_OSD_RE = re.compile(
    r"(?:ACK (UP|DN|TEST|PWR) (0|[1-9][0-9]?)"
    r"|ACK T ([1-9][0-9]{1,2}) ([1-9][0-9]{1,3})"
    r"|ACK (HUP|HDN) ([1-9][0-9]{2,4})"
    r"|BUSY (0|[1-9][0-9]{0,2})"
    r"|IDLE (0)"
    r"|STOP (0|[1-9][0-9]{0,2})"
    r"|ERR (RANGE|OFF))")
_CAL_RE = re.compile(r"(START (?:SWC|PANEL)|END (?:OK|ABORT))")

#: Everything send_command() may write (upper case, exactly this form).
_COMMAND_RE = re.compile(
    r"OSD (?:UP|DN) (?:[1-9]|[1-5][0-9]|6[0-4])"
    r"|OSD HOLD (?:UP|DN) (?:[5-9][0-9]{2}|[1-9][0-9]{3}|1[0-9]{4}|20000)"
    r"|OSD STOP|OSD\?|LUX\?|GAUGE\?|VER\?"
    r"|OSD T (?:[3-9][0-9]|[1-4][0-9]{2}|500) (?:[5-9][0-9]|[1-9][0-9]{2}|1[0-9]{3}|2000)")


# ── pure helpers (tested directly) ─────────────────────────────────────────


def parse_features(payload: str) -> list[str]:
    """``FEAT:`` payload → the known feature names, in order, without
    duplicates (``OSD(SWAP)`` → ``OSD`` and ``OSD_SWAP``). Unknown words are
    skipped; a payload with none of the known names raises ValueError."""
    out: list[str] = []
    for word in payload.split()[:32]:
        names = ("OSD", "OSD_SWAP") if word == "OSD(SWAP)" else (word,)
        for name in names:
            if name in FEATURES and name not in out:
                out.append(name)
    if not out:
        raise ValueError("no known feature")
    return out


def parse_panel_key(payload: str) -> str:
    """``PANEL:`` payload (`` VOL+`` or `` PLAY (dlugo) -> SLEEP``) → the
    key name; ValueError for anything else (e.g. the calibration texts)."""
    words = payload.split()
    if not words or words[0] not in PANEL_KEYS:
        raise ValueError("not a panel key")
    return words[0]


def parse_lux(payload: str) -> float:
    """``LUX:`` payload → lux. Raises ValueError unless ``<int>.<digit>``
    within 0..200000 (no exponent, no sign, no nan/inf)."""
    m = _LUX_RE.fullmatch(payload)
    if not m:
        raise ValueError("not <lx>.<d>")
    value = int(m.group(1)) + int(m.group(2)) / 10.0
    if value > LUX_MAX:
        raise ValueError("lux above 200000")
    return round(value, 1)


def parse_luxsens(payload: str) -> str:
    """``LUXSENS:`` payload → ``"BH1750@0x23"`` style text, ``""`` for NONE."""
    m = _LUXSENS_RE.fullmatch(payload)
    if not m:
        raise ValueError("unknown light sensor")
    if m.group(5):
        return ""
    chip = m.group(1) or m.group(3)
    addr = m.group(2) or m.group(4)
    return f"{chip}@0x{addr}"


def parse_gauge(payload: str) -> tuple[int, int, int]:
    """``GAUGE:`` payload → (fuel, coolant, supply) raw ADC, each 0..1023."""
    m = _GAUGE_RE.fullmatch(payload)
    if not m:
        raise ValueError("not F=<adc>,T=<adc>,V=<adc>")
    vals = tuple(int(g) for g in m.groups())
    if any(v > ADC_MAX for v in vals):
        raise ValueError("ADC above 1023")
    return vals  # type: ignore[return-value]


def adc_to_wire_v(adc: int) -> float:
    """Raw gauge ADC → volts on the car wire (5 V reference, 100k/33k).
    Approximate: the Pro Micro's 5 V from USB is not exact."""
    return adc * 5.0 / 1023.0 * GAUGE_DIVIDER


def gauge_ratios(f: int, t: int, v: int) -> Optional[dict]:
    """Ratiometric gauge readings, or None while the supply is implausible.

    ``fuel`` = F/V, ``coolant`` = T/V: the sender voltage as a fraction of
    the gauge supply — independent of the 12-14.5 V swing of the car and of
    the Pro Micro's own 5 V (all three go through the same divider and the
    same ADC reference). A channel that is saturated or above the supply
    (+5 %) is None. ``supply_v`` is an estimate for plausibility / display.
    """
    if v >= ADC_SATURATED or v <= 0:
        return None
    supply = adc_to_wire_v(v)
    if not SUPPLY_V_MIN <= supply <= SUPPLY_V_MAX:
        return None

    def ratio(x: int) -> Optional[float]:
        if x >= ADC_SATURATED:
            return None
        r = x / v
        return round(r, 4) if r <= RATIO_MAX else None

    return {"fuel": ratio(f), "coolant": ratio(t), "supply_v": round(supply, 2)}


def parse_osd(payload: str) -> dict:
    """``OSD:`` payload → ``{state, key, n}`` (state in :data:`OSD_STATES`).
    ``ACK T p g`` → key "T", n = press ms (g is not needed by the host)."""
    m = _OSD_RE.fullmatch(payload)
    if not m:
        raise ValueError("unknown OSD reply")
    g = m.groups()
    if g[0] is not None:
        n = int(g[1])
        if n > 64:
            raise ValueError("OSD count above 64")
        return {"state": "ack", "key": g[0], "n": n}
    if g[2] is not None:
        return {"state": "ack", "key": "T", "n": int(g[2])}
    if g[4] is not None:
        n = int(g[5])
        if n > 20000:
            raise ValueError("OSD hold above 20000 ms")
        return {"state": "ack", "key": g[4], "n": n}
    if g[6] is not None:
        return {"state": "busy", "key": "", "n": min(int(g[6]), 255)}
    if g[7] is not None:
        return {"state": "idle", "key": "", "n": 0}
    if g[8] is not None:
        return {"state": "stop", "key": "", "n": min(int(g[8]), 255)}
    return {"state": "err", "key": g[9], "n": 0}


def valid_command(line: Any) -> bool:
    """Is ``line`` one of the whitelisted host → board commands?"""
    return isinstance(line, str) and bool(_COMMAND_RE.fullmatch(line))


def find_promicro_port(glob_fn: Callable[[str], list] = glob.glob) -> Optional[str]:
    """First ``/dev/serial/by-id/`` entry named like a 32U4 board, or None.
    Name only — nothing is opened (an open would assert DTR on whatever it
    is; a 1200 baud open would even reboot a 32U4)."""
    try:
        paths = sorted(glob_fn(BY_ID_GLOB))
    except Exception:
        return None
    for p in paths:
        if isinstance(p, str) and _BY_ID_NAME_RE.fullmatch(os.path.basename(p)) \
                and _valid_serial_port(p):
            return p
    return None


class _TokenBucket:
    """At most ``rate`` events per ``window`` seconds (injected clock)."""

    def __init__(self, clock: Callable[[], float], rate: int, window: float) -> None:
        self._clock = clock
        self._rate = rate
        self._window = window
        self._times: list[float] = []

    def allow(self) -> bool:
        now = self._clock()
        self._times = [t for t in self._times if 0 <= now - t < self._window]
        if len(self._times) >= self._rate:
            return False
        self._times.append(now)
        return True


# ── the listener ───────────────────────────────────────────────────────────

_INSTANCE: Optional["ProMicroSerialListener"] = None
_INSTANCE_LOCK = threading.Lock()


def get_promicro() -> Optional["ProMicroSerialListener"]:
    """The running listener (started by the ``input`` module), or None."""
    with _INSTANCE_LOCK:
        return _INSTANCE


class ProMicroSerialListener:
    """Reads the Pro Micro's CDC port, publishes validated values (see the
    module docstring), writes whitelisted commands.

    Publishes: ``promicro.connected`` (bool, on change), ``promicro.lux``
    (float lx), ``promicro.lux_sensor`` (str, "" = none), ``promicro.gauge``
    ({f, t, v} raw), ``vehicle.gauge_ratio`` ({fuel, coolant, supply_v}),
    ``arduino.light_level`` (int, LIGHT:), ``promicro.osd`` ({state, key,
    n}), ``promicro.busy`` (bool), ``promicro.cmd_error`` (str code),
    ``promicro.features`` (list of str), ``promicro.panel_seen`` (True).
    """

    def __init__(self, event_bus: EventBus, config: Any = None, *,
                 port: Optional[str] = None,
                 serial_factory: Optional[Callable[..., Any]] = None,
                 clock: Callable[[], float] = time.monotonic,
                 glob_fn: Callable[[str], list] = glob.glob) -> None:
        self._bus = event_bus
        self._clock = clock
        self._serial_factory = serial_factory
        self._glob_fn = glob_fn
        self._running = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._connected: Optional[bool] = None
        self._busy = False
        self._busy_since: Optional[float] = None
        self._lux_sensor: Optional[str] = None
        self._features: Optional[list] = None
        self._panel_seen = False
        self._reverse: Optional[bool] = None
        self._noise_log = _LogLimiter(clock, NOISE_LOG_S)
        self._lost_log = _LogLimiter(clock, LOST_LOG_S)
        self._connected_log = _LogLimiter(clock, LOST_LOG_S)
        self._refused_log = _LogLimiter(clock, NOISE_LOG_S)
        self._ser_lock = threading.Lock()
        self._ser: Any = None
        self._rate = _TokenBucket(clock, CMD_RATE_MAX, CMD_RATE_WINDOW_S)
        self._rate_lock = threading.Lock()

        if port is None:
            port = _cfg_get(config, "arduino.promicro.port", "")
        self._port: Optional[str] = None
        self._port_source = "none"
        # No configured port: look in /dev/serial/by-id again on every
        # reconnect attempt (board enumerated late, re-plugged, reflashed).
        self._discover = not port
        if port:
            if _valid_serial_port(port):
                self._port, self._port_source = port, "config"
            else:
                log.error("arduino.promicro.port=%r is not a /dev/… path — Pro Micro serial "
                          "disabled", port)
        else:
            found = find_promicro_port(glob_fn)
            if found:
                self._port, self._port_source = found, "by-id"

    # ── properties ─────────────────────────────────────────────────────────

    @property
    def available(self) -> bool:
        return self._port is not None

    @property
    def port(self) -> Optional[str]:
        return self._port

    @property
    def connected(self) -> bool:
        return bool(self._connected)

    @property
    def busy(self) -> bool:
        """The board is in a blocking calibration (CAL:START … CAL:END)."""
        self._expire_busy()
        return self._busy

    @property
    def lux_sensor(self) -> Optional[str]:
        return self._lux_sensor

    # ── lifecycle ──────────────────────────────────────────────────────────

    def start(self) -> None:
        global _INSTANCE
        if self._running:
            return
        self._running = True
        self._stop_event.clear()
        with _INSTANCE_LOCK:
            _INSTANCE = self
        if self.available or self._discover:
            self._thread = threading.Thread(target=self._listen_loop, daemon=True,
                                            name="promicro-serial")
            self._thread.start()
        if self.available:
            log.info("Pro Micro serial listener started: %s (%s)", self._port,
                     self._port_source)
        elif self._discover:
            log.info("Pro Micro serial: no board in /dev/serial/by-id yet — looking again "
                     "every %.0f..%.0f s", RECONNECT_MIN_S, RECONNECT_MAX_S)

    def stop(self) -> None:
        global _INSTANCE
        self._running = False
        self._stop_event.set()
        with _INSTANCE_LOCK:
            if _INSTANCE is self:
                _INSTANCE = None
        if self._thread:
            self._thread.join(timeout=READ_TIMEOUT_S + 1.0)
            self._thread = None

    # ── writer ─────────────────────────────────────────────────────────────

    def send_command(self, line: str) -> bool:
        """Write ONE whitelisted command (:data:`_COMMAND_RE`); True when it
        was written. False when refused (not whitelisted, over the host rate
        limit, the board is busy calibrating), when the port is not open, or
        the lock / write timed out. Never raises."""
        if not valid_command(line):
            log.warning("Pro Micro: refused to send %r (not whitelisted)",
                        str(line)[:LOG_TEXT_MAX])
            return False
        if self.busy and line != "OSD STOP":
            log.debug("Pro Micro: board busy (calibration) — %s not sent", line)
            return False
        with self._rate_lock:
            if not self._rate.allow():
                self._refused_log(log.warning, "Pro Micro: command rate limit — %s not sent",
                                  line)
                return False
        data = (line + "\n").encode("ascii")
        if not self._ser_lock.acquire(timeout=WRITE_LOCK_S):
            return False
        try:
            ser = self._ser
            if ser is None:
                return False
            try:
                # write() only, no flush() (tcdrain is not bounded by
                # write_timeout — see arduino_serial.send_line).
                ser.write(data)
            except Exception as e:
                log.warning("Pro Micro: %s not sent: %s", line, type(e).__name__)
                return False
            return True
        finally:
            self._ser_lock.release()

    def _attach(self, ser: Any) -> None:
        try:
            ser.write_timeout = WRITE_TIMEOUT_S
        except Exception:
            pass
        with self._ser_lock:
            self._ser = ser

    def _detach(self) -> None:
        got = self._ser_lock.acquire(timeout=WRITE_LOCK_S + WRITE_TIMEOUT_S)
        try:
            self._ser = None
        finally:
            if got:
                self._ser_lock.release()

    # ── reader ─────────────────────────────────────────────────────────────

    def _open(self) -> Any:
        factory = self._serial_factory
        if factory is None:
            if not _SERIAL_AVAILABLE:
                raise OSError("pyserial is not installed")
            factory = serial.Serial
        return factory(self._port, BAUD_RATE, timeout=READ_TIMEOUT_S)

    def _set_connected(self, connected: bool) -> None:
        if connected != self._connected:
            self._connected = connected
            if not connected:
                # A board that vanished mid-calibration is not "busy" any
                # more — after the reconnect it starts fresh.
                self._set_busy(False)
                # Nobody would report "out of reverse" any more: do not leave
                # the camera on the screen for the rest of the drive.
                if self._reverse:
                    self._bus.publish("hal.reverse_gear", False)
                self._reverse = None
            self._bus.publish("promicro.connected", connected)

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self._busy_since = self._clock() if busy else None
            self._bus.publish("promicro.busy", busy)

    def _expire_busy(self) -> None:
        since = self._busy_since
        if self._busy and since is not None and self._clock() - since > BUSY_MAX_S:
            log.warning("Pro Micro: no CAL:END for %.0f s — assuming the calibration ended",
                        BUSY_MAX_S)
            self._set_busy(False)

    def _listen_loop(self) -> None:
        delay = RECONNECT_MIN_S
        failures = 0
        while self._running:
            if self._discover:
                found = find_promicro_port(self._glob_fn)
                if found != self._port and found:
                    log.info("Pro Micro serial: found %s (by-id)", found)
                self._port = found
                self._port_source = "by-id" if found else "none"
            if self._port is None:
                self._set_connected(False)
                if self._stop_event.wait(delay):
                    break
                delay = min(delay * 2, RECONNECT_MAX_S)
                continue
            try:
                ser = self._open()
            except Exception as e:
                self._set_connected(False)
                level = log.warning if failures == 0 else log.debug
                level("Pro Micro serial %s unavailable: %s — retrying in %.0f s",
                      self._port, e, delay)
                failures += 1
                if self._stop_event.wait(delay):
                    break
                delay = min(delay * 2, RECONNECT_MAX_S)
                continue
            self._attach(ser)
            self._set_connected(True)
            if failures:
                self._connected_log(log.info, "Pro Micro serial %s connected", self._port)
            # The board prints LUXSENS: only at boot / on a change — long
            # before BCM opens the port at power-on. Ask once per connect
            # (whitelisted, host rate limit; the extra "LUX: zakres" text
            # line of the reply is dropped by the parser as noise).
            self.send_command("LUX?")
            # The FEAT: line (which features the firmware has, e.g. the knob
            # panel ladder) is printed at boot too, and lost the same way.
            self.send_command("VER?")
            opened_at = self._clock()
            discard = False
            try:
                while self._running:
                    raw = ser.readline(MAX_LINE_BYTES)
                    self._expire_busy()
                    if not raw:
                        continue
                    complete = raw.endswith(b"\n")
                    if discard:
                        # Tail of an over-long line: never parsed as its own
                        # line (it could look like "OSD:IDLE 0" or "LUX:…").
                        discard = not complete
                        continue
                    if not complete and len(raw) >= MAX_LINE_BYTES:
                        discard = True
                        self._noise_log(log.debug, "Pro Micro: over-long line dropped")
                        continue
                    line = raw.decode("ascii", errors="replace").strip()
                    if line:
                        self.parse_line(line)
            except Exception as e:
                self._lost_log(log.warning, "Pro Micro serial %s lost: %s — reconnecting",
                               self._port, e)
            finally:
                self._detach()
                try:
                    ser.close()
                except Exception:
                    pass
                self._set_connected(False)
            if not self._running:
                break
            if self._clock() - opened_at >= STABLE_SESSION_S:
                delay, failures = RECONNECT_MIN_S, 0
            else:
                failures += 1
            if self._stop_event.wait(delay):
                break
            delay = min(delay * 2, RECONNECT_MAX_S)

    # ── parser ─────────────────────────────────────────────────────────────

    def parse_line(self, line: str) -> None:
        """One line (untrusted, at most :data:`MAX_LINE_BYTES`). Logged only
        as a cut ``repr``; unknown / malformed lines are rate-limited."""
        line = line[:MAX_LINE_BYTES]
        head, sep, payload = line.partition(":")
        try:
            if not sep:
                raise ValueError("no ':'")
            if head == "LUX":
                self._bus.publish("promicro.lux", parse_lux(payload))
            elif head == "GAUGE":
                f, t, v = parse_gauge(payload)
                self._bus.publish("promicro.gauge", {"f": f, "t": t, "v": v})
                ratios = gauge_ratios(f, t, v)
                if ratios is not None:
                    self._bus.publish("vehicle.gauge_ratio", ratios)
            elif head == "OSD":
                self._bus.publish("promicro.osd", parse_osd(payload))
            elif head == "LUXSENS":
                sensor = parse_luxsens(payload)
                if sensor != self._lux_sensor:
                    log.info("Pro Micro light sensor: %s", sensor or "none")
                self._lux_sensor = sensor
                self._bus.publish("promicro.lux_sensor", sensor)
            elif head == "REV":
                if payload not in ("0", "1"):
                    raise ValueError("not 0/1")
                reverse = payload == "1"
                if reverse != self._reverse:
                    log.info("Pro Micro: reverse gear %s", "on" if reverse else "off")
                self._reverse = reverse
                # Repeats too: modules.power ignores it until it is ACTIVE.
                self._bus.publish("hal.reverse_gear", reverse)
            elif head == "LIGHT":
                if not _ADC_RE.fullmatch(payload) or int(payload) > ADC_MAX:
                    raise ValueError("not 0..1023")
                self._bus.publish("arduino.light_level", int(payload))
            elif head == "CAL":
                if not _CAL_RE.fullmatch(payload):
                    raise ValueError("unknown CAL line")
                started = payload.startswith("START")
                log.info("Pro Micro: ladder calibration %s", "started — board busy"
                         if started else "ended")
                self._set_busy(started)
            elif head == "ERR":
                code = payload if payload in CMD_ERRORS else ""
                if not code:
                    raise ValueError("unknown ERR code")
                self._noise_log(log.debug, "Pro Micro refused a command: ERR:%s", code)
                self._bus.publish("promicro.cmd_error", code)
            elif head == "FEAT":
                feats = parse_features(payload)
                if feats != self._features:
                    log.info("Pro Micro features: %s", " ".join(feats))
                self._features = feats
                self._bus.publish("promicro.features", list(feats))
            elif head == "PANEL":
                log.debug("Pro Micro: %r", line[:LOG_TEXT_MAX])
                try:
                    parse_panel_key(payload)
                except ValueError:
                    pass                       # calibration / threshold text
                else:
                    if not self._panel_seen:
                        self._panel_seen = True
                        log.info("Pro Micro: knob panel key pressed — panel present")
                        self._bus.publish("promicro.panel_seen", True)
            elif head in ("SWC", "STALK", "CMD", "ADC", "LUXDBG"):
                log.debug("Pro Micro: %r", line[:LOG_TEXT_MAX])
            else:
                raise ValueError("unknown line")
        except (ValueError, IndexError) as e:
            self._noise_log(log.debug, "Pro Micro line ignored (%s): %r",
                            type(e).__name__, line[:LOG_TEXT_MAX])


def start_promicro_serial(event_bus: EventBus, config: Any) -> Optional[ProMicroSerialListener]:
    """Called by the ``input`` module when ``arduino.promicro.enabled`` is
    not False. Returns the started listener (also when no port was found —
    ``available`` False — so the module can report it)."""
    enabled = _cfg_get(config, "arduino.promicro.enabled", True)
    if enabled is False:
        log.info("Pro Micro serial: arduino.promicro.enabled is false")
        return None
    listener = ProMicroSerialListener(event_bus, config)
    listener.start()
    return listener
