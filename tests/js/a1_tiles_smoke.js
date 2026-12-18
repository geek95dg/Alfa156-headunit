// screens/a1_tiles.js A1 "Plansza kafelków" (skin studio) for
// tests/test_frontend_gestures.py. Checked in a node vm with DOM stubs:
//  - the pure views: payload → value / unit / note / level of each tile.
//    Fuel and coolant follow A1Cannocchiale's dial model (range km,
//    reserve "bad", stale "?", no source "—"); range segments light up by
//    the percentage (3 % still lights one). Outside: an icing alert or
//    ≤ 3 °C turns the tile "ice". Consumption from the refuel log, battery
//    with amber below 11,8 V, the current trip, tomorrow's forecast (demo
//    data is no forecast), the phone. Every tile without data: "—" and
//    "brak danych", never a made-up default;
//  - render + apply on stub elements (texts, data-level, segments, the
//    coolant marker);
//  - phone metadata (untrusted AVRCP text) is escaped in the markup and
//    the only inline handlers are the fixed App.navigateTo / MediaPlayer
//    calls.
// Plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const same = (a, b, msg) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b), msg);
const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
const els = {};
let lang = "pl";
function el(id) {
    if (!els[id]) {
        const attrs = {};
        els[id] = { id, textContent: "", style: {}, innerHTML: "",
                    getAttribute: (k) => (k in attrs ? attrs[k] : null),
                    setAttribute: (k, v) => { attrs[k] = String(v); } };
    }
    return els[id];
}
const host = {
    _h: "",
    get innerHTML() { return this._h; },
    set innerHTML(h) { this._h = h; for (const k of Object.keys(els)) delete els[k]; },
};
const sandbox = {
    console, Math, Number, Array, Object, String, JSON, Date,
    App: { registerScreen() {}, navigateTo() {}, t: (k, d) => d, getLang: () => lang,
           getBaseTheme: () => "modern" },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
    document: { getElementById: (id) => (/^(a1t-|media-)/.test(id) ? el(id) : null), activeElement: null },
};
vm.createContext(sandbox);
for (const f of ["components/media-player.js", "screens/a1_cannocchiale.js", "screens/a1_tiles.js"]) {
    vm.runInContext(fs.readFileSync(path.join(WEB, f), "utf8"), sandbox, { filename: f });
}
vm.runInContext("this.MediaPlayer = MediaPlayer; this.T = A1Tiles;", sandbox);
const T = sandbox.T;

const F = (pct, extra) => ({ a1_gauges: { fuel: Object.assign({ source: "sensor", pct, litres: 63 * pct / 100,
                                                              reserve_pct: 12.7, amber_pct: 24.7 }, extra || {}) } });

// ── fuel ─────────────────────────────────────────────────────────────────
let v = T.fuelView(F(62, { range_km: 630 }));
same([v.value, v.unit, v.level, v.segs], ["630", "km", "ok", 7]);
assert.ok(v.note.startsWith("62 %"), v.note);
v = T.fuelView(F(9, { range_km: 90 }));
same([v.value, v.level, v.segs], ["90", "bad", 1]);
assert.ok(v.note.includes("rezerwa"), v.note);
assert.strictEqual(T.fuelView(F(3)).segs, 1, "3 % still lights one segment");
v = T.fuelView(F(50));
same([v.value, v.unit], ["50", "%"], "no range → the percentage");
v = T.fuelView({ a1_gauges: { fuel: { source: "stale", pct: 40 } } });
same([v.value, v.level, v.segs], ["?", "warn", 0]);
for (const d of [undefined, null, {}, { a1_gauges: null }, { a1_gauges: { fuel: { source: "none", pct: 50 } } }]) {
    v = T.fuelView(d);
    same([v.value, v.note, v.level, v.segs], ["—", "brak danych", "none", 0], JSON.stringify(d));
}

// ── coolant ──────────────────────────────────────────────────────────────
v = T.coolantView({ a1_gauges: { coolant: { source: "sensor", c: 90 } } });
same([v.value, v.unit, v.level, v.note, v.pos], ["90", "°C", "ok", "w normie", 50]);
v = T.coolantView({ a1_gauges: { coolant: { source: "sensor", c: 112 } } });
same([v.level, v.note], ["bad", "przegrzanie!"]);
v = T.coolantView({});
same([v.value, v.level, v.pos], ["—", "none", null]);

// ── outside ──────────────────────────────────────────────────────────────
v = T.outsideView({ ext_temp: 12.4 });
same([v.value, v.unit, v.level], ["12", "°C", ""]);
v = T.outsideView({ ext_temp: 2 });
same([v.level, v.note], ["ice", "możliwa gołoledź"]);
v = T.outsideView({ ext_temp: 5, weather_alerts: [{ kind: "icing", severity: "warn", title: "Gołoledź od 22:00" }] });
same([v.level, v.note], ["ice", "Gołoledź od 22:00"]);
v = T.outsideView({ ext_temp: 18, ext_temp_src: "weather" });
assert.strictEqual(v.note, "z pogody");
v = T.outsideView({ ext_temp: null });
same([v.value, v.level], ["—", "none"]);
assert.strictEqual(T.outsideView({ ext_temp: "5" }).value, "—", "a string is no reading");

// ── consumption / battery / trip ─────────────────────────────────────────
v = T.consumptionView({ fuel_log: { avg_l100_effective: 6.24, count: 12 } });
same([v.value, v.unit, v.note], ["6,2", "l/100", "z 12 tankowań"]);
assert.strictEqual(T.consumptionView({ fuel_log: { enabled: true } }).value, "—");
v = T.batteryView({ live: { battery_v: { v: 14.1, src: "adc" } } });
same([v.value, v.unit, v.level, v.note], ["14,1", "V", "", "ładowanie w normie"]);
same([T.batteryView({ live: { battery_v: { v: 12.4 } } }).note], ["bez ładowania"]);
v = T.batteryView({ live: { battery_v: { v: 11.5 } } });
same([v.level, v.note], ["warn", "niskie napięcie"]);
assert.strictEqual(T.batteryView({ battery_voltage: 12.6 }).value, "—");
v = T.tripView({ trip_distance: 47.25, trip_time: "00:58:10" });
same([v.value, v.unit, v.note], ["47,3", "km", "00:58:10"]);
assert.strictEqual(T.tripView({ trip_distance: 412.4 }).value, "412");
assert.strictEqual(T.tripView({ trip_distance: 3, trip_time: "<b>" }).note, "", "odd trip_time dropped");
assert.strictEqual(T.tripView({}).value, "—");
lang = "en";
assert.strictEqual(T.tripView({ trip_distance: 47.25 }).value, "47.3");
lang = "pl";

// ── forecast / phone ─────────────────────────────────────────────────────
const fc = [{ day: "Today", high: 4, low: -1, icon: "13d" }, { day: "Tuesday", high: 6.4, low: 1, icon: "10d" }];
v = T.forecastView({ weather_forecast: fc });
same([v.value, v.unit, v.glyph, v.note], ["6", "°C", "rainy", "TUE · min 1°"]);
assert.strictEqual(T.forecastView({ weather_forecast: [fc[0]] }).note, "DZIŚ · min -1°");
assert.strictEqual(T.forecastView({ weather_forecast: fc, weather_status: { source: "demo" } }).value, "—");
assert.strictEqual(T.forecastView({ weather_forecast: [{ day: "x", icon: "<b>" }] }).value, "—");
assert.strictEqual(T.forecastView({ weather_forecast: [{ day: "Wed", high: 3, icon: "zz" }] }).glyph,
                   "partly_cloudy_day");
v = T.phoneView({ phone_status: { available: true, battery_pct: 78, signal_pct: 100 } });
same([v.value, v.unit, v.note], ["78", "%", "bateria · sygnał 4/4"]);
assert.strictEqual(T.phoneView({ phone_status: { available: false } }).value, "—");
assert.strictEqual(T.phoneView({ phone_status: { available: true, battery_pct: 10 } }).level, "warn");

// ── render + apply ───────────────────────────────────────────────────────
T.render(host, "studio", {});
assert.ok(host.innerHTML.includes('data-a1-layout="tiles"'));
for (const id of ["a1t-fuel", "a1-media", "a1t-coolant", "a1t-outside", "a1t-l100", "a1t-batt",
                  "a1t-trip", "a1t-fc", "a1t-phone"]) {
    assert.ok(host.innerHTML.includes(`id="${id}"`), id);
}
assert.strictEqual(el("a1t-fuel-val").textContent, "—");
assert.strictEqual(el("a1t-fuel").getAttribute("data-level"), "none");
assert.strictEqual(el("a1t-coolant-mark").getAttribute("data-hidden"), "1");
T.update(Object.assign(F(62, { range_km: 630 }), {
    a1_gauges: { fuel: F(62, { range_km: 630 }).a1_gauges.fuel, coolant: { source: "sensor", c: 90 } },
    ext_temp: 2, live: { battery_v: { v: 14.1 } }, bt_media_title: "Song", bt_media_playing: true,
}));
assert.strictEqual(el("a1t-fuel-val").textContent, "630");
assert.strictEqual(el("a1t-fuel-unit").textContent, "km");
assert.strictEqual(el("a1t-seg-6").getAttribute("data-on"), "1");
assert.strictEqual(el("a1t-seg-7").getAttribute("data-on"), "0");
assert.strictEqual(el("a1t-coolant-val").textContent, "90");
assert.strictEqual(el("a1t-coolant-mark").style.left, "50.0%");
assert.strictEqual(el("a1t-outside").getAttribute("data-level"), "ice");
assert.strictEqual(el("a1t-batt-val").textContent, "14,1");
assert.strictEqual(el("media-title").textContent, "Song");
assert.strictEqual(el("media-playpause").textContent, "pause");

// ── escaping and inline handlers ─────────────────────────────────────────
const html = T.html({ bt_media_title: "<img src=x onerror=alert(1)>", bt_media_artist: '"><script>x</script>' });
assert.ok(!html.includes("<img") && html.includes("&lt;img") && !html.includes("<script"), "escaped");
const handlers = html.match(/\son[a-z]+="[^"]*"/g) || [];
assert.ok(handlers.length >= 10, "tiles and media buttons have handlers");
for (const h of handlers) {
    assert.ok(/^ onclick="(App\.navigateTo\('[a-z0-9]+'\)|MediaPlayer\.cmd\('[a-z]+', event\)|MediaSource\.pick\(event\))"$/.test(h), h);
}

process.stdout.write("ok\n");
