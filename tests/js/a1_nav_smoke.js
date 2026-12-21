// screens/a1_nav.js (A1 "Nawigacja") pure views, for
// tests/test_frontend_gestures.py: data.nav → arrow, label, distance, time.
// Plain node + assert; prints "ok" on success.
"use strict";
const assert = require("assert");
const path = require("path");

const A = require(path.join(__dirname, "..", "..", "src", "dashboard", "web", "js", "screens", "a1_nav.js"));
const step = (o) => A.view({ nav: { street: "ul. Długa", maneuver: "turn", side: "right", exit: 0, m: 350, s: 40, rerouting: false, ...o } });

// No guidance → null (the cover stays).
for (const d of [undefined, null, {}, { nav: null }, { nav: "x" }, { nav: 1 }]) assert.strictEqual(A.view(d), null);

// Maneuver + side → arrow and label.
for (const [maneuver, side, arrow, label] of [
    ["turn", "right", "right", "W prawo"], ["turn", "left", "left", "W lewo"],
    ["slight_turn", "left", "slight_left", "Lekko w lewo"], ["sharp_turn", "right", "sharp_right", "Ostro w prawo"],
    ["u_turn", "", "uturn", "Zawróć"], ["fork", "left", "fork_left", "Trzymaj się lewej"],
    ["on_ramp", "right", "ramp_right", "Wjazd"], ["off_ramp", "left", "ramp_left", "Zjazd"],
    ["merge", "left", "merge", "Włącz się do ruchu"], ["straight", "", "straight", "Jedź prosto"],
    ["name_change", "right", "straight", "Jedź prosto"], ["depart", "", "straight", "Ruszaj"],
    ["destination", "left", "destination", "Cel po lewej"], ["destination", "", "destination", "Cel"],
    ["ferry", "", "ferry", "Prom"],
    // No side: never a direction the phone did not give.
    ["turn", "", "neutral", "Skręt"], ["sharp_turn", "", "neutral", "Skręt"], ["fork", "", "neutral", "Rozwidlenie"],
    ["off_ramp", "", "neutral", "Zjazd"], ["turn", "constructor", "neutral", "Skręt"],
    ["unknown", "right", "neutral", "Następny manewr"], ["__proto__", "", "neutral", "Następny manewr"],
    [undefined, "", "neutral", "Następny manewr"],
]) {
    const v = step({ maneuver, side });
    assert.deepStrictEqual([v.arrow, v.label], [arrow, label], `${maneuver} ${side}`);
    assert.ok(arrow === "neutral" || A.ARROW_NAMES.includes(arrow), arrow);
}

// Roundabouts: exits 1–3 have a direction, others only the ring + number.
let v = step({ maneuver: "roundabout", exit: 2 });
assert.deepStrictEqual([v.arrow, v.label], ["rb_2", "Rondo, 2. zjazd"]);
v = step({ maneuver: "roundabout", exit: 0 });
assert.deepStrictEqual([v.arrow, v.label], ["rb_0", "Rondo"]);
assert.strictEqual(step({ maneuver: "roundabout", exit: "2" }).arrow, "rb_0");
assert.ok(/ A19 19 /.test(A.arrowSvg("rb_3")) && />3<\/text>/.test(A.arrowSvg("rb_3")));
assert.ok(!/ A19 19 /.test(A.arrowSvg("rb_5")) && />5<\/text>/.test(A.arrowSvg("rb_5")));
assert.ok(!/<text/.test(A.arrowSvg("rb_0")));
// The left exit is reached the long way round (counter-clockwise), the right one is not.
assert.ok(/A19 19 0 1 0 /.test(A.arrowSvg("rb_3")) && /A19 19 0 0 0 /.test(A.arrowSvg("rb_1")));
// Every arrow is finite numbers; junk keys fall back to the neutral glyph.
for (const k of A.ARROW_NAMES.concat(["rb_1", "rb_2", "rb_3", "rb_9"])) assert.ok(!/NaN|undefined|Infinity/.test(A.arrowSvg(k)), k);
assert.strictEqual(A.arrowSvg("<img>"), A.arrowSvg("neutral"));
assert.strictEqual(A.arrowSvg("constructor"), A.arrowSvg("neutral"));

// Distance and time.
const D = (m) => { const d = A.distance(m); return d.value + " " + d.unit; };
for (const [m, want] of [[0, "0 m"], [4, "0 m"], [347, "350 m"], [994, "990 m"], [995, "1,0 km"], [1240, "1,2 km"],
                         [9940, "9,9 km"], [9950, "10 km"], [12400, "12 km"], [null, " "], [-5, " "], ["5", " "], [NaN, " "]]) {
    assert.strictEqual(D(m), want, String(m));
}
for (const [s, want] of [[null, ""], [0, ""], [40, "40 s"], [60, "1 min"], [100, "2 min"], [3600, "1 h 00 min"], [4000, "1 h 07 min"]]) {
    assert.strictEqual(A.duration(s), want, String(s));
}

// No distance yet: the maneuver is shown without a number.
v = step({ m: null, s: null });
assert.deepStrictEqual([v.arrow, v.value, v.unit, v.time], ["right", "", "", ""]);
v = step({ rerouting: true });
assert.deepStrictEqual([v.label, v.rerouting], ["Przeliczam trasę…", true]);
assert.strictEqual(step({ street: 5 }).street, "");

process.stdout.write("ok\n");
