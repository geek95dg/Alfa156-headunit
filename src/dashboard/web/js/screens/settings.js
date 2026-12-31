/**
 * Settings Screen — Theme, Language, Units, Bluetooth, WiFi, SWC Mapping.
 * Theme-aware via CSS custom properties (--card-bg, --card-border, etc.).
 * SWC uses a learn mode: press "Configure" then press a button on the pod.
 */

const Settings = {
    _btPaired: [],
    _btDiscovered: [],
    _btScanning: false,
    _swcMapping: null,
    _swcAllButtons: [],
    _swcActions: [],
    _swcLearning: null,
    _swcLearnTimer: null,
    _radio: { bt: { available: false, powered: false },
              wifi: { available: false, running: false, ssid: "" } },
    _radioBusy: false,
    // Editable Android Auto wireless / Wi-Fi AP credentials. Loaded
    // from /api/wifi/config on first render of the AA Wireless card.
    _wifi: { ssid: "", password: "", channel: 6,
             loaded: false, saving: false, showPwd: false,
             restartRequired: false, status: "",
             internet_share_available: false },

    // Module on/off toggles (modules.* — GET/POST /api/modules; the list
    // carries requires/hardware/available/blocked_by/needs/would_stop from
    // src/core/modules_catalog.py). `confirm` is the open question before a
    // toggle with consequences (dependencies off / dependents running) —
    // nothing is ever switched on or off in cascade without it. `statusName`:
    // the module the last status line is about (drawn under its row).
    _modules: { list: [], loaded: false, status: "", statusName: null,
                restartRequired: false, confirm: null, busy: false,
                migration: null },
    // Settings → Moduły headings, in this order ("" = modules without a group).
    _moduleGroups: [
        ["", "modules_group_core", "Podstawowe"],
        ["telefon_w_aucie", "modules_group_telefon_w_aucie", "Telefon w aucie"],
        ["bezpieczenstwo", "modules_group_bezpieczenstwo", "Bezpieczeństwo"],
        ["zasilanie", "modules_group_zasilanie", "Zasilanie i wybudzanie"],
    ],

    // Android Auto settings & control. `picture`: Settings → "Obraz Android
    // Auto" = {fit, resolution, dpi, restart_needed} from /api/aa/config
    // (normalised by aaPictureNorm), null until loaded; `pictureNote`: the
    // last save error, shown under the card (amber when `pictureNoteWarn`);
    // `liveStatus`: aa_status of the last live push (restart confirm).
    _aa: { autoRestart: true, loaded: false, restarting: false,
           picture: null, pictureNote: "", pictureNoteWarn: false, pictureBusy: false,
           liveStatus: null },

    // The only values the AA picture buttons send (POST /api/config
    // whitelist in web_viewer.py: aa_fit / aa_resolution / aa_dpi).
    AA_FITS: ["widescreen", "stretch"],
    AA_RESOLUTIONS: ["720p", "1080p"],
    AA_DPI_STEPS: [120, 140, 160, 180, 200],

    // Settings → "Ekran" (display.profile, src/core/display_profile.py):
    // the only values its buttons send to POST /api/display. "custom" stays
    // config-only (it needs width/height in config/local.yaml).
    DISPLAY_PROFILES: ["auto", "7", "10"],
    // Last save error / note under the card ("" = none).
    _displayNote: "",
    _displayBusy: false,

    // Internet from the phone (Bluetooth PAN, src/network/phone_tether.py).
    // data.phone_tether = {state, ip, iface, hint} from the dashboard payload,
    // or null while the module is not running (production config: no row).
    _tetherColors: {
        connected: "#16a34a",                       // green-600, as _toggle()
        connecting: "var(--color-primary)",
        no_nap: "#d97706",                          // amber: user action needed
        failed: "#dc2626",
        unavailable: "#dc2626",
    },

    _esc(s) {
        // Text from nmcli/the network — escape before it goes into innerHTML.
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    },

    _tetherRetryAt: 0,

    /** "Ponów" in the failed state: ask the backend to retry now. The server
     *  rate-limits too (429); this only swallows double taps. The row itself
     *  changes through update() when net.phone_tether does. */
    async tetherRetry() {
        const now = Date.now();
        if (now - Settings._tetherRetryAt < 3000) return;
        Settings._tetherRetryAt = now;
        try {
            await fetch("/api/phone_tether/retry", { method: "POST" });
        } catch (e) { /* offline kiosk: the backend retries on its own */ }
    },

    /** The internet probe on a "connected" uplink row (car_phone /
     *  phone_tether payload: internet true/false/null, route_iface,
     *  hint no_internet / route_other — src/network/net_probe.py).
     *  {lost, fact, hint}: lost = link up but no internet (the row turns
     *  amber and says so instead of a plain "połączono"). */
    _internetBits(x, t) {
        const esc = Settings._esc;
        const out = { lost: false, fact: "", hint: "" };
        if (!x || x.state !== "connected" || typeof x.internet !== "boolean") return out;
        if (x.internet) {
            out.fact = t("net_internet_ok", "internet");
            return out;
        }
        out.lost = true;
        const route = typeof x.route_iface === "string" ? x.route_iface : "";
        if (x.hint === "route_other" && route) {
            out.hint = esc(t("net_hint_route_other",
                "trasa domyślna idzie przez {iface}, a tam nie ma internetu — odłącz tamto łącze albo popraw jego metrykę"))
                .replace("{iface}", `<span style="font-family:monospace">${esc(route)}</span>`);
        } else {
            out.hint = esc(t("net_hint_no_internet",
                "telefon nie udostępnia internetu: dane komórkowe wyłączone albo operator blokuje tethering"));
        }
        return out;
    },

    /** One info row "Internet z telefonu: <stan> <ip>"; '' without a payload
     *  (module not running). Inline styles only (Tailwind is precompiled —
     *  new utility classes would not exist). */
    tetherRowHtml(pt, t) {
        t = t || ((k, d) => d);
        if (!pt || typeof pt !== "object") return "";
        const state = typeof pt.state === "string" ? pt.state : "unknown";
        const labels = {
            disabled: t("tether_disabled", "wyłączony"),
            unavailable: t("tether_unavailable", "brak NetworkManagera"),
            waiting_phone: t("tether_waiting_phone", "czeka na telefon"),
            no_nap: t("tether_no_nap", "włącz tethering Bluetooth w telefonie"),
            connecting: t("tether_connecting", "łączenie…"),
            connected: t("tether_connected", "połączono"),
            failed: t("tether_failed", "błąd — ponowię"),
        };
        const net = Settings._internetBits(pt, t);
        const label = net.lost ? t("net_connected_no_internet", "połączono, bez internetu")
            : (Object.prototype.hasOwnProperty.call(labels, state) ? labels[state] : state);
        const color = net.lost ? "#d97706" : (Settings._tetherColors[state] || "var(--text-dim)");
        const ip = (state === "connected" && pt.ip)
            ? ` <span style="color:var(--text-mid);font-family:monospace">${Settings._esc(pt.ip)}</span>` : "";
        const iface = (state === "connected" && pt.iface)
            ? ` <span style="color:var(--text-dim)">(${Settings._esc(pt.iface)})</span>` : "";
        // A failed `connection up` mostly means tethering is off on the phone
        // (Android refuses BNEP instead of hiding NAP) — say what to check,
        // never the raw nmcli error.
        let hint = (state === "failed" && pt.hint === "check_tethering")
            ? `<span style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${Settings._esc(
                t("tether_failed_hint", "sprawdź „Tethering przez Bluetooth” w telefonie"))}</span>` : "";
        if (net.hint) {
            hint = `<span data-net-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${net.hint}</span>`;
        }
        const netFact = net.fact
            ? ` <span style="color:var(--text-mid)">· ${Settings._esc(net.fact)}</span>` : "";
        const retry = state === "failed"
            ? `<button data-tether-retry onclick="Settings.tetherRetry()" style="margin-left:auto;padding:4px 10px;border-radius:8px;font-size:11px;font-weight:700;background:var(--card-border);color:var(--text-mid);border:none">${Settings._esc(t("tether_retry", "Ponów"))}</button>` : "";
        return `<div data-tether-state="${Settings._esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">wifi_tethering</span>
            <span style="color:var(--text-dim);font-weight:700">${Settings._esc(t("phone_tether", "Internet z telefonu"))}:</span>
            <span style="color:${color};font-weight:700">${Settings._esc(label)}</span>${ip}${iface}${netFact}${retry}${hint}
        </div>`;
    },

    // "Internet i usługi" (modules.net_diag): which uplink holds the default
    // route and whether it has internet (src/network/net_probe.py), and per
    // online service whether its key is set + the last result (src/network/
    // net_services.py). data.net_diag from web_viewer._net_diag_summary, or
    // null with the module off (no row). Keys are never in the payload —
    // only key_set booleans.
    _netTest: { msg: "", at: 0 },
    _netServices: [
        ["owm", "OpenWeatherMap", "BCM_OWM_API_KEY"],
        ["ors", "OpenRouteService", "BCM_ORS_API_KEY"],
        ["tomtom", "TomTom", "BCM_TOMTOM_API_KEY"],
    ],

    /** A service result as the driver reads it (OK / kod HTTP / błąd sieci
     *  / nie testowano). 401/403 almost always mean a wrong key or one that
     *  is not active yet (a new OWM key needs up to 2 h). */
    netResultText(res, code, t) {
        t = t || ((k, d) => d);
        const c = Number.isInteger(code) && code >= 100 && code <= 599 ? code : null;
        switch (res) {
            case "ok": return t("net_res_ok", "OK");
            case "no_key": return t("net_res_no_key", "brak klucza");
            case "network": return t("net_res_network", "błąd sieci");
            case "bad_response": return t("net_res_bad_response", "dziwna odpowiedź serwera");
            case "http":
                if (c === 401 || c === 403) {
                    return t("net_res_http_auth", "błąd {code} — zły albo nieaktywny klucz")
                        .replace("{code}", String(c));
                }
                if (c === 429) return t("net_res_http_limit", "błąd 429 — wyczerpany limit zapytań");
                return t("net_res_http", "błąd HTTP {code}").replace("{code}", c === null ? "?" : String(c));
            default: return t("net_res_untested", "nie testowano");
        }
    },

    /** "Test" (POST /api/net/test — loopback only, 1 per 10 s on the
     *  server; the result arrives in data.net_diag a few seconds later). */
    async netTest() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const now = Date.now();
        if (now - Settings._netTest.at < 2000) return;
        Settings._netTest.at = now;
        const say = (m) => {
            Settings._netTest.msg = m;
            const el = document.querySelector("[data-net-test-msg]");
            if (el) el.textContent = m;
        };
        try {
            const res = await fetch("/api/net/test", { method: "POST" });
            let body = {};
            try { body = await res.json(); } catch (e) { /* not JSON */ }
            if (res.status === 202) say(t("net_test_started", "testuję… (do 30 s)"));
            else if (res.status === 429) say(t("net_test_wait", "chwilę — spróbuj za kilka sekund"));
            else if (body && body.error === "busy") say(t("net_test_busy", "test już trwa"));
            else if (res.status === 403) say(t("net_test_forbidden", "test tylko z ekranu w aucie"));
            else say(t("net_test_failed", "nie udało się uruchomić testu"));
        } catch (e) { say(t("net_test_failed", "nie udało się uruchomić testu")); }
    },

    /** The row; '' without a payload (module off). Every value from the
     *  payload goes through _esc; numbers are type-checked. */
    netDiagRowHtml(nd, t) {
        t = t || ((k, d) => d);
        if (!nd || typeof nd !== "object") return "";
        const esc = Settings._esc;
        const up = (nd.uplink && typeof nd.uplink === "object") ? nd.uplink : {};
        const kinds = {
            usb: t("net_uplink_usb", "USB z telefonu"),
            bt: t("net_uplink_bt", "Bluetooth z telefonu"),
            other: t("net_uplink_other", "inne łącze"),
            none: t("net_uplink_none", "brak trasy domyślnej"),
        };
        const kind = Object.prototype.hasOwnProperty.call(kinds, up.kind) ? kinds[up.kind]
            : t("net_uplink_unknown", "jeszcze nie sprawdzono");
        const iface = typeof up.iface === "string" && up.iface
            ? ` <span style="color:var(--text-dim);font-family:monospace">(${esc(up.iface)})</span>` : "";
        const probe = (nd.probe && typeof nd.probe === "object") ? nd.probe : null;
        let inet = "";
        if (probe) {
            const why = {
                no_route: t("net_err_no_route", "brak trasy"),
                dns: t("net_err_dns", "DNS nie działa"),
                https: t("net_err_https", "HTTPS nie przechodzi"),
            };
            inet = probe.ok === true
                ? `<span style="color:#16a34a;font-weight:700">${esc(t("net_internet_yes", "internet: tak"))}</span>`
                : `<span style="color:#dc2626;font-weight:700">${esc(t("net_internet_no", "internet: nie"))}</span>`
                  + (why[probe.error] ? ` <span style="color:var(--text-mid)">(${esc(why[probe.error])})</span>` : "");
            // When the shown answer was measured — the probe only runs while
            // a phone uplink is connected, so an old "tak" must look old.
            if (typeof probe.checked_at === "number" && isFinite(probe.checked_at) && probe.checked_at > 0) {
                const c = new Date(probe.checked_at * 1000);
                const chm = String(c.getHours()).padStart(2, "0") + ":" + String(c.getMinutes()).padStart(2, "0");
                inet += ` <span data-net-checked style="color:var(--text-dim)">${esc(t("net_checked_at", "sprawdzono {time}").replace("{time}", chm))}</span>`;
            }
        }
        const rows = Settings._netServices.map(([key, name, envVar]) => {
            const sv = (nd.services && typeof nd.services === "object" && nd.services[key]) || {};
            const keySet = sv.key_set === true;
            const res = keySet ? sv.result : "no_key";
            const ok = res === "ok";
            const color = ok ? "#16a34a" : (res === "untested" || res == null ? "var(--text-dim)"
                : (res === "no_key" ? "#d97706" : "#dc2626"));
            const keyTxt = keySet ? t("net_key_yes", "klucz: tak") : t("net_key_no", "klucz: nie");
            const fix = keySet ? "" : ` <span style="color:var(--text-dim)">— ${esc(t("net_key_where", "wpisz {var} do /etc/bcm/bcm.env").replace("{var}", envVar))}</span>`;
            return `<div data-net-service="${esc(key)}" data-net-result="${esc(res || "untested")}" style="flex-basis:100%;padding-left:24px;display:flex;flex-wrap:wrap;gap:2px 8px">
                <span style="color:var(--text-mid);font-weight:700;min-width:120px">${esc(name)}</span>
                <span style="color:var(--text-mid)">${esc(keyTxt)}</span>
                <span style="color:${color};font-weight:700">${esc(Settings.netResultText(res, sv.http_code, t))}</span>${fix}
            </div>`;
        }).join("");
        const running = nd.test && nd.test.running === true;
        // After a finished test (test.at = when it ended, epoch s) say when;
        // a fresher message of our own click (429, busy…) wins.
        const doneAt = nd.test && typeof nd.test.at === "number" && isFinite(nd.test.at) ? nd.test.at * 1000 : 0;
        let msg = Settings._netTest.msg;
        if (running) msg = t("net_test_running", "testuję…");
        else if (doneAt && doneAt >= Settings._netTest.at) {
            const d = new Date(doneAt);
            const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
            msg = t("net_test_done", "ostatni test: {time}").replace("{time}", hm);
        }
        const btn = `<button data-net-test onclick="Settings.netTest()" ${running ? "disabled" : ""} style="margin-left:auto;padding:4px 10px;border-radius:8px;font-size:11px;font-weight:700;background:var(--card-border);color:var(--text-mid);border:none">${esc(t("net_test", "Test"))}</button>`;
        const color = probe ? (probe.ok === true ? "#16a34a" : "#dc2626") : "var(--text-dim)";
        return `<div data-net-diag style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">public</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("net_diag", "Internet i usługi"))}:</span>
            <span style="color:var(--text-mid)">${esc(kind)}</span>${iface}${inet ? " · " + inet : ""}${btn}
            <span data-net-test-msg style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(msg)}</span>
            ${rows}
        </div>`;
    },

    // The phone mounted in the car (USB/adb, src/network/car_phone.py).
    // data.car_phone = web_viewer._car_phone_summary(net.car_phone), or null
    // while the module is not running (production config: no row).
    _carPhoneColors: {
        connected: "#16a34a",
        tethering: "var(--color-primary)",
        no_device: "#d97706",                       // amber: plug in / unlock
        unauthorized: "#d97706",
        no_adb: "#dc2626",
        adb_error: "#dc2626",
        failed: "#dc2626",
    },
    _carPhoneRetryAt: 0,

    /** "Ponów" in the car phone row (POST /api/car_phone/retry; the server
     *  rate-limits too — 429 — this only swallows double taps). */
    async carPhoneRetry() {
        const now = Date.now();
        if (now - Settings._carPhoneRetryAt < 3000) return;
        Settings._carPhoneRetryAt = now;
        try {
            await fetch("/api/car_phone/retry", { method: "POST" });
        } catch (e) { /* offline kiosk: the backend retries on its own */ }
    },

    // "Czujniki telefonu" (modules.phone_sensors): SensorServer stream per
    // sensor type (frames/s over 10 s), the last light reading and its age,
    // the sensors forward, and "Test" (10 s count, verdict + what to do).
    // data.phone_sensors from web_viewer._phone_sensors_summary, or null with
    // the module off (no row).
    _sensorsTest: { msg: "", at: 0 },

    /** "Test" (POST /api/phone_sensors/test — loopback only, 1 per 12 s on
     *  the server; the verdict arrives in data.phone_sensors.test ~10 s later). */
    async sensorsTest() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const now = Date.now();
        if (now - Settings._sensorsTest.at < 2000) return;
        Settings._sensorsTest.at = now;
        const say = (m) => {
            Settings._sensorsTest.msg = m;
            const el = document.querySelector("[data-sensors-test-msg]");
            if (el) el.textContent = m;
        };
        try {
            const res = await fetch("/api/phone_sensors/test", { method: "POST" });
            let body = {};
            try { body = await res.json(); } catch (e) { /* not JSON */ }
            if (res.status === 202) say(t("sensors_test_started", "testuję… (10 s)"));
            else if (res.status === 429) say(t("sensors_test_wait", "chwilę — spróbuj za kilka sekund"));
            else if (body && body.error === "busy") say(t("sensors_test_busy", "test już trwa"));
            else if (body && body.error === "disabled") say(t("sensors_test_disabled", "moduł czujników nie działa"));
            else if (res.status === 403) say(t("sensors_test_forbidden", "test tylko z ekranu w aucie"));
            else say(t("sensors_test_failed", "nie udało się uruchomić testu"));
        } catch (e) { say(t("sensors_test_failed", "nie udało się uruchomić testu")); }
    },

    /** The verdict of the last test and what to do about it. */
    sensorsVerdictText(res, t) {
        t = t || ((k, d) => d);
        const verdicts = {
            ok: t("sensors_verdict_ok", "wszystko działa"),
            no_forward: t("sensors_verdict_no_forward", "brak połączenia z telefonem (forward „sensors”)"),
            no_data: t("sensors_verdict_no_data", "SensorServer nic nie wysyła"),
            no_accel: t("sensors_verdict_no_accel", "brak akcelerometru"),
            no_light: t("sensors_verdict_no_light", "brak odczytów światła"),
            low_rate: t("sensors_verdict_low_rate", "akcelerometr za wolny"),
        };
        const hints = {
            car_phone: t("sensors_hint_car_phone", "włącz moduł „Telefon w aucie” (car_phone)"),
            restart: t("sensors_hint_restart", "włącz modules.phone_sensors w konfiguracji i zrestartuj BCM"),
            phone: t("sensors_hint_phone", "podłącz telefon kablem USB i zezwól na debugowanie USB"),
            app: t("sensors_hint_app", "uruchom SensorServer: Local Host, port 8080, Start; zezwól na pracę w tle"),
            accel: t("sensors_hint_accel", "w SensorServer zaznacz akcelerometr"),
            light: t("sensors_hint_light", "w SensorServer zaznacz czujnik światła i zezwól na pracę w tle (bez optymalizacji baterii); nie zasłaniaj górnej krawędzi ekranu"),
            light_refused: t("sensors_hint_light_refused", "telefon odrzuca czujnik światła — sprawdź go w SensorServer i zrestartuj BCM"),
            rate: t("sensors_hint_rate", "w SensorServer ustaw częstotliwość próbkowania 10000 µs (100 Hz)"),
        };
        if (!res || typeof res !== "object" || !Object.prototype.hasOwnProperty.call(verdicts, res.verdict)) {
            return { text: "", hint: "", ok: false };
        }
        const hint = Object.prototype.hasOwnProperty.call(hints, res.hint) ? hints[res.hint] : "";
        return { text: verdicts[res.verdict], hint, ok: res.verdict === "ok" };
    },

    /** The row; '' without a payload (module off). Every value from the
     *  payload goes through _esc; numbers are type-checked. */
    sensorsRowHtml(ps, t) {
        t = t || ((k, d) => d);
        if (!ps || typeof ps !== "object") return "";
        const esc = Settings._esc;
        const num = (v) => (typeof v === "number" && isFinite(v)) ? v : null;
        const states = {
            disabled: t("sensors_state_disabled", "wyłączone"),
            waiting_forward: t("sensors_state_waiting", "czeka na telefon"),
            connecting: t("sensors_state_connecting", "łączę…"),
            streaming: t("sensors_state_streaming", "działa"),
            stale: t("sensors_state_stale", "brak akcelerometru"),
            error: t("sensors_state_error", "błąd — ponowię"),
        };
        const state = typeof ps.state === "string" ? ps.state : "unknown";
        const label = Object.prototype.hasOwnProperty.call(states, state) ? states[state] : state;
        const types = (ps.types && typeof ps.types === "object") ? ps.types : {};
        const light = types.light && typeof types.light === "object" ? types.light : {};
        const lightOk = light.active === true;
        const color = state === "streaming" ? (lightOk ? "#16a34a" : "#d97706")
            : (state === "stale" && lightOk ? "#d97706"
                : (state === "error" || state === "waiting_forward" ? "#dc2626" : "var(--text-dim)"));
        const hz = (key, name) => {
            const ty = types[key] && typeof types[key] === "object" ? types[key] : {};
            const v = num(ty.hz);
            const txt = ty.subscribed === true || (v !== null && v > 0)
                ? `${v === null ? 0 : Math.round(v)} Hz` : "—";
            return `<span data-sensors-type="${esc(key)}" style="color:var(--text-mid)">${esc(name)} ${esc(txt)}</span>`;
        };
        const lux = num(ps.lux);
        const age = num(ps.lux_age_s);
        let luxTxt = t("sensors_light_none", "światło: brak odczytu");
        if (lux !== null) {
            luxTxt = t("sensors_light", "światło: {lux} lx").replace("{lux}", String(Math.round(lux)));
            if (age !== null) {
                const a = age < 60 ? `${Math.round(age)} s` : (age < 3600 ? `${Math.round(age / 60)} min` : `${Math.round(age / 3600)} h`);
                luxTxt += " " + t("sensors_light_age", "({age} temu)").replace("{age}", a);
            }
        }
        const facts = [
            hz("accel", t("sensors_accel", "akcelerometr")),
            hz("gyro", t("sensors_gyro", "żyroskop")),
            `<span data-sensors-lux style="color:var(--text-mid)">${esc(luxTxt)}</span>`,
        ].join(" · ");
        const lines = [];
        const fwd = ps.forward && typeof ps.forward === "object" ? ps.forward : null;
        if (fwd && fwd.ok !== true) {
            lines.push(fwd.error === "missing"
                ? t("sensors_fwd_missing", "car_phone nie ma forwardu „sensors” — włącz modules.phone_sensors w konfiguracji i zrestartuj BCM")
                : t("sensors_fwd_down", "forward „sensors” nie działa — podłącz telefon albo naciśnij „Ponów” w wierszu „Telefon w aucie”"));
        } else if (!fwd && state === "waiting_forward") {
            lines.push(t("sensors_hint_car_phone", "włącz moduł „Telefon w aucie” (car_phone)"));
        }
        if (state === "error" && typeof ps.error === "string" && ps.error) {
            lines.push(ps.error);
        }
        if (light.refused === true) {
            lines.push(t("sensors_light_refused", "telefon odrzuca czujnik światła — BCM nie prosi o niego aż do restartu"));
        }
        if (ps.mode === "split") {
            lines.push(t("sensors_mode_split", "osobne połączenie dla każdego czujnika (telefon odrzucił wspólne)"));
        }
        const running = ps.test && ps.test.running === true;
        const res = ps.test && ps.test.result && typeof ps.test.result === "object" ? ps.test.result : null;
        let verdictHtml = "";
        if (res) {
            const v = Settings.sensorsVerdictText(res, t);
            if (v.text) {
                const fr = res.frames && typeof res.frames === "object" ? res.frames : {};
                const n = (k) => Number.isInteger(fr[k]) ? fr[k] : 0;
                let detail = t("sensors_test_frames", "ramki w 10 s: akcelerometr {a}, żyroskop {g}, światło {l}")
                    .replace("{a}", String(n("accel"))).replace("{g}", String(n("gyro"))).replace("{l}", String(n("light")));
                const lmin = num(res.lux_min);
                const lmax = num(res.lux_max);
                if (lmin !== null && lmax !== null) {
                    detail += " · " + t("sensors_test_lux", "światło {min}–{max} lx")
                        .replace("{min}", String(Math.round(lmin))).replace("{max}", String(Math.round(lmax)));
                } else if (res.light_steady === true && num(res.lux) !== null) {
                    // On-change sensor in steady light: no frame in 10 s,
                    // the last reading still holds (not a failure).
                    const la = num(res.lux_age_s);
                    detail += " · " + t("sensors_test_steady", "światło stałe — ostatni odczyt {lux} lx, {age} s temu")
                        .replace("{lux}", String(Math.round(res.lux)))
                        .replace("{age}", la === null ? "?" : String(Math.round(la)));
                }
                verdictHtml = `<div data-sensors-verdict="${esc(res.verdict)}" style="flex-basis:100%;padding-left:24px;display:flex;flex-wrap:wrap;gap:2px 8px">
                    <span style="color:${v.ok ? "#16a34a" : "#dc2626"};font-weight:700">${esc(t("sensors_test_result", "test: {verdict}").replace("{verdict}", v.text))}</span>
                    <span style="color:var(--text-dim)">${esc(detail)}</span>
                    ${v.hint ? `<span data-sensors-hint style="flex-basis:100%;color:var(--text-mid)">${esc(v.hint)}</span>` : ""}
                </div>`;
            }
        }
        let msg = Settings._sensorsTest.msg;
        if (running) msg = t("sensors_test_running", "testuję… (10 s)");
        else if (res && typeof res.ts === "number" && res.ts * 1000 >= Settings._sensorsTest.at) msg = "";
        const btn = `<button data-sensors-test onclick="Settings.sensorsTest()" ${running ? "disabled" : ""} style="margin-left:auto;padding:4px 10px;border-radius:8px;font-size:11px;font-weight:700;background:var(--card-border);color:var(--text-mid);border:none">${esc(t("sensors_test", "Test"))}</button>`;
        const hintsHtml = lines.map((l) => `<span data-sensors-line style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(l)}</span>`).join("");
        return `<div data-phone-sensors="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">sensors</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("phone_sensors", "Czujniki telefonu"))}:</span>
            <span style="color:${color};font-weight:700">${esc(label)}</span>
            <span style="color:var(--text-mid)">${facts}</span>${btn}
            ${hintsHtml}
            <span data-sensors-test-msg style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(msg)}</span>
            ${verdictHtml}
        </div>`;
    },

    /** One info row "Telefon w aucie: <stan> <ip> · 78% 31 °C · GPS · hotspot"
     *  plus, for a known problem, what to do (never the raw adb/nmcli
     *  error). '' without a payload. Inline styles only (Tailwind is
     *  precompiled); every value goes through _esc and numbers are checked
     *  for type before they are drawn. */
    carPhoneRowHtml(cp, t) {
        t = t || ((k, d) => d);
        if (!cp || typeof cp !== "object") return "";
        const esc = Settings._esc;
        const state = typeof cp.state === "string" ? cp.state : "unknown";
        const labels = {
            disabled: t("car_phone_disabled", "wyłączony"),
            no_adb: t("car_phone_no_adb", "brak adb"),
            adb_error: t("car_phone_adb_error", "błąd adb — ponowię"),
            no_device: t("car_phone_no_device", "brak telefonu na USB"),
            unauthorized: t("car_phone_unauthorized", "zezwól na debugowanie USB"),
            tethering: t("car_phone_tethering", "włączam tethering USB…"),
            connected: t("car_phone_connected", "połączono"),
            failed: t("car_phone_failed", "błąd — ponowię"),
        };
        const net = Settings._internetBits(cp, t);
        const label = net.lost ? t("net_connected_no_internet", "połączono, bez internetu")
            : (Object.prototype.hasOwnProperty.call(labels, state) ? labels[state] : state);
        const color = net.lost ? "#d97706" : (Settings._carPhoneColors[state] || "var(--text-dim)");
        const mono = (v) => `<span style="color:var(--text-mid);font-family:monospace">${esc(v)}</span>`;
        const dim = (v) => `<span style="color:var(--text-dim)">${esc(v)}</span>`;
        const parts = [];
        if (state === "connected" && cp.ip) {
            parts.push(mono(cp.ip) + (cp.iface ? " " + dim(`(${cp.iface})`) : ""));
        }
        const facts = [];
        if (Number.isInteger(cp.battery_pct) && cp.battery_pct >= 0 && cp.battery_pct <= 100) {
            const plug = cp.charging === true ? " ⚡" : (cp.full === true ? " ✓" : "");
            facts.push(`${cp.battery_pct}%${plug}`);
        }
        // heat: the module's own hysteresis (warn/critical_temp_c from the
        // config) — the row does not second-guess the thresholds.
        const hot = cp.heat === "warning" || cp.heat === "danger";
        if (typeof cp.temp_c === "number" && isFinite(cp.temp_c)) {
            facts.push(`${Math.round(cp.temp_c)} °C`);
        }
        if (net.fact) facts.push(net.fact);
        if (cp.gps_forward === true) facts.push(t("car_phone_gps", "GPS"));
        if (cp.hotspot_active === true) {
            const n = Number.isInteger(cp.hotspot_clients) ? ` (${cp.hotspot_clients})` : "";
            facts.push(t("car_phone_hotspot_on", "hotspot") + n);
        } else if (cp.hotspot_active === false) {
            facts.push(t("car_phone_hotspot_off", "hotspot wył."));
        }
        if (facts.length) {
            parts.push(`<span style="color:${hot ? "#dc2626" : "var(--text-mid)"}">${esc(facts.join(" · "))}</span>`);
        }
        const hints = {
            authorize: t("car_phone_hint_authorize", "odblokuj telefon i zaznacz „Zawsze zezwalaj” dla debugowania USB"),
            pin_serial: t("car_phone_hint_pin_serial", "kilka telefonów na USB — wpisz network.car_phone.serial"),
            tether_blocked: t("car_phone_hint_tether_blocked", "telefon nie włącza tetheringu USB — włącz go ręcznie albo sprawdź operatora"),
            aa_usb_probe: t("car_phone_hint_aa_usb_probe", "autoapp przełącza telefon w tryb Android Auto — przebuduj z BCM_AA_USB=0"),
            install_adb: t("car_phone_hint_install_adb", "zainstaluj adb: sudo apt install adb"),
        };
        const hintText = (typeof cp.hint === "string" && Object.prototype.hasOwnProperty.call(hints, cp.hint))
            ? hints[cp.hint] : "";
        // The internet hint carries its own markup (escaped in _internetBits).
        const hint = net.hint
            ? `<span data-car-phone-hint data-net-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${net.hint}</span>`
            : (hintText
                ? `<span data-car-phone-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(hintText)}</span>` : "");
        const retry = (state === "failed" || state === "adb_error")
            ? `<button data-car-phone-retry onclick="Settings.carPhoneRetry()" style="margin-left:auto;padding:4px 10px;border-radius:8px;font-size:11px;font-weight:700;background:var(--card-border);color:var(--text-mid);border:none">${esc(t("car_phone_retry", "Ponów"))}</button>` : "";
        return `<div data-car-phone-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">phone_android</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("car_phone", "Telefon w aucie"))}:</span>
            <span style="color:${color};font-weight:700">${esc(label)}</span>${parts.length ? " " + parts.join(" ") : ""}${retry}${hint}
        </div>`;
    },

    // The Termux agent on the car phone (src/network/car_phone_agent.py).
    // data.car_phone_agent = web_viewer._car_phone_agent_summary(...), or
    // null while the module is not running (production config: no row).
    _carPhoneAgentColors: {
        ok: "#16a34a",
        waiting_forward: "var(--color-primary)",
        unpaired: "#d97706",                        // amber: user action needed
        no_secret: "#d97706",
        error: "#dc2626",
        bad_signature: "#dc2626",
    },
    _carPhoneAgentPairAt: 0,
    // Reasons after which a (re)pair can help — the code input is shown.
    _carPhoneAgentPairReasons: ["secret_mismatch", "agent_reset", "pairing_closed", "bad_code"],

    /** Is the pairing form shown for this payload? Unpaired, or an agent
     *  that answers but does not know our secret. */
    carPhoneAgentCanPair(ag) {
        if (!ag || typeof ag !== "object") return false;
        if (ag.state === "unpaired") return true;
        return ag.state === "error" && typeof ag.reason === "string"
            && Settings._carPhoneAgentPairReasons.indexOf(ag.reason) >= 0;
    },

    /** "Sparuj": the one-time code the phone printed (python
     *  ~/bcm_agent/bcm_agent.py --pair) goes to POST /api/car_phone_agent/pair
     *  (loopback only, rate-limited on the server). Only the code and the
     *  confirmation flag travel — the secret never passes through the
     *  browser. The button's data-confirm marks "Sparuj mimo to". Double
     *  taps are swallowed; the outcome shows in the row via update(). */
    async carPhoneAgentPair(btn) {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const input = document.querySelector("[data-car-phone-agent-code]");
        const msg = document.querySelector("[data-car-phone-agent-msg]");
        const say = (text) => { if (msg) msg.textContent = text; };
        const code = input && typeof input.value === "string" ? input.value.replace(/\s+/g, "") : "";
        if (!/^[0-9]{10}$/.test(code)) {
            say(t("car_phone_agent_code_hint", "wpisz 10 cyfr kodu z telefonu"));
            return;
        }
        const now = Date.now();
        if (now - Settings._carPhoneAgentPairAt < 3000) return;
        Settings._carPhoneAgentPairAt = now;
        const confirm = !!(btn && btn.dataset && btn.dataset.confirm === "1");
        try {
            const res = await fetch("/api/car_phone_agent/pair", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ code, confirm }),
            });
            let out = {};
            try { out = await res.json(); } catch (e) { /* not JSON */ }
            if (res.ok) {
                if (input) input.value = "";   // lets update() redraw the row again
                say(t("car_phone_agent_pairing", "paruję…"));
            } else {
                const errors = {
                    confirm_needed: t("car_phone_agent_err_confirm", "potwierdź: Sparuj mimo to"),
                    already_paired: t("car_phone_agent_err_paired", "już sparowany"),
                    no_forward: t("car_phone_agent_err_no_forward", "telefon niepodłączony"),
                    untrusted: t("car_phone_agent_err_untrusted", "na porcie odpowiada coś innego"),
                    "too many requests": t("car_phone_agent_err_wait", "chwilę — spróbuj za kilka sekund"),
                };
                const key = out && typeof out.error === "string" ? out.error : "";
                say(Object.prototype.hasOwnProperty.call(errors, key)
                    ? errors[key] : t("car_phone_agent_err", "nie udało się — spróbuj ponownie"));
            }
        } catch (e) { say(t("car_phone_agent_err", "nie udało się — spróbuj ponownie")); }
    },

    /** While the driver types the code, the row must not be redrawn (the
     *  OSK writes into the very input element it attached to). */
    carPhoneAgentTyping(slot) {
        const input = slot && slot.querySelector ? slot.querySelector("[data-car-phone-agent-code]") : null;
        if (!input) return false;
        return document.activeElement === input || (typeof input.value === "string" && input.value !== "");
    },

    /** The same slot when BCM itself sends through the LTE modem
     *  (src/network/modem_agent.py): "SMS przez modem: działa · zasięg 60%".
     *  Nothing to pair; for a modem problem — the command that names it. */
    modemAgentRowHtml(ag, t) {
        const esc = Settings._esc;
        const labels = {
            unknown: t("modem_agent_unknown", "sprawdzam modem"),
            ok: t("car_phone_agent_ok", "działa"),
            searching: t("modem_agent_searching", "szuka sieci"),
            no_modem: t("modem_agent_no_modem", "nie widać modemu"),
            no_sim: t("modem_agent_no_sim", "brak karty SIM"),
            pin: t("modem_agent_pin", "karta czeka na PIN"),
            denied: t("modem_agent_denied", "sieć odrzuca kartę"),
            error: t("modem_agent_error", "błąd modemu"),
            no_mmcli: t("modem_agent_no_mmcli", "brak ModemManagera"),
        };
        const known = Object.prototype.hasOwnProperty.call(labels, ag.modem_state);
        // The sending module itself in trouble wins over a healthy modem.
        const state = ag.state === "error" ? "error" : (known ? ag.modem_state : "unknown");
        const color = state === "ok" ? "#22c55e"
            : (state === "unknown" || state === "searching" ? "#d97706" : "#dc2626");
        const signal = state === "ok" && typeof ag.signal === "number" && isFinite(ag.signal)
            ? ` <span style="color:var(--text-mid)">${esc(t("modem_agent_signal", "zasięg"))} ${Math.round(ag.signal)}%</span>` : "";
        const refused = ag.reason === "config_refused"
            ? t("car_phone_agent_hint_config_refused", "agent odrzucił konfigurację — sprawdź crash_detection.sms") : "";
        const hintText = refused || (color === "#dc2626"
            ? t("modem_agent_hint", "sprawdź: sudo bash /opt/bcm/config/scripts/bcm-lte-setup.sh --check") : "");
        const hint = hintText
            ? `<span data-car-phone-agent-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(hintText)}</span>` : "";
        return `<div data-modem-agent-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">sms</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("modem_agent_title", "SMS przez modem"))}:</span>
            <span style="color:${color};font-weight:700">${esc(labels[state])}</span>${signal}${hint}
        </div>`;
    },

    /** One info row "Agent w telefonie: <stan> · v1.0.0 · SIM · kontakt 14:03"
     *  plus, for a known problem, what to do (never the raw error text) and
     *  "Sparuj" only while the agent is unpaired. '' without a payload.
     *  Inline styles only (Tailwind is precompiled); every value is escaped
     *  and numbers are type-checked before they are drawn. */
    carPhoneAgentRowHtml(ag, t) {
        t = t || ((k, d) => d);
        if (!ag || typeof ag !== "object") return "";
        if (ag.transport === "modem") return Settings.modemAgentRowHtml(ag, t);
        const esc = Settings._esc;
        const state = typeof ag.state === "string" ? ag.state : "unknown";
        const labels = {
            disabled: t("car_phone_agent_disabled", "wyłączony"),
            no_secret: t("car_phone_agent_no_secret", "brak sekretu"),
            waiting_forward: t("car_phone_agent_waiting_forward", "czeka na telefon"),
            unpaired: t("car_phone_agent_unpaired", "niesparowany"),
            ok: t("car_phone_agent_ok", "działa"),
            error: t("car_phone_agent_error", "błąd — ponowię"),
            bad_signature: t("car_phone_agent_bad_signature", "obca odpowiedź — nie ufam"),
        };
        const label = Object.prototype.hasOwnProperty.call(labels, state) ? labels[state] : state;
        const color = Settings._carPhoneAgentColors[state] || "var(--text-dim)";
        const facts = [];
        if (typeof ag.version === "string" && /^[0-9A-Za-z.+-]{1,16}$/.test(ag.version)) {
            facts.push("v" + ag.version);
        }
        if (ag.sim_ready === true) facts.push(t("car_phone_agent_sim_ok", "SIM"));
        else if (ag.sim_ready === false) facts.push(t("car_phone_agent_sim_missing", "brak SIM"));
        // „Zadzwoń 112” from the car phone (plan H, path B): ready only with
        // the toggle on, a working su and (test mode) a test number. Shown
        // only when the phone was told about 112 (call112_mode known) — with
        // modules.call112 off the agent says "not capable" by design.
        if (ag.call112_capable === true) {
            facts.push(ag.call112_mode === "test" ? t("car_phone_agent_112_ok_test", "112: gotowy (test)")
                : t("car_phone_agent_112_ok", "112: gotowy"));
        } else if (ag.call112_capable === false && ag.call112_enabled === true) {
            facts.push(t("car_phone_agent_112_no", "112: niegotowy (su / numer testowy)"));
        }
        if (typeof ag.last_ok_ts === "number" && isFinite(ag.last_ok_ts) && ag.last_ok_ts > 0) {
            const d = new Date(ag.last_ok_ts * 1000);
            const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
            facts.push(t("car_phone_agent_last", "kontakt") + " " + hm);
        }
        const factsHtml = facts.length
            ? ` <span style="color:var(--text-mid)">${esc(facts.join(" · "))}</span>` : "";
        // What to do: by the module's reason code first, then by state.
        const hints = {
            no_secret: t("car_phone_agent_hint_no_secret", "wpisz BCM_CAR_PHONE_AGENT_SECRET do /etc/bcm/bcm.env i zrestartuj BCM"),
            unpaired: t("car_phone_agent_hint_unpaired", "w Termuxie: python ~/bcm_agent/bcm_agent.py --pair, wpisz kod i Sparuj"),
            bad_signature: t("car_phone_agent_hint_bad_signature", "na porcie agenta odpowiada coś innego — sprawdź telefon"),
            pairing_closed: t("car_phone_agent_hint_pairing_closed", "brak kodu w telefonie — wygeneruj nowy: python ~/bcm_agent/bcm_agent.py --pair"),
            bad_code: t("car_phone_agent_hint_bad_code", "zły kod — sprawdź: cat ~/.config/bcm_agent/PAIRING"),
            secret_mismatch: t("car_phone_agent_hint_secret_mismatch", "agent ma inny sekret — wygeneruj kod w telefonie (--pair) i sparuj ponownie"),
            agent_reset: t("car_phone_agent_hint_agent_reset", "agent nie zna już sekretu — jeśli nie reinstalowałeś Termuxa, na porcie 8765 odpowiada inna aplikacja; sprawdź telefon"),
            clock_skew: t("car_phone_agent_hint_clock_skew", "zegar telefonu i BCM różni się o ponad minutę"),
            no_answer: t("car_phone_agent_hint_no_answer", "agent nie odpowiada — czy Termux z bcm_agent.py działa?"),
            config_pending: t("car_phone_agent_hint_config_pending", "telefon ma starą konfigurację — ponowię"),
            config_refused: t("car_phone_agent_hint_config_refused", "agent odrzucił konfigurację — sprawdź crash_detection.sms"),
            agent_outdated: t("car_phone_agent_hint_agent_outdated", "agent w telefonie jest starszy niż BCM — skopiuj nowy tools/car_phone/termux/bcm_agent.py do ~/bcm_agent/ i zrestartuj go (pkill -f bcm_agent.py)"),
        };
        const has = (k) => typeof k === "string" && k !== "" && Object.prototype.hasOwnProperty.call(hints, k);
        let hintText = "";
        if (has(ag.reason)) hintText = hints[ag.reason];
        else if (state !== "error" && has(state)) hintText = hints[state];
        const hint = hintText
            ? `<span data-car-phone-agent-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(hintText)}</span>` : "";
        // The pairing form: code input + "Sparuj" ("Sparuj mimo to" after a
        // proven pairing — needs_confirm). No data in the inline handler;
        // the confirmation flag is a fixed data attribute.
        let pair = "";
        if (Settings.carPhoneAgentCanPair(ag)) {
            const confirm = ag.needs_confirm === true;
            const btnLabel = confirm ? t("car_phone_agent_pair_anyway", "Sparuj mimo to")
                : t("car_phone_agent_pair", "Sparuj");
            pair = `<span data-car-phone-agent-form style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">
                <input data-car-phone-agent-code type="tel" inputmode="numeric" maxlength="10" autocomplete="off" placeholder="${esc(t("car_phone_agent_code", "kod z telefonu"))}" style="width:130px;padding:6px 8px;border-radius:8px;font-size:13px;letter-spacing:1px;background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
                <button data-car-phone-agent-pair data-confirm="${confirm ? "1" : "0"}" onclick="Settings.carPhoneAgentPair(this)" style="padding:7px 14px;border-radius:8px;font-size:12px;font-weight:700;background:${confirm ? "#d97706" : "var(--card-border)"};color:${confirm ? "#fff" : "var(--text-mid)"};border:none">${esc(btnLabel)}</button>
                <span data-car-phone-agent-msg style="color:var(--text-mid)"></span>
            </span>`;
        }
        return `<div data-car-phone-agent-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">sms</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("car_phone_agent", "Agent w telefonie"))}:</span>
            <span style="color:${color};font-weight:700">${esc(label)}</span>${factsHtml}${hint}${pair}
        </div>`;
    },

    // SMS po stłuczce (src/safety/crash_sms.py). data.crash_sms =
    // web_viewer._crash_sms_summary(crash.sms_state), or null while the
    // module is not running (production config: no section at all). Phone
    // numbers are NEVER in the payload: the editor fetches them from the
    // loopback-only GET /api/crash/recipients.
    _crash: { recipients: ["", "", ""], loaded: false, loading: false, msg: "",
              testArmAt: 0, testMsg: "", saveAt: 0, listening: false },
    // The on-screen keyboard has no "+": the field holds the digits after it.
    _crashDigitsRe: /^[1-9][0-9]{7,14}$/,
    _crashTestArmMs: 6000,
    // The confirming tap must come this long after the arming one: a
    // bounced / double tap (two clicks a few ms apart) must not send a REAL
    // SMS to everybody.
    _crashTestMinGapMs: 700,

    /** Pure: the typed fields → {numbers: ["+48…"], bad: index|-1, reason}.
     *  Spaces and dashes are dropped, a leading "+" or "00" is accepted,
     *  empty fields are skipped; at most 3 (there are only 3 fields).
     *  Exactly 9 digits is refused (reason "no_cc"): that is a Polish number
     *  typed without 48, and "+" + those digits would be another country
     *  (601234567 → +60 Malaysia). A "48" number must have 9 digits after
     *  it. The server checks the same. */
    crashParseRecipients(fields) {
        const numbers = [];
        const list = Array.isArray(fields) ? fields.slice(0, 3) : [];
        for (let i = 0; i < list.length; i++) {
            let v = typeof list[i] === "string" ? list[i].replace(/[\s-]/g, "") : "";
            if (!v) continue;
            if (v.startsWith("+")) v = v.slice(1);
            else if (v.startsWith("00")) v = v.slice(2);
            if (!Settings._crashDigitsRe.test(v)) return { numbers: [], bad: i, reason: "" };
            if (v.length === 9) return { numbers: [], bad: i, reason: "no_cc" };
            if (v.startsWith("48") && v.length !== 11) return { numbers: [], bad: i, reason: "" };
            const num = "+" + v;
            if (numbers.indexOf(num) < 0) numbers.push(num);
        }
        return { numbers, bad: -1, reason: "" };
    },

    /** Pure: a saved number as the field shows it (the "+" is printed in
     *  front of the field): "+48601234567" → "48 601 234 567", so the
     *  country code is visible; others as plain digits. */
    crashFieldText(num) {
        if (typeof num !== "string") return "";
        const d = num.replace(/^\+/, "");
        if (!/^[0-9]{1,15}$/.test(d)) return "";
        const m = d.match(/^48([0-9]{3})([0-9]{3})([0-9]{3})$/);
        return m ? `48 ${m[1]} ${m[2]} ${m[3]}` : d;
    },

    /** Fetch the recipients once per Settings visit (kiosk only — the
     *  route refuses network clients). */
    async crashLoad(force) {
        const c = Settings._crash;
        if ((c.loaded && !force) || c.loading) return;
        c.loading = true;
        try {
            const res = await fetch("/api/crash/recipients");
            if (res.ok) {
                const data = await res.json();
                const list = Array.isArray(data.recipients) ? data.recipients : [];
                c.recipients = [0, 1, 2].map((i) => Settings.crashFieldText(list[i]));
                c.loaded = true;
                Settings._crashFillInputs();
            }
        } catch (e) { /* offline kiosk — the fields stay empty */ }
        c.loading = false;
    },

    _crashFillInputs() {
        if (typeof document === "undefined") return;
        document.querySelectorAll("[data-crash-rcpt]").forEach((input) => {
            const i = Number(input.getAttribute("data-crash-rcpt"));
            if (Number.isInteger(i) && i >= 0 && i < 3 && document.activeElement !== input) {
                input.value = Settings._crash.recipients[i] || "";
            }
        });
    },

    _crashSay(sel, text) {
        const node = typeof document !== "undefined" ? document.querySelector(sel) : null;
        if (node) node.textContent = text;
    },

    /** "Zapisz odbiorców": validated here and again on the server. */
    async crashSaveRecipients() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const c = Settings._crash;
        const now = Date.now();
        if (now - c.saveAt < 1500) return;
        c.saveAt = now;
        const parsed = Settings.crashParseRecipients(c.recipients);
        const badMsg = (i, reason) => (reason === "no_cc"
            ? t("crash_rcpt_no_cc", "Numer {i}: dopisz 48 na początku (np. 48601234567)")
            : t("crash_rcpt_bad", "Numer {i}: wpisz numer z kierunkowym kraju, np. 48601234567"))
            .replace("{i}", () => String(i + 1));
        if (parsed.bad >= 0) {
            c.msg = badMsg(parsed.bad, parsed.reason);
            Settings._crashSay("[data-crash-msg]", c.msg);
            return;
        }
        try {
            const res = await fetch("/api/crash/recipients", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ recipients: parsed.numbers }),
            });
            let out = {};
            try { out = await res.json(); } catch (e) { /* not JSON */ }
            if (res.ok) {
                c.msg = out.persisted === false
                    ? t("crash_rcpt_not_persisted", "Zapisano, ale nie na dysku — po restarcie znikną")
                    : t("crash_rcpt_saved", "Zapisano ({n})").replace("{n}", () => String(parsed.numbers.length));
            } else if (res.status === 403) {
                c.msg = t("crash_kiosk_only", "Tylko z ekranu w aucie");
            } else if (res.status === 429) {
                c.msg = t("crash_wait", "Chwilę — spróbuj za kilka sekund");
            } else if (out && out.error === "bad_number" && Number.isInteger(out.index)
                       && out.index >= 0 && out.index < 3) {
                c.msg = badMsg(out.index, out.hint === "no_cc" ? "no_cc" : "");
            } else {
                c.msg = t("crash_rcpt_refused", "Nie zapisano — sprawdź numery");
            }
        } catch (e) {
            c.msg = t("crash_rcpt_refused", "Nie zapisano — sprawdź numery");
        }
        Settings._crashSay("[data-crash-msg]", c.msg);
    },

    /** "Wyślij testowy SMS": two taps (the first arms for 6 s) because it
     *  sends a REAL SMS to every recipient — that is the point: only a
     *  test confirmed in "wysłane" lets crash SMS leave test mode. */
    async crashTest() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const c = Settings._crash;
        const now = Date.now();
        if (!c.testArmAt || now - c.testArmAt > Settings._crashTestArmMs) {
            c.testArmAt = now;
            c.testMsg = "";
            Settings._crashRedrawRow();
            // Back to "Wyślij testowy SMS" when the confirmation lapses.
            setTimeout(() => Settings._crashRedrawRow(), Settings._crashTestArmMs + 50);
            return;
        }
        // A bounce of the arming tap is not a confirmation.
        if (now - c.testArmAt < Settings._crashTestMinGapMs) return;
        c.testArmAt = 0;
        c.testMsg = t("crash_test_sending", "wysyłam…");
        Settings._crashRedrawRow();
        try {
            const res = await fetch("/api/crash/test", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ confirm: true }),
            });
            let out = {};
            try { out = await res.json(); } catch (e) { /* not JSON */ }
            const errors = {
                no_recipients: t("crash_test_no_recipients", "najpierw zapisz odbiorców"),
                not_running: t("crash_test_no_agent", "wysyłanie SMS-ów nie działa"),
                busy: t("crash_test_busy", "test już w drodze"),
                config_pending: t("crash_test_config_pending", "nowi odbiorcy jeszcze niezapisani — spróbuj za chwilę"),
                "too many requests": t("crash_wait", "Chwilę — spróbuj za kilka sekund"),
            };
            const key = out && typeof out.error === "string" ? out.error : "";
            if (res.ok) c.testMsg = t("crash_test_queued", "przekazano do wysłania");
            else if (res.status === 403) c.testMsg = t("crash_kiosk_only", "Tylko z ekranu w aucie");
            else c.testMsg = Object.prototype.hasOwnProperty.call(errors, key)
                ? errors[key] : t("crash_test_failed", "nie udało się");
        } catch (e) {
            c.testMsg = t("crash_test_failed", "nie udało się");
        }
        Settings._crashRedrawRow();
    },

    _crashRedrawRow() {
        if (typeof document === "undefined") return;
        const slot = document.querySelector("[data-crash-sms-slot]");
        const data = (typeof DataStore !== "undefined" && DataStore.getAll) ? DataStore.getAll() : {};
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        if (slot) slot.innerHTML = Settings.crashSmsRowHtml(data && data.crash_sms, t);
    },

    /** One delegated listener set for the section (data-* attributes, no
     *  data in inline handlers). Installed once on document. */
    crashListen() {
        const c = Settings._crash;
        if (c.listening || typeof document === "undefined" || !document.addEventListener) return;
        c.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest ? e.target.closest("[data-crash-save],[data-crash-test]") : null;
            if (!el) return;
            if (el.hasAttribute("data-crash-save")) Settings.crashSaveRecipients();
            else Settings.crashTest();
        });
        document.addEventListener("input", (e) => {
            const el = e.target;
            if (!el || !el.getAttribute) return;
            const i = Number(el.getAttribute("data-crash-rcpt"));
            if (el.hasAttribute("data-crash-rcpt") && Number.isInteger(i) && i >= 0 && i < 3) {
                Settings._crash.recipients[i] = String(el.value || "").slice(0, 20);
            }
        });
    },

    // Alarm na postoju (src/safety/parking_guard.py). data.parking_guard =
    // web_viewer._parking_guard_summary(park.state), or null while the module
    // is not running (production config: no row). The alarm itself runs ON
    // THE CAR PHONE (the Termux agent); this row shows its state and sends
    // "Uzbrój" / "Rozbrój" to the loopback-only /api/parking_guard/* routes.
    // Disarming needs owner proof: the owner's phone connected to BCM, or the
    // 6-digit TOTP code from the owner's authenticator app (checked by the
    // phone — never stored, logged or kept in the page after the request).
    _park: { listening: false, sentAt: 0, msg: "" },
    _parkColors: {
        armed: "#16a34a", log_only: "#d97706", arming: "var(--color-primary)",
        alarm: "#dc2626", disarmed: "var(--text-mid)",
    },
    _parkArmable: ["disarmed"],
    _parkDisarmable: ["arming", "armed", "alarm", "log_only"],

    /** While the driver types the code (the field has focus), the row must
     *  not be redrawn: the OSK writes into the very input element it
     *  attached to. Only focus counts — a half-typed code left in an
     *  unfocused field must not freeze the row on a stale state (e.g.
     *  still "ALARM" after the phone disarmed); update() carries the typed
     *  digits over into the redrawn field instead. */
    parkingGuardTyping(slot) {
        const input = slot && slot.querySelector ? slot.querySelector("[data-park-code]") : null;
        if (!input) return false;
        return typeof document !== "undefined" && document.activeElement === input;
    },

    /** The row "Postój: uzbrojony · od 19.11 03:12 · bateria 64%" plus the
     *  last event, what is missing (TOTP, numbers, owner phone), the outcome
     *  of the last command, and Uzbrój / Rozbrój. '' without a payload.
     *  Inline styles only; every value escaped / type-checked. */
    parkingGuardRowHtml(pg, t) {
        t = t || ((k, d) => d);
        if (!pg || typeof pg !== "object") return "";
        const esc = Settings._esc;
        const has = (obj, k) => typeof k === "string" && Object.prototype.hasOwnProperty.call(obj, k);
        const labels = {
            unknown: t("park_unknown", "brak danych z telefonu"),
            off: t("park_off", "wyłączony w telefonie"),
            disarmed: t("park_disarmed", "rozbrojony"),
            arming: t("park_arming", "uzbrajanie"),
            armed: t("park_armed", "uzbrojony"),
            alarm: t("park_alarm", "ALARM"),
            log_only: t("park_log_only", "uzbrojony — tylko log, bez SMS"),
        };
        const state = has(labels, pg.state) ? pg.state : "unknown";
        const color = Settings._parkColors[state] || "var(--text-dim)";
        const facts = [];
        const since = Settings._crashFmtTime(pg.since);
        if (since && state !== "unknown" && state !== "off") facts.push(t("park_since", "od") + " " + since);
        if (state === "arming") {
            const at = Settings._crashFmtTime(pg.arm_at);
            if (at) facts.push(t("park_arm_at", "uzbroi się o") + " " + at.slice(-5));
        }
        // The entry window: the phone saw motion and alarms at this time
        // unless the owner's phone connects or the code is typed.
        const entry = Settings._crashFmtTime(pg.entry_until);
        if (entry && state === "armed") facts.push(t("park_entry", "wykryto ruch — alarm bez rozbrojenia o") + " " + entry.slice(-5));
        if (Number.isInteger(pg.battery_pct) && pg.battery_pct >= 0 && pg.battery_pct <= 100) {
            facts.push(t("park_battery", "bateria") + " " + pg.battery_pct + "%");
        }
        if (pg.light === true) facts.push(t("park_light", "oszczędzanie baterii"));
        // Switched off on BCM while armed: not an owner proof — the phone
        // keeps guarding until "Rozbrój" (owner's phone or code).
        if (pg.off_pending === true) facts.push(t("park_off_pending", "wyłączony w BCM — pilnuje do rozbrojenia przez właściciela"));
        const evLabels = {
            tilt: t("park_ev_tilt", "przechył"),
            shake: t("park_ev_shake", "wstrząs"),
            power: t("park_ev_power", "zasilanie bez telefonu właściciela"),
            low_battery: t("park_ev_low_battery", "niska bateria — rozbrojony"),
            home: t("park_ev_home", "dom — bez uzbrojenia"),
            cabin: t("park_ev_cabin", "ruch w kabinie"),
            crash_holdoff: t("park_ev_crash_holdoff", "wypadek / 112 — bez uzbrojenia przez 6 h"),
        };
        const ev = pg.last_event;
        let evHtml = "";
        if (ev && typeof ev === "object" && has(evLabels, ev.kind)) {
            const when = Settings._crashFmtTime(ev.ts);
            const logged = ev.logged_only === true ? " (" + t("park_logged_only", "tylko log") + ")" : "";
            // red = a real alarm; amber = only logged (log_only week); grey = home
            const evColor = ev.kind === "home" || ev.kind === "crash_holdoff" ? "var(--text-mid)" : (ev.logged_only === true ? "#d97706" : "#dc2626");
            evHtml = `<span data-park-event="${esc(ev.kind)}" style="color:${evColor};flex-basis:100%;padding-left:24px">${esc(t("park_last_event", "Ostatnie zdarzenie") + ": " + evLabels[ev.kind] + (when ? " " + when : "") + logged)}</span>`;
        }
        // What is missing / wrong — what to do, never raw error text.
        const hints = [];
        const errHints = {
            no_agent: t("park_hint_no_agent", "agent w telefonie nie działa — patrz wiersz „Agent w telefonie”"),
            agent_outdated: t("park_hint_outdated", "agent w telefonie jest za stary — skopiuj nowy tools/car_phone/termux/bcm_agent.py (≥ 1.2.0)"),
            no_answer: t("park_hint_no_answer", "telefon nie odpowiada"),
            agent_error: t("park_hint_agent_error", "telefon nie podał stanu — ponowię"),
        };
        if (has(errHints, pg.error)) hints.push(errHints[pg.error]);
        if (state !== "unknown" && state !== "off") {
            if (pg.totp_ready === false) hints.push(t("park_hint_totp", "brak kodu TOTP — w Termuxie: python ~/bcm_agent/bcm_agent.py --park-setup"));
            if (pg.numbers_n === 0) hints.push(t("park_hint_numbers", "brak numerów do SMS — parking_guard.numbers w config/local.yaml"));
        }
        if (pg.owner_known === false) hints.push(t("park_hint_owner", "telefon właściciela nieznany — parking_guard.owner_macs w config/local.yaml"));
        // The owner's address is connected but without the HFP link that
        // proves it (a bare connection can be spoofed): code or SMS only.
        if (pg.bt_proof === false) hints.push(t("park_hint_no_bt", "bez Bluetooth telefon właściciela nie rozbraja — tylko kod albo SMS PARK OFF"));
        if (pg.owner_unproven === true) hints.push(t("park_hint_unproven", "telefon właściciela połączony bez HFP — to nie dowód; Rozbrój kodem"));
        const hintHtml = hints.length
            ? `<span data-park-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(hints.join(" · "))}</span>` : "";
        // The outcome of the last Uzbrój / Rozbrój (from the module).
        const cmdErrors = {
            bad_code: t("park_err_bad_code", "zły kod"),
            code_used: t("park_err_code_used", "kod już użyty — poczekaj na następny"),
            rate_limited: t("park_err_rate", "za dużo złych kodów — spróbuj za godzinę"),
            no_totp: t("park_err_no_totp", "w telefonie nie ma sekretu TOTP"),
            low_battery: t("park_err_low_battery", "bateria telefonu za niska"),
            parking_guard_off: t("park_err_off", "alarm wyłączony w telefonie"),
            no_agent: t("park_err_no_agent", "agent w telefonie nie działa"),
            agent_outdated: t("park_err_outdated", "agent w telefonie jest za stary"),
            no_answer: t("park_err_no_answer", "telefon nie odpowiada"),
            owner_required: t("park_err_owner", "połącz telefon właściciela albo wpisz kod"),
            crash_holdoff: t("park_err_crash_holdoff", "po wypadku / 112 alarm nie uzbraja się przez 6 h"),
        };
        let cmdText = Settings._park.msg || "";
        const cmd = pg.cmd;
        if (!cmdText && cmd && typeof cmd === "object" && (cmd.action === "arm" || cmd.action === "disarm")) {
            if (cmd.ok === true) cmdText = cmd.action === "arm" ? t("park_cmd_armed", "uzbrajanie przyjęte") : t("park_cmd_disarmed", "rozbrojono");
            else cmdText = has(cmdErrors, cmd.error) ? cmdErrors[cmd.error] : t("park_err", "nie udało się");
        }
        // Buttons (data-* + one delegated listener, parkListen()).
        const btn = (attr, label, bg, fg) => `<button ${attr} style="padding:7px 14px;border-radius:8px;font-size:12px;font-weight:700;background:${bg};color:${fg};border:none">${esc(label)}</button>`;
        let actions = "";
        if (Settings._parkArmable.indexOf(state) >= 0) {
            actions = btn("data-park-arm", t("park_arm", "Uzbrój"), "var(--card-border)", "var(--text-mid)");
        } else if (Settings._parkDisarmable.indexOf(state) >= 0) {
            const code = pg.owner_connected === true ? ""
                : `<input data-park-code type="tel" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="${esc(t("park_code", "kod TOTP"))}" style="width:96px;padding:6px 8px;border-radius:8px;font-size:13px;letter-spacing:1px;background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">`;
            actions = code + btn("data-park-disarm", t("park_disarm", "Rozbrój"), "#d97706", "#fff");
        }
        const actionsHtml = actions || cmdText
            ? `<span data-park-actions style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">${actions}<span data-park-msg style="color:var(--text-mid)">${esc(cmdText)}</span></span>` : "";
        const factsHtml = facts.length ? ` <span style="color:var(--text-mid)">· ${esc(facts.join(" · "))}</span>` : "";
        return `<div data-park-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">local_parking</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("park_title", "Postój"))}:</span>
            <span style="color:${color};font-weight:700">${esc(labels[state])}</span>${factsHtml}${evHtml}${hintHtml}${actionsHtml}
        </div>`;
    },

    _parkSay(text) {
        Settings._park.msg = text;
        const node = typeof document !== "undefined" ? document.querySelector("[data-park-msg]") : null;
        if (node) node.textContent = text;
    },

    /** POST one command; the answer only says "handed to the module" — the
     *  phone's verdict arrives with the next payload (cmd). */
    async parkSend(action) {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const now = Date.now();
        if (now - Settings._park.sentAt < 1500) return;
        const body = {};
        if (action === "disarm") {
            const input = typeof document !== "undefined" ? document.querySelector("[data-park-code]") : null;
            if (input) {
                const code = typeof input.value === "string" ? input.value.replace(/\s+/g, "") : "";
                if (!/^[0-9]{6}$/.test(code)) {
                    Settings._parkSay(t("park_code_hint", "wpisz 6 cyfr kodu z aplikacji"));
                    return;
                }
                body.code = code;
                input.value = "";       // the code is not kept in the page
            }
        }
        Settings._park.sentAt = now;
        try {
            const res = await fetch(`/api/parking_guard/${action === "arm" ? "arm" : "disarm"}`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            let out = {};
            try { out = await res.json(); } catch (e) { /* not JSON */ }
            const errors = {
                owner_required: t("park_err_owner", "połącz telefon właściciela albo wpisz kod"),
                not_running: t("park_err_not_running", "moduł nie działa"),
                moving: t("park_err_moving", "auto jedzie — uzbrój na postoju"),
                bad_code_format: t("park_code_hint", "wpisz 6 cyfr kodu z aplikacji"),
                "too many requests": t("park_err_wait", "chwilę — spróbuj za kilka sekund"),
            };
            const key = out && typeof out.error === "string" ? out.error : "";
            if (res.ok) Settings._parkSay(t("park_sent", "przekazano do telefonu…"));
            else if (res.status === 403) Settings._parkSay(t("crash_kiosk_only", "Tylko z ekranu w aucie"));
            else Settings._parkSay(Object.prototype.hasOwnProperty.call(errors, key)
                ? errors[key] : t("park_err", "nie udało się"));
        } catch (e) {
            Settings._parkSay(t("park_err", "nie udało się"));
        }
        // The module's verdict (cmd) replaces the local message on the next redraw.
        setTimeout(() => { Settings._park.msg = ""; }, 4000);
    },

    /** One delegated click listener for the row (installed once). */
    parkListen() {
        const p = Settings._park;
        if (p.listening || typeof document === "undefined" || !document.addEventListener) return;
        p.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest ? e.target.closest("[data-park-arm],[data-park-disarm]") : null;
            if (!el) return;
            Settings.parkSend(el.hasAttribute("data-park-arm") ? "arm" : "disarm");
        });
    },

    // Traccar (src/network/traccar.py). data.traccar =
    // web_viewer._traccar_summary(traccar.state), or null while the module
    // does not run (no row). Never the URL or the device id: host name,
    // id_set and an 8-character fingerprint only. Every value escaped.
    _traccar: { msg: "", sentAt: 0, listening: false },

    traccarRowKey(tr) {
        return JSON.stringify(tr || null) + "|" + Settings._traccar.msg;
    },

    traccarRowHtml(tr, t) {
        t = t || ((k, d) => d);
        if (!tr || typeof tr !== "object") return "";
        const esc = Settings._esc;
        const has = (obj, k) => typeof k === "string" && Object.prototype.hasOwnProperty.call(obj, k);
        const ag = tr.agent && typeof tr.agent === "object" ? tr.agent : null;
        let state, color;
        if (!tr.url_ok || !tr.id_set) { state = "not_configured"; color = "#d97706"; }
        else if (tr.error === "no_agent") { state = "no_agent"; color = "#dc2626"; }
        else if (tr.error === "agent_outdated") { state = "agent_outdated"; color = "#d97706"; }
        else if (!ag) { state = "unknown"; color = "var(--text-dim)"; }
        else if (!ag.enabled || !ag.configured) { state = "pending"; color = "#d97706"; }
        else if (ag.last_error) { state = "error"; color = "#dc2626"; }
        else { state = "ok"; color = "#16a34a"; }
        const labels = {
            not_configured: t("traccar_not_configured", "nie skonfigurowany"),
            no_agent: t("traccar_no_agent", "wysyłanie nie działa"),
            agent_outdated: t("traccar_outdated", "agent za stary"),
            unknown: t("traccar_unknown", "brak danych"),
            pending: t("traccar_pending", "czeka na konfigurację"),
            error: t("traccar_error", "błąd wysyłki"),
            ok: t("traccar_ok", "działa"),
        };
        const facts = [];
        if (tr.url_host) facts.push(tr.url_host);
        if (ag) {
            const modes = { drive: t("traccar_mode_drive", "jazda"), park: t("traccar_mode_park", "postój") };
            if (has(modes, ag.mode)) facts.push(modes[ag.mode]);
            const sent = Settings._crashFmtTime(ag.last_sent_ts);
            facts.push(t("traccar_last_sent", "ostatni punkt") + ": " + (sent || "—"));
            if (Number.isInteger(ag.queue_n) && ag.queue_n > 0) facts.push(t("traccar_queue", "w kolejce") + ": " + ag.queue_n);
            if (ag.paused_low_battery) facts.push(t("traccar_low_battery", "bateria < 10% — tylko alarmy"));
        }
        const hints = [];
        const errLabels = {
            tls: t("traccar_e_tls", "błąd certyfikatu HTTPS"),
            dns: t("traccar_e_dns", "nie znaleziono serwera (DNS)"),
            connect: t("traccar_e_connect", "brak połączenia z serwerem"),
            timeout: t("traccar_e_timeout", "serwer nie odpowiada"),
            redirect: t("traccar_e_redirect", "przekierowanie — w nginx brak auth_request off;"),
            http_4xx: t("traccar_e_4xx", "serwer odrzuca zapytanie (4xx)"),
            http_5xx: t("traccar_e_5xx", "błąd serwera (5xx) — Traccar nie działa?"),
            unknown_device: t("traccar_e_unknown", "Traccar nie zna identyfikatora — dodaj urządzenie"),
            no_position: t("traccar_e_no_position", "brak pozycji z GPS"),
            storage: t("traccar_e_storage", "nie zapisano kolejki"),
            network: t("traccar_e_network", "błąd sieci"),
        };
        if (state === "error" && has(errLabels, ag.last_error)) hints.push(errLabels[ag.last_error]);
        if (!tr.url_ok) hints.push(t("traccar_hint_url", "ustaw traccar.url (https://…) w config/local.yaml"));
        if (!tr.id_set) hints.push(t("traccar_hint_id", "wpisz BCM_TRACCAR_DEVICE_ID do /etc/bcm/bcm.env"));
        if (state === "agent_outdated") hints.push(t("traccar_hint_outdated", "skopiuj nowy tools/car_phone/termux/bcm_agent.py (≥ 1.6.0)"));
        if (state === "no_agent") hints.push(t("traccar_hint_no_agent", "włącz moduł modem_agent (SMS i Traccar przez modem LTE)"));
        if (ag && tr.id_fp && ag.id_fp && ag.id_fp !== tr.id_fp) hints.push(t("traccar_hint_fp", "inny identyfikator niż w ustawieniach — czeka na synchronizację"));
        const cmd = tr.cmd && typeof tr.cmd === "object" ? tr.cmd : null;
        let msg = Settings._traccar.msg;
        if (!msg && cmd) {
            const cmdLabels = {
                pending: t("traccar_cmd_pending", "wysyłam…"),
                sent: t("traccar_cmd_sent", "przyjęte — punkt w kolejce"),
                failed: t("traccar_cmd_failed", "wysyłka odmówiona"),
            };
            if (has(cmdLabels, cmd.state)) msg = cmdLabels[cmd.state] + (cmd.state === "failed" && cmd.error ? " (" + cmd.error + ")" : "");
        }
        const canSend = tr.url_ok && tr.id_set;
        const btn = canSend
            ? `<button data-traccar-send style="margin-left:auto;padding:4px 10px;border-radius:8px;font-size:11px;font-weight:700;background:var(--card-border);color:var(--text-mid);border:none">${esc(t("traccar_send", "Wyślij pozycję teraz"))}</button>` : "";
        const factsHtml = facts.length ? ` <span style="color:var(--text-mid)">· ${esc(facts.join(" · "))}</span>` : "";
        const hintHtml = hints.length
            ? `<span data-traccar-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(hints.join(" · "))}</span>` : "";
        return `<div data-traccar-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">share_location</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("traccar_title", "Traccar"))}:</span>
            <span style="color:${color};font-weight:700">${esc(labels[state])}</span>${factsHtml}${btn}${hintHtml}
            <span data-traccar-msg style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(msg)}</span>
        </div>`;
    },

    _traccarSay(text) {
        Settings._traccar.msg = text;
        const node = typeof document !== "undefined" ? document.querySelector("[data-traccar-msg]") : null;
        if (node) node.textContent = text;
    },

    async traccarSend() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const now = Date.now();
        if (now - Settings._traccar.sentAt < 1500) return;
        Settings._traccar.sentAt = now;
        try {
            const res = await fetch("/api/traccar/send", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: "{}",
            });
            let out = {};
            try { out = await res.json(); } catch (e) { /* not JSON */ }
            const key = out && typeof out.error === "string" ? out.error : "";
            const errors = {
                not_running: t("traccar_err_not_running", "moduł nie działa"),
                not_configured: t("traccar_not_configured", "nie skonfigurowany"),
                busy: t("traccar_err_busy", "poprzednia prośba jeszcze trwa"),
                "too many requests": t("traccar_err_wait", "chwilę — spróbuj za kilkanaście sekund"),
            };
            if (res.ok) Settings._traccarSay(t("traccar_cmd_pending", "wysyłam…"));
            else if (res.status === 403) Settings._traccarSay(t("crash_kiosk_only", "Tylko z ekranu w aucie"));
            else Settings._traccarSay(Object.prototype.hasOwnProperty.call(errors, key) ? errors[key] : t("traccar_err", "nie udało się"));
        } catch (e) {
            Settings._traccarSay(t("traccar_err", "nie udało się"));
        }
        // The module's verdict (cmd) replaces the local message afterwards.
        setTimeout(() => { Settings._traccar.msg = ""; }, 4000);
    },

    /** One delegated click listener for the row (installed once). */
    traccarListen() {
        const tc = Settings._traccar;
        if (tc.listening || typeof document === "undefined" || !document.addEventListener) return;
        tc.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest ? e.target.closest("[data-traccar-send]") : null;
            if (el) Settings.traccarSend();
        });
    },

    // Pilot WWW (src/dashboard/web_pilot.py). data.web_pilot =
    // PilotPairing.summary(): {devices, names, pairing, pairing_seq, locked}
    // or null (pilot off: no row). The PIN itself is shown by
    // components/pilot_pin.js; here only the address, the paired phones and
    // "Odłącz wszystkie" (POST /api/pilot/kiosk/forget_all, kiosk only).
    _pilot: { msg: "", listening: false, confirmUntil: 0 },

    pilotRowKey(wp) {
        if (!wp || typeof wp !== "object") return "null";
        return JSON.stringify([wp.devices, wp.names, wp.locked, wp.pan_ip]) + "|" + Settings._pilot.msg;
    },

    pilotRowHtml(wp, t) {
        t = t || ((k, d) => d);
        if (!wp || typeof wp !== "object") return "";
        Settings._pilotLast = wp;       // the arm/confirm redraw reuses it
        if (typeof document !== "undefined") Settings.pilotListen();
        const esc = Settings._esc;
        const n = Number.isInteger(wp.devices) && wp.devices >= 0 ? wp.devices : 0;
        const names = Array.isArray(wp.names) ? wp.names.filter((x) => typeof x === "string").slice(0, 8) : [];
        const color = n > 0 ? "#16a34a" : "var(--text-mid)";
        const state = n > 0
            ? t("pilot_paired", "sparowane telefony") + ": " + n
            : t("pilot_none", "brak sparowanych telefonów");
        const facts = names.length ? ` <span style="color:var(--text-mid)">· ${esc(names.join(", "))}</span>` : "";
        const locked = wp.locked ? `<span style="color:#dc2626;font-weight:700">· ${esc(t("pilot_locked", "parowanie zablokowane (błędne kody)"))}</span>` : "";
        // Bluetooth tethering: the phone reaches BCM at its bnep0 address too.
        const panIp = typeof wp.pan_ip === "string" && /^[0-9.]{7,15}$/.test(wp.pan_ip) ? wp.pan_ip : "";
        const pan = panIp
            ? `<span style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(t("pilot_hint_pan", "albo przez Bluetooth (tethering)"))}: <span style="font-family:monospace;color:var(--text-mid)">http://${esc(panIp)}:5002/pilot</span></span>` : "";
        const confirm = Date.now() < Settings._pilot.confirmUntil;
        const btn = n > 0
            ? `<button data-pilot-forget style="margin-left:auto;padding:4px 10px;border-radius:8px;font-size:11px;font-weight:700;background:${confirm ? "#dc2626" : "var(--card-border)"};color:${confirm ? "#fff" : "var(--text-mid)"};border:none">${esc(confirm ? t("pilot_forget_confirm", "Na pewno? Stuknij znowu") : t("pilot_forget", "Odłącz wszystkie"))}</button>` : "";
        return `<div data-pilot-row style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">settings_remote</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("pilot_title", "Pilot WWW"))}:</span>
            <span style="color:${color};font-weight:700">${esc(state)}</span>${facts}${locked}${btn}
            <span style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(t("pilot_hint", "w telefonie (Wi-Fi auta) otwórz http://10.0.0.1:5002/pilot — przyciski, touchpad i klawiatura"))}</span>${pan}
            <span data-pilot-msg style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(Settings._pilot.msg)}</span>
        </div>`;
    },

    async pilotForget() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const pl = Settings._pilot;
        const node = () => (typeof document !== "undefined" ? document.querySelector("[data-pilot-row]") : null);
        if (Date.now() >= pl.confirmUntil) {
            // First tap only arms the button (no browser dialogs in the kiosk).
            pl.confirmUntil = Date.now() + 4000;
            pl.msg = "";
            const row = node();
            if (row && row.parentNode) row.outerHTML = Settings.pilotRowHtml(Settings._pilotLast, t);
            setTimeout(() => {
                const r = node();
                if (r && r.parentNode) r.outerHTML = Settings.pilotRowHtml(Settings._pilotLast, t);
            }, 4100);
            return;
        }
        pl.confirmUntil = 0;
        try {
            const res = await fetch("/api/pilot/kiosk/forget_all", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
            });
            pl.msg = res.ok ? t("pilot_forgot", "Wszystkie telefony odłączone")
                : (res.status === 403 ? t("crash_kiosk_only", "Tylko z ekranu w aucie") : t("pilot_err", "nie udało się"));
        } catch (e) {
            pl.msg = t("pilot_err", "nie udało się");
        }
        const msgNode = typeof document !== "undefined" ? document.querySelector("[data-pilot-msg]") : null;
        if (msgNode) msgNode.textContent = pl.msg;
        setTimeout(() => { pl.msg = ""; }, 4000);
    },

    _pilotLast: null,

    pilotListen() {
        const pl = Settings._pilot;
        if (pl.listening || typeof document === "undefined" || !document.addEventListener) return;
        pl.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest ? e.target.closest("[data-pilot-forget]") : null;
            if (el) Settings.pilotForget();
        });
    },

    // Ostatni postój (src/location/last_park.py). data.last_park =
    // web_viewer._last_park_summary(park.last_position) or null. The kiosk
    // has no back button, so the map link is shown as text (the clickable
    // one is on /trips in the phone's browser).
    lastParkRowHtml(lp, t) {
        t = t || ((k, d) => d);
        if (!lp || typeof lp !== "object") return "";
        const esc = Settings._esc;
        const num = (v, lo, hi) => typeof v === "number" && isFinite(v) && v >= lo && v <= hi;
        if (!num(lp.lat, -90, 90) || !num(lp.lon, -180, 180)) return "";
        const when = Settings._crashFmtTime(lp.ts) || "—";
        const coords = lp.lat.toFixed(5) + ", " + lp.lon.toFixed(5);
        const url = typeof lp.osm_url === "string" && lp.osm_url.indexOf("https://www.openstreetmap.org/") === 0 ? lp.osm_url : "";
        return `<div data-last-park style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:var(--text-mid)">local_parking</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("last_park_title", "Ostatni postój"))}:</span>
            <span style="color:var(--text-primary);font-weight:700">${esc(when)}</span>
            <span style="color:var(--text-mid);font-family:monospace">${esc(coords)}</span>
            ${url ? `<span data-last-park-url style="flex-basis:100%;padding-left:24px;color:var(--text-dim);font-family:monospace;word-break:break-all">${esc(t("last_park_map", "mapa"))}: ${esc(url)}</span>` : ""}
            <span style="flex-basis:100%;padding-left:24px;color:var(--text-dim)">${esc(t("last_park_trips_hint", "link do mapy i nawigacji: strona /trips w telefonie"))}</span>
        </div>`;
    },

    // Czuwanie kabiny (src/safety/cabin_watch.py). data.cabin_watch =
    // web_viewer._cabin_watch_summary(park.cabin_state), or null while the
    // module is not running (production config: no row). The watch runs ON
    // THE CAR PHONE (front camera, photos stay there); this row only shows
    // its state and the last event — read-only, no buttons, never a photo.
    _cabinColors: {
        watching: "#16a34a", pending: "#dc2626", idle: "var(--text-mid)",
        off: "var(--text-dim)", unknown: "var(--text-dim)",
    },

    /** The row "Czuwanie kabiny: czuwa · kamera gotowa · zdjęcia 3 (2.1 MB)"
     *  plus the last event and what is missing. '' without a payload.
     *  Inline styles only; every value escaped / type-checked. */
    cabinWatchRowHtml(cw, t) {
        t = t || ((k, d) => d);
        if (!cw || typeof cw !== "object") return "";
        const esc = Settings._esc;
        const has = (obj, k) => typeof k === "string" && Object.prototype.hasOwnProperty.call(obj, k);
        const labels = {
            unknown: t("cabin_unknown", "brak danych z telefonu"),
            off: t("cabin_off", "wyłączone w telefonie"),
            idle: t("cabin_idle", "czeka na uzbrojenie postoju"),
            watching: t("cabin_watching", "czuwa"),
            pending: t("cabin_pending", "ruch w kabinie"),
        };
        const state = has(labels, cw.state) ? cw.state : "unknown";
        const color = Settings._cabinColors[state] || "var(--text-dim)";
        const cameraLabels = {
            ok: t("cabin_cam_ok", "kamera gotowa"),
            light_mode: t("cabin_cam_light_mode", "kamera wyłączona: oszczędzanie baterii"),
            low_battery: t("cabin_cam_low_battery", "kamera wyłączona: bateria poniżej 30%"),
            no_temp: t("cabin_cam_no_temp", "kamera wyłączona: brak temperatury baterii"),
            cold: t("cabin_cam_cold", "kamera wyłączona: za zimno (< 0 °C)"),
            hot: t("cabin_cam_hot", "kamera wyłączona: za gorąco (> 45 °C)"),
            charging_hot: t("cabin_cam_charging_hot", "kamera wyłączona: ładowanie przy ≥ 40 °C"),
            no_space: t("cabin_cam_no_space", "kamera wyłączona: mało miejsca w telefonie"),
            no_front_camera: t("cabin_cam_no_front", "brak przedniej kamery — uprawnienie Aparat dla Termux:API?"),
            bad_path: t("cabin_cam_bad_path", "kamera wyłączona: zły katalog zdjęć"),
            in_call: t("cabin_cam_in_call", "kamera wyłączona: trwa rozmowa 112"),
        };
        const facts = [];
        if (state === "pending") {
            const until = Settings._crashFmtTime(cw.entry_until);
            if (until) facts.push(t("cabin_until", "alarm bez rozbrojenia o") + " " + until.slice(-5));
        }
        if ((state === "watching" || state === "pending") && has(cameraLabels, cw.camera)) facts.push(cameraLabels[cw.camera]);
        if (Number.isInteger(cw.photos_n) && cw.photos_n >= 0) {
            const mb = typeof cw.photos_mb === "number" && isFinite(cw.photos_mb) && cw.photos_mb >= 0
                ? " (" + cw.photos_mb.toFixed(1) + " MB)" : "";
            facts.push(t("cabin_photos", "zdjęcia w telefonie") + ": " + cw.photos_n + mb);
        }
        if (Number.isInteger(cw.events_today) && cw.events_today > 0) facts.push(t("cabin_today", "dziś") + ": " + cw.events_today);
        if (cw.log_only === true && state !== "off" && state !== "unknown") facts.push(t("cabin_log_only", "tylko log, bez SMS"));
        // The last event: when, why, photos, the analysis, what happened.
        const reasonLabels = {
            door: t("cabin_r_door", "drzwi"), light: t("cabin_r_light", "światło"),
            shake: t("cabin_r_shake", "ruch"), tilt: t("cabin_r_tilt", "przechył"),
            power: t("cabin_r_power", "zapłon"),
        };
        const outcomeLabels = {
            pending: t("cabin_o_pending", "czeka na dowód właściciela"),
            alarm: t("cabin_o_alarm", "alarm — SMS do numerów alarmu"),
            owner: t("cabin_o_owner", "właściciel — zdjęcia usunięte"),
            off: t("cabin_o_off", "wyłączone — zdjęcia usunięte"),
            crash: t("cabin_o_crash", "wypadek / 112 — zdjęcia usunięte"),
            logged: t("cabin_o_logged", "tylko log"),
            limited: t("cabin_o_limited", "limit SMS — tylko log"),
            no_numbers: t("cabin_o_no_numbers", "brak numerów — bez SMS"),
            expired: t("cabin_o_expired", "agent nie działał — bez SMS"),
        };
        const verdictLabels = {
            change: t("cabin_v_change", "zmiana w kabinie"),
            no_change: t("cabin_v_no_change", "bez zmian na zdjęciach"),
            dark: t("cabin_v_dark", "zdjęcia ciemne"),
            skipped: t("cabin_v_skipped", "bez analizy"),
            error: t("cabin_v_error", "błąd analizy"),
        };
        const ev = cw.last_event;
        let evHtml = "";
        if (ev && typeof ev === "object" && has(outcomeLabels, ev.outcome)) {
            const parts = [];
            const when = Settings._crashFmtTime(ev.ts);
            const reasons = Array.isArray(ev.reasons) ? ev.reasons.filter((r) => has(reasonLabels, r)).map((r) => reasonLabels[r]) : [];
            if (reasons.length) parts.push(reasons.join(" + "));
            if (Number.isInteger(ev.photos) && ev.photos >= 0 && ev.photos <= 3) parts.push(t("cabin_ev_photos", "zdjęcia") + " " + ev.photos);
            if (has(verdictLabels, ev.verdict)) {
                const pct = typeof ev.changed_pct === "number" && isFinite(ev.changed_pct) ? " " + ev.changed_pct.toFixed(1) + "%" : "";
                parts.push(verdictLabels[ev.verdict] + (ev.verdict === "change" ? pct : ""));
            }
            if (has(cameraLabels, ev.camera) && ev.camera !== "ok") parts.push(cameraLabels[ev.camera]);
            parts.push(outcomeLabels[ev.outcome]);
            const evColor = ev.outcome === "alarm" || ev.outcome === "pending" ? "#dc2626"
                : (ev.outcome === "logged" || ev.outcome === "limited" ? "#d97706" : "var(--text-mid)");
            evHtml = `<span data-cabin-event="${esc(ev.outcome)}" style="color:${evColor};flex-basis:100%;padding-left:24px">${esc(t("cabin_last_event", "Ostatnie zdarzenie") + ": " + (when ? when + " — " : "") + parts.join(", "))}</span>`;
        }
        // What is missing / wrong — what to do, never raw error text.
        const hints = [];
        const errHints = {
            no_agent: t("cabin_hint_no_agent", "agent w telefonie nie działa — patrz wiersz „Agent w telefonie”"),
            agent_outdated: t("cabin_hint_outdated", "agent w telefonie jest za stary — skopiuj nowy tools/car_phone/termux/bcm_agent.py (≥ 1.3.0)"),
            no_answer: t("cabin_hint_no_answer", "telefon nie odpowiada"),
            agent_error: t("cabin_hint_agent_error", "telefon nie podał stanu — ponowię"),
        };
        if (has(errHints, cw.error)) hints.push(errHints[cw.error]);
        if (state !== "unknown" && state !== "off") {
            if (cw.pillow === false) hints.push(t("cabin_hint_pillow", "bez analizy zdjęć — w Termuxie: pkg install python-pillow"));
            if (cw.light_sensor === "none") hints.push(t("cabin_hint_light", "brak czujnika światła — tylko ruch, przechył i drzwi"));
        }
        const hintHtml = hints.length
            ? `<span data-cabin-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(hints.join(" · "))}</span>` : "";
        const factsHtml = facts.length ? ` <span style="color:var(--text-mid)">· ${esc(facts.join(" · "))}</span>` : "";
        return `<div data-cabin-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">photo_camera</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("cabin_title", "Czuwanie kabiny"))}:</span>
            <span style="color:${color};font-weight:700">${esc(labels[state])}</span>${factsHtml}${evHtml}${hintHtml}
        </div>`;
    },

    // Wybudzanie (src/power/remote_session.py, modules.remote_session — plan
    // E, wersja z buforem). data.remote_session =
    // web_viewer._remote_session_summary(power.remote_session), or null while
    // the module is not running (production: no row). Read-only: the
    // buttons live in the global banner (components/wake_banner.js); the
    // row says what woke the computer last, how many requests Nano #2
    // refused (and why) and whether the Nano is connected. The countdown
    // (lease_left_s) is NOT part of the row, so it is not redrawn every
    // second.
    _remoteColors: {
        session: "#f59e0b", ending: "var(--text-mid)", idle: "var(--text-mid)",
    },

    /** The row "Wybudzanie: czeka · ostatnie: drzwi 19.11 03:12 · odmowy
     *  Nano: 3 (ostatnio: limit)". '' without a payload. Inline styles only;
     *  every value whitelisted or type-checked, then escaped. */
    remoteSessionRowHtml(rs, t) {
        t = t || ((k, d) => d);
        if (!rs || typeof rs !== "object") return "";
        const esc = Settings._esc;
        const has = (obj, k) => typeof k === "string" && Object.prototype.hasOwnProperty.call(obj, k);
        const reasons = {
            ir: t("wake_r_ir", "telefon"), door: t("wake_r_door", "drzwi"),
            ext: t("wake_r_ext", "wejście EXT"),
        };
        const denials = {
            rate: t("wake_d_rate", "limit pobudek"), lowbatt: t("wake_d_lowbatt", "słaby bank"),
            holdoff: t("wake_d_holdoff", "zaraz po zgaszeniu"),
            state: t("wake_d_state", "komputer nie spał"),
        };
        const ended = {
            lease_end: t("wake_e_lease", "koniec dzierżawy"),
            released: t("wake_e_released", "uśpiony z ekranu"),
            idle: t("wake_e_idle", "bezczynność"),
            ignition: t("wake_e_ignition", "zapłon"),
            lost: t("wake_e_lost", "Nano przestał odpowiadać"),
        };
        const state = has(Settings._remoteColors, rs.state) ? rs.state : "idle";
        const color = Settings._remoteColors[state];
        let label;
        if (state === "session") {
            label = t("wake_state_session", "sesja") + ": " + (reasons[rs.reason] || "?");
        } else if (state === "ending") {
            label = t("wake_state_ending", "usypianie");
        } else {
            label = t("wake_state_idle", "czeka");
        }
        const facts = [];
        if (state === "session" && Number.isInteger(rs.hold_max_min) && rs.hold_max_min > 0) {
            const used = Number.isInteger(rs.holds_used_min) ? rs.holds_used_min : 0;
            facts.push(t("wake_holds", "przedłużenia") + ": " + used + "/" + rs.hold_max_min + " min");
        }
        if (state === "session" && Number.isInteger(rs.idle_suspend_min) && rs.idle_suspend_min > 0) {
            facts.push(t("wake_idle_after", "uśpienie po bezczynności") + " " + rs.idle_suspend_min + " min");
        }
        const last = rs.last_wake;
        if (last && typeof last === "object" && has(reasons, last.reason)) {
            const when = Settings._crashFmtTime(last.ts);
            facts.push(t("wake_last", "ostatnie") + ": " + reasons[last.reason] + (when ? " " + when : ""));
        }
        if (state !== "session" && has(ended, rs.ended)) {
            facts.push(t("wake_ended", "koniec sesji") + ": " + ended[rs.ended]);
        }
        const total = Number.isInteger(rs.denied_total) ? rs.denied_total : null;
        const lastNano = has(denials, rs.last_denied_nano) ? denials[rs.last_denied_nano] : "";
        if (total !== null) {
            facts.push(t("wake_denied", "odmowy Nano") + ": " + total + (total > 0 && lastNano ? " (" + t("wake_denied_last", "ostatnio") + ": " + lastNano + ")" : ""));
        } else if (Number.isInteger(rs.denied_seen) && rs.denied_seen > 0) {
            facts.push(t("wake_denied", "odmowy Nano") + ": " + rs.denied_seen);
        }
        const hints = [];
        if (rs.link === false) hints.push(t("wake_hint_link", "Nano #2 (sensor_hub) niepodłączony — port szeregowy"));
        // The repo's IR wake code is public — anyone could wake the PC.
        if (rs.ir_default === true) hints.push(t("wake_hint_ir_default", "kod IR z repozytorium — ustaw własny (WAKE_IR_ADDRESS / WAKE_IR_COMMAND przy make i w local.yaml)"));
        const cmd = rs.cmd;
        if (cmd && typeof cmd === "object" && cmd.ok === false) {
            const errs = {
                not_sent: t("wake_cmd_not_sent", "polecenie nie dotarło do Nano"),
                not_confirmed: t("wake_cmd_not_confirmed", "Nano nie potwierdził uśpienia"),
                hold_limit: t("wake_cmd_hold_limit", "wykorzystano limit przedłużeń"),
            };
            if (has(errs, cmd.error)) hints.push(errs[cmd.error]);
        }
        const hintHtml = hints.length
            ? `<span data-wake-hint style="color:#d97706;flex-basis:100%;padding-left:24px">${esc(hints.join(" · "))}</span>` : "";
        const factsHtml = facts.length ? ` <span style="color:var(--text-mid)">· ${esc(facts.join(" · "))}</span>` : "";
        return `<div data-wake-state="${esc(state)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">power_settings_new</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("wake_row_title", "Wybudzanie"))}:</span>
            <span style="color:${color};font-weight:700">${esc(label)}</span>${factsHtml}${hintHtml}
        </div>`;
    },

    /** What the row shows — the summary without the countdown. */
    remoteSessionRowKey(rs) {
        if (!rs || typeof rs !== "object") return "null";
        const copy = Object.assign({}, rs);
        delete copy.lease_left_s;
        return JSON.stringify(copy);
    },

    // Jasność ekranu (src/power/brightness.py, modules.auto_brightness).
    // data.auto_brightness = web_viewer._auto_brightness_summary(
    // display.brightness_state), or null while the module is not running
    // (production: no row). Auto / Ręczna, the slider
    // (display.dashboard.brightness) and "Ściemnianie: Programowe /
    // Sprzętowe (DDC/CI)" all go through the whitelisted POST /api/config
    // into local.yaml; the module applies them live (config.changed). The
    // DDC probe runs in BCM — the driver cannot run ddcutil from a terminal
    // in the car — and the row says why hardware dimming is unavailable.
    // data-* + ONE delegated listener (brightListen); the slider is never
    // redrawn under the finger.
    _bright: { listening: false, down: false, inputAt: 0, sentAt: 0, msg: "" },
    _brightColors: {
        auto: "var(--color-primary)", hold: "var(--text-mid)", manual: "var(--text-mid)",
        stale: "#d97706", no_source: "#d97706",
    },

    /** True while the driver drags the slider (pointer down, or an input
     *  event in the last 1.5 s). */
    brightDragging() {
        return Settings._bright.down || Date.now() - Settings._bright.inputAt < 1500;
    },

    _brightHas(obj, k) {
        return typeof k === "string" && Object.prototype.hasOwnProperty.call(obj, k);
    },

    _brightPct(v) {
        return Number.isInteger(v) && v >= 0 && v <= 100 ? v : null;
    },

    /** "Auto · 120 lx · 45%", "Ręczna — wraca do auto za 8 min · 70%", …
     *  Plain text (goes through textContent or _esc). */
    brightnessStatusText(ab, t) {
        t = t || ((k, d) => d);
        if (!ab || typeof ab !== "object") return "";
        const parts = [];
        const eff = ab.effective;
        if (eff === "auto") {
            let src = "";
            if (ab.source === "sensor") {
                src = t("bright_src_sensor", "czujnik światła");
                if (typeof ab.sensor_name === "string" && /^(BH1750@0x(23|5C)|VEML7700@0x10)$/.test(ab.sensor_name)) {
                    src += " " + ab.sensor_name.split("@")[0];
                }
            } else if (ab.source === "arduino") src = t("bright_src_arduino", "czujnik Arduino");
            else if (ab.source === "phone") src = t("bright_src_phone", "telefon");
            parts.push(t("bright_auto", "Auto") + (src ? " (" + src + ")" : ""));
        } else if (eff === "hold") {
            const n = Number.isInteger(ab.hold_left_min) && ab.hold_left_min > 0 ? ab.hold_left_min : null;
            parts.push(t("bright_hold", "Ręczna — wraca do auto za") + (n ? " " + n + " min" : ""));
        } else if (eff === "manual") {
            parts.push(t("bright_manual", "Ręczna"));
        } else if (eff === "stale") {
            parts.push(t("bright_stale", "czujnik światła nie odpowiada — trzymam ostatnią jasność"));
        } else {
            parts.push(t("bright_no_source", "brak czujnika światła — jasność ręczna"));
        }
        if (typeof ab.lux === "number" && isFinite(ab.lux) && ab.lux >= 0) {
            parts.push((ab.lux < 10 ? ab.lux.toFixed(1) : String(Math.round(ab.lux))) + " lx");
        }
        const pct = Settings._brightPct(ab.pct);
        if (pct !== null) parts.push(pct + "%");
        return parts.join(" · ");
    },

    /** The line under the dimming switch: probing / works / why not. */
    brightnessBackendText(ab, t) {
        t = t || ((k, d) => d);
        if (!ab || typeof ab !== "object") return "";
        const reasons = {
            no_ddcutil: t("bright_r_no_ddcutil", "brak programu ddcutil (sudo apt install ddcutil)"),
            no_i2c: t("bright_r_no_i2c", "brak /dev/i2c-* (sudo modprobe i2c-dev)"),
            no_display: t("bright_r_no_display", "monitor nie odpowiada przez DDC/CI"),
            no_vcp: t("bright_r_no_vcp", "monitor nie podaje jasności (VCP 10)"),
            timeout: t("bright_r_timeout", "ddcutil nie odpowiedział na czas"),
            write_failed: t("bright_r_write_failed", "monitor przestał przyjmować jasność"),
            no_xrandr: t("bright_r_no_xrandr", "brak programu xrandr"),
            xrandr_config: t("bright_r_xrandr_config", "zła konfiguracja display.auto_brightness.xrandr"),
            xrandr_failed: t("bright_r_xrandr_failed", "xrandr odmówił"),
            osd_uncalibrated: t("bright_r_osd_uncalibrated", "najpierw policz kroki OSD i wpisz je niżej"),
            osd_offline: t("bright_r_osd_offline", "Pro Micro nie jest podłączone (port szeregowy)"),
            osd_busy: t("bright_r_osd_busy", "Pro Micro w kalibracji przycisków — czekam"),
            osd_error: t("bright_r_osd_error", "Pro Micro nie potwierdza naciśnięć — ponawiam"),
            osd_no_osd: t("bright_r_osd_no_osd", "firmware Pro Micro bez FEATURE_OSD"),
        };
        if (ab.backend === "osd") {
            const osd = (ab.osd && typeof ab.osd === "object") ? ab.osd : {};
            if (Settings._brightHas(reasons, ab.reason) && ab.reason.indexOf("osd_") === 0) {
                const why = reasons[ab.reason];
                return ab.active === "osd" ? why
                    : why + " — " + t("bright_use_css", "używam programowego");
            }
            if (osd.state === "homing") return t("bright_osd_homing", "zeruję jasność ekranu (przyciski OSD)…");
            if (osd.state === "moving") return t("bright_osd_moving", "zmieniam jasność ekranu…");
            if (osd.state === "unknown") return t("bright_osd_unknown", "poziom nieznany — wyzeruję przy następnej zmianie");
            if (osd.state === "ready" && Number.isInteger(osd.level) && Number.isInteger(osd.steps)) {
                return t("bright_osd_ready", "Przyciski ekranu: poziom") + " " + osd.level + "/" + osd.steps;
            }
            return "";
        }
        if (ab.probe === "probing") return t("bright_probing", "sprawdzam monitor (DDC/CI)…");
        if (ab.probe === "failed") {
            const why = Settings._brightHas(reasons, ab.reason) ? reasons[ab.reason] : t("bright_r_error", "nieznany błąd");
            const head = ab.backend === "xrandr" ? t("bright_xrandr_fail", "xrandr niedostępny")
                : t("bright_ddc_fail", "Sprzętowe niedostępne");
            return head + ": " + why + " — " + t("bright_use_css", "używam programowego");
        }
        if (ab.active === "ddc") return t("bright_ddc_ok", "Sprzętowe: DDC/CI działa");
        if (ab.active === "xrandr") return t("bright_xrandr_ok", "xrandr (z config/local.yaml)");
        return "";
    },

    /** Everything the row draws except the live numbers (status text, the
     *  slider position): a change of this key redraws the row. */
    brightnessRowKey(ab) {
        if (!ab || typeof ab !== "object") return "null";
        const osd = (ab.osd && typeof ab.osd === "object") ? ab.osd : {};
        return JSON.stringify([ab.mode, ab.effective, ab.source, ab.min_pct, ab.backend, ab.boost_pct,
            ab.active, ab.probe, ab.reason, ab.sensor_name, osd.state, osd.level, osd.steps,
            osd.brighter_key, Settings._bright.msg]);
    },

    /** The row "Jasność ekranu: Auto (telefon) · 120 lx · 45%", Auto /
     *  Ręczna, the slider and the dimming switch. '' without a payload.
     *  Inline styles only; every value escaped / type-checked. */
    brightnessRowHtml(ab, t) {
        t = t || ((k, d) => d);
        if (!ab || typeof ab !== "object") return "";
        const esc = Settings._esc;
        const has = Settings._brightHas;
        const eff = has(Settings._brightColors, ab.effective) ? ab.effective : "no_source";
        const color = Settings._brightColors[eff];
        const pct = Settings._brightPct(ab.pct);
        const lo = Settings._brightPct(ab.min_pct);
        const sel = (on) => on
            ? "background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)"
            : "background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)";
        const btn = (attr, label, on) => `<button ${attr} aria-pressed="${on ? "true" : "false"}" style="padding:6px 12px;border-radius:8px;font-size:12px;font-weight:700;${sel(on)}">${esc(label)}</button>`;
        const manual = ab.mode === "manual";
        const modeHtml = btn('data-bright-mode="auto"', t("bright_auto", "Auto"), !manual)
            + btn('data-bright-mode="manual"', t("bright_manual", "Ręczna"), manual);
        const slider = `<input data-bright-slider type="range" min="${lo !== null ? lo : 5}" max="100" step="1" value="${pct !== null ? pct : 100}" aria-label="${esc(t("bright_title", "Jasność ekranu"))}" style="flex:1 1 160px;min-width:120px;height:28px;accent-color:var(--color-primary)">`;
        const pctHtml = `<span data-bright-pct style="min-width:40px;text-align:right;color:var(--text-primary);font-weight:700">${pct !== null ? pct + "%" : ""}</span>`;
        const soft = ab.backend === "css" || ab.backend === "auto";
        const backendHtml = btn('data-bright-backend="css"', t("bright_css", "Programowe"), soft)
            + btn('data-bright-backend="ddc"', t("bright_ddc", "Sprzętowe (DDC/CI)"), ab.backend === "ddc")
            + btn('data-bright-backend="osd"', t("bright_osd", "Przyciski ekranu (OSD)"), ab.backend === "osd");
        // OSD settings: steps counted by the owner (0 = not yet), which key
        // brightens, "Kalibruj (zeruj)". Shown only with the osd backend.
        const osd = (ab.osd && typeof ab.osd === "object") ? ab.osd : {};
        const osdSteps = Number.isInteger(osd.steps) && osd.steps >= 0 && osd.steps <= 120 ? osd.steps : 0;
        const osdHtml = ab.backend !== "osd" ? "" : `<span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">`
            + `<span style="color:var(--text-dim);font-weight:700">${esc(t("bright_osd_steps", "Kroki OSD"))}:</span>`
            + btn('data-bright-osd-steps="-10"', "−10", false) + btn('data-bright-osd-steps="-5"', "−5", false) + btn('data-bright-osd-steps="-1"', "−1", false)
            + `<span data-bright-osd-steps-val style="min-width:32px;text-align:center;color:var(--text-primary);font-weight:700">${osdSteps}</span>`
            + btn('data-bright-osd-steps="1"', "+1", false) + btn('data-bright-osd-steps="5"', "+5", false) + btn('data-bright-osd-steps="10"', "+10", false)
            + `<span style="color:var(--text-dim);font-weight:700;margin-left:8px">${esc(t("bright_osd_brighter", "Jaśniej"))}:</span>`
            + btn('data-bright-osd-key="right"', t("bright_osd_right", "Prawy"), osd.brighter_key !== "left")
            + btn('data-bright-osd-key="left"', t("bright_osd_left", "Lewy"), osd.brighter_key === "left")
            + (osdSteps > 0 ? btn('data-bright-osd-home="1"', t("bright_osd_home", "Kalibruj (zeruj)"), false) : "")
            + `</span>`;
        // Calibration of the automatic curve: −5 / +5 percentage points.
        const boost = Number.isInteger(ab.boost_pct) ? ab.boost_pct : 0;
        const boostHtml = `<span style="color:var(--text-dim);font-weight:700">${esc(t("bright_boost", "Korekta auto"))}:</span>`
            + btn('data-bright-boost="-5"', "−5", false)
            + `<span data-bright-boost-val style="min-width:44px;text-align:center;color:var(--text-primary);font-weight:700">${boost > 0 ? "+" : ""}${boost}%</span>`
            + btn('data-bright-boost="5"', "+5", false);
        const backText = Settings.brightnessBackendText(ab, t);
        const backColor = ab.probe === "failed" || (ab.backend === "osd" && typeof ab.reason === "string" && ab.reason.indexOf("osd_") === 0)
            ? "#d97706" : "var(--text-mid)";
        const msg = Settings._bright.msg;
        return `<div data-bright-row data-bright-effective="${esc(eff)}" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">brightness_6</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("bright_title", "Jasność ekranu"))}:</span>
            <span data-bright-status style="color:${color};font-weight:700">${esc(Settings.brightnessStatusText(ab, t))}</span>
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">${modeHtml}${slider}${pctHtml}</span>
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">${boostHtml}</span>
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px"><span style="color:var(--text-dim);font-weight:700">${esc(t("bright_dimming", "Ściemnianie"))}:</span>${backendHtml}</span>
            ${osdHtml}
            <span data-bright-backend-msg style="flex-basis:100%;padding-left:24px;color:${backColor}">${esc(backText)}</span>
            <span data-bright-msg style="flex-basis:100%;padding-left:24px;color:var(--text-mid)">${esc(msg)}</span>
        </div>`;
    },

    /** Same key, new numbers: only text and the slider position change —
     *  never the slider while the finger is on it. */
    brightnessLive(slot, ab, t) {
        if (!slot || !slot.querySelector || !ab || typeof ab !== "object") return;
        const status = slot.querySelector("[data-bright-status]");
        if (status) status.textContent = Settings.brightnessStatusText(ab, t);
        if (Settings.brightDragging()) return;
        const pct = Settings._brightPct(ab.pct);
        if (pct === null) return;
        const label = slot.querySelector("[data-bright-pct]");
        if (label) label.textContent = pct + "%";
        const slider = slot.querySelector("[data-bright-slider]");
        if (slider) slider.value = String(pct);
    },

    _brightSay(text) {
        Settings._bright.msg = text;
        const node = typeof document !== "undefined" ? document.querySelector("[data-bright-msg]") : null;
        if (node) node.textContent = text;
    },

    /** POST one whitelisted change to /api/config; the module's new state
     *  arrives with the next payload. */
    async brightSend(body) {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        try {
            const res = await fetch("/api/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            if (res.ok) Settings._brightSay("");
            else if (res.status === 403) Settings._brightSay(t("bright_err_forbidden", "zmiana tylko z ekranu w aucie"));
            else Settings._brightSay(t("bright_err", "nie udało się zapisać"));
        } catch (e) {
            Settings._brightSay(t("bright_err", "nie udało się zapisać"));
        }
    },

    /** Next ``osd_steps`` value: 0 (not counted) or 2..120 — 0 + 1 → 2,
     *  2 − 1 → 0, clamped at 120. */
    osdStepsNext(cur, delta) {
        cur = Number.isInteger(cur) && cur >= 0 && cur <= 120 ? cur : 0;
        let next = cur + delta;
        if (next <= 0 || (cur >= 2 && next < 2)) return 0;
        if (next < 2) next = 2;
        return Math.min(120, next);
    },

    /** "Kalibruj (zeruj)": POST /api/brightness/osd_home (kiosk only). */
    async brightOsdHome() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        try {
            const res = await fetch("/api/brightness/osd_home", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
            });
            if (res.ok) Settings._brightSay("");
            else if (res.status === 403) Settings._brightSay(t("bright_err_forbidden", "zmiana tylko z ekranu w aucie"));
            else Settings._brightSay(t("bright_err", "nie udało się zapisać"));
        } catch (e) {
            Settings._brightSay(t("bright_err", "nie udało się zapisać"));
        }
    },

    // Wskaźniki (Pro Micro gauge tap): data.gauges = web_viewer._gauges_summary
    // (vehicle.fuel_gauge + vehicle.coolant_gauge), null while neither module
    // runs. Fuel: "Zapisz punkt" Pusty / Rezerwa / Połowa / Pełny (the median
    // of the last 30 s → fuel_sender.gauge_points), Wyczyść. Coolant: "Zimny
    // silnik" (outside temperature — only after a long stop), "Silnik
    // rozgrzany" (88 °C), Wyczyść. Kiosk-only POSTs; one delegated listener.
    _gauges: { listening: false, sentAt: 0, msg: "" },

    gaugesRowKey(g) {
        if (!g || typeof g !== "object") return "null";
        const f = g.fuel && typeof g.fuel === "object" ? g.fuel : {};
        const c = g.coolant && typeof g.coolant === "object" ? g.coolant : {};
        return JSON.stringify([g.connected === true, !!g.fuel, f.calibrated === true, f.points,
            !!g.coolant, c.calibration, c.cold, c.warm, c.pending, c.obd === true,
            Settings._gauges.msg]);
    },

    _gaugeNum(v, lo, hi) {
        return typeof v === "number" && isFinite(v) && v >= lo && v <= hi ? v : null;
    },

    /** Live line: supply V, fuel %/ratio, coolant °C/ratio (plain text). */
    gaugesLiveText(g, t) {
        t = t || ((k, d) => d);
        if (!g || typeof g !== "object") return "";
        const n = Settings._gaugeNum;
        const parts = [];
        if (g.connected !== true) parts.push(t("gauges_offline", "Pro Micro niepodłączone"));
        const sv = n(g.supply_v, 0, 20);
        if (sv !== null) parts.push(t("gauges_supply", "zasilanie wskaźników") + " " + sv.toFixed(1).replace(".", ",") + " V");
        const f = g.fuel && typeof g.fuel === "object" ? g.fuel : null;
        if (f) {
            const pct = n(f.pct, 0, 100);
            const r = n(f.ratio, 0, 1.05);
            if (pct !== null || r !== null) {
                parts.push(t("gauges_fuel", "Paliwo") + " " + (pct !== null ? Math.round(pct) + "%" : "—")
                    + (r !== null ? " (" + r.toFixed(3) + ")" : ""));
            }
        }
        const c = g.coolant && typeof g.coolant === "object" ? g.coolant : null;
        if (c) {
            const tc = n(c.temp_c, -40, 150);
            const r = n(c.ratio, 0, 1);
            if (tc !== null || r !== null) {
                parts.push(t("gauges_coolant", "Temperatura silnika") + " " + (tc !== null ? Math.round(tc) + "°C" : "—")
                    + (r !== null ? " (" + r.toFixed(3) + ")" : ""));
            }
        }
        return parts.join(" · ");
    },

    gaugesRowHtml(g, t) {
        t = t || ((k, d) => d);
        if (!g || typeof g !== "object") return "";
        const esc = Settings._esc;
        const btn = (attr, label) => `<button ${attr} style="padding:6px 12px;border-radius:8px;font-size:12px;font-weight:700;min-height:44px;background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)">${esc(label)}</button>`;
        const line = (inner) => `<span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">${inner}</span>`;
        let html = "";
        const f = g.fuel && typeof g.fuel === "object" ? g.fuel : null;
        if (f) {
            const pts = f.points && typeof f.points === "object" ? f.points : {};
            const names = [["empty", t("gauges_point_empty", "Pusty")], ["reserve", t("gauges_point_reserve", "Rezerwa")],
                ["half", t("gauges_point_half", "Połowa")], ["full", t("gauges_point_full", "Pełny")]];
            const have = names.filter(([k]) => Settings._gaugeNum(pts[k], 0, 1.05) !== null).map(([, l]) => l);
            const status = f.calibrated === true ? have.join(", ") : t("gauges_fuel_uncal", "zapisz co najmniej dwa punkty");
            html += line(`<span style="color:var(--text-dim);font-weight:700">${esc(t("gauges_fuel", "Paliwo"))} — ${esc(t("gauges_save_point", "Zapisz punkt"))}:</span>`
                + names.map(([k, l]) => btn(`data-gauge-fuel="${k}"`, l)).join("")
                + btn('data-gauge-fuel="clear"', t("gauges_clear", "Wyczyść"))
                + `<span style="color:var(--text-mid)">${esc(status)}</span>`);
        }
        const c = g.coolant && typeof g.coolant === "object" ? g.coolant : null;
        if (c) {
            const cal = { none: t("gauges_cool_none", "brak kalibracji"), cold: t("gauges_cool_cold", "tylko punkt zimny — przybliżona"),
                warm: t("gauges_cool_warm", "tylko punkt ciepły — przybliżona"), full: t("gauges_cool_full", "skalibrowana") };
            let status = Settings._brightHas(cal, c.calibration) ? cal[c.calibration] : cal.none;
            if (c.pending === "cold_window") status += " · " + t("gauges_pending_cold", "zimny start — zbieram punkt zimny");
            else if (c.pending === "wait_ambient") status += " · " + t("gauges_pending_ambient", "zimny start — czekam na temperaturę zewnętrzną");
            if (c.obd === true) status += " · " + t("gauges_cool_obd", "OBD ma pierwszeństwo");
            const warmC = Settings._gaugeNum(c.warm_c, 70, 105);
            html += line(`<span style="color:var(--text-dim);font-weight:700">${esc(t("gauges_coolant", "Temperatura silnika"))}:</span>`
                + btn('data-gauge-coolant="cold"', t("gauges_cold_btn", "Zimny silnik (≥ 6 h postoju)"))
                + btn('data-gauge-coolant="warm"', t("gauges_warm_btn", "Silnik rozgrzany") + (warmC !== null ? " (" + Math.round(warmC) + "°C)" : ""))
                + btn('data-gauge-coolant="clear"', t("gauges_clear", "Wyczyść"))
                + `<span style="color:var(--text-mid)">${esc(status)}</span>`);
        }
        return `<div data-gauges-row style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:var(--color-primary)">speed</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("gauges_title", "Wskaźniki (Pro Micro)"))}:</span>
            <span data-gauges-live style="color:var(--text-primary);font-weight:700">${esc(Settings.gaugesLiveText(g, t))}</span>
            ${html}
            <span data-gauges-msg style="flex-basis:100%;padding-left:24px;color:#d97706">${esc(Settings._gauges.msg)}</span>
        </div>`;
    },

    gaugesLive(slot, g, t) {
        if (!slot || !slot.querySelector) return;
        const live = slot.querySelector("[data-gauges-live]");
        if (live) live.textContent = Settings.gaugesLiveText(g, t);
    },

    _gaugesSay(text) {
        Settings._gauges.msg = text;
        const node = typeof document !== "undefined" ? document.querySelector("[data-gauges-msg]") : null;
        if (node) node.textContent = text;
    },

    async gaugesSend(url, body) {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const errors = {
            no_reading: t("gauges_err_no_reading", "brak odczytu ze wskaźnika (zapłon? Pro Micro?)"),
            no_ambient: t("gauges_err_no_ambient", "brak temperatury zewnętrznej"),
            not_monotonic: t("gauges_err_not_monotonic", "punkt nie pasuje do pozostałych — sprawdź stan baku"),
            implausible: t("gauges_err_implausible", "punkty zimny/ciepły nie pasują do czujnika NTC"),
            not_cold: t("gauges_err_not_cold", "silnik nie jest zimny — punkt zimny tylko po ≥ 6 h postoju"),
            low_ratio: t("gauges_err_low_ratio", "odczyt bliski zera — sprawdź przewód czujnika (zwarcie / brak połączenia)"),
        };
        try {
            const res = await fetch(url, {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
            });
            if (res.ok) { Settings._gaugesSay(""); return; }
            if (res.status === 403) { Settings._gaugesSay(t("bright_err_forbidden", "zmiana tylko z ekranu w aucie")); return; }
            let code = "";
            try { const j = await res.json(); code = j && typeof j.error === "string" ? j.error : ""; } catch (e) { code = ""; }
            Settings._gaugesSay(Settings._brightHas(errors, code) ? errors[code] : t("gauges_err", "nie udało się zapisać"));
        } catch (e) {
            Settings._gaugesSay(t("gauges_err", "nie udało się zapisać"));
        }
    },

    gaugesListen() {
        const g = Settings._gauges;
        if (g.listening || typeof document === "undefined" || !document.addEventListener) return;
        g.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest ? e.target.closest("[data-gauge-fuel],[data-gauge-coolant]") : null;
            if (!el || typeof el.getAttribute !== "function") return;
            const fuel = el.getAttribute("data-gauge-fuel");
            const cool = el.getAttribute("data-gauge-coolant");
            let req = null;
            if (["empty", "reserve", "half", "full", "clear"].indexOf(fuel) >= 0) req = ["/api/gauges/fuel_point", { point: fuel }];
            else if (["cold", "warm", "clear"].indexOf(cool) >= 0) req = ["/api/gauges/coolant", { action: cool }];
            if (!req) return;
            const now = Date.now();
            if (now - g.sentAt < 1000) return;          // double tap
            g.sentAt = now;
            Settings.gaugesSend(req[0], req[1]);
        });
    },

    /** One delegated listener set for the row (installed once). */
    brightListen() {
        const b = Settings._bright;
        if (b.listening || typeof document === "undefined" || !document.addEventListener) return;
        b.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest ? e.target.closest("[data-bright-mode],[data-bright-backend],[data-bright-boost],[data-bright-osd-steps],[data-bright-osd-key],[data-bright-osd-home]") : null;
            if (!el || typeof el.getAttribute !== "function") return;
            // Only the whitelisted values of each — never text from the page.
            const mode = el.getAttribute("data-bright-mode");
            const backend = el.getAttribute("data-bright-backend");
            let body = null;
            const step = el.getAttribute("data-bright-boost");
            const osdStep = el.getAttribute("data-bright-osd-steps");
            const osdKey = el.getAttribute("data-bright-osd-key");
            if (el.getAttribute("data-bright-osd-home") === "1") {
                const now = Date.now();
                if (now - b.sentAt < 500) return;
                b.sentAt = now;
                Settings.brightOsdHome();
                return;
            }
            if (mode === "auto" || mode === "manual") body = { brightness_mode: mode };
            else if (backend === "css" || backend === "ddc" || backend === "osd") body = { brightness_backend: backend };
            else if (osdKey === "right" || osdKey === "left") body = { brightness_osd_key: osdKey };
            else if (["1", "-1", "5", "-5", "10", "-10"].includes(osdStep)) {
                const ab = (typeof DataStore !== "undefined" && DataStore.getAll) ? (DataStore.getAll().auto_brightness || {}) : {};
                const osd = (ab.osd && typeof ab.osd === "object") ? ab.osd : {};
                body = { brightness_osd_steps: Settings.osdStepsNext(Number.isInteger(osd.steps) ? osd.steps : 0, Number(osdStep)) };
            }
            else if (step === "5" || step === "-5") {
                const ab = (typeof DataStore !== "undefined" && DataStore.getAll) ? (DataStore.getAll().auto_brightness || {}) : {};
                const cur = Number.isInteger(ab.boost_pct) ? ab.boost_pct : 0;
                body = { brightness_boost: Math.max(-30, Math.min(50, cur + Number(step))) };
            }
            if (!body) return;
            const now = Date.now();
            if (now - b.sentAt < 500) return;          // double tap
            b.sentAt = now;
            Settings.brightSend(body);
        });
        const isSlider = (el) => !!(el && el.hasAttribute && el.hasAttribute("data-bright-slider"));
        document.addEventListener("pointerdown", (e) => { if (isSlider(e.target)) b.down = true; });
        const up = () => { b.down = false; };
        document.addEventListener("pointerup", up);
        document.addEventListener("pointercancel", up);
        document.addEventListener("input", (e) => {
            if (!isSlider(e.target)) return;
            b.inputAt = Date.now();
            const v = Number(e.target.value);
            const label = document.querySelector("[data-bright-pct]");
            if (label && Number.isInteger(v)) label.textContent = v + "%";
        });
        document.addEventListener("change", (e) => {
            if (!isSlider(e.target)) return;
            b.down = false;
            b.inputAt = Date.now();
            const v = Number(e.target.value);
            if (Number.isInteger(v) && v >= 0 && v <= 100) Settings.brightSend({ brightness: v });
        });
    },

    // Komunikaty głosowe (src/audio/voice_announce.py, modules.voice_announce).
    // data.voice_announce = web_viewer._voice_summary(voice.status), or null
    // while the module is not running (production: no row). Wł./Wył., the
    // volume slider and the three category switches go through the
    // whitelisted POST /api/config (voice_announce.* in local.yaml; the
    // module applies them live). "Powiedz test" = POST /api/voice/test
    // (loopback only, 1 per 8 s): the module speaks a FIXED phrase. The
    // payload never carries the text of a message. data-* + ONE delegated
    // listener (voiceListen); the slider is never redrawn under the finger.
    _voice: { listening: false, down: false, inputAt: 0, sentAt: 0, testAt: 0, msg: "" },

    // Paliwo (src/trip/fuel_log.py, data.fuel_log = web_viewer._fuel_log_summary):
    // the manual consumption (POST /api/fuel/settings — kiosk only, saved to
    // config/local.yaml, applied live) and the tank/reserve, read-only. The
    // same value as A3 "Spalanie"; A3 stays the main place (refuels, odometer).
    _fuel: { listening: false, sentAt: 0, msg: "" },

    /** Row key: redraw only when something shown changes. */
    fuelRowKey(fl) {
        if (!fl || typeof fl !== "object") return "null";
        return JSON.stringify([fl.enabled === true, fl.running === true, fl.manual_l100,
            fl.avg_l100_effective, fl.consumption_source, fl.consumption_blend,
            fl.tank_capacity_l, fl.reserve_l, fl.read_only === true]);
    },

    /** The row; '' when the module is off and nothing to set. Inline styles,
     *  numbers type-checked, every text escaped. */
    fuelRowHtml(fl, t) {
        t = t || ((k, d) => d);
        const esc = Settings._esc;
        fl = (fl && typeof fl === "object") ? fl : {};
        if (fl.enabled !== true) return "";
        const num = (v, lo, hi) => typeof v === "number" && isFinite(v) && v >= lo && v <= hi;
        const fmt = (v, d) => String(v.toFixed(d)).replace(".", ",");
        // The exact stored value (like A3 "Spalanie"): rounding it here
        // would make "Zapisz" without an edit change the stored value.
        const manual = num(fl.manual_l100, 2, 30) ? String(fl.manual_l100).replace(".", ",") : "";
        let now = "—";
        if (num(fl.avg_l100_effective, 0, 100)) {
            const src = fl.consumption_source === "manual" ? t("fuel_src_manual", "ręczne")
                : fl.consumption_source === "ecu" ? t("fuel_src_ecu", "sterownik")
                : (fl.consumption_blend === true ? t("fuel_src_blend", "mierzone + ręczne")
                    : t("fuel_src_measured", "mierzone"));
            now = fmt(fl.avg_l100_effective, 1) + " l/100 km (" + src + ")";
        }
        const tank = num(fl.tank_capacity_l, 0, 1000) ? fmt(fl.tank_capacity_l, 0) + " l" : "—";
        const reserve = num(fl.reserve_l, 0, 500) ? fmt(fl.reserve_l, 0) + " l" : "—";
        const btn = "min-height:48px;padding:0 16px;border-radius:10px;font-size:14px;font-weight:700;";
        return `<div data-fuel-settings style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:12px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:var(--text-mid)">local_gas_station</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("fuel_settings_title", "Paliwo"))}:</span>
            <span data-fuel-settings-now style="color:var(--text-primary);font-weight:700">${esc(t("fuel_settings_now", "Spalanie do szacunków"))}: ${esc(now)}</span>
            ${fl.running !== true ? `<span style="flex-basis:100%;padding-left:24px;color:#d97706">${esc(t("fuel_settings_off", "dziennik tankowań nie działa — spalanie ręczne zadziała po jego włączeniu"))}</span>` : ""}
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding-left:24px">
                <label style="display:flex;align-items:center;gap:6px;color:var(--text-dim);font-weight:700">${esc(t("fuel_manual_title", "Spalanie ręczne"))}
                    <input data-fuel-manual type="text" inputmode="decimal" autocomplete="off" maxlength="6" value="${esc(manual)}" placeholder="—"
                           style="width:96px;height:48px;font-size:20px;font-weight:700;padding:0 10px;border-radius:10px;border:2px solid var(--card-border);background:var(--color-surface);color:var(--color-on-surface)">
                    <span>l/100 km</span>
                </label>
                <button type="button" data-fuel-manual-save style="${btn}border:none;background:var(--color-primary);color:#fff">${esc(t("fuel_save", "Zapisz"))}</button>
                <button type="button" data-fuel-manual-clear style="${btn}border:1px solid var(--card-border);background:transparent;color:var(--text-mid)">${esc(t("fuel_manual_clear", "Wyczyść"))}</button>
            </span>
            <span style="flex-basis:100%;padding-left:24px;color:#d97706;font-weight:700">${esc(t("fuel_manual_note", "ręczne — po 2 tankowaniach do pełna będzie mierzone"))}</span>
            <span data-fuel-settings-tank style="flex-basis:100%;padding-left:24px;color:var(--text-mid)">${esc(t("fuel_settings_tank", "Bak"))}: ${esc(tank)} · ${esc(t("fuel_settings_reserve", "Rezerwa"))}: ${esc(reserve)} <span style="color:var(--text-dim)">(${esc(t("fuel_settings_tank_hint", "pojemność i rezerwa: fuel_sender.* w konfiguracji"))})</span></span>
            <span data-fuel-settings-msg style="flex-basis:100%;padding-left:24px;color:var(--text-mid)">${esc(Settings._fuel.msg)}</span>
        </div>`;
    },

    /** True while the driver is typing the value (no redraw under the OSK). */
    fuelTyping() {
        const a = typeof document !== "undefined" ? document.activeElement : null;
        return !!(a && a.hasAttribute && a.hasAttribute("data-fuel-manual"));
    },

    _fuelSay(text) {
        Settings._fuel.msg = text;
        const node = typeof document !== "undefined" ? document.querySelector("[data-fuel-settings-msg]") : null;
        if (node) node.textContent = text;
    },

    /** POST {manual_l100} (string from the field, or null to clear). */
    async fuelSave(value) {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const now = Date.now();
        if (now - Settings._fuel.sentAt < 500) return;      // double tap
        Settings._fuel.sentAt = now;
        try {
            const res = await fetch("/api/fuel/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ manual_l100: value }),
            });
            let body = {};
            try { body = await res.json(); } catch (e) { /* not JSON */ }
            if (res.ok && body && body.ok) {
                let text = value === null ? t("fuel_manual_cleared", "Spalanie ręczne wyłączone")
                    : t("fuel_manual_saved", "Zapisano spalanie ręczne");
                if (body.persisted === false) text += " — " + t("fuel_manual_not_persisted", "zapisano tylko do restartu (błąd zapisu konfiguracji)");
                Settings._fuelSay(text);
            } else if (res.status === 403) Settings._fuelSay(t("fuel_err_kiosk", "Tylko z ekranu w aucie"));
            else if (res.status === 429) Settings._fuelSay(t("fuel_err_busy", "Za szybko — spróbuj za chwilę"));
            else if (body && body.error === "manual_range") Settings._fuelSay(t("fuel_err_manual_range", "Spalanie: od 2 do 30 l/100 km"));
            else Settings._fuelSay(t("fuel_err_other", "Nie udało się zapisać"));
        } catch (e) {
            Settings._fuelSay(t("fuel_err_other", "Nie udało się zapisać"));
        }
    },

    /** One delegated click listener for the row (installed once). */
    fuelListen() {
        const f = Settings._fuel;
        if (f.listening || typeof document === "undefined" || !document.addEventListener) return;
        f.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest
                ? e.target.closest("[data-fuel-manual-save],[data-fuel-manual-clear]") : null;
            if (!el || typeof el.hasAttribute !== "function") return;
            if (el.hasAttribute("data-fuel-manual-clear")) {
                Settings.fuelSave(null);
                return;
            }
            const field = document.querySelector("[data-fuel-manual]");
            const v = field && typeof field.value === "string" ? field.value.trim() : "";
            // Only "Wyczyść" clears: an empty field on "Zapisz" (e.g. drawn
            // before the value arrived) must not wipe the stored value.
            if (v === "") {
                const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
                Settings._fuelSay(t("fuel_err_manual_required", "Wpisz spalanie"));
                return;
            }
            Settings.fuelSave(v);
        });
    },
    _voiceCats: [
        ["weather", "voice_cat_weather", "pogoda"],
        ["traffic", "voice_cat_traffic", "utrudnienia"],
        ["system", "voice_cat_system", "system"],
    ],
    // Azure Neural voices offered (same list as src/audio/tts.py AZURE_VOICES).
    _voiceAzure: [
        ["pl-PL-AgnieszkaNeural", "voice_az_agnieszka", "Agnieszka"],
        ["pl-PL-ZofiaNeural", "voice_az_zofia", "Zofia"],
        ["en-US-AvaMultilingualNeural", "voice_az_ava", "Ava"],
        ["en-US-EmmaMultilingualNeural", "voice_az_emma", "Emma"],
    ],

    voiceDragging() {
        return Settings._voice.down || Date.now() - Settings._voice.inputAt < 1500;
    },

    /** Everything the row draws: a change of this key redraws it (the
     *  volume is left out while it is being dragged — see update()). */
    voiceRowKey(va) {
        if (!va || typeof va !== "object") return "null";
        return JSON.stringify([va.enabled, va.volume, va.categories, va.engine, va.player,
            va.speaking, va.call_active, va.last_result, va.ducking, va.azure, va.azure_voice,
            Settings._voice.msg]);
    },

    /** "Piper · gotowe", "mówię…", "brak syntezatora — …" */
    voiceStatusText(va, t) {
        t = t || ((k, d) => d);
        const azName = (Settings._voiceAzure.find(([v]) => v === va.azure_voice) || [, , "Azure"])[2];
        const engines = {
            azure: t("voice_engine_azure", "Azure") + " · " + azName,
            piper: t("voice_engine_piper", "Piper (głos polski)"),
            espeak: t("voice_engine_espeak", "espeak-ng (zapasowy)"),
        };
        if (!Object.prototype.hasOwnProperty.call(engines, va.engine)) {
            return t("voice_no_engine", "brak syntezatora mowy — uruchom apply-fixes.sh (Piper / espeak-ng)");
        }
        const parts = [engines[va.engine]];
        // Why the cloud voice is not the one speaking (key / region / network).
        const az = {
            no_key: t("voice_az_no_key", "Azure: brak klucza BCM_AZURE_TTS_KEY w /etc/bcm/bcm.env"),
            bad_config: t("voice_az_bad_config", "Azure: zły format klucza albo regionu (voice_announce.azure.region)"),
            auth: t("voice_az_auth", "Azure odrzucił klucz (401/403) — sprawdź klucz i region"),
            backoff: t("voice_az_backoff", "Azure chwilowo niedostępny — mówi Piper"),
        };
        if (va.engine !== "azure" && Object.prototype.hasOwnProperty.call(az, va.azure)) parts.push(az[va.azure]);
        if (va.player === "none") parts.push(t("voice_no_player", "brak pw-play / paplay"));
        if (va.speaking === true) parts.push(t("voice_speaking", "mówię…"));
        else if (va.call_active === true) parts.push(t("voice_call", "rozmowa — komunikaty czekają"));
        else if (va.enabled !== true) parts.push(t("voice_off", "wyłączone"));
        const res = {
            spoken: t("voice_res_spoken", "ostatni komunikat odtworzony"),
            synth_failed: t("voice_res_synth_failed", "synteza mowy nie powiodła się"),
            no_player: t("voice_res_no_player", "nie ma czym odtworzyć"),
            play_failed: t("voice_res_play_failed", "odtwarzanie nie powiodło się"),
            interrupted: t("voice_res_interrupted", "przerwany (rozmowa)"),
        };
        if (va.speaking !== true && Object.prototype.hasOwnProperty.call(res, va.last_result)) {
            parts.push(res[va.last_result]);
        }
        return parts.join(" · ");
    },

    /** The row; '' without a payload. Inline styles; every value escaped /
     *  type-checked; buttons carry only whitelisted data-* values. */
    voiceRowHtml(va, t) {
        t = t || ((k, d) => d);
        if (!va || typeof va !== "object") return "";
        const esc = Settings._esc;
        const on = va.enabled === true;
        const ready = va.engine === "azure" || va.engine === "piper" || va.engine === "espeak";
        const vol = Number.isInteger(va.volume) && va.volume >= 10 && va.volume <= 200 ? va.volume : null;
        const sel = (active) => active
            ? "background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)"
            : "background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)";
        const btn = (attr, label, active) => `<button ${attr} aria-pressed="${active ? "true" : "false"}" style="padding:6px 12px;border-radius:8px;font-size:12px;font-weight:700;${sel(active)}">${esc(label)}</button>`;
        const onOff = btn('data-voice-enabled="true"', t("voice_on", "Wł."), on)
            + btn('data-voice-enabled="false"', t("voice_off_btn", "Wył."), !on);
        const slider = `<input data-voice-volume type="range" min="10" max="200" step="5" value="${vol !== null ? vol : 80}" aria-label="${esc(t("voice_volume", "Głośność komunikatów"))}" style="flex:1 1 140px;min-width:110px;height:28px;accent-color:var(--color-primary)">`;
        const volHtml = `<span data-voice-vol-pct style="min-width:40px;text-align:right;color:var(--text-primary);font-weight:700">${vol !== null ? vol + "%" : ""}</span>`;
        const cats = (va.categories && typeof va.categories === "object") ? va.categories : {};
        const catHtml = Settings._voiceCats.map(([name, _key, label]) =>
            btn(`data-voice-cat="${name}"`, t("voice_cat_" + name, label), cats[name] === true)).join("");
        // Voice picker: only when an Azure key is configured (else it does nothing).
        const azOn = typeof va.azure === "string" && va.azure !== "no_key" && va.azure !== "off";
        const azHtml = azOn ? Settings._voiceAzure.map(([voice, key, label]) =>
            btn(`data-voice-azure="${esc(voice)}"`, t(key, label), va.azure_voice === voice)).join("") : "";
        const test = `<button data-voice-test ${ready ? "" : "disabled"} style="margin-left:auto;padding:6px 12px;border-radius:8px;font-size:12px;font-weight:700;background:var(--card-border);color:var(--text-mid);border:none">${esc(t("voice_test", "Powiedz test"))}</button>`;
        const color = !ready ? "#d97706" : (on ? "#16a34a" : "var(--text-dim)");
        return `<div data-voice-row data-voice-engine="${esc(ready ? va.engine : "none")}" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">record_voice_over</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("voice_title", "Komunikaty głosowe"))}:</span>
            <span data-voice-status style="color:${color};font-weight:700">${esc(Settings.voiceStatusText(va, t))}</span>
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">${onOff}${slider}${volHtml}</span>
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px"><span style="color:var(--text-dim);font-weight:700">${esc(t("voice_cats", "Mów o"))}:</span>${catHtml}${test}</span>
            ${azHtml ? `<span data-voice-azure-row style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px"><span style="color:var(--text-dim);font-weight:700">${esc(t("voice_az_pick", "Głos"))}:</span>${azHtml}</span>` : ""}
            <span data-voice-msg style="flex-basis:100%;padding-left:24px;color:var(--text-mid)">${esc(Settings._voice.msg)}</span>
        </div>`;
    },

    _voiceSay(text) {
        Settings._voice.msg = text;
        const node = typeof document !== "undefined" ? document.querySelector("[data-voice-msg]") : null;
        if (node) node.textContent = text;
    },

    /** POST one whitelisted change to /api/config; the module's new state
     *  arrives with the next payload. */
    async voiceSend(body) {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        try {
            const res = await fetch("/api/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            if (res.ok) Settings._voiceSay("");
            else if (res.status === 403) Settings._voiceSay(t("voice_err_forbidden", "zmiana tylko z ekranu w aucie"));
            else Settings._voiceSay(t("voice_err", "nie udało się zapisać"));
        } catch (e) {
            Settings._voiceSay(t("voice_err", "nie udało się zapisać"));
        }
    },

    /** "Powiedz test" (POST /api/voice/test — loopback only, 1 per 8 s on
     *  the server; this only swallows double taps). */
    async voiceTest() {
        const t = (typeof App !== "undefined" && App.t) ? App.t.bind(App) : ((k, d) => d);
        const now = Date.now();
        if (now - Settings._voice.testAt < 2000) return;
        Settings._voice.testAt = now;
        try {
            const res = await fetch("/api/voice/test", { method: "POST" });
            let body = {};
            try { body = await res.json(); } catch (e) { /* not JSON */ }
            if (res.status === 202) Settings._voiceSay(t("voice_test_queued", "mówię test…"));
            else if (res.status === 429) Settings._voiceSay(t("voice_test_wait", "chwilę — spróbuj za kilka sekund"));
            else if (res.status === 403) Settings._voiceSay(t("voice_test_forbidden", "test tylko z ekranu w aucie"));
            else if (body && body.error === "no_engine") Settings._voiceSay(t("voice_no_engine", "brak syntezatora mowy — uruchom apply-fixes.sh (Piper / espeak-ng)"));
            else if (body && body.error === "call_active") Settings._voiceSay(t("voice_test_call", "trwa rozmowa — test po jej zakończeniu"));
            else Settings._voiceSay(t("voice_test_failed", "nie udało się uruchomić testu"));
        } catch (e) {
            Settings._voiceSay(t("voice_test_failed", "nie udało się uruchomić testu"));
        }
    },

    /** One delegated listener set for the row (installed once). */
    voiceListen() {
        const v = Settings._voice;
        if (v.listening || typeof document === "undefined" || !document.addEventListener) return;
        v.listening = true;
        document.addEventListener("click", (e) => {
            const el = e.target && e.target.closest
                ? e.target.closest("[data-voice-enabled],[data-voice-cat],[data-voice-test],[data-voice-azure]") : null;
            if (!el || typeof el.getAttribute !== "function") return;
            if (el.hasAttribute && el.hasAttribute("data-voice-test")) {
                Settings.voiceTest();
                return;
            }
            // Only whitelisted values — never text from the page.
            const en = el.getAttribute("data-voice-enabled");
            const cat = el.getAttribute("data-voice-cat");
            let body = null;
            const az = el.getAttribute("data-voice-azure");
            if (en === "true" || en === "false") body = { voice_enabled: en === "true" };
            else if (az) {
                if (Settings._voiceAzure.some(([voice]) => voice === az)) body = { voice_azure_voice: az };
            } else {
                const hit = Settings._voiceCats.find(([name]) => name === cat);
                if (hit) body = { [hit[1]]: el.getAttribute("aria-pressed") !== "true" };
            }
            if (!body) return;
            const now = Date.now();
            if (now - v.sentAt < 500) return;          // double tap
            v.sentAt = now;
            Settings.voiceSend(body);
        });
        const isSlider = (el) => !!(el && el.hasAttribute && el.hasAttribute("data-voice-volume"));
        document.addEventListener("pointerdown", (e) => { if (isSlider(e.target)) v.down = true; });
        const up = () => { v.down = false; };
        document.addEventListener("pointerup", up);
        document.addEventListener("pointercancel", up);
        document.addEventListener("input", (e) => {
            if (!isSlider(e.target)) return;
            v.inputAt = Date.now();
            const n = Number(e.target.value);
            const label = document.querySelector("[data-voice-vol-pct]");
            if (label && Number.isInteger(n)) label.textContent = n + "%";
        });
        document.addEventListener("change", (e) => {
            if (!isSlider(e.target)) return;
            v.down = false;
            v.inputAt = Date.now();
            const n = Number(e.target.value);
            if (Number.isInteger(n) && n >= 10 && n <= 200) Settings.voiceSend({ voice_volume: n });
        });
    },

    _crashFmtTime(ts) {
        if (typeof ts !== "number" || !isFinite(ts) || ts <= 0) return "";
        const d = new Date(ts * 1000);
        const p2 = (n) => String(n).padStart(2, "0");
        return `${p2(d.getDate())}.${p2(d.getMonth() + 1)} ${p2(d.getHours())}:${p2(d.getMinutes())}`;
    },

    /** The status row "SMS po stłuczce: tryb testowy · odbiorcy: 2" plus why
     *  test mode is forced, the last test and "Wyślij testowy SMS". '' without
     *  a payload. Inline styles; every value escaped / type-checked. */
    crashSmsRowHtml(cs, t) {
        t = t || ((k, d) => d);
        if (!cs || typeof cs !== "object") return "";
        const esc = Settings._esc;
        const c = Settings._crash;
        const dry = cs.dry_run !== false;
        const color = dry ? "#d97706" : "#16a34a";
        const label = dry ? t("crash_mode_dry", "tryb testowy (SMS nie wychodzą)")
            : t("crash_mode_real", "prawdziwe SMS-y");
        const n = Number.isInteger(cs.recipients_n) && cs.recipients_n >= 0 && cs.recipients_n <= 3
            ? cs.recipients_n : 0;
        const reasons = {
            agent_not_ready: t("crash_forced_agent", "wysyłanie SMS-ów nie jest gotowe"),
            no_verified_test: t("crash_forced_no_test", "brak potwierdzonego testowego SMS-a"),
            test_too_old: t("crash_forced_old_test", "testowy SMS starszy niż 30 dni"),
            sensors_not_streaming: t("crash_forced_sensors", "brak danych z czujników telefonu"),
            sensor_rate_low: t("crash_forced_rate", "za wolne próbkowanie czujników"),
            not_calibrated: t("crash_forced_calib", "czujniki telefonu nieskalibrowane"),
        };
        const reason = typeof cs.forced_dry_run_reason === "string"
            && Object.prototype.hasOwnProperty.call(reasons, cs.forced_dry_run_reason)
            ? `<span data-crash-reason style="color:#d97706;flex-basis:100%;padding-left:24px">${esc(
                t("crash_forced", "wymuszony tryb testowy: {reason}")
                    .replace("{reason}", () => reasons[cs.forced_dry_run_reason]))}</span>` : "";
        const test = cs.test && typeof cs.test === "object" ? cs.test : {};
        let testText;
        const verifiedAt = Settings._crashFmtTime(test.last_verified_ts);
        if (test.request === "sending" || test.request === "queued") {
            testText = t("crash_test_sending", "wysyłam…");
        } else if (test.state === "pending") {
            testText = t("crash_test_pending", "test w toku — sprawdzam, czy wyszedł");
        } else if (verifiedAt) {
            testText = t("crash_test_verified", "ostatni potwierdzony test: {when}").replace("{when}", () => verifiedAt);
        } else if (test.state === "failed" || test.state === "partial") {
            testText = t("crash_test_last_failed", "ostatni test nie doszedł do wszystkich");
        } else {
            testText = t("crash_test_none", "brak potwierdzonego testu");
        }
        const armed = c.testArmAt && Date.now() - c.testArmAt <= Settings._crashTestArmMs;
        const btnLabel = armed
            ? t("crash_test_confirm", "Na pewno? PRAWDZIWY SMS do {n} odbiorców").replace("{n}", () => String(n))
            : t("crash_test_send", "Wyślij testowy SMS");
        const testBtn = n > 0
            ? `<button type="button" data-crash-test data-armed="${armed ? "1" : "0"}" style="padding:7px 14px;border-radius:8px;font-size:12px;font-weight:700;border:none;background:${armed ? "#dc2626" : "var(--card-border)"};color:${armed ? "#fff" : "var(--text-mid)"}">${esc(btnLabel)}</button>` : "";
        return `<div data-crash-sms-row data-crash-dry="${dry ? "1" : "0"}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">car_crash</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("crash_sms", "SMS po stłuczce"))}:</span>
            <span style="color:${color};font-weight:700">${esc(label)}</span>
            <span style="color:var(--text-mid)">${esc(t("crash_recipients", "odbiorcy SMS: {n}").replace("{n}", () => String(n)))}</span>${reason}
            <span data-crash-test-state style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(testText)}</span>
            <span style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-left:24px">${testBtn}<span data-crash-test-msg style="color:var(--text-mid)">${esc(c.testMsg)}</span></span>
        </div>`;
    },

    /** The recipients editor (3 fields, the "+" is printed — the OSK has
     *  none). Drawn by render() only, never by update(): typing must not be
     *  clobbered by a data push. '' without a payload. */
    crashEditorHtml(cs, t) {
        t = t || ((k, d) => d);
        if (!cs || typeof cs !== "object") return "";
        const esc = Settings._esc;
        const fields = [0, 1, 2].map((i) => `<label style="display:flex;align-items:center;gap:4px">
                <span style="color:var(--text-dim);font-size:13px;font-weight:700">${esc(String(i + 1))}. +</span>
                <input data-crash-rcpt="${i}" type="tel" inputmode="numeric" maxlength="20" autocomplete="off" value="${esc(Settings._crash.recipients[i] || "")}" placeholder="${esc(t("crash_rcpt_placeholder", "np. 48601234567"))}" style="width:150px;padding:6px 8px;border-radius:8px;font-size:13px;letter-spacing:1px;background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
            </label>`).join("");
        return `<div data-crash-editor style="display:flex;flex-direction:column;gap:6px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span style="color:var(--text-dim);font-weight:700">${esc(t("crash_rcpt_title", "Odbiorcy SMS po stłuczce (najwyżej 3, z kierunkowym kraju)"))}</span>
            <div style="display:flex;flex-wrap:wrap;gap:6px 12px">${fields}</div>
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px">
                <button type="button" data-crash-save style="padding:7px 14px;border-radius:8px;font-size:12px;font-weight:700;border:none;background:var(--color-primary);color:#fff">${esc(t("crash_rcpt_save", "Zapisz odbiorców"))}</button>
                <span data-crash-msg style="color:var(--text-mid)">${esc(Settings._crash.msg)}</span>
            </div>
        </div>`;
    },

    /** One info row "GPS: <źródło> <stan> <nadawca>" from data.gps_state
     *  (web_viewer._gps_state_summary of gps.source_state), plus — while
     *  there is no fix — where the phone should send its NMEA: the head
     *  unit's bnep0 address from data.phone_tether (Bluetooth PAN reaches
     *  every app on the phone; 10.0.0.1 of wireless AA does not). '' without
     *  a payload (location module off). Inline styles only; every value is
     *  escaped (the sender address comes from the network). */
    gpsRowHtml(gs, pt, t) {
        t = t || ((k, d) => d);
        if (!gs || typeof gs !== "object") return "";
        const esc = Settings._esc;
        const fix = gs.state === "fix";
        const color = fix ? "#16a34a" : "#d97706";
        const names = { udp: "UDP", tcp: "TCP", serial: t("gps_src_serial", "port szeregowy"),
                        demo: t("gps_src_demo", "demo") };
        const source = (typeof gs.source === "string" ? gs.source : "").split(",")
            .filter(Boolean).map((n) => names[n] || n).join(" + ") || "—";
        const label = fix ? t("gps_state_fix", "jest pozycja") : t("gps_state_no_fix", "brak pozycji");
        const peer = (fix && gs.peer)
            ? ` <span style="color:var(--text-dim)">${esc(t("gps_peer", "od"))}</span> <span style="color:var(--text-mid);font-family:monospace">${esc(gs.peer)}</span>` : "";
        let hint = "";
        if (!fix) {
            const ip = (pt && typeof pt === "object" && pt.state === "connected" && pt.ip)
                ? String(pt.ip) : t("gps_hint_no_ip", "<IP bnep0 z „Internet z telefonu”>");
            const parts = [];
            // Moduł GPS na USB: czy w ogóle odpowiada, zanim złapie satelity.
            const serial = (Array.isArray(gs.inputs) ? gs.inputs : [])
                .find((i) => i && i.source === "serial");
            const talking = !!serial && serial.state === "receiving";
            if (talking) {
                parts.push(t("gps_hint_serial_ok", "moduł GPS odpowiada, szuka satelitów"));
            } else if (serial && serial.state === "waiting") {
                parts.push(t("gps_hint_serial_none", "podłącz moduł GPS (CP2102)"));
            } else if (serial && serial.state === "error") {
                parts.push(t("gps_hint_serial_mute", "moduł GPS nie odpowiada, sprawdź przewody"));
            }
            if (!talking && Number.isInteger(gs.udp_port)) {
                // Function replacements: "$&" in a value must stay literal.
                parts.push(t("gps_hint_udp", "Wyślij NMEA na {addr}:{port} (UDP)")
                    .replace("{addr}", () => ip).replace("{port}", () => String(gs.udp_port)));
            }
            if (!talking && Number.isInteger(gs.tcp_port)) {
                parts.push(t("gps_hint_tcp", "uruchom serwer NMEA TCP na porcie {port}")
                    .replace("{port}", () => String(gs.tcp_port)));
            }
            if (parts.length) {
                hint = `<span data-gps-hint style="color:var(--text-mid);flex-basis:100%;padding-left:24px">${esc(
                    parts.join(" " + t("gps_hint_or", "albo") + " "))}</span>`;
            }
        }
        return `<div data-gps-state="${esc(fix ? "fix" : "no_fix")}" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 12px;border-radius:12px;background:var(--card-bg);border:1px solid var(--card-border);font-size:11px;line-height:1.3">
            <span class="material-symbols-outlined" style="font-size:16px;color:${color}">${fix ? "gps_fixed" : "gps_not_fixed"}</span>
            <span style="color:var(--text-dim);font-weight:700">${esc(t("gps_row", "GPS"))}:</span>
            <span style="color:var(--text-mid)">${esc(source)}</span>
            <span style="color:${color};font-weight:700">${esc(label)}</span>${peer}${hint}
        </div>`;
    },

    async aaLoad(force) {
        if (Settings._aa.loaded && !force) return;
        try {
            const res = await fetch("/api/aa/config");
            const data = await res.json();
            Settings._aa.autoRestart = !!data.auto_restart;
            Settings._aa.picture = Settings.aaPictureNorm(data.picture);
            Settings._aa.loaded = true;
            // Only redraw Settings while it is on screen (a delayed refresh
            // after an AA restart must not pull the driver back here).
            if (!App.getCurrentScreen || App.getCurrentScreen() === "settings") {
                App.navigateTo("settings");
            }
        } catch (e) {}
    },

    /** Server AA picture settings → known values only (anything else is
     *  shown as "none selected", never put into the markup). */
    aaPictureNorm(p) {
        if (!p || typeof p !== "object") return null;
        const fit = p.fit === "crop" ? "widescreen" : p.fit;
        return {
            fit: Settings.AA_FITS.includes(fit) ? fit : null,
            resolution: Settings.AA_RESOLUTIONS.includes(p.resolution) ? p.resolution : null,
            dpi: Number.isInteger(p.dpi) && p.dpi >= 80 && p.dpi <= 400 ? p.dpi : null,
            restart_needed: p.restart_needed === true,
        };
    },

    /** One choice button of the AA picture card; `v` is one of the
     *  Settings.AA_* constants (never a server string). */
    aaChoiceBtn(field, v, label, current) {
        const isActive = v === current;
        const style = (isActive
            ? `background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)`
            : `background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)`)
            + ";min-height:44px;min-width:44px";
        const arg = typeof v === "number" ? String(v) : `'${v}'`;
        return `<button class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="${style}" data-aa-${field}="${v}" aria-pressed="${isActive}" onclick="Settings.setAAPicture('${field}', ${arg})">${label}</button>`;
    },

    /** Settings → "Obraz Android Auto" (`aa` = Settings._aa). Values in the
     *  markup are the Settings.AA_* constants; the server's copy (already
     *  normalised by aaPictureNorm) only decides which button is lit and
     *  whether the "restart AA now" row shows. All text is escaped. */
    aaPictureCardHtml(aa, t) {
        const esc = Settings._esc;
        const p = (aa && aa.picture) || {};
        // "(zalecany)" goes to the screen profile's own default: stretch on
        // the 7" 1024x600, widescreen on the 10.1" 1540x720.
        const disp = (typeof App !== "undefined" && App.getConfig && App.getConfig()
                      && App.getConfig().display) || {};
        const rec = Settings.AA_FITS.includes(disp.aa_fit_default) ? disp.aa_fit_default
            : ({ "7": "stretch", "10": "widescreen" }[disp.profile] || null);
        const mark = (v, label) => (v === rec ? `${label} ${t("aa_fit_recommended", "(zalecany)")}` : label);
        const fitLabels = {
            widescreen: mark("widescreen", t("aa_fit_widescreen", "Szeroki")),
            stretch: mark("stretch", t("aa_fit_stretch", "Rozciągnięty")),
        };
        const row = (title, desc, buttons) => `
            <p class="text-[10px] font-bold uppercase tracking-wider mt-3 mb-1" style="color:var(--text-dim)">${esc(title)}</p>
            <p class="text-[10px] mb-2" style="color:var(--text-dim)">${esc(desc)}</p>
            <div class="flex gap-2" style="flex-wrap:wrap">${buttons}</div>`;
        const restarting = !!(aa && aa.restarting);
        const restart = p.restart_needed === true ? `
            <div class="flex items-center justify-between gap-3 mt-3 rounded-lg" style="background:var(--color-surface);padding:10px" data-aa-picture-pending>
                <p class="text-xs" style="color:var(--color-on-surface)">${esc(t("aa_picture_pending", "Android Auto działa jeszcze z poprzednimi ustawieniami obrazu."))}</p>
                <button class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80 flex items-center gap-1"
                        style="background:var(--color-primary);color:#fff;min-height:44px"
                        onclick="Settings.restartAAConfirm()" ${restarting ? "disabled" : ""}>
                    <span class="material-symbols-outlined text-sm">sync</span>
                    ${esc(restarting ? t("aa_restarting", "Restartowanie...") : t("aa_restart_now", "Restartuj AA teraz"))}
                </button>
            </div>` : "";
        return `<div class="rounded-xl p-3 mt-3" style="background:var(--card-bg);border:1px solid var(--card-border)" data-aa-picture>
            <p class="text-[10px] font-bold uppercase tracking-wider" style="color:var(--text-dim)">${esc(t("aa_picture", "Obraz Android Auto"))}</p>
            <p class="text-[10px]" style="color:var(--text-dim)">${esc(t("aa_picture_hint", "Zmiana działa po restarcie AA (przycisk poniżej) albo przy następnym uruchomieniu auta."))}</p>
            ${row(t("aa_fit", "Tryb obrazu AA"),
                  t("aa_fit_desc", "Szeroki: telefon układa ekran w proporcjach panelu, bez rozciągania (zalecany na 10,1\"). Rozciągnięty: obraz AA na cały ekran (zalecany na 7\")."),
                  Settings.AA_FITS.map((v) => Settings.aaChoiceBtn("fit", v, esc(fitLabels[v]), p.fit)).join(""))}
            ${row(t("aa_resolution", "Rozdzielczość AA"),
                  t("aa_resolution_desc", "1080p: ostrzejszy tekst, ale więcej pracy dla telefonu i komputera."),
                  Settings.AA_RESOLUTIONS.map((v) => Settings.aaChoiceBtn("resolution", v, v, p.resolution)).join(""))}
            ${row(t("aa_dpi", "Skala AA (DPI)"),
                  t("aa_dpi_desc", "Więcej = większe przyciski i napisy, mniej szczegółów mapy."),
                  Settings.AA_DPI_STEPS.map((v) => Settings.aaChoiceBtn("dpi", v, String(v), p.dpi)).join(""))}
            ${restart}
            <p class="text-xs mt-2" style="color:${aa && aa.pictureNoteWarn ? "#fbbf24" : "#f87171"}" role="status" data-aa-picture-note>${esc((aa && aa.pictureNote) || "")}</p>
        </div>`;
    },

    /** Settings → "Ekran": the main screen BCM detected (or the forced
     *  profile), the profile buttons (Auto / 7" / 10,1") and "restore the
     *  screen's defaults". `d` = /api/config's display (already JSON from
     *  our server, still: only known values reach the markup, numbers as
     *  integers, all text escaped). */
    displayCardHtml(d, t) {
        const esc = Settings._esc;
        const info = d && typeof d === "object" ? d : {};
        const int = (v) => (Number.isInteger(v) && v > 0 && v < 100000 ? v : 0);
        const w = int(info.width), h = int(info.height);
        const setting = Settings.DISPLAY_PROFILES.includes(info.setting) ? info.setting
            : (info.setting === "custom" ? "custom" : "auto");
        const label = { "7": '7"', "10": t("display_10_label", '10,1"') }[info.profile]
            || t("display_custom", "inny");
        const sources = {
            kiosk: t("display_src_detected", "wykryto automatycznie"),
            xinitrc: t("display_src_detected", "wykryto automatycznie"),
            drm: t("display_src_detected", "wykryto automatycznie"),
            config: t("display_src_config", "rozmiar z config/local.yaml"),
            profile: t("display_src_forced", "wymuszone w Ustawieniach"),
            default: t("display_src_default", "nie wykryto — przyjęto 7\""),
        };
        const src = sources[info.source] || "";
        const line = w && h ? `${w}\u00d7${h} (${label})${src ? " — " + src : ""}` : "";
        const names = { auto: t("display_auto", "Automatycznie"), "7": '7"', "10": t("display_10_label", '10,1"') };
        const btn = (v) => {
            const on = v === setting;
            const style = (on
                ? `background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)`
                : `background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)`)
                + ";min-height:44px;min-width:44px";
            return `<button class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="${style}" data-display-profile="${v}" aria-pressed="${on}" onclick="Settings.chooseDisplayProfile('${v}')"${Settings._displayBusy ? " disabled" : ""}>${esc(names[v])}</button>`;
        };
        const det = info.detected && typeof info.detected === "object" ? info.detected : null;
        const detLine = setting !== "auto" && det && int(det.width) && int(det.height)
            ? `<p class="text-[10px] mt-1" style="color:var(--text-dim)" data-display-detected>${esc(t("display_detected_was", "Wykryty ekran"))}: ${int(det.width)}\u00d7${int(det.height)}</p>` : "";
        const legacy = info.explicit === true && setting === "auto"
            ? (info.explicit_ignored === true
                ? `<p class="text-[10px] mt-1" style="color:var(--text-dim)" data-display-legacy-ignored>${esc(t("display_legacy_ignored", "Rozmiar wpisany w config/local.yaml pominięty — wykryto inny ekran. „Przywróć domyślne” go usunie."))}</p>`
                : `<p class="text-[10px] mt-1" style="color:#fbbf24" data-display-legacy>${esc(t("display_legacy", "Rozmiar wpisany w config/local.yaml wygrywa z wykrytym — „Przywróć domyślne” go usunie."))}</p>`)
            : "";
        const knob = `<p class="text-[10px] mt-2" style="color:var(--text-dim)" data-display-knob>${esc(t("knob_panel", "Panel z pokrętłem"))}: ${esc(info.knob_panel === true ? t("knob_panel_yes", "jest") : t("knob_panel_no", "brak"))}</p>`;
        return `<div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)" data-display-card>
            <p class="text-[10px] font-bold uppercase tracking-wider mb-1" style="color:var(--text-dim)">${esc(t("display_screen", "Ekran"))}</p>
            <p class="text-xs mb-2" style="color:var(--color-on-surface)" data-display-line>${esc(line)}</p>
            <div class="flex gap-2" style="flex-wrap:wrap">${Settings.DISPLAY_PROFILES.map(btn).join("")}
                <button class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border);min-height:44px" data-display-reset onclick="Settings.setDisplayProfile('${setting === "custom" ? "auto" : setting}', true)"${Settings._displayBusy ? " disabled" : ""}>${esc(t("display_reset", "Przywróć domyślne"))}</button>
            </div>
            <p class="text-[10px] mt-2" style="color:var(--text-dim)">${esc(t("display_hint", "Automatycznie: 7\" 1024×600 albo 10,1\" 1540×720 — skala, obraz AA i DPI dopasowane do ekranu. „Przywróć domyślne” usuwa własne ustawienia skali i obrazu AA."))}</p>
            ${detLine}${legacy}${knob}
            <p class="text-xs mt-2" style="color:#f87171" role="status" data-display-note>${esc(Settings._displayNote || "")}</p>
        </div>`;
    },

    /** Panel class of a size, as src/core/display_profile.classify():
     *  "10" wide (aspect >= 1.95), "7" ~1024x600, else null. */
    displayClass(w, h) {
        if (!(Number.isInteger(w) && Number.isInteger(h) && w > 0 && h > 0)) return null;
        if (w / h >= 1.95) return "10";
        if (Math.abs(w - 1024) <= 32 && Math.abs(h - 600) <= 32) return "7";
        return null;
    },

    /** A profile button of "Ekran". Forcing 7" / 10,1" on a screen that was
     *  detected as something else asks first: one stray tap on "10,1"" on
     *  the 7" panel would change the scale and the AA picture. */
    chooseDisplayProfile(profile) {
        if (!Settings.DISPLAY_PROFILES.includes(profile) || Settings._displayBusy) return;
        const cfg = (App.getConfig && App.getConfig()) || {};
        const info = cfg.display && typeof cfg.display === "object" ? cfg.display : {};
        const det = info.detected && typeof info.detected === "object" ? info.detected : null;
        const detClass = det ? Settings.displayClass(det.width, det.height) : undefined;
        if (profile === "auto" || !det || detClass === profile || info.setting === profile) {
            Settings.setDisplayProfile(profile, false);
            return;
        }
        const esc = Settings._esc;
        const t = (k, fb) => App.t(k, fb);
        const names = { "7": '7"', "10": t("display_10_label", '10,1"') };
        const detName = names[detClass] || t("display_custom", "inny");
        const text = t("display_force_confirm", "Wykryto {size} ({det}). Wymusić {want}? Skala zmieni się od razu, obraz AA po restarcie AA.")
            .replace("{size}", `${Number(det.width) | 0}×${Number(det.height) | 0}`)
            .replace("{det}", detName).replace("{want}", names[profile]);
        let overlay = document.getElementById("display-profile-modal");
        if (!overlay) {
            overlay = document.createElement("div");
            overlay.id = "display-profile-modal";
            document.body.appendChild(overlay);
        }
        overlay.className = "fixed inset-0 flex items-center justify-center p-4";
        overlay.style.background = "rgba(0,0,0,0.85)";
        overlay.style.zIndex = "200";
        overlay.innerHTML = `
            <div class="rounded-2xl p-6 shadow-2xl text-center"
                 style="width:380px;max-width:100%;background:var(--card-bg);border:1px solid var(--card-border);color:var(--color-on-surface)">
                <p class="text-xs mb-6" style="color:var(--text-mid)" data-display-confirm>${esc(text)}</p>
                <div class="flex gap-3 justify-center">
                    <button class="rounded-xl text-xs font-bold hover:opacity-80"
                            style="background:var(--card-border);color:var(--text-mid);padding:10px 20px;min-height:44px"
                            data-display-confirm-cancel
                            onclick="document.getElementById('display-profile-modal').remove()">
                        ${esc(t("cancel", "Anuluj"))}
                    </button>
                    <button class="rounded-xl text-xs font-bold hover:opacity-80"
                            style="background:var(--color-primary);color:#fff;padding:10px 24px;min-height:44px"
                            data-display-confirm-ok
                            onclick="document.getElementById('display-profile-modal').remove(); Settings.setDisplayProfile('${profile}', false)">
                        ${esc(t("display_force", "Wymuś"))} ${esc(names[profile])}
                    </button>
                </div>
            </div>`;
    },

    /** Settings → "Ekran": POST /api/display with one of DISPLAY_PROFILES
     *  (and reset). The new interface scale is applied at once; AA keeps
     *  running (its picture card then offers the restart). */
    async setDisplayProfile(profile, reset) {
        if (!Settings.DISPLAY_PROFILES.includes(profile) || Settings._displayBusy) return;
        const t = (k, fb) => App.t(k, fb);
        Settings._displayBusy = true;
        Settings._displayNote = "";
        try {
            const res = await fetch("/api/display", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ profile: profile, reset: reset === true }),
            });
            const body = await res.json();
            if (!res.ok || !body || body.ok !== true) throw new Error("refused");
            if (body.persisted === false) {
                Settings._displayNote = t("display_not_persisted",
                    "Nie zapisano na dysku — ustawienie zniknie po wyłączeniu auta");
            }
            const fresh = Settings.aaPictureNorm(body.aa_settings);
            if (fresh) Settings._aa.picture = fresh;
            Settings._displayBusy = false;
            App.applyDisplayInfo(body.display);
        } catch (e) {
            Settings._displayNote = t("display_refused", "Nie zapisano ustawienia ekranu");
        } finally {
            Settings._displayBusy = false;
        }
        if (!App.getCurrentScreen || App.getCurrentScreen() === "settings") App.navigateTo("settings");
    },

    /** Settings → "Obraz Android Auto": save one of fit / resolution / dpi
     *  through POST /api/config. Never restarts AA — the card offers the
     *  restart button when the running AA uses other settings. */
    async setAAPicture(field, value) {
        const keys = { fit: "aa_fit", resolution: "aa_resolution", dpi: "aa_dpi" };
        const allowed = { fit: Settings.AA_FITS, resolution: Settings.AA_RESOLUTIONS,
                          dpi: Settings.AA_DPI_STEPS };
        if (!keys[field] || !allowed[field].includes(value) || Settings._aa.pictureBusy) return;
        const t = (k, fb) => App.t(k, fb);
        const prev = Settings._aa.picture;
        Settings._aa.picture = Object.assign({ fit: null, resolution: null, dpi: null,
                                               restart_needed: false }, prev || {},
                                             { [field]: value });
        Settings._aa.pictureNote = "";
        Settings._aa.pictureNoteWarn = false;
        Settings._aa.pictureBusy = true;
        App.navigateTo("settings");
        try {
            const res = await fetch("/api/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ [keys[field]]: value }),
            });
            const body = await res.json();
            if (!res.ok || !body || body.ok !== true) throw new Error("refused");
            const fresh = Settings.aaPictureNorm(body.aa_settings);
            if (fresh) Settings._aa.picture = fresh;
            if (body.persisted === false) {
                // Saved in memory only: every engine-off is a hard power
                // cut, so the setting is lost at the next car start (amber:
                // a warning, not a refusal).
                Settings._aa.pictureNote = t("aa_picture_not_persisted",
                    "Nie zapisano na dysku — ustawienie zniknie po wyłączeniu auta");
                Settings._aa.pictureNoteWarn = true;
            }
        } catch (e) {
            Settings._aa.picture = prev;
            Settings._aa.pictureNote = t("aa_picture_refused", "Nie udało się zapisać ustawienia AA");
        } finally {
            Settings._aa.pictureBusy = false;
        }
        if (!App.getCurrentScreen || App.getCurrentScreen() === "settings") {
            App.navigateTo("settings");
        }
    },

    async toggleAAAutoRestart() {
        const next = !Settings._aa.autoRestart;
        Settings._aa.autoRestart = next;
        App.navigateTo("settings");
        try {
            await fetch("/api/aa/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ auto_restart: next }),
            });
        } catch (e) {
            Settings._aa.autoRestart = !next;
            App.navigateTo("settings");
        }
    },

    /** "Restartuj AA teraz" on the picture card: with a live AA session
     *  (navigation, a call) ask first — a stray tap must not drop it. Not
     *  connected: restart at once. */
    restartAAConfirm() {
        if (Settings._aa.restarting) return;
        if (Settings._aa.liveStatus !== "connected") {
            Settings.restartAA();
            return;
        }
        const esc = Settings._esc;
        const t = (k, fb) => App.t(k, fb);
        let overlay = document.getElementById("aa-restart-modal");
        if (!overlay) {
            overlay = document.createElement("div");
            overlay.id = "aa-restart-modal";
            document.body.appendChild(overlay);
        }
        overlay.className = "fixed inset-0 flex items-center justify-center p-4";
        overlay.style.background = "rgba(0,0,0,0.85)";
        overlay.style.zIndex = "200";
        overlay.innerHTML = `
            <div class="rounded-2xl p-6 shadow-2xl text-center"
                 style="width:380px;max-width:100%;background:var(--card-bg);border:1px solid var(--card-border);color:var(--color-on-surface)">
                <p class="text-xs mb-6" style="color:var(--text-mid)" data-aa-restart-confirm>${esc(t("aa_restart_confirm", "Android Auto rozłączy się na ok. 10 s (nawigacja/rozmowa). Restartować teraz?"))}</p>
                <div class="flex gap-3 justify-center">
                    <button class="rounded-xl text-xs font-bold hover:opacity-80"
                            style="background:var(--card-border);color:var(--text-mid);padding:10px 20px;min-height:44px"
                            onclick="document.getElementById('aa-restart-modal').remove()">
                        ${esc(t("cancel", "Anuluj"))}
                    </button>
                    <button class="rounded-xl text-xs font-bold hover:opacity-80"
                            style="background:var(--color-primary);color:#fff;padding:10px 24px;min-height:44px"
                            onclick="document.getElementById('aa-restart-modal').remove(); Settings.restartAA()">
                        ${esc(t("aa_restart_now", "Restartuj AA teraz"))}
                    </button>
                </div>
            </div>`;
    },

    /** Live push: keep the card's "restart AA" hint true to what is
     *  running (AA may be restarted from A2, by the watchdog or by a car
     *  restart while the kiosk stays up). Returns true if it changed. */
    aaLiveSync(data) {
        if (!data) return false;
        if (typeof data.aa_status === "string") Settings._aa.liveStatus = data.aa_status;
        const p = Settings._aa.picture;
        if (!p || typeof data.aa_restart_needed !== "boolean"
            || p.restart_needed === data.aa_restart_needed) return false;
        p.restart_needed = data.aa_restart_needed;
        return true;
    },

    async restartAA() {
        Settings._aa.restarting = true;
        App.navigateTo("settings");
        try {
            await fetch("/api/aa/restart", { method: "POST" });
        } catch (e) {}
        setTimeout(() => {
            Settings._aa.restarting = false;
            if (!App.getCurrentScreen || App.getCurrentScreen() === "settings") {
                App.navigateTo("settings");
            }
        }, 3000);
        // restart() takes ~10 s; then the running AA has the new picture
        // settings and the "restart AA" hint goes away.
        setTimeout(() => Settings.aaLoad(true), 15000);
    },

    async modulesLoad(force) {
        if (Settings._modules.loaded && !force) return;
        try {
            const res = await fetch("/api/modules");
            const data = await res.json();
            Settings._modules.list = Array.isArray(data.modules) ? data.modules : [];
            Settings._modules.restartRequired = !!data.restart_required;
            // local.yaml written for an older base (bcm_config_test.yaml):
            // until it is migrated nothing from this card is saved.
            const mig = data.config_migration;
            Settings._modules.migration = mig && typeof mig === "object"
                && typeof mig.command === "string" ? mig : null;
            Settings._modules.loaded = true;
            Settings._modulesRedraw(false);
        } catch (e) { /* keep last known state */ }
    },

    _t() {
        return (App.t ? App.t.bind(App) : (k, d) => d);
    },

    /** Redraw only the Moduły card. A full App.navigateTo("settings")
     *  rebuilds .content-area and puts its scroll back at the top — the card
     *  sits near the bottom of Settings, so on the 1024x600 panel the
     *  question (and the save status) would be drawn below the screen while
     *  the tapped checkbox just flips back. Same pattern as update() for
     *  [data-tether-slot]. `reveal`: after an action, scroll the question /
     *  status (drawn under the tapped row) into view by the smallest amount.
     *  Without the card in the DOM (the driver left Settings while a
     *  request was in flight) the state is only kept for the next visit —
     *  never pull the driver back to Settings. */
    _modulesRedraw(reveal) {
        const slot = document.querySelector("[data-modules-card]");
        if (!slot) {
            if (App.getCurrentScreen && App.getCurrentScreen() === "settings") {
                App.navigateTo("settings");
            }
            return;
        }
        slot.innerHTML = Settings.modulesCardHtml(Settings._modules, Settings._t());
        if (!reveal) return;
        const el = slot.querySelector("[data-module-question]")
            || slot.querySelector("[data-modules-status]");
        if (el && typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "nearest" });
    },

    /** Checkbox changed. A toggle with consequences opens a question under
     *  the module's row instead of saving: switching on a module whose
     *  dependencies do not run, or switching off one that others need.
     *  Everything else is saved at once. The checkbox is redrawn from the
     *  list, so until the driver confirms it shows the saved state. */
    async moduleToggle(name, enabled) {
        const mods = Settings._modules;
        const m = mods.list.find(x => x && x.name === name);
        if (!m || typeof enabled !== "boolean") return;
        const t = Settings._t();
        if (enabled && m.available === false) {
            mods.status = t("module_unavailable", "niedostępny w tej wersji");
            mods.statusName = name;
            Settings._modulesRedraw(true);
            return;
        }
        const blocked = Array.isArray(m.blocked_by) ? m.blocked_by : [];
        if (enabled && blocked.length) {
            mods.confirm = { name, action: "enable", blocked,
                             needs: Array.isArray(m.needs) ? m.needs : null };
            Settings._modulesRedraw(true);
            return;
        }
        const stops = Array.isArray(m.would_stop) ? m.would_stop : [];
        if (!enabled && stops.length) {
            mods.confirm = { name, action: "disable", stops };
            Settings._modulesRedraw(true);
            return;
        }
        mods.confirm = null;
        await Settings._modulePost({ name, enabled });
    },

    /** "Włącz z zależnościami" in the row of a module that is ON but does
     *  not run (a dependency is off, or on but itself blocked): the same
     *  question as for enabling, listing what the server says has to be
     *  switched on (`needs`). Nothing is saved before the driver confirms. */
    moduleFixDeps(name) {
        const mods = Settings._modules;
        const m = mods.list.find(x => x && x.name === name);
        if (!m || !m.enabled || m.runs || !Array.isArray(m.needs) || !m.needs.length) return;
        mods.confirm = { name, action: "enable", already: true,
                         blocked: Array.isArray(m.blocked_by) ? m.blocked_by : [],
                         needs: m.needs };
        Settings._modulesRedraw(true);
    },

    /** Answer to the open question: "deps" (enable with dependencies),
     *  "only" (save this toggle alone), "disable", or "cancel". */
    async moduleConfirm(choice) {
        const c = Settings._modules.confirm;
        Settings._modules.confirm = null;
        if (!c || choice === "cancel") {
            Settings._modulesRedraw(false);
            return;
        }
        if (c.action === "enable" && (choice === "deps" || choice === "only")) {
            const withDeps = choice === "deps" && Array.isArray(c.needs) && c.needs.length > 0;
            await Settings._modulePost({ name: c.name, enabled: true, with_deps: withDeps });
        } else if (c.action === "disable" && choice === "disable") {
            await Settings._modulePost({ name: c.name, enabled: false });
        } else {
            Settings._modulesRedraw(false);
        }
    },

    async _modulePost(body) {
        const mods = Settings._modules;
        if (mods.busy) return;               // double tap while saving
        mods.busy = true;
        const t = Settings._t();
        try {
            const res = await fetch("/api/modules", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            let data = {};
            try { data = await res.json(); } catch (e) { /* non-JSON error page */ }
            if (res.ok && data && data.ok) {
                if (Array.isArray(data.modules)) {
                    mods.list = data.modules;
                } else {
                    const m = mods.list.find(x => x && x.name === body.name);
                    if (m) m.enabled = body.enabled;
                }
                mods.restartRequired = !!data.restart_required;
                let msg = data.restart_required
                    ? t("module_saved_restart", "Zapisano — wymaga restartu BCM")
                    : t("module_saved", "Zapisano");
                if (Array.isArray(data.enabled_also) && data.enabled_also.length) {
                    msg += " — " + t("module_enabled_also", "włączono też: {deps}")
                        .replace("{deps}", () => data.enabled_also.map(String).join(", "));
                }
                if (data.persisted === false) {
                    msg += " — " + t("module_not_persisted",
                        "nie zapisano w local.yaml — zmiana zniknie po restarcie");
                }
                mods.status = msg;
            } else if (data && data.error === "disarm_first") {
                // The parked-car alarm is armed: switching it off on BCM is
                // not an owner proof (the phone keeps guarding anyway).
                mods.status = t("module_disarm_first",
                    "Najpierw rozbrój alarm na postoju (telefon właściciela albo kod w wierszu „Postój”) — wyłączenie z BCM nie rozbraja");
            } else {
                mods.status = (data && typeof data.error === "string")
                    ? data.error : ("HTTP " + res.status);
            }
        } catch (e) {
            mods.status = "error: " + e;
        }
        mods.statusName = typeof body.name === "string" ? body.name : null;
        mods.busy = false;
        Settings._modulesRedraw(true);
    },

    /** name -> module of the list (a Map: a module called "__proto__" or
     *  "constructor" must not reach Object.prototype). */
    _moduleIndex(list) {
        const byName = new Map();
        if (Array.isArray(list)) {
            list.forEach(m => { if (m && typeof m.name === "string") byName.set(m.name, m); });
        }
        return byName;
    },

    /** One dependency as the driver should read it. A dependency that is
     *  switched ON but does not run is not "off" — telling the driver to
     *  enable it would send them to the wrong toggle; its own dependency is
     *  the cause (the row of that module says which). */
    _moduleDepLabel(name, byName, t) {
        const d = byName ? byName.get(String(name)) : undefined;
        if (d && d.available === false) {
            return `${name} (${t("module_unavailable", "niedostępny w tej wersji")})`;
        }
        if (d && d.enabled && !d.runs) {
            return `${name} (${t("module_dep_blocked", "włączony, ale nie działa")})`;
        }
        return String(name);
    },

    /** "a, b lub c" for requirement groups ([["a"], ["b", "c"]]); with
     *  `byName` (see _moduleIndex) each name says why it does not run. */
    _moduleGroupsText(groups, t, byName) {
        if (!Array.isArray(groups)) return "";
        const or = " " + t("module_or", "lub") + " ";
        const label = byName ? (n => Settings._moduleDepLabel(n, byName, t)) : String;
        return groups.filter(Array.isArray)
            .map(g => g.map(label).join(or))
            .filter(Boolean).join(", ");
    },

    /** One module: checkbox (data-module, never inline data in JS), name,
     *  description, hardware note, requirements, and why it will not start /
     *  that it needs a restart. For a module that is on but blocked it shows
     *  the server's `needs` (what actually has to be switched on — for a
     *  chain that is the root, not the direct dependency) with a "Włącz z
     *  zależnościami" button. `byName`: the whole list (_moduleIndex), for
     *  the dependency labels. Every value escaped; inline styles only. */
    moduleRowHtml(m, t, byName) {
        t = t || ((k, d) => d);
        if (!m || typeof m !== "object" || typeof m.name !== "string") return "";
        const esc = Settings._esc;
        const unavailable = m.available === false;
        // A planned module cannot be switched on; one that is on anyway
        // (hand-edited local.yaml) can still be switched off.
        const disabled = unavailable && !m.enabled;
        const req = [];
        if (Array.isArray(m.requires)) m.requires.forEach(n => req.push([n]));
        if (Array.isArray(m.requires_any)) m.requires_any.forEach(g => req.push(g));
        const lines = [];
        if (m.hardware) {
            lines.push(`<span data-module-hw style="color:var(--text-mid)">${esc(t("module_hardware", "Sprzęt"))}: ${esc(m.hardware)}</span>`);
        }
        if (req.length) {
            lines.push(`<span style="color:var(--text-dim)">${esc(t("module_requires", "wymaga"))}: ${esc(Settings._moduleGroupsText(req, t))}</span>`);
        }
        let fix = "";
        if (unavailable) {
            lines.push(`<span data-module-unavailable style="color:var(--text-dim);font-style:italic">${esc(t("module_unavailable", "niedostępny w tej wersji"))}</span>`);
        } else if (m.enabled && !m.runs && m.reason === "cycle") {
            lines.push(`<span data-module-blocked style="color:#d97706;font-weight:700">${esc(t("module_cycle", "nie wystartuje — błąd katalogu modułów"))}</span>`);
        } else if (m.enabled && !m.runs && Array.isArray(m.needs) && m.needs.length) {
            lines.push(`<span data-module-blocked style="color:#d97706;font-weight:700">${esc(t("module_blocked_needs", "nie wystartuje — trzeba włączyć"))}: ${esc(m.needs.map(String).join(", "))}</span>`);
            // The name travels in a data attribute, never inside the JS.
            fix = `<button type="button" data-module-fix="${esc(m.name)}" onclick="Settings.moduleFixDeps(this.dataset.moduleFix)" style="align-self:flex-start;margin-top:2px;padding:4px 10px;border-radius:8px;font-size:10px;font-weight:700;border:none;background:var(--color-primary);color:#fff">${esc(t("module_enable_with_deps", "Włącz z zależnościami"))}</button>`;
        } else if (m.enabled && !m.runs && Array.isArray(m.blocked_by) && m.blocked_by.length) {
            lines.push(`<span data-module-blocked style="color:#d97706;font-weight:700">${esc(t("module_blocked", "nie wystartuje — brak"))}: ${esc(Settings._moduleGroupsText(m.blocked_by, t, byName))}</span>`);
        }
        if (m.restart_pending) {
            lines.push(`<span data-module-restart style="color:var(--color-primary);font-weight:700">${esc(t("module_restart_pending", "wymaga restartu BCM"))}</span>`);
        }
        // The fix button sits outside the <label>: a tap on it must not
        // also toggle the checkbox.
        return `<div data-module-cell="${esc(m.name)}" style="display:flex;flex-direction:column;border-bottom:1px solid var(--card-border);padding:4px 0;min-width:0">
        <label data-module-row="${esc(m.name)}" style="display:flex;align-items:flex-start;gap:8px;cursor:${disabled ? "default" : "pointer"};opacity:${disabled ? "0.6" : "1"}">
            <input type="checkbox" data-module="${esc(m.name)}" ${m.enabled ? "checked" : ""} ${disabled ? "disabled" : ""}
                style="margin-top:0;flex:none" onchange="Settings.moduleToggle(this.dataset.module, this.checked)">
            <span style="display:flex;flex-direction:column;gap:1px;min-width:0;flex:1;font-size:9px;line-height:1.3">
                <span style="display:flex;gap:6px;align-items:baseline;min-width:0">
                    <span style="font-size:11px;font-weight:700;color:var(--color-on-surface);flex:none">${esc(m.name)}</span>
                    <span style="color:var(--text-dim);margin-left:auto;text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0">${esc(m.description)}</span>
                </span>
                ${lines.join("")}
            </span>
        </label>${fix ? `<span style="padding-left:32px">${fix}</span>` : ""}
        </div>`;
    },

    /** The open question (see moduleToggle), or ''. Buttons carry fixed
     *  choice words only — the module name is never part of the JS.
     *  `byName` (_moduleIndex) marks dependencies that are on but blocked. */
    moduleConfirmHtml(c, t, byName) {
        t = t || ((k, d) => d);
        if (!c || typeof c !== "object" || typeof c.name !== "string") return "";
        const esc = Settings._esc;
        const btn = (choice, label, primary) =>
            `<button type="button" data-module-confirm="${choice}" onclick="Settings.moduleConfirm('${choice}')" style="padding:6px 12px;border-radius:8px;font-size:11px;font-weight:700;border:none;${primary ? "background:var(--color-primary);color:#fff" : "background:var(--card-border);color:var(--text-mid)"}">${esc(label)}</button>`;
        const sub = (key, fallback, deps) => t(key, fallback)
            .replace("{name}", () => c.name).replace("{deps}", () => deps);
        let text = "";
        let buttons = "";
        if (c.action === "enable") {
            const missing = Settings._moduleGroupsText(c.blocked, t, byName);
            text = esc(sub("module_needs_title", "„{name}” wymaga modułów, które nie działają: {deps}.", missing));
            if (Array.isArray(c.needs) && c.needs.length) {
                text += " " + esc(sub("module_enable_also", "Włączyć też: {deps}?", c.needs.map(String).join(", ")));
                buttons = btn("deps", t("module_enable_with_deps", "Włącz z zależnościami"), true);
                // Already on (the row's fix button): "only this one" would change nothing.
                if (!c.already) buttons += btn("only", t("module_enable_only", "Tylko ten moduł"), false);
            } else {
                text += " " + esc(sub("module_deps_unavailable",
                    "Potrzebne moduły nie są dostępne w tej wersji — „{name}” nie wystartuje.", ""));
                if (!c.already) buttons = btn("only", t("module_enable_anyway", "Zapisz mimo to"), false);
            }
        } else if (c.action === "disable") {
            const stops = Array.isArray(c.stops) ? c.stops.map(String).join(", ") : "";
            text = esc(sub("module_disable_stops", "Wyłączenie „{name}” zatrzyma też: {deps}.", stops));
            buttons = btn("disable", t("module_disable", "Wyłącz"), true);
        } else {
            return "";
        }
        buttons += btn("cancel", t("module_cancel", "Anuluj"), false);
        return `<div data-module-question="${esc(c.action)}" style="margin:4px 0 8px 0;padding:8px 12px;border-radius:12px;border:1px solid #d97706;background:var(--card-bg);font-size:11px;line-height:1.4;color:var(--color-on-surface)">
            <p style="margin:0 0 8px 0">${text}</p>
            <div style="display:flex;flex-wrap:wrap;gap:8px">${buttons}</div>
        </div>`;
    },

    /** Body of the Moduły card: restart banner, the module list grouped by
     *  catalog ``group``, and the open question / last save status. Those
     *  two are drawn right under the grid line of the module they are about
     *  (across both columns), so they appear next to the checkbox the
     *  driver just tapped instead of at the top of a card taller than the
     *  screen; without a module they go to the top of the card. */
    modulesCardHtml(state, t) {
        t = t || ((k, d) => d);
        const esc = Settings._esc;
        state = state || {};
        const list = Array.isArray(state.list) ? state.list.filter(m => m && typeof m.name === "string") : [];
        const byName = Settings._moduleIndex(list);
        const confirm = state.confirm && typeof state.confirm === "object"
            && typeof state.confirm.name === "string" ? state.confirm : null;
        const statusHtml = state.status
            ? `<p data-modules-status style="margin:4px 0 8px 0;font-size:10px;color:var(--color-primary)">${esc(state.status)}</p>`
            : "";
        const statusName = statusHtml && typeof state.statusName === "string"
            && byName.has(state.statusName) ? state.statusName : null;
        const confirmName = confirm && byName.has(confirm.name) ? confirm.name : null;
        let html = "";
        const mig = state.migration && typeof state.migration === "object"
            && typeof state.migration.command === "string" ? state.migration : null;
        if (mig) {
            // Everything escaped: the command carries file paths only, but the
            // page never trusts a server string as markup.
            const recorded = typeof mig.recorded === "string" ? mig.recorded : "";
            const base = typeof mig.base === "string" ? mig.base : "";
            html += `<div data-config-migration style="margin:0 0 8px 0;padding:6px 10px;border-radius:8px;border:1px solid var(--color-primary);font-size:11px;line-height:1.35">
                <p style="margin:0 0 4px 0;font-weight:700;color:var(--color-primary)">${esc(t("config_migration_title", "Zmiany nie są zapisywane — przenieś config/local.yaml na nową bazę"))}</p>
                <p style="margin:0 0 4px 0;color:var(--text-mid)">${esc(t("config_migration_body", "local.yaml jest zapisany dla {recorded}, a BCM działa z {base}. Ustawienia działają, ale zmiany z ekranu znikną po restarcie. Na komputerze (SSH):").replace("{recorded}", recorded).replace("{base}", base))}</p>
                <p style="margin:0;font-family:monospace;font-size:10px;color:var(--text-mid);overflow-wrap:anywhere">${esc(mig.command)}</p>
                <p style="margin:4px 0 0 0;color:var(--text-dim)">${esc(t("config_migration_then", "potem to samo z --write i restart BCM"))}</p>
            </div>`;
        }
        if (state.restartRequired) {
            html += `<p data-modules-restart style="margin:0 0 8px 0;padding:6px 10px;border-radius:8px;background:var(--card-border);color:var(--color-primary);font-size:11px;font-weight:700">${esc(t("module_restart_pending", "wymaga restartu BCM"))}</p>`;
        }
        if (statusHtml && statusName === null) html += statusHtml;
        if (confirm && confirmName === null) html += Settings.moduleConfirmHtml(confirm, t, byName);
        const notesFor = (name) => {
            let h = "";
            if (name === confirmName) h += Settings.moduleConfirmHtml(confirm, t, byName);
            if (name === statusName) h += statusHtml;
            return h ? `<div data-module-notes="${esc(name)}" style="grid-column:1/-1;min-width:0">${h}</div>` : "";
        };
        const known = Settings._moduleGroups.map(g => g[0]);
        const groups = Settings._moduleGroups.slice();
        list.forEach(m => {
            const g = typeof m.group === "string" ? m.group : "";
            if (!known.includes(g)) { known.push(g); groups.push([g, "", g]); }
        });
        groups.forEach(([key, tkey, fallback]) => {
            const items = list.filter(m => (typeof m.group === "string" ? m.group : "") === key);
            if (!items.length) return;
            const cells = [];
            items.forEach((m, i) => {
                cells.push(Settings.moduleRowHtml(m, t, byName));
                // End of a grid line (2 columns) or of the group: the notes
                // of both modules on this line, so no row is pushed aside.
                if (i % 2 === 1 || i === items.length - 1) {
                    items.slice(i - (i % 2), i + 1).forEach(x => cells.push(notesFor(x.name)));
                }
            });
            html += `<p data-module-group="${esc(key)}" style="margin:8px 0 2px 0;font-size:9px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:var(--text-dim)">${esc(tkey ? t(tkey, fallback) : fallback)}</p>
                <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:16px">${cells.join("")}</div>`;
        });
        return html;
    },

    async radioRefresh() {
        try {
            const res = await fetch("/api/radio/status");
            Settings._radio = await res.json();
        } catch (e) { /* keep last known state */ }
    },

    async toggleBT() {
        if (Settings._radioBusy) return;
        Settings._radioBusy = true;
        const next = !Settings._radio.bt.powered;
        // Optimistic UI flip so the toggle visibly responds while the
        // backend works (rfkill + bluetoothctl can take ~1s).
        Settings._radio.bt.powered = next;
        App.navigateTo("settings");
        try {
            const res = await fetch("/api/radio/bt", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({enabled: next}),
            });
            const d = await res.json();
            Settings._radio.bt.powered = !!d.powered;
        } catch (e) {
            Settings._radio.bt.powered = !next;
        }
        Settings._radioBusy = false;
        await Settings.radioRefresh();
        App.navigateTo("settings");
    },

    async toggleWiFi() {
        if (Settings._radioBusy) return;
        Settings._radioBusy = true;
        const next = !Settings._radio.wifi.running;
        Settings._radio.wifi.running = next;
        App.navigateTo("settings");
        try {
            const res = await fetch("/api/radio/wifi", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({enabled: next}),
            });
            const d = await res.json();
            Settings._radio.wifi.running = !!d.running;
        } catch (e) {
            Settings._radio.wifi.running = !next;
        }
        Settings._radioBusy = false;
        // Toggling resolves any pending "restart needed" state.
        Settings._wifi.restartRequired = false;
        await Settings.radioRefresh();
        App.navigateTo("settings");
    },

    _wifiFetchedAt: 0,
    async wifiLoad(force) {
        // Throttle: this is invoked from render() and would otherwise
        // re-fire every time the JSON response triggers another
        // navigateTo("settings") → render() → wifiLoad() cycle. Cap
        // it at one refresh per 3 s (same gate as radioRefresh), or
        // pass force=true on user actions that need fresh values.
        const now = Date.now();
        if (!force && now - Settings._wifiFetchedAt < 3000) return;
        Settings._wifiFetchedAt = now;
        try {
            const res = await fetch("/api/wifi/config");
            if (!res.ok) return;
            const d = await res.json();
            Settings._wifi.ssid = d.ssid || "";
            Settings._wifi.password = d.password || "";
            Settings._wifi.channel = d.channel || 6;
            Settings._wifi.mode = d.mode || "p2p_go";
            Settings._wifi.live_ssid = d.live_ssid || "";
            Settings._wifi.live_password = d.live_password || "";
            Settings._wifi.live_bssid = d.live_bssid || "";
            Settings._wifi.alfa_net_enabled = d.alfa_net_enabled !== false;
            Settings._wifi.alfa_net_ssid = d.alfa_net_ssid || "ALFA-NET";
            Settings._wifi.alfa_net_password = d.alfa_net_password || "";
            Settings._wifi.internet_share_available =
                d.internet_share_available === true;
            Settings._wifi.loaded = true;
            App.navigateTo("settings");
        } catch (e) {}
    },

    wifiUpdate(field, value) {
        if (field === "channel") {
            const n = parseInt(value, 10);
            Settings._wifi.channel = Number.isFinite(n) ? n : value;
        } else {
            Settings._wifi[field] = value;
        }
    },

    wifiTogglePwd() {
        Settings._wifi.showPwd = !Settings._wifi.showPwd;
        App.navigateTo("settings");
    },

    async wifiSave() {
        const ssid = (Settings._wifi.ssid || "").trim();
        const pwd = Settings._wifi.password || "";
        const ch = parseInt(Settings._wifi.channel, 10);
        const valid5 = new Set([36, 40, 44, 48, 149, 153, 157, 161, 165]);
        if (!ssid || ssid.length > 32) {
            Settings._wifi.status = "SSID required (1-32 chars)";
            App.navigateTo("settings");
            return;
        }
        if (pwd.length < 8 || pwd.length > 63) {
            Settings._wifi.status = "Password must be 8-63 chars";
            App.navigateTo("settings");
            return;
        }
        if (!Number.isFinite(ch) || !((ch >= 1 && ch <= 13) || valid5.has(ch))) {
            Settings._wifi.status = "Channel must be 1-13 or 36-165 (5 GHz)";
            App.navigateTo("settings");
            return;
        }
        // ALFA-NET secondary AP — only validate when changed from defaults.
        const anSsid = (Settings._wifi.alfa_net_ssid || "").trim();
        const anPwd = Settings._wifi.alfa_net_password || "";
        if (anPwd && (anPwd.length < 8 || anPwd.length > 63)) {
            Settings._wifi.status = "ALFA-NET password must be 8-63 chars";
            App.navigateTo("settings");
            return;
        }
        Settings._wifi.saving = true;
        Settings._wifi.status = "";
        App.navigateTo("settings");
        try {
            const res = await fetch("/api/wifi/config", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({
                    ssid, password: pwd, channel: ch,
                    alfa_net_enabled: !!Settings._wifi.alfa_net_enabled,
                    alfa_net_ssid: anSsid,
                    alfa_net_password: anPwd,
                }),
            });
            const d = await res.json();
            if (d.ok === false || d.error) {
                Settings._wifi.status = d.error || "Save failed";
            } else {
                Settings._wifi.restartRequired = !!d.restart_required;
                const apply = d.restart_required ? " — toggle Wi-Fi AP to apply" : "";
                // The change is live in both cases below, but would quietly
                // revert on the next BCM restart — say so instead of "Saved".
                // Strict checks: an older server without these fields = saved.
                if (Array.isArray(d.env_managed) && d.env_managed.length) {
                    Settings._wifi.status = "Applied until restart — password is " +
                        "managed by /etc/bcm/bcm.env" + apply;
                } else if (d.persisted === false) {
                    Settings._wifi.status = "Applied, but NOT saved (lost on restart)" + apply;
                } else {
                    Settings._wifi.status = "Saved" + apply;
                }
            }
        } catch (e) {
            Settings._wifi.status = "Save failed (network)";
        }
        Settings._wifi.saving = false;
        await Settings.radioRefresh();
        App.navigateTo("settings");
    },

    async setUnit(type, value) {
        const body = {};
        if (type === "speed") body.speed_unit = value;
        else if (type === "temp") body.temp_unit = value;
        try {
            const res = await fetch("/api/config", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
            // The unit tiles are highlighted from App.getConfig(), read once
            // at page load: keep it in step with what the server accepted,
            // or the old tile stays highlighted (the theme tile bug).
            if (res && res.ok) Object.assign(App.getConfig(), body);
            App.navigateTo("settings");
        } catch (e) {}
    },

    /** Settings → "Podpowiedzi" (modules.driver_hints): one accepted value,
     *  kept in step with App.getConfig() like the unit tiles. */
    async setHint(key, value) {
        const body = { [key]: value };
        try {
            const res = await fetch("/api/config", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
            if (res && res.ok) Object.assign(App.getConfig(), body);
            App.navigateTo("settings");
        } catch (e) {}
    },

    /** Settings → Motyw → "Układ A1": the main screen's layout, saved to
     *  display.dashboard.a1_layout (the server whitelists the value, see
     *  web_viewer._CONFIG_A1_LAYOUTS). The tile is re-highlighted from
     *  App.getConfig(), so the accepted value is copied there too; A1
     *  picks it up on its next render (screens/main.js). */
    async setA1Layout(value) {
        const body = { a1_layout: value };
        try {
            const res = await fetch("/api/config", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
            if (res && res.ok) Object.assign(App.getConfig(), body);
            App.navigateTo("settings");
        } catch (e) {}
    },

    async btMakeDiscoverable() {
        try {
            await fetch("/bt/discoverable", { method: "POST" });
        } catch (e) {}
        await Settings.btRefresh();
    },

    async btScan() {
        Settings._btScanning = true;
        App.navigateTo("settings");
        try {
            await fetch("/bt/scan", { method: "POST" });
        } catch (e) {}
        // Server-side scan runs ~15 s; refresh once at 10 s for early
        // discovered devices and again at 16 s to clear the spinner.
        setTimeout(() => Settings.btRefresh(), 10000);
        setTimeout(() => Settings.btRefresh(), 16000);
    },

    async btConnect(addr) {
        try {
            await fetch(`/bt/connect/${addr}`, { method: "POST" });
        } catch (e) {}
        await Settings.btRefresh();
    },

    async btDisconnect() {
        try {
            await fetch("/bt/disconnect", { method: "POST" });
        } catch (e) {}
        await Settings.btRefresh();
    },

    async btPair(addr) {
        console.log("[BT] Pairing:", addr);
        Settings._startPairingPoll();
        try {
            await fetch(`/bt/pair/${addr}`, { method: "POST" });
            console.log("[BT] Pair request completed");
        } catch (e) {
            console.error("[BT] Pair request failed:", e);
        }
        await Settings.btRefresh();
    },

    _pairingPopupVisible: false,
    _pairingPoll: null,
    _pairingPollCount: 0,

    _startPairingPoll() {
        if (Settings._pairingPoll) clearInterval(Settings._pairingPoll);
        Settings._pairingPollCount = 0;
        Settings._pairingPoll = setInterval(async () => {
            Settings._pairingPollCount++;
            if (Settings._pairingPollCount > 60) {
                clearInterval(Settings._pairingPoll);
                Settings._pairingPoll = null;
                Settings._hidePairingPopup();
                Settings.btRefresh();
                return;
            }
            try {
                const res = await fetch("/bt/pairing");
                const data = await res.json();
                if (data.pending && data.request) {
                    Settings._showPairingPopup(data.request);
                } else if (Settings._pairingPopupVisible) {
                    clearInterval(Settings._pairingPoll);
                    Settings._pairingPoll = null;
                    Settings._hidePairingPopup();
                    Settings.btRefresh();
                }
            } catch (e) {}
        }, 500);
    },

    _showPairingPopup(req) {
        if (Settings._pairingPopupVisible) return;
        Settings._pairingPopupVisible = true;
        const t = (App && App.t) ? App.t.bind(App) : (k, d) => d;
        let overlay = document.getElementById("bt-pairing-overlay");
        if (!overlay) {
            overlay = document.createElement("div");
            overlay.id = "bt-pairing-overlay";
            document.body.appendChild(overlay);
        }
        overlay.className = "fixed inset-0 z-[200] flex items-center justify-center";
        overlay.style.background = "rgba(0,0,0,0.85)";
        overlay.innerHTML = `<div style="background:var(--card-bg);border:1px solid var(--card-border)" class="rounded-2xl p-6 w-[360px] shadow-2xl text-center" style="color:var(--text-primary)">
            <span class="material-symbols-outlined text-4xl text-blue-400 mb-3">bluetooth</span>
            <h3 class="text-lg font-bold mb-2" style="color:var(--text-primary)">${t("bt_pair_confirm","Confirm Pairing")}</h3>
            <p class="text-sm mb-4" style="color:var(--text-dim)">${Settings._esc(req.address)}</p>
            <div class="rounded-xl py-4 px-6 mb-4" style="background:var(--color-surface)">
                <span class="text-3xl font-mono font-bold tracking-[0.3em]" style="color:var(--text-primary)">${Settings._esc(req.passkey || "------")}</span>
            </div>
            <p class="text-[10px] mb-4" style="color:var(--text-dim)">${t("bt_pair_match","Does this code match your device?")}</p>
            <div class="flex gap-3 justify-center">
                <button class="px-6 py-2 rounded-lg text-sm font-bold" style="background:var(--card-border);color:var(--text-mid)" onclick="Settings.btPairingRespond(false)">${t("reject","Reject")}</button>
                <button class="px-6 py-2 bg-green-600 rounded-lg text-sm font-bold text-white hover:bg-green-500" onclick="Settings.btPairingRespond(true)">${t("answer","Accept")}</button>
            </div>
        </div>`;
    },

    _hidePairingPopup() {
        Settings._pairingPopupVisible = false;
        const overlay = document.getElementById("bt-pairing-overlay");
        if (overlay) overlay.remove();
    },

    async btPairingRespond(accept) {
        console.log("[BT] Pairing response:", accept);
        try {
            await fetch("/bt/pairing/confirm", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({accept}),
            });
        } catch (e) {}
        if (Settings._pairingPoll) clearInterval(Settings._pairingPoll);
        Settings._hidePairingPopup();
        setTimeout(() => Settings.btRefresh(), 1000);
    },

    async btRemove(addr) {
        try { await fetch(`/bt/remove/${addr}`, { method: "POST" }); } catch (e) {}
        setTimeout(() => Settings.btRefresh(), 1000);
    },

    async btRefresh() {
        try {
            const res = await fetch("/bt/devices");
            const data = await res.json();
            Settings._btPaired = data.paired || [];
            Settings._btDiscovered = data.discovered || [];
            Settings._btScanning = false;
            App.navigateTo("settings");
        } catch (e) {
            Settings._btScanning = false;
        }
    },

    async swcLoad() {
        try {
            const res = await fetch("/api/config/swc");
            const data = await res.json();
            Settings._swcMapping = data.mapping || {};
            Settings._swcAllButtons = data.all_buttons || [];
            Settings._swcActions = data.actions || [];
        } catch (e) {
            console.error("[SWC] Load failed:", e);
        }
    },

    async swcSave() {
        if (!Settings._swcMapping) return;
        try {
            await fetch("/api/config/swc", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({ mapping: Settings._swcMapping }),
            });
        } catch (e) {
            console.error("[SWC] Save failed:", e);
        }
    },

    swcLearnStart(action, pod) {
        Settings._swcLearning = { action, pod };
        App.navigateTo("settings");
        fetch("/api/config/swc/learn", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ action, pod }),
        });
        if (Settings._swcLearnTimer) clearInterval(Settings._swcLearnTimer);
        Settings._swcLearnTimer = setInterval(async () => {
            try {
                const res = await fetch("/api/config/swc/learn");
                const data = await res.json();
                if (!data.active) {
                    clearInterval(Settings._swcLearnTimer);
                    Settings._swcLearnTimer = null;
                    if (data.result && Settings._swcMapping) {
                        if (!Settings._swcMapping[action]) Settings._swcMapping[action] = ["", ""];
                        Settings._swcMapping[action][pod] = data.result;
                    }
                    Settings._swcLearning = null;
                    App.navigateTo("settings");
                }
            } catch (e) {}
        }, 500);
    },

    swcLearnCancel() {
        if (Settings._swcLearnTimer) clearInterval(Settings._swcLearnTimer);
        Settings._swcLearnTimer = null;
        Settings._swcLearning = null;
        App.navigateTo("settings");
    },
};

App.registerScreen("settings", (() => {
    let _radioFetchedAt = 0;
    // Last phone_tether / GPS payload drawn; update() redraws only those rows.
    let _tetherKey = "null";
    let _gpsKey = "null";
    let _carPhoneKey = "null";
    let _agentKey = "null";
    let _netKey = "null";

    /** The "Internet i usługi" row as drawn (the whole summary). */
    function _netKeyOf(data) {
        return JSON.stringify((data && data.net_diag) || null);
    }

    function _tetherKeyOf(data) {
        return JSON.stringify((data && data.phone_tether) || null);
    }

    function _carPhoneKeyOf(data) {
        return JSON.stringify((data && data.car_phone) || null);
    }

    /** The "Czujniki telefonu" row as drawn: the light age in 5 s steps
     *  (it changes every second; the row need not be redrawn that often). */
    let _sensorsKey = "null";
    function _sensorsKeyOf(data) {
        const ps = (data && data.phone_sensors) || null;
        if (!ps || typeof ps !== "object") return "null";
        const age = typeof ps.lux_age_s === "number" ? Math.floor(ps.lux_age_s / 5) : null;
        return JSON.stringify(Object.assign({}, ps, { lux_age_s: age }));
    }

    function _agentKeyOf(data) {
        return JSON.stringify((data && data.car_phone_agent) || null);
    }

    /** What the crash SMS row shows (not the countdown — the window does). */
    let _crashKey = "null";
    function _crashKeyOf(data) {
        const cs = data && data.crash_sms;
        if (!cs || typeof cs !== "object") return "null";
        return JSON.stringify([cs.dry_run, cs.forced_dry_run_reason, cs.recipients_n, cs.test]);
    }

    /** The "Postój" row as drawn (the whole summary — it changes rarely). */
    let _parkKey = "null";
    function _parkKeyOf(data) {
        return JSON.stringify((data && data.parking_guard) || null) + "|" + Settings._park.msg;
    }

    /** The "Traccar" and "Ostatni postój" rows as drawn. */
    let _traccarKey = "null";
    let _lastParkKey = "null";
    /** The "Pilot WWW" row as drawn. */
    let _pilotKey = "null";

    /** The "Czuwanie kabiny" row as drawn (the whole summary). */
    let _cabinKey = "null";
    function _cabinKeyOf(data) {
        return JSON.stringify((data && data.cabin_watch) || null);
    }

    /** The "Wybudzanie" row as drawn (without the countdown). */
    let _remoteKey = "null";
    function _remoteKeyOf(data) {
        return Settings.remoteSessionRowKey(data && data.remote_session);
    }

    /** The "Jasność ekranu" row as drawn — without the live numbers (lux,
     *  %, minutes left), which brightnessLive() writes in place. */
    let _brightKey = "null";
    function _brightKeyOf(data) {
        return Settings.brightnessRowKey(data && data.auto_brightness);
    }

    /** The "Komunikaty głosowe" row as drawn. */
    let _voiceKey = "null";
    /** The "Paliwo" row as drawn (Settings.fuelRowKey). */
    let _fuelKey = "null";
    /** The "Wskaźniki" row as drawn (Settings.gaugesRowKey). */
    let _gaugesKey = "null";
    function _voiceKeyOf(data) {
        return Settings.voiceRowKey(data && data.voice_announce);
    }

    /** What the GPS row shows: gps_state without last_ts (it changes with
     *  every fix, the row does not show it) + the bnep0 IP of the hint. */
    function _gpsKeyOf(data) {
        const gs = data && data.gps_state;
        if (!gs || typeof gs !== "object") return "null";
        const pt = data.phone_tether;
        return JSON.stringify([gs.source, gs.state, gs.peer, gs.udp_port, gs.tcp_port,
            pt && pt.state === "connected" ? pt.ip : ""]);
    }

    /** Live data while Settings is open: only the phone-internet, car phone,
     *  phone agent and GPS rows change here (state / IP appear while the driver watches). Never a full
     *  re-render — that would reset the scroll position and the OSK. */
    function update(data) {
        const t = App.t.bind(App);
        if (Settings.aaLiveSync(data)) {
            const card = document.querySelector("[data-aa-picture]");
            if (card) card.outerHTML = Settings.aaPictureCardHtml(Settings._aa, t);
        }
        const key = _tetherKeyOf(data);
        if (key !== _tetherKey) {
            const slot = document.querySelector("[data-tether-slot]");
            if (slot) {
                _tetherKey = key;
                slot.innerHTML = Settings.tetherRowHtml(data && data.phone_tether, t);
            }
        }
        const netKey = _netKeyOf(data);
        if (netKey !== _netKey) {
            const slot = document.querySelector("[data-net-diag-slot]");
            if (slot) {
                _netKey = netKey;
                slot.innerHTML = Settings.netDiagRowHtml(data && data.net_diag, t);
            }
        }
        const carKey = _carPhoneKeyOf(data);
        if (carKey !== _carPhoneKey) {
            const slot = document.querySelector("[data-car-phone-slot]");
            if (slot) {
                _carPhoneKey = carKey;
                slot.innerHTML = Settings.carPhoneRowHtml(data && data.car_phone, t);
            }
        }
        const sensorsKey = _sensorsKeyOf(data);
        if (sensorsKey !== _sensorsKey) {
            const slot = document.querySelector("[data-phone-sensors-slot]");
            if (slot) {
                _sensorsKey = sensorsKey;
                slot.innerHTML = Settings.sensorsRowHtml(data && data.phone_sensors, t);
            }
        }
        const agentKey = _agentKeyOf(data);
        if (agentKey !== _agentKey) {
            const slot = document.querySelector("[data-car-phone-agent-slot]");
            // Not while the driver types the pairing code (retried on the
            // next update: _agentKey stays old).
            if (slot && !Settings.carPhoneAgentTyping(slot)) {
                _agentKey = agentKey;
                slot.innerHTML = Settings.carPhoneAgentRowHtml(data && data.car_phone_agent, t);
            }
        }
        const crashKey = _crashKeyOf(data);
        if (crashKey !== _crashKey) {
            const slot = document.querySelector("[data-crash-sms-slot]");
            if (slot) {
                _crashKey = crashKey;
                slot.innerHTML = Settings.crashSmsRowHtml(data && data.crash_sms, t);
            }
        }
        const parkKey = _parkKeyOf(data);
        if (parkKey !== _parkKey) {
            const slot = document.querySelector("[data-parking-guard-slot]");
            // Not while the driver types the TOTP code (retried next update).
            if (slot && !Settings.parkingGuardTyping(slot)) {
                _parkKey = parkKey;
                // Digits typed into an unfocused field survive the redraw.
                const old = slot.querySelector ? slot.querySelector("[data-park-code]") : null;
                const typed = old && typeof old.value === "string" ? old.value : "";
                slot.innerHTML = Settings.parkingGuardRowHtml(data && data.parking_guard, t);
                const field = typed && slot.querySelector ? slot.querySelector("[data-park-code]") : null;
                if (field) field.value = typed;
            }
        }
        const cabinKey = _cabinKeyOf(data);
        if (cabinKey !== _cabinKey) {
            const slot = document.querySelector("[data-cabin-watch-slot]");
            if (slot) {
                _cabinKey = cabinKey;
                slot.innerHTML = Settings.cabinWatchRowHtml(data && data.cabin_watch, t);
            }
        }
        const traccarKey = Settings.traccarRowKey(data && data.traccar);
        if (traccarKey !== _traccarKey) {
            const slot = document.querySelector("[data-traccar-slot]");
            if (slot) {
                _traccarKey = traccarKey;
                if (data && data.traccar) Settings.traccarListen();
                slot.innerHTML = Settings.traccarRowHtml(data && data.traccar, t);
            }
        }
        const pilotKey = Settings.pilotRowKey(data && data.web_pilot);
        if (pilotKey !== _pilotKey) {
            const slot = document.querySelector("[data-pilot-slot]");
            if (slot) {
                _pilotKey = pilotKey;
                Settings._pilotLast = (data && data.web_pilot) || null;
                if (Settings._pilotLast) Settings.pilotListen();
                slot.innerHTML = Settings.pilotRowHtml(Settings._pilotLast, t);
            }
        }
        const lastParkKey = JSON.stringify((data && data.last_park) || null);
        if (lastParkKey !== _lastParkKey) {
            const slot = document.querySelector("[data-last-park-slot]");
            if (slot) {
                _lastParkKey = lastParkKey;
                slot.innerHTML = Settings.lastParkRowHtml(data && data.last_park, t);
            }
        }
        const remoteKey = _remoteKeyOf(data);
        if (remoteKey !== _remoteKey) {
            const slot = document.querySelector("[data-remote-session-slot]");
            if (slot) {
                _remoteKey = remoteKey;
                slot.innerHTML = Settings.remoteSessionRowHtml(data && data.remote_session, t);
            }
        }
        const brightKey = _brightKeyOf(data);
        const brightSlot = document.querySelector("[data-brightness-slot]");
        if (brightSlot) {
            if (brightKey !== _brightKey) {
                // Not under the finger (retried on the next update).
                if (!Settings.brightDragging()) {
                    _brightKey = brightKey;
                    // The row may first appear here (module published after
                    // render): its listener comes with it (installed once).
                    if (data && data.auto_brightness) Settings.brightListen();
                    brightSlot.innerHTML = Settings.brightnessRowHtml(data && data.auto_brightness, t);
                }
            } else if (data && data.auto_brightness) {
                Settings.brightnessLive(brightSlot, data.auto_brightness, t);
            }
        }
        const voiceKey = _voiceKeyOf(data);
        if (voiceKey !== _voiceKey && !Settings.voiceDragging()) {
            const slot = document.querySelector("[data-voice-slot]");
            if (slot) {
                _voiceKey = voiceKey;
                // The row may first appear here: its listener comes with it.
                if (data && data.voice_announce) Settings.voiceListen();
                slot.innerHTML = Settings.voiceRowHtml(data && data.voice_announce, t);
            }
        }
        const fuelKey = Settings.fuelRowKey(data && data.fuel_log);
        if (fuelKey !== _fuelKey && !Settings.fuelTyping()) {
            const slot = document.querySelector("[data-fuel-settings-slot]");
            if (slot) {
                _fuelKey = fuelKey;
                // The row may first appear here: its listener comes with it.
                if (data && data.fuel_log) Settings.fuelListen();
                slot.innerHTML = Settings.fuelRowHtml(data && data.fuel_log, t);
            }
        }
        const gaugesKey = Settings.gaugesRowKey(data && data.gauges);
        const gaugesSlot = document.querySelector("[data-gauges-slot]");
        if (gaugesSlot) {
            if (gaugesKey !== _gaugesKey) {
                _gaugesKey = gaugesKey;
                if (data && data.gauges) Settings.gaugesListen();
                gaugesSlot.innerHTML = Settings.gaugesRowHtml(data && data.gauges, t);
            } else if (data && data.gauges) {
                Settings.gaugesLive(gaugesSlot, data.gauges, t);
            }
        }
        const gpsKey = _gpsKeyOf(data);
        if (gpsKey !== _gpsKey) {
            const slot = document.querySelector("[data-gps-slot]");
            if (slot) {
                _gpsKey = gpsKey;
                slot.innerHTML = Settings.gpsRowHtml(data && data.gps_state,
                                                     data && data.phone_tether, t);
            }
        }
    }

    function render(container, theme, data) {
        const config = App.getConfig();
        // The theme really applied (see _themeBtn) — not config.theme.
        const activeTheme = typeof App.getTheme === "function" ? App.getTheme() : theme;
        const t = App.t.bind(App);
        _tetherKey = _tetherKeyOf(data);
        _gpsKey = _gpsKeyOf(data);
        _carPhoneKey = _carPhoneKeyOf(data);
        _agentKey = _agentKeyOf(data);
        _sensorsKey = _sensorsKeyOf(data);
        _netKey = _netKeyOf(data);
        _crashKey = _crashKeyOf(data);
        _parkKey = _parkKeyOf(data);
        _cabinKey = _cabinKeyOf(data);
        _remoteKey = _remoteKeyOf(data);
        _brightKey = _brightKeyOf(data);
        _voiceKey = _voiceKeyOf(data);
        _fuelKey = Settings.fuelRowKey(data && data.fuel_log);
        if (data && data.fuel_log) Settings.fuelListen();
        _gaugesKey = Settings.gaugesRowKey(data && data.gauges);
        if (data && data.gauges) Settings.gaugesListen();
        const paired = Settings._btPaired;
        const discovered = Settings._btDiscovered;
        const scanning = Settings._btScanning;

        // Refresh radio status (BT power + WiFi AP) at most once every
        // 3s while the user is poking at settings — guarantees the
        // toggles reflect reality after rfkill/systemctl side-effects
        // settle without spamming the API on every keystroke re-render.
        const now = Date.now();
        if (now - _radioFetchedAt > 3000) {
            _radioFetchedAt = now;
            Settings.radioRefresh().then(() => App.navigateTo("settings"));
        }
        Settings.wifiLoad();
        Settings.modulesLoad();
        Settings.aaLiveSync(data);
        Settings.aaLoad();
        if (data && data.crash_sms) {
            Settings.crashListen();
            Settings.crashLoad();
        }
        // Always (idempotent, one listener): the row may first appear through
        // update() when the module publishes after this render.
        Settings.parkListen();
        if (data && data.traccar) Settings.traccarListen();
        if (data && data.auto_brightness) Settings.brightListen();
        if (data && data.voice_announce) Settings.voiceListen();

        container.innerHTML = `<div class="screen-container" style="background:var(--color-surface);color:var(--color-on-surface)">
            ${AppBar.render(theme, data)}
            <main class="content-area p-4 overflow-y-auto">
                <!-- Back at the top too (the page is long: the bottom button
                     was the only way out). It returns to the last A-screen,
                     not always A1. Not sticky on purpose: with the on-screen
                     keyboard open only ~190 px of the 7" panel stay visible,
                     and a sticky bar would cover the field's neighbours (a tap
                     meant for them would hit "Powrót"). -->
                <div data-settings-top style="margin:-4px 0 12px;display:flex;align-items:center;gap:12px">
                    <button type="button" data-settings-back onclick="App.navCycleNext()"
                            style="display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 16px;border-radius:10px;border:none;font-size:14px;font-weight:700;background:var(--card-border);color:var(--color-on-surface)">
                        <span class="material-symbols-outlined" style="font-size:22px">arrow_back</span>${t("back", "Powrót")}
                    </button>
                    <span style="font-size:13px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--text-dim)">${t("screen.settings", "Ustawienia")}</span>
                </div>
                <div class="grid grid-cols-2 gap-3">
                    <!-- Left column -->
                    <div class="flex flex-col gap-3">
                        <!-- Theme -->
                        <div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("theme")}</p>
                            <!-- 3 base themes, then 3 skins (new layouts on the same palettes) -->
                            <div class="grid grid-cols-3 gap-2">
                                ${_themeBtn("heritage", "Heritage", activeTheme)}
                                ${_themeBtn("modern", "Modern", activeTheme)}
                                ${_themeBtn("autodelta", "Autodelta", activeTheme)}
                                ${_themeBtn("cannocchiale", "Cannocchiale", activeTheme)}
                                ${_themeBtn("studio", "Studio", activeTheme)}
                                ${_themeBtn("corsa", "Corsa", activeTheme)}
                            </div>
                            <!-- Skala interfejsu (display.dashboard.ui_scale):
                                 applied live by App.setUiScale, saved to
                                 config/local.yaml through POST /api/config. -->
                            <p class="text-[10px] font-bold uppercase tracking-wider mt-3 mb-2" style="color:var(--text-dim)">${t("ui_scale", "Skala interfejsu")}</p>
                            <div class="flex gap-2" data-ui-scale-row>
                                ${UI_SCALE_STEPS.map((v) => _uiScaleBtn(v, App.getUiScale ? App.getUiScale() : 1)).join("")}
                            </div>
                            <p class="text-xs mt-2" style="color:#f87171" data-ui-scale-note role="status"></p>
                            <!-- Układ A1 (display.dashboard.a1_layout): the
                                 main screen's layout, independent of the
                                 theme; Auto = the theme's own default. -->
                            <p class="text-[10px] font-bold uppercase tracking-wider mt-3 mb-2" style="color:var(--text-dim)">${t("a1_layout", "Układ A1")}</p>
                            <div class="flex flex-wrap gap-2" data-a1-layout-row>
                                ${A1_LAYOUTS.map(([v, k, d]) => _a1LayoutBtn(v, t(k, d), (config && config.a1_layout) || "auto")).join("")}
                            </div>
                        </div>
                        <!-- Ekran (display.profile): detected / forced main
                             screen, Auto / 7" / 10,1", restore the screen's
                             defaults (src/core/display_profile.py). -->
                        ${Settings.displayCardHtml(config && config.display, t)}
                        <!-- Language + Units -->
                        <div class="rounded-xl p-3 flex gap-6" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <div>
                                <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("language")}</p>
                                <div class="flex gap-2">
                                    ${_langBtn("pl", "PL", config.language)}
                                    ${_langBtn("en", "EN", config.language)}
                                </div>
                            </div>
                            <div>
                                <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("speed_units")}</p>
                                <div class="flex gap-2">
                                    ${_unitBtn("km/h", "km/h", config.speed_unit, "speed")}
                                    ${_unitBtn("mph", "mph", config.speed_unit, "speed")}
                                </div>
                            </div>
                            <div>
                                <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("temp_units")}</p>
                                <div class="flex gap-2">
                                    ${_unitBtn("C", "\u00b0C", config.temp_unit, "temp")}
                                    ${_unitBtn("F", "\u00b0F", config.temp_unit, "temp")}
                                </div>
                            </div>
                        </div>
                        <!-- Podpowiedzi (modules.driver_hints): the driver's own
                             speed threshold and the break reminder. -->
                        <div class="rounded-xl p-3 flex flex-col gap-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <div>
                                <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("hint_speed", "Ostrzegaj powyżej (km/h)")}</p>
                                <div class="flex flex-wrap gap-2">
                                    ${[0, 50, 90, 120, 130, 140, 150].map((v) => _hintBtn("speed_warn_kmh", v, v ? String(v) : t("hint_off", "Wył."), config.speed_warn_kmh)).join("")}
                                </div>
                            </div>
                            <div>
                                <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("hint_break", "Przypomnij o przerwie")}</p>
                                <div class="flex gap-2">
                                    ${_hintBtn("break_reminder", true, t("hint_on", "Wł."), config.break_reminder)}
                                    ${_hintBtn("break_reminder", false, t("hint_off", "Wył."), config.break_reminder)}
                                </div>
                            </div>
                            <div>
                                <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("tyre_set", "Opony na aucie")}</p>
                                <div class="flex gap-2">
                                    ${["winter", "summer"].map((v) => _hintBtn("tyre_set", v, _tyreLabel(v, config.tyre_sizes), config.tyre_set)).join("")}
                                </div>
                            </div>
                        </div>
                        <!-- Jasność ekranu (modules.auto_brightness): Auto / Ręczna,
                             slider, Programowe / Sprzętowe (DDC/CI). Empty
                             slot = module off; update() swaps it. -->
                        <div data-brightness-slot style="display:contents">${Settings.brightnessRowHtml(data && data.auto_brightness, t)}</div>
                        <!-- Komunikaty głosowe (modules.voice_announce): Wł./Wył.,
                             volume, categories, "Powiedz test". Empty slot =
                             module off; update() swaps it. -->
                        <div data-voice-slot style="display:contents">${Settings.voiceRowHtml(data && data.voice_announce, t)}</div>
                        <!-- Paliwo (modules.fuel_log): manual consumption, tank
                             and reserve (read-only). Empty slot = module off. -->
                        <div data-fuel-settings-slot style="display:contents">${Settings.fuelRowHtml(data && data.fuel_log, t)}</div>
                        <!-- Wskaźniki (Pro Micro gauge tap: modules.fuel_sender /
                             coolant_gauge): calibration points. Empty slot =
                             neither module publishes; update() swaps it. -->
                        <div data-gauges-slot style="display:contents">${Settings.gaugesRowHtml(data && data.gauges, t)}</div>
                        <!-- Wybudzanie (modules.remote_session, buffered build):
                             last wake, refusals, Nano link — read-only; the
                             buttons are in the global banner. -->
                        <div data-remote-session-slot style="display:contents">${Settings.remoteSessionRowHtml(data && data.remote_session, t)}</div>
                        <!-- SMS po stłuczce: status + testowy SMS (update() swaps it)
                             and the recipients editor (render() only). -->
                        <div data-crash-sms-slot style="display:contents">${Settings.crashSmsRowHtml(data && data.crash_sms, t)}</div>
                        <div data-crash-editor-slot style="display:contents">${Settings.crashEditorHtml(data && data.crash_sms, t)}</div>
                        <!-- Alarm na postoju (the phone runs it): state + Uzbrój / Rozbrój. -->
                        <div data-parking-guard-slot style="display:contents">${Settings.parkingGuardRowHtml(data && data.parking_guard, t)}</div>
                        <!-- Czuwanie kabiny (the phone runs it): state + last event, read-only. -->
                        <div data-cabin-watch-slot style="display:contents">${Settings.cabinWatchRowHtml(data && data.cabin_watch, t)}</div>
                        <!-- Traccar (the phone reports): state + "Wyślij pozycję teraz". -->
                        <div data-traccar-slot style="display:contents">${Settings.traccarRowHtml(data && data.traccar, t)}</div>
                        <!-- Ostatni postój (BCM's own GPS): time, coordinates, map URL as text. -->
                        <div data-last-park-slot style="display:contents">${Settings.lastParkRowHtml(data && data.last_park, t)}</div>
                    </div>
                    <!-- Right column: connectivity — Bluetooth first (natural
                         height, its device list scrolls), then the phone,
                         network and remote-access rows. They used to sit at
                         the bottom of the long left column while Bluetooth
                         stretched over an empty right half. -->
                    <div class="flex flex-col gap-3" data-settings-right>
                        <div class="rounded-xl p-3 flex flex-col" data-bt-card style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <div class="flex justify-between items-center mb-2">
                                <div class="flex items-center gap-2">
                                    <p class="text-[10px] font-bold uppercase tracking-wider" style="color:var(--text-dim)">Bluetooth</p>
                                    ${_toggle(Settings._radio.bt && Settings._radio.bt.powered, "Settings.toggleBT()")}
                                </div>
                                <div class="flex gap-1">
                                    <button class="text-xs font-bold px-3 py-2 rounded hover:opacity-80 ${(Settings._radio.bt && Settings._radio.bt.powered) ? '' : 'opacity-50 cursor-not-allowed'}"
                                            style="background:var(--card-border);color:var(--text-mid)"
                                            ${(Settings._radio.bt && Settings._radio.bt.powered) ? 'onclick="Settings.btMakeDiscoverable()"' : 'disabled'}>
                                        ${t("bt_discoverable","Discoverable")}
                                    </button>
                                    <button class="text-xs font-bold px-3 py-2 rounded hover:opacity-80 ${(Settings._radio.bt && Settings._radio.bt.powered) ? '' : 'opacity-50 cursor-not-allowed'}"
                                            style="background:var(--card-border);color:var(--text-mid)"
                                            ${(Settings._radio.bt && Settings._radio.bt.powered) ? 'onclick="Settings.btScan()"' : 'disabled'}>
                                        ${scanning ? `<span class="animate-pulse">${t("bt_scanning","Scanning...")}</span>` : t("bt_scan", "Scan")}
                                    </button>
                                </div>
                            </div>
                            <div class="flex-1 space-y-1 overflow-y-auto" style="max-height:340px">
                                ${paired.length > 0 ? `
                                    <p class="text-[8px] font-bold uppercase tracking-widest mt-1 mb-1" style="color:var(--text-dim)">${t("bt_paired","Paired")}</p>
                                    ${paired.map(d => _renderDevice(d, "paired", t)).join("")}
                                ` : ""}
                                ${discovered.length > 0 ? `
                                    <p class="text-[8px] font-bold uppercase tracking-widest mt-2 mb-1" style="color:var(--text-dim)">${t("bt_discovered","Discovered")}</p>
                                    ${discovered.map(d => _renderDevice(d, "discovered", t)).join("")}
                                ` : ""}
                                ${paired.length === 0 && discovered.length === 0
                                    ? `<p class="text-[10px] py-4 text-center" style="color:var(--text-dim)">${t("bt_no_devices", "No devices. Tap Scan.")}</p>`
                                    : ""}
                            </div>
                        </div>
                        <!-- Internet i usługi (modules.net_diag): uplink + internet
                             probe, key presence and last result per service,
                             "Test". Empty slot = module off. -->
                        <div data-net-diag-slot style="display:contents">${Settings.netDiagRowHtml(data && data.net_diag, t)}</div>
                        <!-- Internet from the phone (BT PAN). display:contents: an
                             empty slot (module off) adds no flex gap; update()
                             swaps its content. -->
                        <div data-tether-slot style="display:contents">${Settings.tetherRowHtml(data && data.phone_tether, t)}</div>
                        <!-- The phone mounted in the car (USB, adb) — same slot idea. -->
                        <div data-car-phone-slot style="display:contents">${Settings.carPhoneRowHtml(data && data.car_phone, t)}</div>
                        <!-- Czujniki telefonu (SensorServer): Hz per sensor, lux + age,
                             "Test" — same slot idea. -->
                        <div data-phone-sensors-slot style="display:contents">${Settings.sensorsRowHtml(data && data.phone_sensors, t)}</div>
                        <!-- The Termux agent on that phone (pairing, health) — same slot idea. -->
                        <div data-car-phone-agent-slot style="display:contents">${Settings.carPhoneAgentRowHtml(data && data.car_phone_agent, t)}</div>
                        <!-- Pilot WWW: paired phones, address, "Odłącz wszystkie" (kiosk only). -->
                        <div data-pilot-slot style="display:contents">${Settings.pilotRowHtml(data && data.web_pilot, t)}</div>
                        <!-- GPS source / fix + where to send NMEA (same slot idea). -->
                        <div data-gps-slot style="display:contents">${Settings.gpsRowHtml(data && data.gps_state, data && data.phone_tether, t)}</div>
                        <!-- Wi-Fi Hotspot / ALFA-NET network access. The live
                             Android Auto P2P-GO credentials used to show here,
                             but wpa_supplicant regenerates them every boot and
                             the phone receives them automatically over BT during
                             AA pairing — surfacing them here just confused, so
                             the read-only "Live AP" block was dropped. -->
                        <div class="rounded-xl p-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                            <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">${t("wifi_hotspot","Wi-Fi Hotspot")}</p>
                            <p class="text-[9px] font-bold uppercase tracking-wider mb-1" style="color:var(--text-dim)">${t("defaults","Defaults (used in hostapd mode)")}</p>
                            <div class="space-y-2">
                                <div class="flex items-center gap-2">
                                    <label class="text-[9px] uppercase w-16" style="color:var(--text-dim)">SSID</label>
                                    <input type="text" maxlength="32" value="${_attrEsc(Settings._wifi.ssid)}"
                                        onfocus="OnScreenKeyboard.attach(this)"
                                        oninput="Settings.wifiUpdate('ssid', this.value)"
                                        class="flex-1 px-2 py-1 rounded text-xs"
                                        style="background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
                                </div>
                                <div class="flex items-center gap-2">
                                    <label class="text-[9px] uppercase w-16" style="color:var(--text-dim)">${t("password","Password")}</label>
                                    <input type="${Settings._wifi.showPwd ? 'text' : 'password'}" maxlength="63" value="${_attrEsc(Settings._wifi.password)}"
                                        onfocus="OnScreenKeyboard.attach(this)"
                                        oninput="Settings.wifiUpdate('password', this.value)"
                                        class="flex-1 px-2 py-1 rounded text-xs"
                                        style="background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
                                    <button onclick="Settings.wifiTogglePwd()"
                                        class="px-3 py-2 text-xs font-bold rounded"
                                        style="background:var(--card-border);color:var(--text-mid)">${Settings._wifi.showPwd ? t("hide","Hide") : t("show","Show")}</button>
                                </div>
                                <div class="flex items-center gap-2">
                                    <label class="text-[9px] uppercase w-16" style="color:var(--text-dim)">${t("channel","Channel")}</label>
                                    <input type="number" min="1" max="165" value="${Settings._wifi.channel}"
                                        oninput="Settings.wifiUpdate('channel', this.value)"
                                        class="w-16 px-2 py-1 rounded text-xs"
                                        style="background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
                                    <span class="text-[9px]" style="color:var(--text-dim)">${Settings._wifi.channel >= 36 ? "5 GHz" : "2.4 GHz"}</span>
                                    <button onclick="Settings.wifiSave()"
                                        ${Settings._wifi.saving ? 'disabled' : ''}
                                        class="ml-auto px-4 py-2 bg-green-600 text-white text-xs font-bold rounded hover:bg-green-500 ${Settings._wifi.saving ? 'opacity-50 cursor-not-allowed' : ''}">${Settings._wifi.saving ? t("saving","Saving...") : t("save","Save")}</button>
                                </div>
                                ${Settings._wifi.status ? `<p class="text-[10px]" style="color:var(--text-mid)">${Settings._wifi.status}</p>` : ""}
                                <!-- Internet Share (ALFA-NET secondary AP). Only viable on a
                                     second radio (USB WiFi dongle) — a second AP VIF on the
                                     MT7921 collapses the AA P2P-GO group — so the whole row is
                                     greyed out + disabled until BCM detects a spare radio. -->
                                <div class="pt-2 space-y-2 ${Settings._wifi.internet_share_available ? '' : 'opacity-50 cursor-not-allowed'}" style="border-top:1px solid var(--card-border)">
                                    <div class="flex items-center justify-between">
                                        <p class="text-[10px] font-bold uppercase tracking-wider" style="color:var(--text-dim)">${t("internet_share","Internet Share")}</p>
                                        <label class="inline-flex items-center gap-1 text-[9px]" style="color:var(--text-dim)">
                                            <input type="checkbox" ${Settings._wifi.alfa_net_enabled ? 'checked' : ''}
                                                ${Settings._wifi.internet_share_available ? '' : 'disabled'}
                                                oninput="Settings.wifiUpdate('alfa_net_enabled', this.checked)">
                                            ${t("enabled","Enabled")}
                                        </label>
                                    </div>
                                    ${Settings._wifi.internet_share_available ? `
                                    <div class="flex items-center gap-2">
                                        <label class="text-[9px] uppercase w-16" style="color:var(--text-dim)">SSID</label>
                                        <input type="text" maxlength="32" value="${_attrEsc(Settings._wifi.alfa_net_ssid || "ALFA-NET")}"
                                            onfocus="OnScreenKeyboard.attach(this)"
                                            oninput="Settings.wifiUpdate('alfa_net_ssid', this.value)"
                                            class="flex-1 px-2 py-1 rounded text-xs"
                                            style="background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
                                    </div>
                                    <div class="flex items-center gap-2">
                                        <label class="text-[9px] uppercase w-16" style="color:var(--text-dim)">${t("password","Password")}</label>
                                        <input type="${Settings._wifi.showAlfaPwd ? 'text' : 'password'}" maxlength="63" value="${_attrEsc(Settings._wifi.alfa_net_password || "")}"
                                            onfocus="OnScreenKeyboard.attach(this)"
                                            oninput="Settings.wifiUpdate('alfa_net_password', this.value)"
                                            class="flex-1 px-2 py-1 rounded text-xs"
                                            style="background:var(--color-surface);color:var(--text-primary);border:1px solid var(--card-border)">
                                        <button onclick="Settings._wifi.showAlfaPwd = !Settings._wifi.showAlfaPwd; App.navigateTo('settings')"
                                            class="px-3 py-2 text-xs font-bold rounded"
                                            style="background:var(--card-border);color:var(--text-mid)">${Settings._wifi.showAlfaPwd ? t("hide","Hide") : t("show","Show")}</button>
                                    </div>` : `
                                    <p class="text-[9px]" style="color:var(--text-dim)">${t("internet_share_needs_dongle","Plug a USB Wi-Fi dongle to enable internet sharing without dropping Android Auto.")}</p>`}
                                </div>
                                <div class="flex items-center justify-between pt-2" style="border-top:1px solid var(--card-border)">
                                    <p class="text-[10px]" style="color:var(--text-dim)">${
                                        Settings._wifi.restartRequired
                                            ? t("wifi_restart_needed","Toggle Wi-Fi AP to apply new credentials")
                                            : (Settings._radio.wifi && Settings._radio.wifi.running
                                                ? t("wifi_ap_on","On — phones can connect")
                                                : t("wifi_ap_off","Off — phones can't connect"))
                                    }</p>
                                    ${_toggle(Settings._radio.wifi && Settings._radio.wifi.running, "Settings.toggleWiFi()")}
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
                <!-- Audio / EQ -->
                <div class="rounded-xl p-3 mt-3 cursor-pointer hover:opacity-80" style="background:var(--card-bg);border:1px solid var(--card-border)" onclick="App.navigateTo('audio')">
                    <div class="flex items-center gap-3">
                        <span class="material-symbols-outlined" style="color:var(--color-primary)">equalizer</span>
                        <div>
                            <p class="text-sm font-bold" style="color:var(--color-on-surface)">Audio / Equalizer</p>
                            <p class="text-[10px]" style="color:var(--text-dim)">EQ presets, bass, treble, fader</p>
                        </div>
                        <span class="material-symbols-outlined ml-auto" style="color:var(--text-dim)">chevron_right</span>
                    </div>
                </div>
                <!-- SWC Button Mapping -->
                <div class="rounded-xl p-3 mt-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                    <p class="text-[10px] font-bold uppercase tracking-wider mb-2" style="color:var(--text-dim)">SWC Button Mapping</p>
                    ${_renderSwcTable()}
                </div>
                <!-- Module toggles (modules.* in bcm_config.yaml) -->
                <div class="rounded-xl p-3 mt-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                    <div class="flex items-center justify-between mb-2">
                        <p class="text-[10px] font-bold uppercase tracking-wider" style="color:var(--text-dim)">${t("modules", "Moduły")}</p>
                        <p class="text-[9px]" style="color:var(--text-dim)">${t("modules_hint", "Zmiany działają po restarcie BCM")}</p>
                    </div>
                    <div data-modules-card>${Settings.modulesCardHtml(Settings._modules, t)}</div>
                </div>
                <!-- Android Auto picture (multimedia.aa_fit / aa_resolution /
                     aa_dpi) — POST /api/config, used from the next AA start. -->
                ${Settings.aaPictureCardHtml(Settings._aa, t)}
                <!-- System & Kiosk Control -->
                <div class="rounded-xl p-3 mt-3" style="background:var(--card-bg);border:1px solid var(--card-border)">
                    <div class="flex items-center justify-between mb-3 gap-2 flex-wrap">
                        <div>
                            <p class="text-[10px] font-bold uppercase tracking-wider" style="color:var(--text-dim)">${t("system_control", "SYSTEM I KIOSK")}</p>
                            <p class="text-[9px]" style="color:var(--text-dim)">${t("system_kiosk_desc", "Sterowanie procesami kiosku i Android Auto")}</p>
                        </div>
                        <div class="flex items-center gap-2">
                            <button class="px-3 py-1.5 rounded-lg text-xs font-bold hover:opacity-80 flex items-center gap-1.5 transition-opacity"
                                    style="background:var(--card-border);color:var(--text-mid)"
                                    onclick="App.restartKioskModal()">
                                <span class="material-symbols-outlined text-sm">restart_alt</span>
                                ${t("kiosk_restart", "Restart kiosku")}
                            </button>
                            <button class="px-3 py-1.5 bg-red-600 hover:bg-red-500 text-white rounded-lg text-xs font-bold flex items-center gap-1.5 shadow-md active:scale-95 transition-all"
                                    onclick="App.rebootSystemModal()"
                                    title="${t("system_reboot_desc", "Pełny reboot OS (np. przy braku karty dźwiękowej)")}">
                                <span class="material-symbols-outlined text-sm">power_settings_new</span>
                                ${t("system_reboot", "Restart komputera")}
                            </button>
                        </div>
                    </div>
                    <div class="grid grid-cols-2 gap-3 pt-2" style="border-top:1px solid var(--card-border)">
                        <!-- AA Auto-restart toggle -->
                        <div class="flex items-center justify-between p-2.5 rounded-lg" style="background:var(--color-surface)">
                            <div class="pr-2">
                                <p class="text-xs font-bold" style="color:var(--color-on-surface)">${t("aa_auto_restart", "Autorestart AA")}</p>
                                <p class="text-[9px]" style="color:var(--text-dim)">${t("aa_auto_restart_desc", "Automatycznie restartuj AA przy braku połączenia")}</p>
                            </div>
                            ${_toggle(Settings._aa.autoRestart, "Settings.toggleAAAutoRestart()")}
                        </div>

                        <!-- Manual AA restart button -->
                        <div class="flex items-center justify-between p-2.5 rounded-lg" style="background:var(--color-surface)">
                            <div>
                                <p class="text-xs font-bold" style="color:var(--color-on-surface)">${t("android_auto", "Android Auto")}</p>
                                <p class="text-[9px]" style="color:var(--text-dim)">Status: <span class="font-bold ${data.aa_status === 'connected' ? 'text-green-500' : data.aa_status === 'running' ? 'text-blue-400' : 'text-zinc-400'}">${data.aa_status || 'unavailable'}</span></p>
                            </div>
                            <button class="px-3 py-1.5 rounded-lg text-xs font-bold hover:opacity-80 flex items-center gap-1 transition-opacity"
                                    style="background:var(--card-border);color:var(--text-mid)"
                                    onclick="Settings.restartAA()"
                                    ${Settings._aa.restarting ? 'disabled' : ''}>
                                <span class="material-symbols-outlined text-sm ${Settings._aa.restarting ? 'animate-spin' : ''}">sync</span>
                                ${Settings._aa.restarting ? t("aa_restarting", "Restartowanie...") : t("aa_restart", "Restartuj AA")}
                            </button>
                        </div>
                    </div>
                </div>
                <button class="mt-3 px-4 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="background:var(--card-border);color:var(--text-mid)" onclick="App.navigateTo('a1')">
                    \u2190 ${t("back_to_dash")}
                </button>
            </main>
        </div>`;
    }

    // A Bluetooth address as bluetoothctl prints it. Only such a value is
    // put into the inline onclick handlers below (hex digits and colons
    // cannot break out of the JavaScript string); anything else gets no
    // action buttons at all.
    const BT_MAC_RE = /^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$/;

    function _renderDevice(d, type, t) {
        // Device names come over the air: during a scan ANY device in range
        // picks its own name (no pairing needed) — escaped like all phone data.
        const esc = Settings._esc;
        const mac = typeof d.address === "string" && BT_MAC_RE.test(d.address) ? d.address : "";
        // A paired device shows only the last two bytes of its address: the
        // owner's phone is what parking_guard.owner_macs names, and a thief
        // at this screen must not read it (the authenticated HFP link stays
        // the real proof). New devices from a scan keep the full address.
        const shown = type === "paired" && mac ? "XX:XX:XX:XX:" + mac.slice(-5) : d.address;
        const isConnected = d.connected === true;
        const isPaired = type === "paired";
        const statusBadge = isConnected
            ? `<span class="text-[7px] font-bold px-1.5 py-0.5 rounded bg-green-600/20 text-green-400">${t("bt_connected","Connected")}</span>`
            : isPaired
                ? `<span class="text-[7px] font-bold px-1.5 py-0.5 rounded" style="background:var(--card-border);color:var(--text-dim)">${t("bt_paired","Paired")}</span>`
                : `<span class="text-[7px] font-bold px-1.5 py-0.5 rounded bg-blue-600/20 text-blue-400">New</span>`;

        let actions = "";
        if (!mac) {
            actions = "";
        } else if (type === "discovered") {
            actions = `<button class="text-xs font-bold px-3 py-2 rounded bg-blue-600 text-white hover:bg-blue-500" onclick="Settings.btPair('${mac}')">${t("bt_pair","Pair")}</button>`;
        } else if (isConnected) {
            actions = `<button class="text-xs font-bold px-3 py-2 rounded bg-red-600/20 text-red-400 hover:bg-red-600/30" onclick="Settings.btDisconnect()">${t("bt_disconnect","Disconnect")}</button>`;
        } else {
            actions = `<div class="flex gap-1">
                <button class="text-xs font-bold px-3 py-2 rounded bg-green-700 text-white hover:bg-green-600" onclick="Settings.btConnect('${mac}')">${t("bt_connect","Connect")}</button>
                <button class="text-xs font-bold px-2 py-2 rounded hover:opacity-80" style="background:var(--card-border);color:var(--text-mid)" onclick="Settings.btRemove('${mac}')" title="${t("bt_remove","Remove")}">
                    <span class="material-symbols-outlined" style="font-size:18px;">delete</span>
                </button>
            </div>`;
        }

        return `<div class="flex justify-between items-center p-2 rounded-lg ${isConnected ? 'border border-green-600/30' : ''}" style="background:color-mix(in srgb, var(--card-bg) 80%, var(--card-border))">
            <div class="flex items-center gap-2">
                <span class="material-symbols-outlined ${isConnected ? 'text-green-500' : ''}" style="font-size:16px;${isConnected ? '' : 'color:var(--text-dim)'}">bluetooth</span>
                <div>
                    <div class="flex items-center gap-2">
                        <p class="text-xs font-bold">${esc(d.name || shown)}</p>
                        ${statusBadge}
                    </div>
                    <p class="text-[9px]" style="color:var(--text-dim)">${esc(shown)}</p>
                </div>
            </div>
            ${actions}
        </div>`;
    }

    function _actionLabel(action) {
        const labels = {
            volume_up: "Volume Up", volume_down: "Volume Down", mute: "Mute",
            menu_up: "Menu Up", menu_down: "Menu Down", next_track: "Next Track",
            prev_track: "Prev Track", play_pause: "Play/Pause",
            phone_pickup: "Phone Pickup", phone_hangup: "Phone Hangup",
            bcm_power_toggle: "Power Toggle", voice_aa_trigger: "AA Voice",
            navigate_aa: "Open AA", home: "Home", back: "Back",
            source_cycle: "Source Cycle", brightness_cycle: "Brightness",
            crash_cancel: App.t("swc_crash_cancel", "Anuluj SMS po stłuczce"),
        };
        return labels[action] || action;
    }

    function _renderSwcTable() {
        const m = Settings._swcMapping;
        if (!m) {
            Settings.swcLoad().then(() => App.navigateTo("settings"));
            return '<p class="text-[10px]" style="color:var(--text-dim)">Loading...</p>';
        }
        const actions = Object.keys(m);
        const learning = Settings._swcLearning;
        let html = '<table class="w-full text-[10px]">';
        html += '<thead><tr class="uppercase tracking-wider" style="color:var(--text-dim)">';
        html += '<th class="text-left py-1 font-bold">Action</th>';
        html += '<th class="text-left py-1 font-bold">Pod 1</th>';
        html += '<th class="text-left py-1 font-bold">Pod 2</th></tr></thead>';
        html += '<tbody>';
        for (const action of actions) {
            const btns = m[action] || ["", ""];
            html += `<tr style="border-top:1px solid var(--card-border)">`;
            html += `<td class="py-1.5 font-bold" style="color:var(--text-mid)">${_actionLabel(action)}</td>`;
            for (let pod = 0; pod < 2; pod++) {
                const cur = btns[pod] || "";
                const isLearning = learning && learning.action === action && learning.pod === pod;
                if (isLearning) {
                    html += `<td class="py-1.5">
                        <span class="inline-flex items-center gap-1">
                            <span class="animate-pulse font-bold" style="color:var(--color-primary)">Press button...</span>
                            <button class="text-xs px-3 py-1.5 rounded font-bold hover:opacity-80"
                                    style="background:var(--card-border);color:var(--text-dim)"
                                    onclick="Settings.swcLearnCancel()">Cancel</button>
                        </span>
                    </td>`;
                } else {
                    html += `<td class="py-1.5">
                        <span class="inline-flex items-center gap-1">
                            <span class="font-bold" style="color:var(--color-on-surface)">${cur || "---"}</span>
                            <button class="text-xs px-3 py-1.5 rounded font-bold hover:opacity-80"
                                    style="background:var(--color-primary);color:#fff"
                                    onclick="Settings.swcLearnStart('${action}',${pod})">
                                <span class="material-symbols-outlined" style="font-size:16px;vertical-align:-1px">tune</span>
                            </button>
                        </span>
                    </td>`;
                }
            }
            html += '</tr>';
        }
        html += '</tbody></table>';
        return html;
    }

    function _attrEsc(s) {
        // Minimal HTML attribute escape — SSID/password come from the
        // user but are re-emitted as `value="..."` attributes via a
        // template literal, so unescaped quotes/ampersands would break
        // out of the attribute.
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/"/g, "&quot;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");
    }

    function _toggle(on, onclick) {
        // Tailwind-styled iOS-like switch. The `data-on` attribute is
        // just a hook for tests / accessibility — the visual state is
        // driven by class swaps and the click handler is wired so the
        // toggle actually does something on baremetal.
        const wrap = on
            ? "background:#16a34a"   // green-600
            : "background:var(--card-border)";
        const knob = on ? "translate-x-4" : "translate-x-0";
        return `<button type="button" data-on="${on ? '1' : '0'}"
            class="relative inline-flex w-10 h-6 rounded-full p-0.5 transition-colors"
            style="${wrap}"
            onclick="${onclick}">
            <span class="block w-5 h-5 bg-white rounded-full transform transition-transform ${knob}"></span>
        </button>`;
    }

    // The active tile follows App.getTheme() — the theme really applied to
    // <body> — not App.getConfig().theme: that one was read once from
    // /api/config at page load and App.setTheme() never touched it, so the
    // tile of the boot theme ("heritage" in the car) stayed highlighted
    // after every tap. v is one of the three constants above.
    function _themeBtnStyle(isActive) {
        return isActive
            ? `background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)`
            : `background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)`;
    }
    function _themeBtn(v, label, current) {
        const isActive = v === current;
        return `<button type="button" class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="${_themeBtnStyle(isActive)}" data-theme-btn="${v}" aria-pressed="${isActive}" onclick="App.setTheme('${v}')">${label}</button>`;
    }
    /** Re-highlight the theme tiles in place (no re-render) — used by App
     *  when the theme changes from elsewhere while a text field here has
     *  focus (a re-render would wipe e.g. a half-typed Wi-Fi password). */
    Settings.syncThemeTiles = function (current) {
        if (typeof document === "undefined" || !document.querySelectorAll) return;
        document.querySelectorAll("[data-theme-btn]").forEach((b) => {
            const isActive = b.getAttribute("data-theme-btn") === current;
            b.setAttribute("style", _themeBtnStyle(isActive));
            b.setAttribute("aria-pressed", String(isActive));
        });
    };
    // Settings → Motyw → "Skala interfejsu" steps (src/dashboard/ui_scale.py
    // UI_SCALE_PRESETS); the server accepts any value 0.8..1.5.
    const UI_SCALE_STEPS = [0.9, 1.0, 1.1, 1.25, 1.4];
    function _uiScaleBtn(v, current) {
        const isActive = Math.abs(v - Number(current)) < 0.005;
        const style = isActive
            ? `background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)`
            : `background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)`;
        // v is one of the constants above — a plain number in the markup.
        return `<button class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="${style}" data-ui-scale="${v}" onclick="App.setUiScale(${v})">${Math.round(v * 100)}%</button>`;
    }
    // Settings → Motyw → "Układ A1" choices: [value, i18n key, fallback].
    // Same list as web_viewer._CONFIG_A1_LAYOUTS.
    const A1_LAYOUTS = [
        ["auto", "a1_layout_auto", "Auto"],
        ["classic", "a1_layout_classic", "Klasyczny"],
        ["dials", "a1_layout_dials", "Tarcze"],
        ["tiles", "a1_layout_tiles", "Kafelki"],
        ["music", "a1_layout_music", "Muzyka"],
        ["nav", "a1_layout_nav", "Nawigacja"],
    ];
    function _a1LayoutBtn(v, label, current) {
        const isActive = v === current;
        const style = isActive
            ? `background:var(--color-primary);color:#fff;border:1px solid var(--color-primary)`
            : `background:var(--card-bg);color:var(--text-mid);border:1px solid var(--card-border)`;
        // v is one of the constants above; the label is an i18n string.
        const safe = String(label).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
        return `<button type="button" class="px-3 py-2 rounded-lg text-xs font-bold hover:opacity-80" style="${style}" data-a1-layout-btn="${v}" aria-pressed="${isActive}" onclick="Settings.setA1Layout('${v}')">${safe}</button>`;
    }
    function _langBtn(v, label, current) {
        const isActive = v === current;
        const style = isActive
            ? `background:var(--color-primary);color:#fff`
            : `background:var(--card-border);color:var(--text-dim)`;
        return `<button class="px-3 py-2 rounded text-xs font-bold hover:opacity-80" style="${style}" onclick="App.setLang('${v}')">${label}</button>`;
    }
    /** "Zimowe 195/65 R15"; anything but a plain size is left out. */
    function _tyreLabel(set, sizes) {
        const name = set === "winter" ? App.t("tyre_winter", "Zimowe") : App.t("tyre_summer", "Letnie");
        const size = sizes && sizes[set];
        return /^\d{3}\/\d{2} R\d{2}$/.test(size) ? `${name} ${size}` : name;
    }

    /** One choice of the "Podpowiedzi" card (key / v are our own constants). */
    function _hintBtn(key, v, label, current) {
        const style = v === current ? "background:var(--color-primary);color:#fff"
            : "background:var(--card-border);color:var(--text-dim)";
        return `<button class="px-3 py-2 rounded text-xs font-bold hover:opacity-80" style="${style}" onclick="Settings.setHint('${key}',${typeof v === "string" ? `'${v}'` : v})">${label}</button>`;
    }

    function _unitBtn(v, label, current, type) {
        const isActive = v === current;
        const style = isActive
            ? `background:var(--color-primary);color:#fff`
            : `background:var(--card-border);color:var(--text-dim)`;
        return `<button class="px-3 py-2 rounded text-xs font-bold hover:opacity-80" style="${style}" onclick="Settings.setUnit('${type}','${v}')">${label}</button>`;
    }

    return { render, update };
})());
