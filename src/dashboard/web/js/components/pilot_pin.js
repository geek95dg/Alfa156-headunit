/**
 * Okno „PIN pilota” (#pilot-pin) — parowanie telefonu z Pilotem WWW
 * (src/dashboard/web_pilot.py).
 *
 * Dane: data.web_pilot z /ws = PilotPairing.summary(): {devices, names,
 * pairing, pairing_seq, locked}. SAMEGO PIN-u tam nie ma (paczka /ws jest
 * widoczna z sieci w trybie readonly) — gdy pairing = true, okno pobiera go
 * z GET /api/pilot/kiosk, które odpowiada tylko kioskowi (loopback).
 *
 *  - Pokazuje się na KAŻDYM ekranie (także A2), bo kierowca może być
 *    gdziekolwiek, gdy pasażer/telefon prosi o kod. Niemodalne: mały
 *    panel u góry ekranu, reszta działa dalej.
 *  - „Anuluj” = POST /api/pilot/kiosk/cancel (kod przestaje działać).
 *  - Odliczanie lokalne (performance.now), paczki danych bywają rzadsze.
 *  - z-index 260: nad banerem wybudzenia (250), pod oknem wypadku (300)
 *    i powiadomieniami (400). Teksty przez textContent.
 */
const PilotPin = (() => {
    "use strict";
    const ID = "pilot-pin";
    let _el = null;
    let _seq = -1;          // pairing_seq, dla którego pobrano PIN
    let _until = 0;         // performance.now() końca ważności
    let _timer = null;
    let _fetching = false;

    function _build() {
        if (_el || typeof document === "undefined") return _el;
        _el = document.createElement("div");
        _el.id = ID;
        _el.style.cssText = "position:fixed;top:16px;left:50%;transform:translateX(-50%);z-index:260;" +
            "display:none;align-items:center;gap:16px;padding:12px 18px;border-radius:16px;" +
            "background:#141414;border:2px solid #c8102e;box-shadow:0 8px 32px rgba(0,0,0,.5);" +
            "color:var(--text-primary,#eee);font-family:inherit";
        const icon = document.createElement("span");
        icon.className = "material-symbols-outlined";
        icon.textContent = "phonelink_lock";
        icon.style.cssText = "font-size:28px;color:#c8102e";
        const box = document.createElement("div");
        const title = document.createElement("div");
        title.textContent = "Kod pilota w telefonie";
        title.style.cssText = "font-size:12px;color:var(--text-dim,#999);font-weight:700";
        const pin = document.createElement("div");
        pin.setAttribute("data-pilot-pin-code", "");
        pin.style.cssText = "font-size:34px;font-weight:800;letter-spacing:.18em;font-variant-numeric:tabular-nums";
        const left = document.createElement("div");
        left.setAttribute("data-pilot-pin-left", "");
        left.style.cssText = "font-size:11px;color:var(--text-mid,#bbb)";
        box.append(title, pin, left);
        const cancel = document.createElement("button");
        cancel.textContent = "Anuluj";
        cancel.style.cssText = "padding:8px 14px;border-radius:10px;border:none;font-weight:700;" +
            "background:var(--card-border,#333);color:var(--text-mid,#ccc)";
        cancel.addEventListener("click", () => {
            _hide();
            fetch("/api/pilot/kiosk/cancel", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
            }).catch(() => { /* kod i tak wygaśnie */ });
        });
        _el.append(icon, box, cancel);
        document.body.appendChild(_el);
        return _el;
    }

    function _tick() {
        if (!_el) return;
        const left = Math.max(0, Math.ceil((_until - performance.now()) / 1000));
        _el.querySelector("[data-pilot-pin-left]").textContent =
            "Wpisz go na stronie 10.0.0.1:5002/pilot · ważny jeszcze " + left + " s";
        if (left <= 0) _hide();
    }

    function _hide() {
        if (_timer) { clearInterval(_timer); _timer = null; }
        if (_el) _el.style.display = "none";
    }

    async function _show(seq) {
        if (_fetching) return;
        _fetching = true;
        try {
            const res = await fetch("/api/pilot/kiosk");
            const out = res.ok ? await res.json() : null;
            const p = out && out.pin;
            if (!p || typeof p.pin !== "string" || !/^[0-9]{6}$/.test(p.pin)) { _hide(); return; }
            _seq = seq;
            _build();
            _el.querySelector("[data-pilot-pin-code]").textContent = p.pin;
            _until = performance.now() + Math.max(0, Number(p.expires_in) || 0) * 1000;
            _el.style.display = "flex";
            _tick();
            if (!_timer) _timer = setInterval(_tick, 1000);
        } catch (e) {
            _hide();
        } finally {
            _fetching = false;
        }
    }

    /** Called by app.js with every data packet. */
    function sync(wp) {
        if (!wp || typeof wp !== "object" || !wp.pairing) {
            _hide();
            return;
        }
        const seq = Number.isInteger(wp.pairing_seq) ? wp.pairing_seq : 0;
        const visible = _el && _el.style.display !== "none";
        if (seq !== _seq || !visible) _show(seq);
    }

    return { sync, _hide };
})();
