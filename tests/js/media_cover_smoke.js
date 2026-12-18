// Album art from Android Auto (components/media-player.js coverUrl /
// syncCover, components/appbar.js chip), for tests/test_frontend_gestures.py.
// Plain node + assert against a tiny fake DOM. Prints "ok" on success.
"use strict";
const assert = require("assert");
const path = require("path");

const WEB = path.join(__dirname, "..", "..", "src", "dashboard", "web", "js");
global.App = { t: (k, d) => d || k, getConfig: () => ({ temp_unit: "C" }),
               getCurrentScreen: () => "a3" };

// ── fake DOM: elements with attributes, children, querySelector(All) ────
class El {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.attrs = {}; this.children = [];
                       this.className = ""; this.parent = null; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    hasAttribute(k) { return k in this.attrs; }
    insertBefore(c, ref) { c.parent = this; const i = ref ? this.children.indexOf(ref) : -1;
                           if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; }
    get firstChild() { return this.children[0] || null; }
    remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); }
    _all() { return this.children.flatMap((c) => [c, ...c._all()]); }
    querySelector(sel) {
        assert.strictEqual(sel, "img.bcm-cover");
        return this._all().find((c) => c.tagName === "IMG" && c.className === "bcm-cover") || null;
    }
    querySelectorAll(sel) {
        assert.strictEqual(sel, "[data-cover-host]");
        return this._all().filter((c) => c.hasAttribute("data-cover-host"));
    }
}
global.document = { createElement: (t) => new El(t) };
const MediaPlayer = require(path.join(WEB, "components", "media-player.js"));
const AppBar = require(path.join(WEB, "components", "appbar.js"));

// coverUrl: only a positive integer counter makes a URL.
assert.strictEqual(MediaPlayer.coverUrl({ media_cover: 3 }), "/api/media/cover?v=3");
for (const bad of [null, undefined, 0, -1, 1.5, "3", true, NaN, "x\"><script>"]) {
    assert.strictEqual(MediaPlayer.coverUrl({ media_cover: bad }), "", String(bad));
}
assert.strictEqual(MediaPlayer.coverUrl(null), "");

// Every render path marks its cover slot.
const data = { bt_media_title: "T", bt_media_artist: "A", audio_volume: 50 };
assert.ok(MediaPlayer.renderA1c(data).includes("data-cover-host"));
assert.ok(MediaPlayer.renderHeritage(data).includes("data-cover-host"));

// syncCover: picture in, icon hidden only after load, out again on None.
const root = new El("div");
const host = root.insertBefore(new El("div"), null);
host.setAttribute("data-cover-host", "");
host.insertBefore(new El("span"), null);                     // the icon
MediaPlayer.syncCover({ media_cover: 7 }, root);
const img = host.querySelector("img.bcm-cover");
assert.ok(img && img.getAttribute("src") === "/api/media/cover?v=7");
assert.strictEqual(host.getAttribute("data-has-cover"), null);   // not loaded yet
img.onload();
assert.strictEqual(host.getAttribute("data-has-cover"), "1");
MediaPlayer.syncCover({ media_cover: 7 }, root);                  // same: untouched
assert.strictEqual(host.children.filter((c) => c.tagName === "IMG").length, 1);
MediaPlayer.syncCover({ media_cover: 8 }, root);
assert.strictEqual(img.getAttribute("src"), "/api/media/cover?v=8");
img.onerror();
assert.strictEqual(host.getAttribute("data-has-cover"), null);
MediaPlayer.syncCover({ media_cover: null }, root);
assert.strictEqual(host.querySelector("img.bcm-cover"), null);
MediaPlayer.syncCover({}, null);                                  // no root: no throw

// App bar chip: tap goes to A1 and the icon sits in a cover slot.
const bar = AppBar.render("heritage", { bt_media_title: "Song" });
const chip = bar.slice(bar.indexOf('class="np-chip"'));
assert.ok(chip.includes("App.navigateTo('a1')"), "chip opens A1");
assert.ok(chip.includes('class="np-art" data-cover-host'));
console.log("ok");
