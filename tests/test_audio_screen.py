"""Audio screen with the JVC-style settings (screens/audio.js): the backend
parts it relies on, i18n completeness and the documentation.

The screen itself runs under node (tests/js/audio_screen_smoke.js, pure
render / update) and headless Chromium (tests/js/audio_layout_browser_smoke.js,
1540x720 at ui_scale 1.0 and 1.4, every tab) — both started from
tests/test_frontend_gestures.py. Here:

* every i18n key the screen uses (literal ``_t("key"`` calls and the key
  families built from a value: preset_*, level_*, space_*, dta_position_*,
  dta_speaker_*, source_*, audio_tab_*) exists, non-empty, in Polish AND
  English — the PL/EN tables also have exactly the same keys;
* the payload's ``audio_source`` (the source the per-source volume adjust
  applies to, highlighted on the "Głośność" tab) is whitelisted;
* the client whitelists in audio.js (AudioSettings.DSP) match src/audio/dsp.py;
* every knob target the screen draws is in knob_focus.TARGETS (and the
  startup volume / cap are targets now);
* WDROZENIE § 14.2 says where each setting lives.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.audio import dsp
from src.core.event_bus import EventBus
from src.dashboard.i18n import STRINGS
from src.input.knob_focus import TARGETS

REPO = Path(__file__).resolve().parent.parent
AUDIO_JS = REPO / "src" / "dashboard" / "web" / "js" / "screens" / "audio.js"


def _js() -> str:
    return AUDIO_JS.read_text(encoding="utf-8")


# ── i18n ────────────────────────────────────────────────────────────────────

def _literal_keys(js: str) -> set[str]:
    # A literal prefix ("preset_" + name) is a family, checked below.
    keys = {k for k in re.findall(r'\b_t\(\s*"([a-z0-9_.]+)"', js) if not k.endswith("_")}
    # TAB_META: name -> [i18n key, fallback, icon]; FX_ROWS: [key, label
    # key, fallback, hint key, fallback].
    keys |= set(re.findall(r'\[\s*"(audio_tab_[a-z]+)",', js))
    for row in re.findall(r'\[\s*"[a-z_]+",\s*"([a-z_]+)",\s*"[^"]+",\s*"([a-z_]+_hint)",', js):
        keys |= set(row)
    return keys


def _family_keys() -> set[str]:
    """Keys the screen builds from a whitelisted value (`_t(\\`x_${v}\\``)."""
    from src.audio.pipewire_ctrl import EQ_PRESETS
    keys = {f"preset_{p}" for p in EQ_PRESETS}
    keys |= {f"level_{v}" for v in dsp.SOUND_LIFT_LEVELS}
    keys |= {f"space_{v}" for v in dsp.SPACE_LEVELS if v != "off"}
    keys |= {f"dta_position_{v}" for v in dsp.DTA_POSITIONS}
    keys |= {f"dta_speaker_{sp}" for sp in dsp.SPEAKERS}
    keys |= {f"source_{s}" for s in dsp.VOLUME_ADJUST_SOURCES}
    keys |= {f"dta_car_{c}" for c in dsp.DTA_CAR_PRESETS}
    return keys


def test_families_are_really_built_from_values():
    js = _js()
    for prefix in ("preset_", "level_", "space_", "dta_position_", "dta_speaker_", "source_"):
        assert re.search(r'_t\(\s*(`|")' + prefix, js), prefix


def test_every_audio_screen_key_in_both_languages():
    keys = _literal_keys(_js()) | _family_keys()
    assert len(keys) > 100, len(keys)          # the regexes still find the calls
    missing = [(lang, k) for lang in ("pl", "en") for k in sorted(keys)
               if not (isinstance(STRINGS[lang].get(k), str) and STRINGS[lang][k].strip())]
    assert not missing, missing


def test_pl_and_en_have_the_same_keys():
    assert set(STRINGS["pl"]) == set(STRINGS["en"]), \
        sorted(set(STRINGS["pl"]) ^ set(STRINGS["en"]))


def test_polish_labels_of_the_tabs_and_positions():
    pl = STRINGS["pl"]
    assert [pl[f"audio_tab_{t}"] for t in ("eq", "fx", "stage", "xover", "volume")] == \
        ["Korektor", "Efekty", "Scena", "Zwrotnica", "Głośność"]
    assert [pl[f"dta_position_{p}"] for p in dsp.DTA_POSITIONS] == \
        ["Wył.", "Kierowca", "Pasażer", "Cały przód"]
    assert pl["dta_reset_156"] == "Przywróć preset 156"
    assert pl["decimal_sep"] == "," and STRINGS["en"]["decimal_sep"] == "."


def test_effect_hints_are_one_line():
    # Shown on one line (ellipsis) on a ~600 px card at 12 px.
    for lang in ("pl", "en"):
        for key in ("loudness_hint", "bass_boost_hint", "vol_link_hint", "sound_response_hint",
                    "sound_lift_hint", "space_enhance_hint"):
            assert len(STRINGS[lang][key]) <= 90, (lang, key)


# ── client whitelists = src/audio/dsp.py ────────────────────────────────────

def _js_list(js: str, name: str) -> list:
    m = re.search(rf"\b{name}: (\[[^\]]*\])", js)
    assert m, name
    return json.loads(m.group(1))


def test_client_whitelists_match_dsp():
    js = _js()
    assert _js_list(js, "loudness") == list(range(dsp.LOUDNESS_MAX + 1))
    assert _js_list(js, "bass_boost") == list(range(dsp.BASS_BOOST_MAX + 1))
    assert _js_list(js, "sound_response") == list(range(dsp.SOUND_RESPONSE_MAX + 1))
    assert _js_list(js, "vol_link") == [False, True]
    assert _js_list(js, "sound_lift") == list(dsp.SOUND_LIFT_LEVELS)
    assert _js_list(js, "space_enhance") == list(dsp.SPACE_LEVELS)
    assert _js_list(js, "hpf_hz") == list(dsp.HPF_CHOICES)
    assert _js_list(js, "hpf_slope") == list(dsp.HPF_SLOPES)
    assert _js_list(js, "dta_position") == list(dsp.DTA_POSITIONS)
    assert _js_list(js, "tables") == list(dsp.DTA_TABLE_POSITIONS)
    assert _js_list(js, "speakers") == list(dsp.SPEAKERS)
    assert _js_list(js, "sources") == list(dsp.VOLUME_ADJUST_SOURCES)
    assert _js_list(js, "dist") == [dsp.DTA_DIST_MIN_CM, dsp.DTA_DIST_MAX_CM]
    assert _js_list(js, "gain") == [dsp.DTA_GAIN_MIN_DB, dsp.DTA_GAIN_MAX_DB]
    assert _js_list(js, "adjust") == [dsp.VOLUME_ADJUST_MIN_DB, dsp.VOLUME_ADJUST_MAX_DB]
    assert re.search(r"SPEED_OF_SOUND: (\d+)", js).group(1) == str(int(dsp.SPEED_OF_SOUND_M_S))
    assert float(re.search(r"DTA_MAX_DELAY_MS: (\d+)", js).group(1)) == \
        pytest.approx(dsp.DTA_DELAY_NODE_MAX_S * 1000)
    # setMid uses the EASY EQ range.
    assert f'_setNum("mid", val, {dsp.MID_MIN}, {dsp.MID_MAX})' in js
    # The "effects now" frequencies are the effect filters' own.
    fx = re.search(r"FX_FREQS: \{ low: (\d+), mid: (\d+), high: (\d+) \}", js)
    assert fx, "FX_FREQS"
    assert [float(x) for x in fx.groups()] == \
        [dsp.FX_LOW_FREQ_HZ, dsp.FX_MID_FREQ_HZ, dsp.FX_HIGH_FREQ_HZ]
    # The middle is shown in dB: one JVC step is MID_STEP_DB = 1 dB.
    assert dsp.MID_STEP_DB == 1.0


def test_preset_fallback_is_the_backend_list():
    """The chips drawn when the API sends no list = what the API would
    send: the JVC set in its order + custom, no legacy names."""
    from src.audio.pipewire_ctrl import EQ_PRESETS
    expected = [p for p in EQ_PRESETS if p not in dsp.LEGACY_PRESETS]
    assert _js_list(_js(), "PRESET_FALLBACK") == expected
    assert expected[-1] == "custom" and "drive_1" in expected


def test_discrete_keys_are_dsp_keys():
    from src.audio.audio_state import DSP_KEYS
    js = _js()
    block = re.search(r"DISCRETE: \{(.*?)\}", js, re.S).group(1)
    keys = re.findall(r"([a-z_]+): \"[a-z_]+\"", block)
    assert keys and set(keys) <= set(DSP_KEYS), keys
    # Continuous ones are knob rows, never segmented buttons.
    assert not {"dta_distances", "dta_gains", "volume_adjust"} & set(keys)


# ── knob targets ────────────────────────────────────────────────────────────

def test_startup_sliders_are_knob_targets():
    assert "startup_volume" in TARGETS and "startup_volume_max" in TARGETS
    # Discrete selectors never are.
    for key in ("loudness", "dta_position", "hpf_front_hz", "volume_step", "volume"):
        assert key not in TARGETS


def test_screen_targets_are_whitelisted():
    js = _js()
    literal = set(re.findall(r'_(?:hRow|cRow)\("([a-z_]+)"', js))
    literal |= set(re.findall(r"defs\.([a-z_]+) = ", js))
    assert {"bass", "mid", "treble", "fader", "balance", "rear_width", "rear_delay",
            "startup_volume", "startup_volume_max"} <= literal
    assert literal <= set(TARGETS), literal - set(TARGETS)
    for pattern in (r"`dta_dist_\$\{sp\}`", r"`dta_gain_\$\{sp\}`", r"`vol_adj_\$\{src\}`",
                    r"`eq\$\{i\}`"):
        assert re.search(pattern, js), pattern


# ── payload: the playing source ─────────────────────────────────────────────

class _FakePw:
    def __init__(self, src, call=False):
        self.active_source = src
        self.call_active = call


@pytest.mark.parametrize("src,expected", [
    ("bluetooth", "bluetooth"), ("android_auto", "android_auto"), ("fm_radio", "fm_radio"),
    (None, None), ("<img>", None), ("", None), (3, None), (["bluetooth"], None),
])
def test_payload_audio_source(src, expected):
    from src.dashboard.web_viewer import WebViewer
    bus = EventBus()
    bus.publish("audio._internals", {"pipewire": _FakePw(src)})
    v = WebViewer(event_bus=bus)
    assert v._get_dashboard_data()["audio_source"] == expected


def test_payload_audio_source_none_during_a_call():
    """Call audio gets no source adjust: no row is marked as playing."""
    from src.dashboard.web_viewer import WebViewer
    bus = EventBus()
    pw = _FakePw("bluetooth", call=True)
    bus.publish("audio._internals", {"pipewire": pw})
    v = WebViewer(event_bus=bus)
    assert v._get_dashboard_data()["audio_source"] is None
    pw.call_active = False
    assert v._get_dashboard_data()["audio_source"] == "bluetooth"


def test_payload_audio_source_without_controller():
    from src.dashboard.web_viewer import WebViewer
    assert WebViewer(event_bus=EventBus())._get_dashboard_data()["audio_source"] is None

    class Broken:
        @property
        def active_source(self):
            raise RuntimeError("boom")

    bus = EventBus()
    bus.publish("audio._internals", {"pipewire": Broken()})
    assert WebViewer(event_bus=bus)._get_dashboard_data()["audio_source"] is None


def test_payload_audio_source_from_the_controller():
    """The real resolution order (AA over Bluetooth) reaches the payload."""
    from src.audio.pipewire_ctrl import PipeWireController
    from src.dashboard.web_viewer import WebViewer
    pw = PipeWireController.__new__(PipeWireController)
    pw._aa_connected, pw._bt_playing, pw._selected_source = True, True, None
    pw._call_busy = False
    pw._own_playing = set()
    pw._own_sounding = set()
    bus = EventBus()
    bus.publish("audio._internals", {"pipewire": pw})
    v = WebViewer(event_bus=bus)
    assert v._get_dashboard_data()["audio_source"] == "android_auto"
    pw._aa_connected = False
    assert v._get_dashboard_data()["audio_source"] == "bluetooth"
    pw._bt_playing = False
    assert v._get_dashboard_data()["audio_source"] is None
    pw._bt_playing, pw._call_busy = True, True
    assert pw.call_active is True
    assert v._get_dashboard_data()["audio_source"] is None


# ── docs ────────────────────────────────────────────────────────────────────

def test_docs_ui_section():
    doc = (REPO / "docs" / "WDROZENIE_M910Q.md").read_text(encoding="utf-8")
    sec = doc[doc.index("### 14.2"):doc.index("### 14.3")]
    for word in ("Korektor", "Efekty", "Scena", "Zwrotnica", "Głośność",
                 "Przywróć preset 156", "Preamp (auto)"):
        assert word in sec, word
    # Every config key of the JVC set is placed on a tab.
    for key in ("loudness", "bass_boost", "vol_link", "sound_response", "sound_lift",
                "space_enhance", "hpf_front_hz", "hpf_rear_slope", "dta_position",
                "dta_distances", "dta_gains", "volume_adjust", "mid", "startup_volume",
                "volume_step", "rear_mode"):
        assert f"`{key}`" in sec, key
