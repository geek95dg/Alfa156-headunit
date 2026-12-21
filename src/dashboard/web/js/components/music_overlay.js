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
 * „Otwórz stronę jw.org” (tylko kiosk): ramka prosi o to postMessage
 * „bcm-jw-open”, a ta strona otwiera https://www.jw.org/pl/ w oknie
 * przeglądarki nad całym ekranem oprócz dolnego paska (72 px). Na pasku:
 * „Strona główna”, licznik pobranych plików i „Zamknij jw.org” — X nie ma
 * menedżera okien, więc okno zamyka strona, która je otworzyła. Pobrane
 * pliki Chromium zapisuje do /var/lib/bcm-pobrane (polityka), a BCM sam
 * przenosi je do biblioteki (music_library.DownloadInbox).
 *
 * z-index 240: nad treścią i ściemnianiem (190), pod banerem wybudzenia
 * (250), PIN-em pilota (260), oknem wypadku (300) i powiadomieniami (400).
 */
const MusicOverlay = (() => {
    "use strict";
    const ID = "music-overlay";
    let _el = null;
    const JW_HOME = "https://www.jw.org/pl/";
    const BAR_H = 72;
    let _jw = null;        // the jw.org window
    let _bar = null;       // its bottom bar in this page
    let _jwTimer = 0;
    let _jwSeen = null;    // inbox.recent when the window opened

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
            else if (e.data && e.data.type === "bcm-jw-open") openJw();
            else if (e.data && e.data.type === "bcm-video" && typeof JwVideo !== "undefined") {
                if (e.data.action === "full") JwVideo.enlarge();
                else if (e.data.action === "beside") JwVideo.beside();
            }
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
        if (_jw) closeJw();
        if (!_el) return;
        _el.style.display = "none";
        const frame = _el.querySelector("iframe");
        if (frame) frame.src = "about:blank";   // stops its polling
    }

    /** Where the player card shows the video (jw_video.js draws it there):
     *  the rect of #np-art in this window's coordinates, or null while the
     *  page is loading, shows no video, or jw.org covers it. The frame fills
     *  the window, so its coordinates are the same. */
    function videoSlot() {
        if (!isOpen() || _jw) return null;
        try {
            const doc = _el.querySelector("iframe").contentDocument;
            const art = doc && doc.querySelector("#np.video #np-art");
            const r = art ? art.getBoundingClientRect() : null;
            return r && r.width > 40 && r.height > 40
                ? { left: r.left, top: r.top, width: r.width, height: r.height, radius: "12px" } : null;
        } catch (e) { return null; }
    }

    function isOpen() { return !!_el && _el.style.display !== "none"; }

    // ── jw.org in a browser window ────────────────────────────────────
    function _buildBar() {
        if (_bar) return _bar;
        _bar = document.createElement("div");
        _bar.id = "jw-bar";
        _bar.style.cssText = "position:fixed;left:0;right:0;bottom:0;height:" + BAR_H + "px;"
            + "z-index:245;display:none;align-items:center;gap:16px;padding:0 16px;"
            + "background:#1c1c1c;color:#eee;font:20px system-ui,sans-serif;"
            + "border-top:1px solid #333";
        const btn = (label, fn) => {
            const b = document.createElement("button");
            b.textContent = label;
            b.style.cssText = "height:52px;padding:0 22px;font:inherit;color:inherit;"
                + "background:#2c2c2c;border:1px solid #444;border-radius:10px";
            b.addEventListener("click", fn);
            return b;
        };
        const info = document.createElement("span");
        info.dataset.jwInfo = "";
        info.style.cssText = "flex:1;opacity:.85;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
        info.textContent = "jw.org — pobrane pliki trafią do Muzyki (jw.org/Pobrane)";
        _bar.append(
            btn("⌂ Strona główna", () => {
                // Cross-origin: only assigning a location is allowed (no history).
                if (_jw && !_jw.closed) { try { _jw.location = JW_HOME; } catch (e) { /* closed */ } }
            }),
            info,
            btn("Zamknij jw.org ✕", closeJw),
        );
        document.body.appendChild(_bar);
        return _bar;
    }

    async function _pollInbox() {
        if (!_jw || _jw.closed) { closeJw(); return; }
        try {
            const r = await fetch("/api/music/state", { cache: "no-store" });
            const out = await r.json();
            const recent = (out && out.inbox && out.inbox.recent) || [];
            if (_jwSeen === null) { _jwSeen = recent.slice(); return; }
            const fresh = recent.filter((p) => !_jwSeen.includes(p));
            if (fresh.length && _bar) {
                const last = String(fresh[fresh.length - 1]).split("/").pop();
                // textContent: a file name from the internet is never HTML.
                _bar.querySelector("[data-jw-info]").textContent =
                    `Dodane do Muzyki: ${fresh.length} · ostatni: ${last}`;
            }
        } catch (e) { /* the next poll tries again */ }
    }

    function openJw() {
        _buildBar();
        if (_jw && !_jw.closed) { try { _jw.focus(); } catch (e) { /* ignore */ } return; }
        const w = screen.width || window.innerWidth;
        const h = Math.max(200, (screen.height || window.innerHeight) - BAR_H);
        // No "noopener" and no opener = null: either one makes Chromium
        // refuse _jw.close() from here, and without a window manager this
        // page is the only way to close the window. The opener link only
        // lets jw.org (the official site, no third-party ads) see/assign
        // this window's location — no same-origin access to the dashboard.
        _jw = window.open(JW_HOME, "bcm-jw",
            `popup=yes,left=0,top=0,width=${w},height=${h}`);
        if (!_jw) return;      // blocked: the button simply does nothing
        _jwSeen = null;
        _bar.style.display = "flex";
        _pollInbox();
        _jwTimer = setInterval(_pollInbox, 3000);
    }

    function closeJw() {
        if (_jwTimer) { clearInterval(_jwTimer); _jwTimer = 0; }
        if (_jw && !_jw.closed) { try { _jw.close(); } catch (e) { /* ignore */ } }
        _jw = null;
        if (_bar) _bar.style.display = "none";
        // The library may have new files: reload the music frame.
        if (isOpen()) {
            const frame = _el.querySelector("iframe");
            if (frame) frame.src = "/pilot?kiosk=1";
        }
    }

    return { open, close, isOpen, videoSlot, openJw, closeJw };
})();
