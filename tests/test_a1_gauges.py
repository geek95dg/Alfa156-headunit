"""A1 side bars payload (web_viewer._a1_gauges): only fresh, real sources;
the refuel-log estimate as a fallback for fuel; "none" otherwise — never the
old payload defaults (fuel 50 %, coolant 0 °C)."""

from src.dashboard.web_viewer import (A1_COOLANT_FRESH_S, A1_FUEL_FRESH_S,
                                      A1_RANGE_DEFAULT_L100, _a1_gauges,
                                      a1_fuel_default_l100, a1_fuel_range)

NOW = 1_800_000_000.0
LOG = {"running": True, "fuel_left_est_l": 29.0, "tank_capacity_l": 58.0}
# Colour zones every payload carries (defaults: config/bcm_config.yaml a1_gauges).
ZONES = {"cold": 60.0, "warming": 80.0, "warn": 100.0, "hot": 105.0}
NO_RANGE = {"range_km": None, "range_basis": None, "range_l100": None, "range_approx": False}


def test_no_source_is_none():
    g = _a1_gauges(None, None, False, None, NOW)
    assert g == {"fuel": {"source": "none", "pct": None, "litres": None, "reserve_pct": None,
                          "amber_pct": 27.0, **NO_RANGE},
                 "coolant": {"source": "none", "c": None, "zones": ZONES}}


def test_fresh_sensor_values():
    g = _a1_gauges((61.4, NOW - 5), (88.6, NOW - 1), False, LOG, NOW)
    # Range: 61.4 % of the log's 58 l tank = 35.6 l (also sent, for the dial's
    # readout) at the default 7 l/100.
    assert g["fuel"] == {"source": "sensor", "pct": 61, "litres": 35.6, "reserve_pct": None,
                         "amber_pct": 27.0, "range_km": 510, "range_basis": "default",
                         "range_l100": 7.0, "range_approx": True}
    assert g["coolant"] == {"source": "sensor", "c": 89, "zones": ZONES}


def test_simulation_marks_demo():
    g = _a1_gauges((40, NOW), (70, NOW), True, None, NOW)
    assert g["fuel"]["source"] == "demo" and g["coolant"]["source"] == "demo"


def test_stale_sensor_falls_back_to_estimate():
    g = _a1_gauges((80, NOW - A1_FUEL_FRESH_S - 1),
                   (90, NOW - A1_COOLANT_FRESH_S - 1), False, LOG, NOW)
    assert g["fuel"] == {"source": "estimate", "pct": 50, "litres": 29.0, "reserve_pct": None,
                         "amber_pct": 27.0, "range_km": 410, "range_basis": "default",
                         "range_l100": 7.0, "range_approx": True}
    assert g["coolant"]["source"] == "none"


def test_estimate_needs_running_log_and_tank():
    for log in (None, {"running": False, "fuel_left_est_l": 10, "tank_capacity_l": 58},
                {"running": True, "fuel_left_est_l": None, "tank_capacity_l": 58},
                {"running": True, "fuel_left_est_l": 10, "tank_capacity_l": 0},
                {"running": True, "fuel_left_est_l": True, "tank_capacity_l": 58}):
        assert _a1_gauges(None, None, False, log, NOW)["fuel"]["source"] == "none", log


def test_garbage_and_out_of_range_rejected():
    bad = [("50", NOW), (True, NOW), (float("nan"), NOW), (150, NOW), (-1, NOW),
           (50, NOW + 10), (50, "x"), (50,), "50"]
    for last in bad:
        assert _a1_gauges(last, None, False, None, NOW)["fuel"]["source"] == "none", last
    for last in [(200, NOW), (-60, NOW), (float("inf"), NOW)]:
        assert _a1_gauges(None, last, False, None, NOW)["coolant"]["source"] == "none", last


def test_payload_has_a1_gauges():
    """Wired into /api/data: a fresh coolant reading shows, the fuel_level
    default of 50 never does."""
    from src.core.event_bus import EventBus
    from src.dashboard.web_viewer import WebViewer

    bus = EventBus()
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=None)
    data = viewer._get_dashboard_data()
    assert data["a1_gauges"]["fuel"]["source"] == "none"
    assert data["a1_gauges"]["coolant"]["source"] == "none"
    bus.publish("obd.coolant_temp", 91.2)
    data = viewer._get_dashboard_data()
    assert data["a1_gauges"]["coolant"] == {"source": "sensor", "c": 91, "zones": ZONES}


# ── fuel range under the A1 fuel gauge (web_viewer.a1_fuel_range) ──────────

MEASURED = {"running": True, "consumption_source": "measured", "avg_l100_effective": 6.2,
            "avg_l100_overall": 6.2, "manual_l100": 8.0}


def test_range_basis_priority():
    # Measured long-term average from the refuel log wins over everything.
    assert a1_fuel_range(31.0, MEASURED, 9.9) == {
        "range_km": 500, "range_basis": "log", "range_l100": 6.2}
    # The log only has the driver's manual figure.
    manual = {"running": True, "consumption_source": "manual", "avg_l100_effective": 5.5}
    assert a1_fuel_range(33.0, manual, 9.9)["range_basis"] == "manual"
    assert a1_fuel_range(33.0, manual, 9.9)["range_km"] == 600
    # Module off: the stored manual value (Settings) still counts.
    off = {"enabled": False, "running": False, "manual_l100": 6.0}
    assert a1_fuel_range(30.0, off, 9.0) == {"range_km": 500, "range_basis": "manual",
                                             "range_l100": 6.0}
    # No log figure at all → trip computer, then the default.
    assert a1_fuel_range(30.0, {"running": True, "consumption_source": None}, 5.0)["range_basis"] == "trip"
    d = a1_fuel_range(35.0, None, None)
    assert d == {"range_km": 500, "range_basis": "default", "range_l100": A1_RANGE_DEFAULT_L100}
    assert a1_fuel_range(35.0, None, None, default_l100=5.0)["range_km"] == 700


def test_range_rounding_and_garbage():
    # 10-km steps (half up): 12.3 l / 7 → 175.7 → 180; 0.2 l → 0.
    assert a1_fuel_range(12.3, None)["range_km"] == 180
    assert a1_fuel_range(0.2, None)["range_km"] == 0
    assert a1_fuel_range(0.0, None)["range_km"] == 0
    for bad in (None, -1, float("nan"), float("inf"), True, "30"):
        assert a1_fuel_range(bad, MEASURED) == {"range_km": None, "range_basis": None,
                                                "range_l100": None}, bad
    # Implausible consumption figures are skipped, never divided by.
    for bad in (0, 0.5, 45, float("nan"), True, "6"):
        r = a1_fuel_range(30.0, {"running": True, "consumption_source": "measured",
                                 "avg_l100_effective": bad, "avg_l100_overall": None}, bad)
        assert r["range_basis"] == "default", bad
    # A nonsense default (only reachable by calling directly) → 7 l/100.
    assert a1_fuel_range(35.0, None, None, default_l100=0)["range_l100"] == A1_RANGE_DEFAULT_L100


def test_range_in_payload_per_source():
    log = dict(LOG, **MEASURED)
    # Sensor: % of the log's tank (58 l): 50 % = 29 l / 6.2 → 467.7 → 470.
    g = _a1_gauges((50, NOW), None, False, log, NOW)["fuel"]
    assert (g["range_km"], g["range_basis"], g["range_approx"]) == (470, "log", False)
    # Demo data gets a range too (it is labelled "demo" anyway).
    assert _a1_gauges((50, NOW), None, True, log, NOW)["fuel"]["range_km"] == 470
    # No log: the configured tank (63 l), then 63 l by default.
    g = _a1_gauges((50, NOW), None, False, None, NOW, tank_l=70.0, trip_l100=5.0)["fuel"]
    assert (g["range_km"], g["range_basis"], g["range_approx"]) == (700, "trip", False)
    g = _a1_gauges((50, NOW), None, False, None, NOW)["fuel"]
    assert (g["range_km"], g["range_basis"], g["range_approx"]) == (450, "default", True)
    # Estimate (litres from the refuel log): approximate even when measured.
    g = _a1_gauges(None, None, False, log, NOW)["fuel"]
    assert (g["source"], g["range_km"], g["range_approx"]) == ("estimate", 470, True)
    # Stale log / no source: no range at all.
    stale = {"running": True, "km_since_stale": True, **MEASURED}
    g = _a1_gauges(None, None, False, stale, NOW)["fuel"]
    assert g["source"] == "stale" and g["range_km"] is None and g["range_approx"] is False
    assert _a1_gauges(None, None, False, None, NOW, trip_l100=6.0)["fuel"]["range_km"] is None


def test_default_l100_from_config():
    assert a1_fuel_default_l100(None) == A1_RANGE_DEFAULT_L100
    assert a1_fuel_default_l100(_cfg({})) == A1_RANGE_DEFAULT_L100
    assert a1_fuel_default_l100(_cfg({"a1_gauges.fuel.default_l100": 6})) == 6.0
    for bad in (True, "6", 1.0, 25, float("nan")):
        assert a1_fuel_default_l100(_cfg({"a1_gauges.fuel.default_l100": bad})) \
            == A1_RANGE_DEFAULT_L100, bad


def test_default_l100_shipped_config():
    from pathlib import Path

    import yaml
    raw = yaml.safe_load((Path(__file__).parent.parent / "config" / "bcm_config.yaml").read_text())
    v = raw["a1_gauges"]["fuel"]["default_l100"]
    assert a1_fuel_default_l100(_cfg({"a1_gauges.fuel.default_l100": v})) == v


def test_viewer_range_wired():
    """/api/data: tank from fuel_sender.*, trip.avg_consumption, config default."""
    from src.core.event_bus import EventBus
    from src.dashboard.web_viewer import WebViewer
    bus = EventBus()
    cfg = _cfg({"fuel_sender.tank_capacity_litres": 60, "a1_gauges.fuel.default_l100": 6.0})
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    bus.publish("obd.fuel_level", 50.0)
    f = viewer._get_dashboard_data()["a1_gauges"]["fuel"]
    assert (f["range_km"], f["range_basis"]) == (500, "default")
    bus.publish("trip.avg_consumption", 5.0)
    f = viewer._get_dashboard_data()["a1_gauges"]["fuel"]
    assert (f["range_km"], f["range_basis"], f["range_approx"]) == (600, "trip", False)


# ── A5 / A7: data.live (web_viewer._live_metrics) ──────────────────────────

def _getter(values):
    return lambda topic: values.get(topic)


def test_live_metrics_empty_is_all_none():
    from src.dashboard.web_viewer import _live_metrics
    out = _live_metrics(_getter({}), False, NOW)
    assert out and all(v is None for v in out.values()), out


def test_live_metrics_sources_and_freshness():
    from src.dashboard.web_viewer import _live_metrics
    out = _live_metrics(_getter({
        "gps.speed": (72.4, NOW - 2),
        "obd.coolant_temp": (90, NOW - 600),          # stale
        "arduino.battery_voltage": (12.71, NOW - 5),
        "obd.battery_voltage": (13.9, NOW - 1),        # lower priority than batt
        "phone.g_force": ({"peak_h_g": 0.42, "calib_ok": True}, NOW - 1),
        "service.tpms_pressures": ([2.3, 2.3, 2.2, 2.2], NOW - 10),
        "performance.timer_result": (11.84, NOW - 99999),
    }), False, NOW)
    assert out["speed"] == {"v": 72.4, "src": "gps"}
    assert out["coolant"] is None
    assert out["battery_v"] == {"v": 12.71, "src": "batt"}
    assert out["g_h"] == {"v": 0.42, "src": "phone"}
    assert out["tpms"] == {"v": [2.3, 2.3, 2.2, 2.2], "src": "tpms"}
    assert out["timer_last"] == {"v": 11.8, "src": "gps"}


def test_live_metrics_rejects_placeholders_and_garbage():
    from src.dashboard.web_viewer import _live_metrics
    out = _live_metrics(_getter({
        "service.tpms_pressures": ([0, 0, 0, 0], NOW),   # the old default
        "phone.g_force": ({"peak_h_g": 0.5, "calib_ok": False}, NOW),
        "obd.rpm": ("900", NOW),
        "obd.speed": (float("nan"), NOW),
        "obd.boost": (True, NOW),
        "service.km_remaining": (4500, NOW + 60),         # timestamp in the future
    }), False, NOW)
    for k in ("tpms", "g_h", "rpm", "speed", "boost", "service_km"):
        assert out[k] is None, k


def test_live_metrics_obd_marked_demo_in_simulation():
    from src.dashboard.web_viewer import _live_metrics
    out = _live_metrics(_getter({"obd.rpm": (2200, NOW), "gps.speed": (50, NOW)}), True, NOW)
    assert out["rpm"]["src"] == "demo"
    assert out["speed"]["src"] == "gps", "GPS is real even with the simulator on"


def test_reserve_pct_passed_and_validated():
    g = _a1_gauges(None, None, False, LOG, NOW, reserve_pct=100 * 8 / 63)
    assert g["fuel"]["reserve_pct"] == 12.7
    for bad in (None, -1, 80, float("nan"), True, "13"):
        assert _a1_gauges(None, None, False, LOG, NOW, reserve_pct=bad)["fuel"]["reserve_pct"] is None


def test_viewer_reserve_from_config():
    from unittest.mock import MagicMock

    from src.core.event_bus import EventBus
    from src.dashboard.web_viewer import WebViewer
    cfg = MagicMock()
    cfg.platform = "x86"
    cfg.get.side_effect = lambda k, d=None: {"fuel_sender.tank_capacity_litres": 63,
                                             "fuel_sender.reserve_litres": 8}.get(k, d)
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=EventBus(), config=cfg)
    assert round(viewer._reserve_pct(), 1) == 12.7


# ── colour zones (config a1_gauges.*, web_viewer.a1_gauge_zones) ────────────

def _cfg(values):
    from unittest.mock import MagicMock
    cfg = MagicMock()
    cfg.platform = "x86"
    cfg.get.side_effect = lambda k, d=None: values.get(k, d)
    return cfg


def test_zones_from_shipped_config():
    """The thresholds shipped in config/bcm_config.yaml are read and valid."""
    from pathlib import Path

    import yaml

    from src.dashboard.web_viewer import a1_gauge_zones
    raw = yaml.safe_load((Path(__file__).parent.parent / "config" / "bcm_config.yaml").read_text())
    block = raw["a1_gauges"]
    flat = {f"a1_gauges.{grp}.{k}": v for grp, sub in block.items() for k, v in sub.items()}
    z = a1_gauge_zones(_cfg(flat))
    assert z == {"fuel_amber_margin_pct": 12.0, "coolant_cold_below_c": 60.0,
                 "coolant_warming_below_c": 80.0, "coolant_warn_above_c": 100.0,
                 "coolant_hot_above_c": 105.0}


def test_zones_custom_and_partial():
    from src.dashboard.web_viewer import A1_ZONE_DEFAULTS, a1_gauge_zones
    assert a1_gauge_zones(None) == A1_ZONE_DEFAULTS
    assert a1_gauge_zones(_cfg({})) == A1_ZONE_DEFAULTS
    z = a1_gauge_zones(_cfg({"a1_gauges.coolant.warn_above_c": 103,
                             "a1_gauges.coolant.hot_above_c": 108}))
    assert z["coolant_warn_above_c"] == 103.0 and z["coolant_hot_above_c"] == 108.0
    assert z["coolant_cold_below_c"] == 60.0, "unset keys keep the default"


def test_zones_garbage_gives_all_defaults():
    from src.dashboard.web_viewer import A1_ZONE_DEFAULTS, a1_gauge_zones
    bad = [{"a1_gauges.fuel.amber_margin_pct": True},
           {"a1_gauges.fuel.amber_margin_pct": "12"},
           {"a1_gauges.fuel.amber_margin_pct": 55},
           {"a1_gauges.fuel.amber_margin_pct": float("nan")},
           {"a1_gauges.coolant.hot_above_c": 200},
           # not increasing: warn above hot
           {"a1_gauges.coolant.warn_above_c": 110, "a1_gauges.coolant.hot_above_c": 105},
           {"a1_gauges.coolant.cold_below_c": 80},
           # one valid key next to a bad one: still all defaults
           {"a1_gauges.coolant.warn_above_c": 98, "a1_gauges.fuel.amber_margin_pct": -1}]
    for values in bad:
        assert a1_gauge_zones(_cfg(values)) == A1_ZONE_DEFAULTS, values


def test_payload_zones_and_amber():
    from src.dashboard.web_viewer import a1_gauge_zones
    z = a1_gauge_zones(_cfg({"a1_gauges.fuel.amber_margin_pct": 10,
                             "a1_gauges.coolant.warn_above_c": 95}))
    g = _a1_gauges(None, (90, NOW), False, LOG, NOW, reserve_pct=100 * 8 / 63, zones=z)
    assert g["fuel"]["amber_pct"] == 22.7, "reserve 12.7 % + 10 points"
    assert g["coolant"]["zones"] == {"cold": 60.0, "warming": 80.0, "warn": 95.0, "hot": 105.0}


def test_viewer_zones_from_config():
    from src.core.event_bus import EventBus
    from src.dashboard.web_viewer import WebViewer
    cfg = _cfg({"fuel_sender.tank_capacity_litres": 63, "fuel_sender.reserve_litres": 8,
                "a1_gauges.fuel.amber_margin_pct": 12, "a1_gauges.coolant.hot_above_c": 110})
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=EventBus(), config=cfg)
    data = viewer._get_dashboard_data()
    assert data["a1_gauges"]["fuel"]["amber_pct"] == 24.7
    assert data["a1_gauges"]["coolant"]["zones"]["hot"] == 110.0


# ── top bar outside temperature (web_viewer._ext_temp) ─────────────────────

def test_ext_temp_sensor_then_weather_never_demo():
    from src.dashboard.web_viewer import EXT_TEMP_SENSOR_FRESH_S, _ext_temp
    live = {"source": "live"}
    assert _ext_temp((3.4, NOW - 10), {"temp": 9}, live, NOW) == (3.4, "sensor")
    # Stale sensor → real weather.
    assert _ext_temp((3.4, NOW - EXT_TEMP_SENSOR_FRESH_S - 1), {"temp": -2.5}, live, NOW) \
        == (-2.5, "weather")
    assert _ext_temp(None, {"temp": 1}, {"source": "cache"}, NOW) == (1.0, "weather")
    # Demo weather (no key / no internet) is never shown as the outside temp.
    assert _ext_temp(None, {"temp": 22}, {"source": "demo"}, NOW) == (None, "")
    assert _ext_temp(None, {"temp": 22}, None, NOW) == (None, "")
    for bad in ("5", True, float("nan"), 120):
        assert _ext_temp(None, {"temp": bad}, live, NOW) == (None, "")
