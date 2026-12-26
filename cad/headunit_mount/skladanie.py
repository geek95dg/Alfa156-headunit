"""Rysunki do SKLADANIE.md i FORNIR.md: co z czym się łączy i w jakiej kolejności -> out/skladanie/.

Użycie (z katalogu cad/headunit_mount, w venv z requirements.txt):  python skladanie.py
"""

from __future__ import annotations

from pathlib import Path

from build123d import Axis, Rot, extrude

import build as B
import fornir as F
import parts as P
import preview as V
from params import DEFAULT as p

OUT = Path(__file__).resolve().parent / "out" / "skladanie"
# kolory sąsiednich części mocno się różnią: ma być widać, gdzie kończy się jedna, a zaczyna druga
FIVE = ((0.90, 0.45, 0.15), (0.95, 0.75, 0.25), (0.45, 0.70, 0.40), (0.30, 0.60, 0.80), (0.62, 0.45, 0.75))


def mesh(shape, color, label, move=(0, 0, 0)):
    v, f = V.mesh_of(shape)
    return v + move, f, color, label


def save(meshes, name: str, title: str, view, up_px: float) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    img, ext, ibuf = V.render(meshes, view_dir=view, px_per_mm=up_px, margin=6)
    h, w = img.shape[:2]
    fig, ax = plt.subplots(figsize=(14, 14 * h / w + 0.6), dpi=100)
    ax.imshow(img, extent=ext, interpolation="antialiased")
    for u, z, text in V._label_points(meshes, ibuf, ext):
        ax.text(u, z, text, fontsize=15, fontweight="bold", ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.25", fc="#fff6c8", ec="black", lw=1.2, alpha=0.95))
    ax.set_title(title, fontsize=15, fontweight="bold")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(OUT / name)
    plt.close(fig)
    print(name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    e = P.ender_set(p)

    ms = [mesh(e[n], FIVE[i], P.part_tag(n), (0, i * 38, 0)) for i, n in enumerate(P.WKLADKA_CZ)]
    save(ms, "1_wkladka_01A-01E.png", "KIESZEŃ (wkładka 1DIN): kolejność od kierowcy w głąb deski",
         (0.75, 1.0, -0.75), 4)

    ms = [mesh(e[P.RAMA_L], FIVE[3], "03A", (0, 0, -45)), mesh(e[P.RAMA_P], FIVE[0], "03B"),
          mesh(e[P.LISTWA], FIVE[2], "03C", (0, 0, 40))]
    save(ms, "2_rama_03A-03C.png", "RAMA od tyłu: 03A wsuń OD DOŁU w 03B, potem 03C z góry (od tyłu 03A jest po prawej)",
         (-0.5, -1.0, -0.55), 4)

    ms = [mesh(e[n], FIVE[(3, 1, 4)[i]], P.part_tag(n), (30 * (i - 1), 0, 0)) for i, n in enumerate(P.POKRYWA_CZ)]
    save(ms, "3_pokrywa_05A-05C.png", "POKRYWA od tyłu (szyny i żebra do Ciebie): zaczepy 05A w 05B, 05B w 05C",
         (-0.35, -1.0, -0.45), 4)

    ms = [mesh(P.build_insert(p), FIVE[0], "01", (0, 90, 0)),
          mesh(P.build_claw(p, -1), (0.8, 0.15, 0.15), "02L", (-35, 90, 0)),
          mesh(P.build_claw(p, 1), (0.8, 0.15, 0.15), "02P", (35, 90, 0)),
          mesh(P.build_cover(p), FIVE[3], "05", (0, 0, 0)),
          mesh(B.mock_screen(p), (0.12, 0.14, 0.18), "ekran", (0, -120, 0)),
          mesh(P.build_frame_whole(p), (0.45, 0.47, 0.52), "03", (0, -210, 0)),
          mesh(P.build_carrier(p), FIVE[2], "06", (0, -270, 0)),
          mesh(B.mock_bar(p), (0.6, 0.6, 0.63), "panel przycisków", (0, -310, 0)),
          mesh(F.build_plug_cover(p), FIVE[1], "08", (0, -350, 0))]
    ms += [mesh(P.build_spacer(p, x, z), (0.9, 0.8, 0.1), "04" if i == 0 else None, (0, -45, 0))
           for i, (x, z) in enumerate(p.standoffs())]
    save(ms, "4_calosc.png", "CAŁOŚĆ rozsunięta: z lewej strona kierowcy, z prawej deska",
         (-0.95, 0.55, -0.45), 2.6)

    # okleina: płytki 0,6 mm na płaskich polach ramy, numery jak w tabeli w FORNIR.md
    frame, t = P.build_frame_whole(p, tab=False), 0.6
    wood = (0.80, 0.55, 0.30)
    top = F._biggest(frame, Axis.Z, last=True).bounding_box()
    strip = P.box(top.min.X, top.max.X, top.min.Y, p.cover_back_y + p.top_tab_d, p.frame_h, p.frame_h + t)
    for x in p.top_screw_xs:
        strip = strip - P.cyl_z(x, p.top_screw_y, F.SCREW_HOLE_D, p.frame_h - 1, p.frame_h + 1)
    ms = [mesh(frame, (0.16, 0.17, 0.19), None), mesh(P.build_tab_strip(p), (0.16, 0.17, 0.19), None),
          mesh(P.Pos(-p.frame_w / 2 + p.front_chamfer, p.frame_y0, p.front_chamfer) * Rot(90, 0, 0) * extrude(F.veneer_pieces(p)["lico"][2], t), wood, "1"),
          mesh(strip, wood, "2"),
          mesh(extrude(F._biggest(frame, Axis.X, last=False), t), wood, "3")]
    save(ms, "5_fornir.png", "Kawałki forniru: 1 lico, 2 góra, 3 bok lewy (4 = bok prawy, niewidoczny)",
         (0.6, 1.3, -0.6), 5)

    # do czego są otwory na górze ramy: przekrój przez środkową śrubę M3
    cx, y, z = 0.0, p.top_screw_y, p.frame_h
    screw = P.cyl_z(cx, y, 5.7, z, z + 1.65) + P.cyl_z(cx, y, 2.9, z - 8, z + 0.01)
    near = P.box(cx, 1000, -1000, 1000, p.frame_h - 45, 1000)
    ms = [mesh(s & near, c, t) for s, c, t in (
        (P.build_frame_whole(p, tab=False), (0.45, 0.47, 0.52), "03A/03B rama"),
        (P.build_tab_strip(p), FIVE[2], "03C"),
        (P.build_cover(p), FIVE[3], "05 pokrywa"),
        (screw, (0.85, 0.15, 0.12), "śruba M3"),
        (B.mock_screen(p), (0.12, 0.14, 0.18), "ekran"))]
    save(ms, "6_otwory_gora.png", "Otwory na górze ramy: śruba M3 z góry łączy ramę z pokrywą (przekrój, kierowca z prawej)",
         (1, 0, 0), 16)


if __name__ == "__main__":
    main()
