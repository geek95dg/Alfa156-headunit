// Settings → "Obraz Android Auto" (multimedia.aa_fit / aa_resolution /
// aa_dpi through POST /api/config), for tests/test_display_scaling.py: the
// card markup (only whitelisted values, escaping, >= 44 px buttons, the
// "restart AA now" row), the normalisation of the server's copy and the
// save path (one whitelisted key per POST, revert + note on refusal, never
// an AA restart by itself). Loads the real settings.js in a node vm with DOM
// stubs; plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

const fetches = [];
let nextStatus = 200;
let nextBody = { ok: true };
let currentScreen = "settings";
const navigations = [];
let currentDisplay = { profile: "10", aa_fit_default: "widescreen" };
const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Object, String, Number,
    isFinite, Array,
    setInterval: () => 0, clearInterval() {},
    fetch: async (url, opts) => {
        fetches.push([url, opts]);
        const status = nextStatus;
        const body = nextBody;
        return { ok: status >= 200 && status < 300, status, json: async () => body };
    },
    App: {
        registerScreen() {},
        getConfig: () => ({ theme: "modern", language: "pl", display: currentDisplay }),
        t: (key, fallback) => fallback || key,
        navigateTo(s) { navigations.push(s); },
        getCurrentScreen: () => currentScreen,
    },
    AppBar: { render: () => "" },
    document: {
        getElementById: () => null, createElement: () => ({ style: {} }), body: {},
        querySelector: () => null, querySelectorAll: () => [],
        addEventListener() {}, activeElement: null,
    },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "settings.js"), "utf8"), ctx,
                { filename: "settings.js" });
vm.runInContext("this.__Settings = Settings;", ctx);
const Settings = ctx.__Settings;
const t = (k, d) => d;
const plain = (o) => JSON.parse(JSON.stringify(o));

(async () => {
    // ── normalisation of the server's copy ───────────────────────────────
    assert.strictEqual(Settings.aaPictureNorm(null), null);
    assert.strictEqual(Settings.aaPictureNorm("x"), null);
    assert.deepStrictEqual(plain(Settings.aaPictureNorm(
        { fit: "crop", resolution: "1080p", dpi: 160, restart_needed: true })),
        { fit: "widescreen", resolution: "1080p", dpi: 160, restart_needed: true },
        "the old name crop is shown as widescreen");
    assert.deepStrictEqual(plain(Settings.aaPictureNorm(
        { fit: "<img src=x>", resolution: "4k", dpi: "160", restart_needed: "yes" })),
        { fit: null, resolution: null, dpi: null, restart_needed: false });
    assert.strictEqual(Settings.aaPictureNorm({ dpi: 9999 }).dpi, null);

    // ── the card ──────────────────────────────────────────────────────────
    const card = (picture, extra) => Settings.aaPictureCardHtml(
        Object.assign({ picture, restarting: false, pictureNote: "" }, extra || {}), t);
    let html = card({ fit: "widescreen", resolution: "720p", dpi: 160, restart_needed: false });
    for (const text of ["Obraz Android Auto", "Tryb obrazu AA", "Szeroki (zalecany)",
                        "Rozciągnięty", "Rozdzielczość AA", "Skala AA (DPI)",
                        "Zmiana działa po restarcie AA"]) {
        assert.ok(html.includes(text), text);
    }
    assert.ok(!html.includes("Rozciągnięty (zalecany)"), html);
    // On the 7" profile the recommended fit is stretch (the pre-1540 AA).
    currentDisplay = { profile: "7", aa_fit_default: "stretch" };
    const html7 = card({ fit: "stretch", resolution: "720p", dpi: 140, restart_needed: false });
    assert.ok(html7.includes("Rozciągnięty (zalecany)") && !html7.includes("Szeroki (zalecany)"), html7);
    currentDisplay = { profile: "7" };                       // older server: by profile
    assert.ok(card({ fit: "stretch" }).includes("Rozciągnięty (zalecany)"));
    currentDisplay = null;                                    // unknown: no mark
    assert.ok(!card({ fit: "stretch" }).includes("(zalecany)"));
    currentDisplay = { profile: "10", aa_fit_default: "widescreen" };
    assert.ok(/data-aa-fit="widescreen" aria-pressed="true"/.test(html), html);
    assert.ok(/data-aa-fit="stretch" aria-pressed="false"/.test(html), html);
    assert.ok(/data-aa-resolution="720p" aria-pressed="true"/.test(html), html);
    assert.ok(/data-aa-resolution="1080p" aria-pressed="false"/.test(html), html);
    for (const v of [120, 140, 180, 200]) {
        assert.ok(html.includes(`data-aa-dpi="${v}" aria-pressed="false"`), String(v));
    }
    assert.ok(html.includes('data-aa-dpi="160" aria-pressed="true"'));
    // Every handler carries one of the constants.
    const handlers = html.match(/onclick="[^"]*"/g);
    assert.strictEqual(handlers.length, 2 + 2 + 5);
    for (const h of handlers) {
        assert.ok(/^onclick="Settings\.setAAPicture\('(fit|resolution|dpi)', ('(widescreen|stretch|720p|1080p)'|120|140|160|180|200)\)"$/.test(h), h);
    }
    // Touch target >= 44 px on every button of the card.
    const buttons = html.match(/<button[^>]*>/g);
    assert.strictEqual(buttons.length, 9);
    for (const b of buttons) assert.ok(/min-height:44px/.test(b), b);
    assert.ok(!html.includes("data-aa-picture-pending"), "no restart row while in sync");

    // Restart needed: the row with the button that calls the existing
    // Settings.restartAA() (only on the driver's tap).
    html = card({ fit: "stretch", resolution: "1080p", dpi: 200, restart_needed: true });
    assert.ok(html.includes("data-aa-picture-pending"), html);
    assert.ok(html.includes('onclick="Settings.restartAAConfirm()"'), html);
    assert.ok(html.includes("Restartuj AA teraz"));
    assert.ok(/min-height:44px[^>]*onclick="Settings.restartAAConfirm\(\)"/.test(html.replace(/\s+/g, " ")));
    html = card({ restart_needed: true }, { restarting: true });
    assert.ok(/onclick="Settings.restartAAConfirm\(\)" disabled/.test(html), html);
    // Only prebuilt Tailwind classes: wrapping and padding are inline.
    assert.ok(!/class="[^"]*\b(flex-wrap|p-2\.5)\b/.test(html), html);
    assert.ok(html.includes('style="flex-wrap:wrap"') && html.includes("padding:10px"), html);
    // Nothing selected for an unknown / missing copy; notes are escaped.
    html = card(null, { pictureNote: "<script>alert(1)</script>" });
    assert.ok(!/aria-pressed="true"/.test(html), html);
    assert.ok(!html.includes("<script>") && html.includes("&lt;script&gt;"), html);

    // ── saving ────────────────────────────────────────────────────────────
    Settings._aa.picture = { fit: "widescreen", resolution: "720p", dpi: 160, restart_needed: false };
    nextBody = { ok: true, persisted: true,
                 aa_settings: { fit: "widescreen", resolution: "1080p", dpi: 160, restart_needed: true } };
    await Settings.setAAPicture("resolution", "1080p");
    assert.strictEqual(fetches.length, 1);
    assert.strictEqual(fetches[0][0], "/api/config");
    assert.strictEqual(fetches[0][1].method, "POST");
    assert.deepStrictEqual(JSON.parse(fetches[0][1].body), { aa_resolution: "1080p" });
    assert.deepStrictEqual(plain(Settings._aa.picture),
        { fit: "widescreen", resolution: "1080p", dpi: 160, restart_needed: true });
    assert.strictEqual(Settings._aa.pictureNote, "");
    assert.ok(!fetches.some((f) => /restart/.test(f[0])), "saving never restarts AA");

    await Settings.setAAPicture("dpi", 180);
    assert.deepStrictEqual(JSON.parse(fetches[1][1].body), { aa_dpi: 180 });
    await Settings.setAAPicture("fit", "stretch");
    assert.deepStrictEqual(JSON.parse(fetches[2][1].body), { aa_fit: "stretch" });

    // Values outside the constants are never sent.
    const n = fetches.length;
    await Settings.setAAPicture("fit", "crop");
    await Settings.setAAPicture("fit", "<b>");
    await Settings.setAAPicture("resolution", "480p");
    await Settings.setAAPicture("dpi", 170);
    await Settings.setAAPicture("dpi", "160");
    await Settings.setAAPicture("theme", "modern");
    assert.strictEqual(fetches.length, n, "unknown values are never sent");

    // Refused: the previous values come back with a note.
    Settings._aa.picture = { fit: "widescreen", resolution: "720p", dpi: 160, restart_needed: false };
    nextStatus = 400; nextBody = { ok: false, error: "aa_dpi must be an integer 80-400", key: "aa_dpi" };
    await Settings.setAAPicture("dpi", 200);
    assert.strictEqual(Settings._aa.picture.dpi, 160);
    assert.strictEqual(Settings._aa.pictureNote, "Nie udało się zapisać ustawienia AA");
    assert.strictEqual(Settings._aa.pictureNoteWarn, false);
    assert.ok(card(null, Settings._aa).includes("color:#f87171"), "refusal is red");
    // Saved in memory, not on disk.
    nextStatus = 200; nextBody = { ok: true, persisted: false };
    await Settings.setAAPicture("dpi", 200);
    assert.strictEqual(Settings._aa.picture.dpi, 200);
    assert.strictEqual(Settings._aa.pictureNote,
        "Nie zapisano na dysku — ustawienie zniknie po wyłączeniu auta");
    assert.strictEqual(Settings._aa.pictureNoteWarn, true);
    html = card(null, Settings._aa);
    assert.ok(html.includes("color:#fbbf24") && !html.includes("color:#f87171"), "not persisted is amber");

    // A save that finishes after the driver left Settings does not pull
    // them back (e.g. onto AA).
    navigations.length = 0;
    nextBody = { ok: true, persisted: true };
    const pending = Settings.setAAPicture("dpi", 140);
    currentScreen = "a2";
    await pending;
    assert.deepStrictEqual(navigations, ["settings"], "only the redraw before the POST");

    // aaLoad() picks up the picture block of /api/aa/config, normalised.
    currentScreen = "settings";
    nextBody = { auto_restart: true, timeout: 90, status: "running",
                 picture: { fit: "crop", resolution: "720p", dpi: 160, restart_needed: false } };
    await Settings.aaLoad(true);
    assert.strictEqual(Settings._aa.picture.fit, "widescreen");

    // ── live push keeps the "restart AA" hint true ─────────────────────────
    Settings._aa.picture.restart_needed = true;
    assert.strictEqual(Settings.aaLiveSync(null), false);
    assert.strictEqual(Settings.aaLiveSync({ aa_status: "connected", aa_restart_needed: false }), true);
    assert.strictEqual(Settings._aa.picture.restart_needed, false, "restarted elsewhere");
    assert.strictEqual(Settings._aa.liveStatus, "connected");
    assert.strictEqual(Settings.aaLiveSync({ aa_status: "connected", aa_restart_needed: false }), false);
    assert.strictEqual(Settings.aaLiveSync({ aa_restart_needed: "yes" }), false, "only booleans");
    assert.strictEqual(Settings.aaLiveSync({ aa_restart_needed: true }), true);
    assert.strictEqual(Settings._aa.picture.restart_needed, true);

    // ── restart confirm while AA is connected ─────────────────────────────
    const overlay = { style: {}, innerHTML: "", className: "", remove() {} };
    let appended = 0;
    ctx.document.getElementById = (id) => (id === "aa-restart-modal" && appended ? overlay : null);
    ctx.document.createElement = () => overlay;
    ctx.document.body.appendChild = () => { appended += 1; };
    Settings._aa.restarting = false;
    let before = fetches.length;
    Settings._aa.liveStatus = "connected";
    ctx.App.t = (key, fb) => (key === "aa_restart_confirm" ? "<b>x</b>" : fb || key);
    Settings.restartAAConfirm();
    assert.strictEqual(fetches.length, before, "connected: no restart without confirmation");
    assert.strictEqual(appended, 1);
    assert.ok(overlay.innerHTML.includes("&lt;b&gt;x&lt;/b&gt;") && !overlay.innerHTML.includes("<b>"),
              "confirm text is escaped");
    assert.ok(overlay.innerHTML.includes("Settings.restartAA()"));
    assert.ok(!/class="[^"]*(z-\[|w-\[|max-w-full|px-5|py-2\.5)/.test(overlay.className + overlay.innerHTML));
    ctx.App.t = (key, fallback) => fallback || key;
    // Not connected: restart right away.
    Settings._aa.liveStatus = "running";
    Settings.restartAAConfirm();
    await new Promise((r) => setImmediate(r));
    assert.ok(fetches.slice(before).some((f) => f[0] === "/api/aa/restart"), "direct restart");
    assert.strictEqual(appended, 1, "no modal when not connected");
    console.log("ok");
    process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
