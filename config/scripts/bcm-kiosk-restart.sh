#!/bin/bash
# BCM — "Restart kiosku" from the screen: BCM and then the whole X session.
#
# Started as root by POST /api/kiosk/restart (src/dashboard/web_viewer.py)
# through systemd-run, i.e. in its own unit: as a child of bcm-headunit it
# would be killed together with the BCM it restarts.
#
# Killing only Chromium is not a restart: ~/.xinitrc starts it once and then
# waits for the small-display watcher too, which never ends. The session
# stays up with an empty screen. Ending xinit ends the session (X, Chromium,
# watcher); getty@tty1 logs in again and ~/.bash_profile runs startx, the
# same way as at boot. This works with every ~/.xinitrc already installed.
#
# --screen-only: leave BCM running, only bring the screen back
# (src/power/kiosk_watchdog.py, when the browser has died).

# Blocks until the old BCM is gone (TimeoutStopSec=45), so the new
# ~/.xinitrc cannot mistake the old, closing server for the new one.
# BCM's own children (Android Auto, EQ, Wi-Fi AP) go and come back with it.
if [ "${1:-}" != "--screen-only" ]; then
    systemctl restart bcm-headunit.service \
        || echo "WARNING: bcm-headunit restart failed (see: systemctl status bcm-headunit)"
fi

# Only end the session if something brings it back. On a machine without
# the kiosk autologin the page reloads itself once the new BCM answers.
if systemctl show -p ExecStart --value getty@tty1.service 2>/dev/null \
        | grep -q -- '--autologin'; then
    if pkill -TERM -x xinit; then
        echo "Kiosk X session ended — getty@tty1 starts a new one"
    else
        echo "WARNING: no xinit process — restarting getty@tty1 to get the kiosk back"
        systemctl restart getty@tty1.service
    fi
else
    echo "No autologin on tty1 — X session left alone"
fi
