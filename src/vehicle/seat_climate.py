"""Seat heating and ventilation (``modules.seat_climate``).

BCM's side of the seat controller (``arduino/seat_controller``, an Arduino
Nano of its own). The driver taps a seat in the side bars of the kiosk and
picks levels in the balloon that opens: heating for the whole seat,
ventilation for the backrest and the cushion separately (one fan each).
This module keeps the wanted levels, sends them every second and reads back
what the board really does. Wiring and first start: docs/FOTELE.md.

Who guarantees what
-------------------
The BOARD owns every safety cut-off (seat_logic.h): NTC temperature limits,
broken / detached sensor, shorted power switch, 60 min cap, battery voltage,
and "no command for 5 s → everything off". None of it depends on this file.
On top of that BCM:

* starts with everything off and never restores levels after a restart;
* switches heating off after ``heat_timeout_min`` (30) since the last tap;
* forgets the levels when the board disappears or reports a fault, so heat
  never comes back on its own — the driver has to ask again;
* switches everything off after the computer slept (S3), and
  :data:`IGNITION_OFF_S` after the ignition goes off
  (engine cranking is shorter than that);
* never runs heating and ventilation of one seat together (the air would
  cool the sensor, not the whole pad) — the last tap wins.

Port: ``seat_climate.port`` only, never a scan. Opening a CH340 port resets
whatever Nano is behind it, and SET lines must not reach another board, so
nothing is sent until the board has introduced itself (``READY:SEAT,1`` or
``PONG:SEAT,1``).

``seat_climate.simulation: true`` replaces the board with a small model, to
try the bars before the hardware exists. The state then says ``simulation``
and the bars show it.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from src.core.logger import get_logger

log = get_logger("vehicle.seat_climate")

CFG = "seat_climate"
TOPIC_STATE = "vehicle.seats"
SEATS = ("left", "right")
#: Heating is common to the whole seat, each ventilation zone has its own fan.
ZONES = ("back", "cushion")
KINDS = ("heat",) + ZONES
MAX_LEVEL = 3
BAUD = 115200
HELLO = ("READY:SEAT,1", "PONG:SEAT,1")
#: Faults the board can report (seat_logic.h fault_name).
FAULTS = ("SENSOR", "HOT", "NORISE", "TIME", "RUNAWAY", "LOWV",
          "FAN_BACK", "FAN_CUSHION", "FAN_BOTH")
#: Faults that end heating until the driver asks again. LOWV pauses by
#: itself and FAN_* is only a warning.
HEAT_FAULTS = ("SENSOR", "HOT", "NORISE", "TIME", "RUNAWAY")
STATUSES = ("no_port", "offline", "connecting", "ok", "simulation")

DEFAULT_VENT_PERCENT = (40, 70, 100)
SEND_EVERY_S = 1.0        # the board gives up after 5 s of silence
HELLO_TIMEOUT_S = 6.0     # opening resets the Nano: bootloader + setup
SILENCE_S = 4.0           # the board reports every second
READ_TIMEOUT_S = 0.1
WRITE_TIMEOUT_S = 1.0
IGNITION_OFF_S = 10.0
RETRY_S = (1.0, 2.0, 5.0, 10.0, 30.0)
MAX_LINE = 80


def _clock_boottime() -> float:
    """Monotonic seconds that keep counting through suspend (S3), so a sleep
    shows up as a gap and never as "heating for one more minute"."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def parse_status(line: str) -> Optional[tuple[str, dict]]:
    """``ST:L,2,100,315,0,0,0,0,OK`` → ``("left", {...})``; None = not valid."""
    if not line.startswith("ST:"):
        return None
    parts = line[3:].split(",")
    if len(parts) != 9 or parts[0] not in ("L", "P"):
        return None
    try:
        heat, duty = int(parts[1]), int(parts[2])
        fans, rpms = [int(v) for v in parts[4:6]], [int(v) for v in parts[6:8]]
        temp = None if parts[3] == "-" else int(parts[3]) / 10.0
    except ValueError:
        return None
    fault = "" if parts[8] == "OK" else parts[8]
    if not (0 <= heat <= MAX_LEVEL and 0 <= duty <= 100 and all(0 <= f <= 100 for f in fans)
            and min(rpms) >= 0) \
            or (fault and fault not in FAULTS):
        return None
    return ("left" if parts[0] == "L" else "right",
            {"heat": heat, "duty": duty, "temp": temp, "fans": fans, "rpm": rpms,
             "fault": fault})


def parse_vent_percent(value: Any) -> tuple[int, int, int]:
    """``seat_climate.vent_percent``: three rising ints 20..100, else the default."""
    if isinstance(value, (list, tuple)) and len(value) == MAX_LEVEL \
            and all(isinstance(v, int) and not isinstance(v, bool) and 20 <= v <= 100
                    for v in value) and list(value) == sorted(value):
        return tuple(value)
    if value is not None:
        log.warning("%s.vent_percent=%r is not three rising values 20..100 — using %s",
                    CFG, value, list(DEFAULT_VENT_PERCENT))
    return DEFAULT_VENT_PERCENT


class SimulatedBoard:
    """A pyserial stand-in: answers like the firmware, with a pad that warms
    up in about a minute. No faults — those are tested in the firmware."""

    _TARGET = (0.0, 32.0, 36.0, 40.0)

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._out = bytearray(b"READY:SEAT,1\n")
        self._set = [0] * 6
        self._temp = [18.0, 18.0]
        self._last = clock()

    def write(self, data: bytes) -> int:
        for line in data.decode("ascii").splitlines():
            if line == "PING":
                self._out += b"PONG:SEAT,1\n"
            elif line.startswith("SET:"):
                self._set = [int(v) for v in line[4:].split(",")]
        return len(data)

    def readline(self, limit: int = -1) -> bytes:
        now = self._clock()
        if now - self._last >= 1.0:
            dt, self._last = min(now - self._last, 5.0), now
            for i, name in enumerate("LP"):
                heat, back, cushion = self._set[3 * i:3 * i + 3]
                goal = self._TARGET[heat] if heat else (16.0 if back or cushion else 18.0)
                self._temp[i] += (goal - self._temp[i]) * min(1.0, dt / 20.0)
                duty = max(0, min(100, round((goal - self._temp[i]) * 33))) if heat else 0
                self._out += (f"ST:{name},{heat},{duty},{round(self._temp[i] * 10)},"
                              f"{back},{cushion},{back * 120},{cushion * 120},OK\n").encode()
            self._out += b"VB:13800\n"
        end = self._out.find(b"\n")
        if end < 0:
            time.sleep(READ_TIMEOUT_S)
            return b""
        line = bytes(self._out[:end + 1])
        del self._out[:end + 1]
        return line

    def close(self) -> None:
        pass


class SeatClimate:
    """See the module docstring. ``clock``: see :func:`_clock_boottime`."""

    def __init__(self, config: Any, event_bus: Any, *,
                 clock: Callable[[], float] = _clock_boottime,
                 serial_factory: Optional[Callable[[], Any]] = None) -> None:
        self._bus = event_bus
        self._clock = clock
        port = config.get(f"{CFG}.port", "")
        self._port = port if isinstance(port, str) and port.startswith("/dev/") else ""
        if port and not self._port:
            log.error("%s.port=%r is not a /dev/... path — not used", CFG, port)
        self._simulation = config.get(f"{CFG}.simulation", False) is True
        self._factory = serial_factory or self._open_port
        self._vent_percent = parse_vent_percent(config.get(f"{CFG}.vent_percent"))
        minutes = config.get(f"{CFG}.heat_timeout_min", 30)
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) \
                or not 5 <= minutes <= 60:
            log.warning("%s.heat_timeout_min=%r is not 5..60 — using 30", CFG, minutes)
            minutes = 30
        self._heat_timeout_s = minutes * 60.0

        self._lock = threading.Lock()
        self._wake = threading.Event()          # a tap: send at once
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status = "offline" if (self._port or self._simulation or serial_factory) \
            else "no_port"
        self._want = {s: dict.fromkeys(KINDS, 0) for s in SEATS}
        self._heat_until: dict = {s: None for s in SEATS}
        self._board: dict = {s: None for s in SEATS}
        self._fault = {s: "" for s in SEATS}    # last heat fault, until the next tap
        self._vbat_mv: Optional[int] = None
        self._ignition_off_at: Optional[float] = None
        self._last_tick: Optional[float] = None
        self._published: Optional[dict] = None

        event_bus.subscribe("vehicle.ignition", self._on_ignition)
        event_bus.subscribe("power.shutting_down", self._on_shutdown)
        self._publish()

    # ── lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> None:
        if self._status == "no_port":
            log.warning("Seat climate: %s.port is empty — set it (docs/FOTELE.md) or "
                        "switch %s.simulation on", CFG, CFG)
            return
        self._thread = threading.Thread(target=self._run, name="seat-climate", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Everything off, then close the port (the board also gives up on
        its own after 5 s without commands)."""
        self.all_off()
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    def _on_shutdown(self, topic: str, value: Any, ts: float = 0) -> None:
        if value:
            self.stop()

    def _on_ignition(self, topic: str, value: Any, ts: float = 0) -> None:
        with self._lock:
            if value:
                self._ignition_off_at = None
            elif self._ignition_off_at is None:
                self._ignition_off_at = self._clock()

    # ── commands (web server threads) ─────────────────────────────────────

    def set_levels(self, seat: Any, levels: Any) -> dict:
        """One tap: ``levels`` maps one or more of :data:`KINDS` to 0..3, e.g.
        ``{"heat": 2}`` or ``{"back": 1, "cushion": 1}``; kinds left out keep
        their level. ``{ok}`` or ``{ok: False, error}``: bad_request, offline."""
        if seat not in SEATS or not isinstance(levels, dict) or not levels \
                or any(kind not in KINDS or isinstance(level, bool)
                       or not isinstance(level, int) or not 0 <= level <= MAX_LEVEL
                       for kind, level in levels.items()):
            return {"ok": False, "error": "bad_request"}
        vent_on = any(levels.get(zone) for zone in ZONES)
        if vent_on and levels.get("heat"):
            return {"ok": False, "error": "bad_request"}    # mutually exclusive
        with self._lock:
            # Off is always accepted; on only when a board will carry it out.
            if any(levels.values()) and self._status not in ("ok", "simulation"):
                return {"ok": False, "error": "offline"}
            want = self._want[seat]
            want.update(levels)
            if levels.get("heat"):
                want.update(dict.fromkeys(ZONES, 0))
            elif vent_on:
                want["heat"] = 0
            if "heat" in levels or vent_on:
                self._fault[seat] = ""
            if not want["heat"]:
                self._heat_until[seat] = None
            elif "heat" in levels:
                self._heat_until[seat] = self._clock() + self._heat_timeout_s
        log.info("Seat %s: %s", seat, levels)
        self._wake.set()
        self._publish()
        return {"ok": True}

    def all_off(self) -> None:
        with self._lock:
            self._all_off_locked()
        self._wake.set()
        self._publish()

    def _all_off_locked(self) -> None:
        for seat in SEATS:
            self._want[seat] = dict.fromkeys(KINDS, 0)
            self._heat_until[seat] = None

    # ── state ─────────────────────────────────────────────────────────────

    def state(self) -> dict:
        now = self._clock()
        with self._lock:
            out: dict = {"status": self._status,
                         "vbat": round(self._vbat_mv / 1000.0, 1)
                         if self._vbat_mv is not None else None}
            for seat in SEATS:
                board = self._board[seat] or {}
                until = self._heat_until[seat]
                out[seat] = {
                    **self._want[seat],
                    "temp": round(board["temp"]) if board.get("temp") is not None else None,
                    "fault": self._fault[seat] or board.get("fault", ""),
                    "heat_left_min": max(1, round((until - now) / 60.0))
                    if until is not None else None,
                }
        return out

    def _publish(self) -> None:
        state = self.state()
        if state != self._published:
            self._published = state
            self._bus.publish(TOPIC_STATE, state)

    def _set_status(self, status: str) -> None:
        with self._lock:
            self._status = status
            if status not in ("ok", "simulation"):
                self._all_off_locked()
                self._board = {s: None for s in SEATS}
                self._vbat_mv = None
        self._publish()

    # ── worker ────────────────────────────────────────────────────────────

    def _open_port(self) -> Any:
        if self._simulation:
            return SimulatedBoard(self._clock)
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
                log.info("Seat controller connected (%s)",
                         "simulation" if self._simulation else self._port)
                self._set_status("simulation" if self._simulation else "ok")
                self._session(ser)
            except Exception as e:          # SerialException, OSError, no pyserial
                (log.warning if attempt == 0 else log.debug)(
                    "Seat controller on %s: %s", self._port or "?", e)
            finally:
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        log.debug("seat port close failed", exc_info=True)
                self._set_status("offline")
            if self._stop.wait(RETRY_S[min(attempt, len(RETRY_S) - 1)]):
                return
            attempt += 1

    def _lines(self, ser: Any, buf: bytearray) -> Optional[str]:
        """The next complete line, or None. ``readline`` returns half a line
        when its timeout falls inside one, so bytes are collected here."""
        buf += ser.readline(MAX_LINE)
        if not buf.endswith(b"\n"):
            if len(buf) > MAX_LINE:
                buf.clear()
            return None
        line = buf.decode("ascii", errors="replace").strip()
        buf.clear()
        return line

    def _handshake(self, ser: Any) -> None:
        """Wait for the board to say it is the seat controller. Only PING is
        sent before that."""
        buf = bytearray()
        deadline = self._clock() + HELLO_TIMEOUT_S
        next_ping = self._clock() + 2.0
        while not self._stop.is_set() and self._clock() < deadline:
            if self._lines(ser, buf) in HELLO:
                return
            if self._clock() >= next_ping:
                next_ping += 1.0
                ser.write(b"PING\n")
        raise OSError("the board did not introduce itself as the seat controller")

    def _session(self, ser: Any) -> None:
        """Send + read until stop() or an error (raised to the caller)."""
        buf = bytearray()
        heard = self._clock()
        sent = None
        while True:
            now = self._clock()
            stopping = self._stop.is_set()
            self._tick(now)
            if stopping or sent is None or now - sent >= SEND_EVERY_S or self._wake.is_set():
                self._wake.clear()
                ser.write(self.command_line().encode("ascii"))
                sent = now
            if stopping:
                return
            line = self._lines(ser, buf)
            if line and self._handle_line(line):
                heard = self._clock()
            if self._clock() - heard > SILENCE_S:
                raise OSError("the board went silent")

    def command_line(self) -> str:
        with self._lock:
            fields = []
            for seat in SEATS:
                want = self._want[seat]
                fields.append(want["heat"])
                fields += [self._vent_percent[want[z] - 1] if want[z] else 0 for z in ZONES]
        return "SET:%s\n" % ",".join(map(str, fields))

    def _tick(self, now: float) -> None:
        with self._lock:
            if self._last_tick is not None and now - self._last_tick > SILENCE_S:
                self._all_off_locked()      # the computer slept
            self._last_tick = now
            for seat in SEATS:
                until = self._heat_until[seat]
                if until is not None and now >= until:
                    log.info("Seat %s: heating off after %d min", seat,
                             round(self._heat_timeout_s / 60))
                    self._want[seat]["heat"] = 0
                    self._heat_until[seat] = None
            if self._ignition_off_at is not None \
                    and now - self._ignition_off_at >= IGNITION_OFF_S:
                self._all_off_locked()
        self._publish()

    def _handle_line(self, line: str) -> bool:
        """One line from the board; True = it was a valid report."""
        if line in HELLO and line.startswith("READY"):
            # The board restarted by itself (brown-out, watchdog): like a
            # lost connection, the driver has to ask for heat again.
            log.warning("Seat controller restarted — everything off")
            self.all_off()
            return True
        if line.startswith("VB:") and line[3:].isdigit():
            with self._lock:
                self._vbat_mv = int(line[3:])
            return True
        parsed = parse_status(line)
        if parsed is None:
            return False
        seat, report = parsed
        with self._lock:
            self._board[seat] = report
            fault = report["fault"]
            # ``heat`` still wanted: a fault left over from before the last
            # tap is not taken for a new one once the board has cleared it.
            if fault in HEAT_FAULTS and self._want[seat]["heat"]:
                log.warning("Seat %s: heating stopped by the controller (%s)", seat, fault)
                self._fault[seat] = fault
                self._want[seat]["heat"] = 0
                self._heat_until[seat] = None
                self._wake.set()            # heat 0 at once clears the latch
        return True


_instance: Optional[SeatClimate] = None


def get_seat_climate() -> Optional[SeatClimate]:
    """The running module (web_viewer), or None."""
    return _instance


def start_seat_climate(config: Any, event_bus: Any, hal: Any = None, **_kwargs: Any) -> SeatClimate:
    """Entry point of the module registry (modules_catalog ``seat_climate``)."""
    global _instance
    _instance = SeatClimate(config, event_bus)
    _instance.start()
    return _instance
