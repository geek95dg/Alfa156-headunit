"""Czoło wkładki 01A + miejsce na podpory: STL -> 3MF dla PrusaSlicera.

01A leży czołem na stole, a jej górna krawędź ma tam dwa okna i dwa rowki. Slicer drukował
nad nimi ok. 12 mm nad stołem w powietrzu, a jedyną podporą był wolno stojący słupek 8 x 6 mm,
który odklejał się razem ze swoim brimem. 3MF dostaje prostopadłościan „support enforcer”:
podpory powstają tylko w nim, więc gniazda szyn „T” zostają puste.

Użycie:  python slicer/podpory_01a.py <wejście.stl> <wyjście.3mf> <obrót w stopniach>
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from krazki import read_stl  # noqa: E402
from params import DEFAULT, Params  # noqa: E402
from parts import rail_poly  # noqa: E402

GROW = 0.5          # zapas pudełka na boki i w głąb [mm]
SLOT_GAP = 2.0      # tyle zostaje do gniazda szyny [mm]
# ściany pudełka (wierzchołek i = bity x, y, z), zwrócone na zewnątrz
FACES = [(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
         (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)]
CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
      'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships'
      '+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
      '</Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
        '2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft'
        '.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')


def support_box(p: Params, tri: np.ndarray) -> np.ndarray:
    """[[x0, y0, z0], [x1, y1, z1]] w układzie STL: okna i rowki przy górnej krawędzi czoła."""
    lo = tri.reshape(-1, 3).min(0)
    x = p.bracket_hole_spacing / 2 + 7.0 + GROW           # rowek ma ±7 mm (parts.build_insert)
    slot = min(abs(px) for px, _y in rail_poly(p, p.rail_x, grow=p.fit))
    if x > slot - SLOT_GAP:
        raise ValueError(f"pudełko podpór (x {x:g}) za blisko gniazda szyny (x {slot:g})")
    depth = p.sleeve_h - (p.knob_cz - 8.0) + GROW           # rowek od górnej krawędzi w głąb
    height = max(6.0, p.brow_face_y - 1.0 - p.nose_y) + 1.0
    return np.array([[-x, lo[1] - GROW, lo[2]], [x, lo[1] + depth, lo[2] + height]])


def write_3mf(tri: np.ndarray, box: np.ndarray, dst: Path, deg: float) -> None:
    """Jeden obiekt: trójkąty części, a po nich trójkąty pudełka oznaczone jako enforcer.

    Całość jest już obrócona o deg: --rotate w PrusaSlicerze 2.7 przesuwa enforcer względem części."""
    v, idx = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    f = idx.reshape(-1, 3)
    n = len(f)
    corners = np.array([[box[i & 1, 0], box[i >> 1 & 1, 1], box[i >> 2, 2]] for i in range(8)])
    f = np.r_[f, np.array(FACES) + len(v)]
    a = np.radians(deg)
    turn = np.array([[np.cos(a), np.sin(a), 0], [-np.sin(a), np.cos(a), 0], [0, 0, 1]])
    v = np.r_[v, corners] @ turn
    mesh = ("<mesh><vertices>" + "".join(f'<vertex x="{x:.6g}" y="{y:.6g}" z="{z:.6g}"/>' for x, y, z in v)
            + "</vertices><triangles>" + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in f)
            + "</triangles></mesh>")
    model = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
             'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06">'
             '<metadata name="slic3rpe:Version3mf">1</metadata>'
             f'<resources><object id="1" type="model">{mesh}</object></resources>'
             '<build><item objectid="1" printable="1"/></build></model>')
    vol = '<volume firstid="{}" lastid="{}"><metadata type="volume" key="volume_type" value="{}"/></volume>'
    cfg = ('<?xml version="1.0" encoding="UTF-8"?><config><object id="1" instances_count="1">'
           + vol.format(0, n - 1, "ModelPart") + vol.format(n, len(f) - 1, "SupportEnforcer")
           + "</object></config>")
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/Slic3r_PE_model.config", cfg)


def main() -> None:
    src, dst, deg = Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3])
    tri = read_stl(src)
    write_3mf(tri, support_box(DEFAULT, tri), dst, deg)


if __name__ == "__main__":
    main()
