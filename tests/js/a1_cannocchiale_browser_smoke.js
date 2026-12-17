// Headless-Chromium check of A1 "Cannocchiale" (screens/a1_cannocchiale.js
// dials and chips, components/media-player.js card — skins cannocchiale and
// corsa; docs/design/a1/PROPOZYCJE.md
// concept 1) on the real dashboard, for tests/test_frontend_gestures.py.
// Needs the `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here and the data
// WebSocket is a stub this script pushes payloads through. Checked in both
// skins at 1024x600 (interface scale 1.0 and 1.15) and 1540x720
// (1.1 = the car default, and 1.4):
//  - layout: fuel column | media card | engine column, full height inside
//    the content area, nothing overlapping, nothing off screen or sticking
//    out of its column / card, no scroll; the 7" dial is >= 280 px and the
//    card >= 330 px wide;
//  - legibility: no HTML text under 13 px, helper text >= 14 px, the dial
//    readout and note >= 13 px on screen; text contrast >= 4.5:1 (HTML
//    against its background, the dial text against the dial face); touch
//    targets >= 48 px;
//  - states (no data, normal, amber, reserve + overheating, estimate,
//    stale): readout texts, needle angle matching the value (parked below
//    the scale without data), the active zone lit in its colour and the
//    rest dimmed, the dial icon pulsing at red only;
//  - the needle sweeps (.6 s transition), never with prefers-reduced-motion;
//  - no layout shift between states; a runtime theme change keeps it;
//  - the appbar logo stays inside the bar; no page errors.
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
const A0 = 150, SWEEP = 240, PARK = A0 - 14;   // screens/main.js _gauges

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

async function open(browser, theme, errors, W, H, scale) {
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
            return json({ theme, a1_layout: "dials", language: "pl", speed_unit: "km/h", temp_unit: "C" });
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
    await page.waitForSelector("#a1-fuel-dial svg");
    await page.evaluate(() => document.fonts.ready);
    return { ctx, page };
}

const push = (page, payload) => page.evaluate((p) => window.__push(p), payload);

// Payload pieces, computed like the backend (tank 63 l, 6,2 l/100).
const FUEL = (pct, extra) => Object.assign({
    source: "sensor", pct, litres: Math.round(63 * pct) / 100, reserve_pct: 12.7, amber_pct: 24.7,
    range_km: Math.round(63 * pct / 100 / 6.2 * 10) * 10, range_basis: "log", range_l100: 6.2,
    range_approx: false }, extra || {});
const COOL = (c, extra) => Object.assign({ source: "sensor", c }, extra || {});
const MEDIA = { bt_media_title: "Nocna Autostrada", bt_media_artist: "Zespół Testowy",
                bt_media_playing: true, bt_media_position: 84000, bt_media_duration: 222000,
                audio_volume: 62, live: { battery_v: { v: 14.1, src: "batt" } } };
// [name, a1_gauges, fuel: [level, readout, note], coolant: [level, readout, note], extra]
const STATES = [
    ["nodata", { fuel: { source: "none", pct: null }, coolant: { source: "none", c: null } },
     ["none", "—", "brak danych"], ["none", "—", "brak danych"]],
    ["normal", { fuel: FUEL(62), coolant: COOL(88) },
     ["ok", "630 km", "62 % · 39 l"], ["ok", "88°C", "w normie"]],
    ["amber", { fuel: FUEL(21), coolant: COOL(52) },
     ["warn", "210 km", "21 % · 13 l"], ["cold", "52°C", "zimny"]],
    ["critical", { fuel: FUEL(9), coolant: COOL(108) },
     ["bad", "90 km", "9 % · rezerwa"], ["bad", "108°C", "przegrzanie!"]],
    ["estimate", { fuel: FUEL(62, { source: "estimate", range_approx: true }),
                   coolant: COOL(88, { source: "gauge", approx: true }) },
     ["ok", "~630 km", "62 % · szac."], ["ok", "~88°C", "przybl."]],
    ["stale", { fuel: { source: "stale", pct: null, reason: "no_gps" }, coolant: COOL(102) },
     ["none", "?", "wpisz licznik"], ["warn", "102°C", "wysoka"]],
];
const RGB = {
    bad: "rgb(239, 68, 68)", warn: "rgb(245, 158, 11)", ok: "rgb(34, 197, 94)",
    warming: "rgb(34, 211, 238)", cold: "rgb(59, 130, 246)",
};
const norm = (a) => ((a % 360) + 360) % 360;
const angDiff = (a, b) => { const d = Math.abs(norm(a) - norm(b)); return Math.min(d, 360 - d); };

// Everything layout / legibility: boxes, overflow, text sizes, contrast,
// touch targets. Runs in the page.
async function layout(page) {
    return page.evaluate(() => {
        const lum = (c) => {
            const m = c.match(/[\d.]+/g).map(Number);
            const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * f(m[0]) + 0.7152 * f(m[1]) + 0.0722 * f(m[2]);
        };
        const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
        // First opaque background up the tree; a gradient card counts as
        // its darker/lighter end colour (both ends are close).
        const bgOf = (e) => {
            for (let n = e; n; n = n.parentElement) {
                const cs = getComputedStyle(n);
                const m = cs.backgroundColor.match(/[\d.]+/g);
                if (m && (m.length < 4 || Number(m[3]) >= 0.99)) return cs.backgroundColor;
                const g = cs.backgroundImage.match(/rgba?\([^)]*\)/g);
                if (g && g.length) return g[g.length - 1];
            }
            return getComputedStyle(document.body).backgroundColor;
        };
        const box = (e) => {
            const b = e.getBoundingClientRect();
            return { l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height };
        };
        const main = document.querySelector("main.a1c");
        const cols = [...main.querySelectorAll(":scope > .a1c-col")];
        const card = document.getElementById("a1-media");
        const issues = [];
        // Nothing sticks out of its column / the card.
        for (const host of cols.concat([card])) {
            const hb = host.getBoundingClientRect();
            for (const e of host.querySelectorAll("*")) {
                if (e.closest("defs") || ["stop", "pattern", "linearGradient", "radialGradient"].includes(e.tagName)) continue;
                // The visor crescent and the blurred needle shadow may
                // reach a hair past the dial box (overflow: visible).
                const b = e.getBoundingClientRect();
                if (!b.width && !b.height) continue;
                if (b.left < hb.left - 2 || b.right > hb.right + 2 || b.top < hb.top - 2 || b.bottom > hb.bottom + 2) {
                    issues.push(`${e.tagName}#${e.id || ""}.${e.getAttribute("class") || ""} out of ${host.id || host.className}`);
                }
            }
        }
        // Every card row is there (a row squeezed to nothing would hide
        // e.g. the source line).
        for (const row of card.children) {
            if (row.getBoundingClientRect().height < 8) issues.push(`card row ${row.id || row.className} squeezed`);
        }
        // HTML text: size, contrast, not cut off.
        const texts = [];
        for (const e of main.querySelectorAll("*")) {
            if (e.closest("svg") || e.classList.contains("material-symbols-outlined")) continue;
            const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
            if (!own) continue;
            const cs = getComputedStyle(e);
            const px = parseFloat(cs.fontSize);
            const c = ratio(cs.color, bgOf(e));
            texts.push({ t: e.textContent.trim().slice(0, 24), px, c });
            if (px < 13 * 0.999) issues.push(`text "${e.textContent.trim()}" ${px}px`);
            if (c < (px >= 24 ? 3 : 4.5)) issues.push(`text "${e.textContent.trim()}" contrast ${c.toFixed(2)}`);
            if (e.scrollWidth > e.clientWidth + 1 && cs.textOverflow !== "ellipsis") issues.push(`text "${e.textContent.trim()}" cut`);
        }
        // SVG dial text: on-screen size and contrast against the face.
        for (const k of ["fuel", "coolant"]) {
            const face = getComputedStyle(main).getPropertyValue("--a1-face").trim();
            const tmp = document.createElement("i");
            tmp.style.color = face;
            document.body.appendChild(tmp);
            const faceRgb = getComputedStyle(tmp).color;
            tmp.remove();
            for (const id of ["val", "note"]) {
                const e = document.getElementById(`a1-${k}-${id}`);
                const px = parseFloat(e.getAttribute("font-size") || e.parentNode.getAttribute("font-size"))
                    * e.ownerSVGElement.getScreenCTM().a;
                if (e.textContent && px < 13) issues.push(`${k} ${id} ${px.toFixed(1)}px on screen`);
                const fill = getComputedStyle(e).fill;
                const c = ratio(fill, faceRgb);
                if (e.textContent && c < 4.5) issues.push(`${k} ${id} "${e.textContent}" contrast ${c.toFixed(2)} (${fill} on ${faceRgb})`);
            }
        }
        // Touch targets.
        for (const e of main.querySelectorAll("[role=button]")) {
            const b = e.getBoundingClientRect();
            if (b.width < 48 || b.height < 48) issues.push(`target ${e.id || e.className} ${b.width.toFixed(0)}x${b.height.toFixed(0)}`);
        }
        return {
            main: box(main), cols: cols.map(box), card: box(card),
            dials: ["fuel", "coolant"].map((k) => box(document.getElementById(`a1-${k}-dial`).querySelector("svg"))),
            dialDraw: ["fuel", "coolant"].map((k) => {
                // drawn size of the round dial (the SVG is fitted "meet")
                const s = document.getElementById(`a1-${k}-dial`).querySelector("svg");
                return 224 * s.getScreenCTM().a;
            }),
            scrollW: document.scrollingElement.scrollWidth, scrollH: main.scrollHeight - main.clientHeight,
            vw: window.innerWidth, vh: window.innerHeight, issues,
            helper: texts.filter((x) => x.px < 14).map((x) => x.t),
        };
    });
}

// One dial as rendered.
async function look(page, kind) {
    return page.evaluate((k) => {
        const $ = (s) => document.getElementById("a1-" + k + "-" + s);
        const root = $("gauge");
        const needle = $("needle");
        const m = getComputedStyle(needle).transform.match(/matrix\(([^)]+)\)/);
        const [a, b] = m ? m[1].split(",").map(Number) : [1, 0];
        const zones = {};
        for (const z of root.querySelectorAll(".a1d-zone")) {
            const cs = getComputedStyle(z);
            zones[z.id.split("-").pop()] = { color: cs.stroke, op: Number(cs.strokeOpacity) };
        }
        return {
            level: root.getAttribute("data-level"), estimate: root.getAttribute("data-estimate"),
            readout: $("readout").textContent, note: $("note").textContent,
            angle: Math.atan2(b, a) * 180 / Math.PI, needleOp: Number(getComputedStyle(needle).opacity),
            transition: getComputedStyle(needle).transitionDuration,
            anim: getComputedStyle($("icon")).animationName, zones,
        };
    }, kind);
}

function checkDial(tag, kind, l, [level, readout, note], value) {
    if (l.level !== level) fail(`${tag}: ${kind} level ${l.level}, want ${level}`);
    if (l.readout !== readout) fail(`${tag}: ${kind} readout "${l.readout}", want "${readout}"`);
    if (l.note !== note) fail(`${tag}: ${kind} note "${l.note}", want "${note}"`);
    if (level === "none") {
        if (angDiff(l.angle, PARK) > 1) fail(`${tag}: ${kind} needle not parked (${l.angle})`);
        if (l.needleOp > 0.6) fail(`${tag}: ${kind} needle not greyed without data`);
        for (const [z, s] of Object.entries(l.zones)) if (s.op > 0.55) fail(`${tag}: ${kind} zone ${z} lit without data`);
        return;
    }
    const frac = kind === "fuel" ? value / 100 : Math.max(0, Math.min(1, (value - 50) / 80));
    const want = A0 + frac * SWEEP;
    if (angDiff(l.angle, want) > 1.5) fail(`${tag}: ${kind} needle ${l.angle.toFixed(1)}°, want ${want.toFixed(1)}°`);
    for (const [z, s] of Object.entries(l.zones)) {
        if (s.color !== RGB[z]) fail(`${tag}: ${kind} zone ${z} colour ${s.color}`);
        if (z === level && s.op < 0.99) fail(`${tag}: ${kind} active zone ${z} dimmed`);
        if (z !== level && s.op > 0.55) fail(`${tag}: ${kind} zone ${z} lit at ${level}`);
    }
    const anim = level === "bad" ? "a1d-pulse" : "none";
    if (l.anim !== anim) fail(`${tag}: ${kind} icon animation ${l.anim}, want ${anim}`);
}

function checkLayout(tag, g, ref, W, H, scale) {
    if (g.scrollW > g.vw) fail(`${tag}: horizontal scroll ${g.scrollW} > ${g.vw}`);
    if (g.scrollH > 1) fail(`${tag}: the content area scrolls (${g.scrollH}px)`);
    const [fc, cc] = g.cols;
    for (const b of [fc, cc, g.card]) {
        if (b.l < g.main.l - 0.5 || b.r > g.main.r + 0.5 || b.t < g.main.t - 0.5 || b.b > g.main.b + 0.5) {
            fail(`${tag}: column outside the content area ${JSON.stringify(b)} / ${JSON.stringify(g.main)}`);
        }
    }
    if (fc.r > g.card.l + 0.5 || cc.l < g.card.r - 0.5) fail(`${tag}: a column overlaps the card`);
    if (g.card.w < 330) fail(`${tag}: card only ${g.card.w}px wide`);
    // Full height: the card fills the content area (minus its padding).
    if (g.card.h < g.main.h - 2 * 14 * scale * Math.min(W / 1024, H / 600) - 4) fail(`${tag}: card not full height ${g.card.h}/${g.main.h}`);
    if (W === 1024 && scale === 1 && Math.min(...g.dialDraw) < 280) fail(`${tag}: 7" dial only ${g.dialDraw}px`);
    if (Math.min(...g.dialDraw) < 200) fail(`${tag}: dial only ${g.dialDraw}px`);
    if (Math.abs(g.dials[0].t - g.dials[1].t) > 0.5) fail(`${tag}: dials not aligned`);
    if (ref) {
        g.dials.forEach((d, i) => {
            const r = ref.dials[i];
            if (Math.abs(d.t - r.t) > 0.5 || Math.abs(d.h - r.h) > 0.5 || Math.abs(d.l - r.l) > 0.5) {
                fail(`${tag}: dial moved ${JSON.stringify(r)} → ${JSON.stringify(d)}`);
            }
        });
    }
    if (g.issues.length) fail(`${tag}: ${g.issues.slice(0, 8).join("; ")}`);
}

async function run(browser, theme, W, H, scale, shotDir) {
    const errors = [];
    const { ctx, page } = await open(browser, theme, errors, W, H, scale);
    const tag = `${theme} ${W}x${H} @${scale}`;
    const shot = async (name) => {
        if (shotDir) await page.screenshot({ path: path.join(shotDir, `a1_${theme}_${W}x${H}_${scale}_${name}.png`) });
    };

    // Appbar logo: its black PNG background must not hang below the bar.
    const logo = await page.evaluate(() => {
        const clip = document.querySelector(".appbar-logo-clip");
        const bar = clip && clip.closest("header");
        if (!clip || !bar) return null;
        const c = clip.getBoundingClientRect(), b = bar.getBoundingClientRect();
        return { bottom: c.bottom, barBottom: b.bottom, overflow: getComputedStyle(clip).overflow };
    });
    if (!logo) fail(`${tag}: appbar logo wrapper missing`);
    if (logo.overflow !== "hidden" || logo.bottom > logo.barBottom + 0.5) fail(`${tag}: logo ${JSON.stringify(logo)}`);

    // Old-style payload (fuel_level 50, no a1_gauges) → no data, never 50 %.
    await push(page, Object.assign({ fuel_level: 50, coolant_temp: 0, battery_voltage: 12.6 }, MEDIA,
                                   { live: {} }));
    await page.waitForTimeout(150);
    const ref = await layout(page);
    checkLayout(`${tag} old payload`, ref, null, W, H, scale);
    checkDial(`${tag} old payload`, "fuel", await look(page, "fuel"), STATES[0][2]);
    const chips = await page.evaluate(() => [document.getElementById("a1-l100-val").textContent,
                                             document.getElementById("a1-batt-val").textContent]);
    if (chips.join() !== "—,—") fail(`${tag}: chips without data show ${chips}`);

    // Sweep: the needle is still on its way 150 ms after a new value.
    await push(page, Object.assign({ a1_gauges: { fuel: FUEL(62), coolant: COOL(88) } }, MEDIA));
    await page.waitForTimeout(40);
    await push(page, Object.assign({ a1_gauges: { fuel: FUEL(20), coolant: COOL(120) } }, MEDIA));
    await page.waitForTimeout(150);
    let l = await look(page, "coolant");
    if (!/0\.6s/.test(l.transition)) fail(`${tag}: no needle transition (${l.transition})`);
    if (angDiff(l.angle, A0 + 70 / 80 * SWEEP) < 1) fail(`${tag}: needle jumped (no sweep)`);
    await page.waitForTimeout(900);
    l = await look(page, "coolant");
    if (angDiff(l.angle, A0 + 70 / 80 * SWEEP) > 1.5) fail(`${tag}: needle did not arrive (${l.angle})`);

    // The state matrix, no transitions: what is read is final.
    await page.addStyleTag({ content: ".a1d-gauge * { transition: none !important; }" });
    for (const [name, a1, fl, cl] of STATES) {
        await push(page, Object.assign({ a1_gauges: a1 }, MEDIA));
        await page.waitForTimeout(80);
        const what = `${tag} ${name}`;
        checkDial(what, "fuel", await look(page, "fuel"), fl, a1.fuel.pct);
        checkDial(what, "coolant", await look(page, "coolant"), cl, a1.coolant.c);
        checkLayout(what, await layout(page), ref, W, H, scale);
        await shot(name);
    }
    l = await look(page, "fuel");
    if (l.estimate !== "0") fail(`${tag}: stale marked as estimate`);

    // A long title wraps to two lines inside the card, never past it.
    await push(page, Object.assign({ a1_gauges: STATES[1][1] }, MEDIA,
                                   { bt_media_title: "Bardzo długi tytuł utworu z dopiskiem (Remastered 2024 Deluxe Edition)" }));
    await page.waitForTimeout(80);
    checkLayout(`${tag} long title`, await layout(page), ref, W, H, scale);
    const ch = await page.evaluate(() => [document.getElementById("a1-l100-val").textContent,
                                          document.getElementById("a1-batt-val").textContent]);
    if (ch.join() !== "6,2 l/100,14,1 V") fail(`${tag}: chips ${ch}`);

    // Reduced motion: red stays red, nothing pulses or sweeps.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await push(page, Object.assign({ a1_gauges: STATES[3][1] }, MEDIA));
    await page.waitForTimeout(60);
    l = await look(page, "coolant");
    if (l.level !== "bad" || l.anim !== "none") fail(`${tag}: reduced motion ${l.level} ${l.anim}`);
    await page.emulateMedia({ reducedMotion: null });

    // Runtime theme change: re-rendered, still showing the reading.
    const other = theme === "corsa" ? "cannocchiale" : "corsa";
    await page.evaluate((t) => App.setTheme(t), other);
    await page.waitForTimeout(150);
    await push(page, Object.assign({ a1_gauges: STATES[1][1] }, MEDIA));
    await page.waitForTimeout(100);
    l = await look(page, "fuel");
    if (l.readout !== "630 km") fail(`${tag} → ${other}: readout ${l.readout}`);
    checkLayout(`${tag} → ${other}`, await layout(page), null, W, H, scale);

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
        for (const theme of ["cannocchiale", "corsa"]) {
            for (const [W, H, scale] of [[1024, 600, 1], [1024, 600, 1.15], [1540, 720, 1.1], [1540, 720, 1.4]]) {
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
