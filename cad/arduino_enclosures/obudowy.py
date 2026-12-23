"""Obudowy na płytki Arduino: Pro Micro (ATmega32U4) i Nano V3 (ATmega328PB).

Obie obudowy powstają z tego samego modelu, różnią się wymiarami płytki i miejscem chwytu:

* podstawa — płytka leży 12 mm nad dnem (luz na lutowane przewody), przodem wsunięta pod dwa
  zaczepy przy gnieździe USB; z tyłu otwór na przewody i mostek na opaskę zaciskową,
* docisk   — przesuwny ogranicznik za płytką, na jedną śrubę M3; klony różnią się długością,
* pokrywa  — na 4 śruby M3, języczek zamyka od góry otwór na przewody.

Zaczepy i docisk chwytają płytkę tam, gdzie nie ma pól lutowniczych.

Układ współrzędnych: przednia krawędź płytki (od USB) = X0, oś płytki = Y0, spód obudowy = Z0.
Wszystkie części drukuje się bez podpór.

    python obudowy.py        # STL, STEP i podglądy do out/
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from build123d import (Align, Axis, Box, Cylinder, Part, Pos, RectangleRounded, Rot, SlotOverall,
                       Text, export_step, export_stl, extrude)

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
CC = (Align.CENTER, Align.CENTER, Align.MIN)


@dataclass(frozen=True)
class Params:
    # --- płytka ---
    key: str                    # człon nazw plików
    num: int                    # numer pierwszej części
    label: str                  # napis na pokrywie
    len_min: float              # najkrótsza i najdłuższa płytka, którą złapie docisk
    len_max: float
    pcb_len: float              # długość typowa (makieta)
    pins: int                   # pól lutowniczych w rzędzie
    pin_rear: float             # od tylnej krawędzi do ostatniego pola
    rear_grip: tuple[float, float]   # |y| chwytu docisku; poza polami lutowniczymi
    pcb_w: float = 18.0
    pcb_t: float = 1.6
    # --- luzy ---
    under: float = 12.0         # pod płytką: luty i przewody albo wlutowane goldpiny (8,6 mm)
    over: float = 10.5          # nad płytką
    side: float = 9.0           # z boku płytki, na przewody
    # --- obudowa ---
    wall: float = 2.4
    floor: float = 2.4
    roof: float = 2.4
    corner_r: float = 4.0
    post: float = 6.5           # słupki śrub pokrywy
    pilot_d: float = 2.6        # otwór pod wkręt M3 wkręcany w PETG
    gap: float = 0.3
    ledge: float = 1.6          # podparcie płytki od spodu
    lip: float = 1.2            # zachodzenie zaczepu na płytkę
    usb_w: float = 14.0         # okno na wtyk USB razem z jego obudową
    usb_h: float = 10.0
    cable_w: float = 14.0       # otwór na przewody
    cable_h: float = 9.0
    rail_h: float = 4.0         # prowadnica docisku nad dnem
    foot_w: float = 8.5         # prowadnica musi zmieścić się między rzędami goldpinów
    foot_t: float = 3.0
    stop_t: float = 3.0         # grubość pionowej ścianki docisku

    @property
    def half_w(self) -> float:
        return self.pcb_w / 2 + self.side

    @property
    def z_pcb(self) -> float:
        return self.floor + self.under

    @property
    def z_top(self) -> float:
        """Wierzch ścian podstawy = spód pokrywy."""
        return self.z_pcb + self.pcb_t + self.over

    @property
    def travel(self) -> float:
        return self.len_max - self.len_min

    @property
    def foot_len(self) -> float:
        return self.stop_t + self.travel + 3.4 + 4.5

    @property
    def screw_x(self) -> float:
        """Śruba docisku; przy najdłuższej płytce jest na początku rowka."""
        return self.len_max + self.stop_t + 2.5 + 1.7

    @property
    def saddle_x(self) -> float:
        return self.len_max + self.foot_len + 1.0

    @property
    def x_in(self) -> float:
        """Wewnętrzna strona tylnej ściany."""
        return self.saddle_x + 6.0 + 2.0

    @property
    def z_cable(self) -> float:
        return self.floor + 5.0


# Pro Micro: pola przy samej tylnej krawędzi, więc docisk trzyma środek płytki.
# Nano: z tyłu pośrodku jest złącze ICSP, więc docisk trzyma wolne rogi z otworami.
BOARDS = (
    # Długość 35,6 mm odczytana ze zdjęcia z oferty: 12 pól co 2,54 mm to 27,94 mm.
    Params("32u4", 20, "32U4", 32.5, 38.5, 35.6, 12, 1.3, (0.0, 5.0)),
    Params("328pb", 30, "328PB", 42.5, 46.5, 43.2, 15, 3.8, (5.4, 9.0)),
)


def _box(x0, x1, y0, y1, z0, z1) -> Part:
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=CC)


def _cyl(x, y, z0, z1, d) -> Part:
    return Pos(x, y, z0) * Cylinder(d / 2, z1 - z0, align=CC)


def _outline(p: Params, inset: float, z0: float, z1: float) -> Part:
    """Zaokrąglony obrys obudowy zmniejszony o inset, od z0 do z1."""
    x0, x1 = -p.wall + inset, p.x_in + p.wall - inset
    w = 2 * (p.half_w + p.wall - inset)
    return Pos((x0 + x1) / 2, 0, z0) * extrude(
        RectangleRounded(x1 - x0, w, max(p.corner_r - inset, 0.5)), z1 - z0)


def lid_screws(p: Params) -> list[tuple[float, float]]:
    d = p.post / 2 - 0.25
    return [(x, sy * (p.half_w - d)) for x in (d, p.x_in - d) for sy in (-1, 1)]


# ----------------------------------------------------------------------
def build_base(p: Params) -> Part:
    s = _outline(p, 0, 0, p.z_top) - _outline(p, p.wall, p.floor, p.z_top + 1)
    inside = _outline(p, p.wall - 0.5, p.floor - 0.5, p.z_top)
    for x, y in lid_screws(p):
        h = p.post / 2 + 0.5
        s += _box(x - h, x + h, y - h, y + h, p.floor - 0.5, p.z_top) & inside
    # zaczepy przy USB: podparcie, bok i daszek nad rogiem płytki
    edge = p.pcb_w / 2 + 0.25
    z_groove = p.z_pcb + p.pcb_t + p.gap
    for sy in (-1, 1):
        s += _box(-0.5, p.ledge, *sorted((sy * 5.8, sy * 12.0)), p.floor - 0.5, z_groove + 2.0)
        s -= _box(0, p.ledge + 1, *sorted((sy * 5.0, sy * edge)), p.z_pcb, z_groove)
        s -= _box(p.lip, p.ledge + 1, *sorted((sy * 5.0, sy * edge)), p.z_pcb, z_groove + 3)
    # okno USB tylko przez ścianę, nie przez zaczepy
    zc = p.z_pcb + p.pcb_t + 1.6
    s -= _box(-p.wall - 1, 0, -p.usb_w / 2, p.usb_w / 2, zc - p.usb_h / 2, zc + p.usb_h / 2)
    # prowadnica docisku: podest i dwa boczne żeberka
    x0, x1 = p.len_min - 0.5, p.saddle_x - 0.5
    r = p.foot_w / 2 + p.gap
    s += _box(x0, x1, -r - 1.8, r + 1.8, p.floor - 0.5, p.floor + p.rail_h)
    # żeberka dopiero za ścianką docisku, żeby mogła sięgać do samego podestu (druk bez podpór)
    for sy in (-1, 1):
        s += _box(p.len_max + p.stop_t + 0.5, x1, *sorted((sy * r, sy * (r + 1.8))),
                  p.floor + p.rail_h - 0.5, p.floor + p.rail_h + 2.0)
    s -= _cyl(p.screw_x, 0, 0.8, 20, p.pilot_d)
    # mostek na opaskę zaciskową i otwór na przewody na tej samej wysokości
    c = p.cable_w / 2
    s += _box(p.saddle_x, p.saddle_x + 6, -c, c, p.floor - 0.5, p.z_cable)
    s -= _box(p.saddle_x + 1, p.saddle_x + 5, -c - 1, c + 1, p.floor, p.floor + 2.4)
    s -= _box(p.x_in - 0.5, p.x_in + 10, -c, c, p.z_cable, p.z_top + 1)
    # uszy do przykręcenia
    xm = (p.x_in) / 2
    for sy in (-1, 1):
        y = sy * (p.half_w + p.wall + 6.0)
        ear = _box(xm - 7, xm + 7, *sorted((sy * (p.half_w + 0.5), y)), 0, 3) + _cyl(xm, y, 0, 3, 14)
        s += ear - _outline(p, p.wall, -1, 5)
        s -= _cyl(xm, y, -1, 5, 4.5)
    for x, y in lid_screws(p):
        s -= _cyl(x, y, p.z_top - 12, p.z_top + 1, p.pilot_d)
    return s


def build_stop(p: Params, pcb_len: float | None = None) -> Part:
    """Docisk ustawiony przy tylnej krawędzi płytki o długości pcb_len."""
    e = p.pcb_len if pcb_len is None else pcb_len
    z0 = p.floor + p.rail_h
    zg = p.z_pcb + p.pcb_t + p.gap
    f = p.foot_w / 2
    s = _box(e, e + p.foot_len, -f, f, z0, z0 + p.foot_t)
    slot0 = e + p.stop_t + 2.5
    s -= Pos(slot0 + (p.travel + 3.4) / 2, 0, z0 - 1) * extrude(SlotOverall(p.travel + 3.4, 3.4), 10)
    # ścianka oporowa na całą szerokość płytki
    cheek = p.pcb_w / 2 + 0.5
    s += _box(e, e + p.stop_t, -cheek - 1.6, cheek + 1.6, z0, zg + 1.8)
    for sy in (-1, 1):          # policzki prowadzą płytkę na boki
        s += _box(e - 1.0, e + 0.5, *sorted((sy * cheek, sy * (cheek + 1.6))), z0, zg + 1.8)
        a, b = p.rear_grip
        y = sorted((sy * a, sy * b))
        s += _box(e - p.ledge, e + 0.5, *y, z0, p.z_pcb)          # podparcie
        s += _box(e - 1.0, e + 0.5, *y, zg, zg + 1.8)             # daszek
    return s


def build_lid(p: Params) -> Part:
    z = p.z_top
    s = _outline(p, 0, z, z + p.roof)
    rim = _outline(p, p.wall + p.gap, z - 2.0, z + 0.5) - _outline(p, p.wall + p.gap + 1.6, z - 3, z + 0.5)
    for x, y in lid_screws(p):
        h = p.post / 2 + 0.5 + p.gap
        rim -= _box(x - h, x + h, y - h, y + h, z - 3, z)
    s += rim
    c = p.cable_w / 2 - p.gap
    s += _box(p.x_in + 0.1, p.x_in + p.wall, -c, c, p.z_cable + p.cable_h, z + 0.5)
    s += _box(p.x_in - 1.9, p.x_in + 0.5, -c, c, p.z_cable + p.cable_h + 2, z + 0.5)
    for x, y in lid_screws(p):
        s -= _cyl(x, y, z - 5, z + 10, 3.4)
    for k in range(5):           # szczeliny: widać diody, uchodzi ciepło
        x = 9 + k * 5.0
        s -= _box(x - 1.25, x + 1.25, -8, 8, z - 5, z + 10)
    xt = (34.0 + p.x_in) / 2
    s -= Pos(xt, 0, z + p.roof - 0.6) * extrude(Rot(0, 0, 90) * Text(p.label, 8.0), 2)
    return s


# ----------------------------------------------------------------------
def mock_board(p: Params, pcb_len: float | None = None) -> dict[str, Part]:
    """Płytka z gniazdem USB, układem i przewodami lutowanymi do obu rzędów pól."""
    n = p.pcb_len if pcb_len is None else pcb_len
    w, z = p.pcb_w / 2, p.z_pcb
    zt = z + p.pcb_t
    pcb = _box(0, n, -w, w, z, zt)
    usb = _box(-2.0, 6, -4.4, 4.4, zt, zt + 3.9)
    chip = _box(15, 22, -3.5, 3.5, zt, zt + 1.2)
    if p.key == "328pb":         # złącze ICSP z tyłu i układ USB od spodu
        chip += _box(n - 6.3, n - 1.3, -3.8, 3.8, zt, zt + 8.8)
        chip += _box(8, 18, -3, 3, z - 1.9, z)
    joints, wires, pins = [], [], []
    for i in range(p.pins):
        x = n - p.pin_rear - 2.54 * i
        for sy in (-1, 1):
            joints.append(_cyl(x, sy * 7.62, z - 1.5, zt + 1.5, 1.8))
            wires.append(_cyl(x, sy * 7.62, z - 6, z - 1.5, 1.6))
            pins += [_box(x - 1.27, x + 1.27, *sorted((sy * 6.35, sy * 8.89)), z - 2.54, z),
                     _cyl(x, sy * 7.62, z - 8.6, z - 2.54, 0.9)]
    return {"plytka": pcb, "usb": usb, "uklad": chip, "luty": Part(children=joints), "przewody": Part(children=wires),
            "goldpiny": Part(children=pins)}


def names(p: Params) -> tuple[str, str]:
    return f"{p.num}_{p.key}_podstawa", f"{p.num + 1}_{p.key}_pokrywa_docisk"


def print_parts(p: Params) -> dict[str, Part]:
    """Części w położeniu na stole: podstawa dnem w dół; pokrywa licem w dół, a obok niej docisk."""
    base = build_base(p)
    lid = build_lid(p).rotate(Axis.X, 180)
    lid = Pos(0, 0, -lid.bounding_box().min.Z) * lid
    stop = build_stop(p).rotate(Axis.Z, 90)
    b, lb = stop.bounding_box(), lid.bounding_box()
    stop = Pos(lb.center().X - b.center().X, lb.max.Y + 14 - b.min.Y, -b.min.Z) * stop
    a, c = names(p)
    return {a: base, c: Part(children=[lid, stop])}


# ----------------------------------------------------------------------
COL = {"20": (0.30, 0.45, 0.68), "21": (0.45, 0.62, 0.85), "30": (0.24, 0.52, 0.36), "31": (0.45, 0.72, 0.52)}
STOP_COL = (0.90, 0.55, 0.20)
MOCK = {"plytka": (0.10, 0.22, 0.50), "usb": (0.78, 0.79, 0.82), "uklad": (0.13, 0.13, 0.15),
        "luty": (0.82, 0.82, 0.78), "przewody": (0.80, 0.15, 0.12)}


def previews(p: Params) -> list[Path]:
    sys.path.insert(0, str(HERE.parents[1]))
    from cad.headunit_mount import preview as V
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)
    base, stop, lid, board = build_base(p), build_stop(p), build_lid(p), mock_board(p)
    del board["goldpiny"]       # na podglądach przewody wlutowane wprost w płytkę
    cb, cl = COL[str(p.num)], COL[str(p.num + 1)]

    def m(s, rgb, *lab, dz=0.0):
        return (*V.mesh_of(Pos(0, 0, dz) * s, 0.1), rgb, *lab)

    iso = (0.75, 1.0, -0.95)
    keep = Box(400, 400, 400, align=(Align.CENTER, Align.MIN, Align.CENTER))
    return [
        V.shot([m(base, cb, "podstawa"), m(stop, STOP_COL, "docisk", dz=22),
                *[m(s, MOCK[k], dz=22) for k, s in board.items()], m(lid, cl, "pokrywa", dz=48)],
               pv / f"{p.key}_1_rozstrzelona.png", f"{p.label}: kolejność składania", view_dir=iso, px_per_mm=12),
        V.shot([m(base, cb), m(stop, STOP_COL), *[m(s, MOCK[k]) for k, s in board.items()]],
               pv / f"{p.key}_2_bez_pokrywy.png", f"{p.label}: bez pokrywy", view_dir=iso, px_per_mm=12),
        V.shot([m(base, cb), m(lid, cl), *[m(s, MOCK[k]) for k, s in board.items()]],
               pv / f"{p.key}_3_zlozona.png", f"{p.label}: złożona, od strony przewodów",
               view_dir=(-0.8, 1.0, -0.8), px_per_mm=12),
        V.shot([m(s & keep, c) for s, c in [(base, cb), (stop, STOP_COL), (lid, cl),
                                            *[(s, MOCK[k]) for k, s in board.items()]]],
               pv / f"{p.key}_4_przekroj.png", f"{p.label}: przekrój, USB z lewej, przewody z prawej",
               "X [mm]", "Z [mm]", view_dir=(0, 1, 0), px_per_mm=12)]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for p in BOARDS:
        for n, s in print_parts(p).items():
            export_step(s, str(OUT / f"{n}.step"))
            export_stl(s, str(OUT / f"{n}.stl"), tolerance=0.03)
            b = s.bounding_box().size
            print(f"{n}: {b.X:.1f} x {b.Y:.1f} x {b.Z:.1f} mm, {s.volume / 1000:.1f} cm3")
        for f in previews(p):
            print(f)


if __name__ == "__main__":
    main()
