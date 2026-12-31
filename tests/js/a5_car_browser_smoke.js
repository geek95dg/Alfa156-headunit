// Headless-Chromium check of A5 "Auto" (screens/a5_car.js: the 156 render,
// tiles, tyre badges, red wheel) on the real dashboard, for
// tests/test_frontend_gestures.py. Needs `playwright` and its Chromium;
// without either it prints "SKIP: <reason>" and exits 0. Nothing leaves
// the process. In all six themes at 1024x600 and 1540x720 (scale 1.0 and
// 1.4 on the wide panel):
//  - the render loads (the paint of the theme), the car box stays inside
//    the stage, no scroll;
//  - tiles and tyre badges inside the stage, no two of them overlapping,
//    badges clear of the tile columns, nothing under 13 px;
//  - a tyre under 1,6 bar: its wheel is shown red (opacity 1), the other
//    visible wheel is not, the alert chip names it; all OK → no red wheel,
//    no chip;
//  - engine warnings (one theme): "Nie pokazuj więcej" on the toast and the
//    list behind "Ostrzeżenia" send the right key, the list fits the panel;
//  - no page errors.
// Screenshots go to $A5_SHOT_DIR (if set).
"use strict";

const fs = require("fs");
const path = require("path");

let chromium;
try {
    ({ chromium } = require("playwright"));
} catch (e) {
    process.stdout.write("SKIP: playwright not installed\n");
    process.exit(0);
}

const WEB = path.resolve(__dirname, "..", "..", "src", "dashboard", "web");
const ORIGIN = "http://localhost:5002";
const MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".ttf": "font/ttf", ".woff2": "font/woff2",
    ".woff": "font/woff", ".mp4": "video/mp4", ".webp": "image/webp",
};

function fail(msg) { throw new Error(msg); }

function stubWebSocket() {
    window.__ws = [];
    window.WebSocket = class {
        constructor(url) { this.url = url; this.readyState = 0; window.__ws.push(this); }
        send() {}
        close() {}
        addEventListener() {}
        removeEventListener() {}
    };
    window.__push = (payload) => {
        for (const ws of window.__ws) {
            if (/\/ws$/.test(ws.url) && ws.onmessage) ws.onmessage({ data: JSON.stringify(payload) });
        }
    };
}

async function open(browser, theme, errors, W, H, scale, sel) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H } });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await ctx.route("**/*", async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        if (url.origin !== ORIGIN) return route.abort();
        const p = url.pathname;
        const json = (obj) => route.fulfill({ status: 200, contentType: "application/json",
                                              body: JSON.stringify(obj) });
        if (p === "/api/config" && req.method() === "GET") {
            return json({ theme, language: "pl", speed_unit: "km/h", temp_unit: "C" });
        }
        if (p.startsWith("/api/") || p.startsWith("/bt/") || p.startsWith("/aa/")) {
            return json(p === "/api/boot_mode" ? { boot_mode: "cold" } : {});
        }
        const file = path.resolve(WEB, "." + (p === "/" ? "/index.html" : p));
        if (!file.startsWith(WEB + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
            return route.fulfill({ status: 404, body: "" });
        }
        return route.fulfill({ status: 200, body: fs.readFileSync(file),
                               contentType: MIME[path.extname(file)] || "application/octet-stream" });
    });
    await ctx.addInitScript(stubWebSocket);
    await page.goto(ORIGIN + "/");
    await page.waitForFunction(() => typeof App !== "undefined" && App.getCurrentScreen
                                     && App.getCurrentScreen() === "a1");
    await page.evaluate((s) => {
        if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
        const el = document.getElementById("bcm-splash-overlay");
        if (el) el.remove();
        if (window.BCMRootFont) window.BCMRootFont.setScale(s);
        App.navigateTo("a1");
    }, scale);
    await page.waitForSelector(sel);
    await page.evaluate(() => document.fonts.ready);
    return { ctx, page };
}

const push = (page, payload) => page.evaluate((p) => window.__push(p), payload);
const PAINT = { heritage: "rosso", modern: "bianco", autodelta: "nero", cannocchiale: "argento",
                studio: "blucosmo", corsa: "grigio" };
const LIVE = (tp) => ({ live: { coolant: { v: 88, src: "gauge" }, battery_v: { v: 14.1, src: "batt" },
                                service_km: { v: 4200, src: "service" }, tpms: { v: tp, src: "tpms" } } });

async function check(page) {
    return page.evaluate(() => {
        const out = { errs: [] };
        const st = document.getElementById("a5c-stage");
        if (!st) return { errs: ["no stage"] };
        const sb = st.getBoundingClientRect();
        const main = st.closest("main");
        if (main.scrollHeight > main.clientHeight + 1) out.errs.push("scroll");
        const inside = (r) => r.left >= sb.left - 1 && r.right <= sb.right + 1 && r.top >= sb.top - 1 && r.bottom <= sb.bottom + 1;
        const boxes = [...st.querySelectorAll(".a5c-tile, .a5c-tyre, .a5c-foot > :not([hidden])")]
            .map((e) => [e.id || e.className, e.getBoundingClientRect()]);
        for (const [id, r] of boxes) if (!inside(r)) out.errs.push(`${id} outside the stage`);
        for (let i = 0; i < boxes.length; i++) {
            for (let j = i + 1; j < boxes.length; j++) {
                const a = boxes[i][1], b = boxes[j][1];
                if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) {
                    out.errs.push(`${boxes[i][0]} overlaps ${boxes[j][0]}`);
                }
            }
        }
        for (const e of st.querySelectorAll(".a5c-tile *, .a5c-tyre *, .a5c-foot *")) {
            if (e.children.length || !e.textContent.trim() || e.closest("[hidden]")) continue;
            if (e.classList.contains("material-symbols-outlined")) continue;
            const fs = parseFloat(getComputedStyle(e).fontSize);
            if (fs < 13) out.errs.push(`"${e.textContent.trim()}" ${fs}px`);
        }
        const img = document.getElementById("a5c-img");
        out.href = img ? img.getAttribute("href") : "";
        out.imgW = img ? img.getBoundingClientRect().width : 0;
        out.fl = getComputedStyle(document.getElementById("a5c-wheel-fl")).opacity;
        out.rl = getComputedStyle(document.getElementById("a5c-wheel-rl")).opacity;
        const al = document.getElementById("a5c-alert");
        out.alert = al.hidden ? "" : document.getElementById("a5c-alert-val").textContent;
        return out;
    });
}

async function run(browser, theme, W, H, scale, shotDir) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, errors, W, H, scale, "main");
    const tag = `${theme} ${W}x${H} @${scale}`;
    await page.evaluate(() => App.navigateTo("a5"));
    await page.waitForSelector("#a5c-stage");
    await page.waitForFunction(() => {
        const i = document.getElementById("a5c-img");
        return i && i.getBoundingClientRect().width > 100;
    });
    await page.addStyleTag({ content: ".a5c-wheel { transition: none !important; animation: none !important; }" });
    await push(page, LIVE([1.5, 2.3, 2.2, 2.3]));
    await page.waitForTimeout(150);
    let r = await check(page);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `a5_${theme}_${W}x${H}_${scale}.png`) });
    if (r.errs.length) fail(`${tag}: ${r.errs.join("; ")}`);
    if (r.href !== `/assets/cars/alfa156_${PAINT[theme]}.webp`) fail(`${tag}: render ${r.href}`);
    if (r.fl !== "1" || r.rl !== "0") fail(`${tag}: wheels fl=${r.fl} rl=${r.rl}`);
    if (r.alert !== "LP 1,5 bar") fail(`${tag}: alert "${r.alert}"`);
    await push(page, LIVE([2.3, 2.3, 2.2, 2.3]));
    await page.waitForTimeout(150);
    r = await check(page);
    if (r.errs.length) fail(`${tag} ok: ${r.errs.join("; ")}`);
    if (r.fl !== "0" || r.rl !== "0" || r.alert) fail(`${tag}: all OK but fl=${r.fl} rl=${r.rl} "${r.alert}"`);
    if (errors.length) fail(`${tag}: page errors: ${errors.join("; ")}`);
    await ctx.close();
}

/** Toast button and the on / off list, against a small stand-in for the BCM. */
async function warnings(browser, shotDir) {
    const errors = [], posts = [];
    const { ctx, page } = await open(browser, "corsa", errors, 1024, 600, 1, "main");
    const list = [["coolant_hot", "Silnik się przegrzewa", false], ["coolant_warm", "Wysoka temperatura silnika", true],
                  ["coolant_cold", "Silnik się nie dogrzewa", true], ["charging_low", "Słabe ładowanie", true],
                  ["charging_high", "Za wysokie napięcie ładowania", true], ["boost_low", "Za niskie doładowanie", true],
                  ["boost_high", "Za wysokie doładowanie", true], ["rail", "Ciśnienie paliwa poza normą", true]]
        .map(([key, title, can_mute]) => ({ key, title, can_mute, muted: false, active: key === "boost_high" }));
    await ctx.route("**/api/engine/warnings", async (route) => {
        if (route.request().method() === "POST") {
            const body = route.request().postDataJSON();
            posts.push(body);
            list.find((w) => w.key === body.key).muted = body.muted;
        }
        return route.fulfill({ status: 200, contentType: "application/json",
                               body: JSON.stringify({ ok: true, warnings: list }) });
    });
    await page.evaluate(() => App.navigateTo("a5"));
    await page.waitForSelector("#a5c-stage");
    const alert = { severity: "danger", title: "Za wysokie doładowanie: 1,4 zamiast 0,9 bar", desc: "Odpuść gaz. Sprawdź sterowanie turbiną." };
    await push(page, { ...LIVE([2.3, 2.3, 2.2, 2.3]), engine_alerts: [alert, alert],
                       notifications: [{ ...alert, id: "1-1", icon: "speed", ttl: 10, mute_key: "boost_high" },
                                       { ...alert, id: "1-2", icon: "speed", ttl: 10, title: "Silnik się przegrzewa" }] });
    await page.waitForSelector("#bcm-toast-host button");
    await page.waitForTimeout(150);
    const r = await check(page);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, "ostrzezenie_popup.png") });
    if (r.errs.length) fail(`warnings: ${r.errs.join("; ")}`);
    if (await page.locator("#bcm-toast-host button").count() !== 1) fail("only the toast with mute_key has the button");
    await page.click("#bcm-toast-host button");
    await page.waitForFunction(() => !document.querySelector("#bcm-toast-host button"));
    await page.click("#a5c-warnings");
    await page.waitForSelector('[data-ew-key="boost_high"][aria-checked="false"]');
    await page.click('[data-ew-key="rail"]');
    await page.waitForSelector('[data-ew-key="rail"][aria-checked="false"]');
    if (await page.locator('[data-ew-key="coolant_hot"]').count()) fail("coolant_hot has a switch");
    const box = await page.locator("#engine-warnings > div").boundingBox();
    if (box.y < 0 || box.y + box.height > 600) fail(`the list is off the panel: ${JSON.stringify(box)}`);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, "ostrzezenia_lista.png") });
    await page.click('[data-ew-key="boost_high"]');
    await page.waitForSelector('[data-ew-key="boost_high"][aria-checked="true"]');
    await page.click("[data-ew-close]");
    if (await page.locator("#engine-warnings").count()) fail("the list did not close");
    const want = [{ key: "boost_high", muted: true }, { key: "rail", muted: true }, { key: "boost_high", muted: false }];
    if (JSON.stringify(posts) !== JSON.stringify(want)) fail(`posts ${JSON.stringify(posts)}`);
    if (errors.length) fail(`warnings: page errors: ${errors.join("; ")}`);
    await ctx.close();
}

(async () => {
    let browser;
    try {
        browser = await chromium.launch();
    } catch (e) {
        process.stdout.write("SKIP: chromium not available (" + String(e.message).split("\n")[0] + ")\n");
        process.exit(0);
    }
    const shotDir = process.env.A5_SHOT_DIR || "";
    if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
    try {
        await warnings(browser, shotDir);
        for (const theme of Object.keys(PAINT)) {
            for (const [W, H, scale] of [[1024, 600, 1], [1540, 720, 1], [1540, 720, 1.4]]) {
                await run(browser, theme, W, H, scale, shotDir);
            }
        }
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
