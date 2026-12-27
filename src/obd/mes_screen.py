"""What MES shows on the screen: the list of parameters and reading its table.

Input: pieces of text with their place on the screen, from Windows UI
Automation or from text recognition (tools/mes_overlay.py). A row of the
table is what lies at the same height; a row counts when its leftmost text is
a parameter MES has for the EDC15C7. The names are those of the owner's
Polish MES (screenshots of 2026-12-27).
"""

import difflib
import functools
import re
from typing import Iterable, NamedTuple, Optional

#: (name in MES, unit), in the order of the MES list. MES has two rows called
#: "Tempomat"; the second is told apart by its neighbours.
PARAMETERS: tuple[tuple[str, str], ...] = (
    ("Napięcie akumulatora", "V"),
    ("Licznik przebiegu", "km"),
    ("Przebieg przy ostatnim programowaniu", "km"),
    ("Liczba przekroczeń obrotów max silnika", ""),
    ("Czasu max obrotów silnika", "ms"),
    ("Max zmierzone obr. silnika", "obr/min"),
    ("Prędkość pojazdu", "km/h"),
    ("Obroty silnika", "obr/min"),
    ("Dawka paliwa wtrysku pilotującego", "mg/w"),
    ("Dawka paliwa", "mg/w"),
    ("Całkowita ilość paliwa", "mg/w"),
    ("Korekta wtrysku (cylinder 1)", "mg/w"),
    ("Korekta wtrysku (cylinder 2)", "mg/w"),
    ("Korekta wtrysku (cylinder 3)", "mg/w"),
    ("Korekta wtrysku (cylinder 4)", "mg/w"),
    ("Korekta wtrysku (cylinder 5)", "mg/w"),
    ("Czas wtrysku pilotującego", "ms"),
    ("Czas wtrysku głównego", "ms"),
    ("Początek wtrysku pilotującego", "°"),
    ("Początek wtrysku głównego", "°"),
    ("Masa powietrza zasysanego", "mg/w"),
    ("Oczekiwana masa powietrza", "mg/w"),
    ("Sygnał przepływu powietrza", "V"),
    ("Temperatura powietrza", "°C"),
    ("Sygnał temperatury powietrza", "V"),
    ("Ciśnienie doładowania", "mbar"),
    ("Oczekiwane ciśnienie doładowania", "mbar"),
    ("Sterowanie doładowania/elektrozawór", "%"),
    ("Strategia przeładowania (overboost)", ""),
    ("Otwarcie zaworu EGR", "%"),
    ("Ster. zaworu EGR", ""),
    ("Temperatura paliwa", "°C"),
    ("Zmierzone ciśnienie paliwa", "bar"),
    ("Sygnał czujnika ciśnienia paliwa", "V"),
    ("Oczekiwane ciśnienie paliwa", "bar"),
    ("Otwarcie regulatora ciśnienia", "%"),
    ("Temperatura silnika", "°C"),
    ("Sygnał temperatury silnika", "V"),
    ("Ciśnienie atmosferyczne", "mbar"),
    ("Sygnał ciśnienia atmosferycznego", "V"),
    ("Pozycja pedału przyspieszenia", "%"),
    ("Sygnał pozycji pedału przyspieszenia (ścieżka 1)", "V"),
    ("Sygnał pozycji pedału przyspieszenia (ścieżka 2)", "V"),
    ("Pedał hamulca", ""),
    ("Czujnik pedału sprzęgła", ""),
    ("Napięcie kondensatora 1", "V"),
    ("Kontrolka awarii", ""),
    ("Kontrolka przegrzania silnika", ""),
    ("Kontrolka świec żarowych", ""),
    ("Moduł podgrzewania świec żarowych", ""),
    ("Diagnostyka centralki świec żarowych", ""),
    ("Przekaźnik pompy paliwa", ""),
    ("Woda w paliwie", ""),
    ("Kontrolka wody w paliwie (jeżeli występuje)", ""),
    ("Ciśnienie oleju", ""),
    ("Kontrolka ciśnienia oleju", ""),
    ("Wentylator 1 bieg", ""),
    ("Wentylator 2 bieg", ""),
    ("Wentylator PWM", "%"),
    ("Żądanie uruchomienia klimatyzacji", ""),
    ("Kompresor klimatyzacji", ""),
    ("Presostat klimatyzacji - poziom I", ""),
    ("Presostat klimatyzacji - poziom II", ""),
    ("Ciśnienie klimatyzacji", "bar"),
    ("Rozruch silnika", ""),
    ("Pozycja kluczyka", ""),
    ("ECU silnika", ""),
    ("Silnik/ECU stop", ""),
    ("Kod uniwersalny", ""),
    ("Linia CAN", ""),
    ("Klasa wtryskiwacza 1", ""),
    ("Klasa wtryskiwacza 2", ""),
    ("Klasa wtryskiwacza 3", ""),
    ("Klasa wtryskiwacza 4", ""),
    ("Klasa wtryskiwacza 5 (tylko dla 2.4)", ""),
    ("Tempomat - ZAŁ/WYŁ", ""),
    ("Tempomat - przyspiesz (+)", ""),
    ("Tempomat - zwolnij (-)", ""),
    ("Tempomat - wznów (RES)", ""),
    ("Tempomat", ""),
    ("Kontrolka tempomatu", ""),
    ("Powód odłączenia tempomatu", ""),
    ("Czujnik pedału hamulca (2)", ""),
    ("Ustawiona prędkość tempomatu", "km/h"),
    ("Dawka paliwa dla tempomatu", "mg/w"),
    ("Tempomat (drugi na liście)", ""),
    ("Dezaktywacja 3 tłoczka (jeżeli występuje)", ""),
    ("Przekaźnik płytki grzejnej (jeżeli występuje)", ""),
    ("Ograniczenie prędkości", ""),
)
NAMES = tuple(name for name, _ in PARAMETERS)
UNITS = dict(PARAMETERS)
_CRUISE = NAMES.index("Tempomat")
_CRUISE_2 = NAMES.index("Tempomat (drugi na liście)")
_ALL_UNITS = sorted({unit for _, unit in PARAMETERS if unit}, key=len, reverse=True)
_CHECKBOX = re.compile(r"\W{0,3}\w{0,2}\W{0,3}|true|false|prawda|fałsz", re.I)
SAME_NAME = 0.86            # likeness that a misread letter or two still reaches


class Piece(NamedTuple):
    """A text and its rectangle on the screen."""
    text: str
    left: float
    top: float
    right: float
    bottom: float


class Row(NamedTuple):
    name: str               # as in PARAMETERS
    value: str              # without the unit; "" = MES shows no value


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


_PLAIN = [_plain(name) for name in NAMES]


def _marks(text: str) -> list[str]:
    """What tells near-identical names apart: digits, signs and I / II."""
    return re.findall(r"\d|[+]|\(-\)|\bii?\b", text)


@functools.lru_cache(maxsize=4096)
def find_name(text: str) -> Optional[int]:
    """Index in PARAMETERS of the name MES or the text recognition gave."""
    wanted = _plain(text)
    if len(wanted) < 6:
        return None
    if wanted in _PLAIN:
        return _PLAIN.index(wanted)
    best, index = 0.0, None
    for i, name in enumerate(_PLAIN):
        if i == _CRUISE_2 or _marks(name) != _marks(wanted):
            continue
        likeness = difflib.SequenceMatcher(None, wanted, name, autojunk=False).ratio()
        if likeness > best:
            best, index = likeness, i
    return index if best >= SAME_NAME else None


def clean_value(text: str, unit: str = "") -> str:
    """'12.5 V' → '12.5'; a lone unit → ''."""
    text = re.sub(r"\s+", " ", text).strip(" |")
    for known in ([unit] if unit else _ALL_UNITS):
        if text.casefold().endswith(known.casefold()) and (
                len(text) == len(known) or not text[-len(known) - 1].isalpha()):
            text = text[:-len(known)].strip()
            break
    if unit:                # a number is expected: take only a clean one
        # "1 234", a gap before the comma and a misread unit ("85 oC") are fine
        number = re.fullmatch(r"([-+]?\d(?: ?\d)*(?: ?[.,] ?\d+)?)(?:(?: |°)\D*)?", text)
        return number.group(1).replace(" ", "") if number else ""
    return text


def _lines(pieces: Iterable[Piece]) -> list[list[Piece]]:
    """Pieces at the same height, each line from left to right."""
    lines: list[list[Piece]] = []
    middles: list[float] = []
    for piece in sorted(pieces, key=lambda p: (p.top + p.bottom) / 2):
        height = piece.bottom - piece.top
        if height <= 0 or piece.right <= piece.left or not piece.text.strip():
            continue
        middle = (piece.top + piece.bottom) / 2
        if lines and middle - middles[-1] <= 0.4 * height:
            lines[-1].append(piece)
        else:
            lines.append([piece])
            middles.append(middle)
    return [sorted(line, key=lambda p: p.left) for line in lines]


def _split(line: list[Piece]) -> tuple[Optional[int], str]:
    """Name (index) and the text to its right. Recognised text comes in
    words, so the name is the start of the line that fits a name best."""
    best: tuple[float, Optional[int], str] = (0.0, None, "")
    for first in range(min(3, len(line))):
        if first and not _CHECKBOX.fullmatch(line[first - 1].text.strip()):
            break                       # only a checkbox may stand before the name
        for last in range(first + 1, min(first + 9, len(line)) + 1):
            text = " ".join(p.text for p in line[first:last])
            index = find_name(text)
            if index is None:
                continue
            # Letters that agree, less half of those that do not: a longer name
            # wins over its own beginning, but does not swallow the value.
            both = len(_plain(text)) + len(_PLAIN[index])
            same = both * difflib.SequenceMatcher(None, _plain(text), _PLAIN[index],
                                                  autojunk=False).ratio()
            score = same / 2 - (both - same) / 2
            if score > best[0]:
                # A tooltip repeats the name on top of it: skip what overlaps
                edge = line[last - 1].right - 0.5 * (line[last - 1].bottom - line[last - 1].top)
                best = (score, index, " ".join(p.text for p in line[last:] if p.left >= edge))
    return best[1], best[2]


def read_rows(pieces: Iterable[Piece]) -> list[Row]:
    """The visible rows of the parameter table, from top to bottom."""
    found = [(index, rest) for index, rest in map(_split, _lines(pieces)) if index is not None]
    rows = []
    for at, (index, rest) in enumerate(found):
        if index == _CRUISE:
            near = [found[i][0] for i in (at - 1, at + 1) if 0 <= i < len(found)]
            near = [i for i in near if i != _CRUISE]
            if near and abs(near[0] - _CRUISE_2) < abs(near[0] - _CRUISE):
                index = _CRUISE_2
        rows.append(Row(NAMES[index], clean_value(rest, PARAMETERS[index][1])))
    return rows
