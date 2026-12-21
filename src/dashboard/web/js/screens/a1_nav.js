/**
 * A1 "Nawigacja" layout: the "Muzyka" layout (screens/a1_music.js) whose
 * cover tile gives way to the next maneuver while the phone is guiding.
 * screens/main.js hands A1 to this module when Settings → Układ A1 is "nav".
 *
 *   ┌───────────────┬──────────────────────┐
 *   │ W prawo       │  Title / artist      │
 *   │      ┌─►      │  ▂▅▇▅▂               │
 *   │      │        │  1:24 ━━━━━━── 3:42  │
 *   │ 350 m  40 s   │  ⏮  ⏯  ⏭             │
 *   │ Grunwaldzka   │                      │
 *   ├───────────────┴──────────────────────┤
 *   │ range │ engine │ outside │ batt │ trip │
 *   └──────────────────────────────────────┘
 *
 * Data: data.nav (web_viewer._nav_summary, from the bus topic nav.step, i.e.
 * Android Auto's turn-by-turn channel; src/multimedia/aa_nav.py), or null
 * when nothing is guided — then the cover is shown exactly as in "Muzyka".
 * Only the NEXT maneuver exists: the protocol has no destination, ETA, map
 * or lanes, so none is shown.
 *
 * The switch is one attribute, main[data-nav="1|0"] (themes.css hides the
 * cover or the panel); the cover's own markup is left to a1_music.js.
 *
 * An arrow must never claim more than the phone said: a turn without a side
 * gets the neutral compass glyph, and a roundabout exit whose direction
 * cannot be guessed gets a ring with just the exit number.
 *
 * Security: the street name (untrusted, from the phone) is only ever written
 * with textContent; the SVG is built from constants and a bounded integer.
 */

// eslint-disable-next-line no-unused-vars
const A1Nav = (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    const _byId = (id) => document.getElementById(id);
    function _text(id, text) {
        const el = _byId(id);
        if (el && el.textContent !== text) el.textContent = text;
    }
    function _attr(el, k, v) {
        if (el && el.getAttribute(k) !== v) el.setAttribute(k, v);
    }
    const _count = (v) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null);

    // ── arrows ────────────────────────────────────────────────────────────
    // 100 x 100 grid. Grey ("road") = the ways we do not take, coloured
    // ("arrow") = the maneuver. Same drawings as the ESP32 cluster display
    // proposal. Bearings in degrees clockwise, 0 = straight on.
    const _dir = (deg) => [Math.sin(deg * Math.PI / 180), -Math.cos(deg * Math.PI / 180)];
    const _p = (x, y) => x.toFixed(1) + " " + y.toFixed(1);
    const _road = (d) => `<path class="a1n-road" d="${d}"/>`;

    /** The coloured line plus its head at (x, y), pointing along (dx, dy). */
    function _arrow(d, x, y, dx, dy) {
        const s = 15, w = s * 0.78;
        const head = `M${_p(x + dx * s, y + dy * s)} L${_p(x - dy * w - dx * 2, y + dx * w - dy * 2)}`
            + ` L${_p(x + dy * w - dx * 2, y - dx * w - dy * 2)} Z`;
        return `<g class="a1n-arrow"><path class="a1n-line" d="${d}"/><path class="a1n-head" d="${head}"/></g>`;
    }

    /** Up the stem (x = cx) to the corner, a rounded bend, then the arm. */
    function _bend(deg, cx, cy, arm) {
        const [dx, dy] = _dir(deg);
        const x = cx + arm * dx, y = cy + arm * dy;
        const r = Math.min(12, arm * 0.45);
        const d = deg === 0 ? `M${_p(cx, 94)} L${_p(x, y)}`
            : `M${_p(cx, 94)} L${_p(cx, cy + r)} Q${_p(cx, cy)} ${_p(cx + r * dx, cy + r * dy)} L${_p(x, y)}`;
        return { d, x, y, dx, dy };
    }
    const _bendArrow = (b) => _arrow(b.d, b.x, b.y, b.dx, b.dy);

    function _turn(deg, others) {
        const sharp = Math.abs(deg) > 120;
        const cx = sharp ? 50 - 12 * Math.sign(deg) : 50;
        const cy = sharp ? 40 : 54;
        return others.map((o) => _road(_bend(o, cx, cy, 30).d)).join("")
            + _bendArrow(_bend(deg, cx, cy, sharp ? 38 : 30));
    }

    // Leaving (ramp) the grey main road, side = 1 right / -1 left.
    function _ramp(side) {
        const x = 50 - 10 * side;
        return _road(`M${x} 96 L${x} 6`) + _bendArrow(_bend(42 * side, x, 58, 30));
    }

    // Right-hand traffic: round the ring counter-clockwise. Exits 1–3 are
    // drawn as on a plain four-way roundabout; any other number gets the
    // ring alone, because its direction would be a guess.
    const EXIT_DEG = { 1: 90, 2: 0, 3: -90 };
    function _roundabout(exit) {
        const cx = 50, cy = 46, R = 19;
        let out = `<circle class="a1n-road" cx="${cx}" cy="${cy}" r="${R}"/>`;
        const deg = EXIT_DEG[exit];
        if (deg === undefined) {
            out += _arrow(`M50 96 L50 ${cy + R + 14}`, 50, cy + R + 14, 0, -1);
        } else {
            for (const e of [90, 0, -90]) {
                if (e === deg) continue;
                const [dx, dy] = _dir(e);
                out += _road(`M${_p(cx + R * dx, cy + R * dy)} L${_p(cx + 41 * dx, cy + 41 * dy)}`);
            }
            const [dx, dy] = _dir(deg);
            const x = cx + (R + 10) * dx, y = cy + (R + 10) * dy;    // the head must stay on the grid
            const large = 180 - deg > 180 ? 1 : 0;
            out += _arrow(`M50 96 L50 ${cy + R} A${R} ${R} 0 ${large} 0 ${_p(cx + R * dx, cy + R * dy)} L${_p(x, y)}`,
                          x, y, dx, dy);
        }
        return out + (exit > 0 ? `<text class="a1n-exit" x="${cx}" y="${cy + 7}">${exit}</text>` : "");
    }

    const ARROWS = {
        straight: () => _turn(0, [-90, 90]),
        slight_right: () => _turn(40, [0]),
        slight_left: () => _turn(-40, [0]),
        right: () => _turn(90, [0, -90]),
        left: () => _turn(-90, [0, 90]),
        sharp_right: () => _turn(140, [0]),
        sharp_left: () => _turn(-140, [0]),
        uturn: () => _arrow("M62 94 L62 46 A14 14 0 0 0 34 46 L34 66", 34, 66, 0, 1),
        uturn_right: () => _arrow("M38 94 L38 46 A14 14 0 0 1 66 46 L66 66", 66, 66, 0, 1),
        fork_right: () => _road(_bend(-28, 50, 60, 34).d) + _bendArrow(_bend(28, 50, 60, 34)),
        fork_left: () => _road(_bend(28, 50, 60, 34).d) + _bendArrow(_bend(-28, 50, 60, 34)),
        ramp_right: () => _ramp(1),
        ramp_left: () => _ramp(-1),
        merge: () => _road("M40 96 L40 6") + _arrow("M72 94 C72 70 40 60 40 40 L40 26", 40, 26, 0, -1),
        destination: () => _road("M50 96 L50 70")
            + '<path class="a1n-fill" d="M50 74 C38 58 30 50 30 38 A20 20 0 0 1 70 38 C70 50 62 58 50 74Z"/>'
            + '<circle class="a1n-hole" cx="50" cy="38" r="7.5"/>',
        ferry: () => '<path class="a1n-fill" d="M22 58 H78 L70 74 H30 Z"/><path class="a1n-line" d="M36 58 V42 H62 V58"/>'
            + _road("M16 86 q8 -6 17 0 t17 0 t17 0 t17 0"),
        // Compass needle: "there is a maneuver", no direction claimed.
        neutral: () => '<path class="a1n-fill" d="M50 14 L78 82 L50 68 L22 82 Z"/>',
    };
    const NAMES = Object.keys(ARROWS);

    /** The inner SVG of an arrow; roundabouts are "rb_<exit>". */
    function arrowSvg(key) {
        const rb = /^rb_(\d{1,2})$/.exec(key);
        const body = rb ? _roundabout(Number(rb[1])) : ARROWS[NAMES.includes(key) ? key : "neutral"]();
        return `<svg viewBox="0 0 100 100" aria-hidden="true">${body}</svg>`;
    }

    // ── pure views ────────────────────────────────────────────────────────
    // maneuver → [arrow prefix or key, label key, Polish label] per side.
    // "" = the phone gave no side.
    const SIDED = {
        slight_turn: { right: ["slight_right", "a1n_slight_right", "Lekko w prawo"],
                       left: ["slight_left", "a1n_slight_left", "Lekko w lewo"], "": ["neutral", "a1n_turn", "Skręt"] },
        turn: { right: ["right", "a1n_right", "W prawo"], left: ["left", "a1n_left", "W lewo"],
                "": ["neutral", "a1n_turn", "Skręt"] },
        sharp_turn: { right: ["sharp_right", "a1n_sharp_right", "Ostro w prawo"],
                      left: ["sharp_left", "a1n_sharp_left", "Ostro w lewo"], "": ["neutral", "a1n_turn", "Skręt"] },
        u_turn: { right: ["uturn_right", "a1n_uturn", "Zawróć"], left: ["uturn", "a1n_uturn", "Zawróć"],
                  "": ["uturn", "a1n_uturn", "Zawróć"] },
        fork: { right: ["fork_right", "a1n_keep_right", "Trzymaj się prawej"],
                left: ["fork_left", "a1n_keep_left", "Trzymaj się lewej"], "": ["neutral", "a1n_fork", "Rozwidlenie"] },
        on_ramp: { right: ["ramp_right", "a1n_on_ramp", "Wjazd"], left: ["ramp_left", "a1n_on_ramp", "Wjazd"],
                   "": ["neutral", "a1n_on_ramp", "Wjazd"] },
        off_ramp: { right: ["ramp_right", "a1n_off_ramp", "Zjazd"], left: ["ramp_left", "a1n_off_ramp", "Zjazd"],
                    "": ["neutral", "a1n_off_ramp", "Zjazd"] },
        destination: { right: ["destination", "a1n_dest_right", "Cel po prawej"],
                       left: ["destination", "a1n_dest_left", "Cel po lewej"], "": ["destination", "a1n_dest", "Cel"] },
    };
    const PLAIN = {
        depart: ["straight", "a1n_depart", "Ruszaj"],
        name_change: ["straight", "a1n_straight", "Jedź prosto"],
        straight: ["straight", "a1n_straight", "Jedź prosto"],
        merge: ["merge", "a1n_merge", "Włącz się do ruchu"],
        ferry: ["ferry", "a1n_ferry", "Prom"],
    };
    const _own = (o, k) => (typeof k === "string" && Object.prototype.hasOwnProperty.call(o, k) ? o[k] : null);

    // Rounded the way a navigation speaks: 10 m steps, then 0,1 km, then km.
    function distance(m) {
        const v = _count(m);
        if (v === null) return { value: "", unit: "" };
        const near = Math.round(v / 10) * 10;
        if (near < 1000) return { value: String(near), unit: "m" };
        const km = v / 1000;
        if (km >= 9.95) return { value: String(Math.round(km)), unit: "km" };
        const lang = typeof App !== "undefined" && App.getLang ? App.getLang() : "pl";
        return { value: lang === "en" ? km.toFixed(1) : km.toFixed(1).replace(".", ","), unit: "km" };
    }

    function duration(s) {
        const v = _count(s);
        if (v === null || v === 0) return "";
        if (v < 60) return Math.round(v) + " s";
        const min = Math.round(v / 60);
        return min < 60 ? min + " min" : Math.floor(min / 60) + " h " + String(min % 60).padStart(2, "0") + " min";
    }

    /** data.nav → what the panel shows, or null = no guidance (cover). */
    function view(data) {
        const n = data ? data.nav : null;
        if (!n || typeof n !== "object") return null;
        let arrow = "neutral", label = _t("a1n_next", "Następny manewr");
        if (n.maneuver === "roundabout") {
            const exit = Number.isInteger(n.exit) && n.exit > 0 && n.exit <= 20 ? n.exit : 0;
            arrow = "rb_" + exit;
            label = exit ? _t("a1n_rb_exit", "Rondo, {n}. zjazd").replace("{n}", String(exit)) : _t("a1n_rb", "Rondo");
        } else {
            const sided = _own(SIDED, n.maneuver);
            const spec = sided ? (_own(sided, n.side) || sided[""]) : _own(PLAIN, n.maneuver);
            if (spec) { arrow = spec[0]; label = _t(spec[1], spec[2]); }
        }
        const d = distance(n.m);
        if (n.rerouting === true) label = _t("a1n_rerouting", "Przeliczam trasę…");
        return { arrow, label, value: d.value, unit: d.unit, time: duration(n.s),
                 street: typeof n.street === "string" ? n.street : "", rerouting: n.rerouting === true };
    }

    // ── render / update ───────────────────────────────────────────────────
    // Tap → Android Auto (A2), where the map itself is.
    const PANEL = `<div id="a1n-panel" class="a1n" role="button" aria-label="Android Auto" onclick="App.navigateTo('a2')">
            <div id="a1n-label" class="a1n-label"></div>
            <div id="a1n-arrow" class="a1n-svg"></div>
            <div class="a1n-dist"><span id="a1n-val"></span><small id="a1n-unit"></small><span id="a1n-time" class="a1n-time"></span></div>
            <div id="a1n-street" class="a1n-street"></div>
        </div>`;

    function render(container, theme, data) {
        A1Music.render(container, theme, data, { layout: "nav", slot: PANEL });
        _apply(data || {});
    }

    function update(data) {
        A1Music.update(data);
        _apply(data || {});
    }

    function _apply(data) {
        const v = view(data);
        const panel = _byId("a1n-panel");
        const main = panel && panel.closest ? panel.closest("main") : null;
        _attr(main, "data-nav", v ? "1" : "0");
        if (!v) return;
        const svg = _byId("a1n-arrow");
        if (svg && svg.getAttribute("data-arrow") !== v.arrow) {
            svg.innerHTML = arrowSvg(v.arrow);
            svg.setAttribute("data-arrow", v.arrow);
        }
        _attr(panel, "data-rerouting", v.rerouting ? "1" : "0");
        _text("a1n-label", v.label);
        _text("a1n-val", v.value);
        _text("a1n-unit", v.unit);
        _text("a1n-time", v.time);
        _text("a1n-street", v.street);
    }

    function unmount() {
        A1Music.unmount();
    }

    return { render, update, unmount, view, distance, duration, arrowSvg, ARROW_NAMES: NAMES };
})();

if (typeof module !== "undefined" && module.exports) module.exports = A1Nav;
