"""Pro Micro v8.7: both ladders, stalk, OSD brightness keys, I2C light sensor,
gauge taps — firmware checks that run without arduino-cli.

* every pure header has a g++ host harness (arduino/rotary_encoder/test/),
  the same ones ``make -C arduino rotary_encoder-test`` runs;
* the whole sketch gets a host ``g++ -c`` pass against tiny stand-ins
  for Arduino.h / HID-Project / EEPROM / Wire, for the default FEATURE set
  of this car and for the other legal sets; illegal pin combinations must
  stop at their ``#error``;
* static checks: pins (D4 == A6, D9 == A9, D10 == A10; A4/A5 not broken
  out), fail-safe OSD outputs, non-blocking command reader, documentation.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SKETCH_DIR = REPO / "arduino" / "rotary_encoder"
SKETCH = SKETCH_DIR / "rotary_encoder.ino"
TEST_DIR = SKETCH_DIR / "test"
HOST_TESTS = ("press_logic", "ladder_logic", "osd_logic", "cmd_parse", "lux_logic",
              "gauge_logic", "telemetry_fmt", "reverse_logic")
#: Switches the sketch defines by default (this car) — the syntax test
#: comments them all out and passes its own set with -D.
SWITCH_RE = re.compile(r"^#define ((?:FEATURE_\w+)|STALK_F9|OSD_SWAP_KEYS)\b", re.M)
DEFAULT_FEATURES = {"FEATURE_SWC", "FEATURE_PANEL", "FEATURE_STALK", "FEATURE_OSD",
                    "FEATURE_LUX", "FEATURE_GAUGES", "FEATURE_REVERSE"}


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


@pytest.fixture(scope="module")
def ino() -> str:
    return SKETCH.read_text(encoding="utf-8")


def _gxx() -> str:
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    return gxx


# ── host harnesses ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", HOST_TESTS)
def test_host_harness(tmp_path, name):
    gxx = _gxx()
    exe = tmp_path / name
    build = subprocess.run([gxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-o", str(exe),
                            str(TEST_DIR / f"test_{name}.cpp")],
                           capture_output=True, text=True, timeout=120)
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert f"{name}: OK" in run.stdout


def test_makefile_runs_every_harness():
    mk = (REPO / "arduino" / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^test: .*\brotary_encoder-test\b", mk, flags=re.M)
    listed = re.search(r"^ROTARY_HOST_TESTS := (.*)$", mk, flags=re.M).group(1).split()
    assert sorted(listed) == sorted(HOST_TESTS)
    assert "rotary_encoder/test/test_$$t.cpp" in mk
    for name in HOST_TESTS:
        assert (TEST_DIR / f"test_{name}.cpp").is_file()


# ── whole-sketch syntax pass ────────────────────────────────────────────────

_STUBS = {
    "Arduino.h": """
#pragma once
#include <stdint.h>
#include <stdlib.h>
class __FlashStringHelper;
#define F(s) (reinterpret_cast<const __FlashStringHelper*>(s))
enum { LOW = 0, HIGH = 1, INPUT = 0, OUTPUT = 1, INPUT_PULLUP = 2, CHANGE = 1 };
enum { HEX = 16 };
// ATmega32U4 (Leonardo/Micro variant): A0..A5 = 18..23, A6..A11 = D4, D6, D8,
// D9, D10, D12 (24..29 resolve to those digital pins in the core).
enum { A0 = 18, A1, A2, A3, A4, A5, A6 = 24, A7, A8, A9, A10, A11 };
struct SerialStub {
  void begin(long) {}
  int available() { return 0; }
  int read() { return -1; }
  template <class T> void print(T) {}
  template <class T> void print(T, int) {}
  template <class T> void println(T) {}
  template <class T> void println(T, int) {}
  void println() {}
  int availableForWrite() { return 63; }
  size_t write(const uint8_t *, size_t n) { return n; }
};
extern SerialStub Serial;
struct USBDeviceStub { bool configured() { return true; } };
extern USBDeviceStub USBDevice;
void pinMode(uint8_t, uint8_t); void digitalWrite(uint8_t, uint8_t);
int digitalRead(uint8_t); int analogRead(uint8_t);
void delayMicroseconds(unsigned int); void delay(unsigned long); unsigned long millis();
int digitalPinToInterrupt(int); void attachInterrupt(int, void(*)(), int);
""",
    "avr/wdt.h": "#pragma once\n#define WDTO_2S 7\n"
                 "void wdt_disable(); void wdt_enable(int); void wdt_reset();\n",
    "HID-Project.h": """
#pragma once
#include <stdint.h>
enum KeyboardKeycode : uint8_t { KEY_HOME, KEY_F5, KEY_F6, KEY_F7, KEY_F8, KEY_F9, KEY_F13,
  KEY_F14, KEY_F15, KEY_RETURN, KEY_BACKSPACE, KEY_UP_ARROW, KEY_DOWN_ARROW };
enum ConsumerKeycode : uint16_t { MEDIA_VOLUME_UP, MEDIA_VOLUME_DOWN, MEDIA_VOLUME_MUTE,
  MEDIA_NEXT, MEDIA_PREVIOUS, MEDIA_PLAY_PAUSE };
struct KB { void begin() {} void press(KeyboardKeycode) {} void release(KeyboardKeycode) {} };
struct CS { void begin() {} void write(ConsumerKeycode) {} };
extern KB Keyboard; extern CS Consumer;
""",
    "EEPROM.h": "#pragma once\n#include <stdint.h>\n"
                "struct EE { uint8_t read(int) { return 0; } void update(int, uint8_t) {} };\n"
                "extern EE EEPROM;\n",
    # The Wire API of arduino:avr 1.8.6 that the sketch uses — nothing more,
    # so a call to anything else fails this test.
    "Wire.h": """
#pragma once
#include <stdint.h>
struct TwoWireStub {
  void begin() {}
  void setClock(uint32_t) {}
  void setWireTimeout(uint32_t, bool) {}
  void clearWireTimeoutFlag() {}
  void beginTransmission(uint8_t) {}
  uint8_t endTransmission() { return 0; }
  uint8_t endTransmission(bool) { return 0; }
  uint8_t requestFrom(uint8_t, uint8_t) { return 0; }
  int read() { return 0; }
  uint8_t write(uint8_t) { return 1; }
};
extern TwoWireStub Wire;
""",
}


def _syntax(tmp_path: Path, features: set) -> subprocess.CompletedProcess:
    gxx = _gxx()
    for name, body in _STUBS.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    text = SWITCH_RE.sub(r"// (test) #define \1", SKETCH.read_text(encoding="utf-8"))
    src = tmp_path / "rotary_encoder.cpp"
    src.write_text("#include <Arduino.h>\n" + text, encoding="utf-8")
    # A real compile (-c), not -fsyntax-only: unused static helpers and other
    # back-end warnings only show up there.
    return subprocess.run([gxx, "-std=gnu++11", "-Wall", "-Wextra", "-Werror", "-c",
                           "-o", str(tmp_path / "rotary_encoder.o"),
                           f"-I{tmp_path}", f"-I{SKETCH_DIR}",
                           *(f"-D{f}" for f in sorted(features)), str(src)],
                          capture_output=True, text=True, timeout=120)


def test_default_switches_are_this_cars_set(ino):
    found = set(SWITCH_RE.findall(ino))
    assert found == DEFAULT_FEATURES


@pytest.mark.parametrize("features", [
    DEFAULT_FEATURES,
    DEFAULT_FEATURES | {"STALK_F9", "OSD_SWAP_KEYS", "FEATURE_OSD_POWER", "FEATURE_LIGHT"},
    {"FEATURE_SWC"},
    {"FEATURE_PANEL"},
    {"FEATURE_OSD"},
    {"FEATURE_LUX"},
    {"FEATURE_GAUGES"},
    {"FEATURE_STALK"},
    {"FEATURE_REVERSE"},
    # the legacy wiring (encoder, buttons, music panel, LDR) — without the
    # v8.7 groups it collides with
    {"FEATURE_SWC", "FEATURE_PANEL", "FEATURE_ENCODER", "FEATURE_BUTTONS",
     "FEATURE_MUSIC", "FEATURE_LIGHT", "FEATURE_STALK"},
], ids=lambda f: "+".join(sorted(x.replace("FEATURE_", "") for x in f)))
def test_sketch_host_syntax(tmp_path, features):
    res = _syntax(tmp_path, features)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("features, message", [
    ({"FEATURE_ENCODER", "FEATURE_LUX"}, "D2/D3"),
    ({"FEATURE_MUSIC", "FEATURE_OSD"}, "FEATURE_MUSIC"),
    ({"FEATURE_MUSIC", "FEATURE_GAUGES"}, "FEATURE_MUSIC"),
    ({"FEATURE_BUTTONS", "FEATURE_GAUGES"}, "D9"),
    ({"FEATURE_BUTTONS", "FEATURE_REVERSE"}, "D5"),
    ({"FEATURE_SWC", "FEATURE_OSD_POWER"}, "FEATURE_OSD_POWER wymaga"),
    ({"FEATURE_SWC", "FEATURE_FUEL"}, "A4"),
    (set(), "Wszystkie FEATURE_"),
])
def test_pin_conflicts_stop_the_build(tmp_path, features, message):
    res = _syntax(tmp_path, features)
    assert res.returncode != 0
    assert "#error" in res.stderr and message in res.stderr


# ── static checks ──────────────────────────────────────────────────────────

class TestPins:
    def test_pin_map(self, ino):
        code = _code(ino)
        for line in ("#define SWC_PIN1  A0", "#define SWC_PIN2  A6",
                     "#define STALK_BTN_PIN A2", "#define LDR_PIN       A1", "#define REVERSE_PIN   5",
                     "#define OSD_PIN_LEFT  14", "#define OSD_PIN_RIGHT 15",
                     "#define OSD_PIN_POWER 16", "#define GAUGE_FUEL_PIN   A3",
                     "#define GAUGE_TEMP_PIN   A10", "#define GAUGE_SUPPLY_PIN A9"):
            assert line in code, line
        # A4 / A5 are not broken out on a classic Pro Micro
        assert not re.search(r"\bA[45]\b", re.sub(r'"[^"\n]*"', '""', code))

    def test_brighter_is_right_unless_swapped(self, ino):
        code = _code(ino)
        block = code.split("#ifdef OSD_SWAP_KEYS", 1)[1].split("#endif", 1)[0]
        swapped, normal = block.split("#else")
        assert "#define OSD_PIN_BRIGHTER OSD_PIN_LEFT" in swapped
        assert "#define OSD_PIN_BRIGHTER OSD_PIN_RIGHT" in normal
        assert "#define OSD_PIN_DARKER   OSD_PIN_LEFT" in normal


class TestFailSafe:
    def test_osd_outputs_low_first_thing_in_setup(self, ino):
        code = _code(ino)
        setup = code.split("void setup() {", 1)[1]
        first = setup.index("pinMode(OSD_PIN_LEFT, OUTPUT);")
        # level before direction, before anything else in setup()
        assert setup.index("digitalWrite(OSD_PIN_LEFT, LOW);") < first
        assert setup.index("digitalWrite(OSD_PIN_RIGHT, LOW);") < first
        assert setup.index("osdInit(osdQ);") < setup.index("wdt_disable();")
        assert first < setup.index("Keyboard.begin();")

    def test_osd_released_on_usb_loss_and_during_calibration(self, ino):
        code = _code(ino)
        svc = code.split("void osdService(uint32_t now) {", 1)[1].split("\n}\n", 1)[0]
        assert "!USBDevice.configured()" in svc and "osdStop(osdQ);" in svc
        cal = code.split("bool calibratePod(LadderPod &p) {", 1)[1].split("\n}\n", 1)[0]
        assert cal.index("osdAllOff();") < cal.index("calWait(")
        assert "flushSerialInput();" in cal              # commands sent meanwhile: dropped
        assert "wdt_disable" not in cal                  # watchdog stays on …
        wait = code.split("static bool calWait(", 1)[1].split("\n}\n", 1)[0]
        assert "wdt_reset();" in wait and "CAL_STEP_TIMEOUT_MS" in wait   # … and is fed

    def test_first_press_starts_when_the_pin_goes_high(self, ino):
        code = _code(ino)
        cmd = code.split("static void osdCommand(", 1)[1].split("\n}\n", 1)[0]
        for start in ("OSD_KEY_UP, c.a", "OSD_KEY_DN, c.a", "osdStartTest(osdQ, OSD_MENU_KEY, now)"):
            after = cmd.split(start, 1)[1]
            # reply first, then drive the pin at once
            assert after.index("osdKick();") < after.index("break;"), start
        lux = code.split("void luxService(uint32_t now) {", 1)[1]
        assert lux.index("if (osdPressTimed(osdQ)) return;") < lux.index("luxDetect(")

    def test_eeprom_magic_written_last_and_only_on_change(self, ino):
        code = _code(ino)
        assert "EEPROM.write(" not in code             # update() everywhere
        cal = code.split("bool calibratePod(LadderPod &p) {", 1)[1].split("\n}\n", 1)[0]
        inval = cal.index("EEPROM.update(p.magicAddr, 0xFF);")
        data = cal.index("EEPROM.update(p.dataAddr")
        magic = cal.index("EEPROM.update(p.magicAddr, p.magicValue);")
        assert inval < data < magic
        reset = code.split("void resetPod(LadderPod &p) {", 1)[1].split("\n}\n", 1)[0]
        # no write at all when the calibration is already gone
        assert reset.index("!= p.magicValue") < reset.index("return;") \
            < reset.index("EEPROM.update(p.magicAddr, 0xFF);")

    def test_exactly_one_key_driven(self, ino):
        code = _code(ino)
        apply_ = code.split("void osdApply(uint8_t key) {", 1)[1].split("\n}\n", 1)[0]
        assert "key == OSD_KEY_UP ? HIGH : LOW" in apply_
        assert "key == OSD_KEY_DN ? HIGH : LOW" in apply_

    def test_no_blocking_serial_reads(self, ino):
        code = _code(ino)
        assert "readStringUntil" not in code and "String " not in code
        assert "setTimeout" not in code
        assert "lineFeed(cmdReader, ch)" in code and "rateAllow(cmdRate, now)" in code
        # ADC / ADC2 monitor is a state machine, not a delay loop
        diag = code.split("void diagService(uint32_t now) {", 1)[1].split("\n}\n", 1)[0]
        assert "delay(" not in diag

    def test_i2c_cannot_hang(self, ino):
        code = _code(ino)
        assert "Wire.setWireTimeout(LUX_I2C_TIMEOUT_US, true);" in code
        assert "#define LUX_I2C_TIMEOUT_US 25000" in code
        assert "LUX_DETECT_MS    10000" in code          # absent → retry every 10 s


class TestProtocol:
    def test_lines_documented_in_header(self, ino):
        header = ino.split("*/", 1)[0]
        for token in ("LUX:<lx>", "LUXSENS:", "GAUGE:F=<adc>,T=<adc>,V=<adc>", "OSD:BUSY",
                      "OSD:IDLE 0", "OSD:ACK", "ERR:RATE", "HELP", "OSD TEST", "LUX?",
                      "GAUGE?", "RESET2", "CAL2", "ADC2", "VAL2"):
            assert token in header, token

    def test_no_fuel_line_from_the_pro_micro(self, ino):
        # FUEL: belongs to sensor_hub (sender fed directly, another scale);
        # BCM's fuel_sender would misread a gauge-tap value.
        code = _code(ino)
        assert '"FUEL:' not in code and 'F("FUEL' not in code
        assert "fmtGaugeLine(" in code
        fmt = (SKETCH_DIR / "telemetry_fmt.h").read_text(encoding="utf-8")
        assert '"GAUGE:F="' in fmt and '"FUEL' not in fmt

    def test_periodic_telemetry_never_waits_for_the_host(self, ino):
        # USB_Send waits up to 250 ms per print when the host stops reading:
        # telemetry goes out as one Serial.write, only when it fits right away.
        code = _code(ino)
        tx = code.split("\nbool txLine(", 1)[1].split("\n}\n", 1)[0]
        assert "Serial.availableForWrite()" in tx and "Serial.write(" in tx
        for fn in ("void gaugeService(uint32_t now) {", "void luxService(uint32_t now) {"):
            body = code.split(fn, 1)[1].split("\n}\n", 1)[0]
            assert "txLine(" in body, fn
            assert "Serial.print" not in body, fn
        loop = code.split("void loop() {", 1)[1].split("\n}\n", 1)[0]
        # the watchdog is fed again after the pods and after the telemetry block
        assert loop.count("wdt_reset();") >= 3
        assert loop.rindex("wdt_reset();") > loop.index("gaugeService(")

    def test_calibration_window_is_announced(self, ino):
        code = _code(ino)
        cal = code.split("bool calibratePod(LadderPod &p) {", 1)[1].split("\n}\n", 1)[0]
        assert 'F("CAL:START ")' in cal
        assert 'F("CAL:END OK")' in cal and 'F("CAL:END ABORT")' in cal
        assert cal.index("flushSerialInput();") < cal.index("CAL:END")

    def test_help_lists_every_parser_command(self, ino):
        parser = (SKETCH_DIR / "cmd_parse.h").read_text(encoding="utf-8")
        keywords = set(re.findall(r'\{"([A-Z0-9?]+)", CMD_\w+\}', parser))
        help_ = _code(ino).split("void printHelp() {", 1)[1].split("\n}\n", 1)[0]
        for kw in keywords - {"?"}:
            assert kw in help_, kw
        for kw in ("OSD UP", "OSD DN", "OSD TEST", "OSD STOP", "OSD?", "OSD T", "OSD PWR"):
            assert kw in help_, kw


class TestDocs:
    def test_flashing_guide_for_arduino_ide_on_windows(self):
        guide = (REPO / "docs" / "ARDUINO_SETUP_GUIDE.md").read_text(encoding="utf-8")
        sec = guide.split("## 5A.", 1)[1].split("\n## ", 1)[0]
        for token in ("Arduino Micro", "HID-Project", "Keyboard", "FEATURE_OSD",
                      "FEATURE_LUX", "FEATURE_GAUGES", "115200", "RST", "arduino-cli",
                      "OSD TEST", "LUX?", "GAUGE?"):
            assert token in sec, token

    def test_wiring_docs(self):
        sch = (REPO / "docs" / "SCHEMATY_POLACZEN.md").read_text(encoding="utf-8")
        for token in ("#### 4.4.4", "#### 4.4.5", "#### 4.4.6", "PC817", "BH1750",
                      "100 kΩ", "33 kΩ", "Zener", "D14", "D15", "A10", "A9"):
            assert token in sch, token
        todo = (REPO / "docs" / "TODO_2026-12-09.md").read_text(encoding="utf-8")
        for token in ("FEATURE_OSD", "FEATURE_LUX", "FEATURE_GAUGES", "OSD_SWAP_KEYS",
                      "OSD TEST", "LUX?", "GAUGE?", "CAL2", "RESET2"):
            assert token in todo, token
        shop = (REPO / "docs" / "LISTA_ZAKUPOWA.md").read_text(encoding="utf-8")
        assert "GY-302" in shop and "5V1" in shop
