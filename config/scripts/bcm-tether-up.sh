#!/usr/bin/env bash
# =============================================================================
# bcm-tether-up.sh — internet z telefonu BEZ działającego BCM.
#
# Na co dzień łącze z telefonem po USB podnosi sam BCM (src/network/
# car_phone.py: włącza tethering przez adb i aktywuje profil NM
# "bcm-car-phone"). bcm-net-auto.sh celowo wyłącza dla telefonu automatyczne
# profile NetworkManagera (no-auto-default=driver:rndis_host,...), więc gdy
# BCM nie działa (np. setup-x86.sh przerwany w połowie), telefon podpięty
# kablem NIE daje internetu, choć tethering jest włączony. Ten skrypt robi
# to ręcznie, żeby dało się dokończyć instalację:
#
#   1. Telefon po USB (sterownik rndis_host / cdc_ncm / cdc_ether):
#      profil bcm-car-phone, a gdy go nie ma — jednorazowe połączenie NM.
#   2. Inaczej: Bluetooth PAN (pierwszy profil NM typu bluetooth).
#   3. Na końcu test: DNS + połączenie z deb.debian.org i pypi.org.
#
# Użycie (na M910q):
#   1. W telefonie włącz "Tethering przez USB" (albo przez Bluetooth).
#   2. sudo bash /opt/bcm/config/scripts/bcm-tether-up.sh
# Nic nie zmienia na stałe: nie tworzy profili, nie rusza Ethernetu ani Wi-Fi.
# =============================================================================
set -u

if [ "$(id -u)" -ne 0 ]; then
    echo "Uruchom przez sudo: sudo bash $0"; exit 1
fi
if ! command -v nmcli >/dev/null 2>&1; then
    echo "Brak nmcli (NetworkManager) — nie da się podnieść łącza."; exit 1
fi

PHONE_CON="${BCM_PHONE_CON:-bcm-car-phone}"

# Interfejs telefonu po USB: nazwa sieciówki, której sterownik to RNDIS/NCM.
phone_iface() {
    local d drv
    for d in /sys/class/net/*; do
        [ -e "$d/device/driver" ] || continue
        drv=$(basename "$(readlink -f "$d/device/driver")")
        case "$drv" in
            rndis_host|cdc_ncm|cdc_ether) basename "$d"; return 0 ;;
        esac
    done
    return 1
}

# DNS + TCP do repozytoriów, których potrzebuje setup-x86.sh (apt + pip).
net_test() {
    local h port
    for h in deb.debian.org:80 pypi.org:443; do
        port=${h#*:}; h=${h%:*}
        if ! getent hosts "$h" >/dev/null 2>&1; then
            echo "  ✗ DNS: $h"; return 1
        fi
        if ! timeout 8 bash -c "</dev/tcp/$h/$port" 2>/dev/null; then
            echo "  ✗ brak połączenia: $h:$port"; return 1
        fi
        echo "  ✓ $h"
    done
}

UP=0
IFACE=$(phone_iface || true)
if [ -n "$IFACE" ]; then
    echo "Telefon po USB: $IFACE"
    nmcli device set "$IFACE" managed yes 2>/dev/null || true
    if nmcli -t -f NAME connection show | grep -qx "$PHONE_CON"; then
        nmcli --wait 30 connection up id "$PHONE_CON" ifname "$IFACE" && UP=1
    fi
    if [ "$UP" -eq 0 ]; then
        # Jednorazowe połączenie na tym urządzeniu (DHCP od telefonu).
        nmcli --wait 30 device connect "$IFACE" && UP=1
    fi
else
    echo "Nie widzę telefonu po USB (rndis/ncm). Czy tethering USB jest włączony?"
    BT_CON=$(nmcli -t -f NAME,TYPE connection show | awk -F: '$2=="bluetooth"{print $1; exit}')
    if [ -n "$BT_CON" ]; then
        echo "Próbuję Bluetooth PAN: $BT_CON"
        nmcli --wait 30 connection up id "$BT_CON" && UP=1
    else
        echo "Brak też profilu Bluetooth PAN w NetworkManagerze."
    fi
fi

echo
echo "Trasy domyślne (niższa metryka wygrywa):"
ip -4 route show default
echo
echo "Test internetu:"
if net_test; then
    echo "OK — można uruchomić: sudo bash /opt/bcm/config/scripts/setup-x86.sh"
    exit 0
fi
[ "$UP" -eq 1 ] && echo "Łącze z telefonem wstało, ale internetu nie ma — sprawdź dane komórkowe w telefonie"
echo "Jeśli trasa domyślna idzie przez Ethernet bez internetu, odłącz go na czas instalacji:"
echo "  nmcli device disconnect <nazwa-ethernetu>"
exit 1
