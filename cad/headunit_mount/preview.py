"""Podglądy PNG (prosty rasteryzator z buforem głębokości: numpy + matplotlib).

Nie wymaga OpenGL — działa na każdym komputerze z requirements.txt.
Rzuty są ortogonalne, osie opisane w milimetrach (układ złożenia).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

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


def render(meshes, view_dir, up=(0, 0, 1), px_per_mm=4.0, margin=8.0, cut=None):
    """meshes: lista (v, f, rgb[, podpis]). Zwraca (obraz RGB, extent w mm, bufor indeksów siatek).

    cut: (oś, wartość) — ściany leżące w płaszczyźnie przekroju są kreskowane kolorem."""
    d = np.asarray(view_dir, float)
    d /= np.linalg.norm(d)
    right = np.cross(d, up)
    right /= np.linalg.norm(right)
    tup = np.cross(right, d)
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


def _save(img, extent, path, title, xlabel, ylabel, notes=None, labels=None):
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
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def shot(meshes, path, title, xlabel="", ylabel="", **kw):
    """render + podpisy numerów części + zapis PNG."""
    img, ext, ibuf = render(meshes, **kw)
    return _save(img, ext, path, title, xlabel, ylabel, labels=_label_points(meshes, ibuf, ext))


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
                    "Widok z przodu — 03 rama, 06 nośnik paska, za nimi 01 wkładka DIN", "X [mm]", "Z [mm]",
                    view_dir=(0, 1, 0), px_per_mm=4))
    out.append(shot(meshes_parts + [scr, bar], outdir / "02_przod_z_ekranem.png",
                    "Widok z przodu z makietą ekranu i panelu przycisków (03 rama)", "X [mm]", "Z [mm]",
                    view_dir=(0, 1, 0), px_per_mm=4))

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
                        view_dir=(1, 0, 0), px_per_mm=5, cut=(0, cx)))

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
                    px_per_mm=3, cut=(0, 0.0)))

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
    return out
