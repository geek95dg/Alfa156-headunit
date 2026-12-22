"""Obrazek „co wyłamać po druku”: out/gcode_petg/03_podpory_do_wylamania.png.

Rysuje obie połówki ramy z góry wprost z G-code: część na szaro, podpory na pomarańczowo.
Użycie (z katalogu cad/headunit_mount, po bash slicer/gcode.sh):  python slicer/podpory.py
"""

from __future__ import annotations

import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402

GCODE = Path(__file__).resolve().parent.parent / "out" / "gcode_petg"
FILES = ("03A_rama_lewa", "03B_rama_prawa")
MOVE = re.compile(r"([XYE])(-?[\d.]+)")


def segments(path: Path) -> dict[str, set]:
    """Odcinki z wyciskaniem (bez brimu): {'part': {...}, 'support': {...}}."""
    out: dict[str, set] = {"part": set(), "support": set()}
    kind, x, y, e = None, 0.0, 0.0, 0.0
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(";TYPE:"):
            t = line[6:]
            kind = None if t in ("Skirt/Brim", "Custom") else "support" if t.startswith("Support") else "part"
        elif line.startswith("G92 E"):
            e = float(line[5:])
        elif line.startswith("G1 "):
            v = {k: float(n) for k, n in MOVE.findall(line)}
            nx, ny, ne = v.get("X", x), v.get("Y", y), v.get("E", e)
            if kind and ne > e and (nx, ny) != (x, y):
                out[kind].add((round(x, 1), round(y, 1), round(nx, 1), round(ny, 1)))
            x, y, e = nx, ny, ne
    return out


def main() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(14, 10), dpi=100)
    for ax, name in zip(axes, FILES):
        seg = segments(GCODE / f"{name}.gcode")
        if not seg["support"]:
            raise SystemExit(f"{name}: brak podpór w G-code")
        for kind, color, width in (("part", "#8a9099", 1.2), ("support", "#f07800", 1.6)):
            lines = [((a, b), (c, d)) for a, b, c, d in seg[kind]]
            ax.add_collection(LineCollection(lines, colors=color, linewidths=width))
        ax.autoscale()
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(name, fontsize=15)
    fig.suptitle("Pomarańczowe = podpory: wyłam je po druku (szare = rama, zostaje)", fontsize=18)
    fig.tight_layout()
    out = GCODE / "03_podpory_do_wylamania.png"
    fig.savefig(out)
    print(out.name)


if __name__ == "__main__":
    main()
