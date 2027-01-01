// Headless-Chromium check of the parking sensors on the reverse view
// (app.js, data from src/parking/sensors.py), for tests/test_parking_sensors.py.
// Without playwright / Chromium it prints "SKIP: <reason>" and exits 0.
// Checked: values and zones change live, a faulty or unknown sensor is never
// shown as free, the notes, and all four zones stay inside the picture.
// SHOTS=<dir> also writes screenshots.
"use strict";

const fs = require("fs");
const path = require("path");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) {
    process.stdout.write("SKIP: playwright not installed\n");
    process.exit(0);
}
const WEB = path.resolve(__dirname, "..", "..", "src", "dashboard", "web");
const SHOTS = process.env.SHOTS || "";
const MIME = { ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
               ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
               ".ttf": "font/ttf", ".woff2": "font/woff2", ".woff": "font/woff" };
// Stands in for the camera picture.
const CAM = `<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="#556"/>
<rect y="330" width="1280" height="390" fill="#3a3a3f"/><rect x="560" y="210" width="420" height="300" rx="30" fill="#8a2b2b"/></svg>`;
function check(ok, msg) { if (!ok) throw new Error(msg); }

(async () => {
    let browser;
    try { browser = await chromium.launch(); } catch (e) {
        process.stdout.write("SKIP: Chromium does not start\n");
        return;
    }
    try {
        const ctx = await browser.newContext({ viewport: { width: 1520, height: 720 }, deviceScaleFactor: SHOTS ? 2 : 1 });
        const page = await ctx.newPage();
        const errors = [];
        page.on("pageerror", (e) => errors.push(e.message));
        await ctx.route("**/*", async (route) => {
            const url = new URL(route.request().url());
            if (url.origin !== "http://localhost:5002") return route.abort();
            const p = url.pathname;
            if (p === "/api/camera/stream") {
                return url.searchParams.get("cam") === "rear"
                    ? route.fulfill({ contentType: "image/svg+xml", body: CAM }) : route.abort();
            }
            if (/^\/(api|bt|aa)\//.test(p)) {
                return route.fulfill({ contentType: "application/json",
                                       body: p === "/api/boot_mode" ? '{"boot_mode":"cold"}' : "{}" });
            }
            const file = path.resolve(WEB, "." + (p === "/" ? "/index.html" : p));
            if (!file.startsWith(WEB) || !fs.existsSync(file)) return route.fulfill({ status: 404, body: "" });
            return route.fulfill({ contentType: MIME[path.extname(file)] || "application/octet-stream",
                                   body: fs.readFileSync(file) });
        });
        await page.addInitScript(() => {
            window.__ws = [];
            window.WebSocket = class {
                constructor(url) { this.url = url; window.__ws.push(this); }
                send() {} close() {} addEventListener() {} removeEventListener() {}
            };
            window.__push = (d) => window.__ws.forEach((ws) => {
                if (/\/ws$/.test(ws.url) && ws.onmessage) ws.onmessage({ data: JSON.stringify(d) });
            });
        });
        await page.goto("http://localhost:5002/");
        await page.waitForFunction(() => typeof App !== "undefined" && App.getCurrentScreen
                                         && App.getCurrentScreen() === "a1");
        await page.evaluate(() => {
            if (typeof Splash !== "undefined" && Splash.hide) Splash.hide();
            const s = document.getElementById("bcm-splash-overlay");
            if (s) s.remove();
        });

        const show = async (distances, sensors, status) => {
            await page.evaluate((d) => window.__push(d), {
                camera_active: "rear", parking_distances: distances,
                parking_state: { status: status || "ok", sensors },
            });
            await page.waitForTimeout(700);        // 200 ms refresh + 300 ms transition
            return page.evaluate(() => {
                const pic = document.getElementById("reverse-zones").parentElement.getBoundingClientRect();
                return {
                    values: [...document.querySelectorAll("[data-pdc-value]")].map((e) => e.textContent),
                    zones: [...document.querySelectorAll("[data-pdc-zone]")].map((e) => {
                        const r = e.getBoundingClientRect();
                        return { h: Math.round(r.height), inside: r.left >= pic.left - 1 && r.right <= pic.right + 1 && r.bottom <= pic.bottom + 1 };
                    }),
                    closest: document.getElementById("reverse-closest").textContent,
                    note: document.getElementById("reverse-pdc-note").textContent,
                };
            });
        };
        let s = await show([2.5, 0.8, 0.4, 0.2], ["clear", "ok", "ok", "ok"]);
        check(s.values[1] === "0.8m" && !/m$|--/.test(s.values[0]), "values: " + s.values);
        check(s.zones[0].h === 0 && s.zones[1].h > 0 && s.zones[2].h > s.zones[1].h && s.zones[3].h > s.zones[2].h, "zones grow: " + JSON.stringify(s.zones));
        check(s.zones.every((z) => z.inside), "zones inside the picture");
        check(s.closest === "0.2" && s.note === "", "closest " + s.closest);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "cofanie_czujniki.png") });
        s = await show([null, 1.5, null, 2.5], ["fault", "ok", "unknown", "clear"]);
        check(s.values[0] !== "--" && s.values[0] !== s.values[3] && s.values[2] === "--", "fault: " + s.values);
        check(s.closest === "1.5", "closest is refreshed: " + s.closest);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "cofanie_blad_czujnika.png") });
        s = await show([null, null, null, null], ["unknown", "unknown", "unknown", "unknown"], "uncalibrated");
        check(s.closest === "--" && s.note !== "" && s.values.every((v) => v === "--"), "not calibrated: " + JSON.stringify(s));
        check(errors.length === 0, "page errors: " + errors.join("; "));
        process.stdout.write("OK\n");
    } finally { await browser.close(); }
})().catch((e) => { process.stderr.write(String(e.stack || e) + "\n"); process.exit(1); });
