/**
 * Audio / EQ Settings Screen — laid out for the 1520x720 main screen.
 *
 * Three columns: tones (bass / treble) and fader / balance as wide
 * horizontal sliders; the 10-band EQ as wide vertical sliders; presets,
 * the volume at start and the output layout (stereo / quad, read-only).
 *
 * Every slider is a "knob row" (components/knob_focus.js): a tap on its
 * name or value pill hands the panel knob to it (no value jump), a drag or
 * the +/- buttons move it and focus it too. Changes are shown in place and
 * committed debounced through POST /api/audio/eq — no full re-render per
 * change (the backend applies tones/EQ live, without a dropout). Only a
 * preset (all bands change) redraws the screen, and a focus survives that.
 * Leaving the screen (unmount) commits and gives the knob back, and drops
 * the cached state: the next visit loads it fresh (a change from the phone
 * web UI must not be overwritten by a stale knob commit).
 *
 * All writes (POST /api/audio/eq) go through ONE queue (_chain): a flushed
 * knob commit and a preset tapped right after it reach the threaded backend
 * in that order, and the reload after a preset sees every earlier write.
 *
 * Inline styles + css/themes.css (.audio-*, .knob-*) only: the Tailwind
 * sheet is prebuilt. No inline event handlers: delegated listeners on the
 * screen element read whitelisted data-* attributes.
 */

const AudioSettings = {
    _state: null,
    _loading: false,
    // Last failed change (shown under the cards until the next success).
    _error: "",
    // Where the screen was last drawn (for redraws without navigateTo,
    // which would unmount and so drop the knob focus).
    _container: null,
    _theme: null,
    // Debounced startup-volume commits: field -> timer.
    _timers: {},
    COMMIT_MS: 400,
    // Tail of the write queue (see the header); never rejects.
    _chain: Promise.resolve(),

    async load() {
        if (AudioSettings._loading) return;
        AudioSettings._loading = true;
        try {
            // Never read past a write still in the queue.
            await AudioSettings._chain;
            const res = await fetch("/api/audio/eq");
            AudioSettings._state = await res.json();
        } catch (e) {
            console.error("[Audio] Load failed:", e);
        }
        AudioSettings._loading = false;
    },

    _t(k, d) { return (typeof App !== "undefined" && App && App.t) ? App.t(k, d) : d; },

    /** Queue a POST /api/audio/eq behind every earlier one (in order).
     *  Resolves to true on success, like _doRequest. */
    _request(data) {
        const p = AudioSettings._chain.then(() => AudioSettings._doRequest(data));
        AudioSettings._chain = p.catch(() => {});
        return p;
    },

    /** POST /api/audio/eq now; sets/clears _error. Returns true on success. */
    async _doRequest(data) {
        const fail = AudioSettings._t("audio_save_failed", "Nie udało się zmienić ustawień dźwięku");
        try {
            const res = await fetch("/api/audio/eq", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(data),
            });
            if (!res.ok) {
                // 400 {fields:[...]} / 503: say so instead of letting the
                // slider silently snap back to the old value.
                const j = await res.json().catch(() => ({}));
                AudioSettings._error = fail;
                console.warn("[Audio]", res.status, j && j.error);
                return false;
            }
            AudioSettings._error = "";
            return true;
        } catch (e) {
            AudioSettings._error = fail;
            console.error("[Audio] POST failed:", e);
            return false;
        }
    },

    /** POST, reload the state and redraw the whole screen (presets). */
    async _post(data) {
        await AudioSettings._request(data);
        await AudioSettings.load();
        AudioSettings._rerender();
    },

    /** POST without a redraw (slider commits); only the error line and
     *  the preset buttons are refreshed in place. */
    async _postQuiet(data) {
        const ok = await AudioSettings._request(data);
        AudioSettings._showError();
        return ok;
    },

    _onAudioScreen() {
        if (typeof App === "undefined" || !App || typeof App.getCurrentScreen !== "function") return true;
        return App.getCurrentScreen() === "audio";
    },

    _rerender() {
        const c = AudioSettings._container;
        if (!c || !AudioSettings._onAudioScreen()) return;
        const data = (typeof DataStore !== "undefined" && DataStore && DataStore.getAll)
            ? DataStore.getAll() : {};
        AudioScreen.render(c, AudioSettings._theme, data);
        if (typeof AppBar !== "undefined" && AppBar && AppBar.update && typeof document !== "undefined") {
            try { AppBar.update(document, data); } catch (e) { /* cosmetic */ }
        }
    },

    _root() {
        const c = AudioSettings._container;
        return c && c.firstElementChild ? c.firstElementChild : null;
    },

    _showError() {
        const root = AudioSettings._root();
        const el = root && root.querySelector ? root.querySelector("[data-audio-error]") : null;
        if (!el) return;
        el.textContent = AudioSettings._error;
        el.style.display = AudioSettings._error ? "block" : "none";
    },

    // ── changes ───────────────────────────────────────────────────────

    setPreset(name) {
        if (typeof name !== "string" || !/^[a-z0-9_]{1,32}$/.test(name)) return;
        AudioSettings._post({ preset: name });
    },

    /** One EQ band (the whole custom curve is sent, like before). */
    setBand(idx, val) {
        const st = AudioSettings._state;
        const i = Number(idx);
        if (!st || !Number.isInteger(i) || i < 0 || i > 9) return;
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        const gains = Array.isArray(st.gains) ? [...st.gains] : [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
        gains[i] = Math.max(-12, Math.min(12, v));
        st.gains = gains;
        return AudioSettings._commitGains();
    },

    _commitGains() {
        const st = AudioSettings._state;
        if (!st) return;
        // set_custom_gains switches the preset to "custom".
        st.preset = "custom";
        st.custom_gains = [...st.gains];
        AudioScreen.refreshPresets();
        return AudioSettings._postQuiet({ gains: [...st.gains] });
    },

    _setNum(key, val, lo, hi) {
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        const n = Math.max(lo, Math.min(hi, v));
        if (AudioSettings._state) AudioSettings._state[key] = n;
        return AudioSettings._postQuiet({ [key]: n });
    },
    setBass(val) { return AudioSettings._setNum("bass", val, -12, 12); },
    setTreble(val) { return AudioSettings._setNum("treble", val, -12, 12); },
    setFader(val) { return AudioSettings._setNum("fader", val, -10, 10); },
    setBalance(val) { return AudioSettings._setNum("balance", val, -10, 10); },
    setStartupVolume(val) { return AudioSettings._setNum("startup_volume", val, 0, 100); },
    setStartupMax(val) { return AudioSettings._setNum("startup_volume_max", val, 0, 100); },
    setStartupMode(mode) {
        if (mode !== "default" && mode !== "last") return;
        if (AudioSettings._state) AudioSettings._state.startup_volume_mode = mode;
        AudioScreen.refreshStartup();
        return AudioSettings._postQuiet({ startup_volume_mode: mode });
    },

    /** Startup sliders / steppers: shown at once, committed debounced. */
    _queueStartup(key, val) {
        const st = AudioSettings._state;
        if (!st || (key !== "startup_volume" && key !== "startup_volume_max")) return;
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        st[key] = Math.max(0, Math.min(100, v));
        AudioScreen.refreshStartup();
        clearTimeout(AudioSettings._timers[key]);
        AudioSettings._timers[key] = setTimeout(() => {
            delete AudioSettings._timers[key];
            if (key === "startup_volume") AudioSettings.setStartupVolume(st[key]);
            else AudioSettings.setStartupMax(st[key]);
        }, AudioSettings.COMMIT_MS);
    },

    /** Commit pending startup changes now (leaving the screen). */
    _flushStartup() {
        const st = AudioSettings._state;
        for (const key of Object.keys(AudioSettings._timers)) {
            clearTimeout(AudioSettings._timers[key]);
            delete AudioSettings._timers[key];
            if (!st) continue;
            if (key === "startup_volume") AudioSettings.setStartupVolume(st[key]);
            else if (key === "startup_volume_max") AudioSettings.setStartupMax(st[key]);
        }
    },
};

const AudioScreen = (() => {
    const FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
    const CARD = "background:var(--card-bg);border:1px solid var(--card-border);border-radius:16px;padding:12px 14px";
    const TITLE = "font-size:13px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--text-dim);margin:0 0 6px";

    function _t(k, d) { return (typeof App !== "undefined" && App && App.t) ? App.t(k, d) : d; }

    // Every server or translated value goes through _esc before the markup.
    function _esc(v) {
        return String(v == null ? "" : v).replace(/&/g, "&amp;").replace(/</g, "&lt;")
            .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    function _int(raw, lo, hi, dflt) {
        const n = Math.trunc(Number(raw));
        if (!Number.isFinite(n)) return dflt;
        return Math.max(lo, Math.min(hi, n));
    }

    function _fmt(v) { return (v > 0 ? "+" : "") + v; }

    function _freqLabel(f) {
        return f >= 1000 ? `${f / 1000}k` : `${f}`;
    }

    // ── pieces ────────────────────────────────────────────────────────

    function _badge(target) {
        return `<span class="knob-badge" data-knob-badge="${target}">
            <span class="material-symbols-outlined" style="font-size:18px;">rotate_right</span>
            ${_esc(_t("knob_badge", "Pokrętło"))}
            <span class="knob-big" data-knob-big="${target}"></span></span>
            <span class="knob-bar" data-knob-bar="${target}"></span>`;
    }

    /** A horizontal knob row. `target` is a fixed name from this file. */
    function _hRow(target, label, sub, rawValue, min, max, disabled) {
        const v = _int(rawValue, min, max, 0);
        const off = disabled === true;
        const dis = off ? " disabled" : "";
        return `<div class="knob-row" data-knob-row="${target}" style="padding:8px 10px;margin-top:8px${off ? ";opacity:.45" : ""}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
                <button type="button" class="audio-btn" data-knob-toggle="${target}" aria-pressed="false"${dis}
                        style="justify-content:flex-start;gap:8px;padding:0 12px;font-size:17px;flex:1;min-width:0">
                    <span class="material-symbols-outlined" style="font-size:22px;">rotate_right</span>
                    <span style="display:flex;flex-direction:column;align-items:flex-start;line-height:1.15;min-width:0">
                        <span>${_esc(label)}</span>
                        ${sub ? `<span style="font-size:12px;font-weight:600;color:var(--text-dim)">${_esc(sub)}</span>` : ""}
                    </span>
                </button>
                <button type="button" class="audio-btn" data-knob-toggle="${target}" data-knob-value="${target}"
                        aria-pressed="false" aria-label="${_esc(label)}"${dis}
                        style="min-width:76px;font-size:22px;font-variant-numeric:tabular-nums">${_fmt(v)}</button>
            </div>
            <div style="display:flex;align-items:center;gap:10px;margin-top:6px">
                <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="-1"${dis}
                        aria-label="${_esc(label)} −" style="font-size:26px">−</button>
                <div style="position:relative;flex:1;min-width:0">
                    <span class="audio-center-mark"></span>
                    <input type="range" class="audio-range" data-knob-input="${target}"
                           aria-label="${_esc(label)}" min="${min}" max="${max}" step="1" value="${v}"${dis}>
                </div>
                <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="1"${dis}
                        aria-label="${_esc(label)} +" style="font-size:26px">+</button>
            </div>
            ${_badge(target)}
        </div>`;
    }

    function _eqBand(idx, rawGain, freq) {
        const target = `eq${idx}`;
        const g = _int(rawGain, -12, 12, 0);
        const name = _esc(`EQ ${_freqLabel(freq)}`);
        return `<div class="knob-row" data-knob-row="${target}"
                     style="flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;gap:6px;padding:6px 2px">
            <button type="button" class="audio-btn" data-knob-toggle="${target}" data-knob-value="${target}"
                    aria-pressed="false" aria-label="${name}" style="min-width:54px;font-size:17px;font-variant-numeric:tabular-nums">${_fmt(g)}</button>
            <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="1" aria-label="${name} +" style="font-size:22px">+</button>
            <div class="audio-vband">
                <span class="audio-center-mark"></span>
                <input type="range" class="audio-range" data-knob-input="${target}"
                       aria-label="${name}" min="-12" max="12" step="1" value="${g}">
            </div>
            <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="-1" aria-label="${name} −" style="font-size:22px">−</button>
            <button type="button" class="audio-btn" data-knob-toggle="${target}" aria-pressed="false"
                    style="min-width:54px;font-size:13px;color:var(--text-dim)">${_esc(_freqLabel(freq))}</button>
            ${_badge(target)}
        </div>`;
    }

    function _presetBtn(rawName, current) {
        const name = String(rawName).replace(/[^a-z0-9_]/gi, "").slice(0, 32);
        if (!name) return "";
        const label = _esc(name.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase()));
        return `<button type="button" class="audio-btn${name === current ? " is-active" : ""}"
                    data-audio-preset="${name}" style="font-size:15px;padding:0 10px">${label}</button>`;
    }

    function _presetsHtml(st) {
        const presets = Array.isArray(st.presets) ? st.presets : ["flat", "rock", "jazz", "bass_boost", "custom"];
        return presets.map(p => _presetBtn(p, st.preset)).join("");
    }

    function _startupHtml(st) {
        const mode = st.startup_volume_mode === "last" ? "last" : "default";
        const vol = _int(st.startup_volume, 0, 100, 25);
        const cap = _int(st.startup_volume_max, 0, 100, 45);
        const hint = mode === "last"
            ? _t("startup_hint_last", "Po starcie ostatnia głośność, ale nie więcej niż limit")
            : _t("startup_hint_default", "Po starcie zawsze głośność domyślna");
        const modeBtn = (m, label) => `<button type="button" class="audio-btn${m === mode ? " is-active" : ""}"
                data-startup-mode="${m}" style="flex:1;font-size:15px">${_esc(label)}</button>`;
        const stepper = (key, value, label) => `<div style="display:flex;align-items:center;gap:8px;margin-top:8px">
                <span style="flex:1;font-size:14px;font-weight:700;color:var(--text-mid)">${_esc(label)}</span>
                <button type="button" class="audio-btn" data-audio-step="${key}" data-dir="-1" aria-label="${_esc(label)} −" style="font-size:24px">−</button>
                <span data-audio-num-value="${key}" style="min-width:52px;text-align:center;font-size:22px;font-weight:800;font-variant-numeric:tabular-nums">${value}</span>
                <button type="button" class="audio-btn" data-audio-step="${key}" data-dir="1" aria-label="${_esc(label)} +" style="font-size:24px">+</button>
            </div>
            <input type="range" class="audio-range" data-audio-num="${key}" aria-label="${_esc(label)}"
                   min="0" max="100" step="1" value="${value}">`;
        const capOff = mode !== "last";
        return `<div style="display:flex;gap:8px">
                ${modeBtn("default", _t("startup_mode_default", "Domyślna"))}
                ${modeBtn("last", _t("startup_mode_last", "Ostatnia"))}
            </div>
            ${stepper("startup_volume", vol, _t("startup_volume_value", "Głośność domyślna"))}
            <div data-startup-cap aria-disabled="${capOff ? "true" : "false"}" style="opacity:${capOff ? ".45" : "1"}">
                ${stepper("startup_volume_max", cap, _t("startup_volume_cap", "Limit (tryb ostatnia)"))}
            </div>
            <p data-startup-hint style="font-size:12px;margin:6px 0 0;color:var(--text-dim)">${_esc(hint)}</p>`;
    }

    function _channelsHtml(st) {
        const ch = (st.channels && typeof st.channels === "object") ? st.channels : {};
        const quad = ch.active === 4;
        const label = quad ? _t("channels_quad", "Kwadro — przód + tył (4 kanały)")
            : _t("channels_stereo", "Stereo (2 kanały)");
        let note = "";
        if (!quad && ch.configured === 4) {
            const reasons = {
                aec: _t("channels_reason_aec", "Redukcja echa mikrofonu wymusza stereo"),
                quad_failed: _t("quad_failed", "Graf 4-kanałowy nie wstał — gra stereo"),
                hw_sink_stereo: _t("channels_reason_hw", "Karta dźwiękowa podała tylko 2 kanały"),
            };
            note = reasons[ch.quad_failed === true ? "quad_failed" : ch.reason] || "";
        }
        return `<p data-channels style="font-size:16px;font-weight:800;margin:0;color:var(--text-mid)">
                <span class="material-symbols-outlined" style="font-size:20px;vertical-align:-4px;">${quad ? "surround_sound" : "speaker"}</span>
                ${_esc(label)}</p>
            ${note ? `<p style="font-size:12px;margin:4px 0 0;color:var(--text-dim)">${_esc(note)}</p>` : ""}`;
    }

    // ── render ────────────────────────────────────────────────────────

    function render(container, theme, data) {
        AudioSettings._container = container;
        AudioSettings._theme = theme;
        const st = AudioSettings._state;
        if (!st) {
            AudioSettings.load().then(() => {
                if (AudioSettings._state) AudioSettings._rerender();
            });
            container.innerHTML = `<div class="screen-container" style="background:var(--color-surface);color:var(--color-on-surface)">
                ${AppBar.render(theme, data || {})}
                <main class="content-area flex items-center justify-center">
                    <p class="text-sm" style="color:var(--text-dim)">${_esc(_t("loading_audio", "Ładowanie ustawień dźwięku…"))}</p>
                </main>
                ${NavBar.render(theme, "settings")}
            </div>`;
            return;
        }

        const freqs = Array.isArray(st.frequencies) && st.frequencies.length === 10 ? st.frequencies : FREQS;
        const gains = Array.isArray(st.gains) ? st.gains : [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
        // The fader only does something on a running 4-channel graph; bench
        // stereo, a failed quad graph or echo cancellation mean stereo.
        const ch = (st.channels && typeof st.channels === "object") ? st.channels : {};
        const quad = ch.active === 4;
        const faderNote = quad ? "" : (ch.quad_failed === true
            ? _t("quad_failed", "Graf 4-kanałowy nie wstał — gra stereo")
            : _t("fader_needs_quad", "Fader przód/tył działa tylko przy 4 kanałach"));

        container.innerHTML = `<div class="screen-container" style="background:var(--color-surface);color:var(--color-on-surface)">
            ${AppBar.render(theme, data || {})}
            <main class="content-area overflow-y-auto" style="padding:14px 16px">
                <div style="display:grid;grid-template-columns:minmax(0,500px) minmax(0,1fr) minmax(0,330px);gap:14px;align-items:start">
                    <div style="display:flex;flex-direction:column;gap:14px">
                        <section style="${CARD}">
                            <p style="${TITLE}">${_esc(_t("audio_tones", "Barwa dźwięku"))}</p>
                            ${_hRow("bass", _t("bass", "Bas"), "", st.bass, -12, 12)}
                            ${_hRow("treble", _t("treble", "Sopran"), "", st.treble, -12, 12)}
                        </section>
                        <section style="${CARD}">
                            <p style="${TITLE}">${_esc(_t("fader", "Fader"))} / ${_esc(_t("balance", "Balans"))}</p>
                            ${_hRow("fader", _t("fader", "Fader"), _t("fader_axis", "Tył ↔ Przód"), st.fader, -10, 10, !quad)}
                            ${faderNote ? `<p data-fader-note style="font-size:12px;margin:6px 0 0;color:var(--text-dim)">${_esc(faderNote)}</p>` : ""}
                            ${_hRow("balance", _t("balance", "Balans"), _t("balance_axis", "Lewo ↔ Prawo"), st.balance, -10, 10)}
                        </section>
                        <p style="font-size:12px;margin:0;color:var(--text-dim)">
                            <span class="material-symbols-outlined" style="font-size:16px;vertical-align:-3px;">rotate_right</span>
                            ${_esc(_t("knob_hint", "Stuknij nazwę lub wartość, by kręcić nią pokrętłem"))}</p>
                    </div>
                    <section style="${CARD}">
                        <p style="${TITLE}">${_esc(_t("eq_10band", "Korektor 10-pasmowy"))}</p>
                        <div style="display:flex;align-items:stretch;gap:4px;margin-top:10px">
                            ${gains.slice(0, 10).map((g, i) => _eqBand(i, g, _int(freqs[i], 1, 30000, FREQS[i]))).join("")}
                        </div>
                    </section>
                    <div style="display:flex;flex-direction:column;gap:14px">
                        <section style="${CARD}">
                            <p style="${TITLE}">EQ ${_esc(_t("preset", "Preset"))}</p>
                            <div data-audio-presets style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${_presetsHtml(st)}</div>
                        </section>
                        <section style="${CARD}">
                            <p style="${TITLE}">${_esc(_t("startup_volume", "Głośność po starcie"))}</p>
                            <div data-audio-startup>${_startupHtml(st)}</div>
                        </section>
                        <section style="${CARD}">
                            <p style="${TITLE}">${_esc(_t("channels_title", "Układ wyjścia"))}</p>
                            ${_channelsHtml(st)}
                        </section>
                        <p data-audio-error style="display:${AudioSettings._error ? "block" : "none"};font-size:14px;font-weight:800;margin:0;color:#ef4444">${_esc(AudioSettings._error)}</p>
                        <div style="display:flex;gap:8px">
                            <button type="button" class="audio-btn" data-audio-nav="settings" style="flex:1;font-size:14px">← ${_esc(_t("back_to_dash", "Wróć"))}</button>
                            <button type="button" class="audio-btn" data-audio-reboot style="flex:1;font-size:14px;background:#dc2626;color:#fff;border-color:#dc2626"
                                    title="${_esc(_t("system_reboot_desc", "Pełny reboot OS (np. przy braku karty dźwiękowej)"))}">
                                <span class="material-symbols-outlined" style="font-size:18px;">power_settings_new</span>
                                ${_esc(_t("system_reboot", "Restart komputera"))}
                            </button>
                        </div>
                    </div>
                </div>
            </main>
            ${NavBar.render(theme, "settings")}
        </div>`;
        _wire(container.firstElementChild, st, freqs, quad);
    }

    // ── wiring ────────────────────────────────────────────────────────

    function _knobDefs(st, freqs, quad) {
        const tone = (key, label, lo, hi, setter, disabled) => ({
            label, min: lo, max: hi, disabled: disabled === true,
            get: () => _int(st[key], lo, hi, 0),
            preview: v => { st[key] = v; },
            commit: v => setter(v),
        });
        const defs = {
            bass: tone("bass", _t("bass", "Bas"), -12, 12, AudioSettings.setBass),
            treble: tone("treble", _t("treble", "Sopran"), -12, 12, AudioSettings.setTreble),
            fader: tone("fader", _t("fader", "Fader"), -10, 10, AudioSettings.setFader, !quad),
            balance: tone("balance", _t("balance", "Balans"), -10, 10, AudioSettings.setBalance),
        };
        for (let i = 0; i < 10; i++) {
            defs[`eq${i}`] = {
                label: `EQ ${_freqLabel(_int(freqs[i], 1, 30000, FREQS[i]))}`,
                min: -12, max: 12,
                get: () => _int(Array.isArray(st.gains) ? st.gains[i] : 0, -12, 12, 0),
                preview: v => {
                    if (!Array.isArray(st.gains)) st.gains = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
                    st.gains[i] = v;
                },
                commit: () => AudioSettings._commitGains(),
            };
        }
        return defs;
    }

    function _attr(el, name, root) {
        let n = el;
        while (n && n.getAttribute) {
            const v = n.getAttribute(name);
            if (v != null) return { el: n, value: v };
            if (n === root) break;
            n = n.parentElement;
        }
        return null;
    }

    function _wire(root, st, freqs, quad) {
        if (!root || typeof root.addEventListener !== "function") return;
        root.addEventListener("click", e => {
            const p = _attr(e.target, "data-audio-preset", root);
            if (p) { AudioSettings.setPreset(p.value); return; }
            const m = _attr(e.target, "data-startup-mode", root);
            if (m) { AudioSettings.setStartupMode(m.value); return; }
            const s = _attr(e.target, "data-audio-step", root);
            if (s) {
                const key = s.value;
                const cur = _int(st[key], 0, 100, 0);
                AudioSettings._queueStartup(key, cur + (s.el.getAttribute("data-dir") === "1" ? 1 : -1));
                return;
            }
            if (_attr(e.target, "data-audio-nav", root)) { App.navigateTo("settings"); return; }
            if (_attr(e.target, "data-audio-reboot", root) && App.rebootSystemModal) App.rebootSystemModal();
        });
        root.addEventListener("input", e => {
            const el = e.target;
            const key = el && el.getAttribute ? el.getAttribute("data-audio-num") : null;
            if (key) AudioSettings._queueStartup(key, el.value);
        });
        if (typeof KnobFocus !== "undefined" && KnobFocus) KnobFocus.bind(root, _knobDefs(st, freqs, quad));
    }

    /** Redraw only the preset buttons (after an EQ band became "custom"). */
    function refreshPresets() {
        const root = AudioSettings._root();
        const box = root && root.querySelector ? root.querySelector("[data-audio-presets]") : null;
        if (box && AudioSettings._state) box.innerHTML = _presetsHtml(AudioSettings._state);
    }

    /** Update the startup card in place (keeps the slider under the finger). */
    function refreshStartup() {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !root || !root.querySelector) return;
        const mode = st.startup_volume_mode === "last" ? "last" : "default";
        for (const m of ["default", "last"]) {
            const b = root.querySelector(`[data-startup-mode="${m}"]`);
            if (b && b.classList) b.classList.toggle("is-active", m === mode);
        }
        // The cap only matters in "last" mode: dimmed (still editable) else.
        const capBox = root.querySelector("[data-startup-cap]");
        if (capBox) {
            if (capBox.style) capBox.style.opacity = mode === "last" ? "1" : ".45";
            if (typeof capBox.setAttribute === "function") {
                capBox.setAttribute("aria-disabled", mode === "last" ? "false" : "true");
            }
        }
        const hint = root.querySelector("[data-startup-hint]");
        if (hint) hint.textContent = mode === "last"
            ? _t("startup_hint_last", "Po starcie ostatnia głośność, ale nie więcej niż limit")
            : _t("startup_hint_default", "Po starcie zawsze głośność domyślna");
        for (const key of ["startup_volume", "startup_volume_max"]) {
            const v = String(_int(st[key], 0, 100, 0));
            const label = root.querySelector(`[data-audio-num-value="${key}"]`);
            if (label && label.textContent !== v) label.textContent = v;
            const input = root.querySelector(`[data-audio-num="${key}"]`);
            if (input && String(input.value) !== v) input.value = v;
        }
    }

    function unmount() {
        if (typeof KnobFocus !== "undefined" && KnobFocus) KnobFocus.unbind();
        AudioSettings._flushStartup();
        // Pending values are queued above (they captured their numbers);
        // the next visit loads fresh state instead of reusing this copy.
        AudioSettings._state = null;
    }

    return { render, unmount, refreshPresets, refreshStartup };
})();

App.registerScreen("audio", AudioScreen);
