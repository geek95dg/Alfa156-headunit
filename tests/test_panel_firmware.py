"""Pro Micro v8.6+: knob panel on A6, long PLAY → sleep, stalk → next screen.

* arduino/rotary_encoder/press_logic.h — host harness (g++), the same one
  ``make -C arduino rotary_encoder-test`` runs (the v8.7 headers have their
  own harnesses, tests/test_promicro_firmware.py);
* the sketch — static checks (pins, keys, EEPROM layout) and a host
  ``g++ -fsyntax-only`` pass with tiny stand-ins for Arduino/HID-Project;
* BCM side — F13/F14 mapping, the sleep request (guards, debounce, argv,
  never inline) and the edge-triggered ``screen_next`` payload.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from src.core.event_bus import EventBus
from src.input import action_dispatch as ad
from src.input import input_bridge as ib

REPO = Path(__file__).resolve().parent.parent
SKETCH_DIR = REPO / "arduino" / "rotary_encoder"
SKETCH = SKETCH_DIR / "rotary_encoder.ino"
PRESS_TEST = SKETCH_DIR / "test" / "test_press_logic.cpp"


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


@pytest.fixture(scope="module")
def ino() -> str:
    return SKETCH.read_text(encoding="utf-8")


# ── firmware ───────────────────────────────────────────────────────────────

def test_press_logic_host_harness(tmp_path):
    gxx = shutil.which("g++")
    if not gxx:
        pytest.skip("g++ not available")
    exe = tmp_path / "t"
    build = subprocess.run([gxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-o", str(exe),
                            str(PRESS_TEST)], capture_output=True, text=True, timeout=120)
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "press_logic: OK" in run.stdout


def test_makefile_runs_the_harness():
    mk = (REPO / "arduino" / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^test: .*\brotary_encoder-test\b", mk, flags=re.M)
    assert re.search(r"^ROTARY_HOST_TESTS := .*\bpress_logic\b", mk, flags=re.M)
    assert "rotary_encoder/test/test_$$t.cpp" in mk


class TestSketch:
    def test_panel_and_stalk_on_by_default(self, ino):
        code = _code(ino)
        assert re.search(r"^#define FEATURE_PANEL\b", code, flags=re.M)
        assert re.search(r"^#define FEATURE_STALK\b", code, flags=re.M)
        assert re.search(r"^#define FEATURE_SWC\b", code, flags=re.M)
        assert not re.search(r"^#define STALK_F9\b", code, flags=re.M)

    def test_panel_reads_a6_with_its_own_eeprom_block(self, ino):
        code = _code(ino)
        assert "#define SWC_PIN2  A6" in code
        assert re.search(r"panelPod = \{SWC_PIN2, PANEL_BUTTON_COUNT", code)
        # pod 1 keeps its v8.5.4 layout (1..20), the panel lives at 32..50
        assert "#define EEPROM_SWC_ADDR 1 " in code
        assert "#define EEPROM_PANEL_MAGIC_ADDR 32" in code
        assert "#define EEPROM_PANEL_ADDR 33" in code
        n = int(re.search(r"#define PANEL_BUTTON_COUNT (\d+)", code).group(1))
        assert 33 + 2 * n <= 64

    def test_panel_buttons_and_actions_match(self, ino):
        code = _code(ino)
        names = re.search(r"PANEL_NAMES\[PANEL_BUTTON_COUNT\] = \{(.*?)\};", code, re.S).group(1)
        acts = re.search(r"PANEL_ACTIONS\[PANEL_BUTTON_COUNT\] = \{(.*?)\};", code, re.S).group(1)
        names = re.findall(r'"([^"]+)"', names)
        acts = re.findall(r"ACT_\w+", acts)
        assert names == ["VOL+", "VOL-", "PLAY", "NEXT", "PREV", "HOME", "PICKUP", "HANGUP",
                         "VOICE"]
        assert [a.replace("ACT_", "") for a in acts] == [
            "VOLUP", "VOLDN", "PLAY", "NEXT", "PREV", "HOME", "PICKUP", "HANGUP", "VOICE"]

    def test_panel_thresholds_come_from_measured_ohms(self, ino):
        code = _code(ino)
        table = re.search(r"PANEL_R_OHM\[PANEL_BUTTON_COUNT\] = \{(.*?)\};", code, re.S).group(1)
        ohms = [int(v) for v in re.findall(r"^\s*(\d+),", table, re.M)]
        assert ohms == [740, 190, 1870, 1240, 480, 4130, 340, 14670, 1]   # the owner's
        # every pair at least ADC_TOLERANCE apart, HANGUP clear of idle
        adc = sorted((1023 * r + (r + 1000) // 2) // (r + 1000) for r in ohms)
        assert min(b - a for a, b in zip(adc, adc[1:])) >= 40 and adc[-1] <= 960
        assert "#define PANEL_PULLUP_OHM 1000UL" in code
        # not measured (0 Ω) → LADDER_ADC_UNSET → never matches (ladder_logic.h)
        lad = (SKETCH_DIR / "ladder_logic.h").read_text(encoding="utf-8")
        assert "if (r == 0 ||" in lad and "return LADDER_ADC_UNSET;" in lad
        assert "if (values[i] == LADDER_ADC_UNSET) continue;" in lad
        assert "ladderFromOhms(p.ohms, p.values, p.count, p.pullup);" in code
        # setup: table first, then EEPROM (CAL2) may override
        setup = code.split("void setup() {", 1)[1]
        assert setup.index("podFromOhms(panelPod);") < setup.index("loadPod(panelPod);")

    @pytest.mark.parametrize("ohm, adc", [(1, 1), (470, 327), (1000, 512), (14660, 958)])
    def test_ohm_to_adc_formula(self, ohm, adc):
        # the integer expression from panelFromOhms(), rounded
        assert (1023 * ohm + (ohm + 1000) // 2) // (ohm + 1000) == adc

    def test_stalk_short_is_f15_and_held_is_f14(self, ino):
        code = _code(ino)
        assert "#define STALK_LONG_MS 700" in code
        stalk = code[code.index("digitalRead(STALK_BTN_PIN)"):]
        assert re.search(r"ev == PRESS_SHORT\)\s*\{\s*tapKey\(KEY_F15\)", stalk)
        assert re.search(r"ev == PRESS_LONG\)\s*\{\s*tapKey\(KEY_F14\)", stalk)

    def test_long_play_sends_f13(self, ino):
        code = _code(ino)
        assert "#define PLAY_LONG_MS 2000" in code
        assert re.search(r"ev == PRESS_LONG\)\s*\{.*?tapKey\(KEY_F13\)", code, re.S)
        # F10 (old power toggle) is not sent by anything any more
        assert "KEY_F10" not in code

    def test_serial_commands(self, ino):
        parser = (SKETCH_DIR / "cmd_parse.h").read_text(encoding="utf-8")
        code = _code(ino)
        for cmd, typ in (("CAL", "CMD_CAL"), ("CAL2", "CMD_CAL2"), ("ADC2", "CMD_ADC2"),
                         ("RESET2", "CMD_RESET2"), ("VAL2", "CMD_VAL2")):
            assert f'{{"{cmd}", {typ}}}' in parser
            assert f"case {typ}:" in code


# The host g++ -fsyntax-only pass of the whole sketch (all FEATURE_* sets,
# with stand-ins for Arduino/HID-Project/Wire) is in
# tests/test_promicro_firmware.py.


# ── BCM side ───────────────────────────────────────────────────────────────

def test_f13_f14_mapping():
    assert ad.KEYCODE_MAP[183] == "input.system_sleep"
    assert ad.KEYCODE_MAP[184] == "input.screen_next"
    assert ad.KEYBOARD_MAP["f13"] == 183 and ad.KEYBOARD_MAP["f14"] == 184


@pytest.mark.parametrize("views, topic", [
    (None, "input.screen_next"),        # no cluster display at all
    (0, "input.screen_next"),           # unplugged
    (1, "input.screen_next"),           # nothing to switch to
    (6, "input.esp_view_next"),
])
def test_short_stalk_press_goes_where_there_are_views(views, topic):
    bus = EventBus()
    seen = []
    for name in ("input.screen_next", "input.esp_view_next"):
        bus.subscribe(name, lambda t, v, ts: seen.append(t))
    dispatcher = ad.ActionDispatcher(bus)
    if views is not None:
        bus.publish(ad.TOPIC_ESP_VIEWS, views)
    assert dispatcher.dispatch_keycode(185, "evdev")
    dispatcher.dispatch_keyname("f15", "browser")       # the kiosk's echo
    assert seen == [topic]


def test_held_stalk_always_changes_the_main_screen():
    bus = EventBus()
    seen = []
    bus.subscribe("input.screen_next", lambda t, v, ts: seen.append(t))
    dispatcher = ad.ActionDispatcher(bus)
    bus.publish(ad.TOPIC_ESP_VIEWS, 6)
    assert dispatcher.dispatch_keycode(184, "evdev")
    assert seen == ["input.screen_next"]


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Runner:
    def __init__(self, rc=0):
        self.calls = []
        self.rc = rc

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return type("R", (), {"returncode": self.rc, "stderr": ""})()


@pytest.fixture
def bridge(monkeypatch):
    bus = EventBus()
    runner = Runner()
    clock = FakeClock()
    br = ib.InputBridge(bus, None, runner=runner, clock=clock)
    monkeypatch.setattr(ib.os.path, "isfile", lambda p: p == ib.SLEEP_SCRIPT)
    monkeypatch.setattr(ib.shutil, "which", lambda n: "/usr/bin/" + n)

    class Sync:   # run the worker inline
        def __init__(self, target, name=None, daemon=None):
            self._t = target

        def start(self):
            self._t()
    monkeypatch.setattr(ib.threading, "Thread", Sync)
    return bus, br, runner, clock


def test_long_play_runs_the_power_script_outside_the_service(bridge):
    bus, br, runner, clock = bridge
    bus.publish("input.system_sleep", True)
    assert runner.calls == [["systemd-run", "--no-block", "--collect", "--quiet",
                             "--unit", "bcm-sleep-request", ib.SLEEP_SCRIPT]]


def test_debounced(bridge):
    bus, br, runner, clock = bridge
    bus.publish("input.system_sleep", True)
    bus.publish("input.system_sleep", True)          # browser + evdev
    clock.t += 10
    bus.publish("input.system_sleep", True)
    assert len(runner.calls) == 1
    clock.t += ib.SLEEP_DEBOUNCE_S
    bus.publish("input.system_sleep", True)
    assert len(runner.calls) == 2


@pytest.mark.parametrize("topic, value", [
    ("bt.call_state", "active"),
    ("bt.call_state", "incoming"),
    ("crash.sms_state", {"state": "pending"}),
    ("crash.call112_state", {"state": "active", "started_ts": 5.0}),
])
def test_never_during_a_call_or_crash_window(bridge, topic, value):
    bus, br, runner, clock = bridge
    bus.publish(topic, value)
    bus.publish("input.system_sleep", True)
    assert runner.calls == []


def test_idle_call_state_allows(bridge):
    bus, br, runner, clock = bridge
    bus.publish("bt.call_state", "idle")
    bus.publish("input.system_sleep", True)
    assert len(runner.calls) == 1


def test_missing_script_does_nothing(bridge, monkeypatch):
    bus, br, runner, clock = bridge
    monkeypatch.setattr(ib.os.path, "isfile", lambda p: False)
    bus.publish("input.system_sleep", True)
    assert runner.calls == []


def test_false_is_ignored(bridge):
    bus, br, runner, clock = bridge
    bus.publish("input.system_sleep", False)
    assert runner.calls == []


def test_screen_next_is_edge_triggered_in_the_payload():
    src = (REPO / "src" / "dashboard" / "web_viewer.py").read_text(encoding="utf-8")
    assert '"screen_next": _val("input.screen_next", False)' in src
    assert '"input.screen_next")' in src
    js = (REPO / "src" / "dashboard" / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert re.search(r'subscribe\("screen_next".*?navCycleNext\(\)', js, re.S)
