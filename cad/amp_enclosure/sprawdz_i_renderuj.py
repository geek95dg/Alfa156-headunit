"""Sprawdza G-code obudowy wzmacniacza (czy mieści się na lustrze) i robi rendery PNG obok plików.

Użycie (po bash gcode.sh, który sam to uruchamia):  python sprawdz_i_renderuj.py
"""

from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "headunit_mount" / "slicer")]

from obudowa import COL  # noqa: E402
from rendery import render_one  # noqa: E402
from sprawdz_szklo import check  # noqa: E402


def main() -> int:
    files = sorted((HERE / "out/gcode_petg").glob("1[0-4]_*.gcode"))
    ok = all([check(g) for g in files])
    stl = [HERE / "out" / f"{g.stem}.stl" for g in files]
    with ProcessPoolExecutor(4) as ex:
        list(ex.map(render_one, files, stl, [COL[g.stem[:2]] for g in files]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
