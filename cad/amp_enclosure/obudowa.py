"""Obudowa wzmacniacza TDA7850 (czerwona płytka 65 x 53 mm) z okrągłym radiatorem 90 x 27 mm.

Radiator leży poziomo, żebra pionowo: powietrze wchodzi od dołu między nóżkami, przechodzi przez
żebra i wychodzi górą. Płytka stoi na radiatorze, układ leży plecami na jego środku.

* 10 podstawa       — rama wokół radiatora; radiator stoi na 4 języczkach, przykręcony od spodu,
* 11 nóżki          — 40 mm prześwitu na powietrze i miejsce na wentylator 80 x 80 x 25 (opcja),
* 12 płyta          — pionowa płyta w rowkach podstawy, trzyma płytkę wzmacniacza,
* 13 pokrywa        — nasuwana z góry, z wycięciami na kable i oknem na wtyki audio,
* 14 podkładki      — dystanse 1 i 2 mm do ustawienia płytki.

Układ współrzędnych: środek radiatora = X0 Y0, wierzch radiatora = Z0, +Y to strona elementów
płytki (przód), -X to strona zacisków zasilania. Wszystkie części drukuje się bez podpór.

UWAGA: wymiary płytki i radiatora są odczytane ze zdjęć z linijką (ok. +-1 mm). Otwory są
podłużne, żeby ten błąd dało się wyregulować przy składaniu.

    python obudowa.py                       # STL, STEP i podglądy do out/
    python obudowa.py --set standoff=10     # przeliczenie na inny wymiar
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, fields, replace
from pathlib import Path

from build123d import (Align, Axis, Box, Cylinder, Part, Pos, RectangleRounded, Rot,
                       SlotOverall, export_step, export_stl, extrude)

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
CC = (Align.CENTER, Align.CENTER, Align.MIN)


@dataclass(frozen=True)
class Params:
    # --- radiator (ze zdjęć) ---
    hs_h: float = 27.0          # wysokość
    hs_r: float = 45.0          # promień żeber z zapasem (na zdjęciu ok. 43)
    hs_boss_r: float = 41.0     # kanały wkrętów na 4 grubych ramionach, co 90 stopni
    hs_low_r: float = 45.5      # niższe, zewnętrzne kanały tych samych ramion
    hs_low_h: float = 14.0      # ich wysokość od spodu
    # --- płytka (ze zdjęć) ---
    pcb_w: float = 65.0
    pcb_h: float = 53.0
    pcb_t: float = 1.6
    hole_dx: float = 59.0       # rozstaw otworów w poziomie
    hole_dz: float = 47.0       # rozstaw otworów w pionie
    pcb_z: float = 1.0          # dolna krawędź płytki nad radiatorem
    pcb_y: float = -12.8        # lico płytki; środek układu wypada wtedy na środku radiatora
    standoff: float = 8.0       # od płytki do płyty 12 (dystans mosiężny + podkładki 14)
    # --- obudowa ---
    inner: float = 50.0         # połowa wnętrza
    wall: float = 2.4
    corner_r: float = 8.0
    shelf_t: float = 5.5        # dno podstawy
    hood_h: float = 60.0        # wnętrze pokrywy nad radiatorem
    roof_t: float = 2.4
    plate_t: float = 4.0        # płyta 12
    gap: float = 0.3            # luz pasowania na stronę
    leg_h: float = 40.0
    ring_t: float = 3.0
    fan: float = 80.0
    fan_t: float = 25.0
    fan_pitch: float = 71.5
    pilot_d: float = 2.6        # otwór pod wkręt M3 wkręcany w PETG
    pillar_top: float = 9.0     # słupki podstawy wchodzą tyle w pokrywę
    hood_screw_z: float = 4.5

    @property
    def outer(self) -> float:
        return self.inner + self.wall

    @property
    def z_shelf(self) -> float:
        """Wierzch dna podstawy = spód radiatora."""
        return -self.hs_h

    @property
    def z_base(self) -> float:
        return self.z_shelf - self.shelf_t

    @property
    def plate_y(self) -> float:
        """Przednia ściana płyty 12."""
        return self.pcb_y - self.pcb_t - self.standoff


PILLAR_X = 43.5            # wewnętrzna ściana słupków (musi ominąć żebra radiatora)
PILLAR_FRONT = (24.0, 36.0)
SLOT_CABLE_Y = (-13.0, 9.0)
SLOT_CABLE_H = 18.0
LEG_SCREW = 45.5
FAN_CLEAR = 0.6


def _outline(p: Params, half: float, z0: float, z1: float) -> Part:
    """Kwadrat z zaokrąglonymi rogami, od z0 do z1."""
    r = max(p.corner_r - (p.outer - half), 0.5)
    return Pos(0, 0, z0) * extrude(RectangleRounded(2 * half, 2 * half, r), z1 - z0)


def _box(x0, x1, y0, y1, z0, z1) -> Part:
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=CC)


def _cyl(x, y, z0, z1, d) -> Part:
    return Pos(x, y, z0) * Cylinder(d / 2, z1 - z0, align=CC)


def pillars(p: Params) -> list[tuple[float, float]]:
    """Zakresy Y słupków podstawy: tylny (z rowkiem płyty 12) i przedni."""
    return [(p.plate_y - p.plate_t - 5.0, p.plate_y + 8.0), PILLAR_FRONT]


def hood_screws(p: Params) -> list[tuple[int, float]]:
    """(strona X, y) wkrętów pokrywy; tylne omijają rowek płyty 12."""
    return [(s, y) for s in (-1, 1) for y in (p.plate_y + 4.3, sum(PILLAR_FRONT) / 2)]


# ----------------------------------------------------------------------
def build_base(p: Params) -> Part:
    s = _outline(p, p.outer, p.z_base, 0) - _outline(p, p.inner, p.z_shelf, 1)
    opening = _cyl(0, 0, p.z_base - 1, p.z_shelf + 1, 2 * p.hs_r)
    for k in range(4):     # języczki pod grubymi ramionami radiatora
        opening -= Rot(0, 0, 45 + 90 * k) * _box(p.hs_boss_r - 5, 60, -7, 7, p.z_base - 1, p.z_shelf + 1)
    s -= opening
    inside = _outline(p, p.inner + 0.5, p.z_shelf - 0.5, p.pillar_top)
    for side in (-1, 1):
        for y0, y1 in pillars(p):
            x = sorted((side * PILLAR_X, side * 60))
            s += _box(*x, y0, y1, p.z_shelf - 0.5, p.pillar_top) & inside
    # słupki wystają ponad ścianę podstawy: luz na pokrywę
    s -= _outline(p, 60, 0, 20) - _outline(p, p.inner - p.gap, 0, 20)
    # rowki na nogi płyty 12
    g = p.gap
    s -= _box(-p.inner, p.inner, p.plate_y - p.plate_t - g, p.plate_y + g, p.z_shelf + 6, 20)
    for k in range(4):     # wkręty radiatora od spodu: otwór podłużny i gniazdo na łeb z podkładką
        r = Rot(0, 0, 45 + 90 * k) * Pos(p.hs_boss_r, 0, p.z_base)
        s -= r * Pos(0, 0, -1) * extrude(SlotOverall(8.0, 4.2), 20)
        s -= r * Pos(0, 0, -1) * extrude(SlotOverall(11.5, 7.8), 4.0)
    f = p.fan_pitch / 2
    for sx in (-1, 1):
        for sy in (-1, 1):
            s -= _cyl(sx * LEG_SCREW, sy * LEG_SCREW, p.z_base - 1, p.z_shelf + 1, 3.4)
            s -= _cyl(sx * f, sy * f, p.z_base - 1, p.z_shelf + 1, p.pilot_d)
        for y in (-9.0, 3.0):     # opaska zaciskowa na kable przy każdym wycięciu
            s -= _box(*sorted((sx * 49, sx * 60)), y - 2.5, y + 2.5, -8, -5.5)
    for side, y in hood_screws(p):
        s -= Pos(side * (p.inner + 1), y, p.hood_screw_z) * Rot(0, -90 * side, 0) * Cylinder(
            p.pilot_d / 2, 8.5, align=CC)
    return s


def build_legs(p: Params) -> Part:
    z0, z1 = p.z_base - p.leg_h, p.z_base
    half = p.fan / 2 + FAN_CLEAR
    s = _outline(p, p.outer, z0, z0 + p.ring_t) - _outline(p, 38, z0 - 1, z1)
    block = _outline(p, p.outer, z0, z1)
    for sx in (-1, 1):
        for sy in (-1, 1):
            leg = block & _box(*sorted((sx * half, sx * 60)), *sorted((sy * half, sy * 60)), z0, z1)
            s += leg
            s -= _cyl(sx * LEG_SCREW, sy * LEG_SCREW, z1 - 16, z1 + 1, p.pilot_d)
        ear = _box(*sorted((sx * 45, sx * 57)), -10, 10, z0, z0 + p.ring_t) + _cyl(sx * 57, 0, z0, z0 + p.ring_t, 20)
        s += ear - _outline(p, 38, z0 - 1, z1)
        s -= _cyl(sx * 59.5, 0, z0 - 1, z1, 5.3)
    return s


def build_plate(p: Params) -> Part:
    y1 = p.plate_y
    y0 = y1 - p.plate_t
    w = p.inner - p.gap - 0.2
    s = _box(-w, w, y0, y1, 1.0, p.hood_h - 1.0)
    for sx in (-1, 1):
        s += _box(*sorted((sx * (PILLAR_X + 0.6), sx * w)), y0, y1, p.z_shelf + 6.5, 1.0)
    s -= _box(-24, 24, y0 - 1, y1 + 1, 12, 44)      # okno: powietrze i luty płytki
    zl, zh = p.pcb_z + 3, p.pcb_z + 3 + p.hole_dz
    for sx in (-1, 1):
        x = sx * p.hole_dx / 2
        # dolne: widełki otwarte od dołu; górne: otwór podłużny
        s -= _box(x - 2.3, x + 2.3, y0 - 1, y1 + 1, -1, zl + 2.5)
        s -= Pos(x, y1 + 1, zl + 2.5) * Rot(90, 0, 0) * Cylinder(2.3, p.plate_t + 2, align=CC)
        s -= Pos(x, y1 + 1, zh) * Rot(90, 0, 0) * extrude(Rot(0, 0, 90) * SlotOverall(10.6, 4.6), p.plate_t + 2)
    return s


def build_hood(p: Params) -> Part:
    H = p.hood_h
    s = _outline(p, p.outer, 0, H + p.roof_t) - _outline(p, p.inner, -1, H)
    # prowadnice płyty 12 na ścianach bocznych
    for sx in (-1, 1):
        for y in (p.plate_y + p.gap + 0.8, p.plate_y - p.plate_t - p.gap - 0.8):
            s += _box(*sorted((sx * (p.inner - 3), sx * (p.inner + 0.5))), y - 0.8, y + 0.8, p.pillar_top + 1.5, H + 0.5)
        # kable: wycięcie otwarte od dołu
        s -= _box(*sorted((sx * 45, sx * 60)), *SLOT_CABLE_Y, -1, SLOT_CABLE_H)
        for y in range(-10, 41, 10):     # szczeliny boczne
            s -= _box(*sorted((sx * 45, sx * 60)), y - 3, y + 3, 24, 52)
    for x in range(-30, 31, 10):         # przód i tył
        s -= _box(x - 3, x + 3, -60, -45, 12, 52)
        s -= _box(x - 3, x + 3, 45, 60, 12, 52)
    # okno audio: dwa gniazda jack i dwa białe złącza
    s -= Pos(7, p.pcb_y + 5, H - 1) * extrude(RectangleRounded(50, 15, 3), 10)
    # kratka w dachu: przed płytką i za nią
    for y0, y1 in ((4, 21), (25, 42), (-42, -28)):
        for x in range(-40, 41, 10):
            s -= _box(x - 3, x + 3, y0, y1, H - 1, H + 10)
    for side, y in hood_screws(p):
        s -= Pos(side * 45, y, p.hood_screw_z) * Rot(0, 90 * side, 0) * Cylinder(1.7, 15, align=CC)
    return s


def build_shims(p: Params) -> Part:
    """4 podkładki po 2 mm i 4 po 1 mm, na jednym wydruku."""
    out = []
    for i in range(8):
        h = 2.0 if i < 4 else 1.0
        x, y = (i % 4) * 14 - 21, (i // 4) * 14 - 7
        out.append(_cyl(x, y, 0, h, 8.0) - _cyl(x, y, -1, 5, 3.4))
    return Part(children=out)


# ----------------------------------------------------------------------
# Makiety (podgląd i test kolizji)
# ----------------------------------------------------------------------
def mock_heatsink(p: Params) -> Part:
    s = _cyl(0, 0, -p.hs_h, 0, 29.4)
    for k in range(48):
        s += Rot(0, 0, 7.5 * k) * _box(13, p.hs_r - 0.1, -0.5, 0.5, -p.hs_h, 0)
    for k in range(4):
        a = Rot(0, 0, 45 + 90 * k)
        s += a * _box(13, p.hs_boss_r - 1.3, -1.2, 1.2, -p.hs_h, 0)
        s += a * (_cyl(p.hs_boss_r, 0, -p.hs_h, 0, 5.4) - _cyl(p.hs_boss_r, 0, -p.hs_h - 1, 1, 2.6))
        s += Rot(0, 0, 38.5 + 90 * k) * _cyl(p.hs_low_r, 0, -p.hs_h, -p.hs_h + p.hs_low_h, 5.4)
    return s


def mock_amp(p: Params) -> dict[str, Part]:
    """Płytka z największymi elementami; położenia ze zdjęć."""
    y, z = p.pcb_y, p.pcb_z
    w = p.pcb_w / 2
    pcb = _box(-w, w, y - p.pcb_t, y, z, z + p.pcb_h)
    holes = [(sx * p.hole_dx / 2, z + 3 + dz) for sx in (-1, 1) for dz in (0, p.hole_dz)]

    def ycyl(x, zc, d, y0, y1):
        return Pos(x, y1, zc) * Rot(90, 0, 0) * Cylinder(d / 2, y1 - y0, align=CC)

    for x, zc in holes:
        pcb -= ycyl(x, zc, 3.2, y - 5, y + 5)
    chip = _box(-14.6, 14.6, -7.85, 7.85, 0, 4.6)
    for sx in (-1, 1):
        chip -= _cyl(sx * 12.6, 0, -1, 6, 3.4) + _box(*sorted((sx * 12.6, sx * 16)), -1.7, 1.7, -1, 6)
    black = chip + ycyl(-1, z + 20, 18, y, y + 37) + ycyl(-23.2, z + 6.4, 8, y, y + 14)
    for x in (-2, 13):
        black += _box(x - 6, x + 6, y, y + 6, z + 40, z + 53) + _cyl(x, y + 3.5, z + 53, z + 56.3, 6)
    green = (_box(-w - 0.5, -w + 10, y, y + 14, z + 10, z + 34) + _box(-w - 0.5, -w + 10, y, y + 14, z + 37, z + 49)
             + _box(w - 10, w + 0.5, y, y + 14, z + 10, z + 32))
    white = _box(-13, -8, y, y + 7, z + 43, z + 55) + _box(19, 25, y, y + 7, z + 43, z + 55)
    brass = Part(children=[ycyl(x, zc, 5.5, y - p.pcb_t - p.standoff, y - p.pcb_t) for x, zc in holes])
    return {"plytka": pcb, "czarne": black, "zaciski": green, "zlacza": white, "dystanse": brass}


def mock_fan(p: Params) -> Part:
    z1 = p.z_base
    f = p.fan / 2
    s = _box(-f, f, -f, f, z1 - p.fan_t, z1) - _cyl(0, 0, z1 - p.fan_t - 1, z1 + 1, 76)
    s += _cyl(0, 0, z1 - p.fan_t + 1, z1 - 2, 32)
    for k in range(7):
        s += Rot(0, 0, k * 360 / 7) * Pos(25, 0, z1 - p.fan_t / 2) * Rot(35, 0, 0) * Box(24, 18, 1.5)
    for sx in (-1, 1):
        for sy in (-1, 1):
            s -= _cyl(sx * p.fan_pitch / 2, sy * p.fan_pitch / 2, z1 - 40, z1 + 1, 4.3)
    return s


def build_all(p: Params) -> dict[str, Part]:
    return {"10_podstawa": build_base(p), "11_nozki": build_legs(p), "12_plyta_wzmacniacza": build_plate(p),
            "13_pokrywa": build_hood(p), "14_podkladki": build_shims(p)}


def print_pose(name: str, s: Part) -> Part:
    """Ustawienie na stole: 11 uszami w przód i w tył (z dala od klipsów), 12 płasko, 13 dachem w dół."""
    if name.startswith("11"):
        s = s.rotate(Axis.Z, 90)
    elif name.startswith("12"):
        s = s.rotate(Axis.X, 90)
    elif name.startswith("13"):
        s = s.rotate(Axis.X, 180)
    return Pos(0, 0, -s.bounding_box().min.Z) * s


# ----------------------------------------------------------------------
COL = {"10": (0.30, 0.32, 0.36), "11": (0.35, 0.50, 0.70), "12": (0.88, 0.55, 0.20), "13": (0.25, 0.62, 0.35),
       "14": (0.9, 0.85, 0.3)}
MOCK = {"plytka": (0.78, 0.12, 0.12), "czarne": (0.14, 0.14, 0.16), "zaciski": (0.10, 0.45, 0.28),
        "zlacza": (0.92, 0.92, 0.88), "dystanse": (0.80, 0.62, 0.20)}
ALU, FAN = (0.74, 0.75, 0.78), (0.22, 0.22, 0.25)


def previews(p: Params, parts: dict) -> list[Path]:
    sys.path.insert(0, str(HERE.parents[1]))
    from cad.headunit_mount import preview as V
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)
    amp, hs, fan = mock_amp(p), mock_heatsink(p), mock_fan(p)

    def m(s, rgb, *lab):
        return (*V.mesh_of(s, 0.1), rgb, *lab)

    def up(d, s):
        return Pos(0, 0, d) * s

    base, legs, plate, hood = (parts[k] for k in ("10_podstawa", "11_nozki", "12_plyta_wzmacniacza", "13_pokrywa"))
    iso = (0.55, -1.0, -0.6)
    out = [V.shot([m(up(-75, legs), COL["11"], "11"), m(up(-45, fan), FAN, "wentylator (opcja)"), m(base, COL["10"], "10"),
                   m(up(42, hs), ALU, "radiator"), *[m(up(68, s), MOCK[k]) for k, s in amp.items()],
                   m(up(68, plate), COL["12"], "12"), m(up(125, hood), COL["13"], "13")],
                  pv / "01_rozstrzelona.png", "Kolejność składania", view_dir=iso, px_per_mm=5),
           V.shot([m(legs, COL["11"], "11"), m(fan, FAN), m(base, COL["10"], "10"), m(hs, ALU), m(plate, COL["12"], "12"),
                   *[m(s, MOCK[k]) for k, s in amp.items()]], pv / "02_bez_pokrywy.png",
                  "Bez pokrywy: dostęp śrubokrętem do zacisków od przodu", view_dir=(0.45, -1.0, -0.5), px_per_mm=8),
           V.shot([m(legs, COL["11"], "11"), m(fan, FAN), m(base, COL["10"], "10"), m(hood, COL["13"], "13"),
                   *[m(s, MOCK[k]) for k, s in amp.items()]], pv / "03_zlozona.png",
                  "Złożona obudowa", view_dir=(0.6, -1.0, -0.65), px_per_mm=8)]
    keep = Box(300, 300, 400, align=(Align.MAX, Align.CENTER, Align.CENTER))
    cut = [(legs, COL["11"], "11"), (fan, FAN, "wentylator"), (base, COL["10"], "10"), (hs, ALU, "radiator"),
           (plate, COL["12"], "12"), (hood, COL["13"], "13"), *[(s, MOCK[k]) for k, s in amp.items()]]
    out.append(V.shot([m(s & keep, *r) for s, *r in cut], pv / "04_przekroj.png",
                      "Przekrój przez środek: powietrze idzie od dołu przez żebra do góry", "Y [mm]", "Z [mm]",
                      view_dir=(-1, 0, 0), px_per_mm=8, cut=(0, 0.0)))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", action="append", default=[], metavar="NAZWA=WARTOŚĆ")
    ap.add_argument("--no-preview", action="store_true")
    a = ap.parse_args(argv)
    known = {f.name for f in fields(Params)}
    values = {}
    for item in a.set:
        name, _, val = item.partition("=")
        if name not in known:
            ap.error(f"nieznany parametr {name!r}; dostępne: {', '.join(sorted(known))}")
        values[name] = float(val)
    p = replace(Params(), **values)
    parts = build_all(p)
    OUT.mkdir(parents=True, exist_ok=True)
    for n, s in parts.items():
        export_step(s, str(OUT / f"{n}.step"))
        export_stl(print_pose(n, s), str(OUT / f"{n}.stl"), tolerance=0.03)
        bb = s.bounding_box().size
        print(f"{n}: {bb.X:.1f} x {bb.Y:.1f} x {bb.Z:.1f} mm, {s.volume / 1000:.1f} cm3")
    if not a.no_preview:
        for f in previews(p, parts):
            print(f)


if __name__ == "__main__":
    main()
