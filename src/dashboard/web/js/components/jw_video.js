/**
 * Wideo jw.org na ekranie BCM — podział 50/50 z Android Auto.
 *
 * Co grać, mówi serwer: pole „jw_video” danych pulpitu (web_music
 * MusicService.video_now: {epoch, id, title, url, poster, height} albo
 * null). Ustawia je okno „Muzyka” (zakładka „▶ Wideo”) na ekranie albo
 * sparowany telefon (Pilot WWW) — POST /api/music/jwvideo/play. Adres pliku
 * pochodzi zawsze z katalogu serwera (tylko https na CDN jw.org).
 *
 * Gdy wideo jest aktywne, ekran przechodzi na A2 (Android Auto), a
 * <body> dostaje klasy (css/jw_video.css):
 *  - jwv-on    — prawa połowa ekranu: odtwarzacz wideo;
 *  - jwv-fit   — obraz AA w lewej połowie, cały, w skali 1:2 (proporcje
 *                zachowane, dotyk działa w całym obrazie AA);
 *  - jwv-zoom  — obraz AA w pełnej skali, widać jego środkową połowę (mapa
 *                czytelniejsza, boczny pasek AA schowany);
 *  - jwv-full  — wideo na cały ekran (AA pod spodem).
 * AATouch liczy pozycję dotyku z getBoundingClientRect nakładki, więc
 * przesunięty / pomniejszony #aa-canvas nie psuje mapowania dotyku.
 *
 * Na innych ekranach niż A2 panel jest ukryty, a dźwięk gra dalej; powrót
 * na A2 znów pokazuje podział. Decyzja użytkownika (2026-12-19): obraz
 * także w czasie jazdy. „✕” zatrzymuje wideo (POST /api/music/jwvideo/stop).
 *
 * Wszystkie teksty z internetu (tytuł) wstawiane przez textContent.
 */
const JwVideo = (() => {
    "use strict";
    const HIDE_CONTROLS_MS = 4000;
    const MAP_KEY = "bcm_jwv_map";        // "fit" | "zoom" — remembered
    let _panel = null;
    let _video = null;
    let _epoch = 0;          // epoch of the video in <video> (0 = none)
    let _dismissed = 0;      // epoch closed here: never restarted by a late payload
    let _hideTimer = 0;
    let _full = false;
    let _map = "fit";
    try { _map = localStorage.getItem(MAP_KEY) === "zoom" ? "zoom" : "fit"; } catch (e) { /* default */ }

    function _el(tag, cls, text) {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined) e.textContent = text;
        return e;
    }

    function _btn(label, aria, fn) {
        const b = _el("button", "jwv-btn", label);
        b.setAttribute("aria-label", aria);
        b.addEventListener("click", (e) => { e.stopPropagation(); fn(); _poke(); });
        return b;
    }

    function _mmss(s) {
        if (!isFinite(s) || s < 0) return "0:00";
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const sec = String(Math.floor(s % 60)).padStart(2, "0");
        return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
    }

    function _build() {
        if (_panel) return _panel;
        _panel = _el("div", "jwv-panel");
        _panel.id = "jw-video";
        _video = _el("video", "jwv-video");
        _video.setAttribute("playsinline", "");
        _video.autoplay = true;
        _video.preload = "auto";

        const top = _el("div", "jwv-top");
        const title = _el("div", "jwv-title");
        title.dataset.jwvTitle = "";
        top.append(title,
            _btn("✕", "Zamknij wideo", stop));

        const bar = _el("div", "jwv-bar");
        const seek = _el("div", "jwv-seek");
        const fill = _el("div", "jwv-fill");
        seek.appendChild(fill);
        seek.addEventListener("click", (e) => {
            e.stopPropagation();
            const r = seek.getBoundingClientRect();
            if (_video.duration > 0) {
                _video.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * _video.duration;
            }
            _poke();
        });
        const time = _el("span", "jwv-time", "0:00 / 0:00");
        const row = _el("div", "jwv-row");
        const play = _btn("⏸", "Graj / pauza", () => { if (_video.paused) _video.play(); else _video.pause(); });
        play.classList.add("jwv-play");
        const mapBtn = _btn("", "Widok mapy", () => _setMap(_map === "fit" ? "zoom" : "fit"));
        mapBtn.dataset.jwvMap = "";
        const fullBtn = _btn("", "Pełny ekran", () => { _full = !_full; _apply(); });
        fullBtn.dataset.jwvFull = "";
        row.append(
            _btn("−10", "10 s wstecz", () => { _video.currentTime = Math.max(0, _video.currentTime - 10); }),
            play,
            _btn("+10", "10 s naprzód", () => { _video.currentTime += 10; }),
            time, mapBtn, fullBtn);
        bar.append(seek, row);

        const msg = _el("div", "jwv-msg");
        msg.dataset.jwvMsg = "";

        _panel.append(_video, top, bar, msg);
        _panel.addEventListener("click", _poke);
        _video.addEventListener("timeupdate", () => {
            const d = _video.duration;
            fill.style.width = d > 0 ? (100 * _video.currentTime / d) + "%" : "0";
            time.textContent = `${_mmss(_video.currentTime)} / ${_mmss(d)}`;
        });
        _video.addEventListener("play", () => { play.textContent = "⏸"; _msg(""); });
        _video.addEventListener("pause", () => { play.textContent = "▶"; _poke(); });
        _video.addEventListener("waiting", () => _msg("Ładuję…"));
        _video.addEventListener("playing", () => _msg(""));
        _video.addEventListener("error", () => _msg("Nie mogę odtworzyć — brak internetu w aucie?"));
        _video.addEventListener("ended", stop);
        document.body.appendChild(_panel);
        return _panel;
    }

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

    /** Body classes for the current state (and labels of the toggles). */
    function _apply() {
        const b = document.body;
        const onA2 = typeof App !== "undefined" && App.getCurrentScreen && App.getCurrentScreen() === "a2";
        const on = !!_epoch && onA2;
        b.classList.toggle("jwv-on", on);
        b.classList.toggle("jwv-fit", on && !_full && _map === "fit");
        b.classList.toggle("jwv-zoom", on && !_full && _map === "zoom");
        b.classList.toggle("jwv-full", on && _full);
        if (_panel) {
            _panel.hidden = !on;
            const m = _panel.querySelector("[data-jwv-map]");
            if (m) {
                m.textContent = _map === "fit" ? "🔍 Mapa" : "🗺 Cała AA";
                m.hidden = _full;
            }
            const f = _panel.querySelector("[data-jwv-full]");
            if (f) f.textContent = _full ? "◧ 50/50" : "⛶ Cały ekran";
        }
    }

    function _start(v) {
        _build();
        _epoch = v.epoch;
        _full = false;
        _panel.querySelector("[data-jwv-title]").textContent = v.title || "";
        _video.poster = typeof v.poster === "string" ? v.poster : "";
        _video.src = v.url;
        _msg("Ładuję…");
        const p = _video.play();
        if (p && p.catch) p.catch(() => { /* autoplay refused: the ▶ button works */ });
        if (typeof App !== "undefined" && App.getCurrentScreen && App.getCurrentScreen() !== "a2") {
            try { App.navigateTo("a2"); } catch (e) { /* not fatal */ }
        }
        if (typeof MusicOverlay !== "undefined" && MusicOverlay.isOpen()) MusicOverlay.close();
        _apply();
        _poke();
    }

    function _clear() {
        _epoch = 0;
        if (_video) {
            _video.pause();
            _video.removeAttribute("src");
            _video.load();         // drops the network stream
        }
        _apply();
    }

    /** ✕ / end of the video: tell the server (the phone sees it too). */
    function stop() {
        _dismissed = _epoch || _dismissed;
        _clear();
        fetch("/api/music/jwvideo/stop", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
        }).catch(() => { /* the next payload still says it; ✕ again */ });
    }

    /** Every payload: start / stop on the server's word, follow the screen. */
    function onData(data) {
        const v = data && data.jw_video;
        const valid = v && typeof v === "object" && typeof v.url === "string"
            && /^https:\/\//.test(v.url) && Number.isInteger(v.epoch);
        if (valid && v.epoch !== _epoch && v.epoch !== _dismissed) _start(v);
        else if ((!valid || v.epoch === _dismissed) && _epoch) _clear();
        else _apply();
    }

    function init() {
        if (typeof DataStore !== "undefined") DataStore.subscribe("*", onData);
    }
    if (typeof document !== "undefined") {
        document.addEventListener("DOMContentLoaded", init);
    }

    return { onData, stop, isPlaying: () => !!_epoch };
})();
