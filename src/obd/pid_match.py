"""Which answer byte is which MES parameter — found from a MES recording.

Input: the ECU's answers with their times (USB capture, src/obd/usb_capture.py)
and the CSV that MES saves when it records parameters. MES computed every
number in the CSV from those same answers, so the right byte follows its
column exactly, up to ``scale`` and ``offset``. The byte that correlates best
wins and a straight-line fit gives both numbers.

The CSV clock usually starts at 0, so the shift between the two recordings is
searched for as well. Plain Python on purpose: the BCM has no numpy.

The CSV layout is read tolerantly (separator, decimal comma, time as seconds,
milliseconds or a clock), because no sample of a MES file was at hand when
this was written.
"""

import csv
import io
import math
import re
from bisect import bisect_right
from typing import NamedTuple, Optional

SURE_R = 0.995              # correlation: certain / worth checking / no match
CHECK_R = 0.97
BIT_AGREE = 0.97            # share of rows a switch bit has to explain
SHIFT_STEP_S = 1.0
FINE_STEP_S = 0.1
COARSE_POINTS = 60
COARSE_COLUMNS = 4
MAX_SHIFTS = 3000
MAX_ROWS = 600              # more rows are thinned out evenly

#: Column name → topic of obd.pids. Only names that leave no doubt; "desired"
#: or "requested" values are never proposed.
TOPIC_HINTS = (
    (r"engine speed|engine rpm|obroty", "obd.rpm"),
    (r"vehicle speed|prędkość (pojazdu|samochodu)", "obd.speed"),
    (r"coolant temp|water temp|temp\w* (płynu|cieczy|wody)", "obd.coolant_temp"),
    (r"battery|akumulator", "obd.battery_voltage"),
    (r"(intake|inlet) air temp|temp\w* powietrza", "obd.intake_air_temp"),
)
_NOT_MEASURED = re.compile(r"desired|request|target|required|zadan|wymagan|obliczon", re.I)

Samples = dict[bytes, list[tuple[float, bytes]]]


class Column(NamedTuple):
    name: str
    numbers: Optional[list[float]]      # None = text column
    texts: list[str]


class Match(NamedTuple):
    """Where one column was found. ``bit`` is None for a number."""
    column: str
    request: bytes
    pos: int
    size: int
    signed: bool
    bit: Optional[int]
    scale: float
    offset: float
    quality: float                      # |r|, or the share of agreeing rows
    rival: str                          # another place that fits as well
    on_text: str = ""                   # what MES shows while the bit is 1


# --- CSV --------------------------------------------------------------------

def _number(text: str) -> Optional[float]:
    text = text.strip().replace("\xa0", "").replace(" ", "")
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _clock(text: str) -> Optional[float]:
    """Seconds: a plain number, or the h:m:s part of a clock / date."""
    match = re.search(r"(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d+))?\s*$", text.strip())
    if match:
        hours, minutes, seconds, part = match.groups()
        return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) \
            + (float("0." + part) if part else 0.0)
    return _number(text)


def _text(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1250", errors="replace")


def read_csv(raw: bytes) -> tuple[list[float], list[Column]]:
    """MES CSV → (times in seconds, columns). ValueError says what is wrong."""
    text = _text(raw)
    best: list[list[str]] = []
    for separator in (";", "\t", ","):
        rows = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=separator) if r]
        if rows and max(map(len, rows)) > max(map(len, best), default=1):
            best = rows
    width = max(map(len, best), default=0)
    first = next((i for i, r in enumerate(best) if len(r) > 1 and _clock(r[0]) is not None), None)
    if width < 2 or not first:
        raise ValueError("CSV: nie widzę nagłówka i kolumny czasu na początku")
    header = max(best[:first], key=len)
    times, rows, last = [], [], -math.inf
    for row in best[first:]:
        when = _clock(row[0])
        if when is None or when < last:
            continue
        last = when
        times.append(when)
        rows.append(row + [""] * (width - len(row)))
    if len(times) < 10 or times[-1] <= times[0]:
        raise ValueError("CSV: za mało wierszy z rosnącym czasem (potrzeba co najmniej 10)")
    step = (times[-1] - times[0]) / (len(times) - 1)
    if step > 20:                       # nobody records one row in 20 s
        times = [t / 1000 for t in times]
    if len(rows) > MAX_ROWS:
        keep = [i * len(rows) // MAX_ROWS for i in range(MAX_ROWS)]
        times, rows = [times[i] for i in keep], [rows[i] for i in keep]
    columns = []
    for index in range(1, width):
        name = header[index].strip() if index < len(header) else ""
        cells = [r[index].strip() for r in rows]
        numbers = [_number(c) for c in cells]
        if not any(cells):
            continue
        columns.append(Column(name or f"kolumna {index + 1}",
                              None if None in numbers else numbers, cells))
    return times, columns


# --- Matching ---------------------------------------------------------------

class _Place(NamedTuple):
    """A candidate: some bytes of one answer, with their value over time."""
    request: bytes
    pos: int
    size: int
    signed: bool
    values: list[int]


def _same_length(samples: list[tuple[float, bytes]]) -> list[tuple[float, bytes]]:
    """Keep the answers of the most common length."""
    lengths = [len(v) for _, v in samples]
    usual = max(set(lengths), key=lengths.count)
    return [s for s in samples if len(s[1]) == usual]


def _places(samples: Samples) -> tuple[dict[bytes, list[float]], list[_Place]]:
    times, places = {}, []
    for request, answers in samples.items():
        answers = _same_length(answers)
        times[request] = [t for t, _ in answers]
        for size in (1, 2):
            for pos in range(len(answers[0][1]) - size + 1):
                chunks = [v[pos:pos + size] for _, v in answers]
                if len(set(chunks)) < 2:
                    continue
                plain = [int.from_bytes(c, "big") for c in chunks]
                places.append(_Place(request, pos, size, False, plain))
                if any(c[0] & 0x80 for c in chunks) and not all(c[0] & 0x80 for c in chunks):
                    places.append(_Place(request, pos, size, True,
                                         [int.from_bytes(c, "big", signed=True) for c in chunks]))
    return times, places


def _centred(values: list[float]) -> Optional[tuple[list[float], float]]:
    mean = sum(values) / len(values)
    shifted = [v - mean for v in values]
    length = math.sqrt(sum(v * v for v in shifted))
    return (shifted, length) if length > 1e-9 * max(1.0, abs(mean)) else None


def _held(answer_times: list[float], moments: list[float]) -> list[int]:
    """Index of the newest answer at each moment (the first one before that)."""
    return [max(0, bisect_right(answer_times, m) - 1) for m in moments]


def _score(places: list[_Place], held: dict[bytes, list[int]],
           column: tuple[list[float], float]) -> list[tuple[float, _Place]]:
    wanted, wanted_length = column
    scored = []
    for place in places:
        got = _centred([place.values[i] for i in held[place.request]])
        if got is not None:
            r = sum(a * b for a, b in zip(wanted, got[0])) / (wanted_length * got[1])
            scored.append((abs(r), place))
    return scored


def _find_shift(times: list[float], columns: list[list[float]],
                answer_times: dict[bytes, list[float]], places: list[_Place]) -> float:
    """Seconds to add to the CSV clock to get the capture's clock."""
    start = min(t[0] for t in answer_times.values())
    end = max(t[-1] for t in answer_times.values())
    # Columns that change most often say most about the time
    lively = sorted(columns, key=lambda c: -sum(a != b for a, b in zip(c, c[1:])))[:COARSE_COLUMNS]
    pick = sorted({i * (len(times) - 1) // (COARSE_POINTS - 1) for i in range(COARSE_POINTS)})

    def total(shift: float, rows: list[int], pool: list[_Place]) -> tuple[float, list[_Place]]:
        held = {k: _held(t, [times[i] + shift for i in rows]) for k, t in answer_times.items()}
        score, winners = 0.0, []
        for column in lively:
            centred = _centred([column[i] for i in rows])
            scored = _score(pool, held, centred) if centred else []
            if scored:
                r, place = max(scored, key=lambda s: s[0])
                score += r
                winners.append(place)
        return score, winners

    low, high = start - times[0], end - times[-1]
    low, high = min(low, high) - 2.0, max(low, high) + 2.0
    step = max(SHIFT_STEP_S, (high - low) / MAX_SHIFTS)
    shifts = [low + i * step for i in range(int((high - low) / step) + 1)]
    ranked = sorted(((*total(s, pick, places), s) for s in shifts), key=lambda x: -x[0])[:3]
    rows = list(range(len(times)))
    best = (-1.0, 0.0)
    for _, winners, shift in ranked:
        for i in range(-int(step / FINE_STEP_S), int(step / FINE_STEP_S) + 1):
            fine = shift + i * FINE_STEP_S
            best = max(best, (total(fine, rows, winners)[0], fine))
    return best[1]


def _overlap(a: _Place, b: _Place) -> bool:
    return a.request == b.request and a.pos < b.pos + b.size and b.pos < a.pos + a.size


def _where(place: _Place) -> str:
    return f"{place.request.hex(' ')} pos {place.pos}"


def _match_number(column: Column, places: list[_Place],
                  held: dict[bytes, list[int]]) -> Optional[Match]:
    centred = _centred(column.numbers)
    scored = _score(places, held, centred) if centred else []
    if not scored:
        return None
    top = max(r for r, _ in scored)
    # Equally good places: the fewest bytes, unsigned first
    quality, place = min((s for s in scored if s[0] >= top - 1e-5),
                         key=lambda s: (s[1].size, s[1].signed, s[1].pos))
    rival = max((s for s in scored if not _overlap(s[1], place)),
                key=lambda s: s[0], default=None)
    raw = [place.values[i] for i in held[place.request]]
    mean_raw, mean = sum(raw) / len(raw), sum(column.numbers) / len(raw)
    scale = sum((x - mean_raw) * (y - mean) for x, y in zip(raw, column.numbers)) \
        / sum((x - mean_raw) ** 2 for x in raw)
    return Match(column.name, place.request, place.pos, place.size, place.signed, None,
                 float(f"{scale:.4g}"), round(mean - scale * mean_raw, 3) + 0.0, quality,
                 _where(rival[1]) if rival and rival[0] >= max(CHECK_R, quality - 0.002) else "")


def _match_switch(column: Column, places: list[_Place],
                  held: dict[bytes, list[int]]) -> Optional[Match]:
    states = sorted(set(column.texts))
    found: list[tuple[float, _Place, int, str]] = []
    for place in places:
        if place.size != 1 or place.signed:
            continue
        raw = [place.values[i] for i in held[place.request]]
        for bit in range(8):
            ones = [bool(v >> bit & 1) for v in raw]
            if all(ones) or not any(ones):
                continue
            share = sum(one == (t == states[1]) for one, t in zip(ones, column.texts)) / len(raw)
            found.append(max((share, place, bit, states[1]), (1 - share, place, bit, states[0]),
                             key=lambda f: f[0]))
    if not found:
        return None
    found.sort(key=lambda f: -f[0])
    share, place, bit, on_text = found[0]
    rival = found[1] if len(found) > 1 and found[1][0] >= share - 0.005 else None
    return Match(column.name, place.request, place.pos, 1, False, bit, 1.0, 0.0, share,
                 f"{_where(rival[1])} bit {rival[2]}" if rival else "", on_text)


def match(samples: Samples, times: list[float],
          columns: list[Column]) -> tuple[list[Match], list[str]]:
    """→ (found columns, names of columns that never changed)."""
    samples = {k: v for k, v in samples.items() if len(v) >= 3}
    answer_times, places = _places(samples) if samples else ({}, [])
    moving = [c for c in columns if len(set(c.texts)) > 1]
    still = [c.name for c in columns if len(set(c.texts)) < 2]
    numeric = [c.numbers for c in moving if c.numbers and len(set(c.numbers)) > 2]
    if not places or not numeric:
        return [], still
    shift = _find_shift(times, numeric, answer_times, places)
    held = {k: _held(t, [m + shift for m in times]) for k, t in answer_times.items()}
    found = []
    for column in moving:
        if len(set(column.texts)) == 2:
            result = _match_switch(column, places, held)
            enough = BIT_AGREE
        elif column.numbers:
            result = _match_number(column, places, held)
            enough = CHECK_R
        else:
            continue
        if result is not None and result.quality >= enough:
            found.append(result)
    return found, still


def topic_for(name: str) -> Optional[str]:
    """The obd.pids topic a MES column clearly belongs to."""
    if _NOT_MEASURED.search(name):
        return None
    return next((topic for pattern, topic in TOPIC_HINTS if re.search(pattern, name, re.I)), None)
