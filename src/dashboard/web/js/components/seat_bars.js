/**
 * Fotele na ekranie (modules.seat_climate): pasek z lewej = lewy fotel,
 * pasek z prawej = prawy. Pasek pokazuje, co działa; dotknięcie otwiera
 * dymek wychodzący z tego fotela, a w nim stopnie: grzanie (wspólne dla
 * całego fotela) i chłodzenie (oparcie i siedzisko razem albo osobno).
 *
 * Na 10,1" paski stoją na stałe obok treści, na 7" wysuwają się razem
 * z NavBarem — decyduje serwer (src/core/seat_bars.py: data.seat_bars =
 * {mode, width}), a miejsce robią im BCMRootFont.setBars (index.html)
 * i css/seat_bars.css.
 *
 * Dane: data.seats = web_viewer._seats_summary (src/vehicle/seat_climate.py).
 * Grzanie i chłodzenie jednego fotela wykluczają się; pilnuje tego serwer.
 *
 * Szkielet powstaje raz, potem zmieniają się tylko teksty i atrybuty: paczki
 * danych przychodzą ~15×/s i przerysowanie gubiłoby stuknięcia.
 */
const SeatBars = (() => {
    "use strict";
    const SEATS = ["left", "right"];
    const ZONES = ["back", "cushion"];
    const KINDS = ["heat", ...ZONES];
    const MAX = 3;
    // Po stuknięciu pokazujemy wybrany stopień od razu i przez ten czas nie
    // cofamy go paczką, która była już w drodze.
    const PENDING_MS = 800;
    // Dymek zasłania ekran (także mapę), więc bez dotyku znika sam.
    const AUTO_CLOSE_MS = 12000;
    // Klucze i18n; stan z serwera spoza list nie trafia na ekran.
    const FAULTS = {
        SENSOR: ["seat_f_sensor", "Awaria czujnika temperatury"],
        HOT: ["seat_f_hot", "Za gorąco, grzanie odcięte"],
        NORISE: ["seat_f_norise", "Nie grzeje: sprawdź matę i czujnik"],
        TIME: ["seat_f_time", "Grzanie wyłączone po 60 minutach"],
        RUNAWAY: ["seat_f_runaway", "AWARIA: wyjmij bezpiecznik grzania"],
        LOWV: ["seat_f_lowv", "Grzanie czeka: niskie napięcie"],
        FAN_BACK: ["seat_f_fan_back", "Stoi wentylator oparcia"],
        FAN_CUSHION: ["seat_f_fan_cushion", "Stoi wentylator siedziska"],
        FAN_BOTH: ["seat_f_fan_both", "Stoją oba wentylatory"],
    };
    const WARNINGS = ["LOWV", "FAN_BACK", "FAN_CUSHION", "FAN_BOTH"];
    const STATUS = {
        no_port: ["seat_s_no_port", "Sterownik nieustawiony"],
        offline: ["seat_s_offline", "Brak sterownika"],
        connecting: ["seat_s_connecting", "Łączenie…"],
        simulation: ["seat_s_simulation", "SYMULACJA"],
    };
    const TEXT = {
        left: ["seat_left", "Lewy fotel"], right: ["seat_right", "Prawy fotel"],
        heat: ["seat_heat", "Grzanie"], cool: ["seat_cool", "Chłodzenie"],
        back: ["seat_back", "Oparcie"], cushion: ["seat_cushion", "Siedzisko"],
        whole: ["seat_whole", "cały fotel"], off: ["seat_off", "Wył."],
        together: ["seat_together", "Razem"], split: ["seat_split", "Osobno"],
        close: ["seat_close", "Zamknij"], failed: ["seat_failed", "Nie wysłano, spróbuj ponownie"],
    };
    const SEAT_SVG = `<svg class="seat-pic" viewBox="0 0 80 100" aria-hidden="true">
        <rect class="seat-z" data-zone="back" x="20" y="4" width="22" height="13" rx="6"/>
        <path class="seat-z" data-zone="back" d="M17 22h24q5 0 6 5l5 38q0 5-5 5H27q-5 0-6-5L12 28q0-6 5-6z"/>
        <path class="seat-z" data-zone="cushion" d="M26 75h42q8 0 8 8t-8 9H30q-7 0-8-8t4-9z"/></svg>`;

    let _bars = null;           // {left: {root, temp, note, dots…}, right: …}
    let _panel = null;          // otwarty dymek: {seat, root, …} albo null
    let _seats = null;          // ostatnie data.seats
    let _layoutKey = "";
    let _closeTimer = null;
    const _pending = {};        // "left" → {heat, back, cushion, until}
    const _split = {};          // "left" → true, gdy kierowca wybrał „Osobno”

    const _t = (pair) => (typeof App !== "undefined" && App.t ? App.t(pair[0], pair[1]) : pair[1]);
    const _level = (v) => (Number.isInteger(v) && v >= 0 && v <= MAX ? v : 0);

    function _online() {
        return !!_seats && (_seats.status === "ok" || _seats.status === "simulation");
    }

    /** Stopnie do pokazania: właśnie wybrane albo te z serwera. */
    function _shown(seat) {
        const p = _pending[seat];
        const src = p && performance.now() < p.until ? p : (_seats && _seats[seat]) || {};
        return { heat: _level(src.heat), back: _level(src.back), cushion: _level(src.cushion) };
    }

    /** Stopnie po stuknięciu; grzanie i chłodzenie wykluczają się tak samo
     *  jak w seat_climate.set_levels (czysta funkcja). */
    function merge(now, levels) {
        const next = Object.assign({}, now, levels);
        if (levels.heat) next.back = next.cushion = 0;
        else if (levels.back || levels.cushion) next.heat = 0;
        return next;
    }

    /** Osobne wiersze: wybrane przez kierowcę albo strefy mają różne stopnie. */
    function _isSplit(seat, shown) { return !!_split[seat] || shown.back !== shown.cushion; }

    function _set(el, text) { if (el.textContent !== text) el.textContent = text; }
    function _attr(el, name, value) {
        if (el.getAttribute(name) !== value) el.setAttribute(name, value);
    }
    function _el(tag, cls, html) {
        const el = document.createElement(tag);
        el.className = cls;
        // Tylko stałe znaczniki z tego pliku — żadnych danych.
        if (html) el.innerHTML = html;
        return el;
    }

    // --- Pasek --------------------------------------------------------------
    function _buildBars() {
        _bars = {};
        for (const seat of SEATS) {
            const root = _el("button", "seat-bar", `<b class="seat-temp"></b>${SEAT_SVG}`
                + KINDS.map((kind) => `<span class="seat-line" data-kind="${kind}"><span class="seat-label"></span>
                    <span class="seat-dots"><i></i><i></i><i></i></span></span>`).join("")
                + `<span class="seat-note" role="status"></span>`);
            root.type = "button";
            root.setAttribute("data-seat", seat);
            root.addEventListener("click", () => (_panel && _panel.seat === seat ? close() : open(seat)));
            document.body.appendChild(root);
            _bars[seat] = {
                root, temp: root.querySelector(".seat-temp"), note: root.querySelector(".seat-note"),
                lines: KINDS.map((kind) => root.querySelector(`[data-kind="${kind}"]`)),
            };
        }
    }

    /** Tekst i ton uwagi: błąd fotela przed stanem sterownika. */
    function _note(seat) {
        const code = ((_seats && _seats[seat]) || {}).fault;
        if (Object.prototype.hasOwnProperty.call(FAULTS, code)) {
            return { text: _t(FAULTS[code]), tone: WARNINGS.includes(code) ? "warn" : "bad" };
        }
        const status = STATUS[_seats ? _seats.status : "offline"];
        return { text: status ? _t(status) : "", tone: "" };
    }

    function _temp(seat) {
        const temp = ((_seats && _seats[seat]) || {}).temp;
        return Number.isInteger(temp) ? `${temp}°` : "–";
    }

    function _paint() {
        if (!_bars) return;
        for (const seat of SEATS) {
            const bar = _bars[seat];
            const shown = _shown(seat);
            const note = _note(seat);
            _set(bar.temp, _temp(seat));
            _set(bar.note, note.text);
            _attr(bar.note, "data-tone", note.tone);
            _attr(bar.root, "aria-label", _t(TEXT[seat]));
            _attr(bar.root, "data-online", String(_online()));
            _attr(bar.root, "data-open", String(!!_panel && _panel.seat === seat));
            KINDS.forEach((kind, i) => {
                _set(bar.lines[i].firstElementChild, _t(TEXT[kind]));
                _attr(bar.lines[i], "data-level", String(shown[kind]));
                _attr(bar.root, `data-${kind}`, String(shown[kind]));
            });
        }
        _paintPanel();
    }

    // --- Dymek --------------------------------------------------------------
    /** Wiersz stopni; ``kinds`` = co ustawia (dwie strefy naraz przy „Razem”). */
    function _row(seat, kinds) {
        const row = _el("div", "seat-row", `<span class="seat-row-name"></span><div class="seat-steps">`
            + Array.from({ length: MAX + 1 }, (_, n) => `<button type="button" data-n="${n}"></button>`).join("")
            + `</div>`);
        row.setAttribute("data-kind", kinds[0] === "heat" ? "heat" : "cool");
        const steps = Array.from(row.querySelectorAll("button"));
        steps.forEach((btn, n) => btn.addEventListener("click", () => _send(seat, kinds, n)));
        return { row, kinds, steps, name: row.firstElementChild };
    }

    function open(seat) {
        close();
        const root = _el("div", "seat-panel", `<header><b class="seat-title"></b><span class="seat-temp"></span>
                <span class="seat-note" role="status"></span>
                <button type="button" class="seat-close"><span class="material-symbols-outlined">close</span></button></header>
            <section data-part="heat"><h3><span class="material-symbols-outlined">seat_heat_${seat}</span><span></span><small></small></h3></section>
            <section data-part="cool"><h3><span class="material-symbols-outlined">seat_vent_${seat}</span><span></span>
                <div class="seat-mode"><button type="button" data-mode="together"></button><button type="button" data-mode="split"></button></div></h3></section>`);
        root.setAttribute("role", "dialog");
        root.setAttribute("data-seat", seat);
        const shade = _el("div", "seat-shade");
        shade.addEventListener("click", close);
        const heat = _row(seat, ["heat"]);
        const both = _row(seat, ZONES);
        const zones = ZONES.map((zone) => _row(seat, [zone]));
        root.querySelector('[data-part="heat"]').appendChild(heat.row);
        const cool = root.querySelector('[data-part="cool"]');
        [both, ...zones].forEach((r) => cool.appendChild(r.row));
        const modes = Array.from(root.querySelectorAll("[data-mode]"));
        modes[0].addEventListener("click", () => {
            _split[seat] = false;
            // „Razem” przy różnych stopniach = oba na wyższy z nich.
            const s = _shown(seat);
            if (s.back !== s.cushion) _send(seat, ZONES, Math.max(s.back, s.cushion));
            else _paint();
        });
        modes[1].addEventListener("click", () => { _split[seat] = true; _paint(); });
        root.querySelector(".seat-close").addEventListener("click", close);
        root.addEventListener("pointerdown", _armClose);
        _panel = { seat, root, shade, rows: [heat, both, ...zones], heat, both, zones, modes, failed: false };
        document.body.appendChild(shade);
        document.body.appendChild(root);
        document.documentElement.classList.add("seat-panel-open");
        _armClose();
        _paint();
    }

    function close() {
        if (_closeTimer) { clearTimeout(_closeTimer); _closeTimer = null; }
        if (!_panel) return;
        _panel.root.remove();
        _panel.shade.remove();
        _panel = null;
        document.documentElement.classList.remove("seat-panel-open");
        _paint();
    }

    function _armClose() {
        if (_closeTimer) clearTimeout(_closeTimer);
        _closeTimer = setTimeout(close, AUTO_CLOSE_MS);
    }

    function _paintPanel() {
        if (!_panel) return;
        const { seat, root, heat, both, zones, modes, rows } = _panel;
        const shown = _shown(seat);
        const online = _online();
        const split = _isSplit(seat, shown);
        const note = _panel.failed ? { text: _t(TEXT.failed), tone: "bad" } : _note(seat);
        const noteEl = root.querySelector(".seat-note");
        const left = ((_seats && _seats[seat]) || {}).heat_left_min;
        _set(root.querySelector(".seat-title"), _t(TEXT[seat]));
        _set(root.querySelector(".seat-temp"), _temp(seat));
        _set(noteEl, note.text);
        _attr(noteEl, "data-tone", note.tone);
        _attr(root.querySelector(".seat-close"), "aria-label", _t(TEXT.close));
        _set(root.querySelector('[data-part="heat"] h3 > :nth-child(2)'), _t(TEXT.heat));
        _set(root.querySelector('[data-part="cool"] h3 > :nth-child(2)'), _t(TEXT.cool));
        _set(root.querySelector("small"), shown.heat && Number.isInteger(left) ? `${left} min` : "");
        modes.forEach((btn, i) => {
            _set(btn, _t(i ? TEXT.split : TEXT.together));
            _attr(btn, "aria-pressed", String(split === !!i));
        });
        both.row.hidden = split;
        zones.forEach((z) => { z.row.hidden = !split; });
        _set(heat.name, _t(TEXT.whole));
        _set(both.name, _t(TEXT.whole));
        zones.forEach((z, i) => _set(z.name, _t(TEXT[ZONES[i]])));
        for (const r of rows) {
            const level = shown[r.kinds[0]];
            r.steps.forEach((btn, n) => {
                _set(btn, n ? String(n) : _t(TEXT.off));
                _attr(btn, "aria-pressed", String(n === level));
                // Wyłączyć wolno zawsze, włączyć tylko z działającym sterownikiem.
                const off = n > 0 && !online;
                if (btn.disabled !== off) btn.disabled = off;
            });
        }
    }

    async function _send(seat, kinds, level) {
        const levels = {};
        kinds.forEach((kind) => { levels[kind] = level; });
        const mine = Object.assign(merge(_shown(seat), levels), { until: performance.now() + PENDING_MS });
        _pending[seat] = mine;
        if (_panel) _panel.failed = false;
        _paint();
        try {
            const res = await fetch("/api/seats", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ seat, levels }),
            });
            if (!res.ok) throw new Error(String(res.status));
        } catch (e) {
            // Niewysłane = nie udawaj, że działa: wróć do stanu z serwera.
            if (_pending[seat] === mine) delete _pending[seat];
            if (_panel && _panel.seat === seat) _panel.failed = true;
            _paint();
        }
    }

    /** Każda paczka danych (app.js). Brak data.seat_bars = brak pasków. */
    function sync(data) {
        const rf = window.BCMRootFont;
        const bars = data && data.seat_bars;
        // Paski tylko na ekranie auta: z innego urządzenia serwer i tak
        // odrzuci sterowanie, a telefonowi zabrałyby pół ekranu.
        const here = !!rf && !!rf.setBars && rf.isKiosk();
        const mode = here && bars && (bars.mode === "fixed" || bars.mode === "slide") ? bars.mode : "off";
        const width = mode !== "off" && Number.isInteger(bars.width) ? bars.width : 0;
        const key = `${mode}:${width}`;
        if (key !== _layoutKey) {
            _layoutKey = key;
            if (rf && rf.setBars) rf.setBars(mode, width);
        }
        if (mode === "off") {
            close();
            if (_bars) { SEATS.forEach((s) => _bars[s].root.remove()); _bars = null; }
            return;
        }
        _seats = data.seats && typeof data.seats === "object" ? data.seats : null;
        if (!_bars) _buildBars();
        _paint();
    }

    /** NavBar wysunięty / schowany — paski na 7" idą za nim. */
    function setOpen(shown) { document.documentElement.classList.toggle("seat-bars-open", !!shown); }

    return { sync, setOpen, open, close, merge };
})();
if (typeof window !== "undefined") window.SeatBars = SeatBars;
