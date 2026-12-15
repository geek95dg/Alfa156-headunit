// Shared mockup helpers: theme / state / language / scale from the query
// string, the app bar, one consistent set of fake car data, and the
// "cannocchiale" dial (deep cowled tube with a chrome ring, like the Alfa
// Romeo 156 cluster) as inline SVG.
//   ?theme=heritage|modern|autodelta
//   ?state=normal|estimate|stale|nodata|alert   (degraded fuel/coolant states)
//   ?lang=pl|en                                  (EN overflow check)
//   ?k=1.15                                      (Settings "Skala interfejsu" 115 %)
const Q = new URLSearchParams(location.search);
const THEME = Q.get("theme") || document.body.dataset.theme || "heritage";
const STATE = Q.get("state") || "normal";
const LANG = Q.get("lang") === "en" ? "en" : "pl";
document.body.dataset.theme = THEME;
document.body.dataset.state = STATE;
document.documentElement.lang = LANG;
function setK() {
  // Same rule as the app's #bcm-adaptive-rem: 1.0 on 1024x600, 1.2 on 1540x720;
  // the UI-scale setting multiplies it (themes.css --ui-k).
  const ui = parseFloat(Q.get("k") || "1");
  const k = Math.min(innerWidth / 1024, innerHeight / 600) * (ui > 0.5 && ui < 2 ? ui : 1);
  document.documentElement.style.setProperty("--k", k.toFixed(3));
  document.body.classList.toggle("wide", innerWidth / innerHeight >= 2);
}
setK();

// Strings: the existing app keys (src/dashboard/i18n.py) where one exists,
// marked "new" where the concept needs a new key (listed in PROPOZYCJE.md).
const STR = {
  a1_fuel: ["Paliwo", "Fuel"], a1_coolant: ["Silnik", "Engine"],
  a1_no_data: ["brak danych", "no data"], a1_estimate: ["szac.", "est."],
  a1_approx: ["przybl.", "approx."], a1_fuel_stale: ["wpisz licznik", "enter odometer"],
  a1_range: ["zasięg", "range"],
  // new keys
  a1_coolant_ok: ["w normie", "normal"], a1_in_tank: ["w baku", "in tank"],
  a1_avg_l100: ["średnio", "average"], a1_battery: ["akumulator", "battery"],
  a1_today: ["dziś", "today"], a1_range_km: ["km zasięgu", "km range"],
  a1_icing: ["możliwa gołoledź", "possible ice"], a1_service: ["do serwisu", "to service"],
  a1_music_phone: ["Muzyka z telefonu", "Music from phone"],
  a1_reserve_title: ["Rezerwa paliwa", "Fuel reserve"],
  a1_reserve_line: ["Rezerwa — zatankuj wkrótce", "Reserve — refuel soon"],
  a1_hide: ["Ukryj", "Hide"], a1_refuel: ["Tankowanie", "Refuel"], a1_warning: ["Ostrzeżenie", "Warning"],
  a1_when_stopped: ["na postoju", "when stopped"],
};
const L = (k) => (STR[k] || [k, k])[LANG === "en" ? 1 : 0];
const NUM = (s) => (LANG === "en" ? String(s).replace(",", ".") : String(s));

// One consistent fake data set, computed like the backend does
// (web_viewer.py a1_fuel_range: range to EMPTY = litres / l100 * 100,
// rounded to 10 km; tank 63 l, reserve 8 l, consumption 6.2 l/100):
//   62 % = 39 l → 630 km (to the reserve: 31 l → 500 km)
//   11 % =  7 l → 110 km (below the 8 l reserve: fuel_log.in_reserve)
const CAR = (() => {
  const fuel = { pct: 62, litres: 39, range: 630, src: "sensor" };
  const coolant = { c: 88, src: "sensor" };
  if (STATE === "estimate") Object.assign(fuel, { src: "estimate" }), Object.assign(coolant, { src: "gauge", approx: true });
  if (STATE === "stale") Object.assign(fuel, { src: "stale", pct: null, litres: null, range: null });
  if (STATE === "nodata") Object.assign(fuel, { src: "none", pct: null, litres: null, range: null }),
    Object.assign(coolant, { src: "none", c: null });
  if (STATE === "alert") Object.assign(fuel, { pct: 11, litres: 7, range: 110 });
  return { fuel, coolant, l100: "6,2", volts: "14,1", today: 47, ext: 2 };
})();

const DEGREE = "°";
function appbar() {
  // components/appbar.js render(): phone cluster (signal, battery %) shows
  // while a phone is connected; the weather-alert icon (icing → ac_unit,
  // severity "info" #38bdf8) only when modules.weather_alerts has one.
  return `<header class="appbar">
    <div class="side"><span class="time">21:49</span><span class="date">${LANG === "en" ? "TUE DEC 15" : "WT 15 GRU"}</span>
      <span class="ph"><span class="ms">signal_cellular_alt</span><span class="ms">battery_5_bar</span>78%</span></div>
    <div class="logo-ph">LOGO</div>
    <div class="side r">
      <span class="ms fill" style="font-size:calc(22px*var(--k));color:#38bdf8">ac_unit</span>
      <span class="ext">${CAR.ext}${DEGREE}C</span>
      <span class="ms fill" style="font-size:calc(19px*var(--k));color:#22c55e">bluetooth</span>
      <span class="ms i">equalizer</span><span class="ms i">settings</span><span class="ms i" style="font-size:calc(26px*var(--k))">restart_alt</span>
    </div></header>`;
}

// ---- Cannocchiale dial -------------------------------------------------
// viewBox 0..200; 240° sweep from 150° (lower left) to 390° (lower right);
// the free bottom sector holds the readout, like the LCD window on a real
// cluster. Colours come from the theme tokens (CSS variables).
const RAD = Math.PI / 180;
const A0 = 150, SWEEP = 240;
const pt = (r, a) => [100 + r * Math.cos(a * RAD), 100 + r * Math.sin(a * RAD)];
const f = (n) => Math.round(n * 10) / 10;
function arc(r, a, b) {
  const [x0, y0] = pt(r, a), [x1, y1] = pt(r, b);
  return `M${f(x0)} ${f(y0)} A${r} ${r} 0 ${b - a > 180 ? 1 : 0} 1 ${f(x1)} ${f(y1)}`;
}

// Coolant has NO "90" numeral on purpose: the needle parks at ~88-92 °C
// for the whole drive, i.e. at the top of the sweep, and would cross a
// numeral there all the time. The 90 major tick stays; the readout window
// carries the exact number anyway.
const DIAL_KINDS = {
  fuel: { min: 0, max: 100, marks: [[0, "0"], [50, "½"], [100, "1"]], minor: 8,
          zones: [[0, 13, "bad"], [13, 25, "warn"], [25, 100, "ok"]], icon: "local_gas_station" },
  coolant: { min: 50, max: 130, marks: [[50, "50"], [130, "130"]], minor: 8,
             zones: [[50, 60, "cold"], [60, 80, "warming"], [80, 100, "ok"], [100, 105, "warn"], [105, 130, "bad"]],
             icon: "thermostat" },
};
function levelOf(kind, v) {
  for (const [a, b, z] of DIAL_KINDS[kind].zones) if (v >= a && v < b) return z;
  return DIAL_KINDS[kind].zones.slice(-1)[0][2];
}

// The readout of one dial for the current CAR state (fuel / coolant),
// with the app's degraded states: estimate "~ szac.", stale "?", none "—".
function readout(kind) {
  if (kind === "fuel") {
    const F = CAR.fuel;
    if (F.src === "none") return { value: null, big: "—", unit: "", sub: L("a1_no_data"), lvl: null };
    if (F.src === "stale") return { value: null, big: "?", unit: "", sub: L("a1_fuel_stale"), lvl: "warn" };
    const approx = F.src === "estimate";
    return { value: F.pct, big: (approx ? "~" : "") + F.range, unit: " km", lvl: levelOf("fuel", F.pct),
             sub: approx ? `${F.pct} % · ${L("a1_estimate")}` : `${F.pct} % · ${F.litres} l`, approx };
  }
  const C = CAR.coolant;
  if (C.src === "none") return { value: null, big: "—", unit: "", sub: L("a1_no_data"), lvl: null };
  return { value: C.c, big: (C.approx ? "~" : "") + C.c, unit: DEGREE + "C", lvl: levelOf("coolant", C.c),
           sub: C.approx ? L("a1_approx") : L("a1_coolant_ok"), approx: C.approx };
}

function dial(kind, opts) {
  const o = opts || {};
  const K = DIAL_KINDS[kind];
  const R = readout(kind);
  const id = kind + (o.id || "");
  const fr = (x) => (x - K.min) / (K.max - K.min);
  const ang = (x) => A0 + fr(x) * SWEEP;
  const lvl = R.lvl;
  let s = `<svg class="dial" data-kind="${kind}" viewBox="-12 -16 224 228" aria-hidden="true">
  <defs>
    <linearGradient id="chrome-${id}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="var(--chrome-a)"/><stop offset=".35" stop-color="var(--chrome-b)"/>
      <stop offset=".55" stop-color="var(--chrome-c)"/><stop offset="1" stop-color="var(--chrome-d)"/></linearGradient>
    <radialGradient id="face-${id}" cx=".5" cy=".62" r=".62">
      <stop offset="0" stop-color="var(--face-hi)"/><stop offset=".78" stop-color="var(--face)"/>
      <stop offset="1" stop-color="var(--face-lo)"/></radialGradient>
    <linearGradient id="cowl-${id}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" style="stop-color:var(--cowl);stop-opacity:var(--cowl-op)"/><stop offset=".42" style="stop-color:var(--cowl);stop-opacity:0"/></linearGradient>
    <linearGradient id="hood-${id}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="var(--hood-a)"/><stop offset="1" stop-color="var(--hood-b)"/></linearGradient>
    <pattern id="carbon-${id}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="6" height="6" fill="#0b0b0c"/><rect width="3" height="3" fill="#1a1a1c"/><rect x="3" y="3" width="3" height="3" fill="#151517"/></pattern>
  </defs>`;
  // Hood (the visor over the tube): a crescent above the ring.
  s += `<path d="M${f(pt(110, 196)[0])} ${f(pt(110, 196)[1])} A110 110 0 0 1 ${f(pt(110, 344)[0])} ${f(pt(110, 344)[1])}
        L${f(pt(97, 352)[0])} ${f(pt(97, 352)[1])} A97 97 0 0 0 ${f(pt(97, 188)[0])} ${f(pt(97, 188)[1])} Z" fill="url(#hood-${id})"/>`;
  // Chrome ring + deep face.
  s += `<circle cx="100" cy="100" r="96" fill="none" stroke="url(#chrome-${id})" stroke-width="7"/>`;
  s += `<circle cx="100" cy="100" r="92.5" fill="url(#face-${id})"/>`;
  s += `<circle cx="100" cy="100" r="92.5" fill="url(#carbon-${id})" style="opacity:var(--carbon, 0)"/>`;
  s += `<circle cx="100" cy="100" r="92.5" fill="url(#cowl-${id})"/>`;
  // Zone band on the rim: the active zone lit, the rest dimmed (all dimmed
  // without data, so no colour suggests a reading).
  for (const [a, b, z] of K.zones) {
    s += `<path d="${arc(84, ang(a) + 0.6, ang(b) - 0.6)}" fill="none" stroke-width="5"
          style="stroke:var(--g-${z});stroke-opacity:${z === lvl && R.value !== null ? 1 : "var(--zone-off)"}"/>`;
  }
  // Ticks (class tk: render.js checks that no text touches them).
  const n = K.minor;
  for (let i = 0; i <= n; i++) {
    const a = A0 + (i / n) * SWEEP, major = i % (n / 2) === 0;
    const [x0, y0] = pt(79, a), [x1, y1] = pt(major ? 67 : 72, a);
    s += `<line class="tk" x1="${f(x0)}" y1="${f(y0)}" x2="${f(x1)}" y2="${f(y1)}" style="stroke:var(--numeral)"
          stroke-width="${major ? 3 : 1.4}" stroke-linecap="round" opacity="${major ? 1 : .7}"/>`;
  }
  // Numerals at r=50, the two end ones 8° in from the end ticks so the
  // text never sits on a tick.
  for (const [x, label] of K.marks) {
    let a = ang(x);
    if (x === K.min) a += 8; else if (x === K.max) a -= 8;
    const [lx, ly] = pt(50, a);
    s += `<text x="${f(lx)}" y="${f(ly + 5.3)}" text-anchor="middle" font-size="15" font-weight="500"
          style="fill:var(--numeral)" font-family="Public Sans">${label}</text>`;
  }
  // Readout window in the free lower sector.
  const big = R.big;
  s += `<text x="100" y="161" text-anchor="middle" font-family="Public Sans"
        font-size="${o.compact ? 25 : 29}" font-weight="700" style="fill:var(--text)">${big}${R.unit ? `<tspan font-size="13" font-weight="600" dx="2" style="fill:var(--mid)">${R.unit}</tspan>` : ""}</text>`;
  s += `<text x="100" y="178" text-anchor="middle" font-family="Public Sans" font-size="11" font-weight="600"
        style="fill:${lvl ? `var(--g-${lvl}-txt)` : "var(--mid)"}">${R.sub}</text>`;
  // Needle (tapered, theme colour). Without a value it is parked at the
  // stop and greyed out, like a cluster with the ignition off.
  const a = R.value === null ? A0 - 14 : ang(R.value);
  const nfill = R.value === null ? "var(--dim)" : "var(--needle)";
  s += `<g transform="rotate(${f(a)} 100 100)" opacity="${R.value === null ? .55 : 1}">
     <path data-seg="86,100,178,100" d="M86 97.6 L178 99.3 L178 100.7 L86 102.4 Z" style="fill:${nfill}"/>
     <path d="M86 97.6 L178 99.3 L178 100.7 L86 102.4 Z" style="fill:${nfill}" opacity=".35" filter="blur(1.6px)"/></g>`;
  s += `<circle cx="100" cy="100" r="10" style="fill:var(--hub);stroke:url(#chrome-${id})" stroke-width="2.4"/>`;
  s += `<foreignObject x="86" y="112" width="28" height="24"><div xmlns="http://www.w3.org/1999/xhtml"
        style="text-align:center;font:18px 'Material Symbols Outlined';color:var(--dim);line-height:24px">${K.icon}</div></foreignObject>`;
  return s + `</svg>`;
}
