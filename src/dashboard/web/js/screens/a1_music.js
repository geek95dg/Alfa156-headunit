/**
 * A1 "Muzyka" layout (docs/design/a1/PROPOZYCJE.md, koncepcja 2 —
 * media-first): the screen is a stereo first, a car second. A big cover and
 * big controls up top; the car's vitals are one slim strip at the bottom
 * edge, read like a row of warning lamps. screens/main.js hands A1 to this
 * module when the A1 layout is "music" (Settings → Układ A1, or the default
 * of the corsa skin).
 *
 * Taps: the cover, the track title and the progress bar ask "Skąd
 * muzyka?" (components/media_source.js: Android Auto → A2, or the BCM's
 * own MP3 player; straight to A2 without a local player); only the spectrum band and the EQ button open Audio. Strip
 * cells open the screen that owns the fact (range → A3, engine / battery →
 * A5, outside → A4, trip → A3).
 *
 * Data: the same payload as the tile board — the cell values come from
 * A1Tiles' pure views (loaded before this file), so both layouts agree on
 * every number, "—" and level. Track title / artist (AVRCP, untrusted) are
 * escaped in the markup and refreshed with textContent. The spectrum band
 * (#spectrum-canvas) is drawn by main.js.
 *
 * screens/a1_nav.js ("Nawigacja") reuses this layout and passes ``slot``:
 * constant markup placed before the cover.
 */

// eslint-disable-next-line no-unused-vars
const A1Music = (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    let _prog = null;

    function _esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
    const _byId = (id) => document.getElementById(id);
    function _text(id, text) {
        const el = _byId(id);
        if (el && el.textContent !== text) el.textContent = text;
    }
    function _attr(el, k, v) {
        if (el && el.getAttribute(k) !== v) el.setAttribute(k, v);
    }

    // Strip cells: id, glyph, label (under the value), screen, A1Tiles view.
    const CELLS = [
        { id: "fuel", icon: "local_gas_station", go: "a3", view: (d) => A1Tiles.fuelView(d), meter: true },
        { id: "coolant", icon: "thermostat", go: "a5", view: (d) => A1Tiles.coolantView(d), label: () => _t("a1_coolant", "Silnik") },
        { id: "outside", icon: "ac_unit", go: "a4", view: (d) => A1Tiles.outsideView(d) },
        { id: "batt", icon: "battery_charging_full", go: "a5", view: (d) => A1Tiles.batteryView(d) },
        { id: "trip", icon: "route", go: "a3", view: (d) => A1Tiles.tripView(d), label: () => _t("a1t_trip", "Trasa") },
    ];

    function _cell(c) {
        return `<div id="a1u-${c.id}" class="a1u-cell${c.meter ? " a1u-wide" : ""}" role="button" data-level="none" onclick="App.navigateTo('${c.go}')">
            <span class="material-symbols-outlined">${c.icon}</span>
            <div class="a1u-col">
                <div class="a1u-v"><span id="a1u-${c.id}-val">—</span><small id="a1u-${c.id}-unit"></small></div>
                ${c.meter ? `<div class="a1u-meter"><i id="a1u-${c.id}-meter" style="width:0%"></i></div>`
                          : `<div id="a1u-${c.id}-note" class="a1u-l"></div>`}
            </div>
        </div>`;
    }

    function html(data, slot = "") {
        const title = data.bt_media_title || _t("no_media", "No media");
        const artist = data.bt_media_artist || "---";
        const playIcon = data.bt_media_playing ? "pause" : "play_arrow";
        const muteIcon = data.audio_muted ? "volume_off" : "volume_up";
        return `<div class="a1u-stage" id="a1-media">${slot}
            <div class="a1u-cover" role="button" aria-label="Źródło muzyki" onclick="MediaSource.pick(event)" data-cover-host>
                <span class="a1u-src"><span class="material-symbols-outlined">bluetooth_audio</span>${_esc(_t("a1u_phone", "Telefon"))}</span>
                <span class="material-symbols-outlined a1u-note">music_note</span>
            </div>
            <div class="a1u-info">
                <div class="a1u-meta" role="button" onclick="MediaSource.pick(event)">
                    <div id="media-title" class="a1u-title">${_esc(title)}</div>
                    <div id="media-artist" class="a1u-artist">${_esc(artist)}</div>
                </div>
                <canvas id="spectrum-canvas" class="a1u-spec" onclick="App.navigateTo('audio')"></canvas>
                <div id="media-prog" class="a1u-prog" role="button" onclick="MediaSource.pick(event)" data-empty="1"><span id="media-pos"></span><div class="a1u-bar"><i id="media-bar" style="width:0%"></i></div><span id="media-dur"></span></div>
                <div class="a1u-ctl">
                    <span class="a1u-btn" role="button" aria-label="previous" onclick="MediaPlayer.cmd('previous', event)"><span class="material-symbols-outlined">skip_previous</span></span>
                    <span class="a1u-btn a1u-play" role="button" aria-label="play/pause" onclick="MediaPlayer.cmd('playpause', event)"><span id="media-playpause" class="material-symbols-outlined">${playIcon}</span></span>
                    <span class="a1u-btn" role="button" aria-label="next" onclick="MediaPlayer.cmd('next', event)"><span class="material-symbols-outlined">skip_next</span></span>
                    <span class="a1u-grow"></span>
                    <span class="a1u-btn a1u-sm" role="button" aria-label="mute" onclick="MediaPlayer.toggleMute(event)"><span id="media-mute-icon" class="material-symbols-outlined">${muteIcon}</span></span>
                    <span class="a1u-btn a1u-sm" role="button" aria-label="EQ" onclick="App.navigateTo('audio')"><span class="material-symbols-outlined">tune</span></span>
                </div>
            </div>
        </div>
        <div class="a1u-strip">${CELLS.map(_cell).join("")}</div>`;
    }

    function render(container, theme, data, { layout = "music", slot = "" } = {}) {
        _prog = null;
        const base = typeof App !== "undefined" && App.getBaseTheme ? App.getBaseTheme() : theme;
        const th = base === "modern" || base === "autodelta" ? base : "heritage";
        const outer = th === "modern" ? "text-slate-900" : "bg-black text-zinc-100";
        container.innerHTML = `<div class="screen-container ${outer}">
            ${AppBar.render(th, data)}
            <main class="content-area overflow-hidden a1u" data-a1-layout="${layout}">${html(data || {}, slot)}</main>
            ${NavBar.render(th, "a1")}
        </div>`;
        update(data || {});
    }

    function update(data) {
        data = data || {};
        for (const c of CELLS) {
            const v = c.view(data);
            _text("a1u-" + c.id + "-val", v.value);
            _text("a1u-" + c.id + "-unit", v.unit);
            _attr(_byId("a1u-" + c.id), "data-level", v.level || "");
            if (c.meter) {
                const m = _byId("a1u-" + c.id + "-meter");
                const w = Math.max(0, Math.min(100, (v.segs || 0) * 10)) + "%";
                if (m && m.style.width !== w) m.style.width = w;
            } else {
                // A word under the value: the view's note, or the label.
                _text("a1u-" + c.id + "-note", v.level === "none" && c.label ? c.label() : (v.note || (c.label ? c.label() : "")));
            }
        }
        _text("media-title", data.bt_media_title || _t("no_media", "No media"));
        _text("media-artist", data.bt_media_artist || "---");
        _text("media-playpause", data.bt_media_playing ? "pause" : "play_arrow");
        _text("media-mute-icon", data.audio_muted ? "volume_off" : "volume_up");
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

    function unmount() {
        _prog = null;
    }

    return { render, update, unmount, html, CELLS };
})();

if (typeof module !== "undefined" && module.exports) module.exports = A1Music;
