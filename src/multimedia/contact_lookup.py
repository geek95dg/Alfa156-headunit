"""Caller ID: phone number -> contact name from the PBAP phonebook.

oFono's VoiceCall ``Name`` is filled only from CNAP, which Android's HFP
gateway practically never sends, so an incoming call shows a bare number.
This module joins the call with the phonebook that phonebook.py publishes on
``bt.contacts`` (flat ``{name, number, type}`` cards).

The same number shows up in many forms: oFono gives ``+48600123456`` or the
national ``600123456``; PBAP TEL values can be ``+48 600 123 456``,
``0048600123456``, ``600-123-456`` or ``600.123.456``. :func:`number_keys`
turns each into comparable keys:

* an exact key: E.164 (``+48600123456``) when the form is known, otherwise
  ``D:`` + the plain digits;
* a fallback key ``L9:`` + the last 9 digits (Polish numbers have 9).

:class:`ContactIndex` matches the exact key first and uses the last-9 key
only when it points at exactly ONE distinct name, so a foreign number that
shares the last 9 digits with two contacts never gets a wrong name.

Pure: no D-Bus, no I/O. Thread-safe where stated.
"""

from __future__ import annotations

import re
import threading
from typing import Any, Iterable, Optional

#: Country code assumed for numbers without one (the car is registered and
#: used in Poland: a 9-digit national number is +48).
DEFAULT_COUNTRY_CODE = "48"

#: Visual separators phonebooks use ("+48 600-123-456", "(22) 123 45 67",
#: "600.123.456", "22/123 45 67"). The same set as the dialer's
#: bluetooth.normalize_dial_number.
DIAL_SEPARATORS_RE = re.compile(r"[\s\-().\/]")

#: Shorter numbers (112, 997, operator short codes) are never matched.
MIN_DIGITS = 7
#: Upper bound on a number's raw text before it is even looked at.
_MAX_RAW_LEN = 128
#: Upper bound on digits (E.164 allows 15; leave room for trunk prefixes).
_MAX_DIGITS = 17
#: Upper bound on phonebook cards indexed (bounded memory on a huge book).
MAX_CONTACTS = 10000
#: Longest name kept in the index (the UI caps it at 64 anyway).
_MAX_NAME_LEN = 128

_TEL_PREFIX_RE = re.compile(r"^\s*tel:", re.IGNORECASE)
_NUMBER_RE = re.compile(r"^\+?[0-9]+$")
_CC_RE = re.compile(r"^[1-9][0-9]{0,2}$")

LAST9_PREFIX = "L9:"
DIGITS_PREFIX = "D:"


def clean_number(value: Any) -> str:
    """Raw number text -> ``+``/digits only, or ``''``.

    Drops a ``tel:`` prefix and the visual separators. Anything else that
    is not a digit (letters, ``*``, ``#``, the oFono text ``withheld``,
    control characters) makes the whole value invalid.
    """
    if not isinstance(value, str) or len(value) > _MAX_RAW_LEN:
        return ""
    text = DIAL_SEPARATORS_RE.sub("", _TEL_PREFIX_RE.sub("", value))
    return text if _NUMBER_RE.match(text) else ""


def number_keys(number: Any, default_cc: str = DEFAULT_COUNTRY_CODE) -> list[str]:
    """Comparable keys for a phone number: ``[exact_key, 'L9:'+last9]``.

    The exact key is E.164 when the form is known:

    * ``+...`` (and ``00...`` -> ``+...``) as given;
    * 9 digits -> ``+48`` + digits (national form, ``default_cc``);
    * ``0`` + 9 digits -> ``+48`` + the 9 digits (old trunk prefix);
    * ``48`` + 9 digits -> ``+48...`` (international form without ``+``);

    otherwise ``D:`` + the digits. The last-9 key is added for numbers with
    at least 9 digits. Fewer than :data:`MIN_DIGITS` digits, ``*``/``#``
    codes, ``withheld`` and junk give ``[]``.
    """
    text = clean_number(number)
    if not text:
        return []
    if not isinstance(default_cc, str) or not _CC_RE.match(default_cc):
        default_cc = DEFAULT_COUNTRY_CODE
    plus = text.startswith("+")
    digits = text.lstrip("+")
    if not plus and digits.startswith("00"):
        plus, digits = True, digits[2:]
    if len(digits) < MIN_DIGITS or len(digits) > _MAX_DIGITS:
        return []
    if plus:
        exact = "+" + digits
    elif len(digits) == 9:
        exact = "+" + default_cc + digits
    elif len(digits) == 10 and digits.startswith("0"):
        exact = "+" + default_cc + digits[1:]
    elif len(digits) == len(default_cc) + 9 and digits.startswith(default_cc):
        exact = "+" + digits
    else:
        exact = DIGITS_PREFIX + digits
    keys = [exact]
    if len(digits) >= 9:
        keys.append(LAST9_PREFIX + digits[-9:])
    return keys


class ContactIndex:
    """Immutable number -> name index over ``bt.contacts`` cards.

    Rules (see the module docstring):

    * exact key first; when several cards share it, the first one in
      phonebook order wins (it is the same number, so either name is right);
    * last-9 fallback only when exactly one distinct name has those digits;
    * cards without a real name are skipped — phonebook._to_ui_contacts
      puts the number into ``name`` when the vCard had no FN.

    Safe to share between threads once built (never mutated).
    """

    def __init__(self, contacts: Optional[Iterable[Any]] = None,
                 default_cc: str = DEFAULT_COUNTRY_CODE) -> None:
        self._cc = default_cc
        self._exact: dict[str, str] = {}
        self._last9: dict[str, set[str]] = {}
        if not isinstance(contacts, (list, tuple)):
            return
        for card in contacts[:MAX_CONTACTS]:
            if not isinstance(card, dict):
                continue
            name = card.get("name")
            if not isinstance(name, str):
                continue
            name = name.strip()[:_MAX_NAME_LEN]
            keys = number_keys(card.get("number"), default_cc)
            if not name or not keys:
                continue
            # "Name" that is only the number again (no FN in the vCard).
            if set(number_keys(name, default_cc)) & set(keys) or name == card.get("number"):
                continue
            for key in keys:
                if key.startswith(LAST9_PREFIX):
                    self._last9.setdefault(key, set()).add(name)
                else:
                    self._exact.setdefault(key, name)

    def __len__(self) -> int:
        return len(self._exact)

    def lookup(self, number: Any) -> str:
        """Contact name for ``number`` or ``''`` (unknown / ambiguous)."""
        keys = number_keys(number, self._cc)
        if not keys:
            return ""
        name = self._exact.get(keys[0])
        if name:
            return name
        if len(keys) > 1:
            names = self._last9.get(keys[1])
            if names and len(names) == 1:
                return next(iter(names))
        return ""


class ContactResolver:
    """``lookup(number)`` over the LATEST ``bt.contacts`` on the event bus.

    The index is rebuilt only when that entry changes (a new publish has a
    new timestamp), so a lookup per call state change costs a dict access.
    No wiring is needed: the bus keeps the last value of every topic.

    Thread-safe: the oFono monitor thread and the event-bus dispatcher both
    call it. It never calls back into the caller (no lock-order issues).
    """

    def __init__(self, event_bus: Any, default_cc: str = DEFAULT_COUNTRY_CODE) -> None:
        self._bus = event_bus
        self._cc = default_cc
        self._lock = threading.Lock()
        self._revision: Optional[tuple[int, float]] = None
        self._index = ContactIndex(None, default_cc)

    def index(self) -> ContactIndex:
        """The index for the current ``bt.contacts`` (rebuilt if it changed)."""
        last = self._bus.get_last("bt.contacts") if self._bus is not None else None
        if last is None:
            return ContactIndex(None, self._cc)
        value, ts = last
        revision = (id(value), ts)
        with self._lock:
            if revision != self._revision:
                self._index = ContactIndex(value, self._cc)
                self._revision = revision
            return self._index

    def lookup(self, number: Any) -> str:
        """Contact name for ``number`` or ``''``."""
        return self.index().lookup(number)
