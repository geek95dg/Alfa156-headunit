"""Screen brightness through the panel's OSD keys: src/power/osd_brightness.py
(the counting driver) and its use as backend ``osd`` in src/power/brightness.py,
plus the Pro Micro light sensor as the first light source.

Fake clock, fake sender (records the commands; the board's replies are
injected as ``promicro.osd`` events) — nothing real is written anywhere.
"""

from types import SimpleNamespace

import pytest

from src.core.event_bus import EventBus
from src.dashboard import web_viewer as wv
from src.power import brightness as br
from src.power import osd_brightness as osd
from src.power.brightness import BrightnessController, TOPIC_DIM
from src.power.osd_brightness import OsdDriver, OsdSettings, pct_to_step


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class Board:
    """Records commands; ``ok`` False = the writer refused / port closed."""

    def __init__(self):
        self.sent = []
        self.ok = True

    def __call__(self, line):
        assert br_whitelisted(line), line
        self.sent.append(line)
        return self.ok


def br_whitelisted(line):
    from src.input.promicro_serial import valid_command
    return valid_command(line)


def _driver(**kw):
    clock = FakeClock()
    board = Board()
    s = OsdSettings(**{"steps": 20, "floor_pct": 15, "home": "auto", **kw})
    d = OsdDriver(s, board, clock)
    d.on_link(True)
    d.set_active(True)
    clock.advance(osd.SETTLE_S)
    return d, board, clock


def _finish(d, cmd):
    """The board accepts ``cmd`` and finishes it."""
    key = cmd.split()[1]
    d.on_status({"state": "ack", "key": key, "n": int(cmd.split()[2])})
    d.on_status({"state": "idle", "key": "", "n": 0})


# ── pure mapping ─────────────────────────────────────────────────────────

class TestMapping:
    def test_floor_and_top(self):
        s = OsdSettings(steps=20, floor_pct=15)
        assert pct_to_step(15, s) == 1 and pct_to_step(0, s) == 1      # never level 0
        assert pct_to_step(100, s) == 20
        assert pct_to_step(57.5, s) == 1 + round(0.5 * 19)

    def test_min_step_and_css_below(self):
        s = OsdSettings(steps=10, floor_pct=15, min_step=3, css_below_pct=40)
        assert pct_to_step(20, s) == 3 and pct_to_step(40, s) == 3
        assert pct_to_step(100, s) == 10

    def test_uncalibrated(self):
        assert pct_to_step(50, OsdSettings()) == 0


# ── the driver ───────────────────────────────────────────────────────────

class TestDriver:
    def test_uncalibrated_sends_nothing(self):
        d, board, _ = _driver(steps=0)
        assert not d.set_target(50, force=True)
        assert d.step() is None and board.sent == []
        assert d.snapshot()["state"] == "uncalibrated"

    def test_settle_then_home_towards_the_nearer_end_then_target(self):
        clock = FakeClock()
        board = Board()
        d = OsdDriver(OsdSettings(steps=20, floor_pct=15, home="auto"), board, clock)
        d.on_link(True)
        d.set_active(True)
        d.set_target(20, force=True)                  # night: low target
        assert d.step() == pytest.approx(osd.SETTLE_S)   # waits for the first reading
        assert board.sent == []
        clock.advance(osd.SETTLE_S)
        assert d.step() == 0.0 and board.sent == ["OSD DN 22"]     # steps + 2, darker end
        assert d.snapshot()["state"] == "homing"
        _finish(d, "OSD DN 22")
        assert d.snapshot()["level"] == 0
        d.step()
        assert board.sent[-1] == "OSD UP 2"           # 20 % → step 2, straight on
        _finish(d, "OSD UP 2")
        assert d.snapshot() == {"state": "ready", "level": 2, "steps": 20, "target": 2}

    def test_day_target_homes_up(self):
        d, board, _ = _driver()
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD UP 22"]
        _finish(d, "OSD UP 22")
        d.step()
        assert board.sent[-1] == "OSD DN 2"          # 90 % → 18 of 20

    def test_home_up_forced_and_swapped_key(self):
        d, board, _ = _driver(home="up", brighter_key="left")
        d.set_target(20, force=True)
        d.step()
        assert board.sent == ["OSD DN 22"]           # "up" = brighter = DN when swapped
        _finish(d, "OSD DN 22")
        d.step()
        assert board.sent[-1] == "OSD UP 18"         # darker by 18 (20 → 2)

    def test_stale_idle_without_ack_is_ignored(self):
        d, board, _ = _driver()
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "idle", "key": "", "n": 0})   # left over from before
        assert d.snapshot()["state"] == "homing" and d.snapshot()["level"] is None

    def test_one_command_at_a_time(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        clock.advance(0.5)
        assert d.step() > 0 and board.sent == ["OSD DN 22"]

    def test_hysteresis_and_min_interval_for_auto_targets(self):
        d, board, clock = _driver()
        d.set_target(50, force=True)
        d.step()
        _finish(d, board.sent[-1])
        d.step()
        _finish(d, board.sent[-1])
        n = len(board.sent)
        assert not d.set_target(55)                  # < 10 pp: ignored
        assert d.step() is None or len(board.sent) == n
        assert d.set_target(70)                      # >= 10 pp
        wait = d.step()
        assert len(board.sent) == n and 0 < wait <= 15.0      # min interval
        clock.advance(wait)
        d.step()
        assert len(board.sent) == n + 1 and board.sent[-1].startswith("OSD UP ")

    def test_manual_target_applies_at_once(self):
        d, board, clock = _driver()
        d.set_target(50, force=True)
        d.step()
        _finish(d, board.sent[-1])
        d.step()
        _finish(d, board.sent[-1])
        assert d.set_target(56, force=True)          # 6 pp: under the hysteresis, still applied
        d.step()                                     # and without the 15 s spacing
        assert board.sent[-1] == "OSD UP 1"

    def test_timeout_queries_then_fails_and_backs_off(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        clock.advance(22 * 0.2 + osd.DEADLINE_MARGIN_S + 0.1)
        d.step()
        assert board.sent[-1] == "OSD?"
        clock.advance(osd.QUERY_WAIT_S + 0.1)
        d.step()
        snap = d.snapshot()
        assert snap["state"] == "error" and snap["level"] is None
        n = len(board.sent)
        assert d.step() == pytest.approx(osd.BACKOFF_MIN_S)
        assert len(board.sent) == n

    def test_busy_answer_while_running_extends_the_deadline(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "ack", "key": "DN", "n": 22})
        clock.advance(22 * 0.2 + osd.DEADLINE_MARGIN_S + 0.1)
        d.step()                                       # OSD?
        d.on_status({"state": "busy", "key": "", "n": 4})
        assert d.step() > 0 and d.snapshot()["state"] == "homing"
        clock.advance(osd.QUERY_WAIT_S + 0.5)          # past the query window: still ours
        n = len(board.sent)
        assert d.step() > 0 and d.snapshot()["state"] == "homing"
        assert len(board.sent) == n                    # nothing new sent meanwhile
        d.on_status({"state": "idle", "key": "", "n": 0})
        assert d.snapshot()["level"] == 0 and d.snapshot()["state"] != "error"

    def test_busy_rounds_are_bounded(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "ack", "key": "DN", "n": 22})
        for _ in range(osd.QUERY_ROUNDS_MAX):
            clock.advance(60)
            d.step()
            assert board.sent[-1] == "OSD?"
            d.on_status({"state": "busy", "key": "", "n": 1})
        clock.advance(60)
        d.step()
        assert d.snapshot()["state"] == "error"

    def test_idle_without_ack_after_query_fails_at_once(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()                                       # DN 22, ACK lost
        clock.advance(60)
        d.step()
        assert board.sent[-1] == "OSD?"
        d.on_status({"state": "idle", "key": "", "n": 0})
        assert d.snapshot()["state"] == "error" and d.snapshot()["level"] is None

    def test_refused_command_means_unknown(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "busy", "key": "", "n": 9})   # board busy with something else
        assert d.snapshot()["level"] is None

    @pytest.mark.parametrize("event", ["stop", "link", "busy", "err"])
    def test_uncertainty_forgets_the_level(self, event):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.step()
        if event == "stop":
            d.on_status({"state": "stop", "key": "", "n": 1})
        elif event == "link":
            d.on_link(False)
            assert d.step() is None and d.snapshot()["state"] == "offline"
            d.on_link(True)
            clock.advance(osd.SETTLE_S)
        elif event == "busy":
            d.on_busy(True)
            assert d.step() is None and d.snapshot()["state"] == "busy"
            d.on_busy(False)
        else:
            d.on_status({"state": "err", "key": "RANGE", "n": 0})
            clock.advance(osd.BACKOFF_MIN_S)
        assert d.snapshot()["level"] is None
        d.step()
        assert board.sent[-1] == "OSD DN 22"          # re-home

    def test_err_off_disables_until_reconnect(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "err", "key": "OFF", "n": 0})
        assert d.snapshot()["state"] == "no_osd" and not d.has_work()

    def test_send_failure_backs_off(self):
        d, board, clock = _driver()
        board.ok = False
        d.set_target(20, force=True)
        d.step()
        assert d.snapshot()["level"] is None and d.snapshot()["state"] == "error"

    def test_periodic_rehome_only_when_standing(self):
        d, board, clock = _driver(rehome_s=600.0)
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.step()
        _finish(d, board.sent[-1])
        wait = d.step()
        assert 0 < wait <= 600
        clock.advance(600)
        n = len(board.sent)
        assert d.step() == pytest.approx(osd.REHOME_POLL_S)    # no speed known: waits
        d.on_speed(50.0)
        clock.advance(osd.REHOME_POLL_S)
        assert d.step() > 0 and len(board.sent) == n             # driving: never a sweep
        d.on_speed(0.0)
        d.step()
        assert len(board.sent) == n                              # 50 km/h was < 10 s ago
        clock.advance(osd.SPEED_FRESH_S + 1)
        d.on_speed(0.0)
        d.step()
        assert board.sent[-1] == "OSD DN 22"                     # standing: re-home

    def test_due_rehome_runs_with_a_manual_change(self):
        d, board, clock = _driver(rehome_s=600.0)
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.step()
        _finish(d, board.sent[-1])
        clock.advance(601)
        d.on_speed(80.0)
        d.set_target(30, force=True)
        d.step()
        assert board.sent[-1] == "OSD DN 22"

    def test_stale_speed_is_not_standing(self):
        d, board, clock = _driver(rehome_s=600.0)
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.step()
        _finish(d, board.sent[-1])
        d.on_speed(0.0)
        clock.advance(601)
        n = len(board.sent)
        d.step()
        assert len(board.sent) == n
        for bad in (None, "0", True, float("nan")):
            d.on_speed(bad)
        d.step()
        assert len(board.sent) == n

    # ── 100-step panel (the owner's): long sweeps, holding a key ──────────

    def test_100_steps_home_goes_out_in_two_commands(self):
        d, board, clock = _driver(steps=100, home="up")
        d.set_target(15, force=True)
        d.step()
        assert board.sent == ["OSD UP 64"]
        _finish(d, "OSD UP 64")
        assert d.snapshot()["state"] == "homing" and d.snapshot()["level"] is None
        assert d.overlay_needed() and d.has_work()
        d.step()
        assert board.sent[-1] == "OSD UP 38"          # 64 + 38 = steps + 2
        _finish(d, "OSD UP 38")
        assert d.snapshot()["level"] == 100
        # 99 presses down: both parts at once, no 15 s pause between them
        d.step()
        _finish(d, board.sent[-1])
        d.step()
        _finish(d, board.sent[-1])
        assert board.sent[-2:] == ["OSD DN 64", "OSD DN 35"]
        assert d.snapshot()["level"] == 1 and d.snapshot()["state"] == "ready"

    def test_long_home_restarts_after_new_settings_and_on_lost_part(self):
        from dataclasses import replace
        d, board, clock = _driver(steps=100, home="up")
        d.set_target(50, force=True)
        d.step()
        _finish(d, "OSD UP 64")
        d.update_settings(replace(d.settings, steps=90))
        clock.advance(osd.SETTINGS_SETTLE_S)
        d.step()
        assert board.sent[-1] == "OSD UP 64" and len(board.sent) == 2   # from the start
        _finish(d, "OSD UP 64")
        d.step()
        assert board.sent[-1] == "OSD UP 28"
        clock.advance(60)
        d.step()
        clock.advance(osd.QUERY_WAIT_S + 0.1)
        d.step()
        assert d.snapshot()["state"] == "error"

    def test_leaving_mid_home_releases_in_parts(self):
        d, board, clock = _driver(steps=100, home="down")
        d.set_target(50, force=True)
        d.step()
        _finish(d, "OSD DN 64")
        d.set_active(False)
        d.step()
        assert board.sent[-1] == "OSD UP 64"           # not the rest of the way down
        _finish(d, "OSD UP 64")
        assert d.has_work()
        d.step()
        assert board.sent[-1] == "OSD UP 38"
        _finish(d, "OSD UP 38")
        assert not d.has_work()

    def test_hold_homes_with_one_command(self):
        d, board, clock = _driver(steps=100, home="up", hold_full_s=6.0)
        d.on_features(["OSD", "OSD_HOLD"])
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD HOLD UP 7100"]      # 6 s + 10 % + 0.5 s
        assert d.step() == pytest.approx(7.1 + osd.DEADLINE_MARGIN_S)
        d.on_status({"state": "ack", "key": "HUP", "n": 7100})
        d.on_status({"state": "idle", "key": "", "n": 0})
        assert d.snapshot()["level"] == 100
        d.step()
        assert board.sent[-1] == "OSD DN 12"           # targets are always counted presses

    def test_hold_uses_the_swapped_key(self):
        d, board, _ = _driver(steps=100, home="up", hold_full_s=6.0, brighter_key="left")
        d.on_features(["OSD_HOLD"])
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD HOLD DN 7100"]
        d.on_status({"state": "ack", "key": "HDN", "n": 7100})
        d.on_status({"state": "idle", "key": "", "n": 0})
        assert d.snapshot()["level"] == 100

    @pytest.mark.parametrize("features,hold", [(None, 6.0), (["OSD"], 6.0), (["OSD_HOLD"], 0.0)])
    def test_no_hold_with_old_firmware_or_unmeasured(self, features, hold):
        d, board, _ = _driver(steps=100, home="up", hold_full_s=hold)
        d.on_features(features)
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD UP 64"]

    def test_hold_support_is_forgotten_with_the_link(self):
        d, board, clock = _driver(steps=100, home="up", hold_full_s=6.0)
        d.on_features(["OSD_HOLD"])
        d.on_link(False)
        d.on_link(True)                                # maybe another firmware now
        clock.advance(osd.SETTLE_S)
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD UP 64"]

    def test_long_way_up_goes_over_the_top_only_when_faster_and_close(self):
        d, board, _ = _driver(steps=100, home="down", hold_full_s=6.0)
        d.on_features(["OSD_HOLD"])
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "ack", "key": "HDN", "n": 7100})
        d.on_status({"state": "idle", "key": "", "n": 0})
        d.step()
        _finish(d, board.sent[-1])
        low = d.snapshot()["level"]
        d.set_target(50, force=True)                   # far from the top: presses
        d.step()
        assert board.sent[-1].startswith("OSD UP ")
        _finish(d, board.sent[-1])
        d.set_target(20, force=True)
        d.step()
        _finish(d, board.sent[-1])
        assert d.snapshot()["level"] == low
        d.set_target(95, force=True)                   # near the top: hold, then back
        d.step()
        assert board.sent[-1] == "OSD HOLD UP 7100"
        d.on_status({"state": "ack", "key": "HUP", "n": 7100})
        d.on_status({"state": "idle", "key": "", "n": 0})
        d.step()
        assert board.sent[-1] == "OSD DN 6"            # at once, no min interval
        _finish(d, "OSD DN 6")
        assert d.snapshot()["state"] == "ready"

    # ── the panel's brightness menu (opened by an uncounted Right/Down) ───

    def _ready(self, **kw):
        d, board, clock = _driver(steps=100, home="up", menu_s=10.0, **kw)
        d.set_target(60, force=True)
        for _ in range(4):
            d.step()
            _finish(d, board.sent[-1])
        assert board.sent[:3] == ["OSD UP 1", "OSD UP 64", "OSD UP 38"]    # wake, home
        assert board.sent[3].startswith("OSD DN ")                         # still open
        assert d.snapshot()["state"] == "ready"
        return d, board, clock

    def test_menu_is_opened_before_the_home_and_not_counted(self):
        d, board, clock = _driver(steps=100, home="up", menu_s=10.0)
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD UP 1"]
        assert d.snapshot()["state"] == "homing" and d.overlay_needed()
        _finish(d, "OSD UP 1")
        assert d.snapshot()["level"] is None
        d.step()
        assert board.sent[-1] == "OSD UP 64"

    def test_menu_closed_wakes_without_changing_the_level(self):
        d, board, clock = self._ready()
        level = d.snapshot()["level"]
        clock.advance(30)
        d.set_target(50, force=True)
        d.step()
        assert board.sent[-1] == "OSD UP 1"
        _finish(d, "OSD UP 1")
        assert d.snapshot()["level"] == level
        assert d.step() == 0.0                     # at once: the wake is not a "move"
        assert board.sent[-1] == f"OSD DN {level - d.snapshot()['target']}"

    def test_automatic_move_is_not_delayed_by_its_own_wake(self):
        d, board, clock = self._ready()
        clock.advance(16)
        assert d.set_target(80)
        d.step()
        assert board.sent[-1] == "OSD UP 1"
        _finish(d, "OSD UP 1")
        assert d.step() == 0.0 and board.sent[-1].startswith("OSD UP ") \
            and board.sent[-1] != "OSD UP 1"

    def test_menu_surely_open_needs_no_wake(self):
        d, board, clock = self._ready()
        clock.advance(5)
        d.set_target(50, force=True)
        d.step()
        assert board.sent[-1].startswith("OSD DN ")

    @pytest.mark.parametrize("age", [8.5, 10.0, 11.5])
    def test_around_the_closing_time_a_move_waits(self, age):
        d, board, clock = self._ready()
        clock.advance(age)
        n = len(board.sent)
        d.set_target(50, force=True)
        wait = d.step()
        assert len(board.sent) == n and wait == pytest.approx(12.0 - age)
        clock.advance(wait)
        d.step()
        assert board.sent[-1] == "OSD UP 1"

    def test_hold_home_opens_the_menu_first(self):
        d, board, clock = _driver(steps=100, home="up", menu_s=10.0, hold_full_s=10.1)
        d.on_features(["OSD", "OSD_HOLD"])
        d.set_target(90, force=True)
        d.step()
        _finish(d, "OSD UP 1")
        d.step()
        assert board.sent == ["OSD UP 1", "OSD HOLD UP 11610"]

    def test_wake_is_always_the_right_key(self):
        d, board, _ = _driver(steps=100, home="up", menu_s=10.0, brighter_key="left")
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD UP 1"]          # Right/Down opens, Left brightens
        d, board, _ = _driver(steps=100, home="up", menu_s=10.0)
        d.on_features(["OSD", "OSD_SWAP"])
        d.set_target(90, force=True)
        d.step()
        assert board.sent == ["OSD DN 1"]          # swapped in the firmware

    def test_release_and_failure_open_the_menu(self):
        d, board, clock = self._ready()
        clock.advance(60)
        d.set_active(False)
        d.step()
        assert board.sent[-1] == "OSD UP 1"
        clock.advance(60)                          # no answer
        d.step()
        clock.advance(osd.QUERY_WAIT_S + 0.1)
        d.step()
        assert d.snapshot()["state"] == "error"
        clock.advance(osd.BACKOFF_MIN_S)
        d.step()
        assert board.sent[-1] == "OSD UP 1"
        _finish(d, "OSD UP 1")
        d.step()
        assert board.sent[-1] == "OSD UP 64"

    def test_hold_ms_limits(self):
        assert osd.hold_ms(OsdSettings()) == 0
        assert osd.hold_ms(OsdSettings(hold_full_s=15.0)) == 17000

    def test_timing_sent_once_after_connect(self):
        d, board, clock = _driver(press_ms=150, gap_ms=200)
        d.set_target(20, force=True)
        d.step()
        assert board.sent == ["OSD T 150 200"]
        d.on_status({"state": "ack", "key": "T", "n": 150})
        d.step()
        assert board.sent[-1] == "OSD DN 22"

    def test_leaving_restores_full_backlight(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.set_active(False)
        assert d.has_work()
        d.step()
        assert board.sent[-1] == "OSD UP 22"
        _finish(d, "OSD UP 22")
        assert not d.has_work() and d.snapshot()["state"] == "off"

    def test_request_home(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.step()
        _finish(d, board.sent[-1])
        d.request_home()
        d.step()
        assert board.sent[-1] == "OSD DN 22"

    def test_default_home_up_never_commands_level_zero(self):
        clock = FakeClock()
        board = Board()
        d = OsdDriver(OsdSettings(steps=20, floor_pct=15), board, clock)
        assert d.settings.home == "up"
        d.on_link(True)
        d.set_active(True)
        clock.advance(osd.SETTLE_S)
        d.set_target(0, force=True)                    # darkest wanted
        d.step()
        assert board.sent == ["OSD UP 22"]
        assert d.overlay_needed()                      # sweep up: overlay dims
        _finish(d, "OSD UP 22")
        assert d.overlay_needed()                      # still above the target
        d.step()
        assert board.sent[-1] == "OSD DN 19"           # 20 → 1 (min_step), never 0
        _finish(d, "OSD DN 19")
        assert d.snapshot()["level"] == 1 and not d.overlay_needed()
        for _ in range(3):                             # failures re-home up again
            d.on_status({"state": "stop", "key": "", "n": 0})
            d.step()
            _finish(d, board.sent[-1])
            d.step()
            _finish(d, board.sent[-1])
        assert all(c != "OSD DN 22" for c in board.sent)
        assert d.snapshot()["level"] == 1

    def test_steps_to_zero_releases_with_the_old_count(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.step()
        _finish(d, board.sent[-1])
        d.update_settings(OsdSettings(steps=0, floor_pct=15))
        d.set_active(False)                            # brightness.py: back to css
        assert d.has_work()
        clock.advance(osd.SETTINGS_SETTLE_S)
        d.step()
        assert board.sent[-1] == "OSD UP 22"
        _finish(d, "OSD UP 22")
        assert not d.has_work() and d.snapshot()["state"] == "uncalibrated"

    def test_step_taps_wait_for_the_running_command(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        d.on_status({"state": "ack", "key": "DN", "n": 22})
        for steps in (21, 22, 23):                     # three quick taps
            d.update_settings(OsdSettings(steps=steps, floor_pct=15, home="auto"))
            clock.advance(1.0)
            d.step()
        assert board.sent == ["OSD DN 22"]             # nothing new while it presses
        d.on_status({"state": "idle", "key": "", "n": 0})
        assert d.snapshot()["level"] is None           # stale: only freed the queue
        assert d.snapshot()["state"] != "error"
        clock.advance(osd.SETTINGS_SETTLE_S)
        d.step()
        assert board.sent[-1] == "OSD DN 25"           # one re-home with the last count

    def test_new_step_count_rehomes(self):
        d, board, clock = _driver()
        d.set_target(20, force=True)
        d.step()
        _finish(d, "OSD DN 22")
        d.update_settings(OsdSettings(steps=30, floor_pct=15, home="auto"))
        assert d.step() == pytest.approx(osd.SETTINGS_SETTLE_S)   # debounced
        clock.advance(osd.SETTINGS_SETTLE_S)
        d.step()
        assert board.sent[-1] == "OSD DN 32"

    def test_bad_targets(self):
        d, board, clock = _driver()
        for bad in (None, "50", True, float("nan"), float("inf")):
            assert not d.set_target(bad, force=True)


# ── the controller with backend osd ──────────────────────────────────────

def _ctrl(**auto):
    bus = EventBus()
    clock = FakeClock()
    board = Board()
    dims = []
    bus.subscribe(TOPIC_DIM, lambda t, v, ts: dims.append(v))
    cfg = {"display": {"dashboard": {"brightness": 70}, "auto_brightness": auto}}
    bus.publish("promicro.connected", True)
    ctrl = BrightnessController(cfg, bus, clock=clock, runner=None, which=lambda p: None,
                                i2c_glob=lambda p: [], osd_send=board)
    ctrl.tick()                                     # first evaluation (no thread here)
    return SimpleNamespace(ctrl=ctrl, bus=bus, clock=clock, board=board, dims=dims)


def _drain(m, limit=10):
    for _ in range(limit):
        if m.ctrl.hw_step() != 0.0:
            return


def _ready(m, limit=5):
    """The board finishes each command the controller sends until ready."""
    for _ in range(limit):
        if m.ctrl.state["osd"]["state"] == "ready":
            return
        cmd = m.board.sent[-1]
        m.bus.publish("promicro.osd", {"state": "ack", "key": cmd.split()[1],
                                       "n": int(cmd.split()[2])})
        m.bus.publish("promicro.osd", {"state": "idle", "key": "", "n": 0})
        _drain(m)
    assert m.ctrl.state["osd"]["state"] == "ready"


class TestControllerOsd:
    def test_uncalibrated_keeps_the_overlay(self):
        m = _ctrl(backend="osd")
        st = m.ctrl.state
        assert st["backend"] == "osd" and st["active"] == "css"
        assert st["reason"] == "osd_uncalibrated" and st["osd"]["state"] == "uncalibrated"
        _drain(m)
        assert m.board.sent == []
        assert m.dims[-1]["level"] > 0

    def test_counted_steps_drive_the_panel_without_overlay(self):
        m = _ctrl(backend="osd", osd_steps=20)
        st = m.ctrl.state
        assert st["active"] == "osd"
        # Not homed yet: the panel level is unknown → the overlay dims.
        assert m.dims[-1]["level"] == br.css_level(m.dims[-1]["brightness_pct"],
                                                   m.ctrl.settings.css_max_dim)
        m.clock.advance(osd.SETTLE_S)
        m.ctrl.update_from_lux(5000.0, source="sensor")
        _drain(m)
        assert m.board.sent == ["OSD UP 22"]
        _ready(m)
        assert m.ctrl.state["osd"]["state"] == "ready"
        assert m.dims[-1]["level"] == 0.0            # panel dims, no overlay on top

    def test_offline_board_falls_back_to_the_overlay(self):
        m = _ctrl(backend="osd", osd_steps=20)
        m.clock.advance(osd.SETTLE_S)
        m.ctrl.set_manual(30)
        _drain(m)
        _ready(m)
        assert m.dims[-1]["level"] == 0.0
        m.bus.publish("promicro.connected", False)
        st = m.ctrl.state
        assert st["active"] == "osd" and st["reason"] == "osd_offline"
        assert m.dims[-1]["level"] == br.css_level(30, m.ctrl.settings.css_max_dim)

    @pytest.mark.parametrize("event", ["no_osd", "busy", "error"])
    def test_driver_trouble_falls_back_to_the_overlay(self, event):
        m = _ctrl(backend="osd", osd_steps=20)
        m.clock.advance(osd.SETTLE_S)
        m.ctrl.set_manual(30)
        _drain(m)
        _ready(m)
        if event == "no_osd":
            m.bus.publish("promicro.osd", {"state": "err", "key": "OFF", "n": 0})
        elif event == "busy":
            m.bus.publish("promicro.busy", True)
        else:
            m.bus.publish("promicro.osd", {"state": "stop", "key": "", "n": 1})
        assert m.dims[-1]["level"] == br.css_level(30, m.ctrl.settings.css_max_dim)

    def test_css_below(self):
        m = _ctrl(backend="osd", osd_steps=20, osd_css_below_pct=40, min_pct=15)
        m.clock.advance(osd.SETTLE_S)
        m.ctrl.set_manual(60)
        _drain(m)
        _ready(m)
        assert m.dims[-1]["level"] == 0.0
        m.ctrl.set_manual(20)
        assert m.dims[-1]["level"] > 0               # below 40 %: the overlay helps

    def test_steps_to_zero_restores_the_panel(self):
        m = _ctrl(backend="osd", osd_steps=20)
        m.clock.advance(osd.SETTLE_S)
        m.ctrl.set_manual(30)
        _drain(m)
        _ready(m)
        m.bus.publish("config.changed", {"brightness_osd_steps": 0})
        st = m.ctrl.state
        assert st["active"] == "css" and st["reason"] == "osd_uncalibrated"
        m.clock.advance(osd.SETTINGS_SETTLE_S)
        _drain(m)
        assert m.board.sent[-1] == "OSD UP 22"
        assert m.board.sent.count("OSD UP 22") == 2  # home + the release

    def test_steps_from_settings_switch_it_on(self):
        m = _ctrl(backend="osd")
        m.bus.publish("config.changed", {"brightness_osd_steps": 24})
        st = m.ctrl.state
        assert st["active"] == "osd" and st["osd"]["steps"] == 24
        m.bus.publish("config.changed", {"brightness_osd_key": "left"})
        assert m.ctrl.state["osd"]["brighter_key"] == "left"
        m.bus.publish("config.changed", {"brightness_osd_steps": 121})   # invalid: ignored
        assert m.ctrl.state["osd"]["steps"] == 24

    def test_home_request(self):
        m = _ctrl(backend="osd", osd_steps=20)
        assert m.ctrl.request_osd_home() is True
        m2 = _ctrl(backend="css")
        assert m2.ctrl.request_osd_home() is False

    def test_switch_away_restores(self):
        m = _ctrl(backend="osd", osd_steps=20)
        m.clock.advance(osd.SETTLE_S)
        m.ctrl.set_manual(30)
        _drain(m)
        _ready(m)
        n = m.board.sent.count("OSD UP 22")
        m.ctrl.set_backend("css")
        _drain(m)
        assert m.board.sent.count("OSD UP 22") == n + 1


# ── light sources ────────────────────────────────────────────────────────

class TestLightSources:
    def test_sensor_beats_phone_beats_ldr(self):
        m = _ctrl()
        m.ctrl.update_from_sensor(950)               # dark LDR
        assert m.ctrl.state["source"] == "arduino"
        m.ctrl.update_from_lux(3.0)
        assert m.ctrl.state["source"] == "phone"
        m.bus.publish("promicro.lux", 8000.0)
        st = m.ctrl.state
        assert st["source"] == "sensor" and st["lux"] == 8000.0 and st["phone_lux"] == 3.0
        assert st["sensor_lux"] == 8000.0

    def test_priority_from_config(self):
        m = _ctrl(source_priority=["phone", "sensor"])
        m.ctrl.update_from_lux(3.0)
        m.bus.publish("promicro.lux", 8000.0)
        assert m.ctrl.state["source"] == "phone"
        m.ctrl.update_from_sensor(100)              # arduino not in the list
        assert m.ctrl.state["source"] == "phone"

    def test_bad_priority_falls_back(self):
        assert br.parse_priority(["sensor", "sensor"]) is None
        assert br.parse_priority(["nfc"]) is None
        assert br.parse_priority([]) is None
        assert br.parse_priority("sensor") is None
        assert br.load_settings({"display": {"auto_brightness": {"source_priority": ["x"]}}}) \
            .source_priority == br.DEFAULT_PRIORITY

    def test_sensor_gone_stops_trusting_it(self):
        m = _ctrl()
        m.bus.publish("promicro.lux_sensor", "BH1750@0x23")
        m.bus.publish("promicro.lux", 8000.0)
        m.ctrl.update_from_lux(3.0)
        assert m.ctrl.state["source"] == "sensor" and m.ctrl.state["sensor_name"] == "BH1750@0x23"
        m.bus.publish("promicro.lux_sensor", "")
        assert m.ctrl.state["source"] == "phone" and m.ctrl.state["sensor_name"] == ""

    def test_sensor_on_the_nano(self):
        m = _ctrl()
        m.bus.publish("arduino.lux_sensor", "BH1750@0x23")
        m.bus.publish("arduino.lux", 8000.0)
        st = m.ctrl.state
        assert (st["source"], st["lux"], st["sensor_name"]) == ("sensor", 8000.0, "BH1750@0x23")
        # A Pro Micro without a sensor has no say in this.
        m.bus.publish("promicro.lux_sensor", "BH1750@0x23")
        m.bus.publish("promicro.lux_sensor", "")
        assert m.ctrl.state["source"] == "sensor"
        m.bus.publish("arduino.lux_sensor", "")
        assert m.ctrl.state["source"] == "" and m.ctrl.state["sensor_name"] == ""

    def test_two_sensors_do_not_take_turns(self):
        m = _ctrl()
        m.bus.publish("arduino.lux", 8000.0)
        m.bus.publish("promicro.lux", 5.0)
        assert m.ctrl.state["sensor_lux"] == 8000.0
        m.clock.advance(11)                         # the Nano went silent
        m.bus.publish("promicro.lux", 5.0)
        assert m.ctrl.state["sensor_lux"] == 5.0

    def test_sensor_sample_validation(self):
        m = _ctrl()
        for bad in (-1, 300000, float("nan"), "5", True):
            m.bus.publish("promicro.lux", bad)
            m.bus.publish("arduino.lux", bad)
        assert m.ctrl.state["source"] == ""


# ── config parsing and the Settings API ─────────────────────────────────

class TestSettings:
    def test_osd_settings_parse(self):
        s = br.load_settings({"display": {"auto_brightness": {
            "osd_steps": 24, "osd_brighter_key": "left", "osd_min_step": 2, "osd_home": "up",
            "osd_press_ms": 150, "osd_gap_ms": 2001, "osd_rehome_min": 0,
            "osd_css_below_pct": 30}}})
        o = s.osd
        assert (o.steps, o.brighter_key, o.min_step, o.home) == (24, "left", 2, "up")
        assert o.press_ms == 150 and o.gap_ms == 0 and o.rehome_s == 0 and o.css_below_pct == 30

    @pytest.mark.parametrize("raw", [1, 121, -1, True, "20", 20.5])
    def test_bad_steps_stay_off(self, raw):
        s = br.load_settings({"display": {"auto_brightness": {"osd_steps": raw}}})
        assert s.osd.steps == 0

    def test_min_step_below_steps(self):
        s = br.load_settings({"display": {"auto_brightness": {"osd_steps": 4,
                                                              "osd_min_step": 9}}})
        assert s.osd.min_step == 1

    def test_config_api_validation(self):
        ok, err = wv._validate_config_update({"brightness_osd_steps": 24,
                                              "brightness_osd_key": "left",
                                              "brightness_backend": "osd"})
        assert err is None
        assert ("brightness_osd_steps", "display.auto_brightness.osd_steps", 24) in ok
        for bad in ({"brightness_osd_steps": 1}, {"brightness_osd_steps": "24"},
                    {"brightness_osd_steps": True}, {"brightness_osd_steps": 121},
                    {"brightness_osd_key": "up"}, {"brightness_backend": "xrandr"}):
            assert wv._validate_config_update(bad)[1] is not None, bad
        assert wv._validate_config_update({"brightness_osd_steps": 0})[1] is None

    def test_payload_whitelists_osd(self):
        out = wv._auto_brightness_summary({
            "osd": {"state": "<x>", "level": 121, "steps": "20", "target": -1,
                    "brighter_key": "up"},
            "sensor_name": "<img>", "sensor_lux": 1e9, "source_priority": ["sensor", "<b>"],
            "reason": "osd_offline", "active": "osd", "backend": "osd"})
        assert out["osd"] == {"state": "off", "level": None, "steps": 0, "target": None,
                              "brighter_key": "right"}
        assert out["sensor_name"] == "" and out["sensor_lux"] is None
        assert out["source_priority"] == ["sensor"]
        assert out["reason"] == "osd_offline" and out["active"] == "osd"


def _web(tmp_path, monkeypatch, backend="osd"):
    from pathlib import Path

    from src.core.config import BCMConfig
    from src.dashboard.web_viewer import WebViewer
    root = Path(__file__).resolve().parent.parent
    cfg = BCMConfig(config_path=str(root / "config" / "bcm_config_test.yaml"),
                    platform_override="x86", local_path=tmp_path / "local.yaml", env={})
    cfg.save = lambda path=None: True
    cfg.set("display.auto_brightness.backend", backend)
    cfg.set("display.auto_brightness.osd_steps", 20)
    bus = EventBus()
    board = Board()
    ctrl = BrightnessController(cfg, bus, clock=FakeClock(), runner=None, which=lambda p: None,
                                i2c_glob=lambda p: [], osd_send=board)
    monkeypatch.setattr(br, "_INSTANCE", ctrl)
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    return SimpleNamespace(cfg=cfg, ctrl=ctrl, client=viewer._build_app().test_client())


class TestOsdHomeApi:
    def test_kiosk_rate_limited(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        assert web.client.post("/api/brightness/osd_home", json={}).status_code == 200
        assert web.client.post("/api/brightness/osd_home", json={}).status_code == 429

    def test_lan_refused(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        res = web.client.post("/api/brightness/osd_home", json={},
                              environ_base={"REMOTE_ADDR": "10.0.0.23"},
                              environ_overrides={"HTTP_HOST": "10.0.0.1:5002"})
        assert res.status_code == 403

    def test_not_osd(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch, backend="css")
        assert web.client.post("/api/brightness/osd_home", json={}).status_code == 409

    def test_config_post_applies_steps_live(self, tmp_path, monkeypatch):
        web = _web(tmp_path, monkeypatch)
        res = web.client.post("/api/config", json={"brightness_osd_steps": 30})
        assert res.status_code == 200
        assert web.cfg.get("display.auto_brightness.osd_steps") == 30
        assert web.client.get("/api/config").get_json()["brightness_osd_steps"] == 30
