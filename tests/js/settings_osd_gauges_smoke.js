// Settings screen: the OSD part of the "Jasność ekranu" row (backend
// "Przyciski ekranu (OSD)", steps, which key brightens, "Kalibruj (zeruj)",
// the light sensor as the source) and the "Wskaźniki (Pro Micro)" row
// (data.gauges = web_viewer._gauges_summary), for
// tests/test_frontend_gestures.py. Loads the real settings.js in a node vm
// with DOM stubs; plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

const listeners = {};
const fetches = [];
let store = {};
const gaugesMsg = { textContent: "" };
const brightMsg = { textContent: "" };
const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Object, String, Number,
    isFinite, Array,
    setInterval: () => 0, clearInterval() {},
    fetch: async (url, opts) => {
        fetches.push([url, opts]);
        return { ok: true, status: 200, json: async () => ({ ok: true }) };
    },
    App: {
        registerScreen() {},
        getConfig: () => ({ theme: "modern", language: "pl", speed_unit: "km/h", temp_unit: "C" }),
        t: (key, fallback) => fallback || key,
        navigateTo() {},
    },
    DataStore: { getAll: () => store },
    AppBar: { render: () => "" },
    document: {
        getElementById: () => null, createElement: () => ({ style: {} }), body: {},
        querySelector: (sel) => (sel === "[data-gauges-msg]" ? gaugesMsg
            : sel === "[data-bright-msg]" ? brightMsg : null),
        querySelectorAll: () => [],
        addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
        activeElement: null,
    },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "settings.js"), "utf8"), ctx,
                { filename: "settings.js" });
vm.runInContext("this.__Settings = Settings;", ctx);
const Settings = ctx.__Settings;
const t = (k, d) => d;

const OSD_AB = {
    mode: "auto", effective: "auto", source: "sensor", sensor_name: "BH1750@0x23", lux: 42.0,
    adc: null, pct: 40, target_pct: 40, manual_pct: 70, hold_left_min: null, min_pct: 15,
    max_pct: 100, backend: "osd", active: "osd", probe: "ok", reason: "", boost_pct: 0,
    osd: { state: "ready", level: 7, steps: 20, target: 7, brighter_key: "right" },
};
const row = (over) => Settings.brightnessRowHtml(Object.assign({}, OSD_AB, over || {}), t);

// ── brightness row: OSD backend ──────────────────────────────────────────
let html = row();
assert.ok(html.includes('data-bright-backend="osd" aria-pressed="true"'), html);
assert.ok(html.includes("Przyciski ekranu (OSD)"), html);
assert.ok(html.includes("Kroki OSD") && html.includes("data-bright-osd-steps-val") && />20</.test(html), html);
assert.ok(html.includes('data-bright-osd-key="right" aria-pressed="true"'), html);
assert.ok(html.includes('data-bright-osd-key="left" aria-pressed="false"'), html);
assert.ok(html.includes('data-bright-osd-home="1"') && html.includes("Kalibruj (zeruj)"), html);
assert.ok(html.includes("Przyciski ekranu: poziom 7/20"), html);
assert.ok(html.includes("Auto (czujnik światła BH1750) · 42 lx · 40%"), html);
// not counted yet: no "Kalibruj", the reason is shown with the css fallback
html = row({ active: "css", probe: "failed", reason: "osd_uncalibrated",
             osd: { state: "uncalibrated", steps: 0, brighter_key: "left" } });
assert.ok(!html.includes("data-bright-osd-home"), html);
assert.ok(html.includes("najpierw policz kroki OSD") && html.includes("używam programowego"), html);
assert.ok(html.includes('data-bright-osd-key="left" aria-pressed="true"'), html);
assert.ok(row({ reason: "osd_offline", osd: { state: "offline", steps: 20 } })
    .includes("Pro Micro nie jest podłączone"));
assert.ok(row({ osd: { state: "homing", steps: 20 } }).includes("zeruję jasność ekranu"));
// other backends: no OSD line
html = row({ backend: "css", active: "css" });
assert.ok(!html.includes("Kroki OSD") && html.includes('data-bright-backend="osd" aria-pressed="false"'), html);
// escaping of a hostile payload
html = row({ sensor_name: "<img src=x>", osd: { state: "<b>", steps: "<script>", brighter_key: "<i>" } });
assert.ok(!html.includes("<img") && !html.includes("<script") && !html.includes("<b>") && !html.includes("<i>"), html);
assert.ok(html.includes("Auto (czujnik światła)"), "unknown sensor name not shown");

// osd_steps stepping: 0 or 2..120 (the owner's panel has 100)
assert.strictEqual(Settings.osdStepsNext(0, 1), 2);
assert.strictEqual(Settings.osdStepsNext(0, 5), 5);
assert.strictEqual(Settings.osdStepsNext(2, -1), 0);
assert.strictEqual(Settings.osdStepsNext(3, -5), 0);
assert.strictEqual(Settings.osdStepsNext(118, 5), 120);
assert.strictEqual(Settings.osdStepsNext(90, 10), 100);
assert.strictEqual(Settings.osdStepsNext("x", 1), 2);
assert.strictEqual(Settings.osdStepsNext(20, -1), 19);

// ── gauges row ───────────────────────────────────────────────────────────
const G = {
    connected: true, supply_v: 13.9,
    fuel: { calibrated: true, ratio: 0.4123, pct: 61.5, points: { full: 0.31, empty: 0.72 } },
    coolant: { calibration: "cold", temp_c: 47.2, ratio: 0.55, cold: { temp_c: 4, ts: 1, auto: true },
               warm: null, warm_c: 88, auto_warm: false, pending: "", obd: false },
};
html = Settings.gaugesRowHtml(G, t);
assert.ok(html.includes("Wskaźniki (Pro Micro)"), html);
assert.ok(html.includes("zasilanie wskaźników 13,9 V") && html.includes("Paliwo 62% (0.412)")
          && html.includes("Temperatura silnika 47°C (0.550)"), html);
for (const k of ["empty", "reserve", "half", "full", "clear"]) {
    assert.ok(html.includes(`data-gauge-fuel="${k}"`), k);
}
for (const k of ["cold", "warm", "clear"]) assert.ok(html.includes(`data-gauge-coolant="${k}"`), k);
assert.ok(html.includes("Pusty, Pełny"), html);
assert.ok(html.includes("tylko punkt zimny — przybliżona") && html.includes("Silnik rozgrzany (88°C)"), html);
assert.ok(/min-height:44px/.test(html), "touch targets >= 44 px");
assert.ok(!/\son[a-z]+=/.test(html), "no inline handlers");
html = Settings.gaugesRowHtml({ connected: false, fuel: { calibrated: false, points: {} },
                                coolant: { calibration: "none", pending: "wait_ambient", obd: true } }, t);
assert.ok(html.includes("Pro Micro niepodłączone") && html.includes("zapisz co najmniej dwa punkty"), html);
assert.ok(html.includes("czekam na temperaturę zewnętrzną") && html.includes("OBD ma pierwszeństwo"), html);
html = Settings.gaugesRowHtml({ fuel: { points: { full: "<b>" } }, coolant: { calibration: "<script>" } }, t);
assert.ok(!html.includes("<b>") && !html.includes("<script") && html.includes("brak kalibracji"), html);
assert.strictEqual(Settings.gaugesRowHtml(null, t), "");
assert.strictEqual(Settings.gaugesRowKey(null), "null");

// ── listeners: whitelisted bodies only ──────────────────────────────────
(async () => {
    Settings.brightListen();
    Settings.gaugesListen();
    Settings.gaugesListen();                          // installed once
    const el = (attrs) => ({
        getAttribute: (a) => (Object.prototype.hasOwnProperty.call(attrs, a) ? attrs[a] : null),
        hasAttribute: (a) => Object.prototype.hasOwnProperty.call(attrs, a),
        closest(sel) { return Object.keys(attrs).some((a) => sel.includes("[" + a + "]") || sel.includes("[" + a + ",") || sel.includes("[" + a)) ? this : null; },
    });
    const click = (attrs) => listeners.click.forEach((fn) => fn({ target: el(attrs) }));
    const settle = () => new Promise((r) => setTimeout(r, 0));
    const posts = (url) => fetches.filter(([u]) => u === url).map(([, o]) => JSON.parse(o.body));
    store = { auto_brightness: OSD_AB };
    click({ "data-bright-backend": "osd" });
    await settle();
    assert.deepStrictEqual(posts("/api/config"), [{ brightness_backend: "osd" }]);
    Settings._bright.sentAt = 0;
    click({ "data-bright-osd-steps": "5" });
    await settle();
    assert.deepStrictEqual(posts("/api/config")[1], { brightness_osd_steps: 25 });
    Settings._bright.sentAt = 0;
    click({ "data-bright-osd-steps": "7" });                 // not offered
    click({ "data-bright-osd-key": "middle" });
    await settle();
    assert.strictEqual(posts("/api/config").length, 2);
    click({ "data-bright-osd-key": "left" });
    await settle();
    assert.deepStrictEqual(posts("/api/config")[2], { brightness_osd_key: "left" });
    Settings._bright.sentAt = 0;
    click({ "data-bright-osd-home": "1" });
    await settle();
    assert.deepStrictEqual(posts("/api/brightness/osd_home"), [{}]);

    click({ "data-gauge-fuel": "full" });
    await settle();
    assert.deepStrictEqual(posts("/api/gauges/fuel_point"), [{ point: "full" }]);
    click({ "data-gauge-fuel": "half" });                    // double tap: swallowed
    await settle();
    assert.strictEqual(posts("/api/gauges/fuel_point").length, 1);
    Settings._gauges.sentAt = 0;
    click({ "data-gauge-fuel": "<x>" });
    click({ "data-gauge-coolant": "hot" });
    await settle();
    assert.strictEqual(posts("/api/gauges/coolant").length, 0);
    Settings._gauges.sentAt = 0;
    // a refused point: the error code is translated in the row
    ctx.fetch = async (url, opts) => {
        fetches.push([url, opts]);
        return { ok: false, status: 409, json: async () => ({ ok: false, error: "no_ambient" }) };
    };
    click({ "data-gauge-coolant": "cold" });
    await settle(); await settle(); await settle();
    assert.deepStrictEqual(posts("/api/gauges/coolant"), [{ action: "cold" }]);
    assert.strictEqual(gaugesMsg.textContent, "brak temperatury zewnętrznej");
    console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
