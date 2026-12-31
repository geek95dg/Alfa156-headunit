"""Bosch EDC15C7 ECU specific PID definitions and data reader.

The EDC15C7 is the engine ECU in the Alfa Romeo 156 1.9 JTD 8V.
This module defines the local identifiers for reading live data
and provides decoding functions for each parameter.

The local identifiers in ``PIDS`` are the ones of the built-in simulator.
The real ones are not published anywhere we know of: they are found in the
car (docs/KLINE_SNIFFING.md) and written to ``obd.pids`` in the config, see
:func:`load_live_pids`. On a real ECU only those are read, so the dashboard
never shows a number decoded from a guessed identifier.
"""

import math
import threading
import time
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.obd.dtc import describe
from src.obd.kwp2000 import KWP2000

log = get_logger("obd.edc15c7")


# EDC15C7 Local Identifier definitions
# Format: (local_id, name, event_topic, decode_function, unit)
class PID:
    """PID definition for an ECU parameter."""

    def __init__(
        self,
        local_id: int,
        name: str,
        event_topic: str,
        decode: Callable[[bytes], float],
        unit: str,
    ) -> None:
        self.local_id = local_id
        self.name = name
        self.event_topic = event_topic
        self.decode = decode
        self.unit = unit


def _decode_rpm(data: bytes) -> float:
    """Decode RPM (2 bytes, big-endian, × 0.25)."""
    if len(data) < 2:
        return 0.0
    return ((data[0] << 8) | data[1]) * 0.25


def _decode_coolant_temp(data: bytes) -> float:
    """Decode coolant temperature (1 byte, offset -40°C)."""
    if len(data) < 1:
        return 0.0
    return data[0] - 40.0


def _decode_fuel_rate(data: bytes) -> float:
    """Decode fuel rate in L/h (2 bytes, big-endian, × 0.01)."""
    if len(data) < 2:
        return 0.0
    return ((data[0] << 8) | data[1]) * 0.01


def _decode_injector_qty(data: bytes) -> float:
    """Decode injector quantity in mg/stroke (2 bytes, × 0.01)."""
    if len(data) < 2:
        return 0.0
    return ((data[0] << 8) | data[1]) * 0.01


def _decode_battery_voltage(data: bytes) -> float:
    """Decode battery voltage (1 byte, × 0.1)."""
    if len(data) < 1:
        return 0.0
    return data[0] * 0.1


def _decode_turbo_pressure(data: bytes) -> float:
    """Decode turbo boost pressure in mbar (2 bytes, big-endian)."""
    if len(data) < 2:
        return 0.0
    return (data[0] << 8) | data[1]


def _decode_vehicle_speed(data: bytes) -> float:
    """Decode vehicle speed in km/h (1 byte)."""
    if len(data) < 1:
        return 0.0
    return float(data[0])


def _decode_intake_air_temp(data: bytes) -> float:
    """Decode intake air temperature (1 byte, offset -40°C)."""
    if len(data) < 1:
        return 0.0
    return data[0] - 40.0


def _decode_throttle_position(data: bytes) -> float:
    """Decode throttle/pedal position in % (1 byte, × 0.4)."""
    if len(data) < 1:
        return 0.0
    return data[0] * 0.4


# Define all PIDs for the Bosch EDC15C7
PIDS = [
    PID(0x01, "Engine RPM", "obd.rpm", _decode_rpm, "rpm"),
    PID(0x02, "Vehicle Speed", "obd.speed", _decode_vehicle_speed, "km/h"),
    PID(0x03, "Coolant Temperature", "obd.coolant_temp", _decode_coolant_temp, "°C"),
    PID(0x04, "Fuel Rate", "obd.fuel_rate", _decode_fuel_rate, "L/h"),
    PID(0x05, "Injector Quantity", "obd.injector_qty", _decode_injector_qty, "mg/st"),
    PID(0x06, "Battery Voltage", "obd.battery_voltage", _decode_battery_voltage, "V"),
    PID(0x07, "Turbo Pressure", "obd.turbo_pressure", _decode_turbo_pressure, "mbar"),
    PID(0x08, "Intake Air Temp", "obd.intake_air_temp", _decode_intake_air_temp, "°C"),
    PID(0x09, "Throttle Position", "obd.throttle_position", _decode_throttle_position, "%"),
]

# Lookup by local ID
PID_MAP = {pid.local_id: pid for pid in PIDS}

# Default active PIDs for round-robin polling (most important parameters)
DEFAULT_ACTIVE_PIDS = [0x01, 0x02, 0x03, 0x04, 0x06]


# Topics that obd.pids may feed: everything the simulator provides plus what
# the dashboard reads only from a real ECU (both in bar).
# Cruise control: the topics the instrument display (src/dashboard/esp32_link.py)
# listens to. SWITCH_TOPICS are on/off and read one bit.
SWITCH_TOPICS = {"vehicle.cruise", "vehicle.ac"}
# Gauges that must not lag: read between every two of the slower values.
FAST_TOPICS = {"obd.rpm", "obd.speed", "obd.boost", "obd.boost_wanted", "obd.injector_qty"}

# Fuel flow from the injected quantity: the ECU gives mg per injection, and
# each of the 4 cylinders gets one injection every two turns of the crankshaft.
INJECTIONS_PER_REV = 2
DIESEL_KG_PER_L = 0.835
# Two readings further apart than this say nothing about the time between them.
FUEL_GAP_S = 3.0
FUEL_RATE_TOPIC = "obd.fuel_rate"       # l/h, None = not known any more
FUEL_USED_TOPIC = "obd.fuel_used"       # litres since the BCM started


def fuel_rate_lph(mg_per_injection: float, rpm: float) -> float:
    """Fuel flow in l/h from the injected quantity and the engine speed."""
    grams_per_hour = mg_per_injection / 1000.0 * rpm * INJECTIONS_PER_REV * 60.0
    return max(0.0, grams_per_hour / 1000.0 / DIESEL_KG_PER_L)


class FuelMeter:
    """Fuel flow and litres burnt, worked out from two ECU readings.

    Feed it every ``obd.rpm`` and ``obd.injector_qty``; ``take`` returns what
    to publish. The litres are the ECU's own idea of the injected fuel, which
    drifts with worn injectors: src/trip/fuel_log.py corrects them by what
    was really poured into the tank.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._rpm: Optional[tuple[float, float]] = None     # value, time
        self._rate: Optional[tuple[float, float]] = None
        self.litres = 0.0

    def take(self, topic: str, value: float) -> dict[str, float]:
        now = self._clock()
        if topic == "obd.rpm":
            self._rpm = (value, now)
            return {}
        if topic != "obd.injector_qty" or self._rpm is None \
                or now - self._rpm[1] > FUEL_GAP_S:
            return {}
        rate = fuel_rate_lph(value, self._rpm[0])
        if self._rate is not None and now - self._rate[1] <= FUEL_GAP_S:
            self.litres += (rate + self._rate[0]) / 2 * (now - self._rate[1]) / 3600.0
        self._rate = (rate, now)
        return {FUEL_RATE_TOPIC: round(rate, 2), FUEL_USED_TOPIC: self.litres}

    def lost(self) -> dict[str, None]:
        """The link is gone: the flow is unknown, the litres stay."""
        known, self._rpm, self._rate = self._rate is not None, None, None
        return {FUEL_RATE_TOPIC: None} if known else {}
LIVE_TOPICS = {pid.event_topic for pid in PIDS} | SWITCH_TOPICS \
    | {"obd.boost", "obd.odometer", "obd.oil_pressure", "vehicle.cruise_set_speed"} \
    | {"obd.boost_wanted", "obd.rail_pressure", "obd.rail_wanted"} \
    | {"obd.air_mass", "obd.air_wanted"}    # nothing reads these; still allowed in obd.pids


def _live_pid(entry: Any) -> PID:
    """Build a PID from one obd.pids entry; ValueError says what is wrong."""
    if not isinstance(entry, dict):
        raise ValueError("wpis nie jest mapą {topic: ..., id: ...}")
    unknown = set(entry) - {"topic", "id", "pos", "bytes", "scale", "offset", "signed", "bit",
                            "invert"}
    if unknown:
        raise ValueError(f"nieznane pola: {sorted(map(str, unknown))}")
    topic = entry.get("topic")
    if topic not in LIVE_TOPICS:
        raise ValueError(f"topic {topic!r} spoza listy {sorted(LIVE_TOPICS)}")

    def integer(key: str, default: Optional[int], low: int, high: int) -> int:
        value = entry.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"{key} = {value!r}, ma być liczbą całkowitą {low}..{high}")
        return value

    def number(key: str, default: float) -> float:
        value = entry.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            raise ValueError(f"{key} = {value!r} nie jest liczbą")
        return float(value)

    local_id = integer("id", None, 0x00, 0xFF)
    pos = integer("pos", 0, 0, 252)
    if (topic in SWITCH_TOPICS) != ("bit" in entry):
        raise ValueError(f"pole bit: wymagane dla {sorted(SWITCH_TOPICS)}, nigdzie indziej")
    if topic in SWITCH_TOPICS:
        bit, invert = integer("bit", None, 0, 7), entry.get("invert") is True

        def switch(data: bytes) -> bool:
            if len(data) <= pos:
                raise ValueError(f"odpowiedź ma {len(data)} B, potrzeba {pos + 1}")
            return bool(data[pos] >> bit & 1) != invert

        return PID(local_id, topic, topic, switch, "")
    size = integer("bytes", 1, 1, 4)
    scale, offset = number("scale", 1.0), number("offset", 0.0)
    signed = entry.get("signed") is True

    def decode(data: bytes) -> float:
        chunk = data[pos:pos + size]
        if len(chunk) < size:
            raise ValueError(f"odpowiedź ma {len(data)} B, potrzeba {pos + size}")
        return int.from_bytes(chunk, "big", signed=signed) * scale + offset

    return PID(local_id, topic, topic, decode, "")


def load_live_pids(entries: Any) -> list[PID]:
    """Read ``obd.pids`` from the config. A bad entry is logged and skipped.

    Each entry: ``{topic: obd.rpm, id: 0x0B, pos: 0, bytes: 2, scale: 0.25,
    offset: 0, signed: false}``; value = raw * scale + offset, where raw is
    ``bytes`` bytes (big-endian) from position ``pos`` of the answer.
    An on/off topic takes ``bit: 0..7`` (and ``invert: true``) instead:
    ``{topic: vehicle.cruise, id: 0x21, pos: 3, bit: 4}``.
    """
    if entries is None:
        return []
    if not isinstance(entries, list):
        log.error("obd.pids ma być listą — pomijam")
        return []
    pids = []
    for number, entry in enumerate(entries, 1):
        try:
            pids.append(_live_pid(entry))
        except ValueError as exc:
            log.error("obd.pids, wpis %d pominięty: %s", number, exc)
    return pids


def dtc_to_code(raw: int) -> str:
    """Convert a 16-bit DTC to its display code (e.g. 0x0380 -> 'P0380')."""
    letter = "PCBU"[(raw >> 14) & 0x03]
    return (f"{letter}{(raw >> 12) & 0x03}"
            f"{(raw >> 8) & 0x0F:X}{(raw >> 4) & 0x0F:X}{raw & 0x0F:X}")


# Common trouble codes on the Bosch EDC15C7 (Alfa 156 1.9 JTD 8V).
# Codes outside this map still display with their P-code, just without
# a description.
DTC_DESCRIPTIONS = {
    "P0100": "Mass air flow (MAF) sensor circuit",
    "P0105": "Manifold absolute pressure sensor circuit",
    "P0110": "Intake air temperature sensor circuit",
    "P0115": "Engine coolant temperature sensor circuit",
    "P0120": "Accelerator pedal position sensor circuit",
    "P0180": "Fuel temperature sensor circuit",
    "P0190": "Fuel rail pressure sensor circuit",
    "P0201": "Injector circuit — cylinder 1",
    "P0202": "Injector circuit — cylinder 2",
    "P0203": "Injector circuit — cylinder 3",
    "P0204": "Injector circuit — cylinder 4",
    "P0215": "Engine shutoff solenoid",
    "P0235": "Turbocharger boost pressure sensor circuit",
    "P0243": "Turbocharger wastegate solenoid",
    "P0335": "Crankshaft position sensor circuit",
    "P0380": "Glow plug circuit",
    "P0400": "EGR flow malfunction",
    "P0500": "Vehicle speed sensor",
    "P0560": "System voltage malfunction",
    "P0606": "ECU processor fault",
}


class EDC15C7Reader:
    """Continuously polls the EDC15C7 ECU and publishes data to event bus.

    Polls the identifiers round-robin and sends testerPresent every
    2 seconds. start() runs it in its own thread; the supervisor of the real
    link (src/obd/link.py) calls :meth:`poll_until_lost` from its thread.
    """

    KEEPALIVE_S = 2.0
    MAX_SILENCES = 5        # unanswered requests in a row = link lost

    def __init__(
        self,
        kwp: KWP2000,
        event_bus: EventBus,
        active_pids: Optional[list[int]] = None,
        live_pids: Optional[list[PID]] = None,
    ) -> None:
        """
        Args:
            active_pids: identifiers from the built-in (simulator) table.
            live_pids: definitions for a real ECU; replaces the table, and
                an empty list means "keep the session, read no values".
        """
        self.kwp = kwp
        self.bus = event_bus
        if live_pids is None:
            live_pids = [PID_MAP[i] for i in active_pids or DEFAULT_ACTIVE_PIDS
                         if i in PID_MAP]
        # Several values may sit in one answer: ask for it once
        self._plan: dict[int, list[PID]] = {}
        for pid in live_pids:
            self._plan.setdefault(pid.local_id, []).append(pid)
        self._bad_decode: set[str] = set()      # topics already reported
        # The simulator's table has a fuel flow of its own
        topics = {pid.event_topic for pid in live_pids}
        self._fuel = FuelMeter() if FUEL_RATE_TOPIC not in topics else None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._poll_interval = 0.06  # KWP2000 P3min is 55 ms; MES asks as often

        # Latest values cache
        self.values: dict[str, float] = {}

        # DTC requests are serviced INSIDE the poll loop so the serial
        # link is never used from two threads at once. The web endpoint
        # publishes obd.dtc.read_request / obd.dtc.clear_request; the
        # poll loop answers with obd.dtc.codes / obd.dtc.cleared.
        self._dtc_read_pending = False
        self._dtc_clear_pending = False
        event_bus.subscribe("obd.dtc.read_request", self._on_dtc_read_request)
        event_bus.subscribe("obd.dtc.clear_request", self._on_dtc_clear_request)

    def _on_dtc_read_request(self, topic, value, ts=None) -> None:
        self._dtc_read_pending = True

    def _on_dtc_clear_request(self, topic, value, ts=None) -> None:
        self._dtc_clear_pending = True

    def drop_dtc_requests(self) -> None:
        """Forget requests made while there was no link: nobody waits for
        them any more, and codes must not be cleared long after the tap."""
        self._dtc_read_pending = False
        self._dtc_clear_pending = False

    def _service_dtc_requests(self) -> None:
        """Handle pending DTC read/clear inside the polling thread."""
        if self._dtc_clear_pending:
            self._dtc_clear_pending = False
            ok = self.kwp.clear_dtcs()
            self.bus.publish("obd.dtc.cleared", ok)
            self._dtc_read_pending = True  # re-read to confirm

        if self._dtc_read_pending:
            self._dtc_read_pending = False
            raw_dtcs = self.kwp.read_dtcs()
            if raw_dtcs is None:
                self.bus.publish("obd.dtc.codes", None)  # comms failure
                return
            codes = []
            for raw, status in raw_dtcs:
                code = dtc_to_code(raw)
                codes.append({
                    "code": code,
                    "status": status,
                    "desc": DTC_DESCRIPTIONS.get(code, ""),
                    **describe(code, status),
                })
            self.bus.publish("obd.dtc.codes", codes)

    def start(self) -> None:
        """Start the polling thread."""
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        log.info("EDC15C7 reader started (polling %d PIDs)", len(self._plan))

    def stop(self) -> None:
        """Stop the polling thread."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
        log.info("EDC15C7 reader stopped")

    def _poll_loop(self) -> None:
        """Thread body of start(): keep polling, pause when nothing answers."""
        while self._running:
            self.poll_until_lost(lambda: self._running)
            if self._running:
                log.error("Too many consecutive errors, pausing polling")
                time.sleep(1.0)

    def _publish(self, local_id: int, raw: bytes) -> None:
        for pid in self._plan[local_id]:
            try:
                value = pid.decode(raw)
            except Exception as exc:
                if pid.event_topic not in self._bad_decode:
                    self._bad_decode.add(pid.event_topic)
                    log.error("Cannot decode PID 0x%02X (%s): %s",
                              local_id, pid.name, exc)
                continue
            self.values[pid.event_topic] = value
            self.bus.publish(pid.event_topic, value)
            if self._fuel is not None:
                for topic, derived in self._fuel.take(pid.event_topic, value).items():
                    self.bus.publish(topic, derived)

    def _link_lost(self) -> None:
        """Nobody knows these any more, so do not leave them on the screen."""
        for topic in SWITCH_TOPICS:
            if self.values.pop(topic, False):
                self.bus.publish(topic, False)
        if self._fuel is not None:
            for topic, value in self._fuel.lost().items():
                self.bus.publish(topic, value)

    def _order(self) -> list[int]:
        """One round of requests: the fast gauges before each slower value."""
        fast = [i for i, pids in self._plan.items()
                if FAST_TOPICS & {p.event_topic for p in pids}]
        slow = [i for i in self._plan if i not in fast]
        return [i for one in slow for i in (*fast, one)] or fast

    def poll_until_lost(self, keep_going: Callable[[], bool]) -> None:
        """Poll until ``keep_going()`` is False or the ECU stops answering.

        A refused identifier (negative response) is not a lost link: only
        silence counts, as after switching the ignition off.
        """
        try:
            self._poll(keep_going)
        finally:                # also when the adapter was pulled out
            self._link_lost()

    def _poll(self, keep_going: Callable[[], bool]) -> None:
        ids = self._order()
        index = silences = 0
        last_keepalive = time.monotonic()

        while keep_going() and silences < self.MAX_SILENCES:
            # Service queued DTC read/clear requests first
            try:
                self._service_dtc_requests()
            except Exception:
                log.exception("DTC request handling failed")

            now = time.monotonic()
            if now - last_keepalive > self.KEEPALIVE_S:
                if self.kwp.tester_present():
                    last_keepalive = now
                    silences = 0
                else:
                    silences += 1

            if ids:
                raw = self.kwp.read_local_id(ids[index])
                if raw is not None:
                    self._publish(ids[index], raw)
                    silences = 0
                elif self.kwp.last_nrc is None:
                    silences += 1
                index = (index + 1) % len(ids)
            time.sleep(self._poll_interval)
