"""Pro Micro gauge tap: fuel ratio calibration (src/vehicle/fuel_sender.py),
coolant NTC from the gauge wire (src/vehicle/coolant_gauge.py) and their web
side (A1 bars, Settings summary, /api/gauges/*)."""

import json
import math
from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.dashboard import web_viewer as wv
from src.vehicle import coolant_gauge as cgm
from src.vehicle import fuel_sender as fsm
from src.vehicle.coolant_gauge import CoolantGauge
from src.vehicle.fuel_sender import FuelSender


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class Cfg:
    """Minimal dotted-key config with set/save."""

    def __init__(self, data=None) -> None:
        self.data = dict(data or {})
        self.saves = 0

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self, path=None):
        self.saves += 1
        return True


def _feed(obj, clock, ratio, n=20, dt=2.0):
    for _ in range(n):
        clock.t += dt
        obj.update_ratio(ratio)


# ── fuel ─────────────────────────────────────────────────────────────────


class TestFuelCurve:
    def test_parse_drops_unknown_and_bad(self):
        pts = fsm.parse_gauge_points({"empty": 0.9, "full": 0.1, "half": "x",
                                      "bogus": 0.5, "reserve": float("nan"), })
        assert pts == {"empty": 0.9, "full": 0.1}
        assert fsm.parse_gauge_points("junk") == {}
        assert fsm.parse_gauge_points({"empty": True}) == {}

    def test_curve_needs_two_points(self):
        assert fsm.gauge_curve({"empty": 0.9}, Cfg()) is None
        assert fsm.gauge_curve({}, Cfg()) is None

    def test_curve_falling_ratio_is_fine(self):
        curve = fsm.gauge_curve({"empty": 0.9, "full": 0.1}, Cfg())
        assert curve == [(0.1, 100.0), (0.9, 0.0)]
        assert fsm.interpolate(curve, 0.5) == pytest.approx(50.0)
        assert fsm.interpolate(curve, 0.0) == 100.0 and fsm.interpolate(curve, 1.0) == 0.0

    def test_curve_refuses_non_monotonic_and_close(self):
        assert fsm.gauge_curve({"empty": 0.9, "half": 0.2, "full": 0.5}, Cfg()) is None
        assert fsm.gauge_curve({"empty": 0.50, "full": 0.51}, Cfg()) is None

    def test_reserve_point_from_tank(self):
        pct = fsm.point_pct("reserve", Cfg())
        assert 0 < pct < 50


class TestFuelSender:
    def _make(self, points=None):
        clock, bus = Clock(), EventBus()
        cfg = Cfg({fsm.GAUGE_POINTS_CFG: points} if points else {})
        return FuelSender(cfg, bus, clock=clock), clock, bus

    def test_uncalibrated_publishes_state_not_level(self):
        fs, clock, bus = self._make()
        _feed(fs, clock, 0.5, n=3)
        assert bus.get_last("obd.fuel_level") is None
        st = bus.get_last("vehicle.fuel_gauge")[0]
        assert st["calibrated"] is False and st["ratio"] == 0.5 and st["pct"] is None

    def test_calibrated_interpolates(self):
        fs, clock, bus = self._make({"empty": 0.9, "full": 0.1})
        _feed(fs, clock, 0.3, n=60)
        assert bus.get_last("obd.fuel_level")[0] == pytest.approx(75.0, abs=0.6)

    def test_rejects_bad_ratios(self):
        fs, clock, bus = self._make({"empty": 0.9, "full": 0.1})
        for bad in (None, True, "0.5", float("nan"), float("inf"), -0.1, 1.2):
            assert fs.update_ratio(bad) is None
        assert bus.get_last("vehicle.fuel_gauge") is None

    def test_record_point_needs_samples(self):
        fs, clock, _bus = self._make()
        _feed(fs, clock, 0.5, n=2)
        assert fs.record_point("half") == {"ok": False, "error": "no_reading"}
        assert fs.record_point("nonsense")["error"] == "bad_point"

    def test_record_points_build_curve(self):
        fs, clock, bus = self._make()
        _feed(fs, clock, 0.85)
        res = fs.record_point("empty")
        assert res["ok"] and res["points"] == {"empty": 0.85}
        _feed(fs, clock, 0.15, n=20)
        res = fs.record_point("full")
        assert res["ok"] and fs.state()["calibrated"] is True

    def test_record_refuses_non_monotonic(self):
        fs, clock, _bus = self._make({"empty": 0.9, "full": 0.1})
        _feed(fs, clock, 0.05)          # "half" beyond "full": not monotonic
        res = fs.record_point("half")
        assert res["ok"] is False and res["error"] == "not_monotonic"
        assert fs.state()["points"] == {"empty": 0.9, "full": 0.1}

    def test_clear(self):
        fs, clock, _bus = self._make({"empty": 0.9, "full": 0.1})
        assert fs.clear_points() == {"ok": True, "points": {}}
        assert fs.state()["calibrated"] is False

    def test_bus_gauge_ratio_path(self):
        fs, clock, bus = self._make({"empty": 0.9, "full": 0.1})
        bus.publish("vehicle.gauge_ratio", {"fuel": 0.5, "coolant": 0.4})
        assert bus.get_last("obd.fuel_level")[0] == pytest.approx(50.0)
        bus.publish("vehicle.gauge_ratio", "junk")       # ignored

    def test_steady_level_is_republished_for_the_a1_bar(self):
        fs, clock, bus = self._make({"empty": 0.9, "full": 0.1})
        pubs = []
        bus.subscribe("obd.fuel_level", lambda t, v, ts: pubs.append((v, clock.t)))
        for _ in range(90):                                # 3 minutes, steady ratio
            clock.t += 2.0
            fs.update_ratio(0.5)
            last = pubs[-1]
            g = wv._a1_gauges(last, None, False, {"running": True, "fuel_left_est_l": 10.0,
                                                  "tank_capacity_l": 63.0}, clock.t)
            assert g["fuel"]["source"] == "sensor"
        gaps = [b[1] - a[1] for a, b in zip(pubs, pubs[1:])]
        assert gaps and max(gaps) <= fsm.REPUBLISH_S + 2.0
        assert len(pubs) <= 90 * 2.0 / fsm.REPUBLISH_S + 2       # not on every reading

    def test_point_near_zero_refused_like_the_loader(self):
        fs, clock, _bus = self._make()
        _feed(fs, clock, 0.0)
        res = fs.record_point("full")
        assert res["ok"] is False and res["error"] == "low_ratio"
        assert fs.state()["points"] == {}
        assert fsm.parse_gauge_points({"full": 0.005, "empty": 0.9}) == {"empty": 0.9}
        _feed(fs, clock, fsm.POINT_RATIO_MIN)
        res = fs.record_point("full")
        assert res["ok"]
        assert fsm.parse_gauge_points(res["points"]) == res["points"]   # survives a restart

    def test_nano_raw_path_unchanged(self):
        fs, _clock, bus = self._make()
        bus.publish("vehicle.fuel_raw", 100)
        assert bus.get_last("obd.fuel_level")[0] == pytest.approx(
            fs._adc_to_percent(100.0), abs=0.1)
        bus.publish("vehicle.fuel_raw", 5000)             # out of range: ignored
        bus.publish("vehicle.fuel_raw", float("nan"))
        assert fs._smoothed_adc == 100.0


# ── coolant ──────────────────────────────────────────────────────────────


class TestCoolantMath:
    def test_two_point_fit_reproduces_points(self):
        xc, xw = cgm.ratio_to_x(0.8), cgm.ratio_to_x(0.2)
        ab = cgm.fit_two_point((xc, 10.0), (xw, 88.0))
        assert ab is not None
        assert cgm.temp_from_x(xc, ab) == pytest.approx(10.0)
        assert cgm.temp_from_x(xw, ab) == pytest.approx(88.0)
        beta = 1.0 / ab[1]
        assert 1500 < beta < 8000

    def test_two_point_refusals(self):
        x = cgm.ratio_to_x(0.5)
        assert cgm.fit_two_point((x, 10.0), (x + 0.01, 88.0)) is None       # too close
        assert cgm.fit_two_point((x, 70.0), (x - 1, 88.0)) is None          # dT too small
        # 10 → 88 °C with a tiny ratio change: implied Beta absurd
        assert cgm.fit_two_point((cgm.ratio_to_x(0.52), 10.0),
                                 (cgm.ratio_to_x(0.5), 88.0)) is None

    def test_one_point_default_beta(self):
        x = cgm.ratio_to_x(0.8)
        ab = cgm.fit_one_point((x, 15.0), 3500.0, True)
        assert cgm.temp_from_x(x, ab) == pytest.approx(15.0)
        assert cgm.temp_from_x(cgm.ratio_to_x(0.3), ab) > 15.0      # lower ratio = hotter

    def test_ratio_to_x_rejects(self):
        for bad in (None, True, 0.0, 1.0, float("nan"), "0.5"):
            assert cgm.ratio_to_x(bad) is None

    def test_parse_point(self):
        assert cgm.parse_point({"ratio": 0.5, "temp_c": 20, "ts": 5}) == {
            "ratio": 0.5, "temp_c": 20.0, "ts": 5, "auto": False}
        assert cgm.parse_point({"ratio": 2, "temp_c": 20}) is None
        assert cgm.parse_point({"ratio": 0.5, "temp_c": 300}) is None
        assert cgm.parse_point("x") is None

    def test_ambient_sources(self):
        assert cgm.ambient_from((5.0, 1000.0), None, None, 1100.0) == 5.0
        assert cgm.ambient_from((5.0, 1000.0), None, None, 2000.0) is None       # stale
        assert cgm.ambient_from(None, {"temp": 7}, {"source": "cache"}, 0, 0) == 7.0
        assert cgm.ambient_from(None, {"temp": 7}, {"source": "offline"}, 0, 0) is None
        assert cgm.ambient_from(None, {"temp": 99}, {"source": "live"}, 0, 0) is None

    def test_ambient_weather_age(self):
        w, h = 1_700_000_000.0, 3600.0
        live = {"source": "live", "last_ok_ts": w - 10}
        assert cgm.ambient_from(None, {"temp": 7}, live, w, w - 10) == 7.0
        assert cgm.ambient_from(None, {"temp": 7}, live, w, None) is None          # age unknown
        # Live status, but the last good fetch was 5 h ago.
        old = {"source": "live", "last_ok_ts": w - 5 * h}
        assert cgm.ambient_from(None, {"temp": 7}, old, w, w - 10) is None
        # The disk cache (up to 1 h old when loaded) received 2.5 h ago: too old.
        assert cgm.ambient_from(None, {"temp": 7}, {"source": "cache"}, w, w - 2.5 * h) is None
        assert cgm.ambient_from(None, {"temp": 7}, {"source": "cache"}, w, w - 1.5 * h) == 7.0
        assert cgm.ambient_from(None, {"temp": 7}, {"source": "cache"}, w, w + 60) is None


def _cg(tmp_path, data=None, wall=1_700_000_000.0):
    clock, wallc, bus = Clock(), Clock(wall), EventBus()
    cfg = Cfg(data)
    cg = CoolantGauge(cfg, bus, clock=clock, wall=wallc,
                      state_path=str(tmp_path / "coolant.json"))
    return SimpleNamespace(cg=cg, clock=clock, wall=wallc, bus=bus, cfg=cfg)


def _stamp(tmp_path, last_alive):
    (tmp_path / "coolant.json").write_text(json.dumps({"version": 1, "last_alive": last_alive}))


class TestCoolantGauge:
    def test_uncalibrated_publishes_no_temperature(self, tmp_path):
        m = _cg(tmp_path)
        _feed(m.cg, m.clock, 0.5, n=3)
        assert m.bus.get_last("vehicle.coolant_temp") is None
        assert m.bus.get_last("vehicle.coolant_gauge")[0]["calibration"] == "none"

    def test_configured_points_publish(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.cold": {"ratio": 0.8, "temp_c": 10},
                           "coolant_gauge.warm": {"ratio": 0.2, "temp_c": 88}})
        assert m.cg.state()["calibration"] == "full"
        _feed(m.cg, m.clock, 0.2, n=30)
        assert m.bus.get_last("vehicle.coolant_temp")[0] == pytest.approx(88.0, abs=0.5)

    def test_implausible_configured_pair_falls_back_to_cold(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.cold": {"ratio": 0.52, "temp_c": 10},
                           "coolant_gauge.warm": {"ratio": 0.5, "temp_c": 88}})
        assert m.cg.state()["calibration"] == "cold"

    def test_manual_warm_and_clear(self, tmp_path):
        m = _cg(tmp_path)
        assert m.cg.record("warm") == {"ok": False, "error": "no_reading"}
        _feed(m.cg, m.clock, 0.2, n=15)
        res = m.cg.record("warm")
        assert res["ok"] and res["warm"]["temp_c"] == 88.0 and res["cold"] is None
        assert m.cg.state()["calibration"] == "warm"
        assert m.cg.record("clear")["ok"] and m.cg.state()["calibration"] == "none"
        assert m.cg.record("hot")["error"] == "bad_action"

    def test_manual_cold_needs_ambient(self, tmp_path):
        m = _cg(tmp_path)
        _feed(m.cg, m.clock, 0.8, n=15)
        assert m.cg.record("cold")["error"] == "no_ambient"
        m.bus.publish("env.temperature", 4.0)
        res = m.cg.record("cold")
        assert res["ok"] and res["cold"]["temp_c"] == 4.0

    def test_manual_implausible_pair_refused(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.cold": {"ratio": 0.52, "temp_c": 10}})
        _feed(m.cg, m.clock, 0.5, n=15)
        assert m.cg.record("warm")["error"] == "implausible"
        assert m.cg.state()["warm"] is None

    def test_first_run_is_not_cold_start_and_stamps(self, tmp_path):
        m = _cg(tmp_path)
        m.cg.tick()
        assert m.cg.state()["pending"] == ""
        data = json.loads((tmp_path / "coolant.json").read_text())
        assert data["last_alive"] == int(m.wall.t)

    def test_short_stop_no_cold_point(self, tmp_path):
        m = _cg(tmp_path)
        _stamp(tmp_path, m.wall.t - 3600)
        m.cg.tick()
        assert m.cg.state()["pending"] == ""

    def test_clock_behind_stamp_no_cold_point(self, tmp_path):
        m = _cg(tmp_path)
        _stamp(tmp_path, m.wall.t + 86400)
        m.cg.tick()
        assert m.cg.state()["pending"] == ""

    def test_cold_start_takes_point_with_ambient(self, tmp_path):
        m = _cg(tmp_path)
        _stamp(tmp_path, m.wall.t - 8 * 3600)
        m.cg.tick()
        assert m.cg.state()["pending"] == "cold_window"
        _feed(m.cg, m.clock, 0.8, n=35)                  # 70 s of readings
        m.cg.tick()
        assert m.cg.state()["pending"] == "wait_ambient"
        m.bus.publish("weather.status", {"source": "live"})
        m.bus.publish("weather.current", {"temp": -3.0})
        m.cg.tick()
        st = m.cg.state()
        assert st["pending"] == "" and st["calibration"] == "cold"
        assert st["cold"]["temp_c"] == -3.0 and st["cold"]["auto"] is True
        assert m.cfg.data["coolant_gauge.cold"]["ratio"] == 0.8 and m.cfg.saves == 1

    def test_auto_cold_point_on_a_warm_engine_is_refused(self, tmp_path):
        good = {"ratio": 0.8, "temp_c": 5.0, "ts": 1, "auto": True}
        m = _cg(tmp_path, {"coolant_gauge.cold": dict(good)})
        _stamp(tmp_path, m.wall.t - 8 * 3600)          # BCM off 8 h — engine ran meanwhile
        m.cg.tick()
        _feed(m.cg, m.clock, 0.3, n=35)                  # the gauge says hot
        m.cg.tick()
        m.bus.publish("env.temperature", 4.0)
        m.cg.tick()
        st = m.cg.state()
        assert st["pending"] == "" and st["cold"]["temp_c"] == 5.0
        assert m.cfg.saves == 0

    def test_auto_cold_point_needs_a_steady_needle(self, tmp_path):
        m = _cg(tmp_path)
        _stamp(tmp_path, m.wall.t - 8 * 3600)
        m.cg.tick()
        for i in range(35):                              # warming fast in the first minute
            m.clock.t += 2.0
            m.cg.update_ratio(0.85 - i * 0.01)
        m.cg.tick()
        assert m.cg.state()["pending"] == "" and m.cg.state()["cold"] is None

    def test_manual_cold_on_a_warm_engine_is_refused(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.cold": {"ratio": 0.8, "temp_c": 5.0}})
        _feed(m.cg, m.clock, 0.3, n=35)
        m.bus.publish("env.temperature", 4.0)
        assert m.cg.record("cold") == {"ok": False, "error": "not_cold"}
        assert m.cg.state()["cold"]["temp_c"] == 5.0

    def test_cold_start_gives_up_without_ambient(self, tmp_path):
        m = _cg(tmp_path)
        _stamp(tmp_path, m.wall.t - 8 * 3600)
        m.cg.tick()
        _feed(m.cg, m.clock, 0.8, n=35)
        m.cg.tick()
        m.clock.t += cgm.AMBIENT_WAIT_S + 1
        m.cg.tick()
        assert m.cg.state()["pending"] == "" and m.cg.state()["cold"] is None
        assert m.cfg.saves == 0

    def test_corrupt_stamp_is_not_cold(self, tmp_path):
        m = _cg(tmp_path)
        (tmp_path / "coolant.json").write_text("{nope")
        m.cg.tick()
        assert m.cg.state()["pending"] == ""

    def _warm_up(self, m, ratio, minutes):
        for _ in range(int(minutes * 30)):
            m.clock.t += 2.0
            m.cg.update_ratio(ratio)

    def test_auto_warm_off_by_default(self, tmp_path):
        m = _cg(tmp_path)
        self._warm_up(m, 0.25, 25)
        m.cg.tick()
        assert m.cg.state()["warm"] is None

    def test_auto_warm_after_stable_needle(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.auto_warm": True,
                           "coolant_gauge.cold": {"ratio": 0.8, "temp_c": 10}})
        self._warm_up(m, 0.25, 25)
        m.cg.tick()
        st = m.cg.state()
        assert st["warm"] is not None and st["warm"]["auto"] is True
        assert st["calibration"] == "full" and m.cfg.saves == 1

    def test_auto_warm_skipped_with_obd(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.auto_warm": True})
        self._warm_up(m, 0.25, 25)
        m.bus.publish("obd.coolant_temp", 90)
        m.cg.tick()
        assert m.cg.state()["warm"] is None and m.cg.state()["obd"] is True

    def test_auto_warm_needs_ratio_drop_from_cold(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.auto_warm": True,
                           "coolant_gauge.cold": {"ratio": 0.8, "temp_c": 10}})
        self._warm_up(m, 0.8, 25)                        # never warmed up
        m.cg.tick()
        assert m.cg.state()["warm"] is None

    def test_bad_config_values_use_defaults(self, tmp_path):
        m = _cg(tmp_path, {"coolant_gauge.warm_c": 500, "coolant_gauge.default_beta": "x"})
        assert m.cg.warm_c == 88.0 and m.cg.default_beta == 3500.0


# ── web ──────────────────────────────────────────────────────────────────

NOW = 1_700_000_000.0


class TestA1Coolant:
    def test_gauge_used_without_obd(self):
        g = wv._a1_gauges(None, None, False, None, NOW,
                          coolant_gauge_last=(84.6, NOW - 2),
                          coolant_gauge_state={"calibration": "cold"})
        assert g["coolant"] == {"source": "gauge", "c": 85, "approx": True,
                                "zones": {"cold": 60.0, "warming": 80.0, "warn": 100.0,
                                          "hot": 105.0}}

    def test_full_calibration_not_approx(self):
        g = wv._a1_gauges(None, None, False, None, NOW,
                          coolant_gauge_last=(84.6, NOW - 2),
                          coolant_gauge_state={"calibration": "full"})
        assert g["coolant"]["approx"] is False

    def test_obd_wins(self):
        g = wv._a1_gauges(None, (90.0, NOW - 1), False, None, NOW,
                          coolant_gauge_last=(70.0, NOW - 1),
                          coolant_gauge_state={"calibration": "full"})
        assert g["coolant"]["source"] == "sensor" and g["coolant"]["c"] == 90

    def test_stale_or_bad_gauge_ignored(self):
        for last in ((70.0, NOW - wv.A1_GAUGE_FRESH_S - 1), (float("nan"), NOW),
                     (True, NOW), ("70", NOW), None):
            g = wv._a1_gauges(None, None, False, None, NOW, coolant_gauge_last=last)
            assert g["coolant"]["source"] == "none", last

    def test_live_spec_obd_first(self):
        topics = [t for t, _src in wv._LIVE_SPECS["coolant"][0]]
        assert topics == ["obd.coolant_temp", "vehicle.coolant_temp"]


class TestGaugesSummary:
    def test_none_without_modules(self):
        assert wv._gauges_summary(None, None, None, None, NOW) is None

    def test_whitelists_and_ranges(self):
        fuel = {"calibrated": True, "ratio": 0.5, "pct": 50.0,
                "points": {"empty": 0.9, "evil": 0.3, "full": "x"}, "extra": "<b>"}
        coolant = {"calibration": "<script>", "temp_c": 999, "ratio": 0.4,
                   "cold": {"temp_c": 5, "ts": NOW, "auto": "yes"}, "warm": "x",
                   "warm_c": 88, "pending": "rm -rf", "obd": 1}
        out = wv._gauges_summary(fuel, coolant, ({"f": 500, "t": 400, "v": 300}, NOW - 1),
                                 True, NOW)
        assert out["connected"] is True
        assert out["fuel"]["points"] == {"empty": 0.9} and "extra" not in out["fuel"]
        c = out["coolant"]
        assert c["calibration"] == "none" and c["temp_c"] is None and c["pending"] == ""
        assert c["cold"]["auto"] is False and c["warm"] is None and c["obd"] is False
        assert out["supply_v"] is None or isinstance(out["supply_v"], float)

    def test_stale_raw_no_supply(self):
        out = wv._gauges_summary({}, None, ({"f": 1, "t": 1, "v": 300}, NOW - 100), True, NOW)
        assert out["supply_v"] is None


def _web(tmp_path, monkeypatch, *, fuel=True, coolant=True):
    from pathlib import Path

    from src.core.config import BCMConfig
    root = Path(__file__).resolve().parent.parent
    cfg = BCMConfig(config_path=str(root / "config" / "bcm_config_test.yaml"),
                    platform_override="x86", local_path=tmp_path / "local.yaml", env={})
    saved = []
    cfg.save = lambda path=None: saved.append(True) or True
    bus = EventBus()
    clock = Clock()
    fs = cg = None
    if fuel:
        fs = FuelSender(cfg, bus, clock=clock)
    monkeypatch.setattr(fsm, "_INSTANCE", fs)
    if coolant:
        cg = CoolantGauge(cfg, bus, clock=clock, wall=Clock(NOW),
                          state_path=str(tmp_path / "coolant.json"))
    monkeypatch.setattr(cgm, "_INSTANCE", cg)
    viewer = wv.WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    return SimpleNamespace(cfg=cfg, saved=saved, bus=bus, clock=clock, fs=fs, cg=cg,
                           client=viewer._build_app().test_client())


LAN = {"environ_base": {"REMOTE_ADDR": "10.0.0.23"},
       "environ_overrides": {"HTTP_HOST": "10.0.0.1:5002"}}


class TestGaugeApi:
    def test_fuel_point_saved(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        _feed(web.fs, web.clock, 0.85)
        res = web.client.post("/api/gauges/fuel_point", json={"point": "empty"})
        assert res.status_code == 200, res.get_json()
        assert res.get_json()["points"] == {"empty": 0.85}
        assert web.cfg.get("fuel_sender.gauge_points") == {"empty": 0.85} and web.saved

    def test_fuel_point_rate_limited_and_released_on_error(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        res = web.client.post("/api/gauges/fuel_point", json={"point": "empty"})
        assert res.status_code == 409 and res.get_json()["error"] == "no_reading"
        _feed(web.fs, web.clock, 0.85)
        assert web.client.post("/api/gauges/fuel_point",
                               json={"point": "empty"}).status_code == 200
        assert web.client.post("/api/gauges/fuel_point",
                               json={"point": "clear"}).status_code == 429

    def test_fuel_point_validation(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        for body in ({"point": "x"}, {"point": "empty", "more": 1}, {"point": 1}, [], "x"):
            res = web.client.post("/api/gauges/fuel_point", json=body)
            assert res.status_code == 400, body
        assert web.saved == []

    def test_lan_refused(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        assert web.client.post("/api/gauges/fuel_point", json={"point": "clear"},
                               **LAN).status_code == 403
        assert web.client.post("/api/gauges/coolant", json={"action": "clear"},
                               **LAN).status_code == 403

    def test_not_running(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch, fuel=False, coolant=False)
        assert web.client.post("/api/gauges/fuel_point",
                               json={"point": "clear"}).status_code == 409
        assert web.client.post("/api/gauges/coolant",
                               json={"action": "clear"}).status_code == 409

    def test_coolant_warm_saved(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        _feed(web.cg, web.clock, 0.2, n=15)
        res = web.client.post("/api/gauges/coolant", json={"action": "warm"})
        assert res.status_code == 200, res.get_json()
        assert web.cfg.get("coolant_gauge.warm")["temp_c"] == 88.0
        assert web.cfg.get("coolant_gauge.cold") is None and web.saved

    def test_coolant_errors(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        res = web.client.post("/api/gauges/coolant", json={"action": "cold"})
        assert res.status_code == 409 and res.get_json()["error"] == "no_reading"
        assert web.client.post("/api/gauges/coolant",
                               json={"action": "boil"}).status_code == 400
        assert web.saved == []

    def test_payload_has_gauges(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        _feed(web.fs, web.clock, 0.5, n=2)
        viewer = wv.WebViewer(host="127.0.0.1", port=5099, event_bus=web.bus, config=web.cfg)
        data = viewer._get_dashboard_data()
        assert data["gauges"]["fuel"]["ratio"] == 0.5
        assert math.isfinite(data["gauges"]["fuel"]["ratio"])
