/**
 * Wideo jw.org na ekranie BCM.
 *
 * Co grać, mówi serwer: pole „jw_video” danych pulpitu (web_music
 * MusicService.video_payload: {epoch, id, title, url, poster, height, cmd,
 * play, pos} albo null). Ustawia je okno „Muzyka” (zakładka „Wideo”) albo
 * sparowany telefon (Pilot WWW) — POST /api/music/jwvideo/play. Adres pliku
 * pochodzi zawsze z katalogu serwera (tylko https na CDN jw.org).
 *
 * Jeden element <video> w <body>, nigdy nie przenoszony w DOM (przeniesienie
 * zatrzymuje odtwarzanie) — zmienia się tylko jego miejsce na ekranie:
 *  - "slot"  — okno „Muzyka” jest otwarte: obraz w karcie „Teraz gra”, tam
 *              gdzie okładka (MusicOverlay.videoSlot); przyciski ma karta;
 *  - "full"  — „Powiększ” w oknie „Muzyka”: na całe TO okno;
 *  - "cover" — A1: w miejscu okładki, dopóki wideo jest źródłem muzyki
 *              (media_source "video"). Dotyk przechodzi do okładki;
 *  - "split" — A2, tylko po wybraniu „Obok Android Auto”: prawa połowa
 *              ekranu, AA w lewej (jwv-fit: całe AA 1:2; jwv-zoom: środek AA
 *              w pełnej skali);
 *  - ""      — wszędzie indziej: sam dźwięk.
 * Wideo nigdy nie zasłania Android Auto samo z siebie i nie zmienia ekranu
 * (życzenie użytkownika 2026-12-21). Obraz gra także w czasie jazdy
 * (decyzja 2026-12-19).
 *
 * Ukryte miejsce okładki (np. panel wskazówek dojazdu na A1) = brak obrazu,
 * dźwięk gra dalej.
 *
 * Polecenia z kierownicy, A1 i telefonu przychodzą jako „cmd” {seq, action};
 * stan (gra / pauza / pozycja) wraca przez POST /api/music/jwvideo/state.
 * Teksty z internetu (tytuł) tylko przez textContent.
 */
const JwVideo = (() => {
    "use strict";
    const HIDE_CONTROLS_MS = 4000;
    const REPORT_MS = 5000;               // position report while playing
    const PLACE_MS = 250;                 // follow the layout without payloads
    const STOP_RETRY_MS = 3000;
    const MAP_KEY = "bcm_jwv_map";        // "fit" | "zoom" — remembered
    let _panel = null;
    let _video = null;
    let _epoch = 0;          // epoch of the video in <video> (0 = none)
    let _dismissed = 0;      // epoch closed here: never restarted by a late payload
    let _seq = 0;            // last command carried out
    let _source = "";        // media_source of the last payload
    let _hideTimer = 0;
    let _placeTimer = 0;
    let _reportTimer = 0;
    let _stopAt = 0;
    let _full = false;
    let _split = false;
    let _map = "fit";
    try { _map = localStorage.getItem(MAP_KEY) === "zoom" ? "zoom" : "fit"; } catch (e) { /* default */ }

    function _el(tag, cls, text) {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined) e.textContent = text;
        return e;
    }

    // Ikony z czcionki Material Symbols, którą BCM ma u siebie. Znaki Unicode
    // (pauza, lupa, …) były na kiosku kwadracikami: jego DejaVu ich nie ma.
    function _icon(name) {
        const i = _el("span", "material-symbols-outlined", name);
        i.setAttribute("aria-hidden", "true");
        return i;
    }

    function _btn(icon, aria, fn, text) {
        const b = _el("button", "jwv-btn");
        b.type = "button";
        b.append(_icon(icon), _el("span", "jwv-lbl", text || ""));
        b.setAttribute("aria-label", aria);
        b.addEventListener("click", (e) => { e.stopPropagation(); fn(); _poke(); });
        return b;
    }

    function _face(btn, icon, text) {
        const [i, l] = btn.children;
        if (i.textContent !== icon) i.textContent = icon;
        if (text !== undefined && l.textContent !== text) l.textContent = text;
    }

    function _mmss(s) {
        if (!isFinite(s) || s < 0) return "0:00";
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const sec = String(Math.floor(s % 60)).padStart(2, "0");
        return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
    }

    function _play() {
        const p = _video.play();
        // Refused (autoplay policy) or superseded by a pause: the button and
        // the report show the real state.
        if (p && p.catch) p.catch(() => _report());
    }

    function _seek(s) {
        const d = _video.duration;
        _video.currentTime = Math.max(0, isFinite(d) && d > 0 ? Math.min(d - 0.5, s) : s);
    }

    function _build() {
        if (_panel) return _panel;
        _panel = _el("div", "jwv-panel");
        _panel.id = "jw-video";
        _panel.hidden = true;
        _video = _el("video", "jwv-video");
        _video.setAttribute("playsinline", "");
        _video.preload = "auto";

        const top = _el("div", "jwv-top");
        const title = _el("div", "jwv-title");
        title.dataset.jwvTitle = "";
        top.append(title, _btn("close", "Zamknij wideo", stop));

        const bar = _el("div", "jwv-bar");
        const seek = _el("div", "jwv-seek");
        const fill = _el("div", "jwv-fill");
        seek.appendChild(fill);
        seek.addEventListener("click", (e) => {
            e.stopPropagation();
            const r = seek.getBoundingClientRect();
            if (_video.duration > 0) {
                _seek(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * _video.duration);
            }
            _poke();
        });
        const time = _el("span", "jwv-time", "0:00 / 0:00");
        const row = _el("div", "jwv-row");
        const play = _btn("pause", "Graj / pauza", () => { if (_video.paused) _play(); else _video.pause(); });
        play.classList.add("jwv-play");
        const mapBtn = _btn("map", "Widok mapy", () => _setMap(_map === "fit" ? "zoom" : "fit"));
        mapBtn.dataset.jwvMap = "";
        const sizeBtn = _btn("close_fullscreen", "Wideo w odtwarzaczu", () => {
            if (_split) toPlayer(); else { _full = false; _apply(); }
        });
        row.append(
            _btn("replay_10", "10 s wstecz", () => _seek(_video.currentTime - 10)),
            play,
            _btn("forward_10", "10 s naprzód", () => _seek(_video.currentTime + 10)),
            time, mapBtn, sizeBtn);
        bar.append(seek, row);

        const src = _el("div", "jwv-src");
        src.append(_icon("smart_display"), _el("span", "", _t("a1u_video", "Wideo")));
        const msg = _el("div", "jwv-msg");
        msg.dataset.jwvMsg = "";
        msg.hidden = true;

        _panel.append(_video, src, top, bar, msg);
        _panel.addEventListener("click", () => {
            // In the card a tap enlarges; elsewhere it shows the controls.
            if (_panel.dataset.place === "slot") { _full = true; _apply(); }
            _poke();
        });
        _video.addEventListener("timeupdate", () => {
            const d = _video.duration;
            fill.style.width = d > 0 ? (100 * _video.currentTime / d) + "%" : "0";
            time.textContent = `${_mmss(_video.currentTime)} / ${_mmss(d)}`;
        });
        _video.addEventListener("play", () => { _face(play, "pause"); _msg(""); _report(); });
        _video.addEventListener("pause", () => { _face(play, "play_arrow"); _poke(); _report(); });
        _video.addEventListener("seeked", _report);
        _video.addEventListener("loadedmetadata", _report);
        _video.addEventListener("waiting", () => _msg("Ładuję…"));
        _video.addEventListener("playing", () => _msg(""));
        _video.addEventListener("error", () => {
            if (!_epoch) return;
            _msg("Nie mogę odtworzyć — brak internetu w aucie?");
            _report();
        });
        _video.addEventListener("ended", stop);
        document.body.appendChild(_panel);
        // Chromium also listens to the hardware media keys and would toggle
        // the <video> itself, on top of the command BCM sends for the same
        // key press (two toggles = nothing happens). BCM handles them.
        const ms = typeof navigator !== "undefined" ? navigator.mediaSession : null;
        if (ms && ms.setActionHandler) {
            for (const a of ["play", "pause", "stop", "seekbackward", "seekforward", "seekto"]) {
                try { ms.setActionHandler(a, () => {}); } catch (e) { /* unknown action */ }
            }
        }
        return _panel;
    }

    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);

    function _msg(text) {
        const m = _panel && _panel.querySelector("[data-jwv-msg]");
        if (m) { m.textContent = text; m.hidden = !text; }
    }

    /** Show the controls; hide them again after a while (not when paused). */
    function _poke() {
        if (!_panel) return;
        _panel.classList.add("jwv-ui");
        clearTimeout(_hideTimer);
        _hideTimer = setTimeout(() => {
            if (_video && !_video.paused) _panel.classList.remove("jwv-ui");
        }, HIDE_CONTROLS_MS);
    }

    function _setMap(mode) {
        _map = mode === "zoom" ? "zoom" : "fit";
        try { localStorage.setItem(MAP_KEY, _map); } catch (e) { /* not fatal */ }
        _apply();
    }

    // ── where the picture is ───────────────────────────────────────────
    function _screen() {
        return typeof App !== "undefined" && App.getCurrentScreen ? App.getCurrentScreen() : "";
    }

    /** The visible cover of A1: {left, top, width, height, radius} or null. */
    function _coverSlot() {
        const host = document.querySelector("main [data-cover-host]");
        if (!host) return null;
        const r = host.getBoundingClientRect();
        if (r.width < 40 || r.height < 40) return null;     // hidden by the layout
        return { left: r.left, top: r.top, width: r.width, height: r.height,
                 radius: getComputedStyle(host).borderRadius };
    }

    /** {place, rect}: the first that applies; the music window covers the
     *  screens, so it comes first. */
    function _where() {
        if (!_epoch) return { place: "" };
        if (typeof MusicOverlay !== "undefined" && MusicOverlay.isOpen()) {
            if (_full) return { place: "full" };
            const rect = MusicOverlay.videoSlot();
            return rect ? { place: "slot", rect } : { place: "" };
        }
        _full = false;                    // "enlarged" belongs to that window
        const screen = _screen();
        if (screen === "a2" && _split) return { place: "split" };
        if (screen === "a1" && _source === "video") {
            const rect = _coverSlot();
            if (rect) return { place: "cover", rect };
        }
        return { place: "" };
    }

    function _style(prop, value) {
        if (_panel.style[prop] !== value) _panel.style[prop] = value;
    }

    /** Put the panel where it belongs now (cheap: writes only changes). */
    function _apply() {
        if (!_panel) return;
        const { place, rect } = _where();
        const b = document.body;
        b.classList.toggle("jwv-on", place === "split");
        b.classList.toggle("jwv-fit", place === "split" && _map === "fit");
        b.classList.toggle("jwv-zoom", place === "split" && _map === "zoom");
        if (_panel.hidden !== !place) _panel.hidden = !place;
        if (_panel.dataset.place !== place) {
            _panel.dataset.place = place;
            _poke();
        }
        // A picture this small cannot carry the caption.
        _panel.classList.toggle("jwv-small", !!rect && rect.width < 180);
        for (const k of ["left", "top", "width", "height"]) {
            _style(k, rect ? Math.round(rect[k] * 10) / 10 + "px" : "");
        }
        _style("borderRadius", rect ? rect.radius : "");
        const m = _panel.querySelector("[data-jwv-map]");
        if (m) {
            _face(m, _map === "fit" ? "zoom_in" : "map", _map === "fit" ? "Mapa" : "Całe AA");
            m.hidden = place !== "split";
        }
    }

    /** From the player card (music_overlay.js): enlarge in that window. */
    function enlarge() { if (_epoch) { _full = true; _apply(); } }

    /** From the player card: half the screen next to Android Auto. */
    function beside() {
        if (!_epoch) return;
        _split = true;
        if (typeof MusicOverlay !== "undefined" && MusicOverlay.isOpen()) MusicOverlay.close();
        if (_screen() !== "a2") App.navigateTo("a2");
        _apply();
    }

    /** Back from "beside": Android Auto gets the whole screen again. */
    function toPlayer() {
        _split = false;
        if (typeof MusicOverlay !== "undefined") MusicOverlay.open();
        _apply();
    }

    // ── playing ────────────────────────────────────────────────────────
    function _post(url, body) {
        return fetch(url, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
    }

    function _report() {
        if (!_epoch || !_video) return;
        const d = _video.duration;
        _post("/api/music/jwvideo/state", {
            epoch: _epoch, seq: _seq, playing: !_video.paused && !_video.error,
            position: _video.currentTime || 0, duration: isFinite(d) ? d : 0,
        }).catch(() => { /* the next report */ });
    }

    function _start(v) {
        _build();
        _epoch = v.epoch;
        // Commands older than this page belong to the previous player.
        _seq = v.cmd ? v.cmd.seq : 0;
        _full = _full && MusicOverlay.isOpen();     // NEXT keeps the size
        _panel.querySelector("[data-jwv-title]").textContent = v.title || "";
        _video.poster = typeof v.poster === "string" ? v.poster : "";
        _video.src = v.url;
        if (v.pos > 5) _video.currentTime = v.pos;  // the kiosk page was reloaded
        if (v.play === false) _msg("");
        else { _msg("Ładuję…"); _play(); }
        if (!_placeTimer) _placeTimer = setInterval(_apply, PLACE_MS);
        if (!_reportTimer) _reportTimer = setInterval(() => { if (!_video.paused) _report(); }, REPORT_MS);
        _apply();
        _poke();
    }

    function _command(cmd) {
        if (!cmd || !Number.isInteger(cmd.seq) || cmd.seq === _seq || typeof cmd.action !== "string") return;
        _seq = cmd.seq;
        const [name, arg] = cmd.action.split(":");
        if (name === "play") _play();
        else if (name === "pause") _video.pause();
        else if (name === "seek") _seek(_video.currentTime + Number(arg));
        else if (name === "seekto") _seek(Number(arg));
        _report();
    }

    function _clear() {
        _epoch = 0;
        _split = false;
        _full = false;
        clearInterval(_placeTimer);
        clearInterval(_reportTimer);
        _placeTimer = _reportTimer = 0;
        if (_video) {
            _video.pause();
            _video.removeAttribute("src");
            _video.load();         // drops the network stream
        }
        _apply();
    }

    /** Close / end of the video: tell the server (the phone sees it too). */
    function stop() {
        _dismissed = _epoch || _dismissed;
        _clear();
        _sendStop();
    }

    function _sendStop() {
        _stopAt = Date.now();
        _post("/api/music/jwvideo/stop", {}).catch(() => { /* onData tries again */ });
    }

    /** Every payload: start / stop on the server's word, follow the screen. */
    function onData(data) {
        const v = data && data.jw_video;
        _source = (data && data.media_source) || "";
        const valid = v && typeof v === "object" && typeof v.url === "string"
            && /^https:\/\//.test(v.url) && Number.isInteger(v.epoch);
        if (valid && v.epoch === _dismissed) {
            if (_epoch) _clear();
            // The stop got lost: without it A1 would say "video" for ever.
            if (Date.now() - _stopAt > STOP_RETRY_MS) _sendStop();
        } else if (valid && v.epoch !== _epoch) {
            _start(v);
        } else if (!valid && _epoch) {
            _clear();
        } else {
            if (_epoch) _command(v.cmd);
            _apply();
        }
    }

    function init() {
        if (typeof DataStore !== "undefined") DataStore.subscribe("*", onData);
    }
    if (typeof document !== "undefined") {
        document.addEventListener("DOMContentLoaded", init);
    }

    return { onData, stop, enlarge, beside, isPlaying: () => !!_epoch };
})();
