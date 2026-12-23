#!/bin/bash
# G-code PETG obudów Arduino na Ender-3 z lustrem 200 x 200 (te same profile co obudowa wzmacniacza).
# Użycie: python obudowy.py && bash gcode.sh   (wymaga PrusaSlicera: apt install prusa-slicer)
set -euo pipefail
cd "$(dirname "$0")"
S=../headunit_mount/slicer; G=out/gcode_petg; PY=${PYTHON:-python}
mkdir -p "$G"
sl() {  # sl <nazwa> <configi...>
  local n=$1; shift
  local loads=(--load "$S/base.ini"); for c in "$@"; do loads+=(--load "$S/$c.ini"); done
  prusa-slicer --export-gcode "${loads[@]}" --center 99,100 -o "$G/$n.gcode" "out/$n.stl" >/dev/null
  "$PY" "$S/omin_klipsy.py" "$G/$n.gcode"
  echo "$n: $(grep -m1 'estimated printing time (normal' "$G/$n.gcode" | sed 's/.*= //')," \
       "$(grep -m1 'filament used \[g\]' "$G/$n.gcode" | sed 's/.*= //') g"
}
pids=()
for n in 20_32u4_podstawa 21_32u4_pokrywa_docisk 30_328pb_podstawa 31_328pb_pokrywa_docisk; do
  sl "$n" petg4 brim5 gcpetg szklo & pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done
"$PY" sprawdz_i_renderuj.py
