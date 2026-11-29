# BCM v8.5 — x86 Platform Setup (Lenovo M910q)

Complete step-by-step guide to building the BCM headunit on a Lenovo
ThinkCentre M910q Tiny (or similar x86 mini-PC). Follow sections in
order — each builds on the previous one.

> **Quick setup:** After installing Debian 13 (§3), you can run the all-in-one
> script instead of following §4–§10 manually:
> ```bash
> cd /opt/bcm
> sudo bash config/scripts/setup-x86.sh
> ```
> Edit the USER CONFIG section at the top of the script first (display outputs,
> WiFi settings). The script is idempotent — safe to re-run after fixing issues.

> **Primary platform:** Lenovo M910q Tiny (i5-6400T, 8GB DDR4, 256GB NVMe)
> **Also tested:** Gigabyte GA-N3050N-D2P (Celeron N3050, legacy)

---

## 1. Hardware Overview

### 1.1 Lenovo M910q specs

| Component | Spec |
|-----------|------|
| CPU | Intel i5-6400T (4C/4T, 2.2-2.8GHz, Skylake) |
| GPU | Intel HD 530 (VAAPI hardware decode) |
| RAM | 8 GB DDR4 2400 |
| Storage | 256 GB NVMe SSD |
| WiFi | MediaTek MT7921 2×2 802.11ax (M.2 Key E, replaces stock Intel 8265) |
| Bluetooth | MediaTek MT7921 BT 5.2 (USB side of the same M.2 combo card) |
| Display | **2× DisplayPort** (mini-DP) |
| USB | 6× USB 3.0 + 1× USB-C |
| Power | 65W external 20V barrel jack |
| Form factor | 1 litre Tiny — fits behind car dash |

### 1.2 Dual display

Both outputs are **DisplayPort**. Most car displays have HDMI input —
use passive DP-to-HDMI adapter cables (~10-15 PLN each).

| Output | Display | Resolution | Content |
|--------|---------|-----------|---------|
| main | 10.1" IPS touchscreen | 1280×800 | BCM dashboard (port 5002) |
| second | 6.86" widescreen, optional | 1280×480 | Small dashboard (port 5003) |

These are the values in `display.dashboard` / `display.small` in
`config/bcm_config.yaml`, which is the source of truth. The second panel is
hot-pluggable — `small-display-watch.sh` raises and drops its window when the
connector appears or disappears.

**Discover your connector names** (run after OS install):
```bash
for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done
```

### 1.3 WiFi and Bluetooth

MT7921 combo card (PCIe `[14c3:7961]` + USB BT `[0489:e0cd]`) replaces
the stock Intel 8265 in the M.2 Key E slot. Both radios need the
`firmware-mediatek` package (Debian non-free-firmware) — without it,
`mt7921e` reports `hardware init failed` and BT reports
`Failed to load firmware file (-2)`.

- MT7921 supports P2P-GO on 5GHz ch149 at 80MHz VHT, 30 dBm — first try.
- BT 5.2 (HCI version 5.2, Manufacturer: MediaTek, Inc.) handles AA
  pairing + A2DP + HFP cleanly. No tx-timeout reset like the old Intel 8087.
- Fallback: USB WiFi dongle (RTL8812BU) only needed if you want
  ALFA-NET concurrent with AA Wireless (single radio can't host both —
  MT7921 advertises `#{AP, P2P-GO} <= 1`).

### 1.4 USB device layout

```
M910q USB ports
  ├── USB Hub (powered, 7-port)
  │     ├── Arduino Pro Micro #1 (input: SWC, buttons, doors, sensors)
  │     ├── Arduino Nano #2 (output: relays, lock, lights, wipers)
  │     ├── USB GPS (NEO-M8N)
  │     ├── USB LTE modem (Huawei E3372)
  │     └── USB microphone
  ├── USB DAC (ES9038Q2M, direct port) → short RCA (0.5–1 m) → DIY TDA7850 4-ch amp (under the dash)
  │                                         → ISO adapter (ISO B) → factory door speakers
  └── USB 4-ch AHD grabber (cameras)
```

---

## 2. Power Supply + Battery Buffer

> **Authoritative design, in Polish:
> [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) (ZB).** This section
> is a short English summary; when the two disagree, ZB wins. Earlier
> revisions of this section described a superseded design — two power
> domains with an ignition relay cutting the PC, a bank of four to six 5 Ah
> SLA packs, a Schottky diode feeding a *buck* module as the "charger" at
> 15–20 A, and a 45 W boost module for the PC. That text was removed; what
> exactly was wrong with it is recorded in ZB §13.1–§13.3.

### 2.1 One buffered rail, three machine states

Everything — the M910q, the displays, the three Arduinos, the relay module,
BLE and 433 MHz receivers — hangs on **one buffered 12 V rail** behind the
low-voltage disconnect. **Ignition is only a signal:** an Arduino sees it
through a PC817 and pulses the M910q power button (S3 on key-off, wake on
key-on, a 5 s pulse for a hard power-off after 2 h parked). Relays in the
power path: the charge relay K1, the LVD's own relay and relay KA on the
amplifier branch (switched by BCM running, not by the key); nothing cuts
the PC when the key turns. Layout: only the bank, the charging path,
the ground disconnect S1 and the main fuse **F7 = MIDI 40 A** stay in the
trunk; **one 10 mm² OFC pair** (red + black, ~4.5–5 m) runs to a ventilated
under-dash box on the passenger side, next to the M910q. The box holds the
LVD (XH-M609), distribution board B (F8–F11, F13, F15), the 20 V step-up
and the front star ground point, which connects back **only** through the
black 10 mm² to the bank ground point (no extra chassis bond). The
amplifier (a DIY TDA7850 board) sits under the dash too and is fed on its
own branch that bypasses the LVD contacts: box input block → F14 ATO 20 A
(inline) → relay KA (Bosch 30 A) → amp +12 V, 4–6 mm², short; ground to
the front star point. Speakers are driven through an ISO adapter on the
factory radio harness (ISO B); ISO A7 (ignition) is used only as a sense
signal via a PC817 input. The KA coil is fed after the
LVD (F15 1 A) through a 5 V relay module powered from an M910q USB port, so
the amp has power only while BCM runs and the bank is above the LVD
threshold (S3, power-off and LVD cut all open KA). Details and why: ZB §2.

### 2.2 Battery bank and charging

| Part | What it is | Setting / note |
|------|-----------|----------------|
| Bank | 7 × CSB HR1221W (12 V 5.1 Ah **AGM**) in parallel — 35.7 Ah | two steel baskets (4 + 3) in the trunk, bolted to the bulkhead behind the rear seat, ≈ 16.8 kg with baskets (ZB §4.7) |
| Bank wiring | 6 mm² OFC link between baskets, insulated M6 bus block per pole per basket, equal 2.5 mm² pack leads | diagonal take-off: "+" from the left basket, "−" from the right one (ZB §4.3) |
| Charge relay K1 | 30 A, coil from ignition or alternator D+ | disconnects charging with the engine off (ZB §5.4) |
| Chargers | **2 × XY-SK120** buck-boost CC-CV modules in parallel | CV 14.40 V, CC 5.0 A each — ≈ 10 A total, ≈ 5 A net into the bank; no float stage, no temperature input, so CV is changed seasonally (ZB §5.2–§5.5) |
| Overcharge cut-off | **2 × XH-M603**, one per charger | opens at 15.30 V, closes at 14.00 V (ZB §6) |
| LVD | XH-M609, in the under-dash box | 11.00 V cut-off, 12.60 V reconnect (ZB §7); it sees the bank voltage minus the 10 mm² pair drop (≈ 0.1 V with the PC alone), so it cuts slightly early — the safe side (ZB §8a) |
| PC supply | step-up **1200 W / 20 A set to 20.0 V**, in the under-dash box next to the M910q | 4 mm² run of ~0.5–1 m to the M910q; no CPU power cap needed (ZB §3) |
| Fuses | F1 20 A at the starter battery, 10 A per pack, F7 MIDI 40 A (10 mm² pair to the front) and F12 (charging) at the bank, 1 A on the bank-sense wire; under the dash: F8–F11, F13 and F15 1 A (KA coil) on board B after the LVD, amplifier F14 ATO 20 A before the LVD | full table: ZB §8.1 |

The charge voltages above (14.40 V absorption; 13.5–13.8 V is the
catalogue float range) are correct for this AGM series. The catalogue
charge-current ceiling is 2.1 A per pack (14.7 A for seven); the binding
limit is the charging path, not the cells.

### 2.3 Standby budget

| State | Draw from the bank | 35.7 Ah bank, to 50 % DoD |
|-------|--------------------|---------------------------|
| Running | ≈ 4–6 A (5 A assumed) | ~3.6 h with the engine off |
| S3 | 200–460 mA + step-up idle current | 1.6–3.7 days (without idle current) |
| Off (5 s pulse) | 50–150 mA + step-up idle current | 5.0–14.9 days (without idle current) |

The step-up's own idle current is not published by sellers and has to be
measured (ZB §3.4); until then the times above are an upper bound. Full
tables, including the LVD module's self-draw: ZB §9.2. Earlier revisions of
this section quoted "~17 days" — that was a full discharge, not 50 % DoD
(ZB §13.3).

---

## 3. OS Installation

### 3.1 Install Debian 13 (Trixie) minimal

Download **Debian 13 (Trixie) netinst** amd64 ISO. Write to USB stick.

> Debian 12 (Bookworm) also works. Trixie has newer kernel,
> better Intel GPU support, and Python 3.13.

**Lenovo BIOS:** Press **F1** at boot.
- Startup → Boot Priority → USB first

**Partitioning (manual):**

| Partition | Size | Type |
|-----------|------|------|
| ESP | 512MB-1GB | EFI System |
| Root | Rest of disk | ext4, mount `/` |
| Swap | **none** (use zram later) | — |

**Software selection:** UNCHECK everything except "SSH server" and
"standard system utilities". No desktop environment.

### 3.2 Post-install: sudo + non-free firmware

```bash
su -
apt install -y sudo
usermod -aG sudo abner
exit
# Log out and back in as abner

# Enable non-free firmware (Trixie may have it already)
grep non-free /etc/apt/sources.list || \
    sudo sed -i 's/main$/main contrib non-free non-free-firmware/' /etc/apt/sources.list
sudo apt update
```

### 3.3 Static IP (optional)

```bash
# Find interface name
ip addr show  # e.g., enp0s31f6

sudo tee /etc/network/interfaces.d/static >/dev/null <<EOF
auto enp0s31f6
iface enp0s31f6 inet static
    address 192.168.1.100
    netmask 255.255.255.0
    gateway 192.168.1.1
    dns-nameservers 8.8.8.8 1.1.1.1
EOF
sudo systemctl restart networking
```

---

## 4. System Packages

```bash
sudo apt update && sudo apt upgrade -y

# Core
sudo apt install -y \
    python3 python3-venv python3-full python3-dev python3-serial \
    git curl wget

# Display / kiosk (Debian 13: package is "chromium")
sudo apt install -y \
    xserver-xorg xinit x11-xserver-utils \
    unclutter chromium

# Intel GPU (VAAPI hardware video decode)
sudo apt install -y \
    intel-media-va-driver vainfo libva-drm2

# Audio
sudo apt install -y \
    pipewire pipewire-pulse wireplumber alsa-utils mpv

# MediaTek MT7921 WiFi + Bluetooth (replaces firmware-iwlwifi)
sudo apt install -y \
    firmware-mediatek bluez bluez-tools network-manager hostapd dnsmasq

# Camera / video
sudo apt install -y \
    ffmpeg v4l-utils

# Power management
sudo apt install -y acpid

# zram (replaces swap)
sudo apt install -y zram-tools
echo -e 'ALGO=lz4\nPERCENT=50' | sudo tee /etc/default/zramswap
sudo systemctl enable zramswap
```

Reboot, then verify VAAPI:
```bash
sudo reboot
# After reboot:
vainfo   # should show VAProfileH264 entries
```

---

## 5. BCM Installation

### 5.1 Clone and install

```bash
cd /opt
sudo git clone https://github.com/geek95dg/Alfa156-headunit.git bcm
sudo chown -R $USER:$USER /opt/bcm
cd /opt/bcm

# Debian 13 enforces PEP 668 — always use venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-x86.txt
```

### 5.2 Permissions

```bash
sudo usermod -aG dialout $USER   # serial ports (Arduino)
# Log out and back in
```

### 5.3 Display configuration

Edit `config/bcm_config.yaml` for your main display:

```yaml
display:
  dashboard:
    width: 1280       # 10.1" panel (production default)
    height: 800       # set 1024x600 if you are bench-testing on a 7" panel
```

### 5.4 Test BCM manually

```bash
source /opt/bcm/.venv/bin/activate
python3 main.py --platform x86 --config config/bcm_config.yaml --frontend
# Open browser: http://localhost:5002
# Ctrl+C to stop
```

If the dashboard loads in your browser — BCM works. Continue to next section.

---

## 6. Systemd Services

Install services so BCM auto-starts on boot.

### 6.1 Install all service files

```bash
cd /opt/bcm

sudo cp config/systemd/bcm-headunit-x86.service /etc/systemd/system/bcm-headunit.service
sudo cp config/systemd/bcm-ignition-watcher.service /etc/systemd/system/
sudo cp config/systemd/bcm-splash-main.service /etc/systemd/system/
sudo cp config/systemd/bcm-splash-small.service /etc/systemd/system/
sudo cp config/systemd/bcm-resume.service /etc/systemd/system/

sudo systemctl mask bcm-kiosk.service
sudo systemctl daemon-reload
sudo systemctl enable bcm-ignition-watcher bcm-splash-main bcm-splash-small bcm-resume
```

### 6.2 Power button → suspend

```bash
sudo mkdir -p /etc/acpi/events
sudo tee /etc/acpi/events/power-button >/dev/null <<EOF
event=button/power
action=/usr/local/bin/bcm-power-toggle.sh
EOF
sudo cp /opt/bcm/config/scripts/bcm-power-toggle.sh /usr/local/bin/
sudo chmod +x /usr/local/bin/bcm-power-toggle.sh
sudo systemctl enable acpid
```

### 6.3 Test services (no reboot yet)

```bash
sudo systemctl start bcm-ignition-watcher
sudo journalctl -fu bcm-ignition-watcher -u bcm-headunit
# Should show: AUTOSTART → BCM started
# Ctrl+C to stop watching

# Verify Flask is running
curl http://localhost:5002
```

---

## 7. Boot Optimization + Splash Video

### 7.1 BIOS settings (Lenovo M910q)

Press **F1** at boot:
- **Startup → Fast Boot:** Enabled
- **Security → Secure Boot:** Disabled
- **Power → After Power Loss:** Power On
- **USB Setup → USB Legacy:** Disabled

### 7.2 GRUB — hidden, silent

```bash
sudo cp /etc/default/grub /etc/default/grub.bak
sudo tee /etc/default/grub >/dev/null <<'EOF'
GRUB_DEFAULT=0
GRUB_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT_QUIET=true
GRUB_DISTRIBUTOR=""
GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=0 vt.global_cursor_default=0 rd.systemd.show_status=false rd.udev.log_level=3 fsck.repair=yes console=tty2"
GRUB_CMDLINE_LINUX=""
GRUB_DISABLE_OS_PROBER=true
EOF
sudo update-grub
```

**Use `fsck.repair=yes`, never `fsck.mode=skip`:** without a buffered supply
every ignition-off is a hard power cut. Skipping fsck lets ext4 damage pile
up until the box no longer boots; a clean check takes a fraction of a second
(`setup-x86.sh` and `bcm-harden.sh` set the same).

**Do NOT add `splash`** — that enables Plymouth spinner.

### 7.3 Remove Plymouth

```bash
sudo apt remove -y plymouth plymouth-themes 2>/dev/null
sudo update-initramfs -u
```

### 7.4 Splash video files

```bash
mkdir -p /opt/bcm/assets/splash

# Encode main splash to match your display:
# 7":  ffmpeg -i source.mp4 -vf scale=1024:600 -c:v libx264 -crf 23 -c:a aac -y main.mp4
# 10": ffmpeg -i source.mp4 -vf scale=1280:800 -c:v libx264 -crf 23 -c:a aac -y main.mp4
cp your_main_video.mp4 /opt/bcm/assets/splash/main.mp4

# Second display splash (silent, 1280x480):
# ffmpeg -i source.mp4 -vf scale=800:480 -an -c:v libx264 -crf 23 -y small.mp4
cp your_small_video.mp4 /opt/bcm/assets/splash/small.mp4
```

### 7.5 Test splash manually

```bash
# Stop X first (DRM needs exclusive framebuffer access)
sudo chvt 2
sudo pkill Xorg 2>/dev/null

# Find your connectors
for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done

# Test main splash (replace DP-1 with your connector name)
sudo mpv --fs --vo=drm --hwdec=auto /opt/bcm/assets/splash/main.mp4
# Ctrl+C to stop

# Test small splash on second output
sudo mpv --fs --vo=drm --drm-connector=DP-2 --no-audio --hwdec=auto \
    /opt/bcm/assets/splash/small.mp4
```

If the connector name isn't `DP-1`/`DP-2`, update the splash services:
```bash
# For the small display splash:
sudo systemctl edit bcm-splash-small
# Add:
# [Service]
# Environment=BCM_SPLASH_DRM_SMALL=YourConnectorName
```

### 7.6 Expected boot timeline

| Time | What happens |
|------|-------------|
| 0-2s | Lenovo BIOS (fast boot) |
| 2-4s | Kernel loads (black, silent) |
| 4-5s | Splash video on both displays (VAAPI hw decode) |
| 5-10s | BCM Flask starts behind splash |
| 10-12s | Splash ends → X starts → Chromium kiosk |
| **~12s** | **Dashboard visible** |

---

## 8. Kiosk Display Setup

### 8.1 Allow non-root startx

```bash
sudo tee /etc/X11/Xwrapper.config >/dev/null <<EOF
allowed_users=anybody
needs_root_rights=yes
EOF
```

### 8.2 Autologin on tty1

```bash
sudo mkdir -p /etc/systemd/system/getty@tty1.service.d
sudo tee /etc/systemd/system/getty@tty1.service.d/autologin.conf >/dev/null <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $USER --noclear %I \$TERM
EOF
sudo systemctl daemon-reload
```

### 8.3 Auto-start X

```bash
cat >> ~/.bash_profile <<'EOF'

# BCM kiosk: start X on tty1 only
if [ -z "$DISPLAY" ] && [ "$(tty)" = "/dev/tty1" ]; then
    exec startx -- -nocursor
fi
EOF
```

### 8.4 Install dual-display xinitrc

```bash
cp /opt/bcm/config/scripts/xinitrc-x86-dual ~/.xinitrc
```

The xinitrc auto-detects your display resolution:
- **7" (≤1024px):** applies 1.1× scale (+10% bigger UI)
- **10" (≥1280px):** native scale (more screen space)

It positions DP-1 (main) at 0,0 and DP-2 (small) to the right.
Touch input is mapped to DP-1 only.

**If your connectors aren't DP-1/DP-2**, edit `~/.xinitrc`:
```bash
nano ~/.xinitrc
# Change DP-1 and DP-2 to match your actual connector names
```

### 8.5 Reboot and test

```bash
sudo reboot
```

You should see: splash video → BCM dashboard on main display,
small dashboard on second display. Both in kiosk mode, no cursor.

**If displays are merged** (both sites on one screen):
- Check that both displays are physically connected and detected
- Run `DISPLAY=:0 xrandr` via SSH to see the layout
- The xinitrc uses `--window-position` to place windows — verify
  the positions match your xrandr output

---

## 9. Suspend / Wake

### 9.1 Lifecycle

| Event | Action | Time |
|-------|--------|------|
| Cold boot | Splash → BCM starts (--autostart) | ~12s |
| Power button | Stop BCM → suspend to S3 | instant |
| Power button again | Resume → BCM restarts | ~3s |
| Ignition OFF | Stop BCM → suspend (5s delay) | ~5s |
| Ignition ON | Resume → BCM restarts | ~3s |
| 24h standby | Next wake → cold boot with splash | ~12s |

### 9.2 BIOS wake settings

Press F1:
- **Power → After Power Loss:** Power On
- **Power → Wake on USB:** Disabled — the M910q cuts USB power in S3, so
  nothing on USB (Arduino HID keys, the car phone) can wake it; it only
  causes false wake-ups. Wake goes through the power button: the relay
  driven by Nano #2 (sensor hub) in the buffered build, or a manual press.
- **Power → Wake on LAN:** Disabled (the Ethernet port is not used)

### 9.3 Prevent systemd-logind from handling power button

By default, logind intercepts the power button and triggers shutdown
(that's why you see 40s boot — it's a full shutdown, not suspend).
Tell logind to ignore it so only acpid handles it:

```bash
sudo mkdir -p /etc/systemd/logind.conf.d
sudo tee /etc/systemd/logind.conf.d/bcm-power.conf >/dev/null <<EOF
[Login]
HandlePowerKey=ignore
HandleSuspendKey=ignore
HandleLidSwitch=ignore
EOF
sudo systemctl restart systemd-logind
```

### 9.4 Test

```bash
sudo systemctl suspend
# Press power button → should wake in ~3s (not 40s cold boot)
journalctl -u bcm-resume --no-pager -n5
```

---

## 10. WiFi Access Point (for Wireless Android Auto)

### 10.1 Test MT7921 AP / P2P-GO mode

The M910q's WiFi interface (under `mt7921e`) is `wlp2s0`. The card
exposes ch36-165 with the worldwide regdom in `firmware-mediatek`;
ch149 (UNII-3) is available at 30 dBm with no NO-IR flag.

```bash
# Verify the right card + driver loaded
lspci -nn | grep -i mediatek                       # expect [14c3:7961]
iw list | grep -A5 "Supported interface modes"     # expect AP, P2P-GO
iw phy phy1 info | grep -A1 5745                   # expect (30.0 dBm)

# Set country code (worldwide default already works; this is belt+braces)
sudo iw reg set US

# Quick P2P-GO sanity test on ch149 (BCM production mode)
sudo systemctl stop wpa_supplicant.service NetworkManager
sudo rfkill unblock wifi
sudo mkdir -p /tmp/p2p-test/ctrl
sudo tee /tmp/p2p-test/wpa.conf >/dev/null <<EOF
ctrl_interface=DIR=/tmp/p2p-test/ctrl GROUP=netdev
update_config=1
country=US
device_name=MT7921-Test
device_type=8-0050F204-2
p2p_go_intent=15
p2p_go_ht40=1
p2p_go_vht=1
EOF
sudo wpa_supplicant -B -i wlp2s0 -D nl80211 -c /tmp/p2p-test/wpa.conf
sudo wpa_cli -p /tmp/p2p-test/ctrl -i wlp2s0 p2p_group_add freq=5745 persistent
sleep 2
iw dev   # expect Interface p2p-wlp2s0-0, type P2P-GO, channel 149, width: 80 MHz

# Cleanup + restart system services
sudo wpa_cli -p /tmp/p2p-test/ctrl -i wlp2s0 p2p_group_remove p2p-wlp2s0-0
sudo pkill -f "wpa_supplicant.*p2p-test"
sudo rm -rf /tmp/p2p-test
sudo systemctl start NetworkManager wpa_supplicant.service
```

Alternative: regular hostapd ch149 80MHz VHT (the static fallback
written by `setup-x86.sh` — see `/etc/hostapd/hostapd.conf`).

### 10.2 USB dongle fallback (RTL8812BU)

Only needed if you want `ALFA-NET` to broadcast concurrently with
the AA Wireless P2P-GO group (MT7921 admits one AP role per radio):
```bash
sudo apt install -y dkms bc linux-headers-$(uname -r)
cd /tmp
git clone https://github.com/morrownr/88x2bu-20210702.git
cd 88x2bu-20210702
sudo ./install-driver.sh
sudo reboot
```

### 10.3 Persistent AP

Once you confirmed the test AP works (phone sees SSID):

```bash
WIFI_IFACE=wlp2s0   # change if using USB dongle

# Step 1: Release interface from NetworkManager
sudo nmcli device set $WIFI_IFACE managed no

# Step 2: hostapd config
sudo tee /etc/hostapd/hostapd.conf >/dev/null <<EOF
interface=$WIFI_IFACE
driver=nl80211
ssid=ALFA_AA
hw_mode=a
channel=149
ieee80211n=1
ieee80211ac=1
wpa=2
wpa_passphrase=AlfaRomeo156
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_pairwise=CCMP
country_code=PL
EOF

sudo tee /etc/default/hostapd >/dev/null <<EOF
DAEMON_CONF="/etc/hostapd/hostapd.conf"
EOF

# Step 3: DHCP — must bind to specific interface only
sudo tee /etc/dnsmasq.d/bcm-ap.conf >/dev/null <<EOF
interface=$WIFI_IFACE
bind-interfaces
dhcp-range=192.168.44.10,192.168.44.50,255.255.255.0,24h
EOF

# Step 4: Static IP (assign BEFORE hostapd starts)
sudo tee /etc/network/interfaces.d/bcm-ap >/dev/null <<EOF
auto $WIFI_IFACE
iface $WIFI_IFACE inet static
    address 192.168.44.1
    netmask 255.255.255.0
EOF

# Step 5: Prevent NetworkManager from reclaiming the interface on reboot.
# ONE key with every rule (';'-separated): NM does not merge the same key
# from several conf.d files — the file parsed last wins. p2p-* = Wi-Fi Direct
# groups (setup-x86.sh writes exactly this line).
sudo rm -f /etc/NetworkManager/conf.d/bcm-unmanage-p2p.conf
sudo tee /etc/NetworkManager/conf.d/bcm-unmanage-wifi.conf >/dev/null <<EOF
[keyfile]
unmanaged-devices=interface-name:$WIFI_IFACE;interface-name:p2p-*
EOF

# Step 6: Apply IP now and start services
sudo ip addr flush dev $WIFI_IFACE
sudo ip addr add 192.168.44.1/24 dev $WIFI_IFACE
sudo ip link set $WIFI_IFACE up

sudo systemctl unmask hostapd
sudo systemctl enable hostapd dnsmasq
sudo systemctl start hostapd dnsmasq
```

### 10.4 BCM config

```yaml
# config/bcm_config.yaml:
wifi:
  enabled: true
  ssid: ALFA_AA
  password: AlfaRomeo156
```

---

## 11. Android Auto — Compile from Source (Optional)

> **Prerequisite:** BCM must be fully working (§1-§8) before this step.
> AA is optional — all other features work without it.

### 11.1 Install build dependencies

```bash
sudo apt install -y \
    cmake build-essential \
    libboost-all-dev libusb-1.0-0-dev libssl-dev \
    libprotobuf-dev protobuf-compiler \
    qtbase5-dev qtchooser qt5-qmake qtbase5-dev-tools \
    qtmultimedia5-dev libqt5multimedia5-plugins \
    qtconnectivity5-dev qtdeclarative5-dev \
    qml-module-qtquick2 qml-module-qtquick-controls2 \
    libqt5websockets5-dev libqt5bluetooth5 \
    libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
    gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly \
    gstreamer1.0-libav \
    libtag1-dev librtaudio-dev \
    xvfb matchbox-window-manager
```

### 11.2 Build aasdk

```bash
cd /tmp
git clone --recurse-submodules https://github.com/openDsh/aasdk.git
cd aasdk

# Fix: OpenSSL 3.0 removed FIPS_mode_set
sed -i 's/FIPS_mode_set(0);/\/\/ FIPS_mode_set(0); \/\/ removed in OpenSSL 3.0/' \
    src/Transport/SSLWrapper.cpp

mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release
make -j$(nproc)
sudo make install
sudo ldconfig
```

### 11.3 Build h264bitstream (no Makefile in repo)

```bash
cd /tmp
git clone https://github.com/aizvorski/h264bitstream.git
cd h264bitstream

gcc -c -fPIC h264_stream.c h264_sei.c -I.
ar rcs libh264bitstream.a h264_stream.o h264_sei.o

sudo cp libh264bitstream.a /usr/local/lib/
sudo cp h264_stream.h h264_sei.h h264_avcc.h h264_slice_data.h bs.h \
    /usr/local/include/
sudo ldconfig
```

### 11.4 Build openauto

```bash
cd /tmp
git clone --recurse-submodules https://github.com/openDsh/openauto.git
cd openauto

# Fix: Debian 13 librtaudio 6.x renamed RtAudioError
sed -i 's/catch(const RtAudioError& e)/catch(const std::exception\& e)/g' \
    openauto/Projection/RtAudioOutput.cpp

mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release
make -j$(nproc)
sudo make install
```

> **Wireless-only autoapp (`BCM_AA_USB`).** `config/scripts/install-openauto.sh`
> additionally comments out `this->waitForUSBDevice();` and
> `this->enumerateDevices();` in `openauto/App.cpp` (`BCM_AA_USB=0`, the
> default): stock autoapp sends the Android Auto accessory (AOAP) handshake to
> EVERY USB device and would flip the car phone (`modules.car_phone`, USB
> tethering over adb) into accessory mode. The script fails loudly when the
> pattern is not found. `BCM_AA_USB=1` keeps upstream USB support. Changing it
> needs a rebuild: `sudo BCM_AA_USB=0 bash config/scripts/install-openauto.sh --force`.
> Details (Polish): `docs/WDROZENIE_TESTOWE.md` §5.6–5.7.

### 11.5 Verify

```bash
ls -la /usr/local/bin/autoapp
# Should show the binary (~5MB)

# Restart BCM to detect autoapp
sudo systemctl restart bcm-ignition-watcher
sudo journalctl -u bcm-headunit --no-pager | grep -i openauto
# Should show: "OpenAuto found: /usr/local/bin/autoapp"
```

### 11.6 Phone setup

1. Install **Android Auto** from Play Store
2. Enable **Developer options → USB debugging**
3. Connect phone via USB
4. Accept "Allow USB debugging" on phone
5. Select "Android Auto" mode
6. AA appears on BCM screen A2

For wireless: complete WiFi AP setup (§10) first.

---

## 12. Arduino Wiring Reference

All vehicle I/O through USB Arduinos — no GPIO on the x86 board.

### 12.1 Arduino #1 — Input (Pro Micro, 115200 baud)

```
Analog:  A0 ← SWC pod 1     A1 ← LDR     A6 ← SWC pod 2

Digital (PC817 optoisolators, active-low):
  D2 ← Ignition    D3 ← Handbrake
  D4 ← Door FL     D5 ← Door FR
  D6 ← Door RL     D7 ← Door RR
  D8 ← Bonnet      D9 ← Trunk
  D10 ← Rain sensor

DS18B20:  D14 ← External temperature
HC-SR04:  D15 → TRIG (shared)
          D16 ← ECHO FL   A2 ← ECHO FR
          A3 ← ECHO RL    A7 ← ECHO RR
```

### 12.2 Arduino #2 — Output (Nano, 9600 baud JSON)

```
Relay module (10-ch):
  D2 → Lock     D3 → Unlock    D4 → Trunk
  D5 → Win up   D6 → Win down  D7 → Headlights
  D8 → L blink  D9 → R blink   D10 → Wipers
  D11 → Horn

RF input:  D12 ← RXB6 433MHz receiver
```

### 12.3 Serial protocol

| Message | Example | Event bus topic |
|---------|---------|-----------------|
| `DOOR:keys` | `DOOR:FL=1,FR=0,...` | `vehicle.doors` |
| `HBRAKE:X` | `HBRAKE:1` | `vehicle.handbrake` |
| `IGN:X` | `IGN:1` | `vehicle.ignition_raw` |
| `RAIN:X` | `RAIN:1` | `vehicle.rain` |
| `TEMP:XX.X` | `TEMP:23.5` | `vehicle.ext_temp_raw` |
| `PARK:keys` | `PARK:FL=45,...` | `vehicle.parking_raw` |
| `LIGHT:XXX` | `LIGHT:512` | `arduino.light_level` |
| JSON ← | `{"cmd":"backlight","display":"large","brightness":80}` | display PWM duty 80% |
| JSON ← | `{"cmd":"learn_window","slot":"FL_DOWN"}` | arm next-RF-code capture |
| JSON ← | `{"cmd":"learn_ble"}` | scan for BLE tag, store strongest RSSI |
| JSON → | `{"event":"window","slot":"FL_DOWN"}` | window remote pressed |
| JSON → | `{"event":"trunk","rssi":-52}` | BLE-confirmed trunk press |

---

## 13. Verification Checklist

```
[ ] BCM Flask running: curl http://localhost:5002 returns HTML
[ ] Main display shows BCM dashboard (DP-1)
[ ] Small display shows status dashboard (DP-2)
[ ] Displays are separate (not merged/spanning)
[ ] Touch accurate on main display only
[ ] UI is 10% larger on 7" (or native on 10")
[ ] Splash video plays on cold boot (both screens)
[ ] Splash stops when dashboard appears
[ ] Power button → suspend to S3
[ ] Power button again → wake ~3s, dashboard appears
[ ] Audio plays through USB DAC / speakers; amp goes silent (0 V on its USB relay port) in S3
[ ] WiFi AP visible on phone (ALFA_AA)
[ ] Android Auto connects (if compiled)
[ ] No kernel messages during boot (black → splash → dashboard)
```

---

## 14. Clean Reset (if things are broken)

If you have config conflicts from multiple setup attempts, the easiest
path is the all-in-one script — it cleans everything and reinstalls:

```bash
cd /opt/bcm && git pull
sudo bash config/scripts/setup-x86.sh
```

Or for cleanup only (then follow §4 → §10 manually):

```bash
sudo bash config/scripts/cleanup-x86.sh
```

The cleanup removes:
- All BCM systemd services
- ~/.xinitrc, ~/.bash_profile
- Autologin override
- hostapd, dnsmasq, NetworkManager WiFi configs
- acpid power button override
- Chromium policy
- X11 wrapper config
- Python venv (rebuilt in §5)

---

## 15. Troubleshooting

**Splash not playing:**
```bash
# Check file exists
ls -la /opt/bcm/assets/splash/main.mp4
# Check service status
sudo journalctl -u bcm-splash-main --no-pager -n 20
# Test manually (stop X first):
sudo chvt 2 && sudo pkill Xorg
sudo mpv --fs --vo=drm --hwdec=auto /opt/bcm/assets/splash/main.mp4
# If DRM busy: X is still running. Kill it first.
```

**Displays merged (both sites on one screen):**
```bash
# Check both displays are detected
DISPLAY=:0 xrandr
# Should show two connected outputs (DP-1, DP-2) with separate resolutions
# If only one: check DP-to-HDMI adapter and cable on second display
# If both connected but merged: check ~/.xinitrc has correct xrandr --pos settings
```

**Touch offset:**
```bash
DISPLAY=:0 xinput list   # find touchscreen name
DISPLAY=:0 xinput map-to-output "YourTouchDevice" DP-1
```

**DRM connector names wrong:**
```bash
for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done
# Update ~/.xinitrc and splash service overrides to match
```

**BCM not auto-starting:**
```bash
sudo journalctl -u bcm-ignition-watcher --no-pager -n 20
sudo journalctl -u bcm-headunit --no-pager -n 20
```

**venv broken (pip not found):**
```bash
rm -rf /opt/bcm/.venv
python3 -m venv /opt/bcm/.venv
source /opt/bcm/.venv/bin/activate
pip install -r requirements.txt -r requirements-x86.txt
```

**AA compile: FIPS_mode_set error:**
```bash
sed -i 's/FIPS_mode_set(0);/\/\/removed/' src/Transport/SSLWrapper.cpp
```

**AA compile: RtAudioError (Debian 13):**
```bash
sed -i 's/catch(const RtAudioError& e)/catch(const std::exception\& e)/g' \
    openauto/Projection/RtAudioOutput.cpp
```

**AA compile: missing h264bitstream:**
```bash
cd /tmp/h264bitstream
gcc -c -fPIC h264_stream.c h264_sei.c -I.
ar rcs libh264bitstream.a h264_stream.o h264_sei.o
sudo cp libh264bitstream.a /usr/local/lib/ && sudo cp *.h /usr/local/include/
```

**WiFi AP: phone sees but can't connect:**
- Try different channels: 36, 44, 149, 153
- Ensure `country_code=PL` is set
- Check dnsmasq is running: `sudo systemctl status dnsmasq`
- Check IP assigned: `sudo journalctl -u dnsmasq --no-pager -n 10`

**Suspend not working:**
```bash
cat /sys/power/state   # must list "mem"
# If not: BIOS → enable S3 (not S0ix/Modern Standby)
```

**No sound:**
```bash
wpctl status
wpctl set-default <sink-id>
speaker-test -t sine -l 1
```
