#!/usr/bin/env bash
# =============================================================================
# bcm-lte-setup.sh — modem LTE Huawei E3372 (tryb "stick") w BCM.
#
# Robi wszystko, czego potrzebuje modem, i można go puszczać wielokrotnie:
#  1. pakiety: usb-modeswitch (pendrive 14fe → modem 1506), modemmanager;
#  2. reguły udev: stałe nazwy /dev/ttyBCM_LTE*, ModemManager omija K-Line,
#     GPS i Arduino; brakującą regułę /dev/ttyUSB_kline też dokłada;
#  3. dane operatora w /etc/bcm/lte.conf;
#  4. usługa bcm-lte: łączenie po każdym starcie i po każdym wpięciu modemu;
#  5. na końcu to samo sprawdzenie, co --check.
# Nie rusza Ethernetu, Wi-Fi ani sieci dla Android Auto.
#
# Użycie (na M910q):
#   sudo bash config/scripts/bcm-lte-setup.sh --operator t-mobile
#   sudo bash config/scripts/bcm-lte-setup.sh --apn NAZWA [--user U --pass H]
#   sudo bash config/scripts/bcm-lte-setup.sh            # dane operatora bez zmian
#   sudo bash config/scripts/bcm-lte-setup.sh --check    # tylko sprawdź
# Operatorzy: orange, play, plus, t-mobile. PIN karty SIM wyłącz w telefonie.
# =============================================================================
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
CONF=${BCM_LTE_CONF:-/etc/bcm/lte.conf}
RULES_DIR=${BCM_UDEV_DIR:-/etc/udev/rules.d}
BIN_DIR=${BCM_BIN_DIR:-/usr/local/bin}
UNIT_DIR=${BCM_UNIT_DIR:-/etc/systemd/system}
USB_ROOT=${BCM_USB_ROOT:-/sys/bus/usb/devices}
NET_WAIT=${BCM_LTE_WAIT:-90}
TEST_URL=http://nmcheck.gnome.org/check_network_status.txt

usage() { sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; }
step() { printf '\n==> %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
bad()  { printf '  ✗ %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
die()  { echo "$*" >&2; exit 2; }

CHECK=0; SET_CONF=0
N_APN=""; N_USER=""; N_PASS=""; N_AUTH=0
while [ $# -gt 0 ]; do
    case "$1" in
        --check) CHECK=1 ;;
        --operator)
            shift; SET_CONF=1; N_APN=internet
            case "${1:-}" in
                orange) N_USER=internet; N_PASS=internet; N_AUTH=1 ;;
                play|plus|t-mobile|tmobile) N_USER=""; N_PASS=""; N_AUTH=0 ;;
                *) die "--operator: orange, play, plus albo t-mobile (inny: --apn NAZWA)" ;;
            esac ;;
        --apn)  shift; SET_CONF=1; N_APN=${1:-} ;;
        --user) shift; SET_CONF=1; N_USER=${1:-}; N_AUTH=1 ;;
        --pass) shift; SET_CONF=1; N_PASS=${1:-}; N_AUTH=1 ;;
        -h|--help) usage; exit 0 ;;
        *) die "Nieznana opcja: $1 (--help)" ;;
    esac
    [ $# -gt 0 ] && shift
done

# lte.conf jest wczytywany przez basha roota (". lte.conf"), więc wpuszczamy
# tylko znaki, które nie mogą stać się poleceniem.
if [ "$SET_CONF" = 1 ]; then
    [[ "$N_APN" =~ ^[A-Za-z0-9._-]{1,63}$ ]] || die "APN: litery, cyfry, kropka, myślnik"
    [[ "$N_USER" =~ ^[A-Za-z0-9.@_-]{0,63}$ ]] || die "--user: niedozwolone znaki"
    [[ "$N_PASS" =~ ^[A-Za-z0-9.@_-]{0,63}$ ]] || die "--pass: niedozwolone znaki"
fi

if [ "$(id -u)" -ne 0 ] && [ -z "${BCM_LTE_ALLOW_NONROOT:-}" ]; then
    echo "Uruchom przez sudo: sudo bash $0" >&2
    exit 1
fi

# "idVendor:idProduct" pierwszego urządzenia Huawei albo nic.
huawei_id() {
    local d
    for d in "$USB_ROOT"/*; do
        [ "$(cat "$d/idVendor" 2>/dev/null)" = 12d1 ] || continue
        echo "12d1:$(cat "$d/idProduct" 2>/dev/null)"
        return 0
    done
    return 1
}

gsm_device() { nmcli -t -f DEVICE,TYPE device 2>/dev/null | awk -F: '$2=="gsm"{print $1; exit}'; }

# Jedno pole z "mmcli -K" ("modem.generic.state : connected" → connected).
mm_field() { awk -F' *: *' -v k="$1" '$1==k{print $2; exit}' <<< "$MM"; }

check() {
    local id dev iface="" ipaddr="" lock state reason sig oper code def rc=0

    step "1/5 Modem na USB"
    if ! id=$(huawei_id); then
        bad "nie widzę modemu Huawei (12d1). Wepnij go, najlepiej wprost do M910q."
        return 1
    fi
    case "$id" in
        12d1:1506) ok "$id: tryb modemu" ;;
        12d1:14dc) ok "$id: tryb HiLink (modem jest routerem, adres 192.168.8.1)"
                   info "Połączenie robi sam modem. Dalsze punkty go nie dotyczą."
                   return 0 ;;
        12d1:14fe|12d1:1f01)
            bad "$id: wciąż udaje pendrive. Wyjmij modem i wepnij jeszcze raz."
            return 1 ;;
        *) info "$id: nieznany tryb, sprawdzam dalej" ;;
    esac

    step "2/5 Karta SIM i simlock"
    MM=$(mmcli -m any -K 2>/dev/null || true)
    if [ -z "$MM" ]; then
        bad "ModemManager nie widzi modemu. Odczekaj minutę i uruchom --check ponownie."
        return 1
    fi
    lock=$(mm_field modem.generic.unlock-required)
    state=$(mm_field modem.generic.state)
    reason=$(mm_field modem.generic.state-failed-reason)
    case "$lock" in
        ph-*) bad "SIMLOCK ($lock): modem nie przyjmuje tej karty SIM"; return 1 ;;
        sim-pin) bad "karta SIM ma włączony PIN. Wyłącz go w zwykłym telefonie."; return 1 ;;
        sim-puk) bad "karta SIM zablokowana, potrzebny kod PUK (w telefonie)"; return 1 ;;
    esac
    if [ "$state" = failed ]; then
        case "$reason" in
            sim-missing) bad "brak karty SIM w modemie" ;;
            *) bad "modem zgłasza błąd: ${reason:-nieznany}" ;;
        esac
        return 1
    fi
    ok "karta przyjęta, blokady nie widać (stan: ${state:-?})"

    step "3/5 Zasięg"
    oper=$(mm_field modem.3gpp.operator-name)
    sig=$(mm_field modem.generic.signal-quality.value)
    case "$(mm_field modem.3gpp.registration-state)" in
        home|roaming) ok "sieć: ${oper:-?}, sygnał: ${sig:-?}%" ;;
        denied) bad "sieć odrzuca tę kartę (nieaktywna albo bez internetu?)"; rc=1 ;;
        *) bad "jeszcze bez sieci (sygnał: ${sig:-?}%)"; rc=1 ;;
    esac

    step "4/5 Internet przez modem"
    dev=$(gsm_device)
    [ -n "$dev" ] && iface=$(nmcli -g GENERAL.IP-IFACE device show "$dev" 2>/dev/null)
    [ -n "$iface" ] && ipaddr=$(ip -4 addr show "$iface" 2>/dev/null | awk '/inet /{print $2; exit}')
    if [ -z "$ipaddr" ]; then
        bad "modem nie dostał adresu od operatora. Sprawdź APN w $CONF"
        info "Szczegóły: sudo journalctl -t bcm-lte -b"
        rc=1
    else
        ok "$iface = $ipaddr"
        # Celowo przez interfejs modemu: Wi-Fi albo telefon nie zafałszują wyniku.
        code=$(curl -4 -s -o /dev/null -m 15 -w '%{http_code}' --interface "$iface" "$TEST_URL" 2>/dev/null)
        if [ "$code" = 200 ]; then
            ok "internet działa"
        else
            bad "adres jest, internetu nie ma (odpowiedź: ${code:-brak})"
            rc=1
        fi
        def=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)
        if [ "$def" = "$iface" ]; then
            ok "BCM używa teraz modemu"
        elif [ -n "$def" ]; then
            info "BCM używa teraz łącza $def, bo ma pierwszeństwo. Modem przejmie ruch, gdy tamto zniknie."
        fi
    fi

    step "5/5 Porty szeregowe"
    local p cfg="$REPO/config/local.yaml"
    for p in /dev/ttyBCM_LTE* /dev/ttyUSB_kline /dev/serial/by-id/usb-Silicon_Labs_CP210*; do
        [ -e "$p" ] && info "$p → $(readlink -f "$p")"
    done
    if grep -Eqs '^[^#]*/dev/ttyUSB[0-9]' "$cfg"; then
        bad "config/local.yaml używa portu po numerze. Modem może ten numer zająć:"
        grep -En '^[^#]*/dev/ttyUSB[0-9]' "$cfg" | sed 's/^/      /'
        info "K-Line: wpisz /dev/ttyUSB_kline. GPS: wpisz auto."
        rc=1
    else
        ok "ustawienia BCM nie używają numerów ttyUSB"
    fi
    return "$rc"
}

command -v nmcli >/dev/null 2>&1 || { echo "Brak nmcli (network-manager)" >&2; exit 1; }

if [ "$CHECK" = 1 ]; then
    check
    exit $?
fi

step "Pakiety"
missing=()
for p in usb-modeswitch usb-modeswitch-data modemmanager curl; do
    dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null | grep -qx installed || missing+=("$p")
done
if [ "${#missing[@]}" -gt 0 ]; then
    info "instaluję: ${missing[*]}"
    if ! { apt-get update -qq && apt-get install -y -qq "${missing[@]}"; }; then
        bad "apt nie zadziałał. Podłącz internet (Wi-Fi albo telefon) i uruchom ponownie."
        exit 1
    fi
fi
ok "są"

step "Reguły udev"
install -m 0644 "$REPO/config/udev/99-bcm-lte.rules" "$RULES_DIR/" || exit 1
ok "99-bcm-lte.rules"
# Istniejącej nie nadpisujemy: właściciel mógł w niej wybrać inny układ.
if [ ! -e "$RULES_DIR/99-bcm-kline.rules" ]; then
    install -m 0644 "$REPO/config/udev/99-bcm-kline.rules" "$RULES_DIR/" || exit 1
    ok "99-bcm-kline.rules (brakowało)"
fi
udevadm control --reload-rules
udevadm trigger --action=change --subsystem-match=usb --subsystem-match=tty

step "Dane operatora"
mkdir -p "$(dirname "$CONF")"
if [ "$SET_CONF" = 1 ]; then
    [ -f "$CONF" ] && cp -p "$CONF" "$CONF.bak"
    printf '# Zapisał bcm-lte-setup.sh; opis pól: config/lte.conf.example\nAPN=%s\nLTE_USER=%s\nLTE_PASS=%s\nAUTH=%s\nCID=1\n' \
        "$N_APN" "$N_USER" "$N_PASS" "$N_AUTH" > "$CONF" || exit 1
    chmod 0644 "$CONF"
    ok "$CONF: APN=$N_APN"
elif [ -f "$CONF" ]; then
    ok "$CONF bez zmian ($(grep -m1 '^APN=' "$CONF"))"
else
    install -m 0644 "$REPO/config/lte.conf.example" "$CONF" || exit 1
    info "wpisałem Orange. Inna sieć: uruchom z --operator"
fi

step "Usługa bcm-lte"
install -m 0755 "$REPO/config/scripts/bcm-lte-up.sh" "$BIN_DIR/" || exit 1
install -m 0644 "$REPO/config/systemd/bcm-lte.service" "$UNIT_DIR/" || exit 1
systemctl daemon-reload
systemctl enable ModemManager bcm-lte.service >/dev/null 2>&1
# Restart, bo reguły "omijaj ten port" ModemManager czyta przy wykrywaniu.
systemctl restart ModemManager
ok "włączona"

# Modem wpięty, zanim był usb-modeswitch, dalej jest "pendrive'em".
if [ "$(huawei_id || true)" = 12d1:14fe ]; then
    info "przełączam modem z trybu pendrive…"
    usb_modeswitch -v 12d1 -p 14fe -J >/dev/null 2>&1 || true
fi

if [ -z "$(huawei_id || true)" ]; then
    # Bez modemu usługa i tak zakłada profil: połączy się po wpięciu.
    systemctl restart bcm-lte.service
    step "Gotowe. Modemu nie ma w USB: wepnij go, połączy się sam (do 2 minut)."
    info "Potem: sudo bash $0 --check"
    exit 0
fi

step "Łączenie (do ${NET_WAIT} s)"
waited=0
while [ -z "$(gsm_device)" ] && [ "$waited" -lt "$NET_WAIT" ]; do sleep 3; waited=$((waited + 3)); done
systemctl restart bcm-lte.service
while [ "$waited" -lt "$NET_WAIT" ]; do
    dev=$(gsm_device)
    iface=""
    [ -n "$dev" ] && iface=$(nmcli -g GENERAL.IP-IFACE device show "$dev" 2>/dev/null)
    [ -n "$iface" ] && ip -4 addr show "$iface" 2>/dev/null | grep -q 'inet ' && break
    sleep 3; waited=$((waited + 3))
done
check
