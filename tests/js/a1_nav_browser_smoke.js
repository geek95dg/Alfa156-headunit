// Headless-Chromium check of A1 "Nawigacja" (screens/a1_nav.js: the "Muzyka"
// layout with the next Android Auto maneuver in place of the cover), for
// tests/test_frontend_gestures.py. Needs `playwright` and its Chromium;
// without either it prints "SKIP: <reason>" and exits 0. Nothing leaves the
// process. The three base palettes at 1024x600 (1.0 / 1.15) and 1540x720
// (1.1 / 1.4):
//  - no guidance: the cover, no panel; guidance: the panel in exactly the
//    cover's box; guidance over: the cover again, all without a re-render;
//  - every text inside the panel, >= 13 px, contrast >= 4.5:1, the arrow
//    still at least 90 px high with a two-line street name;
//  - a hostile street name stays text; the panel opens A2; no page errors.
// Screenshots go to $A1_SHOT_DIR (if set).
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

async function open(browser, theme, layout, errors, W, H, scale, sel) {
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
            return json({ theme, a1_layout: layout, language: "pl", speed_unit: "km/h", temp_unit: "C" });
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

const DATA = {
    a1_gauges: {
        fuel: { source: "sensor", pct: 62, litres: 39.1, reserve_pct: 12.7, amber_pct: 24.7, range_km: 630 },
        coolant: { source: "sensor", c: 88 },
    },
    fuel_log: { enabled: true, running: true, count: 12, avg_l100_effective: 6.2 },
    live: { battery_v: { v: 14.1, src: "batt" } },
    ext_temp: 2, trip_distance: 47.3, trip_time: "00:58:10",
    weather_forecast: [{ day: "Today", high: 4, low: -1, icon: "13d" }, { day: "Tuesday", high: 6, low: 1, icon: "10d" }],
    weather_alerts: [{ kind: "icing", severity: "warn", title: "Gołoledź od 22:00", text: "", where: "", valid_until: 9e9 }],
    phone_status: { available: true, battery_pct: 78, signal_pct: 100, operator: "Op", registration: "home", roaming: false, source: "ofono" },
    bt_media_title: "Nocna Autostrada", bt_media_artist: "Zespół Testowy", bt_media_playing: true,
    bt_media_position: 84000, bt_media_duration: 222000,
};

const NAV = { street: "al. Grunwaldzka", maneuver: "turn", side: "right", exit: 0, m: 347, s: 28, rerouting: false };
const LONG = { street: "Rondo Żołnierzy Armii Krajowej Obwodu Świętokrzyskiego im. gen. Kowalskiego 12345",
               maneuver: "roundabout", side: "right", exit: 3, m: 12400, s: 4000, rerouting: false };
const EVIL = { ...NAV, street: '<img src=x onerror="window.__pwned=1">', maneuver: "fork", side: "left" };

async function check(page) {
    return page.evaluate(() => {
        const lum = (c) => {
            const m = c.match(/[\d.]+/g).map(Number);
            const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * f(m[0]) + 0.7152 * f(m[1]) + 0.0722 * f(m[2]);
        };
        const main = document.querySelector("main.a1u");
        const panel = document.getElementById("a1n-panel");
        const cover = main.querySelector(".a1u-cover");
        const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); };
        const out = { errs: [], panel: box(panel), cover: box(cover), info: box(main.querySelector(".a1u-info")),
                      arrow: box(document.getElementById("a1n-arrow")) };
        out.texts = ["label", "val", "unit", "time", "street"].map((k) => document.getElementById("a1n-" + k).textContent);
        out.imgs = panel.querySelectorAll("img").length;
        if (main.scrollHeight > main.clientHeight + 1) out.errs.push("main scrolls");
        if (!out.panel[2]) return out;
        const pb = panel.getBoundingClientRect();
        const bg = lum(getComputedStyle(panel).backgroundColor);
        for (const e of panel.querySelectorAll("div, span, small")) {
            if (e.children.length || !e.textContent.trim()) continue;
            const cs = getComputedStyle(e), r = e.getBoundingClientRect();
            if (r.left < pb.left || r.right > pb.right || r.top < pb.top || r.bottom > pb.bottom) out.errs.push(`${e.id} sticks out`);
            if (parseFloat(cs.fontSize) < 13) out.errs.push(`${e.id} ${cs.fontSize}`);
            const fg = lum(cs.color);
            const cr = (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
            if (cr < 4.5) out.errs.push(`${e.id} contrast ${cr.toFixed(2)}`);
        }
        // The distance row is nowrap: its parts must not run into each other.
        const u = document.getElementById("a1n-unit").getBoundingClientRect();
        const t = document.getElementById("a1n-time").getBoundingClientRect();
        if (t.width && t.left < u.right) out.errs.push("time overlaps the distance");
        return out;
    });
}

async function run(browser, theme, W, H, scale, shotDir) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, "nav", errors, W, H, scale, "main.a1u");
    const tag = `${theme} ${W}x${H} @${scale}`;
    const same = (a, b) => a.every((v, i) => Math.abs(v - b[i]) <= 1);
    const step = async (name, nav) => {
        await push(page, { ...DATA, nav });
        await page.waitForTimeout(80);
        const r = await check(page);
        if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_nav_${theme}_${W}x${H}_${scale}_${name}.png`) });
        if (r.errs.length) fail(`${tag} ${name}: ${r.errs.join("; ")}`);
        return r;
    };
    const idle = await step("idle", null);
    if (idle.panel[2] || !idle.cover[2]) fail(`${tag}: idle shows ${JSON.stringify(idle)}`);

    let r = await step("turn", NAV);
    if (r.cover[2] || !same(r.panel, idle.cover) || !same(r.info, idle.info)) {
        fail(`${tag}: panel ${r.panel} is not in the cover's place ${idle.cover}`);
    }
    if (r.texts.join("|") !== "W prawo|350|m|28 s|al. Grunwaldzka") fail(`${tag}: ${r.texts}`);

    r = await step("long", LONG);
    if (!same(r.panel, idle.cover)) fail(`${tag}: a long name resized the panel`);
    if (r.arrow[3] < 90) fail(`${tag}: arrow only ${r.arrow[3]} px high`);

    r = await step("evil", EVIL);
    if (r.imgs || await page.evaluate(() => window.__pwned)) fail(`${tag}: street name became markup`);

    r = await step("over", null);
    if (r.panel[2] || !same(r.cover, idle.cover)) fail(`${tag}: cover did not return`);

    await push(page, { ...DATA, nav: NAV });
    await page.click("#a1n-panel");
    await page.waitForTimeout(80);
    const scr = await page.evaluate(() => App.getCurrentScreen());
    if (scr !== "a2") fail(`${tag}: panel opened ${scr}`);
    if (errors.length) fail(`${tag}: page errors: ${errors.join("; ")}`);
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
    const shotDir = process.env.A1_SHOT_DIR || "";
    if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
    try {
        for (const [W, H, scale] of [[1024, 600, 1], [1024, 600, 1.15], [1540, 720, 1.1], [1540, 720, 1.4]]) {
            for (const theme of ["heritage", "modern", "autodelta"]) {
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
