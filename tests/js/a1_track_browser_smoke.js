// Headless-Chromium check of the A1 now-playing card (screens/main.js +
// components/media-player.js) on the real dashboard, for
// tests/test_frontend_gestures.py. Needs the `playwright` package and its
// Chromium; without either it prints "SKIP: <reason>" and exits 0.
//
// Regression guard for "the A1 title stopped following the current track":
// at 1024x600 (7") and 1540x720 (10.1") in all three themes, two payloads
// with different bt_media_title / bt_media_artist are pushed through a stub
// data WebSocket and the card must show each one in turn, with exactly one
// #media-title on the page, the screen staying on A1 and no page errors.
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
let W = 1024;
let H = 600;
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

async function open(browser, theme, errors) {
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

const read = (page) => page.evaluate(() => ({
    count: document.querySelectorAll("#media-title").length,
    title: (document.getElementById("media-title") || {}).textContent,
    artist: (document.getElementById("media-artist") || {}).textContent,
    screen: App.getCurrentScreen(),
}));

async function expectTrack(page, title, artist, where) {
    try {
        await page.waitForFunction(([t, a]) => {
            const ti = document.getElementById("media-title");
            const ar = document.getElementById("media-artist");
            return ti && ar && ti.textContent === t && ar.textContent === a;
        }, [title, artist], { timeout: 3000 });
    } catch (e) {
        fail(`${where}: card did not show ${title} / ${artist}: ${JSON.stringify(await read(page))}`);
    }
    const r = await read(page);
    if (r.count !== 1) fail(`${where}: ${r.count} #media-title elements`);
    if (r.screen !== "a1") fail(`${where}: left A1 (${r.screen})`);
}

async function run(browser, theme) {
    const where = `${W}x${H} ${theme}`;
    const errors = [];
    const { ctx, page } = await open(browser, theme, errors);
    const base = {
        a1_gauges: { fuel: { source: "sensor", pct: 50 }, coolant: { source: "sensor", c: 90 } },
        knob_panel: false, audio_volume: 40, bt_media_playing: true,
    };
    await push(page, { ...base, bt_media_title: "Song A", bt_media_artist: "Artist A" });
    await expectTrack(page, "Song A", "Artist A", where);
    await push(page, { ...base, bt_media_title: "Song B", bt_media_artist: "Artist B" });
    await expectTrack(page, "Song B", "Artist B", where);
    if (errors.length) fail(`${where}: page errors: ${errors.join("; ")}`);
    await ctx.close();
}

(async () => {
    let browser;
    try {
        browser = await chromium.launch();
    } catch (e) {
        process.stdout.write("SKIP: chromium not available\n");
        process.exit(0);
    }
    try {
        for (const [w, h] of [[1024, 600], [1540, 720]]) {
            W = w;
            H = h;
            for (const theme of ["heritage", "modern", "autodelta"]) await run(browser, theme);
        }
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
