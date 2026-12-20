"""Małe próbki pasowania (szybki wydruk 0,5–1,5 h każda) wycięte z prawdziwych części.

Do sprawdzenia przed drukiem całego kompletu:
  T1_rama_naroznik_dol_lewy   — róg ramy 03: kieszeń szyby, rant nad szybą, koniec otworu
                                 panelu przycisków (wysokość panelu 24 mm + luz), półka szyby
  T2_rama_naroznik_gora_prawy — przeciwny róg ramy: kieszeń szyby u góry, rowek pokrywy
                                 (przyłóż szybę do T1 i T2 naraz: luz na szerokość/wysokość)
  T3_rama_polka_usb           — środek półki pod panelem przycisków: kanały USB-C (oba
                                 lustrzane) i dolny łuk wycięcia pokrętła; postaw na niej
                                 panel z wpiętym wtykiem kątowym
  T5_rama_otwor_panelu_lewy   — niski (8 mm) wycinek przodu ramy: lewy koniec otworu panelu
                                 z zaokrąglonymi narożnikami (bar_corner_r); wsuń w niego
                                 lewy koniec paska od tyłu, licem do przodu
  T4_tuleja_pierscien         — 8-mm „plaster” tulei wkładki 01 (z żeberkami): wsuń w kieszeń
                                 DIN w aucie, sprawdź szerokość/wysokość i kanały języczków

Próbki leżą na stole NAJWIĘKSZĄ płaską ścianą (wygląd lica nie ma tu znaczenia, liczy się
stabilność na stole i brak podpór): T1 na lewym boku, T2 na wierzchu, T3 na spodzie,
T4 czołem w dół. Gotowe G-code (PLA, Ender-3): out/gcode_pla_probki/.

Geometria jest wycinana z brył z parts.py (te same parametry co komplet), więc wynik
próbki = wynik pełnej części. Użycie (z katalogu cad/headunit_mount, w venv):
    python testy_pasowania.py          # -> out/testy_pasowania/*.stl
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from build123d import Location, Rot, export_stl  # noqa: E402

import parts as P  # noqa: E402
from params import DEFAULT, Params  # noqa: E402

OUT = HERE / "out" / "testy_pasowania"
BIG = 1000.0


# ułożenie na stole (obrót z pozycji złożenia): największa płaska ściana w dół, bez podpór
POSES = {
    "T1": Rot(0, -90, 0),   # lewy bok ramy (-X) na stole
    "T2": Rot(180, 0, 0),   # wierzch ramy (+Z) na stole
    "T3": Rot(0, 0, 0),     # spód półki (z = 0) na stole
    "T4": Rot(90, 0, 0),    # czoło tulei (-Y) na stole
    "T5": Rot(90, 0, 0),    # lico ramy (-Y) na stole (sam rant + 5.5 mm w głąb)
}


def _flat(part, rot=POSES["T4"]):
    """Obrót ``rot`` i wyśrodkowanie na stole (z = 0)."""
    posed = rot * part
    bb = posed.bounding_box()
    return Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)) * posed


def samples(p: Params = DEFAULT) -> dict:
    """Próbki w pozycji złożenia (nazwa pliku -> bryła)."""
    # rama jak w komplecie Ender-3: bez górnej półki (osobna listwa 03C), z gniazdami na jej ogony
    frame = P.build_frame_tabless(p)
    insert = P.build_insert(p)
    W2 = p.frame_w / 2 + p.sand_allow + 1.0
    H = p.frame_h + p.sand_allow + 1.0
    zc = p.glass_z0 + 20.0          # nad półką szyby: widać kieszeń i dolną krawędź szyby
    out = {
        "T1_rama_naroznik_dol_lewy": frame & P.box(-W2, -W2 + 46.0, -BIG, BIG, -1.0, zc),
        "T2_rama_naroznik_gora_prawy": frame & P.box(W2 - 46.0, W2, -BIG, BIG, H - 36.0, H),
        # sama półka: środek ramy nad nią to otwarty otwór panelu (bez boków by się rozpadł)
        "T3_rama_polka_usb": frame & P.box(-45.0, 45.0, -BIG, BIG, -1.0, p.bar_z0 + 0.01),
        "T4_tuleja_pierscien": insert & P.box(-BIG, BIG, 10.0, 18.0, -BIG, BIG),
        "T5_rama_otwor_panelu_lewy": frame & P.box(-W2, -W2 + 40.0, -BIG, p.frame_y0 + 8.0,
                                                   -1.0, p.bar_open_z1 + 4.0),
    }
    return {k: P._single(v) for k, v in out.items()}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, part in samples().items():
        posed = _flat(part, POSES[name[:2]])
        bb = posed.bounding_box()
        path = OUT / f"{name}.stl"
        export_stl(posed, path, tolerance=0.05, angular_tolerance=0.2)
        print(f"  zapisano {path.relative_to(HERE)}  ({bb.size.X:.0f} × {bb.size.Y:.0f} × {bb.size.Z:.0f} mm)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
