"""Main screen 1540x720 and a bigger touch UI.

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
    return SimpleNamespace(cfg=cfg, local=local_path, events=events, viewer=viewer,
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

    def test_get_car_config_on_the_7_inch_screen(self, tmp_path):
        # Nothing detected (or the 7" 1024x600 detected): exactly what the
        # car ran with before the 10.1" work — 100 %, stretched AA, DPI 140.
        web = _web(tmp_path, base="bcm_config.yaml")
        body = web.client.get("/api/config").get_json()
        assert body["ui_scale"] == 1.0
        assert body["aa_view"] == {"fit": "stretch", "crop": [0.0, 0.0, 1.0, 1.0]}
        assert body["aa_settings"] == {"fit": "stretch", "resolution": "720p",
                                       "dpi": 140, "restart_needed": False}
        assert body["display"]["profile"] == "7"
        assert (body["display"]["width"], body["display"]["height"]) == (1024, 600)

    def test_get_car_config(self, tmp_path):
        # The 10.1" 1540x720 screen reported by the kiosk.
        from src.core import display_profile
        display_profile.report_viewport(1540, 720)
        web = _web(tmp_path, base="bcm_config.yaml")
        body = web.client.get("/api/config").get_json()
        assert body["display"]["profile"] == "10" and body["display"]["source"] == "kiosk"
        assert body["ui_scale"] == 1.1
        assert body["aa_view"]["fit"] == "widescreen"
        left, top, width, height = body["aa_view"]["crop"]
        assert left == 0.0 and width == 1.0
        assert top == pytest.approx(61 / 720, abs=1e-6)
        assert height == pytest.approx(598 / 720, abs=1e-6)
        assert body["aa_settings"] == {"fit": "widescreen", "resolution": "720p",
                                       "dpi": 160, "restart_needed": False}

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
        cases = [[1024, 600, 1], [1540, 720, 1], [1540, 720, 1.1], [1540, 720, 1.4],
                 [1280, 800, 1], [800, 480, 1], [3840, 2160, 1.5], [1540, 720, "abc"],
                 [1540, 720, 2], [0, 0, 1], [1024, 600, 0.9]]
        out = _root_font({"cases": cases})["cases"]
        px = [c["px"] for c in out]
        # 7" panel unchanged at 17 px; 1540x720 limited by its height.
        assert px == [17, 20.4, 22.44, 28.56, 21.25, 14, 34, 20.4, 20.4, 17, 15.3]
        for c in out:
            assert c["k"] == pytest.approx(c["px"] / 17, abs=1e-4)

    def test_first_paint_uses_the_server_attribute_and_set_scale_is_live(self):
        out = _root_font({"boot": {"w": 1540, "h": 720, "attr": "1.1"},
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
    base = {"display.dashboard.width": 1540, "display.dashboard.height": 720,
            "display.multimedia.width": 1540, "display.multimedia.height": 720,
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
        geo = oa.aa_geometry(_car(**{"multimedia.aa_fit": "stretch"}))
        assert geo["canvas"] == (1540, 720) and geo["margin"] == (0, 0)
        assert oa._aa_canvas_size(_car(**{"multimedia.aa_fit": "stretch"})) == (1540, 720)

    def test_wide_panel_defaults_to_widescreen(self):
        # aa_fit / aa_dpi not set: the 10.1" profile's defaults.
        geo = oa.aa_geometry(_car())
        assert geo["fit"] == "widescreen" and geo["margin"] == (0, 122)
        assert geo["dpi"] == 160 and geo["canvas"] == (1280, 720)

    @pytest.mark.parametrize("fit", ["widescreen", "crop", " Crop ", "WIDESCREEN"])
    def test_widescreen_on_1540x720(self, tmp_path, fit):
        # 'crop' is the old name of 'widescreen' — same geometry, and
        # everything downstream (aa_view, log) says widescreen.
        cfg = _car(**{"multimedia.aa_fit": fit, "multimedia.aa_dpi": 160})
        geo = oa.aa_geometry(cfg)
        assert geo["fit"] == "widescreen"
        assert geo["canvas"] == (1280, 720)                   # the 720p frame, 1:1
        assert geo["margin"] == (0, 122)
        left, top, width, height = geo["crop"]
        assert (left, width) == (0.0, 1.0)
        assert top == pytest.approx(61 / 720) and height == pytest.approx(598 / 720)
        # Undistorted: the 1280x598 UI fills 1540x720 at the same scale both ways.
        assert 1540 / 1280 == pytest.approx(720 / 598, rel=2e-3)
        assert oa._aa_canvas_size(cfg) == (1280, 720)
        video = _ini(tmp_path, cfg)
        assert (video["Resolution"], video["ScreenDPI"], video["MarginWidth"],
                video["MarginHeight"]) == ("2", "160", "0", "122")
        assert oa.aa_view(cfg) == {"fit": "widescreen",
                                   "crop": [0.0, round(61 / 720, 6), 1.0, round(598 / 720, 6)]}

    @pytest.mark.parametrize("panel, res, expected", [
        ((1540, 720), "720p", (0, 122)),
        ((1540, 720), "1080p", (0, 182)),     # 1080 - round(1920*720/1540) = 1080 - 898
        ((1280, 720), "720p", (0, 0)),        # 16:9 panel needs none
        ((1280, 800), "720p", (128, 0)),      # narrower: width margin
        ((1024, 600), "720p", (50, 0)),
        ((1024, 600), "1080p", (76, 0)),      # 1920 - round(1080*1024/600)=77 → even
    ])
    def test_auto_margins(self, panel, res, expected):
        cfg = _Cfg({"display.dashboard.width": panel[0], "display.dashboard.height": panel[1],
                    "multimedia.aa_resolution": res, "multimedia.aa_fit": "widescreen"})
        assert oa.aa_geometry(cfg)["margin"] == expected

    def test_explicit_margins_win_in_both_modes(self, tmp_path):
        cfg = _car(**{"multimedia.aa_margin_height": 100, "multimedia.aa_fit": "stretch"})
        assert oa.aa_geometry(cfg)["margin"] == (0, 100)
        assert oa.aa_geometry(cfg)["crop"] == (0.0, 0.0, 1.0, 1.0)   # stretch: no crop
        crop = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_margin_height": 100})
        assert oa.aa_geometry(crop)["crop"][1] == pytest.approx(50 / 720)
        assert _ini(tmp_path, crop)["MarginHeight"] == "100"

    @pytest.mark.parametrize("key, value", [
        ("multimedia.aa_dpi", 10), ("multimedia.aa_dpi", "200"), ("multimedia.aa_dpi", True),
        ("multimedia.aa_margin_height", -5), ("multimedia.aa_margin_height", 600),
        ("multimedia.aa_margin_width", "x"), ("multimedia.aa_fit", "zoom"),
        ("display.multimedia.width", "wide"), ("display.multimedia.height", 0),
    ])
    def test_junk_falls_back_to_defaults(self, key, value):
        # The 1540x720 panel: the 10.1" profile's defaults (widescreen,
        # automatic margins, DPI 160).
        geo = oa.aa_geometry(_car(**{key: value}))
        assert geo["dpi"] == 160 and geo["fit"] == "widescreen"
        assert geo["margin"] == (0, 122)
        assert geo["canvas"] == (1280, 720)
        # The 7" panel: the defaults that ran before (stretch, 140, none).
        seven = _Cfg({"display.dashboard.width": 1024, "display.dashboard.height": 600,
                      "multimedia.aa_resolution": "720p", key: value})
        geo = oa.aa_geometry(seven)
        assert geo["dpi"] == 140 and geo["fit"] == "stretch"
        assert geo["margin"] == (0, 0)
        assert geo["canvas"] == (1024, 600)

    def test_bad_resolution_warns_only_from_the_ini_writer(self, tmp_path, caplog):
        cfg = _car(**{"multimedia.aa_resolution": "4k"})
        with caplog.at_level("WARNING"):
            oa.aa_geometry(cfg)
            oa._aa_canvas_size(cfg)
        assert "not understood" not in caplog.text
        with caplog.at_level("WARNING"):
            _ini(tmp_path, cfg)
        assert "not understood" in caplog.text

    @pytest.mark.parametrize("fit", ["widescreen", "crop"])
    def test_widescreen_falls_back_to_stretch_on_opi(self, tmp_path, caplog, fit):
        # OPi: autoapp draws straight to HDMI, no Xvfb capture for the
        # kiosk to crop, so widescreen would only add black bars.
        cfg = _car(**{"multimedia.aa_fit": fit, "system.platform": "opi"})
        geo = oa.aa_geometry(cfg)
        assert geo["fit"] == "stretch"
        assert geo["canvas"] == geo["panel"] == (1540, 720)
        assert geo["margin"] == (0, 0) and geo["crop"] == (0.0, 0.0, 1.0, 1.0)
        with caplog.at_level("WARNING"):
            video = _ini(tmp_path, cfg)
        assert video["MarginHeight"] == "0"
        assert "aa_fit=widescreen needs the Xvfb capture" in caplog.text
        # x86 (and the default platform) keeps widescreen.
        assert oa.aa_geometry(_car(**{"multimedia.aa_fit": fit,
                                       "system.platform": "x86"}))["fit"] == "widescreen"

    # "4" (1440p) is not in openDsh's VideoResolution enum.
    @pytest.mark.parametrize("value", ["0", "4", "5", "9"])
    def test_resolution_code_without_frame_size_is_refused(self, value, caplog):
        cfg = _car(**{"multimedia.aa_resolution": value})
        assert oa.aa_geometry(cfg)["resolution"] == 2      # auto: 720 px panel
        with caplog.at_level("WARNING"):
            assert oa._aa_resolution_code(cfg, 720, warn=True) == 2
        assert "not understood" in caplog.text

    @pytest.mark.parametrize("value,code", [("1", 1), ("2", 2), ("3", 3)])
    def test_resolution_code_digits(self, value, code):
        assert oa._aa_resolution_code(_car(**{"multimedia.aa_resolution": value}), 720) == code

    def test_web_viewer_and_injector_follow_the_geometry(self):
        from src.multimedia.aa_input import AATouchInjector
        cfg = _car(**{"multimedia.aa_fit": "widescreen"})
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
        block = text[text.index("  # aa_fit: widescreen\n"):]
        assert "# aa_dpi: 160" in block
        assert "aa_margin_width: 0" in block and "aa_margin_height: 0" in block
        assert "aa_fit: stretch" in text
        doc = (ROOT / "docs" / "WDROZENIE_M910Q.md").read_text(encoding="utf-8")
        assert "aa_fit: stretch" in doc
        section = doc[doc.index("**Obraz AA na panelu 1540×720"):]
        # Margins per resolution, the alias, the cost of 1080p and the DPI.
        for needle in ("**122**", "**182**", "1920×898", "stara nazwa `crop`",
                       "nie da się zgłosić", "x11grab", "160 → 240",
                       "dp = px × 160 / DPI", "Restartuj AA teraz"):
            assert needle in section, needle


class TestAAWidescreenResolution:
    """multimedia.aa_fit: widescreen at 720p / 1080p, the DPI that follows the
    frame height, the 'crop' alias and the settings helpers."""

    def test_1080p_on_1540x720(self, tmp_path):
        cfg = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_resolution": "1080p",
                      "multimedia.aa_dpi": 160})
        geo = oa.aa_geometry(cfg)
        assert geo["fit"] == "widescreen" and geo["resolution"] == 3
        assert geo["frame"] == geo["canvas"] == (1920, 1080)     # Xvfb / capture / touch
        assert geo["margin"] == (0, 182)                         # UI area 1920x898
        left, top, width, height = geo["crop"]
        assert (left, width) == (0.0, 1.0)
        assert top == pytest.approx(91 / 1080) and height == pytest.approx(898 / 1080)
        # Downscaled x0.80, the same both ways (undistorted).
        assert 1540 / 1920 == pytest.approx(720 / 898, rel=2e-3)
        assert 1540 / 1920 == pytest.approx(0.80, abs=0.01)
        # DPI follows the frame height: same physical UI size as 160 at 720p.
        assert geo["dpi"] == 240 and geo["dpi_setting"] == 160
        assert oa._aa_canvas_size(cfg) == (1920, 1080)
        video = _ini(tmp_path, cfg)
        assert (video["Resolution"], video["ScreenDPI"], video["MarginWidth"],
                video["MarginHeight"]) == ("3", "240", "0", "182")
        assert oa.aa_view(cfg) == {"fit": "widescreen",
                                   "crop": [0.0, round(91 / 1080, 6), 1.0, round(898 / 1080, 6)]}

    @pytest.mark.parametrize("res, frame, margin, ui", [
        ("720p", (1280, 720), (50, 0), (1230, 720)),
        ("1080p", (1920, 1080), (76, 0), (1844, 1080)),
    ])
    def test_widescreen_on_1024x600(self, tmp_path, res, frame, margin, ui):
        # The 7" panel is a bit narrower than 16:9: a width margin.
        cfg = _Cfg({"display.dashboard.width": 1024, "display.dashboard.height": 600,
                    "multimedia.aa_resolution": res, "multimedia.aa_fit": "widescreen"})
        geo = oa.aa_geometry(cfg)
        assert geo["canvas"] == geo["frame"] == frame
        assert geo["margin"] == margin
        left, top, width, height = geo["crop"]
        assert (top, height) == (0.0, 1.0)
        assert left == pytest.approx(margin[0] / 2 / frame[0])
        assert width * frame[0] == pytest.approx(ui[0])
        assert 1024 / ui[0] == pytest.approx(600 / ui[1], rel=3e-3)
        video = _ini(tmp_path, cfg)
        assert video["MarginWidth"] == str(margin[0]) and video["MarginHeight"] == "0"
        assert video["Resolution"] == {"720p": "2", "1080p": "3"}[res]

    def test_stretch_at_1080p_keeps_the_panel_canvas(self):
        cfg = _car(**{"multimedia.aa_fit": "stretch", "multimedia.aa_resolution": "1080p"})
        geo = oa.aa_geometry(cfg)
        assert geo["canvas"] == (1540, 720) and geo["frame"] == (1920, 1080)
        assert geo["margin"] == (0, 0) and geo["crop"] == (0.0, 0.0, 1.0, 1.0)
        assert geo["dpi"] == 240                                  # 10.1" default 160 x 1.5
        seven = _Cfg({"display.dashboard.width": 1024, "display.dashboard.height": 600,
                      "multimedia.aa_resolution": "1080p"})
        assert oa.aa_geometry(seven)["dpi"] == 210                # 7" default 140 x 1.5

    @pytest.mark.parametrize("res, setting, expected", [
        ("720p", 160, 160), ("1080p", 160, 240), ("1080p", 120, 180),
        ("1080p", 200, 300), ("480p", 160, 107), ("720p", None, 160), ("1080p", None, 240),
    ])
    def test_dpi_is_the_720p_value(self, res, setting, expected):
        extra = {"multimedia.aa_resolution": res}
        if setting is not None:
            extra["multimedia.aa_dpi"] = setting
        assert oa.aa_geometry(_car(**extra))["dpi"] == expected

    def test_tall_panel_without_resolution_gets_scaled_dpi(self, tmp_path):
        # Behaviour change made explicit: aa_dpi is the 720p value, so a
        # >= 1080 px panel (auto 1080p) with the code default 140 now
        # writes ScreenDPI 210 (it used to be 140 verbatim).
        cfg = _Cfg({"display.dashboard.width": 1920, "display.dashboard.height": 1080})
        geo = oa.aa_geometry(cfg)
        assert geo["resolution"] == 3 and geo["dpi"] == 210 and geo["dpi_setting"] == 140
        assert _ini(tmp_path, cfg)["ScreenDPI"] == "210"

    def test_explicit_margins_for_another_resolution_warn(self, tmp_path, caplog):
        # 122 is the 720p margin; at 1080p it gives a 1920x958 UI area.
        cfg = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_resolution": "1080p",
                      "multimedia.aa_margin_height": 122})
        with caplog.at_level("WARNING"):
            oa.aa_geometry(cfg)
        assert "aa_margin_" not in caplog.text            # touch path stays quiet
        with caplog.at_level("WARNING"):
            _ini(tmp_path, cfg)
        assert "1920x958" in caplog.text and "Use 0/0" in caplog.text

    @pytest.mark.parametrize("extra", [
        {"multimedia.aa_resolution": "720p", "multimedia.aa_margin_height": 122},
        {"multimedia.aa_resolution": "1080p"},
        {"multimedia.aa_resolution": "480p"},
    ])
    def test_matching_margins_do_not_warn(self, tmp_path, caplog, extra):
        cfg = _car(**{"multimedia.aa_fit": "widescreen", **extra})
        with caplog.at_level("WARNING"):
            _ini(tmp_path, cfg)
        assert "aa_margin_" not in caplog.text
        assert oa._warn_margin_aspect(oa.aa_geometry(cfg)) is False
        # stretch never warns (margins there are only black bars).
        assert oa._warn_margin_aspect(oa.aa_geometry(_car(**{
            "multimedia.aa_margin_height": 200, "multimedia.aa_fit": "stretch"}))) is False

    @pytest.mark.parametrize("value, name", [
        ("widescreen", "widescreen"), ("crop", "widescreen"), (" CROP ", "widescreen"),
        ("stretch", "stretch"), ("Stretch", "stretch"), ("zoom", ""), ("", ""),
        (None, ""), (5, ""),
    ])
    def test_fit_names(self, value, name):
        assert oa.aa_fit_name(value) == name
        # Junk / unset: the panel profile's default (widescreen on 1540x720).
        assert oa.aa_geometry(_car(**{"multimedia.aa_fit": value}))["fit"] == (name or "widescreen")

    def test_ini_log_says_widescreen(self, tmp_path, caplog):
        cfg = _car(**{"multimedia.aa_fit": "crop", "multimedia.aa_resolution": "1080p",
                      "multimedia.aa_dpi": 160})
        with caplog.at_level("INFO"):
            _ini(tmp_path, cfg)
        line = next(r.getMessage() for r in caplog.records
                    if r.getMessage().startswith("Created openauto config"))
        assert "fit=widescreen" in line and "crop" not in line
        assert "Resolution=3 1080p" in line and "DPI=240 (aa_dpi 160 at 720p)" in line
        assert "canvas=1920x1080" in line and "margins=0x182" in line

    def test_ini_uses_the_given_snapshot(self, tmp_path):
        # start() hands its snapshot in: ini and Xvfb from one geometry even
        # if the config changed in between.
        snap = oa.aa_geometry(_car(**{"multimedia.aa_fit": "widescreen"}))
        cfg = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_resolution": "1080p"})
        oa._create_openauto_config(str(tmp_path), app_config=cfg, mic_available=False,
                                   geometry=snap)
        text = (tmp_path / "openauto.ini").read_text()
        assert "Resolution=2\n" in text and "MarginHeight=122\n" in text

    def test_settings_helpers(self):
        car = _car(**{"multimedia.aa_fit": "crop", "multimedia.aa_dpi": 160})
        assert oa.aa_settings(car) == {"fit": "widescreen", "resolution": "720p", "dpi": 160}
        assert oa.aa_settings(None) == {"fit": "stretch", "resolution": "720p", "dpi": 140}
        running = oa.aa_geometry(car)
        assert oa.aa_geometry_differs(None, car) is False          # AA never started
        assert oa.aa_geometry_differs(running, car) is False
        # The bus may carry lists instead of tuples — still "the same".
        as_lists = {k: list(v) if isinstance(v, tuple) else v for k, v in running.items()}
        assert oa.aa_geometry_differs(as_lists, car) is False
        for change in ({"multimedia.aa_resolution": "1080p"}, {"multimedia.aa_dpi": 180},
                       {"multimedia.aa_fit": "stretch"}):
            assert oa.aa_geometry_differs(running, _car(**{**dict(car), **change})) is True
        assert oa.AA_UI_RESOLUTIONS == ("720p", "1080p")


class TestAAConfigApi:
    @pytest.mark.parametrize("body, expected", [
        ({"aa_fit": "widescreen"}, [("aa_fit", "multimedia.aa_fit", "widescreen")]),
        ({"aa_fit": "crop"}, [("aa_fit", "multimedia.aa_fit", "widescreen")]),   # alias, saved canonical
        ({"aa_fit": "stretch"}, [("aa_fit", "multimedia.aa_fit", "stretch")]),
        ({"aa_resolution": "1080p"}, [("aa_resolution", "multimedia.aa_resolution", "1080p")]),
        ({"aa_resolution": "720p"}, [("aa_resolution", "multimedia.aa_resolution", "720p")]),
        ({"aa_dpi": 160}, [("aa_dpi", "multimedia.aa_dpi", 160)]),
        ({"aa_dpi": 180.0}, [("aa_dpi", "multimedia.aa_dpi", 180)]),
        ({"aa_dpi": 80}, [("aa_dpi", "multimedia.aa_dpi", 80)]),
        ({"aa_dpi": 400}, [("aa_dpi", "multimedia.aa_dpi", 400)]),
    ])
    def test_valid(self, body, expected):
        updates, error = _validate_config_update(body)
        assert error is None and updates == expected

    @pytest.mark.parametrize("key, value", [
        ("aa_fit", "zoom"), ("aa_fit", "Widescreen"), ("aa_fit", None), ("aa_fit", ["crop"]),
        ("aa_fit", 1), ("aa_resolution", "480p"), ("aa_resolution", "1440p"),
        ("aa_resolution", "3"), ("aa_resolution", 1080), ("aa_resolution", "1080p; rm -rf /"),
        ("aa_dpi", 79), ("aa_dpi", 401), ("aa_dpi", "160"), ("aa_dpi", True), ("aa_dpi", 160.5),
        ("aa_dpi", None), ("aa_dpi", float("nan")), ("aa_dpi", float("inf")),
    ])
    def test_invalid_applies_nothing(self, key, value):
        updates, error = _validate_config_update({key: value, "theme": "modern"})
        assert updates == [] and error[0] == key

    def test_post_saves_to_local_yaml_and_never_restarts_aa(self, tmp_path):
        web = _web(tmp_path, base="bcm_config.yaml")
        restarts = []
        web.viewer._event_bus.subscribe("multimedia.restart_request",
                                        lambda _t, v, _ts: restarts.append(v))
        res = web.client.post("/api/config", json={"aa_resolution": "1080p", "aa_dpi": 180,
                                                   "aa_fit": "crop"})
        body = res.get_json()
        assert res.status_code == 200 and body["ok"] is True and body["persisted"] is True
        # AA never started in this test: nothing to restart.
        assert body["aa_settings"] == {"fit": "widescreen", "resolution": "1080p", "dpi": 180,
                                       "restart_needed": False}
        local = web.local.read_text(encoding="utf-8")
        assert "aa_resolution: 1080p" in local and "aa_dpi: 180" in local
        # 'crop' is saved under its canonical name (= the car base, so the
        # overlay needs no line for it).
        assert web.cfg.get("multimedia.aa_fit") == "widescreen" and "crop" not in local
        web.client.post("/api/config", json={"aa_fit": "stretch"})
        assert "aa_fit: stretch" in web.local.read_text(encoding="utf-8")
        assert restarts == []
        # Unrelated saves do not carry the AA block.
        assert "aa_settings" not in web.client.post("/api/config",
                                                    json={"ui_scale": 1.1}).get_json()

    def test_bad_value_is_400_and_saves_nothing(self, tmp_path):
        web = _web(tmp_path, base="bcm_config.yaml")
        res = web.client.post("/api/config", json={"aa_resolution": "4k", "aa_dpi": 180})
        assert res.status_code == 400 and res.get_json()["key"] == "aa_resolution"
        assert web.cfg.get("multimedia.aa_dpi") is None and not web.local.exists()

    def test_running_aa_keeps_its_geometry_until_restart(self, tmp_path):
        """Settings changes the config; the capture, crop and touch keep the
        geometry the running autoapp was started with, and Settings says a
        restart is needed."""
        from src.core import display_profile
        display_profile.report_viewport(1540, 720)               # the 10.1" screen
        web = _web(tmp_path, base="bcm_config.yaml")
        viewer, bus = web.viewer, web.viewer._event_bus
        running = oa.aa_geometry(web.cfg)                        # 720p widescreen
        bus.publish("multimedia.aa_geometry", dict(running))
        assert viewer._aa_canvas_size() == (1280, 720)
        web.client.post("/api/config", json={"aa_resolution": "1080p"})
        assert web.cfg.get("multimedia.aa_resolution") == "1080p"
        # Still the running 720p canvas and crop.
        assert viewer._aa_canvas_size() == (1280, 720)
        assert web.client.get("/api/config").get_json()["aa_view"]["crop"][1] == \
            pytest.approx(61 / 720, abs=1e-6)
        assert viewer._get_dashboard_data()["aa_view"]["crop"][1] == pytest.approx(61 / 720, abs=1e-6)
        settings = web.client.get("/api/aa/config").get_json()["picture"]
        assert settings == {"fit": "widescreen", "resolution": "1080p", "dpi": 160,
                            "restart_needed": True}
        assert web.client.get("/api/config").get_json()["aa_settings"]["restart_needed"] is True
        # AA restarted: the new snapshot is what everything follows.
        bus.publish("multimedia.aa_geometry", dict(oa.aa_geometry(web.cfg)))
        assert viewer._aa_canvas_size() == (1920, 1080)
        view = viewer._get_dashboard_data()["aa_view"]
        assert view["fit"] == "widescreen" and view["crop"][1] == pytest.approx(91 / 1080, abs=1e-6)
        assert web.client.get("/api/aa/config").get_json()["picture"]["restart_needed"] is False

    def test_live_payload_carries_restart_needed(self, tmp_path):
        web = _web(tmp_path, base="bcm_config.yaml")
        bus = web.viewer._event_bus
        assert web.viewer._get_dashboard_data()["aa_restart_needed"] is False   # not started
        bus.publish("multimedia.aa_geometry", dict(oa.aa_geometry(web.cfg)))
        web.client.post("/api/config", json={"aa_resolution": "1080p"})
        assert web.viewer._get_dashboard_data()["aa_restart_needed"] is True
        # Restarted elsewhere (A2 button, watchdog): the live push says so.
        bus.publish("multimedia.aa_geometry", dict(oa.aa_geometry(web.cfg)))
        assert web.viewer._get_dashboard_data()["aa_restart_needed"] is False

    def test_live_aa_view_is_none_before_aa_started(self, tmp_path):
        from src.core import display_profile
        display_profile.report_viewport(1540, 720)               # the 10.1" screen
        web = _web(tmp_path, base="bcm_config.yaml")
        assert web.viewer._get_dashboard_data()["aa_view"] is None
        # A junk event is ignored (config geometry instead).
        web.viewer._event_bus.publish("multimedia.aa_geometry", {"canvas": "x"})
        assert web.viewer._aa_canvas_size() == (1280, 720)
        assert web.viewer._get_dashboard_data()["aa_view"] is None


class TestAAControllerSnapshot:
    def _ctrl(self, tmp_path, cfg):
        from src.multimedia.openauto import OpenAutoController
        bus = EventBus()
        ctrl = OpenAutoController(cfg, bus, mic_wait_timeout=0.0)
        ctrl._binary = "/nonexistent/autoapp"     # popen is sandboxed (conftest)
        ctrl._project_dir = str(tmp_path)
        return ctrl, bus

    def test_start_takes_one_snapshot_for_ini_xvfb_and_kiosk(self, tmp_path, openauto_sandbox):
        cfg = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_resolution": "1080p",
                      "multimedia.aa_dpi": 160})
        ctrl, bus = self._ctrl(tmp_path, cfg)
        seen = []
        bus.subscribe("multimedia.aa_geometry", lambda _t, v, _ts: seen.append(v))
        ctrl.start()                               # sandbox: Xvfb / autoapp cannot launch
        assert len(seen) == 1 and seen[0]["canvas"] == (1920, 1080)
        assert ctrl.active_geometry["margin"] == (0, 182)
        text = (tmp_path / "openauto.ini").read_text()
        assert "Resolution=3\n" in text and "MarginHeight=182\n" in text and "ScreenDPI=240\n" in text
        # Settings changes the config: the running AA's canvas stays.
        cfg["multimedia.aa_resolution"] = "720p"
        assert ctrl._canvas_size() == (1920, 1080)
        # A credential refresh rewrites the ini with the running snapshot.
        ctrl._on_ap_credentials("wifi.ap_credentials", {"ssid": "X"}, 0.0)
        assert "Resolution=3\n" in (tmp_path / "openauto.ini").read_text()
        # The next start picks the change up.
        ctrl.start()
        assert seen[-1]["canvas"] == (1280, 720) and ctrl._canvas_size() == (1280, 720)
        assert "Resolution=2\n" in (tmp_path / "openauto.ini").read_text()

    def test_failed_snapshot_clears_the_stale_geometry(self, tmp_path, openauto_sandbox,
                                                       monkeypatch):
        """aa_geometry raising in start(): Xvfb / the ini follow the config,
        and so must the web viewer (capture size, crop, touch) — not the
        previous start's event."""
        cfg = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_resolution": "720p"})
        ctrl, bus = self._ctrl(tmp_path, cfg)
        viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
        ctrl.start()
        assert viewer._aa_canvas_size() == ctrl._canvas_size() == (1280, 720)
        cfg["multimedia.aa_resolution"] = "1080p"
        real = oa.aa_geometry
        calls = {"n": 0}

        def flaky(app_config):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return real(app_config)

        monkeypatch.setattr(oa, "aa_geometry", flaky)
        ctrl.start()
        assert calls["n"] >= 1 and ctrl.active_geometry is None
        assert ctrl._canvas_size() == (1920, 1080)
        assert viewer._aa_canvas_size() == ctrl._canvas_size()

    def test_xvfb_of_another_size_is_replaced(self, tmp_path, openauto_sandbox, monkeypatch):
        from src.multimedia.openauto import OpenAutoController
        cfg = _car(**{"multimedia.aa_fit": "widescreen", "multimedia.aa_resolution": "720p"})
        ctrl, _bus = self._ctrl(tmp_path, cfg)
        launched = []

        class _FakeXvfb:
            pid = 4321
            stderr = None

            def __init__(self):
                self.alive = True

            def poll(self):
                return None if self.alive else 0

            def terminate(self):
                self.alive = False

            def wait(self, timeout=None):
                return 0

        def popen(argv, *a, **k):
            launched.append(list(argv))
            return _FakeXvfb()

        openauto_sandbox.subprocess.Popen = popen
        monkeypatch.setattr(OpenAutoController, "_cleanup_stale_xvfb",
                            staticmethod(lambda display: None))
        monkeypatch.setattr(ctrl, "_start_window_manager", lambda display: None)
        monkeypatch.setattr(ctrl, "_stop_window_manager", lambda: None)
        ctrl._take_geometry_snapshot()
        assert ctrl._start_xvfb() == ":99"
        assert launched[-1][3:5] == ["0", "1280x720x24"]
        assert ctrl._start_xvfb() == ":99" and len(launched) == 1      # same size: reused
        cfg["multimedia.aa_resolution"] = "1080p"
        ctrl._take_geometry_snapshot()
        assert ctrl._start_xvfb() == ":99"
        assert len(launched) == 2 and launched[-1][3:5] == ["0", "1920x1080x24"]
        ctrl._xvfb_process = None


@needs_node
def test_aa_picture_settings_harness():
    res = subprocess.run([NODE, str(JS / "settings_aa_picture_smoke.js")], capture_output=True,
                         text=True, timeout=60)
    assert res.returncode == 0, res.stderr or res.stdout
    assert res.stdout.strip().endswith("ok")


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
        # 1540x720: content area = 720 - 7rem, ~563 px at 110 % and ~520 px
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
        """A1 "Cannocchiale": the dial column is capped by the window width
        (29vw) and grows on the 2:1 panel; the media card's spectrum band
        never feeds its canvas' intrinsic size into the layout (definite
        flex basis + height 0) and is the only row that gives way."""
        m = re.search(r"\.a1c-col \{([^}]*)\}", CSS)
        assert m and "width: min(calc(300px * var(--ui-k, 1)), 29vw)" in m.group(1)
        assert re.search(r"@media \(min-aspect-ratio: 2/1\) \{[^}]*\}\s*\.a1c-col \{ width: "
                         r"min\(calc\(370px \* var\(--ui-k, 1\)\), 29vw\); \}", CSS)
        m = re.search(r"\.a1m-spec \{([^}]*)\}", CSS)
        assert m and "height: 0 !important" in m.group(1) and "flex: 0 1 calc(36px" in m.group(1)
        assert "height: auto" not in m.group(1)
        assert ".a1m > * { flex-shrink: 0; }" in CSS
        cann = (WEB / "js" / "screens" / "a1_cannocchiale.js").read_text(encoding="utf-8")
        assert cann.count('<div class="a1c-col">') == 2
        player = (WEB / "js" / "components" / "media-player.js").read_text(encoding="utf-8")
        assert 'id="spectrum-canvas" class="a1m-spec"' in player

    def test_wide_a1_classic_layout(self):
        """Classic A1 (heritage / modern / autodelta): media card beside the
        spectrum strip on the 2:1 panel, the canvas never sizing the row."""
        assert re.search(r"@media \(min-aspect-ratio: 2/1\) \{\s*\.a1-media \{ max-width: 60rem; "
                         r"flex-direction: row;", CSS)
        m = re.search(r"\.a1-media > \.a1-eq canvas \{([^}]*)\}", CSS)
        assert m and "flex: 1 1 0;" in m.group(1) and "height: 0 !important" in m.group(1)
        assert "height: auto" not in m.group(1) and "1 1 auto" not in m.group(1)
        assert re.search(r"\.a1-media > \.a1-eq \{[^}]*min-height: 0;", CSS)
        main = (WEB / "js" / "screens" / "main.js").read_text(encoding="utf-8")
        assert main.count('<div class="a1-media">') == 3
        assert "max-w-2xl" not in main
        assert 'class="a1-eq ' in main and 'class="a1-gauge a1-gauge--' in main

    def test_a1_tiles_layout(self):
        """A1 tile board (skin studio): 4 columns, 5 on the 2:1 panel, rows
        share the height (no scroll)."""
        m = re.search(r"\.a1t-grid \{([^}]*)\}", CSS)
        assert m and "repeat(4, minmax(0, 1fr))" in m.group(1) and "repeat(3, minmax(0, 1fr))" in m.group(1)
        assert re.search(r"@media \(min-aspect-ratio: 2/1\) \{[^@]*\.a1t-grid \{ grid-template-columns: "
                         r"repeat\(5, minmax\(0, 1fr\)\); \}", CSS)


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
