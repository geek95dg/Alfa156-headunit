// Headless-Chromium check of the A1 side bars (screens/main.js: fuel left,
// engine temperature right) on the real dashboard at the 7" (1024x600) and
// 10.1" (1540x720) panels, for tests/test_frontend_gestures.py. Needs the `playwright` package
// and its Chromium; without either it prints "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here and the data
// WebSocket is a stub this script pushes payloads through. Checked, in all
// three themes:
//  - both bars are on screen, left / right of the media card, not covering
//    it, the top bar or the nav bar, and tall enough to read (>= 150 px);
//  - no horizontal scroll;
//  - a payload without a source draws grey "brak danych", an empty bar;
//  - real values fill the bar in proportion and refresh in place;
//  - colour by level (themes.css --gauge-*): fuel 60/20/8 % green/amber/red,
//    coolant 45/70/90/103/110 °C blue/cyan/green/amber/red; the amber/red
//    value text is readable (contrast >= 4.5 against the page, which on the
//    light "modern" theme needs its darker text tokens);
//  - critical is not colour-only: the icon pulses at red only, and not at
//    all with prefers-reduced-motion;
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

async function open(browser, theme, errors, W, H) {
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
    await page.evaluate(() => {
        if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
        const s = document.getElementById("bcm-splash-overlay");
        if (s) s.remove();
    });
    await page.waitForSelector("#a1-fuel-gauge");
    return { ctx, page };
}

const push = (page, payload) => page.evaluate((p) => window.__push(p), payload);

async function geometry(page) {
    return page.evaluate(() => {
        const r = (sel) => {
            const e = document.querySelector(sel);
            if (!e) return null;
            const b = e.getBoundingClientRect();
            return { l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height };
        };
        const track = (k) => {
            const f = document.getElementById("a1-" + k + "-fill");
            return f ? { fill: f.getBoundingClientRect().height,
                         track: f.parentElement.getBoundingClientRect().height,
                         color: getComputedStyle(f).backgroundColor } : null;
        };
        const card = document.getElementById("media-title");
        let cardBox = null;
        if (card) {
            let n = card;
            // the column holding the media card + equalizer strip
            while (n && n.parentElement && n.parentElement.tagName !== "MAIN") n = n.parentElement;
            const b = n.getBoundingClientRect();
            cardBox = { l: b.left, r: b.right, t: b.top, b: b.bottom };
        }
        const main = document.querySelector("main.content-area").getBoundingClientRect();
        return {
            fuel: r("#a1-fuel-gauge"), coolant: r("#a1-coolant-gauge"), card: cardBox,
            main: { t: main.top, b: main.bottom },
            scrollW: document.scrollingElement.scrollWidth, vw: window.innerWidth,
            fuelTrack: track("fuel"), coolantTrack: track("coolant"),
            fuelVal: document.getElementById("a1-fuel-val").textContent,
            fuelNote: document.getElementById("a1-fuel-note").textContent,
            coolantVal: document.getElementById("a1-coolant-val").textContent,
            coolantState: document.getElementById("a1-coolant-gauge").getAttribute("data-state"),
        };
    });
}

const RGB = {
    bad: "rgb(239, 68, 68)", warn: "rgb(245, 158, 11)", ok: "rgb(34, 197, 94)",
    warming: "rgb(34, 211, 238)", cold: "rgb(59, 130, 246)",
};

// What the bar looks like now: fill colour, level, icon animation, and the
// contrast of the value text against the first opaque background under it.
async function look(page, kind) {
    return page.evaluate((k) => {
        const lum = (c) => {
            const m = c.match(/[\d.]+/g).map(Number);
            const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * f(m[0]) + 0.7152 * f(m[1]) + 0.0722 * f(m[2]);
        };
        const bgOf = (e) => {
            for (let n = e; n; n = n.parentElement) {
                const c = getComputedStyle(n).backgroundColor;
                const m = c.match(/[\d.]+/g);
                if (m && (m.length < 4 || Number(m[3]) >= 0.99)) return c;
            }
            return "rgb(255, 255, 255)";
        };
        const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
        const val = document.getElementById("a1-" + k + "-val");
        const icon = document.getElementById("a1-" + k + "-icon");
        return {
            fill: getComputedStyle(document.getElementById("a1-" + k + "-fill")).backgroundColor,
            level: document.getElementById("a1-" + k + "-gauge").getAttribute("data-level"),
            anim: getComputedStyle(icon).animationName,
            valContrast: ratio(getComputedStyle(val).color, bgOf(val)),
            iconContrast: ratio(getComputedStyle(icon).color, bgOf(icon)),
            note: document.getElementById("a1-" + k + "-note").textContent,
        };
    }, kind);
}

async function colours(page, tag) {
    // Colours only: no transitions, so the computed colour is the final one.
    await page.addStyleTag({ content: "* { transition: none !important; }" });
    const steps = [
        ["fuel", { source: "sensor", pct: 60, reserve_pct: 12.7, amber_pct: 24.7 }, "ok"],
        ["fuel", { source: "sensor", pct: 20, reserve_pct: 12.7, amber_pct: 24.7 }, "warn"],
        ["fuel", { source: "sensor", pct: 8, reserve_pct: 12.7, amber_pct: 24.7 }, "bad"],
        ["coolant", { source: "sensor", c: 45 }, "cold"],
        ["coolant", { source: "sensor", c: 70 }, "warming"],
        ["coolant", { source: "sensor", c: 90 }, "ok"],
        ["coolant", { source: "sensor", c: 103 }, "warn"],
        ["coolant", { source: "sensor", c: 110 }, "bad"],
        // zones from the payload (config a1_gauges.coolant)
        ["coolant", { source: "sensor", c: 103, zones: { cold: 60, warming: 80, warn: 104, hot: 108 } }, "ok"],
    ];
    for (const [kind, g, level] of steps) {
        await push(page, { a1_gauges: { [kind]: g } });
        await page.waitForTimeout(60);
        const l = await look(page, kind);
        const what = `${tag}: ${kind} ${JSON.stringify(g)}`;
        if (l.level !== level) fail(`${what}: level ${l.level}, want ${level}`);
        if (l.fill !== RGB[level]) fail(`${what}: fill ${l.fill}, want ${RGB[level]}`);
        if (level === "warn" || level === "bad") {
            if (l.valContrast < 4.5) fail(`${what}: value text contrast ${l.valContrast.toFixed(2)}`);
        }
        if (l.iconContrast < 3) fail(`${what}: icon contrast ${l.iconContrast.toFixed(2)}`);
        const want = level === "bad" ? "a1-gauge-pulse" : "none";
        if (l.anim !== want) fail(`${what}: icon animation ${l.anim}, want ${want}`);
        if (kind === "coolant" && level === "bad" && !l.note.startsWith("przegrzanie!")) fail(`${what}: note ${l.note}`);
        if (kind === "fuel" && level === "bad" && !l.note.startsWith("rezerwa")) fail(`${what}: note ${l.note}`);
    }
    // The ticks follow the payload zones (warn 104 °C → 71.1 % of 40–130).
    const tick = await page.evaluate(() => document.getElementById("a1-coolant-tick-warn").style.bottom);
    if (tick !== "71.1%") fail(`${tag}: warn tick at ${tick}`);
    // Reduced motion: red stays red, but nothing pulses.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await push(page, { a1_gauges: { coolant: { source: "sensor", c: 112 } } });
    await page.waitForTimeout(60);
    const l = await look(page, "coolant");
    if (l.level !== "bad" || l.anim !== "none") fail(`${tag}: reduced motion ${l.level} ${l.anim}`);
    await page.emulateMedia({ reducedMotion: null });
}

async function run(browser, theme, shotDir, W, H) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, errors, W, H);
    const tag = `${theme} ${W}x${H}`;

    // Old-style payload: fuel_level 50 default, no a1_gauges → no data.
    await push(page, { fuel_level: 50, coolant_temp: 0 });
    await page.waitForTimeout(150);
    let g = await geometry(page);
    if (g.fuelVal !== "—" || g.fuelNote !== "brak danych") fail(`${tag}: no source shows ${g.fuelVal} / ${g.fuelNote}`);
    if (g.fuelTrack.fill > 1) fail(`${tag}: empty bar is filled (${g.fuelTrack.fill}px)`);
    if (g.scrollW > g.vw) fail(`${tag}: horizontal scroll ${g.scrollW} > ${g.vw}`);
    for (const k of ["fuel", "coolant"]) {
        const b = g[k];
        if (!b) fail(`${tag}: ${k} bar missing`);
        if (b.l < 0 || b.r > g.vw) fail(`${tag}: ${k} bar off screen ${JSON.stringify(b)}`);
        if (b.t < g.main.t - 1 || b.b > g.main.b + 1) fail(`${tag}: ${k} bar outside content area`);
        if (g[k + "Track"].track < 150) fail(`${tag}: ${k} track only ${g[k + "Track"].track}px`);
    }
    if (!g.card) fail(`${tag}: media card not found`);
    if (g.fuel.r > g.card.l + 0.5) fail(`${tag}: fuel bar overlaps card (${g.fuel.r} > ${g.card.l})`);
    if (g.coolant.l < g.card.r - 0.5) fail(`${tag}: coolant bar overlaps card (${g.coolant.l} < ${g.card.r})`);
    if (g.card.r - g.card.l < 560) fail(`${tag}: media card shrank to ${g.card.r - g.card.l}px`);

    await push(page, { a1_gauges: { fuel: { source: "sensor", pct: 50 },
                                    coolant: { source: "sensor", c: 85 } } });
    await page.waitForTimeout(900);              // CSS transition .6 s
    g = await geometry(page);
    const ratio = g.fuelTrack.fill / g.fuelTrack.track;
    if (Math.abs(ratio - 0.5) > 0.04) fail(`${tag}: fuel 50% fills ${ratio.toFixed(2)}`);
    if (g.fuelVal !== "50%") fail(`${tag}: fuel text ${g.fuelVal}`);
    const cr = g.coolantTrack.fill / g.coolantTrack.track;
    if (Math.abs(cr - 0.5) > 0.04) fail(`${tag}: 85 °C fills ${cr.toFixed(2)}`);
    if (g.coolantVal !== "85°" || g.coolantState !== "ok") fail(`${tag}: coolant ${g.coolantVal} ${g.coolantState}`);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_${theme}_${W}.png`) });

    await push(page, { a1_gauges: { fuel: { source: "estimate", pct: 12, litres: 7, reserve_pct: 12.7 },
                                    coolant: { source: "sensor", c: 108 } } });
    await page.waitForTimeout(900);
    g = await geometry(page);
    if (g.fuelNote !== "rezerwa · szac. 7 l") fail(`${tag}: estimate note ${g.fuelNote}`);
    const tickBottom = await page.evaluate(() => document.getElementById("a1-fuel-tick").style.bottom);
    if (tickBottom !== "12.7%") fail(`${tag}: reserve tick at ${tickBottom}`);
    if (g.fuelTrack.color !== "rgb(239, 68, 68)") fail(`${tag}: low fuel colour ${g.fuelTrack.color}`);
    if (g.coolantState !== "hot" || g.coolantTrack.color !== "rgb(239, 68, 68)") fail(`${tag}: hot coolant`);
    if (g.scrollW > g.vw) fail(`${tag}: horizontal scroll ${g.scrollW} > ${g.vw}`);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_${theme}_${W}_warn.png`) });

    // No layout shift from the note: the gauge-tap source (the usual one in
    // the car) at 90 °C ("wskaźnik · przybl.") and overheating at 110 °C
    // leave both tracks the same height, equal to each other, and no note
    // is cut off by its fixed two-line box.
    const trackHeights = [];
    for (const c of [90, 110]) {
        await push(page, { a1_gauges: { fuel: { source: "estimate", pct: 12, litres: 7, reserve_pct: 12.7 },
                                        coolant: { source: "gauge", c, approx: true } } });
        await page.waitForTimeout(100);
        g = await geometry(page);
        trackHeights.push(g.coolantTrack.track, g.fuelTrack.track);
        const clipped = await page.evaluate(() => ["fuel", "coolant"].filter((k) => {
            const n = document.getElementById("a1-" + k + "-note");
            return n.scrollHeight > n.clientHeight + 1;
        }));
        if (clipped.length) fail(`${tag}: note cut off at ${c} °C: ${clipped.join(", ")}`);
    }
    if (g.coolantState !== "hot") fail(`${tag}: gauge 110 °C state ${g.coolantState}`);
    if (Math.max(...trackHeights) - Math.min(...trackHeights) > 0.5) {
        fail(`${tag}: track heights move with the note: ${trackHeights.join(", ")}`);
    }

    await colours(page, tag);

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
    const shotDir = process.env.A1_SHOT_DIR || "";
    try {
        for (const [w, h] of [[1024, 600], [1540, 720]]) {
            for (const theme of ["heritage", "modern", "autodelta"]) await run(browser, theme, shotDir, w, h);
        }
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
