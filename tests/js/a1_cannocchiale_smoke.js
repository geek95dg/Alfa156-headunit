// screens/a1_cannocchiale.js A1 "Cannocchiale" dials and chips (skins
// cannocchiale and corsa) (+ the media card's
// progress helper in components/media-player.js) for
// tests/test_frontend_gestures.py. Checked in a node vm with DOM stubs:
//  - view(): payload → readout. Fuel: the range in km is the big number
//    ("630" + " km", "~" when approximate), "62 % · 39 l" under it;
//    "szac." for the refuel-log estimate, "demo" for simulated data;
//    below the reserve "bad" + "rezerwa", below reserve + 12 "warn";
//    stale "?" + what to do; no source "—" / "brak danych" (never the old
//    50 % payload default). Coolant: "88" + "°C" with a word per zone
//    (< 60 zimny, < 80 rozgrzewa się, 80–100 w normie, 100–105 wysoka,
//    > 105 przegrzanie!), "~" / "przybl." from the uncalibrated gauge tap;
//    thresholds from the payload (config a1_gauges.*) override the
//    defaults; garbage is ignored;
//  - model(): the 50–130 °C scale with no "90" numeral, fuel 0 · ½ · 1,
//    zones clipped, the needle angle (parked below the scale without data);
//  - chips: "6,2 l/100" from the range's consumption ("~" when it is only
//    the default), the refuel log's average as fallback, "14,1 V" with
//    amber below 11,8 V, "—" without a value, "." in English;
//  - render + apply on stub elements: texts, needle rotation, the active
//    zone lit, data-level / data-state;
//  - screens/main.js dispatch by Settings → "Układ A1" (a1_layout):
//    auto = cannocchiale / studio → A1Tiles, corsa → A1Music, heritage /
//    modern / autodelta → the classic A1; dials / tiles / music / classic
//    force that layout in any theme; an unknown value reads as auto;
//  - MediaPlayer.progress(): ms → "1:24", carried on by the clock while
//    playing, frozen while paused, hidden without a duration.
// Plain node + assert. Prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

// Values from the vm are of another realm: compare them as JSON.
const same = (a, b, msg) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b), msg);

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
const screens = {};
const els = {};
let lang = "pl";
const cfg = {};
function el(id) {
    if (!els[id]) {
        const attrs = {};
        els[id] = { id, textContent: "", style: {}, innerHTML: "",
                    getAttribute: (k) => (k in attrs ? attrs[k] : null),
                    setAttribute: (k, v) => { attrs[k] = String(v); } };
    }
    return els[id];
}
function screen() {
    let html = "";
    return {
        get innerHTML() { return html; },
        set innerHTML(h) {
            html = h;
            for (const k of Object.keys(els)) delete els[k];
        },
    };
}
const sandbox = {
    console, Math, Number, Array, Object, String, JSON, Date, setTimeout, clearTimeout,
    App: { registerScreen(name, impl) { screens[name] = impl; }, navigateTo() {},
           t: (k, d) => d, getLang: () => lang, getConfig: () => cfg },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
    document: { getElementById: (id) => (/^(a1-|media-)/.test(id) ? el(id) : null), activeElement: null },
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
};
sandbox.window = { devicePixelRatio: 1 };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(WEB, "components", "media-player.js"), "utf8"), sandbox,
                { filename: "media-player.js" });
vm.runInContext("this.MediaPlayer = MediaPlayer;", sandbox);
for (const f of ["a1_cannocchiale.js", "a1_tiles.js", "a1_music.js", "a1_nav.js", "main.js"]) {
    vm.runInContext(fs.readFileSync(path.join(WEB, "screens", f), "utf8"), sandbox, { filename: f });
}
vm.runInContext("this.A1Cannocchiale = A1Cannocchiale; this.A1Tiles = A1Tiles; this.A1Music = A1Music;", sandbox);
const A1 = sandbox.A1Cannocchiale;
const G = A1._gauges;
const view = G.view;
const MP = sandbox.MediaPlayer;

// ── fuel: no source ───────────────────────────────────────────────────────
for (const g of [undefined, null, {}, { source: "none", pct: 50 }, { source: "sensor" },
                 { source: "sensor", pct: "50" }, { source: "sensor", pct: NaN }]) {
    const v = view("fuel", g);
    assert.strictEqual(v.level, "none", JSON.stringify(g));
    assert.strictEqual(v.value, "—");
    assert.strictEqual(v.unit, "");
    assert.strictEqual(v.note, "brak danych");
    assert.strictEqual(v.state, "none");
}

// ── fuel: readings ───────────────────────────────────────────────────────
const F = (pct, extra) => Object.assign({ source: "sensor", pct, litres: 63 * pct / 100, reserve_pct: 12.7,
                                          amber_pct: 24.7, range_km: 630, range_approx: false }, extra || {});
let v = view("fuel", F(62, { litres: 39.1 }));
same([v.value, v.unit, v.note, v.level, v.state], ["630", " km", "62 % · 39 l", "ok", "ok"]);
assert.strictEqual(v.fill, 62);
v = view("fuel", F(62, { range_approx: true }));
assert.strictEqual(v.value, "~630");
v = view("fuel", F(62, { source: "estimate", litres: 39, range_approx: true }));
same([v.value, v.note, v.estimate], ["~630", "62 % · szac.", true]);
v = view("fuel", F(62, { source: "demo" }));
assert.strictEqual(v.note, "62 % · demo");
v = view("fuel", F(21));
same([v.level, v.noteLevel], ["warn", "warn"]);
v = view("fuel", F(9, { range_km: 90 }));
same([v.value, v.note, v.level, v.state], ["90", "9 % · rezerwa", "bad", "low"]);
// No range (old backend): the percentage is the readout.
v = view("fuel", F(62, { range_km: null, litres: null }));
same([v.value, v.unit, v.note], ["62", " %", ""]);
// Garbage range ignored.
for (const km of [-5, 1e9, NaN, "630"]) assert.strictEqual(view("fuel", F(62, { range_km: km })).unit, " %");
// Thresholds from the payload; garbage falls back to 15 % + 12.
assert.strictEqual(view("fuel", F(18, { reserve_pct: 20, amber_pct: 32 })).level, "bad");
assert.strictEqual(view("fuel", F(14, { reserve_pct: 99, amber_pct: null })).level, "bad");
assert.strictEqual(view("fuel", F(20, { reserve_pct: null, amber_pct: null })).level, "warn");
assert.strictEqual(view("fuel", F(28, { reserve_pct: null, amber_pct: null })).level, "ok");

// ── fuel: stale ──────────────────────────────────────────────────────────
v = view("fuel", { source: "stale", pct: null });
same([v.value, v.note, v.noteLevel, v.level, v.state],
                       ["?", "wpisz licznik", "warn", "none", "stale"]);
assert.strictEqual(view("fuel", { source: "stale", reason: "no_fill_odometer" }).note, "licznik przy tankowaniu");

// ── coolant ──────────────────────────────────────────────────────────────
for (const g of [undefined, {}, { source: "none", c: 0 }, { source: "sensor", c: null }]) {
    v = view("coolant", g);
    same([v.value, v.note, v.level], ["—", "brak danych", "none"]);
}
const C = (c, extra) => Object.assign({ source: "sensor", c }, extra || {});
const cases = [[52, "cold", "zimny"], [70, "warming", "rozgrzewa się"], [88, "ok", "w normie"],
               [102, "warn", "wysoka"], [108, "bad", "przegrzanie!"]];
for (const [c, level, note] of cases) {
    v = view("coolant", C(c));
    same([v.value, v.unit, v.level, v.note], [String(c), "°C", level, note], String(c));
}
v = view("coolant", C(88, { source: "gauge", approx: true }));
same([v.value, v.note, v.estimate], ["~88", "przybl.", true]);
assert.strictEqual(view("coolant", C(88, { source: "gauge", approx: false })).note, "w normie");
assert.strictEqual(view("coolant", C(88, { source: "demo" })).note, "w normie · demo");
// Critical keeps its word alone, also from the gauge tap.
assert.strictEqual(view("coolant", C(110, { source: "gauge", approx: true })).note, "przegrzanie!");
// Zones from the payload; garbage → defaults.
assert.strictEqual(view("coolant", C(95, { zones: { cold: 50, warming: 70, warn: 90, hot: 100 } })).level, "warn");
assert.strictEqual(view("coolant", C(95, { zones: { cold: 90, warming: 70, warn: 90, hot: 100 } })).level, "ok");
// Scale position: 50 → 0, 130 → 100, clipped.
assert.strictEqual(view("coolant", C(50)).fill, 0);
assert.strictEqual(view("coolant", C(90)).fill, 50);
assert.strictEqual(view("coolant", C(20)).fill, 0);
assert.strictEqual(view("coolant", C(140)).fill, 100);

// ── model / needle angle ─────────────────────────────────────────────────
let m = G.model("coolant", view("coolant", C(90)));
same(m.marks.map((x) => x[1]), ["50", "130"], "no 90 numeral (the needle rests there)");
same([m.min, m.max], [50, 130]);
same(m.zones.map((z) => z[2]), ["cold", "warming", "ok", "warn", "bad"]);
assert.strictEqual(G.angleOf(m), G.A0 + G.SWEEP / 2);
m = G.model("fuel", view("fuel", F(62)));
same(m.marks.map((x) => x[1]), ["0", "½", "1"]);
same(m.zones, [[0, 12.7, "bad"], [12.7, 24.7, "warn"], [24.7, 100, "ok"]]);
assert.ok(Math.abs(G.angleOf(m) - (G.A0 + 0.62 * G.SWEEP)) < 1e-9);
m = G.model("fuel", view("fuel", {}));
assert.strictEqual(G.angleOf(m), G.PARK, "no data: needle parked below the scale");
assert.ok(G.PARK < G.A0);
// Zones below 50 °C clipped away.
m = G.model("coolant", view("coolant", C(90, { zones: { cold: 40, warming: 45, warn: 100, hot: 105 } })));
same(m.zones.map((z) => z[2]), ["ok", "warn", "bad"]);

// ── chips ────────────────────────────────────────────────────────────────
const CH = A1._chips.view;
same(CH("l100", { a1_gauges: { fuel: { range_l100: 6.2, range_basis: "log" } } }),
                       { value: "6,2 l/100", level: "" });
assert.strictEqual(CH("l100", { a1_gauges: { fuel: { range_l100: 7, range_basis: "default" } } }).value, "~7,0 l/100");
assert.strictEqual(CH("l100", { a1_gauges: { fuel: { range_l100: null } },
                                fuel_log: { running: true, avg_l100_effective: 5.84 } }).value, "5,8 l/100");
assert.strictEqual(CH("l100", { fuel_log: { running: false, avg_l100_effective: 5.8 } }).value, "—");
for (const d of [undefined, null, {}, { a1_gauges: { fuel: { range_l100: "6" } } },
                 { a1_gauges: { fuel: { range_l100: 900 } } }]) {
    assert.strictEqual(CH("l100", d).value, "—", JSON.stringify(d));
}
same(CH("batt", { live: { battery_v: { v: 14.12, src: "batt" } } }), { value: "14,1 V", level: "" });
same(CH("batt", { live: { battery_v: { v: 11.5, src: "batt" } } }), { value: "11,5 V", level: "warn" });
for (const d of [{}, { live: null }, { live: { battery_v: null } }, { live: { battery_v: { v: "12" } } },
                 { live: { battery_v: { v: 99 } } }, { battery_voltage: 12.6 }]) {
    assert.strictEqual(CH("batt", d).value, "—", JSON.stringify(d));
}
lang = "en";
assert.strictEqual(CH("batt", { live: { battery_v: { v: 14.1 } } }).value, "14.1 V");
lang = "pl";

// ── render + apply ───────────────────────────────────────────────────────
const host = screen();
A1.render(host, "cannocchiale", {});
assert.ok(host.innerHTML.includes('id="a1-fuel-gauge"') && host.innerHTML.includes('id="a1-coolant-gauge"'));
assert.ok(host.innerHTML.includes('class="a1c-col"') && host.innerHTML.includes('id="a1-media"'));
assert.ok(host.innerHTML.includes('id="spectrum-canvas"'), "spectrum band in the card");
assert.ok(host.innerHTML.includes('id="a1-l100-chip"') && host.innerHTML.includes('id="a1-batt-chip"'));
// No data: "—", parked needle, every zone dimmed.
assert.strictEqual(el("a1-fuel-val").textContent, "—");
assert.strictEqual(el("a1-fuel-note").textContent, "brak danych");
assert.strictEqual(el("a1-fuel-needle").style.transform, `rotate(${G.PARK}deg)`);
assert.strictEqual(el("a1-fuel-zone-ok").style.strokeOpacity, "var(--a1-zone-off)");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-level"), "none");
assert.strictEqual(el("a1-l100-val").textContent, "—");
assert.strictEqual(el("a1-batt-val").textContent, "—");
assert.ok(el("a1-fuel-dial").innerHTML.includes("<svg"), "dial drawn");

A1.update({ a1_gauges: { fuel: F(9, { range_km: 90, range_l100: 6.2, range_basis: "log" }),
                          coolant: C(108) },
            live: { battery_v: { v: 14.1 } } }, "heritage");
assert.strictEqual(el("a1-fuel-val").textContent, "90");
assert.strictEqual(el("a1-fuel-unit").textContent, " km");
assert.strictEqual(el("a1-fuel-note").textContent, "9 % · rezerwa");
assert.strictEqual(el("a1-fuel-note").style.fill, "var(--gauge-bad-text)");
assert.strictEqual(el("a1-fuel-val").style.fill, "var(--gauge-bad-text)");
assert.strictEqual(el("a1-fuel-zone-bad").style.strokeOpacity, "1");
assert.strictEqual(el("a1-fuel-zone-ok").style.strokeOpacity, "var(--a1-zone-off)");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-level"), "bad");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-state"), "low");
assert.strictEqual(el("a1-coolant-val").textContent, "108");
assert.strictEqual(el("a1-coolant-note").textContent, "przegrzanie!");
assert.strictEqual(el("a1-coolant-gauge").getAttribute("data-state"), "hot");
assert.strictEqual(el("a1-l100-val").textContent, "6,2 l/100");
assert.strictEqual(el("a1-batt-val").textContent, "14,1 V");
const ang = (id) => Number(el(id).style.transform.match(/rotate\(([-\d.]+)deg\)/)[1]);
assert.ok(Math.abs(ang("a1-fuel-needle") - (G.A0 + 0.09 * G.SWEEP)) < 0.06);
assert.ok(Math.abs(ang("a1-coolant-needle") - (G.A0 + (108 - 50) / 80 * G.SWEEP)) < 0.06);
// The dial is only redrawn when its zones change.
const before = el("a1-fuel-dial").innerHTML;
A1.update({ a1_gauges: { fuel: F(50), coolant: C(90) } }, "heritage");
assert.strictEqual(el("a1-fuel-dial").innerHTML, before);
// Runtime theme switch: same drawing, the gauge remembers the theme.
A1.update({ a1_gauges: { fuel: F(50), coolant: C(90) } }, "modern");
assert.strictEqual(el("a1-fuel-gauge").getAttribute("data-theme-of"), "modern");

// ── media progress ───────────────────────────────────────────────────────
assert.strictEqual(MP.fmtTime(84000), "1:24");
assert.strictEqual(MP.fmtTime(3725000), "1:02:05");
assert.strictEqual(MP.fmtTime(-1), "");
let p = MP.progress({ bt_media_duration: 0, bt_media_position: 0 }, null, 0);
assert.strictEqual(p.empty, true);
p = MP.progress({ bt_media_duration: 222000, bt_media_position: 84000, bt_media_playing: true }, null, 1000);
same([p.empty, p.pos, p.dur], [false, "1:24", "3:42"]);
// Same position 10 s later while playing → carried on by the clock.
const p2 = MP.progress({ bt_media_duration: 222000, bt_media_position: 84000, bt_media_playing: true }, p.last, 11000);
assert.strictEqual(p2.pos, "1:34");
// Paused: frozen.
const p3 = MP.progress({ bt_media_duration: 222000, bt_media_position: 84000, bt_media_playing: false }, p.last, 11000);
assert.strictEqual(p3.pos, "1:24");
// Never past the end.
const p4 = MP.progress({ bt_media_duration: 222000, bt_media_position: 220000, bt_media_playing: true },
                       { pos: 220000, dur: 222000, t: 0 }, 60000);
same([p4.pos, p4.frac], ["3:42", 1]);
// The card escapes phone metadata (untrusted AVRCP text).
const card = MP.renderA1c({ bt_media_title: "<img src=x onerror=alert(1)>", bt_media_artist: "a&b" });
assert.ok(!card.includes("<img") && card.includes("&lt;img") && card.includes("a&amp;b"));

// ── main.js dispatch ─────────────────────────────────────────────────────
const MAIN = screens.a1;
same(MAIN.skins, ["cannocchiale", "studio", "corsa"]);
const h2 = screen();
const ALL = ["heritage", "modern", "autodelta", "cannocchiale", "studio", "corsa"];
const AUTO = { cannocchiale: "tiles", studio: "tiles", corsa: "music" };
const MARK = { dials: 'data-a1-layout="cannocchiale"', tiles: 'data-a1-layout="tiles"',
               music: 'data-a1-layout="music"', nav: 'data-a1-layout="nav"' };
// Pure choice: the setting wins, "auto" / missing / junk = the theme's default.
for (const th of ALL) {
    for (const v of [undefined, "auto", "<img>", "constructor", "__proto__"]) {
        assert.strictEqual(MAIN.layoutFor(th, v), AUTO[th] || "classic", th + " " + v);
    }
    for (const v of ["classic", "dials", "tiles", "music", "nav"]) assert.strictEqual(MAIN.layoutFor(th, v), v);
}
for (const setting of [undefined, "auto", "classic", "dials", "tiles", "music", "nav"]) {
    cfg.a1_layout = setting;
    for (const th of ALL) {
        const want = setting && setting !== "auto" ? setting : (AUTO[th] || "classic");
        MAIN.render(h2, th, {});
        if (want === "classic") {
            assert.ok(!h2.innerHTML.includes("data-a1-layout"), th + " classic");
            assert.ok(h2.innerHTML.includes('id="spectrum-canvas"'), th);
        } else {
            assert.ok(h2.innerHTML.includes(MARK[want]), `${th} / ${setting} → ${want}`);
        }
        MAIN.update({ a1_gauges: { fuel: F(50), coolant: C(90) } }, th);
        MAIN.unmount();
    }
}
delete cfg.a1_layout;

// ── A1Music ──────────────────────────────────────────────────────────────
const MU = sandbox.A1Music;
same(MU.CELLS.map((c) => [c.id, c.go]), [["fuel", "a3"], ["coolant", "a5"], ["outside", "a4"], ["batt", "a5"], ["trip", "a3"]]);
const mh = MU.html({ bt_media_title: "<img src=x onerror=alert(1)>", bt_media_artist: "a&b" });
assert.ok(!mh.includes("<img") && mh.includes("&lt;img") && mh.includes("a&amp;b"), "AVRCP text escaped");
// The cover, the title and the progress bar ask for the music source
// (MediaSource: Android Auto or the local player); only the spectrum and
// the EQ button open Audio.
assert.ok(/class="a1u-cover"[^>]*onclick="MediaSource\.pick\(event\)"/.test(mh), "cover → source");
assert.ok(/class="a1u-meta"[^>]*onclick="MediaSource\.pick\(event\)"/.test(mh), "title → source");
assert.ok(/id="media-prog"[^>]*onclick="MediaSource\.pick\(event\)"/.test(mh), "progress → source");
assert.ok(/id="spectrum-canvas"[^>]*onclick="App\.navigateTo\('audio'\)"/.test(mh), "spectrum → audio");
assert.strictEqual((mh.match(/navigateTo\('audio'\)/g) || []).length, 2, "spectrum + EQ button only");

process.stdout.write("ok\n");
