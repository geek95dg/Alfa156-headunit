"""Krążki przeciw odklejaniu rogów („mouse ears”) dodawane do STL tylko na czas cięcia.

PETG kurczy się przy stygnięciu i podnosi rogi dużych części. Krążek na każdym rogu
(grubość 2 warstw) powiększa powierzchnię, która trzyma się stołu; po druku odcina się go
razem z brimem. Tylko do części BEZ podpór: nad krążkiem slicer nie stawia podpór od stołu.
Pliki w out/druk_ender3/ zostają bez krążków.

Użycie:  python slicer/krazki.py <wejście.stl> <wyjście.stl>
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

RADIUS = 10.0       # promień krążka [mm]
INSET = 4.0         # środek krążka tyle do wewnątrz od rogu (w X i Y)
HEIGHT = 0.48       # pierwsza warstwa 0,28 + druga 0,2
SIDES = 48
REC = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])


def read_stl(path: Path) -> np.ndarray:
    """Trójkąty (n, 3, 3) z binarnego STL."""
    raw = path.read_bytes()
    return np.frombuffer(raw, REC, int.from_bytes(raw[80:84], "little"), 84)["v"].astype(float)


def corners(tri: np.ndarray) -> list[tuple[float, float, int, int]]:
    """4 rogi spodu części: (x, y, znak x, znak y) punktów najdalej wysuniętych po skosie."""
    v = tri.reshape(-1, 3)
    foot = v[v[:, 2] < v[:, 2].min() + 1.5][:, :2]     # 1.5: rogi nad fazką/zaokrągleniem spodu
    out = []
    for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        x, y = foot[np.argmax(foot @ (sx, sy))]
        out.append((float(x), float(y), sx, sy))
    return out


def disc(cx: float, cy: float, z: float) -> np.ndarray:
    """Zamknięty walec (trójkąty zwrócone na zewnątrz)."""
    a = np.linspace(0, 2 * np.pi, SIDES, endpoint=False)
    p = np.c_[cx + RADIUS * np.cos(a), cy + RADIUS * np.sin(a)]
    out = []
    for i in range(SIDES):
        (x0, y0), (x1, y1) = p[i], p[(i + 1) % SIDES]
        b0, b1, t0, t1 = (x0, y0, z), (x1, y1, z), (x0, y0, z + HEIGHT), (x1, y1, z + HEIGHT)
        out += [[(cx, cy, z), b1, b0], [(cx, cy, z + HEIGHT), t0, t1], [b0, b1, t1], [b0, t1, t0]]
    return np.array(out)


def main() -> None:
    src, dst = map(Path, sys.argv[1:3])
    tri = read_stl(src)
    z = tri[..., 2].min()
    parts = [tri] + [disc(x - sx * INSET, y - sy * INSET, z) for x, y, sx, sy in corners(tri)]
    tri = np.concatenate(parts)
    rec = np.zeros(len(tri), REC)
    rec["v"] = tri                       # normalne = 0: slicer liczy je sam z kolejności punktów
    dst.write_bytes(bytes(80) + len(tri).to_bytes(4, "little") + rec.tobytes())


if __name__ == "__main__":
    main()
