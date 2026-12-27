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
    (r"engine speed|engine rpm|^obroty", "obd.rpm"),
    (r"vehicle speed|prędkość (pojazdu|samochodu)", "obd.speed"),
    (r"coolant temp|water temp|temp\w* (płynu|cieczy|wody|silnika)", "obd.coolant_temp"),
    (r"battery|akumulator", "obd.battery_voltage"),
    (r"(intake|inlet) air temp|temp\w* powietrza", "obd.intake_air_temp"),
    (r"^ciśnienie doładowania", "obd.turbo_pressure"),
    (r"^całkowita ilość paliwa$", "obd.injector_qty"),
    (r"^pozycja pedału przyspieszenia", "obd.throttle_position"),
    (r"^ustawiona prędkość tempomatu", "vehicle.cruise_set_speed"),
    (r"^licznik przebiegu", "obd.odometer"),
)
_NOT_MEASURED = re.compile(r"desired|request|target|required|zadan|wymagan|obliczon|oczekiwan|sygnał|signal", re.I)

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

def parse_number(text: str) -> Optional[float]:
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
    return parse_number(text)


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
        numbers = [parse_number(c) for c in cells]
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


def _places(samples: Samples,
            sizes: tuple[int, ...] = (1, 2)) -> tuple[dict[bytes, list[float]], list[_Place]]:
    times, places = {}, []
    for request, answers in samples.items():
        answers = _same_length(answers)
        times[request] = [t for t, _ in answers]
        for size in sizes:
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


# --- One parameter at a time (tools/mes_overlay.py) ---------------------------

LAGS_S = (0.0, 0.3, 0.7, 1.2, 2.0)      # MES shows a value this long after the answer
MAX_AGE_S = 4.0                         # an older answer is not what MES shows
MIN_FRESH = 0.9                         # share of new values that need a fresh answer
SURE_VALUES = 5                         # different values that make a fit certain
EXACT_SHARE = 0.85                      # of the values given exactly by a usual scale
_SCALES = (1.0, 0.5, 0.25, 0.2, 0.125, 0.1, 0.05, 0.04, 0.025, 0.02, 0.01, 0.005, 0.001,
           100 / 255, 100 / 256, 2.0, 4.0, 5.0, 8.0, 10.0, 16.0, 20.0, 100.0)
_OFFSETS = (0.0, -40.0, -48.0, -50.0, -100.0, -273.1, -273.0, -273.15)
_READS = (0x21, 0x22, 0x23)


class Found(NamedTuple):
    """What is known about one parameter after :func:`match_points`."""
    requests: list[bytes]       # asked all the time while MES showed the values
    match: Optional[Match]
    sure: bool
    note: str                   # why it is not certain, or other places that fit


def _digits(text: str) -> float:
    """Half of the last displayed digit: 12.5 → 0.05."""
    part = re.search(r"[.,](\d+)\s*$", text)
    return 0.5 * 10.0 ** -(len(part.group(1)) if part else 0)


def _nice_fits(places: list[_Place], held: dict[bytes, list[int]],
               column: Column) -> list[tuple[_Place, float, float]]:
    """Places that give exactly what MES showed with a usual scale and offset."""
    margin = max(map(_digits, column.texts)) * 1.05
    fits = []
    for place in places:
        raw = [place.values[i] for i in held[place.request]]
        if max(raw) == 0:
            continue
        for offset in _OFFSETS:
            scale = next((s for s in _SCALES
                          if all(abs(r * s + offset - v) <= margin
                                 for r, v in zip(raw, column.numbers))), None)
            if scale is not None:
                fits.append((place, scale, offset))
                break
    # A leading zero byte gives the same number again: keep the shortest
    return [f for f in fits if not any(
        g[0].request == f[0].request and g[0].size < f[0].size
        and g[0].pos + g[0].size == f[0].pos + f[0].size and g[1:] == f[1:] for g in fits)]


def _still_places(samples: Samples) -> list[_Place]:
    """Every place, also of bytes that never changed (an odometer)."""
    places = []
    for request, answers in samples.items():
        for size in (1, 2, 3, 4):
            for pos in range(len(answers[0][1]) - size + 1):
                if pos and len({v[pos - 1] for _, v in answers}) > 1:
                    continue        # the low end of a longer number, not a number
                places.append(_Place(request, pos, size, False, [
                    int.from_bytes(v[pos:pos + size], "big") for _, v in answers]))
    return places


def _without_misreads(column: Column, match_: Match, places: list[_Place],
                      held: dict[bytes, list[int]]) -> list[int]:
    """Rows left after dropping the few that are far off the line (a misread
    digit, a value typed too late). All rows when there is nothing to drop."""
    place = next(p for p in places
                 if p[:4] == (match_.request, match_.pos, match_.size, match_.signed))
    off = [abs(place.values[i] * match_.scale + match_.offset - v)
           for i, v in zip(held[place.request], column.numbers)]
    usual = sorted(off)[len(off) // 2]
    limit = 6 * max(usual, max(map(_digits, column.texts)))
    keep = [i for i, d in enumerate(off) if d <= limit]
    return keep if len(keep) >= 0.85 * len(off) else list(range(len(off)))


def _pick(column: Column, rows: list[int]) -> Column:
    return Column(column.name, column.numbers and [column.numbers[i] for i in rows],
                  [column.texts[i] for i in rows])


def _exact(m: Match, places: list[_Place], answer_times: list[float],
           column: Column, moments: list[float], between: bool = False) -> Optional[Match]:
    """The same place with a usual scale and offset (0.25 instead of 0.2411),
    when some answer from the last moments gives exactly what MES showed.

    Screen and cable are never in step, so a value that changes fast makes the
    straight-line fit a little wrong; the exact numbers do not lie.

    ``between``: for a fit that is already very good, a value lying between
    two neighbouring answers counts too, and the line may move only a little.
    """
    place = next(p for p in places if p[:4] == (m.request, m.pos, m.size, m.signed))
    windows = []
    for moment in moments:
        last = bisect_right(answer_times, moment)
        first = bisect_right(answer_times, moment - LAGS_S[-1] - 0.5)
        windows.append(place.values[min(first, max(0, last - 1)):last] or place.values[:1])
    margin = max(map(_digits, column.texts)) * 1.05
    spread = max(column.numbers) - min(column.numbers)
    turn, move = (0.02, 0.01) if between else (0.15, 0.1)
    best = (EXACT_SHARE, -math.inf, None)
    for scale in _SCALES:
        if abs(scale - m.scale) > turn * abs(m.scale):
            continue
        for offset in _OFFSETS:
            # Both lines have to run close to each other over the values seen
            middle = sum(column.numbers) / len(column.numbers)
            raw = (middle - m.offset) / m.scale
            if abs(raw * scale + offset - middle) > move * spread + margin:
                continue
            off = []
            for window, v in zip(windows, column.numbers):
                shown = [r * scale + offset for r in window]
                inside = between and min(shown) <= v <= max(shown)
                off.append(0.0 if inside else min(abs(x - v) for x in shown))
            share = sum(d <= margin for d in off) / len(off)
            best = max(best, (share, -sum(off), (scale, offset)), key=lambda x: x[:2])
    if best[2] is None:
        return None
    return m._replace(scale=float(f"{best[2][0]:.4g}"), offset=best[2][1])


def _wider(m: Match, places: list[_Place], answer_times: list[float],
           column: Column, moments: list[float], good: bool) -> Optional[Match]:
    """The whole number when only its low byte moved during the recording.

    0D 1E .. 0D 8E fits as one byte with an odd offset, and is wrong as soon as
    the high byte moves. The longer number counts when it is exact.
    """
    for start in range(m.pos):
        size = m.pos + m.size - start
        place = next((p for p in places if p[:4] == (m.request, start, size, False)), None)
        if place is None:
            continue
        raw = [place.values[i] for i in _held(answer_times, moments)]
        offset = sum(column.numbers) / len(raw) - m.scale * sum(raw) / len(raw)
        wide = m._replace(pos=start, size=size, signed=False, offset=offset)
        for between in (False, True)[:1 + good]:
            exact = _exact(wide, places, answer_times, column, moments, between)
            if exact is not None:
                return exact
    return None


def match_points(samples: Samples, name: str, points: list[tuple[float, str]]) -> Found:
    """Find one parameter from the values MES showed: ``(time, text)``.

    ``samples`` and ``points`` share one clock. A request counts only when it
    was being answered whenever a value was read, so selecting one parameter
    at a time in MES already singles out its request.
    """
    points = sorted(points)
    samples = {k: _same_length(v) for k, v in samples.items() if k[0] in _READS and v}
    answer_times = {k: [t for t, _ in v] for k, v in samples.items()}

    def fresh(request: bytes, moment: float) -> bool:
        times = answer_times[request]
        index = bisect_right(times, moment) - 1
        return index >= 0 and moment - times[index] <= MAX_AGE_S

    # MES may leave the last value on the screen after it stops reading it, so
    # only the moments when the text appears or changes point at the request.
    alive = {k: [fresh(k, t) for t, _ in points] for k in samples}
    news = [i for i, (_, text) in enumerate(points) if i == 0 or text != points[i - 1][1]]
    asked = [k for k, ok in alive.items()
             if news and sum(ok[i] for i in news) >= MIN_FRESH * len(news)]
    longest = max((sum(alive[k]) for k in asked), default=0)
    asked = [k for k in asked if sum(alive[k]) >= 0.5 * longest]
    if not asked:
        return Found([], None, False, "w tym czasie MES o nic nie pytał")
    rows = [i for i in range(len(points)) if all(alive[k][i] for k in asked)]
    if not rows:
        return Found(asked, None, False, "za mało wartości")
    points = [points[i] for i in rows]
    texts = [text for _, text in points]
    numbers = [parse_number(t) for t in texts]
    column = Column(name, None if None in numbers else numbers, texts)
    samples = {k: samples[k] for k in asked}

    def held_at(lag: float, moments: list[float]) -> dict[bytes, list[int]]:
        return {k: _held(answer_times[k], [t - lag for t in moments]) for k in asked}

    moments = [t for t, _ in points]
    different = len(set(texts))
    if column.numbers and different < 3:
        return _from_few(asked, samples, column, held_at(0.3, moments))
    _, places = _places(samples, (1, 2, 3, 4))
    if column.numbers is None and different != 2:
        return Found(asked, None, False, "jeden stan, przełącz w aucie i odczytaj jeszcze raz"
                     if different < 2 else "wartość opisowa, kilka stanów")
    best: Optional[Match] = None
    for lag in LAGS_S:
        held = held_at(lag, moments)
        if column.numbers is None:
            got = _match_switch(column, places, held)
        else:
            got = _match_number(column, places, held)
            if got is not None:
                keep = _without_misreads(column, got, places, held)
                if len(keep) < len(moments):
                    kept = {k: [v[i] for i in keep] for k, v in held.items()}
                    got = _match_number(_pick(column, keep), places, kept) or got
        if got is not None and (best is None or got.quality > best.quality + 1e-6):
            best = got
    if best is None:
        return Found(asked, None, False, "odpowiedzi się nie zmieniały")
    if best.quality < (CHECK_R if best.bit is None else BIT_AGREE):
        return Found(asked, None, False, "żaden bajt nie zmienia się tak jak ta wartość")
    if best.bit is not None:
        changes = sum(a != b for a, b in zip(texts, texts[1:]))
        sure = best.quality >= BIT_AGREE and not best.rival and changes >= 3
        note = "" if changes >= 3 else "przełącz jeszcze 2-3 razy"
    else:
        good = best.quality >= 0.999 and len(points) >= 40
        exact = _exact(best, places, answer_times[best.request], column, moments)
        if exact is None and good:
            exact = _exact(best, places, answer_times[best.request], column, moments, between=True)
        if exact is None:
            exact = _wider(best, places, answer_times[best.request], column, moments, good)
        best = exact or best
        enough = different >= SURE_VALUES
        sure = enough and not best.rival and (exact is not None or good)
        note = f"tylko {different} różne wartości" if not enough \
            else "" if sure else "skala jeszcze niepewna, zbieraj dalej"
    return Found(asked, best, sure, f"pasuje też {best.rival}" if best.rival else note)


def _from_few(asked: list[bytes], samples: Samples, column: Column,
              held: dict[bytes, list[int]]) -> Found:
    """One or two different numbers: only a usual scale can say anything."""
    fits = _nice_fits(_still_places(samples), held, column)
    if not fits:
        return Found(asked, None, False, "za mało różnych wartości")
    fits.sort(key=lambda f: (f[2] != 0, f[1] != 1, f[0].size, f[0].pos))
    place, scale, offset = fits[0]
    got = Match(column.name, place.request, place.pos, place.size, False, None,
                float(f"{scale:.4g}"), offset, 1.0, "")
    # A long number (an odometer) does not match by accident
    sure = len(fits) == 1 and max(place.values) >= 10_000
    others = ", ".join(f"{_where(p)} x{s:g}{o:+g}" for p, s, o in fits[1:4])
    return Found(asked, got, sure,
                 f"pasuje też {others}" if others else "" if sure else "za mało różnych wartości")


# --- Report -------------------------------------------------------------------

def describe(m: Match) -> str:
    where = f"{m.request.hex(' ')} | pos {m.pos}"
    if m.bit is not None:
        return where + f", bit {m.bit} (1 = {m.on_text})"
    return where + f", bytes {m.size}, scale {m.scale:g}, offset {m.offset:g}" \
        + (", signed" if m.signed else "")


def yaml_line(m: Match, sure: bool) -> str:
    """The obd.pids entry, commented out unless certain; "" = BCM has no use for it."""
    if len(m.request) != 2 or m.request[0] != 0x21:
        return ""
    topic = topic_for(m.column)
    if topic and m.bit is None:
        return (f"    {'' if sure else '# '}- {{topic: {topic}, id: 0x{m.request[1]:02X},"
                f" pos: {m.pos}, bytes: {m.size}, scale: {m.scale:g},"
                f" offset: {m.offset:g}{', signed: true' if m.signed else ''}}}  # {m.column}")
    if m.bit is not None and re.search("cruise|tempomat", m.column, re.I):
        # Always a comment: MES has several cruise states and the BCM needs
        # the one that says "holding the speed now".
        return (f"    # - {{topic: vehicle.cruise, id: 0x{m.request[1]:02X}, pos: {m.pos},"
                f" bit: {m.bit}}}  # {m.column}, 1 = {m.on_text}")
    return ""


def topic_for(name: str) -> Optional[str]:
    """The obd.pids topic a MES column clearly belongs to."""
    if _NOT_MEASURED.search(name):
        return None
    return next((topic for pattern, topic in TOPIC_HINTS if re.search(pattern, name, re.I)), None)
