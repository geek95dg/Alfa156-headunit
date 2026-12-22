#!/bin/bash
# Gotowe G-code na Ender-3 z plików STL (PrusaSlicer CLI: apt install prusa-slicer).
# Użycie (z katalogu cad/headunit_mount, po python build.py i python testy_pasowania.py):
#   bash slicer/gcode.sh          # -> out/gcode_petg/ (komplet z wkładką 01A–01E) + out/gcode_pla_probki/
# Potem: python slicer/rendery.py   # rendery PNG obok plików G-code PETG
#        python slicer/podpory.py   # obrazek: co wyłamać z ramy po druku
set -euo pipefail
cd "$(dirname "$0")/.."
S=slicer; E=out/druk_ender3; T=out/testy_pasowania
mkdir -p out/gcode_petg out/gcode_pla_probki
sl() {  # sl <wyjście.gcode> <plik.stl> <configi...>
  local out=$1 stl=$2; shift 2
  local loads=(--load "$S/base.ini"); for c in "$@"; do loads+=(--load "$S/$c.ini"); done
  prusa-slicer --export-gcode "${loads[@]}" --center 110,110 -o "$out" "$stl" >/dev/null
  echo "$(basename "$out"): $(grep -m1 'estimated printing time (normal' "$out" | sed 's/.*= //')"
}
PY=${PYTHON:-python}; TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
ears() {  # jak sl, ale z krążkami na rogach przeciw odklejaniu (slicer/krazki.py)
  local out=$1 stl=$2; shift 2
  local tmp; tmp="$TMP/$(basename "$stl")"
  "$PY" "$S/krazki.py" "$stl" "$tmp"
  sl "$out" "$tmp" "$@"
}
# Duże części PETG podwijały rogi (~5 mm): krążki na rogach ramy i pokrywy, nawiew 20 % (gcpetg.ini).
# Wkładka 01 bez krążków (zakryłyby rowki na styku części), ma za to brim 8 mm.
# PETG (wspólne: gcpetg = start/koniec, 240/80 °C); rama: 4 obrysy/20 %, warstwa 0,25 + podpory od stołu
# wkładka 01A–01E (pozycje uszu wg pomiaru kieszeni 2026-12-20): 4 obrysy/20 %, licem w dół
for n in 01A_wkladka_czolo 01B_wkladka_kolnierz 01C_wkladka_tuleja_przod 01D_wkladka_lapacze 01E_wkladka_tyl; do
  sl out/gcode_petg/$n.gcode $E/$n.stl petg4 brim8 gcpetg; done
for n in 02L_lapacz_lewy 02P_lapacz_prawy; do sl out/gcode_petg/$n.gcode $E/$n.stl petg full brim3 gcpetg; done
for n in 03A_rama_lewa 03B_rama_prawa; do ears out/gcode_petg/$n.gcode $E/$n.stl petg4 sup2 brim10 gcpetg lh25; done
sl out/gcode_petg/03C_listwa_gorna.gcode $E/03C_listwa_gorna.stl petg brim5 gcpetg
for n in 05A_pokrywa_lewa 05B_pokrywa_srodek 05C_pokrywa_prawa; do ears out/gcode_petg/$n.gcode $E/$n.stl petg brim4 gcpetg; done
sl out/gcode_petg/06_nosnik_paska.gcode $E/06_nosnik_paska.stl petg brim5 gcpetg
prusa-slicer --export-gcode --load $S/base.ini --load $S/petg.ini --load $S/full.ini --load $S/brim3.ini \
  --load $S/gcpetg.ini --duplicate 4 -o out/gcode_petg/04_tulejka.gcode $E/04_tulejka.stl >/dev/null
echo "04_tulejka.gcode (x4)"
# próbki pasowania PLA
for f in $T/T*.stl; do n=$(basename "$f" .stl); sl out/gcode_pla_probki/$n.gcode "$f" pla gc; done
