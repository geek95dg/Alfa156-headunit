// jw.org video on the BCM screen (components/jw_video.js, music_overlay.js,
// the player page) against the REAL dashboard server, for
// tests/test_jw_video_browser.py: argv[2] = its URL, argv[3] = a .webm that
// stands in for jw.org's file. Nothing leaves the machine. Checks:
//  - the picture plays inside the player card, "Powiększ" fills that window,
//    and Android Auto (A2) is never covered unless "Obok Android Auto";
//  - on A1 it sits exactly on the cover, in every layout, touches pass to it;
//  - the source captions say BCM / video, not phone;
//  - the A1 buttons drive the video; a stop returns the cover;
//  - the icons are drawn (from the bundled fonts, not system glyphs).
// Prints "ok" or "SKIP: <reason>". Screenshots go to $JWV_SHOT_DIR.
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

let chromium;
try {
    ({ chromium } = require("playwright"));
} catch (e) {
    process.stdout.write("SKIP: playwright not installed\n");
    process.exit(0);
}
const [, , BASE, WEBM] = process.argv;
const SHOTS = process.env.JWV_SHOT_DIR || "";

const near = (a, b, what) => {
    for (const k of ["x", "y", "width", "height"]) {
        assert.ok(Math.abs(a[k] - b[k]) <= 2, `${what}: ${JSON.stringify(a)} vs ${JSON.stringify(b)}`);
    }
};

async function run(browser, W, H, layouts) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: SHOTS ? 2 : 1 });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await ctx.route((u) => u.origin !== new URL(BASE).origin, (route) => (
        /\.mp4$/.test(route.request().url())
            ? route.fulfill({ status: 200, contentType: "video/webm", body: fs.readFileSync(WEBM) })
            : route.abort()));
    const shot = async (name) => {
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}_${W}x${H}.png`) });
    };
    const post = (url, body) => page.evaluate(([u, b]) => fetch(u, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b),
    }).then((r) => r.status), [url, body || {}]);
    const place = (p) => page.waitForFunction((want) => {
        const e = document.getElementById("jw-video");
        return e && (want ? !e.hidden && e.dataset.place === want : e.hidden);
    }, p, { timeout: 8000 });
    const box = (sel) => page.locator(sel).first().boundingBox();
    const playing = () => page.waitForFunction(() => {
        const v = document.querySelector("#jw-video video");
        return v && !v.paused && v.currentTime > 0;
    }, null, { timeout: 8000 });
    const paused = () => page.waitForFunction(() => document.querySelector("#jw-video video").paused);

    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof App !== "undefined" && DataStore.getAll().music_enabled === true);
    await page.evaluate(() => {
        if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
        const e = document.getElementById("bcm-splash-overlay");
        if (e) e.remove();
        App.navigateTo("a2");
    });

    // ── the player window ──
    await page.evaluate(() => MusicOverlay.open());
    const frame = page.frameLocator("#music-overlay iframe");
    await frame.locator('[data-sub="vid"]').click();
    await frame.locator("#vid-cats .name").first().click();
    await frame.locator(".vid-card").first().click();
    await place("slot");
    await playing();
    near(await box("#jw-video"), await frame.locator("#np-art").boundingBox(), "video vs card");
    await frame.locator("#np-title", { hasText: "Film 1" }).waitFor();
    // Everything of the card is on the screen, and under the picture.
    for (const sel of ["#np-play", "#vid-full", "#vid-beside", '[data-m="stop"]']) {
        const b = await frame.locator(sel).boundingBox();
        assert.ok(b && b.y + b.height <= H + 1, `${sel} off screen ${JSON.stringify(b)}`);
    }
    // An icon is one glyph of the icon font: as wide as high, not a word.
    for (const sel of ["#np-play .i", '[data-m="next"] .i', "#np-shuffle .i"]) {
        const b = await frame.locator(sel).boundingBox();
        assert.ok(b && b.width < b.height * 1.4, `${sel}: not an icon ${JSON.stringify(b)}`);
    }
    await page.waitForTimeout(400);
    await shot("okno_muzyka");
    await frame.locator("#np-play").click();
    await paused();
    await frame.locator("#np-play").click();
    await playing();
    await frame.locator("#vid-full").click();
    await place("full");
    near(await box("#jw-video"), { x: 0, y: 0, width: W, height: H }, "full");
    await shot("okno_powiekszone");
    await page.locator('#jw-video [aria-label="Wideo w odtwarzaczu"]').click();
    await place("slot");

    // ── Android Auto stays uncovered ──
    await page.evaluate(() => MusicOverlay.close());
    assert.strictEqual(await page.evaluate(() => App.getCurrentScreen()), "a2");
    await place("");
    await playing();        // the sound goes on
    assert.strictEqual(await page.evaluate(() => /jwv-/.test(document.body.className)), false);
    near(await box("#aa-canvas"), { x: 0, y: 0, width: W, height: H }, "AA canvas");

    // ── A1: on the cover ──
    for (const layout of layouts) {
        await post("/api/config", { a1_layout: layout });
        await page.evaluate(async () => { App.navigateTo("a3"); });
        await page.waitForTimeout(400);
        await page.evaluate(async (l) => {
            App.getConfig().a1_layout = l;
            App.navigateTo("a1");
        }, layout);
        await place("cover");
        await page.waitForTimeout(300);
        near(await box("#jw-video"), await box("main [data-cover-host]"), "cover " + layout);
        const caption = await page.evaluate(() => {
            const e = document.querySelector("main [data-media-src]");
            return e ? e.children[1].textContent : "";
        });
        if (caption) assert.ok(/^Wideo/.test(caption), `${layout}: caption "${caption}"`);
        assert.strictEqual(await page.locator("#media-title").textContent(), "Film 1");
        await shot("a1_" + layout);
        if (layout === "nav") {
            // Guidance wins over the picture; the sound goes on.
            await post("/test/nav/1");
            await place("");
            await playing();
            await shot("a1_nav_prowadzenie");
            await post("/test/nav/0");
            await place("cover");
        }
    }
    await page.locator("#media-playpause").click();
    await paused();
    await page.waitForFunction(() => document.getElementById("media-playpause").textContent === "play_arrow");
    await page.locator("#media-playpause").click();
    await playing();
    await page.locator("main [data-cover-host]").click();      // through the picture
    await page.waitForFunction(() => MediaSource.isOpen());
    await page.evaluate(() => MediaSource.close());

    // ── next to AA, only when asked ──
    await page.evaluate(() => JwVideo.beside());
    await place("split");
    assert.strictEqual(await page.evaluate(() => App.getCurrentScreen()), "a2");
    await page.waitForTimeout(300);
    await shot("obok_aa");
    await page.locator('#jw-video [aria-label="Wideo w odtwarzaczu"]').click();
    await place("slot");

    // ── stop ──
    await frame.locator('[data-m="stop"]').click();
    await place("");
    await page.waitForFunction(() => DataStore.getAll().media_source === "bt");
    await page.waitForTimeout(1200);
    await shot("okno_bez_wideo");
    await page.evaluate(() => MusicOverlay.close());
    assert.deepStrictEqual(errors, []);
    await ctx.close();
}

(async () => {
    let browser;
    try {
        browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
    } catch (e) {
        process.stdout.write("SKIP: chromium not available (" + String(e.message).split("\n")[0] + ")\n");
        process.exit(0);
    }
    if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
    try {
        await run(browser, 1024, 600, ["classic", "dials", "tiles", "music", "nav"]);
        await run(browser, 1540, 720, ["music"]);
    } finally {
        await browser.close();
    }
    process.stdout.write("ok\n");
})().catch((e) => {
    process.stderr.write(String(e && e.stack || e) + "\n");
    process.exit(1);
});
