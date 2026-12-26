// App.restartKiosk(): the page reloads only when a NEW BCM process answers
// (_server_instance changed), not on the old one that is still shutting
// down. Run by tests/test_frontend_gestures.py; prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const APP = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js", "app.js");

async function run(postOk, answers) {
    const st = { reloads: 0, removed: 0, poll: null };
    const node = { style: {}, remove() { st.removed++; } };
    const ctx = {
        console: { log() {}, warn() {}, error() {} }, Promise, JSON, Math, Date,
        setTimeout: (fn) => { fn(); return 1; }, clearTimeout() {},
        setInterval: (fn) => { st.poll = fn; return 1; },
        clearInterval: () => { st.poll = null; },
        localStorage: { getItem: () => null, setItem() {} },
        DataStore: { get: () => "old-1", subscribe() {} },
        document: { getElementById: () => null, createElement: () => node,
                    addEventListener() {}, body: { appendChild() {} } },
        fetch: async (url) => {
            if (url === "/api/kiosk/restart") return { ok: postOk, status: postOk ? 200 : 403 };
            const id = answers.shift();
            if (!id) throw new Error("connection refused");
            return { ok: true, json: async () => ({ _server_instance: id }) };
        },
    };
    ctx.window = { addEventListener() {}, location: { reload() { st.reloads++; } } };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(APP, "utf8") + "\nthis.__App = App;", ctx);
    await ctx.__App.restartKiosk();
    return st;
}

(async () => {
    const st = await run(true, ["old-1", null, "new-2"]);
    await st.poll();
    await st.poll();
    assert.strictEqual(st.reloads, 0, "reloaded while the old BCM was still there");
    await st.poll();
    assert.strictEqual(st.reloads, 1);
    assert.strictEqual(st.poll, null);

    const refused = await run(false, []);
    assert.strictEqual(refused.removed, 1, "the overlay must not stay after a refusal");
    assert.strictEqual(refused.poll, null);
    console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
