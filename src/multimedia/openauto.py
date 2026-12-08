"""OpenAuto launcher and control interface.

Manages the open-source OpenAuto (openDsh) process for Android Auto.
On x86 headless: runs with QT_QPA_PLATFORM=offscreen, BT+TCP wireless AA.
On OPi: full-screen on HDMI-2 (the panel size) with EGL/SDL2 rendering.

Entry point: start_multimedia() is called from main.py.
"""

import os
import re
import signal
import subprocess
import threading
import time
from typing import Any, Optional

from src.core.event_bus import EventBus
from src.core.fsutil import atomic_write_text, cleanup_stale_tmp
from src.core.logger import get_logger
from src.multimedia.bluetooth import BluetoothManager

log = get_logger("multimedia.openauto")

# OpenAuto binary paths (common install locations)
OPENAUTO_PATHS = [
    "/usr/local/bin/autoapp",
    "/opt/openauto/bin/autoapp",
    "/usr/bin/autoapp",
]


def _find_openauto() -> Optional[str]:
    """Find OpenAuto binary."""
    for path in OPENAUTO_PATHS:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _parse_pids(text: str) -> list[int]:
    """PIDs from ``pgrep``/``fuser`` output, in order, without duplicates.

    fuser may suffix an access letter ("1234c"); anything else that is not
    a number is ignored rather than trusted.
    """
    pids: list[int] = []
    for token in (text or "").split():
        m = re.fullmatch(r"(\d+)[a-zA-Z]*", token)
        if m:
            pid = int(m.group(1))
            if pid not in pids:
                pids.append(pid)
    return pids


#: Panel size when the config has none (the 7" panel; bench config).
_AA_DEFAULT_PANEL = (1024, 600)
#: Upper bound for a panel dimension; anything larger is a config typo.
_AA_MAX_DIMENSION = 16384
#: ``multimedia.aa_fit`` values (see ``aa_geometry``).
AA_FIT_MODES = ("stretch", "crop")
#: Size of the video frame the phone sends, per aasdk resolution code.
AA_FRAME_SIZES = {1: (800, 480), 2: (1280, 720), 3: (1920, 1080), 4: (2560, 1440)}
#: [Video] ScreenDPI — what autoapp always used; higher = bigger AA UI.
AA_DEFAULT_DPI = 140
AA_DPI_MIN = 80
AA_DPI_MAX = 400


def _aa_panel_size(app_config: Any) -> tuple[int, int]:
    """The (width, height) of the panel area Android Auto is shown on.

    The AA screen is fullscreen — no AppBar at the top, NavBar floats over
    the canvas only when summoned by a swipe-up gesture (autohides) — so
    this is the whole dashboard viewport. Explicit
    ``display.multimedia.{width,height}`` win over ``display.dashboard``;
    without a config (or with junk in it) the 7" 1024x600 default applies.
    """
    def _dim(key: str, default: int) -> int:
        try:
            value = int(app_config.get(key, default)) if app_config else default
        except (TypeError, ValueError):
            return default
        return value if 0 < value <= _AA_MAX_DIMENSION else default

    dash_w = _dim("display.dashboard.width", _AA_DEFAULT_PANEL[0])
    dash_h = _dim("display.dashboard.height", _AA_DEFAULT_PANEL[1])
    return _dim("display.multimedia.width", dash_w), _dim("display.multimedia.height", dash_h)


def _aa_fit_requested(app_config: Any) -> str:
    """``multimedia.aa_fit`` as configured: 'stretch' or 'crop'."""
    value = str((app_config.get("multimedia.aa_fit", "") if app_config else "")
                or "").strip().lower()
    return value if value in AA_FIT_MODES else "stretch"


def _aa_fit(app_config: Any) -> str:
    """``multimedia.aa_fit`` in effect: 'stretch' (default, known good) or
    'crop'. Crop needs the kiosk to cut the bars off the Xvfb/MJPEG capture
    (x86 path); on the OPi autoapp draws straight to HDMI, so crop there
    would only show black bars — it falls back to stretch."""
    fit = _aa_fit_requested(app_config)
    if fit == "crop" and app_config and \
            str(app_config.get("system.platform", "x86") or "x86").strip().lower() == "opi":
        return "stretch"
    return fit


def _aa_int_setting(app_config: Any, key: str, default: int, low: int, high: int) -> int:
    """An integer setting in [low, high]; the default for anything else
    (missing, bool, text, out of range). Never raises."""
    value = app_config.get(key, default) if app_config else default
    if isinstance(value, bool):
        return default
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not isinstance(value, int) or not low <= value <= high:
        return default
    return value


#: ``multimedia.aa_resolution`` spellings → aasdk VideoResolution codes.
_RES_CODES = {"480p": 1, "480": 1, "720p": 2, "720": 2, "1080p": 3, "1080": 3}


def _aa_resolution_code(app_config: Any, panel_height: int,
                        warn: bool = False) -> int:
    """aasdk VideoResolution code (see the comment in
    ``_create_openauto_config``): 1080p only for panels with >= 1080 px of
    height, 720p otherwise; ``multimedia.aa_resolution`` pins it. ``warn``
    logs a value that is not understood (only the ini writer sets it — the
    geometry is also read for every touch event)."""
    code = 3 if panel_height >= 1080 else 2
    if app_config:
        wanted = str(app_config.get("multimedia.aa_resolution", "")
                     or "").strip().lower()
        if wanted:
            if wanted in _RES_CODES:
                code = _RES_CODES[wanted]
            elif wanted.isdigit() and int(wanted) in AA_FRAME_SIZES:
                # Only codes with a known frame size: 0 (no resolution in
                # aasdk) would leave the crop / touch / Xvfb math on a
                # 1280x720 guess while autoapp negotiates something else.
                code = int(wanted)
            elif warn:
                log.warning(
                    "multimedia.aa_resolution=%r not understood — keeping "
                    "auto choice (%d); use 480p, 720p or 1080p",
                    wanted, code)
    return code


def _aa_auto_margins(frame_w: int, frame_h: int,
                     panel_w: int, panel_h: int) -> tuple[int, int]:
    """Margins that give the phone a UI area with the panel's aspect ratio.

    The phone always sends a 16:9 frame (e.g. 1280x720 at 720p) and draws
    its UI inside ``frame - margins``, centred, with black bars in the
    margins. A wider panel needs a height margin, a narrower one a width
    margin. Rounded down to an even number so both bars are whole pixels.
    1520x720 at 720p: 720 - round(1280 * 720 / 1520) = 720 - 606 = 114.
    """
    if frame_w <= 0 or frame_h <= 0 or panel_w <= 0 or panel_h <= 0:
        return 0, 0
    panel_ar = panel_w / panel_h
    if panel_ar > frame_w / frame_h:
        margin_h = frame_h - round(frame_w / panel_ar)
        return 0, max(0, margin_h - margin_h % 2)
    margin_w = frame_w - round(frame_h * panel_ar)
    return max(0, margin_w - margin_w % 2), 0


def aa_geometry(app_config: Any) -> dict:
    """Everything about the AA picture size, from one place.

    * ``panel`` — the screen area AA is shown on (``_aa_panel_size``);
    * ``canvas`` — the Xvfb / autoapp window / MJPEG capture / touch
      injector size;
    * ``resolution`` — the aasdk code written to openauto.ini;
    * ``dpi``, ``margin`` — [Video] ScreenDPI / MarginWidth / MarginHeight;
    * ``crop`` — (left, top, width, height) fractions of the canvas the
      kiosk shows over the whole panel (A2, android_auto.js).

    ``multimedia.aa_fit``:

    * ``stretch`` (default — what ran in the car so far): canvas = panel,
      the 16:9 frame is scaled by autoapp to fill it (distorted on a panel
      that is not 16:9: ~19 % wider on 1520x720), the kiosk shows the whole
      canvas. ``aa_margin_width/height`` only add black bars.
    * ``crop``: canvas = the exact frame size (1280x720 at 720p), so autoapp
      draws it 1:1 whatever its own scaling policy; the margins come from
      the panel's aspect ratio (unless set explicitly) and the kiosk crops
      the black bars away and scales the rest to the panel — undistorted.
      Touch coordinates go through the same crop (android_auto.js).
    """
    panel_w, panel_h = _aa_panel_size(app_config)
    fit = _aa_fit(app_config)
    code = _aa_resolution_code(app_config, panel_h)
    frame_w, frame_h = AA_FRAME_SIZES.get(code, AA_FRAME_SIZES[2])
    dpi = _aa_int_setting(app_config, "multimedia.aa_dpi", AA_DEFAULT_DPI,
                          AA_DPI_MIN, AA_DPI_MAX)
    margin_w = _aa_int_setting(app_config, "multimedia.aa_margin_width", 0,
                               0, frame_w // 2)
    margin_h = _aa_int_setting(app_config, "multimedia.aa_margin_height", 0,
                               0, frame_h // 2)
    crop = (0.0, 0.0, 1.0, 1.0)
    if fit == "crop":
        canvas = (frame_w, frame_h)
        if margin_w == 0 and margin_h == 0:
            margin_w, margin_h = _aa_auto_margins(frame_w, frame_h, panel_w, panel_h)
        crop = ((margin_w / 2) / frame_w, (margin_h / 2) / frame_h,
                (frame_w - margin_w) / frame_w, (frame_h - margin_h) / frame_h)
    else:
        canvas = (panel_w, panel_h)
    return {"fit": fit, "panel": (panel_w, panel_h), "canvas": canvas,
            "frame": (frame_w, frame_h), "resolution": code, "dpi": dpi,
            "margin": (margin_w, margin_h), "crop": crop}


def aa_view(app_config: Any) -> dict:
    """What the kiosk needs to draw A2: the fit mode and the crop as
    [left, top, width, height] fractions of the canvas (GET /api/config)."""
    geo = aa_geometry(app_config)
    return {"fit": geo["fit"], "crop": [round(v, 6) for v in geo["crop"]]}


def _aa_canvas_size(app_config: Any) -> tuple[int, int]:
    """Return the (width, height) that AA / Xvfb should use.

    One size drives the Xvfb screen, the autoapp window (xdotool), the
    x11grab MJPEG capture and the touch injector's pixel mapping, so 1 px
    of the capture == 1 px of autoapp's window. ``stretch``: the panel
    size; ``crop``: the AA frame size (see ``aa_geometry``).
    """
    return aa_geometry(app_config)["canvas"]


def _resolve_wifi_mac(app_config: Any) -> str:
    """Best-effort: return MAC of the WiFi AP interface (BSSID).

    autoapp's BT-bootstrap protocol embeds this BSSID in the
    WifiInfoResponse it sends the phone over RFCOMM; without it the
    phone can SEE the SSID but won't auto-join because it can't match
    the network identity announced over BT.

    Order of preference:
      1. ``wifi.bssid_runtime`` — set by wifi_ap.py after a P2P-GO
         comes up; the GO MAC differs from the parent iface MAC.
      2. The configured / autodetected WiFi iface's MAC.
    """
    if app_config:
        runtime = (app_config.get("wifi.bssid_runtime", "") or "").strip()
        if runtime:
            return runtime.upper()
    iface = ""
    if app_config:
        iface = (app_config.get("wifi.interface", "") or "").strip()
    if not iface:
        try:
            from src.multimedia.wifi_ap import _find_wifi_interface
            iface = _find_wifi_interface() or ""
        except Exception:
            iface = ""
    if not iface:
        return ""
    addr_path = f"/sys/class/net/{iface}/address"
    try:
        with open(addr_path) as f:
            mac = f.read().strip().upper()
            return mac if mac and mac != "00:00:00:00:00:00" else ""
    except OSError:
        return ""


def _resolve_bt_adapter_addr(app_config: Any) -> str:
    """Best-effort: return MAC of the preferred BT adapter.

    Mirrors BluetoothManager's adapter selection so openauto.ini's
    [Bluetooth] RemoteAdapterAddress points at the same controller
    BCM's own pairing agent claims. Without this, autoapp picks an
    arbitrary adapter (typically hci0) which may not be the carkit
    controller we configured the CoD on.
    """
    addr = ""
    if app_config:
        addr = (app_config.get("bluetooth.preferred_adapter", "") or "").strip()
    if not addr:
        try:
            from src.multimedia.bluetooth import _find_preferred_adapter
            addr = _find_preferred_adapter() or ""
        except Exception:
            addr = ""
    return addr.upper() if addr else ""


#: openDsh ``Audio.OutputBackendType`` (enum AudioOutputBackendType
#: { RTAUDIO, QT } in openauto/Configuration/AudioOutputBackendType.hpp).
_AUDIO_BACKENDS = {"rtaudio": 0, "qt": 1}

#: [Input] keys openDsh actually reads (Configuration::readButtonCodes): each
#: ``Input.<Name>`` is a bool (default false) that adds one aasdk ButtonCode to
#: the list the phone is told about and that InputDevice forwards. Written only
#: with ``multimedia.aa_input_buttons: true`` — see _create_openauto_config.
#: VoiceCommandButton (MICROPHONE_1) is handled separately.
_INPUT_BUTTON_KEYS = (
    "PlayButton", "PauseButton", "TogglePlayButton", "NextTrackButton",
    "PreviousTrackButton", "HomeButton", "PhoneButton", "CallEndButton",
    "LeftButton", "RightButton", "UpButton", "DownButton",
    "ScrollWheelButton", "BackButton", "EnterButton",
)

#: How long start() waits for the mic router's first audio.mic_state.
MIC_WAIT_TIMEOUT_S = 5.0

#: Node names we are willing to pass on as PULSE_SOURCE.
_SAFE_NODE_NAME = re.compile(r"^[A-Za-z0-9_.:+@-]{1,200}$")


def _audio_backend(app_config: Any) -> tuple[int, str]:
    """``multimedia.aa_audio_backend`` -> (OutputBackendType code, name).

    Code default ``rtaudio`` keeps the production behaviour (the key used to
    be absent, and absent means RtAudio in openDsh).
    """
    wanted = "rtaudio"
    if app_config:
        wanted = str(app_config.get("multimedia.aa_audio_backend", "rtaudio")
                     or "rtaudio").strip().lower()
    if wanted not in _AUDIO_BACKENDS:
        log.warning("multimedia.aa_audio_backend=%r not understood — using "
                    "rtaudio; valid: qt, rtaudio", wanted)
        wanted = "rtaudio"
    return _AUDIO_BACKENDS[wanted], wanted


def _input_buttons_enabled(app_config: Any) -> bool:
    """``multimedia.aa_input_buttons`` (code default False = production unchanged)."""
    if not app_config:
        return False
    return bool(app_config.get("multimedia.aa_input_buttons", False))


def _mic_available(app_config: Any, mic_state: Any = None) -> bool:
    """Is there a microphone for the AA voice button / VoiceCommandButton?

    The mic router's verdict wins (``audio.mic_state`` ``ok`` / ``none``).
    Before it has reported — router disabled, PipeWire not up, or ``error``
    — fall back to whether ``audio.mic_phone`` names a mic at all.
    """
    state = mic_state.get("state") if isinstance(mic_state, dict) else None
    if state == "ok":
        return True
    if state == "none":
        return False
    if not app_config:
        return False
    return bool(str(app_config.get("audio.mic_phone", "") or "").strip())


def _build_autoapp_env(app_config: Any, mic_source: str, base_env: Any, *,
                       uid: Optional[int] = None,
                       exists: Any = os.path.exists,
                       isdir: Any = os.path.isdir) -> dict[str, str]:
    """Audio / runtime environment for autoapp. No side effects.

    * ``PULSE_SERVER`` + ``PIPEWIRE_RUNTIME_DIR``: BCM runs as root, PipeWire
      in the autologin user's session (uid 1000) — point autoapp's Qt
      PulseAudio backend at that socket unless the environment already does.
    * ``PULSE_SINK`` from ``audio.aa_sink`` (empty = PipeWire default, i.e.
      bcm_eq_sink, which keeps AA under the dashboard's volume and EQ).
    * ``PULSE_SOURCE`` = the mic router's choice. Cosmetic: Qt opens
      ``QAudioDeviceInfo::defaultInputDevice()`` by name, so the real lever
      is the server's default source, which the router sets before AA starts.
    * ``XDG_RUNTIME_DIR`` for our own uid (Qt warns without it); the
      /tmp/runtime-root fallback is created by the caller.
    """
    env = dict(base_env)
    if uid is None:
        uid = os.getuid()
    if "PULSE_SERVER" not in env:
        for candidate in (1000, uid):
            sock = f"/run/user/{candidate}/pulse/native"
            if exists(sock):
                env["PULSE_SERVER"] = f"unix:{sock}"
                env["PIPEWIRE_RUNTIME_DIR"] = f"/run/user/{candidate}"
                break
    aa_sink = ""
    if app_config is not None:
        aa_sink = str(app_config.get("audio.aa_sink", "") or "").strip()
    if aa_sink:
        env["PULSE_SINK"] = aa_sink
    source = (mic_source or "").strip() if isinstance(mic_source, str) else ""
    if source and _SAFE_NODE_NAME.match(source):
        env["PULSE_SOURCE"] = source
    if "XDG_RUNTIME_DIR" not in env:
        runtime_dir = f"/run/user/{uid}"
        env["XDG_RUNTIME_DIR"] = runtime_dir if isdir(runtime_dir) else "/tmp/runtime-root"
    return env


def _create_openauto_config(project_dir: str, app_config: Any = None,
                            mic_available: Optional[bool] = None) -> dict[str, Any]:
    """Create openauto.ini in the project directory (autoapp's working dir).

    Regenerated on every start (see below). ``mic_available`` decides
    VoiceCommandButton; None = derive it from ``audio.mic_phone``.
    Returns what was written that matters at runtime:
    ``{"voice_button": bool, "audio_backend": "qt"|"rtaudio",
    "input_buttons": bool}``.
    """
    config_path = os.path.join(project_dir, "openauto.ini")
    # A power cut mid-write (AA starts around ignition-on and cranking)
    # orphans .openauto.ini.XXXX.tmp — which holds the PSK. Sweep old ones.
    cleanup_stale_tmp(project_dir, ".openauto.ini.")
    # Regenerate unconditionally — credentials change in Settings need
    # to propagate without user intervention, and the file is tiny so
    # the overhead is negligible. V5 marker stays in the header for
    # debug visibility ("which BCM wrote this?") but is no longer the
    # gate.
    VERSION_MARKER = "; BCM_CONFIG_V5"

    ssid = ""
    password = ""
    wifi_mac = ""
    bt_adapter = ""
    # Resolution, ScreenDPI and the margins come from aa_geometry(), the
    # same place that sizes Xvfb, the capture and the touch mapping. (The
    # canvas size also used to go into [Input] TouchscreenWidth/Height,
    # keys openDsh never read: the touch area is the autoapp window, sized
    # by _force_fullscreen_window.)
    if app_config:
        # Prefer runtime credentials when set by wifi_ap.py — Wi-Fi
        # Direct GOs broadcast a spec-mandated `DIRECT-XX` SSID and a
        # generated WPA2 passphrase that differ from the YAML values.
        ssid = (app_config.get("wifi.ssid_runtime", "")
                or app_config.get("wifi.ssid", ""))
        password = (app_config.get("wifi.password_runtime", "")
                    or app_config.get("wifi.password", ""))
        wifi_mac = _resolve_wifi_mac(app_config)
        bt_adapter = _resolve_bt_adapter_addr(app_config)

    # Resolution codes, from the authoritative aasdk enum
    # (/usr/local/include/aasdk_proto/VideoResolutionEnum.pb.h):
    #   0 = NONE, 1 = 480p, 2 = 720p, 3 = 1080p, 4 = 1440p
    #
    # This used to be documented — and implemented — as "0 = 480p, 1 = 720p,
    # 2 = 1080p, 3 = auto/stretch", which is off by one against the enum
    # autoapp actually reads. So BCM wrote Resolution=1 meaning 720p and
    # autoapp projected 480p, which is what its own Settings dialog showed and
    # how the fault was finally spotted. Every session in this log — including
    # the 94-minute and 36-minute clean ones — therefore ran at 480p.
    #
    # 720p is the sweet spot for in-vehicle screens — sharper than 480p once
    # scaled to the canvas, and the encode bandwidth fits well inside
    # Wi-Fi/USB even on older phones. Reserve 1080p for canvases that
    # genuinely have >=1080 px of vertical room; below that it is only
    # downscaled into the same pixels, costing CPU for no detail.
    #
    # ``multimedia.aa_resolution`` pins the choice: 480p / 720p / 1080p, or
    # the raw code. Leave it unset for the automatic rule above.
    #
    # This is NOT an AA fault knob. Every dropout in this project traced back
    # to the phone's "Unknown sources" gate, never to a resolution — and 480p
    # is what all of it, good and bad, actually ran on. Keep it as the
    # known-good fallback, not as the first thing to change when AA misbehaves.
    #
    # Note also that autoapp rewrites openauto.ini in its own schema at
    # runtime and BCM regenerates the file on every start(), so a change made
    # in autoapp's own Settings dialog survives only until the next AA
    # restart. This config key is where it sticks.
    # (_RES_CODES / _aa_resolution_code at the top of this module.)
    #
    # [Video] ScreenDPI (multimedia.aa_dpi, default 140 = what autoapp always
    # got) scales the phone's UI: a higher value = bigger buttons and text.
    # MarginWidth/MarginHeight (multimedia.aa_margin_width/height, default
    # 0) make the phone draw its UI inside the frame minus the margins; with
    # multimedia.aa_fit: crop they are computed from the panel's aspect
    # ratio (1520x720 at 720p → MarginHeight=114) — see aa_geometry().
    geometry = aa_geometry(app_config)
    if app_config:
        # Same rule as aa_geometry(); this call only logs a bad value once
        # per start instead of on every touch.
        _aa_resolution_code(app_config, geometry["panel"][1], warn=True)
        if _aa_fit_requested(app_config) != geometry["fit"]:
            log.warning("multimedia.aa_fit=crop needs the Xvfb capture (x86) "
                        "— using stretch on this platform")
    resolution_code = geometry["resolution"]
    margin_w, margin_h = geometry["margin"]
    screen_dpi = geometry["dpi"]

    # [Audio] OutputBackendType — the "AA voice hangs the audio and buzzes"
    # fault. In openDsh, RtAudioOutput's read callback does not zero-fill a
    # short read and its suspend() is an empty "//not needed". When the
    # assistant takes audio focus the phone simply stops feeding the media
    # channel, so the last 42-64 ms buffer keeps looping in the output
    # stream: the "freeze + buzz". QtAudioOutput::suspend() really suspends
    # the QAudioOutput. Code default stays rtaudio (= the key absent);
    # both shipped configs (bcm_config.yaml, bcm_config_test.yaml) select qt.
    backend_code, backend_name = _audio_backend(app_config)

    # [Input]: openDsh reads Input.EnableTouchscreen (default true) and one
    # bool per button (Input.PlayButton …, default false). The old
    # ButtonCodes.* / TouchscreenEnabled / TouchscreenWidth/Height keys are
    # not in its schema and were silently ignored — so no button was ever
    # enabled, and with aa_input_buttons off (code default) that stays so:
    # the phone is not told about a D-pad / rotary BCM never sends.
    # VoiceCommandButton (MICROPHONE_1, Qt::Key_M in InputDevice) only when
    # there is a microphone: without one the assistant can only hang, and the
    # voice button is refused upstream anyway (audio.voice_require_mic).
    if mic_available is None:
        mic_available = _mic_available(app_config)
    voice_button = bool(mic_available)
    input_buttons = _input_buttons_enabled(app_config)
    input_lines = "\n".join(
        ["EnableTouchscreen=true"]
        + ([f"{key}=true" for key in _INPUT_BUTTON_KEYS] if input_buttons else [])
        + [f"VoiceCommandButton={'true' if voice_button else 'false'}"]
    )

    config_content = f"""{VERSION_MARKER} — OpenAuto configuration for Alfa156 Headunit
[General]
HandednessOfTrafficType=0

[Video]
FPS=1
Resolution={resolution_code}
ScreenDPI={screen_dpi}
MarginWidth={margin_w}
MarginHeight={margin_h}

[Audio]
MusicAudioChannelEnabled=1
SpeechAudioChannelEnabled=1
MediaAudioDelay=0
OutputBackendType={backend_code}

[Bluetooth]
AdapterType=0
RemoteAdapterAddress={bt_adapter}

[Input]
{input_lines}

[WiFi]
SSID={ssid}
Password={password}
AdapterMAC={wifi_mac}
"""
    # Atomic, and 0600: [WiFi] Password is the Wi-Fi Direct PSK. autoapp
    # runs as the same user as BCM, so it can still read (and rewrite) it.
    atomic_write_text(config_path, config_content, mode=0o600)

    log.info("Created openauto config at %s (SSID=%s, WiFi MAC=%s, BT=%s, "
             "Resolution=%d %s, DPI=%d, margins=%dx%d, fit=%s, canvas=%dx%d, "
             "audio=%s, voice button=%s, AA buttons=%s)",
             config_path, ssid or "(empty)",
             wifi_mac or "(unresolved)", bt_adapter or "(default)",
             resolution_code,
             {1: "480p", 2: "720p", 3: "1080p", 4: "1440p"}.get(
                 resolution_code, "?"),
             geometry["dpi"], margin_w, margin_h, geometry["fit"],
             geometry["canvas"][0], geometry["canvas"][1],
             backend_name, "on" if voice_button else "off",
             "on" if input_buttons else "off")
    return {"voice_button": voice_button, "audio_backend": backend_name,
            "input_buttons": input_buttons}


class OpenAutoController:
    """Manages OpenAuto process lifecycle.

    Launches autoapp (openDsh) and monitors its status.
    On headless x86, runs with QT_QPA_PLATFORM=offscreen.
    The btservice inside autoapp handles AA wireless BT bootstrapping.
    """

    XVFB_DISPLAY = ":99"

    def __init__(self, config: Any, event_bus: EventBus,
                 mic_wait_timeout: float = MIC_WAIT_TIMEOUT_S):
        self._config = config
        self._event_bus = event_bus
        # The mic router's first verdict (see _wait_for_mic_state). Set from
        # the audio.mic_state subscription; the timeout is a test seam.
        self._mic_wait_timeout = max(0.0, float(mic_wait_timeout))
        self._mic_state_seen = threading.Event()
        # Set after the first wait ran out: a router that never reported
        # (failed to start, PipeWire never came up) must not cost every later
        # start()/auto-restart another 5 s.
        self._mic_wait_gave_up = False
        # What the RUNNING autoapp was started with (set by start() just
        # before Popen, not by credential-only ini rewrites): web_viewer falls
        # back from the M key to the tap when VoiceCommandButton is off.
        self.voice_button_enabled = False
        self._platform = config.get("system.platform", "x86")
        self._binary = _find_openauto()
        self._process: Optional[subprocess.Popen] = None
        self._xvfb_process: Optional[subprocess.Popen] = None
        self._wm_process: Optional[subprocess.Popen] = None
        self._running = False
        self._monitor_thread: Optional[threading.Thread] = None
        self._log_thread: Optional[threading.Thread] = None

        # Connection watchdog settings & state
        self._auto_restart_enabled = bool(
            config.get("multimedia.aa_auto_restart", True)) if config else True
        self._connection_timeout = int(
            config.get("multimedia.aa_connection_timeout", 90)) if config else 90
        self._max_connection_restarts = 3
        self._connection_restart_count = 0
        self._last_start_or_trigger_time = 0.0
        self._device_connected = threading.Event()
        self._connection_watchdog_thread: Optional[threading.Thread] = None
        self._connection_exhausted = False

        # restart() takes ~10 s (stop, kill stale, BT power cycle, start). A
        # second tap on "Restart AA" — or the HTTP endpoint and the event-bus
        # request racing each other — used to run a second restart() in
        # parallel: two stop()/start() sequences interleaved, two Xvfb/autoapp
        # launches fighting over :99 and port 5000. Only one may run; the
        # others return False at once (non-blocking acquire). The connection
        # watchdog's stop/start takes the same lock.
        self._restart_lock = threading.Lock()

        self._project_dir = os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))

        self._event_bus.subscribe("audio.mic_state", self._on_mic_state)

        if self._binary:
            log.info("OpenAuto found: %s", self._binary)
            # Create config in project root (autoapp reads from cwd). No
            # autoapp runs yet, so voice_button_enabled is left alone.
            self._write_ini(record_running=False)
        else:
            # This is THE reason Android Auto does not come up on a fresh
            # install: autoapp is not part of setup-x86.sh, it has to be built
            # from source. It used to be logged at info level next to a dozen
            # other lines and the module still reported itself as started, so
            # it read like everything was fine.
            log.error(
                "Android Auto WILL NOT WORK: autoapp binary not found in %s. "
                "It is not installed by setup-x86.sh — build it with "
                "`sudo bash config/scripts/install-openauto.sh` (see "
                "docs/X86_PLATFORM_SETUP.md §11).",
                ", ".join(OPENAUTO_PATHS),
            )

        # Subscribe to lifecycle events
        self._event_bus.subscribe("power.shutting_down", self._on_shutdown)

        # Wi-Fi Direct GOs invent their own SSID and passphrase at group
        # creation time, so the values that matter are only known once the AP
        # is actually up. Nothing listened for them before, which meant
        # openauto.ini kept whatever was in the YAML — and the YAML held a
        # stale DIRECT-xx/password pair from some earlier run. The phone was
        # handed credentials for a network that no longer existed.
        self._event_bus.subscribe("wifi.ap_credentials", self._on_ap_credentials)

        # Bluetooth events & remote commands
        self._event_bus.subscribe("bt.connected", self._on_bt_connected)
        self._event_bus.subscribe("bt.disconnected", self._on_bt_disconnected)
        self._event_bus.subscribe("multimedia.restart_request", self._on_restart_request)
        self._event_bus.subscribe("multimedia.set_auto_restart", self._on_set_auto_restart)

    def _on_bt_connected(self, topic: str, value: Any, timestamp: float) -> None:
        """When phone connects via Bluetooth, re-arm the connection watchdog."""
        if value and self._running and not self._device_connected.is_set():
            log.info("[AA-Watchdog] Phone connected to BT — arming AA connection timer (%ds)",
                     self._connection_timeout)
            self._last_start_or_trigger_time = time.time()
            self._connection_restart_count = 0
            self._connection_exhausted = False

    def _on_bt_disconnected(self, topic: str, value: Any, timestamp: float) -> None:
        """Phone disconnected from BT."""
        if self._device_connected.is_set():
            log.info("[AA-Watchdog] Phone disconnected from BT — clearing connected state")
            self._device_connected.clear()
            self._last_start_or_trigger_time = time.time()
            self._event_bus.publish("multimedia.openauto_status", "running")

    def _on_restart_request(self, topic: str, value: Any, timestamp: float) -> None:
        if value:
            threading.Thread(target=self.restart, daemon=True, name="aa-bus-restart").start()

    def _on_set_auto_restart(self, topic: str, value: Any, timestamp: float) -> None:
        self.auto_restart_enabled = bool(value)

    # ── microphone (src/audio/mic_router.py) ─────────────────────────────

    def _on_mic_state(self, topic: str, value: Any, timestamp: float) -> None:
        self._mic_state_seen.set()

    def _last(self, topic: str) -> Any:
        last = self._event_bus.get_last(topic) if self._event_bus else None
        return last[0] if last else None

    def _mic_router_enabled(self) -> bool:
        """audio.mic_router on AND the audio module (which runs it) enabled."""
        if not self._config or not bool(self._config.get("audio.mic_router", False)):
            return False
        try:
            from src.core import modules_catalog
            return bool(modules_catalog.is_enabled(self._config, "audio"))
        except Exception:
            return True

    def mic_wait_pending(self) -> bool:
        """Would start() block waiting for the mic router right now?"""
        return (self._mic_router_enabled() and not self._mic_wait_gave_up
                and self._last("audio.mic_state") is None)

    def _wait_for_mic_state(self) -> bool:
        """Wait (bounded) for the mic router's first ``audio.mic_state``.

        autoapp opens QAudioDeviceInfo::defaultInputDevice() once per AA
        session, so the default source must be right BEFORE the session
        starts. Never waits when the router is disabled (production), and
        waits at most ONCE per process: after a timeout later starts go
        ahead at once. Returns True when a state is known.
        """
        if not self._mic_router_enabled():
            return False
        if self._last("audio.mic_state") is not None:
            return True
        if self._mic_wait_gave_up:
            return False
        log.info("Waiting up to %.0f s for the mic router before starting AA",
                 self._mic_wait_timeout)
        if self._mic_state_seen.wait(self._mic_wait_timeout):
            return True
        self._mic_wait_gave_up = True
        log.warning("Mic router has not reported within %.0f s — starting AA "
                    "with whatever the default source is (not waiting again)",
                    self._mic_wait_timeout)
        return False

    def _mic_available(self) -> bool:
        return _mic_available(self._config, self._last("audio.mic_state"))

    def _write_ini(self, record_running: bool) -> None:
        """(Re)write openauto.ini.

        ``record_running``: True only from start(), right before autoapp is
        launched with this file — then ``voice_button_enabled`` describes the
        process about to run. A credential refresh (_on_ap_credentials)
        rewrites the file under a RUNNING autoapp that will not re-read it,
        so it must not flip the flag: the M key would then go to an autoapp
        that filters MICROPHONE_1 out, and the tap fallback would never run.
        """
        written = _create_openauto_config(self._project_dir, app_config=self._config,
                                          mic_available=self._mic_available())
        if record_running:
            self.voice_button_enabled = bool((written or {}).get("voice_button"))

    def _on_ap_credentials(self, topic: str, value: Any, timestamp: float) -> None:
        """Regenerate openauto.ini when the AP publishes its real credentials."""
        if not self._binary:
            return
        try:
            self._write_ini(record_running=False)
            ssid = ""
            if isinstance(value, dict):
                ssid = value.get("ssid", "")
            log.info("openauto.ini refreshed with live AP credentials (ssid=%s)",
                     ssid or "?")
        except OSError as e:
            log.error("Could not refresh openauto.ini: %s", e)

    @property
    def available(self) -> bool:
        return self._binary is not None

    @property
    def running(self) -> bool:
        return self._running and self._process is not None and self._process.poll() is None

    @property
    def restart_in_progress(self) -> bool:
        """True while a restart() is running (the web UI reports it)."""
        return self._restart_lock.locked()

    @property
    def auto_restart_enabled(self) -> bool:
        return self._auto_restart_enabled

    @auto_restart_enabled.setter
    def auto_restart_enabled(self, value: bool) -> None:
        val = bool(value)
        self._auto_restart_enabled = val
        if self._config:
            self._config.set("multimedia.aa_auto_restart", val)
            try:
                self._config.save()
            except Exception:
                pass
        self._event_bus.publish("multimedia.aa_auto_restart", val)
        log.info("[AA] Auto-restart toggled to %s", val)
        if val and self._running and not self._device_connected.is_set():
            self._last_start_or_trigger_time = time.time()
            self._connection_restart_count = 0
            self._connection_exhausted = False
            if self._connection_watchdog_thread is None or not self._connection_watchdog_thread.is_alive():
                self._connection_watchdog_thread = threading.Thread(
                    target=self._connection_watchdog, daemon=True,
                    name="aa-connection-watchdog",
                )
                self._connection_watchdog_thread.start()

    def start(self) -> bool:
        """Launch OpenAuto.

        Returns:
            True if launched successfully.
        """
        # Guard on a live process, NOT on self._running. The watchdog's whole
        # job is to call start() after autoapp died, and it has no way to clear
        # _running first — the flag doubles as "we want AA up", and clearing it
        # would be indistinguishable from stop(). So every crash restart hit
        # this check, logged "OpenAuto already running", returned False, and
        # then the watchdog thread returned too: no process, no watchdog, and
        # AA dead until BCM itself was restarted. Nothing in the log said so
        # beyond one warning line that read like a harmless double-start.
        if self._process is not None and self._process.poll() is None:
            log.warning("OpenAuto already running (PID %d)", self._process.pid)
            return False

        if not self._binary:
            log.info("OpenAuto not available — skipping launch")
            self._event_bus.publish("multimedia.openauto_status", "unavailable")
            return False

        log.info("Starting OpenAuto: binary=%s, platform=%s",
                 self._binary, self._platform)

        # Default source first (mic or silence), THEN the AA session: autoapp
        # picks its input device once per session. Bounded, and a no-op
        # unless audio.mic_router is enabled.
        self._wait_for_mic_state()

        # Refresh openauto.ini on every start so credential changes
        # made via Settings → AA Wireless propagate without a BCM
        # restart. The file is tiny (≈700 bytes) so the rewrite is
        # essentially free. VoiceCommandButton follows the mic state too.
        try:
            self._write_ini(record_running=True)
        except Exception:
            log.exception("Could not refresh openauto.ini")

        # Kill any stale autoapp processes from previous runs
        self._kill_stale()

        env = os.environ.copy()

        if self._platform == "opi":
            # On OPi: set display to HDMI-2
            env["DISPLAY"] = ":0"
            env["SDL_VIDEODRIVER"] = "kmsdrm"
            log.info("OPi display config: DISPLAY=:0, SDL_VIDEODRIVER=kmsdrm")
            # On a real OPi the framebuffer usually doesn't have a WM
            # either (bcm-kiosk runs Chromium directly via Xorg). Start
            # a matchbox-window-manager on :0 so the autoapp window is
            # forced fullscreen, same trick as the x86 Xvfb path.
            self._start_window_manager(":0")
        else:
            # On x86: render to Xvfb virtual display for browser streaming
            if not env.get("DISPLAY"):
                xvfb_display = self._start_xvfb()
                if xvfb_display:
                    env["DISPLAY"] = xvfb_display
                    # Force Qt to use xcb platform with Xvfb (not offscreen)
                    env["QT_QPA_PLATFORM"] = "xcb"
                    log.info("x86: rendering to Xvfb %s (Qt xcb)", xvfb_display)
                else:
                    env["QT_QPA_PLATFORM"] = "offscreen"
                    log.warning("x86: Xvfb failed, falling back to offscreen "
                                "(AA video will NOT work)")
            else:
                log.info("x86 with display: DISPLAY=%s", env.get("DISPLAY"))

        # Audio + runtime env (PULSE_SERVER into the user's PipeWire session,
        # PULSE_SINK from audio.aa_sink, PULSE_SOURCE from the mic router,
        # XDG_RUNTIME_DIR) — see _build_autoapp_env.
        had_server = "PULSE_SERVER" in env
        had_runtime = "XDG_RUNTIME_DIR" in env
        mic_source = self._last("audio.input_source")
        env = _build_autoapp_env(self._config, mic_source if isinstance(mic_source, str) else "",
                                 env)
        if not had_server:
            if "PULSE_SERVER" in env:
                log.info("Audio: PULSE_SERVER=%s", env["PULSE_SERVER"])
            else:
                log.warning("No PulseAudio socket found — audio may not work")
        if env.get("PULSE_SINK"):
            log.info("Audio: PULSE_SINK=%s (autoapp pinned sink)", env["PULSE_SINK"])
        if env.get("PULSE_SOURCE"):
            log.info("Audio: PULSE_SOURCE=%s (mic router's default source)",
                     env["PULSE_SOURCE"])
        if not had_runtime and env.get("XDG_RUNTIME_DIR") == "/tmp/runtime-root":
            try:
                os.makedirs("/tmp/runtime-root", exist_ok=True)
                os.chmod("/tmp/runtime-root", 0o700)
            except OSError as e:
                log.debug("Cannot prepare /tmp/runtime-root: %s", e)

        try:
            self._process = subprocess.Popen(
                [self._binary],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            self._running = True

            # Start log reader thread
            self._log_thread = threading.Thread(
                target=self._read_logs, daemon=True
            )
            self._log_thread.start()

            # Start watchdog
            self._monitor_thread = threading.Thread(
                target=self._watchdog, daemon=True
            )
            self._monitor_thread.start()

            # Arm connection watchdog tracking
            self._last_start_or_trigger_time = time.time()
            self._device_connected.clear()
            self._connection_exhausted = False

            if self._auto_restart_enabled:
                self._connection_watchdog_thread = threading.Thread(
                    target=self._connection_watchdog, daemon=True,
                    name="aa-connection-watchdog",
                )
                self._connection_watchdog_thread.start()

            self._event_bus.publish("multimedia.openauto_status", "running")
            self._event_bus.publish("audio.source_available", {
                "source": "android_auto", "available": True,
            })
            log.info("OpenAuto launched (PID %d)", self._process.pid)

            # Kick off a one-shot window-resizer thread — without a window
            # manager inside Xvfb the Qt window comes up at its own default
            # size (typically 800x480) and leaves black space on the right,
            # which also makes touch coordinate mapping wrong because the
            # browser's relative clicks end up outside the autoapp window.
            threading.Thread(
                target=self._force_fullscreen_window,
                args=(env.get("DISPLAY", self.XVFB_DISPLAY),),
                daemon=True,
                name="aa-window-resizer",
            ).start()

            return True

        except Exception as e:
            log.error("Failed to launch OpenAuto: %s", e)
            self._event_bus.publish("multimedia.openauto_status", "error")
            return False

    def stop(self) -> None:
        """Stop OpenAuto."""
        self._running = False
        self._device_connected.set()

        if self._process and self._process.poll() is None:
            self._process.send_signal(signal.SIGTERM)
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                try:
                    self._process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            log.info("OpenAuto stopped")

        self._process = None
        self._stop_xvfb()
        self._event_bus.publish("multimedia.openauto_status", "stopped")
        self._event_bus.publish("audio.source_available", {
            "source": "android_auto", "available": False,
        })
        
        # Give time for ports and sockets to be released
        time.sleep(2)

    def start_in_background(self) -> None:
        """start() on a daemon thread, holding the restart lock.

        Holding ``_restart_lock`` makes a dashboard restart or the connection
        watchdog during this window back off ("already restarting") instead
        of launching a second autoapp next to this one.
        """
        def _run() -> None:
            if not self._restart_lock.acquire(blocking=False):
                log.info("[AA] Restart in progress — skipping the first start")
                return
            try:
                self.start()
            except Exception:
                log.exception("OpenAuto first start failed")
            finally:
                self._restart_lock.release()

        threading.Thread(target=_run, daemon=True, name="openauto-first-start").start()

    def restart(self) -> bool:
        """Full manual restart of OpenAuto (e.g. from UI).

        Returns False without doing anything if another restart is already
        running (see ``_restart_lock``), otherwise the result of start().
        """
        if not self._restart_lock.acquire(blocking=False):
            log.info("[AA] Restart already in progress — ignoring request")
            return False
        try:
            log.info("[AA] Manual restart requested")
            self._connection_restart_count = 0
            self._connection_exhausted = False
            self._device_connected.clear()

            # Stop OpenAuto and all related processes
            self.stop()

            # Additional cleanup: kill any remaining autoapp/btservice processes
            # that might not have been caught by stop()
            self._kill_stale()

            # Wait for all resources (ports, sockets, Bluetooth) to be fully released
            # This is critical for wireless AA which uses Bluetooth bootstrap
            log.info("[AA] Waiting for resources to be released before restart...")
            time.sleep(3)

            # Reset Bluetooth adapter to ensure clean state
            self._reset_bt_adapter()

            # Now start fresh
            return self.start()
        finally:
            self._restart_lock.release()

    def _force_fullscreen_window(self, display: str) -> None:
        """Force the autoapp Qt window to cover the full Xvfb canvas.

        Without a window manager inside Xvfb, Qt opens windows at their
        native default size (usually 800x480 for openauto/autoapp). That
        leaves black space on the right of the captured MJPEG stream and,
        more importantly, breaks touch coordinate mapping — browser clicks
        get translated to the full canvas (aa_geometry) but the AA window
        itself only occupies a sub-region.

        This helper polls xdotool until the autoapp window appears, then
        issues windowmove + windowsize so it fills the canvas from (0,0).
        Also calls windowactivate so the window is focused, and loops a
        few times in case the window gets re-created after a phone
        reconnect.
        """
        width, height = _aa_canvas_size(self._config)
        env = {**os.environ, "DISPLAY": display}
        candidates = ["autoapp", "OpenAuto", "openauto", "openDsh"]
        last_wid: Optional[str] = None
        # Monotonic: the AA bootstrap overlaps the phone's PAN coming up,
        # and bcm-timesync may then move the wall clock by hours.
        deadline = time.monotonic() + 30.0     # 30 s bootstrap window

        def _find_window_id() -> Optional[str]:
            for name in candidates:
                try:
                    r = subprocess.run(
                        ["xdotool", "search", "--name", name],
                        capture_output=True, text=True, timeout=2, env=env,
                    )
                    lines = [l for l in r.stdout.splitlines() if l.strip()]
                    if lines:
                        return lines[-1]
                except Exception:
                    continue
            # Fallback: any top-level X window.
            try:
                r = subprocess.run(
                    ["xdotool", "search", "--onlyvisible", "--class", ".*"],
                    capture_output=True, text=True, timeout=2, env=env,
                )
                lines = [l for l in r.stdout.splitlines() if l.strip()]
                if lines:
                    return lines[-1]
            except Exception:
                pass
            return None

        while self._running and time.monotonic() < deadline:
            wid = _find_window_id()
            if wid and wid != last_wid:
                try:
                    subprocess.run(
                        ["xdotool",
                         "windowmove", wid, "0", "0",
                         "windowsize", wid, str(width), str(height),
                         "windowactivate", wid],
                        timeout=2, env=env, capture_output=True,
                    )
                    log.info("Resized autoapp window %s to %dx%d",
                             wid, width, height)
                    last_wid = wid
                    deadline = time.monotonic() + 10.0  # keep monitoring briefly
                except Exception as e:
                    log.debug("windowsize failed: %s", e)
            time.sleep(0.5)

    def _start_window_manager(self, display: str) -> None:
        """Launch a minimal WM inside Xvfb so every window auto-maximises.

        Tries candidates in order of preference:
          1. matchbox-window-manager — tiny, kiosk-friendly, always-fullscreen
          2. openbox — slightly heavier but widely available
          3. twm — ancient fallback, ships with X.org

        Each candidate is launched non-blocking; if none are available
        the worker falls back to the xdotool windowsize trick in
        _force_fullscreen_window(). Logs a warning but never raises.
        """
        if self._wm_process and self._wm_process.poll() is None:
            return

        env = {**os.environ, "DISPLAY": display}
        candidates = [
            ["matchbox-window-manager", "-use_titlebar", "no",
             "-use_cursor", "no"],
            ["openbox"],
            ["twm"],
        ]
        for cmd in candidates:
            try:
                self._wm_process = subprocess.Popen(
                    cmd, env=env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                time.sleep(0.3)
                if self._wm_process.poll() is None:
                    log.info("Window manager running inside %s: %s",
                             display, cmd[0])
                    return
            except FileNotFoundError:
                continue
            except Exception as e:
                log.debug("WM candidate %s failed: %s", cmd[0], e)
                continue

        log.warning(
            "No window manager found inside Xvfb — install "
            "`matchbox-window-manager` (apt) for best results. Falling "
            "back to xdotool windowsize which is less reliable."
        )
        self._wm_process = None

    def _stop_window_manager(self) -> None:
        if self._wm_process and self._wm_process.poll() is None:
            self._wm_process.terminate()
            try:
                self._wm_process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._wm_process.kill()
            self._wm_process = None

    def _start_xvfb(self) -> Optional[str]:
        """Start Xvfb virtual framebuffer for AA rendering."""
        if self._xvfb_process and self._xvfb_process.poll() is None:
            return self.XVFB_DISPLAY

        display_num = self.XVFB_DISPLAY  # e.g. ":99"

        # Clean up stale Xvfb on this display (previous crash / unclean shutdown)
        self._cleanup_stale_xvfb(display_num)

        try:
            width, height = _aa_canvas_size(self._config)
            self._xvfb_process = subprocess.Popen(
                ["Xvfb", display_num, "-screen", "0",
                 f"{width}x{height}x24", "-ac"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            time.sleep(0.5)
            if self._xvfb_process.poll() is not None:
                stderr = ""
                try:
                    stderr = self._xvfb_process.stderr.read().decode(
                        errors="replace")[:200]
                except Exception:
                    pass
                log.error("Xvfb exited immediately: %s", stderr)
                return None
            log.info("Xvfb started on %s (%dx%d)", display_num, width, height)
            # A new X server means every open MJPEG capture of the old one is
            # dead. The A2 screen watches this epoch and reconnects its
            # stream, so the picture comes back after an AA restart without
            # reloading the kiosk (F5).
            self._event_bus.publish("multimedia.aa_stream_epoch", time.time())

            # Launch a minimal window manager inside Xvfb so that every
            # top-level window created by openauto/autoapp is forced to
            # maximize to the full canvas. Without a WM, Qt apps open at
            # their internal default size (typically 800x480) leaving a
            # black strip on the right and breaking touch coordinate
            # mapping.
            self._start_window_manager(display_num)

            return display_num
        except FileNotFoundError:
            log.warning("Xvfb not installed")
            return None
        except Exception as e:
            log.error("Xvfb start failed: %s", e)
            return None

    @staticmethod
    def _cleanup_stale_xvfb(display: str) -> None:
        """Kill stale Xvfb process and remove lock file for given display."""
        num = display.lstrip(":")
        lock_file = f"/tmp/.X{num}-lock"
        try:
            if os.path.exists(lock_file):
                with open(lock_file) as f:
                    old_pid = int(f.read().strip())
                # Check if that PID is still an Xvfb process
                try:
                    cmdline_path = f"/proc/{old_pid}/cmdline"
                    if os.path.exists(cmdline_path):
                        with open(cmdline_path, "rb") as cf:
                            cmdline = cf.read().decode(errors="replace")
                        if ("Xvfb" in cmdline
                                and OpenAutoController._kill_pid(old_pid, signal.SIGTERM)):
                            time.sleep(0.5)
                            # Force kill if still alive
                            OpenAutoController._kill_pid(old_pid, signal.SIGKILL)
                            log.info("Killed stale Xvfb (PID %d) on %s",
                                     old_pid, display)
                except (ProcessLookupError, PermissionError):
                    pass
                # Remove lock and socket files
                for path in [lock_file, f"/tmp/.X11-unix/X{num}"]:
                    try:
                        os.remove(path)
                    except FileNotFoundError:
                        pass
        except Exception as e:
            log.debug("Xvfb stale cleanup: %s", e)

    def _stop_xvfb(self) -> None:
        """Stop Xvfb and any window manager we launched inside it."""
        self._stop_window_manager()
        if self._xvfb_process and self._xvfb_process.poll() is None:
            self._xvfb_process.terminate()
            try:
                self._xvfb_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._xvfb_process.kill()
            log.info("Xvfb stopped")
        self._xvfb_process = None

    def _reset_bt_adapter(self) -> None:
        """Reset Bluetooth adapter to ensure clean state for AA reconnection.
        
        This helps recover from stalled Bluetooth states that can prevent
        autoapp's btservice from properly initializing.
        """
        try:
            # Find Bluetooth adapter
            result = subprocess.run(
                ["bluetoothctl", "list"],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode != 0:
                log.debug("Bluetooth adapter not found via bluetoothctl")
                return
            
            # Get first adapter MAC address
            for line in result.stdout.strip().splitlines():
                if "Controller" in line:
                    parts = line.split()
                    for part in parts:
                        if len(part) == 17 and ':' in part:  # MAC address format
                            adapter_mac = part
                            log.info("[AA] Resetting Bluetooth adapter %s", adapter_mac)
                            
                            # Reset the adapter using hciconfig
                            try:
                                subprocess.run(
                                    ["hciconfig", adapter_mac, "down"],
                                    timeout=3,
                                    capture_output=True,
                                )
                                time.sleep(1)
                                subprocess.run(
                                    ["hciconfig", adapter_mac, "up"],
                                    timeout=3,
                                    capture_output=True,
                                )
                                log.info("[AA] Bluetooth adapter reset complete")
                            except Exception as e:
                                log.warning("[AA] Failed to reset Bluetooth adapter: %s", e)
                            
                            # Also try via bluetoothctl
                            try:
                                subprocess.run(
                                    ["bluetoothctl", "power", "off"],
                                    timeout=3,
                                    capture_output=True,
                                )
                                time.sleep(1)
                                subprocess.run(
                                    ["bluetoothctl", "power", "on"],
                                    timeout=3,
                                    capture_output=True,
                                )
                                log.info("[AA] Bluetooth power cycle complete")
                            except Exception as e:
                                log.warning("[AA] Failed to power cycle Bluetooth: %s", e)
                            
                            return
        except FileNotFoundError:
            log.debug("bluetoothctl or hciconfig not available")
        except Exception as e:
            log.debug("Bluetooth reset failed: %s", e)

    @staticmethod
    def _kill_pid(pid: int, sig: int) -> bool:
        """Send ``sig`` to ``pid`` unless it is BCM itself or a special PID.

        Every kill in this class goes through here. ``pgrep -f``/``fuser``
        output is matched loosely, and BCM's own PID must never be on the
        receiving end (the web server can hold sockets too). PIDs <= 1 are
        refused because ``kill(0)`` / ``kill(-1)`` signal whole groups.
        """
        if pid <= 1 or pid == os.getpid():
            log.warning("Refusing to send signal %d to PID %d", sig, pid)
            return False
        try:
            os.kill(pid, sig)
            return True
        except ProcessLookupError:
            return False
        except PermissionError as e:
            log.debug("kill(%d, %d) not permitted: %s", pid, sig, e)
            return False

    @staticmethod
    def _pgrep(pattern: str) -> list[int]:
        """PIDs whose command line matches ``pattern`` (never our own)."""
        result = subprocess.run(
            ["pgrep", "-f", pattern],
            capture_output=True, text=True, timeout=3,
        )
        if result.returncode != 0:
            return []
        return [pid for pid in _parse_pids(result.stdout) if pid != os.getpid()]

    def _kill_stale(self) -> None:
        """Kill any stale autoapp and related processes from previous runs."""
        try:
            # SIGTERM autoapp and any orphaned btservice first
            for name in ("autoapp", "btservice"):
                for pid in self._pgrep(name):
                    if self._kill_pid(pid, signal.SIGTERM):
                        log.info("Killed stale %s process (PID %d)", name, pid)

            # Wait for processes to terminate and release ports
            time.sleep(2)

            # Force kill any remaining autoapp/btservice processes
            for name in ("autoapp", "btservice"):
                for pid in self._pgrep(name):
                    if self._kill_pid(pid, signal.SIGKILL):
                        log.info("Force killed stale %s process (PID %d)", name, pid)

            # Clean up any processes using port 5000 (btservice default port)
            self._kill_processes_on_port(5000)

            # Additional wait for cleanup
            time.sleep(1)
        except Exception:
            log.debug("Stale process cleanup failed", exc_info=True)

    def _kill_processes_on_port(self, port: int) -> None:
        """Kill any processes using the specified TCP port.

        ``fuser`` takes the port as ONE ``PORT/tcp`` argument. This used to
        pass ``["fuser", "5000", "/tcp"]`` — a file named "5000" and the path
        "/tcp" — so it never found the btservice still bound to 5000.
        """
        own_pid = os.getpid()
        try:
            # fuser prints the PIDs on stdout ("5000/tcp:" goes to stderr).
            result = subprocess.run(
                ["fuser", f"{port}/tcp"],
                capture_output=True, text=True, timeout=3,
            )
            if result.returncode == 0:
                for pid in _parse_pids(result.stdout):
                    if pid != own_pid and self._kill_pid(pid, signal.SIGKILL):
                        log.info("Killed process on port %d (PID %d)", port, pid)
        except FileNotFoundError:
            # No fuser (psmisc) — fall back to ss
            try:
                result = subprocess.run(
                    ["ss", "-tlnp"],
                    capture_output=True, text=True, timeout=3,
                )
                if result.returncode == 0:
                    for line in result.stdout.splitlines():
                        cols = line.split()
                        # Local address is column 4: "*:5000", "0.0.0.0:5000", "[::]:5000"
                        if len(cols) < 4 or not cols[3].endswith(f":{port}"):
                            continue
                        for pid_str in re.findall(r"pid=(\d+)", line):
                            pid = int(pid_str)
                            if pid != own_pid and self._kill_pid(pid, signal.SIGKILL):
                                log.info("Killed process on port %d via ss (PID %d)",
                                         port, pid)
            except Exception:
                log.debug("ss fallback failed", exc_info=True)
        except Exception:
            log.debug("fuser %d/tcp failed", port, exc_info=True)

    def _read_logs(self) -> None:
        """Forward autoapp stdout/stderr to our logger."""
        if not self._process or not self._process.stdout:
            return
        try:
            for line in self._process.stdout:
                if not self._running:
                    break
                text = line.decode("utf-8", errors="replace").rstrip()
                if text:
                    # Detect AA connection events from autoapp logs
                    if "Device Connected" in text:
                        self._device_connected.set()
                        self._connection_restart_count = 0
                        self._connection_exhausted = False
                        self._event_bus.publish("multimedia.openauto_status",
                                                "connected")
                        log.info("[AA] Device connected: %s", text)
                    elif "Device Disconnected" in text or "connection lost" in text.lower():
                        self._device_connected.clear()
                        self._last_start_or_trigger_time = time.time()
                        self._event_bus.publish("multimedia.openauto_status", "running")
                        log.info("[AA] Device disconnected: %s", text)
                    elif "SocketInfoRequest" in text and "Sent" in text:
                        log.info("[AA] Wireless handshake: %s", text)
                    elif "btservice" in text.lower():
                        log.info("[AA-BT] %s", text)
                    elif "error" in text.lower() or "fail" in text.lower():
                        log.warning("[autoapp] %s", text)
                    elif "wifi" in text.lower() or "wlan" in text.lower():
                        log.info("[AA-WiFi] %s", text)
                    elif "connect" in text.lower() or "disconnect" in text.lower():
                        log.info("[AA] %s", text)
                    elif "socket" in text.lower() or "tcp" in text.lower():
                        log.info("[AA-Net] %s", text)
                    elif "usb" in text.lower():
                        log.info("[AA-USB] %s", text)
                    else:
                        log.debug("[autoapp] %s", text)
        except Exception:
            log.exception("Error reading autoapp logs")

    def _watchdog(self) -> None:
        """Monitor OpenAuto process and restart on crash.

        Uses exponential backoff (3s→6s→12s) and stops after max restarts.
        Publishes detailed status to event bus so the web UI can show the state.
        """
        _restart_count = 0
        _max_restarts = 3
        while self._running:
            if self._process and self._process.poll() is not None:
                exit_code = self._process.returncode
                _restart_count += 1
                self._process = None

                if _restart_count > _max_restarts:
                    log.error("OpenAuto crashed %d times — giving up. "
                              "Check port 5000 and BT service conflicts.",
                              _restart_count)
                    self._event_bus.publish("multimedia.openauto_status",
                                            "failed")
                    self._event_bus.publish("multimedia.openauto_error",
                                            f"Crashed {_restart_count} times "
                                            f"(last exit code: {exit_code})")
                    self._running = False
                    return

                # Exponential backoff: 3s, 6s, 12s
                delay = min(60, 3 * (2 ** (_restart_count - 1)))
                log.warning("OpenAuto exited (code %d) — restart %d/%d in %ds",
                            exit_code, _restart_count, _max_restarts, delay)
                self._event_bus.publish("multimedia.openauto_status",
                                        "restarting")

                # Clean up Xvfb between restarts to prevent stale display
                self._stop_xvfb()
                time.sleep(delay)
                if self._running:
                    self.start()
                return

            time.sleep(1)

    def _connection_watchdog(self) -> None:
        """Watchdog that monitors AA connection status.

        If OpenAuto is running but no device connects within ``self._connection_timeout``
        seconds, restarts OpenAuto automatically to recover from stalled socket/BT
        bootstrap states.

        Can be enabled/disabled via self.auto_restart_enabled (UI switch).
        """
        while self._running:
            time.sleep(2)
            if not self._running:
                break

            if not self._auto_restart_enabled:
                continue

            if self._device_connected.is_set():
                continue

            if not self._process or self._process.poll() is not None:
                continue

            elapsed = time.time() - self._last_start_or_trigger_time
            if elapsed >= self._connection_timeout:
                if self._connection_restart_count < self._max_connection_restarts:
                    self._connection_restart_count += 1
                    log.warning(
                        "[AA-Watchdog] No device connected within %ds — "
                        "auto-restarting AA (attempt %d/%d)",
                        int(elapsed), self._connection_restart_count, self._max_connection_restarts
                    )
                    # Same lock as restart(): a manual restart running right
                    # now owns the stop/kill/start sequence — interleaving
                    # with it would start an autoapp that its _kill_stale()
                    # then kills.
                    if not self._restart_lock.acquire(blocking=False):
                        log.info("[AA-Watchdog] Restart already in progress — "
                                 "skipping auto-restart")
                        return
                    try:
                        self._event_bus.publish("multimedia.openauto_status", "restarting")
                        self._event_bus.publish("multimedia.aa_auto_restarting", {
                            "attempt": self._connection_restart_count,
                            "max_attempts": self._max_connection_restarts,
                            "elapsed": int(elapsed),
                        })
                        self.stop()
                        time.sleep(3)
                        if self._auto_restart_enabled:
                            self.start()
                    finally:
                        self._restart_lock.release()
                    return
                else:
                    if not self._connection_exhausted:
                        log.warning(
                            "[AA-Watchdog] Reached max connection restart attempts (%d). "
                            "Paused until next BT connection or manual restart.",
                            self._max_connection_restarts
                        )
                        self._connection_exhausted = True
                        self._event_bus.publish("multimedia.openauto_status", "failed")
                        self._event_bus.publish("multimedia.aa_connection_failed", True)

    def _on_shutdown(self, topic: str, value: Any, timestamp: float) -> None:
        if value:
            self.stop()


def start_multimedia(config: Any, event_bus: EventBus, hal: Any = None,
                     bt_manager: Any = None, **kwargs) -> None:
    """Entry point called from main.py to start the multimedia module.

    Args:
        bt_manager: Existing BluetoothManager instance from main.py.
                    If None, a new one is created (backward compat).
    """
    log.info("=== Multimedia module starting ===")

    # Reuse existing BluetoothManager if provided (avoids double D-Bus agent)
    if bt_manager is not None:
        bt_mgr = bt_manager
        log.info("Using shared BluetoothManager (available=%s, connected=%s)",
                 bt_mgr.available, bt_mgr.connected)
    else:
        log.info("Creating new BluetoothManager")
        bt_mgr = BluetoothManager(config, event_bus)
        bt_mgr.start_monitor()
        log.info("BluetoothManager created (available=%s)", bt_mgr.available)

    # PBAP phonebook sync is started once from main.py (right after the
    # shared BluetoothManager init). Starting it here too spun up a SECOND
    # PhonebookSync — two bt.connected subscribers racing two parallel PBAP
    # OBEX sessions (and, with the headless session-bus bootstrap, two
    # obexd instances) against the phone's single PSE, which returns empty
    # pulls. Leave it to main.py.

    # OpenAuto controller
    openauto = OpenAutoController(config, event_bus)

    # Auto-launch OpenAuto if configured
    auto_start = config.get("multimedia.auto_start_openauto", True)
    log.info("OpenAuto auto_start=%s, available=%s", auto_start, openauto.available)
    background_start = False
    if auto_start:
        if openauto.available:
            if openauto.mic_wait_pending():
                background_start = True
                # This first start may wait up to MIC_WAIT_TIMEOUT_S for the
                # mic router (cold boot, PipeWire session not up yet). Do it
                # off the main thread so the dashboard and the SIGTERM handler
                # (both set up by main.py after the modules) are not delayed.
                openauto.start_in_background()
            else:
                openauto.start()
        else:
            log.warning("OpenAuto auto_start enabled but binary not found")

    # NOTE: BT auto-connect is owned exclusively by BluetoothManager's boot
    # sweep (_auto_connect_paired_on_boot), which already retries the whole
    # paired+trusted set in rounds and biases multimedia.last_bt_device first.
    # We used to ALSO fire bt_mgr.connect(last_device) here — but that second
    # initiator raced the boot sweep: both issued BlueZ Connect() within a few
    # seconds of each other, the second collided with org.bluez.Error.InProgress,
    # and neither ever verified, so the phone never linked on boot until the
    # user tapped Connect. Same duplicate-initiator trap we removed for
    # phonebook-sync. Leave the single owner in BluetoothManager.
    last_device = config.get("multimedia.last_bt_device", None)
    if last_device:
        log.info("Last BT device configured (%s) — BluetoothManager boot sweep "
                 "owns auto-connect", last_device)

    # Check WiFi AP status for wireless AA
    wifi_enabled = config.get("wifi.enabled", False)
    if not wifi_enabled:
        log.warning("WiFi AP is DISABLED in config — wireless Android Auto "
                     "will NOT work. Set wifi.enabled=true in bcm_config.yaml")

    log.info("=== Multimedia module running (openauto=%s, bt=%s, wifi=%s) ===",
             "starting" if background_start
             else "active" if openauto.running else "unavailable",
             "active" if bt_mgr.available else "simulated",
             "enabled" if wifi_enabled else "DISABLED")

    event_bus.publish("multimedia._internals", {
        "openauto": openauto,
        "bluetooth": bt_mgr,
    })
    event_bus.publish("multimedia.aa_auto_restart", openauto.auto_restart_enabled)
