"""Main screen detection and the 7" / 10.1" profiles (src/core/display_profile.py),
the knob panel decision (src/core/knob_panel.py), the Pro Micro FEAT / PANEL
lines that feed it, /api/display and the legacy config/local.yaml paths.

The car runs the 7" 1024x600 panel today and gets the 10.1" 1540x720 one
later: after a ``git pull`` the same code has to run both without edits.
"""

from __future__ import annotations

import configparser
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import display_profile as dp
from src.core import knob_panel as kp
from src.core.event_bus import EventBus
from src.dashboard import ui_scale as us
from src.multimedia import openauto as oa

ROOT = Path(__file__).resolve().parent.parent


class _Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


@pytest.fixture
def drm(tmp_path, monkeypatch):
    """A fake /sys/class/drm: drm(name, status, modes)."""
    root = tmp_path / "drm"
    root.mkdir()
    monkeypatch.setenv("BCM_DRM_ROOT", str(root))
    dp.reset()

    def add(name, status="connected", modes="1024x600\n800x480\n"):
        d = root / f"card1-{name}"
        d.mkdir()
        (d / "status").write_text(status + "\n")
        (d / "modes").write_text(modes)
        dp.reset()
    return add


@pytest.fixture
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "bcm-display.env"
    monkeypatch.setenv("BCM_DISPLAY_STATE", str(path))
    dp.reset()

    def write(text):
        path.write_text(text)
        dp.reset()
        return path
    return write


# ── profiles ──────────────────────────────────────────────────────────────


class TestClassify:
    @pytest.mark.parametrize("size, expected", [
        ((1024, 600), "7"), ((1024, 576), "7"), ((1000, 600), "7"),
        ((1540, 720), "10"), ((1520, 720), "10"), ((1920, 720), "10"), ((1280, 600), "10"),
        ((1280, 800), None), ((1920, 1080), None), ((800, 480), None), ((1280, 720), None),
    ])
    def test_sizes(self, size, expected):
        assert dp.classify(*size) == expected

    @pytest.mark.parametrize("value, expected", [
        ("auto", "auto"), ("7", "7"), ("10", "10"), ("custom", "custom"), (7, "7"),
        (10, "10"), (10.1, "10"), ("10,1", "10"), ("main_10", "10"), ("main_7", "7"),
        (" AUTO ", "auto"), ("", "auto"), (None, "auto"), (True, "auto"), ("12", "auto"),
        ("<b>", "auto"), ([7], "auto"),
    ])
    def test_setting_names(self, value, expected):
        assert dp.normalize_setting(value) == expected

    def test_profiles(self):
        seven, ten = dp.PROFILES["7"], dp.PROFILES["10"]
        assert (seven.size, seven.ui_scale, seven.aa_fit, seven.aa_dpi) == \
            ((1024, 600), 1.0, "stretch", 140)
        assert (ten.size, ten.ui_scale, ten.aa_fit, ten.aa_dpi) == \
            ((1540, 720), 1.1, "widescreen", 160)
        # A 7" default DPI that matches what autoapp always used.
        assert seven.aa_dpi == oa.AA_DEFAULT_DPI


# ── detection sources ───────────────────────────────────────────────────


class TestDetection:
    def test_nothing_detected_is_the_7_inch_default(self):
        info = dp.resolve(_Cfg())
        assert (info["width"], info["height"], info["profile"], info["source"]) == \
            (1024, 600, "7", "default")
        assert info["detected"] is None and info["defaults"]["ui_scale"] == 1.0

    def test_none_config_never_raises(self):
        assert dp.resolve(None)["profile"] == "7"

    def test_drm_preferred_mode(self, drm):
        drm("HDMI-A-1", "disconnected", "")
        drm("HDMI-A-2", "connected", "1540x720\n1024x768\n")
        info = dp.resolve(_Cfg())
        assert (info["width"], info["height"], info["source"], info["profile"]) == \
            (1540, 720, "drm", "10")
        assert info["detected"]["output"] == "HDMI-A-2"

    def test_drm_skips_the_small_screen(self, drm):
        drm("HDMI-A-1", "connected", "1280x480\n")
        drm("HDMI-A-2", "connected", "1024x600\n800x480\n")
        assert dp.panel_size(_Cfg()) == (1024, 600)

    def test_drm_main_output_picks_the_connector(self, drm):
        drm("DP-1", "connected", "1920x1080\n")
        drm("HDMI-A-2", "connected", "1540x720\n")
        assert dp.panel_size(_Cfg()) == (1920, 1080)                 # first by name
        assert dp.panel_size(_Cfg({"display.main_output": "HDMI-2"})) == (1540, 720)

    @pytest.mark.parametrize("modes", ["", "garbage\n", "99999x1\n", "1x1\n"])
    def test_drm_junk_is_not_detected(self, drm, modes):
        drm("HDMI-A-2", "connected", modes)
        assert dp.resolve(_Cfg())["source"] == "default"

    def test_state_file_wins_over_drm(self, drm, state_file):
        drm("HDMI-A-2", "connected", "1024x600\n")
        state_file("MAIN_OUTPUT=HDMI-2\nMAIN_W=1540\nMAIN_H=720\nSOURCE=forced\nPROFILE=10\n")
        info = dp.resolve(_Cfg())
        assert (info["width"], info["source"]) == (1540, "xinitrc")

    @pytest.mark.parametrize("text", [
        "MAIN_W=abc\nMAIN_H=600\n", "MAIN_W=1024\n", "", "MAIN_W=0\nMAIN_H=0\n",
        "MAIN_W=1024\nMAIN_H=99999\n", "x" * 5000,
    ])
    def test_bad_state_file_is_ignored(self, state_file, text):
        state_file(text)
        assert dp.resolve(_Cfg())["source"] == "default"

    def test_missing_state_file(self, state_file):
        assert dp.read_state_file() is None

    def test_state_file_from_an_earlier_boot_is_ignored(self, state_file):
        path = state_file("MAIN_W=1540\nMAIN_H=720\n")
        boot = dp._boot_time()
        if boot is None:
            pytest.skip("no /proc/uptime")
        old = boot - 3600
        os.utime(path, (old, old))
        assert dp.read_state_file() is None

    def test_boot_id_beats_the_wall_clock(self, state_file, tmp_path, monkeypatch):
        """timesync may move the clock by hours after X started: a file of
        THIS boot (same BOOT_ID) still counts, one of another boot not."""
        boot_file = tmp_path / "boot_id"
        boot_file.write_text("aaaa-1111\n")
        monkeypatch.setenv("BCM_BOOT_ID_FILE", str(boot_file))
        path = state_file("MAIN_W=1540\nMAIN_H=720\nBOOT_ID=aaaa-1111\n")
        os.utime(path, (1, 1))                     # "older than the boot"
        assert dp.read_state_file()["width"] == 1540
        state_file("MAIN_W=1540\nMAIN_H=720\nBOOT_ID=bbbb-2222\n")
        assert dp.read_state_file() is None

    def test_kiosk_report_wins(self, drm, state_file):
        drm("HDMI-A-2", "connected", "1540x720\n")
        state_file("MAIN_W=1540\nMAIN_H=720\n")
        assert dp.report_viewport(1024, 600) == (1024, 600)
        info = dp.resolve(_Cfg())
        assert (info["width"], info["source"], info["profile"]) == (1024, "kiosk", "7")

    def test_kiosk_report_device_pixel_ratio(self):
        assert dp.report_viewport(770, 360, 2) == (1540, 720)
        assert dp.panel_size(_Cfg()) == (1540, 720)

    @pytest.mark.parametrize("w, h, dpr", [
        (0, 600, 1), (1024, "x", 1), (True, 600, 1), (1024, 600, 0), (1024, 600, "a"),
        (1024, 600, 9), (100000, 600, 1), (None, None, 1), (1024, 600, True),
    ])
    def test_bad_kiosk_report_is_refused(self, w, h, dpr):
        assert dp.report_viewport(w, h, dpr) is None
        assert dp.kiosk_report() is None

    def test_cache_and_reset(self, drm):
        drm("HDMI-A-2", "connected", "1024x600\n")
        assert dp.panel_size(_Cfg()) == (1024, 600)
        # Changed on disk: the cache keeps the old value for CACHE_S.
        (Path(os.environ["BCM_DRM_ROOT"]) / "card1-HDMI-A-2" / "modes").write_text("1540x720\n")
        assert dp.panel_size(_Cfg()) == (1024, 600)
        dp.reset()
        assert dp.panel_size(_Cfg()) == (1540, 720)


# ── profile setting, explicit size, legacy local.yaml ───────────────────


class TestResolve:
    def test_legacy_7_inch_size_does_not_hold_back_the_10_inch(self, drm):
        """The old "7\" workaround" (1024x600 in local.yaml) must not keep
        the 7\" profile after the swap to the 10.1\" panel."""
        drm("HDMI-A-2", "connected", "1540x720\n")
        cfg = _Cfg({"display.dashboard.width": 1024, "display.dashboard.height": 600})
        info = dp.resolve(cfg)
        assert (info["width"], info["source"], info["profile"], info["explicit"],
                info["explicit_ignored"]) == (1540, "drm", "10", True, True)

    def test_legacy_nominal_size_is_ignored_even_on_the_same_panel(self):
        dp.report_viewport(1024, 600)
        cfg = _Cfg({"display.dashboard.width": 1540, "display.dashboard.height": 720})
        info = dp.resolve(cfg)
        assert (info["width"], info["profile"], info["source"]) == (1024, "7", "kiosk")

    def test_legacy_size_wins_when_nothing_is_detected(self, monkeypatch, tmp_path):
        monkeypatch.setenv("BCM_DISPLAY_STATE", str(tmp_path / "none"))
        monkeypatch.setenv("BCM_DRM_ROOT", str(tmp_path / "nodrm"))
        dp.reset()
        cfg = _Cfg({"display.dashboard.width": 1540, "display.dashboard.height": 720})
        info = dp.resolve(cfg)
        assert (info["width"], info["source"], info["explicit_ignored"]) == \
            (1540, "config", False)

    def test_legacy_odd_size_of_the_same_class_wins(self):
        dp.report_viewport(1540, 720)
        cfg = _Cfg({"display.dashboard.width": 1520, "display.dashboard.height": 720})
        info = dp.resolve(cfg)
        assert (info["width"], info["source"], info["profile"]) == (1520, "config", "10")
        dp.report_viewport(1024, 600)                # another class: ignored
        assert dp.resolve(cfg)["width"] == 1024

    def test_multimedia_size_wins_over_dashboard(self):
        cfg = _Cfg({"display.dashboard.width": 1024, "display.dashboard.height": 600,
                    "display.multimedia.width": 1540, "display.multimedia.height": 720})
        assert dp.panel_size(cfg) == (1540, 720)

    def test_half_an_explicit_size_is_not_explicit(self, drm):
        drm("HDMI-A-2", "connected", "1540x720\n")
        assert dp.resolve(_Cfg({"display.dashboard.width": 1024}))["source"] == "drm"

    def test_forced_10_on_a_7_inch_detection(self):
        dp.report_viewport(1024, 600)
        info = dp.resolve(_Cfg({"display.profile": "10"}))
        assert (info["width"], info["height"], info["profile"], info["source"]) == \
            (1540, 720, "10", "profile")
        assert info["defaults"] == {"ui_scale": 1.1, "aa_fit": "widescreen", "aa_dpi": 160}

    def test_forced_profile_keeps_a_detected_size_of_the_same_class(self):
        dp.report_viewport(1520, 720)
        info = dp.resolve(_Cfg({"display.profile": "10"}))
        assert (info["width"], info["source"]) == (1520, "kiosk")

    def test_forced_profile_ignores_legacy_size(self):
        cfg = _Cfg({"display.profile": "7", "display.dashboard.width": 1540,
                    "display.dashboard.height": 720})
        assert dp.panel_size(cfg) == (1024, 600)

    def test_custom(self):
        cfg = _Cfg({"display.profile": "custom", "display.dashboard.width": 1280,
                    "display.dashboard.height": 800})
        info = dp.resolve(cfg)
        assert (info["width"], info["height"], info["profile"]) == (1280, 800, "custom")
        assert info["defaults"] == {"ui_scale": 1.0, "aa_fit": "stretch", "aa_dpi": 140}
        # custom without a size: the detected one.
        dp.report_viewport(1920, 720)
        info = dp.resolve(_Cfg({"display.profile": "custom"}))
        assert (info["width"], info["profile"], info["defaults"]["aa_fit"]) == \
            (1920, "custom", "widescreen")

    def test_bench_monitor_is_custom(self):
        dp.report_viewport(1920, 1080)
        info = dp.resolve(_Cfg())
        assert info["profile"] == "custom" and info["defaults"]["aa_fit"] == "stretch"



class TestDerivedValues:
    """What the profile changes: the AA picture and the interface scale."""

    @staticmethod
    def _ini(tmp_path, cfg):
        oa._create_openauto_config(str(tmp_path), app_config=cfg, mic_available=False)
        parser = configparser.ConfigParser(strict=False, interpolation=None)
        parser.optionxform = str
        parser.read_string((tmp_path / "openauto.ini").read_text().split("\n", 1)[1])
        return dict(parser["Video"])

    @staticmethod
    def _pre_1540_config():
        """config/bcm_config.yaml's display / multimedia keys as they were
        before the 10.1" work (git 59a979b^): 1024x600, no aa_fit, no
        aa_dpi, no ui_scale, 720p."""
        return _Cfg({"display.dashboard.width": 1024, "display.dashboard.height": 600,
                     "display.multimedia.width": 1024, "display.multimedia.height": 600,
                     "multimedia.aa_resolution": "720p"})

    @pytest.mark.parametrize("how", ["kiosk", "drm", "nothing", "forced"])
    def test_7_inch_aa_equals_the_pre_1540_behaviour(self, tmp_path, drm, how):
        if how == "kiosk":
            dp.report_viewport(1024, 600)
        elif how == "drm":
            drm("HDMI-A-2", "connected", "1024x600\n")
        cfg = _Cfg({"multimedia.aa_resolution": "720p"})
        old = oa.aa_geometry(self._pre_1540_config())     # as on the 7" car
        (tmp_path / "old").mkdir()
        b = self._ini(tmp_path / "old", self._pre_1540_config())
        if how == "forced":
            dp.report_viewport(1540, 720)
            cfg["display.profile"] = "7"
        geo = oa.aa_geometry(cfg)
        assert geo == old
        assert geo["fit"] == "stretch" and geo["canvas"] == (1024, 600)
        assert geo["dpi"] == 140 and geo["margin"] == (0, 0) and geo["resolution"] == 2
        (tmp_path / "new").mkdir()
        a = self._ini(tmp_path / "new", cfg)
        assert a == b
        # The literal values the pre-1540 openauto.ini had (ScreenDPI=140,
        # margins 0, Resolution 2 = 720p).
        assert (a["Resolution"], a["ScreenDPI"], a["MarginWidth"], a["MarginHeight"]) == \
            ("2", "140", "0", "0")
        assert oa.aa_settings(cfg) == {"fit": "stretch", "resolution": "720p", "dpi": 140}
        assert us.ui_scale_from_config(cfg) == 1.0

    def test_10_inch_defaults(self):
        dp.report_viewport(1540, 720)
        cfg = _Cfg({"multimedia.aa_resolution": "720p"})
        geo = oa.aa_geometry(cfg)
        assert geo["fit"] == "widescreen" and geo["margin"] == (0, 122)
        assert geo["dpi"] == 160 and geo["panel"] == (1540, 720)
        assert us.ui_scale_from_config(cfg) == 1.1

    def test_owner_values_win_on_either_screen(self):
        cfg = _Cfg({"multimedia.aa_fit": "widescreen", "multimedia.aa_dpi": 180,
                    "display.dashboard.ui_scale": 1.25})
        for size in ((1024, 600), (1540, 720)):
            dp.reset()
            dp.report_viewport(*size)
            geo = oa.aa_geometry(cfg)
            assert geo["fit"] == "widescreen" and geo["dpi_setting"] == 180
            assert us.ui_scale_from_config(cfg) == 1.25

    def test_7_inch_widescreen_margins_when_asked(self):
        dp.report_viewport(1024, 600)
        geo = oa.aa_geometry(_Cfg({"multimedia.aa_fit": "widescreen"}))
        assert geo["margin"] == (50, 0)      # nearly 16:9: a thin width margin

    def test_profile_switch_needs_an_aa_restart(self):
        dp.report_viewport(1024, 600)
        cfg = _Cfg({"multimedia.aa_resolution": "720p"})
        running = oa.aa_geometry(cfg)
        assert oa.aa_geometry_differs(running, cfg) is False
        dp.report_viewport(1540, 720)
        assert oa.aa_geometry_differs(running, cfg) is True


# ── config: unset (Settings → "Przywróć domyślne") ──────────────────────


class TestConfigUnset:
    def _cfg(self, tmp_path, local):
        from src.core.config import BCMConfig
        path = tmp_path / "local.yaml"
        path.write_text(local, encoding="utf-8")
        return BCMConfig(config_path=str(ROOT / "config" / "bcm_config.yaml"),
                         platform_override="x86", local_path=path, env={}), path

    def test_legacy_local_yaml_keeps_working(self, tmp_path):
        """A car local.yaml with the old manual 7" workaround: on the 7"
        it is exactly the 7" profile; after the swap to the 10.1" its
        1024x600 no longer holds the profile back (owner-chosen ui_scale /
        aa_fit / aa_dpi still win — "Przywróć domyślne" removes them)."""
        cfg, _ = self._cfg(tmp_path, "display:\n  dashboard:\n    width: 1024\n    height: 600\n"
                                     "multimedia:\n  aa_dpi: 140\n")
        dp.report_viewport(1024, 600)                 # the 7" today
        info = dp.resolve(cfg)
        assert (info["width"], info["profile"]) == (1024, "7")
        assert oa.aa_geometry(cfg)["canvas"] == (1024, 600)
        dp.report_viewport(1540, 720)                 # the 10.1" later
        info = dp.resolve(cfg)
        assert (info["width"], info["source"], info["profile"]) == (1540, "kiosk", "10")
        geo = oa.aa_geometry(cfg)
        assert geo["fit"] == "widescreen" and geo["dpi"] == 140

    def test_unset_removes_from_local_yaml(self, tmp_path):
        cfg, path = self._cfg(tmp_path, "display:\n  dashboard:\n    width: 1540\n"
                                        "    height: 720\n    ui_scale: 1.25\n")
        assert cfg.unset("display.dashboard.width") is True
        assert cfg.unset("display.dashboard.width") is False          # already gone
        assert cfg.unset("no.such.key") is False
        cfg.unset("display.dashboard.height")
        cfg.unset("display.dashboard.ui_scale")
        assert cfg.save() is True
        text = path.read_text(encoding="utf-8")
        assert "width" not in text and "ui_scale" not in text
        # A base key comes back with the base value.
        cfg.set("display.dashboard.theme", "modern")
        assert cfg.unset("display.dashboard.theme") is True
        assert cfg.get("display.dashboard.theme") == "autodelta"


# ── /api/display ──────────────────────────────────────────────────────────


def _web(tmp_path, local=None, base="bcm_config.yaml"):
    from src.core.config import BCMConfig
    from src.dashboard.web_viewer import WebViewer
    path = tmp_path / "local.yaml"
    if local is not None:
        path.write_text(local, encoding="utf-8")
    cfg = BCMConfig(config_path=str(ROOT / "config" / base), platform_override="x86",
                    local_path=path, env={})
    bus = EventBus()
    events = []
    for topic in ("config.changed",):
        bus.subscribe(topic, lambda t, v, _ts: events.append((t, v)))
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    return SimpleNamespace(cfg=cfg, local=path, bus=bus, events=events, viewer=viewer,
                           client=viewer._build_app().test_client())


class TestDisplayApi:
    def test_get_on_the_7_inch(self, tmp_path):
        web = _web(tmp_path)
        body = web.client.get("/api/display").get_json()
        assert body["setting"] == "auto" and body["profile"] == "7"
        assert (body["width"], body["height"], body["source"]) == (1024, 600, "default")
        assert body["ui_scale"] == 1.0 and body["ui_scale_auto"] is True
        assert body["knob_panel"] is False and body["knob_panel_reason"] == "no_promicro"
        assert web.client.get("/api/config").get_json()["display"] == body

    def test_viewport_report_from_the_kiosk(self, tmp_path):
        web = _web(tmp_path)
        res = web.client.post("/api/display/viewport",
                              json={"width": 1540, "height": 720, "dpr": 1})
        body = res.get_json()
        assert res.status_code == 200 and body["ok"] is True
        assert body["display"]["profile"] == "10" and body["display"]["source"] == "kiosk"
        assert body["display"]["ui_scale"] == 1.1
        # Memory only: nothing published (the kiosk has the answer already).
        assert web.events == []
        # Never written to local.yaml.
        assert not web.local.exists()
        # The page is served with the 10.1" scale now.
        assert 'data-ui-scale="1.1"' in web.client.get("/").get_data(as_text=True)

    @pytest.mark.parametrize("environ, headers", [
        ({"REMOTE_ADDR": "10.0.0.5"}, {}),
        ({}, {"Origin": "http://evil.example"}),
        ({}, {"Host": "evil.example"}),
    ])
    def test_viewport_only_from_the_kiosk(self, tmp_path, environ, headers):
        web = _web(tmp_path, local="dashboard:\n  remote_access: full\n")
        res = web.client.post("/api/display/viewport", json={"width": 1540, "height": 720},
                              environ_base=environ, headers=headers)
        assert res.status_code == 403
        assert dp.kiosk_report() is None

    @pytest.mark.parametrize("body", [
        {"width": 0, "height": 600}, {"width": "1024", "height": "x"}, [], "x",
        {"width": 1024, "height": 600, "dpr": 50},
    ])
    def test_viewport_junk_is_400(self, tmp_path, body):
        web = _web(tmp_path)
        assert web.client.post("/api/display/viewport", json=body).status_code == 400
        assert dp.kiosk_report() is None

    def test_force_profile_saves_and_notifies(self, tmp_path):
        web = _web(tmp_path)
        res = web.client.post("/api/display", json={"profile": "10"})
        body = res.get_json()
        assert res.status_code == 200 and body["ok"] and body["persisted"] is True
        assert body["display"]["setting"] == "10" and body["display"]["source"] == "profile"
        assert body["aa_settings"]["fit"] == "widescreen" and body["aa_settings"]["dpi"] == 160
        assert "profile: '10'" in web.local.read_text(encoding="utf-8")
        assert ("config.changed", {"ui_scale": 1.1, "display_profile": "10"}) in web.events
        # Back to automatic.
        web.client.post("/api/display", json={"profile": "auto"})
        assert web.cfg.get("display.profile") == "auto"
        assert "profile" not in web.local.read_text(encoding="utf-8")

    def test_reset_removes_owner_values_and_legacy_size(self, tmp_path):
        web = _web(tmp_path, local="display:\n  dashboard:\n    width: 1540\n    height: 720\n"
                                   "    ui_scale: 1.25\n    theme: modern\n"
                                   "multimedia:\n  aa_fit: widescreen\n  aa_dpi: 180\n")
        before = web.client.get("/api/display").get_json()
        assert before["explicit"] is True and before["profile"] == "10"
        res = web.client.post("/api/display", json={"profile": "auto", "reset": True})
        body = res.get_json()
        assert set(body["removed"]) == {"display.dashboard.width", "display.dashboard.height",
                                        "display.dashboard.ui_scale", "multimedia.aa_fit",
                                        "multimedia.aa_dpi"}
        assert body["display"]["profile"] == "7" and body["display"]["explicit"] is False
        assert body["display"]["ui_scale_auto"] is True
        text = web.local.read_text(encoding="utf-8")
        assert "theme: modern" in text                                 # untouched
        for gone in ("width", "ui_scale", "aa_fit", "aa_dpi"):
            assert gone not in text

    @pytest.mark.parametrize("body", [
        {"profile": "12"}, {"profile": 10}, {}, {"profile": "auto", "reset": "yes"}, [],
    ])
    def test_bad_body_is_400_and_saves_nothing(self, tmp_path, body):
        web = _web(tmp_path)
        assert web.client.post("/api/display", json=body).status_code == 400
        assert not web.local.exists()

    def test_live_payload_has_the_knob_panel(self, tmp_path):
        web = _web(tmp_path)
        assert web.viewer._get_dashboard_data()["knob_panel"] is False
        web.bus.publish(kp.TOPIC_FEATURES, ["SWC", "PANEL"])
        assert web.viewer._get_dashboard_data()["knob_panel"] is False   # 7", no press
        web.bus.publish(kp.TOPIC_PANEL_SEEN, True)
        assert web.viewer._get_dashboard_data()["knob_panel"] is True


# ── knob panel ─────────────────────────────────────────────────────────────


class TestKnobPanel:
    def _bus(self, features=None, seen=None):
        bus = EventBus()
        if features is not None:
            bus.publish(kp.TOPIC_FEATURES, features)
        if seen is not None:
            bus.publish(kp.TOPIC_PANEL_SEEN, seen)
        return bus

    @pytest.mark.parametrize("features, seen, profile, present, reason", [
        (None, None, "10", False, "no_promicro"),           # no Pro Micro at all
        (["SWC", "LUX"], True, "10", False, "no_feature"),  # firmware without the panel
        (["SWC", "PANEL"], None, "7", False, "not_seen"),   # 7" car, default firmware
        (["SWC", "PANEL"], None, "custom", False, "not_seen"),
        (["SWC", "PANEL"], None, "10", True, "screen_10"),  # comes with the 10.1"
        (["SWC", "PANEL"], True, "7", True, "pressed"),     # a panel key was pressed
    ])
    def test_auto(self, features, seen, profile, present, reason):
        st = kp.state(_Cfg(), self._bus(features, seen), profile)
        assert (st["present"], st["reason"]) == (present, reason)

    @pytest.mark.parametrize("value, setting, present", [
        (True, "true", True), ("true", "true", True), ("tak", "true", True),
        (False, "false", False), ("off", "false", False), ("auto", "auto", False),
        ("junk", "auto", False), (None, "auto", False),
    ])
    def test_override(self, value, setting, present):
        cfg = _Cfg({"arduino.promicro.panel": value})
        st = kp.state(cfg, self._bus(["PANEL"], None), "7")
        assert st["setting"] == setting and st["present"] is present
        # false wins over a press, true without any Pro Micro.
        if setting == "false":
            assert kp.state(cfg, self._bus(["PANEL"], True), "10")["present"] is False
        if setting == "true":
            assert kp.state(cfg, self._bus(), None)["present"] is True

    def test_never_raises(self):
        class Broken:
            def get(self, *_a, **_k):
                raise RuntimeError("boom")

            def get_last(self, *_a):
                raise RuntimeError("boom")
        assert kp.state(Broken(), Broken(), "10")["present"] is False
        assert kp.features(EventBus()) is None


class TestProMicroFeatures:
    def _listener(self):
        from src.input.promicro_serial import ProMicroSerialListener
        bus = EventBus()
        got = []
        for topic in (kp.TOPIC_FEATURES, kp.TOPIC_PANEL_SEEN):
            bus.subscribe(topic, lambda t, v, _ts: got.append((t, v)))
        return ProMicroSerialListener(bus, None, port="/dev/null"), got

    def test_feat_line(self):
        lst, got = self._listener()
        lst.parse_line("FEAT: SWC PANEL STALK OSD(SWAP) LUX GAUGES")
        assert got == [(kp.TOPIC_FEATURES, ["SWC", "PANEL", "STALK", "OSD", "OSD_SWAP",
                                          "LUX", "GAUGES"])]

    @pytest.mark.parametrize("line", ["FEAT:", "FEAT: <script>", "FEAT: PANELX"])
    def test_bad_feat_line_publishes_nothing(self, line):
        lst, got = self._listener()
        lst.parse_line(line)
        assert got == []

    def test_panel_press_once(self):
        lst, got = self._listener()
        lst.parse_line("PANEL (A6): progi z kalibracji EEPROM")   # boot text: no
        lst.parse_line("PANEL: 3 przyciski bez progu")             # calibration text: no
        assert got == []
        lst.parse_line("PANEL: VOL+")
        lst.parse_line("PANEL: PLAY (dlugo) -> SLEEP")
        assert got == [(kp.TOPIC_PANEL_SEEN, True)]

    def test_ver_is_asked_on_connect(self):
        from tests.test_promicro_serial import _run_reader
        _got, written = _run_reader([b"FEAT: SWC PANEL\n"], topics=(kp.TOPIC_FEATURES,))
        assert written[:2] == [b"LUX?\n", b"VER?\n"]
        assert _got == [(kp.TOPIC_FEATURES, ["SWC", "PANEL"])]


def test_state_file_age_check_tolerates_no_proc(monkeypatch, state_file):
    state_file("MAIN_W=1024\nMAIN_H=600\n")
    monkeypatch.setattr(dp, "_boot_time", lambda: None)
    assert dp.read_state_file()["width"] == 1024
