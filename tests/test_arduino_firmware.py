"""Static checks for the sensor_hub firmware and its build plumbing.

There is no arduino-cli in the test environment (the CI ``arduino`` job
compiles for real), so these tests pin the text: the optional variants are
built by ``make -C arduino sensor_hub-variants`` and CI calls it, the sketch
keeps its pin-conflict guards, and the switches stay commented out so a
``-DFEATURE_…`` flag (``SENSOR_HUB_FEATURES=…`` for a normal build/upload) is
the only thing turning them on.

A host-side ``g++ -fsyntax-only`` pass over the sketch with tiny stand-ins for
the Arduino headers additionally catches typos in the ``#ifdef`` blocks and
checks that the ``#error`` guards fire. It is a smoke test, not a substitute
for the AVR build (skipped when g++ is missing).

The power-button decisions live in ``sensor_hub/power_logic.h`` (plain C++);
``test_power_logic.cpp`` drives them on a simulated M910q, across the
``millis()`` wrap (~49.7 days — the Nano runs 24/7 from the buffer) and is run
here too, so CI's pytest job executes it (skipped without g++). Static checks
make sure no deadline is compared as ``now < deadline`` again.

The external wake (plan E, ``FEATURE_WAKE_DOOR/EXT/IR``, the buffered build
only) lives in ``sensor_hub/wake_logic.h``: the acceptance rules, the lease,
the rate limits, the door hold-off, the NEC decoder and the bounded line
reader for ``HOLD:<min>`` / ``RELEASE``. ``test_wake_logic.cpp`` runs them
on the same simulated M910q (also across the ``millis()`` / ``micros()``
wrap and a board reset that keeps ``.noinit``), from pytest too. The
``#error`` guards (no wake without the power LED, IR/EXT against the parking
sensors' echo pins) are checked by compiling the sketch with stubs.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
ARDUINO = REPO / "arduino"
SKETCH = ARDUINO / "sensor_hub" / "sensor_hub.ino"
POWER_LOGIC = ARDUINO / "sensor_hub" / "power_logic.h"
POWER_TEST = ARDUINO / "sensor_hub" / "test" / "test_power_logic.cpp"
WAKE_LOGIC = ARDUINO / "sensor_hub" / "wake_logic.h"
WAKE_TEST = ARDUINO / "sensor_hub" / "test" / "test_wake_logic.cpp"
MAKEFILE = ARDUINO / "Makefile"
CI = REPO / ".github" / "workflows" / "ci.yml"
UDEV = REPO / "config" / "udev" / "99-bcm-sensor-hub.rules"


@pytest.fixture(scope="module")
def ino() -> str:
    return SKETCH.read_text(encoding="utf-8")


def _code(text: str) -> str:
    """The sketch without // and /* */ comments (string literals have no
    comment markers in this sketch)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


# ── Makefile / CI ──────────────────────────────────────────────────────────


class TestBuildPlumbing:
    def test_makefile_has_variants_target(self):
        mk = MAKEFILE.read_text(encoding="utf-8")
        assert re.search(r"^sensor_hub-variants:", mk, flags=re.M)
        assert re.search(r"^SENSOR_HUB_VARIANTS \?=.*\bBATT_ADC\b.*\bBATT_INA226\b", mk, flags=re.M)
        body = mk.split("sensor_hub-variants:", 2)[-1].split("\n\n", 1)[0]
        # "A+B" variants: every name becomes its own -DFEATURE_ flag.
        assert """flags="-DFEATURE_$$(echo $$v | sed 's/+/ -DFEATURE_/g')";""" in body
        assert "compiler.cpp.extra_flags=$$flags" in body
        assert "--build-path" in body and "sensor_hub-$$v" in body   # one dir per variant
        assert "--profile default" in body
        assert "|| exit 1" in body                                  # a failing variant fails make
        phony = re.search(r"^\.PHONY:(.*?)(?<!\\)\n", mk, flags=re.M | re.S).group(1)
        assert "sensor_hub-variants" in phony

    def test_variants_have_a_ram_budget(self):
        """arduino-cli fails a sketch too big for flash on its own, but only
        WARNS about RAM — the variants target fails above SENSOR_HUB_RAM_MAX
        (75 % of the Nano's 2048 B, the rest is stack) and when the size
        summary is missing (a check that silently does nothing is worse)."""
        mk = MAKEFILE.read_text(encoding="utf-8")
        m = re.search(r"^SENSOR_HUB_RAM_MAX \?= (\d+)$", mk, flags=re.M)
        assert m and 1024 <= int(m.group(1)) <= 1536
        body = mk.split("\nsensor_hub-variants:", 1)[1].split("\n\n", 1)[0]
        assert "LC_ALL=C $(ARDUINO_CLI) compile" in body
        assert "Global variables use" in body and "$(SENSOR_HUB_RAM_MAX)" in body

    @pytest.mark.parametrize("mode, rc, text", [
        ("ok", 0, "RAM: 1100 B z 2048 B"),
        ("big", 2, "zmienne globalne 1700 B > SENSOR_HUB_RAM_MAX"),
        ("none", 2, "brak podsumowania RAM"),
        ("fail", 2, "error: something"),
    ])
    def test_ram_budget_with_a_fake_cli(self, tmp_path, mode, rc, text):
        make = shutil.which("make")
        if make is None:
            pytest.skip("make not installed")
        cli = tmp_path / "arduino-cli"
        cli.write_text(
            "#!/bin/sh\n"
            'case "$FAKE_MODE" in\n'
            "  ok) echo 'Global variables use 1100 bytes (53%) of dynamic memory, leaving 948 "
            "bytes for local variables. Maximum is 2048 bytes.'; exit 0 ;;\n"
            "  big) echo 'Global variables use 1700 bytes (83%) of dynamic memory, leaving 348 "
            "bytes for local variables. Maximum is 2048 bytes.'; exit 0 ;;\n"
            "  none) echo 'Sketch uses 20000 bytes'; exit 0 ;;\n"
            "  *) echo 'error: something'; exit 1 ;;\n"
            "esac\n", encoding="utf-8")
        cli.chmod(0o755)
        res = subprocess.run(
            [make, "-s", "-C", str(ARDUINO), "sensor_hub-variants", f"ARDUINO_CLI={cli}",
             f"VARIANTS_BUILD_DIR={tmp_path / 'build'}", "SENSOR_HUB_VARIANTS=WAKE_IR"],
            capture_output=True, text=True, timeout=60,
            env=dict(os.environ, FAKE_MODE=mode))
        assert res.returncode == rc, res.stdout + res.stderr
        assert text in res.stdout + res.stderr

    def test_clean_removes_variant_builds(self):
        mk = MAKEFILE.read_text(encoding="utf-8")
        clean = mk.split("\nclean:", 1)[1]
        assert "$(VARIANTS_BUILD_DIR)" in clean

    def test_variant_build_dirs_are_git_ignored(self):
        # arduino/build/… — covered by the unanchored "build/" rule.
        mk = MAKEFILE.read_text(encoding="utf-8")
        assert re.search(r"^VARIANTS_BUILD_DIR := \$\(CURDIR\)/build$", mk, flags=re.M)
        assert re.search(r"^build/$", (REPO / ".gitignore").read_text(), flags=re.M)

    def test_features_variable_defaults_to_empty(self):
        # Empty by default: `make` / `make sensor_hub` build the sketch as
        # committed, exactly like before.
        mk = MAKEFILE.read_text(encoding="utf-8")
        assert re.search(r"^SENSOR_HUB_FEATURES \?=\s*$", mk, flags=re.M)

    def test_upload_rule_works_for_phony_targets(self):
        # make never searches pattern rules for .PHONY targets, so a plain
        # "%-upload: %" made every *-upload a silent no-op.
        mk = MAKEFILE.read_text(encoding="utf-8")
        assert re.search(r"^\$\(addsuffix -upload,\$\(SKETCHES\)\): %-upload: %$", mk, flags=re.M)
        assert not re.search(r"^%-upload:", mk, flags=re.M)

    def test_host_test_target(self):
        mk = MAKEFILE.read_text(encoding="utf-8")
        assert re.search(r"^sensor_hub-test:", mk, flags=re.M)
        assert re.search(r"^test: .*\bsensor_hub-test\b", mk, flags=re.M)
        body = mk.split("\nsensor_hub-test:", 1)[1].split("\n\n", 1)[0]
        assert "sensor_hub/test/test_power_logic.cpp" in body
        assert "sensor_hub/test/test_wake_logic.cpp" in body
        assert "$(SENSOR_HUB_WAKE_TEST_BIN)" in body               # built AND run
        assert body.count("$(HOST_CXXFLAGS)") == 2                 # -Werror like esp32

    def test_ci_compiles_the_variants(self):
        ci = CI.read_text(encoding="utf-8")
        arduino_job = ci.split("\n  arduino:", 1)[1]
        runs = re.findall(r"run:\s*(.+)", arduino_job)
        assert "make -C arduino" in runs
        assert "make -C arduino sensor_hub-variants" in runs


# ── sketch text ────────────────────────────────────────────────────────────


class TestSketch:
    def test_switches_are_off_by_default(self, ino):
        code = _code(ino)
        assert not re.search(r"#\s*define\s+FEATURE_BATT_", code)
        assert not re.search(r"#\s*define\s+FEATURE_WAKE_", code)
        assert "#undef" not in code          # a -D flag must not be cancelled
        assert re.search(r"^// #define FEATURE_BATT_ADC\b", ino, flags=re.M)
        assert re.search(r"^// #define FEATURE_BATT_INA226\b", ino, flags=re.M)
        for name in ("WAKE_DOOR", "WAKE_EXT", "WAKE_IR"):
            assert re.search(rf"^// #define FEATURE_{name}\b", ino, flags=re.M)

    def test_conflict_guards(self, ino):
        assert re.search(r"#if defined\(FEATURE_BATT_INA226\) && \(defined\(FEATURE_CRUISE\) "
                         r"\|\| defined\(FEATURE_IMMO\)\)\n#error", ino)
        assert re.search(r"#if defined\(FEATURE_BATT_INA226\) && defined\(FEATURE_BATT_ADC\)\n#error", ino)

    def test_batt_blocks_and_hooks(self, ino):
        assert "#ifdef FEATURE_BATT_ADC" in ino and "#ifdef FEATURE_BATT_INA226" in ino
        assert re.search(r"#ifdef FEATURE_BATT_INA226\n#include <Wire.h>\n#endif", ino)
        setup = ino.split("void setup() {", 1)[1].split("\n}\n", 1)[0]
        # battInit before the banner, and both before the watchdog starts.
        assert setup.index("battInit();") < setup.index('"BCM v8.5 Sensor Hub ready"') \
            < setup.index("wdt_enable(")

    def test_batt_report_rides_on_the_full_state(self, ino):
        full = ino.split("void reportFullState() {", 1)[1].split("\n}\n", 1)[0]
        # Right after the PWR: block; only the fuel (FEATURE_FUEL_ADC) and wake report (WAKE:/LEASE:/
        # WAKESTAT:, compiled only with FEATURE_WAKE_*) comes after it.
        assert re.search(r"PWR_NAMES\[pwr\.state\]\);\n#endif\n#if defined\(FEATURE_BATT_ADC\) "
                         r"\|\| defined\(FEATURE_BATT_INA226\)\n  battReport\(\);\n#endif\n"
                         r"#ifdef FEATURE_FUEL_ADC\n  fuelReport\(\);\n#endif\n"
                         r"#ifdef SENSOR_HUB_WAKE\n  wakeReportFull\(\);\n#endif$", full)
        # …and NOT in the power-state setter, which prints PWR: on change only.
        setter = ino.split("void pwrReportState() {", 1)[1].split("\n}\n", 1)[0]
        assert "battReport" not in setter

    def test_protocol_line_documented(self, ino):
        header = ino.split("*/", 1)[0]
        assert "BATT:12650,-3400" in header

    def test_ina226_details(self, ino):
        assert "INA_CONFIG_VALUE  0x4527" in ino
        assert "Wire.setWireTimeout(" in ino
        # The two bytes are read in separate statements (operand order of
        # "read() << 8 | read()" is unspecified in C++).
        assert not re.search(r"Wire\.read\(\)[^;\n]*Wire\.read\(\)", _code(ino))

    def test_divider_alternative_documented(self, ino):
        assert "10k/2,2k" in ino and "R1_K=100, R2_K=22" in ino

    def test_wire_timeout_needs_avr_core_183(self):
        # Wire.setWireTimeout appeared in arduino:avr 1.8.3.
        y = (ARDUINO / "sensor_hub" / "sketch.yaml").read_text(encoding="utf-8")
        m = re.search(r"platform: arduino:avr \((\d+)\.(\d+)\.(\d+)\)", y)
        assert m and tuple(map(int, m.groups())) >= (1, 8, 3)


# ── power button (FEATURE_PWRBTN) ──────────────────────────────────────────


@pytest.fixture(scope="module")
def logic() -> str:
    return POWER_LOGIC.read_text(encoding="utf-8")


class TestPowerButton:
    # "now < deadline" / "deadline > now" — wrong once millis() wraps: the old
    # deadline stays huge while now restarts from 0 (bug: "now < pwrSettleUntil"
    # froze power control for weeks after ~49.7 days of uptime).
    _DEADLINE_CMP = re.compile(r"\bnow\s*<(?!<)\s*[A-Za-z_][\w.]*|[A-Za-z_][\w.]*\s*>(?!>)\s*now\b")

    def test_no_absolute_time_comparisons(self, ino, logic):
        wake = WAKE_LOGIC.read_text(encoding="utf-8")
        for name, text in (("sensor_hub.ino", ino), ("power_logic.h", logic),
                           ("wake_logic.h", wake)):
            bad = [m.group(0) for m in self._DEADLINE_CMP.finditer(_code(text))]
            assert bad == [], f"{name}: {bad}"
        assert "pwrSettleUntil" not in ino

    def test_settle_deadline_is_rollover_safe(self, logic):
        code = _code(logic)
        assert "if ((int32_t)(now - s.settleUntil) < 0) return PWR_ACT_NONE;" in code
        # The signed difference only works for deadlines < 2^31 ms (~24.8 days)
        # away, so the deadline is dropped once it has passed.
        settle = code.split("if (s.settling) {", 1)[1].split("}", 1)[0]
        assert "s.settling = false;" in settle
        # 32-bit time on the host too, or the wrap tests would test nothing.
        assert "unsigned long" not in code

    def test_pulse_end_uses_a_flag_not_zero(self, ino):
        code = _code(ino)
        assert "if ((long)(now - pwrPulseUntil) >= 0) {" in code
        assert "bool          pwrPulsing" in code
        assert not re.search(r"if\s*\(\s*pwrPulseUntil\s*\)", code)

    def test_long_only_from_sleep(self, logic):
        code = _code(logic)
        assert code.count("return PWR_ACT_LONG;") == 1
        escalation = code.split("switch (s.state) {", 1)[1]
        sleep_case = escalation.split("case PWR_SLEEP:", 1)[1].split("case ", 1)[0]
        assert "return PWR_ACT_LONG;" in sleep_case
        running_case = escalation.split("case PWR_RUNNING:", 1)[1].split("default:", 1)[0]
        assert "return pwrShort(s, now, PWR_SLEEP);" in running_case
        assert "LONG" not in running_case
        # …and only from a state that has really HELD, never inside the
        # host's suspend window.
        before = code.split("switch (s.state) {", 1)[0].rsplit("if (!s.ignLevel && s.escDue", 1)[1]
        assert "if (!steady) return PWR_ACT_NONE;" in before
        assert "if (s.grace) return PWR_ACT_NONE;" in before

    def test_steady_means_held_not_just_equal(self, logic):
        # Review finding: "stable == state" alone passes every flicker window
        # that happens to read the old stable value (S3 woken every hour).
        steady = _code(logic).split("inline bool pwrSteady(", 1)[1].split("\n}\n", 1)[0]
        assert "s.state == s.stable" in steady
        assert "(uint32_t)(now - s.stateSince) >= PWR_STABLE_MS" in steady
        assert "s.state != PWR_UNKNOWN" in steady

    def test_suspend_grace_covers_the_host_stop_timeout(self, logic):
        # bcm-power-toggle.sh stops bcm-headunit (TimeoutStopSec) before it
        # suspends; the window in which no second SHORT is sent must be longer.
        grace = int(re.search(r"#define PWR_SUSPEND_GRACE_MS\s+(\d+)UL", logic).group(1))
        unit = (REPO / "config" / "systemd" / "bcm-headunit-x86.service").read_text(encoding="utf-8")
        stop_s = int(re.search(r"^TimeoutStopSec=(\d+)$", unit, flags=re.M).group(1))
        assert grace >= (stop_s + 30) * 1000
        script = (REPO / "config" / "scripts" / "bcm-power-toggle.sh").read_text(encoding="utf-8")
        assert "systemctl stop bcm-headunit.service" in script

    def test_external_wake_rearms_escalation(self, logic):
        code = _code(logic)
        assert re.search(r"s\.stable == PWR_RUNNING && prev != PWR_RUNNING && s\.ignKnown && "
                         r"!s\.ignLevel\) \{\s*pwrArmEscalation\(s, now\);", code)
        arm = code.split("inline void pwrArmEscalation(", 1)[1].split("\n}\n", 1)[0]
        assert "s.offDone = false;" in arm and "s.ignOffAt = now;" in arm

    def test_sketch_uses_the_logic(self, ino):
        assert re.search(r'#ifdef FEATURE_PWRBTN\n#include "power_logic.h"\n#endif', ino)
        # LED decoding lives in the header too (host-tested), not in the sketch.
        observe = ino.split("void pwrObserveLed(unsigned long now) {", 1)[1].split("\n}\n", 1)[0]
        assert "if (pwrLedSample(pwrLed, lit, now)) pwrObserve(pwr, pwrLed.decoded, now);" in observe
        assert "pwrLedEdges" not in ino and "PWR_LED_WINDOW_MS     1600UL" not in ino
        assert "pwrLedInit(pwrLed, millis());" in ino
        handler = ino.split("void handlePwrButton(unsigned long now) {", 1)[1].split("\n}\n", 1)[0]
        assert "pwrStep(pwr, now, inIgn.state)" in handler
        assert "pwrPulseDone(pwr, now);" in handler
        setup = ino.split("void setup() {", 1)[1].split("\n}\n", 1)[0]
        assert "pwrInit(pwr, PWR_CLOSED_LOOP, millis());" in setup


def test_udev_template_is_inert_until_filled():
    text = UDEV.read_text(encoding="utf-8")
    rules = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    assert len(rules) == 1
    rule = rules[0]
    for part in ('SUBSYSTEM=="tty"', 'ATTRS{idVendor}=="1a86"', 'ATTRS{idProduct}=="7523"',
                 'SYMLINK+="ttyBCM_SENSOR"', 'GROUP="dialout"', 'MODE="0660"'):
        assert part in rule
    m = re.search(r'ENV\{ID_PATH\}=="([^"]*)"', rule)
    assert m and m.group(1).startswith("UZUPELNIJ")   # never matches a real path
    assert "udevadm info -q property -n /dev/ttyUSB" in text


# ── host syntax smoke test ─────────────────────────────────────────────────

_STUBS = {
    "Arduino.h": """
#pragma once
#include <stdint.h>
#include <stddef.h>
class __FlashStringHelper;
#define F(s) (reinterpret_cast<const __FlashStringHelper*>(s))
enum { LOW = 0, HIGH = 1, INPUT = 0, OUTPUT = 1, INPUT_PULLUP = 2 };
enum { A0 = 14, A1, A2, A3, A4, A5, A6, A7 };
struct SerialStub {
  void begin(long) {}
  int available() { return 0; }
  int read() { return -1; }
  template <class T> void print(T) {}
  template <class T> void println(T) {}
  void print(float, int) {}
  void println(float, int) {}
  void println() {}
};
extern SerialStub Serial;
void pinMode(uint8_t, uint8_t);
void digitalWrite(uint8_t, uint8_t);
int digitalRead(uint8_t);
int analogRead(uint8_t);
void delayMicroseconds(unsigned int);
void delay(unsigned long);
unsigned long millis();
unsigned long micros();
unsigned long pulseIn(uint8_t, uint8_t, unsigned long);
void noInterrupts();
void interrupts();
// avr/io.h + avr/interrupt.h (Arduino.h includes both on the real core)
#define _BV(bit) (1 << (bit))
extern volatile uint8_t PINC, PCMSK1, PCICR, PCIFR;
#define PINC3 3
#define PCINT11 3
#define PCIE1 1
#define PCIF1 1
#define ISR(vector) extern "C" void vector(void)
""",
    "avr/wdt.h": """
#pragma once
#define WDTO_2S 7
void wdt_disable(); void wdt_enable(int); void wdt_reset();
""",
    "Wire.h": """
#pragma once
#include <stdint.h>
#include <stddef.h>
struct TwoWire {
  void begin() {}
  void setClock(uint32_t) {}
  void setWireTimeout(uint32_t, bool) {}
  void beginTransmission(uint8_t) {}
  size_t write(uint8_t) { return 1; }
  uint8_t endTransmission(bool = true) { return 0; }
  uint8_t requestFrom(uint8_t, uint8_t) { return 2; }
  int read() { return 0; }
};
extern TwoWire Wire;
""",
    "OneWire.h": "#pragma once\nstruct OneWire { OneWire(int) {} };\n",
    "DallasTemperature.h": """
#pragma once
struct OneWire;
struct DallasTemperature {
  DallasTemperature(OneWire*) {}
  void begin() {}
  void setWaitForConversion(bool) {}
  void requestTemperatures() {}
  float getTempCByIndex(int) { return 0; }
};
""",
}


@pytest.fixture(scope="module")
def host_tree(tmp_path_factory):
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    root = tmp_path_factory.mktemp("sensor_hub_host")
    for name, body in _STUBS.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    # arduino-cli prepends Arduino.h to the .ino the same way.
    src = root / "sensor_hub.cpp"
    src.write_text("#include <Arduino.h>\n" + SKETCH.read_text(encoding="utf-8"),
                   encoding="utf-8")
    return gxx, root, src


def _syntax(host_tree, *defines):
    gxx, root, src = host_tree
    # -I sketch dir: the copied .ino includes "power_logic.h" next to it.
    return subprocess.run(
        [gxx, "-std=gnu++11", "-fsyntax-only", f"-I{root}", f"-I{SKETCH.parent}",
         *defines, str(src)],
        capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("defines", [(), ("-DFEATURE_BATT_ADC",), ("-DFEATURE_BATT_INA226",),
                                     ("-DFEATURE_FUEL_ADC", "-DFEATURE_BATT_ADC"),
                                     ("-DFEATURE_FUEL_ADC", "-DFEATURE_FUEL_DRIVE"),
                                     ("-DFEATURE_ONLY_TEMP",), ("-DFEATURE_LUX",),
                                     ("-DFEATURE_ONLY_SENSORS",),
                                     ("-DFEATURE_LUX", "-DFEATURE_BATT_INA226")])
def test_host_syntax_of_each_variant(host_tree, defines):
    res = _syntax(host_tree, *defines)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("defines, message", [
    (("-DFEATURE_BATT_ADC", "-DFEATURE_BATT_INA226"), "Wybierz jedno zrodlo"),
    (("-DFEATURE_BATT_INA226", "-DFEATURE_CRUISE"), "FEATURE_BATT_INA226 uzywa A4/A5"),
    (("-DFEATURE_BATT_INA226", "-DFEATURE_IMMO"), "FEATURE_BATT_INA226 uzywa A4/A5"),
    (("-DFEATURE_LUX", "-DFEATURE_CRUISE"), "FEATURE_LUX uzywa A4/A5"),
    (("-DFEATURE_LUX", "-DFEATURE_IMMO"), "FEATURE_LUX uzywa A4/A5"),
    (("-DFEATURE_FUEL_DRIVE",), "FEATURE_FUEL_DRIVE wymaga FEATURE_FUEL_ADC"),
    (("-DFEATURE_FUEL_ADC", "-DFEATURE_FUEL_DRIVE", "-DFEATURE_AIRBAG"), "FEATURE_FUEL_DRIVE zasila"),
])
def test_host_guards_fire(host_tree, defines, message):
    res = _syntax(host_tree, *defines)
    assert res.returncode != 0
    assert message in res.stderr


def test_only_temp_leaves_just_the_thermometer(host_tree):
    """Unwired inputs must not report an ignition or doors, and nothing may
    press the computer's power button."""
    gxx, root, src = host_tree
    out = subprocess.run([gxx, "-E", "-dM", f"-I{root}", f"-I{SKETCH.parent}",
                          "-DFEATURE_ONLY_TEMP", str(src)],
                         capture_output=True, text=True, timeout=60).stdout
    assert set(re.findall(r"#define FEATURE_(\w+)", out)) == {"ONLY_TEMP", "TEMP"}


def test_only_sensors_leaves_the_thermometer_and_the_light_sensor(host_tree):
    gxx, root, src = host_tree
    out = subprocess.run([gxx, "-E", "-dM", f"-I{root}", f"-I{SKETCH.parent}",
                          "-DFEATURE_ONLY_SENSORS", str(src)],
                         capture_output=True, text=True, timeout=60).stdout
    assert set(re.findall(r"#define FEATURE_(\w+)", out)) == {
        "ONLY_SENSORS", "ONLY_TEMP", "TEMP", "LUX"}


def test_lux_logic_is_the_pro_micro_file():
    """The Arduino IDE cannot include from another sketch's folder, so the
    Nano has a copy. test_lux_logic.cpp covers the original."""
    assert (ARDUINO / "sensor_hub" / "lux_logic.h").read_bytes() == \
        (ARDUINO / "rotary_encoder" / "lux_logic.h").read_bytes()


# ── the light sensor, sketch running on the host with a simulated BH1750 ───

_SIM = r"""
#include <stdio.h>
#include <string.h>
#include <string>
unsigned long g_ms = 0;
double g_lux = 0; bool g_present = true; uint8_t g_addr = 0x23;
unsigned long millis() { return g_ms; }
unsigned long micros() { return g_ms * 1000UL; }
void delay(unsigned long n) { g_ms += n; }
void delayMicroseconds(unsigned int) {}
void pinMode(uint8_t, uint8_t) {}
void digitalWrite(uint8_t, uint8_t) {}
int digitalRead(uint8_t) { return HIGH; }
int analogRead(uint8_t) { return 0; }
void wdt_disable() {} void wdt_enable(int) {} void wdt_reset() {}
SerialSim Serial; TwoWire Wire;
int main() {
  setup();
  auto run = [](unsigned long ms) { unsigned long e = g_ms + ms; while (g_ms < e) loop(); };
  auto mark = [](const char* m) { printf("# %s\n", m); };
  mark("dzien"); g_lux = 500; run(12000);
  mark("noc"); g_lux = 1.0; run(8000);
  mark("slonce"); g_lux = 90000; run(8000);
  mark("odlaczony"); g_present = false; run(12000);
  mark("inny_adres"); g_present = true; g_addr = 0x5C; g_lux = 200; run(14000);
}
"""

_SIM_SERIAL = """
#include <stdio.h>
struct SerialSim {
  void begin(long) {}
  int available() { return 0; }
  int read() { return -1; }
  void print(const __FlashStringHelper* s) { printf("%s", (const char*)s); }
  void println(const __FlashStringHelper* s) { printf("%s\\n", (const char*)s); }
  void println(char c) { printf("%c\\n", c); }
  void println(double v, int d) { printf("%.*f\\n", d, v); }
};
extern SerialSim Serial;
"""

_SIM_WIRE = """
#pragma once
#include <stdint.h>
extern unsigned long g_ms; extern double g_lux; extern bool g_present; extern uint8_t g_addr;
// BH1750: MTreg from the two commands, a result only after a full measurement.
struct TwoWire {
  uint8_t to = 0, cmd = 0, mt = 69, buf[2] = {0, 0}; int pos = 0;
  unsigned long startedAt = 0; uint16_t latched = 0;
  void begin() {}
  void setClock(uint32_t) {}
  void beginTransmission(uint8_t a) { to = a; }
  size_t write(uint8_t b) { cmd = b; return 1; }
  uint8_t endTransmission(bool = true) {
    if (!g_present || to != g_addr) return 2;
    if ((cmd & 0xF8) == 0x40) mt = (uint8_t)((mt & 0x1F) | (cmd << 5));
    else if ((cmd & 0xE0) == 0x60) mt = (uint8_t)((mt & 0xE0) | (cmd & 0x1F));
    else if (cmd == 0x10) startedAt = g_ms;
    return 0;
  }
  uint8_t requestFrom(uint8_t a, uint8_t) {
    if (!g_present || a != g_addr) return 0;
    if (g_ms - startedAt >= 180UL * mt / 69) {
      double raw = g_lux * 1.2 * mt / 69.0;
      latched = raw > 65535 ? 65535 : (uint16_t)raw;
    }
    buf[0] = latched >> 8; buf[1] = latched & 0xFF; pos = 0;
    return 2;
  }
  int read() { return buf[pos++]; }
};
extern TwoWire Wire;
"""


def test_only_sensors_firmware_with_a_simulated_bh1750(tmp_path):
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    stubs = dict(_STUBS)
    head, rest = stubs["Arduino.h"].split("struct SerialStub {", 1)
    stubs["Arduino.h"] = head + _SIM_SERIAL + rest.split("extern SerialStub Serial;", 1)[1]
    stubs["Wire.h"] = _SIM_WIRE
    stubs["DallasTemperature.h"] = stubs["DallasTemperature.h"].replace("return 0;", "return 21.4f;")
    for name, body in stubs.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    src = tmp_path / "sim.cpp"
    src.write_text("#include <Arduino.h>\n" + SKETCH.read_text(encoding="utf-8") + _SIM,
                   encoding="utf-8")
    exe = tmp_path / "sim"
    build = subprocess.run([gxx, "-std=gnu++11", "-DFEATURE_ONLY_SENSORS", f"-I{tmp_path}",
                            f"-I{SKETCH.parent}", "-o", str(exe), str(src)],
                           capture_output=True, text=True, timeout=120)
    assert build.returncode == 0, build.stderr
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60).stdout
    boot, *parts = re.split(r"^# ", out, flags=re.M)
    phase = {p.split("\n", 1)[0]: p.split("\n")[1:] for p in parts}

    def lux(name):
        return [float(ln[4:]) for ln in phase[name] if ln.startswith("LUX:")]

    assert "LUXSENS:BH1750@0x23" in boot
    # Nothing but the two sensors: no doors, ignition or power button.
    assert {ln.split(":")[0] for p in phase.values() for ln in p if ln} == {
        "LUX", "LUXSENS", "TEMP"}
    assert "TEMP:21.4" in phase["dzien"]
    assert 5 <= len(lux("dzien")) <= 24 and lux("dzien")[-1] == pytest.approx(500, rel=0.01)
    # Every range change: only old or new light, never a value in between.
    assert lux("noc")[-1] == pytest.approx(1.0, abs=0.3)
    assert all(v < 2 or v == pytest.approx(500, rel=0.01) for v in lux("noc"))
    assert lux("slonce")[-1] == pytest.approx(90000, rel=0.01)
    assert all(v < 2 or v == pytest.approx(90000, rel=0.01) for v in lux("slonce"))
    assert "LUXSENS:NONE" in phase["odlaczony"] and not lux("odlaczony")
    assert "LUXSENS:BH1750@0x5C" in phase["inny_adres"]
    assert lux("inny_adres")[-1] == pytest.approx(200, rel=0.01)


# ── power_logic.h on the host ──────────────────────────────────────────────


def test_power_logic_host_harness(tmp_path):
    """make -C arduino sensor_hub-test, run from pytest so CI executes it."""
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    exe = tmp_path / "test_power_logic"
    build = subprocess.run(
        [gxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-o", str(exe), str(POWER_TEST)],
        capture_output=True, text=True, timeout=120)
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "sensor_hub power_logic: OK" in run.stdout


def test_power_logic_compiles_as_gnu11(tmp_path):
    """The AVR core builds with -std=gnu++11; the header must not need more."""
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    src = tmp_path / "t.cpp"
    src.write_text('#include "power_logic.h"\nint main() { PwrLogic s; pwrInit(s, true, 0); '
                   'PwrLed d; pwrLedInit(d, 0); if (pwrLedSample(d, true, 0)) '
                   'pwrObserve(s, d.decoded, 0); return pwrStep(s, 0, false); }\n',
                   encoding="utf-8")
    res = subprocess.run(
        [gxx, "-std=gnu++11", "-Wall", "-Wextra", "-Werror", "-fsyntax-only",
         f"-I{POWER_LOGIC.parent}", str(src)],
        capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr


# ── SENSOR_HUB_FEATURES through make (dry run, nothing is compiled) ────────


def _make_dry(*args):
    make = shutil.which("make")
    if not make:
        pytest.skip("make not available")
    return subprocess.run([make, "-n", "-C", str(ARDUINO), "ARDUINO_CLI=arduino-cli", *args],
                          capture_output=True, text=True, timeout=60)


def test_make_sensor_hub_without_features_is_unchanged():
    res = _make_dry("sensor_hub")
    assert res.returncode == 0, res.stderr
    assert "arduino-cli compile --profile default --warnings default" in res.stdout
    assert "--build-property" not in res.stdout


def test_make_sensor_hub_with_features():
    res = _make_dry("sensor_hub", "SENSOR_HUB_FEATURES=BATT_ADC")
    assert res.returncode == 0, res.stderr
    assert '--build-property "compiler.cpp.extra_flags=-DFEATURE_BATT_ADC"' in res.stdout


def test_make_upload_compiles_with_the_same_features():
    res = _make_dry("sensor_hub-upload", "PORT=/dev/ttyUSB0",
                    "SENSOR_HUB_FEATURES=BATT_INA226 AIRBAG")
    assert res.returncode == 0, res.stderr
    out = res.stdout
    compile_at = out.index('"compiler.cpp.extra_flags=-DFEATURE_BATT_INA226 -DFEATURE_AIRBAG"')
    upload_at = out.index("arduino-cli upload --profile default -p /dev/ttyUSB0")
    assert compile_at < upload_at


@pytest.mark.parametrize("bad", ["BAT_ADC", "FEATURE_BATT_ADC", "batt_adc", "DOORS"])
def test_make_rejects_unknown_features(bad):
    # A typo would otherwise build firmware WITHOUT the feature, silently.
    res = _make_dry("sensor_hub", f"SENSOR_HUB_FEATURES={bad}")
    assert res.returncode != 0
    assert "SENSOR_HUB_FEATURES: nieznane" in res.stderr


def test_make_takes_a_private_ir_code_without_editing_the_header():
    """The private IR wake code comes from the make command line, not from
    an edit of the tracked wake_logic.h (which would end up in git)."""
    res = _make_dry("sensor_hub", "SENSOR_HUB_FEATURES=WAKE_IR",
                    "WAKE_IR_ADDRESS=0x1B2C", "WAKE_IR_COMMAND=0x3d")
    assert res.returncode == 0, res.stderr
    assert ('"compiler.cpp.extra_flags=-DFEATURE_WAKE_IR -DWAKE_IR_ADDRESS=0x1B2C '
            '-DWAKE_IR_COMMAND=0x3d"') in res.stdout


@pytest.mark.parametrize("bad", ["WAKE_IR_ADDRESS=1234", "WAKE_IR_ADDRESS=0xZZ",
                                 "WAKE_IR_COMMAND=0x", "WAKE_IR_ADDRESS=0x1;id",
                                 "WAKE_IR_COMMAND=0x1 0x2", "WAKE_IR_ADDRESS=0x1\"x"])
def test_make_rejects_a_malformed_ir_code(bad):
    res = _make_dry("sensor_hub", bad)
    assert res.returncode != 0
    assert "tylko 0x i cyfry szesnastkowe" in res.stderr


def test_ir_code_range_is_checked_by_the_preprocessor():
    h = (ARDUINO / "sensor_hub" / "wake_logic.h").read_text(encoding="utf-8")
    assert "#if (WAKE_IR_ADDRESS) > 0xFFFF || (WAKE_IR_COMMAND) > 0xFF" in h


# ── external wake (plan E, FEATURE_WAKE_*) ─────────────────────────────────


@pytest.fixture(scope="module")
def wake_h() -> str:
    return WAKE_LOGIC.read_text(encoding="utf-8")


class TestWake:
    def test_variants_cover_wake_and_combinations(self):
        mk = MAKEFILE.read_text(encoding="utf-8")
        m = re.search(r"^SENSOR_HUB_VARIANTS \?=((?:.*\\\n)*.*)$", mk, flags=re.M)
        variants = m.group(1).replace("\\\n", " ").split()
        for v in ("WAKE_DOOR", "WAKE_EXT", "WAKE_IR"):
            assert v in variants
        combos = [v.split("+") for v in variants if "+" in v]
        # Wake with each bank sensor (the 12.2 V check only exists with BATT_*).
        assert any({"WAKE_IR", "BATT_ADC"} <= set(c) for c in combos)
        assert any({"WAKE_IR", "BATT_INA226"} <= set(c) for c in combos)
        optional = set(re.findall(r"^// *#define FEATURE_([A-Z0-9_]+)", SKETCH.read_text(encoding="utf-8"),
                                  flags=re.M))
        for v in variants:
            assert set(v.split("+")) <= optional, v

    def test_guards_present(self, ino):
        for pattern in (
                r"#if defined\(SENSOR_HUB_WAKE\) && !defined\(FEATURE_PWRLED\)\n#error",
                r"#if defined\(FEATURE_WAKE_DOOR\) && !defined\(FEATURE_DOORS\)\n#error",
                r"#if defined\(FEATURE_WAKE_IR\) && defined\(FEATURE_PARK\)\n#error",
                r"#if defined\(FEATURE_WAKE_EXT\) && defined\(FEATURE_PARK\)\n#error"):
            assert re.search(pattern, ino), pattern
        assert re.search(r"#if defined\(FEATURE_WAKE_DOOR\) \|\| defined\(FEATURE_WAKE_EXT\) \|\| "
                         r"defined\(FEATURE_WAKE_IR\)\n#define SENSOR_HUB_WAKE 1", ino)

    def test_no_ir_library(self, ino):
        # CI installs no extra Arduino libraries: the NEC decoder is our own.
        code = _code(ino)
        assert "IRremote" not in code and "SoftwareSerial" not in code
        assert re.search(r"ISR\(PCINT1_vect\) \{\n  necEdge\(irDec, \(PINC & _BV\(PINC3\)\) == 0, "
                         r"micros\(\)\);\n\}", code)
        y = (ARDUINO / "sensor_hub" / "sketch.yaml").read_text(encoding="utf-8")
        assert "IRremote" not in y

    def test_state_survives_reset_in_noinit(self, ino, wake_h):
        assert 'WakeLogic     wake __attribute__((section(".noinit")));' in ino
        setup = ino.split("void setup() {", 1)[1].split("\n}\n", 1)[0]
        assert "wakeBase = wakeBoot(wake, m) - m;" in setup
        handler = ino.split("void handleWake(unsigned long now) {", 1)[1].split("\n}\n", 1)[0]
        assert handler.rstrip().endswith("wakeSeal(wake);")      # after every change
        # sum is the LAST member (the checksum covers everything before it).
        struct = wake_h.split("struct WakeLogic {", 1)[1].split("};", 1)[0]
        assert struct.strip().splitlines()[-1].strip() == "uint16_t sum;"

    def test_serial_is_read_only_with_wake(self, ino):
        code = _code(ino)
        block = code.split("#ifdef SENSOR_HUB_WAKE\nuint32_t wakeNow()", 1)[1].split(
            "\n#endif\n\nvoid reportFullState()", 1)[0]
        assert "Serial.read()" in block and "Serial.available()" in block
        outside = code.replace(block, "")
        assert "Serial.read" not in outside and "Serial.available" not in outside

    def test_wake_never_presses_directly(self, wake_h):
        code = _code(wake_h)
        # Every press goes through power_logic.h's intents (stable state,
        # settle, grace, pulse cap) — the wake logic never returns an action.
        assert "PWR_ACT_" not in code and "pwrShort(" not in code
        assert "pwrSetIntent(p, PWR_RUNNING, pnow);" in code
        assert "pwrSetIntent(p, PWR_SLEEP, pnow);" in code

    def test_rules_constants(self, wake_h):
        for line in ("#define WAKE_MAX_PER_HOUR            3",
                     "#define WAKE_MAX_PER_DAY             6",
                     "#define WAKE_BATT_MIN_MV         12200L",
                     "#define WAKE_DOOR_HOLDOFF_MS    120000UL",
                     "#define WAKE_LEASE_DOOR_MS      300000UL",
                     "#define WAKE_LEASE_REMOTE_MS    600000UL",
                     "#define WAKE_HOLD_MAX_MIN           60",
                     "#define WAKE_LINE_MAX 16",
                     "#define WAKE_IR_PAIR_MS           1000UL",
                     "#define WAKE_EXT_DEBOUNCE_MS        50UL"):
            assert line in wake_h, line

    def test_ir_defaults_match_bcm(self, wake_h):
        # The phone builds the NEC frame from power.remote_session.ir_* —
        # the defaults on both sides must be the same code.
        from src.power import remote_session
        addr = int(re.search(r"#define WAKE_IR_ADDRESS\s+0x([0-9A-F]+)U", wake_h).group(1), 16)
        cmd = int(re.search(r"#define WAKE_IR_COMMAND\s+0x([0-9A-F]+)U", wake_h).group(1), 16)
        assert (addr, cmd) == (remote_session.DEFAULT_IR_ADDRESS, remote_session.DEFAULT_IR_COMMAND)

    def test_protocol_documented(self, ino):
        header = ino.split("*/", 1)[0]
        for text in ("WAKE:IR|DOOR|EXT", "WAKE_DENIED:RATE|LOWBATT|HOLDOFF|STATE", "LEASE:600",
                     "WAKESTAT:3,RATE", "HOLD:<min>", "RELEASE"):
            assert text in header, text


@pytest.mark.parametrize("defines", [
    ("-DFEATURE_WAKE_DOOR",), ("-DFEATURE_WAKE_EXT",), ("-DFEATURE_WAKE_IR",),
    ("-DFEATURE_WAKE_DOOR", "-DFEATURE_WAKE_EXT", "-DFEATURE_WAKE_IR", "-DFEATURE_BATT_ADC"),
    ("-DFEATURE_WAKE_IR", "-DFEATURE_WAKE_DOOR", "-DFEATURE_BATT_INA226"),
])
def test_host_syntax_of_wake_variants(host_tree, defines):
    res = _syntax(host_tree, "-Wall", "-Wextra", "-Werror", *defines)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("defines, message", [
    (("-DFEATURE_WAKE_IR", "-DFEATURE_PARK"), "FEATURE_PARK uzywa A3"),
    (("-DFEATURE_WAKE_EXT", "-DFEATURE_PARK"), "FEATURE_PARK uzywa A2"),
])
def test_host_wake_pin_guards_fire(host_tree, defines, message):
    res = _syntax(host_tree, *defines)
    assert res.returncode != 0
    assert message in res.stderr


@pytest.mark.parametrize("switch, defines, message", [
    ("FEATURE_PWRLED", ("-DFEATURE_WAKE_IR",), "FEATURE_WAKE_* wymaga FEATURE_PWRLED"),
    ("FEATURE_PWRLED", ("-DFEATURE_WAKE_DOOR",), "FEATURE_WAKE_* wymaga FEATURE_PWRLED"),
    ("FEATURE_DOORS", ("-DFEATURE_WAKE_DOOR",), "FEATURE_WAKE_DOOR wymaga FEATURE_DOORS"),
])
def test_host_wake_needs_guards_fire(host_tree, tmp_path, switch, defines, message):
    """The default-on switches can only be turned off by editing the sketch:
    compile a copy with that #define commented out."""
    gxx, root, src = host_tree
    text = src.read_text(encoding="utf-8")
    edited, n = re.subn(rf"^#define {switch}\b", f"// #define {switch}", text, flags=re.M)
    assert n == 1
    copy = tmp_path / "sensor_hub.cpp"
    copy.write_text(edited, encoding="utf-8")
    res = subprocess.run(
        [gxx, "-std=gnu++11", "-fsyntax-only", f"-I{root}", f"-I{SKETCH.parent}", *defines,
         str(copy)], capture_output=True, text=True, timeout=60)
    assert res.returncode != 0
    assert message in res.stderr


def test_wake_logic_host_harness(tmp_path):
    """The wake rules, lease, limits, NEC decoder and line reader on the PC
    (make -C arduino sensor_hub-test runs it too)."""
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    exe = tmp_path / "test_wake_logic"
    build = subprocess.run(
        [gxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-o", str(exe), str(WAKE_TEST)],
        capture_output=True, text=True, timeout=120)
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    assert "sensor_hub wake_logic: OK" in run.stdout


def test_wake_logic_compiles_as_gnu11(tmp_path):
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    src = tmp_path / "t.cpp"
    src.write_text('#include "wake_logic.h"\nint main() { PwrLogic p; pwrInit(p, true, 0); '
                   'WakeLogic w; uint32_t t = wakeBoot(w, 0); WakeIn in = WakeIn(); WakeOut o; '
                   'wakeStep(w, p, t, 0, in, o); wakeSeal(w); NecDecoder d; necInit(d); '
                   'necEdge(d, true, 0); WakeLine r = WakeLine(); uint8_t m = 0; '
                   'if (wakeLineFeed(r, 0x0a)) wakeParseCmd(r.buf, m); return o.wake; }\n',
                   encoding="utf-8")
    res = subprocess.run(
        [gxx, "-std=gnu++11", "-Wall", "-Wextra", "-Werror", "-fsyntax-only",
         f"-I{WAKE_LOGIC.parent}", str(src)],
        capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr


def test_make_accepts_wake_features():
    res = _make_dry("sensor_hub", "SENSOR_HUB_FEATURES=BATT_INA226 WAKE_IR WAKE_DOOR")
    assert res.returncode == 0, res.stderr
    assert ('"compiler.cpp.extra_flags=-DFEATURE_BATT_INA226 -DFEATURE_WAKE_IR '
            '-DFEATURE_WAKE_DOOR"') in res.stdout
