"""Testy małej obudowy na Nano (cad/arduino_enclosures/nano.py)."""

import pytest

pytest.importorskip("build123d")

from build123d import Pos  # noqa: E402

from cad.arduino_enclosures import nano as N  # noqa: E402

pytestmark = pytest.mark.timeout(300)
P = N.Params()


@pytest.fixture(scope="module")
def halves():
    return N.build_bottom(P), N.build_top(P)


def _vol(s):
    return 0.0 if s is None else sum(q.volume for q in s.solids())


def test_two_valid_halves(halves):
    for s in halves:
        assert s.is_valid
        assert len(s.solids()) == 1
    assert _vol(halves[0] & halves[1]) < 1e-3
    b = (halves[0] + halves[1]).bounding_box().size
    assert (round(b.X, 3), round(b.Y, 3), round(b.Z, 3)) == (50.0, 21.0, 20.0)


@pytest.mark.parametrize("n", [P.len_min, P.pcb_len, P.len_max])
def test_soldered_board_fits(halves, n):
    for k, m in N.mock_board(P, n).items():
        for s in halves:
            assert _vol(s & m) < 1e-3, k


@pytest.mark.parametrize("dz", [1, 3, 6, 12])
def test_board_with_cables_drops_in_from_above(halves, dz):
    """Kable są już przylutowane, więc nic nie może wymagać przewlekania."""
    for k, m in N.mock_board(P).items():
        assert _vol(halves[0] & (Pos(0, 0, dz) * m)) < 1e-3, k
    assert _vol(halves[0] & (Pos(0, 0, dz) * halves[1])) < 1e-3


@pytest.mark.parametrize("n", [P.len_min, P.len_max])
def test_board_rests_and_is_held(halves, n):
    pcb = N.mock_board(P, n)["plytka"]
    assert _vol(halves[0] & (Pos(0, 0, -0.5) * pcb)) > 1
    assert _vol(halves[1] & (Pos(0, 0, 0.8) * pcb)) > 1


@pytest.mark.parametrize("d", [(0.4, 0), (-0.4, 0), (0, 0.4), (0, -0.4)])
def test_top_cannot_slide(halves, d):
    assert _vol(halves[0] & (Pos(*d, 0) * halves[1])) > 0.05
