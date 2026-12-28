#!/bin/bash
# "Hej Alfa" in one go: asks for the search key, downloads the speech
# recognition and Bielik, switches the module on and restarts BCM.
#
#   sudo bash /opt/bcm/config/scripts/setup-voice-assistant.sh
#   … --without-bielik    without the language model (saves 2 GB of RAM)
#
# Needs the internet and about 15 minutes; safe to run again.
# Switching it off: Ustawienia → Moduły → voice_assistant.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Uruchom przez sudo: sudo bash $0"; exit 1
fi
BIELIK=1
case "${1:-}" in
    "") ;;
    --without-bielik) BIELIK=0 ;;
    *) echo "Nieznana opcja: $1"; exit 1 ;;
esac

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
BCM_DIR=$(cd "$SCRIPT_DIR/../.." && pwd)
ENV_FILE=${BCM_ENV_FILE:-/etc/bcm/bcm.env}

# ── 1. The key, first: the rest runs without anybody at the keyboard ──────
# Never echoed, never an argument of a command (visible in ps).
if grep -qE '^BCM_TAVILY_API_KEY=.+' "$ENV_FILE" 2>/dev/null; then
    echo "==> Klucz Tavily: już jest"
elif [ -t 0 ] || [ -n "${BCM_SETUP_STDIN:-}" ]; then
    echo "==> Klucz do szukania w sieci: https://app.tavily.com (darmowy, bez karty)."
    echo "    Wklej i naciśnij Enter; nie będzie go widać. Sam Enter = bez klucza."
    IFS= read -rs key || key=""
    key=${key//[[:space:]]/}
    if [ -z "$key" ]; then
        echo "    Bez klucza: szukanie działa z małym limitem."
    elif [[ $key =~ ^tvly-[A-Za-z0-9_-]{10,120}$ ]]; then
        install -d -m 0755 "$(dirname "$ENV_FILE")"
        tmp=$(mktemp "$ENV_FILE.XXXXXX")        # 0600 from the start
        if [ -f "$ENV_FILE" ]; then
            # An empty leftover line would win over ours.
            sed '/^BCM_TAVILY_API_KEY=/d' "$ENV_FILE" > "$tmp"
            [ -z "$(tail -c1 "$tmp")" ] || echo >> "$tmp"
        fi
        printf 'BCM_TAVILY_API_KEY=%s\n' "$key" >> "$tmp"
        mv "$tmp" "$ENV_FILE"
        echo "    Zapisany w $ENV_FILE."
    else
        echo "    To nie wygląda na klucz Tavily (zaczyna się od tvly-). Pomijam."
        echo "    Dopiszesz go, uruchamiając ten skrypt jeszcze raz."
    fi
    unset key
fi

# ── 2. Speech recognition: without it there is nothing to switch on ───────
echo "==> Rozpoznawanie mowy"
bash "$SCRIPT_DIR/install-vosk.sh"
VOSK=${BCM_VOSK_DIR:-/opt/bcm/vosk}
if [ ! -f "$VOSK/lib/libvosk.so" ] || [ ! -d "$VOSK/model" ]; then
    echo "BŁĄD: rozpoznawanie mowy nie jest zainstalowane (powód wyżej). Nic nie włączam."
    exit 1
fi

# ── 3. Bielik: useful, not necessary ──────────────────────────────────────
bielik_state="pominięty"
if [ "$BIELIK" = 1 ]; then
    echo "==> Bielik (1,7 GB i budowanie programu, to potrwa)"
    if bash "$SCRIPT_DIR/install-bielik.sh"; then
        bielik_state="działa"
    else
        bielik_state="NIE działa (powód wyżej); komendy i szukanie działają bez niego"
    fi
fi

# ── 4. The module. BCM is stopped meanwhile: it keeps the settings in
#      memory and would write the old ones back. ────────────────────────────
echo "==> Włączam moduł i restartuję BCM"
PYTHON="$BCM_DIR/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON="$BCM_DIR/venv/bin/python"
[ -x "$PYTHON" ] || PYTHON=python3
base=""
if [ -f "$ENV_FILE" ]; then
    base=$(sed -n 's/^BCM_CONFIG=//p' "$ENV_FILE" | tail -n1 | tr -d "\"'")
fi
trap 'systemctl start bcm-headunit.service' EXIT
systemctl stop bcm-headunit.service
cd "$BCM_DIR"
"$PYTHON" - "${base:-config/bcm_config.yaml}" <<'PY'
import sys

from src.core.config import BCMConfig

config = BCMConfig(config_path=sys.argv[1], platform_override="x86",
                   local_path="config/local.yaml")
config.set("modules.voice_assistant", True)
config.set("voice_assistant.enabled", True)
if not config.save():
    sys.exit("BŁĄD: nie udało się zapisać config/local.yaml")
PY

echo
echo "Gotowe. Bielik: $bielik_state."
echo "Za około minutę powiedz: „Hej Alfa, która godzina”."
