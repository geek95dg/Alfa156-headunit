"""Addresses for trip-history places (src/trip/place_names.py + trip_history)."""

import json
import os
import stat
import urllib.error
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from src.core.config import BCMConfig
from src.network import net_services as net
from src.trip import place_names as pn
from src.trip import trip_history as th


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class FakeHttp:
    def __init__(self, replies=None):
        self.calls = []
        self.replies = list(replies or [])

    def __call__(self, method, url, headers, timeout):
        self.calls.append((method, url, dict(headers)))
        reply = self.replies.pop(0) if self.replies else (200, _feature(street="Długa",
                                                                         housenumber="5",
                                                                         locality="Kraków"))
        if isinstance(reply, BaseException):
            raise reply
        return reply


def _feature(**props):
    props.setdefault("layer", "address")
    return json.dumps({"features": [{"properties": props}]}).encode()


def _names(tmp_path, http=None, key="k3y", clock=None):
    return pn.PlaceNames(str(tmp_path / "names.json"), lambda: key, http=http or FakeHttp(),
                         clock=clock or Clock(), autostart=False)


P = (50.061431, 19.936580)


class TestShortLabel:
    def test_address_venue_street(self):
        assert pn.short_label({"layer": "address", "street": "Długa", "housenumber": "5",
                               "locality": "Kraków"}) == "Długa 5, Kraków"
        assert pn.short_label({"layer": "venue", "name": "Galeria Krakowska",
                               "street": "Pawia", "locality": "Kraków"}) \
            == "Galeria Krakowska, Kraków"
        assert pn.short_label({"layer": "street", "street": "Długa",
                               "localadmin": "Gmina X"}) == "Długa, Gmina X"
        assert pn.short_label({"layer": "street", "name": "Rynek Kraków",
                               "locality": "Kraków"}) == "Rynek Kraków"

    def test_cleaning_and_garbage(self):
        assert pn.short_label({"street": "A\nB\x00", "locality": "C" * 200}).startswith("A B, C")
        assert len(pn.short_label({"street": "x" * 300})) == pn.MAX_LABEL
        assert pn.short_label({}) is None
        assert pn.short_label("x") is None


class TestPlaceNames:
    def test_lookup_queues_then_caches(self, tmp_path):
        http = FakeHttp()
        n = _names(tmp_path, http)
        assert n.lookup(P) is None and n.pending() == 1
        assert n.lookup((P[0] + 0.0003, P[1])) is None        # ~33 m: same pending point
        assert n.pending() == 1
        assert n.process_one() == 0.0
        assert n.lookup(P) == "Długa 5, Kraków"
        assert n.lookup((P[0] + 0.0005, P[1])) == "Długa 5, Kraków"   # within 150 m
        assert len(http.calls) == 1
        method, url, headers = http.calls[0]
        q = parse_qs(urlsplit(url).query)
        assert url.startswith(pn.ORS_REVERSE) and method == "GET"
        assert q["point.lat"] == ["50.0614"] and q["point.lon"] == ["19.9366"]
        assert headers["Authorization"] == "k3y" and "k3y" not in url
        # persisted, 0600, reused after restart
        path = tmp_path / "names.json"
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert _names(tmp_path, FakeHttp()).lookup(P) == "Długa 5, Kraków"

    def test_no_key_sends_nothing(self, tmp_path):
        http = FakeHttp()
        n = _names(tmp_path, http, key="")
        assert n.lookup(P) is None and n.pending() == 0
        assert n.process_one() is None and http.calls == []

    def test_spacing_and_daily_limit(self, tmp_path):
        clock = Clock()
        n = _names(tmp_path, clock=clock)
        n.lookup(P)
        n.lookup((51.0, 17.0))
        assert n.process_one() == 0.0
        assert n.process_one() == pytest.approx(pn.MIN_INTERVAL_S)
        clock.t += pn.MIN_INTERVAL_S
        assert n.process_one() == 0.0
        n._day_count = pn.DAILY_LIMIT
        n.lookup((52.0, 21.0))
        clock.t += pn.MIN_INTERVAL_S
        assert n.process_one() == pn.NETWORK_BACKOFF_S and n.pending() == 1

    def test_network_error_backs_off_and_retries(self, tmp_path):
        clock = Clock()
        http = FakeHttp([urllib.error.URLError("down")])
        n = _names(tmp_path, http, clock=clock)
        n.lookup(P)
        assert n.process_one() == pn.NETWORK_BACKOFF_S and n.pending() == 1
        assert net.snapshot()["ors"]["result"] == "network"
        assert net.snapshot()["ors"]["source"] == "places"
        clock.t += pn.NETWORK_BACKOFF_S
        assert n.process_one() == 0.0 and n.lookup(P) == "Długa 5, Kraków"

    def test_bad_key_stops_lookups(self, tmp_path):
        http = FakeHttp([(403, b"")])
        n = _names(tmp_path, http)
        n.lookup(P)
        assert n.process_one() is None
        assert n.lookup((51.0, 17.0)) is None and n.pending() == 0
        assert net.snapshot()["ors"]["http_code"] == 403

    def test_refused_point_does_not_block_the_queue(self, tmp_path):
        n = _names(tmp_path, FakeHttp([(400, b"")]))
        n.lookup(P)
        n.lookup((51.0, 17.0))
        assert n.process_one() == pn.NETWORK_BACKOFF_S
        assert list(n._queue)[0] == (51.0, 17.0) and n.pending() == 2

    def test_no_address_is_remembered(self, tmp_path):
        http = FakeHttp([(200, json.dumps({"features": []}).encode())])
        n = _names(tmp_path, http)
        n.lookup(P)
        n.process_one()
        assert n.lookup(P) is None and n.pending() == 0      # not asked again
        assert len(http.calls) == 1

    def test_bad_response_is_dropped(self, tmp_path):
        n = _names(tmp_path, FakeHttp([(200, b"not json")]))
        n.lookup(P)
        assert n.process_one() == 0.0 and n.pending() == 0

    @pytest.mark.parametrize("bad", [None, (91, 0), (0, 0), ("50", 19), (float("nan"), 1), [1]])
    def test_bad_points(self, tmp_path, bad):
        n = _names(tmp_path)
        assert n.lookup(bad) is None and n.pending() == 0

    @pytest.mark.parametrize("content", ["x", "[]", '{"places": [1, {"lat": 500, "lon": 1}]}'])
    def test_malformed_file(self, tmp_path, content):
        (tmp_path / "names.json").write_text(content)
        assert _names(tmp_path).lookup(P) is None

    def test_from_config(self, tmp_path):
        cfg = BCMConfig(platform_override="x86")
        cfg._data.pop("trip_history", None)
        assert pn.from_config(cfg) is None
        cfg.set("trip_history.addresses", True)
        cfg.set("trip_history.addresses_path", str(tmp_path / "a.json"))
        cfg.set("travel.openrouteservice_key", " abc ")
        names = pn.from_config(cfg)
        assert names is not None and names._key_fn() == "abc"
        assert names.path == str(tmp_path / "a.json")
        assert names._lang == "pl"
        cfg.set("language", "en")               # the key Settings saves
        assert pn.from_config(cfg)._lang == "en"

    def test_car_config_enables_addresses(self):
        cfg = BCMConfig(config_path=os.path.join(os.path.dirname(__file__), "..", "config",
                                                 "bcm_config.yaml"), platform_override="x86")
        assert cfg.get("trip_history.addresses") is True


# ── trip_history wiring ──────────────────────────────────────────────────
def _ts(h, m=0, day=date(2026, 12, 10)):
    return datetime(day.year, day.month, day.day, h, m).timestamp()


def _trip(i, start_ts, end_ts, start, end, km=10.0):
    return {"id": i, "start_ts": start_ts, "end_ts": end_ts, "distance_km": km,
            "drive_s": end_ts - start_ts, "start": start, "end": end,
            "open": False, "points": 10}


HOME = (50.0, 19.9)
WORK = (50.1, 20.0)


def test_day_view_carries_addresses():
    trips = [_trip(1, _ts(8), _ts(8, 30), HOME, WORK), _trip(2, _ts(17), _ts(17, 30), WORK, HOME)]
    seen = []

    def address(p):
        seen.append(p)
        return "Praca 1, Kraków" if p[0] > 50.05 else None

    places = th.Places(th.merge_journeys(trips))
    out = th.day_view(trips, date(2026, 12, 10), None, places, address)
    first = out["trips"][0]
    assert first["from_addr"] is None and first["to_addr"] == "Praca 1, Kraków"
    assert all(isinstance(p, tuple) and len(p) == 2 for p in seen)
    # off: no fields filled, no calls
    out = th.day_view(trips, date(2026, 12, 10), None, places)
    assert out["trips"][0]["to_addr"] is None


def test_day_view_without_merge_fields_present(monkeypatch):
    def boom(p):
        raise RuntimeError("x")

    trips = [_trip(1, _ts(8), _ts(8, 30), HOME, WORK)]
    out = th.day_view(trips, date(2026, 12, 10), None, None, boom)
    assert out["trips"][0]["from_addr"] is None      # a failing geocoder never breaks A3


def test_frequent_routes_carry_addresses():
    trips = []
    for d in range(1, 4):
        day = date(2026, 12, d)
        trips.append(_trip(d * 2, _ts(8, day=day), _ts(8, 30, day=day), HOME, WORK))
        trips.append(_trip(d * 2 + 1, _ts(17, day=day), _ts(17, 30, day=day), WORK, HOME))
    journeys = th.merge_journeys(trips)
    places = th.Places(journeys)
    out = th.frequent_routes(journeys, places, address=lambda p: f"{p[0]:.1f}")
    r = out["routes"][0]
    assert {r["from_addr"], r["to_addr"]} == {"50.0", "50.1"}
