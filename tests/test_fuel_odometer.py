"""Fuel log without GPS: odometer readings ("Licznik") and manual consumption.

* src/trip/fuel_log.py: validate_odometer / parse_manual_l100, compute_stats
  with the merged odometer timeline (GPS down, odometer + GPS without double
  counting, a reading at the station counts for the fill, manual vs measured,
  the blend, stale km), FuelLog.add_odometer / delete_odometer / list_odometer
  / set_manual_l100, the additive odometer_readings table (no schema bump);
* consumers: GpsTripFeed and RoutePlanner use avg_l100_effective, the A1 bar
  says "?" when the km since the fill are unknown;
* web: POST/DELETE /api/fuel/odometer, POST /api/fuel/settings (kiosk only,
  own rate-limit slots, validation), GET /api/fuel/log odometer_readings,
  _fuel_log_summary whitelist.

Databases live in tmp_path; nothing touches the network or system paths.
"""

import sqlite3
import time
from types import SimpleNamespace

import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.dashboard import web_viewer as wv
from src.dashboard.web_viewer import WebViewer
from src.trip import fuel_log as fl
from src.trip.gps_trip_feed import GpsTripFeed
from src.trip.route_planner import RoutePlanner

T0 = 1_800_000_000.0
H = 3600.0
DAY = 86400.0


class _Cfg:
    def __init__(self, **data):
        self._data = data

    def get(self, key, default=None):
        return self._data.get(key, default)


class _Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def _row(rid, ts, litres, full=True, price=None, odo=None):
    return {"id": rid, "ts": float(ts), "litres": litres, "full": full,
            "price_per_l": price, "odometer_km": odo}


def _reading(rid, ts, km):
    return {"id": rid, "ts": float(ts), "odometer_km": km, "source": "manual"}


def _gps_dead(a, b):
    """The tracker without a single point: 0.0, not None."""
    return 0.0


def _gps_speed(kmh, now):
    """Constant-speed GPS: km = hours in [a, b or now] * kmh."""
    def fn(a, b):
        end = now if b is None else b
        return max(0.0, (end - a) / H * kmh)
    return fn


# ── validation ───────────────────────────────────────────────────────────

class TestValidateOdometer:
    def test_strings_with_comma_and_dot(self):
        for raw, km in (("123456", 123456.0), ("123456,5", 123456.5), (" 10.2 ", 10.2),
                        (98765, 98765.0)):
            clean, err, warn = fl.validate_odometer({"odometer_km": raw})
            assert err == "" and clean == {"odometer_km": km} and warn == []

    @pytest.mark.parametrize("body,code", [
        ([1], "bad_request"), ({}, "odometer_required"), ({"odometer_km": " "}, "odometer_required"),
        ({"odometer_km": -1}, "odometer_range"), ({"odometer_km": "1e5"}, "odometer_range"),
        ({"odometer_km": 2_000_001}, "odometer_range"), ({"odometer_km": True}, "odometer_range"),
        ({"odometer_km": 10 ** 400}, "odometer_range"),
    ])
    def test_rejected(self, body, code):
        assert fl.validate_odometer(body)[1] == code

    def test_bounds_inclusive(self):
        assert fl.validate_odometer({"odometer_km": 0})[1] == ""
        assert fl.validate_odometer({"odometer_km": fl.ODOMETER_MAX})[1] == ""

    def test_backwards_needs_confirmation(self):
        prev = {"km": 50_000, "ts": T0}
        assert fl.validate_odometer({"odometer_km": 49_000}, prev, T0 + H)[1] == "odometer_backwards"
        clean, err, warn = fl.validate_odometer({"odometer_km": 49_000, "confirm_odometer": True},
                                                prev, T0 + H)
        assert err == "" and warn == ["odometer_backwards"]
        # Only a literal true confirms.
        assert fl.validate_odometer({"odometer_km": 49_000, "confirm_odometer": "yes"},
                                    prev, T0 + H)[1] == "odometer_backwards"

    def test_jump_needs_confirmation(self):
        prev = {"km": 50_000, "ts": T0}
        # One hour: 200 km/h + 50 km slack is plausible, an extra digit is not.
        assert fl.validate_odometer({"odometer_km": 50_240}, prev, T0 + H)[1] == ""
        assert fl.validate_odometer({"odometer_km": 50_300}, prev, T0 + H)[1] == "odometer_jump"
        clean, err, warn = fl.validate_odometer({"odometer_km": 500_000, "confirm_odometer": True},
                                                prev, T0 + H)
        assert err == "" and warn == ["odometer_jump"] and clean["odometer_km"] == 500_000

    def test_jump_against_a_full_tank(self):
        # 10 days are plausible by time, but 4000 km since the last full
        # fill do not fit a 63 l tank at 2 l/100 (3150 km).
        prev = {"km": 10_500, "ts": T0}
        assert fl.validate_odometer({"odometer_km": 14_000}, prev, T0 + 10 * DAY,
                                    full_km=10_000, tank_l=63)[1] == "odometer_jump"
        assert fl.validate_odometer({"odometer_km": 13_000}, prev, T0 + 10 * DAY,
                                    full_km=10_000, tank_l=63)[1] == ""

    def test_full_tank_bound_counts_partial_refuels(self):
        # +500 km in 3 days is fine; 3500 km since the full fill exceed one
        # tank (3150 km) but not tank + 20 l of top-ups (4150 km).
        prev = {"km": 103_000, "ts": 0}
        assert fl.validate_odometer({"odometer_km": 103_500}, prev, 3 * DAY,
                                    full_km=100_000)[1] == "odometer_jump"
        assert fl.validate_odometer({"odometer_km": 103_500}, prev, 3 * DAY,
                                    full_km=100_000, added_l=20.0)[1] == ""
        # An extra digit is still caught.
        assert fl.validate_odometer({"odometer_km": 1_035_000}, prev, 3 * DAY,
                                    full_km=100_000, added_l=20.0)[1] == "odometer_jump"
        # Junk added_l never widens the bound.
        for bad in (float("nan"), "50", -100.0, None):
            assert fl.validate_odometer({"odometer_km": 103_500}, prev, 3 * DAY,
                                        full_km=100_000, added_l=bad)[1] == "odometer_jump"

    def test_jump_limit(self):
        assert fl.odometer_jump_limit_km(None) == fl.ODO_JUMP_SLACK_KM
        assert fl.odometer_jump_limit_km(-5) == fl.ODO_JUMP_SLACK_KM      # clock went back
        assert fl.odometer_jump_limit_km(2 * H) == 50 + 400
        assert fl.odometer_jump_limit_km(DAY) == 50 + 1500                # per-day cap
        assert fl.odometer_jump_limit_km(3 * DAY) == 50 + 4500

    def test_refuel_odometer_shares_the_rules(self):
        clean, err, _ = fl.validate_refuel({"litres": 40, "odometer_km": "1000,5"})
        assert err == "" and clean["odometer_km"] == 1000.5
        assert fl.validate_refuel({"litres": 40, "odometer_km": 900},
                                  {"odometer_km": 1000})[1] == "odometer_backwards"


class TestParseManual:
    @pytest.mark.parametrize("raw,value", [
        ("6,5", 6.5), ("7.25", 7.25), (8, 8.0), (2, 2.0), (30, 30.0), (None, None), ("", None),
    ])
    def test_ok(self, raw, value):
        assert fl.parse_manual_l100(raw) == (value, "")

    @pytest.mark.parametrize("raw", [1.9, 30.1, "abc", True, "-5", [6], {"v": 6}, float("nan")])
    def test_rejected(self, raw):
        assert fl.parse_manual_l100(raw) == (None, "manual_range")


# ── compute_stats ────────────────────────────────────────────────────────

class TestOdometerStats:
    def test_gps_down_uses_odometer_delta(self):
        rows = [_row(1, T0, 50, odo=10_000)]
        odo = [_reading(1, T0 + DAY, 10_300)]
        s = fl.compute_stats(rows, _gps_dead, tank_l=63, odo_readings=odo, manual_l100=7.0,
                             now=T0 + 2 * DAY)
        assert s["km_since_full"] == 300.0 and s["km_since_source"] == "odometer"
        assert s["km_since_as_of"] == T0 + DAY and s["km_since_stale"] is False
        assert s["litres_used_est"] == 21.0 and s["fuel_left_est_l"] == 42.0
        assert s["status"] == "manual" and s["consumption_source"] == "manual"
        assert s["avg_l100_effective"] == 7.0 and s["est_range_km"] == 600
        assert s["last_odometer"] == {"km": 10_300, "ts": T0 + DAY}
        assert s["odometer_now_est"] == 10_300
        assert s["last_reading"] == {"id": 1, "km": 10_300, "ts": T0 + DAY}

    def test_odometer_plus_gps_counts_each_km_once(self):
        now = T0 + 5 * H
        rows = [_row(1, T0, 50, odo=10_000)]
        # GPS "drives" 60 km/h all the time; the reading at +2 h says 130 km.
        odo = [_reading(1, T0 + 2 * H, 10_130)]
        s = fl.compute_stats(rows, _gps_speed(60, now), odo_readings=odo, manual_l100=6.0,
                             now=now)
        # 130 from the odometer + GPS only AFTER the reading (3 h * 60 km/h).
        assert s["km_since_full"] == 130 + 180 and s["km_since_source"] == "odometer+gps"
        assert s["odometer_now_est"] == 10_130 + 180

    def test_reading_at_the_station_counts_for_the_fill(self):
        rows = [_row(1, T0, 50), _row(2, T0 + 5 * DAY, 35)]
        odo = [_reading(1, T0 + 600, 10_000), _reading(2, T0 + 5 * DAY - 300, 10_500)]
        s = fl.compute_stats(rows, _gps_dead, odo_readings=odo, now=T0 + 5 * DAY)
        assert s["intervals"][2]["source"] == "odometer" and s["intervals"][2]["l100"] == 7.0
        assert s["status"] == "ok" and s["consumption_source"] == "measured"
        # The reading 5 min before fill 2 is only its odometer: it says
        # nothing about the km since, GPS (0, shortly after) decides.
        assert s["km_since_full"] == 0.0 and s["km_since_source"] == "gps"

    def test_reading_outside_the_window_is_not_the_fills(self):
        rows = [_row(1, T0, 50), _row(2, T0 + 5 * DAY, 35)]
        odo = [_reading(1, T0 + fl.ODO_MATCH_S + 60, 10_000),
               _reading(2, T0 + 5 * DAY - 300, 10_500)]
        s = fl.compute_stats(rows, lambda a, b: 480.0 if b is not None else 0.0,
                             odo_readings=odo, now=T0 + 5 * DAY)
        assert s["intervals"][2]["source"] == "gps"

    def test_readings_feed_calibration(self):
        rows = [_row(1, T0, 50), _row(2, T0 + 5 * DAY, 35)]
        odo = [_reading(1, T0 + 60, 10_000), _reading(2, T0 + 5 * DAY + 60, 10_500)]
        s = fl.compute_stats(rows, lambda a, b: 480.0 if b is not None else 0.0,
                             odo_readings=odo, now=T0 + 5 * DAY + 120)
        assert s["calibration"]["samples"] == 1
        assert s["calibration"]["factor"] == pytest.approx(500 / 480, abs=1e-4)

    def test_reading_before_the_last_full_is_ignored(self):
        now = T0 + 10 * DAY + H
        rows = [_row(1, T0, 50), _row(2, T0 + 10 * DAY, 40)]
        odo = [_reading(1, T0 + 5 * DAY, 10_300)]
        s = fl.compute_stats(rows, _gps_speed(10, now), odo_readings=odo, now=now)
        assert s["km_since_source"] == "gps" and s["km_since_full"] == 10.0

    def test_no_odometer_at_fill_gps_bridges_to_first_reading(self):
        now = T0 + 6 * H
        rows = [_row(1, T0, 50)]
        odo = [_reading(1, T0 + 2 * H, 20_000), _reading(2, T0 + 4 * H, 20_100)]
        s = fl.compute_stats(rows, _gps_speed(30, now), odo_readings=odo, now=now)
        # 2 h GPS (60) + odometer 100 + 2 h GPS after the newest (60).
        assert s["km_since_full"] == 220.0 and s["km_since_source"] == "odometer+gps"

    def test_no_odometer_at_fill_and_no_gps_is_unknown(self):
        # GPS 0 km for longer than STALE_S before the first reading: the km
        # between the fill and that reading are unknown.
        rows = [_row(1, T0, 50)]
        first = T0 + fl.STALE_S + H
        odo = [_reading(1, first, 20_000), _reading(2, first + 2 * H, 20_100)]
        s = fl.compute_stats(rows, _gps_dead, odo_readings=odo, manual_l100=7,
                             now=first + 3 * H)
        assert s["km_since_full"] is None and s["km_since_source"] == "none"
        assert s["km_since_stale"] is True and s["fuel_left_est_l"] is None
        # More readings cannot fix it: the reason sends the driver to the
        # NEXT fill, not to "Licznik".
        assert s["km_since_stale_reason"] == "no_fill_odometer"

    def test_no_fill_odometer_more_readings_never_clear(self):
        rows = [_row(1, T0, 50)]
        first = T0 + fl.STALE_S + H
        for n in range(1, 4):
            odo = [_reading(i, first + i * DAY, 100_000 + 300 * i) for i in range(n)]
            s = fl.compute_stats(rows, _gps_dead, odo_readings=odo, manual_l100=7,
                                 now=first + 5 * DAY)
            assert s["km_since_stale"] is True
            assert s["km_since_stale_reason"] == "no_fill_odometer"
        # The next full fill WITH the odometer ends it.
        rows.append(_row(2, first + 6 * DAY, 40, odo=101_000))
        s = fl.compute_stats(rows, _gps_dead, odo_readings=odo, manual_l100=7,
                             now=first + 6 * DAY + 60)
        assert s["km_since_stale"] is False and s["km_since_stale_reason"] is None

    def test_no_fill_odometer_reading_soon_after_parked_counts(self):
        # The reviewed winter scenario: fill without odometer, GPS 0.0, the
        # first reading 2 h later (parked or no fix — within STALE_S, like
        # the GPS-only rule), the next a day later. No permanent "?".
        rows = [_row(1, T0, 50)]
        odo = [_reading(1, T0 + 2 * H, 100_000), _reading(2, T0 + 24 * H, 100_300)]
        s = fl.compute_stats(rows, _gps_dead, odo_readings=odo, manual_l100=7,
                             now=T0 + 25 * H)
        assert s["km_since_stale"] is False and s["km_since_stale_reason"] is None
        assert s["km_since_full"] == 300.0 and s["km_since_source"] == "odometer"
        assert s["fuel_left_est_l"] == 42.0

    def test_no_fill_odometer_without_tracker_is_unknown(self):
        rows = [_row(1, T0, 50)]
        odo = [_reading(1, T0 + H, 100_000), _reading(2, T0 + 2 * H, 100_050)]
        s = fl.compute_stats(rows, None, odo_readings=odo, now=T0 + 3 * H)
        assert s["km_since_stale"] is True
        assert s["km_since_stale_reason"] == "no_fill_odometer"

    def test_backwards_reading_falls_back_to_gps(self):
        now = T0 + 2 * H
        rows = [_row(1, T0, 50, odo=10_000)]
        odo = [_reading(1, T0 + H, 9_000)]
        s = fl.compute_stats(rows, _gps_speed(50, now), odo_readings=odo, now=now)
        assert s["km_since_source"] == "gps" and s["km_since_full"] == 100.0


class TestStale:
    def test_gps_zero_for_hours_is_unknown_not_full(self):
        rows = [_row(1, T0, 50)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=7, now=T0 + fl.STALE_S + 60)
        assert s["km_since_stale"] is True and s["km_since_full"] is None
        assert s["fuel_left_est_l"] is None and s["est_range_km"] is None
        assert s["in_reserve"] is False
        assert s["km_since_stale_reason"] == "no_gps"

    def test_gps_zero_shortly_after_is_zero(self):
        rows = [_row(1, T0, 50)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=7, now=T0 + H)
        assert s["km_since_stale"] is False and s["km_since_full"] == 0.0
        assert s["fuel_left_est_l"] == 63.0 and s["km_since_source"] == "gps"

    def test_own_fill_odometer_does_not_hide_a_dead_gps(self):
        rows = [_row(1, T0, 50, odo=10_000)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=7, now=T0 + DAY)
        assert s["km_since_stale"] is True and s["fuel_left_est_l"] is None

    def test_a_reading_ends_staleness(self):
        rows = [_row(1, T0, 50, odo=10_000)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=7, now=T0 + DAY,
                             odo_readings=[_reading(1, T0 + DAY - 60, 10_000)])
        assert s["km_since_stale"] is False and s["km_since_full"] == 0.0

    def test_no_tracker_is_not_stale(self):
        s = fl.compute_stats([_row(1, T0, 50)], None, now=T0 + DAY)
        assert s["km_since_stale"] is False and s["km_since_full"] is None
        assert s["km_since_stale_reason"] is None


class TestManualConsumption:
    def test_no_rows_or_no_full(self):
        s = fl.compute_stats([], None, manual_l100=6.5, now=T0)
        assert s["status"] == "empty" and s["avg_l100_effective"] == 6.5
        s = fl.compute_stats([_row(1, T0, 20, full=False)], None, manual_l100=6.5, now=T0)
        assert s["status"] == "need_first_full" and s["fuel_left_est_l"] is None

    def test_one_full_uses_manual(self):
        now = T0 + 2 * H
        s = fl.compute_stats([_row(1, T0, 50)], _gps_speed(50, now), tank_l=60,
                             manual_l100=8.0, now=now)
        assert s["status"] == "manual" and s["consumption_source"] == "manual"
        assert s["litres_used_est"] == 8.0 and s["fuel_left_est_l"] == 52.0
        assert s["est_range_km"] == 650 and s["manual_l100"] == 8.0

    def test_one_measured_interval_is_blended(self):
        rows = [_row(1, T0, 50, odo=10_000), _row(2, T0 + DAY, 35, odo=10_500)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=9.0, now=T0 + DAY)
        # (35 l + 9 l/100 * 300 km) / (500 + 300) km = 7.75 l/100.
        assert s["avg_l100_overall"] == 7.0 and s["avg_l100_effective"] == 7.75
        assert s["consumption_source"] == "measured" and s["consumption_blend"] is True
        assert s["status"] == "ok"

    def test_two_measured_intervals_ignore_manual(self):
        rows = [_row(1, T0, 50, odo=10_000), _row(2, T0 + DAY, 35, odo=10_500),
                _row(3, T0 + 2 * DAY, 40, odo=11_000)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=9.0, now=T0 + 2 * DAY)
        assert s["avg_l100_effective"] == s["avg_l100_overall"] == 7.5
        assert s["consumption_blend"] is False

    def test_measured_without_manual(self):
        rows = [_row(1, T0, 50, odo=10_000), _row(2, T0 + DAY, 35, odo=10_500)]
        s = fl.compute_stats(rows, _gps_dead, now=T0 + DAY)
        assert s["avg_l100_effective"] == 7.0 and s["consumption_source"] == "measured"
        assert s["manual_l100"] is None

    def test_two_fulls_no_distance_with_manual(self):
        # Both fills without odometer, GPS dead: nothing measured, every
        # estimate is manual — the status says so, the hint says why.
        rows = [_row(1, T0, 50), _row(2, T0 + DAY, 35)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=7.0, now=T0 + DAY + 60)
        assert s["status"] == "manual" and s["status_hint"] == "no_distance"
        assert s["consumption_source"] == "manual"
        s = fl.compute_stats(rows, _gps_dead, now=T0 + DAY + 60)
        assert s["status"] == "no_distance" and s["status_hint"] is None

    def test_two_fulls_skipped_with_manual(self):
        rows = [_row(1, T0, 50, odo=10_000), _row(2, T0 + DAY, 35, odo=10_005)]
        s = fl.compute_stats(rows, _gps_dead, manual_l100=7.0, now=T0 + DAY + 60)
        assert s["status"] == "manual" and s["status_hint"] == "intervals_skipped"

    def test_one_full_manual_has_no_hint(self):
        s = fl.compute_stats([_row(1, T0, 50)], _gps_dead, manual_l100=7.0, now=T0 + H)
        assert s["status"] == "manual" and s["status_hint"] is None

    @pytest.mark.parametrize("bad", [1.0, 31.0, float("nan"), "7", True])
    def test_out_of_range_manual_is_ignored(self, bad):
        s = fl.compute_stats([_row(1, T0, 50)], _gps_dead, manual_l100=bad, now=T0)
        assert s["consumption_source"] is None and s["status"] == "need_second_full"

    def test_existing_range_regression(self):
        # Same as test_fuel_log.test_range_uses_tank_and_partial_fills: the
        # new fields do not change the measured estimate.
        rows = [_row(1, T0, 50, odo=10_000), _row(2, T0 + DAY, 35, odo=10_500),
                _row(3, T0 + DAY + 10, 10, full=False)]
        s = fl.compute_stats(rows, lambda a, b: 100.0, tank_l=60, now=T0 + DAY + 20)
        assert s["km_since_full"] == 100.0 and s["fuel_left_est_l"] == 60.0


def _ecu(kms, start=T0, every=60.0):
    return [(start + i * every, float(km)) for i, km in enumerate(kms)]


class TestEcuOdometer:
    """The engine ECU's odometer: other numbers than the dash, same growth."""

    def test_growth_since_the_dash_reading_without_gps(self):
        rows = [_row(1, T0, 50, odo=234_000)]
        s = fl.compute_stats(rows, _gps_dead, ecu_points=_ecu(range(228_500, 228_581)),
                             manual_l100=7.0, now=T0 + DAY)
        assert s["km_since_full"] == 80.0 and s["km_since_source"] == "ecu"
        assert s["odometer_now_est"] == 234_080     # never the ECU's own number

    def test_dash_readings_correct_the_ecu(self):
        # 5 % more on the dash than in the ECU
        rows = [_row(1, T0, 50, odo=100_000)]
        points = _ecu(range(90_000, 90_201))
        odo = [_reading(1, points[100][0], 100_105)]
        s = fl.compute_stats(rows, _gps_dead, ecu_points=points, odo_readings=odo, now=T0 + DAY)
        assert s["ecu_factor"] == 1.05
        assert s["odometer_now_est"] == 100_210
        assert s["km_since_full"] == 210.0 and s["km_since_source"] == "odometer+ecu"

    def test_interval_between_fills(self):
        rows = [_row(1, T0, 50), _row(2, T0 + 400 * 60, 28)]
        s = fl.compute_stats(rows, _gps_dead, ecu_points=_ecu(range(1000, 1401)),
                             now=T0 + 400 * 60)
        assert s["recent"][0]["interval"]["source"] == "ecu"
        assert s["avg_l100_last"] == 7.0

    def test_cable_taken_out_gps_goes_on(self):
        points = _ecu(range(1000, 1061))            # 1 km a minute for an hour
        s = fl.compute_stats([_row(1, T0, 50)], _gps_speed(60, T0 + 3 * H), ecu_points=points,
                             now=T0 + 3 * H)
        assert s["km_since_full"] == 180.0

    def test_fill_after_the_cable_was_taken_out_uses_gps_only(self):
        points = _ecu(range(1000, 1061))
        now = T0 + 5 * H
        s = fl.compute_stats([_row(1, T0 + 3 * H, 50)], _gps_speed(60, now), ecu_points=points,
                             now=now)
        assert s["km_since_full"] == 120.0 and s["km_since_source"] == "gps"
        s = fl.compute_stats([_row(1, T0 + 3 * H, 50)], _gps_dead, ecu_points=points,
                             now=T0 + 4 * DAY)
        assert s["km_since_stale"] is True          # neither knows: "?", not a full tank

    def test_km_driven_with_the_cable_out_come_back_with_it(self):
        points = _ecu(range(1000, 1061)) + [(T0 + 9 * H, 1300.0)]
        s = fl.compute_stats([_row(1, T0, 50)], _gps_dead, ecu_points=points, now=T0 + 9 * H)
        assert s["km_since_full"] == 300.0

    def test_replaced_ecu_with_a_lower_number(self):
        points = _ecu([200_000, 200_010, 50_000, 50_020])
        s = fl.compute_stats([_row(1, T0, 50)], _gps_dead, ecu_points=points, now=T0 + H)
        assert s["km_since_full"] == 30.0

    def test_stored_once_per_kilometre_and_survives_a_restart(self, env):
        assert env.log.add({"litres": 50, "odometer_km": 10_000})["ok"]
        env.log.start()
        for km in (5000.0, 5000.0, 5000.4, 5001.0, 5002.0, float("nan"), -1, True, "x", 9e9):
            env.wall.advance(30)
            env.bus.publish("obd.odometer", km)
        deadline = time.time() + 5
        while time.time() < deadline and env.log.stats()["km_since_full"] != 2.0:
            time.sleep(0.02)
        env.log.stop()
        again = fl.FuelLog(env.bus, env.cfg, wall_clock=env.wall)
        try:
            assert [km for _, km in again._ecu_rows()] == [5000.0, 5001.0, 5002.0]
        finally:
            again.stop()


# ── the module ───────────────────────────────────────────────────────────

@pytest.fixture
def env(tmp_path):
    bus = EventBus()
    wall = _Clock()
    cfg = _Cfg(**{"fuel_log.db_path": str(tmp_path / "fuel.db"),
                  "fuel_log.manual_l100": "6,5"})
    flog = fl.FuelLog(bus, cfg, wall_clock=wall)
    seen = []
    bus.subscribe(fl.STATS_TOPIC, lambda t, v, ts: seen.append(v))
    yield SimpleNamespace(bus=bus, wall=wall, cfg=cfg, log=flog, seen=seen, path=tmp_path)
    flog.stop()


class TestFuelLogOdometer:
    def test_manual_from_config(self, env):
        assert env.log.manual_l100 == 6.5
        bad = fl.FuelLog(env.bus, _Cfg(**{"fuel_log.db_path": str(env.path / "b.db"),
                                          "fuel_log.manual_l100": 99}))
        try:
            assert bad.manual_l100 is None
        finally:
            bad.stop()

    def test_add_persists_and_publishes(self, env):
        assert env.log.add({"litres": 50, "odometer_km": 10_000})["ok"]
        env.wall.advance(DAY)
        r = env.log.add_odometer({"odometer_km": "10300"})
        assert r["ok"] and r["reading"]["odometer_km"] == 10_300 and r["warnings"] == []
        assert env.seen[-1]["km_since_source"] in ("odometer", "odometer+gps")
        assert env.seen[-1]["km_since_full"] == 300.0
        env.log.stop()
        again = fl.FuelLog(env.bus, env.cfg, wall_clock=env.wall)
        try:
            assert [r["odometer_km"] for r in again.list_odometer()] == [10_300]
            assert again.stats()["km_since_full"] == 300.0
        finally:
            again.stop()

    def test_backwards_against_refuel_needs_confirm(self, env):
        env.log.add({"litres": 50, "odometer_km": 10_000})
        env.wall.advance(H)
        assert env.log.add_odometer({"odometer_km": 9_000}) == {"ok": False,
                                                                "error": "odometer_backwards"}
        r = env.log.add_odometer({"odometer_km": 9_000, "confirm_odometer": True})
        assert r["ok"] and r["warnings"] == ["odometer_backwards"]

    def test_partial_refuels_widen_the_tank_bound(self, env):
        env.log.add({"litres": 50, "odometer_km": 100_000})
        for km in (101_000, 102_000, 103_000):
            env.wall.advance(DAY)
            assert env.log.add_odometer({"odometer_km": km})["ok"]
            assert env.log.add({"litres": 25, "full": False})["ok"]
        env.wall.advance(DAY)
        # 3500 km since the full fill: plausible with 75 l of top-ups.
        r = env.log.add_odometer({"odometer_km": 103_500})
        assert r["ok"] and r["warnings"] == []

    def test_db_is_synchronous_full(self, env):
        # Every engine-off is a power cut: a committed reading must survive.
        assert env.log._db.execute("PRAGMA synchronous").fetchone()[0] == 2

    def test_jump_needs_confirm(self, env):
        env.log.add_odometer({"odometer_km": 10_000})
        env.wall.advance(H)
        assert env.log.add_odometer({"odometer_km": 100_000})["error"] == "odometer_jump"
        assert env.log.list_odometer()[0]["odometer_km"] == 10_000

    def test_refuel_checks_against_readings(self, env):
        env.log.add_odometer({"odometer_km": 10_000})
        env.wall.advance(H)
        assert env.log.add({"litres": 40, "odometer_km": 9_000})["error"] == "odometer_backwards"

    def test_delete_newest_only(self, env):
        a = env.log.add_odometer({"odometer_km": 10_000})["reading"]["id"]
        env.wall.advance(H)
        b = env.log.add_odometer({"odometer_km": 10_050})["reading"]["id"]
        assert env.log.delete_odometer(a) == {"ok": False, "error": "not_last"}
        assert env.log.delete_odometer(999) == {"ok": False, "error": "not_found"}
        assert env.log.delete_odometer("1") == {"ok": False, "error": "bad_request"}
        assert env.log.delete_odometer(b) == {"ok": True}
        assert [r["id"] for r in env.log.list_odometer()] == [a]

    def test_clock_behind_keeps_order(self, env):
        env.log.add({"litres": 40})
        env.wall.advance(-DAY)
        r = env.log.add_odometer({"odometer_km": 10_000})
        assert "clock_behind" in r["warnings"]
        assert r["reading"]["ts"] > env.log.list_refuels()[0]["ts"]
        env.wall.advance(-H)
        r2 = env.log.add({"litres": 30})
        assert r2["ok"] and "clock_behind" in r2["warnings"]
        assert r2["refuel"]["ts"] > r["reading"]["ts"]

    def test_set_manual_applies_live(self, env):
        env.log.add({"litres": 50})
        assert env.log.set_manual_l100("8,0") == {"ok": True, "manual_l100": 8.0}
        assert env.seen[-1]["manual_l100"] == 8.0 and env.seen[-1]["status"] == "manual"
        assert env.log.set_manual_l100(50)["error"] == "manual_range"
        assert env.log.manual_l100 == 8.0
        assert env.log.set_manual_l100(None)["ok"] and env.seen[-1]["status"] == "need_second_full"

    def test_old_db_gets_the_table_without_a_version_bump(self, tmp_path):
        path = tmp_path / "old.db"
        db = sqlite3.connect(str(path))
        db.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        db.execute("INSERT INTO schema_version VALUES (1)")
        db.execute("""CREATE TABLE refuels (id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL, litres REAL NOT NULL, price_per_l REAL, odometer_km REAL,
            full INTEGER NOT NULL DEFAULT 1, lat REAL, lon REAL, note TEXT)""")
        db.execute("INSERT INTO refuels (ts, litres, full) VALUES (?, 40, 1)", (T0,))
        db.commit()
        db.close()
        flog = fl.FuelLog(EventBus(), _Cfg(**{"fuel_log.db_path": str(path)}),
                          wall_clock=_Clock(T0 + H))
        try:
            assert flog.add_odometer({"odometer_km": 5000})["ok"]
            assert len(flog.list_refuels()) == 1
        finally:
            flog.stop()
        db = sqlite3.connect(str(path))
        assert db.execute("SELECT version FROM schema_version").fetchall() == [(1,)]
        assert db.execute("SELECT COUNT(*) FROM odometer_readings").fetchone() == (1,)

    def test_newer_schema_is_read_only(self, tmp_path):
        path = tmp_path / "new.db"
        db = sqlite3.connect(str(path))
        db.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        db.execute("INSERT INTO schema_version VALUES (99)")
        db.execute("""CREATE TABLE refuels (id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL, litres REAL NOT NULL, price_per_l REAL, odometer_km REAL,
            full INTEGER NOT NULL DEFAULT 1, lat REAL, lon REAL, note TEXT)""")
        db.commit()
        db.close()
        flog = fl.FuelLog(EventBus(), _Cfg(**{"fuel_log.db_path": str(path)}))
        try:
            assert flog.add_odometer({"odometer_km": 5000}) == {"ok": False, "error": "read_only"}
            assert flog.delete_odometer(1) == {"ok": False, "error": "read_only"}
            assert flog.list_odometer() == [] and flog.stats()["last_odometer"] is None
        finally:
            flog.stop()


# ── consumers ────────────────────────────────────────────────────────────

class TestConsumers:
    def test_gps_trip_feed_prefers_effective(self):
        bus = EventBus()
        feed = GpsTripFeed(bus, None, clock=_Clock(1000.0))
        feed.start()
        bus.publish("fuel.stats", {"avg_l100_effective": 6.5, "avg_l100_overall": None,
                                   "est_range_km": 700})
        assert bus.get_last("trip.avg_consumption")[0] == 6.5
        assert bus.get_last("trip.estimated_range")[0] == 700
        bus.publish("fuel.stats", {"avg_l100_overall": 7.1})      # older payload
        assert bus.get_last("trip.avg_consumption")[0] == 7.1

    def test_route_planner_manual_source(self):
        bus = EventBus()
        planner = RoutePlanner(_Cfg(), bus)
        bus.publish("fuel.stats", {"avg_l100_effective": 6.5, "consumption_source": "manual"})
        assert planner._consumption(None) == (6.5, "manual")
        bus.publish("fuel.stats", {"avg_l100_effective": 7.2, "consumption_source": "measured",
                                   "avg_l100_overall": 7.0})
        assert planner._consumption(None) == (7.2, "log")

    def test_trip_computer_accepts_manual_source(self):
        import inspect
        from src.dashboard import trip_computer
        assert '"manual"' in inspect.getsource(trip_computer.TripComputer)

    def test_a1_bar_says_unknown_when_stale(self):
        g = wv._a1_gauges(None, None, False, {"running": True, "km_since_stale": True,
                                              "fuel_left_est_l": None, "tank_capacity_l": 63},
                          1000.0)
        assert g["fuel"]["source"] == "stale" and g["fuel"]["pct"] is None
        assert g["fuel"]["reason"] == "no_gps"
        g = wv._a1_gauges(None, None, False, {"running": True, "km_since_stale": True,
                                              "km_since_stale_reason": "no_fill_odometer"},
                          1000.0)
        assert g["fuel"]["reason"] == "no_fill_odometer"
        g = wv._a1_gauges(None, None, False, {"running": True, "km_since_stale": True,
                                              "km_since_stale_reason": "<img>"}, 1000.0)
        assert g["fuel"]["reason"] == "no_gps"
        # A fresh sensor still wins.
        g = wv._a1_gauges((40, 995.0), None, False, {"running": True, "km_since_stale": True},
                          1000.0)
        assert g["fuel"]["source"] == "sensor"


# ── web ──────────────────────────────────────────────────────────────────

@pytest.fixture
def web(tmp_path):
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86", local_path=None, env={})
    saves = []
    cfg.save = lambda path=None: saves.append(cfg.get("fuel_log.manual_l100")) or True
    cfg.set("modules.fuel_log", True)
    flog = fl.FuelLog(bus, _Cfg(**{"fuel_log.db_path": str(tmp_path / "f.db")}))
    flog.start()
    bus.publish(fl.INTERNALS_TOPIC, {"fuel_log": flog})
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    client = viewer._build_app().test_client()
    yield SimpleNamespace(bus=bus, cfg=cfg, viewer=viewer, client=client, log=flog, saves=saves)
    flog.stop()


def _lan(addr="10.0.0.23"):
    return {"environ_base": {"REMOTE_ADDR": addr},
            "environ_overrides": {"HTTP_HOST": "10.0.0.1:5002"}}


class TestOdometerRoutes:
    def test_post_201_then_rate_limited_own_slot(self, web):
        res = web.client.post("/api/fuel/odometer", json={"odometer_km": "123456,5"})
        assert res.status_code == 201
        body = res.get_json()
        assert body["ok"] and body["reading"]["odometer_km"] == 123456.5 and body["warnings"] == []
        assert set(body["reading"]) == {"id", "ts", "odometer_km"}
        res = web.client.post("/api/fuel/odometer", json={"odometer_km": 123460})
        assert res.status_code == 429 and res.headers["Retry-After"]
        # A refuel right after a reading is not throttled by it.
        assert web.client.post("/api/fuel/refuel", json={"litres": 40}).status_code == 201

    @pytest.mark.parametrize("body,code", [
        ({}, "odometer_required"), ({"odometer_km": -3}, "odometer_range"),
        ({"odometer_km": "12a"}, "odometer_range"),
    ])
    def test_bad_input_is_400(self, web, body, code):
        res = web.client.post("/api/fuel/odometer", json=body)
        assert res.status_code == 400 and res.get_json()["error"] == code

    def test_backwards_then_confirmed_retry_not_throttled(self, web):
        web.client.post("/api/fuel/refuel", json={"litres": 40, "odometer_km": 10_000})
        res = web.client.post("/api/fuel/odometer", json={"odometer_km": 9_000})
        assert res.status_code == 400 and res.get_json()["error"] == "odometer_backwards"
        res = web.client.post("/api/fuel/odometer", json={"odometer_km": 9_000,
                                                          "confirm_odometer": True})
        assert res.status_code == 201 and res.get_json()["warnings"] == ["odometer_backwards"]

    def test_extra_fields_are_dropped(self, web):
        res = web.client.post("/api/fuel/odometer",
                              json={"odometer_km": 5000, "source": "<x>", "ts": 1})
        assert res.status_code == 201
        assert web.log.list_odometer()[0]["source"] == "manual"
        assert web.log.list_odometer()[0]["ts"] != 1

    def test_kiosk_only(self, web):
        assert web.client.post("/api/fuel/odometer", json={"odometer_km": 5000},
                               **_lan()).status_code == 403
        assert web.client.post("/api/fuel/odometer", json={"odometer_km": 5000},
                               headers={"Origin": "http://evil.example"}).status_code == 403
        assert web.client.delete("/api/fuel/odometer/1", **_lan()).status_code == 403
        assert web.client.post("/api/fuel/settings", json={"manual_l100": 6},
                               **_lan()).status_code == 403
        assert web.log.list_odometer() == [] and web.saves == []

    def test_not_running_and_too_large(self, web):
        big = {"odometer_km": 5000, "x": "y" * 5000}
        assert web.client.post("/api/fuel/odometer", json=big).status_code == 413
        assert web.client.post("/api/fuel/odometer", json=[1]).status_code == 400
        web.bus.publish(fl.INTERNALS_TOPIC, {})
        assert web.client.post("/api/fuel/odometer", json={"odometer_km": 1}).status_code == 409
        assert web.client.delete("/api/fuel/odometer/1").status_code == 409

    def test_delete(self, web, monkeypatch):
        monkeypatch.setattr(wv, "_FUEL_MIN_INTERVAL_S", 0.0)
        a = web.client.post("/api/fuel/odometer",
                            json={"odometer_km": 5000}).get_json()["reading"]["id"]
        time.sleep(0.01)
        b = web.client.post("/api/fuel/odometer",
                            json={"odometer_km": 5010}).get_json()["reading"]["id"]
        assert web.client.delete(f"/api/fuel/odometer/{a}").status_code == 409
        assert web.client.delete("/api/fuel/odometer/777").status_code == 404
        assert web.client.delete("/api/fuel/odometer/99999999999").status_code == 404
        assert web.client.delete(f"/api/fuel/odometer/{b}").status_code == 200
        assert [r["id"] for r in web.log.list_odometer()] == [a]

    def test_undo_right_after_saving_is_not_throttled(self, web):
        rid = web.client.post("/api/fuel/odometer",
                              json={"odometer_km": 5000}).get_json()["reading"]["id"]
        assert web.client.delete(f"/api/fuel/odometer/{rid}").status_code == 200
        assert web.log.list_odometer() == []

    def test_log_lists_readings(self, web, monkeypatch):
        monkeypatch.setattr(wv, "_FUEL_MIN_INTERVAL_S", 0.0)
        web.client.post("/api/fuel/refuel", json={"litres": 50, "odometer_km": 1000})
        web.client.post("/api/fuel/odometer", json={"odometer_km": 1040})
        body = web.client.get("/api/fuel/log").get_json()
        assert [r["odometer_km"] for r in body["odometer_readings"]] == [1040]
        assert set(body["odometer_readings"][0]) == {"id", "ts", "odometer_km"}
        assert body["stats"]["last_odometer"]["km"] == 1040
        assert body["stats"]["last_reading"]["km"] == 1040


class TestFuelSettingsRoute:
    def test_saves_and_applies(self, web):
        res = web.client.post("/api/fuel/settings", json={"manual_l100": "6,5"})
        body = res.get_json()
        assert res.status_code == 200 and body == {"ok": True, "manual_l100": 6.5,
                                                   "persisted": True, "applied": True}
        assert web.cfg.get("fuel_log.manual_l100") == 6.5 and web.saves == [6.5]
        assert web.log.manual_l100 == 6.5
        assert web.bus.get_last(fl.STATS_TOPIC)[0]["manual_l100"] == 6.5

    def test_clear(self, web, monkeypatch):
        monkeypatch.setattr(wv, "_FUEL_MIN_INTERVAL_S", 0.0)
        web.client.post("/api/fuel/settings", json={"manual_l100": 7})
        res = web.client.post("/api/fuel/settings", json={"manual_l100": None})
        assert res.status_code == 200 and res.get_json()["manual_l100"] is None
        assert web.cfg.get("fuel_log.manual_l100") is None and web.log.manual_l100 is None

    @pytest.mark.parametrize("body,code", [
        ({"manual_l100": 1}, "manual_range"), ({"manual_l100": "abc"}, "manual_range"),
        ({"manual_l100": 6, "tank": 10}, "bad_request"), ({}, "bad_request"),
    ])
    def test_bad_input(self, web, body, code):
        res = web.client.post("/api/fuel/settings", json=body)
        assert res.status_code == 400 and res.get_json()["error"] == code
        assert web.saves == []

    def test_rate_limited_on_its_own_slot(self, web):
        assert web.client.post("/api/fuel/settings", json={"manual_l100": 6}).status_code == 200
        assert web.client.post("/api/fuel/settings", json={"manual_l100": 7}).status_code == 429
        assert web.client.post("/api/fuel/odometer", json={"odometer_km": 5}).status_code == 201

    def test_saved_even_without_the_module(self, web):
        web.bus.publish(fl.INTERNALS_TOPIC, {})
        res = web.client.post("/api/fuel/settings", json={"manual_l100": 8})
        assert res.status_code == 200 and res.get_json()["applied"] is False
        assert web.saves == [8.0]

    def test_save_failure_reported(self, web):
        def boom(path=None):
            raise OSError("disk")
        web.cfg.save = boom
        res = web.client.post("/api/fuel/settings", json={"manual_l100": 8})
        assert res.status_code == 200 and res.get_json()["persisted"] is False


class TestSummaryWhitelist:
    def test_not_running_carries_the_stored_manual(self):
        cfg = _Cfg(**{"modules.fuel_log": True, "fuel_log.manual_l100": "6,25"})
        out = wv._fuel_log_summary(cfg, None)
        assert out == {"enabled": True, "running": False, "manual_l100": 6.25}
        for bad in (99, "abc", None, float("nan")):
            out = wv._fuel_log_summary(_Cfg(**{"fuel_log.manual_l100": bad}), None)
            assert out["manual_l100"] is None
        assert wv._fuel_log_summary(None, None)["manual_l100"] is None

    def test_stale_reason_and_hint_whitelisted(self):
        out = wv._fuel_log_summary(None, {"km_since_stale": True,
                                          "km_since_stale_reason": "no_fill_odometer",
                                          "status": "manual", "status_hint": "no_distance"})
        assert out["km_since_stale_reason"] == "no_fill_odometer"
        assert out["status_hint"] == "no_distance"
        out = wv._fuel_log_summary(None, {"km_since_stale_reason": "<x>", "status_hint": "<y>"})
        assert out["km_since_stale_reason"] is None and out["status_hint"] is None

    def test_new_fields_pass(self):
        out = wv._fuel_log_summary(None, {
            "status": "manual", "avg_l100_effective": 6.5, "consumption_source": "manual",
            "consumption_blend": False, "manual_l100": 6.5, "km_since_source": "odometer+gps",
            "km_since_as_of": T0, "km_since_stale": False,
            "last_odometer": {"km": 10_300, "ts": T0}, "odometer_now_est": 10_350,
            "last_reading": {"id": 4, "km": 10_300, "ts": T0}})
        assert out["status"] == "manual" and out["avg_l100_effective"] == 6.5
        assert out["consumption_source"] == "manual" and out["km_since_source"] == "odometer+gps"
        assert out["km_since_as_of"] == T0 and out["last_odometer"] == {"km": 10_300, "ts": T0}
        assert out["odometer_now_est"] == 10_350
        assert out["last_reading"] == {"id": 4, "km": 10_300, "ts": T0}

    def test_bad_values_are_dropped(self):
        out = wv._fuel_log_summary(None, {
            "avg_l100_effective": "6", "consumption_source": "<script>",
            "consumption_blend": "yes", "manual_l100": float("inf"),
            "km_since_source": "<img>", "km_since_as_of": "x", "km_since_stale": "true",
            "last_odometer": {"km": "<b>", "ts": 1}, "odometer_now_est": -5,
            "last_reading": {"id": True, "km": 5}})
        assert out["avg_l100_effective"] is None and out["consumption_source"] is None
        assert out["consumption_blend"] is False and out["manual_l100"] is None
        assert out["km_since_source"] == "none" and out["km_since_as_of"] is None
        assert out["km_since_stale"] is False and out["last_odometer"] is None
        assert out["odometer_now_est"] is None and out["last_reading"] is None
        assert wv._fuel_log_summary(None, {"last_reading": "x"})["last_reading"] is None
