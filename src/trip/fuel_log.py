"""Dziennik tankowań (``modules.fuel_log``): spalanie, koszt i zasięg.

Kierowca po tankowaniu wpisuje na ekranie A3 („Zatankowano”): litry
(wymagane), cenę za litr (opcjonalnie), stan licznika (opcjonalnie) i czy
zatankował do pełna (domyślnie tak). Litry z dystrybutora to jedyny wzorzec:
nimi poprawiane jest też paliwo liczone ze sterownika silnika (niżej).

Metoda „od pełna do pełna”
--------------------------
Spalanie da się policzyć dopiero między DWOMA tankowaniami do pełna: ile
weszło do baku przy drugim (plus wszystkie częściowe tankowania pomiędzy),
tyle auto spaliło na dystansie między nimi. Pierwsze tankowanie do pełna
tylko otwiera dziennik („brak danych do spalania — zatankuj do pełna
jeszcze raz”). Tankowanie częściowe przed pierwszym pełnym nic nie daje.

Dystans przedziału:
* licznik — gdy oba końce mają stan licznika (różnica > 0); dokładny;
* GPS — w przeciwnym razie suma odcinków między punktami rejestratora
  (``tracking``) z czasem między tankowaniami (src/location/tracker.py
  ``distance_between``) — także gdy tankowanie wpisano w trakcie jazdy.
  GPS ZANIŻA dystans: punkt co ``tracking.interval_sec`` to cięciwy zamiast
  łuków na zakrętach, a początek jazdy przed pierwszym fixem w ogóle nie
  trafia do trasy (zwykle 1–5 %). Dlatego przedziały, które mają OBA
  pomiary (licznik i GPS), wyznaczają współczynnik kalibracji
  ``Σ licznik / Σ GPS``, przycięty do 0,9–1,1 (większa różnica to nie błąd
  pomiaru, tylko dziura w zapisie tras — np. moduł był wyłączony), i nim
  mnożony jest dystans z samego GPS. Przedział o stosunku spoza 0,5–2,0
  w ogóle nie wchodzi do kalibracji.

Przedział krótszy niż ``fuel_log.min_interval_km`` (domyślnie 20 km) albo
ze spalaniem spoza 2–30 l/100 km jest pokazany, ale nie wchodzi do średnich
— to prawie zawsze literówka albo brak zapisu tras, a jedna taka liczba
zepsułaby średnią na miesiące.

Przechowywanie
--------------
Osobny plik SQLite (``fuel_log.db_path``, domyślnie ``data/fuel_log.db``),
nie ``data/gps_tracks.db``: tankowania to kilka wierszy na miesiąc, cenne
latami (średnie), a bazę tras można chcieć skasować (prywatność, miejsce)
— nie może to zabrać historii tankowań. Dystans GPS jest i tak czytany
przez obiekt rejestratora (``tracking._internals``), pod jego blokadą.
WAL + ``synchronous=FULL`` (twarde cięcie zasilania przy każdym zgaszeniu
silnika: wpis typu „Licznik” tuż przed zgaszeniem nie może zniknąć po tym,
jak API odpowiedziało 201; zapisów jest kilka dziennie, fsync nic nie kosztuje). Schemat: ``CREATE TABLE IF NOT EXISTS``
+ tabela ``schema_version``; baza z NOWSZEJ wersji (powrót do starszego
BCM) jest tylko czytana — zapis mógłby ją uszkodzić.

Bez GPS: stan licznika i spalanie ręczne
----------------------------------------
Zimą GPS potrafi nie złapać fixa przez całą jazdę — rejestrator nie ma
wtedy punktów, ``distance_between`` daje 0 km i bez innego źródła bak
wyglądałby na pełny w nieskończoność (bez ostrzeżenia o rezerwie). Dlatego:

* przycisk „Licznik” na A3 zapisuje sam stan licznika (tabela
  ``odometer_readings`` w tej samej bazie; dodana bez zmiany
  ``SCHEMA_VERSION`` — starszy BCM po prostu jej nie czyta). Odczyt do
  :data:`ODO_MATCH_S` od tankowania liczy się jako licznik tego tankowania;
* „od pełna” = różnica licznika od ostatniego pełnego tankowania do
  najnowszego odczytu + skalibrowany GPS PO tym odczycie (nigdy oba za ten
  sam czas); ``km_since_source`` mówi, skąd liczba (``odometer``,
  ``odometer+gps``, ``gps``, ``none``);
* GPS = 0 km przez ponad :data:`STALE_S` od pełnego tankowania i żadnego
  odczytu licznika → ``km_since_stale`` z powodem ``no_gps``: ekran pokazuje
  „?” zamiast pełnego baku (to może być brak fixa, nie postój) i prosi o
  „Licznik”;
* pełne tankowanie BEZ licznika, a GPS nie zmierzył drogi do pierwszego
  odczytu (0 km dłużej niż :data:`STALE_S`, albo brak GPS) → stale z powodem
  ``no_fill_odometer``: kolejne odczyty tego nie naprawią (nieznany punkt
  startu), więc ekran prosi o licznik przy NASTĘPNYM tankowaniu;
* spalanie ręczne ``fuel_log.manual_l100`` (2–30 l/100, w config/local.yaml)
  działa, dopóki nie ma zmierzonego; przy jednym zmierzonym odcinku jest z
  nim uśredniane (waga :data:`MANUAL_BLEND_KM` km), od dwóch — tylko pomiar.

Przebieg z komputera silnika (``obd.odometer``, K-Line)
------------------------------------------------------
Licznik w sterowniku pokazuje trochę inną liczbę niż zegary, ale rośnie
razem z nimi. Dlatego stanu ze sterownika nigdy nie pokazujemy jako
licznika: bierzemy z niego tylko PRZYROST od wpisanego stanu („Licznik”
albo tankowanie). Każdy nowy kilometr trafia do tabeli ``ecu_odometer``,
tak jak podał go sterownik. Jego stan co 4 km cofa się o 4 km; prostuje to
dopiero :class:`EcuDistance` (src/obd/ecu_odometer.py), więc także zapisy sprzed
tej poprawki. Wpisanie licznika zapisuje też dokładny stan sterownika z tej chwili.
Gdy sterownik ma dane z odcinka, zastępuje GPS (działa też bez fixa); GPS
liczy wtedy tylko to, co przed pierwszym i po ostatnim jego kilometrze
(moduł ``obd`` wyłączony albo kabel wyjęty nie zatrzymuje licznika). Dwa wpisy licznika odległe o co najmniej :data:`ECU_CALIB_KM` km
dają poprawkę ``Σ zegary / Σ sterownik`` (0,9–1,1).

Paliwo z komputera silnika (``obd.fuel_used``, z dawki wtrysku)
---------------------------------------------------------------
Na każdy kilometr licznika sterownika przypadają litry, które w tym czasie
wtrysnął (tabela ``ecu_fuel``). Przerwa w odczycie zamyka odcinek, więc
kilometry i litry zawsze dotyczą tej samej drogi. Odcinek w toku (także postój
z włączonym silnikiem) czeka w ``ecu_fuel_open``: zgaszenie auta odcina BCM. Od :data:`ECU_FUEL_MIN_KM`
km jest z tego spalanie („ecu”): używane, dopóki nie ma mierzonego z dwóch
tankowań, przed ręcznym. „Od pełna” liczy litry ze sterownika tam, gdzie je
zna, a średnie spalanie tylko dla reszty drogi. A3 pokazuje też osobno
spalanie z ostatnich :data:`ECU_RECENT_KM` km (dopiero gdy tyle się uzbiera)
i od ostatniego tankowania, także częściowego. Dawka to wyliczenie
sterownika, nie pomiar: przedziały między tankowaniami, w których sterownik
widział co najmniej :data:`ECU_FUEL_COVER` drogi, dają poprawkę
``Σ zatankowane / Σ sterownik`` (0,7–1,4).

Klimatyzacja (``vehicle.ac``): kilometry ciepłego silnika przejechane w
całości z klimą albo w całości bez niej idą do tabeli ``ecu_climate``.
Porównywane są tylko przy tej samej prędkości (:func:`compare_climate`), bo
inaczej klima włączana głównie na trasie wyglądałaby na oszczędną.

Publikuje ``fuel.stats`` (po starcie, po każdej zmianie, po końcu trasy
i co :data:`TICK_S` — przybywa km od tankowania) i ``fuel_log._internals``
(``{"fuel_log": FuelLog}``) dla tras web_viewer.
"""

from __future__ import annotations

import bisect
import math
import os
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Optional

from src.audio import announce_api
from src.core.logger import get_logger
from src.core.notifications import publish_notification
from src.obd.ecu_odometer import EcuOdometer

log = get_logger("fuel_log")

SCHEMA_VERSION = 1
#: Granice wpisu. Litry: bak 63 l + zapas (kanister, inny bak) — ponad 120
#: to na pewno literówka (np. 455 zamiast 45,5).
LITRES_MIN, LITRES_MAX = 1.0, 120.0
#: Cena za litr w zł; 0 nie ma sensu (koszt wyszedłby 0), > 30 to literówka.
PRICE_MIN, PRICE_MAX = 0.01, 30.0
ODOMETER_MAX = 2_000_000
NOTE_MAX = 80
#: Litry ponad pojemność baku + tyle → ostrzeżenie (wpis zostaje).
OVER_TANK_MARGIN_L = 5.0
#: Domyślna ``fuel_log.min_interval_km``.
MIN_INTERVAL_KM = 20.0
#: Spalanie przedziału poza tym zakresem nie wchodzi do średnich.
L100_MIN, L100_MAX = 2.0, 30.0
#: Kalibracja GPS: przycięcie współczynnika i zakres przedziałów do niej.
CALIB_MIN, CALIB_MAX = 0.9, 1.1
CALIB_RATIO_MIN, CALIB_RATIO_MAX = 0.5, 2.0
#: Domyślna pojemność baku (Alfa Romeo 156: 63 l), gdy
#: ``fuel_sender.tank_capacity_litres`` brak albo bez sensu.
DEFAULT_TANK_L = 63.0
#: Rezerwa — od tylu litrów w baku zapala się kontrolka (Alfa 156: ~8 l).
#: ``fuel_sender.reserve_litres``; 0 = bez rezerwy, najwyżej połowa baku.
DEFAULT_RESERVE_L = 8.0
TANK_MIN_L, TANK_MAX_L = 20.0, 150.0
#: Tyle ostatnich tankowań idzie w ``fuel.stats`` (lista na A3).
RECENT_COUNT = 5
#: Pozycja GPS starsza niż tyle nie trafia do wpisu.
GPS_FRESH_S = 60.0
#: Co ile sekund przeliczyć ``km_since_full`` w trakcie jazdy.
TICK_S = 60.0
MAX_LIST_LIMIT = 500
#: An odometer reading this close (s) to a refuel counts as that refuel's
#: odometer (typed at the station a few minutes before/after "Zatankowano").
ODO_MATCH_S = 1800.0
#: GPS 0 km this long after the last full fill, with no odometer reading:
#: the distance is unknown (no fix), not "parked" — km_since_stale.
STALE_S = 6 * 3600.0
#: While exactly one measured interval exists, the manual l/100 is blended
#: in as if it had been measured over this many km (one short interval
#: must not swing the estimate wildly).
MANUAL_BLEND_KM = 300.0
#: Odometer jump check for a stand-alone reading: more than this many km
#: per hour since the previous reading (+ slack), capped per day...
ODO_JUMP_KMH = 200.0
ODO_JUMP_SLACK_KM = 50.0
ODO_JUMP_KM_PER_DAY = 1500.0
ODO_SOURCES = ("manual",)
KM_SINCE_SOURCES = ("odometer", "odometer+gps", "odometer+ecu", "gps", "ecu", "none")
#: Engine ECU odometer: the dash and the ECU must both have moved this far
#: before their ratio is trusted (1 km steps on both sides).
ECU_CALIB_KM = 50.0
ECU_TOPIC = "obd.odometer"
#: Litres the engine ECU says it injected (src/obd/edc15c7.py FuelMeter).
ECU_FUEL_TOPIC = "obd.fuel_used"
#: Road with a known fuel flow before the ECU's l/100 km is used, and how much
#: of the newest road it is averaged over.
ECU_FUEL_MIN_KM = 20.0
ECU_FUEL_WINDOW_KM = 1000.0
#: The driver's "last 100 km" figure: shown only once that much is recorded.
ECU_RECENT_KM = 100.0
#: Road since the last refuel before its consumption is shown: the first
#: kilometres of a cold engine say nothing about the tank.
ECU_REFUEL_MIN_KM = 5.0
#: Share of a fill-to-fill distance the ECU must have seen to be corrected by it.
ECU_FUEL_COVER = 0.8
ECU_FUEL_CALIB_MIN, ECU_FUEL_CALIB_MAX = 0.7, 1.4
#: The air conditioning asks for its compressor on and off: it counts as off
#: only after this long without a request.
AC_OFF_AFTER_S = 90.0
AC_FRESH_S = 60.0
#: Below this the engine is warming up and burns more for that reason.
WARM_ENGINE_C = 70.0
#: Consumption with and without A/C is compared inside these speed bands
#: (km/h), over at least so much road of each kind.
AC_BANDS_KMH = (30.0, 50.0, 70.0, 90.0, 110.0)
AC_BAND_MIN_KM, AC_MIN_KM = 3.0, 20.0
AC_ROWS = 6000
#: Odometer readings further apart: the fuel in between is not known.
ECU_FUEL_GAP_S = 30.0
#: Why ``km_since_stale`` is set: ``no_gps`` — GPS 0 km for hours and no
#: reading (a "Licznik" reading fixes it); ``no_fill_odometer`` — the last
#: full fill has no odometer and GPS cannot bridge to the first reading (only
#: the odometer at the NEXT full fill fixes it).
STALE_REASONS = ("no_gps", "no_fill_odometer")

STATS_TOPIC = "fuel.stats"
INTERNALS_TOPIC = "fuel_log._internals"

_NUM_RE = re.compile(r"\s*([0-9]{1,7})(?:[.,]([0-9]{1,3}))?\s*")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

# Notification texts for "no average yet" (same wording as i18n fuel_* keys).
_STATUS_TEXT_PL = {
    "need_second_full": "brak danych do spalania — zatankuj do pełna jeszcze raz",
    "manual": "spalanie ręczne — po 2 tankowaniach do pełna będzie mierzone",
    "ecu": "spalanie ze sterownika silnika — po 2 tankowaniach do pełna będzie mierzone",
    "no_distance": "brak dystansu — wpisz stan licznika przy tankowaniu albo przyciskiem Licznik",
    "intervals_skipped": "odcinki pominięte (za krótkie lub nierealne spalanie) — "
                         "zatankuj do pełna po dłuższej jeździe",
}


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        # A 400-digit JSON integer is valid JSON but overflows float(): it
        # must be "out of range" (400), not an uncaught 500.
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) else None


def parse_number(value: Any) -> Optional[float]:
    """Number from JSON: int/float, or a string with ``,`` or ``.``.

    Strings come from the touch keyboard ("45,5"); anything else (exponents,
    signs, several separators, bool) is not a number here.
    """
    if isinstance(value, str):
        m = _NUM_RE.fullmatch(value)
        if not m:
            return None
        return float(m.group(1) + ("." + m.group(2) if m.group(2) else ""))
    return _finite(value)


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def tank_capacity(config: Any) -> float:
    """``fuel_sender.tank_capacity_litres`` (20–150 l), else 63 l."""
    raw = config.get("fuel_sender.tank_capacity_litres", None) if config is not None else None
    cap = parse_number(raw)
    if cap is None or not TANK_MIN_L <= cap <= TANK_MAX_L:
        if raw is not None:
            log.warning("fuel_sender.tank_capacity_litres=%r poza %g–%g l — przyjmuję %g l",
                        raw, TANK_MIN_L, TANK_MAX_L, DEFAULT_TANK_L)
        return DEFAULT_TANK_L
    return cap


def _litres_pl(value: float) -> str:
    """'7 litrów', '3 litry', '1 litr' — rounded, Polish plural (for speech)."""
    n = max(0, int(round(value)))
    if n == 1:
        return "1 litr"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} litry"
    return f"{n} litrów"


def reserve_litres(config: Any, tank_l: Optional[float] = None) -> float:
    """``fuel_sender.reserve_litres`` (0 … half the tank), else 8 l."""
    tank = tank_l if tank_l is not None else tank_capacity(config)
    raw = config.get("fuel_sender.reserve_litres", None) if config is not None else None
    res = parse_number(raw)
    if res is None or not 0 <= res <= tank / 2:
        if raw is not None:
            log.warning("fuel_sender.reserve_litres=%r poza 0–%g l — przyjmuję %g l",
                        raw, tank / 2, min(DEFAULT_RESERVE_L, tank / 2))
        return min(DEFAULT_RESERVE_L, tank / 2)
    return res


def _odometer_value(data: dict, prev_km: Any, warnings: list) -> tuple[Optional[float], str]:
    """``data["odometer_km"]`` → (km, error). Shared by refuels and readings.

    ``odometer_range`` outside 0..ODOMETER_MAX; ``odometer_backwards`` when
    lower than ``prev_km`` unless ``confirm_odometer: true`` (the older value
    may be the typo) — then a warning.
    """
    odometer = parse_number(data.get("odometer_km"))
    if odometer is None or not 0 <= odometer <= ODOMETER_MAX:
        return None, "odometer_range"
    prev = _finite(prev_km)
    if prev is not None and odometer < prev:
        if data.get("confirm_odometer") is not True:
            return None, "odometer_backwards"
        warnings.append("odometer_backwards")
    return odometer, ""


def odometer_jump_limit_km(elapsed_s: Optional[float]) -> float:
    """Most km plausible between two readings ``elapsed_s`` apart.

    ODO_JUMP_KMH per hour (+ slack), but at most ODO_JUMP_KM_PER_DAY per
    started day. An unknown or negative gap (clock went back) allows only
    the slack — the driver is asked to confirm, nothing is lost.
    """
    if elapsed_s is None or not math.isfinite(elapsed_s) or elapsed_s <= 0:
        return ODO_JUMP_SLACK_KM
    hours = elapsed_s / 3600.0
    days = max(1, math.ceil(elapsed_s / 86400.0))
    return ODO_JUMP_SLACK_KM + min(ODO_JUMP_KMH * hours, ODO_JUMP_KM_PER_DAY * days)


def validate_odometer(data: Any, previous: Optional[dict] = None,
                      now: Optional[float] = None, full_km: Optional[float] = None,
                      tank_l: float = DEFAULT_TANK_L,
                      added_l: float = 0.0) -> tuple[Optional[dict], str, list]:
    """A stand-alone odometer reading (``{odometer_km, confirm_odometer?}``)
    → ``(clean, error, warnings)``.

    ``previous``: the newest known odometer point ``{"km", "ts"}`` (refuel or
    reading); ``full_km``: the odometer at the last full fill, if known.
    Errors: ``bad_request``, ``odometer_required``, ``odometer_range``,
    ``odometer_backwards`` and ``odometer_jump`` — the last two are saved
    only with ``confirm_odometer: true`` (then returned as warnings). A jump
    is more km than plausible since ``previous`` (odometer_jump_limit_km), or
    more since the last full fill than a full tank plus ``added_l`` (litres
    of the partial refuels since that fill) covers at L100_MIN — an extra
    digit typed would otherwise empty the tank estimate and fire the reserve
    warning.
    """
    if not isinstance(data, dict):
        return None, "bad_request", []
    if _blank(data.get("odometer_km")):
        return None, "odometer_required", []
    warnings: list = []
    prev = previous if isinstance(previous, dict) else {}
    odometer, error = _odometer_value(data, prev.get("km"), warnings)
    if error:
        return None, error, []
    jump = False
    prev_km, prev_ts = _finite(prev.get("km")), _finite(prev.get("ts"))
    if prev_km is not None and odometer > prev_km:
        elapsed = (now - prev_ts) if now is not None and prev_ts is not None else None
        jump = odometer - prev_km > odometer_jump_limit_km(elapsed)
    fk = _finite(full_km)
    extra_l = _finite(added_l) or 0.0
    if fk is not None and odometer - fk > (tank_l + max(0.0, extra_l)) / L100_MIN * 100.0:
        jump = True
    if jump:
        if data.get("confirm_odometer") is not True:
            return None, "odometer_jump", []
        warnings.append("odometer_jump")
    return {"odometer_km": round(odometer, 1)}, "", warnings


def parse_manual_l100(value: Any) -> tuple[Optional[float], str]:
    """Manual consumption from the UI/config → (l/100 or None, error).

    None / "" clears it (no error). Numbers or strings with ``,``/``.``;
    L100_MIN..L100_MAX, else ``manual_range``.
    """
    if _blank(value):
        return None, ""
    v = parse_number(value)
    if v is None or not L100_MIN <= v <= L100_MAX:
        return None, "manual_range"
    return round(v, 2), ""


def validate_refuel(data: Any, previous: Optional[dict] = None,
                    tank_l: float = DEFAULT_TANK_L) -> tuple[Optional[dict], str, list]:
    """Untrusted JSON body → ``(clean, error, warnings)``.

    ``error`` is '' when ``clean`` is usable, else a code the UI translates:
    ``bad_request``, ``litres_required``, ``litres_range``, ``price_range``,
    ``odometer_range``, ``odometer_backwards`` (smaller than the previous
    entry's — saved only with ``confirm_odometer: true``: the old entry may
    be the typo), ``bad_full``, ``note_too_long``.
    """
    if not isinstance(data, dict):
        return None, "bad_request", []
    warnings: list = []
    if _blank(data.get("litres")):
        return None, "litres_required", []
    litres = parse_number(data.get("litres"))
    if litres is None or not LITRES_MIN <= litres <= LITRES_MAX:
        return None, "litres_range", []
    if litres > tank_l + OVER_TANK_MARGIN_L:
        warnings.append("litres_over_tank")
    price = None
    if not _blank(data.get("price_per_l")):
        price = parse_number(data.get("price_per_l"))
        if price is None or not PRICE_MIN <= price <= PRICE_MAX:
            return None, "price_range", []
    odometer = None
    if not _blank(data.get("odometer_km")):
        odometer, error = _odometer_value(data, (previous or {}).get("odometer_km"), warnings)
        if error:
            return None, error, []
    full = data.get("full", True)
    if not isinstance(full, bool):
        return None, "bad_full", []
    note = data.get("note")
    if _blank(note):
        note = None
    elif not isinstance(note, str):
        return None, "bad_request", []
    else:
        note = _CTRL_RE.sub(" ", note).strip()
        if len(note) > NOTE_MAX:
            return None, "note_too_long", []
    return ({"litres": round(litres, 3),
             "price_per_l": round(price, 3) if price is not None else None,
             "odometer_km": round(odometer, 1) if odometer is not None else None,
             "full": full, "note": note}, "", warnings)


# ── interval maths (pure) ────────────────────────────────────────────────

def _clamp(value: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, value))


def _odo_points(rows: list, readings: Optional[list]) -> list:
    """Merged odometer timeline ``[(ts, km), …]`` (oldest first) from the
    refuels' own odometer values and the stand-alone readings."""
    pts = []
    for r in list(rows) + list(readings or []):
        ts, km = _finite(r.get("ts")), _finite(r.get("odometer_km"))
        if ts is not None and km is not None:
            pts.append((ts, km))
    pts.sort()
    return pts


def _odo_at(refuel: dict, readings: list) -> tuple[Optional[float], Optional[float]]:
    """The odometer at ``refuel`` → (km, ts of that value): its own value,
    else the stand-alone reading closest in time within ODO_MATCH_S."""
    own = _finite(refuel.get("odometer_km"))
    if own is not None:
        return own, refuel["ts"]
    best = None
    for ts, km in readings:
        d = abs(ts - refuel["ts"])
        if d <= ODO_MATCH_S and (best is None or d < best[0]):
            best = (d, ts, km)
    return (best[2], best[1]) if best else (None, None)


class EcuDistance:
    """Kilometres driven, from the engine ECU's odometer (points ``(ts, km)``).

    The ECU's number differs from the dash, so only its growth is used,
    corrected by what the dash showed between two typed readings.
    """

    def __init__(self, points: list, dash: list) -> None:
        self._times = [ts for ts, _ in points]
        self._driven: list = []
        road, total = EcuOdometer(), 0.0
        for _, reading in points:
            total += road.step(reading)
            self._driven.append(total)
        self.factor = 1.0
        known = [(ts, km) for ts, km in dash if self._at(ts) is not None]
        if len(known) >= 2:
            seen = known[-1][1] - known[0][1]
            driven = self._at(known[-1][0]) - self._at(known[0][0])
            if seen >= ECU_CALIB_KM and driven >= ECU_CALIB_KM \
                    and CALIB_RATIO_MIN <= seen / driven <= CALIB_RATIO_MAX:
                self.factor = _clamp(seen / driven, CALIB_MIN, CALIB_MAX)

    def _at(self, ts: float) -> Optional[float]:
        index = bisect.bisect_right(self._times, ts) - 1
        return self._driven[index] if index >= 0 else None

    def between(self, start: float, end: Optional[float],
                gps: Callable[[float, Optional[float]], float]) -> Optional[float]:
        """km in ``[start, end]`` (None = until now); None = the ECU says
        nothing about that time and GPS has to do. ``gps`` fills the time
        between a bound and the ECU kilometre before it."""
        first = bisect.bisect_right(self._times, start) - 1
        last = len(self._times) - 1 if end is None else bisect.bisect_right(self._times, end) - 1
        if first < 0 or last <= first:
            return None
        km = (self._driven[last] - self._driven[first]) * self.factor
        km -= min(gps(self._times[first], start),
                  (self._driven[first + 1] - self._driven[first]) * self.factor)
        return max(0.0, km + gps(self._times[last], end))


class EcuFuel:
    """Litres injected by the engine ECU per stretch of road, rows
    ``(ts of the end, km, litres)`` oldest first, both in the ECU's units."""

    def __init__(self, rows: list) -> None:
        self._times = [r[0] for r in rows]
        self._km, self._litres = [0.0], [0.0]
        for _, km, litres in rows:
            self._km.append(self._km[-1] + km)
            self._litres.append(self._litres[-1] + litres)

    def between(self, start: float, end: Optional[float] = None) -> tuple[float, float]:
        """(km, litres) the ECU knows of in ``(start, end]``."""
        a = bisect.bisect_right(self._times, start)
        b = len(self._times) if end is None else bisect.bisect_right(self._times, end)
        b = max(a, b)
        return self._km[b] - self._km[a], self._litres[b] - self._litres[a]

    def newest(self, km: float) -> tuple[float, float]:
        """(km, litres) of the newest road, about ``km`` long at most."""
        a = bisect.bisect_left(self._km, self._km[-1] - km)
        return self._km[-1] - self._km[a], self._litres[-1] - self._litres[a]

    def last(self, km: float) -> tuple[float, float]:
        """(km, litres) of the newest road, at least ``km`` long when there is
        that much, else all of it."""
        # The margin: a sum of float kilometres may end a hair short
        a = max(0, bisect.bisect_right(self._km, self._km[-1] - km + 1e-6) - 1)
        return self._km[-1] - self._km[a], self._litres[-1] - self._litres[a]


def compare_climate(rows: list, km_factor: float = 1.0, fuel_factor: float = 1.0) -> dict:
    """Consumption with and without the air conditioning at the same speeds.

    ``rows``: ``(km, litres, seconds, ac)``. Every speed band counts with the
    shorter of its two distances on both sides, so the mix of town and
    motorway is the same. ``km_on``/``km_off``: road of each kind so far;
    ``with``/``without``/``diff`` (l/100 km) are None until
    :data:`AC_MIN_KM` km can be matched.
    """
    bands: dict = {}
    total = [0.0, 0.0]
    for km, litres, seconds, ac in rows:
        if km <= 0 or seconds <= 0:
            continue
        side = 1 if ac else 0
        band = bisect.bisect_right(AC_BANDS_KMH, km / seconds * 3600.0)
        sums = bands.setdefault(band, [[0.0, 0.0], [0.0, 0.0]])[side]
        sums[0] += km
        sums[1] += litres
        total[side] += km
    matched, burnt = 0.0, [0.0, 0.0]
    for off, on in bands.values():
        km = min(off[0], on[0])
        if km >= AC_BAND_MIN_KM:
            matched += km
            burnt[0] += km * off[1] / off[0]
            burnt[1] += km * on[1] / on[0]
    out = {"km_on": round(total[1] * km_factor, 1), "km_off": round(total[0] * km_factor, 1),
           "matched_km": round(matched * km_factor, 1),
           "with": None, "without": None, "diff": None}
    if matched * km_factor >= AC_MIN_KM:
        without, with_ac = (b * fuel_factor / (matched * km_factor) * 100.0 for b in burnt)
        out.update({"with": round(with_ac, 2), "without": round(without, 2),
                    "diff": round(with_ac - without, 2)})
    return out


def compute_stats(rows: list, gps_distance: Optional[Callable[[float, Optional[float]],
                                                                Optional[float]]],
                  tank_l: float = DEFAULT_TANK_L,
                  min_interval_km: float = MIN_INTERVAL_KM,
                  reserve_l: float = DEFAULT_RESERVE_L,
                  odo_readings: Optional[list] = None,
                  manual_l100: Optional[float] = None,
                  now: Optional[float] = None,
                  ecu_points: Optional[list] = None,
                  ecu_fuel: Optional[list] = None,
                  climate: Optional[list] = None) -> dict:
    """Statistics from all refuels (oldest first). See the module docstring.

    ``gps_distance(start_ts, end_ts_or_None)`` → km or None (no tracker).
    ``odo_readings``: stand-alone odometer readings ``{"ts", "odometer_km"}``
    (any order); ``manual_l100``: the driver's consumption (used until a
    measured one exists); ``now``: wall clock for the stale check;
    ``ecu_points``: the engine ECU's odometer, ``(ts, km)`` oldest first;
    ``ecu_fuel``: its fuel, ``(ts, km, litres)`` (:class:`EcuFuel`);
    ``climate``: road with and without A/C (:func:`compare_climate`).
    Returns the ``fuel.stats`` payload without ``updated_at``.
    """
    gps = gps_distance if gps_distance is not None else (lambda a, b: None)
    now = time.time() if now is None else now
    readings = _odo_points([], odo_readings)
    timeline = _odo_points(rows, odo_readings)
    ecu = EcuDistance(ecu_points or [], timeline)
    fulls = [i for i, r in enumerate(rows) if r.get("full")]
    raw: list = []
    for a, b in zip(fulls, fulls[1:]):
        ra, rb = rows[a], rows[b]
        inside = rows[a + 1:b + 1]
        litres = sum(r["litres"] for r in inside)
        # A reading typed at the station counts as the fill's own odometer.
        odo_a, _ = _odo_at(ra, readings)
        odo_b, _ = _odo_at(rb, readings)
        odo_km = odo_b - odo_a if odo_a is not None and odo_b is not None \
            and odo_b - odo_a > 0 else None
        gps_km = _finite(gps(ra["ts"], rb["ts"]))
        priced = all(r.get("price_per_l") is not None for r in inside)
        cost = sum(r["litres"] * r["price_per_l"] for r in inside) if priced else None
        raw.append({"end_id": rb["id"], "start_ts": ra["ts"], "end_ts": rb["ts"],
                    "litres": litres, "odo_km": odo_km,
                    "gps_km": gps_km if gps_km and gps_km > 0 else None,
                    "cost": cost})

    # GPS calibration from intervals that have both measurements.
    sum_odo = sum_gps = 0.0
    samples = 0
    for iv in raw:
        if iv["odo_km"] and iv["gps_km"] and iv["odo_km"] >= min_interval_km:
            ratio = iv["odo_km"] / iv["gps_km"]
            if CALIB_RATIO_MIN <= ratio <= CALIB_RATIO_MAX:
                sum_odo += iv["odo_km"]
                sum_gps += iv["gps_km"]
                samples += 1
    factor = _clamp(sum_odo / sum_gps, CALIB_MIN, CALIB_MAX) if samples else 1.0

    def tracked_km(a: float, b: Optional[float]) -> float:
        return max(0.0, _finite(gps(a, b)) or 0.0) * factor

    intervals: dict = {}
    usable: list = []
    for iv in raw:
        ecu_km = ecu.between(iv["start_ts"], iv["end_ts"], tracked_km)
        if iv["odo_km"] is not None:
            dist, source = iv["odo_km"], "odometer"
        elif ecu_km:
            dist, source = ecu_km, "ecu"
        elif iv["gps_km"] is not None:
            dist, source = iv["gps_km"] * factor, "gps"
        else:
            dist, source = None, "none"
        l100 = iv["litres"] / dist * 100.0 if dist else None
        ok = bool(dist and dist >= min_interval_km and l100 is not None
                  and L100_MIN <= l100 <= L100_MAX)
        info = {"km": round(dist, 1) if dist else None, "source": source,
                "litres": round(iv["litres"], 2),
                "l100": round(l100, 2) if l100 is not None else None,
                "cost": round(iv["cost"], 2) if iv["cost"] is not None else None,
                "usable": ok}
        intervals[iv["end_id"]] = info
        if ok:
            usable.append((info, iv["litres"], dist, iv["cost"]))

    avg_last = usable[-1][0]["l100"] if usable else None
    total_l = sum(u[1] for u in usable)
    total_km = sum(u[2] for u in usable)
    avg_overall = round(total_l / total_km * 100.0, 2) if total_km > 0 else None
    priced = [u for u in usable if u[3] is not None]
    priced_km = sum(u[2] for u in priced)
    cost_per_100 = round(sum(u[3] for u in priced) / priced_km * 100.0, 2) \
        if priced_km > 0 else None

    # What the ECU says it injected, corrected by what was really refuelled
    burnt = EcuFuel(ecu_fuel or [])
    poured = injected = 0.0
    for iv in raw:
        info = intervals[iv["end_id"]]
        km_seen, litres_seen = burnt.between(iv["start_ts"], iv["end_ts"])
        km_seen *= ecu.factor
        if info["usable"] and litres_seen > 0 and km_seen >= ECU_FUEL_COVER * info["km"]:
            whole = litres_seen * info["km"] / km_seen
            if CALIB_RATIO_MIN <= iv["litres"] / whole <= CALIB_RATIO_MAX:
                poured += iv["litres"]
                injected += whole
    fuel_factor = _clamp(poured / injected, ECU_FUEL_CALIB_MIN, ECU_FUEL_CALIB_MAX) \
        if injected > 0 else 1.0
    ecu_l100 = None
    km_seen, litres_seen = burnt.newest(ECU_FUEL_WINDOW_KM)
    if km_seen >= ECU_FUEL_MIN_KM:
        value = litres_seen * fuel_factor / (km_seen * ecu.factor) * 100.0
        if L100_MIN <= value <= L100_MAX:
            ecu_l100 = round(value, 2)

    def ecu_stretch(km_seen: float, litres_seen: float, min_km: float) -> dict:
        """Corrected km, litres and l/100 km (None below ``min_km``)."""
        km = km_seen * ecu.factor
        litres = litres_seen * fuel_factor
        value = litres / km * 100.0 if km >= min_km - 1e-6 else None
        return {"km": round(km, 1), "litres": round(litres, 2),
                "l100": round(value, 2) if value is not None
                and L100_MIN <= value <= L100_MAX else None}

    ecu_recent = ecu_stretch(*burnt.last(ECU_RECENT_KM / ecu.factor), ECU_RECENT_KM)
    # Since the last refuel, partial ones too; None = nothing refuelled yet
    ecu_refuel = ecu_stretch(*burnt.between(rows[-1]["ts"]), ECU_REFUEL_MIN_KM) \
        if rows else None

    # Effective consumption: measured wins, then the ECU's; the manual value fills the gap
    # before the first usable interval and softens a single one.
    manual = _finite(manual_l100)
    if manual is not None and not L100_MIN <= manual <= L100_MAX:
        manual = None
    measured = avg_overall if avg_overall is not None else avg_last
    blend = False
    if measured is not None:
        avg, cons_src = measured, "measured"
        if manual is not None and len(usable) == 1:
            litres_m, km_m = usable[0][1], usable[0][2]
            avg = round((litres_m + manual * MANUAL_BLEND_KM / 100.0)
                        / (km_m + MANUAL_BLEND_KM) * 100.0, 2)
            blend = True
    elif ecu_l100 is not None:
        avg, cons_src = ecu_l100, "ecu"
    elif manual is not None:
        avg, cons_src = manual, "manual"
    else:
        avg, cons_src = None, None

    def driven_km(a: float, b: Optional[float]) -> Optional[float]:
        """The engine ECU's odometer where it was read, GPS elsewhere."""
        e = ecu.between(a, b, tracked_km)
        if e is not None:
            return e
        g = _finite(gps(a, b))
        return max(0.0, g) * factor if g is not None else None

    def by_ecu(a: float) -> bool:
        return ecu.between(a, None, tracked_km) is not None

    km_since = used = left = rng = rng_reserve = None
    km_src, km_as_of, stale = "none", None, False
    stale_reason: Optional[str] = None
    if fulls:
        lf = rows[fulls[-1]]
        o_full, o_full_ts = _odo_at(lf, readings)
        # Odometer points from the fill on (a reading at the station just
        # before "Zatankowano" is the fill's own odometer, so it counts).
        bound = lf["ts"] if o_full_ts is None else min(lf["ts"], o_full_ts)
        after = [p for p in timeline if p[0] >= bound]
        newest = after[-1] if after else None
        if newest is not None and o_full is not None and newest[0] == o_full_ts:
            # Only the fill's own odometer: it says nothing about the km
            # since — GPS (and the stale check) decide below.
            newest = None
        if newest is not None and o_full is not None and newest[1] >= o_full:
            # Odometer delta, then GPS only AFTER the newest reading: the
            # same kilometres are never counted twice.
            post = driven_km(max(newest[0], lf["ts"]), None)
            km_since = (newest[1] - o_full) + (post or 0.0)
            km_src = "odometer" if not post else "odometer+ecu" \
                if by_ecu(max(newest[0], lf["ts"])) else "odometer+gps"
            km_as_of = newest[0]
        elif newest is not None and o_full is None and newest[0] >= lf["ts"]:
            # No odometer at the fill: GPS bridges the fill → first reading.
            # GPS 0 km is trusted (parked) only when the first reading came
            # soon after the fill; 0 km over hours may be "no fix all day".
            first = after[0]
            pre = driven_km(lf["ts"], first[0])
            if pre is not None and (pre > 0 or first[0] - lf["ts"] <= STALE_S) \
                    and newest[1] >= first[1]:
                post = driven_km(newest[0], None)
                km_since = pre + (newest[1] - first[1]) + (post or 0.0)
                km_src = "odometer" if not (pre or post) \
                    else "odometer+ecu" if by_ecu(lf["ts"]) else "odometer+gps"
                km_as_of = newest[0]
            else:
                # Readings exist but the start is unknown: never pretend.
                # More readings cannot fix this — only the odometer at the
                # next full fill, so the screen must not ask for "Licznik".
                stale, stale_reason = True, "no_fill_odometer"
        else:
            g = driven_km(lf["ts"], None)
            if g is not None:
                if g == 0 and now - lf["ts"] > STALE_S:
                    # distance_between gives 0.0 with NO points (no fix all
                    # winter) as well as when parked: after hours with
                    # nothing at all, the distance is unknown, not zero.
                    stale, stale_reason = True, "no_gps"
                else:
                    km_since, km_src = g, "ecu" if by_ecu(lf["ts"]) else "gps"
        if km_since is not None:
            km_since = round(km_since, 1)
        added = sum(r["litres"] for r in rows[fulls[-1] + 1:])
        if km_since is not None and avg is not None:
            # Litres the ECU counted, the average only for the rest of the road
            km_seen, litres_seen = burnt.between(rows[fulls[-1]]["ts"])
            rest = max(0.0, km_since - km_seen * ecu.factor)
            used = round(litres_seen * fuel_factor + rest * avg / 100.0, 1)
            left = round(_clamp(tank_l - used + added, 0.0, tank_l), 1)
            rng = round(left / avg * 100.0) if avg > 0 else None
            # Distance until the reserve light comes on (0 once in reserve).
            rng_reserve = round(max(0.0, left - reserve_l) / avg * 100.0) if avg > 0 else None

    last_odo = timeline[-1] if timeline else None
    # The newest stand-alone reading (the one "Usuń ostatni odczyt" undoes).
    valid = [r for r in odo_readings or [] if isinstance(r.get("id"), int)
             and _finite(r.get("ts")) is not None and _finite(r.get("odometer_km")) is not None]
    newest_reading = max(valid, key=lambda r: (r["ts"], r["id"])) if valid else None
    odo_now = None
    if last_odo is not None:
        since = driven_km(last_odo[0], None)
        odo_now = round(last_odo[1] + (since or 0.0))

    # Each "no average" case gets its own status: telling the driver to fill
    # up "once more" after the third full fill (all intervals unusable) lies.
    status_hint: Optional[str] = None
    if not rows:
        status = "empty"
    elif avg_overall is None and avg_last is None:
        if not fulls:
            status = "need_first_full"
        elif len(fulls) == 1:
            status = "need_second_full"
        elif all(intervals.get(rows[b]["id"], {}).get("source") == "none"
                 for b in fulls[1:]):
            status = "no_distance"
        else:
            status = "intervals_skipped"
        if fulls and cons_src == "ecu":
            status_hint = status if status in ("no_distance", "intervals_skipped") else None
            status = "ecu"
        elif fulls and manual is not None:
            # Every estimate runs on the manual value: say so, and keep the
            # advice why nothing is measured yet as a second line.
            status_hint = status if status in ("no_distance", "intervals_skipped") else None
            status = "manual"
    else:
        status = "ok"

    recent = []
    for r in reversed(rows[-RECENT_COUNT:]):
        recent.append({"id": r["id"], "ts": r["ts"], "litres": r["litres"],
                       "price_per_l": r.get("price_per_l"),
                       "odometer_km": r.get("odometer_km"), "full": bool(r.get("full")),
                       "interval": intervals.get(r["id"])})
    last = rows[-1] if rows else None
    return {
        "status": status,
        "status_hint": status_hint,
        "count": len(rows),
        "avg_l100_last": avg_last,
        "avg_l100_overall": avg_overall,
        "cost_per_100km": cost_per_100,
        "km_since_full": km_since,
        "litres_used_est": used,
        "fuel_left_est_l": left,
        "est_range_km": rng,
        "tank_capacity_l": tank_l,
        "reserve_l": reserve_l,
        "in_reserve": left is not None and left <= reserve_l,
        "range_to_reserve_km": rng_reserve,
        "avg_l100_effective": avg,
        "consumption_source": cons_src,
        "consumption_blend": blend,
        "manual_l100": manual,
        "km_since_source": km_src,
        "km_since_as_of": km_as_of,
        "km_since_stale": stale,
        "km_since_stale_reason": stale_reason,
        "last_odometer": ({"km": last_odo[1], "ts": last_odo[0]} if last_odo else None),
        "odometer_now_est": odo_now,
        "last_reading": ({"id": newest_reading["id"], "km": newest_reading["odometer_km"],
                          "ts": newest_reading["ts"]} if newest_reading else None),
        "calibration": {"factor": round(factor, 4), "samples": samples},
        "ecu_factor": round(ecu.factor, 4),
        "ecu_fuel_factor": round(fuel_factor, 4),
        "ecu_l100": ecu_l100,
        "ecu_recent": ecu_recent,
        "ecu_since_refuel": ecu_refuel,
        "climate": compare_climate(climate or [], ecu.factor, fuel_factor),
        "gps_available": gps_distance is not None,
        "last_refuel": ({"id": last["id"], "ts": last["ts"], "litres": last["litres"],
                         "price_per_l": last.get("price_per_l"),
                         "odometer_km": last.get("odometer_km"),
                         "full": bool(last.get("full"))} if last else None),
        "recent": recent,
        "intervals": intervals,
    }


# ── the module ───────────────────────────────────────────────────────────

_COLUMNS = "id, ts, litres, price_per_l, odometer_km, full, lat, lon, note"


def _row(r) -> dict:
    return {"id": r[0], "ts": r[1], "litres": r[2], "price_per_l": r[3],
            "odometer_km": r[4], "full": bool(r[5]), "lat": r[6], "lon": r[7],
            "note": r[8]}


class FuelLog:
    """Refuel storage + ``fuel.stats`` publication.

    Args:
        event_bus: EventBus (``tracking.trip_ended`` in; ``fuel.stats`` out).
        config: dotted ``get`` (``fuel_log.*``, ``fuel_sender.tank_capacity_litres``).
        wall_clock: epoch seconds stored with every refuel (and compared
            with the tracker's trip times, which use the same clock).
        clock: monotonic seconds (GPS freshness).
    """

    def __init__(self, event_bus, config=None,
                 wall_clock: Callable[[], float] = time.time,
                 clock: Callable[[], float] = time.monotonic):
        self.bus = event_bus
        cfg = (lambda k, d: config.get(k, d)) if config is not None else (lambda k, d: d)
        self.db_path = str(cfg("fuel_log.db_path", "data/fuel_log.db"))
        mik = parse_number(cfg("fuel_log.min_interval_km", MIN_INTERVAL_KM))
        self.min_interval_km = mik if mik is not None and 1 <= mik <= 1000 else MIN_INTERVAL_KM
        self.tank_l = tank_capacity(config)
        self.reserve_l = reserve_litres(config, self.tank_l)
        # Driver's consumption (Settings / A3 "Spalanie"): config/local.yaml,
        # changed live through set_manual_l100().
        raw_manual = cfg("fuel_log.manual_l100", None)
        self.manual_l100, err = parse_manual_l100(raw_manual)
        if err:
            log.warning("fuel_log.manual_l100=%r poza %g–%g l/100 — pomijam",
                        raw_manual, L100_MIN, L100_MAX)
        self._reserve_warned = False
        self._wall = wall_clock
        self._clock = clock
        self._lock = threading.Lock()
        self._db: Optional[sqlite3.Connection] = None
        self._readonly = False
        self._stop_evt = threading.Event()
        # Set from bus callbacks; the tick thread recomputes. Stats read SQLite
        # and the tracker (its lock), which must not run inside a callback.
        self._dirty = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._warned_no_tracker = False
        self._ecu_lock = threading.Lock()
        self._ecu_last: Optional[float] = None          # newest reading to store
        self._ecu_seen: Optional[tuple] = None          # newest reading, clock
        self._ecu_road = EcuOdometer()
        self._ecu_driven = 0.0          # km since the start, for the fuel stretches
        self._ecu_new: list = []        # (ts, km, exact moment wanted) not stored yet
        self._fuel_used: Optional[float] = None         # newest obd.fuel_used
        self._fuel_from: Optional[tuple] = None         # km, litres, clock where the stretch began
        self._fuel_seen: Optional[tuple] = None         # clock, km, litres, wall of the last reading
        self._fuel_open: Optional[tuple] = None         # the stored unfinished stretch
        self._fuel_new: list = []       # (ts, km, litres) not stored yet
        self._ac_read: Optional[float] = None           # clock of the last vehicle.ac
        self._ac_on: Optional[float] = None             # ... that was on
        self._coolant: Optional[tuple] = None           # °C, clock
        self._ac_stretch: set = set()                   # True / False / None since _fuel_from
        self._ac_new: list = []         # (ts, km, litres, seconds, ac) not stored yet
        self._init_db()

    # ── storage ──────────────────────────────────────────────────────────

    def _init_db(self) -> None:
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        self._db = sqlite3.connect(self.db_path, check_same_thread=False, timeout=2.0)
        self._db.execute("PRAGMA journal_mode=WAL")
        # FULL, not NORMAL: in WAL mode NORMAL keeps commits atomic but may
        # lose the last ones on a power cut — and every engine-off is one.
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = self._db.execute("SELECT MAX(version) FROM schema_version").fetchone()
        version = row[0] if row else None
        if version is not None and version > SCHEMA_VERSION:
            # A newer BCM wrote this file; writing with the old schema could
            # break it for that version. Read what we understand, write nothing.
            self._readonly = True
            log.error("Dziennik tankowań %s ma schemat v%d (ten BCM zna v%d) — tylko odczyt",
                      self.db_path, version, SCHEMA_VERSION)
            return
        self._db.execute("""CREATE TABLE IF NOT EXISTS refuels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            litres REAL NOT NULL,
            price_per_l REAL,
            odometer_km REAL,
            full INTEGER NOT NULL DEFAULT 1,
            lat REAL, lon REAL,
            note TEXT
        )""")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_refuels_ts ON refuels(ts)")
        # Stand-alone odometer readings ("Licznik" on A3). Added without a
        # schema version bump: a new table only — an older BCM ignores it,
        # while a bump would make a rolled-back BCM open the log read-only.
        self._db.execute("""CREATE TABLE IF NOT EXISTS odometer_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            odometer_km REAL NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual'
        )""")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_odometer_ts ON odometer_readings(ts)")
        # Engine ECU odometer, one row per new kilometre; a new table only, as above
        self._db.execute("CREATE TABLE IF NOT EXISTS ecu_odometer ("
                         "ts REAL PRIMARY KEY, km REAL NOT NULL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS ecu_fuel ("
                         "ts REAL PRIMARY KEY, km REAL NOT NULL, litres REAL NOT NULL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS ecu_climate ("
                         "ts REAL PRIMARY KEY, km REAL NOT NULL, litres REAL NOT NULL, "
                         "seconds REAL NOT NULL, ac INTEGER NOT NULL)")
        # The stretch still under way, one row; what the last run left there
        # (the engine off cuts the power) is finished now.
        self._db.execute("CREATE TABLE IF NOT EXISTS ecu_fuel_open ("
                         "ts REAL PRIMARY KEY, km REAL NOT NULL, litres REAL NOT NULL)")
        self._db.execute("INSERT OR IGNORE INTO ecu_fuel SELECT ts, km, litres FROM ecu_fuel_open")
        self._db.execute("DELETE FROM ecu_fuel_open")
        if version is None:
            self._db.execute("INSERT INTO schema_version (version) VALUES (?)",
                             (SCHEMA_VERSION,))
        self._db.commit()
        # Refuels carry the fill-up position: owner-only like the weather cache
        # (not os.umask: it is process-wide and other threads create files).
        # The -wal/-shm files exist now and live as long as the connection.
        self._restrict_files()

    def _restrict_files(self) -> None:
        """chmod 0600 the DB and its WAL/SHM (a file left 0644 by an older run)."""
        for suffix in ("", "-wal", "-shm"):
            path = self.db_path + suffix
            try:
                if os.path.exists(path):
                    os.chmod(path, 0o600)
            except OSError as e:
                log.debug("Dziennik tankowań: chmod %s nieudany: %s", path, e)

    def _rows(self) -> list:
        """All refuels, oldest first (caller holds the lock)."""
        if self._db is None:
            return []
        cur = self._db.execute(f"SELECT {_COLUMNS} FROM refuels ORDER BY ts, id")
        return [_row(r) for r in cur.fetchall()]

    def _odo_rows(self) -> list:
        """All odometer readings, oldest first (caller holds the lock). A
        read-only DB from a newer BCM may lack the table: no readings."""
        if self._db is None:
            return []
        try:
            cur = self._db.execute("SELECT id, ts, odometer_km, source FROM odometer_readings"
                                   " ORDER BY ts, id")
        except sqlite3.Error:
            return []
        return [{"id": r[0], "ts": r[1], "odometer_km": r[2], "source": r[3]}
                for r in cur.fetchall()]

    def _ecu_rows(self) -> list:
        """ECU odometer points, oldest first (caller holds the lock)."""
        if self._db is None:
            return []
        try:
            return self._db.execute("SELECT ts, km FROM ecu_odometer ORDER BY ts").fetchall()
        except sqlite3.Error:
            return []

    def ecu_fuel_rows(self) -> list:
        """The ECU's fuel ``(ts, km, litres)``, oldest first."""
        with self._lock:
            return self._ecu_fuel_rows()

    def _ecu_fuel_rows(self) -> list:
        """The same, for a caller that holds the lock."""
        if self._db is None:
            return []
        try:
            rows = self._db.execute("SELECT ts, km, litres FROM ecu_fuel ORDER BY ts").fetchall()
        except sqlite3.Error:
            return []
        return rows + [self._fuel_open] if self._fuel_open is not None else rows

    def _climate_rows(self) -> list:
        """The newest road with and without A/C (caller holds the lock)."""
        if self._db is None:
            return []
        try:
            return self._db.execute("SELECT km, litres, seconds, ac FROM ecu_climate"
                                    " ORDER BY ts DESC LIMIT ?", (AC_ROWS,)).fetchall()
        except sqlite3.Error:
            return []

    def _on_ac(self, topic, value, ts=None) -> None:
        with self._ecu_lock:
            self._ac_read = self._clock()
            if value is True:
                self._ac_on = self._ac_read

    def _on_coolant(self, topic, value, ts=None) -> None:
        temp = _finite(value)
        with self._ecu_lock:
            self._coolant = (temp, self._clock()) if temp is not None else None

    def _climate_now(self, now: float) -> Optional[bool]:
        """A/C on or off; None = not known or the engine is still cold."""
        if self._ac_read is None or now - self._ac_read > AC_FRESH_S or self._coolant is None \
                or now - self._coolant[1] > AC_FRESH_S or self._coolant[0] < WARM_ENGINE_C:
            return None
        return self._ac_on is not None and now - self._ac_on <= AC_OFF_AFTER_S

    def _on_ecu_fuel(self, topic, value, ts=None) -> None:
        litres = _finite(value)
        with self._ecu_lock:
            self._fuel_used = litres if litres is not None and litres >= 0 else None

    def _fuel_stretch(self, km: float) -> None:
        """Pair the injected litres with the road (caller holds _ecu_lock).
        A gap in the readings ends the stretch: road without its fuel, or
        fuel without its road, would bend the consumption."""
        now, litres, seen = self._clock(), self._fuel_used, self._fuel_seen
        wall = float(self._wall())
        if litres is None or seen is None or self._fuel_from is None \
                or now - seen[0] > ECU_FUEL_GAP_S or litres < seen[2]:
            self._close_stretch()
            self._fuel_seen = (now, km, litres, wall) if litres is not None else None
            self._fuel_from = (km, litres, now) if litres is not None else None
            self._ac_stretch = {self._climate_now(now)}
            return
        self._fuel_seen = (now, km, litres, wall)
        km0, litres0, began = self._fuel_from
        self._ac_stretch.add(self._climate_now(now))
        if km - km0 >= 1.0 - 1e-6:
            self._fuel_new.append((wall, km - km0, litres - litres0))
            if self._ac_stretch in ({True}, {False}):       # the whole stretch alike
                self._ac_new.append((wall, km - km0, litres - litres0, now - began,
                                     int(True in self._ac_stretch)))
            self._fuel_from = (km, litres, now)
            self._ac_stretch = {self._climate_now(now)}

    def _open_stretch(self) -> Optional[tuple]:
        """(ts, km, litres) of the stretch under way (caller holds _ecu_lock)."""
        if self._fuel_from is None or self._fuel_seen is None:
            return None
        _, km, litres, wall = self._fuel_seen
        burnt = litres - self._fuel_from[1]
        return (wall, km - self._fuel_from[0], burnt) if burnt > 0 else None

    def _close_stretch(self, ts: Optional[float] = None) -> None:
        """Keep the stretch under way as it is, dated ``ts`` (caller holds
        _ecu_lock); the next one starts at the last reading."""
        stretch = self._open_stretch()
        if stretch is None:
            return
        self._fuel_new.append(stretch if ts is None else (ts, *stretch[1:]))
        seen, _, litres, _ = self._fuel_seen
        self._fuel_from = (self._fuel_seen[1], litres, seen)
        self._ac_stretch = {self._climate_now(seen)}

    def _mark_ecu(self, ts: float) -> None:
        """A refuel or a typed odometer at ``ts``: note what the ECU showed at
        that very moment, not at its last full kilometre."""
        with self._ecu_lock:
            self._close_stretch(ts)
            if self._ecu_seen is not None and self._clock() - self._ecu_seen[1] <= ECU_FUEL_GAP_S:
                self._ecu_last = self._ecu_seen[0]
                self._ecu_new.append((ts, self._ecu_last, True))
        self._store_ecu()

    def _on_ecu_odometer(self, topic, value, ts=None) -> None:
        """Only remember it: SQLite is written by the tick thread."""
        km = _finite(value)
        if km is None or not 0 < km <= ODOMETER_MAX:
            return
        with self._ecu_lock:
            self._ecu_driven += self._ecu_road.step(km)
            self._ecu_seen = (km, self._clock())
            self._fuel_stretch(self._ecu_driven)
            if self._ecu_last is not None and abs(km - self._ecu_last) < 1.0:
                return
            self._ecu_last = km
            self._ecu_new.append((float(self._wall()), km, False))
        self._dirty.set()

    def _store_ecu(self) -> None:
        with self._ecu_lock:
            new, self._ecu_new = self._ecu_new, []
            fuel, self._fuel_new = self._fuel_new, []
            climate, self._ac_new = self._ac_new, []
            under_way = self._open_stretch()
        if not new and not fuel and under_way == self._fuel_open:
            return
        with self._lock:
            if self._db is None or self._readonly:
                return
            try:
                row = self._db.execute("SELECT ts, km FROM ecu_odometer"
                                       " ORDER BY ts DESC LIMIT 1").fetchone()
                for ts, km, exact in new:
                    if row is None or (ts > row[0] and (exact or abs(km - row[1]) >= 1.0)):
                        self._db.execute("INSERT INTO ecu_odometer (ts, km) VALUES (?,?)", (ts, km))
                        row = (ts, km)
                self._db.executemany("INSERT OR IGNORE INTO ecu_fuel (ts, km, litres)"
                                     " VALUES (?,?,?)", fuel)
                self._db.executemany("INSERT OR IGNORE INTO ecu_climate"
                                     " (ts, km, litres, seconds, ac) VALUES (?,?,?,?,?)", climate)
                self._db.execute("DELETE FROM ecu_fuel_open")
                if under_way is not None:
                    self._db.execute("INSERT INTO ecu_fuel_open (ts, km, litres)"
                                     " VALUES (?,?,?)", under_way)
                self._db.commit()
                self._fuel_open = under_way
            except sqlite3.Error as e:
                self._db.rollback()
                log.warning("Dziennik tankowań: dane ze sterownika niezapisane: %s", e)

    def _next_ts(self, rows: list, odo: list, warnings: list) -> float:
        """Wall clock for a new entry, kept after every stored refuel AND
        reading (intervals, the odometer timeline and GPS distance depend on
        the order); a clock that went back (no time sync yet) gets the entry
        right after the newest one."""
        now = self._wall()
        ts = float(now)
        newest = max([r["ts"] for r in rows[-1:]] + [r["ts"] for r in odo[-1:]], default=None)
        if newest is not None and ts <= newest:
            if now < newest:
                warnings.append("clock_behind")
                log.warning("Zegar systemowy cofnięty względem ostatniego wpisu — "
                            "wpis dostaje czas tuż po poprzednim")
            ts = newest + 1.0
        return ts

    def list_refuels(self, limit: int = 50) -> list:
        """Newest first; ``limit`` clamped to 1..500."""
        try:
            limit = int(limit)
        except (TypeError, ValueError, OverflowError):
            limit = 50
        limit = min(max(limit, 1), MAX_LIST_LIMIT)
        with self._lock:
            if self._db is None:
                return []
            cur = self._db.execute(
                f"SELECT {_COLUMNS} FROM refuels ORDER BY ts DESC, id DESC LIMIT ?", (limit,))
            return [_row(r) for r in cur.fetchall()]

    def _position(self) -> tuple[Optional[float], Optional[float]]:
        """Fresh GPS position for the entry (where the car was filled), or None."""
        last = self.bus.get_last("gps.position") if self.bus is not None else None
        if not last or not isinstance(last[0], dict) or last[0].get("fix") is False:
            return None, None
        if not 0 <= self._wall() - last[1] <= GPS_FRESH_S:
            return None, None
        lat, lon = _finite(last[0].get("lat")), _finite(last[0].get("lon"))
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            return None, None
        return round(lat, 6), round(lon, 6)

    def add(self, data: Any) -> dict:
        """Validate and store one refuel. ``{"ok", "refuel"|"error", "warnings"}``."""
        with self._lock:
            if self._db is None:
                return {"ok": False, "error": "not_running"}
            if self._readonly:
                return {"ok": False, "error": "read_only"}
            rows = self._rows()
            odo = self._odo_rows()
            # The newest known odometer (refuel or "Licznik" reading).
            timeline = _odo_points(rows, odo)
            prev_odo = {"odometer_km": timeline[-1][1]} if timeline else None
            clean, error, warnings = validate_refuel(data, prev_odo, self.tank_l)
            if error:
                return {"ok": False, "error": error}
            ts = self._next_ts(rows, odo, warnings)
            lat, lon = self._position()
            try:
                cur = self._db.execute(
                    "INSERT INTO refuels (ts, litres, price_per_l, odometer_km, full, lat, lon, note)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (ts, clean["litres"], clean["price_per_l"], clean["odometer_km"],
                     1 if clean["full"] else 0, lat, lon, clean["note"]))
                self._db.commit()
            except sqlite3.Error as e:
                log.warning("Dziennik tankowań: zapis nieudany: %s", e)
                return {"ok": False, "error": "db_error"}
            refuel = {"id": cur.lastrowid, "ts": ts, **clean}
        log.info("Tankowanie: %.2f l%s%s", clean["litres"],
                 " do pełna" if clean["full"] else " (częściowe)",
                 f", {clean['price_per_l']:.2f} zł/l" if clean["price_per_l"] else "")
        self._mark_ecu(ts)
        stats = self.publish_stats()
        self._announce(refuel, stats)
        return {"ok": True, "refuel": refuel, "warnings": warnings}

    def delete(self, refuel_id: Any) -> dict:
        """Delete the NEWEST entry (the undo for a typo). Older ones stay:
        each change in the middle silently rewrites the intervals around it."""
        if isinstance(refuel_id, bool) or not isinstance(refuel_id, int):
            return {"ok": False, "error": "bad_request"}
        with self._lock:
            if self._db is None:
                return {"ok": False, "error": "not_running"}
            if self._readonly:
                return {"ok": False, "error": "read_only"}
            row = self._db.execute(
                "SELECT id FROM refuels ORDER BY ts DESC, id DESC LIMIT 1").fetchone()
            if row is None or row[0] != refuel_id:
                exists = self._db.execute("SELECT 1 FROM refuels WHERE id=?",
                                          (refuel_id,)).fetchone()
                return {"ok": False, "error": "not_last" if exists else "not_found"}
            try:
                self._db.execute("DELETE FROM refuels WHERE id=?", (refuel_id,))
                self._db.commit()
            except sqlite3.Error as e:
                log.warning("Dziennik tankowań: usuwanie nieudane: %s", e)
                return {"ok": False, "error": "db_error"}
        log.info("Tankowanie %d usunięte", refuel_id)
        self.publish_stats()
        return {"ok": True}

    # ── odometer readings ("Licznik") and manual consumption ─────────────

    def add_odometer(self, data: Any) -> dict:
        """Validate and store one stand-alone odometer reading.
        ``{"ok", "reading"|"error", "warnings"}``."""
        with self._lock:
            if self._db is None:
                return {"ok": False, "error": "not_running"}
            if self._readonly:
                return {"ok": False, "error": "read_only"}
            rows = self._rows()
            odo = self._odo_rows()
            timeline = _odo_points(rows, odo)
            previous = {"ts": timeline[-1][0], "km": timeline[-1][1]} if timeline else None
            full_km = None
            added_l = 0.0
            fulls = [i for i, r in enumerate(rows) if r["full"]]
            if fulls:
                full_km, _ = _odo_at(rows[fulls[-1]], _odo_points([], odo))
                # Partial top-ups since the full fill extend the plausible km.
                added_l = sum(r["litres"] for r in rows[fulls[-1] + 1:])
            clean, error, warnings = validate_odometer(data, previous, self._wall(),
                                                       full_km, self.tank_l, added_l)
            if error:
                return {"ok": False, "error": error}
            ts = self._next_ts(rows, odo, warnings)
            try:
                cur = self._db.execute(
                    "INSERT INTO odometer_readings (ts, odometer_km, source) VALUES (?,?,?)",
                    (ts, clean["odometer_km"], "manual"))
                self._db.commit()
            except sqlite3.Error as e:
                log.warning("Dziennik tankowań: zapis licznika nieudany: %s", e)
                return {"ok": False, "error": "db_error"}
            reading = {"id": cur.lastrowid, "ts": ts, "odometer_km": clean["odometer_km"],
                       "source": "manual"}
        log.info("Stan licznika zapisany%s", " (z ostrzeżeniem)" if warnings else "")
        self._mark_ecu(ts)
        self.publish_stats()
        return {"ok": True, "reading": reading, "warnings": warnings}

    def delete_odometer(self, reading_id: Any) -> dict:
        """Delete the NEWEST odometer reading only (undo a typo), like delete()."""
        if isinstance(reading_id, bool) or not isinstance(reading_id, int):
            return {"ok": False, "error": "bad_request"}
        with self._lock:
            if self._db is None:
                return {"ok": False, "error": "not_running"}
            if self._readonly:
                return {"ok": False, "error": "read_only"}
            row = self._db.execute(
                "SELECT id FROM odometer_readings ORDER BY ts DESC, id DESC LIMIT 1").fetchone()
            if row is None or row[0] != reading_id:
                exists = self._db.execute("SELECT 1 FROM odometer_readings WHERE id=?",
                                          (reading_id,)).fetchone()
                return {"ok": False, "error": "not_last" if exists else "not_found"}
            try:
                self._db.execute("DELETE FROM odometer_readings WHERE id=?", (reading_id,))
                self._db.commit()
            except sqlite3.Error as e:
                log.warning("Dziennik tankowań: usuwanie licznika nieudane: %s", e)
                return {"ok": False, "error": "db_error"}
        log.info("Odczyt licznika %d usunięty", reading_id)
        self.publish_stats()
        return {"ok": True}

    def list_odometer(self, limit: int = 50) -> list:
        """Odometer readings, newest first; ``limit`` clamped to 1..500."""
        try:
            limit = int(limit)
        except (TypeError, ValueError, OverflowError):
            limit = 50
        limit = min(max(limit, 1), MAX_LIST_LIMIT)
        with self._lock:
            return list(reversed(self._odo_rows()))[:limit]

    def set_manual_l100(self, value: Any) -> dict:
        """Apply a new manual consumption live (None/"" clears it). The
        caller persists it (config ``fuel_log.manual_l100``)."""
        v, error = parse_manual_l100(value)
        if error:
            return {"ok": False, "error": error}
        self.manual_l100 = v
        log.info("Spalanie ręczne: %s", f"{v:g} l/100 km" if v is not None else "wyłączone")
        self.publish_stats()
        return {"ok": True, "manual_l100": v}

    # ── statistics ───────────────────────────────────────────────────────

    def _gps_distance(self) -> Optional[Callable]:
        tracker = None
        last = self.bus.get_last("tracking._internals") if self.bus is not None else None
        if last and isinstance(last[0], dict):
            tracker = last[0].get("tracker")
        fn = getattr(tracker, "distance_between", None)
        if fn is None:
            if not self._warned_no_tracker:
                self._warned_no_tracker = True
                log.warning("Dziennik tankowań: rejestrator tras (modules.tracking) nie "
                            "działa — spalanie tylko z przedziałów ze stanem licznika")
            return None

        def safe(a, b):
            try:
                return fn(a, b)
            except Exception as e:      # a broken trips DB must not stop the stats
                log.debug("distance_between failed: %s", e)
                return None
        return safe

    def stats(self) -> dict:
        with self._lock:
            rows = self._rows()
            odo = self._odo_rows()
            ecu = self._ecu_rows()
            ecu_fuel = self._ecu_fuel_rows()
            climate = self._climate_rows()
        # Outside our lock: the tracker takes its own.
        result = compute_stats(rows, self._gps_distance(), self.tank_l, self.min_interval_km,
                               self.reserve_l, odo_readings=odo,
                               manual_l100=self.manual_l100, now=self._wall(),
                               ecu_points=ecu, ecu_fuel=ecu_fuel, climate=climate)
        result["updated_at"] = self._wall()
        result["read_only"] = self._readonly
        return result

    def publish_stats(self) -> Optional[dict]:
        try:
            result = self.stats()
        except Exception:
            log.exception("Dziennik tankowań: liczenie statystyk nieudane")
            return None
        if self.bus is not None:
            # Without the per-interval map: it grows with every refuel and
            # nobody on the bus needs it (``recent`` carries the last five).
            self.bus.publish(STATS_TOPIC, {k: v for k, v in result.items() if k != "intervals"})
            self._check_reserve(result)
        return result

    def _check_reserve(self, stats: dict) -> None:
        """Toast + spoken warning ONCE when the estimate enters the reserve
        (fuel_sender.reserve_litres, Alfa 156: ~8 l); re-armed when it leaves
        it (a refuel). After a BCM restart already in the reserve it is said
        once more — a useful reminder, not a repeat every minute."""
        in_reserve = stats.get("in_reserve") is True
        if not in_reserve:
            self._reserve_warned = False
            return
        if self._reserve_warned:
            return
        self._reserve_warned = True
        left = stats.get("fuel_left_est_l")
        litres = (f" Szacunkowo zostało około {_litres_pl(left)}."
                  if isinstance(left, (int, float)) and not isinstance(left, bool) else "")
        publish_notification(self.bus, "Rezerwa paliwa", ("Czas zatankować." + litres).strip(),
                             severity="warning", icon="local_gas_station", key="fuel_reserve")
        announce_api.request_announcement(self.bus, "system",
                                          "Uwaga, rezerwa paliwa." + litres,
                                          priority="high", key="fuel_reserve")
        log.info("Rezerwa paliwa (szac. %s l)", left)

    def _announce(self, refuel: dict, stats: Optional[dict]) -> None:
        if not refuel.get("full") or not stats:
            return
        info = (stats.get("intervals") or {}).get(refuel["id"])
        if info and info.get("usable"):
            desc = f"{info['l100']:.1f} l/100 km na {info['km']:.0f} km".replace(".", ",")
            publish_notification(self.bus, "Spalanie od poprzedniego tankowania", desc,
                                 severity="info", icon="local_gas_station", key="fuel_log")
        elif stats.get("status") in _STATUS_TEXT_PL:
            # With 2+ full fills the manual status' "after 2 fills" text is
            # wrong: the hint says why nothing is measured.
            key = stats["status"]
            if key in ("manual", "ecu") and stats.get("status_hint") in _STATUS_TEXT_PL:
                key = stats["status_hint"]
            publish_notification(self.bus, "Zapisano tankowanie do pełna",
                                 _STATUS_TEXT_PL[key],
                                 severity="info", icon="local_gas_station", key="fuel_log")

    # ── lifecycle ────────────────────────────────────────────────────────

    def _on_trip_ended(self, topic, value, ts=None) -> None:
        # Only a flag: on a synchronous bus this runs on the tracker's thread,
        # and publish_stats() would call back into the tracker (its lock).
        self._dirty.set()

    def _tick_loop(self) -> None:
        while not self._stop_evt.is_set():
            self._dirty.wait(TICK_S)
            self._dirty.clear()
            if self._stop_evt.is_set():
                return
            self._store_ecu()
            self.publish_stats()

    def start(self) -> None:
        self.bus.subscribe("tracking.trip_ended", self._on_trip_ended)
        self.bus.subscribe(ECU_FUEL_TOPIC, self._on_ecu_fuel)
        self.bus.subscribe(ECU_TOPIC, self._on_ecu_odometer)
        self.bus.subscribe("vehicle.ac", self._on_ac)
        self.bus.subscribe("obd.coolant_temp", self._on_coolant)
        self.publish_stats()
        if self._thread is None or not self._thread.is_alive():
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._tick_loop, daemon=True,
                                            name="fuel-log-tick")
            self._thread.start()
        log.info("Dziennik tankowań uruchomiony (%s, bak %g l)", self.db_path, self.tank_l)

    def stop(self) -> None:
        self._stop_evt.set()
        self._dirty.set()          # wake the tick thread so it exits now
        try:
            self.bus.unsubscribe("tracking.trip_ended", self._on_trip_ended)
            self.bus.unsubscribe(ECU_FUEL_TOPIC, self._on_ecu_fuel)
            self.bus.unsubscribe(ECU_TOPIC, self._on_ecu_odometer)
            self.bus.unsubscribe("vehicle.ac", self._on_ac)
            self.bus.unsubscribe("obd.coolant_temp", self._on_coolant)
        except Exception:
            pass
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None


def get_fuel_log(event_bus) -> Optional[FuelLog]:
    """The running FuelLog (``fuel_log._internals``), or None."""
    last = event_bus.get_last(INTERNALS_TOPIC) if event_bus is not None else None
    if last and isinstance(last[0], dict):
        obj = last[0].get("fuel_log")
        if isinstance(obj, FuelLog):
            return obj
    return None


def start_fuel_log(config=None, event_bus=None, hal=None, **kwargs):
    fuel_log = FuelLog(event_bus, config=config)
    fuel_log.start()
    event_bus.publish(INTERNALS_TOPIC, {"fuel_log": fuel_log})
    return fuel_log
