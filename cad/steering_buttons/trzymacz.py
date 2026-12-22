"""Trzymacze przycisków radia do DREWNIANEJ kierownicy Alfy 156 (ramiona lewe i prawe).

Na każde ramię przypadają dwa wydruki:

* 08L / 08P podstawa — płaska miska przyklejana do ramienia po zdjęciu skóry. Na jej dnie
  leży folia stykowa, na folii gumka z przyciskami (gumkę ustala ścianka miski),
* 09L / 09P nakładka — pokrywka z oknami na 3 przyciski, dokręcana 3 wkrętami M2x5 z łbem
  stożkowym. Od góry jest lekko wypukła; na nią naklejasz skórę wykańczającą.

Obie części drukuje się płasko, bez podpór: podstawa dnem w dół, nakładka spodem w dół.

Układ współrzędnych (ramię LEWE, widok od kierowcy): X w stronę piasty, Y w górę, Z do
kierowcy, z = 0 to spód podstawy. Część prawa jest lustrem lewej (x -> -x).

UWAGA: obrys gumki i okien jest odrysowany ze zdjęcia, a skala OSZACOWANA (średnica
kierownicy przyjęta 380 mm). Przed drukiem zmierz gumkę suwmiarką i podaj pad_len, pad_base_t,
foil_t oraz button_h, np.:

    python trzymacz.py --set pad_len=44.2 --set button_h=5
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, fields, replace
from pathlib import Path

from build123d import (Align, Box, Cone, Cylinder, Face, Kind, Part, Plane, Polyline,
                       Pos, Rot, export_step, export_stl, extrude, fillet, make_face, mirror, offset)

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"

# ----------------------------------------------------------------------
# Obrysy odczytane ze zdjęcia LEWEJ gumki (piksele; góra zdjęcia = strona wieńca,
# prawa strona zdjęcia = góra kierownicy). Skalę nadaje dopiero Params.pad_len.
# ----------------------------------------------------------------------
PAD_PX = [(258, 108), (204, 164), (176, 212), (168, 250), (136, 309), (24, 622), (18, 653), (23, 711),
          (43, 755), (68, 788), (106, 818), (143, 837), (217, 855), (274, 853), (430, 817), (523, 808),
          (554, 808), (655, 824), (833, 885), (889, 882), (952, 854), (984, 820), (1009, 774), (1019, 733),
          (1019, 668), (934, 283), (891, 200), (852, 149), (814, 111), (780, 85), (740, 62), (699, 48),
          (634, 42), (551, 30), (510, 17), (452, 19), (392, 29), (316, 64)]
BUTTONS_PX = {
    "wycisz": [(690, 125), (720, 105), (780, 115), (840, 150), (880, 210), (895, 280), (890, 350),
               (860, 385), (800, 385), (730, 375), (690, 340)],
    "minus": [(565, 455), (580, 490), (578, 715), (540, 735), (400, 752), (290, 762), (230, 740),
              (195, 680), (200, 600), (240, 530), (310, 490), (420, 470)],
    "plus": [(690, 470), (720, 457), (800, 480), (900, 510), (960, 560), (995, 630), (995, 700),
             (960, 765), (910, 782), (820, 760), (710, 730), (685, 700)],
}
#: pole bez przycisku, wypukłe na gumce — nakładka ma pod nim podcięcie od spodu
BLANK_PX = [(215, 165), (262, 118), (320, 76), (395, 42), (450, 32), (508, 32), (515, 60), (515, 200),
            (470, 245), (190, 245)]
#: wkręty: punkt na krawędzi gumki i kierunek na zewnątrz (w pikselach zdjęcia)
SCREWS_PX = [((231, 136), (-0.720, -0.694)), ((740, 62), (0.416, -0.910)), ((540, 808), (0.0, 1.0))]
PAD_LEN_PX = 1019 - 18
CENTER_PX = (520.0, 450.0)


@dataclass(frozen=True)
class Params:
    # --- DO ZMIERZENIA suwmiarką (wartości startowe oszacowane ze zdjęć) ---
    pad_len: float = 44.6      # największa długość gumki (od strony piasty, góra–dół)
    pad_base_t: float = 1.5    # grubość samego kołnierza gumki
    foil_t: float = 0.8        # folia stykowa razem z blaszkami / podkładką
    button_h: float = 5.0      # wysokość przycisku ponad kołnierz gumki
    pad_blank_h: float = 1.0   # wypukłość pola bez przycisku ponad kołnierz (0 = brak podcięcia)
    leather_t: float = 1.0     # skóra wykańczająca
    # --- konstrukcja ---
    gap: float = 0.4           # luz gumki w misce (na stronę)
    wall: float = 1.6          # ścianka miski (4 ścieżki dyszy 0,4)
    floor_t: float = 1.6       # dno podstawy
    cap_t: float = 3.0         # nakładka na środku (ku krawędziom cieńsza o strzałkę łuku)
    crown_r: float = 200.0     # promień wypukłości nakładki
    edge_r: float = 0.8        # zaokrąglenie górnej krawędzi (żeby skóra się nie przecierała)
    window_gap: float = 0.7    # luz okna wokół przycisku (na stronę)
    skirt_gap: float = 1.0     # dodatkowe poszerzenie okna od spodu na stopkę przycisku
    skirt_h: float = 1.0       # wysokość tego poszerzenia
    # wkręty M2x5 z łbem stożkowym (do plastiku)
    screw_len: float = 5.0
    screw_hole_d: float = 2.3
    screw_pilot_d: float = 1.6
    screw_head_d: float = 4.0
    screw_in: float = 1.8      # od ścianki miski do osi wkręta (0,8 mm otwór + 1 mm materiału)
    screw_boss_r: float = 3.2  # od osi wkręta do krawędzi zewnętrznej (łeb + 1,2 mm)
    # wycięcie na ogon folii / przewód: w ściance od strony piasty, poniżej wkręta
    cable_w: float = 9.0
    cable_y: float = -7.8

    @property
    def cap_z(self) -> float:
        """Płaszczyzna styku podstawy z nakładką."""
        return self.floor_t + self.foil_t + self.pad_base_t

    @property
    def offset_out(self) -> float:
        return self.gap + self.wall

    def pt(self, px) -> tuple[float, float]:
        """Piksel zdjęcia -> mm w układzie ramienia lewego."""
        s = self.pad_len / PAD_LEN_PX
        return ((px[1] - CENTER_PX[1]) * s, (px[0] - CENTER_PX[0]) * s)

    def screws(self) -> list[tuple[float, float]]:
        d = self.gap + self.screw_in
        out = []
        for edge, (nx, ny) in SCREWS_PX:
            x, y = self.pt(edge)
            out.append((x + ny * d, y + nx * d))
        return out

    def top_z(self, y: float) -> float:
        """Wysokość wypukłego lica nakładki (bez skóry) na danym y."""
        return self.cap_z + self.cap_t - (self.crown_r - math.sqrt(self.crown_r**2 - y**2))

    def protrusion(self, y: float) -> float:
        """O ile przycisk wystaje ponad skórę na wysokości ``y``."""
        return self.cap_z + self.button_h - self.top_z(y) - self.leather_t


# ----------------------------------------------------------------------
# Geometria 2D
# ----------------------------------------------------------------------
def _hull(pts):
    """Otoczka wypukła (algorytm Andrew)."""
    pts = sorted(set(pts))

    def half(seq):
        h = []
        for q in seq:
            while len(h) > 1 and ((h[-1][0] - h[-2][0]) * (q[1] - h[-2][1])
                                  - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0])) <= 0:
                h.pop()
            h.append(q)
        return h[:-1]

    return half(pts) + half(reversed(pts))


def _face(pts) -> Face:
    f = make_face(Polyline(*pts, close=True)).face()
    return -f if f.normal_at().Z < 0 else f


def _grow(face: Face, d: float) -> Face:
    return offset(face, amount=d, kind=Kind.ARC).face()


def pad_face(p: Params) -> Face:
    return _face([p.pt(q) for q in PAD_PX])


def button_face(p: Params, name: str) -> Face:
    return _face([p.pt(q) for q in BUTTONS_PX[name]])


def outer_face(p: Params) -> Face:
    """Obrys zewnętrzny: otoczka gumki i trzech słupków wkrętów, odsunięta o ściankę."""
    pts = [p.pt(q) for q in PAD_PX]
    r = max(p.screw_boss_r - p.offset_out, 0.05)
    for x, y in p.screws():
        pts += [(x + r * math.cos(a), y + r * math.sin(a)) for a in (k * math.pi / 8 for k in range(16))]
    return _grow(_face(_hull(pts)), p.offset_out)


def _prism(face: Face, z0: float, z1: float) -> Part:
    return extrude(Pos(0, 0, z0) * face, amount=z1 - z0, dir=(0, 0, 1))


# ----------------------------------------------------------------------
# Części (ramię lewe)
# ----------------------------------------------------------------------
def build_base(p: Params) -> Part:
    """08 podstawa: miska na folię i gumkę."""
    s = _prism(outer_face(p), 0, p.cap_z)
    s -= _prism(_grow(pad_face(p), p.gap), p.floor_t, p.cap_z + 1)
    for x, y in p.screws():   # otwory nieprzelotowe: wkręt nie dotknie ramienia
        s -= Pos(x, y, 0.6) * Cylinder(p.screw_pilot_d / 2, 50, align=(Align.CENTER, Align.CENTER, Align.MIN))
    # wyjście przewodu w stronę piasty (pod poduszkę), otwarte od góry
    s -= Pos(p.pt((0, 700))[0], p.cable_y, p.floor_t) * Box(
        40, p.cable_w, 50, align=(Align.MIN, Align.CENTER, Align.MIN))
    return s


def build_cap(p: Params) -> Part:
    """09 nakładka: płaski spód, wypukłe lico, okna przycisków, gniazda łbów wkrętów."""
    z0 = p.cap_z
    s = _prism(outer_face(p), z0, z0 + p.cap_t)
    # wypukłość: walec o osi X, najwyższy punkt na y = 0
    s &= Pos(0, 0, z0 + p.cap_t - p.crown_r) * Rot(0, 90, 0) * Cylinder(p.crown_r, 200)
    top = [e for e in s.edges() if e.bounding_box().min.Z > z0 + 0.3]
    s = fillet(top, p.edge_r)
    for name in BUTTONS_PX:
        f = button_face(p, name)
        s -= _prism(_grow(f, p.window_gap), z0 - 1, z0 + 20)
        s -= _prism(_grow(f, p.window_gap + p.skirt_gap), z0 - 1, z0 + p.skirt_h)
    if p.pad_blank_h > 0:
        s -= _prism(_grow(_face([p.pt(q) for q in BLANK_PX]), 0.3), z0 - 1, z0 + p.pad_blank_h)
    for x, y in p.screws():
        zt = head_z(p, y)
        s -= Pos(x, y, z0 - 1) * Cylinder(p.screw_hole_d / 2, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
        s -= Pos(x, y, zt) * Cylinder(p.screw_head_d / 2, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
        h = (p.screw_head_d - p.screw_hole_d) / 2
        s -= Pos(x, y, zt - h) * Cone(p.screw_hole_d / 2, p.screw_head_d / 2, h,
                                      align=(Align.CENTER, Align.CENTER, Align.MIN))
    return s


def head_z(p: Params, y: float) -> float:
    """Wierzch łba wkręta: 0,3 mm pod licem, żeby nie odznaczał się pod skórą."""
    return p.top_z(y) - 0.3


def mock_rubber(p: Params) -> Part:
    """Makieta gumki z przyciskami (tylko podgląd i test kolizji)."""
    z = p.floor_t + p.foil_t
    s = _prism(pad_face(p), z, p.cap_z)
    for name in BUTTONS_PX:
        s += _prism(button_face(p, name), p.cap_z, p.cap_z + p.button_h)
    return s


def right(s: Part) -> Part:
    """Część na ramię prawe = lustro lewej."""
    return mirror(s, about=Plane.YZ)


def build_all(p: Params) -> dict[str, Part]:
    b, c = build_base(p), build_cap(p)
    return {"08L_podstawa_lewa": b, "08P_podstawa_prawa": right(b),
            "09L_nakladka_lewa": c, "09P_nakladka_prawa": right(c)}


def print_pose(s: Part) -> Part:
    """Na stół: obie części leżą płaskim spodem w dół."""
    return Pos(0, 0, -s.bounding_box().min.Z) * s


# ----------------------------------------------------------------------
# Szablon 1:1 na papier i podglądy
# ----------------------------------------------------------------------
def _outline(face: Face, n=240):
    w = face.outer_wire()
    pts = [w.position_at(i / n) for i in range(n + 1)]
    return [q.X for q in pts], [q.Y for q in pts]


def template_pdf(p: Params, path: Path) -> Path:
    """Szablon A4 w skali 1:1: obrys trzymacza, gumki i okien dla obu ramion."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(210 / 25.4, 297 / 25.4))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, 210)
    ax.set_ylim(0, 297)
    ax.axis("off")
    for cx, sx, name in ((60, 1, "LEWE ramię"), (150, -1, "PRAWE ramię")):
        def draw(face, **kw):
            xs, ys = _outline(face)
            ax.plot([cx + sx * x for x in xs], [195 + y for y in ys], **kw)
        draw(outer_face(p), color="black", lw=0.8)
        draw(pad_face(p), color="tab:red", lw=0.6, ls="--")
        for b in BUTTONS_PX:
            draw(_grow(button_face(p, b), p.window_gap), color="tab:blue", lw=0.6)
        for x, y in p.screws():
            ax.plot(cx + sx * x, 195 + y, "+", color="black", ms=6, mew=0.6)
        ax.text(cx, 228, name, ha="center", fontsize=12, weight="bold")
        ax.text(cx - sx * 30, 195, "wieniec", rotation=90, ha="center", va="center", fontsize=8)
        ax.text(cx + sx * 31, 195, "piasta", rotation=90, ha="center", va="center", fontsize=8)
    ax.text(105, 280, "Szablon trzymaczy przycisków, skala 1:1", ha="center", fontsize=14, weight="bold")
    ax.text(105, 271, "Drukuj w rozmiarze rzeczywistym (100 %), bez „dopasuj do strony”.", ha="center", fontsize=10)
    ax.plot([55, 155], [255, 255], color="black", lw=1)
    for x in range(55, 156, 10):
        ax.plot([x, x], [253, 257], color="black", lw=0.8)
    ax.text(105, 247, "Kontrola: ta linia ma mieć dokładnie 100 mm", ha="center", fontsize=10)
    ax.text(20, 150, "\n".join((
        "1. Połóż gumkę na CZERWONEJ linii przerywanej. Powinna się z nią pokryć.",
        f"    Model zakłada długość gumki {p.pad_len:.1f} mm (oszacowanie ze zdjęć). Zmierz ją suwmiarką.",
        "2. NIEBIESKIE linie to okna. Przyciski mają się w nich mieścić z luzem.",
        "3. Wytnij po CZARNEJ linii i przyłóż do ramienia. Kartka nie może wchodzić",
        "    pod poduszkę powietrzną ani na drewno. Zaznacz, gdzie wystaje.",
        "4. Krzyżyki to miejsca wkrętów M2x5.")), va="top", fontsize=10, linespacing=1.6)
    fig.savefig(path)
    plt.close(fig)
    return path


def _spoke_mock(p: Params):
    """Orientacyjna makieta lewego ramienia i wieńca (ze zdjęcia, tylko do podglądu)."""
    from build123d import Torus
    k = 0.0745
    px = [(110, 330), (200, 165), (270, 155), (350, 180), (440, 195), (560, 190), (735, 150), (870, 480),
          (1000, 800), (860, 790), (700, 775), (560, 790), (440, 830), (330, 885), (240, 865), (140, 740),
          (100, 520)]
    spoke = _prism(_face([((x - 95) * k - 27.0, (480 - y) * k) for x, y in px]), -14, 0)
    rim = Pos(141, 0, -10) * Torus(174, 16)
    rim &= Pos(-20, 0, 0) * Box(70, 130, 80)
    return spoke, rim


def previews(p: Params, parts: dict) -> list[Path]:
    sys.path.insert(0, str(HERE.parents[1]))
    from cad.headunit_mount import preview as V
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)
    grey, dark, orange, blue = (0.62, 0.62, 0.66), (0.16, 0.16, 0.18), (0.88, 0.55, 0.20), (0.35, 0.52, 0.78)
    base, cap, rub = parts["08L_podstawa_lewa"], parts["09L_nakladka_lewa"], mock_rubber(p)
    spoke, rim = _spoke_mock(p)

    def m(s, rgb, *lab):
        return (*V.mesh_of(s, 0.05), rgb, *lab)

    foil = _prism(pad_face(p), p.floor_t, p.floor_t + p.foil_t)
    iso = (0.45, 0.75, -0.9)
    out = [
        V.shot([m(Pos(0, 0, 0) * base, orange, "08L"), m(Pos(0, 0, 9) * foil, (0.85, 0.8, 0.45), "folia"),
                m(Pos(0, 0, 20) * rub, dark, "gumka"), m(Pos(0, 0, 36) * cap, blue, "09L")],
               pv / "01_rozstrzelona.png", "Kolejność składania (lewe ramię): podstawa, folia, gumka, nakładka",
               view_dir=iso, px_per_mm=10),
        V.shot([m(base, orange), m(rub, dark), m(cap, blue)], pv / "02_zlozony.png",
               "Złożony trzymacz lewy przed oklejeniem skórą", view_dir=iso, px_per_mm=14),
        V.shot([m(spoke, grey), m(rim, (0.50, 0.26, 0.15)), m(base, orange), m(rub, dark), m(cap, blue)],
               pv / "03_na_ramieniu.png", "Położenie na lewym ramieniu (ramię i wieniec to przybliżona makieta ze zdjęcia)",
               "X [mm]", "Y [mm]", view_dir=(0, 0.0001, -1), px_per_mm=9),
    ]
    xc = p.pt((0, 600))[0]     # przekrój przez plus i minus
    keep = Pos(xc, 0, 0) * Box(200, 200, 200, align=(Align.MIN, Align.CENTER, Align.CENTER))
    out.append(V.shot([m(s & keep, c) for s, c in ((base, orange), (foil, (0.85, 0.8, 0.45)), (rub, dark), (cap, blue))],
                      pv / "04_przekroj.png", "Przekrój przez przyciski plus i minus: dno, folia, gumka, nakładka",
                      "-Y [mm]", "Z [mm]", view_dir=(1, 0, 0), px_per_mm=16, cut=(0, xc)))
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
        export_stl(print_pose(s), str(OUT / f"{n}.stl"), tolerance=0.02)
        bb = s.bounding_box().size
        print(f"{n}: {bb.X:.1f} x {bb.Y:.1f} x {bb.Z:.1f} mm, {s.volume / 1000:.1f} cm3")
    for name in BUTTONS_PX:
        y = button_face(p, name).center().Y
        print(f"przycisk {name}: wystaje {p.protrusion(y):.1f} mm ponad skórę")
    print(template_pdf(p, OUT / "SZABLON_1do1_A4.pdf"))
    if not a.no_preview:
        for f in previews(p, parts):
            print(f)


if __name__ == "__main__":
    main()
