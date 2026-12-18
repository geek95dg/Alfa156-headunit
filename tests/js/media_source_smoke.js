// components/media_source.js: the "Skąd muzyka?" sheet behind a cover /
// title / progress tap on A1, for tests/test_frontend_gestures.py. A tiny
// DOM stub in a node vm; plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

function node(tag) {
    const n = {
        tag, children: [], style: {}, className: "", _text: "", listeners: {},
        get textContent() { return this._text; },
        set textContent(v) { this._text = v; this.children = []; },   // like the DOM
        append(...c) { this.children.push(...c); },
        appendChild(c) { this.children.push(c); return c; },
        addEventListener(t, fn) { this.listeners[t] = fn; },
    };
    Object.defineProperty(n, "text", { get() { return [n._text, ...n.children.map((c) => c.text)].join(" "); } });
    return n;
}
const body = node("body");
const nav = [];
let opened = 0;
const ctx = {
    console,
    App: { navigateTo: (s) => nav.push(s), t: (k, d) => d },
    MusicOverlay: { open: () => { opened += 1; } },
    document: { body, createElement: node },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "components", "media_source.js"), "utf8") + "\nthis.MS = MediaSource;", ctx);
const MS = ctx.MS;

// No local player (music off / no payload yet): straight to Android Auto.
MS.pick({ stopPropagation() {} });
assert.deepStrictEqual(nav, ["a2"]);
MS.sync({ music: null, music_enabled: false });
MS.pick();
assert.deepStrictEqual(nav, ["a2", "a2"]);
assert.strictEqual(body.children.length, 0, "no sheet without a choice");

// With the local player: the sheet, the current source highlighted.
MS.sync({ music: { active: true }, music_enabled: true, media_source: "local" });
MS.pick();
assert.ok(MS.isOpen());
const sheet = body.children[0];
const box = sheet.children[0];
const [, aa, local] = box.children;
assert.ok(aa.text.includes("Android Auto") && local.text.includes("Muzyka z BCM"));
assert.ok(local.className.includes("is-current") && !aa.className.includes("is-current"));
local.listeners.click({ stopPropagation() {} });
assert.strictEqual(opened, 1);
assert.ok(!MS.isOpen());

MS.sync({ music: null, music_enabled: true, media_source: "bt" });
MS.pick();
const aa2 = body.children[0].children[0].children[1];
assert.ok(aa2.className.includes("is-current"));
aa2.listeners.click({ stopPropagation() {} });
assert.deepStrictEqual(nav, ["a2", "a2", "a2"]);
// A tap beside the box closes it.
MS.pick();
sheet.listeners.click({ target: sheet });
assert.ok(!MS.isOpen());
console.log("ok");
