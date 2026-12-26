"""Turn-by-turn from Android Auto and where BCM uses it.

* config/scripts/openauto-patches/nav_events.py — the autoapp patch lands
  inside the three NavigationStatusService handlers, idempotent, refuses a
  changed upstream; install-openauto.sh applies it before cmake.
* src/multimedia/aa_nav.py — parsing of the patched lines (hostile street
  names, malformed payloads, the stock line with a street named like ours),
  NavTracker (nav.active / nav.step, publish on change, reset), freshness
  and the course change at a maneuver.
* src/multimedia/openauto.py — autoapp's stdout feeds the tracker; stock
  navigation lines (street names) stay out of the info log.
* src/trip/traffic.py + traffic_alerts.py — the "guided" mode: legs up to
  the maneuver and after it, street matching, the TomTom box around the
  legs, fallback to the box ahead when the step is stale.
* src/weather/weather_alerts.py — points along a long leg.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest

from src.core.event_bus import EventBus
from src.multimedia import aa_nav
from src.trip import traffic as tr
from src.trip import traffic_alerts as ta

REPO = Path(__file__).resolve().parents[1]
NOW = 1_800_000_000.0
HOME = (52.0, 19.0)
KEY = "SECRET-TOMTOM-KEY-123"
PFX = "[2026-12-21 16:00:00.0] [0x7f] [info]    [OpenAuto] [NavigationStatusService] "


def line(kind, payload):
    if not isinstance(payload, str):
        payload = json.dumps(payload, ensure_ascii=False)
    return f"{PFX}BCM nav {kind}: {payload}"


# ── the autoapp patch ───────────────────────────────────────────────────

# Upstream excerpt (openDsh/openauto develop, NavigationStatusService.cpp):
# only the lines the patch anchors on.
_NAV_CPP = """#include "OpenautoLog.hpp"
#include "openauto/Service/NavigationStatusService.hpp"
#include "openauto/Service/IAndroidAutoInterface.hpp"

void NavigationStatusService::onStatusUpdate(const aasdk::proto::messages::NavigationStatus& navStatus)
{
    OPENAUTO_LOG(info) << "[NavigationStatusService] Navigation Status Update";
    if(aa_interface_ != NULL)
    {
        aa_interface_->navigationStatusUpdate(navStatus);
    }
    channel_->receive(this->shared_from_this());
}

void NavigationStatusService::onTurnEvent(const aasdk::proto::messages::NavigationTurnEvent& turnEvent)
{
    OPENAUTO_LOG(info) << "[NavigationStatusService] Turn Event, Street: " << turnEvent.street_name();
    if(aa_interface_ != NULL)
    {
        aa_interface_->navigationTurnEvent(turnEvent);
    }
    channel_->receive(this->shared_from_this());
}

void NavigationStatusService::onDistanceEvent(const aasdk::proto::messages::NavigationDistanceEvent& distanceEvent)
{
    if(aa_interface_ != NULL)
    {
        aa_interface_->navigationDistanceEvent(distanceEvent);
    }
    channel_->receive(this->shared_from_this());
}

void NavigationStatusService::setAndroidAutoInterface(IAndroidAutoInterface* aa_interface)
{
    this->aa_interface_ = aa_interface;
}
"""


def _patch_mod():
    path = REPO / "config" / "scripts" / "openauto-patches" / "nav_events.py"
    spec = importlib.util.spec_from_file_location("bcm_nav_events", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_patch_lands_in_each_handler_before_the_forward_call():
    mod = _patch_mod()
    out = mod.patch_text(_NAV_CPP)
    for marker, fn, call in (("BCM nav status", "onStatusUpdate(", "navigationStatusUpdate("),
                             ("BCM nav turn", "onTurnEvent(", "navigationTurnEvent("),
                             ("BCM nav distance", "onDistanceEvent(", "navigationDistanceEvent(")):
        assert out.count(marker) == 1
        assert out.index(fn) < out.index(marker) < out.index(call)
    assert "bcmNavJson(turnEvent.street_name())" in out
    assert out.index("std::string bcmNavJson") < out.index("onStatusUpdate(")
    assert mod.patch_text(out) == out                    # idempotent


def test_patch_refuses_a_changed_upstream():
    mod = _patch_mod()
    with pytest.raises(ValueError):
        mod.patch_text(_NAV_CPP.replace("navigationTurnEvent(turnEvent)", "other(turnEvent)"))
    with pytest.raises(ValueError):
        mod.patch_text(_NAV_CPP.replace('#include "openauto/Service/IAndroidAutoInterface.hpp"\n', ""))


def test_patch_cli_and_install_script(tmp_path):
    mod = _patch_mod()
    f = tmp_path / "openauto" / "Service" / "NavigationStatusService.cpp"
    f.parent.mkdir(parents=True)
    f.write_text(_NAV_CPP)
    assert mod.main(["nav_events.py", str(tmp_path)]) == 0
    assert "BCM nav turn" in f.read_text()
    assert mod.main(["nav_events.py", str(tmp_path)]) == 0
    assert mod.main(["nav_events.py", str(tmp_path / "nope")]) == 1
    text = (REPO / "config" / "scripts" / "install-openauto.sh").read_text()
    at = text.index('openauto-patches/nav_events.py" "$PWD"')
    assert at < text.index("cmake ..", at) and "|| die" in text[at:at + 200]
    # The build mode names every patch: without its word a binary built before
    # the patch passes as current and `install-openauto.sh` never rebuilds it.
    mode = re.search(r'^BUILD_MODE="(.*)"$', text, re.M).group(1)
    words = {"album_art": "ART=", "audio_output": "AUDIO=", "nav_events": "NAV="}
    patches = {f.stem for f in (REPO / "config" / "scripts" / "openauto-patches").glob("*.py")}
    assert patches == set(words)
    assert all(w in mode for w in words.values())


# ── parsing ─────────────────────────────────────────────────────────────

def test_parse_the_three_lines():
    assert aa_nav.parse_line(line("status", "1")) == ("status", 1)
    turn = aa_nav.parse_line(line("turn", {"street": "al. Grunwaldzka", "type": 13,
                                           "dir": 2, "exit": 2, "angle": 180}))
    assert turn == ("turn", {"street": "al. Grunwaldzka", "maneuver": "roundabout",
                             "side": "right", "exit": 2, "angle": 180})
    assert aa_nav.parse_line(line("distance", {"m": 350, "s": 40, "unit": 1, "shown": 350000})) \
        == ("distance", {"m": 350, "s": 40})


def test_hostile_or_broken_payloads():
    # Control characters and newlines (escaped by the patch) never survive.
    ev = aa_nav.parse_line(line("turn", {"street": "ul.\n\x01Kościuszki\u202e" + "x" * 300,
                                         "type": 4, "dir": 1, "exit": 0, "angle": 0}))
    street = ev[1]["street"]
    assert street.startswith("ul. Kościuszki") and len(street) <= aa_nav.STREET_MAX
    assert all(ch.isprintable() for ch in street)
    for bad in (line("status", "9"), line("status", "x"), line("turn", "{broken"),
                line("turn", {"street": "x", "type": "4"}), line("turn", '["x"]'),
                line("distance", {"m": -1}), line("distance", {"m": True}),
                line("distance", {"m": 10 ** 9}), line("speed", {"m": 1}),
                "random autoapp line", None):
        assert aa_nav.parse_line(bad) is None, bad
    # Unknown enum values degrade, they do not fail.
    ev = aa_nav.parse_line(line("turn", {"street": "", "type": 99, "dir": 7, "exit": 99}))
    assert ev[1]["maneuver"] == "unknown" and ev[1]["side"] == "" and ev[1]["exit"] == 0


def test_stock_line_with_a_street_named_like_our_marker_is_ignored():
    stock = PFX + "Turn Event, Street: BCM nav status: 1, Maneuver: RIGHT TURN"
    assert aa_nav.parse_line(stock) is None


# ── tracker ─────────────────────────────────────────────────────────────

def tracker():
    bus = EventBus()
    seen = {"active": [], "step": []}
    bus.subscribe(aa_nav.STATUS_TOPIC, lambda t, v, ts: seen["active"].append(v))
    bus.subscribe(aa_nav.STEP_TOPIC, lambda t, v, ts: seen["step"].append(v))
    return bus, aa_nav.NavTracker(bus), seen


TURN = ("turn", {"street": "ul. Kościuszki", "maneuver": "turn", "side": "right",
                 "exit": 0, "angle": 0})


def test_tracker_builds_the_step_and_publishes_only_changes():
    bus, nav, seen = tracker()
    nav.feed(("distance", {"m": 100, "s": 10}))          # distance to nothing yet
    assert seen["step"] == []
    nav.feed(("status", aa_nav.STATUS_ACTIVE))
    nav.feed(TURN)
    nav.feed(("distance", {"m": 350, "s": 40}))
    nav.feed(("distance", {"m": 350, "s": 40}))          # standing at lights
    assert seen["active"] == [True]
    assert seen["step"][-1] == {"street": "ul. Kościuszki", "maneuver": "turn", "side": "right",
                                "exit": 0, "angle": 0, "m": 350, "s": 40, "rerouting": False}
    assert len(seen["step"]) == 3                         # None-less: no-dist, dist, (no repeat)
    # A new maneuver drops the old distance until its own arrives.
    nav.feed(("turn", dict(TURN[1], street="al. Pokoju", side="left")))
    assert seen["step"][-1]["m"] is None and seen["step"][-1]["street"] == "al. Pokoju"
    nav.feed(("status", aa_nav.STATUS_REROUTING))
    assert seen["step"][-1]["rerouting"] is True and nav.active
    nav.feed(("status", aa_nav.STATUS_INACTIVE))
    assert seen["active"][-1] is False and seen["step"][-1] is None
    nav.feed(TURN)
    nav.reset()
    assert seen["active"][-1] is False and seen["step"][-1] is None


def test_fresh_step_and_turn_delta(monkeypatch):
    monkeypatch.setattr("src.core.event_bus.time.time", lambda: NOW)
    bus, nav, _seen = tracker()
    assert aa_nav.fresh_step(bus, NOW) is None
    nav.feed(TURN)
    assert aa_nav.fresh_step(bus, NOW) is None            # no distance yet
    nav.feed(("distance", {"m": 900, "s": 60}))
    assert aa_nav.fresh_step(bus, NOW + 10)["m"] == 900
    assert aa_nav.fresh_step(bus, NOW + aa_nav.STEP_MAX_AGE_S + 1) is None
    d = aa_nav.turn_delta_deg
    assert d({"maneuver": "turn", "side": "right"}) == 90.0
    assert d({"maneuver": "slight_turn", "side": "left"}) == -45.0
    assert d({"maneuver": "turn", "side": ""}) is None
    assert d({"maneuver": "fork", "side": ""}) == 0.0
    assert d({"maneuver": "straight", "side": ""}) == 0.0
    assert d({"maneuver": "u_turn", "side": "left"}) == 180.0
    assert d({"maneuver": "roundabout", "exit": 3}) == -90.0
    assert d({"maneuver": "roundabout", "exit": 6}) is None
    assert d({"maneuver": "destination"}) is None


# ── openauto.py glue ────────────────────────────────────────────────────

def test_autoapp_stdout_feeds_the_tracker(caplog):
    from src.core.config import BCMConfig
    from src.multimedia.openauto import OpenAutoController
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86")
    cfg.save = lambda path=None: None
    ctrl = OpenAutoController(cfg, bus)

    class Proc:
        stdout = [(s + "\n").encode() for s in (
            PFX + "Turn Event, Street: ul. Tajna, Maneuver: RIGHT TURN",
            line("status", "1"),
            line("turn", {"street": "ul. Tajna", "type": 4, "dir": 2, "exit": 0, "angle": 0}),
            line("distance", {"m": 120, "s": 9}),
        )]

    ctrl._process = Proc()
    ctrl._running = True
    with caplog.at_level("INFO", logger="multimedia.openauto"):
        ctrl._read_logs()
    step = bus.get_last(aa_nav.STEP_TOPIC)[0]
    assert step["street"] == "ul. Tajna" and step["m"] == 120 and step["maneuver"] == "turn"
    assert "Tajna" not in " ".join(r.getMessage() for r in caplog.records
                                   if r.levelname != "DEBUG")


# ── traffic: geometry of the guided mode ────────────────────────────────

def test_guided_legs():
    legs = tr.guided_legs(HOME, 0.0, 2.0, 90.0, 10.0)
    assert len(legs) == 2
    assert legs[0][2] == 2.0 and legs[0][3] == 0.0
    turn, bearing, length, offset = legs[1]
    assert tr.haversine_km(HOME, turn) == pytest.approx(2.0, abs=0.01)
    assert bearing == 90.0 and length == tr.GUIDED_AFTER_KM and offset == 2.0
    # Maneuver beyond the reach: one leg, cut at the reach.
    legs = tr.guided_legs(HOME, 0.0, 25.0, 90.0, 10.0)
    assert len(legs) == 1 and legs[0][2] == 10.0
    # Unknown course after the maneuver: only the first leg.
    assert len(tr.guided_legs(HOME, 0.0, 2.0, None, 10.0)) == 1
    box = tr.legs_bbox(tr.guided_legs(HOME, 0.0, 2.0, 90.0, 10.0))
    assert tr.bbox_area_km2(box) < tr.MAX_BBOX_KM2


def _inc(iid, point, **kw):
    base = {"id": iid, "iconCategory": 6, "magnitudeOfDelay": 2, "delay": 600,
            "events": [{"description": "Korek"}], "from": "", "to": "", "roadNumbers": []}
    base.update(kw)
    inc = tr.parse_incident({"type": "Feature", "properties": base,
                             "geometry": {"type": "Point", "coordinates": [point[1], point[0]]}})
    assert inc is not None
    return inc


def test_street_matching():
    inc = _inc("a", HOME, **{"from": "Kościuszki/Mickiewicza", "roadNumbers": ["DK79"]})
    assert tr.street_matches(inc, "ul. Tadeusza Kościuszki") is False   # different token set
    assert tr.street_matches(inc, "ul. Kościuszki") is True
    assert tr.street_matches(inc, "DK79") is True
    assert tr.street_matches(inc, "al. Pokoju") is False
    assert tr.street_matches(inc, "") is False and tr.street_matches(inc, "ul.") is False


def test_select_guided_follows_the_turn():
    turn = tr.destination(HOME, 0.0, 2.0)
    on_leg1 = _inc("leg1", tr.destination(HOME, 0.0, 1.0))
    after_turn = _inc("leg2", tr.destination(turn, 90.0, 1.0))
    straight_on = _inc("straight", tr.destination(HOME, 0.0, 4.0))   # past the turn
    beside = _inc("beside", tr.destination(tr.destination(turn, 90.0, 1.5), 0.0, 1.2))
    on_street = _inc("street", tr.destination(tr.destination(turn, 90.0, 1.5), 180.0, 1.2),
                     **{"from": "Kościuszki"})
    legs = tr.guided_legs(HOME, 0.0, 2.0, 90.0, 10.0)
    got = tr.select_guided([on_leg1, after_turn, straight_on, beside, on_street], legs,
                           "ul. Kościuszki")
    assert [i["id"] for i in got] == ["leg1", "leg2", "street"]
    assert got[0]["distance_km"] == pytest.approx(1.0, abs=0.05)
    assert got[1]["distance_km"] == pytest.approx(3.0, abs=0.05)
    assert got[2]["street_match"] is True and got[1]["street_match"] is False


# ── traffic: the runtime ────────────────────────────────────────────────

class Cfg:
    def __init__(self, data):
        self._data = data

    def get(self, key, default=None):
        node = self._data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


class Clock:
    def __init__(self):
        self.t = 10_000.0

    def __call__(self):
        return self.t


def _traffic(tmp_path, monkeypatch, incidents):
    clock = Clock()
    monkeypatch.setattr("src.core.event_bus.time.time", lambda: NOW + clock.t - 10_000.0)
    bus = EventBus()
    calls = []

    def http(params):
        calls.append(params)
        return {"incidents": incidents}, None

    mod = ta.TrafficAlerts(bus, Cfg({"travel": {"tomtom_key": KEY},
                                     "traffic_alerts": {"state_path": str(tmp_path / "b.json")}}),
                           clock=clock, wall=lambda: NOW + clock.t - 10_000.0, http=http)
    bus.subscribe("gps.position", mod._on_position)
    nav = aa_nav.NavTracker(bus)
    return bus, mod, clock, nav, calls


def _drive(bus, mod, clock, seconds, nav=None):
    for _ in range(int(seconds // 5)):
        bus.publish("gps.position", {"lat": HOME[0], "lon": HOME[1], "speed": 50.0,
                                     "heading": 0.0, "fix": True})
        if nav is not None:
            # The phone keeps sending distances while moving.
            nav.feed(("distance", {"m": 2000 + int(clock.t) % 2, "s": 150}))
        mod.tick()
        clock.t += 5


def test_guided_mode_looks_around_the_corner(tmp_path, monkeypatch):
    turn = tr.destination(HOME, 0.0, 2.0)
    raws = []
    for iid, p in (("after-turn", tr.destination(turn, 90.0, 1.0)),
                   ("straight-on", tr.destination(HOME, 0.0, 2.8))):
        raws.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [p[1], p[0]]},
                     "properties": {"id": iid, "iconCategory": 6, "magnitudeOfDelay": 2,
                                    "delay": 600, "events": [{"description": "Korek"}]}})
    bus, mod, clock, nav, calls = _traffic(tmp_path, monkeypatch, raws)
    nav.feed(("status", 1))
    nav.feed(("turn", {"street": "ul. Kościuszki", "maneuver": "turn", "side": "right",
                       "exit": 0, "angle": 0}))
    _drive(bus, mod, clock, 40, nav)
    assert len(calls) == 1
    min_lon, min_lat, max_lon, max_lat = map(float, calls[0]["bbox"].split(","))
    # 50 km/h in town: 3 km in all — 2 to the turn, 1 after it.
    end = tr.destination(turn, 90.0, 0.95)
    assert min_lon < end[1] < max_lon and min_lat < turn[0] < max_lat
    ahead = [i["key"] for i in bus.get_last(ta.TOPIC)[0]]
    assert ahead == [tr.incident_key("after-turn")]
    assert bus.get_last(ta.STATUS_TOPIC)[0]["mode"] == "guided"
    # The phone goes quiet: the step gets stale and the box ahead takes over
    # (the jam straight on is in front of the car again).
    clock.t += aa_nav.STEP_MAX_AGE_S + 5
    _drive(bus, mod, clock, 10)
    assert bus.get_last(ta.STATUS_TOPIC)[0]["mode"] == "ahead"
    assert tr.incident_key("straight-on") in [i["key"] for i in bus.get_last(ta.TOPIC)[0]]


# ── weather along a long leg ────────────────────────────────────────────

def test_weather_points_along_a_long_leg(monkeypatch):
    from src.weather import weather_alerts as wa
    monkeypatch.setattr("src.core.event_bus.time.time", lambda: NOW)

    class Manager:
        def __init__(self):
            self.calls = []

        def forecast_at(self, lat, lon, eta_min=0.0):
            self.calls.append((lat, lon, eta_min))
            return None

    class C:
        def get(self, key, default=None):
            return default

    bus = EventBus()
    mod = wa.WeatherAlerts(bus, C(), wall=lambda: NOW)
    manager = Manager()
    nav = aa_nav.NavTracker(bus)
    bus.publish("gps.position", {"lat": HOME[0], "lon": HOME[1], "speed": 110.0,
                                 "heading": 0.0, "fix": True})
    nav.feed(("turn", {"street": "S8", "maneuver": "off_ramp", "side": "right",
                       "exit": 0, "angle": 0}))
    nav.feed(("distance", {"m": 10_000, "s": 330}))
    assert mod._route(manager, NOW) == [] and manager.calls == []    # short leg: local slots
    nav.feed(("distance", {"m": 80_000, "s": 2640}))
    mod._route(manager, NOW)
    assert len(manager.calls) == 2
    (lat1, lon1, eta1), (lat2, lon2, eta2) = manager.calls
    assert tr.haversine_km(HOME, (lat2, lon2)) == pytest.approx(80.0, abs=0.5)
    assert eta1 == pytest.approx(22.0) and eta2 == pytest.approx(44.0)
    # A planned route wins: no guided points then.
    manager.calls.clear()
    bus.publish("trip.destination", {"lat": 53.0, "lon": 19.0})
    bus.publish("trip.route", {"error": "x"})
    mod._route(manager, NOW)
    assert manager.calls == []


# ── A1 "Nawigacja": nav.step → web payload ──────────────────────────────


def test_nav_summary_whitelists_the_step():
    from src.dashboard.web_viewer import _nav_summary

    assert _nav_summary(None) is None and _nav_summary("x") is None
    bus, nav, _seen = tracker()
    nav.feed(TURN)
    nav.feed(("distance", {"m": 350, "s": 40}))
    out = _nav_summary(bus.get_last(aa_nav.STEP_TOPIC)[0])
    assert (out["m"], out["s"], out["rerouting"]) == (350, 40, False)
    assert out["maneuver"] == TURN[1]["maneuver"] and out["street"] == TURN[1]["street"]
    assert "angle" not in out
    bad = _nav_summary({"street": 7, "maneuver": ["turn"], "side": "<b>", "exit": True,
                        "m": -1, "s": "9", "rerouting": 1, "extra": "x"})
    assert bad == {"street": "", "maneuver": "unknown", "side": "", "exit": 0,
                   "m": None, "s": None, "rerouting": False}


def test_autoapp_crash_withdraws_the_maneuver(monkeypatch):
    """A crash prints no "disconnected" line; the step must not stay on A1."""
    from src.multimedia import openauto

    bus, nav, _seen = tracker()
    nav.feed(TURN)

    class Dead:
        returncode = 1

        def poll(self):
            return 1

    ctl = openauto.OpenAutoController.__new__(openauto.OpenAutoController)
    proc = Dead()
    ctl._running, ctl._process, ctl._nav, ctl._event_bus = True, proc, nav, bus
    ctl._launch_monotonic, ctl._crash_stable_after_s = 0.0, 60.0
    ctl._crash_count, ctl._max_crash_restarts = 0, 0
    monkeypatch.setattr(ctl, "_give_up_after_crashes", lambda code: None)
    ctl._watchdog(proc)
    assert bus.get_last(aa_nav.STEP_TOPIC)[0] is None
