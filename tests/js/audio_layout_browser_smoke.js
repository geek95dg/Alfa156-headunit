// Headless-Chromium layout check of the Audio screen (screens/audio.js) at
// the car's 1520x720 main screen, for tests/test_frontend_gestures.py. Needs
// the `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here and the data
// WebSocket is a stub. Checked with a quad graph in "Przestrzeń" mode and
// a failed change on the error line (the tallest third column):
//  - without scrolling, the error line and the whole rear section (down to
//    the bottom of [data-knob-row=rear_delay]) are inside the visible
//    content area: below the app bar, above the nav bar overlay (counted
//    as shown, although it auto-hides);
//  - no horizontal scroll, nothing of the rear section wider than its card
//    (the "Opóźnienie" label button does not clip);
//  - every rear button is at least 44 px tall;
//  - the volume step selector ([data-volume-steps], in the scrolled part):
//    every [data-volume-step] button at least 44x44 px, the group not
//    wider than its box (3 columns, "100 kroków");
//  - the preset card with the full preset list in the controller's order
//    (the JVC set, both legacy names and custom: the most buttons the API
//    can list) and the Polish labels (the real STRINGS["pl"], passed as a
//    JSON file in argv[2] by the pytest wrapper, else dumped with python3):
//    every [data-audio-preset] at least 44x44 px, no clipped label;
//  - no page errors.
// The rest of the third column (presets, startup volume, Back) may need a
// scroll of the content area — intended, see the header of audio.js.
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
const W = 1520;
const H = 720;
const MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".ttf": "font/ttf", ".woff2": "font/woff2",
    ".woff": "font/woff", ".mp4": "video/mp4",
};

// The real Polish strings: the longest labels are what may clip.
function loadPl() {
    if (process.argv[2]) return JSON.parse(fs.readFileSync(process.argv[2], "utf-8"));
    const root = path.resolve(__dirname, "..", "..");
    const out = require("child_process").execFileSync("python3", ["-c",
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        + "from src.dashboard.i18n import STRINGS; print(json.dumps(STRINGS['pl']))", root]);
    return JSON.parse(String(out));
}
const PL = loadPl();

// EQ_PRESETS order of src/audio/pipewire_ctrl.py (JVC set, legacy, custom).
const PRESETS = ["flat", "drive_1", "drive_2", "drive_3", "hard_rock", "hip_hop", "jazz",
                 "pop", "rnb", "classical", "rock", "bass_boost", "custom"];

const AUDIO = {
    preset: "flat", gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    presets: PRESETS,
    frequencies: [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000],
    bass: 0, treble: 0, fader: 0, balance: 0,
    channels: { configured: 4, active: 4, quad_failed: false, rear_matrix: true, rear_reason: "" },
    startup_volume: 25, startup_volume_mode: "last", startup_volume_max: 45, volume: 30,
    rear_mode: "ambience", rear_width: 60, rear_delay_ms: 10,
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

async function open(browser, theme, errors) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H } });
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
        if (p === "/api/config" && req.method() === "GET") {
            return json({ theme, language: "pl", speed_unit: "km/h", temp_unit: "C" });
        }
        if (p === "/api/audio/eq" && req.method() === "GET") return json(AUDIO);
        if (p === "/api/i18n/pl") return json(PL);
        if (p === "/api/audio/eq") return json({ ok: false, error: "unavailable" }, 503);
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

async function run(browser, theme) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, errors);
    await page.evaluate(() => App.navigateTo("audio"));
    await page.waitForSelector('[data-knob-row="rear_delay"]');
    // A failed rear change: the error line is shown (503 from the stub).
    await page.evaluate(() => AudioSettings.setRearWidth(40));
    await page.waitForFunction(() => {
        const e = document.querySelector("[data-audio-error]");
        return e && e.style.display === "block";
    }, null, { timeout: 3000 });
    const g = await page.evaluate(() => {
        const box = (el) => { const b = el.getBoundingClientRect(); return { t: b.top, b: b.bottom, l: b.left, r: b.right, h: b.height }; };
        const main = document.querySelector("main.content-area");
        const nav = document.querySelector(".bcm-navbar");
        const rear = document.querySelector("[data-audio-rear]");
        const card = rear.closest("section");
        const cb = card.getBoundingClientRect();
        const wide = [...rear.querySelectorAll("*")].filter((el) => {
            const e = el.getBoundingClientRect();
            return e.width > 0 && (e.left < cb.left - 0.5 || e.right > cb.right + 0.5);
        }).map((el) => el.outerHTML.slice(0, 80));
        const clipped = [...rear.querySelectorAll("button")].filter((b) => b.scrollWidth > b.clientWidth + 1)
            .map((b) => b.textContent.trim().slice(0, 40));
        const small = [...rear.querySelectorAll("button")].filter((b) => b.getBoundingClientRect().height < 44)
            .map((b) => b.outerHTML.slice(0, 80));
        const vsGroup = document.querySelector("[data-volume-steps]");
        const vsSmall = [...document.querySelectorAll("[data-volume-step]")].filter((b) => {
            const e = b.getBoundingClientRect();
            return e.width < 44 || e.height < 44;
        }).map((b) => b.outerHTML.slice(0, 80));
        const vsCount = document.querySelectorAll("[data-volume-step]").length;
        const presetBtns = [...document.querySelectorAll("[data-audio-preset]")];
        const presetSmall = presetBtns.filter((b) => {
            const e = b.getBoundingClientRect();
            return e.width < 44 || e.height < 44;
        }).map((b) => b.outerHTML.slice(0, 80));
        const presetClipped = presetBtns.filter((b) => b.scrollWidth > b.clientWidth + 1)
            .map((b) => b.textContent.trim().slice(0, 40));
        const presetLabels = presetBtns.map((b) => b.textContent.trim());
        const vsOverflow = vsGroup ? vsGroup.scrollWidth > vsGroup.clientWidth + 1 : true;
        return {
            vsCount, vsSmall, vsOverflow, presetSmall, presetClipped, presetLabels,
            scrollTop: main.scrollTop, main: box(main),
            // The nav bar auto-hides (slides out) but may be swiped in:
            // the content must fit above it as if it were shown.
            navTop: window.innerHeight - (nav ? nav.offsetHeight : 0),
            error: box(document.querySelector("[data-audio-error]")),
            delay: box(document.querySelector('[data-knob-row="rear_delay"]')),
            rear: box(rear), wide, clipped, small,
            pageW: document.documentElement.scrollWidth,
        };
    });
    const tag = `${W}x${H} ${theme}`;
    if (g.scrollTop !== 0) fail(`${tag}: content scrolled (${g.scrollTop})`);
    const bottom = Math.min(g.navTop, g.main.b);
    if (g.error.h <= 0 || g.error.t < g.main.t - 1 || g.error.b > bottom + 1) {
        fail(`${tag}: error line out of view ${JSON.stringify(g.error)} (visible ${g.main.t}..${bottom})`);
    }
    if (g.rear.t < g.main.t - 1 || g.delay.b > bottom + 1) {
        fail(`${tag}: rear section below the fold: rear_delay bottom ${g.delay.b} > ${bottom}`);
    }
    if (g.pageW > W) fail(`${tag}: horizontal scroll ${g.pageW}`);
    if (g.wide.length) fail(`${tag}: wider than the card: ${g.wide.join(" | ")}`);
    if (g.clipped.length) fail(`${tag}: clipped labels: ${g.clipped.join(" | ")}`);
    if (g.small.length) fail(`${tag}: buttons under 44 px: ${g.small.join(" | ")}`);
    if (g.vsCount !== 6) fail(`${tag}: volume step buttons: ${g.vsCount}`);
    if (g.vsSmall.length) fail(`${tag}: volume step buttons under 44x44 px: ${g.vsSmall.join(" | ")}`);
    if (g.vsOverflow) fail(`${tag}: volume step selector wider than its box`);
    if (g.presetLabels.length !== PRESETS.length) {
        fail(`${tag}: preset buttons: ${g.presetLabels.length}`);
    }
    const want = PRESETS.map((p) => PL["preset_" + p]);
    if (want.some((t) => !t) || g.presetLabels.join("|") !== want.join("|")) {
        fail(`${tag}: preset labels not the Polish ones: ${g.presetLabels.join(" | ")}`);
    }
    if (g.presetSmall.length) fail(`${tag}: preset buttons under 44x44 px: ${g.presetSmall.join(" | ")}`);
    if (g.presetClipped.length) fail(`${tag}: clipped preset labels: ${g.presetClipped.join(" | ")}`);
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
        for (const theme of ["heritage", "modern", "autodelta"]) await run(browser, theme);
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
