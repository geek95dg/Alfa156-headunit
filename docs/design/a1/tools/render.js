// Render every mockup and LINT it: node render.js <dir> [filter]
// Exit code 1 when any check fails, so this is the mockups' test.
// Checks (v2: the v1 check only looked at the viewport and missed text
// sticking out of its own box and text drawn over dial ticks/needles):
//   1. nothing sticks out of the viewport;
//   2. HTML text stays inside its card/chip/window and is not truncated
//      (ellipsis or line-clamp cut) with the test strings;
//   3. SVG text: inside its data-box rect, no overlap with other text, with
//      tick lines (.tk) or needles/pointers ([data-seg]);
//   4. legibility on the 7" panel: text >= 13 px, contrast >= 4.5:1
//      (3:1 for large text: >= 24 px, or >= 18.7 px bold); the app bar is
//      the app's own and is skipped;
//   5. touch targets (.btn .b .act .pill .mb .chip .tap) >= 48x48 px.
"use strict";
const path = require("path");
const { chromium } = require("playwright");
const [dir, filter] = process.argv.slice(2);

// [concept, theme, state, query extras, sizes]
const BOTH = [[1024, 600], [1540, 720]], SEVEN = [[1024, 600]];
const M = [];
for (const c of [1, 2, 3, 4]) for (const t of ["heritage", "modern", "autodelta"]) M.push([c, t, "", "", BOTH]);
for (const t of ["heritage", "modern", "autodelta"]) M.push([4, t, "alert", "", BOTH]);
for (const c of [1, 4]) for (const s of ["estimate", "stale", "nodata"]) M.push([c, "heritage", s, "", BOTH]);
// UI scale 115 % and English labels on the 7" panel (the tight case).
for (const c of [1, 4]) {
  M.push([c, "heritage", "", "k=1.15", SEVEN]);
  M.push([c, "heritage", "", "lang=en", SEVEN]);
  M.push([c, "heritage", "", "lang=en&k=1.15", SEVEN]);
}
M.push([4, "heritage", "alert", "lang=en&k=1.15", SEVEN]);

function lint() {
  const errs = [];
  const W = innerWidth, H = innerHeight;
  const name = (e) => (e.className && (e.className.baseVal ?? e.className)) || e.tagName.toLowerCase();
  const rgb = (c) => { const m = String(c).match(/[\d.]+/g); return m ? m.map(Number) : null; };
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const cr = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const hex = (v) => [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16));
  const bgOf = (el) => {
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      const s = getComputedStyle(e);
      const c = rgb(s.backgroundColor);
      if (c && (c.length < 4 || c[3] > .5)) return c.slice(0, 3);
      if (s.backgroundImage && s.backgroundImage !== "none") {
        // First colour stop of a gradient (cards use a 2-stop vertical one).
        const m = s.backgroundImage.match(/#[0-9a-f]{6}|rgba?\([^)]+\)/i);
        if (m) return m[0][0] === "#" ? hex(m[0]) : rgb(m[0]).slice(0, 3);
      }
    }
    return rgb(getComputedStyle(document.body).backgroundColor).slice(0, 3);
  };
  const inAppbar = (e) => !!e.closest(".appbar");
  // 1. viewport
  for (const e of document.querySelectorAll("body *")) {
    const b = e.getBoundingClientRect();
    if (b.width && (b.right > W + 1 || b.bottom > H + 1 || b.left < -1 || b.top < -1)) errs.push(`viewport: ${name(e)}`);
  }
  // 2 + 4. HTML text
  const boxSel = ".chip,.mini > div,.cell,.t,.media,.ctx,.minimedia,.act,.pill,.btn,.tag,.srcchip,.win";
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const txt = n.textContent.trim();
    const el = n.parentElement;
    if (!txt || !el || el.closest("svg") || inAppbar(el) || el.closest(".logo-ph")) continue;
    const s = getComputedStyle(el);
    if (s.fontFamily.includes("Material")) continue;
    const r = document.createRange(); r.selectNodeContents(n);
    const tb = r.getBoundingClientRect();
    if (!tb.width) continue;
    const box = el.closest(boxSel);
    if (box) {
      const bb = box.getBoundingClientRect();
      if (tb.left < bb.left - .5 || tb.right > bb.right + .5 || tb.top < bb.top - .5 || tb.bottom > bb.bottom + .5)
        errs.push(`text out of ${name(box)}: "${txt.slice(0, 30)}"`);
    }
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const es = getComputedStyle(e);
      if (es.overflow === "visible" && es.overflowX === "visible") continue;
      if (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1) {
        errs.push(`truncated: "${txt.slice(0, 30)}" in ${name(e)}`); break;
      }
    }
    const fs = parseFloat(s.fontSize), bold = parseInt(s.fontWeight, 10) >= 700;
    if (fs < 13) errs.push(`small text ${fs.toFixed(1)}px: "${txt.slice(0, 30)}"`);
    const large = fs >= 24 || (bold && fs >= 18.66);
    const c = cr(rgb(s.color).slice(0, 3), bgOf(el));
    if (c < (large ? 3 : 4.5)) errs.push(`contrast ${c.toFixed(2)} (${fs.toFixed(0)}px): "${txt.slice(0, 30)}"`);
  }
  // 3 + 4. SVG text
  const segHits = (a, b, r) => {
    // Liang-Barsky segment vs rect.
    let t0 = 0, t1 = 1; const dx = b.x - a.x, dy = b.y - a.y;
    for (const [p, q] of [[-dx, a.x - r.l], [dx, r.r - a.x], [-dy, a.y - r.t], [dy, r.b - a.y]]) {
      if (p === 0) { if (q < 0) return false; } else { const t = q / p; if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; } else { if (t < t0) return false; if (t < t1) t1 = t; } }
    }
    return true;
  };
  for (const svg of document.querySelectorAll("svg")) {
    const texts = [...svg.querySelectorAll("text")].filter((t) => t.textContent.trim());
    const ink = texts.map((t) => {
      // Font box → ink box: digits/letters fill ~70 % of the em box.
      const b = t.getBoundingClientRect(); const pad = b.height * .16;
      return { t, l: b.left, r: b.right, t_: b.top + pad, b: b.bottom - pad };
    }).map((o) => ({ ...o, t: o.t, top: o.t_ }));
    const segs = [];
    for (const ln of svg.querySelectorAll("line.tk")) {
      const m = ln.getScreenCTM(); const P = (x, y) => new DOMPoint(x, y).matrixTransform(m);
      segs.push([P(ln.x1.baseVal.value, ln.y1.baseVal.value), P(ln.x2.baseVal.value, ln.y2.baseVal.value), "tick"]);
    }
    for (const p of svg.querySelectorAll("[data-seg]")) {
      const [x1, y1, x2, y2] = p.dataset.seg.split(",").map(Number);
      const m = p.getScreenCTM(); const P = (x, y) => new DOMPoint(x, y).matrixTransform(m);
      segs.push([P(x1, y1), P(x2, y2), "needle"]);
    }
    const scale = svg.getBoundingClientRect().width / svg.viewBox.baseVal.width;
    ink.forEach((a, i) => {
      const label = a.t.textContent.trim().slice(0, 20);
      const R = { l: a.l, r: a.r, t: a.top, b: a.b };
      for (const [p, q, kind] of segs) if (segHits(p, q, R)) errs.push(`svg text on ${kind}: "${label}"`);
      for (let j = i + 1; j < ink.length; j++) {
        const o = ink[j];
        if (a.l < o.r && o.l < a.r && a.top < o.b && o.top < a.b) errs.push(`svg text overlap: "${label}" / "${o.t.textContent.trim().slice(0, 20)}"`);
      }
      const boxId = a.t.dataset.box;
      if (boxId) {
        const bb = svg.querySelector("#" + boxId).getBoundingClientRect();
        const tb = a.t.getBoundingClientRect();
        if (tb.left < bb.left || tb.right > bb.right || a.top < bb.top || a.b > bb.bottom) errs.push(`svg text out of #${boxId}: "${label}"`);
      }
      // Size: own font-size (or a tspan's) times the SVG's scale.
      for (const e of [a.t, ...a.t.querySelectorAll("tspan")]) {
        const px = parseFloat(getComputedStyle(e).fontSize) * scale;
        if (px < 13) errs.push(`small svg text ${px.toFixed(1)}px: "${e.textContent.trim().slice(0, 20)}"`);
      }
    });
  }
  // 5. touch targets
  for (const e of document.querySelectorAll(".btn,.b,.act,.pill,.mb,.chip,.tap")) {
    const b = e.getBoundingClientRect();
    if (b.width < 47.5 || b.height < 47.5) errs.push(`target ${Math.round(b.width)}x${Math.round(b.height)}: ${name(e)} "${e.textContent.trim().slice(0, 15)}"`);
  }
  return [...new Set(errs)];
}

(async () => {
  const browser = await chromium.launch();
  let fails = 0, count = 0;
  for (const [c, theme, state, extra, sizes] of M) {
    for (const [W, H] of sizes) {
      const tag = `${theme}${state ? "-" + state : ""}${extra ? "-" + extra.replace(/[=&.]/g, "") : ""}`;
      const file = `concept${c}_${tag}_${W}x${H}.png`;
      if (filter && !file.includes(filter)) continue;
      const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
      page.on("pageerror", (e) => { console.error("pageerror", file, e.message); fails++; });
      const q = `?theme=${theme}` + (state ? `&state=${state}` : "") + (extra ? "&" + extra : "");
      await page.goto("file://" + path.join(dir, `concept${c}.html`) + q);
      await page.evaluate(() => document.fonts.ready);
      await page.waitForTimeout(150);
      const errs = await page.evaluate(lint);
      // Only the reference set is kept as PNGs; the k/lang variants are
      // checked and saved too (they are the regression evidence).
      await page.screenshot({ path: path.join(dir, file) });
      count++;
      if (errs.length) { fails++; console.log(`FAIL ${file}\n  - ${errs.join("\n  - ")}`); }
      else console.log(`ok   ${file}`);
      await page.close();
    }
  }
  await browser.close();
  console.log(`\n${count} renders, ${fails} failing`);
  process.exitCode = fails ? 1 : 0;
})().catch((e) => { console.error(e); process.exit(1); });
