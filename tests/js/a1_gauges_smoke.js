// screens/main.js A1 side bars for tests/test_frontend_gestures.py: the pure
// view() that maps data.a1_gauges to fill / colour / text, and the HTML the
// three themes render. Checked: no source → grey "brak danych" and an empty
// bar (never the old 50 % / 0 °C payload defaults); fuel levels (below the
// reserve "bad" + "rezerwa", below reserve + 12 "warn", else "ok"); the
// refuel-log estimate is marked "szac." with litres; demo data is marked
// "demo"; coolant levels (< 60 °C cold, < 80 warming, 80–100 ok, 100–105
// warn, > 105 bad + "przegrzanie!") and the 40–130 °C bar scale; thresholds
// from the payload (config a1_gauges.*) override the defaults; garbage.
// Plain node + assert in a vm with DOM stubs. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
const screens = {};
const els = {};
function el(id) {
    if (!els[id]) {
        const attrs = {};
        els[id] = { id, textContent: "", style: {},
                    getAttribute: (k) => (k in attrs ? attrs[k] : null),
                    setAttribute: (k, v) => { attrs[k] = String(v); } };
    }
    return els[id];
}
const sandbox = {
    console, Math, Number, Array, Object, String, JSON, Date, setTimeout, clearTimeout,
    App: { registerScreen(name, impl) { screens[name] = impl; }, navigateTo() {},
           t: (k, d) => d },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
    MediaPlayer: { renderHeritage: () => "", renderModern: () => "", renderAutodelta: () => "" },
    document: { getElementById: (id) => (id.startsWith("a1-") ? el(id) : null), activeElement: null },
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
};
sandbox.window = { devicePixelRatio: 1 };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "main.js"), "utf8"), sandbox,
                { filename: "main.js" });
const A1 = screens.a1;
const view = A1._gauges.view;

// ── no source ────────────────────────────────────────────────────────────
for (const g of [undefined, null, {}, { source: "none", pct: 50 }, { source: "sensor" },
                 { source: "sensor", pct: "50" }, { source: "sensor", pct: NaN }]) {
    const v = view("fuel", g);
    assert.strictEqual(v.state, "none", JSON.stringify(g));
    assert.strictEqual(v.fill, 0);
    assert.strictEqual(v.value, "—");
    assert.strictEqual(v.note, "brak danych");
}
for (const g of [undefined, {}, { source: "none", c: 90 }, { source: "sensor", c: null }]) {
    const v = view("coolant", g);
    assert.strictEqual(v.state, "none");
    assert.strictEqual(v.value, "—");
}

// ── fuel ─────────────────────────────────────────────────────────────────
let v = view("fuel", { source: "sensor", pct: 62 });
assert.deepStrictEqual([v.fill, v.value, v.note, v.state, v.level], [62, "62%", "", "ok", "ok"]);
v = view("fuel", { source: "sensor", pct: 20 });
assert.strictEqual(v.level, "warn", "amber below 27 % (15 + 12)");
v = view("fuel", { source: "sensor", pct: 10 });
assert.deepStrictEqual([v.level, v.state, v.note], ["bad", "low", "rezerwa"]);
v = view("fuel", { source: "sensor", pct: 14 });
assert.deepStrictEqual([v.level, v.state], ["bad", "low"]);
// amber_pct from the payload (reserve + config margin)
v = view("fuel", { source: "sensor", pct: 30, reserve_pct: 12.7, amber_pct: 32.7 });
assert.strictEqual(v.level, "warn");
v = view("fuel", { source: "sensor", pct: 30, reserve_pct: 12.7, amber_pct: 5 });
assert.strictEqual(v.level, "ok", "amber below the reserve is nonsense → 12.7 + 12");
assert.strictEqual(view("fuel", { source: "stale" }).level, "none");
v = view("fuel", { source: "sensor", pct: 140 });
assert.strictEqual(v.fill, 100, "clamped");
v = view("fuel", { source: "estimate", pct: 40, litres: 23.4 });
assert.strictEqual(v.note, "szac. 23 l");
assert.strictEqual(v.estimate, true);
// Stale log: "?" — "wpisz licznik", or, with no odometer at the last full
// fill (readings cannot fix it), "licznik przy tankowaniu".
v = view("fuel", { source: "stale", pct: null });
assert.strictEqual(v.value, "?");
assert.strictEqual(v.note, "wpisz licznik");
v = view("fuel", { source: "stale", pct: null, reason: "no_fill_odometer" });
assert.strictEqual(v.note, "licznik przy tankowaniu");
v = view("fuel", { source: "demo", pct: 50 });
assert.strictEqual(v.note, "demo");

// ── coolant ──────────────────────────────────────────────────────────────
const zone = (c) => view("coolant", { source: "sensor", c });
assert.deepStrictEqual([zone(30).level, zone(30).state], ["cold", "cold"]);
assert.strictEqual(zone(59).level, "cold");
assert.strictEqual(zone(70).level, "warming");
assert.deepStrictEqual([zone(90).level, zone(90).state, zone(90).value], ["ok", "ok", "90°"]);
assert.strictEqual(zone(90).note, "");
assert.strictEqual(zone(100).level, "ok");
assert.deepStrictEqual([zone(103).level, zone(103).state], ["warn", "warm"]);
assert.deepStrictEqual([zone(106).level, zone(106).state, zone(106).note], ["bad", "hot", "przegrzanie!"]);
assert.strictEqual(zone(110).note, "przegrzanie!", "critical is never colour-only");
// thresholds from the payload (config a1_gauges.coolant)
const zc = (c, zones) => view("coolant", { source: "sensor", c, zones });
const Z95 = { cold: 60, warming: 80, warn: 95, hot: 105 };
assert.strictEqual(zc(97, Z95).level, "warn", "warn 95 → 97 °C amber");
assert.strictEqual(zc(97).level, "ok", "old payload without zones → defaults");
assert.strictEqual(zc(97, { cold: 60, warming: 80, warn: 110, hot: 105 }).level, "ok",
                   "non-increasing zones → defaults");
assert.strictEqual(zc(97, { cold: "x" }).level, "ok");
assert.strictEqual(JSON.stringify(A1._gauges.COOLANT_ZONES), JSON.stringify({ cold: 60, warming: 80, warn: 100, hot: 105 }));
assert.strictEqual(zone(40).fill, 0);
assert.strictEqual(zone(130).fill, 100);
assert.ok(Math.abs(zone(85).fill - 50) < 1e-9, "85 °C is mid-scale");
assert.strictEqual(zone(-20).fill, 0, "clamped low");
assert.strictEqual(view("coolant", { source: "demo", c: 88 }).note, "demo");
// the gauge tap (Pro Micro, until OBD): marked, approximate with one point
assert.strictEqual(view("coolant", { source: "gauge", c: 88 }).note, "wskaźnik");
assert.strictEqual(view("coolant", { source: "gauge", c: 70, approx: true }).note, "wskaźnik · przybl.");
assert.strictEqual(view("coolant", { source: "gauge", c: 110 }).state, "hot");
// Critical: the word alone, so the note never wraps to a third line and
// moves the bar at the moment it turns red (1024x600, browser smoke).
assert.strictEqual(view("coolant", { source: "gauge", c: 110, approx: true }).note,
                   "przegrzanie!");

// ── HTML in all three themes + live apply ────────────────────────────────
for (const theme of ["heritage", "modern", "autodelta"]) {
    const c = { innerHTML: "" };
    A1.render(c, theme, {});
    for (const kind of ["fuel", "coolant"]) {
        assert.ok(c.innerHTML.includes(`id="a1-${kind}-gauge"`), `${theme}: ${kind} bar`);
        assert.ok(c.innerHTML.includes(`id="a1-${kind}-fill"`));
    }
    assert.ok(c.innerHTML.indexOf("a1-fuel-gauge") < c.innerHTML.indexOf("a1-coolant-gauge"),
              "fuel left, coolant right");
}
// Payload without a1_gauges (old backend): grey, never 50 %.
A1.update({ fuel_level: 50, coolant_temp: 0 }, "heritage");
assert.strictEqual(el("a1-fuel-val").textContent, "—");
assert.strictEqual(el("a1-fuel-fill").style.height, "0.0%");
assert.strictEqual(el("a1-coolant-note").textContent, "brak danych");
A1.update({ a1_gauges: { fuel: { source: "sensor", pct: 10 }, coolant: { source: "sensor", c: 110 } } },
          "heritage");
assert.strictEqual(el("a1-fuel-val").textContent, "10%");
assert.strictEqual(el("a1-fuel-fill").style.height, "10.0%");
assert.strictEqual(el("a1-fuel-fill").style.backgroundColor, "var(--gauge-bad)");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-state"), "low");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-level"), "bad");
assert.strictEqual(el("a1-fuel-icon").style.color, "var(--gauge-bad-text)");
assert.strictEqual(el("a1-fuel-val").style.color, "var(--gauge-bad-text)");
assert.strictEqual(el("a1-coolant-val").textContent, "110°");
assert.strictEqual(el("a1-coolant-gauge").getAttribute("data-state"), "hot");
assert.strictEqual(el("a1-coolant-note").textContent, "przegrzanie!");
// back to normal: green fill and icon, value text in the theme colour
A1.update({ a1_gauges: { fuel: { source: "sensor", pct: 60 }, coolant: { source: "sensor", c: 90 } } },
          "heritage");
assert.strictEqual(el("a1-fuel-fill").style.backgroundColor, "var(--gauge-ok)");
assert.strictEqual(el("a1-fuel-icon").style.color, "var(--gauge-ok-text)");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-level"), "ok");
assert.strictEqual(el("a1-coolant-fill").style.backgroundColor, "var(--gauge-ok)");

// Reserve from the payload (8 of 63 l ≈ 12.7 %): red below it, "rezerwa".
v = view("fuel", { source: "estimate", pct: 12, litres: 7.6, reserve_pct: 12.7 });
assert.deepStrictEqual([v.level, v.state, v.low], ["bad", "low", 12.7]);
assert.ok(v.note.startsWith("rezerwa"), v.note);
v = view("fuel", { source: "sensor", pct: 14, reserve_pct: 12.7 });
assert.deepStrictEqual([v.level, v.state], ["warn", "ok"], "amber within 12 points above");
v = view("fuel", { source: "sensor", pct: 26, reserve_pct: 12.7 });
assert.strictEqual(v.level, "ok");
v = view("fuel", { source: "sensor", pct: 14, reserve_pct: 999 });
assert.strictEqual(v.low, 15, "nonsense reserve → 15 %");

process.stdout.write("ok\n");
