"""Podglądy PNG (prosty rasteryzator z buforem głębokości: numpy + matplotlib).

Nie wymaga OpenGL — działa na każdym komputerze z requirements.txt.
Rzuty są ortogonalne, osie opisane w milimetrach (układ złożenia).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

try:  # działa i jako pakiet (testy), i jako skrypt (python build.py)
    from . import parts as P
    from .params import Params
except ImportError:  # pragma: no cover
    import parts as P
    from params import Params

# kolory części po NUMERZE (patrz parts.PART_NUMBERS) i makiet po nazwie
COLORS = {
    "01": (0.85, 0.55, 0.20),   # wkładka DIN — pomarańczowa
    "02": (0.80, 0.20, 0.20),   # łapacze — czerwone
    "03": (0.30, 0.32, 0.36),   # rama — grafit
    "04": (0.9, 0.85, 0.3),     # tulejki — żółte
    "05": (0.35, 0.50, 0.70),   # pokrywa — niebieska
    "06": (0.25, 0.62, 0.35),   # nośnik paska — zielony
    "MAKIETA_uchwyt": (0.75, 0.75, 0.80),
    "MAKIETA_sruba": (0.15, 0.15, 0.15),
    "MAKIETA_ekran": (0.08, 0.10, 0.14),
    "MAKIETA_panel": (0.55, 0.55, 0.58),
    "MAKIETA_deska": (0.80, 0.78, 0.74),
    "MAKIETA_rozporka": (0.45, 0.45, 0.48),
}


def _color(name: str):
    if name in COLORS:
        return COLORS[name]
    try:
        return COLORS[P.part_number(name)]
    except KeyError:
        return (0.6, 0.6, 0.6)


def _nr(name: str) -> str | None:
    """Podpis części na podglądzie ('03', '02L'...) albo None dla makiet."""
    try:
        P.part_number(name)
    except KeyError:
        return None
    return P.part_tag(name)


def pm(shape, name: str, tol=0.25):
    """Siatka części z kolorem i podpisem numeru: (v, f, rgb, podpis)."""
    return (*mesh_of(shape, tol), _color(name), _nr(name))


def mesh_of(shape, tol=0.25):
    verts, tris = shape.tessellate(tol, 0.4)
    v = np.array([[q.X, q.Y, q.Z] for q in verts], dtype=float)
    f = np.array(tris, dtype=np.int64).reshape(-1, 3)
    return v, f


def _basis(view_dir, up=(0, 0, 1)):
    """Kierunek patrzenia d i osie obrazu (u = right, w = tup) rzutu ortogonalnego."""
    d = np.asarray(view_dir, float)
    d = d / np.linalg.norm(d)
    right = np.cross(d, up)
    right /= np.linalg.norm(right)
    return d, right, np.cross(right, d)


def render(meshes, view_dir, up=(0, 0, 1), px_per_mm=4.0, margin=8.0, cut=None):
    """meshes: lista (v, f, rgb[, podpis]). Zwraca (obraz RGB, extent w mm, bufor indeksów siatek).

    cut: (oś, wartość) — ściany leżące w płaszczyźnie przekroju są kreskowane kolorem."""
    d, right, tup = _basis(view_dir, up)
    allv = np.vstack([m[0] for m in meshes])
    U, W = allv @ right, allv @ tup
    u0, u1 = U.min() - margin, U.max() + margin
    w0, w1 = W.min() - margin, W.max() + margin
    nx, ny = int((u1 - u0) * px_per_mm), int((w1 - w0) * px_per_mm)
    zbuf = np.full((ny, nx), np.inf)
    img = np.ones((ny, nx, 3)) * 0.97
    nbuf = np.zeros((ny, nx, 3))
    ibuf = np.full((ny, nx), -1)
    light = -d + 0.6 * tup - 0.4 * right
    light /= np.linalg.norm(light)
    for mi, m in enumerate(meshes):
        v, f, rgb = m[:3]
        sx = (v @ right - u0) * px_per_mm
        sy = (w1 - v @ tup) * px_per_mm
        sz = v @ d
        tri = v[f]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        nn = np.linalg.norm(n, axis=1)
        ok = nn > 1e-12
        n[ok] /= nn[ok, None]
        n[n @ d > 0] *= -1  # w stronę kamery
        shade = 0.35 + 0.65 * np.clip(n @ light, 0, 1)
        base = np.tile(np.asarray(rgb, float), (len(f), 1))
        if cut is not None:
            ax, val = cut
            on = np.all(np.abs(tri[:, :, ax] - val) < 1e-3, axis=1)
            base[on] = np.clip(np.asarray(rgb) * 0.6 + 0.35, 0, 1)
            shade[on] = 1.0
        col = base * shade[:, None]
        X, Y, Z = sx[f], sy[f], sz[f]
        for t in range(len(f)):
            if not ok[t]:
                continue
            xs, ys, zs = X[t], Y[t], Z[t]
            xa, xb = max(int(np.floor(xs.min())), 0), min(int(np.ceil(xs.max())), nx - 1)
            ya, yb = max(int(np.floor(ys.min())), 0), min(int(np.ceil(ys.max())), ny - 1)
            if xa > xb or ya > yb:
                continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(xa, xb + 1) + 0.5, np.arange(ya, yb + 1) + 0.5)
            l0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
            l1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            l2 = 1 - l0 - l1
            m = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
            if not m.any():
                continue
            z = l0 * zs[0] + l1 * zs[1] + l2 * zs[2]
            zb = zbuf[ya:yb + 1, xa:xb + 1]
            m &= z < zb - 1e-6
            if not m.any():
                continue
            zb[m] = z[m]
            img[ya:yb + 1, xa:xb + 1][m] = col[t]
            nbuf[ya:yb + 1, xa:xb + 1][m] = n[t]
            ibuf[ya:yb + 1, xa:xb + 1][m] = mi
    # krawędzie: skok normalnej, głębokości albo zmiana części
    edge = np.zeros((ny, nx), bool)
    for sl_a, sl_b in (((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                       ((slice(1, None), slice(None)), (slice(None, -1), slice(None)))):
        both = (ibuf[sl_a] >= 0) & (ibuf[sl_b] >= 0)
        dn = both & (np.sum(nbuf[sl_a] * nbuf[sl_b], axis=2) < 0.85)
        za = np.where(np.isfinite(zbuf[sl_a]), zbuf[sl_a], 1e6)
        zb_ = np.where(np.isfinite(zbuf[sl_b]), zbuf[sl_b], 1e6)
        dz = np.abs(za - zb_) > 1.5
        di = ibuf[sl_a] != ibuf[sl_b]
        e = dn | dz | di
        edge[sl_a] |= e
    img[edge] *= 0.25
    return img, (u0, u1, w0, w1), ibuf


def _label_points(meshes, ibuf, extent):
    """Miejsca na podpisy numerów: dla każdego podpisu punkt WIDOCZNEJ części, możliwie
    daleko od jej krawędzi (erozja maski pikseli). Zwraca [(u, w, podpis)]."""
    u0, u1, w0, w1 = extent
    ny, nx = ibuf.shape
    groups: dict[str, list[int]] = {}
    for mi, m in enumerate(meshes):
        if len(m) > 3 and m[3]:
            groups.setdefault(m[3], []).append(mi)
    pts = []
    for text, ids in groups.items():
        mask = np.isin(ibuf, ids)
        if mask.sum() < 20:
            continue
        # erozja do ostatniej niepustej warstwy = „najgłębsze” wnętrze widocznego obszaru
        for _ in range(400):
            e = mask.copy()
            e[1:, :] &= mask[:-1, :]
            e[:-1, :] &= mask[1:, :]
            e[:, 1:] &= mask[:, :-1]
            e[:, :-1] &= mask[:, 1:]
            if not e.any():
                break
            mask = e
        rows, cols = np.nonzero(mask)
        k = np.argmin((rows - rows.mean()) ** 2 + (cols - cols.mean()) ** 2)
        pts.append((u0 + (cols[k] + 0.5) * (u1 - u0) / nx, w1 - (rows[k] + 0.5) * (w1 - w0) / ny, text))
    return pts


def _save(img, extent, path, title, xlabel, ylabel, notes=None, labels=None, dims=None, view=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    h, w = img.shape[:2]
    fig_w = 14.0
    fig_h = max(4.0, fig_w * h / w + 1.2)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=110)
    ax.imshow(img, extent=extent, origin="upper", interpolation="lanczos")
    ax.set_title(title, fontsize=12)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.grid(alpha=0.25)
    if notes:
        for x, y, s in notes:
            ax.annotate(s, (x, y), fontsize=8, color="crimson",
                        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="crimson", alpha=0.85))
    for x, y, s in labels or ():
        ax.text(x, y, s, fontsize=13, fontweight="bold", color="black", ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.25", fc="#fff6c8", ec="black", lw=1.2, alpha=0.92))
    if dims is not None:
        # wymiary: odstęp poziomów liczony ze skali rysunku (mm na cal papieru)
        u0, u1, w0, w1 = extent
        s = (u1 - u0) * 1.2 / (fig_w * 0.9)
        D = Dims(ax, _step_for(s), fs=DIM_FS)
        dims(D, view)
        x0, x1 = min(u0, D.lo[0] - 0.5 * D.step), max(u1, D.hi[0] + 0.5 * D.step)
        y0, y1 = min(w0, D.lo[1] - 0.5 * D.step), max(w1, D.hi[1] + 0.5 * D.step)
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        fig.set_size_inches(fig_w, max(4.0, fig_w * (y1 - y0) / (x1 - x0) + 1.2))
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def shot(meshes, path, title, xlabel="", ylabel="", dims=None, **kw):
    """render + podpisy numerów części + zapis PNG.

    ``dims(D, view)`` — opcjonalne wymiary (patrz :class:`Dims`) rysowane na podglądzie."""
    img, ext, ibuf = render(meshes, **kw)
    view = View("", "", kw["view_dir"], kw.get("up", (0, 0, 1)), meshes) if dims else None
    return _save(img, ext, path, title, xlabel, ylabel, labels=_label_points(meshes, ibuf, ext),
                 dims=dims, view=view)


def render_all(p: Params, parts: dict, outdir: Path) -> list[Path]:
    import build as B
    outdir.mkdir(parents=True, exist_ok=True)
    out = []
    real = [(n, s) for n, s in parts.items() if P.part_number(n) != "04"]
    meshes_parts = [pm(s, n) for n, s in real]
    spacers = [pm(P.build_spacer(p, x, z), P.TULEJKA) for x, z in p.standoffs()]
    scr = (*mesh_of(B.mock_screen(p)), COLORS["MAKIETA_ekran"])
    bar = (*mesh_of(B.mock_bar(p)), COLORS["MAKIETA_panel"])
    upper = ("03", "04", "05", "06")   # zespół górny: rama + tulejki + pokrywa + nośnik
    sec_x = "-Y [mm] (0 = lico kieszeni DIN)"
    sec_z = "Z [mm] (0 = dno kieszeni)"

    # 1) przód — sama obudowa (bez makiet) i z makietami
    out.append(shot(meshes_parts, outdir / "01_przod.png",
                    "Widok z przodu — 03 rama, 06 nośnik paska, za nimi 01 wkładka DIN (wymiary w mm)",
                    "X [mm]", "Z [mm]", view_dir=(0, 1, 0), px_per_mm=4,
                    dims=lambda D, v: dims_front(D, v, p, parts, screen=False)))
    out.append(shot(meshes_parts + [scr, bar], outdir / "02_przod_z_ekranem.png",
                    "Widok z przodu z makietą ekranu i panelu przycisków (03 rama, wymiary w mm)",
                    "X [mm]", "Z [mm]", view_dir=(0, 1, 0), px_per_mm=4,
                    dims=lambda D, v: dims_front(D, v, p, parts, screen=True)))

    # 2) przekroje boczne: przez środek (pokrętło, przelot kabli, rozpórka), przez szynę i przez
    #    łapacz 02P; z makietą kieszeni (daszek, półka pod otworem, panel na dole)
    dash_full = B.mock_dash(p)
    extras = [("MAKIETA_ekran", B.mock_screen(p)), ("MAKIETA_panel", B.mock_bar(p)),
              ("MAKIETA_deska", dash_full), ("MAKIETA_rozporka", B.mock_brace(p))]
    extras += [("MAKIETA_sruba", m) for m in B.mock_claw_screws(p)]
    extras += [("MAKIETA_rozporka", m) for m in B.mock_bumper_feet(p)]
    for idx, (cx, opis) in enumerate(((0.0, "x=0 (pokrętło, przelot kabli, rozpórka tylna do panelu)"),
                                      (p.rail_x, f"x={p.rail_x:g} (szyna T 05 w gnieździe 01 przed daszkiem)"),
                                      (p.claw_x, f"x={p.claw_x:g} (śruba i łapacz 02P za krawędzią ścianki)")),
                                     start=3):
        keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
        ms = []
        for n, s in list(real) + extras:
            c = s & keep
            if c.volume > 1e-3:
                ms.append(pm(c, n))
        out.append(shot(ms, outdir / f"0{idx}_przekroj_{idx - 2}.png",
                        f"Przekrój boczny {opis}; lewo = przód auta (Y+), prawo = kierowca", sec_x, sec_z,
                        view_dir=(1, 0, 0), px_per_mm=5, cut=(0, cx),
                        dims=(lambda D, v: dims_side(D, v, p, parts, dash_full)) if idx == 3 else None))

    # 3) tył
    out.append(shot(meshes_parts + spacers, outdir / "06_tyl.png",
                    "Widok z tyłu (od strony deski): 05 pokrywa z szynami, żebra, odbojniki, 01 wkładka DIN",
                    "-X [mm]", "Z [mm]", view_dir=(0, -1, 0), px_per_mm=4))

    # 4) izometria rozstrzelona (zespół górny 03+05+06 odsunięty w górę i do przodu)
    expl = []
    for n, s in real:
        if P.part_number(n) in upper:
            s = P.Pos(0, -30, 95) * s
        expl.append(pm(s, n))
    out.append(shot(expl, outdir / "07_izometria_tyl_rozstrzelona.png",
                    "Izometria od tyłu, rozstrzelona: zespół 03 rama + 05 pokrywa + 06 nośnik nad "
                    "01 wkładką z łapaczami 02 — wsuwanie w dół (przed daszkiem)", view_dir=(-0.9, -1.4, -0.8), px_per_mm=3))
    out.append(shot(meshes_parts + [scr, bar], outdir / "08_izometria_przod.png",
                    "Izometria od przodu (01 wkładka, 03 rama, 06 nośnik paska)",
                    view_dir=(0.9, 1.6, -0.7), px_per_mm=3))

    # 5) złożenie w kieszeni: przekrój izometryczny — wszystko przecięte w x=0 (lewa połowa),
    #    widać daszek, ściankę boczną do krawędzi, łapacz 02L za krawędzią, ucho i panel z rozpórką
    half = P.box(-1000, 0, -1000, 1000, -1000, 1000)
    ms = []
    for n, s in list(real) + [("MAKIETA_ekran", B.mock_screen(p)), ("MAKIETA_panel", B.mock_bar(p)),
                              ("MAKIETA_deska", dash_full), ("MAKIETA_rozporka", B.mock_brace(p))] + \
            [("MAKIETA_sruba", m) for m in B.mock_claw_screws(p)] + \
            [("MAKIETA_rozporka", m) for m in B.mock_bumper_feet(p)]:
        c = s & half
        if c.volume > 1e-3:
            ms.append(pm(c, n))
    out.append(shot(ms, outdir / "09_zlozenie_w_kieszeni.png",
                    "Złożenie w kieszeni, przekrój x=0 (makieta wg pomiarów: daszek 20 mm z gumowymi nóżkami 05, "
                    f"ścianki boczne do {p.side_edge_y:g} mm, panel na {p.panel_y:g} mm)", view_dir=(-1.0, 1.1, -0.55),
                    px_per_mm=3, cut=(0, 0.0), dims=lambda D, v: dims_pocket(D, v, p, parts, dash_full)))

    # 6) wkładka z łapaczami + przekroje łapaczy
    ins = [pm(s, n) for n, s in real if P.part_number(n) in ("01", "02")]
    ins += [(*mesh_of(m), COLORS["MAKIETA_sruba"]) for m in B.mock_claw_screws(p)]
    ins.append((*mesh_of(B.mock_brace(p)), COLORS["MAKIETA_rozporka"]))
    out.append(shot(ins, outdir / "10_wkladka_din.png",
                    "01 wkładka DIN — gniazda szyn T, przelot kabli, kanały na języczki w narożnikach, "
                    "02L/02P łapacze (dociągnięte), rozpórka tylna", view_dir=(0.7, 1.0, -0.9), px_per_mm=4))
    yc = p.claw_y_swing + p.claw_arm_t / 2
    keep = P.box(-1000, 1000, yc, 1000, -1000, 1000)
    ms = [pm(parts[P.WKLADKA] & keep, P.WKLADKA),
          pm(P.build_claw(p, 1, "swung") & keep, P.LAPACZ_P),
          pm(P.build_claw(p, -1, "retracted") & keep, P.LAPACZ_L)]
    ms += [(*mesh_of(m & keep), COLORS["MAKIETA_sruba"]) for m in B.mock_claw_screws(p)]
    out.append(shot(ms, outdir / "11_lapacze_przekroj.png",
                    f"Przekrój y={yc:g} (widok od czoła): 02L SCHOWANY (do wsuwania), 02P OBRÓCONY na zewnątrz "
                    f"(wysięg {p.claw_x + p.claw_arm_l - p.sleeve_w / 2:g} mm poza tuleję); śruba w prawo = obrót "
                    "zgodnie z zegarem", "X [mm]", "Z [mm]", view_dir=(0, 1, 0), px_per_mm=5, cut=(1, yc)))

    # 7) przekrój przez gniazdo USB-C (wtyk kątowy wpięty w panel, kanał do pokrywy)
    cx = p.usb_c_x
    keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
    ms = []
    for n, s in list(real) + [("MAKIETA_panel", B.mock_bar(p, plug=True))]:
        c = s & keep
        if c.volume > 1e-3:
            ms.append(pm(c, n))
    lustro = f" (+ lustrzane w x={-cx:g})" if len(P.usb_socket_xs(p)) > 1 else ""
    out.append(shot(ms, outdir / "12_przekroj_usb_c.png",
                    f"Przekrój przez gniazdo USB-C x={cx:g}{lustro}: wtyk kątowy pod panelem, kanał w 03; "
                    "lewo = przód auta", sec_x, sec_z, view_dir=(1, 0, 0), px_per_mm=5, cut=(0, cx)))

    # 8) nośnik paska (06): montaż poza ramą, rozstrzelony
    car = parts[P.NOSNIK]
    br = B.mock_bracket(p, heads=False)
    bar_only = B.mock_bar_only(p, plug=True)
    screws = []
    for bx in (-p.bracket_hole_spacing / 2, p.bracket_hole_spacing / 2):   # M4x12 uchwytu
        screws.append(P.cyl_y(bx, p.bracket_cz, p.bracket_screw_head_d,
                              p.bar_back_y - max(p.bracket_screw_head_h, 0.5), p.bar_back_y)
                      + P.cyl_y(bx, p.bracket_cz, 4.0, p.bar_back_y, p.bar_back_y + 12.0))
    m3 = []
    for cx in P.usb_layouts(p)["carrier"]:                                 # wkręt 3.0x16 od spodu
        m3.append(P.cyl_z(cx, p.carrier_screw_y, 5.5, p.carrier_cbore_h - 3.0, p.carrier_cbore_h)
                  + P.cyl_z(cx, p.carrier_screw_y, 3.0, p.carrier_cbore_h, p.carrier_cbore_h + 16.0))
    ex = -28.0
    ms = [pm(car, P.NOSNIK),
          (*mesh_of(P.Pos(0, ex, 0) * br), COLORS["MAKIETA_uchwyt"]),
          (*mesh_of(P.Pos(0, 2 * ex, p.bracket_engage + 40.0) * bar_only), COLORS["MAKIETA_panel"])]
    ms += [(*mesh_of(P.Pos(0, 1.6 * ex, 0) * s), COLORS["MAKIETA_sruba"]) for s in screws]
    ms += [(*mesh_of(P.Pos(0, 0, -25.0) * s), COLORS["MAKIETA_sruba"]) for s in m3]
    out.append(shot(ms, outdir / "13_nosnik_rozstrzelony.png",
                    "06 nośnik paska (zielony) poza ramą: 1) uchwyt 175 → 2x M4×12, 2) panel Z GÓRY, "
                    "3) całość od przodu w 03, 4) 2x wkręt 3.0×16 od spodu 03",
                    view_dir=(0.25, 1.0, -0.35), px_per_mm=4))

    # 9) wsuwanie nośnika z panelem od przodu (rama + pokrywa złożone), widok z przodu-z boku
    unit = [car, B.mock_bar(p, bracket=True, plug=True)]
    ms = [pm(s, n) for n, s in real if P.part_number(n) in ("03", "05")]
    ms += [pm(P.Pos(0, -45.0, 0) * unit[0], P.NOSNIK),
           (*mesh_of(P.Pos(0, -45.0, 0) * unit[1]), COLORS["MAKIETA_panel"])]
    out.append(shot(ms, outdir / "14_nosnik_wsuwanie_od_przodu.png",
                    "06 nośnik + uchwyt + panel z wpiętym USB-C wsuwane OD PRZODU przez otwór w 03 ramie "
                    "(wysunięte 45 mm)", view_dir=(0.8, 1.4, -0.9), px_per_mm=3))

    # 10) przekroje: przez tuleję M4 uchwytu i przez wkręt 3.0 od spodu
    seated = list(real) + [("MAKIETA_panel", B.mock_bar(p, bracket=False, plug=True)),
                           ("MAKIETA_uchwyt", br)] + [("MAKIETA_sruba", s) for s in screws + m3]
    for idx, (cx, opis) in enumerate(((p.bracket_hole_spacing / 2,
                                       f"x={p.bracket_hole_spacing / 2:g} (śruba M4 uchwytu, nakrętka w tulei 06)"),
                                      (P.usb_layouts(p)["carrier"][1],
                                       f"x={P.usb_layouts(p)['carrier'][1]:g} (wkręt 3.0 do tworzyw od spodu 03 w stopkę 06)")),
                                     start=15):
        keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
        ms = []
        for n, s in seated:
            c = s & keep
            if c.volume > 1e-3:
                ms.append(pm(c, n))
        out.append(shot(ms, outdir / f"{idx}_przekroj_nosnik_{idx - 14}.png",
                        f"Przekrój {opis}; lewo = przód auta", sec_x, sec_z,
                        view_dir=(1, 0, 0), px_per_mm=5, cut=(0, cx)))

    # 11) wkładka od dołu: uszy kołnierza (dolne), rozpórka, śruby łapaczy
    ms = [pm(s, n) for n, s in real if P.part_number(n) in ("01", "02")]
    ms += [(*mesh_of(m), COLORS["MAKIETA_sruba"]) for m in B.mock_claw_screws(p)]
    ms.append((*mesh_of(B.mock_brace(p)), COLORS["MAKIETA_rozporka"]))
    out.append(shot(ms, outdir / "17_wkladka_kolnierz_rozporka.png",
                    "01 od przodu-dołu: kołnierz z uszami (2 pod otworem, 2 w górnych narożnikach — otwory "
                    "Ø2.5 do rozwiercenia), kanały na łby, 02L/02P, rozpórka tylna M4",
                    view_dir=(0.8, 1.0, 0.75), px_per_mm=4))
    xs, zs = p.claw_axis(+1)
    keep = P.box(-1000, 1000, -1000, 1000, -1000, zs)
    ms = [pm(parts[P.WKLADKA] & keep, P.WKLADKA), pm(parts[P.LAPACZ_P] & keep, P.LAPACZ_P),
          (*mesh_of(dash_full & keep & P.box(-1000, 1000, -30, 100, 0.01, 1000)), COLORS["MAKIETA_deska"])]
    ms += [(*mesh_of(m & keep), COLORS["MAKIETA_sruba"]) for m in B.mock_claw_screws(p)[1:]]
    out.append(shot(ms, outdir / "18_przekroj_lapacz_z_gory.png",
                    f"Przekrój poziomy z={zs:g} (oś 02P): łapacz za krawędzią ścianki (y={p.side_edge_y:g}), "
                    "dociąga kołnierz 01 do ramki; śruba M4×60 od czoła", "X [mm]",
                    "Y [mm] (góra obrazka = głąb deski)", view_dir=(0, 0, -1), up=(0, 1, 0), px_per_mm=4,
                    cut=(2, zs)))
    # 12) wsuwanie Części 2 z góry PRZED daszkiem (przekrój przez szynę)
    cx = p.rail_x
    keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
    lift = 70.0
    ms = []
    for n, s in list(real) + [("MAKIETA_ekran", B.mock_screen(p)), ("MAKIETA_panel", B.mock_bar(p)),
                              ("MAKIETA_deska", dash_full)]:
        if n in ("MAKIETA_ekran", "MAKIETA_panel") or (n[:2].isdigit() and P.part_number(n) in upper):
            s = P.Pos(0, 0, lift) * s
        c = s & keep
        if c.volume > 1e-3:
            ms.append(pm(c, n))
    out.append(shot(ms, outdir / "19_wsuwanie_przed_daszkiem.png",
                    f"Część 2 (03+05+06) {lift:g} mm nad pozycją: szyny 05 zjeżdżają w gniazda 01 PRZED "
                    f"daszkiem (y ≤ {p.brow_y:g}, daszek w y = {p.brow_face_y:g}); przekrój x={cx:g}",
                    sec_x, sec_z, view_dir=(1, 0, 0), px_per_mm=4, cut=(0, cx)))
    # 13) części dzielone do druku na Ender-3 (krótkie wydruki ≤ ~6 h), rozsunięte
    try:
        covers = P.build_cover_split(p)
        frames = P.build_frame(p.with_(split_frame=True))
        inserts = P.build_insert_split(p)
    except ValueError:
        covers = frames = inserts = None
    if covers is not None:
        gap = 25.0
        n = len(covers)
        ms = [pm(P.Pos((k - (n - 1) / 2) * gap, 0, 0) * c, nm) for k, (c, nm) in enumerate(zip(covers, P.POKRYWA_CZ))]
        cuts = ", ".join(f"{x:g}" for x in p.cover_split_xs)
        out.append(shot(ms, outdir / "20_pokrywa_dzielona.png",
                        f"05A–05C: pokrywa dzielona pod stół {p.bed_x:g} × {p.bed_y:g} (Ender-3), widok z tyłu, "
                        f"rozsunięta o {gap:g} mm — cięcia x = {cuts}, wpusty w płycie, sklejane",
                        "-X [mm]", "Z [mm]", view_dir=(0, -1, 0), px_per_mm=4))
        ms = [pm(P.Pos((k - 0.5) * gap, 0, 0) * c, nm) for k, (c, nm) in enumerate(zip(frames, P.RAMA_CZ))]
        ms.append(pm(P.Pos(0, 0, gap) * P.build_tab_strip(p.with_(split_frame=True)), P.LISTWA))
        out.append(shot(ms, outdir / "21_rama_dzielona.png",
                        f"03A + 03B + 03C: rama dzielona, widok z tyłu, rozsunięta o {gap:g} mm, cięcie "
                        f"x = {p.frame_split_xs[0]:g}; listwa 03C wsuwana z góry w gniazda połówek",
                        "-X [mm]", "Z [mm]", view_dir=(0, -1, 0), px_per_mm=3))
        gap = 18.0
        cx = 30.0      # przekrój przez górną i dolną ściankę tulei, z dala od rozpórki (x = 0)
        keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
        ms = [pm(P.Pos(0, k * gap, 0) * (c & keep), nm) for k, (c, nm) in enumerate(zip(inserts, P.WKLADKA_CZ))]
        cut_ys = ", ".join(f"{y:g}" for y in p.insert_split_ys)
        out.append(shot(ms, outdir / "22_wkladka_dzielona.png",
                        f"01A–01E: wkładka w 5 częściach, rozsunięta o {gap:g} mm (czoło 01A z prawej), cięcia "
                        f"y = {cut_ys}; pióro w ściance wchodzi we wpust następnej części; przekrój x = {cx:g}",
                        "Y [mm]", "Z [mm]", view_dir=(1, 0, 0), px_per_mm=4, cut=(0, cx)))
    out += render_part_sheets(p, parts, outdir / "wymiary")
    return out


def dims_front(D, v, p: Params, parts: dict, screen: bool) -> list:
    """Wymiary widoku z przodu złożenia: rama W×H, okno / obszar aktywny ekranu, panel."""
    X0, X1, _, _, Z0, Z1 = _bb(parts[P.RAMA])
    D.cl(v, (0, 0, Z0), (0, 0, Z1))
    D.hd(v, (X0, 0, Z0), (X1, 0, Z0), "rama szer.", "b", 3, "{} rama 03")
    D.vd(v, (X0, 0, Z0), (X0, 0, Z1), "rama wys.", "l", 2, "{} rama 03 (od dna kieszeni)")
    gz = (p.glass_z0 + p.glass_z1) / 2
    if screen:
        aw, ah = p.aa_w, p.aa_h
        D.outline(v, [(sx * aw / 2, 0, gz + sz * ah / 2) for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
        D.hd(v, (-aw / 2, 0, gz + ah / 2), (aw / 2, 0, gz + ah / 2), "obszar aktywny szer.",
             at=(0, 0, gz + ah / 2 - 1.5 * D.step), text="obszar aktywny ekranu {}")
        D.vd(v, (aw / 2, 0, gz - ah / 2), (aw / 2, 0, gz + ah / 2), "obszar aktywny wys.",
             at=(aw / 2 - 1.5 * D.step, 0, 0), text="obszar aktywny {}")
        bw = p.bar_w / 2
        D.hd(v, (-bw, 0, p.bar_z0), (bw, 0, p.bar_z0), "panel przycisków szer.", "b", 2, "{} panel przycisków")
        D.vd(v, (X1, 0, Z0), (bw, 0, p.bar_z0), "panel od dna", "r", 1, out="a")
        D.vd(v, (bw, 0, p.bar_z0), (bw, 0, p.bar_z0 + p.bar_h), "panel wys.", "r", 1)
        D.vd(v, (X1, 0, Z0), (aw / 2, 0, gz - ah / 2), "obszar aktywny od dna", "r", 2)
    else:
        ww, wh = p.glass_w - 2 * p.lip_overlap, p.glass_h - 2 * p.lip_overlap
        D.hd(v, (-ww / 2, 0, gz + wh / 2), (ww / 2, 0, gz + wh / 2), "okno szer.",
             at=(0, 0, gz + wh / 2 - 1.5 * D.step), text="okno {}")
        D.vd(v, (ww / 2, 0, gz - wh / 2), (ww / 2, 0, gz + wh / 2), "okno wys.",
             at=(ww / 2 - 1.5 * D.step, 0, 0), text="okno {}")
        bo = p.bar_w / 2 + p.bar_clr
        D.hd(v, (-bo, 0, p.bar_z0), (bo, 0, p.bar_z0), "otwór panelu szer.", "b", 2, "{} otwór panelu")
        D.vd(v, (X1, 0, Z0), (bo, 0, p.bar_z0), "otwór panelu od dna", "r", 1, out="a")
        D.vd(v, (bo, 0, p.bar_z0), (bo, 0, p.bar_open_z1), "otwór panelu wys.", "r", 1)
    s = p.sleeve_w / 2
    D.hd(v, (-s, 0, 0), (s, 0, 0), "wkładka 01 szer.", "b", 1, "{} wkładka 01")
    return D.drawn


def dims_side(D, v, p: Params, parts: dict, dash) -> list:
    """Wymiary przekroju bocznego x=0 (oś u = -Y): kieszeń, daszek, rama, głębokości."""
    _, _, _, dY1, dZ0, dZ1 = _bb(dash)
    y0 = min(_bb(s)[2] for s in parts.values())
    y1 = max(_bb(s)[3] for s in parts.values())
    D.vd(v, (0, dY1, 0), (0, dY1, p.din_h), "kieszeń wys.", "l", 1, "{} kieszeń")
    top = (0, 0, dZ1 + 1.0 * D.step)
    D.hd(v, (0, 0, dZ1), (0, p.brow_face_y, dZ1), "daszek", at=top, text="{} daszek")
    D.hd(v, (0, p.brow_face_y, dZ1), (0, p.brow_y, dZ1), "zapas od daszka",
         at=(0, 0, dZ1 + 2.0 * D.step), text="{} zapas")
    D.hd(v, (0, 0, dZ1), (0, p.frame_y0, _bb(parts[P.RAMA])[5]), "lico ramy przed licem kieszeni",
         at=(0, 0, dZ1 + 3.0 * D.step), text="{} lico ramy 03 przed licem kieszeni")
    D.hd(v, (0, 0, 0), (0, p.sleeve_depth, 0), "głębokość tulei", "b", 1, "{} tuleja 01 w kieszeni")
    D.hd(v, (0, y0, 0), (0, y1, 0), "głębokość całk.", "b", 2, "{} całk. (lico ramy → tył tulei)")
    return D.drawn


def dims_pocket(D, v, p: Params, parts: dict, dash) -> list:
    """Izometria złożenia w kieszeni (przekrój x=0): otwór 181.5×55 i dół ramy na dnie kieszeni.
    Widać lewą połowę — szerokość opisana jako połowa otworu od osi x=0."""
    w2 = p.din_w / 2
    dY1 = _bb(dash)[3]
    D.ad(v, (0, dY1, 0), (0, dY1, p.din_h), (0, 1.5 * D.step, 0), "kieszeń wys.", "{} kieszeń")
    # ścianka kieszeni x = -w2 jest za ramą — wymiar wyniesiony pod makietę deski (wolne miejsce)
    D.ad(v, (-w2, 0, 0), (0, 0, 0), (0, 0, _bb(dash)[4] - 3.5 * D.step), "kieszeń pół szer.",
         f"{{}} = ½ otworu kieszeni {fmt_mm(p.din_w)}")
    fz = _bb(parts[P.RAMA])[4]
    fx = -_bb(parts[P.RAMA])[1]
    D.note(v, (fx, p.frame_y0, fz), "dół ramy 03: z = {} = dno kieszeni", dx=-1.5, dy=-1.5,
           label="dół ramy z", value=fz)
    return D.drawn


# ======================================================================
# Wymiarowanie (rysunki techniczne): linie wymiarowe ze strzałkami, linie pomocnicze,
# średnice „Ø”, opisy otworów. WSZYSTKIE wartości liczone z geometrii/parametrów —
# każda narysowana wartość trafia do Dims.drawn jako (etykieta, wartość) (testy).
# ======================================================================
DIM_COLOR = "#16357a"
DIM_FS = 10.0         # wielkość opisu wymiaru [pt]
STEP_K = 2.2          # odstęp kolejnych poziomów wymiarów = STEP_K * wielkość czcionki


def _step_for(s: float) -> float:
    """Odstęp poziomów wymiarów [mm modelu] przy skali ``s`` mm modelu na cal papieru."""
    return STEP_K * DIM_FS / 72.0 * s


def fmt_mm(v: float) -> str:
    """Wartość w mm do opisu: najwyżej 2 miejsca po przecinku, bez zbędnych zer."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


class View:
    """Rzut ortogonalny (kierunek patrzenia ``view_dir``, „góra” obrazu ``up``) z przesunięciem
    na arkuszu. Punkty 3D (układ złożenia) -> współrzędne arkusza [mm] przez :meth:`uv`."""

    def __init__(self, key, title, view_dir, up=(0, 0, 1), meshes=(), cut=None, pad=(3, 3, 3, 3)):
        self.key, self.title = key, title
        self.view_dir, self.up, self.cut = view_dir, up, cut
        self.d, self.right, self.tup = _basis(view_dir, up)
        self.meshes = list(meshes)
        self.pad = dict(zip("lrbt", pad))      # zapas na wymiary (liczba poziomów) z każdej strony
        allv = np.vstack([m[0] for m in self.meshes])
        U, W = allv @ self.right, allv @ self.tup
        self.raw = (U.min(), U.max(), W.min(), W.max())
        self.off = np.zeros(2)

    def uv(self, pt) -> np.ndarray:
        q = np.asarray(pt, float)
        return np.array([q @ self.right, q @ self.tup]) + self.off

    @property
    def box(self):
        u0, u1, w0, w1 = self.raw
        return (u0 + self.off[0], u1 + self.off[0], w0 + self.off[1], w1 + self.off[1])


class Dims:
    """Rysowanie wymiarów na osi matplotlib (``ax=None`` — tylko liczy, bez rysowania).

    Odległości w mm arkusza; ``step`` = odstęp poziomów wymiarów od obrysu widoku.
    ``drawn`` — lista (etykieta, wartość) wszystkich narysowanych wymiarów."""

    def __init__(self, ax=None, step=10.0, fs=DIM_FS, color=DIM_COLOR):
        self.ax, self.step, self.fs, self.color = ax, step, fs, color
        self.mm_pt = step / (STEP_K * fs)
        self.drawn: list[tuple[str, float]] = []
        self.lo = np.array([np.inf, np.inf])
        self.hi = -self.lo
        self.vlo: dict[str, np.ndarray] = {}
        self.vhi: dict[str, np.ndarray] = {}
        self.cur = ""

    # -- pomocnicze --
    def _track(self, *pts):
        for q in pts:
            q = np.asarray(q, float)
            self.lo, self.hi = np.minimum(self.lo, q), np.maximum(self.hi, q)
            lo = self.vlo.get(self.cur, np.array([np.inf, np.inf]))
            hi = self.vhi.get(self.cur, -np.array([np.inf, np.inf]))
            self.vlo[self.cur], self.vhi[self.cur] = np.minimum(lo, q), np.maximum(hi, q)

    def tw(self, text: str) -> float:      # szerokość opisu [mm arkusza] (szacunek)
        return 0.6 * self.fs * max(len(s) for s in text.split("\n")) * self.mm_pt

    def th(self, text: str = "x") -> float:
        return 1.35 * self.fs * (text.count("\n") + 1) * self.mm_pt

    def _seg(self, a, b, lw=0.6, ls="-", color=None):
        self._track(a, b)
        if self.ax is not None:
            self.ax.plot([a[0], b[0]], [a[1], b[1]], color=color or self.color, lw=lw, ls=ls,
                         solid_capstyle="butt")

    def _arrow(self, tail, head, both=False):
        self._track(tail, head)
        if self.ax is not None:
            st = "<|-|>" if both else "-|>"
            self.ax.annotate("", xy=head, xytext=tail, arrowprops=dict(
                arrowstyle=f"{st},head_length=0.55,head_width=0.2", color=self.color, lw=0.7,
                mutation_scale=10, shrinkA=0, shrinkB=0))

    def _text(self, pos, text, rot=0.0, ha="center", va="center", size=None):
        w, h = self.tw(text), self.th(text)
        if abs(rot) > 45:
            w, h = h, w
        cx = pos[0] + {"left": w / 2, "right": -w / 2}.get(ha, 0.0)
        cy = pos[1] + {"bottom": h / 2, "top": -h / 2}.get(va, 0.0)
        self._track((cx - w / 2, cy - h / 2), (cx + w / 2, cy + h / 2))
        if self.ax is not None:
            self.ax.text(pos[0], pos[1], text, rotation=rot, ha=ha, va=va, fontsize=size or self.fs,
                         color=self.color, rotation_mode="anchor", zorder=5,
                         bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none", alpha=0.92))

    def _rec(self, label, value, text):
        self.drawn.append((label, float(value)))
        return text.format(fmt_mm(value))

    # -- wymiar liniowy (rdzeń) --
    def linear(self, A, B, Al, Bl, value, label, text="{}", out="b"):
        """A, B — punkty mierzone; Al, Bl — ich rzuty na linię wymiarową.
        ``out`` — gdzie opis, gdy nie mieści się między strzałkami: za B ("b") albo przed A ("a")."""
        txt = self._rec(label, value, text)
        A, B, Al, Bl = (np.asarray(q, float) for q in (A, B, Al, Bl))
        gap, over = 0.2 * self.step, 0.3 * self.step
        for F, L in ((A, Al), (B, Bl)):        # linie pomocnicze
            v = L - F
            n = np.linalg.norm(v)
            if n > gap:
                u = v / n
                self._seg(F + u * gap, L + u * over, lw=0.45)
        e = Bl - Al
        span = np.linalg.norm(e)
        if span < 1e-9:
            return value
        e = e / span
        ang = np.degrees(np.arctan2(e[1], e[0]))
        if ang > 90.01:
            ang -= 180
        elif ang <= -89.99:
            ang += 180
        tw = self.tw(txt)
        al = 0.45 * self.step
        if span > tw + 2.5 * al:               # opis między strzałkami
            self._arrow(Al, Bl, both=True)
            self._text((Al + Bl) / 2, txt, rot=ang)
        else:                                   # wąsko: strzałki z zewnątrz, opis obok
            self._seg(Al, Bl)
            self._arrow(Al - e * 1.6 * al, Al)
            self._arrow(Bl + e * 1.6 * al, Bl)
            if out == "a":
                self._text(Al - e * (1.8 * al + tw / 2 + 0.2 * self.step), txt, rot=ang)
            else:
                self._text(Bl + e * (1.8 * al + tw / 2 + 0.2 * self.step), txt, rot=ang)
        return value

    # -- wymiary w rzucie (P1, P2 — punkty 3D) --
    def _line_at(self, v, side, level, at, horizontal):
        if at is not None:
            q = v.uv(at)
            return q[1] if horizontal else q[0]
        u0, u1, w0, w1 = v.box
        k = level * self.step
        return {"b": w0 - k, "t": w1 + k, "l": u0 - k, "r": u1 + k}[side]

    def hd(self, v, P1, P2, label, side="b", level=1, text="{}", at=None, out="b"):
        """Wymiar poziomy (wzdłuż osi u rzutu); linia ``level`` poziomów od obrysu (``side`` b/t)
        albo przez punkt 3D ``at``."""
        self.cur = v.key
        A, B = v.uv(P1), v.uv(P2)
        c = self._line_at(v, side, level, at, True)
        return self.linear(A, B, (A[0], c), (B[0], c), abs(B[0] - A[0]), label, text, out)

    def vd(self, v, P1, P2, label, side="l", level=1, text="{}", at=None, out="b"):
        """Wymiar pionowy (wzdłuż osi w rzutu); ``side`` l/r."""
        self.cur = v.key
        A, B = v.uv(P1), v.uv(P2)
        c = self._line_at(v, side, level, at, False)
        return self.linear(A, B, (c, A[1]), (c, B[1]), abs(B[1] - A[1]), label, text, out)

    def ad(self, v, P1, P2, off, label, text="{}"):
        """Wymiar w 3D (np. na izometrii): długość |P2-P1|, linia przesunięta o wektor 3D ``off``."""
        self.cur = v.key
        P1, P2, off = (np.asarray(q, float) for q in (P1, P2, off))
        return self.linear(v.uv(P1), v.uv(P2), v.uv(P1 + off), v.uv(P2 + off),
                           float(np.linalg.norm(P2 - P1)), label, text)

    def dia(self, v, C, d, label, ang=45.0, text="Ø{}", lead=1.4, to=None):
        """Średnica okręgu leżącego w płaszczyźnie rzutu: odnośnik ze strzałką do krawędzi
        (kierunek ``ang`` i długość ``lead`` poziomów albo do punktu 3D ``to``)."""
        self.cur = v.key
        txt = self._rec(label, d, text)
        c = v.uv(C)
        if to is not None:
            t = v.uv(to) - c
            ang = np.degrees(np.arctan2(t[1], t[0]))
        u = np.array([np.cos(np.radians(ang)), np.sin(np.radians(ang))])
        E = c + u * d / 2
        K = v.uv(to) if to is not None else E + u * lead * self.step
        sgn = 1.0 if u[0] >= 0 else -1.0
        T = K + np.array([sgn * 0.5 * self.step, 0.0])
        self._arrow(K, E)
        self._seg(K, T)
        self._text(T, txt, ha="left" if sgn > 0 else "right")
        return d

    def note(self, v, P, text, dx=2.0, dy=1.5, label=None, value=None):
        """Odnośnik z opisem (przesunięcie dx, dy w poziomach wymiarów)."""
        self.cur = v.key
        if label is not None:
            text = self._rec(label, value, text)
        a = v.uv(P)
        t = a + np.array([dx, dy]) * self.step
        self._arrow(t, a)
        self._text(t, text, ha="left" if dx >= 0 else "right", va="bottom" if dy >= 0 else "top")

    def cl(self, v, P1, P2, ext=0.6):
        """Linia osiowa (kreska-kropka), wydłużona o ``ext`` poziomu poza punkty."""
        self.cur = v.key
        a, b = v.uv(P1), v.uv(P2)
        e = (b - a) / max(np.linalg.norm(b - a), 1e-9)
        self._seg(a - e * ext * self.step, b + e * ext * self.step, lw=0.5, ls=(0, (8, 3, 1.5, 3)))

    def outline(self, v, pts, color="#8fb4ff", lw=0.8, ls=(0, (5, 3))):
        """Obrys (łamana zamknięta przez punkty 3D) — np. granica niewidocznej krawędzi,
        do której odnoszą się linie pomocnicze."""
        self.cur = v.key
        q = [v.uv(P) for P in pts]
        for a, b in zip(q, q[1:] + q[:1]):
            self._seg(a, b, lw=lw, ls=ls, color=color)

    def mark(self, v, P, r=None):
        """Krzyż osi otworu."""
        r = 0.45 * self.step if r is None else r
        c = v.uv(P)
        for e in (np.array([1.0, 0.0]), np.array([0.0, 1.0])):
            self.cur = v.key
            self._seg(c - e * r, c + e * r, lw=0.5, ls=(0, (6, 2, 1.5, 2)))

    def section(self, v, P1, P2, name):
        """Ślad płaszczyzny przekroju z literą na obu końcach."""
        self.cl(v, P1, P2, ext=1.0)
        a, b = v.uv(P1), v.uv(P2)
        e = (b - a) / max(np.linalg.norm(b - a), 1e-9)
        n = np.array([-e[1], e[0]])
        for q in (a - e * 0.4 * self.step, b + e * 0.4 * self.step):
            self._text(q + n * 0.6 * self.step, name, size=self.fs + 3)


# ----------------------------------------------------------------------
# Arkusze wymiarowe części (out/preview/wymiary/NN_*.png)
# ----------------------------------------------------------------------
SHEET_W, SHEET_H, SHEET_DPI = 16.5, 11.7, 110      # cale (proporcje A3), rozdzielczość
SHEET_MARGIN = (0.35, 0.35, 1.65, 0.75)            # l, r, dół (tabliczka), góra (tytuł) [cal]
SHEET_FILES = {"01": P.WKLADKA, "02": "02_lapacz", "03": P.RAMA, "04": P.TULEJKA,
               "05": P.POKRYWA, "06": P.NOSNIK}


def _bb(shape):
    b = shape.bounding_box()
    return b.min.X, b.max.X, b.min.Y, b.max.Y, b.min.Z, b.max.Z


def _light(meshes):
    """Jaśniejsze kolory części na rysunku (czytelne wymiary)."""
    return [(m[0], m[1], tuple(0.55 * np.asarray(m[2]) + 0.45)) for m in meshes]


def _pm1(shape, name, tol=0.1):
    return _light([pm(shape, name, tol)])


def _cut_x(shape, x, keep_neg=True):
    return shape & (P.box(-1000, x, -1000, 1000, -1000, 1000) if keep_neg
                    else P.box(x, 1000, -1000, 1000, -1000, 1000))


def _layout(views, place, step):
    V = {v.key: v for v in views}
    v0 = views[0]
    v0.off = -np.array([v0.raw[0], v0.raw[2]])
    for key, rel, ref in place:
        v, r = V[key], V[ref]
        if rel == "R":
            gap = (r.pad["r"] + v.pad["l"] + 0.8) * step
            v.off = np.array([r.box[1] + gap - v.raw[0], r.off[1]])
        elif rel == "T":
            gap = (r.pad["t"] + v.pad["b"] + 2.0) * step
            v.off = np.array([r.off[0], r.box[3] + gap - v.raw[2]])
        elif rel == "B":
            gap = (r.pad["b"] + v.pad["t"] + 2.0) * step
            v.off = np.array([r.off[0], r.box[2] - gap - v.raw[3]])
        else:
            raise ValueError(rel)
    lo = np.array([min(v.box[0] - v.pad["l"] * step for v in views),
                   min(v.box[2] - v.pad["b"] * step for v in views)])
    hi = np.array([max(v.box[1] + v.pad["r"] * step for v in views),
                   max(v.box[3] + (v.pad["t"] + 1.5) * step for v in views)])
    return lo, hi


def _avail():
    l, r, b, t = SHEET_MARGIN
    return SHEET_W - l - r, SHEET_H - b - t


def _scale(lo, hi):
    aw, ah = _avail()
    return max((hi[0] - lo[0]) / aw, (hi[1] - lo[1]) / ah)


def _sheet(spec, path=None):
    """Rysuje arkusz wg ``spec`` (słownik z _spec_NN); bez ``path`` tylko liczy wymiary.
    Zwraca listę (etykieta, wartość) narysowanych wymiarów."""
    views, place, dimfn = spec["views"], spec["place"], spec["dims"]
    V = {v.key: v for v in views}
    step = 8.0
    for _ in range(10):
        lo, hi = _layout(views, place, step)
        step = _step_for(_scale(lo, hi))
    if path is None:
        D = Dims(None, step)
        dimfn(D, V)
        return D.drawn

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    s = _scale(lo, hi)
    px = float(np.clip(1.5 * SHEET_DPI / s, 2.0, 40.0))
    imgs = {}
    for v in views:
        img, ext, ibuf = render(v.meshes, v.view_dir, up=v.up, px_per_mm=px, margin=0.5, cut=v.cut)
        img[ibuf < 0] = 1.0
        imgs[v.key] = (img, ext)

    fig = plt.figure(figsize=(SHEET_W, SHEET_H), dpi=SHEET_DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    D = Dims(ax, step)
    for v in views:
        img, (u0, u1, w0, w1) = imgs[v.key]
        ax.imshow(img, extent=(u0 + v.off[0], u1 + v.off[0], w0 + v.off[1], w1 + v.off[1]),
                  origin="upper", interpolation="lanczos", zorder=1)
        D.cur = v.key
        D._track(v.box[:3:2], v.box[1::2])
    dimfn(D, V)
    for v in views:                         # nazwy widoków nad wymiarami
        top = max(v.box[3], D.vhi.get(v.key, np.full(2, -np.inf))[1]) + 0.5 * step
        D.cur = v.key
        D._text(((v.box[0] + v.box[1]) / 2, top), v.title, va="bottom", size=DIM_FS + 1.5)
    lo = np.minimum(D.lo, lo) - 0.3 * step
    hi = np.maximum(D.hi, hi) + 0.3 * step
    s = _scale(lo, hi)
    l_, r_, b_, t_ = SHEET_MARGIN
    aw, ah = _avail()
    wi, hi_in = (hi[0] - lo[0]) / s, (hi[1] - lo[1]) / s
    ax.set_position([(l_ + (aw - wi) / 2) / SHEET_W, (b_ + (ah - hi_in) / 2) / SHEET_H,
                     wi / SHEET_W, hi_in / SHEET_H])
    ax.set_xlim(lo[0], hi[0])
    ax.set_ylim(lo[1], hi[1])
    ax.set_aspect("equal")

    fig.text(0.5, 1 - 0.35 / SHEET_H, spec["title"], ha="center", va="center", fontsize=15, fontweight="bold")
    # tabliczka rysunkowa
    x0, y0, h = l_ / SHEET_W, 0.12 / SHEET_H, 1.38 / SHEET_H
    fig.add_artist(Rectangle((x0, y0), 1 - 2 * x0, h, transform=fig.transFigure, fill=False, lw=1.2))
    fig.add_artist(Rectangle((x0, y0), 1.3 / SHEET_W, h, transform=fig.transFigure, fill=False, lw=1.2))
    fig.text(x0 + 0.65 / SHEET_W, y0 + h / 2, spec["nr"], ha="center", va="center", fontsize=26,
             fontweight="bold")
    tx = x0 + 1.45 / SHEET_W
    for i, line in enumerate(spec["block"]):
        fig.text(tx, y0 + h - (0.2 + 0.235 * i) / SHEET_H, line, ha="left", va="center",
                 fontsize=11 if i == 0 else 9.5, fontweight="bold" if i == 0 else "normal")
    fig.savefig(path)
    plt.close(fig)
    return D.drawn


def _block(p: Params, nr: str, names: list[str], extra: str = "") -> list[str]:
    qty = sum(P.PARTS[n][0] for n in names)
    pose = P.PARTS[names[0]][1]
    files = ", ".join(f"{n}.stl" for n in names)
    lines = [f"{P.PART_NUMBERS[nr]}  —  szt. {qty}  —  materiał: PETG (przymiarka: PLA)  —  pliki: {files}",
             f"Ułożenie do druku: {pose}.",
             "Wymiary w mm, liczone z params.py i z brył build123d (nie wpisywane ręcznie). "
             "Rzuty prostokątne w jednej skali (widok z góry nad głównym, boczny obok).",
             "Współrzędne jak w STEP (układ złożenia): X w prawo, Y w głąb deski (0 = lico kieszeni), "
             "Z w górę (0 = dno kieszeni)."]
    if extra:
        lines.append(extra)
    return lines


def _spec_01(p: Params, parts: dict) -> dict:
    s, nm = parts[P.WKLADKA], P.WKLADKA
    X0, X1, Y0, Y1, Z0, Z1 = _bb(s)
    W2, Hs = p.sleeve_w / 2, p.sleeve_h
    views = [View("F", "Widok z przodu (od kierowcy)", (0, 1, 0), meshes=_pm1(s, nm), pad=(3, 5, 5, 4)),
             View("S", "Przekrój A–A (x = 0)", (-1, 0, 0), meshes=_pm1(_cut_x(s, 0.0), nm), cut=(0, 0.0),
                  pad=(2, 2, 3, 3)),
             View("T", "Widok z góry", (0, 0, -1), up=(0, 1, 0), meshes=_pm1(s, nm), pad=(3, 3, 2, 1))]

    def dims(D, V):
        F, S, T = V["F"], V["S"], V["T"]
        (xl, zl), (xr, zr) = p.claw_axis(-1), p.claw_axis(+1)
        (_, ze), (xe, _) = p.ears_top()[0], p.ears_top()[1]
        lows = sorted(p.ears_low())
        # --- przód ---
        D.section(F, (0, 0, Z0), (0, 0, Z1), "A")
        pw = p.passage_w / 2
        D.hd(F, (-pw, 0, p.passage_z1), (pw, 0, p.passage_z1), "przelot kabli szer.", "t", 1, "{} przelot")
        D.hd(F, (-xe, 0, ze), (xe, 0, ze), "rozstaw uszu górnych", "t", 2, "{} uszy górne")
        D.hd(F, (-W2, 0, Hs), (W2, 0, Hs), "tuleja szer.", "t", 3, "{} tuleja")
        D.hd(F, (0, 0, lows[0][1]), (lows[0][0], 0, lows[0][1]), "ucho dolne L x", "b", 1)
        D.hd(F, (0, 0, lows[1][1]), (lows[1][0], 0, lows[1][1]), "ucho dolne P x", "b", 2)
        D.hd(F, (xl, 0, zl), (xr, 0, zr), "rozstaw osi łapaczy", "b", 3, "{} osie łapaczy 02")
        D.hd(F, (X0, 0, Z0), (X1, 0, Z0), "W", "b", 4, "{} całk.")
        D.vd(F, (W2, 0, 0), (lows[1][0], 0, lows[1][1]), "ucho dolne z", "r", 1)
        D.vd(F, (W2, 0, 0), (xr, 0, zr), "oś łapacza P z", "r", 2)
        D.vd(F, (W2, 0, 0), (xe, 0, ze), "oś ucha górnego z", "r", 3)
        D.vd(F, (W2, 0, 0), (W2, 0, Hs), "tuleja wys.", "r", 4, "{} tuleja")
        D.vd(F, (-W2, 0, 0), (xl, 0, zl), "oś łapacza L z", "l", 1)
        D.vd(F, (X0, 0, Z0), (X0, 0, Z1), "H", "l", 2, "{} całk.")
        for q in p.ears_top() + p.ears_low():
            D.mark(F, (q[0], 0, q[1]))
        for q in ((xl, zl), (xr, zr)):
            D.mark(F, (q[0], 0, q[1]))
        pz = (p.passage_z0 + p.passage_z1) / 2
        D.dia(F, (-xe, 0, ze), p.ear_pilot_d, "otwór pilotowy ucha", to=(-pw + 4, 0, pz + 8),
              text="4× Ø{} pilot (rozwierć)")
        D.dia(F, (xr, 0, zr), p.claw_head_cb_d, "kanał łba śruby łapacza", to=(pw - 4, 0, pz - 4),
              text="2× Ø{} łeb M4")
        # --- przekrój A-A ---
        D.hd(S, (0, p.nose_y, 0), (0, 0, 0), "czoło -> lico", "b", 1, "{} przed licem", out="a")
        D.hd(S, (0, 0, 0), (0, p.sleeve_depth, 0), "głębokość tulei", "b", 1, "{} tuleja od lica")
        D.hd(S, (0, Y0, Z0), (0, Y1, Z0), "D", "b", 2, "{} całk.")
        D.cl(S, (0, 0, Z0), (0, 0, Z1))
        D.note(S, (0, 0, Z1), "lico kieszeni y = 0", dx=-1.2, dy=1.0)
        bt = p.brace_z + p.brace_boss_d / 2
        D.hd(S, (0, 0, Z1), (0, p.brace_y1, bt), "tył tulei rozpórki y", "t", 2, "{} wtopka rozpórki od lica")
        D.vd(S, (0, Y1, 0), (0, p.brace_y1, p.brace_z), "oś rozpórki z", "r", 1, "{} oś rozpórki")
        D.mark(S, (0, p.brace_y1, p.brace_z))
        # --- z góry: gniazda szyn ---
        ly = p.lock_y
        D.cl(T, (0, Y0, Z1), (0, Y1, Z1))
        D.hd(T, (-p.rail_x, ly, Z1), (0, ly, Z1), "szyna L od osi", "b", 1)
        D.hd(T, (0, ly, Z1), (p.rail_x, ly, Z1), "szyna P od osi", "b", 1)
        D.hd(T, (-p.rail_x, ly, Z1), (p.rail_x, ly, Z1), "rozstaw szyn", "b", 2, "{} rozstaw gniazd szyn 05")
        for sx in (-p.rail_x, p.rail_x):
            D.mark(T, (sx, ly, Z1))
        D.vd(T, (X1, Y0, Z1), (p.rail_x, ly, Z1), "oś śruby blokującej od czoła", "r", 1,
             "{} oś śruby blokującej szyny")

    return {"nr": "01", "title": f"01 — {P.PART_NUMBERS['01']}: rysunek wymiarowy",
            "views": views, "place": [("S", "R", "F"), ("T", "T", "F")], "dims": dims,
            "block": _block(p, "01", [nm], "Tuleja w kieszeni 181.5×55: luz na bok "
                            f"{fmt_mm(p.sleeve_clr_side)}, od góry {fmt_mm(p.sleeve_clr_top)}; "
                            "żeberka zgniatane na górze i bokach.")}


def _spec_02(p: Params, parts: dict) -> dict:
    s, nm = parts[P.LAPACZ_P], P.LAPACZ_P
    X0, X1, Y0, Y1, Z0, Z1 = _bb(s)
    xs, zs = p.claw_axis(+1)
    hw, L = p.claw_arm_w / 2, p.claw_arm_l
    views = [View("F", "Widok z przodu (02P, ramię na zewnątrz)", (0, 1, 0), meshes=_pm1(s, nm, 0.03),
                  pad=(3, 3, 3, 2)),
             View("S", "Przekrój B–B (oś śruby)", (-1, 0, 0), meshes=_pm1(_cut_x(s, xs), nm, 0.03),
                  cut=(0, xs), pad=(2, 2, 2, 3)),
             View("B", "Widok z tyłu (gniazdo nakrętki)", (0, -1, 0), meshes=_pm1(s, nm, 0.03),
                  pad=(2, 4, 3, 2)),
             View("T", "Widok z góry", (0, 0, -1), up=(0, 1, 0), meshes=_pm1(s, nm, 0.03), pad=(3, 3, 2, 2))]

    def dims(D, V):
        F, S, B, T = V["F"], V["S"], V["B"], V["T"]
        D.section(F, (xs, 0, Z0), (xs, 0, Z1), "B")
        D.hd(F, (xs, Y0, zs), (xs + L, Y0, zs), "ramię oś -> koniec", "b", 1, "{} oś→koniec")
        D.hd(F, (X0, Y0, Z0), (X1, Y0, Z0), "W", "b", 2, "{} całk.")
        D.vd(F, (X1, Y0, zs - hw), (X1, Y0, zs + hw), "szer. ramienia", "r", 1)
        D.vd(F, (X0, Y0, Z0), (X0, Y0, Z1), "H", "l", 1)
        D.mark(F, (xs, Y0, zs))
        D.dia(F, (xs, Y0, zs), p.claw_hub_d, "piasta", ang=120, text="Ø{} piasta")
        D.dia(F, (xs, Y0, zs), p.screw_m4_clear, "otwór śruby", ang=-60, lead=2.2, text="Ø{} (M4)")
        nut = p.jam_nut_h + 0.4
        D.vd(T, (X1, Y0, Z1), (X1, Y0 + p.claw_arm_t, zs + hw), "grubość ramienia", "r", 1)
        D.vd(T, (X0, Y0, Z1), (X0, Y1, Z1), "długość piasty", "l", 1)
        D.hd(S, (xs, Y1 - nut, Z1), (xs, Y1, Z1), "gniazdo nakrętki gł.", "t", 1, "{} gniazdo")
        D.hd(S, (xs, Y0, Z0), (xs, Y1, Z0), "D", "b", 1, "{} piasta")
        af = p.nut_m4_af + 0.3
        D.vd(B, (xs, Y1, zs - af / 2), (xs, Y1, zs + af / 2), "SW gniazda nakrętki", "r", 1,
             "SW {} (M4 DIN 985)")

    return {"nr": "02", "title": f"02 — {P.PART_NUMBERS['02']} (02L i 02P): rysunek wymiarowy",
            "views": views, "place": [("S", "R", "F"), ("B", "R", "S"), ("T", "T", "F")], "dims": dims,
            "block": _block(p, "02", [P.LAPACZ_L, P.LAPACZ_P],
                            "02L = 02P obrócony o 180° wokół osi Y (ta sama bryła). Rysunek: 02P w położeniu "
                            f"dociśniętym, oś śruby x={fmt_mm(xs)}, z={fmt_mm(zs)}.")}


def _spec_03(p: Params, parts: dict) -> dict:
    s, nm = parts[P.RAMA], P.RAMA
    X0, X1, Y0, Y1, Z0, Z1 = _bb(s)
    views = [View("F", "Widok z przodu", (0, 1, 0), meshes=_pm1(s, nm, 0.2), pad=(3, 2, 5, 1)),
             View("S", "Widok z prawej", (-1, 0, 0), meshes=_pm1(s, nm, 0.2), pad=(1, 1, 3, 2)),
             View("T", "Widok z góry", (0, 0, -1), up=(0, 1, 0), meshes=_pm1(s, nm, 0.2), pad=(3, 3, 1, 2))]

    def dims(D, V):
        F, S, T = V["F"], V["S"], V["T"]
        ww, wh = p.glass_w - 2 * p.lip_overlap, p.glass_h - 2 * p.lip_overlap
        wz = (p.glass_z0 + p.glass_z1) / 2
        D.cl(F, (0, 0, Z0), (0, 0, Z1))
        D.hd(F, (-ww / 2, 0, wz + wh / 2), (ww / 2, 0, wz + wh / 2), "okno szer.",
             at=(0, 0, wz + wh / 2 - 2.0 * D.step), text="okno {}")
        D.vd(F, (ww / 2, 0, wz - wh / 2), (ww / 2, 0, wz + wh / 2), "okno wys.",
             at=(ww / 2 - 2.0 * D.step, 0, 0), text="okno {}")
        D.vd(F, (X0, 0, Z0), (-ww / 2, 0, wz - wh / 2), "okno od dołu", "l", 1)
        D.vd(F, (X0, 0, Z0), (X0, 0, Z1), "H", "l", 2, "{} całk.")
        bo = p.bar_w / 2 + p.bar_clr
        D.vd(F, (X1, 0, Z0), (bo, 0, p.bar_z0), "półka pod panelem", "r", 1, out="a")
        D.vd(F, (bo, 0, p.bar_z0), (bo, 0, p.bar_open_z1), "otwór panelu wys.", "r", 1)
        D.dia(F, (0, 0, p.knob_cz), p.knob_cut_d, "wycięcie pokrętła", ang=48, lead=3.0, text="Ø{} pokrętło")
        socks = sorted(P.usb_layouts(p)["sockets"], key=lambda k: k["x"])
        for k in socks:
            D.hd(F, (0, 0, k["z0"]), (k["x"], 0, k["z0"]), f"USB-C oś x={k['x']:+g}", "b", 1)
            D.mark(F, (k["x"], 0, (k["z0"] + p.bar_z0) / 2), r=0.3 * D.step)
        for k in socks:
            D.hd(F, (k["slot"][0], 0, k["z0"]), (k["slot"][1], 0, k["z0"]),
                 f"USB-C wycięcie x={k['x']:+g}", "b", 2)
        D.note(F, (socks[-1]["slot"][1], 0, p.bar_z0), f"{len(socks)}× USB-C (luz ±{fmt_mm(p.usb_c_tol)})",
               dx=1.0, dy=0.8)
        D.hd(F, (-bo, 0, p.bar_z0), (bo, 0, p.bar_z0), "otwór panelu szer.", "b", 3, "{} otwór panelu")
        D.hd(F, (X0, 0, Z0), (X1, 0, Z0), "W", "b", 4, "{} całk.")
        # z prawej
        D.hd(S, (X1, Y0, Z0), (X1, p.cover_back_y, Z0), "korpus głęb.", "b", 1, "{} korpus")
        D.hd(S, (X1, Y0, Z0), (X1, Y1, Z0), "D", "b", 2, "{} całk.")
        D.hd(S, (X1, p.cover_back_y, Z1), (X1, Y1, Z1), "półka górna", "t", 1, "{} półka")
        # z góry: wkręty M3 w pokrywę
        xs = sorted(p.top_screw_xs)
        for a, b in zip(xs, xs[1:]):
            D.hd(T, (a, p.top_screw_y, Z1), (b, p.top_screw_y, Z1), f"M3 z góry {a:g}->{b:g}", "t", 1)
        for x in xs:
            D.mark(T, (x, p.top_screw_y, Z1))
        D.vd(T, (X1, Y0, Z1), (xs[-1], p.top_screw_y, Z1), "oś M3 od lica", "r", 1)
        D.vd(T, (X1, Y0, Z1), (X1, Y1, Z1), "głęb. z półką", "r", 2)
        D.dia(T, (xs[0], p.top_screw_y, Z1), p.screw_m3_clear, "otwór M3", ang=140, lead=1.5,
              text=f"{len(xs)}× Ø{{}} (M3)")

    return {"nr": "03", "title": f"03 — {P.PART_NUMBERS['03']}: rysunek wymiarowy",
            "views": views, "place": [("S", "R", "F"), ("T", "T", "F")], "dims": dims,
            "block": _block(p, "03", [nm], "Na Ender-3 drukuj 03A + 03B z out/druk_ender3/ "
                            f"(cięcie w x = {fmt_mm(p.frame_split_xs[0])}).")}


def _spec_04(p: Params, parts: dict) -> dict:
    from build123d import GeomType
    s, nm = parts[P.TULEJKA], P.TULEJKA
    X0, X1, Y0, Y1, Z0, Z1 = _bb(s)
    x, z = (X0 + X1) / 2, (Z0 + Z1) / 2
    radii = sorted({round(e.radius, 4) for e in s.edges().filter_by(GeomType.CIRCLE)})
    views = [View("F", "Widok z przodu", (0, 1, 0), meshes=_pm1(s, nm, 0.02), pad=(3, 3, 3, 2)),
             View("S", "Widok z boku", (-1, 0, 0), meshes=_pm1(s, nm, 0.02), pad=(2, 3, 3, 2))]

    def dims(D, V):
        F, S = V["F"], V["S"]
        D.mark(F, (x, Y0, z), r=radii[-1] + 0.25 * D.step)
        D.dia(F, (x, Y0, z), 2 * radii[-1], "średnica zewn.", ang=50, text="Ø{} zewn.")
        D.dia(F, (x, Y0, z), 2 * radii[0], "otwór", ang=-130, lead=3.0, text="Ø{} (M2.5)")
        D.hd(F, (X0, Y0, Z0), (X1, Y0, Z0), "W", "b", 1)
        D.vd(F, (X0, Y0, Z0), (X0, Y0, Z1), "H", "l", 1)
        D.hd(S, (x, Y0, Z0), (x, Y1, Z0), "D", "b", 1, "{} długość")
        D.cl(S, (x, Y0, z), (x, Y1, z))

    return {"nr": "04", "title": f"04 — {P.PART_NUMBERS['04']}: rysunek wymiarowy",
            "views": views, "place": [("S", "R", "F")], "dims": dims,
            "block": _block(p, "04", [nm], "Długość = od końca słupka M2.5 ekranu do pokrywy 05 "
                            "(można użyć kupnych tulejek o tej długości).")}


def _spec_05(p: Params, parts: dict) -> dict:
    s, nm = parts[P.POKRYWA], P.POKRYWA
    X0, X1, Y0, Y1, Z0, Z1 = _bb(s)
    views = [View("B", "Widok z tyłu (od deski)", (0, -1, 0), meshes=_pm1(s, nm, 0.2), pad=(4, 4, 5, 3)),
             View("S", "Widok z boku (szyny po lewej)", (1, 0, 0), meshes=_pm1(s, nm, 0.2), pad=(3, 2, 3, 2))]

    def dims(D, V):
        B, S = V["B"], V["S"]
        yb, rx = p.cover_back_y, p.rail_x
        D.cl(B, (0, yb, Z0), (0, yb, Z1))
        u = P.usb_layouts(p)
        for k in sorted(u["sockets"], key=lambda k: k["x"]):
            D.hd(B, (k["cross"][0], yb, p.bar_z0), (k["cross"][1], yb, p.bar_z0),
                 f"wycięcie kabla USB-C x={k['x']:+g}", "b", 1)
        D.hd(B, (-rx, yb, p.rail_z0), (0, yb, p.rail_z0), "szyna L od osi", "b", 2)
        D.hd(B, (0, yb, p.rail_z0), (rx, yb, p.rail_z0), "szyna P od osi", "b", 2)
        D.hd(B, (-rx, yb, p.rail_z0), (rx, yb, p.rail_z0), "rozstaw szyn", "b", 3, "{} rozstaw szyn")
        D.hd(B, (X0, yb, Z0), (X1, yb, Z0), "W", "b", 4, "{} całk.")
        so = p.standoffs()
        up = sorted([q for q in so if q[1] > p.glass_z1 - p.standoff_up_y - 1e-6], key=lambda q: q[0])
        lo = sorted([q for q in so if q not in up], key=lambda q: q[0])
        D.hd(B, (lo[0][0], yb, lo[0][1]), (lo[1][0], yb, lo[1][1]), "słupki dolne rozstaw", "t", 1,
             "{} słupki dolne")
        D.hd(B, (up[0][0], yb, up[0][1]), (up[1][0], yb, up[1][1]), "słupki górne rozstaw", "t", 2,
             "{} słupki górne")
        D.vd(B, (X0, yb, Z0), (lo[0][0], yb, lo[0][1]), "słupek dolny z od dołu", "r", 1)
        D.vd(B, (X0, yb, Z0), (up[0][0], yb, up[0][1]), "słupek górny z od dołu", "r", 2)
        D.vd(B, (X0, yb, Z0), (X0, yb, Z1), "H", "r", 3, "{} całk.")
        for q in so:
            D.mark(B, (q[0], yb, q[1]))
        D.note(B, (up[1][0], yb, up[1][1] + p.standoff_slot + p.standoff_hole / 2),
               "4× fasolka {} wys. (M2.5)", dx=2.0, dy=1.0, label="fasolka wys.",
               value=p.standoff_hole + 2 * p.standoff_slot)
        cz, cw, ch = (p.cable_z0 + p.cable_z1) / 2, p.cable_w, p.cable_z1 - p.cable_z0
        D.hd(B, (-cw / 2, yb, cz), (cw / 2, yb, cz), "otwór kablowy szer.", at=(0, yb, cz),
             text="otwór kablowy {}")
        D.vd(B, (cw / 2 - ch / 2, yb, p.cable_z0), (cw / 2 - ch / 2, yb, p.cable_z1), "otwór kablowy wys.",
             at=(cw / 2 - ch / 2, yb, 0))
        D.note(B, (-p.bumper_x, yb, p.bumper_z + p.bumper_boss_d / 2),
               f"odbojniki: x = ±{fmt_mm(p.bumper_x)}, z = {{}} (gumowe nóżki M4)",
               dx=-1.5, dy=2.0, label="odbojnik z", value=p.bumper_z)
        # z boku: szyny
        D.vd(S, (0, Y1, p.rail_z0), (0, Y1, p.rail_z1), "szyna długość", "l", 1, "{} szyna")
        D.hd(S, (0, Y0, Z1), (0, yb, Z1), "grubość pokrywy", "t", 1, out="a")
        D.hd(S, (0, yb, p.rail_z0), (0, Y1, p.rail_z0), "wysięg szyny", "b", 1)
        D.hd(S, (0, Y0, Z0), (0, Y1, Z0), "D", "b", 2, "{} całk.")

    return {"nr": "05", "title": f"05 — {P.PART_NUMBERS['05']}: rysunek wymiarowy",
            "views": views, "place": [("S", "R", "B")], "dims": dims,
            "block": _block(p, "05", [nm], "Szyny „T” z fazami 45° (druk bez podpór); okna na wtyki "
                            "kątowe ekranu po prawej (patrząc z przodu).")}


def _spec_06(p: Params, parts: dict) -> dict:
    s, nm = parts[P.NOSNIK], P.NOSNIK
    X0, X1, Y0, Y1, Z0, Z1 = _bb(s)
    views = [View("B", "Widok z tyłu (od pokrywy)", (0, -1, 0), meshes=_pm1(s, nm, 0.1), pad=(3, 3, 3, 2)),
             View("T", "Widok z góry", (0, 0, -1), up=(0, -1, 0), meshes=_pm1(s, nm, 0.1), pad=(2, 3, 1, 2)),
             View("U", "Widok z dołu", (0, 0, 1), up=(0, 1, 0), meshes=_pm1(s, nm, 0.1), pad=(2, 3, 3, 1))]

    def dims(D, V):
        B, T, U = V["B"], V["T"], V["U"]
        bx, bz = p.bracket_hole_spacing / 2, p.bracket_cz
        D.cl(B, (0, Y1, Z0), (0, Y1, Z1))
        D.hd(B, (-bx, Y1, bz), (0, Y1, bz), "tuleja M4 L od osi", "b", 1)
        D.hd(B, (0, Y1, bz), (bx, Y1, bz), "tuleja M4 P od osi", "b", 1)
        D.hd(B, (X0, Y1, Z0), (X1, Y1, Z0), "W", "b", 2, "{} całk.")
        D.vd(B, (X0, Y1, Z0), (-bx, Y1, bz), "oś tulei M4 z", "r", 1)
        D.vd(B, (X1, Y1, Z0), (X1, Y1, Z1), "H", "l", 1)
        for sx in (-bx, bx):
            D.mark(B, (sx, Y1, bz))
        D.dia(B, (bx, Y1, bz), p.carrier_boss_d, "tuleja M4", ang=130, lead=1.0, text="2× Ø{} tuleja")
        D.note(B, (-bx, Y1, bz + (p.nut_m4_af + 0.3) / 2),
               f"2× gniazdo nakrętki M4: SW {{}}, gł. {fmt_mm(p.nut_m4_t + 0.4)}", dx=2.0, dy=1.6,
               label="SW gniazda nakrętki", value=p.nut_m4_af + 0.3)
        D.drawn.append(("gniazdo nakrętki gł.", float(p.nut_m4_t + 0.4)))
        nw = p.carrier_notch_w / 2
        D.vd(B, (nw, Y1, Z1 - p.carrier_notch_h), (nw, Y1, Z1), "wycięcie na kabel gł.", "r", 2,
             "{} gł. wycięcia na kabel", out="a")
        D.hd(T, (-nw, p.carrier_y0, Z1), (nw, p.carrier_y0, Z1), "wycięcie na kabel", "t", 1, "{} kabel")
        D.vd(T, (X0, Y0, Z1), (X0, Y1, Z1), "D", "r", 1, "{} całk.")
        D.vd(T, (bx, p.cover_in_y, Z1), (bx, p.carrier_boss_y1, Z1), "wysięg tulei za płytę", "l", 1)
        cx = sorted(P.usb_layouts(p)["carrier"])
        sy = p.carrier_screw_y
        D.hd(U, (cx[0], sy, Z0), (0, sy, Z0), "wkręt 3.0 L od osi", "b", 1)
        D.hd(U, (0, sy, Z0), (cx[1], sy, Z0), "wkręt 3.0 P od osi", "b", 1)
        D.hd(U, (cx[0], sy, Z0), (cx[1], sy, Z0), "rozstaw wkrętów 3.0", "b", 2, "{} wkręty 3.0×16")
        for x in cx:
            D.mark(U, (x, sy, Z0))
        D.vd(U, (X0, Y0, Z0), (cx[0], sy, Z0), "oś wkrętu od przodu stopki", "r", 1)
        D.dia(U, (cx[1], sy, Z0), p.carrier_pilot_d, "otwór pilotowy", ang=140, lead=1.6,
              text="2× Ø{} pod wkręt 3.0")

    return {"nr": "06", "title": f"06 — {P.PART_NUMBERS['06']}: rysunek wymiarowy",
            "views": views, "place": [("T", "T", "B"), ("U", "B", "B")], "dims": dims,
            "block": _block(p, "06", [nm], f"Uchwyt {fmt_mm(p.bracket_w)} panelu: 2× M4 w tuleje (nakrętki "
                            "od tyłu); nośnik przykręcany od spodu ramy 03 2× wkręt 3.0×16 do tworzyw.")}


SPECS = {"01": _spec_01, "02": _spec_02, "03": _spec_03, "04": _spec_04, "05": _spec_05, "06": _spec_06}


def part_sheet(p: Params, parts: dict, nr: str, path: Path | None = None) -> list[tuple[str, float]]:
    """Rysunek wymiarowy części ``nr`` (PNG w ``path``); bez ``path`` tylko liczy wymiary.
    Zwraca narysowane wymiary [(etykieta, wartość)]; W/H/D = obrys (X/Z/Y w układzie złożenia)."""
    return _sheet(SPECS[nr](p, parts), path)


def render_part_sheets(p: Params, parts: dict, outdir: Path) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    out = []
    for nr in P.PART_NUMBERS:
        f = outdir / f"{SHEET_FILES[nr]}.png"
        part_sheet(p, parts, nr, f)
        out.append(f)
    return out
