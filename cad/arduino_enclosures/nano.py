"""Mała obudowa na Nano V3 (ATmega328PB): dwie połówki, środek zalewany klejem na gorąco.

Z zewnątrz 50 x 21 x 20 mm. Podział wypada w połowie gniazda USB i otworu na przewody, więc
płytkę z przylutowanymi czujnikami wkłada się z góry, bez przeciągania kabli.

* dół  — cztery podpórki pod rogami płytki, 7 mm wolnego miejsca pod nią,
* góra — cztery słupki nad rogami: trzymają płytkę i ustawiają górę względem dołu.

Obie połówki drukują się naraz, obok siebie, bez podpór (góra dachem w dół).
Układ współrzędnych: przednia krawędź płytki (od USB) = X0, oś płytki = Y0, spód obudowy = Z0.

    python nano.py        # STL, STEP i podglądy do out/
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from build123d import Axis, Box, Part, Pos, RectangleRounded, export_step, export_stl, extrude

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from cad.arduino_enclosures.obudowy import CC, OUT, _box, _cyl  # noqa: E402

NAME = "30_328pb_obudowa"


@dataclass(frozen=True)
class Params:
    # --- płytka (typowe Nano, niezmierzone) ---
    pcb_w: float = 18.0
    pcb_t: float = 1.6
    pcb_len: float = 43.2
    len_min: float = 42.5
    len_max: float = 45.0
    pins: int = 15
    # --- obudowa ---
    length: float = 50.0
    height: float = 20.0
    inner_w: float = 18.6       # płytka 18 mm + 0,3 mm luzu na stronę
    wall: float = 1.2           # 3 ścieżki dyszy 0,4
    corner_r: float = 1.5
    under: float = 7.0          # pod płytką: przewody, rezystor, układ USB
    ledge: float = 2.0
    ledge_rear_x: float = 41.3  # za ostatnim polem lutowniczym najdłuższej płytki
    grip_y: float = 5.6         # podpórki i słupki tylko przy rogach, od tego |y| na zewnątrz
    post_gap: float = 0.3       # luz słupka nad płytką
    slide: float = 0.15         # luz słupka od ściany dołu
    usb_w: float = 10.0
    usb_h: float = 4.4
    cable_w: float = 10.4
    cable_h: float = 8.0

    @property
    def outer_w(self) -> float:
        return self.inner_w + 2 * self.wall

    @property
    def x_in(self) -> float:
        """Wewnętrzna strona tylnej ściany."""
        return self.length - 2 * self.wall

    @property
    def z_pcb(self) -> float:
        return self.wall + self.under

    @property
    def z_split(self) -> float:
        """Podział na dół i górę: środek gniazda USB."""
        return self.z_pcb + self.pcb_t + 1.6


def _shell(p: Params, z0: float, z1: float) -> Part:
    """Zamknięte pudełko z dnem i dachem, przycięte do z0..z1, z oknem USB i otworem na przewody."""
    xc = p.length / 2 - p.wall
    s = Pos(xc, 0, 0) * extrude(RectangleRounded(p.length, p.outer_w, p.corner_r), p.height)
    s -= _box(0, p.x_in, -p.inner_w / 2, p.inner_w / 2, p.wall, p.height - p.wall)
    u, c = p.usb_h / 2, p.cable_h / 2
    s -= _box(-5, 0, -p.usb_w / 2, p.usb_w / 2, p.z_split - u, p.z_split + u)
    s -= _box(p.x_in, p.x_in + 5, -p.cable_w / 2, p.cable_w / 2, p.z_split - c, p.z_split + c)
    return s & _box(-10, 100, -50, 50, z0, z1)


def _corners(p: Params):
    """(strona, x0, x1) czterech miejsc przy rogach płytki, poza polami lutowniczymi."""
    return [(sy, *x) for sy in (-1, 1) for x in ((0.0, p.ledge), (p.ledge_rear_x, p.x_in))]


def build_bottom(p: Params) -> Part:
    s = _shell(p, 0, p.z_split)
    for sy, x0, x1 in _corners(p):
        front = x0 < 5
        s += _box(-0.3 if front else x0, x1 if front else p.x_in + 0.3,
                  *sorted((sy * p.grip_y, sy * (p.inner_w / 2 + 0.3))), p.wall - 0.3, p.z_pcb)
    return s


def build_top(p: Params) -> Part:
    s = _shell(p, p.z_split, p.height)
    z0, w = p.z_pcb + p.pcb_t + p.post_gap, p.inner_w / 2
    for sy, x0, x1 in _corners(p):
        x0, x1 = max(x0, p.slide), min(x1, p.x_in - p.slide)
        s += _box(x0, x1, *sorted((sy * p.grip_y, sy * (w - p.slide))), z0, p.height - p.wall + 0.3)
        # powyżej podziału słupek zrasta się ze ścianami
        front = x0 < 5
        s += _box(-0.3 if front else x0, x1 if front else p.x_in + 0.3,
                  *sorted((sy * p.grip_y, sy * (w + 0.3))), p.z_split, p.height - p.wall + 0.3)
    return s


# ----------------------------------------------------------------------
def mock_board(p: Params, pcb_len: float | None = None) -> dict[str, Part]:
    """Polutowane Nano: USB-C, złącze ICSP, luty, 7 żył do czujników i rezystor 4,7 kΩ pod płytką."""
    n = p.pcb_len if pcb_len is None else pcb_len
    w, z = p.pcb_w / 2, p.z_pcb
    zt = z + p.pcb_t
    x0 = (n - 2.54 * (p.pins - 1)) / 2
    pads = [(x0 + 2.54 * i, sy * 7.62) for i in range(p.pins) for sy in (-1, 1)]
    icsp = _box(n - 6.3, n - 1.3, -3.8, 3.8, zt, zt + 8.6)
    wires = [_cyl(x, y, z - 5, z - 1.2, 1.6) for x, y in pads[8:15]]
    out = Pos(p.x_in + 6, 0, p.z_split) * Box(16, 9.5, 5.5)
    return {"plytka": _box(0, n, -w, w, z, zt), "usb": _box(-1.8, 5.8, -4.5, 4.5, zt, zt + 3.3),
            "uklad": _box(15, 22, -3.5, 3.5, zt, zt + 1.2) + _box(8, 18, -3, 3, z - 1.9, z) + icsp,
            "luty": Part(children=[_cyl(x, y, z - 1.2, zt + 1.2, 1.8) for x, y in pads]),
            "przewody": Part(children=[*wires, out]),
            "rezystor": _box(24, 30.5, -1.3, 1.3, z - 4.5, z - 1.9)}


def print_part(p: Params) -> Part:
    """Obie połówki w położeniu na stole; odstęp mieści brim obu części."""
    top = build_top(p).rotate(Axis.X, 180)
    top = Pos(0, p.outer_w + 14, -top.bounding_box().min.Z) * top
    return Part(children=[build_bottom(p), top])


BOTTOM_COL, TOP_COL = (0.24, 0.52, 0.36), (0.45, 0.72, 0.52)
MOCK = {"plytka": (0.10, 0.22, 0.50), "usb": (0.78, 0.79, 0.82), "uklad": (0.13, 0.13, 0.15),
        "luty": (0.82, 0.82, 0.78), "przewody": (0.80, 0.15, 0.12), "rezystor": (0.85, 0.72, 0.50)}


def previews(p: Params) -> list[Path]:
    from cad.headunit_mount import preview as V
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)
    bottom, top, board = build_bottom(p), build_top(p), mock_board(p)

    def m(s, rgb, *lab, dz=0.0):
        return (*V.mesh_of(Pos(0, 0, dz) * s, 0.08), rgb, *lab)

    keep = Box(400, 400, 400, align=(CC[0], CC[2], CC[0]))
    iso = (0.75, 1.0, -0.8)
    return [
        V.shot([m(bottom, BOTTOM_COL, "dół"), *[m(s, MOCK[k], dz=17) for k, s in board.items()],
                m(top, TOP_COL, "góra", dz=33)],
               pv / "328pb_1_rozstrzelona.png", "328PB: kolejność składania", view_dir=iso, px_per_mm=16),
        V.shot([m(bottom, BOTTOM_COL), m(top, TOP_COL), *[m(s, MOCK[k]) for k, s in board.items()]],
               pv / "328pb_2_zlozona.png", "328PB: złożona, od strony przewodów", view_dir=(-0.9, 1.0, -0.7),
               px_per_mm=16),
        V.shot([m(s & keep, c) for s, c in [(bottom, BOTTOM_COL), (top, TOP_COL),
                                            *[(s, MOCK[k]) for k, s in board.items()]]],
               pv / "328pb_3_przekroj.png", "328PB: przekrój, USB z lewej, przewody z prawej",
               "X [mm]", "Z [mm]", view_dir=(0, 1, 0), px_per_mm=16)]


def main() -> None:
    p = Params()
    s = print_part(p)
    OUT.mkdir(parents=True, exist_ok=True)
    export_step(s, str(OUT / f"{NAME}.step"))
    export_stl(s, str(OUT / f"{NAME}.stl"), tolerance=0.03)
    print(f"{NAME}: z zewnątrz {p.length:g} x {p.outer_w:g} x {p.height:g} mm, {s.volume / 1000:.1f} cm3")
    for f in previews(p):
        print(f)


if __name__ == "__main__":
    main()
