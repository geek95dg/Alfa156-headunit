// Headless-Chromium layout check of the Audio screen (screens/audio.js) at
// the 10.1" 1540x720 main screen and — with BCM_VIEWPORT=1024x600 — at the
// 7" 1024x600 one (the compact layout), for tests/test_frontend_gestures.py.
// On the 600 px high screen a long tab scrolls: there every check of
// "nothing under the nav bar" is done scrolled to the end. Needs
// the `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here and the data
// WebSocket is a stub. The fixture is the tallest case: a quad graph in
// "Przestrzeń" mode, DTA on the driver's seat, every preset the API can
// list (the JVC set, both legacy names, custom) and a failed change on the
// error line. Checked at ui_scale 1.0 (all three themes) and 1.4, on EVERY
// tab (Korektor, Efekty, Scena, Zwrotnica, Głośność):
//  - exactly one panel shown, the tab marked selected;
//  - no horizontal scroll of the page or the content area, nothing of the
//    panel or the rail wider than the content area;
//  - every button and slider at least 44 px tall (buttons also 44 px wide);
//    no clipped button label;
//  - nothing hidden under the nav bar overlay (counted as shown, although it
//    auto-hides): at ui_scale 1.0 every control of the tab is above it
//    without scrolling; at 1.4 (taller bars, larger minimum buttons) the
//    content area scrolled to its end shows the last control above it;
//  - the error line and the tabs (the sticky rail) inside the visible area;
//  - the preamp value in the rail;
//  - Polish (all themes at 1.0, heritage at 1.4) and English (1.0 and 1.4);
//  - Korektor: the preset chips with the Polish labels (the real
//    STRINGS["pl"], passed as a JSON file in argv[2] by the pytest wrapper,
//    else dumped with python3);
//  - Scena: the reset confirmation opens in place and fits; the car diagram
//    is drawn;
//  - a tap on a knob row's value pill focuses it (outline class);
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
const VIEWPORT = /^(\d{3,4})x(\d{3,4})$/.exec(process.env.BCM_VIEWPORT || "1540x720");
if (!VIEWPORT) throw new Error("BCM_VIEWPORT must be <w>x<h>");
const W = Number(VIEWPORT[1]);
const H = Number(VIEWPORT[2]);
// At ui_scale 1.0 every tab fits above the nav bar without scrolling only on
// the 720 px high screen.
const FITS = H >= 720;
const MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".ttf": "font/ttf", ".woff2": "font/woff2",
    ".woff": "font/woff", ".mp4": "video/mp4",
};
const TABS = ["eq", "fx", "stage", "xover", "volume"];
// Optional: write a screenshot of every tab here (manual review).
const SHOTS = process.env.AUDIO_SHOTS_DIR || "";

// The real strings (Polish: argv[2], English: argv[3], JSON files from the
// pytest wrapper; else dumped with python3): the longest labels are what
// may clip.
function loadStrings(lang, arg) {
    if (arg) return JSON.parse(fs.readFileSync(arg, "utf-8"));
    const root = path.resolve(__dirname, "..", "..");
    const out = require("child_process").execFileSync("python3", ["-c",
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        + "from src.dashboard.i18n import STRINGS; print(json.dumps(STRINGS[sys.argv[2]]))", root, lang]);
    return JSON.parse(String(out));
}
const STR = { pl: loadStrings("pl", process.argv[2]), en: loadStrings("en", process.argv[3]) };

// EQ_PRESETS order of src/audio/pipewire_ctrl.py (JVC set, legacy, custom).
const PRESETS = ["flat", "drive_1", "drive_2", "drive_3", "hard_rock", "hip_hop", "jazz",
                 "pop", "rnb", "classical", "rock", "bass_boost", "custom"];

const AUDIO = {
    preset: "flat", gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    presets: PRESETS,
    frequencies: [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000],
    bass: 0, treble: 0, mid: -9, fader: -10, balance: 10,
    channels: { configured: 4, active: 4, quad_failed: false, rear_matrix: true, rear_reason: "" },
    startup_volume: 25, startup_volume_mode: "last", startup_volume_max: 45, volume: 30,
    rear_mode: "ambience", rear_width: 60, rear_delay_ms: 10,
};

// GET /api/audio/dsp as web_viewer sends it (widest values: 610 cm, -8 dB).
const DSP = {
    loudness: 2, bass_boost: 5, vol_link: true, sound_response: 3, sound_lift: "middle",
    space_enhance: "medium", hpf_front_hz: 250, hpf_front_slope: 24, hpf_rear_hz: 0,
    hpf_rear_slope: 12, dta_position: "driver", dta_car: "alfa156_sedan",
    dta_distances: {
        driver: { fl: 610, fr: 130, rl: 105, rr: 150 },
        passenger: { fl: 130, fr: 75, rl: 150, rr: 105 },
        front_all: { fl: 95, fr: 95, rl: 125, rr: 125 },
    },
    dta_gains: {
        driver: { fl: -8, fr: 0, rl: 0, rr: 0 },
        passenger: { fl: 0, fr: 0, rl: 0, rr: 0 },
        front_all: { fl: 0, fr: 0, rl: 0, rr: 0 },
    },
    volume_adjust: { android_auto: -15, bluetooth: 6, fm_radio: 0 },
    status: {
        enabled: true, active: true, running: true, reason: "", space_available: true,
        effects_db: { low: 9, mid: 2, high: 4 }, loudness_amount: 1, vol_link_amount: 0,
        peak_db: 12.3, headroom_db: 12.5, attenuation_db: 3.5, source: "bluetooth",
        source_adjust_db: 6, call_active: false, preamp_db: 2.5,
    },
    choices: {
        loudness: [0, 1, 2], bass_boost: [0, 1, 2, 3, 4, 5], sound_response: [0, 1, 2, 3],
        sound_lift: ["off", "low", "middle", "high"], space_enhance: ["off", "small", "medium", "large"],
        hpf_hz: [0, 30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 180, 220, 250], hpf_slope: [12, 24],
        dta_position: ["off", "driver", "passenger", "front_all"], dta_car: ["alfa156_sedan"],
        dta_distance_cm: [0, 610], dta_gain_db: [-8, 0], volume_adjust_db: [-15, 6],
        volume_adjust_sources: ["android_auto", "bluetooth", "fm_radio"],
    },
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

async function open(browser, theme, errors, lang) {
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
            return json({ theme, language: lang, speed_unit: "km/h", temp_unit: "C" });
        }
        if (p === "/api/audio/eq" && req.method() === "GET") return json(AUDIO);
        if (p === "/api/audio/dsp" && req.method() === "GET") return json(DSP);
        if (p === "/api/i18n/pl") return json(STR.pl);
        if (p === "/api/i18n/en") return json(STR.en);
        if (p === "/api/audio/eq") return json({ ok: false, error: "unavailable" }, 503);
        if (p === "/api/audio/dsp") return json({ ok: true });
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

// Geometry of the shown tab (runs in the page).
function measure(tab) {
    const box = (el) => { const b = el.getBoundingClientRect(); return { t: b.top, b: b.bottom, l: b.left, r: b.right, h: b.height, w: b.width }; };
    const main = document.querySelector("main.content-area");
    const nav = document.querySelector(".bcm-navbar");
    const rail = document.querySelector("[data-audio-rail]");
    const panels = [...document.querySelectorAll("[data-audio-panel]")];
    const shown = panels.filter((p) => getComputedStyle(p).display !== "none").map((p) => p.getAttribute("data-audio-panel"));
    const panel = document.querySelector(`[data-audio-panel="${tab}"]`);
    const mb = main.getBoundingClientRect();
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const scope = [...panel.querySelectorAll("*"), ...rail.querySelectorAll("*")].filter(visible);
    const wide = scope.filter((el) => {
        const e = el.getBoundingClientRect();
        return e.left < mb.left - 0.5 || e.right > mb.right + 0.5;
    }).map((el) => el.outerHTML.slice(0, 90));
    const controls = scope.filter((el) => el.matches("button, input[type=range]"));
    const small = controls.filter((el) => {
        const e = el.getBoundingClientRect();
        return e.height < 44 || (el.tagName === "BUTTON" && e.width < 44);
    }).map((el) => `${el.outerHTML.slice(0, 80)} ${Math.round(el.getBoundingClientRect().width)}x${Math.round(el.getBoundingClientRect().height)}`);
    const clipped = controls.filter((el) => el.tagName === "BUTTON" && el.scrollWidth > el.clientWidth + 1)
        .map((el) => el.textContent.trim().replace(/\s+/g, " ").slice(0, 40));
    const navTop = window.innerHeight - (nav ? nav.offsetHeight : 0);
    const lowest = Math.max(...controls.map((el) => el.getBoundingClientRect().bottom));
    const tabBtn = document.querySelector(`[data-audio-tab="${tab}"]`);
    const presetBtns = [...document.querySelectorAll("[data-audio-preset]")];
    return {
        shown, wide, small, clipped, navTop, lowest, count: controls.length,
        main: box(main), scrollTop: main.scrollTop, maxScroll: main.scrollHeight - main.clientHeight,
        mainOverflowX: main.scrollWidth > main.clientWidth + 1,
        pageW: document.documentElement.scrollWidth,
        selected: tabBtn.getAttribute("aria-selected"),
        error: box(document.querySelector("[data-audio-error]")),
        rail: box(rail),
        tabsBottom: Math.max(...[...document.querySelectorAll("[data-audio-tab]")].map((b) => b.getBoundingClientRect().bottom)),
        preamp: document.querySelector("[data-dsp-preamp]").textContent.trim(),
        presetLabels: presetBtns.map((b) => b.textContent.trim()),
    };
}

async function run(browser, theme, scale, lang) {
    const errors = [];
    const T = STR[lang];
    const { ctx, page } = await open(browser, theme, errors, lang);
    await page.evaluate((s) => { if (window.BCMRootFont) window.BCMRootFont.setScale(s); }, scale);
    await page.evaluate(() => App.navigateTo("audio"));
    await page.waitForSelector('[data-audio-panel="eq"]');
    // A failed change: the error line is shown (503 from the stub).
    await page.evaluate(() => AudioSettings.setRearWidth(40));
    await page.waitForFunction(() => {
        const e = document.querySelector("[data-audio-error]");
        return e && e.style.display === "block";
    }, null, { timeout: 3000 });
    const tag0 = `${W}x${H} ${theme} ui_scale ${scale} ${lang}`;
    for (const tab of TABS) {
        const tag = `${tag0} tab ${tab}`;
        await page.click(`[data-audio-tab="${tab}"]`);
        await page.evaluate(() => { document.querySelector("main.content-area").scrollTop = 0; });
        const g = await page.evaluate(measure, tab);
        if (g.shown.join() !== tab) fail(`${tag}: panels shown: ${g.shown.join()}`);
        if (g.selected !== "true") fail(`${tag}: tab not selected`);
        if (g.pageW > W) fail(`${tag}: horizontal page scroll ${g.pageW}`);
        if (g.mainOverflowX) fail(`${tag}: content area scrolls horizontally`);
        if (g.wide.length) fail(`${tag}: wider than the content area: ${g.wide.slice(0, 4).join(" | ")}`);
        if (g.small.length) fail(`${tag}: targets under 44 px: ${g.small.slice(0, 6).join(" | ")}`);
        if (g.clipped.length) fail(`${tag}: clipped labels: ${g.clipped.join(" | ")}`);
        if (g.count < 5) fail(`${tag}: only ${g.count} controls`);
        const bottom = Math.min(g.navTop, g.main.b);
        if (g.error.h <= 0 || g.error.t < g.main.t - 1 || g.error.b > bottom + 1) {
            fail(`${tag}: error line out of view ${JSON.stringify(g.error)} (visible ${g.main.t}..${bottom})`);
        }
        if (g.tabsBottom > bottom + 1) fail(`${tag}: tabs under the nav bar (${g.tabsBottom} > ${bottom})`);
        const pre = `${T.dsp_preamp_auto}: −3${T.decimal_sep}5 dB`;
        if (g.preamp !== pre) fail(`${tag}: preamp text "${g.preamp}", want "${pre}"`);
        if (scale === 1 && FITS) {
            if (g.lowest > g.navTop + 1) fail(`${tag}: controls under the nav bar without scrolling (${g.lowest} > ${g.navTop})`);
        } else {
            // Scrolled to the end: the last control above the nav bar.
            await page.evaluate(() => { const m = document.querySelector("main.content-area"); m.scrollTop = m.scrollHeight; });
            const e = await page.evaluate(measure, tab);
            if (e.lowest > e.navTop + 1) fail(`${tag}: last control under the nav bar even scrolled (${e.lowest} > ${e.navTop})`);
            // The rail is sticky: tabs and error line still in view.
            if (e.error.t < e.main.t - 1 || e.error.b > Math.min(e.navTop, e.main.b) + 1) fail(`${tag}: error line scrolled away`);
            await page.evaluate(() => { document.querySelector("main.content-area").scrollTop = 0; });
        }
        if (tab === "eq") {
            if (g.presetLabels.length !== PRESETS.length) fail(`${tag}: preset buttons: ${g.presetLabels.length}`);
            const want = PRESETS.map((p) => T["preset_" + p]);
            if (want.some((t) => !t) || g.presetLabels.join("|") !== want.join("|")) {
                fail(`${tag}: preset labels not the translated ones: ${g.presetLabels.join(" | ")}`);
            }
            if (!FITS && scale === 1) {
                // 7" at its own scale: the whole 10-band EQ, '−' row
                // included, is usable without scrolling first.
                const low = await page.evaluate(() => {
                    const minus = [...document.querySelectorAll('[data-knob-nudge^="eq"][data-dir="-1"]')];
                    return { n: minus.length, b: Math.max(...minus.map((b) => b.getBoundingClientRect().bottom)),
                             h: window.innerHeight };
                });
                if (low.n !== 10 || low.b > low.h) fail(`${tag}: EQ '−' row below the screen (${low.b} > ${low.h})`);
            }
            // A tap on the value pill focuses the row (no value change).
            await page.click('[data-knob-toggle="eq3"]');
            const focused = await page.evaluate(() => document.querySelector('[data-knob-row="eq3"]').classList.contains("knob-focused"));
            if (!focused) fail(`${tag}: knob focus not shown`);
        }
        if (tab === "stage") {
            const svg = await page.evaluate(() => { const s = document.querySelector("[data-dta-car]"); const b = s.getBoundingClientRect(); return b.width > 100 && b.height > 150; });
            if (!svg) fail(`${tag}: car diagram missing`);
            await page.click("[data-dta-reset]");
            const c = await page.evaluate(measure, tab);
            const conf = await page.evaluate(() => getComputedStyle(document.querySelector("[data-dta-confirm]")).display);
            if (conf !== "flex") fail(`${tag}: reset confirmation not shown`);
            if (c.wide.length || c.small.length || c.clipped.length) {
                fail(`${tag}: confirmation layout: ${[...c.wide, ...c.small, ...c.clipped].slice(0, 4).join(" | ")}`);
            }
            if (scale === 1 && FITS && c.lowest > c.navTop + 1) fail(`${tag}: confirmation under the nav bar (${c.lowest})`);
            if (!FITS) {
                // Scrolled to the end, the confirmation's buttons are above the nav bar.
                await page.evaluate(() => { const m = document.querySelector("main.content-area"); m.scrollTop = m.scrollHeight; });
                const e = await page.evaluate(measure, tab);
                if (e.lowest > e.navTop + 1) fail(`${tag}: confirmation under the nav bar even scrolled (${e.lowest})`);
                await page.evaluate(() => { document.querySelector("main.content-area").scrollTop = 0; });
            }
            await page.click("[data-dta-reset-no]");
        }
        if (SHOTS) {
            await page.screenshot({ path: path.join(SHOTS, `audio_${W}x${H}_${theme}_${scale}_${lang}_${tab}.png`) });
        }
    }
    if (errors.length) fail(`${tag0}: page errors: ${errors.join("; ")}`);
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
        for (const theme of ["heritage", "modern", "autodelta"]) await run(browser, theme, 1, "pl");
        if (FITS) {
            await run(browser, "heritage", 1.4, "pl");
            await run(browser, "modern", 1, "en");
            await run(browser, "autodelta", 1.4, "en");
        } else {
            // 7": 1.0 is its profile default, 1.1 the 10.1" one (an owner
            // who picked it in Settings), 1.25 the largest step that fits.
            await run(browser, "heritage", 1.1, "pl");
            await run(browser, "modern", 1, "en");
            await run(browser, "autodelta", 1.25, "en");
        }
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
