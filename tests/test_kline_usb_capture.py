"""K-Line learned from a Windows USB capture and a MES recording.

The ECU here is simulated: its answers are wrapped the way USBPcap stores an
FTDI cable's traffic, and the CSV is what MES would have computed from them.
"""

import math
import random
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.core.event_bus import EventBus
from src.obd import pid_match, usb_capture
from src.obd.edc15c7 import EDC15C7Reader, load_live_pids
from tools.kline_sniffer import decode_capture, match_report

REPO = Path(__file__).resolve().parent.parent
START = 1_798_376_000.0
CSV_DELAY = 37.3            # MES recording started this long after the capture


def frame(target, source, *data):
    body = bytes([0x80 | len(data), target, source, *data])
    return body + bytes([sum(body) & 0xFF])


def ftdi_in(data):
    """Status bytes before every 62 data bytes, as the chip sends them."""
    return b"".join(b"\x01\x60" + data[i:i + 62] for i in range(0, max(len(data), 1), 62))


def usb(payload, endpoint, transfer=3, device=5):
    return struct.pack("<HQIHBHHBBI", 27, 0, 0, 9, endpoint >> 7, 1, device, endpoint,
                       transfer, len(payload)) + payload


def baud_request(divisor_value, index=0):
    return usb(struct.pack("<BBHHH", 0x40, 3, divisor_value, index, 0), 0x00, transfer=2)


def pcapng(packets, link=249):
    def block(kind, body):
        body += b"\0" * (-len(body) % 4)
        return struct.pack("<II", kind, len(body) + 12) + body + struct.pack("<I", len(body) + 12)
    out = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    # if_tsresol = 7: 100 ns ticks, as dumpcap may write on Windows
    out += block(1, struct.pack("<HHI", link, 0, 65535) + struct.pack("<HHB3xHH", 9, 1, 7, 0, 0))
    for when, data in packets:
        ticks = round(when * 1e7)
        out += block(6, struct.pack("<5I", 0, ticks >> 32, ticks & 0xFFFFFFFF, len(data), len(data)) + data)
    return out


def pcap(packets):
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 249)
    for when, data in packets:
        out += struct.pack("<4I", int(when), int(when % 1 * 1e6), len(data), len(data)) + data
    return out


class Drive:
    """What the engine does, and what the ECU answers."""

    def __init__(self, seed=1):
        rng = random.Random(seed)
        self.gas = [rng.random() for _ in range(80)]

    def rpm(self, t):
        i, part = divmod(max(t, 0) / 8, 1)
        a, b = self.gas[int(i) % 80], self.gas[int(i + 1) % 80]
        return 850 + 2500 * (a + (b - a) * part)

    def temp(self, t):
        return 20 + 70 * (1 - math.exp(-max(t, 0) / 150))

    def cruise(self, t):
        return int(t / 45) % 2 == 1

    def answers(self, t):
        raw = round(self.rpm(t) * 4)
        return {0x0B: bytes([0x12, raw >> 8, raw & 0xFF, 0x80 | self.cruise(t) << 4]),
                0x08: bytes([round(self.temp(t)) + 40, 0x55]),
                0x30: bytes([round(140 + 3 * math.sin(t / 7))])}


def record(drive, seconds=300, echo=True):
    """The capture and the MES CSV of one session."""
    packets = [(START, baud_request(0x4120))]                        # MES asks for 10400
    t, latest, rows = 0.5, {}, []
    next_row = CSV_DELAY
    while t < seconds:
        for local_id in (0x0B, 0x08, 0x30):
            request = frame(0x01, 0xF1, 0x21, local_id)
            answer = frame(0xF1, 0x01, 0x61, local_id, *drive.answers(t)[local_id])
            packets.append((START + t, usb(request, 0x02)))
            heard = (request if echo else b"") + answer
            packets.append((START + t + 0.05, usb(ftdi_in(heard[:9]), 0x81)))
            packets.append((START + t + 0.06, usb(ftdi_in(b""), 0x81)))
            packets.append((START + t + 0.07, usb(ftdi_in(heard[9:]), 0x81)))
            latest[local_id] = drive.answers(t)[local_id]
            t += 0.12
            if t >= next_row:
                rpm = int.from_bytes(latest[0x0B][1:3], "big") / 4
                rows.append((t - CSV_DELAY, rpm, latest[0x08][0] - 40,
                             "Active" if latest[0x0B][3] & 0x10 else "Not active", latest[0x30][0] / 10))
                next_row += 0.5
    return packets, rows


def mes_csv(rows):
    def polish(value):
        return f"{value:.2f}".replace(".", ",")
    lines = ["Time;Engine speed (rpm);Coolant temperature (°C);Cruise control;Battery voltage (V);Odometer"]
    lines += [f"{polish(t)};{polish(rpm)};{temp};{cruise};{polish(volts)};1234"
              for t, rpm, temp, cruise, volts in rows]
    return "\r\n".join(lines).encode("cp1250")


@pytest.fixture(scope="module")
def session():
    return record(Drive())


@pytest.fixture
def files(tmp_path, session):
    packets, rows = session
    (tmp_path / "a.pcapng").write_bytes(pcapng(packets))
    (tmp_path / "mes.csv").write_bytes(mes_csv(rows))
    return tmp_path


# --- USB capture ------------------------------------------------------------

@pytest.mark.parametrize("container", [pcap, pcapng])
def test_both_containers_give_the_same_bytes(container, session):
    cable = usb_capture.find_cable(usb_capture.read_devices(container(session[0][:40])))
    assert cable.baudrates == [10399]       # 3 MHz / 288.5
    first = next(c for c in cable.chunks if c.incoming)
    assert first.data == frame(0x01, 0xF1, 0x21, 0x0B) + first.data[6:]
    assert first.time == pytest.approx(START + 0.55, abs=1e-3)


def test_status_bytes_are_removed_from_every_usb_packet():
    data = bytes(range(200))
    packets = [(START, usb(ftdi_in(data), 0x81)), (START, usb(ftdi_in(b""), 0x81))]
    cable = usb_capture.find_cable(usb_capture.read_devices(pcapng(packets)))
    assert b"".join(c.data for c in cable.chunks) == data


def test_the_cable_is_told_from_other_usb_devices(session):
    disk = [(START, usb(b"x" * 512, 0x81, device=9)) for _ in range(500)]
    cable = usb_capture.find_cable(usb_capture.read_devices(pcapng(disk + session[0][:40])))
    assert cable.baudrates == [10399]       # 3 MHz / 288.5


@pytest.mark.parametrize("raw, message", [
    (b"", "pcap"), (b"hello world", "pcap"),
    (pcapng([(START, b"\0" * 60)], link=1), "USBPcap"),
    (pcapng([]), "FTDI"),
])
def test_wrong_files_say_what_is_wrong(raw, message):
    with pytest.raises(usb_capture.CaptureError, match=message):
        usb_capture.find_cable(usb_capture.read_devices(raw))


def test_damaged_files_never_crash(session):
    raw = pcapng(session[0][:30])
    rng = random.Random(3)
    for cut in range(4, len(raw), 37):
        usb_capture.read_devices(raw[:cut])
    for _ in range(300):
        broken = bytearray(raw)
        for _ in range(5):
            broken[rng.randrange(4, len(raw))] = rng.randrange(256)
        try:
            usb_capture.read_devices(bytes(broken))
        except usb_capture.CaptureError:
            pass


# --- Matching with the MES recording ----------------------------------------

def test_every_parameter_is_found(files, session):
    cable = usb_capture.find_cable(usb_capture.read_devices((files / "a.pcapng").read_bytes()))
    decoder, _ = decode_capture([c for c in cable.chunks if c.incoming])
    times, columns = pid_match.read_csv((files / "mes.csv").read_bytes())
    found, still = pid_match.match(decoder.samples, times, columns)
    by_name = {m.column.split(" (")[0]: m for m in found}
    rpm = by_name["Engine speed"]
    assert (rpm.request, rpm.pos, rpm.size) == (b"\x21\x0b", 1, 2)
    assert rpm.scale == pytest.approx(0.25, rel=0.01) and rpm.quality > 0.999
    temp = by_name["Coolant temperature"]
    assert (temp.request, temp.pos, temp.size) == (b"\x21\x08", 0, 1)
    assert temp.scale == pytest.approx(1, rel=0.01) and temp.offset == pytest.approx(-40, abs=0.5)
    cruise = by_name["Cruise control"]
    assert (cruise.request, cruise.pos, cruise.bit, cruise.on_text) == (b"\x21\x0b", 3, 4, "Active")
    assert by_name["Battery voltage"].request == b"\x21\x30"
    assert still == ["Odometer"]


def test_unrelated_recordings_give_no_certain_match(session):
    cable = usb_capture.find_cable(usb_capture.read_devices(pcapng(session[0])))
    decoder, _ = decode_capture([c for c in cable.chunks if c.incoming])
    rng = random.Random(9)
    times = [i * 0.5 for i in range(400)]
    noise = pid_match.Column("noise", [rng.random() for _ in times], [str(i) for i in times])
    assert pid_match.match(decoder.samples, times, [noise])[0] == []


def test_tool_prints_yaml_that_the_bcm_accepts(files):
    note = "2026-12-27T14:00:00+01:00 obroty 850\nbez daty\n"
    (files / "opisy.txt").write_text(note, encoding="utf-8-sig")
    run = subprocess.run([sys.executable, "tools/kline_sniffer.py", "--usb", str(files / "a.pcapng"),
                          "--csv", str(files / "mes.csv"), "--notes", str(files / "opisy.txt"),
                          "--log", str(files / "out.txt")],
                         cwd=REPO, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    pids = yaml.safe_load(run.stdout[run.stdout.index("  pids:"):])["pids"]
    topics = {p.event_topic for p in load_live_pids(pids)}
    assert {"obd.rpm", "obd.coolant_temp"} <= topics
    log = (files / "out.txt").read_text(encoding="utf-8")
    assert "# OPIS: obroty 850" in log and "10399" in log and "wiersz 2" in run.stdout


def test_cable_without_echo_uses_what_mes_sent(tmp_path):
    packets, _ = record(Drive(), seconds=5, echo=False)
    (tmp_path / "a.pcapng").write_bytes(pcapng(packets))
    run = subprocess.run([sys.executable, "tools/kline_sniffer.py", "--usb", str(tmp_path / "a.pcapng")],
                         cwd=REPO, capture_output=True, text=True, timeout=60)
    assert "21 0b" in run.stdout.split("ZESTAWIENIE")[1]


@pytest.mark.parametrize("name, topic", [
    ("Engine speed", "obd.rpm"), ("Desired engine speed", None),
    ("Obroty silnika", "obd.rpm"), ("Fuel temperature", None), ("Boost pressure", None),
])
def test_topic_only_for_unmistakable_names(name, topic):
    assert pid_match.topic_for(name) == topic


@pytest.mark.parametrize("text", [
    "Time,A,B\n" + "".join(f"00:00:{i:02d}.500,{i * 1.5},x\n" for i in range(30)),
    "MES recording\nTime\tA\tB\n" + "".join(f"{i * 500}\t{i * 1.5}\tx\n" for i in range(30)),
])
def test_other_csv_layouts(text):
    for raw in (text.encode(), text.encode("utf-16")):
        times, columns = pid_match.read_csv(raw)
        assert len(times) == 30 and times[1] - times[0] == pytest.approx(1 if ":" in text else 0.5)
        assert columns[0].numbers[2] == 3.0 and columns[1].numbers is None


@pytest.mark.parametrize("raw", [b"", b"abc", b"Time;A\n1;2\n", b"\xff\xfe\x00", b"1;2\n" * 50])
def test_bad_csv_is_a_clear_error(raw):
    with pytest.raises(ValueError, match="CSV"):
        pid_match.read_csv(raw)


def test_report_names_what_did_not_move(files, session):
    cable = usb_capture.find_cable(usb_capture.read_devices((files / "a.pcapng").read_bytes()))
    decoder, _ = decode_capture([c for c in cable.chunks if c.incoming])
    lines, _ = match_report(decoder.samples, files / "mes.csv")
    assert any("NIE ZMIENIAŁY" in line and "Odometer" in line for line in lines)


# --- Cruise control bit in obd.pids -----------------------------------------

@pytest.mark.parametrize("extra, data, expected", [
    ({}, b"\0\x10", True), ({}, b"\0\xef", False), ({"invert": True}, b"\0\x10", False)])
def test_cruise_bit(extra, data, expected):
    pid, = load_live_pids([{"topic": "vehicle.cruise", "id": 0x0B, "pos": 1, "bit": 4, **extra}])
    assert pid.decode(data) is expected
    with pytest.raises(ValueError):
        pid.decode(b"\0")


@pytest.mark.parametrize("entry", [
    {"topic": "vehicle.cruise", "id": 1}, {"topic": "vehicle.cruise", "id": 1, "bit": 8},
    {"topic": "obd.rpm", "id": 1, "bit": 1}])
def test_bad_bit_entries_are_skipped(entry):
    assert load_live_pids([entry]) == []


def test_cruise_goes_out_with_the_link():
    class Kwp:
        last_nrc = None
        answers = [b"\x01"]

        def tester_present(self):
            return False

        def read_local_id(self, _):
            return self.answers.pop() if self.answers else None

    bus, seen = EventBus(), []
    bus.subscribe("vehicle.cruise", lambda t, v, ts: seen.append(v))
    reader = EDC15C7Reader(Kwp(), bus, live_pids=load_live_pids(
        [{"topic": "vehicle.cruise", "id": 1, "bit": 0}]))
    reader._poll_interval = 0
    reader.poll_until_lost(lambda: True)
    assert seen == [True, False]
