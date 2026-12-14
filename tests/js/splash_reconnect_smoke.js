// components/splash.js + websocket.js, for tests/test_frontend_gestures.py:
// the boot/wake splash replays on a reconnect only when the backend is a
// NEW process (_server_instance changed), never on a socket drop to the same
// process — even a long one. Owner report: "DISCONNECTED, then BCM restarts
// although it was already running"; a WS gap > 4 s replayed the boot video
// and looked exactly like a restart. Plain node + assert with a fake clock
// and a fake WebSocket; prints "ok" on success.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");

let now = 1_000_000;
const FakeDate = { now: () => now };
const timers = [];
function setTimeoutFake(fn, ms) { timers.push({ fn, at: now + (ms || 0) }); return timers.length; }
function runTimers() {
    // Fire everything due; reconnect timers create new sockets.
    for (let i = 0; i < 100; i++) {
        const due = timers.filter((t) => t.at <= now && !t.done);
        if (!due.length) return;
        for (const t of due) { t.done = true; t.fn(); }
    }
}

const sockets = [];
class FakeWS {
    constructor(url) { this.url = url; sockets.push(this); }
    close(code, reason) {
        if (this.onclose) this.onclose({ code: code || 1006, reason: reason || "", wasClean: !!code });
    }
}

const posts = [];
function fakeFetch(url, opts) {
    posts.push({ url, body: JSON.parse(opts.body) });
    return Promise.resolve({ ok: true });
}

const overlays = [];
const body = {
    classList: { _s: new Set(), add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
                 contains(c) { return this._s.has(c); } },
    appendChild(el) { overlays.push(el); el._attached = true; },
};
const document = {
    body,
    createElement: () => ({ style: {}, remove() { this._attached = false; } }),
    getElementById: () => null,
};

const ctx = {
    console, JSON, Math, Object, String, Array, Promise,
    Date: FakeDate, setTimeout: setTimeoutFake, clearTimeout: () => {},
    WebSocket: FakeWS, fetch: fakeFetch, location: { protocol: "http:", host: "localhost:5002" },
    document,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(WEB, "websocket.js"), "utf8"), ctx, { filename: "websocket.js" });
vm.runInContext(fs.readFileSync(path.join(WEB, "components", "splash.js"), "utf8"), ctx, { filename: "splash.js" });
vm.runInContext("this.__DS = DataStore; this.__Splash = Splash;", ctx);
const DataStore = ctx.__DS;
const Splash = ctx.__Splash;

function dataWs() { return sockets.filter((s) => s.url.endsWith("/ws")).pop(); }
function open() { const ws = dataWs(); ws.onopen(); return ws; }
function frame(obj) { dataWs().onmessage({ data: JSON.stringify(obj) }); }
function visibleCount() { return overlays.length; }   // one per show()

DataStore.init();
assert.ok(dataWs(), "websocket.js opened no /ws socket");
Splash.init();
assert.strictEqual(visibleCount(), 1, "boot splash on page load");

open();
frame({ _server_instance: "111-1", rpm: 800 });
now += 2000; runTimers();             // boot splash hides after data
const afterBoot = visibleCount();

// 1) Same process, long drop (backend stalled / socket hiccup, 6 s):
//    DISCONNECTED shows, but no splash on reconnect.
dataWs().close();
assert.ok(body.classList.contains("ws-disconnected"), "DISCONNECTED while down");
now += 6000; runTimers();             // > RECONNECT_GAP_MS (4 s)
open();
frame({ _server_instance: "111-1", rpm: 810 });
assert.ok(!body.classList.contains("ws-disconnected"));
assert.strictEqual(visibleCount(), afterBoot, "no splash replay for the same backend process");
// The drop is reported to the backend journal once, as a same-process drop.
assert.strictEqual(posts.length, 1, "one /api/log report per drop");
assert.strictEqual(posts[0].url, "/api/log");
assert.strictEqual(posts[0].body.level, "warn");
assert.match(posts[0].body.message, /^WS \/ws drop: code=1006 clean=false down 6\.0 s, backend same process/);
frame({ _server_instance: "111-1", rpm: 811 });
assert.strictEqual(posts.length, 1, "no report without a new drop");

// 2) New backend process (real restart / wake that restarted BCM): splash.
dataWs().close();
now += 1500; runTimers();
open();
frame({ _server_instance: "222-2", rpm: 820 });
assert.strictEqual(visibleCount(), afterBoot + 1, "splash replays for a new backend process");
assert.strictEqual(posts.length, 2);
assert.match(posts[1].body.message, /NEW process \(111-1 -> 222-2: BCM restarted\)/);

// 3) Same new process again after a short drop: nothing.
now += 3000; runTimers();
dataWs().close();
now += 1500; runTimers();
open();
frame({ _server_instance: "222-2", rpm: 830 });
assert.strictEqual(visibleCount(), afterBoot + 1);

console.log("ok");
