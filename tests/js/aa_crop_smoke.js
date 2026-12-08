// multimedia.aa_fit: crop on the A2 screen (screens/android_auto.js), for
// tests/test_display_scaling.py: the pure AAView functions (crop
// validation, <img> box, viewport → canvas touch mapping) and the screen
// itself in a node vm — mount() sizes the <img> from App.getConfig().aa_view
// and the overlay's pointer events reach DataStore.sendAATouch mapped
// through the crop. Plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
const close = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-9, `${msg}: ${a} != ${b}`);
// CSS percentages are written with 4 decimals.
const closePct = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-3, `${msg}: ${a} != ${b}`);

// The 1520x720 panel at 720p: frame 1280x720, MarginHeight 114 (57 + 57).
const CROP_1520 = [0, 57 / 720, 1, 606 / 720];
const VIEWPORT = { width: 1520, height: 720 };

function makeEl(id) {
    const listeners = {};
    return {
        id, innerHTML: "", textContent: "", style: {}, src: "", listeners,
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        removeEventListener(t, fn) { listeners[t] = (listeners[t] || []).filter((f) => f !== fn); },
        getBoundingClientRect: () => ({ left: 0, top: 0, ...VIEWPORT }),
        setPointerCapture() {}, releasePointerCapture() {},
        fire(t, ev) { (listeners[t] || []).slice().forEach((fn) => fn(ev)); },
    };
}

function load(aaView) {
    const elements = {};
    const el = (id) => elements[id] || (elements[id] = makeEl(id));
    const sent = [];
    let renderer = null;
    const ctx = {
        console, Math, JSON, Promise, Number, Array, Object,
        setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {},
        requestAnimationFrame: () => 0, cancelAnimationFrame() {},
        performance: { now: () => 0 }, Date: { now: () => 1700000000000 },
        document: { getElementById: el },
        App: {
            registerScreen: (name, r) => { renderer = r; },
            t: (k, fb) => fb || k,
            getConfig: () => ({ aa_view: aaView }),
            navCycleNext() {}, showNavBar() {},
        },
        NavBar: { render: () => "" },
        DataStore: {
            getAll: () => ({ aa_status: "running", aa_stream_epoch: 1 }),
            subscribe() {}, unsubscribe() {},
            sendAATouch: (a, x, y) => { sent.push([a, x, y]); return true; },
        },
    };
    ctx.window = {};
    vm.createContext(ctx);
    for (const file of [path.join("components", "gestures.js"), path.join("screens", "android_auto.js")]) {
        vm.runInContext(fs.readFileSync(path.join(WEB, file), "utf8"), ctx, { filename: file });
    }
    return { ctx, el, sent, renderer: () => renderer };
}

// ── pure functions ───────────────────────────────────────────────────────
const { ctx } = load(null);
const V = ctx.window.BCMAAView;
assert.ok(V, "android_auto.js must export window.BCMAAView");
const FULL = { left: 0, top: 0, width: 1, height: 1 };
const plain = (c) => ({ left: c.left, top: c.top, width: c.width, height: c.height });

// stretch / junk → the full canvas
for (const bad of [null, undefined, "crop", {}, { fit: "stretch", crop: CROP_1520 },
                   { fit: "crop" }, { fit: "crop", crop: [0, 0, 1] },
                   { fit: "crop", crop: [0, "x", 1, 1] }, { fit: "crop", crop: [0, 0, 1, 0.2] },
                   { fit: "crop", crop: [-0.1, 0, 1, 1] }, { fit: "crop", crop: [0, 0.3, 1, 0.8] },
                   { fit: "crop", crop: [0, 0, 1.5, 1] }, { fit: "crop", crop: [0, NaN, 1, 1] }]) {
    assert.deepStrictEqual(plain(V.normCrop(bad)), FULL, JSON.stringify(bad));
}
const c = V.normCrop({ fit: "crop", crop: CROP_1520 });
close(c.top, 57 / 720, "top");
close(c.height, 606 / 720, "height");
assert.strictEqual(V.isFull(c), false);
assert.strictEqual(V.isFull(V.normCrop(null)), true);
assert.strictEqual(V.imgBox(V.FULL), null, "stretch keeps the inset-0 box");

// <img> box: 720/606 of the viewport tall, 57/606 of it above the top.
const box = V.imgBox(c);
closePct(parseFloat(box.height), 100 * 720 / 606, "img height %");
closePct(parseFloat(box.top), -100 * 57 / 606, "img top %");
assert.strictEqual(box.left, "0%");
assert.strictEqual(box.width, "100%");
// Undistorted: the visible 1280x606 part is scaled the same both ways.
const sx = VIEWPORT.width / 1280;
const sy = VIEWPORT.height * (parseFloat(box.height) / 100) / 720;
assert.ok(Math.abs(sx - sy) < 0.002, `scale x ${sx} vs y ${sy}`);

// Touch: viewport fraction → canvas fraction (what the injector maps to px).
const t = (rx, ry, cc) => Array.from(V.toCanvas(rx, ry, cc));   // vm realm → plain array
assert.deepStrictEqual(t(0.5, 0.5, V.FULL), [0.5, 0.5]);
assert.deepStrictEqual(t(-1, 2, V.FULL), [0, 1], "clamped");
close(t(0, 0, c)[1], 57 / 720, "top edge of the panel = first UI row");
close(t(0, 1, c)[1], 663 / 720, "bottom edge = last UI row");
close(t(0.25, 0.5, c)[0], 0.25, "x unchanged with a height-only crop");
close(t(0.5, 0.5, c)[1], 0.5, "centre stays the centre");
close(t(0.3, 7, c)[1], 663 / 720, "clamped into the UI area, never the margin");
// A width crop (narrower panel, e.g. 1280x800: margin 128 → 64 + 64).
const w = V.normCrop({ fit: "crop", crop: [64 / 1280, 0, 1152 / 1280, 1] });
close(t(0, 0.4, w)[0], 64 / 1280, "left edge");
close(t(1, 0.4, w)[0], 1216 / 1280, "right edge");
close(t(1, 0.4, w)[1], 0.4, "y unchanged");

// applyTo(): sets and clears the inline box.
const img = { style: {} };
V.applyTo(img, c);
assert.strictEqual(img.style.height, box.height);
assert.strictEqual(img.style.top, box.top);
assert.strictEqual(img.style.bottom, "auto");
V.applyTo(img, V.FULL);
assert.deepStrictEqual([img.style.left, img.style.top, img.style.width, img.style.height], ["", "", "", ""]);

// ── the screen: mount() + pointer events ────────────────────────────────
function screenRun(aaView) {
    const env = load(aaView);
    const r = env.renderer();
    const container = { innerHTML: "" };
    r.render(container, "heritage", { aa_status: "running" });
    assert.ok(container.innerHTML.includes('id="aa-canvas"'));
    assert.ok(/id="aa-canvas"[^>]*overflow:hidden/.test(container.innerHTML),
              "the canvas clips the enlarged <img>");
    r.mount();
    const ov = env.el("aa-touch-overlay");
    const ev = (x, y) => ({ pointerId: 1, pointerType: "touch", button: 0,
                            clientX: x, clientY: y, preventDefault() {} });
    ov.fire("pointerdown", ev(760, 360));
    ov.fire("pointerup", ev(760, 360));
    // Mid-height tap away from the edge zones.
    ov.fire("pointerdown", ev(380, 540));
    ov.fire("pointerup", ev(380, 540));
    r.unmount();
    return { img: env.el("aa-stream"), sent: env.sent };
}

const cropped = screenRun({ fit: "crop", crop: CROP_1520 });
closePct(parseFloat(cropped.img.style.height), 100 * 720 / 606, "mounted img height");
const taps = cropped.sent.filter((s) => s[0] !== "cancel");
assert.ok(taps.length >= 2, JSON.stringify(cropped.sent));
// centre → centre; (380, 540) → x 0.25, y = (57 + 0.75 * 606) / 720
close(taps[0][1], 0.5, "centre x");
close(taps[0][2], 0.5, "centre y");
const last = taps[taps.length - 1];
close(last[1], 0.25, "x");
close(last[2], (57 + 0.75 * 606) / 720, "y through the crop");

const stretched = screenRun({ fit: "stretch", crop: [0, 0, 1, 1] });
assert.strictEqual(stretched.img.style.height || "", "", "stretch leaves the box alone");
const st = stretched.sent.filter((s) => s[0] !== "cancel");
close(st[st.length - 1][2], 0.75, "stretch: y unchanged");

// No getConfig at all (older App): full canvas, nothing breaks.
const env = load(null);
delete env.ctx.App.getConfig;
env.renderer().render({ innerHTML: "" }, "heritage", {});
env.renderer().mount();
assert.strictEqual(env.el("aa-stream").style.height || "", "");
env.renderer().unmount();

process.stdout.write("ok");
