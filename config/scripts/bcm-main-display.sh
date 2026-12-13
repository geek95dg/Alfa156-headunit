#!/bin/sh
# BCM — main screen mode for the kiosk (sourced by ~/.xinitrc).
#
# One file for the generated ~/.xinitrc (setup-x86.sh) and the template
# config/scripts/xinitrc-x86-dual, so a `git pull` updates this logic
# without re-running setup. It is SOURCED (". bcm-main-display.sh"), not
# run: it defines bcm_main_display(), which sets MAIN_W / MAIN_H for the
# Chromium window and writes them for BCM.
#
# The same code must work on the 7" 1024x600 panel the car has today and
# on the 10.1" 1540x720 one it gets later — so NOTHING is forced by
# default: the panel's preferred (EDID) mode wins, whatever it is.
#
# Inputs (set in ~/.xinitrc before calling bcm_main_display):
#   MAIN_OUTPUT          xrandr name of the main panel (e.g. HDMI-2)
#   MAIN_W, MAIN_H       force this mode (a cvt modeline is added when the
#                        EDID lacks it), e.g. MAIN_W=1540 MAIN_H=720.
#                        Empty (default) = the panel's preferred mode.
#   BCM_DISPLAY_PROFILE  auto (default) | 7 | 10 — only for a panel with
#                        NO EDID (the kernel then offers 1024x768) or no
#                        usable mode at all: 10 forces the 1540x720 cvt
#                        mode, 7 the 1024x600 one; auto keeps the mode
#                        (no mode: the EDID mode from /sys/class/drm, else
#                        1024x600). On auto, display.profile from
#                        $BCM_DIR/config/local.yaml (Settings → Ekran) is
#                        used the same way. Never over a panel with EDID.
#   BCM_DISPLAY_STATE    where the result is written
#                        (default /tmp/bcm-display.env)
#   BCM_DRM_ROOT         /sys/class/drm (tests point it elsewhere)
#
# Output: MAIN_W / MAIN_H = the geometry actually running, and the state
# file (MAIN_OUTPUT=, MAIN_W=, MAIN_H=, SOURCE=xrandr|forced|edid|fallback,
# PROFILE=) that src/core/display_profile.py reads. BCM works without the
# file too (it then asks the kiosk window and /sys/class/drm).

# xrandr name → DRM connector name (HDMI-2 → HDMI-A-2), as setup-x86.sh.
bcm_drm_name() {
    case "$1" in
        HDMI-[0-9]*) echo "HDMI-A-${1#HDMI-}" ;;
        *) echo "$1" ;;
    esac
}

# Add a cvt mode "<w>x<h>" to MAIN_OUTPUT (if missing) and switch to it.
bcm_force_mode() {
    _w="$1"; _h="$2"
    MODE_NAME="${_w}x${_h}"
    if ! xrandr | sed -n "/^${MAIN_OUTPUT} /,/^[^ ]/p" | grep -q "^ *${MODE_NAME}[ _]"; then
        # cvt rounds the width DOWN to a multiple of 8 (1540 -> 1536), which
        # would leave a 1536x720 mode on a 1540x720 panel. So cvt gets the
        # next multiple of 8 (1544) and the exact width goes back into the
        # modeline's hdisplay field (2nd number) — the same trick the X
        # server uses for 1366x768. Same clock and totals; the 4 spare
        # pixels just widen the front porch. A multiple of 8 is unchanged.
        CVT_W=$(( (_w + 7) / 8 * 8 ))
        MODELINE=$(cvt "$CVT_W" "$_h" 60 2>/dev/null | sed -n 's/^Modeline "[^"]*" *//p' \
            | awk -v w="$_w" 'NF >= 9 { $2 = w; print }')
        if [ -n "$MODELINE" ]; then
            # The modeline is a list of numbers and flags: split on purpose.
            # shellcheck disable=SC2086
            xrandr --newmode "$MODE_NAME" $MODELINE 2>/dev/null || true
            xrandr --addmode "$MAIN_OUTPUT" "$MODE_NAME" 2>/dev/null || true
        fi
    fi
    xrandr --output "$MAIN_OUTPUT" --primary --mode "$MODE_NAME" --pos 0x0 || true
}

# The geometry running on MAIN_OUTPUT, from "HDMI-2 connected primary
# 1024x600+0+0 ..." → "1024 600"; nothing when it has none.
bcm_read_geometry() {
    _geom=$(xrandr | grep "^${MAIN_OUTPUT} connected" \
        | grep -oE '[0-9]+x[0-9]+\+[0-9]+\+[0-9]+' | head -1)
    [ -n "$_geom" ] || return 0
    _gw=${_geom%%x*}
    _gh=${_geom#*x}
    _gh=${_gh%%+*}
    echo "$_gw $_gh"
}

# Preferred (EDID) mode of MAIN_OUTPUT's DRM connector → "1024 600".
bcm_edid_mode() {
    _drm=$(bcm_drm_name "$MAIN_OUTPUT")
    for _dir in "${BCM_DRM_ROOT:-/sys/class/drm}"/card*-"$_drm"; do
        [ -r "$_dir/modes" ] || continue
        _mode=$(head -1 "$_dir/modes" 2>/dev/null)
        case "$_mode" in
            [0-9]*x[0-9]*)
                _mw=${_mode%%x*}
                _mh=${_mode#*x}
                _mh=${_mh%%[!0-9]*}
                echo "$_mw $_mh"
                return 0 ;;
        esac
    done
    return 0
}

# Write the state file for BCM (atomic: temp file + mv).
bcm_write_display_state() {
    _state="${BCM_DISPLAY_STATE:-/tmp/bcm-display.env}"
    _tmp="${_state}.$$"
    if { echo "MAIN_OUTPUT=$MAIN_OUTPUT"
         echo "MAIN_W=$MAIN_W"
         echo "MAIN_H=$MAIN_H"
         echo "SOURCE=$1"
         echo "PROFILE=${BCM_DISPLAY_PROFILE:-auto}"
         # Lets BCM tell "this boot" without the wall clock (timesync).
         echo "BOOT_ID=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)"; } > "$_tmp" 2>/dev/null; then
        chmod 0644 "$_tmp" 2>/dev/null || true
        mv -f "$_tmp" "$_state" 2>/dev/null || rm -f "$_tmp"
    fi
}

# xinput id of a touchscreen when TOUCH_DEVICE is not found (the 10.1"
# panel's touch controller has another name than the 7" "QDtech MPI5001"):
#   1. the first slave POINTER whose properties say "touchscreen": evdev's
#      "Abs MT Position X" or libinput's "Calibration Matrix" (only
#      touchscreens / tablets have it), and NOT libinput "Tapping Enabled"
#      (a touchpad) — this does not depend on the name at all;
#   2. else the first slave pointer whose name contains "touch" (not a
#      touchpad).
# Prints nothing when there is none.
bcm_find_touch() {
    _ids=$(xinput list 2>/dev/null | grep -i 'slave  *pointer' | grep -vi 'touchpad' \
        | grep -vi 'virtual core' | sed -n 's/.*id=\([0-9][0-9]*\).*/\1/p')
    for _id in $_ids; do
        _props=$(xinput list-props "$_id" 2>/dev/null)
        case "$_props" in
            *"Tapping Enabled"*) continue ;;
        esac
        case "$_props" in
            *"Abs MT Position X"*|*"libinput Calibration Matrix"*)
                echo "$_id"
                return 0 ;;
        esac
    done
    xinput list 2>/dev/null | grep -i 'touch' | grep -vi 'touchpad' \
        | grep -i 'slave  *pointer' | sed -n 's/.*id=\([0-9][0-9]*\).*/\1/p' | head -1
    return 0
}

# True when MAIN_OUTPUT's DRM connector has an EDID file that is EMPTY (a
# panel without / with an unreadable EDID). The kernel then still offers its
# no-EDID modes (1024x768 & co.), so `xrandr --auto` "works" but with a size
# that is not the panel's. sysfs reports size 0 for every edid file, so the
# bytes are counted. False when there is no such file (unknown).
bcm_no_edid() {
    _drm=$(bcm_drm_name "$MAIN_OUTPUT")
    for _dir in "${BCM_DRM_ROOT:-/sys/class/drm}"/card*-"$_drm"; do
        [ -r "$_dir/edid" ] || continue
        _n=$(head -c 16 "$_dir/edid" 2>/dev/null | wc -c)
        [ "${_n:-0}" -gt 0 ] && return 1
        return 0
    done
    return 1
}

# display.profile from the owner's config/local.yaml (Settings → Ekran),
# normalised to 7 / 10, else nothing. Only the top-level "display:" block's
# "  profile:" line is read.
bcm_config_profile() {
    _f="${BCM_LOCAL_CONFIG:-${BCM_DIR:-/opt/bcm}/config/local.yaml}"
    [ -r "$_f" ] || return 0
    _v=$(awk '/^[^ #]/ { d = ($0 ~ /^display:/) }
              d && /^  profile:/ { v = $2; gsub(/["\047 ]/, "", v); print v; exit }' "$_f")
    case "$_v" in
        7|7in|main_7) echo 7 ;;
        10|10.1|10,1|101|main_10) echo 10 ;;
    esac
    return 0
}

# The profile for a panel without a usable EDID: BCM_DISPLAY_PROFILE in
# ~/.xinitrc when it is 7 / 10, else display.profile from local.yaml, else
# auto.
bcm_effective_profile() {
    case "${BCM_DISPLAY_PROFILE:-auto}" in
        7|10) echo "$BCM_DISPLAY_PROFILE"; return 0 ;;
    esac
    _p=$(bcm_config_profile)
    echo "${_p:-auto}"
}

bcm_main_display() {
    _forced_w="$MAIN_W"; _forced_h="$MAIN_H"
    _source=xrandr

    # 1. Let the panel switch to its preferred (EDID) mode FIRST and only
    #    then read the geometry: 1024x600 on the 7" panel, 1540x720 on the
    #    10.1" one. Reading before `--auto` saw whatever mode the output had
    #    at X start (or none).
    xrandr --output "$MAIN_OUTPUT" --primary --auto --pos 0x0

    # 2. A mode forced in ~/.xinitrc (MAIN_W/MAIN_H): only then.
    if [ -n "$_forced_w" ] && [ -n "$_forced_h" ]; then
        bcm_force_mode "$_forced_w" "$_forced_h"
        _source=forced
    fi

    # 3. The geometry actually running.
    _got=$(bcm_read_geometry)
    _prof=$(bcm_effective_profile)

    # 4. A panel WITHOUT an EDID gets the kernel's guess (1024x768): a
    #    profile chosen in ~/.xinitrc or in Settings → Ekran (7 / 10) sets
    #    its real mode. Never over a mode forced with MAIN_W/MAIN_H, never
    #    on auto, never when the EDID is there.
    if [ -z "$_forced_w" ] && [ -n "$_got" ] && bcm_no_edid; then
        case "$_prof" in
            10) bcm_force_mode 1540 720; _source=forced ;;
            7) bcm_force_mode 1024 600; _source=forced ;;
        esac
        _now=$(bcm_read_geometry)
        [ -n "$_now" ] && _got="$_now"
    fi

    # 5. No usable mode at all (output off, nothing reported): only now the
    #    profile matters. 10 → the 10.1" panel's 1540x720 via cvt;
    #    7 → 1024x600 via cvt; auto → the EDID mode from /sys, else 1024x600.
    if [ -z "$_got" ]; then
        case "$_prof" in
            10)
                bcm_force_mode 1540 720
                _got=$(bcm_read_geometry)
                [ -n "$_got" ] || _got="1540 720"
                _source=forced ;;
            7)
                bcm_force_mode 1024 600
                _got=$(bcm_read_geometry)
                [ -n "$_got" ] || _got="1024 600"
                _source=fallback ;;
            *)
                _got=$(bcm_edid_mode)
                _source=edid
                if [ -z "$_got" ]; then
                    _got="1024 600"
                    _source=fallback
                fi ;;
        esac
    fi

    MAIN_W=${_got% *}
    MAIN_H=${_got#* }
    bcm_write_display_state "$_source"
}
