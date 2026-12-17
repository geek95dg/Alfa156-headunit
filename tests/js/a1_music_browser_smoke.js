// Headless-Chromium check of A1 "Muzyka" (screens/a1_music.js,
// docs/design/a1/PROPOZYCJE.md koncepcja 2: big cover + vitals strip) on
// the real dashboard, for tests/test_frontend_gestures.py. Needs the
// `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0. Nothing leaves the process (requests are
// answered here, the data WebSocket is a stub). Corsa (its "auto" layout)
// and the three base themes with Settings → "Układ A1" = music, at
// 1024x600 (scale 1.0 / 1.15) and 1540x720 (1.1 / 1.4):
//  - no scroll; cover, info and strip inside main and not overlapping;
//    no text sticking out of its strip cell;
//  - no HTML text under 13 px in the strip, contrast >= 4.5:1, touch
//    targets (buttons, cells) >= 48 px;
//  - no data → "—"; a payload fills the strip in place;
//  - the cover opens Android Auto (A2), the spectrum opens Audio (EQ);
//  - no page errors.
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

async function check(page) {
    return page.evaluate(() => {
        const lum = (c) => {
            const m = c.match(/[\d.]+/g).map(Number);
            const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * f(m[0]) + 0.7152 * f(m[1]) + 0.0722 * f(m[2]);
        };
        const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
        const bgOf = (e) => {
            for (let n = e; n; n = n.parentElement) {
                const cs = getComputedStyle(n);
                const m = cs.backgroundColor.match(/[\d.]+/g);
                if (m && (m.length < 4 || Number(m[3]) >= 0.99)) return cs.backgroundColor;
            }
            return getComputedStyle(document.body).backgroundColor;
        };
        const out = { errs: [] };
        const main = document.querySelector("main.a1u");
        if (!main) return { errs: ["no main.a1u"] };
        const mb = main.getBoundingClientRect();
        if (main.scrollHeight > main.clientHeight + 1) out.errs.push(`scroll ${main.scrollHeight}>${main.clientHeight}`);
        const inside = (name, r) => {
            if (r.left < mb.left - 1 || r.right > mb.right + 1 || r.top < mb.top - 1 || r.bottom > mb.bottom + 1) {
                out.errs.push(`${name} outside main`);
            }
        };
        const parts = [".a1u-cover", ".a1u-info", ".a1u-strip"].map((s) => [s, main.querySelector(s).getBoundingClientRect()]);
        for (const [n, r] of parts) inside(n, r);
        for (let i = 0; i < parts.length; i++) {
            for (let j = i + 1; j < parts.length; j++) {
                const a = parts[i][1], b = parts[j][1];
                if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) {
                    out.errs.push(`${parts[i][0]} overlaps ${parts[j][0]}`);
                }
            }
        }
        // The info column's rows must fit it (title, spectrum, progress, buttons).
        const info = parts[1][1];
        for (const e of main.querySelectorAll(".a1u-info > *")) {
            const r = e.getBoundingClientRect();
            if (r.bottom > info.bottom + 1) out.errs.push(`${e.className} below the info column`);
        }
        for (const c of main.querySelectorAll(".a1u-cell")) {
            const cb = c.getBoundingClientRect();
            if (cb.width < 48 || cb.height < 48) out.errs.push(`${c.id} too small ${cb.width}x${cb.height}`);
            for (const e of c.querySelectorAll("*")) {
                if (e.children.length || !e.textContent.trim()) continue;
                const cs = getComputedStyle(e);
                if (cs.visibility === "hidden" || cs.display === "none") continue;
                const r = e.getBoundingClientRect();
                if (r.bottom > cb.bottom + 1 || r.top < cb.top - 1 || r.right > cb.right + 1) {
                    out.errs.push(`${c.id}: "${e.textContent.trim()}" sticks out`);
                }
                if (e.classList.contains("material-symbols-outlined")) continue;
                if (parseFloat(cs.fontSize) < 13) out.errs.push(`${c.id}: "${e.textContent.trim()}" ${cs.fontSize}`);
                const cr = ratio(cs.color, bgOf(e));
                if (cr < 4.5) out.errs.push(`${c.id}: "${e.textContent.trim()}" contrast ${cr.toFixed(2)}`);
            }
        }
        for (const e of main.querySelectorAll(".a1u-title, .a1u-artist")) {
            const cr = ratio(getComputedStyle(e).color, bgOf(e));
            if (cr < 4.5) out.errs.push(`${e.className} contrast ${cr.toFixed(2)}`);
        }
        for (const b of main.querySelectorAll(".a1u-btn")) {
            const r = b.getBoundingClientRect();
            if (r.width < 47.5 || r.height < 47.5) out.errs.push(`button ${r.width}x${r.height}`);
            inside("button", r);
        }
        const txt = (id) => (document.getElementById(id) || {}).textContent;
        out.fuel = txt("a1u-fuel-val");
        out.coolant = txt("a1u-coolant-val");
        out.title = txt("media-title");
        out.outside = document.getElementById("a1u-outside").getAttribute("data-level");
        return out;
    });
}

async function run(browser, theme, layout, W, H, scale, shotDir) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, layout, errors, W, H, scale, "main.a1u");
    const tag = `${theme}/${layout} ${W}x${H} @${scale}`;
    const shot = async (name) => {
        if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_music_${theme}_${W}x${H}_${scale}_${name}.png`) });
    };
    await push(page, { a1_gauges: { fuel: { source: "none" }, coolant: { source: "none" } } });
    await page.waitForTimeout(80);
    let r = await check(page);
    await shot("nodata");
    if (r.errs.length) fail(`${tag} nodata: ${r.errs.join("; ")}`);
    if (r.fuel !== "—" || r.coolant !== "—") fail(`${tag}: no data shows ${r.fuel} / ${r.coolant}`);

    await push(page, DATA);
    await page.waitForTimeout(120);
    r = await check(page);
    await shot("data");
    if (r.errs.length) fail(`${tag} data: ${r.errs.join("; ")}`);
    if (r.fuel !== "630" || r.coolant !== "88" || r.outside !== "ice" || r.title !== "Nocna Autostrada") {
        fail(`${tag}: readouts ${r.fuel} / ${r.coolant} / ${r.outside} / ${r.title}`);
    }

    // Taps: the spectrum opens Audio (EQ), the cover opens Android Auto.
    await page.click(".a1u-spec");
    await page.waitForTimeout(80);
    let scr = await page.evaluate(() => App.getCurrentScreen());
    if (scr !== "audio") fail(`${tag}: spectrum opened ${scr}`);
    await page.evaluate(() => App.navigateTo("a1"));
    await page.waitForSelector("main.a1u .a1u-cover");
    await page.click(".a1u-cover");
    await page.waitForTimeout(80);
    scr = await page.evaluate(() => App.getCurrentScreen());
    if (scr !== "a2") fail(`${tag}: cover opened ${scr}`);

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
            for (const [theme, layout] of [["corsa", "auto"], ["heritage", "music"], ["modern", "music"], ["autodelta", "music"]]) {
                await run(browser, theme, layout, W, H, scale, shotDir);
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
