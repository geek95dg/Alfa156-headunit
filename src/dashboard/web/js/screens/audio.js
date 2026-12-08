/**
 * Audio / EQ Settings Screen — laid out for the 1520x720 main screen.
 *
 * Three columns: tones (bass / treble) and fader / balance as wide
 * horizontal sliders; the 10-band EQ as wide vertical sliders; the third
 * column, top to bottom: the error line, the output layout (stereo / quad,
 * read-only) with, on a running 4-channel graph only, the rear ("Tył")
 * section — mode Lustro (copy of the front) / Przestrzeń (ambience matrix)
 * on the title line, width (%) and delay (ms) knob rows, enabled only in
 * "Przestrzeń" mode on a graph with the matrix and switched in place (no
 * redraw) — then the EQ presets, the volume at start with the volume
 * step selector ("Krok głośności": 1/2/3/4/5/10 % per VOL+/VOL- with the
 * number of presses, saved at once) and Back / Reboot.
 *
 * Height at 1520x720 (measured in Chromium, tests/js/
 * audio_layout_browser_smoke.js): the content area starts at ~71 px under
 * the app bar and the nav bar overlay (auto-hidden, ~67 px when swiped in)
 * leaves it until ~653 px. With quad + Przestrzeń and an error shown, the
 * error line and the whole rear section end at ~530 px — no scrolling, so
 * a failed rear change is never reported out of view. Presets, the startup
 * volume, the volume step selector below it (title, two rows of 44 px
 * buttons, hint — ~150 px) and Back, like the left column's second card,
 * are in the scrolled part of the content area — intended, as on the
 * Settings screen; the nav bar is always there to leave the screen.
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
            // 200 {persisted:false}: applied live, but saving config/local.yaml
            // failed — the change would silently revert at the next power cut
            // (every engine-off). Say so; still a success for the caller.
            const j = await res.json().catch(() => ({}));
            if (j && j.persisted === false) {
                AudioSettings._error = AudioSettings._t("audio_not_persisted", "Zmiana działa, ale nie zapisała się — wróci po wyłączeniu silnika");
                return true;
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
    setRearWidth(val) { return AudioSettings._setNum("rear_width", val, 0, 100); },
    setRearDelay(val) { return AudioSettings._setNum("rear_delay_ms", val, 0, 30); },
    /** Optimistic (the toggle and the sliders flip at once); a rejected or
     *  lost POST puts the previous mode back, so the screen never shows a
     *  mode the backend does not play. */
    async setRearMode(mode) {
        if (mode !== "mirror" && mode !== "ambience") return;
        const st = AudioSettings._state;
        const prev = st ? st.rear_mode : undefined;
        if (st) st.rear_mode = mode;
        AudioScreen.refreshRear();
        const ok = await AudioSettings._postQuiet({ rear_mode: mode });
        // Only undo our own change (not a newer one made meanwhile).
        if (!ok && st && AudioSettings._state === st && st.rear_mode === mode) {
            st.rear_mode = prev;
            AudioScreen.refreshRear();
        }
        return ok;
    },
    setStartupVolume(val) { return AudioSettings._setNum("startup_volume", val, 0, 100); },
    setStartupMax(val) { return AudioSettings._setNum("startup_volume_max", val, 0, 100); },
    setStartupMode(mode) {
        if (mode !== "default" && mode !== "last") return;
        if (AudioSettings._state) AudioSettings._state.startup_volume_mode = mode;
        AudioScreen.refreshStartup();
        return AudioSettings._postQuiet({ startup_volume_mode: mode });
    },

    // ── volume step (audio.volume_step) ───────────────────────────────

    /** Steps the backend accepts (audio_state.VOLUME_STEPS); the server's
     *  list is filtered through this, never trusted as markup. */
    VOLUME_STEPS: [1, 2, 3, 4, 5, 10],

    /** A valid step or null. */
    validStep(raw) {
        // A number, or a digit string from a data-* attribute (not a bool).
        if (typeof raw !== "number" && !(typeof raw === "string" && /^[0-9]{1,2}$/.test(raw))) return null;
        const n = Number(raw);
        return Number.isInteger(n) && AudioSettings.VOLUME_STEPS.includes(n) ? n : null;
    },

    /** The choices to show: the server's list ∩ VOLUME_STEPS (all of them
     *  when the server sent none). */
    volumeSteps(st) {
        const list = st && Array.isArray(st.volume_steps) ? st.volume_steps : null;
        if (!list) return AudioSettings.VOLUME_STEPS.slice();
        const out = [];
        for (const v of list) {
            const n = AudioSettings.validStep(v);
            if (n !== null && !out.includes(n)) out.push(n);
        }
        return out.length ? out : AudioSettings.VOLUME_STEPS.slice();
    },

    /** Presses from 0 to 100 % (the last may be shorter: 3 % → 34). */
    stepCount(step) {
        const n = AudioSettings.validStep(step) || 5;
        return Math.ceil(100 / n);
    },

    /** Optimistic like the rear mode: a rejected POST puts the old step back. */
    async setVolumeStep(raw) {
        const step = AudioSettings.validStep(raw);
        if (step === null) return;
        const st = AudioSettings._state;
        const prev = st ? st.volume_step : undefined;
        if (st) st.volume_step = step;
        AudioScreen.refreshStartup();
        const ok = await AudioSettings._postQuiet({ volume_step: step });
        if (!ok && st && AudioSettings._state === st && st.volume_step === step) {
            st.volume_step = prev;
            AudioScreen.refreshStartup();
        }
        return ok;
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

    /** A horizontal knob row. `target` is a fixed name from this file.
     *  `opts` (optional): fmt(v) for the value pill (default "+3" style),
     *  center (false = no centre mark, for 0..N sliders), dflt (value drawn
     *  for a missing / invalid raw value, default 0 — the same fallback as
     *  the row's knob def, so the first detent does not jump). The range
     *  input always steps by 1: any integer the API accepts must be shown
     *  as it is (the knob / +/- step size lives in the knob def). */
    function _hRow(target, label, sub, rawValue, min, max, disabled, opts) {
        const o = opts || {};
        const fmt = typeof o.fmt === "function" ? o.fmt : _fmt;
        const v = _int(rawValue, min, max, Number.isInteger(o.dflt) ? o.dflt : 0);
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
                        style="min-width:76px;font-size:22px;font-variant-numeric:tabular-nums">${_esc(fmt(v))}</button>
            </div>
            <div style="display:flex;align-items:center;gap:10px;margin-top:6px">
                <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="-1"${dis}
                        aria-label="${_esc(label)} −" style="font-size:26px">−</button>
                <div style="position:relative;flex:1;min-width:0">
                    ${o.center === false ? "" : '<span class="audio-center-mark"></span>'}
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
        // Translated name (i18n preset_<name>, e.g. "Jazda 1"), else the key.
        const label = _esc(_t("preset_" + name.toLowerCase(),
            name.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())));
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
            <p data-startup-hint style="font-size:12px;margin:6px 0 0;color:var(--text-dim)">${_esc(hint)}</p>
            ${_volumeStepHtml(st)}`;
    }

    /** Polish plural of "krok" for a count (1 krok, 2-4 kroki, 5+ kroków;
     *  12-14 kroków). English: one / many through the same keys. */
    function _stepWord(n) {
        if (n === 1) return _t("volume_step_one", "krok");
        const d = n % 10, h = n % 100;
        if (d >= 2 && d <= 4 && !(h >= 12 && h <= 14)) return _t("volume_step_few", "kroki");
        return _t("volume_step_many", "kroków");
    }

    function _currentStep(st) {
        return AudioSettings.validStep(st && st.volume_step) || 5;
    }

    /** "Krok głośności": one 44 px button per allowed step with its count. */
    function _volumeStepHtml(st) {
        const cur = _currentStep(st);
        const btns = AudioSettings.volumeSteps(st).map(n => {
            const count = AudioSettings.stepCount(n);
            const on = n === cur;
            return `<button type="button" class="audio-btn${on ? " is-active" : ""}" data-volume-step="${n}"
                    aria-pressed="${on ? "true" : "false"}" style="flex-direction:column;gap:0;padding:4px 2px;line-height:1.15">
                    <span style="font-size:16px">${n} %</span>
                    <span style="font-size:11px;font-weight:600;opacity:.85">${count} ${_esc(_stepWord(count))}</span>
                </button>`;
        }).join("");
        return `<p style="font-size:14px;font-weight:700;color:var(--text-mid);margin:12px 0 6px">${_esc(_t("volume_step", "Krok głośności"))}</p>
            <div data-volume-steps role="group" aria-label="${_esc(_t("volume_step", "Krok głośności"))}"
                 style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">${btns}</div>
            <p style="font-size:12px;margin:6px 0 0;color:var(--text-dim)">${_esc(_t("volume_step_hint", "Tyle % zmienia jeden ząbek pokrętła albo przycisk głośności na kierownicy (suwak na ekranie głównym działa co 1 %)"))}</p>`;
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

    // ── rear (quad only) ──────────────────────────────────────────────

    // Rear width moves 5 % per knob detent / tap (0..100 in 20 steps); the
    // slider itself takes any integer (a value set elsewhere, e.g. 63).
    const REAR_WIDTH_STEP = 5;
    // Fallbacks = audio_state.DEFAULT_REAR_WIDTH / DEFAULT_REAR_DELAY_MS.
    const REAR_WIDTH_DFLT = 60;
    const REAR_DELAY_DFLT = 10;
    function _pct(v) { return `${v}%`; }
    function _ms(v) { return `${v} ms`; }
    function _rearMode(st) { return st && st.rear_mode === "ambience" ? "ambience" : "mirror"; }

    /** Ambience known to be impossible: channels.rear_matrix === false WITH
     *  a reason (old / unknown PipeWire, failed graph). rear_matrix null /
     *  rear_reason "pending" (the graph not started yet) is transient and
     *  not shown as a fault. */
    function _rearUnavailable(ch) {
        return !!ch && ch.rear_matrix === false && typeof ch.rear_reason === "string"
            && ch.rear_reason !== "" && ch.rear_reason !== "pending";
    }

    /** The rear sliders do something only in "ambience" mode on a graph
     *  that carries (or will carry) the matrix (PipeWire >= 1.0). */
    function _rearOff(st, ch) {
        return _rearMode(st) !== "ambience" || _rearUnavailable(ch);
    }

    function _rearNote(st, ch) {
        if (_rearUnavailable(ch)) {
            const reasons = {
                pipewire_old: _t("rear_reason_old", "Przestrzeń wymaga PipeWire 1.0 lub nowszego — tył gra kopię przodu"),
                matrix_failed: _t("rear_reason_failed", "Tryb Przestrzeń nie uruchomił się — tył gra kopię przodu"),
            };
            return reasons[ch.rear_reason] || _t("rear_reason_unknown", "Przestrzeń niedostępna — tył gra kopię przodu");
        }
        return _rearMode(st) === "ambience"
            ? _t("rear_hint_ambience", "Pogłos i szerokość nagrania, wokal zostaje z przodu")
            : _t("rear_hint_mirror", "Tył gra to samo co przód");
    }

    function _rearHtml(st, ch) {
        const mode = _rearMode(st);
        const off = _rearOff(st, ch);
        const modeBtn = (m, label) => `<button type="button" class="audio-btn${m === mode ? " is-active" : ""}"
                data-rear-mode="${m}" aria-pressed="${m === mode ? "true" : "false"}" style="flex:1;font-size:15px">${_esc(label)}</button>`;
        // Compact: the title and the mode toggle share one line (saves a
        // row at 720 px, see the header).
        return `<div data-audio-rear style="margin-top:10px">
                <div style="display:flex;align-items:center;gap:8px">
                    <p style="${TITLE};margin:0;min-width:40px">${_esc(_t("rear_title", "Tył"))}</p>
                    ${modeBtn("mirror", _t("rear_mode_mirror", "Lustro"))}
                    ${modeBtn("ambience", _t("rear_mode_ambience", "Przestrzeń"))}
                </div>
                <p data-rear-hint style="font-size:12px;margin:4px 0 0;color:var(--text-dim)">${_esc(_rearNote(st, ch))}</p>
                <div data-rear-sliders aria-disabled="${off ? "true" : "false"}">
                    ${_hRow("rear_width", _t("rear_width", "Szerokość"), "", st.rear_width, 0, 100, off,
                            { fmt: _pct, center: false, dflt: REAR_WIDTH_DFLT })}
                    ${_hRow("rear_delay", _t("rear_delay", "Opóźnienie"), "", st.rear_delay_ms, 0, 30, off,
                            { fmt: _ms, center: false, dflt: REAR_DELAY_DFLT })}
                </div>
            </div>`;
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
                        <p data-audio-error style="display:${AudioSettings._error ? "block" : "none"};font-size:14px;font-weight:800;margin:0;color:#ef4444">${_esc(AudioSettings._error)}</p>
                        <section data-audio-channels-card style="${CARD}">
                            <p style="${TITLE}">${_esc(_t("channels_title", "Układ wyjścia"))}</p>
                            ${_channelsHtml(st)}
                            ${quad ? _rearHtml(st, ch) : ""}
                        </section>
                        <section style="${CARD}">
                            <p style="${TITLE}">EQ ${_esc(_t("preset", "Preset"))}</p>
                            <div data-audio-presets style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${_presetsHtml(st)}</div>
                        </section>
                        <section style="${CARD}">
                            <p style="${TITLE}">${_esc(_t("startup_volume", "Głośność po starcie"))}</p>
                            <div data-audio-startup>${_startupHtml(st)}</div>
                        </section>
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
        _wire(container.firstElementChild, st, freqs, quad, ch);
    }

    // ── wiring ────────────────────────────────────────────────────────

    function _knobDefs(st, freqs, quad, ch) {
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
        if (quad) {
            const off = _rearOff(st, ch);
            defs.rear_width = Object.assign(
                tone("rear_width", _t("rear_width", "Szerokość"), 0, 100, AudioSettings.setRearWidth, off),
                { step: REAR_WIDTH_STEP, format: _pct });
            defs.rear_width.get = () => _int(st.rear_width, 0, 100, REAR_WIDTH_DFLT);
            defs.rear_delay = Object.assign(
                tone("rear_delay", _t("rear_delay", "Opóźnienie"), 0, 30, AudioSettings.setRearDelay, off),
                { format: _ms });
            defs.rear_delay.get = () => _int(st.rear_delay_ms, 0, 30, REAR_DELAY_DFLT);
            defs.rear_delay.preview = v => { st.rear_delay_ms = v; };
        }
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

    function _wire(root, st, freqs, quad, ch) {
        if (!root || typeof root.addEventListener !== "function") return;
        root.addEventListener("click", e => {
            const p = _attr(e.target, "data-audio-preset", root);
            if (p) { AudioSettings.setPreset(p.value); return; }
            const m = _attr(e.target, "data-startup-mode", root);
            if (m) { AudioSettings.setStartupMode(m.value); return; }
            const rm = _attr(e.target, "data-rear-mode", root);
            if (rm) { AudioSettings.setRearMode(rm.value); return; }
            const vs = _attr(e.target, "data-volume-step", root);
            if (vs) { AudioSettings.setVolumeStep(vs.value); return; }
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
        _defs = _knobDefs(st, freqs, quad, ch);
        _channels = ch || {};
        if (typeof KnobFocus !== "undefined" && KnobFocus) KnobFocus.bind(root, _defs);
    }

    // Knob defs / channel info of the drawn screen (refreshRear flips the
    // rear defs' `disabled` in place, KnobFocus holds the same objects).
    let _defs = {};
    let _channels = {};

    function _all(root, sel) {
        if (typeof root.querySelectorAll === "function") return Array.from(root.querySelectorAll(sel));
        const one = root.querySelector(sel);
        return one ? [one] : [];
    }

    /** Update the rear section in place after a mode change or a new
     *  channels state (rear matrix available or not). */
    function refreshRear() {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !root || !root.querySelector) return;
        const mode = _rearMode(st);
        for (const m of ["mirror", "ambience"]) {
            for (const b of _all(root, `[data-rear-mode="${m}"]`)) {
                if (b.classList) b.classList.toggle("is-active", m === mode);
                if (typeof b.setAttribute === "function") b.setAttribute("aria-pressed", m === mode ? "true" : "false");
            }
        }
        const off = _rearOff(st, _channels);
        const box = root.querySelector("[data-rear-sliders]");
        if (box && typeof box.setAttribute === "function") box.setAttribute("aria-disabled", off ? "true" : "false");
        for (const t of ["rear_width", "rear_delay"]) {
            // Same dimming as _hRow's disabled row.
            const row = root.querySelector(`[data-knob-row="${t}"]`);
            if (row && row.style) row.style.opacity = off ? ".45" : "";
            for (const attr of ["data-knob-toggle", "data-knob-nudge", "data-knob-input"]) {
                for (const el of _all(root, `[${attr}="${t}"]`)) el.disabled = off;
            }
            if (_defs[t]) _defs[t].disabled = off;
        }
        const hint = root.querySelector("[data-rear-hint]");
        if (hint) hint.textContent = _rearNote(st, _channels);
        if (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.revalidate) KnobFocus.revalidate();
    }

    // Last websocket values acted on (payload audio_channels / audio_rear):
    // each is applied once when it CHANGES, so a payload tick never fights
    // the slider under the finger with a stale copy.
    let _seenChannels = null;
    let _seenRear = null;

    function _showRow(root, target, value, fmt) {
        const v = String(value);
        const input = root.querySelector(`[data-knob-input="${target}"]`);
        if (input && String(input.value) !== v) input.value = v;
        const text = fmt(value);
        for (const attr of ["data-knob-value", "data-knob-big"]) {
            const el = root.querySelector(`[${attr}="${target}"]`);
            if (el && el.textContent !== text) el.textContent = text;
        }
    }

    /** Websocket payload (App → current screen): the rear matrix appearing
     *  or going away (graph start, matrix failure, version probe) and rear
     *  settings changed by another client, both applied in place. Values
     *  were re-validated by web_viewer and are clamped again here. */
    function update(data) {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !data || !root || !root.querySelector) return;
        const raw = data.audio_channels;
        if (raw && typeof raw === "object") {
            const next = {
                active: raw.active === 4 ? 4 : 2,
                quad_failed: raw.quad_failed === true,
                rear_matrix: raw.rear_matrix === true ? true : (raw.rear_matrix === false ? false : null),
                rear_reason: typeof raw.rear_reason === "string" ? raw.rear_reason.slice(0, 32) : "",
            };
            const key = JSON.stringify(next);
            if (key !== _seenChannels) {
                _seenChannels = key;
                const cur = (st.channels && typeof st.channels === "object") ? st.channels : {};
                st.channels = Object.assign({}, cur, next);
                if ((cur.active === 4) !== (next.active === 4) || (cur.quad_failed === true) !== next.quad_failed) {
                    // Stereo <-> quad: the fader and the whole rear section
                    // change — redraw (the knob focus survives it).
                    AudioSettings._rerender();
                    return;
                }
                _channels = st.channels;
                refreshRear();
            }
        }
        const r = data.audio_rear;
        if (r && typeof r === "object") {
            const mode = r.mode === "ambience" ? "ambience" : "mirror";
            const width = _int(r.width, 0, 100, REAR_WIDTH_DFLT);
            const delay = _int(r.delay_ms, 0, 30, REAR_DELAY_DFLT);
            const key = `${mode}|${width}|${delay}`;
            if (key !== _seenRear) {
                _seenRear = key;
                const cur = (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.current)
                    ? KnobFocus.current() : null;
                const driven = cur ? cur.target : null;
                // The slider the knob drives here keeps the local value (its
                // own commit follows); everything else takes the new one.
                if (driven !== "rear_width") {
                    st.rear_width = width;
                    _showRow(root, "rear_width", width, _pct);
                }
                if (driven !== "rear_delay") {
                    st.rear_delay_ms = delay;
                    _showRow(root, "rear_delay", delay, _ms);
                }
                if (st.rear_mode !== mode) {
                    st.rear_mode = mode;
                    refreshRear();
                }
            }
        }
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
        const cur = _currentStep(st);
        for (const n of AudioSettings.volumeSteps(st)) {
            const b = root.querySelector(`[data-volume-step="${n}"]`);
            if (!b) continue;
            if (b.classList) b.classList.toggle("is-active", n === cur);
            if (typeof b.setAttribute === "function") b.setAttribute("aria-pressed", n === cur ? "true" : "false");
        }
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

    return { render, update, unmount, refreshPresets, refreshStartup, refreshRear };
})();

App.registerScreen("audio", AudioScreen);
