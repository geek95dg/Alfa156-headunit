// Headless-Chromium check of three kiosk UI fixes on the real dashboard at
// the car's 1024x600 panel, for tests/test_frontend_gestures.py. Needs the
// `playwright` package and its Chromium; without either it prints
// "SKIP: <reason>" and exits 0.
//
// Nothing leaves the process: every request is answered here (a tiny fake
// of /api/config that remembers the POSTed theme, like web_viewer does) and
// the data WebSocket is a stub this script pushes payloads through.
//
// (a) Settings → Motyw: the tile of the ACTIVE theme is highlighted (it was
//     always "heritage", the theme read at page load) — after a tap, after
//     leaving and re-entering Settings, after a reload, and when the theme
//     comes from the server push (data.ui_theme: another client changed it).
// (b) No Chromium UI on a long press: contextmenu and dragstart cancelled
//     everywhere, selectstart everywhere except in text fields; the CSS
//     (no selection outside fields, pan-only touch-action = no pinch /
//     double-tap zoom, no overscroll, no image drag); a real long touch
//     (CDP) opens no menu; the pull-down from the top edge, the swipe-up
//     NavBar and a plain tap still work.
// (c) The NavBar follows the screen order: phone right after Android Auto,
//     and the pull-down walks A1 → A2 → phone.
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
const W = 1024;
const H = 600;
const MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".ttf": "font/ttf", ".woff2": "font/woff2",
    ".woff": "font/woff", ".mp4": "video/mp4",
};

function fail(msg) { throw new Error(msg); }
function check(cond, msg) { if (!cond) fail(msg); }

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

async function open(browser, server, errors) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H }, hasTouch: true });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await ctx.route("**/*", async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        if (url.origin !== ORIGIN) return route.abort();
        const p = url.pathname;
        const json = (obj) => route.fulfill({ status: 200, contentType: "application/json",
                                              body: JSON.stringify(obj) });
        if (p === "/api/config" && req.method() === "POST") {
            const body = JSON.parse(req.postData() || "null") || {};
            server.posts.push(body);
            if (body.theme) server.theme = body.theme;
            return json({ ok: true, persisted: true });
        }
        if (p === "/api/config") {
            return json({ theme: server.theme, language: "pl", speed_unit: "km/h",
                          temp_unit: "C", screen_order: ["a1", "a2", "a8", "a3", "a4",
                                                         "a5", "a6", "a7"] });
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
    return { ctx, page };
}

async function boot(page) {
    await page.goto(ORIGIN + "/");
    // A1 on the first load; a reload restores the last A-screen (localStorage).
    await page.waitForFunction(() => typeof App !== "undefined" && App.getCurrentScreen
                                     && /^a\d$/.test(App.getCurrentScreen()));
    await page.evaluate(() => {
        if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
        const s = document.getElementById("bcm-splash-overlay");
        if (s) s.remove();
    });
}

const push = (page, payload) => page.evaluate((p) => window.__push(p), payload);

/** {theme: aria-pressed} of the Settings theme tiles + the body theme. */
async function tiles(page) {
    return page.evaluate(() => {
        const out = { body: document.body.getAttribute("data-theme"), pressed: [] };
        document.querySelectorAll("[data-theme-btn]").forEach((b) => {
            if (b.getAttribute("aria-pressed") === "true") out.pressed.push(b.getAttribute("data-theme-btn"));
        });
        out.count = document.querySelectorAll("[data-theme-btn]").length;
        return out;
    });
}

async function expectActive(page, theme, where) {
    const t = await tiles(page);
    check(t.count === 6, `${where}: ${t.count} theme tiles`);
    check(t.body === theme, `${where}: body theme ${t.body}, expected ${theme}`);
    check(t.pressed.length === 1 && t.pressed[0] === theme,
          `${where}: highlighted ${JSON.stringify(t.pressed)}, expected ${theme}`);
}

async function themeChecks(browser) {
    const errors = [];
    const server = { theme: "heritage", posts: [] };
    const { ctx, page } = await open(browser, server, errors);
    await boot(page);
    await page.evaluate(() => App.navigateTo("settings"));
    await expectActive(page, "heritage", "boot");

    // A real tap on "Modern".
    await page.tap('[data-theme-btn="modern"]');
    await page.waitForFunction(() => App.getTheme() === "modern");
    await expectActive(page, "modern", "after tap");
    check(server.posts.some((b) => b.theme === "modern"), "no POST {theme: modern}");
    // The highlighted tile carries the active colours (not only the flag).
    const bg = await page.evaluate(() => {
        const a = document.querySelector('[data-theme-btn="modern"]');
        const b = document.querySelector('[data-theme-btn="heritage"]');
        return [getComputedStyle(a).backgroundColor, getComputedStyle(b).backgroundColor];
    });
    check(bg[0] !== bg[1], `active and inactive tiles look the same: ${bg}`);

    // Leave Settings and come back.
    await page.evaluate(() => App.navigateTo("a3"));
    await page.evaluate(() => App.navigateTo("settings"));
    await expectActive(page, "modern", "re-entered");

    // Reload: the theme comes from GET /api/config.
    await boot(page);
    await page.evaluate(() => App.navigateTo("settings"));
    await expectActive(page, "modern", "after reload");

    // Another client switched to Autodelta: the push carries it.
    server.theme = "autodelta";
    await push(page, { ui_theme: "autodelta" });
    await expectActive(page, "autodelta", "pushed");
    // …and while typing into a field, only the tiles change (no re-render).
    // Settings re-renders itself once after its radio-status fetch on entry
    // (settings.js render → radioRefresh): let that settle first.
    await page.waitForTimeout(600);
    await page.evaluate(() => {
        const i = document.createElement("input");
        i.type = "text"; i.id = "__probe"; i.value = "half-typed";
        document.querySelector("main").appendChild(i);
        i.focus();
    });
    await page.waitForTimeout(200);
    check(await page.evaluate(() => !!document.getElementById("__probe")),
          "the probe field vanished before the push (test setup)");
    server.theme = "heritage";
    await push(page, { ui_theme: "heritage" });
    await expectActive(page, "heritage", "pushed while typing");
    const kept = await page.evaluate(() => {
        const i = document.getElementById("__probe");
        return i ? i.value : null;
    });
    check(kept === "half-typed", `the field was wiped by a re-render: ${kept}`);

    check(errors.length === 0, `page errors: ${errors.join(" | ")}`);
    await ctx.close();
}

async function guardChecks(browser) {
    const errors = [];
    const server = { theme: "heritage", posts: [] };
    const { ctx, page } = await open(browser, server, errors);
    await boot(page);

    // Synthetic events: dispatchEvent() returns false when cancelled.
    const res = await page.evaluate(() => {
        const host = document.querySelector("#app");
        const mk = (html) => {
            const d = document.createElement("div");
            d.innerHTML = html;
            host.appendChild(d);
            return d.firstElementChild;
        };
        const div = mk('<div style="font-size:20px">Some text</div>');
        const img = mk('<img alt="x" src="/assets/alfa_logo.png">');
        const link = mk('<a href="#x">link</a>');
        const text = mk('<input type="text" value="abc">');
        const area = mk("<textarea>abc</textarea>");
        const range = mk('<input type="range">');
        const fire = (el, type, Ctor) => {
            const ev = new (Ctor || Event)(type, { bubbles: true, cancelable: true });
            el.dispatchEvent(ev);
            return ev.defaultPrevented;
        };
        const out = {
            ctx: [div, img, link, text, area, range, document.body].map(
                (el) => fire(el, "contextmenu", MouseEvent)),
            drag: [div, img, link, text].map((el) => fire(el, "dragstart", DragEvent)),
            sel: {
                div: fire(div, "selectstart"),
                divText: fire(div.firstChild, "selectstart"),
                text: fire(text, "selectstart"),
                area: fire(area, "selectstart"),
                range: fire(range, "selectstart"),
            },
            css: {
                body: (() => {
                    const s = getComputedStyle(document.body);
                    return [s.userSelect || s.webkitUserSelect, s.touchAction,
                            s.overscrollBehaviorX, s.overscrollBehaviorY];
                })(),
                html: getComputedStyle(document.documentElement).touchAction,
                div: getComputedStyle(div).userSelect || getComputedStyle(div).webkitUserSelect,
                img: getComputedStyle(img).webkitUserDrag,
                text: getComputedStyle(text).userSelect || getComputedStyle(text).webkitUserSelect,
                area: getComputedStyle(area).userSelect || getComputedStyle(area).webkitUserSelect,
                range: getComputedStyle(range).userSelect || getComputedStyle(range).webkitUserSelect,
            },
            guard: typeof window.BCMKioskGuard === "object",
        };
        [div, img, link, text, area, range].forEach((el) => el.parentNode.remove());
        return out;
    });
    check(res.guard, "kiosk_guard.js not loaded");
    check(res.ctx.every(Boolean), `contextmenu not cancelled everywhere: ${res.ctx}`);
    check(res.drag.every(Boolean), `dragstart not cancelled everywhere: ${res.drag}`);
    check(res.sel.div && res.sel.divText && res.sel.range,
          `selectstart allowed outside text fields: ${JSON.stringify(res.sel)}`);
    check(!res.sel.text && !res.sel.area,
          `selectstart cancelled in a text field: ${JSON.stringify(res.sel)}`);
    check(res.css.body[0] === "none", `body user-select ${res.css.body[0]}`);
    check(res.css.body[1] === "pan-x pan-y" && res.css.html === "pan-x pan-y",
          `touch-action ${res.css.body[1]} / ${res.css.html}`);
    check(res.css.body[2] === "none" && res.css.body[3] === "none",
          `overscroll-behavior ${res.css.body[2]} ${res.css.body[3]}`);
    check(res.css.div === "none", `div user-select ${res.css.div}`);
    check(res.css.img === "none", `img -webkit-user-drag ${res.css.img}`);
    check(res.css.text === "text" && res.css.area === "text",
          `text fields not selectable: ${res.css.text} ${res.css.area}`);
    check(res.css.range === "none", `range user-select ${res.css.range}`);

    // A real long touch (CDP) on text: if Chromium fires contextmenu, it is
    // cancelled; nothing gets selected.
    await page.evaluate(() => {
        window.__menus = [];
        window.addEventListener("contextmenu", (e) => window.__menus.push(e.defaultPrevented));
        const p = document.createElement("p");
        p.id = "__lp"; p.textContent = "Długie przytrzymanie palca na tekście";
        p.style.cssText = "position:fixed;left:200px;top:250px;font-size:28px;z-index:9999";
        document.body.appendChild(p);
    });
    const cdp = await ctx.newCDPSession(page);
    const box = await page.locator("#__lp").boundingBox();
    const lx = Math.round(box.x + 40);
    const ly = Math.round(box.y + box.height / 2);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: lx, y: ly }] });
    await page.waitForTimeout(1300);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await page.waitForTimeout(200);
    const lp = await page.evaluate(() => ({
        menus: window.__menus.slice(),
        selected: String(window.getSelection ? window.getSelection() : ""),
    }));
    check(lp.menus.every(Boolean), `a long touch opened the context menu: ${lp.menus}`);
    check(lp.selected === "", `a long touch selected text: "${lp.selected}"`);
    await page.evaluate(() => document.getElementById("__lp").remove());

    // Gestures still work. Pull down from the top edge → next screen.
    async function drag(x0, y0, x1, y1, ms) {
        const steps = 6;
        await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: x0, y: y0 }] });
        for (let i = 1; i <= steps; i++) {
            await page.waitForTimeout(Math.round(ms / steps));
            await cdp.send("Input.dispatchTouchEvent", {
                type: "touchMove",
                touchPoints: [{ x: Math.round(x0 + (x1 - x0) * i / steps),
                                y: Math.round(y0 + (y1 - y0) * i / steps) }],
            });
        }
        await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        await page.waitForTimeout(150);
    }
    await page.evaluate(() => App.navigateTo("a1"));
    await drag(500, 8, 505, 200, 240);
    let screen = await page.evaluate(() => App.getCurrentScreen());
    check(screen === "a2", `pull-down from A1 went to ${screen}`);
    // (c) the phone follows Android Auto in the cycle
    await page.evaluate(() => App.navigateTo("a2"));
    await page.evaluate(() => App.navCycleNext());
    screen = await page.evaluate(() => App.getCurrentScreen());
    check(screen === "a8", `after A2 came ${screen}, expected the phone (a8)`);
    await page.evaluate(() => App.navigateTo("a1"));

    // Swipe up from the bottom edge → NavBar shown, in the screen order.
    await drag(500, H - 6, 500, H - 150, 200);
    const nav = await page.evaluate(() => ({
        shown: !!document.querySelector("#bcm-navbar.bcm-navbar-shown"),
        ids: Array.from(document.querySelectorAll("#bcm-navbar [data-nav-screen]"))
            .map((e) => e.getAttribute("data-nav-screen")),
        phoneTitle: (document.querySelector('#bcm-navbar [data-nav-screen="a8"]') || {}).title,
    }));
    check(nav.shown, "swipe up did not show the NavBar");
    check(JSON.stringify(nav.ids) === JSON.stringify(["a1", "a2", "a8", "a3", "a4", "a5", "a6", "a7"]),
          `NavBar order ${nav.ids}`);
    check(/^A3: /.test(nav.phoneTitle || ""), `phone tooltip ${nav.phoneTitle}`);

    // Scrolling a long list by touch still works (pan-y is allowed):
    // Settings is taller than the 600 px panel.
    await page.evaluate(() => App.navigateTo("settings"));
    await page.waitForTimeout(700);   // its one re-render after the radio fetch
    const before = await page.evaluate(() => document.querySelector("main.content-area").scrollTop);
    await drag(700, 480, 700, 180, 300);
    await page.waitForTimeout(400);
    const after = await page.evaluate(() => document.querySelector("main.content-area").scrollTop);
    check(after > before + 50, `touch scroll on Settings: scrollTop ${before} -> ${after}`);
    screen = await page.evaluate(() => App.getCurrentScreen());
    check(screen === "settings", `a scroll changed the screen to ${screen}`);
    await page.evaluate(() => App.navigateTo("a1"));
    await drag(500, H - 6, 500, H - 150, 200);

    // A plain tap still clicks (NavBar → trip).
    const tb = await page.locator('#bcm-navbar [data-nav-screen="a3"]').boundingBox();
    await page.touchscreen.tap(Math.round(tb.x + tb.width / 2), Math.round(tb.y + tb.height / 2));
    await page.waitForTimeout(150);
    screen = await page.evaluate(() => App.getCurrentScreen());
    check(screen === "a3", `NavBar tap went to ${screen}`);

    check(errors.length === 0, `page errors: ${errors.join(" | ")}`);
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
        await themeChecks(browser);
        await guardChecks(browser);
        process.stdout.write("ok\n");
    } finally {
        await browser.close();
    }
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
