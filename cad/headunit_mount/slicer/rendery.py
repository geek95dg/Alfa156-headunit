"""Rendery PNG obok gotowych G-code: out/gcode_petg*/<nazwa>.png dla każdego <nazwa>.gcode.

Obrazek pokazuje część w TEJ SAMEJ pozycji, w jakiej leży na stole drukarki:
  - z lewej: widok od przodu drukarki, lekko z góry,
  - z prawej: widok z góry na stół 220 x 220 ze szkłem 200 x 200 (dół obrazka = przód drukarki).
Geometria pochodzi z plików STL, z których powstał G-code; czas i zużycie z samego G-code.

Użycie (z katalogu cad/headunit_mount, po bash slicer/gcode.sh):
  python slicer/rendery.py
"""

from __future__ import annotations

import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import preview as V  # noqa: E402

# katalog z G-code -> katalog ze źródłowymi STL
SETS = {
    ROOT / "out/gcode_petg": ROOT / "out/druk_ender3",
    ROOT / "out/gcode_petg_dekor": ROOT / "out/dekor",
}
BED = 220.0                      # stół Ender-3 [mm]
GLASS = 200.0                    # szkło w lewym przednim rogu stołu [mm]
CENTER = (99.0, 100.0)           # środek części (gcode.sh: AT)
GLASS_RGB = (0.72, 0.84, 0.88)
BED_RGB = (0.86, 0.87, 0.89)
DEKOR_RGB = (0.62, 0.40, 0.24)   # 07 nie ma koloru w preview.COLORS
EXTRA = {"08_zaslepka_usb": ROOT / "out/fornir"}   # część spoza katalogu druk_ender3
COPIES = {"04_tulejka": 4}       # gcode.sh: --duplicate 4
COPY_PITCH = 12.0                # rozstaw kopii: Ø6 + odstęp PrusaSlicera 6 mm


def load_stl(path: Path):
    """Binarny STL -> (wierzchołki, trójkąty)."""
    raw = path.read_bytes()
    n = int.from_bytes(raw[80:84], "little")
    rec = np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)
    return rec["v"].reshape(-1, 3).astype(float), np.arange(3 * n).reshape(-1, 3)


def on_bed(v, f, copies: int):
    """Środek obrysu na środku szkła, spód na z = 0; ewentualnie 4 kopie w siatce 2 x 2."""
    lo, hi = v.min(0), v.max(0)
    v = v - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]] + [*CENTER, 0]
    if copies == 1:
        return v, f
    h = COPY_PITCH / 2
    offs = [(-h, -h, 0), (h, -h, 0), (-h, h, 0), (h, h, 0)]
    return np.vstack([v + o for o in offs]), np.vstack([f + k * len(v) for k in range(4)])


def box_top(x0, x1, y0, y1, z):
    """Poziomy prostokąt (2 trójkąty)."""
    return (np.array([[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]], float),
            np.array([[0, 1, 2], [0, 2, 3]]))


def gcode_info(path: Path) -> str:
    """Czas i masa z komentarzy PrusaSlicera."""
    txt = path.read_text(encoding="utf-8", errors="replace")
    t = re.search(r"^; estimated printing time \(normal mode\) = (.+)$", txt, re.M)
    g = re.search(r"^; filament used \[g\] = ([\d.]+)", txt, re.M)
    czas = re.sub(r"\s*\d+s$", "", t[1]).replace("h", " h").replace("m", " min") if t else "?"
    out = f"ok. {czas}, {float(g[1]):.0f} g" if g else f"ok. {czas}"
    return out + (", w druku dojdą podpory" if ";TYPE:Support" in txt else "")


def render_one(gcode: Path, stl: Path, color=None) -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    name = gcode.stem
    copies = COPIES.get(name, 1)
    v0, f0 = load_stl(stl)
    size = v0.max(0) - v0.min(0)
    if name.startswith("01"):        # gcode.sh: ROT=45
        c = np.sqrt(0.5)
        v0 = v0 @ np.array([[c, c, 0], [-c, c, 0], [0, 0, 1]])
    v, f = on_bed(v0, f0, copies)
    part = (v, f, color or V.COLORS.get(name[:2], DEKOR_RGB))

    # skala zbliżenia dobrana do wielkości części (małe łapacze też mają być czytelne)
    span = max(np.ptp(v, axis=0))
    near, near_ext, _ = V.render([part], view_dir=(-0.45, 1.0, -0.95), px_per_mm=1500 / span,
                                 margin=0.04 * span)
    bed = (*box_top(0, BED, 0, BED, -0.1), BED_RGB)
    glass = (*box_top(0, GLASS, 0, GLASS, -0.05), GLASS_RGB)
    top, top_ext, _ = V.render([bed, glass, part], view_dir=(0, 0, -1), up=(0, 1, 0), px_per_mm=4, margin=4)

    fig, (a, b) = plt.subplots(1, 2, figsize=(14, 7.2), dpi=100, width_ratios=(1.55, 1))
    a.imshow(near, extent=near_ext, interpolation="antialiased")
    b.imshow(top, extent=top_ext, interpolation="antialiased")
    a.set_title("Widok od przodu drukarki", fontsize=12)
    b.set_title("Na szkle 200 × 200 (niebieskie), widok z góry", fontsize=12)
    b.set_xlabel("▼ przód drukarki ▼", fontsize=12)
    for ax in (a, b):
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(False)
    dims = " × ".join(f"{x:.1f}".removesuffix(".0") for x in size) + " mm" + (f", {copies} szt." if copies > 1 else "")
    fig.suptitle(name, fontsize=22, fontweight="bold")
    fig.text(0.5, 0.885, f"{dims}  |  {gcode_info(gcode)}", ha="center", fontsize=13)
    fig.tight_layout(rect=(0, 0.03, 1, 0.9))
    out = gcode.with_suffix(".png")
    fig.savefig(out)
    plt.close(fig)
    return os.path.relpath(out, ROOT)


def main() -> None:
    jobs = [(g, EXTRA.get(g.stem, stl_dir) / f"{g.stem}.stl") for d, stl_dir in SETS.items() for g in sorted(d.glob("0[1-9]*.gcode"))]
    with ProcessPoolExecutor() as ex:
        for line in ex.map(render_one, *zip(*jobs)):
            print(line)


if __name__ == "__main__":
    main()
