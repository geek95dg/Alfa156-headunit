/**
 * A1 "Plansza kafelków" layout — skin studio
 * (docs/design/a1/PROPOZYCJE.md, koncepcja 3). screens/main.js hands A1 to
 * this module for that skin; heritage / modern / autodelta keep the
 * classic A1 in main.js, cannocchiale / corsa use A1Cannocchiale.
 *
 * A fixed grid of tiles, one fact per tile, every tile a shortcut to the
 * screen that owns the fact. The range tile is the only filled one: it is
 * the number you look for most.
 *
 *   ┌──────────────┬──────────────────────┐
 *   │  Zasięg      │  Muzyka (media)      │
 *   │  412 km      ├──────────┬───────────┤
 *   │  ▮▮▮▮▮▮▯▯▯▯  │  Silnik  │ Na zewn.  │
 *   ├───────┬──────┼──────────┼───────────┤
 *   │Spalan.│Akum. │  Trasa   │  Pogoda   │
 *   └───────┴──────┴──────────┴───────────┘
 * (5 columns on a 2:1-or-wider panel: the media tile takes 3, the forecast
 * tile 2, and a phone tile joins in.)
 *
 * Data, all of it already in the payload — nothing new from the backend:
 *   - data.a1_gauges.fuel / .coolant (web_viewer._a1_gauges): range, %,
 *     litres, reserve; coolant °C and its zones;
 *   - data.fuel_log (avg_l100_effective, count): consumption;
 *   - data.live.battery_v {v, src}: battery voltage;
 *   - data.ext_temp + data.weather_alerts (kind "icing"): outside;
 *   - data.trip_distance / data.trip_time: the current trip;
 *   - data.weather_forecast (OWM, weather.js shape): tomorrow;
 *   - data.phone_status: the paired phone (wide panel only);
 *   - data.bt_media_*: now playing (ids shared with the other A1 layouts,
 *     so MediaPlayer.cmd / setVolume work unchanged).
 * A tile with no real source shows "—" and a "brak danych" note; it never
 * shows a made-up default. Fuel / coolant levels come from
 * A1Cannocchiale._gauges.view() (loaded before this file), so both new
 * layouts agree on zones, reserve and estimates.
 *
 * Security: every string that comes from the payload (track title, artist,
 * alert title) is written with textContent or escaped with _esc(); inline
 * handlers are only the fixed App.navigateTo('<id>') / MediaPlayer.cmd()
 * calls (checked by tests/js/phone_escape_smoke.js).
 */

// eslint-disable-next-line no-unused-vars
const A1Tiles = (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    const BATT_LOW_V = 11.8;      // same threshold as the A1 battery chip
    const BATT_CHARGE_V = 13.2;   // above this the alternator is charging
    const SEGMENTS = 10;          // range bar segments
    const DAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
    const OWM_GLYPHS = { "01": "sunny", "02": "partly_cloudy_day", "03": "cloud", "04": "cloud",
                         "09": "rainy", "10": "rainy", "11": "thunderstorm", "13": "ac_unit",
                         "50": "foggy" };
    // Last progress anchor of the media tile (MediaPlayer.progress()).
    let _prog = null;

    // ── helpers ───────────────────────────────────────────────────────────
    function _esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    const _isNum = (v) => typeof v === "number" && Number.isFinite(v);
    // Decimal number in the UI language: "6,2" in Polish, "6.2" in English.
    function _num(v, digits) {
        const s = Number(v).toFixed(digits);
        const lang = typeof App !== "undefined" && App.getLang ? App.getLang() : "pl";
        return lang === "en" ? s : s.replace(".", ",");
    }
    const _byId = (id) => document.getElementById(id);
    function _text(id, text) {
        const el = _byId(id);
        if (el && el.textContent !== text) el.textContent = text;
    }
    function _attr(el, k, v) {
        if (el && el.getAttribute(k) !== v) el.setAttribute(k, v);
    }
    const NO_DATA = () => _t("a1_no_data", "brak danych");

    // ── pure views: payload → what one tile shows ─────────────────────────
    // Each returns { value, unit, note, level } (level "" | ok | warn | bad |
    // ice | none); exported for tests/js/a1_tiles_smoke.js.

    // Fuel and coolant reuse the dial model of A1Cannocchiale (one source
    // of truth for the zones, the reserve, "stale" and "~" estimates); the
    // tiles only add the segment count / scale marker.
    const _gv = (kind, data) => {
        const g = data && data.a1_gauges && typeof data.a1_gauges === "object" ? data.a1_gauges : {};
        return A1Cannocchiale._gauges.view(kind, g[kind]);
    };

    function fuelView(data) {
        const v = _gv("fuel", data);
        const none = v.level === "none";
        return {
            value: v.value, unit: (v.unit || "").trim(), note: v.note, level: v.state === "stale" ? "warn" : v.level,
            // Lit segments, rounded up so 3 % still lights one.
            segs: none ? 0 : Math.min(SEGMENTS, Math.ceil(v.fill / (100 / SEGMENTS))),
        };
    }

    // Coolant: the °C and where it sits on the 50…130 °C dial scale (marker %).
    function coolantView(data) {
        const v = _gv("coolant", data);
        return { value: v.value, unit: v.unit, note: v.note, level: v.level,
                 pos: v.level === "none" ? null : v.fill };
    }

    // Outside temperature; an active icing warning (or ≤ 3 °C) turns the tile
    // "ice" — the alert's own title is the note.
    function outsideView(data) {
        const t = data ? data.ext_temp : null;
        const alerts = data && Array.isArray(data.weather_alerts) ? data.weather_alerts : [];
        const icing = alerts.find((a) => a && a.kind === "icing");
        if (!_isNum(t)) {
            return { value: "—", unit: "", note: icing ? String(icing.title || "") : NO_DATA(),
                     level: icing ? "ice" : "none" };
        }
        const cold = t <= 3;
        const note = icing && icing.title ? String(icing.title)
            : cold ? _t("a1t_icing_risk", "możliwa gołoledź")
            : data.ext_temp_src === "weather" ? _t("a1t_from_weather", "z pogody") : "";
        return { value: String(Math.round(t)), unit: "°C", note, level: icing || cold ? "ice" : "" };
    }

    function consumptionView(data) {
        const fl = data && data.fuel_log && typeof data.fuel_log === "object" ? data.fuel_log : null;
        if (!fl || !_isNum(fl.avg_l100_effective)) {
            return { value: "—", unit: "", note: NO_DATA(), level: "none" };
        }
        const n = Number.isInteger(fl.count) ? fl.count : 0;
        return { value: _num(fl.avg_l100_effective, 1), unit: "l/100",
                 note: n > 0 ? _t("a1t_from_refuels", "z {n} tankowań").replace("{n}", String(n)) : "",
                 level: "" };
    }

    function batteryView(data) {
        const b = data && data.live && typeof data.live === "object" ? data.live.battery_v : null;
        if (!b || typeof b !== "object" || !_isNum(b.v)) {
            return { value: "—", unit: "", note: NO_DATA(), level: "none" };
        }
        const level = b.v < BATT_LOW_V ? "warn" : "";
        const note = b.v < BATT_LOW_V ? _t("a1t_batt_low", "niskie napięcie")
            : b.v >= BATT_CHARGE_V ? _t("a1t_batt_charging", "ładowanie w normie")
            : _t("a1t_batt_rest", "bez ładowania");
        return { value: _num(b.v, 1), unit: "V", note, level };
    }

    // Current trip (the backend keeps no per-day total): km + duration.
    function tripView(data) {
        const d = data ? data.trip_distance : null;
        if (!_isNum(d)) return { value: "—", unit: "", note: NO_DATA(), level: "none" };
        const time = typeof data.trip_time === "string" && /^[0-9:hm ]{1,12}$/.test(data.trip_time)
            ? data.trip_time : "";
        return { value: _num(d, d < 100 ? 1 : 0), unit: "km", note: time, level: "" };
    }

    // Tomorrow's forecast (the first entry that is not "Today"); demo data
    // (before the first real fetch) is no forecast.
    function forecastView(data) {
        const none = { value: "—", unit: "", note: NO_DATA(), level: "none", glyph: "partly_cloudy_day" };
        if (!data || (data.weather_status && data.weather_status.source === "demo")) return none;
        const list = Array.isArray(data.weather_forecast) ? data.weather_forecast : [];
        const ok = list.filter((f) => f && typeof f === "object" && (_isNum(f.high) || _isNum(f.low)));
        const f = ok.find((x) => x.day !== "Today") || ok[0];
        if (!f) return none;
        const day = typeof f.day === "string" ? f.day : "";
        const key = day.slice(0, 3).toLowerCase();
        const label = day === "Today" ? _t("weather_today", "DZIŚ")
            : DAY_KEYS.indexOf(key) !== -1 ? _t(key, key.toUpperCase()) : "";
        const code = typeof f.icon === "string" && /^[0-9]{2}[dn]$/.test(f.icon) ? f.icon.slice(0, 2) : "";
        const hi = _isNum(f.high) ? Math.round(f.high) : null;
        const lo = _isNum(f.low) ? Math.round(f.low) : null;
        return { value: String(hi !== null ? hi : lo), unit: "°C",
                 note: label + (lo !== null && hi !== null ? " · min " + lo + "°" : ""),
                 level: "", glyph: OWM_GLYPHS[code] || "partly_cloudy_day" };
    }

    function phoneView(data) {
        const p = data ? data.phone_status : null;
        if (!p || p.available !== true || !_isNum(p.battery_pct)) {
            return { value: "—", unit: "", note: NO_DATA(), level: "none" };
        }
        const sig = _isNum(p.signal_pct) ? Math.round(p.signal_pct / 25) : null;
        return { value: String(Math.round(p.battery_pct)), unit: "%",
                 note: _t("a1t_phone_batt", "bateria") + (sig !== null ? " · " + _t("a1t_signal", "sygnał") + " " + sig + "/4" : ""),
                 level: p.battery_pct <= 15 ? "warn" : "" };
    }

    // ── markup ────────────────────────────────────────────────────────────
    // Plain tile: header (icon + label), big value, note. The ids let
    // update() refresh it in place.
    const TILES = [
        { id: "coolant", icon: "thermostat", label: () => _t("a1_coolant", "Silnik"), go: "a5", view: coolantView, scale: true },
        { id: "outside", icon: "ac_unit", label: () => _t("a1t_outside", "Na zewnątrz"), go: "a4", view: outsideView },
        { id: "l100", icon: "speed", label: () => _t("a1t_consumption", "Spalanie"), go: "a3", view: consumptionView },
        { id: "batt", icon: "battery_charging_full", label: () => _t("a1t_battery", "Akumulator"), go: "a5", view: batteryView },
        { id: "trip", icon: "route", label: () => _t("a1t_trip", "Trasa"), go: "a3", view: tripView },
        { id: "fc", icon: "partly_cloudy_day", label: () => _t("a1t_tomorrow", "Prognoza"), go: "a4", view: forecastView, wideSpan: true },
        { id: "phone", icon: "smartphone", label: () => _t("a1t_phone", "Telefon"), go: "a8", view: phoneView, wideOnly: true },
    ];

    function _tileHtml(spec) {
        const scale = spec.scale ? `<div class="a1t-scale" aria-hidden="true">${
            [[12.5, "cold"], [25, "warming"], [25, "ok"], [6.25, "warn"], [31.25, "bad"]].map(([w, z]) =>
                `<span data-zone="${z}" style="width:${w}%"></span>`).join("")
        }<b id="a1t-${spec.id}-mark"></b></div>` : "";
        return `<section id="a1t-${spec.id}" class="a1t-tile${spec.wideOnly ? " a1t-wide-only" : ""}${spec.wideSpan ? " a1t-wide-span" : ""}" role="button" data-level="none" onclick="App.navigateTo('${spec.go}')">
            <div class="a1t-h"><span id="a1t-${spec.id}-icon" class="material-symbols-outlined">${spec.icon}</span>${_esc(spec.label())}</div>
            <div class="a1t-v"><span id="a1t-${spec.id}-val">—</span><small id="a1t-${spec.id}-unit"></small></div>
            ${scale}<div id="a1t-${spec.id}-note" class="a1t-s"></div>
        </section>`;
    }

    function _fuelHtml() {
        const segs = Array.from({ length: SEGMENTS }, (_, i) =>
            `<i id="a1t-seg-${i}"${i === 0 ? ' class="a1t-res"' : ""}></i>`).join("");
        return `<section id="a1t-fuel" class="a1t-tile a1t-hero" role="button" data-level="none" onclick="App.navigateTo('a3')">
            <div class="a1t-h"><span class="material-symbols-outlined">local_gas_station</span>${_esc(_t("a1t_range", "Zasięg"))}</div>
            <div><div class="a1t-hero-v"><span id="a1t-fuel-val">—</span><small id="a1t-fuel-unit"></small></div>
                <div id="a1t-fuel-note" class="a1t-s"></div></div>
            <div class="a1t-seg" aria-hidden="true">${segs}</div>
            <div class="a1t-row"><span class="a1t-s">${_esc(_t("a1_fuel", "Paliwo"))}</span>
                <span class="a1t-pill"><span class="material-symbols-outlined">add</span>${_esc(_t("a1t_refuel", "Tankowanie"))}</span></div>
        </section>`;
    }

    function _mediaHtml(data) {
        const title = data.bt_media_title || _t("no_media", "No media");
        const artist = data.bt_media_artist || "---";
        const playIcon = data.bt_media_playing ? "pause" : "play_arrow";
        return `<section id="a1-media" class="a1t-tile a1t-media">
            <div class="a1t-art" role="button" aria-label="Źródło muzyki" onclick="MediaSource.pick(event)" data-cover-host><span class="material-symbols-outlined">music_note</span></div>
            <div class="a1t-meta" role="button" onclick="MediaSource.pick(event)">
                <div id="media-title" class="a1t-tt">${_esc(title)}</div>
                <div id="media-artist" class="a1t-ar">${_esc(artist)}</div>
                <div id="media-prog" class="a1t-prog" data-empty="1"><span id="media-pos"></span><div class="a1t-bar"><i id="media-bar" style="width:0%"></i></div><span id="media-dur"></span></div>
            </div>
            <span class="a1t-mb" role="button" aria-label="previous" onclick="MediaPlayer.cmd('previous', event)"><span class="material-symbols-outlined">skip_previous</span></span>
            <span class="a1t-mb a1t-play" role="button" aria-label="play/pause" onclick="MediaPlayer.cmd('playpause', event)"><span id="media-playpause" class="material-symbols-outlined">${playIcon}</span></span>
            <span class="a1t-mb" role="button" aria-label="next" onclick="MediaPlayer.cmd('next', event)"><span class="material-symbols-outlined">skip_next</span></span>
        </section>`;
    }

    function html(data) {
        return `<div class="a1t-grid">${_fuelHtml()}${_mediaHtml(data || {})}${TILES.map(_tileHtml).join("")}</div>`;
    }

    // ── render / update ───────────────────────────────────────────────────
    function render(container, theme, data) {
        _prog = null;
        // The app bar, nav bar and tile tokens follow the base palette.
        const base = typeof App !== "undefined" && App.getBaseTheme ? App.getBaseTheme() : theme;
        const th = base === "heritage" || base === "autodelta" ? base : "modern";
        const outer = th === "modern" ? "text-slate-900" : "bg-black text-zinc-100";
        container.innerHTML = `<div class="screen-container ${outer}">
            ${AppBar.render(th, data)}
            <main class="content-area overflow-hidden a1t" data-a1-layout="tiles">${html(data)}</main>
            ${NavBar.render(th, "a1")}
        </div>`;
        apply(data || {});
    }

    function update(data) {
        apply(data || {});
    }

    function unmount() {
        _prog = null;
    }

    function apply(data) {
        // Range hero.
        const f = fuelView(data);
        _text("a1t-fuel-val", f.value);
        _text("a1t-fuel-unit", f.unit);
        _text("a1t-fuel-note", f.note);
        _attr(_byId("a1t-fuel"), "data-level", f.level);
        for (let i = 0; i < SEGMENTS; i++) {
            const s = _byId("a1t-seg-" + i);
            if (s) _attr(s, "data-on", i < f.segs ? "1" : "0");
        }
        // Plain tiles.
        for (const spec of TILES) {
            const v = spec.view(data);
            _text("a1t-" + spec.id + "-val", v.value);
            _text("a1t-" + spec.id + "-unit", v.unit);
            _text("a1t-" + spec.id + "-note", v.note);
            _attr(_byId("a1t-" + spec.id), "data-level", v.level);
            if (v.glyph) _text("a1t-" + spec.id + "-icon", v.glyph);
            if (spec.scale) {
                const m = _byId("a1t-" + spec.id + "-mark");
                if (m) {
                    const left = v.pos === null ? "" : v.pos.toFixed(1) + "%";
                    if (m.style.left !== left) m.style.left = left;
                    _attr(m, "data-hidden", v.pos === null ? "1" : "0");
                }
            }
        }
        _media(data);
    }

    function _media(data) {
        _text("media-title", data.bt_media_title || _t("no_media", "No media"));
        _text("media-artist", data.bt_media_artist || "---");
        _text("media-playpause", data.bt_media_playing ? "pause" : "play_arrow");
        if (typeof MediaPlayer !== "undefined" && MediaPlayer.progress) {
            const p = MediaPlayer.progress(data, _prog, Date.now());
            _prog = p.last;
            _attr(_byId("media-prog"), "data-empty", p.empty ? "1" : "0");
            _text("media-pos", p.pos);
            _text("media-dur", p.dur);
            const bar = _byId("media-bar");
            const w = (p.frac * 100).toFixed(1) + "%";
            if (bar && bar.style.width !== w) bar.style.width = w;
        }
    }

    return { render, update, unmount, html, apply,
             fuelView, coolantView, outsideView, consumptionView, batteryView, tripView,
             forecastView, phoneView, BATT_LOW_V };
})();

if (typeof module !== "undefined" && module.exports) module.exports = A1Tiles;
