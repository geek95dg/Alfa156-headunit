"""What the engine's trouble codes mean, in plain Polish.

The P0xxx codes are the standard ones (SAE J2012, the same in every car); the
names are cut down to what an Alfa 156 1.9 JTD with the EDC15C7 has. P1xxx
codes belong to the manufacturer and we have no list we could trust, so they
are shown without a guess.
"""

from typing import Any

#: code → (what is wrong, what it does and where to look first)
DTC_INFO: dict[str, tuple[str, str]] = {
    "P0100": ("Przepływomierz powietrza: obwód",
              "Słabsze przyspieszenie, dymienie. Sprawdź wtyczkę i sam przepływomierz (MAF)."),
    "P0101": ("Przepływomierz powietrza: zły zakres",
              "Brudny lub zużyty MAF, nieszczelny dolot albo zacięty EGR."),
    "P0102": ("Przepływomierz powietrza: za niski sygnał",
              "Wtyczka, przewód albo zużyty MAF."),
    "P0103": ("Przepływomierz powietrza: za wysoki sygnał", "Zwarcie w przewodzie albo MAF."),
    "P0105": ("Czujnik ciśnienia w dolocie: obwód",
              "Silnik może ograniczyć moc. Wtyczka i czujnik doładowania na kolektorze."),
    "P0106": ("Czujnik ciśnienia w dolocie: zły zakres",
              "Zabrudzony czujnik doładowania albo nieszczelny dolot."),
    "P0107": ("Czujnik ciśnienia w dolocie: za niski sygnał", "Przewód albo czujnik."),
    "P0108": ("Czujnik ciśnienia w dolocie: za wysoki sygnał", "Przewód albo czujnik."),
    "P0110": ("Czujnik temperatury powietrza: obwód", "Mało wpływa na jazdę. Wtyczka, czujnik."),
    "P0112": ("Czujnik temperatury powietrza: za niski sygnał", "Wtyczka, czujnik."),
    "P0113": ("Czujnik temperatury powietrza: za wysoki sygnał", "Wtyczka, czujnik."),
    "P0115": ("Czujnik temperatury płynu: obwód",
              "Gorszy zimny rozruch, wentylator może pracować bez przerwy. Wtyczka, czujnik."),
    "P0116": ("Czujnik temperatury płynu: zły zakres", "Czujnik albo zacięty termostat."),
    "P0117": ("Czujnik temperatury płynu: za niski sygnał", "Zwarcie w przewodzie, czujnik."),
    "P0118": ("Czujnik temperatury płynu: za wysoki sygnał", "Przerwa w przewodzie, czujnik."),
    "P0120": ("Czujnik pedału gazu: obwód", "Możliwy tryb awaryjny. Wtyczka przy pedale, czujnik."),
    "P0180": ("Czujnik temperatury paliwa: obwód", "Wtyczka, czujnik."),
    "P0190": ("Czujnik ciśnienia paliwa na szynie: obwód",
              "Silnik może zgasnąć lub nie zapalić. Wtyczka i czujnik na szynie CR."),
    "P0191": ("Czujnik ciśnienia paliwa na szynie: zły zakres",
              "Czujnik, filtr paliwa, regulator ciśnienia albo pompa."),
    "P0192": ("Czujnik ciśnienia paliwa: za niski sygnał", "Przewód, czujnik."),
    "P0193": ("Czujnik ciśnienia paliwa: za wysoki sygnał", "Przewód, czujnik."),
    "P0200": ("Obwód wtryskiwaczy", "Wtyczki i wiązka wtryskiwaczy."),
    "P0201": ("Wtryskiwacz 1: obwód", "Nierówna praca. Wtyczka, przewód, cewka wtryskiwacza."),
    "P0202": ("Wtryskiwacz 2: obwód", "Nierówna praca. Wtyczka, przewód, cewka wtryskiwacza."),
    "P0203": ("Wtryskiwacz 3: obwód", "Nierówna praca. Wtyczka, przewód, cewka wtryskiwacza."),
    "P0204": ("Wtryskiwacz 4: obwód", "Nierówna praca. Wtyczka, przewód, cewka wtryskiwacza."),
    "P0215": ("Elektrozawór odcięcia paliwa: obwód", "Silnik może nie zapalić. Wtyczka, przewód, zawór."),
    "P0230": ("Przekaźnik pompy paliwa: obwód", "Przekaźnik, bezpiecznik, przewody pompy."),
    "P0234": ("Za wysokie doładowanie",
              "Możliwy tryb awaryjny. Sterowanie turbiną: wężyki podciśnienia, elektrozawór."),
    "P0235": ("Czujnik doładowania: obwód", "Możliwe ograniczenie mocy. Wtyczka, czujnik."),
    "P0243": ("Elektrozawór sterowania turbiną: obwód",
              "Brak mocy. Wtyczka elektrozaworu, przewody, cewka."),
    "P0299": ("Za niskie doładowanie", "Brak mocy. Nieszczelny dolot, wężyki, turbina."),
    "P0335": ("Czujnik położenia wału: obwód",
              "Silnik może zgasnąć i nie zapalić. Wtyczka, czujnik."),
    "P0336": ("Czujnik położenia wału: zły sygnał", "Czujnik, szczelina, koło impulsowe."),
    "P0340": ("Czujnik położenia wałka rozrządu: obwód", "Dłuższy rozruch. Wtyczka, czujnik."),
    "P0341": ("Czujnik wałka rozrządu: zły sygnał",
              "Czujnik albo ustawienie rozrządu. Pojawił się po wymianie paska? Sprawdź rozrząd."),
    "P0380": ("Świece żarowe: obwód", "Trudny zimny rozruch. Przekaźnik świec, świece."),
    "P0400": ("EGR: zły przepływ spalin",
              "Zawór zabrudzony, zacięty albo zaślepiony. Przy zaślepionym EGR kod będzie wracał."),
    "P0401": ("EGR: za mały przepływ spalin",
              "Zawór zabrudzony, zacięty albo zaślepiony. Przy zaślepionym EGR kod będzie wracał."),
    "P0402": ("EGR: za duży przepływ spalin", "Dymienie, słaba moc. Zawór nie domyka się."),
    "P0403": ("EGR: obwód elektrozaworu",
              "Wtyczka, przewód albo cewka. Przy odłączonym EGR kod będzie wracał."),
    "P0404": ("EGR: zły zakres pracy", "Zawór zacięty albo zabrudzony."),
    "P0480": ("Wentylator chłodnicy, bieg 1: obwód", "Pilnuj temperatury. Przekaźnik, wentylator."),
    "P0481": ("Wentylator chłodnicy, bieg 2: obwód", "Pilnuj temperatury. Przekaźnik, wentylator."),
    "P0500": ("Sygnał prędkości pojazdu", "Tempomat może nie działać. Czujnik prędkości, przewód."),
    "P0504": ("Czujnik pedału hamulca: styki się nie zgadzają",
              "Tempomat może nie działać. Włącznik przy pedale hamulca."),
    "P0530": ("Czujnik ciśnienia klimatyzacji: obwód", "Klima może się nie włączać. Czujnik."),
    "P0560": ("Napięcie zasilania sterownika", "Akumulator, alternator, masa sterownika."),
    "P0562": ("Za niskie napięcie", "Akumulator, alternator, masa."),
    "P0563": ("Za wysokie napięcie", "Regulator alternatora."),
    "P0571": ("Włącznik hamulca (tempomat)", "Tempomat może nie działać. Włącznik przy pedale."),
    "P0600": ("Łącze między sterownikami", "Wiązka i wtyczki sterowników."),
    "P0601": ("Pamięć sterownika: zła suma kontrolna",
              "Sterownik albo program w nim (częste po nieudanej zmianie mapy)."),
    "P0606": ("Sterownik silnika: błąd procesora", "Sprawdź zasilanie i masę, potem sterownik."),
}

#: Bits 0-3 of the status (ISO 14230-3): how the signal is wrong
CAUSES = {1: "Sygnał za wysoki", 2: "Sygnał za niski", 4: "Brak sygnału", 8: "Sygnał nielogiczny"}


def describe(code: str, status: int) -> dict[str, Any]:
    """Fields the Service screen adds to a code: ``name``, ``help``, ``cause``
    and ``state``: ``present`` (the fault is there now), ``stored`` (it was),
    ``pending`` (seen, not confirmed yet) or ``""`` (the ECU does not say)."""
    if code in DTC_INFO:
        name, hint = DTC_INFO[code]
    elif code.startswith("P1"):
        name = "Kod producenta (Fiat)"
        hint = "Znaczenie zależy od sterownika. Opis pokaże MES (MultiECUScan)."
    else:
        name, hint = "Kod bez opisu", "Opis pokaże MES (MultiECUScan)."
    return {
        "name": name,
        "help": hint,
        "cause": CAUSES.get(status & 0x0F, ""),
        "state": {0x60: "present", 0x20: "stored", 0x40: "pending"}.get(status & 0x60, ""),
    }
