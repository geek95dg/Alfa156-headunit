"""Obudowa płytki wzmacniacza TDA7850 i maskownica wentylatora Cooler Master FA09025L12LPB.

Radiator (okrągły, 90 x 27 mm) z oryginalnym wentylatorem zostaje odkryty. Wentylator dmucha w żebra
od spodu, a obudowa zakrywa samą płytkę i jest przykręcona do radiatora od strony układu.

* 15 rama          — leży na radiatorze, przykręcona 4 wkrętami do kanałów w grubych ramionach,
* 16 płyta         — pionowa, wsuwana w rowki ramy; trzyma górę płytki wzmacniacza,
* 17 pokrywa       — nasuwana z góry, z wycięciami na kable i oknem na wtyki audio,
* 18 maskownica    — kratka na wentylator, zatrzaskiwana za uskok 1 mm na jego obwodzie.

Układ współrzędnych: środek radiatora = X0 Y0, wierzch radiatora (strona układu) = Z0, +Y to strona
elementów płytki (przód), -X to strona zacisków zasilania. Wszystkie części drukuje się bez podpór.

UWAGA: wymiary są odczytane ze zdjęć (ok. +-1 mm). Zmierz obrzeże wentylatora przed drukiem 18.

    python obudowa.py                                   # STL, STEP i podglądy do out/
    python obudowa.py --set fan_rim_d=92.5 --set fan_rim_h=4
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, fields, replace
from pathlib import Path

from build123d import (Align, Axis, Box, Cone, Cylinder, Part, Pos, RectangleRounded, Rot,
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
    hs_low_h: float = 14.0      # ich wysokość od strony wentylatora
    # --- płytka (ze zdjęć) ---
    pcb_w: float = 65.0
    pcb_h: float = 53.0
    pcb_t: float = 1.6
    hole_dx: float = 59.0       # rozstaw otworów w poziomie
    hole_dz: float = 47.0       # rozstaw otworów w pionie
    pcb_z: float = 1.0          # dolna krawędź płytki nad radiatorem
    pcb_y: float = -12.8        # lico płytki; środek układu wypada wtedy na środku radiatora
    standoff: float = 6.0       # długość mosiężnych dystansów
    # --- wentylator (ze zdjęć) ---
    fan_rim_d: float = 93.0     # średnica zewnętrzna obrzeża od strony napisu AMD
    fan_rim_h: float = 4.3      # szerokość obrzeża do uskoku 1 mm
    fan_step: float = 1.0       # głębokość uskoku
    fan_h: float = 25.0
    # --- obudowa ---
    in_x: float = 42.0          # połowa wnętrza
    in_y: float = 34.0
    wall: float = 2.4
    corner_r: float = 6.0
    frame_t: float = 4.0
    hood_h: float = 60.0        # wnętrze pokrywy nad radiatorem
    roof_t: float = 2.4
    plate_t: float = 4.0        # płyta 16
    gap: float = 0.3            # luz pasowania na stronę
    pilot_d: float = 2.6        # otwór pod wkręt M3 wkręcany w PETG
    pillar_top: float = 14.0    # słupki ramy wchodzą tyle w pokrywę
    hood_screw_z: float = 9.0
    # --- maskownica ---
    guard_t: float = 2.4        # grubość kratki
    guard_gap: float = 3.0      # odstęp kratki od obrzeża (łopatki i piasta)
    guard_wall: float = 1.6     # grubość ścianki i palców
    guard_fit: float = 0.3      # luz na promieniu
    guard_hook: float = 0.8     # wejście zaczepu za uskok

    @property
    def plate_y(self) -> float:
        """Przednia ściana płyty 16."""
        return self.pcb_y - self.pcb_t - self.standoff


PILLAR_X = 36.0
PILLAR_FRONT = (22.0, 34.0)
SLOT_CABLE_Y = (-13.0, 9.0)
SLOT_CABLE_TOP = 20.0
EAR_Y = 53.0               # otwory montażowe poza obrysem radiatora
N_FINGERS = 6
FINGER_DEG = 12.0          # szerokość palca ok. 10 mm


def _outline(p: Params, grow: float, z0: float, z1: float) -> Part:
    """Prostokąt z zaokrąglonymi rogami: wnętrze powiększone o ``grow``."""
    r = max(p.corner_r - p.wall + grow, 0.5)
    return Pos(0, 0, z0) * extrude(RectangleRounded(2 * (p.in_x + grow), 2 * (p.in_y + grow), r), z1 - z0)


def _box(x0, x1, y0, y1, z0, z1) -> Part:
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=CC)


def _cyl(x, y, z0, z1, d) -> Part:
    return Pos(x, y, z0) * Cylinder(d / 2, z1 - z0, align=CC)


def pillars(p: Params) -> list[tuple[float, float]]:
    """Zakresy Y słupków ramy: tylny (z rowkiem płyty 16) i przedni."""
    return [(p.plate_y - p.plate_t - 4.0, p.plate_y + 6.0), PILLAR_FRONT]


def hood_screws(p: Params) -> list[tuple[int, float]]:
    """(strona X, y) wkrętów pokrywy; tylne omijają rowek płyty 16."""
    return [(s, y) for s in (-1, 1) for y in (p.plate_y + 3.2, sum(PILLAR_FRONT) / 2)]


# ----------------------------------------------------------------------
def build_frame(p: Params) -> Part:
    t = p.frame_t
    s = _outline(p, p.wall, 0, t) - _outline(p, 0, -1, t + 1)
    inside = _outline(p, 0.5, 0, p.pillar_top)
    clear = _outline(p, -p.gap, t, p.pillar_top + 1)      # luz słupków względem pokrywy
    for side in (-1, 1):
        # pas pod kablami, na opaskę zaciskową
        s += _box(*sorted((side * PILLAR_X, side * (p.in_x + 0.5))), p.plate_y - 9, PILLAR_FRONT[1], 0, t) & inside
        for y0, y1 in pillars(p):
            s += _box(*sorted((side * PILLAR_X, side * 60)), y0, y1, t - 0.5, p.pillar_top) & (
                clear + _outline(p, 0, 0, t))
        for sy in (-1, 1):       # narożne języczki pod wkręty radiatora
            c = p.hs_boss_r * 0.7071
            s += _box(*sorted((side * (c - 5.5), side * 43)), *sorted((sy * (c - 4.5), sy * 35)), 0, t) & inside
        ear = _box(-10, 10, *sorted((side * 35, side * (EAR_Y - 0.5))), 0, t) + _cyl(0, side * (EAR_Y - 0.5), 0, t, 20)
        s += ear - _outline(p, 0.5, -1, t + 1)
        s -= _cyl(0, side * EAR_Y, -1, t + 1, 5.3)
        for y in (-7.0, 3.0):    # otwory na opaskę i rowek pod spodem, żeby nie opierała się o żebra
            s -= _box(*sorted((side * 37.5, side * 40)), y - 2.5, y + 2.5, -1, t + 1)
        s -= _box(*sorted((side * 37.5, side * 40)), -7, 3, -1, 2.0)
    g = p.gap
    s -= _box(-p.in_x, p.in_x, p.plate_y - p.plate_t - g, p.plate_y + g, t, 40)
    for k in range(4):
        s -= Rot(0, 0, 45 + 90 * k) * Pos(p.hs_boss_r, 0, -1) * extrude(SlotOverall(6.6, 3.6), 20)
    for side, y in hood_screws(p):
        s -= Pos(side * (p.in_x + 1), y, p.hood_screw_z) * Rot(0, -90 * side, 0) * Cylinder(
            p.pilot_d / 2, 9, align=CC)
    return s


def build_plate(p: Params) -> Part:
    y1 = p.plate_y
    y0 = y1 - p.plate_t
    w = p.in_x - p.gap - 0.2
    s = _box(-w, w, y0, y1, p.frame_t + 0.2, p.hood_h - 0.6)
    s -= _box(-24, 24, y0 - 1, y1 + 1, 12, 44)      # okno: powietrze i luty płytki
    for sx in (-1, 1):      # tylko górne otwory; dół płytki trzyma układ przykręcony do radiatora
        s -= Pos(sx * p.hole_dx / 2, y1 + 1, p.pcb_z + 3 + p.hole_dz) * Rot(90, 0, 0) * extrude(
            Rot(0, 0, 90) * SlotOverall(10.6, 4.6), p.plate_t + 2)
    return s


def build_hood(p: Params) -> Part:
    H, z0 = p.hood_h, p.frame_t
    s = _outline(p, p.wall, z0, H + p.roof_t) - _outline(p, 0, z0 - 1, H)
    for sx in (-1, 1):
        for y in (p.plate_y + p.gap + 0.8, p.plate_y - p.plate_t - p.gap - 0.8):     # prowadnice płyty 16
            s += _box(*sorted((sx * (p.in_x - 3), sx * (p.in_x + 0.5))), y - 0.8, y + 0.8, p.pillar_top + 1.5, H + 0.5)
        s -= _box(*sorted((sx * 38, sx * 60)), *SLOT_CABLE_Y, z0 - 1, SLOT_CABLE_TOP)
        for y in (-10, 0, 10, 20):
            s -= _box(*sorted((sx * 41, sx * 60)), y - 3, y + 3, 26, 52)
    for x in range(-30, 31, 10):
        s -= _box(x - 3, x + 3, -60, -p.in_y + 1, 14, 52)
        s -= _box(x - 3, x + 3, p.in_y - 1, 60, 14, 52)
        for y0, y1 in ((4, 15.5), (18.5, 30)):
            s -= _box(x - 3, x + 3, y0, y1, H - 1, H + 10)
    # okno audio: dwa gniazda jack i dwa białe złącza
    s -= Pos(7, p.pcb_y + 5, H - 1) * extrude(RectangleRounded(50, 15, 3), 10)
    for side, y in hood_screws(p):
        s -= Pos(side * 38, y, p.hood_screw_z) * Rot(0, 90 * side, 0) * Cylinder(1.7, 15, align=CC)
    return s


def _wedge(deg: float, r: float, z0: float, z1: float) -> Part:
    """Wycinek koła o kącie ``deg`` (poniżej 90) wokół osi +X."""
    w = _box(0, r, -r, r, z0, z1)
    w -= Rot(0, 0, deg / 2) * _box(-r, 2 * r, 0, 2 * r, z0 - 1, z1 + 1)
    w -= Rot(0, 0, -deg / 2) * _box(-r, 2 * r, -2 * r, 0, z0 - 1, z1 + 1)
    return w


def build_guard(p: Params) -> Part:
    """Maskownica w pozycji druku: kratka na stole, sprężyste palce z zaczepami do góry.

    Palec zaczyna się już nad kratką (nie przy gnieździe obrzeża). Jest przez to długi i ugina się
    o fan_step bez pęknięcia: odkształcenie ok. 3 %, PETG wytrzymuje ok. 4 %.
    """
    seat = p.guard_t + p.guard_gap
    r = p.fan_rim_d / 2 + p.guard_fit
    ro = r + p.guard_wall
    ri = r - 3.0
    zh = seat + p.fan_rim_h            # tu zaczyna się uskok wentylatora
    tip = p.fan_rim_d / 2 - p.guard_hook     # promień wierzchołka zaczepu
    h = r - tip
    top = zh - 0.3 + 2 * h + 0.6
    s = _cyl(0, 0, 0, top, 2 * ro) - _cyl(0, 0, -1, top + 1, 2 * ri) - _cyl(0, 0, seat, top + 1, 2 * r)
    # zaczep: dolny skos 45 stopni dociska obrzeże (wyrównuje drobny błąd fan_rim_h), górny ułatwia wciskanie
    hook = _cyl(0, 0, zh - 0.3, top, 2 * r + 0.4)
    hook -= Pos(0, 0, zh - 0.3) * Cone(r, tip, h, align=CC)
    hook -= _cyl(0, 0, zh - 0.3 + h, top, 2 * tip)
    hook -= Pos(0, 0, top - h) * Cone(tip, r, h, align=CC)
    for k in range(N_FINGERS):
        a = Rot(0, 0, 30 + k * 360 / N_FINGERS)     # między ramionami kratki
        s -= a * _wedge(FINGER_DEG, 60, p.guard_t, top + 1) & _cyl(0, 0, 0, top + 2, 2 * r)
        s += a * _wedge(FINGER_DEG, 60, 0, top + 1) & hook
        for sy in (-1, 1):
            s -= a * Rot(0, 0, sy * (FINGER_DEG / 2 + 0.6)) * _box(ri - 1, ro + 1, -0.6, 0.6, p.guard_t, top + 1)
    bars = _cyl(0, 0, 0, p.guard_t, 24)
    pitch = (ri - 12) / 4
    for k in range(1, 4):
        rk = 12 + k * pitch
        bars += _cyl(0, 0, 0, p.guard_t, 2 * (rk + 1)) - _cyl(0, 0, -1, 9, 2 * (rk - 1))
    for k in range(6):
        bars += Rot(0, 0, 60 * k) * _box(10, ri + 1, -1.2, 1.2, 0, p.guard_t)
    return s + bars


def guard_in_place(p: Params, s: Part) -> Part:
    """Z pozycji druku na wentylator pod radiatorem (napis AMD do dołu)."""
    return Pos(0, 0, -p.hs_h - p.fan_h - p.guard_t - p.guard_gap) * s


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
    """Wentylator z uskokiem 1 mm na obwodzie; łopatki tylko orientacyjnie."""
    z1 = -p.hs_h
    z0 = z1 - p.fan_h
    r = p.fan_rim_d / 2
    s = _cyl(0, 0, z0, z0 + p.fan_rim_h, 2 * r) + _cyl(0, 0, z0, z1, 2 * (r - p.fan_step))
    s -= _cyl(0, 0, z0 - 1, z1 + 1, 2 * (r - 3))
    s += _cyl(0, 0, z0, z1 - 2, 34)
    for k in range(7):
        s += Rot(0, 0, k * 360 / 7) * Pos(28, 0, z1 - p.fan_h / 2) * Rot(35, 0, 0) * Box(28, 20, 1.5)
    for k in range(4):
        s += Rot(0, 0, 45 + 90 * k) * (_box(r - 3, r + 1.5, -5, 5, z1 - 4, z1) - _cyl(r - 0.5, 0, z1 - 5, z1 + 1, 3))
    return s


def build_all(p: Params) -> dict[str, Part]:
    """Części 15-17 w złożeniu, 18 w pozycji druku."""
    return {"15_rama": build_frame(p), "16_plyta": build_plate(p), "17_pokrywa": build_hood(p),
            "18_maskownica": build_guard(p)}


def print_pose(name: str, s: Part) -> Part:
    """Ustawienie na stole: 16 płasko, 17 dachem w dół."""
    if name.startswith("16"):
        s = s.rotate(Axis.X, 90)
    elif name.startswith("17"):
        s = s.rotate(Axis.X, 180)
    return Pos(0, 0, -s.bounding_box().min.Z) * s


# ----------------------------------------------------------------------
COL = {"15": (0.30, 0.32, 0.36), "16": (0.88, 0.55, 0.20), "17": (0.25, 0.62, 0.35), "18": (0.35, 0.50, 0.70)}
MOCK = {"plytka": (0.78, 0.12, 0.12), "czarne": (0.14, 0.14, 0.16), "zaciski": (0.10, 0.45, 0.28),
        "zlacza": (0.92, 0.92, 0.88), "dystanse": (0.80, 0.62, 0.20)}
ALU, FAN = (0.74, 0.75, 0.78), (0.22, 0.22, 0.25)


def previews(p: Params, parts: dict) -> list[Path]:
    sys.path.insert(0, str(HERE.parents[1]))
    from cad.headunit_mount import preview as V
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)

    def m(s, rgb, *lab):
        return (*V.mesh_of(s, 0.1), rgb, *lab)

    def up(d, mesh):
        return (mesh[0] + [0, 0, d], *mesh[1:])

    frame, plate, hood = m(parts["15_rama"], COL["15"], "15"), m(parts["16_plyta"], COL["16"], "16"), m(
        parts["17_pokrywa"], COL["17"], "17")
    guard = m(guard_in_place(p, parts["18_maskownica"]), COL["18"], "18")
    hs, fan = m(mock_heatsink(p), ALU, "radiator"), m(mock_fan(p), FAN, "wentylator")
    amp = [m(s, MOCK[k]) for k, s in mock_amp(p).items()]
    out = [V.shot([up(-60, guard), up(-30, fan), hs, up(25, frame), *[up(55, a) for a in amp], up(55, plate), up(115, hood)],
                  pv / "01_rozstrzelona.png", "Kolejność składania", view_dir=(0.55, -1.0, -0.6), px_per_mm=5),
           V.shot([guard, fan, hs, frame, plate, *amp], pv / "02_bez_pokrywy.png", "Bez pokrywy",
                  view_dir=(0.45, -1.0, -0.5), px_per_mm=7),
           V.shot([guard, fan, hs, frame, hood, *amp], pv / "03_zlozona.png", "Złożona całość",
                  view_dir=(0.6, -1.0, -0.65), px_per_mm=7),
           V.shot([guard, fan, hs, frame, hood], pv / "04_od_dolu.png", "Maskownica na wentylatorze, widok od dołu",
                  view_dir=(0.45, -0.8, 1.0), px_per_mm=7)]
    # maskownica obrócona o 30 stopni, żeby przekrój przeszedł przez środek palca
    guard_s, fan_s = Rot(0, 0, 30) * guard_in_place(p, parts["18_maskownica"]), mock_fan(p)
    detail = Pos(p.fan_rim_d / 2, 0, -p.hs_h - p.fan_h) * Box(24, 24, 26, align=(Align.CENTER, Align.MAX, Align.CENTER))
    out.append(V.shot([m(guard_s & detail, COL["18"], "18"), m(fan_s & detail, FAN, "wentylator")],
                      pv / "05_zatrzask.png", "Przekrój zatrzasku: zaczep wchodzi za uskok 1 mm", "X [mm]", "Z [mm]",
                      view_dir=(0, -1, 0), px_per_mm=40, margin=2, cut=(1, 0.0)))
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
