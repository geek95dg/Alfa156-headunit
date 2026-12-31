/**
 * A5 "Auto" layout — the car itself is the screen (screens/service.js
 * hands A5 to this module). A 3/4 front-left render of the Alfa 156
 * (assets/cars/alfa156_<colour>.webp, one paint per theme), the readings
 * as tiles around it with leader lines to where they live, the tyre
 * pressures as badges on the wheels. A wheel whose pressure is not OK is
 * painted red as a whole (rim and tyre, not an outline) — the render is
 * clipped to the wheel and pushed through a red colour matrix.
 *
 * Data: data.live through Live (components/live.js) — coolant, battery_v,
 * oil_level / oil_pressure, tpms {v: [FL, FR, RL, RR]}. A tile
 * without a trustworthy reading shows "—" / "brak danych"; never a
 * placeholder. "Do serwisu" shows what is due first in data.service_plan and
 * opens the form (screens/service_form.js); data.engine_alerts (readings out
 * of the ordinary) take the alert chip before a soft tyre; "Ostrzeżenia"
 * opens the list where each can be switched off (components/engine_warnings.js). Fault codes are read on demand (/api/dtc/read, the same
 * endpoint as before); the result is written with textContent only.
 *
 * Geometry: every render has the same pose and size (1376x768), so the
 * wheel shapes and anchor points below are in render pixels. layout()
 * fits the car between the two tile columns and places the badges and
 * leader lines; it runs on render, on image load and on resize.
 */

// eslint-disable-next-line no-unused-vars
const A5Car = (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    const IMG_W = 1376, IMG_H = 768;
    // Paint per theme / skin. The render's own backdrop colour (uniform)
    // becomes the stage background, so the image edge never shows.
    const CARS = {
        heritage: "rosso", modern: "bianco", autodelta: "nero",
        cannocchiale: "argento", studio: "blucosmo", corsa: "grigio",
    };
    const BACKDROP = {
        rosso: "#000000", bianco: "#bdc5d0", nero: "#000000",
        argento: "#0e0e10", blucosmo: "#eff4fa", grigio: "#000000",
    };
    // Tyres in data.live.tpms order. Polish labels: LP = lewy przód …
    const TYRES = [
        { k: "fl", pl: "LP", en: "FL" }, { k: "fr", pl: "PP", en: "FR" },
        { k: "rl", pl: "LT", en: "RL" }, { k: "rr", pl: "PT", en: "RR" },
    ];
    // Visible wheels (left side) as clip shapes in render pixels. The rear
    // one is an ellipse minus the body panel over its top-left.
    const WHEEL_CLIP = {
        fl: `<ellipse cx="663" cy="522" rx="72" ry="94" transform="rotate(3 663 522)"/>`,
        rl: `<path d="M1092 362 L1160 362 L1160 545 L1040 545 L1048 470 L1060 444 L1070 410 Z"/>`,
    };
    const WHEEL_CLIP2 = { rl: `<ellipse cx="1102" cy="457" rx="50" ry="79" transform="rotate(5 1102 457)"/>` };
    // Anchor points (render pixels): wheels (the right ones are hidden,
    // their badges point to where they would be) and the tiles' targets.
    const ANCHOR = {
        fl: [663, 522], fr: [255, 560], rl: [1103, 457], rr: [985, 505],
        engine: [450, 360], battery: [330, 395], oil: [400, 470], dtc: [800, 300], service: [1160, 400],
    };
    // Badge offset from its anchor, in CSS px at scale 1.
    const BADGE_OFF = { fl: [-10, 92], fr: [70, 60], rl: [0, 80], rr: [70, -150] };
    // Car extent in the render (fractions): x 0.125–0.836, y 0.22–0.85.
    const CAR_X0 = 0.125, CAR_X1 = 0.836, CAR_YMID = 0.535;

    let _carName = "rosso";
    let _onResize = null;
    let _codes = null;          // last DTC read (_cleanCodes): null = not read, [] = none

    // ── helpers ───────────────────────────────────────────────────────────
    function _esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    function _num(v, digits) {
        const s = Number(v).toFixed(digits);
        const lang = typeof App !== "undefined" && App.getLang ? App.getLang() : "pl";
        return lang === "en" ? s : s.replace(".", ",");
    }
    const _lang = () => (typeof App !== "undefined" && App.getLang ? App.getLang() : "pl");
    const _byId = (id) => document.getElementById(id);
    function _text(id, text) {
        const el = _byId(id);
        if (el && el.textContent !== text) el.textContent = text;
    }
    function _attr(el, k, v) {
        if (el && el.getAttribute(k) !== v) el.setAttribute(k, v);
    }
    const _k = () => {
        const v = typeof getComputedStyle === "function" && document.documentElement
            ? parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--ui-k")) : NaN;
        return Number.isFinite(v) && v > 0 ? v : 1;
    };

    /** The paint for a theme / skin name ("rosso" for anything unknown). */
    function carFor(theme) {
        return Object.prototype.hasOwnProperty.call(CARS, theme) ? CARS[theme] : "rosso";
    }

    // ── pure views: payload → what the tiles / badges show ────────────────
    // Exported for tests/js/a5_car_smoke.js.
    function tileView(data, id) {
        const L = typeof Live !== "undefined" ? Live : null;
        const none = { value: "—", unit: "", note: _t("live_no_data", "brak danych"), level: "none" };
        if (!L) return none;
        const pick = (name, digits, unit) => {
            const e = L.get(data, name);
            if (!e) return null;
            const st = L.status(e, L.JUDGE[name], data);
            const src = L.src(e);
            return { value: _num(e.v, digits), unit, level: st.level,
                     note: st.level === "ok" ? _t("a5c_ok", "w normie") + (src ? " · " + src : "") : st.text };
        };
        if (id === "engine") return pick("coolant", 0, "°C") || none;
        if (id === "battery") return pick("battery_v", 1, "V") || none;
        if (id === "oil") return pick("oil_level", 0, "%") || pick("oil_pressure", 1, "bar") || none;
        if (id === "service") {
            const plan = data && data.service_plan;
            const e = plan && Array.isArray(plan.items) ? plan.items[0] : null;
            if (!e) return { value: "—", unit: "", note: _t("a5c_service_hint", "dotknij i wpisz ostatni serwis"), level: "none" };
            const byKm = e.by === "km" && Number.isFinite(e.km_left);
            const left = byKm ? Math.round(e.km_left) : e.days_left;
            const name = typeof ServiceForm !== "undefined" ? ServiceForm.itemName(e.id) : "";
            return { value: left.toLocaleString("pl-PL").replace(/\u00a0/g, " "), unit: byKm ? "km" : _t("svc_days", "dni"),
                     note: name + (e.level === "over" ? " · " + _t("a5c_service_over", "po terminie") : ""),
                     level: e.level === "over" ? "bad" : e.level === "soon" ? "warn" : "ok" };
        }
        if (id === "dtc") {
            if (_codes === null) return { value: "—", unit: "", note: _t("a5c_dtc_hint", "naciśnij Odczytaj kody"), level: "none" };
            return { value: String(_codes.length), unit: _t("a5c_codes", "kodów"),
                     note: _codes.length ? _codes.slice(0, 2).map((c) => c.code).join(", ") : _t("dtc_none", "Brak kodów błędów"),
                     level: _codes.length ? "warn" : "ok" };
        }
        return none;
    }

    /** Four badges: { k, label, value, level } + the worst one not OK. */
    function tyreView(data) {
        const L = typeof Live !== "undefined" ? Live : null;
        const e = L ? L.get(data, "tpms") : null;
        const en = _lang() === "en";
        const tyres = TYRES.map((ty, i) => {
            const p = e && e.v.length === 4 ? e.v[i] : null;
            const level = p === null ? "none" : p < 1.6 ? "bad" : p < 2.0 ? "warn" : "ok";
            return { k: ty.k, label: en ? ty.en : ty.pl, value: p === null ? "—" : _num(p, 1), level, p };
        });
        const bad = tyres.filter((x) => x.level === "bad" || x.level === "warn")
            .sort((a, b) => a.p - b.p)[0] || null;
        return { tyres, worst: bad };
    }

    /** The most serious engine warning for the chip, or null. */
    function engineAlert(data) {
        const list = (data && Array.isArray(data.engine_alerts) ? data.engine_alerts : [])
            .filter((a) => a && typeof a.title === "string" && a.title);
        if (!list.length) return null;
        const a = list.find((x) => x.severity === "danger") || list[list.length - 1];
        return { title: a.title, level: a.severity === "danger" ? "bad" : "warn",
                 note: list.length > 1 ? "+" + (list.length - 1) : "" };
    }

    // ── markup ────────────────────────────────────────────────────────────
    function _carSvg(car) {
        const href = `/assets/cars/alfa156_${car}.webp`;
        const wheels = Object.keys(WHEEL_CLIP).map((k) => `
            <clipPath id="a5c-clip-${k}">${WHEEL_CLIP[k]}</clipPath>
            ${WHEEL_CLIP2[k] ? `<clipPath id="a5c-clip2-${k}">${WHEEL_CLIP2[k]}</clipPath>` : ""}
            <g id="a5c-wheel-${k}" class="a5c-wheel" data-level="none" clip-path="url(#a5c-clip-${k})">
                <g${WHEEL_CLIP2[k] ? ` clip-path="url(#a5c-clip2-${k})"` : ""}>
                    <image href="${href}" x="0" y="0" width="${IMG_W}" height="${IMG_H}" filter="url(#a5c-red)"/>
                </g>
            </g>`).join("");
        return `<svg id="a5c-car" viewBox="0 0 ${IMG_W} ${IMG_H}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
            <defs><filter id="a5c-red" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="
                0.40 0.78 0.14 0 0.26
                0.02 0.05 0.01 0 0.03
                0.02 0.05 0.01 0 0.03
                0 0 0 1 0"/></filter></defs>
            <image id="a5c-img" href="${href}" x="0" y="0" width="${IMG_W}" height="${IMG_H}"/>
            ${wheels}
        </svg>`;
    }

    const TILES = {
        l: [
            { id: "engine", icon: "thermostat", label: () => _t("a1_coolant", "Silnik") },
            { id: "battery", icon: "battery_charging_full", label: () => _t("a1t_battery", "Akumulator") },
            { id: "oil", icon: "oil_barrel", label: () => _t("a5c_oil", "Olej") },
        ],
        r: [
            { id: "dtc", icon: "car_crash", label: () => _t("a5c_dtc", "Diagnostyka") },
            { id: "service", icon: "build", label: () => _t("a5c_service", "Do serwisu") },
        ],
    };
    const _tile = (s) => `<section id="a5c-${s.id}" class="a5c-tile"${s.id === "service"
        ? ' role="button" style="cursor:pointer" onclick="ServiceForm.open()"' : ""} data-to="${s.id}" data-level="none">
        <div class="a5c-h"><span class="material-symbols-outlined">${s.icon}</span>${_esc(s.label())}</div>
        <div class="a5c-v"><span id="a5c-${s.id}-val">—</span><small id="a5c-${s.id}-unit"></small></div>
        <div id="a5c-${s.id}-note" class="a5c-s"></div>
    </section>`;

    function html(theme) {
        _carName = carFor(theme);
        return `<div id="a5c-stage" class="a5c-stage" data-car="${_carName}" style="background:${BACKDROP[_carName]}">
            <div id="a5c-carbox" class="a5c-carbox">${_carSvg(_carName)}</div>
            <svg id="a5c-leads" class="a5c-leads" aria-hidden="true"></svg>
            <div class="a5c-col a5c-l">${TILES.l.map(_tile).join("")}</div>
            <div class="a5c-col a5c-r">${TILES.r.map(_tile).join("")}</div>
            ${TYRES.map((ty) => `<div id="a5c-tyre-${ty.k}" class="a5c-tyre" data-level="none"><b id="a5c-tyre-${ty.k}-val">—</b><span id="a5c-tyre-${ty.k}-lbl">bar · ${ty.pl}</span></div>`).join("")}
            <div class="a5c-foot">
                <div id="a5c-alert" class="a5c-alert" hidden><span id="a5c-alert-icon" class="material-symbols-outlined">tire_repair</span><b id="a5c-alert-val"></b><span id="a5c-alert-note"></span></div>
                <button type="button" id="a5c-read" class="a5c-act" onclick="A5Car.readCodes()"><span class="material-symbols-outlined">search</span>${_esc(_t("a5c_read", "Odczytaj kody"))}</button>
                <button type="button" id="a5c-warnings" class="a5c-act" onclick="EngineWarnings.open()"><span class="material-symbols-outlined">warning</span>${_esc(_t("a5c_warnings", "Ostrzeżenia"))}</button>
            </div>
        </div>`;
    }

    // ── render / update / unmount ─────────────────────────────────────────
    function render(container, theme, data) {
        const base = typeof App !== "undefined" && App.getBaseTheme ? App.getBaseTheme() : theme;
        const th = base === "modern" || base === "autodelta" ? base : "heritage";
        const outer = th === "modern" ? "text-slate-900" : "bg-black text-zinc-100";
        container.innerHTML = `<div class="screen-container ${outer}">
            ${AppBar.render(th, data)}
            <main class="content-area overflow-hidden a5c" data-a5-layout="car">${html(theme)}</main>
            ${NavBar.render(th, "a5")}
        </div>`;
        update(data || {});
        const img = _byId("a5c-img");
        if (img && img.addEventListener) img.addEventListener("load", layout);
        if (typeof window !== "undefined" && window.addEventListener && !_onResize) {
            _onResize = () => layout();
            window.addEventListener("resize", _onResize);
        }
        layout();
    }

    function unmount() {
        _closeCodes();
        if (typeof ServiceForm !== "undefined") ServiceForm.close();
        if (typeof EngineWarnings !== "undefined") EngineWarnings.close();
        if (_onResize && typeof window !== "undefined" && window.removeEventListener) {
            window.removeEventListener("resize", _onResize);
        }
        _onResize = null;
    }

    function update(data) {
        for (const id of ["engine", "battery", "oil", "dtc", "service"]) _applyTile(id, tileView(data, id));
        const tv = tyreView(data);
        for (const ty of tv.tyres) {
            _text("a5c-tyre-" + ty.k + "-val", ty.value);
            _text("a5c-tyre-" + ty.k + "-lbl", "bar · " + ty.label);
            _attr(_byId("a5c-tyre-" + ty.k), "data-level", ty.level);
            _attr(_byId("a5c-wheel-" + ty.k), "data-level", ty.level);
        }
        const alert = _byId("a5c-alert");
        if (alert) {
            const engine = engineAlert(data);
            if (engine) {
                alert.hidden = false;
                _attr(alert, "data-level", engine.level);
                _text("a5c-alert-icon", "warning");
                _text("a5c-alert-val", engine.title);
                _text("a5c-alert-note", engine.note);
            } else if (tv.worst) {
                alert.hidden = false;
                _text("a5c-alert-icon", "tire_repair");
                _attr(alert, "data-level", tv.worst.level);
                _text("a5c-alert-val", tv.worst.label + " " + tv.worst.value + " bar");
                _text("a5c-alert-note", _t("a5c_tyre_low", "za niskie ciśnienie"));
            } else {
                alert.hidden = true;
            }
        }
        // Lines follow the badges' colours (a level change recolours them).
        layout();
    }

    function _applyTile(id, v) {
        _text("a5c-" + id + "-val", v.value);
        _text("a5c-" + id + "-unit", v.unit);
        _text("a5c-" + id + "-note", v.note);
        _attr(_byId("a5c-" + id), "data-level", v.level);
    }

    // ── fault codes: read, explain, clear ─────────────────────────────────
    const DTC_ERRORS = {
        moving: ["dtc_err_moving", "Nie w czasie jazdy. Zatrzymaj auto."],
        refused: ["dtc_err_refused", "Sterownik odmówił. Zgaś silnik, zostaw włączony zapłon i spróbuj jeszcze raz."],
        link: ["dtc_err_link", "Sterownik nie odpowiada. Włącz zapłon, a w Ustawieniach moduł obd."],
    };
    const DTC_STATES = {
        present: ["dtc_state_present", "jest teraz", "#ef4444"],
        stored: ["dtc_state_stored", "był wcześniej", "#a1a1aa"],
        pending: ["dtc_state_pending", "niepotwierdzony", "#f59e0b"],
    };

    /** What the ECU sent → plain text fields of a known shape. */
    function _cleanCodes(list) {
        const str = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");
        return (Array.isArray(list) ? list : []).slice(0, 30).map((c) => ({
            code: str(c && c.code, 8) || "?", name: str(c && c.name, 120), desc: str(c && c.desc, 120),
            help: str(c && c.help, 240), cause: str(c && c.cause, 40), state: str(c && c.state, 10),
        }));
    }

    /** The window's markup. `ui`: { busy, confirm, msg: [key, text], cleared }. */
    function codesHtml(codes, ui) {
        const en = _lang() === "en";
        const btn = (act, label, css) => `<button type="button" data-dtc="${act}"${ui.busy ? " disabled" : ""}
            style="flex:1;min-height:56px;border-radius:12px;font-size:17px;font-weight:800;cursor:pointer;${css}${ui.busy ? "opacity:.5;" : ""}">${_esc(label)}</button>`;
        const grey = "border:1px solid #52525b;background:#27272a;color:#f4f4f5;";
        const red = "border:none;background:#dc2626;color:#fff;";
        const rows = (codes || []).map((c) => {
            const st = Object.prototype.hasOwnProperty.call(DTC_STATES, c.state) ? DTC_STATES[c.state] : null;
            const name = en ? (c.desc || c.code) : (c.name || c.desc);
            return `<div data-dtc-row style="padding:10px 0;border-top:1px solid #3f3f46;">
                <div style="display:flex;gap:10px;align-items:baseline;">
                    <b style="font-size:19px;color:#f59e0b;">${_esc(c.code)}</b>
                    <span style="flex:1;font-size:16px;font-weight:700;">${_esc(name)}</span>
                    ${st ? `<span style="font-size:13px;font-weight:700;color:${st[2]};white-space:nowrap;">${_esc(_t(st[0], st[1]))}</span>` : ""}
                </div>
                ${en ? "" : `<div style="font-size:14px;color:#d4d4d8;line-height:1.35;margin-top:3px;">${_esc([c.cause ? c.cause + "." : "", c.help].join(" ").trim())}</div>`}
            </div>`;
        }).join("");
        let body = rows;
        if (ui.busy) body = `<div style="padding:18px 0;font-size:16px;">${_esc(_t("dtc_reading", "Odczytywanie..."))}</div>`;
        else if (codes && !codes.length) body = `<div data-dtc-none style="padding:18px 0;font-size:17px;font-weight:700;color:#22c55e;">${_esc(_t("dtc_none", "Brak kodów błędów"))}</div>`;
        let note = "";
        if (!ui.busy && ui.msg) note = _t(ui.msg[0], ui.msg[1]);
        else if (!ui.busy && ui.cleared) {
            note = codes && codes.length ? _t("dtc_came_back", "Skasowane, ale te kody wróciły od razu: usterka nadal jest.")
                : _t("dtc_cleared", "Kody wyczyszczone");
        }
        const foot = ui.confirm ? `
            <div data-dtc-confirm style="font-size:15px;line-height:1.4;margin:10px 0;color:#fcd34d;">${_esc(_t("dtc_confirm_long",
                "Skasować wszystkie kody ze sterownika silnika? Najpewniej przy zgaszonym silniku i włączonym zapłonie. Usterka, która nadal jest, pokaże się znowu."))}</div>
            <div style="display:flex;gap:12px;">${btn("cancel", _t("fuel_cancel", "Anuluj"), grey)}${btn("clear", _t("dtc_clear_yes", "Tak, skasuj"), red)}</div>`
            : `<div style="display:flex;gap:12px;margin-top:12px;">${btn("close", _t("dtc_close", "Zamknij"), grey)}${btn("read", _t("a5c_read", "Odczytaj kody"), grey)}${
                codes && codes.length ? btn("ask", _t("dtc_clear_all", "Skasuj błędy"), red) : ""}</div>`;
        return `<div style="max-width:760px;width:100%;max-height:100%;box-sizing:border-box;display:flex;flex-direction:column;background:#18181b;border:1px solid #3f3f46;border-radius:16px;padding:14px 18px;color:#f4f4f5;">
            <h2 style="font-size:20px;font-weight:800;margin:0 0 8px;">${_esc(_t("dtc_title", "Błędy silnika"))}</h2>
            <div style="overflow-y:auto;min-height:0;">${body}</div>
            ${note ? `<div data-dtc-msg style="font-size:15px;font-weight:700;color:#fcd34d;margin-top:8px;">${_esc(note)}</div>` : ""}
            ${foot}
        </div>`;
    }

    let _ui = {};

    function _closeCodes() {
        const el = _byId("a5c-codes");
        if (el && el.parentNode) el.parentNode.removeChild(el);
    }

    function _drawCodes() {
        let el = _byId("a5c-codes");
        if (!el) {
            el = document.createElement("div");
            el.id = "a5c-codes";
            el.setAttribute("role", "dialog");
            el.setAttribute("aria-modal", "true");
            el.style.cssText = "position:fixed;inset:0;z-index:150;background:rgba(0,0,0,.8);display:flex;"
                + "align-items:center;justify-content:center;padding:12px;box-sizing:border-box;";
            el.addEventListener("click", (ev) => {
                const b = ev.target && ev.target.closest ? ev.target.closest("[data-dtc]") : null;
                if (!b) return;
                const act = b.getAttribute("data-dtc");
                if (act === "close") _closeCodes();
                else if (act === "read") readCodes();
                else if (act === "clear") clearCodes();
                else { _ui = { confirm: act === "ask" }; _drawCodes(); }
            });
            document.body.appendChild(el);
        }
        el.innerHTML = codesHtml(_codes, _ui);
    }

    function _codesDone(ui) {
        _ui = ui;
        _applyTile("dtc", tileView({}, "dtc"));
        if (_codes === null) _text("a5c-dtc-note", _t("a5c_dtc_failed", "odczyt nieudany"));
        if (_byId("a5c-codes")) _drawCodes();       // closed meanwhile: leave it closed
    }

    /** /api/dtc/read → the tile and the window. An error is never "no codes". */
    async function readCodes() {
        _text("a5c-dtc-note", _t("dtc_reading", "Odczyt…"));
        _ui = { busy: true };
        _drawCodes();
        try {
            const out = await (await fetch("/api/dtc/read")).json();
            if (!out || out.error || !Array.isArray(out.codes)) throw new Error("no answer");
            _codes = _cleanCodes(out.codes);
            _codesDone({});
        } catch (e) {
            _codes = null;
            _codesDone({ msg: DTC_ERRORS.link });
        }
    }

    /** /api/dtc/clear → what is left. A failure keeps the list on screen. */
    async function clearCodes() {
        _ui = { busy: true };
        _drawCodes();
        try {
            const out = await (await fetch("/api/dtc/clear", { method: "POST" })).json();
            if (!out || out.ok !== true) {
                const code = out && (out.error === "moving" || out.error === "refused") ? out.error : "link";
                _codesDone({ msg: DTC_ERRORS[code] });
                return;
            }
            _codes = Array.isArray(out.codes) ? _cleanCodes(out.codes) : null;
            _codesDone(_codes === null ? { msg: DTC_ERRORS.link } : { cleared: true });
        } catch (e) {
            _codesDone({ msg: DTC_ERRORS.link });
        }
    }

    // ── geometry ──────────────────────────────────────────────────────────
    // Fit the car between the tile columns, then place badges and lines.
    function layout() {
        const stage = _byId("a5c-stage");
        const box = _byId("a5c-carbox");
        if (!stage || !box || !stage.getBoundingClientRect) return;
        const st = stage.getBoundingClientRect();
        if (!st.width || !st.height) return;
        const k = _k();
        const colL = stage.querySelector(".a5c-l").getBoundingClientRect();
        const colR = stage.querySelector(".a5c-r").getBoundingClientRect();
        const footH = 70 * k;
        const lo = colL.right - st.left - 12 * k, hi = colR.left - st.left + 12 * k;
        // Largest car whose body fits [lo, hi] and the stage height.
        const W = Math.max(200, Math.min((hi - lo) / (CAR_X1 - CAR_X0), (st.height - footH * 0.6) * IMG_W / IMG_H));
        const H = W * IMG_H / IMG_W;
        const left = (lo + hi) / 2 - W * (CAR_X0 + CAR_X1) / 2;
        const top = (st.height - footH * 0.5) / 2 - H * CAR_YMID;
        box.style.left = left.toFixed(1) + "px";
        box.style.top = top.toFixed(1) + "px";
        box.style.width = W.toFixed(1) + "px";
        box.style.height = H.toFixed(1) + "px";
        const P = ([x, y]) => [left + x * W / IMG_W, top + y * H / IMG_H];
        // Badges stay between the tile columns.
        const xMin = colL.right - st.left + 6 * k, xMax = colR.left - st.left - 6 * k;
        const clampX = (x, w) => Math.max(xMin + w / 2, Math.min(xMax - w / 2, x));
        const clampY = (y, h) => Math.max(h / 2 + 4, Math.min(st.height - footH - h / 2, y));
        let lines = "";
        for (const ty of TYRES) {
            const el = _byId("a5c-tyre-" + ty.k);
            if (!el) continue;
            const r = el.getBoundingClientRect();
            const [x, y] = P(ANCHOR[ty.k]);
            const [dx, dy] = BADGE_OFF[ty.k];
            const bx = clampX(x + dx * k, r.width), by = clampY(y + dy * k, r.height);
            el.style.left = bx.toFixed(1) + "px";
            el.style.top = by.toFixed(1) + "px";
            const lv = el.getAttribute("data-level");
            const hot = lv === "bad" || lv === "warn";
            lines += `<line x1="${x.toFixed(1)}" y1="${y.toFixed(1)}" x2="${bx.toFixed(1)}" y2="${by.toFixed(1)}" class="${hot ? "a5c-ln-bad" : "a5c-ln"}"/>`
                + `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" class="${hot ? "a5c-dot-bad" : "a5c-dot"}"/>`;
        }
        for (const t of stage.querySelectorAll(".a5c-tile")) {
            const b = t.getBoundingClientRect();
            const [x, y] = P(ANCHOR[t.getAttribute("data-to")]);
            const isL = t.parentNode.classList.contains("a5c-l");
            const sx = (isL ? b.right : b.left) - st.left, sy = b.top + b.height / 2 - st.top;
            const mx = isL ? sx + 24 * k : sx - 24 * k;
            lines += `<path d="M${sx.toFixed(1)} ${sy.toFixed(1)} H${mx.toFixed(1)} L${x.toFixed(1)} ${y.toFixed(1)}" class="a5c-ln"/>`
                + `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" class="a5c-dot"/>`;
        }
        const svg = _byId("a5c-leads");
        if (svg && svg.innerHTML !== lines) svg.innerHTML = lines;
    }

    return { render, update, unmount, layout, readCodes, clearCodes, codesHtml, html, carFor, tileView, tyreView, engineAlert, CARS,
             _reset: () => { _codes = null; } };
})();

if (typeof module !== "undefined" && module.exports) module.exports = A5Car;
