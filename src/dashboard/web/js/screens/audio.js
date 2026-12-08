/**
 * Audio / EQ Settings Screen — Full-screen EQ controls.
 * Presets, 10-band graphic EQ, bass/treble, fader/balance.
 */

const AudioSettings = {
    _state: null,
    _loading: false,
    // Last failed change (shown under the cards until the next success).
    _error: "",

    async load() {
        if (AudioSettings._loading) return;
        AudioSettings._loading = true;
        try {
            const res = await fetch("/api/audio/eq");
            AudioSettings._state = await res.json();
        } catch (e) {
            console.error("[Audio] Load failed:", e);
        }
        AudioSettings._loading = false;
    },

    async _post(data) {
        const t = (k, d) => (App && App.t ? App.t(k, d) : d);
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
                AudioSettings._error = t("audio_save_failed", "Nie udało się zmienić ustawień dźwięku");
                console.warn("[Audio]", res.status, j && j.error);
            } else {
                AudioSettings._error = "";
            }
        } catch (e) {
            AudioSettings._error = t("audio_save_failed", "Nie udało się zmienić ustawień dźwięku");
            console.error("[Audio] POST failed:", e);
        }
        await AudioSettings.load();
        App.navigateTo("audio");
    },

    setPreset(name) { AudioSettings._post({ preset: name }); },
    setBand(idx, val) {
        if (!AudioSettings._state) return;
        const gains = [...AudioSettings._state.gains];
        gains[idx] = parseInt(val);
        AudioSettings._post({ gains });
    },
    setBass(val) { AudioSettings._post({ bass: parseInt(val) }); },
    setTreble(val) { AudioSettings._post({ treble: parseInt(val) }); },
    setFader(val) { AudioSettings._post({ fader: parseInt(val) }); },
    setBalance(val) { AudioSettings._post({ balance: parseInt(val) }); },
    setStartupVolume(val) {
        const v = parseInt(val, 10);
        if (Number.isFinite(v)) AudioSettings._post({ startup_volume: v });
    },
    setStartupMode(mode) {
        if (mode === "default" || mode === "last") AudioSettings._post({ startup_volume_mode: mode });
    },
};

App.registerScreen("audio", (() => {
    function render(container, theme, data) {
        const st = AudioSettings._state;
        const t = App.t.bind(App);
        if (!st) {
            AudioSettings.load().then(() => App.navigateTo("audio"));
            container.innerHTML = `<div class="screen-container" style="background:var(--color-surface);color:var(--color-on-surface)">
                ${AppBar.render(theme, data)}
                <main class="content-area flex items-center justify-center">
                    <p class="text-sm" style="color:var(--text-dim)">${_esc(t("loading_audio", "Ładowanie ustawień dźwięku…"))}</p>
                </main>
                ${NavBar.render(theme, "settings")}
            </div>`;
            return;
        }

        const presets = st.presets || ["flat", "rock", "jazz", "bass_boost", "custom"];
        const freqs = st.frequencies || [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
        const gains = st.gains || [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
        // The fader only does something on a running 4-channel graph; bench
        // stereo, a failed quad graph or echo cancellation mean stereo.
        const ch = (st.channels && typeof st.channels === "object") ? st.channels : {};
        const quad = ch.active === 4;
        const faderNote = quad ? "" : (ch.quad_failed === true
            ? t("quad_failed", "Graf 4-kanałowy nie wstał — gra stereo")
            : t("fader_needs_quad", "Fader przód/tył działa tylko przy 4 kanałach"));
        const startupMode = st.startup_volume_mode === "last" ? "last" : "default";

        container.innerHTML = `<div class="screen-container" style="background:var(--color-surface);color:var(--color-on-surface)">
            ${AppBar.render(theme, data)}
            <main class="content-area p-4 overflow-y-auto">
                <div class="grid grid-cols-12 gap-3 h-full">
                    <!-- Left: Presets + Bass/Treble + Fader -->
                    <div class="col-span-4 flex flex-col gap-3">
                        <!-- Presets -->
                        <div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">EQ ${_esc(t("preset","Preset"))}</p>
                            <div class="grid grid-cols-2 gap-1.5">
                                ${presets.map(p => _presetBtn(p, st.preset)).join("")}
                            </div>
                        </div>
                        <!-- Bass / Treble -->
                        <div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${_esc(t("bass","Bas"))} / ${_esc(t("treble","Sopran"))}</p>
                            ${_sliderRow(t("bass","Bas"), st.bass || 0, -12, 12, "AudioSettings.setBass(this.value)")}
                            ${_sliderRow(t("treble","Sopran"), st.treble || 0, -12, 12, "AudioSettings.setTreble(this.value)")}
                        </div>
                        <!-- Fader / Balance -->
                        <div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${_esc(t("fader","Fader"))} / ${_esc(t("balance","Balans"))}</p>
                            ${_sliderRow(t("fader_axis","Tył ↔ Przód"), st.fader || 0, -10, 10, "AudioSettings.setFader(this.value)", !quad)}
                            ${faderNote ? `<p class="text-[10px] mt-1" data-fader-note style="color:var(--text-dim)">${_esc(faderNote)}</p>` : ""}
                            ${_sliderRow(t("balance_axis","Lewo ↔ Prawo"), st.balance || 0, -10, 10, "AudioSettings.setBalance(this.value)")}
                        </div>
                        <!-- Startup volume -->
                        <div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${_esc(t("startup_volume","Głośność po starcie"))}</p>
                            <div class="grid grid-cols-2 gap-1.5">
                                ${_modeBtn("default", t("startup_mode_default", "Stała"), startupMode)}
                                ${_modeBtn("last", t("startup_mode_last", "Ostatnia"), startupMode)}
                            </div>
                            ${_sliderRow(t("startup_volume_short","Start"), st.startup_volume, 0, 100, "AudioSettings.setStartupVolume(this.value)")}
                        </div>
                        ${AudioSettings._error ? `<p class="text-[11px] font-bold" data-audio-error style="color:#ef4444">${_esc(AudioSettings._error)}</p>` : ""}
                    </div>
                    <!-- Right: 10-band Graphic EQ -->
                    <div class="col-span-8 rounded-xl p-4 flex flex-col" style="background:var(--card-bg);border:1px solid var(--card-border)">
                        <p class="text-[10px] font-bold uppercase tracking-wider mb-3" style="color:var(--text-dim)">${_esc(t("eq_10band","Korektor 10-pasmowy"))}</p>
                        <div class="flex-1 flex items-end gap-1 pb-2">
                            ${gains.map((g, i) => _eqBand(i, g, freqs[i])).join("")}
                        </div>
                    </div>
                </div>
                <div class="mt-3 flex items-center justify-between">
                    <button class="px-4 py-1.5 rounded-lg text-xs font-bold hover:opacity-80"
                            style="background:var(--card-border);color:var(--text-mid)"
                            onclick="App.navigateTo('settings')">
                        ← ${t("back_to_dash","Back")}
                    </button>
                    <button class="px-3.5 py-1.5 bg-red-600/90 hover:bg-red-500 text-white rounded-lg text-xs font-bold flex items-center gap-1.5 shadow-md active:scale-95 transition-all"
                            onclick="App.rebootSystemModal()"
                            title="${t("system_reboot_desc", "Pełny reboot OS (np. przy braku karty dźwiękowej)")}">
                        <span class="material-symbols-outlined text-sm">power_settings_new</span>
                        ${t("system_reboot", "Restart komputera")}
                    </button>
                </div>
            </main>
            ${NavBar.render(theme, "settings")}
        </div>`;
    }

    // Preset names come from the server; only [a-z0-9_] may reach the
    // onclick attribute, and the label is HTML-escaped.
    function _esc(v) {
        return String(v == null ? "" : v).replace(/&/g, "&amp;").replace(/</g, "&lt;")
            .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    function _presetBtn(rawName, current) {
        const name = String(rawName).replace(/[^a-z0-9_]/gi, "");
        const label = _esc(name.replace("_", " ").replace(/\b\w/g, c => c.toUpperCase()));
        const isActive = name === current;
        const style = isActive
            ? "background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)"
            : "background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)";
        return `<button class="px-2 py-1.5 rounded-lg text-[11px] font-bold hover:opacity-80 truncate"
                    style="${style}"
                    onclick="AudioSettings.setPreset('${name}')">${label}</button>`;
    }

    // A two-button toggle for audio.startup_volume_mode ("default" / "last").
    function _modeBtn(mode, label, current) {
        const active = mode === current;
        const style = active
            ? "background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)"
            : "background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)";
        return `<button class="px-2 py-1.5 rounded-lg text-[11px] font-bold hover:opacity-80 truncate"
                    data-startup-mode="${mode === "last" ? "last" : "default"}"
                    style="${style}"
                    onclick="AudioSettings.setStartupMode('${mode === "last" ? "last" : "default"}')">${_esc(label)}</button>`;
    }

    // `onchange` is always a constant from this file, never server data.
    function _sliderRow(label, rawValue, min, max, onchange, disabled) {
        const value = Number.isFinite(Number(rawValue)) ? Math.trunc(Number(rawValue)) : 0;
        const off = disabled === true;
        return `<div class="flex items-center gap-2 mt-1.5"${off ? ' style="opacity:.4"' : ""}>
            <span class="text-[10px] font-bold w-16 text-right" style="color:var(--text-dim)">${_esc(label)}</span>
            <input type="range" min="${min}" max="${max}" value="${value}"
                   class="flex-1 h-1.5 rounded-full appearance-none cursor-pointer"
                   style="accent-color:var(--color-primary)"${off ? " disabled" : ""}
                   onchange="${onchange}">
            <span class="text-[10px] font-bold w-8 text-center" style="color:var(--text-mid)">${value > 0 ? "+" : ""}${value}</span>
        </div>`;
    }

    function _eqBand(idx, rawGain, freq) {
        const gain = Number.isFinite(Number(rawGain)) ? Math.trunc(Number(rawGain)) : 0;
        const pct = ((gain + 12) / 24) * 100;
        const freqLabel = freq >= 1000 ? `${freq / 1000}k` : `${freq}`;
        return `<div class="flex-1 flex flex-col items-center gap-1">
            <span class="text-[9px] font-bold" style="color:var(--text-mid)">${gain > 0 ? "+" : ""}${gain}</span>
            <div class="relative w-full flex justify-center" style="height:160px">
                <input type="range" min="-12" max="12" value="${gain}"
                       orient="vertical"
                       class="eq-slider"
                       style="accent-color:var(--color-primary);writing-mode:vertical-lr;direction:rtl;height:160px;width:24px;"
                       onchange="AudioSettings.setBand(${idx}, this.value)">
            </div>
            <span class="text-[8px] font-bold" style="color:var(--text-dim)">${freqLabel}</span>
        </div>`;
    }

    return { render };
})());
