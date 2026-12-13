// Headless-Chromium check of the screen detection on the dashboard side
// (app.js reportViewport / applyDisplayInfo / hasKnobPanel, Settings →
// "Ekran" displayCardHtml / setDisplayProfile, the Audio knob hint) at both
// screens the car can have: the 7" 1024x600 and the 10.1" 1540x720. For
// tests/test_frontend_gestures.py. Needs the `playwright` package and its
// Chromium; without either it prints "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here (the server's
// answers follow src/core/display_profile.py for the reported size) and the
// data WebSocket is a stub. For each size:
//  - the kiosk reports its viewport once, before /api/config, with the
//    window's own size;
//  - the "Ekran" card shows the size and the profile, fits the width, its
//    buttons are >= 44 px, on screen and not covered once scrolled in;
//  - the profile the server detected is the pressed button ("Automatycznie");
//  - a tap on 10,1" posts {profile:"10",reset:false} once and applies the
//    new interface scale (1.1); "Przywróć domyślne" posts reset:true;
//  - the Audio hint names the steering-wheel buttons without the knob panel
//    and the knob once the live data says the panel is there;
//  - no page errors.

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
    ".woff": "font/woff", ".mp4": "video/mp4",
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

/** What /api/display answers for a screen (src/core/display_profile.py). */
function displayFor(w, h, setting) {
    const wide = w / h >= 1.95;
    const seven = Math.abs(w - 1024) <= 32 && Math.abs(h - 600) <= 32;
    let profile = wide ? "10" : (seven ? "7" : "custom");
    let width = w, height = h, source = "kiosk";
    if (setting === "10" && profile !== "10") { profile = "10"; width = 1540; height = 720; source = "profile"; }
    if (setting === "7" && profile !== "7") { profile = "7"; width = 1024; height = 600; source = "profile"; }
    return {
        setting: setting, profile: profile, width: width, height: height, source: source,
        detected: { width: w, height: h, source: "kiosk" }, explicit: false,
        ui_scale: profile === "10" ? 1.1 : 1.0, ui_scale_auto: true,
        knob_panel: false, knob_panel_setting: "auto", knob_panel_reason: "not_seen",
    };
}

const SIZES = [[1024, 600, "7\""], [1540, 720, "10,1\""]];

async function open(browser, W, H, log, errors) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H }, hasTouch: true });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await ctx.route("**/*", async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        if (url.origin !== ORIGIN) return route.abort();
        const p = url.pathname;
        const json = (obj, status) => route.fulfill({ status: status || 200,
                                                      contentType: "application/json",
                                                      body: JSON.stringify(obj) });
        if (p === "/api/display/viewport" && req.method() === "POST") {
            const body = JSON.parse(req.postData() || "{}");
            log.push(["viewport", body]);
            return json({ ok: true, display: displayFor(body.width, body.height, "auto") });
        }
        if (p === "/api/display" && req.method() === "POST") {
            const body = JSON.parse(req.postData() || "{}");
            log.push(["display", body]);
            return json({ ok: true, persisted: true, removed: [],
                          aa_settings: { fit: "widescreen", resolution: "720p", dpi: 160 },
                          display: displayFor(W, H, body.profile) });
        }
        if (p === "/api/config" && req.method() === "GET") {
            log.push(["config"]);
            const d = displayFor(W, H, "auto");
            return json({ ui_scale: d.ui_scale, display: d });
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
    await page.evaluate(() => {
        if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
        const s = document.getElementById("bcm-splash-overlay");
        if (s) s.remove();
    });
    return { ctx, page };
}

async function measure(page, W, H) {
    await page.evaluate(() => document.querySelector("[data-display-card]")
        .scrollIntoView({ block: "center" }));
    await page.waitForTimeout(150);
    return page.evaluate(([W, H]) => {
        const card = document.querySelector("[data-display-card]");
        const r = card.getBoundingClientRect();
        const buttons = [...card.querySelectorAll("button")].map((b) => {
            const e = b.getBoundingClientRect();
            const hit = document.elementFromPoint(e.left + e.width / 2, e.top + e.height / 2);
            return { name: b.textContent.trim(), w: e.width, h: e.height,
                     on: e.left >= 0 && e.right <= W && e.top >= 0 && e.bottom <= H,
                     hit: !!hit && (hit === b || b.contains(hit)),
                     pressed: b.getAttribute("aria-pressed") };
        });
        return {
            l: r.left, r: r.right, sw: card.scrollWidth, cw: card.clientWidth,
            page: document.documentElement.scrollWidth,
            line: (card.querySelector("[data-display-line]") || {}).textContent || "",
            knob: (card.querySelector("[data-display-knob]") || {}).textContent || "",
            buttons,
        };
    }, [W, H]);
}

async function tap(page, selector) {
    const b = await page.evaluate((sel) => {
        const el = document.querySelector(sel);
        el.scrollIntoView({ block: "center" });
        const r = el.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    }, selector);
    await page.touchscreen.tap(b.x, b.y);
    await page.waitForTimeout(400);
}

async function run(browser, [W, H, label]) {
    const tag = `${W}x${H}`;
    const log = [];
    const errors = [];
    const { ctx, page } = await open(browser, W, H, log, errors);

    const views = log.filter((e) => e[0] === "viewport");
    if (views.length !== 1) fail(`${tag}: viewport reported ${views.length}x`);
    const v = views[0][1];
    if (v.width !== W || v.height !== H || v.dpr !== 1) fail(`${tag}: reported ${JSON.stringify(v)}`);
    const firstConfig = log.findIndex((e) => e[0] === "config");
    if (firstConfig >= 0 && firstConfig < log.indexOf(views[0])) fail(`${tag}: config before the report`);
    const scale0 = await page.evaluate(() => App.getUiScale());
    const want0 = H >= 720 ? 1.1 : 1.0;
    if (Math.abs(scale0 - want0) > 0.001) fail(`${tag}: ui scale ${scale0}, want ${want0}`);

    await page.evaluate(() => App.navigateTo("settings"));
    await page.waitForSelector("[data-display-card]");
    const m = await measure(page, W, H);
    const wantLine = `${W}×${H} (${label})`;
    if (!m.line.startsWith(wantLine)) fail(`${tag}: line "${m.line}", want "${wantLine}…"`);
    if (!/wykryto automatycznie/.test(m.line)) fail(`${tag}: source missing in "${m.line}"`);
    if (!/brak/.test(m.knob)) fail(`${tag}: knob line "${m.knob}"`);
    if (m.l < 0 || m.r > W || m.page > W) fail(`${tag}: card does not fit ${JSON.stringify(m)}`);
    if (m.sw > m.cw) fail(`${tag}: card overflows (${m.sw} > ${m.cw})`);
    if (m.buttons.length !== 4) fail(`${tag}: ${m.buttons.length} buttons`);
    for (const b of m.buttons) {
        if (b.w < 44 || b.h < 44) fail(`${tag}: button "${b.name}" ${b.w}x${b.h} < 44`);
        if (!b.on || !b.hit) fail(`${tag}: button "${b.name}" off screen or covered`);
    }
    const pressed = m.buttons.filter((b) => b.pressed === "true").map((b) => b.name);
    if (JSON.stringify(pressed) !== JSON.stringify(["Automatycznie"])) fail(`${tag}: pressed ${pressed}`);

    await tap(page, '[data-display-profile="10"]');
    await page.waitForSelector('[data-display-profile="10"][aria-pressed="true"]', { timeout: 3000 });
    const scale1 = await page.evaluate(() => App.getUiScale());
    if (Math.abs(scale1 - 1.1) > 0.001) fail(`${tag}: ui scale after 10,1" ${scale1}`);
    const line1 = await page.evaluate(() => document.querySelector("[data-display-line]").textContent);
    if (!line1.startsWith("1540×720 (10,1\")")) fail(`${tag}: line after 10,1" "${line1}"`);
    await tap(page, "[data-display-reset]");
    const posts = log.filter((e) => e[0] === "display").map((e) => e[1]);
    const want = [{ profile: "10", reset: false }, { profile: "10", reset: true }];
    if (JSON.stringify(posts) !== JSON.stringify(want)) fail(`${tag}: posted ${JSON.stringify(posts)}`);

    // Audio: the hint follows the knob panel.
    await page.evaluate(() => App.navigateTo("audio"));
    await page.waitForSelector("[data-knob-hint]");
    const hint = () => page.evaluate(() => document.querySelector("[data-knob-hint]").textContent);
    if (!/kierownicy/.test(await hint())) fail(`${tag}: hint without the panel "${await hint()}"`);
    await page.evaluate(() => window.__push({ knob_panel: true }));
    await page.waitForTimeout(200);
    if (!/pokrętłem/.test(await hint())) fail(`${tag}: hint with the panel "${await hint()}"`);
    await page.evaluate(() => window.__push({ knob_panel: false }));
    await page.waitForTimeout(200);
    if (!/kierownicy/.test(await hint())) fail(`${tag}: hint after the panel went "${await hint()}"`);

    if (errors.length) fail(`${tag}: page errors: ${errors.join("; ")}`);
    await ctx.close();
}

(async () => {
    let browser;
    try {
        browser = await chromium.launch();
    } catch (e) {
        process.stdout.write(`SKIP: chromium not available (${String(e.message).split("\n")[0]})\n`);
        process.exit(0);
    }
    try {
        for (const size of SIZES) await run(browser, size);
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
