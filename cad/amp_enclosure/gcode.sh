#!/bin/bash
# G-code PETG obudowy wzmacniacza na Ender-3 z lustrem 200 x 200 (te same profile co obudowa ekranu).
# Użycie: python obudowa.py && bash gcode.sh   (wymaga PrusaSlicera: apt install prusa-slicer)
set -euo pipefail
cd "$(dirname "$0")"
S=../headunit_mount/slicer; G=out/gcode_petg; PY=${PYTHON:-python}
mkdir -p "$G"
sl() {  # sl <nazwa> <configi...>
  local n=$1; shift
  local loads=(--load "$S/base.ini"); for c in "$@"; do loads+=(--load "$S/$c.ini"); done
  prusa-slicer --export-gcode "${loads[@]}" --center 99,100 -o "$G/$n.gcode" "out/$n.stl" >/dev/null
  "$PY" "$S/omin_klipsy.py" "$G/$n.gcode"
  echo "$n: $(grep -m1 'estimated printing time (normal' "$G/$n.gcode" | sed 's/.*= //')"
}
pids=()
sl 10_podstawa petg4 brim8 gcpetg lh25 szklo & pids+=($!)
sl 11_nozki petg4 brim8 gcpetg lh25 szklo & pids+=($!)
sl 12_plyta_wzmacniacza petg4 brim5 gcpetg szklo & pids+=($!)
sl 13_pokrywa petg4 brim8 gcpetg lh25 szklo & pids+=($!)
sl 14_podkladki petg full brim3 gcpetg szklo & pids+=($!)
for p in "${pids[@]}"; do wait "$p"; done
"$PY" sprawdz_i_renderuj.py
