"""Generator dekoru górnego 07 (wariant bez kieszeni 1DIN): STL/STEP + podglądy.

    python dekor_build.py               # -> out/dekor/ (STL do druku, STEP-y, podglądy PNG)
    python dekor_build.py --no-preview
    python dekor_build.py --set dek_w_top=226 --set dek_top_z=140   # po pomiarze dekoru

Obudowa ekranu (03, 04, 05, 06) jest ta sama co w build.py — tu tylko ją dokładamy
do złożenia i podglądów. W tym wariancie NIE drukujesz wkładki 01 ani łapaczy 02.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build123d import Compound, export_step, export_stl  # noqa: E402

import build as B  # noqa: E402
import dekor as D  # noqa: E402
import parts as P  # noqa: E402
import preview as V  # noqa: E402
from params import DEFAULT, Params  # noqa: E402

OUT = HERE / "out" / "dekor"
DEKOR_RGB = (0.36, 0.20, 0.14)     # brąz „drewna” jak oryginał (tylko podgląd)
TRIM_RGB = (0.42, 0.24, 0.17)      # oryginalna dolna część dekoru (makieta)
KNOB_RGB = (0.12, 0.12, 0.13)
HAZARD_RGB = (0.80, 0.12, 0.12)


def mock_lower_trim(p: Params) -> list[tuple[str, object, tuple]]:
    """Makieta dolnej części ORYGINAŁU (zostaje w aucie): płyta od linii cięcia w dół,
    3 pokrętła nawiewu i przycisk awaryjnych. Pozycje oszacowane ze zdjęć."""
    zc, y0 = p.dek_cut_z, p.dek_low_face_y
    hw = D.half_width(p, zc)
    plate = P.box(-hw, hw, y0, y0 + p.trim_t, zc - 125.0, zc - 0.3)
    knobs = []
    for x in (-68.0, 0.0, 68.0):
        plate = plate - P.cyl_y(x, zc - 32.0, 46.0, y0 - 1, y0 + p.trim_t + 1)
        knobs.append(P.cyl_y(x, zc - 32.0, 40.0, y0 - 14.0, y0 + 2.0))
    hazard = P.box(-17, 17, y0 - 6.0, y0 + 1.0, zc - 76.0, zc - 61.0)
    return ([("trim", plate, TRIM_RGB)] + [("knob", k, KNOB_RGB) for k in knobs]
            + [("hazard", hazard, HAZARD_RGB)])


def pod_parts(p: Params) -> dict:
    """Obudowa ekranu bez wkładki 01 i łapaczy 02 (pozycja złożenia)."""
    allp = P.build_all(p)
    return {n: s for n, s in allp.items() if P.part_number(n) in ("03", "05", "06")}


def build_all_dekor(p: Params) -> dict:
    parts = {D.DEKOR: D.build_dekor(p)}
    parts.update(zip(D.DEKOR_CZ, D.build_dekor_split(p)))
    return parts


def export(p: Params, parts: dict) -> list[str]:
    OUT.mkdir(parents=True, exist_ok=True)
    lines = []
    for n, s in parts.items():
        export_step(s, str(OUT / f"{n}.step"))
        posed = D.dekor_print_pose(s)
        export_stl(posed, str(OUT / f"{n}.stl"))
        bb = posed.bounding_box()
        g = s.volume / 1000 * 1.27
        lines.append(f"{n}: obrys na stole {bb.size.X:.0f} x {bb.size.Y:.0f} mm, wys. {bb.size.Z:.0f} mm, "
                     f"bryła pełna {s.volume / 1000:.0f} cm3 (~{g:.0f} g PETG przy 100 % wypełnienia)")
    pod = pod_parts(p)
    comp = Compound(children=[parts[D.DEKOR], *pod.values()]
                    + [P.build_spacer(p, x, z) for x, z in p.standoffs()])
    export_step(comp, str(OUT / "00_zlozenie_dekor.step"))
    return lines


def previews(p: Params, parts: dict) -> list[Path]:
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)
    pod = pod_parts(p)
    dek = parts[D.DEKOR]
    m_dek = (*V.mesh_of(dek), DEKOR_RGB, "07")
    m_pod = [V.pm(s, n) for n, s in pod.items()]
    m_low = [(*V.mesh_of(s), rgb) for _n, s, rgb in mock_lower_trim(p)]
    scr = (*V.mesh_of(B.mock_screen(p)), V.COLORS["MAKIETA_ekran"])
    bar = (*V.mesh_of(B.mock_bar(p)), V.COLORS["MAKIETA_panel"])
    feet = [(*V.mesh_of(m), V.COLORS["MAKIETA_rozporka"]) for m in B.mock_bumper_feet(p)]
    out = []
    out.append(V.shot([m_dek] + m_low, pv / "01_dekor_przod.png",
                      "07 dekor górny z przodu (bez ekranu) + makieta dolnej części oryginału: "
                      "gniazda szyn, okno kablowe, 4 wkręty oryginalne", "X [mm]", "Z [mm]",
                      view_dir=(0, 1, 0), px_per_mm=4))
    out.append(V.shot([m_dek] + m_pod + [scr, bar] + m_low, pv / "02_przod_z_ekranem.png",
                      "Z przodu: obudowa ekranu (03/05/06) na dekorze 07, pod spodem oryginalne pokrętła",
                      "X [mm]", "Z [mm]", view_dir=(0, 1, 0), px_per_mm=4))
    out.append(V.shot([m_dek] + m_pod + [scr, bar] + m_low, pv / "03_izometria_przod.png",
                      "Izometria od przodu: dekor 07 + obudowa ekranu + oryginał poniżej cięcia",
                      view_dir=(0.9, 1.6, -0.7), px_per_mm=3))
    expl = [m_dek] + [V.pm(P.Pos(0, -25, 110) * s, n) for n, s in pod.items()] + m_low
    out.append(V.shot(expl, pv / "04_rozstrzelona.png",
                      "Montaż: najpierw 07 na 4 oryginalne wkręty, potem obudowa ekranu zjeżdża z góry "
                      "szynami w gniazda i blokada M4 od dołu", view_dir=(0.9, 1.6, -0.7), px_per_mm=3))
    for i, cx in enumerate((0.0, p.rail_x), start=5):
        keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
        ms = []
        for s, rgb, nr in ([(dek, DEKOR_RGB, "07")] + [(s, V._color(n), V._nr(n)) for n, s in pod.items()]
                           + [(B.mock_screen(p), V.COLORS["MAKIETA_ekran"], None),
                              (B.mock_bar(p), V.COLORS["MAKIETA_panel"], None)]
                           + [(s, rgb, None) for _n, s, rgb in mock_lower_trim(p)]
                           + [(m, V.COLORS["MAKIETA_rozporka"], None) for m in B.mock_bumper_feet(p)]):
            c = s & keep
            if c.volume > 1e-3:
                ms.append((*V.mesh_of(c), rgb, nr))
        out.append(V.shot(ms, pv / f"0{i}_przekroj_x{cx:g}.png",
                          f"Przekrój x={cx:g}: lewo = przód auta, prawo = kierowca. Lico 07 w miejscu dawnego "
                          "daszka zegarów, skos do oryginału na linii cięcia",
                          "-Y [mm]", "Z [mm]", view_dir=(1, 0, 0), px_per_mm=5, cut=(0, cx)))
    out.append(V.shot([m_dek] + m_low + feet, pv / "07_tyl.png",
                      "07 od tyłu: tuleje wkrętów, języczki do wklejenia za oryginał, okno kablowe",
                      "-X [mm]", "Z [mm]", view_dir=(0, -1, 0), px_per_mm=4))
    halves = [(*V.mesh_of(P.Pos(-12 if i == 0 else 12, 0, 0) * s), DEKOR_RGB if i else (0.5, 0.3, 0.2),
               n[:3]) for i, (n, s) in enumerate((k, parts[k]) for k in D.DEKOR_CZ)]
    out.append(V.shot(halves, pv / "08_polowki_tyl.png",
                      "07A + 07B od tyłu (rozsunięte): nakładki na styku przy 07A, klej epoksydowy",
                      view_dir=(-0.5, -1.0, -0.4), px_per_mm=3))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--set", action="append", default=[], metavar="NAZWA=WARTOŚĆ")
    a = ap.parse_args(argv)
    p = DEFAULT.with_(**B.parse_set(a.set)) if a.set else DEFAULT
    parts = build_all_dekor(p)
    for line in export(p, parts):
        print(line)
    if not a.no_preview:
        for f in previews(p, parts):
            print(f)


if __name__ == "__main__":
    main()
