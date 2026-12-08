"""Main screen 1520x720 and a bigger touch UI.

* src/dashboard/ui_scale.py — ``display.dashboard.ui_scale`` validation and
  its injection into index.html (first paint);
* /api/config — the "Skala interfejsu" field (whitelist, range, persisted
  to config/local.yaml), GET with ``ui_scale`` + ``aa_view``;
* GET / — ``<html data-ui-scale>`` from the config, never anything else;
* the #bcm-adaptive-rem root-font function (tests/js/root_font_eval.js,
  plain node);
* openauto: aa_geometry (stretch / crop, automatic margins, DPI) and the
  [Video] values written to openauto.ini;
* android_auto.js crop + touch mapping (tests/js/aa_crop_smoke.js, node);
* themes.css / settings.js / main.js static checks for the scaled sizes,
  the minimum touch target and the wide A1 layout.

The xinitrc geometry checks live in tests/test_scripts.py.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.dashboard import ui_scale as us
from src.dashboard.web_viewer import WebViewer, _validate_config_update
from src.multimedia import openauto as oa

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "src" / "dashboard" / "web"
JS = ROOT / "tests" / "js"


def _node():
    found = shutil.which("node")
    if found:
        return found
    for candidate in ("/opt/node22/bin/node", "/usr/local/bin/node"):
        if os.access(candidate, os.X_OK):
            return candidate
    return None


NODE = _node()
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")


class _Cfg(dict):
    """Minimal config: get() with defaults."""

    def get(self, key, default=None):
        return super().get(key, default)


# ── ui_scale module ──────────────────────────────────────────────────────


class TestUiScaleValue:
    @pytest.mark.parametrize("value, expected", [
        (1, 1.0), (1.0, 1.0), (0.8, 0.8), (1.5, 1.5), (1.1, 1.1), (1.254, 1.25),
        (0.79, None), (1.51, None), (True, None), (False, None), ("1.1", None),
        (None, None), (float("nan"), None), (float("inf"), None), ([1.1], None),
        (10 ** 400, None),
    ])
    def test_parse(self, value, expected):
        assert us.parse_ui_scale(value) == expected

    def test_presets_are_inside_the_range(self):
        assert us.UI_SCALE_PRESETS == (0.9, 1.0, 1.1, 1.25, 1.4)
        assert all(us.parse_ui_scale(v) == v for v in us.UI_SCALE_PRESETS)

    @pytest.mark.parametrize("cfg, expected", [
        (None, 1.0), (_Cfg(), 1.0),
        (_Cfg({"display.dashboard.ui_scale": 1.25}), 1.25),
        (_Cfg({"display.dashboard.ui_scale": 7}), 1.0),        # hand-edited junk
        (_Cfg({"display.dashboard.ui_scale": "big"}), 1.0),
    ])
    def test_from_config(self, cfg, expected):
        assert us.ui_scale_from_config(cfg) == expected

    def test_from_config_never_raises(self):
        class Broken:
            def get(self, *_a, **_k):
                raise RuntimeError("boom")
        assert us.ui_scale_from_config(Broken()) == 1.0

    def test_inject(self):
        html = '<!DOCTYPE html>\n<html lang="en">\n<head></head><body><html></body>'
        out = us.inject_into_html(html, 1.1)
        assert '<html lang="en" data-ui-scale="1.1">' in out
        assert out.count("data-ui-scale") == 1                  # first tag only
        again = us.inject_into_html(out, 1.4)
        assert '<html lang="en" data-ui-scale="1.4">' in again
        assert again.count("data-ui-scale") == 1                # replaced, not added

    @pytest.mark.parametrize("bad", ['1"><script>alert(1)</script>', 99, None, float("nan")])
    def test_inject_writes_only_a_valid_number(self, bad):
        out = us.inject_into_html('<html lang="en">', bad)
        assert out == '<html lang="en" data-ui-scale="1">'

    def test_index_html_has_the_tag(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        assert 'data-ui-scale="1.1"' in us.inject_into_html(html, 1.1)


# ── /api/config + GET / ─────────────────────────────────────────────────


def _web(tmp_path, base="bcm_config_test.yaml", local=None):
    from src.core.config import BCMConfig
    local_path = tmp_path / "local.yaml"
    if local is not None:
        local_path.write_text(local, encoding="utf-8")
    cfg = BCMConfig(config_path=str(ROOT / "config" / base), platform_override="x86",
                    local_path=local_path, env={})
    bus = EventBus()
    events = []
    bus.subscribe("config.changed", lambda _t, v, _ts: events.append(v))
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    return SimpleNamespace(cfg=cfg, local=local_path, events=events,
                           client=viewer._build_app().test_client())


class TestConfigApi:
    @pytest.mark.parametrize("value, stored", [(1.1, 1.1), (1, 1.0), (0.8, 0.8), (1.5, 1.5),
                                               (1.333, 1.33)])
    def test_valid_values(self, value, stored):
        updates, error = _validate_config_update({"ui_scale": value})
        assert error is None
        assert updates == [("ui_scale", "display.dashboard.ui_scale", stored)]

    @pytest.mark.parametrize("value", [0.5, 1.6, "1.1", True, None, [], {"x": 1}, float("inf")])
    def test_invalid_values_apply_nothing(self, value):
        updates, error = _validate_config_update({"ui_scale": value, "theme": "modern"})
        assert updates == []
        assert error[0] == "ui_scale"

    def test_post_applies_saves_and_notifies(self, tmp_path):
        web = _web(tmp_path)
        res = web.client.post("/api/config", json={"ui_scale": 1.25, "bogus": 1})
        assert res.status_code == 200 and res.get_json() == {"ok": True, "persisted": True}
        assert web.cfg.get("display.dashboard.ui_scale") == 1.25
        assert "ui_scale: 1.25" in web.local.read_text(encoding="utf-8")
        assert web.events[-1] == {"ui_scale": 1.25}

    def test_post_out_of_range_is_400(self, tmp_path):
        web = _web(tmp_path)
        res = web.client.post("/api/config", json={"ui_scale": 3})
        assert res.status_code == 400 and res.get_json()["key"] == "ui_scale"
        assert web.cfg.get("display.dashboard.ui_scale") is None
        assert not web.local.exists()

    def test_get_reports_scale_and_aa_view(self, tmp_path):
        web = _web(tmp_path)
        body = web.client.get("/api/config").get_json()
        assert body["ui_scale"] == 1.0                           # bench: unset
        assert body["aa_view"] == {"fit": "stretch", "crop": [0.0, 0.0, 1.0, 1.0]}

    def test_get_car_config(self, tmp_path):
        web = _web(tmp_path, base="bcm_config.yaml")
        body = web.client.get("/api/config").get_json()
        assert body["ui_scale"] == 1.1
        assert body["aa_view"]["fit"] == "crop"
        left, top, width, height = body["aa_view"]["crop"]
        assert left == 0.0 and width == 1.0
        assert top == pytest.approx(57 / 720, abs=1e-6)
        assert height == pytest.approx(606 / 720, abs=1e-6)

    def test_index_carries_the_scale(self, tmp_path):
        web = _web(tmp_path, local="display:\n  dashboard:\n    ui_scale: 1.4\n")
        res = web.client.get("/")
        assert res.status_code == 200 and res.mimetype == "text/html"
        assert res.headers["Cache-Control"] == "no-cache"
        page = res.get_data(as_text=True)
        assert '<html lang="en" data-ui-scale="1.4">' in page
        assert 'id="bcm-adaptive-rem"' in page

    def test_index_with_a_bad_overlay_value_falls_back(self, tmp_path):
        web = _web(tmp_path, local='display:\n  dashboard:\n    ui_scale: "<b>"\n')
        page = web.client.get("/").get_data(as_text=True)
        assert '<html lang="en" data-ui-scale="1">' in page
        assert "<b>" not in page.split("<head>", 1)[0]


# ── root font (index.html) ───────────────────────────────────────────────


def _root_font(payload):
    res = subprocess.run([NODE, str(JS / "root_font_eval.js")], input=json.dumps(payload),
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@needs_node
class TestRootFont:
    def test_compute(self):
        cases = [[1024, 600, 1], [1520, 720, 1], [1520, 720, 1.1], [1520, 720, 1.4],
                 [1280, 800, 1], [800, 480, 1], [3840, 2160, 1.5], [1520, 720, "abc"],
                 [1520, 720, 2], [0, 0, 1], [1024, 600, 0.9]]
        out = _root_font({"cases": cases})["cases"]
        px = [c["px"] for c in out]
        # 7" panel unchanged at 17 px; 1520x720 limited by its height.
        assert px == [17, 20.4, 22.44, 28.56, 21.25, 14, 34, 20.4, 20.4, 17, 15.3]
        for c in out:
            assert c["k"] == pytest.approx(c["px"] / 17, abs=1e-4)

    def test_first_paint_uses_the_server_attribute_and_set_scale_is_live(self):
        out = _root_font({"boot": {"w": 1520, "h": 720, "attr": "1.1"},
                          "setScale": [1.25, "junk", 0.9]})
        assert out["boot"]["fontSize"] == "22.44px" and out["boot"]["k"] == "1.32"
        assert out["boot"]["listeners"] == ["DOMContentLoaded", "resize"]
        first, junk, small = out["setScale"]
        assert first["fontSize"] == "25.50px" and first["kVar"] == "1.5" and first["attr"] == "1.25"
        assert junk["scale"] == 1 and junk["fontSize"] == "20.40px"
        assert small["fontSize"] == "18.36px"
        assert out["afterResize"]["fontSize"] == "18.36px"   # resize keeps the scale

    @pytest.mark.parametrize("attr", [None, "", "abc", "9", "0.1"])
    def test_missing_or_bad_attribute_is_100_percent(self, attr):
        out = _root_font({"boot": {"w": 1024, "h": 600, "attr": attr}})
        assert out["boot"]["fontSize"] == "17.00px" and out["boot"]["scale"] == 1


# ── Android Auto geometry + openauto.ini ────────────────────────────────


def _car(**extra):
    base = {"display.dashboard.width": 1520, "display.dashboard.height": 720,
            "display.multimedia.width": 1520, "display.multimedia.height": 720,
            "multimedia.aa_resolution": "720p"}
    base.update(extra)
    return _Cfg(base)


def _ini(tmp_path, cfg):
    oa._create_openauto_config(str(tmp_path), app_config=cfg, mic_available=False)
    text = (tmp_path / "openauto.ini").read_text()
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read_string(text.split("\n", 1)[1])
    return parser["Video"]


class TestAAGeometry:
    def test_defaults_are_what_ran_so_far(self, tmp_path):
        geo = oa.aa_geometry(None)
        assert geo["fit"] == "stretch" and geo["canvas"] == (1024, 600)
        assert geo["dpi"] == 140 and geo["margin"] == (0, 0)
        assert geo["crop"] == (0.0, 0.0, 1.0, 1.0)
        video = _ini(tmp_path, None)
        assert (video["Resolution"], video["ScreenDPI"], video["MarginWidth"],
                video["MarginHeight"]) == ("2", "140", "0", "0")

    def test_stretch_on_the_wide_panel(self, tmp_path):
        geo = oa.aa_geometry(_car())
        assert geo["canvas"] == (1520, 720) and geo["margin"] == (0, 0)
        assert oa._aa_canvas_size(_car()) == (1520, 720)

    def test_crop_on_1520x720(self, tmp_path):
        cfg = _car(**{"multimedia.aa_fit": "crop", "multimedia.aa_dpi": 160})
        geo = oa.aa_geometry(cfg)
        assert geo["canvas"] == (1280, 720)                   # the 720p frame, 1:1
        assert geo["margin"] == (0, 114)
        left, top, width, height = geo["crop"]
        assert (left, width) == (0.0, 1.0)
        assert top == pytest.approx(57 / 720) and height == pytest.approx(606 / 720)
        # Undistorted: the 1280x606 UI fills 1520x720 at the same scale both ways.
        assert 1520 / 1280 == pytest.approx(720 / 606, rel=2e-3)
        assert oa._aa_canvas_size(cfg) == (1280, 720)
        video = _ini(tmp_path, cfg)
        assert (video["Resolution"], video["ScreenDPI"], video["MarginWidth"],
                video["MarginHeight"]) == ("2", "160", "0", "114")
        assert oa.aa_view(cfg) == {"fit": "crop",
                                   "crop": [0.0, round(57 / 720, 6), 1.0, round(606 / 720, 6)]}

    @pytest.mark.parametrize("panel, res, expected", [
        ((1520, 720), "720p", (0, 114)),
        ((1520, 720), "1080p", (0, 170)),     # 1080 - round(1920*720/1520)=171 → even
        ((1280, 720), "720p", (0, 0)),        # 16:9 panel needs none
        ((1280, 800), "720p", (128, 0)),      # narrower: width margin
        ((1024, 600), "720p", (50, 0)),
    ])
    def test_auto_margins(self, panel, res, expected):
        cfg = _Cfg({"display.dashboard.width": panel[0], "display.dashboard.height": panel[1],
                    "multimedia.aa_resolution": res, "multimedia.aa_fit": "crop"})
        assert oa.aa_geometry(cfg)["margin"] == expected

    def test_explicit_margins_win_in_both_modes(self, tmp_path):
        cfg = _car(**{"multimedia.aa_margin_height": 100})
        assert oa.aa_geometry(cfg)["margin"] == (0, 100)
        assert oa.aa_geometry(cfg)["crop"] == (0.0, 0.0, 1.0, 1.0)   # stretch: no crop
        crop = _car(**{"multimedia.aa_fit": "crop", "multimedia.aa_margin_height": 100})
        assert oa.aa_geometry(crop)["crop"][1] == pytest.approx(50 / 720)
        assert _ini(tmp_path, crop)["MarginHeight"] == "100"

    @pytest.mark.parametrize("key, value", [
        ("multimedia.aa_dpi", 10), ("multimedia.aa_dpi", "200"), ("multimedia.aa_dpi", True),
        ("multimedia.aa_margin_height", -5), ("multimedia.aa_margin_height", 600),
        ("multimedia.aa_margin_width", "x"), ("multimedia.aa_fit", "zoom"),
        ("display.multimedia.width", "wide"), ("display.multimedia.height", 0),
    ])
    def test_junk_falls_back_to_defaults(self, key, value):
        geo = oa.aa_geometry(_car(**{key: value}))
        assert geo["dpi"] == 140 and geo["fit"] == "stretch"
        assert geo["margin"] == (0, 0)
        assert geo["canvas"][0] > 0 and geo["canvas"][1] > 0

    def test_bad_resolution_warns_only_from_the_ini_writer(self, tmp_path, caplog):
        cfg = _car(**{"multimedia.aa_resolution": "4k"})
        with caplog.at_level("WARNING"):
            oa.aa_geometry(cfg)
            oa._aa_canvas_size(cfg)
        assert "not understood" not in caplog.text
        with caplog.at_level("WARNING"):
            _ini(tmp_path, cfg)
        assert "not understood" in caplog.text

    def test_crop_falls_back_to_stretch_on_opi(self, tmp_path, caplog):
        # OPi: autoapp draws straight to HDMI, no Xvfb capture for the
        # kiosk to crop, so crop would only add black bars.
        cfg = _car(**{"multimedia.aa_fit": "crop", "system.platform": "opi"})
        geo = oa.aa_geometry(cfg)
        assert geo["fit"] == "stretch"
        assert geo["canvas"] == geo["panel"] == (1520, 720)
        assert geo["margin"] == (0, 0) and geo["crop"] == (0.0, 0.0, 1.0, 1.0)
        with caplog.at_level("WARNING"):
            video = _ini(tmp_path, cfg)
        assert video["MarginHeight"] == "0"
        assert "aa_fit=crop needs the Xvfb capture" in caplog.text
        # x86 (and the default platform) keeps crop.
        assert oa.aa_geometry(_car(**{"multimedia.aa_fit": "crop",
                                       "system.platform": "x86"}))["fit"] == "crop"

    @pytest.mark.parametrize("value", ["0", "5", "9"])
    def test_resolution_code_without_frame_size_is_refused(self, value, caplog):
        cfg = _car(**{"multimedia.aa_resolution": value})
        assert oa.aa_geometry(cfg)["resolution"] == 2      # auto: 720 px panel
        with caplog.at_level("WARNING"):
            assert oa._aa_resolution_code(cfg, 720, warn=True) == 2
        assert "not understood" in caplog.text

    @pytest.mark.parametrize("value,code", [("1", 1), ("2", 2), ("3", 3), ("4", 4)])
    def test_resolution_code_digits(self, value, code):
        assert oa._aa_resolution_code(_car(**{"multimedia.aa_resolution": value}), 720) == code

    def test_web_viewer_and_injector_follow_the_geometry(self):
        from src.multimedia.aa_input import AATouchInjector
        cfg = _car(**{"multimedia.aa_fit": "crop"})
        viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=EventBus(), config=cfg)
        assert viewer._aa_canvas_size() == (1280, 720)
        assert WebViewer(host="127.0.0.1", port=5099, event_bus=EventBus(),
                         config=None)._aa_canvas_size() == (1024, 600)
        sizes = iter([(1280, 720)])

        def once():
            return next(sizes)     # works at construction, raises afterwards
        calls = []
        inj = AATouchInjector(once, runner=lambda argv, **kw: calls.append(argv),
                              autostart=False)
        assert inj.submit("tap", 1.0, 1.0)
        inj.process_pending()
        assert calls[0][4:6] == ["1279", "719"]   # primed size kept, not 1024x600

    def test_car_config_documents_how_to_revert(self):
        text = (ROOT / "config" / "bcm_config.yaml").read_text(encoding="utf-8")
        block = text[text.index("  aa_fit: crop"):]
        assert "aa_dpi: 160" in block
        assert "aa_margin_width: 0" in block and "aa_margin_height: 0" in block
        doc = (ROOT / "docs" / "WDROZENIE_M910Q.md").read_text(encoding="utf-8")
        assert "MarginHeight=114" in doc and "aa_fit: stretch" in doc


@needs_node
def test_ui_scale_save_harness():
    res = subprocess.run([NODE, str(JS / "ui_scale_save_smoke.js")], capture_output=True,
                         text=True, timeout=60)
    assert res.returncode == 0, res.stderr or res.stdout
    assert res.stdout.strip().endswith("ok")


@needs_node
def test_aa_crop_harness():
    res = subprocess.run([NODE, str(JS / "aa_crop_smoke.js")], capture_output=True,
                         text=True, timeout=60)
    assert res.returncode == 0, res.stderr or res.stdout
    assert res.stdout.strip().endswith("ok")


# ── static checks: CSS, Settings, A1 ─────────────────────────────────────

CSS = (WEB / "css" / "themes.css").read_text(encoding="utf-8")


class TestScaledCss:
    def test_pixel_overrides_follow_ui_k(self):
        rules = re.findall(r"^\.(?:text|w|h|max-h)-\\\[\d+px\\\][^{]*\{([^}]*)\}", CSS, flags=re.M)
        icons = re.findall(r'^\.material-symbols-outlined\[style\*="font-size:\d+px"\] \{([^}]*)\}',
                           CSS, flags=re.M)
        assert len(rules) >= 30 and len(icons) >= 15
        for body in rules + icons:
            assert "var(--ui-k, 1)" in body, body
            assert not re.search(r":\s*\d+px\s*!important", body), body
        assert ":root { --ui-k: 1; }" in CSS

    def test_old_sizes_at_k_1(self):
        # At 100 % on the 7" panel the overrides give exactly the old sizes.
        assert ".text-\\[10px\\]  { font-size: calc(12px * var(--ui-k, 1)) !important; }" in CSS
        assert '[style*="font-size:28px"] { font-size: calc(32px * var(--ui-k, 1))' in CSS
        assert ".w-\\[220px\\]   { width: calc(220px * var(--ui-k, 1))" in CSS

    def test_tall_blocks_are_capped_by_the_window(self):
        for cls in ("h-\\[110px\\]", "h-\\[280px\\]", "h-\\[300px\\]", "max-h-\\[300px\\]"):
            line = next(l for l in CSS.splitlines() if l.startswith("." + cls))
            assert "min(calc(" in line and "vh)" in line, line

    def test_minimum_touch_target(self):
        m = re.search(r"\.content-area button:not\(\[data-on\]\):not\(\[data-touch-exempt\]\),\s*"
                      r"\.content-area select:not\(\[data-touch-exempt\]\) \{([^}]*)\}", CSS)
        assert m, "minimum touch-target rule missing"
        assert "min-height: calc(40px * var(--ui-k, 1))" in m.group(1)
        assert "min-width: calc(40px * var(--ui-k, 1))" in m.group(1)

    def test_toggle_hit_area(self):
        # The switch keeps its 2.5rem x 1.5rem track; ::after extends the
        # touch area by 8 px * k per side: 1.5rem (25.5 px * k) + 16 px * k
        # = 41.5 px * k >= 40 px * k.
        assert ".content-area button[data-on] { position: relative; }" in CSS
        m = re.search(r"\.content-area button\[data-on\]::after \{([^}]*)\}", CSS)
        assert m and 'content: "";' in m.group(1) and "position: absolute;" in m.group(1)
        inset = re.search(r"inset: calc\(-(\d+)px \* var\(--ui-k, 1\)\)", m.group(1))
        assert inset and 1.5 * 17 + 2 * int(inset.group(1)) >= 40
        settings = (WEB / "js" / "screens" / "settings.js").read_text(encoding="utf-8")
        assert 'class="relative inline-flex w-10 h-6 rounded-full' in settings

    def test_small_icons_scale(self):
        for base, size in (("12", "14"), ("13", "15")):
            assert (f'.material-symbols-outlined[style*="font-size:{base}px"] '
                    f'{{ font-size: calc({size}px * var(--ui-k, 1)) !important; }}') in CSS

    def test_stacked_side_columns_scroll(self):
        # 1520x720: content area = 720 - 7rem, ~563 px at 110 % and ~520 px
        # at 140 %, while a column that filled the 7" content area (~481 px)
        # grows with k to ~635 / ~808 px -> each stacked side column of an
        # overflow-hidden screen scrolls instead of clipping its bottom.
        screens = WEB / "js" / "screens"
        expected = {"trip.js": 2, "service.js": 1, "weather.js": 1}
        for name, count in expected.items():
            text = (screens / name).read_text(encoding="utf-8")
            cols = re.findall(r'<main class="content-area[^"]*overflow-hidden[^"]*"[^>]*>\s*'
                              r'(?:<!--[^>]*-->\s*)?<div class="([^"]*)"', text)
            stacked = [c for c in cols if "flex-col" in c.split()]
            assert len(stacked) == count, (name, cols)
            for cls in stacked:
                assert "overflow-y-auto" in cls.split() and "min-h-0" in cls.split(), (name, cls)

    def test_wide_a1_layout(self):
        assert re.search(r"@media \(min-aspect-ratio: 2/1\) \{\s*\.a1-media \{ max-width: 60rem; "
                         r"flex-direction: row;", CSS)
        # The canvas must not feed its intrinsic (2:1, last-frame) size into
        # the row height: flex-basis 0 + height 0, the media card sets it.
        m = re.search(r"\.a1-media > \.a1-eq canvas \{([^}]*)\}", CSS)
        assert m and "flex: 1 1 0;" in m.group(1) and "height: 0 !important" in m.group(1)
        assert "height: auto" not in m.group(1) and "1 1 auto" not in m.group(1)
        assert re.search(r"\.a1-media > \.a1-eq \{[^}]*min-height: 0;", CSS)
        main = (WEB / "js" / "screens" / "main.js").read_text(encoding="utf-8")
        assert main.count('<div class="a1-media">') == 3
        assert "max-w-2xl" not in main
        assert 'class="a1-eq ' in main and 'class="a1-gauge"' in main


class TestSettingsMarkup:
    SETTINGS = (WEB / "js" / "screens" / "settings.js").read_text(encoding="utf-8")

    def test_ui_scale_row(self):
        assert "const UI_SCALE_STEPS = [0.9, 1.0, 1.1, 1.25, 1.4];" in self.SETTINGS
        assert 't("ui_scale", "Skala interfejsu")' in self.SETTINGS
        assert 'onclick="App.setUiScale(${v})"' in self.SETTINGS
        app = (WEB / "js" / "app.js").read_text(encoding="utf-8")
        assert "async setUiScale(scale)" in app and "JSON.stringify({ ui_scale:" in app

    def test_i18n(self):
        from src.dashboard.i18n import STRINGS
        assert STRINGS["pl"]["ui_scale"] == "Skala interfejsu"
        assert STRINGS["en"]["ui_scale"] == "Interface scale"
        for key in ("ui_scale_refused", "ui_scale_not_persisted"):
            assert STRINGS["pl"][key] and STRINGS["en"][key]
        assert "data-ui-scale-note" in self.SETTINGS

    def test_config_echo_does_not_rerender(self):
        app = (WEB / "js" / "app.js").read_text(encoding="utf-8")
        body = app[app.index("function onConfigChanged"):]
        body = body[:body.index("if (value.theme")]
        assert "Math.abs(n - App.getUiScale()) >= 0.005" in body

    def test_no_tiny_buttons_left(self):
        # Bluetooth / SWC buttons were text-[8px]/[9px] px-2 py-1 (~24 px tall).
        for m in re.finditer(r"<button[^>]*class=\"([^\"]*)\"", self.SETTINGS):
            cls = m.group(1)
            assert not re.search(r"text-\[(?:7|8|9)px\]", cls), cls
            assert not re.search(r"\bpy-(?:0\.5|1)(?![.\d])", cls), cls
