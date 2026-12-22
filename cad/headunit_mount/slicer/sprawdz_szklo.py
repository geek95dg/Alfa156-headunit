"""Sprawdza, czy każdy ruch z wyciskaniem w G-code PETG mieści się na szkle 200 x 200 mm.

Szkło (lustro 4 mm) leży tak, że jego lewy przedni róg jest pod dyszą po bazowaniu (X0 Y0).
Użycie:  python slicer/sprawdz_szklo.py [katalog ...]   (domyślnie out/gcode_petg)
Kod wyjścia 1, gdy coś wychodzi poza szkło, linia czyszcząca dotyka wydruku
albo dysza podjeżdża za blisko klipsów na lewej krawędzi.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from omin_klipsy import clip_distance, travels_and_prints

GLASS = 200.0       # bok szkła [mm]
MARGIN = 3.0        # tyle od krawędzi szkła zostaje wolne (taśma mocująca) [mm]
CLIP_NEAR = 20.0    # najmniejsza dozwolona odległość dyszy od klipsów [mm]
OUT = Path(__file__).resolve().parent.parent / "out"
WORD = re.compile(r"([XYZE])(-?[\d.]+)")


def segments(path: Path):
    """(czy linia czyszcząca, x0, y0, x1, y1, z) każdego ruchu z wyciskaniem."""
    x = y = z = e = 0.0
    custom = True
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(";TYPE:"):
            custom = line == ";TYPE:Custom"
        elif line.startswith("G92"):
            e = dict(WORD.findall(line)).get("E", e)
            e = float(e)
        elif line.startswith("G1 "):
            v = {k: float(n) for k, n in WORD.findall(line)}
            nx, ny, z, ne = v.get("X", x), v.get("Y", y), v.get("Z", z), v.get("E", e)
            if ne > e and (nx, ny) != (x, y):
                yield custom, x, y, nx, ny, z
            x, y, e = nx, ny, ne


def _max_x(seg, ya: float, yb: float) -> float:
    """Największe X odcinka w pasie ya..yb (-inf, gdy odcinek jest poza pasem)."""
    _, x0, y0, x1, y1, _ = seg
    if y0 == y1:
        return max(x0, x1) if ya <= y0 <= yb else float("-inf")
    t = sorted(((ya - y0) / (y1 - y0), (yb - y0) / (y1 - y0)))
    t0, t1 = max(t[0], 0.0), min(t[1], 1.0)
    return max(x0 + t0 * (x1 - x0), x0 + t1 * (x1 - x0)) if t0 <= t1 else float("-inf")


def check(path: Path) -> bool:
    segs = list(segments(path))
    xs = [v for s in segs for v in (s[1], s[3])]
    ys = [v for s in segs for v in (s[2], s[4])]
    ok = min(xs + ys) >= MARGIN and max(xs + ys) <= GLASS - MARGIN
    # linia czyszcząca (pionowa, przy prawej krawędzi) nie może dotykać pierwszej warstwy
    purge = [s for s in segs if s[0]]
    px, y0, y1 = min(s[1] for s in purge), min(s[2] for s in purge), max(s[2] for s in purge)
    gap = px - max(_max_x(s, y0 - 1, y1 + 1) for s in segs if not s[0] and s[5] < 0.6)
    clip = min(clip_distance(*m) for m in travels_and_prints(path))
    ok = ok and gap >= 1.0 and clip >= CLIP_NEAR
    print(f"{'OK  ' if ok else 'ŹLE '}{path.stem}: X {min(xs):.1f}–{max(xs):.1f}, Y {min(ys):.1f}–{max(ys):.1f}, "
          f"od linii czyszczącej {gap:.1f} mm, od klipsów {clip:.0f} mm")
    return ok


def main() -> int:
    dirs = [Path(a) for a in sys.argv[1:]] or [OUT / "gcode_petg"]
    return 0 if all([check(g) for d in dirs for g in sorted(d.glob("0[1-9]*.gcode"))]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
