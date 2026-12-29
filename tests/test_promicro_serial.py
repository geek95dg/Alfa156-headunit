"""Pro Micro CDC serial (firmware v8.7): src/input/promicro_serial.py.

Strict parsers for LUX:/LUXSENS:/GAUGE:/OSD:/CAL:/LIGHT:/ERR: lines, the
ratiometric gauge helper, the host → board command whitelist, the host rate
limit, the "busy" window of a ladder calibration and the by-id port lookup.
Nothing real is opened: the serial port is a fake.
"""

import threading

import pytest

from src.core.event_bus import EventBus
from src.input import promicro_serial as pm
from src.input.promicro_serial import (
    ProMicroSerialListener, find_promicro_port, gauge_ratios, parse_gauge, parse_lux,
    parse_luxsens, parse_osd, valid_command,
)


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class FakeSerial:
    def __init__(self):
        self.written = []

    def write(self, data):
        self.written.append(data)
        return len(data)

    def close(self):
        pass


def _listener(port="/dev/ttyBCM_PROMICRO"):
    bus = EventBus()
    seen = []
    for topic in ("promicro.lux", "promicro.lux_sensor", "promicro.gauge", "vehicle.gauge_ratio",
                  "promicro.osd", "promicro.busy", "promicro.cmd_error", "arduino.light_level",
                  "promicro.connected"):
        bus.subscribe(topic, lambda t, v, ts: seen.append((t, v)))
    clock = FakeClock()
    lst = ProMicroSerialListener(bus, None, port=port, clock=clock)
    ser = FakeSerial()
    lst._attach(ser)
    return lst, seen, ser, clock


# ── parsers ──────────────────────────────────────────────────────────────

class TestParsers:
    @pytest.mark.parametrize("payload,value", [("0.0", 0.0), ("123.4", 123.4),
                                               ("200000.0", 200000.0), ("7.9", 7.9)])
    def test_lux_ok(self, payload, value):
        assert parse_lux(payload) == value

    @pytest.mark.parametrize("payload", ["", "12", "12.34", "-1.0", "1e5.0", "nan", "inf",
                                         "200000.1", "0123.4", " 12.3", "12.3 ", "１２.3"])
    def test_lux_rejected(self, payload):
        with pytest.raises(ValueError):
            parse_lux(payload)

    def test_luxsens(self):
        assert parse_luxsens("BH1750@0x23") == "BH1750@0x23"
        assert parse_luxsens("BH1750@0x5C") == "BH1750@0x5C"
        assert parse_luxsens("VEML7700@0x10") == "VEML7700@0x10"
        assert parse_luxsens("NONE") == ""
        for bad in ("BH1750@0x10", "VEML7700@0x23", "TSL2561@0x39", "bh1750@0x23", ""):
            with pytest.raises(ValueError):
                parse_luxsens(bad)

    def test_gauge(self):
        assert parse_gauge("F=312,T=455,V=650") == (312, 455, 650)
        assert parse_gauge("F=0,T=1023,V=1") == (0, 1023, 1)
        for bad in ("F=1024,T=1,V=1", "F=01,T=1,V=1", "F=1,T=1", "F=1,T=1,V=1,X=2",
                    "T=1,F=1,V=1", "F=-1,T=1,V=1", "F=1, T=1,V=1", "F=99999,T=1,V=1"):
            with pytest.raises(ValueError):
                parse_gauge(bad)

    def test_osd(self):
        assert parse_osd("ACK UP 5") == {"state": "ack", "key": "UP", "n": 5}
        assert parse_osd("ACK DN 64") == {"state": "ack", "key": "DN", "n": 64}
        assert parse_osd("ACK T 150 200") == {"state": "ack", "key": "T", "n": 150}
        assert parse_osd("BUSY 3") == {"state": "busy", "key": "", "n": 3}
        assert parse_osd("IDLE 0") == {"state": "idle", "key": "", "n": 0}
        assert parse_osd("STOP 12") == {"state": "stop", "key": "", "n": 12}
        assert parse_osd("ERR OFF") == {"state": "err", "key": "OFF", "n": 0}
        assert parse_osd("ERR RANGE")["key"] == "RANGE"
        assert parse_osd("ACK HUP 11610") == {"state": "ack", "key": "HUP", "n": 11610}
        assert parse_osd("BUSY 3") == {"state": "busy", "key": "", "n": 3}
        for bad in ("ACK HUP 20001", "ACK HDN", "ACK UP 65", "ACK UP", "IDLE 1", "ACK XX 1", "ERR NOPE", "ack up 1",
                    "BUSY -1", "ACK UP 1 2"):
            with pytest.raises(ValueError):
                parse_osd(bad)


class TestGaugeRatios:
    def test_ratiometric(self):
        # 12 V supply → ADC ~609 with 100k/33k at 5 V reference
        r = gauge_ratios(300, 450, 609)
        assert r["fuel"] == round(300 / 609, 4) and r["coolant"] == round(450 / 609, 4)
        assert 11.8 < r["supply_v"] < 12.2

    def test_same_ratio_at_any_supply(self):
        a = gauge_ratios(250, 400, 600)
        b = gauge_ratios(300, 480, 720)           # +20 % on every channel
        assert a["fuel"] == b["fuel"] and a["coolant"] == b["coolant"]

    @pytest.mark.parametrize("v", [0, 300, 1020, 1023, 900])
    def test_implausible_supply_publishes_nothing(self, v):
        # ignition off, Zener clamp, 3.6 V… → no ratio at all
        assert gauge_ratios(100, 100, v) is None

    def test_saturated_or_above_supply_channel_is_none(self):
        r = gauge_ratios(1020, 700, 650)
        assert r["fuel"] is None and r["coolant"] is None    # 700/650 > 1.05
        assert gauge_ratios(660, 300, 650)["fuel"] == round(660 / 650, 4)


class TestCommandWhitelist:
    @pytest.mark.parametrize("cmd", ["OSD UP 1", "OSD DN 64", "OSD UP 22", "OSD STOP", "OSD?",
                                     "LUX?", "GAUGE?", "VER?", "OSD T 80 120", "OSD T 30 50",
                                     "OSD T 500 2000", "OSD HOLD UP 500", "OSD HOLD DN 11610",
                                     "OSD HOLD UP 20000"])
    def test_allowed(self, cmd):
        assert valid_command(cmd)

    @pytest.mark.parametrize("cmd", ["CAL", "CAL2", "RESET", "RESET2", "OSD PWR", "OSD TEST",
                                     "OSD UP 0", "OSD UP 65", "OSD UP", "osd up 1", "OSD UP 1\n",
                                     "OSD HOLD UP", "OSD HOLD UP 499", "OSD HOLD UP 20001",
                                     "OSD HOLD UP 05000", "OSD HOLD PWR 900",
                                     "OSD UP 01", "OSD T 29 120", "OSD T 80 49", "OSD T 501 50",
                                     "OSD T 80 2001", "HELP", "VAL", "ADC", "OSD UP 1;CAL", "",
                                     None, 5, b"OSD?"])
    def test_refused(self, cmd):
        assert not valid_command(cmd)


def test_find_port_by_name_only():
    names = ["/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0",
             "/dev/serial/by-id/usb-Arduino_LLC_Arduino_Micro-if00",
             "/dev/serial/by-id/usb-SparkFun_SparkFun_Pro_Micro-if00"]
    assert find_promicro_port(lambda pattern: names) == names[1]
    assert find_promicro_port(lambda pattern: names[:1]) is None
    assert find_promicro_port(lambda pattern: ["/dev/serial/by-id/usb-Arduino_Micro-if00/../x"]) \
        is None
    def boom(pattern):
        raise OSError("no /dev/serial")
    assert find_promicro_port(boom) is None


def test_bad_configured_port_disables():
    lst = ProMicroSerialListener(EventBus(), {"arduino": {"promicro": {"port": "/tmp/x;rm"}}},
                                 glob_fn=lambda p: [])
    assert not lst.available


def test_never_opened_at_1200_baud():
    assert pm.BAUD_RATE == 115200


# ── listener ─────────────────────────────────────────────────────────────

class TestListener:
    def test_lines_publish_validated_values(self):
        lst, seen, _ser, _clock = _listener()
        for line in ("LUX:123.4", "LUXSENS:BH1750@0x23", "GAUGE:F=300,T=450,V=609",
                     "OSD:ACK UP 3", "LIGHT:512", "ERR:RATE"):
            lst.parse_line(line)
        topics = dict(seen)
        assert topics["promicro.lux"] == 123.4
        assert topics["promicro.lux_sensor"] == "BH1750@0x23" and lst.lux_sensor == "BH1750@0x23"
        assert topics["promicro.gauge"] == {"f": 300, "t": 450, "v": 609}
        assert topics["vehicle.gauge_ratio"]["fuel"] == round(300 / 609, 4)
        assert topics["promicro.osd"] == {"state": "ack", "key": "UP", "n": 3}
        assert topics["arduino.light_level"] == 512
        assert topics["promicro.cmd_error"] == "RATE"

    @pytest.mark.parametrize("line", ["LUX:1e9", "LUX: brak czujnika na D2/D3",
                                      "GAUGE: A3 paliwo ...", "GAUGE:F=1,T=2", "LIGHT:2000",
                                      "OSD:ACK UP 99", "LUXSENS:EVIL@0x66", "ERR:BOOM",
                                      "CAL:START EVIL", "FUEL:300", "\x1b[2J", "random",
                                      "BCM v8.7 Input Controller ready", "X" * 500])
    def test_garbage_publishes_nothing(self, line):
        lst, seen, _ser, _clock = _listener()
        lst.parse_line(line)
        assert seen == []

    def test_gauge_without_supply_publishes_raw_only(self):
        lst, seen, _ser, _clock = _listener()
        lst.parse_line("GAUGE:F=300,T=450,V=10")
        assert [t for t, _ in seen] == ["promicro.gauge"]

    def test_send_command_whitelist(self):
        lst, _seen, ser, _clock = _listener()
        assert lst.send_command("OSD UP 3") is True
        assert ser.written == [b"OSD UP 3\n"]
        for bad in ("CAL", "RESET", "OSD PWR", "OSD UP 3\nCAL", "osd up 3"):
            assert lst.send_command(bad) is False
        assert ser.written == [b"OSD UP 3\n"]

    def test_rate_limit(self):
        lst, _seen, ser, clock = _listener()
        sent = [lst.send_command("OSD?") for _ in range(pm.CMD_RATE_MAX + 3)]
        assert sent.count(True) == pm.CMD_RATE_MAX
        clock.advance(pm.CMD_RATE_WINDOW_S + 0.01)
        assert lst.send_command("OSD?") is True

    def test_calibration_window_blocks_commands(self):
        lst, seen, ser, clock = _listener()
        lst.parse_line("CAL:START PANEL")
        assert lst.busy and ("promicro.busy", True) in seen
        assert lst.send_command("OSD UP 1") is False
        assert lst.send_command("OSD STOP") is True              # always allowed
        lst.parse_line("CAL:END ABORT")
        assert not lst.busy and ("promicro.busy", False) in seen
        assert lst.send_command("OSD UP 1") is True
        # no CAL:END (USB lost mid-calibration): busy expires by itself
        lst.parse_line("CAL:START SWC")
        clock.advance(pm.BUSY_MAX_S + 1)
        assert not lst.busy

    def test_no_port_no_write(self):
        lst, _seen, _ser, _clock = _listener()
        lst._detach()
        assert lst.send_command("OSD?") is False

    def test_write_error_is_false(self):
        lst, _seen, ser, _clock = _listener()

        def boom(data):
            raise OSError("gone")
        ser.write = boom
        assert lst.send_command("OSD?") is False

    def test_lost_link_ends_busy_and_publishes(self):
        lst, seen, _ser, _clock = _listener()
        lst._set_connected(True)
        lst.parse_line("CAL:START SWC")
        lst._set_connected(False)
        assert not lst.busy
        assert ("promicro.connected", False) in seen and ("promicro.busy", False) in seen

    def test_reader_loop_reconnects_and_parses(self):
        bus = EventBus()
        got = []
        bus.subscribe("promicro.lux", lambda t, v, ts: got.append(v))
        lines = [b"LUX:5.0\r\n", b"", b"OSD:IDLE 0\r\n"]
        done = threading.Event()

        class Port(FakeSerial):
            def readline(self, n):
                if lines:
                    return lines.pop(0)
                done.set()
                raise OSError("unplugged")

        opened = []

        def factory(port, baud, timeout):
            assert baud == 115200
            opened.append(port)
            return Port()

        lst = ProMicroSerialListener(bus, None, port="/dev/ttyACM9", serial_factory=factory)
        lst.start()
        assert done.wait(5)
        lst.stop()
        assert got == [5.0] and opened[0] == "/dev/ttyACM9"
        assert pm.get_promicro() is None


def _run_reader(lines, port="/dev/ttyACM9", glob_fn=None, topics=("promicro.lux",
                                                                    "promicro.osd")):
    """Run the real reader loop over ``lines`` (bytes, as readline returns
    them) until the fake port is exhausted. Returns (published, written)."""
    bus = EventBus()
    got = []
    for topic in topics:
        bus.subscribe(topic, lambda t, v, ts: got.append((t, v)))
    done = threading.Event()
    written = []
    lines = list(lines)

    class Port(FakeSerial):
        def write(self, data):
            written.append(data)
            return len(data)

        def readline(self, n):
            assert n == pm.MAX_LINE_BYTES
            if lines:
                return lines.pop(0)
            done.set()
            raise OSError("unplugged")

    kw = {"port": port} if glob_fn is None else {"port": "", "glob_fn": glob_fn}
    lst = ProMicroSerialListener(bus, None, serial_factory=lambda p, b, timeout: Port(), **kw)
    lst.start()
    assert done.wait(5)
    lst.stop()
    return got, written


class TestReaderRobustness:
    def test_tail_of_an_overlong_line_is_not_parsed(self):
        n = pm.MAX_LINE_BYTES
        long_line = b"X" * n                                   # no newline: cut by readline
        tail = b"OSD:IDLE 0\n"                                 # its tail looks like a status
        got, _ = _run_reader([long_line, b"Y" * n, tail, b"LUX:12.0\n"])
        assert got == [("promicro.lux", 12.0)]

    def test_short_line_without_newline_still_parsed(self):
        got, _ = _run_reader([b"LUX:3.0"])                      # read timeout mid-stream
        assert got == [("promicro.lux", 3.0)]

    def test_asks_for_the_light_sensor_after_connect(self):
        got, written = _run_reader([b"LUXSENS:BH1750@0x23\n", b"LUX: zakres auto\n"],
                                   topics=("promicro.lux_sensor", "promicro.lux"))
        assert written[0] == b"LUX?\n"
        assert got == [("promicro.lux_sensor", "BH1750@0x23")]  # the text line is noise

    def test_board_found_later_without_configured_port(self, monkeypatch):
        monkeypatch.setattr(pm, "RECONNECT_MIN_S", 0.01)
        calls = []

        def glob_fn(pattern):
            calls.append(pattern)
            if len(calls) < 3:
                return []                                       # not enumerated yet
            return ["/dev/serial/by-id/usb-Arduino_LLC_Arduino_Micro-if00"]

        got, _ = _run_reader([b"LUX:7.0\n"], glob_fn=glob_fn)
        assert len(calls) >= 3 and got == [("promicro.lux", 7.0)]


def test_start_respects_enabled_flag(monkeypatch):
    assert pm.start_promicro_serial(EventBus(), {"arduino": {"promicro": {"enabled": False}}}) \
        is None
    monkeypatch.setattr(pm, "find_promicro_port", lambda glob_fn=None: None)
    lst = pm.start_promicro_serial(EventBus(), {})
    try:
        assert lst is not None and not lst.available and pm.get_promicro() is lst
    finally:
        lst.stop()


class TestReverseGear:
    def _listener(self):
        lst, _, _, _ = _listener()
        seen = []
        lst._bus.subscribe("hal.reverse_gear", lambda t, v, ts: seen.append(v))
        lst._set_connected(True)
        return lst, seen

    def test_line_publishes_and_repeats(self):
        lst, seen = self._listener()
        for line in ("REV:0", "REV:1", "REV:1", "REV:0"):
            lst.parse_line(line)
        assert seen == [False, True, True, False]

    @pytest.mark.parametrize("line", ["REV:", "REV:2", "REV:01", "REV: 1", "REV", "rev:1"])
    def test_garbage_publishes_nothing(self, line):
        lst, seen = self._listener()
        lst.parse_line(line)
        assert seen == []

    def test_lost_link_ends_reverse(self):
        lst, seen = self._listener()
        lst.parse_line("REV:1")
        lst._set_connected(False)
        assert seen == [True, False]

    def test_lost_link_out_of_reverse_is_silent(self):
        lst, seen = self._listener()
        lst.parse_line("REV:0")
        lst._set_connected(False)
        assert seen == [False]
