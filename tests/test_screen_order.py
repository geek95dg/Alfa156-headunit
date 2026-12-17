"""Kiosk A-screen order and theme state served by the web viewer.

* src/dashboard/screen_order.py — ``display.screen_order`` validation
  (known ids only, first occurrence wins, missing ids appended, never
  raises) and the default: phone (a8) right after Android Auto (a2);
* GET /api/config — ``screen_order`` (validated) and a whitelisted
  ``theme``;
* the data push — ``ui_theme`` (whitelisted), which the kiosk follows so a
  theme changed by another client also reaches it (app.js _syncTheme);
* the app.js / navbar.js / i18n copies of the order stay in step.

The browser side is in tests/js/app_order_theme_smoke.js and
tests/js/kiosk_ui_browser_smoke.js (tests/test_frontend_gestures.py).
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.dashboard import screen_order as so
from src.dashboard.web_viewer import WebViewer, _ui_theme

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "src" / "dashboard" / "web"


def _web(tmp_path, base="bcm_config_test.yaml", local=None):
    from src.core.config import BCMConfig
    local_path = tmp_path / "local.yaml"
    if local is not None:
        local_path.write_text(local, encoding="utf-8")
    cfg = BCMConfig(config_path=str(ROOT / "config" / base), platform_override="x86",
                    local_path=local_path, env={})
    bus = EventBus()
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    return SimpleNamespace(cfg=cfg, viewer=viewer, client=viewer._build_app().test_client())


DEFAULT = ["a1", "a2", "a8", "a3", "a4", "a5", "a6", "a7"]


class TestNormalize:
    def test_default_puts_the_phone_after_android_auto(self):
        assert list(so.DEFAULT_ORDER) == DEFAULT
        assert sorted(so.DEFAULT_ORDER) == sorted(so.SCREEN_IDS)

    @pytest.mark.parametrize("value, expected", [
        (None, DEFAULT),
        ("a1,a2", DEFAULT),                      # not a list
        ({"a1": 1}, DEFAULT),
        (42, DEFAULT),
        ([], DEFAULT),
        (["a3", "a1"], ["a3", "a1", "a2", "a8", "a4", "a5", "a6", "a7"]),
        # unknown ids, non-strings and duplicates dropped; case / spaces ok
        (["A2", " a1 ", "a9", "settings", "init", 3, None, ["a4"], "a2"],
         ["a2", "a1", "a8", "a3", "a4", "a5", "a6", "a7"]),
        (["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"],
         ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"]),   # the old order still works
        (("a8",), ["a8", "a1", "a2", "a3", "a4", "a5", "a6", "a7"]),
    ])
    def test_normalize(self, value, expected):
        assert so.normalize(value) == expected

    def test_every_screen_always_present(self):
        for value in (["a5"] * 10_000, ["x"] * 100, [""], [1.5, True]):
            out = so.normalize(value)
            assert sorted(out) == sorted(so.SCREEN_IDS) and len(out) == 8

    def test_from_config_never_raises(self):
        class Broken:
            def get(self, *_a, **_k):
                raise RuntimeError("boom")
        assert so.screen_order_from_config(Broken()) == DEFAULT
        assert so.screen_order_from_config(None) == DEFAULT


class TestApi:
    def test_get_config_default_order(self, tmp_path):
        body = _web(tmp_path).client.get("/api/config").get_json()
        assert body["screen_order"] == DEFAULT

    def test_car_config_order(self, tmp_path):
        body = _web(tmp_path, base="bcm_config.yaml").client.get("/api/config").get_json()
        assert body["screen_order"] == DEFAULT

    def test_local_yaml_order_is_validated(self, tmp_path):
        web = _web(tmp_path, local="display:\n  screen_order: [a3, bogus, a3, a1]\n")
        body = web.client.get("/api/config").get_json()
        assert body["screen_order"] == ["a3", "a1", "a2", "a8", "a4", "a5", "a6", "a7"]

    def test_screen_order_is_not_writable_through_post(self, tmp_path):
        web = _web(tmp_path)
        res = web.client.post("/api/config", json={"screen_order": ["a8"]})
        assert res.status_code == 200
        assert web.cfg.get(so.CONFIG_KEY) is None

    @pytest.mark.parametrize("stored, served", [
        ("modern", "modern"), ("autodelta", "autodelta"), ("heritage", "heritage"),
        ("neon", "heritage"), ('x" onload="1', "heritage"), (5, "heritage"), (None, "heritage"),
    ])
    def test_theme_is_whitelisted(self, tmp_path, stored, served):
        web = _web(tmp_path)
        web.cfg.set("display.dashboard.theme", stored)
        assert web.client.get("/api/config").get_json()["theme"] == served
        assert web.viewer._get_dashboard_data()["ui_theme"] == served

    def test_push_follows_a_theme_saved_by_another_client(self, tmp_path):
        web = _web(tmp_path)
        assert web.client.post("/api/config", json={"theme": "modern"}).status_code == 200
        assert web.viewer._get_dashboard_data()["ui_theme"] == "modern"
        assert web.client.get("/api/config").get_json()["theme"] == "modern"
        assert web.client.post("/api/config", json={"theme": "autodelta"}).status_code == 200
        assert web.viewer._get_dashboard_data()["ui_theme"] == "autodelta"

    def test_ui_theme_without_config(self):
        assert _ui_theme(None) == "heritage"

    def test_skins_pass_and_map_to_a_base(self):
        """The three newer themes (skins) are valid config values; the
        pygame renderer and every screen without its own skin layout draw
        them with the base palette."""
        from src.dashboard.themes import THEMES, SKIN_BASE, base_theme
        for skin, base in (("cannocchiale", "heritage"), ("studio", "modern"), ("corsa", "autodelta")):
            cfg = SimpleNamespace(get=lambda key, default=None, v=skin: v)
            assert _ui_theme(cfg) == skin
            assert SKIN_BASE[skin] == base and base_theme(skin) == base
        for name in THEMES:
            assert base_theme(name) == name
        assert base_theme("neon") == "heritage"


class TestCopiesInStep:
    """The order is written in three places; they must agree."""

    def test_app_js_default(self):
        app = (WEB / "js" / "app.js").read_text(encoding="utf-8")
        m = re.search(r"const DEFAULT_NAV_ORDER = \[([^\]]+)\];", app)
        assert re.findall(r'"(a\d)"', m.group(1)) == list(so.DEFAULT_ORDER)
        themes = re.search(r"const THEMES = \[([^\]]+)\];", app)
        from src.dashboard.web_viewer import _CONFIG_THEMES
        assert tuple(re.findall(r'"(\w+)"', themes.group(1))) == _CONFIG_THEMES

    def test_navbar_fallback_order(self):
        nav = (WEB / "js" / "components" / "navbar.js").read_text(encoding="utf-8")
        items = nav[nav.index("const NAV_ITEMS = ["):]
        items = items[:items.index("];")]
        assert re.findall(r'screen: "(a\d)"', items) == list(so.DEFAULT_ORDER)

    def test_base_config_lists_the_default(self):
        import yaml
        data = yaml.safe_load((ROOT / "config" / "bcm_config.yaml").read_text(encoding="utf-8"))
        assert data["display"]["screen_order"] == list(so.DEFAULT_ORDER)

    def test_i18n_titles_keep_a_strippable_prefix(self):
        # app.js screenTitle strips "A<n>: " and puts the position in front.
        from src.dashboard.i18n import STRINGS
        for lang, strings in STRINGS.items():
            for sid in so.SCREEN_IDS:
                title = strings.get(f"screen.{sid}")
                assert title, (lang, sid)
                assert re.match(r"^A\d+: \S", title), (lang, sid, title)
