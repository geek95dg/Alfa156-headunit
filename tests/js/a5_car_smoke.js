// screens/a5_car.js A5 "Auto" (the 156 render with tiles and tyre badges)
// for tests/test_frontend_gestures.py. Checked in a node vm with DOM stubs:
//  - carFor(): one paint per theme / skin, rosso for anything unknown;
//  - tileView(): coolant / battery / oil / service from data.live through
//    Live ("—" + "brak danych" without a reading, never a placeholder),
//    the service tile from data.service_plan, overdue → "bad";
//  - ServiceForm (screens/service_form.js): field values, texts, markup;
//  - tyreView(): FL/FR/RL/RR → LP/PP/LT/PT, < 2,0 bar warn, < 1,6 bad, the
//    worst tyre for the alert chip, nothing without TPMS;
//  - render + update on stub elements: wheel data-level (the red wheel),
//    badge texts, the alert chip; the render path is fixed per paint;
//  - service.js hands A5 to this module for every theme in CAR_THEMES and
//    keeps the classic cards otherwise.
// Plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const same = (a, b, msg) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b), msg);
const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
const els = {};
const screens = {};
function el(id) {
    if (!els[id]) {
        const attrs = {};
        els[id] = { id, textContent: "", style: {}, innerHTML: "", hidden: false,
                    getAttribute: (k) => (k in attrs ? attrs[k] : null),
                    setAttribute: (k, v) => { attrs[k] = String(v); } };
    }
    return els[id];
}
const host = { _h: "", get innerHTML() { return this._h; },
               set innerHTML(h) { this._h = h; for (const k of Object.keys(els)) delete els[k]; } };
const sandbox = {
    console, Math, Number, Array, Object, String, JSON, Date,
    App: { registerScreen(n, impl) { screens[n] = impl; }, navigateTo() {}, t: (k, d) => d,
           getLang: () => "pl", getBaseTheme: () => "heritage" },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
    document: { getElementById: (id) => (/^a5c-/.test(id) ? el(id) : null), documentElement: null },
};
vm.createContext(sandbox);
for (const f of ["components/live.js", "screens/service_form.js", "screens/a5_car.js", "screens/service.js"]) {
    vm.runInContext(fs.readFileSync(path.join(WEB, f), "utf8"), sandbox, { filename: f });
}
vm.runInContext("this.Live = Live; this.A5Car = A5Car; this.ServiceForm = ServiceForm;", sandbox);
const C = sandbox.A5Car;

// ── paints ───────────────────────────────────────────────────────────────
same(["heritage", "modern", "autodelta", "cannocchiale", "studio", "corsa", "neon", "__proto__"].map(C.carFor),
     ["rosso", "bianco", "nero", "argento", "blucosmo", "grigio", "rosso", "rosso"]);
for (const car of Object.values(C.CARS)) {
    assert.ok(fs.existsSync(path.join(WEB, "..", "assets", "cars", `alfa156_${car}.webp`)), car);
}

// ── tiles ────────────────────────────────────────────────────────────────
const live = (o) => ({ live: o });
let v = C.tileView(live({ coolant: { v: 88, src: "obd" } }), "engine");
same([v.value, v.unit, v.level, v.note], ["88", "°C", "ok", "w normie · OBD"]);
v = C.tileView(live({ coolant: { v: 112, src: "obd" } }), "engine");
assert.strictEqual(v.level, "bad");
v = C.tileView(live({ battery_v: { v: 14.1, src: "batt" } }), "battery");
same([v.value, v.unit], ["14,1", "V"]);
v = C.tileView(live({ oil_pressure: { v: 3.2, src: "obd" } }), "oil");
same([v.value, v.unit], ["3,2", "bar"], "oil pressure when no level");
for (const id of ["engine", "battery", "oil"]) {
    v = C.tileView({}, id);
    same([v.value, v.note, v.level], ["—", "brak danych", "none"], id);
    assert.strictEqual(C.tileView(live({ coolant: { v: "88" }, battery_v: { v: null } }), id).value, "—", id);
}
v = C.tileView({}, "service");
same([v.value, v.note], ["—", "dotknij i wpisz ostatni serwis"]);
const due = (o) => ({ service_plan: { items: [{ id: "oil", level: "ok", by: "km", km_left: 8200, days_left: 200, ...o }] } });
v = C.tileView(due({}), "service");
same([v.value, v.unit, v.note, v.level], ["8200", "km", "Olej i filtry", "ok"]);
v = C.tileView(due({ by: "days", days_left: 12, level: "soon" }), "service");
same([v.value, v.unit, v.level], ["12", "dni", "warn"], "time runs out first");
v = C.tileView(due({ km_left: -300, level: "over" }), "service");
same([v.value, v.level, v.note], ["-300", "bad", "Olej i filtry · po terminie"]);

// ── the form ─────────────────────────────────────────────────────────────
const F = sandbox.ServiceForm;
const NOW = 1.8e12;
const PLAN = { odometer: 262206, items: [{ id: "oil", level: "ok", km_left: 8200, days_left: 200,
    last_km: 255406, last_ts: NOW / 1000 - 91 * 86400, every_km: 15000, every_months: 12 }] };
same(F.values(PLAN, "oil", NOW), { last_km: "255406", months_ago: "3", every_km: "15000", every_months: "12" });
same(F.values(PLAN, "belt", NOW), { last_km: "", months_ago: "", every_km: "120000", every_months: "60" });
assert.strictEqual(F.leftText(PLAN.items[0]), "8 200 km · 200 dni");
assert.strictEqual(F.leftText({ level: "over", km_left: -1300, days_left: 5 }), "po terminie o 1 300 km");
let f = F.html(PLAN, "oil", NOW);
assert.ok(f.includes("262 206 km") && f.includes('data-svc="now"') && f.includes('value="255406"'), f);
f = F.html({}, "belt", NOW);
assert.ok(f.includes("Nie znam stanu licznika") && !f.includes('data-svc="now"') && f.includes("jeszcze nie wpisane"), f);

// ── engine warnings on the chip ──────────────────────────────────────────
assert.strictEqual(C.engineAlert({}), null);
same(C.engineAlert({ engine_alerts: [{ severity: "danger", title: "Silnik się przegrzewa" },
                                     { severity: "warning", title: "Słabe ładowanie" }] }),
     { title: "Silnik się przegrzewa", level: "bad", note: "+1" });
v = C.tileView({}, "dtc");
same([v.value, v.note], ["—", "naciśnij Odczytaj kody"]);

// ── fault codes window ───────────────────────────────────────────────────
const EGR = { code: "P0401", name: "EGR: <b>", desc: "EGR flow", help: "Zawór", cause: "brak sygnału", state: "present" };
let w = C.codesHtml([EGR], {});
assert.ok(w.includes("P0401") && w.includes("EGR: &lt;b&gt;") && w.includes("jest teraz") && w.includes("brak sygnału. Zawór"), w);
assert.ok(w.includes('data-dtc="ask"') && !w.includes('data-dtc="clear"'), "clearing asks first");
w = C.codesHtml([EGR], { confirm: true });
assert.ok(w.includes('data-dtc="clear"') && w.includes('data-dtc="cancel"'), w);
assert.ok(C.codesHtml([EGR], { cleared: true }).includes("wróciły od razu"));
w = C.codesHtml([], { cleared: true });
assert.ok(w.includes("Brak kodów błędów") && w.includes("Kody wyczyszczone") && !w.includes('data-dtc="ask"'), w);
w = C.codesHtml(null, { msg: ["dtc_err_link", "Sterownik nie odpowiada."] });
assert.ok(w.includes("nie odpowiada") && !w.includes("Brak kodów"), "an error is not 'no codes'");
assert.ok(C.codesHtml([EGR], { busy: true }).includes("disabled"));

// ── tyres ────────────────────────────────────────────────────────────────
let tv = C.tyreView(live({ tpms: { v: [1.5, 2.3, 1.9, 2.3], src: "tpms" } }));
same(tv.tyres.map((t) => [t.label, t.value, t.level]),
     [["LP", "1,5", "bad"], ["PP", "2,3", "ok"], ["LT", "1,9", "warn"], ["PT", "2,3", "ok"]]);
same([tv.worst.k, tv.worst.level], ["fl", "bad"]);
tv = C.tyreView(live({ tpms: { v: [2.3, 2.3, 2.2, 2.3] } }));
assert.strictEqual(tv.worst, null);
tv = C.tyreView({});
same(tv.tyres.map((t) => t.level), ["none", "none", "none", "none"]);
assert.strictEqual(C.tyreView(live({ tpms: { v: [2, 2, "x", 2] } })).tyres[0].level, "none", "garbage → none");

// ── render + update ──────────────────────────────────────────────────────
C.render(host, "corsa", {});
assert.ok(host.innerHTML.includes('data-a5-layout="car"'));
assert.ok(host.innerHTML.includes('href="/assets/cars/alfa156_grigio.webp"'));
assert.ok(host.innerHTML.includes('id="a5c-wheel-fl"') && host.innerHTML.includes('id="a5c-wheel-rl"'));
assert.strictEqual(el("a5c-wheel-fl").getAttribute("data-level"), "none");
assert.strictEqual(el("a5c-alert").hidden, true);
C.update(live({ tpms: { v: [2.3, 2.3, 1.5, 2.3], src: "tpms" }, coolant: { v: 90, src: "gauge" } }));
assert.strictEqual(el("a5c-wheel-rl").getAttribute("data-level"), "bad", "rear wheel red");
assert.strictEqual(el("a5c-wheel-fl").getAttribute("data-level"), "ok");
assert.strictEqual(el("a5c-tyre-rl-val").textContent, "1,5");
assert.strictEqual(el("a5c-tyre-rl").getAttribute("data-level"), "bad");
assert.strictEqual(el("a5c-alert").hidden, false);
assert.strictEqual(el("a5c-alert-val").textContent, "LT 1,5 bar");
assert.strictEqual(el("a5c-engine-val").textContent, "90");
// Only fixed handlers in the markup.
const handlers = host.innerHTML.match(/\son[a-z]+="[^"]*"/g) || [];
same(handlers, [' onclick="ServiceForm.open()"', ' onclick="A5Car.readCodes()"',
                ' onclick="EngineWarnings.open()"']);

// ── service.js dispatch ──────────────────────────────────────────────────
const A5 = screens.a5;
same(A5.skins, ["cannocchiale", "studio", "corsa"]);
for (const th of ["heritage", "modern", "autodelta", "cannocchiale", "studio", "corsa"]) {
    A5.render(host, th, {});
    assert.ok(host.innerHTML.includes('data-a5-layout="car"'), th);
    A5.update({});
    A5.unmount();
}
A5.render(host, "neon", {});
assert.ok(!host.innerHTML.includes("data-a5-layout"), "unknown theme → classic cards");

process.stdout.write("ok\n");
