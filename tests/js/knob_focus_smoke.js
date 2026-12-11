// Knob focus component (components/knob_focus.js), for
// tests/test_frontend_gestures.py. Loads the real file in a node vm with a
// fake DOM and a fake clock (knob_fake_dom.js); plain node + assert.
// Checks: the pure helpers (whitelist, clamp, cumulative step counter with
// seq, formatting, timeout bar), focus by tap without a value change, steps
// from the payload applied in place and clamped, ONE debounced commit per
// burst, release on idle / second tap / tap outside / call / backend null /
// no confirmation / unbind, the app bar chip text and a focus that survives
// a redraw, the full busy call list (dialing / alerting / held, any case) on
// payload and on focus(), the idle timeout taken from the payload's ttl_ms,
// aria-pressed on the toggles and a dragged slider giving up DOM focus.
// Exits non-zero on failure, prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { makeClock, makeRoot, makeDocument, focusState } = require("./knob_fake_dom.js");

const FILE = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js", "components", "knob_focus.js");

function load() {
    const clock = makeClock();
    const sent = [];
    const subs = {};
    const document = makeDocument();
    const ctx = {
        console, Math, Number, String, Object, JSON, Array, Promise,
        Date: clock.Date,
        setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout,
        setInterval: clock.setInterval, clearInterval: clock.clearInterval,
        document,
        App: { t: (k, d) => d },
        DataStore: {
            callState: "",
            get(k) { return k === "bt_call_state" ? this.callState : undefined; },
            sendKnobFocus(t) { sent.push(t); return true; },
            subscribe(k, fn) { (subs[k] = subs[k] || []).push(fn); },
        },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(FILE, "utf8"), ctx, { filename: "knob_focus.js" });
    vm.runInContext("this.__K = KnobFocus;", ctx);
    return { K: ctx.__K, clock, sent, subs, document, ctx };
}

function defs(commits, opts) {
    const state = { bass: 0, treble: 5, fader: 0 };
    const mk = (key, lo, hi, disabled) => ({
        label: key === "bass" ? "Bas" : key, min: lo, max: hi, disabled,
        get: () => state[key],
        preview: v => { state[key] = v; },
        commit: v => commits.push({ [key]: v }),
    });
    return {
        state,
        defs: Object.assign({
            bass: mk("bass", -12, 12),
            treble: mk("treble", -12, 12),
            fader: mk("fader", -10, 10, true),
            "evil<x>": mk("bass", 0, 1),
        }, opts || {}),
    };
}

// ── pure helpers ────────────────────────────────────────────────────────
{
    const { K } = load();
    for (const t of ["bass", "treble", "fader", "balance", "eq0", "eq9"]) assert.ok(K.isTarget(t), t);
    for (const t of ["", "eq10", "volume", "Bass", null, 3, "bass\"", "volume_startup"]) assert.ok(!K.isTarget(t), String(t));
    assert.strictEqual(K.clamp(15, -12, 12), 12);
    assert.strictEqual(K.clamp(-15, -12, 12), -12);
    assert.strictEqual(K.clamp("3.4", -12, 12), 3);
    assert.strictEqual(K.clamp("abc", -12, 12), 0);
    // A new lease (seq) counts from 0; the same lease continues.
    let r = K.stepDelta(null, { target: "bass", seq: 4, steps: 3 }, "bass");
    assert.deepStrictEqual([r.delta, r.known.seq, r.known.applied], [3, 4, 3]);
    r = K.stepDelta(r.known, { target: "bass", seq: 4, steps: 5 }, "bass");
    assert.strictEqual(r.delta, 2);
    r = K.stepDelta(r.known, { target: "bass", seq: 4, steps: 5 }, "bass");
    assert.strictEqual(r.delta, 0);                     // the same frame again
    r = K.stepDelta(r.known, { target: "bass", seq: 5, steps: -1 }, "bass");
    assert.strictEqual(r.delta, -1);
    assert.strictEqual(K.stepDelta(null, { target: "treble", seq: 1, steps: 9 }, "bass").delta, 0);
    assert.strictEqual(K.stepDelta(null, { target: "bass", seq: "x", steps: 9 }, "bass").delta, 0);
    assert.strictEqual(K.stepDelta(null, null, "bass").delta, 0);
    assert.strictEqual(K.formatValue(3), "+3");
    assert.strictEqual(K.formatValue(0), "0");
    assert.strictEqual(K.formatValue(-2), "-2");
    assert.strictEqual(K.barFraction(0, 0, 5000), 1);
    assert.strictEqual(K.barFraction(0, 2500, 5000), 0.5);
    assert.strictEqual(K.barFraction(0, 9000, 5000), 0);
}

// ── tap, steps, debounced commit ────────────────────────────────────────
{
    const { K, clock, sent, subs, document } = load();
    const commits = [];
    const d = defs(commits);
    const root = makeRoot();
    K.bind(root, d.defs);
    assert.strictEqual(subs["*"].length, 1, "subscribes to the payload once");
    assert.strictEqual(root.listenerCount("click"), 1);

    // Tap on the label: focus, no value change, no commit.
    root.dispatch("click", { target: root.el("data-knob-toggle", "bass") });
    assert.deepStrictEqual(sent, ["bass"]);
    assert.strictEqual(K.current().target, "bass");
    assert.strictEqual(d.state.bass, 0);
    assert.ok(root.el("data-knob-row", "bass").classList.contains("knob-focused"));
    assert.strictEqual(root.el("data-knob-badge", "bass").style.display, "flex");
    assert.strictEqual(K.indicator(), "pokrętło: Bas");
    assert.strictEqual(document.root.el("data-bind", "knob_chip").style.display, "inline-flex");
    assert.strictEqual(document.root.el("data-bind", "knob_chip_text").textContent, "pokrętło: Bas");

    // The backend has not seen the lease yet: a null frame is ignored.
    K.onPayload({ knob_focus: { target: null, seq: 0, steps: 0 } });
    assert.strictEqual(K.current().target, "bass");

    // Steps arrive as a cumulative counter, across frames.
    K.onPayload({ knob_focus: { target: "bass", seq: 1, steps: 2 } });
    clock.advance(66);
    K.onPayload({ knob_focus: { target: "bass", seq: 1, steps: 3 } });
    K.onPayload({ knob_focus: { target: "bass", seq: 1, steps: 3 } });   // same frame
    assert.strictEqual(K.current().value, 3);
    assert.strictEqual(root.el("data-knob-input", "bass").value, "3");
    assert.strictEqual(root.el("data-knob-value", "bass").textContent, "+3");
    assert.strictEqual(root.el("data-knob-big", "bass").textContent, "+3");
    assert.strictEqual(d.state.bass, 3, "preview updates the screen state");
    assert.deepStrictEqual(commits, [], "commit is debounced");
    clock.advance(399);
    assert.deepStrictEqual(commits, []);
    clock.advance(2);
    assert.deepStrictEqual(commits, [{ bass: 3 }], "one commit per burst");

    // Clamped at the slider's range.
    K.onPayload({ knob_focus: { target: "bass", seq: 1, steps: 40 } });
    assert.strictEqual(K.current().value, 12);
    clock.advance(500);
    assert.deepStrictEqual(commits[commits.length - 1], { bass: 12 });

    // Second tap releases (no further commit: nothing pending).
    const n = commits.length;
    const pill = root.el("data-knob-value", "bass");
    pill.attrs["data-knob-toggle"] = "bass";            // the pill is a toggle too
    root.dispatch("click", { target: pill });
    assert.strictEqual(K.current(), null);
    assert.strictEqual(sent[sent.length - 1], null);
    assert.ok(!root.el("data-knob-row", "bass").classList.contains("knob-focused"));
    assert.strictEqual(commits.length, n);
    assert.strictEqual(document.root.el("data-bind", "knob_chip").style.display, "none");
}

// ── release triggers ────────────────────────────────────────────────────
{
    const { K, clock, sent, document } = load();
    const commits = [];
    const d = defs(commits);
    const root = makeRoot();
    K.bind(root, d.defs);

    // Idle 5 s.
    K.focus("treble");
    K.onPayload({ knob_focus: { target: "treble", seq: 1, steps: 0 } });
    clock.advance(4900);
    assert.ok(K.current());
    clock.advance(200);
    assert.strictEqual(K.current(), null, "idle timeout");
    assert.strictEqual(sent[sent.length - 1], null);

    // A step resets the idle timer.
    K.focus("treble");
    K.onPayload({ knob_focus: { target: "treble", seq: 2, steps: 0 } });
    clock.advance(4000);
    K.onPayload({ knob_focus: { target: "treble", seq: 2, steps: 1 } });
    clock.advance(4000);
    assert.ok(K.current(), "a step refreshes the timeout");
    const bar = root.el("data-knob-bar", "treble");
    assert.ok(/^scaleX\(0\.[0-9]+\)$/.test(bar.style.transform), bar.style.transform);

    // Tap outside releases and commits the pending value at once.
    document.dispatch("pointerdown", { target: root.el("data-knob-nudge", "treble") });
    assert.ok(K.current(), "a tap inside the row keeps the focus");
    document.dispatch("pointerdown", { target: root.el("data-audio-preset", "rock") });
    assert.strictEqual(K.current(), null, "tap outside");
    assert.deepStrictEqual(commits[commits.length - 1], { treble: 6 });

    // Backend says null after confirming (its TTL, a call, the crash window).
    K.focus("bass");
    K.onPayload({ knob_focus: { target: "bass", seq: 3, steps: 0 } });
    K.onPayload({ knob_focus: { target: null, seq: 3, steps: 0 } });
    assert.strictEqual(K.current(), null);

    // Phone call.
    K.focus("bass");
    K.onPayload({ bt_call_state: "incoming", knob_focus: { target: "bass", seq: 4, steps: 0 } });
    assert.strictEqual(K.current(), null);

    // Never confirmed (remote browser / socket down).
    K.focus("bass");
    clock.advance(1600);
    assert.strictEqual(K.current(), null, "unconfirmed lease dropped");

    // Disabled (fader on stereo) and unknown targets cannot be focused.
    assert.strictEqual(K.focus("fader"), false);
    assert.strictEqual(K.focus("evil<x>"), false);
    assert.strictEqual(K.focus("balance"), false);   // no row on this screen

    // Nudge focuses and moves one step; unbind commits and releases.
    const before = commits.length;
    const nb = root.el("data-knob-nudge", "bass");
    nb.attrs["data-dir"] = "1";
    root.dispatch("click", { target: nb });
    assert.strictEqual(K.current().value, d.state.bass);
    K.unbind();
    assert.strictEqual(K.current(), null);
    assert.strictEqual(commits.length, before + 1);
    assert.strictEqual(sent[sent.length - 1], null);
    assert.strictEqual(clock.pending(), 0, "no timers left behind");
}

// ── drag and redraw ─────────────────────────────────────────────────────
{
    const { K, clock } = load();
    const commits = [];
    const d = defs(commits);
    let root = makeRoot();
    K.bind(root, d.defs);
    const inp = root.el("data-knob-input", "bass");
    inp.value = "-4";
    root.dispatch("input", { target: inp });
    assert.strictEqual(K.current().target, "bass", "a drag focuses");
    assert.strictEqual(K.current().value, -4);
    clock.advance(450);
    assert.deepStrictEqual(commits, [{ bass: -4 }]);

    // Redraw (preset): the focus moves to the new DOM with the new value.
    d.state.bass = 7;
    root = makeRoot();
    K.bind(root, d.defs);
    assert.strictEqual(K.current().target, "bass");
    assert.strictEqual(K.current().value, 7);
    assert.ok(root.el("data-knob-row", "bass").classList.contains("knob-focused"));
    assert.strictEqual(root.el("data-knob-input", "bass").value, "7");
    // A redraw without that slider drops the focus.
    K.bind(makeRoot(), { treble: d.defs.treble });
    assert.strictEqual(K.current(), null);
}

// ── busy calls, backend TTL, aria, DOM focus ────────────────────────────
{
    const { K, clock, ctx } = load();
    const commits = [];
    const d = defs(commits);
    const root = makeRoot();
    K.bind(root, d.defs);

    // Same list as BUSY_CALL_STATES in src/input/input_bridge.py.
    for (const st of ["incoming", "ringing", "dialing", "alerting", "active", "held", "HELD", "Dialing"]) {
        assert.ok(K.isBusyCall(st), st);
    }
    for (const st of ["", "idle", "ended", null, undefined, 3]) assert.ok(!K.isBusyCall(st), String(st));
    for (const st of ["dialing", "held", "Alerting"]) {
        assert.ok(K.focus("bass"));
        K.onPayload({ bt_call_state: st, knob_focus: { target: "bass", seq: 1, steps: 0 } });
        assert.strictEqual(K.current(), null, `released on ${st}`);
    }
    // focus() itself refuses during a call (no glow, no commits).
    ctx.DataStore.callState = "dialing";
    assert.strictEqual(K.focus("bass"), false);
    assert.strictEqual(K.nudge("bass", 1), false);
    assert.ok(!root.el("data-knob-row", "bass").classList.contains("knob-focused"));
    ctx.DataStore.callState = "idle";

    // aria-pressed follows the focus.
    assert.ok(K.focus("treble"));
    assert.strictEqual(root.el("data-knob-toggle", "treble").getAttribute("aria-pressed"), "true");
    assert.strictEqual(root.el("data-knob-toggle", "bass").getAttribute("aria-pressed"), "false");
    K.release("test");
    assert.strictEqual(root.el("data-knob-toggle", "treble").getAttribute("aria-pressed"), "false");

    // ttl_ms from the payload: bounded, used for the idle timeout.
    assert.strictEqual(K.ttlFrom({ ttl_ms: 12000 }), 12000);
    assert.strictEqual(K.ttlFrom({ ttl_ms: 10 }), 1000);
    assert.strictEqual(K.ttlFrom({ ttl_ms: 1e9 }), 30000);
    assert.strictEqual(K.ttlFrom({ ttl_ms: "9000" }), null);
    assert.strictEqual(K.ttlFrom({}), null);
    assert.strictEqual(K.ttlFrom(null), null);
    assert.strictEqual(K.idleMs(), K.IDLE_MS);
    K.onPayload({ knob_focus: { target: null, seq: 0, steps: 0, ttl_ms: 10000 } });
    assert.strictEqual(K.idleMs(), 10000, "taken without a focus too");
    K.focus("bass");
    K.onPayload({ knob_focus: { target: "bass", seq: 2, steps: 0, ttl_ms: 10000 } });
    clock.advance(6000);
    assert.ok(K.current(), "a 10 s backend TTL keeps the focus past 5 s");
    const bar = root.el("data-knob-bar", "bass");
    assert.ok(/^scaleX\(0\.[34][0-9]*\)$/.test(bar.style.transform), bar.style.transform);
    clock.advance(4100);
    assert.strictEqual(K.current(), null, "released at the backend TTL");
    K.onPayload({ knob_focus: { target: null, seq: 0, steps: 0, ttl_ms: 2000 } });
    K.focus("bass");
    K.onPayload({ knob_focus: { target: "bass", seq: 3, steps: 0, ttl_ms: 2000 } });
    clock.advance(2100);
    assert.strictEqual(K.current(), null, "a short backend TTL releases early");

    // A dragged slider does not keep DOM focus (app.js would stop
    // forwarding kiosk keys): blurred on change / pointerup and release.
    const inp = root.el("data-knob-input", "bass");
    inp.focus();
    inp.value = "2";
    root.dispatch("input", { target: inp });
    assert.strictEqual(K.current().target, "bass");
    root.dispatch("change", { target: inp });
    assert.strictEqual(focusState.active, null, "blurred after the drag");
    inp.focus();
    root.dispatch("pointerup", { target: inp });
    assert.strictEqual(focusState.active, null, "blurred on pointerup");
    inp.focus();
    K.release("test");
    assert.strictEqual(focusState.active, null, "blurred on release");
    // Other focused elements are left alone.
    const other = root.el("data-osk", "x");
    other.focus();
    K.focus("bass");
    K.release("test");
    assert.strictEqual(focusState.active, other);
    other.blur();
    K.unbind();
}

console.log("ok");
