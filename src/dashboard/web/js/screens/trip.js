/**
 * A3 Trip Screen — current trip (trip.* from src/trip/gps_trip_feed.py)
 * and the refuel log (data.fuel_log, src/trip/fuel_log.py): consumption from
 * full to full, cost, range, the last refuels and the big "Zatankowano"
 * button with its entry form. With the engine ECU connected (K-Line) the
 * distance and the consumption come from it, also the instant one ("—"
 * without it; l/h while the car stands). The refuel tab opens with four
 * large tiles from the ECU: right now, the last 100 km, since the last refuel,
 * and what the air conditioning costs at the same speeds.
 */

App.registerScreen("a3", (() => {
    // --- Travel Plan mode state -------------------------------------------
    // Toggled by the [Travel Plan] button in the trip header. When active
    // we overlay a destination search + route summary panel on top of the
    // normal trip stats. Persisted to localStorage so the toggle state
    // survives page reloads (the saved destination lives server-side in
    // TripComputer).
    let travelPlanActive = false;
    let _searchResults = [];
    // Why the last destination search found nothing (code from
    // /api/trip/search: no_key | http | network | bad_response).
    let _searchError = null;
    let _searchDebounce = null;
    try {
        travelPlanActive = localStorage.getItem("bcm.travelPlan") === "1";
    } catch (e) {}

    function render(container, theme, data) {
        if (theme === "heritage") container.innerHTML = _renderHeritage(data);
        else if (theme === "modern") container.innerHTML = _renderModern(data);
        else if (theme === "autodelta") container.innerHTML = _renderAutodelta(data);
        else container.innerHTML = _renderHeritage(data);
        _fuelKey = null;
        _refreshFuelPanel(data);
        _bindHistory();
        if (_tab !== "fuel") _loadHistory();
        _renderTravelPlanOverlay(data);
    }

    function update(data) {
        _updateEl("trip-dist", _fmt(data.trip_distance || 0, 1));
        _updateEl("trip-avg-speed", _fmt(data.avg_speed || 0, 0));
        _updateEl("trip-time", data.trip_time || "00:00");
        _updateEl("trip-avg-cons", _fmt(data.avg_consumption, 1));
        _updateEl("trip-range", _fmt(data.estimated_range, 0));
        _updateEl("trip-instant", _instant(data));
        _updateInstantTile(data);
        _updateStyle(data);
        _refreshFuelPanel(data);
        _refreshHistory();
        _refreshTravelPlan(data);
        _refreshTraffic(data);
    }

    /** Number → fixed text, "—" when there is no value (null = no source:
     *  no refuel log yet, no OBD). Never a made-up 0. */
    function _fmt(v, digits) {
        return (typeof v === "number" && isFinite(v)) ? v.toFixed(digits) : "—";
    }

    /** Consumption right now, unit included: "5.4 l/100 km" on the move,
     *  "0.7 l/h" while the engine idles, "—" without the engine ECU. */
    function _instant(data) {
        const now = _instantParts(data);
        return now.unit ? now.value + " " + now.unit : now.value;
    }

    function _instantParts(data) {
        const moving = _fmt(data.instant_consumption, 1);
        if (moving !== "—") return { value: moving, unit: "l/100 km" };
        const idle = _fmt(data.trip_fuel_rate, 1);
        return { value: idle, unit: idle === "—" ? "" : "l/h" };
    }

    /** The "right now" tile changes every second: only its texts are touched,
     *  a redraw of the whole panel would swallow taps on its buttons. */
    function _updateInstantTile(data) {
        const now = _instantParts(data);
        _updateEl("fuel-now", now.value);
        _updateEl("fuel-now-unit", now.unit);
        _updateEl("fuel-now-note", _instantNote(now));
    }

    function _instantNote(now) {
        return now.unit ? _tr("fuel_src_ecu", "sterownik")
            : _tr("fuel_ecu_none", "brak danych ze sterownika");
    }

    function _tr(k, d) {
        return (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
    }

    // --- Refuel log panel + "Zatankowano" form ---------------------------

    let _fuelKey = null;
    let _fuelMsg = "";
    let _fuelMsgTimer = null;
    // Set after a 400 odometer_backwards: the next "Zapisz" confirms it.
    let _confirmOdometer = false;
    let _fuelBusy = false;

    function _pal(theme) {
        if (theme === "modern") {
            return { card: "#ffffff", tile: "#f1f5f9", border: "#cbd5e1", text: "#0f172a",
                     dim: "#64748b", accent: "#005596", onAccent: "#ffffff", warn: "#b45309" };
        }
        if (theme === "autodelta") {
            return { card: "rgba(24,24,27,0.5)", tile: "#09090b", border: "#3f3f46", text: "#ffffff",
                     dim: "#a1a1aa", accent: "#FF5F00", onAccent: "#ffffff", warn: "#fcd34d" };
        }
        return { card: "rgba(24,24,27,0.5)", tile: "rgba(9,9,11,0.6)", border: "#3f3f46",
                 text: "#f4f4f5", dim: "#a1a1aa", accent: "#f59e0b", onAccent: "#1a0f0a",
                 warn: "#fcd34d" };
    }

    function _theme() {
        if (typeof App === "undefined") return "heritage";
        if (App.getBaseTheme) return App.getBaseTheme();
        return App.getTheme ? App.getTheme() : "heritage";
    }

    function _shortDate(ts) {
        if (typeof ts !== "number" || !isFinite(ts)) return "—";
        const d = new Date(ts * 1000);
        const p = (n) => String(n).padStart(2, "0");
        return `${p(d.getDate())}.${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
    }

    /** Where the panel's numbers come from, as short fixed labels:
     *  `cons` for the consumption (mierzone / ręczne / mierzone + ręczne),
     *  `km` for "od pełna" (licznik / licznik+GPS / GPS / ?, plus the date of
     *  the reading), `range` = both. Only whitelisted codes are mapped. */
    function _fuelSources(fl) {
        fl = (fl && typeof fl === "object") ? fl : {};
        let cons = "";
        if (fl.consumption_source === "manual") cons = _tr("fuel_src_manual", "ręczne");
        else if (fl.consumption_source === "ecu") cons = _tr("fuel_src_ecu", "sterownik");
        else if (fl.consumption_source === "measured") {
            cons = fl.consumption_blend === true ? _tr("fuel_src_blend", "mierzone + ręczne")
                : _tr("fuel_src_measured", "mierzone");
        }
        let km = "";
        if (fl.km_since_stale === true) km = _tr("fuel_src_unknown", "?");
        else if (fl.km_since_source === "odometer") km = _tr("fuel_src_odometer", "licznik");
        else if (fl.km_since_source === "odometer+gps") km = _tr("fuel_src_odo_gps", "licznik+GPS");
        else if (fl.km_since_source === "odometer+ecu") km = _tr("fuel_src_odo_ecu", "licznik+sterownik");
        else if (fl.km_since_source === "ecu") km = _tr("fuel_src_ecu", "sterownik");
        else if (fl.km_since_source === "gps") km = _tr("fuel_src_gps", "GPS");
        // "licznik z 08.12 14:02" (i18n fuel_as_of) for odometer sources;
        // the range tile shows the bare source label.
        const kmBase = km;
        if ((fl.km_since_source === "odometer" || fl.km_since_source === "odometer+gps"
                || fl.km_since_source === "odometer+ecu")
                && fl.km_since_stale !== true && typeof fl.km_since_as_of === "number") {
            km = _tr("fuel_as_of", "{src} z {date}").replace("{src}", kmBase)
                .replace("{date}", _shortDate(fl.km_since_as_of));
        }
        const range = [...new Set([kmBase, cons])].filter(Boolean).join(" · ");
        return { cons, km, range };
    }

    /** With and without the A/C: the difference, or how much road of each
     *  kind there is so far. */
    function _climate(cl, none) {
        if (!cl || !(cl.km_on + cl.km_off > 0)) return { ready: false, note: none };
        const ready = ["with", "without", "diff"].every((k) => typeof cl[k] === "number");
        const text = ready ? _tr("fuel_ac_result", "z klimą {on} · bez {off}")
            : _tr("fuel_ac_progress", "z klimą {on} km · bez {off} km");
        return { ready, diff: cl.diff,
                 note: text.replace("{on}", ready ? _fmt(cl.with, 1) : _fmt(cl.km_on, 0))
                     .replace("{off}", ready ? _fmt(cl.without, 1) : _fmt(cl.km_off, 0)) };
    }

    /** Consumption measured by the engine ECU: right now, over the last
     *  100 km (only once that much is recorded; until then how far it is),
     *  since the last refuel, and the cost of the A/C. */
    function _ecuTilesHtml(fl, c, now) {
        const tile = (name, label, value, unit, note, id) => `
            <div data-fuel-ecu="${name}" style="flex:1;min-width:0;background:${c.tile};border:1px solid ${c.accent};border-radius:8px;padding:5px 8px;">
                <div style="font-size:10px;color:${c.dim};text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(label)}</div>
                <div style="font-size:24px;line-height:1.15;font-weight:800;color:${c.text};white-space:nowrap;"><span${id ? ` id="${id}"` : ""}>${_esc(value)}</span> <span${id ? ` id="${id}-unit"` : ""} style="font-size:10px;color:${c.dim};">${_esc(unit)}</span></div>
                <div${id ? ` id="${id}-note"` : ""} style="font-size:10px;color:${c.dim};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(note)}</div>
            </div>`;
        const none = _tr("fuel_ecu_none", "brak danych ze sterownika");
        const measured = (s) => `${_fmt(s.km, 0)} km · ${_fmt(s.litres, 1)} l`;
        const known = (s) => !!s && typeof s.l100 === "number";
        const recent = fl.ecu_recent;
        const recentNote = !recent || !(recent.km > 0) ? none
            : (known(recent) || recent.km >= 100 ? measured(recent)
                : _tr("fuel_ecu_progress", "zebrano {km} ze 100 km")
                    .replace("{km}", String(Math.floor(recent.km))));
        const refuel = fl.ecu_since_refuel;
        const refuelNote = !refuel ? _tr("fuel_ecu_no_refuel", "wpisz „Zatankowano”")
            : (known(refuel) || refuel.km >= 5 ? measured(refuel)
                : _tr("fuel_ecu_wait", "po 5 km jazdy"));
        const ac = _climate(fl.climate, none);
        return `<div data-fuel-ecu-row style="display:flex;gap:6px;">${[
            tile("now", _tr("fuel_ecu_now", "chwilowe"), now.value, now.unit, _instantNote(now), "fuel-now"),
            tile("recent", _tr("fuel_ecu_recent", "ostatnie 100 km"),
                 _fmt(recent && recent.l100, 1), "l/100 km", recentNote),
            tile("refuel", _tr("fuel_ecu_refuel", "od tankowania"),
                 _fmt(refuel && refuel.l100, 1), "l/100 km", refuelNote),
            tile("ac", _tr("fuel_ecu_ac", "klimatyzacja"),
                 ac.ready ? (ac.diff >= 0 ? "+" : "−") + _fmt(Math.abs(ac.diff), 1) : "—", "l/100 km", ac.note),
        ].join("")}</div>`;
    }

    /** Inner HTML of the panel. Every value is a number from
     *  _fuel_log_summary formatted here, or a fixed string; still escaped. */
    function _fuelPanelHtml(fl, theme, data) {
        const c = _pal(theme);
        fl = (fl && typeof fl === "object") ? fl : {};
        if (!fl.enabled) {
            return `<div data-fuel-state="off" style="font-size:12px;color:${c.dim};padding:6px 2px;">
                        ${_esc(_tr("fuel_off", "dziennik tankowań wyłączony (Ustawienia → Moduły → fuel_log)"))}</div>`;
        }
        if (!fl.running) {
            // Toggle is on but the module did not start (tracking off, start
            // failed): pointing at the fuel_log toggle would send the driver in circles.
            return `<div data-fuel-state="blocked" style="font-size:12px;color:${c.dim};padding:6px 2px;">
                        ${_esc(_tr("fuel_not_running", "dziennik tankowań nie działa — wymaga modułu tracking (Ustawienia → Moduły)"))}</div>`;
        }
        // `note`: where the number comes from (licznik / GPS / ręczne) — a
        // fixed label from _fuelSources, escaped like everything else.
        const tile = (label, value, unit, attr, note) => `
            <div ${attr || ""} style="flex:1;min-width:0;background:${c.tile};border:1px solid ${c.border};border-radius:8px;padding:4px 6px;">
                <div style="font-size:9px;color:${c.dim};text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(label)}</div>
                <div style="font-size:16px;font-weight:800;color:${c.text};white-space:nowrap;">${_esc(value)} <span style="font-size:9px;color:${c.dim};">${_esc(unit)}</span></div>
                ${note ? `<div data-fuel-src style="font-size:9px;color:${c.dim};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(note)}</div>` : ""}
            </div>`;
        const src = _fuelSources(fl);
        const stale = fl.km_since_stale === true;
        // "średnio" shows what the estimates use (measured, else manual).
        const avg = (typeof fl.avg_l100_effective === "number") ? fl.avg_l100_effective : fl.avg_l100_overall;
        const approx = fl.consumption_source === "manual" ? "≈" : "";
        const rangeVal = stale ? "?" : (typeof fl.est_range_km === "number" ? approx + _fmt(fl.est_range_km, 0) : "—");
        const tiles = [
            tile(_tr("fuel_avg_overall", "średnio"), _fmt(avg, 1), "l/100", 'data-fuel-avg', src.cons),
            tile(_tr("fuel_avg_last", "ostatnio"), _fmt(fl.avg_l100_last, 1), "l/100"),
            tile(_tr("fuel_cost100", "koszt / 100 km"), _fmt(fl.cost_per_100km, 2), "zł"),
            tile(_tr("fuel_since_full", "od pełna"), stale ? "?" : _fmt(fl.km_since_full, 0), "km",
                 `data-fuel-since="${_esc(stale ? "stale" : (fl.km_since_source || "none"))}"`, src.km),
            tile(_tr("fuel_range_est", "zasięg (szac.)"), rangeVal, "km", 'data-fuel-range', src.range),
        ].join("");
        let status = "";
        const noDistance = _tr("fuel_no_distance", "brak dystansu — wpisz stan licznika przy tankowaniu albo przyciskiem „Licznik”");
        const skipped = _tr("fuel_intervals_skipped", "odcinki pominięte (za krótkie lub nierealne spalanie) — zatankuj do pełna po dłuższej jeździe");
        if (fl.status === "empty") status = _tr("fuel_empty", "brak tankowań — po tankowaniu naciśnij „Zatankowano”");
        else if (fl.status === "ecu") {
            status = _tr("fuel_status_ecu", "spalanie {l} l/100 z dawki wtrysku — tankowania do pełna je sprawdzą i poprawią")
                .replace("{l}", _fmt(fl.ecu_l100, 1));
            if (fl.status_hint === "no_distance") status += " — " + noDistance;
            else if (fl.status_hint === "intervals_skipped") status += " — " + skipped;
        }
        else if (fl.status === "manual" && (fl.status_hint === "no_distance" || fl.status_hint === "intervals_skipped")) {
            // 2+ full fills, none measurable: the estimate is manual, and
            // the reason nothing is measured replaces "after 2 fills".
            status = _tr("fuel_status_manual_short", "spalanie ręczne {l} l/100").replace("{l}", _fmt(fl.manual_l100, 1))
                + " — " + (fl.status_hint === "no_distance" ? noDistance : skipped);
        }
        else if (fl.status === "manual") {
            status = _tr("fuel_status_manual", "spalanie ręczne {l} l/100 — po 2 tankowaniach do pełna będzie mierzone")
                .replace("{l}", _fmt(fl.manual_l100, 1));
        }
        else if (fl.status === "need_second_full") status = _tr("fuel_need_full", "brak danych do spalania — zatankuj do pełna jeszcze raz");
        else if (fl.status === "need_first_full") status = _tr("fuel_need_first_full", "brak tankowania do pełna — spalanie liczy się od pełnego baku");
        else if (fl.status === "no_distance") status = noDistance;
        else if (fl.status === "intervals_skipped") status = skipped;
        // Reserve (fuel_sender.reserve_litres, Alfa 156: 8 l): once in it, a
        // warning; before it, how far until the light comes on. Numbers only.
        let reserve = "";
        if (stale) {
            reserve = "";
        } else if (fl.in_reserve === true) {
            reserve = _tr("fuel_in_reserve", "REZERWA — zatankuj");
        } else if (typeof fl.range_to_reserve_km === "number" && typeof fl.reserve_l === "number") {
            reserve = _tr("fuel_to_reserve", "do rezerwy ({l} l): ~{km} km")
                .replace("{l}", _fmt(fl.reserve_l, 0)).replace("{km}", _fmt(fl.range_to_reserve_km, 0));
        }
        const recent = Array.isArray(fl.recent) ? fl.recent.slice(0, 5) : [];
        const rows = recent.map((r) => {
            const iv = r.interval || null;
            let ivText = "";
            if (iv && typeof iv.l100 === "number") {
                const src = iv.source === "odometer" ? _tr("fuel_src_odometer", "licznik")
                    : (iv.source === "ecu" ? _tr("fuel_src_ecu", "sterownik")
                        : (iv.source === "gps" ? _tr("fuel_src_gps", "GPS") : ""));
                ivText = `${_fmt(iv.l100, 1)} l/100 · ${_fmt(iv.km, 0)} km${src ? " (" + src + ")" : ""}`
                    + (typeof iv.cost === "number" ? ` · ${_fmt(iv.cost, 2)} zł` : "")
                    + (iv.usable ? "" : ` · ${_tr("fuel_skipped", "pominięte")}`);
            } else if (!r.full) {
                ivText = _tr("fuel_partial", "częściowe");
            }
            return `<div data-fuel-row="${_esc(r.id)}" style="display:flex;gap:8px;align-items:baseline;font-size:11px;color:${c.text};padding:2px 0;border-top:1px solid ${c.border};">
                        <span style="color:${c.dim};min-width:72px;">${_esc(_shortDate(r.ts))}</span>
                        <span style="font-weight:700;min-width:54px;">${_esc(_fmt(r.litres, 2))} l</span>
                        <span style="color:${c.dim};min-width:56px;">${typeof r.price_per_l === "number" ? _esc(_fmt(r.price_per_l, 2)) + " zł/l" : ""}</span>
                        <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(ivText)}</span>
                    </div>`;
        }).join("");
        // No odometer at the last full fill: more "Licznik" readings cannot
        // fix the start point, so do not send the driver there.
        const staleText = fl.km_since_stale_reason === "no_fill_odometer"
            ? _tr("fuel_stale_no_fill_odo", "brak licznika przy ostatnim tankowaniu do pełna — wpisz licznik przy następnym tankowaniu")
            : _tr("fuel_stale", "nie wiadomo, ile km od tankowania (GPS bez fixa?) — wpisz stan licznika („Licznik”)");
        const last = recent.length ? recent[0] : null;
        const delBtn = (last && !fl.read_only)
            ? `<button type="button" data-fuel-action="delete" data-fuel-id="${_esc(last.id)}" data-fuel-litres="${_esc(_fmt(last.litres, 2))}"
                       style="min-height:44px;padding:0 12px;border-radius:10px;border:1px solid ${c.border};background:transparent;color:${c.dim};font-size:12px;font-weight:700;cursor:pointer;">
                   ${_esc(_tr("fuel_delete_last", "Usuń ostatnie"))}</button>`
            : "";
        return `
            ${_ecuTilesHtml(fl, c, _instantParts(data || {}))}
            <div style="display:flex;gap:6px;">${tiles}</div>
            ${status ? `<div data-fuel-status="${_esc(fl.status)}" style="font-size:11px;color:${c.warn};">${_esc(status)}</div>` : ""}
            ${stale ? `<div data-fuel-stale="${fl.km_since_stale_reason === "no_fill_odometer" ? "no_fill_odometer" : "no_gps"}" style="font-size:11px;font-weight:700;color:${c.warn};">${_esc(staleText)}</div>` : ""}
            ${reserve ? `<div data-fuel-reserve="${fl.in_reserve === true ? "in" : "ahead"}" style="font-size:11px;font-weight:${fl.in_reserve === true ? 800 : 400};color:${fl.in_reserve === true ? c.warn : c.dim};">${_esc(reserve)}</div>` : ""}
            <div data-fuel-list style="display:flex;flex-direction:column;">${rows}</div>
            ${_fuelMsg ? `<div data-fuel-msg style="font-size:11px;color:${c.warn};">${_esc(_fuelMsg)}</div>` : ""}
            <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:auto;">
                <button type="button" data-fuel-action="refuel" ${fl.read_only ? "disabled" : ""}
                        style="flex:1 1 180px;min-height:52px;border-radius:12px;border:none;background:${c.accent};color:${c.onAccent};font-size:18px;font-weight:800;display:flex;align-items:center;justify-content:center;gap:8px;cursor:pointer;">
                    <span class="material-symbols-outlined" style="font-size:24px;">local_gas_station</span>${_esc(_tr("fuel_refuel_btn", "Zatankowano"))}
                </button>
                <button type="button" data-fuel-action="odometer" ${fl.read_only ? "disabled" : ""}
                        style="min-height:52px;padding:0 14px;border-radius:12px;border:2px solid ${c.accent};background:transparent;color:${c.text};font-size:16px;font-weight:800;display:flex;align-items:center;gap:6px;cursor:pointer;">
                    <span class="material-symbols-outlined" style="font-size:22px;">speed</span>${_esc(_tr("fuel_odo_btn", "Licznik"))}
                </button>
                <button type="button" data-fuel-action="manual"
                        style="min-height:52px;padding:0 14px;border-radius:12px;border:1px solid ${c.border};background:transparent;color:${c.text};font-size:16px;font-weight:700;display:flex;align-items:center;gap:6px;cursor:pointer;">
                    <span class="material-symbols-outlined" style="font-size:22px;">tune</span>${_esc(_tr("fuel_manual_btn", "Spalanie"))}
                </button>
                ${delBtn}
            </div>`;
    }

    /** The right panel's body: the refuel panel (tab "fuel") and the trip
     *  history panel (tabs "day" / "frequent") — both always in the DOM,
     *  only one shown, so the refuel panel keeps its own refresh logic.
     *  The history panel has contain:inline-size: a long street address
     *  (trip_history.addresses) must be cut with "…", not widen the page. */
    function _fuelPanelSlot(data, theme) {
        const hist = _tab !== "fuel";
        return `<div data-fuel-panel style="flex:1;min-height:0;overflow-y:auto;display:${hist ? "none" : "flex"};flex-direction:column;gap:6px;">
                    ${_fuelPanelHtml(data.fuel_log, theme, data)}</div>
                <div data-trips-panel data-trips-view="${_esc(_tab)}" style="flex:1;min-height:0;min-width:0;contain:inline-size;overflow-y:auto;display:${hist ? "flex" : "none"};flex-direction:column;gap:6px;">
                    ${hist ? _historyHtml(theme) : ""}</div>`;
    }

    function _refreshFuelPanel(data) {
        const panel = document.querySelector("[data-fuel-panel]");
        if (!panel) return;
        _bindFuelPanel(panel);
        const key = JSON.stringify([data.fuel_log || null, _fuelMsg, _theme()]);
        if (key === _fuelKey) return;
        _fuelKey = key;
        panel.innerHTML = _fuelPanelHtml(data.fuel_log, _theme(), data);
    }

    function _bindFuelPanel(panel) {
        if (!panel || panel.dataset.fuelBound === "1") return;
        panel.dataset.fuelBound = "1";
        panel.addEventListener("click", (e) => {
            const btn = e.target && e.target.closest ? e.target.closest("[data-fuel-action]") : null;
            if (!btn || btn.disabled) return;
            if (btn.dataset.fuelAction === "refuel") _openRefuelForm();
            else if (btn.dataset.fuelAction === "odometer") _openOdometerForm();
            else if (btn.dataset.fuelAction === "manual") _openManualForm();
            else if (btn.dataset.fuelAction === "delete") {
                _confirmDelete(Number(btn.dataset.fuelId), btn.dataset.fuelLitres || "");
            }
        });
    }

    // --- Trip history: the "Dzień" / "Najczęstsze" tabs -------------------
    // GET /api/trips/day?date=YYYY-MM-DD and /api/trips/frequent
    // (src/trip/trip_history.py): the route logger's trips merged into
    // journeys, place letters instead of coordinates, fuel ESTIMATED from the
    // refuel log (no OBD) — so every fuel number carries "≈". The chosen tab
    // is a per-viewer convenience in localStorage; the data is always the
    // server's.

    const TABS = ["fuel", "day", "frequent"];
    const DATE_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/;
    // A day can gain a trip at any moment (the car is driving); the
    // frequent routes change at most once a trip.
    const DAY_REFRESH_MS = 60000;
    const FREQ_REFRESH_MS = 300000;
    let _tab = "fuel";
    try {
        const saved = localStorage.getItem("bcm.tripTab");
        if (TABS.indexOf(saved) >= 0) _tab = saved;
    } catch (e) {}
    let _dayDate = null;                              // picked with ‹ ›; null = today
    const _hist = { day: null, frequent: null };      // last good replies
    const _histErr = { day: null, frequent: null };   // error code of the last try
    let _histLoading = false;
    let _histSeq = 0;
    let _histAt = 0;
    let _histKey = null;

    /** Pixel size that follows the interface scale (themes.css --ui-k). */
    function _k(px) { return `calc(${px}px * var(--ui-k, 1))`; }

    function _tabButtons(theme) {
        const c = _pal(theme);
        const btn = (id, label) => {
            const on = _tab === id;
            return `<button type="button" data-trip-tab="${id}" aria-pressed="${on}"
                        style="min-height:${_k(34)};padding:0 ${_k(10)};border-radius:8px;border:1px solid ${on ? c.accent : c.border};background:${on ? c.accent : c.tile};color:${on ? c.onAccent : c.dim};font-size:${_k(12)};font-weight:800;text-transform:uppercase;letter-spacing:0.5px;white-space:nowrap;cursor:pointer;">${_esc(label)}</button>`;
        };
        return btn("fuel", _tr("fuel_title", "Tankowania"))
            + btn("day", _tr("trips_tab_day", "Dzień"))
            + btn("frequent", _tr("trips_tab_frequent", "Najczęstsze"));
    }

    /** The tab row that replaced the panel's "Tankowania" title. */
    function _tabsHtml(theme) {
        return `<div data-trip-tabs role="tablist" style="display:flex;gap:4px;min-width:0;">${_tabButtons(theme)}</div>`;
    }

    function _bindHistory() {
        _histKey = null;
        const tabs = document.querySelector("[data-trip-tabs]");
        if (tabs && tabs.dataset && tabs.dataset.bound !== "1") {
            tabs.dataset.bound = "1";
            tabs.addEventListener("click", (e) => {
                const b = e.target && e.target.closest ? e.target.closest("[data-trip-tab]") : null;
                if (b) _setTab(b.dataset.tripTab);
            });
        }
        const panel = document.querySelector("[data-trips-panel]");
        if (panel && panel.dataset && panel.dataset.bound !== "1") {
            panel.dataset.bound = "1";
            panel.addEventListener("click", (e) => {
                const b = e.target && e.target.closest ? e.target.closest("[data-trip-day]") : null;
                if (!b || b.disabled) return;
                const d = b.dataset.tripDay;     // a date the server sent, or "today"
                _dayDate = (d !== "today" && DATE_RE.test(d)) ? d : null;
                _loadHistory();
            });
        }
    }

    function _setTab(tab) {
        if (TABS.indexOf(tab) < 0 || tab === _tab) return;
        _tab = tab;
        try { localStorage.setItem("bcm.tripTab", tab); } catch (e) {}
        const tabs = document.querySelector("[data-trip-tabs]");
        if (tabs) tabs.innerHTML = _tabButtons(_theme());
        const fuel = document.querySelector("[data-fuel-panel]");
        const panel = document.querySelector("[data-trips-panel]");
        if (fuel) fuel.style.display = tab === "fuel" ? "flex" : "none";
        if (panel) {
            panel.style.display = tab === "fuel" ? "none" : "flex";
            panel.dataset.tripsView = tab;
        }
        _histKey = null;
        if (tab !== "fuel") _loadHistory();
    }

    /** Does the stored reply belong to what the tab shows now? */
    function _histMatches() {
        if (_tab === "frequent") return !!_hist.frequent;
        const d = _hist.day;
        if (!d) return false;
        return _dayDate === null ? d.date === d.today : d.date === _dayDate;
    }

    async function _loadHistory() {
        const view = _tab;
        if (view === "fuel") return;
        const seq = ++_histSeq;
        const url = view === "day"
            ? "/api/trips/day" + (_dayDate ? "?date=" + encodeURIComponent(_dayDate) : "")
            : "/api/trips/frequent";
        _histLoading = true;
        _histAt = Date.now();
        _refreshHistory();
        let body = null;
        let err = null;
        try {
            const r = await fetch(url, { cache: "no-store" });
            body = await r.json().catch(() => null);
            if (!r.ok || !body || body.ok !== true) {
                err = (body && typeof body.error === "string") ? body.error : "http";
                body = null;
            }
        } catch (e) {
            err = "network";
        }
        if (seq !== _histSeq) return;          // a newer request (tab / day) wins
        _histLoading = false;
        _histAt = Date.now();
        if (body) _hist[view] = body;
        _histErr[view] = err;
        _refreshHistory();
    }

    /** From update(): refetch when the shown view is old, redraw on change. */
    function _refreshHistory() {
        if (_tab === "fuel") return;
        const panel = document.querySelector("[data-trips-panel]");
        if (!panel) return;
        const every = _tab === "day" ? DAY_REFRESH_MS : FREQ_REFRESH_MS;
        if (!_histLoading && Date.now() - _histAt > every) {
            _loadHistory();
            return;
        }
        const key = JSON.stringify([_tab, _dayDate, _hist[_tab], _histErr[_tab],
                                    _histLoading && !_histMatches(), _theme()]);
        if (key === _histKey) return;
        _histKey = key;
        panel.innerHTML = _historyHtml(_theme());
    }

    function _p2(n) { return String(n).padStart(2, "0"); }

    function _hhmm(ts) {
        if (typeof ts !== "number" || !isFinite(ts)) return "—";
        const d = new Date(ts * 1000);
        return `${_p2(d.getHours())}:${_p2(d.getMinutes())}`;
    }

    function _dur(s) {
        if (typeof s !== "number" || !isFinite(s) || s < 0) return "—";
        const m = Math.round(s / 60);
        return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${_p2(m % 60)} min`;
    }

    /** "home" / "A".."Z" from the server → a name; anything else "—".
     *  ``addr`` (trip_history.addresses, src/trip/place_names.py): the
     *  street address, when known — "A · Długa 5, Kraków", or the address
     *  alone for a place visited once; "Dom" stays "Dom". */
    function _place(label, addr) {
        const a = typeof addr === "string" && addr ? addr.slice(0, 80) : "";
        if (label === "home") return _tr("trips_place_home", "Dom");
        if (typeof label === "string" && /^[A-Z]$/.test(label)) {
            return a ? `${label} · ${a}` : _tr("trips_place", "Miejsce {x}").replace("{x}", label);
        }
        return a || "—";
    }

    function _dayLabel(date, today) {
        if (!DATE_RE.test(date || "")) return "—";
        if (date === today) return _tr("trips_today", "Dziś");
        const [y, m, d] = date.split("-").map(Number);
        const dt = new Date(y, m - 1, d);
        if (DATE_RE.test(today || "")) {
            const [ty, tm, td] = today.split("-").map(Number);
            const yest = new Date(ty, tm - 1, td - 1);
            if (dt.getTime() === yest.getTime()) return _tr("trips_yesterday", "Wczoraj");
        }
        const wd = _tr("trips_weekdays", "nd,pn,wt,śr,cz,pt,sb").split(",")[dt.getDay()] || "";
        return `${wd} ${_p2(d)}.${_p2(m)}.${y}`;
    }

    function _fuelNote(src) {
        if (src === "ecu") return _tr("trips_fuel_note_ecu", "paliwo ze sterownika silnika (dawka wtrysku)");
        if (src === "ecu_avg") return _tr("trips_fuel_note_ecu_avg", "≈ szacunek ze średniego spalania ze sterownika silnika");
        if (src === "interval") return _tr("trips_fuel_note_interval", "≈ szacunek ze spalania między tankowaniami z tego okresu (brak OBD)");
        if (src === "avg") return _tr("trips_fuel_note_avg", "≈ szacunek ze średniego spalania z dziennika tankowań (brak OBD)");
        if (src === "manual") return _tr("trips_fuel_note_manual", "≈ szacunek ze spalania wpisanego ręcznie (brak OBD)");
        if (src === "mixed") return _tr("trips_fuel_note_mixed", "≈ szacunek: różne źródła spalania");
        return _tr("trips_fuel_note_none", "spalanie: brak danych — wpisuj tankowania („Zatankowano”)");
    }

    function _approx(v, digits) {
        const s = _fmt(v, digits);
        return s === "—" ? s : "≈" + s;
    }

    function _historyHtml(theme) {
        const c = _pal(theme);
        const view = _tab;
        const err = _histErr[view];
        const d = _hist[view];
        const msg = (text, state, color) => `<div data-trips-state="${state}" style="font-size:${_k(13)};color:${color || c.dim};padding:8px 2px;">${_esc(text)}</div>`;
        if (err === "not_running") return msg(_tr("trips_err_off", "Zapis tras wyłączony (Ustawienia → Moduły → tracking)"), "off");
        if ((_histLoading && !_histMatches()) || (!d && !err)) {
            return msg(_tr("trips_loading", "Wczytywanie…"), "loading");
        }
        if (!d) return msg(_tr("trips_err_load", "Nie udało się wczytać przejazdów"), "error", c.warn);
        const body = view === "day" ? _dayHtml(d, c) : _freqHtml(d, c);
        return body + (err ? msg(_tr("trips_err_load", "Nie udało się wczytać przejazdów"), "stale", c.warn) : "");
    }

    function _dayHtml(d, c) {
        const navBtn = (target, label, aria) => {
            const ok = target === "today" || DATE_RE.test(target || "");
            return `<button type="button" data-trip-day="${ok ? _esc(target) : ""}" ${ok ? "" : "disabled"} aria-label="${_esc(aria)}"
                        style="min-width:${_k(48)};min-height:${_k(44)};padding:0 ${_k(8)};border-radius:10px;border:1px solid ${c.border};background:${c.tile};color:${ok ? c.text : c.border};font-size:${_k(label.length > 1 ? 13 : 24)};font-weight:800;line-height:1;cursor:${ok ? "pointer" : "default"};">${_esc(label)}</button>`;
        };
        const isToday = d.date === d.today;
        const t = (d.totals && typeof d.totals === "object") ? d.totals : {};
        const tile = (label, value, unit, attr) => `
            <div ${attr} style="flex:1;min-width:0;background:${c.tile};border:1px solid ${c.border};border-radius:8px;padding:${_k(4)} ${_k(6)};">
                <div style="font-size:${_k(9)};color:${c.dim};text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(label)}</div>
                <div style="font-size:${_k(16)};font-weight:800;color:${c.text};white-space:nowrap;">${_esc(value)} <span style="font-size:${_k(9)};color:${c.dim};">${_esc(unit)}</span></div>
            </div>`;
        const tiles = [
            tile(_tr("trips_count", "przejazdy"), _fmt(t.trips, 0), "", "data-trips-total-count"),
            tile(_tr("trips_km", "dystans"), _fmt(t.distance_km, 1), "km", "data-trips-total-km"),
            tile(_tr("trips_drive_time", "czas jazdy"), _dur(t.drive_s), "", "data-trips-total-time"),
            tile(_tr("trips_fuel", "paliwo (szac.)"), _approx(t.fuel_l, 1), "l", "data-trips-total-fuel"),
            tile(_tr("trips_l100", "spalanie (szac.)"), _approx(t.l100, 1), "l/100", "data-trips-total-l100"),
        ].join("");
        const trips = Array.isArray(d.trips) ? d.trips : [];
        const rows = trips.map((r, i) => {
            const route = r.gps === false ? _tr("trips_no_gps", "bez GPS")
                : `${_place(r.from, r.from_addr)} → ${_place(r.to, r.to_addr)}`;
            const end = r.ongoing === true ? "…" : _hhmm(r.end_ts);
            const cons = typeof r.l100 === "number" ? `${_approx(r.l100, 1)} l/100`
                : (typeof r.fuel_l === "number" ? `${_approx(r.fuel_l, 2)} l` : "");
            return `<div data-trips-row="${i}" style="display:flex;gap:${_k(8)};align-items:center;font-size:${_k(12)};color:${c.text};padding:${_k(5)} 0;border-top:1px solid ${c.border};">
                        <span style="min-width:${_k(92)};color:${c.dim};white-space:nowrap;">${_esc(_hhmm(r.start_ts))}–${_esc(end)}</span>
                        <span style="flex:1;min-width:0;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(route)}${r.ongoing === true ? ` <span data-trips-ongoing style="font-size:${_k(10)};color:${c.accent};font-weight:800;">${_esc(_tr("trips_ongoing", "w trakcie"))}</span>` : ""}</span>
                        <span style="min-width:${_k(64)};text-align:right;font-weight:700;white-space:nowrap;">${_esc(_fmt(r.distance_km, 1))} km</span>
                        <span style="min-width:${_k(64)};text-align:right;color:${c.dim};white-space:nowrap;">${_esc(_dur(r.drive_s))}</span>
                        <span style="min-width:${_k(78)};text-align:right;color:${c.dim};white-space:nowrap;">${_esc(cons)}</span>
                    </div>`;
        }).join("");
        const empty = trips.length ? "" : `<div data-trips-empty style="font-size:${_k(13)};color:${c.dim};padding:8px 2px;">${_esc(_tr("trips_empty_day", "Brak zapisanych przejazdów tego dnia. Trasy zapisują się, gdy jest pozycja GPS (telefon w aucie)."))}</div>`;
        const note = trips.length ? `<div data-trips-fuel-note style="font-size:${_k(10)};color:${c.dim};">${_esc(_fuelNote(t.fuel_source))}</div>` : "";
        return `
            <div data-trips-day="${_esc(DATE_RE.test(d.date || "") ? d.date : "")}" style="display:flex;align-items:center;gap:${_k(6)};">
                ${navBtn(d.prev_date, "‹", _tr("trips_prev", "Poprzedni dzień z przejazdami"))}
                <div data-trips-day-label style="flex:1;min-width:0;text-align:center;font-size:${_k(16)};font-weight:800;color:${c.text};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(_dayLabel(d.date, d.today))}</div>
                ${isToday ? "" : navBtn("today", _tr("trips_today", "Dziś"), _tr("trips_today", "Dziś"))}
                ${navBtn(d.next_date, "›", _tr("trips_next", "Następny dzień z przejazdami"))}
            </div>
            <div style="display:flex;gap:${_k(6)};">${tiles}</div>
            ${note}
            <div data-trips-list style="display:flex;flex-direction:column;">${rows}</div>
            ${empty}`;
    }

    function _freqHtml(d, c) {
        const routes = Array.isArray(d.routes) ? d.routes : [];
        const days = typeof d.days === "number" ? d.days : 180;
        const rows = routes.map((r, i) => {
            const usual = typeof r.usual_departure_min === "number"
                ? _tr("trips_freq_usual", "zwykle {hhmm}").replace("{hhmm}",
                    `${_p2(Math.floor(r.usual_departure_min / 60) % 24)}:${_p2(r.usual_departure_min % 60)}`)
                : "";
            const parts = [
                _tr("trips_freq_avg", "śr. {km} km · {time}").replace("{km}", _fmt(r.avg_km, 1))
                    .replace("{time}", _dur(r.avg_drive_s)),
                typeof r.avg_l100 === "number" ? `${_approx(r.avg_l100, 1)} l/100` : "",
                usual,
            ].filter(Boolean).join(" · ");
            return `<div data-trips-route="${i}" style="padding:${_k(6)} 0;border-top:1px solid ${c.border};">
                        <div style="display:flex;align-items:baseline;gap:${_k(8)};">
                            <span style="flex:1;min-width:0;font-size:${_k(15)};font-weight:800;color:${c.text};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(_place(r.from, r.from_addr))} → ${_esc(_place(r.to, r.to_addr))}</span>
                            <span data-trips-route-count style="font-size:${_k(16)};font-weight:800;color:${c.accent};white-space:nowrap;">×${_esc(_fmt(r.count, 0))}</span>
                        </div>
                        <div style="font-size:${_k(11)};color:${c.dim};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${_esc(parts)}</div>
                    </div>`;
        }).join("");
        const notes = [];
        if (typeof d.no_gps === "number" && d.no_gps > 0) {
            notes.push(_tr("trips_freq_no_gps", "pominięte bez GPS: {n}").replace("{n}", String(d.no_gps)));
        }
        if (typeof d.loops === "number" && d.loops > 0) {
            notes.push(_tr("trips_freq_loops", "pętle (powrót w to samo miejsce): {n}").replace("{n}", String(d.loops)));
        }
        if (routes.length) notes.push(_tr("trips_places_note", "Dom = gdzie auto najczęściej nocuje; A, B… = miejsca wg liczby wizyt"));
        return `
            <div data-trips-freq-title style="font-size:${_k(11)};font-weight:800;color:${c.dim};text-transform:uppercase;letter-spacing:0.5px;">${_esc(_tr("trips_freq_title", "Najczęstsze trasy · ostatnie {days} dni").replace("{days}", String(days)))}</div>
            <div data-trips-routes style="display:flex;flex-direction:column;">${rows}</div>
            ${routes.length ? "" : `<div data-trips-empty style="font-size:${_k(13)};color:${c.dim};padding:8px 2px;">${_esc(_tr("trips_freq_empty", "Brak powtarzających się tras — trasa pojawi się tu po 2 przejazdach z GPS między tymi samymi miejscami."))}</div>`}
            ${notes.map((n) => `<div data-trips-note style="font-size:${_k(10)};color:${c.dim};">${_esc(n)}</div>`).join("")}`;
    }

    function _say(msg) {
        _fuelMsg = msg || "";
        _fuelKey = null;
        if (_fuelMsgTimer) clearTimeout(_fuelMsgTimer);
        if (_fuelMsg) {
            _fuelMsgTimer = setTimeout(() => {
                _fuelMsg = "";
                _fuelKey = null;
                _refreshFuelPanel(DataStore.getAll());
            }, 8000);
        }
        _refreshFuelPanel(DataStore.getAll());
    }

    function _closeFuelModal() {
        const el = document.getElementById("fuel-modal");
        if (el) el.remove();
        if (typeof OnScreenKeyboard !== "undefined" && OnScreenKeyboard.close) {
            try { OnScreenKeyboard.close(); } catch (e) { /* not open */ }
        }
    }

    /** Fixed full-screen layer under the on-screen keyboard (z-index 150 <
     *  200) that scrolls: themes.css pads .fuel-modal-scroll by the keyboard
     *  height while it is open, so keyboard.js can lift the focused field
     *  above the keys. */
    function _modalShell(inner) {
        _closeFuelModal();
        const el = document.createElement("div");
        el.id = "fuel-modal";
        el.className = "fuel-modal-scroll";
        el.setAttribute("role", "dialog");
        el.setAttribute("aria-modal", "true");
        el.style.cssText = "position:fixed;inset:0;z-index:150;background:rgba(0,0,0,0.8);"
            + "overflow-y:auto;padding:12px 16px;box-sizing:border-box;";
        el.innerHTML = `<div style="max-width:820px;margin:0 auto;background:#18181b;border:1px solid #3f3f46;border-radius:16px;padding:14px 16px;color:#f4f4f5;font-family:inherit;">${inner}</div>`;
        document.body.appendChild(el);
        return el;
    }

    function _field(name, label, hint, placeholder) {
        return `<label style="display:flex;flex-direction:column;gap:4px;flex:1;min-width:0;">
                    <span style="font-size:14px;color:#d4d4d8;font-weight:700;">${_esc(label)}${hint ? ` <span style="font-weight:400;color:#a1a1aa;font-size:12px;">(${_esc(hint)})</span>` : ""}</span>
                    <input data-fuel-field="${name}" type="text" inputmode="decimal" autocomplete="off" maxlength="10"${placeholder ? ` placeholder="${_esc(placeholder)}"` : ""}
                           style="height:56px;font-size:26px;font-weight:700;padding:0 12px;border-radius:10px;border:2px solid #52525b;background:#09090b;color:#ffffff;width:100%;box-sizing:border-box;outline:none;">
                </label>`;
    }

    function _openRefuelForm() {
        _confirmOdometer = false;
        const el = _modalShell(`
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">
                <span class="material-symbols-outlined" style="color:#f59e0b;font-size:26px;">local_gas_station</span>
                <h2 style="font-size:20px;font-weight:800;margin:0;">${_esc(_tr("fuel_refuel_btn", "Zatankowano"))}</h2>
            </div>
            <div style="display:flex;gap:12px;">
                ${_field("litres", _tr("fuel_litres", "Litry"), "")}
                ${_field("price_per_l", _tr("fuel_price", "Cena za litr (zł)"), _tr("fuel_optional", "opcjonalnie"))}
                ${_field("odometer_km", _tr("fuel_odometer", "Licznik (km)"), _tr("fuel_optional", "opcjonalnie"),
                         _odoEstText(_fuelData()))}
            </div>
            <div style="display:flex;align-items:center;gap:12px;margin-top:12px;">
                <button type="button" data-fuel-full role="switch" aria-checked="true"
                        style="min-height:52px;min-width:150px;padding:0 14px;border-radius:26px;border:2px solid #16a34a;background:#14532d;color:#ffffff;font-size:17px;font-weight:800;display:flex;align-items:center;gap:8px;cursor:pointer;">
                    <span class="material-symbols-outlined" data-fuel-full-icon style="font-size:24px;">toggle_on</span>${_esc(_tr("fuel_full", "Do pełna"))}
                </button>
                <span style="font-size:12px;color:#a1a1aa;line-height:1.3;">${_esc(_tr("fuel_full_hint", "Do pełna = do pierwszego odbicia pistoletu. Spalanie liczy się tylko między dwoma takimi tankowaniami."))}</span>
            </div>
            <div data-fuel-form-msg style="min-height:18px;font-size:13px;color:#fca5a5;margin-top:8px;"></div>
            <div style="display:flex;gap:12px;margin-top:8px;">
                <button type="button" data-fuel-cancel style="flex:1;min-height:60px;border-radius:12px;border:1px solid #52525b;background:#27272a;color:#e4e4e7;font-size:18px;font-weight:700;cursor:pointer;">${_esc(_tr("fuel_cancel", "Anuluj"))}</button>
                <button type="button" data-fuel-save style="flex:2;min-height:60px;border-radius:12px;border:none;background:#f59e0b;color:#1a0f0a;font-size:20px;font-weight:800;cursor:pointer;">${_esc(_tr("fuel_save", "Zapisz"))}</button>
            </div>`);
        const full = el.querySelector("[data-fuel-full]");
        full.addEventListener("click", () => {
            const on = full.getAttribute("aria-checked") !== "true";
            full.setAttribute("aria-checked", on ? "true" : "false");
            full.style.background = on ? "#14532d" : "#27272a";
            full.style.borderColor = on ? "#16a34a" : "#52525b";
            const icon = full.querySelector("[data-fuel-full-icon]");
            if (icon) icon.textContent = on ? "toggle_on" : "toggle_off";
        });
        el.querySelector("[data-fuel-cancel]").addEventListener("click", _closeFuelModal);
        el.querySelector("[data-fuel-save]").addEventListener("click", _saveRefuel);
        // Any edit of the odometer withdraws an earlier "save anyway".
        el.querySelector('[data-fuel-field="odometer_km"]').addEventListener("input", () => {
            _confirmOdometer = false;
        });
        const litres = el.querySelector('[data-fuel-field="litres"]');
        if (litres) litres.focus();
    }

    const _FUEL_ERRORS = {
        litres_required: ["fuel_err_litres_required", "Wpisz litry"],
        litres_range: ["fuel_err_litres_range", "Litry: od 1 do 120"],
        price_range: ["fuel_err_price_range", "Cena: od 0,01 do 30 zł"],
        odometer_range: ["fuel_err_odometer_range", "Licznik: od 0 do 2 000 000 km"],
        odometer_backwards: ["fuel_err_odometer_backwards", "Licznik mniejszy niż ostatni znany (tankowanie lub odczyt) — naciśnij „Zapisz” jeszcze raz, żeby zapisać mimo to"],
        not_last: ["fuel_err_not_last", "Można usunąć tylko ostatnie tankowanie"],
        odometer_required: ["fuel_err_odometer_required", "Wpisz stan licznika"],
        odometer_jump: ["fuel_err_odometer_jump", "Duży skok licznika — sprawdź cyfry; naciśnij „Zapisz” jeszcze raz, żeby zapisać mimo to"],
        manual_range: ["fuel_err_manual_range", "Spalanie: od 2 do 30 l/100 km"],
    };

    function _errorText(status, code) {
        if (status === 429) return _tr("fuel_err_busy", "Za szybko — spróbuj za chwilę");
        if (status === 403) return _tr("fuel_err_kiosk", "Tylko z ekranu w aucie");
        const e = _FUEL_ERRORS[code];
        return e ? _tr(e[0], e[1]) : _tr("fuel_err_other", "Nie udało się zapisać");
    }

    async function _saveRefuel() {
        const el = document.getElementById("fuel-modal");
        if (!el || _fuelBusy) return;
        const val = (n) => {
            const f = el.querySelector(`[data-fuel-field="${n}"]`);
            const v = f ? String(f.value || "").trim() : "";
            return v === "" ? null : v;
        };
        const msg = el.querySelector("[data-fuel-form-msg]");
        const body = {
            litres: val("litres"),
            price_per_l: val("price_per_l"),
            odometer_km: val("odometer_km"),
            full: el.querySelector("[data-fuel-full]").getAttribute("aria-checked") === "true",
        };
        if (body.litres === null) {
            msg.textContent = _tr("fuel_err_litres_required", "Wpisz litry");
            return;
        }
        if (_confirmOdometer) body.confirm_odometer = true;
        _fuelBusy = true;
        let status = 0;
        let json = {};
        try {
            const r = await fetch("/api/fuel/refuel", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            status = r.status;
            try { json = await r.json(); } catch (e) { json = {}; }
        } catch (e) {
            status = 0;
        } finally {
            _fuelBusy = false;
        }
        if (status === 201) {
            _closeFuelModal();
            const warn = Array.isArray(json.warnings) && json.warnings.includes("litres_over_tank")
                ? " — " + _tr("fuel_warn_over_tank", "uwaga: więcej litrów, niż mieści bak") : "";
            _say(_tr("fuel_saved", "Zapisano tankowanie") + warn);
            return;
        }
        const code = json && typeof json.error === "string" ? json.error : "";
        if (code === "odometer_backwards") _confirmOdometer = true;
        if (msg) msg.textContent = _errorText(status, code);
    }

    function _confirmDelete(id, litres) {
        if (!Number.isInteger(id) || id < 1) return;
        const el = _modalShell(`
            <div style="font-size:18px;font-weight:700;margin:4px 0 14px 0;">${_esc(_tr("fuel_delete_confirm", "Usunąć ostatnie tankowanie ({litres} l)?").replace("{litres}", litres))}</div>
            <div data-fuel-form-msg style="min-height:18px;font-size:13px;color:#fca5a5;"></div>
            <div style="display:flex;gap:12px;margin-top:8px;">
                <button type="button" data-fuel-cancel style="flex:1;min-height:60px;border-radius:12px;border:1px solid #52525b;background:#27272a;color:#e4e4e7;font-size:18px;font-weight:700;cursor:pointer;">${_esc(_tr("fuel_cancel", "Anuluj"))}</button>
                <button type="button" data-fuel-delete-yes style="flex:1;min-height:60px;border-radius:12px;border:none;background:#b91c1c;color:#ffffff;font-size:18px;font-weight:800;cursor:pointer;">${_esc(_tr("fuel_delete_yes", "Usuń"))}</button>
            </div>`);
        el.querySelector("[data-fuel-cancel]").addEventListener("click", _closeFuelModal);
        el.querySelector("[data-fuel-delete-yes]").addEventListener("click", async () => {
            if (_fuelBusy) return;
            _fuelBusy = true;
            let status = 0;
            let json = {};
            try {
                const r = await fetch(`/api/fuel/refuel/${id}`, { method: "DELETE" });
                status = r.status;
                try { json = await r.json(); } catch (e) { json = {}; }
            } catch (e) {
                status = 0;
            } finally {
                _fuelBusy = false;
            }
            if (status === 200) {
                _closeFuelModal();
                _say("");
                return;
            }
            const m = el.querySelector("[data-fuel-form-msg]");
            if (m) m.textContent = _errorText(status, json && json.error);
        });
    }

    // --- "Licznik": a stand-alone odometer reading -------------------------

    function _fuelData() {
        const all = (typeof DataStore !== "undefined" && DataStore.getAll) ? DataStore.getAll() : {};
        return (all && all.fuel_log && typeof all.fuel_log === "object") ? all.fuel_log : {};
    }

    /** "123456" for the placeholder: the estimated odometer now (last
     *  reading + calibrated GPS since), '' when unknown. */
    function _odoEstText(fl) {
        return (fl && typeof fl.odometer_now_est === "number" && isFinite(fl.odometer_now_est))
            ? String(Math.round(fl.odometer_now_est)) : "";
    }

    /** Thousands with a thin space, like the car's odometer is read. */
    function _km(v) {
        return String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    }

    let _confirmReading = false;
    // Two-step delete of the last reading: the first tap arms it (the
    // button sits next to "Anuluj" — a stray tap must not drop data), a
    // second tap within _ODO_DELETE_ARM_MS deletes.
    const _ODO_DELETE_ARM_MS = 5000;
    let _odoDeleteArmedAt = 0;

    function _openOdometerForm() {
        _confirmReading = false;
        _odoDeleteArmedAt = 0;
        const fl = _fuelData();
        const hints = [];
        const lo = fl.last_odometer;
        if (lo && typeof lo.km === "number") {
            hints.push(_tr("fuel_odo_hint_last", "ostatnio: {km} km ({date})")
                .replace("{km}", _km(lo.km)).replace("{date}", _shortDate(lo.ts)));
        }
        if (typeof fl.odometer_now_est === "number" && (!lo || fl.odometer_now_est !== lo.km)) {
            hints.push(_tr("fuel_odo_hint_est", "szac. teraz ≈ {km} km").replace("{km}", _km(fl.odometer_now_est)));
        }
        const lr = fl.last_reading;
        const delBtn = (lr && Number.isInteger(lr.id) && typeof lr.km === "number" && !fl.read_only)
            ? `<button type="button" data-fuel-odo-delete="${_esc(lr.id)}" style="min-height:52px;padding:0 14px;border-radius:12px;border:1px solid #52525b;background:transparent;color:#a1a1aa;font-size:14px;font-weight:700;cursor:pointer;">${_esc(_tr("fuel_odo_delete", "Usuń ostatni odczyt ({km} km)").replace("{km}", _km(lr.km)))}</button>`
            : "";
        const el = _modalShell(`
            <div data-fuel-odo-form style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">
                <span class="material-symbols-outlined" style="color:#f59e0b;font-size:26px;">speed</span>
                <h2 style="font-size:20px;font-weight:800;margin:0;">${_esc(_tr("fuel_odo_title", "Stan licznika"))}</h2>
            </div>
            ${_field("odometer_now", _tr("fuel_odo_field", "Licznik teraz (km)"), "", _odoEstText(fl))}
            ${hints.length ? `<div data-fuel-odo-hint style="font-size:14px;color:#d4d4d8;margin-top:8px;">${_esc(hints.join(" · "))}</div>` : ""}
            <div style="font-size:12px;color:#a1a1aa;line-height:1.3;margin-top:6px;">${_esc(_tr("fuel_odo_note", "Wpisz stan licznika, gdy GPS nie działa albo od dawna nie wpisywałeś — „od pełna”, bak i zasięg liczą się wtedy z licznika."))}</div>
            <div data-fuel-form-msg style="min-height:18px;font-size:13px;color:#fca5a5;margin-top:8px;"></div>
            <div style="display:flex;gap:12px;margin-top:8px;flex-wrap:wrap;">
                ${delBtn}
                <button type="button" data-fuel-cancel style="flex:1;min-height:60px;border-radius:12px;border:1px solid #52525b;background:#27272a;color:#e4e4e7;font-size:18px;font-weight:700;cursor:pointer;">${_esc(_tr("fuel_cancel", "Anuluj"))}</button>
                <button type="button" data-fuel-odo-save style="flex:2;min-height:60px;border-radius:12px;border:none;background:#f59e0b;color:#1a0f0a;font-size:20px;font-weight:800;cursor:pointer;">${_esc(_tr("fuel_save", "Zapisz"))}</button>
            </div>`);
        el.querySelector("[data-fuel-cancel]").addEventListener("click", _closeFuelModal);
        el.querySelector("[data-fuel-odo-save]").addEventListener("click", _saveOdometer);
        const del = el.querySelector("[data-fuel-odo-delete]");
        if (del) {
            del.addEventListener("click", () => {
                const now = Date.now();
                if (_odoDeleteArmedAt && now - _odoDeleteArmedAt <= _ODO_DELETE_ARM_MS) {
                    _odoDeleteArmedAt = 0;
                    _deleteReading(Number(del.getAttribute("data-fuel-odo-delete")));
                    return;
                }
                _odoDeleteArmedAt = now;
                const text = _tr("fuel_odo_delete_confirm", "Na pewno usunąć odczyt {km} km? Naciśnij jeszcze raz")
                    .replace("{km}", _km(lr.km));
                del.textContent = text;
                const m = el.querySelector("[data-fuel-form-msg]");
                if (m) m.textContent = text;
            });
        }
        const f = el.querySelector('[data-fuel-field="odometer_now"]');
        if (f) {
            // Any edit withdraws an earlier "save anyway".
            f.addEventListener("input", () => { _confirmReading = false; });
            f.focus();
        }
    }

    async function _fuelFetch(url, opts) {
        let status = 0;
        let json = {};
        try {
            const r = await fetch(url, opts);
            status = r.status;
            try { json = await r.json(); } catch (e) { json = {}; }
        } catch (e) {
            status = 0;
        }
        return { status, json: (json && typeof json === "object") ? json : {} };
    }

    async function _saveOdometer() {
        const el = document.getElementById("fuel-modal");
        if (!el || _fuelBusy) return;
        const f = el.querySelector('[data-fuel-field="odometer_now"]');
        const v = f ? String(f.value || "").trim() : "";
        const msg = el.querySelector("[data-fuel-form-msg]");
        if (v === "") {
            if (msg) msg.textContent = _tr("fuel_err_odometer_required", "Wpisz stan licznika");
            return;
        }
        const body = { odometer_km: v };
        if (_confirmReading) body.confirm_odometer = true;
        _fuelBusy = true;
        let res;
        try {
            res = await _fuelFetch("/api/fuel/odometer", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
        } finally {
            _fuelBusy = false;
        }
        if (res.status === 201) {
            _closeFuelModal();
            const w = Array.isArray(res.json.warnings) && res.json.warnings.includes("odometer_jump")
                ? " — " + _tr("fuel_warn_odo_jump", "zapisano mimo dużego skoku licznika") : "";
            _say(_tr("fuel_odo_saved", "Zapisano stan licznika") + w);
            return;
        }
        const code = typeof res.json.error === "string" ? res.json.error : "";
        // Lower than the last known value or an implausible jump: the next
        // "Zapisz" saves it anyway (the older value may be the typo).
        if (code === "odometer_backwards" || code === "odometer_jump") _confirmReading = true;
        if (msg) {
            msg.textContent = code === "odometer_backwards"
                ? _tr("fuel_err_odo_backwards_reading", "Licznik mniejszy niż ostatni znany — naciśnij „Zapisz” jeszcze raz, żeby zapisać mimo to")
                : _errorText(res.status, code);
        }
    }

    async function _deleteReading(id) {
        const el = document.getElementById("fuel-modal");
        if (!el || _fuelBusy || !Number.isInteger(id) || id < 1) return;
        _fuelBusy = true;
        let res;
        try {
            res = await _fuelFetch(`/api/fuel/odometer/${id}`, { method: "DELETE" });
        } finally {
            _fuelBusy = false;
        }
        if (res.status === 200) {
            _closeFuelModal();
            _say(_tr("fuel_odo_deleted", "Usunięto ostatni odczyt licznika"));
            return;
        }
        const m = el.querySelector("[data-fuel-form-msg]");
        if (m) {
            m.textContent = res.json.error === "not_last"
                ? _tr("fuel_err_not_last_reading", "Można usunąć tylko ostatni odczyt licznika")
                : _errorText(res.status, res.json.error);
        }
    }

    // --- "Spalanie": manual consumption (fuel_log.manual_l100) -------------

    function _openManualForm() {
        const fl = _fuelData();
        const cur = (typeof fl.manual_l100 === "number" && isFinite(fl.manual_l100))
            ? String(fl.manual_l100).replace(".", ",") : "";
        const measured = fl.consumption_source === "measured";
        const el = _modalShell(`
            <div data-fuel-manual-form style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">
                <span class="material-symbols-outlined" style="color:#f59e0b;font-size:26px;">tune</span>
                <h2 style="font-size:20px;font-weight:800;margin:0;">${_esc(_tr("fuel_manual_title", "Spalanie ręczne"))}</h2>
            </div>
            ${_field("manual_l100", _tr("fuel_manual_field", "Spalanie (l/100 km)"), "2–30")}
            <div data-fuel-manual-note style="font-size:14px;font-weight:700;color:#fcd34d;margin-top:8px;">${_esc(_tr("fuel_manual_note", "ręczne — po 2 tankowaniach do pełna będzie mierzone"))}</div>
            ${measured ? `<div style="font-size:12px;color:#a1a1aa;line-height:1.3;margin-top:4px;">${_esc(_tr("fuel_manual_measured_note", "Spalanie jest już mierzone z tankowań — wartość ręczna jest używana tylko, gdy pomiaru brak (przy jednym odcinku jest z nim uśredniana)."))}</div>` : ""}
            <div data-fuel-form-msg style="min-height:18px;font-size:13px;color:#fca5a5;margin-top:8px;"></div>
            <div style="display:flex;gap:12px;margin-top:8px;">
                <button type="button" data-fuel-manual-clear style="flex:1;min-height:60px;border-radius:12px;border:1px solid #52525b;background:transparent;color:#e4e4e7;font-size:16px;font-weight:700;cursor:pointer;">${_esc(_tr("fuel_manual_clear", "Wyczyść"))}</button>
                <button type="button" data-fuel-cancel style="flex:1;min-height:60px;border-radius:12px;border:1px solid #52525b;background:#27272a;color:#e4e4e7;font-size:18px;font-weight:700;cursor:pointer;">${_esc(_tr("fuel_cancel", "Anuluj"))}</button>
                <button type="button" data-fuel-manual-save style="flex:2;min-height:60px;border-radius:12px;border:none;background:#f59e0b;color:#1a0f0a;font-size:20px;font-weight:800;cursor:pointer;">${_esc(_tr("fuel_save", "Zapisz"))}</button>
            </div>`);
        const f = el.querySelector('[data-fuel-field="manual_l100"]');
        if (f) f.value = cur;
        el.querySelector("[data-fuel-cancel]").addEventListener("click", _closeFuelModal);
        el.querySelector("[data-fuel-manual-save]").addEventListener("click", () => {
            const v = f ? String(f.value || "").trim() : "";
            // Only "Wyczyść" clears the stored value.
            if (v === "") {
                const m = el.querySelector("[data-fuel-form-msg]");
                if (m) m.textContent = _tr("fuel_err_manual_required", "Wpisz spalanie");
                return;
            }
            _saveManual(v);
        });
        el.querySelector("[data-fuel-manual-clear]").addEventListener("click", () => _saveManual(null));
        if (f) f.focus();
    }

    async function _saveManual(value) {
        const el = document.getElementById("fuel-modal");
        if (!el || _fuelBusy) return;
        _fuelBusy = true;
        let res;
        try {
            res = await _fuelFetch("/api/fuel/settings", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ manual_l100: value }),
            });
        } finally {
            _fuelBusy = false;
        }
        if (res.status === 200 && res.json.ok) {
            _closeFuelModal();
            let text = value === null ? _tr("fuel_manual_cleared", "Spalanie ręczne wyłączone")
                : _tr("fuel_manual_saved", "Zapisano spalanie ręczne");
            if (res.json.persisted === false) text += " — " + _tr("fuel_manual_not_persisted", "zapisano tylko do restartu (błąd zapisu konfiguracji)");
            _say(text);
            return;
        }
        const m = el.querySelector("[data-fuel-form-msg]");
        if (m) m.textContent = _errorText(res.status, res.json.error);
    }

    function _updateEl(id, text) {
        const el = document.getElementById(id);
        if (el) el.textContent = text;
    }

    /** Escape text for innerHTML (place names / incident texts come from
     *  geocoding and traffic APIs, i.e. from the network). */
    function _esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    /** Where the route starts (plan.origin_source from TripComputer):
     *  "fallback" = no fresh GPS fix, the route is computed from the
     *  default point — say so, it looks like a real route otherwise.
     *  Inline styles only (Tailwind is precompiled). '' when there is no
     *  plan or the origin is not known yet. */
    function _originHtml(plan, planning) {
        if (!plan || !plan.destination_name || planning) return "";
        const t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
        if (plan.origin_source === "fallback") {
            return `<div data-trip-origin="fallback" style="display:flex;align-items:center;gap:6px;font-size:10px;color:#fcd34d;">
                   <span class="material-symbols-outlined" style="font-size:14px;color:#f59e0b;">location_off</span>
                   <span>${_esc(t("trip_origin_fallback", "start: domyślny (brak GPS)"))}</span>
               </div>`;
        }
        if (plan.origin_source === "gps") {
            return `<div data-trip-origin="gps" style="display:flex;align-items:center;gap:6px;font-size:10px;color:#a1a1aa;">
                   <span class="material-symbols-outlined" style="font-size:14px;color:#16a34a;">my_location</span>
                   <span>${_esc(t("trip_origin_gps", "start: pozycja GPS"))}</span>
               </div>`;
        }
        return "";
    }

    // --- Travel Plan UI ---------------------------------------------------

    // Snapshot of the plan fingerprint used to detect real changes so we
    // don't rebuild the overlay (and destroy user touch targets) on every
    // ~200 ms WebSocket tick. Only a real plan change triggers a rerender.
    let _lastPlanKey = null;
    function _planKey(data) {
        const p = data.trip_plan || {};
        return JSON.stringify([
            p.destination_name || "",
            p.distance_km || 0,
            p.eta_min || 0,
            p.predicted_fuel_l || 0,
            p.fuel_source || "",
            (p.weather_points || []).length,
            (p.incidents || []).length,
            !!data.trip_planning,
            p.origin_source || "",
            p.error || "",
            !!p.approximate,
            JSON.stringify(p.service_errors || []),
        ]);
    }

    /** One service error from the planner (plan.service_errors entries:
     *  {service: ors|tomtom, result: http|network|bad_response, http_code})
     *  as text. Fixed strings + an integer only. */
    function _serviceErrorText(e) {
        const t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
        if (!e || typeof e !== "object") return "";
        const name = e.service === "ors" ? "OpenRouteService"
            : (e.service === "tomtom" ? "TomTom" : "");
        if (!name) return "";
        const code = Number.isInteger(e.http_code) ? e.http_code : null;
        let why;
        if (e.result === "http" && (code === 401 || code === 403)) {
            why = t("trip_err_auth", "błąd {code} — zły albo nieaktywny klucz ({var} w /etc/bcm/bcm.env)")
                .replace("{code}", String(code))
                .replace("{var}", e.service === "ors" ? "BCM_ORS_API_KEY" : "BCM_TOMTOM_API_KEY");
        } else if (e.result === "http" && code === 429) {
            why = t("trip_err_limit", "błąd 429 — wyczerpany dzienny limit zapytań");
        } else if (e.result === "http") {
            why = t("trip_err_http", "błąd HTTP {code}").replace("{code}", code === null ? "?" : String(code));
        } else if (e.result === "bad_response") {
            why = t("trip_err_bad", "dziwna odpowiedź serwera");
        } else {
            why = t("trip_err_network", "brak połączenia z serwerem (internet?)");
        }
        return `${name}: ${why}`;
    }

    /** Banner for a plan that failed (plan.error) — it used to stay blank,
     *  a zero-km "route" with no word why. */
    function _errorHtml(plan, planning) {
        if (!plan || planning || !plan.error || !plan.destination_name) return "";
        const t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
        const errs = Array.isArray(plan.service_errors) ? plan.service_errors : [];
        const ors = errs.find(e => e && e.service === "ors");
        const text = ors ? _serviceErrorText(ors)
            : t("trip_err_route", "nie udało się wyznaczyć trasy — brak drogi między punktami albo brak internetu");
        return `<div data-trip-error style="display:flex;align-items:center;gap:6px;background:rgba(127,29,29,0.35);
                    border:1px solid #b91c1c;border-radius:6px;padding:6px 8px;">
               <span class="material-symbols-outlined" style="font-size:14px;color:#f87171;">error</span>
               <span style="font-size:10px;color:#fecaca;line-height:1.3;">${_esc(text)}</span>
           </div>`;
    }

    // --- Travel Plan UI ---------------------------------------------------

    function _toggleTravelPlan() {
        travelPlanActive = !travelPlanActive;
        try { localStorage.setItem("bcm.travelPlan", travelPlanActive ? "1" : "0"); } catch (e) {}
        _lastPlanKey = null;
        _renderTravelPlanOverlay(DataStore.getAll());
    }

    function _renderTravelPlanOverlay(data) {
        const host = document.querySelector("#app .screen-container");
        if (!host) return;
        // Remove any existing overlay before re-rendering
        const prev = host.querySelector(".travel-plan-overlay");
        if (prev) prev.remove();
        // Always inject the toggle button — it needs to sit above the
        // overlay (z-index 50 > overlay 40) so the user can toggle
        // back to live trip stats regardless of plan state.
        _injectToggleButton(host);
        _updateToggleButton();
        if (!travelPlanActive) return;

        const plan = data.trip_plan || {};
        const planning = !!data.trip_planning;
        const name = plan.destination_name || "";
        const dist = (plan.distance_km || 0).toFixed(1);
        const etaMin = Math.round(plan.eta_min || 0);
        const etaH = Math.floor(etaMin / 60);
        const etaM = etaMin % 60;
        const etaStr = etaH > 0 ? `${etaH}h ${etaM}m` : `${etaM}m`;
        const fuel = (plan.predicted_fuel_l || 0).toFixed(1);
        const weatherPts = plan.weather_points || [];
        const incidents = plan.incidents || [];

        // Weather strip — icons for each waypoint
        const weatherStripHtml = weatherPts.length > 0
            ? weatherPts.map(w => `
                <div class="flex flex-col items-center" style="min-width:56px;">
                    <span class="material-symbols-outlined text-amber-400" style="font-size:20px;">${_conditionIcon(w.condition)}</span>
                    <span class="text-[9px] text-zinc-400">${w.temp != null ? Math.round(w.temp) + "°" : "--"}</span>
                    <span class="text-[8px] text-zinc-600">+${Math.round(w.eta_min)}m</span>
                </div>`).join("")
            : `<span class="text-[9px] text-zinc-500">No route weather yet</span>`;

        // Incidents list
        // TomTom failing (bad key, limit) used to look like "no road works".
        const tomtomErr = (Array.isArray(plan.service_errors) ? plan.service_errors : [])
            .find(e => e && e.service === "tomtom");
        const incidentsHtml = tomtomErr
            ? `<span data-trip-incidents-error class="text-[9px]" style="color:#fca5a5;">${_esc(_serviceErrorText(tomtomErr))}</span>`
            : incidents.length > 0
            ? incidents.slice(0, 4).map(inc => `
                <div class="flex items-center gap-2 text-[10px]">
                    <span class="material-symbols-outlined text-red-400" style="font-size:14px;">warning</span>
                    <span class="text-zinc-300 truncate">${_esc(inc.description || "Incident")}</span>
                </div>`).join("")
            : `<span class="text-[9px] text-zinc-500">${plan.destination_name ? "No road works reported" : "Set destination to see incidents"}</span>`;

        const loadingNotice = planning
            ? `<span class="text-[9px] text-amber-400 flex items-center gap-1">
                   <span class="material-symbols-outlined" style="font-size:12px;">sync</span>Computing route…
               </span>`
            : "";

        // Bez klucza OpenRouteService planer zwraca odległość w linii prostej.
        // Liczba wygląda identycznie jak realna trasa, więc bez tego paska
        // wyglądałoby to na działającą funkcję, która po prostu kłamie.
        const approxNotice = (!planning && plan.approximate)
            ? `<div style="display:flex;align-items:center;gap:6px;background:rgba(120,53,15,0.35);
                        border:1px solid #b45309;border-radius:6px;padding:6px 8px;">
                   <span class="material-symbols-outlined text-amber-400" style="font-size:14px;">warning</span>
                   <span data-trip-approx style="font-size:10px;color:#fcd34d;line-height:1.3;">
                       ${_esc(App.t("trip_approx", "Trasa przybliżona — odległość w linii prostej. Brak klucza OpenRouteService: wpisz BCM_ORS_API_KEY do /etc/bcm/bcm.env (bez cudzysłowów i spacji) i zrestartuj BCM."))}
                   </span>
               </div>`
            : "";

        const overlay = document.createElement("div");
        overlay.className = "travel-plan-overlay";
        overlay.style.cssText = [
            "position:absolute",
            "top:48px",          // leave AppBar clickable
            "bottom:48px",       // leave NavBar clickable
            "left:0",
            "right:0",
            "z-index:40",
            "background:rgba(0,0,0,0.92)",
            "backdrop-filter:blur(4px)",
            "padding:16px 16px 16px 16px",
            "display:flex",
            "flex-direction:column",
            "gap:12px",
            "overflow:auto",
        ].join(";");
        overlay.innerHTML = `
            <div style="display:flex;align-items:center;justify-content:space-between;padding-right:140px;">
                <h2 style="color:#f59e0b;font-weight:800;font-size:16px;text-transform:uppercase;letter-spacing:2px;display:flex;align-items:center;gap:8px;">
                    <span class="material-symbols-outlined">route</span>
                    Travel Plan
                </h2>
            </div>
            ${approxNotice}
            ${_errorHtml(plan, planning)}
            ${_originHtml(plan, planning)}
            <div class="tp-search-wrap" style="position:relative;">
                <input class="tp-search" type="text" placeholder="Destination (e.g. Gdynia)"
                       value="${_esc(name)}"
                       style="width:100%;background:#18181b;border:1px solid #3f3f46;border-radius:6px;padding:10px 12px;font-size:14px;color:#f4f4f5;outline:none;">
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
                <div style="background:rgba(24,24,27,0.6);border:1px solid #27272a;border-radius:8px;padding:8px;">
                    <div style="font-size:9px;color:#71717a;text-transform:uppercase;">Distance</div>
                    <div style="font-size:18px;font-weight:800;color:#f59e0b;">${dist} <span style="font-size:10px;color:#71717a;">km</span></div>
                </div>
                <div style="background:rgba(24,24,27,0.6);border:1px solid #27272a;border-radius:8px;padding:8px;">
                    <div style="font-size:9px;color:#71717a;text-transform:uppercase;">ETA</div>
                    <div style="font-size:18px;font-weight:800;color:#f59e0b;">${etaStr}</div>
                </div>
                <div style="background:rgba(24,24,27,0.6);border:1px solid #27272a;border-radius:8px;padding:8px;">
                    <div style="font-size:9px;color:#71717a;text-transform:uppercase;">Fuel</div>
                    <div style="font-size:18px;font-weight:800;color:#f59e0b;">${fuel} <span style="font-size:10px;color:#71717a;">l</span></div>
                    ${plan.fuel_source === "log" || plan.fuel_source === "ecu" || plan.fuel_source === "manual" || plan.fuel_source === "default"
                        ? `<div data-trip-fuel-src="${plan.fuel_source}" style="font-size:9px;color:#a1a1aa;">${_esc(plan.fuel_source === "log"
                            ? _tr("trip_fuel_src_log", "wg tankowań")
                            : plan.fuel_source === "ecu" ? _tr("trip_fuel_src_ecu", "wg sterownika")
                            : (plan.fuel_source === "manual" ? _tr("trip_fuel_src_manual", "spalanie ręczne")
                                : _tr("trip_fuel_src_default", "szacunek 7 l/100 km")))}</div>` : ""}
                </div>
            </div>
            <div>
                <div style="font-size:9px;color:#71717a;text-transform:uppercase;margin-bottom:4px;">Weather along route</div>
                <div style="display:flex;gap:8px;overflow-x:auto;background:rgba(24,24,27,0.4);border:1px solid #27272a;border-radius:8px;padding:8px;">
                    ${weatherStripHtml}
                </div>
            </div>
            <!-- flex:0 0 auto, not flex:1;min-height:0: with the live traffic
                 section below, the content is taller than the overlay and a
                 shrinkable box collapsed to 0 px, its list painting over the
                 next section. The overlay scrolls instead. -->
            <div data-trip-plan-incidents style="flex:0 0 auto;">
                <div style="font-size:9px;color:#71717a;text-transform:uppercase;margin-bottom:4px;">${_esc(_tr("trip_plan_incidents_title", "Utrudnienia przy wyznaczaniu trasy"))}</div>
                <div style="background:rgba(24,24,27,0.4);border:1px solid #27272a;border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:4px;">
                    ${incidentsHtml}
                </div>
            </div>
            <div data-trip-traffic-wrap style="display:none;flex-shrink:0;">
                <div style="font-size:9px;color:#71717a;text-transform:uppercase;margin-bottom:4px;">${_esc(_tr("trip_traffic_title", "Utrudnienia na bieżąco (TomTom)"))}</div>
                <div data-trip-traffic style="background:rgba(24,24,27,0.4);border:1px solid #27272a;border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:4px;"></div>
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;margin-top:auto;">
                ${loadingNotice}
                <button class="tp-clear-btn" type="button"
                        style="margin-left:auto;padding:6px 14px;background:#27272a;color:#e4e4e7;font-size:12px;border-radius:6px;border:1px solid #3f3f46;cursor:pointer;">
                    Clear plan
                </button>
            </div>`;
        host.appendChild(overlay);

        // Attach handlers with addEventListener so they always fire even
        // if DataStore or window globals aren't yet ready.
        const searchInput = overlay.querySelector(".tp-search");
        if (searchInput) {
            searchInput.addEventListener("input", (e) => {
                _searchDestination(e.target.value);
            });
        }
        const clearBtn = overlay.querySelector(".tp-clear-btn");
        if (clearBtn) {
            clearBtn.addEventListener("click", _clearPlan);
            clearBtn.addEventListener("touchend", (e) => {
                e.preventDefault();
                _clearPlan();
            });
        }
        // Preserve any pending search results across overlay rebuilds.
        _renderSearchResults();
        _trafficKey = null;
        _refreshTraffic(data);
    }

    // --- Live traffic (modules.traffic_alerts) ---------------------------
    // data.traffic_alerts (web_viewer _traffic_alerts_summary): null = the
    // module is off (section hidden). Refreshed IN PLACE on every tick with
    // a changed payload — the overlay itself is rebuilt only when the plan
    // changes (touch targets), so the list lives in its own container.

    let _trafficKey = null;
    const _TRAFFIC_ICONS = {other: "warning", accident: "car_crash", jam: "traffic",
        lane: "warning", closed: "block", works: "construction", wind: "air", flood: "flood"};

    function _trafficStatusText(t) {
        const budget = Number.isInteger(t.used) && Number.isInteger(t.budget)
            ? _tr("trip_traffic_budget", "zapytania dziś: {used}/{limit}")
                .replace("{used}", String(t.used)).replace("{limit}", String(t.budget))
            : "";
        if (t.state === "no_key") {
            return _tr("trip_traffic_no_key", "brak klucza TomTom — wpisz BCM_TOMTOM_API_KEY do /etc/bcm/bcm.env");
        }
        if (t.state === "budget") {
            return _tr("trip_traffic_budget_out", "dzienny limit zapytań wykorzystany — wznowienie po północy UTC")
                + (budget ? ` (${budget})` : "");
        }
        if (t.state === "backoff") {
            const why = t.error ? _serviceErrorText(t.error) : "";
            const mins = (typeof t.backoff_until === "number")
                ? Math.max(1, Math.ceil((t.backoff_until * 1000 - Date.now()) / 60000)) : null;
            const pause = _tr("trip_traffic_backoff", "przerwa po błędzie — ponowię za {min} min")
                .replace("{min}", mins === null ? "?" : String(mins));
            return why ? `${why}; ${pause}` : pause;
        }
        if (t.state === "idle") {
            return _tr("trip_traffic_idle", "sprawdzam w trakcie jazdy (powyżej 15 km/h)")
                + (budget ? ` · ${budget}` : "");
        }
        if (t.state === "no_heading") {
            return _tr("trip_traffic_no_heading", "czekam na kierunek jazdy z GPS");
        }
        const where = t.mode === "route" ? _tr("trip_traffic_mode_route", "na trasie")
            : t.mode === "guided" ? _tr("trip_traffic_mode_guided", "wg nawigacji z telefonu")
            : t.mode === "learned" ? _tr("trip_traffic_mode_learned", "na znanej trasie")
            : _tr("trip_traffic_mode_ahead", "przed autem");
        return `${where}${budget ? " · " + budget : ""}`;
    }

    function _trafficHtml(t) {
        const items = Array.isArray(t.items) ? t.items : [];
        const rows = items.map(it => {
            const icon = _TRAFFIC_ICONS[it.kind] || "warning";
            const tag = it.on_route ? _tr("trip_traffic_on_route", "na trasie") : "";
            return `<div data-trip-traffic-item style="display:flex;align-items:flex-start;gap:6px;font-size:10px;">
                    <span class="material-symbols-outlined" style="font-size:14px;color:#f87171;">${icon}</span>
                    <span style="display:flex;flex-direction:column;min-width:0;">
                        <span style="color:#f4f4f5;font-weight:700;">${_esc(it.title)}${tag ? ` <span style="color:#a1a1aa;font-weight:400;">· ${_esc(tag)}</span>` : ""}</span>
                        <span style="color:#a1a1aa;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${_esc(it.text)}</span>
                    </span>
                </div>`;
        }).join("");
        const none = (!rows && t.state === "driving" && typeof t.last_ok === "number")
            ? `<span data-trip-traffic-none style="font-size:10px;color:#a1a1aa;">${_esc(_tr("trip_traffic_none", "brak utrudnień przed autem"))}</span>`
            : "";
        const bad = t.state === "no_key" || t.state === "backoff" || t.state === "budget";
        return `${rows}${none}<span data-trip-traffic-status="${_esc(t.state)}" style="font-size:9px;color:${bad ? "#fca5a5" : "#71717a"};">${_esc(_trafficStatusText(t))}</span>`;
    }

    // The default A3 view (trip stats) has no room for the list: the Travel
    // Plan button carries a badge with the count and the nearest distance,
    // so live incidents are visible without a destination too.
    let _trafficBadge = "";

    function _trafficBadgeHtml(t) {
        const items = (t && typeof t === "object" && Array.isArray(t.items)) ? t.items : [];
        if (!items.length) return "";
        const near = items.reduce((m, it) => (typeof it.distance_km === "number"
            && Number.isFinite(it.distance_km) && (m === null || it.distance_km < m))
            ? it.distance_km : m, null);
        const dist = near === null ? "" : ` · ${near.toFixed(1).replace(".", ",")} km`;
        const label = _tr("trip_traffic_badge", "utrudnienia przed autem");
        return `<span data-trip-traffic-badge title="${_esc(label)}" aria-label="${_esc(label)}"
            style="display:inline-flex;align-items:center;gap:2px;margin-left:4px;padding:0 5px;border-radius:6px;background:#7f1d1d;color:#fecaca;letter-spacing:0;">
            <span class="material-symbols-outlined" style="font-size:13px;">warning</span>${items.length}${_esc(dist)}</span>`;
    }

    function _refreshTraffic(data) {
        const badge = _trafficBadgeHtml(data && data.traffic_alerts);
        if (badge !== _trafficBadge) {
            _trafficBadge = badge;
            _updateToggleButton();
        }
        const wrap = document.querySelector("[data-trip-traffic-wrap]");
        const box = document.querySelector("[data-trip-traffic]");
        if (!wrap || !box) return;
        const t = data && data.traffic_alerts;
        if (!t || typeof t !== "object") {
            wrap.style.display = "none";
            _trafficKey = null;
            return;
        }
        // The backoff countdown is in minutes: include the minute so the
        // text ticks without rebuilding on every 200 ms frame.
        const key = JSON.stringify([t, Math.floor(Date.now() / 60000)]);
        if (key === _trafficKey) return;
        _trafficKey = key;
        wrap.style.display = "";
        box.innerHTML = _trafficHtml(t);
    }

    function _injectToggleButton(host) {
        if (host.querySelector(".tp-toggle-btn")) return;
        // The button is placed inline, immediately to the left of the
        // fuel-consumption section header. Each theme template renders a
        // `.tp-toggle-anchor` slot at that location; we just fill it.
        // z-index keeps the button visible above the travel-plan overlay
        // so the user can always toggle back to live trip stats.
        const anchor = host.querySelector(".tp-toggle-anchor");
        if (!anchor) return;
        const btn = document.createElement("button");
        btn.className = "tp-toggle-btn";
        btn.type = "button";
        btn.style.cssText = [
            "position:relative",
            "z-index:50",
            "display:inline-flex",
            "align-items:center",
            "gap:6px",
            "padding:4px 10px",
            "border-radius:8px",
            "background:rgba(24,24,27,0.92)",
            "border:1px solid rgba(245,158,11,0.5)",
            "color:#f59e0b",
            "font-size:10px",
            "font-weight:800",
            "text-transform:uppercase",
            "letter-spacing:1px",
            "cursor:pointer",
            "box-shadow:0 1px 4px rgba(0,0,0,0.4)",
        ].join(";");
        btn.addEventListener("click", (e) => {
            e.preventDefault();
            e.stopPropagation();
            _toggleTravelPlan();
        });
        btn.addEventListener("touchend", (e) => {
            e.preventDefault();
            e.stopPropagation();
            _toggleTravelPlan();
        });
        anchor.innerHTML = "";
        anchor.appendChild(btn);
    }

    function _updateToggleButton() {
        const btn = document.querySelector(".tp-toggle-btn");
        if (!btn) return;
        if (travelPlanActive) {
            btn.innerHTML = `<span class="material-symbols-outlined" style="font-size:16px;">arrow_back</span>Trip Stats`;
        } else {
            btn.innerHTML = `<span class="material-symbols-outlined" style="font-size:16px;">route</span>Travel Plan${_trafficBadge}`;
        }
    }

    function _conditionIcon(cond) {
        const c = (cond || "").toLowerCase();
        if (c.includes("rain")) return "rainy";
        if (c.includes("storm") || c.includes("thunder")) return "thunderstorm";
        if (c.includes("snow")) return "ac_unit";
        if (c.includes("cloud")) return "cloud";
        if (c.includes("clear") || c.includes("sun")) return "wb_sunny";
        return "cloud_queue";
    }

    function _refreshTravelPlan(data) {
        // Only rerender when the plan *actually* changes. Otherwise the
        // 5 Hz WebSocket ticks would destroy the overlay DOM faster than
        // a touch tap can register on any of its buttons.
        if (!travelPlanActive) return;
        const key = _planKey(data);
        if (key === _lastPlanKey) return;
        _lastPlanKey = key;
        _renderTravelPlanOverlay(data);
    }

    function _searchDestination(query) {
        if (_searchDebounce) clearTimeout(_searchDebounce);
        if (!query || query.length < 2) {
            _searchResults = [];
            _searchError = null;
            _renderSearchResults();
            return;
        }
        _searchDebounce = setTimeout(async () => {
            try {
                const r = await fetch(`/api/trip/search?q=${encodeURIComponent(query)}`);
                const json = await r.json();
                _searchResults = (Array.isArray(json.results) ? json.results : []).slice(0, 5);
                _searchError = (json && typeof json.error === "string")
                    ? { error: json.error, http_code: Number.isInteger(json.http_code) ? json.http_code : null }
                    : null;
            } catch (e) {
                _searchResults = [];
                _searchError = { error: "network", http_code: null };
            }
            _renderSearchResults();
        }, 300);
    }

    function _renderSearchResults() {
        // Update only the search-results dropdown inside an already
        // rendered overlay; keeps the input focused and preserves
        // user-typed text.
        const overlay = document.querySelector(".travel-plan-overlay");
        if (!overlay) return;
        const container = overlay.querySelector(".tp-search-wrap");
        if (!container) return;
        let list = container.querySelector(".tp-search-results");
        if (list) list.remove();
        const prevErr = container.querySelector(".tp-search-error");
        if (prevErr) prevErr.remove();
        if (_searchResults.length === 0) {
            if (_searchError) {
                // The search uses the OpenWeatherMap key (geocoding), not ORS.
                const t = (k, d) => (typeof App !== "undefined" && App.t ? App.t(k, d) : d);
                const c = _searchError.http_code;
                let msg;
                if (_searchError.error === "no_key") msg = t("trip_search_no_key", "wyszukiwanie celu używa klucza OpenWeatherMap — wpisz BCM_OWM_API_KEY do /etc/bcm/bcm.env");
                else if (_searchError.error === "http" && (c === 401 || c === 403)) msg = t("trip_search_auth", "wyszukiwanie: błąd {code} — zły albo nieaktywny klucz OpenWeatherMap").replace("{code}", String(c));
                else if (_searchError.error === "http") msg = t("trip_search_http", "wyszukiwanie: błąd HTTP {code}").replace("{code}", c === null ? "?" : String(c));
                else msg = t("trip_search_network", "wyszukiwanie: brak połączenia (internet?)");
                const el = document.createElement("div");
                el.className = "tp-search-error";
                el.style.cssText = "margin-top:4px;font-size:10px;color:#fca5a5;";
                el.textContent = msg;
                container.appendChild(el);
            }
            return;
        }
        list = document.createElement("div");
        list.className = "tp-search-results";
        list.style.cssText = [
            "position:absolute",
            "top:44px",
            "left:0",
            "right:0",
            "background:#18181b",
            "border:1px solid #3f3f46",
            "border-radius:6px",
            "max-height:180px",
            "overflow:auto",
            "z-index:60",
        ].join(";");
        _searchResults.forEach((r, i) => {
            const item = document.createElement("div");
            item.className = "tp-result-item";
            item.dataset.idx = String(i);
            item.style.cssText = "padding:10px 14px;font-size:13px;color:#e4e4e7;cursor:pointer;border-bottom:1px solid #27272a;";
            item.textContent = `${r.name}${r.state ? ", " + r.state : ""}, ${r.country}`;
            item.addEventListener("click", () => _selectResult(i));
            item.addEventListener("touchend", (e) => {
                e.preventDefault();
                _selectResult(i);
            });
            list.appendChild(item);
        });
        container.appendChild(list);
    }

    async function _selectResult(idx) {
        const r = _searchResults[idx];
        if (!r) return;
        // A search still pending from the last keystroke (300 ms debounce)
        // would bring the suggestion list back after the pick.
        if (_searchDebounce) { clearTimeout(_searchDebounce); _searchDebounce = null; }
        _searchResults = [];
        _searchError = null;
        try {
            await fetch("/api/trip/destination", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({
                    lat: r.lat, lon: r.lon,
                    name: `${r.name}, ${r.country}`,
                }),
            });
        } catch (e) { /* ignore */ }
        _renderTravelPlanOverlay(DataStore.getAll());
    }

    async function _clearPlan() {
        try {
            await fetch("/api/trip/clear", { method: "POST" });
        } catch (e) { /* ignore */ }
        _renderTravelPlanOverlay(DataStore.getAll());
    }

    /** What the driving style is judged by: the ECU's consumption of the last
     *  half minute, without it the trip's average (NaN = neither). */
    function _styleL100(data) {
        const now = data.trip_style_l100;
        return typeof now === "number" && isFinite(now) ? now : parseFloat(_fmt(data.avg_consumption, 1));
    }

    /** The label follows the driving, so it changes without a new render. */
    function _updateStyle(data) {
        const p = _drivingProfile(_styleL100(data));
        const swap = (el, from, to) => {
            if (!el || el.classList.contains(to)) return;
            el.classList.remove(...from);
            el.classList.add(to);
        };
        const label = document.querySelector("[data-style-label]");
        if (!label) return;
        const colors = ["text-green-400", "text-blue-400", "text-amber-400", "text-red-400"];
        label.textContent = p.label;
        swap(label, colors, p.color);
        const icon = document.querySelector("[data-style-icon]");
        if (icon) icon.textContent = p.icon;
        swap(icon, colors, p.color);
        swap(document.querySelector("[data-style-box]"),
             ["bg-green-900/30", "bg-blue-900/30", "bg-amber-900/30", "bg-red-900/30"], p.bg);
    }

    /** Driving profile based on consumption */
    function _drivingProfile(avgCons) {
        const t = App.t.bind(App);
        // No consumption source (no refuel log yet): no verdict either.
        if (!isFinite(avgCons)) return { label: "—", color: "text-blue-400", bg: "bg-blue-900/30", icon: "speed" };
        if (avgCons < 5) return { label: t("eco"), color: "text-green-400", bg: "bg-green-900/30", icon: "eco" };
        if (avgCons < 7) return { label: t("normal"), color: "text-blue-400", bg: "bg-blue-900/30", icon: "speed" };
        if (avgCons < 10) return { label: t("dynamic"), color: "text-amber-400", bg: "bg-amber-900/30", icon: "bolt" };
        return { label: t("sport"), color: "text-red-400", bg: "bg-red-900/30", icon: "local_fire_department" };
    }

    function _renderHeritage(data) {
        const t = App.t.bind(App);
        const dist = _fmt(data.trip_distance || 0, 1);
        const avgSpd = _fmt(data.avg_speed || 0, 0);
        const time = data.trip_time || "0h 0m";
        const avgCons = _fmt(data.avg_consumption, 1);
        const instantCons = _instant(data);
        const range = _fmt(data.estimated_range, 0);
        const profile = _drivingProfile(_styleL100(data));

        return `<div class="screen-container bg-[#1a0f0a] text-zinc-100">
            ${AppBar.render("heritage", data)}
            <main class="content-area flex overflow-hidden">
                <!-- Left: Compact stats. min-h-0 overflow-y-auto on the
                     stacked side columns (here, A6 Modern, service, weather):
                     on 1540x720 the content area is 720 - 7rem (~563 px at
                     110 %, ~520 px at 140 %) while the column grows with the
                     root font, so it scrolls instead of clipping. -->
                <div class="w-[220px] p-4 flex flex-col gap-3 border-r border-amber-900/30 bg-[#221610] shrink-0 min-h-0 overflow-y-auto">
                    <h1 class="text-lg font-bold text-amber-500 uppercase tracking-wide amber-glow">${t("trip_title")}</h1>
                    <div class="p-3 rounded-lg bg-zinc-900/60 border border-zinc-800">
                        <p class="text-[9px] text-zinc-500 uppercase tracking-wider">${t("distance")}</p>
                        <p class="text-2xl font-bold text-amber-500 amber-glow"><span id="trip-dist">${dist}</span> <span class="text-xs text-zinc-500">km</span></p>
                    </div>
                    <div class="flex gap-2">
                        <div class="flex-1 p-2 rounded-lg bg-zinc-900/60 border border-zinc-800">
                            <p class="text-[8px] text-zinc-500 uppercase">${t("avg_speed")}</p>
                            <p class="text-lg font-bold text-zinc-200"><span id="trip-avg-speed">${avgSpd}</span> <span class="text-[9px] text-zinc-500">km/h</span></p>
                        </div>
                        <div class="flex-1 p-2 rounded-lg bg-zinc-900/60 border border-zinc-800">
                            <p class="text-[8px] text-zinc-500 uppercase">${t("time")}</p>
                            <p id="trip-time" class="text-lg font-bold text-zinc-200">${time}</p>
                        </div>
                    </div>
                    <div class="p-3 rounded-lg bg-zinc-900/60 border border-zinc-800">
                        <p class="text-[9px] text-zinc-500 uppercase tracking-wider">${t("avg_consumption")}</p>
                        <p class="text-2xl font-bold text-amber-500 amber-glow"><span id="trip-avg-cons">${avgCons}</span> <span class="text-xs text-zinc-500">L/100km</span></p>
                    </div>
                    <div data-style-box class="p-2 rounded-lg ${profile.bg} border border-zinc-800 flex items-center gap-2">
                        <span data-style-icon class="material-symbols-outlined ${profile.color}" style="font-size:20px;">${profile.icon}</span>
                        <div>
                            <p class="text-[8px] text-zinc-500 uppercase">${t("driving_style")}</p>
                            <p data-style-label class="text-sm font-bold ${profile.color}">${profile.label}</p>
                        </div>
                    </div>
                </div>
                <!-- Right: Chart with scale -->
                <div class="flex-1 p-4 flex flex-col bg-[#1a0f0a]">
                    <div class="flex justify-between items-center mb-2 gap-2">
                        <div class="flex items-center gap-2 min-w-0">
                            <span class="tp-toggle-anchor"></span>
                            ${_tabsHtml("heritage")}
                        </div>
                        <div class="flex items-center gap-2">
                            <span class="text-[9px] text-zinc-600">${t("instant_now", "Teraz")}:</span>
                            <span id="trip-instant" class="text-sm font-bold text-amber-500">${instantCons}</span>
                        </div>
                    </div>
                    <div class="flex-1 bg-zinc-900/50 rounded-xl border border-zinc-800 p-3" style="display:flex;flex-direction:column;min-height:0;">
                        ${_fuelPanelSlot(data, "heritage")}
                    </div>
                    <div class="flex justify-between items-center mt-2 px-1">
                        <span class="text-[9px] text-zinc-600">${t("est_range")}: <span id="trip-range" class="text-amber-500 font-bold">${range}</span> km</span>
                    </div>
                </div>
            </main>
            ${NavBar.render("heritage", "a3")}
        </div>`;
    }

    function _renderModern(data) {
        const t = App.t.bind(App);
        const dist = _fmt(data.trip_distance || 0, 1);
        const avgSpd = _fmt(data.avg_speed || 0, 0);
        const time = data.trip_time || "01:45";
        const avgCons = _fmt(data.avg_consumption, 1);
        const instantCons = _instant(data);
        const range = _fmt(data.estimated_range, 0);
        const profile = _drivingProfile(_styleL100(data));

        return `<div class="screen-container text-slate-900" style="background:#f8fafc;">
            ${AppBar.render("modern", data)}
            <main class="content-area p-4 overflow-hidden flex gap-3" style="background:#f1f5f9;">
                <!-- Left: Stats -->
                <div class="w-[200px] flex flex-col gap-2 shrink-0 min-h-0 overflow-y-auto">
                    <div class="bg-white rounded-xl p-3 shadow-sm border border-slate-200 flex-1 flex flex-col justify-between">
                        <div>
                            <span class="text-[9px] font-bold text-slate-400 uppercase tracking-wider">${t("trip_dist")}</span>
                            <h2 class="text-2xl font-extrabold text-[#005596]"><span id="trip-dist">${dist}</span> <span class="text-xs font-normal text-slate-500">km</span></h2>
                        </div>
                        <div class="flex justify-between mt-2">
                            <div><span class="text-[8px] font-bold text-slate-400 uppercase">${t("avg_speed")}</span><br><span id="trip-avg-speed" class="font-bold text-slate-700 text-sm">${avgSpd}</span> <span class="text-[9px]">km/h</span></div>
                            <div><span class="text-[8px] font-bold text-slate-400 uppercase">${t("time")}</span><br><span id="trip-time" class="font-bold text-slate-700 text-sm">${time}</span></div>
                        </div>
                    </div>
                    <div class="bg-[#005596] text-white rounded-xl p-3 shadow-md flex items-center justify-between">
                        <div>
                            <span class="text-[9px] font-bold text-white/70 uppercase">${t("avg_consumption")}</span>
                            <div class="text-xl font-bold"><span id="trip-avg-cons">${avgCons}</span> <span class="text-[9px] font-light">l/100km</span></div>
                        </div>
                        <span class="material-symbols-outlined text-2xl opacity-30">local_gas_station</span>
                    </div>
                    <div class="bg-white rounded-lg p-2 shadow-sm border border-slate-200 flex items-center gap-2">
                        <span data-style-icon class="material-symbols-outlined ${profile.color}" style="font-size:18px;">${profile.icon}</span>
                        <div>
                            <span class="text-[8px] font-bold text-slate-400 uppercase">${t("driving_style")}</span>
                            <p data-style-label class="text-xs font-bold ${profile.color}">${profile.label}</p>
                        </div>
                    </div>
                </div>
                <!-- Right: Graph with scale -->
                <div class="flex-1 bg-white rounded-xl shadow-sm border border-slate-200 p-3 flex flex-col">
                    <div class="flex justify-between items-center mb-2 gap-2">
                        <div class="flex items-center gap-2 min-w-0">
                            <span class="tp-toggle-anchor"></span>
                            ${_tabsHtml("modern")}
                        </div>
                        <span class="text-[9px] text-slate-500">${t("instant_now", "Teraz")}: <span id="trip-instant" class="font-bold text-slate-700">${instantCons}</span></span>
                    </div>
                    <div class="flex-1" style="display:flex;flex-direction:column;min-height:0;">
                        ${_fuelPanelSlot(data, "modern")}
                    </div>
                    <div class="flex justify-between mt-1 pt-1 border-t border-slate-100 text-[9px]">
                        <span class="text-slate-400">${t("est_range")}: <span id="trip-range" class="font-bold text-slate-700">${range}</span> km</span>
                    </div>
                </div>
            </main>
            ${NavBar.render("modern", "a3")}
        </div>`;
    }

    function _renderAutodelta(data) {
        const t = App.t.bind(App);
        const dist = _fmt(data.trip_distance || 0, 1);
        const avgSpd = _fmt(data.avg_speed || 0, 0);
        const time = data.trip_time || "01:54";
        const range = _fmt(data.estimated_range, 0);
        const avgCons = _fmt(data.avg_consumption, 1);
        const instantCons = _instant(data);
        const profile = _drivingProfile(_styleL100(data));

        return `<div class="screen-container bg-black text-white">
            ${AppBar.render("autodelta", data)}
            <main class="content-area px-4 py-2 flex flex-col">
                <!-- Header row -->
                <div class="flex justify-between items-center mb-2">
                    <div>
                        <h1 class="text-[#FF5F00] font-bold text-lg tracking-tight leading-none uppercase">${t("trip_analytics")}</h1>
                    </div>
                    <div class="flex items-center gap-3">
                        <div data-style-box class="px-2 py-1 rounded ${profile.bg} flex items-center gap-1">
                            <span data-style-icon class="material-symbols-outlined ${profile.color}" style="font-size:14px;">${profile.icon}</span>
                            <span data-style-label class="text-[10px] font-bold ${profile.color}">${profile.label}</span>
                        </div>
                        <span class="text-xl font-bold"><span id="trip-dist">${dist}</span> <span class="text-xs text-zinc-500">KM</span></span>
                    </div>
                </div>
                <!-- Main grid: chart + stats -->
                <div class="flex-1 flex gap-3 min-h-0">
                    <!-- Chart -->
                    <div class="flex-1 bg-zinc-900/50 rounded-xl border border-zinc-800 p-3 flex flex-col">
                        <div class="flex items-center gap-2 mb-1 min-w-0">
                            <span class="tp-toggle-anchor"></span>
                            ${_tabsHtml("autodelta")}
                        </div>
                        <div class="flex-1" style="display:flex;flex-direction:column;min-height:0;">
                            ${_fuelPanelSlot(data, "autodelta")}
                        </div>
                    </div>
                    <!-- Stats column -->
                    <div class="w-[180px] flex flex-col gap-2 shrink-0">
                        <div class="bg-zinc-900/50 rounded-xl border border-zinc-800 p-3 flex-1 flex flex-col justify-center">
                            <span class="text-[9px] text-zinc-500 font-bold uppercase tracking-widest">${t("avg_speed")}</span>
                            <span class="text-2xl font-bold text-white"><span id="trip-avg-speed">${avgSpd}</span> <span class="text-xs text-[#FF5F00]">KM/H</span></span>
                        </div>
                        <div class="bg-zinc-900/50 rounded-xl border border-zinc-800 p-3 flex-1 flex flex-col justify-center">
                            <span class="text-[9px] text-zinc-500 font-bold uppercase tracking-widest">${t("avg_consumption")}</span>
                            <span class="text-2xl font-bold text-white"><span id="trip-avg-cons">${avgCons}</span> <span class="text-xs text-[#FF5F00]">L/100</span></span>
                            <span class="text-[10px] text-zinc-500">${t("instant_now", "Teraz")}: <span id="trip-instant" class="font-bold text-zinc-300">${instantCons}</span></span>
                        </div>
                        <div class="bg-zinc-950 rounded-xl border border-[#FF5F00]/30 p-3 flex-1 flex items-center justify-between">
                            <div>
                                <span class="text-[9px] text-zinc-500 font-bold uppercase">${t("est_range")}</span>
                                <div class="text-xl font-bold"><span id="trip-range">${range}</span> <span class="text-xs text-[#FF5F00]">KM</span></div>
                            </div>
                            <span class="material-symbols-outlined text-[#FF5F00]" style="font-variation-settings:'FILL' 1;font-size:20px;">local_gas_station</span>
                        </div>
                        <div class="bg-zinc-900/50 rounded-xl border border-zinc-800 p-3 flex-1 flex flex-col justify-center">
                            <span class="text-[9px] text-zinc-500 font-bold uppercase tracking-widest">${t("drive_time")}</span>
                            <span id="trip-time" class="text-xl font-bold text-white">${time}</span>
                        </div>
                    </div>
                </div>
            </main>
            ${NavBar.render("autodelta", "a3")}
        </div>`;
    }

    // `_fuel`: the refuel-panel helpers for tests/js/trip_fuel_odo_smoke.js.
    return { render, update,
             _fuel: { sources: _fuelSources, panelHtml: _fuelPanelHtml,
                      openOdometerForm: _openOdometerForm, openManualForm: _openManualForm } };
})());
