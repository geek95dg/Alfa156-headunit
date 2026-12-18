// Headless-Chromium check of the A3 trip history tabs ("Dzień" /
// "Najczęstsze", screens/trip.js → /api/trips/day and /api/trips/frequent,
// src/trip/trip_history.py) for tests/test_frontend_gestures.py. Needs the
// `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0.
//
// Checked at the 7" 1024x600 panel (ui_scale 1.0) and the 10.1" 1540x720
// (ui_scale 1.0 and 1.4), in all three themes:
//  - the three tabs are on screen, not covered, touch-sized, and the
//    refuel panel is the default;
//  - "Dzień" asks for today (no ?date=), shows the day's rows with place
//    names, the totals and "≈" on the estimated fuel, all inside the panel
//    (no sideways scroll, nothing outside the content area);
//  - ‹ asks for the server's prev_date (strict YYYY-MM-DD), "Dziś" comes
//    back without a date, a disabled › does nothing;
//  - "Najczęstsze" shows the routes with their counts;
//  - an unknown place label / markup from the server is never rendered as
//    HTML ("—" instead), and module-off (503 not_running) says so;
//  - the chosen tab survives a screen change (localStorage).
// Nothing leaves the process: every request is answered here.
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
}

function iso(d) {
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

const NOW = new Date();
const TODAY = iso(NOW);
const YDAY = iso(new Date(NOW.getFullYear(), NOW.getMonth(), NOW.getDate() - 1));
const T0 = new Date(NOW.getFullYear(), NOW.getMonth(), NOW.getDate(), 7, 30).getTime() / 1000;

function dayReply(date) {
    const today = date === TODAY;
    const trips = today ? [
        { start_ts: T0, end_ts: T0 + 1200, drive_s: 1200, distance_km: 5.0, from: "home", to: "A",
          gps: true, ongoing: false, segments: 1, fuel_l: 0.31, l100: 6.2, fuel_source: "interval" },
        { start_ts: T0 + 30600, end_ts: T0 + 32100, drive_s: 1500, distance_km: 5.4, from: "A",
          to: "<img src=x onerror=window.__xss=1>", gps: true, ongoing: false, segments: 2,
          fuel_l: 0.33, l100: 6.2, fuel_source: "interval" },
        { start_ts: T0 + 36000, end_ts: T0 + 36600, drive_s: 600, distance_km: 3.1, from: null,
          to: null, gps: false, ongoing: false, segments: 1, fuel_l: null, l100: null, fuel_source: null },
        { start_ts: T0 + 40000, end_ts: T0 + 40300, drive_s: 300, distance_km: 2.2, from: "home",
          to: "B", gps: true, ongoing: true, segments: 1, fuel_l: 0.14, l100: 6.2, fuel_source: "interval" },
    ] : [
        { start_ts: T0 - 86400, end_ts: T0 - 85000, drive_s: 1400, distance_km: 41.5,
          from: "B", to: "home", gps: true, ongoing: false, segments: 3, fuel_l: 2.6, l100: 6.3,
          fuel_source: "avg", from_addr: "Długa 5, Kraków", to_addr: "Domowa 1, Kraków" },
        // place visited once: only the address (trip_history.addresses), escaped
        { start_ts: T0 - 80000, end_ts: T0 - 79000, drive_s: 1000, distance_km: 7.0,
          from: null, to: "B", from_addr: "<b onmouseover=window.__xss=1>Rynek</b>", to_addr: "Długa 5, Kraków",
          gps: true, ongoing: false, segments: 1, fuel_l: null, l100: null, fuel_source: null },
    ];
    return {
        ok: true, date, today: TODAY,
        prev_date: today ? YDAY : null,
        next_date: today ? null : TODAY,
        trips,
        totals: today
            ? { trips: 4, distance_km: 15.7, drive_s: 3600, fuel_l: null, l100: null,
                fuel_source: null, fuel_estimated: true }
            : { trips: 1, distance_km: 41.5, drive_s: 1400, fuel_l: 2.6, l100: 6.3,
                fuel_source: "avg", fuel_estimated: true },
    };
}

const FREQ = {
    ok: true, days: 180, journeys: 64, no_gps: 3, loops: 2, places: 4, fuel_estimated: true,
    routes: [
        { from: "home", to: "A", count: 23, avg_km: 5.1, avg_drive_s: 1260, avg_l100: 6.4,
          fuel_source: "interval", usual_departure_min: 450, last_ts: T0 },
        { from: "A", to: "home", count: 21, avg_km: 5.4, avg_drive_s: 1620, avg_l100: 6.6,
          fuel_source: "interval", usual_departure_min: 965, last_ts: T0 },
        { from: "home", to: "javascript:alert(1)", count: 4, avg_km: 41.0, avg_drive_s: 2900,
          avg_l100: null, fuel_source: null, usual_departure_min: 600, last_ts: T0 },
    ],
};

async function open(browser, W, H, scale, seen, mode) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H } });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await ctx.route("**/*", async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        if (url.origin !== ORIGIN) return route.abort();
        const p = url.pathname;
        const json = (obj, status) => route.fulfill({ status: status || 200,
                                                      contentType: "application/json",
                                                      body: JSON.stringify(obj) });
        if (p === "/api/trips/day" || p === "/api/trips/frequent") {
            seen.push(p + url.search);
            if (mode === "off") return json({ ok: false, error: "not_running" }, 503);
            if (p === "/api/trips/frequent") return json(FREQ);
            const date = url.searchParams.get("date") || TODAY;
            if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(date)) return json({ ok: false, error: "bad_date" }, 400);
            return json(dayReply(date));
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
        try { localStorage.removeItem("bcm.tripTab"); } catch (e) {}
    }, scale);
    return { ctx, page, errors };
}

async function tap(page, sel, W, H) {
    const b = await page.evaluate((s) => {
        const el = document.querySelector(s);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        const x = r.left + r.width / 2;
        const y = r.top + r.height / 2;
        const hit = document.elementFromPoint(x, y);
        return { x, y, l: r.left, r: r.right, t: r.top, b: r.bottom, h: r.height,
                 hit: !!hit && (hit === el || el.contains(hit)) };
    }, sel);
    if (!b) fail(`no element ${sel}`);
    if (!(b.l >= 0 && b.r <= W && b.t >= 0 && b.b <= H)) fail(`${sel} off screen ${JSON.stringify(b)}`);
    if (!b.hit) fail(`${sel} covered`);
    await page.mouse.click(b.x, b.y);
    await page.waitForTimeout(80);
    return b;
}

/** The trips panel and everything in it inside the content area, no
 *  sideways overflow in any row. */
async function layout(page) {
    return page.evaluate(() => {
        const panel = document.querySelector("[data-trips-panel]");
        const main = document.querySelector("main.content-area") || document.querySelector("main");
        const pr = panel.getBoundingClientRect();
        const mr = main.getBoundingClientRect();
        const wide = [...panel.querySelectorAll("[data-trips-row], [data-trips-route], [data-trips-day]")]
            .filter((el) => el.scrollWidth > el.clientWidth + 1).length;
        return { panel: { l: pr.left, r: pr.right, t: pr.top, b: pr.bottom, h: pr.height },
                 main: { l: mr.left, r: mr.right, t: mr.top, b: mr.bottom },
                 wide, pageW: document.documentElement.scrollWidth,
                 text: panel.innerText, imgs: panel.querySelectorAll("img").length,
                 xss: window.__xss === 1 };
    });
}

function checkLayout(tag, g, W) {
    if (g.pageW > W) fail(`${tag}: page scrolls sideways (${g.pageW})`);
    if (g.panel.h < 120) fail(`${tag}: panel too small ${JSON.stringify(g.panel)}`);
    if (g.panel.l < g.main.l - 1 || g.panel.r > g.main.r + 1 || g.panel.b > g.main.b + 1 || g.panel.t < g.main.t - 1) {
        fail(`${tag}: panel outside the content area ${JSON.stringify(g)}`);
    }
    if (g.wide) fail(`${tag}: ${g.wide} row(s) overflow sideways`);
    if (g.imgs || g.xss) fail(`${tag}: server text rendered as HTML`);
}

async function run(browser, W, H, scale, theme) {
    const tag = `${W}x${H} ${theme} ui_scale ${scale}`;
    const seen = [];
    const { ctx, page, errors } = await open(browser, W, H, scale, seen, "ok");
    await page.evaluate((t) => App.setTheme(t), theme);
    await page.evaluate(() => App.navigateTo("a3"));
    await page.waitForSelector("[data-trip-tabs]");
    // Default: the refuel panel, no history request.
    const def = await page.evaluate(() => ({
        fuel: getComputedStyle(document.querySelector("[data-fuel-panel]")).display,
        trips: getComputedStyle(document.querySelector("[data-trips-panel]")).display,
    }));
    if (def.fuel === "none" || def.trips !== "none" || seen.length) fail(`${tag}: default ${JSON.stringify(def)} ${seen}`);
    for (const id of ["fuel", "day", "frequent"]) {
        const b = await page.evaluate((s) => {
            const r = document.querySelector(`[data-trip-tab="${s}"]`).getBoundingClientRect();
            return { h: r.height, r: r.right };
        }, id);
        if (b.h < 30 || b.r > W) fail(`${tag}: tab ${id} ${JSON.stringify(b)}`);
    }

    // Day view.
    await tap(page, '[data-trip-tab="day"]', W, H);
    await page.waitForSelector('[data-trips-row="3"]');
    if (seen[0] !== "/api/trips/day") fail(`${tag}: first request ${seen[0]}`);
    let g = await layout(page);
    checkLayout(`${tag} day`, g, W);
    for (const want of ["Dziś", "Dom → Miejsce A", "Miejsce A → —", "bez GPS", "w trakcie",
                        "≈6.2 l/100", "15.7", "1 h 00 min", "07:30–07:50"]) {
        if (!g.text.includes(want)) fail(`${tag}: day view lacks ${JSON.stringify(want)}:\n${g.text}`);
    }
    // ‹ → the server's prev_date; then "Dziś" back without a date.
    await tap(page, '[data-trips-day] button[aria-label="Poprzedni dzień z przejazdami"]', W, H);
    await page.waitForFunction(() => /Wczoraj/.test(
        (document.querySelector("[data-trips-day-label]") || {}).textContent || ""));
    if (seen[seen.length - 1] !== `/api/trips/day?date=${encodeURIComponent(YDAY)}`) fail(`${tag}: prev asked ${seen}`);
    g = await layout(page);
    checkLayout(`${tag} yesterday`, g, W);
    if (!g.text.includes("≈2.6") || !g.text.includes("B · Długa 5, Kraków → Dom")) fail(`${tag}: yesterday:\n${g.text}`);
    if (!g.text.includes("<b onmouseover=window.__xss=1>Rynek</b> → B · Długa 5, Kraków")) fail(`${tag}: address as text:\n${g.text}`);
    const n = seen.length;
    await tap(page, '[data-trip-day="today"]', W, H);
    await page.waitForFunction(() => document.querySelectorAll("[data-trips-row]").length === 4);
    if (seen[n] !== "/api/trips/day") fail(`${tag}: "Dziś" asked ${seen[n]}`);
    const nextDisabled = await page.evaluate(() =>
        document.querySelector('[data-trips-day] button[aria-label="Następny dzień z przejazdami"]').disabled);
    if (!nextDisabled) fail(`${tag}: › enabled on today`);

    // Frequent routes.
    await tap(page, '[data-trip-tab="frequent"]', W, H);
    await page.waitForSelector('[data-trips-route="2"]');
    g = await layout(page);
    checkLayout(`${tag} frequent`, g, W);
    for (const want of ["Dom → Miejsce A", "×23", "Miejsce A → Dom", "×21", "Dom → —",
                        "zwykle 07:30", "≈6.4 l/100", "pominięte bez GPS: 3", "180"]) {
        if (!g.text.includes(want)) fail(`${tag}: frequent lacks ${JSON.stringify(want)}:\n${g.text}`);
    }

    // The tab survives leaving the screen.
    await page.evaluate(() => App.navigateTo("a1"));
    await page.evaluate(() => App.navigateTo("a3"));
    await page.waitForSelector('[data-trips-route="0"]');
    const pressed = await page.evaluate(() =>
        document.querySelector('[data-trip-tab="frequent"]').getAttribute("aria-pressed"));
    if (pressed !== "true") fail(`${tag}: tab not kept`);
    // Back to the refuel panel.
    await tap(page, '[data-trip-tab="fuel"]', W, H);
    const back = await page.evaluate(() => getComputedStyle(document.querySelector("[data-fuel-panel]")).display);
    if (back === "none") fail(`${tag}: refuel panel not back`);
    if (errors.length) fail(`${tag}: page errors: ${errors.join("; ")}`);
    if (process.env.BCM_SHOTS) {
        await tap(page, '[data-trip-tab="day"]', W, H);
        await page.waitForSelector('[data-trips-row="3"]');
        await page.screenshot({ path: path.join(process.env.BCM_SHOTS, `trip_day_${W}x${H}_${theme}_${scale}.png`) });
        await tap(page, '[data-trip-tab="frequent"]', W, H);
        await page.waitForSelector('[data-trips-route="2"]');
        await page.screenshot({ path: path.join(process.env.BCM_SHOTS, `trip_freq_${W}x${H}_${theme}_${scale}.png`) });
    }
    await ctx.close();
}

async function runOff(browser) {
    const seen = [];
    const { ctx, page, errors } = await open(browser, 1024, 600, 1, seen, "off");
    await page.evaluate(() => App.navigateTo("a3"));
    await tap(page, '[data-trip-tab="day"]', 1024, 600);
    await page.waitForSelector('[data-trips-state="off"]');
    const text = await page.evaluate(() => document.querySelector("[data-trips-panel]").innerText);
    if (!/tracking/.test(text)) fail(`module off: ${text}`);
    if (errors.length) fail(`module off: page errors: ${errors.join("; ")}`);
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
        for (const theme of ["heritage", "modern", "autodelta"]) {
            await run(browser, 1024, 600, 1, theme);
            await run(browser, 1540, 720, 1, theme);
        }
        await run(browser, 1540, 720, 1.4, "heritage");
        await run(browser, 1024, 600, 1.2, "autodelta");
        await runOff(browser);
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
