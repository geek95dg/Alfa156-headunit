"""Free sentences → commands, without the internet and without a language model.

The recognizer also writes down what it heard with its whole dictionary
(worker.py ``text``). When the sentence is not one of the exact phrases
(phrases.py), the rules below look for the words that decide: "zimno mi w
plecy" → seat heating, "jedziemy do Nowego Sącza" → a route. They are tried
only on what was said after "Hej Alfa", and a sentence that fits none is a
question for the conversation (chat.py), not a guess.

Words are compared by their beginning, so one rule covers the Polish endings
(and most slips of the recognizer: "włącz" → "łącz").
"""

from __future__ import annotations

from typing import Any, Optional

from src.assistant.phrases import match

#: Towns the driver may name: nominative | genitive ("do …") | locative ("w …").
#: The address search wants the nominative: "Gdańska" finds a street.
_TOWNS = """
warszawa|warszawy|warszawie;kraków|krakowa|krakowie;łódź|łodzi|łodzi;wrocław|wrocławia|wrocławiu
poznań|poznania|poznaniu;gdańsk|gdańska|gdańsku;gdynia|gdyni|gdyni;sopot|sopotu|sopocie
szczecin|szczecina|szczecinie;bydgoszcz|bydgoszczy|bydgoszczy;lublin|lublina|lublinie
białystok|białegostoku|białymstoku;katowice|katowic|katowicach;częstochowa|częstochowy|częstochowie
radom|radomia|radomiu;sosnowiec|sosnowca|sosnowcu;toruń|torunia|toruniu;kielce|kielc|kielcach
rzeszów|rzeszowa|rzeszowie;gliwice|gliwic|gliwicach;zabrze|zabrza|zabrzu;olsztyn|olsztyna|olsztynie
bielsko biała|bielska białej|bielsku białej;bytom|bytomia|bytomiu;rybnik|rybnika|rybniku
zielona góra|zielonej góry|zielonej górze;tychy|tychów|tychach;opole|opola|opolu;płock|płocka|płocku
elbląg|elbląga|elblągu;gorzów wielkopolski|gorzowa wielkopolskiego|gorzowie wielkopolskim
gorzów wielkopolski|gorzowa|gorzowie;wałbrzych|wałbrzycha|wałbrzychu;tarnów|tarnowa|tarnowie
włocławek|włocławka|włocławku;koszalin|koszalina|koszalinie;chorzów|chorzowa|chorzowie
kalisz|kalisza|kaliszu;legnica|legnicy|legnicy;grudziądz|grudziądza|grudziądzu
słupsk|słupska|słupsku;jaworzno|jaworzna|jaworznie;nowy sącz|nowego sącza|nowym sączu
jelenia góra|jeleniej góry|jeleniej górze;siedlce|siedlec|siedlcach;konin|konina|koninie
piła|piły|pile;piotrków trybunalski|piotrkowa trybunalskiego|piotrkowie trybunalskim
inowrocław|inowrocławia|inowrocławiu;lubin|lubina|lubinie;ostrów wielkopolski|ostrowa|ostrowie
suwałki|suwałk|suwałkach;gniezno|gniezna|gnieźnie;głogów|głogowa|głogowie;zamość|zamościa|zamościu
chełm|chełma|chełmie;leszno|leszna|lesznie;łomża|łomży|łomży;żory|żor|żorach;ełk|ełku|ełku
tarnowskie góry|tarnowskich gór|tarnowskich górach;pruszków|pruszkowa|pruszkowie
przemyśl|przemyśla|przemyślu;stalowa wola|stalowej woli|stalowej woli;mielec|mielca|mielcu
kołobrzeg|kołobrzegu|kołobrzegu;świnoujście|świnoujścia|świnoujściu;zakopane|zakopanego|zakopanem
krynica zdrój|krynicy|krynicy;szczyrk|szczyrku|szczyrku;wisła|wisły|wiśle;ustroń|ustronia|ustroniu
karpacz|karpacza|karpaczu;szklarska poręba|szklarskiej poręby|szklarskiej porębie
kłodzko|kłodzka|kłodzku;sandomierz|sandomierza|sandomierzu;kazimierz dolny|kazimierza dolnego|kazimierzu dolnym
hel|helu|helu;władysławowo|władysławowa|władysławowie;łeba|łeby|łebie;ustka|ustki|ustce
międzyzdroje|międzyzdrojów|międzyzdrojach;giżycko|giżycka|giżycku;mikołajki|mikołajek|mikołajkach
mrągowo|mrągowa|mrągowie;augustów|augustowa|augustowie;malbork|malborka|malborku
wieliczka|wieliczki|wieliczce;oświęcim|oświęcimia|oświęcimiu;piaseczno|piaseczna|piasecznie
otwock|otwocka|otwocku;legionowo|legionowa|legionowie;żyrardów|żyrardowa|żyrardowie
skierniewice|skierniewic|skierniewicach;sieradz|sieradza|sieradzu;kutno|kutna|kutnie
berlin|berlina|berlinie;praga|pragi|pradze;wiedeń|wiednia|wiedniu;drezno|drezna|dreźnie
bratysława|bratysławy|bratysławie;budapeszt|budapesztu|budapeszcie;wilno|wilna|wilnie;lwów|lwowa|lwowie
"""


def _forms(case: int) -> dict[str, str]:
    rows = (row.split("|") for line in _TOWNS.strip().splitlines() for row in line.split(";"))
    return {row[case]: row[0].title() for row in rows}


TO_TOWN = _forms(1)
IN_TOWN = _forms(2)

_LEVELS = {"jeden": 1, "jedynkę": 1, "minimum": 1, "dwa": 2, "dwójkę": 2,
           "trzy": 3, "trójkę": 3, "maksimum": 3, "maksa": 3, "maks": 3}
_DRIVE = ("prowad", "poprowad", "nawig", "jedź", "jedziem", "pojedziem", "pojedź", "zawieź",
          "zabierz", "jadę", "trasę", "trasa", "dojazd")
#: The end of a spoken destination: "do Gdańska proszę".
_TAIL = frozenset(("proszę", "teraz", "dzisiaj", "dziś", "szybko"))


#: "do Wrocławia na ulicę Legnicką" → "Wrocław Legnicką".
_STREET = frozenset(("na", "ulicę", "ulicy", "przy"))


def place_after(words: list[str], preposition: str, towns: dict[str, str]) -> str:
    """"… do nowego sącza" → "Nowy Sącz". A place that is not in the table
    (a street, a village) is returned as it was said. '' = none."""
    if preposition not in words:
        return ""
    rest = words[words.index(preposition) + 1:]
    while rest and rest[-1] in _TAIL:
        rest = rest[:-1]
    for size in range(min(3, len(rest)), 0, -1):
        town = towns.get(" ".join(rest[:size]))
        if town:
            return " ".join([town, *(w for w in rest[size:] if w not in _STREET)])
    return " ".join(rest)


#: "do …" that is no place on a map.
_NO_PLACE = ("dom", "prac", "cel", "koń", "setk", "peł", "bak", "rezerw", "serwis", "przegląd",
             "wymian", "tankowan", "stacj", "tej", "tego", "miejsc", "zera", "auta", "samoch")
_BURN = ("spal", "pali", "paliw", "kosztuj", "koszt", "litr", "ropy")
_FAR = ("kilometr", "daleko", "odległ", "czasu", "jedzie", "zajmie", "dojazd", "dojad")
#: A question about the odometer has no other words: "przebieg bitwy" has.
_ODOMETER = frozenset(
    "jaki jaką ile jest masz mam ma mamy aktualny aktualnie obecny obecnie teraz ten to twój nasz "
    "mój auto auta aut samochód samochodu alfa alfo alfy licznik licznika liczniku przebieg "
    "przebiegu całkowity łącznie razem powiedz podaj mi sprawdź pokaż proszę z ze w na sterownika "
    "sterowniku silnika stan już kilometrów kilometry przejechane przejechanych przejechała "
    "przejechałaś przejechało a i".split())
_OWN = frozenset("masz mam mamy twój twoja twoje twoją mój moja moje moim nasz nasza nasze naszym "
                 "tym ten tego to jesteś".split())
_CAR = ("aut", "samoch", "silnik", "alf", "bak", "olej", "oleju", "litr", "kilometr", "spal",
        "paliw", "przebieg", "koni", "turbo", "tank", "akumulator", "serwis")


#: Somebody else's car, a price at the pump, burning calories: for the web.
_NOT_OURS = ("toyot", "bmw", "audi", "volkswag", "golf", "passat", "skod", "octavi", "opel", "opla",
             "astr", "ford", "focus", "fiat", "renault", "peugeot", "citro", "merced", "hond", "mazd",
             "nissan", "hyunda", "kia", "volvo", "seat", "ferrari", "porsch", "tesl", "daci",
             "kalori", "tłuszcz", "kosztuj", "cena", "ceny")


def drive_question(words: list[str], has: Any) -> Optional[tuple[str, dict]]:
    """"ile spalę do Chorzowa", "jak daleko z Katowic do Krakowa"."""
    burn = has(*_BURN)
    if "do" not in words or not (burn or has(*_FAR)) or has("bilet", "pociąg", "autobus", "samolot"):
        return None
    both = has("powrot", "powrót") or "strony" in words
    rest = words[words.index("do") + 1:]
    place = next((TO_TOWN[" ".join(rest[:n])] for n in (3, 2, 1) if " ".join(rest[:n]) in TO_TOWN), "")
    origin = ""
    for i, word in enumerate(words[:-1]):
        if word in ("z", "ze") and not words[i + 1].startswith(("powr", "tego", "tej", "tąd")):
            origin = next((TO_TOWN[" ".join(words[i + 1:i + 1 + n])] for n in (3, 2, 1)
                           if " ".join(words[i + 1:i + 1 + n]) in TO_TOWN), "")
            if not origin:
                return None             # "z Ziemi do Księżyca": not our road
    if not place:                       # a village: only a short, plain ending
        end = next((i for i, w in enumerate(rest) if w in ("i", "w", "z", *_TAIL)), len(rest))
        place = " ".join(rest[:end])
        if not 1 <= end <= 2 or place.startswith(_NO_PLACE):
            return None
    topic = "distance" if not burn else \
        "last" if has("spalił", "ostatni", "poprzedni") else "fuel"
    args: dict = {"destination": place, "topic": topic}
    if origin:
        args["origin"] = origin
    if both:
        args["both_ways"] = True
    return "drive_info", args


def about_car(text: Any) -> bool:
    """A question about THIS car ("jaki masz silnik"): answered from its own
    data, because a web search would find somebody else's."""
    words = text.lower().split() if isinstance(text, str) else []
    return any(w in _OWN for w in words) and any(w.startswith(_CAR) for w in words) \
        and not any(w.startswith(_NOT_OURS) for w in words)


_OPEN = ("włącz", "łącz", "uruchom", "pokaż", "otwórz", "odpal", "przejdź", "przełącz", "wróć",
         "wyświetl", "daj")
_SCREENS = {"home": ("główn", "pulpit"), "android_auto": ("android", "auto", "nawigac", "map"),
            "trip": ("tras", "podróż", "planowani", "planer", "spalani"),
            "weather": ("pogod", "prognoz"), "service": ("serwis", "dane", "danymi", "diagnosty", "aut"),
            "recordings": ("nagra", "rejestrator", "wideorejestrator"),
            "performance": ("osiąg", "przyspiesze"), "phone": ("telefon",), "settings": ("ustawie",)}
_SCREEN_FILLERS = frozenset("ekran ekranu ekranie na do z mi widok stronę moduł teraz proszę".split())


def screen_order(words: list[str]) -> str:
    """"włącz planowanie tras", "przejdź do ekranu z danymi auta" → the
    screen, '' = something else. EVERY word must belong to it: "pokaż pogodę
    na jutro" is a question and "włącz nawigację do Gdańska" a route."""
    rest = [w for w in words if w not in _SCREEN_FILLERS]
    if rest and rest[0].startswith(_OPEN):
        rest = rest[1:]
    elif not any(w.startswith("ekran") for w in words):
        return ""
    return next((name for name, stems in _SCREENS.items()
                 if rest and all(w.startswith(stems) for w in rest)), "")


def understand(text: Any) -> Optional[tuple[str, dict]]:
    """What was heard → ``(tool, args)`` for actions.py, or None."""
    words = text.lower().split() if isinstance(text, str) else []

    def has(*stems: str) -> bool:
        return any(w.startswith(stems) for w in words)

    if not words or len(words) > 20:
        return None
    question = has("czy", "jak", "ile", "kiedy", "któr", "co", "dlaczego", "czemu", "gdzie")

    screen = screen_order(words)
    if screen:
        return "show_screen", {"screen": screen}

    # ── the route ──
    if has("tras", "nawigac") and has("anuluj", "usuń", "zakończ", "skasuj", "przerwij"):
        return "cancel_route", {}
    if ("celu" in words and has("ile", "daleko", "kiedy")) or \
            (has("kiedy", "któr") and has("dojedziem", "dotrzem", "miejscu")) or \
            (has("daleko") and has("jeszcze")):
        return "route_status", {}
    drive = drive_question(words, has) \
        if question or has("spalani", "odległ", "koszt", "policz", "oblicz") else None
    if drive:
        return drive

    # ── weather, also "czy jest zimno na dworze" ──
    outside = has("dwor", "zewnątrz", "polu") or "jutro" in words
    rain = has("pada", "deszcz", "śnieg", "parasol", "burz", "ulew")
    if rain or has("pogod") or (outside and has("temperatur", "stopni", "zimn", "ciepł", "gorąc")):
        if has("weekend", "pojutrze", "sobot", "niedziel", "poniedział", "wtor", "środ",
               "czwart", "piąt", "tydzie", "tygodni"):
            return "weather", {"day": "later"}      # answered: only today and tomorrow
        args = {"day": "tomorrow" if "jutro" in words else "today" if rain or has("będzie") else "now",
                "topic": "rain" if rain else "weather"}
        place = next((IN_TOWN[" ".join(words[i:i + n])] for n in (2, 1) for i in range(len(words))
                      if i and words[i - 1] in ("w", "we", "na")
                      and " ".join(words[i:i + n]) in IN_TOWN), "")
        if place:
            args["place"] = place
        return "weather", args

    # ── the car ──
    if question and has(*_NOT_OURS):
        return None
    if (has("przebieg", "liczni") or (has("ile") and has("kilometr") and has("masz", "przejecha")
                                      and not has("przejechali", "przejechałem", "przejechałam"))) \
            and all(w in _ODOMETER for w in words):
        return "car_info", {"topic": "odometer"}
    # The recognizer writes "tam kowałem" and "tu ładowanie".
    if has("tankowa", "kował") and (question or has("spalani")):
        return "car_info", {"topic": "refuel"}
    if has("ile", "jak") and (has("przejechali", "przejechałem", "przejechałam", "spalił")
                              or (has("spal", "trwa", "kilometr") and has("jazd", "jeździ"))):
        return "car_info", {"topic": "trip"}
    if (has("doładowan") or "tu ładowanie" in " ".join(words)) and not has("telefon", "kont", "kart"):
        return "car_info", {"topic": "boost"}
    if has("siln") and has("temperatur", "rozgrzan", "ciepł", "nagrzan", "zimny", "stopni"):
        return "car_info", {"topic": "engine_temp"}
    if has("paliw", "zasięg", "benzyn", "ropy", "bak") and has("ile", "jak", "czy", "starcz", "zasięg"):
        return "car_info", {"topic": "range"}
    if has("spalani", "spala") or (has("pali", "spal") and has("ile")):
        return "car_info", {"topic": "consumption"}
    if has("napięci"):
        return "car_info", {"topic": "voltage"}
    if has("błęd", "błąd") and has("czy", "jaki", "siln", "są", "ile"):
        return "car_info", {"topic": "faults"}
    if has("kiedy", "ile") and has("serwis", "przegląd", "olej", "rozrząd"):
        return "car_info", {"topic": "service"}
    if has("godzin") and has("któr"):
        return "car_info", {"topic": "time"}

    if has(*_DRIVE) and not question:
        place = place_after(words, "do", TO_TOWN) or place_after(words, "na", TO_TOWN)
        # "do domu", "do pracy": no address to look for.
        return ("plan_route", {"destination": place}) \
            if place and not place.startswith(("dom", "prac")) else None

    # ── seats ──
    seat = "passenger" if has("pasaż", "żon", "mąż", "mężo", "dziewczyn", "córc", "synow") or "mama" in words \
        else "both" if has("nam", "fotele", "foteli", "fotelach", "oba", "obu", "obydwa", "wszystki") \
        else "driver"
    level = next((_LEVELS[w] for w in words if w in _LEVELS), None)
    heat = has("grzani", "grzej", "podgrz", "ogrzew", "nagrzej", "brzani", "wrzeni")
    vent = has("chłodzen", "wentyl", "przewiew", "schłódź") or (has("klimatyz") and has("fotel"))
    zone = "vent_back" if has("oparci", "plec") else "vent_cushion" if has("siedzisk") else "vent"
    if (has("fotel") and (question or "stan" in words)) \
            or (question and (heat or vent) and has("włączon", "ustawion")):
        return "car_info", {"topic": "seats"}
    step = 1 if has("zwiększ", "mocniej", "silniej", "podkręć", "podkręci", "podnieś", "więcej") else \
        -1 if has("zmniejsz", "słabiej", "obniż", "przykręć", "mniej") else 0
    # Before the music: "podkręć grzanie".
    if step and (heat or vent) and level is None and not question and "nie" not in words:
        return "seats", {"seat": seat, "function": "heat" if heat else zone, "step": step}

    # ── music: before "zimno mi", "głośniej, jest za cicho" ──
    if has("głośniej", "podkręć", "podkręci", "podgłoś", "zgłoś") or ("nie" in words and has("słysz")) \
            or ("za" in words and has("cicho")):
        return "music", {"action": "louder"}
    if has("ciszej", "ścisz", "przycisz", "ucisz") or ("za" in words and has("głośno")):
        return "music", {"action": "quieter"}
    if has("piosen", "utw", "kawał", "muzyk"):
        if has("następn", "kolejn", "inn", "zmień", "przełącz", "przewiń") or \
                ("nie" in words and has("podoba", "lubi")):
            return "music", {"action": "next"}
        if has("poprzedni", "cofnij", "wróć"):
            return "music", {"action": "previous"}
        if has("zatrzym", "wyłącz", "stop", "pauz"):
            return "music", {"action": "pause"}
        if has("puść", "włącz", "graj", "zagraj", "wznów"):
            return "music", {"action": "play"}

    if question or "nie" in words:
        return None
    if has("wyłącz", "zgaś", "skończ") and (heat or vent or has("fotel")):
        return "seats", {"seat": seat, "level": 0,
                         "function": "heat" if heat else zone if vent else "all"}
    if vent or (not heat and has("gorąc", "duszno", "upał", "parno", "przegrz")):
        return "seats", {"seat": seat, "function": zone, "level": level}
    if heat or has("zimn", "marzn", "zmarz", "chłodno", "lodowat"):
        return "seats", {"seat": seat, "function": "heat", "level": level}
    return None


#: Questions: the free transcript is the better judge ("jaka jest stolica
#: Portugalii" fits "jaka jest pogoda" when only the phrases are known), and
#: only it has the town.
_QUESTIONS = ("weather", "car_info", "route_status")


def decide(words: Any, text: Any) -> Optional[tuple[str, dict]]:
    """Both transcripts of one sentence (worker.py ``final``) → the command.

    An exact phrase wins, unless clearly more was said than the phrase has.
    """
    text = text if isinstance(text, str) else ""
    command = match(words)
    if command and (command[0] in _QUESTIONS or len(text.split()) > len(words) + 2):
        command = None
    return command or understand(text)
