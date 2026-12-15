// Contact sheet of the 1024x600 renders (the current 7" panel).
"use strict";
const path = require("path"), fs = require("fs");
const { chromium } = require("playwright");
const dir = process.argv[2];
const items = [
  // All concepts in the same theme (heritage) so they compare like for like.
  ["current_heritage_1024x600.png", "Obecnie: A1", "punkt odniesienia"],
  ["concept1_heritage_1024x600.png", "1. Cannocchiale", "heritage"],
  ["concept2_heritage_1024x600.png", "2. Media na pierwszym planie", "heritage"],
  ["concept3_heritage_1024x600.png", "3. Plansza kafelków", "heritage"],
  ["concept4_heritage_1024x600.png", "4. Pilot", "heritage"],
  ["concept4_heritage-alert_1024x600.png", "4. Pilot", "ostrzeżenie: rezerwa"],
  ["concept1_heritage-estimate_1024x600.png", "1. Cannocchiale", "zasięg szacowany"],
  ["concept1_heritage-nodata_1024x600.png", "1. Cannocchiale", "brak danych"],
];
const cells = items.map(([f, t, s]) => `<figure><img src="data:image/png;base64,${fs.readFileSync(path.join(dir, f)).toString("base64")}">
  <figcaption><b>${t}</b><span>${s}</span></figcaption></figure>`).join("");
const html = `<!doctype html><meta charset="utf-8"><style>
@font-face{font-family:PS;src:url("file://${dir}/fonts/public-sans-latin.ttf")}
@font-face{font-family:PS;src:url("file://${dir}/fonts/public-sans-latin-ext.ttf");unicode-range:U+0100-02BA}
body{margin:0;background:#18181b;color:#f4f4f5;font-family:PS,sans-serif;padding:28px 28px 8px}
h1{font-size:26px;margin:0 0 4px;font-weight:400} p{margin:0 0 20px;color:#a1a1aa;font-size:15px}
.g{display:grid;grid-template-columns:repeat(4,480px);gap:22px}
figure{margin:0} img{width:480px;height:281px;display:block;border-radius:6px;box-shadow:0 0 0 1px #3f3f46}
figcaption{padding:8px 2px 14px;font-size:15px;display:flex;gap:10px;align-items:baseline}
figcaption span{color:#a1a1aa;font-size:13px}</style>
<h1>A1: propozycje nowego ekranu głównego</h1><p>Rendery 1024×600 (obecny ekran 7"), wszystkie w motywie heritage. Pozostałe motywy, stany i 1540×720 w osobnych plikach.</p>
<div class="g">${cells}</div>`;
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 4 * 480 + 3 * 22 + 56, height: 800 }, deviceScaleFactor: 1 });
  await p.setContent(html); await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: path.join(dir, "overview.png"), fullPage: true });
  await b.close();
})();
