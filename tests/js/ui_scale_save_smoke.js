// App.setUiScale save outcome, in a node vm with DOM stubs, for
// tests/test_display_scaling.py. Every engine-off is a power cut, so a
// scale that was not saved must be told to the driver:
//   * HTTP error  -> the previous scale is restored + note;
//   * persisted:false -> the scale stays (this drive only) + note;
//   * network error -> the scale stays + note;
//   * ok + persisted -> no note.
// Plain node + assert, no packages. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

const note = { textContent: "" };
let scale = 1.0;
let reply = null;            // { ok, body } or "throw"
const posted = [];

const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Number,
    setInterval: () => 0, clearInterval() {},
    requestAnimationFrame: () => 0,
    performance: { now: () => 0 },
    localStorage: { getItem: () => null, setItem() {} },
    fetch: async (url, opts) => {
        posted.push({ url, body: opts && opts.body });
        if (reply === "throw") throw new Error("offline");
        return { ok: reply.ok, json: async () => reply.body };
    },
    DataStore: { init() {}, subscribe() {}, unsubscribe() {}, getAll: () => ({}),
                 get() {}, sendKey() {}, sendAATouch() {} },
};
ctx.document = {
    body: {}, hidden: false, activeElement: null,
    getElementById: () => null,
    addEventListener() {},
    querySelector: (sel) => (sel === "[data-ui-scale-note]" ? note : null),
};
ctx.window = {
    addEventListener() {}, innerHeight: 720, document: ctx.document,
    BCMRootFont: { setScale: (s) => { scale = Number(s); }, getScale: () => scale },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "app.js"), "utf8"), ctx, { filename: "app.js" });
vm.runInContext("this.__App = App;", ctx);
const App = ctx.__App;

(async () => {
    // Saved: new scale, no note.
    reply = { ok: true, body: { ok: true, persisted: true } };
    await App.setUiScale(1.25);
    assert.strictEqual(scale, 1.25);
    assert.strictEqual(note.textContent, "");
    assert.strictEqual(JSON.parse(posted[0].body).ui_scale, 1.25);

    // Refused by the server: back to the previous scale + note.
    reply = { ok: false, body: { ok: false, key: "ui_scale" } };
    await App.setUiScale(1.4);
    assert.strictEqual(scale, 1.25);
    assert.strictEqual(note.textContent, "Nie zapisano skali interfejsu");

    // Applied but local.yaml not written: scale kept + note.
    note.textContent = "";
    reply = { ok: true, body: { ok: true, persisted: false } };
    await App.setUiScale(1.1);
    assert.strictEqual(scale, 1.1);
    assert.ok(/tylko do restartu/.test(note.textContent), note.textContent);

    // Offline: scale kept + note.
    note.textContent = "";
    reply = "throw";
    await App.setUiScale(0.9);
    assert.strictEqual(scale, 0.9);
    assert.ok(/tylko do restartu/.test(note.textContent), note.textContent);

    // Out of range: ignored, nothing posted.
    const n = posted.length;
    await App.setUiScale(3);
    assert.strictEqual(scale, 0.9);
    assert.strictEqual(posted.length, n);

    console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
