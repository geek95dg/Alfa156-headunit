"""Parking sensors (``modules.parking``): real distances or none at all.

The car's four original 3-wire sensors hang on an Arduino Nano of their own
(``arduino/parking_sensors``); wiring, the bench test and the numbers for
``parking.pulse``: docs/CZUJNIKI_PARKOWANIA.md. This module opens that port,
hands the board the pulse settings, lets it measure while reverse is engaged
and publishes what it reports:

* ``parking.distances`` — metres, four values left to right as seen from the
  driver's seat; :data:`CLEAR_M` = nothing in range, ``None`` = NOT KNOWN
  (no board, no answer, short). ``None`` is never to be drawn as free space.
* ``parking.state`` — ``{"status": ..., "sensors": [...]}`` with
  :data:`STATUSES` and, per sensor, ``ok | clear | fault | unknown``.
* ``parking.active`` — True only while distances really come in: it also
  lowers the music (src/audio/ducking.py).
* ``parking.zones`` / ``parking.min_distance`` / ``parking.min_zone`` as in
  distance.py, from the sensors that answer.

``parking.source``: ``auto`` = this board on the M910q and HC-SR04 on GPIO on
the Orange Pi; ``simulator`` = MADE-UP distances, for a bench only.

Port: ``parking.port`` only, never a scan (opening a CH340 port resets the
Nano behind it). Nothing but PING is sent before the board introduces itself.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from src.core.logger import get_logger
from src.parking.distance import Zone, classify_distance

log = get_logger("parking.sensors")

CFG = "parking"
SOURCES = ("auto", "serial", "gpio", "simulator")
STATUSES = ("no_port", "offline", "connecting", "uncalibrated", "ok", "simulation")
BAUD = 115200
HELLO = ("READY:PDC,1", "PONG:PDC,1")
CHANNELS = 4
CLEAR_M = 2.5             # "nothing in range", as HC-SR04 reported it
FILTER_SIZE = 3           # median of the last readings of a sensor
FAULT_AFTER = 3           # that many readings without an answer = a fault

KEEP_S = 1.0              # RUN:1 / PING; the board stops after 3 s of silence
HELLO_TIMEOUT_S = 6.0     # opening resets the Nano: bootloader + setup
STALE_S = 1.0             # no distances for this long → not known
SILENCE_S = 4.0
READ_TIMEOUT_S = 0.1
WRITE_TIMEOUT_S = 1.0
RETRY_S = (1.0, 2.0, 5.0, 10.0, 30.0)
MAX_LINE = 80

#: Reading of one channel: metres, or one of these.
CLEAR, FAULT = "clear", "fault"


def parse_distances(line: str) -> Optional[list]:
    """``PDC:83,-,E,S`` → ``[0.83, "clear", "fault", "fault"]``; None = not valid."""
    if not line.startswith("PDC:"):
        return None
    parts = line[4:].split(",")
    if len(parts) != CHANNELS:
        return None
    out: list = []
    for part in parts:
        if part == "-":
            out.append(CLEAR)
        elif part in ("E", "S"):
            out.append(FAULT)
        elif part.isascii() and part.isdigit() and len(part) <= 3:
            # 0 would read as "no value" on the screens
            out.append(max(0.01, int(part) / 100.0))
        else:
            return None
    return out


def _is_int(value: Any, lo: int, hi: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and lo <= value <= hi


def pulse_command(config: Any) -> Optional[str]:
    """``parking.pulse`` → ``CFG:...`` for the board; None = not calibrated
    yet (``width_us: 0``) or out of range. Same limits as parking_logic.h."""
    width = config.get(f"{CFG}.pulse.width_us", 0)
    if width == 0 and not isinstance(width, bool):
        return None
    count = config.get(f"{CFG}.pulse.count", 1)
    gap = config.get(f"{CFG}.pulse.gap_us", 0)
    blank = config.get(f"{CFG}.pulse.blank_us", 1200)
    if not (_is_int(width, 20, 5000) and _is_int(count, 1, 2)
            and _is_int(gap, 20 if count == 2 else 0, 5000) and _is_int(blank, 300, 5000)):
        log.error("%s.pulse is out of range — parking sensors stay off "
                  "(docs/CZUJNIKI_PARKOWANIA.md)", CFG)
        return None
    return f"CFG:{width},{count},{gap},{blank}"


def channel_order(config: Any) -> tuple[int, ...]:
    """``parking.order``: board channels (1..4) from the car's left to right."""
    order = config.get(f"{CFG}.order", None)
    if order is None:
        return (0, 1, 2, 3)
    if isinstance(order, (list, tuple)) and all(_is_int(v, 1, CHANNELS) for v in order) \
            and sorted(order) == [1, 2, 3, 4]:
        return tuple(v - 1 for v in order)
    log.error("%s.order=%r is not the numbers 1..4 in some order — using 1,2,3,4", CFG, order)
    return (0, 1, 2, 3)


class SensorFilter:
    """Median per sensor. A single missed answer keeps the last value; a
    sensor that stays silent becomes a fault, never free space."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._values: list[list[float]] = [[] for _ in range(CHANNELS)]
        self._missed = [0] * CHANNELS

    def feed(self, readings: list) -> list[dict]:
        """``[{"m": metres or None, "state": ok|clear|fault|unknown}, ...]``"""
        out = []
        for i, reading in enumerate(readings):
            values = self._values[i]
            if reading == FAULT:
                self._missed[i] += 1
                if self._missed[i] >= FAULT_AFTER:
                    values.clear()
            else:
                self._missed[i] = 0
                values.append(CLEAR_M if reading == CLEAR else reading)
                del values[:-FILTER_SIZE]
            if values:
                # The nearer of the two middle ones while the window fills up
                m = sorted(values)[(len(values) - 1) // 2]
                out.append({"m": m, "state": "clear" if m >= CLEAR_M else "ok"})
            else:
                out.append({"m": None, "state": "fault" if self._missed[i] >= FAULT_AFTER
                            else "unknown"})
        return out


UNKNOWN = [{"m": None, "state": "unknown"}] * CHANNELS


class ParkingSensors:
    """See the module docstring."""

    def __init__(self, config: Any, event_bus: Any, *,
                 clock: Callable[[], float] = time.monotonic,
                 serial_factory: Optional[Callable[[], Any]] = None) -> None:
        self._bus = event_bus
        self._clock = clock
        port = config.get(f"{CFG}.port", "")
        self._port = port if isinstance(port, str) and port.startswith("/dev/") else ""
        if port and not self._port:
            log.error("%s.port=%r is not a /dev/... path — not used", CFG, port)
        self._factory = serial_factory or self._open_port
        self._pulse = pulse_command(config)
        self._order = channel_order(config)
        self._filter = SensorFilter()
        self._status = "offline" if (self._port or serial_factory) else "no_port"
        self._reverse = False
        self._active = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        # Both, as CameraController does: modules.power is off in the car and
        # the Pro Micro publishes the raw signal.
        for topic in ("power.reverse_gear", "hal.reverse_gear"):
            event_bus.subscribe(topic, self._on_reverse)
            last = event_bus.get_last(topic)        # reverse engaged before BCM started
            self._reverse = self._reverse or bool(last and last[0])
        event_bus.subscribe("power.shutting_down", self._on_shutdown)
        self._publish(UNKNOWN)

    # ── lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> None:
        if self._status == "no_port":
            log.warning("Parking sensors: %s.port is empty — nothing to read "
                        "(docs/CZUJNIKI_PARKOWANIA.md)", CFG)
            return
        self._thread = threading.Thread(target=self._run, name="parking", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    def _on_shutdown(self, topic: str, value: Any, ts: float = 0) -> None:
        if value:
            self.stop()

    def _on_reverse(self, topic: str, value: Any, ts: float = 0) -> None:
        self._reverse = bool(value)     # the worker picks it up within 0.1 s

    # ── publishing (worker thread) ────────────────────────────────────────

    def _publish(self, sensors: list[dict]) -> None:
        metres = [s["m"] for s in sensors]
        self._bus.publish("parking.state", {"status": self._status,
                                            "sensors": [s["state"] for s in sensors]})
        self._bus.publish("parking.distances", metres)
        known = [m for m in metres if m is not None]
        if known:
            self._bus.publish("parking.zones", [
                classify_distance(m).value if m is not None else None for m in metres])
            self._bus.publish("parking.min_distance", min(known))
            self._bus.publish("parking.min_zone", classify_distance(min(known)).value)
        else:
            self._bus.publish("parking.zones", [None] * CHANNELS)
            self._bus.publish("parking.min_distance", CLEAR_M)
            self._bus.publish("parking.min_zone", Zone.SAFE.value)

    def _set_active(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self._bus.publish("parking.active", active)

    def _forget(self) -> None:
        """Distances are not known (any more)."""
        self._filter.reset()
        self._set_active(False)
        self._publish(UNKNOWN)

    def _set_status(self, status: str) -> None:
        if status != self._status:
            self._status = status
            self._forget()

    # ── worker ────────────────────────────────────────────────────────────

    def _open_port(self) -> Any:
        import serial
        return serial.Serial(self._port, BAUD, timeout=READ_TIMEOUT_S,
                             write_timeout=WRITE_TIMEOUT_S)

    def _run(self) -> None:
        attempt = 0
        while not self._stop.is_set():
            ser = None
            try:
                ser = self._factory()
                self._set_status("connecting")
                self._handshake(ser)
                attempt = 0
                log.info("Parking sensors connected (%s)", self._port or "?")
                self._session(ser)
            except Exception as e:          # SerialException, OSError, no pyserial
                (log.warning if attempt == 0 else log.debug)(
                    "Parking sensors on %s: %s", self._port or "?", e)
            finally:
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        log.debug("parking port close failed", exc_info=True)
                self._set_status("offline")
            if self._stop.wait(RETRY_S[min(attempt, len(RETRY_S) - 1)]):
                return
            attempt += 1

    @staticmethod
    def _line(ser: Any, buf: bytearray) -> Optional[str]:
        """The next complete line, or None (``readline`` returns half a line
        when its timeout falls inside one)."""
        buf += ser.readline(MAX_LINE)
        if not buf.endswith(b"\n"):
            if len(buf) > MAX_LINE:
                buf.clear()
            return None
        line = buf.decode("ascii", errors="replace").strip()
        buf.clear()
        return line

    def _handshake(self, ser: Any) -> None:
        buf = bytearray()
        deadline = self._clock() + HELLO_TIMEOUT_S
        next_ping = self._clock() + 2.0
        while not self._stop.is_set() and self._clock() < deadline:
            if self._line(ser, buf) in HELLO:
                return
            if self._clock() >= next_ping:
                next_ping += 1.0
                ser.write(b"PING\n")
        raise OSError("the board did not introduce itself as the parking sensors")

    def _session(self, ser: Any) -> None:
        """Until stop() or an error (raised to the caller)."""
        buf = bytearray()
        heard = measured = self._clock()
        sent = None                       # when the last keep-alive went out
        running = False
        if self._pulse is None:
            log.warning("Parking sensors: %s.pulse is not set — run the bench test "
                        "(docs/CZUJNIKI_PARKOWANIA.md)", CFG)
            self._set_status("uncalibrated")
        else:
            ser.write(f"{self._pulse}\n".encode("ascii"))
        while not self._stop.is_set():
            now = self._clock()
            want = self._reverse and self._status == "ok"
            if want != running or sent is None or now - sent >= KEEP_S:
                if want:
                    ser.write(b"RUN:1\n")
                else:
                    ser.write(b"RUN:0\nPING\n")
                if want != running:
                    running = want
                    measured = now
                    self._forget()
                sent = now
            line = self._line(ser, buf)
            now = self._clock()
            if line in HELLO:
                heard = now
                if line.startswith("READY") and self._pulse is not None:
                    # The board restarted by itself and forgot the settings.
                    log.warning("Parking sensor board restarted")
                    self._set_status("connecting")
                    ser.write(f"{self._pulse}\n".encode("ascii"))
            elif line == "CFG:OK":
                heard = now
                self._set_status("ok")
            elif line and running:
                readings = parse_distances(line)
                if readings is not None:
                    heard = measured = now
                    self._set_active(True)
                    self._publish(self._filter.feed([readings[i] for i in self._order]))
            if running and self._active and now - measured > STALE_S:
                self._forget()            # an old distance is worse than none
            if now - heard > SILENCE_S:
                raise OSError("the board went silent")
        ser.write(b"RUN:0\n")


def resolve_source(config: Any) -> str:
    source = config.get(f"{CFG}.source", "auto")
    if source not in SOURCES:
        log.error("%s.source=%r is not one of %s — using auto", CFG, source, "/".join(SOURCES))
        source = "auto"
    if source == "auto":
        return "serial" if config.platform == "x86" else "gpio"
    return source


def start_parking(config: Any, event_bus: Any, hal: Any = None, **_kwargs: Any) -> Any:
    """Entry point of the module registry (modules_catalog ``parking``)."""
    source = resolve_source(config)
    if source == "serial":
        sensors = ParkingSensors(config, event_bus)
        sensors.start()
        return sensors
    from src.parking.simulator import ParkingSystem
    system = ParkingSystem(config, event_bus, hal, simulate=source == "simulator")
    if source == "simulator":
        log.warning("parking.source: simulator — the distances on the screen are MADE UP")
        event_bus.publish("parking.state", {"status": "simulation",
                                            "sensors": ["ok"] * CHANNELS})
        system.activate()
    return system
