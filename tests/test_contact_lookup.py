"""Caller ID (src/multimedia/contact_lookup.py): number keys, the index's
matching rules and the resolver over the event bus. Pure — no D-Bus.

All numbers are made up (600 123 456 style test numbers).
"""

import threading

import pytest

from src.core.event_bus import EventBus
from src.multimedia.contact_lookup import (
    ContactIndex,
    ContactResolver,
    clean_number,
    number_keys,
)

E164 = "+48600123456"
KEYS = [E164, "L9:600123456"]


@pytest.mark.parametrize("raw", [
    "+48600123456", "0048600123456", "600123456", "600 123 456", "600-123-456",
    "+48 (600) 123.456", "48600123456", "0600123456", "600/123/456", "tel:+48600123456",
    "TEL:600 123 456", " +48 600 123 456 ",
])
def test_number_keys_polish_variants(raw):
    assert number_keys(raw) == KEYS


@pytest.mark.parametrize("raw", [
    "", "112", "997", "*100#", "#31#600123456", "withheld", "Jan", "123456", None, 600123456,
    "+48600\n123456x", "1" * 200, "+" + "9" * 20, b"600123456", ["600123456"],
])
def test_number_keys_rejects(raw):
    assert number_keys(raw) == []


def test_number_keys_other_forms():
    assert number_keys("+420600123456") == ["+420600123456", "L9:600123456"]
    assert number_keys("00420600123456") == ["+420600123456", "L9:600123456"]
    # 8 digits (unknown national form): exact digits key, no last-9 key.
    assert number_keys("22123456") == ["D:22123456"]
    # 7 digits is the minimum.
    assert number_keys("1234567") == ["D:1234567"]
    # A bad country code falls back to 48.
    assert number_keys("600123456", default_cc="x") == KEYS
    assert number_keys("600123456", default_cc="420") == ["+420600123456", "L9:600123456"]


def test_clean_number():
    assert clean_number("tel:+48 600.123/456") == "+48600123456"
    assert clean_number("*100#") == ""
    assert clean_number(None) == ""


class TestIndex:
    def test_exact_match_in_any_form(self):
        idx = ContactIndex([{"name": "Jan", "number": "+48 600 123 456"}])
        for q in ("+48600123456", "600123456", "0048600123456", "600-123-456"):
            assert idx.lookup(q) == "Jan"
        assert idx.lookup("600123457") == ""
        assert idx.lookup("") == ""
        assert idx.lookup("withheld") == ""

    def test_exact_beats_last9(self):
        idx = ContactIndex([
            {"name": "Czech", "number": "+420600123456"},
            {"name": "Jan", "number": "600123456"},
        ])
        assert idx.lookup("+48600123456") == "Jan"
        assert idx.lookup("+420600123456") == "Czech"

    def test_last9_only_when_unique(self):
        idx = ContactIndex([{"name": "Czech", "number": "+420600123456"}])
        assert idx.lookup("600123456") == "Czech"         # unique last-9
        idx = ContactIndex([
            {"name": "Czech", "number": "+420600123456"},
            {"name": "Slovak", "number": "+421600123456"},
        ])
        assert idx.lookup("600123456") == ""               # ambiguous: no name
        assert idx.lookup("+421600123456") == "Slovak"     # exact still works

    def test_last9_same_name_twice_is_unique(self):
        idx = ContactIndex([
            {"name": "Jan", "number": "+420600123456"},
            {"name": "Jan", "number": "+421600123456"},
        ])
        assert idx.lookup("600123456") == "Jan"

    def test_name_equal_to_number_is_skipped(self):
        idx = ContactIndex([
            {"name": "600123456", "number": "600123456"},
            {"name": "+48 600 123 457", "number": "600123457"},
        ])
        assert idx.lookup("600123456") == ""
        assert idx.lookup("600123457") == ""
        assert len(idx) == 0

    def test_contact_with_several_numbers(self):
        idx = ContactIndex([
            {"name": "Ola", "number": "600123456", "type": "cell"},
            {"name": "Ola", "number": "+48221234567", "type": "home"},
        ])
        assert idx.lookup("+48600123456") == "Ola"
        assert idx.lookup("221234567") == "Ola"

    def test_first_name_wins_for_one_exact_number(self):
        idx = ContactIndex([{"name": "Mama", "number": "600123456"},
                            {"name": "Mom", "number": "+48600123456"}])
        assert idx.lookup("600123456") == "Mama"

    def test_junk_input(self):
        idx = ContactIndex([None, "x", 5, {"name": 3, "number": "600123456"},
                            {"name": "", "number": "600123456"},
                            {"name": "Short", "number": "112"},
                            {"name": "Ok", "number": "600123458"}])
        assert idx.lookup("600123458") == "Ok"
        assert idx.lookup("112") == ""
        assert ContactIndex("nope").lookup("600123456") == ""
        assert ContactIndex(None).lookup("600123456") == ""


class TestResolver:
    def test_never_published(self):
        assert ContactResolver(EventBus()).lookup("600123456") == ""

    def test_rebuilds_when_contacts_change(self):
        bus = EventBus()
        resolver = ContactResolver(bus)
        bus.publish("bt.contacts", [{"name": "Jan", "number": "600123456"}])
        assert resolver.lookup("+48600123456") == "Jan"
        first = resolver.index()
        assert resolver.index() is first                    # no rebuild without a change
        bus.publish("bt.contacts", [{"name": "Ola", "number": "600123456"}])
        assert resolver.lookup("+48600123456") == "Ola"
        assert resolver.index() is not first
        bus.publish("bt.contacts", [])
        assert resolver.lookup("+48600123456") == ""

    def test_thread_safe(self):
        bus = EventBus()
        resolver = ContactResolver(bus)
        bus.publish("bt.contacts", [{"name": "Jan", "number": "600123456"}])
        errors = []

        def worker():
            try:
                for _ in range(200):
                    assert resolver.lookup("600123456") in ("Jan", "Ola")
            except Exception as e:      # pragma: no cover - reported below
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for _ in range(20):
            bus.publish("bt.contacts", [{"name": "Ola", "number": "600123456"}])
        for t in threads:
            t.join()
        assert not errors


def test_books_revision_for_the_a8_reload():
    from src.dashboard.web_viewer import _books_revision
    bus = EventBus()
    assert _books_revision(bus) == 0.0
    assert _books_revision(None) == 0.0
    bus.publish("bt.contacts", [])
    first = _books_revision(bus)
    assert first > 0
    bus.publish("bt.call_history", [])
    assert _books_revision(bus) >= first


PARITY = ["+48600123456", "0048600123456", "600123456", "600 123 456", "+48 (600) 123.456",
          "48600123456", "0600123456", "600/123/456", "tel:+48600123456", "+420600123456",
          "22123456", "1234567", "112", "*100#", "withheld", "", "00420600123456",
          "4860012345", "+" + "9" * 17, "+" + "9" * 18, " 600 123 456 "]


def test_js_number_keys_match_python():
    """screens/phone.js Phone.numberKeys gives the same keys (frontend fallback)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node") or "/opt/node22/bin/node"
    if not Path(node).exists():
        pytest.skip("node not available")
    script = Path(__file__).resolve().parent / "js" / "caller_id_smoke.js"
    res = subprocess.run([node, str(script), json.dumps(PARITY)], capture_output=True,
                         text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == [number_keys(n) for n in PARITY]
