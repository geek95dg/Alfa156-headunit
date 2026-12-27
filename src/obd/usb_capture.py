"""Serial bytes of an FTDI K-Line cable out of a USB capture (pcap/pcapng).

One cable is enough to learn the ECU's identifiers: MES on a Windows laptop
talks through the cable while Wireshark (USBPcap) records its USB traffic.
Every byte on the K wire comes back to the adapter, MES's own requests
included, so the adapter's IN endpoint alone carries the whole conversation.

Formats: classic pcap and pcapng, link type 249 (USBPcap). An FTDI chip puts
two status bytes at the start of every 64-byte USB packet; idle packets are
nothing but those two bytes. The file is untrusted input: every length is
checked, and a damaged tail ends the reading instead of raising.
"""

import struct
from typing import Iterator, NamedTuple, Optional

LINKTYPE_USBPCAP = 249
FTDI_PACKET = 64            # wMaxPacketSize of the full-speed FT232R/BM/X
MAX_BLOCK = 16 * 1024 * 1024

# USBPCAP_BUFFER_PACKET_HEADER, packed: headerLen, irpId, status, function,
# info, bus, device, endpoint, transfer, dataLength
_USBPCAP = struct.Struct("<HQIHBHHBBI")
_CONTROL, _BULK = 2, 3
_FTDI_OUT_REQUEST = 0x40
_FTDI_SET_BAUDRATE = 3
_BAUD_FRACTIONS = (0, 0.5, 0.25, 0.125, 0.375, 0.625, 0.75, 0.875)


class CaptureError(ValueError):
    """The file is not a USB capture this module can read."""


class Chunk(NamedTuple):
    """Bytes that crossed the USB cable at one moment (epoch seconds)."""
    time: float
    incoming: bool          # True = heard on the K wire, False = sent by MES
    data: bytes


class Device:
    """One USB device seen in the capture."""

    def __init__(self) -> None:
        self.chunks: list[Chunk] = []
        self.baudrates: list[int] = []      # in the order they were set
        self.is_ftdi = False                # two-byte idle packets were seen

    @property
    def heard(self) -> int:
        return sum(len(c.data) for c in self.chunks if c.incoming)


def _pcap_packets(raw: bytes) -> Iterator[tuple[float, int, bytes]]:
    """(time, link type, packet) from a classic pcap file."""
    order, fraction = {b"\xd4\xc3\xb2\xa1": ("<", 1e6), b"\xa1\xb2\xc3\xd4": (">", 1e6),
                       b"\x4d\x3c\xb2\xa1": ("<", 1e9), b"\xa1\xb2\x3c\x4d": (">", 1e9)}[raw[:4]]
    if len(raw) < 24:
        return
    link = struct.unpack_from(order + "I", raw, 20)[0] & 0xFFFF
    at = 24
    while at + 16 <= len(raw):
        sec, part, size, _ = struct.unpack_from(order + "4I", raw, at)
        at += 16
        if at + size > len(raw):
            return
        yield sec + part / fraction, link, raw[at:at + size]
        at += size


def _time_unit(options: bytes, order: str) -> float:
    """Seconds per tick from the if_tsresol option (default: microseconds)."""
    at = 0
    while at + 4 <= len(options):
        code, size = struct.unpack_from(order + "HH", options, at)
        if code == 0:
            break
        if code == 9 and size == 1 and at + 4 < len(options):
            value = options[at + 4]
            return 2.0 ** -(value & 0x7F) if value & 0x80 else 10.0 ** -value
        at += 4 + (size + 3) // 4 * 4
    return 1e-6


def _pcapng_packets(raw: bytes) -> Iterator[tuple[float, int, bytes]]:
    """(time, link type, packet) from a pcapng file."""
    order = "<"
    interfaces: list[tuple[int, float]] = []
    at = 0
    while at + 12 <= len(raw):
        if raw[at:at + 4] == b"\x0a\x0d\x0d\x0a":       # a new section
            order = "<" if raw[at + 8:at + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            interfaces = []
        kind, size = struct.unpack_from(order + "II", raw, at)
        if size < 12 or size % 4 or size > MAX_BLOCK or at + size > len(raw):
            return
        body = raw[at + 8:at + size - 4]
        at += size
        if kind == 1 and len(body) >= 8:
            interfaces.append((struct.unpack_from(order + "H", body)[0],
                               _time_unit(body[8:], order)))
        elif kind == 6 and len(body) >= 20:
            number, high, low, held = struct.unpack_from(order + "4I", body)
            if number < len(interfaces) and 20 + held <= len(body):
                link, unit = interfaces[number]
                yield ((high << 32) | low) * unit, link, body[20:20 + held]


def _ftdi_baudrate(value: int, index: int) -> Optional[int]:
    """Speed from an FT232 SET_BAUDRATE request (3 MHz / divisor)."""
    fraction = _BAUD_FRACTIONS[(value >> 14) | ((index & 1) << 2)]
    divisor = (value & 0x3FFF) + fraction
    if divisor == 0:
        return 3_000_000
    if divisor == 1:
        return 2_000_000
    return round(3_000_000 / divisor)


def _take(devices: dict[tuple[int, int], Device], when: float, packet: bytes) -> None:
    """Add one USBPcap packet to the device it belongs to."""
    if len(packet) < _USBPCAP.size:
        return
    size, _, _, _, _, bus, number, endpoint, transfer, length = _USBPCAP.unpack_from(packet)
    if size < _USBPCAP.size or size > len(packet):
        return
    payload = packet[size:size + length]
    device = devices.setdefault((bus, number), Device())
    incoming = bool(endpoint & 0x80)
    if transfer == _CONTROL and len(payload) >= 8:
        kind, request, value, index = struct.unpack_from("<BBHH", payload)
        if kind == _FTDI_OUT_REQUEST and request == _FTDI_SET_BAUDRATE:
            speed = _ftdi_baudrate(value, index)
            if speed not in device.baudrates[-1:]:
                device.baudrates.append(speed)
    elif transfer == _BULK and payload:
        if incoming:
            if len(payload) == 2:
                device.is_ftdi = True
            payload = b"".join(payload[i + 2:i + FTDI_PACKET]
                               for i in range(0, len(payload), FTDI_PACKET))
        if payload:
            device.chunks.append(Chunk(when, incoming, payload))


def read_devices(raw: bytes) -> dict[tuple[int, int], Device]:
    """All USB devices in the capture: (bus, device) → :class:`Device`."""
    if raw[:4] == b"\x0a\x0d\x0d\x0a":
        packets = _pcapng_packets(raw)
    elif raw[:4] in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4",
                     b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        packets = _pcap_packets(raw)
    else:
        raise CaptureError("to nie jest plik pcap ani pcapng z Wiresharka")

    devices: dict[tuple[int, int], Device] = {}
    links = set()
    for when, link, packet in packets:
        links.add(link)
        if link == LINKTYPE_USBPCAP:
            _take(devices, when, packet)
    if links and LINKTYPE_USBPCAP not in links:
        raise CaptureError("w nagraniu nie ma USB: w Wiresharku wybierz interfejs USBPcap")
    return devices


def find_cable(devices: dict[tuple[int, int], Device]) -> Device:
    """The K-Line cable: the FTDI device that heard the most bytes."""
    cables = [d for d in devices.values() if d.is_ftdi and d.heard]
    if not cables:
        raise CaptureError("w nagraniu nie ma danych z kabla FTDI (czy MES był połączony "
                           "i czy wybrany był właściwy interfejs USBPcap?)")
    return max(cables, key=lambda d: d.heard)


class LiveCapture:
    """USBPcapCMD's output read while it is being written (classic pcap).

    Only the FTDI cable's bytes ever leave this class. Traffic of the other
    devices on the hub (a keyboard, a pendrive) is dropped at once and is
    never stored.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self._started = False
        self._devices: dict[tuple[int, int], Device] = {}

    def feed(self, raw: bytes, when: float) -> list[tuple[str, Chunk]]:
        """Bytes read at ``when`` → [(cable's address, chunk)].

        ``when`` is the computer's clock, the one the overlay stamps clicks
        and MES values with.
        """
        self._buf += raw
        if not self._started:
            if len(self._buf) < 24:
                return []
            magic, link = struct.unpack_from("<I16xI", self._buf)
            if magic != 0xA1B2C3D4 or link & 0xFFFF != LINKTYPE_USBPCAP:
                raise CaptureError("USBPcap oddał dane w nieznanym formacie")
            del self._buf[:24]
            self._started = True
        at = 0
        while at + 16 <= len(self._buf):
            size = struct.unpack_from("<I", self._buf, at + 8)[0]
            if size > MAX_BLOCK:
                raise CaptureError("uszkodzone dane z USBPcap")
            if at + 16 + size > len(self._buf):
                break
            _take(self._devices, when, bytes(self._buf[at + 16:at + 16 + size]))
            at += 16 + size
        del self._buf[:at]
        heard = []
        for (bus, number), device in self._devices.items():
            if device.is_ftdi:
                heard += [(f"{bus}.{number}", chunk) for chunk in device.chunks]
            device.chunks.clear()
        return heard
