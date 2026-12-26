"""Zaślepka 08 i szablony forniru (cad/headunit_mount/fornir.py)."""

import pytest

pytest.importorskip("build123d")

from cad.headunit_mount import build as B  # noqa: E402
from cad.headunit_mount import fornir as F  # noqa: E402
from cad.headunit_mount import parts as P  # noqa: E402
from cad.headunit_mount.params import DEFAULT as p  # noqa: E402

pytestmark = pytest.mark.timeout(300)


def vol(shape):
    return 0.0 if shape is None else sum(s.volume for s in shape.solids())


@pytest.fixture(scope="module")
def plug():
    return F.build_plug_cover(p)


@pytest.fixture(scope="module")
def pieces():
    return F.veneer_pieces(p)


def test_plug_cover_fits_with_connector_plugged_in(plug):
    """Zaślepka nie dotyka ramy, panelu ani wpiętego wtyku i daje się wsunąć od przodu."""
    frame, bar = P.build_frame_whole(p), B.mock_bar(p, plug=True)
    assert len(plug.solids()) == 1 and plug.is_valid
    for dy in (0.0, -2.0, -5.0, -10.0):
        moved = P.Pos(0, dy, 0) * plug
        assert vol(moved & frame) < 1e-2 and vol(moved & bar) < 1e-2, dy


def test_plug_cover_flush_and_fills_opening(plug):
    bb = plug.bounding_box()
    a0, a1 = P.usb_layouts(p)["sockets"][0]["slot"]
    assert bb.min.Y == pytest.approx(p.frame_y0)             # równo z licem ramy
    assert a1 - bb.max.X < 0.5 and bb.min.X - a0 < 2.0
    assert p.bar_z0 - bb.max.Z < 0.5


def test_plug_cover_rejects_no_room_for_connector():
    with pytest.raises(ValueError, match="zaślepka"):
        F.build_plug_cover(p.with_(usb_c_y=6.0))


def test_glued_front_panel_first_then_connector_from_below(plug):
    """Lico zaklejone: panel z nośnikiem wchodzi od przodu bez wtyku, a wtyk od dołu przez otwór."""
    frame = P.build_frame_whole(p) + plug
    unit = B.mock_bar(p) + P.build_carrier(p)
    for dy in (0.0, -2.0, -10.0, -25.0):
        assert vol((P.Pos(0, dy, 0) * unit) & frame) < 1e-2, dy
    x0, x1, y0, y1 = F.port_hole(p)
    drilled = frame - P.box(x0, x1, y0, y1, -1, p.bar_z0)
    tip = P.box(p.usb_c_x - 4.5, p.usb_c_x + 4.5, p.bar_front_y + p.usb_c_y - 1.6, p.bar_front_y + p.usb_c_y + 1.6,
                p.bar_z0 - 0.01, p.bar_z0 + 6.5)
    plugged = B.mock_plug(p) + tip
    for dz in (0.0, -2.0, -6.5, -12.0, -25.0):
        moved = P.Pos(0, 0, dz) * plugged
        for part in (drilled, P.build_cover(p), P.build_carrier(p)):
            assert vol(moved & part) < 1e-2, dz


def test_front_veneer_is_one_piece_with_plug_cover(plug, pieces):
    """Lico: jeden kształt, obejmuje też pole zaślepki 08."""
    assert "zaslepka" not in pieces
    face = pieces["lico"][2]
    bare = F._biggest(P.build_frame_whole(p, tab=False), F.Axis.Y, last=False)
    assert face.area > bare.area + 0.9 * F._biggest(plug, F.Axis.Y, last=False).area


def test_veneer_pieces_match_frame_and_a4(pieces):
    size = {n: f.bounding_box().size for n, (_q, _o, f) in pieces.items()}
    ch, r = p.front_chamfer, p.corner_r
    assert size["lico"].X == pytest.approx(p.frame_w - 2 * ch, abs=0.01)
    assert size["lico"].Y == pytest.approx(p.frame_h - 2 * ch, abs=0.01)
    assert size["bok"].X == pytest.approx(p.frame_h - 2 * r, abs=0.01)
    assert size["gora"].X == pytest.approx(p.frame_w - 2 * r, abs=0.01)
    assert len(pieces["gora"][2].inner_wires()) == len(p.top_screw_xs)
    for n, s in size.items():
        assert s.X + 10 <= F.A4[0] and s.Y + 10 <= F.A4[1], n


def test_outline_closed_and_area_kept(pieces):
    """Wielokąt rysowany w PDF ma to samo pole co ściana bryły (żadna krawędź nie zgubiona)."""
    def area(w):
        q = F.outline(w)
        return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(q, q[1:] + q[:1]))) / 2

    for n, (_q, _o, f) in pieces.items():
        got = area(f.outer_wire()) - sum(area(w) for w in f.inner_wires())
        assert got == pytest.approx(f.area, rel=0.005), n
