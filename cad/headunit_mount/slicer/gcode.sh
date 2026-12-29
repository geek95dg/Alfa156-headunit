#!/bin/bash
# Gotowe G-code na Ender-3 z plików STL (PrusaSlicer CLI: apt install prusa-slicer).
# Użycie (z katalogu cad/headunit_mount, po python build.py, python fornir.py i python testy_pasowania.py):
#   bash slicer/gcode.sh          # -> out/gcode_petg/ (komplet z wkładką 01A–01E) + out/gcode_pla_probki/
# Potem: python slicer/rendery.py   # rendery PNG obok plików G-code PETG
#        python slicer/podpory.py   # obrazek: co wyłamać z ramy po druku
#        python slicer/co_usunac.py # obrazki do SKLADANIE.md: brim, podpory i co zostawić
set -euo pipefail
cd "$(dirname "$0")/.."
S=slicer; E=out/druk_ender3; T=out/testy_pasowania
mkdir -p out/gcode_petg out/gcode_petg_dekor out/gcode_pla_probki
PY=${PYTHON:-python}; TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
AT=110,110; ROT=0           # środek części na stole i obrót
sl() {  # sl <wyjście.gcode> <plik.stl> <configi...>
  local out=$1 stl=$2; shift 2
  local loads=(--load "$S/base.ini"); for c in "$@"; do loads+=(--load "$S/$c.ini"); done
  prusa-slicer --export-gcode "${loads[@]}" --rotate "$ROT" --center "$AT" -o "$out" "$stl" >/dev/null
  case " $* " in *" szklo "*) "$PY" "$S/omin_klipsy.py" "$out";; esac
  echo "$(basename "$out"): $(grep -m1 'estimated printing time (normal' "$out" | sed 's/.*= //')"
}
ears() {  # jak sl, ale z krążkami na rogach przeciw odklejaniu (slicer/krazki.py); tylko części BEZ podpór
  local out=$1 stl=$2; shift 2
  local tmp; tmp="$TMP/$(basename "$stl")"
  "$PY" "$S/krazki.py" "$stl" "$tmp"
  sl "$out" "$tmp" "$@"
}
# PETG na LUSTRZE 200 x 200 x 4 mm: lewy przedni róg lustra pod dyszą po bazowaniu (X0 Y0).
# Środek części jest 1 mm na lewo od środka lustra (linia czyszcząca przy prawej krawędzi, X196).
# Klipsy: tylko lewa krawędź, Y 100–140; przejazdy omijają je dzięki slicer/omin_klipsy.py.
# Wspólne: gcpetg = start/koniec, 240/85 °C, nawiew 20 %, 10 min na nagrzanie lustra.
AT=99,100; G=out/gcode_petg
# wkładka 01A–01E: 4 obrysy/20 %, licem w dół, po przekątnej lustra (191 mm + brim się inaczej nie mieści);
# bez krążków, bo zakryłyby rowki na styku części
ROT=45
# 01A ma przy górnej krawędzi czoła przerwy 12 mm nad stołem: podpory tylko tam (slicer/podpory_01a.py)
"$PY" $S/podpory_01a.py $E/01A_wkladka_czolo.stl "$TMP/01A_wkladka_czolo.3mf" "$ROT"
ROT=0; sl $G/01A_wkladka_czolo.gcode "$TMP/01A_wkladka_czolo.3mf" petg4 brim8 gcpetg szklo sup01a; ROT=45
for n in 01B_wkladka_kolnierz 01C_wkladka_tuleja_przod 01D_wkladka_lapacze 01E_wkladka_tyl; do
  sl $G/$n.gcode $E/$n.stl petg4 brim8 gcpetg szklo; done
ROT=0
for n in 02L_lapacz_lewy 02P_lapacz_prawy; do sl $G/$n.gcode $E/$n.stl petg full brim3 gcpetg szklo; done
# rama: 4 obrysy/20 %, warstwa 0,25, podpory od stołu; BEZ krążków:
# krążek leży pod nawisami i slicer nie stawia wtedy pod nimi podpór od stołu
for n in 03A_rama_lewa 03B_rama_prawa; do sl $G/$n.gcode $E/$n.stl petg4 sup2 brim7 gcpetg lh25 szklo; done
AT=100,100; sl $G/03C_listwa_gorna.gcode $E/03C_listwa_gorna.stl petg brim1 gcpetg szklo; AT=99,100   # na styk
for n in 05A_pokrywa_lewa 05B_pokrywa_srodek 05C_pokrywa_prawa; do ears $G/$n.gcode $E/$n.stl petg brim4 gcpetg szklo; done
sl $G/06_nosnik_paska.gcode $E/06_nosnik_paska.stl petg brim4 gcpetg szklo
prusa-slicer --export-gcode --load $S/base.ini --load $S/petg.ini --load $S/full.ini --load $S/brim3.ini \
  --load $S/gcpetg.ini --load $S/szklo.ini --duplicate 4 -o $G/04_tulejka.gcode $E/04_tulejka.stl >/dev/null
echo "04_tulejka.gcode (x4)"
# zaślepka otworu na wtyk USB-C, potrzebna tylko do okleiny (po python fornir.py)
sl $G/08_zaslepka_usb.gcode out/fornir/08_zaslepka_usb.stl petg full brim3 gcpetg szklo
# dekor 07 (po python dekor_build.py) tylko na życzenie: DEKOR=1 bash slicer/gcode.sh
[ -z "${DEKOR:-}" ] || for n in 07A_dekor_lewy 07B_dekor_prawy; do sl out/gcode_petg_dekor/$n.gcode out/dekor/$n.stl petg4 sup2 brim8 gcpetg szklo; done
"$PY" $S/sprawdz_szklo.py $G
AT=110,110
# próbki pasowania PLA (wyśrodkowane na stole 220 x 220, bez szkła)
for f in $T/T*.stl; do n=$(basename "$f" .stl); sl out/gcode_pla_probki/$n.gcode "$f" pla gc; done
