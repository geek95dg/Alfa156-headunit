// Root font of the kiosk: runs the inline #bcm-adaptive-rem script of
// src/dashboard/web/index.html in a node vm with a fake window/document,
// for tests/test_display_scaling.py. Plain node, no packages.
//
// stdin: {"cases": [[w, h, scale], ...], "boot": {"w", "h", "attr"},
//         "setScale": [s, ...]}
// stdout: {"cases": [{px, k}, ...], "boot": {fontSize, k},
//          "setScale": [{px, k, fontSize, attr, scale}, ...]}
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const HTML = path.join(__dirname, "..", "..", "src", "dashboard", "web", "index.html");
const html = fs.readFileSync(HTML, "utf8");
const m = html.match(/<script id="bcm-adaptive-rem">([\s\S]*?)<\/script>/);
if (!m) { process.stderr.write("no #bcm-adaptive-rem script"); process.exit(2); }

const input = JSON.parse(fs.readFileSync(0, "utf8") || "{}");
const boot = input.boot || { w: 1024, h: 600, attr: null };

const attrs = {};
if (boot.attr != null) attrs["data-ui-scale"] = String(boot.attr);
const props = {};
const root = {
    style: { fontSize: "", setProperty(k, v) { props[k] = v; } },
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    setAttribute: (k, v) => { attrs[k] = String(v); },
};
const listeners = {};
const win = {
    innerWidth: boot.w, innerHeight: boot.h,
    addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); },
};
const ctx = { window: win, document: { documentElement: root }, Math, String, parseFloat, isFinite };
vm.createContext(ctx);
vm.runInContext(m[1], ctx, { filename: "index.html#bcm-adaptive-rem" });

const rf = win.BCMRootFont;
const out = {
    boot: { fontSize: root.style.fontSize, k: props["--ui-k"], scale: rf.getScale(),
            listeners: Object.keys(listeners).sort() },
    cases: (input.cases || []).map(([w, h, s]) => rf.compute(w, h, s)),
    setScale: (input.setScale || []).map((s) => {
        const r = rf.setScale(s);
        return { px: r.px, k: r.k, fontSize: root.style.fontSize, kVar: props["--ui-k"],
                 attr: attrs["data-ui-scale"], scale: rf.getScale() };
    }),
};
// A resize re-applies with the current scale.
win.innerWidth = 1520; win.innerHeight = 720;
(listeners.resize || []).forEach((fn) => fn());
out.afterResize = { fontSize: root.style.fontSize, k: props["--ui-k"] };
process.stdout.write(JSON.stringify(out));
