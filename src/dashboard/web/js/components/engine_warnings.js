/**
 * Engine warnings on / off (src/obd/engine_watch.py): the list opened from
 * A5 ("Ostrzeżenia" or the alert chip) and the "Nie pokazuj więcej" button on
 * a toast (components/notifications.js). GET / POST /api/engine/warnings,
 * which always answers with the whole list. The BCM keeps the choice.
 */

// eslint-disable-next-line no-unused-vars
const EngineWarnings = (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    const ID = "engine-warnings";
    const URL = "/api/engine/warnings";
    let _busy = false;

    const _esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

    /** One call to the BCM → {list} or {error: [key, text]}. Never throws. */
    async function _call(body) {
        let status = 0, json = null;
        try {
            const r = await fetch(URL, body ? {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
            } : undefined);
            status = r.status;
            json = await r.json();
        } catch (e) { /* the message below says so */ }
        if (status === 200 && json && Array.isArray(json.warnings)) return { list: json.warnings };
        return { error: status === 409 ? ["ew_err_off", "Ostrzeżenia wyłączone (Ustawienia → Moduły → engine_watch)"]
            : status === 403 ? ["fuel_err_kiosk", "Tylko z ekranu w aucie"]
                : body ? ["fuel_err_other", "Nie udało się zapisać"]
                    : ["ew_err_read", "Nie udało się odczytać listy"] };
    }

    /** The window's markup. `list`: null = still reading. */
    function html(list, msg) {
        const rows = (list || []).map((w) => {
            const on = w.muted !== true;
            const state = w.can_mute === false ? _t("ew_always", "zawsze włączone")
                : on ? _t("ew_on", "włączone") : _t("ew_off", "wyłączone");
            const css = "flex:none;width:170px;min-height:52px;border-radius:12px;font-size:16px;font-weight:800;";
            return `<div style="display:flex;gap:12px;align-items:center;padding:6px 0;border-top:1px solid #3f3f46;">
                <span style="flex:1;min-width:0;font-size:17px;font-weight:700;color:${on ? "#f4f4f5" : "#a1a1aa"};">${_esc(w.title)}${
                    w.active === true ? ` <span style="font-size:14px;color:#fcd34d;">· ${_esc(_t("ew_now", "teraz"))}</span>` : ""}</span>
                ${w.can_mute === false
                    ? `<span style="${css}display:flex;align-items:center;justify-content:center;color:#a1a1aa;">${_esc(state)}</span>`
                    : `<button type="button" role="switch" aria-checked="${on}" data-ew-key="${_esc(w.key)}" data-ew-mute="${on}"
                        style="${css}cursor:pointer;border:2px solid ${on ? "#f59e0b" : "#52525b"};background:${on ? "#f59e0b" : "#27272a"};color:${on ? "#1a0f0a" : "#e4e4e7"};">${_esc(state)}</button>`}
            </div>`;
        }).join("");
        return `<div style="max-width:760px;width:100%;max-height:100%;box-sizing:border-box;display:flex;flex-direction:column;background:#18181b;border:1px solid #3f3f46;border-radius:16px;padding:14px 18px;color:#f4f4f5;">
            <h2 style="font-size:20px;font-weight:800;margin:0 0 4px;">${_esc(_t("ew_title", "Ostrzeżenia silnika"))}</h2>
            <div style="font-size:14px;color:#d4d4d8;margin-bottom:8px;">${_esc(_t("ew_hint", "Wyłączone nie pokazuje się i nie odzywa, dopóki go nie włączysz."))}</div>
            <div style="overflow-y:auto;min-height:0;">${list === null && !msg ? _esc(_t("dtc_reading", "Odczyt…")) : rows}</div>
            ${msg ? `<div data-ew-msg style="font-size:15px;font-weight:700;color:#fca5a5;margin-top:8px;">${_esc(_t(msg[0], msg[1]))}</div>` : ""}
            <button type="button" data-ew-close style="flex:none;min-height:56px;margin-top:12px;border-radius:12px;font-size:17px;font-weight:800;cursor:pointer;border:1px solid #52525b;background:#27272a;color:#f4f4f5;">${_esc(_t("dtc_close", "Zamknij"))}</button>
        </div>`;
    }

    function close() {
        const el = document.getElementById(ID);
        if (el) el.remove();
    }

    async function open() {
        close();
        const el = document.createElement("div");
        let list = null;
        el.id = ID;
        el.setAttribute("role", "dialog");
        el.setAttribute("aria-modal", "true");
        el.style.cssText = "position:fixed;inset:0;z-index:150;background:rgba(0,0,0,.8);display:flex;"
            + "align-items:center;justify-content:center;padding:12px;box-sizing:border-box;";
        const draw = (out) => {
            if (out.list) list = out.list;
            // Redrawn after every tap: keep the place in the list
            const top = el.querySelector("[data-ew-close]") ? el.firstElementChild.children[2].scrollTop : 0;
            el.innerHTML = html(list, out.error);
            el.firstElementChild.children[2].scrollTop = top;
        };
        el.addEventListener("click", async (ev) => {
            const b = ev.target && ev.target.closest ? ev.target.closest("[data-ew-key],[data-ew-close]") : null;
            if (!b) return;
            if (b.hasAttribute("data-ew-close")) { close(); return; }
            if (_busy) return;
            _busy = true;
            try {
                draw(await _call({ key: b.getAttribute("data-ew-key"), muted: b.getAttribute("data-ew-mute") === "true" }));
            } finally {
                _busy = false;
            }
        });
        draw({});
        document.body.appendChild(el);
        draw(await _call(null));
    }

    /** Switch one off, from a toast. → true when the BCM stored it. */
    async function mute(key) {
        return !!(await _call({ key, muted: true })).list;
    }

    return { open, close, mute, html };
})();

if (typeof module !== "undefined" && module.exports) module.exports = EngineWarnings;
