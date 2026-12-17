// Headless-Chromium check of A1 "Plansza kafelków" (screens/a1_tiles.js,
// skins studio + cannocchiale; docs/design/a1/PROPOZYCJE.md concept 3) on the real
// dashboard, for tests/test_frontend_gestures.py. Needs the `playwright`
// package and its Chromium; without either it prints "SKIP: <reason>" and
// exits 0. Nothing leaves the process (requests answered here, the data
// WebSocket is a stub). At 1024x600 (scale 1.0 / 1.15) and 1540x720
// (1.1 / 1.4):
//  - the grid fills the content area with no scroll; every tile inside
//    it, no two tiles overlapping, no text sticking out of its tile;
//  - the phone tile only on the 2:1-or-wider panel;
//  - no HTML text under 13 px, text contrast >= 4.5:1, touch targets
//    (tiles, media buttons) >= 48 px;
//  - no data → "—" everywhere; a payload fills the tiles in place;
//  - a runtime switch to the base theme brings back the classic A1;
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
        const main = document.querySelector("main.a1t");
        if (!main) return { errs: ["no main.a1t"] };
        const mb = main.getBoundingClientRect();
        if (main.scrollHeight > main.clientHeight + 1) out.errs.push(`scroll ${main.scrollHeight}>${main.clientHeight}`);
        const tiles = [...main.querySelectorAll(".a1t-tile")].filter((t) => getComputedStyle(t).display !== "none");
        out.ids = tiles.map((t) => t.id);
        const rs = tiles.map((t) => [t.id, t.getBoundingClientRect()]);
        for (const [id, r] of rs) {
            if (r.left < mb.left - 1 || r.right > mb.right + 1 || r.top < mb.top - 1 || r.bottom > mb.bottom + 1) {
                out.errs.push(`${id} outside main`);
            }
            if (r.width < 48 || r.height < 48) out.errs.push(`${id} too small ${r.width}x${r.height}`);
        }
        for (let i = 0; i < rs.length; i++) {
            for (let j = i + 1; j < rs.length; j++) {
                const a = rs[i][1], b = rs[j][1];
                if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) {
                    out.errs.push(`${rs[i][0]} overlaps ${rs[j][0]}`);
                }
            }
        }
        for (const t of tiles) {
            const tb = t.getBoundingClientRect();
            for (const e of t.querySelectorAll("*")) {
                if (e.children.length || !e.textContent.trim()) continue;
                const cs = getComputedStyle(e);
                if (cs.visibility === "hidden" || cs.display === "none") continue;
                if (e.closest('[data-empty="1"]')) continue;
                const r = e.getBoundingClientRect();
                if (r.bottom > tb.bottom + 1 || r.top < tb.top - 1) out.errs.push(`${t.id}: "${e.textContent.trim()}" sticks out`);
                const fs = parseFloat(cs.fontSize);
                if (fs < 13 && !e.classList.contains("material-symbols-outlined")) {
                    out.errs.push(`${t.id}: "${e.textContent.trim()}" ${fs}px`);
                }
                if (e.classList.contains("material-symbols-outlined")) continue;
                const cr = ratio(cs.color, bgOf(e));
                if (cr < 4.5) out.errs.push(`${t.id}: "${e.textContent.trim()}" contrast ${cr.toFixed(2)}`);
            }
        }
        for (const b of main.querySelectorAll(".a1t-mb, .a1t-pill")) {
            const r = b.getBoundingClientRect();
            if (r.width < 47.5 || r.height < 47.5) out.errs.push(`button ${r.width}x${r.height}`);
        }
        const txt = (id) => (document.getElementById(id) || {}).textContent;
        out.fuel = txt("a1t-fuel-val");
        out.coolant = txt("a1t-coolant-val");
        out.outside = document.getElementById("a1t-outside").getAttribute("data-level");
        return out;
    });
}

// The skins whose "auto" A1 layout is the tile board, with their base:
// studio (light) and cannocchiale (dark, amber hero).
async function run(browser, skin, baseTheme, W, H, scale, shotDir) {
    const errors = [];
    const { ctx, page } = await open(browser, skin, errors, W, H, scale, "#a1t-fuel");
    const tag = `${skin} ${W}x${H} @${scale}`;
    const shot = async (name) => {
        if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_${skin}_${W}x${H}_${scale}_${name}.png`) });
    };
    const base = await page.evaluate(() => [document.body.dataset.theme, document.body.dataset.skin]);
    if (base[0] !== baseTheme || base[1] !== skin) fail(`${tag}: body theme/skin ${base}`);
    await push(page, { a1_gauges: { fuel: { source: "none" }, coolant: { source: "none" } } });
    await page.waitForTimeout(80);
    let r = await check(page);
    await shot("nodata");
    if (r.errs.length) fail(`${tag} nodata: ${r.errs.join("; ")}`);
    if (r.fuel !== "—" || r.coolant !== "—") fail(`${tag}: no data shows ${r.fuel} / ${r.coolant}`);
    const wide = W / H >= 2;
    if (r.ids.includes("a1t-phone") !== wide) fail(`${tag}: phone tile shown=${r.ids.includes("a1t-phone")}`);

    await push(page, DATA);
    await page.waitForTimeout(120);
    r = await check(page);
    await shot("data");
    if (r.errs.length) fail(`${tag} data: ${r.errs.join("; ")}`);
    if (r.fuel !== "630" || r.coolant !== "88" || r.outside !== "ice") {
        fail(`${tag}: readouts ${r.fuel} / ${r.coolant} / ${r.outside}`);
    }

    // Back to the base theme: the classic A1 again.
    await page.evaluate((t) => App.setTheme(t), baseTheme);
    await page.waitForTimeout(150);
    const classic = await page.evaluate(() => !document.querySelector("main.a1t")
        && !!document.getElementById("a1-fuel-gauge"));
    if (!classic) fail(`${tag}: ${baseTheme} did not bring back the classic A1`);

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
            for (const [skin, baseTheme] of [["studio", "modern"], ["cannocchiale", "heritage"]]) {
                await run(browser, skin, baseTheme, W, H, scale, shotDir);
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
