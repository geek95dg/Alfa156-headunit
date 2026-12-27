// A3 "Licznik" (odometer reading) and "Spalanie" (manual consumption)
// modals, the source labels / "?" of the refuel panel, and the Settings
// "Paliwo" row, for tests/test_frontend_gestures.py. Loads the real trip.js
// and settings.js in node vms with a tiny fake DOM; plain node + assert.
// Exits non-zero on failure, prints "ok".
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

// ── fake DOM: one stable element per selector inside the modal ───────────
function makeEl() {
    const listeners = {};
    const kids = {};
    const el = {
        style: {}, innerHTML: "", textContent: "", value: "", id: "", className: "",
        attrs: {},
        setAttribute(n, v) { el.attrs[n] = String(v); },
        getAttribute(n) { return Object.prototype.hasOwnProperty.call(el.attrs, n) ? el.attrs[n] : null; },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        querySelector(sel) {
            // Only selectors whose element the modal HTML really contains.
            const m = /^\[([a-z-]+)(?:="([^"]*)")?\]$/.exec(sel);
            if (!m) return null;
            const needle = m[2] !== undefined ? `${m[1]}="${m[2]}"` : m[1];
            if (!el.innerHTML.includes(needle)) return null;
            if (!kids[sel]) {
                kids[sel] = makeEl();
                const attr = /data-fuel-odo-delete="([^"]*)"/.exec(el.innerHTML);
                if (m[1] === "data-fuel-odo-delete" && attr) kids[sel].setAttribute(m[1], attr[1]);
            }
            return kids[sel];
        },
        async fire(sel, type) {
            const k = el.querySelector(sel);
            assert.ok(k, "no element " + sel);
            for (const fn of (k._listeners()[type || "click"] || [])) await fn({});
            // Handlers that start a request without returning its promise.
            await new Promise((r) => setTimeout(r, 0));
        },
        _listeners: () => listeners,
        focus() {},
        remove() { if (doc._modal === el) doc._modal = null; },
    };
    return el;
}

const doc = {
    _modal: null,
    getElementById: (id) => (id === "fuel-modal" ? doc._modal : null),
    querySelector: () => null,
    createElement: () => makeEl(),
    body: { appendChild(el) { doc._modal = el; } },
};

const fetches = [];
let replies = [];
const screens = {};
let fuelLog = {};
const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Object, String, Number,
    Array, isFinite,
    localStorage: { getItem: () => null, setItem() {} },
    fetch: async (url, opts) => {
        fetches.push([url, opts]);
        const [status, body] = replies.shift() || [200, { ok: true }];
        return { status, ok: status >= 200 && status < 300, json: async () => body };
    },
    App: {
        registerScreen(name, impl) { screens[name] = impl; },
        getTheme: () => "heritage",
        t: (key, fallback) => fallback || key,
    },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
    DataStore: { getAll: () => ({ fuel_log: fuelLog }) },
    document: doc,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "trip.js"), "utf8"), ctx,
                { filename: "trip.js" });
const F = screens.a3._fuel;
assert.ok(F && typeof F.openOdometerForm === "function", "trip.js exports _fuel");

const TS = new Date(2026, 11, 8, 14, 2).getTime() / 1000;
const BASE = {
    enabled: true, running: true, status: "manual", recent: [], read_only: false,
    manual_l100: 6.5, avg_l100_effective: 6.5, consumption_source: "manual",
    km_since_full: 312, km_since_source: "odometer+gps", km_since_as_of: TS,
    km_since_stale: false, est_range_km: 640, fuel_left_est_l: 41.7,
    last_odometer: { km: 10300, ts: TS }, odometer_now_est: 10350,
    last_reading: { id: 7, km: 10300, ts: TS },
};

(async () => {
    // ── panel: source labels, "≈", buttons ≥ 44 px ──────────────────────
    for (const theme of ["heritage", "modern", "autodelta"]) {
        const html = F.panelHtml(BASE, theme);
        assert.ok(html.includes('data-fuel-action="odometer"') && html.includes("Licznik"), theme);
        assert.ok(html.includes('data-fuel-action="manual"') && html.includes("Spalanie"), theme);
        assert.ok(html.includes("licznik+GPS z 08.12 14:02"), theme + ": km source");
        // The button row wraps instead of overflowing the half-screen panel.
        assert.ok(html.includes("display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:auto;"), theme);
        assert.ok(html.includes("ręczne") && html.includes("≈640"), theme + ": manual range");
        assert.ok(html.includes("spalanie ręczne 6.5 l/100 — po 2 tankowaniach do pełna będzie mierzone"), theme);
        for (const m of html.matchAll(/min-height:(\d+)px/g)) assert.ok(Number(m[1]) >= 44, theme + " touch target");
    }
    // Stale: "?" and what to do, no reserve line.
    let html = F.panelHtml(Object.assign({}, BASE, { km_since_stale: true, km_since_full: null,
        est_range_km: null, range_to_reserve_km: 300, reserve_l: 8 }), "heritage");
    assert.ok(html.includes('data-fuel-since="stale"') && html.includes("data-fuel-stale"), html);
    assert.ok(/>\?\s*<span/.test(html) && !html.includes("data-fuel-reserve"), html);
    assert.ok(html.includes('data-fuel-stale="no_gps"') && html.includes("wpisz stan licznika („Licznik”)"), html);
    // No odometer at the last full fill: readings cannot fix it — different advice.
    html = F.panelHtml(Object.assign({}, BASE, { km_since_stale: true, km_since_full: null,
        km_since_stale_reason: "no_fill_odometer" }), "heritage");
    assert.ok(html.includes('data-fuel-stale="no_fill_odometer"'), html);
    assert.ok(html.includes("wpisz licznik przy następnym tankowaniu") && !html.includes("(„Licznik”)"), html);
    // A forged reason falls back to the GPS text, escaped attribute.
    html = F.panelHtml(Object.assign({}, BASE, { km_since_stale: true, km_since_stale_reason: '"><img>' }), "heritage");
    assert.ok(html.includes('data-fuel-stale="no_gps"') && !html.includes("<img"), html);
    // Manual with 2+ unusable full fills: the hint replaces "after 2 fills".
    html = F.panelHtml(Object.assign({}, BASE, { status_hint: "no_distance" }), "heritage");
    assert.ok(html.includes("spalanie ręczne 6.5 l/100 — brak dystansu") && !html.includes("po 2 tankowaniach"), html);
    // Consumption from the engine ECU, before two full fills.
    html = F.panelHtml(Object.assign({}, BASE, { status: "ecu", consumption_source: "ecu", ecu_l100: 6.1,
        avg_l100_effective: 6.1, status_hint: null }), "heritage");
    assert.ok(html.includes("spalanie 6.1 l/100 z dawki wtrysku") && html.includes("sterownik"), html);
    // Measured + blend label; plain GPS.
    assert.strictEqual(F.sources({ consumption_source: "measured", consumption_blend: true }).cons, "mierzone + ręczne");
    assert.strictEqual(F.sources({ km_since_source: "gps" }).km, "GPS");
    assert.strictEqual(F.sources({ km_since_source: "ecu" }).km, "sterownik");
    assert.strictEqual(F.sources({ km_since_source: "<img>" }).km, "");
    // Read-only DB: no odometer entry.
    assert.ok(/data-fuel-action="odometer" disabled/.test(F.panelHtml(Object.assign({}, BASE, { read_only: true }), "modern")));

    // ── "Licznik" modal ─────────────────────────────────────────────────
    fuelLog = BASE;
    F.openOdometerForm();
    let m = doc._modal;
    assert.ok(m && m.innerHTML.includes("data-fuel-odo-form"), "odometer modal open");
    assert.ok(m.innerHTML.includes("ostatnio: 10 300 km (08.12 14:02)"), m.innerHTML);
    assert.ok(m.innerHTML.includes("szac. teraz ≈ 10 350 km"), m.innerHTML);
    assert.ok(m.innerHTML.includes('placeholder="10350"') && m.innerHTML.includes('inputmode="decimal"'));
    assert.ok(m.innerHTML.includes("Usuń ostatni odczyt (10 300 km)"));
    // Empty: no request.
    await m.fire("[data-fuel-odo-save]");
    assert.strictEqual(fetches.length, 0);
    assert.ok(m.querySelector("[data-fuel-form-msg]").textContent.includes("Wpisz stan licznika"));
    // Jump → message, the second "Zapisz" confirms.
    m.querySelector('[data-fuel-field="odometer_now"]').value = " 103400 ";
    replies = [[400, { ok: false, error: "odometer_jump" }], [201, { ok: true, warnings: ["odometer_jump"] }]];
    await m.fire("[data-fuel-odo-save]");
    assert.deepStrictEqual(JSON.parse(fetches[0][1].body), { odometer_km: "103400" });
    assert.strictEqual(fetches[0][0], "/api/fuel/odometer");
    assert.ok(m.querySelector("[data-fuel-form-msg]").textContent.includes("Duży skok licznika"));
    await m.fire("[data-fuel-odo-save]");
    assert.deepStrictEqual(JSON.parse(fetches[1][1].body), { odometer_km: "103400", confirm_odometer: true });
    assert.strictEqual(doc._modal, null, "closed after 201");

    // Backwards: own message; an edit withdraws the confirmation.
    F.openOdometerForm();
    m = doc._modal;
    m.querySelector('[data-fuel-field="odometer_now"]').value = "9000";
    replies = [[400, { ok: false, error: "odometer_backwards" }], [400, { ok: false, error: "odometer_backwards" }]];
    await m.fire("[data-fuel-odo-save]");
    assert.ok(m.querySelector("[data-fuel-form-msg]").textContent.includes("mniejszy niż ostatni znany"));
    await m.fire('[data-fuel-field="odometer_now"]', "input");
    await m.fire("[data-fuel-odo-save]");
    assert.ok(!("confirm_odometer" in JSON.parse(fetches[3][1].body)), "edit withdrew confirm");

    // Delete the last reading: one tap only arms it (no request), the
    // second tap deletes.
    replies = [[200, { ok: true }]];
    await m.fire("[data-fuel-odo-delete]");
    assert.strictEqual(fetches.length, 4, "one tap must not send DELETE");
    assert.ok(m.querySelector("[data-fuel-form-msg]").textContent.includes("Na pewno usunąć odczyt 10 300 km"));
    assert.strictEqual(doc._modal, m, "still open after the first tap");
    await m.fire("[data-fuel-odo-delete]");
    assert.strictEqual(fetches[4][0], "/api/fuel/odometer/7");
    assert.strictEqual(fetches[4][1].method, "DELETE");
    assert.strictEqual(doc._modal, null);

    // A forged id never becomes a button.
    fuelLog = Object.assign({}, BASE, { last_reading: { id: '7"><img src=x>', km: 1 } });
    F.openOdometerForm();
    assert.ok(!doc._modal.innerHTML.includes("<img") && !doc._modal.innerHTML.includes("data-fuel-odo-delete"));
    doc._modal.remove();

    // ── "Spalanie" modal ────────────────────────────────────────────────
    fuelLog = BASE;
    F.openManualForm();
    m = doc._modal;
    assert.ok(m.innerHTML.includes("data-fuel-manual-form") && m.innerHTML.includes("Spalanie ręczne"));
    assert.ok(m.innerHTML.includes("ręczne — po 2 tankowaniach do pełna będzie mierzone"));
    const field = m.querySelector('[data-fuel-field="manual_l100"]');
    assert.strictEqual(field.value, "6,5", "prefilled with a comma");
    // Empty "Zapisz" asks for a value, never clears.
    field.value = "";
    await m.fire("[data-fuel-manual-save]");
    assert.strictEqual(fetches.length, 5, "empty save sends nothing");
    assert.ok(m.querySelector("[data-fuel-form-msg]").textContent.includes("Wpisz spalanie"));
    field.value = "7,2";
    replies = [[400, { ok: false, error: "manual_range" }], [200, { ok: true, manual_l100: 7.2, persisted: true }]];
    await m.fire("[data-fuel-manual-save]");
    assert.strictEqual(fetches[5][0], "/api/fuel/settings");
    assert.deepStrictEqual(JSON.parse(fetches[5][1].body), { manual_l100: "7,2" });
    assert.ok(m.querySelector("[data-fuel-form-msg]").textContent.includes("od 2 do 30"));
    await m.fire("[data-fuel-manual-save]");
    assert.strictEqual(doc._modal, null);
    F.openManualForm();
    replies = [[200, { ok: true, manual_l100: null, persisted: true }]];
    await doc._modal.fire("[data-fuel-manual-clear]");
    assert.deepStrictEqual(JSON.parse(fetches[7][1].body), { manual_l100: null });

    // ── Settings → Paliwo ───────────────────────────────────────────────
    let sScreen = null;
    const sClick = [];
    const sField = { value: "" };
    const sFetches = [];
    const sctx = {
        console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Object, String, Number,
        isFinite, Array, setInterval: () => 0, clearInterval() {},
        fetch: async (url, opts) => { sFetches.push([url, opts]); return { ok: true, status: 200, json: async () => ({ ok: true, persisted: false }) }; },
        App: { registerScreen(n, impl) { if (n === "settings") sScreen = impl; }, t: (k, d) => d || k,
               getConfig: () => ({}), navigateTo() {} },
        AppBar: { render: () => "" },
        document: { getElementById: () => null,
                    querySelector: (sel) => (sel === "[data-fuel-manual]" ? sField : null),
                    querySelectorAll: () => [],
                    addEventListener(type, fn) { if (type === "click") sClick.push(fn); },
                    createElement: () => ({ style: {} }), body: {}, activeElement: null },
    };
    vm.createContext(sctx);
    vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "settings.js"), "utf8"), sctx,
                    { filename: "settings.js" });
    vm.runInContext("this.__S = Settings;", sctx);
    const S = sctx.__S;
    const t = (k, d) => d;
    assert.ok(sScreen);
    let row = S.fuelRowHtml(BASE, t);
    assert.ok(row.includes("data-fuel-settings") && row.includes('value="6,5"'), row);
    assert.ok(row.includes("6,5 l/100 km (ręczne)") && row.includes("ręczne — po 2 tankowaniach"));
    assert.ok(row.includes('inputmode="decimal"') && row.includes("data-fuel-manual-save"));
    // The exact stored value, not rounded (6.25 stays 6,25).
    row = S.fuelRowHtml(Object.assign({}, BASE, { manual_l100: 6.25 }), t);
    assert.ok(row.includes('value="6,25"'), row);
    // Not running but a stored value: shown, so "Zapisz" keeps it.
    row = S.fuelRowHtml({ enabled: true, running: false, manual_l100: 5.5 }, t);
    assert.ok(row.includes('value="5,5"'), row);
    row = S.fuelRowHtml(Object.assign({}, BASE, { tank_capacity_l: 63, reserve_l: 8 }), t);
    assert.ok(row.includes("Bak: 63 l · Rezerwa: 8 l"), row);
    assert.strictEqual(S.fuelRowHtml({ enabled: false }, t), "");
    assert.strictEqual(S.fuelRowHtml(null, t), "");
    row = S.fuelRowHtml({ enabled: true, running: false, manual_l100: '"><img>' }, t);
    assert.ok(!row.includes("<img") && row.includes("dziennik tankowań nie działa"), row);
    for (const mm of row.matchAll(/min-height:(\d+)px|height:(\d+)px/g)) {
        assert.ok(Number(mm[1] || mm[2]) >= 44, "settings touch target");
    }
    await S.fuelSave("5,9");
    assert.deepStrictEqual(JSON.parse(sFetches[0][1].body), { manual_l100: "5,9" });
    assert.ok(S._fuel.msg.includes("zapisano tylko do restartu"), S._fuel.msg);
    // "Zapisz" with an empty field asks for a value; only "Wyczyść" sends null.
    S.fuelListen();
    assert.strictEqual(sClick.length, 1);
    const tap = (attr) => sClick[0]({ target: { closest: () => ({ hasAttribute: (n) => n === attr }) } });
    sField.value = "  ";
    tap("data-fuel-manual-save");
    assert.strictEqual(sFetches.length, 1, "empty save sends nothing");
    assert.ok(S._fuel.msg.includes("Wpisz spalanie"), S._fuel.msg);
    S._fuel.sentAt = 0;
    tap("data-fuel-manual-clear");
    await new Promise((r) => setTimeout(r, 0));
    assert.deepStrictEqual(JSON.parse(sFetches[1][1].body), { manual_l100: null });
    assert.notStrictEqual(S.fuelRowKey(BASE), S.fuelRowKey(Object.assign({}, BASE, { manual_l100: 7 })));

    process.stdout.write("ok\n");
})().catch((e) => { console.error(e); process.exit(1); });
