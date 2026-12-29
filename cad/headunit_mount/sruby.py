"""Mapa śrub: gdzie wchodzi każda śruba, wtopka i nakrętka headunitu -> out/sruby/*.png + SRUBY.pdf.

Położenia liczone są z params.py (te same osie co otwory w parts.py), a tests/test_cad_sruby.py
sprawdza na modelu, że każda śruba przechodzi przez swój otwór i trafia w gwint.

Użycie (z katalogu cad/headunit_mount, w venv z requirements.txt):  python sruby.py [numer strony]
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

try:  # działa i jako pakiet (testy), i jako skrypt
    from . import build as B
    from . import parts as P
    from . import preview as V
    from .params import DEFAULT, Params
except ImportError:  # pragma: no cover
    import build as B
    import parts as P
    import preview as V
    from params import DEFAULT, Params

OUT = Path(__file__).resolve().parent / "out" / "sruby"
PODKLADKA_H = 0.5
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


@dataclass(frozen=True)
class Rodzaj:
    """Pozycja z listy zakupów. ``kind``: sruba / wkret (gwint w plastiku) / wtopka / nakretka / nozka / tulejka / podkladka."""

    opis: str
    kind: str
    d: float                 # średnica gwintu (wtopka: otworu)
    dl: float                # długość pod łbem (nakrętka, wtopka: wysokość)
    head_d: float = 0.0      # nakrętka: rozmiar pod klucz
    head_h: float = 0.0
    kolor: tuple = (0.85, 0.12, 0.10)
    opcja: bool = False


CZERWONY, NIEBIESKI, ZIELONY = (0.88, 0.10, 0.10), (0.05, 0.35, 0.90), (0.0, 0.55, 0.25)
FIOLET, POMARANCZ, ROZ = (0.55, 0.15, 0.75), (0.95, 0.50, 0.0), (0.90, 0.10, 0.55)
ZLOTY, TURKUS = (0.85, 0.65, 0.05), (0.0, 0.60, 0.65)

RODZAJE = {
    "M4x65": Rodzaj("śruba M4×65", "sruba", 4, 65, 7, 4, CZERWONY),
    "M4x16": Rodzaj("śruba M4×16", "sruba", 4, 16, 7, 4, NIEBIESKI),
    "M4x12": Rodzaj("śruba M4×12, niski łeb", "sruba", 4, 12, 7.6, 2.2, ZIELONY),
    "M3x8": Rodzaj("śruba M3×8, czarna", "sruba", 3, 8, 5.7, 1.65, CZERWONY),
    "M3x10": Rodzaj("śruba M3×10", "sruba", 3, 10, 5.7, 1.65, NIEBIESKI),
    "M2.5x20": Rodzaj("śruba M2,5×20", "sruba", 2.5, 20, 4.7, 1.5, FIOLET),
    "podkladka": Rodzaj("podkładka M2,5", "podkladka", 2.7, 0.5, 6, kolor=TURKUS),
    "3x16": Rodzaj("wkręt 3×16", "wkret", 3, 16, 6, 2.4, POMARANCZ),
    "3x10": Rodzaj("wkręt 3×10", "wkret", 3, 10, 5.6, 2.0, ROZ),
    "ucho": Rodzaj("wkręt ramki deski (+5 mm)", "wkret", 3.5, 18, 8, 2.5, FIOLET),
    "wtopka M4": Rodzaj("wtopka M4", "wtopka", 5.6, 8.1, kolor=ZLOTY),
    "wtopka M3": Rodzaj("wtopka M3", "wtopka", 4.0, 5.7, kolor=ZLOTY),
    "DIN985": Rodzaj("nakrętka M4 samokontrująca", "nakretka", 4, 5, 7, kolor=TURKUS),
    "nakretka M4": Rodzaj("nakrętka M4 zwykła", "nakretka", 4, 3.2, 7, kolor=TURKUS),
    "nozka": Rodzaj("gumowa nóżka M4", "nozka", 4, 12, 12, 3, ROZ),
    "tulejka": Rodzaj("tulejka 04 (z druku)", "tulejka", 2.9, 11.85, 6, kolor=ZLOTY),
    "M4x50": Rodzaj("śruba M4×50", "sruba", 4, 50, 7, 4, CZERWONY, True),
    "wtopka M4 01E": Rodzaj("wtopka M4", "wtopka", 5.6, 8.1, kolor=ZLOTY, opcja=True),
    "nakladka": Rodzaj("gumowa nakładka", "nozka", 4, 0, 9, 4, ROZ, True),
}


@dataclass(frozen=True)
class Sztuka:
    """Jedna sztuka w złożeniu: ``at`` = płaszczyzna pod łbem (wtopka/nakrętka: strona, od której
    się ją wkłada), ``into`` = kierunek wkładania wzdłuż osi, np. "+y"."""

    rodzaj: str
    at: tuple[float, float, float]
    into: str

    @property
    def r(self) -> Rodzaj:
        return RODZAJE[self.rodzaj]

    @property
    def dir(self) -> np.ndarray:
        return np.array(AXES[self.into[1]], float) * (1 if self.into[0] == "+" else -1)

    def _cyl(self, d: float, a: float, b: float):
        """Walec na osi śruby od a do b (mm od ``at`` w kierunku wkładania)."""
        s = float(self.dir.sum())
        x, y, z = self.at
        if self.into[1] == "y":
            return P.cyl_y(x, z, d, *sorted((y + s * a, y + s * b)))
        return P.cyl_z(x, y, d, *sorted((z + s * a, z + s * b)))

    def trzpien(self, luz: float = 0.0):
        return self._cyl(self.r.d - luz, 0, self.r.dl)

    def leb(self):
        return self._cyl(self.r.head_d, -self.r.head_h, 0)

    def bryla(self):
        r = self.r
        if r.kind == "wtopka":
            return self._cyl(r.d + 0.4, 0, r.dl) - self._cyl(r.d - 1.4, -1, r.dl + 1)
        if r.kind in ("tulejka", "podkladka"):
            return self._cyl(r.head_d, 0, r.dl) - self._cyl(r.d, -1, r.dl + 1)
        if r.kind == "nakretka":
            x, y, z = self.at
            s = float(self.dir.sum())
            return P.hex_y(x, z, r.head_d, *sorted((y, y + s * r.dl))) - self._cyl(r.d, -1, r.dl + 1)
        return self.leb() + self.trzpien() if r.dl else self.leb()


def sztuki(p: Params = DEFAULT) -> dict[str, list[Sztuka]]:
    """Wszystkie śruby, wtopki i nakrętki w położeniu po złożeniu."""
    u = P.usb_layouts(p)
    claw = [p.claw_axis(s) for s in (-1, 1)]
    hub_y1 = p.side_edge_y + p.claw_hub_l                      # tył piasty łapacza (dociśnięty)
    nut_end = p.claw_seat_y + p.claw_screw_l - p.nylock_proud
    br = [s * p.bracket_hole_spacing / 2 for s in (-1, 1)]
    boss = p.cover_back_y + p.bumper_boss_l
    brace_tip = p.panel_y - p.brace_cap_l
    rows = {
        "M4x65": [((x, p.claw_seat_y, z), "+y") for x, z in claw],
        "DIN985": [((x, y, z), "-y") for x, z in claw for y in (hub_y1, nut_end)],
        "ucho": [((x, -p.flange_t, z), "+y") for x, z in p.ears_top() + p.ears_low()],
        "3x10": [((x + 6.0, p.frame_y0 + 12.0, 0.0), "+z") for x in p.frame_split_xs],
        "wtopka M3": [((x, p.top_screw_y, p.top_band_z1), "-z") for x in p.top_screw_xs]
                     + [((x, p.cover_in_y, p.cover_screw_z), "-y") for x in u["screws"]],
        "wtopka M4": [((s * p.rail_x, p.lock_y, p.rail_z0), "+z") for s in (-1, 1)]
                     + [((s * p.bumper_x, boss, p.bumper_z), "-y") for s in (-1, 1)],
        "nozka": [((s * p.bumper_x, p.bumper_face_y - 3.0, p.bumper_z), "-y") for s in (-1, 1)],
        "M3x8": [((x, p.top_screw_y, p.frame_h), "-z") for x in p.top_screw_xs],
        "M3x10": [((x, p.cover_back_y, p.cover_screw_z), "-y") for x in u["screws"]],
        "tulejka": [((x, p.cover_in_y, z), "-y") for x, z in p.standoffs()],
        # fasolka ma 3.6 mm szerokości, łeb M2.5 tylko 4.7: bez podkładki prawie nie ma oparcia
        "podkladka": [((x, p.cover_back_y + PODKLADKA_H, z), "-y") for x, z in p.standoffs()],
        "M2.5x20": [((x, p.cover_back_y + PODKLADKA_H, z), "-y") for x, z in p.standoffs()],
        "M4x16": [((s * p.rail_x, p.lock_y, 4.0), "+z") for s in (-1, 1)],
        "M4x12": [((x, p.bar_back_y, p.bracket_cz), "+y") for x in br],
        "nakretka M4": [((x, p.carrier_boss_y1, p.bracket_cz), "-y") for x in br],
        "3x16": [((x, p.carrier_screw_y, p.carrier_cbore_h), "+z") for x in u["carrier"]],
        "wtopka M4 01E": [((p.brace_x, p.brace_y1, p.brace_z), "-y")],
        "M4x50": [((p.brace_x, brace_tip - p.brace_screw_l, p.brace_z), "+y")],
        "nakladka": [((p.brace_x, brace_tip, p.brace_z), "-y")],
    }
    return {k: [Sztuka(k, at, into) for at, into in v] for k, v in rows.items()}


def zakupy(p: Params = DEFAULT, opcja: bool = False) -> Counter:
    return Counter({k: len(v) for k, v in sztuki(p).items() if RODZAJE[k].opcja == opcja})


# ----------------------------------------------------------------------
# rysunki
# ----------------------------------------------------------------------
SZARY, JASNY, GRAFIT = (0.62, 0.64, 0.68), (0.80, 0.82, 0.85), (0.42, 0.44, 0.49)
EKRAN = (0.20, 0.23, 0.30)


@dataclass
class Grupa:
    """Sztuki jednego rodzaju na widoku: wysunięte o ``pull`` mm z otworów, z jednym dymkiem."""

    items: list
    pull: float
    text: str
    at: tuple[float, float]          # dymek: ułamek szerokości i wysokości widoku (0,0 = lewy dół)
    wlot: float = 0.0                # o ile mm przed płaszczyzną pod łbem widać otwór (kanał na łeb)
    dy: float = 0.0                  # przesunięcie razem z częścią na rysunku rozsuniętym


@dataclass
class Widok:
    tytul: str
    view: tuple
    czesci: list                     # (bryła, kolor, podpis)
    grupy: list
    margin: float = 10.0
    up: tuple = (0, 0, 1)
    wys: float = 0.0                 # 0 = z proporcji


@dataclass
class Strona:
    plik: str
    tytul: str
    wez: str
    widoki: list
    uwaga: str = ""


def _strony(p: Params) -> list[Strona]:
    e, s = P.ender_set(p), sztuki(p)
    kieszen = [(e[n], (SZARY, JASNY)[i % 2], P.part_tag(n)) for i, n in enumerate(P.WKLADKA_CZ[:4])]
    k01e = (e[P.WKLADKA_CZ[4]], (0.93, 0.93, 0.80), "01E")
    rama = [(e[P.RAMA_L], SZARY, "03A"), (e[P.RAMA_P], GRAFIT, "03B"), (e[P.LISTWA], JASNY, "03C")]
    pokrywa = [(e[n], (JASNY, SZARY, JASNY)[i], P.part_tag(n)) for i, n in enumerate(P.POKRYWA_CZ)]
    lapacze = [(P.build_claw(p, -1), (0.95, 0.70, 0.45), "02L"), (P.build_claw(p, 1), (0.95, 0.70, 0.45), "02P")]
    ekran = (B.mock_screen(p), EKRAN, "ekran")
    nosnik = (P.build_carrier(p), SZARY, "06")
    uchwyt = (B.mock_bracket(p, heads=False), JASNY, "uchwyt")

    def cz(rows, dx=0.0, dy=0.0, dz=0.0):
        return [(P.Pos(dx, dy, dz) * b, c, t) for b, c, t in rows]

    def cut(rows, box):
        out = [(b & box, c, t) for b, c, t in rows]
        return [(b, c, t) for b, c, t in out if b is not None and b.solids()]

    def bez(rows):
        return [(b, c, None) for b, c, _ in rows]

    big = 1000
    tyl_gora, tyl_dol, przod_gora, przod_dol = (0.45, -1, -0.55), (0.45, -1, 0.75), (-0.45, 1, -0.5), (-0.45, 1, 0.8)
    x_claw = p.claw_axis(1)[0]
    x_st, z_st = p.standoffs()[0]
    x_c = P.usb_layouts(p)["carrier"][1]

    def sekcja(x, z0, z1):
        """Prawa połówka (x > x osi śruby), oglądana od środka: kierowca z prawej."""
        return P.box(x, big, -big, big, z0, z1)

    def w_otworze(*keys_x):
        """Śruby na przekroju w położeniu po dokręceniu (całe, nie przecięte)."""
        return [(q.bryla(), q.r.kolor, None) for k, x in keys_x for q in s[k] if abs(q.at[0] - x) < 0.6]

    wm3, wm4 = s["wtopka M3"], s["wtopka M4"]
    return [
        Strona("0_mapa.png", "MAPA: gdzie która śruba", "", [
            Widok("Rama i nośnik panelu, od strony kierowcy", (-0.42, 0.75, -0.5),
                  cz(bez(rama)) + cz(bez([nosnik, uchwyt]), dy=-130), [
                Grupa(s["M3x8"], 28, "krok 5: 3× M3×8", (0.70, 0.93)),
                Grupa(s["3x10"], 30, "krok 1: wkręt\n3×10 od spodu", (0.86, 0.05)),
                Grupa(s["3x16"], 30, "krok 7: 2× wkręt 3×16\nod spodu", (0.50, 0.55), p.carrier_cbore_h),
                Grupa(s["M4x12"], 40, "krok 7: 2× M4×12", (0.24, 0.04), 0, -130)]),
            Widok("Pokrywa w ramie, od tyłu", tyl_gora, bez(rama) + bez(pokrywa), [
                Grupa(s["M2.5x20"], 42, "krok 5: 4× M2,5×20", (0.50, 0.62)),
                Grupa(s["M3x10"], 32, "krok 5: 2× M3×10", (0.42, 0.05)),
                Grupa(s["nozka"], 26, "krok 5: 2× nóżka M4", (0.50, 0.30))]),
            Widok("Kieszeń, od strony kierowcy", (-0.35, 1, -0.3), bez(kieszen) + bez(lapacze), [
                Grupa(s["ucho"], 60, "krok 4: 4× wkręt ramki", (0.50, 0.95), -p.flange_t - p.nose_y),
                Grupa(s["M4x65"], 95, "krok 3: 2× M4×65", (0.44, 0.42), p.claw_seat_y - p.nose_y),
                Grupa(s["M4x16"], 34, "krok 6: 2× M4×16 od dołu", (0.50, 0.04), 4)]),
        ], "Wtopki, nakrętki i tulejki są na rysunkach kroków."),
        Strona("1_rama.png", "KROK 1: sklejenie ramy", "1× wkręt 3×10", [
            Widok("Rama od spodu, licem do Ciebie", przod_dol, rama, [
                Grupa(s["3x10"], 28, "1× wkręt 3×10\nw złącze 03A i 03B", (0.55, 0.06))]),
        ], "Mały otwór nad nim, w górnej ściance, zostaw pusty albo zaszpachluj."),
        Strona("2_wtopki.png", "KROK 2: wtopki (lutownicą)", "5× wtopka M3, 4× wtopka M4", [
            Widok("Pokrywa 05 od tyłu", tyl_gora, pokrywa, [
                Grupa(wm3[:3], 22, "3× wtopka M3\nod góry", (0.60, 0.93)),
                Grupa(wm4[2:], 26, "2× wtopka M4\nw okrągłe tuleje", (0.30, 0.62))]),
            Widok("Ta sama pokrywa od spodu", tyl_dol, pokrywa, [
                Grupa(wm4[:2], 26, "2× wtopka M4\nw dolne końce szyn", (0.42, 0.07))]),
            Widok("Rama 03 od tyłu, dolna półka", tyl_gora, rama, [
                Grupa(wm3[3:], 30, "2× wtopka M3\nw tył półki", (0.40, 0.42))]),
        ], "Najpierw sklej pokrywę 05A+05B+05C. Wtopka ma się skończyć równo z plastikiem."),
        Strona("3_lapacze.png", "KROK 3: haki w kieszeni", "2× M4×65, 4× nakrętka M4 samokontrująca", [
            Widok("Kieszeń od przodu", przod_gora, kieszen + lapacze, [
                Grupa(s["M4x65"], 95, "2× śruba M4×65\nod przodu", (0.30, 0.10), p.claw_seat_y - p.nose_y)]),
            Widok("Kieszeń od tyłu", tyl_gora, kieszen + lapacze, [
                Grupa([s["DIN985"][0], s["DIN985"][2]], 50, "najpierw: po 1 nakrętce\nw sześciokąt haka", (0.30, 0.95)),
                Grupa([s["DIN985"][1], s["DIN985"][3]], 62, "na końcu: po 1 nakrętce\nna koniec śruby", (0.40, 0.03))]),
            Widok("Przekrój przez prawą śrubę (kierowca z prawej)", (1, 0, 0),
                  cut(kieszen + lapacze[1:], sekcja(x_claw, -big, big)) + w_otworze(("M4x65", x_claw), ("DIN985", x_claw)), [
                Grupa([s["DIN985"][2]], 0, "nakrętka w haku", (0.40, 0.92)),
                Grupa([s["DIN985"][3]], 0, "nakrętka na końcu", (0.22, 0.10)),
                Grupa([s["M4x65"][1]], 0, "łeb M4×65\nw głębi kanału", (0.80, 0.10))], 6),
        ], "Kręcisz śrubą w prawo: hak najpierw wychodzi na bok, potem dociąga kieszeń."),
        Strona("4_kieszen_auto.png", "KROK 4: kieszeń do deski", "4× wkręt ramki, o 5 mm dłuższy od oryginalnego", [
            Widok("Kieszeń od przodu", (-0.25, 1, -0.22), kieszen, [
                Grupa(s["ucho"][:2], 60, "2× w górnych rogach", (0.50, 0.95), -p.flange_t - p.nose_y),
                Grupa(s["ucho"][2:], 60, "2× pod otworem", (0.50, 0.05), -p.flange_t - p.nose_y)]),
        ], "Najpierw te 4 wkręty, potem dokręć śruby M4×65 z kroku 3."),
        Strona("5_ekran.png", "KROK 5: ekran i pokrywa do ramy", "3× M3×8, 2× M3×10, 4× M2,5×20 z podkładką, 4× tulejka 04, 2× nóżka M4", [
            Widok("Od góry i z tyłu", tyl_gora, rama + pokrywa, [
                Grupa(s["M3x8"], 24, "3× M3×8\nz góry przez ramę", (0.62, 0.95)),
                Grupa(s["M3x10"], 32, "2× M3×10\nna dole", (0.42, 0.05))]),
            Widok("Od tyłu: ekran", tyl_gora, bez(rama) + pokrywa, [
                Grupa(s["M2.5x20"], 42, "4× M2,5×20 z podkładką\nprzez podłużne otwory", (0.55, 0.95)),
                Grupa(s["podkladka"], 14, "", (0, 0)),
                Grupa(s["nozka"], 26, "2× nóżka M4\nw okrągłe tuleje", (0.24, 0.30))]),
            Widok("Przekrój przez śrubę ekranu (ekran z prawej)", (1, 0, 0),
                  cut(bez(rama) + [(b, c, "05" if i == 2 else None) for i, (b, c, _) in enumerate(pokrywa)] + [ekran],
                      sekcja(x_st if x_st > 0 else -x_st, z_st - 14, z_st + 14))
                  + w_otworze(("M2.5x20", abs(x_st)), ("tulejka", abs(x_st)), ("podkladka", abs(x_st))), [
                Grupa([q for q in s["tulejka"][:2] if q.at[0] > 0], 0, "tulejka 04 między\nekranem a pokrywą", (0.52, 0.10)),
                Grupa([q for q in s["M2.5x20"][:2] if q.at[0] > 0], 0, "M2,5×20", (0.88, 0.85))], 4),
        ], "Nóżki ustaw od razu: guma ma wystawać 15 mm za tył pokrywy. Potem nie ma do nich dojścia."),
        Strona("6_zawieszenie.png", "KROK 6: ekran na kieszeń", "2× M4×16", [
            Widok("Od spodu, po wsunięciu szyn w kieszeń", (-0.55, 1, 0.9), bez(rama) + bez(pokrywa) + kieszen, [
                Grupa(s["M4x16"], 40, "2× M4×16\nod dołu kieszeni", (0.60, 0.05), 4)]),
            Widok("Przekrój przez śrubę (kierowca z prawej)", (1, 0, 0),
                  cut(kieszen[:2] + [pokrywa[2]] + bez(rama), P.box(p.rail_x, big, -big, 25, -8, 62))
                  + w_otworze(("M4x16", p.rail_x), ("wtopka M4", p.rail_x)), [
                Grupa([s["M4x16"][1]], 0, "M4×16 od dołu\nw wtopkę szyny", (0.80, 0.12))], 6),
        ], "Szyny pokrywy wsuwasz z góry, do oporu. Dopiero potem śruby."),
        Strona("7_panel.png", "KROK 7: panel przycisków", "2× M4×12, 2× nakrętka M4, 2× wkręt 3×16", [
            Widok("Na stole: uchwyt do nośnika 06, od przodu", przod_gora,
                  cz([uchwyt], dy=-45) + [nosnik], [
                Grupa(s["M4x12"], 75, "2× M4×12\nniski łeb, od przodu", (0.62, 0.92))]),
            Widok("Nośnik 06 od tyłu", tyl_gora, [nosnik], [
                Grupa(s["nakretka M4"], 28, "2× nakrętka M4\nw sześciokąt", (0.40, 0.10))]),
            Widok("Rama od spodu, po wsunięciu panelu od przodu", przod_dol,
                  rama + [(B.mock_bar(p), (0.30, 0.31, 0.34), "panel")], [
                Grupa(s["3x16"], 32, "2× wkręt 3×16\nod dołu, w głębokie otwory", (0.50, 0.05), p.carrier_cbore_h)]),
            Widok("Przekrój przez wkręt 3×16 (kierowca z prawej)", (1, 0, 0),
                  cut([(rama[1][0], GRAFIT, "03B"), nosnik, (B.mock_bar(p), JASNY, "panel"), (pokrywa[2][0], SZARY, "05")],
                      P.box(x_c, big, -big, big, -4, 48)) + w_otworze(("3x16", x_c)), [
                Grupa([s["3x16"][1]], 0, "wkręt 3×16", (0.52, 0.06))], 4),
        ], "Dokręcaj z wyczuciem: ten wkręt trzyma w samym plastiku."),
        Strona("8_opcja_01E.png", "OPCJA: rozpórka, tylko z częścią 01E", "1× M4×50, 1× wtopka M4, 1× gumowa nakładka", [
            Widok("Kieszeń od tyłu", tyl_gora, bez(kieszen) + [k01e], [
                Grupa(s["wtopka M4 01E"], 28, "1× wtopka M4\nod tyłu", (0.25, 0.10))]),
            Widok("Przekrój przez środek (kierowca z prawej)", (1, 0, 0),
                  cut(bez(kieszen) + [k01e], sekcja(p.brace_x, -big, big))
                  + w_otworze(("M4x50", p.brace_x), ("wtopka M4 01E", p.brace_x), ("nakladka", p.brace_x)), [
                Grupa(s["M4x50"], 0, "M4×50, łeb do kierowcy", (0.40, 0.60)),
                Grupa(s["nakladka"], 0, "gumowa nakładka\nna końcu śruby", (0.20, 0.08))], 6),
        ], "Bez 01E pomijasz całą tę stronę."),
    ]


def _rysuj(ax, w: Widok, px: float) -> None:
    meshes = []
    for b, c, t in w.czesci:
        v, f = V.mesh_of(b)
        meshes.append((v, f, c, t))
    n = len(meshes)
    for g in w.grupy:
        for q in g.items if g.pull else ():
            v, f = V.mesh_of(q.bryla(), 0.1)
            meshes.append((v - q.dir * g.pull + (0, g.dy, 0), f, q.r.kolor, None))
    img, ext, ibuf = V.render(meshes, view_dir=w.view, px_per_mm=px, margin=w.margin)
    _, right, tup = V._basis(w.view)
    ax.imshow(img, extent=ext, interpolation="antialiased")
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2], ext[3])

    def uv(pt):
        return float(pt @ right), float(pt @ tup)

    for u, z, text in V._label_points(meshes[:n], np.where(ibuf < n, ibuf, -1), ext):
        ax.text(u, z, text, fontsize=15, fontweight="bold", ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.2", fc="#fff6c8", ec="black", lw=1, alpha=0.95))
    for g in w.grupy:
        if not g.text:               # drobnica przy śrubie: sama bryła, bez dymka
            continue
        kolor = g.items[0].r.kolor
        ciemny = tuple(0.75 * k for k in kolor)
        bx, bz = ext[0] + g.at[0] * (ext[1] - ext[0]), ext[2] + g.at[1] * (ext[3] - ext[2])
        for q in g.items:
            hole = np.array(q.at) + (0, g.dy, 0)
            cel = -q.r.head_h / 2 if not g.pull and q.r.kind in ("sruba", "wkret") else q.r.dl / 2
            srodek = hole + q.dir * (cel - g.pull)
            if g.pull:
                a, b = uv(hole + q.dir * (q.r.dl - g.pull)), uv(hole - q.dir * g.wlot)
                ax.plot([a[0], b[0]], [a[1], b[1]], color="white", lw=5, solid_capstyle="round")
                ax.plot([a[0], b[0]], [a[1], b[1]], color=ciemny, lw=2.5, ls=(0, (3, 1.5)))
                ax.plot(*b, "o", ms=17, mfc="none", mec="white", mew=6)
                ax.plot(*b, "o", ms=17, mfc="none", mec=ciemny, mew=3)
            ax.annotate("", uv(srodek), (bx, bz), arrowprops=dict(arrowstyle="-", color="black", lw=1.6))
        ax.text(bx, bz, g.text, fontsize=19, fontweight="bold", ha="center", va="center", color="white",
                bbox=dict(boxstyle="round,pad=0.35", fc=ciemny, ec="white", lw=2))
    ax.set_title(w.tytul, fontsize=20, loc="left", pad=10)
    ax.axis("off")


def rysuj(strona: Strona, szer: float = 10.8, dpi: int = 130):
    """Jedna strona: tytuł, co wziąć, widoki jeden pod drugim (układ pionowy, pod telefon)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    wys = []
    for w in strona.widoki:
        _, right, tup = V._basis(w.view)
        pts = [V.mesh_of(b, 1.0)[0] for b, _, _ in w.czesci]
        pts += [V.mesh_of(q.bryla(), 1.0)[0] - q.dir * g.pull + (0, g.dy, 0) for g in w.grupy for q in g.items]
        a = np.vstack(pts)
        du, dw = np.ptp(a @ right) + 2 * w.margin, np.ptp(a @ tup) + 2 * w.margin
        wys.append((du, (szer - 0.4) * dw / du))
    head, tail, gap = (1.5 if strona.wez else 0.95), 1.0, 0.75
    H = head + tail + sum(h + gap for _, h in wys)
    fig = plt.figure(figsize=(szer, H), dpi=dpi, facecolor="white")
    fig.text(0.02, 1 - 0.55 / H, strona.tytul, fontsize=29, fontweight="bold", va="center")
    fig.text(0.02, 1 - 1.15 / H, "Weź: " + strona.wez if strona.wez else "", fontsize=18, va="center", color="#8a1010", fontweight="bold")
    y = H - head
    for w, (du, h) in zip(strona.widoki, wys):
        y -= gap - 0.1
        ax = fig.add_axes((0.2 / szer, (y - h) / H, (szer - 0.4) / szer, h / H))
        _rysuj(ax, w, (szer - 0.4) * dpi / du)
        y -= h + 0.1
    import textwrap
    fig.text(0.02, 0.5 / H, "\n".join(textwrap.wrap(strona.uwaga, 74)), fontsize=18, va="center")
    return fig


def main(argv=None) -> None:
    from matplotlib.backends.backend_pdf import PdfPages
    import matplotlib.pyplot as plt
    from PIL import Image

    argv = sys.argv[1:] if argv is None else argv
    OUT.mkdir(parents=True, exist_ok=True)
    strony = _strony(DEFAULT)
    pdf = None if argv else PdfPages(OUT / "SRUBY.pdf", metadata={"CreationDate": None})
    for st in strony:
        if argv and st.plik[0] not in argv:
            continue
        fig = rysuj(st)
        fig.savefig(OUT / st.plik)
        Image.open(OUT / st.plik).convert("RGB").quantize(200).save(OUT / st.plik)
        if pdf:
            pdf.savefig(fig)
        plt.close(fig)
        print(st.plik)
    if pdf:
        pdf.close()


if __name__ == "__main__":
    main()
