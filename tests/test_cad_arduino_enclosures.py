"""Testy obudów Pro Micro (32U4) i Nano (328PB) (cad/arduino_enclosures/obudowy.py)."""

from itertools import combinations

import pytest

pytest.importorskip("build123d")

from build123d import Pos  # noqa: E402

from cad.arduino_enclosures import obudowy as O  # noqa: E402

pytestmark = pytest.mark.timeout(300)


@pytest.fixture(scope="module", params=O.BOARDS, ids=lambda p: p.key)
def p(request):
    return request.param


@pytest.fixture(scope="module")
def base(p):
    return O.build_base(p)


@pytest.fixture(scope="module")
def lid(p):
    return O.build_lid(p)


def _vol(s):
    return 0.0 if s is None else sum(q.volume for q in s.solids())


def test_valid_solids(p, base, lid):
    for s in (base, lid, O.build_stop(p)):
        assert s.is_valid
        assert len(s.solids()) == 1


def test_board_fits_at_every_length(p, base, lid):
    """Najkrótszy, typowy i najdłuższy klon: nic się nie przenika, a śruba trafia w rowek docisku."""
    for n in (p.len_min, p.pcb_len, p.len_max):
        parts = {"podstawa": base, "pokrywa": lid, "docisk": O.build_stop(p, n)}
        for a, b in combinations(parts, 2):
            assert _vol(parts[a] & parts[b]) < 1e-3, (n, a, b)
        for k, m in O.mock_board(p, n).items():
            for a, s in parts.items():
                assert _vol(s & m) < 1e-3, (n, k, a)
        assert _vol(parts["docisk"] & O._cyl(p.screw_x, 0, 0, 40, 3.0)) < 1e-3, n


def test_board_is_held(p, base):
    """Płytka nie wyjdzie w górę, w dół, do przodu ani do tyłu."""
    pcb = O.mock_board(p)["plytka"]
    stop = O.build_stop(p)
    for part in (base, stop):
        assert _vol(part & (Pos(0, 0, 0.8) * pcb)) > 0.5
        assert _vol(part & (Pos(0, 0, -0.5) * pcb)) > 0.5
    assert _vol(base & (Pos(-0.5, 0, 0) * pcb)) > 0.5
    assert _vol(stop & (Pos(0.5, 0, 0) * pcb)) > 0.5


def test_room_for_soldered_wires(p, base, lid):
    """Pod, nad i obok obu rzędów pól jest pusto."""
    stop = O.build_stop(p)
    x1 = p.pcb_len - p.pin_rear + 0.9
    x0 = x1 - 1.8 - 2.54 * (p.pins - 1)
    for sy in (-1, 1):
        below = O._box(x0, x1, *sorted((sy * 6.6, sy * 9.4)), p.floor + 0.1, p.z_pcb)
        above = O._box(x0, x1, *sorted((sy * 6.6, sy * 8.6)), p.z_pcb + p.pcb_t, p.z_top - 0.1)
        for s in (base, lid, stop):
            assert _vol(s & below) < 1e-3
            assert _vol(s & above) < 1e-3


def test_usb_plug_and_cable_pass(p, base, lid):
    zt = p.z_pcb + p.pcb_t
    plug = O._box(-20, -0.1, -6.5, 6.5, zt - 3.0, zt + 6.0)
    bundle = O._box(p.saddle_x, p.x_in + 20, -6.5, 6.5, p.z_cable + 0.01, p.z_cable + 8.9)
    for s in (base, lid):
        assert _vol(s & plug) < 1e-3
        assert _vol(s & bundle) < 1e-3


def test_print_pose_fits_mirror(p):
    for n, s in O.print_parts(p).items():
        b = s.bounding_box()
        assert abs(b.min.Z) < 1e-6, n
        assert b.size.X <= 170 and b.size.Y <= 170, n
