"""Przejazdy bez wyciskania prowadzi z dala od klipsów na lewej krawędzi szkła.

Slicer nie wie o klipsach i potrafi przejechać nad nimi tuż nad szkłem (tak robi rama 03B:
z dolnego ramienia prosto na górne). Taki przejazd dostaje dwa punkty pośrednie w głębi stołu.
Użycie:  python slicer/omin_klipsy.py plik.gcode [...]   (zmienia pliki w miejscu)
"""

from __future__ import annotations

import re
import sys
from math import hypot
from pathlib import Path

CLIP_X = 10.0               # tyle klips zachodzi na szkło [mm]
CLIP_Y = (100.0, 140.0)     # pas na lewej krawędzi, w którym stoją oba klipsy [mm]
CLIP_Z = 20.0               # wyżej dysza i nawiew są już nad klipsami [mm]
KEEP = 24.0                 # przejazd bliżej niż tyle od klipsów dostaje objazd [mm]
DETOUR_X = 70.0             # objazd tędy [mm]
WORD = re.compile(r"([XYZE])(-?[\d.]+)")


def clip_distance(x0: float, y0: float, x1: float, y1: float) -> float:
    """Najmniejsza odległość odcinka od prostokąta klipsów (próbkowana co ok. 1 mm)."""
    n = max(1, int(hypot(x1 - x0, y1 - y0)))
    best = float("inf")
    for i in range(n + 1):
        x, y = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n
        best = min(best, hypot(max(x - CLIP_X, 0.0), max(CLIP_Y[0] - y, y - CLIP_Y[1], 0.0)))
    return best


def _moves(lines):
    """(nr linii, x0, y0, x1, y1, czy wyciska) ruchów w części wydruku, niżej niż CLIP_Z."""
    x = y = z = 0.0
    printing = False
    for i, line in enumerate(lines):
        if line.startswith(";TYPE:"):
            printing = printing or line != ";TYPE:Custom"
        elif line.startswith("; koniec"):
            return
        elif line.startswith("G1 "):
            v = {k: float(n) for k, n in WORD.findall(line.split(";")[0])}
            nx, ny, z = v.get("X", x), v.get("Y", y), v.get("Z", z)
            if printing and z < CLIP_Z and (nx, ny) != (x, y):
                yield i, x, y, nx, ny, "E" in v
            x, y = nx, ny


def travels_and_prints(path: Path):
    """Odcinki (x0, y0, x1, y1) wszystkich ruchów niżej niż CLIP_Z."""
    for _, x0, y0, x1, y1, _ in _moves(path.read_text(encoding="utf-8").splitlines()):
        yield x0, y0, x1, y1


def reroute(path: Path) -> int:
    """Dopisuje objazdy; zwraca ich liczbę."""
    lines = path.read_text(encoding="utf-8").splitlines()
    extra = {}
    for i, x0, y0, x1, y1, extruding in _moves(lines):
        # objazd tylko wtedy, gdy oba końce są dalej od klipsów niż sam przejazd
        ends = min(clip_distance(x0, y0, x0, y0), clip_distance(x1, y1, x1, y1))
        near = clip_distance(x0, y0, x1, y1)
        if not extruding and near < KEEP and near < ends - 1.0:
            extra[i] = [f"G1 X{DETOUR_X:g} Y{y0:.3f} F7200 ; objazd klipsow", f"G1 X{DETOUR_X:g} Y{y1:.3f}"]
    out = []
    for i, line in enumerate(lines):
        out += extra.get(i, []) + [line]
    if extra:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return len(extra)


def main() -> int:
    for name in sys.argv[1:]:
        n = reroute(Path(name))
        if n:
            print(f"  {Path(name).stem}: {n} przejazdów omija klipsy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
