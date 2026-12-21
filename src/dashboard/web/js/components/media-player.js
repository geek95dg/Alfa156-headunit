/**
 * Media Player component — theme-aware BT/AA now-playing card.
 *
 * All three themes render the SAME large, touch-friendly card: cover icon +
 * title/artist, prev / play-pause / next transport, and a master volume
 * slider. Elements carry stable ids (media-title, media-artist,
 * media-playpause, media-volume, media-mute-icon) so main.js update() can
 * refresh them live every tick — no full re-render needed.
 */

const MediaPlayer = (() => {
    // AVRCP transport control → /api/media/<action> → bt.cmd.media.
    async function cmd(action, ev) {
        if (ev) { ev.stopPropagation(); }
        try { await fetch("/api/media/" + action, { method: "POST" }); }
        catch (e) { /* phone may be disconnected — ignore */ }
    }

    // Master volume → /api/audio/volume → VolumeController.set_volume.
    // Dragging a range input fires oninput per pixel; throttle so we don't
    // flood the single-threaded Flask server (~1 POST / 120 ms + final value).
    let _volTimer = null, _volPending = null;
    function _flushVolume() {
        _volTimer = null;
        if (_volPending == null) return;
        const vol = _volPending; _volPending = null;
        fetch("/api/audio/volume", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ volume: vol }),
        }).catch(() => { /* audio not ready — ignore */ });
    }
    function setVolume(v, ev) {
        if (ev) { ev.stopPropagation(); }
        _volPending = Math.max(0, Math.min(100, parseInt(v, 10) || 0));
        showVolume(_volPending);
        if (_volTimer) return;
        _volTimer = setTimeout(_flushVolume, 120);
    }

    async function toggleMute(ev) {
        if (ev) { ev.stopPropagation(); }
        const icon = document.getElementById("media-mute-icon");
        const muted = icon && icon.textContent.trim() === "volume_off";
        try {
            await fetch("/api/audio/volume", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ mute: !muted }),
            });
        } catch (e) { /* ignore */ }
    }

    // Title/artist are AVRCP metadata from the phone (any track name a
    // streaming service or a file carries) — untrusted text going into
    // innerHTML, so it is escaped. main.js update() refreshes them with
    // textContent.
    function _esc(v) {
        return String(v == null ? "" : v).replace(/&/g, "&amp;").replace(/</g, "&lt;")
            .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    // Theme token tables — keep the structure identical, vary the colours.
    const THEMES = {
        heritage: {
            card: "bg-zinc-900/40 border-zinc-800",
            iconWrap: "bg-red-950/30 border border-red-900/20",
            icon: "text-red-500", play: "bg-red-600",
            btn: "text-zinc-300", label: "text-zinc-500",
            title: "text-zinc-100", artist: "text-zinc-400",
        },
        modern: {
            card: "bg-white border-slate-100 shadow-lg",
            iconWrap: "bg-blue-50 border border-slate-100",
            icon: "text-blue-500", play: "bg-blue-600",
            btn: "text-slate-500", label: "text-slate-400",
            title: "text-slate-800", artist: "text-slate-500",
        },
        autodelta: {
            card: "bg-[#111111] border-[#222222]",
            iconWrap: "bg-[#222222] border border-[#222222]",
            icon: "text-[#FF5F00]", play: "bg-[#FF5F00]",
            btn: "text-gray-400", label: "text-gray-500",
            title: "text-white", artist: "text-[#FF5F00]",
        },
    };

    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);

    function _card(data, tk) {
        const title = data.bt_media_title || _t("no_media", "No media");
        const artist = data.bt_media_artist || "---";
        const playIcon = data.bt_media_playing ? "pause" : "play_arrow";
        const volNum = Number(data.audio_volume);
        const vol = (data.audio_volume != null && isFinite(volNum)) ? volNum : 70;
        const muteIcon = data.audio_muted ? "volume_off" : "volume_up";
        return `<div class="rounded-2xl border p-5 flex flex-col gap-5 ${tk.card}">
            <div class="flex items-center gap-4" style="cursor:pointer;" onclick="MediaSource.pick(event)">
                <div class="w-16 h-16 rounded-xl flex items-center justify-center shrink-0 ${tk.iconWrap}" data-cover-host>
                    <span class="material-symbols-outlined ${tk.icon}" style="font-size:34px;font-variation-settings:'FILL' 1;">music_note</span>
                </div>
                <div class="flex-1 overflow-hidden">
                    <p class="text-[10px] font-black uppercase tracking-widest ${tk.label}">${_esc(_t("now_playing", "Now Playing"))}</p>
                    <p id="media-title" class="text-xl font-bold truncate ${tk.title}">${_esc(title)}</p>
                    <p id="media-artist" class="text-sm truncate ${tk.artist}">${_esc(artist)}</p>
                </div>
            </div>
            <div class="flex items-center justify-center gap-8">
                <span class="material-symbols-outlined active:scale-90 transition-transform ${tk.btn}" style="font-size:42px;cursor:pointer;" onclick="MediaPlayer.cmd('previous', event)">skip_previous</span>
                <span class="w-16 h-16 rounded-full flex items-center justify-center active:scale-90 transition-transform ${tk.play}" style="cursor:pointer;" onclick="MediaPlayer.cmd('playpause', event)">
                    <span id="media-playpause" class="material-symbols-outlined text-white" style="font-size:40px;font-variation-settings:'FILL' 1;">${playIcon}</span>
                </span>
                <span class="material-symbols-outlined active:scale-90 transition-transform ${tk.btn}" style="font-size:42px;cursor:pointer;" onclick="MediaPlayer.cmd('next', event)">skip_next</span>
            </div>
            <div class="flex items-center gap-3">
                <span id="media-mute-icon" class="material-symbols-outlined active:scale-90 transition-transform ${tk.btn}" style="font-size:26px;cursor:pointer;" onclick="MediaPlayer.toggleMute(event)">${muteIcon}</span>
                <input id="media-volume" type="range" min="0" max="100" value="${vol}" class="bcm-vol flex-1" oninput="MediaPlayer.setVolume(this.value, event)">
            </div>
        </div>`;
    }

    // "1:24" from milliseconds (AVRCP Position / Duration are in ms);
    // "" for nothing usable.
    function fmtTime(ms) {
        const n = Number(ms);
        if (!Number.isFinite(n) || n < 0) return "";
        const s = Math.floor(n / 1000);
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const ss = String(s % 60).padStart(2, "0");
        return h > 0 ? h + ":" + String(m).padStart(2, "0") + ":" + ss : m + ":" + ss;
    }

    // The progress row: "1:24 [=====     ] 3:42". The phone (BlueZ
    // MediaPlayer1) sends Position only when it changes state or seeks, not
    // every second, so while playing the position is carried on from the
    // last value by the local clock. Pure: (data, last, now) → what to show
    // plus the new ``last`` anchor. Exported for the node test.
    function progress(data, last, now) {
        const dur = Number(data && data.bt_media_duration);
        const pos = Number(data && data.bt_media_position);
        if (!Number.isFinite(dur) || dur <= 0 || !Number.isFinite(pos) || pos < 0) {
            return { empty: true, pos: "", dur: "", frac: 0, last: null };
        }
        const playing = !!(data && data.bt_media_playing);
        let anchor = last;
        if (!anchor || anchor.pos !== pos || anchor.dur !== dur) anchor = { pos, dur, t: now };
        const shown = Math.min(dur, playing ? pos + Math.max(0, now - anchor.t) : pos);
        return { empty: false, pos: fmtTime(shown), dur: fmtTime(dur),
                 frac: Math.max(0, Math.min(1, shown / dur)),
                 last: playing ? anchor : { pos, dur, t: now } };
    }

    // The card of the A1 "Cannocchiale" layout (skins cannocchiale / corsa,
    // screens/a1_cannocchiale.js; docs/design/a1, concept 1), the same
    // structure on both; colours come from the --a1-*
    // tokens in themes.css. Stable ids, refreshed by main.js update():
    // media-title, media-artist, media-playpause, media-volume,
    // media-mute-icon, media-vol-num, media-pos, media-dur, media-bar,
    // media-prog; the spectrum canvas (#spectrum-canvas) is drawn by
    // main.js. Every button is >= 48 px.
    function renderA1c(data) {
        const title = data.bt_media_title || _t("no_media", "No media");
        const artist = data.bt_media_artist || "---";
        const playIcon = data.bt_media_playing ? "pause" : "play_arrow";
        const volNum = Number(data.audio_volume);
        const vol = (data.audio_volume != null && isFinite(volNum)) ? Math.round(volNum) : 70;
        const muteIcon = data.audio_muted ? "volume_off" : "volume_up";
        const p = progress(data, null, Date.now());
        return `<section class="a1m" id="a1-media">
            <div class="a1m-src" data-media-src="long">${sourceHtml(data, "long")}</div>
            <div class="a1m-top" role="button" onclick="MediaSource.pick(event)">
                <div class="a1m-art" aria-hidden="true" data-cover-host><span class="material-symbols-outlined" style="font-variation-settings:'FILL' 1;">music_note</span></div>
                <div class="a1m-meta">
                    <div id="media-title" class="a1m-title">${_esc(title)}</div>
                    <div id="media-artist" class="a1m-artist">${_esc(artist)}</div>
                </div>
            </div>
            <div id="media-prog" class="a1m-prog" role="button" onclick="MediaSource.pick(event)" data-empty="${p.empty ? 1 : 0}">
                <span id="media-pos">${p.pos}</span>
                <div class="a1m-bar"><i id="media-bar" style="width:${(p.frac * 100).toFixed(1)}%"></i></div>
                <span id="media-dur">${p.dur}</span>
            </div>
            <canvas id="spectrum-canvas" class="a1m-spec" onclick="App.navigateTo('audio')"></canvas>
            <div class="a1m-ctl">
                <span class="a1m-btn" role="button" aria-label="previous" onclick="MediaPlayer.cmd('previous', event)"><span class="material-symbols-outlined">skip_previous</span></span>
                <span class="a1m-btn a1m-play" role="button" aria-label="play/pause" onclick="MediaPlayer.cmd('playpause', event)"><span id="media-playpause" class="material-symbols-outlined">${playIcon}</span></span>
                <span class="a1m-btn" role="button" aria-label="next" onclick="MediaPlayer.cmd('next', event)"><span class="material-symbols-outlined">skip_next</span></span>
            </div>
            <div class="a1m-vol">
                <span class="a1m-mute" role="button" aria-label="mute" onclick="MediaPlayer.toggleMute(event)"><span id="media-mute-icon" class="material-symbols-outlined">${muteIcon}</span></span>
                <input id="media-volume" type="range" min="0" max="100" value="${vol}" class="bcm-vol flex-1" oninput="MediaPlayer.setVolume(this.value, event)">
                <span id="media-vol-num" class="a1m-volnum">${vol}</span>
            </div>
        </section>`;
    }

    // ── Where the music comes from ─────────────────────────────────────────
    // The caption used to be a fixed "from the phone", also while BCM's own
    // player or the video played. data.media_source: "bt" / "local" / "video".
    const SOURCES = {
        bt: { icon: "bluetooth_audio", long: ["a1_music_phone", "Muzyka z telefonu"], short: ["a1u_phone", "Telefon"] },
        local: { icon: "library_music", long: ["media_source_local", "Muzyka z BCM"], short: ["a1u_local", "BCM"] },
        video: { icon: "smart_display", long: ["a1_video_local", "Wideo z BCM"], short: ["a1u_video", "Wideo"] },
    };

    /** Pure: {id, icon, text} of the current source; size "long" / "short". */
    function sourceView(data, size) {
        const id = data && Object.prototype.hasOwnProperty.call(SOURCES, data.media_source) ? data.media_source : "bt";
        const s = SOURCES[id];
        return { id, icon: s.icon, text: _t(...s[size === "short" ? "short" : "long"]) };
    }

    function sourceHtml(data, size) {
        const v = sourceView(data, size);
        return `<span class="material-symbols-outlined">${v.icon}</span><span>${_esc(v.text)}</span>`;
    }

    /** Refresh every [data-media-src] caption (App, on every payload). */
    function syncSource(data) {
        if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") return;
        document.querySelectorAll("[data-media-src]").forEach((el) => {
            const v = sourceView(data, el.getAttribute("data-media-src"));
            const [icon, text] = el.children;
            if (icon && icon.textContent !== v.icon) icon.textContent = v.icon;
            if (text && text.textContent !== v.text) text.textContent = v.text;
        });
    }

    // The number beside the slider follows the finger at once (the payload
    // only confirms it a moment later).
    function showVolume(v) {
        const el = typeof document !== "undefined" ? document.getElementById("media-vol-num") : null;
        const n = Math.max(0, Math.min(100, parseInt(v, 10) || 0));
        if (el && el.textContent !== String(n)) el.textContent = String(n);
    }

    // ── Album art (Android Auto, GET /api/media/cover) ─────────────────────
    // Every place that shows the note icon as a cover carries the attribute
    // data-cover-host; syncCover() (called by App on every payload, on any
    // screen) puts the picture in it or takes it out. No cover = the icon
    // stays: never a made-up picture.

    /** Pure: the cover URL for this payload, "" = none. The payload's
     *  media_cover is a counter that changes with every new cover, so the
     *  URL changes too and the browser never shows a cached old one. */
    function coverUrl(data) {
        const v = data ? data.media_cover : null;
        return (typeof v === "number" && Number.isInteger(v) && v > 0)
            ? "/api/media/cover?v=" + v : "";
    }

    function _setCover(host, url) {
        if (host.getAttribute("data-cover-url") === url) return;
        host.setAttribute("data-cover-url", url);
        let img = host.querySelector("img.bcm-cover");
        if (!url) {
            if (img) img.remove();
            host.removeAttribute("data-has-cover");
            return;
        }
        if (!img) {
            img = document.createElement("img");
            img.className = "bcm-cover";
            img.alt = "";
            img.draggable = false;
            host.insertBefore(img, host.firstChild);
        }
        // The icon stays until the picture really loaded; a 404 (cover
        // gone in between) brings it back.
        img.onload = () => { if (img.getAttribute("src") === url) host.setAttribute("data-has-cover", "1"); };
        img.onerror = () => { host.removeAttribute("data-has-cover"); };
        img.setAttribute("src", url);
    }

    /** Show the AA cover in every [data-cover-host] under `root`. */
    function syncCover(data, root) {
        const r = root || (typeof document !== "undefined" ? document : null);
        if (!r || typeof r.querySelectorAll !== "function") return;
        const url = coverUrl(data);
        r.querySelectorAll("[data-cover-host]").forEach((host) => _setCover(host, url));
    }

    function renderHeritage(data) { return _card(data, THEMES.heritage); }
    function renderModern(data) { return _card(data, THEMES.modern); }
    function renderAutodelta(data) { return _card(data, THEMES.autodelta); }

    return { renderHeritage, renderModern, renderAutodelta, renderA1c, cmd, setVolume, toggleMute,
             showVolume, progress, fmtTime, coverUrl, syncCover, sourceView, sourceHtml, syncSource };
})();

if (typeof module !== "undefined" && module.exports) module.exports = MediaPlayer;
