/**
 * Knob focus — the panel knob drives one Audio slider instead of the volume.
 *
 * The backend owns the lease (src/input/knob_focus.py): while it is held,
 * the knob's VOL+/VOL- become knob steps and reach us in the payload as
 * data.knob_focus = {target, seq, steps} — a CUMULATIVE counter (seq names
 * the lease, steps is its running sum), so two detents in one 66 ms frame
 * both count. This component:
 *
 *  - asks for the lease (DataStore.sendKnobFocus) when the driver taps a
 *    slider's label / value pill (elements with data-knob-toggle), drags it
 *    (data-knob-input) or uses its +/- buttons (data-knob-nudge). A tap on
 *    the label or pill never changes the value;
 *  - applies payload steps to the focused slider IN PLACE (input value,
 *    data-knob-value / data-knob-big text) — no screen re-render; a def
 *    may set `step` (units per detent, e.g. 5 % for the rear width) and
 *    `format(v)` (its own unit text, e.g. "10 ms"; default "+3" style);
 *  - commits through def.commit(value), debounced (COMMIT_MS after the last
 *    change; the backend applies tones/EQ live, without a dropout), and
 *    always on release;
 *  - lets the focus go after the idle timeout without a change (the
 *    backend TTL from the payload, knob_focus.ttl_ms; IDLE_MS until the
 *    first frame), on a second tap of
 *    the same slider, a tap outside its row, a screen change (unbind), a
 *    phone call (any busy bt_call_state — the same list as the backend's
 *    BUSY_CALL_STATES; a busy call also refuses a new focus), or when the
 *    payload says the backend lease is gone (its
 *    own TTL, a call, the crash window). A lease the backend never confirms
 *    (remote browser, socket down) is dropped after CONFIRM_MS.
 *
 * Visuals (css/themes.css .knob-*): the focused row gets .knob-focused
 * (outline + glow), its badge "Pokrętło" with the big value shows, a bar
 * shrinks over the idle timeout, and the app bar chip (data-bind=
 * "knob_chip", components/appbar.js) reads "pokrętło: <nazwa>". All text
 * goes in via textContent; target names are whitelisted.
 *
 * A slider used by drag does not keep DOM focus (blurred on "change",
 * "pointerup" and on release): a focused <input> would make app.js stop forwarding kiosk
 * keys and let arrow keys move it past the knob path.
 *
 * Load order: after websocket.js and app.js, before screens/audio.js.
 */

const KnobFocus = (() => {
    const IDLE_MS = 5000;       // fallback idle timeout until the payload brings ttl_ms
    const TTL_MIN_MS = 1000;    // bounds of swc.knob_focus_ttl_s (1..30 s)
    const TTL_MAX_MS = 30000;
    const COMMIT_MS = 400;      // debounce of the audio API POST
    const CONFIRM_MS = 1500;    // backend must show our lease by then
    const RENEW_MS = 1500;      // touch use re-sends the lease (backend TTL)
    const TICK_MS = 100;        // idle bar / timeout check
    const TARGET_RE = /^(bass|treble|fader|balance|eq[0-9]|rear_width|rear_delay|mid|dta_dist_fl|dta_dist_fr|dta_dist_rl|dta_dist_rr|dta_gain_fl|dta_gain_fr|dta_gain_rl|dta_gain_rr|vol_adj_android_auto|vol_adj_bluetooth|vol_adj_fm_radio|startup_volume|startup_volume_max|preamp_reserve)$/;
    // Same as BUSY_CALL_STATES in src/input/input_bridge.py.
    const BUSY_CALL = ["incoming", "ringing", "dialing", "alerting", "active", "held"];

    // ── pure helpers (tests/js/knob_focus_smoke.js) ──────────────────

    function isTarget(t) {
        return typeof t === "string" && TARGET_RE.test(t);
    }

    function clamp(v, min, max) {
        const n = Math.round(Number(v));
        if (!Number.isFinite(n)) return Math.round((min + max) / 2);
        return Math.min(max, Math.max(min, n));
    }

    /** Steps of the payload not yet applied to `target`.
     *  known: {seq, applied} of this target from earlier frames (or null);
     *  a new seq is a new lease whose counter starts at 0.
     *  Returns {delta, known}. */
    function stepDelta(known, payload, target) {
        if (!payload || typeof payload !== "object" || payload.target !== target) {
            return { delta: 0, known: known || null };
        }
        const seq = Number(payload.seq), steps = Number(payload.steps);
        if (!Number.isInteger(seq) || !Number.isInteger(steps)) return { delta: 0, known: known || null };
        const base = (known && known.seq === seq) ? known.applied : 0;
        return { delta: steps - base, known: { seq, applied: steps } };
    }

    /** Is a bt_call_state value a call in progress (case-insensitive)? */
    function isBusyCall(state) {
        return BUSY_CALL.indexOf(String(state == null ? "" : state).toLowerCase()) !== -1;
    }

    /** The payload's ttl_ms bounded to 1..30 s; null if absent / invalid. */
    function ttlFrom(kf) {
        if (!kf || typeof kf !== "object") return null;
        const n = Number(kf.ttl_ms);
        if (typeof kf.ttl_ms !== "number" || !Number.isFinite(n)) return null;
        return Math.min(TTL_MAX_MS, Math.max(TTL_MIN_MS, Math.round(n)));
    }

    function formatValue(v) {
        const n = Math.round(Number(v)) || 0;
        return (n > 0 ? "+" : "") + n;
    }

    /** Value units per knob detent / +/- tap: def.step (integer 1..20),
     *  1 when absent or invalid (e.g. the rear width moves 5 % a detent). */
    function stepOf(def) {
        const n = def && typeof def.step === "number" ? def.step : NaN;
        return Number.isInteger(n) && n >= 1 && n <= 20 ? n : 1;
    }

    /** Text of a value: def.format(v) when the slider has its own unit
     *  ("60%", "10 ms"), else the signed formatValue. Always a string. */
    function displayValue(def, v) {
        if (def && typeof def.format === "function") {
            try { return String(def.format(v)); } catch (e) { /* fall through */ }
        }
        return formatValue(v);
    }

    /** Fraction (1..0) of the idle timeout left. */
    function barFraction(last, now, idle) {
        if (!(idle > 0)) return 0;
        return Math.max(0, Math.min(1, 1 - (now - last) / idle));
    }

    // ── state ────────────────────────────────────────────────────────

    let _defs = {};          // target -> {label, min, max, get(), preview(v), commit(v), disabled, step, format(v)}
    let _root = null;        // the screen element the rows live in
    let _focus = null;       // {target, value, since, last, renewed, confirmed, dirty}
    let _known = {};         // target -> {seq, applied}
    let _commitTimer = null;
    let _tickTimer = null;
    let _subscribed = false;
    let _docBound = false;
    let _idleMs = IDLE_MS;   // the backend TTL once a payload brought it

    function _now() { return Date.now(); }

    function _send(target) {
        try {
            if (typeof DataStore !== "undefined" && DataStore && DataStore.sendKnobFocus) {
                return DataStore.sendKnobFocus(target);
            }
        } catch (e) { /* best effort */ }
        return false;
    }

    function _q(attr, target) {
        if (!_root || typeof _root.querySelector !== "function" || !isTarget(target)) return null;
        return _root.querySelector(`[${attr}="${target}"]`);
    }

    function _setText(el, text) {
        if (el && el.textContent !== text) el.textContent = text;
    }

    // ── visuals ──────────────────────────────────────────────────────

    function _showValue(target, value) {
        const input = _q("data-knob-input", target);
        if (input && String(input.value) !== String(value)) input.value = String(value);
        const text = displayValue(_defs[target], value);
        _setText(_q("data-knob-value", target), text);
        _setText(_q("data-knob-big", target), text);
    }

    function _paint() {
        for (const t of Object.keys(_defs)) {
            const on = !!_focus && _focus.target === t;
            const row = _q("data-knob-row", t);
            if (row && row.classList) row.classList.toggle("knob-focused", on);
            const badge = _q("data-knob-badge", t);
            if (badge && badge.style) badge.style.display = on ? "flex" : "none";
            const bar = _q("data-knob-bar", t);
            if (bar && bar.style) {
                bar.style.display = on ? "block" : "none";
                if (on) bar.style.transform = `scaleX(${barFraction(_focus.last, _now(), _idleMs)})`;
            }
            // Both toggle buttons of the row (name + value pill).
            const sel = `[data-knob-toggle="${t}"]`;
            let toggles = [];
            if (_root && typeof _root.querySelectorAll === "function") toggles = _root.querySelectorAll(sel);
            else if (_root && typeof _root.querySelector === "function") toggles = [_root.querySelector(sel)];
            for (const b of Array.from(toggles || [])) {
                if (b && typeof b.setAttribute === "function") b.setAttribute("aria-pressed", on ? "true" : "false");
            }
        }
        _syncChip();
    }

    function _syncChip() {
        if (typeof document === "undefined" || !document.querySelector) return;
        const chip = document.querySelector('[data-bind="knob_chip"]');
        if (!chip) return;
        const text = indicator();
        if (chip.style) chip.style.display = text ? "inline-flex" : "none";
        _setText(chip.querySelector ? chip.querySelector('[data-bind="knob_chip_text"]') : null, text);
    }

    /** The app bar chip text ("pokrętło: Bas") or "" without a focus. */
    function indicator() {
        if (!_focus || !_defs[_focus.target]) return "";
        const t = (typeof App !== "undefined" && App && App.t) ? App.t.bind(App) : ((k, d) => d);
        return `${t("knob_chip", "pokrętło")}: ${_defs[_focus.target].label || _focus.target}`;
    }

    // ── commit ───────────────────────────────────────────────────────

    function _flush() {
        if (_commitTimer) { clearTimeout(_commitTimer); _commitTimer = null; }
        if (!_focus || !_focus.dirty) return;
        _focus.dirty = false;
        const def = _defs[_focus.target];
        if (def && typeof def.commit === "function") {
            try { def.commit(_focus.value); } catch (e) { /* the screen reports */ }
        }
    }

    function _scheduleCommit() {
        if (_commitTimer) clearTimeout(_commitTimer);
        _commitTimer = setTimeout(_flush, COMMIT_MS);
    }

    function _setValue(v) {
        const def = _defs[_focus.target];
        const next = clamp(v, def.min, def.max);
        _focus.last = _now();
        if (next === _focus.value) { _paint(); return; }
        _focus.value = next;
        _focus.dirty = true;
        if (typeof def.preview === "function") {
            try { def.preview(next); } catch (e) { /* display only */ }
        }
        _showValue(_focus.target, next);
        _scheduleCommit();
        _paint();
    }

    // ── lease ────────────────────────────────────────────────────────

    function _startTick() {
        if (_tickTimer) return;
        _tickTimer = setInterval(tick, TICK_MS);
    }

    function _stopTick() {
        if (_tickTimer) { clearInterval(_tickTimer); _tickTimer = null; }
    }

    function _callBusy() {
        try {
            if (typeof DataStore !== "undefined" && DataStore && typeof DataStore.get === "function") {
                return isBusyCall(DataStore.get("bt_call_state"));
            }
        } catch (e) { /* no store: not busy */ }
        return false;
    }

    /** Drop DOM focus from a knob slider (see the header comment). */
    function _blurSlider(el) {
        const ae = el || (typeof document !== "undefined" ? document.activeElement : null);
        if (!ae || typeof ae.blur !== "function" || typeof ae.getAttribute !== "function") return;
        if (ae.getAttribute("data-knob-input") != null || ae.getAttribute("data-audio-num") != null) ae.blur();
    }

    function _usable(target) {
        const def = isTarget(target) ? _defs[target] : null;
        return !!def && def.disabled !== true;
    }

    /** Focus `target` (or renew the focus on it). False if not possible. */
    function focus(target) {
        if (!_usable(target)) return false;
        // The backend refuses the lease during a call anyway; refusing here
        // too avoids a glow (and value commits) until CONFIRM_MS runs out.
        if (_callBusy()) { if (_focus) release("call"); return false; }
        const now = _now();
        if (_focus && _focus.target === target) {
            _focus.last = now;
            if (now - _focus.renewed >= RENEW_MS) { _focus.renewed = now; _send(target); }
            _paint();
            return true;
        }
        if (_focus) _flush();
        const def = _defs[target];
        _focus = { target, value: clamp(def.get(), def.min, def.max), since: now,
                   last: now, renewed: now, confirmed: false, dirty: false };
        _send(target);
        _bindDocument();
        _startTick();
        _showValue(target, _focus.value);
        _paint();
        return true;
    }

    /** Give the knob back (commits a pending change first). */
    function release(reason) {
        if (!_focus) return false;
        _flush();
        _focus = null;
        _send(null);
        _blurSlider(null);
        _stopTick();
        _paint();
        return true;
    }

    function toggle(target) {
        if (_focus && _focus.target === target) return release("second tap");
        return focus(target);
    }

    /** +/- buttons: focus the slider and move it one step. */
    function nudge(target, dir) {
        const d = Number(dir) > 0 ? 1 : -1;
        if (!focus(target)) return false;
        _setValue(_focus.value + d * stepOf(_defs[target]));
        return true;
    }

    /** A drag on the slider itself: it takes the focus too. */
    function input(target, raw) {
        if (!focus(target)) return false;
        _setValue(raw);
        return true;
    }

    /** Payload frame (DataStore "*" subscriber, or a screen's update()). */
    function onPayload(data) {
        if (!data || typeof data !== "object") return;
        const kf = data.knob_focus;
        const ttl = ttlFrom(kf);
        if (ttl !== null) _idleMs = ttl;
        if (!_focus) return;
        if (isBusyCall(data.bt_call_state)) { release("call"); return; }
        const target = _focus.target;
        if (kf && typeof kf === "object" && kf.target === target) {
            _focus.confirmed = true;
            const r = stepDelta(_known[target], kf, target);
            _known[target] = r.known;
            if (r.delta) _setValue(_focus.value + r.delta * stepOf(_defs[target]));
            return;
        }
        // The backend shows no lease for us (expired, a call, the crash
        // window, another target): once it HAD confirmed ours, that is the
        // end; before that it may simply not have seen our message yet.
        if (_focus.confirmed || _now() - _focus.since >= CONFIRM_MS) release("backend");
    }

    function tick() {
        if (!_focus) { _stopTick(); return; }
        const now = _now();
        if (now - _focus.last >= _idleMs) { release("idle"); return; }
        if (!_focus.confirmed && now - _focus.since >= CONFIRM_MS) { release("unconfirmed"); return; }
        _paint();
    }

    // ── DOM wiring ───────────────────────────────────────────────────

    function _closestAttr(el, attr) {
        let n = el;
        while (n && n !== _root && n.getAttribute) {
            const v = n.getAttribute(attr);
            if (v != null) return { el: n, value: v };
            n = n.parentElement || n.parentNode;
        }
        if (n && n === _root && n.getAttribute) {
            const v = n.getAttribute(attr);
            if (v != null) return { el: n, value: v };
        }
        return null;
    }

    function _onClick(e) {
        const tg = _closestAttr(e.target, "data-knob-toggle");
        if (tg) { toggle(tg.value); return; }
        const ng = _closestAttr(e.target, "data-knob-nudge");
        if (ng) nudge(ng.value, ng.el.getAttribute("data-dir"));
    }

    function _onInput(e) {
        const el = e.target;
        const t = el && el.getAttribute ? el.getAttribute("data-knob-input") : null;
        if (t) input(t, el.value);
    }

    // End of a drag ("change" / "pointerup"): give up DOM focus so kiosk
    // keys keep flowing. Not on "input": blurring mid-drag is not needed.
    function _onChange(e) {
        const el = e && e.target;
        if (el && el.getAttribute && el.getAttribute("data-knob-input") != null) _blurSlider(el);
    }

    function _onDocPointer(e) {
        if (!_focus) return;
        const row = _q("data-knob-row", _focus.target);
        const t = e && e.target;
        if (row && t && typeof row.contains === "function" && row.contains(t)) return;
        release("outside");
    }

    function _bindDocument() {
        if (_docBound || typeof document === "undefined" || !document.addEventListener) return;
        // Capture phase: a tap anywhere else (another card, the nav bar)
        // releases before the tapped control acts.
        document.addEventListener("pointerdown", _onDocPointer, true);
        _docBound = true;
    }

    function _subscribe() {
        if (_subscribed) return;
        if (typeof DataStore !== "undefined" && DataStore && DataStore.subscribe) {
            DataStore.subscribe("*", onPayload);
            _subscribed = true;
        }
    }

    /** Attach to a freshly rendered screen element. `defs` maps target →
     *  {label, min, max, get, preview, commit, disabled}. A focus that
     *  survives (same target still usable) is re-applied to the new DOM. */
    function bind(root, defs) {
        _root = root || null;
        _defs = {};
        for (const [t, d] of Object.entries(defs || {})) {
            if (isTarget(t) && d && typeof d.get === "function") _defs[t] = d;
        }
        if (_root && _root.addEventListener) {
            _root.addEventListener("click", _onClick);
            _root.addEventListener("input", _onInput);
            _root.addEventListener("change", _onChange);
            _root.addEventListener("pointerup", _onChange);
        }
        _subscribe();
        if (_focus) {
            if (_usable(_focus.target)) {
                // A redraw after a preset may have changed the value under
                // us: take the screen's value unless ours is still pending.
                const def = _defs[_focus.target];
                if (!_focus.dirty) _focus.value = clamp(def.get(), def.min, def.max);
                _showValue(_focus.target, _focus.value);
            } else {
                release("gone");
            }
        }
        _paint();
    }

    /** The screen goes away: commit and give the knob back. */
    function unbind() {
        release("unmount");
        _defs = {};
        _root = null;
        _syncChip();
    }

    /** A def's `disabled` changed in place (e.g. the rear sliders when the
     *  rear mode goes back to "mirror"): drop a focus that is no longer
     *  usable. No re-render needed. */
    function revalidate() {
        if (_focus && !_usable(_focus.target)) release("disabled");
        else _paint();
    }

    /** The screen put a value back (a rejected commit): a focus on
     *  `target` with no change pending takes the screen's value again, so
     *  the next detent starts from what the backend really has. */
    function resync(target) {
        if (!_focus || _focus.target !== target || _focus.dirty) return;
        const def = _defs[target];
        if (!def) return;
        _focus.value = clamp(def.get(), def.min, def.max);
        _showValue(target, _focus.value);
        _paint();
    }

    function current() {
        return _focus ? { target: _focus.target, value: _focus.value, confirmed: _focus.confirmed } : null;
    }

    function idleMs() { return _idleMs; }

    return {
        IDLE_MS, COMMIT_MS, CONFIRM_MS, BUSY_CALL,
        isTarget, clamp, stepDelta, formatValue, stepOf, displayValue, barFraction, isBusyCall, ttlFrom, idleMs,
        bind, unbind, focus, release, toggle, nudge, input, onPayload, tick,
        indicator, current, revalidate, resync,
    };
})();

if (typeof module !== "undefined" && module.exports) module.exports = KnobFocus;
