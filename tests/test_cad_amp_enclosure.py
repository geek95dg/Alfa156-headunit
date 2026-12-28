"""Testy obudowy płytki TDA7850 i maskownicy wentylatora (cad/amp_enclosure/obudowa.py)."""

from itertools import combinations

import pytest

pytest.importorskip("build123d")

from build123d import Pos  # noqa: E402

from cad.amp_enclosure import obudowa as O  # noqa: E402

pytestmark = pytest.mark.timeout(300)
BOX = ("15_rama", "16_plyta", "17_pokrywa")


@pytest.fixture(scope="module")
def p():
    return O.Params()


@pytest.fixture(scope="module")
def parts(p):
    return O.build_all(p)


@pytest.fixture(scope="module")
def mocks(p):
    return {"radiator": O.mock_heatsink(p), **O.mock_amp(p)}


def _vol(s):
    return 0.0 if s is None else sum(q.volume for q in s.solids())


def test_valid_single_solids(parts):
    for n, s in parts.items():
        assert s.is_valid and len(s.solids()) == 1, n


def test_parts_do_not_collide(parts):
    for a, b in combinations(BOX, 2):
        assert _vol(parts[a] & parts[b]) < 1e-3, (a, b)


@pytest.mark.parametrize("name", BOX)
def test_electronics_do_not_touch_enclosure(parts, mocks, name):
    for n, m in mocks.items():
        assert _vol(parts[name] & m) < 1e-3, (name, n)


def test_hood_and_plate_slide_down(parts, mocks):
    for dz in (3, 10, 25, 45):
        hood = Pos(0, 0, dz) * parts["17_pokrywa"]
        for s in (parts["15_rama"], parts["16_plyta"], mocks["zaciski"], mocks["czarne"], mocks["zlacza"]):
            assert _vol(hood & s) < 1e-3, dz
        for s in (parts["16_plyta"], mocks["plytka"], mocks["dystanse"], mocks["zaciski"], mocks["czarne"]):
            assert _vol(parts["15_rama"] & (Pos(0, 0, dz) * s)) < 1e-3, dz


def test_heatsink_screws_reach_channels(p, parts):
    """Wkręt i jego łeb mieszczą się też przy błędzie odczytu promienia kanałów 1,5 mm."""
    for k in range(4):
        for d in (-1.5, 0, 1.5):
            at = O.Rot(0, 0, 45 + 90 * k) * Pos(p.hs_boss_r + d, 0, 0)
            assert _vol(parts["15_rama"] & (at * O._cyl(0, 0, -1, 9, 3.0))) < 1e-3
            head = at * O._cyl(0, 0, p.frame_t, p.frame_t + 3, 5.5)
            for n in BOX:
                assert _vol(parts[n] & head) < 1e-3, (n, k, d)


def test_pcb_screws_have_adjustment(p, parts):
    z = p.pcb_z + 3 + p.hole_dz
    for sx in (-1, 1):
        for dx, dz in ((0, -2), (0, 2), (-0.7, 0), (0.7, 0)):
            at = Pos(sx * p.hole_dx / 2 + dx, p.plate_y - p.plate_t - 1, z + dz) * O.Rot(-90, 0, 0)
            assert _vol(parts["16_plyta"] & (at * O.Cylinder(1.5, 6, align=O.CC))) < 1e-3


def test_guard_snaps_behind_the_step(p, parts):
    guard, fan = O.guard_in_place(p, parts["18_maskownica"]), O.mock_fan(p)
    assert _vol(guard & fan) < 0.5                                  # założona nie wbija się w wentylator
    assert _vol((Pos(0, 0, -1.2) * guard) & fan) > 5                # a zaczepy nie dają jej zejść
    # kratka jest odsunięta od łopatek o guard_gap
    assert _vol((Pos(0, 0, p.guard_gap - 0.1) * guard) & O._cyl(0, 0, -p.hs_h - p.fan_h, 0, 80)) < 1e-3


def test_guard_fingers_bend_without_cracking(p):
    """Belka wspornikowa: odkształcenie palca przy wciskaniu poniżej 3,6 % (PETG pęka powyżej ok. 4 %)."""
    length = p.guard_gap + p.fan_rim_h + p.guard_fit
    assert 1.5 * p.guard_wall * p.guard_hook / length**2 < 0.036


def test_fits_mirror(parts):
    for n, s in parts.items():
        bb = O.print_pose(n, s).bounding_box()
        assert abs(bb.min.Z) < 1e-6
        assert bb.size.X <= 170 and bb.size.Y <= 170, n
