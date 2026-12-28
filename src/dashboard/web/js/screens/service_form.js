/**
 * Service plan form, opened from the "Do serwisu" tile on A5: when the oil
 * and the timing belt were last done and how often they are due. Data:
 * data.service_plan (web_viewer._service_plan_summary), saved with
 * POST /api/service/plan (src/vehicle/service_plan.py). Same layer and field
 * look as the refuel form on A3 (.fuel-modal-scroll keeps the focused field
 * above the on-screen keyboard).
 */

// eslint-disable-next-line no-unused-vars
const ServiceForm = (() => {
    const _t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    const ID = "service-modal";
    // Defaults of a new entry; mirrors service_plan.ITEMS.
    const ITEMS = [
        { id: "oil", key: "svc_oil", label: "Olej i filtry", km: 15000, months: 12 },
        { id: "belt", key: "svc_belt", label: "Pasek rozrządu", km: 120000, months: 60 },
    ];
    const FIELDS = [
        ["last_km", "svc_last_km", "Zrobione przy stanie licznika (km)"],
        ["months_ago", "svc_months_ago", "Ile miesięcy temu (0 = teraz)"],
        ["every_km", "svc_every_km", "Co ile km"],
        ["every_months", "svc_every_months", "Co ile miesięcy"],
    ];
    const ERRORS = {
        last_km_range: ["svc_err_last_km", "Wpisz stan licznika przy ostatnim serwisie"],
        months_ago_range: ["svc_err_months_ago", "Miesiące temu: od 0 do 240"],
        every_km_range: ["svc_err_every_km", "Co ile km: od 1000 do 300 000"],
        every_months_range: ["svc_err_every_months", "Co ile miesięcy: od 1 do 240"],
    };
    let _item = "oil";
    let _busy = false;

    const _esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const _km = (v) => String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");

    function _plan(data) {
        const p = data && data.service_plan;
        return p && typeof p === "object" ? p : {};
    }

    function _entry(plan, id) {
        return (Array.isArray(plan.items) ? plan.items : []).find((i) => i && i.id === id) || null;
    }

    function itemName(id) {
        const it = ITEMS.find((i) => i.id === id);
        return it ? _t(it.key, it.label) : "";
    }

    /** What is left of an entry: "8 200 km · 210 dni", "po terminie o 300 km". */
    function leftText(e) {
        const days = _t("svc_days", "dni");
        if (e.level === "over") {
            const over = [];
            if (typeof e.km_left === "number" && e.km_left < 0) over.push(_km(-e.km_left) + " km");
            if (e.days_left < 0) over.push(-e.days_left + " " + days);
            return _t("svc_over", "po terminie o {x}").replace("{x}", over.join(" · "));
        }
        const left = [];
        if (typeof e.km_left === "number") left.push(_km(e.km_left) + " km");
        left.push(e.days_left + " " + days);
        return left.join(" · ");
    }

    /** Field values for an item: what is stored, else the defaults. */
    function values(plan, id, now) {
        const def = ITEMS.find((i) => i.id === id) || ITEMS[0];
        const e = _entry(plan, id);
        if (!e) return { last_km: "", months_ago: "", every_km: String(def.km), every_months: String(def.months) };
        const months = Math.max(0, Math.round((now / 1000 - e.last_ts) / (30.4375 * 86400)));
        return { last_km: String(Math.round(e.last_km)), months_ago: String(months),
                 every_km: String(Math.round(e.every_km)), every_months: String(Math.round(e.every_months)) };
    }

    function html(plan, id, now) {
        const v = values(plan, id, now);
        const e = _entry(plan, id);
        const tabs = ITEMS.map((it) => {
            const on = it.id === id;
            return `<button type="button" data-svc-item="${it.id}" aria-pressed="${on}"
                style="flex:1;min-height:52px;border-radius:12px;font-size:17px;font-weight:800;cursor:pointer;border:2px solid ${on ? "#f59e0b" : "#52525b"};background:${on ? "#f59e0b" : "#27272a"};color:${on ? "#1a0f0a" : "#e4e4e7"};">${_esc(_t(it.key, it.label))}</button>`;
        }).join("");
        const field = ([name, key, label]) => `<label style="display:flex;flex-direction:column;gap:4px;flex:1 1 45%;min-width:0;">
                <span style="font-size:14px;color:#d4d4d8;font-weight:700;">${_esc(_t(key, label))}</span>
                <input data-svc-field="${name}" type="text" inputmode="decimal" autocomplete="off" maxlength="9" value="${_esc(v[name])}"
                       style="height:52px;font-size:24px;font-weight:700;padding:0 12px;border-radius:10px;border:2px solid #52525b;background:#09090b;color:#ffffff;width:100%;box-sizing:border-box;outline:none;">
            </label>`;
        const known = typeof plan.odometer === "number";
        const status = e ? leftText(e) : _t("svc_not_set", "jeszcze nie wpisane");
        const color = !e ? "#a1a1aa" : e.level === "over" ? "#f87171" : e.level === "soon" ? "#fcd34d" : "#86efac";
        const btn = (act, label, css, flex) => `<button type="button" data-svc="${act}" style="flex:${flex};min-height:60px;border-radius:12px;font-size:18px;font-weight:800;cursor:pointer;${css}">${_esc(label)}</button>`;
        const grey = "border:1px solid #52525b;background:#27272a;color:#e4e4e7;";
        return `<div style="max-width:820px;margin:0 auto;background:#18181b;border:1px solid #3f3f46;border-radius:16px;padding:14px 16px;color:#f4f4f5;">
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">
                <span class="material-symbols-outlined" style="color:#f59e0b;font-size:26px;">build</span>
                <h2 style="font-size:20px;font-weight:800;margin:0;flex:1;">${_esc(_t("svc_title", "Terminy serwisu"))}</h2>
                <span data-svc-left style="font-size:16px;font-weight:700;color:${color};">${_esc(status)}</span>
            </div>
            <div style="display:flex;gap:12px;margin-bottom:12px;">${tabs}</div>
            <div style="display:flex;flex-wrap:wrap;gap:12px;">${FIELDS.map(field).join("")}</div>
            <div data-svc-odo style="font-size:13px;color:#a1a1aa;margin-top:8px;">${_esc(known
                ? _t("svc_odo", "Licznik teraz ≈ {km} km").replace("{km}", _km(plan.odometer))
                : _t("svc_no_odo", "Nie znam stanu licznika, więc liczę same miesiące. Wpisz go na ekranie trasy: „Licznik”."))}</div>
            <div data-svc-msg style="min-height:18px;font-size:14px;color:#fca5a5;margin-top:6px;"></div>
            <div style="display:flex;gap:12px;margin-top:6px;">
                ${btn("cancel", _t("fuel_cancel", "Anuluj"), grey, 1)}
                ${known ? btn("now", _t("svc_done_now", "Zrobione teraz"), grey, 1) : ""}
                ${btn("save", _t("fuel_save", "Zapisz"), "border:none;background:#f59e0b;color:#1a0f0a;", 2)}
            </div>
        </div>`;
    }

    const _data = () => (typeof DataStore !== "undefined" && DataStore.getAll ? DataStore.getAll() : {});

    function close() {
        const el = document.getElementById(ID);
        if (el) el.remove();
        if (typeof OnScreenKeyboard !== "undefined" && OnScreenKeyboard.close) {
            try { OnScreenKeyboard.close(); } catch (e) { /* not open */ }
        }
    }

    function _draw(el) {
        el.innerHTML = html(_plan(_data()), _item, Date.now());
    }

    function open() {
        close();
        // The most urgent one first
        const first = (_plan(_data()).items || [])[0];
        _item = first && ITEMS.some((i) => i.id === first.id) ? first.id : "oil";
        const el = document.createElement("div");
        el.id = ID;
        el.className = "fuel-modal-scroll";
        el.setAttribute("role", "dialog");
        el.setAttribute("aria-modal", "true");
        el.style.cssText = "position:fixed;inset:0;z-index:150;background:rgba(0,0,0,0.8);"
            + "overflow-y:auto;padding:12px 16px;box-sizing:border-box;";
        _draw(el);
        el.addEventListener("click", (ev) => {
            const b = ev.target && ev.target.closest ? ev.target.closest("[data-svc],[data-svc-item]") : null;
            if (!b) return;
            const item = b.getAttribute("data-svc-item");
            if (item) {
                _item = item;
                _draw(el);
                return;
            }
            const act = b.getAttribute("data-svc");
            if (act === "cancel") close();
            else if (act === "now") {
                // Only fills the fields: "Zapisz" stores them
                el.querySelector('[data-svc-field="last_km"]').value = String(Math.round(_plan(_data()).odometer));
                el.querySelector('[data-svc-field="months_ago"]').value = "0";
            } else if (act === "save") _save(el);
        });
        document.body.appendChild(el);
    }

    async function _save(el) {
        if (_busy) return;
        const body = { item: _item };
        for (const [name] of FIELDS) {
            // "120 000" is how people write it
            body[name] = String(el.querySelector(`[data-svc-field="${name}"]`).value || "").replace(/\s/g, "");
        }
        _busy = true;
        let status = 0;
        let json = {};
        try {
            const r = await fetch("/api/service/plan", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            status = r.status;
            try { json = await r.json(); } catch (e) { json = {}; }
        } catch (e) {
            status = 0;
        } finally {
            _busy = false;
        }
        if (status === 200) {
            close();
            return;
        }
        const err = json && Object.prototype.hasOwnProperty.call(ERRORS, json.error) ? ERRORS[json.error]
            : json && json.error === "not_running"
                ? ["svc_err_off", "Przypomnienia wyłączone (Ustawienia → Moduły → service_plan)"]
                : status === 403 ? ["fuel_err_kiosk", "Tylko z ekranu w aucie"]
                    : ["fuel_err_other", "Nie udało się zapisać"];
        el.querySelector("[data-svc-msg]").textContent = _t(err[0], err[1]);
    }

    return { open, close, html, values, leftText, itemName };
})();

if (typeof module !== "undefined" && module.exports) module.exports = ServiceForm;
