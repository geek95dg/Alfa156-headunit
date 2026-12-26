"""Obrazki „co usunąć, a co zostawić” dla każdego wydruku PETG: out/skladanie/usun_<nr>.png.

Część leży tak, jak wychodzi z drukarki. Kolory:
  czerwony      — brim (i krążki na rogach pokrywy), prosto z G-code: odetnij,
  pomarańczowy  — podpory, prosto z G-code: wyłam,
  zielony       — element konstrukcji, który łatwo wziąć za podporę: ZOSTAW,
  szary         — reszta części: też zostaje.

Użycie (z katalogu cad/headunit_mount, po bash slicer/gcode.sh):  python slicer/co_usunac.py [01A 03B ...]
"""

from __future__ import annotations

import math
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "slicer")]

import krazki  # noqa: E402
import parts as P  # noqa: E402
import preview as V  # noqa: E402
from params import DEFAULT as p  # noqa: E402

GCODE = ROOT / "out" / "gcode_petg"
STL = ROOT / "out" / P.ENDER_DIR
OUT = ROOT / "out" / "skladanie"
RED, ORANGE, GREEN, GREY = (0.90, 0.16, 0.14), (1.0, 0.55, 0.05), (0.20, 0.72, 0.32), (0.74, 0.76, 0.79)
BIG = 1000.0
WORD = re.compile(r"([XYZE])(-?[\d.]+)")

# wymiary z params.py, żeby rysunek szedł za modelem
_Y1, _Y2, _Y3, _Y4 = p.insert_split_ys
_HS, _W2, _T = p.sleeve_h, p.sleeve_w / 2, p.sleeve_wall
_BACK, _TL = p.cover_back_y, p.insert_tongue_l
_LEDGE = (-BIG, BIG, p.frame_y0 + p.lip_t + 0.01, BIG, p.bar_open_z1, p.glass_z0 - p.glass_clr)
_RIBS_TOP = (-BIG, BIG, -BIG, BIG, _HS + 0.01, BIG)
_HX = P.claw_housing_box(p)[0]
_RAIL = [y for _x, y in P.rail_poly(p, p.rail_x)]


def _tongue(c):
    """Pióro wkładki: wszystko, co wystaje za płaszczyznę cięcia y = c."""
    return ("PIÓRO: wchodzi w następną część", (-BIG, BIG, c + 0.01, BIG, -BIG, BIG), (-45, c + _TL, _HS - 2.2))


def _cover(s, tabs):
    """Elementy części bocznej (s = -1/+1) albo środkowej (s = 0) pokrywy 05."""
    prot = (-BIG, BIG, _BACK + 0.01, BIG, -BIG, BIG)
    out = [("GÓRNY PAS (3 wtopki M3)", prot, ((s * 100 or 25), _BACK + p.top_tab_d, p.top_band_z1 - 5)),
           ("ŻEBRA usztywniające", prot, (((-120, 30, 85)[s + 1]), _BACK + p.rib_h, 125 if s else 90))]
    if s:
        out += [("SZYNA T: na niej wisi ekran", prot, (s * p.rail_x, max(_RAIL), 25)),
                ("TULEJA odbojnika", prot, (s * p.bumper_x, _BACK + p.bumper_boss_l, p.bumper_z))]
    if tabs is not None:
        out.append(("WPUSTY: łączą części pokrywy", (tabs + 0.01, BIG, -BIG, BIG, -BIG, BIG),
                    (tabs + 4, p.cover_in_y + p.cover_t, p.cover_tab_zs[0])))
    return out


# część -> [(podpis, pudełko x0,x1,y0,y1,z0,z1 w układzie złożenia, punkt strzałki)]
KEEP = {
    "01A": [_tongue(_Y1)],
    "01B": [_tongue(_Y2),
            ("2 USZY na wkręty ramki", (-BIG, BIG, -BIG, BIG, -BIG, -0.01), (p.ear_low_xs[1], 0, -9))],
    "01C": [_tongue(_Y3),
            ("ŻEBERKA: kasują luz w kieszeni", _RIBS_TOP, (0, 20, _HS + 1)),
            ("ŻEBERKA boczne", (-BIG, -_W2 - 0.01, -BIG, BIG, -BIG, BIG), (-_W2 - 0.4, 22, 8)),
            ("ŻEBERKA boczne", (_W2 + 0.01, BIG, -BIG, BIG, -BIG, BIG), (_W2 + 0.4, 22, 8))],
    "01D": [_tongue(_Y4),
            ("ŻEBERKA: kasują luz w kieszeni", _RIBS_TOP, (0, 45, _HS + 1)),
            ("OBUDOWA łapacza 02L", (-_W2 + _T, -_HX, -BIG, BIG, _T, _HS - _T), (-_HX - 1.5, 56, 25)),
            ("OBUDOWA łapacza 02P", (_HX, _W2 - _T, -BIG, BIG, _T, _HS - _T), (_HX + 1.5, 56, 25)),
            ("POCZĄTEK TULEI rozpórki", (-p.brace_boss_d / 2, p.brace_boss_d / 2, -BIG, BIG, _T, 20), (4, _Y4, 13))],
    "01E": [("ŻEBERKA: kasują luz w kieszeni", _RIBS_TOP, (0, 72, _HS + 1)),
            ("ŻEBRO w środku", (-_HX - p.claw_housing_wall, -_HX, -BIG, BIG, _T, _HS - _T), (-_HX - 1.5, 78, 25)),
            ("ŻEBRO w środku", (_HX, _HX + p.claw_housing_wall, -BIG, BIG, _T, _HS - _T), (_HX + 1.5, 78, 25)),
            ("TULEJA rozpórki (wtopka M4)", (-p.brace_boss_d / 2, p.brace_boss_d / 2, -BIG, BIG, _T, 20),
             (4, p.brace_y1, 13))],
    "02L": [("PIASTA z gniazdem nakrętki", (-BIG, BIG, p.side_edge_y + p.claw_arm_t + 0.01, BIG, -BIG, BIG),
             (-p.claw_x + 5, p.side_edge_y + p.claw_hub_l, _HS - p.claw_z))],
    "03A": [("PÓŁKA pod szybą: cienka, na całej długości", _LEDGE, (-90, p.frame_y0 + 3, p.glass_z0 - p.glass_clr)),
            ("OGON dolny: wchodzi w 03B", (p.frame_split_xs[0] + 0.01, BIG, -BIG, BIG, -BIG, 20),
             (p.frame_split_xs[0] + 3, p.frame_y0 + 6.1, 6)),
            ("OGON górny: wchodzi w 03B", (p.frame_split_xs[0] + 0.01, BIG, -BIG, BIG, 160, BIG),
             (p.frame_split_xs[0] + 3, p.frame_y0 + 6.1, p.frame_h - 2))],
    "03B": [("PÓŁKA pod szybą: cienka, na całej długości", _LEDGE, (85, p.frame_y0 + 3, p.glass_z0 - p.glass_clr))],
    "03C": [("4 OGONY: wchodzą w ramę", (-BIG, BIG, -BIG, _BACK, -BIG, BIG),
             (p.tab_tongue_xs[1], _BACK - 2, p.frame_h))],
    "04": [],
    "05A": _cover(-1, p.cover_split_xs[0]),
    "05B": _cover(0, p.cover_split_xs[1]),
    "05C": _cover(1, None),
    "06": [("2 TULEJE na śruby uchwytu: z drugiej strony", (-BIG, BIG, p.cover_in_y + 0.01, BIG, -BIG, BIG),
            (p.bracket_hole_spacing / 2, p.carrier_boss_y1, p.bracket_cz + 6)),
           ("STOPKI (otwór wkrętu od spodu)", (-BIG, BIG, -BIG, p.carrier_y0 - 0.01, -BIG, BIG),
            (-118, p.bar_back_y + p.carrier_clr, p.bar_z0 + p.bar_h))],
}


def pose(name: str, v: np.ndarray) -> np.ndarray:
    """Obrót z układu złożenia do pozycji druku (jak parts.print_pose + slicer/gcode.sh)."""
    x, y, z = v.T
    if name in P.RAMA_CZ:
        v = np.c_[x, z, -y]
    elif name != P.LISTWA and P.part_number(name) != "06":
        v = np.c_[x, -z, y]
    deg = 45.0 if name.startswith("01") else 0.0
    if name == P.LISTWA or P.part_number(name) == "06":        # po przekątnej już w pliku STL
        flat = v.max(0) - v.min(0) if len(v) > 9 else None
        deg = pose.deg.setdefault(name, P.bed_angle(flat[0], flat[1], p, p.brim_margin) if flat is not None else 0)
    a = math.radians(deg)
    return v @ np.array([[math.cos(a), math.sin(a), 0], [-math.sin(a), math.cos(a), 0], [0, 0, 1]])


pose.deg = {}


def extrusions(path: Path):
    """({odcinki brimu}, {odcinek podpory: [z0, z1]}, środek obrysu pierwszej warstwy części)."""
    brim, sup, foot = set(), {}, []
    kind, x, y, z, e = "", 0.0, 0.0, 0.0, 0.0
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(";TYPE:"):
            kind = line[6:]
        elif line.startswith("G92 E"):
            e = float(line[5:])
        elif line.startswith("G1 "):
            w = {k: float(n) for k, n in WORD.findall(line)}
            nx, ny, z, ne = w.get("X", x), w.get("Y", y), w.get("Z", z), w.get("E", e)
            if ne > e and (nx, ny) != (x, y):
                seg = tuple(round(c, 1) for c in (x, y, nx, ny))
                if kind == "Skirt/Brim":
                    brim.add(seg)
                elif kind.startswith("Support"):
                    r = sup.setdefault(seg, [z - 0.25, z])
                    r[0], r[1] = min(r[0], z - 0.25), max(r[1], z)
                elif kind != "Custom":
                    foot.append((nx, ny))
            x, y, e = nx, ny, ne
    foot = np.array(foot)
    return brim, sup, (foot.min(0) + foot.max(0)) / 2


def ribbons(segs, z=0.28, w=0.55):
    """Płaskie paski (brim) wzdłuż odcinków."""
    s = np.array(sorted(segs))
    d = s[:, 2:] - s[:, :2]
    n = np.c_[-d[:, 1], d[:, 0]] / np.maximum(np.hypot(*d.T), 1e-6)[:, None] * w / 2
    q = np.stack([s[:, :2] - n, s[:, 2:] - n, s[:, 2:] + n, s[:, :2] + n], 1)
    return quads(np.dstack([q, np.full(q.shape[:2], z)]))


def walls(sup):
    """Pionowe ścianki (podpory) nad odcinkami."""
    s, h = np.array(list(sup)), np.array(list(sup.values()))
    q = np.stack([np.c_[s[:, :2], h[:, 0]], np.c_[s[:, 2:], h[:, 0]], np.c_[s[:, 2:], h[:, 1]], np.c_[s[:, :2], h[:, 1]]], 1)
    return quads(q)


def quads(q):
    i = np.arange(len(q))[:, None] * 4
    return q.reshape(-1, 3), np.vstack([i + [0, 1, 2], i + [0, 2, 3]])


def draw(name: str) -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    tag = P.part_tag(name)
    part = P.ender_set(p)[name]
    keep = KEEP[tag]
    all_v, _f = V.mesh_of(part)
    posed = pose(name, all_v)
    brim, sup, mid = extrusions(GCODE / f"{name}.gcode")
    # przesunięcie: środek obrysu na stole z G-code (05: bez krążków, liczone z rogów części)
    lo, hi = posed.min(0), posed.max(0)
    discs = []
    if tag.startswith("05"):
        tri = krazki.read_stl(STL / f"{name}.stl")
        c = [(x - sx * krazki.INSET, y - sy * krazki.INSET) for x, y, sx, sy in krazki.corners(tri)]
        dv = [krazki.disc(x, y, 0.0) for x, y in c]
        ev = np.concatenate([tri, *dv]).reshape(-1, 3)
        shift = np.r_[mid - (ev.min(0) + ev.max(0))[:2] / 2, 0]
        discs = [np.concatenate(dv).reshape(-1, 3) + shift]
        # STL jest wyśrodkowany na części, więc jego przesunięcie dotyczy też bryły
        off = shift + np.r_[-(lo + hi)[:2] / 2, -lo[2]]
    elif tag == "04":
        off = np.r_[np.array(mid) - (lo + hi)[:2] / 2, -lo[2]]
    else:
        off = np.r_[mid - (lo + hi)[:2] / 2, -lo[2]]

    meshes = []
    rest = part
    for box in {k[1] for k in keep}:
        # pudełko zawężone do obrysu części: nieskończone bryły psują operacje boolowskie
        bb = part.bounding_box()
        lim = (bb.min.X, bb.max.X, bb.min.Y, bb.max.Y, bb.min.Z, bb.max.Z)
        b = [max(box[i], lim[i] - 1) if i % 2 == 0 else min(box[i], lim[i] + 1) for i in range(6)]
        cut = P.box(*b)
        green, rest = rest & cut, rest - cut
        v, f = V.mesh_of(green)
        meshes.append((pose(name, v) + off, f, GREEN))
    v, f = V.mesh_of(rest)
    meshes.append((pose(name, v) + off, f, GREY))
    if tag == "04":                                       # 4 sztuki w jednym pliku
        h = 6.0
        meshes = [(v + (sx * h, sy * h, 0), f, c) for v, f, c in meshes for sx in (-1, 1) for sy in (-1, 1)]
    meshes.append((*ribbons(brim), RED))
    for d in discs:
        meshes.append((d, np.arange(len(d)).reshape(-1, 3), RED))
    if sup:
        meshes.append((*walls(sup), ORANGE, "podpory"))

    view = (-0.35, 1.0, -1.05) if not tag.startswith("01") else (-0.75, 1.0, -1.05)
    span = max(np.ptp(np.vstack([m[0] for m in meshes]), axis=0))
    img, ext, ibuf = V.render(meshes, view_dir=view, px_per_mm=1300 / span, margin=0.02 * span)
    _d, right, up = V._basis(view)

    def flat(q):
        return float(q @ right), float(q @ up)

    labels = [(t, flat((pose(name, np.array([pt], float)) + off)[0]), "#0f7a2c") for t, _b, pt in keep]
    bv = ribbons(brim)[0]
    k = bv[np.argmin(bv @ up)]
    labels.append(("BRIM + KRĄŻKI: odetnij" if discs else "BRIM: odetnij", flat(k), "#c01010"))
    if sup:
        u, w, _t = V._label_points(meshes, ibuf, ext)[0]          # środek WIDOCZNEJ podpory
        labels.append(("PODPORY: wyłam wszystkie", (u, w), "#b35a00"))

    u0, u1, w0, w1 = ext
    fig, ax = plt.subplots(figsize=(14, max(3.8, 14 * 0.6 * (w1 - w0) / (u1 - u0) + 1.0)), dpi=100)
    ax.imshow(img, extent=ext, interpolation="antialiased")
    gap = 0.34 * (u1 - u0)
    ax.set_xlim(u0 - gap, u1 + gap)
    for left in (True, False):
        col = sorted((lb for lb in labels if (lb[1][0] < (u0 + u1) / 2) == left), key=lambda lb: -lb[1][1])
        for i, (text, xy, color) in enumerate(col):
            y = w1 - (w1 - w0) * (i + 0.5) / len(col)
            ax.annotate(text.replace(": ", ":\n"), xy, (u0 - gap * 0.97 if left else u1 + gap * 0.97, y), color=color, fontsize=13,
                        fontweight="bold", va="center", ha="left" if left else "right",
                        arrowprops=dict(arrowstyle="-|>", color=color, lw=1.8, shrinkB=0))
    ax.axis("off")
    ax.set_title(f"{name}: " + ("zielone i szare zostaje, czerwone odetnij" + (", pomarańczowe wyłam" if sup else "")),
                 fontsize=16, fontweight="bold")
    fig.tight_layout()
    out = OUT / f"usun_{tag}.png"
    fig.savefig(out)
    plt.close(fig)
    return out.name


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    want = set(sys.argv[1:]) or set(KEEP)
    names = [n for n in P.ENDER_SET if P.part_tag(n) in want]
    with ProcessPoolExecutor(max_workers=4) as ex:
        for line in ex.map(draw, names):
            print(line, flush=True)


if __name__ == "__main__":
    main()
