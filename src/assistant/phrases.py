"""Offline commands: every phrase BCM understands without the internet.

The recognizer (worker.py) is given exactly these phrases as its grammar, and
a command counts only when the WHOLE sentence is one of them. That is on
purpose: a grammar-bound recognizer squeezes any speech into the words it
knows, so matching on single words ("grzanie" somewhere in the sentence)
would switch things on by accident. Everything else is left to the free
transcript (understand.py) and the conversation.

A phrase maps to ``(tool, args)`` for actions.py.

A NEW WORD must be in the dictionary of the model, or the recognizer drops
the phrase without a word and hears a similar one instead ("ścisz" became
"wycisz"). Missing ones get a spelling in :data:`SPELLINGS`. Check:
``python3 tools/voice_vocabulary.py`` on a machine with the model.
"""

from __future__ import annotations

from itertools import product
from typing import Any, Iterable, Optional

WAKE = ("hej", "alfa")
WAKE_TEXT = " ".join(WAKE)
#: Polite words that may stand anywhere; dropped before the lookup.
FILLERS = frozenset(("proszę", "mi", "teraz", "możesz"))
#: Every word of a command must be at least this certain (Vosk 0..1).
MIN_CONFIDENCE = 0.6

#: Words vosk-model-small-pl-0.22 does not know → known words that sound the
#: same. One spelling each: two would split the certainty between them.
SPELLINGS = {"ścisz": "ś cisz", "przycisz": "przy cisz", "zgłośnij": "z głośni",
             "podgłośnij": "pod głośniej", "wznów": "znów"}

Command = tuple[str, dict]

_ON = ("włącz", "uruchom")
_OFF = ("wyłącz",)
_LEVELS = {"": None, "na jeden": 1, "na dwa": 2, "na trzy": 3,
           "na minimum": 1, "na maksimum": 3, "na maksa": 3}
#: "foteli" = both; a bare "grzanie" / "fotela" = the one who speaks (driver).
_SEATS = {"": "driver", "fotela": "driver", "fotela kierowcy": "driver", "kierowcy": "driver",
          "mojego fotela": "driver", "fotela pasażera": "passenger", "pasażera": "passenger",
          "foteli": "both", "obu foteli": "both"}
_ZONES = {"oparcia": "back", "siedziska": "cushion"}

_MUSIC = {
    "quieter": ("ścisz", "ścisz muzykę", "ciszej", "przycisz", "przycisz muzykę"),
    "louder": ("głośniej", "zgłośnij", "zgłośnij muzykę", "podgłośnij", "podgłośnij muzykę"),
    "mute": ("wycisz", "wycisz muzykę", "wyłącz dźwięk"),
    "unmute": ("włącz dźwięk",),
    "next": ("następny utwór", "następna piosenka", "następny", "następna"),
    "previous": ("poprzedni utwór", "poprzednia piosenka", "poprzedni", "poprzednia"),
    "pause": ("pauza", "zatrzymaj muzykę", "wyłącz muzykę"),
    "play": ("włącz muzykę", "wznów muzykę", "graj"),
}
_SCREENS = {
    "home": ("ekran główny",), "android_auto": ("nawigację", "mapę"), "weather": ("pogodę",),
    "trip": ("trasę", "spalanie", "planowanie trasy", "planowanie tras"), "phone": ("telefon",),
    "service": ("serwis", "dane auta"), "recordings": ("nagrania",), "performance": ("osiągi",),
    "settings": ("ustawienia",),
}
_WEATHER = {
    ("weather", "now"): ("pogoda", "jaka pogoda", "jaka jest pogoda",
                         "jaka jest temperatura na zewnątrz"),
    ("weather", "today"): ("jaka będzie pogoda", "jaka będzie dzisiaj pogoda",
                           "jaka będzie pogoda dzisiaj"),
    ("weather", "tomorrow"): ("pogoda jutro", "pogoda na jutro", "jaka będzie jutro pogoda",
                              "jaka będzie pogoda jutro", "jaka jutro pogoda"),
    ("rain", "today"): ("czy będzie padać", "czy będzie dzisiaj padać", "czy dzisiaj będzie padać"),
    ("rain", "tomorrow"): ("czy jutro będzie padać", "czy będzie jutro padać"),
}
_CAR = {
    "engine_temp": ("jaka jest temperatura silnika", "jaka temperatura silnika",
                    "temperatura silnika"),
    "consumption": ("jakie jest spalanie", "jakie mam spalanie", "jakie spalanie"),
    "range": ("jaki jest zasięg", "jaki mam zasięg", "jaki zasięg", "ile mam paliwa",
              "ile jest paliwa"),
    "voltage": ("jakie jest napięcie", "jakie jest napięcie akumulatora",
                "napięcie akumulatora"),
    "faults": ("czy są błędy", "czy są błędy silnika", "czy silnik ma błędy"),
    "service": ("kiedy serwis", "kiedy jest serwis", "kiedy przegląd", "kiedy wymiana oleju"),
    "odometer": ("jaki jest przebieg", "jaki masz przebieg", "jaki mam przebieg", "jaki przebieg"),
    "time": ("która godzina", "która jest godzina"),
}
_ROUTE = {
    "status": ("ile do celu", "ile zostało do celu", "kiedy dojedziemy", "kiedy będziemy na miejscu"),
    "cancel": ("anuluj trasę", "usuń trasę", "zakończ trasę"),
}
_CANCEL = ("nic", "nieważne", "anuluj", "dziękuję")


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _seat_phrases() -> Iterable[tuple[str, Command]]:
    heat = ("grzanie", "podgrzewanie", "ogrzewanie")
    vent = ("chłodzenie", "wentylację")
    for (target, seat), (suffix, level) in product(_SEATS.items(), _LEVELS.items()):
        for verb, noun in product((*_ON, ""), heat):
            if verb or level:       # "grzanie pasażera na trzy", not a bare "grzanie"
                yield _join(verb, noun, target, suffix), \
                    ("seats", {"seat": seat, "function": "heat", "level": level})
        for verb, noun in product((*_ON, ""), vent):
            if verb or level:
                yield _join(verb, noun, target, suffix), \
                    ("seats", {"seat": seat, "function": "vent", "level": level})
    for target, seat in _SEATS.items():
        for verb, noun in product(_OFF, heat):
            yield _join(verb, noun, target), ("seats", {"seat": seat, "function": "heat", "level": 0})
        for verb, noun in product(_OFF, vent):
            yield _join(verb, noun, target), ("seats", {"seat": seat, "function": "vent", "level": 0})
    for (target, seat), (verb, step) in product(
            _SEATS.items(), (("zwiększ", 1), ("podkręcić", 1), ("zmniejsz", -1))):
        for noun, function in product((*heat, *vent), ("heat", "vent")):
            if (noun in heat) == (function == "heat"):
                yield _join(verb, noun, target), \
                    ("seats", {"seat": seat, "function": function, "step": step})
    for (word, zone), noun, (suffix, level) in product(_ZONES.items(), vent, _LEVELS.items()):
        for verb in _ON:
            yield _join(verb, noun, word, suffix), \
                ("seats", {"seat": "driver", "function": f"vent_{zone}", "level": level})
        yield _join("wyłącz", noun, word), \
            ("seats", {"seat": "driver", "function": f"vent_{zone}", "level": 0})
    yield "wyłącz fotele", ("seats", {"seat": "both", "function": "all", "level": 0})


def build_commands() -> dict[str, Command]:
    """phrase (without the wake words) → ``(tool, args)``."""
    out: dict[str, Command] = dict(_seat_phrases())
    for action, phrases in _MUSIC.items():
        out.update((p, ("music", {"action": action})) for p in phrases)
    for name, words in _SCREENS.items():
        out.update((f"{verb} {w}", ("show_screen", {"screen": name}))
                   for verb in ("pokaż", "włącz", "otwórz") for w in words)
    out["ekran główny"] = ("show_screen", {"screen": "home"})
    for (topic, day), phrases in _WEATHER.items():
        out.update((p, ("weather", {"day": day, "topic": topic})) for p in phrases)
    for topic, phrases in _CAR.items():
        out.update((p, ("car_info", {"topic": topic})) for p in phrases)
    out.update((p, ("route_status", {})) for p in _ROUTE["status"])
    out.update((p, ("cancel_route", {})) for p in _ROUTE["cancel"])
    out.update((p, ("nothing", {})) for p in _CANCEL)
    return out


COMMANDS = build_commands()


def grammar() -> list[str]:
    """The phrase list for the command recognizer (worker.py)."""
    spoken = [" ".join(SPELLINGS.get(w, w) for w in p.split()) for p in COMMANDS]
    return [WAKE_TEXT, *(f"{WAKE_TEXT} {p}" for p in spoken), *spoken,
            *sorted(FILLERS), "[unk]"]


def match(words: Any) -> Optional[Command]:
    """``[{"w": word, "c": confidence}, ...]`` without the wake words → the
    command, or None when the sentence is not exactly one we know."""
    kept = []
    for item in words if isinstance(words, list) else ():
        word = item.get("w") if isinstance(item, dict) else None
        if word in FILLERS:
            continue
        conf = item.get("c") if isinstance(item, dict) else None
        if not isinstance(word, str) or not isinstance(conf, (int, float)) \
                or conf < MIN_CONFIDENCE:
            return None
        kept.append(word)
    text = f" {' '.join(kept)} "
    for word, spelling in SPELLINGS.items():
        text = text.replace(f" {spelling} ", f" {word} ")
    found = COMMANDS.get(text.strip())
    return (found[0], dict(found[1])) if found else None
