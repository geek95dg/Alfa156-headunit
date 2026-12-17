/**
 * Okno „Muzyka” (#music-overlay) — lokalny odtwarzacz MP3, biblioteka,
 * pendrive i jw.org na ekranie BCM.
 *
 * To ta sama strona co zakładka „Muzyka” Pilota WWW w telefonie
 * (/pilot?kiosk=1, src/dashboard/web/pilot/music.js), w ramce na cały
 * ekran: jedna implementacja dla telefonu i kiosku. Serwer wpuszcza kiosk
 * bez parowania (loopback, web_viewer _kiosk_request). Otwiera ją przycisk
 * „library_music” na pasku nawigacji; zamyka „Zamknij ✕” w ramce
 * (postMessage z tego samego originu) albo ten sam przycisk.
 *
 * z-index 240: nad treścią i ściemnianiem (190), pod banerem wybudzenia
 * (250), PIN-em pilota (260), oknem wypadku (300) i powiadomieniami (400).
 */
const MusicOverlay = (() => {
    "use strict";
    const ID = "music-overlay";
    let _el = null;

    function _build() {
        if (_el || typeof document === "undefined") return _el;
        _el = document.createElement("div");
        _el.id = ID;
        _el.style.cssText = "position:fixed;inset:0;z-index:240;background:#111;display:none";
        const frame = document.createElement("iframe");
        frame.setAttribute("title", "Muzyka");
        frame.style.cssText = "border:0;width:100%;height:100%;display:block;background:#111";
        _el.appendChild(frame);
        document.body.appendChild(_el);
        window.addEventListener("message", (e) => {
            if (e.origin !== location.origin) return;
            if (e.data && e.data.type === "bcm-music-close") close();
        });
        return _el;
    }

    function open() {
        _build();
        if (!_el) return;
        const frame = _el.querySelector("iframe");
        // Reload every time: the page reads the current library.
        frame.src = "/pilot?kiosk=1";
        _el.style.display = "block";
        if (typeof App !== "undefined" && App.hideNavBar) {
            try { App.hideNavBar(); } catch (e) { /* not fatal */ }
        }
    }

    function close() {
        if (!_el) return;
        _el.style.display = "none";
        const frame = _el.querySelector("iframe");
        if (frame) frame.src = "about:blank";   // stops its polling
    }

    function isOpen() { return !!_el && _el.style.display !== "none"; }

    return { open, close, isOpen };
})();
