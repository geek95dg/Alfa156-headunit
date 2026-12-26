"""PBAP phonebook sync (src/multimedia/phonebook.py): settle wait and start.

The pull waits ``bluetooth.phonebook_settle_sec`` after bt.connected so the
Android Auto RFCOMM bootstrap has the link to itself (15 s in the test
config, 3 s in code = the old fixed delay). ``_sync`` is driven directly with
a fake clock/sleep; the D-Bus part is replaced by a recorder, so nothing
touches BlueZ, obexd or a session bus, and the cache dir is tmp_path.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import modules_catalog
from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.multimedia import phonebook as pb

REPO = Path(__file__).resolve().parent.parent
PHONE = "AA:BB:CC:DD:EE:01"


@pytest.fixture(autouse=True)
def cache_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(pb, "CACHE_DIR", str(tmp_path))


class FakeTime:
    def __init__(self):
        self.t = 100.0
        self.on_sleep = None

    def clock(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds
        if self.on_sleep:
            self.on_sleep(self.t)


def make(settle):
    ft = FakeTime()
    sync = pb.PhonebookSync(EventBus(), settle_sec=settle, sleep=ft.sleep, clock=ft.clock)
    pulls = []
    sync._ensure_session_bus = lambda: pulls.append(ft.t)   # None = stop after this
    return sync, ft, pulls


class TestSettle:
    def test_default_keeps_the_old_3_seconds(self):
        sync, ft, pulls = make(pb.DEFAULT_SETTLE_S)
        sync._sync(PHONE)
        assert pulls == [pytest.approx(103.0)]

    def test_long_settle_is_waited_out(self):
        sync, ft, pulls = make(15)
        sync._sync(PHONE)
        assert pulls == [pytest.approx(115.0)]

    def test_disconnect_during_settle_cancels_the_pull(self):
        sync, ft, pulls = make(15)
        ft.on_sleep = lambda t: t >= 105 and sync._on_disconnected(
            "bt.disconnected", {"address": PHONE}, 0)
        sync._sync(PHONE)
        assert pulls == []
        assert ft.t < 106                          # left right away, no full wait

    def test_reconnect_during_settle_leaves_one_pull(self):
        sync, ft, pulls = make(15)

        def reconnect(t):
            if t >= 105 and not hasattr(ft, "done"):
                ft.done = True
                sync._on_disconnected("bt.disconnected", {"address": PHONE}, 0)
                with sync._lock:                   # what a new _sync() does first
                    sync._active_addr = PHONE
                    sync._stop_flag = False
                    sync._sync_gen += 1

        ft.on_sleep = reconnect
        sync._sync(PHONE)
        assert pulls == []                         # the newer sync owns the pull

    @pytest.mark.parametrize("value, expected", [
        (None, 3.0), (15, 15.0), (0, 0.0), (2.5, 2.5), (-5, 0.0), (999, 120.0),
        (True, 3.0), ("15", 3.0), (float("nan"), 3.0), (float("inf"), 3.0),
    ])
    def test_settle_from_config(self, value, expected):
        cfg = SimpleNamespace(get=lambda key, default=None: value)
        assert pb.settle_from_config(cfg) == expected

    def test_settle_without_config(self):
        assert pb.settle_from_config(None) == pb.DEFAULT_SETTLE_S


class TestStartFromConfigs:
    @staticmethod
    def _cfg(name):
        return BCMConfig(str(REPO / "config" / name), "x86", env={})

    def test_test_config_starts_phonebook_with_the_aa_settle(self):
        cfg = self._cfg("bcm_config_test.yaml")
        # main.py: `if _runs("phonebook")` — phonebook requires bluetooth
        assert modules_catalog.is_enabled(cfg, "bluetooth") is True
        assert modules_catalog.is_enabled(cfg, "phonebook") is True
        bus = EventBus()
        sync = pb.start_phonebook_sync(bus, cfg)
        assert sync._settle_sec == 15.0
        assert cfg.get("network.phone_tether.settle_sec") == 15     # kept in step
        assert sync._on_connected in bus._subscribers["bt.connected"]

    def test_final_config_uses_the_aa_settle_too(self):
        cfg = self._cfg("bcm_config.yaml")
        assert modules_catalog.is_enabled(cfg, "phonebook") is True
        assert pb.start_phonebook_sync(EventBus(), cfg)._settle_sec == 15.0
        assert pb.DEFAULT_SETTLE_S == 3.0                            # code default unchanged

    def test_main_passes_the_config(self):
        assert "start_phonebook_sync(event_bus, config)" in (REPO / "main.py").read_text()


# ── vCard parsing and caller-ID enrichment ───────────────────────────────

VCARDS = (
    "BEGIN:VCARD\r\n"
    "VERSION:3.0\r\n"
    "FN:Kowalski\\, Jan\r\n"
    "N:Kowalski;Jan;;;\r\n"
    "TEL;TYPE=CELL:+48 600.123/456\r\n"
    "TEL;TYPE=HOME:tel:22 123-45-67\r\n"
    "END:VCARD\r\n"
    "BEGIN:VCARD\r\n"
    "VERSION:3.0\r\n"
    "FN:Bardzo długa nazwa kontaktu która została\r\n"
    "  zawinięta\r\n"
    "TEL:600123457\r\n"
    "END:VCARD\r\n"
    "BEGIN:VCARD\r\n"
    "VERSION:3.0\r\n"
    "N:Nowak\\;x;Ola;;;\r\n"
    "PHOTO;ENCODING=b;TYPE=JPEG:QUJD==\r\n"
    "TEL:600123458\r\n"
    "END:VCARD\r\n"
)


class TestParseVcards:
    def test_escapes_folding_and_tel_normalisation(self):
        recs = pb._parse_vcards(VCARDS)
        assert [r["name"] for r in recs] == [
            "Kowalski, Jan",
            "Bardzo długa nazwa kontaktu która została zawinięta",
            "Ola Nowak;x",
        ]
        assert recs[0]["numbers"] == [{"type": "cell", "number": "+48600123456"},
                                      {"type": "home", "number": "221234567"}]
        # A base64 PHOTO ending in "=" must not swallow the next property.
        assert recs[2]["numbers"] == [{"type": "", "number": "600123458"}]

    def test_quoted_printable_soft_break(self):
        recs = pb._parse_vcards("BEGIN:VCARD\nFN;ENCODING=QUOTED-PRINTABLE:Ja=\nn\nTEL:600123456\n"
                                "END:VCARD\n")
        assert recs[0]["name"] == "Jan"

    def test_tab_folding_and_newline_escape(self):
        recs = pb._parse_vcards("BEGIN:VCARD\nFN:Jan\\nKowal\n\tski\nTEL:600123456\nEND:VCARD\n")
        assert recs[0]["name"] == "Jan Kowalski"

    def test_normalize_tel(self):
        assert pb.normalize_tel(" tel:+48 (600) 123.456 ") == "+48600123456"
        assert pb.normalize_tel("*100#") == "*100#"


HISTORY = (
    "BEGIN:VCARD\nFN:\nTEL:600123456\nX-IRMC-CALL-DATETIME;MISSED:20261201T101500\nEND:VCARD\n"
    "BEGIN:VCARD\nFN:Z telefonu\nTEL:600123456\nX-IRMC-CALL-DATETIME;DIALED:20261201T101600\n"
    "END:VCARD\n"
    "BEGIN:VCARD\nTEL:600999888\nX-IRMC-CALL-DATETIME;RECEIVED:20261201T101700\nEND:VCARD\n"
)


class TestHistoryEnrichment:
    def test_empty_names_filled_from_contacts(self):
        contacts = pb._to_ui_contacts(pb._parse_vcards(VCARDS))
        rows = pb._enrich_history(pb._to_ui_history(pb._parse_vcards(HISTORY)), contacts)
        assert [(r["type"], r["name"], r["number"]) for r in rows] == [
            ("missed", "Kowalski, Jan", "600123456"),
            ("outgoing", "Z telefonu", "600123456"),      # the phone's own FN kept
            ("incoming", "", "600999888"),                # unknown stays empty
        ]

    def test_no_contacts_leaves_rows(self):
        rows = pb._to_ui_history(pb._parse_vcards(HISTORY))
        assert pb._enrich_history(rows, []) == rows

    def test_cached_books_are_published_enriched(self):
        bus = EventBus()
        got = {}
        for topic in ("bt.contacts", "bt.call_history"):
            bus.subscribe(topic, lambda t, v, ts: got.__setitem__(t, v))
        pb.atomic_write_json(pb._cache_path(PHONE), {
            "addr": PHONE,
            "contacts": pb._parse_vcards(VCARDS),
            "history": pb._parse_vcards(HISTORY),
        })
        pb.PhonebookSync(bus)._publish_cached(PHONE)
        assert got["bt.call_history"][0]["name"] == "Kowalski, Jan"
        assert {"name": "Kowalski, Jan", "number": "+48600123456", "type": "cell"} \
            in got["bt.contacts"]

    def test_another_phone_without_cache_clears_the_previous_book(self):
        bus = EventBus()
        got = []
        bus.subscribe("bt.contacts", lambda t, v, ts: got.append(v))
        pb.atomic_write_json(pb._cache_path(PHONE), {"contacts": pb._parse_vcards(VCARDS),
                                                     "history": []})
        sync = pb.PhonebookSync(bus)
        sync._publish_cached(PHONE)
        assert got[-1]
        sync._publish_cached(PHONE)                     # same phone, no cache change
        sync._publish_cached("AA:BB:CC:DD:EE:02")       # other phone, no cache
        assert got[-1] == []
        n = len(got)
        sync._publish_cached("AA:BB:CC:DD:EE:03")       # nothing to clear any more
        assert len(got) == n

    def test_another_phone_with_unreadable_cache_clears_the_previous_book(self):
        # A cache truncated by a power cut counts as no cache: the previous
        # phone's contacts must not stay on the bus for caller ID.
        bus = EventBus()
        got = []
        bus.subscribe("bt.contacts", lambda t, v, ts: got.append(v))
        pb.atomic_write_json(pb._cache_path(PHONE), {"contacts": pb._parse_vcards(VCARDS),
                                                     "history": []})
        other = "AA:BB:CC:DD:EE:02"
        with open(pb._cache_path(other), "w") as f:
            f.write('{"contacts": [')
        sync = pb.PhonebookSync(bus)
        sync._publish_cached(PHONE)
        assert got[-1]
        sync._publish_cached(other)
        assert got[-1] == []
        assert sync._books_addr is None


class TestLateSync:
    """A pull for phone A that finishes after phone B connected must not put
    A's book back on the bus (caller ID would use the wrong contacts)."""

    @staticmethod
    def _fake_dbus(monkeypatch):
        client = SimpleNamespace(CreateSession=lambda *a, **k: "/session/1",
                                 RemoveSession=lambda *a, **k: None)
        fake = SimpleNamespace(
            Interface=lambda obj, iface: client,
            Dictionary=lambda d, signature=None: d,
            exceptions=SimpleNamespace(DBusException=RuntimeError),
        )
        monkeypatch.setattr(pb, "dbus", fake, raising=False)

    def _run(self, monkeypatch, takeover):
        self._fake_dbus(monkeypatch)
        bus = EventBus()
        got = []
        bus.subscribe("bt.contacts", lambda t, v, ts: got.append(v))
        sync = pb.PhonebookSync(bus, settle_sec=0)
        sync._ensure_session_bus = lambda: SimpleNamespace(get_object=lambda *a: None)

        def pull(_bus, _pbap, _location, book):
            if book == "pb":
                if takeover:
                    with sync._lock:            # what phone B's _sync() does first
                        sync._active_addr = "AA:BB:CC:DD:EE:02"
                        sync._sync_gen += 1
                return pb._parse_vcards(VCARDS)
            return []

        sync._pull_book = pull
        sync._sync(PHONE)
        return sync, got

    def test_current_phone_publishes_its_book(self, monkeypatch):
        sync, got = self._run(monkeypatch, takeover=False)
        assert got and got[-1]
        assert sync._books_addr == PHONE

    def test_stale_pull_does_not_overwrite_the_new_phone(self, monkeypatch):
        sync, got = self._run(monkeypatch, takeover=True)
        assert got == []
        assert sync._books_addr is None


class TestPrivateBusConnection:
    """BCM died with SIGSEGV ~25 s after start, right after "PBAP ...: N
    contacts" (drive log 2026-12-21): the sync's session-bus connection was
    hooked into the GLib default main loop and dropped by the sync thread
    while a GLib thread was still using it. It must stay out of any main
    loop and be closed by the thread that opened it, on every path."""

    @staticmethod
    def _fake_dbus(monkeypatch, create_session=lambda *a, **k: "/session/1"):
        opened = []

        class Conn:
            def __init__(self, address, mainloop="default (GLib)"):
                self.address, self.mainloop = address, mainloop
                self.closed = 0
                self.exit_on_disconnect = True
                opened.append(self)

            def set_exit_on_disconnect(self, value):
                self.exit_on_disconnect = value

            def get_object(self, *a):
                return None

            def close(self):
                self.closed += 1

        client = SimpleNamespace(CreateSession=create_session,
                                 RemoveSession=lambda *a, **k: None)
        fake = SimpleNamespace(
            bus=SimpleNamespace(BusConnection=Conn),
            mainloop=SimpleNamespace(NULL_MAIN_LOOP="null"),
            Interface=lambda obj, iface: client,
            Dictionary=lambda d, signature=None: d,
            exceptions=SimpleNamespace(DBusException=RuntimeError),
        )
        monkeypatch.setattr(pb, "dbus", fake, raising=False)
        monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/test")
        return opened

    def _sync(self, obexd=lambda bus: True, pull=lambda *a: []):
        sync = pb.PhonebookSync(EventBus(), settle_sec=0)
        sync._ensure_obexd = obexd
        sync._pull_book = pull
        # Our own dbus-daemon counts as running: the test never spawns one.
        sync._session_bus_proc = SimpleNamespace(poll=lambda: None)
        sync._session_addr = "unix:path=/own"
        return sync

    def _assert_private_and_closed(self, opened, count=1):
        assert len(opened) == count
        for conn in opened:
            assert conn.mainloop == "null"
            assert conn.exit_on_disconnect is False
            assert conn.closed == 1

    def test_closed_after_a_good_sync(self, monkeypatch):
        opened = self._fake_dbus(monkeypatch)
        self._sync()._sync(PHONE)
        self._assert_private_and_closed(opened)

    def test_closed_when_the_phone_refuses(self, monkeypatch):
        def refuse(*a, **k):
            raise RuntimeError("Forbidden")
        opened = self._fake_dbus(monkeypatch, create_session=refuse)
        self._sync()._sync(PHONE)
        self._assert_private_and_closed(opened)

    def test_closed_when_the_pull_raises(self, monkeypatch):
        def boom(*a):
            raise ValueError("bad vcard")
        opened = self._fake_dbus(monkeypatch)
        self._sync(pull=boom)._sync_safe(PHONE)
        self._assert_private_and_closed(opened)

    def test_closed_when_obexd_is_missing(self, monkeypatch):
        opened = self._fake_dbus(monkeypatch)
        # Both the inherited address and our own bus are tried, both closed.
        self._sync(obexd=lambda bus: False)._sync(PHONE)
        self._assert_private_and_closed(opened, count=2)
