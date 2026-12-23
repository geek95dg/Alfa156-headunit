"""tools/gps_probe.py against a fake UART (no hardware)."""

import importlib.util
from pathlib import Path

import pytest
import yaml

from src.location.gps import GPSManager

_SPEC = importlib.util.spec_from_file_location(
    "gps_probe", Path(__file__).resolve().parent.parent / "tools" / "gps_probe.py")
probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe)

RMC = probe.nmea_sentence("GNRMC,101112.00,A,5213.7820,N,02100.7320,E,0.0,,231226,,,A")
GGA = probe.nmea_sentence("GNGGA,101112.00,5213.7820,N,02100.7320,E,1,07,1.1,110.0,M,,M,,")
NOFIX = probe.nmea_sentence("GNRMC,101112.00,V,,,,,,,231226,,,N")
GSV = probe.nmea_sentence("GPGSV,1,1,02,01,40,083,41,02,17,308,43")
MON_VER = (b"\xb5\x62\x0a\x04" + (40).to_bytes(2, "little")
           + b"ROM CORE 3.01".ljust(30, b"\0") + b"00080000".ljust(10, b"\0") + b"\x00\x00")


class FakeUART:
    """Sends ``data`` in a loop, readable only at ``baud`` (noise otherwise)."""

    def __init__(self, data=b"", baud=9600, step=37):
        self.data, self.right, self.step = data, baud, step
        self.baudrate = 0
        self.pos = 0
        self.now = 0.0
        self.written = []
        self.closed = False

    def clock(self):
        return self.now

    def reset_input_buffer(self):
        self.pos = 0

    def read(self, _n):
        self.now += 0.05
        if not self.data:
            return b""
        chunk = self.data[self.pos:self.pos + self.step]
        self.pos = (self.pos + self.step) if self.pos + self.step < len(self.data) else 0
        return chunk if self.baudrate == self.right else bytes(b ^ 0xA5 for b in chunk)

    def write(self, data):
        self.written.append(data)

    def close(self):
        self.closed = True


def run(monkeypatch, uart, *args):
    monkeypatch.setattr(probe.time, "monotonic", uart.clock)
    for fn in (probe.listen, probe.find_baud):      # defaults bound at import
        monkeypatch.setattr(fn, "__defaults__", tuple(
            uart.clock if callable(d) else d for d in fn.__defaults__))
    return probe.main(["--port", "/dev/ttyUSB9", "--seconds", "5", *args],
                      serial_factory=lambda *a, **k: uart)


def test_queries_have_the_documented_checksum():
    assert probe.nmea_sentence("PMTK605") == b"$PMTK605*31\r\n"


@pytest.mark.parametrize("baud", probe.BAUDS)
def test_finds_the_baud_rate(baud):
    uart = FakeUART(RMC + GGA, baud)
    assert probe.find_baud(uart, clock=uart.clock)[0] == baud


def test_a_fix_is_reported_without_the_position(monkeypatch, capsys):
    uart = FakeUART(probe.nmea_sentence("GPTXT,01,01,02,IC=AT6558-5N-31") + RMC + GGA + GSV, 38400)
    assert run(monkeypatch, uart) == 0
    out = capsys.readouterr().out
    assert "AT6558" in out and "JEST" in out and "GP: 2" in out
    assert "5213" not in out and "52.2" not in out and "2100" not in out
    assert uart.written == [] and uart.closed

    cfg = yaml.safe_load(out[out.index("hardware:\n"):])
    mgr = GPSManager(None, cfg, "x86")
    assert mgr.priority == ["serial", "tcp", "udp"]
    assert cfg["hardware"]["gps"]["baudrate"] == 38400


def test_show_position_is_opt_in(monkeypatch, capsys):
    assert run(monkeypatch, FakeUART(RMC + GGA), "--show-position") == 0
    assert "52.229700, 21.012200" in capsys.readouterr().out


def test_no_fix_and_ask(monkeypatch, capsys):
    uart = FakeUART(NOFIX + MON_VER)
    assert run(monkeypatch, uart, "--ask") == 0
    out = capsys.readouterr().out
    assert "jeszcze nie ma" in out and "ROM CORE 3.01" in out
    assert uart.written == list(probe.VERSION_QUERIES)


def test_vendor_lines_with_coordinates_are_not_printed(monkeypatch, capsys):
    pubx = probe.nmea_sentence("PUBX,00,101112.00,5213.78200,N,02100.73200,E,110.0,G3")
    assert run(monkeypatch, FakeUART(pubx + RMC)) == 0
    assert "5213" not in capsys.readouterr().out


@pytest.mark.parametrize("uart, text", [
    (FakeUART(), "Cisza"),
    (FakeUART(RMC, baud=250000), "nie jest to NMEA"),
])
def test_silence_and_noise_are_told_apart(monkeypatch, capsys, uart, text):
    assert run(monkeypatch, uart) == 1
    assert text in capsys.readouterr().out and uart.closed


def test_bad_port_and_open_error(capsys):
    assert probe.main(["--port", "/etc/passwd"]) == 2

    def busy(*_a, **_k):
        raise OSError("busy")

    assert probe.main(["--port", "/dev/ttyUSB9"], serial_factory=busy) == 1
    assert "busy" in capsys.readouterr().err
