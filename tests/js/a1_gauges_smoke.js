// screens/main.js A1 side gauges for tests/test_frontend_gestures.py: the pure
// view() that maps data.a1_gauges to fill / colour / text, model() (the scale
// every renderer draws), the renderer per theme (heritage arc, modern ring,
// autodelta tube) with its SVG and live updates, the fuel range text
// ("zasięg ~N km", "· szac." when approximate). Checked: no source → grey "brak danych" and an empty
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
let rebuilt = 0;
function el(id) {
    if (!els[id]) {
        const attrs = {};
        const e = { id, textContent: "", style: {}, innerHTML: "", parentNode: {},
                    getAttribute: (k) => (k in attrs ? attrs[k] : null),
                    setAttribute: (k, v) => { attrs[k] = String(v); } };
        // A gauge root replaced by apply(data, theme): take the new tag's
        // data-* attributes and forget its children (rebuilt from scratch).
        Object.defineProperty(e, "outerHTML", {
            get: () => "",
            set: (html) => {
                rebuilt++;
                const tag = html.slice(0, html.indexOf(">"));
                for (const m of tag.matchAll(/(data-[\w-]+)="([^"]*)"/g)) attrs[m[1]] = m[2];
                const pre = id.replace(/gauge$/, "");
                for (const k of Object.keys(els)) if (k !== id && k.startsWith(pre)) delete els[k];
            },
        });
        els[id] = e;
    }
    return els[id];
}
// A render target: like the DOM, the new markup replaces every a1-* element
// and the gauge roots carry the attributes of their tags.
function screen() {
    let html = "";
    return {
        get innerHTML() { return html; },
        set innerHTML(h) {
            html = h;
            for (const k of Object.keys(els)) delete els[k];
            for (const m of h.matchAll(/<div id="(a1-\w+-gauge)"([^>]*)>/g)) {
                const e = el(m[1]);
                for (const a of m[2].matchAll(/(data-[\w-]+)="([^"]*)"/g)) e.setAttribute(a[1], a[2]);
            }
        },
    };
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

// ── fuel range text (computed by web_viewer.a1_fuel_range) ────────────────
v = view("fuel", { source: "sensor", pct: 62, range_km: 630, range_basis: "log" });
assert.strictEqual(v.range, "zasięg ~630 km");
v = view("fuel", { source: "estimate", pct: 40, litres: 23.4, range_km: 330, range_approx: true });
assert.strictEqual(v.range, "zasięg ~330 km · szac.");
assert.strictEqual(view("fuel", { source: "sensor", pct: 62, range_km: 0 }).range, "zasięg ~0 km");
for (const bad of [null, undefined, NaN, -10, "300", 1e9]) {
    assert.strictEqual(view("fuel", { source: "sensor", pct: 62, range_km: bad }).range, "", String(bad));
}
assert.strictEqual(view("fuel", { source: "none", range_km: 300 }).range, "", "no fuel → no range");
assert.strictEqual(view("fuel", { source: "stale", range_km: 300 }).range, "");
assert.strictEqual(view("coolant", { source: "sensor", c: 90, range_km: 300 }).range, "");

// ── model(): one scale for every renderer ────────────────────────────────
const model = A1._gauges.model;
// (vm-realm arrays: compare as JSON)
const same = (a, b, msg) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b), msg);
let m = model("fuel", view("fuel", { source: "sensor", pct: 62, reserve_pct: 12.7, amber_pct: 24.7 }));
assert.deepStrictEqual([m.min, m.max, m.frac, m.level], [0, 100, 0.62, "ok"]);
same(m.zones, [[0, 12.7, "bad"], [12.7, 24.7, "warn"], [24.7, 100, "ok"]]);
same(m.marks.map((x) => x[1]), ["E", "½", "F"]);
m = model("fuel", view("fuel", {}));
assert.deepStrictEqual([m.frac, m.level], [0, "none"]);
same(m.zones, [[0, 15, "bad"], [15, 27, "warn"], [27, 100, "ok"]], "defaults without data");
m = model("coolant", view("coolant", { source: "sensor", c: 85 }));
assert.deepStrictEqual([m.min, m.max, m.frac], [40, 130, 0.5]);
same(m.zones.map((z) => z[2]), ["cold", "warming", "ok", "warn", "bad"]);
same(m.marks.map((x) => x[1]), ["40", "85", "130"]);
m = model("coolant", view("coolant", { source: "sensor", c: 97, zones: { cold: 60, warming: 80, warn: 95, hot: 105 } }));
same(m.zones[3], [95, 105, "warn"], "payload zones reach the dial");
// zones outside the 40–130 scale are clipped, empty ones dropped
m = model("coolant", view("coolant", { source: "sensor", c: 50, zones: { cold: 30, warming: 45, warn: 100, hot: 135 } }));
same(m.zones, [[40, 45, "warming"], [45, 100, "ok"], [100, 130, "warn"]]);
assert.ok(Math.abs(A1._gauges.arcAngle(0) - Math.PI * 0.8) < 1e-9 && Math.abs(A1._gauges.arcAngle(1) - Math.PI * 2.2) < 1e-9);

// ── renderer per theme ───────────────────────────────────────────────────
const STYLE = { heritage: "arc", modern: "ring", autodelta: "tube" };
for (const [theme, style] of Object.entries(STYLE)) assert.strictEqual(A1._gauges.styleFor(theme), style);
assert.strictEqual(A1._gauges.styleFor("nonsense"), "arc", "unknown theme → heritage look");
assert.strictEqual(A1._gauges.styleFor(undefined), "arc");

const P62 = { a1_gauges: { fuel: { source: "sensor", pct: 62, range_km: 630 }, coolant: { source: "sensor", c: 90 } } };
const PWARN = { a1_gauges: { fuel: { source: "sensor", pct: 9, reserve_pct: 12.7, amber_pct: 24.7, range_km: 90 },
                             coolant: { source: "sensor", c: 108 } } };
const PCOLD = { a1_gauges: { fuel: { source: "sensor", pct: 21, reserve_pct: 12.7, amber_pct: 24.7 },
                             coolant: { source: "sensor", c: 52 } } };
for (const [theme, style] of Object.entries(STYLE)) {
    const c = screen();
    A1.render(c, theme, {});
    for (const kind of ["fuel", "coolant"]) {
        assert.ok(c.innerHTML.includes(`id="a1-${kind}-gauge"`), `${theme}: ${kind} gauge`);
        assert.ok(c.innerHTML.includes(`data-style="${style}"`), `${theme}: ${style}`);
        for (const part of ["icon", "val", "note", "range", "dial"]) {
            assert.ok(c.innerHTML.includes(`id="a1-${kind}-${part}"`), `${theme}: ${kind}-${part}`);
        }
    }
    assert.ok(c.innerHTML.indexOf("a1-fuel-gauge") < c.innerHTML.indexOf("a1-coolant-gauge"),
              "fuel left, coolant right");
    // render() also applied the (empty) payload: the dial SVG is drawn.
    const dial = el("a1-fuel-dial").innerHTML;
    assert.ok(dial.startsWith("<svg"), `${theme}: svg`);
    const marker = { arc: 'id="a1-fuel-needle"', ring: 'id="a1-fuel-fill"', tube: 'id="a1-fuel-fill"' }[style];
    assert.ok(dial.includes(marker), `${theme}: ${marker}`);
    if (style === "arc") assert.ok(dial.includes(">E<") && dial.includes(">F<") && dial.includes(">½<"));
    if (style === "tube") assert.ok(/>50<[\s\S]*>90<[\s\S]*>130</.test(el("a1-coolant-dial").innerHTML), "tube 50·90·130");
    if (style === "tube") assert.ok(dial.includes('id="a1-fuel-wave"') && !el("a1-coolant-dial").innerHTML.includes("wave"),
                                    "wave on fuel only");
    if (style !== "ring") {
        for (const k of ["bad", "warn", "ok"]) assert.ok(dial.includes(`id="a1-fuel-zone-${k}"`), `${theme}: zone ${k}`);
        for (const k of ["cold", "warming", "ok", "warn", "bad"]) {
            assert.ok(el("a1-coolant-dial").innerHTML.includes(`id="a1-coolant-zone-${k}"`));
        }
    }
    // No source: grey, nothing that looks like a reading.
    A1.update({ fuel_level: 50, coolant_temp: 0 }, theme);
    assert.strictEqual(el("a1-fuel-val").textContent, "—");
    assert.strictEqual(el("a1-coolant-note").textContent, "brak danych");
    assert.strictEqual(el("a1-fuel-range").textContent, "");
    assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-level"), "none");
    if (style === "arc") assert.strictEqual(el("a1-fuel-needle").style.opacity, "0");
    if (style === "ring") assert.strictEqual(el("a1-fuel-fill").style.opacity, "0");
    if (style === "tube") assert.strictEqual(el("a1-fuel-fill").style.transform, "scaleY(0.000)");

    // Levels per state, the same in every theme.
    for (const [payload, fl, cl] of [[P62, "ok", "ok"], [PCOLD, "warn", "cold"], [PWARN, "bad", "bad"]]) {
        A1.update(payload, theme);
        assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-level"), fl, `${theme} fuel ${fl}`);
        assert.strictEqual(el("a1-coolant-gauge").getAttribute("data-level"), cl, `${theme} coolant ${cl}`);
        assert.strictEqual(el("a1-fuel-icon").style.color, `var(--gauge-${fl}-text)`);
        const alert = fl === "warn" || fl === "bad";
        assert.strictEqual(el("a1-fuel-val").style.color, alert ? `var(--gauge-${fl}-text)` : "", "theme colour (data-base) when calm");
        if (style !== "ring") {
            // the active zone lit, the others dimmed
            const op = (k) => (style === "arc" ? el("a1-coolant-zone-" + k).style.strokeOpacity
                                               : el("a1-coolant-zone-" + k).style.opacity);
            assert.strictEqual(op(cl), "1");
            for (const k of ["cold", "warming", "ok", "warn", "bad"].filter((x) => x !== cl)) {
                assert.ok(Number(op(k)) < 0.5, `${theme} ${k} dimmed at ${cl}`);
            }
        }
    }
    // geometry of the last state (fuel 9 %, coolant 108 °C)
    if (style === "arc") {
        assert.strictEqual(el("a1-fuel-needle").style.transform, `rotate(${(144 + 0.09 * 252).toFixed(1).replace(/\.0$/, "")}deg)`);
        assert.strictEqual(el("a1-fuel-needle").style.opacity, "1");
    } else if (style === "ring") {
        assert.strictEqual(el("a1-fuel-fill").style.strokeDasharray, "9 100");
        assert.strictEqual(el("a1-fuel-fill").style.stroke, "var(--gauge-bad)");
        assert.strictEqual(el("a1-coolant-fill").style.strokeDasharray, "75.6 100");
    } else {
        assert.strictEqual(el("a1-fuel-fill").style.transform, "scaleY(0.090)");
        assert.strictEqual(el("a1-fuel-tube-s1").style.stopColor, "var(--gauge-bad)");
    }
    assert.strictEqual(el("a1-fuel-note").textContent, "rezerwa");
    assert.strictEqual(el("a1-coolant-note").textContent, "przegrzanie!");
    assert.strictEqual(el("a1-fuel-range").textContent, "zasięg ~90 km");
    assert.strictEqual(el("a1-coolant-range").textContent, "");
    // The estimate is marked (dashed outline via data-estimate).
    A1.update({ a1_gauges: { fuel: { source: "estimate", pct: 40, litres: 25, range_km: 360, range_approx: true } } }, theme);
    assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-estimate"), "1");
    assert.strictEqual(el("a1-fuel-range").textContent, "zasięg ~360 km · szac.");
}

// The dial is redrawn only when its scale changes, not on every payload.
A1.render(screen(), "heritage", P62);
const dialHtml = el("a1-coolant-dial").innerHTML;
el("a1-coolant-dial").innerHTML = "KEEP";
A1.update(P62, "heritage");
assert.strictEqual(el("a1-coolant-dial").innerHTML, "KEEP", "same zones → no redraw");
A1.update({ a1_gauges: { coolant: { source: "sensor", c: 97, zones: { cold: 60, warming: 80, warn: 95, hot: 105 } } } }, "heritage");
assert.ok(el("a1-coolant-dial").innerHTML.startsWith("<svg") && el("a1-coolant-dial").innerHTML !== dialHtml,
          "new zones → redrawn");

// Theme changed at runtime (update with another theme, no re-render): the
// gauge is rebuilt in the new style.
rebuilt = 0;
A1.update(P62, "modern");
assert.ok(rebuilt >= 1, "rebuilt for the new theme");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-style"), "ring");
assert.ok(el("a1-fuel-dial").innerHTML.includes('id="a1-fuel-fill"'));
assert.strictEqual(el("a1-fuel-val").textContent, "62%");
rebuilt = 0;
A1.update(P62, "modern");
assert.strictEqual(rebuilt, 0, "same theme → no rebuild");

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
