#!/bin/bash
# BCM x86 full setup — clean reset + install on Lenovo M910q
#
# This script does EVERYTHING: cleans old configs, installs system
# packages, creates the venv, installs services, sets up kiosk,
# configures suspend, and sets up WiFi AP.
#
# Usage:
#   cd /opt/bcm
#   sudo bash config/scripts/setup-x86.sh
#
# The script is idempotent — safe to run again after fixing issues.
set -euo pipefail

# ──── USER CONFIG ────────────────────────────────────────────────
# Change these if your hardware differs from the M910q reference.
BCM_USER="${SUDO_USER:-abner}"
BCM_HOME=$(eval echo "~$BCM_USER")
BCM_DIR="/opt/bcm"

# Display outputs. ALWAYS check the real names on this machine first:
#   for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done
# On the reference M910q the connectors enumerate as HDMI-A-1 / HDMI-A-2
# (xrandr: HDMI-1 / HDMI-2) and the main panel came up on connector 2 —
# see config/scripts/bcm-splash-play.sh. Swap these two if your main
# panel is dark and the small one shows the dashboard.
MAIN_OUTPUT="HDMI-2"
SMALL_OUTPUT="HDMI-1"
TOUCH_DEVICE="QDtech MPI5001"

# Main display: NOTHING to set for the panel size. The kiosk uses the
# panel's preferred (EDID) mode — 1024x600 on the 7" panel the car has
# today, 1540x720 on the 10.1" one — and BCM detects which one it is
# (src/core/display_profile.py; config display.profile: auto). The
# xinitrc logic lives in config/scripts/bcm-main-display.sh, sourced by the
# generated ~/.xinitrc, so a `git pull` updates it without re-running this.
# BCM_DISPLAY_PROFILE only matters for a panel that reports NO usable mode:
#   auto (default) = its EDID mode from /sys, else a 1024x600 window;
#   10 = force 1540x720 (cvt modeline); 7 = 1024x600.
BCM_DISPLAY_PROFILE="auto"
# Splash video sizes, used only when assets/splash/*.mp4 are missing
# (the shipped main.mp4 is 1280x720; mpv scales it to any panel).
# Small  = 6.86" widescreen panel, 1280x480 (optional, hot-pluggable)
SPLASH_W=1280
SPLASH_H=720
SMALL_W=1280
SMALL_H=480

# WiFi AP — 5 GHz channel 149, country US. MT7921 (mt7921e) exposes
# UNII-3 (ch149-165) at 30 dBm with the worldwide regdom in
# firmware-mediatek, so AP/P2P-GO on 5 GHz works first try.
WIFI_IFACE="wlp2s0"
WIFI_SSID="ALFA_AA"
WIFI_PASS="AlfaRomeo156"
# Default mode is wpa_supplicant P2P-GO (Wi-Fi Direct), driven by
# src/multimedia/wifi_ap.py — system hostapd is left disabled so the
# Python process owns the radio. The hostapd fallback below is kept
# for older deployments that flip wifi.mode back to "hostapd" in YAML.
WIFI_CHANNEL="149"
WIFI_HW_MODE="a"
WIFI_COUNTRY="US"
# ─────────────────────────────────────────────────────────────────

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

step() { echo -e "\n${GREEN}[$1/$TOTAL] $2${NC}"; }
warn() { echo -e "${YELLOW}  WARN: $1${NC}"; }
fail() { echo -e "${RED}  FAIL: $1${NC}"; exit 1; }
ok()   { echo -e "${GREEN}  OK${NC}"; }

TOTAL=15

if [ "$(id -u)" -ne 0 ]; then
    fail "Run with sudo: sudo bash $0"
fi

if [ ! -f "$BCM_DIR/main.py" ]; then
    fail "$BCM_DIR/main.py not found. Clone the repo first:\n  sudo git clone https://github.com/geek95dg/Alfa156-headunit.git $BCM_DIR"
fi

echo "========================================="
echo " BCM x86 Setup — Lenovo M910q"
echo "========================================="
echo " User:    $BCM_USER"
echo " BCM dir: $BCM_DIR"
echo " Main:    $MAIN_OUTPUT"
echo " Small:   $SMALL_OUTPUT"
echo " Touch:   $TOUCH_DEVICE"
echo " WiFi:    $WIFI_IFACE ($WIFI_SSID)"
echo "========================================="
echo ""

# ─── Phase 0: Network preflight ──────────────────────────────────
# Phase 1 REMOVES the old services, autologin, ~/.xinitrc and the venv, and
# phases 2-3 need the internet (apt + pip) to put them back. Running out of
# network half way used to leave the car with no BCM at all. So the network
# is checked FIRST, before anything is touched:
#   * internet OK               -> normal full setup;
#   * no internet, but every base package is installed and the venv works
#                               -> OFFLINE mode: no apt, the venv is KEPT,
#                                  everything else (units, xinitrc, drop-ins)
#                                  is reinstalled from the repo as usual;
#   * no internet and something is missing -> stop here, NOTHING changed.
# Note: a phone on USB/BT tethering is normally brought up by BCM itself
# (profile bcm-car-phone, see bcm-net-auto.sh), so with BCM stopped it may
# need `sudo bash config/scripts/bcm-tether-up.sh` first.

APT_PKGS=(python3 python3-venv python3-full python3-dev python3-serial python3-dbus python3-gi git curl wget xserver-xorg xinit x11-xserver-utils xinput xdotool xvfb matchbox-window-manager unclutter-xfixes chromium intel-media-va-driver vainfo libva-drm2 pipewire pipewire-pulse wireplumber alsa-utils mpv gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav firmware-mediatek bluez bluez-tools rfkill network-manager modemmanager usb-modeswitch usb-modeswitch-data hostapd dnsmasq iw wireless-tools wpasupplicant iptables ffmpeg v4l-utils acpid zram-tools fonts-dejavu-core)

# True when apt and PyPI answer (DNS + HTTPS), within a few seconds.
net_ok() {
    getent hosts deb.debian.org >/dev/null 2>&1 || return 1
    getent hosts pypi.org >/dev/null 2>&1 || return 1
    timeout 8 bash -c '</dev/tcp/deb.debian.org/80' 2>/dev/null || return 1
    timeout 8 bash -c '</dev/tcp/pypi.org/443' 2>/dev/null || return 1
}

# Base packages that are not installed (empty = all there).
missing_pkgs() {
    local p miss=()
    for p in "${APT_PKGS[@]}"; do
        dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null | grep -qx installed \
            || miss+=("$p")
    done
    echo "${miss[*]}"
}

# The existing venv can start BCM (python runs and the key imports load).
venv_ok() {
    [ -x "$BCM_DIR/.venv/bin/python" ] || return 1
    "$BCM_DIR/.venv/bin/python" -c 'import flask, yaml' >/dev/null 2>&1
}

OFFLINE=0
echo "Checking the internet connection (apt + PyPI)..."
if net_ok; then
    echo "  internet OK"
else
    MISSING=$(missing_pkgs)
    if [ -z "$MISSING" ] && venv_ok; then
        OFFLINE=1
        warn "No internet — OFFLINE mode: packages and the Python venv are kept,"
        warn "the rest (services, kiosk, drop-ins) is reinstalled from $BCM_DIR."
    else
        echo -e "${RED}  FAIL: no internet, and an offline run is not possible:${NC}"
        [ -n "$MISSING" ] && echo "    missing packages: $MISSING"
        venv_ok || echo "    the Python venv ($BCM_DIR/.venv) is missing or broken"
        echo "  NOTHING was changed. Connect to the internet and run again, e.g.:"
        echo "    sudo bash $BCM_DIR/config/scripts/bcm-tether-up.sh   # phone on USB/BT"
        exit 1
    fi
fi

# ─── Phase 1: Cleanup ────────────────────────────────────────────

step 1 "Cleaning old BCM configs..."

for svc in bcm-ignition-watcher bcm-headunit bcm-splash-main bcm-splash-small bcm-kiosk bcm-resume; do
    systemctl stop "$svc" 2>/dev/null || true
    systemctl disable "$svc" 2>/dev/null || true
done
# Timers too: their unit files are removed below, and a timer left enabled
# would leave a dangling symlink in timers.target.wants (and keep firing a
# service that no longer exists until the next reboot). Step 6 / 9
# reinstall and re-enable them.
for timer in bcm-timesync.timer bcm-nat-late.timer; do
    systemctl stop "$timer" 2>/dev/null || true
    systemctl disable "$timer" 2>/dev/null || true
done
rm -f /etc/systemd/system/bcm-*.service
rm -f /etc/systemd/system/bcm-*.timer
rm -f /usr/local/bin/bcm-timesync.sh
rm -rf /etc/systemd/system/bcm-splash-main.service.d
rm -rf /etc/systemd/system/bcm-splash-small.service.d
rm -rf /etc/systemd/system/hostapd.service.d
rm -f /etc/modprobe.d/bcm-wifi-regdom.conf
systemctl unmask bcm-kiosk.service 2>/dev/null || true

rm -f "$BCM_HOME/.xinitrc"
rm -f "$BCM_HOME/.bash_profile"
rm -rf /tmp/bcm-chromium-*
rm -rf /etc/systemd/system/getty@tty1.service.d

systemctl stop hostapd dnsmasq 2>/dev/null || true
systemctl disable hostapd dnsmasq 2>/dev/null || true
rm -f /etc/hostapd/hostapd.conf
rm -f /etc/dnsmasq.d/bcm-ap.conf
rm -f /etc/network/interfaces.d/bcm-ap
rm -f /etc/network/interfaces.d/static
rm -f /etc/NetworkManager/conf.d/bcm-unmanage-wifi.conf
rm -f /etc/NetworkManager/conf.d/bcm-unmanage-p2p.conf
rm -f /etc/systemd/network/00-bcm-p2p.network
nmcli device set "$WIFI_IFACE" managed yes 2>/dev/null || true
ip addr flush dev "$WIFI_IFACE" 2>/dev/null || true

rm -f /etc/acpi/events/power-button
rm -f /usr/local/bin/bcm-power-toggle.sh
rm -f /usr/local/bin/bcm-bluetooth-setup.sh
rm -f /usr/local/bin/bcm-lte-up.sh
rm -f /lib/systemd/system-sleep/bcm-sleep
rm -f /etc/systemd/logind.conf.d/bcm-power.conf
rm -f /etc/systemd/system/bcm-lte.service
# leave /etc/bcm/lte.conf — user may have edited APN for non-Orange SIM
# leave /etc/bcm/bcm.env — it holds the user's API keys and passwords
# (bcm-harden.sh only creates it when missing and fixes its permissions)

rm -f /etc/chromium/policies/managed/bcm.json
rm -f /etc/X11/Xwrapper.config
# The venv is rebuilt in phase 3 — only when pip can reach PyPI.
if [ "$OFFLINE" -eq 0 ]; then
    rm -rf "$BCM_DIR/.venv"
fi

systemctl daemon-reload
ok

# ─── Phase 2: System packages ────────────────────────────────────

step 2 "Installing system packages..."

if [ "$OFFLINE" -eq 1 ]; then
    warn "Offline — apt skipped (all base packages are already installed)"
else
    apt-get update -qq
    apt-get install -y -qq "${APT_PKGS[@]}"
fi

# zram config
echo -e 'ALGO=lz4\nPERCENT=50' > /etc/default/zramswap
systemctl enable zramswap 2>/dev/null || true

ok

# ─── Phase 3: Python venv ────────────────────────────────────────

step 3 "Creating Python venv + installing dependencies..."

chown -R "$BCM_USER:$BCM_USER" "$BCM_DIR"

if [ "$OFFLINE" -eq 1 ]; then
    warn "Offline — the existing venv is kept, pip skipped"
else
    # Debian 13 sometimes has issues with python3 -m venv if the
    # python3 binary symlink is funky. Use the versioned binary directly.
    PYTHON_BIN=""
    for candidate in python3.13 python3.12 python3.11 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then
            PYTHON_BIN=$(command -v "$candidate")
            break
        fi
    done

    if [ -z "$PYTHON_BIN" ]; then
        fail "No python3 found even after apt install. Check: dpkg -l | grep python3"
    fi

    echo "  Using: $PYTHON_BIN ($(${PYTHON_BIN} --version 2>&1))"

    # Create venv as the BCM user, not as root.
    # --system-site-packages is required for python3-dbus + python3-gi:
    # the BlueZ pairing agent registers via dbus-python on the system bus,
    # and dbus-python is impractical to install via pip (it builds C extensions
    # against libdbus-1-dev + glib). Without this flag, src/multimedia/bluetooth.py
    # logs "dbus-python not available — pairing agent disabled" and the BCM
    # popup for phone-initiated pair confirmation never appears.
    su - "$BCM_USER" -c "cd $BCM_DIR && $PYTHON_BIN -m venv --system-site-packages .venv" || {
        warn "venv creation failed with $PYTHON_BIN, trying virtualenv fallback..."
        apt-get install -y -qq python3-virtualenv
        su - "$BCM_USER" -c "cd $BCM_DIR && virtualenv --system-site-packages --python=$PYTHON_BIN .venv"
    }

    if [ ! -x "$BCM_DIR/.venv/bin/python" ]; then
        fail "venv created but $BCM_DIR/.venv/bin/python not found.\n  Debug: ls -la $BCM_DIR/.venv/bin/"
    fi

    su - "$BCM_USER" -c "cd $BCM_DIR && source .venv/bin/activate && pip install --quiet -r requirements.txt -r requirements-x86.txt"
fi
ok

# ─── Phase 4: Vendor assets ──────────────────────────────────────

step 4 "Downloading vendor assets (Tailwind, Leaflet)..."

su - "$BCM_USER" -c "cd $BCM_DIR && bash config/scripts/download-vendor-assets.sh" || {
    warn "Vendor download failed — no internet? You can retry later:\n    bash /opt/bcm/config/scripts/download-vendor-assets.sh"
}
ok

# ─── Phase 5: Generate splash videos if missing ──────────────────

step 5 "Checking splash videos..."

SPLASH_DIR="$BCM_DIR/assets/splash"
mkdir -p "$SPLASH_DIR"

if [ -f "$SPLASH_DIR/main.mp4" ] && [ -f "$SPLASH_DIR/small.mp4" ]; then
    echo "  Splash videos already exist — skipping generation."
else
    echo "  Generating placeholder splash videos with ffmpeg..."

    if ! command -v ffmpeg >/dev/null 2>&1; then
        warn "ffmpeg not found — splash videos not generated."
    else
        FONT_FILE="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

        # Main splash (SPLASH_WxSPLASH_H, 8s, dark background + text + fade)
        if [ ! -f "$SPLASH_DIR/main.mp4" ]; then
            if [ -f "$FONT_FILE" ]; then
                MAIN_VF="drawtext=fontfile=${FONT_FILE}:text='ALFA ROMEO 156':fontcolor=white:fontsize=48:x=(w-text_w)/2:y=(h-text_h)/2-30,drawtext=fontfile=${FONT_FILE}:text='BCM v8.5':fontcolor=0xcccccc:fontsize=24:x=(w-text_w)/2:y=(h-text_h)/2+30,fade=t=in:st=0:d=1,fade=t=out:st=7:d=1"
            else
                warn "No font found — splash will be plain (no text)"
                MAIN_VF="fade=t=in:st=0:d=1,fade=t=out:st=7:d=1"
            fi
            ffmpeg -y -f lavfi \
                -i "color=c=0x1a1a2e:s=${SPLASH_W}x${SPLASH_H}:d=8:r=30" \
                -f lavfi -i "anullsrc=r=44100:cl=stereo" \
                -vf "$MAIN_VF" \
                -c:v libx264 -preset fast -crf 23 \
                -c:a aac -b:a 64k -ac 2 \
                -t 8 -movflags +faststart -shortest \
                "$SPLASH_DIR/main.mp4" 2>/tmp/bcm-ffmpeg-main.log && \
                echo "  Created: main.mp4 (${SPLASH_W}x${SPLASH_H}, 8s)" || {
                warn "drawtext failed — generating plain video (see /tmp/bcm-ffmpeg-main.log)"
                ffmpeg -y -f lavfi \
                    -i "color=c=0x1a1a2e:s=${SPLASH_W}x${SPLASH_H}:d=8:r=30" \
                    -f lavfi -i "anullsrc=r=44100:cl=stereo" \
                    -c:v libx264 -preset fast -crf 23 \
                    -c:a aac -b:a 64k -ac 2 \
                    -t 8 -movflags +faststart -shortest \
                    "$SPLASH_DIR/main.mp4" 2>/dev/null && \
                    echo "  Created: main.mp4 (plain, no text)" || \
                    warn "Could not generate any main splash video"
            }
        fi

        # Small splash (800x480, 5s, silent)
        if [ ! -f "$SPLASH_DIR/small.mp4" ]; then
            if [ -f "$FONT_FILE" ]; then
                SMALL_VF="drawtext=fontfile=${FONT_FILE}:text='ALFA ROMEO':fontcolor=white:fontsize=32:x=(w-text_w)/2:y=(h-text_h)/2,fade=t=in:st=0:d=1,fade=t=out:st=4:d=1"
            else
                SMALL_VF="fade=t=in:st=0:d=1,fade=t=out:st=4:d=1"
            fi
            ffmpeg -y -f lavfi \
                -i "color=c=0x1a1a2e:s=${SMALL_W}x${SMALL_H}:d=5:r=30" \
                -vf "$SMALL_VF" \
                -c:v libx264 -preset fast -crf 23 -an \
                -t 5 -movflags +faststart \
                "$SPLASH_DIR/small.mp4" 2>/tmp/bcm-ffmpeg-small.log && \
                echo "  Created: small.mp4 (${SMALL_W}x${SMALL_H}, 5s)" || {
                warn "drawtext failed — generating plain video (see /tmp/bcm-ffmpeg-small.log)"
                ffmpeg -y -f lavfi \
                    -i "color=c=0x1a1a2e:s=${SMALL_W}x${SMALL_H}:d=5:r=30" \
                    -c:v libx264 -preset fast -crf 23 -an \
                    -t 5 -movflags +faststart \
                    "$SPLASH_DIR/small.mp4" 2>/dev/null && \
                    echo "  Created: small.mp4 (plain, no text)" || \
                    warn "Could not generate any small splash video"
            }
        fi
    fi
fi

chown -R "$BCM_USER:$BCM_USER" "$SPLASH_DIR"
ok

# ─── Phase 6: Systemd services ───────────────────────────────────

step 6 "Installing systemd services..."

# Installed under the plain name bcm-headunit.service: the ignition watcher
# starts it by that name (--service bcm-headunit.service). The unit runs
# config/bcm_config.yaml (BCM_CONFIG) and reads secrets from
# /etc/bcm/bcm.env (EnvironmentFile=-, so a missing file never blocks it).
cp "$BCM_DIR/config/systemd/bcm-headunit-x86.service" /etc/systemd/system/bcm-headunit.service
cp "$BCM_DIR/config/systemd/bcm-ignition-watcher.service" /etc/systemd/system/
cp "$BCM_DIR/config/systemd/bcm-splash-main.service" /etc/systemd/system/
cp "$BCM_DIR/config/systemd/bcm-splash-small.service" /etc/systemd/system/
cp "$BCM_DIR/config/systemd/bcm-resume.service" /etc/systemd/system/

# Clock correction from an HTTPS Date header (no NTP client on this box):
# without it a flat CMOS cell or an RTC written in local time shows a
# wrong dashboard clock until something else fixes it.
install -m 0755 "$BCM_DIR/config/scripts/bcm-timesync.sh" /usr/local/bin/bcm-timesync.sh
install -m 0644 "$BCM_DIR/config/systemd/bcm-timesync.service" /etc/systemd/system/bcm-timesync.service
install -m 0644 "$BCM_DIR/config/systemd/bcm-timesync.timer" /etc/systemd/system/bcm-timesync.timer

# Splash player helper — single process drives both connectors via
# gst-launch + two kmssinks (one DRM master, no race).
install -m 0755 "$BCM_DIR/config/scripts/bcm-splash-play.sh" /usr/local/bin/bcm-splash-play.sh

systemctl mask bcm-kiosk.service 2>/dev/null || true

# Override DRM connectors — translate xrandr names to DRM names
# xrandr: HDMI-1 → DRM: HDMI-A-1, xrandr: DP-1 → DRM: DP-1 (same)
drm_name() {
    local name="$1"
    case "$name" in
        HDMI-[0-9]*) echo "HDMI-A-${name#HDMI-}" ;;
        *) echo "$name" ;;
    esac
}
DRM_MAIN=$(drm_name "$MAIN_OUTPUT")
DRM_SMALL=$(drm_name "$SMALL_OUTPUT")

# bcm-splash-main now owns both displays (gst tee → two kmssinks), so
# we feed it both connector names. bcm-splash-small is left disabled
# to avoid a second process fighting for DRM master.
mkdir -p /etc/systemd/system/bcm-splash-main.service.d
cat > /etc/systemd/system/bcm-splash-main.service.d/connector.conf <<EOF
[Service]
Environment=BCM_SPLASH_DRM_MAIN=$DRM_MAIN
Environment=BCM_SPLASH_DRM_SMALL=$DRM_SMALL
EOF

# Keep the unit file installed for reference but make sure it doesn't
# auto-start (legacy enable from previous setups must be cleared).
systemctl disable bcm-splash-small 2>/dev/null || true
rm -f /etc/systemd/system/multi-user.target.wants/bcm-splash-small.service

systemctl daemon-reload
systemctl enable bcm-ignition-watcher bcm-splash-main bcm-resume
# The timer (not the service) is what gets enabled: it fires 2 min after
# boot and hourly. Offline is normal in a car — the script exits 0 then.
systemctl enable --now bcm-timesync.timer 2>/dev/null || true
ok

# ─── Phase 7: Kiosk (autologin + X + xinitrc) ────────────────────

step 7 "Setting up kiosk (autologin + X11 + xinitrc)..."

# X11 wrapper
mkdir -p /etc/X11
cat > /etc/X11/Xwrapper.config <<EOF
allowed_users=anybody
needs_root_rights=yes
EOF

# Autologin on tty1
mkdir -p /etc/systemd/system/getty@tty1.service.d
cat > /etc/systemd/system/getty@tty1.service.d/autologin.conf <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $BCM_USER --noclear %I \$TERM
EOF

# .bash_profile — start X on tty1
cat > "$BCM_HOME/.bash_profile" <<'BASHEOF'
if [ -z "$DISPLAY" ] && [ "$(tty)" = "/dev/tty1" ]; then
    # Wait for splash to START (it may not be active yet when autologin runs)
    for _w in $(seq 1 50); do
        systemctl is-active --quiet bcm-splash-main.service 2>/dev/null && break
        sleep 0.1
    done
    # Wait for splash to FINISH (mpv releases DRM when Flask is ready)
    while systemctl is-active --quiet bcm-splash-main.service 2>/dev/null; do
        sleep 1
    done
    # No -nocursor: the Pilot WWW touchpad moves a real pointer; unclutter
    # (.xinitrc) hides it on touch and when idle.
    exec startx
fi
BASHEOF
chown "$BCM_USER:$BCM_USER" "$BCM_HOME/.bash_profile"

# xinitrc — write directly with user's display config baked in
cat > "$BCM_HOME/.xinitrc" <<'XINITRC'
#!/bin/sh
# BCM kiosk — generated by setup-x86.sh
# ──── Display config (edit if outputs are swapped) ────
XINITRC

# Inject the actual values (not escaped, written literally)
cat >> "$BCM_HOME/.xinitrc" <<XINITRC_VARS
MAIN_OUTPUT="$MAIN_OUTPUT"
SMALL_OUTPUT="$SMALL_OUTPUT"
TOUCH_DEVICE="$TOUCH_DEVICE"
BCM_DIR="$BCM_DIR"
# Main panel mode: the panel's preferred (EDID) mode — the 7" 1024x600 and
# the 10.1" 1540x720 both work unchanged. Force one only if the EDID lacks
# it, e.g. MAIN_W=1540 MAIN_H=720 (a cvt modeline is added).
MAIN_W=""
MAIN_H=""
# Used only when the panel reports no usable mode at all:
# auto | 7 (1024x600) | 10 (1540x720 via cvt). See bcm-main-display.sh.
BCM_DISPLAY_PROFILE="$BCM_DISPLAY_PROFILE"
XINITRC_VARS

cat >> "$BCM_HOME/.xinitrc" <<'XINITRC'

xset s off
xset -dpms
xset s noblank
# Cursor: hidden on touch and after 2 s; shown while a mouse (Pilot WWW
# touchpad, src/dashboard/web_pilot.py) moves it. unclutter-xfixes 1.6+;
# Debian may name its binary unclutter; the classic unclutter (no such
# options) is the last fallback (hides after 0.5 s idle).
unclutter-xfixes --timeout 2 --hide-on-touch --start-hidden --fork 2>/dev/null \
    || unclutter --timeout 2 --hide-on-touch --start-hidden --fork 2>/dev/null \
    || unclutter -idle 0.5 -root &

sleep 1

# ──── Main display geometry ────
# config/scripts/bcm-main-display.sh (from the BCM checkout, so `git pull`
# updates it): xrandr --auto (the EDID mode), the forced mode if set above,
# the geometry actually running → MAIN_W/MAIN_H, written to
# /tmp/bcm-display.env for BCM (src/core/display_profile.py).
if [ -r "$BCM_DIR/config/scripts/bcm-main-display.sh" ]; then
    . "$BCM_DIR/config/scripts/bcm-main-display.sh"
    bcm_main_display
else
    # No checkout: the preferred mode; 1024x600 (7") when none is reported.
    xrandr --output "$MAIN_OUTPUT" --primary --auto --pos 0x0
    MAIN_GEOM=$(xrandr | grep "^${MAIN_OUTPUT} connected" | grep -oE '[0-9]+x[0-9]+\+[0-9]+\+[0-9]+' | head -1)
    MAIN_W=${MAIN_GEOM%%x*}
    MAIN_H=${MAIN_GEOM#*x}
    MAIN_H=${MAIN_H%%+*}
    MAIN_W=${MAIN_W:-1024}
    MAIN_H=${MAIN_H:-600}
fi

# Small panel to the right of the main one
if xrandr | grep -q "^${SMALL_OUTPUT} connected"; then
    xrandr --output "$SMALL_OUTPUT" --right-of "$MAIN_OUTPUT" --auto
fi

# ──── Touch mapping ────
if [ -n "$TOUCH_DEVICE" ]; then
    sleep 1
    TLOG="/tmp/bcm-xinput.log"
    echo "=== Touch setup $(date) ===" > "$TLOG"
    echo "MAIN_OUTPUT=$MAIN_OUTPUT TOUCH_DEVICE=$TOUCH_DEVICE" >> "$TLOG"
    xinput list >> "$TLOG" 2>&1
    xrandr >> "$TLOG" 2>&1

    TOUCH_ID=$(xinput list --id-only "$TOUCH_DEVICE" 2>/dev/null || true)
    if [ -z "$TOUCH_ID" ] && command -v bcm_find_touch >/dev/null 2>&1; then
        # Another panel (the 10.1" touch has another name): any touchscreen.
        TOUCH_ID=$(bcm_find_touch)
        [ -n "$TOUCH_ID" ] && echo "'$TOUCH_DEVICE' not found — using touchscreen id=$TOUCH_ID" >> "$TLOG"
    fi
    if [ -n "$TOUCH_ID" ]; then
        echo "TOUCH_ID=$TOUCH_ID" >> "$TLOG"
        xinput map-to-output "$TOUCH_ID" "$MAIN_OUTPUT" 2>>"$TLOG" && \
            echo "Touch mapped: id=$TOUCH_ID -> $MAIN_OUTPUT" | tee -a "$TLOG" || \
            echo "WARN: map-to-output failed" | tee -a "$TLOG"
        xinput list-props "$TOUCH_ID" >> "$TLOG" 2>&1
    else
        echo "Touch device '$TOUCH_DEVICE' not found" | tee -a "$TLOG"
        echo "Available:" >> "$TLOG"
        xinput list --name-only >> "$TLOG" 2>&1
    fi
fi

# Wait for Flask
for i in $(seq 1 90); do
    curl -sf http://localhost:5002 >/dev/null && break
    sleep 1
done

rm -rf /tmp/bcm-chromium-main /tmp/bcm-chromium-small

# Main display — BCM dashboard (the touchscreen). Touch flags: no pinch
# zoom, no overscroll back/forward, no long-press drag & drop. The page
# itself blocks the context menu / text selection on a long press
# (components/kiosk_guard.js + themes.css). Chromium keeps only the LAST
# --disable-features, so every feature goes into the one flag.
chromium --app=http://localhost:5002 \
    --window-size=${MAIN_W},${MAIN_H} --window-position=0,0 \
    --noerrdialogs --disable-infobars \
    --disable-features=TranslateUI,TouchpadOverscrollHistoryNavigation --no-first-run \
    --disable-session-crashed-bubble \
    --disable-pinch --overscroll-history-navigation=0 --disable-touch-drag-drop \
    --user-data-dir=/tmp/bcm-chromium-main &

# Small display — hotplug-aware. The watcher brings the window up/down
# whenever HDMI-2 is plugged/unplugged, so it no longer matters whether
# the panel was connected at boot. It also handles the connected-at-boot
# case, so no separate boot-time launch is needed here.
"$BCM_DIR/config/scripts/small-display-watch.sh" "$SMALL_OUTPUT" "$MAIN_OUTPUT" "$MAIN_W" &

wait
XINITRC
chown "$BCM_USER:$BCM_USER" "$BCM_HOME/.xinitrc"
chmod +x "$BCM_HOME/.xinitrc"

# Chromium policy
mkdir -p /etc/chromium/policies/managed
cp "$BCM_DIR/config/scripts/chromium-policy.json" /etc/chromium/policies/managed/bcm.json
# Downloads of the kiosk browser (jw.org → music library, DownloadInbox).
install -d -o "$BCM_USER" -g "$BCM_USER" -m 0750 /var/lib/bcm-pobrane

systemctl daemon-reload
ok

# ─── Phase 8: Power button → suspend ─────────────────────────────

step 8 "Configuring power button → suspend (acpid)..."

mkdir -p /etc/acpi/events
cat > /etc/acpi/events/power-button <<EOF
event=button/power
action=/usr/local/bin/bcm-power-toggle.sh
EOF

cp "$BCM_DIR/config/scripts/bcm-power-toggle.sh" /usr/local/bin/
chmod +x /usr/local/bin/bcm-power-toggle.sh

# system-sleep hook — runs on every suspend regardless of trigger.
# Disables wake sources (USB, serio, HDA) and unbinds LTE before S3,
# rebinds + restarts headunit on resume. Replaces the old bcm-resume
# logic which only fired on systemd suspend.target activation.
mkdir -p /lib/systemd/system-sleep
cp "$BCM_DIR/config/scripts/bcm-sleep-hook.sh" /lib/systemd/system-sleep/bcm-sleep
chmod +x /lib/systemd/system-sleep/bcm-sleep

# Tell logind to ignore power button (let acpid handle it)
mkdir -p /etc/systemd/logind.conf.d
cat > /etc/systemd/logind.conf.d/bcm-power.conf <<EOF
[Login]
HandlePowerKey=ignore
HandleSuspendKey=ignore
HandleLidSwitch=ignore
EOF

systemctl enable acpid
systemctl restart systemd-logind 2>/dev/null || true
ok

# ─── Phase 9: WiFi Access Point ──────────────────────────────────

step 9 "Setting up WiFi AP ($WIFI_SSID on $WIFI_IFACE)..."

# Check if interface exists
if ! ip link show "$WIFI_IFACE" >/dev/null 2>&1; then
    warn "$WIFI_IFACE not found — skipping WiFi AP setup."
    warn "Available interfaces: $(ip -o link show | awk -F': ' '{print $2}' | tr '\n' ' ')"
else
    # Release from NetworkManager
    nmcli device set "$WIFI_IFACE" managed no 2>/dev/null || true

    # ONE file, ONE key. Wi-Fi Direct P2P group interfaces (p2p-*) must be
    # unmanaged too — without that NetworkManager + systemd-networkd toggle
    # the link UP/DOWN, which wpa_supplicant interprets as the group going
    # away and tears the P2P-GO down (only relevant with wifi.mode p2p_go,
    # harmless otherwise).
    # Both rules used to live in two conf.d files with the same
    # [keyfile] unmanaged-devices= key. NetworkManager does not merge such
    # a key across files — the file parsed last (alphabetical:
    # bcm-unmanage-wifi.conf after bcm-unmanage-p2p.conf) wins — so the
    # p2p-* rule was most likely ignored. One value, list separator ';'.
    # The old p2p file is removed on every run (re-run of setup on a car
    # that has it).
    mkdir -p /etc/NetworkManager/conf.d
    rm -f /etc/NetworkManager/conf.d/bcm-unmanage-p2p.conf
    cat > /etc/NetworkManager/conf.d/bcm-unmanage-wifi.conf <<EOF
[keyfile]
unmanaged-devices=interface-name:$WIFI_IFACE;interface-name:p2p-*
EOF
    mkdir -p /etc/systemd/network
    cat > /etc/systemd/network/00-bcm-p2p.network <<'EOF'
[Match]
Name=p2p-*

[Link]
Unmanaged=yes
EOF

    # Default regdom hint at module load. MT7921 doesn't need it (the
    # firmware-mediatek worldwide regdom already opens UNII-3 at 30 dBm),
    # but cfg80211 reads this on first attach so older deployments stay
    # consistent.
    mkdir -p /etc/modprobe.d
    echo "options cfg80211 ieee80211_regdom=US" > /etc/modprobe.d/cfg80211.conf

    # hostapd — 5 GHz ch149 (UNII-3), 80 MHz VHT. MT7921 supports up to
    # 802.11ac on this PHY, which is what AA Wireless wants for clean
    # H.264 throughput.
    mkdir -p /etc/hostapd
    cat > /etc/hostapd/hostapd.conf <<EOF
interface=$WIFI_IFACE
driver=nl80211
ssid=$WIFI_SSID
hw_mode=$WIFI_HW_MODE
channel=$WIFI_CHANNEL
country_code=$WIFI_COUNTRY
ieee80211d=1
ieee80211h=1
ieee80211n=1
ieee80211ac=1
ht_capab=[HT40+][SHORT-GI-20][SHORT-GI-40]
vht_capab=[SHORT-GI-80][MAX-MPDU-11454]
vht_oper_chwidth=1
vht_oper_centr_freq_seg0_idx=155
wmm_enabled=1
wpa=2
wpa_passphrase=$WIFI_PASS
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
EOF

    mkdir -p /etc/default
    cat > /etc/default/hostapd <<EOF
DAEMON_CONF="/etc/hostapd/hostapd.conf"
EOF

    # dnsmasq — bind-interfaces is critical
    mkdir -p /etc/dnsmasq.d
    cat > /etc/dnsmasq.d/bcm-ap.conf <<EOF
interface=$WIFI_IFACE
bind-interfaces
dhcp-range=192.168.44.10,192.168.44.50,255.255.255.0,24h
EOF

    # Static IP via interfaces.d
    mkdir -p /etc/network/interfaces.d
    cat > /etc/network/interfaces.d/bcm-ap <<EOF
auto $WIFI_IFACE
iface $WIFI_IFACE inet static
    address 192.168.44.1
    netmask 255.255.255.0
EOF

    # rfkill unblock — the WiFi card ships soft-blocked on first boot
    # of the M910q (same as BT). hostapd start succeeds rc=0 on a
    # blocked radio but the AP never actually broadcasts.
    rfkill unblock all 2>/dev/null || true
    rfkill unblock wifi 2>/dev/null || true

    # Apply now
    ip addr flush dev "$WIFI_IFACE" 2>/dev/null || true
    ip addr add 192.168.44.1/24 dev "$WIFI_IFACE" 2>/dev/null || true
    ip link set "$WIFI_IFACE" up 2>/dev/null || true

    # System hostapd is left DISABLED — the BCM-internal wifi_ap.py
    # owns the radio via wpa_supplicant P2P-GO. Concurrent hostapd
    # would race for the same iface and trigger nl80211 EBUSY. To
    # re-enable the legacy hostapd path, flip wifi.mode back to
    # "hostapd" in bcm_config.yaml and run `systemctl enable
    # hostapd dnsmasq`.
    systemctl disable hostapd 2>/dev/null || true
    systemctl stop hostapd 2>/dev/null || true
    systemctl mask hostapd 2>/dev/null || true

    # Disable simulation mode (no fake OBD/BT/GPS data on real hardware)
    if [ -f "$BCM_DIR/config/bcm_config.yaml" ]; then
        # Add simulation: false under system: section
        if ! grep -q "simulation:" "$BCM_DIR/config/bcm_config.yaml"; then
            sed -i '/^  log_file:/a\  simulation: false' \
                "$BCM_DIR/config/bcm_config.yaml"
        else
            sed -i 's/^\(  simulation:\).*/\1 false/' \
                "$BCM_DIR/config/bcm_config.yaml"
        fi
    fi

    systemctl daemon-reload

    # Verify config is correct
    echo "  hostapd config: SSID=$WIFI_SSID channel=$WIFI_CHANNEL iface=$WIFI_IFACE"
    grep "^channel=" /etc/hostapd/hostapd.conf || warn "No channel in hostapd.conf"

    # Start services now (|| true prevents set -e from killing the script)
    systemctl restart hostapd 2>/dev/null || true
    systemctl restart dnsmasq 2>/dev/null || true
    sleep 2
    if systemctl is-active --quiet hostapd; then
        echo -e "  ${GREEN}hostapd running${NC}"
    else
        # Don't try to "fix" the config by rewriting it — this exact
        # config is the user's tested known-good. If it didn't come up,
        # it's almost always rfkill or a busy interface. Tell the
        # operator and move on; systemd will retry on next boot.
        warn "hostapd not yet active — check: rfkill list, ip link show $WIFI_IFACE"
        warn "and: sudo journalctl -u hostapd -n 20"
    fi

    # ─── Internet sharing — NAT outbound traffic from AP via uplink ──
    # IPv4 forwarding + MASQUERADE so phones connected to the AP can
    # reach the internet through whatever uplink is up (LTE wwx*,
    # ethernet, etc.). Persists across reboots via sysctl + a small
    # bcm-nat oneshot.
    sed -i 's/^[#[:space:]]*net\.ipv4\.ip_forward.*/net.ipv4.ip_forward=1/' \
        /etc/sysctl.conf 2>/dev/null || true
    grep -q '^net.ipv4.ip_forward=1' /etc/sysctl.conf 2>/dev/null \
        || echo 'net.ipv4.ip_forward=1' >> /etc/sysctl.conf
    sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true

    # Persistent NAT helper. iptables rules don't survive reboot on
    # Debian by default; this oneshot reapplies them after the AP iface
    # comes up. The script is tracked in the repo (config/scripts/bcm-nat.sh)
    # instead of a heredoc here, so setup-x86.sh and apply-fixes.sh can no
    # longer drift apart. It never NATs into p2p-*, bnep* (phone's own
    # internet over BT PAN), docker* or veth*.
    install -m 0755 "$BCM_DIR/config/scripts/bcm-nat.sh" /usr/local/bin/bcm-nat.sh

    cat > /etc/systemd/system/bcm-nat.service <<EOF
[Unit]
Description=BCM — NAT internet sharing from AP via uplink
After=hostapd.service network-online.target bcm-lte.service
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
Environment=AP_IFACE=$WIFI_IFACE
ExecStart=/usr/local/bin/bcm-nat.sh
TimeoutStartSec=20

[Install]
WantedBy=multi-user.target
EOF

    # Late retry — if an uplink (LTE wwx*) appears AFTER bcm-nat.service
    # has finished, a tiny timer re-runs the script once. Done as a timer
    # so it doesn't block boot the way ExecStartPost+sleep30 did
    # (systemd-analyze blame had bcm-nat.service at 30s on every boot).
    cat > /etc/systemd/system/bcm-nat-late.service <<EOF
[Unit]
Description=BCM — re-apply NAT once uplink has settled
After=bcm-nat.service

[Service]
Type=oneshot
Environment=AP_IFACE=$WIFI_IFACE
ExecStart=/usr/local/bin/bcm-nat.sh
EOF
    cat > /etc/systemd/system/bcm-nat-late.timer <<EOF
[Unit]
Description=BCM — fire bcm-nat once 30 s after boot

[Timer]
OnBootSec=30s
Unit=bcm-nat-late.service

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable bcm-nat.service 2>/dev/null || true
    systemctl enable bcm-nat-late.timer 2>/dev/null || true
    systemctl restart bcm-nat.service 2>/dev/null || true
    systemctl start bcm-nat-late.timer 2>/dev/null || true

    ok
fi

# ─── Phase 10: LTE modem (Huawei E3372) ──────────────────────────

step 10 "Configuring LTE modem..."

# Install APN profile, dialer script, and systemd unit unconditionally
# — the modem may enumerate after setup and bcm-lte.service will pick
# it up on boot.
mkdir -p /etc/bcm
if [ ! -f /etc/bcm/lte.conf ]; then
    install -m 0644 "$BCM_DIR/config/lte.conf.example" /etc/bcm/lte.conf
    echo "  Installed Orange Polska APN profile → /etc/bcm/lte.conf"
fi
install -m 0755 "$BCM_DIR/config/scripts/bcm-lte-up.sh" /usr/local/bin/
install -m 0644 "$BCM_DIR/config/systemd/bcm-lte.service" /etc/systemd/system/
# Stable names for the modem's ports; keeps ModemManager off K-Line/GPS/Nano.
install -m 0644 "$BCM_DIR/config/udev/99-bcm-lte.rules" /etc/udev/rules.d/
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --action=change --subsystem-match=usb --subsystem-match=tty 2>/dev/null || true

# LTE goes through NetworkManager + ModemManager — both must be active
# and NM must be allowed to manage the wwan ethernet (wwx*) that MM
# brings up after dialing. Earlier revisions handed wwx to systemd-networkd
# with plain DHCP, which never worked because nothing dialed AT^NDISDUP.
# (modemmanager and network-manager are installed in Phase 2.)
systemctl enable --now ModemManager 2>/dev/null || true
systemctl enable --now NetworkManager 2>/dev/null || true

# Strip any stale unmanage rule for the wwan iface (older setups added one).
if [ -f /etc/NetworkManager/conf.d/bcm-unmanage-wifi.conf ]; then
    sed -i '/^unmanaged-devices=interface-name:ww/d' /etc/NetworkManager/conf.d/bcm-unmanage-wifi.conf
fi
# And drop the legacy systemd-networkd LTE drop-in.
rm -f /etc/systemd/network/50-lte.network

# Avoid wait-online stalling boot if LTE is the only uplink.
systemctl disable systemd-networkd-wait-online.service 2>/dev/null || true
systemctl mask systemd-networkd-wait-online.service 2>/dev/null || true

systemctl daemon-reload
systemctl enable bcm-lte.service 2>/dev/null || true

LTE_IFACE=""
for iface in /sys/class/net/ww*; do
    [ -e "$iface" ] && LTE_IFACE=$(basename "$iface") && break
done

if [ -n "$LTE_IFACE" ] || mmcli -L 2>/dev/null | grep -q Modem; then
    echo "  LTE modem detected; dialing via nmcli + ModemManager..."
    /usr/local/bin/bcm-lte-up.sh 2>&1 | sed 's/^/  /' || true

    sleep 3
    LTE_IFACE=""
    for iface in /sys/class/net/ww*; do
        [ -e "$iface" ] && LTE_IFACE=$(basename "$iface") && break
    done
    if [ -n "$LTE_IFACE" ] && ip addr show "$LTE_IFACE" 2>/dev/null | grep -q "inet "; then
        LTE_IP=$(ip -4 addr show "$LTE_IFACE" | grep -oP 'inet \K[\d.]+')
        echo -e "  ${GREEN}LTE online: $LTE_IFACE = $LTE_IP${NC}"
    else
        warn "LTE not online yet — check: sudo bash $BCM_DIR/config/scripts/bcm-lte-setup.sh --check"
        warn "APN defaults are Orange PL; other carriers: bcm-lte-setup.sh --operator NAME"
    fi
    ok
else
    echo "  No LTE modem found — APN profile installed for next boot."
    ok
fi

# ─── Phase 11: GRUB (silent boot) ────────────────────────────────

step 11 "Configuring silent boot (GRUB)..."

if [ -f /etc/default/grub ]; then
    cp /etc/default/grub /etc/default/grub.bak
    # fsck.repair=yes and never skip fsck at boot: without a buffered supply every
    # ignition-off is a hard power cut, and skipping fsck lets the damage
    # pile up until the box no longer boots. A clean ext4 check costs well
    # under a second; a dirty one gets repaired instead of dropping to an
    # emergency shell (bcm-harden.sh in Phase 13 enforces the same).
    cat > /etc/default/grub <<'EOF'
GRUB_DEFAULT=0
GRUB_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT_QUIET=true
GRUB_DISTRIBUTOR=""
GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=0 vt.global_cursor_default=0 rd.systemd.show_status=false rd.udev.log_level=3 fsck.repair=yes console=tty2"
GRUB_CMDLINE_LINUX=""
GRUB_DISABLE_OS_PROBER=true
EOF
    update-grub 2>/dev/null || true

    # Remove Plymouth if present
    apt-get remove -y -qq plymouth plymouth-themes 2>/dev/null || true
    update-initramfs -u 2>/dev/null || true
fi
ok

# ─── Phase 12: Permissions ────────────────────────────────────────

step 12 "Setting permissions..."

usermod -aG dialout "$BCM_USER" 2>/dev/null || true
usermod -aG video "$BCM_USER" 2>/dev/null || true
usermod -aG audio "$BCM_USER" 2>/dev/null || true
usermod -aG bluetooth "$BCM_USER" 2>/dev/null || true
chown -R "$BCM_USER:$BCM_USER" "$BCM_DIR"

# Auto-power BT adapter on boot AND keep it persistently pairable.
# Without AlwaysPairable=true, BlueZ drops Pairable to false shortly
# after every set, so phones can't initiate pairing reliably.
if [ -f /etc/bluetooth/main.conf ]; then
    # Ensure [General] keys: Class=0x620420 (AV/Carkit + Audio/Telephony/
    # Networking — phones use this to pick the carkit pairing flow),
    # DiscoverableTimeout=0, PairableTimeout=0, AlwaysPairable=true.
    for kv in "Class=0x620420" "DiscoverableTimeout=0" "PairableTimeout=0" "AlwaysPairable=true"; do
        key=${kv%%=*}
        if grep -qE "^[#[:space:]]*${key}[[:space:]]*=" /etc/bluetooth/main.conf; then
            sed -i "s|^[#[:space:]]*${key}[[:space:]]*=.*|${kv}|" /etc/bluetooth/main.conf
        else
            sed -i "/^\[General\]/a ${kv}" /etc/bluetooth/main.conf
        fi
    done
    # [Policy] — AutoEnable powers the adapter on at boot; the Reconnect*
    # keys make bluetoothd itself re-establish the audio/HFP profiles to a
    # trusted device the moment the link drops (phone walks back into
    # range, wakes from doze), without waiting on BCM's own sweep.
    for kv in "AutoEnable=true" "ReconnectAttempts=7" \
              "ReconnectIntervals=1,2,4,8,16,32,64"; do
        key=${kv%%=*}
        if grep -qE "^[#[:space:]]*${key}[[:space:]]*=" /etc/bluetooth/main.conf; then
            sed -i "s|^[#[:space:]]*${key}[[:space:]]*=.*|${kv}|" /etc/bluetooth/main.conf
        elif grep -q '^\[Policy\]' /etc/bluetooth/main.conf; then
            sed -i "/^\[Policy\]/a ${kv}" /etc/bluetooth/main.conf
        else
            printf '\n[Policy]\n%s\n' "$kv" >> /etc/bluetooth/main.conf
        fi
    done
else
    mkdir -p /etc/bluetooth
    cat > /etc/bluetooth/main.conf <<EOF
[General]
Class=0x620420
DiscoverableTimeout=0
PairableTimeout=0
AlwaysPairable=true

[Policy]
AutoEnable=true
ReconnectAttempts=7
ReconnectIntervals=1,2,4,8,16,32,64
EOF
fi

# A2DP / HFP profile registration needs PipeWire's bluez5 SPA plugin —
# without it bluetoothd answers `Protocol not available` to every A2DP
# connect attempt and pairing handshakes get dropped before the audio
# profile completes. pipewire-audio pulls in the right defaults for
# headset routing.
apt-get install -y libspa-0.2-bluetooth pipewire-audio rfkill iw bluez-obexd 2>/dev/null || true

# ofono = HFP call-control backend so the dialer can place/answer/hang up
# calls (PipeWire's native HFP backend has no dial API) — and, with the
# WirePlumber drop-in below, the ONLY HFP backend: without ofonod calls never
# reach the head unit. It used to be installed with `2>/dev/null || true`
# in the line above, so a failed install was invisible. Install it on its
# own and say loudly when it is missing.
apt-get install -y ofono || true
if command -v ofonod >/dev/null 2>&1 || [ -x /usr/sbin/ofonod ]; then
    echo "  ofonod: $(command -v ofonod 2>/dev/null || echo /usr/sbin/ofonod)"
else
    warn "ofono (ofonod) is NOT installed — phone calls will NOT reach the head unit."
    warn "  Fix: sudo apt-get install ofono, then re-run this script (or apply-fixes.sh)."
fi

# adb = the car phone module (src/network/car_phone.py, modules.car_phone):
# USB tethering, GPS forward and battery of the phone mounted in the car.
# Same pattern as ofono: its own checked install, a loud warning when it is
# missing (the module then shows "brak adb" and does nothing else). Only
# the Debian package — no PPA, no SDK download. adb is used over USB only;
# the module runs its server on a Unix socket in the root-only directory
# /run/bcm-adb (ADB_SERVER_SOCKET), not on 127.0.0.1:5037 where every LOCAL
# user could reach it (see docs/WDROZENIE_TESTOWE.md §5.7).
# NOT installed here on purpose (documented only, see the same section):
# /etc/NetworkManager/conf.d/bcm-connectivity.conf ([connectivity] uri +
# interval: NM adds 20000 to the metric of an uplink without internet) and
# no-auto-default=driver:rndis_host,driver:cdc_ncm (no "Wired connection N"
# with metric 100 for the phone) — both wait for a check on the car.
apt-get install -y adb || true
if command -v adb >/dev/null 2>&1; then
    echo "  adb: $(command -v adb)"
else
    warn "adb is NOT installed — the car phone (modules.car_phone) will NOT work."
    warn "  Fix: sudo apt-get install adb, then re-run this script (or apply-fixes.sh)."
fi

# ddcutil = OPTIONAL hardware dimming for modules.auto_brightness
# (src/power/brightness.py): Settings → "Jasność ekranu" → "Sprzętowe
# (DDC/CI)" makes BCM probe the monitor (ddcutil detect / getvcp 10) and,
# if it answers, set its brightness over DDC/CI (the video cable — also on
# a USB-powered monitor). Without ddcutil the row says so and BCM keeps the
# software dimming (an overlay in the kiosk), so a missing package is a
# warning, not an error. Same checked single-package pattern as adb.
apt-get install -y ddcutil || true
if command -v ddcutil >/dev/null 2>&1; then
    echo "  ddcutil: $(command -v ddcutil)"
else
    warn "ddcutil is NOT installed — hardware dimming (DDC/CI) will NOT work; BCM keeps software dimming."
    warn "  Fix: sudo apt-get install ddcutil, then re-run this script (or apply-fixes.sh)."
fi
# ddcutil talks to the monitor through /dev/i2c-*, which only exist with the
# i2c-dev module: load it at every boot (cleanup-x86.sh removes the file)
# and now, so the probe works without a reboot.
cat > /etc/modules-load.d/bcm-i2c.conf <<'EOF'
# BCM: /dev/i2c-* for ddcutil (DDC/CI dimming, modules.auto_brightness)
i2c-dev
EOF
modprobe i2c-dev 2>/dev/null || warn "modprobe i2c-dev failed — DDC/CI needs it (it loads at the next boot)"

# Spoken announcements (modules.voice_announce, src/audio/voice_announce.py):
# espeak-ng is the always-available Polish fallback voice — same checked
# single-package pattern; Piper with the Polish voice pl_PL-gosia-medium is
# the natural one, downloaded into /opt/bcm/piper by install-piper.sh with a
# SHA-256 check of every file (non-fatal: a missing hash or no internet is
# a warning, BCM then speaks with espeak-ng).
apt-get install -y espeak-ng || true
if command -v espeak-ng >/dev/null 2>&1; then
    echo "  espeak-ng: $(command -v espeak-ng)"
else
    warn "espeak-ng is NOT installed — without Piper the car cannot speak (modules.voice_announce)."
    warn "  Fix: sudo apt-get install espeak-ng, then re-run this script (or apply-fixes.sh)."
fi
bash "$BCM_DIR/config/scripts/install-piper.sh" || warn "install-piper.sh failed — BCM speaks with espeak-ng"
# Voice assistant "Hej Alfa" (modules.voice_assistant): offline recognition.
bash "$BCM_DIR/config/scripts/install-vosk.sh" || warn "install-vosk.sh failed — \"Hej Alfa\" will not work"

# Audio peak limiter (audio.limiter: auto, docs/WDROZENIE_M910Q.md § 14.4):
# the LADSPA fast_lookahead_limiter_1913 from swh-plugins at the end of the
# EQ filter-chain. Optional — offline or a missing package is a warning,
# BCM probes the plugin at every graph start and plays without the limiter.
apt-get install -y swh-plugins || true
LIMITER_SO=""
for d in /usr/lib/ladspa /usr/lib/x86_64-linux-gnu/ladspa /usr/local/lib/ladspa; do
    if [ -f "$d/fast_lookahead_limiter_1913.so" ]; then LIMITER_SO="$d/fast_lookahead_limiter_1913.so"; break; fi
done
if [ -n "$LIMITER_SO" ]; then
    echo "  peak limiter: $LIMITER_SO"
else
    warn "swh-plugins (fast_lookahead_limiter_1913.so) is NOT installed — limiter off until installed."
    warn "  Fix: sudo apt-get install swh-plugins, then restart BCM (no re-run needed)."
fi

# The WirePlumber drop-ins in /etc/wireplumber/wireplumber.conf.d use the
# 0.5 SPA-JSON syntax; WirePlumber 0.4 (Lua config) silently ignores them,
# which would leave the native HFP backend active and the dialer dead.
WP_VER=$(wireplumber --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n1 || true)
if [ -z "$WP_VER" ]; then
    warn "wireplumber --version gave no version — cannot check the >= 0.5 requirement"
else
    WP_MAJOR=${WP_VER%%.*}
    WP_MINOR=${WP_VER#*.}
    WP_MINOR=${WP_MINOR%%.*}
    if [ "$WP_MAJOR" -eq 0 ] && [ "$WP_MINOR" -lt 5 ]; then
        warn "WirePlumber $WP_VER < 0.5: 51-bcm-hfp-ofono.conf is ignored (0.5 syntax) — HFP stays on the native backend, the dialer will not work."
    else
        echo "  WirePlumber $WP_VER"
    fi
fi

# D-Bus policy for the oFono HFP backend. WirePlumber runs as the kiosk user
# and registers oFono's HandsfreeAudioAgent (HandsfreeAudioManager.Register on
# org.ofono). Stock ofono.conf only lets root (and at_console, which systemd
# systems no longer honour) talk to org.ofono, so the registration was
# rejected ("Register() failed" / "Rejecting" in the journal) and SCO audio
# never got set up. The user name is validated before it goes into the XML.
if [[ "$BCM_USER" =~ ^[A-Za-z_][A-Za-z0-9_.-]*$ ]]; then
    install -d /etc/dbus-1/system.d
    cat > /etc/dbus-1/system.d/bcm-ofono-pipewire.conf <<EOF
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<!-- Installed by BCM (setup-x86.sh / apply-fixes.sh). WirePlumber runs as
     "$BCM_USER" and, with bluez5.hfphsp-backend = "ofono"
     (51-bcm-hfp-ofono.conf), registers oFono's HandsfreeAudioAgent on the
     system bus. The stock ofono.conf allows that only for root, so without
     this file the agent registration is rejected and calls get no audio.
     Remove this file to revert. -->
<busconfig>
  <policy user="$BCM_USER">
    <allow send_destination="org.ofono"/>
  </policy>
</busconfig>
EOF
    chmod 0644 /etc/dbus-1/system.d/bcm-ofono-pipewire.conf
    # dbus-daemon notices new policy files by itself; reload to be sure.
    systemctl reload dbus.service 2>/dev/null || true
else
    warn "BCM_USER='$BCM_USER' is not a valid user name — D-Bus policy for oFono NOT installed"
fi

# Enable Bluetooth (needed for AA wireless pairing)
cp "$BCM_DIR/config/scripts/bcm-bluetooth-setup.sh" /usr/local/bin/
chmod +x /usr/local/bin/bcm-bluetooth-setup.sh
cp "$BCM_DIR/config/systemd/bcm-bluetooth.service" /etc/systemd/system/
# Stały rejestrator jazdy do diagnostyki (tools/bcm-drive-log.sh --auto).
install -m 0644 "$BCM_DIR/config/systemd/bcm-drive-log.service" /etc/systemd/system/bcm-drive-log.service
systemctl enable bcm-drive-log.service 2>/dev/null || true

# Force BR/EDR-first for bonded phones (else dual-mode phones connect
# over LE and classic AA/A2DP/HFP never come up — auto-connect fails).
# ExecStartPre drop-in runs as root before bluetoothd loads bond records.
install -m 0755 "$BCM_DIR/config/scripts/bt-prefer-bredr.sh" /usr/local/bin/bt-prefer-bredr.sh
install -d /etc/systemd/system/bluetooth.service.d
install -m 0644 "$BCM_DIR/config/systemd/bluetooth.service.d/10-bcm-prefer-bredr.conf" \
    /etc/systemd/system/bluetooth.service.d/10-bcm-prefer-bredr.conf

# HFP call control via ofono. The dialer (bluetooth.py _hfp_dial_dbus) talks
# to org.ofono.VoiceCallManager. ofono runs HFP-ONLY: its udevng plugin
# SEGV-crashes probing the Huawei LTE modem (owned by ModemManager via
# bcm-lte) so we disable it. WirePlumber is pointed at the ofono HFP backend
# (PipeWire's native backend exposes no dial API).
install -d /etc/systemd/system/ofono.service.d
install -m 0644 "$BCM_DIR/config/systemd/ofono.service.d/10-bcm-hfp-only.conf" \
    /etc/systemd/system/ofono.service.d/10-bcm-hfp-only.conf
install -d /etc/wireplumber/wireplumber.conf.d
install -m 0644 "$BCM_DIR/config/wireplumber/wireplumber.conf.d/51-bcm-hfp-ofono.conf" \
    /etc/wireplumber/wireplumber.conf.d/51-bcm-hfp-ofono.conf
# Phone music at full level: A2DP stream volume no longer tied to AVRCP
# (BCM follows the phone slider itself, see 52-bcm-bt-volume.conf).
install -m 0644 "$BCM_DIR/config/wireplumber/wireplumber.conf.d/52-bcm-bt-volume.conf" \
    /etc/wireplumber/wireplumber.conf.d/52-bcm-bt-volume.conf
# USB sound cards in 16-bit: playback + mic fit on a full-speed (USB 1.1)
# card together (53-bcm-usb-audio-s16.conf; SB Omni 5.1 lost both on the
# assistant's mic open: "Not enough bandwidth").
install -m 0644 "$BCM_DIR/config/wireplumber/wireplumber.conf.d/53-bcm-usb-audio-s16.conf" \
    /etc/wireplumber/wireplumber.conf.d/53-bcm-usb-audio-s16.conf
systemctl enable ofono 2>/dev/null || true
# Fresh install: the user's PipeWire/WirePlumber pick up the drop-in and the
# D-Bus policy at the reboot this script ends with. Restarting them now
# (if a session is already running) is harmless; bcm-headunit is not running
# yet, so its EQ child (`pipewire -c`, not supervised) cannot be orphaned.
systemctl --user -M "$BCM_USER@" restart wireplumber pipewire pipewire-pulse 2>/dev/null || true

# Clean up Intel-8087 disable artifacts from prior installs (the MT7921
# combo card replaces the old internal Intel BT so the udev rule and
# BCM_BT_KEEP_INTERNAL/PREFER_INTERNAL flags are no longer needed).
rm -f /etc/udev/rules.d/81-bcm-disable-intel-bt.rules
if [ -f /etc/default/bcm-bluetooth ]; then
    sed -i '/^BCM_BT_KEEP_INTERNAL=/d;/^BCM_BT_PREFER_INTERNAL=/d' /etc/default/bcm-bluetooth
fi
udevadm control --reload-rules 2>/dev/null || true

# Persist BT rfkill unblock across boots — without this many baremetal
# boards (M910q, OPi 5 Pro) come up with bluetooth soft-blocked even
# though bluetooth.service is enabled, and the BCM "BT" toggle has
# nothing to talk to. systemd-rfkill restores the saved state on
# subsequent boots once we set it once now.
if command -v rfkill >/dev/null 2>&1; then
    rfkill unblock bluetooth 2>/dev/null || true
fi

systemctl daemon-reload
systemctl enable bluetooth bcm-bluetooth 2>/dev/null || true
systemctl enable systemd-rfkill 2>/dev/null || true
# Restart bluetooth so the new main.conf defaults (AlwaysPairable etc.)
# take effect before bcm-bluetooth applies adapter-level settings.
systemctl restart bluetooth 2>/dev/null || true
systemctl restart bcm-bluetooth 2>/dev/null || true
ok

# ─── Phase 13: Hardening (power-loss resilience) ─────────────────

step 13 "Hardening (power cuts + faster boot)..."

# journald in RAM, shorter writeback, noatime on /, fsck.repair=yes, no
# apt timers / wait-online / cloud-init, bcm.env scaffold (0600). --no-units:
# Phase 6 already installed the BCM units. A failure here must not abort
# the rest of the setup — the script is idempotent and can be re-run.
if BCM_DIR="$BCM_DIR" bash "$BCM_DIR/config/scripts/bcm-harden.sh" --no-units; then
    ok
else
    warn "bcm-harden.sh failed — preview and re-run it:"
    warn "  sudo bash $BCM_DIR/config/scripts/bcm-harden.sh --dry-run"
fi

# ─── Phase 14: Quick test ────────────────────────────────────────

step 14 "Testing BCM (headless)..."

# Same base config as the installed unit (bcm-headunit.service sets
# BCM_CONFIG=config/bcm_config.yaml); BCM_CONFIG in the environment
# overrides it. Restricted to a plain relative/absolute path because it is
# spliced into the su -c command line below.
SMOKE_CONFIG="${BCM_CONFIG:-config/bcm_config.yaml}"
case "$SMOKE_CONFIG" in
    *[!A-Za-z0-9_./-]*) fail "BCM_CONFIG contains unexpected characters: $SMOKE_CONFIG" ;;
esac
TEST_OUTPUT=$(su - "$BCM_USER" -c "cd $BCM_DIR && source .venv/bin/activate && timeout 10 python main.py --platform x86 --config $SMOKE_CONFIG --frontend 2>&1" || true)

if echo "$TEST_OUTPUT" | grep -qi "running on\|serving flask\|started"; then
    echo -e "  ${GREEN}Flask started OK${NC}"
else
    warn "Flask may not have started cleanly. Output:"
    echo "$TEST_OUTPUT" | head -5
    echo "  (Non-fatal — may work after reboot with displays connected)"
fi

# ─── Phase 15: Summary ───────────────────────────────────────────

step 15 "Done!"

echo ""
echo "========================================="
echo " Setup complete. Next steps:"
echo "========================================="
echo ""
echo " 1. Reboot:"
echo "    sudo reboot"
echo ""
echo " 2. After reboot, verify:"
echo "    - Splash plays on both displays"
echo "    - Dashboard appears on $MAIN_OUTPUT"
echo "    - Touch works on main display"
echo "    - Power button → suspend (not shutdown)"
echo "    - Phone sees '$WIFI_SSID' and gets IP"
echo "    - findmnt -no OPTIONS /   (noatime)"
echo "    - cat /proc/cmdline       (fsck.repair=yes)"
echo "    - systemctl list-timers   (bcm-timesync, no apt-daily)"
echo ""
echo " BIOS (F1 at power-on): Power → After Power Loss → Power On,"
echo " otherwise the PC stays off when the ignition brings power back."
echo ""
echo " API keys / passwords go to /etc/bcm/bcm.env (root:root 0600):"
echo "    sudo nano /etc/bcm/bcm.env"
echo ""
echo " To replace placeholder splash with your own:"
echo "    cp your_video.mp4 $BCM_DIR/assets/splash/main.mp4"
echo "    cp your_small.mp4 $BCM_DIR/assets/splash/small.mp4"
echo ""
echo " If displays are swapped, edit the top of"
echo " $BCM_HOME/.xinitrc (MAIN_OUTPUT/SMALL_OUTPUT)"
echo ""
echo " To re-run this script after changes:"
echo "    cd $BCM_DIR && sudo bash config/scripts/setup-x86.sh"
echo "========================================="
