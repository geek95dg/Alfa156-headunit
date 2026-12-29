"""Dane auta i jazdy dla ekraniku 2" w zegarach (``arduino/esp32_cluster``).

Muzykę i tempomat niesie ``esp32_link.py`` z subskrypcji; tutaj jest cała
reszta: spalanie, temperatury, bieg, kompas, nawigacja, ostrzeżenia,
połączenie. To jedna czysta funkcja — z ostatnich wartości na magistrali
(``EventBus.get_last``) robi gotowe pola protokołu, a most wysyła te, które
się zmieniły. Odczyt przy każdym obrocie pętli zamiast subskrypcji, bo
większość pól ma termin ważności: gdy kabel K-Line zamilknie, wartość ma
zniknąć z ekraniku, a nie zostać na nim na zawsze.

Pusta wartość = „nie wiem”, ekranik pokazuje kreskę. Liczby idą z kropką
dziesiętną, polski przecinek dokłada firmware. Pola::

    CLOCK:HH:MM         THEME:0|1|2      heritage | modern | autodelta
    INST:<l/100>        FLOW:<l/h>       chwilowe; FLOW na postoju
    AVG:<l/100>         ta trasa         AVG100: / AVGREF: ostatnie 100 km / od tankowania
    RANGE:<km>          EXT:<°C>         COOL:<°C>        BATT:<V>
    STYLE:0..4          0 = nie wiem, 1 eco, 2 normalny, 3 dynamiczny, 4 sport
    BOOST:<bar>         BOOSTW:<bar>     zmierzone / żądane przez sterownik
    SPEED:<km/h>        RPM:<obr./min>   GEAR:<1..>       HINT:<1..> podpowiadany bieg
    OVER:<km/h>         przekroczony próg kierowcy        HEAD:<0..359> kurs
    RUN:0|1             trwa pomiar 0-100                 ACC:<s> ostatni wynik
    NAV:<strzałka>      pusto = bez prowadzenia; nazwy jak w screens/a1_nav.js
    NAVTXT:<manewr>     NAVM:<metry>     NAVS:<sekundy>   STREET:<ulica>
    CALL:<stan>|<kto>|<numer>            stan 1 przychodzące, 2 dzwonię, 3 rozmowa
    ALERT:<nr>|<1|2>|<ikona>|<tytuł>|<opis>   2 = poważne (karta), 1 = baner
"""

from __future__ import annotations

import math
import re
import time
import zlib
from typing import Any, Callable, Optional

from src.core.notifications import TOPIC as TOPIC_NOTICES
from src.core.notifications import active_notifications

#: Kolejność wysyłania. NAV po swoich szczegółach, żeby strzałka nie stanęła
#: na chwilę obok ulicy z poprzedniego manewru.
TELEMETRY_KEYS = (
    "CLOCK", "THEME", "SPEED", "RPM", "GEAR", "HINT", "OVER", "INST", "FLOW", "STYLE",
    "COOL", "RANGE", "EXT", "AVG", "AVG100", "AVGREF", "BATT", "BOOST", "BOOSTW",
    "HEAD", "RUN", "ACC", "NAVTXT", "NAVM", "NAVS", "STREET", "NAV", "CALL", "ALERT")

_THEMES = {"heritage": "0", "cannocchiale": "0", "modern": "1", "studio": "1",
           "autodelta": "2", "corsa": "2"}

#: pole -> (tematy wg pierwszeństwa, ważność s, zakres, miejsc po przecinku)
_NUMBERS: dict[str, tuple[tuple[str, ...], float, float, float, int]] = {
    "SPEED": (("obd.speed", "gps.speed"), 5, 0, 330, 0),
    "INST": (("trip.instant_consumption",), 5, 0, 99.9, 1),
    "FLOW": (("trip.fuel_rate",), 5, 0, 60, 1),
    "AVG": (("trip.avg_consumption",), 600, 0.1, 99.9, 1),
    "RANGE": (("trip.estimated_range",), 600, 0, 3000, 0),
    "COOL": (("obd.coolant_temp", "vehicle.coolant_temp"), 60, -40, 150, 0),
    "BATT": (("battery.voltage", "arduino.battery_voltage", "obd.battery_voltage"), 60, 5, 20, 1),
    "BOOST": (("obd.boost",), 5, -1, 4, 1),
    "BOOSTW": (("obd.boost_wanted",), 5, -1, 4, 1),
}

#: Progi stylu jazdy [l/100 km], te same co na ekranie A3 (screens/trip.js).
_STYLE_LIMITS = (5.0, 7.0, 10.0)

#: Ikona dymka -> rysunek na ekraniku. To zarazem lista tego, co na ekranik
#: trafia: reszta dymków (mikrofon, Bluetooth, zapis tankowania) dotyczy
#: samego radia i kierowcy w zegarach tylko by przeszkadzała.
_ALERT_ICONS = {
    "ac_unit": "snow", "severe_cold": "snow", "weather_snowy": "snow",
    "rainy": "rain", "foggy": "rain", "air": "rain", "thunderstorm": "rain", "flood": "rain",
    "traffic": "road", "car_crash": "road", "construction": "road", "block": "road",
    "build": "wrench", "oil_barrel": "wrench", "tire_repair": "wrench", "coffee": "break",
    "local_gas_station": "fuel", "device_thermostat": "temp", "thermostat": "temp",
    "battery_alert": "engine", "speed": "engine", "error": "engine", "warning": "warn",
}

_CALL_STATES = {"incoming": "1", "ringing": "2", "active": "3"}
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f|]")

#: manewr -> strona -> (strzałka, napis); jak SIDED / PLAIN w a1_nav.js
_SIDED = {
    "slight_turn": {"right": ("slight_right", "Lekko w prawo"),
                    "left": ("slight_left", "Lekko w lewo"), "": ("neutral", "Skręt")},
    "turn": {"right": ("right", "W prawo"), "left": ("left", "W lewo"), "": ("neutral", "Skręt")},
    "sharp_turn": {"right": ("sharp_right", "Ostro w prawo"),
                   "left": ("sharp_left", "Ostro w lewo"), "": ("neutral", "Skręt")},
    "u_turn": {"right": ("uturn_right", "Zawróć"), "": ("uturn", "Zawróć")},
    "fork": {"right": ("fork_right", "Trzymaj się prawej"),
             "left": ("fork_left", "Trzymaj się lewej"), "": ("neutral", "Rozwidlenie")},
    "on_ramp": {"right": ("ramp_right", "Wjazd"), "left": ("ramp_left", "Wjazd"),
                "": ("neutral", "Wjazd")},
    "off_ramp": {"right": ("ramp_right", "Zjazd"), "left": ("ramp_left", "Zjazd"),
                 "": ("neutral", "Zjazd")},
    "destination": {"right": ("destination", "Cel po prawej"),
                    "left": ("destination", "Cel po lewej"), "": ("destination", "Cel")},
    "depart": {"": ("straight", "Ruszaj")},
    "name_change": {"": ("straight", "Jedź prosto")},
    "straight": {"": ("straight", "Jedź prosto")},
    "merge": {"": ("merge", "Włącz się do ruchu")},
    "ferry": {"": ("ferry", "Prom")},
}


def clip(value: Any, max_bytes: int) -> str:
    """Tekst na jedno pole: bez znaków sterujących i bez ``|`` (to separator),
    ucięty na granicy znaku UTF-8."""
    if not isinstance(value, str):
        return ""
    text = " ".join(_CONTROL_RE.sub(" ", value).split())
    return text.encode("utf-8", errors="ignore")[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def _number(value: Any, low: float, high: float) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or not low <= value <= high:
        return None
    return float(value)


def _text(value: Optional[float], digits: int) -> str:
    """Liczba jako napis; ``+ 0.0`` zamienia "-0.0" na "0.0"."""
    if value is None:
        return ""
    rounded = round(value, digits) + 0.0
    return f"{rounded:.{digits}f}"


def nav_fields(step: Any) -> dict[str, str]:
    """``nav.step`` (src/multimedia/aa_nav.py) -> pola NAV*."""
    out = dict.fromkeys(("NAV", "NAVTXT", "NAVM", "NAVS", "STREET"), "")
    if not isinstance(step, dict):
        return out
    maneuver = step.get("maneuver")
    if maneuver == "roundabout":
        number = _number(step.get("exit"), 1, 20)
        exit_no = int(number) if number is not None else 0
        arrow = f"rb_{exit_no}"
        label = f"Rondo, {exit_no}. zjazd" if exit_no else "Rondo"
    else:
        sides = _SIDED.get(maneuver, {}) if isinstance(maneuver, str) else {}
        side = step.get("side") if step.get("side") in ("left", "right") else ""
        arrow, label = sides.get(side) or sides.get("") or ("neutral", "Następny manewr")
    if step.get("rerouting") is True:
        label = "Przeliczam trasę…"
    out.update(NAV=arrow, NAVTXT=label, STREET=clip(step.get("street"), 95),
               NAVM=_text(_number(step.get("m"), 0, 2_000_000), 0),
               NAVS=_text(_number(step.get("s"), 0, 604_800), 0))
    return out


def alert_field(notices: Any, now: float) -> str:
    """Najnowsze ważne ostrzeżenie. Poważne wygrywa z nowszym zwykłym.

    ``speed_over`` pomijamy: ekranik ma na to własne pole ``OVER``."""
    best = None
    for entry in active_notifications(notices, now):
        icon = _ALERT_ICONS.get(str(entry.get("icon")))
        severity = {"warning": 1, "danger": 2}.get(str(entry.get("severity")))
        if icon is None or severity is None or entry.get("key") == "speed_over":
            continue
        key = str(entry.get("key"))
        if key.startswith("engine_") and icon in ("snow", "rain", "road"):
            icon = "engine"             # termostat, dolot, kod błędu; nie pogoda ani droga
        if key.startswith(("engine_dtc:", "service_")):
            severity = 2                # zdarza się rzadko i nie wymaga pośpiechu: karta
        if best is None or severity >= best[0]:
            best = (severity, icon, entry)
    if best is None:
        return ""
    severity, icon, entry = best
    # Krótki numer zamiast pełnego id: ekranik pamięta po nim, co już zamknięto.
    number = zlib.crc32(str(entry.get("id")).encode("utf-8", errors="ignore")) % 1_000_000
    return (f"{number}|{severity}|{icon}|{clip(entry.get('title'), 63)}"
            f"|{clip(entry.get('desc'), 143)}")


def telemetry_fields(get_last: Callable[[str], Any], config: Any = None,
                     now: Optional[float] = None) -> dict[str, str]:
    """Wszystkie pola z :data:`TELEMETRY_KEYS`; nigdy nie rzuca wyjątku na
    dziwnych wartościach z magistrali."""
    now = time.time() if now is None else now

    def value(topic: str, max_age: Optional[float] = None) -> Any:
        last = get_last(topic)
        if not isinstance(last, tuple) or len(last) != 2:
            return None
        if max_age is not None and not -1 <= now - last[1] <= max_age:
            return None
        return last[0]

    out = {}
    for key, (topics, max_age, low, high, digits) in _NUMBERS.items():
        found = (_number(value(topic, max_age), low, high) for topic in topics)
        out[key] = _text(next((v for v in found if v is not None), None), digits)

    # Obroty co 50: ostatnie cyfry i tak skaczą, a każda zmiana to linia w kablu.
    rpm = _number(value("obd.rpm", 5), 0, 9000)
    out["RPM"] = _text(None if rpm is None else round(rpm / 50.0) * 50.0, 0)

    stats = value("fuel.stats")
    for key, name in (("AVG100", "ecu_recent"), ("AVGREF", "ecu_since_refuel")):
        part = stats.get(name) if isinstance(stats, dict) else None
        out[key] = _text(_number(part.get("l100"), 0.1, 99.9) if isinstance(part, dict) else None, 1)

    style = _number(value("trip.style_l100", 10), 0, 99.9)
    out["STYLE"] = "0" if style is None else str(1 + sum(style >= s for s in _STYLE_LIMITS))

    # Czujnik, a bez niego pogoda (tylko prawdziwa, nie dane pokazowe).
    outside = _number(value("env.temperature", 300), -60, 70)
    status, weather = value("weather.status"), value("weather.current")
    if outside is None and isinstance(status, dict) and isinstance(weather, dict) \
            and status.get("source") in ("live", "cache"):
        outside = _number(weather.get("temp"), -60, 70)
    out["EXT"] = _text(outside, 0)

    # driver_hints publikuje przy zmianie i samo wycofuje, więc bez terminu.
    for key, topic, high in (("GEAR", "drive.gear", 8), ("HINT", "drive.gear_hint", 8),
                             ("OVER", "drive.speed_over", 250), ("HEAD", "drive.heading", 359)):
        out[key] = _text(_number(value(topic), 0 if key == "HEAD" else 1, high), 0)

    out["RUN"] = "1" if value("performance.timer_running") is True else "0"
    out["ACC"] = _text(_number(value("performance.timer_result"), 1, 120), 1)

    out.update(nav_fields(value("nav.step")))

    call = _CALL_STATES.get(str(value("bt.call_state")), "0")
    info = value("bt.call_info")
    info = info if isinstance(info, dict) else {}
    out["CALL"] = "0||" if call == "0" else \
        f"{call}|{clip(info.get('name'), 47)}|{clip(info.get('number'), 23)}"

    out["ALERT"] = alert_field(value(TOPIC_NOTICES), now)

    theme = config.get("display.dashboard.theme", "heritage") if config is not None else "heritage"
    out["THEME"] = _THEMES.get(theme, "0") if isinstance(theme, str) else "0"
    out["CLOCK"] = time.strftime("%H:%M", time.localtime(now))
    return out
