"""Generator plików obudowy: STL (do druku) + STEP (do Fusion 360) + podglądy PNG.

Użycie (z katalogu cad/headunit_mount, w venv z requirements.txt):
    python build.py                 # wszystko -> out/ i out/preview/
    python build.py --split         # rama w dwóch połówkach (split_frame=True)
    python build.py --no-preview    # bez renderowania PNG (szybciej)
    python build.py --set decor_offset=5 --set usb_c_x=-40   # nadpisanie parametrów
    python build.py --set side_holes_y=72,92                  # krotki: wartości po przecinku

Pliki:
  out/<część>.step  — w UKŁADZIE ZŁOŻENIA (tak otwieraj w Fusion: części do siebie pasują)
  out/<część>.stl   — w ORIENTACJI DO DRUKU (prosto do Cury)
  out/zlozenie.step — wszystkie części + makiety ekranu, panelu i kieszeni (do sprawdzania)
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
    """Uchwyt 175 x 16 (z 2 otworami Ø5) przykręcony do przodu nośnika (Część 2d),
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


def mock_dash(p: Params) -> Part:
    """Fragment deski z kieszenią DIN i ramką dekoracyjną."""
    W, H = 300.0, 230.0
    dash = P.box(-W / 2, W / 2, 0, 40, -30, H - 30)
    dash = dash - P.box(-p.din_w / 2, p.din_w / 2, -1, 41, 0, p.din_h)
    trim = P.box(-p.din_w / 2 - 10, p.din_w / 2 + 10, -p.decor_offset, 0, -10, p.din_h + 10)
    trim = trim - P.box(-p.din_w / 2, p.din_w / 2, -p.decor_offset - 1, 1, 0, p.din_h)
    return dash + trim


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
        s.label = f"czesc2c_tulejka_{i}"
        children.append(s)
    for label, m in (("MAKIETA_ekran", mock_screen(p)), ("MAKIETA_panel", mock_bar(p))):
        m.label = label
        children.append(m)
    asm = Compound(children=children, label="obudowa_headunit_alfa156")
    path = out / "zlozenie.step"
    export_step(asm, path)
    written.append(path)
    return written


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
    if not p.split_frame:
        # wariant awaryjny: rama dzielona (gdy brim się nie mieści) — zawsze gotowy w podkatalogu
        ps = p.with_(split_frame=True)
        sub = out / "opcja_rama_dzielona"
        sub.mkdir(parents=True, exist_ok=True)
        for name, part in zip(("czesc2_rama_lewa", "czesc2_rama_prawa"), P.build_frame(ps)):
            part.label = name
            export_step(part, sub / f"{name}.step")
            export_stl(P.print_pose(name, part), sub / f"{name}.stl", tolerance=0.05, angular_tolerance=0.2)
            print("  zapisano", sub.name + "/" + name + ".step/.stl")
    if not a.no_preview:
        import preview
        for f in preview.render_all(p, parts, out / "preview"):
            print("  podgląd ", f.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
