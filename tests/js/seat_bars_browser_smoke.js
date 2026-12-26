// Headless-Chromium check of the seat bars and the balloon with the levels
// (modules.seat_climate: components/seat_bars.js, css/seat_bars.css,
// BCMRootFont.setBars) on the real dashboard, for tests/test_seat_climate.py.
// Without playwright / Chromium it prints "SKIP: <reason>" and exits 0.
//
// Every request is answered here; the data WebSocket is a stub. Checked:
//  - 1520x720 "fixed": bars 120 px, #app exactly 1280x720 between them, A1
//    in every theme and A2 stay inside; the left bar opens the left seat;
//  - 1024x600 "slide": off screen until the NavBar shows, then a tap opens
//    the balloon; the content keeps the full width;
//  - balloon: heat posts {heat}, cooling "Razem" posts both zones, "Osobno"
//    one zone; heat clears cooling at once; ≥ 48 px targets, all visible;
//  - a refused POST rolls back and says so; offline: only "off" enabled;
//  - unknown fault codes never reach the DOM; module off / other host: none.
// SHOTS=<dir> also writes screenshots (deviceScaleFactor 2).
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
const SHOTS = process.env.SHOTS || "";
const THEMES = ["heritage", "modern", "autodelta", "cannocchiale", "studio", "corsa"];
const MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".ttf": "font/ttf", ".woff2": "font/woff2",
    ".woff": "font/woff",
};

function check(ok, msg) { if (!ok) throw new Error(msg); }

function stubWebSocket() {
    window.__ws = [];
    window.WebSocket = class {
        constructor(url) { this.url = url; this.readyState = 0; window.__ws.push(this); }
        send() {}
        close() {}
        addEventListener() {}
        removeEventListener() {}
    };
    window.WebSocket.CONNECTING = 0;
    window.WebSocket.OPEN = 1;
    window.__push = (payload) => {
        for (const ws of window.__ws) {
            if (/\/ws$/.test(ws.url) && ws.onmessage) ws.onmessage({ data: JSON.stringify(payload) });
        }
    };
}

const seat = (o) => Object.assign({ heat: 0, back: 0, cushion: 0, temp: 18, fault: "", heat_left_min: null }, o);
function data(mode, width, left, right, status) {
    return {
        ui_theme: undefined, seat_bars: { mode, width },
        seats: { status: status || "ok", left: seat(left), right: seat(right) },
    };
}

async function open(browser, o) {
    const origin = o.origin || "http://localhost:5002";
    const posts = [];
    const errors = [];
    const ctx = await browser.newContext({ viewport: { width: o.w, height: o.h },
                                           deviceScaleFactor: SHOTS ? 2 : 1 });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    const state = { refuse: false };
    await ctx.route("**/*", async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        if (url.origin !== origin) return route.abort();
        const p = url.pathname;
        const json = (obj, status) => route.fulfill({ status: status || 200, contentType: "application/json",
                                                      body: JSON.stringify(obj) });
        if (p === "/api/seats") {
            posts.push(req.postDataJSON());
            return state.refuse ? json({ ok: false, error: "offline" }, 409) : json({ ok: true });
        }
        if (p.startsWith("/api/") || p.startsWith("/bt/") || p.startsWith("/aa/")) {
            return json(p === "/api/boot_mode" ? { boot_mode: "cold" } : {});
        }
        const file = path.resolve(WEB, "." + (p === "/" ? "/index.html" : p));
        if (!file.startsWith(WEB + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
            return route.fulfill({ status: 404, body: "" });
        }
        let body = fs.readFileSync(file);
        // What web_viewer index() writes (seat_bars.inject_into_html).
        if (p === "/" && o.mode) {
            body = String(body).replace(/<html([^>]*)>/,
                `<html$1 data-seat-bars="${o.mode}" data-seat-bars-w="${o.bar}">`);
        }
        return route.fulfill({ status: 200, body, contentType: MIME[path.extname(file)] || "application/octet-stream" });
    });
    await ctx.addInitScript(stubWebSocket);
    await page.goto(origin + "/");
    await page.waitForFunction(() => typeof App !== "undefined" && App.getCurrentScreen
                                     && App.getCurrentScreen() === "a1");
    await page.evaluate(() => {
        if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
        const s = document.getElementById("bcm-splash-overlay");
        if (s) s.remove();
    });
    await page.evaluate(() => document.fonts.ready);
    return { ctx, page, posts, errors, state };
}

const push = (page, payload) => page.evaluate((p) => window.__push(p), payload);
const box = (page, sel) => page.evaluate((s) => {
    const el = document.querySelector(s);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom };
}, sel);
const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };

/** Texts / controls of #app that stick out of it sideways or below. */
const spill = (page) => page.evaluate(() => {
    const a = document.getElementById("app").getBoundingClientRect();
    return [...document.querySelectorAll("#app button, #app span, #app svg, #app h1, #app h2")].filter((el) => {
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height || el.closest("#bcm-navbar")) return false;
        return r.left < a.left - 1 || r.right > a.right + 1;
    }).map((el) => `${el.tagName}.${String(el.className.baseVal || el.className).slice(0, 40)}:${(el.textContent || "").trim().slice(0, 20)}`);
});

/** Every button of the balloon: visible, big enough, itself the tap target. */
async function panelTargets(page, tag) {
    await page.waitForTimeout(200);     // pop-in animation
    const bad = await page.evaluate(() => {
        const p = document.querySelector(".seat-panel").getBoundingClientRect();
        return [...document.querySelectorAll(".seat-panel button")].filter((b) => b.offsetParent).map((b) => {
            const r = b.getBoundingClientRect();
            const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            const ok = r.height >= 48 && r.width >= 48 && b.contains(hit)
                && r.left >= p.left && r.right <= p.right && r.bottom <= p.bottom && p.top >= 0 && p.bottom <= innerHeight;
            return ok ? null : `${b.textContent.trim()} ${Math.round(r.width)}x${Math.round(r.height)}`;
        }).filter(Boolean);
    });
    check(!bad.length, `${tag}: balloon buttons ${bad.join(", ")}`);
    // Dymek ma zostawić widoczną resztę ekranu: ok. 1/3 szerokości.
    const share = (await box(page, ".seat-panel")).w / (await page.evaluate(() => innerWidth));
    check(share <= 0.37, `${tag}: balloon takes ${Math.round(share * 100)} % of the width`);
}
const row = (page, name) => page.locator(".seat-row:visible", { hasText: name });
const step = async (page, name, n) => row(page, name).locator(`[data-n="${n}"]`).click();
const pressed = (page, name) => row(page, name).locator('[aria-pressed="true"]').textContent();

async function fixed(browser) {
    const t = await open(browser, { w: 1520, h: 720, mode: "fixed", bar: 120 });
    const { page, posts } = t;
    const app = await box(page, "#app");
    check(app.x === 120 && app.w === 1280 && app.h === 720, `first paint #app ${JSON.stringify(app)}`);
    const idle = data("fixed", 120, { heat: 2, temp: 34, heat_left_min: 24 }, { back: 3, cushion: 1, temp: 19 }, "simulation");
    await push(page, idle);
    const l = await box(page, '.seat-bar[data-seat="left"]');
    const r = await box(page, '.seat-bar[data-seat="right"]');
    check(l.x === 0 && l.w === 120 && l.h === 720 && r.r === 1520 && r.w === 120, "bars at the edges");
    const over = await page.evaluate(() => [...document.querySelectorAll(".seat-bar")].some((b) =>
        b.scrollHeight > b.clientHeight || b.scrollWidth > b.clientWidth));
    check(!over, "bar content overflows");
    for (const theme of THEMES) {
        await push(page, Object.assign({}, idle, { ui_theme: theme }));
        await page.waitForTimeout(60);
        const out = await spill(page);
        check(!out.length, `A1 ${theme}: outside #app: ${out.slice(0, 4).join(" | ")}`);
        // Klasyczny A1: karta multimediów nad korektorem, obie całe na ekranie.
        const media = await box(page, ".a1-media");
        check(!media || (media.y >= 0 && media.b <= 720), `A1 ${theme}: media ${JSON.stringify(media)}`);
        await shot(page, `a1-${theme}`);
    }
    if (SHOTS) {
        await push(page, Object.assign({}, idle, { ui_theme: "cannocchiale" }));
        await page.click('.seat-bar[data-seat="left"]');
        await page.waitForTimeout(250);
        await shot(page, "dymek-na-ekranie-glownym");
        await page.click(".seat-close");
    }
    await push(page, Object.assign({}, idle, { ui_theme: "heritage" }));
    await page.evaluate(() => App.navigateTo("a2"));
    const canvas = await box(page, "#aa-canvas");
    check(canvas && canvas.x === 120 && canvas.w === 1280, `A2 canvas ${JSON.stringify(canvas)}`);

    // Lewy pasek = lewy fotel.
    await page.click('.seat-bar[data-seat="left"]');
    check(await page.textContent(".seat-title") === "Lewy fotel", "left bar opens the left seat");
    await panelTargets(page, "1520 together");
    check(await page.textContent('[data-part="heat"] [aria-pressed="true"]') === "2", "heat level shown");
    await shot(page, "dymek-lewy-grzanie");
    // Drugi pasek przełącza dymek na drugi fotel; różne strefy = „Osobno”.
    await page.click('.seat-bar[data-seat="right"]');
    check(await page.textContent(".seat-title") === "Prawy fotel", "right bar switches the balloon");
    await panelTargets(page, "1520 split");
    check(await pressed(page, "Oparcie") === "3" && await pressed(page, "Siedzisko") === "1", "zone levels");
    await shot(page, "dymek-prawy-chlodzenie-osobno");
    await step(page, "Siedzisko", 2);
    check(JSON.stringify(posts.pop()) === '{"seat":"right","levels":{"cushion":2}}', "one zone posted");
    await page.click('[data-mode="together"]');
    check(JSON.stringify(posts.pop()) === '{"seat":"right","levels":{"back":3,"cushion":3}}', "together = the higher");
    await page.click('[data-part="heat"] [data-n="1"]');
    check(JSON.stringify(posts.pop()) === '{"seat":"right","levels":{"heat":1}}', "heat posted");
    const attrs = await page.evaluate(() => {
        const b = document.querySelector('.seat-bar[data-seat="right"]');
        return ["heat", "back", "cushion"].map((k) => b.getAttribute("data-" + k)).join("");
    });
    check(attrs === "100", `heat clears cooling at once: ${attrs}`);
    // Odmowa serwera: powrót do prawdziwego stanu i komunikat.
    t.state.refuse = true;
    await page.click('[data-part="heat"] [data-n="3"]');
    await page.waitForFunction(() => /Nie wysłano/.test(document.querySelector(".seat-panel .seat-note").textContent));
    check(await pressed(page, "Oparcie") === "3", "refused tap rolled back");
    // Poza dymkiem = zamknij.
    await page.mouse.click(760, 6);
    check(!(await page.$(".seat-panel")) && !(await page.$(".seat-shade")), "tap outside closes");

    // Awaria i brak sterownika; nieznany kod nie trafia na ekran.
    await push(page, data("fixed", 120, { fault: "RUNAWAY" }, { fault: "<img src=x>" }));
    check(/bezpiecznik/.test(await page.textContent('.seat-bar[data-seat="left"] .seat-note')), "fault text");
    check(await page.textContent('.seat-bar[data-seat="right"] .seat-note') === "", "unknown fault hidden");
    await push(page, data("fixed", 120, {}, {}, "offline"));
    await page.click('.seat-bar[data-seat="left"]');
    const on = await page.evaluate(() => [...document.querySelectorAll(".seat-steps button")]
        .filter((b) => b.offsetParent && !b.disabled).map((b) => b.dataset.n).join(""));
    check(on === "00", `offline: only off enabled, got ${on}`);

    // Moduł wyłączony: ekran wraca do pełnej szerokości.
    await push(page, { seat_bars: { mode: "off", width: 0 }, seats: null });
    check(!(await page.$(".seat-bar, .seat-panel")) && (await box(page, "#app")).w === 1520, "off = full width");
    check(!t.errors.length, "page errors: " + t.errors.join("; "));
    await t.ctx.close();
}

async function slide(browser) {
    const t = await open(browser, { w: 1024, h: 600, mode: "slide", bar: 104 });
    const { page } = t;
    await push(page, data("slide", 104, { heat: 1, temp: 30, heat_left_min: 12 }, { back: 2, cushion: 2 }));
    check((await box(page, "#app")).w === 1024, "slide: content keeps the width");
    await page.waitForTimeout(300);
    check((await box(page, '.seat-bar[data-seat="left"]')).r <= 0, "hidden until the NavBar shows");
    await page.evaluate(() => App.showNavBar());
    await page.waitForTimeout(320);
    const l = await box(page, '.seat-bar[data-seat="left"]');
    const nav = await box(page, "#bcm-navbar");
    check(l.x === 0 && l.b <= nav.y + 1, "bar above the NavBar");
    check(await page.evaluate(() => !!document.elementFromPoint(50, 20).closest(".seat-bar")),
        "bar over the top app bar");
    await shot(page, "7cali-paski");
    await page.click('.seat-bar[data-seat="right"]');
    await page.click('[data-mode="split"]');
    await panelTargets(page, "1024 split");
    await page.evaluate(() => App.hideNavBar());
    await page.waitForTimeout(320);
    check((await box(page, '.seat-bar[data-seat="right"]')).r === 1024, "bar stays with its balloon");
    await shot(page, "7cali-dymek");
    await page.click(".seat-close");
    await page.waitForTimeout(320);
    check((await box(page, '.seat-bar[data-seat="right"]')).x >= 1024, "closing hides the bar");
    check(!t.errors.length, "page errors: " + t.errors.join("; "));
    await t.ctx.close();
}

/** A phone browsing the head unit: no bars, full width. */
async function remote(browser) {
    const t = await open(browser, { w: 1520, h: 720, mode: "fixed", bar: 120, origin: "http://192.168.4.1:5002" });
    await push(t.page, data("fixed", 120, {}, {}));
    check(!(await t.page.$(".seat-bar")) && (await box(t.page, "#app")).w === 1520, "other host: no bars");
    await t.ctx.close();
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
        await fixed(browser);
        await slide(browser);
        await remote(browser);
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
