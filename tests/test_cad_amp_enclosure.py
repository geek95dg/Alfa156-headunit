"""Testy obudowy wzmacniacza TDA7850 (cad/amp_enclosure/obudowa.py)."""

from itertools import combinations

import pytest

pytest.importorskip("build123d")

from build123d import Pos  # noqa: E402

from cad.amp_enclosure import obudowa as O  # noqa: E402

pytestmark = pytest.mark.timeout(300)


@pytest.fixture(scope="module")
def p():
    return O.Params()


@pytest.fixture(scope="module")
def parts(p):
    return O.build_all(p)


@pytest.fixture(scope="module")
def mocks(p):
    return {"radiator": O.mock_heatsink(p), "wentylator": O.mock_fan(p), **O.mock_amp(p)}


def _vol(s):
    return 0.0 if s is None else sum(q.volume for q in s.solids())


ENCLOSURE = ("10_podstawa", "11_nozki", "12_plyta_wzmacniacza", "13_pokrywa")


def test_valid_solids(parts):
    for n, s in parts.items():
        assert s.is_valid, n
        assert len(s.solids()) == (8 if n.startswith("14") else 1), n


def test_parts_do_not_collide(parts):
    for a, b in combinations(ENCLOSURE, 2):
        assert _vol(parts[a] & parts[b]) < 1e-3, (a, b)


@pytest.mark.parametrize("name", ENCLOSURE)
def test_electronics_do_not_touch_enclosure(parts, mocks, name):
    for n, m in mocks.items():
        assert _vol(parts[name] & m) < 1e-3, (name, n)


def test_hood_slides_down_over_amp(p, parts, mocks):
    """Pokrywa schodzi pionowo: w żadnym położeniu nie zahacza o płytkę ani płytę 12."""
    for dz in (3, 10, 25, 45):
        hood = Pos(0, 0, dz) * parts["13_pokrywa"]
        for s in (parts["10_podstawa"], parts["12_plyta_wzmacniacza"], mocks["zaciski"], mocks["czarne"]):
            assert _vol(hood & s) < 1e-3, dz


def test_heatsink_and_plate_drop_in(parts, mocks):
    for dz in (5, 15, 30):
        assert _vol(parts["10_podstawa"] & (Pos(0, 0, dz) * mocks["radiator"])) < 1e-3
        assert _vol(parts["10_podstawa"] & (Pos(0, 0, dz) * parts["12_plyta_wzmacniacza"])) < 1e-3


def test_heatsink_rests_only_on_tongues(p, parts, mocks):
    """Radiator opiera się na 4 języczkach, a kanały wkrętów trafiają w ich otwory."""
    contact = _vol(parts["10_podstawa"] & (Pos(0, 0, -0.5) * mocks["radiator"]))
    assert contact > 5
    screw = O.Rot(0, 0, 45) * O._cyl(p.hs_boss_r, 0, p.z_base - 1, p.z_shelf + 1, 3.0)
    for d in (-1.5, 0, 1.5):   # zapas na błąd odczytu promienia
        assert _vol(parts["10_podstawa"] & (Pos(d * 0.707, d * 0.707, 0) * screw)) < 1e-3


def test_pcb_screws_have_adjustment(p, parts):
    y0 = p.plate_y - p.plate_t - 1
    for sx in (-1, 1):
        for z in (p.pcb_z + 3, p.pcb_z + 3 + p.hole_dz):
            for dx, dz in ((0, -2), (0, 2), (-0.7, 0), (0.7, 0)):
                screw = Pos(sx * p.hole_dx / 2 + dx, y0, z + dz) * O.Rot(-90, 0, 0) * O.Cylinder(1.5, 6, align=O.CC)
                assert _vol(parts["12_plyta_wzmacniacza"] & screw) < 1e-3


def test_fits_mirror(p, parts):
    for n, s in parts.items():
        bb = O.print_pose(n, s).bounding_box()
        assert abs(bb.min.Z) < 1e-6
        assert bb.size.X <= 170 and bb.size.Y <= 170 and bb.size.Z <= 200, n
