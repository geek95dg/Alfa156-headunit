"""K-Line physical layer — ISO 14230 init, 10400 baud serial, timing.

Implements the ISO 14230 (KWP2000) physical layer over a K-Line bus using
an L9637D transceiver (or a KKL cable) on real hardware, or a PTY pair with
the simulator.

K-Line is one wire shared by both sides, so on real hardware every byte we
send comes back to us (echo) before anything the ECU says. Both the init
handshake and send() have to take that echo out of the stream first.
"""

import contextlib
import fcntl
import struct
import time
from typing import Optional

from src.core.logger import get_logger

log = get_logger("obd.kline")

# K-Line timing constants (ISO 14230-2)
BAUD_RATE = 10400
FIVE_BAUD_BIT_TIME = 0.2    # 200 ms per bit at 5 baud
P4_MIN = 0.005              # 5 ms min inter-byte time (tester request)
P3_MIN = 0.055              # 55 ms from the ECU's last byte to our request
W5_IDLE = 0.3               # bus idle (high) for at least 300 ms before init
W1_MAX = 0.3                # end of address byte -> sync 0x55: 60..300 ms
W4_DELAY = 0.030            # KB2 -> our inverted KB2: 25..50 ms
FAST_INIT_PULSE = 0.025     # 25 ms low, then 25 ms high
USB_MARGIN = 0.2            # extra patience for USB adapters' buffering
BAUD_TOLERANCE = 0.03       # a UART link survives about 3 % of clock error

# struct termios2 ioctl (x86 and ARM): 44 bytes, c_ospeed is the last field
_TCGETS2 = 0x802C542A
_TERMIOS2_SIZE = 44


class KLineBaudError(OSError):
    """The adapter cannot run at K-Line speed (e.g. a classic CP2102)."""


def actual_baudrate(fd: int) -> Optional[int]:
    """Speed the kernel driver really set on an open tty (None = unknown).

    Asking for 10400 never fails, but some adapters round it: the Linux
    cp210x driver runs a CP2102/CP2103 at the nearest rate of a fixed table,
    14400. Drivers write the real value back, so it can be read here.
    """
    try:
        raw = fcntl.ioctl(fd, _TCGETS2, bytes(_TERMIOS2_SIZE))
    except (OSError, ValueError):
        return None
    return struct.unpack_from("I", raw, _TERMIOS2_SIZE - 4)[0] or None


def check_baudrate(ser, wanted: int) -> Optional[int]:
    """Return the real speed of ``ser``; raise KLineBaudError if unusable."""
    actual = actual_baudrate(ser.fileno())
    if actual is not None and abs(actual - wanted) > wanted * BAUD_TOLERANCE:
        raise KLineBaudError(
            f"adapter runs at {actual} baud instead of {wanted}: a classic "
            "CP2102/CP2103 cannot do K-Line speed, use an FT232 (KKL cable) "
            "or a CP2102N")
    return actual


def header_layout(fmt: int) -> tuple[bool, int]:
    """Split a KWP2000 format byte into (has address bytes, data length).

    Data length 0 means that a separate length byte ends the header.
    """
    return bool(fmt & 0x80), fmt & 0x3F


def _wait_until(deadline: float) -> None:
    """Sleep to a monotonic deadline; spin the last 2 ms for accuracy."""
    while (left := deadline - time.monotonic()) > 0:
        time.sleep(left - 0.002 if left > 0.002 else 0)


class KLine:
    """K-Line physical layer for ISO 14230 / KWP2000 communication.

    On real hardware: pyserial on a USB K-Line adapter or a UART + L9637D.
    Without hardware: a PTY pair created by the simulator.
    """

    def __init__(self, port: str, baudrate: int = BAUD_RATE, echo: bool = False) -> None:
        self.port = port
        self.baudrate = baudrate
        self._serial = None
        self._connected = False
        self._echo = echo       # True on real K-Line (half-duplex), False on PTY
        self.echo_ok = True     # the last bytes we sent came back unchanged
        self.key_bytes: Optional[tuple[int, int]] = None    # from slow init
        # How far the last slow init got: "" (fine), "no_sync",
        # "no_key_bytes", "no_echo", "no_ack"
        self.last_failure = ""

    def open(self) -> None:
        """Open the serial port.

        Raises:
            KLineBaudError: the adapter cannot run at K-Line speed.
        """
        import serial
        self._serial = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.5,
        )
        try:
            check_baudrate(self._serial, self.baudrate)
        except KLineBaudError:
            self.close()
            raise
        # An FT232 holds received bytes for up to 16 ms by default, which
        # eats most of the 25..50 ms answer window. Not all drivers have it.
        with contextlib.suppress(Exception):
            self._serial.set_low_latency_mode(True)
        self._serial.reset_input_buffer()
        log.debug("K-Line opened: %s @ %d baud", self.port, self.baudrate)

    def close(self) -> None:
        """Close the serial port."""
        if self._serial and self._serial.is_open:
            self._serial.close()
            log.debug("K-Line closed: %s", self.port)
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _read(self, count: int, timeout: float) -> bytes:
        self._serial.timeout = timeout
        return self._serial.read(count)

    def _take_echo(self, data: bytes) -> bool:
        """Remove our own bytes from the input; True if they match."""
        echo = self._read(len(data), USB_MARGIN)
        self.echo_ok = echo == data
        if not self.echo_ok:
            log.debug("Echo mismatch: sent %s, got %s", data.hex(), echo.hex())
        return self.echo_ok

    def echo_test(self, byte: int = 0x55) -> bool:
        """Send one byte and check that the bus returns it.

        Works without an ECU, but the transceiver needs its 12 V supply.
        """
        self._serial.reset_input_buffer()
        self._serial.write(bytes([byte]))
        return self._take_echo(bytes([byte]))

    def five_baud_init(self, ecu_address: int = 0x01) -> bool:
        """Perform the 5-baud (slow) initialization of ISO 14230-2.

        Sends the ECU address at 5 baud by toggling the serial break
        condition, then does the handshake at the normal speed::

            ECU -> 0x55, KB1, KB2     (60..300 ms after the address)
            us  -> inverted KB2       (25..50 ms later)
            us  <- inverted KB2       (echo of our own byte)
            ECU -> inverted address

        Args:
            ecu_address: Target ECU address.

        Returns:
            True if the ECU acknowledged; otherwise ``last_failure`` tells
            how far the handshake got.
        """
        if not self._serial:
            log.error("Serial port not open")
            return False

        log.debug("Starting 5-baud init for ECU address 0x%02X...", ecu_address)
        self._connected = False
        self.key_bytes = None
        try:
            self.last_failure = self._slow_init(ecu_address)
        finally:
            # Never leave the bus pulled low: it would block other testers
            with contextlib.suppress(Exception):
                self._serial.break_condition = False
        if self.last_failure:
            log.debug("5-baud init failed: %s", self.last_failure)
            return False
        log.info("5-baud init successful, key bytes %02X %02X", *self.key_bytes)
        self._connected = True
        return True

    def _slow_init(self, ecu_address: int) -> str:
        """Body of five_baud_init(); returns "" or the failure reason."""
        ser = self._serial
        # Deadlines are absolute, so errors of single bits do not add up
        # over the 2 s frame. Break = line low = 0, no break = high = 1.
        edge = time.monotonic() + W5_IDLE
        ser.break_condition = False
        _wait_until(edge)
        for bit in [0] + [(ecu_address >> i) & 1 for i in range(8)]:
            ser.break_condition = bit == 0
            edge += FIVE_BAUD_BIT_TIME
            _wait_until(edge)

        # Stop bit. Our own slow bits were received as garbage: drop them
        # half way through it, well before the earliest possible answer.
        ser.break_condition = False
        _wait_until(edge + FIVE_BAUD_BIT_TIME / 2)
        ser.reset_input_buffer()
        edge += FIVE_BAUD_BIT_TIME

        deadline = edge + W1_MAX + USB_MARGIN
        while True:
            left = deadline - time.monotonic()
            byte = self._read(1, left) if left > 0 else b""
            if not byte:
                return "no_sync"
            if byte[0] == 0x55:
                break
            log.debug("5-baud init: skipping 0x%02X before sync", byte[0])

        keys = self._read(2, USB_MARGIN)
        if len(keys) < 2:
            return "no_key_bytes"
        self.key_bytes = (keys[0], keys[1])
        if keys[1] != 0x8F:     # every ISO 14230 key word ends with 0x8F
            log.warning("ECU key bytes %02X %02X are not KWP2000",
                        keys[0], keys[1])

        time.sleep(W4_DELAY)
        ack = bytes([~keys[1] & 0xFF])
        ser.write(ack)
        if self._echo and not self._take_echo(ack):
            return "no_echo"

        answer = self._read(1, USB_MARGIN)
        if answer != bytes([~ecu_address & 0xFF]):
            return "no_ack"
        time.sleep(P3_MIN)      # the first request may not follow sooner
        return ""

    def wake_up_pulse(self) -> None:
        """Send the fast-init wake-up pattern: 25 ms low, 25 ms high.

        startCommunication has to follow immediately.
        """
        ser = self._serial
        ser.break_condition = False
        _wait_until(time.monotonic() + W5_IDLE)
        edge = time.monotonic()
        try:
            ser.break_condition = True
            _wait_until(edge + FAST_INIT_PULSE)
        finally:
            ser.break_condition = False
        # The pulse itself is received as a garbage byte
        _wait_until(edge + 1.8 * FAST_INIT_PULSE)
        ser.reset_input_buffer()
        _wait_until(edge + 2 * FAST_INIT_PULSE)

    def send(self, data: bytes) -> int:
        """Send data on K-Line with inter-byte timing.

        Returns number of bytes sent. On a real bus ``echo_ok`` then tells
        whether they were heard back.
        """
        if not self._serial:
            return 0

        sent = 0
        for byte in data:
            self._serial.write(bytes([byte]))
            sent += 1
            if sent < len(data):
                time.sleep(P4_MIN)  # inter-byte delay

        # On PTY/simulator there is no echo to take back
        if self._echo:
            self._take_echo(data)

        return sent

    def receive(self, timeout: float = 0.5) -> Optional[bytes]:
        """Receive a complete KWP2000 message from K-Line.

        Reads the header to determine message length, then reads
        the full payload + checksum. All ISO 14230 header forms are
        accepted: with or without addresses, length in the format byte or
        in a separate byte.

        Returns:
            Complete message bytes (header + data + checksum), or None on timeout.
        """
        if not self._serial:
            return None

        buf = bytearray(self._read(1, timeout))
        if not buf:
            return None

        has_address, data_len = header_layout(buf[0])
        header_rest = (2 if has_address else 0) + (0 if data_len else 1)
        rest = self._read(header_rest, timeout) if header_rest else b""
        if len(rest) < header_rest:
            return None
        buf.extend(rest)
        if not data_len:
            data_len = buf[-1]

        # Read data + checksum
        remaining = data_len + 1  # +1 for checksum
        payload = self._read(remaining, timeout)
        if len(payload) < remaining:
            log.debug("Incomplete message: expected %d more bytes, got %d",
                      remaining, len(payload))
            return None
        buf.extend(payload)

        # Verify checksum
        checksum = sum(buf[:-1]) & 0xFF
        if checksum != buf[-1]:
            log.debug("Checksum error: calc=0x%02X, recv=0x%02X", checksum, buf[-1])
            return None

        return bytes(buf)

    def flush(self) -> None:
        """Flush input/output buffers."""
        if self._serial:
            self._serial.reset_input_buffer()
            self._serial.reset_output_buffer()
