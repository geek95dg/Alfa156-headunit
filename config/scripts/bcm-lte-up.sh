#!/bin/bash
# Activate the LTE data session via NetworkManager + ModemManager.
#
# On x86 the modem (Huawei E3372 12d1:1506) is owned by ModemManager
# and exposed to NetworkManager as a gsm device (cdc-wdm0 or ttyUSBn —
# the name does not matter, the profile is not tied to it). nmcli is
# the canonical way to dial: it sets the APN/auth on the right CID,
# triggers AT^NDISDUP through MM, and runs DHCP on the wwx ethernet
# interface — all the things that AT-by-hand misses on this firmware.
#
# Reads APN from /etc/bcm/lte.conf (Orange Polska defaults).
#
# The profile is created BEFORE looking for the modem and has autoconnect
# on. The modem starts as a USB drive (12d1:14fe) and needs a mode switch,
# so it often shows up long after this script gave up waiting; NetworkManager
# then dials on its own. The same covers re-plugging and resume from S3.
#
# IMPORTANT: this script must NOT block multi-user.target. The actual
# `nmcli con up` is forked into the background so the systemd oneshot
# returns within seconds even when the modem is slow to register or
# the carrier session takes a long time to establish.

set -u

CONF=${BCM_LTE_CONF:-/etc/bcm/lte.conf}
[ -r "$CONF" ] && . "$CONF"

APN=${APN:-internet}
LTE_USER=${LTE_USER:-internet}
LTE_PASS=${LTE_PASS:-internet}
# 0=none, 1=PAP, 2=CHAP — Orange PL uses PAP (gsm.password-flags 0).
AUTH=${AUTH:-1}
CON_NAME=${CON_NAME:-bcm-lte}
# Quick probe so a missing/slow modem doesn't keep boot blocked. The
# service used to wait 30s here, then run a `nmcli con up` that itself
# could take another 60s, blocking multi-user.target for ~90s.
MODEM_WAIT=${MODEM_WAIT:-8}

log() { echo "[bcm-lte] $*"; logger -t bcm-lte "$*"; }

if ! command -v nmcli >/dev/null 2>&1; then
    log "nmcli not installed — cannot manage LTE; install network-manager"
    exit 0
fi

# What the profile says about the operator, to tell whether lte.conf changed.
profile_state() {
    nmcli -s -g gsm.apn,gsm.username,gsm.password,ppp.refuse-pap,ppp.refuse-chap \
        con show "$CON_NAME" 2>/dev/null
}

# Create-or-update the connection profile so APN edits in lte.conf
# always propagate.
BEFORE=$(profile_state)
if ! nmcli -t -f NAME con show 2>/dev/null | grep -qx "$CON_NAME"; then
    nmcli con add type gsm ifname '*' con-name "$CON_NAME" apn "$APN" \
        connection.autoconnect yes >/dev/null
    log "created nmcli profile $CON_NAME"
fi

# Map AUTH integer to nmcli pap/chap flags. Orange PL uses PAP, but
# nmcli doesn't have a single auth-method knob — it tries both unless
# explicitly disabled. Setting username+password covers PAP; refuse-chap
# below restricts to PAP only when AUTH=1.
nmcli con modify "$CON_NAME" \
    gsm.apn "$APN" \
    gsm.username "$LTE_USER" \
    gsm.password "$LTE_PASS" \
    gsm.password-flags 0 \
    ipv4.method auto \
    ipv6.method ignore \
    connection.autoconnect yes \
    connection.autoconnect-retries 0 \
    ppp.refuse-pap no \
    ppp.refuse-chap no \
    >/dev/null || log "could not update profile $CON_NAME"

case "$AUTH" in
    0) # No auth — clear creds entirely so nmcli doesn't force PAP/CHAP.
       nmcli con modify "$CON_NAME" gsm.username "" gsm.password "" >/dev/null
       ;;
    2) # CHAP-only — most carriers accept either, this just biases toward CHAP.
       nmcli con modify "$CON_NAME" ppp.refuse-pap yes >/dev/null 2>&1 || true
       ;;
    *) # PAP (default for Orange PL).
       nmcli con modify "$CON_NAME" ppp.refuse-chap yes >/dev/null 2>&1 || true
       ;;
esac

# Wait briefly for ModemManager to enumerate the modem; if absent, exit
# 0 and skip dialing. Boot must not stall on a missing SIM/modem.
GSM_DEV=""
for _ in $(seq 1 "$MODEM_WAIT"); do
    GSM_DEV=$(nmcli -t -f DEVICE,TYPE device 2>/dev/null \
              | awk -F: '$2=="gsm"{print $1; exit}')
    [ -n "$GSM_DEV" ] && break
    sleep 1
done
if [ -z "$GSM_DEV" ]; then
    log "no gsm device after ${MODEM_WAIT}s — profile $CON_NAME is ready, NetworkManager will dial when the modem appears"
    exit 0
fi
log "gsm device: $GSM_DEV (APN=$APN auth=$AUTH)"

# Already online with these very settings (NetworkManager was faster):
# a re-dial would only cut the connection for a few seconds.
if [ "$BEFORE" = "$(profile_state)" ] \
   && nmcli -t -f NAME con show --active 2>/dev/null | grep -qx "$CON_NAME"; then
    log "$CON_NAME already active — nothing to do"
    exit 0
fi

# Fire the actual dial in the background so the unit returns quickly
# and multi-user.target isn't held up by carrier/RAN attach time.
log "starting nmcli con up $CON_NAME in background"
(
    nmcli con down "$CON_NAME" >/dev/null 2>&1 || true
    sleep 1
    # Output kept in a variable: a fixed file name in /tmp written by root
    # could be a planted symlink.
    if OUT=$(nmcli con up "$CON_NAME" 2>&1); then
        logger -t bcm-lte "$CON_NAME up"
    else
        logger -t bcm-lte "nmcli con up failed: $(printf '%s' "$OUT" | tail -n 1)"
    fi

    sleep 3
    # The gsm device is a control port (cdc-wdm0 / ttyUSBn); the address sits
    # on its network interface (wwx…), which NM reports as IP-IFACE.
    LTE_IFACE=$(nmcli -g GENERAL.IP-IFACE device show "$GSM_DEV" 2>/dev/null)
    IP=""
    if [ -n "$LTE_IFACE" ]; then
        IP=$(ip -4 addr show "$LTE_IFACE" 2>/dev/null | awk '/inet /{print $2; exit}')
    fi
    if [ -n "$IP" ]; then
        logger -t bcm-lte "online: $LTE_IFACE = $IP"
    else
        logger -t bcm-lte "no IP yet — NM will keep retrying autoconnect"
    fi
) </dev/null >/dev/null 2>&1 &
disown
exit 0
