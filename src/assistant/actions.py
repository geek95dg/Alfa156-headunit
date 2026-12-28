"""What the voice assistant can do in the car: one method per tool.

The same tools serve the offline phrases (phrases.py) and Gemini (gemini.py,
whose arguments are untrusted): every argument is checked here against a
fixed list, and a tool can only do what a button on the screen does. Each
returns one Polish sentence, written to be read aloud — it is spoken after an
offline command and handed to Gemini as the tool's result.

Left out on purpose, so neither a misheard word nor a clever sentence can
reach them: central lock and boot, alarm, 112 and crash SMS, clearing
trouble codes, switching the computer off.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any, Callable, Optional
from urllib.parse import urlencode

from src.core.logger import get_logger
from src.core.notifications import clean_text
from src.dashboard.trip_computer import TOPIC_CLEAR, TOPIC_SET_DESTINATION
from src.multimedia import now_playing
from src.network import net_services as _net
from src.trip import fuel_log as _fuel_log
from src.trip.route_planner import RoutePlanner
from src.trip.trip_history import TripHistory
from src.vehicle import seat_climate as _seats
from src.weather.weather import valid_coords

log = get_logger("assistant.actions")

#: Screen to show, read by web_viewer (one broadcast frame, like input.home).
TOPIC_SHOW_SCREEN = "ui.show_screen"
SCREENS = {
    "home": ("a1", "ekran główny"), "android_auto": ("a2", "Android Auto"),
    "trip": ("a3", "trasę"), "weather": ("a4", "pogodę"), "service": ("a5", "serwis"),
    "recordings": ("a6", "nagrania"), "performance": ("a7", "osiągi"), "phone": ("a8", "telefon"),
    "settings": ("settings", "ustawienia"),
}
ORS_SEARCH = "https://api.heigit.org/pelias/v1/search"
FRESH_S = 60.0                  # engine readings older than this are not "now"
PLAN_WAIT_S = 15.0
LEVEL_NAMES = {1: "jeden", 2: "dwa", 3: "trzy"}
SEAT_NAMES = {"driver": "fotela kierowcy", "passenger": "fotela pasażera", "both": "obu foteli"}
SEAT_FUNCTIONS = ("heat", "vent", "vent_back", "vent_cushion", "all")
MUSIC_ACTIONS = ("quieter", "louder", "mute", "unmute", "next", "previous", "pause", "play")
CAR_TOPICS = ("engine_temp", "consumption", "range", "voltage", "faults", "service", "time",
              "odometer", "refuel", "trip", "boost", "seats")
CAR = "To Alfa Romeo 156 z silnikiem diesla 1.9 JTD."
DRIVE_TOPICS = ("fuel", "distance", "last")
#: "Do Chorzowa": a journey that ended this close to the centre of the town.
TOWN_KM = 7.0
MONTHS = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
          "września", "października", "listopada", "grudnia")
DAYS = ("now", "today", "tomorrow")


def plural(n: float, one: str, few: str, many: str) -> str:
    """Polish noun form for a whole number: 1 stopień, 2 stopnie, 5 stopni."""
    n = abs(int(n))
    if n == 1:
        return one
    return few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def degrees(value: float) -> str:
    n = round(value)
    return f"{'minus ' if n < 0 else ''}{abs(n)} {plural(n, 'stopień', 'stopnie', 'stopni')}"


def number(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def duration(minutes: float) -> str:
    minutes = max(1, round(minutes))
    hours, rest = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} {plural(hours, 'godzina', 'godziny', 'godzin')}")
    if rest:
        parts.append(f"{rest} {plural(rest, 'minuta', 'minuty', 'minut')}")
    return " ".join(parts)


def litres(value: float) -> str:
    """Below ten with a tenth: 1,6 litra; from ten whole: 12 litrów."""
    if value < 9.95 and round(value, 1) != round(value):
        return f"{number(value)} litra"
    n = round(value)
    return f"{n} {plural(n, 'litr', 'litry', 'litrów')}"


def kilometres(value: float) -> str:
    n = round(value)
    return f"{n} {plural(n, 'kilometr', 'kilometry', 'kilometrów')}"


def day_name(ts: float, now: float) -> str:
    """"dzisiaj", "wczoraj", "12 grudnia"."""
    t, n = time.localtime(ts), time.localtime(now)
    midnight = time.mktime((n.tm_year, n.tm_mon, n.tm_mday, 0, 0, 0, 0, 0, -1))
    if ts >= midnight:
        return "dzisiaj"
    if ts >= midnight - 86400:
        return "wczoraj"
    return f"{t.tm_mday} {MONTHS[t.tm_mon - 1]}"


def sky(weather_id: Any) -> str:
    """OpenWeatherMap condition id → Polish ('' = unknown)."""
    if isinstance(weather_id, bool) or not isinstance(weather_id, int):
        return ""
    for low, high, text in ((200, 299, "burza"), (300, 399, "mżawka"), (500, 500, "lekki deszcz"),
                            (501, 501, "deszcz"), (502, 510, "mocny deszcz"),
                            (511, 511, "marznący deszcz"), (520, 599, "przelotny deszcz"),
                            (600, 600, "lekki śnieg"), (601, 610, "śnieg"),
                            (611, 616, "deszcz ze śniegiem"), (620, 699, "przelotny śnieg"),
                            (700, 799, "mgła"), (800, 800, "bezchmurnie"),
                            (801, 802, "częściowe zachmurzenie"), (803, 804, "pochmurno")):
        if low <= weather_id <= high:
            return text
    return ""


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def remaining_share(geometry: Any, position: tuple[float, float]) -> Optional[float]:
    """Part of the planned route (0..1) still ahead of ``position``: from the
    nearest route point to the end. None without a usable line or when the car
    is more than 5 km away from it."""
    points = [p for p in geometry if isinstance(p, (list, tuple)) and len(p) == 2] \
        if isinstance(geometry, (list, tuple)) else []
    if len(points) < 2:
        return None

    def km(a: Any, b: Any) -> float:
        x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
        return 6371.0 * math.hypot(x, math.radians(b[0] - a[0]))

    near = min(range(len(points)), key=lambda i: km(points[i], position))
    if km(points[near], position) > 5.0:
        return None
    legs = [km(a, b) for a, b in zip(points, points[1:])]
    total = sum(legs)
    return sum(legs[near:]) / total if total > 0 else None


class Actions:
    """``http`` / ``sleep`` / ``wall`` are the test seams."""

    def __init__(self, config: Any, event_bus: Any, *, http: _net.HttpFn = _net.default_http,
                 sleep: Callable[[float], None] = time.sleep, planner: Any = None,
                 wall: Callable[[], float] = time.time) -> None:
        self._config = config
        self._bus = event_bus
        self._http = http
        self._sleep = sleep
        self._wall = wall
        self._planner = planner
        self._history = TripHistory(self._tracker, self._fuel_rows, clock=wall)
        self._tools: dict[str, Callable[..., str]] = {
            "seats": self.seats, "music": self.music, "show_screen": self.show_screen,
            "weather": self.weather, "car_info": self.car_info, "plan_route": self.plan_route,
            "drive_info": self.drive_info, "route_status": self.route_status, "cancel_route": self.cancel_route,
        }

    def run(self, tool: Any, args: Any) -> str:
        """Run one tool; never raises. '' = done, nothing to say."""
        func = self._tools.get(tool) if isinstance(tool, str) else None
        if func is None or not isinstance(args, dict):
            return "Tego nie potrafię."
        try:
            return func(args)
        except Exception:
            log.exception("Voice command %s failed", tool)
            return "Coś poszło nie tak."

    def _last(self, topic: str, max_age_s: Optional[float] = None) -> Any:
        last = self._bus.get_last(topic)
        if last is None or (max_age_s is not None and self._wall() - last[1] > max_age_s):
            return None
        return last[0]

    def _cfg_int(self, key: str, default: int, low: int, high: int) -> int:
        value = self._config.get(f"voice_assistant.{key}", default)
        ok = isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
        return value if ok else default

    # ── seats ─────────────────────────────────────────────────────────────

    def _seat_sides(self) -> tuple[str, str]:
        """(driver's, passenger's) seat for seat_climate.py."""
        right = self._config.get("voice_assistant.driver_seat", "left") == "right"
        return ("right", "left") if right else ("left", "right")

    def seats(self, args: dict) -> str:
        who, function, level = args.get("seat"), args.get("function"), args.get("level")
        if who not in SEAT_NAMES or function not in SEAT_FUNCTIONS:
            return "Nie wiem, który fotel i co włączyć."
        step = args.get("step")
        step = 0 if level is not None or function == "all" or step not in (1, -1) else int(step)
        if level is None:
            level = 0 if function == "all" else self._cfg_int(
                "heat_level" if function == "heat" else "vent_level", 2, 1, 3)
        if isinstance(level, float) and level.is_integer():
            level = int(level)              # JSON numbers from Gemini
        if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 3 \
                or (function == "all" and level):
            return "Poziom może być od jednego do trzech."
        module = _seats.get_seat_climate()
        if module is None:
            return "Moduł foteli jest wyłączony."
        driver, passenger = self._seat_sides()
        targets = {"driver": [driver], "passenger": [passenger],
                   "both": [driver, passenger]}[who]
        kinds = {"heat": ("heat",), "vent": _seats.ZONES, "vent_back": ("back",),
                 "vent_cushion": ("cushion",), "all": _seats.KINDS}[function]
        before = module.state()
        test = " To tylko symulacja." if before["status"] == "simulation" else ""
        what = {"heat": "Grzanie", "vent": "Chłodzenie", "vent_back": "Chłodzenie oparcia",
                "vent_cushion": "Chłodzenie siedziska", "all": ""}[function]
        if step:                            # "zwiększ grzanie": from what it is now
            now = [before[seat][kind] for seat in targets for kind in kinds]
            level = max(now) + step
            if not 0 <= level <= 3:
                return f"{what} {SEAT_NAMES[who]}: " \
                       f"{'to już najwyższy poziom' if step > 0 else 'już wyłączone'}."
        for seat in targets:
            result = module.set_levels(seat, dict.fromkeys(kinds, level))
            if not result["ok"]:
                return "Sterownik foteli nie odpowiada." if result["error"] == "offline" \
                    else "Nie udało się ustawić fotela."
        if function == "all":
            return f"Wyłączam grzanie i chłodzenie {SEAT_NAMES[who]}.{test}"
        state = f"poziom {LEVEL_NAMES[level]}" if level else "wyłączone"
        return f"{what} {SEAT_NAMES[who]}, {state}.{test}"

    # ── music and screens ─────────────────────────────────────────────────

    def music(self, args: dict) -> str:
        """Silent on success: the change is heard."""
        action = args.get("action")
        if action not in MUSIC_ACTIONS:
            return "Tego z muzyką nie potrafię."
        step = self._cfg_int("volume_step", 10, 1, 30)
        if action in ("quieter", "louder"):
            self._bus.publish("input.volume_down" if action == "quieter" else "input.volume_up", step)
        elif action in ("mute", "unmute"):
            # input.mute is a toggle: press it only when it changes something.
            if (self._last("audio.mute_changed") is True) != (action == "mute"):
                self._bus.publish("input.mute", True)
        elif action in ("pause", "play"):
            if now_playing.snapshot(self._bus.get_last)["playing"] != (action == "play"):
                self._bus.publish("bt.cmd.media", action)
        else:
            self._bus.publish("bt.cmd.media", action)
        return ""

    def show_screen(self, args: dict) -> str:
        screen = args.get("screen")
        if screen not in SCREENS:
            return "Nie mam takiego ekranu."
        self._bus.publish(TOPIC_SHOW_SCREEN, SCREENS[screen][0])
        return ""

    # ── weather ───────────────────────────────────────────────────────────

    def weather(self, args: dict) -> str:
        day = args.get("day") or "now"
        if day not in DAYS:
            return "Prognozę znam tylko na dziś i jutro."
        internals = self._last("weather._internals")
        manager = internals.get("manager") if isinstance(internals, dict) else None
        status = self._last("weather.status")
        if manager is None or not isinstance(status, dict):
            return "Moduł pogody jest wyłączony."
        place = clean_text(args.get("place") or "", 100)
        if place:
            found = self.geocode(place)
            if isinstance(found, str):
                return found
            lat, lon, name = found
        else:
            if status.get("source") == "demo":
                return "Nie mam jeszcze danych o pogodzie."
            lat, lon = self._last("weather.lat"), self._last("weather.lon")
            name = clean_text(self._last("weather.city") or "", 60).split(",")[0]
            if day == "now":
                now = self._last("weather.current")
                temp = _finite(now.get("temp")) if isinstance(now, dict) else None
                if temp is not None:
                    parts = [f"{name}: {degrees(temp)}" if name else degrees(temp),
                             sky(now.get("weather_id"))]
                    wind = _finite(now.get("wind_speed"))
                    if wind is not None and wind >= 30:
                        parts.append(f"wiatr {round(wind)} kilometrów na godzinę")
                    return ", ".join(p for p in parts if p) + "."
        slots = self._slots(manager, lat, lon, day)
        if not slots:
            return "Nie mam teraz prognozy."
        temps = [t for t in (_finite(s.get("temp")) for s in slots) if t is not None]
        when = {"now": "", "today": "dziś ", "tomorrow": "jutro "}[day]
        wet = [s for s in slots if (_finite(s.get("rain_mm")) or 0) + (_finite(s.get("snow_mm")) or 0)
               >= 0.2 or (_finite(s.get("pop")) or 0) >= 0.5]
        if wet:
            snow = any((_finite(s.get("snow_mm")) or 0) > 0 for s in wet)
            hour = time.localtime(wet[0].get("slot_ts", self._wall())).tm_hour
            rain = f"{'śnieg' if snow else 'deszcz'} od około godziny {hour}"
        else:
            rain = "bez opadów"
        if args.get("topic") == "rain":
            return f"Tak, {when}{rain}." if wet else f"Nie, {when}{rain}."
        low, high = min(temps), max(temps)
        span = degrees(high) if round(low) == round(high) else \
            f"od {'minus ' if round(low) < 0 else ''}{abs(round(low))} do {degrees(high)}"
        main = sky(slots[len(slots) // 2].get("weather_id")) if not wet else ""
        text = ", ".join(p for p in (f"{when}{span}", main, rain) if p)
        return f"{name}: {text}." if name else text[:1].upper() + text[1:] + "."

    def _slots(self, manager: Any, lat: Any, lon: Any, day: str) -> list:
        """Forecast every 3 hours: the rest of today, or tomorrow 6–21."""
        now = self._wall()
        t = time.localtime(now)

        def at(days: int, hour: int) -> float:
            return time.mktime((t.tm_year, t.tm_mon, t.tm_mday + days, hour, 0, 0, 0, 0, -1))

        if day == "now":
            times = [now]
        elif day == "today":
            end = max(at(0, 22), now + 60)
            times = [now + i * 10800 for i in range(9) if now + i * 10800 <= end]
        else:
            times = [at(1, hour) for hour in range(6, 22, 3)]
        out, seen = [], set()
        for ts in times:
            slot = manager.forecast_at(lat, lon, max(0.0, (ts - now) / 60.0))
            if isinstance(slot, dict) and slot.get("slot_ts") not in seen:
                seen.add(slot.get("slot_ts"))
                out.append(slot)
        return out

    # ── route ─────────────────────────────────────────────────────────────

    def geocode(self, text: str) -> Any:
        """Place name or address → ``(lat, lon, label)``, or a sentence that
        says why not. OpenRouteService knows streets, not only towns."""
        key = self._config.get("travel.openrouteservice_key", "")
        key = key.strip() if isinstance(key, str) else ""
        if not key:
            return "Brakuje klucza OpenRouteService, więc nie znajdę adresu."
        params = {"text": text, "size": 1, "lang": "pl"}
        here = self._position()
        if here is not None:            # "Długa 5" = the one nearby
            params.update({"focus.point.lat": f"{here[0]:.2f}", "focus.point.lon": f"{here[1]:.2f}"})
        try:
            code, body = self._http("GET", f"{ORS_SEARCH}?{urlencode(params)}",
                                    {"Authorization": key, "Accept": "application/json"},
                                    _net.TIMEOUT_S)
        except Exception as e:
            result, code = _net.classify_error(e)
            _net.record("ors", result, code, source="search")
            return "Nie mam połączenia z internetem."
        if code is None or code >= 300:
            _net.record("ors", "http", code, source="search")
            return "Wyszukiwarka adresów nie odpowiada."
        try:
            feature = json.loads((body or b"").decode("utf-8", "replace"))["features"][0]
            lon, lat = feature["geometry"]["coordinates"][:2]
            label = clean_text(feature["properties"].get("label") or text, 80)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            return f"Nie znalazłem miejsca {text}."
        coords = valid_coords(lat, lon)
        if coords is None:
            return f"Nie znalazłem miejsca {text}."
        _net.record("ors", "ok", source="search")
        return coords[0], coords[1], label.split(",")[0]

    def _position(self) -> Optional[tuple[float, float]]:
        if self._last("gps.fix") is not True:
            return None
        return valid_coords(self._last("gps.lat"), self._last("gps.lon"))

    def plan_route(self, args: dict) -> str:
        text = clean_text(args.get("destination") or "", 100)
        if len(text) < 2:
            return "Nie zrozumiałem, dokąd."
        found = self.geocode(text)
        if isinstance(found, str):
            return found
        lat, lon, name = found
        asked = self._wall()
        self._bus.publish(TOPIC_SET_DESTINATION, {"lat": lat, "lon": lon, "name": name})
        self._bus.publish(TOPIC_SHOW_SCREEN, SCREENS["trip"][0])
        waited = 0.0
        while waited < PLAN_WAIT_S:
            last = self._bus.get_last("trip.route")
            if last is not None and last[1] >= asked and isinstance(last[0], dict) \
                    and last[0].get("destination_name") == name:
                return self._route_text(last[0], 1.0)
            self._sleep(0.3)
            waited += 0.3
        return f"Liczę trasę: {name}. Zobaczysz ją na ekranie."

    @staticmethod
    def _route_text(plan: dict, share: float) -> str:
        name = plan.get("destination_name")
        km, minutes = _finite(plan.get("distance_km")), _finite(plan.get("eta_min"))
        if not name:
            return "Nie ma ustawionej trasy."
        if not km or plan.get("error"):
            return f"Nie udało się policzyć trasy: {name}."
        km = max(1, round(km * share))
        text = f"{name}: {km} {plural(km, 'kilometr', 'kilometry', 'kilometrów')}"
        if plan.get("approximate"):
            return f"{text} w linii prostej."
        if plan.get("origin_source") == "fallback":
            text += " licząc od domyślnego miejsca, bo nie mam pozycji GPS"
        return f"{text}, około {duration(minutes * share)}." if minutes else f"{text}."

    # ── a drive that is not planned: how far, how much fuel ───────────────

    def _tracker(self) -> Any:
        internals = self._last("tracking._internals")
        return internals.get("tracker") if isinstance(internals, dict) else None

    def _fuel_rows(self) -> Optional[tuple]:
        fuel = _fuel_log.get_fuel_log(self._bus)
        return (fuel.list_refuels(_fuel_log.MAX_LIST_LIMIT), fuel.stats(),
                fuel.ecu_fuel_rows()) if fuel is not None else None

    def _price(self) -> Optional[float]:
        """Of the last refuel that has one, PLN per litre."""
        rows = self._fuel().get("recent")
        prices = (_finite(r.get("price_per_l")) for r in rows or [] if isinstance(r, dict))
        return next((p for p in prices if p), None)

    def drive_info(self, args: dict) -> str:
        """Distance and fuel to a place (road × real consumption), and what
        the last drive there really took. Changes nothing on the screen."""
        text = clean_text(args.get("destination") or "", 100)
        topic = args.get("topic") or "fuel"
        if len(text) < 2 or topic not in DRIVE_TOPICS:
            return "Nie zrozumiałem, dokąd."
        found = self.geocode(text)
        if isinstance(found, str):
            return found
        dest, name = found[:2], found[2]
        origin = clean_text(args.get("origin") or "", 100)
        last = None if origin or topic == "distance" else self._history.last_to(dest, TOWN_KM)
        past = ""
        if last is not None:
            used = f", poszło około {litres(last['litres'])}" if last["litres"] else ""
            past = f" Ostatnio, {day_name(last['start_ts'], self._wall())}: " \
                   f"{kilometres(last['distance_km'])}{used}."
        if topic == "last":
            return f"{name}.{past}" if past else f"Nie mam zapisanej jazdy: {name}."
        if origin:
            start = self.geocode(origin)
            if isinstance(start, str):
                return start
            here, name = start[:2], f"{start[2]} – {name}"
        else:
            here = self._position() or self._history.last_position()
        if here is None:
            return f"Nie znam pozycji auta, więc nie policzę drogi.{past}"
        if self._planner is None:
            self._planner = RoutePlanner(self._config, self._bus)
        road = self._planner.road(here, dest)
        if not road or not road.get("distance_km"):
            return f"Nie udało się policzyć drogi: {name}.{past}"
        times = 2 if args.get("both_ways") is True else 1
        km = road["distance_km"] * times
        way = f"{name}{', tam i z powrotem' if times == 2 else ''}: {kilometres(km)}"
        if road.get("approximate"):         # no ORS key: too short, so say it
            way += " w linii prostej"
        if topic == "distance":
            return f"{way}, około {duration(road['duration_min'] * times)}."
        stats = self._fuel()
        average = _finite(stats.get("avg_l100_effective"))
        if not average:
            return f"{way}. Nie znam jeszcze spalania tego auta.{past}"
        need = km * average / 100
        price = self._price()
        cost = round(need * price) if price else 0
        money = f", czyli {cost} {plural(cost, 'złoty', 'złote', 'złotych')}" if cost else ""
        left = _finite(stats.get("fuel_left_est_l"))
        short = f" Paliwa może nie wystarczyć, w baku około {litres(left)}." \
            if left is not None and not origin and need + (_finite(stats.get("reserve_l")) or 0) > left \
            else ""
        return f"{way}. Przy średnim spalaniu {number(average)} to około {litres(need)}{money}." \
               f"{short}{past}"

    def route_status(self, args: dict) -> str:
        plan = self._last("trip.route")
        if not isinstance(plan, dict):
            return "Nie ma ustawionej trasy."
        here = self._position()
        share = remaining_share(plan.get("geometry"), here) if here else None
        if share is None:
            text = self._route_text(plan, 1.0)
            return f"Nie znam pozycji auta na trasie. Cała trasa: {text}" \
                if plan.get("destination_name") else text
        return "Do celu, " + self._route_text(plan, share)

    def cancel_route(self, args: dict) -> str:
        self._bus.publish(TOPIC_CLEAR, True)
        return "Trasa usunięta."

    # ── the car ───────────────────────────────────────────────────────────

    def car_info(self, args: dict) -> str:
        topic = args.get("topic")
        if topic not in CAR_TOPICS:
            return "Tego o aucie nie wiem."
        return getattr(self, f"_car_{topic}")()

    def _car_time(self) -> str:
        t = time.localtime(self._wall())
        return f"Jest {t.tm_hour}:{t.tm_min:02d}."

    def _car_engine_temp(self) -> str:
        value = _finite(self._last("obd.coolant_temp", FRESH_S))
        if value is None:
            value = _finite(self._last("vehicle.coolant_temp", FRESH_S))
        return f"Silnik ma {degrees(value)}." if value is not None \
            else "Nie mam teraz odczytu temperatury silnika."

    def _car_voltage(self) -> str:
        value = _finite(self._last("obd.battery_voltage", FRESH_S))
        return f"Napięcie to {number(value)} wolta." if value is not None \
            else "Nie mam teraz odczytu napięcia."

    def _fuel(self) -> dict:
        stats = self._last("fuel.stats")
        return stats if isinstance(stats, dict) else {}

    def _car_consumption(self) -> str:
        recent = self._fuel().get("ecu_recent")
        value = _finite(recent.get("l100")) if isinstance(recent, dict) else None
        if value:
            return f"Średnio {number(value)} litra na sto kilometrów z ostatnich stu."
        value = _finite(self._fuel().get("avg_l100_effective"))
        return f"Średnio {number(value)} litra na sto kilometrów." if value \
            else "Nie mam jeszcze danych o spalaniu."

    def _car_range(self) -> str:
        stats = self._fuel()
        km, left = _finite(stats.get("est_range_km")), _finite(stats.get("fuel_left_est_l"))
        if km is None:
            return "Nie znam zasięgu. Wpisz tankowanie do pełna na ekranie trasy."
        text = f"Około {round(km)} {plural(round(km), 'kilometr', 'kilometry', 'kilometrów')}"
        return f"{text}, w baku około {round(left)} " \
               f"{plural(round(left), 'litr', 'litry', 'litrów')}." if left is not None else f"{text}."

    def _car_odometer(self) -> str:
        """The ECU counts a little differently than the dashboard: both, by name."""
        ecu = _finite(self._last("obd.odometer"))
        dash = _finite(self._fuel().get("odometer_now_est"))
        if ecu is None and dash is None:
            return "Nie mam odczytu przebiegu. Włącz zapłon albo wpisz licznik na ekranie trasy."
        parts = [f"Według sterownika {kilometres(ecu)}"] if ecu is not None else []
        if dash is not None:
            parts.append(f"{'na' if parts else 'Na'} liczniku około {kilometres(dash)}")
        return ", ".join(parts) + "."

    def _car_refuel(self) -> str:
        stats = self._fuel()
        last = stats.get("last_refuel")
        if not isinstance(last, dict) or _finite(last.get("ts")) is None:
            return "Nie masz wpisanego żadnego tankowania."
        text = f"Ostatnie tankowanie: {day_name(last['ts'], self._wall())}"
        if _finite(last.get("litres")):
            text += f", {litres(last['litres'])}"
        since = stats.get("ecu_since_refuel")
        if isinstance(since, dict) and _finite(since.get("km")):
            text += f". Od tamtej pory {kilometres(since['km'])}"
            if _finite(since.get("l100")):
                text += f", średnio {number(since['l100'])} litra na sto"
        return text + "."

    def _car_trip(self) -> str:
        km, speed = _finite(self._last("trip.distance")), _finite(self._last("trip.avg_speed"))
        if not km:
            return "Nie mam jeszcze danych z tej jazdy."
        text = f"W tej jeździe {kilometres(km)}" if km >= 1 else "W tej jeździe niecały kilometr"
        if speed:
            text += f", {duration(km / speed * 60)}"
        average = _finite(self._last("trip.avg_consumption"))
        if average:
            text += f", średnio {number(average)} litra na sto, razem około {litres(km * average / 100)}"
        return text + "."

    def _car_boost(self) -> str:
        value = _finite(self._last("obd.boost", FRESH_S))
        return f"Doładowanie {number(max(0.0, value))} bara." if value is not None \
            else "Nie mam teraz odczytu doładowania."

    def _car_seats(self) -> str:
        module = _seats.get_seat_climate()
        state = module.state() if module is not None else {"status": ""}
        if state["status"] not in ("ok", "simulation"):
            return "Nie mam połączenia ze sterownikiem foteli."
        parts = []
        for name, side in zip(("kierowcy", "pasażera"), self._seat_sides()):
            seat = state[side]
            on = [f"{what} {LEVEL_NAMES[seat[kind]]}" for kind, what in (
                ("heat", "grzanie"), ("back", "chłodzenie oparcia"),
                ("cushion", "chłodzenie siedziska")) if seat[kind]]
            parts.append(f"Fotel {name}: {', '.join(on) or 'wyłączony'}"
                         + (", sterownik zgłasza usterkę" if seat["fault"] else ""))
        return ". ".join(parts) + (". To symulacja." if state["status"] == "simulation" else ".")

    def facts(self) -> str:
        """Everything known about the car, one sentence a line: what Bielik
        answers from when a question about the car fits no rule."""
        lines = [CAR, *(getattr(self, f"_car_{t}")() for t in CAR_TOPICS if t != "time")]
        return "\n".join(line for line in lines if not line.startswith("Nie "))

    def _car_faults(self) -> str:
        """Codes already read (engine_watch reads them at the start of a
        drive) — nothing is asked of the ECU here."""
        codes = self._last("obd.dtc.codes")
        if not isinstance(codes, list):
            return "Błędy silnika nie są jeszcze odczytane. Zrobisz to na ekranie serwisu."
        if not codes:
            return "Silnik nie zgłasza błędów."
        names = [clean_text(c.get("name") or c.get("code") or "", 80) for c in codes
                 if isinstance(c, dict)]
        n = len(codes)
        return f"{n} {plural(n, 'błąd', 'błędy', 'błędów')}: {', '.join(x for x in names[:3] if x)}."

    def _car_service(self) -> str:
        plan = self._last("service.plan")
        items = plan.get("items") if isinstance(plan, dict) else None
        if not items:
            return "Nie masz wpisanych terminów serwisu."
        parts = []
        for item in items[:2]:
            name = {"oil": "Olej", "belt": "Rozrząd"}.get(item.get("id"), "Serwis")
            km, days = _finite(item.get("km_left")), _finite(item.get("days_left"))
            if item.get("level") == "over":
                parts.append(f"{name}: po terminie")
            elif item.get("by") == "km" and km is not None:
                parts.append(f"{name}: za {round(km)} "
                             f"{plural(round(km), 'kilometr', 'kilometry', 'kilometrów')}")
            elif days is not None:
                parts.append(f"{name}: za {round(days)} {plural(round(days), 'dzień', 'dni', 'dni')}")
        return ". ".join(parts) + "."
