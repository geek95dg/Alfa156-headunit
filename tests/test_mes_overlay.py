"""The MES overlay: finding a parameter while MES reads one at a time.

The ECU and the MES screen are simulated; the Windows side (USBPcap, the MES
window) is not covered here.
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
from src.obd import mes_session, pid_match
from src.obd.edc15c7 import EDC15C7Reader, load_live_pids
from src.obd.mes_known import KNOWN
from src.obd.mes_screen import NAMES, PARAMETERS, Piece, clean_value, find_name, read_rows
from src.obd.usb_capture import CaptureError, Chunk, LiveCapture
from tests.test_kline_usb_capture import baud_request, frame, ftdi_in, pcap, usb

REPO = Path(__file__).resolve().parent.parent
START = 1_798_376_000.0

RPM, TEMP, KM, CRUISE, VOLTS = (
    "Obroty silnika", "Temperatura silnika", "Licznik przebiegu", "Tempomat - ZAŁ/WYŁ",
    "Napięcie akumulatora")


def rpm(t):
    return 850 + 1500 * (1 + math.sin(t / 5)) / 2


#: parameter → (request, answer bytes at a moment, text in MES made of them)
ECU = {
    RPM: (0x0B, lambda t: struct.pack(">H", round(rpm(t) * 4)),
          lambda b: f"{int.from_bytes(b, 'big') / 4:.0f}"),
    TEMP: (0x08, lambda t: bytes([0x33, round(60 + 25 * math.sin(t / 30)) + 40]),
           lambda b: str(b[1] - 40)),
    KM: (0x52, lambda t: (234_567).to_bytes(4, "big"), lambda b: str(int.from_bytes(b, "big"))),
    CRUISE: (0x21, lambda t: bytes([0x81, 0x10 if t % 20 < 10 else 0]),
             lambda b: "ZAŁ" if b[1] else "WYŁ"),
    VOLTS: (0x30, lambda t: bytes([138 + round(3 * math.sin(t / 4))]),
            lambda b: f"{b[0] / 10:.1f}"),
}


def drive(recorder, names, seconds=60.0, at=START, stale=(), misread=0.0, echo=True):
    """MES reads ``names`` for a while; its screen lags half a second."""
    rng = random.Random(3)
    shown, t, next_look = dict(stale), at, at + 1
    pending = []
    while t < at + seconds:
        for name in names:
            local_id, answer, text = ECU[name]
            data = answer(t)
            ask = frame(0x01, 0xF1, 0x21, local_id)
            reply = frame(0xF1, 0x01, 0x61, local_id, *data)
            recorder.cable("1.5", Chunk(t, False, ask))
            recorder.cable("1.5", Chunk(t + 0.05, True, (ask if echo else b"") + reply))
            pending.append((t + 0.5, name, text(data)))
            t += 0.15
        while pending and pending[0][0] <= t:
            _, name, text = pending.pop(0)
            shown[name] = text
        if t >= next_look:
            next_look = t + 0.8
            for name, text in shown.items():
                wrong = name in names and rng.random() < misread
                recorder.value(t, name, text.replace("1", "7") if wrong else text, "obraz")
    return shown


@pytest.fixture
def recorder(tmp_path):
    rec = mes_session.Recorder(tmp_path / "mes.jsonl")
    yield rec
    rec.close()


# --- Finding ------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    (RPM, (0x0B, 0, 2, 0.25, 0.0)), (TEMP, (0x08, 1, 1, 1.0, -40.0)),
    (VOLTS, (0x30, 0, 1, 0.1, 0.0)), (KM, (0x52, 1, 3, 1.0, 0.0))])
@pytest.mark.parametrize("echo", [True, False])
def test_one_parameter_ticked_in_mes_is_found(recorder, name, expected, echo):
    drive(recorder, [name], echo=echo)
    found = recorder.find(name)
    m = found.match
    assert found.sure and found.requests == [bytes([0x21, expected[0]])]
    assert (m.request[1], m.pos, m.size, m.scale, m.offset) == expected


def test_switch_is_found_with_its_bit(recorder):
    drive(recorder, [CRUISE])
    found = recorder.find(CRUISE)
    assert found.sure
    assert (found.match.pos, found.match.bit, found.match.on_text) == (1, 4, "ZAŁ")


def test_parameters_ticked_together_are_told_apart(recorder):
    drive(recorder, [RPM, TEMP, VOLTS], seconds=120)
    assert [recorder.find(n).match.request[1] for n in (RPM, TEMP, VOLTS)] == [0x0B, 0x08, 0x30]


def test_value_left_on_the_screen_does_not_point_at_the_next_request(recorder):
    """MES may keep showing the odometer after it was unticked."""
    shown = drive(recorder, [KM], seconds=20)
    drive(recorder, [TEMP], seconds=120, at=START + 20, stale=shown)
    assert recorder.find(KM).requests == [b"\x21\x52"]
    assert recorder.find(TEMP).match.request == b"\x21\x08"


def test_misread_digits_do_not_spoil_the_scale(recorder):
    drive(recorder, [RPM], seconds=120, misread=0.05)
    found = recorder.find(RPM)
    assert (found.match.request, found.match.scale, found.match.offset) == (b"\x21\x0b", 0.25, 0.0)


@pytest.mark.parametrize("seed", range(6))
def test_screen_out_of_step_never_gives_a_certain_wrong_scale(recorder, seed):
    """Fast changes read with a varying delay: a wrong scale must stay unsure."""
    rng = random.Random(seed)
    for step in range(240):
        t = START + step * 0.25
        for name in (RPM, TEMP):
            local_id, answer, _ = ECU[name]
            ask = frame(0x01, 0xF1, 0x21, local_id)
            recorder.cable("1.5", Chunk(t, True, ask + frame(0xF1, 0x01, 0x61, local_id,
                                                             *answer(t))))
        if step % 4 == 3:
            for name in (RPM, TEMP):
                shown = ECU[name][2](ECU[name][1](t - rng.choice([0.25, 0.5, 0.75, 1.0, 1.5])))
                recorder.value(t + 0.1, name, shown, "obraz")
        if step % 20 == 19:
            for name, scale, offset in ((RPM, 0.25, 0.0), (TEMP, 1.0, -40.0)):
                found = recorder.find(name)
                assert not found.sure or (found.match.scale, found.match.offset) == (scale, offset)
    assert recorder.find(RPM).sure and recorder.find(TEMP).sure


def test_typed_values_are_enough_but_few_are_not_certain(recorder):
    drive_only = [(START + 40 * i, i) for i in range(3)]
    for at, _ in drive_only:
        for k in range(20):
            data = ECU[TEMP][1](at)
            ask = frame(0x01, 0xF1, 0x21, 0x08)
            recorder.cable("1.5", Chunk(at + k * 0.3, True,
                                        ask + frame(0xF1, 0x01, 0x61, 0x08, *data)))
        recorder.value(at + 5, TEMP, ECU[TEMP][2](ECU[TEMP][1](at)), "reka")
    found = recorder.find(TEMP)
    assert (found.match.pos, found.match.scale, found.match.offset) == (1, 1.0, -40.0)
    assert not found.sure and "różne wartości" in found.note


def test_value_without_any_request_is_not_matched(recorder):
    recorder.value(START, RPM, "850", "reka")
    found = recorder.find(RPM)
    assert (found.requests, found.match) == ([], None)


def test_random_answers_are_never_certain(recorder):
    """A value that has nothing to do with the answers must not be PEWNE."""
    rng = random.Random(7)
    for i in range(80):
        ask = frame(0x01, 0xF1, 0x21, 0x40)
        noise = [rng.randrange(256) for _ in range(12)]
        recorder.cable("1.5", Chunk(START + i, True, ask + frame(0xF1, 0x01, 0x61, 0x40, *noise)))
        recorder.value(START + i + 0.5, RPM, str(rng.randrange(800, 4000)), "obraz")
        recorder.value(START + i + 0.5, CRUISE, rng.choice(["ZAŁ", "WYŁ"]), "obraz")
    assert recorder.find(RPM).match is None
    assert recorder.find(CRUISE).match is None


# --- File and report ----------------------------------------------------------

def test_file_gives_the_same_report_and_a_block_the_bcm_accepts(recorder):
    at = START
    for name in ECU:
        drive(recorder, [name], at=at)
        at += 70
    recorder.cable("1.5", Chunk(at, True, frame(0x01, 0xF1, 0x30, 0x05, 0x07, 0xFF)
                                + frame(0xF1, 0x01, 0x70, 0x05)))
    live = mes_session.report_text(recorder.samples(), recorder.points)
    with open(recorder.path, "a", encoding="utf-8") as handle:
        handle.write('{"t": 1, "typ": "kab')                # the battery died here
    session = mes_session.Session(recorder.path)
    assert session.damaged == 1
    assert mes_session.report_text(session.samples, session.points) == live
    assert "30 05 07 ff | inputOutputControl" in live
    block = yaml.safe_load(live[live.index("  pids:"):])
    pids = {p.event_topic: p for p in load_live_pids(block["pids"])}
    assert set(pids) == {"obd.rpm", "obd.coolant_temp", "obd.battery_voltage", "obd.odometer"}
    assert pids["obd.odometer"].decode((234_567).to_bytes(4, "big")) == 234_567
    assert "vehicle.cruise, id: 0x21, pos: 1, bit: 4" in live


def test_wrongly_typed_values_can_be_dropped(recorder):
    recorder.value(START, RPM, "1", "reka")
    recorder.forget(START + 1, RPM)
    recorder.value(START + 2, RPM, "850", "reka")
    assert mes_session.Session(recorder.path).points == {RPM: [(START + 2, "850")]}


def test_report_runs_from_the_command_line(recorder):
    drive(recorder, [RPM])
    done = subprocess.run([sys.executable, REPO / "tools" / "mes_overlay.py", "--raport",
                           recorder.path], capture_output=True, text=True, check=True)
    assert "PEWNE    Obroty silnika | 21 0b | pos 0, bytes 2, scale 0.25" in done.stdout


def test_overlay_needs_nothing_that_windows_lacks():
    """src.obd.kline needs fcntl and pyserial; the overlay must not load it."""
    code = ("import sys; sys.modules['fcntl'] = sys.modules['serial'] = None;"
            "import tools.mes_overlay")
    subprocess.run([sys.executable, "-c", code], cwd=REPO, check=True)


# --- What the owner's car answered (recording of 2026-12-27) -------------------

@pytest.mark.parametrize("topic, raw, shown, margin", [
    ("obd.odometer", "28 02 6f", 262206.3, 0.01), ("obd.rpm", "03 50", 850, 3),
    ("obd.coolant_temp", "0c 92", 48.8, 0.11), ("obd.intake_air_temp", "0b 1b", 11.2, 0.01),
    ("obd.speed", "11 1f", 43.83, 0.01), ("obd.battery_voltage", "02 53", 13.978, 0.01),
    ("obd.boost", "03 ef", 0.007, 1e-6), ("obd.injector_qty", "02 30", 5.6, 0.001), ("vehicle.cruise_set_speed", "0e 9f", 37.43, 0.001),
    ("vehicle.cruise", "00 42", True, 0), ("vehicle.cruise", "00 48", False, 0),
    ("vehicle.ac", "00 02", True, 0), ("vehicle.ac", "00 20", False, 0),
    ("obd.boost_wanted", "03 ef", 0.007, 1e-6), ("obd.rail_pressure", "0b b8", 300, 1e-6)])
@pytest.mark.parametrize("file", ["bcm_config.yaml", "bcm_config_test.yaml"])
def test_shipped_codes_give_what_mes_showed(file, topic, raw, shown, margin):
    config = yaml.safe_load((REPO / "config" / file).read_text(encoding="utf-8"))
    assert config["obd"]["use_real_hardware"] is False      # switched on in local.yaml
    pids = {p.event_topic: p for p in load_live_pids(config["obd"]["pids"])}
    assert len(pids) == len(config["obd"]["pids"]) == 14
    assert pids[topic].decode(bytes.fromhex(raw)) == pytest.approx(shown, abs=margin)


def test_fast_gauges_are_asked_between_the_slower_values():
    config = yaml.safe_load((REPO / "config" / "bcm_config.yaml").read_text(encoding="utf-8"))
    reader = EDC15C7Reader(None, EventBus(), live_pids=load_live_pids(config["obd"]["pids"]))
    order = reader._order()
    assert set(order) == set(reader._plan)
    turns = [i for i, one in enumerate(order) if one == 0x30]
    assert {b - a for a, b in zip(turns, turns[1:])} == {6}


def test_long_number_whose_high_byte_stood_still(recorder):
    """Coolant 0D 1E..0D 8E must not become one byte with an odd offset."""
    for i in range(60):
        raw = 0x0D1E + (i * 7) % 113
        recorder.cable("1.5", Chunk(START + i, True, frame(0x01, 0xF1, 0x21, 0x42) + frame(
            0xF1, 0x01, 0x61, 0x42, raw >> 8, raw & 0xFF)))
        recorder.value(START + i + 0.4, TEMP, f"{raw * 0.1 - 273.1:.1f}", "ekran")
    found = recorder.find(TEMP)
    assert found.sure
    assert (found.match.pos, found.match.size, found.match.scale, found.match.offset) \
        == (0, 2, 0.1, -273.1)


def test_known_parameters_are_names_from_the_mes_list():
    assert set(KNOWN) <= set(NAMES)


def test_low_byte_of_a_changing_number_is_not_offered(recorder):
    """Speed 5 typed once matched the low byte of 02 40 as x0.05."""
    for i, raw in enumerate(["00 00", "01 9c", "02 40", "02 40", "02 40"]):
        ask = frame(0x01, 0xF1, 0x21, 0x44)
        recorder.cable("1.5", Chunk(START + i, True, ask + frame(
            0xF1, 0x01, 0x61, 0x44, *bytes.fromhex(raw))))
    recorder.value(START + 4.5, "Prędkość pojazdu", "3,2", "reka")
    found = recorder.find("Prędkość pojazdu")
    assert found.requests == [b"\x21\x44"]
    assert found.match is None or found.match.pos == 0


# --- Live USB capture ---------------------------------------------------------

def test_live_capture_in_any_pieces_keeps_only_the_cable():
    keys = usb(b"tajne haslo z pendrive", 0x82, device=9)
    ask = frame(0x01, 0xF1, 0x21, 0x0B)
    raw = pcap([(START, baud_request(0x4120)), (START, usb(ftdi_in(b""), 0x81)), (START, keys),
                (START, usb(ask, 0x02)), (START, usb(ftdi_in(ask), 0x81))])
    capture, heard = LiveCapture(), []
    for i in range(0, len(raw), 7):
        heard += capture.feed(raw[i:i + 7], START + i)
    assert [(d, c.incoming, c.data) for d, c in heard] == [("1.5", False, ask), ("1.5", True, ask)]


def test_live_capture_refuses_another_format():
    with pytest.raises(CaptureError):
        LiveCapture().feed(b"USBPcapCMD: nie ma takiego urzadzenia", START)


# --- Reading the MES table ----------------------------------------------------

def words(name, value, y, height=22):
    """A row as text recognition gives it: word by word."""
    out, x = [], 60
    for word in name.split():
        out.append(Piece(word, x, y + len(word) % 3, x + 9 * len(word), y + height))
        x += 9 * len(word) + 8
    return out + ([Piece(value, 1180, y + 1, 1300, y + height)] if value else [])


def test_every_name_from_the_screenshots_is_recognised_as_itself():
    assert len(NAMES) == len(set(NAMES)) == 89
    assert [find_name(n) for n in NAMES] == list(range(len(NAMES)))


@pytest.mark.parametrize("read, name", [
    ("Llcznik przebiegu", KM), ("Temperatura siInika", TEMP),
    ("Wentylator 2 bieg", "Wentylator 2 bieg"),
    ("Presostat klimatyzacji - poziom II", "Presostat klimatyzacji - poziom II"),
    ("Korekta wtrysku (cylinder 3)", "Korekta wtrysku (cylinder 3)")])
def test_misread_letters_still_give_the_right_name(read, name):
    assert NAMES[find_name(read)] == name


@pytest.mark.parametrize("text", ["Wentylator 7 bieg", "Parametry", "Multiecuscan 5.0", ""])
def test_other_texts_are_not_parameters(text):
    assert find_name(text) is None


@pytest.mark.parametrize("text, unit, value", [
    ("12.5 V", "V", "12.5"), ("V", "V", ""), ("234 567 km", "km", "234567"),
    ("85 oC", "°C", "85"), ("-7°C", "°C", "-7"), ("8B °C", "°C", ""), ("0386 V", "V", "0,386"), ("ZAŁ", "", "ZAŁ"),
    ("850 obr/min", "obr/min", "850"), ("---", "V", "")])
def test_value_without_its_unit(text, unit, value):
    assert clean_value(text, unit) == value


def test_table_rows_word_by_word_and_both_cruise_rows():
    table = [(name, "") for name, _ in PARAMETERS]
    table = [(n.replace(" (drugi na liście)", ""), "Nieaktywny" if n.startswith("Tempomat") else v)
             for n, v in table]
    pieces = [p for i, (n, v) in enumerate(table) for p in words(n, v, 42 * i)]
    rows = read_rows(pieces)
    assert [r.name for r in rows] == list(NAMES)
    assert [r.value for r in rows if r.name.startswith("Tempomat")] == ["Nieaktywny"] * 6


@pytest.mark.parametrize("line, row", [
    ("Oczeklwane ciśnienie doładowania | 1010 mbar", ("Oczekiwane ciśnienie doładowania", "1010")),
    ("Tempomat - przysplesz (+) | WYŁ", ("Tempomat - przyspiesz (+)", "WYŁ")),
    ("Kontrolka tempomatu | WYŁ", ("Kontrolka tempomatu", "WYŁ")),
    ("Dawka paliwa dla tempomalu | 3,1 mg/w", ("Dawka paliwa dla tempomatu", "3,1"))])
def test_misread_long_name_is_not_taken_for_a_shorter_one(line, row):
    name, value = line.split(" | ")
    assert read_rows([Piece("□", 10, 0, 30, 20)] + words(name, value, 0)) == [row]


def test_help_text_and_the_overlay_itself_are_not_values():
    """From the owner's screen: MES help to the right, the overlay over it."""
    def line(top, *cells):
        return [Piece(text, left, top, left + 9 * len(text), top + 18) for left, text in cells]
    pieces = (line(72, (50, "Napięcie akumulatora"), (1181, "13,695 V"), (1815, "UWAGA: 12 V"))
              + line(100, (50, "Obroty silnika"), (1180, "852 obr/min"))
              + line(156, (50, "Otwarcie zaworu EGR"), (1186, "%"), (1955, "Pedał hamulca"))
              + line(184, (50, "Pedał hamulca"), (1955, "Kontrolka awarii"), (2204, "Auto sort."))
              + line(212, (1955, "Woda w paliwie"), (2204, "Kod uniwer")))
    assert read_rows(pieces) == [("Napięcie akumulatora", "13,695"), ("Obroty silnika", "852"),
                                 ("Otwarcie zaworu EGR", ""), ("Pedał hamulca", "")]


def test_table_cells_with_a_checkbox_column():
    pieces = [Piece("False", 10, 0, 30, 30), Piece(RPM, 40, 2, 900, 28),
              Piece("850 obr/min", 910, 1, 1200, 29)]
    assert read_rows(pieces) == [(RPM, "850")]


def test_tooltip_over_the_name_does_not_hide_the_value():
    pieces = [Piece(TEMP, 40, 95, 340, 135), Piece(TEMP, 43, 103, 338, 126),
              Piece("68 °C", 340, 95, 520, 135)]
    assert read_rows(pieces) == [(TEMP, "68")]


def test_topics_only_for_measured_values():
    topics = {n: pid_match.topic_for(n) for n in NAMES}
    assert {n: t for n, t in topics.items() if t} == {
        "Napięcie akumulatora": "obd.battery_voltage", KM: "obd.odometer",
        "Prędkość pojazdu": "obd.speed", RPM: "obd.rpm", "Całkowita ilość paliwa": "obd.injector_qty",
        "Temperatura powietrza": "obd.intake_air_temp", TEMP: "obd.coolant_temp",
        "Ciśnienie doładowania": "obd.turbo_pressure",
        "Pozycja pedału przyspieszenia": "obd.throttle_position",
        "Ustawiona prędkość tempomatu": "vehicle.cruise_set_speed"}
