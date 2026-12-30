"""Testy nawiewu do wentylowanego fotela (cad/seat_ventilation/nawiew.py)."""

from dataclasses import replace
from itertools import combinations

import pytest

pytest.importorskip("build123d")

from build123d import Pos  # noqa: E402

from cad.seat_ventilation import nawiew as N  # noqa: E402

pytestmark = pytest.mark.timeout(300)


# wymiary założone oraz grubsza i cieńsza rurka, bo prawdziwe dopiero zostaną podane
@pytest.fixture(scope="module", params=[{}, {"hose_od": 32.0, "hose_id": 25.0}, {"hose_od": 20.0, "hose_id": 15.0}],
                ids=["25/19", "32/25", "20/15"])
def p(request):
    q = replace(N.Params(), **request.param)
    q.check()
    return q


@pytest.fixture(scope="module")
def parts(p):
    return {"40": N.build_duct(p), "41": N.build_grille(p), "42": N.build_inlet(p), "43": N.build_tube(p),
            "44": N.build_end(p), "45": N.build_sleeve(p), "46": N.build_probe(p)}


def _vol(s):
    return 0.0 if s is None else sum(q.volume for q in s.solids())


def test_valid_solids_on_bed(parts):
    for n, s in parts.items():
        assert s.is_valid and len(s.solids()) == 1, n
        assert s.bounding_box().min.Z == pytest.approx(0, abs=1e-3), n


def _inside(part, plugs, size=130):
    """Objętość wnętrza po zatkaniu wlotów i wylotów; musi być jedną bryłą odciętą od otoczenia."""
    air = N._box(-size, size, -size, size, -20, 90) - part
    for q in plugs:
        air -= q
    v = sorted((q.volume for q in air.solids()), reverse=True)
    assert len(v) == 2, v
    return v[1]


def test_air_reaches_every_outlet_and_nothing_else(p, parts):
    zd = p.flange_t + p.cone_len
    fan = N._cyl(0, 0, -1, 0.5, p.fan_bore + 0.2)
    assert _inside(parts["40"], [fan, N._cyl(0, 0, zd - 0.5, zd + p.socket_len, 2 * p.sock_r)]) > 5000
    drill = [N._cyl(x, y, -1, p.top_t, p.hole_d + 3.5) for x, y in N.tube_outlets(p)]
    end = [N._box(a, a + 1, -p.w, p.w, -1, p.h + 1) for a in (-1, p.tube_len)]
    assert _inside(parts["43"], drill + end) > 5000
    assert _inside(parts["44"], drill + end[:1]) > 5000
    z1 = p.sleeve_len / 2 + 2 + p.neck
    hose = Pos(0, p.sock_out, 0) * N._cyl(0, 0, z1 - 0.5, z1 + p.socket_len, 2 * p.sock_r)
    assert _inside(parts["42"], [hose, N._box(-p.w, p.w, -5, p.h + 5, -1, 0.5)]) > 3000


def test_inlet_does_not_choke(p, parts):
    """Najwęższe miejsce wlotu 42 nie jest dużo mniejsze od rurki ani rury."""
    need = 0.85 * min(3.1416 * p.bore ** 2 / 4, N.duct_area(p))
    z0 = p.sleeve_len / 2 + 2
    for i in range(1, 12):
        z = z0 + p.neck * i / 12
        slab = N._box(-60, 60, -20, 80, z, z + 0.1) - parts["42"]
        assert min(s.volume for s in slab.solids()) / 0.1 > need, z


def test_assembly_does_not_collide(p):
    for (a, s), (b, t) in combinations(N.assembly(p).items(), 2):
        assert _vol(s & t) < 1e-2, (a, b)


def test_fan_and_hose_fit(p, parts):
    assert _vol(parts["40"] & (Pos(0, 0, -p.fan_t) * N.mock_fan(p))) < 1e-3
    hose = Pos(0, 0, p.flange_t + p.cone_len) * N.mock_hose(p, 40)
    assert _vol(parts["40"] & hose) < 25        # tylko ząbek może wcinać się w rurkę
    for x, y in N.fan_screws(p):                # śruba M3 z nakrętką
        nut = N._cyl(x, y, 0, p.flange_t + 1, 3.2) + N._cyl(x, y, p.flange_t, p.flange_t + 6, 6.4)
        assert _vol(parts["40"] & nut) < 1e-3
        assert _vol(parts["41"] & N._cyl(x, y, 0, 20, 3.2)) < 1e-3


def test_no_supports_needed(p, parts):
    """Płaskie powierzchnie skierowane w dół to tylko dolna ścianka rury, oparta na żebrach."""
    for n, s in parts.items():
        v, tri = s.tessellate(0.1, 0.3)
        area = 0.0
        for a, b, c in tri:
            k = (v[b] - v[a]).cross(v[c] - v[a])
            z = (v[a].Z + v[b].Z + v[c].Z) / 3
            if k.length < 1e-9 or k.Z / k.length > -0.75 or z < 0.05:
                continue
            if n in ("43", "44") and abs(z - (p.h - p.bot_t)) < 0.01:
                continue
            area += k.length / 2
        assert area < 180, (n, area)        # próg mufy to schodki po 0,2 mm, razem ok. 125 mm2
    assert p.channel < 14


def test_strength_and_air(p):
    # 1000 N kolanem prosto w plastik, bez pianki pod spodem; PETG wytrzymuje ok. 45-50 MPa
    assert max(N.stress(p).values()) < 25
    assert N.outflow_spread(p) < 1.3
    assert 200 < N.outlet_area(p) < 500


def test_fan_delivers_air_through_the_line(p):
    """Wentylator Nidec pokonuje opór toru z zapasem ciśnienia na piankę i skórę."""
    q, pa = N.operating_point(p)
    assert pa == pytest.approx(sum(N.pressure_loss(p, q).values()), abs=1)
    assert q > 1.0


def test_bad_dimensions_are_rejected():
    for bad in ({"hose_od": 50.0}, {"hose_id": 26.0}, {"tube_len": 190.0}, {"fan_holes": 50.0}, {"w": 60.0}):
        with pytest.raises(ValueError):
            replace(N.Params(), **bad).check()
