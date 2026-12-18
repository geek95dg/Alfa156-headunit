#!/bin/bash
# BCM — rejestrator na jazdę: restarty AA / BCM, zacinanie dźwięku, korektor,
# mikrofon asystenta. TYLKO CZYTA — niczego w systemie nie zmienia.
#
#   sudo bash /opt/bcm/tools/bcm-drive-log.sh            # do Ctrl+C
#   sudo bash /opt/bcm/tools/bcm-drive-log.sh 45         # 45 minut
#   sudo bash /opt/bcm/tools/bcm-drive-log.sh --pack     # spakuj ostatni zapis
#
# Najwygodniej w tle przed jazdą (przeżyje zamknięcie terminala):
#   sudo systemd-run --unit bcm-drive-log --collect bash /opt/bcm/tools/bcm-drive-log.sh 60
#   (koniec wcześniej: sudo systemctl stop bcm-drive-log — paczka i tak powstanie)
#
# Co zapisuje (katalog /var/log/bcm-drive/<data>/, na bieżąco, więc nawet
# po zgaszeniu auta w trakcie nic nie przepada):
#   start.txt      — wersja kodu (git), czy pliki zainstalowane przez setup
#                    (usługi systemd, ~/.xinitrc, WirePlumber) zgadzają się
#                    z repo po `git pull`, karty dźwiękowe, miksery ALSA,
#                    graf PipeWire, ustawienia audio/mic/AA z local.yaml
#                    (tylko te klucze — bez haseł);
#   journal-*.log  — na żywo: BCM (w tym autoapp/AA, EQ, mic router),
#                    ignition watcher, jądro (USB, karta, Wi-Fi), Bluetooth/
#                    oFono, sesja kiosku (PipeWire/WirePlumber/Chromium);
#   snap.log       — co INTERVAL s: obciążenie i najbardziej zajęte procesy,
#                    temperatura, pw-top (ERR = xruny), PID BCM i autoapp
#                    (zmiana = restart), jakość łącza Wi-Fi z telefonem (AA).
# Na końcu (Ctrl+C / limit czasu / systemctl stop) pakuje wszystko do
#   /home/<użytkownik kiosku>/bcm-drive-<data>.tar.gz — to plik do wysłania.
#
# Przydatne: kiedy coś się dzieje (zacięcie, restart, asystent nie słyszy),
# zanotuj godzinę — albo naciśnij Enter w terminalu skryptu: wpisze znacznik
# "### ZNACZNIK" do snap.log.
set -u

INTERVAL=${BCM_DRIVE_INTERVAL:-10}
BASE=/var/log/bcm-drive
BCM_DIR=${BCM_DIR:-/opt/bcm}

if [ "$(id -u)" -ne 0 ]; then
    echo "Uruchom z sudo: sudo bash $0 $*"; exit 1
fi

# Kiosk/session user (PipeWire działa w jego sesji) — jak w apply-fixes.sh.
AUTOLOGIN_CONF=/etc/systemd/system/getty@tty1.service.d/autologin.conf
USER_PW=${BCM_USER:-}
if [ -z "$USER_PW" ] && [ -f "$AUTOLOGIN_CONF" ]; then
    USER_PW=$(sed -n 's/.*--autologin[[:space:]]\{1,\}\([^[:space:]]\{1,\}\).*/\1/p' "$AUTOLOGIN_CONF" | head -n1)
fi
[ -z "$USER_PW" ] && USER_PW=$(id -nu 1000 2>/dev/null || echo "")
UID_PW=$(id -u "$USER_PW" 2>/dev/null || echo 1000)
HOME_PW=$(getent passwd "$USER_PW" | cut -d: -f6)
[ -z "$HOME_PW" ] && HOME_PW=/root
RUNTIME=/run/user/$UID_PW
as_user() {
    if [ -n "$USER_PW" ]; then
        runuser -u "$USER_PW" -- env XDG_RUNTIME_DIR="$RUNTIME" "$@"
    else
        env XDG_RUNTIME_DIR="$RUNTIME" "$@"
    fi
}

pack() {
    local dir=$1 name out
    name=$(basename "$dir")
    out="$HOME_PW/bcm-drive-$name.tar.gz"
    tar -C "$BASE" -czf "$out" "$name" 2>/dev/null
    [ -n "$USER_PW" ] && chown "$USER_PW" "$out" 2>/dev/null
    echo "Paczka do wysłania: $out ($(du -h "$out" | cut -f1))"
}

if [ "${1:-}" = "--pack" ]; then
    last=$(ls -1d "$BASE"/*/ 2>/dev/null | tail -n1)
    [ -z "$last" ] && { echo "Brak zapisów w $BASE"; exit 1; }
    pack "${last%/}"; exit 0
fi

MINUTES=${1:-0}
case "$MINUTES" in ''|*[!0-9]*) echo "Podaj liczbę minut (albo nic = do Ctrl+C)"; exit 2;; esac

STAMP=$(date +%Y%m%d-%H%M%S)
DIR="$BASE/$STAMP"
mkdir -p "$DIR" && chmod 700 "$BASE" "$DIR"
echo "Zapis do $DIR (co ${INTERVAL} s). Enter = znacznik, Ctrl+C = koniec."

# ── start.txt: stan na początku ───────────────────────────────────────────
same() {  # same <zainstalowany> <z repo> — czy setup trzeba powtórzyć?
    if [ ! -e "$1" ]; then echo "  BRAK      $1"
    elif [ ! -e "$2" ]; then echo "  ?         $1 (brak $2 w repo)"
    elif cmp -s "$1" "$2"; then echo "  OK        $1"
    else echo "  INNY      $1  ≠ repo $2  → po git pull uruchom setup/apply-fixes"
    fi
}
{
    echo "=== $(date '+%F %T') — BCM drive log ==="
    uname -a
    echo; echo "=== Kod BCM ($BCM_DIR) ==="
    git -C "$BCM_DIR" log -1 --format='%h %ad %s' --date=iso 2>/dev/null || echo "  (nie repo git)"
    git -C "$BCM_DIR" status --short 2>/dev/null | head -20
    echo; echo "=== Pliki z setupu vs repo (git pull ich NIE instaluje) ==="
    # Only units setup-x86.sh installs (bcm-headunit-x86 under its x86 name;
    # bcm-kiosk / bcm-lte are optional — a missing one is not an error).
    same /etc/systemd/system/bcm-headunit.service "$BCM_DIR/config/systemd/bcm-headunit-x86.service"
    for u in bcm-ignition-watcher bcm-splash-main bcm-resume bcm-timesync bcm-bluetooth; do
        same "/etc/systemd/system/$u.service" "$BCM_DIR/config/systemd/$u.service"
    done
    for d in bluetooth.service.d ofono.service.d; do
        for f in "$BCM_DIR"/config/systemd/$d/*.conf; do
            [ -e "$f" ] && same "/etc/systemd/system/$d/$(basename "$f")" "$f"
        done
    done
    for f in "$BCM_DIR"/config/wireplumber/wireplumber.conf.d/*.conf; do
        same "/etc/wireplumber/wireplumber.conf.d/$(basename "$f")" "$f"
    done
    if [ -f "$HOME_PW/.xinitrc" ]; then
        if cmp -s "$HOME_PW/.xinitrc" "$BCM_DIR/config/scripts/xinitrc-x86-dual" \
            || cmp -s "$HOME_PW/.xinitrc" "$BCM_DIR/config/scripts/xinitrc-x86-single"; then
            echo "  OK        $HOME_PW/.xinitrc"
        else
            echo "  INNY      $HOME_PW/.xinitrc (setup-x86.sh generuje go sam — różnica może być normalna)"
        fi
    fi
    for s in bcm-headunit bcm-ignition-watcher bcm-kiosk bluetooth ofono; do
        printf '  %-22s %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null)"
    done
    echo; echo "=== Ustawienia audio / mic / AA z local.yaml (bez haseł) ==="
    grep -nE '^\s*(mic_|aa_|eq_|card_profile|output_mode|channels|limiter|voice_)' \
        "$BCM_DIR/config/local.yaml" 2>/dev/null || echo "  (brak local.yaml albo tych kluczy)"
    echo; echo "=== Karty dźwiękowe ==="
    cat /proc/asound/cards 2>/dev/null
    for c in /proc/asound/card*/id; do
        [ -e "$c" ] || continue
        n=$(cat "$c")
        echo "--- amixer -c $n (capture / mic) ---"
        amixer -c "$n" contents 2>/dev/null | grep -iA4 "capture\|mic" | head -60
        for s in /proc/asound/"$(basename "$(dirname "$c")")"/stream*; do
            [ -e "$s" ] && { echo "--- $s"; head -30 "$s"; }
        done
    done
    echo; echo "=== PipeWire: wpctl status ==="
    as_user wpctl status --name 2>/dev/null | head -80
    echo; echo "=== Wątki PipeWire (FF/RR = czas rzeczywisty) ==="
    ps -eLo pid,cls,rtprio,ni,comm 2>/dev/null | awk 'NR==1 || /pipewire|data-loop|wireplumber/'
    echo; echo "=== Interfejsy sieciowe ==="
    ip -br addr 2>/dev/null
    iw dev 2>/dev/null | grep -E "Interface|type|channel|txpower"
    echo "--- domena regulacyjna Wi-Fi (moc nadawania AA zależy od niej)"
    iw reg get 2>/dev/null | head -30
    lspci -k 2>/dev/null | grep -iA2 "network\|wireless" | head -8
} > "$DIR/start.txt" 2>&1

# ── dzienniki na żywo ─────────────────────────────────────────────────────
PIDS=()
follow() {  # follow <plik> <argumenty journalctl...>
    local out=$1; shift
    journalctl -f -n 0 -o short-iso-precise --no-pager "$@" >> "$DIR/$out" 2>&1 &
    PIDS+=($!)
}
# Matches on DIFFERENT fields are AND-ed by journalctl, so each follower
# uses one kind only (-t = SyslogIdentifier, -u = unit, _UID = user session).
follow journal-bcm.log      -t bcm-headunit -t bcm-ignition-watcher -t bcm-sleep -t bcm-kiosk
follow journal-kernel.log   -k
follow journal-bt.log       -u bluetooth -u ofono -u bcm-bluetooth -u hostapd
follow journal-session.log  _UID="$UID_PW"   # PipeWire, WirePlumber, Chromium

# ── migawki co INTERVAL s ─────────────────────────────────────────────────
# Wireless AA runs on a Wi-Fi Direct group (type P2P-GO, p2p-wlp2s0-0), not
# on the hostapd AP — both are watched.
wifi_ifs() { iw dev 2>/dev/null | awk '/Interface/{i=$2} /type (AP|P2P-GO)/{print i}'; }
snap() {
    echo "### $(date '+%F %T')"
    echo "load: $(cut -d' ' -f1-3 /proc/loadavg)  mem: $(free -m | awk '/Mem/{print $3"/"$2" MB"}')"
    t=$(cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null | sort -n | tail -n1)
    [ -n "$t" ] && echo "temp max: $((t / 1000)) °C"
    echo "BCM pid: $(systemctl show -p MainPID --value bcm-headunit 2>/dev/null)  state: $(systemctl is-active bcm-headunit 2>/dev/null)  autoapp pid: $(pgrep -x autoapp | tr '\n' ' ')"
    ps -eo pcpu,pid,comm --sort=-pcpu 2>/dev/null | head -7 | sed 's/^/  /'
    for ap in $(wifi_ifs); do
        echo "  wifi $ap: $(iw dev "$ap" info 2>/dev/null | grep -oE 'txpower [0-9.]+ dBm')"
        iw dev "$ap" station dump 2>/dev/null \
            | grep -E "^Station|signal:|tx bitrate|rx bitrate|tx retries|tx failed|inactive time" \
            | sed 's/^/  wifi /'
    done
    # USB sound card: which altsetting (format/channels) is running.
    for st in /proc/asound/card*/stream*; do
        [ -e "$st" ] || continue
        grep -q "full speed\|high speed" "$st" || continue
        awk -v f="$st" '/^(Playback|Capture):/{d=$1} /Status:|Altset =|Packet Size/{printf "  %s %s %s\n", f, d, $0}' "$st" \
            | sed 's/  */ /g' | head -8
    done
    as_user pw-top -b -n 2 2>/dev/null | awk 'f; /^S +ID/{n++; if (n==2) f=1}' | head -25 | sed 's/^/  /'
}
(
    while :; do snap >> "$DIR/snap.log" 2>&1; sleep "$INTERVAL"; done
) &
PIDS+=($!)

finish() {
    trap - INT TERM EXIT
    kill "${PIDS[@]}" 2>/dev/null
    wait 2>/dev/null
    {
        echo "=== $(date '+%F %T') — koniec ==="
        as_user wpctl status --name 2>/dev/null | head -80
    } > "$DIR/end.txt" 2>&1
    pack "$DIR"
    exit 0
}
trap finish INT TERM EXIT

END=0
[ "$MINUTES" -gt 0 ] && END=$(( $(date +%s) + MINUTES * 60 ))
while :; do
    if [ "$END" -gt 0 ] && [ "$(date +%s)" -ge "$END" ]; then break; fi
    if [ -t 0 ]; then
        if read -r -t 5 _; then
            echo "### ZNACZNIK $(date '+%F %T')" >> "$DIR/snap.log"
            echo "znacznik $(date +%T) zapisany"
        fi
    else
        sleep 5
    fi
done
finish
