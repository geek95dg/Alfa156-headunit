/**
 * A1 Main Screen — "Cannocchiale" (docs/design/a1/PROPOZYCJE.md, koncepcja 1).
 *
 * Two big cowled dials, like the deep tubes of the Alfa 156 cluster, frame
 * a full-height now-playing card: fuel on the left (range in km in the
 * readout window, % and litres under it, the average l/100 chip below),
 * engine (coolant) temperature on the right (the battery voltage chip
 * below). One layout and one dial drawing in all three themes; the dial
 * MATERIAL (chrome / aluminium / carbon, numeral and needle colours) comes
 * from the --a1-* tokens in themes.css.
 *
 * Data: data.a1_gauges (web_viewer._a1_gauges), data.fuel_log
 * (avg_l100_effective), data.live.battery_v. A dial with no real source
 * shows "—" / "brak danych" with the needle parked and greyed; it never
 * shows a made-up default. Taps: fuel → A3 (refuel log), engine and the
 * battery chip → A5 (service), the spectrum band → Audio.
 */

App.registerScreen("a1", (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    // Last progress anchor of the media card (MediaPlayer.progress()).
    let _prog = null;

    function render(container, theme, data) {
        _prog = null;
        const th = theme === "modern" || theme === "autodelta" ? theme : "heritage";
        const outer = th === "modern" ? "text-slate-900" : th === "autodelta" ? "bg-black text-white"
            : "bg-black text-zinc-100";
        container.innerHTML = `<div class="screen-container ${outer}">
            ${AppBar.render(th, data)}
            <main class="content-area overflow-hidden a1c">
                <div class="a1c-col">${_gauges.html("fuel", th)}${_chips.html("l100")}</div>
                ${MediaPlayer.render(data)}
                <div class="a1c-col">${_gauges.html("coolant", th)}${_chips.html("batt")}</div>
            </main>
            ${NavBar.render(th, "a1")}
        </div>`;
        _gauges.apply(data, th);
        _chips.apply(data);
        _media(data);
    }

    function update(data, theme) {
        // Media now-playing — live refresh every tick (no full re-render).
        _media(data);
        // Spectrum band: the payload (15 Hz) only sets the TARGET; the
        // requestAnimationFrame loop below eases the bars toward it.
        _spectrum.setTarget(data.audio_spectrum);
        // Dials and chips.
        _gauges.apply(data, theme);
        _chips.apply(data);
    }

    function unmount() {
        _spectrum.stop();
        _prog = null;
    }

    function _updateEl(id, text) {
        const el = document.getElementById(id);
        if (el && el.textContent !== text) el.textContent = text;
    }

    function _media(data) {
        _updateEl("media-title", data.bt_media_title || _t("no_media", "No media"));
        _updateEl("media-artist", data.bt_media_artist || "---");
        _updateEl("media-playpause", data.bt_media_playing ? "pause" : "play_arrow");
        _updateEl("media-mute-icon", data.audio_muted ? "volume_off" : "volume_up");
        // Volume slider — reflect backend level, but don't fight the user
        // while they're dragging it.
        const volEl = document.getElementById("media-volume");
        if (volEl && document.activeElement !== volEl && data.audio_volume != null
                && Number.isFinite(Number(data.audio_volume))) {
            volEl.value = data.audio_volume;
            _updateEl("media-vol-num", String(Math.round(Number(data.audio_volume))));
        }
        if (typeof MediaPlayer !== "undefined" && MediaPlayer.progress) {
            const p = MediaPlayer.progress(data, _prog, Date.now());
            _prog = p.last;
            const row = document.getElementById("media-prog");
            if (row && row.getAttribute("data-empty") !== (p.empty ? "1" : "0")) {
                row.setAttribute("data-empty", p.empty ? "1" : "0");
            }
            _updateEl("media-pos", p.pos);
            _updateEl("media-dur", p.dur);
            const bar = document.getElementById("media-bar");
            const w = (p.frac * 100).toFixed(1) + "%";
            if (bar && bar.style.width !== w) bar.style.width = w;
        }
    }

    // Decimal number in the UI language: "6,2" in Polish, "6.2" in English.
    function _num(v, digits) {
        const s = Number(v).toFixed(digits);
        const lang = typeof App !== "undefined" && App.getLang ? App.getLang() : "pl";
        return lang === "en" ? s : s.replace(".", ",");
    }

    // ── Chips under the dials ─────────────────────────────────────────────
    //  - "l100": the consumption the range is computed from
    //    (a1_gauges.fuel.range_l100: refuel log > manual > trip > config
    //    default, "~" when it is only the default), else the refuel log's
    //    own average (fuel_log.avg_l100_effective) → "6,2 l/100 średnio";
    //  - "batt": live.battery_v → "14,1 V akumulator", amber below 11,8 V.
    // "—" without a value; never a placeholder number.
    const _chips = (() => {
        const BATT_LOW_V = 11.8;
        const SPEC = {
            l100: { icon: "local_gas_station", label: () => _t("a1_avg_l100", "średnio"), go: "a3" },
            batt: { icon: "battery_charging_full", label: () => _t("a1_battery", "akumulator"), go: "a5" },
        };

        // Pure: payload → { value, level } of one chip. Exported for the node test.
        function view(kind, data) {
            const d = data && typeof data === "object" ? data : {};
            const ok = (v, lo, hi) => typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;
            if (kind === "l100") {
                const fuel = d.a1_gauges && d.a1_gauges.fuel ? d.a1_gauges.fuel : null;
                const fl = d.fuel_log && typeof d.fuel_log === "object" ? d.fuel_log : null;
                if (fuel && ok(fuel.range_l100, 1, 40)) {
                    const approx = fuel.range_basis === "default" ? "~" : "";
                    return { value: approx + _num(fuel.range_l100, 1) + " l/100", level: "" };
                }
                if (fl && fl.running === true && ok(fl.avg_l100_effective, 1, 40)) {
                    return { value: _num(fl.avg_l100_effective, 1) + " l/100", level: "" };
                }
                return { value: "—", level: "" };
            }
            const b = d.live && d.live.battery_v && typeof d.live.battery_v === "object" ? d.live.battery_v : null;
            if (b && ok(b.v, 5, 20)) {
                return { value: _num(b.v, 1) + " V", level: b.v < BATT_LOW_V ? "warn" : "" };
            }
            return { value: "—", level: "" };
        }

        function html(kind) {
            const s = SPEC[kind];
            return `<div id="a1-${kind}-chip" class="a1-chip" role="button" onclick="App.navigateTo('${s.go}')">
                <span class="material-symbols-outlined">${s.icon}</span>
                <div class="a1-chip-tx"><span id="a1-${kind}-val" class="a1-chip-v">—</span><span class="a1-chip-l">${s.label()}</span></div>
            </div>`;
        }

        function apply(data) {
            for (const kind of Object.keys(SPEC)) {
                const v = view(kind, data);
                _updateEl("a1-" + kind + "-val", v.value);
                const el = document.getElementById("a1-" + kind + "-val");
                const c = v.level ? "var(--gauge-" + v.level + "-text)" : "";
                if (el && el.getAttribute("data-c") !== c) {
                    el.style.color = c;
                    el.setAttribute("data-c", c);
                }
            }
        }

        return { view, html, apply, BATT_LOW_V };
    })();

    // ── Dials: fuel (left) and engine temperature (right) ────────────────
    // One data model (view() → model(): value, scale, zones, level) and one
    // drawing: the "cannocchiale" — a visor crescent over a chrome ring, a
    // deep face, the zone band on the rim (the active zone lit, the others
    // dimmed), ticks, numerals, a tapered needle and, in the free lower
    // sector, the readout window ("630 km" / "62 % · 39 l"). viewBox
    // "-12 -16 224 228", centre (100, 100), 240° sweep from 150°.
    // Static parts are drawn once per zone set; a payload only moves the
    // needle, recolours zones and rewrites the readout.
    const _gauges = (() => {
        const COOLANT_MIN = 50, COOLANT_MAX = 130;   // dial scale, °C
        // Colour zones. The backend sends them from config a1_gauges.*
        // (web_viewer.a1_gauge_zones); these are the same defaults, used
        // when the payload has none (old backend) or a nonsense value.
        //  - fuel: red below the reserve (fuel_sender.reserve_litres of the
        //    tank — Alfa 156: 8 of 63 l ≈ 13 %, fuel.reserve_pct), amber
        //    below fuel.amber_pct (reserve + 12 points), green above;
        //  - coolant °C: blue < cold, cyan < warming, green, amber > warn,
        //    red > hot (the A5 card uses the same warn/hot, live.js).
        const FUEL_LOW_DEFAULT = 15, FUEL_AMBER_MARGIN = 12;
        const COOLANT_ZONES = { cold: 60, warming: 80, warn: 100, hot: 105 };
        const A0 = 150, SWEEP = 240;                 // degrees, clockwise from +x
        const PARK = A0 - 14;                        // needle with no value
        const lowOf = (g) => (g && Number.isFinite(g.reserve_pct) && g.reserve_pct >= 0
                              && g.reserve_pct <= 50 ? g.reserve_pct : FUEL_LOW_DEFAULT);
        const amberOf = (g, low) => (g && Number.isFinite(g.amber_pct) && g.amber_pct >= low
                                     && g.amber_pct <= 100 ? g.amber_pct : low + FUEL_AMBER_MARGIN);
        function zonesOf(g) {
            const z = g && g.zones && typeof g.zones === "object" ? g.zones : null;
            if (!z) return COOLANT_ZONES;
            const v = [z.cold, z.warming, z.warn, z.hot];
            const ok = v.every((x) => Number.isFinite(x) && x >= -20 && x <= 140)
                && v[0] < v[1] && v[1] < v[2] && v[2] < v[3];
            return ok ? { cold: z.cold, warming: z.warming, warn: z.warn, hot: z.hot } : COOLANT_ZONES;
        }
        const coolantPos = (c) => Math.max(0, Math.min(100, 100 * (c - COOLANT_MIN) / (COOLANT_MAX - COOLANT_MIN)));
        const t = _t;

        // Pure: payload → what one dial shows. Exported for the node test.
        //  value / unit: the big readout ("630" + " km", "88" + "°C",
        //    "—", "?"); note: the line under it; level: the zone colour
        //    token (--gauge-<level>), "none" = no reading (needle parked);
        //  noteLevel: colour of the note ("" = the theme's mid grey);
        //  fill: needle position on the scale in % (0 = empty / 50 °C).
        function view(kind, g) {
            const src = g && typeof g.source === "string" ? g.source : "none";
            if (kind === "fuel") {
                const pct = g && Number.isFinite(g.pct) ? Math.max(0, Math.min(100, g.pct)) : null;
                const low = lowOf(g);
                const amber = amberOf(g, low);
                if (src === "stale") {
                    // The refuel log cannot tell the km since the last full
                    // fill (no GPS fix for hours, no odometer reading): "?"
                    // and what to do, never a full tank it does not know.
                    // No odometer at the last full fill: a reading now
                    // cannot help — ask for one at the next refuel.
                    const note = g && g.reason === "no_fill_odometer"
                        ? t("a1_fuel_stale_fill", "licznik przy tankowaniu")
                        : t("a1_fuel_stale", "wpisz licznik");
                    return { fill: 0, level: "none", value: "?", unit: "", note, noteLevel: "warn",
                             state: "stale", low, amber };
                }
                if (src === "none" || pct == null) {
                    return { fill: 0, level: "none", value: "—", unit: "", note: t("a1_no_data", "brak danych"),
                             noteLevel: "", state: "none", low, amber };
                }
                const level = pct < low ? "bad" : pct < amber ? "warn" : "ok";
                const estimate = src === "estimate";
                const km = g.range_km;
                const hasKm = Number.isFinite(km) && km >= 0 && km <= 20000;
                const approx = hasKm && (g.range_approx === true || estimate) ? "~" : "";
                // Readout: the range in km (what the driver plans with); the
                // percentage alone when there is no range.
                const value = hasKm ? approx + Math.round(km) : String(Math.round(pct));
                const unit = hasKm ? " km" : " %";
                const parts = [Math.round(pct) + " %"];
                if (pct < low) parts.push(t("a1_reserve", "rezerwa"));
                if (estimate) parts.push(t("a1_estimate", "szac."));
                else if (src === "demo") parts.push(t("a1_demo", "demo"));
                else if (Number.isFinite(g.litres) && g.litres >= 0 && pct >= low) parts.push(Math.round(g.litres) + " l");
                if (!hasKm) parts.shift();
                return { fill: pct, level, value, unit, note: parts.join(" · "), noteLevel: level,
                         state: pct < low ? "low" : "ok", estimate, low, amber };
            }
            const c = g && Number.isFinite(g.c) ? g.c : null;
            const z = zonesOf(g);
            if (src === "none" || c == null) {
                return { fill: 0, level: "none", value: "—", unit: "", note: t("a1_no_data", "brak danych"),
                         noteLevel: "", state: "none", zones: z };
            }
            let level, state, note;
            if (c > z.hot) { level = "bad"; state = "hot"; note = t("a1_hot", "przegrzanie!"); }
            else if (c > z.warn) { level = "warn"; state = "warm"; note = t("a1_coolant_high", "wysoka"); }
            else if (c >= z.warming) { level = "ok"; state = "ok"; note = t("a1_coolant_ok", "w normie"); }
            else if (c >= z.cold) { level = "warming"; state = "warming"; note = t("a1_coolant_warming", "rozgrzewa się"); }
            else { level = "cold"; state = "cold"; note = t("a1_coolant_cold", "zimny"); }
            // "gauge": read from the centre-console gauge's sender wire
            // (Pro Micro, src/vehicle/coolant_gauge.py) until OBD works;
            // "approx" while only one calibration point exists. Critical
            // (red) keeps its word alone: the readout window is narrow.
            const approx = src === "gauge" && g.approx === true;
            if (level !== "bad") {
                if (approx) note = t("a1_approx", "przybl.");
                else if (src === "demo") note += " · " + t("a1_demo", "demo");
            }
            return { fill: coolantPos(c), level, value: (approx ? "~" : "") + Math.round(c), unit: "°C",
                     note, noteLevel: level, state, zones: z, estimate: approx };
        }

        // Pure: view → the scale the dial draws. ``zones`` are
        // [from, to, level] in scale units, clipped to [min, max];
        // ``marks`` the labelled values; ``frac`` the needle 0..1.
        // Coolant has NO "90" numeral on purpose: the needle rests near
        // 90 °C for the whole drive and would sit on it (the 90 major tick
        // stays; the readout carries the exact number).
        function model(kind, v) {
            const clip = (a) => Math.max(lo, Math.min(hi, a));
            let lo, hi, zones, marks;
            if (kind === "fuel") {
                lo = 0; hi = 100;
                const low = Number.isFinite(v.low) ? v.low : FUEL_LOW_DEFAULT;
                const amber = Number.isFinite(v.amber) ? v.amber : low + FUEL_AMBER_MARGIN;
                zones = [[0, low, "bad"], [low, amber, "warn"], [amber, 100, "ok"]];
                marks = [[0, "0"], [50, "½"], [100, "1"]];
            } else {
                lo = COOLANT_MIN; hi = COOLANT_MAX;
                const z = v.zones || COOLANT_ZONES;
                zones = [[lo, z.cold, "cold"], [z.cold, z.warming, "warming"], [z.warming, z.warn, "ok"],
                         [z.warn, z.hot, "warn"], [z.hot, hi, "bad"]];
                marks = [[COOLANT_MIN, String(COOLANT_MIN)], [COOLANT_MAX, String(COOLANT_MAX)]];
            }
            zones = zones.map(([a, b, k]) => [clip(a), clip(b), k]).filter(([a, b]) => b > a);
            const frac = Math.max(0, Math.min(1, (Number(v.fill) || 0) / 100));
            return { min: lo, max: hi, zones, marks, frac, level: v.level };
        }

        // Needle angle in degrees for a view (parked below the scale when
        // there is no reading, like a cluster with the ignition off).
        const angleOf = (m) => (m.level === "none" ? PARK : A0 + m.frac * SWEEP);

        // ── SVG drawing ───────────────────────────────────────────────────
        const RAD = Math.PI / 180;
        const f1 = (n) => (Math.round(n * 10) / 10).toString();
        const pt = (r, a) => [100 + r * Math.cos(a * RAD), 100 + r * Math.sin(a * RAD)];
        function arc(r, a, b) {
            const [x0, y0] = pt(r, a), [x1, y1] = pt(r, b);
            return `M${f1(x0)} ${f1(y0)} A${r} ${r} 0 ${b - a > 180 ? 1 : 0} 1 ${f1(x1)} ${f1(y1)}`;
        }
        const V = (n) => `var(--a1-${n})`;

        function dialSvg(kind, m) {
            const id = "a1-" + kind;
            const fr = (x) => (x - m.min) / (m.max - m.min);
            const ang = (x) => A0 + fr(x) * SWEEP;
            let s = `<svg class="a1g-svg" viewBox="-12 -16 224 228" preserveAspectRatio="xMidYMid meet" aria-hidden="true"><defs>`
                + `<linearGradient id="${id}-chrome" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:${V("chrome-a")}"/><stop offset=".35" style="stop-color:${V("chrome-b")}"/><stop offset=".55" style="stop-color:${V("chrome-c")}"/><stop offset="1" style="stop-color:${V("chrome-d")}"/></linearGradient>`
                + `<radialGradient id="${id}-face" cx=".5" cy=".62" r=".62"><stop offset="0" style="stop-color:${V("face-hi")}"/><stop offset=".78" style="stop-color:${V("face")}"/><stop offset="1" style="stop-color:${V("face-lo")}"/></radialGradient>`
                + `<linearGradient id="${id}-cowl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:${V("cowl")};stop-opacity:${V("cowl-op")}"/><stop offset=".42" style="stop-color:${V("cowl")};stop-opacity:0"/></linearGradient>`
                + `<linearGradient id="${id}-hood" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:${V("hood-a")}"/><stop offset="1" style="stop-color:${V("hood-b")}"/></linearGradient>`
                + `<pattern id="${id}-carbon" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="#0b0b0c"/><rect width="3" height="3" fill="#1a1a1c"/><rect x="3" y="3" width="3" height="3" fill="#151517"/></pattern>`
                + `</defs>`;
            // Visor (the hood over the tube): a crescent above the ring.
            const [h0x, h0y] = pt(110, 196), [h1x, h1y] = pt(110, 344), [h2x, h2y] = pt(97, 352), [h3x, h3y] = pt(97, 188);
            s += `<path d="M${f1(h0x)} ${f1(h0y)} A110 110 0 0 1 ${f1(h1x)} ${f1(h1y)} L${f1(h2x)} ${f1(h2y)} A97 97 0 0 0 ${f1(h3x)} ${f1(h3y)} Z" fill="url(#${id}-hood)"/>`;
            // Chrome ring + deep face (+ carbon weave on autodelta) + the
            // visor's shadow inside the tube.
            s += `<circle cx="100" cy="100" r="96" fill="none" stroke="url(#${id}-chrome)" stroke-width="7"/>`
                + `<circle cx="100" cy="100" r="92.5" fill="url(#${id}-face)"/>`
                + `<circle cx="100" cy="100" r="92.5" fill="url(#${id}-carbon)" style="opacity:${V("carbon")}"/>`
                + `<circle cx="100" cy="100" r="92.5" fill="url(#${id}-cowl)"/>`;
            // Zone band on the rim: recoloured by _set().
            for (const [a, b, k] of m.zones) {
                s += `<path id="${id}-zone-${k}" class="a1g-zone" d="${arc(84, ang(a) + 0.6, ang(b) - 0.6)}" fill="none" stroke-width="5" style="stroke:var(--gauge-${k});stroke-opacity:${V("zone-off")}"/>`;
            }
            // Ticks: 9 (majors at both ends and in the middle).
            for (let i = 0; i <= 8; i++) {
                const a = A0 + (i / 8) * SWEEP, major = i % 4 === 0;
                const [x0, y0] = pt(79, a), [x1, y1] = pt(major ? 67 : 72, a);
                s += `<line x1="${f1(x0)}" y1="${f1(y0)}" x2="${f1(x1)}" y2="${f1(y1)}" style="stroke:${V("numeral")}" stroke-width="${major ? 3 : 1.4}" stroke-linecap="round" opacity="${major ? 1 : 0.7}"/>`;
            }
            // Numerals at r = 50; the end ones 8° in from the end ticks so
            // the text never sits on a tick.
            for (const [x, label] of m.marks) {
                let a = ang(x);
                if (x === m.min) a += 8; else if (x === m.max) a -= 8;
                const [lx, ly] = pt(50, a);
                s += `<text x="${f1(lx)}" y="${f1(ly + 5.3)}" text-anchor="middle" font-size="15" font-weight="500" style="fill:${V("numeral")}">${label}</text>`;
            }
            // Readout window in the free lower sector.
            s += `<text id="${id}-readout" class="a1g-readout" x="100" y="161" text-anchor="middle" font-size="29" font-weight="700" style="fill:${V("text")};font-variant-numeric:tabular-nums">`
                + `<tspan id="${id}-val">—</tspan><tspan id="${id}-unit" font-size="13" font-weight="600" dx="2" style="fill:${V("mid")}"></tspan></text>`
                + `<text id="${id}-note" class="a1g-note" x="100" y="178" text-anchor="middle" font-size="11" font-weight="600" style="fill:${V("mid")}"></text>`;
            // Needle (tapered, with a soft blurred copy as its shadow),
            // drawn along +x and turned by CSS round the hub.
            s += `<g id="${id}-needle" class="a1g-needle" style="transform:rotate(${PARK}deg);opacity:.55">`
                + `<path class="a1g-needle-body" d="M86 97.6 L178 99.3 L178 100.7 L86 102.4 Z" style="fill:${V("dim")}"/>`
                + `<path class="a1g-needle-body" d="M86 97.6 L178 99.3 L178 100.7 L86 102.4 Z" style="fill:${V("dim")}" opacity=".35" filter="blur(1.6px)"/></g>`;
            s += `<circle cx="100" cy="100" r="10" style="fill:${V("hub")}" stroke="url(#${id}-chrome)" stroke-width="2.4"/>`;
            // Icon under the hub (Material Symbols ligature).
            s += `<text id="${id}-icon" class="a1g-icon" x="100" y="131" text-anchor="middle" font-size="18" style="fill:${V("dim")}">${kind === "fuel" ? "local_gas_station" : "thermostat"}</text>`;
            return s + `</svg>`;
        }

        function html(kind, theme) {
            const label = kind === "fuel" ? t("a1_fuel", "Paliwo") : t("a1_coolant", "Silnik");
            const go = kind === "fuel" ? "a3" : "a5";
            return `<div id="a1-${kind}-gauge" class="a1-gauge" role="button" onclick="App.navigateTo('${go}')" data-gauge="${kind}" data-style="dial" data-theme-of="${theme || "heritage"}" data-state="none" data-level="none" data-estimate="0">`
                + `<div id="a1-${kind}-dial" class="a1-gauge-dial" data-key=""></div>`
                + `<div class="a1-gauge-label">${label}</div></div>`;
        }

        // Write a style property / attribute only when it changes (the
        // payload comes several times a second).
        function _css(e, prop, val) {
            if (!e) return;
            const k = "data-s-" + prop;
            if (e.getAttribute(k) !== val) {
                e.style[prop] = val;
                e.setAttribute(k, val);
            }
        }
        function _attr(e, k, val) {
            if (e && e.getAttribute(k) !== val) e.setAttribute(k, val);
        }
        const byId = (id) => document.getElementById(id);

        function _set(kind, v, theme) {
            const root = byId("a1-" + kind + "-gauge");
            if (!root) return;
            // Theme switch at runtime: the drawing is the same, only the
            // tokens (CSS) change; remember it for the tests / debugging.
            if (theme) _attr(root, "data-theme-of", theme);
            const m = model(kind, v);
            const host = byId("a1-" + kind + "-dial");
            if (host) {
                const key = m.zones.map((z) => z.join(":")).join(",");
                if (host.getAttribute("data-key") !== key) {
                    host.innerHTML = dialSvg(kind, m);
                    host.setAttribute("data-key", key);
                }
            }
            const none = v.level === "none";
            // Zone band: the active zone lit, the others dimmed; all dimmed
            // without a reading, so no colour suggests one.
            for (const [, , k] of m.zones) {
                _css(byId("a1-" + kind + "-zone-" + k), "strokeOpacity",
                     !none && k === v.level ? "1" : "var(--a1-zone-off)");
            }
            const needle = byId("a1-" + kind + "-needle");
            _css(needle, "transform", "rotate(" + f1(angleOf(m)) + "deg)");
            _css(needle, "opacity", none ? "0.55" : "1");
            if (needle && needle.querySelectorAll) {
                for (const p of needle.querySelectorAll(".a1g-needle-body")) {
                    _css(p, "fill", none ? "var(--a1-dim)" : "var(--a1-needle)");
                }
            }
            _attr(root, "data-state", v.state);
            _attr(root, "data-level", v.level);
            _attr(root, "data-estimate", v.estimate ? "1" : "0");
            _updateEl("a1-" + kind + "-val", v.value);
            _updateEl("a1-" + kind + "-unit", v.unit || "");
            _updateEl("a1-" + kind + "-note", v.note || "");
            // The note in the zone's text colour (the light theme has darker
            // text tokens); the big number turns red only when critical.
            _css(byId("a1-" + kind + "-note"), "fill",
                 v.noteLevel ? "var(--gauge-" + v.noteLevel + "-text)" : "var(--a1-mid)");
            _css(byId("a1-" + kind + "-val"), "fill",
                 v.level === "bad" ? "var(--gauge-bad-text)" : "var(--a1-text)");
            _css(byId("a1-" + kind + "-icon"), "fill",
                 none ? "var(--a1-dim)" : "var(--gauge-" + v.level + "-text)");
        }

        function apply(data, theme) {
            const g = data && typeof data.a1_gauges === "object" && data.a1_gauges ? data.a1_gauges : {};
            _set("fuel", view("fuel", g.fuel), theme);
            _set("coolant", view("coolant", g.coolant), theme);
        }

        return { html, apply, view, model, angleOf, A0, SWEEP, PARK, COOLANT_MIN, COOLANT_MAX,
                 COOLANT_ZONES, FUEL_LOW_DEFAULT, FUEL_AMBER_MARGIN };
    })();

    // ── Spectrum band renderer (in the media card) ─────────────────────────
    // Data: data.audio_spectrum = 16 levels 0..1 from src/audio/spectrum.py,
    // already in dBFS and smoothed there; zeros = silence. Here:
    //  - keep the last frame as the target and ease toward it every animation
    //    frame (fast up, slower down), with falling peak-hold caps;
    //  - a 2 px baseline per band, so silence still shows a live strip
    //    instead of an empty box;
    //  - the loop runs only while the canvas is on screen and something still
    //    moves; leaving A1 (unmount) or a re-render stops it;
    //  - colours come from the theme (--spectrum-* in themes.css, falling back
    //    to --color-primary/--color-accent), the gradient is cached per size
    //    and colours, and a browser without ctx.roundRect gets fillRect.
    const _spectrum = (() => {
        const N = 16;
        const ATTACK_S = 0.05;       // easing time constant up
        const RELEASE_S = 0.14;      // ... and down (backend already smooths)
        const PEAK_HOLD_S = 0.45;
        const PEAK_FALL = 0.7;       // levels per second once the hold ends
        const BASE_PX = 2;
        const GAP = 2;
        const target = new Array(N).fill(0);
        const cur = new Array(N).fill(0);
        const peak = new Array(N).fill(0);
        const hold = new Array(N).fill(0);
        let raf = 0;
        let lastT = 0;
        let cache = { canvas: null, key: "", colors: null, grad: null };

        function _raf(fn) {
            return (typeof requestAnimationFrame === "function")
                ? requestAnimationFrame(fn) : setTimeout(() => fn(Date.now()), 16);
        }
        function _caf(id) {
            if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(id);
            else clearTimeout(id);
        }

        function setTarget(bands) {
            const arr = Array.isArray(bands) ? bands : [];
            for (let i = 0; i < N; i++) {
                const v = Number(arr[i]);
                target[i] = Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0;
            }
            if (!raf) {
                lastT = 0;
                raf = _raf(_frame);
            }
        }

        function stop() {
            if (raf) _caf(raf);
            raf = 0;
            lastT = 0;
            cache = { canvas: null, key: "", colors: null, grad: null };
        }

        function _cssVar(el, name) {
            try {
                return getComputedStyle(el).getPropertyValue(name).trim();
            } catch (e) {
                return "";
            }
        }

        function _colors(canvas) {
            const top = _cssVar(canvas, "--spectrum-top") || _cssVar(canvas, "--color-primary") || "#f59e0b";
            return {
                top,
                bottom: _cssVar(canvas, "--spectrum-bottom") || _cssVar(canvas, "--color-accent") || top,
                peak: _cssVar(canvas, "--spectrum-peak") || top,
                base: _cssVar(canvas, "--spectrum-base") || "rgba(127,127,127,0.35)",
            };
        }

        function _step(dt) {
            let moving = false;
            const aUp = 1 - Math.exp(-dt / ATTACK_S);
            const aDn = 1 - Math.exp(-dt / RELEASE_S);
            for (let i = 0; i < N; i++) {
                const d = target[i] - cur[i];
                cur[i] += d * (d > 0 ? aUp : aDn);
                if (Math.abs(target[i] - cur[i]) < 0.002) cur[i] = target[i];
                else moving = true;
                if (cur[i] >= peak[i]) {
                    peak[i] = cur[i];
                    hold[i] = PEAK_HOLD_S;
                } else if (hold[i] > 0) {
                    hold[i] -= dt;
                    moving = true;
                } else {
                    peak[i] = Math.max(cur[i], peak[i] - PEAK_FALL * dt);
                    if (peak[i] > cur[i]) moving = true;
                }
            }
            return moving;
        }

        function _draw(canvas) {
            const ctx = canvas.getContext("2d");
            if (!ctx) return;
            const dpr = window.devicePixelRatio || 1;
            const w = Math.round(canvas.clientWidth);
            const h = Math.round(canvas.clientHeight);
            if (w <= 0 || h <= 0) return;
            const pw = Math.round(w * dpr);
            const ph = Math.round(h * dpr);
            if (canvas.width !== pw || canvas.height !== ph) {
                canvas.width = pw;
                canvas.height = ph;
            }
            // setTransform, not scale(): scale() piles up on every resize.
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.clearRect(0, 0, w, h);

            if (cache.canvas !== canvas) {
                cache = { canvas, key: "", colors: _colors(canvas), grad: null };
            }
            const c = cache.colors;
            const key = h + "|" + c.top + "|" + c.bottom;
            if (cache.key !== key || !cache.grad) {
                const g = ctx.createLinearGradient(0, 0, 0, h);
                g.addColorStop(0, c.top);
                g.addColorStop(1, c.bottom);
                cache.grad = g;
                cache.key = key;
            }

            const barW = Math.max(2, (w - GAP * (N + 1)) / N);
            const usable = h - BASE_PX - 3;            // room for the peak cap
            const round = typeof ctx.roundRect === "function";
            for (let i = 0; i < N; i++) {
                const x = GAP + i * (barW + GAP);
                ctx.fillStyle = c.base;
                ctx.fillRect(x, h - BASE_PX, barW, BASE_PX);
                const barH = cur[i] * usable;
                if (barH >= 0.5) {
                    const y = h - BASE_PX - barH;
                    ctx.fillStyle = cache.grad;
                    if (round && barH > 3) {
                        ctx.beginPath();
                        ctx.roundRect(x, y, barW, barH, 1.5);
                        ctx.fill();
                    } else {
                        ctx.fillRect(x, y, barW, barH);
                    }
                }
                if (peak[i] > 0.02) {
                    const py = h - BASE_PX - peak[i] * usable - 2;
                    ctx.fillStyle = c.peak;
                    ctx.fillRect(x, Math.max(0, py), barW, 1.5);
                }
            }
        }

        function _frame(t) {
            raf = 0;
            const canvas = document.getElementById("spectrum-canvas");
            if (!canvas || canvas.isConnected === false) {
                stop();
                return;
            }
            const now = Number.isFinite(t) ? t : Date.now();
            const dt = lastT ? Math.min(0.1, Math.max(0, (now - lastT) / 1000)) : 1 / 60;
            lastT = now;
            const moving = _step(dt);
            try {
                _draw(canvas);
            } catch (e) {
                stop();
                throw e;
            }
            // Idle when nothing moves; the next payload restarts the loop.
            if (moving) raf = _raf(_frame);
        }

        return { setTarget, stop, _state: () => ({ target: target.slice(), cur: cur.slice(),
                                                   peak: peak.slice(), running: !!raf }) };
    })();

    return { render, update, unmount, _spectrum, _gauges, _chips };
})());
