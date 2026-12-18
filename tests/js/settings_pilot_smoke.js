// Settings screen: the "Pilot WWW" row (data.web_pilot = PilotPairing.summary,
// src/dashboard/web_pilot.py), for tests/test_frontend_gestures.py. Loads the
// real screens/settings.js in a node vm with DOM stubs; plain node + assert.
// Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
let screen = null;
const listeners = {};
const fetches = [];
const slots = { "[data-pilot-slot]": { innerHTML: "<untouched>" }, "[data-pilot-msg]": { textContent: "" } };
const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Object, String, Number, isFinite, Array,
    setInterval: () => 0, clearInterval() {},
    fetch: async (url, opts) => { fetches.push([url, opts]); return { ok: true, status: 200, json: async () => ({ ok: true }) }; },
    App: {
        registerScreen(name, impl) { if (name === "settings") screen = impl; },
        getConfig: () => ({ theme: "modern", language: "pl", speed_unit: "km/h", temp_unit: "C" }),
        t: (key, fallback) => fallback || key,
        navigateTo() {},
    },
    AppBar: { render: () => "" },
    document: {
        getElementById: () => null, createElement: () => ({ style: {} }), body: {},
        querySelector: (sel) => slots[sel] || null,
        querySelectorAll: () => [],
        addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
        activeElement: null,
    },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "settings.js"), "utf8"), ctx, { filename: "settings.js" });
vm.runInContext("this.__Settings = Settings;", ctx);
const Settings = ctx.__Settings;
const t = (k, d) => d;

const WP = { devices: 2, names: ["iPhone", "Redmi"], pairing: false, pairing_seq: 3, locked: false };
let html = Settings.pilotRowHtml(WP, t);
assert.ok(html.includes("Pilot WWW") && html.includes("sparowane telefony: 2"), html);
assert.ok(html.includes("iPhone, Redmi") && html.includes("10.0.0.1:5002/pilot"), html);
assert.ok(!html.includes("Bluetooth"), "no PAN hint without pan_ip");
const panHtml = Settings.pilotRowHtml(Object.assign({}, WP, { pan_ip: "192.168.44.23" }));
assert.ok(panHtml.includes("http://192.168.44.23:5002/pilot"), panHtml);
assert.ok(!Settings.pilotRowHtml(Object.assign({}, WP, { pan_ip: "<b>x</b>" })).includes("<b>"));
assert.ok(html.includes("data-pilot-forget") && html.includes("Odłącz wszystkie"), html);
assert.ok(!html.includes("onclick"), "delegated listener only");
html = Settings.pilotRowHtml({ devices: 0, names: [], locked: true }, t);
assert.ok(html.includes("brak sparowanych") && !html.includes("data-pilot-forget"), html);
assert.ok(html.includes("parowanie zablokowane"), html);
// escaping
html = Settings.pilotRowHtml({ devices: 1, names: ["<img src=x onerror=1>"] }, t);
assert.ok(!html.includes("<img") && html.includes("&lt;img"), html);
assert.strictEqual(Settings.pilotRowHtml(null, t), "");

// render + update
const container = { innerHTML: "" };
screen.render(container, "modern", { web_pilot: WP });
assert.ok(container.innerHTML.includes("data-pilot-slot"));
screen.update({ web_pilot: Object.assign({}, WP, { devices: 1, names: ["iPhone"] }) });
assert.ok(slots["[data-pilot-slot]"].innerHTML.includes("sparowane telefony: 1"));

// first tap arms, second tap POSTs forget_all
const target = { closest: (sel) => (sel.includes("data-pilot-forget") ? {} : null) };
for (const fn of listeners.click) fn({ target });
assert.strictEqual(fetches.filter(([u]) => u === "/api/pilot/kiosk/forget_all").length, 0);
for (const fn of listeners.click) fn({ target });
setTimeout(() => {
    const sent = fetches.filter(([u]) => u === "/api/pilot/kiosk/forget_all");
    assert.strictEqual(sent.length, 1, JSON.stringify(fetches));
    assert.strictEqual(sent[0][1].method, "POST");
    screen.update({});
    assert.strictEqual(slots["[data-pilot-slot]"].innerHTML, "");
    console.log("ok");
    process.exit(0);
}, 50);
