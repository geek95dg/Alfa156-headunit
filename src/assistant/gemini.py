"""Conversation for the voice assistant: Google Gemini, with BCM's tools.

One request per question, straight to the REST API (``generateContent``, no
SDK): the recorded sentence goes in as WAV — Gemini understands speech, so
the free sentence needs no second recognizer — and an answer comes back,
possibly after it called tools (actions.py). Up to :data:`KEEP_TURNS` last
questions within :data:`MEMORY_S` go along, so "a jutro?" works.

What leaves the car: the sentence said after "Hej Alfa", the clock, the name
of the town from the weather module, and the results of the tools Gemini asks
for. The key (BCM_GEMINI_API_KEY) travels in a header and is never logged.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

from src.assistant import actions as _actions
from src.core.logger import get_logger
from src.core.notifications import clean_text

log = get_logger("assistant.gemini")

API = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_MAX_PER_DAY = 200
_MODEL_RE = re.compile(r"gemini-[a-z0-9.\-]{1,60}")
_KEY_RE = re.compile(r"[A-Za-z0-9_.\-]{20,200}")
TIMEOUT_S = 15.0
MAX_BODY = 1024 * 1024
MAX_ROUNDS = 4                  # answers with tool calls before we give up
KEEP_TURNS = 3
MEMORY_S = 180.0
MAX_ANSWER = 700

PROMPT = """Jesteś „Alfa”, asystent głosowy w samochodzie Alfa Romeo 156. Rozmawiasz po polsku \
z kierowcą, który prowadzi, a Twoja odpowiedź zostanie przeczytana na głos.
- Odpowiadaj krótko: jedno lub dwa zdania. Dłużej (do pięciu zdań) tylko, gdy ktoś prosi, \
żeby coś opowiedzieć.
- Zwykły tekst, bez list, gwiazdek, emoji i skrótów. Jednostki pisz słowami.
- Gdy prośba dotyczy auta, muzyki, pogody lub trasy, użyj narzędzia i powiedz, co zwróciło. \
Nie twierdź, że coś zrobiłeś, jeśli narzędzie tego nie potwierdziło.
- „Zimno mi” to prośba o grzanie fotela kierowcy, „gorąco mi” o chłodzenie.
- Nazwy miejsc podawaj narzędziom w mianowniku (Gdańsk, nie Gdańska).
- Nie masz dostępu do internetu poza narzędziami. Gdy czegoś nie wiesz lub potrzebne są \
bieżące informacje, powiedz to wprost.
- Nie sterujesz zamkami, alarmem ani połączeniami i nie kasujesz błędów silnika.
- Jeśli nagranie jest niezrozumiałe albo to przypadkowa rozmowa pasażerów, odpowiedz tylko: \
Nie zrozumiałem."""


def _tool(name: str, description: str, properties: Optional[dict] = None,
          required: tuple = ()) -> dict:
    out: dict = {"name": name, "description": description}
    if properties:
        out["parameters"] = {"type": "OBJECT", "properties": properties,
                             "required": list(required)}
    return out


def _enum(values: Any, description: str = "") -> dict:
    return {"type": "STRING", "enum": list(values), "description": description}


TOOLS = [
    _tool("seats", "Ustaw grzanie lub chłodzenie (wentylację) foteli. Grzanie i chłodzenie "
          "jednego fotela wykluczają się.",
          {"seat": _enum(_actions.SEAT_NAMES, "driver = kierowca, passenger = pasażer"),
           "function": _enum(_actions.SEAT_FUNCTIONS, "heat grzanie; vent chłodzenie całego "
                             "fotela, vent_back oparcia, vent_cushion siedziska; all z level 0 "
                             "wyłącza wszystko"),
           "level": {"type": "INTEGER", "description": "0 wyłączone, 1 do 3; pomiń, gdy nie podano"},
           "step": {"type": "INTEGER", "description": "1 mocniej, -1 słabiej niż teraz; bez level"}},
          ("seat", "function")),
    _tool("music", "Steruj muzyką i głośnością.", {"action": _enum(_actions.MUSIC_ACTIONS)},
          ("action",)),
    _tool("show_screen", "Pokaż ekran na wyświetlaczu.", {"screen": _enum(_actions.SCREENS)},
          ("screen",)),
    _tool("weather", "Pogoda teraz, dziś lub jutro.",
          {"day": _enum(_actions.DAYS),
           "place": {"type": "STRING", "description": "miejscowość; pomiń dla miejsca, gdzie jest auto"}},
          ("day",)),
    _tool("plan_route", "Policz trasę w planerze auta i pokaż ją na ekranie. Nie uruchamia "
          "nawigacji z głosem w Android Auto.",
          {"destination": {"type": "STRING", "description": "miejscowość lub adres"}},
          ("destination",)),
    _tool("route_status", "Ile kilometrów i czasu zostało do celu."),
    _tool("cancel_route", "Usuń ustawioną trasę."),
    _tool("car_info", "Odczyt z auta.",
          {"topic": _enum(_actions.CAR_TOPICS, "engine_temp temperatura silnika, consumption "
                          "spalanie, range zasięg i paliwo, voltage napięcie, faults błędy "
                          "silnika, service terminy serwisu, time godzina, odometer przebieg, "
                          "refuel ostatnie tankowanie i spalanie od niego, trip bieżąca jazda, "
                          "boost doładowanie, seats co włączone w fotelach")}, ("topic",)),
    _tool("drive_info", "Ile kilometrów, czasu lub paliwa do miejscowości. Nie ustawia trasy.",
          {"destination": {"type": "STRING", "description": "miejscowość lub adres"},
           "origin": {"type": "STRING", "description": "skąd; pomiń dla miejsca, gdzie jest auto"},
           "both_ways": {"type": "BOOLEAN", "description": "tam i z powrotem"},
           "topic": _enum(_actions.DRIVE_TOPICS, "fuel ile spali i ile to kosztuje, distance ile "
                          "kilometrów i czasu, last ile spaliło ostatnim razem")},
          ("destination", "topic")),
]


def _post(url: str, headers: dict, body: bytes, timeout: float) -> tuple[int, bytes]:
    """``(HTTP status, body)``; status 0 = no answer (network, timeout)."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(MAX_BODY)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (OSError, ValueError):
        return 0, b""


def spoken(text: Any) -> str:
    """An answer as it may be read aloud: one line, no Markdown."""
    return clean_text(re.sub(r"[*_#`>|~]+", " ", text if isinstance(text, str) else ""), MAX_ANSWER)


class Gemini:
    """``http(url, headers, body, timeout)`` / ``clock`` / ``wall`` = test seams."""

    def __init__(self, config: Any, run_tool: Callable[[Any, Any], str], *,
                 http: Callable[..., tuple[int, bytes]] = _post,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        def text(name: str, default: str = "") -> str:
            value = config.get(f"voice_assistant.gemini.{name}", default)
            return value.strip() if isinstance(value, str) else default
        self._run_tool = run_tool
        self._http = http
        self._clock = clock
        self._wall = wall
        self._key = text("key")
        if self._key and not _KEY_RE.fullmatch(self._key):
            log.error("BCM_GEMINI_API_KEY does not look like a key — not used")
            self._key = ""
        model = text("model", DEFAULT_MODEL)
        self.model = model if _MODEL_RE.fullmatch(model) else DEFAULT_MODEL
        limit = config.get("voice_assistant.gemini.max_per_day", DEFAULT_MAX_PER_DAY)
        self._limit = limit if isinstance(limit, int) and not isinstance(limit, bool) \
            and 0 <= limit <= 5000 else DEFAULT_MAX_PER_DAY
        self._day = ""
        self._count = 0
        self._turns: list[list[dict]] = []      # finished exchanges, oldest first
        self._last_at = 0.0

    @property
    def ready(self) -> bool:
        return bool(self._key)

    def _budget_ok(self) -> bool:
        today = time.strftime("%Y-%m-%d", time.localtime(self._wall()))
        if today != self._day:
            self._day, self._count = today, 0
        if self._count >= self._limit:
            return False
        self._count += 1
        return True

    def ask(self, wav_base64: str, city: str = "") -> str:
        """The spoken question → the answer to read aloud. Blocking, never raises."""
        now = self._clock()
        if now - self._last_at > MEMORY_S:
            self._turns = []
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self._wall()))
        note = f"(Teraz: {when}" + (f", okolice: {clean_text(city, 60)}" if city else "") + ")"
        turn: list[dict] = [{"role": "user", "parts": [
            {"text": note}, {"inlineData": {"mimeType": "audio/wav", "data": wav_base64}}]}]
        for _ in range(MAX_ROUNDS):
            if not self._budget_ok():
                return "Na dziś wyczerpał się limit rozmów."
            content, error = self._request(turn)
            if content is None:
                return error
            turn.append(content)            # verbatim: it may carry thought signatures
            parts = [p for p in content["parts"] if isinstance(p, dict)]
            calls = [p["functionCall"] for p in parts if isinstance(p.get("functionCall"), dict)]
            if not calls:
                answer = spoken(" ".join(p["text"] for p in parts
                                         if isinstance(p.get("text"), str) and not p.get("thought")))
                if not answer:
                    return "Nie zrozumiałem."
                self._turns = (self._turns + [turn])[-KEEP_TURNS:]
                self._last_at = self._clock()
                return answer
            turn.append({"role": "user", "parts": [self._call(c) for c in calls[:4]]})
        log.warning("Gemini kept calling tools without an answer")
        return "Nie udało mi się tego zrobić."

    def _call(self, call: dict) -> dict:
        name, args = call.get("name"), call.get("args")
        result = self._run_tool(name, args if isinstance(args, dict) else {})
        log.info("Gemini used %s", clean_text(name, 40))
        response = {"name": clean_text(name, 60), "response": {"result": result or "Zrobione."}}
        if isinstance(call.get("id"), str):
            response["id"] = call["id"]
        return {"functionResponse": response}

    def _request(self, turn: list[dict]) -> tuple[Optional[dict], str]:
        body = json.dumps({
            "systemInstruction": {"parts": [{"text": PROMPT}]},
            "contents": [c for t in self._turns for c in t] + turn,
            "tools": [{"functionDeclarations": TOOLS}],
            "generationConfig": {"maxOutputTokens": 1024},
        }).encode("utf-8")
        status, raw = self._http(f"{API}/{self.model}:generateContent",
                                 {"x-goog-api-key": self._key, "Content-Type": "application/json"},
                                 body, TIMEOUT_S)
        if status != 200:
            log.warning("Gemini: HTTP %s (model %s)", status or "no answer", self.model)
            return None, {0: "Nie mam połączenia z internetem.",
                          400: "Gemini odrzuciło zapytanie. Sprawdź klucz.",
                          401: "Klucz do Gemini jest nieprawidłowy.",
                          403: "Klucz do Gemini jest nieprawidłowy.",
                          404: "Tego modelu Gemini już nie ma. Trzeba zmienić ustawienie.",
                          429: "Limit Gemini się wyczerpał. Spróbuj później.",
                          }.get(status, "Gemini teraz nie odpowiada.")
        try:
            content = json.loads(raw)["candidates"][0]["content"]
            if not isinstance(content["parts"], list):
                raise TypeError("parts")
        except (ValueError, KeyError, IndexError, TypeError):
            log.warning("Gemini: an answer without content")
            return None, "Nie zrozumiałem."
        content.setdefault("role", "model")
        return content, ""
