/**
 * Audio / EQ Settings Screen — laid out for the 10.1" 1540x720 main screen,
 * with a COMPACT variant for the 7" 1024x600 one (window narrower than
 * COMPACT_W, see _compact()): a narrower rail, and the cards that sit side
 * by side on 1540 px stacked (Korektor: the bands above bass / middle /
 * treble; Scena: fader card above DTA; Głośność: two columns, the source
 * card under both), shorter EQ sliders. The same code serves both screens
 * (src/core/display_profile.py detects which one BCM runs on); the
 * layout follows the real window size at render time.
 *
 * The 720 px height is the constraint, so the screen is split into TABS
 * (a vertical rail on the left, where the 1540 px width is plentiful):
 *
 *   Korektor   EQ presets as large chips (the JVC set: Płasko, Jazda 1-3,
 *              Hard rock … Użytkownika), the 10-band EQ (vertical sliders)
 *              and EASY EQ bass / middle / treble (horizontal sliders);
 *   Efekty     Loudness, bass boost, volume-linked EQ, sound response,
 *              sound lift, space enhance — segmented selectors with a one
 *              line explanation each, plus what the effects do right now;
 *   Scena      fader / balance, the rear (Lustro / Przestrzeń + width +
 *              delay, quad only) and the time alignment (DTA): listening
 *              position, per-speaker distance (cm) and level (dB) next to
 *              a top-view diagram of the four door speakers and the
 *              A-pillar tweeters, "Przywróć preset 156" with confirmation;
 *   Zwrotnica  high-pass filter front / rear: frequency and slope;
 *   Głośność   volume at start (mode, value, cap), the VOL+/VOL- step,
 *              the output mode (JVC (AUX) / wzmacniacz TDA, with a
 *              confirmation — the EQ restarts) and the limiter selector,
 *              the volume adjust of each source (the playing one marked)
 *              and the reboot button.
 *
 * Output mode (GET /api/audio/eq "output_mode", docs § 14.4): in "jvc_aux"
 * the JVC head unit behind the AUX input has the fader and plays one L/R
 * line on front and rear, so the fader, the time alignment and the rear
 * high-pass are shown (values kept for TDA) but disabled, each with a note;
 * the graph is stereo (no rear section). A switch posts /api/audio/
 * output_mode through the write queue and reloads the whole state.
 *
 * The rail also carries the automatic preamp value ("Preamp (auto): −3,5
 * dB" — the anti-clipping attenuation, read-only, from GET /api/audio/dsp
 * status; re-read after changes and volume changes; with a short on-screen
 * explanation, no tooltip), the output mode and the peak limiter's state
 * (read-only lines) and the error line — all visible on every tab.
 * When the effect stages are not in the running graph (audio.dsp_enabled
 * false, or the last-resort fallback) the rail says "Preamp: brak", the
 * "effects now" line is empty, and every tab with DSP controls (Efekty,
 * Scena, Zwrotnica, Głośność) shows why its settings are saved but not
 * heard. All panels are drawn once;
 * switching a tab only flips display (no re-render), and the selected tab
 * is kept in memory (AudioSettings._tab) across redraws and visits.
 *
 * Height at 1540x720 (measured in Chromium, tests/js/
 * audio_layout_browser_smoke.js, ui_scale 1.0 and 1.4; at 1024x600 the
 * same checks run on the compact layout, where a long tab scrolls — the
 * rail is sticky, the nav-bar padding lets the last control scroll above
 * it): the content area
 * starts under the app bar; the nav bar overlay (auto-hidden, swiped in)
 * covers its bottom. At ui_scale 1.0 every tab fits above the nav bar
 * without scrolling; at larger scales the app bar / nav bar and the
 * minimum button size grow (rem-based) and a tab may need a scroll — the
 * content area carries a bottom padding of the nav bar's height so the
 * last control can always be scrolled above it, and the rail is sticky.
 *
 * Every continuous slider is a "knob row" (components/knob_focus.js): a tap
 * on its name or value pill hands the panel knob to it (no value jump) —
 * without the knob panel (src/core/knob_panel.py; the 7" car has none yet)
 * the steering wheel VOL+/VOL- move it, and the hint under Barwa says so; a
 * drag or the +/- buttons move it and focus it too. Values carry their unit
 * (dB, %, ms, cm, P/T/L for fader and balance). Changes are shown in place
 * and committed debounced — EQ / tones / fader / rear / startup through
 * POST /api/audio/eq, the JVC-style settings through POST /api/audio/dsp —
 * with no full re-render per change. Only a preset (all bands change)
 * redraws the screen, and a knob focus survives that. Every change is
 * optimistic: a rejected or lost POST puts the old value back — discrete
 * settings their previous value, continuous ones the last value the
 * backend confirmed (AudioSettings._confirmed), in the pill, the slider and
 * the knob. "Applied but not saved" (persisted:false) stays in the rail
 * until that endpoint saves again. Leaving the screen (unmount) commits and
 * gives the knob back, and drops the cached state: the next visit loads it
 * fresh.
 *
 * All writes go through ONE queue (_chain), whatever the endpoint: a
 * flushed knob commit and a preset tapped right after it reach the
 * threaded backend in that order, and a reload sees every earlier write
 * (a reload asked for while one runs makes that one read again).
 *
 * Security: every server value is validated and clamped here again (the
 * discrete choices against the client's own whitelists, AudioSettings.DSP,
 * which mirror src/audio/dsp.py); every text goes through _esc or
 * textContent; attribute values come from those whitelists only.
 *
 * Inline styles + css/themes.css (.audio-*, .knob-*) only: the Tailwind
 * sheet is prebuilt. No inline event handlers: delegated listeners on the
 * screen element read whitelisted data-* attributes.
 */

const AudioSettings = {
    _state: null,
    _loading: false,
    // The load in flight (callers share it) and "a write landed while it
    // ran — read again before resolving" (see load()).
    _loadP: null,
    _reloadAgain: false,
    // The output mode last loaded from the backend, or the one a payload
    // reload was started for (see AudioScreen.update): a payload naming
    // another mode reloads once — never a reload per tick while a reload
    // keeps failing, never a remote switch missed after a local one.
    _seenMode: null,
    // Last failed change (shown in the rail until the next success).
    _error: "",
    // "Applied but not saved" (persisted:false) — kept apart from _error:
    // an unrelated successful change must not hide it. Cleared only by a
    // persisted:true answer of the same endpoint (_persistUrl).
    _persistWarn: "",
    _persistUrl: "",
    // The values the backend last confirmed for the state on screen
    // (continuous settings): a failed commit puts these back. Taken when a
    // state is drawn (render) and moved on by every successful commit.
    _confirmed: null,
    // Where the screen was last drawn (for redraws without navigateTo,
    // which would unmount and so drop the knob focus).
    _container: null,
    _theme: null,
    // The selected tab: kept in memory across redraws and visits.
    _tab: "eq",
    // Is the knob panel there (App.hasKnobPanel, live data knob_panel)?
    // Only picks the hint text under "Barwa".
    _knobPanel: false,
    TABS: ["eq", "fx", "stage", "xover", "volume"],
    // Debounced re-read of the DSP status (preamp, effects now).
    _statusTimer: null,
    STATUS_MS: 800,
    // True between render() and unmount(): late responses must not arm
    // timers or touch a screen that is gone.
    _mounted: false,
    // Tail of the write queue (see the header); never rejects.
    _chain: Promise.resolve(),

    EQ_URL: "/api/audio/eq",
    DSP_URL: "/api/audio/dsp",
    OUTPUT_URL: "/api/audio/output_mode",
    /** Output modes (audio_state.OUTPUT_MODES) and the limiter's "why not"
     *  words (pipewire_ctrl._limiter_status); everything else is refused. */
    OUTPUT_MODES: ["jvc_aux", "tda"],
    LIMITER_REASONS: ["", "off", "missing_plugin", "failed", "no_dsp"],

    /** Client whitelists of the JVC-style settings (mirror src/audio/dsp.py).
     *  The server's "choices" are intersected with these, never used as
     *  markup. */
    DSP: {
        loudness: [0, 1, 2],
        bass_boost: [0, 1, 2, 3, 4, 5],
        vol_link: [false, true],
        sound_response: [0, 1, 2, 3],
        sound_lift: ["off", "low", "middle", "high"],
        space_enhance: ["off", "small", "medium", "large"],
        hpf_hz: [0, 30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 180, 220, 250],
        hpf_slope: [12, 24],
        dta_position: ["off", "driver", "passenger", "front_all"],
        speakers: ["fl", "fr", "rl", "rr"],
        sources: ["android_auto", "bluetooth", "fm_radio"],
        dist: [0, 610],
        gain: [-8, 0],
        adjust: [-15, 6],
        // The listening positions that carry a distance / level table.
        tables: ["driver", "passenger", "front_all"],
        // Peak limiter (audio_state.LIMITER_MODES).
        limiter: ["auto", "off"],
    },
    /** Discrete settings: key -> the DSP list it is checked against. */
    DISCRETE: {
        loudness: "loudness", bass_boost: "bass_boost", vol_link: "vol_link",
        sound_response: "sound_response", sound_lift: "sound_lift",
        space_enhance: "space_enhance", hpf_front_hz: "hpf_hz",
        hpf_front_slope: "hpf_slope", hpf_rear_hz: "hpf_hz",
        hpf_rear_slope: "hpf_slope", dta_position: "dta_position",
        limiter: "limiter",
    },
    /** rear_reason / dsp reason words the screen knows. */
    REASONS: ["", "disabled", "dsp_failed"],
    SPEED_OF_SOUND: 343,
    // Buffer of the DTA delay nodes (dsp.DTA_DELAY_NODE_MAX_S), ms.
    DTA_MAX_DELAY_MS: 20,
    // Centre frequencies of the effect filters (dsp.FX_LOW_FREQ_HZ /
    // FX_MID_FREQ_HZ / FX_HIGH_FREQ_HZ), for the "effects now" line.
    FX_FREQS: { low: 80, mid: 2500, high: 8000 },
    // Preset chips when the API sends no list (an old / partial reply):
    // the backend's JVC order + custom (pipewire_ctrl.EQ_PRESETS without
    // the legacy names).
    PRESET_FALLBACK: ["flat", "drive_1", "drive_2", "drive_3", "hard_rock", "hip_hop", "jazz", "pop", "rnb", "classical", "custom"],
    // Continuous /api/audio/eq settings: state key -> knob target.
    NUM_TARGETS: {
        bass: "bass", treble: "treble", mid: "mid", fader: "fader", balance: "balance",
        rear_width: "rear_width", rear_delay_ms: "rear_delay",
        startup_volume: "startup_volume", startup_volume_max: "startup_volume_max",
    },

    /** Load the state (behind every queued write). A call while a load is
     *  in flight shares it and marks it dirty: the running load reads once
     *  more after the writes queued meanwhile, so the last caller never
     *  sees a state older than its own write (two presets tapped quickly
     *  end on the second one). */
    load() {
        if (AudioSettings._loadP) {
            AudioSettings._reloadAgain = true;
            return AudioSettings._loadP;
        }
        AudioSettings._loading = true;
        AudioSettings._loadP = (async () => {
            try {
                do {
                    AudioSettings._reloadAgain = false;
                    try {
                        // Never read past a write still in the queue.
                        await AudioSettings._chain;
                        const res = await fetch(AudioSettings.EQ_URL);
                        const st = await res.json();
                        if (st && typeof st === "object" && !Array.isArray(st)) {
                            st.output_mode = AudioSettings.validOutputMode(st.output_mode);
                            st.dsp = await AudioSettings._fetchDsp();
                            AudioSettings._state = st;
                            AudioSettings._seenMode = st.output_mode.mode;
                        }
                    } catch (e) {
                        console.error("[Audio] Load failed:", e);
                    }
                } while (AudioSettings._reloadAgain);
            } finally {
                AudioSettings._loading = false;
                AudioSettings._loadP = null;
            }
        })();
        return AudioSettings._loadP;
    },

    /** Remember what `st` shows as the backend-confirmed values. */
    snapshot(st) {
        if (!st || typeof st !== "object") { AudioSettings._confirmed = null; return; }
        const eq = {};
        for (const k of Object.keys(AudioSettings.NUM_TARGETS)) eq[k] = st[k];
        eq.gains = Array.isArray(st.gains) ? st.gains.slice() : null;
        eq.custom_gains = Array.isArray(st.custom_gains) ? st.custom_gains.slice() : null;
        eq.preset = st.preset;
        AudioSettings._confirmed = { st, eq, dsp: AudioSettings._dspCopy(st.dsp) };
    },

    /** A deep copy of the continuous DSP settings (validated numbers). */
    _dspCopy(dsp) {
        if (!dsp) return null;
        return {
            dta_distances: JSON.parse(JSON.stringify(dsp.dta_distances)),
            dta_gains: JSON.parse(JSON.stringify(dsp.dta_gains)),
            volume_adjust: Object.assign({}, dsp.volume_adjust),
        };
    },

    /** The confirmed values of `st` (null when another state is shown). */
    _confirmedOf(st) {
        const c = AudioSettings._confirmed;
        return c && st && c.st === st ? c : null;
    },

    /** GET /api/audio/dsp, validated; null when unavailable (old backend). */
    async _fetchDsp() {
        try {
            const res = await fetch(AudioSettings.DSP_URL);
            if (!res || !res.ok) return null;
            return AudioSettings.validDsp(await res.json());
        } catch (e) {
            console.warn("[Audio] DSP settings unavailable:", e);
            return null;
        }
    },

    _t(k, d) { return (typeof App !== "undefined" && App && App.t) ? App.t(k, d) : d; },

    // ── validation (pure, tests/js/audio_screen_smoke.js) ─────────────

    _clampInt(raw, lo, hi, dflt) {
        if (typeof raw !== "number" || !Number.isFinite(raw)) return dflt;
        return Math.max(lo, Math.min(hi, Math.round(raw)));
    },

    /** `raw` if it is one of `list` (exact, typed), else `dflt`. */
    _choice(raw, list, dflt) {
        return list.indexOf(raw) !== -1 ? raw : dflt;
    },

    /** A full {position: {speaker: n}} table, clamped, garbage -> dflt. */
    _table(raw, lo, hi, dflt) {
        const D = AudioSettings.DSP;
        const src = raw && typeof raw === "object" ? raw : {};
        const out = {};
        for (const pos of D.tables) {
            const row = src[pos] && typeof src[pos] === "object" ? src[pos] : {};
            out[pos] = {};
            for (const sp of D.speakers) out[pos][sp] = AudioSettings._clampInt(row[sp], lo, hi, dflt);
        }
        return out;
    },

    /** GET /api/audio/eq "output_mode", re-validated. Missing / garbage =
     *  the legacy TDA layout with everything in BCM (fader, DTA on). */
    validOutputMode(raw) {
        const r = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
        const mode = AudioSettings._choice(r.mode, AudioSettings.OUTPUT_MODES, "tda");
        return {
            mode,
            modes: AudioSettings.OUTPUT_MODES.slice(),
            fader: r.fader !== false,
            dta: r.dta !== false,
            channels: r.channels === 4 ? 4 : (r.channels === 2 ? 2 : (mode === "jvc_aux" ? 2 : 4)),
            volume_cap: AudioSettings._clampInt(r.volume_cap, 0, 100, 25),
        };
    },

    /** The limiter part of the DSP status, re-validated; null when absent
     *  (an older backend: no limiter line). */
    validLimiter(raw) {
        if (!raw || typeof raw !== "object") return null;
        return {
            mode: AudioSettings._choice(raw.mode, AudioSettings.DSP.limiter, "off"),
            available: raw.available === true,
            active: raw.active === true,
            reason: AudioSettings._choice(raw.reason, AudioSettings.LIMITER_REASONS, "off"),
        };
    },

    /** The DSP status (computed values), re-validated; null when absent. */
    validStatus(raw) {
        if (!raw || typeof raw !== "object") return null;
        const num = (v, lo, hi) => AudioSettings._clampFloat(v, lo, hi, 0);
        const fx = raw.effects_db && typeof raw.effects_db === "object" ? raw.effects_db : {};
        return {
            enabled: raw.enabled !== false,
            active: raw.active !== false,
            reason: AudioSettings._choice(raw.reason, AudioSettings.REASONS, ""),
            space_available: raw.space_available === false ? false : (raw.space_available === true ? true : null),
            effects_db: { low: num(fx.low, -30, 30), mid: num(fx.mid, -30, 30), high: num(fx.high, -30, 30) },
            headroom_db: num(raw.headroom_db, 0, 60),
            attenuation_db: num(raw.attenuation_db, 0, 60),
            // The output profile's fixed EQ reserve (part of attenuation_db).
            reserve_db: num(raw.reserve_db, 0, 12),
            // Streams playing straight into the card (the EQ cannot reach
            // them): plain short labels only, at most 8 — shown as text.
            eq_bypass: Array.isArray(raw.eq_bypass)
                ? raw.eq_bypass.filter(n => typeof n === "string" && /^[A-Za-z0-9 _.:@()+-]{1,48}$/.test(n)).slice(0, 8)
                : [],
            source: AudioSettings._choice(raw.source, AudioSettings.DSP.sources, null),
            call_active: raw.call_active === true,
            limiter: AudioSettings.validLimiter(raw.limiter),
        };
    },

    _clampFloat(raw, lo, hi, dflt) {
        if (typeof raw !== "number" || !Number.isFinite(raw)) return dflt;
        return Math.max(lo, Math.min(hi, raw));
    },

    /** GET /api/audio/dsp body -> the settings the screen uses (the same
     *  repair as audio_state.load_dsp_settings: unknown -> neutral). */
    validDsp(raw) {
        const D = AudioSettings.DSP;
        const r = raw && typeof raw === "object" ? raw : {};
        const c = AudioSettings._choice;
        const adj = r.volume_adjust && typeof r.volume_adjust === "object" ? r.volume_adjust : {};
        const volumeAdjust = {};
        for (const s of D.sources) volumeAdjust[s] = AudioSettings._clampInt(adj[s], D.adjust[0], D.adjust[1], 0);
        const choices = r.choices && typeof r.choices === "object" ? r.choices : {};
        return {
            loudness: c(r.loudness, D.loudness, 0),
            bass_boost: c(r.bass_boost, D.bass_boost, 0),
            vol_link: r.vol_link === true,
            sound_response: c(r.sound_response, D.sound_response, 0),
            sound_lift: c(r.sound_lift, D.sound_lift, "off"),
            space_enhance: c(r.space_enhance, D.space_enhance, "off"),
            hpf_front_hz: c(r.hpf_front_hz, D.hpf_hz, 0),
            hpf_front_slope: c(r.hpf_front_slope, D.hpf_slope, 12),
            hpf_rear_hz: c(r.hpf_rear_hz, D.hpf_hz, 0),
            hpf_rear_slope: c(r.hpf_rear_slope, D.hpf_slope, 12),
            dta_position: c(r.dta_position, D.dta_position, "off"),
            limiter: c(r.limiter, D.limiter, "off"),
            dta_distances: AudioSettings._table(r.dta_distances, D.dist[0], D.dist[1], 0),
            dta_gains: AudioSettings._table(r.dta_gains, D.gain[0], D.gain[1], 0),
            volume_adjust: volumeAdjust,
            // The active output mode's fixed EQ reserve (whole dB) and its
            // top (dsp.EQ_RESERVE_MAX_DB; 12 without a server value).
            eq_headroom_max: AudioSettings._clampInt(r.eq_headroom_max, 0, 12, 12),
            eq_headroom_db: AudioSettings._clampInt(r.eq_headroom_db, 0,
                AudioSettings._clampInt(r.eq_headroom_max, 0, 12, 12), 0),
            status: AudioSettings.validStatus(r.status),
            // Server lists (filtered through the whitelists in options()).
            choices: {
                hpf_hz: Array.isArray(choices.hpf_hz) ? choices.hpf_hz.slice(0, 32) : null,
                hpf_slope: Array.isArray(choices.hpf_slope) ? choices.hpf_slope.slice(0, 8) : null,
            },
        };
    },

    /** The values a discrete setting offers: the client whitelist, narrowed
     *  to what the server lists (when it lists anything valid). */
    options(key) {
        const list = AudioSettings.DSP[AudioSettings.DISCRETE[key]] || [];
        const st = AudioSettings._state;
        const server = st && st.dsp && st.dsp.choices ? st.dsp.choices[AudioSettings.DISCRETE[key]] : null;
        if (!Array.isArray(server)) return list.slice();
        const out = list.filter(v => server.indexOf(v) !== -1);
        return out.length ? out : list.slice();
    },

    /** A data-* string back to its typed whitelisted value, or undefined. */
    parseChoice(key, text) {
        if (!Object.prototype.hasOwnProperty.call(AudioSettings.DISCRETE, key)) return undefined;
        const list = AudioSettings.DSP[AudioSettings.DISCRETE[key]];
        for (const v of list) if (String(v) === text) return v;
        return undefined;
    },

    /** Delay (ms) of each speaker for a distance row: the farthest gets 0,
     *  every other one waits for it — (max - own) / 343 m/s, as
     *  dsp.dta_delays_s; capped at the delay buffer. */
    dtaDelaysMs(row) {
        const D = AudioSettings.DSP;
        const d = {};
        for (const sp of D.speakers) d[sp] = AudioSettings._clampInt(row && row[sp], D.dist[0], D.dist[1], 0);
        const far = Math.max(...D.speakers.map(sp => d[sp]));
        const out = {};
        for (const sp of D.speakers) {
            out[sp] = Math.min(AudioSettings.DTA_MAX_DELAY_MS, (far - d[sp]) / 100 / AudioSettings.SPEED_OF_SOUND * 1000);
        }
        return out;
    },

    /** The table a DTA row edits: the selected position's, or (DTA off,
     *  rows disabled) the driver's — shown dimmed. */
    dtaTablePos(dsp) {
        const p = dsp ? dsp.dta_position : "off";
        return AudioSettings.DSP.tables.indexOf(p) !== -1 ? p : "driver";
    },

    // ── requests ──────────────────────────────────────────────────────

    /** Queue a POST behind every earlier one (in order). `url` is one of
     *  EQ_URL / DSP_URL / OUTPUT_URL (anything else means EQ_URL). Resolves
     *  to true on success, like _doRequest. */
    _request(data, url) {
        const known = [AudioSettings.DSP_URL, AudioSettings.OUTPUT_URL];
        const target = known.indexOf(url) !== -1 ? url : AudioSettings.EQ_URL;
        const p = AudioSettings._chain.then(() => AudioSettings._doRequest(data, target));
        AudioSettings._chain = p.catch(() => {});
        return p;
    },

    /** POST now; sets/clears _error. Returns true on success. */
    async _doRequest(data, url) {
        const fail = AudioSettings._t("audio_save_failed", "Nie udało się zmienić ustawień dźwięku");
        try {
            const res = await fetch(url || AudioSettings.EQ_URL, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(data),
            });
            const j = await res.json().catch(() => ({}));
            // 400 {fields:[...]} / 503, or 200 {ok:false} (the controller
            // refused it): say so instead of letting the control silently
            // snap back to the old value.
            if (!res.ok || (j && j.ok === false)) {
                AudioSettings._error = fail;
                console.warn("[Audio]", res.status, j && j.error);
                return false;
            }
            AudioSettings._error = "";
            // 200 {persisted:false}: applied live, but saving config/local.yaml
            // failed — the change would silently revert at the next power cut
            // (every engine-off). Say so (kept until that endpoint saves
            // again); still a success for the caller.
            if (j && j.persisted === false) {
                AudioSettings._persistWarn = AudioSettings._t("audio_not_persisted", "Zmiana działa, ale nie zapisała się — wróci po wyłączeniu silnika");
                AudioSettings._persistUrl = url || AudioSettings.EQ_URL;
            } else if (j && j.persisted === true && (url || AudioSettings.EQ_URL) === AudioSettings._persistUrl) {
                AudioSettings._persistWarn = "";
                AudioSettings._persistUrl = "";
            }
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

    /** POST without a redraw (slider commits); only the error line is
     *  refreshed in place, and the preamp value a moment later. */
    async _postQuiet(data, url) {
        const ok = await AudioSettings._request(data, url);
        AudioSettings._showError();
        if (ok) AudioSettings._scheduleStatus();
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

    /** The rail's message: a failure first, else the "not saved" warning. */
    message() {
        return AudioSettings._error || AudioSettings._persistWarn;
    },

    _showError() {
        const root = AudioSettings._root();
        const el = root && root.querySelector ? root.querySelector("[data-audio-error]") : null;
        if (!el) return;
        const msg = AudioSettings.message();
        el.textContent = msg;
        el.style.display = msg ? "block" : "none";
    },

    // ── DSP status (preamp, effects now) ──────────────────────────────

    /** Re-read the status a moment after the last change (the preamp
     *  follows the settings and the volume). One timer at a time. */
    _scheduleStatus() {
        if (!AudioSettings._mounted || !AudioSettings._state || !AudioSettings._state.dsp) return;
        clearTimeout(AudioSettings._statusTimer);
        AudioSettings._statusTimer = setTimeout(() => {
            AudioSettings._statusTimer = null;
            AudioSettings.refreshStatus();
        }, AudioSettings.STATUS_MS);
    },

    /** GET /api/audio/dsp (behind the write queue) and update the status
     *  parts in place; the settings themselves stay as the screen has them
     *  (a knob may be mid-change). */
    async refreshStatus() {
        const st = AudioSettings._state;
        if (!st || !st.dsp) return;
        await AudioSettings._chain;
        const fresh = await AudioSettings._fetchDsp();
        if (!fresh || AudioSettings._state !== st || !AudioSettings._mounted) return;
        st.dsp.status = fresh.status;
        AudioScreen.refreshStatus();
    },

    // ── changes: EQ / tones / fader / rear / startup (/api/audio/eq) ───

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

    async _commitGains() {
        const st = AudioSettings._state;
        if (!st) return;
        // set_custom_gains switches the preset to "custom".
        const sent = [...st.gains];
        st.preset = "custom";
        st.custom_gains = [...sent];
        AudioScreen.refreshPresets();
        const ok = await AudioSettings._postQuiet({ gains: sent });
        const c = AudioSettings._confirmedOf(st);
        if (c && ok) {
            Object.assign(c.eq, { gains: [...sent], custom_gains: [...sent], preset: "custom" });
        } else if (c && !ok && AudioSettings._state === st && Array.isArray(st.gains)
                   && st.gains.join() === sent.join()) {
            // Rejected: the curve (and preset) the backend still plays.
            st.gains = c.eq.gains ? [...c.eq.gains] : [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
            st.custom_gains = c.eq.custom_gains ? [...c.eq.custom_gains] : st.custom_gains;
            st.preset = c.eq.preset;
            AudioScreen.refreshPresets();
            for (let i = 0; i < 10; i++) AudioScreen.showTarget(`eq${i}`);
        }
        return ok;
    },

    /** A continuous /api/audio/eq value: shown at once, a rejected or lost
     *  POST puts the last confirmed value back (the pill, the slider and
     *  the knob), unless a newer value was set meanwhile. */
    async _setNum(key, val, lo, hi) {
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        const n = Math.max(lo, Math.min(hi, v));
        const st = AudioSettings._state;
        if (st) st[key] = n;
        const ok = await AudioSettings._postQuiet({ [key]: n });
        const c = AudioSettings._confirmedOf(st);
        if (c && ok) c.eq[key] = n;
        else if (c && !ok && AudioSettings._state === st && st[key] === n) {
            st[key] = c.eq[key];
            AudioScreen.showTarget(AudioSettings.NUM_TARGETS[key] || key);
        }
        return ok;
    },
    setBass(val) { return AudioSettings._setNum("bass", val, -12, 12); },
    setTreble(val) { return AudioSettings._setNum("treble", val, -12, 12); },
    // EASY EQ middle: JVC steps -9..+9 (dsp.MID_MIN / MID_MAX).
    setMid(val) { return AudioSettings._setNum("mid", val, -9, 9); },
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

    // ── changes: JVC-style settings (/api/audio/dsp) ──────────────────

    /** A discrete setting (segmented buttons). Optimistic: shown at once,
     *  a rejected or lost POST puts the previous value back. */
    async setChoice(key, value) {
        const st = AudioSettings._state;
        if (!st || !st.dsp || !Object.prototype.hasOwnProperty.call(AudioSettings.DISCRETE, key)) return;
        if (AudioSettings.options(key).indexOf(value) === -1) return;
        const prev = st.dsp[key];
        if (prev === value) return true;
        st.dsp[key] = value;
        AudioScreen.refreshDsp();
        const ok = await AudioSettings._postQuiet({ [key]: value }, AudioSettings.DSP_URL);
        if (!ok && AudioSettings._state === st && st.dsp[key] === value) {
            st.dsp[key] = prev;
            AudioScreen.refreshDsp();
        }
        return ok;
    },

    /** One DTA distance / level of the selected listening position. */
    setDta(kind, sp, val) {
        const st = AudioSettings._state;
        const D = AudioSettings.DSP;
        if (!st || !st.dsp || (kind !== "dist" && kind !== "gain") || D.speakers.indexOf(sp) === -1) return;
        const pos = st.dsp.dta_position;
        if (D.tables.indexOf(pos) === -1) return;          // DTA off: nothing to edit
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        const range = kind === "dist" ? D.dist : D.gain;
        const n = Math.max(range[0], Math.min(range[1], v));
        const key = kind === "dist" ? "dta_distances" : "dta_gains";
        const dsp = st.dsp;
        dsp[key][pos][sp] = n;
        return AudioSettings._settleDsp(
            AudioSettings._postQuiet({ [key]: { [pos]: { [sp]: n } } }, AudioSettings.DSP_URL),
            st, dsp, c => c[key][pos], sp, n, `dta_${kind}_${sp}`);
    },

    /** After a continuous DSP commit: on success the confirmed copy moves
     *  on; on failure the confirmed value is put back (when it is still
     *  ours) and its row shown again. `table(x)` picks the {name: value}
     *  object out of st.dsp or of the confirmed copy. */
    async _settleDsp(req, st, dsp, table, name, n, target) {
        const ok = await req;
        const c = AudioSettings._confirmedOf(st);
        if (!c || !c.dsp) return ok;
        if (ok) table(c.dsp)[name] = n;
        else if (AudioSettings._state === st && st.dsp === dsp && table(dsp)[name] === n) {
            table(dsp)[name] = table(c.dsp)[name];
            AudioScreen.showTarget(target);
        }
        return ok;
    },

    /** Volume adjust of one source (dB). */
    setVolumeAdjust(src, val) {
        const st = AudioSettings._state;
        const D = AudioSettings.DSP;
        if (!st || !st.dsp || D.sources.indexOf(src) === -1) return;
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        const n = Math.max(D.adjust[0], Math.min(D.adjust[1], v));
        const dsp = st.dsp;
        dsp.volume_adjust[src] = n;
        return AudioSettings._settleDsp(
            AudioSettings._postQuiet({ volume_adjust: { [src]: n } }, AudioSettings.DSP_URL),
            st, dsp, c => c.volume_adjust, src, n, `vol_adj_${src}`);
    },

    /** "Zapas na korektor" (the active output mode's fixed EQ reserve,
     *  whole dB): optimistic like the other knobs, a rejected POST puts the
     *  confirmed value back; then the status is re-read (the preamp line
     *  and its hint follow the reserve). */
    async setEqReserve(val) {
        const st = AudioSettings._state;
        if (!st || !st.dsp) return;
        const v = parseInt(val, 10);
        if (!Number.isFinite(v)) return;
        const n = Math.max(0, Math.min(st.dsp.eq_headroom_max, v));
        const dsp = st.dsp;
        dsp.eq_headroom_db = n;
        const ok = await AudioSettings._settleDsp(
            AudioSettings._postQuiet({ eq_headroom_db: n }, AudioSettings.DSP_URL),
            st, dsp, c => c, "eq_headroom_db", n, "preamp_reserve");
        AudioSettings.refreshStatus();
        return ok;
    },

    /** DTA RESET ("Przywróć preset 156", after the confirmation): the car
     *  preset's distances and 0 dB for the selected position, then the
     *  settings are re-read and shown in place. */
    async dtaReset() {
        const st = AudioSettings._state;
        if (!st || !st.dsp || AudioSettings.DSP.tables.indexOf(st.dsp.dta_position) === -1) return false;
        const ok = await AudioSettings._postQuiet({ dta_reset: true }, AudioSettings.DSP_URL);
        if (!ok) return false;
        await AudioSettings._chain;
        const fresh = await AudioSettings._fetchDsp();
        if (fresh && AudioSettings._state === st && AudioSettings._mounted) {
            // In place: the knob defs read st.dsp, keep one object.
            Object.assign(st.dsp, fresh);
            const c = AudioSettings._confirmedOf(st);
            if (c) c.dsp = AudioSettings._dspCopy(st.dsp);
            AudioScreen.refreshDsp(true);
        }
        return ok;
    },

    // ── output mode (JVC (AUX) / TDA, /api/audio/output_mode) ─────────

    /** Switch the output mode (after the confirmation). Through the write
     *  queue like every change; the knob is released first (the slider it
     *  drove may not exist in the other layout). On success the cached
     *  state is dropped and everything is loaded and drawn again (channels,
     *  startup values, the HPF front, the DSP status all change); on a
     *  failure the old state stays drawn and the rail says so. */
    async setOutputMode(mode) {
        if (AudioSettings.OUTPUT_MODES.indexOf(mode) === -1) return false;
        const st = AudioSettings._state;
        if (!st) return false;
        if (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.current && KnobFocus.current()) {
            KnobFocus.release("output mode");
        }
        const ok = await AudioSettings._request({ mode }, AudioSettings.OUTPUT_URL);
        if (!ok) {
            AudioSettings._error = AudioSettings._t("output_mode_failed", "Nie udało się przełączyć trybu");
            AudioSettings._showError();
            return false;
        }
        if (AudioSettings._state !== st) return true;   // left / redrawn meanwhile
        await AudioSettings._reload();
        AudioSettings._showModeCard();
        return true;
    },

    /** After a switch the redraw starts at the top of the tab; on the 7"
     *  screen the mode card is below the fold (and the rail's "Wyjście"
     *  line hidden): bring the card with the new mode into view (centred:
     *  clear of the nav bar overlay at the bottom). */
    _showModeCard() {
        const root = AudioSettings._root();
        const card = root && root.querySelector ? root.querySelector("[data-output-mode-card]") : null;
        if (card && typeof card.scrollIntoView === "function") {
            try { card.scrollIntoView({ block: "center" }); } catch (e) { /* cosmetic */ }
        }
    },

    /** Re-read everything (the output mode changed: channel layout, HPF,
     *  startup volume, masks) and redraw. A failed reload keeps the old
     *  state on screen (never a blank one). */
    async _reload() {
        const st = AudioSettings._state;
        if (!st) return;
        AudioSettings._state = null;
        AudioSettings._confirmed = null;
        await AudioSettings.load();
        if (!AudioSettings._state) AudioSettings._state = st;
        AudioSettings._rerender();
    },

    setTab(name) {
        if (AudioSettings.TABS.indexOf(name) === -1) return;
        AudioSettings._tab = name;
        AudioScreen.showTab(name);
    },
};

const AudioScreen = (() => {
    const FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
    const CARD = "background:var(--card-bg);border:1px solid var(--card-border);border-radius:16px;padding:12px 14px;min-width:0";
    const TITLE = "font-size:13px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--text-dim);margin:0 0 6px";
    const HINT = "font-size:12px;margin:4px 0 0;color:var(--text-dim)";
    const D = AudioSettings.DSP;
    // Below this window width the compact (7" 1024x600) layout is used.
    const COMPACT_W = 1280;

    /** The 7" layout? From the real window, not from the config: the
     *  screen BCM runs on is whatever the kiosk window is. */
    function _compact() {
        return typeof window !== "undefined" && Number(window.innerWidth) > 0
            && window.innerWidth < COMPACT_W;
    }

    function _knobHintText() {
        return AudioSettings._knobPanel
            ? _t("knob_hint", "Stuknij nazwę lub wartość, by kręcić nią pokrętłem")
            : _t("knob_hint_swc", "Stuknij nazwę lub wartość, by zmieniać ją przyciskami VOL+/VOL− na kierownicy");
    }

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
    function _db(v) { return `${_fmt(v)} dB`; }
    function _pct(v) { return `${v}%`; }
    function _ms(v) { return `${v} ms`; }
    function _cm(v) { return `${v} cm`; }
    // DTA level: attenuation only (-8..0), shown as it is ("-3 dB", "0 dB").
    function _gainDb(v) { return `${v} dB`; }
    /** One decimal with the language's separator ("3,5" / "3.5"). */
    function _dec(v) { return Number(v).toFixed(1).replace(".", _t("decimal_sep", ",")); }
    // EASY EQ middle: JVC steps, one step = dsp.MID_STEP_DB = 1 dB.
    function _midDb(v) { return _db(v); }
    /** A frequency with its unit and the language's separator
     *  ("80 Hz", "2,5 kHz" / "2.5 kHz", "8 kHz"). */
    function _hz(f) {
        if (f < 1000) return `${f} Hz`;
        return `${String(f / 1000).replace(".", _t("decimal_sep", ","))} kHz`;
    }
    /** Fader like the JVC "R15..F15": P3 (przód) / T3 (tył) / 0. */
    function _fader(v) {
        if (v > 0) return `${_t("fader_front_short", "P")}${v}`;
        if (v < 0) return `${_t("fader_rear_short", "T")}${-v}`;
        return "0";
    }
    /** Balance like the JVC "L15..R15": L3 / P3 (prawo) / 0. */
    function _balance(v) {
        if (v < 0) return `${_t("balance_left_short", "L")}${-v}`;
        if (v > 0) return `${_t("balance_right_short", "P")}${v}`;
        return "0";
    }

    function _freqLabel(f) {
        return f >= 1000 ? `${f / 1000}k` : `${f}`;
    }

    function _quad(st) {
        const ch = (st && st.channels && typeof st.channels === "object") ? st.channels : {};
        return ch.active === 4;
    }

    // ── output mode (JVC (AUX) / TDA) ─────────────────────────────────

    /** The output mode block (validated in load(); a state drawn without
     *  one — an old backend, a test fixture — is the legacy TDA layout). */
    function _outMode(st) {
        return st && st.output_mode && typeof st.output_mode === "object"
            ? st.output_mode : AudioSettings.validOutputMode(null);
    }
    function _jvc(st) { return _outMode(st).mode === "jvc_aux"; }
    /** Fader / time alignment left to the JVC (masked in BCM, values kept). */
    function _faderMasked(st) { return _outMode(st).fader === false; }
    function _dtaMasked(st) { return _outMode(st).dta === false; }
    function _modeLabel(m) {
        return m === "jvc_aux" ? _t("output_mode_jvc_aux", "JVC (AUX)") : _t("output_mode_tda", "Wzmacniacz TDA");
    }
    /** A TDA layout configured as stereo (a legacy config without
     *  audio.output_mode, e.g. the bench one, or a channels tweak): no
     *  "4 kanały … do wzmacniacza" — the screen says stereo everywhere. */
    function _tdaStereo(om) { return om.mode === "tda" && om.channels === 2; }
    function _modeDesc(om) {
        if (om.mode === "jvc_aux") {
            return _t("output_mode_desc_jvc_aux", "Stereo z przedniego gniazda karty do AUX radia JVC; fader, tył i DTA w JVC");
        }
        return _tdaStereo(om)
            ? _t("output_mode_desc_stereo", "Stereo (2 kanały, audio.channels: 2) — fader, tył i DTA działają tylko przy 4 kanałach")
            : _t("output_mode_desc_tda", "4 kanały (przód + tył) prosto do wzmacniacza; fader, tył i DTA w BCM");
    }
    /** The rail line "Wyjście: JVC (AUX)" / "Wyjście: wzmacniacz TDA" (a
     *  capitalised word starts lower-case in the middle of the line; an
     *  acronym such as "JVC" / "TDA amplifier" stays as it is). */
    function _outputLine(st) {
        const om = _outMode(st);
        const label = _tdaStereo(om) ? _t("output_mode_stereo", "stereo (2 kanały)") : _modeLabel(om.mode);
        const mid = /^[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label;
        return `${_t("output_mode_line", "Wyjście")}: ${mid}`;
    }

    // ── pieces ────────────────────────────────────────────────────────

    function _badge(target) {
        return `<span class="knob-badge" data-knob-badge="${target}">
            <span class="material-symbols-outlined" style="font-size:18px;">rotate_right</span>
            ${_esc(_t("knob_badge", "Pokrętło"))}
            <span class="knob-big" data-knob-big="${target}"></span></span>
            <span class="knob-bar" data-knob-bar="${target}"></span>`;
    }

    /** A horizontal knob row (two lines: name + value pill, then − slider +).
     *  `target` is a fixed name from this file. `opts` (optional): fmt(v)
     *  for the value pill (default "+3"), center (false = no centre mark,
     *  for 0..N sliders), dflt (value drawn for a missing / invalid raw
     *  value — the same fallback as the row's knob def, so the first detent
     *  does not jump). The range input always steps by 1: any integer the
     *  API accepts is shown as it is (the knob step lives in the knob def). */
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
                        style="min-width:92px;font-size:21px;font-variant-numeric:tabular-nums;white-space:nowrap">${_esc(fmt(v))}</button>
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

    /** A compact one-line knob row: [name + value] − slider +. The name and
     *  the value share one toggle button (the value is its data-knob-value
     *  span). `opts.tag`: extra markup inside the name (whitelisted). */
    function _cRow(target, label, sub, rawValue, min, max, disabled, opts) {
        const o = opts || {};
        const fmt = typeof o.fmt === "function" ? o.fmt : _fmt;
        const v = _int(rawValue, min, max, Number.isInteger(o.dflt) ? o.dflt : 0);
        const off = disabled === true;
        const dis = off ? " disabled" : "";
        return `<div class="knob-row" data-knob-row="${target}" style="padding:6px 8px;margin-top:8px;display:flex;align-items:center;gap:8px${off ? ";opacity:.45" : ""}${o.rowStyle ? ";" + o.rowStyle : ""}"${o.rowAttr || ""}>
            <button type="button" class="audio-btn" data-knob-toggle="${target}" aria-pressed="false" aria-label="${_esc(label)}"${dis}
                    style="flex:0 0 168px;max-width:168px;justify-content:space-between;gap:6px;padding:0 10px;min-height:52px">
                <span style="display:flex;flex-direction:column;align-items:flex-start;line-height:1.15;min-width:0;text-align:left">
                    <span style="font-size:15px">${_esc(label)}</span>
                    ${sub ? `<span style="font-size:11px;font-weight:600;color:var(--text-dim)">${_esc(sub)}</span>` : ""}
                    ${o.tag || ""}
                </span>
                <span data-knob-value="${target}" style="font-size:19px;font-variant-numeric:tabular-nums;white-space:nowrap">${_esc(fmt(v))}</span>
            </button>
            <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="-1"${dis}
                    aria-label="${_esc(label)} −" style="font-size:24px">−</button>
            <div style="position:relative;flex:1;min-width:56px">
                ${o.center === false ? "" : '<span class="audio-center-mark"></span>'}
                <input type="range" class="audio-range" data-knob-input="${target}"
                       aria-label="${_esc(label)}" min="${min}" max="${max}" step="1" value="${v}"${dis}>
            </div>
            <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="1"${dis}
                    aria-label="${_esc(label)} +" style="font-size:24px">+</button>
            ${_badge(target)}
        </div>`;
    }

    function _eqBand(idx, rawGain, freq) {
        const target = `eq${idx}`;
        const g = _int(rawGain, -12, 12, 0);
        const name = _esc(`EQ ${_freqLabel(freq)}`);
        // The frequency and the value share the top toggle (saves a row of
        // the 720 px height for a taller slider).
        return `<div class="knob-row" data-knob-row="${target}"
                     style="flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;gap:6px;padding:6px 2px">
            <button type="button" class="audio-btn" data-knob-toggle="${target}"
                    aria-pressed="false" aria-label="${name}"
                    style="flex-direction:column;gap:0;min-width:64px;min-height:52px;padding:2px 4px;line-height:1.1">
                <span style="font-size:12px;color:var(--text-dim)">${_esc(_freqLabel(freq))}</span>
                <span data-knob-value="${target}" style="font-size:15px;font-variant-numeric:tabular-nums;white-space:nowrap">${_esc(_db(g))}</span>
            </button>
            <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="1" aria-label="${name} +" style="font-size:22px">+</button>
            <div class="audio-vband">
                <span class="audio-center-mark"></span>
                <input type="range" class="audio-range" data-knob-input="${target}"
                       aria-label="${name}" min="-12" max="12" step="1" value="${g}">
            </div>
            <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="-1" aria-label="${name} −" style="font-size:22px">−</button>
            ${_badge(target)}
        </div>`;
    }

    function _presetBtn(rawName, current) {
        const name = String(rawName).replace(/[^a-z0-9_]/gi, "").slice(0, 32);
        if (!name) return "";
        // Translated name (i18n preset_<name>, e.g. "Jazda 1"), else the key.
        const label = _esc(_t("preset_" + name.toLowerCase(),
            name.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())));
        const on = name === current;
        return `<button type="button" class="audio-btn${on ? " is-active" : ""}" aria-pressed="${on ? "true" : "false"}"
                    data-audio-preset="${name}" style="${_compact()
                        ? "font-size:14px;padding:0 11px;min-height:46px;border-radius:23px"
                        : "font-size:16px;padding:0 16px;min-height:52px;border-radius:26px"};white-space:nowrap">${label}</button>`;
    }

    function _presetsHtml(st) {
        const presets = Array.isArray(st.presets) ? st.presets : AudioSettings.PRESET_FALLBACK;
        return presets.map(p => _presetBtn(p, st.preset)).join("");
    }

    /** Segmented buttons of one discrete setting. `label(v)` gives the text;
     *  `disabled` greys the whole group out. Each button carries
     *  data-dsp-opt="<key>:<value>" (both from the whitelists). */
    function _seg(key, current, label, disabled, cols) {
        const btns = AudioSettings.options(key).map(v => {
            const on = v === current;
            return `<button type="button" class="audio-btn${on ? " is-active" : ""}" data-dsp-opt="${key}:${String(v)}"
                    aria-pressed="${on ? "true" : "false"}"${disabled ? " disabled" : ""}
                    style="font-size:15px;padding:0 6px;min-height:48px;white-space:nowrap">${_esc(label(v))}</button>`;
        }).join("");
        const grid = cols ? `grid-template-columns:repeat(${cols},minmax(0,1fr))`
            : "grid-auto-flow:column;grid-auto-columns:minmax(0,1fr)";
        return `<div role="group" data-dsp-group="${key}" style="display:grid;${grid};gap:6px;margin-top:6px">${btns}</div>`;
    }

    // ── tab "Korektor" ────────────────────────────────────────────────

    function _eqPanel(st, freqs, gains) {
        return `<section style="${CARD};padding:10px 14px">
                <p style="${TITLE}">${_esc(_t("eq_presets", "Presety korektora"))}</p>
                <div data-audio-presets role="group" style="display:flex;flex-wrap:wrap;gap:${_compact() ? 6 : 8}px">${_presetsHtml(st)}</div>
            </section>
            <div style="display:grid;grid-template-columns:${_compact() ? "minmax(0,1fr)" : "minmax(0,1fr) minmax(0,400px)"};gap:14px;align-items:start;margin-top:12px">
                <section style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("eq_10band", "Korektor 10-pasmowy"))}</p>
                    <div style="display:flex;align-items:stretch;gap:4px">
                        ${gains.slice(0, 10).map((g, i) => _eqBand(i, g, _int(freqs[i], 1, 30000, FREQS[i]))).join("")}
                    </div>
                </section>
                <section style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("easy_eq", "Barwa: bas, środek, góra"))}</p>
                    ${_hRow("bass", _t("bass", "Bas"), "", st.bass, -12, 12, false, { fmt: _db })}
                    ${_hRow("mid", _t("mid", "Środek"), _t("mid_sub", "poziom −9…+9"), st.mid, -9, 9, false, { fmt: _midDb })}
                    ${_hRow("treble", _t("treble", "Sopran"), "", st.treble, -12, 12, false, { fmt: _db })}
                    <p style="${HINT};margin-top:8px">
                        <span class="material-symbols-outlined" style="font-size:16px;vertical-align:-3px;">rotate_right</span>
                        <span data-knob-hint>${_esc(_knobHintText())}</span></p>
                </section>
            </div>`;
    }

    // ── tab "Efekty" ──────────────────────────────────────────────────

    const FX_ROWS = [
        ["loudness", "loudness", "Loudness", "loudness_hint",
         "Przy cichym słuchaniu dodaje basu i sopranu, przy głośnym zanika"],
        ["bass_boost", "bass_boost_fx", "Podbicie basu", "bass_boost_hint",
         "Półka 80 Hz, najwyżej +6 dB — więcej to tylko stuki drzwi bez subwoofera"],
        ["vol_link", "vol_link", "Korekcja z głośnością", "vol_link_hint",
         "Bas (i trochę sopranu) rośnie razem z głośnością — maskuje szum drogi"],
        ["sound_response", "sound_response", "Dynamika (punch)", "sound_response_hint",
         "Oddaje uderzenie i bas skompresowanej muzyce (radio, streaming)"],
        ["sound_lift", "sound_lift", "Podniesienie sceny", "sound_lift_hint",
         "Podnosi scenę z drzwi w stronę tweeterów w słupkach A (tylko przód)"],
        ["space_enhance", "space_enhance", "Poszerzenie przodu", "space_enhance_hint",
         "Szersza scena z przodu; wokal i bas zostają w środku"],
    ];

    function _fxLabel(key, v) {
        const off = _t("level_off", "Wył.");
        switch (key) {
        case "loudness": case "sound_response": return v === 0 ? off : String(v);
        case "bass_boost": return v === 0 ? off : `+${v}`;
        case "vol_link": return v ? _t("level_on", "Wł.") : off;
        case "sound_lift": return _t(`level_${v}`, v);
        case "space_enhance": return v === "off" ? off : _t(`space_${v}`, v);
        default: return String(v);
        }
    }

    function _spaceOff(dsp) {
        return !!(dsp && dsp.status && dsp.status.space_available === false);
    }

    function _dspNote(dsp) {
        if (!dsp) return _t("dsp_unavailable", "Ustawienia efektów niedostępne — sprawdź moduł audio");
        const s = dsp.status;
        if (s && s.reason === "disabled") return _t("dsp_reason_disabled", "Efekty wyłączone w konfiguracji (audio.dsp_enabled)");
        if (s && s.reason === "dsp_failed") return _t("dsp_reason_failed", "Efekty nie uruchomiły się — gra sam korektor");
        return "";
    }

    /** True when the effect stages are really in the running graph. */
    function _dspLive(dsp) {
        const s = dsp && dsp.status;
        return !!s && s.active !== false && s.reason === "";
    }

    /** The note above the DSP controls of a tab (data-dsp-note, kept up to
     *  date by refreshStatus): why the settings are saved but not heard. */
    function _dspNoteHtml(dsp, style) {
        const note = _dspNote(dsp);
        return `<p data-dsp-note role="status" style="${HINT};font-size:14px;margin:0 0 8px;color:#f59e0b${style ? ";" + style : ""};display:${note ? "block" : "none"}">${_esc(note)}</p>`;
    }

    /** What the effects add right now — empty when the effect stages are
     *  not in the graph (the computed values would be fiction). */
    function _fxNow(dsp) {
        const s = dsp && dsp.status;
        if (!s || !_dspLive(dsp)) return "";
        const v = n => `${_fmt(Math.round(n))} dB`;
        const F = AudioSettings.FX_FREQS;
        return `${_t("fx_now", "Teraz")}: ${_hz(F.low)} ${v(s.effects_db.low)} · ${_hz(F.mid)} ${v(s.effects_db.mid)} · ${_hz(F.high)} ${v(s.effects_db.high)}`;
    }

    function _fxPanel(st) {
        const dsp = st.dsp;
        const note = _dspNote(dsp);
        if (!dsp) return `<p data-dsp-note style="${HINT};font-size:15px">${_esc(note)}</p>`;
        const block = ([key, lk, ld, hk, hd]) => {
            const disabled = key === "space_enhance" && _spaceOff(dsp);
            const hint = disabled ? _t("space_unavailable", "Poszerzenie wymaga trybu kwadro z PipeWire 1.0 lub nowszym")
                : _t(hk, hd);
            return `<div data-fx="${key}" style="margin-top:12px">
                <p style="font-size:16px;font-weight:800;margin:0;color:var(--text-mid)">${_esc(_t(lk, ld))}</p>
                <p data-fx-hint="${key}" style="${HINT};margin:2px 0 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${_esc(hint)}</p>
                ${_seg(key, dsp[key], v => _fxLabel(key, v), disabled)}
            </div>`;
        };
        return `${_dspNoteHtml(dsp)}
            <div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;align-items:start">
                <section style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("fx_tone", "Barwa i głośność"))}</p>
                    ${FX_ROWS.slice(0, 3).map(block).join("")}
                </section>
                <section style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("fx_stage", "Scena i dynamika"))}</p>
                    ${FX_ROWS.slice(3).map(block).join("")}
                </section>
            </div>
            <p data-fx-now style="${HINT};font-size:13px;margin-top:10px">${_esc(_fxNow(dsp))}</p>`;
    }

    // ── tab "Scena": fader / balance / rear ───────────────────────────

    // Rear width moves 5 % per knob detent / tap (0..100 in 20 steps); the
    // slider itself takes any integer (a value set elsewhere, e.g. 63).
    const REAR_WIDTH_STEP = 5;
    // Fallbacks = audio_state.DEFAULT_REAR_WIDTH / DEFAULT_REAR_DELAY_MS.
    const REAR_WIDTH_DFLT = 60;
    const REAR_DELAY_DFLT = 10;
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
        return `<div data-audio-rear style="margin-top:12px">
                <div style="display:flex;align-items:center;gap:8px">
                    <p style="${TITLE};margin:0;min-width:40px">${_esc(_t("rear_title", "Tył"))}</p>
                    ${modeBtn("mirror", _t("rear_mode_mirror", "Lustro"))}
                    ${modeBtn("ambience", _t("rear_mode_ambience", "Przestrzeń"))}
                </div>
                <p data-rear-hint style="${HINT}">${_esc(_rearNote(st, ch))}</p>
                <div data-rear-sliders aria-disabled="${off ? "true" : "false"}">
                    ${_cRow("rear_width", _t("rear_width", "Szerokość"), "", st.rear_width, 0, 100, off,
                            { fmt: _pct, center: false, dflt: REAR_WIDTH_DFLT })}
                    ${_cRow("rear_delay", _t("rear_delay", "Opóźnienie"), "", st.rear_delay_ms, 0, 30, off,
                            { fmt: _ms, center: false, dflt: REAR_DELAY_DFLT })}
                </div>
            </div>`;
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
        return `<p data-channels style="font-size:15px;font-weight:800;margin:0;color:var(--text-mid)">
                <span class="material-symbols-outlined" style="font-size:20px;vertical-align:-4px;">${quad ? "surround_sound" : "speaker"}</span>
                ${_esc(label)}</p>
            ${note ? `<p style="${HINT}">${_esc(note)}</p>` : ""}`;
    }

    // ── tab "Scena": DTA ──────────────────────────────────────────────

    // Top view of the car (front up), viewBox 160 x 250: the four door
    // speakers, the A-pillar tweeters (same channel as the front doors) and
    // the listener's head at the selected position.
    const CAR_SPK = { fl: [20, 112], fr: [140, 112], rl: [20, 178], rr: [140, 178] };
    const CAR_TWEET = { fl: [36, 62], fr: [124, 62] };
    const CAR_HEAD = { driver: [57, 104], passenger: [103, 104], front_all: [80, 104] };

    function _carSvg(dsp) {
        const pos = dsp ? dsp.dta_position : "off";
        const head = CAR_HEAD[pos] || CAR_HEAD.driver;
        const on = !!CAR_HEAD[pos];
        const line = sp => `<line data-dta-line="${sp}" x1="${head[0]}" y1="${head[1]}" x2="${CAR_SPK[sp][0]}" y2="${CAR_SPK[sp][1]}"
                style="stroke:var(--color-primary);stroke-width:2;stroke-dasharray:4 4;opacity:${on ? ".7" : "0"}"></line>`;
        const spk = sp => `<circle data-dta-spk="${sp}" cx="${CAR_SPK[sp][0]}" cy="${CAR_SPK[sp][1]}" r="9"
                style="fill:var(--color-primary);stroke:var(--card-bg);stroke-width:2"></circle>`;
        const tw = sp => `<line x1="${CAR_TWEET[sp][0]}" y1="${CAR_TWEET[sp][1]}" x2="${CAR_SPK[sp][0]}" y2="${CAR_SPK[sp][1]}"
                style="stroke:var(--text-dim);stroke-width:1;stroke-dasharray:2 3"></line>
                <circle cx="${CAR_TWEET[sp][0]}" cy="${CAR_TWEET[sp][1]}" r="5" style="fill:var(--text-mid)"></circle>`;
        const label = _esc(_t("dta_diagram", "Widok z góry: głośniki w czterech drzwiach, tweetery w słupkach A na kanale przednich drzwi"));
        return `<svg data-dta-car viewBox="0 0 160 250" width="150" height="234" role="img" aria-label="${label}" style="flex:0 0 150px;display:block">
            <title>${label}</title>
            <rect x="18" y="8" width="124" height="234" rx="40" style="fill:var(--card-bg);stroke:var(--text-dim);stroke-width:2"></rect>
            <path d="M38 56 L122 56 L114 80 L46 80 Z" style="fill:none;stroke:var(--text-dim);stroke-width:1.5"></path>
            <rect x="40" y="90" width="34" height="42" rx="8" style="fill:none;stroke:var(--card-border);stroke-width:2"></rect>
            <rect x="86" y="90" width="34" height="42" rx="8" style="fill:none;stroke:var(--card-border);stroke-width:2"></rect>
            <rect x="38" y="160" width="84" height="38" rx="10" style="fill:none;stroke:var(--card-border);stroke-width:2"></rect>
            ${tw("fl")}${tw("fr")}
            ${D.speakers.map(line).join("")}
            ${D.speakers.map(spk).join("")}
            <circle data-dta-head cx="${head[0]}" cy="${head[1]}" r="10"
                    style="fill:var(--text-mid);stroke:var(--color-primary);stroke-width:3;opacity:${on ? "1" : "0"}"></circle>
        </svg>`;
    }

    function _dtaOff(dsp) { return !dsp || D.tables.indexOf(dsp.dta_position) === -1; }
    // cm per knob detent / -+ tap of a DTA distance.
    const DTA_DIST_STEP = 2;

    function _dtaDelayText(ms) {
        return `${_t("dta_delay_short", "opóźn.")} ${_dec(ms)} ms`;
    }

    /** One speaker line: name + computed delay, distance (cm) and level (dB)
     *  as two knob rows (pill between − and +, no slider: the knob and the
     *  buttons are the precise way; the range is 0..610 cm). */
    function _dtaRow(dsp, sp, delays, masked) {
        const pos = AudioSettings.dtaTablePos(dsp);
        // Off, or masked by the output mode (values still shown, dimmed).
        const off = _dtaOff(dsp) || masked === true;
        const dis = off ? " disabled" : "";
        const name = _t(`dta_speaker_${sp}`, sp.toUpperCase());
        const dist = dsp.dta_distances[pos][sp];
        const gain = dsp.dta_gains[pos][sp];
        const knob = (target, label, value, minW) => `<div class="knob-row" data-knob-row="${target}"
                style="display:flex;align-items:center;gap:6px;padding:4px;flex:1;min-width:0">
                <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="-1"${dis}
                        aria-label="${_esc(name)} ${_esc(label)} −" style="font-size:22px">−</button>
                <button type="button" class="audio-btn" data-knob-toggle="${target}" data-knob-value="${target}"
                        aria-pressed="false" aria-label="${_esc(name)} ${_esc(label)}"${dis}
                        style="flex:1;min-width:${minW}px;font-size:18px;font-variant-numeric:tabular-nums;white-space:nowrap">${_esc(value)}</button>
                <button type="button" class="audio-btn" data-knob-nudge="${target}" data-dir="1"${dis}
                        aria-label="${_esc(name)} ${_esc(label)} +" style="font-size:22px">+</button>
                ${_badge(target)}
            </div>`;
        return `<div data-dta-row="${sp}" style="display:flex;align-items:center;gap:8px;margin-top:6px${off ? ";opacity:.45" : ""}">
                <div style="flex:0 0 96px;min-width:0;line-height:1.2">
                    <p style="font-size:14px;font-weight:800;margin:0;color:var(--text-mid)">${_esc(name)}</p>
                    <p data-dta-delay="${sp}" style="font-size:11px;margin:0;color:var(--text-dim);white-space:nowrap">${_esc(_dtaDelayText(delays[sp]))}</p>
                </div>
                ${knob(`dta_dist_${sp}`, _t("dta_distance", "Odległość"), _cm(dist), 76)}
                ${knob(`dta_gain_${sp}`, _t("dta_gain", "Poziom"), _gainDb(gain), 64)}
            </div>`;
    }

    function _dtaNote(dsp, quad) {
        if (_dtaOff(dsp)) return _t("dta_off_hint", "Wyrównanie wyłączone — wybierz miejsce, aby stroić odległości");
        if (!quad) return _t("dta_stereo_hint", "Tylne głośniki grają tylko przy 4 kanałach");
        return _t("dta_hint", "Zmierz taśmą od głowy; mniejsza odległość = większe opóźnienie tego głośnika");
    }

    function _dtaHtml(st) {
        const dsp = st.dsp;
        if (!dsp) return `<p style="${HINT};font-size:15px">${_esc(_dspNote(dsp))}</p>`;
        const delays = AudioSettings.dtaDelaysMs(dsp.dta_distances[AudioSettings.dtaTablePos(dsp)]);
        const posLabel = v => _t(`dta_position_${v}`, v);
        // JVC (AUX) mode: the JVC copies one L/R line to front AND rear, so
        // per-speaker delays cannot be right — everything shown, disabled.
        const masked = _dtaMasked(st);
        const off = _dtaOff(dsp) || masked;
        const hint = masked
            ? `<p data-dta-note role="note" style="${HINT};font-size:13px;color:#f59e0b">${_esc(_t("dta_off_jvc", "Tryb JVC (AUX): wyrównanie czasowe wyłączone — JVC gra jeden kanał L/P na przód i tył"))}</p>`
            : `<p data-dta-hint style="${HINT}">${_esc(_dtaNote(dsp, _quad(st)))}</p>`;
        return `<div data-audio-dta>
                ${_dspNoteHtml(dsp)}
                ${_seg("dta_position", dsp.dta_position, posLabel, masked, 4)}
                ${hint}
                <div style="display:flex;gap:12px;align-items:flex-start;margin-top:4px">
                    ${_carSvg(dsp)}
                    <div style="flex:1;min-width:0">
                        <div style="display:flex;gap:8px;font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;letter-spacing:.06em">
                            <span style="flex:0 0 96px"></span>
                            <span style="flex:1;text-align:center">${_esc(_t("dta_distance", "Odległość"))}</span>
                            <span style="flex:1;text-align:center">${_esc(_t("dta_gain", "Poziom"))}</span>
                        </div>
                        ${D.speakers.map(sp => _dtaRow(dsp, sp, delays, masked)).join("")}
                    </div>
                </div>
                <div style="display:flex;align-items:center;gap:10px;margin-top:10px">
                    <button type="button" class="audio-btn" data-dta-reset${off ? " disabled" : ""}
                            style="font-size:15px;padding:0 14px;gap:6px">
                        <span class="material-symbols-outlined" style="font-size:20px;">restart_alt</span>
                        ${_esc(_t("dta_reset_156", "Przywróć preset 156"))}</button>
                    <span style="font-size:12px;color:var(--text-dim)">${_esc(_t("dta_car", "Typ auta"))}: ${_esc(_t("dta_car_alfa156_sedan", "Alfa Romeo 156 sedan"))}</span>
                </div>
                <div data-dta-confirm role="alertdialog" style="display:none;align-items:center;gap:8px;margin-top:8px;padding:8px 10px;border-radius:12px;border:1px solid var(--color-primary)">
                    <p style="flex:1;font-size:13px;margin:0;color:var(--text-mid)">${_esc(_t("dta_reset_confirm", "Odległości i poziomy tego miejsca wrócą do szacunków dla Alfy 156. Przywrócić?"))}</p>
                    <button type="button" class="audio-btn" data-dta-reset-yes style="font-size:15px;padding:0 12px;background:var(--color-primary);color:#fff;border-color:var(--color-primary)">${_esc(_t("dta_reset_yes", "Przywróć"))}</button>
                    <button type="button" class="audio-btn" data-dta-reset-no style="font-size:15px;padding:0 12px">${_esc(_t("cancel", "Anuluj"))}</button>
                </div>
            </div>`;
    }

    function _stagePanel(st, quad, ch) {
        // JVC (AUX): the fader lives on the JVC (masked in BCM, value kept).
        const masked = _faderMasked(st);
        const faderNote = masked ? _t("fader_in_jvc", "Fader ustaw w JVC") : quad ? "" : (ch.quad_failed === true
            ? _t("quad_failed", "Graf 4-kanałowy nie wstał — gra stereo")
            : _t("fader_needs_quad", "Fader przód/tył działa tylko przy 4 kanałach"));
        const cols = _compact() ? "minmax(0,1fr)" : "minmax(0,470px) minmax(0,1fr)";
        return `<div style="display:grid;grid-template-columns:${cols};gap:14px;align-items:start">
                <section data-audio-channels-card style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("fader", "Fader"))} / ${_esc(_t("balance", "Balans"))}</p>
                    ${_channelsHtml(st)}
                    ${_cRow("fader", _t("fader", "Fader"), _t("fader_axis", "Tył ↔ Przód"), st.fader, -10, 10, !quad || masked, { fmt: _fader })}
                    ${faderNote ? `<p data-fader-note style="${HINT}">${_esc(faderNote)}</p>` : ""}
                    ${_cRow("balance", _t("balance", "Balans"), _t("balance_axis", "Lewo ↔ Prawo"), st.balance, -10, 10, false, { fmt: _balance })}
                    ${quad ? _rearHtml(st, ch) : ""}
                </section>
                <section style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("dta_title", "Wyrównanie czasowe (DTA)"))}</p>
                    ${_dtaHtml(st)}
                </section>
            </div>`;
    }

    // ── tab "Zwrotnica" ───────────────────────────────────────────────

    function _hpfLabel(v) { return v === 0 ? _t("hpf_off", "Wył.") : `${v} Hz`; }
    function _slopeLabel(v) { return `${v} ${_t("hpf_slope_unit", "dB/okt")}`; }

    function _xoverPanel(st, quad) {
        const dsp = st.dsp;
        if (!dsp) return `<p style="${HINT};font-size:15px">${_esc(_dspNote(dsp))}</p>`;
        // JVC (AUX): the card's rear jack is not used — the rear filter is
        // kept for TDA but disabled; the front one gets the JVC trade-off.
        const jvc = _jvc(st);
        const pair = (p, title, note, off) => `<section data-hpf="${p}" style="${CARD}" aria-disabled="${off ? "true" : "false"}">
                <p style="${TITLE}">${_esc(title)}</p>
                ${note ? `<p data-hpf-note="${p}" style="${HINT};margin:0 0 4px">${_esc(note)}</p>` : ""}
                <p style="font-size:14px;font-weight:700;margin:8px 0 0;color:var(--text-mid)">${_esc(_t("hpf_freq", "Częstotliwość"))}</p>
                ${_seg(`hpf_${p}_hz`, dsp[`hpf_${p}_hz`], _hpfLabel, off, 5)}
                <p style="font-size:14px;font-weight:700;margin:12px 0 0;color:var(--text-mid)">${_esc(_t("hpf_slope", "Nachylenie"))}</p>
                ${_seg(`hpf_${p}_slope`, dsp[`hpf_${p}_slope`], _slopeLabel, off || dsp[`hpf_${p}_hz`] === 0, 2)}
            </section>`;
        // The slope only matters with a filter: greyed out at "Wył.".
        return `${_dspNoteHtml(dsp)}
            <p style="${HINT};font-size:14px;margin:0 0 10px">${_esc(_t("xover_hint", "Odcina najniższy bas, którego głośniki w drzwiach bez subwoofera i tak nie zagrają — mniej stuków boczków. W 156: 50–70 Hz, 12 dB/okt."))}</p>
            <div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;align-items:start">
                ${pair("front", _t("hpf_front", "Filtr górnoprzepustowy — przód"),
                       jvc ? _t("hpf_front_jvc_hint", "Wył. = pełne pasmo do JVC (HPF w JVC też Wył.). 40–50 Hz: mniej stuków drzwi i przesteru wzmacniacza JVC przy głośnym graniu") : "", false)}
                ${pair("rear", _t("hpf_rear", "Filtr górnoprzepustowy — tył"),
                       jvc ? _t("hpf_rear_jvc", "Tryb JVC (AUX): brak osobnego wyjścia tylnego — ustawienie zapisane dla TDA")
                           : quad ? "" : _t("hpf_rear_stereo", "Tył gra tylko przy 4 kanałach — ustawienie zostanie zapisane"), jvc)}
            </div>`;
    }

    // ── tab "Głośność" ────────────────────────────────────────────────

    function _startupHtml(st) {
        const mode = st.startup_volume_mode === "last" ? "last" : "default";
        const hint = mode === "last"
            ? _t("startup_hint_last", "Po starcie ostatnia głośność, ale nie więcej niż limit")
            : _t("startup_hint_default", "Po starcie zawsze głośność domyślna");
        const modeBtn = (m, label) => `<button type="button" class="audio-btn${m === mode ? " is-active" : ""}"
                data-startup-mode="${m}" aria-pressed="${m === mode ? "true" : "false"}" style="flex:1;font-size:15px">${_esc(label)}</button>`;
        const capOff = mode !== "last";
        return `<div style="display:flex;gap:8px">
                ${modeBtn("default", _t("startup_mode_default", "Domyślna"))}
                ${modeBtn("last", _t("startup_mode_last", "Ostatnia"))}
            </div>
            ${_hRow("startup_volume", _t("startup_volume_value", "Głośność domyślna"), "", st.startup_volume, 0, 100, false,
                    { fmt: _pct, center: false, dflt: 25 })}
            <div data-startup-cap aria-disabled="${capOff ? "true" : "false"}" style="opacity:${capOff ? ".45" : "1"}">
                ${_hRow("startup_volume_max", _t("startup_volume_cap", "Limit (tryb ostatnia)"), "", st.startup_volume_max, 0, 100, false,
                        { fmt: _pct, center: false, dflt: 45 })}
            </div>
            <p data-startup-hint style="${HINT};margin-top:6px">${_esc(hint)}</p>
            ${_jvc(st) ? `<p data-volume-jvc-hint style="${HINT};margin-top:4px">${_esc(_t("volume_jvc_hint", "JVC ustaw raz (§ 14.4), potem głośność tylko z BCM — zwykle ok. 80 %"))}</p>` : ""}`;
    }

    function _limiterOpt(v) {
        return v === "auto" ? _t("limiter_auto", "Auto") : _t("limiter_off_opt", "Wył.");
    }

    /** "Tryb pracy wyjścia": the two modes (44 px+, aria-pressed), what the
     *  active one does, the confirmation (hidden until a tap on the other
     *  mode: the EQ restarts, a short dropout) and the limiter selector
     *  (/api/audio/dsp, disabled while the effect stages are not live). */
    function _outputModeHtml(st) {
        const om = _outMode(st);
        const btn = m => {
            const on = m === om.mode;
            return `<button type="button" class="audio-btn${on ? " is-active" : ""}" data-output-mode="${m}"
                    aria-pressed="${on ? "true" : "false"}" style="flex:1;min-width:0;font-size:15px;padding:0 8px;min-height:48px;white-space:nowrap">${_esc(_modeLabel(m))}</button>`;
        };
        const dsp = st.dsp;
        const limText = _limiterText(dsp);
        const limiter = dsp ? `<div style="display:flex;align-items:center;gap:8px;margin-top:4px">
                <p style="font-size:14px;font-weight:700;margin:6px 0 0;color:var(--text-mid);flex:0 0 auto">${_esc(_t("limiter", "Limiter"))}</p>
                <div style="flex:1;min-width:0">${_seg("limiter", dsp.limiter, _limiterOpt, !_dspLive(dsp))}</div>
            </div>
            <p data-limiter-status style="${HINT};display:${limText ? "block" : "none"}">${_esc(limText)}</p>
            <p data-eq-bypass-detail role="status" style="${HINT};font-weight:700;color:var(--gauge-warn-text,#f59e0b);overflow-wrap:anywhere;display:${_bypassDetail(dsp) ? "block" : "none"}">${_esc(_bypassDetail(dsp))}</p>` : "";
        // While the confirmation is open it takes the place of the
        // description and the limiter (the card does not grow).
        return `<div role="group" aria-label="${_esc(_t("output_mode_title", "Tryb pracy wyjścia"))}" style="display:flex;gap:8px">
                ${AudioSettings.OUTPUT_MODES.map(btn).join("")}</div>
            <div data-output-mode-body>
                <p data-output-mode-desc style="${HINT}">${_esc(_modeDesc(om))}</p>
                ${limiter}
            </div>
            <div data-output-mode-confirm role="alertdialog" style="display:none;flex-wrap:wrap;align-items:center;gap:8px;margin-top:8px;padding:8px 10px;border-radius:12px;border:1px solid var(--color-primary)">
                <p style="flex:1 1 100%;font-size:13px;margin:0;color:var(--text-mid)">${_esc(_t("output_mode_confirm", "Przełączyć tryb? Dźwięk zniknie na chwilę, głośność nie będzie wyższa niż startowa"))}</p>
                <button type="button" class="audio-btn" data-output-mode-yes style="flex:1;font-size:15px;padding:0 12px;background:var(--color-primary);color:#fff;border-color:var(--color-primary)">${_esc(_t("output_mode_switch", "Przełącz"))}</button>
                <button type="button" class="audio-btn" data-output-mode-no style="flex:1;font-size:15px;padding:0 12px">${_esc(_t("output_mode_cancel", "Anuluj"))}</button>
            </div>`;
    }

    /** "Zapas na korektor" (its own card on the Głośność tab): a fixed
     *  part of the preamp cut kept for the EQ, so a bass boost no longer
     *  turns the rest down (the JVC is turned up by the same dB once).
     *  The hint first, then the knob row, like "Głośność źródła". Off
     *  while the effect stages are not live (there is no preamp then). */
    function _eqReserveHtml(dsp) {
        if (!dsp) return "";
        return `<p style="${HINT};margin:0">${_esc(_t("eq_reserve_hint", "Tyle dB BCM gra ciszej na stałe; o tyle samo podgłośnij JVC. Wtedy podbicie basu do tej wartości nie ścisza reszty."))}</p>` +
            _cRow("preamp_reserve", _t("eq_reserve_short", "Zapas"), _t("eq_reserve_sub", "podbicie bez ściszania"),
                  dsp.eq_headroom_db, 0, dsp.eq_headroom_max, !_dspLive(dsp),
                  { fmt: _reserveDb, center: false, dflt: 0 });
    }

    function _reserveDb(v) {
        return v > 0 ? `${v} dB` : _t("eq_reserve_off", "wył.");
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
        return `<div data-volume-steps role="group" aria-label="${_esc(_t("volume_step", "Krok głośności"))}"
                 style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px">${btns}</div>
            <p style="${HINT};margin-top:6px">${_esc(_t("volume_step_hint", "Tyle % zmienia jeden ząbek pokrętła albo przycisk głośności na kierownicy (suwak na ekranie głównym działa co 1 %)"))}</p>`;
    }

    /** The source whose adjust applies now; none during a call (call
     *  audio gets 0 dB, pipewire_ctrl._source_adjust_db). */
    function _activeSource(st) {
        const status = st && st.dsp && st.dsp.status ? st.dsp.status : null;
        if (!status || status.call_active === true) return null;
        return D.sources.indexOf(status.source) !== -1 ? status.source : null;
    }

    function _sourceStyle(on) {
        return on ? "border:2px solid var(--color-primary);border-radius:14px"
            : "border:2px solid transparent;border-radius:14px";
    }

    function _adjustHtml(st) {
        const dsp = st.dsp;
        if (!dsp) return `<p style="${HINT};font-size:15px">${_esc(_dspNote(dsp))}</p>`;
        const active = _activeSource(st);
        return _dspNoteHtml(dsp, "margin:8px 0 0") + D.sources.map(src => {
            const on = src === active;
            const tag = `<span data-source-tag="${src}" style="font-size:11px;font-weight:800;color:var(--color-primary);display:${on ? "inline" : "none"}">● ${_esc(_t("source_active", "gra teraz"))}</span>`;
            const sub = src === "fm_radio" ? _t("source_fm_reserved", "zarezerwowane — brak tunera") : "";
            return _cRow(`vol_adj_${src}`, _t(`source_${src}`, src), sub, dsp.volume_adjust[src],
                         D.adjust[0], D.adjust[1], false,
                         { fmt: _db, tag, rowStyle: _sourceStyle(on), rowAttr: ` data-source-row="${src}"` });
        }).join("");
    }

    function _volumePanel(st) {
        // The source column is the widest: its one-line rows need room for
        // a usable slider next to the name / value button.
        // Compact (7"): two columns, the source card under both.
        const compact = _compact();
        const cols = compact ? "minmax(0,1fr) minmax(0,1fr)" : "minmax(0,.9fr) minmax(0,.8fr) minmax(0,1.3fr)";
        return `<div style="display:grid;grid-template-columns:${cols};gap:14px;align-items:start">
                <section style="${CARD}">
                    <p style="${TITLE}">${_esc(_t("startup_volume", "Głośność po starcie"))}</p>
                    <div data-audio-startup>${_startupHtml(st)}</div>
                </section>
                <div style="display:flex;flex-direction:column;gap:14px;min-width:0">
                    <section style="${CARD}">
                        <p style="${TITLE}">${_esc(_t("volume_step", "Krok głośności"))}</p>
                        ${_volumeStepHtml(st)}
                    </section>
                    ${st.dsp ? `<section style="${CARD}">
                        <p style="${TITLE}">${_esc(_t("eq_reserve", "Zapas na korektor"))}</p>
                        ${_eqReserveHtml(st.dsp)}
                    </section>` : ""}
                    <button type="button" class="audio-btn" data-audio-reboot style="font-size:14px;gap:6px;padding:0 12px;background:#dc2626;color:#fff;border-color:#dc2626"
                            title="${_esc(_t("system_reboot_desc", "Pełny reboot OS (np. przy braku karty dźwiękowej)"))}">
                        <span class="material-symbols-outlined" style="font-size:18px;">power_settings_new</span>
                        ${_esc(_t("system_reboot", "Restart komputera"))}
                    </button>
                </div>
                ${compact ? "" : `<div style="display:flex;flex-direction:column;gap:14px;min-width:0">`}
                <section style="${CARD}${compact ? ";grid-column:1 / -1" : ""}">
                    <p style="${TITLE}">${_esc(_t("volume_adjust", "Głośność źródła"))}</p>
                    <p style="${HINT};margin:0">${_esc(_t("volume_adjust_hint", "Wyrównuje ciche i głośne źródła; lepiej ściszać — minus nigdy nie przesteruje"))}</p>
                    ${_adjustHtml(st)}
                </section>
                <section data-output-mode-card style="${CARD}${compact ? ";grid-column:1 / -1" : ""}">
                    <p style="${TITLE}">${_esc(_t("output_mode_title", "Tryb pracy wyjścia"))}</p>
                    ${_outputModeHtml(st)}
                </section>
                ${compact ? "" : "</div>"}
            </div>`;
    }

    // ── rail ──────────────────────────────────────────────────────────

    const TAB_META = {
        eq: ["audio_tab_eq", "Korektor", "equalizer"],
        fx: ["audio_tab_fx", "Efekty", "auto_awesome"],
        stage: ["audio_tab_stage", "Scena", "surround_sound"],
        xover: ["audio_tab_xover", "Zwrotnica", "filter_alt"],
        volume: ["audio_tab_volume", "Głośność", "volume_up"],
    };

    /** The rail's preamp line. Without the effect stages in the graph
     *  there is no preamp (the computed value would be fiction): it says
     *  so instead. */
    function _preampText(dsp) {
        const s = dsp && dsp.status;
        if (!s) return "";
        if (!_dspLive(dsp)) return _t("dsp_preamp_off", "Preamp: brak (efekty wyłączone)");
        const att = s.attenuation_db;
        return `${_t("dsp_preamp_auto", "Preamp (auto)")}: ${att > 0 ? "−" + _dec(att) : "0"} dB`;
    }

    /** The short line under the preamp value. With a non-zero preamp the
     *  volume is near the top: the EQ cannot be louder than flat there
     *  without clipping, so its boosts turn into "the rest gets quieter" —
     *  said plainly, so a preset that seems to only lower the level is
     *  not mistaken for a broken EQ. */
    function _preampHint(dsp) {
        const s = dsp && dsp.status;
        // The fixed EQ reserve of the JVC (AUX) profile is NOT "near max":
        // only what the preamp takes away beyond it lowers the rest.
        const reserve = s && s.reserve_db > 0 ? s.reserve_db : 0;
        if (s && s.attenuation_db > reserve + 0.05) {
            return _t("dsp_preamp_hint_active", "blisko max: korektor ścisza resztę");
        }
        if (reserve > 0) return _t("dsp_preamp_hint_reserve", "stały zapas na korektor (tryb JVC)");
        if (_limiterLive(dsp)) return _t("dsp_preamp_hint_limiter", "auto; szczyty łapie limiter");
        return _t("dsp_preamp_hint_short", "auto, chroni przed przesterem");
    }

    /** Music playing straight into the card (the EQ cannot change it):
     *  the stream names, [] = routing OK / not known. */
    function _bypassList(dsp) {
        const list = dsp && dsp.status && dsp.status.eq_bypass;
        return Array.isArray(list) ? list : [];
    }

    /** The rail's warning: ONE short line, label + count ("Korektor
     *  pominięty (2)"). The rail has no room for more (the 7" one not even
     *  for the mode / limiter lines) — the names are on the Głośność card
     *  (_bypassDetail). "" = no warning. */
    function _bypassText(dsp) {
        const n = _bypassList(dsp).length;
        return n ? `${_t("dsp_eq_bypass", "Korektor pominięty")} (${n})` : "";
    }

    /** The Głośność card's line with the stream names (scrolls with the
     *  card, so it may wrap). */
    function _bypassDetail(dsp) {
        const list = _bypassList(dsp);
        return list.length ? `${_t("dsp_eq_bypass", "Korektor pominięty")}: ${list.join(", ")}` : "";
    }

    /** The rail's preamp hint: with the preamp shown and the effect stages
     *  live — but not while the EQ-bypass warning is up: that one takes
     *  its place, so the rail (no room on either screen) never grows. */
    function _hintShown(dsp) {
        return !!_preampText(dsp) && _dspLive(dsp) && !_bypassText(dsp);
    }

    /** The limiter is (to be) in the graph: wanted, plugin found, the
     *  effect stages live. */
    function _limiterLive(dsp) {
        const l = dsp && dsp.status && dsp.status.limiter;
        return !!l && l.reason === "" && _dspLive(dsp);
    }

    /** The rail's limiter line ("" = no line: an older backend). */
    function _limiterText(dsp) {
        const l = dsp && dsp.status && dsp.status.limiter;
        if (!l) return "";
        if (l.reason === "" && !_dspLive(dsp)) return _t("limiter_no_dsp", "Limiter: brak (efekty wyłączone)");
        const texts = {
            "": ["limiter_active", "Limiter: aktywny, sufit −1 dBFS"],
            off: ["limiter_off", "Limiter: wyłączony"],
            missing_plugin: ["limiter_missing", "Limiter: brak wtyczki (swh-plugins)"],
            failed: ["limiter_failed", "Limiter: nie wstał — gra bez niego"],
            no_dsp: ["limiter_no_dsp", "Limiter: brak (efekty wyłączone)"],
        };
        const [k, d] = texts[l.reason] || texts.off;
        return _t(k, d);
    }

    function _railHtml(st, tab) {
        const tabs = AudioSettings.TABS.map(name => {
            const [key, dflt, icon] = TAB_META[name];
            const on = name === tab;
            return `<button type="button" class="audio-btn${on ? " is-active" : ""}" role="tab" data-audio-tab="${name}"
                    aria-selected="${on ? "true" : "false"}" aria-controls="audio-panel-${name}"
                    style="justify-content:flex-start;gap:10px;padding:0 14px;min-height:56px;font-size:17px;width:100%">
                    <span class="material-symbols-outlined" style="font-size:24px;">${icon}</span>${_esc(_t(key, dflt))}</button>`;
        }).join("");
        const pre = _preampText(st.dsp);
        // 7": no room in the rail — the mode is on the Głośność card and the
        // limiter state under its selector there.
        const lim = _compact() ? "" : _limiterText(st.dsp);
        const railW = _compact() ? 150 : 190;
        return `<div data-audio-rail style="flex:0 0 ${railW}px;width:${railW}px;position:sticky;top:0;display:flex;flex-direction:column;gap:8px">
                <div role="tablist" aria-orientation="vertical" aria-label="${_esc(_t("audio_tabs", "Ustawienia dźwięku"))}"
                     style="display:flex;flex-direction:column;gap:8px">${tabs}</div>
                <p data-dsp-preamp title="${_esc(_t("dsp_preamp", "Zapas przed przesterowaniem"))} — ${_esc(_t("dsp_preamp_hint", "Liczone automatycznie z ustawień i głośności — nic nie przesteruje"))}"
                   style="font-size:12px;margin:2px 2px 0;color:var(--text-dim);display:${pre ? "block" : "none"}">${_esc(pre)}</p>
                <p data-dsp-preamp-hint style="font-size:11px;margin:0 2px;color:var(--text-dim);display:${_hintShown(st.dsp) ? "block" : "none"}">${_esc(_preampHint(st.dsp))}</p>
                <p data-output-mode-line style="font-size:11px;margin:0 2px;color:var(--text-dim);display:${_compact() ? "none" : "block"}">${_esc(_outputLine(st))}</p>
                <p data-limiter-line style="font-size:11px;margin:0 2px;color:var(--text-dim);display:${lim ? "block" : "none"}">${_esc(lim)}</p>
                <p data-eq-bypass role="alert" style="font-size:11px;font-weight:700;margin:0 2px;color:var(--gauge-warn-text,#f59e0b);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:${_bypassText(st.dsp) ? "block" : "none"}">${_esc(_bypassText(st.dsp))}</p>
                <p data-audio-error role="alert" style="display:${AudioSettings.message() ? "block" : "none"};font-size:14px;font-weight:800;margin:0;color:#ef4444">${_esc(AudioSettings.message())}</p>
                <button type="button" class="audio-btn" data-audio-nav="settings" style="font-size:14px;width:100%">← ${_esc(_t("back_to_dash", "Wróć"))}</button>
            </div>`;
    }

    // ── render ────────────────────────────────────────────────────────

    function render(container, theme, data) {
        AudioSettings._knobPanel = typeof App !== "undefined" && App && typeof App.hasKnobPanel === "function"
            ? App.hasKnobPanel(data) : false;
        AudioSettings._container = container;
        AudioSettings._theme = theme;
        AudioSettings._mounted = true;
        const st = AudioSettings._state;
        // The values drawn now are the confirmed ones (a failed commit
        // returns to them); a redraw of the same state keeps the record.
        if (st && !AudioSettings._confirmedOf(st)) AudioSettings.snapshot(st);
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
        const tab = AudioSettings.TABS.indexOf(AudioSettings._tab) !== -1 ? AudioSettings._tab : "eq";
        const panel = (name, html) => `<div data-audio-panel="${name}" id="audio-panel-${name}" role="tabpanel"
                style="display:${name === tab ? "block" : "none"}">${html}</div>`;

        // Bottom padding = the nav bar overlay (h-14 = 3.5rem, rem-based so it
        // follows ui_scale) + a margin: the last control of a long tab can be
        // scrolled above the nav bar.
        container.innerHTML = `<div class="screen-container${_compact() ? " audio-compact" : ""}" style="background:var(--color-surface);color:var(--color-on-surface)">
            ${AppBar.render(theme, data || {})}
            <main class="content-area overflow-y-auto" style="padding:12px ${_compact() ? 12 : 16}px calc(3.5rem + 16px)">
                <div style="display:flex;gap:14px;align-items:flex-start">
                    ${_railHtml(st, tab)}
                    <div style="flex:1;min-width:0">
                        ${panel("eq", _eqPanel(st, freqs, gains))}
                        ${panel("fx", _fxPanel(st))}
                        ${panel("stage", _stagePanel(st, quad, ch))}
                        ${panel("xover", _xoverPanel(st, quad))}
                        ${panel("volume", _volumePanel(st))}
                    </div>
                </div>
            </main>
            ${NavBar.render(theme, "settings")}
        </div>`;
        _wire(container.firstElementChild, st, freqs, quad, ch);
    }

    // ── wiring ────────────────────────────────────────────────────────

    function _knobDefs(st, freqs, quad, ch) {
        const tone = (key, label, lo, hi, setter, disabled, fmt) => ({
            label, min: lo, max: hi, disabled: disabled === true,
            get: () => _int(st[key], lo, hi, 0),
            preview: v => { st[key] = v; },
            commit: v => setter(v),
            format: fmt,
        });
        const defs = {
            bass: tone("bass", _t("bass", "Bas"), -12, 12, AudioSettings.setBass, false, _db),
            mid: tone("mid", _t("mid", "Środek"), -9, 9, AudioSettings.setMid, false, _midDb),
            treble: tone("treble", _t("treble", "Sopran"), -12, 12, AudioSettings.setTreble, false, _db),
            fader: tone("fader", _t("fader", "Fader"), -10, 10, AudioSettings.setFader, !quad || _faderMasked(st), _fader),
            balance: tone("balance", _t("balance", "Balans"), -10, 10, AudioSettings.setBalance, false, _balance),
        };
        // Volume at start / its cap: 1 % a detent, saved through the API
        // (the knob never moves the live volume here).
        defs.startup_volume = tone("startup_volume", _t("startup_volume_value", "Głośność domyślna"), 0, 100,
                                   AudioSettings.setStartupVolume, false, _pct);
        defs.startup_volume.get = () => _int(st.startup_volume, 0, 100, 25);
        defs.startup_volume_max = tone("startup_volume_max", _t("startup_volume_cap", "Limit (tryb ostatnia)"), 0, 100,
                                       AudioSettings.setStartupMax, false, _pct);
        defs.startup_volume_max.get = () => _int(st.startup_volume_max, 0, 100, 45);
        if (quad) {
            const off = _rearOff(st, ch);
            defs.rear_width = Object.assign(
                tone("rear_width", _t("rear_width", "Szerokość"), 0, 100, AudioSettings.setRearWidth, off, _pct),
                { step: REAR_WIDTH_STEP });
            defs.rear_width.get = () => _int(st.rear_width, 0, 100, REAR_WIDTH_DFLT);
            defs.rear_delay = tone("rear_delay", _t("rear_delay", "Opóźnienie"), 0, 30, AudioSettings.setRearDelay, off, _ms);
            defs.rear_delay.get = () => _int(st.rear_delay_ms, 0, 30, REAR_DELAY_DFLT);
            defs.rear_delay.preview = v => { st.rear_delay_ms = v; };
        }
        for (let i = 0; i < 10; i++) {
            defs[`eq${i}`] = {
                label: `EQ ${_freqLabel(_int(freqs[i], 1, 30000, FREQS[i]))}`,
                min: -12, max: 12, format: _db,
                get: () => _int(Array.isArray(st.gains) ? st.gains[i] : 0, -12, 12, 0),
                preview: v => {
                    if (!Array.isArray(st.gains)) st.gains = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
                    st.gains[i] = v;
                },
                commit: () => AudioSettings._commitGains(),
            };
        }
        if (st.dsp) {
            // The getters read st.dsp at call time (a DTA reset refills it).
            const dsp = () => st.dsp;
            const off = _dtaOff(st.dsp) || _dtaMasked(st);
            const pos = () => AudioSettings.dtaTablePos(st.dsp);
            for (const sp of D.speakers) {
                const name = _t(`dta_speaker_${sp}`, sp.toUpperCase());
                // Distance: 2 cm a detent / tap (0.06 ms — still finer than
                // a tape measure; 75 -> 130 cm in under 30 detents). The
                // range and the server clamp stay 1 cm.
                defs[`dta_dist_${sp}`] = {
                    label: `${name} — ${_t("dta_distance", "Odległość")}`,
                    min: D.dist[0], max: D.dist[1], disabled: off, format: _cm, step: DTA_DIST_STEP,
                    get: () => dsp().dta_distances[pos()][sp],
                    preview: v => {
                        dsp().dta_distances[pos()][sp] = v;
                        _showDelays();
                    },
                    commit: v => AudioSettings.setDta("dist", sp, v),
                };
                defs[`dta_gain_${sp}`] = {
                    label: `${name} — ${_t("dta_gain", "Poziom")}`,
                    min: D.gain[0], max: D.gain[1], disabled: off, format: _gainDb,
                    get: () => dsp().dta_gains[pos()][sp],
                    preview: v => { dsp().dta_gains[pos()][sp] = v; },
                    commit: v => AudioSettings.setDta("gain", sp, v),
                };
            }
            defs.preamp_reserve = {
                label: _t("eq_reserve", "Zapas na korektor"),
                min: 0, max: st.dsp.eq_headroom_max, format: _reserveDb, disabled: !_dspLive(st.dsp),
                get: () => dsp().eq_headroom_db,
                preview: v => { dsp().eq_headroom_db = v; },
                commit: v => AudioSettings.setEqReserve(v),
            };
            for (const src of D.sources) {
                defs[`vol_adj_${src}`] = {
                    label: `${_t("volume_adjust", "Głośność źródła")}: ${_t(`source_${src}`, src)}`,
                    min: D.adjust[0], max: D.adjust[1], format: _db,
                    get: () => dsp().volume_adjust[src],
                    preview: v => { dsp().volume_adjust[src] = v; },
                    commit: v => AudioSettings.setVolumeAdjust(src, v),
                };
            }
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
            const tb = _attr(e.target, "data-audio-tab", root);
            if (tb) { AudioSettings.setTab(tb.value); return; }
            const p = _attr(e.target, "data-audio-preset", root);
            if (p) { AudioSettings.setPreset(p.value); return; }
            const opt = _attr(e.target, "data-dsp-opt", root);
            if (opt) {
                if (opt.el.disabled) return;
                const i = opt.value.indexOf(":");
                const key = i > 0 ? opt.value.slice(0, i) : "";
                const value = AudioSettings.parseChoice(key, opt.value.slice(i + 1));
                if (value !== undefined) AudioSettings.setChoice(key, value);
                return;
            }
            // Output mode: a tap on the other mode asks first (Przełącz /
            // Anuluj); the confirmation names no mode, the tapped one is kept.
            if (_attr(e.target, "data-output-mode-yes", root)) {
                const m = _pendingMode;
                _modeConfirm(null);
                if (m) AudioSettings.setOutputMode(m);
                return;
            }
            if (_attr(e.target, "data-output-mode-no", root)) { _modeConfirm(null); return; }
            const om = _attr(e.target, "data-output-mode", root);
            if (om) {
                const m = AudioSettings.OUTPUT_MODES.indexOf(om.value) !== -1 ? om.value : null;
                _modeConfirm(m && m !== _outMode(st).mode ? m : null);
                return;
            }
            if (_attr(e.target, "data-dta-reset-yes", root)) { _confirm(false); AudioSettings.dtaReset(); return; }
            if (_attr(e.target, "data-dta-reset-no", root)) { _confirm(false); return; }
            const rs = _attr(e.target, "data-dta-reset", root);
            if (rs) { if (!rs.el.disabled) _confirm(true); return; }
            const m = _attr(e.target, "data-startup-mode", root);
            if (m) { AudioSettings.setStartupMode(m.value); return; }
            const rm = _attr(e.target, "data-rear-mode", root);
            if (rm) { AudioSettings.setRearMode(rm.value); return; }
            const vs = _attr(e.target, "data-volume-step", root);
            if (vs) { AudioSettings.setVolumeStep(vs.value); return; }
            if (_attr(e.target, "data-audio-nav", root)) { App.navigateTo("settings"); return; }
            if (_attr(e.target, "data-audio-reboot", root) && App.rebootSystemModal) App.rebootSystemModal();
        });
        _defs = _knobDefs(st, freqs, quad, ch);
        _channels = ch || {};
        if (typeof KnobFocus !== "undefined" && KnobFocus) KnobFocus.bind(root, _defs);
    }

    // Knob defs / channel info of the drawn screen (refreshRear / refreshDsp
    // flip the defs' `disabled` in place, KnobFocus holds the same objects).
    let _defs = {};
    let _channels = {};

    function _all(root, sel) {
        if (typeof root.querySelectorAll === "function") return Array.from(root.querySelectorAll(sel));
        const one = root.querySelector(sel);
        return one ? [one] : [];
    }

    function _pressed(el, on) {
        if (!el) return;
        if (el.classList) el.classList.toggle("is-active", on);
        if (typeof el.setAttribute === "function") el.setAttribute("aria-pressed", on ? "true" : "false");
    }

    /** Enable / disable the controls of a knob target in place (dimmed row,
     *  def.disabled for KnobFocus). */
    function _setTargetDisabled(root, t, off, dimEl) {
        for (const attr of ["data-knob-toggle", "data-knob-nudge", "data-knob-input"]) {
            for (const el of _all(root, `[${attr}="${t}"]`)) el.disabled = off;
        }
        if (_defs[t]) _defs[t].disabled = off;
        const row = dimEl || root.querySelector(`[data-knob-row="${t}"]`);
        if (row && row.style) row.style.opacity = off ? ".45" : "";
    }

    // The mode the output-mode confirmation would switch to (null = closed).
    let _pendingMode = null;

    /** Show the output-mode confirmation for `mode`, or hide it (null). */
    function _modeConfirm(mode) {
        _pendingMode = mode;
        const root = AudioSettings._root();
        const box = root && root.querySelector ? root.querySelector("[data-output-mode-confirm]") : null;
        if (box && box.style) box.style.display = mode ? "flex" : "none";
        const body = root && root.querySelector ? root.querySelector("[data-output-mode-body]") : null;
        if (body && body.style) body.style.display = mode ? "none" : "block";
    }

    /** Show / hide the DTA reset confirmation (no timer: it stays until
     *  answered, a tab switch or a redraw). */
    function _confirm(show) {
        const root = AudioSettings._root();
        const box = root && root.querySelector ? root.querySelector("[data-dta-confirm]") : null;
        if (box && box.style) box.style.display = show ? "flex" : "none";
        const btn = root && root.querySelector ? root.querySelector("[data-dta-reset]") : null;
        if (btn && btn.style) btn.style.display = show ? "none" : "";
    }

    function showTab(name) {
        const root = AudioSettings._root();
        if (!root || !root.querySelector) return;
        for (const t of AudioSettings.TABS) {
            const b = root.querySelector(`[data-audio-tab="${t}"]`);
            if (b) {
                if (b.classList) b.classList.toggle("is-active", t === name);
                if (typeof b.setAttribute === "function") b.setAttribute("aria-selected", t === name ? "true" : "false");
            }
            const p = root.querySelector(`[data-audio-panel="${t}"]`);
            if (p && p.style) p.style.display = t === name ? "block" : "none";
        }
        _confirm(false);
        _modeConfirm(null);
        // A slider on the hidden tab must not keep the knob.
        if (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.current && KnobFocus.current()) {
            KnobFocus.release("tab");
        }
        const main = root.querySelector("main.content-area");
        if (main && typeof main.scrollTop === "number") main.scrollTop = 0;
    }

    /** Update the rear section in place after a mode change or a new
     *  channels state (rear matrix available or not). */
    function refreshRear() {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !root || !root.querySelector) return;
        const mode = _rearMode(st);
        for (const m of ["mirror", "ambience"]) {
            for (const b of _all(root, `[data-rear-mode="${m}"]`)) _pressed(b, m === mode);
        }
        const off = _rearOff(st, _channels);
        const box = root.querySelector("[data-rear-sliders]");
        if (box && typeof box.setAttribute === "function") box.setAttribute("aria-disabled", off ? "true" : "false");
        for (const t of ["rear_width", "rear_delay"]) _setTargetDisabled(root, t, off);
        const hint = root.querySelector("[data-rear-hint]");
        if (hint) hint.textContent = _rearNote(st, _channels);
        if (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.revalidate) KnobFocus.revalidate();
    }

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

    /** Show a knob target's value from the state again (a rejected commit
     *  put the confirmed value back): pill, slider, badge, the knob's own
     *  value, and the DTA delays. */
    function showTarget(target) {
        const root = AudioSettings._root();
        const def = _defs[target];
        if (!root || !root.querySelector || !def || typeof def.get !== "function") return;
        let v;
        try { v = _int(def.get(), def.min, def.max, 0); } catch (e) { return; }
        _showRow(root, target, v, typeof def.format === "function" ? def.format : _fmt);
        if (target.indexOf("dta_dist_") === 0) _showDelays();
        if (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.resync) KnobFocus.resync(target);
    }

    function _driven() {
        const cur = (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.current)
            ? KnobFocus.current() : null;
        return cur ? cur.target : null;
    }

    /** The computed delay under each speaker name (distances may be
     *  mid-change under the knob: shown at once, before the commit). */
    function _showDelays() {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !st.dsp || !root || !root.querySelector) return;
        const delays = AudioSettings.dtaDelaysMs(st.dsp.dta_distances[AudioSettings.dtaTablePos(st.dsp)]);
        for (const sp of D.speakers) {
            const el = root.querySelector(`[data-dta-delay="${sp}"]`);
            const text = _dtaDelayText(delays[sp]);
            if (el && el.textContent !== text) el.textContent = text;
        }
    }

    /** Everything of the JVC-style settings in place: the segmented
     *  buttons, DTA rows (values of the selected position, enabled or not),
     *  the diagram, the volume adjust values. `all` = also the slider the
     *  knob drives (after a reset, the server's values win). */
    function refreshDsp(all) {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !st.dsp || !root || !root.querySelector) return;
        const dsp = st.dsp;
        for (const key of Object.keys(AudioSettings.DISCRETE)) {
            for (const v of AudioSettings.options(key)) {
                _pressed(root.querySelector(`[data-dsp-opt="${key}:${String(v)}"]`), v === dsp[key]);
            }
        }
        // HPF "Wył.": the slope does nothing (both biquads parked). JVC
        // (AUX): the rear filter stays disabled (no rear output).
        const jvc = _jvc(st);
        for (const p of ["front", "rear"]) {
            for (const v of AudioSettings.options(`hpf_${p}_slope`)) {
                const b = root.querySelector(`[data-dsp-opt="hpf_${p}_slope:${String(v)}"]`);
                if (b) b.disabled = dsp[`hpf_${p}_hz`] === 0 || (p === "rear" && jvc);
            }
        }
        const driven = all ? null : _driven();
        const pos = AudioSettings.dtaTablePos(dsp);
        const off = _dtaOff(dsp) || _dtaMasked(st);
        for (const sp of D.speakers) {
            for (const [kind, table, fmt] of [["dist", "dta_distances", _cm], ["gain", "dta_gains", _gainDb]]) {
                const t = `dta_${kind}_${sp}`;
                if (t !== driven) _showRow(root, t, dsp[table][pos][sp], fmt);
                _setTargetDisabled(root, t, off, root.querySelector(`[data-dta-row="${sp}"]`));
                // The row dims as a whole (both knob rows): undo the per-row dim.
                const kr = root.querySelector(`[data-knob-row="${t}"]`);
                if (kr && kr.style) kr.style.opacity = "";
            }
        }
        const reset = root.querySelector("[data-dta-reset]");
        if (reset) reset.disabled = off;
        const hint = root.querySelector("[data-dta-hint]");
        if (hint) hint.textContent = _dtaNote(dsp, _quad(st));
        _showDelays();
        // Diagram: the head and its lines at the selected position.
        const head = CAR_HEAD[dsp.dta_position];
        const h = head || CAR_HEAD.driver;
        const headEl = root.querySelector("[data-dta-head]");
        if (headEl && typeof headEl.setAttribute === "function") {
            headEl.setAttribute("cx", String(h[0]));
            headEl.setAttribute("cy", String(h[1]));
            if (headEl.style) headEl.style.opacity = head ? "1" : "0";
        }
        for (const sp of D.speakers) {
            const ln = root.querySelector(`[data-dta-line="${sp}"]`);
            if (ln && typeof ln.setAttribute === "function") {
                ln.setAttribute("x1", String(h[0]));
                ln.setAttribute("y1", String(h[1]));
                if (ln.style) ln.style.opacity = head ? ".7" : "0";
            }
        }
        for (const src of D.sources) {
            const t = `vol_adj_${src}`;
            if (t !== driven) _showRow(root, t, dsp.volume_adjust[src], _db);
        }
        if (driven !== "preamp_reserve") _showRow(root, "preamp_reserve", dsp.eq_headroom_db, _reserveDb);
        refreshStatus();
        if (typeof KnobFocus !== "undefined" && KnobFocus && KnobFocus.revalidate) KnobFocus.revalidate();
    }

    /** The status parts in place: preamp, effects now, DSP note, space
     *  availability, the playing source. */
    function refreshStatus() {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !root || !root.querySelector) return;
        const dsp = st.dsp;
        const pre = root.querySelector("[data-dsp-preamp]");
        const preText = _preampText(dsp);
        if (pre) {
            pre.textContent = preText;
            if (pre.style) pre.style.display = preText ? "block" : "none";
        }
        const preHint = root.querySelector("[data-dsp-preamp-hint]");
        if (preHint) {
            preHint.textContent = _preampHint(dsp);
            if (preHint.style) preHint.style.display = _hintShown(dsp) ? "block" : "none";
        }
        const bypass = root.querySelector("[data-eq-bypass]");
        if (bypass) {
            const bypassText = _bypassText(dsp);
            bypass.textContent = bypassText;
            if (bypass.style) bypass.style.display = bypassText ? "block" : "none";
        }
        const bypassDetail = root.querySelector("[data-eq-bypass-detail]");
        if (bypassDetail) {
            const detail = _bypassDetail(dsp);
            bypassDetail.textContent = detail;
            if (bypassDetail.style) bypassDetail.style.display = detail ? "block" : "none";
        }
        const limText = _limiterText(dsp);
        const limLine = root.querySelector("[data-limiter-line]");
        if (limLine) {
            const railText = _compact() ? "" : limText;
            limLine.textContent = railText;
            if (limLine.style) limLine.style.display = railText ? "block" : "none";
        }
        const limStatus = root.querySelector("[data-limiter-status]");
        if (limStatus) {
            limStatus.textContent = limText;
            if (limStatus.style) limStatus.style.display = limText ? "block" : "none";
        }
        const now = root.querySelector("[data-fx-now]");
        if (now) now.textContent = _fxNow(dsp);
        // One note per tab with DSP controls (Efekty, Scena, Zwrotnica,
        // Głośność): all of them follow the status.
        const noteText = _dspNote(dsp);
        for (const note of _all(root, "[data-dsp-note]")) {
            note.textContent = noteText;
            if (note.style) note.style.display = noteText ? "block" : "none";
        }
        if (dsp) {
            // The limiter selector needs the effect stages in the graph.
            for (const v of AudioSettings.options("limiter")) {
                const b = root.querySelector(`[data-dsp-opt="limiter:${v}"]`);
                if (b) b.disabled = !_dspLive(dsp);
            }
            const spaceOff = _spaceOff(dsp);
            for (const v of AudioSettings.options("space_enhance")) {
                const b = root.querySelector(`[data-dsp-opt="space_enhance:${v}"]`);
                if (b) b.disabled = spaceOff;
            }
            const sh = root.querySelector('[data-fx-hint="space_enhance"]');
            if (sh) sh.textContent = spaceOff
                ? _t("space_unavailable", "Poszerzenie wymaga trybu kwadro z PipeWire 1.0 lub nowszym")
                : _t("space_enhance_hint", "Szersza scena z przodu; wokal i bas zostają w środku");
        }
        _markSource(root, _activeSource(st));
    }

    function _markSource(root, active) {
        for (const src of D.sources) {
            const on = src === active;
            const row = root.querySelector(`[data-source-row="${src}"]`);
            if (row && row.style) row.style.borderColor = on ? "var(--color-primary)" : "transparent";
            const tag = root.querySelector(`[data-source-tag="${src}"]`);
            if (tag && tag.style) tag.style.display = on ? "inline" : "none";
        }
    }

    // Last websocket values acted on (payload audio_channels / audio_rear /
    // audio_source / audio_volume): each is applied once when it CHANGES,
    // so a payload tick never fights the slider under the finger.
    let _seenChannels = null;
    let _seenRear = null;
    let _seenSource;
    let _seenVolume;

    /** Websocket payload (App → current screen): the rear matrix appearing
     *  or going away (graph start, matrix failure, version probe), rear
     *  settings changed by another client, the playing source and the
     *  volume (the preamp follows it) — all applied in place. Values were
     *  re-validated by web_viewer and are checked again here. */
    function update(data) {
        const st = AudioSettings._state;
        const root = AudioSettings._root();
        if (!st || !data || !root || !root.querySelector) return;
        if (typeof data.knob_panel === "boolean" && data.knob_panel !== AudioSettings._knobPanel) {
            // The Pro Micro answered (FEAT PANEL) or a panel key was pressed.
            AudioSettings._knobPanel = data.knob_panel;
            const hint = root.querySelector("[data-knob-hint]");
            if (hint) hint.textContent = _knobHintText();
        }
        const raw = data.audio_channels;
        if (raw && typeof raw === "object" && AudioSettings.OUTPUT_MODES.indexOf(raw.output_mode) !== -1
            && raw.output_mode !== _outMode(st).mode && raw.output_mode !== AudioSettings._seenMode) {
            // Another client (or the API) switched the output mode: the
            // layout, filters and masks all change — reload once.
            AudioSettings._seenMode = raw.output_mode;
            AudioSettings._reload();
            return;
        }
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
                const driven = _driven();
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
        if (Object.prototype.hasOwnProperty.call(data, "audio_source")) {
            const src = D.sources.indexOf(data.audio_source) !== -1 ? data.audio_source : null;
            if (src !== _seenSource) {
                _seenSource = src;
                if (st.dsp && st.dsp.status) st.dsp.status.source = src;
                _markSource(root, src);
                // A different source has its own adjust: the preamp moves.
                AudioSettings._scheduleStatus();
            }
        }
        const vol = data.audio_volume;
        if (typeof vol === "number" && Number.isFinite(vol)) {
            if (_seenVolume !== undefined && vol !== _seenVolume) AudioSettings._scheduleStatus();
            _seenVolume = vol;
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
        for (const m of ["default", "last"]) _pressed(root.querySelector(`[data-startup-mode="${m}"]`), m === mode);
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
        for (const n of AudioSettings.volumeSteps(st)) _pressed(root.querySelector(`[data-volume-step="${n}"]`), n === cur);
        const driven = _driven();
        for (const [key, dflt] of [["startup_volume", 25], ["startup_volume_max", 45]]) {
            if (key !== driven) _showRow(root, key, _int(st[key], 0, 100, dflt), _pct);
        }
    }

    function unmount() {
        if (typeof KnobFocus !== "undefined" && KnobFocus) KnobFocus.unbind();
        AudioSettings._mounted = false;
        clearTimeout(AudioSettings._statusTimer);
        AudioSettings._statusTimer = null;
        // Pending values are queued above (they captured their numbers);
        // the next visit loads fresh state instead of reusing this copy.
        AudioSettings._state = null;
        AudioSettings._confirmed = null;
        _seenSource = undefined;
        _seenVolume = undefined;
    }

    return { render, update, unmount, refreshPresets, refreshStartup, refreshRear,
             refreshDsp, refreshStatus, showTab, showTarget };
})();

App.registerScreen("audio", AudioScreen);
