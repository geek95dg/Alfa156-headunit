// Audio screen (screens/audio.js + components/knob_focus.js), for
// tests/test_frontend_gestures.py. Loads the real files in a node vm with a
// fake DOM and clock (knob_fake_dom.js); plain node + assert, no packages.
// Checks: the layout markup (knob rows for bass/treble/fader/balance and
// ten EQ bands, 44 px targets, no inline handlers), the fader disabled with
// a note unless the output is 4-channel, the read-only channel layout, the
// startup-volume editor (mode, value, cap) with debounced in-place
// commits, Polish labels through App.t, escaping, the error line, and the
// knob flow: tap = focus without a POST, payload steps = in-place move and
// ONE debounced POST, no full redraw, EQ commit sends the curve and marks
// "custom", a preset redraw keeps the focus, unmount gives the knob back and
// drops the cached state (next visit loads fresh). All POSTs go through one
// queue: a flushed knob commit and a preset tapped right after reach the
// backend in order, even when the first response is slow. Accessible
// labels on +/- and sliders; the startup cap has a slider and is dimmed in
// "default" mode. Rear section (quad only): mode Lustro / Przestrzeń
// switched in place, width (5 % a detent, "60%"; the slider itself steps 1 so
// an off-grid 63 is shown as it is) and delay ("10 ms") knob rows disabled
// in mirror mode or without the matrix (old PipeWire) but NOT while the
// matrix state is still "pending"; missing values drawn as the knob
// defaults (60 % / 10 ms); a failed mode POST puts the old mode back; the
// error line sits above the rear section; websocket updates (audio_channels
// / audio_rear) apply in place, keep the slider the knob drives, and a
// stereo <-> quad change redraws. Volume step ("Krok głośności"): the
// whitelist / count / plural helpers, one 44 px button per step (server
// list filtered), an optimistic in-place change with one POST, and a
// rejected POST that puts the old step back.
// Tabs (Korektor / Efekty / Scena / Zwrotnica / Głośność): all panels drawn
// once, a switch flips display without a redraw, gives the knob back and is
// remembered across redraws and visits. JVC-style settings (/api/audio/dsp):
// validDsp / parseChoice / options / dtaDelaysMs (garbage -> neutral, the
// server list only narrows the whitelist); segmented selectors optimistic
// with one POST to /api/audio/dsp, rolled back on 400 or {ok:false}, DOM
// garbage never sent; the preamp / "effects now" re-read a moment after a
// change and after volume changes; space enhance disabled without the
// matrix; no DSP route = a note, no crash. DTA: rows disabled while off,
// enabled and refilled in place for the position (diagram head moves), knob
// on distance (2 cm a detent, delays follow at once) and level (clamped -8), partial
// POSTs, reset only after the confirmation and shown in place. Volume
// adjust: knob POST, the playing source marked from the payload. Values
// carry units (dB, %, cm, P/T/L). Startup volume / cap are knob rows.
// Escaping of the new texts; no timers left after unmount; POSTs only to
// the two audio endpoints. Review fixes: with the effect stages out of the
// graph (dsp_failed / disabled) no preamp value and no "effects now", the
// note on all four DSP tabs (rendered and in place); the "effects now"
// frequencies with the language's separator ("2.5 kHz" in English); no
// playing source during a call; the HPF slope greyed out at "Wył."; the JVC
// preset chips without an API list; two quick presets end on the second
// (a reload asked for during a reload reads again); a failed band / mid
// (knob) / DTA distance / volume adjust / treble commit puts the confirmed
// value back in the pill, slider, badge and knob, but never over a newer
// value; "not saved" survives unrelated successes; the middle shows dB.
// Output mode JVC (AUX) / TDA (§ 14.4): validOutputMode / validLimiter
// (garbage -> legacy TDA / no limiter line); in JVC mode the fader is
// disabled with "Fader ustaw w JVC", DTA disabled with its note, the rear
// HPF disabled, the startup hint shown; the mode card: tapping the active
// mode does nothing, the other asks first (Anuluj = no POST), Przełącz =
// ONE POST {"mode"} to /api/audio/output_mode, then a reload and redraw (a
// failure = the error line, mode unchanged); the limiter selector POSTs to
// /api/audio/dsp and is disabled without the effect stages; the rail lines
// "Wyjście: …" and "Limiter: …" per reason, the preamp hint with the
// limiter; a payload with another mode reloads once.
// Exits non-zero on failure, prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { makeClock, makeRoot, makeDocument } = require("./knob_fake_dom.js");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

let screen = null;
const posts = [];
const postUrls = [];
const gets = [];
// GET /api/audio/dsp body (null = 404, an old backend).
let dspState = null;
let postStatus = 200;
// When set, the body of a successful POST (else the default error body).
let postBody = null;
// When set, each POST waits for a manual release (held.shift()()).
let holdPosts = false;
const held = [];
// When set, each GET /api/audio/eq answers with the state AS IT WAS when
// asked, after a manual release (heldGets.shift()()): a slow read.
let holdGets = false;
const heldGets = [];
let state = null;
const sent = [];
const clock = makeClock();
const document = makeDocument();
let currentScreen = "audio";
const navs = [];
const ctx = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout,
    setInterval: clock.setInterval, clearInterval: clock.clearInterval,
    Date: clock.Date,
    Promise, JSON, Math, Number, String, Object, Array,
    document,
    fetch: async (url, opts) => {
        if (opts && opts.method === "POST") {
            posts.push(JSON.parse(opts.body));
            postUrls.push(url);
            if (holdPosts) await new Promise(r => held.push(r));
            const body = postStatus < 400 ? (postBody || { ok: true })
                : { ok: false, error: "invalid", fields: ["fader"] };
            return { ok: postStatus < 400, status: postStatus,
                     json: async () => JSON.parse(JSON.stringify(body)) };
        }
        gets.push(url);
        if (url === "/api/audio/dsp") {
            return { ok: dspState !== null, status: dspState !== null ? 200 : 404,
                     json: async () => JSON.parse(JSON.stringify(dspState || {})) };
        }
        if (holdGets) {
            const snap = JSON.parse(JSON.stringify(state));
            await new Promise(r => heldGets.push(r));
            return { ok: true, status: 200, json: async () => snap };
        }
        return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(state)) };
    },
    App: {
        registerScreen(name, impl) { if (name === "audio") screen = impl; },
        t: (key, fallback) => fallback || key,
        navigateTo(s) { navs.push(s); },
        getCurrentScreen: () => currentScreen,
    },
    AppBar: { render: () => "", update() {} },
    NavBar: { render: () => "" },
    DataStore: {
        sendKnobFocus(t) { sent.push(t); return true; },
        subscribe() {},
        getAll: () => ({}),
    },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "components", "knob_focus.js"), "utf8"), ctx,
                { filename: "knob_focus.js" });
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "audio.js"), "utf8"), ctx,
                { filename: "audio.js" });
vm.runInContext("this.__Audio = AudioSettings; this.__K = KnobFocus;", ctx);
const Audio = ctx.__Audio;
const K = ctx.__K;

function baseState(channels) {
    return {
        preset: "flat", gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0], presets: ["flat", "rock", "<b>x"],
        frequencies: [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000],
        bass: 0, treble: 0, fader: 2, balance: 0, channels,
        startup_volume: 25, startup_volume_mode: "default", startup_volume_max: 45,
    };
}

// A container whose innerHTML writes are counted; each write = a new DOM.
function makeContainer() {
    const c = { writes: 0, html: "", firstElementChild: null };
    Object.defineProperty(c, "innerHTML", {
        get() { return c.html; },
        set(v) { c.html = v; c.writes++; c.firstElementChild = makeRoot(); },
    });
    return c;
}

function draw(st) {
    Audio._state = st;
    const c = makeContainer();
    screen.render(c, "modern", {});
    return c;
}

function tagOf(html, attr, target) {
    const re = new RegExp(`<input[^>]*${attr}="${target}"[^>]*>`);
    const m = html.match(re);
    assert.ok(m, `${attr}=${target} missing`);
    return m[0];
}

const flush = () => new Promise(r => setImmediate(r));

(async () => {
    // ── markup ────────────────────────────────────────────────────────
    let html = draw(baseState({ configured: 4, active: 4, quad_failed: false })).html;
    for (const t of ["bass", "mid", "treble", "fader", "balance", "eq0", "eq5", "eq9",
                     "startup_volume", "startup_volume_max"]) {
        assert.ok(html.includes(`data-knob-row="${t}"`), t);
        assert.ok(html.includes(`data-knob-toggle="${t}"`), t);
        assert.ok(html.includes(`data-knob-nudge="${t}"`), t);
        assert.ok(html.includes(`data-knob-badge="${t}"`), t);
    }
    assert.ok(!/\son[a-z]+=/.test(html), "no inline event handlers");
    assert.ok(!html.includes("eq10"));
    assert.ok(!/disabled/.test(tagOf(html, "data-knob-input", "fader")), "fader enabled on quad");
    assert.ok(!html.includes("data-fader-note"), html);
    assert.ok(html.includes("Tył ↔ Przód") && html.includes("Lewo ↔ Prawo"), html);
    assert.ok(html.includes("Bas") && html.includes("Sopran") && html.includes("Balans"), html);
    assert.ok(html.includes("Korektor 10-pasmowy") && html.includes("Pokrętło"), html);
    assert.ok(html.includes("Kwadro — przód + tył (4 kanały)"), html);
    assert.ok(!html.includes("<b>x") && !html.includes("&lt;b&gt;x"), "preset names filtered");
    assert.ok(html.includes('data-audio-preset="rock"'));
    assert.ok(html.includes('data-audio-preset="flat"') && /audio-btn is-active" aria-pressed="true"\s+data-audio-preset="flat"/.test(html));

    // Stereo (bench / AEC): disabled + note + layout text.
    html = draw(baseState({ configured: 2, active: 2, quad_failed: false })).html;
    assert.ok(/disabled/.test(tagOf(html, "data-knob-input", "fader")), "fader disabled on stereo");
    assert.ok(html.includes("Fader przód/tył działa tylko przy 4 kanałach"), html);
    assert.ok(html.includes("opacity:.45"), html);
    assert.ok(html.includes("Stereo (2 kanały)"), html);
    // Quad failed / AEC: their own notes.
    html = draw(baseState({ configured: 4, active: 2, quad_failed: true })).html;
    assert.ok(html.includes("Graf 4-kanałowy nie wstał — gra stereo"), html);
    html = draw(baseState({ configured: 4, active: 2, quad_failed: false, reason: "aec" })).html;
    assert.ok(html.includes("Redukcja echa mikrofonu wymusza stereo"), html);
    // Missing channels (old backend): treated as stereo, no crash.
    html = draw(baseState(undefined)).html;
    assert.ok(/disabled/.test(tagOf(html, "data-knob-input", "fader")));

    // Startup volume editor.
    assert.ok(html.includes("Głośność po starcie") && html.includes("Głośność domyślna"), html);
    assert.ok(html.includes("Limit (tryb ostatnia)") && html.includes("Domyślna") && html.includes("Ostatnia"), html);
    assert.ok(html.includes('data-startup-mode="default"') && html.includes('data-startup-mode="last"'));
    // Startup volume and cap are knob rows (slider, −/+, the knob).
    assert.ok(html.includes('data-knob-input="startup_volume"'));
    assert.ok(html.includes('data-knob-nudge="startup_volume_max"'));
    assert.ok(html.includes('data-knob-input="startup_volume_max"'), "the cap has a slider too");
    assert.ok(!html.includes("data-audio-num") && !html.includes("data-audio-step"), "old steppers gone");
    assert.ok(/data-startup-cap aria-disabled="true" style="opacity:\.45"/.test(html), "cap dimmed in default mode");

    // Accessible names: +/- say which slider, ranges are labelled.
    assert.ok(html.includes('aria-label="Bas −"') && html.includes('aria-label="Bas +"'), html);
    assert.ok(html.includes('aria-label="EQ 1k +"') && html.includes('aria-label="EQ 16k −"'), html);
    assert.ok(/<input[^>]*data-knob-input="treble"[^>]*aria-label="Sopran"/.test(html), html);
    assert.ok(/<input[^>]*data-knob-input="eq0"[^>]*aria-label="EQ 31"/.test(html), html);
    assert.ok(html.includes('aria-label="Limit (tryb ostatnia) +"'), html);
    assert.ok(html.includes('aria-pressed="false"'), html);
    assert.ok(!/aria-label="[-+]"/.test(html), "no bare +/- labels");
    {
        const st = baseState(undefined);
        st.startup_volume_mode = "last";
        const h = draw(st).html;
        assert.ok(/data-startup-cap aria-disabled="false" style="opacity:1"/.test(h), "cap active in last mode");
    }

    // ── API helpers ───────────────────────────────────────────────────
    state = baseState({ configured: 4, active: 4 });
    Audio._state = baseState({ configured: 4, active: 4 });
    Audio.setStartupMode("last");
    Audio.setStartupMode("evil");                   // ignored
    Audio.setStartupVolume("30");
    Audio.setStartupVolume("abc");                  // ignored
    Audio.setPreset("bad name!");                   // ignored
    await flush();
    assert.deepStrictEqual(posts, [{ startup_volume_mode: "last" }, { startup_volume: 30 }]);
    posts.length = 0;

    // A rejected change shows an error line; a good one clears it.
    postStatus = 400;
    await Audio._post({ fader: 3 });
    assert.ok(Audio._error.includes("Nie udało się"), Audio._error);
    html = draw(baseState({ configured: 4, active: 4 })).html;
    assert.ok(/data-audio-error role="alert" style="display:block/.test(html), html);
    postStatus = 200;
    await Audio._post({ fader: 3 });
    assert.strictEqual(Audio._error, "");
    html = draw(baseState({ configured: 4, active: 4 })).html;
    assert.ok(/data-audio-error role="alert" style="display:none/.test(html), html);
    posts.length = 0;

    // ── knob flow on a drawn screen ───────────────────────────────────
    state = baseState({ configured: 4, active: 4 });
    const c = draw(baseState({ configured: 4, active: 4 }));
    const root = c.firstElementChild;
    const writes = c.writes;
    root.dispatch("click", { target: root.el("data-knob-toggle", "bass") });
    assert.deepStrictEqual(sent, ["bass"]);
    assert.strictEqual(Audio._state.bass, 0, "a tap does not change the value");
    await flush();
    assert.deepStrictEqual(posts, [], "a tap does not POST");
    K.onPayload({ knob_focus: { target: "bass", seq: 1, steps: 2 } });
    K.onPayload({ knob_focus: { target: "bass", seq: 1, steps: 3 } });
    assert.strictEqual(root.el("data-knob-input", "bass").value, "3");
    assert.strictEqual(root.el("data-knob-value", "bass").textContent, "+3 dB", "value with its unit");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ bass: 3 }], "one debounced POST");
    assert.strictEqual(c.writes, writes, "no full re-render on a knob change");

    // EQ band: the curve is sent and the preset becomes "custom" in place.
    posts.length = 0;
    const presetsBox = root.querySelector("[data-audio-presets]");
    root.dispatch("click", { target: root.el("data-knob-toggle", "eq2") });
    K.onPayload({ knob_focus: { target: "eq2", seq: 2, steps: -2 } });
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ gains: [0, 0, -2, 0, 0, 0, 0, 0, 0, 0] }]);
    assert.strictEqual(Audio._state.preset, "custom");
    assert.ok(presetsBox.innerHTML.includes('data-audio-preset="flat"'), presetsBox.innerHTML);
    assert.ok(!presetsBox.innerHTML.includes("is-active"), "flat is no longer active");
    assert.strictEqual(c.writes, writes);

    // Startup volume (a knob row now): +/- shown at once ("27%"), one
    // debounced POST of the saved number.
    posts.length = 0;
    const step = root.el("data-knob-nudge", "startup_volume");
    step.attrs["data-dir"] = "1";
    root.dispatch("click", { target: step });
    root.dispatch("click", { target: step });
    assert.strictEqual(root.el("data-knob-value", "startup_volume").textContent, "27%");
    assert.strictEqual(sent[sent.length - 1], "startup_volume", "it takes the knob");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ startup_volume: 27 }]);
    K.onPayload({ knob_focus: { target: "startup_volume", seq: 4, steps: -2 } });
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ startup_volume: 27 }, { startup_volume: 25 }], "knob detents");

    // A preset redraws the screen and the knob focus survives it.
    posts.length = 0;
    root.dispatch("click", { target: root.el("data-knob-toggle", "treble") });
    root.dispatch("click", { target: root.el("data-audio-preset", "rock") });
    await flush(); await flush(); await flush();
    assert.deepStrictEqual(posts, [{ preset: "rock" }]);
    assert.ok(c.writes > writes, "preset redraws");
    assert.strictEqual(K.current().target, "treble");
    assert.ok(c.firstElementChild.el("data-knob-row", "treble").classList.contains("knob-focused"));

    // Leaving the screen commits and gives the knob back.
    K.onPayload({ knob_focus: { target: "treble", seq: 3, steps: 1 } });
    posts.length = 0;
    screen.unmount();
    await flush();
    assert.strictEqual(K.current(), null);
    assert.strictEqual(sent[sent.length - 1], null);
    assert.deepStrictEqual(posts, [{ treble: 1 }]);
    assert.strictEqual(clock.pending(), 0, "no timers left behind");
    assert.strictEqual(Audio._state, null, "cached state dropped on unmount");

    // The next visit loads fresh state (changed elsewhere meanwhile).
    gets.length = 0;
    state = baseState({ configured: 4, active: 4 });
    state.bass = 5;
    const c2 = makeContainer();
    screen.render(c2, "modern", {});
    await flush(); await flush(); await flush();
    assert.deepStrictEqual(gets, ["/api/audio/eq", "/api/audio/dsp"]);
    assert.strictEqual(Audio._state.bass, 5);
    assert.strictEqual(Audio._state.dsp, null, "no DSP route (old backend): null, no crash");
    assert.ok(c2.writes >= 2, "loading view, then the screen");
    screen.unmount();
    await flush();

    // ── ordered writes ────────────────────────────────────────────────
    // A pending EQ change, then a preset tapped at once: the capture-phase
    // pointerdown flushes the curve, the click sends the preset. Even with
    // a slow first response the preset is sent second and the reload
    // happens after both — the backend and the screen both end on "rock".
    state = baseState({ configured: 4, active: 4 });
    const c3 = draw(baseState({ configured: 4, active: 4 }));
    const r3 = c3.firstElementChild;
    posts.length = 0;
    gets.length = 0;
    r3.dispatch("click", { target: r3.el("data-knob-toggle", "eq4") });
    K.onPayload({ knob_focus: { target: "eq4", seq: 7, steps: 3 } });
    holdPosts = true;
    const presetBtn = r3.el("data-audio-preset", "rock");
    document.dispatch("pointerdown", { target: presetBtn });   // flush (gains)
    r3.dispatch("click", { target: presetBtn });              // preset
    await flush(); await flush();
    assert.deepStrictEqual(posts, [{ gains: [0, 0, 0, 0, 3, 0, 0, 0, 0, 0] }],
                           "the preset waits for the gains POST");
    held.shift()();
    await flush(); await flush(); await flush();
    assert.deepStrictEqual(posts, [{ gains: [0, 0, 0, 0, 3, 0, 0, 0, 0, 0] }, { preset: "rock" }]);
    assert.deepStrictEqual(gets, [], "no reload before the preset POST finished");
    state.preset = "rock";
    held.shift()();
    holdPosts = false;
    for (let i = 0; i < 6; i++) await flush();
    assert.deepStrictEqual(gets, ["/api/audio/eq", "/api/audio/dsp"]);
    assert.strictEqual(Audio._state.preset, "rock");
    // Two quiet commits keep their order too.
    posts.length = 0;
    holdPosts = true;
    const pBass = Audio.setBass(2);
    const pTreble = Audio.setTreble(-1);
    await flush();
    assert.deepStrictEqual(posts, [{ bass: 2 }]);
    held.shift()();
    await flush(); await flush();
    assert.deepStrictEqual(posts, [{ bass: 2 }, { treble: -1 }]);
    held.shift()();
    holdPosts = false;
    assert.deepStrictEqual([await pBass, await pTreble], [true, true]);
    // A failed request does not stall the queue.
    const realFetch = ctx.fetch;
    ctx.fetch = async () => { throw new Error("offline"); };
    assert.strictEqual(await Audio._request({ bass: 1 }), false);
    ctx.fetch = realFetch;
    posts.length = 0;
    assert.strictEqual(await Audio._request({ bass: 0 }), true);
    assert.deepStrictEqual(posts, [{ bass: 0 }]);
    screen.unmount();
    await flush();

    // No redraw onto another screen after a late load.
    currentScreen = "a1";
    const before = c.writes;
    Audio._rerender();
    assert.strictEqual(c.writes, before);
    currentScreen = "audio";

    // ── rear section (quad only) ──────────────────────────────────────
    assert.strictEqual(K.stepOf({ step: 5 }), 5);
    assert.strictEqual(K.stepOf({ step: 0 }), 1);
    assert.strictEqual(K.stepOf({ step: "5" }), 1);
    assert.strictEqual(K.stepOf(null), 1);
    assert.strictEqual(K.displayValue({ format: v => `${v} ms` }, 7), "7 ms");
    assert.strictEqual(K.displayValue({}, 3), "+3");
    assert.strictEqual(K.displayValue({ format: () => { throw new Error("x"); } }, -2), "-2");
    assert.ok(K.isTarget("rear_width") && K.isTarget("rear_delay") && !K.isTarget("rear_delay_ms"));

    const rearState = (mode, ch) => Object.assign(baseState(ch || { configured: 4, active: 4, rear_matrix: true, rear_reason: "" }),
                                                  { rear_mode: mode, rear_width: 60, rear_delay_ms: 10 });
    html = draw(rearState("ambience")).html;
    for (const t of ["rear_width", "rear_delay"]) {
        assert.ok(html.includes(`data-knob-row="${t}"`) && html.includes(`data-knob-nudge="${t}"`), t);
        assert.ok(!/disabled/.test(tagOf(html, "data-knob-input", t)), `${t} enabled in ambience`);
    }
    assert.ok(html.includes("Tył") && html.includes("Lustro") && html.includes("Przestrzeń"), html);
    assert.ok(/audio-btn is-active"\s+data-rear-mode="ambience"/.test(html), html);
    assert.ok(html.includes(">60%</span>") && html.includes(">10 ms</span>"), html);
    assert.ok(/data-knob-input="rear_width"[^>]*step="1"/.test(html), "width slider takes any integer");
    assert.ok(html.includes('aria-label="Szerokość +"') && html.includes('aria-label="Opóźnienie −"'), html);
    assert.ok(html.includes("wokal zostaje z przodu"), html);
    // Layout: the error line in the rail (before every panel), the rear in
    // the "Scena" panel.
    assert.ok(html.indexOf("data-audio-error") < html.indexOf("data-audio-panel"), "error in the rail");
    assert.ok(html.indexOf('data-audio-panel="stage"') < html.indexOf("data-audio-rear")
              && html.indexOf("data-audio-rear") < html.indexOf('data-audio-panel="xover"'), "rear on Scena");
    // Off-grid width (set elsewhere): drawn as it is, not snapped.
    {
        const st = rearState("ambience");
        st.rear_width = 63;
        const h = draw(st).html;
        assert.ok(h.includes(">63%</span>") && /data-knob-input="rear_width"[^>]*value="63"/.test(h), h);
    }
    // Missing values: the knob defaults, not 0.
    {
        const st = rearState("ambience");
        delete st.rear_width;
        st.rear_delay_ms = "x";
        const h = draw(st).html;
        assert.ok(h.includes(">60%</span>") && h.includes(">10 ms</span>"), h);
    }
    // Matrix state not known yet (graph not started): enabled, normal hint.
    html = draw(rearState("ambience", { configured: 4, active: 4, rear_matrix: null, rear_reason: "pending" })).html;
    assert.ok(!/disabled/.test(tagOf(html, "data-knob-input", "rear_width")), "enabled while pending");
    assert.ok(!html.includes("niedostępna") && html.includes("wokal zostaje z przodu"), html);
    // Failed matrix graph: driver-facing text, no jargon.
    html = draw(rearState("ambience", { configured: 4, active: 4, rear_matrix: false, rear_reason: "matrix_failed" })).html;
    assert.ok(html.includes("Tryb Przestrzeń nie uruchomił się") && !html.includes("Graf przestrzeni"), html);
    // Mirror: rows there but disabled.
    html = draw(rearState("mirror")).html;
    assert.ok(/disabled/.test(tagOf(html, "data-knob-input", "rear_width")), "width disabled in mirror");
    assert.ok(html.includes("Tył gra to samo co przód"), html);
    // Old PipeWire: ambience chosen but no matrix in the graph.
    html = draw(rearState("ambience", { configured: 4, active: 4, rear_matrix: false, rear_reason: "pipewire_old" })).html;
    assert.ok(/disabled/.test(tagOf(html, "data-knob-input", "rear_delay")), "delay disabled without matrix");
    assert.ok(html.includes("Przestrzeń wymaga PipeWire 1.0"), html);
    // Stereo: no rear section at all.
    html = draw(rearState("ambience", { configured: 2, active: 2 })).html;
    assert.ok(!html.includes("data-audio-rear") && !html.includes('data-knob-row="rear_width"'), html);

    // Knob on the width: 5 % per detent, its own unit, one POST, no redraw.
    state = rearState("ambience");
    posts.length = 0;
    sent.length = 0;
    const cr = draw(rearState("ambience"));
    const rr = cr.firstElementChild;
    const rWrites = cr.writes;
    rr.dispatch("click", { target: rr.el("data-knob-toggle", "rear_width") });
    assert.deepStrictEqual(sent, ["rear_width"]);
    K.onPayload({ knob_focus: { target: "rear_width", seq: 20, steps: 2 } });
    assert.strictEqual(rr.el("data-knob-input", "rear_width").value, "70");
    assert.strictEqual(rr.el("data-knob-value", "rear_width").textContent, "70%");
    assert.strictEqual(rr.el("data-knob-big", "rear_width").textContent, "70%");
    K.onPayload({ knob_focus: { target: "rear_width", seq: 20, steps: 9 } });   // clamped at 100
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ rear_width: 100 }]);
    // Delay by the +/- button: 1 ms a tap.
    posts.length = 0;
    const plus = rr.el("data-knob-nudge", "rear_delay");
    plus.attrs["data-dir"] = "1";
    rr.dispatch("click", { target: plus });
    assert.strictEqual(rr.el("data-knob-value", "rear_delay").textContent, "11 ms");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ rear_delay_ms: 11 }]);
    assert.strictEqual(K.current().target, "rear_delay");
    // Mode -> mirror: POST, sliders disabled in place, the focus lets go.
    posts.length = 0;
    rr.dispatch("click", { target: rr.el("data-rear-mode", "mirror") });
    await flush();
    assert.deepStrictEqual(posts, [{ rear_mode: "mirror" }]);
    assert.strictEqual(cr.writes, rWrites, "mode switch without a redraw");
    assert.strictEqual(rr.el("data-knob-input", "rear_width").disabled, true);
    assert.strictEqual(rr.el("data-knob-row", "rear_delay").style.opacity, ".45");
    assert.strictEqual(rr.el("data-rear-mode", "mirror").getAttribute("aria-pressed"), "true");
    assert.ok(rr.el("data-rear-mode", "mirror").classList.contains("is-active"));
    assert.strictEqual(K.current(), null, "a disabled slider loses the knob");
    assert.strictEqual(rr.querySelector("[data-rear-hint]").textContent, "Tył gra to samo co przód");
    assert.strictEqual(K.focus("rear_width"), false, "no focus on a disabled slider");
    // Back to ambience: enabled again.
    rr.dispatch("click", { target: rr.el("data-rear-mode", "ambience") });
    await flush();
    assert.strictEqual(rr.el("data-knob-input", "rear_width").disabled, false);
    assert.strictEqual(K.focus("rear_width"), true);
    rr.dispatch("click", { target: rr.el("data-rear-mode", "evil") });           // ignored
    await flush();
    assert.deepStrictEqual(posts, [{ rear_mode: "mirror" }, { rear_mode: "ambience" }]);

    // A failed mode POST: the old mode comes back (toggle + sliders).
    posts.length = 0;
    postStatus = 503;
    rr.dispatch("click", { target: rr.el("data-rear-mode", "mirror") });
    for (let i = 0; i < 4; i++) await flush();
    assert.deepStrictEqual(posts, [{ rear_mode: "mirror" }]);
    assert.strictEqual(Audio._state.rear_mode, "ambience", "mode restored");
    assert.ok(rr.el("data-rear-mode", "ambience").classList.contains("is-active"));
    assert.strictEqual(rr.el("data-rear-mode", "mirror").getAttribute("aria-pressed"), "false");
    assert.strictEqual(rr.el("data-knob-input", "rear_width").disabled, false);
    assert.ok(Audio._error.includes("Nie udało się"));
    // Network error: same.
    const okFetch = ctx.fetch;
    ctx.fetch = async () => { throw new Error("offline"); };
    rr.dispatch("click", { target: rr.el("data-rear-mode", "mirror") });
    for (let i = 0; i < 4; i++) await flush();
    assert.strictEqual(Audio._state.rear_mode, "ambience");
    ctx.fetch = okFetch;
    postStatus = 200;

    // Websocket: the matrix fails after the screen was drawn -> sliders
    // off and the reason shown, in place.
    const w0 = cr.writes;
    const chq = (matrix, reason) => ({ active: 4, quad_failed: false, rear_matrix: matrix, rear_reason: reason });
    screen.update({ audio_channels: chq(false, "matrix_failed") });
    assert.strictEqual(cr.writes, w0, "no redraw for a rear-only change");
    assert.strictEqual(rr.el("data-knob-input", "rear_delay").disabled, true);
    assert.ok(rr.querySelector("[data-rear-hint]").textContent.includes("nie uruchomił się"));
    // ... and comes back (e.g. a new card): enabled again.
    screen.update({ audio_channels: chq(true, "") });
    assert.strictEqual(rr.el("data-knob-input", "rear_delay").disabled, false);
    // Garbage reason / matrix values are not trusted as "unavailable".
    screen.update({ audio_channels: chq("x", 5) });
    assert.strictEqual(rr.el("data-knob-input", "rear_delay").disabled, false);
    // Rear changed by another client: values in place; the slider the
    // knob drives keeps its local value.
    K.focus("rear_delay");
    screen.update({ audio_rear: { mode: "ambience", width: 35, delay_ms: 25 } });
    assert.strictEqual(rr.el("data-knob-value", "rear_width").textContent, "35%");
    assert.strictEqual(rr.el("data-knob-input", "rear_width").value, "35");
    assert.strictEqual(Audio._state.rear_width, 35);
    assert.strictEqual(rr.el("data-knob-value", "rear_delay").textContent, "11 ms", "driven slider kept");
    // The same payload again changes nothing (applied once).
    Audio._state.rear_width = 40;
    screen.update({ audio_rear: { mode: "ambience", width: 35, delay_ms: 25 } });
    assert.strictEqual(Audio._state.rear_width, 40);
    // Mode from another client: toggled in place, the focus lets go.
    screen.update({ audio_rear: { mode: "mirror", width: 999, delay_ms: -3 } });
    assert.strictEqual(Audio._state.rear_mode, "mirror");
    assert.strictEqual(Audio._state.rear_width, 100, "clamped");
    assert.strictEqual(rr.el("data-knob-input", "rear_width").disabled, true);
    assert.strictEqual(K.current(), null);
    assert.strictEqual(cr.writes, w0);
    // Stereo now (e.g. quad graph failed): full redraw without the rear.
    screen.update({ audio_channels: { active: 2, quad_failed: true, rear_matrix: false, rear_reason: "" } });
    assert.ok(cr.writes > w0, "layout change redraws");
    assert.ok(!cr.html.includes("data-audio-rear") && cr.html.includes("Graf 4-kanałowy nie wstał"), cr.html);
    assert.ok(posts.every(p => !("rear_width" in p)), "an update never POSTs");
    screen.unmount();
    await flush();
    // No state (screen not loaded): ignored.
    screen.update({ audio_rear: { mode: "ambience", width: 1, delay_ms: 1 } });

    // Escaping of translated strings.
    ctx.App.t = (key, fallback) => (key === "fader_needs_quad" ? "<img src=x>" : fallback || key);
    html = draw(baseState({ configured: 2, active: 2 })).html;
    assert.ok(!html.includes("<img src=x>") && html.includes("&lt;img src=x&gt;"), html);
    ctx.App.t = (key, fallback) => fallback || key;

    // ── volume step ("Krok głośności") ────────────────────────────────
    // Pure helpers.
    assert.strictEqual(Audio.validStep(2), 2);
    assert.strictEqual(Audio.validStep("3"), 3);
    for (const bad of [0, 6, 7, 11, 2.5, "x", null, undefined, true]) {
        assert.strictEqual(Audio.validStep(bad), null, String(bad));
    }
    assert.deepStrictEqual([1, 2, 3, 4, 5, 10].map(s => Audio.stepCount(s)), [100, 50, 34, 25, 20, 10]);
    assert.strictEqual(Audio.stepCount(7), 20, "garbage = the default 5 %");
    assert.deepStrictEqual(Array.from(Audio.volumeSteps({})), [1, 2, 3, 4, 5, 10]);
    // The server list is filtered through the whitelist (no markup from it).
    assert.deepStrictEqual(Array.from(Audio.volumeSteps({ volume_steps: [2, "<b>", 7, 2, 10] })), [2, 10]);
    assert.deepStrictEqual(Array.from(Audio.volumeSteps({ volume_steps: ["<b>"] })), [1, 2, 3, 4, 5, 10]);

    // Markup: one 44 px button (.audio-btn) per step with its count and the
    // Polish plural; the configured step is active.
    const vsState = Object.assign(baseState({ configured: 4, active: 4 }),
                                  { volume_step: 2, volume_steps: [1, 2, 3, 4, 5, 10, "<x>"] });
    html = draw(vsState).html;
    assert.ok(html.includes("Krok głośności"), "title");
    for (const n of [1, 2, 3, 4, 5, 10]) {
        const m = html.match(new RegExp(`<button[^>]*data-volume-step="${n}"[^>]*>`));
        assert.ok(m, `step ${n}`);
        assert.ok(m[0].includes('class="audio-btn'), "44 px target class");
        assert.strictEqual(m[0].includes("is-active"), n === 2, `active ${n}`);
    }
    assert.ok(!html.includes("<x>"), "server garbage not rendered");
    assert.ok(html.includes("100 kroków") && html.includes("50 kroków") && html.includes("34 kroki")
              && html.includes("25 kroków") && html.includes("10 kroków"), html);
    assert.ok(!/onclick=/i.test(html), "no inline handlers");

    // A tap: optimistic, POST {volume_step}, refreshed in place.
    posts.length = 0;
    state = Object.assign({}, vsState);
    const cv = draw(vsState);
    const rv = cv.firstElementChild;
    const wv = cv.writes;
    rv.dispatch("click", { target: rv.el("data-volume-step", "10") });
    assert.strictEqual(Audio._state.volume_step, 10);
    assert.ok(rv.el("data-volume-step", "10").classList.contains("is-active"));
    assert.strictEqual(rv.el("data-volume-step", "10").getAttribute("aria-pressed"), "true");
    assert.ok(!rv.el("data-volume-step", "2").classList.contains("is-active"));
    await flush(); await flush();
    assert.deepStrictEqual(posts, [{ volume_step: 10 }]);
    assert.strictEqual(cv.writes, wv, "no full redraw");
    // Garbage is never sent.
    posts.length = 0;
    await Audio.setVolumeStep(7);
    await Audio.setVolumeStep("<b>");
    assert.deepStrictEqual(posts, []);
    // A rejected POST puts the previous step back.
    postStatus = 400;
    await Audio.setVolumeStep(1);
    assert.strictEqual(Audio._state.volume_step, 10);
    assert.ok(rv.el("data-volume-step", "10").classList.contains("is-active"));
    assert.ok(!rv.el("data-volume-step", "1").classList.contains("is-active"));
    postStatus = 200;
    // Applied but not saved ({ok:true, persisted:false}): the step stays
    // (it works now), but the driver is told it reverts at engine off.
    postBody = { ok: true, persisted: false };
    const okNp = await Audio.setVolumeStep(1);
    assert.strictEqual(okNp, true, "still applied");
    assert.strictEqual(Audio._state.volume_step, 1, "not rolled back");
    assert.ok(Audio._persistWarn.includes("nie zapisała się"), Audio._persistWarn);
    assert.strictEqual(Audio._error, "", "a warning, not a failure");
    const errEl = rv.querySelector("[data-audio-error]");
    assert.ok(errEl, "error line present");
    assert.ok(String(errEl.textContent).includes("nie zapisała się"), errEl.textContent);
    assert.strictEqual(errEl.style.display, "block");
    // An unrelated successful change (no "persisted" in the answer, or the
    // other endpoint) does not hide the warning.
    postBody = { ok: true };
    await Audio.setBass(1);
    await Audio._postQuiet({ loudness: 1 }, "/api/audio/dsp");
    assert.ok(String(errEl.textContent).includes("nie zapisała się"), "kept: " + errEl.textContent);
    assert.strictEqual(errEl.style.display, "block");
    postBody = { ok: true, persisted: true };
    await Audio._postQuiet({ loudness: 1 }, "/api/audio/dsp");
    assert.ok(Audio._persistWarn, "persisted:true of ANOTHER endpoint keeps it");
    // A failure in between is shown first, the warning comes back after it.
    postStatus = 400;
    await Audio.setBass(2);
    assert.ok(String(errEl.textContent).includes("Nie udało się"), errEl.textContent);
    postStatus = 200;
    postBody = { ok: true };
    await Audio.setBass(2);
    assert.ok(String(errEl.textContent).includes("nie zapisała się"), errEl.textContent);
    // A later save of the same endpoint that persists clears it.
    postBody = { ok: true, persisted: true };
    await Audio.setVolumeStep(2);
    assert.strictEqual(Audio._error, "");
    assert.strictEqual(Audio._persistWarn, "");
    assert.strictEqual(errEl.style.display, "none");
    postBody = null;
    screen.unmount();
    await flush();


    // ══ tabs, JVC-style settings (/api/audio/dsp) ═════════════════════

    // GET /api/audio/dsp as web_viewer sends it.
    const dspBody = () => ({
        loudness: 0, bass_boost: 0, vol_link: false, sound_response: 0, sound_lift: "off",
        space_enhance: "off", hpf_front_hz: 50, hpf_front_slope: 12, hpf_rear_hz: 50,
        hpf_rear_slope: 12, dta_position: "off", dta_car: "alfa156_sedan",
        dta_distances: {
            driver: { fl: 75, fr: 130, rl: 105, rr: 150 },
            passenger: { fl: 130, fr: 75, rl: 150, rr: 105 },
            front_all: { fl: 95, fr: 95, rl: 125, rr: 125 },
        },
        dta_gains: {
            driver: { fl: 0, fr: 0, rl: 0, rr: 0 },
            passenger: { fl: 0, fr: -2, rl: 0, rr: 0 },
            front_all: { fl: 0, fr: 0, rl: 0, rr: 0 },
        },
        volume_adjust: { android_auto: 0, bluetooth: -3, fm_radio: 0 },
        status: {
            enabled: true, active: true, reason: "", space_available: true,
            effects_db: { low: 0, mid: 0, high: 0 }, headroom_db: 3.5, attenuation_db: 3.5,
            source: "bluetooth", call_active: false,
        },
        choices: { hpf_hz: [0, 30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 180, 220, 250], hpf_slope: [12, 24] },
    });

    // ── pure helpers ──────────────────────────────────────────────────
    {
        const v = Audio.validDsp({
            loudness: 7, bass_boost: "3", vol_link: "true", sound_response: true,
            sound_lift: "<b>", space_enhance: "huge", hpf_front_hz: 55, hpf_front_slope: 18,
            hpf_rear_hz: 80, hpf_rear_slope: 24, dta_position: "roof",
            dta_distances: { driver: { fl: 9999, fr: -5, rl: "x", rr: 101.6 }, evil: { fl: 1 } },
            dta_gains: { passenger: { fl: 5, fr: -20 } },
            volume_adjust: { android_auto: 99, bluetooth: -99, fm_radio: NaN, evil: 3 },
            status: { attenuation_db: Infinity, source: "<script>", reason: "pwned",
                      effects_db: { low: 1e9 }, space_available: "no" },
        });
        // Garbage -> the neutral value (as audio_state.load_dsp_settings).
        assert.strictEqual(v.loudness, 0);
        assert.strictEqual(v.bass_boost, 0);
        assert.strictEqual(v.vol_link, false);
        assert.strictEqual(v.sound_response, 0);
        assert.strictEqual(v.sound_lift, "off");
        assert.strictEqual(v.space_enhance, "off");
        assert.strictEqual(v.hpf_front_hz, 0, "55 Hz is not a choice");
        assert.strictEqual(v.hpf_front_slope, 12);
        assert.strictEqual(v.hpf_rear_hz, 80);
        assert.strictEqual(v.hpf_rear_slope, 24);
        assert.strictEqual(v.dta_position, "off");
        assert.deepStrictEqual(JSON.parse(JSON.stringify(v.dta_distances.driver)), { fl: 610, fr: 0, rl: 0, rr: 102 });
        assert.ok(!("evil" in v.dta_distances));
        assert.deepStrictEqual(JSON.parse(JSON.stringify(v.dta_gains.passenger)), { fl: 0, fr: -8, rl: 0, rr: 0 });
        assert.deepStrictEqual(JSON.parse(JSON.stringify(v.volume_adjust)), { android_auto: 6, bluetooth: -15, fm_radio: 0 });
        assert.strictEqual(v.status.attenuation_db, 0);
        assert.strictEqual(v.status.source, null);
        assert.strictEqual(v.status.reason, "");
        assert.strictEqual(v.status.effects_db.low, 30);
        assert.strictEqual(v.status.space_available, null);
        assert.strictEqual(Audio.validDsp(null).status, null);
        assert.strictEqual(Audio.validDsp("x").dta_position, "off");
        // data-* strings back to typed whitelisted values.
        assert.strictEqual(Audio.parseChoice("loudness", "2"), 2);
        assert.strictEqual(Audio.parseChoice("vol_link", "true"), true);
        assert.strictEqual(Audio.parseChoice("vol_link", "false"), false);
        assert.strictEqual(Audio.parseChoice("hpf_rear_hz", "0"), 0);
        assert.strictEqual(Audio.parseChoice("sound_lift", "middle"), "middle");
        for (const [k, t] of [["loudness", "3"], ["loudness", "1.0"], ["hpf_front_hz", "55"],
                              ["evil", "1"], ["__proto__", "x"], ["dta_reset", "true"]]) {
            assert.strictEqual(Audio.parseChoice(k, t), undefined, `${k}:${t}`);
        }
        // DTA delays: the farthest speaker 0, the others (max - own) / 343 m/s.
        const d = Audio.dtaDelaysMs({ fl: 75, fr: 130, rl: 105, rr: 150 });
        assert.strictEqual(d.rr, 0);
        assert.ok(Math.abs(d.fl - 75 / 343 * 10) < 1e-9, d.fl);
        assert.ok(Math.abs(d.fr - 20 / 343 * 10) < 1e-9, d.fr);
        assert.strictEqual(Audio.dtaDelaysMs({ fl: 0, fr: 610, rl: 610, rr: 610 }).fl, 17.784256559766764);
        assert.strictEqual(Audio.dtaDelaysMs(null).fl, 0);
        // A server choice list narrows the whitelist, never widens it.
        Audio._state = { dsp: Audio.validDsp({ choices: { hpf_hz: [0, 50, 999, "<b>"] } }) };
        assert.deepStrictEqual(Array.from(Audio.options("hpf_front_hz")), [0, 50]);
        Audio._state = { dsp: Audio.validDsp({ choices: { hpf_hz: [999] } }) };
        assert.strictEqual(Audio.options("hpf_rear_hz").length, 14, "nothing valid: the whitelist");
        assert.deepStrictEqual(Array.from(Audio.options("sound_lift")), ["off", "low", "middle", "high"]);
        Audio._state = null;
    }

    // ── tabs ──────────────────────────────────────────────────────────
    const tabState = () => Object.assign(baseState({ configured: 4, active: 4, rear_matrix: true, rear_reason: "" }),
                                         { rear_mode: "ambience", rear_width: 60, rear_delay_ms: 10, mid: 2,
                                           volume_step: 5, dsp: Audio.validDsp(dspBody()) });
    // A zero preamp (normal volume): the plain "prevents clipping" hint.
    {
        const st0 = tabState();
        st0.dsp.status.attenuation_db = 0;
        const h0 = draw(st0).html;
        assert.ok(h0.includes("auto, chroni przed przesterem") && !h0.includes("ścisza resztę"), "idle hint");
    }
    Audio._tab = "eq";
    let ct = draw(tabState());
    html = ct.html;
    for (const t of ["eq", "fx", "stage", "xover", "volume"]) {
        assert.ok(new RegExp(`role="tab" data-audio-tab="${t}"`).test(html), t);
        assert.ok(html.includes(`data-audio-panel="${t}"`), t);
    }
    assert.ok(/data-audio-panel="eq" id="audio-panel-eq" role="tabpanel"\s+style="display:block"/.test(html), "eq shown");
    assert.ok(/data-audio-panel="fx" id="audio-panel-fx" role="tabpanel"\s+style="display:none"/.test(html), "fx hidden");
    for (const label of ["Korektor", "Efekty", "Scena", "Zwrotnica", "Głośność"]) assert.ok(html.includes(`>${label}</button>`), label);
    // Every panel is drawn once, with its controls.
    for (const t of ["mid", "dta_dist_fl", "dta_gain_rr", "vol_adj_android_auto", "vol_adj_fm_radio", "rear_width"]) {
        assert.ok(html.includes(`data-knob-row="${t}"`), t);
    }
    for (const o of ["loudness:2", "bass_boost:5", "vol_link:true", "sound_response:3", "sound_lift:high",
                     "space_enhance:large", "hpf_front_hz:0", "hpf_rear_hz:250", "hpf_front_slope:24",
                     "dta_position:front_all"]) {
        assert.ok(html.includes(`data-dsp-opt="${o}"`), o);
    }
    assert.ok(html.includes("Przywróć preset 156") && html.includes("data-dta-car"), "reset + diagram");
    assert.ok(html.includes("Preamp (auto): −3,5 dB"), "preamp in the rail");
    // A non-zero preamp: the hint says the EQ lowers the rest at this volume.
    assert.ok(html.includes("korektor ścisza resztę"), "preamp active hint");
    assert.ok(html.includes('title="Zapas przed przesterowaniem — Liczone automatycznie'), "explained");
    assert.ok(html.includes("EASY EQ") === false && html.includes("Barwa: bas, środek, góra"), html);
    // Units on the values.
    assert.ok(/data-knob-value="mid"[^>]*>\+2 dB<\/button>/.test(html), "mid +2 dB (1 dB a JVC step)");
    assert.ok(html.includes(">0 dB</span>"), "EQ band with dB");
    assert.ok(html.includes(">P2</span>"), "fader +2 = P2 (przód)");
    // DTA off: the driver's table is shown (dimmed), not the passenger's -2 dB.
    assert.ok(html.includes(">75 cm</button>") && !html.includes(">-2 dB</button>"), "driver table shown (DTA off)");
    assert.ok(html.includes(">-3 dB</span>"), "volume adjust in dB");
    assert.ok(!/\son[a-z]+=/.test(html), "no inline event handlers");
    // Every knob row is a whitelisted knob target (the backend refuses any
    // other lease), and every whitelisted target has its row on the screen.
    {
        const rows = new Set([...html.matchAll(/data-knob-row="([^"]+)"/g)].map(m => m[1]));
        for (const t of rows) assert.ok(K.isTarget(t), `row ${t} is not a knob target`);
        const all = ["bass", "treble", "fader", "balance", "rear_width", "rear_delay", "mid",
                     "startup_volume", "startup_volume_max", "preamp_reserve"]
            .concat([0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map(i => `eq${i}`))
            .concat(["fl", "fr", "rl", "rr"].flatMap(sp => [`dta_dist_${sp}`, `dta_gain_${sp}`]))
            .concat(["android_auto", "bluetooth", "fm_radio"].map(s => `vol_adj_${s}`));
        for (const t of all) assert.ok(K.isTarget(t) && rows.has(t), `target ${t} has no row`);
        assert.strictEqual(rows.size, all.length);
        // 44 px: every button is an .audio-btn (min 44x44 in themes.css).
        for (const m of html.matchAll(/<button[^>]*>/g)) assert.ok(m[0].includes('class="audio-btn'), m[0]);
    }
    // Switching: no redraw, panels and the tab flip, the choice is remembered.
    let rt = ct.firstElementChild;
    const tw = ct.writes;
    sent.length = 0;
    rt.dispatch("click", { target: rt.el("data-knob-toggle", "bass") });
    assert.strictEqual(K.current().target, "bass");
    rt.dispatch("click", { target: rt.el("data-audio-tab", "stage") });
    assert.strictEqual(ct.writes, tw, "a tab switch does not redraw");
    assert.strictEqual(rt.el("data-audio-panel", "stage").style.display, "block");
    assert.strictEqual(rt.el("data-audio-panel", "eq").style.display, "none");
    assert.strictEqual(rt.el("data-audio-tab", "stage").getAttribute("aria-selected"), "true");
    assert.ok(rt.el("data-audio-tab", "stage").classList.contains("is-active"));
    assert.strictEqual(rt.el("data-audio-tab", "eq").getAttribute("aria-selected"), "false");
    assert.strictEqual(K.current(), null, "the knob is given back on a tab switch");
    assert.strictEqual(Audio._tab, "stage");
    rt.dispatch("click", { target: rt.el("data-audio-tab", "evil") });            // ignored
    assert.strictEqual(Audio._tab, "stage");
    // A redraw (preset) and a new visit keep the tab.
    ct = draw(tabState());
    assert.ok(/data-audio-panel="stage" id="audio-panel-stage" role="tabpanel"\s+style="display:block"/.test(ct.html));
    screen.unmount();
    await flush();
    assert.strictEqual(Audio._tab, "stage", "kept in memory across visits");

    // ── effects: segmented, optimistic, one POST to /api/audio/dsp ─────
    state = tabState();
    dspState = dspBody();
    Audio._tab = "fx";
    ct = draw(tabState());
    rt = ct.firstElementChild;
    const fw = ct.writes;
    posts.length = 0;
    postUrls.length = 0;
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "loudness:1") });
    assert.strictEqual(Audio._state.dsp.loudness, 1, "optimistic");
    assert.ok(rt.el("data-dsp-opt", "loudness:1").classList.contains("is-active"));
    assert.strictEqual(rt.el("data-dsp-opt", "loudness:1").getAttribute("aria-pressed"), "true");
    assert.ok(!rt.el("data-dsp-opt", "loudness:0").classList.contains("is-active"));
    await flush(); await flush();
    assert.deepStrictEqual(posts, [{ loudness: 1 }]);
    assert.deepStrictEqual(postUrls, ["/api/audio/dsp"]);
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "vol_link:true") });
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "sound_lift:middle") });
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "hpf_rear_hz:80") });
    await flush(); await flush(); await flush(); await flush();
    assert.deepStrictEqual(posts.slice(1), [{ vol_link: true }, { sound_lift: "middle" }, { hpf_rear_hz: 80 }]);
    assert.strictEqual(ct.writes, fw, "no redraw");
    // Garbage from the DOM is never sent.
    posts.length = 0;
    for (const bad of ["loudness:7", "evil:1", "loudness", ":1", "dta_reset:true", "bass_boost:+1"]) {
        rt.dispatch("click", { target: rt.el("data-dsp-opt", bad) });
    }
    await Audio.setChoice("loudness", "1");
    await Audio.setChoice("hpf_front_hz", 55);
    await flush();
    assert.deepStrictEqual(posts, []);
    // A rejected POST puts the old value back (in place) and shows the error.
    postStatus = 400;
    await Audio.setChoice("bass_boost", 3);
    assert.strictEqual(Audio._state.dsp.bass_boost, 0, "rolled back");
    assert.ok(rt.el("data-dsp-opt", "bass_boost:0").classList.contains("is-active"));
    assert.ok(!rt.el("data-dsp-opt", "bass_boost:3").classList.contains("is-active"));
    assert.ok(Audio._error.includes("Nie udało się"));
    // 200 {ok:false} (the controller refused it) is a failure too.
    postStatus = 200;
    postBody = { ok: false };
    await Audio.setChoice("bass_boost", 2);
    assert.strictEqual(Audio._state.dsp.bass_boost, 0);
    postBody = null;
    await Audio.setChoice("bass_boost", 2);
    assert.strictEqual(Audio._state.dsp.bass_boost, 2);
    assert.strictEqual(Audio._error, "");
    // The preamp follows: a moment after a successful change the status is
    // re-read and shown in place.
    gets.length = 0;
    dspState.status.attenuation_db = 6;
    dspState.status.effects_db = { low: 5, mid: 0, high: 2 };
    clock.advance(900);
    for (let i = 0; i < 4; i++) await flush();
    assert.deepStrictEqual(gets, ["/api/audio/dsp"], "one status read");
    assert.strictEqual(rt.querySelector("[data-dsp-preamp]").textContent, "Preamp (auto): −6,0 dB");
    assert.ok(rt.querySelector("[data-dsp-preamp-hint]").textContent.includes("ścisza resztę"), "hint in place");
    assert.strictEqual(rt.querySelector("[data-fx-now]").textContent, "Teraz: 80 Hz +5 dB · 2,5 kHz 0 dB · 8 kHz +2 dB");
    assert.strictEqual(Audio._state.dsp.bass_boost, 2, "a status read leaves the settings alone");
    // Space enhance without the matrix graph: disabled with its note.
    {
        const st = tabState();
        st.dsp.status.space_available = false;
        const h = draw(st).html;
        assert.ok(/data-dsp-opt="space_enhance:small"[^>]*disabled/.test(h), h);
        assert.ok(h.includes("Poszerzenie wymaga trybu kwadro"), h);
        assert.ok(!/data-dsp-opt="loudness:1"[^>]*disabled/.test(h));
        // DSP disabled in the config: the note is shown.
        st.dsp.status.reason = "disabled";
        assert.ok(draw(st).html.includes("Efekty wyłączone w konfiguracji"));
        // No DSP route at all: a note instead of the controls, no crash.
        st.dsp = null;
        const h2 = draw(st).html;
        assert.ok(h2.includes("Ustawienia efektów niedostępne") && !h2.includes("data-dsp-opt"), h2);
        assert.ok(!h2.includes("data-knob-row=\"dta_dist_fl\""));
    }
    screen.unmount();
    await flush();
    assert.strictEqual(clock.pending(), 0, "no timers left behind");

    // ── DTA ───────────────────────────────────────────────────────────
    state = tabState();
    dspState = dspBody();
    Audio._tab = "stage";
    ct = draw(tabState());
    rt = ct.firstElementChild;
    const dw = ct.writes;
    posts.length = 0;
    postUrls.length = 0;
    // Off: the rows are there but disabled, the reset too; the knob refuses.
    assert.ok(/data-knob-toggle="dta_dist_fl"[^>]*disabled/.test(ct.html), "disabled while off");
    assert.ok(/data-dta-reset disabled/.test(ct.html));
    assert.strictEqual(K.focus("dta_dist_fl"), false);
    assert.ok(ct.html.includes("Wyrównanie wyłączone"), "off hint");
    // Driver: enabled in place, the driver's values, the head on the left seat.
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "dta_position:driver") });
    await flush(); await flush();
    assert.deepStrictEqual(posts, [{ dta_position: "driver" }]);
    assert.strictEqual(rt.el("data-knob-toggle", "dta_dist_fl").disabled, false);
    assert.strictEqual(rt.querySelector("[data-dta-reset]").disabled, false);
    assert.strictEqual(rt.el("data-dta-row", "fl").style.opacity, "");
    assert.strictEqual(rt.querySelector("[data-dta-head]").getAttribute("cx"), "57");
    assert.strictEqual(rt.querySelector("[data-dta-head]").style.opacity, "1");
    assert.strictEqual(rt.el("data-dta-delay", "fl").textContent, "opóźn. 2,2 ms");
    assert.strictEqual(rt.el("data-dta-delay", "rr").textContent, "opóźn. 0,0 ms");
    // Passenger: its own table (fr -2 dB), the head moves right.
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "dta_position:passenger") });
    await flush(); await flush();
    assert.strictEqual(rt.el("data-knob-value", "dta_gain_fr").textContent, "-2 dB");
    assert.strictEqual(rt.el("data-knob-value", "dta_dist_fl").textContent, "130 cm");
    assert.strictEqual(rt.querySelector("[data-dta-head]").getAttribute("cx"), "103");
    assert.strictEqual(rt.querySelector('[data-dta-line="rl"]').getAttribute("x1"), "103");
    // The knob on a distance: 2 cm a detent, the delays follow at once,
    // one debounced POST with only that speaker of that position.
    posts.length = 0;
    postUrls.length = 0;
    rt.dispatch("click", { target: rt.el("data-knob-toggle", "dta_dist_fr") });
    K.onPayload({ knob_focus: { target: "dta_dist_fr", seq: 30, steps: 3 } });
    assert.strictEqual(rt.el("data-knob-value", "dta_dist_fr").textContent, "81 cm", "3 detents x 2 cm");
    assert.strictEqual(rt.el("data-knob-big", "dta_dist_fr").textContent, "81 cm");
    assert.strictEqual(rt.el("data-dta-delay", "fr").textContent, "opóźn. 2,0 ms", "(150 - 81) / 343");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ dta_distances: { passenger: { fr: 81 } } }]);
    assert.deepStrictEqual(postUrls, ["/api/audio/dsp"]);
    // Level by the − button: -3 dB, clamped at -8.
    posts.length = 0;
    const minus = rt.el("data-knob-nudge", "dta_gain_fr");
    minus.attrs["data-dir"] = "-1";
    rt.dispatch("click", { target: minus });
    K.onPayload({ knob_focus: { target: "dta_gain_fr", seq: 31, steps: -20 } });
    assert.strictEqual(rt.el("data-knob-value", "dta_gain_fr").textContent, "-8 dB");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ dta_gains: { passenger: { fr: -8 } } }]);
    assert.strictEqual(ct.writes, dw, "no redraw");
    // Direct calls validate too.
    posts.length = 0;
    Audio.setDta("dist", "xx", 5);
    Audio.setDta("evil", "fl", 5);
    Audio.setDta("dist", "fl", "abc");
    await flush();
    assert.deepStrictEqual(posts, []);
    Audio.setDta("dist", "fl", 9999);
    await flush();
    assert.deepStrictEqual(posts, [{ dta_distances: { passenger: { fl: 610 } } }], "clamped");
    // Reset: a tap only asks; "Anuluj" closes; "Przywróć" POSTs and shows
    // the server's values in place (also on the slider the knob drives).
    posts.length = 0;
    K.release("test");
    rt.dispatch("click", { target: rt.querySelector("[data-dta-reset]") });
    assert.strictEqual(rt.querySelector("[data-dta-confirm]").style.display, "flex");
    assert.strictEqual(rt.querySelector("[data-dta-reset]").style.display, "none");
    await flush();
    assert.deepStrictEqual(posts, [], "no POST before the confirmation");
    rt.dispatch("click", { target: rt.querySelector("[data-dta-reset-no]") });
    assert.strictEqual(rt.querySelector("[data-dta-confirm]").style.display, "none");
    rt.dispatch("click", { target: rt.querySelector("[data-dta-reset]") });
    dspState = dspBody();
    dspState.dta_position = "passenger";
    gets.length = 0;
    rt.dispatch("click", { target: rt.querySelector("[data-dta-reset-yes]") });
    for (let i = 0; i < 8; i++) await flush();
    assert.deepStrictEqual(posts, [{ dta_reset: true }]);
    assert.deepStrictEqual(gets, ["/api/audio/dsp"]);
    assert.strictEqual(rt.querySelector("[data-dta-confirm]").style.display, "none");
    assert.strictEqual(rt.el("data-knob-value", "dta_dist_fr").textContent, "75 cm");
    assert.strictEqual(rt.el("data-knob-value", "dta_dist_fl").textContent, "130 cm");
    // The knob still edits the (refilled) state after a reset.
    posts.length = 0;
    K.focus("dta_dist_fr");
    K.onPayload({ knob_focus: { target: "dta_dist_fr", seq: 32, steps: 1 } });
    assert.strictEqual(rt.el("data-knob-value", "dta_dist_fr").textContent, "77 cm");
    assert.strictEqual(Audio._state.dsp.dta_distances.passenger.fr, 77);
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ dta_distances: { passenger: { fr: 77 } } }]);
    // Back to off: rows disabled again, the focus lets go.
    K.focus("dta_dist_rl");
    rt.dispatch("click", { target: rt.el("data-dsp-opt", "dta_position:off") });
    await flush(); await flush();
    assert.strictEqual(rt.el("data-knob-toggle", "dta_dist_rl").disabled, true);
    assert.strictEqual(rt.el("data-dta-row", "rl").style.opacity, ".45");
    assert.strictEqual(K.current(), null, "a disabled DTA row loses the knob");
    assert.strictEqual(rt.querySelector("[data-dta-head]").style.opacity, "0");
    await Audio.dtaReset();                                    // nothing to reset while off
    posts.length = 0;
    await flush();
    assert.deepStrictEqual(posts, []);
    screen.unmount();
    await flush();

    // ── volume adjust + the playing source ────────────────────────────
    state = tabState();
    dspState = dspBody();
    Audio._tab = "volume";
    ct = draw(tabState());
    rt = ct.firstElementChild;
    html = ct.html;
    assert.ok(/data-source-row="bluetooth"/.test(html) && html.includes("gra teraz"), "bluetooth marked");
    assert.ok(/data-source-tag="bluetooth" style="[^"]*display:inline/.test(html));
    assert.ok(/data-source-tag="android_auto" style="[^"]*display:none/.test(html));
    assert.ok(html.includes("zarezerwowane"), "fm radio reserved note");
    assert.ok(html.includes("Restart komputera") && html.includes("Krok głośności"), html);
    posts.length = 0;
    postUrls.length = 0;
    rt.dispatch("click", { target: rt.el("data-knob-toggle", "vol_adj_android_auto") });
    K.onPayload({ knob_focus: { target: "vol_adj_android_auto", seq: 40, steps: 30 } });
    assert.strictEqual(rt.el("data-knob-value", "vol_adj_android_auto").textContent, "+6 dB", "clamped at +6");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ volume_adjust: { android_auto: 6 } }]);
    assert.deepStrictEqual(postUrls, ["/api/audio/dsp"]);
    // The playing source from the payload: marked in place, garbage = none.
    screen.update({ audio_source: "android_auto" });
    assert.strictEqual(rt.el("data-source-tag", "android_auto").style.display, "inline");
    assert.strictEqual(rt.el("data-source-tag", "bluetooth").style.display, "none");
    assert.strictEqual(rt.el("data-source-row", "android_auto").style.borderColor, "var(--color-primary)");
    screen.update({ audio_source: "<img>" });
    assert.strictEqual(rt.el("data-source-tag", "android_auto").style.display, "none");
    // A volume change re-reads the preamp (debounced, once).
    gets.length = 0;
    screen.update({ audio_volume: 30 });
    screen.update({ audio_volume: 31 });
    screen.update({ audio_volume: 33 });
    clock.advance(900);
    for (let i = 0; i < 4; i++) await flush();
    assert.deepStrictEqual(gets, ["/api/audio/dsp"]);
    // Escaping of translated text in the new tabs.
    ctx.App.t = (key, fallback) => (key === "source_bluetooth" || key === "dta_reset_156" || key === "loudness_hint"
        ? "<img src=x onerror=1>" : fallback || key);
    html = draw(tabState()).html;
    assert.ok(!html.includes("<img src=x") && html.includes("&lt;img src=x onerror=1&gt;"), "escaped");
    ctx.App.t = (key, fallback) => fallback || key;
    screen.unmount();
    await flush();
    assert.strictEqual(clock.pending(), 0, "no timers left behind");
    // Only the two audio endpoints are ever POSTed to.
    posts.length = 0;
    postUrls.length = 0;
    await Audio._request({ bass: 1 }, "http://evil.example/x");
    assert.deepStrictEqual(postUrls, ["/api/audio/eq"]);
    // A new visit loads the saved DSP settings (GET /api/audio/dsp) and
    // draws them: what was persisted is what the screen shows.
    state = tabState();
    delete state.dsp;
    dspState = dspBody();
    Object.assign(dspState, { loudness: 2, dta_position: "front_all", hpf_front_hz: 60 });
    Audio._tab = "fx";
    const cv2 = makeContainer();
    screen.render(cv2, "modern", {});
    for (let i = 0; i < 6; i++) await flush();
    assert.strictEqual(Audio._state.dsp.loudness, 2);
    assert.ok(/audio-btn is-active" data-dsp-opt="loudness:2"/.test(cv2.html), "saved loudness shown");
    assert.ok(/audio-btn is-active" data-dsp-opt="dta_position:front_all"/.test(cv2.html));
    assert.ok(/audio-btn is-active" data-dsp-opt="hpf_front_hz:60"/.test(cv2.html));
    assert.ok(cv2.html.includes(">95 cm</button>"), "front_all table");
    screen.unmount();
    await flush();
    assert.strictEqual(clock.pending(), 0);
    Audio._tab = "eq";
    dspState = null;

    // ── review fixes: DSP not in the graph, races, rollbacks, units ───
    {
        // The effect stages are not in the graph (dsp_failed): no preamp
        // value, no "effects now", the note on every tab with DSP controls.
        const st = tabState();
        st.dsp.status = Audio.validStatus({ active: false, reason: "dsp_failed", attenuation_db: 6,
                                            effects_db: { low: 6, mid: 0, high: 0 } });
        let c = draw(st);
        let h = c.html;
        assert.ok(!h.includes("Preamp (auto)"), "no fictional preamp");
        assert.ok(h.includes("Preamp: brak (efekty wyłączone)"), h);
        assert.ok(/data-dsp-preamp-hint style="[^"]*display:none/.test(h));
        assert.ok(/data-fx-now style="[^"]*">\s*<\/p>/.test(h), "effects now empty");
        const notes = h.match(/data-dsp-note role="status" style="[^"]*display:block">Efekty nie uruchomiły się/g) || [];
        assert.strictEqual(notes.length, 4, "Efekty, Scena (DTA), Zwrotnica, Głośność");
        // ... and in place when the status changes.
        let r = c.firstElementChild;
        st.dsp.status = Audio.validStatus(Object.assign(dspBody().status, { attenuation_db: 6 }));
        screen.refreshStatus();
        assert.strictEqual(r.querySelector("[data-dsp-preamp]").textContent, "Preamp (auto): −6,0 dB");
        assert.strictEqual(r.querySelector("[data-dsp-preamp-hint]").style.display, "block");
        assert.strictEqual(r.querySelector("[data-dsp-note]").style.display, "none");
        st.dsp.status = Audio.validStatus({ active: false, reason: "disabled", attenuation_db: 6 });
        screen.refreshStatus();
        assert.strictEqual(r.querySelector("[data-dsp-preamp]").textContent, "Preamp: brak (efekty wyłączone)");
        assert.strictEqual(r.querySelector("[data-fx-now]").textContent, "");
        assert.ok(r.querySelector("[data-dsp-note]").textContent.includes("audio.dsp_enabled"));
        assert.strictEqual(r.querySelector("[data-dsp-note]").style.display, "block");
        // Active: the notes are there but hidden; the preamp explained
        // on screen (no tooltip on a touchscreen).
        h = draw(tabState()).html;
        assert.strictEqual((h.match(/data-dsp-note role="status" style="[^"]*display:none"/g) || []).length, 4);
        // (tabState has a 3.5 dB preamp: the "EQ lowers the rest" hint;
        // the idle one is checked at the tabs above.)
        assert.ok(h.includes("korektor ścisza resztę"), "short preamp hint");
        // JVC (AUX): the fixed EQ reserve is not "near max" — only what
        // the preamp takes beyond it is; garbage reserve / bypass lists
        // are dropped.
        {
            const sj = tabState();
            sj.dsp.status = Audio.validStatus(Object.assign(dspBody().status,
                { attenuation_db: 6, reserve_db: 6 }));
            h = draw(sj).html;
            assert.ok(h.includes("Preamp (auto): −6,0 dB"), h);
            assert.ok(h.includes("stały zapas na korektor (tryb JVC)"), "reserve hint");
            assert.ok(!h.includes("korektor ścisza resztę"), "the reserve is not near max");
            sj.dsp.status = Audio.validStatus(Object.assign(dspBody().status,
                { attenuation_db: 8, reserve_db: 6 }));
            assert.ok(draw(sj).html.includes("korektor ścisza resztę"), "beyond the reserve");
            assert.ok(/data-eq-bypass role="alert" style="[^"]*display:none/.test(h), "no bypass: hidden");
            const bad = Audio.validStatus({ reserve_db: 99, eq_bypass: ["<b>x</b>", 5, "autoapp", "a".repeat(60)] });
            assert.strictEqual(bad.reserve_db, 12);
            assert.deepStrictEqual(Array.from(bad.eq_bypass), ["autoapp"]);
            assert.deepStrictEqual(Array.from(Audio.validStatus({}).eq_bypass), []);
            // Music straight into the card: ONE short line in the rail
            // (label + count, never wraps; it takes the preamp hint's
            // place so the rail does not grow), the names on the
            // Głośność card. In place too.
            sj.dsp.status = Audio.validStatus(Object.assign(dspBody().status,
                { eq_bypass: ["bluez_input.AA_BB.2", "autoapp"] }));
            const cj = draw(sj);
            assert.ok(/data-eq-bypass role="alert" style="[^"]*white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:block[^"]*">Korektor pominięty \(2\)</.test(cj.html), cj.html);
            assert.ok(/data-dsp-preamp-hint style="[^"]*display:none/.test(cj.html), "hint gives way");
            assert.ok(!/data-eq-bypass role="alert"[^>]*>[^<]*bluez_input/.test(cj.html), "no names in the rail");
            assert.ok(/data-eq-bypass-detail role="status" style="[^"]*display:block[^"]*">Korektor pominięty: bluez_input\.AA_BB\.2, autoapp</.test(cj.html), cj.html);
            const rj = cj.firstElementChild;
            sj.dsp.status = Audio.validStatus(dspBody().status);
            screen.refreshStatus();
            assert.strictEqual(rj.querySelector("[data-eq-bypass]").style.display, "none");
            assert.strictEqual(rj.querySelector("[data-eq-bypass-detail]").style.display, "none");
            assert.strictEqual(rj.querySelector("[data-dsp-preamp-hint]").style.display, "block");
            sj.dsp.status = Audio.validStatus(Object.assign(dspBody().status, { eq_bypass: ["autoapp"] }));
            screen.refreshStatus();
            assert.strictEqual(rj.querySelector("[data-eq-bypass]").textContent, "Korektor pominięty (1)");
            assert.strictEqual(rj.querySelector("[data-eq-bypass-detail]").textContent, "Korektor pominięty: autoapp");
            assert.strictEqual(rj.querySelector("[data-dsp-preamp-hint]").style.display, "none");
        }
        // English: the effect frequencies with the English separator.
        ctx.App.t = (key, fallback) => (key === "decimal_sep" ? "." : fallback || key);
        h = draw(tabState()).html;
        assert.ok(h.includes("80 Hz 0 dB") && h.includes("2.5 kHz") && h.includes("8 kHz"), h);
        assert.ok(!h.includes("2,5 kHz"));
        ctx.App.t = (key, fallback) => fallback || key;
        assert.ok(draw(tabState()).html.includes("2,5 kHz"));
        // During a call no source adjust applies: none is marked.
        const sc = tabState();
        sc.dsp.status.call_active = true;
        h = draw(sc).html;
        assert.ok(/data-source-tag="bluetooth" style="[^"]*display:none/.test(h), "no source during a call");
        // HPF "Wył.": the slope is greyed out, in place too.
        const sh = tabState();
        sh.dsp.hpf_front_hz = 0;
        c = draw(sh);
        r = c.firstElementChild;
        assert.ok(/data-dsp-opt="hpf_front_slope:12"[^>]*disabled/.test(c.html));
        assert.ok(!/data-dsp-opt="hpf_rear_slope:12"[^>]*disabled/.test(c.html));
        await Audio.setChoice("hpf_rear_hz", 0);
        assert.strictEqual(r.el("data-dsp-opt", "hpf_rear_slope:24").disabled, true);
        await Audio.setChoice("hpf_front_hz", 60);
        assert.strictEqual(r.el("data-dsp-opt", "hpf_front_slope:24").disabled, false);
        // No preset list from the API: the JVC set, not the legacy one.
        const sp = tabState();
        delete sp.presets;
        h = draw(sp).html;
        for (const name of ["flat", "drive_1", "drive_3", "hard_rock", "classical", "custom"]) {
            assert.ok(h.includes(`data-audio-preset="${name}"`), name);
        }
        assert.ok(!h.includes('data-audio-preset="rock"') && !h.includes('data-audio-preset="bass_boost"'));
        screen.unmount();
        await flush();
    }
    {
        // Two presets tapped quickly while the first reload is still
        // reading: the screen ends on the second one (the reload reads
        // again after the second write).
        dspState = dspBody();
        state = Object.assign(tabState(), { preset: "drive_1", presets: Array.from(Audio.PRESET_FALLBACK) });
        Audio._tab = "eq";
        const c = draw(Object.assign(tabState(), { presets: Array.from(Audio.PRESET_FALLBACK) }));
        posts.length = 0;
        holdGets = true;
        Audio.setPreset("drive_1");
        for (let i = 0; i < 6; i++) await flush();
        assert.strictEqual(heldGets.length, 1, "the first reload is reading");
        state.preset = "drive_2";
        Audio.setPreset("drive_2");
        for (let i = 0; i < 6; i++) await flush();
        assert.deepStrictEqual(posts, [{ preset: "drive_1" }, { preset: "drive_2" }]);
        holdGets = false;
        while (heldGets.length) heldGets.shift()();
        for (let i = 0; i < 12; i++) await flush();
        assert.strictEqual(Audio._state.preset, "drive_2", "not the stale drive_1");
        assert.ok(/aria-pressed="true"\s+data-audio-preset="drive_2"/.test(c.html), "drive_2 shown");
        assert.strictEqual(Audio._loadP, null);
        screen.unmount();
        await flush();
    }
    {
        // A failed commit of a continuous value puts the confirmed value
        // back: pill, slider, badge and the knob.
        dspState = dspBody();
        const st = tabState();
        st.dsp.dta_position = "driver";
        state = tabState();
        const c = draw(st);
        const r = c.firstElementChild;
        posts.length = 0;
        // EQ band (and the preset it turned "custom").
        postStatus = 400;
        await Audio.setBand(3, 5);
        assert.strictEqual(Audio._state.gains[3], 0, "band rolled back");
        assert.strictEqual(Audio._state.preset, "flat");
        assert.strictEqual(r.el("data-knob-value", "eq3").textContent, "0 dB");
        assert.strictEqual(r.el("data-knob-input", "eq3").value, "0");
        // Middle through the knob: the knob's own value follows too.
        K.focus("mid");
        K.onPayload({ knob_focus: { target: "mid", seq: 50, steps: 3 } });
        assert.strictEqual(r.el("data-knob-value", "mid").textContent, "+5 dB");
        clock.advance(450);
        for (let i = 0; i < 4; i++) await flush();
        assert.strictEqual(Audio._state.mid, 2, "mid rolled back");
        assert.strictEqual(r.el("data-knob-value", "mid").textContent, "+2 dB");
        assert.strictEqual(r.el("data-knob-big", "mid").textContent, "+2 dB");
        assert.strictEqual(r.el("data-knob-input", "mid").value, "2");
        assert.strictEqual(K.current().value, 2, "the next detent starts from +2");
        K.release("test");
        // DTA distance: the value and the computed delay.
        await Audio.setDta("dist", "fl", 200);
        assert.strictEqual(Audio._state.dsp.dta_distances.driver.fl, 75);
        assert.strictEqual(r.el("data-knob-value", "dta_dist_fl").textContent, "75 cm");
        assert.strictEqual(r.el("data-dta-delay", "fl").textContent, "opóźn. 2,2 ms");
        // Volume adjust: 200 {ok:false} is a failure too; a success moves
        // the confirmed value on.
        postStatus = 200;
        postBody = { ok: false };
        await Audio.setVolumeAdjust("bluetooth", 4);
        assert.strictEqual(Audio._state.dsp.volume_adjust.bluetooth, -3);
        assert.strictEqual(r.el("data-knob-value", "vol_adj_bluetooth").textContent, "-3 dB");
        postBody = null;
        await Audio.setVolumeAdjust("bluetooth", 2);
        assert.strictEqual(Audio._state.dsp.volume_adjust.bluetooth, 2);
        postStatus = 503;
        await Audio.setVolumeAdjust("bluetooth", 5);
        assert.strictEqual(Audio._state.dsp.volume_adjust.bluetooth, 2, "back to the last confirmed");
        assert.strictEqual(r.el("data-knob-value", "vol_adj_bluetooth").textContent, "+2 dB");
        await Audio.setTreble(9);
        assert.strictEqual(Audio._state.treble, 0);
        assert.strictEqual(r.el("data-knob-value", "treble").textContent, "0 dB");
        // A newer value set meanwhile is not overwritten by the rollback.
        holdPosts = true;
        postStatus = 400;
        const p1 = Audio.setBass(4);
        for (let i = 0; i < 4 && !held.length; i++) await flush();
        Audio._state.bass = 6;
        held.shift()();
        await p1;
        holdPosts = false;
        assert.strictEqual(Audio._state.bass, 6, "newer value kept");
        postStatus = 200;
        screen.unmount();
        await flush();
        assert.strictEqual(clock.pending(), 0);
    }
    // ══ output mode JVC (AUX) / TDA, limiter ═══════════════════════════
    {
        // Pure helpers: garbage -> the legacy TDA layout.
        const g = Audio.validOutputMode({ mode: "<b>", fader: "no", channels: 3, volume_cap: 999 });
        assert.strictEqual(g.mode, "tda");
        assert.strictEqual(g.fader, true);
        assert.strictEqual(g.channels, 4);
        assert.strictEqual(g.volume_cap, 100);
        assert.strictEqual(Audio.validOutputMode(null).mode, "tda");
        assert.strictEqual(Audio.validOutputMode({ mode: "jvc_aux" }).channels, 2);
        assert.strictEqual(Audio.validLimiter(null), null);
        assert.deepStrictEqual(JSON.parse(JSON.stringify(Audio.validLimiter({ mode: "x", reason: "pwned", active: 1 }))),
                               { mode: "off", available: false, active: false, reason: "off" });
        assert.strictEqual(Audio.validDsp({ limiter: "auto" }).limiter, "auto");
        assert.strictEqual(Audio.validDsp({ limiter: "<b>" }).limiter, "off");
        assert.strictEqual(Audio.parseChoice("limiter", "auto"), "auto");
        assert.strictEqual(Audio.parseChoice("limiter", "on"), undefined);
    }
    const jvcOut = { mode: "jvc_aux", modes: ["jvc_aux", "tda"], fader: false, dta: false, channels: 2, volume_cap: 55 };
    const tdaOut = { mode: "tda", modes: ["jvc_aux", "tda"], fader: true, dta: true, channels: 4, volume_cap: 25 };
    const limBody = (reason, mode) => ({ mode: mode || "auto", available: reason !== "missing_plugin",
                                         active: reason === "", reason, ceiling_db: -1, drive_db: 4 });
    const modeDsp = (reason) => {
        const b = dspBody();
        b.limiter = reason === "off" ? "off" : "auto";
        b.status.limiter = limBody(reason, b.limiter);
        b.choices.limiter = ["auto", "off"];
        return b;
    };
    const jvcState = () => {
        const st = Object.assign(baseState({ configured: 2, active: 2, rear_matrix: null, rear_reason: "" }),
                                 { mid: 0, volume_step: 5, startup_volume: 55, startup_volume_max: 70,
                                   output_mode: Object.assign({}, jvcOut) });
        st.dsp = Audio.validDsp(modeDsp(""));
        st.dsp.dta_position = "driver";
        st.output_mode = Audio.validOutputMode(st.output_mode);
        return st;
    };
    {
        // JVC (AUX): rail lines, masks on Scena / Zwrotnica, startup hint.
        dspState = modeDsp("");
        Audio._tab = "volume";
        const st = jvcState();
        st.dsp.status.attenuation_db = 0;
        const c = draw(st);
        const h = c.html;
        assert.ok(h.includes("Wyjście: JVC (AUX)"), "output line");
        assert.ok(/data-limiter-line[^>]*display:block[^>]*>Limiter: aktywny, sufit −1 dBFS</.test(h), "limiter line");
        assert.ok(h.includes("auto; szczyty łapie limiter"), "preamp hint with the limiter");
        // The fader: disabled with the JVC note (value kept).
        assert.ok(tagOf(h, "data-knob-input", "fader").includes("disabled"));
        assert.ok(h.includes("Fader ustaw w JVC"));
        // DTA: the position selector disabled, the JVC note instead of the hint.
        assert.ok(/data-dsp-opt="dta_position:driver"\s+aria-pressed="true"\s+disabled/.test(h), "DTA masked");
        assert.ok(h.includes("data-dta-note") && h.includes("wyrównanie czasowe wyłączone"));
        assert.ok(!h.includes("data-dta-hint"));
        // Crossover: rear disabled with its note, front with the JVC hint.
        assert.ok(/data-dsp-opt="hpf_rear_hz:50"[^>]*disabled/.test(h), "rear HPF disabled");
        assert.ok(!/data-dsp-opt="hpf_front_hz:50"[^>]*disabled/.test(h), "front HPF live");
        assert.ok(h.includes("brak osobnego wyjścia tylnego") && h.includes("pełne pasmo do JVC"));
        assert.ok(h.includes("data-volume-jvc-hint"));
        // The mode card: JVC pressed, the confirmation drawn hidden.
        assert.ok(/data-output-mode="jvc_aux"\s+aria-pressed="true"/.test(h));
        assert.ok(/data-output-mode="tda"\s+aria-pressed="false"/.test(h));
        assert.ok(/data-output-mode-confirm role="alertdialog" style="display:none/.test(h));
        assert.ok(/data-dsp-opt="limiter:auto"\s+aria-pressed="true"/.test(h));
        assert.ok(!/data-dsp-opt="limiter:off"[^>]*disabled/.test(h), "limiter selector live");
        for (const m of h.match(/<button[^>]*data-output-mode[^>]*>/g)) {
            assert.ok(/min-height:48px|class="audio-btn"/.test(m), m);
        }
        const r = c.firstElementChild;
        const box = r.querySelector("[data-output-mode-confirm]");
        posts.length = 0;
        postUrls.length = 0;
        // Tapping the active mode: nothing.
        r.dispatch("click", { target: r.el("data-output-mode", "jvc_aux") });
        assert.notStrictEqual(box.style.display, "flex");
        // The other mode asks first; Anuluj closes, no POST.
        r.dispatch("click", { target: r.el("data-output-mode", "tda") });
        assert.strictEqual(box.style.display, "flex");
        r.dispatch("click", { target: r.querySelector("[data-output-mode-no]") });
        assert.strictEqual(box.style.display, "none");
        await flush();
        assert.strictEqual(posts.length, 0);
        // DOM garbage is never sent.
        r.dispatch("click", { target: r.el("data-output-mode", "evil") });
        assert.notStrictEqual(box.style.display, "flex");
        // A failed switch: the error line, the mode unchanged.
        postStatus = 503;
        r.dispatch("click", { target: r.el("data-output-mode", "tda") });
        r.dispatch("click", { target: r.querySelector("[data-output-mode-yes]") });
        assert.strictEqual(box.style.display, "none");
        for (let i = 0; i < 6; i++) await flush();
        assert.deepStrictEqual(posts, [{ mode: "tda" }]);
        assert.deepStrictEqual(postUrls, ["/api/audio/output_mode"]);
        assert.strictEqual(Audio._error, "Nie udało się przełączyć trybu");
        assert.strictEqual(Audio._state.output_mode.mode, "jvc_aux");
        // Przełącz: one POST, then everything is read again and redrawn.
        postStatus = 200;
        postBody = { ok: true, mode: "tda", changed: true, volume: 25, persisted: true };
        state = Object.assign(tabState(), { output_mode: Object.assign({}, tdaOut) });
        dspState = modeDsp("missing_plugin");
        posts.length = 0;
        postUrls.length = 0;
        gets.length = 0;
        const writes = c.writes;
        r.dispatch("click", { target: r.el("data-output-mode", "tda") });
        r.dispatch("click", { target: r.querySelector("[data-output-mode-yes]") });
        for (let i = 0; i < 12; i++) await flush();
        postBody = null;
        assert.deepStrictEqual(posts, [{ mode: "tda" }]);
        assert.deepStrictEqual(postUrls, ["/api/audio/output_mode"]);
        assert.ok(gets.includes("/api/audio/eq") && gets.includes("/api/audio/dsp"), gets.join());
        assert.strictEqual(Audio._state.output_mode.mode, "tda");
        assert.ok(c.writes > writes, "redrawn");
        const h2 = c.html;
        assert.ok(h2.includes("Wyjście: wzmacniacz TDA"));
        assert.ok(h2.includes("Limiter: brak wtyczki (swh-plugins)"));
        assert.ok(!h2.includes("Fader ustaw w JVC") && !tagOf(h2, "data-knob-input", "fader").includes("disabled"));
        assert.ok(h2.includes("data-dta-hint") && !h2.includes("data-dta-note"));
        assert.ok(!/data-dsp-opt="hpf_rear_hz:50"[^>]*disabled/.test(h2));
        assert.ok(!h2.includes("data-volume-jvc-hint"));
        assert.ok(/data-output-mode="tda"\s+aria-pressed="true"/.test(h2));
        assert.strictEqual(Audio._tab, "volume", "the tab survives the switch");
        // The limiter selector: one POST to /api/audio/dsp.
        posts.length = 0;
        postUrls.length = 0;
        const r2 = c.firstElementChild;
        r2.dispatch("click", { target: r2.el("data-dsp-opt", "limiter:off") });
        for (let i = 0; i < 6; i++) await flush();
        assert.deepStrictEqual(posts, [{ limiter: "off" }]);
        assert.deepStrictEqual(postUrls, ["/api/audio/dsp"]);
        assert.strictEqual(Audio._state.dsp.limiter, "off");
        screen.unmount();
        await flush();
    }
    {
        // Limiter texts per reason; the effect stages out = the selector
        // disabled; an older backend (no limiter status) = no line.
        Audio._tab = "volume";
        for (const [reason, text] of [["off", "Limiter: wyłączony"], ["failed", "Limiter: nie wstał — gra bez niego"],
                                      ["no_dsp", "Limiter: brak (efekty wyłączone)"]]) {
            const st = jvcState();
            st.dsp = Audio.validDsp(modeDsp(reason));
            const h = draw(st).html;
            assert.ok(h.includes(text), reason);
            assert.ok(!h.includes("szczyty łapie limiter"), reason);
            screen.unmount();
        }
        const dead = jvcState();
        const db = modeDsp("");
        db.status.active = false;
        db.status.reason = "dsp_failed";
        dead.dsp = Audio.validDsp(db);
        const hd = draw(dead).html;
        assert.ok(/data-dsp-opt="limiter:auto"[^>]*disabled/.test(hd), "selector disabled without DSP");
        assert.ok(hd.includes("Limiter: brak (efekty wyłączone)"));
        screen.unmount();
        const old = jvcState();
        delete old.output_mode;
        old.dsp = Audio.validDsp(dspBody());
        const ho = draw(old).html;
        assert.ok(ho.includes("Wyjście: wzmacniacz TDA"), "no block = legacy TDA");
        assert.ok(/data-limiter-line[^>]*display:none/.test(ho), "no limiter status = no line");
        screen.unmount();
        // A legacy stereo config (bench: channels 2, no output_mode): the
        // TDA button stays pressed, but nothing says "4 kanały".
        const bench = jvcState();
        bench.output_mode = Audio.validOutputMode(Object.assign({}, tdaOut, { channels: 2 }));
        const hb = draw(bench).html;
        assert.ok(hb.includes("Wyjście: stereo (2 kanały)"), "stereo rail line");
        assert.ok(hb.includes("Stereo (2 kanały, audio.channels: 2)"), "stereo description");
        assert.ok(!hb.includes("4 kanały (przód + tył)"));
        assert.ok(/data-output-mode="tda"\s+aria-pressed="true"/.test(hb));
        screen.unmount();
        await flush();
    }
    {
        // Another client switched the mode: the payload reloads once.
        dspState = modeDsp("");
        state = Object.assign(jvcState(), { output_mode: Object.assign({}, jvcOut) });
        const st = Object.assign(tabState(), { output_mode: Audio.validOutputMode(tdaOut) });
        const c = draw(st);
        gets.length = 0;
        screen.update({ audio_channels: { active: 4, output_mode: "tda" } });
        await flush();
        assert.strictEqual(gets.length, 0, "same mode: no reload");
        screen.update({ audio_channels: { active: 2, output_mode: "jvc_aux" } });
        screen.update({ audio_channels: { active: 2, output_mode: "jvc_aux" } });
        for (let i = 0; i < 12; i++) await flush();
        assert.strictEqual(gets.filter(u => u === "/api/audio/eq").length, 1, gets.join());
        assert.strictEqual(Audio._state.output_mode.mode, "jvc_aux");
        assert.ok(c.html.includes("Wyjście: JVC (AUX)"));
        // A local switch back to TDA, then another remote switch to JVC:
        // reloaded again (the local switch's load moved the guard along).
        postStatus = 200;
        postBody = { ok: true, mode: "tda", changed: true, volume: 25, persisted: true };
        state = Object.assign(tabState(), { output_mode: Object.assign({}, tdaOut) });
        const r = c.firstElementChild;
        r.dispatch("click", { target: r.el("data-output-mode", "tda") });
        r.dispatch("click", { target: r.querySelector("[data-output-mode-yes]") });
        for (let i = 0; i < 12; i++) await flush();
        postBody = null;
        assert.strictEqual(Audio._state.output_mode.mode, "tda");
        state = Object.assign(jvcState(), { output_mode: Object.assign({}, jvcOut) });
        gets.length = 0;
        screen.update({ audio_channels: { active: 2, output_mode: "jvc_aux" } });
        for (let i = 0; i < 12; i++) await flush();
        assert.strictEqual(gets.filter(u => u === "/api/audio/eq").length, 1, gets.join());
        assert.strictEqual(Audio._state.output_mode.mode, "jvc_aux", "remote switch after a local one");
        // A reload that fails keeps the old state and is not retried per tick.
        const okState = state;
        state = null;
        gets.length = 0;
        screen.update({ audio_channels: { active: 4, output_mode: "tda" } });
        for (let i = 0; i < 12; i++) await flush();
        screen.update({ audio_channels: { active: 4, output_mode: "tda" } });
        for (let i = 0; i < 12; i++) await flush();
        assert.ok(gets.filter(u => u === "/api/audio/eq").length <= 1, gets.join());
        state = okState;
        screen.unmount();
        await flush();
        assert.strictEqual(clock.pending(), 0);
    }
    Audio._tab = "eq";
    Audio._error = "";
    Audio._persistWarn = "";
    dspState = null;

    console.log("ok");
})().catch(e => { console.error(e); process.exit(1); });
