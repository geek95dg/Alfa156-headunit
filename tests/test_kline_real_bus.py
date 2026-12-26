"""K-Line against a fake ECU on a half-duplex bus, with a fake clock.

The PTY simulator has no line level and no echo, so it cannot show whether
the init handshake works on a real wire. This ECU decodes the 5-baud address
from the break condition, checks the ISO 14230 time windows and stays silent
when the tester breaks them.
"""

import importlib.util
import pathlib

import pytest

from src.core.event_bus import EventBus
from src.obd import edc15c7, kline, kwp2000
from src.obd.edc15c7 import EDC15C7Reader, load_live_pids
from src.obd.kline import KLine
from src.obd.kwp2000 import KWP2000, _build_message, _parse_response
from src.obd.link import ObdLink

ECU = 0x10


class Clock:
    """Stands in for the time module; sleeping costs nothing."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    time = monotonic

    def sleep(self, seconds):
        self.now += max(seconds, 0.0001)


class FakeBus:
    """pyserial-like port wired to an ECU; everything sent is echoed."""

    is_open = True

    def __init__(self, clock, address=ECU, w1=0.06, keys=(0xEF, 0x8F), echo=True,
                 headers="address"):
        self.clock, self.address, self.w1 = clock, address, w1
        self.keys, self.echo, self.headers = keys, echo, headers
        self.timeout = 0.5
        self.rx = []                # (arrival time, byte)
        self.levels = []            # (time, line is low)
        self.low = False
        self.sync_end = None        # when KB2 has been sent
        self.awake = False
        self.request = bytearray()
        self.replies = {}           # request bytes -> list of answers
        self.requests = []
        self.request_times = []

    # -- line level ---------------------------------------------------------
    @property
    def break_condition(self):
        return self.low

    @break_condition.setter
    def break_condition(self, low):
        if low != self.low:
            self.low = low
            self.levels.append((self.clock.now, low))
            self.rx.append((self.clock.now + 0.001, 0x00))   # heard as garbage

    def _level_at(self, t):
        low = False
        for when, value in self.levels:
            if when <= t:
                low = value
        return low

    def _slow_address(self):
        """Address sampled in the middle of the bits, once the frame is over."""
        if not self.levels:
            return None
        start = self.levels[0][0]
        end = start + 10 * 0.2
        if self.clock.now < end:
            return None
        value = sum((not self._level_at(start + 0.3 + 0.2 * i)) << i for i in range(8))
        stop_high = not self._level_at(start + 1.9)
        self.levels.clear()
        return (value, end) if stop_high else None

    def _tick(self):
        found = self._slow_address()
        if found and found[0] == self.address:
            t = found[1] + self.w1
            self.rx += [(t, 0x55), (t + 0.01, self.keys[0]), (t + 0.02, self.keys[1])]
            self.sync_end = t + 0.02

    # -- pyserial API -------------------------------------------------------
    def reset_input_buffer(self):
        self._tick()
        self.rx = [(t, b) for t, b in self.rx if t > self.clock.now]

    def reset_output_buffer(self):
        pass

    def close(self):
        pass

    def read(self, count):
        end = self.clock.now + self.timeout
        out = bytearray()
        while len(out) < count:
            self._tick()
            self.rx.sort()
            if self.rx and self.rx[0][0] <= end:
                t, byte = self.rx.pop(0)
                self.clock.now = max(self.clock.now, t)
                out.append(byte)
            elif self.levels and self.levels[0][0] + 2.0 <= end:
                self.clock.now = max(self.clock.now, self.levels[0][0] + 2.0)
            else:
                self.clock.now = end
                break
        return bytes(out)

    def write(self, data):
        for byte in data:
            now = self.clock.now
            if self.echo:
                self.rx.append((now + 0.001, byte))
            if self.sync_end is not None:
                delay, self.sync_end = now - self.sync_end, None
                if byte == ~self.keys[1] & 0xFF and 0.025 <= delay <= 0.050:
                    self.rx.append((now + 0.030, ~self.address & 0xFF))
                    self.awake = True
                continue
            if not self.awake and not self.levels:
                continue        # asleep: only an init pattern is listened to
            if not self.request:
                self.request_times.append(now)
            self.request.append(byte)
            self._handle_request()

    def _handle_request(self):
        length = self.request[0] & 0x3F
        if len(self.request) < 3 + length + 1:
            return
        data, target = bytes(self.request[3:3 + length]), self.request[1]
        self.request.clear()
        if data == b"\x81":         # startCommunication after a 25/25 ms pulse
            edges = [t for t, _ in self.levels]
            self.levels.clear()
            pulse_ok = (len(edges) == 2 and abs(edges[1] - edges[0] - 0.025) < 0.002
                        and abs(self.request_times[-1] - edges[0] - 0.050) < 0.002)
            self.awake = pulse_ok and target == self.address
        if not self.awake or target != self.address:
            return
        self.requests.append(data)
        t = self.clock.now
        for answer in self.replies.get(data, [bytes([0x7F, data[0], 0x11])]):
            t += 0.03
            self.rx += [(t + i * 0.001, b) for i, b in enumerate(self._frame(answer))]

    def _frame(self, data):
        head = {"address": [0x80 | len(data), 0xF1, self.address],
                "address+length": [0x80, 0xF1, self.address, len(data)],
                "bare": [len(data)],
                "length": [0x00, len(data)]}[self.headers]
        msg = bytes(head) + data
        return msg + bytes([sum(msg) & 0xFF])


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    for module in (kline, kwp2000, edc15c7):
        monkeypatch.setattr(module, "time", fake)
    return fake


def make(clock, **kwargs):
    bus = FakeBus(clock, **kwargs)
    line = KLine("fake", echo=True)
    line._serial = bus
    return bus, line


class TestSlowInit:
    @pytest.mark.parametrize("w1", [0.06, 0.15, 0.30])
    @pytest.mark.parametrize("address", [0x01, 0x10, 0x33, 0xAA])
    def test_wakes_ecu_over_the_whole_answer_window(self, clock, address, w1):
        bus, line = make(clock, address=address, w1=w1)
        assert line.five_baud_init(address)
        assert bus.awake and line.is_connected
        assert line.key_bytes == (0xEF, 0x8F)
        assert not bus.low

    def test_wrong_address(self, clock):
        bus, line = make(clock)
        assert not line.five_baud_init(0x01)
        assert line.last_failure == "no_sync"
        assert not line.is_connected and not bus.low

    def test_missing_echo_is_named(self, clock):
        _, line = make(clock, echo=False)
        assert not line.five_baud_init(ECU)
        assert line.last_failure == "no_echo"

    def test_line_is_released_when_the_adapter_dies(self, clock, monkeypatch):
        bus, line = make(clock)
        monkeypatch.setattr(bus, "reset_input_buffer",
                            lambda: (_ for _ in ()).throw(OSError("unplugged")))
        with pytest.raises(OSError):
            line.five_baud_init(ECU)
        assert not bus.low


class TestRequests:
    def test_fast_init_needs_the_wake_up_pulse(self, clock):
        bus, line = make(clock)
        bus.replies[b"\x81"] = [b"\xC1\xEF\x8F"]
        kwp = KWP2000(line, ecu_address=ECU)
        assert not kwp.init_fast()
        assert kwp.init_fast(wake_up=True)

    @pytest.mark.parametrize("headers", ["address", "address+length", "bare", "length"])
    def test_every_header_form_of_the_ecu(self, clock, headers):
        bus, line = make(clock, headers=headers)
        bus.awake = True
        bus.replies[b"\x21\x0B"] = [b"\x61\x0B\x1A\xF0"]
        assert KWP2000(line, ecu_address=ECU).read_local_id(0x0B) == b"\x1A\xF0"

    def test_waits_for_an_announced_answer(self, clock):
        bus, line = make(clock)
        bus.awake = True
        bus.replies[b"\x21\x01"] = [b"\x7F\x21\x78", b"\x7F\x21\x78", b"\x61\x01\x05"]
        assert KWP2000(line, ecu_address=ECU).read_local_id(1) == b"\x05"

    def test_refusal_and_silence_are_told_apart(self, clock):
        bus, line = make(clock)
        kwp = KWP2000(line, ecu_address=ECU)
        assert kwp.read_local_id(1) is None and kwp.last_nrc is None
        bus.awake = True
        assert kwp.read_local_id(1) is None and kwp.last_nrc == 0x11
        assert kwp.tester_present()

    def test_requests_keep_the_p3_gap(self, clock):
        bus, line = make(clock)
        bus.awake = True
        bus.replies[b"\x21\x01"] = [b"\x61\x01\x05"]
        kwp = KWP2000(line, ecu_address=ECU)
        kwp.read_local_id(1)
        answered = clock.now
        kwp.read_local_id(1)
        assert bus.request_times[-1] - answered >= 0.055 - 1e-6

    @pytest.mark.parametrize("raw", [b"\x80\x01\xF1", b"\x85\x01\xF1\x01", b"\x00\x00\x00"])
    def test_malformed_answers(self, raw):
        assert _parse_response(raw) is None


class TestLivePids:
    def test_value_from_the_middle_of_an_answer(self):
        rpm, temp = load_live_pids([
            {"topic": "obd.rpm", "id": 0x30, "pos": 1, "bytes": 2, "scale": 0.25},
            {"topic": "obd.coolant_temp", "id": 0x30, "pos": 3, "offset": -40}])
        answer = bytes([0xFF, 0x1A, 0xF0, 0x82])
        assert rpm.decode(answer) == 1724
        assert temp.decode(answer) == 90

    def test_signed(self):
        pid, = load_live_pids([{"topic": "obd.boost", "id": 1, "bytes": 2,
                                "scale": 0.001, "signed": True}])
        assert pid.decode(b"\xFF\x9C") == pytest.approx(-0.1)

    @pytest.mark.parametrize("bad", [
        "obd.rpm", {"topic": "obd.rpm"}, {"topic": "obd.nope", "id": 1},
        {"topic": "obd.rpm", "id": 256}, {"topic": "obd.rpm", "id": True},
        {"topic": "obd.rpm", "id": 1, "scale": "0.25"},
        {"topic": "obd.rpm", "id": 1, "byte": 2},
        {"topic": "obd.rpm", "id": 1, "offset": float("nan")}])
    def test_bad_entry_does_not_hide_the_good_one(self, bad):
        good = {"topic": "obd.speed", "id": 2}
        assert [p.event_topic for p in load_live_pids([bad, good])] == ["obd.speed"]

    @pytest.mark.parametrize("value", [None, [], {}, "x"])
    def test_nothing_configured(self, value):
        assert load_live_pids(value) == []


class TestLink:
    def link(self, clock, monkeypatch, pids, **kwargs):
        bus, line = make(clock, **kwargs)
        monkeypatch.setattr(line, "open", lambda: None)
        events = EventBus()
        seen = []
        for topic in sorted(edc15c7.LIVE_TOPICS):
            events.subscribe(topic, lambda t, v, ts=None: seen.append((t, v)))
        kwp = KWP2000(line, ecu_address=ECU)
        reader = EDC15C7Reader(kwp, events, live_pids=load_live_pids(pids))
        return bus, ObdLink(kwp, reader), events, seen

    def test_connects_polls_and_notices_ignition_off(self, clock, monkeypatch):
        bus, link, _, seen = self.link(clock, monkeypatch, [
            {"topic": "obd.rpm", "id": 0x30, "bytes": 2, "scale": 0.25},
            {"topic": "obd.speed", "id": 0x30, "pos": 2}])
        bus.replies[b"\x21\x30"] = [b"\x61\x30\x0D\x48\x32"]
        assert link.connect()       # session refused (NRC), still a link
        link.reader.poll_until_lost(lambda: len(seen) < 6)
        assert seen[:2] == [("obd.rpm", 850.0), ("obd.speed", 50.0)]
        assert bus.requests.count(b"\x21\x30") == 3     # one request, two values

        bus.awake = False           # ignition off
        started = clock.now
        link.reader.poll_until_lost(lambda: True)
        assert clock.now - started < 10
        bus.awake = False
        assert link.connect()       # and on again

    def test_no_values_without_configured_pids(self, clock, monkeypatch):
        """The simulator's identifiers must never be asked on a real ECU."""
        bus, link, _, seen = self.link(clock, monkeypatch, [])
        assert link.connect()
        end = clock.now + 10
        link.reader.poll_until_lost(lambda: clock.now < end)
        assert clock.now >= end and seen == []
        assert {r[0] for r in bus.requests} == {0x10, 0x3E}

    def test_stale_clear_request_is_dropped(self, clock, monkeypatch):
        bus, link, events, _ = self.link(clock, monkeypatch, [])
        events.publish("obd.dtc.clear_request", True)
        monkeypatch.setattr(link.kline, "close", link._stop.set)
        monkeypatch.setattr(link._stop, "wait", lambda _: None)
        end = clock.now + 15
        monkeypatch.setattr(link.reader, "poll_until_lost",
                            lambda _: EDC15C7Reader.poll_until_lost(
                                link.reader, lambda: clock.now < end))
        link._run()
        assert bus.requests and not any(r[0] == 0x14 for r in bus.requests)

    def test_missing_adapter_is_reported_once(self, clock, monkeypatch):
        _, link, _, _ = self.link(clock, monkeypatch, [])
        monkeypatch.setattr(link.kline, "open",
                            lambda: (_ for _ in ()).throw(OSError("no such file")))
        logged = []
        monkeypatch.setattr("src.obd.link.log.warning", lambda *a: logged.append(a))
        assert not link.connect() and not link.connect()
        assert len(logged) == 1


class TestAdapterSpeed:
    @pytest.mark.parametrize("actual,ok", [(10400, True), (10390, True), (None, True),
                                           (14400, False), (9600, False)])
    def test_classic_cp2102_is_refused(self, monkeypatch, actual, ok):
        monkeypatch.setattr(kline, "actual_baudrate", lambda fd: actual)
        port = type("P", (), {"fileno": lambda self: 0})()
        if ok:
            assert kline.check_baudrate(port, 10400) == actual
        else:
            with pytest.raises(kline.KLineBaudError, match="CP2102"):
                kline.check_baudrate(port, 10400)

    def test_reads_the_speed_back_from_a_tty(self):
        import os
        serial = pytest.importorskip("serial")
        master, slave = os.openpty()
        try:
            with serial.Serial(os.ttyname(slave), 10400) as port:
                assert kline.actual_baudrate(port.fileno()) == 10400
        finally:
            os.close(master)
            os.close(slave)

    def test_not_a_tty(self, tmp_path):
        with open(tmp_path / "f", "w") as f:
            assert kline.actual_baudrate(f.fileno()) is None


class TestTool:
    @pytest.fixture
    def tool(self, clock, monkeypatch):
        path = pathlib.Path(__file__).parent.parent / "tools" / "kline_sniffer.py"
        spec = importlib.util.spec_from_file_location("kline_sniffer", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(module, "time", clock)
        return module

    def run(self, tool, monkeypatch, line, *argv):
        monkeypatch.setattr(tool, "open_kline", lambda args: line)
        monkeypatch.setattr("sys.argv", ["kline_sniffer.py", *argv])
        return tool.main()

    def test_probe_finds_the_address(self, tool, clock, monkeypatch, capsys):
        bus, line = make(clock)
        bus.replies[b"\x1A\x80"] = [b"\x5A\x80EDC15"]
        bus.replies[b"\x18\x02\xFF\x00"] = [b"\x58\x01\x03\x80\xE0"]
        assert self.run(tool, monkeypatch, line, "--probe") == 0
        out = capsys.readouterr().out
        assert "ecu_address: 16" in out and "EDC15" in out and "0x0380" in out
        assert "fast_init: false" in out

    def test_probe_names_a_dead_wire(self, tool, clock, monkeypatch, capsys):
        _, line = make(clock, echo=False)
        assert self.run(tool, monkeypatch, line, "--probe") == 1
        assert "pinie 16" in capsys.readouterr().out

    def test_probe_silent_ecu(self, tool, clock, monkeypatch, capsys):
        _, line = make(clock, address=0x77)
        assert self.run(tool, monkeypatch, line, "--probe") == 1
        assert "--passive" in capsys.readouterr().out

    def test_scan_and_replay(self, tool, clock, monkeypatch, capsys):
        bus, line = make(clock)
        bus.replies[b"\x21\x0B"] = [b"\x61\x0B\x1A\xF0"]
        assert self.run(tool, monkeypatch, line, "--scan", "--ecu", "0x10",
                        "--from", "0x0A", "--to", "0x0C") == 0
        assert "ID 0x0B  ->  1a f0" in capsys.readouterr().out
        assert self.run(tool, monkeypatch, line, "--replay", "21", "0B",
                        "--ecu", "0x10") == 0
        assert "61 0b 1a f0" in capsys.readouterr().out

    def test_replay_refuses_to_write(self, tool, clock, monkeypatch):
        bus, line = make(clock)
        assert self.run(tool, monkeypatch, line, "--replay", "14", "FF", "00") == 2
        assert bus.requests == [] and not bus.levels

    def test_sniffer_decodes_all_headers(self, tool):
        request = _build_message(0x10, 0xF1, b"\x21\x0B")
        assert "10" in tool.parse_frame(request)[1]
        assert "readDataByLocalIdentifier" in tool.parse_frame(request)[1]
        bare = bytes([0x03, 0x61, 0x0B, 0x05, 0x74])
        assert tool.parse_frame(bare) == (5, "[??->??] 03 61 0b 05 74  |  "
                                             "RESP readDataByLocalIdentifier  data=0b 05")
        assert tool.parse_frame(b"\x00\x00\x00\x00") == (1, None)


# --- Podsłuch: PassiveDecoder ----------------------------------------------

def _frame(*data, tgt=0x01, src=0xF1):
    body = bytes([0x80 | len(data), tgt, src, *data])
    return body + bytes([sum(body) & 0xFF])


def _decoder():
    from tools.kline_sniffer import PassiveDecoder
    return PassiveDecoder()


def test_passive_summary_lists_every_parameter_with_its_range():
    dec = _decoder()
    for hi, lo in ((0x0D, 0x48), (0x0F, 0xA0)):
        dec.feed(_frame(0x21, 0x0B) + _frame(0x61, 0x0B, hi, lo, tgt=0xF1, src=0x01))
    dec.feed(_frame(0x21, 0x08) + _frame(0x61, 0x08, 0x50, tgt=0xF1, src=0x01))
    assert dec.stats[bytes([0x21, 0x0B])] == [2, b"\x0d\x48", b"\x0f\xa0"]
    text = "\n".join(dec.summary())
    assert "21 0b" in text and "21 08" in text
    assert "zmieniały się: 0, 1" in text and "zmieniały się: żaden" in text


def test_passive_keeps_other_services_and_ignores_refusals():
    dec = _decoder()
    dec.feed(_frame(0x30, 0x05, 0x01) + _frame(0x70, 0x05, 0x01, 0x2A))
    dec.feed(_frame(0x21, 0x40) + _frame(0x7F, 0x21, 0x31))
    assert list(dec.stats) == [bytes([0x30, 0x05, 0x01])]


def test_passive_logs_bytes_it_cannot_decode():
    dec = _decoder()
    lines = dec.feed(b"\x00\x55\xef\x8f" + _frame(0x3E)) + dec.idle()
    assert any(x.startswith("SUROWE 00 55 ef 8f") for x in lines)
    assert any("testerPresent" in x for x in lines)


def test_passive_garbage_length_does_not_swallow_the_next_frame():
    dec = _decoder()
    # 0xBF udaje ramkę o 63 bajtach danych i czekałoby na nie w nieskończoność
    assert dec.feed(b"\xbf" + _frame(0x3E)) == []
    lines = dec.idle()
    assert lines[0] == "SUROWE bf" and "testerPresent" in lines[1]


def test_passive_frame_split_between_reads():
    dec = _decoder()
    frame = _frame(0x21, 0x0B)
    assert dec.feed(frame[:3]) == []
    assert len(dec.feed(frame[3:])) == 1
