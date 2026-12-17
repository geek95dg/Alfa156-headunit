// Screen order from /api/config (display.screen_order) and the theme kept in
// step with the server (data.ui_theme), for tests/test_frontend_gestures.py.
// Loads the real app.js + components/navbar.js in a node vm with DOM stubs;
// plain node + assert, no packages. Exits non-zero on failure, prints "ok".
//
// Checked:
//  - a configured order is normalised (unknown ids dropped, missing ones
//    appended) and drives the pull-down cycle, the arrows and the NavBar;
//  - titles: "A<position>: <i18n title without its own A<n>:>";
//  - a theme tapped here (App.setTheme) updates getTheme() AND
//    getConfig().theme (Settings highlights from them) and is not undone by
//    a push still carrying the old theme; the pending tap gives way to the
//    server after 5 s;
//  - a theme pushed by the server (another client changed it) is applied
//    and the current screen re-rendered — or, while a text field has focus,
//    only the Settings tiles are re-highlighted (no re-render);
//  - garbage themes never reach <body>.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
const G = require(path.join(WEB, "components", "gestures.js"));

function makeEl(id) {
    const classes = new Set();
    const attrs = {};
    return {
        id, innerHTML: "", style: {}, textContent: "", attrs,
        classList: { add: (...c) => c.forEach((x) => classes.add(x)),
                     remove: (...c) => c.forEach((x) => classes.delete(x)),
                     contains: (c) => classes.has(c) },
        setAttribute(k, v) { attrs[k] = String(v); }, appendChild() {}, remove() {},
        querySelector() { return null; }, querySelectorAll() { return []; },
    };
}
const elements = {};
const el = (id) => elements[id] || (elements[id] = makeEl(id));
let dataListener = null;
let fakeNow = 1000000;
class FakeDate extends Date {
    static now() { return fakeNow; }
}
const posts = [];
const tileSyncs = [];

const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date: FakeDate,
    setInterval: () => 0, clearInterval() {},
    requestAnimationFrame: () => 0,
    performance: { now: () => 0 },
    localStorage: { _s: {}, getItem() { return null; }, setItem() {} },
    fetch: async (url, opts) => {
        if (opts && opts.method === "POST") posts.push([url, JSON.parse(opts.body || "null")]);
        return {
            ok: true,
            json: async () => (url === "/api/boot_mode" ? { boot_mode: "cold" }
                : url === "/api/config" ? {
                    theme: "modern", language: "pl",
                    screen_order: ["a1", "a3", "bogus", "a2", "a3", 7],
                }
                : url === "/api/i18n/pl" ? { "screen.a8": "A8: TELEFON", "screen.a3": "A3: PODRÓŻ",
                                             "screen.settings": "USTAWIENIA" }
                : {}),
        };
    },
    DataStore: {
        init() {}, unsubscribe() {}, get() {}, sendKey() {}, sendAATouch() {},
        getAll: () => ({ bt_connected: true, aa_available: true }),
        subscribe(key, fn) { if (key === "*") dataListener = fn; },
    },
    AppBar: { render: () => "", update() {} },
    Settings: { syncThemeTiles: (v) => tileSyncs.push(v) },
};
ctx.document = {
    body: el("body"), hidden: false, activeElement: null,
    getElementById: el, addEventListener() {}, querySelector: () => null,
};
ctx.window = { addEventListener() {}, innerHeight: 600, BCMGestures: G, document: ctx.document };
vm.createContext(ctx);
for (const file of ["app.js", path.join("components", "navbar.js")]) {
    vm.runInContext(fs.readFileSync(path.join(WEB, file), "utf8"), ctx, { filename: file });
}
vm.runInContext("this.__App = App; this.__NavBar = NavBar;", ctx);
const App = ctx.__App;
const NavBar = ctx.__NavBar;

const renders = [];
for (const s of ["init", "a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8", "settings"]) {
    App.registerScreen(s, { render: () => renders.push(s) });
}
const push = (data) => dataListener(Object.assign({ bt_call_state: undefined }, data));

(async () => {
    await App.init();
    assert.ok(dataListener, "no data subscriber");

    // --- order from the config: a3 moved second, junk ignored, rest appended
    const order = Array.from(App.getScreenOrder());
    assert.deepStrictEqual(order, ["a1", "a3", "a2", "a8", "a4", "a5", "a6", "a7"]);
    App.navigateTo("a1");
    App.navCycleNext();
    assert.strictEqual(App.getCurrentScreen(), "a3");
    App.navCycleNext();
    assert.strictEqual(App.getCurrentScreen(), "a2");
    App.navNext();
    assert.strictEqual(App.getCurrentScreen(), "a8");
    // the i18n "A8: TELEFON" shows its position, Settings stays bare
    assert.strictEqual(App.screenTitle("a8"), "A4: TELEFON");
    assert.strictEqual(App.screenTitle("a3"), "A2: PODRÓŻ");
    assert.strictEqual(App.screenTitle("settings"), "USTAWIENIA");

    // NavBar: the same order as the cycle, numbered tooltips, phone icon
    const html = NavBar.render("heritage", "a8");
    const navIds = [...html.matchAll(/data-nav-screen="(a\d)"/g)].map((m) => m[1]);
    assert.deepStrictEqual(navIds, order);
    assert.ok(/title="A4: TELEFON"[^>]*data-nav-screen="a8"/.test(html), html);
    assert.deepStrictEqual(Array.from(NavBar.orderedItems()).map((i) => i.screen), order);

    // --- theme: page load took the server's theme
    assert.strictEqual(App.getTheme(), "modern");
    assert.strictEqual(App.getConfig().theme, "modern");
    assert.strictEqual(el("body").attrs["data-theme"], "modern");

    // A tap: theme, config copy and <body> follow at once; the POST is sent.
    App.navigateTo("settings");
    renders.length = 0;
    await App.setTheme("autodelta");
    assert.strictEqual(App.getTheme(), "autodelta");
    assert.strictEqual(App.getConfig().theme, "autodelta");     // the old bug: stayed "modern"
    assert.strictEqual(el("body").attrs["data-theme"], "autodelta");
    assert.deepStrictEqual(posts[posts.length - 1], ["/api/config", { theme: "autodelta" }]);
    assert.deepStrictEqual(renders, ["settings"]);
    // A push computed before the POST landed still says "modern": ignored.
    renders.length = 0;
    push({ ui_theme: "modern" });
    assert.strictEqual(App.getTheme(), "autodelta");
    assert.deepStrictEqual(renders, []);
    // The server confirms; nothing to do.
    push({ ui_theme: "autodelta" });
    assert.strictEqual(App.getTheme(), "autodelta");
    assert.deepStrictEqual(renders, []);

    // Another client switched to heritage: applied and re-rendered.
    push({ ui_theme: "heritage" });
    assert.strictEqual(App.getTheme(), "heritage");
    assert.strictEqual(App.getConfig().theme, "heritage");
    assert.deepStrictEqual(renders, ["settings"]);

    // Same while a text field has focus: no re-render, only the tiles.
    renders.length = 0;
    ctx.document.activeElement = { tagName: "INPUT", type: "password" };
    push({ ui_theme: "modern" });
    assert.strictEqual(App.getTheme(), "modern");
    assert.deepStrictEqual(renders, []);
    assert.deepStrictEqual(tileSyncs, ["modern"]);
    ctx.document.activeElement = null;

    // Garbage never reaches <body>.
    push({ ui_theme: "x\" onload=\"alert(1)" });
    push({ ui_theme: 5 });
    assert.strictEqual(App.getTheme(), "modern");
    await App.setTheme("neon");
    assert.strictEqual(App.getTheme(), "modern");
    assert.strictEqual(el("body").attrs["data-theme"], "modern");

    // A skin (new theme): <body> gets the base palette in data-theme and
    // the skin in data-skin; getBaseTheme() is the palette.
    for (const [skin, base] of [["cannocchiale", "heritage"], ["studio", "modern"], ["corsa", "autodelta"]]) {
        await App.setTheme(skin);
        assert.strictEqual(App.getTheme(), skin);
        assert.strictEqual(App.getBaseTheme(), base);
        assert.strictEqual(el("body").attrs["data-theme"], base);
        assert.strictEqual(el("body").attrs["data-skin"], skin);
        assert.deepStrictEqual(posts[posts.length - 1], ["/api/config", { theme: skin }]);
    }
    await App.setTheme("modern");
    push({ ui_theme: "modern" });
    assert.strictEqual(el("body").attrs["data-skin"], "modern");

    // A tap whose POST never reached the server: after 5 s the server's
    // theme is the truth again.
    await App.setTheme("autodelta");
    push({ ui_theme: "modern" });
    assert.strictEqual(App.getTheme(), "autodelta");
    fakeNow += 6000;
    push({ ui_theme: "modern" });
    assert.strictEqual(App.getTheme(), "modern");

    process.stdout.write("ok");
})().catch((e) => { console.error(e); process.exit(1); });
