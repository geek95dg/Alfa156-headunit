/**
 * A1 Main Screen — music-centric hub (now-playing card + volume + spectrum).
 *
 * Trimmed for the quick-start build: the engine-temp / fuel / oil-pressure /
 * avg-speed / voltage tiles are gone (those modules are off and only rendered
 * zeros). A1 is now the large media card + a tappable equalizer strip, in all
 * three themes, flanked by two gauges drawn in the theme's style (heritage
 * arc with needle, modern ring with icon, autodelta tube): fuel level with
 * the range in km on the left, engine (coolant) temperature on the right —
 * data.a1_gauges, built in web_viewer._a1_gauges(). A gauge with no real
 * source is grey "brak danych"; it never shows a made-up default.
 */

App.registerScreen("a1", (() => {
    // A1 layouts. Which one is on screen is Settings → Motyw → "Układ A1"
    // (display.dashboard.a1_layout, App.getConfig().a1_layout), independent
    // of the theme; "auto" (or nothing saved) = the theme's default below:
    //   - dials → screens/a1_cannocchiale.js (two big dials);
    //   - tiles → screens/a1_tiles.js (tile board);
    //   - music → screens/a1_music.js (big cover + vitals strip);
    //   - nav → screens/a1_nav.js (music, with the next maneuver from Android
    //     Auto in place of the cover while the phone is guiding);
    //   - classic → the media card + side gauges below.
    // The spectrum loop stays here: every layout that has a
    // #spectrum-canvas gets it drawn by the same _spectrum.
    const LAYOUTS = {
        dials: () => (typeof A1Cannocchiale !== "undefined" ? A1Cannocchiale : null),
        tiles: () => (typeof A1Tiles !== "undefined" ? A1Tiles : null),
        music: () => (typeof A1Music !== "undefined" ? A1Music : null),
        nav: () => (typeof A1Nav !== "undefined" ? A1Nav : null),
    };
    // "auto": the dark skins get the new layouts (cannocchiale = amber tile
    // board, corsa = music first), studio the light tiles; the three base
    // themes keep the classic A1.
    const A1_AUTO = { cannocchiale: "tiles", studio: "tiles", corsa: "music" };
    // app.js passes the skin name (not its base) only for skins listed in
    // ``skins``; the base themes arrive as themselves anyway.
    const SKINS = ["cannocchiale", "studio", "corsa"];
    /** The layout name for a theme + the saved setting (pure). */
    function layoutFor(theme, setting) {
        if (setting === "classic" || Object.prototype.hasOwnProperty.call(LAYOUTS, setting)) return setting;
        return A1_AUTO[theme] || "classic";
    }
    // The layout module currently on screen (null = classic).
    let _layout = null;
    const _base = (theme) => (typeof App !== "undefined" && App.getBaseTheme ? App.getBaseTheme() : theme);
    const _setting = () => {
        const cfg = typeof App !== "undefined" && App.getConfig ? App.getConfig() : null;
        return cfg ? cfg.a1_layout : undefined;
    };

    function render(container, theme, data) {
        const name = layoutFor(theme, _setting());
        const pick = LAYOUTS[name];
        _layout = pick ? pick() : null;
        if (_layout) {
            _layout.render(container, theme, data);
            return;
        }
        // Classic (or a missing script): the classic A1 of the base palette.
        const base = SKINS.includes(theme) ? _base(theme) : theme;
        if (base === "modern") container.innerHTML = _renderModern(data);
        else if (base === "autodelta") container.innerHTML = _renderAutodelta(data);
        else container.innerHTML = _renderHeritage(data);
        _gauges.apply(data, base);
    }

    function update(data, theme) {
        if (_layout) {
            // The new layouts draw with the base palette's tokens.
            _layout.update(data, _base(theme));
            _spectrum.setTarget(data.audio_spectrum);
            return;
        }
        // Media now-playing — live refresh every tick (no full re-render).
        // This fixes the old bug where track info only updated after switching
        // screens (main.js looked for id="media-info" which never existed).
        _updateEl("media-title", data.bt_media_title
            || (typeof App !== "undefined" && App.t ? App.t("no_media", "No media") : "No media"));
        _updateEl("media-artist", data.bt_media_artist || "---");
        _updateEl("media-playpause", data.bt_media_playing ? "pause" : "play_arrow");
        _updateEl("media-mute-icon", data.audio_muted ? "volume_off" : "volume_up");

        // Volume slider — reflect backend level, but don't fight the user
        // while they're dragging it.
        const volEl = document.getElementById("media-volume");
        if (volEl && document.activeElement !== volEl && data.audio_volume != null) {
            volEl.value = data.audio_volume;
        }

        // Spectrum visualizer: the payload (15 Hz) only sets the TARGET; the
        // requestAnimationFrame loop below eases the bars toward it, so the
        // strip moves smoothly at the display rate instead of jumping.
        _spectrum.setTarget(data.audio_spectrum);

        // Side gauges (fuel / engine temperature), drawn in the theme's style
        // (a skin on the classic layout draws with its base palette).
        _gauges.apply(data, SKINS.includes(theme) ? _base(theme) : theme);
    }

    function unmount() {
        _spectrum.stop();
        if (_layout && _layout.unmount) _layout.unmount();
        _layout = null;
    }

    function _updateEl(id, text) {
        const el = document.getElementById(id);
        if (el && el.textContent !== text) el.textContent = text;
    }

    // Equalizer strip shown under the media card — beside it on a 2:1-or-
    // wider screen (.a1-media / .a1-eq in themes.css: the 1540x720 panel has
    // width to spare, not height). A class rather than an inline max-width:
    // the column/row switch (and the wider 60rem cap) depends on the screen
    // aspect ratio, which only a stylesheet media query can test.
    // `tk` supplies theme classes.
    function _eqStrip(tk) {
        return `<div class="a1-eq rounded-xl border p-3 cursor-pointer ${tk.card}" onclick="App.navigateTo('audio')">
            <div class="flex items-center justify-between mb-1">
                <span class="text-[9px] font-bold uppercase tracking-wider ${tk.label}">Equalizer</span>
                <span class="material-symbols-outlined ${tk.eqIcon}" style="font-size:16px">equalizer</span>
            </div>
            <canvas id="spectrum-canvas" class="w-full" style="height:calc(44px * var(--ui-k, 1))"></canvas>
        </div>`;
    }

    function _renderHeritage(data) {
        return `<div class="screen-container bg-black text-zinc-100">
            ${AppBar.render("heritage", data)}
            <main class="content-area flex items-center justify-center overflow-hidden px-6 py-4" style="gap:16px">
                ${_gauges.html("fuel", "heritage")}
                <div class="a1-media">
                    ${MediaPlayer.renderHeritage(data)}
                    ${_eqStrip({ card: "border-zinc-800 bg-zinc-900/30", label: "text-zinc-500", eqIcon: "text-zinc-600" })}
                </div>
                ${_gauges.html("coolant", "heritage")}
            </main>
            ${NavBar.render("heritage", "a1")}
        </div>`;
    }

    function _renderModern(data) {
        return `<div class="screen-container text-slate-900">
            ${AppBar.render("modern", data)}
            <main class="content-area flex items-center justify-center overflow-hidden px-6 py-4 bg-gradient-to-br from-slate-50 to-blue-50/30" style="gap:16px">
                ${_gauges.html("fuel", "modern")}
                <div class="a1-media">
                    ${MediaPlayer.renderModern(data)}
                    ${_eqStrip({ card: "border-slate-100 bg-white shadow-sm", label: "text-slate-400", eqIcon: "text-blue-400" })}
                </div>
                ${_gauges.html("coolant", "modern")}
            </main>
            ${NavBar.render("modern", "a1")}
        </div>`;
    }

    function _renderAutodelta(data) {
        return `<div class="screen-container bg-black text-white">
            ${AppBar.render("autodelta", data)}
            <main class="content-area flex items-center justify-center overflow-hidden px-6 py-4" style="gap:16px">
                ${_gauges.html("fuel", "autodelta")}
                <div class="a1-media">
                    ${MediaPlayer.renderAutodelta(data)}
                    ${_eqStrip({ card: "border-[#222222]", label: "text-gray-500", eqIcon: "text-[#FF5F00]" })}
                </div>
                ${_gauges.html("coolant", "autodelta")}
            </main>
            ${NavBar.render("autodelta", "a1")}
        </div>`;
    }

    // ── Side gauges: fuel (left) and engine temperature (right) ───────────
    // One data model (view() → model(): value, min/max, zones, level), three
    // looks by theme, drawn as inline SVG here (the Tailwind CSS is
    // precompiled, so the look is inline styles + the a1-gauge*/a1g-*
    // classes in themes.css):
    //  - heritage  → "arc":  252° dial like the 156 cluster, zone segments
    //    on the rim (the active one lit, the rest dimmed), white needle with
    //    a red hub, E·½·F / 40·85·130;
    //  - modern    → "ring": 270° ring, fill in the zone colour with a soft
    //    glow, threshold ticks, inner disc with the icon and the value;
    //  - autodelta → "tube": rounded glass tube, zone-colour gradient fill
    //    (a small wave on fuel), scale on the left, zone strip on the right.
    // The style follows the active theme, also when it changes at runtime
    // (App re-renders A1; apply(data, theme) rebuilds a gauge whose style
    // does not match).
    const GAUGE_TK = {
        heritage:  { style: "arc", track: "#27272a", tick: "#71717a", mark: "#a1a1aa",
                     label: "#71717a", value: "#e4e4e7", sub: "#a1a1aa",
                     needle: "#f4f4f5", hub: "#dc2626" },
        // Light theme: label / note / range text dark enough (>= 4.5:1).
        modern:    { style: "ring", track: "rgba(15,23,42,0.08)", tick: "#94a3b8", mark: "#64748b",
                     label: "#64748b", value: "#0f172a", sub: "#475569",
                     disc: "#ffffff" },
        autodelta: { style: "tube", track: "#0c0c0e", border: "#3f3f46", tick: "#52525b",
                     mark: "#9ca3af", label: "#6b7280", value: "#ffffff", sub: "#9ca3af" },
    };
    const styleFor = (theme) => (GAUGE_TK[theme] || GAUGE_TK.heritage).style;
    const tkFor = (theme) => GAUGE_TK[theme] || GAUGE_TK.heritage;

    const _gauges = (() => {
        const NO_DATA = "#52525b";            // grey: no source
        const COOLANT_MIN = 40, COOLANT_MAX = 130;   // gauge scale, °C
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
        const DIM = 0.28;                      // inactive zone segments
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

        const t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);

        // "zasięg ~320 km" under the fuel gauge: web_viewer.a1_fuel_range
        // computes it (litres left / best consumption figure, 10-km steps);
        // "· szac." when the litres are a refuel-log estimate or the
        // consumption only the configured default.
        function rangeText(g) {
            const km = g ? g.range_km : null;
            if (!Number.isFinite(km) || km < 0 || km > 20000) return "";
            let s = t("a1_range", "zasięg") + " ~" + Math.round(km) + " km";
            if (g.range_approx === true) s += " · " + t("a1_estimate", "szac.");
            return s;
        }

        // Pure: payload → what one gauge shows. Exported for the node test.
        // ``level`` picks the colour token in themes.css (--gauge-<level>):
        // fuel bad|warn|ok, coolant cold|warming|ok|warn|bad; "none" = grey.
        // ``fill`` is the position on the scale in % (0 = E / 40 °C).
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
                    return { fill: 0, level: "none", value: "?", note, state: "stale", range: "", low, amber };
                }
                if (src === "none" || pct == null) {
                    return { fill: 0, level: "none", value: "—", note: t("a1_no_data", "brak danych"),
                             state: "none", range: "", low, amber };
                }
                const level = pct < low ? "bad" : pct < amber ? "warn" : "ok";
                let note = "";
                if (src === "estimate") {
                    note = t("a1_estimate", "szac.");
                    if (Number.isFinite(g.litres)) note += " " + Math.round(g.litres) + " l";
                } else if (src === "demo") note = t("a1_demo", "demo");
                if (pct < low && !note) note = t("a1_reserve", "rezerwa");
                else if (pct < low) note = t("a1_reserve", "rezerwa") + " · " + note;
                return { fill: pct, level, value: Math.round(pct) + "%", note,
                         state: pct < low ? "low" : "ok", estimate: src === "estimate", low, amber,
                         range: rangeText(g) };
            }
            const c = g && Number.isFinite(g.c) ? g.c : null;
            const z = zonesOf(g);
            if (src === "none" || c == null) {
                return { fill: 0, level: "none", value: "—", note: t("a1_no_data", "brak danych"),
                         state: "none", zones: z, range: "" };
            }
            let level, state;
            if (c > z.hot) { level = "bad"; state = "hot"; }
            else if (c > z.warn) { level = "warn"; state = "warm"; }
            else if (c >= z.warming) { level = "ok"; state = "ok"; }
            else if (c >= z.cold) { level = "warming"; state = "warming"; }
            else { level = "cold"; state = "cold"; }
            // "gauge": read from the centre-console gauge's sender wire
            // (Pro Micro, src/vehicle/coolant_gauge.py) until OBD works;
            // "approx" while only one calibration point exists.
            let note = "";
            if (src === "demo") note = t("a1_demo", "demo");
            else if (src === "gauge") {
                note = t("a1_gauge", "wskaźnik");
                if (g.approx === true) note += " · " + t("a1_approx", "przybl.");
            }
            // Critical is never colour-only: a word (and the pulsing icon).
            // The word alone: "przegrzanie! · wskaźnik · przybl." wrapped to
            // a third line at 1024x600 and the gauge jumped exactly when it
            // turned red; the colour and the icon already say the rest.
            if (level === "bad") note = t("a1_hot", "przegrzanie!");
            return { fill: coolantPos(c), level, value: Math.round(c) + "°", note, state, zones: z,
                     range: "" };
        }

        // Pure: view → the scale every renderer draws. ``zones`` are
        // [from, to, level] in scale units, clipped to [min, max];
        // ``marks`` the three labelled ticks; ``frac`` the value 0..1.
        function model(kind, v) {
            const clip = (a) => Math.max(lo, Math.min(hi, a));
            let lo, hi, zones, marks;
            if (kind === "fuel") {
                lo = 0; hi = 100;
                const low = Number.isFinite(v.low) ? v.low : FUEL_LOW_DEFAULT;
                const amber = Number.isFinite(v.amber) ? v.amber : low + FUEL_AMBER_MARGIN;
                zones = [[0, low, "bad"], [low, amber, "warn"], [amber, 100, "ok"]];
                marks = [[0, "E"], [50, "½"], [100, "F"]];
            } else {
                lo = COOLANT_MIN; hi = COOLANT_MAX;
                const z = v.zones || COOLANT_ZONES;
                zones = [[lo, z.cold, "cold"], [z.cold, z.warming, "warming"], [z.warming, z.warn, "ok"],
                         [z.warn, z.hot, "warn"], [z.hot, hi, "bad"]];
                marks = [[40, "40"], [85, "85"], [130, "130"]];
            }
            zones = zones.map(([a, b, k]) => [clip(a), clip(b), k]).filter(([a, b]) => b > a);
            const frac = Math.max(0, Math.min(1, (Number(v.fill) || 0) / 100));
            return { min: lo, max: hi, zones, marks, frac, level: v.level };
        }

        // ── SVG drawing helpers ──────────────────────────────────────────
        const f1 = (n) => (Math.round(n * 10) / 10).toString();
        const P = (cx, cy, r, a) => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
        function arcPath(cx, cy, r, a0, a1) {
            const [x0, y0] = P(cx, cy, r, a0), [x1, y1] = P(cx, cy, r, a1);
            return `M${f1(x0)} ${f1(y0)} A${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${f1(x1)} ${f1(y1)}`;
        }
        const color = (level) => (level === "none" ? NO_DATA : "var(--gauge-" + level + ")");
        const frac = (m, x) => (x - m.min) / (m.max - m.min);

        // Arc (heritage): viewBox 144x138, dial centre (90, 86), r 64.
        const ARC = { cx: 90, cy: 86, r: 64, a0: Math.PI * 0.8, a1: Math.PI * 2.2 };
        const arcAngle = (f) => ARC.a0 + f * (ARC.a1 - ARC.a0);
        function arcSvg(kind, m, tk) {
            const { cx, cy, r } = ARC;
            let s = `<svg class="a1g-svg" viewBox="18 12 144 138" aria-hidden="true">`;
            s += `<path d="${arcPath(cx, cy, r, ARC.a0, ARC.a1)}" stroke="${tk.track}" stroke-width="12" fill="none" stroke-linecap="round"/>`;
            // Estimate marking: a thin hairline just outside the rim, shown
            // (dashed) only with data-estimate="1"; the zone segments stay
            // solid so the lit zone reads at full strength.
            s += `<path class="a1g-est a1g-esthair" d="${arcPath(cx, cy, r + 8, ARC.a0, ARC.a1)}" stroke="${tk.mark}" stroke-width="1.5" fill="none"/>`;
            for (const [a, b, k] of m.zones) {
                const ta = arcAngle(frac(m, a)), tb = arcAngle(frac(m, b));
                const gap = tb - ta > 0.05 ? 0.015 : 0;
                s += `<path id="a1-${kind}-zone-${k}" class="a1g-zone" d="${arcPath(cx, cy, r, ta + gap, tb - gap)}" fill="none" stroke-width="12" style="stroke:${color(k)};stroke-opacity:${DIM}"/>`;
            }
            for (let i = 0; i <= 8; i++) {
                const a = arcAngle(i / 8);
                const [x0, y0] = P(cx, cy, r - 11, a), [x1, y1] = P(cx, cy, r - (i % 4 ? 15 : 19), a);
                s += `<line x1="${f1(x0)}" y1="${f1(y0)}" x2="${f1(x1)}" y2="${f1(y1)}" stroke="${tk.tick}" stroke-width="${i % 4 ? 1 : 2}"/>`;
            }
            m.marks.forEach(([x, label], j) => {
                const a = arcAngle(frac(m, x));
                const [lx, ly] = j === 1 ? P(cx, cy, r - 32, a) : P(cx, cy, r, a);
                s += `<text x="${f1(lx)}" y="${f1(j === 1 ? ly + 5 : ly + 21)}" font-size="13" fill="${tk.mark}" text-anchor="middle" font-family="inherit">${label}</text>`;
            });
            // Needle drawn along +x, turned by CSS rotate() round the hub
            // (transition = smooth sweep; off under reduced motion).
            s += `<g transform="translate(${cx} ${cy})"><g id="a1-${kind}-needle" class="a1g-needle" style="transform:rotate(${f1(arcAngle(0) * 180 / Math.PI)}deg);opacity:0">`
                + `<line x1="-10" y1="0" x2="${r + 4}" y2="0" stroke="${tk.needle}" stroke-width="3" stroke-linecap="round"/></g>`
                + `<circle r="6" fill="${tk.hub}" stroke="${tk.needle}" stroke-width="1.5"/></g>`;
            return s + `</svg>`;
        }

        // Ring (modern): viewBox 150x136, centre (75, 75), r 56, 270°.
        const RING = { c: 75, r: 56, a0: -Math.PI * 1.25, span: Math.PI * 1.5, h: 136 };
        function ringSvg(kind, m, tk) {
            const { c, r, a0, span } = RING;
            let s = `<svg class="a1g-svg" viewBox="0 0 150 ${RING.h}" aria-hidden="true">`;
            s += `<path class="a1g-est" d="${arcPath(c, c, r, a0, a0 + span)}" stroke="${tk.track}" stroke-width="10" fill="none" stroke-linecap="round"/>`;
            s += `<path id="a1-${kind}-fill" class="a1g-fill" d="${arcPath(c, c, r, a0, a0 + span)}" pathLength="100" fill="none" stroke-width="10" stroke-linecap="round" style="stroke:${NO_DATA};stroke-dasharray:0 100;opacity:0"/>`;
            for (const [a] of m.zones.slice(1)) {
                const ang = a0 + frac(m, a) * span;
                const [x0, y0] = P(c, c, r + 9, ang), [x1, y1] = P(c, c, r + 14, ang);
                s += `<line x1="${f1(x0)}" y1="${f1(y0)}" x2="${f1(x1)}" y2="${f1(y1)}" stroke="${tk.tick}" stroke-width="2" stroke-linecap="round"/>`;
            }
            s += `<circle id="a1-${kind}-disc" cx="${c}" cy="${c}" r="38" fill="${tk.disc}" style="stroke:${NO_DATA};stroke-opacity:.35"/>`;
            return s + `</svg>`;
        }

        // Tube (autodelta): drawn for the host's pixel size (viewBox = px),
        // so the tube keeps its width and takes the column's height. The
        // scale labels, ticks and zone strip are px too, so they are sized
        // by the interface scale k (--ui-k) like the rest of the UI; the
        // tube moves right if the bigger labels need the room.
        function uiK() {
            try {
                const k = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--ui-k"));
                return k > 0 && isFinite(k) ? k : 1;
            } catch (e) {
                return 1;
            }
        }
        function tubeGeom(w, h, k) {
            k = k > 0 ? k : 1;
            const fs = Math.round(11 * k * 10) / 10;
            const tw = Math.round(Math.max(18, Math.min(40, w * 0.3)));
            const need = Math.ceil(14 * k + fs * 1.8);    // "130" right of 0
            const x = Math.max(need, Math.round((w - tw) / 2 + 2));
            return { w, h, k, fs, tw, x, y: 6, th: Math.max(20, h - 12) };
        }
        function tubeSvg(kind, m, tk, w, h, scale) {
            const g = tubeGeom(w, h, scale);
            const { tw, x, y, th, fs } = g;
            const uk = g.k;    // (k is the zone level in the loops below)
            const px = (n) => f1(n * uk);
            const rx = tw / 2;
            const id = `a1-${kind}-tube`;
            const yOf = (val) => y + th - frac(m, val) * th;
            let s = `<svg class="a1g-svg a1g-tube" viewBox="0 0 ${w} ${h}" aria-hidden="true"><defs>`
                + `<linearGradient id="${id}-gloss" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".35" stop-color="#fff" stop-opacity=".28"/><stop offset=".6" stop-color="#fff" stop-opacity="0"/></linearGradient>`
                + `<linearGradient id="${id}-grad" x1="0" y1="1" x2="0" y2="0"><stop id="${id}-s0" offset="0" style="stop-color:${NO_DATA};stop-opacity:.55"/><stop id="${id}-s1" offset="1" style="stop-color:${NO_DATA}"/></linearGradient>`
                + `<clipPath id="${id}-clip"><rect x="${x}" y="${y}" width="${tw}" height="${th}" rx="${rx}"/></clipPath></defs>`;
            s += `<rect class="a1g-est" x="${x - 3}" y="${y - 3}" width="${tw + 6}" height="${th + 6}" rx="${rx + 3}" fill="${tk.track}" stroke="${tk.border}"/>`;
            for (const [a, b, k] of m.zones) {
                const y0 = yOf(b), y1 = yOf(a);
                s += `<rect id="a1-${kind}-zone-${k}" class="a1g-zone" x="${f1(x + tw + 7 * uk)}" y="${f1(y0)}" width="${px(3)}" height="${f1(Math.max(0, y1 - y0))}" rx="1" style="fill:${color(k)};opacity:.45"/>`;
            }
            s += `<g clip-path="url(#${id}-clip)">`
                + `<rect id="a1-${kind}-fill" class="a1g-tubefill" x="${x}" y="${y}" width="${tw}" height="${th}" fill="url(#${id}-grad)" style="transform:scaleY(0)"/>`
                + (kind === "fuel"
                    ? `<g id="a1-${kind}-wave" class="a1g-wave" style="transform:translateY(${y + th}px);opacity:0"><path d="M${x} 1 q${f1(tw / 4)} -4 ${f1(tw / 2)} 0 t${f1(tw / 2)} 0 v2 h${-tw} Z" style="fill:${NO_DATA}"/></g>`
                    : "")
                + `<rect x="${x}" y="${y}" width="${tw}" height="${th}" fill="url(#${id}-gloss)"/></g>`;
            // The tube's coolant scale reads 50·90·130 (the dial's 40·85·130
            // would crowd the bottom end of a tall, thin scale).
            const marks = kind === "coolant" ? [[50, "50"], [90, "90"], [130, "130"]] : m.marks;
            for (const [val, label] of marks) {
                const ty = yOf(val);
                s += `<line x1="${f1(x - 11 * uk)}" y1="${f1(ty)}" x2="${f1(x - 4 * uk)}" y2="${f1(ty)}" stroke="${tk.mark}" stroke-width="${px(1.5)}"/>`
                    + `<text x="${f1(x - 14 * uk)}" y="${f1(ty + 0.36 * fs)}" font-size="${fs}" fill="${tk.mark}" text-anchor="end" font-family="inherit">${label}</text>`;
            }
            for (let i = 1; i < 10; i++) {
                if (i === 5) continue;
                const ty = y + th * i / 10;
                s += `<line x1="${f1(x - 8 * uk)}" y1="${f1(ty)}" x2="${f1(x - 4 * uk)}" y2="${f1(ty)}" stroke="${tk.tick}" stroke-width="${px(1)}"/>`;
            }
            return s + `</svg>`;
        }

        function html(kind, theme) {
            const tk = tkFor(theme);
            const style = tk.style;
            const icon = kind === "fuel" ? "local_gas_station" : "device_thermostat";
            const label = kind === "fuel" ? t("a1_fuel", "Paliwo") : t("a1_coolant", "Silnik");
            const iconEl = `<span id="a1-${kind}-icon" class="material-symbols-outlined a1-gauge-icon" data-base="${tk.label}" style="color:${tk.label}">${icon}</span>`;
            const labelEl = `<div class="a1-gauge-label" style="color:${tk.label}">${label}</div>`;
            const valEl = `<div id="a1-${kind}-val" class="a1-gauge-val" data-base="${tk.value}" style="color:${tk.value}">—</div>`;
            // Fixed-height note and range boxes: a text that changes length
            // never moves the dial (both gauges stay aligned).
            // The range first, right under the label (an empty note would
            // otherwise leave a gap above it).
            const tail = `<div id="a1-${kind}-range" class="a1-gauge-range" style="color:${tk.sub}"></div>`
                + `<div id="a1-${kind}-note" class="a1-gauge-note" data-base="${tk.label}" style="color:${tk.label}"></div>`;
            const dial = `<div id="a1-${kind}-dial" class="a1-gauge-dial" data-key=""></div>`;
            let body;
            if (style === "ring") {
                body = `<div class="a1-gauge-ringwrap">${dial}<div class="a1-gauge-center">${iconEl}${valEl}</div></div>`
                    + labelEl + tail;
            } else if (style === "tube") {
                body = iconEl + dial + valEl + labelEl + tail;
            } else {
                body = dial + valEl + `<div class="a1-gauge-head">${iconEl}${labelEl}</div>` + tail;
            }
            return `<div id="a1-${kind}-gauge" class="a1-gauge a1-gauge--${style}" data-gauge="${kind}" data-style="${style}" data-theme-of="${theme || "heritage"}" data-state="none" data-level="none">${body}</div>`;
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

        // Colour one text element: the level's text token, or its theme colour.
        function _paint(id, c) {
            const e = byId(id);
            if (e) _css(e, "color", c || e.getAttribute("data-base") || "");
        }

        function _dial(kind, style, m, tk) {
            const host = byId("a1-" + kind + "-dial");
            if (!host) return null;
            let w = 0, h = 0, k = 1;
            if (style === "tube") {
                w = Math.round(host.clientWidth || 0) || 80;
                h = Math.round(host.clientHeight || 0) || 300;
                k = uiK();
            }
            // k in the key: a live interface-scale change redraws the tube.
            const key = style + "|" + m.zones.map((z) => z.join(":")).join(",") + "|" + w + "x" + h + "|" + k;
            if (host.getAttribute("data-key") !== key) {
                host.innerHTML = style === "ring" ? ringSvg(kind, m, tk)
                    : style === "tube" ? tubeSvg(kind, m, tk, w, h, k) : arcSvg(kind, m, tk);
                host.setAttribute("data-key", key);
            }
            return { w, h, k };
        }

        function _set(kind, v, theme) {
            let root = byId("a1-" + kind + "-gauge");
            if (!root) return;
            // Runtime theme switch without a re-render: rebuild this gauge.
            if (theme && root.getAttribute("data-theme-of") !== theme && GAUGE_TK[theme]
                    && "outerHTML" in root && root.parentNode) {
                root.outerHTML = html(kind, theme);
                root = byId("a1-" + kind + "-gauge");
                if (!root) return;
            }
            const tk = tkFor(root.getAttribute("data-theme-of"));
            const style = tk.style;
            const m = model(kind, v);
            const size = _dial(kind, style, m, tk);
            const col = color(v.level);
            const none = v.level === "none";
            // Zone segments: the active one lit, the rest dimmed.
            for (const [, , k] of m.zones) {
                const z = byId("a1-" + kind + "-zone-" + k);
                if (style === "arc") _css(z, "strokeOpacity", k === v.level ? "1" : String(DIM));
                else if (style === "tube") _css(z, "opacity", k === v.level ? "1" : "0.45");
            }
            if (style === "arc") {
                const needle = byId("a1-" + kind + "-needle");
                _css(needle, "transform", "rotate(" + f1(arcAngle(m.frac) * 180 / Math.PI) + "deg)");
                // No source: no needle at all — parked at E it would read "empty".
                _css(needle, "opacity", none ? "0" : v.estimate ? "0.85" : "1");
            } else if (style === "ring") {
                const fill = byId("a1-" + kind + "-fill");
                _css(fill, "strokeDasharray", f1(Math.max(0.5, m.frac * 100)) + " 100");
                _css(fill, "stroke", col);
                _css(fill, "opacity", none ? "0" : v.estimate ? "0.85" : "1");
                _css(fill, "filter", none ? "none" : "drop-shadow(0 0 4px " + col + ")");
                _css(byId("a1-" + kind + "-disc"), "stroke", col);
            } else if (style === "tube") {
                const g = tubeGeom(size.w, size.h, size.k);
                _css(byId("a1-" + kind + "-fill"), "transform", "scaleY(" + m.frac.toFixed(3) + ")");
                _css(byId("a1-" + kind + "-fill"), "opacity", v.estimate ? "0.85" : "1");
                _css(byId("a1-" + kind + "-tube-s0"), "stopColor", col);
                _css(byId("a1-" + kind + "-tube-s1"), "stopColor", col);
                const wave = byId("a1-" + kind + "-wave");
                if (wave) {
                    _css(wave, "transform", "translateY(" + f1(g.y + g.th * (1 - m.frac) - 1) + "px)");
                    _css(wave, "opacity", none || m.frac < 0.02 || m.frac > 0.98 ? "0" : "1");
                    _css(wave.firstElementChild || wave.firstChild, "fill", col);
                }
            }
            _attr(root, "data-state", v.state);
            _attr(root, "data-level", v.level);
            // The estimate (a guess, not a reading): dashed outline/rim.
            _attr(root, "data-estimate", v.estimate ? "1" : "0");
            // Icon always in the level colour; value and note only when it
            // matters (amber / red), so a normal reading stays calm.
            const txt = none ? "" : "var(--gauge-" + v.level + "-text)";
            const alert = v.level === "warn" || v.level === "bad";
            _paint("a1-" + kind + "-icon", txt);
            _paint("a1-" + kind + "-val", alert ? txt : "");
            _paint("a1-" + kind + "-note", alert ? txt : "");
            _updateEl("a1-" + kind + "-val", v.value);
            _updateEl("a1-" + kind + "-note", v.note);
            _updateEl("a1-" + kind + "-range", v.range || "");
        }

        function apply(data, theme) {
            const g = data && typeof data.a1_gauges === "object" && data.a1_gauges ? data.a1_gauges : {};
            _set("fuel", view("fuel", g.fuel), theme);
            _set("coolant", view("coolant", g.coolant), theme);
        }

        return { html, apply, view, model, styleFor, arcAngle, tubeGeom,
                 COOLANT_ZONES, FUEL_LOW_DEFAULT, FUEL_AMBER_MARGIN };
    })();

    // ── Spectrum strip renderer ────────────────────────────────────────────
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

    return { render, update, unmount, _spectrum, _gauges, layoutFor, skins: SKINS };
})());
