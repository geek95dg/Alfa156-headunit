// multimedia.aa_fit: widescreen (old name: crop) on the A2 screen
// (screens/android_auto.js), at 720p and 1080p, for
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

// The 1540x720 panel at 720p: frame 1280x720, MarginHeight 122 (61 + 61).
const CROP_1540 = [0, 61 / 720, 1, 598 / 720];
// ... at 1080p: frame 1920x1080, MarginHeight 182 (91 + 91), UI 1920x898.
const CROP_1540_1080 = [0, 91 / 1080, 1, 898 / 1080];
const VIEWPORT = { width: 1540, height: 720 };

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

function load(aaView, liveView) {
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
            getAll: () => ({ aa_status: "running", aa_stream_epoch: 1,
                             ...(liveView !== undefined ? { aa_view: liveView } : {}) }),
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
for (const bad of [null, undefined, "crop", {}, { fit: "stretch", crop: CROP_1540 },
                   { fit: "crop" }, { fit: "crop", crop: [0, 0, 1] },
                   { fit: "crop", crop: [0, "x", 1, 1] }, { fit: "crop", crop: [0, 0, 1, 0.2] },
                   { fit: "crop", crop: [-0.1, 0, 1, 1] }, { fit: "crop", crop: [0, 0.3, 1, 0.8] },
                   { fit: "crop", crop: [0, 0, 1.5, 1] }, { fit: "crop", crop: [0, NaN, 1, 1] }]) {
    assert.deepStrictEqual(plain(V.normCrop(bad)), FULL, JSON.stringify(bad));
}
// "widescreen" is the name the server sends; "crop" (older server) works too.
for (const fit of ["widescreen", "crop"]) {
    const cc = V.normCrop({ fit, crop: CROP_1540 });
    close(cc.top, 61 / 720, fit + " top");
}
assert.deepStrictEqual(plain(V.normCrop({ fit: "Widescreen", crop: CROP_1540 })), FULL,
                       "only the exact names");
assert.strictEqual(V.viewKey({ fit: "widescreen", crop: CROP_1540 }),
                   V.viewKey({ fit: "crop", crop: CROP_1540 }));
assert.notStrictEqual(V.viewKey({ fit: "widescreen", crop: CROP_1540 }),
                      V.viewKey({ fit: "widescreen", crop: CROP_1540_1080 }));
assert.strictEqual(V.viewKey(null), V.viewKey({ fit: "stretch", crop: [0, 0, 1, 1] }));
const c = V.normCrop({ fit: "widescreen", crop: CROP_1540 });
close(c.top, 61 / 720, "top");
close(c.height, 598 / 720, "height");
assert.strictEqual(V.isFull(c), false);
assert.strictEqual(V.isFull(V.normCrop(null)), true);
assert.strictEqual(V.imgBox(V.FULL), null, "stretch keeps the inset-0 box");

// <img> box: 720/598 of the viewport tall, 61/598 of it above the top.
const box = V.imgBox(c);
closePct(parseFloat(box.height), 100 * 720 / 598, "img height %");
closePct(parseFloat(box.top), -100 * 61 / 598, "img top %");
assert.strictEqual(box.left, "0%");
assert.strictEqual(box.width, "100%");
// Undistorted: the visible 1280x598 part is scaled the same both ways.
const sx = VIEWPORT.width / 1280;
const sy = VIEWPORT.height * (parseFloat(box.height) / 100) / 720;
assert.ok(Math.abs(sx - sy) < 0.002, `scale x ${sx} vs y ${sy}`);

// Touch: viewport fraction → canvas fraction (what the injector maps to px).
const t = (rx, ry, cc) => Array.from(V.toCanvas(rx, ry, cc));   // vm realm → plain array
assert.deepStrictEqual(t(0.5, 0.5, V.FULL), [0.5, 0.5]);
assert.deepStrictEqual(t(-1, 2, V.FULL), [0, 1], "clamped");
close(t(0, 0, c)[1], 61 / 720, "top edge of the panel = first UI row");
close(t(0, 1, c)[1], 659 / 720, "bottom edge = last UI row");
close(t(0.25, 0.5, c)[0], 0.25, "x unchanged with a height-only crop");
close(t(0.5, 0.5, c)[1], 0.5, "centre stays the centre");
close(t(0.3, 7, c)[1], 659 / 720, "clamped into the UI area, never the margin");
// A width crop (narrower panel, e.g. 1280x800: margin 128 → 64 + 64).
const w = V.normCrop({ fit: "crop", crop: [64 / 1280, 0, 1152 / 1280, 1] });
close(t(0, 0.4, w)[0], 64 / 1280, "left edge");
close(t(1, 0.4, w)[0], 1216 / 1280, "right edge");
close(t(1, 0.4, w)[1], 0.4, "y unchanged");

// 1080p widescreen on 1540x720: UI 1920x898 scaled x0.80 both ways.
const c1080 = V.normCrop({ fit: "widescreen", crop: CROP_1540_1080 });
const box1080 = V.imgBox(c1080);
closePct(parseFloat(box1080.height), 100 * 1080 / 898, "1080p img height %");
closePct(parseFloat(box1080.top), -100 * 91 / 898, "1080p img top %");
const sx1080 = VIEWPORT.width / 1920;
const sy1080 = VIEWPORT.height * (parseFloat(box1080.height) / 100) / 1080;
assert.ok(Math.abs(sx1080 - sy1080) < 0.002, `1080p scale x ${sx1080} vs y ${sy1080}`);
assert.ok(sx1080 < 0.81 && sx1080 > 0.79);
// Touch at 1080p: canvas fraction x 1920x1080 = the pixel the injector hits.
const px = (rx, ry) => { const r = t(rx, ry, c1080); return [r[0] * 1920, r[1] * 1080]; };
close(px(0, 0)[1], 91, "1080p top edge = first UI row");
close(px(1, 1)[1], 989, "1080p bottom edge = last UI row (91 + 898)");
close(px(0.5, 0.5)[1], 540, "1080p centre");
close(px(0.25, 0.75)[0], 480, "1080p x");
close(px(0.25, 0.75)[1], 91 + 0.75 * 898, "1080p y");
close(px(0.5, -3)[1], 91, "1080p clamped, never the margin");
// 1024x600 at 1080p: width margin 76 (38 + 38), UI 1844x1080.
const w1080 = V.normCrop({ fit: "widescreen", crop: [38 / 1920, 0, 1844 / 1920, 1] });
close(t(0, 0.5, w1080)[0] * 1920, 38, "1024x600 1080p left edge");
close(t(1, 0.5, w1080)[0] * 1920, 1882, "1024x600 1080p right edge");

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
    ov.fire("pointerdown", ev(770, 360));
    ov.fire("pointerup", ev(770, 360));
    // Mid-height tap away from the edge zones.
    ov.fire("pointerdown", ev(385, 540));
    ov.fire("pointerup", ev(385, 540));
    r.unmount();
    return { img: env.el("aa-stream"), sent: env.sent };
}

const cropped = screenRun({ fit: "crop", crop: CROP_1540 });
closePct(parseFloat(cropped.img.style.height), 100 * 720 / 598, "mounted img height");
const taps = cropped.sent.filter((s) => s[0] !== "cancel");
assert.ok(taps.length >= 2, JSON.stringify(cropped.sent));
// centre → centre; (385, 540) → x 0.25, y = (61 + 0.75 * 598) / 720
close(taps[0][1], 0.5, "centre x");
close(taps[0][2], 0.5, "centre y");
const last = taps[taps.length - 1];
close(last[1], 0.25, "x");
close(last[2], (61 + 0.75 * 598) / 720, "y through the crop");

// The same screen at 1080p, with the server's widescreen name: taps map
// into the 1920x898 UI band of the 1920x1080 canvas.
const big = screenRun({ fit: "widescreen", crop: CROP_1540_1080 });
closePct(parseFloat(big.img.style.height), 100 * 1080 / 898, "1080p mounted img height");
const bigTaps = big.sent.filter((s) => s[0] !== "cancel");
const bigLast = bigTaps[bigTaps.length - 1];
close(bigLast[1] * 1920, 480, "1080p tap x px");
close(bigLast[2] * 1080, 91 + 0.75 * 898, "1080p tap y px");

// The live data's aa_view (the RUNNING autoapp) wins over /api/config's
// copy (saved settings that only apply after an AA restart).
{
    const env2 = load({ fit: "widescreen", crop: CROP_1540 }, { fit: "widescreen", crop: CROP_1540_1080 });
    const r = env2.renderer();
    r.render({ innerHTML: "" }, "heritage", { aa_status: "running" });
    r.mount();
    closePct(parseFloat(env2.el("aa-stream").style.height), 100 * 1080 / 898, "live view used");
    // AA restarted at 720p while A2 stays mounted: update() re-crops the
    // <img> and the touch mapping.
    r.update({ aa_status: "running", aa_stream_epoch: 1,
               aa_view: { fit: "widescreen", crop: CROP_1540 } });
    closePct(parseFloat(env2.el("aa-stream").style.height), 100 * 720 / 598, "re-cropped");
    const ov = env2.el("aa-touch-overlay");
    const ev = (x, y) => ({ pointerId: 1, pointerType: "touch", button: 0,
                            clientX: x, clientY: y, preventDefault() {} });
    ov.fire("pointerdown", ev(385, 540));
    ov.fire("pointerup", ev(385, 540));
    const taps2 = env2.sent.filter((s) => s[0] !== "cancel");
    close(taps2[taps2.length - 1][2], (61 + 0.75 * 598) / 720, "touch follows the new crop");
    // Same view again (every push carries it): nothing changes.
    env2.el("aa-stream").style.height = "marker";
    r.update({ aa_status: "running", aa_stream_epoch: 1,
               aa_view: { fit: "widescreen", crop: CROP_1540 } });
    assert.strictEqual(env2.el("aa-stream").style.height, "marker", "no re-apply without a change");
    // Back to stretch after a restart.
    r.update({ aa_status: "running", aa_stream_epoch: 1, aa_view: { fit: "stretch", crop: [0, 0, 1, 1] } });
    assert.strictEqual(env2.el("aa-stream").style.height, "", "stretch clears the box");
    r.unmount();
}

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
