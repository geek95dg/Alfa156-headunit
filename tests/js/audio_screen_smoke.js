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
const gets = [];
let postStatus = 200;
// When set, the body of a successful POST (else the default error body).
let postBody = null;
// When set, each POST waits for a manual release (held.shift()()).
let holdPosts = false;
const held = [];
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
            if (holdPosts) await new Promise(r => held.push(r));
            const body = (postStatus < 400 && postBody) ? postBody
                : { ok: false, error: "invalid", fields: ["fader"] };
            return { ok: postStatus < 400, status: postStatus,
                     json: async () => JSON.parse(JSON.stringify(body)) };
        }
        gets.push(url);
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
    for (const t of ["bass", "treble", "fader", "balance", "eq0", "eq5", "eq9"]) {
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
    assert.ok(html.includes('data-audio-preset="flat"') && /audio-btn is-active"\s+data-audio-preset="flat"/.test(html));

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
    assert.ok(html.includes('data-audio-num="startup_volume"'));
    assert.ok(html.includes('data-audio-step="startup_volume_max"'));
    assert.ok(html.includes('data-audio-num="startup_volume_max"'), "the cap has a slider too");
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
    assert.ok(/data-audio-error style="display:block/.test(html), html);
    postStatus = 200;
    await Audio._post({ fader: 3 });
    assert.strictEqual(Audio._error, "");
    html = draw(baseState({ configured: 4, active: 4 })).html;
    assert.ok(/data-audio-error style="display:none/.test(html), html);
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
    assert.strictEqual(root.el("data-knob-value", "bass").textContent, "+3");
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

    // Startup stepper: shown at once, committed once after the debounce.
    posts.length = 0;
    const step = root.el("data-audio-step", "startup_volume");
    step.attrs["data-dir"] = "1";
    root.dispatch("click", { target: step });
    root.dispatch("click", { target: step });
    assert.strictEqual(root.el("data-audio-num-value", "startup_volume").textContent, "27");
    clock.advance(450);
    await flush();
    assert.deepStrictEqual(posts, [{ startup_volume: 27 }]);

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
    assert.deepStrictEqual(gets, ["/api/audio/eq"]);
    assert.strictEqual(Audio._state.bass, 5);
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
    assert.deepStrictEqual(gets, ["/api/audio/eq"]);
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
    assert.ok(html.includes(">60%</button>") && html.includes(">10 ms</button>"), html);
    assert.ok(/data-knob-input="rear_width"[^>]*step="1"/.test(html), "width slider takes any integer");
    assert.ok(html.includes('aria-label="Szerokość +"') && html.includes('aria-label="Opóźnienie −"'), html);
    assert.ok(html.includes("wokal zostaje z przodu"), html);
    // Layout: the error line above the rear section, the rear above presets.
    assert.ok(html.indexOf("data-audio-error") < html.indexOf("data-audio-rear"), "error above rear");
    assert.ok(html.indexOf("data-audio-rear") < html.indexOf("data-audio-presets"), "rear above presets");
    // Off-grid width (set elsewhere): drawn as it is, not snapped.
    {
        const st = rearState("ambience");
        st.rear_width = 63;
        const h = draw(st).html;
        assert.ok(h.includes(">63%</button>") && /data-knob-input="rear_width"[^>]*value="63"/.test(h), h);
    }
    // Missing values: the knob defaults, not 0.
    {
        const st = rearState("ambience");
        delete st.rear_width;
        st.rear_delay_ms = "x";
        const h = draw(st).html;
        assert.ok(h.includes(">60%</button>") && h.includes(">10 ms</button>"), h);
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
    assert.ok(Audio._error.includes("nie zapisała się"), Audio._error);
    const errEl = rv.querySelector("[data-audio-error]");
    assert.ok(errEl, "error line present");
    assert.ok(String(errEl.textContent).includes("nie zapisała się"), errEl.textContent);
    assert.strictEqual(errEl.style.display, "block");
    // A later save that persists clears it.
    postBody = { ok: true, persisted: true };
    await Audio.setVolumeStep(2);
    assert.strictEqual(Audio._error, "");
    assert.strictEqual(errEl.style.display, "none");
    postBody = null;
    screen.unmount();
    await flush();

    console.log("ok");
})().catch(e => { console.error(e); process.exit(1); });
