"""Testy dekoru górnego 07 (wariant bez kieszeni 1DIN, cad/headunit_mount/dekor.py)."""

import pytest

pytest.importorskip("build123d")

from cad.headunit_mount import dekor as D  # noqa: E402
from cad.headunit_mount import parts as P  # noqa: E402
from cad.headunit_mount.params import DEFAULT  # noqa: E402

pytestmark = pytest.mark.timeout(600)
EPS = 1e-2


@pytest.fixture(scope="module")
def p():
    return DEFAULT


@pytest.fixture(scope="module")
def dek(p):
    return D.build_dekor(p)


@pytest.fixture(scope="module")
def halves(p):
    return D.build_dekor_split(p)


@pytest.fixture(scope="module")
def pod(p):
    return {n: s for n, s in P.build_all(p).items() if P.part_number(n) in ("03", "05", "06")}


def test_dekor_single_solid(dek):
    assert dek.is_valid and len(dek.solids()) == 1


def test_halves_fit_ender3_with_brim(halves, p):
    for h in halves:
        bb = D.dekor_print_pose(h).bounding_box()
        assert bb.size.X + 2 * 8 <= p.bed_x and bb.size.Y + 2 * 8 <= p.bed_y
        assert bb.size.Z < 60


def test_halves_rebuild_whole(dek, halves):
    # połówki = całość + nakładki na styku (tylko dodatkowy materiał, nic nie ubyło)
    assert (dek - halves[0] - halves[1]).volume < 1.0


def test_pod_does_not_collide_with_dekor(dek, pod):
    for n, s in pod.items():
        assert (s & dek).volume < EPS, n


def test_rails_sit_in_sockets_with_clearance(dek, pod, p):
    cover = pod[P.POKRYWA]
    for s in (-1, 1):
        rail = P.prism_z(P.rail_poly(p, s * p.rail_x), p.rail_z0, p.rail_z1)
        # szyna w gnieździe: blok gniazda dookoła, ale bez styku z dekorem
        assert (rail & dek).volume < EPS
        hull = P.prism_z(P.rail_poly(p, s * p.rail_x, grow=p.fit + 2.0), p.rail_z0, p.rail_z1)
        assert (hull & dek).volume > 100.0
        assert (rail & cover).volume > 100.0


def test_pod_slides_down_from_above(dek, pod):
    # zespół przesunięty w górę o 120 mm nie może nigdzie zahaczyć o dekor (droga zjazdu)
    for dz in (30, 60, 90, 120):
        for n, s in pod.items():
            assert (P.Pos(0, 0, dz) * s & dek).volume < EPS, (n, dz)


def test_bumper_feet_rest_on_dekor_face(p, dek):
    for s in (-1, 1):
        probe = P.cyl_y(s * p.bumper_x, p.bumper_z, 8.0, p.bumper_face_y, p.bumper_face_y + 3.0)
        assert (probe & dek).volume > 50.0


def test_screw_holes_open_from_front(dek, p):
    for x, z in D.screw_points(p):
        probe = P.cyl_y(x, z, p.dek_screw_d - 0.5, -80, p.dek_seat_y + 0.5)
        assert (probe & dek).volume < EPS, (x, z)
        boss = P.cyl_y(x, z, p.dek_boss_d - 1.0, p.dek_seat_y - 3.0, p.dek_seat_y - 0.1)
        assert (boss & dek).volume > 50.0, (x, z)


def test_cut_line_below_lower_screws(p):
    with pytest.raises(ValueError):
        D.build_dekor(p.with_(dek_cut_z=-8.0))
