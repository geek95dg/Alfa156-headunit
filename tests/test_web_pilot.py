"""Pilot WWW (src/dashboard/web_pilot.py): pairing, virtual input, routes."""

import json
import os
import stat
import struct
from types import SimpleNamespace

import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.dashboard import web_pilot as wp
from src.dashboard import web_viewer as wv
from src.dashboard.web_viewer import WebViewer
from src.input.action_dispatch import KEYBOARD_MAP, TOPIC_REMOTE_KEYNAME


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _pairing(tmp_path, clock=None, pins=None):
    pins = iter(pins or ["123456"] * 50)
    return wp.PilotPairing(str(tmp_path / "devs.json"), clock=clock or Clock(),
                           pin_factory=lambda: next(pins))


# ── keyboard mapping ─────────────────────────────────────────────────────
class TestCharToKeys:
    def test_ascii(self):
        assert wp.char_to_keys("a") == (30,)
        assert wp.char_to_keys("A") == (wp.KEY_LEFTSHIFT, 30)
        assert wp.char_to_keys("1") == (2,)
        assert wp.char_to_keys("!") == (wp.KEY_LEFTSHIFT, 2)
        assert wp.char_to_keys(" ") == (57,)
        assert wp.char_to_keys("/") == (53,)

    def test_polish_only_on_pl_layout(self):
        assert wp.char_to_keys("ą", "pl") == (wp.KEY_RIGHTALT, 30)
        assert wp.char_to_keys("Ż", "pl") == (wp.KEY_RIGHTALT, wp.KEY_LEFTSHIFT, 44)
        assert wp.char_to_keys("ź", "pl") == (wp.KEY_RIGHTALT, 45)
        assert wp.char_to_keys("ą", "us") is None

    def test_untypable(self):
        for ch in ("€", "😀", "", "ab", None, 5):
            assert wp.char_to_keys(ch) is None

    def test_every_key_is_declared_on_the_device(self):
        declared = set(wp._all_keycodes())
        for ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" \
                  " -=[];'`\\,./!@#$%^&*()_+{}:\"~|<>?ąćęłńóśźżĄĆĘŁŃÓŚŹŻ\n\t":
            keys = wp.char_to_keys(ch, "pl")
            assert keys is not None, ch
            assert set(keys) <= declared, ch


# ── pairing ──────────────────────────────────────────────────────────────
class TestPairing:
    def test_full_flow_and_persistence(self, tmp_path):
        p = _pairing(tmp_path)
        assert p.kiosk_pin() is None
        assert p.start() == {"ok": True, "ttl": int(wp.PIN_TTL_S)}
        assert p.kiosk_pin()["pin"] == "123456"
        out = p.pair("123456", "Mój\nIPhone")
        assert out["ok"] and len(out["token"]) >= 40
        assert p.verify(out["token"]) == out["id"]
        assert p.verify("x" * 43) is None
        assert p.kiosk_pin() is None                  # one use only
        assert p.pair("123456")["error"] == "no_pin"
        # stored: hash only, 0600
        path = tmp_path / "devs.json"
        raw = json.loads(path.read_text())
        assert out["token"] not in path.read_text()
        assert raw["devices"][0]["hash"] == wp.hash_token(out["token"])
        assert raw["devices"][0]["name"] == "Mój IPhone"
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        # survives a restart
        assert wp.PilotPairing(str(path)).verify(out["token"]) == out["id"]

    def test_summary_never_contains_the_pin(self, tmp_path):
        p = _pairing(tmp_path)
        p.start()
        s = p.summary()
        assert s["pairing"] is True and s["devices"] == 0
        assert "123456" not in json.dumps(s)

    def test_pin_expires(self, tmp_path):
        clock = Clock()
        p = _pairing(tmp_path, clock)
        p.start()
        clock.t += wp.PIN_TTL_S + 1
        assert p.kiosk_pin() is None
        assert p.pair("123456")["error"] == "no_pin"

    def test_start_rate_limited(self, tmp_path):
        clock = Clock()
        p = _pairing(tmp_path, clock)
        assert p.start()["ok"]
        out = p.start()
        assert out["error"] == "wait" and out["retry_after"] > 0
        clock.t += wp.PIN_START_INTERVAL_S
        assert p.start()["ok"]

    def test_wrong_pins_burn_and_lock(self, tmp_path):
        clock = Clock()
        p = _pairing(tmp_path, clock)
        for burnt in range(wp.LOCKOUT_AFTER_BURNT):
            clock.t += wp.PIN_START_INTERVAL_S
            assert p.start()["ok"]
            for i in range(wp.PIN_MAX_ATTEMPTS - 1):
                out = p.pair("000000")
                assert out == {"ok": False, "error": "bad_pin",
                               "attempts_left": wp.PIN_MAX_ATTEMPTS - 1 - i}
            last = p.pair("000000")
            if burnt < wp.LOCKOUT_AFTER_BURNT - 1:
                assert last["error"] == "no_pin"
                # the burnt PIN no longer works even if right
                assert p.pair("123456")["error"] == "no_pin"
            else:
                assert last["error"] == "locked"
        clock.t += wp.PIN_START_INTERVAL_S
        assert p.start()["error"] == "locked"
        assert p.summary()["locked"] is True
        clock.t += wp.LOCKOUT_S
        assert p.start()["ok"]
        assert p.pair("123456")["ok"]

    def test_new_pin_does_not_reset_the_lockout(self, tmp_path):
        """4 guesses, a new PIN, 4 guesses… must still end in the lockout."""
        clock = Clock()
        p = _pairing(tmp_path, clock)
        guesses, last = 0, {}
        while last.get("error") != "locked" and guesses < 100:
            clock.t += wp.PIN_START_INTERVAL_S
            assert p.start()["ok"]
            for _ in range(wp.PIN_MAX_ATTEMPTS - 1):
                last = p.pair("000000")
                guesses += 1
                if last["error"] == "locked":
                    break
        assert guesses == wp.LOCKOUT_AFTER_BURNT * wp.PIN_MAX_ATTEMPTS
        assert p.kiosk_pin() is None

    def test_right_pin_resets_burnt_counter(self, tmp_path):
        clock = Clock()
        p = _pairing(tmp_path, clock)
        for _ in range(wp.LOCKOUT_AFTER_BURNT - 1):
            clock.t += wp.PIN_START_INTERVAL_S
            p.start()
            for _ in range(wp.PIN_MAX_ATTEMPTS):
                p.pair("000000")
        clock.t += wp.PIN_START_INTERVAL_S
        p.start()
        assert p.pair("123456")["ok"]
        clock.t += wp.PIN_START_INTERVAL_S
        p.start()
        for _ in range(wp.PIN_MAX_ATTEMPTS):
            last = p.pair("000000")
        assert last["error"] == "no_pin"          # not locked

    def test_forget_and_forget_all(self, tmp_path):
        clock = Clock()
        p = _pairing(tmp_path, clock)
        tokens = []
        for _ in range(3):
            clock.t += wp.PIN_START_INTERVAL_S
            p.start()
            tokens.append(p.pair("123456"))
        assert p.forget(tokens[0]["id"]) is True
        assert p.verify(tokens[0]["token"]) is None
        assert p.verify(tokens[1]["token"]) == tokens[1]["id"]
        assert p.forget_all() == 2
        assert p.verify(tokens[1]["token"]) is None
        assert wp.PilotPairing(str(tmp_path / "devs.json")).summary()["devices"] == 0

    def test_device_limit_drops_oldest(self, tmp_path):
        clock = Clock()
        p = _pairing(tmp_path, clock)
        tokens = []
        for _ in range(wp.MAX_DEVICES + 1):
            clock.t += wp.PIN_START_INTERVAL_S
            p.start()
            tokens.append(p.pair("123456")["token"])
        assert p.verify(tokens[0]) is None
        assert p.verify(tokens[-1]) is not None
        assert p.summary()["devices"] == wp.MAX_DEVICES

    @pytest.mark.parametrize("content", ["not json", "[]", '{"devices": [1, {"id": "a"}]}',
                                         '{"devices": [{"id": "a", "hash": "zz"}]}'])
    def test_malformed_file_is_not_fatal(self, tmp_path, content):
        path = tmp_path / "devs.json"
        path.write_text(content)
        assert wp.PilotPairing(str(path)).summary()["devices"] == 0

    def test_non_string_pin(self, tmp_path):
        p = _pairing(tmp_path)
        p.start()
        assert p.pair(123456)["error"] == "bad_pin"
        assert p.pair(None)["error"] == "bad_pin"


# ── uinput ───────────────────────────────────────────────────────────────
class FakeUinput:
    def __init__(self, fail_open=False):
        self.fail_open = fail_open
        self.ioctls = []
        self.writes = []
        self.closed = []

    def open(self, path, flags):
        if self.fail_open:
            raise PermissionError(13, "denied")
        return 7

    def ioctl(self, fd, req, arg=0):
        self.ioctls.append((req, arg))

    def write(self, fd, data):
        self.writes.append(bytes(data))
        return len(data)

    def close(self, fd):
        self.closed.append(fd)

    def events(self):
        """Every input_event written after the setup block."""
        out = []
        for chunk in self.writes[1:]:
            for i in range(0, len(chunk), wp._INPUT_EVENT.size):
                _, _, t, c, v = wp._INPUT_EVENT.unpack(chunk[i:i + wp._INPUT_EVENT.size])
                out.append((t, c, v))
        return out


def _vinput(fake):
    return wp.VirtualInput(opener=fake.open, ioctl=fake.ioctl, writer=fake.write,
                           closer=fake.close)


class TestVirtualInput:
    def test_creation_sequence(self):
        fake = FakeUinput()
        vi = _vinput(fake)
        assert vi.ensure() and vi.available
        reqs = [r for r, _ in fake.ioctls]
        assert reqs[-1] == wp.UI_DEV_CREATE
        assert (wp.UI_SET_RELBIT, wp.REL_X) in fake.ioctls
        assert (wp.UI_SET_KEYBIT, wp.BTN_LEFT) in fake.ioctls
        name = fake.writes[0][:80].rstrip(b"\0")
        assert name == wp.UINPUT_NAME and len(fake.writes[0]) == wp._UINPUT_USER_DEV.size
        assert vi.ensure()
        assert reqs.count(wp.UI_DEV_CREATE) == 1       # created once

    def test_name_is_not_taken_for_arduino_or_bt_remote(self):
        from src.input.arduino_hid import ARDUINO_DEVICE_NAME_PATTERNS
        from src.input.bt_remote import BT_REMOTE_PATTERNS
        name = wp.UINPUT_NAME.decode().lower()
        assert not any(p.lower() in name for p in ARDUINO_DEVICE_NAME_PATTERNS)
        assert not any(p in name for p in BT_REMOTE_PATTERNS)

    def test_events(self):
        fake = FakeUinput()
        vi = _vinput(fake)
        vi.move(5, -3)
        vi.wheel(-2)
        vi.click(wp.BTN_RIGHT)
        vi.tap((wp.KEY_LEFTSHIFT, 30))
        syn = (wp.EV_SYN, wp.SYN_REPORT, 0)
        assert fake.events() == [
            (wp.EV_REL, wp.REL_X, 5), (wp.EV_REL, wp.REL_Y, -3), syn,
            (wp.EV_REL, wp.REL_WHEEL, -2), syn,
            (wp.EV_KEY, wp.BTN_RIGHT, 1), syn, (wp.EV_KEY, wp.BTN_RIGHT, 0), syn,
            (wp.EV_KEY, wp.KEY_LEFTSHIFT, 1), (wp.EV_KEY, 30, 1), syn,
            (wp.EV_KEY, 30, 0), (wp.EV_KEY, wp.KEY_LEFTSHIFT, 0), syn,
        ]

    def test_no_uinput_fails_once_and_quietly(self):
        fake = FakeUinput(fail_open=True)
        vi = _vinput(fake)
        assert vi.ensure() is False
        assert vi.move(1, 1) is False
        assert fake.writes == []

    def test_struct_sizes(self):
        assert wp._UINPUT_USER_DEV.size == 1116
        if struct.calcsize("l") == 8:
            assert wp._INPUT_EVENT.size == 24


# ── session messages ─────────────────────────────────────────────────────
@pytest.fixture
def session(tmp_path):
    p = _pairing(tmp_path)
    p.start()
    token = p.pair("123456")["token"]
    fake = FakeUinput()
    published = []
    s = wp.PilotSession(p, token, _vinput(fake), lambda t, v: published.append((t, v)),
                        remote_topic=TOPIC_REMOTE_KEYNAME)
    return SimpleNamespace(s=s, fake=fake, published=published, pairing=p)


def _send(ns, **msg):
    return ns.s.handle(json.dumps(msg))


class TestSession:
    def test_actions_go_to_the_remote_keyname_topic(self, session):
        assert _send(session, t="a", a="vol_up") is None
        assert _send(session, t="a", a="screen_next") is None
        assert session.published == [(TOPIC_REMOTE_KEYNAME, "+"), (TOPIC_REMOTE_KEYNAME, "f14")]

    def test_every_action_maps_to_a_known_key(self):
        for name, key in wp.ACTIONS.items():
            assert key in KEYBOARD_MAP, name

    def test_power_and_sleep_are_not_actions(self, session):
        assert "f10" not in wp.ACTIONS.values() and "f13" not in wp.ACTIONS.values()
        assert _send(session, t="a", a="power") == {"t": "err", "e": "action"}
        assert _send(session, t="a", a=["vol_up"]) == {"t": "err", "e": "action"}
        assert session.published == []

    def test_move_is_clamped(self, session):
        _send(session, t="m", dx=10_000, dy=-10_000)
        _send(session, t="m", dx=float("nan"), dy=True)
        evs = [e for e in session.fake.events() if e[0] == wp.EV_REL]
        assert evs == [(wp.EV_REL, wp.REL_X, wp.MAX_MOVE_PX),
                       (wp.EV_REL, wp.REL_Y, -wp.MAX_MOVE_PX)]

    def test_text_and_skipped(self, session):
        assert _send(session, t="txt", s="Ab") is None
        assert _send(session, t="txt", s="a€") == {"t": "typed", "skipped": 1}
        assert _send(session, t="txt", s="x" * (wp.MAX_TEXT_LEN + 1)) == {"t": "err", "e": "text"}

    def test_buttons_released_on_close(self, session):
        _send(session, t="b", b="left", d=1)
        session.s.close()
        assert session.fake.events()[-2] == (wp.EV_KEY, wp.BTN_LEFT, 0)

    def test_bad_messages(self, session):
        for raw in ("nope", "[]", json.dumps({"t": "zz"}), "x" * 5000, b"\xff", 5):
            out = session.s.handle(raw)
            assert out in (None, {"t": "err", "e": "type"})
        assert _send(session, t="k", k="f10") == {"t": "err", "e": "key"}
        assert _send(session, t="c", b="side") == {"t": "err", "e": "button"}
        assert _send(session, t="ping") == {"t": "pong"}

    def test_forgotten_phone_is_cut_off(self, session):
        session.pairing.forget_all()
        assert _send(session, t="a", a="vol_up") == {"t": "unpaired"}
        assert session.published == []


# ── settings ─────────────────────────────────────────────────────────────
def test_load_settings_defaults_and_validation():
    cfg = BCMConfig(platform_override="x86")
    cfg._data.pop("dashboard", None)
    assert wp.load_settings(cfg)["enabled"] is False
    cfg.set("dashboard.pilot", {"enabled": True, "keyboard_layout": "de",
                                "pointer_speed": 99, "devices_path": ""})
    s = wp.load_settings(cfg)
    assert s == {"enabled": True, "devices_path": wp.DEFAULT_DEVICES_PATH,
                 "keyboard_layout": "pl", "pointer_speed": 1.0}
    assert wp.load_settings(None)["enabled"] is False


def test_car_config_enables_pilot():
    cfg = BCMConfig(config_path=os.path.join(os.path.dirname(__file__), "..", "config",
                                             "bcm_config.yaml"), platform_override="x86")
    s = wp.load_settings(cfg)
    assert s["enabled"] is True and s["keyboard_layout"] == "pl"


# ── routes through the real web_viewer app ───────────────────────────────
def _as(addr, host="10.0.0.1:5002"):
    return {"environ_base": {"REMOTE_ADDR": addr}, "environ_overrides": {"HTTP_HOST": host}}


KIOSK = _as("127.0.0.1", host="localhost:5002")
PHONE = _as("10.0.0.23")


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setattr(wv, "subprocess", SimpleNamespace(
        run=None, Popen=None, PIPE=-1, DEVNULL=-3, STDOUT=-2, TimeoutExpired=Exception))

    def build(enabled=True, mode="tracking"):
        bus = EventBus()
        cfg = BCMConfig(platform_override="x86")
        cfg.save = lambda path=None: None
        cfg._data.pop("dashboard", None)
        cfg.set("dashboard.remote_access", mode)
        cfg.set("dashboard.pilot", {"enabled": enabled,
                                    "devices_path": str(tmp_path / "pilot.json")})
        viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
        fake = FakeUinput()
        viewer._pilot_input = _vinput(fake)
        return SimpleNamespace(bus=bus, viewer=viewer, client=viewer._build_app().test_client(),
                               fake=fake)
    return build


def _post(client, url, body, who, token=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    return client.post(url, data=json.dumps(body), content_type="application/json",
                       headers=headers, **who)


class TestRoutes:
    def test_pairing_over_http_in_tracking_mode(self, app_env):
        e = app_env()
        c = e.client
        page = c.get("/pilot", **PHONE)
        assert page.status_code == 200
        assert "script-src 'self'" in page.headers["Content-Security-Policy"]
        assert c.get("/pilot/pilot.js", **PHONE).status_code == 200
        assert c.get("/pilot/index.html", **PHONE).status_code == 404
        assert _post(c, "/api/pilot/pair/start", {}, PHONE).status_code == 200
        # the PIN only for the kiosk
        assert c.get("/api/pilot/kiosk", **PHONE).status_code == 403
        pin = c.get("/api/pilot/kiosk", **KIOSK).get_json()["pin"]["pin"]
        assert pin not in json.dumps(e.viewer._get_dashboard_data(), default=str)
        assert _post(c, "/api/pilot/pair", {"pin": "x"}, PHONE).status_code == 403
        out = _post(c, "/api/pilot/pair", {"pin": pin, "name": "iPhone"}, PHONE).get_json()
        token = out["token"]
        chk = c.get("/api/pilot/check", headers={"Authorization": "Bearer " + token}, **PHONE)
        assert chk.status_code == 200 and chk.get_json()["mouse"] is True
        assert c.get("/api/pilot/check", **PHONE).status_code == 401
        data = e.viewer._get_dashboard_data()["web_pilot"]
        assert data["devices"] == 1 and data["names"] == ["iPhone"]
        # the rest of the dashboard stays closed in tracking mode
        assert c.get("/api/data", **PHONE).status_code == 403
        assert _post(c, "/api/pilot/kiosk/forget_all", {}, PHONE).status_code == 403
        assert _post(c, "/api/pilot/kiosk/forget_all", {}, KIOSK).get_json()["forgotten"] == 1
        assert c.get("/api/pilot/check", headers={"Authorization": "Bearer " + token},
                     **PHONE).status_code == 401

    def test_post_must_be_json(self, app_env):
        c = app_env().client
        res = c.post("/api/pilot/pair/start", data="{}", content_type="text/plain", **PHONE)
        assert res.status_code == 400

    def test_network_checks_still_apply(self, app_env):
        c = app_env().client
        assert c.get("/pilot", **_as("8.8.8.8")).status_code == 403
        assert c.get("/pilot", **_as("10.0.0.23", host="evil.example:5002")).status_code == 403
        c2 = app_env(mode="none").client
        assert c2.get("/pilot", **PHONE).status_code == 403

    def test_disabled_pilot_is_404(self, app_env):
        e = app_env(enabled=False, mode="full")
        assert e.client.get("/pilot", **PHONE).status_code == 404
        assert _post(e.client, "/api/pilot/pair/start", {}, PHONE).status_code == 404
        assert e.viewer._get_dashboard_data()["web_pilot"] is None
        # and the policy does not open it in tracking either
        e2 = app_env(enabled=False)
        assert e2.client.get("/pilot", **PHONE).status_code == 403

    def test_unpair_own_phone(self, app_env):
        e = app_env()
        c = e.client
        _post(c, "/api/pilot/pair/start", {}, PHONE)
        pin = c.get("/api/pilot/kiosk", **KIOSK).get_json()["pin"]["pin"]
        token = _post(c, "/api/pilot/pair", {"pin": pin}, PHONE).get_json()["token"]
        assert _post(c, "/api/pilot/unpair", {}, PHONE, token).status_code == 200
        assert _post(c, "/api/pilot/unpair", {}, PHONE, token).status_code == 401

    def test_kiosk_cancel(self, app_env):
        e = app_env()
        c = e.client
        _post(c, "/api/pilot/pair/start", {}, PHONE)
        assert _post(c, "/api/pilot/kiosk/cancel", {}, KIOSK).status_code == 200
        assert c.get("/api/pilot/kiosk", **KIOSK).get_json()["pin"] is None


def test_pilot_pan_ip_only_connected_private_ipv4():
    f = wv._pilot_pan_ip
    assert f({"state": "connected", "ip": "192.168.44.23"}) == "192.168.44.23"
    assert f({"state": "connecting", "ip": "192.168.44.23"}) == ""
    assert f({"state": "connected", "ip": "8.8.8.8"}) == ""
    assert f({"state": "connected", "ip": "fe80::1"}) == ""
    assert f({"state": "connected", "ip": "<x>"}) == ""
    assert f(None) == "" and f({"state": "connected"}) == ""


def test_page_icons_come_from_the_page_font():
    """The kiosk's only system font (DejaVu) has no ⏮ ⏸ 🔀 …: they were empty
    boxes. Every icon must be a name in pilot/icons.ttf (or, on the
    dashboard, the bundled Material Symbols), never a Unicode picture."""
    import re
    from pathlib import Path

    from tests.test_frontend_gestures import _font_ligatures
    from tools.build_pilot_icons import ICONS
    web = Path(__file__).resolve().parents[1] / "src/dashboard/web"
    have = _font_ligatures(web / "pilot/icons.ttf")
    assert set(ICONS) <= have
    html = (web / "pilot/index.html").read_text(encoding="utf-8")
    js = (web / "pilot/music.js").read_text(encoding="utf-8")
    css = (web / "pilot/pilot.css").read_text(encoding="utf-8")
    used = set(re.findall(r'class="i"[^>]*>([a-z_0-9]+)<', html))
    for call in re.findall(r"(?:icon|setIcon)\((.*)\)", js):
        used |= set(re.findall(r'"([a-z_]+)"', call)) - {"one"}
    used |= set(re.findall(r'content: "([a-z_]+)"', css))
    assert {"skip_previous", "pause", "repeat_one", "folder"} <= used
    assert used <= have, sorted(used - have)
    boxes = re.compile("[\u23e9-\u23fa\u26f6\uff0b\U0001f000-\U0001faff]")
    for f in [*web.glob("pilot/*.[hjc]*"), *web.glob("js/**/*.js")]:
        text = re.sub(r"/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.S)
        assert not boxes.search(re.sub(r"//.*", "", text)), f.name
