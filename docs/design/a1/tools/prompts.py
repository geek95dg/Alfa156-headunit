"""Build PROPOZYCJE.md from PROPOZYCJE.src.md: every <!--PROMPT n theme--> marker
becomes a complete, paste-ready English Google Stitch prompt for that concept
and theme. The prompts are generated from one place so the palette, the
legibility rules, the fake numbers and the 1540x720 notes never drift apart
between concepts (v1 had a Polish "swap these colours" paragraph instead).

Usage: python3 prompts.py <out_dir>
"""
import pathlib
import re
import sys

T = pathlib.Path(__file__).parent

PALETTE = {
    "heritage": (
        'Theme "heritage" (dark): background #000000; cards a vertical gradient #18181b to '
        "#0e0e10 with a 1px border #27272a; small chips #0d0d0f; primary text #f4f4f5; "
        "secondary text #a1a1aa (use it for every label the driver reads); grey #71717a only "
        "for icons and decoration, never for text; amber #f59e0b for progress bars and "
        "accents; play/pause button filled red #dc2626 with a white icon; volume thumb "
        "#ef4444; needles and pointers orange-red #ec5b13."
    ),
    "modern": (
        'Theme "modern" (light, for daytime): background #dde3eb; cards a vertical gradient '
        "#f6f8fb to #eef2f7 with a 1px border #94a3b8 and a soft shadow; small chips "
        "#e7ecf2; primary text #0f172a; secondary text #475569; grey #64748b only for "
        "icons; primary blue #005596; progress bars #3b82f6; volume thumb #2563eb; "
        "play/pause button filled red #dc2626 with a white icon; needles and pointers red "
        "#dc2626. The status bar stays black #000000 with white time and temperature."
    ),
    "autodelta": (
        'Theme "autodelta" (dark racing): background #000000; status bar #111111 with a '
        "bottom border #222222; cards a vertical gradient #111113 to #0a0a0a with a 1px "
        "border #27272a; small chips #0a0a0a; primary text #ffffff; secondary text #a1a1aa; "
        "grey #71717a only for icons; single accent orange #FF5F00 (progress bars, volume "
        "thumb, outside temperature in the status bar); play/pause button filled dark red "
        "#b91c1c with a white icon; needles and pointers white #ffffff."
    ),
}
DIAL = {
    "heritage": "polished chrome bezel, black deep face, white numerals and ticks",
    "modern": "satin aluminium bezel, light face #f1f5f9 shading to #cbd5e1 at the rim, "
              "dark numerals #0f172a, a soft grey (not black) visor shadow",
    "autodelta": "dark gunmetal bezel, carbon-fibre face, orange #FF5F00 numerals and ticks",
}
ZONES = (
    "Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, "
    "blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity "
    "(about 50 % on the light theme). On the light theme coloured TEXT uses the darker "
    "#991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead."
)
STATUS_BAR = (
    "Top: a 56px status bar exactly like the existing app: left the time \"21:49\" in bold "
    "and the date \"WT 15 GRU\" in small bold grey capitals, then a grey #52525b phone "
    "signal icon, a battery icon and \"78%\"; centre a small neutral dashed circle "
    "placeholder \"LOGO\" (no brand marks); right a light-blue #38bdf8 snowflake (icing "
    "warning), the outside temperature \"2°C\" in bold, a green Bluetooth icon and three "
    "grey #52525b icons: equalizer bars, settings gear, restart arrow."
)
RULES = (
    "Legibility rules (hard requirements): minimum text size 14px for labels and no text "
    "smaller than 13px anywhere; text contrast at least 4.5:1 against its own background "
    "(3:1 only for text of 24px or more); never grey-on-black secondary text; every touch "
    "target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with "
    "a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text "
    "exactly as given. No brand logos except the placeholder circle. Flat enough to build "
    "in HTML/SVG."
)

BODY = {
    1: """Design a landscape automotive head-unit home screen, exactly 1024x600 px, for a
classic Alfa Romeo 156 sports saloon: concept "Cannocchiale".
{palette}
{status}
Below the bar three full-height columns, 14px outer padding, 12px gaps:
- LEFT column (300px wide): a large round FUEL gauge styled as a deep hooded tube
  ("cannocchiale") like the Alfa 156 instrument cluster: {dial}, a soft shadow from a
  visor at the top, a 240-degree scale with numerals 0, 1/2, 1, a thin zone band on the
  rim (red reserve, amber, green), a slim tapered needle with a chrome hub. In the free
  bottom sector of the dial a readout window: "630 km" big and bold, "62 % · 39 l" small
  in the zone colour. Under the dial the label "PALIWO" in secondary text, then a 56px
  chip: fuel-pump icon, "6,2 l/100" bold, "średnio".
- RIGHT column: the matching COOLANT gauge, scale 50 to 130 with ONLY the end numerals
  "50" and "130" plus a major tick at 90 (the needle rests near 90, so no numeral
  there), blue, cyan, green, amber, red zones; readout "88°C" and "w normie" in green.
  Label "SILNIK", then a chip: battery icon, "14,1 V" bold, "akumulator".
- CENTRE: one now-playing card filling the full height: source line "Muzyka z
  telefonu" with a Bluetooth icon; a 112px square album-art placeholder (abstract warm
  gradient, no real artwork) next to the title "Nocna Autostrada" (24px bold, may wrap
  to two lines, never an ellipsis) and the artist "Zespół Testowy"; a progress bar with
  "1:24" and "3:42"; previous / 80px round pause / next buttons; a volume slider with a
  30px thumb and the value "62".
{zones}
Also provide the 1540x720 variant: the same three columns, the dials grow to about 440px,
the card gets a 150px cover and a 30px title; nothing else is added.
Also provide three data states of the 1024x600 screen (same layout):
(a) estimated fuel: "~630 km" and "62 % · szac."; coolant from the analogue gauge tap:
    "~88°C" and "przybl.";
(b) no fuel data: readout "—" and "brak danych", the needle parked below 0 and greyed out,
    all zones dimmed; coolant "—" and "brak danych" the same way;
(c) unknown distance since refuel: fuel readout "?" with "wpisz licznik" in amber.
{rules}""",
    2: """Design a landscape automotive head-unit home screen, exactly 1024x600 px, media
first, for an Alfa Romeo 156: concept "Media na pierwszym planie".
{palette}
{status}
Main area, 16px padding: on the left a square album-art placeholder 436px (the full
height of the area above the bottom strip; abstract orange and violet gradient, no real
artwork, 16px radius) with a small "Telefon" source pill (white text on 72 % black) in
its top-left corner. On the right: title "Nocna Autostrada" 34px extra bold, artist
"Zespół Testowy" 20px in the accent colour (amber #fbbf24 on heritage), album "Lato w
mieście" 16px secondary; a row of about 36 spectrum bars in the theme accent; a progress
bar 1:24 / 3:42; controls: previous and next 64px outlined circles, a 92px filled pause
button in the primary colour, then 52px volume and equalizer buttons on the far right.
Bottom: a full-width 78px "vitals" strip in the chip colour, split into 5 cells by 1px
dividers: fuel "630 km 62 %" with a thin green bar; thermometer "88°C" "Silnik"; a cell
tinted icy blue with a snowflake "2°C" "możliwa gołoledź"; battery "14,1 V"
"ładowanie"; route "47 km" "dziś". Labels 14px secondary.
Subtle Alfa Romeo 156 cues (thin hairlines) are fine, keep it restrained.
Also provide the 1540x720 variant: the cover grows to 523px, the spectrum gets taller
(about 96px), the strip keeps 5 cells.
{rules}""",
    3: """Design a landscape automotive head-unit home screen, exactly 1024x600 px, as a grid
of tiles: concept "Plansza kafelków".
{palette}
{status}
Grid 4 columns x 3 rows, 14px padding, 12px gaps, tiles with a 1.5px border and 16px
radius, every tile a shortcut:
- a 2x2 RANGE tile filled with the theme primary colour ({hero}): label "Zasięg" with a
  fuel-pump icon, a huge "630 km" (92px), the line "62 % · 39 l · do rezerwy 500 km", a
  10-segment fuel bar with 6 segments lit and the first one marked red as the reserve,
  small text "rezerwa od 8 l", and a 48px pill button "+ Tankowanie";
- a 2x1 music tile: album-art placeholder gradient, "Nocna Autostrada", "Zespół
  Testowy", progress bar, a round red pause button, a next button;
- "Silnik 88°C" with a horizontal zone scale (blue, cyan, green lit, amber, red) and a
  marker;
- "Na zewnątrz 2°C Możliwa gołoledź", tinted icy blue with a #3b82f6 border;
- "Spalanie 6,2 l/100 z 12 tankowań", "Akumulator 14,1 V Ładowanie w normie",
  "Dziś 47 km 3 trasy, 58 min", "Pogoda 3°C Deszcz ze śniegiem od 23:00".
Tile labels 14px secondary, values 34px bold.
Also provide the 1540x720 variant: 5 columns x 3 rows; the music tile spans 3 columns and
two tiles are added in the bottom row: "Telefon 78 % bateria, sygnał 4/4" and
"Utrudnienia brak na trasie".
{rules}""",
    4: """Design a landscape automotive head-unit home screen, exactly 1024x600 px, "driver
focus" layout for an Alfa Romeo 156: concept "Pilot".
{palette}
{status}
Left: ONE large round twin gauge filling the full height (about 520px) styled like an
Alfa 156 cluster tube: {dial}, a visor shadow at the top. The LEFT arc is fuel (0 at the
bottom, 1/2, 1 at the top), lit green up to 62 %, a dim red reserve segment at the
bottom; the RIGHT arc is coolant (50 at the bottom, 90, 130 at the top) with blue, cyan,
green (lit), amber and red zones; small wedge pointers sit ON the arcs, outside the
numerals, so a pointer never covers a number. In the centre a big "630" with "km
zasięgu" below, then "62 %" in green, a thin divider and "88°C" in green, and at the
bottom a dark odometer-style window "dziś 47 km" in amber #fbbf24 (the text must fit
inside the window with padding).
Right: one context card: source "Muzyka z telefonu", an 88px album-art placeholder,
"Nocna Autostrada" (may wrap to two lines), "Zespół Testowy", progress bar, previous /
72px red pause / next / equalizer buttons, and a slim volume slider with the value "62".
Below the card two 60px chips: an icy-blue one with a snowflake "2°C" "możliwa
gołoledź", and battery "14,1 V" "akumulator".
{zones}
Also provide the 1540x720 variant: the dial grows with the height, the card gets wider,
and a third chip "6,2 l/100 średnio" is added.
Also design the ALERT state of the same screen: fuel 11 %, the centre number "110" turns
red; the context card becomes a red-bordered warning: small "Rezerwa paliwa", a huge
"110 km", one short line "Rezerwa — zatankuj wkrótce", a wide filled button "Ukryj"
(white on #b91c1c) and an outlined "+ Tankowanie" button; the music collapses into a
64px mini bar under the card.
Also provide the no-data state: centre "—" with "brak danych", no pointers, the fuel arc
unlit; and the estimated state: "~630" with "km zasięgu · szac." and "~88°C".
{rules}""",
}
HERO = {
    "heritage": "amber #f59e0b with black text, secondary text #422006",
    "modern": "#005596 with off-white #f8fafc text, secondary text #dbe7f3",
    "autodelta": "orange #FF5F00 with black text, secondary text #431407",
}


def prompt(n: int, theme: str) -> str:
    return BODY[n].format(palette=PALETTE[theme], status=STATUS_BAR, dial=DIAL[theme],
                          zones=ZONES, rules=RULES, hero=HERO[theme])


def main() -> None:
    out = pathlib.Path(sys.argv[1])
    src = (T / "PROPOZYCJE.src.md").read_text(encoding="utf-8")

    def sub(m: re.Match) -> str:
        return "```\n" + prompt(int(m.group(1)), m.group(2)) + "\n```"

    doc = re.sub(r"<!--PROMPT (\d) (\w+)-->", sub, src)
    (out / "PROPOZYCJE.md").write_text(doc, encoding="utf-8")
    print("built", out / "PROPOZYCJE.md")


if __name__ == "__main__":
    main()
