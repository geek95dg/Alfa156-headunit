/**
 * Pilot WWW — telefon jako pilot, touchpad i klawiatura BCM.
 *
 * Serwer: src/dashboard/web_pilot.py. Przebieg:
 *  - token w localStorage → GET /api/pilot/check (nagłówek Bearer);
 *    brak/odrzucony → ekran parowania (POST /api/pilot/pair/start, PIN
 *    pokazuje ekran w aucie, POST /api/pilot/pair zwraca token);
 *  - potem WebSocket /ws/pilot: pierwsza wiadomość {"t":"auth"}, dalej
 *    akcje ("a"), ruch myszy ("m"), kółko ("w"), klik ("c"), przycisk
 *    wciśnięty/puszczony ("b"), klawisz ("k"), tekst ("txt").
 * Ruch palca jest sumowany i wysyłany raz na klatkę (requestAnimationFrame),
 * żeby nie zalać gniazda. Wszystkie teksty przez textContent.
 */
(() => {
    "use strict";
    const TOKEN_KEY = "bcm_pilot_token";
    const TAP_MS = 250;          // krótsze dotknięcie bez ruchu = klik
    const TAP_MOVE_PX = 8;
    const WHEEL_STEP_PX = 24;    // tyle px przesunięcia dwoma palcami = 1 ząbek
    const ACCEL = 1.6;           // przyspieszenie szybkich ruchów

    const $ = (sel) => document.querySelector(sel);
    const $$ = (sel) => Array.from(document.querySelectorAll(sel));
    let token = "";
    try { token = localStorage.getItem(TOKEN_KEY) || ""; } catch (e) { token = ""; }
    let ws = null;
    let wsReady = false;
    let retryMs = 1000;
    // ?kiosk=1: the BCM screen's own overlay (components/music_overlay.js):
    // no pairing (the server trusts loopback), music tab only.
    const KIOSK = /[?&]kiosk=1(&|$)/.test(location.search);

    function status(text, cls) {
        const el = $("#status");
        el.textContent = text;
        el.className = "status" + (cls ? " " + cls : "");
    }

    function saveToken(t) {
        token = t || "";
        try {
            if (token) localStorage.setItem(TOKEN_KEY, token);
            else localStorage.removeItem(TOKEN_KEY);
        } catch (e) { /* tryb prywatny: token tylko do zamknięcia karty */ }
    }

    async function postJson(url, body, auth) {
        const headers = { "Content-Type": "application/json" };
        if (auth && token) headers.Authorization = "Bearer " + token;
        const res = await fetch(url, { method: "POST", headers, body: JSON.stringify(body || {}) });
        let out = {};
        try { out = await res.json(); } catch (e) { /* nie JSON */ }
        return { status: res.status, out };
    }

    /** Shared with music.js: authenticated GET/POST (token as Bearer). */
    window.PilotApi = {
        kiosk: KIOSK,
        async get(url) {
            const headers = token ? { Authorization: "Bearer " + token } : {};
            const res = await fetch(url, { headers });
            let out = {};
            try { out = await res.json(); } catch (e) { /* nie JSON */ }
            return { status: res.status, out };
        },
        post(url, body) { return postJson(url, body, true); },
    };

    // ── Parowanie ──────────────────────────────────────────────────────
    function showPair(msg) {
        if (ws) { try { ws.close(); } catch (e) { /* już zamknięte */ } }
        $("#app").hidden = true;
        $("#pair").hidden = false;
        $("#pair-msg").textContent = msg || "";
        status("niesparowany", "bad");
    }

    async function pairStart() {
        $("#pair-msg").textContent = "";
        try {
            const { status: st, out } = await postJson("/api/pilot/pair/start", {});
            if (st === 200) $("#pair-msg").textContent = "Kod jest na ekranie w aucie (ważny " + (out.ttl || 90) + " s).";
            else if (out.error === "wait") $("#pair-msg").textContent = "Chwilę — spróbuj za " + out.retry_after + " s.";
            else if (out.error === "locked") $("#pair-msg").textContent = "Za dużo błędnych kodów. Parowanie zablokowane na " + Math.ceil(out.retry_after / 60) + " min.";
            else if (st === 403) $("#pair-msg").textContent = "BCM nie wpuszcza tej sieci (dashboard.allowed_networks).";
            else $("#pair-msg").textContent = "Nie udało się (" + st + ").";
        } catch (e) {
            $("#pair-msg").textContent = "Brak połączenia z BCM.";
        }
    }

    async function pairSend() {
        const pin = $("#pair-pin").value.trim();
        const name = $("#pair-name").value.trim();
        if (!/^[0-9]{6}$/.test(pin)) { $("#pair-msg").textContent = "PIN ma 6 cyfr."; return; }
        try {
            const { out } = await postJson("/api/pilot/pair", { pin, name });
            if (out.ok && out.token) {
                saveToken(out.token);
                $("#pair-pin").value = "";
                start();
            } else if (out.error === "bad_pin") {
                $("#pair-msg").textContent = "Zły PIN. Zostało prób: " + out.attempts_left + ".";
            } else if (out.error === "locked") {
                $("#pair-msg").textContent = "Za dużo błędnych kodów. Spróbuj później.";
            } else {
                $("#pair-msg").textContent = "Kod wygasł — naciśnij „Pokaż kod” jeszcze raz.";
            }
        } catch (e) {
            $("#pair-msg").textContent = "Brak połączenia z BCM.";
        }
    }

    // ── Połączenie ─────────────────────────────────────────────────────
    async function start() {
        if (!token && !KIOSK) { showPair(""); return; }
        try {
            const res = await fetch("/api/pilot/check", { headers: { Authorization: "Bearer " + token } });
            if (res.status === 401) { saveToken(""); showPair("Ten telefon został odłączony — sparuj ponownie."); return; }
            if (!res.ok) { status("BCM odmawia (" + res.status + ")", "bad"); setTimeout(start, 5000); return; }
        } catch (e) {
            status("brak połączenia", "bad");
            setTimeout(start, 3000);
            return;
        }
        $("#pair").hidden = true;
        $("#app").hidden = false;
        if (KIOSK) {
            // Ekran BCM: tylko muzyka, bez WebSocketu pilota.
            document.body.classList.add("kiosk");
            $$(".tabs, footer").forEach((el) => { el.hidden = true; });
            $("#kiosk-close").hidden = false;
            status("ekran BCM", "ok");
            showTab("music");
            return;
        }
        connect();
    }

    function connect() {
        const proto = location.protocol === "https:" ? "wss://" : "ws://";
        ws = new WebSocket(proto + location.host + "/ws/pilot");
        wsReady = false;
        status("łączę…");
        ws.onopen = () => ws.send(JSON.stringify({ t: "auth", token }));
        ws.onmessage = (ev) => {
            let msg = null;
            try { msg = JSON.parse(ev.data); } catch (e) { return; }
            if (!msg) return;
            if (msg.t === "ready") {
                wsReady = true;
                retryMs = 1000;
                status(msg.mouse ? "połączony" : "połączony · bez myszy", "ok");
            } else if (msg.t === "unpaired") {
                saveToken("");
                showPair("Ten telefon został odłączony — sparuj ponownie.");
            } else if (msg.t === "err" && msg.e === "no_uinput") {
                status("połączony · mysz niedostępna", "bad");
            } else if (msg.t === "typed" && msg.skipped) {
                $("#keys-msg").textContent = "Pominięto znaków: " + msg.skipped + " (układ klawiatury BCM ich nie ma).";
            }
        };
        ws.onclose = () => {
            wsReady = false;
            ws = null;
            // Serwer puścił przytrzymany przycisk razem z gniazdem.
            $("#drag").classList.remove("on");
            if (!token || !$("#pair").hidden) return;
            status("rozłączony — ponawiam", "bad");
            setTimeout(connect, retryMs);
            retryMs = Math.min(retryMs * 2, 15000);
        };
    }

    function send(obj) {
        if (ws && wsReady && ws.readyState === 1) ws.send(JSON.stringify(obj));
    }

    // ── Przyciski i klawiatura ─────────────────────────────────────────
    function bindClicks() {
        document.addEventListener("click", (e) => {
            const el = e.target.closest ? e.target.closest("button") : null;
            if (!el) return;
            if (el.dataset.m || el.dataset.sub) return;     // music.js
            if (el.dataset.a) send({ t: "a", a: el.dataset.a });
            else if (el.dataset.k) send({ t: "k", k: el.dataset.k });
            else if (el.dataset.click) send({ t: "c", b: el.dataset.click });
            else if (el.dataset.tab) showTab(el.dataset.tab);
        });
        $("#pair-start").addEventListener("click", pairStart);
        $("#pair-send").addEventListener("click", pairSend);
        $("#text-send").addEventListener("click", () => {
            const s = $("#text").value;
            if (!s) return;
            $("#keys-msg").textContent = "";
            send({ t: "txt", s: s.slice(0, 200) });
            $("#text").value = "";
        });
        $("#kiosk-close").addEventListener("click", () => {
            // The overlay in the dashboard closes itself (same origin).
            try { window.parent.postMessage({ type: "bcm-music-close" }, location.origin); } catch (e) { /* brak rodzica */ }
        });
        $("#unpair").addEventListener("click", async () => {
            try { await postJson("/api/pilot/unpair", {}, true); } catch (e) { /* i tak zapominamy */ }
            saveToken("");
            showPair("Telefon odłączony.");
        });
        const drag = $("#drag");
        drag.addEventListener("click", () => {
            const on = !drag.classList.contains("on");
            drag.classList.toggle("on", on);
            send({ t: "b", b: "left", d: on ? 1 : 0 });
        });
    }

    function showTab(name) {
        $$(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
        $$("[data-panel]").forEach((p) => { p.hidden = p.dataset.panel !== name; });
        if (window.Music) { if (name === "music") window.Music.show(); else window.Music.hide(); }
    }

    // ── Touchpad ───────────────────────────────────────────────────────
    function bindPad() {
        const pad = $("#pad");
        const pts = new Map();      // pointerId → {x, y}
        let downAt = 0;
        let moved = 0;
        let maxFingers = 0;
        let accX = 0, accY = 0, accWheel = 0;
        let frame = 0;

        function flush() {
            frame = 0;
            const dx = Math.round(accX), dy = Math.round(accY);
            if (dx || dy) { send({ t: "m", dx, dy }); accX -= dx; accY -= dy; }
            const steps = Math.trunc(accWheel / WHEEL_STEP_PX);
            if (steps) { send({ t: "w", dy: -steps }); accWheel -= steps * WHEEL_STEP_PX; }
        }
        function schedule() { if (!frame) frame = requestAnimationFrame(flush); }

        pad.addEventListener("pointerdown", (e) => {
            pad.setPointerCapture(e.pointerId);
            if (pts.size === 0) { downAt = performance.now(); moved = 0; maxFingers = 0; }
            pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
            maxFingers = Math.max(maxFingers, pts.size);
            e.preventDefault();
        });
        pad.addEventListener("pointermove", (e) => {
            const p = pts.get(e.pointerId);
            if (!p) return;
            const dx = e.clientX - p.x, dy = e.clientY - p.y;
            p.x = e.clientX; p.y = e.clientY;
            moved += Math.abs(dx) + Math.abs(dy);
            if (pts.size >= 2) {
                // Dwa palce: przewijanie (liczy się ruch jednego z nich).
                if (e.pointerId === pts.keys().next().value) accWheel += dy;
            } else {
                const speed = Math.hypot(dx, dy);
                const k = speed > 6 ? ACCEL : 1;
                accX += dx * k; accY += dy * k;
            }
            schedule();
            e.preventDefault();
        });
        const up = (e) => {
            if (!pts.delete(e.pointerId)) return;
            if (pts.size === 0 && performance.now() - downAt < TAP_MS && moved < TAP_MOVE_PX) {
                send({ t: "c", b: maxFingers >= 2 ? "right" : "left" });
            }
        };
        pad.addEventListener("pointerup", up);
        pad.addEventListener("pointercancel", up);
    }

    document.addEventListener("DOMContentLoaded", () => {
        bindClicks();
        bindPad();
        start();
    });
})();
