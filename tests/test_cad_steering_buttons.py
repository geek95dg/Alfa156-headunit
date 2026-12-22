"""Testy trzymaczy przycisków do drewnianej kierownicy (cad/steering_buttons/trzymacz.py)."""

from dataclasses import replace

import pytest

pytest.importorskip("build123d")

from build123d import Align, Cylinder, Face, Pos, Vector, Wire  # noqa: E402

from cad.steering_buttons import trzymacz as T  # noqa: E402

pytestmark = pytest.mark.timeout(300)
BMIN = (Align.CENTER, Align.CENTER, Align.MIN)


# nominał + skrajne długości gumki, bo prawdziwy wymiar dopiero zostanie zmierzony
@pytest.fixture(scope="module", params=[44.6, 41.0, 48.5])
def p(request):
    return replace(T.Params(), pad_len=request.param)


@pytest.fixture(scope="module")
def base(p):
    return T.build_base(p)


@pytest.fixture(scope="module")
def cap(p):
    return T.build_cap(p)


def _vol(s):
    return 0.0 if s is None else sum(q.volume for q in s.solids())


def test_single_valid_solids(base, cap):
    for s in (base, cap):
        assert s.is_valid and len(s.solids()) == 1


def test_nothing_collides(p, base, cap):
    rubber = T.mock_rubber(p)
    assert _vol(base & cap) < 1e-3
    assert _vol(base & rubber) < 1e-3
    assert _vol(cap & rubber) < 1e-3


def test_buttons_have_room_to_move_sideways(p, cap):
    rubber = T.mock_rubber(p)
    for dx, dy in ((0.3, 0), (-0.3, 0), (0, 0.3), (0, -0.3)):
        assert _vol(cap & (Pos(dx, dy, 0) * rubber)) < 1e-3


def test_buttons_stand_above_leather(p):
    for name in T.BUTTONS_PX:
        bb = T.button_face(p, name).bounding_box()
        for y in (bb.min.Y, bb.max.Y, bb.center().Y):
            assert 0.8 <= p.protrusion(y) <= 2.6


def test_screws_hold_and_do_not_reach_spoke(p, base, cap):
    outer = T.outer_face(p)
    for x, y in p.screws():
        # łeb schowany w nakładce i co najmniej 1 mm od krawędzi
        head = Face(Wire.make_circle(p.screw_head_d / 2 + 1.0)).moved(Pos(x, y, 0))
        assert (head & outer).area == pytest.approx(head.area, rel=1e-3)
        tip = T.head_z(p, y) - p.screw_len
        assert tip >= 0.6                      # koniec wkręta nad dnem otworu
        assert p.cap_z - tip >= 2.0            # min. 2 mm gwintu w podstawie
        assert not cap.is_inside(Vector(x, y, p.cap_z + 1))
        # pełny materiał 0,9 mm dookoła otworu pod wkręt
        z0 = p.cap_z - 1.5
        ring = Pos(x, y, z0) * (Cylinder(p.screw_pilot_d / 2 + 0.9, 1.4, align=BMIN)
                                - Cylinder(p.screw_pilot_d / 2, 1.4, align=BMIN))
        assert _vol(base & ring) == pytest.approx(ring.volume, rel=1e-2)
        assert base.is_inside(Vector(x, y, 0.3))   # otwór nieprzelotowy


def test_screw_heads_do_not_break_into_windows(p):
    for x, y in p.screws():
        head = Face(Wire.make_circle(p.screw_head_d / 2)).moved(Pos(x, y, 0))
        for name in T.BUTTONS_PX:
            assert head.distance_to(T.button_face(p, name)) - p.window_gap >= 0.8, name


def test_cable_exit_is_open_towards_hub(p, base):
    x0 = p.pt((0, 700))[0]
    for x in (x0 + 0.5 * k for k in range(1, 40)):
        assert not base.is_inside(Vector(x, p.cable_y, p.floor_t + 0.5))


def test_right_side_is_mirror(p, base):
    r = T.right(base)
    assert r.volume == pytest.approx(base.volume, rel=1e-6)
    assert r.bounding_box().min.X == pytest.approx(-base.bounding_box().max.X, abs=1e-3)


def test_prints_flat_without_supports(base, cap):
    for s in (base, cap):
        posed = T.print_pose(s)
        assert posed.bounding_box().min.Z == pytest.approx(0, abs=1e-6)
        flat = [f for f in posed.faces() if abs(f.center().Z) < 1e-4]
        assert sum(f.area for f in flat) > 400


def test_committed_files_match_default_params():
    """Pliki w out/ muszą pochodzić z bieżących parametrów (po zmianie uruchom trzymacz.py)."""
    from build123d import import_step
    for name, part in T.build_all(T.Params()).items():
        assert (T.OUT / f"{name}.stl").is_file()
        saved = import_step(str(T.OUT / f"{name}.step"))
        assert saved.volume == pytest.approx(part.volume, rel=1e-4), name
