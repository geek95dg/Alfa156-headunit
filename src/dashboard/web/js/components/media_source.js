/**
 * „Skąd muzyka?” — wybór źródła po dotknięciu okładki, tytułu albo paska
 * postępu na A1 (wszystkie układy: klasyczny, tarcze, kafelki, muzyka).
 *
 * Dwa źródła:
 *  - Android Auto (telefon) → ekran A2,
 *  - Muzyka z BCM (lokalna biblioteka MP3) → okno Muzyka (MusicOverlay).
 *
 * Gdy lokalnego odtwarzacza nie ma (music.enabled: false →
 * data.music_enabled false) albo brak okna Muzyka, nie ma czego wybierać: od razu A2, jak
 * dawniej. Aktualne źródło (data.media_source: "bt" / "local" / "video") jest
 * podświetlone. Arkusz zamyka stuknięcie obok albo wybór.
 *
 * z-index 238: nad treścią, pod oknem Muzyka (240), banerem wybudzenia
 * (250) i PIN-em pilota (260).
 */
const MediaSource = (() => {
    "use strict";
    let _data = null;      // the last payload (App → sync)
    let _el = null;

    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);

    /** App calls it with every payload. */
    function sync(data) { _data = data || null; }

    /** Pure: is there a choice to make for this payload? */
    function hasLocal(data) {
        return !!(data && data.music_enabled === true) && typeof MusicOverlay !== "undefined";
    }

    function _goAA() { close(); App.navigateTo("a2"); }
    function _goLocal() { close(); MusicOverlay.open(); }

    function _option(icon, label, sub, current, fn) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "bcm-src-opt" + (current ? " is-current" : "");
        const i = document.createElement("span");
        i.className = "material-symbols-outlined";
        i.textContent = icon;
        const txt = document.createElement("span");
        txt.className = "bcm-src-txt";
        const l = document.createElement("b");
        l.textContent = label;
        const s = document.createElement("small");
        s.textContent = sub;
        txt.append(l, s);
        b.append(i, txt);
        b.addEventListener("click", (e) => { e.stopPropagation(); fn(); });
        return b;
    }

    function _build() {
        _el = document.createElement("div");
        _el.id = "media-source-sheet";
        _el.addEventListener("click", (e) => { if (e.target === _el) close(); });
        document.body.appendChild(_el);
    }

    /** onclick of the cover / title / progress bar. */
    function pick(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        if (!hasLocal(_data)) { App.navigateTo("a2"); return; }
        if (!_el) _build();
        const local = _data.media_source === "local" || _data.media_source === "video";
        _el.textContent = "";
        const box = document.createElement("div");
        box.className = "bcm-src-box";
        const h = document.createElement("div");
        h.className = "bcm-src-h";
        h.textContent = _t("media_source_title", "Skąd muzyka?");
        box.append(h,
            _option("phone_android", _t("media_source_aa", "Android Auto"),
                _t("media_source_aa_sub", "telefon — Spotify, YouTube Music…"), !local, _goAA),
            _option("library_music", _t("media_source_local", "Muzyka z BCM"),
                _t("media_source_local_sub", "biblioteka MP3, wideo, pendrive, jw.org"), local, _goLocal));
        _el.appendChild(box);
        _el.style.display = "flex";
    }

    function close() { if (_el) _el.style.display = "none"; }
    function isOpen() { return !!_el && _el.style.display === "flex"; }

    return { sync, pick, close, isOpen, hasLocal };
})();

if (typeof module !== "undefined" && module.exports) module.exports = MediaSource;
