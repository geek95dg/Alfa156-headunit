"""Generator plików obudowy: STL (do druku) + STEP (do Fusion 360) + podglądy PNG.

Użycie (z katalogu cad/headunit_mount, w venv z requirements.txt):
    python build.py                 # wszystko -> out/ i out/preview/
    python build.py --split         # rama w dwóch połówkach (split_frame=True)
    python build.py --no-preview    # bez renderowania PNG (szybciej)
    python build.py --set side_edge_y=33 --set usb_c_x=-40   # nadpisanie parametrów
    python build.py --set ear_low_xs=-42,49                  # krotki: wartości po przecinku

Pliki (nazwa zaczyna się od numeru części = kolejność montażu, patrz parts.PARTS):
  out/NN_<część>.step   — w UKŁADZIE ZŁOŻENIA (tak otwieraj w Fusion: części do siebie pasują)
  out/NN_<część>.stl    — w ORIENTACJI DO DRUKU (prosto do Cury)
  out/00_zlozenie.step  — wszystkie części + makiety ekranu, panelu, kieszeni, śrub (do sprawdzania)
  out/LISTA_CZESCI.txt  — numer, nazwa, ilość, plik, ułożenie i obrys na stole
  out/opcja_rama_dzielona/03A_rama_lewa.*, 03B_rama_prawa.* — rama w dwóch połówkach
  out/druk_ender3/      — KOMPLET STL do druku na Ender-3 (stół 220 x 220): połówki ramy
                          03A/03B i pokrywy 05A/05B, nośnik 06 obrócony po przekątnej stołu;
                          + STEP pokrywy dzielonej (05A/05B) do Fusion
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import fields
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from build123d import Compound, Part, export_step, export_stl  # noqa: E402

import parts as P  # noqa: E402
from params import DEFAULT, Params  # noqa: E402

OUT = HERE / "out"
PREVIEW = OUT / "preview"


# ----------------------------------------------------------------------
# Makiety (nie drukujemy — tylko do podglądu i kontroli kolizji)
# ----------------------------------------------------------------------
def mock_screen(p: Params) -> Part:
    gz = (p.glass_z0 + p.glass_z1) / 2
    y = p.glass_front_y
    glass = P.box(-p.glass_w / 2, p.glass_w / 2, y, y + p.glass_t, gz - p.glass_h / 2, gz + p.glass_h / 2)
    plate = P.box(-p.plate_w / 2, p.plate_w / 2, y + p.glass_t, y + p.glass_to_plate,
                  gz - p.plate_h / 2, gz + p.plate_h / 2)
    # płytka sterownika (widok z tyłu -> lustro)
    cx = p.glass_w / 2
    pcb = P.box(cx - p.pcb_x1, cx - p.pcb_x0, y + p.glass_to_plate, y + p.module_t - 2,
                p.glass_z1 - p.pcb_y1, p.glass_z1 - p.pcb_y0)
    shape = glass + plate + pcb
    for x, z in p.standoffs():
        shape = shape + P.cyl_y(x, z, 6.5, y + p.glass_to_plate - 0.1, y + p.standoff_tip)
    return shape


def mock_plug(p: Params, x: float | None = None) -> Part:
    """Wtyk USB-C kątowy wpięty w spód panelu (korpus skierowany do tyłu), oś w ``x``
    (domyślnie usb_c_x)."""
    x = p.usb_c_x if x is None else x
    yc = p.bar_front_y + p.usb_c_y
    return P.box(x - p.usb_plug_w / 2, x + p.usb_plug_w / 2, yc - p.usb_plug_l / 2,
                 yc + p.usb_plug_run, p.bar_z0 - p.usb_plug_h, p.bar_z0)


def mock_bar(p: Params, bracket: bool = True, plug: bool = False) -> Part:
    y0 = p.bar_front_y
    bar = P.box(-p.bar_w / 2, p.bar_w / 2, y0, y0 + p.bar_d, p.bar_z0, p.bar_z0 + p.bar_h)
    # kanał gniazda T (otwarty od dołu) na łby śrub uchwytu
    if p.bar_head_room > 0:
        hw = p.bar_head_room_w / 2
        for s in (-1, 1):
            bx = s * p.bracket_hole_spacing / 2
            bar = bar - P.box(bx - hw, bx + hw, p.bar_back_y - p.bar_head_room, p.bar_back_y + 1,
                              p.bar_z0 - 1, p.bracket_cz + p.bracket_screw_head_d / 2 + 1.0)
    bar = bar + P.cyl_y(0, p.knob_cz, p.knob_d, y0 - p.knob_protrusion, y0 + 0.01)
    bw, bh = 32.0, 18.0
    for i in range(3):
        for s in (-1, 1):
            x = s * (p.bar_w / 2 - 6 - bw / 2 - i * (bw + 4))
            bar = bar + P.box(x - bw / 2, x + bw / 2, y0 - p.button_protrusion, y0 + 0.01,
                              p.knob_cz - bh / 2, p.knob_cz + bh / 2)
    if plug:
        # przy usb_c_mirror wtyk w KAŻDYM możliwym gnieździe (strona nieznana) — sprawdzamy oba
        for x in P.usb_socket_xs(p):
            bar = bar + mock_plug(p, x)
    if bracket:
        bar = bar + mock_bracket(p)
    return bar


def mock_bracket(p: Params, heads: bool = True) -> Part:
    """Uchwyt 175 x 16 (z 2 otworami Ø5) przykręcony do przodu nośnika (06),
    razem z łbami śrub M4 (stoją przed uchwytem, chowają się w gnieździe T panelu)."""
    br = P.box(-p.bracket_w / 2, p.bracket_w / 2, p.bar_back_y, p.carrier_y0,
               p.bracket_cz - p.bracket_h / 2, p.bracket_cz + p.bracket_h / 2)
    for s in (-1, 1):
        br = br - P.cyl_y(s * p.bracket_hole_spacing / 2, p.bracket_cz, p.bracket_hole_d,
                          p.bar_back_y - 1, p.carrier_y0 + 1)
    if heads and p.bracket_screw_head_h > 0:
        for s in (-1, 1):
            br = br + P.cyl_y(s * p.bracket_hole_spacing / 2, p.bracket_cz, p.bracket_screw_head_d,
                              p.bar_back_y - p.bracket_screw_head_h, p.bar_back_y + 0.01)
    return br


def mock_bar_only(p: Params, plug: bool = False) -> Part:
    """Sam panel (bez uchwytu) — do pokazania nasuwania z góry."""
    return mock_bar(p, bracket=False, plug=plug)


def mock_dash(p: Params, edge_y: float | None = None, brow: bool = True) -> Part:
    """Makieta kieszeni w Alfie 156 wg pomiarów właściciela (nie drukujemy):

    - otwór din_w x din_h w licu (y = 0), dno z = 0, sufit zamknięty,
    - GÓRNY daszek ramki dekoracyjnej nad otworem (z > din_h) wystaje do y = -brow_protrusion
      i ciągnie się w górę (ramka zegarów — pierścienie zegarów są wgłębione, pomijamy),
    - ścianki boczne tylko do głębokości ``edge_y`` (domyślnie side_edge_y), potem krawędź
      i wolne miejsce na boki,
    - półka pod otworem (uszy dolne 01 + wkręty) i języczki w górnych narożnikach,
    - panel na dole kieszeni w y = panel_y (rozpórka tylna 01)."""
    ey = p.side_edge_y if edge_y is None else edge_y
    W, top, w2 = 300.0, 230.0, p.din_w / 2
    back = p.panel_y + 10.0
    dash = P.box(-W / 2, W / 2, 0, 12.0, -60.0, 0)                        # pod otworem (półka)
    dash = dash + P.box(-W / 2, W / 2, 0, back, -6.0, 0)                  # dno kieszeni
    dash = dash + P.box(-w2 - 40, w2 + 40, 0, back, p.din_h, p.din_h + 4)  # sufit (zamknięty)
    if brow:
        dash = dash + P.box(-W / 2, W / 2, -p.brow_protrusion, 12.0, p.din_h, top)  # daszek + ramka zegarów
    for s in (-1, 1):
        x0, x1 = sorted((s * w2, s * (w2 + p.side_edge_t)))
        dash = dash + P.box(x0, x1, 0, ey, 0, p.din_h)                     # ścianka boczna do krawędzi
        x0, x1 = sorted((s * (w2 + p.side_edge_t), s * W / 2))
        dash = dash + P.box(x0, x1, 0, 4.0, 0, p.din_h)                    # lico obok otworu
        x0, x1 = sorted((s * (w2 - p.corner_tab_w), s * w2))
        dash = dash + P.box(x0, x1, 0, p.corner_tab_t, p.din_h - p.corner_tab_h, p.din_h)  # języczek
    dash = dash + P.box(-60, 60, p.panel_y, p.panel_y + 4.0, 0, p.panel_h)  # panel na dole
    for x, z in p.ears_top() + p.ears_low():                              # istniejące otwory
        dash = dash - P.cyl_y(x, z, 3.0, -1, 13.0)
    return dash


def mock_claw_screws(p: Params) -> list[Part]:
    """Śruby M4 łapaczy (łeb w gnieździe, nakrętka samokontrująca na końcu) — makieta."""
    out = []
    for s in (-1, 1):
        x, z = p.claw_axis(s)
        y0 = p.claw_seat_y
        y_end = y0 + p.claw_screw_l - p.nylock_proud          # nakrętka DIN 985 z gwintem wystającym
        out.append(P.cyl_y(x, z, 7.0, y0 - 4.0, y0) + P.cyl_y(x, z, 3.9, y0, y0 + p.claw_screw_l)
                   + P.cyl_y(x, z, 7.6, y_end - p.jam_nut_h, y_end))
    return out


def mock_bumper_feet(p: Params) -> list[Part]:
    """Gumowe nóżki M4 odbojników (ustawione na stole): trzpień M4 w tulei 05 + guma, czoło
    w bumper_face_y (wcisk bumper_preload w czoło daszka)."""
    out = []
    y_boss = p.cover_back_y + p.bumper_boss_l
    yf = p.bumper_face_y
    for s in (-1, 1):
        x = s * p.bumper_x
        out.append(P.cyl_y(x, p.bumper_z, 3.9, y_boss - 8.0, yf - 3.0)
                   + P.cyl_y(x, p.bumper_z, p.bumper_foot_d, yf - 3.0, yf))
    return out


def mock_brace(p: Params, tip: float | None = None) -> Part:
    """Rozpórka tylna: śruba M4 (DIN 912) łbem do przodu + gumowa nakładka na końcu; ``tip`` = Y
    końca nakładki (domyślnie oparta o panel w panel_y)."""
    tip = p.panel_y if tip is None else tip
    y1 = tip - p.brace_cap_l
    y0 = y1 - p.brace_screw_l
    return (P.cyl_y(p.brace_x, p.brace_z, p.brace_head_d, y0 - p.brace_head_h, y0)
            + P.cyl_y(p.brace_x, p.brace_z, 3.9, y0 - 0.01, y1)
            + P.cyl_y(p.brace_x, p.brace_z, 9.0, y1, tip))


# ----------------------------------------------------------------------
def export_all(p: Params, parts: dict[str, Part], out: Path = OUT) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, part in parts.items():
        step = out / f"{name}.step"
        stl = out / f"{name}.stl"
        part.label = name
        export_step(part, step)
        export_stl(P.print_pose(name, part), stl, tolerance=0.05, angular_tolerance=0.2)
        written += [step, stl]
    # złożenie: części + pozostałe tulejki + makiety
    children = []
    for name, part in parts.items():
        part.label = name
        children.append(part)
    for i, (x, z) in enumerate(p.standoffs()[1:], start=2):
        s = P.build_spacer(p, x, z)
        s.label = f"{P.TULEJKA}_{i}"
        children.append(s)
    mocks = [("MAKIETA_ekran", mock_screen(p)), ("MAKIETA_panel", mock_bar(p)),
             ("MAKIETA_kieszen", mock_dash(p)), ("MAKIETA_rozporka", mock_brace(p))]
    mocks += [(f"MAKIETA_sruba_lapacza_{i}", m) for i, m in enumerate(mock_claw_screws(p), start=1)]
    mocks += [(f"MAKIETA_nozka_odbojnika_{i}", m) for i, m in enumerate(mock_bumper_feet(p), start=1)]
    for label, m in mocks:
        m.label = label
        children.append(m)
    asm = Compound(children=children, label="obudowa_headunit_alfa156")
    path = out / f"{P.ZLOZENIE}.step"
    export_step(asm, path)
    written.append(path)
    return written


ENDER_BRIM = {"03": 8.0}   # brim [mm] użyty przy sprawdzaniu stołu (rama: 8 mm, reszta: brim_margin)


def export_ender(p: Params, out: Path) -> list[Path]:
    """out/druk_ender3/: komplet STL ułożony na stole 220 x 220 (+ STEP pokrywy dzielonej)."""
    sub = out / P.ENDER_DIR
    sub.mkdir(parents=True, exist_ok=True)
    written = []
    for name, part in P.ender_set(p).items():
        part.label = name
        posed = P.bed_pose(name, part, p, ENDER_BRIM.get(P.part_number(name)))
        stl = sub / f"{name}.stl"
        export_stl(posed, stl, tolerance=0.05, angular_tolerance=0.2)
        written.append(stl)
        if name in (P.POKRYWA_L, P.POKRYWA_P):
            step = sub / f"{name}.step"
            export_step(part, step)
            written.append(step)
    return written


def ender_rows(p: Params) -> list[str]:
    """Sekcja LISTA_CZESCI.txt: co drukować na Ender-3 i jak to leży na stole."""
    lines = ["", f"Druk na Ender-3 (stół {p.bed_x:g} × {p.bed_y:g} mm) — pliki z {P.ENDER_DIR}/, PETG:", ""]
    for name, part in P.ender_set(p).items():
        qty, pose = P.PARTS[name]
        brim = ENDER_BRIM.get(P.part_number(name), p.brim_margin)
        flat = P.print_pose(name, part).bounding_box()
        deg = P.bed_angle(flat.size.X, flat.size.Y, p, brim)
        turn = f", obrócony o {deg:g}° na stole" if deg else ""
        lines.append(f"  {P.part_tag(name):4s} {P.part_title(name)} × {qty} — {pose}{turn} "
                     f"({flat.size.X:.0f} × {flat.size.Y:.0f} × {flat.size.Z:.0f} mm)")
    lines += ["", "03A+03B: złącze jaskółczy ogon + wkręt 3×10 od dołu; 05A+05B: wpusty w płycie, "
                  "sklej (każda część ma własne wkręty do ramy)."]
    return lines


def write_parts_list(parts: dict[str, Part], out: Path, split: dict[str, Part] | None = None,
                     p: Params | None = None) -> Path:
    """out/LISTA_CZESCI.txt: nr, nazwa, szt., plik, ułożenie do druku i obrys na stole."""
    rows = [("Nr", "Część", "Szt.", "Plik (STL do druku / STEP do Fusion)", "Ułożenie na stole",
             "Obrys X × Y × wys. [mm]")]

    def row(name: str, part: Part, path: str) -> None:
        qty, pose = P.PARTS[name]
        bb = P.print_pose(name, part).bounding_box()
        rows.append((P.part_tag(name), P.part_title(name), str(qty), path, pose,
                     f"{bb.size.X:.1f} × {bb.size.Y:.1f} × {bb.size.Z:.1f}"))

    for name, part in parts.items():
        row(name, part, f"{name}.stl/.step")
    for name, part in (split or {}).items():
        row(name, part, f"{P.SPLIT_DIR}/{name}.stl/.step")
    rows.append((P.part_tag(P.ZLOZENIE), "Złożenie (wszystko + makiety, nie drukować)", "—",
                 f"{P.ZLOZENIE}.step", "—", "—"))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["Lista części obudowy (numer = kolejność montażu; szczegóły w README.md)", ""]
    for k, r in enumerate(rows):
        lines.append("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
        if k == 0:
            lines.append("  ".join("-" * w for w in widths))
    if split:
        lines += ["", f"03 drukuj ALBO w całości ({P.RAMA}, tylko stół ≥ 270 mm), ALBO jako 03A + 03B "
                      f"z {P.SPLIT_DIR}/."]
    if p is not None:
        lines += ender_rows(p)
    path = out / "LISTA_CZESCI.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def parse_set(items: list[str]) -> dict:
    """Zamienia ['nazwa=wartość', ...] na słownik parametrów (ValueError przy błędzie)."""
    kw = {}
    names = {f.name for f in fields(Params)}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--set wymaga postaci NAZWA=WARTOŚĆ, jest: {item!r}")
        k, v = (t.strip() for t in item.split("=", 1))
        if k not in names:
            raise ValueError(f"nieznany parametr {k!r} (lista w params.py)")
        cur = getattr(DEFAULT, k)
        try:
            if isinstance(cur, bool):
                kw[k] = v.lower() in ("1", "true", "tak")
            elif isinstance(cur, tuple):
                kw[k] = tuple(float(t) for t in v.replace(";", ",").split(",") if t.strip())
            else:
                kw[k] = type(cur)(v)
        except ValueError:
            raise ValueError(f"zła wartość dla {k}: {v!r}") from None
    return kw


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", action="store_true", help="rama w dwóch połówkach")
    ap.add_argument("--no-preview", action="store_true", help="bez podglądów PNG")
    ap.add_argument("--out", default=str(OUT), help="katalog wyjściowy")
    ap.add_argument("--set", action="append", default=[], metavar="NAZWA=WARTOŚĆ",
                    help="nadpisz parametr z params.py (można wiele razy)")
    a = ap.parse_args(argv)

    try:
        kw = parse_set(a.set)
    except ValueError as e:
        ap.error(str(e))
    if a.split:
        kw["split_frame"] = True
    p = DEFAULT.with_(**kw)
    try:
        P.usb_layouts(p)
    except ValueError as e:
        ap.error(str(e))

    out = Path(a.out)
    print(f"Rama {p.frame_w:.2f} x {p.frame_h:.2f} x {p.frame_d:.2f} mm, "
          f"głębokość wnęki za szybą {p.cavity_depth:.1f} mm, tulejki {p.spacer_len:.2f} mm")
    parts = P.build_all(p)
    for f in export_all(p, parts, out):
        print("  zapisano", f.relative_to(out.parent) if out.parent in f.parents else f)
    split = None
    if not p.split_frame:
        # wariant awaryjny: rama dzielona 03A + 03B (gdy brim się nie mieści) — zawsze gotowy w podkatalogu
        ps = p.with_(split_frame=True)
        sub = out / P.SPLIT_DIR
        sub.mkdir(parents=True, exist_ok=True)
        split = dict(zip((P.RAMA_L, P.RAMA_P), P.build_frame(ps)))
        for name, part in split.items():
            part.label = name
            export_step(part, sub / f"{name}.step")
            export_stl(P.print_pose(name, part), sub / f"{name}.stl", tolerance=0.05, angular_tolerance=0.2)
            print("  zapisano", sub.name + "/" + name + ".step/.stl")
    if not (p.split_frame or p.split_cover):
        for f in export_ender(p, out):
            print("  zapisano", P.ENDER_DIR + "/" + f.name)
    print("  zapisano", write_parts_list(parts, out, split, p).name)
    if not a.no_preview:
        import preview
        for f in preview.render_all(p, parts, out / "preview"):
            print("  podgląd ", f.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
