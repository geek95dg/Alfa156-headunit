// Minimal fake DOM + fake clock for the knob-focus harnesses
// (knob_focus_smoke.js, audio_screen_smoke.js). Not a harness itself.
//
// FakeRoot.querySelector('[attr="value"]') returns ONE stable element per
// selector (created on first use), so writes by the code under test can be
// read back. Elements know their attributes; a row
// ([data-knob-row="bass"]) "contains" every element whose attributes name
// the same target. Timers run only when the test advances the clock.
// el.focus() / el.blur() move document.activeElement (makeDocument).
"use strict";

function makeClock(start) {
    let now = start || 1000000;
    let nextId = 1;
    const timers = new Map();   // id -> {at, fn, every}
    const clock = {
        Date: { now: () => now },
        setTimeout(fn, ms) { const id = nextId++; timers.set(id, { at: now + (ms || 0), fn }); return id; },
        clearTimeout(id) { timers.delete(id); },
        setInterval(fn, ms) { const id = nextId++; timers.set(id, { at: now + ms, fn, every: ms }); return id; },
        clearInterval(id) { timers.delete(id); },
        now: () => now,
        pending: () => timers.size,
        advance(ms) {
            const end = now + ms;
            for (;;) {
                let id = null, t = null;
                for (const [k, v] of timers) if (v.at <= end && (t === null || v.at < t.at)) { id = k; t = v; }
                if (id === null) break;
                now = t.at;
                if (t.every) t.at = now + t.every; else timers.delete(id);
                t.fn();
            }
            now = end;
        },
    };
    return clock;
}

// The element holding DOM focus (document.activeElement of makeDocument).
const focusState = { active: null };

function makeEl(attrs) {
    const classes = new Set();
    const listeners = {};
    const el = {
        attrs: Object.assign({}, attrs || {}),
        textContent: "",
        innerHTML: "",
        value: "",
        style: {},
        parentElement: null,
        getAttribute(n) { return Object.prototype.hasOwnProperty.call(el.attrs, n) ? el.attrs[n] : null; },
        setAttribute(n, v) { el.attrs[n] = String(v); },
        // DOM focus: focus() / blur() track document-wide activeElement
        // through the shared `focusState` below.
        focus() { focusState.active = el; },
        blur() { if (focusState.active === el) focusState.active = null; el.blurs = (el.blurs || 0) + 1; },
        classList: {
            toggle(c, on) { if (on === undefined) on = !classes.has(c); if (on) classes.add(c); else classes.delete(c); return on; },
            add(c) { classes.add(c); },
            remove(c) { classes.delete(c); },
            contains(c) { return classes.has(c); },
        },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        dispatch(type, ev) { for (const fn of listeners[type] || []) fn(ev); },
        listenerCount(type) { return (listeners[type] || []).length; },
        contains(other) {
            if (other === el) return true;
            const row = el.attrs["data-knob-row"];
            if (!row || !other || !other.attrs) return false;
            return Object.entries(other.attrs).some(([k, v]) => k.startsWith("data-knob") && v === row);
        },
    };
    return el;
}

function makeRoot() {
    const cache = new Map();
    const root = makeEl({});
    root.querySelector = (sel) => {
        if (!cache.has(sel)) {
            const m = /^\[([a-z0-9_-]+)(?:="([^"]*)")?\]$/.exec(sel);
            if (!m) return null;
            const el = makeEl({ [m[1]]: m[2] === undefined ? "" : m[2] });
            el.querySelector = root.querySelector;   // chip text lookups
            el.parentElement = root;
            cache.set(sel, el);
        }
        return cache.get(sel);
    };
    root.el = (attr, value) => root.querySelector(`[${attr}="${value}"]`);
    return root;
}

function makeDocument() {
    const listeners = {};
    const root = makeRoot();
    return {
        root,
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        dispatch(type, ev) { for (const fn of listeners[type] || []) fn(ev); },
        querySelector: (sel) => root.querySelector(sel),
        get activeElement() { return focusState.active; },
    };
}

module.exports = { makeClock, makeEl, makeRoot, makeDocument, focusState };
