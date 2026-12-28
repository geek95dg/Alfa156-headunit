#!/bin/bash
# Bielik 1.5B, the local language model of "Hej Alfa" (src/assistant/chat.py):
# builds llama-server from source, downloads the model (1.6 GB) and starts
# bcm-bielik.service on 127.0.0.1:8093.
#
#   sudo bash /opt/bcm/config/scripts/install-bielik.sh
#
# OPTIONAL and never run by the other installers: it takes 2 GB of RAM. The
# commands and the web search work without it. Safe to run again: finished
# parts are skipped and a broken download goes on where it stopped.
# Undo: sudo systemctl disable --now bcm-bielik && sudo rm -rf /opt/bcm/bielik
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0"; exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
DEST=${BCM_BIELIK_DIR:-/opt/bcm/bielik}
SOURCE=llama_cpp_python-0.3.38.tar.gz
SOURCE_URL="https://files.pythonhosted.org/packages/6c/50/e3eba8a25c3927659da15d80bdc3f5ce8692f4f7cda16eeabde5185e1164/$SOURCE"
MODEL=Bielik-1.5B-v3.0-Instruct.Q8_0.gguf
MODEL_URL="https://huggingface.co/speakleash/Bielik-1.5B-v3.0-Instruct-GGUF/resolve/main/$MODEL"
DOWNLOADS="$DEST/download"

fail() { echo "ERROR: $*" >&2; exit 1; }

# fetch <url> <file name>: resumes, then compares with bielik-sha256.txt
fetch() {
    local want got
    want=$(awk -v n="$2" 'length($1) == 64 && $2 == n { print $1 }' "$SCRIPT_DIR/bielik-sha256.txt")
    [ -n "$want" ] || fail "no SHA-256 listed for $2"
    if [ "$(sha256sum "$DOWNLOADS/$2" 2>/dev/null | cut -d' ' -f1)" = "$want" ]; then
        return 0
    fi
    curl -fL --proto '=https' --tlsv1.2 --retry 3 -C - -o "$DOWNLOADS/$2" "$1" \
        || fail "download of $2 failed — run this script again to go on"
    got=$(sha256sum "$DOWNLOADS/$2" | cut -d' ' -f1)
    if [ "$got" != "$want" ]; then
        rm -f "$DOWNLOADS/$2"
        fail "SHA-256 of $2 does NOT match (got $got) — deleted, nothing installed"
    fi
}

[ "$(uname -m)" = "x86_64" ] || fail "only for x86_64"
install -d -m 0755 "$DEST" "$DOWNLOADS"
free_mb=$(df -Pm "$DEST" | awk 'NR == 2 { print $4 }')
[ -f "$DEST/model.gguf" ] || [ "$free_mb" -ge 4000 ] || fail "needs 4 GB of free disk, there is $free_mb MB"

if [ "$(cat "$DEST/.source" 2>/dev/null)" != "$SOURCE" ] || [ ! -x "$DEST/llama-server" ]; then
    echo "==> llama-server (about 10 minutes)"
    missing=()
    for tool in curl cmake g++ make; do command -v "$tool" >/dev/null || missing+=("$tool"); done
    if [ "${#missing[@]}" -gt 0 ]; then
        apt-get install -y --no-install-recommends "${missing[@]}"
    fi
    fetch "$SOURCE_URL" "$SOURCE"
    BUILD=$(mktemp -d "$DEST/build.XXXXXX")
    trap 'rm -rf "$BUILD"' EXIT
    tar -xzf "$DOWNLOADS/$SOURCE" -C "$BUILD" --strip-components=1 --no-same-owner
    # Static and for exactly this processor; no TLS and no web page in it.
    cmake -S "$BUILD/vendor/llama.cpp" -B "$BUILD/out" -DCMAKE_BUILD_TYPE=Release \
        -DGGML_NATIVE=ON -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF \
        -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF >/dev/null
    nice -n 15 cmake --build "$BUILD/out" --target llama-server -j3
    install -m 0755 "$BUILD/out/bin/llama-server" "$DEST/llama-server"
    echo "$SOURCE" > "$DEST/.source"
    rm -f "$DOWNLOADS/$SOURCE"
fi

if [ "$(cat "$DEST/.model" 2>/dev/null)" != "$MODEL" ] || [ ! -f "$DEST/model.gguf" ]; then
    echo "==> $MODEL (1.6 GB)"
    fetch "$MODEL_URL" "$MODEL"
    chmod 0644 "$DOWNLOADS/$MODEL"
    mv "$DOWNLOADS/$MODEL" "$DEST/model.gguf"
    echo "$MODEL" > "$DEST/.model"
fi
rmdir "$DOWNLOADS" 2>/dev/null || true

install -m 0644 "$SCRIPT_DIR/../systemd/bcm-bielik.service" /etc/systemd/system/bcm-bielik.service
systemctl daemon-reload
systemctl enable bcm-bielik.service
systemctl restart bcm-bielik.service

echo "==> waiting for the model"
for _ in $(seq 60); do
    if curl -fs --noproxy 127.0.0.1 http://127.0.0.1:8093/health >/dev/null; then
        echo "Bielik is ready."
        exit 0
    fi
    sleep 2
done
fail "bcm-bielik does not answer: journalctl -u bcm-bielik -n 50"
