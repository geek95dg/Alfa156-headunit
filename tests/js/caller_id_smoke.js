// Caller ID fallback in screens/phone.js, for tests/test_frontend_gestures.py:
//   * Phone.numberKeys mirrors src/multimedia/contact_lookup.number_keys
//     (tests/test_contact_lookup.py also checks the two agree on a table),
//   * Phone.lookupName: exact key first, last 9 digits only when unique,
//     cards whose name is only the number skipped,
//   * the overlays show the phonebook name when bt_call_info has none, the
//     localised "withheld" / "unknown" texts otherwise, always escaped,
//   * a new bt_contacts_ts reloads contacts + history WITHOUT navigating
//     away from another screen; the baseline is the revision A8 loaded the
//     lists with, so a PBAP publish before the first update() still reloads,
//   * digit search in contacts, the contact's name carried into a dial.
// Plain node + assert; exits non-zero on failure, prints "ok" on success.
// With an argument (a JSON list of numbers) it prints numberKeys for each
// as JSON instead (the parity check from pytest).
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

let screen = null;
let current = "a8";
const navigations = [];
const fetched = [];
const container = { innerHTML: "", querySelector: () => null };
let contactsReply = [];
const ctx = {
    console, setTimeout, clearTimeout, Promise, JSON, Math, Date, Object, String, Array, Map, Set,
    fetch: async (url, opts) => {
        fetched.push([url, opts]);
        return {
            ok: true,
            json: async () => (url === "/api/phone/contacts" ? { contacts: contactsReply }
                : url === "/api/phone/history" ? { history: [] } : {}),
        };
    },
    App: {
        registerScreen(name, impl) { if (name === "a8") screen = impl; },
        navigateTo(s) {
            navigations.push(s);
            current = s;
            if (s === "a8") screen.render(container, "heritage", {});
        },
        getCurrentScreen: () => current,
        t: (key, fallback) => ({ unknown_caller: "Nieznany numer",
                                 withheld_caller: "Numer zastrzeżony" })[key] || fallback || key,
    },
    AppBar: { render: () => "" },
    NavBar: { render: () => "" },
    DataStore: { sendKey() {} },
    document: { getElementById: () => null },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "screens", "phone.js"), "utf8"), ctx,
                { filename: "phone.js" });
vm.runInContext("this.__Phone = Phone;", ctx);
const Phone = ctx.__Phone;

if (process.argv[2]) {
    const numbers = JSON.parse(process.argv[2]);
    process.stdout.write(JSON.stringify(numbers.map((n) => Array.from(Phone.numberKeys(n)))));
    process.exit(0);
}

const tick = () => new Promise((r) => setTimeout(r, 0));

(async () => {
    // ── number keys ──────────────────────────────────────────────────────
    const KEYS = ["+48600123456", "L9:600123456"];
    for (const raw of ["+48600123456", "0048600123456", "600123456", "600 123 456", "600-123-456",
                       "+48 (600) 123.456", "48600123456", "0600123456", "600/123/456",
                       "tel:+48600123456", " +48 600 123 456 "]) {
        assert.deepStrictEqual(Array.from(Phone.numberKeys(raw)), KEYS, raw);
    }
    for (const raw of ["", "112", "*100#", "withheld", "Jan", "123456", null, undefined, {},
                       "1".repeat(200), "+" + "9".repeat(20)]) {
        assert.deepStrictEqual(Array.from(Phone.numberKeys(raw)), [], String(raw));
    }
    assert.deepStrictEqual(Array.from(Phone.numberKeys("22123456")), ["D:22123456"]);

    // ── lookup rules ─────────────────────────────────────────────────────
    Phone._contacts = [
        { name: "Jan", number: "+48 600 123 456" },
        { name: "Czech", number: "+420600123457" },
        { name: "Cz1", number: "+420600123458" },
        { name: "Sk1", number: "+421600123458" },
        { name: "600123459", number: "600123459" },
        { name: "<img src=x onerror=alert(1)>", number: "600123460" },
    ];
    assert.strictEqual(Phone.lookupName("600123456"), "Jan");
    assert.strictEqual(Phone.lookupName("0048600123456"), "Jan");
    assert.strictEqual(Phone.lookupName("600123457"), "Czech", "unique last-9");
    assert.strictEqual(Phone.lookupName("600123458"), "", "ambiguous last-9");
    assert.strictEqual(Phone.lookupName("+421600123458"), "Sk1", "exact beats last-9");
    assert.strictEqual(Phone.lookupName("600123459"), "", "name == number skipped");
    assert.strictEqual(Phone.lookupName("112"), "");
    // A new contacts array rebuilds the index.
    Phone._contacts = Phone._contacts.concat([{ name: "Ola", number: "600 999 888" }]);
    assert.strictEqual(Phone.lookupName("+48600999888"), "Ola");

    // ── overlays (dialer tab: no contact list behind them) ────────────────
    Phone._tab = "dialer";
    const show = (state, info) => {
        Phone._callState = state;
        Phone._callInfo = info;
        ctx.App.navigateTo("a8");
        return container.innerHTML;
    };
    let html = show("incoming", { number: "600123456" });
    assert.ok(html.includes(">Jan<"), "incoming: phonebook name");
    html = show("incoming", { number: "600123456", name: "Sieć" });
    assert.ok(html.includes(">Sieć<") && !html.includes(">Jan<"), "backend name wins");
    html = show("incoming", { number: "600123460" });
    assert.ok(html.includes("&lt;img src=x onerror=alert(1)&gt;") && !html.includes("<img"),
              "resolved name escaped");
    html = show("incoming", { withheld: true });
    assert.ok(html.includes(">Numer zastrzeżony<"));
    html = show("incoming", {});
    assert.ok(html.includes(">Nieznany numer<") && !html.includes("Unknown<"));
    html = show("active", { number: "600123456" });
    assert.ok(html.includes(">Jan<"), "active overlay: phonebook name");
    html = show("ringing", {});
    assert.ok(html.includes(">...<"), "ringing without a number keeps the dots");
    html = show("active", { number: "600555444" });
    assert.ok(html.includes(">600555444<"), "unknown number shown as is");
    Phone._callState = "idle";
    Phone._callInfo = {};

    // ── history rows: name from the phonebook ─────────────────────────────
    Phone._history = [{ type: "missed", name: "", number: "600123456", time: "01.12 10:15" }];
    Phone._tab = "history";
    ctx.App.navigateTo("a8");
    assert.ok(container.innerHTML.includes(">Jan<") && container.innerHTML.includes('data-name="Jan"'));

    // ── digit search ─────────────────────────────────────────────────────
    const jan = { name: "Jan", number: "+48 600 123 456" };
    assert.ok(Phone.contactMatches(jan, "jan"));
    assert.ok(Phone.contactMatches(jan, "600 12"));
    assert.ok(Phone.contactMatches(jan, "+48600"));
    assert.ok(Phone.contactMatches(jan, "48600123456"));
    assert.ok(!Phone.contactMatches(jan, "700"));
    assert.ok(!Phone.contactMatches(jan, "ola"));
    assert.ok(Phone.contactMatches(jan, ""));

    // ── the contact's name goes with the dial ────────────────────────────
    Phone.dialNumber("+48 600 123 456", "Jan");
    assert.strictEqual(Phone._input, "+48600123456");
    assert.strictEqual(Phone._inputName, "Jan");
    await Phone.dial();
    assert.deepStrictEqual(Object.assign({}, Phone._callInfo), { number: "+48600123456", name: "Jan" });
    const body = JSON.parse(fetched.filter(([u]) => u === "/api/phone/dial").pop()[1].body);
    assert.deepStrictEqual(Object.keys(body), ["number"], "only the number goes to the backend");
    Phone._callState = "idle";
    Phone.dialNumber("600123456", "Jan");
    Phone.key("7");                                      // edited by hand: the name is gone
    assert.strictEqual(Phone._inputName, "");
    Phone._input = "600999888";
    await Phone.dial();
    assert.strictEqual(Phone._callInfo.name, "Ola", "typed number found in the phonebook");
    Phone._callState = "idle";
    Phone._callInfo = {};

    // ── reload on a new phonebook revision, never navigating away ────────
    // A8 was rendered with a payload without bt_contacts_ts: baseline 0, so
    // a PBAP publish that lands before the first update() still reloads
    // (render -> PBAP publish -> first payload).
    assert.strictEqual(Phone._booksRev, 0, "baseline taken when the lists were loaded");
    fetched.length = 0;
    assert.strictEqual(Phone.applyBooksRevision(100), true, "newer than what was loaded");
    await tick(); await tick(); await tick();
    assert.deepStrictEqual(fetched.map(([u]) => u).sort(), ["/api/phone/contacts", "/api/phone/history"]);
    assert.strictEqual(Phone.applyBooksRevision(100), false);
    assert.strictEqual(Phone.applyBooksRevision("x"), false);
    fetched.length = 0;
    contactsReply = [{ name: "Nowy", number: "600111222" }];
    current = "a1";                                     // driver went elsewhere meanwhile
    navigations.length = 0;
    assert.strictEqual(Phone.applyBooksRevision(200), true);
    await tick(); await tick(); await tick();
    assert.deepStrictEqual(fetched.map(([u]) => u).sort(), ["/api/phone/contacts", "/api/phone/history"]);
    assert.deepStrictEqual(navigations, [], "no navigation while A8 is not shown");
    assert.strictEqual(Phone.lookupName("600111222"), "Nowy");
    current = "a8";
    Phone.applyBooksRevision(300);
    await tick(); await tick(); await tick();
    assert.ok(navigations.length >= 1 && navigations.every((s) => s === "a8"), "re-render on A8");

    // Baseline from the render payload: the first update() with a newer ts
    // (PBAP published after the fetch started) refetches; the same ts not.
    Phone._booksRev = undefined;
    Phone.booksBaseline(500);
    Phone.booksBaseline(999);                           // only the first call counts
    assert.strictEqual(Phone._booksRev, 500);
    fetched.length = 0;
    assert.strictEqual(Phone.applyBooksRevision(500), false, "same revision as loaded");
    assert.strictEqual(Phone.applyBooksRevision(600), true, "published after the fetch");
    await tick(); await tick(); await tick();
    assert.deepStrictEqual(fetched.map(([u]) => u).sort(), ["/api/phone/contacts", "/api/phone/history"]);
    Phone._booksRev = undefined;
    Phone.booksBaseline("x");
    assert.strictEqual(Phone._booksRev, 0, "no usable ts: 0, any real revision reloads");
    Phone._booksRev = 300;

    // update() from the screen drives it too.
    fetched.length = 0;
    screen.update({ bt_contacts_ts: 400, bt_call_state: "idle" });
    await tick();
    assert.ok(fetched.some(([u]) => u === "/api/phone/contacts"));

    process.stdout.write("ok");
})().catch((e) => { console.error(e); process.exit(1); });
