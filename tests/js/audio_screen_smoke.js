// Audio screen (screens/audio.js), for tests/test_frontend_gestures.py.
// Loads the real file in a node vm with DOM stubs; plain node + assert, no
// packages. Checks: the fader is disabled with a note unless the active
// output is 4-channel, the quad-failed note, the startup-volume row, Polish
// labels through App.t, escaping, and that a failed POST shows an error.
// Exits non-zero on failure, prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

let screen = null;
const posts = [];
let postStatus = 200;
let state = null;
const ctx = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout, clearTimeout, Promise, JSON, Math, Number, String, Object,
    fetch: async (url, opts) => {
        if (opts && opts.method === "POST") {
            posts.push(JSON.parse(opts.body));
            return { ok: postStatus < 400, status: postStatus,
                     json: async () => ({ ok: false, error: "invalid", fields: ["fader"] }) };
        }
        return { ok: true, status: 200, json: async () => state };
    },
    App: {
        registerScreen(name, impl) { if (name === "audio") screen = impl; },
        t: (key, fallback) => fallback || key,
        navigateTo() {},
    },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "audio.js"), "utf8"), ctx,
                { filename: "audio.js" });
vm.runInContext("this.__Audio = AudioSettings;", ctx);
const Audio = ctx.__Audio;

function baseState(channels) {
    return {
        preset: "flat", gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0], presets: ["flat", "<b>x"],
        frequencies: [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000],
        bass: 0, treble: 0, fader: 2, balance: 0, channels,
        startup_volume: 25, startup_volume_mode: "default", startup_volume_max: 45,
    };
}

function draw(st) {
    Audio._state = st;
    const c = { innerHTML: "" };
    screen.render(c, "modern", {});
    return c.innerHTML;
}

function faderInput(html) {
    // The fader row is the one whose onchange calls setFader.
    const m = html.match(/<input[^>]*?(disabled)?[^>]*onchange="AudioSettings\.setFader/);
    assert.ok(m, "fader row missing");
    return m[0];
}

(async () => {
    // Quad active: fader enabled, no note.
    let html = draw(baseState({ configured: 4, active: 4, quad_failed: false }));
    assert.ok(!/disabled/.test(faderInput(html)), "fader must be enabled on quad");
    assert.ok(!html.includes("data-fader-note"), html);
    assert.ok(html.includes("Tył ↔ Przód") && html.includes("Lewo ↔ Prawo"), html);
    assert.ok(html.includes("Bas") && html.includes("Sopran") && html.includes("Balans"), html);
    assert.ok(html.includes("Korektor 10-pasmowy"), html);
    assert.ok(!html.includes("<b>x"), "preset names must be escaped/filtered");

    // Stereo (bench / AEC): disabled + note.
    html = draw(baseState({ configured: 2, active: 2, quad_failed: false }));
    assert.ok(/disabled/.test(faderInput(html)), "fader must be disabled on stereo");
    assert.ok(html.includes("Fader przód/tył działa tylko przy 4 kanałach"), html);
    assert.ok(html.includes("opacity:.4"), html);

    // Quad failed: its own note.
    html = draw(baseState({ configured: 4, active: 2, quad_failed: true }));
    assert.ok(html.includes("Graf 4-kanałowy nie wstał — gra stereo"), html);

    // Missing channels (old backend): treated as stereo, no crash.
    html = draw(baseState(undefined));
    assert.ok(/disabled/.test(faderInput(html)));

    // Startup volume row + mode toggle.
    assert.ok(html.includes("Głośność po starcie"), html);
    assert.ok(html.includes("AudioSettings.setStartupVolume(this.value)"), html);
    assert.ok(html.includes('data-startup-mode="default"') && html.includes('data-startup-mode="last"'));
    state = baseState({ configured: 4, active: 4 });
    Audio.setStartupMode("last");
    Audio.setStartupMode("evil");                   // ignored
    Audio.setStartupVolume("30");
    Audio.setStartupVolume("abc");                  // ignored
    await new Promise(r => setTimeout(r, 20));
    assert.deepStrictEqual(posts, [{ startup_volume_mode: "last" }, { startup_volume: 30 }]);

    // A rejected change shows an error line; a good one clears it.
    postStatus = 400;
    await Audio._post({ fader: 3 });
    assert.ok(Audio._error.includes("Nie udało się"), Audio._error);
    html = draw(baseState({ configured: 4, active: 4 }));
    assert.ok(html.includes("data-audio-error"), html);
    postStatus = 200;
    await Audio._post({ fader: 3 });
    assert.strictEqual(Audio._error, "");
    html = draw(baseState({ configured: 4, active: 4 }));
    assert.ok(!html.includes("data-audio-error"), html);

    // Escaping of translated strings.
    ctx.App.t = (key, fallback) => (key === "fader_needs_quad" ? "<img src=x>" : fallback || key);
    html = draw(baseState({ configured: 2, active: 2 }));
    assert.ok(!html.includes("<img src=x>") && html.includes("&lt;img src=x&gt;"), html);

    console.log("ok");
})().catch(e => { console.error(e); process.exit(1); });
