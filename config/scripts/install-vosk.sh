#!/bin/bash
# Offline Polish speech recognition for "Hej Alfa" (modules.voice_assistant,
# src/assistant/): libvosk and the model vosk-model-small-pl-0.22 (~50 MB).
#
#   sudo bash /opt/bcm/config/scripts/install-vosk.sh
#
# Called by setup-x86.sh and apply-fixes.sh. Idempotent and NON-FATAL: every
# problem is a warning and the script exits 0 — without it only the voice
# assistant does not work. Every file is checked against vosk-sha256.txt.
#
# The library is unpacked from the PyPI wheel, not installed with pip: BCM
# calls it through ctypes (worker.py), so the venv needs nothing.
#
# Result (voice_assistant.library / voice_assistant.model):
#   /opt/bcm/vosk/lib/libvosk.so
#   /opt/bcm/vosk/model/
set -u

if [ "$(id -u)" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0"; exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
DEST=${BCM_VOSK_DIR:-/opt/bcm/vosk}
HASH_FILES="$SCRIPT_DIR/vosk-sha256.txt /etc/bcm/vosk.sha256"
WHEEL=vosk-0.3.45-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.whl
WHEEL_URL="https://files.pythonhosted.org/packages/py3/v/vosk/$WHEEL"
MODEL=vosk-model-small-pl-0.22
MODEL_URL="https://alphacephei.com/vosk/models/$MODEL.zip"

warn() { echo "    WARNING: $*"; }

expected_hash() {
    local name=$1 file
    for file in $HASH_FILES; do
        [ -r "$file" ] || continue
        awk -v n="$name" 'NF == 2 && length($1) == 64 && $1 ~ /^[0-9a-f]+$/ && $2 == n { h = $1 } END { if (h) print h }' "$file"
    done | tail -n1
}

if [ "$(uname -m)" != "x86_64" ]; then
    warn "Vosk: this installer only knows x86_64 — skipped."; exit 0
fi
if ! command -v curl >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1; then
    warn "Vosk: curl or python3 is missing — skipped."; exit 0
fi

TMP=$(mktemp -d /tmp/bcm-vosk.XXXXXX) || { warn "Vosk: mktemp failed — skipped."; exit 0; }
trap 'rm -rf "$TMP"' EXIT
install -d -m 0755 "$DEST"

# install_part <url> <file name> <directory inside the zip> <target name>
install_part() {
    local url=$1 name=$2 inside=$3 target=$4 want got
    want=$(expected_hash "$name")
    if [ -z "$want" ]; then
        warn "Vosk: no SHA-256 listed for $name — NOT installed."; return 1
    fi
    if [ -d "$DEST/$target" ] && [ "$(cat "$DEST/.$target.sha256" 2>/dev/null)" = "$want" ]; then
        echo "    Vosk $target: already installed"; return 0
    fi
    if ! curl -fsSL --proto '=https' --tlsv1.2 --retry 2 --max-time 900 -o "$TMP/$name" "$url"; then
        warn "Vosk: download of $name failed (no internet?) — re-run $0 later."; return 1
    fi
    got=$(sha256sum "$TMP/$name" | awk '{print $1}')
    if [ "$got" != "$want" ]; then
        warn "Vosk: SHA-256 of $name does NOT match — NOT installed (got $got)."; return 1
    fi
    # Python's zipfile drops absolute paths and "..".
    if ! python3 -I -m zipfile -e "$TMP/$name" "$TMP/$target.x" || [ ! -d "$TMP/$target.x/$inside" ]; then
        warn "Vosk: unpacking $name failed."; return 1
    fi
    chown -R root:root "$TMP/$target.x/$inside"
    chmod -R u+rwX,go+rX,go-w "$TMP/$target.x/$inside"
    rm -rf "${DEST:?}/$target"
    mv "$TMP/$target.x/$inside" "$DEST/$target" && echo "$want" > "$DEST/.$target.sha256" \
        && echo "    Vosk $target: installed"
}

install_part "$WHEEL_URL" "$WHEEL" vosk lib
install_part "$MODEL_URL" "$MODEL.zip" "$MODEL" model

if [ -f "$DEST/lib/libvosk.so" ] && [ -d "$DEST/model" ]; then
    echo "    Vosk ready: Settings → Moduły → voice_assistant (\"Hej Alfa\")"
else
    warn "Vosk is not complete — \"Hej Alfa\" will not work until it is."
fi
exit 0
