#!/bin/bash
# BCM power button handler — toggle between running and suspended.
# Installed to /usr/local/bin/ and triggered by acpid on power button press.
#
# When BCM is running: stop it, then suspend to S3.
# Wake-source teardown (LTE unbind, USB/serio/HDA wakeup off) is handled
# by /lib/systemd/system-sleep/bcm-sleep so it runs no matter how suspend
# is triggered. Resume restart is handled by the same hook.

if systemctl is-active --quiet bcm-headunit.service; then
    # One clear journal line, so a stop+suspend (and the "Restart BCM:
    # post-resume" that follows on wake) is never mistaken for a crash.
    logger -p daemon.warning -t bcm-power "Stop BCM: power button / long PLAY - stopping bcm-headunit and suspending (S3)"
    systemctl stop bcm-headunit.service
    sleep 1
fi

systemctl suspend
