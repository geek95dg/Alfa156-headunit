// Headless-Chromium check of the A1 side gauges (screens/main.js: fuel left,
// engine temperature right) on the real dashboard at the 7" (1024x600) and
// 10.1" (1540x720) panels, for tests/test_frontend_gestures.py. Needs the
// `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here and the data
// WebSocket is a stub this script pushes payloads through. Checked, in all
// three themes (heritage = arc with needle, modern = ring with icon,
// autodelta = tube) × both sizes:
//  - the theme's renderer is used, and follows a theme change at runtime;
//  - both gauges are on screen, left / right of the media card, not
//    covering it, the top bar or the nav bar; nothing inside a gauge sticks
//    out of its column; no horizontal scroll; the dial is big enough;
//  - no source: grey "brak danych", no needle / empty ring / empty tube,
//    no range;
//  - states fuel 62/21/9 %, coolant 52/90/108 °C: level, colour per zone
//    (themes.css --gauge-*; the active arc segment lit, the rest dimmed),
//    geometry (needle angle, ring arc length, tube fill height) matching
//    the value; value text contrast >= 4.5 at amber/red (the light
//    "modern" theme needs its darker text tokens); "rezerwa" /
//    "przegrzanie!" notes; the icon pulses at red only, never with
//    prefers-reduced-motion, which also turns the transitions off;
//  - the fuel range "zasięg ~N km" (and "· szac." when approximate);
//  - the dial never moves when the note or the range changes;
//  - the needle / fill moves smoothly (CSS transition) to the new value;
//  - the estimate dashes only the track / outline / arc hairline, never
//    the zone segments; the tube's scale labels follow the interface scale;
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
const STYLE = { heritage: "arc", modern: "ring", autodelta: "tube" };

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
    await page.waitForSelector("#a1-fuel-gauge svg");
    return { ctx, page };
}

const push = (page, payload) => page.evaluate((p) => window.__push(p), payload);

async function layout(page) {
    return page.evaluate(() => {
        const box = (e) => {
            if (!e) return null;
            const b = e.getBoundingClientRect();
            return { l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height };
        };
        const card = document.getElementById("media-title");
        let cardBox = null;
        if (card) {
            let n = card;
            // the column holding the media card + equalizer strip
            while (n && n.parentElement && n.parentElement.tagName !== "MAIN") n = n.parentElement;
            cardBox = box(n);
        }
        // Anything inside a gauge sticking out of its column (text, SVG).
        const overflow = (k) => {
            const root = document.getElementById("a1-" + k + "-gauge");
            const rb = root.getBoundingClientRect();
            const out = [];
            for (const e of root.querySelectorAll("*")) {
                if (e.closest("defs") || e.tagName === "clipPath" || e.tagName === "stop") continue;
                const b = e.getBoundingClientRect();
                if (!b.width && !b.height) continue;
                if (b.left < rb.left - 1 || b.right > rb.right + 1 || b.top < rb.top - 1 || b.bottom > rb.bottom + 1) {
                    out.push(`${e.tagName}#${e.id || e.className.baseVal || e.className} ${Math.round(b.left)},${Math.round(b.top)}-${Math.round(b.right)},${Math.round(b.bottom)}`);
                }
            }
            for (const id of ["note", "range"]) {
                const n = document.getElementById("a1-" + k + "-" + id);
                if (n.scrollHeight > n.clientHeight + 1) out.push(`${id} cut off: ${n.textContent}`);
            }
            return out;
        };
        return {
            fuel: box(document.getElementById("a1-fuel-gauge")),
            coolant: box(document.getElementById("a1-coolant-gauge")),
            fuelDial: box(document.getElementById("a1-fuel-dial")),
            coolantDial: box(document.getElementById("a1-coolant-dial")),
            card: cardBox,
            main: box(document.querySelector("main.content-area")),
            scrollW: document.scrollingElement.scrollWidth, vw: window.innerWidth,
            overflow: overflow("fuel").concat(overflow("coolant")),
            style: [document.getElementById("a1-fuel-gauge").getAttribute("data-style"),
                    document.getElementById("a1-coolant-gauge").getAttribute("data-style")],
        };
    });
}

const RGB = {
    bad: "rgb(239, 68, 68)", warn: "rgb(245, 158, 11)", ok: "rgb(34, 197, 94)",
    warming: "rgb(34, 211, 238)", cold: "rgb(59, 130, 246)", none: "rgb(82, 82, 91)",
};

// Everything one gauge shows now, read from the rendered page.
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
        const $ = (s) => document.getElementById("a1-" + k + "-" + s);
        const root = $("gauge");
        const style = root.getAttribute("data-style");
        const val = $("val"), icon = $("icon");
        const out = {
            style,
            level: root.getAttribute("data-level"),
            estimate: root.getAttribute("data-estimate"),
            anim: getComputedStyle(icon).animationName,
            valContrast: ratio(getComputedStyle(val).color, bgOf(val)),
            iconContrast: ratio(getComputedStyle(icon).color, bgOf(icon)),
            value: val.textContent, note: $("note").textContent, range: $("range").textContent,
            rangeContrast: ratio(getComputedStyle($("range")).color, bgOf($("range"))),
            zones: {},
        };
        for (const z of root.querySelectorAll(".a1g-zone")) {
            const cs = getComputedStyle(z);
            out.zones[z.id.split("-").pop()] = style === "arc"
                ? { color: cs.stroke, op: Number(cs.strokeOpacity) }
                : { color: cs.fill, op: Number(cs.opacity) };
        }
        if (style === "arc") {
            const n = $("needle");
            const line = n.querySelector("line");
            const hub = n.parentNode.querySelector("circle");
            const tip = new DOMPoint(Number(line.getAttribute("x2")), 0).matrixTransform(line.getScreenCTM());
            const c = hub.getBoundingClientRect();
            out.angle = Math.atan2(tip.y - (c.top + c.height / 2), tip.x - (c.left + c.width / 2)) * 180 / Math.PI;
            out.shown = Number(getComputedStyle(n).opacity);
            out.color = null;
            out.transition = getComputedStyle(n).transitionDuration;
        } else if (style === "ring") {
            const f = $("fill");
            const cs = getComputedStyle(f);
            out.frac = parseFloat(cs.strokeDasharray) / 100;
            out.shown = Number(cs.opacity);
            out.color = cs.stroke;
            out.transition = cs.transitionDuration;
        } else {
            const f = $("fill");
            // drawn height (after scaleY) / the full tube in screen px
            const full = Number(f.getAttribute("height")) * f.ownerSVGElement.getScreenCTM().d;
            out.frac = f.getBoundingClientRect().height / full;
            out.shown = out.frac > 0.005 ? 1 : 0;
            out.color = getComputedStyle($("tube-s1")).stopColor;
            out.transition = getComputedStyle(f).transitionDuration;
        }
        return out;
    }, kind);
}

const FUEL = (pct, extra) => Object.assign({ source: "sensor", pct, reserve_pct: 12.7, amber_pct: 24.7,
                                             range_km: Math.round(pct * 0.63 / 6.2 * 10) * 10,
                                             range_basis: "log", range_approx: false }, extra || {});
const COOL = (c, extra) => Object.assign({ source: "sensor", c }, extra || {});
// [label, payload, fuel level, coolant level]
const STATES = [
    ["normal", { fuel: FUEL(62), coolant: COOL(90) }, "ok", "ok"],
    ["cold", { fuel: FUEL(21), coolant: COOL(52) }, "warn", "cold"],
    ["warn", { fuel: FUEL(9), coolant: COOL(108) }, "bad", "bad"],
    ["missing", { fuel: { source: "none", pct: null }, coolant: { source: "none", c: null } }, "none", "none"],
];
const ARC_A0 = 144, ARC_SPAN = 252;            // degrees, screens/main.js ARC (0.8π → 2.2π)
const norm = (a) => ((a % 360) + 360) % 360;
const angDiff = (a, b) => { const d = Math.abs(norm(a) - norm(b)); return Math.min(d, 360 - d); };

function checkGeometry(tag, kind, l, frac) {
    if (l.style === "arc") {
        const want = ARC_A0 + frac * ARC_SPAN;
        if (angDiff(l.angle, want) > 3) fail(`${tag}: ${kind} needle at ${l.angle.toFixed(1)}°, want ${want.toFixed(1)}°`);
    } else {
        const min = l.style === "ring" ? 0.005 : 0;   // the ring keeps a round dot
        if (Math.abs(Math.max(l.frac, min) - Math.max(frac, min)) > 0.025) {
            fail(`${tag}: ${kind} ${l.style} fill ${l.frac.toFixed(3)}, want ${frac.toFixed(3)}`);
        }
    }
}

function checkLook(tag, kind, l, level, frac) {
    if (l.level !== level) fail(`${tag}: ${kind} level ${l.level}, want ${level}`);
    if (level === "none") {
        if (l.shown > 0.01) fail(`${tag}: ${kind} shows a value without data`);
        if (l.value !== "—" || l.note !== "brak danych") fail(`${tag}: ${kind} no data shows ${l.value} / ${l.note}`);
        if (l.range) fail(`${tag}: range without data: ${l.range}`);
        for (const [k, z] of Object.entries(l.zones)) {
            if (z.op > 0.5) fail(`${tag}: ${kind} zone ${k} lit without data`);
        }
        return;
    }
    checkGeometry(tag, kind, l, frac);
    // colour per zone: the active segment / strip lit in its colour, the rest dimmed
    for (const [k, z] of Object.entries(l.zones)) {
        if (z.color !== RGB[k]) fail(`${tag}: ${kind} zone ${k} colour ${z.color}`);
        const lit = k === level;
        if (lit && z.op < 0.99) fail(`${tag}: ${kind} active zone ${k} dimmed (${z.op})`);
        if (!lit && z.op > 0.5) fail(`${tag}: ${kind} zone ${k} lit (${z.op}) at ${level}`);
    }
    if (l.style !== "ring" && !(level in l.zones)) fail(`${tag}: ${kind} no zone segment for ${level}`);
    if (l.color !== null && l.color !== RGB[level]) fail(`${tag}: ${kind} fill colour ${l.color}, want ${RGB[level]}`);
    if ((level === "warn" || level === "bad") && l.valContrast < 4.5) {
        fail(`${tag}: ${kind} value contrast ${l.valContrast.toFixed(2)}`);
    }
    if (l.iconContrast < 3) fail(`${tag}: ${kind} icon contrast ${l.iconContrast.toFixed(2)}`);
    const want = level === "bad" ? "a1-gauge-pulse" : "none";
    if (l.anim !== want) fail(`${tag}: ${kind} icon animation ${l.anim}, want ${want}`);
    if (kind === "fuel" && level === "bad" && !l.note.startsWith("rezerwa")) fail(`${tag}: fuel note ${l.note}`);
    if (kind === "coolant" && level === "bad" && l.note !== "przegrzanie!") fail(`${tag}: coolant note ${l.note}`);
}

async function run(browser, theme, shotDir, W, H) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, errors, W, H);
    const tag = `${theme} ${W}x${H}`;
    const shot = async (name) => {
        if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_${theme}_${W}x${H}_${name}.png`) });
    };

    // Appbar logo: its black PNG background must not hang below the bar
    // (it showed as a black strip under the logo on the light modern theme).
    const logo = await page.evaluate(() => {
        const clip = document.querySelector(".appbar-logo-clip");
        const bar = clip && clip.closest("header");
        if (!clip || !bar) return null;
        const c = clip.getBoundingClientRect(), b = bar.getBoundingClientRect();
        return { bottom: c.bottom, barBottom: b.bottom,
                 overflow: getComputedStyle(clip).overflow };
    });
    if (!logo) fail(`${tag}: appbar logo wrapper missing`);
    if (logo.overflow !== "hidden") fail(`${tag}: logo wrapper does not clip (${logo.overflow})`);
    if (logo.bottom > logo.barBottom + 0.5) {
        fail(`${tag}: logo hangs below the appbar (${logo.bottom} > ${logo.barBottom})`);
    }

    // Old-style payload: fuel_level 50 default, no a1_gauges → no data.
    await push(page, { fuel_level: 50, coolant_temp: 0 });
    await page.waitForTimeout(150);
    let g = await layout(page);
    if (g.style.join() !== `${STYLE[theme]},${STYLE[theme]}`) fail(`${tag}: renderer ${g.style}`);
    const dialRef = [g.fuelDial, g.coolantDial];
    const checkLayout = (g, what) => {
        if (g.scrollW > g.vw) fail(`${tag} ${what}: horizontal scroll ${g.scrollW} > ${g.vw}`);
        for (const k of ["fuel", "coolant"]) {
            const b = g[k];
            if (b.l < 0 || b.r > g.vw) fail(`${tag} ${what}: ${k} gauge off screen ${JSON.stringify(b)}`);
            if (b.t < g.main.t - 1 || b.b > g.main.b + 1) fail(`${tag} ${what}: ${k} gauge outside content area`);
            const d = g[k + "Dial"];
            if (STYLE[theme] === "tube" ? d.h < 150 : d.w < 100) fail(`${tag} ${what}: ${k} dial too small ${JSON.stringify(d)}`);
        }
        if (g.overflow.length) fail(`${tag} ${what}: overflow: ${g.overflow.join("; ")}`);
        if (!g.card) fail(`${tag}: media card not found`);
        if (g.fuel.r > g.card.l + 0.5) fail(`${tag} ${what}: fuel gauge overlaps card (${g.fuel.r} > ${g.card.l})`);
        if (g.coolant.l < g.card.r - 0.5) fail(`${tag} ${what}: coolant gauge overlaps card (${g.coolant.l} < ${g.card.r})`);
        if (g.card.r - g.card.l < 560) fail(`${tag} ${what}: media card shrank to ${g.card.r - g.card.l}px`);
        // No layout shift: the dials stay where they were with no data.
        ["fuelDial", "coolantDial"].forEach((k, i) => {
            const a = g[k], b = dialRef[i];
            if (Math.abs(a.t - b.t) > 0.5 || Math.abs(a.h - b.h) > 0.5 || Math.abs(a.l - b.l) > 0.5) {
                fail(`${tag} ${what}: ${k} moved ${JSON.stringify(b)} → ${JSON.stringify(a)}`);
            }
        });
        if (Math.abs(g.fuelDial.t - g.coolantDial.t) > 0.5) fail(`${tag} ${what}: dials not aligned`);
    };
    checkLayout(g, "no data");
    for (const k of ["fuel", "coolant"]) checkLook(`${tag} no data`, k, await look(page, k), "none", 0);

    // Smooth move: with transitions on, the needle / fill is still on its
    // way 150 ms after a new value and there after the .6 s transition.
    await push(page, { a1_gauges: { fuel: FUEL(62), coolant: COOL(90) } });
    await page.waitForTimeout(40);
    await push(page, { a1_gauges: { fuel: FUEL(20), coolant: COOL(120) } });
    await page.waitForTimeout(150);
    let mid = await look(page, "coolant");
    if (!/0\.6s/.test(mid.transition)) fail(`${tag}: no transition on the dial (${mid.transition})`);
    await page.waitForTimeout(900);
    let end = await look(page, "coolant");
    checkGeometry(`${tag} after transition`, "coolant", end, 80 / 90);
    end = await look(page, "fuel");
    checkGeometry(`${tag} after transition`, "fuel", end, 0.2);

    // The state matrix, colours only: no transitions, so what is read is final.
    await page.addStyleTag({ content: ".a1-gauge * { transition: none !important; }" });
    for (const [name, a1, fl, cl] of STATES) {
        await push(page, { a1_gauges: a1 });
        await page.waitForTimeout(80);
        const what = `${tag} ${name}`;
        const fuel = await look(page, "fuel");
        checkLook(what, "fuel", fuel, fl, (a1.fuel.pct || 0) / 100);
        checkLook(what, "coolant", await look(page, "coolant"), cl, a1.coolant.c ? (a1.coolant.c - 40) / 90 : 0);
        if (fl !== "none" && fuel.range !== `zasięg ~${a1.fuel.range_km} km`) fail(`${what}: range "${fuel.range}"`);
        if (fl !== "none" && fuel.rangeContrast < 4.5) fail(`${what}: range contrast ${fuel.rangeContrast.toFixed(2)}`);
        checkLayout(await layout(page), name);
        await shot(name);
    }

    // The refuel-log estimate: marked (dashed, "szac."), range approximate.
    await push(page, { a1_gauges: { fuel: { source: "estimate", pct: 12, litres: 7, reserve_pct: 12.7,
                                            range_km: 100, range_approx: true },
                                    coolant: COOL(108, { source: "gauge", approx: true }) } });
    await page.waitForTimeout(80);
    let l = await look(page, "fuel");
    if (l.estimate !== "1" || l.note !== "rezerwa · szac. 7 l") fail(`${tag}: estimate ${l.estimate} ${l.note}`);
    if (l.range !== "zasięg ~100 km · szac.") fail(`${tag}: approximate range "${l.range}"`);
    if (l.level !== "bad") fail(`${tag}: estimate level ${l.level}`);
    checkLayout(await layout(page), "estimate");
    // Only the track / outline / hairline is dashed: the zone segments and
    // the fill stay solid (a dashed 12 px arc segment reads as stripes).
    const dash = await page.evaluate(() => {
        const r = document.getElementById("a1-fuel-gauge");
        const dashed = (e) => { const d = getComputedStyle(e).strokeDasharray; return d && d !== "none"; };
        const est = [...r.querySelectorAll(".a1g-est")];
        const hair = r.querySelector(".a1g-esthair");
        return { est: est.length, estDashed: est.every(dashed),
                 zonesDashed: [...r.querySelectorAll(".a1g-zone")].some(dashed),
                 hair: hair ? Number(getComputedStyle(hair).opacity) : null };
    });
    if (!dash.est || !dash.estDashed) fail(`${tag}: estimate not dashed ${JSON.stringify(dash)}`);
    if (dash.zonesDashed) fail(`${tag}: estimate dashes the zone segments`);
    if (STYLE[theme] === "arc" && !(dash.hair > 0.5)) fail(`${tag}: no estimate hairline (${dash.hair})`);
    await shot("estimate");
    await push(page, { a1_gauges: { fuel: FUEL(9) } });
    await page.waitForTimeout(80);
    const hairOff = await page.evaluate(() => {
        const h = document.querySelector("#a1-fuel-gauge .a1g-esthair");
        return h ? Number(getComputedStyle(h).opacity) : 0;
    });
    if (hairOff > 0.01) fail(`${tag}: estimate hairline shown for a sensor reading`);
    // Coolant zones from the payload (config a1_gauges.coolant): 103 °C is
    // green with warn 104; the segments follow the new thresholds.
    await push(page, { a1_gauges: { coolant: COOL(103, { zones: { cold: 60, warming: 80, warn: 104, hot: 108 } }) } });
    await page.waitForTimeout(80);
    l = await look(page, "coolant");
    if (l.level !== "ok" || (l.style !== "ring" && l.zones.ok.op < 0.99)) fail(`${tag}: payload zones → ${l.level}`);

    // Reduced motion: red stays red, but nothing pulses or eases.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await push(page, { a1_gauges: { coolant: COOL(112) } });
    await page.waitForTimeout(60);
    l = await look(page, "coolant");
    if (l.level !== "bad" || l.anim !== "none") fail(`${tag}: reduced motion ${l.level} ${l.anim}`);
    await page.emulateMedia({ reducedMotion: null });

    if (errors.length) fail(`${tag}: page errors: ${errors.join("; ")}`);
    await ctx.close();
}

// Runtime theme change: the gauges switch renderer and keep their values.
async function themeSwitch(browser, W, H) {
    const errors = [];
    const { ctx, page } = await open(browser, "heritage", errors, W, H);
    await page.addStyleTag({ content: ".a1-gauge * { transition: none !important; }" });
    const payload = { a1_gauges: { fuel: FUEL(62), coolant: COOL(108) } };
    await push(page, payload);
    for (const theme of ["modern", "autodelta", "heritage"]) {
        await page.evaluate((t) => App.setTheme(t), theme);
        await page.waitForSelector(`#a1-fuel-gauge[data-style="${STYLE[theme]}"] svg`);
        await push(page, payload);
        await page.waitForTimeout(80);
        const tag = `switch to ${theme} ${W}x${H}`;
        const fuel = await look(page, "fuel");
        checkLook(tag, "fuel", fuel, "ok", 0.62);
        checkLook(tag, "coolant", await look(page, "coolant"), "bad", 68 / 90);
        if (fuel.style !== STYLE[theme]) fail(`${tag}: style ${fuel.style}`);
    }
    if (errors.length) fail(`theme switch: page errors: ${errors.join("; ")}`);
    await ctx.close();
}

// Interface scale (Settings → "Skala interfejsu", live via BCMRootFont):
// the autodelta tube's scale labels grow with --ui-k like the value text
// (the tube is drawn in px, so its labels do not scale on their own) and
// nothing sticks out of the column.
async function uiScale(browser, W, H, shotDir) {
    const errors = [];
    const { ctx, page } = await open(browser, "autodelta", errors, W, H);
    await page.addStyleTag({ content: ".a1-gauge * { transition: none !important; }" });
    for (const scale of [1, 1.5, 0.8, 1.1]) {
        const k = await page.evaluate((s) => window.BCMRootFont.setScale(s).k, scale);
        await push(page, { a1_gauges: { fuel: FUEL(9), coolant: COOL(108) } });
        await page.waitForTimeout(80);
        const tag = `autodelta ${W}x${H} ui_scale ${scale} (k ${k})`;
        const m = await page.evaluate(() => {
            const t = document.querySelector("#a1-coolant-dial text");
            const tube = document.querySelector("#a1-coolant-dial .a1g-est").getBoundingClientRect();
            const strip = document.querySelector("#a1-coolant-dial .a1g-zone").getBoundingClientRect();
            const lab = t.getBoundingClientRect();
            return { fs: parseFloat(getComputedStyle(t).fontSize) * t.ownerSVGElement.getScreenCTM().d,
                     nan: document.getElementById("a1-coolant-dial").innerHTML.includes("NaN"),
                     stripGap: strip.left - tube.right, labGap: tube.left - lab.right };
        });
        if (m.nan) fail(`${tag}: NaN in the tube SVG`);
        if (Math.abs(m.fs - 11 * k) > 0.6) fail(`${tag}: tube label ${m.fs.toFixed(1)} px, want ${(11 * k).toFixed(1)}`);
        // zone strip just right of the tube, labels just left of it
        if (!(m.stripGap > 0 && m.stripGap < 12 * k)) fail(`${tag}: zone strip ${m.stripGap.toFixed(1)} px from the tube`);
        if (!(m.labGap > 0 && m.labGap < 16 * k)) fail(`${tag}: labels ${m.labGap.toFixed(1)} px from the tube`);
        const g = await layout(page);
        if (g.overflow.length) fail(`${tag}: overflow: ${g.overflow.join("; ")}`);
        if (g.scrollW > g.vw) fail(`${tag}: horizontal scroll ${g.scrollW} > ${g.vw}`);
        if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_autodelta_${W}x${H}_scale${scale}.png`) });
    }
    if (errors.length) fail(`ui scale: page errors: ${errors.join("; ")}`);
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
    if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
    try {
        for (const [w, h] of [[1024, 600], [1540, 720]]) {
            for (const theme of ["heritage", "modern", "autodelta"]) await run(browser, theme, shotDir, w, h);
        }
        await themeSwitch(browser, 1024, 600);
        for (const [w, h] of [[1024, 600], [1540, 720]]) await uiScale(browser, w, h, shotDir);
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
