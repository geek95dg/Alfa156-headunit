"""Flask web server for HTML5/Tailwind dashboard frontend.

Serves the SPA frontend and provides:
- REST API endpoints for config, data, and i18n
- WebSocket for real-time event bus streaming
- WebSocket for browser keyboard input

Replaces the old Pygame frame-streaming viewer.
"""

import glob
import html
import ipaddress
import json
import logging
import math
import os
import re
import select
import shutil
import stat
import subprocess
import time
import threading
from pathlib import Path
from typing import Any, Callable, Hashable, Optional
from urllib.parse import urlsplit

from src.core.logger import get_logger
from src.core.notifications import active_notifications, clean_text as _clean_text
from src.multimedia import aa_nav, now_playing
from src.multimedia.phone_status import sanitize_status as _phone_status_summary
from src.network.car_phone import ADB_STATES as _CAR_PHONE_ADB_STATES
from src.network.car_phone import HINTS as _CAR_PHONE_HINTS
from src.network.car_phone import RETRY_TOPIC as _CAR_PHONE_RETRY_TOPIC
from src.network.car_phone import STATES as _CAR_PHONE_STATES
from src.network import car_phone_agent as _car_phone_agent
from src.network.car_phone_agent import PAIR_CODE_RE as _AGENT_PAIR_CODE_RE
from src.network.car_phone_agent import REASONS as _AGENT_REASONS
from src.network.car_phone_agent import STATES as _AGENT_STATES
from src.network.car_phone_agent import TOPIC as _AGENT_TOPIC
from src.network.modem_agent import MODEM_STATES as _MODEM_STATES
from src.network.phone_tether import HINTS as _TETHER_HINTS
from src.network.phone_tether import RETRY_TOPIC as _TETHER_RETRY_TOPIC
from src.network.phone_tether import STATES as _TETHER_STATES
from src.network import net_probe as _net_probe
from src.network import net_services as _net_services
from src.network import traccar as _traccar
from src.location import last_park as _last_park
from src.power import brightness as _brightness
from src.power import remote_session as _remote_session
from src.safety import cabin_watch as _cabin_watch
from src.safety import call112 as _call112
from src.safety import crash_sms as _crash_sms
from src.safety import parking_guard as _parking_guard
from src.sensors import phone_sensors as _phone_sensors
from src.trip import fuel_log as _fuel_log
from src.trip import trip_history as _trip_history
from src.trip import place_names as _place_names
from src.vehicle import coolant_gauge as _coolant_gauge
from src.vehicle import fuel_sender as _fuel_sender
from src.assistant import actions as _assistant_actions
from src.assistant import assistant as _assistant
from src.vehicle import seat_climate as _seat_climate
from src.vehicle import driver_hints as _driver_hints
from src.vehicle import service_plan as _service_plan
from src.obd import engine_watch as _engine_watch
from src.network._proc import clean_error
from src.audio import voice_announce as _voice
from src.audio import tts as _tts
from src.weather.weather import valid_coords
from src.dashboard import ui_scale as _ui_scale
from src.dashboard import web_pilot as _web_pilot
from src.dashboard import web_music as _web_music
from src.dashboard import screen_order as _screen_order
from src.core import display_profile as _display_profile
from src.core import seat_bars as _seat_bars
from src.core import knob_panel as _knob_panel

log = get_logger("web_viewer")

# Identifies this BCM process to the kiosk (see _get_dashboard_data):
# PID + start time in ms, so a restart that reuses a PID still differs.
SERVER_INSTANCE = f"{os.getpid()}-{int(time.time() * 1000)}"

#: Restarts BCM and the X session (POST /api/kiosk/restart).
_KIOSK_RESTART_SCRIPT = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", "config", "scripts", "bcm-kiosk-restart.sh"))

# Optional imports — Flask/gevent not required on OPi if using Pygame only
try:
    from flask import Flask, send_from_directory, jsonify, request, Response
    from flask_sock import Sock
    HAS_FLASK = True
except ImportError:
    HAS_FLASK = False
    log.debug("Flask not available — web viewer disabled")


# Key name mapping: browser KeyboardEvent.key -> action_dispatch key names
#
# The media entries are what makes the steering-wheel pod's NEXT/PREV/VOL/MUTE
# buttons do anything. The Arduino sends those as HID consumer-page keys, which
# Chromium reports as "MediaTrackNext", "AudioVolumeUp" and friends — names
# that were in neither this table nor KEYBOARD_MAP, so they fell through to the
# lowercased-key fallback ("mediatracknext"), matched nothing and were dropped.
# The wheel buttons that use ordinary keys (Home, F5-F9) worked all along,
# which is why the pod looked half-wired: phone and nav responded, tracks did
# not.
_BROWSER_KEY_MAP = {
    "ArrowUp": "up",
    "ArrowDown": "down",
    "ArrowLeft": "left",
    "ArrowRight": "right",
    "Enter": "enter",
    "Home": "home",
    "Backspace": "backspace",
    "Escape": "escape",
    " ": "space",
    "MediaTrackNext": "n",
    "MediaTrackPrevious": "p",
    "MediaPlayPause": "space",
    "AudioVolumeUp": "+",
    "AudioVolumeDown": "-",
    "AudioVolumeMute": "0",
}


# ── /ws/input + /aa/touch ────────────────────────────────────────────────
#: Larger input messages are dropped unparsed. A real one is ~80 bytes.
_MAX_INPUT_MESSAGE = 4096
#: KeyboardEvent.key values are short ("MediaTrackPrevious" is the longest
#: one we map); anything longer is not a key.
_MAX_KEY_NAME = 32
#: Actions accepted by the HTTP fallback POST /aa/touch (no "move": see there).
_AA_HTTP_TOUCH_ACTIONS = ("tap", "down", "up", "cancel")
#: ``ui.activity`` (someone is using the kiosk: a key, an AA touch, a tap on
#: a BCM screen) is published at most once per this many seconds — the
#: subscriber (src/power/remote_session.py, idle suspend after a remote
#: wake) only needs "used within the last minutes", not every AA move frame.
_UI_ACTIVITY_MIN_INTERVAL_S = 5.0
#: Values of ``ui.activity``: what the kiosk did (whitelisted, no client text).
_UI_ACTIVITY_KINDS = ("key", "touch")


def _ws_origin_allowed(origin: Optional[str], host: Optional[str]) -> bool:
    """Is a WebSocket handshake with this ``Origin`` from our own page?

    Browsers do no CORS check on WebSockets: any page the browser opens —
    e.g. the phone browsing while joined to the head unit's AP — could open
    /ws/input and inject keys and, since AA drags go over it too, touches
    into the phone's AA session. Browsers always send ``Origin`` on a
    WebSocket handshake, so a present Origin must name this server (scheme
    http/https, host:port equal to the ``Host`` header; the kiosk uses
    http://localhost:5002 and connects to ``location.host``). A missing
    Origin is a non-browser client and stays allowed. Not a defence against
    DNS rebinding (there Origin and Host agree): the network access policy
    (_access_decision) covers that in readonly/tracking by requiring an IP
    address or a dashboard.allowed_hosts name in Host. In ``full`` mode
    (the legacy default) nothing does — that mode trusts the whole network.
    """
    if origin is None:
        return True
    try:
        parts = urlsplit(origin.strip())
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.netloc or not host:
        return False
    default_port = ":443" if parts.scheme == "https" else ":80"

    def _norm(netloc: str) -> str:
        netloc = netloc.strip().lower()
        return netloc[:-len(default_port)] if netloc.endswith(default_port) else netloc

    return _norm(parts.netloc) == _norm(host)

# ── /aa/stream (MJPEG from Xvfb) ─────────────────────────────────────────
# Each stream is one ffmpeg x11grab process. The old generator did a blocking
# read(): if Xvfb wedged or vanished during an AA restart, the request thread
# and its ffmpeg hung forever, and every kiosk reload added another pair.
#: poll() timeout on ffmpeg's stdout (poll, not select: select() raises
#: ValueError for any fd >= FD_SETSIZE (1024), so a 24/7 process that ever
#: held ~1000 descriptors would end every stream at once).
_AA_STREAM_READ_TIMEOUT_S = 5.0
#: End the stream after this long without a complete JPEG frame; the kiosk
#: reconnects with backoff.
_AA_STREAM_STALL_S = 10.0
#: Concurrent streams kept alive; the newest win (a reloaded kiosk must not be
#: refused because its previous incarnation is still draining). A retired
#: stream's ffmpeg is terminated directly, because its request thread may be
#: stuck inside a write to a client that stopped reading.
_AA_STREAM_MAX_CLIENTS = 2
#: A partial frame bigger than this is garbage — drop it instead of growing.
_AA_STREAM_MAX_BUFFER = 8 * 1024 * 1024
#: AA canvas if src.multimedia.openauto cannot even be imported — the same
#: panel default openauto itself uses without a config.
_AA_FALLBACK_CANVAS = (1024, 600)


# ── /api/config POST validation ──────────────────────────────────────────
# The endpoint used to store whatever JSON it received; since the values now
# persist to config/local.yaml, a bogus theme or a string brightness would
# survive restarts. Allowed values mirror the Settings screen
# (web/js/screens/settings.js) and settings_screen.py.
# The last three are skins: new layouts on a base palette (themes.SKIN_BASE).
_CONFIG_THEMES = ("heritage", "modern", "autodelta", "cannocchiale", "studio", "corsa")
_CONFIG_SPEED_UNITS = ("km/h", "mph")
# Settings → Motyw → "Układ A1": the main screen's layout, independent of
# the theme. "auto" = the theme's own default (screens/main.js A1_AUTO);
# classic = media card + side gauges, dials = two big dials (A1
# "Cannocchiale"), tiles = tile board, music = big cover + vitals strip,
# nav = music with the next Android Auto maneuver in place of the cover.
_CONFIG_A1_LAYOUTS = ("auto", "classic", "dials", "tiles", "music", "nav")

#: Maneuver names the page may get (the values of aa_nav.MANEUVERS).
_NAV_MANEUVERS = tuple(sorted(set(aa_nav.MANEUVERS.values())))


def _ui_a1_layout(cfg: Any) -> str:
    """The A1 layout (``display.dashboard.a1_layout``), whitelisted the same
    way as the theme: anything unknown in local.yaml reads as "auto"."""
    try:
        value = cfg.get("display.dashboard.a1_layout", "auto") if cfg is not None else None
    except Exception:
        value = None
    return value if value in _CONFIG_A1_LAYOUTS else "auto"


def _ui_theme(cfg: Any) -> str:
    """The kiosk theme in effect (``display.dashboard.theme``), whitelisted:
    a hand-edited local.yaml with a typo gives "heritage", never a string
    that ends up in a CSS class / data-theme on the page."""
    try:
        value = cfg.get("display.dashboard.theme", "heritage") if cfg is not None else None
    except Exception:
        value = None
    return value if value in _CONFIG_THEMES else "heritage"
_CONFIG_TEMP_UNITS = ("C", "F")

# request key → config dot-path, in the order they are applied
_CONFIG_FIELDS = (
    ("theme", "display.dashboard.theme"),
    ("a1_layout", "display.dashboard.a1_layout"),
    ("language", "language"),
    ("speed_unit", "units.speed"),
    ("temp_unit", "units.temperature"),
    ("brightness", "display.dashboard.brightness"),
    # Settings → Motyw → "Skala interfejsu": the factor on top of the
    # window-derived root font (src/dashboard/ui_scale.py, index.html).
    ("ui_scale", _ui_scale.CONFIG_KEY),
    ("aa_auto_restart", "multimedia.aa_auto_restart"),
    # Settings → "Jasność ekranu" (modules.auto_brightness): the dimming
    # backend — only the two the switch offers (xrandr / auto stay
    # config-only) — and Auto / Ręczna. src/power/brightness.py applies
    # both live through config.changed.
    ("brightness_backend", "display.auto_brightness.backend"),
    ("brightness_mode", "display.auto_brightness.mode"),
    # Calibration offset of the automatic curve (percentage points).
    ("brightness_boost", "display.auto_brightness.boost_pct"),
    # Backend "osd" (the panel's own keys through the Pro Micro): how many
    # presses the full range takes (0 = not counted yet → the backend stays
    # off) and which key brightens.
    ("brightness_osd_steps", "display.auto_brightness.osd_steps"),
    ("brightness_osd_key", "display.auto_brightness.osd_brighter_key"),
    # Settings → "Komunikaty głosowe" (modules.voice_announce): the runtime
    # on/off, the voice volume and the three category switches. The module
    # re-reads them on config.changed. Never the text of a message.
    ("voice_enabled", "voice_announce.enabled"),
    ("voice_volume", "voice_announce.volume"),
    ("voice_cat_weather", "voice_announce.categories.weather"),
    ("voice_cat_traffic", "voice_announce.categories.traffic"),
    ("voice_cat_system", "voice_announce.categories.system"),
    # Settings → "Podpowiedzi" (modules.driver_hints): the driver's own speed
    # threshold (0 = off) and the break reminder. Re-read on config.changed.
    ("speed_warn_kmh", "driver_hints.speed.limit_kmh"),
    ("break_reminder", "driver_hints.break.enabled"),
    ("tyre_set", "driver_hints.tyres.set"),
    # The Azure voice picked in Settings (one of tts.AZURE_VOICES).
    ("voice_azure_voice", "voice_announce.azure.voice"),
    # Settings → "Obraz Android Auto": fit mode, resolution and the DPI
    # (src/multimedia/openauto.py aa_geometry). Used by the next AA start
    # only — the running autoapp keeps its snapshot (multimedia.aa_geometry).
    ("aa_fit", "multimedia.aa_fit"),
    ("aa_resolution", "multimedia.aa_resolution"),
    ("aa_dpi", "multimedia.aa_dpi"),
)

#: aa_fit values POST /api/config accepts → what is stored ('crop' is the
#: old name of 'widescreen' and is saved under the new one).
_CONFIG_AA_FITS = {"widescreen": "widescreen", "crop": "widescreen", "stretch": "stretch"}
#: aa_resolution values Settings offers (openauto.AA_UI_RESOLUTIONS); 480p
#: stays a config-only fallback.
_CONFIG_AA_RESOLUTIONS = ("720p", "1080p")
#: aa_dpi range accepted from Settings (openauto.AA_DPI_MIN..AA_DPI_MAX).
_CONFIG_AA_DPI_RANGE = (80, 400)


_AA_VIEW_FULL = {"fit": "stretch", "crop": [0.0, 0.0, 1.0, 1.0]}


def _aa_view(cfg: Any, running: Any = None) -> dict:
    """``{"fit", "crop"}`` for the A2 screen (see openauto.aa_view): from
    ``running`` (the geometry the running autoapp was started with, the
    ``multimedia.aa_geometry`` event) when there is one, else from the
    config; the full canvas, stretched, if the multimedia module cannot be
    imported."""
    try:
        from src.multimedia.openauto import aa_view, aa_view_from_geometry
        if isinstance(running, dict):
            return aa_view_from_geometry(running)
        return aa_view(cfg)
    except Exception:
        log.debug("aa_view unavailable", exc_info=True)
        return dict(_AA_VIEW_FULL)


# ── Main screen profile (src/core/display_profile.py) ────────────────────

#: Where the main screen size came from (display_profile.resolve "source").
_DISPLAY_SOURCES = ("kiosk", "xinitrc", "drm", "config", "profile", "default")
#: The settings POST /api/display accepts (display_profile.PROFILE_SETTINGS).
_DISPLAY_SETTINGS = _display_profile.PROFILE_SETTINGS
#: Keys "Przywróć domyślne dla ekranu" removes from the config (they come
#: back as the profile's defaults): the owner's own picks and a legacy
#: explicit size from an old config/local.yaml.
_DISPLAY_RESET_KEYS = (
    _ui_scale.CONFIG_KEY, "multimedia.aa_fit", "multimedia.aa_dpi",
    "display.dashboard.width", "display.dashboard.height",
    "display.multimedia.width", "display.multimedia.height",
)


def _display_summary(cfg: Any, bus: Any) -> dict:
    """Settings → "Ekran" and the kiosk: the main screen in effect, what the
    detection saw, the knob panel. Only whitelisted values and ints — never
    raises (a broken config shows the 7" default)."""
    try:
        info = _display_profile.resolve(cfg)
    except Exception:
        log.debug("display profile unavailable", exc_info=True)
        info = {"setting": "auto", "profile": "7", "width": 1024, "height": 600,
                "source": "default", "detected": None, "explicit": False}
    det = info.get("detected")
    detected = None
    if isinstance(det, dict):
        detected = {"width": int(det.get("width", 0)), "height": int(det.get("height", 0)),
                    "source": det.get("source") if det.get("source") in _DISPLAY_SOURCES else ""}
    try:
        knob = _knob_panel.state(cfg, bus, info.get("profile"))
    except Exception:
        knob = {"present": False, "setting": "auto", "reason": "error", "features": None}
    defaults = info.get("defaults") if isinstance(info.get("defaults"), dict) else {}
    aa_fit_default = defaults.get("aa_fit") if defaults.get("aa_fit") in ("widescreen", "stretch") \
        else ("stretch" if info.get("profile") == "7" else "widescreen")
    ui_set = False
    try:
        ui_set = _ui_scale.parse_ui_scale(cfg.get(_ui_scale.CONFIG_KEY)) is not None \
            if cfg is not None else False
    except Exception:
        ui_set = False
    return {
        "setting": info.get("setting") if info.get("setting") in _DISPLAY_SETTINGS else "auto",
        "profile": info.get("profile") if info.get("profile") in ("7", "10", "custom") else "custom",
        "width": int(info.get("width", 1024)),
        "height": int(info.get("height", 600)),
        "source": info.get("source") if info.get("source") in _DISPLAY_SOURCES else "default",
        "detected": detected,
        "explicit": info.get("explicit") is True,
        "explicit_ignored": info.get("explicit_ignored") is True,
        "aa_fit_default": aa_fit_default,
        "ui_scale": _ui_scale.ui_scale_from_config(cfg),
        "ui_scale_auto": not ui_set,
        "knob_panel": knob.get("present") is True,
        "knob_panel_setting": knob.get("setting") if knob.get("setting") in _knob_panel.SETTINGS
        else "auto",
        "knob_panel_reason": str(knob.get("reason") or "")[:16],
    }


def _available_languages() -> tuple:
    from src.dashboard.i18n import STRINGS
    return tuple(STRINGS)


def _books_revision(bus: Any) -> float:
    """Newest publish time of ``bt.contacts`` / ``bt.call_history`` (0.0 if
    neither was published). A cheap revision for the A8 lists."""
    newest = 0.0
    for topic in ("bt.contacts", "bt.call_history"):
        last = bus.get_last(topic) if bus is not None else None
        if last is not None and isinstance(last[1], (int, float)):
            newest = max(newest, float(last[1]))
    return round(newest, 3)


def _validate_config_update(data: Any) -> tuple[list[tuple[str, str, Any]], Optional[tuple[str, str]]]:
    """Validate a POST /api/config body.

    Returns ``(updates, error)``: ``updates`` is a list of
    ``(request_key, config_path, value)`` to apply; ``error`` is
    ``(request_key, message)`` for the first invalid field, in which case
    nothing may be applied (all-or-nothing). Unknown keys are ignored, as
    before.
    """
    if not isinstance(data, dict):
        return [], ("", "body must be a JSON object")
    updates: list[tuple[str, str, Any]] = []
    for key, config_key in _CONFIG_FIELDS:
        if key not in data:
            continue
        value = data[key]
        if key == "theme":
            if value not in _CONFIG_THEMES:
                return [], (key, f"theme must be one of {list(_CONFIG_THEMES)}")
        elif key == "a1_layout":
            if not isinstance(value, str) or value not in _CONFIG_A1_LAYOUTS:
                return [], (key, f"a1_layout must be one of {list(_CONFIG_A1_LAYOUTS)}")
        elif key == "language":
            languages = _available_languages()
            if value not in languages:
                return [], (key, f"language must be one of {list(languages)}")
        elif key == "speed_unit":
            if value not in _CONFIG_SPEED_UNITS:
                return [], (key, f"speed_unit must be one of {list(_CONFIG_SPEED_UNITS)}")
        elif key == "temp_unit":
            if value not in _CONFIG_TEMP_UNITS:
                return [], (key, f"temp_unit must be one of {list(_CONFIG_TEMP_UNITS)}")
        elif key == "brightness":
            # bool is an int subclass — True must not become brightness 1.
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
                return [], (key, "brightness must be an integer 0-100")
        elif key == "ui_scale":
            value = _ui_scale.parse_ui_scale(value)
            if value is None:
                return [], (key, f"ui_scale must be a number "
                                 f"{_ui_scale.UI_SCALE_MIN}-{_ui_scale.UI_SCALE_MAX}")
        elif key == "aa_auto_restart":
            if not isinstance(value, bool):
                return [], (key, "aa_auto_restart must be true or false")
        elif key == "brightness_backend":
            if not isinstance(value, str) or value not in _brightness.UI_BACKENDS:
                return [], (key, f"brightness_backend must be one of {list(_brightness.UI_BACKENDS)}")
        elif key == "brightness_mode":
            if not isinstance(value, str) or value not in _brightness.MODES:
                return [], (key, f"brightness_mode must be one of {list(_brightness.MODES)}")
        elif key == "brightness_boost":
            if isinstance(value, bool) or not isinstance(value, int) \
                    or not _brightness.BOOST_MIN <= value <= _brightness.BOOST_MAX:
                return [], (key, f"brightness_boost must be an integer "
                                 f"{_brightness.BOOST_MIN}..{_brightness.BOOST_MAX}")
        elif key == "brightness_osd_steps":
            value = _brightness.parse_osd_steps(value)
            if value is None:
                return [], (key, f"brightness_osd_steps must be 0 or an integer "
                                 f"{_brightness.OSD_STEPS_MIN}..{_brightness.OSD_STEPS_MAX}")
        elif key == "brightness_osd_key":
            if not isinstance(value, str) or value not in _brightness.OSD_KEYS:
                return [], (key, f"brightness_osd_key must be one of {list(_brightness.OSD_KEYS)}")
        elif key == "tyre_set":
            if not isinstance(value, str) or value not in _driver_hints.TYRES:
                return [], (key, "tyre_set must be winter or summer")
        elif key == "speed_warn_kmh":
            value = _driver_hints.clean_limit(value)
            if value is None:
                return [], (key, f"speed_warn_kmh must be 0 or an integer "
                                 f"{_driver_hints.LIMIT_MIN}-{_driver_hints.LIMIT_MAX}")
        elif key in ("voice_enabled", "voice_cat_weather", "voice_cat_traffic",
                     "voice_cat_system", "break_reminder"):
            if not isinstance(value, bool):
                return [], (key, f"{key} must be true or false")
        elif key == "voice_azure_voice":
            if value not in _tts.AZURE_VOICES:
                return [], (key, f"voice_azure_voice must be one of {list(_tts.AZURE_VOICES)}")
        elif key == "voice_volume":
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            if isinstance(value, bool) or not isinstance(value, int) \
                    or not _voice.VOLUME_MIN <= value <= _voice.VOLUME_MAX:
                return [], (key, f"voice_volume must be an integer "
                                 f"{_voice.VOLUME_MIN}-{_voice.VOLUME_MAX}")
        elif key == "aa_fit":
            if not isinstance(value, str) or value not in _CONFIG_AA_FITS:
                return [], (key, "aa_fit must be one of ['widescreen', 'stretch']")
            value = _CONFIG_AA_FITS[value]
        elif key == "aa_resolution":
            if not isinstance(value, str) or value not in _CONFIG_AA_RESOLUTIONS:
                return [], (key, f"aa_resolution must be one of {list(_CONFIG_AA_RESOLUTIONS)}")
        elif key == "aa_dpi":
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            low, high = _CONFIG_AA_DPI_RANGE
            if isinstance(value, bool) or not isinstance(value, int) \
                    or not low <= value <= high:
                return [], (key, f"aa_dpi must be an integer {low}-{high}")
        updates.append((key, config_key, value))
    return updates, None


#: Wi-Fi secrets that may be provided by /etc/bcm/bcm.env (SECRET_ENV_MAP).
_WIFI_SECRET_PATHS = ("wifi.password", "wifi.alfa_net.password")


def _unpersisted_wifi_secrets(cfg: Any) -> list[str]:
    """Wi-Fi secret paths changed at runtime that bcm.env overrides on restart.

    Never raises; a config object without the helper (tests, older code)
    simply reports none.
    """
    changed = getattr(cfg, "unpersisted_secret_changes", None)
    if not callable(changed):
        return []
    try:
        return [p for p in changed() if p in _WIFI_SECRET_PATHS]
    except Exception:
        log.debug("unpersisted_secret_changes failed", exc_info=True)
        return []


def _save_config(cfg: Any, what: str) -> bool:
    """Persist ``cfg`` to the local overlay; never raises.

    Returns True if the change is on disk. A save failure must not turn a
    successful in-memory change into an HTTP 500 or kill an event-bus
    callback — it is logged and reported as ``persisted: false``.
    """
    try:
        return bool(cfg.save())
    except Exception:
        log.exception("Saving config (%s) failed", what)
        return False


def _modules_restart_required(modules: list, changed: bool) -> bool:
    """True if any module's saved toggles differ from what is running now
    (``restart_pending`` from catalog_state). Without a boot snapshot
    (``restart_pending`` absent) a change just saved (``changed``) is
    assumed to need one, and a plain read says nothing is pending."""
    if any("restart_pending" not in m for m in modules):
        return changed
    return any(m["restart_pending"] for m in modules)


#: Minimum spacing of POST /api/phone_tether/retry (one nmcli attempt each).
_TETHER_RETRY_MIN_INTERVAL_S = 10.0
#: Minimum spacing of POST /api/phone/dial, per bucket: the kiosk on this
#: machine and "everyone else" are counted separately, so a client on the
#: network cannot keep the driver's own dialer (also for 112) at 429.
_DIAL_MIN_INTERVAL_S = 5.0
#: What a client that is not the kiosk may dial: a plain number, nothing
#: with ``*``/``#``. Those make the phone run MMI/supplementary-service codes
#: — ``*31*#112`` still calls 112 (Android dials what follows the caller-ID
#: code), ``**21*<number>#`` forwards every call permanently (also to a
#: premium-rate number), USSD codes reach the operator account.
_NETWORK_DIAL_RE = re.compile(r"^\+?[0-9]{3,20}$")


def _internet_summary(value: dict) -> dict:
    """The net_probe fields of a ``connected`` uplink state (car_phone /
    phone_tether): ``internet`` True/False/None (None = not checked),
    the interface holding the default route, the probe's error code."""
    internet = value.get("internet")
    route = value.get("route_iface")
    err = value.get("internet_error")
    return {
        "internet": internet if isinstance(internet, bool) else None,
        "route_iface": route if isinstance(route, str)
        and _net_probe.IFACE_RE.fullmatch(route) else "",
        "internet_error": err if isinstance(err, str) and err in _net_probe.ERRORS else "",
    }


_WEATHER_SOURCES = ("demo", "cache", "live")
_WEATHER_ERRORS = ("", "no_key", "http", "network", "bad_response")


def _ts(value: Any) -> Optional[float]:
    """An epoch timestamp from a state payload (finite, after 2001) or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or not 1e9 < value < 1e11:
        return None
    return float(value)


def _http_code(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or not 100 <= value <= 599:
        return None
    return value


_ALERT_KINDS = ("icing", "snow", "rain", "storm", "wind", "fog")
_ALERT_SEVERITIES = ("info", "warning", "danger")
_ALERTS_MAX = 6


def _weather_alerts_summary(value: Any, now: Optional[float] = None) -> Optional[list]:
    """``weather.alert`` (src/weather/weather_alerts.py) → what A4 and the
    top bar show. None = the module does not run (nothing published).
    Re-validated here because the bus may carry anything: known kind and
    severity only, texts cleaned and cut (the UI escapes them as well),
    expired entries dropped (the module may have stopped re-evaluating)."""
    if not isinstance(value, list):
        return None
    now = time.time() if now is None else now
    out = []
    for item in value:
        if not isinstance(item, dict):
            continue
        kind, sev = item.get("kind"), item.get("severity")
        until = _ts(item.get("valid_until"))
        if kind not in _ALERT_KINDS or sev not in _ALERT_SEVERITIES \
                or until is None or until < now:
            continue
        out.append({"kind": kind, "severity": sev,
                    "title": _clean_text(item.get("title"), 60),
                    "text": _clean_text(item.get("text"), 200),
                    "where": _clean_text(item.get("where"), 20),
                    "valid_until": until})
        if len(out) >= _ALERTS_MAX:
            break
    return out


_TRAFFIC_KINDS = ("other", "accident", "jam", "lane", "closed", "works", "wind", "flood")
_TRAFFIC_STATES = ("no_key", "idle", "driving", "no_heading", "backoff", "budget")
_TRAFFIC_MAX = 8


def _traffic_alerts_summary(alerts: Any, status: Any,
                            now: Optional[float] = None) -> Optional[dict]:
    """``traffic.alert`` + ``traffic.status`` (src/trip/traffic_alerts.py)
    → the route screen's live list. None = the module does not run (no
    status published). Re-validated because the bus may carry anything:
    known kinds only, numbers bounded, texts cleaned and cut (the UI
    escapes them as well), expired entries dropped. The status carries
    counts and codes only — never the key."""
    if not isinstance(status, dict):
        return None
    now = time.time() if now is None else now
    items = []
    for item in alerts if isinstance(alerts, list) else []:
        if not isinstance(item, dict) or item.get("kind") not in _TRAFFIC_KINDS:
            continue
        until = _ts(item.get("valid_until"))
        dist = item.get("distance_km")
        if until is None or until < now or isinstance(dist, bool) \
                or not isinstance(dist, (int, float)) or not 0 <= dist <= 100:
            continue
        delay = item.get("delay_min")
        items.append({"kind": item["kind"],
                      "title": _clean_text(item.get("title"), 60),
                      "text": _clean_text(item.get("text"), 200),
                      "distance_km": round(float(dist), 1),
                      "delay_min": delay if isinstance(delay, int) and not isinstance(delay, bool)
                      and 0 <= delay <= 1440 else None,
                      "on_route": item.get("on_route") is True})
        if len(items) >= _TRAFFIC_MAX:
            break

    def _int(v, hi):
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None

    err = status.get("error")
    error = None
    if isinstance(err, dict) and err.get("result") in ("http", "network", "bad_response"):
        error = {"service": "tomtom", "result": err["result"],
                 "http_code": _http_code(err.get("http_code"))}
    state = status.get("state")
    poll = status.get("poll_min")
    return {
        "items": items,
        "state": state if state in _TRAFFIC_STATES else "idle",
        "mode": status.get("mode") if status.get("mode") in ("route", "guided", "learned", "ahead") else "",
        "used": _int(status.get("used"), 1_000_000),
        "budget": _int(status.get("budget"), 1_000_000),
        "poll_min": float(poll) if isinstance(poll, (int, float)) and not isinstance(poll, bool)
        and 0 < poll <= 1440 else None,
        "last_ok": _ts(status.get("last_ok")),
        "backoff_until": _ts(status.get("backoff_until")),
        "error": error,
    }


#: An outside-temperature sensor reading older than this is not shown.
EXT_TEMP_SENSOR_FRESH_S = 300.0


def _ext_temp(sensor_last: Any, weather_current: Any, weather_status: Any,
              now: float) -> tuple[Optional[float], str]:
    """The top bar's outside temperature → ``(°C, source)``.

    ``sensor``: a fresh ``env.temperature`` (DS18B20, modules.environment);
    else ``weather``: the current OpenWeatherMap temperature, but only when
    ``weather.status`` says the data is real (live / cache) — never the demo
    values; else ``(None, "")`` and the bar shows "--".
    """
    def num(v: Any) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or not -60 <= v <= 70:
            return None
        return float(v)

    if isinstance(sensor_last, tuple) and len(sensor_last) == 2:
        value, ts = sensor_last
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) \
                and 0 <= now - ts <= EXT_TEMP_SENSOR_FRESH_S and num(value) is not None:
            return num(value), "sensor"
    if isinstance(weather_status, dict) and weather_status.get("source") in ("live", "cache") \
            and isinstance(weather_current, dict):
        t = num(weather_current.get("temp"))
        if t is not None:
            return t, "weather"
    return None, ""


def _weather_status_summary(value: Any) -> Optional[dict]:
    """``weather.status`` → what the weather screen / Settings show:
    where the data comes from (demo/cache/live) and the last error code.
    None = the weather module does not run (nothing published)."""
    if not isinstance(value, dict):
        return None
    source = value.get("source")
    err = value.get("last_error")
    return {
        "source": source if source in _WEATHER_SOURCES else "demo",
        "last_ok_ts": _ts(value.get("last_ok_ts")),
        "last_attempt_ts": _ts(value.get("last_attempt_ts")),
        "last_error": err if err in _WEATHER_ERRORS else "",
        "http_code": _http_code(value.get("http_code")),
        "key_set": value.get("key_set") is True,
    }


#: Minimum spacing of POST /api/voice/test (one fixed phrase each; the
#: music is ducked while it plays — a stuck finger must not keep it down).
_VOICE_TEST_MIN_INTERVAL_S = 8.0
#: Minimum spacing of POST /api/net/test (each one costs one request per
#: configured service from the free plans' daily quota).
_NET_TEST_MIN_INTERVAL_S = 10.0
#: POST / DELETE of /api/fuel/refuel: one per this many seconds (a double
#: tap on "Zapisz" must not store the refuel twice).
_FUEL_MIN_INTERVAL_S = 3.0
_FUEL_MAX_BODY = 2048
#: POST /api/brightness/osd_home: each one sweeps the panel's backlight.
_OSD_HOME_MIN_INTERVAL_S = 10.0
#: Error codes of the gauge calibration routes the screen translates.
_GAUGE_ERRORS = ("bad_point", "bad_action", "no_reading", "no_ambient", "not_monotonic",
                 "implausible", "low_ratio", "not_cold")
_FUEL_STATUSES = ("empty", "need_first_full", "need_second_full", "manual", "no_distance",
                  "intervals_skipped", "ecu", "ok")
_FUEL_SOURCES = ("odometer", "ecu", "gps", "none")
#: Where "od pełna" comes from (fuel_log.KM_SINCE_SOURCES) and the
#: consumption the estimate uses — fixed codes the screen maps to labels.
_FUEL_KM_SOURCES = ("odometer", "odometer+gps", "odometer+ecu", "gps", "ecu", "none")
_FUEL_CONS_SOURCES = ("measured", "ecu", "manual")


def _fuel_num(value: Any, lo: float, hi: float, places: int = 2) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value) or not lo <= value <= hi:
        return None
    return round(value, places)


def _fuel_refuel_json(r: Any) -> Optional[dict]:
    """One refuel (fuel.stats ``recent`` / FuelLog.list_refuels) → numbers
    and flags only. Never the position or the note text (the API and the
    payload reach the network in readonly/tracking mode)."""
    if not isinstance(r, dict):
        return None
    rid = r.get("id")
    if isinstance(rid, bool) or not isinstance(rid, int) or rid < 1:
        return None
    out = {"id": rid, "ts": _fuel_num(r.get("ts"), 0, 1e11, 0),
           "litres": _fuel_num(r.get("litres"), 0, 1000),
           "price_per_l": _fuel_num(r.get("price_per_l"), 0, 1000, 3),
           "odometer_km": _fuel_num(r.get("odometer_km"), 0, 1e7, 1),
           "full": r.get("full") is True, "interval": None}
    iv = r.get("interval")
    if isinstance(iv, dict):
        out["interval"] = {
            "km": _fuel_num(iv.get("km"), 0, 1e6, 1),
            "l100": _fuel_num(iv.get("l100"), 0, 1000),
            "cost": _fuel_num(iv.get("cost"), 0, 1e6),
            "litres": _fuel_num(iv.get("litres"), 0, 1e4),
            "source": iv.get("source") if iv.get("source") in _FUEL_SOURCES else "none",
            "usable": iv.get("usable") is True,
        }
    return out


def _fuel_last_reading(r: Any) -> Optional[dict]:
    """fuel.stats ``last_reading`` → {id, km, ts} (numbers only) or None."""
    if not isinstance(r, dict):
        return None
    rid = r.get("id")
    km = _fuel_num(r.get("km"), 0, 1e7, 1)
    if isinstance(rid, bool) or not isinstance(rid, int) or rid < 1 or km is None:
        return None
    return {"id": rid, "km": km, "ts": _fuel_num(r.get("ts"), 0, 1e11, 0)}


def _fuel_stretch(s: Any) -> Optional[dict]:
    """Road the engine ECU measured (``ecu_recent`` / ``ecu_since_refuel``)
    → ``{km, litres, l100}``, or None."""
    if not isinstance(s, dict):
        return None
    km, litres = _fuel_num(s.get("km"), 0, 1e6, 1), _fuel_num(s.get("litres"), 0, 1e5)
    if km is None or litres is None:
        return None
    return {"km": km, "litres": litres, "l100": _fuel_num(s.get("l100"), 0, 100)}


def _climate_json(c: Any) -> Optional[dict]:
    """``fuel.stats`` ``climate`` (consumption with and without A/C)."""
    if not isinstance(c, dict):
        return None
    out = {k: _fuel_num(c.get(k), 0, 1e6, 1) for k in ("km_on", "km_off")}
    if None in out.values():
        return None
    return {**out, "with": _fuel_num(c.get("with"), 0, 100),
            "without": _fuel_num(c.get("without"), 0, 100),
            "diff": _fuel_num(c.get("diff"), -100, 100)}


def _service_plan_summary(value: Any) -> dict:
    """``service.plan`` → A5's tile and form, numbers and fixed codes only."""
    value = value if isinstance(value, dict) else {}
    items = []
    for i in value.get("items") if isinstance(value.get("items"), list) else []:
        if not isinstance(i, dict) or i.get("id") not in _service_plan.ITEMS \
                or i.get("level") not in ("ok", "soon", "over"):
            continue
        entry = {"id": i["id"], "level": i["level"], "by": "km" if i.get("by") == "km" else "days",
                 "km_left": _fuel_num(i.get("km_left"), -1e7, 1e7, 0),
                 "days_left": _fuel_num(i.get("days_left"), -1e5, 1e5, 0),
                 "last_km": _fuel_num(i.get("last_km"), 0, 1e7, 0),
                 "last_ts": _fuel_num(i.get("last_ts"), 0, 1e11, 0),
                 "every_km": _fuel_num(i.get("every_km"), 0, 1e7, 0),
                 "every_months": _fuel_num(i.get("every_months"), 0, 1e4, 0)}
        if None not in (entry["days_left"], entry["last_km"], entry["last_ts"],
                        entry["every_km"], entry["every_months"]):
            items.append(entry)
    return {"odometer": _fuel_num(value.get("odometer"), 0, 1e7, 0), "items": items}


def _engine_alerts_json(value: Any) -> list:
    """``engine.alerts`` (src/obd/engine_watch.py) for A5's alert chip."""
    return [{"severity": "danger" if a.get("severity") == "danger" else "warning",
             "title": _clean_text(a.get("title"), 80), "desc": _clean_text(a.get("desc"), 200)}
            for a in (value if isinstance(value, list) else [])[:10] if isinstance(a, dict)]


def _fuel_log_summary(config: Any, stats: Any) -> dict:
    """``fuel.stats`` → what A3 shows (``data.fuel_log``).

    ``enabled``: modules.fuel_log; ``running``: the module published stats.
    Numbers are range-checked, texts are fixed codes — the screen builds
    every string itself.
    """
    enabled = bool(config is not None and config.get("modules.fuel_log", False) is True)
    if not isinstance(stats, dict):
        # The stored manual value even without the module: Settings must
        # show it, or "Zapisz" on the empty field would clear it.
        manual = None
        if config is not None:
            manual = _fuel_num(_fuel_log.parse_manual_l100(
                config.get("fuel_log.manual_l100", None))[0], 2, 30)
        return {"enabled": enabled, "running": False, "manual_l100": manual}
    cal = stats.get("calibration") if isinstance(stats.get("calibration"), dict) else {}
    lo = stats.get("last_odometer") if isinstance(stats.get("last_odometer"), dict) else {}
    raw_recent = stats.get("recent") if isinstance(stats.get("recent"), list) else []
    recent = [x for x in (_fuel_refuel_json(r) for r in raw_recent[:5]) if x is not None]
    status = stats.get("status")
    hint = stats.get("status_hint")
    stale_reason = stats.get("km_since_stale_reason")
    return {
        "enabled": enabled, "running": True,
        "status": status if status in _FUEL_STATUSES else "empty",
        "status_hint": hint if hint in ("no_distance", "intervals_skipped") else None,
        "count": int(stats["count"]) if isinstance(stats.get("count"), int)
        and not isinstance(stats.get("count"), bool) else 0,
        "avg_l100_last": _fuel_num(stats.get("avg_l100_last"), 0, 100),
        "avg_l100_overall": _fuel_num(stats.get("avg_l100_overall"), 0, 100),
        "cost_per_100km": _fuel_num(stats.get("cost_per_100km"), 0, 10000),
        "km_since_full": _fuel_num(stats.get("km_since_full"), 0, 1e6, 1),
        "litres_used_est": _fuel_num(stats.get("litres_used_est"), 0, 1e4, 1),
        "fuel_left_est_l": _fuel_num(stats.get("fuel_left_est_l"), 0, 1e3, 1),
        "est_range_km": _fuel_num(stats.get("est_range_km"), 0, 1e5, 0),
        "tank_capacity_l": _fuel_num(stats.get("tank_capacity_l"), 0, 1e3, 1),
        "reserve_l": _fuel_num(stats.get("reserve_l"), 0, 500, 1),
        "in_reserve": stats.get("in_reserve") is True,
        "range_to_reserve_km": _fuel_num(stats.get("range_to_reserve_km"), 0, 1e5, 0),
        "avg_l100_effective": _fuel_num(stats.get("avg_l100_effective"), 0, 100),
        "consumption_source": stats.get("consumption_source")
        if stats.get("consumption_source") in _FUEL_CONS_SOURCES else None,
        "consumption_blend": stats.get("consumption_blend") is True,
        "ecu_l100": _fuel_num(stats.get("ecu_l100"), 0, 100),
        "ecu_recent": _fuel_stretch(stats.get("ecu_recent")),
        "ecu_since_refuel": _fuel_stretch(stats.get("ecu_since_refuel")),
        "climate": _climate_json(stats.get("climate")),
        "manual_l100": _fuel_num(stats.get("manual_l100"), 0, 100),
        "km_since_source": stats.get("km_since_source")
        if stats.get("km_since_source") in _FUEL_KM_SOURCES else "none",
        "km_since_as_of": _fuel_num(stats.get("km_since_as_of"), 0, 1e11, 0),
        "km_since_stale": stats.get("km_since_stale") is True,
        "km_since_stale_reason": stale_reason
        if stale_reason in _fuel_log.STALE_REASONS else None,
        "last_odometer": ({"km": _fuel_num(lo.get("km"), 0, 1e7, 1),
                           "ts": _fuel_num(lo.get("ts"), 0, 1e11, 0)}
                          if _fuel_num(lo.get("km"), 0, 1e7, 1) is not None else None),
        "odometer_now_est": _fuel_num(stats.get("odometer_now_est"), 0, 1e7, 0),
        "last_reading": _fuel_last_reading(stats.get("last_reading")),
        "calibration": {"factor": _fuel_num(cal.get("factor"), 0, 10, 4),
                        "samples": cal.get("samples") if isinstance(cal.get("samples"), int)
                        and not isinstance(cal.get("samples"), bool) else 0},
        "gps_available": stats.get("gps_available") is True,
        "read_only": stats.get("read_only") is True,
        "recent": recent,
    }



# A1 side bars (fuel left, engine temperature right). A reading counts only
# while it is fresh: the bus keeps the last value forever, and a bar frozen at
# the level from before the sensor dropped out lies to the driver.
A1_FUEL_FRESH_S = 120.0
A1_COOLANT_FRESH_S = 60.0
#: The gauge tap reports every 2 s: a value older than this is a lost link.
A1_GAUGE_FRESH_S = 15.0


#: A1 bar colour zones (config ``a1_gauges.*``), used when a value is
#: missing or invalid. Coolant °C for the 1.9 JTD (thermostat ~88 °C); the
#: 100/105 pair matches the A5 service card (components/live.js JUDGE).
A1_ZONE_DEFAULTS: dict = {
    "fuel_amber_margin_pct": 12.0,       # amber up to reserve + this
    "coolant_cold_below_c": 60.0,        # blue
    "coolant_warming_below_c": 80.0,     # cyan
    "coolant_warn_above_c": 100.0,       # amber
    "coolant_hot_above_c": 105.0,        # red + pulsing icon
}


def a1_gauge_zones(config: Any) -> dict:
    """Colour thresholds of the A1 bars from ``a1_gauges.*`` in the config.

    Returns ``{"fuel_amber_margin_pct", "coolant_cold_below_c", ...}`` as
    floats. Any value that is not a number (bools included), out of range
    (margin 0–40 points, coolant -20–140 °C) or a coolant set that is not
    strictly increasing (cold < warming < warn < hot) → all defaults, with a
    warning, so one typo never leaves the bars half-configured.
    """
    out = dict(A1_ZONE_DEFAULTS)
    if config is None:
        return out
    keys = {
        "fuel_amber_margin_pct": ("a1_gauges.fuel.amber_margin_pct", 0.0, 40.0),
        "coolant_cold_below_c": ("a1_gauges.coolant.cold_below_c", -20.0, 140.0),
        "coolant_warming_below_c": ("a1_gauges.coolant.warming_below_c", -20.0, 140.0),
        "coolant_warn_above_c": ("a1_gauges.coolant.warn_above_c", -20.0, 140.0),
        "coolant_hot_above_c": ("a1_gauges.coolant.hot_above_c", -20.0, 140.0),
    }
    try:
        raw = {name: config.get(path, None) for name, (path, _lo, _hi) in keys.items()}
    except Exception:
        return out
    bad = []
    for name, (path, lo, hi) in keys.items():
        v = raw[name]
        if v is None:
            continue                      # not set: keep the default
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or not lo <= v <= hi:
            bad.append(f"{path}={v!r}")
            continue
        out[name] = float(v)
    order = [out["coolant_cold_below_c"], out["coolant_warming_below_c"],
             out["coolant_warn_above_c"], out["coolant_hot_above_c"]]
    if not bad and any(a >= b for a, b in zip(order, order[1:])):
        bad.append("a1_gauges.coolant: progi muszą rosnąć (cold < warming < warn < hot)")
    if bad:
        log.warning("a1_gauges: nieprawidłowe progi (%s) — przyjmuję domyślne", "; ".join(bad))
        return dict(A1_ZONE_DEFAULTS)
    return out


#: Spalanie przyjmowane do zasięgu na A1, gdy BCM nie ma żadnego lepszego
#: (brak średniej z dziennika tankowań, brak ręcznego spalania i komputera
#: trasy): Alfa 156 1.9 JTD 8V w cyklu mieszanym ~6–7 l/100 km — bierzemy
#: 7,0 (jak planer tras, route_planner.DEFAULT_L100), bo zasięg zawyżony
#: jest gorszy niż zaniżony. Zmiana: ``a1_gauges.fuel.default_l100``
#: (3–20 l/100 km) w config/local.yaml.
A1_RANGE_DEFAULT_L100 = 7.0
A1_RANGE_L100_CFG = (3.0, 20.0)
#: Zasięg zaokrąglany do tylu km — dokładniej i tak nie wiadomo (spalanie
#: zależy od jazdy), a skaczące jedności tylko rozpraszają.
A1_RANGE_STEP_KM = 10
#: Średnie spalanie spoza tego zakresu to błąd pomiaru, nie jazda.
A1_RANGE_L100_MIN, A1_RANGE_L100_MAX = 2.0, 30.0
#: Źródła spalania dla zasięgu (stałe kody, ekran ich nie tłumaczy).
A1_RANGE_BASES = ("log", "ecu", "manual", "trip", "default")


def a1_fuel_default_l100(config: Any) -> float:
    """``a1_gauges.fuel.default_l100`` (3–20 l/100 km), else
    :data:`A1_RANGE_DEFAULT_L100`; a bad value is logged and ignored."""
    if config is None:
        return A1_RANGE_DEFAULT_L100
    try:
        v = config.get("a1_gauges.fuel.default_l100", None)
    except Exception:
        return A1_RANGE_DEFAULT_L100
    if v is None:
        return A1_RANGE_DEFAULT_L100
    lo, hi = A1_RANGE_L100_CFG
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or not lo <= v <= hi:
        log.warning("a1_gauges.fuel.default_l100=%r poza %g–%g — przyjmuję %g",
                    v, lo, hi, A1_RANGE_DEFAULT_L100)
        return A1_RANGE_DEFAULT_L100
    return float(v)


def _a1_l100(v: Any) -> Optional[float]:
    """A plausible l/100 km figure or None (bools, NaN, out of range)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v) if A1_RANGE_L100_MIN <= v <= A1_RANGE_L100_MAX else None


def a1_fuel_range(litres: Any, fuel_log: Any, trip_l100: Any = None,
                  default_l100: float = A1_RANGE_DEFAULT_L100) -> dict:
    """Range in km under the A1 fuel gauge: ``litres`` left / consumption.

    Consumption, best first (``basis``):

    - ``log``: the refuel log's measured average (``avg_l100_effective``
      with ``consumption_source`` "measured" — all usable full-to-full
      intervals, i.e. the long-term figure; src/trip/fuel_log.py);
    - ``ecu``: the same field from the engine ECU's injected fuel;
    - ``manual``: the driver's own l/100 (``fuel_log.manual_l100``, Settings
      / A3 "Spalanie"), also while the log module is off;
    - ``trip``: the trip computer's running average (``trip.avg_consumption``
      — OBD, or gps_trip_feed) — short-term, so only after the two above;
    - ``default``: ``default_l100`` (config ``a1_gauges.fuel.default_l100``).

    Returns ``{"range_km", "range_basis", "range_l100"}``; all None without
    litres. ``range_km`` is rounded to :data:`A1_RANGE_STEP_KM` (to empty,
    not to the reserve — the A1 bar shows the reserve itself).
    """
    none = {"range_km": None, "range_basis": None, "range_l100": None}
    if isinstance(litres, bool) or not isinstance(litres, (int, float)) \
            or not math.isfinite(litres) or litres < 0:
        return none
    l100, basis = None, None
    fl = fuel_log if isinstance(fuel_log, dict) else {}
    if fl.get("running") is True and fl.get("consumption_source") == "measured":
        l100, basis = _a1_l100(fl.get("avg_l100_effective")), "log"
        if l100 is None:
            l100 = _a1_l100(fl.get("avg_l100_overall"))
    elif fl.get("running") is True and fl.get("consumption_source") == "ecu":
        l100, basis = _a1_l100(fl.get("avg_l100_effective")), "ecu"
    if l100 is None:
        manual = fl.get("avg_l100_effective") if fl.get("running") is True \
            and fl.get("consumption_source") == "manual" else fl.get("manual_l100")
        l100, basis = _a1_l100(manual), "manual"
    if l100 is None:
        l100, basis = _a1_l100(trip_l100), "trip"
    if l100 is None:
        l100, basis = _a1_l100(default_l100) or A1_RANGE_DEFAULT_L100, "default"
    km = litres / l100 * 100.0
    step = A1_RANGE_STEP_KM
    return {"range_km": int(math.floor(km / step + 0.5)) * step, "range_basis": basis,
            "range_l100": round(l100, 1)}


def _a1_gauges(fuel_last: Any, coolant_last: Any, simulation: bool,
               fuel_log: Any, now: float, reserve_pct: Optional[float] = None,
               coolant_gauge_last: Any = None, coolant_gauge_state: Any = None,
               zones: Optional[dict] = None, tank_l: Optional[float] = None,
               trip_l100: Any = None,
               default_l100: float = A1_RANGE_DEFAULT_L100) -> dict:
    """The A1 side bars → ``data.a1_gauges``.

    ``fuel_last``/``coolant_last`` are ``EventBus.get_last()`` results
    (``(value, epoch)`` or None). Sources, as fixed codes the screen maps to
    labels:

    - ``sensor``: a fresh ``obd.*`` value (fuel sender / K-Line);
    - ``demo``: the same topic while ``system.simulation`` is on — the
      DemoDataGenerator publishes it, so the bar says so;
    - ``estimate`` (fuel only): litres left after the last full tank from
      the refuel log (``fuel.stats``), as a % of the tank;
    - ``stale`` (fuel only): the log cannot tell the km since the last full
      fill (GPS 0 km for hours, no odometer reading) — the bar shows "?";
    - ``none``: no source. Never the payload's old defaults (fuel 50 %,
      coolant 0 °C), which looked like real readings.

    ``reserve_pct``: the reserve (fuel_sender.reserve_litres of the tank,
    Alfa 156: 8 of 63 l ≈ 13 %) — the bar's red zone and tick. None = the
    screen's own 15 %.

    ``zones``: ``a1_gauge_zones()`` (None = its defaults). Adds
    ``fuel["amber_pct"]`` (reserve + margin: amber below it, green above)
    and ``coolant["zones"]`` = ``{cold, warming, warn, hot}`` in °C.

    Coolant: ``obd.coolant_temp`` (K-Line) when fresh, else
    ``coolant_gauge_last`` (``vehicle.coolant_temp`` from the gauge tap,
    src/vehicle/coolant_gauge.py) → source ``gauge``, with ``approx`` True
    while only one calibration point exists.

    Fuel range (``a1_fuel_range``): ``range_km`` / ``range_basis`` /
    ``range_l100`` from the litres left — the sensor % of the tank
    (``tank_capacity_l`` of the refuel log, else ``tank_l``, else 63 l) or
    the log's estimate — and the best consumption figure (``trip_l100`` =
    ``trip.avg_consumption``, ``default_l100`` = config). ``range_approx``
    is True when the litres are an estimate or the consumption is only the
    default. All None (and approx False) without fuel data or when stale.
    """
    def _fresh(last: Any, max_age: float, lo: float, hi: float) -> Optional[float]:
        if not isinstance(last, tuple) or len(last) != 2:
            return None
        value, ts = last
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or not lo <= value <= hi:
            return None
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
                or not 0 <= now - ts <= max_age:
            return None
        return float(value)

    live = "demo" if simulation else "sensor"
    fuel: dict = {"source": "none", "pct": None, "litres": None}
    pct = _fresh(fuel_last, A1_FUEL_FRESH_S, 0, 100)
    if pct is not None:
        fuel = {"source": live, "pct": round(pct), "litres": None}
    elif isinstance(fuel_log, dict) and fuel_log.get("running") is True \
            and fuel_log.get("km_since_stale") is True:
        # GPS gave nothing for hours and no odometer reading: the bar says
        # "?" instead of a full tank it cannot know.
        # ``reason`` (fixed code): "no_fill_odometer" cannot be fixed by
        # a "Licznik" reading, so the bar must not ask for one.
        reason = fuel_log.get("km_since_stale_reason")
        fuel = {"source": "stale", "pct": None, "litres": None,
                "reason": reason if reason in _fuel_log.STALE_REASONS else "no_gps"}
    elif isinstance(fuel_log, dict) and fuel_log.get("running") is True:
        left = fuel_log.get("fuel_left_est_l")
        tank = fuel_log.get("tank_capacity_l")
        if isinstance(left, (int, float)) and isinstance(tank, (int, float)) \
                and not isinstance(left, bool) and not isinstance(tank, bool) and tank > 0:
            est = max(0.0, min(100.0, 100.0 * left / tank))
            fuel = {"source": "estimate", "pct": round(est), "litres": round(left, 1)}

    rp = reserve_pct
    fuel["reserve_pct"] = (round(float(rp), 1) if isinstance(rp, (int, float))
                           and not isinstance(rp, bool) and math.isfinite(rp)
                           and 0 <= rp <= 50 else None)

    coolant: dict = {"source": "none", "c": None}
    temp = _fresh(coolant_last, A1_COOLANT_FRESH_S, -40, 150)
    if temp is not None:
        coolant = {"source": live, "c": round(temp)}
    else:
        gtemp = _fresh(coolant_gauge_last, A1_GAUGE_FRESH_S, -40, 150)
        if gtemp is not None:
            cal = coolant_gauge_state.get("calibration") \
                if isinstance(coolant_gauge_state, dict) else None
            coolant = {"source": "gauge", "c": round(gtemp), "approx": cal != "full"}

    litres: Optional[float] = None
    if fuel["source"] in ("sensor", "demo") and pct is not None:
        tank = fuel_log.get("tank_capacity_l") if isinstance(fuel_log, dict) else None
        if isinstance(tank, bool) or not isinstance(tank, (int, float)) \
                or not math.isfinite(tank) or tank <= 0:
            tank = tank_l
        if isinstance(tank, bool) or not isinstance(tank, (int, float)) \
                or not math.isfinite(tank) or tank <= 0:
            tank = _fuel_log.DEFAULT_TANK_L
        litres = tank * pct / 100.0
        # Shown in the A1 dial's readout ("62 % · 39 l"): the litres the
        # range is computed from, so the two numbers always agree.
        fuel["litres"] = round(litres, 1)
    elif fuel["source"] == "estimate":
        litres = fuel["litres"]
    fuel.update(a1_fuel_range(litres, fuel_log, trip_l100, default_l100))
    fuel["range_approx"] = fuel["range_km"] is not None and (
        fuel["source"] == "estimate" or fuel["range_basis"] == "default")

    z = zones if isinstance(zones, dict) else A1_ZONE_DEFAULTS
    low = fuel["reserve_pct"] if fuel["reserve_pct"] is not None else 15.0
    fuel["amber_pct"] = round(low + z["fuel_amber_margin_pct"], 1)
    coolant["zones"] = {"cold": z["coolant_cold_below_c"], "warming": z["coolant_warming_below_c"],
                        "warn": z["coolant_warn_above_c"], "hot": z["coolant_hot_above_c"]}
    return {"fuel": fuel, "coolant": coolant}


# A5 (Serwis) and A7 (Osiągi): one entry per reading, (bus topics in order of
# preference, source code, max age in s, valid range). An entry is shown only
# while its newest topic value is fresh and in range; otherwise it is None and
# the screen says "brak danych" — never the payload's old placeholders
# (12.6 V, 2.4 bar tyres, 4500 km to service, "All OK").
_LIVE_SPECS: dict[str, tuple[tuple[tuple[str, str], ...], float, float, float]] = {
    # OBD first; the gauge tap (src/vehicle/coolant_gauge.py) until then.
    "coolant": ((("obd.coolant_temp", "obd"), ("vehicle.coolant_temp", "gauge")), 60.0, -40, 150),
    "battery_v": ((("battery.voltage", "batt"), ("arduino.battery_voltage", "batt"),
                   ("obd.battery_voltage", "obd")), 60.0, 5, 20),
    "intake": ((("obd.intake_air_temp", "obd"),), 60.0, -40, 150),
    "fuel_flow": ((("obd.fuel_rate", "obd"),), 10.0, 0, 60),
    "oil_pressure": ((("obd.oil_pressure", "obd"),), 60.0, 0, 15),
    "rpm": ((("obd.rpm", "obd"),), 10.0, 0, 9000),
    "boost": ((("obd.boost", "obd"),), 10.0, -1, 4),
    # OBD speed when the K-Line works, else the phone's GPS.
    "speed": ((("obd.speed", "obd"), ("gps.speed", "gps")), 10.0, 0, 330),
    "oil_level": ((("service.oil_level", "service"),), 3600.0, 0, 100),
    "service_km": ((("service.km_remaining", "service"),), 86400.0, -100000, 100000),
}


def _live_metrics(get_last: Callable[[str], Any], simulation: bool, now: float) -> dict:
    """``data.live`` for A5 / A7: ``{name: {"v": number, "src": code} | None}``.

    ``get_last`` is ``EventBus.get_last``. While ``system.simulation`` is on
    the DemoDataGenerator publishes the obd.* topics, so those are marked
    ``demo``. Extra entries: ``tpms`` (four pressures, all plausible),
    ``g_h`` (horizontal g from the phone, only with a calibrated mount),
    ``timer_last`` / ``boost_peak`` (src/performance/timer.py results).
    """
    def fresh(topic: str, max_age: float) -> Any:
        last = get_last(topic)
        if not isinstance(last, tuple) or len(last) != 2:
            return None
        value, ts = last
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
                or not 0 <= now - ts <= max_age:
            return None
        return value

    def num(value: Any, lo: float, hi: float) -> Optional[float]:
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or not lo <= value <= hi:
            return None
        return float(value)

    out: dict[str, Any] = {}
    for name, (topics, max_age, lo, hi) in _LIVE_SPECS.items():
        out[name] = None
        for topic, src in topics:
            v = num(fresh(topic, max_age), lo, hi)
            if v is not None:
                out[name] = {"v": round(v, 2),
                             "src": "demo" if simulation and src == "obd" else src}
                break

    tp = fresh("service.tpms_pressures", 600.0)
    vals = [num(p, 0.5, 5.0) for p in tp] if isinstance(tp, (list, tuple)) and len(tp) == 4 else []
    out["tpms"] = ({"v": [round(p, 2) for p in vals], "src": "tpms"}
                   if vals and all(p is not None for p in vals) else None)

    g = fresh("phone.g_force", 5.0)
    gh = num(g.get("peak_h_g"), 0, 16) if isinstance(g, dict) and g.get("calib_ok") is True else None
    out["g_h"] = {"v": round(gh, 2), "src": "phone"} if gh is not None else None

    # Results, not readings: kept until the next run (no freshness limit).
    last = get_last("performance.timer_result")
    t = num(last[0], 1, 120) if isinstance(last, tuple) and len(last) == 2 else None
    src = get_last("performance.timer_source")
    src = "obd" if isinstance(src, tuple) and src and src[0] == "obd" else "gps"
    out["timer_last"] = {"v": round(t, 1), "src": "demo" if simulation and src == "obd" else src} \
        if t is not None else None
    peak = fresh("performance.boost_peak", 86400.0)
    pb = num(peak, 0, 4)
    out["boost_peak"] = ({"v": round(pb, 2), "src": "demo" if simulation else "obd"}
                         if pb is not None and pb > 0 else None)
    return out


def _net_diag_summary(config: Any, tether: Optional[dict], car: Optional[dict],
                      test_running: bool, last_test_at: Optional[float]) -> Optional[dict]:
    """The Settings row "Internet i usługi" (modules.net_diag).

    Keys only as presence booleans — the payload is visible from the network
    in ``readonly`` mode, and a key never leaves the process anyway.
    ``uplink.kind``: which uplink holds the default route (usb = the car
    phone's cable, bt = the phone's Bluetooth PAN, other = anything else,
    none = no default route, '' = not known yet).
    """
    if config is None or config.get("modules.net_diag", False) is not True:
        return None
    probe = _net_probe.shared_probe().last
    car_up = isinstance(car, dict) and car.get("state") == "connected"
    bt_up = isinstance(tether, dict) and tether.get("state") == "connected"
    if isinstance(probe, dict):
        # The probe only runs while a phone uplink is connected (or on
        # "Test"), and its result never expires on its own. After the phone
        # is unplugged the old "rndis0 · internet: tak" would stay on the
        # very row meant to diagnose "no internet". Drop it when it is old
        # AND no phone uplink is connected any more. While one is connected
        # its module keeps re-probing (also when another interface holds
        # the route — the "route_other" case), so a long check_sec cannot
        # make the row flicker to "unknown" between probes.
        checked = _ts(probe.get("checked_at"))
        too_old = checked is None or \
            time.time() - checked > 2 * _net_probe.MIN_INTERVAL_S
        if too_old and not (car_up or bt_up):
            probe = None
    probe_out = None
    route_iface = ""
    if isinstance(probe, dict):
        route_iface = probe.get("iface") if isinstance(probe.get("iface"), str) \
            and _net_probe.IFACE_RE.fullmatch(probe.get("iface")) else ""
        err = probe.get("error")
        probe_out = {"ok": probe.get("ok") is True, "iface": route_iface,
                     "dns_ok": probe.get("dns_ok") is True,
                     "https_ok": probe.get("https_ok") is True,
                     "error": err if err in _net_probe.ERRORS else "",
                     "checked_at": _ts(probe.get("checked_at"))}
    kind = ""
    iface = route_iface
    if probe_out is not None:
        if not route_iface:
            kind = "none"
        elif car_up and car.get("iface") == route_iface:
            kind = "usb"
        elif bt_up and tether.get("iface") == route_iface:
            kind = "bt"
        else:
            kind = "other"
    elif car_up:
        kind, iface = "usb", car.get("iface") or ""
    elif bt_up:
        kind, iface = "bt", tether.get("iface") or ""
    keys = _net_services.key_presence(config)
    snap = _net_services.snapshot()
    services = {}
    for name in _net_services.SERVICES:
        entry = snap.get(name) or {}
        result = entry.get("result")
        services[name] = {
            "key_set": bool(keys.get(name)),
            "result": result if result in _net_services.RESULTS else "untested",
            "http_code": _http_code(entry.get("http_code")),
            "at": _ts(entry.get("at")),
        }
    return {
        "uplink": {"kind": kind, "iface": iface if isinstance(iface, str) else "",
                   "internet": probe_out["ok"] if probe_out is not None else None},
        "probe": probe_out,
        "services": services,
        "test": {"running": bool(test_running), "at": _ts(last_test_at)},
    }


def _pilot_pan_ip(value: Any) -> str:
    """The head unit's IPv4 on a connected Bluetooth PAN, else "" (the
    Settings hint "or http://<it>:5002/pilot"). Private IPv4 only."""
    if not isinstance(value, dict) or value.get("state") != "connected":
        return ""
    ip = value.get("ip")
    try:
        addr = ipaddress.ip_address(ip) if isinstance(ip, str) else None
    except ValueError:
        return ""
    return str(addr) if addr is not None and addr.version == 4 and addr.is_private else ""


def _phone_tether_summary(value: Any) -> Optional[dict]:
    """``net.phone_tether`` → ``{state, ip, iface, hint}`` for the payload.

    Only what the Settings row shows, and only known states / hints and
    plausible lengths: the values come from nmcli output (the frontend
    escapes them too). Never published = the module is not running (the
    production config) = None, and Settings shows no row at all.
    """
    if not isinstance(value, dict):
        return None
    state = value.get("state")
    ip = value.get("ip")
    iface = value.get("iface")
    hint = value.get("hint")
    return dict({
        "state": state if isinstance(state, str) and state in _TETHER_STATES else "unknown",
        "ip": ip if isinstance(ip, str) and len(ip) <= 45 else "",
        "iface": iface if isinstance(iface, str) and len(iface) <= 15 else "",
        "hint": hint if isinstance(hint, str) and hint in _TETHER_HINTS else "",
    }, **_internet_summary(value))


#: Minimum spacing of POST /api/car_phone/retry (each can cost adb calls and
#: a `connection up` of up to 30 s).
_CAR_PHONE_RETRY_MIN_INTERVAL_S = 10.0
_CAR_PHONE_PLUGGED = ("", "ac", "usb", "wireless", "dock")
_CAR_PHONE_HEALTH = ("unknown", "good", "overheat", "dead", "over_voltage", "failure", "cold")
_SERIAL_MASK_RE = re.compile(r"^(?:…|[A-Za-z0-9._:-]{2}…[A-Za-z0-9._:-]{2})$")


def _car_phone_summary(value: Any) -> Optional[dict]:
    """``net.car_phone`` → what the Settings row "Telefon w aucie" shows.

    Whitelists for state / hint / adb / plugged / health, numbers checked
    for type and range, strings for length and shape: the values come from
    adb and nmcli output (the frontend escapes them too). The serial is
    passed on only in its masked form (``1a…4d``) — the payload is visible
    from the network in ``readonly`` mode. Never published = the module is
    not running (production) = None, and Settings shows no row.
    """
    if not isinstance(value, dict):
        return None

    def num(key, lo, hi, integer=False):
        v = value.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        if integer and not isinstance(v, int):
            return None
        if v != v or not lo <= v <= hi:        # NaN, out of range
            return None
        return v

    def flag(key):
        v = value.get(key)
        return v if isinstance(v, bool) else None

    def pick(key, allowed, default=""):
        v = value.get(key)
        return v if isinstance(v, str) and v in allowed else default

    state = value.get("state")
    ip = value.get("ip")
    iface = value.get("iface")
    gateway = value.get("gateway")
    serial = value.get("serial")
    error = value.get("error")
    temp = num("temp_c", -40, 100)
    return {
        "state": state if isinstance(state, str) and state in _CAR_PHONE_STATES else "unknown",
        "hint": pick("hint", _CAR_PHONE_HINTS),
        "adb": pick("adb", _CAR_PHONE_ADB_STATES),
        "serial": serial if isinstance(serial, str) and _SERIAL_MASK_RE.fullmatch(serial) else "",
        "ip": ip if isinstance(ip, str) and len(ip) <= 45 else "",
        "prefix": num("prefix", 0, 32, integer=True),
        "gateway": gateway if isinstance(gateway, str) and len(gateway) <= 45 else "",
        "iface": iface if isinstance(iface, str) and len(iface) <= 15 else "",
        "gps_forward": value.get("gps_forward") is True,
        "battery_pct": num("battery_pct", 0, 100, integer=True),
        "temp_c": round(temp, 1) if temp is not None else None,
        "charging": flag("charging"),
        "full": flag("full"),
        "plugged": pick("plugged", _CAR_PHONE_PLUGGED, None),
        "health": pick("health", _CAR_PHONE_HEALTH, None),
        "overridden": value.get("overridden") is True,
        "hotspot_active": flag("hotspot_active"),
        "hotspot_clients": num("hotspot_clients", 0, 255, integer=True),
        "heat": pick("heat", ("warning", "danger"), None),
        "error": error[:200] if isinstance(error, str) else "",
        "forwards": _forwards_summary(value.get("forwards")),
        **_internet_summary(value),
    }


#: Named adb forwards of car_phone shown in Settings (src/network/car_phone.py
#: NAMED_FORWARDS) — anything else in the payload is dropped.
_CAR_PHONE_FORWARDS = ("sensors", "agent")


def _forwards_summary(value: Any) -> dict:
    """``net.car_phone`` ``forwards`` → ``{name: {ok, error}}`` for the
    known names only (ports stay out: nothing in the UI needs them)."""
    out: dict = {}
    if not isinstance(value, dict):
        return out
    for name in _CAR_PHONE_FORWARDS:
        spec = value.get(name)
        if not isinstance(spec, dict):
            continue
        err = spec.get("error")
        out[name] = {"ok": spec.get("ok") is True,
                     "error": clean_error(err)[:200] if isinstance(err, str) else ""}
    return out


#: Minimum spacing of POST /api/phone_sensors/test — longer than the test
#: itself (10 s), so a second click cannot queue another one behind it.
_PHONE_SENSORS_TEST_MIN_INTERVAL_S = 12.0


def _phone_sensors_summary(state: Any, test: Any, car: Any,
                           now: Optional[float] = None) -> Optional[dict]:
    """``phone_sensors.state`` (+ ``phone_sensors.test_result`` and the
    ``sensors`` forward from ``net.car_phone``) → the Settings row
    "Czujniki telefonu". None = the module does not run (no row).

    Everything is whitelisted / range-checked: the values describe what the
    phone sent (close reasons are SensorServer's own text). ``lux_age_s`` is
    computed here, so the row shows how old the last light reading is even
    between two state publications."""
    if not isinstance(state, dict):
        return None
    now = time.time() if now is None else now

    def num(v, lo, hi, nd=1):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                or not lo <= v <= hi:
            return None
        return round(float(v), nd)

    raw_types = state.get("types") if isinstance(state.get("types"), dict) else {}
    types = {}
    for key in _phone_sensors.TYPE_NAMES:
        t = raw_types.get(key) if isinstance(raw_types.get(key), dict) else {}
        types[key] = {"subscribed": t.get("subscribed") is True,
                      "active": t.get("active") is True,
                      "hz": num(t.get("hz"), 0, 5000) or 0.0,
                      "refused": t.get("refused") is True}
    lux = num(state.get("lux"), 0, _phone_sensors.MAX_LUX)
    lux_ts = _ts(state.get("lux_ts"))
    lux_age = None
    if lux is not None and lux_ts is not None:
        lux_age = round(max(0.0, now - lux_ts), 1)
    close = state.get("close") if isinstance(state.get("close"), dict) else {}
    code = close.get("code")
    reason = close.get("reason")
    channel = close.get("channel")
    error = state.get("error")
    st = state.get("state")
    mode = state.get("mode")
    out = {
        "state": st if isinstance(st, str) and st in _phone_sensors.STATES else "unknown",
        "mode": mode if isinstance(mode, str) and mode in _phone_sensors.MODES else "",
        "error": clean_error(error)[:200] if isinstance(error, str) else "",
        "rate_hz": num(state.get("rate_hz"), 0, 5000) or 0.0,
        "calib_ok": state.get("calib_ok") is True,
        "types": types,
        "lux": lux,
        "lux_age_s": lux_age,
        "close": {
            "code": code if isinstance(code, int) and not isinstance(code, bool)
            and 1000 <= code <= 4999 else None,
            "reason": clean_error(reason)[:_phone_sensors.CLOSE_REASON_MAX]
            if isinstance(reason, str) else "",
            "channel": channel if channel in ("all", "accel", "gyro", "light") else "",
        },
        "test": {"running": state.get("test_running") is True,
                 "result": _phone_sensors_test_summary(test)},
        "forward": None,
    }
    if isinstance(car, dict):
        fwd = _forwards_summary(car.get("forwards")).get("sensors")
        out["forward"] = fwd if fwd is not None else {"ok": False, "error": "missing"}
    return out


def _age_at(then: Any, at: Any) -> Optional[float]:
    """Seconds from ``then`` to ``at`` (both epoch, validated by _ts);
    None when either is missing or ``then`` lies after ``at``."""
    a, b = _ts(then), _ts(at)
    if a is None or b is None or a > b:
        return None
    return round(b - a, 1)


def _phone_sensors_test_summary(value: Any) -> Optional[dict]:
    if not isinstance(value, dict):
        return None
    verdict = value.get("verdict")
    if verdict not in _phone_sensors.TEST_VERDICTS:
        return None
    hint = value.get("hint")

    def count(d, key):
        v = d.get(key) if isinstance(d, dict) else None
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10**7 else 0

    def lux(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                or not 0 <= v <= _phone_sensors.MAX_LUX:
            return None
        return round(float(v), 1)

    frames = value.get("frames")
    hz = value.get("hz") if isinstance(value.get("hz"), dict) else {}
    dur = value.get("duration_s")
    return {
        "ts": _ts(value.get("ts")),
        "verdict": verdict,
        "hint": hint if hint in _phone_sensors.TEST_HINTS else "",
        "frames": {k: count(frames, k) for k in _phone_sensors.TYPE_NAMES},
        "hz": {k: (round(float(hz[k]), 1) if isinstance(hz.get(k), (int, float))
                   and not isinstance(hz.get(k), bool) and math.isfinite(hz[k])
                   and 0 <= hz[k] <= 5000 else 0.0) for k in _phone_sensors.TYPE_NAMES},
        "lux_min": lux(value.get("lux_min")),
        "lux_max": lux(value.get("lux_max")),
        # Steady light: no frame in the window, but the connection that
        # delivered the last reading is still up — the row shows that
        # reading and how old it was when the test ended.
        "light_steady": value.get("light_steady") is True,
        "lux": lux(value.get("lux")),
        "lux_age_s": _age_at(value.get("lux_ts"), value.get("ts")),
        "duration_s": round(float(dur), 1) if isinstance(dur, (int, float))
        and not isinstance(dur, bool) and math.isfinite(dur) and 0 <= dur <= 600 else None,
    }


#: Minimum spacing of POST /api/car_phone_agent/pair (each one sends the
#: secret to whatever answers on the agent forward — a click, not a loop;
#: only attempts handed to the module count, a malformed body or a refusal
#: such as "confirmation needed" costs nothing).
_AGENT_PAIR_MIN_INTERVAL_S = 10.0
#: The pair body is {"code": "<10 digits>", "confirm": bool} — tiny.
_AGENT_PAIR_MAX_BODY = 256
_AGENT_VERSION_RE = re.compile(r"^[0-9A-Za-z.+-]{1,16}$")


def _car_phone_agent_summary(value: Any, call112_on: bool = False) -> Optional[dict]:
    """``net.car_phone_agent`` → the Settings row "Agent w telefonie".

    ``call112_on`` (``modules.call112``): the row says "112: niegotowy"
    only then — with the toggle off the agent reports "not capable" by
    design, which is not a problem to show.

    The module validated the agent's answers already; this is the second
    line (whitelisted state/reason, flags only as booleans, timestamps only
    as finite epoch numbers, version by pattern) because the payload also
    reaches network clients in ``readonly`` mode. Never published = the
    module is not running = None (no row).
    """
    if not isinstance(value, dict):
        return None

    def flag(key):
        v = value.get(key)
        return v if isinstance(v, bool) else None

    def ts(key):
        v = value.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return v if math.isfinite(v) and 0 < v < 4e9 else None

    state = value.get("state")
    version = value.get("version")
    reason = value.get("reason")
    error = value.get("error")
    modem = {}
    if value.get("transport") == "modem":        # src/network/modem_agent.py
        modem_state, signal = value.get("modem_state"), value.get("signal")
        modem = {"transport": "modem",
                 "modem_state": modem_state if modem_state in _MODEM_STATES else "unknown",
                 "signal": signal if isinstance(signal, int) and not isinstance(signal, bool)
                 and 0 <= signal <= 100 else None}
    return {
        **modem,
        "state": state if isinstance(state, str) and state in _AGENT_STATES else "unknown",
        "paired": flag("paired"),
        "pairing": flag("pairing"),
        "version": version if isinstance(version, str) and _AGENT_VERSION_RE.fullmatch(version)
        else None,
        "sim_ready": flag("sim_ready"),
        "last_ok_ts": ts("last_ok_ts"),
        "last_sent_ts": ts("last_sent_ts"),
        "reason": reason if isinstance(reason, str) and reason in _AGENT_REASONS else "",
        "error": error[:200] if isinstance(error, str) else "",
        "needs_confirm": value.get("needs_confirm") is True,
        # „Zadzwoń 112” from the car phone (plan H, path B) — whitelisted.
        "call112_capable": flag("call112_capable"),
        "call112_mode": value.get("call112_mode")
        if value.get("call112_mode") in _car_phone_agent.CALL112_MODES else None,
        "call112_enabled": call112_on is True,
    }


#: Crash SMS routes (src/safety/crash_sms.py): minimum spacing of accepted
#: commands, per route (a double tap is swallowed by the UI already; the
#: limit stops a loop — the first command is queued anyway).
_CRASH_CMD_MIN_INTERVAL_S = 1.0
#: One REAL test SMS request per minute (the phone allows one per 10 min).
_CRASH_TEST_MIN_INTERVAL_S = 60.0
_CRASH_RECIPIENTS_MIN_INTERVAL_S = 2.0
#: Bodies: {"event_id": "<32 hex>"}, {"confirm": true},
#: {"recipients": [3 numbers]} — all tiny.
_CRASH_MAX_BODY = 512
#: A recipient as typed: digits, '+', spaces and dashes (removed), bounded.
_CRASH_RCPT_TYPED_RE = re.compile(r"^[0-9+ -]{1,32}$")


def _crash_sms_summary(value: Any) -> Optional[dict]:
    """``crash.sms_state`` → the crash window and the Settings section.

    A whitelist with types and ranges (the module built it from validated
    agent answers; this is the second line, because the payload also
    reaches network clients in ``readonly`` mode). Recipient numbers are
    never in it — only how many there are. None = the module does not run
    (no window, no Settings section).
    """
    if not isinstance(value, dict):
        return None

    def flag(key):
        return value.get(key) is True

    def epoch(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return float(v) if math.isfinite(v) and 0 < v < 4e9 else None

    def small_int(v, hi):
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= hi:
            return None
        return v

    state = value.get("state")
    eid = value.get("event_id")
    results = []
    raw = value.get("results")
    if isinstance(raw, list):
        for r in raw[:_car_phone_agent.MAX_RECIPIENTS]:
            if isinstance(r, dict) and r.get("state") in _crash_sms.RCPT_STATES:
                results.append({"state": r["state"], "verified": r.get("verified") is True})
    cancel = value.get("cancel_sms")
    test = value.get("test") if isinstance(value.get("test"), dict) else {}
    reason = value.get("forced_dry_run_reason")
    error = value.get("error")
    return {
        "state": state if isinstance(state, str) and state in _crash_sms.STATES else "idle",
        "event_id": eid if isinstance(eid, str) and _crash_sms.EVENT_ID_RE.fullmatch(eid)
        else None,
        "ts": epoch(value.get("ts")),
        "countdown_s": small_int(value.get("countdown_s"), _car_phone_agent.COUNTDOWN_MAX_S),
        "countdown_left_s": small_int(value.get("countdown_left_s"),
                                      _car_phone_agent.COUNTDOWN_MAX_S),
        "deadline_ts": epoch(value.get("deadline_ts")),
        "recipients_n": small_int(value.get("recipients_n"),
                                  _car_phone_agent.MAX_RECIPIENTS) or 0,
        "phone_ok": flag("phone_ok"),
        # Anything but an explicit false is shown as test mode.
        "dry_run": value.get("dry_run") is not False,
        "forced_dry_run_reason": reason if isinstance(reason, str)
        and reason in _crash_sms.FORCED_REASONS else "",
        "results": results,
        "cancel_sms": {"state": cancel["state"]} if isinstance(cancel, dict)
        and cancel.get("state") in ("sending", "sent", "partial", "failed") else None,
        "error": error if isinstance(error, str) and error in _crash_sms.ERRORS else "",
        "modal": flag("modal"),
        "cancel_pending": flag("cancel_pending"),
        "send_now_pending": flag("send_now_pending"),
        "can_follow_up": flag("can_follow_up"),
        "may_send": flag("may_send"),
        "unconfirmed": flag("unconfirmed"),
        "test": {
            "request": test.get("request") if test.get("request") in _crash_sms.TEST_REQUESTS
            else "",
            "error": test.get("error") if test.get("error") in _crash_sms.TEST_ERRORS else "",
            "state": test.get("state") if test.get("state") in _car_phone_agent.TEST_STATES
            else None,
            "ts": epoch(test.get("ts")),
            "dry_run": test.get("dry_run") if isinstance(test.get("dry_run"), bool) else None,
            "verified": test.get("verified") is True,
            "last_verified_ts": epoch(test.get("last_verified_ts")),
        },
    }


#: "Zadzwoń 112" routes (src/safety/call112.py): minimum spacing of accepted
#: requests per route — only a loop guard; the module itself allows one dial
#: per 60 s (429 with retry_after) except the one fallback to the other
#: path after a failed attempt.
_CALL112_MIN_INTERVAL_S = 1.0
#: The bench-test window (test mode only): one per this many seconds.
_CALL112_TEST_MIN_INTERVAL_S = 10.0
#: The vehicle description in the dispatcher panel (local.yaml text).
_CALL112_VEHICLE_LIMITS = {"label": 32, "colour": 20, "plate": 12}


#: "Postój" routes (src/safety/parking_guard.py): Uzbrój / Rozbrój from the
#: head unit's own screen — at most one accepted request per this many
#: seconds per route (a loop guard; the phone limits wrong codes itself).
_PARK_MIN_INTERVAL_S = 3.0
#: POST /api/traccar/send: at most one accepted request per this many
#: seconds (the phone also refuses more than one per 10 s).
_TRACCAR_SEND_MIN_INTERVAL_S = 15.0


def _parking_guard_summary(value: Any) -> Optional[dict]:
    """``park.state`` → the Settings row "Postój". The module validated the
    phone's answer already; this is the second line (whitelists, numbers by
    type and range) because the payload also reaches network clients in
    ``readonly`` mode. Never published = module not running = None."""
    if not isinstance(value, dict):
        return None

    def ts(v: Any) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return v if math.isfinite(v) and 1e9 < v < 4e9 else None

    def small_int(v: Any, hi: int) -> Optional[int]:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None

    ev = value.get("last_event")
    event = None
    if isinstance(ev, dict) and ev.get("kind") in _car_phone_agent.PARK_EVENT_KINDS \
            and ts(ev.get("ts")) is not None:
        num = ev.get("value")
        event = {"kind": ev["kind"], "ts": ts(ev.get("ts")),
                 "value": num if isinstance(num, (int, float)) and not isinstance(num, bool)
                 and math.isfinite(num) and abs(num) < 1e6 else None,
                 "logged_only": ev.get("logged_only") is True}
    cmd = value.get("cmd")
    command = None
    if isinstance(cmd, dict) and cmd.get("action") in _parking_guard.CMD_ACTIONS:
        command = {"action": cmd["action"], "ok": cmd.get("ok") is True,
                   "error": cmd.get("error") if cmd.get("error") in _parking_guard.CMD_ERRORS
                   else "", "ts": ts(cmd.get("ts"))}
    state = value.get("state")
    by = value.get("by")
    sensor = value.get("sensor")
    error = value.get("error")
    return {
        "state": state if state in _parking_guard.STATES else "unknown",
        "since": ts(value.get("since")),
        "by": by if by in _car_phone_agent.PARK_BY else "",
        "arm_at": ts(value.get("arm_at")),
        "last_event": event,
        "battery_pct": small_int(value.get("battery_pct"), 100),
        "power": value.get("power") if value.get("power") in ("plugged", "unplugged") else None,
        "log_only": value.get("log_only") if isinstance(value.get("log_only"), bool) else None,
        "light": value.get("light") is True,
        "sensor": sensor if sensor in _car_phone_agent.PARK_SENSOR_STATES else "off",
        "totp_ready": value.get("totp_ready") is True,
        "numbers_n": small_int(value.get("numbers_n"), _car_phone_agent.MAX_RECIPIENTS) or 0,
        "home_set": value.get("home_set") is True,
        "alarms_today": small_int(value.get("alarms_today"), 1000) or 0,
        "entry_until": ts(value.get("entry_until")),
        "off_pending": value.get("off_pending") is True,
        "owner_connected": value.get("owner_connected") is True,
        "owner_unproven": value.get("owner_unproven") is True,
        "owner_known": value.get("owner_known") is True,
        "bt_proof": value.get("bt_proof") is not False,
        "disarm_pending": value.get("disarm_pending") is True,
        "error": error if error in _parking_guard.ERRORS else "",
        "cmd": command,
    }


def _cabin_watch_summary(value: Any) -> Optional[dict]:
    """``park.cabin_state`` → the Settings row "Czuwanie kabiny". The module
    validated the phone's answer already; this is the second line
    (whitelists, numbers by type and range) because the payload also reaches
    network clients in ``readonly`` mode. Never a photo or a path — there are
    none in the state. Never published = module not running = None."""
    if not isinstance(value, dict):
        return None

    def ts(v: Any) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return v if math.isfinite(v) and 1e9 < v < 4e9 else None

    def small_int(v: Any, hi: int) -> Optional[int]:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None

    def num(v: Any, hi: float) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
        return float(v) if 0 <= v <= hi else None

    ev = value.get("last_event")
    event = None
    if isinstance(ev, dict) and ev.get("outcome") in _car_phone_agent.CABIN_OUTCOMES \
            and ts(ev.get("ts")) is not None:
        reasons = ev.get("reasons")
        event = {
            "ts": ts(ev.get("ts")),
            "reasons": [k for k in _car_phone_agent.CABIN_SIGNALS
                        if isinstance(reasons, list) and k in reasons],
            "weak": ev.get("weak") is True,
            "photos": small_int(ev.get("photos"), 3) or 0,
            "outcome": ev["outcome"],
            "verdict": ev.get("verdict") if ev.get("verdict") in _car_phone_agent.CABIN_VERDICTS
            else None,
            "changed_pct": num(ev.get("changed_pct"), 100.0),
            "ref": ev.get("ref") if ev.get("ref") in _car_phone_agent.CABIN_REF_MODES else None,
            "camera": ev.get("camera") if ev.get("camera") in _car_phone_agent.CABIN_CAMERA
            else "",
        }
    state, camera = value.get("state"), value.get("camera")
    light, error = value.get("light_sensor"), value.get("error")
    pillow, log_only = value.get("pillow"), value.get("log_only")
    return {
        "state": state if state in _cabin_watch.STATES else "unknown",
        "camera": camera if camera in _car_phone_agent.CABIN_CAMERA else "unknown",
        "light_sensor": light if light in _car_phone_agent.CABIN_LIGHT_SENSOR else "unknown",
        "lux": num(value.get("lux"), 200000.0),
        "pillow": pillow if isinstance(pillow, bool) else None,
        "log_only": log_only if isinstance(log_only, bool) else None,
        "entry_until": ts(value.get("entry_until")),
        "photos_n": small_int(value.get("photos_n"), 10000) or 0,
        "photos_mb": num(value.get("photos_mb"), 100000.0),
        "events_today": small_int(value.get("events_today"), 1000) or 0,
        "last_event": event,
        "error": error if error in _cabin_watch.ERRORS else "",
    }


def _traccar_summary(value: Any) -> Optional[dict]:
    """``traccar.state`` → the Settings row "Traccar" (second line of
    validation — the payload also reaches network clients in ``readonly``).
    Never the URL or the device id: the host name, ``id_set`` and the
    8-character fingerprint only. None = module not running (no row)."""
    if not isinstance(value, dict):
        return None
    host = value.get("url_host")
    fp = value.get("id_fp")
    agent = _traccar.parse_agent_view(value.get("agent"))
    cmd = value.get("cmd")
    cmd_out = None
    if isinstance(cmd, dict) and cmd.get("state") in _traccar.CMD_STATES:
        err = cmd.get("error")
        ts = cmd.get("ts")
        cmd_out = {"state": cmd["state"],
                   "error": err if isinstance(err, str) and re.fullmatch(r"[a-z0-9_]{0,32}", err)
                   else "",
                   "ts": ts if isinstance(ts, int) and not isinstance(ts, bool)
                   and 1e9 < ts < 4e9 else None}
    error = value.get("error")
    return {
        "url_ok": value.get("url_ok") is True,
        "url_host": host if isinstance(host, str) and re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host)
        else "",
        "id_set": value.get("id_set") is True,
        "id_fp": fp if isinstance(fp, str) and re.fullmatch(r"[0-9a-f]{8}", fp) else "",
        "agent": agent,
        "cmd": cmd_out,
        "error": error if error in _traccar.ERRORS else "",
    }


def _music_summary(value: Any) -> Optional[dict]:
    """``music.state`` (src/multimedia/local_player.py) → payload, or None."""
    if not isinstance(value, dict):
        return None
    out = {}
    for k in ("title", "artist", "album", "folder", "file"):
        v = value.get(k)
        out[k] = _clean_text(v, 120) if isinstance(v, str) else ""
    for k in ("active", "playing"):
        out[k] = value.get(k) is True
    for k in ("position", "duration"):
        v = value.get(k)
        out[k] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) \
            and math.isfinite(v) and v >= 0 else 0.0
    for k in ("index", "count"):
        v = value.get(k)
        out[k] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    return out


def _nav_summary(value: Any) -> Optional[dict]:
    """``nav.step`` (src/multimedia/aa_nav.py) → payload, or None = the phone
    is not guiding. Whitelisted: the text and numbers come from the phone.

    No age limit on purpose: NavTracker publishes only on change, so at a red
    light a valid step gets old. It is withdrawn (None) by the end of
    guidance, a disconnect or the end of autoapp.
    """
    if not isinstance(value, dict):
        return None

    def num(key: str) -> Optional[int]:
        v = value.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None

    maneuver, side, street = value.get("maneuver"), value.get("side"), value.get("street")
    return {
        "street": _clean_text(street, 80) if isinstance(street, str) else "",
        "maneuver": maneuver if maneuver in _NAV_MANEUVERS else "unknown",
        "side": side if side in ("left", "right") else "",
        "exit": num("exit") or 0,
        "m": num("m"),
        "s": num("s"),
        "rerouting": value.get("rerouting") is True,
    }


def _media_fields(get_last: Callable[[str], Any]) -> dict:
    """The ``bt_media_*`` payload fields of whoever owns the music now (the
    phone, the local MP3 player or the jw.org video — src/multimedia/
    now_playing.py). ``media_source`` says which ("bt"/"local"/"video").
    Position and duration are in ms, like AVRCP's."""
    now = now_playing.snapshot(get_last)
    text = (lambda v: v) if now["source"] == now_playing.SOURCE_PHONE \
        else (lambda v: _clean_text(v, 160))
    return {
        "bt_media_title": text(now["title"]), "bt_media_artist": text(now["artist"]),
        "bt_media_album": text(now["album"]), "bt_media_playing": now["playing"],
        "bt_media_position": now["position"], "bt_media_duration": now["duration"],
        "media_source": now["source"],
    }


def _media_cover_for(get_last: Callable[[str], Any]) -> Optional[int]:
    """``media_cover`` payload field: the AA cover version, or None while
    BCM itself is the music source (its tracks have no AA art)."""
    if now_playing.source(get_last) != now_playing.SOURCE_PHONE:
        return None
    got = get_last("multimedia.aa_cover")
    return _media_cover_version(got[0] if got else None)


def _last_park_summary(value: Any) -> Optional[dict]:
    """``park.last_position`` → Settings "Ostatni postój" and /trips: the
    two numbers (validated), the time and map links built HERE from the
    rounded numbers only. None = nothing saved / module not running."""
    rec = _last_park.valid_record(value)
    if rec is None:
        return None
    lat, lon = rec["lat"], rec["lon"]
    return {"lat": lat, "lon": lon, "ts": rec["ts"], "reason": rec["reason"],
            "osm_url": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}"
                       f"#map=17/{lat:.6f}/{lon:.6f}",
            "geo_url": f"geo:{lat:.6f},{lon:.6f}"}


#: "Wybudzono" banner routes (src/power/remote_session.py): at most one
#: accepted request per this many seconds per route (a loop guard — the
#: module allows hold_max_min minutes of holds per session itself).
_REMOTE_SESSION_MIN_INTERVAL_S = 2.0


def _remote_session_summary(value: Any) -> Optional[dict]:
    """``power.remote_session`` → the global banner (app.js →
    components/wake_banner.js) and the Settings row "Wybudzanie". The module
    built it from whitelisted serial lines already; this is the second line
    (whitelists, numbers by type and range) because the payload also reaches
    network clients in ``readonly`` mode. ``lease_left_s`` is computed HERE,
    at payload time, from the published end of the lease (epoch seconds);
    ``idle_left_s`` likewise from ``idle_at`` — set only while idle suspend
    would end the session before the lease, never above ``lease_left_s``.
    Never published = module not running = None (no banner, no row)."""
    if not isinstance(value, dict):
        return None

    def ts(v: Any) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return v if math.isfinite(v) and 1e9 < v < 4e9 else None

    def small_int(v: Any, hi: int) -> Optional[int]:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None

    def word(v: Any, allowed: tuple) -> str:
        return v if isinstance(v, str) and v in allowed else ""

    def stamped(v: Any, allowed: tuple) -> Optional[dict]:
        if not isinstance(v, dict) or v.get("reason") not in allowed or ts(v.get("ts")) is None:
            return None
        return {"reason": v["reason"], "ts": ts(v["ts"])}

    state = value.get("state")
    state = state if state in _remote_session.STATES else "idle"
    until = ts(value.get("lease_until"))
    left = None
    idle_left = None
    if state == "session" and until is not None:
        left = int(max(0.0, min(until - time.time(), float(_remote_session.LEASE_MAX_S))))
        idle_at = ts(value.get("idle_at"))
        if idle_at is not None:
            # Idle suspend comes first (the module publishes idle_at only
            # then): the banner counts down to it instead of the lease.
            idle_left = int(max(0.0, min(idle_at - time.time(), float(left))))
    cmd = value.get("cmd")
    command = None
    if isinstance(cmd, dict) and cmd.get("action") in _remote_session.CMD_ACTIONS:
        command = {"action": cmd["action"], "ok": cmd.get("ok") is True,
                   "error": word(cmd.get("error"), _remote_session.CMD_ERRORS),
                   "ts": ts(cmd.get("ts"))}
    link = value.get("link")
    return {
        "state": state,
        "reason": word(value.get("reason"), _remote_session.REASONS),
        "since": ts(value.get("since")),
        "lease_left_s": left,
        "idle_left_s": idle_left,
        "sleep_pending": value.get("sleep_pending") is True,
        "holds_used_min": small_int(value.get("holds_used_min"), 60) or 0,
        "hold_step_min": small_int(value.get("hold_step_min"), 60) or 0,
        "hold_max_min": small_int(value.get("hold_max_min"), 60) or 0,
        "can_hold": value.get("can_hold") is True,
        "idle_suspend_min": small_int(value.get("idle_suspend_min"), 60) or 0,
        "link": link if isinstance(link, bool) else None,
        "ended": word(value.get("ended"), _remote_session.ENDED),
        "last_wake": stamped(value.get("last_wake"), _remote_session.REASONS),
        "denied_seen": small_int(value.get("denied_seen"), 1_000_000) or 0,
        "denied_total": small_int(value.get("denied_total"), 0xFFFF),
        "last_denied": stamped(value.get("last_denied"), _remote_session.DENIALS),
        "last_denied_nano": word(value.get("last_denied_nano"), _remote_session.DENIALS),
        "cmd": command,
        "ir_default": value.get("ir_default") is True,
    }


def _auto_brightness_summary(value: Any) -> Optional[dict]:
    """``display.brightness_state`` → the Settings row "Jasność ekranu".
    Second line after src/power/brightness.py: whitelists for every word,
    numbers by type and range (the payload also reaches network clients in
    ``readonly`` mode). Never published = module not running = None, and
    Settings shows no row."""
    if not isinstance(value, dict):
        return None

    def pct(v: Any) -> Optional[int]:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100 else None

    def word(v: Any, allowed: tuple, default: str) -> str:
        return v if isinstance(v, str) and v in allowed else default

    lux = value.get("lux")
    if isinstance(lux, bool) or not isinstance(lux, (int, float)) or not math.isfinite(lux) \
            or not 0 <= lux <= _brightness.LUX_MAX:
        lux = None
    adc = value.get("adc")
    if isinstance(adc, bool) or not isinstance(adc, int) or not 0 <= adc <= _brightness.ADC_MAX:
        adc = None
    hold = value.get("hold_left_min")
    if isinstance(hold, bool) or not isinstance(hold, int) or not 0 < hold <= 1440:
        hold = None

    def lux_of(v: Any) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                or not 0 <= v <= _brightness.LUX_MAX:
            return None
        return v

    def small_int(v: Any, hi: int) -> Optional[int]:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None

    osd_in = value.get("osd") if isinstance(value.get("osd"), dict) else {}
    from src.power import osd_brightness as _osd_mod
    osd = {
        "state": word(osd_in.get("state"), _osd_mod.STATES, "off"),
        "level": small_int(osd_in.get("level"), _osd_mod.STEPS_MAX),
        "steps": small_int(osd_in.get("steps"), _osd_mod.STEPS_MAX) or 0,
        "target": small_int(osd_in.get("target"), _osd_mod.STEPS_MAX),
        "brighter_key": word(osd_in.get("brighter_key"), _osd_mod.KEYS, "right"),
    }
    name = value.get("sensor_name")
    prio = value.get("source_priority")
    return {
        "mode": word(value.get("mode"), _brightness.MODES, "auto"),
        "effective": word(value.get("effective"), _brightness.EFFECTIVE, "no_source"),
        "source": word(value.get("source"), _brightness.SOURCES, ""),
        "lux": lux,
        "sensor_lux": lux_of(value.get("sensor_lux")),
        "phone_lux": lux_of(value.get("phone_lux")),
        "sensor_name": name if isinstance(name, str)
        and _brightness._SENSOR_NAME_RE.match(name) else "",
        "source_priority": [p for p in prio if p in _brightness.LIGHT_SOURCES][:3]
        if isinstance(prio, list) else list(_brightness.DEFAULT_PRIORITY),
        "osd": osd,
        "adc": adc,
        "pct": pct(value.get("pct")),
        "target_pct": pct(value.get("target_pct")),
        "manual_pct": pct(value.get("manual_pct")),
        "hold_left_min": hold,
        "min_pct": pct(value.get("min_pct")),
        "max_pct": pct(value.get("max_pct")),
        "backend": word(value.get("backend"), _brightness.BACKENDS, "auto"),
        "active": word(value.get("active"), _brightness.ACTIVE_BACKENDS, "css"),
        "probe": word(value.get("probe"), _brightness.PROBE_STATES, "idle"),
        "reason": word(value.get("reason"), _brightness.REASONS, ""),
        "boost_pct": (value.get("boost_pct") if isinstance(value.get("boost_pct"), int)
                      and not isinstance(value.get("boost_pct"), bool)
                      and _brightness.BOOST_MIN <= value.get("boost_pct") <= _brightness.BOOST_MAX
                      else 0),
    }


def _gauges_summary(fuel: Any, coolant: Any, raw_last: Any, connected: Any,
                    now: float) -> Optional[dict]:
    """Settings row "Wskaźniki" (Pro Micro gauge tap). ``fuel`` =
    ``vehicle.fuel_gauge`` (src/vehicle/fuel_sender.py), ``coolant`` =
    ``vehicle.coolant_gauge`` (src/vehicle/coolant_gauge.py). Numbers by
    type and range, words from whitelists. None when neither module has
    published anything (the row is not shown)."""
    if not isinstance(fuel, dict) and not isinstance(coolant, dict):
        return None

    def num(v: Any, lo: float, hi: float, nd: int) -> Optional[float]:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                or not lo <= v <= hi:
            return None
        return round(float(v), nd)

    def point(p: Any) -> Optional[dict]:
        if not isinstance(p, dict):
            return None
        t = num(p.get("temp_c"), -40, 130, 1)
        if t is None:
            return None
        return {"temp_c": t, "ts": _ts(p.get("ts")), "auto": p.get("auto") is True}

    out: dict = {"connected": connected is True, "fuel": None, "coolant": None,
                 "supply_v": None}
    if isinstance(raw_last, tuple) and len(raw_last) == 2 and isinstance(raw_last[0], dict) \
            and isinstance(raw_last[1], (int, float)) and 0 <= now - raw_last[1] <= 15:
        from src.input.promicro_serial import gauge_ratios
        r = raw_last[0]
        vals = [r.get(k) for k in ("f", "t", "v")]
        if all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 1023 for v in vals):
            g = gauge_ratios(*vals)
            out["supply_v"] = g["supply_v"] if g else None
    if isinstance(fuel, dict):
        pts = fuel.get("points") if isinstance(fuel.get("points"), dict) else {}
        out["fuel"] = {
            "calibrated": fuel.get("calibrated") is True,
            "ratio": num(fuel.get("ratio"), 0, 1.05, 4),
            "pct": num(fuel.get("pct"), 0, 100, 1),
            "points": {k: num(pts.get(k), 0, 1.05, 4) for k in _fuel_sender.GAUGE_POINTS
                       if num(pts.get(k), 0, 1.05, 4) is not None},
        }
    if isinstance(coolant, dict):
        cal = coolant.get("calibration")
        pending = coolant.get("pending")
        out["coolant"] = {
            "calibration": cal if cal in ("none", "cold", "warm", "full") else "none",
            "temp_c": num(coolant.get("temp_c"), -40, 150, 1),
            "ratio": num(coolant.get("ratio"), 0, 1, 4),
            "cold": point(coolant.get("cold")),
            "warm": point(coolant.get("warm")),
            "warm_c": num(coolant.get("warm_c"), 70, 105, 1),
            "auto_warm": coolant.get("auto_warm") is True,
            "pending": pending if pending in ("", "cold_window", "wait_ambient") else "",
            "obd": coolant.get("obd") is True,
        }
    return out


#: rear_reason words the Audio screen knows (pipewire_ctrl.channels_info).
_AUDIO_REAR_REASONS = ("", "pending", "matrix_failed", "pipewire_old", "pipewire_unknown")


def _audio_rear_summary(value: Any) -> Optional[dict]:
    """``audio.rear`` (PipeWireController.set_rear) → payload ``audio_rear``
    ``{mode, width, delay_ms}``, re-validated; None = never changed this run
    (the Audio screen keeps what GET /api/audio/eq gave it)."""
    if not isinstance(value, dict):
        return None
    from src.audio import audio_state as _as
    return {
        "mode": _as.valid_rear_mode(value.get("mode")),
        "width": _as.clamp_int(value.get("width"), _as.REAR_WIDTH_MIN,
                               _as.REAR_WIDTH_MAX, _as.DEFAULT_REAR_WIDTH),
        "delay_ms": _as.clamp_int(value.get("delay_ms"), _as.REAR_DELAY_MIN_MS,
                                  _as.REAR_DELAY_MAX_MS, _as.DEFAULT_REAR_DELAY_MS),
    }


def _audio_channels_summary(value: Any) -> Optional[dict]:
    """``audio.channels`` (PipeWireController.channels_info, published when
    the EQ graph starts or stops) → payload ``audio_channels``: only what the
    Audio screen reads in place — ``active`` (2/4), ``quad_failed``, ``rear_matrix``
    (True / False / None = not known yet), a whitelisted ``rear_reason`` and
    the ``output_mode`` (audio_state.OUTPUT_MODES, anything else = "tda").
    None = never published (no PipeWire controller)."""
    if not isinstance(value, dict):
        return None
    from src.audio import audio_state as _as
    matrix = value.get("rear_matrix")
    reason = value.get("rear_reason")
    return {
        "active": 4 if value.get("active") == 4 else 2,
        "quad_failed": value.get("quad_failed") is True,
        "rear_matrix": matrix if isinstance(matrix, bool) else None,
        "rear_reason": reason if isinstance(reason, str) and reason in _AUDIO_REAR_REASONS
        else "",
        "output_mode": _as.valid_output_mode(value.get("output_mode"), _as.LEGACY_MODE),
    }


_VOICE_ENGINES = ("azure", "piper", "espeak", "none")
_VOICE_DUCKING = ("eq", "streams", "off")


def _voice_summary(value: Any) -> Optional[dict]:
    """``voice.status`` (src/audio/voice_announce.py) → the Settings row
    "Komunikaty głosowe". Whitelists and ranges only — never a phrase (the
    payload also reaches network clients in ``readonly`` mode). Never
    published = module not running = None = no row."""
    if not isinstance(value, dict):
        return None

    def word(v: Any, allowed: tuple, default: str) -> str:
        return v if isinstance(v, str) and v in allowed else default

    vol = value.get("volume")
    if isinstance(vol, bool) or not isinstance(vol, int) \
            or not _voice.VOLUME_MIN <= vol <= _voice.VOLUME_MAX:
        vol = None
    queue = value.get("queue")
    if isinstance(queue, bool) or not isinstance(queue, int) or not 0 <= queue <= 1000:
        queue = 0
    cats_raw = value.get("categories")
    cats = {c: (cats_raw.get(c) is True if isinstance(cats_raw, dict) else False)
            for c in _voice.USER_CATEGORIES}
    return {
        "enabled": value.get("enabled") is True,
        "volume": vol,
        "categories": cats,
        "engine": word(value.get("engine"), _VOICE_ENGINES, "none"),
        "player": word(value.get("player"), _voice.PLAYERS, "none"),
        "queue": queue,
        "speaking": value.get("speaking") is True,
        "call_active": value.get("call_active") is True,
        "last_result": word(value.get("last_result"), _voice.STATUS_RESULTS, ""),
        "last_spoken_ts": _ts(value.get("last_spoken_ts")),
        "ducking": word(value.get("ducking"), _VOICE_DUCKING, "off"),
        # Azure Neural: state code + the voice (whitelisted names only).
        "azure": word(value.get("azure"), _tts.AZURE_STATES, "off"),
        "azure_voice": word(value.get("azure_voice"), _tts.AZURE_VOICES, ""),
    }


def _display_dim_summary(value: Any) -> Optional[dict]:
    """``display.dim`` → ``{level, brightness_pct}`` for the kiosk's ONE
    dimming overlay (components/dim_overlay.js). ``level`` is the overlay's
    opacity, capped at :data:`src.power.brightness.CSS_MAX_DIM_LIMIT` — a
    bad value may dim the screen, never black it out. Anything malformed or
    never published (module off) = None = no overlay at all."""
    if not isinstance(value, dict):
        return None
    level, pct = value.get("level"), value.get("brightness_pct")
    if isinstance(level, bool) or not isinstance(level, (int, float)) or not math.isfinite(level) \
            or not 0 <= level <= _brightness.CSS_MAX_DIM_LIMIT:
        return None
    if isinstance(pct, bool) or not isinstance(pct, int) or not 0 <= pct <= 100:
        pct = None
    return {"level": round(float(level), 3), "brightness_pct": pct}


def _show_screen(value: Any) -> Optional[str]:
    """``ui.show_screen`` → a known screen id, or None."""
    return value if value in [s[0] for s in _assistant_actions.SCREENS.values()] else None


def _assistant_summary(value: Any) -> Optional[dict]:
    """``voice.assistant`` for components/assistant_bubble.js; None = nothing
    to show (idle, module off)."""
    if not isinstance(value, dict) or value.get("state") not in _assistant.STATES[1:]:
        return None
    return {"state": value["state"], "text": _clean_text(value.get("text") or "", 700)}


def _seats_summary(value: Any) -> Optional[dict]:
    """``vehicle.seats`` (src/vehicle/seat_climate.py) for the seat bars
    (components/seat_bars.js), whitelisted field by field. Malformed or
    never published (module not running) = None."""
    if not isinstance(value, dict) or value.get("status") not in _seat_climate.STATUSES:
        return None
    out: dict = {"status": value["status"]}
    for name in _seat_climate.SEATS:
        seat = value.get(name)
        if not isinstance(seat, dict):
            return None

        def number(key: str, low: int, high: int) -> Optional[int]:
            v = seat.get(key)
            return v if isinstance(v, int) and not isinstance(v, bool) and low <= v <= high else None

        fault = seat.get("fault")
        out[name] = {
            **{kind: number(kind, 0, _seat_climate.MAX_LEVEL) or 0 for kind in _seat_climate.KINDS},
            "temp": number("temp", -50, 150),
            "heat_left_min": number("heat_left_min", 0, 60),
            "fault": fault if fault in _seat_climate.FAULTS else "",
        }
    return out


def _call112_summary(value: Any) -> Optional[dict]:
    """``crash.call112_state`` → the 112 part of the crash window.

    A whitelist with types and ranges (the payload also reaches network
    clients in ``readonly`` mode — which see the window without buttons).
    The test number is already masked by the module (``+48...567``); the
    vehicle texts are capped here and escaped by the UI. None = the module
    does not run (no button, no panel)."""
    if not isinstance(value, dict):
        return None

    def epoch(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return float(v) if math.isfinite(v) and 0 < v < 4.1e9 else None

    def num(v, lo, hi):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return v if math.isfinite(v) and lo <= v <= hi else None

    def small_int(v, hi):
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= hi:
            return None
        return v

    def pick(v, allowed, default=""):
        return v if isinstance(v, str) and v in allowed else default

    eid = value.get("event_id")
    reasons = value.get("reasons") if isinstance(value.get("reasons"), dict) else {}
    disp = value.get("dispatcher")
    dispatcher = None
    if isinstance(disp, dict):
        lat, lon = num(disp.get("lat"), -90, 90), num(disp.get("lon"), -180, 180)
        if lat is None or lon is None:
            lat = lon = None
        veh = disp.get("vehicle") if isinstance(disp.get("vehicle"), dict) else {}
        dispatcher = {
            "lat": lat, "lon": lon,
            "fix_age_s": small_int(disp.get("fix_age_s"), 10 ** 7) if lat is not None else None,
            "sats": small_int(disp.get("sats"), 255) if lat is not None else None,
            "heading": small_int(disp.get("heading"), 359),
            "speed_kmh": small_int(disp.get("speed_kmh"), 400),
            "event_ts": epoch(disp.get("event_ts")),
            "vehicle": {k: veh.get(k)[:n] if isinstance(veh.get(k), str) else ""
                        for k, n in _CALL112_VEHICLE_LIMITS.items()},
        }
    number = value.get("test_number")
    return {
        "window": value.get("window") is True,
        "event_id": eid if isinstance(eid, str) and _call112.EVENT_ID_RE.fullmatch(eid)
        else None,
        "event_ts": epoch(value.get("event_ts")),
        "window_until_ts": epoch(value.get("window_until_ts")),
        "state": pick(value.get("state"), _call112.CALL_STATES, "idle"),
        "path": pick(value.get("path"), _call112.PATHS),
        "error": pick(value.get("error"), _call112.ERRORS),
        "started_ts": epoch(value.get("started_ts")),
        "active_ts": epoch(value.get("active_ts")),
        "ended_ts": epoch(value.get("ended_ts")),
        "duration_s": small_int(value.get("duration_s"), 86400),
        "unverified": value.get("unverified") is True,
        # Path A: "missing" = no microphone uplink to the dispatcher (the
        # window warns and offers the car phone).
        "uplink": pick(value.get("uplink"), _call112.UPLINK_STATES, "unknown"),
        "hangup_pending": value.get("hangup_pending") is True,
        "offer": pick(value.get("offer"), _call112.PATHS + ("none",), "none"),
        "fallback": value.get("fallback") is True,
        "reasons": {p: pick(reasons.get(p), _call112.REASONS) for p in _call112.PATHS},
        "retry_after_s": small_int(value.get("retry_after_s"), 3600) or 0,
        # Anything but an explicit false is shown as TEST (never "real 112").
        "test_mode": value.get("test_mode") is not False,
        "test_number": number if isinstance(number, str)
        and re.fullmatch(r"\+[0-9]{2}\.\.\.[0-9]{3}", number) else "",
        "hold_ms": small_int(value.get("hold_ms"), 5000) or 2000,
        "arm_delay_ms": small_int(value.get("arm_delay_ms"), 3000) or 700,
        "incoming": value.get("incoming") is True,
        "dispatcher": dispatcher,
    }


#: gps.source_state values the Settings row may show (src/location/gps.py).
_GPS_SOURCES = ("demo", "serial", "udp", "tcp")
_GPS_STATES = ("fix", "no_fix")
_GPS_INPUT_STATES = ("starting", "running", "connected", "receiving", "listening",
                     "waiting", "connecting", "disconnected", "error", "demo_fallback")
#: Code defaults of hardware.gps.{udp,tcp}.port (gps.DEFAULTS) for the hint.
_GPS_DEFAULT_PORTS = {"udp": 10110, "tcp": 50000}


def _gps_peer_ip(peer: Any) -> str:
    """``"192.168.44.1:43210"`` → ``"192.168.44.1"``, only for a private address.

    The payload is visible from the network in ``readonly`` mode; a public
    address (or a serial device path) is not what the Settings row needs.
    """
    if not isinstance(peer, str) or not peer or len(peer) > 64:
        return ""
    host = peer.strip()
    if host.startswith("["):                              # [v6]:port
        host = host[1:host.find("]")] if "]" in host else ""
    elif host.count(":") == 1:                            # v4:port
        host = host.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return ""
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return str(ip) if ip.is_private else ""


def _gps_port(cfg: Any, name: str) -> int:
    default = _GPS_DEFAULT_PORTS[name]
    try:
        value = cfg.get(f"hardware.gps.{name}.port", default) if cfg is not None else default
    except Exception:
        value = default
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        return default
    return value


def _gps_state_summary(value: Any, cfg: Any = None) -> Optional[dict]:
    """``gps.source_state`` → what the Settings "GPS" row shows, or None.

    ``{source, state, peer, last_ts, inputs: [{source, state}], udp_port,
    tcp_port}`` — known names only, the sender only as a private IP (see
    _gps_peer_ip), ports only for inputs that run (they make the "send NMEA
    to <bnep0 IP>:10110" hint right). None while the location module never
    published one (module off): no row.
    """
    if not isinstance(value, dict):
        return None
    raw_source = value.get("source")
    names = [n for n in (raw_source.split(",") if isinstance(raw_source, str) else [])
             if n in _GPS_SOURCES]
    state = value.get("state")
    last_ts = _num_or_none(value.get("last_ts"))
    inputs = []
    # gps.source_state is IPC-relayable: a malformed "inputs" (5, a string)
    # must cost the GPS row, never the whole /api/data payload.
    raw_inputs = value.get("inputs")
    for item in raw_inputs if isinstance(raw_inputs, list) else []:
        if len(inputs) >= len(_GPS_SOURCES):
            break
        if not isinstance(item, dict) or item.get("source") not in _GPS_SOURCES:
            continue
        istate = item.get("state")
        inputs.append({"source": item["source"],
                       "state": istate if istate in _GPS_INPUT_STATES else "unknown"})
    running = {i["source"] for i in inputs} | set(names)
    return {
        "source": ",".join(dict.fromkeys(names)),
        "state": state if state in _GPS_STATES else "no_fix",
        "peer": _gps_peer_ip(value.get("peer")),
        "last_ts": last_ts if last_ts is not None and last_ts > 0 else None,
        "inputs": inputs,
        "udp_port": _gps_port(cfg, "udp") if "udp" in running else None,
        "tcp_port": _gps_port(cfg, "tcp") if "tcp" in running else None,
    }


def _dial_result_summary(value: Any) -> Optional[dict]:
    """``bt.dial_result`` → ``{ok, error, ts}`` with a known error code only.

    ``ok`` is None only for error "unknown" (oFono did not answer Dial() in
    time — the call may be going out; A8 keeps its overlay).
    """
    if not isinstance(value, dict):
        return None
    from src.multimedia.bluetooth import DIAL_ERRORS
    error = value.get("error")
    error = error if error in DIAL_ERRORS else None
    ok = value.get("ok")
    return {
        "ok": True if ok is True else (None if ok is None and error == "unknown" else False),
        "error": error,
        "ts": _num_or_none(value.get("ts")),
    }


# ── Network access policy (Flask before_request) ─────────────────────────
# The dashboard listens on 0.0.0.0:5002 without authentication: anyone who
# can reach it could reboot the car PC, read the Wi-Fi passwords or type
# into Android Auto. dashboard.remote_access limits what NON-loopback
# clients may do; the kiosk itself (Chromium on this machine, 127.0.0.1/::1)
# always has full access, whatever the mode.
#
#   full      every client, every route, from anywhere — the legacy
#             behaviour and the code default (production unchanged).
#             allowed_networks is NOT applied in this mode. Recommended
#             for production instead: "tracking" (a phone can still fetch
#             GPX; nothing can reboot the PC, read passwords or dial).
#             POST /api/phone/dial refuses emergency numbers from the
#             network and is rate-limited even here.
#   readonly  GET/HEAD views on the allow-list _READONLY_ENDPOINTS and the
#             data WebSocket (/ws) from allowed_networks; never POST/DELETE
#             or /ws/input. An ALLOW-list on purpose: a GET with side
#             effects (/api/dtc/read talks to the ECU, the geocoding
#             searches spend the API key quota) or one that hands out
#             secrets must not become reachable just because it is a GET,
#             and a route added later stays kiosk-only until someone
#             decides otherwise (tests/test_web_routes.py makes every GET
#             view be classified). Everything the dashboard shows (phone,
#             media, position) is still visible — it is a view.
#   tracking  only the trip list and GPX download (/trips, /api/tracking/*)
#             from allowed_networks — the test car's setting: the phone
#             browser fetches GPX, nothing else is reachable from Wi-Fi/PAN.
#   none      loopback only.
#
# Outside dashboard.allowed_networks every request is refused unless the
# mode is full. In readonly/tracking the Host header must also be an IP
# address or a name listed in dashboard.allowed_hosts: that defeats DNS
# rebinding, where a page from a hostile site in the phone's browser has
# its name re-pointed at 10.0.0.1 — the request then comes from the phone
# (an allowed network) with Host "evil.example:5002", and Origin agrees
# with Host, so the /ws Origin check cannot see it.
# The decision is made on the matched endpoint (the view
# that would run), not on the raw path, so ".." / "//" / encoding tricks
# cannot reach a view the mode does not list; unknown URLs are refused
# too. flask-sock WebSocket routes are ordinary Flask routes, so the
# before_request hook runs before their handshake as well.
# X-Forwarded-For is ignored on purpose: there is no proxy in front of
# the dashboard, and the header is whatever the client wants it to be.
_REMOTE_ACCESS_MODES = ("full", "readonly", "tracking", "none")
_DEFAULT_ALLOWED_NETWORKS = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
_SAFE_METHODS = ("GET", "HEAD")
#: Views reachable from the network in "tracking" mode (GET/HEAD only).
_TRACKING_ENDPOINTS = frozenset({"trips_page", "api_tracking_trips", "api_tracking_trip_gpx",
                                 "api_fuel_log"})
#: GET views reachable from the network in "readonly" mode — read-only
#: views of what the dashboard shows (static files, state, lists).
_READONLY_ENDPOINTS = frozenset({
    "index", "static", "css", "js", "assets", "splash_asset", "api_i18n",
    "api_data", "api_config_get", "api_modules_get", "api_swc_get",
    "api_swc_learn_status", "api_audio_eq_get", "api_audio_dsp_get",
    "api_ready_get", "api_boot_mode",
    "api_dvr_list", "api_dvr_play", "api_dvr_usb_status", "api_dvr_usb_browse",
    "aa_status", "aa_config_get", "bt_status", "bt_devices", "bt_connected",
    "bt_pairing_status", "api_radio_status", "api_phone_contacts",
    "api_phone_history", "api_phone_status", "api_trip_route", "api_debug_weather",
    "api_tracking_trips", "api_tracking_trip_gpx", "trips_page", "ws_data_handler",
    "api_fuel_log", "api_display_get",
    # A3 day view / frequent routes: the same trips as api_tracking_trips,
    # with place letters instead of coordinates (never on the tracking list).
    "api_trips_day", "api_trips_frequent",
    # the album art the dashboard shows (a picture, no side effects)
    "api_media_cover",
})
#: GET views deliberately kept OFF the readonly allow-list (documentation,
#: and the test that every GET view is classified): /ws/input injects keys
#: and AA touches; /api/wifi/config returns the Wi-Fi passwords; the
#: AA/camera streams and the camera probe open exclusive devices (and
#: would retire the kiosk's own AA stream — only two may run);
#: /api/dtc/read makes K-Line traffic with the ECU and holds a server
#: thread for up to 3 s; the two searches call OpenWeatherMap with our key.
_READONLY_DENIED_ENDPOINTS = frozenset({
    "ws_input_handler", "api_wifi_config_get", "aa_stream",
    "camera_stream", "camera_available", "api_dtc_read",
    "api_weather_search", "api_trip_search",
    # the crash SMS recipients are personal data (phone numbers): kiosk only
    # in every mode (the view also refuses non-loopback clients itself)
    "api_crash_recipients_get",
    # which engine warnings are on: chosen on the kiosk, no use elsewhere
    "api_engine_warnings",
    # the pilot: its own token check (_PILOT_ENDPOINTS); the PIN is kiosk only
    "pilot_page", "pilot_asset", "api_pilot_check", "ws_pilot_handler",
    "api_pilot_kiosk",
}) | _web_music.GET_ENDPOINTS
#: The pilot (src/dashboard/web_pilot.py): reachable from allowed networks
#: in readonly/tracking when dashboard.pilot.enabled — each view checks the
#: phone's token itself (pairing start/pair need the PIN shown on the kiosk).
#: The kiosk-only pilot routes (PIN, cancel, forget all) are NOT here.
_PILOT_ENDPOINTS = frozenset({
    "pilot_page", "pilot_asset", "api_pilot_pair_start", "api_pilot_pair",
    "api_pilot_check", "api_pilot_unpair", "ws_pilot_handler",
}) | _web_music.ENDPOINTS
_HOSTNAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
#: One "refused" log line per client address per this many seconds.
_ACCESS_LOG_EVERY_S = 60.0


def _client_ip(remote_addr: Any) -> Optional[Any]:
    """``REMOTE_ADDR`` → ipaddress object (IPv4-mapped IPv6 unwrapped)."""
    if not isinstance(remote_addr, str) or not remote_addr:
        return None
    try:
        ip = ipaddress.ip_address(remote_addr.split("%", 1)[0])
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def _host_name(host: Any) -> str:
    """``Host`` header → lower-case name/address without port ("" if none).

    ``10.0.0.1:5002`` → ``10.0.0.1``; ``[fe80::1]:5002`` → ``fe80::1``;
    a trailing dot (``bcm.local.``) is dropped so it matches the list.
    """
    if not isinstance(host, str):
        return ""
    host = host.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end > 0 else ""
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


#: ``Host`` names of the kiosk's own page (it opens http://localhost:5002).
_KIOSK_HOSTS = ("localhost", "127.0.0.1", "::1")


def _kiosk_request(remote_addr: Any, host: Any, origin: Any) -> bool:
    """Is this the kiosk on this machine — for the loopback-only routes
    (crash / 112 / parking guard / remote session / pairing)?

    A loopback client is not enough: a foreign page the kiosk Chromium
    renders whose host name is re-pointed at 127.0.0.1 (DNS rebinding)
    sends its requests from loopback too, same-origin. So the ``Host``
    header must name loopback as well (``localhost``, ``127.0.0.1``,
    ``::1``), and an ``Origin`` header, when the browser sends one (every
    POST from a page), must be such a loopback http(s) origin — ``null``
    (sandboxed frame, file://) is refused. Defence in depth: Chromium's
    Private Network Access already blocks most of this.
    """
    ip = _client_ip(remote_addr)
    if ip is None or not ip.is_loopback:
        return False
    if _host_name(host) not in _KIOSK_HOSTS:
        return False
    if origin is None:
        return True
    try:
        parts = urlsplit(str(origin).strip())
        name = parts.hostname
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and name in _KIOSK_HOSTS


def _host_allowed(host: Any, allowed_hosts: tuple) -> bool:
    """IP literal, or a name from ``dashboard.allowed_hosts`` (rebinding guard)."""
    name = _host_name(host)
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return name in allowed_hosts


def _load_access_policy(cfg: Any) -> tuple[str, tuple, tuple]:
    """``dashboard.{remote_access, allowed_networks, allowed_hosts}`` →
    (mode, networks, host names).

    A value that is not a known mode fails CLOSED ("none": the kiosk keeps
    working, the network gets nothing) — a typo must not open everything.
    ``allowed_hosts`` defaults to none: only IP addresses in ``Host``.
    """
    raw_mode = cfg.get("dashboard.remote_access", "full") if cfg is not None else "full"
    if raw_mode is None:
        raw_mode = "full"
    mode = raw_mode.strip().lower() if isinstance(raw_mode, str) else None
    if mode not in _REMOTE_ACCESS_MODES:
        log.error("dashboard.remote_access=%r is not one of %s — using 'none' "
                  "(only the kiosk on this machine)", raw_mode, "/".join(_REMOTE_ACCESS_MODES))
        mode = "none"
    raw_nets = cfg.get("dashboard.allowed_networks", None) if cfg is not None else None
    if raw_nets is None:
        raw_nets = list(_DEFAULT_ALLOWED_NETWORKS)
    elif isinstance(raw_nets, str):
        raw_nets = [raw_nets]
    if not isinstance(raw_nets, (list, tuple)):
        log.error("dashboard.allowed_networks=%r is not a list — no remote network allowed",
                  raw_nets)
        raw_nets = []
    networks = []
    for entry in raw_nets:
        try:
            networks.append(ipaddress.ip_network(str(entry), strict=False))
        except ValueError:
            log.warning("dashboard.allowed_networks: %r is not a CIDR — ignored", entry)
    raw_hosts = cfg.get("dashboard.allowed_hosts", None) if cfg is not None else None
    if raw_hosts is None:
        raw_hosts = []
    elif isinstance(raw_hosts, str):
        raw_hosts = [raw_hosts]
    if not isinstance(raw_hosts, (list, tuple)):
        log.error("dashboard.allowed_hosts=%r is not a list — only IP addresses allowed",
                  raw_hosts)
        raw_hosts = []
    hosts = []
    for entry in raw_hosts:
        name = entry.strip().lower().rstrip(".") if isinstance(entry, str) else ""
        if _HOSTNAME_RE.fullmatch(name):
            hosts.append(name)
        else:
            log.warning("dashboard.allowed_hosts: %r is not a host name — ignored", entry)
    return mode, tuple(networks), tuple(hosts)


# ── Album art (GET /api/media/cover) ─────────────────────────────────────
#: Larger files are not served (autoapp's patch writes at most 4 MiB).
_COVER_MAX_BYTES = 4 * 1024 * 1024


def _media_cover_version(value: Any) -> Optional[int]:
    """The payload's ``media_cover``: a positive int, else None."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _cover_mimetype(head: bytes) -> Optional[str]:
    """Image type from the first bytes; None = not a picture we serve.
    Sniffed, never trusted from a name: the file comes from the phone."""
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _read_cover(path: str) -> Optional[tuple[bytes, str]]:
    """``(bytes, mimetype)`` of the AA cover, or None (missing, too big, not
    an image, a symlink)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= _COVER_MAX_BYTES:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(_COVER_MAX_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(data) > _COVER_MAX_BYTES:
        return None
    mime = _cover_mimetype(data[:16])
    return (data, mime) if mime else None


def _access_decision(remote_addr: Any, method: str, endpoint: Optional[str],
                     mode: str, networks: tuple, host: Any = None,
                     allowed_hosts: tuple = (),
                     pilot: bool = False) -> Optional[tuple[str, str]]:
    """None = allowed; else ``(config_key, reason)`` for the 403.

    ``host`` is the request's ``Host`` header (checked for remote clients
    in readonly/tracking; a missing one is refused, browsers always send it).
    ``pilot`` (``dashboard.pilot.enabled``): the pilot's own routes
    (:data:`_PILOT_ENDPOINTS`) pass in readonly/tracking too — AFTER the
    network and Host checks; they authenticate the phone themselves (PIN
    pairing + token, src/dashboard/web_pilot.py). ``none`` closes them too.
    """
    ip = _client_ip(remote_addr)
    if ip is not None and ip.is_loopback:
        return None                         # the kiosk: always full access
    if mode == "full":
        return None
    if mode == "none":
        return ("dashboard.remote_access",
                "remote access is 'none': only the kiosk on this machine")
    if ip is None or not any(ip in net for net in networks):
        return ("dashboard.allowed_networks",
                f"{remote_addr} is outside dashboard.allowed_networks")
    if not _host_allowed(host, allowed_hosts):
        # repr + truncation: the header is the client's text and ends up
        # in the log line.
        return ("dashboard.allowed_hosts",
                f"Host {_host_name(host)[:64]!r} is neither an IP address nor "
                f"listed in dashboard.allowed_hosts (DNS rebinding guard)")
    if pilot and endpoint in _PILOT_ENDPOINTS:
        return None
    if mode == "readonly":
        if method not in _SAFE_METHODS:
            return ("dashboard.remote_access", "remote access is 'readonly': GET only")
        if endpoint not in _READONLY_ENDPOINTS:
            return ("dashboard.remote_access",
                    "remote access is 'readonly': not available from the network")
        return None
    # tracking
    if method in _SAFE_METHODS and endpoint in _TRACKING_ENDPOINTS:
        return None
    return ("dashboard.remote_access",
            "remote access is 'tracking': only /trips and /api/tracking/* from the network")


# ── Trips (src/location/tracker.py) ──────────────────────────────────────
_TRIPS_DEFAULT_LIMIT = 50
_LIMIT_RE = re.compile(r"-?[0-9]{1,9}")
_TRIPS_MAX_LIMIT = 500
#: Trips listed on the /trips page.
_TRIPS_PAGE_LIMIT = 100
#: SQLite INTEGER range; a larger id from the URL is simply "not found".
_MAX_TRIP_ID = 2**63 - 1
_TRIPS_CSP = ("default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
              "form-action 'none'; frame-ancestors 'none'")


def _clamp_limit(raw: Any) -> int:
    """``?limit=`` → int in 1..500 (default 50 when missing or not a number).

    One strict pattern instead of str methods: ``"--5".lstrip("-")`` passes
    isdigit() and int() then raised (HTTP 500 + traceback on demand), and
    isdigit() also accepts non-ASCII digits.
    """
    if raw is None:
        return _TRIPS_DEFAULT_LIMIT
    text = str(raw).strip()
    if not _LIMIT_RE.fullmatch(text):
        return _TRIPS_DEFAULT_LIMIT
    return min(max(int(text), 1), _TRIPS_MAX_LIMIT)


def _num_or_none(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _trip_json(trip: Any) -> Optional[dict]:
    """One tracker trip → the JSON the API returns (numbers only)."""
    if not isinstance(trip, dict):
        return None
    trip_id = trip.get("trip_id")
    if isinstance(trip_id, bool) or not isinstance(trip_id, int):
        return None
    points = trip.get("points")
    points = points if isinstance(points, int) and not isinstance(points, bool) else 0
    return {
        "trip_id": trip_id,
        "start_ts": _num_or_none(trip.get("start_ts")),
        "end_ts": _num_or_none(trip.get("end_ts")),
        "distance_km": _num_or_none(trip.get("distance_km")),
        "avg_speed": _num_or_none(trip.get("avg_speed")),
        "max_speed": _num_or_none(trip.get("max_speed")),
        "points": points,
        "gpx_url": f"/api/tracking/trips/{trip_id}.gpx" if points else None,
    }


def _local_time(ts: Any, fmt: str) -> str:
    ts = _num_or_none(ts)
    if ts is None:
        return ""
    try:
        return time.strftime(fmt, time.localtime(ts))
    except (OverflowError, OSError, ValueError):
        return ""


def _render_refuels_html(refuels: Optional[list]) -> str:
    """The "Tankowania" table of /trips (None = module off → nothing).

    Built from _fuel_refuel_json entries — numbers and flags only, every
    cell still escaped. A table with inline styles (the page's CSP allows
    no stylesheet) that scrolls sideways on a narrow phone.
    """
    if refuels is None:
        return ""
    esc = html.escape

    def num(value, fmt, unit=""):
        if value is None:
            return "—"
        return (fmt.format(value) + unit).replace(".", ",")

    head = ("Data", "Litry", "Cena/l", "Licznik", "Do pełna", "Spalanie", "Dystans", "Koszt")
    th = "".join(f'<th style="text-align:left;padding:6px 8px;color:#a1a1aa;'
                 f'font-weight:600;white-space:nowrap">{esc(h)}</th>' for h in head)
    rows = []
    for r in refuels:
        iv = r.get("interval") or {}
        l100 = iv.get("l100") if iv else None
        km = iv.get("km") if iv else None
        if iv and l100 is not None and not iv.get("usable"):
            l100_txt = num(l100, "{:.1f}", " l/100 km") + " (pominięte)"
        else:
            l100_txt = num(l100, "{:.1f}", " l/100 km")
        src = {"odometer": " (licznik)", "ecu": " (sterownik)", "gps": " (GPS)"}.get(iv.get("source"), "") if km else ""
        cells = (_local_time(r.get("ts"), "%Y-%m-%d %H:%M") or "—",
                 num(r.get("litres"), "{:.2f}", " l"),
                 num(r.get("price_per_l"), "{:.2f}", " zł"),
                 num(r.get("odometer_km"), "{:.0f}", " km"),
                 "tak" if r.get("full") else "nie",
                 l100_txt,
                 num(km, "{:.0f}", " km") + src,
                 num(iv.get("cost") if iv else None, "{:.2f}", " zł"))
        rows.append("<tr>" + "".join(
            f'<td style="padding:6px 8px;border-top:1px solid #27272a;white-space:nowrap">'
            f'{esc(c)}</td>' for c in cells) + "</tr>")
    body = "".join(rows) if rows else (
        '<tr><td colspan="8" style="padding:8px;color:#a1a1aa">Brak zapisanych '
        'tankowań — przycisk „Zatankowano” jest na ekranie trasy w aucie.</td></tr>')
    return ('<h2 style="font-size:18px;margin:18px 0 6px 0">Tankowania</h2>'
            '<div style="overflow-x:auto;background:#18181b;border:1px solid #3f3f46;'
            'border-radius:12px"><table style="border-collapse:collapse;font-size:14px;'
            f'width:100%"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'
            '<p style="color:#71717a;font-size:12px;margin:6px 0 0 0">Spalanie liczone '
            'od pełna do pełna; dystans z licznika, a bez niego z GPS.</p>')


def _render_last_park_html(last: Optional[dict]) -> str:
    """"Ostatni postój" on /trips — escaped; the links come from
    :func:`_last_park_summary` (built from two rounded numbers)."""
    if last is None:
        return ""
    esc = html.escape
    when = _local_time(last["ts"], "%Y-%m-%d %H:%M")
    coords = f"{last['lat']:.5f}, {last['lon']:.5f}"
    btn = ('display:inline-block;margin:8px 8px 0 0;padding:8px 14px;border-radius:8px;'
           'color:#fff;text-decoration:none;font-weight:600;')
    return ('<h2 style="font-size:18px;margin:18px 0 6px 0">Ostatni postój</h2>'
            '<div style="background:#18181b;border:1px solid #3f3f46;border-radius:12px;'
            'padding:12px 14px;margin:0 0 10px 0">'
            f'<div style="color:#d4d4d8">{esc(when)} · {esc(coords)}'
            '</div>'
            f'<a href="{esc(last["osm_url"])}" rel="noopener noreferrer" '
            f'style="{btn}background:#b91c1c">Mapa (OpenStreetMap)</a>'
            f'<a href="{esc(last["geo_url"])}" style="{btn}background:#3f3f46">'
            'Otwórz w nawigacji</a></div>')


def _render_trips_html(trips: Optional[list], gps_line: str,
                       refuels: Optional[list] = None,
                       last_park: Optional[dict] = None) -> str:
    """The phone-browser trip list. Every dynamic value is HTML-escaped.

    Inline styles only (the dashboard's Tailwind is precompiled, and this
    page loads nothing else — its CSP forbids it).
    """
    esc = html.escape
    cards = []
    if trips is None:
        cards.append('<p style="color:#f59e0b">Rejestrator tras jest wyłączony '
                     '(modules.tracking) albo baza tras jest niedostępna.</p>')
    elif not trips:
        cards.append('<p style="color:#a1a1aa">Brak zapisanych tras.</p>')
    for raw in trips or []:
        trip = _trip_json(raw)
        if trip is None:
            continue
        start = _local_time(trip["start_ts"], "%Y-%m-%d %H:%M")
        end = _local_time(trip["end_ts"], "%H:%M") if trip["end_ts"] is not None else "w trakcie"
        dist = trip["distance_km"]
        avg = trip["avg_speed"]
        vmax = trip["max_speed"]
        stats = [f"{dist:.1f} km" if dist is not None else "— km",
                 f"śr. {avg:.0f} km/h" if avg is not None else "",
                 f"maks. {vmax:.0f} km/h" if vmax is not None else "",
                 f"{trip['points']} pkt"]
        link = (f'<a href="{esc(trip["gpx_url"])}" style="display:inline-block;margin-top:8px;'
                f'padding:8px 14px;border-radius:8px;background:#b91c1c;color:#fff;'
                f'text-decoration:none;font-weight:600">Pobierz GPX</a>'
                if trip["gpx_url"] else
                '<span style="display:inline-block;margin-top:8px;color:#71717a">brak punktów</span>')
        cards.append(
            '<div style="background:#18181b;border:1px solid #3f3f46;border-radius:12px;'
            'padding:12px 14px;margin:0 0 10px 0">'
            f'<div style="font-weight:700;font-size:16px">Trasa {esc(str(trip["trip_id"]))}</div>'
            f'<div style="color:#d4d4d8;margin-top:2px">{esc(start)} → {esc(end)}</div>'
            f'<div style="color:#a1a1aa;margin-top:2px">{esc(" · ".join(s for s in stats if s))}</div>'
            f'{link}</div>')
    return (
        '<!doctype html>\n<html lang="pl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Trasy — BCM</title></head>'
        '<body style="margin:0;padding:16px;background:#09090b;color:#f4f4f5;'
        'font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;font-size:15px;'
        'line-height:1.4">'
        '<h1 style="font-size:20px;margin:0 0 4px 0">Zapisane trasy</h1>'
        f'<p style="color:#a1a1aa;margin:0 0 14px 0">{esc(gps_line)}</p>'
        + _render_last_park_html(last_park)
        + _render_refuels_html(refuels)
        + '<h2 style="font-size:18px;margin:18px 0 6px 0">Trasy</h2>'
        + "".join(cards) +
        '<p style="color:#71717a;font-size:12px;margin-top:16px">GPX 1.1 — otworzysz go '
        'w aplikacji z mapami (np. OsmAnd, Google Earth).</p>'
        "</body></html>\n")


def _knob_ttl_ms(ttl_s: Any) -> int:
    """The knob lease TTL in ms for the payload, bounded to 1..30 s
    (src/input/knob_focus.py TTL_RANGE_S); 5000 for anything else."""
    if isinstance(ttl_s, bool) or not isinstance(ttl_s, (int, float)) or ttl_s != ttl_s:
        return 5000
    return int(min(30000, max(1000, round(float(ttl_s) * 1000))))


class WebViewer:
    """HTML5/Tailwind dashboard served via Flask + WebSocket.

    Provides real-time event bus data to the browser via WebSocket
    and accepts keyboard input from the browser.
    """

    def __init__(self, host: str = "0.0.0.0", port: int = 5002,
                 event_bus=None, config=None, bt_manager=None,
                 trip_computer=None, route_planner=None,
                 wifi_ap=None, boot_module_runs=None) -> None:
        self.host = host
        self.port = port
        self._event_bus = event_bus
        self._config = config
        self._bt_manager = bt_manager
        self._wifi_ap = wifi_ap
        self._trip_computer = trip_computer
        self._route_planner = route_planner
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._ws_clients: list = []
        self._ws_lock = threading.Lock()
        self._broadcast_thread: Optional[threading.Thread] = None
        # Kiosk readiness gate for the boot/wake splash. Starts False so the
        # splash always waits for a fresh paint; flipped True by App.init()
        # POSTing /api/ready, and reset to False (e.g. from the resume hook
        # via /api/ready-reset) so the splash replays on every wake instead
        # of self-dismissing against a stale flag from the previous boot.
        self._kiosk_ready = False

        # Path to the web frontend files
        self._web_dir = os.path.join(os.path.dirname(__file__), "web")

        # Pilot WWW (src/dashboard/web_pilot.py): the phone as remote,
        # touchpad and keyboard. Pairing state lives for the viewer's life;
        # the uinput device is created on the first pointer/key message.
        self._pilot_settings = _web_pilot.load_settings(config)
        self._pilot_pairing: Optional[_web_pilot.PilotPairing] = None
        if self._pilot_settings["enabled"]:
            self._pilot_pairing = _web_pilot.PilotPairing(
                self._pilot_settings["devices_path"])
        self._pilot_input = _web_pilot.VirtualInput()
        # Trip history addresses (src/trip/place_names.py), built with the app.
        self._place_names = None

        # Local music: library + mpv player (src/multimedia/, web_music.py).
        # The player subscribes to the media keys at once (music.enabled).
        self._music: Optional[_web_music.MusicService] = None
        music = _web_music.load_settings(config)
        if music["enabled"]:
            try:
                from src.multimedia.local_player import LocalPlayer
                from src.multimedia.music_library import MusicLibrary
                from src.multimedia.music_library import DownloadInbox
                lib = MusicLibrary(music["library_dir"])
                # jw.org opened on the BCM screen downloads into the kiosk
                # browser's folder; this sweeps it into the library.
                inbox = DownloadInbox(lib, music["inbox_dir"]) if music["inbox_dir"] else None
                if inbox is not None:
                    inbox.start()
                self._music = _web_music.MusicService(
                    lib, LocalPlayer(event_bus, lib.root), inbox=inbox,
                    event_bus=event_bus)
            except Exception:
                log.exception("Local music player unavailable")

        # AA touch injection (src/multimedia/aa_input.py), built on first use
        # so a dashboard without AA never starts the worker thread.
        self._aa_injector = None
        self._aa_injector_lock = threading.Lock()
        # ui.activity throttle (monotonic of the last publication; several
        # /ws/input threads share it).
        self._ui_activity_lock = threading.Lock()
        self._ui_activity_at: Optional[float] = None

        # Network access policy: last "refused" log time per client address
        # (monotonic; bounded — see _log_refusal).
        self._access_log_lock = threading.Lock()
        self._access_log_last: dict[str, float] = {}

        # POST /api/phone_tether/retry rate limit (monotonic: bcm-timesync
        # may move the wall clock right after the link comes up).
        self._tether_retry_lock = threading.Lock()
        self._tether_retry_last: Optional[float] = None
        # POST /api/car_phone/retry rate limit (monotonic, as above).
        self._car_phone_retry_lock = threading.Lock()
        self._car_phone_retry_last: Optional[float] = None
        # POST /api/car_phone_agent/pair rate limit (monotonic, as above).
        self._agent_pair_lock = threading.Lock()
        self._agent_pair_last: Optional[float] = None
        # POST /api/phone_sensors/test rate limit (monotonic, as above).
        self._sensors_test_lock = threading.Lock()
        self._sensors_test_last: Optional[float] = None
        # POST /api/voice/test rate limit (monotonic, as above).
        self._voice_test_lock = threading.Lock()
        self._voice_test_last: Optional[float] = None
        # POST /api/net/test: rate limit (monotonic), one worker at a time,
        # wall time of the last finished test (for the Settings row).
        self._net_test_lock = threading.Lock()
        self._net_test_last: Optional[float] = None
        self._net_test_running = False
        self._net_test_done_at: Optional[float] = None
        # The test itself (src/network/net_services.run_test) — a seam so
        # route tests never touch the network.
        self._net_test_runner = _net_services.run_test
        # /api/crash/* rate limits: last accepted request per route (monotonic).
        self._crash_lock = threading.Lock()
        self._crash_last: dict[str, float] = {}

        # POST /api/phone/dial rate limit: last accepted dial per bucket
        # ("kiosk" = loopback, "network" = everyone else), monotonic.
        self._dial_lock = threading.Lock()
        self._dial_last: dict[str, float] = {}

        # /aa/stream bookkeeping: generation ids of the live MJPEG streams
        # (oldest first) and each one's ffmpeg, so a newer stream can stop an
        # older one's capture even while that request thread is blocked.
        self._aa_stream_lock = threading.Lock()
        self._aa_stream_seq = 0
        self._aa_stream_active: list[int] = []
        self._aa_stream_procs: dict[int, Any] = {}

        # Which modules run in THIS process. /api/modules compares the saved
        # toggles with it, so "wymaga restartu BCM" appears only where a
        # restart would actually change something. main.py hands over what
        # it really started (``boot_module_runs`` — also right for a run
        # with --modules, which the config alone does not know about); only
        # without it (tests, the Pygame renderer) is it recomputed from the
        # config, which at this point still matches the start-up decision.
        if isinstance(boot_module_runs, dict):
            self._modules_boot_runs = {str(k): bool(v) for k, v in boot_module_runs.items()}
        else:
            self._modules_boot_runs = self._modules_runs(config)

        # Forward voice-AA trigger to autoapp (M key or tap on the mic icon)
        if event_bus:
            event_bus.subscribe("aa.voice_trigger", self._on_aa_voice_trigger)
            # Xvfb is torn down on stop/restart — drop queued touches and the
            # pressed-button state that belonged to the old X server.
            event_bus.subscribe("multimedia.openauto_status",
                                self._on_openauto_status)

    @staticmethod
    def _modules_runs(config) -> Optional[dict]:
        """``{name: runs}`` for this config; None if it cannot be resolved
        (no config, a plain dict in tests)."""
        if config is None or not hasattr(config, "is_module_enabled"):
            return None
        try:
            from src.core import modules_catalog
            return {name: st.runs for name, st in modules_catalog.module_states(config).items()}
        except Exception:
            log.exception("Module state snapshot failed")
            return None

    def _modules_payload(self, config) -> list:
        """/api/modules list: the catalog with requires/hardware/available/
        blocked_by/needs and, with a boot snapshot, restart_pending."""
        from src.core.modules_catalog import catalog_state
        return catalog_state(config, self._modules_boot_runs)

    def attach_trip(self, trip_computer, route_planner=None) -> None:
        """Attach trip computer + planner after construction.

        Used by the dashboard renderer which owns the TripComputer
        instance — it wires it up before calling ``start()``.
        """
        self._trip_computer = trip_computer
        if route_planner is not None:
            self._route_planner = route_planner

    def start(self) -> None:
        """Start the Flask web server in a background thread."""
        if not HAS_FLASK:
            log.warning("Flask not installed — web viewer disabled.")
            return

        self._running = True
        self._thread = threading.Thread(target=self._run_server, daemon=True)
        self._thread.start()

        # Start broadcast thread for pushing event bus data to WebSocket clients
        self._broadcast_thread = threading.Thread(
            target=self._broadcast_loop, daemon=True
        )
        self._broadcast_thread.start()

        log.info("Web viewer started at http://%s:%d", self.host, self.port)

    def stop(self) -> None:
        self._running = False
        injector = self._aa_injector
        if injector is not None:
            injector.stop()

    def _a1_zones(self) -> dict:
        """``a1_gauge_zones(config)``, read once (the thresholds live only in
        the YAML; a change needs a restart like the rest of the config)."""
        zones = getattr(self, "_a1_zones_cache", None)
        if zones is None:
            zones = self._a1_zones_cache = a1_gauge_zones(self._config)
        return zones

    def _a1_default_l100(self) -> float:
        """``a1_gauges.fuel.default_l100``, read once (like the zones)."""
        v = getattr(self, "_a1_l100_cache", None)
        if v is None:
            v = self._a1_l100_cache = a1_fuel_default_l100(self._config)
        return v

    def _tank_l(self) -> float:
        """The tank (fuel_sender.tank_capacity_litres) for the A1 range,
        read once (a bad value would log a warning on every payload)."""
        v = getattr(self, "_tank_l_cache", None)
        if v is None:
            v = _fuel_log.DEFAULT_TANK_L
            if self._config is not None:
                try:
                    v = _fuel_log.tank_capacity(self._config)
                except Exception:
                    pass
            self._tank_l_cache = v
        return v

    def _reserve_pct(self) -> Optional[float]:
        """The fuel reserve as % of the tank (fuel_sender.*), for the A1 bar."""
        if self._config is None:
            return None
        try:
            from src.trip.fuel_log import reserve_litres, tank_capacity
            tank = tank_capacity(self._config)
            return 100.0 * reserve_litres(self._config, tank) / tank
        except Exception:
            return None

    def _get_dashboard_data(self) -> dict:
        """Collect all current event bus values into a JSON-serializable dict."""
        bus = self._event_bus
        if bus is None:
            return {}

        def _val(topic: str, default: Any = None) -> Any:
            result = bus.get_last(topic)
            return result[0] if result is not None else default

        # Weather: weather.py publishes weather.current as a single dict
        _wc = _val("weather.current", {})
        if not isinstance(_wc, dict):
            _wc = {}

        _fuel_summary = _fuel_log_summary(self._config, _val("fuel.stats"))
        _ext, _ext_src = _ext_temp(bus.get_last("env.temperature"), _wc,
                                   _val("weather.status"), time.time())
        _now = time.time()
        # Same test main.py uses to start the DemoDataGenerator.
        _simulation = bool(self._config is not None
                           and getattr(self._config, "platform", "") == "x86"
                           and self._config.get("system.simulation", True))

        data = {
            # Engine
            "rpm": _val("obd.rpm", 0),
            "speed": _val("obd.speed", 0),
            "coolant_temp": _val("obd.coolant_temp", 0),
            "fuel_level": _val("obd.fuel_level", 50),
            "fuel_rate": _val("obd.fuel_rate", 0),
            "battery_voltage": _val("obd.battery_voltage", 12.6),
            "boost": _val("obd.boost", 0),
            "oil_pressure": _val("obd.oil_pressure", 0),
            # Trip
            "trip_distance": _val("trip.distance", 0),
            "trip_time": _val("trip.time_str", "00:00:00"),
            "trip_fuel_used": _val("trip.fuel_used", 0),
            "avg_speed": _val("trip.avg_speed", 0),
            "avg_consumption": _val("trip.avg_consumption", 0),
            "instant_consumption": _val("trip.instant_consumption", 0),
            # l/h for standing still, and where the trip's average comes from
            "trip_fuel_rate": _val("trip.fuel_rate"),
            "trip_style_l100": _val("trip.style_l100"),
            "trip_avg_source": _val("trip.avg_source"),
            "estimated_range": _val("trip.estimated_range", 0),
            # Service
            "service_km": _val("service.km_remaining", 4500),
            "oil_level_pct": _val("service.oil_level", -1),
            "tpms_pressures": _val("service.tpms_pressures", [0, 0, 0, 0]),
            # State
            "gear": _val("vehicle.gear", "N"),
            # Reverse / camera routing. The reverse view now lives on the MAIN
            # display (rear large + L/R side-cam insets + sensor bar + beep);
            # camera_active is the CameraController's resolved feed
            # ("rear"/"left"/"right"/None), reverse_gear the raw signal.
            "reverse_gear": _val("power.reverse_gear", False),
            "camera_active": _val("camera.active_feed", None),
            "defrost_active": _val("vehicle.defrost", False),
            # External
            # Top bar: the DS18B20 when fresh, else the real (not demo)
            # OpenWeatherMap temperature; never a made-up value.
            "ext_temp": _ext,
            "ext_temp_src": _ext_src,
            # GPS
            "gps_lat": _val("gps.lat", 0),
            "gps_lon": _val("gps.lon", 0),
            "gps_speed": _val("gps.speed", 0),
            "gps_heading": _val("gps.heading", 0),
            "gps_fix": _val("gps.fix", False),
            "gps_satellites": _val("gps.satellites", 0),
            # Which input feeds the GPS and whether it has a fix — Settings
            # shows it with a hint where to send NMEA (None = module off).
            "gps_state": _gps_state_summary(_val("gps.source_state"), self._config),
            # Weather
            "weather_condition": _wc.get("condition", ""),
            "weather_temp": _wc.get("temp", None),
            "weather_feels_like": _wc.get("feels_like", None),
            "weather_humidity": _wc.get("humidity", 0),
            "weather_wind_speed": _wc.get("wind_speed", 0),
            "weather_city": _val("weather.city", ""),
            "weather_forecast": _val("weather.forecast", []),
            "weather_lat": _val("weather.lat", None),
            "weather_lon": _val("weather.lon", None),
            # Increments each time the WeatherManager finishes an immediate
            # fetch after a location change — used by A4 Weather to drop
            # the "Loading..." spinner reactively (no hardcoded setTimeout).
            "weather_search_done": _val("weather.search_done", 0),
            # Weather warnings (modules.weather_alerts): A4 strip and the
            # top-bar icon; None = module off.
            "weather_alerts": _weather_alerts_summary(_val("weather.alert")),
            # TomTom incidents while driving (modules.traffic_alerts): the
            # live list on the route screen; None = module off.
            "traffic_alerts": _traffic_alerts_summary(_val("traffic.alert"),
                                                      _val("traffic.status")),
            # Travel plan (A3 Trip — only populated when destination is set)
            "trip_plan": (self._trip_computer.get_plan_dict()
                          if self._trip_computer else None),
            "trip_planning": _val("trip.planning", False),
            # Refuel log (src/trip/fuel_log.py) — A3 stats card and list.
            "fuel_log": _fuel_summary,
            # Service screen: due dates and what is wrong with the engine now
            "service_plan": _service_plan_summary(_val("service.plan")),
            "engine_alerts": _engine_alerts_json(_val("engine.alerts")),
            # A1 side bars: fuel (sensor → refuel-log estimate) and coolant.
            "a1_gauges": _a1_gauges(
                bus.get_last("obd.fuel_level"), bus.get_last("obd.coolant_temp"),
                _simulation, _fuel_summary, _now, self._reserve_pct(),
                bus.get_last(_coolant_gauge.TOPIC_TEMP), _val(_coolant_gauge.TOPIC_STATE),
                self._a1_zones(), self._tank_l(), _val("trip.avg_consumption"),
                self._a1_default_l100()),
            # Settings → "Wskaźniki" (Pro Micro gauge tap): fuel points and
            # the coolant calibration; None while neither module runs.
            "gauges": _gauges_summary(_val("vehicle.fuel_gauge"),
                                      _val(_coolant_gauge.TOPIC_STATE),
                                      bus.get_last("promicro.gauge"),
                                      _val("promicro.connected"), _now),
            # A5 / A7: real, fresh readings only (None = "brak danych").
            "live": _live_metrics(bus.get_last, _simulation, _now),
            # Gear, gear advice, course (src/vehicle/driver_hints.py)
            "drive": {"gear": _val("drive.gear"), "hint": _val("drive.gear_hint"),
                      "heading": _val("drive.heading"), "over": _val("drive.speed_over", 0)},
            # BT Media — or the local MP3 player while it owns the music
            # (src/multimedia/local_player.py): every now-playing card reads
            # these, and its buttons (bt.cmd.media) reach the local player.
            **_media_fields(bus.get_last),
            "music": _music_summary(_val("music.state")),
            # Next maneuver of the phone's navigation (A1 "Nawigacja").
            "nav": _nav_summary(_val(aa_nav.STEP_TOPIC)),
            # The local player exists (music.enabled) even before it ever
            # played: the A1 "Skąd muzyka?" sheet offers it then too. Its
            # window is the pilot page (/pilot?kiosk=1), so both must be on.
            "music_enabled": self._music is not None and bool(self._pilot_settings["enabled"]),
            # jw.org video the kiosk should stream (web_music MusicService
            # .video_payload: URL from the server's own catalogue on
            # jw.org's CDN, plus the last command for the player), or None.
            "jw_video": self._music.video_payload() if self._music is not None else None,
            # Album art from Android Auto (patched autoapp, openauto.py
            # AA_COVER_*): a counter that changes with every new cover —
            # the cache buster of GET /api/media/cover — or None. Hidden
            # while the local player owns the music (the cover is AA's).
            "media_cover": _media_cover_for(bus.get_last),
            # Connectivity
            "bt_connected": _val("bt.connected", False),
            "bt_available": self._bt_manager.available if self._bt_manager else False,
            "bt_call_state": _val("bt.call_state", "idle"),
            "bt_call_info": _val("bt.call_info", {}),
            # Revision of the PBAP phonebook / call history (newest publish
            # time, 0 = none yet): A8 reloads its lists when it changes.
            "bt_contacts_ts": _books_revision(bus),
            # Outcome of the last dial (src/multimedia/bluetooth.py): A8 drops
            # its instant "ringing" overlay when it failed. None = no dial yet.
            "bt_dial_result": _dial_result_summary(_val("bt.dial_result")),
            "aa_status": _val("multimedia.openauto_status", "unavailable"),
            # Why AA failed, from OpenAutoController ({"reason": ..., and on
            # give-up "exit_code"/"crashes"}; None = nothing known). A2 shows
            # the translated hint (i18n aa_err_<reason>) in its failed badge.
            "aa_error": _val("multimedia.openauto_error"),
            "aa_available": _val("multimedia.openauto_status", "unavailable") in (
                "running", "connected", "restarting"),
            "aa_auto_restart": _val("multimedia.aa_auto_restart",
                                   self._config.get("multimedia.aa_auto_restart", True) if self._config else True),
            # Bumped by OpenAutoController each time Xvfb (re)starts; A2
            # reconnects its MJPEG <img> when it changes.
            "aa_stream_epoch": _val("multimedia.aa_stream_epoch", 0),
            # The A2 crop of the RUNNING autoapp (None before AA first
            # started — A2 then uses aa_view from /api/config). Changes
            # only when AA restarts with other picture settings.
            "aa_view": self._aa_view_live(),
            # Settings → "Obraz Android Auto": saved picture settings differ
            # from the running autoapp's (keeps the "restart AA" hint true
            # after a restart from A2 / the watchdog).
            "aa_restart_needed": self._aa_restart_needed(),
            # The knob panel (src/core/knob_panel.py): the Audio screen shows
            # its "turn the knob" hint only when it is there. Changes when
            # the Pro Micro answers VER? or the first panel key is pressed.
            "knob_panel": self._knob_panel_present(),
            # The theme saved in the config (whitelisted). The kiosk follows
            # it (app.js _syncTheme), so a theme changed from another client
            # (a phone on the AP, a second tab) also moves the kiosk and its
            # Settings highlight — GET /api/config is read only at page load.
            "ui_theme": _ui_theme(self._config),
            "lte_connected": _val("lte.connected", False),
            # src/network/lte.py publishes lte.signal (0-5 bars); the old
            # lte.signal_strength key was never published, so this was 0.
            "lte_signal": _val("lte.signal", 0),
            # Internet from the phone (src/network/phone_tether.py).
            "phone_tether": _phone_tether_summary(_val("net.phone_tether")),
            # Where the weather on screen comes from (demo / cache / live)
            # and the last error (src/weather/weather.py, weather.status).
            "weather_status": _weather_status_summary(_val("weather.status")),
            # Settings "Internet i usługi" (modules.net_diag): uplink with
            # the internet probe, key presence + last result per service.
            "net_diag": _net_diag_summary(self._config, _val("net.phone_tether"),
                                          _val("net.car_phone"), self._net_test_running,
                                          self._net_test_done_at),
            # The phone mounted in the car (src/network/car_phone.py): USB
            # tethering, GPS forward, battery. None = module not running.
            "car_phone": _car_phone_summary(_val("net.car_phone")),
            # Settings "Czujniki telefonu" (src/sensors/phone_sensors.py):
            # per-type rate, last lux and its age, the test verdict, the
            # sensors forward. None = module not running.
            "phone_sensors": _phone_sensors_summary(
                _val(_phone_sensors.TOPIC_STATE), _val(_phone_sensors.TOPIC_TEST_RESULT),
                _val("net.car_phone")),
            # The Termux agent on that phone (src/network/car_phone_agent.py):
            # pairing / health for the Settings row. None = module not running.
            "car_phone_agent": _car_phone_agent_summary(
                _val(_AGENT_TOPIC),
                bool(self._config and self._config.get("modules.call112", False) is True)),
            # The crash SMS window (src/safety/crash_sms.py, crash.sms_state):
            # app.js shows #crash-modal on every screen from it. Whitelisted,
            # no phone numbers; None = module not running.
            "crash_sms": _crash_sms_summary(_val(_crash_sms.TOPIC_STATE)),
            # "Zadzwoń 112" in the same window (src/safety/call112.py,
            # crash.call112_state): the button's path, the call, the
            # dispatcher panel. None = module not running (no button).
            "call112": _call112_summary(_val(_call112.TOPIC_STATE)),
            # The alarm on the parked car, run by the phone
            # (src/safety/parking_guard.py, park.state): the Settings row
            # "Postój". None = module not running (no row).
            "parking_guard": _parking_guard_summary(_val(_parking_guard.TOPIC_STATE)),
            # The cabin watch on top of it, also run by the phone
            # (src/safety/cabin_watch.py, park.cabin_state): the Settings
            # row "Czuwanie kabiny" — state and the last event, never a
            # photo. None = module not running (no row).
            "cabin_watch": _cabin_watch_summary(_val(_cabin_watch.TOPIC_STATE)),
            # The car's position on the owner's Traccar server, sent by the
            # phone (src/network/traccar.py, traccar.state): the Settings row
            # "Traccar" — never the URL or the device id. None = not running.
            "traccar": _traccar_summary(_val(_traccar.TOPIC_STATE)),
            # Where the car last stood (src/location/last_park.py,
            # park.last_position): Settings "Ostatni postój" and /trips.
            "last_park": _last_park_summary(_val(_last_park.TOPIC)),
            # Pilot WWW (src/dashboard/web_pilot.py): number of paired
            # phones and whether a PIN is being shown — NEVER the PIN (this
            # payload is network-visible in readonly); the kiosk fetches it
            # from the loopback-only /api/pilot/kiosk. None = pilot off.
            # pan_ip: the head unit's own address on the phone's Bluetooth
            # PAN (bnep0), a second way to reach /pilot besides AA Wi-Fi.
            "web_pilot": ({**self._pilot_pairing.summary(),
                           "pan_ip": _pilot_pan_ip(_val("net.phone_tether"))}
                          if self._pilot_pairing is not None else None),
            # Automatic brightness (src/power/brightness.py, modules.
            # auto_brightness): the Settings row "Jasność ekranu" and the
            # kiosk's dimming overlay (app.js → components/dim_overlay.js,
            # below the crash window and the reverse camera). Both None =
            # module not running = no row and no overlay (production).
            "auto_brightness": _auto_brightness_summary(_val(_brightness.TOPIC_STATE)),
            "display_dim": _display_dim_summary(_val(_brightness.TOPIC_DIM)),
            # Spoken warnings (src/audio/voice_announce.py, voice.status):
            # the Settings row "Komunikaty głosowe". None = module not running.
            "voice_announce": _voice_summary(_val(_voice.STATUS_TOPIC)),
            # The session after a remote wake (src/power/remote_session.py,
            # plan E, the buffered build): the global "Wybudzono" banner
            # (app.js → components/wake_banner.js) and the Settings row.
            # None = module not running (no banner, no row — production).
            "remote_session": _remote_session_summary(_val(_remote_session.TOPIC_STATE)),
            # Seat heating / ventilation (src/vehicle/seat_climate.py): the
            # bars at the screen's edges (components/seat_bars.js).
            "seat_bars": _seat_bars.layout(
                self._config, running=_seat_climate.get_seat_climate() is not None),
            "seats": _seats_summary(_val(_seat_climate.TOPIC_STATE)),
            # Phone battery / signal / operator for the top bar
            # (src/multimedia/phone_status.py). Re-sanitised here: values come
            # from the phone; None = module not running (no cluster drawn).
            "phone_status": _phone_status_summary(_val("bt.phone_status")),
            # Audio
            "audio_volume": _val("audio.volume", 70),
            "audio_muted": _val("audio.mute_changed", False),
            "audio_eq_preset": _val("audio.eq_preset", "jazz"),
            "audio_eq_gains": _val("audio.eq_gains", [0] * 10),
            "audio_spectrum": _val("audio.spectrum", [0] * 16),
            # {mode: real|simulated|waiting, target, tool, reason} from
            # src/audio/spectrum.py — diagnostics; None = analyser off.
            "audio_spectrum_state": _val("audio.spectrum_state"),
            "audio_bass": _val("audio.bass", 0),
            "audio_treble": _val("audio.treble", 0),
            "audio_fader": _val("audio.fader", 0),
            "audio_balance": _val("audio.balance", 0),
            # Rear section of the Audio screen: settings changed by another
            # client and the rear matrix appearing / going away (graph
            # start, matrix failure) — updated in place, no reload.
            "audio_rear": _audio_rear_summary(_val("audio.rear")),
            "audio_channels": _audio_channels_summary(_val("audio.channels")),
            # Active source of the per-source volume adjust (whitelisted
            # name or None): highlighted live on the Audio screen.
            "audio_source": self._audio_source_payload(),
            # Knob focus (src/input/knob_focus.py): the slider the panel
            # knob drives and a CUMULATIVE step counter (seq = the lease) —
            # not edge-triggered, two detents in one frame must both count.
            "knob_focus": self._knob_focus_payload(),
            # Notifications (src/core/notifications.py) — expired entries are
            # dropped here, the topic itself is only republished on news.
            "notifications": active_notifications(_val("system.notifications", [])),
            # Vehicle status (from Arduino serial)
            "vehicle_doors": _val("vehicle.doors", {}),
            "vehicle_handbrake": _val("vehicle.handbrake", False),
            "vehicle_cruise": _val("vehicle.cruise", False),
            "vehicle_immo_ok": _val("vehicle.immo_ok", True),
            "vehicle_airbag_ok": _val("vehicle.airbag_ok", True),
            "vehicle_rain": _val("vehicle.rain", False),
            # Parking
            "parking_distances": _val("parking.distances", []),
            "parking_active": _val("parking.active", False),
            "parking_state": _val("parking.state"),
            # SWC navigation (edge-triggered — see reset below)
            "navigate_aa": _val("input.navigate_aa", False),
            "home": _val("input.home", False),
            "screen_next": _val("input.screen_next", False),
            # The voice assistant: "pokaż pogodę" and its bubble
            "show_screen": _show_screen(_val(_assistant_actions.TOPIC_SHOW_SCREEN)),
            "assistant": _assistant_summary(_val(_assistant.TOPIC)),
        }
        # The browser's DataStore only fires subscribers on value *change*, so
        # a latched True would navigate once and never again (and would nav
        # spuriously on reload). Emit True for exactly one broadcast frame then
        # reset to False, so every HOME/NAV press re-fires.
        for _nav in ("input.navigate_aa", "input.home", "input.screen_next"):
            if _val(_nav, False):
                bus.publish(_nav, False)
        if _val(_assistant_actions.TOPIC_SHOW_SCREEN) is not None:
            bus.publish(_assistant_actions.TOPIC_SHOW_SCREEN, None)
        # Which backend process this is. splash.js replays the boot/wake
        # splash on a reconnect only when this changes (a real BCM restart or
        # a wake that restarted it), not on every WebSocket gap — a short drop
        # used to look exactly like "BCM restarted".
        data["_server_instance"] = SERVER_INSTANCE
        return data

    def _handle_browser_key(self, key: str, local: bool = True) -> None:
        """Map browser key to event bus input.

        ``local`` (loopback = the kiosk) keys go to ``input.raw_keyname``.
        Keys from any other /ws/input client (a phone on the AP) go to
        ``input.raw_keyname_remote``: the dispatcher treats them as plain
        keys, so they never move a slider the kiosk's knob focus holds.
        """
        if self._event_bus is None:
            return
        mapped = _BROWSER_KEY_MAP.get(key, key.lower())
        topic = "input.raw_keyname" if local else "input.raw_keyname_remote"
        self._event_bus.publish(topic, mapped)
        log.debug("Browser key: %s -> %s", key, mapped)

    def _on_aa_voice_trigger(self, topic: str, value, timestamp: float) -> None:
        """Press AA's voice control when the voice button is pressed.

        ``multimedia.aa_voice_method``: ``key`` sends the M key (autoapp:
        Qt::Key_M -> MICROPHONE_1), ``tap`` (default) taps the AA mic icon.
        The key only works when the running autoapp was started with
        VoiceCommandButton=true (there was a mic at the time); otherwise
        this falls back to the tap. Whether a press may reach AA at all
        (no mic -> notification) is decided upstream in VoiceAAHandler.

        Goes through the touch injector: same canvas size as Xvfb and the
        touch path (this used to read display.multimedia.* with a 504 px
        fallback), serialised with touches, and no 2 s subprocess call on
        the event-bus thread.
        """
        if not value:
            return
        from src.input.voice_aa import voice_method
        method = voice_method(self._config)
        injector = self._get_aa_injector()
        if method == "key":
            openauto = self._openauto()
            if openauto is not None and getattr(openauto, "voice_button_enabled", True) is False:
                log.info("Voice-AA: VoiceCommandButton is off in the running "
                         "autoapp (no mic when AA started) — tapping instead")
            elif injector is None or not injector.submit_key("m", client="voice"):
                log.warning("Voice-AA: key could not be queued (xdotool missing?)")
                return
            else:
                log.info("Voice-AA: sending the voice key (M) to autoapp")
                return
        rel_x, rel_y = 0.05, 0.08
        if injector is None or not injector.submit("tap", rel_x, rel_y, client="voice"):
            log.warning("Voice-AA: tap could not be queued (xdotool missing?)")
            return
        px, py = injector.to_pixels(rel_x, rel_y) or (0, 0)
        log.info("Voice-AA: tapping AA mic icon at (%d, %d)", px, py)

    # ── Trips / GPS helpers ──────────────────────────────────────────────

    def _tracker(self) -> Any:
        """The running GPSTracker (``tracking._internals``), or None."""
        if self._event_bus:
            result = self._event_bus.get_last("tracking._internals")
            if result and isinstance(result[0], dict):
                return result[0].get("tracker")
        return None

    def _gps_status_line(self) -> str:
        """One line about the GPS for the /trips page (shown escaped)."""
        bus = self._event_bus
        if bus is None:
            return "GPS: brak danych"
        fix = bus.get_last("gps.fix")
        state = bus.get_last("gps.source_state")
        info = state[0] if state and isinstance(state[0], dict) else {}
        if fix is None and not info:
            return "GPS: brak danych (moduł location wyłączony albo brak sygnału)"
        if fix is not None and fix[0] is True:
            source = str(info.get("source") or "")[:16]
            peer = str(info.get("peer") or "")[:64]
            detail = ", ".join(x for x in (source, peer) if x)
            return f"GPS: jest pozycja ({detail})" if detail else "GPS: jest pozycja"
        return "GPS: brak pozycji — sprawdź aplikację GPS w telefonie"

    def _emergency_numbers(self) -> frozenset:
        """oFono's EmergencyNumbers via the BluetoothManager (empty if unknown)."""
        getter = getattr(self._bt_manager, "emergency_numbers", None)
        if not callable(getter):
            return frozenset()
        try:
            return frozenset(getter())
        except Exception:
            log.debug("emergency_numbers() failed", exc_info=True)
            return frozenset()

    def _log_refusal(self, addr: str, method: str, path: str, key: str, reason: str,
                     level: int = logging.INFO) -> None:
        """A log line for a refused request, at most once a minute per address."""
        now = time.monotonic()
        with self._access_log_lock:
            last = self._access_log_last.get(addr)
            if last is not None and 0 <= now - last < _ACCESS_LOG_EVERY_S:
                return
            if len(self._access_log_last) >= 256:
                self._access_log_last.clear()
            self._access_log_last[addr] = now
        emit = log.warning if level >= logging.WARNING else log.info
        emit("Refused %s %r from %s: %s (%s; further refusals from this "
             "address are not logged for %.0f s)", method, path[:100], addr,
             reason, key, _ACCESS_LOG_EVERY_S)

    # ── Android Auto helpers ─────────────────────────────────────────────

    def _openauto(self) -> Any:
        """The running OpenAutoController, if the multimedia module is up."""
        if self._event_bus:
            result = self._event_bus.get_last("multimedia._internals")
            if result and result[0]:
                return result[0].get("openauto")
        return None

    def _aa_running_geometry(self) -> Optional[dict]:
        """The geometry the running autoapp / Xvfb were started with
        (OpenAutoController publishes it as ``multimedia.aa_geometry`` on
        every start), None before the first start. A Settings change to
        aa_fit / aa_resolution / aa_dpi only reaches it on the next AA
        start, so the capture, crop and touch mapping follow this, not the
        config."""
        if not self._event_bus:
            return None
        try:
            last = self._event_bus.get_last("multimedia.aa_geometry")
        except Exception:
            return None
        geo = last[0] if last else None
        if isinstance(geo, dict) and isinstance(geo.get("canvas"), (list, tuple)) \
                and len(geo["canvas"]) == 2:
            return geo
        return None

    def _aa_view_now(self) -> dict:
        """``aa_view`` of what is running (or of the config before AA ever
        started) — the A2 crop."""
        return _aa_view(self._config, self._aa_running_geometry())

    def _aa_view_live(self) -> Optional[dict]:
        """``aa_view`` of the running autoapp for the live data push; None
        before AA first started."""
        running = self._aa_running_geometry()
        return _aa_view(self._config, running) if running is not None else None

    def _aa_restart_needed(self) -> bool:
        """True when the saved AA picture settings differ from what the
        running autoapp was started with (Settings: "restart AA")."""
        try:
            from src.multimedia.openauto import aa_geometry_differs
            return aa_geometry_differs(self._aa_running_geometry(), self._config)
        except Exception:
            log.debug("AA restart check failed", exc_info=True)
            return False

    def _aa_settings(self) -> dict:
        """Settings → "Obraz Android Auto": the saved fit / resolution / DPI
        plus whether an AA restart is needed to apply them."""
        try:
            from src.multimedia.openauto import aa_settings
            out = aa_settings(self._config)
        except Exception:
            log.debug("AA settings unavailable", exc_info=True)
            out = {"fit": "stretch", "resolution": "720p", "dpi": 140}
        out["restart_needed"] = self._aa_restart_needed()
        return out

    def _display_info(self) -> dict:
        """Settings → "Ekran": the main screen profile in effect."""
        return _display_summary(self._config, self._event_bus)

    def _knob_panel_present(self) -> bool:
        try:
            profile = _display_profile.resolve(self._config).get("profile")
            return _knob_panel.state(self._config, self._event_bus, profile).get("present") is True
        except Exception:
            log.debug("knob panel state unavailable", exc_info=True)
            return False

    def _aa_canvas_size(self) -> tuple[int, int]:
        """AA canvas size — the one Xvfb, the MJPEG capture and touch use.

        The running AA's snapshot (``_aa_running_geometry``) first, so a
        Settings change cannot resize the capture or the touch mapping
        under a running autoapp. Imported lazily so the web viewer doesn't
        hard-fail if the multimedia module is missing (e.g. when AA is
        disabled). The openauto helper handles a missing config itself
        (panel default), so there is a single fallback size for the whole
        AA path.
        """
        running = self._aa_running_geometry()
        if running is not None:
            try:
                w, h = (int(v) for v in running["canvas"])
                if w > 0 and h > 0:
                    return w, h
            except (TypeError, ValueError):
                pass
        try:
            from src.multimedia.openauto import _aa_canvas_size
            return _aa_canvas_size(self._config)
        except Exception:
            log.debug("AA canvas size lookup failed", exc_info=True)
            return _AA_FALLBACK_CANVAS

    def _get_aa_injector(self) -> Any:
        """The touch injector, created on first use; None if it can't be."""
        if self._aa_injector is None:
            with self._aa_injector_lock:
                if self._aa_injector is None:
                    try:
                        from src.multimedia.aa_input import AATouchInjector
                        self._aa_injector = AATouchInjector(size_fn=self._aa_canvas_size)
                    except Exception:
                        log.exception("AA touch injector unavailable")
                        return None
        return self._aa_injector

    def _release_aa_touch(self, client_key: Hashable) -> None:
        """Release the AA button if ``client_key`` holds it. Never raises."""
        injector = self._aa_injector
        if injector is None:
            return
        try:
            injector.release(client_key)
        except Exception:
            log.debug("AA touch release failed", exc_info=True)

    def _on_openauto_status(self, topic: str, value: Any, timestamp: float) -> None:
        if value in ("stopped", "restarting"):
            injector = self._aa_injector
            if injector is not None:
                injector.reset()

    def _note_ui_activity(self, kind: str, local: bool) -> None:
        """Publish ``ui.activity`` (throttled) when the KIOSK was used.

        Why: after a remote wake (src/power/remote_session.py) the computer
        is put back to sleep after ``idle_suspend_min`` without use — and a
        driver who is touching the screen or Android Auto is using it, even
        without a steering-wheel button. Only loopback clients count (the
        kiosk on this machine), like the loopback-only hold route: a phone
        on the car's network must not keep the computer awake on the bank.
        Never raises; at most one publication per
        :data:`_UI_ACTIVITY_MIN_INTERVAL_S`.
        """
        if not local or self._event_bus is None or kind not in _UI_ACTIVITY_KINDS:
            return
        now = time.monotonic()
        with self._ui_activity_lock:
            last = self._ui_activity_at
            if last is not None and 0.0 <= now - last < _UI_ACTIVITY_MIN_INTERVAL_S:
                return
            self._ui_activity_at = now
        try:
            self._event_bus.publish("ui.activity", kind)
        except Exception:
            log.debug("Publishing ui.activity failed", exc_info=True)

    def _handle_input_message(self, msg: Any, client_key: Hashable = None,
                              local: bool = False) -> bool:
        """Dispatch one /ws/input message. Never raises; True if acted on.

        Accepts the raw WebSocket payload (str/bytes) or an already decoded
        dict. Messages:
          ``{"type": "keydown", "key": "<KeyboardEvent.key>"}``
          ``{"type": "aa_touch", "action": "down|move|up|cancel|tap",
             "x": 0..1, "y": 0..1}``
          ``{"type": "activity"}`` — the kiosk was touched (sent by
             components/wake_banner.js, throttled, only during a session
             after a remote wake); nothing but :meth:`_note_ui_activity`.
          ``{"type": "knob_focus", "target": "<slider>" | null}`` — the
             Audio screen asks for (or gives back) the panel knob
             (src/input/knob_focus.py). Loopback (the kiosk) only: a phone
             on the AP must not be able to take the volume knob away.
        Anything else — oversized, not JSON, wrong types — is dropped.
        ``local``: the connection comes from loopback (the kiosk) — only
        then does any of this count as ``ui.activity``.
        """
        try:
            if isinstance(msg, (bytes, bytearray)):
                if len(msg) > _MAX_INPUT_MESSAGE:
                    return False
                msg = bytes(msg).decode("utf-8")
            if isinstance(msg, str):
                if len(msg) > _MAX_INPUT_MESSAGE:
                    return False
                data = json.loads(msg)
            else:
                data = msg
            if not isinstance(data, dict):
                return False
            kind = data.get("type")
            if kind == "keydown":
                key = data.get("key")
                if not isinstance(key, str) or not key or len(key) > _MAX_KEY_NAME:
                    return False
                self._handle_browser_key(key, local)
                self._note_ui_activity("key", local)
                return True
            if kind == "aa_touch":
                injector = self._get_aa_injector()
                if injector is None:
                    return False
                ok = injector.submit(data.get("action"), data.get("x"),
                                     data.get("y"), client=client_key)
                if ok:
                    self._note_ui_activity("touch", local)
                return ok
            if kind == "activity":
                self._note_ui_activity("touch", local)
                return local
            if kind == "knob_focus":
                return self._handle_knob_focus(data, client_key, local)
            return False
        except Exception:
            log.debug("Dropped malformed /ws/input message", exc_info=True)
            return False

    def _get_knob_focus(self) -> Any:
        """The running KnobFocus (``input._internals``), or None."""
        if self._event_bus is None:
            return None
        try:
            result = self._event_bus.get_last("input._internals")
        except Exception:
            return None
        internals = result[0] if result else None
        if isinstance(internals, dict):
            return internals.get("knob_focus")
        return None

    def _handle_knob_focus(self, data: dict, client_key: Hashable,
                           local: bool) -> bool:
        """``{"type": "knob_focus", "target": ...}`` from /ws/input.

        Only the ``target`` field is read: a whitelisted slider name takes
        the lease for this connection, ``null`` gives it back (only if this
        connection holds it). Anything else is dropped.
        """
        if not local:
            return False
        from src.input.knob_focus import valid_target
        knob = self._get_knob_focus()
        if knob is None:
            return False
        target = data.get("target")
        if target is None:
            knob.release("kiosk", owner=client_key)
            return True
        if not valid_target(target):
            return False
        ok = bool(knob.set(target, owner=client_key))
        if ok:
            self._note_ui_activity("touch", local)
        return ok

    def _audio_source_payload(self) -> Optional[str]:
        """The source the per-source VOLUME ADJUST applies to right now
        (``PipeWireController.active_source``), for the Audio screen's
        "Głośność" tab to highlight its row. Whitelisted against
        dsp.VOLUME_ADJUST_SOURCES; None = unknown / none / no controller.
        A cheap property (three flags read under no lock), fine per frame.
        None during a phone call too: call audio gets no source adjust
        (``pipewire_ctrl._source_adjust_db``), so no row is "playing"."""
        if self._event_bus is None:
            return None
        try:
            result = self._event_bus.get_last("audio._internals")
            internals = result[0] if result else None
            pw = internals.get("pipewire") if isinstance(internals, dict) else None
            if pw is None or getattr(pw, "call_active", False) is True:
                return None
            src = getattr(pw, "active_source", None)
        except Exception:
            return None
        from src.audio.dsp import VOLUME_ADJUST_SOURCES
        return src if isinstance(src, str) and src in VOLUME_ADJUST_SOURCES else None

    def _knob_focus_payload(self) -> dict:
        """``{"target": str|None, "seq": int, "steps": int, "ttl_ms": int}``
        for the payload (target None = no lease, or the input module is off;
        ttl_ms = the backend idle timeout, so the kiosk's timeout bar and
        release match swc.knob_focus_ttl_s)."""
        knob = self._get_knob_focus()
        if knob is not None:
            try:
                st = knob.state()
                if isinstance(st, dict):
                    return {"target": st.get("target"), "seq": int(st.get("seq", 0)),
                            "steps": int(st.get("steps", 0)),
                            "ttl_ms": _knob_ttl_ms(getattr(knob, "ttl_s", None))}
            except Exception:
                log.debug("knob_focus.state() failed", exc_info=True)
        return {"target": None, "seq": 0, "steps": 0, "ttl_ms": _knob_ttl_ms(None)}

    def _serve_input_ws(self, ws: Any, local: bool = False) -> None:
        """Read loop of one /ws/input connection.

        Keyboard (SWC pod, OSK) and AA touch share this socket. Message
        handling lives in _handle_input_message(), which never raises: this
        loop used to break on ANY exception, so one malformed message
        silently killed keyboard input until the page was reloaded.
        ``local``: the client is on loopback (the kiosk) — see
        :meth:`_note_ui_activity`.
        """
        client_key = id(ws)
        log.info("WebSocket client connected (input)")
        try:
            while self._running:
                try:
                    msg = ws.receive(timeout=1)
                except Exception:
                    break  # connection closed
                if msg is None:
                    continue
                self._handle_input_message(msg, client_key, local=local)
        finally:
            # A finger still down when the socket drops would leave the AA
            # button pressed — release whatever this client holds.
            self._release_aa_touch(client_key)
            # A kiosk that reloads or crashes must not keep the volume knob
            # captured (KnobFocus also times out by itself).
            if local:
                knob = self._get_knob_focus()
                if knob is not None:
                    try:
                        knob.release("kiosk disconnected", owner=client_key)
                    except Exception:
                        log.debug("Knob focus release failed", exc_info=True)
            log.info("WebSocket client disconnected (input)")

    def _aa_stream_alive(self, generation: int) -> bool:
        with self._aa_stream_lock:
            return generation in self._aa_stream_active

    @staticmethod
    def _terminate_stream_proc(proc: Any) -> None:
        """SIGTERM a retired stream's ffmpeg without waiting. Never raises.

        Reaping (wait/kill) stays with the generator that owns ``proc``: the
        newer request must not block on it.
        """
        try:
            proc.terminate()
        except Exception:
            log.debug("AA stream: terminating a retired ffmpeg failed", exc_info=True)

    def _aa_mjpeg_frames(self, popen: Any = None):
        """Yield multipart MJPEG parts captured from Xvfb (:99) by ffmpeg.

        * reads with poll() (``_AA_STREAM_READ_TIMEOUT_S``) and ends the
          stream after ``_AA_STREAM_STALL_S`` without a complete frame, so a
          dead X server frees the thread and ffmpeg;
        * at most ``_AA_STREAM_MAX_CLIENTS`` streams live at once — a new one
          retires the oldest and terminates its ffmpeg right away (that
          generator may be blocked in ``yield`` behind a stalled client and
          would otherwise keep x11grab + JPEG encoding running); the old
          loop then ends on EOF / the liveness check once its write returns.

        ``popen`` is a test seam (``subprocess.Popen`` by default).
        """
        w, h = self._aa_canvas_size()
        retired_procs = []
        with self._aa_stream_lock:
            self._aa_stream_seq += 1
            generation = self._aa_stream_seq
            self._aa_stream_active.append(generation)
            while len(self._aa_stream_active) > _AA_STREAM_MAX_CLIENTS:
                retired = self._aa_stream_active.pop(0)
                retired_proc = self._aa_stream_procs.pop(retired, None)
                if retired_proc is not None:
                    retired_procs.append(retired_proc)
                log.info("AA stream %d retired by newer stream %d", retired, generation)
        for retired_proc in retired_procs:
            self._terminate_stream_proc(retired_proc)
        proc = None
        try:
            try:
                # bufsize=0: a raw pipe, so poll() readiness and os.read()
                # agree (a buffered reader can hide data from poll()).
                proc = (popen or subprocess.Popen)(
                    ["ffmpeg", "-f", "x11grab", "-framerate", "25",
                     "-video_size", f"{w}x{h}",
                     "-draw_mouse", "0",
                     "-i", ":99",
                     "-f", "mjpeg", "-q:v", "3",
                     "-an", "pipe:1"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    bufsize=0,
                )
            except Exception as e:
                log.warning("AA stream: ffmpeg could not start: %s", e)
                return
            with self._aa_stream_lock:
                # Retired while ffmpeg was starting? Then the loop below ends
                # at once and the finally block stops this proc.
                if generation in self._aa_stream_active:
                    self._aa_stream_procs[generation] = proc
            fd = proc.stdout.fileno()
            poller = select.poll()
            poller.register(fd, select.POLLIN | select.POLLHUP)
            timeout_ms = int(_AA_STREAM_READ_TIMEOUT_S * 1000)
            buf = b""
            SOI = b"\xff\xd8"
            EOI = b"\xff\xd9"
            last_frame = time.monotonic()
            while self._aa_stream_alive(generation):
                if time.monotonic() - last_frame > _AA_STREAM_STALL_S:
                    log.info("AA stream %d: no frame for %.0fs — closing",
                             generation, _AA_STREAM_STALL_S)
                    break
                try:
                    if not poller.poll(timeout_ms):
                        continue
                    # Readable, hung up or invalid: os.read() returns data,
                    # b"" (EOF) or raises — each handled below.
                    chunk = os.read(fd, 65536)
                except (OSError, ValueError) as e:
                    log.debug("AA stream %d: read failed: %s", generation, e)
                    break
                if not chunk:
                    break  # ffmpeg exited (no X server, killed, …)
                buf += chunk
                while True:
                    start = buf.find(SOI)
                    if start == -1:
                        buf = b""
                        break
                    end = buf.find(EOI, start + 2)
                    if end == -1:
                        buf = buf[start:]
                        break
                    frame = buf[start:end + 2]
                    buf = buf[end + 2:]
                    last_frame = time.monotonic()
                    yield (b"--frame\r\n"
                           b"Content-Type: image/jpeg\r\n\r\n"
                           + frame + b"\r\n")
                if len(buf) > _AA_STREAM_MAX_BUFFER:
                    buf = b""
        finally:
            with self._aa_stream_lock:
                if generation in self._aa_stream_active:
                    self._aa_stream_active.remove(generation)
                self._aa_stream_procs.pop(generation, None)
            if proc is not None:
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()  # ffmpeg ignored SIGTERM — don't leak it
                        proc.wait(timeout=3)
                except Exception:
                    log.debug("AA stream: ffmpeg cleanup failed", exc_info=True)
                try:
                    proc.stdout.close()
                except Exception:
                    pass

    def _broadcast_loop(self) -> None:
        """Periodically broadcast event bus data to all WebSocket clients."""
        while self._running:
            try:
                # No clients — skip the ~60 event-bus reads + JSON dump
                # instead of burning CPU at 15 FPS into the void.
                with self._ws_lock:
                    has_clients = bool(self._ws_clients)
                if not has_clients:
                    time.sleep(0.2)
                    continue

                data = self._get_dashboard_data()
                payload = json.dumps(data, default=str)

                # Send OUTSIDE the lock — a half-open/slow client used to
                # block connect/disconnect handlers (same lock) and every
                # other client for the duration of its send().
                with self._ws_lock:
                    clients = list(self._ws_clients)
                dead = []
                for ws in clients:
                    try:
                        ws.send(payload)
                    except Exception:
                        dead.append(ws)
                if dead:
                    with self._ws_lock:
                        for ws in dead:
                            if ws in self._ws_clients:
                                self._ws_clients.remove(ws)
            except Exception:
                log.exception("Broadcast error")

            time.sleep(0.066)  # ~15 FPS

    def _run_server(self) -> None:
        app = self._build_app()
        # threaded=True: the dashboard renders fire many concurrent
        # GETs (radio status, wifi config, BT lists, music, weather…)
        # plus the touch input WS. A single-threaded werkzeug serializes
        # everything, so a slow handler (e.g. bluetoothctl scan, nmcli)
        # stalls every other endpoint and the UI feels frozen on touch.
        app.run(host=self.host, port=self.port, debug=False,
                use_reloader=False, threaded=True)

    def _build_app(self) -> "Flask":
        """Create the Flask app with every route, without serving it.

        Split from _run_server() so tests can drive the real routes through
        ``_build_app().test_client()`` instead of copying them.
        """
        app = Flask(__name__, static_folder=self._web_dir)
        # Bound what a browser may send over a WebSocket: the client never
        # sends anything on /ws, and /ws/input messages are ~100 bytes
        # (_handle_input_message drops anything over _MAX_INPUT_MESSAGE).
        # simple-websocket's default is unlimited; a larger frame now closes
        # that one socket and the page reconnects.
        app.config.setdefault("SOCK_SERVER_OPTIONS", {"max_message_size": 64 * 1024})
        sock = Sock(app)
        viewer = self

        # --- Network access policy (see _access_decision) ---
        access_mode, access_networks, access_hosts = _load_access_policy(viewer._config)
        log.info("Remote access: %s%s (the kiosk on this machine always has full access)",
                 access_mode,
                 "" if access_mode in ("full", "none") else
                 " from " + ", ".join(str(n) for n in access_networks)
                 + "; Host: IP addresses" + "".join(", " + h for h in access_hosts))

        @app.before_request
        def enforce_access_policy():
            decision = _access_decision(request.remote_addr, request.method,
                                        request.endpoint, access_mode, access_networks,
                                        request.host, access_hosts,
                                        pilot=viewer._pilot_pairing is not None)
            if decision is None:
                return None
            key, reason = decision
            viewer._log_refusal(str(request.remote_addr), request.method,
                                request.path, key, reason)
            body = {"error": "forbidden", "reason": reason, "config_key": key}
            if key == "dashboard.allowed_hosts":
                body["hint"] = "Otwórz adres IP, np. http://10.0.0.1:5002/trips"
            elif access_mode == "tracking":
                body["hint"] = "Z sieci dostępna jest tylko lista tras: /trips"
            return jsonify(body), 403

        # --- Static file serving ---

        @app.route("/")
        def index():
            # The interface scale must be right at the first paint (the
            # kiosk's localStorage is wiped at every start), so it goes into
            # <html data-ui-scale> here. Only a validated number is written.
            # Not cached: Settings can change the value at any time.
            try:
                with open(os.path.join(viewer._web_dir, "index.html"),
                          encoding="utf-8") as fh:
                    page = fh.read()
            except OSError:
                log.exception("index.html unreadable")
                return Response("index.html missing", status=500,
                                mimetype="text/plain")
            page = _ui_scale.inject_into_html(
                page, _ui_scale.ui_scale_from_config(viewer._config))
            page = _seat_bars.inject_into_html(page, _seat_bars.layout(
                viewer._config, running=_seat_climate.get_seat_climate() is not None))
            resp = Response(page, mimetype="text/html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp

        @app.route("/css/<path:filename>")
        def css(filename):
            return send_from_directory(
                os.path.join(viewer._web_dir, "css"), filename
            )

        @app.route("/js/<path:filename>")
        def js(filename):
            return send_from_directory(
                os.path.join(viewer._web_dir, "js"), filename
            )

        @app.route("/assets/<path:filename>")
        def assets(filename):
            return send_from_directory(
                os.path.join(viewer._web_dir, "assets"), filename
            )

        @app.route("/splash/<path:filename>")
        def splash_asset(filename):
            # The boot/wake splash videos live outside the web dir, in the
            # repo's assets/splash/. The in-browser splash overlay
            # (components/splash.js) plays small.mp4 from here on page load
            # and on every WebSocket reconnect-after-sleep.
            splash_dir = os.path.join(
                os.path.dirname(__file__), "..", "..", "assets", "splash"
            )
            return send_from_directory(os.path.abspath(splash_dir), filename)

        # --- REST API ---

        @app.route("/api/data")
        def api_data():
            return jsonify(viewer._get_dashboard_data())

        @app.route("/api/config", methods=["GET"])
        def api_config_get():
            cfg = viewer._config
            if cfg is None:
                return jsonify({})
            return jsonify({
                "theme": _ui_theme(cfg),
                "a1_layout": _ui_a1_layout(cfg),
                "language": cfg.get("language", "pl"),
                "speed_unit": cfg.get("units.speed", "km/h"),
                "temp_unit": cfg.get("units.temperature", "C"),
                "brightness": cfg.get("display.dashboard.brightness", 70),
                "aa_auto_restart": cfg.get("multimedia.aa_auto_restart", True),
                "brightness_backend": cfg.get("display.auto_brightness.backend", "auto"),
                "brightness_mode": cfg.get("display.auto_brightness.mode", "auto"),
                "brightness_osd_steps": cfg.get("display.auto_brightness.osd_steps", 0),
                "brightness_osd_key": cfg.get("display.auto_brightness.osd_brighter_key",
                                              "right"),
                "voice_enabled": cfg.get("voice_announce.enabled", True) is not False,
                "speed_warn_kmh": _driver_hints.load_settings(cfg).limit_kmh,
                "break_reminder": _driver_hints.load_settings(cfg).break_on,
                "tyre_set": _driver_hints.load_settings(cfg).tyre_set,
                "tyre_sizes": _driver_hints.load_settings(cfg).tyres,
                "ui_scale": _ui_scale.ui_scale_from_config(cfg),
                # Order of the A-screens in the swipe cycle and the NavBar
                # (display.screen_order, validated: known ids only, every
                # missing one appended — src/dashboard/screen_order.py).
                "screen_order": _screen_order.screen_order_from_config(cfg),
                # A2: fit mode + the part of the AA canvas to show (crop).
                "aa_view": viewer._aa_view_now(),
                # Settings → "Obraz Android Auto" (saved values + whether AA
                # needs a restart to apply them).
                "aa_settings": viewer._aa_settings(),
                # Settings → "Ekran" (detected / forced main screen profile)
                # and the knob panel.
                "display": viewer._display_info(),
            })

        # --- Main screen profile (src/core/display_profile.py) ---

        @app.route("/api/display", methods=["GET"])
        def api_display_get():
            return jsonify(viewer._display_info())

        @app.route("/api/display/viewport", methods=["POST"])
        def api_display_viewport():
            """The kiosk's window size (CSS px x devicePixelRatio): the
            first-choice source of the main screen size. Kiosk only
            (loopback + loopback Host/Origin): a browser on the network
            must not resize the head unit's AA. Kept in memory only.
            Answers with the screen info, so the page can apply a changed
            default interface scale at once."""
            if not _kiosk_request(request.remote_addr, request.host,
                                  request.headers.get("Origin")):
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "loopback_only",
                                    "only the head unit's own screen reports its size")
                return jsonify({"ok": False, "error": "forbidden"}), 403
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify({"ok": False, "error": "expected a JSON object"}), 400
            before = viewer._display_info()
            size = _display_profile.report_viewport(data.get("width"), data.get("height"),
                                                    data.get("dpr", 1))
            if size is None:
                return jsonify({"ok": False, "error": "width/height out of range"}), 400
            info = viewer._display_info()
            if (before.get("profile"), before.get("width"),
                    before.get("height")) != (info["profile"], info["width"], info["height"]):
                log.info("Main screen: %dx%d from the kiosk → profile %s",
                         info["width"], info["height"], info["profile"])
            return jsonify({"ok": True, "display": info})

        @app.route("/api/display", methods=["POST"])
        def api_display_set():
            """Settings → "Ekran": ``{"profile": "auto"|"7"|"10"|"custom",
            "reset": bool}``. ``reset`` also removes the owner's own
            interface scale, AA fit / DPI and a legacy explicit width/height
            (config/local.yaml), so the profile's defaults apply. Saved to
            config/local.yaml; the kiosk gets the new interface scale through
            config.changed. AA keeps running — Settings offers its restart."""
            cfg = viewer._config
            if cfg is None:
                return jsonify({"ok": False, "error": "no config"}), 500
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify({"ok": False, "error": "expected a JSON object"}), 400
            profile = data.get("profile")
            reset = data.get("reset", False)
            if not isinstance(profile, str) or profile not in _DISPLAY_SETTINGS:
                return jsonify({"ok": False, "error": "profile must be one of "
                                f"{list(_DISPLAY_SETTINGS)}", "key": "profile"}), 400
            if not isinstance(reset, bool):
                return jsonify({"ok": False, "error": "reset must be true or false",
                                "key": "reset"}), 400
            cfg.set(_display_profile.PROFILE_KEY, profile)
            removed = []
            if reset:
                unset = getattr(cfg, "unset", None)
                for key in _DISPLAY_RESET_KEYS:
                    try:
                        if callable(unset) and unset(key):
                            removed.append(key)
                    except Exception:
                        log.debug("unset %s failed", key, exc_info=True)
            persisted = _save_config(cfg, "display profile")
            info = viewer._display_info()
            if viewer._event_bus:
                viewer._event_bus.publish("config.changed", {"ui_scale": info["ui_scale"],
                                                             "display_profile": profile})
            return jsonify({"ok": True, "persisted": persisted, "display": info,
                            "removed": removed, "aa_settings": viewer._aa_settings()})

        @app.route("/api/config", methods=["POST"])
        def api_config_set():
            cfg = viewer._config
            if cfg is None:
                return jsonify({"error": "no config"}), 500

            data = request.get_json(silent=True)
            if data is None:
                data = {}
            updates, error = _validate_config_update(data)
            if error is not None:
                key, message = error
                return jsonify({"ok": False, "error": message, "key": key}), 400

            for _key, config_key, value in updates:
                cfg.set(config_key, value)
            applied = {key: value for key, _ck, value in updates}

            # "Ręczna" (modules.auto_brightness) freezes what is on screen
            # now: the running controller's level is saved as the slider
            # value too, so neither this change nor the next boot (every
            # drive of the test car is one) jumps to an older, maybe much
            # brighter slider value in a dark cabin. A slider value sent in
            # the same request wins. Module not running: nothing to freeze.
            if applied.get("brightness_mode") == "manual" and "brightness" not in applied:
                ctrl = _brightness.get_brightness_controller()
                level = ctrl.brightness if ctrl is not None else None
                if isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= 100:
                    cfg.set("display.dashboard.brightness", level)
                    applied["brightness"] = level

            if "aa_auto_restart" in applied:
                openauto = _get_openauto()
                if openauto:
                    openauto.auto_restart_enabled = applied["aa_auto_restart"]
                elif viewer._event_bus:
                    viewer._event_bus.publish("multimedia.aa_auto_restart",
                                              applied["aa_auto_restart"])

            # Persist (until now this endpoint never saved, so theme /
            # language / units reverted on every restart).
            persisted = _save_config(cfg, "settings") if applied else False

            # Notify event bus of config change (validated values only)
            if viewer._event_bus:
                viewer._event_bus.publish("config.changed", applied)

            body = {"ok": True, "persisted": persisted}
            if any(k in applied for k in ("aa_fit", "aa_resolution", "aa_dpi")):
                # Never restarts AA itself: the driver may be looking at it.
                # Settings offers the restart button when this is true.
                body["aa_settings"] = viewer._aa_settings()
            return jsonify(body)

        # --- Module toggles (Settings -> Moduły) ---

        def _config_migration(cfg):
            """local.yaml written for an older base (bcm_config_test.yaml →
            bcm_config.yaml): file names and the migrate command for the
            banner in Settings → Moduły, None otherwise. Built from fixed
            strings only — nothing from the overlay or env reaches the page."""
            info = getattr(cfg, "base_migration", None)
            if not isinstance(info, dict):
                return None
            out = {k: info.get(k) for k in ("recorded", "base", "command")}
            if not all(isinstance(v, str) and v for v in out.values()):
                return None
            return out

        @app.route("/api/modules", methods=["GET"])
        def api_modules_get():
            cfg = viewer._config
            if cfg is None:
                return jsonify({"modules": [], "restart_required": False})
            modules = viewer._modules_payload(cfg)
            return jsonify({"modules": modules,
                            "restart_required": _modules_restart_required(modules, False),
                            "config_migration": _config_migration(cfg)})

        @app.route("/api/modules", methods=["POST"])
        def api_modules_set():
            """Persist a module toggle (``modules.<name>`` in local.yaml).

            Body: ``{"name": str, "enabled": bool, "with_deps": bool?}``.
            Strict types — a string "false" must not switch anything on.
            A planned module (no code in this version) cannot be switched on
            (409). ``with_deps: true`` also switches on what the catalog
            says it needs (``enable_plan``) — only ever on the driver's
            explicit confirmation in Settings; without it the toggle is
            saved alone and the module logs one warning at start-up.
            The response says whether a BCM restart is needed for the saved
            state to take effect (``restart_required``) and carries the
            fresh module list, so the screen does not have to ask again.
            """
            cfg = viewer._config
            if cfg is None:
                return jsonify({"error": "no config"}), 500
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify({"error": "expected a JSON object"}), 400
            from src.core import modules_catalog as mc
            name = data.get("name")
            if not isinstance(name, str) or name not in mc.MODULES:
                return jsonify({"error": "unknown module"}), 400
            enabled = data.get("enabled")
            if not isinstance(enabled, bool):
                return jsonify({"error": "enabled must be true or false"}), 400
            with_deps = data.get("with_deps", False)
            if not isinstance(with_deps, bool):
                return jsonify({"error": "with_deps must be true or false"}), 400
            if enabled and not mc.is_available(mc.MODULES[name]):
                return jsonify({"error": "module not available in this version",
                                "available": False}), 409
            if not enabled and name in ("parking_guard", "cabin_watch"):
                # Switching the parked-car alarm off is not an owner proof
                # (anyone at this screen can do it): while it is armed and the
                # owner's phone is not connected, "Rozbrój" (owner's phone or
                # TOTP code) comes first. The phone (agent >= 1.5.0) keeps
                # guarding regardless — this only tells the driver why.
                pg = _parking_guard.get_parking_guard()
                if pg is not None and _parking_guard.disarm_first(pg.state):
                    return jsonify({"error": "disarm_first"}), 409
            also: list[str] = []
            if enabled and with_deps:
                plan = mc.enable_plan(mc.MODULES, mc.enabled_map(cfg), name)
                if plan is None:
                    return jsonify({"error": "dependencies cannot be enabled in this version",
                                    "available": False}), 409
                also = plan
            for module in also + [name]:
                cfg.set(f"modules.{module}", enabled)
                # Keep the legacy ad-hoc key in sync so code that still reads
                # it directly (e.g. openauto's wifi.enabled warning) agrees.
                legacy = mc.MODULES[module].get("legacy_key")
                if legacy:
                    cfg.set(legacy, enabled)
            persisted = _save_config(cfg, f"module {name}")
            if viewer._event_bus:
                viewer._event_bus.publish("config.changed",
                                          {"module": name, "enabled": enabled,
                                           "also": list(also)})
            modules = viewer._modules_payload(cfg)
            this = next((m for m in modules if m["name"] == name), {})
            return jsonify({"ok": True, "persisted": persisted,
                            "enabled_also": also,
                            "runs": this.get("runs", False),
                            "blocked_by": this.get("blocked_by", []),
                            "restart_required": _modules_restart_required(modules, True),
                            "modules": modules})

        # --- SWC mapping API ---

        @app.route("/api/config/swc", methods=["GET"])
        def api_swc_get():
            cfg = viewer._config
            if cfg is None:
                return jsonify({})
            mapping = cfg.get("swc.mapping")
            if not isinstance(mapping, dict):
                from src.input.swc_remote import DEFAULT_MAPPING
                mapping = DEFAULT_MAPPING
            from src.input.swc_remote import (ALL_BUTTONS, ACTIONS, OPTIONAL_ACTIONS,
                                              action_available)
            # Actions added later (crash_cancel) appear with empty slots, so
            # they can be learned even with a mapping saved before them —
            # but only while their module is on (production: crash_sms off,
            # no "Anuluj SMS po stłuczce" row that would do nothing).
            mapping = dict(mapping)
            for action in OPTIONAL_ACTIONS:
                if action_available(action, cfg):
                    mapping.setdefault(action, ["", ""])
                else:
                    mapping.pop(action, None)
            return jsonify({
                "mapping": mapping,
                "all_buttons": ALL_BUTTONS,
                "actions": [a for a in ACTIONS
                            if a != "disabled" and action_available(a, cfg)],
            })

        def _swc_kiosk_only_refusal(what: str):
            """Binding ``crash_cancel`` to a wheel button decides what may
            cancel a crash SMS — as much "controlling the crash SMS" as the
            /api/crash/* routes, so loopback only, whatever
            dashboard.remote_access says."""
            if _kiosk_request(request.remote_addr, request.host,
                              request.headers.get("Origin")):
                return None
            viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                request.path, "loopback_only",
                                f"{what} is only possible from the head unit's own screen",
                                level=logging.WARNING)
            return jsonify({"ok": False, "error": "forbidden",
                            "reason": f"{what} is only possible from the head unit's "
                                      f"own screen"}), 403

        @app.route("/api/config/swc", methods=["POST"])
        def api_swc_set():
            cfg = viewer._config
            if cfg is None:
                return jsonify({"error": "no config"}), 500
            data = request.get_json(silent=True) or {}
            mapping = data.get("mapping")
            if not isinstance(mapping, dict):
                return jsonify({"error": "mapping must be a dict"}), 400
            from src.input.swc_remote import OPTIONAL_ACTIONS
            saved = cfg.get("swc.mapping")
            saved = saved if isinstance(saved, dict) else {}
            mapping = dict(mapping)

            def _bound(v):
                # The buttons an entry really binds (["", ""] = none).
                return sorted(b for b in (v if isinstance(v, list) else [v])
                              if isinstance(b, str) and b)

            for action in OPTIONAL_ACTIONS:
                if action not in mapping and action in saved:
                    # A table that does not list it (module off, older
                    # page) keeps the saved binding instead of erasing it.
                    mapping[action] = saved[action]
                if _bound(mapping.get(action)) != _bound(saved.get(action)):
                    refused = _swc_kiosk_only_refusal(f"changing the SWC button for {action}")
                    if refused is not None:
                        return refused
            cfg.set("swc.mapping", mapping)
            persisted = _save_config(cfg, "swc mapping")
            if viewer._event_bus:
                viewer._event_bus.publish("input.swc_config_changed", mapping)
            return jsonify({"ok": True, "persisted": persisted})

        # --- SWC learn mode ---

        _swc_learn = {"active": False, "action": "", "pod": 0,
                      "result": None, "ts": 0}

        def _on_learn_keycode(topic, value, timestamp):
            if not _swc_learn["active"] or not isinstance(value, int):
                return
            from src.input.swc_remote import KEYCODE_TO_BUTTON
            btn_pair = KEYCODE_TO_BUTTON.get(value)
            if not btn_pair:
                return
            pod = _swc_learn["pod"]
            button_name = btn_pair[min(pod, 1)]
            action = _swc_learn["action"]
            _swc_learn["result"] = button_name
            _swc_learn["active"] = False
            cfg = viewer._config
            if cfg and action:
                from src.input.swc_remote import DEFAULT_MAPPING
                from src.input.swc_remote import OPTIONAL_ACTIONS
                mapping = cfg.get("swc.mapping")
                if not isinstance(mapping, dict):
                    mapping = dict(DEFAULT_MAPPING)
                if action in OPTIONAL_ACTIONS and not isinstance(mapping.get(action), list):
                    mapping[action] = ["", ""]      # saved before the action existed
                if action in mapping and isinstance(mapping[action], list):
                    mapping[action][min(pod, len(mapping[action]) - 1)] = button_name
                    cfg.set("swc.mapping", mapping)
                    # Runs on the event-bus thread: a save error must not
                    # propagate into the dispatcher.
                    _save_config(cfg, "swc learn")

        def _on_learn_keyname(topic, value, timestamp):
            if not _swc_learn["active"] or not isinstance(value, str):
                return
            from src.input.action_dispatch import KEYBOARD_MAP
            keycode = KEYBOARD_MAP.get(value.lower())
            if keycode is not None:
                _on_learn_keycode("", keycode, timestamp)

        if viewer._event_bus:
            viewer._event_bus.subscribe("input.raw_keycode", _on_learn_keycode)
            viewer._event_bus.subscribe("input.raw_keyname", _on_learn_keyname)

        @app.route("/api/config/swc/learn", methods=["POST"])
        def api_swc_learn_start():
            data = request.get_json(silent=True) or {}
            from src.input.swc_remote import OPTIONAL_ACTIONS
            if data.get("action") in OPTIONAL_ACTIONS:
                refused = _swc_kiosk_only_refusal(
                    f"learning the SWC button for {data.get('action')}")
                if refused is not None:
                    return refused
            _swc_learn.update(
                active=True, action=data.get("action", ""),
                pod=data.get("pod", 0), result=None, ts=time.time())
            return jsonify({"ok": True})

        @app.route("/api/config/swc/learn", methods=["GET"])
        def api_swc_learn_status():
            if _swc_learn["active"] and time.time() - _swc_learn["ts"] > 10:
                _swc_learn["active"] = False
            return jsonify({
                "active": _swc_learn["active"],
                "result": _swc_learn["result"],
                "action": _swc_learn["action"],
                "pod": _swc_learn["pod"],
            })

        # --- Audio EQ API ---

        def _get_audio_ctrl():
            if viewer._event_bus:
                result = viewer._event_bus.get_last("audio._internals")
                if result and result[0]:
                    return result[0].get("pipewire")
            return None

        def _get_audio_internal(name: str):
            if viewer._event_bus:
                result = viewer._event_bus.get_last("audio._internals")
                if result and isinstance(result[0], dict):
                    return result[0].get(name)
            return None

        def _audio_startup_settings() -> dict:
            """audio.startup_volume* as the UI shows them (validated)."""
            from src.audio import audio_state as _as
            cfg = viewer._config
            get = cfg.get if cfg is not None else (lambda k, d=None: d)
            default = (_as.default_startup_volume(cfg) if cfg is not None
                       else _as.DEFAULT_STARTUP_VOLUME)
            mode = get("audio.startup_volume_mode", "default")
            mode = mode if mode in _as.STARTUP_MODES else "default"
            cap = _as.clamp_int(get("audio.startup_volume_max"), 0, 100,
                                _as.DEFAULT_STARTUP_VOLUME_MAX)
            return {"startup_volume": default, "startup_volume_mode": mode,
                    "startup_volume_max": cap,
                    # VOL+/VOL- step (read live by VolumeController) and
                    # the choices the Audio screen offers.
                    "volume_step": _as.volume_step_from_config(cfg),
                    "volume_steps": list(_as.VOLUME_STEPS)}

        def _audio_rear_settings(pw) -> dict:
            """rear_mode / rear_width / rear_delay_ms (re-validated for the UI)."""
            from src.audio import audio_state as _as
            rear = getattr(pw, "rear_settings", None) if pw else None
            rear = rear if isinstance(rear, dict) else {}
            return {
                "rear_mode": _as.valid_rear_mode(rear.get("mode")),
                "rear_width": _as.clamp_int(rear.get("width"), _as.REAR_WIDTH_MIN,
                                            _as.REAR_WIDTH_MAX, _as.DEFAULT_REAR_WIDTH),
                "rear_delay_ms": _as.clamp_int(rear.get("delay_ms"), _as.REAR_DELAY_MIN_MS,
                                               _as.REAR_DELAY_MAX_MS,
                                               _as.DEFAULT_REAR_DELAY_MS),
            }

        def _as_volume(v):
            return v if isinstance(v, int) and not isinstance(v, bool) else None

        def _audio_output_mode(pw) -> dict:
            """The output mode block of GET /api/audio/eq (validated): the
            active mode, the choices, what its profile leaves to BCM (fader,
            time alignment), the channel layout really configured (the
            controller's: a legacy config without audio.output_mode, e.g.
            the stereo bench config, or a channels tweak in the mode) and
            ``volume_cap`` — the active mode's start volume, the cap a
            switch back to it gets (the user's value, not the profile's).
            Legacy (no audio.output_mode) and no controller: "tda", all on."""
            from src.audio import audio_state as _as
            cfg = viewer._config
            mode = _as.valid_output_mode(getattr(pw, "output_mode", None), _as.LEGACY_MODE) \
                if pw else _as.LEGACY_MODE
            prof = getattr(pw, "output_profile", None) if pw else None
            if not isinstance(prof, dict):
                prof = _as.output_profile(cfg, mode)
            channels = prof.get("channels")
            info = getattr(pw, "channels_info", None) if pw else None
            if isinstance(info, dict) and info.get("configured") in (2, 4):
                channels = info["configured"]
            try:
                # The active mode's start volume lives in the flat keys
                # (its store row is removed on the switch).
                cap = pw.output_start_volume if pw else _as.default_startup_volume(cfg)
            except Exception:
                cap = _as.OUTPUT_PROFILES[mode]["startup_volume"]
            return {"mode": mode, "modes": list(_as.OUTPUT_MODES),
                    "fader": prof.get("fader") is not False,
                    "dta": prof.get("dta") is not False,
                    "channels": 4 if channels == 4 else 2,
                    "volume_cap": _as.clamp_int(cap, 0, 100, 25)}

        @app.route("/api/audio/eq", methods=["GET"])
        def api_audio_eq_get():
            from src.audio import dsp as _dsp
            from src.audio.pipewire_ctrl import EQ_PRESETS, EQ_FREQUENCIES
            pw = _get_audio_ctrl()
            vol = _get_audio_internal("volume")
            preset = pw.current_eq_preset if pw else "flat"
            channels = getattr(pw, "channels_info", None) if pw else None
            body = {
                "preset": preset,
                "gains": list(EQ_PRESETS.get(preset, [0] * 10)),
                "custom_gains": list(EQ_PRESETS.get("custom", [0] * 10)),
                "frequencies": EQ_FREQUENCIES,
                # Preset buttons: the JVC set + custom. The legacy names
                # ("rock", "bass_boost") still load and are still accepted
                # by POST; they are listed only while one is selected, so
                # the list has no near-duplicates (and no second bass
                # boost next to the BASS BOOST effect).
                "presets": [p for p in EQ_PRESETS
                            if p not in _dsp.LEGACY_PRESETS or p == preset],
                # bass / treble: dB (-12..+12, unchanged); mid: JVC steps
                # -9..+9 of mid_step_db on each of 3 bands (src/audio/dsp.py).
                "bass": pw.bass if pw else 0,
                "treble": pw.treble if pw else 0,
                "tone_unit": _dsp.TONE_UNIT,
                "mid": getattr(pw, "mid", 0) if pw else 0,
                "mid_step_db": _dsp.MID_STEP_DB,
                "fader": pw.fader if pw else 0,
                "balance": pw.balance if pw else 0,
                "channels": channels if isinstance(channels, dict) else
                {"configured": 2, "active": 2, "quad_failed": False, "card_profile": ""},
                "volume": _as_volume(getattr(vol, "volume", None)) if vol else None,
                "output_mode": _audio_output_mode(pw),
            }
            body.update(_audio_rear_settings(pw))
            body.update(_audio_startup_settings())
            return jsonify(body)

        #: Small JSON bodies only (10 gains + a few numbers).
        _AUDIO_MAX_BODY = 4096

        def _audio_body():
            if request.content_length is not None and request.content_length > _AUDIO_MAX_BODY:
                return None, (jsonify({"ok": False, "error": "too_large"}), 413)
            data = request.get_json(silent=True)
            if data is None:
                data = {}
            if not isinstance(data, dict):
                return None, (jsonify({"ok": False, "error": "bad_request"}), 400)
            return data, None

        def _audio_num(data: dict, key: str, lo: int, hi: int, errors: list):
            """Whitelisted numeric field: finite int/float (not bool), clamped."""
            from src.audio.audio_state import clamp_int
            if key not in data:
                return None
            v = clamp_int(data[key], lo, hi)
            if v is None:
                errors.append(key)
            return v

        @app.route("/api/audio/eq", methods=["POST"])
        def api_audio_eq_set():
            from src.audio import audio_state as _as
            from src.audio.pipewire_ctrl import EQ_PRESETS
            data, err = _audio_body()
            if err:
                return err
            # Validate EVERYTHING first (whitelisted fields only; anything
            # else in the body is ignored), then apply — a bad field must not
            # leave a half-applied change behind.
            errors: list = []
            from src.audio import dsp as _dsp
            # "user" (the JVC name) is accepted for "custom".
            preset = _dsp.canonical_preset(data.get("preset")) if "preset" in data else None
            if "preset" in data and not (isinstance(preset, str) and preset in EQ_PRESETS):
                errors.append("preset")
            gains = None
            if "gains" in data:
                gains = _as.validate_custom_gains(data["gains"])
                if gains is None:
                    errors.append("gains")
            bass = _audio_num(data, "bass", _as.TONE_MIN, _as.TONE_MAX, errors)
            treble = _audio_num(data, "treble", _as.TONE_MIN, _as.TONE_MAX, errors)
            mid = _audio_num(data, "mid", _dsp.MID_MIN, _dsp.MID_MAX, errors)
            fader = _audio_num(data, "fader", _as.FADER_MIN, _as.FADER_MAX, errors)
            balance = _audio_num(data, "balance", _as.BALANCE_MIN, _as.BALANCE_MAX, errors)
            rear_mode = None
            if "rear_mode" in data:
                rear_mode = _as.valid_rear_mode(data["rear_mode"], None)
                if rear_mode is None:
                    errors.append("rear_mode")
            rear_width = _audio_num(data, "rear_width", _as.REAR_WIDTH_MIN,
                                    _as.REAR_WIDTH_MAX, errors)
            rear_delay = _audio_num(data, "rear_delay_ms", _as.REAR_DELAY_MIN_MS,
                                    _as.REAR_DELAY_MAX_MS, errors)
            startup = _audio_num(data, "startup_volume", 0, 100, errors)
            startup_max = _audio_num(data, "startup_volume_max", 0, 100, errors)
            mode = None
            if "startup_volume_mode" in data:
                mode = data["startup_volume_mode"]
                if mode not in _as.STARTUP_MODES:
                    errors.append("startup_volume_mode")
            # A whitelist (audio_state.VOLUME_STEPS), not a clamp: 7 is
            # rejected rather than silently turned into something else.
            volume_step = None
            if "volume_step" in data:
                volume_step = _as.valid_volume_step(data["volume_step"], None)
                if volume_step is None:
                    errors.append("volume_step")
            if errors:
                return jsonify({"ok": False, "error": "invalid", "fields": errors}), 400

            # Availability checks also come BEFORE any change: a request that
            # will fail must not leave the startup settings half-applied.
            sound_fields = (preset is not None or gains is not None or bass is not None
                            or treble is not None or mid is not None
                            or fader is not None or balance is not None
                            or rear_mode is not None or rear_width is not None
                            or rear_delay is not None)
            pw = _get_audio_ctrl()
            if sound_fields and not pw:
                return jsonify({"ok": False, "error": "audio not available"}), 503
            startup_changes = [(k, v) for k, v in (("startup_volume", startup),
                                                   ("startup_volume_mode", mode),
                                                   ("startup_volume_max", startup_max),
                                                   ("volume_step", volume_step))
                               if v is not None]
            cfg = viewer._config
            if startup_changes and cfg is None:
                return jsonify({"ok": False, "error": "config not available"}), 503

            persisted = None
            if startup_changes:
                for k, v in startup_changes:
                    cfg.set(f"audio.{k}", v)
                # An old local.yaml override of audio.master_volume would
                # otherwise win again whenever the new startup_volume equals
                # the base value (and so is not in the overlay): keep it equal.
                if startup is not None:
                    try:
                        legacy = "master_volume" in (cfg.overlay().get("audio") or {})
                    except Exception:
                        legacy = False
                    if legacy:
                        cfg.set("audio.master_volume", startup)
                # Saved at once (atomic), not through the debounced
                # AudioStateSaver: these are rare, deliberate settings.
                persisted = _save_config(cfg, "audio startup volume / step")

            ok = True
            if preset is not None:
                ok = pw.apply_eq_preset(preset) and ok
            if gains is not None:
                ok = pw.set_custom_gains(gains) and ok
            if bass is not None or treble is not None:
                ok = pw.set_bass_treble(
                    bass if bass is not None else pw.bass,
                    treble if treble is not None else pw.treble,
                ) and ok
            if mid is not None:
                ok = pw.set_mid(mid) and ok
            if fader is not None:
                ok = pw.set_fader(fader) and ok
            if balance is not None:
                ok = pw.set_balance(balance) and ok
            if rear_mode is not None or rear_width is not None or rear_delay is not None:
                ok = pw.set_rear(rear_mode, rear_width, rear_delay) and ok
            body = {"ok": bool(ok)}
            if persisted is not None:
                body["persisted"] = bool(persisted)
            return jsonify(body)

        # --- JVC-style DSP: effects, HPF, time alignment, volume adjust ---
        # (src/audio/dsp.py). A route of its own: /api/audio/eq keeps the
        # EQ / tones / fader / rear it always had.

        def _audio_dsp_choices() -> dict:
            from src.audio import dsp as _dsp
            return {
                "loudness": list(range(_dsp.LOUDNESS_MAX + 1)),
                "bass_boost": list(range(_dsp.BASS_BOOST_MAX + 1)),
                "sound_response": list(range(_dsp.SOUND_RESPONSE_MAX + 1)),
                "sound_lift": list(_dsp.SOUND_LIFT_LEVELS),
                "space_enhance": list(_dsp.SPACE_LEVELS),
                "hpf_hz": list(_dsp.HPF_CHOICES),
                "hpf_slope": list(_dsp.HPF_SLOPES),
                "dta_position": list(_dsp.DTA_POSITIONS),
                "dta_car": list(_dsp.DTA_CAR_PRESETS),
                "dta_distance_cm": [_dsp.DTA_DIST_MIN_CM, _dsp.DTA_DIST_MAX_CM],
                "dta_gain_db": [_dsp.DTA_GAIN_MIN_DB, _dsp.DTA_GAIN_MAX_DB],
                "volume_adjust_db": [_dsp.VOLUME_ADJUST_MIN_DB, _dsp.VOLUME_ADJUST_MAX_DB],
                "volume_adjust_sources": list(_dsp.VOLUME_ADJUST_SOURCES),
                "limiter": ["auto", "off"],
            }

        @app.route("/api/audio/dsp", methods=["GET"])
        def api_audio_dsp_get():
            from src.audio import dsp as _dsp
            from src.audio import audio_state as _as
            pw = _get_audio_ctrl()
            settings = getattr(pw, "dsp_settings", None) if pw else None
            status = getattr(pw, "dsp_status", None) if pw else None
            # Re-validated through the load-time repair: the controller is
            # trusted, but nothing odd may reach the UI either way.
            body = _as.load_dsp_settings(
                {f"audio.{k}": v for k, v in settings.items()}
                if isinstance(settings, dict) else {})
            body["status"] = status if isinstance(status, dict) else None
            body["choices"] = _audio_dsp_choices()
            # Audio → Głośność → "Zapas na korektor": the active output
            # mode's fixed EQ reserve (whole dB, re-clamped here too).
            reserve = getattr(pw, "eq_reserve_db", 0.0) if pw else 0.0
            body["eq_headroom_db"] = int(_dsp.valid_eq_reserve(reserve))
            body["eq_headroom_max"] = int(_dsp.EQ_RESERVE_MAX_DB)
            return jsonify(body)

        @app.route("/api/audio/dsp", methods=["POST"])
        def api_audio_dsp_set():
            from src.audio import dsp as _dsp
            from src.audio import audio_state as _as
            data, err = _audio_body()
            if err:
                return err
            # Whitelisted fields only (anything else is ignored, like
            # /api/audio/eq); everything validated before anything changes.
            fields = {k: data[k] for k in _as.DSP_KEYS if k in data}
            errors = _as.dsp_change_errors(fields)
            # The EQ reserve: a whole number 0..EQ_RESERVE_MAX_DB (the
            # controller checks it again; a bool / text / fraction is 400).
            reserve = None
            if "eq_headroom_db" in data:
                reserve = data["eq_headroom_db"]
                if isinstance(reserve, bool) or not isinstance(reserve, (int, float)) \
                        or not math.isfinite(reserve) or float(reserve) != int(reserve) \
                        or not 0 <= reserve <= _dsp.EQ_RESERVE_MAX_DB:
                    errors.append("eq_headroom_db")
            reset = None
            if "dta_reset" in data:
                reset = data["dta_reset"]
                if reset is not True and reset is not False:
                    errors.append("dta_reset")
            if errors:
                return jsonify({"ok": False, "error": "invalid", "fields": errors}), 400
            pw = _get_audio_ctrl()
            if (fields or reset or reserve is not None) and not pw:
                return jsonify({"ok": False, "error": "audio not available"}), 503
            ok = True
            if fields:
                ok = pw.set_dsp(**fields) and ok
            if reserve is not None:
                setter = getattr(pw, "set_eq_reserve", None)
                ok = bool(callable(setter) and setter(int(reserve))) and ok
            if reset:
                ok = pw.dta_reset() and ok
            return jsonify({"ok": bool(ok)})

        # --- Output mode: JVC (AUX) / TDA (src/audio/audio_state.py, § 14.4) ---

        @app.route("/api/audio/output_mode", methods=["POST"])
        def api_audio_output_mode_set():
            """Switch the output mode live: ``{"mode": "jvc_aux" | "tda"}``.

            The volume controller does it (it clamps the volume to the new
            mode's start volume first — never louder after a switch); the
            PipeWire controller alone is the fallback. The EQ child restarts
            (a short dropout); the change is saved at once."""
            from src.audio import audio_state as _as
            data, err = _audio_body()
            if err:
                return err
            mode = _as.valid_output_mode(data.get("mode"))
            if mode is None:
                return jsonify({"ok": False, "error": "invalid", "fields": ["mode"]}), 400
            vol = _get_audio_internal("volume")
            pw = _get_audio_ctrl()
            switch = getattr(vol, "switch_output_mode", None) if vol else None
            if callable(switch):
                res = switch(mode)
            elif pw is not None and callable(getattr(pw, "set_output_mode", None)):
                before = getattr(pw, "output_mode", None)
                ok = bool(pw.set_output_mode(mode))
                res = {"mode": getattr(pw, "output_mode", mode) if ok else before,
                       "changed": ok and before != mode,
                       "volume": _as_volume(getattr(vol, "volume", None)) if vol else None,
                       "persisted": bool(getattr(pw, "output_mode_persisted", True))}
            else:
                return jsonify({"ok": False, "error": "audio not available"}), 503
            res = res if isinstance(res, dict) else {}
            active = _as.valid_output_mode(res.get("mode"), _as.LEGACY_MODE)
            return jsonify({"ok": active == mode, "mode": active,
                            "changed": res.get("changed") is True,
                            "volume": _as_volume(res.get("volume")),
                            "persisted": res.get("persisted") is not False})

        @app.route("/api/audio/volume", methods=["POST"])
        def api_audio_volume_set():
            from src.audio.audio_state import clamp_int
            data, err = _audio_body()
            if err:
                return err
            volume = None
            if "volume" in data:
                volume = clamp_int(data["volume"], 0, 100)
                if volume is None:
                    return jsonify({"ok": False, "error": "invalid",
                                    "fields": ["volume"]}), 400
            mute = None
            if "mute" in data:
                if not isinstance(data["mute"], bool):
                    return jsonify({"ok": False, "error": "invalid",
                                    "fields": ["mute"]}), 400
                mute = data["mute"]
            vol_ctrl = _get_audio_internal("volume")
            if vol_ctrl:
                if volume is not None:
                    vol_ctrl.set_volume(volume)
                if mute is not None:
                    if mute:
                        vol_ctrl.mute()
                    else:
                        vol_ctrl.unmute()
                return jsonify({"ok": True})
            return jsonify({"error": "audio not available"}), 503

        # --- Boot mode API ---

        # --- Kiosk readiness gate ---
        # Splash polls /api/ready and dismisses itself the moment the
        # browser-side App.init() has finished — that's the only way to
        # know Chromium has actually painted the dashboard, not just
        # that Flask is answering. POST flips the flag, GET returns
        # 200/204 depending on the state.
        @app.route("/api/ready", methods=["POST"])
        def api_ready_set():
            viewer._kiosk_ready = True
            return ("", 204)

        @app.route("/api/ready", methods=["GET"])
        def api_ready_get():
            if getattr(viewer, "_kiosk_ready", False):
                return jsonify({"ready": True})
            return jsonify({"ready": False}), 503

        @app.route("/api/ready-reset", methods=["POST"])
        def api_ready_reset():
            # Clears the readiness flag so the next splash run waits for a
            # fresh paint. The resume hook calls this before replaying the
            # splash on wake-from-sleep (the Flask process survives an
            # in-process wake, so the flag would otherwise still be True).
            viewer._kiosk_ready = False
            return ("", 204)

        @app.route("/api/boot_mode")
        def api_boot_mode():
            state_file = Path("/tmp/bcm_power_state")
            result = {"boot_mode": "warm"}
            if state_file.exists():
                try:
                    for line in state_file.read_text().strip().split("\n"):
                        if "=" in line:
                            k, v = line.split("=", 1)
                            result[k.strip()] = v.strip()
                except Exception:
                    pass
            return jsonify(result)

        # --- DVR API ---

        @app.route("/api/dvr/list")
        def api_dvr_list():
            """List DVR recordings."""
            rec_dir = "/media/dashcam"
            recordings = []
            for path in sorted(glob.glob(f"{rec_dir}/*.mp4"), reverse=True)[:50]:
                fname = os.path.basename(path)
                try:
                    size_mb = os.path.getsize(path) / (1024 * 1024)
                except OSError:
                    size_mb = 0
                cam = "front" if "front" in fname else "rear" if "rear" in fname else "front"
                recordings.append({
                    "filename": fname,
                    "camera": cam,
                    "size": f"{size_mb:.0f}MB",
                    "date": fname[:19].replace("_", " ") if len(fname) > 19 else fname,
                })
            return jsonify({"recordings": recordings})

        @app.route("/api/dvr/play/<filename>")
        def api_dvr_play(filename):
            rec_dir = "/media/dashcam"
            return send_from_directory(rec_dir, filename)

        @app.route("/api/dvr/delete/<filename>", methods=["DELETE"])
        def api_dvr_delete(filename):
            rec_dir = "/media/dashcam"
            path = os.path.join(rec_dir, filename)
            if os.path.exists(path):
                os.remove(path)
                return jsonify({"ok": True})
            return jsonify({"error": "not found"}), 404

        @app.route("/api/dvr/export", methods=["POST"])
        def api_dvr_export():
            """Export selected files to USB drive (with optional target folder)."""
            data = request.get_json(silent=True) or {}
            files = data.get("files", [])
            target_path = data.get("target_path", "/")
            # Find USB mount point
            usb_mounts = glob.glob("/media/usb*") + glob.glob("/mnt/usb*")
            if not usb_mounts:
                return jsonify({"error": "no USB drive"}), 400
            usb_root = usb_mounts[0]
            dest = os.path.normpath(os.path.join(usb_root, target_path.lstrip("/")))
            if not dest.startswith(usb_root):
                return jsonify({"error": "invalid target path"}), 400
            os.makedirs(dest, exist_ok=True)
            copied = 0
            for f in files:
                src = os.path.join("/media/dashcam", f)
                if os.path.exists(src):
                    shutil.copy2(src, os.path.join(dest, f))
                    copied += 1
            return jsonify({"ok": True, "count": copied, "target": dest})

        @app.route("/api/dvr/usb/status")
        def api_dvr_usb_status():
            usb_mounts = glob.glob("/media/usb*") + glob.glob("/mnt/usb*")
            if not usb_mounts:
                return jsonify({"available": False})
            usage = shutil.disk_usage(usb_mounts[0])
            return jsonify({
                "available": True,
                "free_gb": round(usage.free / (1024**3), 1),
                "total_gb": round(usage.total / (1024**3), 1),
            })

        @app.route("/api/dvr/usb/browse")
        def api_dvr_usb_browse():
            """List directories on USB drive for export target selection."""
            usb_mounts = glob.glob("/media/usb*") + glob.glob("/mnt/usb*")
            if not usb_mounts:
                return jsonify({"error": "no USB drive"}), 400
            usb_root = usb_mounts[0]
            rel_path = request.args.get("path", "/")
            abs_path = os.path.normpath(os.path.join(usb_root, rel_path.lstrip("/")))
            if not abs_path.startswith(usb_root):
                return jsonify({"error": "invalid path"}), 400
            if not os.path.isdir(abs_path):
                return jsonify({"error": "not a directory"}), 400
            entries = []
            for name in sorted(os.listdir(abs_path)):
                full = os.path.join(abs_path, name)
                if os.path.isdir(full):
                    entries.append({"name": name, "type": "dir"})
            rel = os.path.relpath(abs_path, usb_root)
            return jsonify({"path": "/" if rel == "." else "/" + rel, "dirs": entries})

        # --- Android Auto — direct Xvfb MJPEG stream (no port 5001) ---

        @app.route("/aa/stream")
        def aa_stream():
            """Direct MJPEG stream from Xvfb (:99) — no port 5001 proxy."""
            return Response(viewer._aa_mjpeg_frames(),
                            mimetype="multipart/x-mixed-replace; boundary=frame")

        @app.route("/aa/status")
        def aa_status():
            """Check if OpenAuto / Xvfb is running."""
            available = False
            if viewer._event_bus:
                st = viewer._event_bus.get_last("multimedia.openauto_status")
                if st and st[0] in ("running", "connected"):
                    available = True
            return jsonify({"available": available})

        @app.route("/aa/touch", methods=["POST"])
        def aa_touch():
            """Forward a touch to Xvfb (HTTP fallback of the /ws/input path).

            Body ``{"x": 0..1, "y": 0..1, "action"?: ...}``. Without
            ``action`` it is a tap, exactly as before. The kiosk only falls
            back here for tap/down/up/cancel while the input WebSocket is
            down; ``move`` is refused — a drag over HTTP would be one request
            (and one server thread) per frame.
            """
            data = request.get_json(silent=True)
            if data is None:
                data = {}
            if not isinstance(data, dict):
                return jsonify({"ok": False, "error": "body must be a JSON object"}), 400
            action = data.get("action", "tap")
            if action not in _AA_HTTP_TOUCH_ACTIONS:
                return jsonify({"ok": False,
                                "error": f"action must be one of {list(_AA_HTTP_TOUCH_ACTIONS)}"}), 400
            injector = viewer._get_aa_injector()
            if injector is None:
                return jsonify({"ok": False, "error": "touch injection unavailable"}), 503
            px = py = None
            if action != "cancel":
                # Missing coordinates keep the old default (canvas centre);
                # present-but-invalid ones (NaN, strings, bools) are a 400.
                pixels = injector.to_pixels(data.get("x", 0.5), data.get("y", 0.5))
                if pixels is None:
                    return jsonify({"ok": False, "error": "x and y must be finite numbers"}), 400
                px, py = pixels
            if not injector.submit(action, data.get("x", 0.5), data.get("y", 0.5),
                                   client="http"):
                return jsonify({"ok": False, "error": "touch injection unavailable"}), 503
            ip = _client_ip(request.remote_addr)
            viewer._note_ui_activity("touch", ip is not None and ip.is_loopback)
            return jsonify({"ok": True, "action": action, "x": px, "y": py})

        def _get_openauto():
            return viewer._openauto()

        @app.route("/aa/restart", methods=["POST"])
        @app.route("/api/aa/restart", methods=["POST"])
        def aa_restart():
            """Manually restart OpenAuto process and Xvfb."""
            log.info("Manual AA restart requested via API")
            openauto = _get_openauto()
            if openauto:
                # A second tap while restart() runs must not start another
                # thread (the controller would refuse it anyway, but the UI
                # deserves to know it is already happening).
                if getattr(openauto, "restart_in_progress", False) is True:
                    return jsonify({"ok": True, "status": "already_restarting"})
                threading.Thread(target=openauto.restart, daemon=True, name="aa-http-restart").start()
                return jsonify({"ok": True, "status": "restarting"})
            elif viewer._event_bus:
                viewer._event_bus.publish("multimedia.restart_request", True)
                return jsonify({"ok": True, "status": "restarting"})
            return jsonify({"ok": False, "error": "openauto not available"}), 503

        @app.route("/api/aa/config", methods=["GET"])
        def aa_config_get():
            """Get Android Auto configuration and auto-restart setting."""
            openauto = _get_openauto()
            auto_restart = openauto.auto_restart_enabled if openauto else (
                viewer._config.get("multimedia.aa_auto_restart", True) if viewer._config else True
            )
            timeout = getattr(openauto, "_connection_timeout", 90) if openauto else (
                viewer._config.get("multimedia.aa_connection_timeout", 90) if viewer._config else 90
            )
            status = "unavailable"
            if viewer._event_bus:
                st = viewer._event_bus.get_last("multimedia.openauto_status")
                if st:
                    status = st[0]
            return jsonify({
                "auto_restart": auto_restart,
                "timeout": timeout,
                "status": status,
                # Settings → "Obraz Android Auto".
                "picture": viewer._aa_settings(),
            })

        @app.route("/api/aa/config", methods=["POST"])
        def aa_config_set():
            """Update Android Auto settings (auto-restart toggle)."""
            data = request.get_json(silent=True) or {}
            if "auto_restart" in data:
                enabled = bool(data["auto_restart"])
                if viewer._config:
                    viewer._config.set("multimedia.aa_auto_restart", enabled)
                    _save_config(viewer._config, "aa auto_restart")
                openauto = _get_openauto()
                if openauto:
                    openauto.auto_restart_enabled = enabled
                elif viewer._event_bus:
                    viewer._event_bus.publish("multimedia.aa_auto_restart", enabled)
                return jsonify({"ok": True, "auto_restart": enabled})
            return jsonify({"error": "missing auto_restart"}), 400

        @app.route("/api/kiosk/restart", methods=["POST"])
        def api_kiosk_restart():
            """Restart BCM (with Android Auto, EQ, Wi-Fi AP) and the kiosk.

            The work is done by config/scripts/bcm-kiosk-restart.sh in its
            own transient unit, so it outlives this process.
            """
            # The only place BCM restarts itself — say so and why.
            log.warning("Restart BCM: requested from the UI (/api/kiosk/restart)")

            def _perform_restart():
                time.sleep(0.5)     # let the HTTP response out first
                commands = [
                    ["systemd-run", "--collect", "--quiet",
                     "--unit=bcm-kiosk-restart", "/bin/bash", _KIOSK_RESTART_SCRIPT],
                    # Without the helper: at least BCM; the page reloads itself.
                    ["systemctl", "restart", "--no-block", "bcm-headunit.service"],
                ]
                for cmd in commands:
                    try:
                        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                        if res.returncode == 0:
                            return
                        log.warning("Kiosk restart: %s failed: %s", cmd[0],
                                    (res.stderr or "").strip()[:300])
                    except (OSError, subprocess.SubprocessError) as e:
                        log.warning("Kiosk restart: %s failed: %s", cmd[0], e)

            threading.Thread(target=_perform_restart, daemon=True, name="kiosk-restart-worker").start()
            return jsonify({"ok": True, "message": "kiosk restarting"})

        @app.route("/api/system/reboot", methods=["POST"])
        def api_system_reboot():
            """Reboot the entire baremetal computer (host OS).

            Gracefully notifies power.shutting_down (sync disk, flush configs),
            then issues a system reboot command.
            """
            log.warning("System reboot requested via API")
            if viewer._event_bus:
                try:
                    viewer._event_bus.publish("power.shutting_down", True)
                except Exception as e:
                    log.warning("Failed to publish power.shutting_down: %s", e)

            def _perform_reboot():
                time.sleep(1.2)
                commands = [
                    ["systemctl", "reboot"],
                    ["sudo", "systemctl", "reboot"],
                    ["reboot"],
                    ["sudo", "reboot"],
                ]
                for cmd in commands:
                    try:
                        log.info("Executing system reboot command: %s", " ".join(cmd))
                        res = subprocess.run(cmd, timeout=8)
                        if res.returncode == 0:
                            return
                    except Exception as e:
                        log.warning("Command %s failed: %s", cmd, e)

            threading.Thread(target=_perform_reboot, daemon=True, name="system-reboot-worker").start()
            return jsonify({"ok": True, "message": "system reboot initiated"})

        # --- Bluetooth management API (moved from aa_display.py) ---

        @app.route("/bt/status")
        def bt_status():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT manager not available"}), 503
            ctrl = bt.get_controller_info()
            ctrl["connected"] = bt.connected
            ctrl["connected_device"] = bt.connected_device
            ctrl["scanning"] = bt.scanning
            ctrl["a2dp_active"] = bt.a2dp_active
            ctrl["hfp_active"] = bt.hfp_active
            return jsonify(ctrl)

        @app.route("/bt/devices")
        def bt_devices():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"paired": [], "discovered": []})
            paired = bt.get_paired_devices()
            for dev in paired:
                info = bt.get_device_info(dev["address"])
                dev["connected"] = info.get("connected", False)
            discovered = bt.discovered_devices
            return jsonify({"paired": paired, "discovered": discovered})

        @app.route("/bt/scan", methods=["POST"])
        def bt_scan():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            duration = 15
            if request.is_json:
                duration = request.json.get("duration", 15)
            ok = bt.start_scan(duration=duration)
            return jsonify({"started": ok, "scanning": bt.scanning})

        @app.route("/bt/scan/stop", methods=["POST"])
        def bt_scan_stop():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            bt.stop_scan()
            return jsonify({"scanning": False})

        @app.route("/bt/pair/<address>", methods=["POST"])
        def bt_pair(address):
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            # pair() runs bluetoothctl pair + a post-pair connect, which can
            # block for tens of seconds. Never run it inline — the kiosk Flask
            # server is effectively single-threaded, so a blocking handler
            # freezes the whole UI. Fire-and-forget; the UI learns the result
            # from the bt.connected/bt.disconnected events + /bt/connected poll.
            threading.Thread(
                target=bt.pair, args=(address,),
                daemon=True, name=f"bt-http-pair-{address}",
            ).start()
            return jsonify({"started": True, "address": address}), 202

        @app.route("/bt/connect/<address>", methods=["POST"])
        def bt_connect(address):
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            # connect() can block ~40s (connect + verify + back-off). Run it on
            # a daemon thread so the request returns immediately and the UI
            # stays responsive; the real outcome arrives via the event bus.
            threading.Thread(
                target=bt.connect, args=(address,),
                daemon=True, name=f"bt-http-connect-{address}",
            ).start()
            return jsonify({"started": True, "address": address}), 202

        @app.route("/bt/disconnect", methods=["POST"])
        def bt_disconnect():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            threading.Thread(
                target=bt.disconnect,
                daemon=True, name="bt-http-disconnect",
            ).start()
            return jsonify({"started": True}), 202

        @app.route("/bt/remove/<address>", methods=["POST"])
        def bt_remove(address):
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            ok = bt.remove(address)
            return jsonify({"success": ok, "address": address})

        @app.route("/bt/discoverable", methods=["POST"])
        def bt_discoverable():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            timeout = 120
            if request.is_json:
                timeout = request.json.get("timeout", 120)
            ok = bt.enable_discoverable(timeout=timeout)
            return jsonify({"success": ok})

        @app.route("/bt/connected")
        def bt_connected():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"connected": []})
            connected = bt.get_connected_devices()
            return jsonify({"connected": connected})

        @app.route("/bt/pairing")
        def bt_pairing_status():
            try:
                from src.multimedia.bluetooth import get_pending_pairing
                req = get_pending_pairing()
                return jsonify({"pending": req is not None, "request": req})
            except Exception:
                return jsonify({"pending": False, "request": None})

        @app.route("/bt/pairing/confirm", methods=["POST"])
        def bt_pairing_confirm():
            try:
                from src.multimedia.bluetooth import confirm_pairing
                accept = True
                if request.is_json:
                    accept = request.json.get("accept", True)
                ok = confirm_pairing(accept)
                return jsonify({"success": ok})
            except Exception:
                return jsonify({"success": False})

        # --- Radio (BT + WiFi AP) toggles —--------------------------
        # Backs the two on/off switches in the settings page. The
        # cosmetic-only toggle that used to live in settings.js never
        # touched the radios (works in the simulator VM, didn't on
        # baremetal), which the user reported as "settings page for
        # WLAN, and BT are not influence on those modems".

        def _wifi_ap_status():
            wa = viewer._wifi_ap
            if wa is None:
                # WiFi AP module not loaded in this run, but the system
                # may still have hostapd running (setup-x86.sh installs
                # it as a system service) — surface that so the toggle
                # reflects reality.
                hostapd_active = False
                try:
                    rc = subprocess.run(
                        ["systemctl", "is-active", "hostapd"],
                        capture_output=True, text=True, timeout=3,
                    ).stdout.strip()
                    hostapd_active = (rc == "active")
                except Exception:
                    pass
                return {
                    "available": hostapd_active,
                    "running": hostapd_active,
                    "ssid": (viewer._config.get("wifi.ssid", "")
                             if viewer._config else ""),
                    "managed_by": "hostapd" if hostapd_active else None,
                }
            return {
                "available": True,
                "running": wa.running,
                "ssid": (viewer._config.get("wifi.ssid", "")
                         if viewer._config else ""),
                "interface": wa.interface,
                "managed_by": "bcm",
            }

        @app.route("/api/radio/status")
        def api_radio_status():
            bt = viewer._bt_manager
            bt_info = {"available": False, "powered": False,
                       "discoverable": False}
            if bt:
                ctrl = bt.get_controller_info()
                bt_info = {
                    "available": bool(ctrl.get("available")),
                    "powered": bool(ctrl.get("powered", False)),
                    "discoverable": bool(ctrl.get("discoverable", False)),
                    "name": ctrl.get("name", ""),
                    "address": ctrl.get("address", ""),
                }
            return jsonify({"bt": bt_info, "wifi": _wifi_ap_status()})

        @app.route("/api/radio/bt", methods=["POST"])
        def api_radio_bt():
            bt = viewer._bt_manager
            if not bt:
                return jsonify({"error": "BT not available"}), 503
            data = request.get_json(silent=True) or {}
            enabled = bool(data.get("enabled", True))
            ok = bt.set_powered(enabled)
            ctrl = bt.get_controller_info()
            return jsonify({
                "success": ok,
                "powered": bool(ctrl.get("powered", False)),
            })

        @app.route("/api/wifi/config", methods=["GET"])
        def api_wifi_config_get():
            cfg = viewer._config
            if cfg is None:
                return jsonify({})
            # wifi.*_runtime are set by wifi_ap.py when a P2P-GO group
            # comes up — wpa_supplicant assigns a random DIRECT-XX SSID
            # and WPA2 passphrase that override the YAML defaults. Show
            # those as the LIVE values; expose the YAML values too so
            # the user knows what gets used in hostapd mode.
            mode = cfg.get("wifi.mode", "p2p_go")
            live_ssid = cfg.get("wifi.ssid_runtime", "") or cfg.get("wifi.ssid", "")
            live_pwd = cfg.get("wifi.password_runtime", "") or cfg.get("wifi.password", "")
            live_bssid = cfg.get("wifi.bssid_runtime", "")
            return jsonify({
                # legacy fields — still the YAML values so the Save
                # button can write them back without overwriting the
                # auto-generated P2P-GO credentials.
                "ssid": cfg.get("wifi.ssid", ""),
                "password": cfg.get("wifi.password", ""),
                "channel": cfg.get("wifi.channel", 6),
                # live values (what the phone actually connects to)
                "mode": mode,
                "live_ssid": live_ssid,
                "live_password": live_pwd,
                "live_bssid": live_bssid,
                # ALFA-NET (still a regular hostapd AP, user-editable)
                "alfa_net_enabled": bool(
                    cfg.get("wifi.alfa_net.enabled", True)),
                "alfa_net_ssid": cfg.get("wifi.alfa_net.ssid", "ALFA-NET"),
                "alfa_net_password": cfg.get(
                    "wifi.alfa_net.password", "AlfaRomeo156"),
                # Internet Share is only viable on a second radio (USB WiFi
                # dongle); the Settings row is greyed out when this is False
                # because a second AP VIF on the MT7921 collapses AA P2P-GO.
                "internet_share_available": bool(
                    viewer._wifi_ap.second_radio_available)
                    if viewer._wifi_ap else False,
            })

        @app.route("/api/wifi/config", methods=["POST"])
        def api_wifi_config_set():
            cfg = viewer._config
            if cfg is None:
                return jsonify({"ok": False, "error": "no config"}), 500
            data = request.get_json(silent=True) or {}
            ssid = (data.get("ssid") or "").strip()
            password = data.get("password") or ""
            channel = data.get("channel")
            if not ssid or len(ssid) > 32:
                return jsonify({"ok": False,
                                "error": "ssid must be 1-32 chars"}), 400
            if not isinstance(password, str) or not (8 <= len(password) <= 63):
                return jsonify({"ok": False,
                                "error": "password must be 8-63 chars"}), 400
            try:
                channel = int(channel)
            except (TypeError, ValueError):
                return jsonify({"ok": False,
                                "error": "channel must be a number"}), 400
            # Channel range — accept 2.4 GHz (1-13) and 5 GHz UNII bands.
            valid_5ghz = {36, 40, 44, 48, 149, 153, 157, 161, 165}
            if not (1 <= channel <= 13 or channel in valid_5ghz):
                return jsonify({"ok": False,
                                "error": "channel must be 1-13 or "
                                         "36/40/44/48/149/153/157/161/165"
                                }), 400

            cfg.set("wifi.ssid", ssid)
            cfg.set("wifi.password", password)
            cfg.set("wifi.channel", channel)

            # Optional ALFA-NET fields — only update if explicitly provided
            # so calls from older clients don't blank the secondary AP.
            an_ssid = data.get("alfa_net_ssid")
            an_pwd = data.get("alfa_net_password")
            an_enabled = data.get("alfa_net_enabled")
            if an_ssid is not None:
                an_ssid = (an_ssid or "").strip()
                if an_ssid and len(an_ssid) <= 32:
                    cfg.set("wifi.alfa_net.ssid", an_ssid)
            if an_pwd is not None:
                if isinstance(an_pwd, str) and 8 <= len(an_pwd) <= 63:
                    cfg.set("wifi.alfa_net.password", an_pwd)
                elif an_pwd != "":
                    return jsonify({"ok": False,
                                    "error": "ALFA-NET password 8-63 chars"
                                    }), 400
            if an_enabled is not None:
                cfg.set("wifi.alfa_net.enabled", bool(an_enabled))
            # The change is live either way; report honestly whether it
            # survives a restart. A password provided by /etc/bcm/bcm.env is
            # never written to local.yaml (env wins on the next start), and
            # with --no-local-config nothing is written at all.
            persisted = _save_config(cfg, "wifi")
            env_managed = _unpersisted_wifi_secrets(cfg)

            # Regenerate openauto.ini so the autoapp picks up new
            # credentials on next AA start. The file is tiny; we drop
            # it here and let openauto.start() recreate it.
            try:
                ini_path = os.path.join(os.getcwd(), "openauto.ini")
                if os.path.exists(ini_path):
                    os.remove(ini_path)
            except Exception:
                log.debug("Could not refresh openauto.ini", exc_info=True)

            if viewer._event_bus:
                viewer._event_bus.publish("config.wifi_changed", {
                    "ssid": ssid, "channel": channel,
                })

            # System hostapd needs a restart to pick up the new
            # /etc/hostapd/hostapd.conf. We don't auto-restart here —
            # the user toggles Wi-Fi AP off/on in the UI to apply,
            # which keeps the action visible (avoids surprising
            # connectivity drops).
            return jsonify({"ok": True, "restart_required": True,
                            "persisted": persisted, "env_managed": env_managed})

        @app.route("/api/radio/wifi", methods=["POST"])
        def api_radio_wifi():
            data = request.get_json(silent=True) or {}
            enabled = bool(data.get("enabled", True))
            wa = viewer._wifi_ap
            # Path 1: WiFi AP managed by the BCM module (start/stop).
            if wa is not None:
                ok = wa.start() if enabled else (wa.stop() or True)
                return jsonify({
                    "success": bool(ok),
                    "running": wa.running,
                    "managed_by": "bcm",
                })
            # Path 2: hostapd-managed AP (the setup-x86.sh path). The
            # BCM process can't import hostapd state, but it can ask
            # systemd to flip it.
            try:
                action = "start" if enabled else "stop"
                if enabled:
                    # Unblock rfkill before hostapd start — without this
                    # the toggle "permanent disables" the WLAN: hostapd
                    # systemd unit reports active but the radio never
                    # transmits because the card is soft-blocked.
                    subprocess.run(["rfkill", "unblock", "wifi"],
                                   capture_output=True, timeout=3)
                    subprocess.run(["rfkill", "unblock", "all"],
                                   capture_output=True, timeout=3)
                subprocess.run(["systemctl", action, "hostapd"],
                               capture_output=True, timeout=10)
                if enabled:
                    subprocess.run(["systemctl", "start", "dnsmasq"],
                                   capture_output=True, timeout=5)
                else:
                    subprocess.run(["rfkill", "block", "wifi"],
                                   capture_output=True, timeout=3)
                rc = subprocess.run(
                    ["systemctl", "is-active", "hostapd"],
                    capture_output=True, text=True, timeout=3,
                ).stdout.strip()
                return jsonify({
                    "success": True,
                    "running": rc == "active",
                    "managed_by": "hostapd",
                })
            except Exception as e:
                log.exception("WiFi AP toggle via systemd failed")
                return jsonify({"success": False, "error": str(e)}), 500

        # --- Phone API ---

        @app.route("/api/phone/contacts")
        def api_phone_contacts():
            """Get synced contacts from BT PBAP."""
            if viewer._event_bus:
                contacts = viewer._event_bus.get_last("bt.contacts")
                if contacts and contacts[0]:
                    return jsonify({"contacts": contacts[0]})
            return jsonify({"contacts": []})

        @app.route("/api/phone/history")
        def api_phone_history():
            """Get call history from BT PBAP."""
            if viewer._event_bus:
                history = viewer._event_bus.get_last("bt.call_history")
                if history and history[0]:
                    return jsonify({"history": history[0]})
            return jsonify({"history": []})

        @app.route("/api/phone/dial", methods=["POST"])
        def api_phone_dial():
            """Dial on the driver's phone (HFP) — A8 dialer, phonebook, history.

            Browser input -> log, event bus and oFono's Dial(): only a plain
            dial string passes (separators from phonebook entries dropped,
            then 1-32 of 0-9 + * #). Anything else is a 400, never echoed raw.

            From any client that is NOT the kiosk on this machine (with
            remote_access "full" — the code default, production — any device
            on the LAN / AP / PAN reaches this route), 403 for:
              * anything but a plain number (_NETWORK_DIAL_RE): ``*``/``#``
                codes can still call 112 (``*31*#112``), forward the
                driver's calls or run USSD;
              * emergency numbers (BUILTIN_EMERGENCY_NUMBERS ∪ oFono's
                EmergencyNumbers, normalised — "+48 112", "0048112" …).
            The kiosk may dial both (codes from the A8 keypad; 112 for a
            driver reporting someone else's accident). For production,
            dashboard.remote_access: tracking is recommended — then no
            network client reaches this route at all.

            Rate limit: one dial per _DIAL_MIN_INTERVAL_S per bucket (kiosk /
            network), 429 + Retry-After — premium-rate numbers stay possible
            from the network in "full" mode, but not in a loop.
            """
            from src.multimedia.bluetooth import is_emergency_number, normalize_dial_number
            refused = _phone_during_112("dial")
            if refused is not None:
                return refused
            data = request.get_json(silent=True)
            raw = data.get("number", "") if isinstance(data, dict) else ""
            number = normalize_dial_number(raw)
            if not number:
                return jsonify({"ok": False, "error": "invalid number"}), 400
            ip = _client_ip(request.remote_addr)
            local = ip is not None and ip.is_loopback
            if not local and not _NETWORK_DIAL_RE.match(number):
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "dial_code",
                                    "only a plain number may be dialled from the network "
                                    "(no * or # codes)", level=logging.WARNING)
                return jsonify({"ok": False, "error": "forbidden",
                                "reason": "only a plain phone number can be dialled "
                                          "from the network"}), 403
            if not local and is_emergency_number(number, viewer._emergency_numbers()):
                # WARNING, but once a minute per address: a client hammering
                # the route must not flood the log either.
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "emergency_number",
                                    f"emergency number {number} — only the kiosk on "
                                    f"this machine may dial it", level=logging.WARNING)
                return jsonify({"ok": False, "error": "forbidden",
                                "reason": "emergency numbers can only be dialled "
                                          "from the head unit's own screen"}), 403
            bucket = "kiosk" if local else "network"
            now = time.monotonic()
            with viewer._dial_lock:
                last = viewer._dial_last.get(bucket)
                if last is not None and 0 <= now - last < _DIAL_MIN_INTERVAL_S:
                    wait = int(_DIAL_MIN_INTERVAL_S - (now - last)) + 1
                    limited = True
                else:
                    viewer._dial_last[bucket] = now
                    limited = False
            if limited:
                if local and viewer._event_bus:
                    from src.core.notifications import publish_notification
                    publish_notification(viewer._event_bus, "Poczekaj chwilę",
                                         f"Kolejne wybieranie za {wait} s.",
                                         severity="info", icon="call", key="dial_result")
                res = jsonify({"ok": False, "error": "too many requests", "retry_after": wait})
                res.headers["Retry-After"] = str(wait)
                return res, 429
            if viewer._event_bus:
                viewer._event_bus.publish("bt.cmd.dial", number)
            return jsonify({"ok": True, "number": number})

        @app.route("/api/phone_tether/retry", methods=["POST"])
        def api_phone_tether_retry():
            """"Ponów" in Settings: retry the phone's Bluetooth internet now.

            Takes no arguments (the body is ignored — nothing from the
            browser reaches nmcli) and only publishes
            net.phone_tether.cmd.retry; src/network/phone_tether.py drops its
            backoff. At most one per _TETHER_RETRY_MIN_INTERVAL_S, as each
            one can cost a `connection up` of up to 30 s.
            """
            if not viewer._event_bus:
                return jsonify({"ok": False, "error": "event bus unavailable"}), 503
            now = time.monotonic()
            with viewer._tether_retry_lock:
                last = viewer._tether_retry_last
                if last is not None and now - last < _TETHER_RETRY_MIN_INTERVAL_S:
                    wait = int(_TETHER_RETRY_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                viewer._tether_retry_last = now
            viewer._event_bus.publish(_TETHER_RETRY_TOPIC, True)
            return jsonify({"ok": True})

        @app.route("/api/car_phone/retry", methods=["POST"])
        def api_car_phone_retry():
            """"Ponów" in the "Telefon w aucie" row: retry the car phone now.

            Takes no arguments (the body is ignored — nothing from the
            browser reaches adb or nmcli) and only publishes
            net.car_phone.cmd.retry; src/network/car_phone.py drops its
            backoff and tethering attempt counter. At most one per
            _CAR_PHONE_RETRY_MIN_INTERVAL_S (429 with Retry-After).
            """
            if not viewer._event_bus:
                return jsonify({"ok": False, "error": "event bus unavailable"}), 503
            now = time.monotonic()
            with viewer._car_phone_retry_lock:
                last = viewer._car_phone_retry_last
                if last is not None and now - last < _CAR_PHONE_RETRY_MIN_INTERVAL_S:
                    wait = int(_CAR_PHONE_RETRY_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                viewer._car_phone_retry_last = now
            viewer._event_bus.publish(_CAR_PHONE_RETRY_TOPIC, True)
            return jsonify({"ok": True})

        @app.route("/api/phone_sensors/test", methods=["POST"])
        def api_phone_sensors_test():
            """"Test" in the Settings row "Czujniki telefonu".

            Loopback ONLY: the head unit's own screen starts it (nothing a
            phone on the hotspot needs). Takes no arguments (the body is
            ignored) and only publishes phone_sensors.cmd.test; the module's
            worker counts the frames per sensor for 10 s and publishes
            phone_sensors.test_result, which arrives in the payload's
            ``phone_sensors.test``. 409 when the module does not run or a
            test is running; at most one per _PHONE_SENSORS_TEST_MIN_INTERVAL_S
            (429 + Retry-After).
            """
            if not _kiosk_request(request.remote_addr, request.host,
                                  request.headers.get("Origin")):
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "loopback_only",
                                    "the phone sensor test is only possible from the head "
                                    "unit's own screen", level=logging.WARNING)
                return jsonify({"ok": False, "error": "forbidden"}), 403
            bus = viewer._event_bus
            if not bus:
                return jsonify({"ok": False, "error": "event bus unavailable"}), 503
            try:
                last_state = bus.get_last(_phone_sensors.TOPIC_STATE)
            except Exception:
                last_state = None
            state = last_state[0] if last_state else None
            if not isinstance(state, dict) or state.get("state") in (None, "disabled"):
                return jsonify({"ok": False, "error": "disabled"}), 409
            if state.get("test_running") is True:
                return jsonify({"ok": False, "error": "busy"}), 409
            now = time.monotonic()
            with viewer._sensors_test_lock:
                last = viewer._sensors_test_last
                if last is not None and now - last < _PHONE_SENSORS_TEST_MIN_INTERVAL_S:
                    wait = int(_PHONE_SENSORS_TEST_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                viewer._sensors_test_last = now
            bus.publish(_phone_sensors.TEST_TOPIC, True)
            return jsonify({"ok": True, "started": True,
                            "duration_s": _phone_sensors.TEST_DURATION_S}), 202

        @app.route("/api/voice/test", methods=["POST"])
        def api_voice_test():
            """"Powiedz test" in the Settings row "Komunikaty głosowe"
            (modules.voice_announce). Loopback ONLY (whatever
            dashboard.remote_access says) and at most one per
            _VOICE_TEST_MIN_INTERVAL_S (429 + Retry-After): it makes the car
            speak and ducks the music. The body is ignored — the module
            speaks its own FIXED phrase, never text from a request. 202 =
            queued (the result arrives in the payload's voice_announce);
            409 = module not running / no speech engine / phone call.
            """
            if not _kiosk_request(request.remote_addr, request.host,
                                  request.headers.get("Origin")):
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "loopback_only",
                                    "the voice test is only possible from the head "
                                    "unit's own screen", level=logging.WARNING)
                return jsonify({"ok": False, "error": "forbidden"}), 403
            module = _voice.get_voice_announcer()
            if module is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            now = time.monotonic()
            with viewer._voice_test_lock:
                last = viewer._voice_test_last
                if last is not None and 0 <= now - last < _VOICE_TEST_MIN_INTERVAL_S:
                    wait = int(_VOICE_TEST_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                viewer._voice_test_last = now
            result = module.speak_test()
            if result in ("queued", "replaced"):
                return jsonify({"ok": True, "queued": True}), 202
            error = result if result in ("no_engine", "call_active") else "refused"
            return jsonify({"ok": False, "error": error}), 409

        @app.route("/api/net/test", methods=["POST"])
        def api_net_test():
            """"Test" in the Settings row "Internet i usługi" (modules.net_diag).

            Loopback ONLY (whatever dashboard.remote_access says): each test
            spends one request of every configured service's free daily
            quota, so only the driver at the head unit's own screen starts
            one. Takes no arguments (the body is ignored). At most one per
            _NET_TEST_MIN_INTERVAL_S (429 + Retry-After), one at a time
            (409 busy). The work — a forced internet probe plus one minimal
            authenticated request per service with a key — runs in a worker
            thread (up to ~30 s); the answer is 202 at once and the result
            arrives in the payload's ``net_diag``. Nothing here ever returns
            or logs a key: the response carries flags only.
            """
            if not _kiosk_request(request.remote_addr, request.host,
                                  request.headers.get("Origin")):
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "loopback_only",
                                    "the internet/API key test is only possible from the "
                                    "head unit's own screen", level=logging.WARNING)
                return jsonify({"ok": False, "error": "forbidden"}), 403
            cfg = viewer._config
            if cfg is None or cfg.get("modules.net_diag", False) is not True:
                return jsonify({"ok": False, "error": "disabled"}), 409
            now = time.monotonic()
            with viewer._net_test_lock:
                if viewer._net_test_running:
                    return jsonify({"ok": False, "error": "busy"}), 409
                last = viewer._net_test_last
                if last is not None and now - last < _NET_TEST_MIN_INTERVAL_S:
                    wait = int(_NET_TEST_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                viewer._net_test_last = now
                viewer._net_test_running = True

            def work():
                try:
                    viewer._net_test_runner(cfg, _net_probe.shared_probe(),
                                            viewer._event_bus)
                except Exception:
                    log.exception("Internet/services test failed")
                finally:
                    with viewer._net_test_lock:
                        viewer._net_test_running = False
                        viewer._net_test_done_at = time.time()

            threading.Thread(target=work, daemon=True, name="net-test").start()
            return jsonify({"ok": True, "started": True}), 202

        @app.route("/api/car_phone_agent/pair", methods=["POST"])
        def api_car_phone_agent_pair():
            """"Sparuj" in the "Agent w telefonie" row: pair BCM with the
            Termux agent on the car phone. Body: ``{"code": "<10 digits>",
            "confirm": bool}`` — the one-time code ``bcm_agent.py --pair``
            printed on the phone (``confirm``: "Sparuj mimo to" after the
            module saw this pairing proven before, reason ``agent_reset``).

            Loopback ONLY, whatever dashboard.remote_access says (also in
            "full"): pairing hands the shared secret to the phone, so only
            the driver at the head unit's own screen may start it. The code
            is validated here and handed straight to the module's worker for
            ONE attempt (CarPhoneAgent.request_pair) — never published on
            the bus or logged; the secret itself comes from bcm.env, never
            from the browser. 400 for a malformed body, 409 when the module
            does not run, has no secret or no forward, something untrusted
            answers on the forward, it is already paired, or a confirmation
            is needed; at most one attempt that reaches the phone per
            _AGENT_PAIR_MIN_INTERVAL_S (429 + Retry-After).
            """
            if not _kiosk_request(request.remote_addr, request.host,
                                  request.headers.get("Origin")):
                viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                    request.path, "loopback_only",
                                    "pairing the car phone agent is only possible from the "
                                    "head unit's own screen", level=logging.WARNING)
                return jsonify({"ok": False, "error": "forbidden",
                                "reason": "pairing is only possible from the head unit's "
                                          "own screen"}), 403
            if request.content_length is not None \
                    and request.content_length > _AGENT_PAIR_MAX_BODY:
                return jsonify({"ok": False, "error": "too_large"}), 413
            data = request.get_json(silent=True)
            code = data.get("code") if isinstance(data, dict) else None
            confirm = data.get("confirm", False) if isinstance(data, dict) else False
            if not isinstance(code, str) or not _AGENT_PAIR_CODE_RE.fullmatch(code) \
                    or not isinstance(confirm, bool):
                return jsonify({"ok": False, "error": "bad_code_format",
                                "reason": "the 10-digit code from the phone"}), 400
            agent = _car_phone_agent.get_agent()
            if agent is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            now = time.monotonic()
            with viewer._agent_pair_lock:
                last_at = viewer._agent_pair_last
                if last_at is not None and now - last_at < _AGENT_PAIR_MIN_INTERVAL_S:
                    wait = int(_AGENT_PAIR_MIN_INTERVAL_S - (now - last_at)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
            # Only an attempt that will reach the phone counts: a refusal here
            # (e.g. confirm_needed) must not lock out "Sparuj mimo to".
            result = agent.request_pair(code, confirm)
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            with viewer._agent_pair_lock:
                viewer._agent_pair_last = now
            return jsonify({"ok": True})

        # --- Crash SMS (src/safety/crash_sms.py) ---------------------------
        # Every /api/crash/* route is for the driver at the head unit's own
        # screen: loopback ONLY, whatever dashboard.remote_access says (also
        # in "full"), rate-limited, and nothing from the body is used but a
        # validated event id / a confirmation flag / the recipients.

        def _crash_kiosk_only(what: str):
            # Loopback client AND loopback Host / Origin (_kiosk_request:
            # a rebinding page in the kiosk browser is loopback too).
            if _kiosk_request(request.remote_addr, request.host,
                              request.headers.get("Origin")):
                return None
            viewer._log_refusal(str(request.remote_addr)[:64], request.method,
                                request.path, "loopback_only",
                                f"{what} is only possible from the head unit's own screen",
                                level=logging.WARNING)
            return jsonify({"ok": False, "error": "forbidden",
                            "reason": f"{what} is only possible from the head unit's "
                                      f"own screen"}), 403

        def _crash_body():
            """The JSON object of a small body, or (None, error response)."""
            if request.content_length is not None and request.content_length > _CRASH_MAX_BODY:
                return None, (jsonify({"ok": False, "error": "too_large"}), 413)
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return None, (jsonify({"ok": False, "error": "bad_request"}), 400)
            return data, None

        def _crash_rate_limited(key: str, interval: float, now: float):
            with viewer._crash_lock:
                last = viewer._crash_last.get(key)
            if last is not None and 0 <= now - last < interval:
                wait = int(interval - (now - last)) + 1
                res = jsonify({"ok": False, "error": "too many requests", "retry_after": wait})
                res.headers["Retry-After"] = str(wait)
                return res, 429
            return None

        def _crash_accepted(key: str, now: float) -> None:
            with viewer._crash_lock:
                viewer._crash_last[key] = now

        @app.route("/api/seats", methods=["POST"])
        def api_seats():
            """One tap in the seat balloon: ``{"seat": "left"|"right",
            "levels": {"heat"|"back"|"cushion": 0..3}}``. Only from the head
            unit's own screen: a phone must not switch a heater on."""
            refused = _crash_kiosk_only("controlling the seats")
            if refused is not None:
                return refused
            data, err = _crash_body()
            if err is not None:
                return err
            seats = _seat_climate.get_seat_climate()
            if seats is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            result = seats.set_levels(data.get("seat"), data.get("levels"))
            if result["ok"]:
                return jsonify(result)
            return jsonify(result), 400 if result["error"] == "bad_request" else 409

        def _crash_command(action: str):
            refused = _crash_kiosk_only("controlling the crash SMS")
            if refused is not None:
                return refused
            data, err = _crash_body()
            if err is not None:
                return err
            eid = data.get("event_id")
            if not isinstance(eid, str) or not _crash_sms.EVENT_ID_RE.fullmatch(eid):
                return jsonify({"ok": False, "error": "bad_event_id"}), 400
            module = _crash_sms.get_crash_sms()
            if module is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            now = time.monotonic()
            limited = _crash_rate_limited(action, _CRASH_CMD_MIN_INTERVAL_S, now)
            if limited is not None:
                return limited
            result = module.command(action, eid, source="ui")
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted(action, now)
            return jsonify({"ok": True})

        @app.route("/api/crash/cancel", methods=["POST"])
        def api_crash_cancel():
            """"ANULUJ – nic się nie stało": ``{"event_id": "<hex>"}`` — the
            event the window shows; another id is a 409, never "the current
            one". The worker tells the phone. After a sent SMS this is a 409
            ``not_cancellable``: a late tap is never turned into a cancel
            SMS (that is /api/crash/follow_up)."""
            return _crash_command("cancel")

        @app.route("/api/crash/follow_up", methods=["POST"])
        def api_crash_follow_up():
            """"Jestem OK – wyślij SMS odwołujący" in the result window after
            a sent crash SMS: ``{"event_id": "<hex>"}``. The phone sends ONE
            cancel SMS to every recipient who got the crash SMS (within its
            15 min). Its own route and action, so nothing but this button
            can trigger it."""
            return _crash_command("follow_up")

        @app.route("/api/crash/send_now", methods=["POST"])
        def api_crash_send_now():
            """"Wyślij teraz": ``{"event_id": "<hex>"}`` — the phone sends at
            once instead of at the end of the countdown."""
            return _crash_command("send_now")

        @app.route("/api/crash/test", methods=["POST"])
        def api_crash_test():
            """"Wyślij testowy SMS" in Settings: ``{"confirm": true}`` (the
            driver confirmed on screen that a REAL test SMS goes to every
            recipient — it is what the safety gate needs before crash SMS
            leave test mode). At most one per _CRASH_TEST_MIN_INTERVAL_S;
            the phone allows one per 10 min on its own."""
            refused = _crash_kiosk_only("sending a test SMS")
            if refused is not None:
                return refused
            data, err = _crash_body()
            if err is not None:
                return err
            if data.get("confirm") is not True:
                return jsonify({"ok": False, "error": "confirm_required"}), 400
            module = _crash_sms.get_crash_sms()
            if module is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            now = time.monotonic()
            limited = _crash_rate_limited("test", _CRASH_TEST_MIN_INTERVAL_S, now)
            if limited is not None:
                return limited
            result = module.request_test()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("test", now)
            return jsonify({"ok": True})

        # --- "Zadzwoń 112" (src/safety/call112.py) --------------------------
        # Same rules as the crash SMS routes: loopback ONLY (also with
        # remote_access "full"), rate-limited, and NOTHING from the body is
        # used to dial — the number is 112 (or, in test mode, the test
        # number from local.yaml), chosen in the module. The body must still
        # be a small JSON object (crash_modal.js sends {}): a JSON
        # Content-Type cannot be sent cross-origin without a CORS preflight
        # (which this app never answers), so a page from elsewhere rendered
        # by a browser on the head unit — loopback too — cannot fire a
        # "simple" text/plain or form POST at these routes.

        def _call112_module():
            module = _call112.get_call112()
            if module is None:
                return None, (jsonify({"ok": False, "error": "not_running"}), 409)
            return module, None

        def _call112_guard(what: str, key: str):
            """Loopback, a small body, the module, the loop guard; returns
            (module, now, None) or (None, None, error response)."""
            refused = _crash_kiosk_only(what)
            if refused is not None:
                return None, None, refused
            _data, err = _crash_body()
            if err is not None:
                return None, None, err
            module, err = _call112_module()
            if err is not None:
                return None, None, err
            now = time.monotonic()
            limited = _crash_rate_limited(key, _CALL112_MIN_INTERVAL_S, now)
            if limited is not None:
                return None, None, limited
            return module, now, None

        @app.route("/api/crash/call112", methods=["POST"])
        def api_crash_call112():
            """"PRZYTRZYMAJ 2 s – ZADZWOŃ 112" was held in the crash window.
            The body must be a JSON object (see above) and is otherwise
            ignored on purpose (whatever number it carries is never
            dialled); the module picks the path (main phone over HFP
            or the car phone on speaker) and dials on its worker. 429 with
            ``retry_after`` within 60 s of the previous dial (except the
            one fallback after a failed attempt); 409 ``no_window`` outside
            the window of a crash event, ``no_path`` when neither phone can
            call (the window says "Zadzwoń 112 ze swojego telefonu")."""
            module, now, err = _call112_guard("calling 112", "call112")
            if err is not None:
                return err
            result = module.request_call(source="ui")
            if not result.get("ok"):
                if result.get("error") == "rate_limited":
                    wait = int(result.get("retry_after") or 1)
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                return jsonify({"ok": False, "error": result.get("error") or "refused",
                                "path": result.get("path") or ""}), 409
            _crash_accepted("call112", now)
            return jsonify({"ok": True, "path": result.get("path")})

        @app.route("/api/crash/call112/hangup", methods=["POST"])
        def api_crash_call112_hangup():
            """"Rozłącz" held 1 s in the call view: ends the 112 call (HFP
            HangupAll, or the car phone's KEYCODE_ENDCALL). Body: a JSON
            object, ignored."""
            module, now, err = _call112_guard("ending the 112 call", "call112_hangup")
            if err is not None:
                return err
            result = module.request_hangup()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("call112_hangup", now)
            return jsonify({"ok": True})

        @app.route("/api/crash/call112/test", methods=["POST"])
        def api_crash_call112_test():
            """Bench test: open the 112 window without a crash. Only in
            ``safety.call112.test_mode`` with a ``test_number`` (409
            otherwise) — the button then calls ONLY that number. No SMS,
            no crash record. At most one per _CALL112_TEST_MIN_INTERVAL_S."""
            refused = _crash_kiosk_only("opening the 112 test window")
            if refused is not None:
                return refused
            _data, err = _crash_body()
            if err is not None:
                return err
            module, err = _call112_module()
            if err is not None:
                return err
            now = time.monotonic()
            limited = _crash_rate_limited("call112_test", _CALL112_TEST_MIN_INTERVAL_S, now)
            if limited is not None:
                return limited
            result = module.open_test_window()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("call112_test", now)
            return jsonify({"ok": True})

        @app.route("/api/crash/call112/close", methods=["POST"])
        def api_crash_call112_close():
            """"Zamknij" — close the 112 view of ``{"event_id": "<hex>"}``
            (not during a call; the countdown of a crash SMS, if any, is
            not touched)."""
            refused = _crash_kiosk_only("closing the crash window")
            if refused is not None:
                return refused
            data, err = _crash_body()
            if err is not None:
                return err
            eid = data.get("event_id")
            if not isinstance(eid, str) or not _call112.EVENT_ID_RE.fullmatch(eid):
                return jsonify({"ok": False, "error": "bad_event_id"}), 400
            module, err = _call112_module()
            if err is not None:
                return err
            result = module.dismiss(eid)
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            return jsonify({"ok": True})

        # --- Alarm na postoju (src/safety/parking_guard.py) -----------------
        # "Uzbrój" / "Rozbrój" in the Settings row "Postój": loopback ONLY
        # (also with remote_access "full"), a small JSON object body (no
        # "simple" cross-origin POST), rate-limited. Disarming needs owner
        # proof: an owner phone connected to BCM, or the TOTP code from the
        # owner's authenticator app — checked BY THE PHONE; the code is
        # never logged or published.

        def _park_module():
            module = _parking_guard.get_parking_guard()
            if module is None:
                return None, (jsonify({"ok": False, "error": "not_running"}), 409)
            return module, None

        def _park_guard(what: str, key: str):
            refused = _crash_kiosk_only(what)
            if refused is not None:
                return None, None, None, refused
            data, err = _crash_body()
            if err is not None:
                return None, None, None, err
            module, err = _park_module()
            if err is not None:
                return None, None, None, err
            now = time.monotonic()
            limited = _crash_rate_limited(key, _PARK_MIN_INTERVAL_S, now)
            if limited is not None:
                return None, None, None, limited
            return module, data, now, None

        @app.route("/api/parking_guard/arm", methods=["POST"])
        def api_parking_guard_arm():
            """"Uzbrój": the phone arms after its exit window
            (``parking_guard.arm_delay_min``). Body: a JSON object, ignored."""
            module, _data, now, err = _park_guard("arming the parking guard", "park_arm")
            if err is not None:
                return err
            result = module.request_arm()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("park_arm", now)
            return jsonify({"ok": True})

        @app.route("/api/parking_guard/disarm", methods=["POST"])
        def api_parking_guard_disarm():
            """"Rozbrój": ``{}`` while the owner's phone is connected (409
            ``owner_required`` otherwise), or ``{"code": "<6 digits>"}`` —
            the TOTP code the phone checks. The outcome (wrong / used code)
            shows in the row (``cmd``)."""
            module, data, now, err = _park_guard("disarming the parking guard", "park_disarm")
            if err is not None:
                return err
            code = data.get("code")
            if set(data) - {"code"} or ("code" in data and (
                    not isinstance(code, str) or not _parking_guard.CODE_RE.fullmatch(code))):
                return jsonify({"ok": False, "error": "bad_code_format"}), 400
            result = module.request_disarm(code)
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("park_disarm", now)
            return jsonify({"ok": True})

        # --- Traccar (src/network/traccar.py) -------------------------------
        # "Wyślij pozycję teraz": kiosk only (loopback + Host/Origin), a small
        # JSON object body, rate-limited here AND on the phone. It only asks
        # the phone for one point — the URL and the device id are never
        # touched from the browser.

        @app.route("/api/traccar/send", methods=["POST"])
        def api_traccar_send():
            refused = _crash_kiosk_only("sending the position to Traccar")
            if refused is not None:
                return refused
            data, err = _crash_body()
            if err is not None:
                return err
            if data:
                return jsonify({"ok": False, "error": "bad_request"}), 400
            module = _traccar.get_traccar()
            if module is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            now = time.monotonic()
            limited = _crash_rate_limited("traccar_send", _TRACCAR_SEND_MIN_INTERVAL_S, now)
            if limited is not None:
                return limited
            result = module.request_send()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("traccar_send", now)
            return jsonify({"ok": True})

        # --- Wybudzanie (src/power/remote_session.py, plan E) ---------------
        # "Nie usypiaj 30 min" / "Uśpij teraz" in the global banner: loopback
        # ONLY (also with remote_access "full" — a phone in the car's network
        # must not keep the parked car's computer awake or put it to sleep),
        # a small JSON object body (no "simple" cross-origin POST), rate-
        # limited. The body is ignored: the step and the budget are the
        # module's (power.remote_session.*), never the client's.

        def _remote_session_guard(what: str, key: str):
            refused = _crash_kiosk_only(what)
            if refused is not None:
                return None, None, refused
            _data, err = _crash_body()
            if err is not None:
                return None, None, err
            module = _remote_session.get_remote_session()
            if module is None:
                return None, None, (jsonify({"ok": False, "error": "not_running"}), 409)
            now = time.monotonic()
            limited = _crash_rate_limited(key, _REMOTE_SESSION_MIN_INTERVAL_S, now)
            if limited is not None:
                return None, None, limited
            return module, now, None

        @app.route("/api/remote_session/hold", methods=["POST"])
        def api_remote_session_hold():
            """"Nie usypiaj": HOLD:<hold_step_min> to the sensor_hub (on the
            module's worker). 409 ``no_session`` / ``hold_limit``."""
            module, now, err = _remote_session_guard("keeping the computer awake",
                                                     "remote_hold")
            if err is not None:
                return err
            result = module.request_hold()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("remote_hold", now)
            return jsonify({"ok": True})

        @app.route("/api/remote_session/sleep", methods=["POST"])
        def api_remote_session_sleep():
            """"Uśpij teraz": RELEASE to the sensor_hub — the Nano presses
            SHORT (the usual way to S3). 409 ``no_session``."""
            module, now, err = _remote_session_guard("putting the computer to sleep",
                                                     "remote_sleep")
            if err is not None:
                return err
            result = module.request_sleep()
            if not result.get("ok"):
                return jsonify({"ok": False, "error": result.get("error") or "refused"}), 409
            _crash_accepted("remote_sleep", now)
            return jsonify({"ok": True})

        @app.route("/api/crash/recipients", methods=["GET"])
        def api_crash_recipients_get():
            """The recipients for the Settings editor (kiosk only: personal
            data). Only valid ones (E.164, at most 3) — what the phone gets."""
            refused = _crash_kiosk_only("reading the crash SMS recipients")
            if refused is not None:
                return refused
            return jsonify({"recipients": _crash_sms.configured_recipients(viewer._config),
                            "max": _car_phone_agent.MAX_RECIPIENTS})

        @app.route("/api/crash/recipients", methods=["POST"])
        def api_crash_recipients_set():
            """Save ``{"recipients": [...]}`` (at most 3; each E.164 after
            spaces and dashes are removed; empty entries skipped, duplicates
            dropped) to crash_detection.sms.recipients — persisted ONLY in
            the local overlay (cfg.save(); the base YAML is never written).
            All or nothing: one invalid entry = 400, nothing saved. The
            numbers are never logged or published; car_phone_agent pushes
            them to the phone at once (kick)."""
            refused = _crash_kiosk_only("changing the crash SMS recipients")
            if refused is not None:
                return refused
            data, err = _crash_body()
            if err is not None:
                return err
            raw = data.get("recipients")
            if not isinstance(raw, list) or len(raw) > _car_phone_agent.MAX_RECIPIENTS:
                return jsonify({"ok": False, "error": "bad_recipients",
                                "max": _car_phone_agent.MAX_RECIPIENTS}), 400
            numbers: list[str] = []
            for i, entry in enumerate(raw):
                if not isinstance(entry, str) or (entry.strip()
                                                  and not _CRASH_RCPT_TYPED_RE.fullmatch(entry)):
                    return jsonify({"ok": False, "error": "bad_number", "index": i}), 400
                num = re.sub(r"[ -]", "", entry)
                if not num:
                    continue
                digits = num[1:] if num.startswith("+") else num
                if digits.isdigit() and len(digits) == 9:
                    # The editor prints the "+" (the on-screen keyboard has
                    # none) and sends whatever digits were typed after it,
                    # so a Polish number typed WITHOUT 48 ("601234567")
                    # arrives as "+601234567" — Malaysia. Exactly 9 digits
                    # is such a national number. The test SMS would not
                    # catch it (it only checks the phone's "wysłane"). A
                    # rare real 9-digit foreign number fits through
                    # local.yaml.
                    return jsonify({"ok": False, "error": "bad_number", "index": i,
                                    "hint": "no_cc"}), 400
                if not _car_phone_agent.E164_RE.fullmatch(num) \
                        or (num.startswith("+48") and len(num) != 12):
                    # (A Polish number has exactly 9 digits after 48.)
                    return jsonify({"ok": False, "error": "bad_number", "index": i}), 400
                if num not in numbers:
                    numbers.append(num)
            cfg = viewer._config
            if cfg is None:
                return jsonify({"ok": False, "error": "no_config"}), 503
            now = time.monotonic()
            limited = _crash_rate_limited("recipients", _CRASH_RECIPIENTS_MIN_INTERVAL_S, now)
            if limited is not None:
                return limited
            _crash_accepted("recipients", now)
            cfg.set("crash_detection.sms.recipients", numbers)
            persisted = _save_config(cfg, "crash SMS recipients")
            log.info("Crash SMS recipients changed: %d number(s)%s", len(numbers),
                     "" if persisted else " (NOT persisted)")
            agent = _car_phone_agent.get_agent()
            if agent is not None:
                try:
                    agent.kick()
                except Exception:
                    log.debug("agent kick failed", exc_info=True)
            return jsonify({"ok": True, "persisted": persisted, "recipients_n": len(numbers)})

        def _call112_live() -> bool:
            """A 112 call from the crash window is live (dialing / ringing /
            active) — read from the RUNNING call112 module (None once it
            stopped), so a stale bus value can never block the phone."""
            module = _call112.get_call112()
            st = module.state if module is not None else None
            return isinstance(st, dict) and st.get("state") in _call112.LIVE

        def _phone_during_112(action: str):
            """During a live 112 call: the network may not answer, dial or
            hang up at all (403 — in remote_access "full" every LAN / AP /
            PAN device, or a cross-site "simple" POST from a passenger's
            browser, could otherwise end the dispatcher call over HFP); the
            kiosk may not hang up through the phone screen either (409
            ``call112_live``) — the crash window ends a 112 call only with
            the 1-s hold on "Rozłącz" (/api/crash/call112/hangup), the same
            reason the steering-wheel hang-up is ignored (input_bridge).
            The kiosk's "Odbierz" (dispatcher calling back) and dial stay."""
            if not _call112_live():
                return None
            refused = _crash_kiosk_only("controlling a call during a 112 call")
            if refused is not None:
                return refused
            if action == "hangup":
                return jsonify({"ok": False, "error": "call112_live"}), 409
            return None

        @app.route("/api/phone/answer", methods=["POST"])
        def api_phone_answer():
            refused = _phone_during_112("answer")
            if refused is not None:
                return refused
            if viewer._event_bus:
                viewer._event_bus.publish("bt.cmd.answer", True)
            return jsonify({"ok": True})

        @app.route("/api/phone/hangup", methods=["POST"])
        def api_phone_hangup():
            refused = _phone_during_112("hangup")
            if refused is not None:
                return refused
            if viewer._event_bus:
                viewer._event_bus.publish("bt.cmd.hangup", True)
            return jsonify({"ok": True})

        @app.route("/api/media/cover")
        def api_media_cover():
            """Album art of the AA track (patched autoapp, see
            src/multimedia/openauto.py AA_COVER_*). 404 when there is none.
            The URL carries ?v=<media_cover> so a cached copy is safe."""
            from src.multimedia.openauto import AA_COVER_PATH
            got = _read_cover(AA_COVER_PATH)
            if got is None:
                return jsonify({"ok": False, "error": "no cover"}), 404
            data, mime = got
            resp = Response(data, mimetype=mime)
            resp.headers["Cache-Control"] = "private, max-age=600"
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Content-Security-Policy"] = "default-src 'none'"
            return resp

        @app.route("/api/media/<action>", methods=["POST"])
        def api_media_control(action):
            """AVRCP transport control for the now-playing media cards.

            Republishes on bt.cmd.media; BluetoothManager drives the
            phone's MediaPlayer1 over D-Bus.
            """
            action = (action or "").lower()
            if action not in ("play", "pause", "playpause", "next", "previous"):
                return jsonify({"ok": False, "error": "bad action"}), 400
            if viewer._event_bus:
                viewer._event_bus.publish("bt.cmd.media", action)
            return jsonify({"ok": True, "action": action})

        @app.route("/api/phone/status")
        def api_phone_status():
            state = "idle"
            info = {}
            if viewer._event_bus:
                s = viewer._event_bus.get_last("bt.call_state")
                if s:
                    state = s[0] or "idle"
                i = viewer._event_bus.get_last("bt.call_info")
                if i:
                    info = i[0] or {}
            return jsonify({"state": state, "info": info})

        # --- Weather search API ---

        def _owm_geocode(raw_query: Any):
            """Shared by both searches. Errors are CODES, never exception
            text: ``{"results": [], "error": "no_key" | "http" | "network"
            | "bad_response", "http_code": 401}`` — the UI says "brak klucza
            OWM" / "błąd 401 — zły albo nieaktywny klucz" instead of
            nothing, and the request URL (it carries the key) can never end
            up in a response. The outcome is recorded for Settings →
            "Internet i usługi"."""
            import urllib.parse
            query = raw_query.strip() if isinstance(raw_query, str) else ""
            if len(query) < 2:
                return jsonify({"results": []})
            query = query[:100]
            api_key = viewer._config.get("weather.api_key", "") if viewer._config else ""
            api_key = api_key.strip() if isinstance(api_key, str) else ""
            if not api_key:
                return jsonify({"results": [], "error": "no_key", "http_code": None}), 400
            url = (f"https://api.openweathermap.org/geo/1.0/direct"
                   f"?{urllib.parse.urlencode({'q': query, 'limit': 5, 'appid': api_key})}")
            try:
                code, body = _net_services.default_http("GET", url, {}, 5.0)
            except Exception as e:
                result, code = _net_services.classify_error(e)
                _net_services.record("owm", result, code, source="search")
                return jsonify({"results": [], "error": result, "http_code": code}), 502
            if code is None or code >= 300:
                _net_services.record("owm", "http", code, source="search")
                return jsonify({"results": [], "error": "http",
                                "http_code": _http_code(code)}), 502
            try:
                raw = json.loads((body or b"").decode("utf-8", "replace"))
            except ValueError:
                raw = None
            if not isinstance(raw, list):
                _net_services.record("owm", "bad_response", source="search")
                return jsonify({"results": [], "error": "bad_response",
                                "http_code": None}), 502
            _net_services.record("owm", "ok", source="search")
            results = []
            for r in raw[:5]:
                if not isinstance(r, dict):
                    continue
                coords = valid_coords(r.get("lat"), r.get("lon"))
                if coords is None:
                    continue
                results.append({
                    "name": str(r.get("name", ""))[:100],
                    "country": str(r.get("country", ""))[:8],
                    "state": str(r.get("state", "") or "")[:100],
                    "lat": coords[0],
                    "lon": coords[1],
                })
            return jsonify({"results": results})

        @app.route("/api/weather/search")
        def api_weather_search():
            """Geocode city name via OpenWeatherMap Geocoding API."""
            return _owm_geocode(request.args.get("q", ""))

        @app.route("/api/weather/location", methods=["POST"])
        def api_weather_set_location():
            """Set weather location (from search). Triggers re-fetch."""
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                data = {}
            lat = data.get("lat")
            lon = data.get("lon")
            city = data.get("city", "")
            if lat is None or lon is None:
                return jsonify({"error": "missing lat/lon"}), 400
            # The coordinates end up in the OpenWeatherMap URL.
            coords = valid_coords(lat, lon)
            if coords is None:
                return jsonify({"error": "lat/lon must be numbers in range"}), 400
            if viewer._event_bus:
                viewer._event_bus.publish("weather.search_location", {
                    "lat": coords[0], "lon": coords[1],
                    "city": city[:100] if isinstance(city, str) else "",
                })
                return jsonify({"ok": True})
            return jsonify({"error": "missing lat/lon"}), 400

        # --- Travel plan API (A3 Trip screen "Travel Plan" toggle) ---

        @app.route("/api/trip/search")
        def api_trip_search():
            """Geocode a city name for destination selection.

            Reuses the OpenWeatherMap Geocoding API (the OWM key, not the
            ORS one) since BCM already depends on it for weather search.
            Results share the same shape as /api/weather/search.
            """
            return _owm_geocode(request.args.get("q", ""))

        @app.route("/api/trip/destination", methods=["POST"])
        def api_trip_set_destination():
            """Set travel-plan destination and trigger RoutePlanner.plan()."""
            if viewer._trip_computer is None:
                return jsonify({"error": "trip computer not available"}), 503
            data = request.get_json(silent=True)
            data = data if isinstance(data, dict) else {}
            lat = data.get("lat")
            lon = data.get("lon")
            if lat is None or lon is None:
                return jsonify({"error": "missing lat/lon"}), 400
            # Browser input: a real coordinate only (float() let NaN/inf
            # through to the route planner and raised a 500 on a list), and
            # a printable one-line name — it goes into the log and the UI.
            coords = valid_coords(lat, lon)
            if coords is None:
                return jsonify({"error": "lat/lon must be a coordinate"}), 400
            from src.core.notifications import clean_text
            name = clean_text(data.get("name") or data.get("city") or "", 80) or "Destination"
            viewer._trip_computer.set_destination(coords[0], coords[1], name)
            return jsonify({"ok": True, "name": name})

        @app.route("/api/trip/clear", methods=["POST"])
        def api_trip_clear():
            """Clear the active travel plan."""
            if viewer._trip_computer is None:
                return jsonify({"error": "trip computer not available"}), 503
            viewer._trip_computer.clear_destination()
            return jsonify({"ok": True})

        @app.route("/api/trip/route")
        def api_trip_route():
            """Return the current computed travel plan (or null)."""
            if viewer._trip_computer is None:
                return jsonify(None)
            return jsonify(viewer._trip_computer.get_plan_dict())

        @app.route("/api/assistant/stop", methods=["POST"])
        def api_assistant_stop():
            """The stop button of the "Hej Alfa" bubble: silence, no answer."""
            if viewer._event_bus is None:
                return jsonify({"ok": False, "error": "not_running"}), 503
            viewer._event_bus.publish(_assistant.STOP_TOPIC, True)
            return jsonify({"ok": True})

        # --- Debug endpoints ---

        @app.route("/api/debug/weather")
        def api_debug_weather():
            """Debug endpoint: dump weather module state for troubleshooting."""
            bus = viewer._event_bus
            if not bus:
                return jsonify({"error": "no event bus"})
            def _last(topic):
                r = bus.get_last(topic)
                return r[0] if r else None
            return jsonify({
                "weather_current": _last("weather.current"),
                "weather_city": _last("weather.city"),
                "weather_lat": _last("weather.lat"),
                "weather_lon": _last("weather.lon"),
                "weather_forecast": _last("weather.forecast"),
                "gps_lat": _last("gps.lat"),
                "gps_lon": _last("gps.lon"),
                "gps_fix": _last("gps.fix"),
                "lte_connected": _last("lte.connected"),
                "weather_status": _weather_status_summary(_last("weather.status")),
                # Uplinks with the internet probe (None = module not running;
                # internet None = modules.net_diag off).
                "car_phone": {k: v for k, v in (_car_phone_summary(_last("net.car_phone"))
                                                or {}).items()
                              if k in ("state", "iface", "hint", "internet", "route_iface",
                                       "internet_error")} or None,
                "phone_tether": _phone_tether_summary(_last("net.phone_tether")),
                "internet_probe": _net_probe.shared_probe().last,
                # Presence only — never a key value.
                "keys_set": _net_services.key_presence(viewer._config),
                "service_results": _net_services.snapshot(),
                "config_api_key_set": bool(viewer._config.get("weather", {}).get("api_key", "")) if viewer._config else False,
                "config_platform": viewer._config.get("system", {}).get("platform", "?") if viewer._config else "?",
                "hint": ("weather_status.source=demo means no real data yet: last_error no_key = "
                         "BCM_OWM_API_KEY missing in /etc/bcm/bcm.env, http 401 = wrong or not yet "
                         "active key (new OWM keys take up to 2 h), network = no internet "
                         "(see car_phone/phone_tether internet and internet_probe)."),
            })

        # --- Client-side logging ---

        @app.route("/api/log", methods=["POST"])
        def api_client_log():
            """Receive log messages from frontend JS for server-side logging."""
            data = request.get_json(silent=True) or {}
            level = data.get("level", "info")
            msg = data.get("message", "")
            if level == "error":
                log.error("[FRONTEND] %s", msg)
            elif level == "warn":
                log.warning("[FRONTEND] %s", msg)
            else:
                log.info("[FRONTEND] %s", msg)
            return jsonify({"ok": True})

        # --- DTC API ---

        @app.route("/api/dtc/read")
        def api_dtc_read():
            """Read DTC error codes from ECU.

            Publishes obd.dtc.read_request; the EDC15C7Reader services
            it inside its polling thread and answers with obd.dtc.codes.
            Wait (up to 3 s) for an answer FRESHER than our request —
            get_last alone would return the previous read.
            """
            bus = viewer._event_bus
            if not bus:
                return jsonify({"codes": [], "error": "no bus"})
            requested_at = time.time()      # compared with bus timestamps
            bus.publish("obd.dtc.read_request", True)
            # The wait itself on the monotonic clock: a wall-clock jump
            # (bcm-timesync) must not keep this request thread spinning.
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                result = bus.get_last("obd.dtc.codes")
                if result and result[1] >= requested_at:
                    codes = result[0]
                    if codes is None:
                        return jsonify({"codes": [],
                                        "error": "ECU communication failed"})
                    return jsonify({"codes": codes})
                time.sleep(0.05)
            # Timeout — OBD module disabled or ECU not answering
            stale = bus.get_last("obd.dtc.codes")
            # "codes" may be an older reading: "error" says so
            return jsonify({"codes": (stale[0] if stale and stale[0] else []),
                            "error": "timeout"})

        @app.route("/api/dtc/clear", methods=["POST"])
        def api_dtc_clear():
            """Clear all engine codes, then read them again.

            → ``{ok, codes}``; ``codes`` = what is still there (a fault that
            is present comes back at once), None when the re-read failed.
            ``error``: ``moving`` (409: never while driving), ``refused``
            (the ECU said no, e.g. the engine runs), ``timeout`` (no link).
            """
            bus = viewer._event_bus
            if not bus:
                return jsonify({"ok": False, "error": "no bus"})
            requested_at = time.time()      # compared with bus timestamps
            speed = bus.get_last("obd.speed")
            if speed and isinstance(speed[0], (int, float)) and speed[0] > 3 \
                    and requested_at - speed[1] < 10:
                return jsonify({"ok": False, "error": "moving"}), 409
            bus.publish("obd.dtc.clear_request", True)
            deadline = time.monotonic() + 5.0
            cleared = None
            while time.monotonic() < deadline:
                if cleared is None:
                    result = bus.get_last("obd.dtc.cleared")
                    if result and result[1] >= requested_at:
                        cleared = result
                        if not result[0]:
                            return jsonify({"ok": False, "error": "refused"})
                else:
                    codes = bus.get_last("obd.dtc.codes")
                    if codes and codes[1] >= cleared[1]:
                        return jsonify({"ok": True, "codes": codes[0]})
                time.sleep(0.05)
            if cleared is not None:
                return jsonify({"ok": True, "codes": None})
            return jsonify({"ok": False, "error": "timeout"})

        @app.route("/api/i18n/<lang>")
        def api_i18n(lang):
            from src.dashboard.i18n import STRINGS
            strings = STRINGS.get(lang, STRINGS.get("en", {}))
            return jsonify(strings)

        # --- Camera MJPEG stream for reverse view ---

        @app.route("/api/camera/stream")
        def camera_stream():
            """MJPEG stream of one camera role (src/camera/stream.py).

            Query param ``cam``: ``front`` | ``rear`` (default) | ``left`` |
            ``right``, resolved through ``camera.<role>_device``. 503 when
            that camera is not there: the page then shows its placeholder,
            never the picture of another camera.
            """
            try:
                import cv2  # noqa: F401 — the feed needs it
            except ImportError:
                return "opencv not available", 503
            from src.camera import stream as cam_stream

            role = (request.args.get("cam") or "rear").lower()
            if role not in cam_stream.ROLES:
                return "invalid cam role", 400
            device = cam_stream.role_device(viewer._config, role)
            if device is None:
                return "camera not connected", 503
            return Response(
                cam_stream.mjpeg_parts(viewer._config, role, device,
                                       lambda: viewer._running),
                mimetype=cam_stream.BOUNDARY_MIME)

        @app.route("/api/camera/available")
        def camera_available():
            """Role → bool, plus ``available`` = any of them."""
            try:
                import cv2  # noqa: F401
            except ImportError:
                return jsonify({"available": False})
            from src.camera import stream as cam_stream

            result = cam_stream.available(viewer._config)
            result["available"] = any(result.values())
            return jsonify(result)

        # --- Refuel log (src/trip/fuel_log.py, modules.fuel_log) ---

        # Validation errors of FuelLog.add → 400; the rest says the module
        # cannot take the entry right now.
        _FUEL_BAD_INPUT = ("bad_request", "litres_required", "litres_range", "price_range",
                           "odometer_range", "odometer_backwards", "bad_full",
                           "note_too_long", "odometer_required", "odometer_jump",
                           "manual_range")

        def _fuel_body():
            if request.content_length is not None and request.content_length > _FUEL_MAX_BODY:
                return None, (jsonify({"ok": False, "error": "too_large"}), 413)
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return None, (jsonify({"ok": False, "error": "bad_request"}), 400)
            return data, None

        def _fuel_error(error: str):
            if error in _FUEL_BAD_INPUT:
                return jsonify({"ok": False, "error": error}), 400
            if error == "not_found":
                return jsonify({"ok": False, "error": error}), 404
            if error == "db_error":
                return jsonify({"ok": False, "error": error}), 503
            # not_running, read_only, not_last
            return jsonify({"ok": False, "error": error}), 409

        _FUEL_UNSET = object()

        def _fuel_reserve(now: float, slot: str = "fuel"):
            """Check and take the fuel rate-limit slot in one step.

            Flask is threaded: check-then-record after fuel.add() let two
            overlapping taps both pass and store the refuel twice. Returns
            (429 response or None, previous slot value for _fuel_release).
            ``slot``: refuels, odometer readings ("fuel_odo") and the
            settings ("fuel_settings") are limited separately — a reading
            typed right after a refuel must not be a 429."""
            with viewer._crash_lock:
                last = viewer._crash_last.get(slot)
                if last is not None and 0 <= now - last < _FUEL_MIN_INTERVAL_S:
                    wait = int(_FUEL_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return (res, 429), _FUEL_UNSET
                viewer._crash_last[slot] = now
                return None, (last if last is not None else _FUEL_UNSET)

        def _fuel_release(previous, now: float, slot: str = "fuel") -> None:
            """Give the slot back after a refused entry, so the corrected
            retry (e.g. the confirm_odometer second save) is not a 429."""
            with viewer._crash_lock:
                if viewer._crash_last.get(slot) != now:
                    return          # another request took it meanwhile
                if previous is _FUEL_UNSET:
                    viewer._crash_last.pop(slot, None)
                else:
                    viewer._crash_last[slot] = previous

        @app.route("/api/fuel/refuel", methods=["POST"])
        def api_fuel_refuel():
            """"Zatankowano" on A3: ``{litres, price_per_l?, odometer_km?,
            full?, note?, confirm_odometer?}`` (numbers or strings with ","/".").
            Kiosk only (writes a record), one per _FUEL_MIN_INTERVAL_S (a
            double tap must not store it twice). 201 with the stored entry
            and ``warnings`` (litres_over_tank, odometer_backwards,
            clock_behind); 400 with an error code the screen translates."""
            refused = _crash_kiosk_only("entering a refuel")
            if refused is not None:
                return refused
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            data, err = _fuel_body()
            if err is not None:
                return err
            now = time.monotonic()
            limited, previous = _fuel_reserve(now)
            if limited is not None:
                return limited
            try:
                result = fuel.add(data)
            except Exception:
                _fuel_release(previous, now)
                raise
            if not result.get("ok"):
                _fuel_release(previous, now)
                return _fuel_error(str(result.get("error") or "bad_request"))
            refuel = _fuel_refuel_json(result.get("refuel"))
            warnings = [w for w in result.get("warnings") or []
                        if w in ("litres_over_tank", "odometer_backwards", "clock_behind")]
            return jsonify({"ok": True, "refuel": refuel, "warnings": warnings}), 201

        @app.route("/api/service/plan", methods=["POST"])
        def api_service_plan():
            """The service form on A5: ``{item, last_km, months_ago, every_km,
            every_months}`` (src/vehicle/service_plan.py). Kiosk only. Saving
            the same form twice changes nothing, so there is no rate limit."""
            refused = _crash_kiosk_only("entering a service")
            if refused is not None:
                return refused
            plan = _service_plan.get_service_plan(viewer._event_bus)
            if plan is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            data, err = _fuel_body()
            if err is not None:
                return err
            result = plan.set_item(data)
            if result.get("ok"):
                return jsonify({"ok": True})
            return jsonify(result), 503 if result.get("error") == "write_failed" else 400

        @app.route("/api/engine/warnings", methods=["GET", "POST"])
        def api_engine_warnings():
            """Which engine warnings are on (src/obd/engine_watch.py). POST
            ``{key, muted}`` switches one off or on. Both answer with the
            whole list. Kiosk only; the same POST twice changes nothing."""
            refused = _crash_kiosk_only("choosing engine warnings")
            if refused is not None:
                return refused
            watch = _engine_watch.get_engine_watch(viewer._event_bus)
            if watch is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            if request.method == "POST":
                data, err = _fuel_body()
                if err is not None:
                    return err
                result = watch.set_muted(data.get("key"), data.get("muted"))
                if not result.get("ok"):
                    return jsonify(result), 503 if result.get("error") == "write_failed" else 400
            return jsonify({"ok": True, "warnings": watch.warnings()})

        @app.route("/api/fuel/refuel/<int:refuel_id>", methods=["DELETE"])
        def api_fuel_refuel_delete(refuel_id):
            """Delete the NEWEST refuel (undo a typo; older entries → 409
            not_last). Kiosk only, rate-limited like the POST."""
            refused = _crash_kiosk_only("deleting a refuel")
            if refused is not None:
                return refused
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            if refuel_id > _MAX_TRIP_ID:
                return jsonify({"ok": False, "error": "not_found"}), 404
            now = time.monotonic()
            limited, previous = _fuel_reserve(now)
            if limited is not None:
                return limited
            try:
                result = fuel.delete(refuel_id)
            except Exception:
                _fuel_release(previous, now)
                raise
            if not result.get("ok"):
                _fuel_release(previous, now)
                return _fuel_error(str(result.get("error") or "bad_request"))
            return jsonify({"ok": True})

        def _fuel_reading_json(r: Any) -> Optional[dict]:
            """One odometer reading → id, ts and km only."""
            if not isinstance(r, dict):
                return None
            rid = r.get("id")
            if isinstance(rid, bool) or not isinstance(rid, int) or rid < 1:
                return None
            km = _fuel_num(r.get("odometer_km"), 0, 1e7, 1)
            if km is None:
                return None
            return {"id": rid, "ts": _fuel_num(r.get("ts"), 0, 1e11, 0), "odometer_km": km}

        @app.route("/api/fuel/odometer", methods=["POST"])
        def api_fuel_odometer():
            """"Licznik" on A3: ``{odometer_km, confirm_odometer?}`` (number or
            string with ","/"."). Kiosk only, its own rate-limit slot. 201
            with the reading and ``warnings`` (odometer_backwards,
            odometer_jump, clock_behind); 400 odometer_required /
            odometer_range / odometer_backwards / odometer_jump (the last two
            are saved on a retry with ``confirm_odometer: true``)."""
            refused = _crash_kiosk_only("entering the odometer")
            if refused is not None:
                return refused
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            data, err = _fuel_body()
            if err is not None:
                return err
            # Whitelist: nothing else from the body reaches the module.
            clean = {"odometer_km": data.get("odometer_km"),
                     "confirm_odometer": data.get("confirm_odometer") is True}
            now = time.monotonic()
            limited, previous = _fuel_reserve(now, "fuel_odo")
            if limited is not None:
                return limited
            try:
                result = fuel.add_odometer(clean)
            except Exception:
                _fuel_release(previous, now, "fuel_odo")
                raise
            if not result.get("ok"):
                _fuel_release(previous, now, "fuel_odo")
                return _fuel_error(str(result.get("error") or "bad_request"))
            warnings = [w for w in result.get("warnings") or []
                        if w in ("odometer_backwards", "odometer_jump", "clock_behind")]
            return jsonify({"ok": True, "reading": _fuel_reading_json(result.get("reading")),
                            "warnings": warnings}), 201

        @app.route("/api/fuel/odometer/<int:reading_id>", methods=["DELETE"])
        def api_fuel_odometer_delete(reading_id):
            """Delete the NEWEST odometer reading (older → 409 not_last).
            Kiosk only, its own rate-limit slot: undoing a typo right after
            saving it must not be a 429 (only the newest row can go)."""
            refused = _crash_kiosk_only("deleting an odometer reading")
            if refused is not None:
                return refused
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            if reading_id > _MAX_TRIP_ID:
                return jsonify({"ok": False, "error": "not_found"}), 404
            now = time.monotonic()
            limited, previous = _fuel_reserve(now, "fuel_odo_del")
            if limited is not None:
                return limited
            try:
                result = fuel.delete_odometer(reading_id)
            except Exception:
                _fuel_release(previous, now, "fuel_odo_del")
                raise
            if not result.get("ok"):
                _fuel_release(previous, now, "fuel_odo_del")
                return _fuel_error(str(result.get("error") or "bad_request"))
            return jsonify({"ok": True})

        @app.route("/api/fuel/settings", methods=["POST"])
        def api_fuel_settings():
            """Manual consumption ``{manual_l100: number | "6,5" | null}``
            (2–30 l/100; null or "" clears it). Kiosk only, its own slot.
            Saved to config/local.yaml (BCMConfig.set + save: atomic, keeps
            a .bak — engine-off is a power cut) and applied live when the
            module runs. ``persisted`` false = in memory only."""
            refused = _crash_kiosk_only("changing the fuel settings")
            if refused is not None:
                return refused
            data, err = _fuel_body()
            if err is not None:
                return err
            if set(data) != {"manual_l100"}:
                return jsonify({"ok": False, "error": "bad_request"}), 400
            value, error = _fuel_log.parse_manual_l100(data.get("manual_l100"))
            if error:
                return jsonify({"ok": False, "error": error}), 400
            cfg = viewer._config
            if cfg is None:
                return jsonify({"ok": False, "error": "no_config"}), 503
            now = time.monotonic()
            limited, _previous = _fuel_reserve(now, "fuel_settings")
            if limited is not None:
                return limited
            cfg.set("fuel_log.manual_l100", value)
            persisted = _save_config(cfg, "fuel settings")
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            applied = False
            if fuel is not None:
                try:
                    applied = bool(fuel.set_manual_l100(value).get("ok"))
                except Exception:
                    log.exception("Applying the manual consumption failed")
            return jsonify({"ok": True, "manual_l100": value, "persisted": persisted,
                            "applied": applied})

        # ── Pro Micro: OSD homing, gauge calibration (kiosk only) ─────────

        @app.route("/api/brightness/osd_home", methods=["POST"])
        def api_brightness_osd_home():
            """Settings "Kalibruj (zeruj)": the OSD backend forgets its
            counted panel level and re-homes. Kiosk only, one per
            _OSD_HOME_MIN_INTERVAL_S (each one sweeps the backlight)."""
            refused = _crash_kiosk_only("re-homing the screen brightness")
            if refused is not None:
                return refused
            ctrl = _brightness.get_brightness_controller()
            if ctrl is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            now = time.monotonic()
            with viewer._crash_lock:
                last = viewer._crash_last.get("osd_home")
                if last is not None and 0 <= now - last < _OSD_HOME_MIN_INTERVAL_S:
                    wait = int(_OSD_HOME_MIN_INTERVAL_S - (now - last)) + 1
                    res = jsonify({"ok": False, "error": "too many requests",
                                   "retry_after": wait})
                    res.headers["Retry-After"] = str(wait)
                    return res, 429
                viewer._crash_last["osd_home"] = now
            if not ctrl.request_osd_home():
                return jsonify({"ok": False, "error": "not_osd"}), 409
            return jsonify({"ok": True})

        @app.route("/api/gauges/fuel_point", methods=["POST"])
        def api_gauges_fuel_point():
            """``{point: empty|reserve|half|full|clear}``: the median of the
            last 30 s of the fuel gauge ratio becomes that calibration point
            (``clear`` drops them all). Kiosk only, own rate-limit slot.
            Saved to ``fuel_sender.gauge_points`` in config/local.yaml."""
            refused = _crash_kiosk_only("calibrating the fuel gauge")
            if refused is not None:
                return refused
            data, err = _fuel_body()
            if err is not None:
                return err
            point = data.get("point")
            if set(data) != {"point"} or not isinstance(point, str) \
                    or point not in _fuel_sender.GAUGE_POINTS + ("clear",):
                return jsonify({"ok": False, "error": "bad_point"}), 400
            sender = _fuel_sender.get_fuel_sender()
            if sender is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            cfg = viewer._config
            if cfg is None:
                return jsonify({"ok": False, "error": "no_config"}), 503
            now = time.monotonic()
            limited, previous = _fuel_reserve(now, "gauge_fuel")
            if limited is not None:
                return limited
            result = sender.clear_points() if point == "clear" else sender.record_point(point)
            if not result.get("ok"):
                _fuel_release(previous, now, "gauge_fuel")
                error = result.get("error")
                return jsonify({"ok": False, "error": error if error in _GAUGE_ERRORS
                                else "bad_request"}), 409 if error == "no_reading" else 400
            points = {k: v for k, v in (result.get("points") or {}).items()
                      if k in _fuel_sender.GAUGE_POINTS}
            cfg.set(_fuel_sender.GAUGE_POINTS_CFG, points)
            persisted = _save_config(cfg, "fuel gauge calibration")
            return jsonify({"ok": True, "points": points, "persisted": persisted})

        @app.route("/api/gauges/coolant", methods=["POST"])
        def api_gauges_coolant():
            """``{action: cold|warm|clear}``: coolant gauge calibration —
            ``cold`` = outside temperature (only after a long stop), ``warm``
            = coolant_gauge.warm_c (88 °C, needle in its usual place after a
            long drive). Kiosk only, own slot; saved to coolant_gauge.cold /
            .warm in config/local.yaml."""
            refused = _crash_kiosk_only("calibrating the coolant gauge")
            if refused is not None:
                return refused
            data, err = _fuel_body()
            if err is not None:
                return err
            action = data.get("action")
            if set(data) != {"action"} or action not in ("cold", "warm", "clear"):
                return jsonify({"ok": False, "error": "bad_action"}), 400
            cg = _coolant_gauge.get_coolant_gauge()
            if cg is None:
                return jsonify({"ok": False, "error": "not_running"}), 409
            cfg = viewer._config
            if cfg is None:
                return jsonify({"ok": False, "error": "no_config"}), 503
            now = time.monotonic()
            limited, previous = _fuel_reserve(now, "gauge_coolant")
            if limited is not None:
                return limited
            result = cg.record(action)
            if not result.get("ok"):
                _fuel_release(previous, now, "gauge_coolant")
                error = result.get("error")
                return jsonify({"ok": False, "error": error if error in _GAUGE_ERRORS
                                else "bad_request"}), 409 if error in ("no_reading",
                                                                       "no_ambient") else 400
            cfg.set("coolant_gauge.cold", result.get("cold"))
            cfg.set("coolant_gauge.warm", result.get("warm"))
            persisted = _save_config(cfg, "coolant gauge calibration")
            return jsonify({"ok": True, "persisted": persisted})

        @app.route("/api/fuel/log")
        def api_fuel_log():
            """Refuels, newest first, with the interval each full fill closes,
            and the statistics. Read-only — reachable from the network in
            ``tracking``/``readonly`` like /api/tracking/*; numbers only (no
            position, no note)."""
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is None:
                return jsonify({"error": "fuel log module is not running (modules.fuel_log)",
                                "refuels": []}), 503
            limit = _clamp_limit(request.args.get("limit"))
            try:
                rows = fuel.list_refuels(limit)
                readings = fuel.list_odometer(limit)
                stats = fuel.stats()
            except Exception:
                log.exception("Reading the refuel log failed")
                return jsonify({"error": "refuel database unavailable", "refuels": []}), 503
            intervals = stats.get("intervals") or {}
            out = []
            for r in rows:
                item = _fuel_refuel_json({**r, "interval": intervals.get(r.get("id"))})
                if item is not None:
                    out.append(item)
            odo = [x for x in (_fuel_reading_json(r) for r in readings) if x is not None]
            return jsonify({"refuels": out, "odometer_readings": odo,
                            "stats": _fuel_log_summary(viewer._config, stats)})

        # --- Trips + GPX (src/location/tracker.py) ---

        @app.route("/api/tracking/trips")
        def api_tracking_trips():
            tracker = viewer._tracker()
            if tracker is None:
                return jsonify({"error": "tracking module is not running (modules.tracking)",
                                "trips": []}), 503
            limit = _clamp_limit(request.args.get("limit"))
            try:
                trips = tracker.list_trips(limit)
            except Exception:
                log.exception("Listing trips failed")
                return jsonify({"error": "trip database unavailable", "trips": []}), 503
            out = [t for t in (_trip_json(raw) for raw in trips or []) if t is not None]
            return jsonify({"trips": out})

        @app.route("/api/tracking/trips/<int:trip_id>.gpx")
        def api_tracking_trip_gpx(trip_id):
            tracker = viewer._tracker()
            if tracker is None:
                return jsonify({"error": "tracking module is not running (modules.tracking)"}), 503
            if trip_id > _MAX_TRIP_ID:
                return jsonify({"error": "no such trip"}), 404
            try:
                trip = tracker.get_trip(trip_id)
                if not trip or not trip.get("points"):
                    return jsonify({"error": "no such trip, or it has no points"}), 404
                gpx = tracker.export_gpx(trip_id)
            except Exception:
                log.exception("GPX export of trip %d failed", trip_id)
                return jsonify({"error": "trip database unavailable"}), 503
            day = _local_time(trip.get("start_ts"), "%Y%m%d") or "00000000"
            resp = Response(gpx, mimetype="application/gpx+xml")
            # Only digits go into the header — nothing to escape.
            resp.headers["Content-Disposition"] = (
                f'attachment; filename="bcm-trip-{int(trip_id)}-{day}.gpx"')
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Cache-Control"] = "no-store"
            return resp

        # --- A3 trip history: day view + frequent routes (src/trip/trip_history.py) ---

        def _history_fuel():
            """(refuels, stats, ECU fuel) of the refuel log for the fuel estimate, or None."""
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is None:
                return None
            # The FULL stats, not the bus copy of fuel.stats: publish_stats
            # strips the per-interval map ("intervals"), and without it every
            # journey would fall back to the lifetime average. The GPS
            # distance cost is paid at most once per CACHE_TTL_S, because
            # TripHistory._index caches the basis (and calls this outside
            # the tracker lock, which fuel.stats() takes itself).
            return (fuel.list_refuels(_fuel_log.MAX_LIST_LIMIT), fuel.stats(),
                    fuel.ecu_fuel_rows())

        # Street addresses of the places (trip_history.addresses, opt-in:
        # src/trip/place_names.py sends place centres to ORS once each).
        if viewer._place_names is None:
            viewer._place_names = _place_names.from_config(viewer._config)
        history = _trip_history.TripHistory(
            viewer._tracker, _history_fuel,
            address=viewer._place_names.lookup if viewer._place_names is not None else None)

        def _history_reply(compute):
            try:
                out = compute()
            except Exception:
                log.exception("Trip history failed")
                return jsonify({"ok": False, "error": "db_unavailable"}), 503
            if out is None:
                return jsonify({"ok": False, "error": "not_running"}), 503
            resp = jsonify({"ok": True, **out})
            resp.headers["Cache-Control"] = "no-store"
            return resp

        @app.route("/api/trips/day")
        def api_trips_day():
            # ?date=YYYY-MM-DD (strict, 2000-01-01..today); none = today.
            day, error = _trip_history.parse_day(request.args.get("date"), history.today())
            if error:
                return jsonify({"ok": False, "error": error}), 400
            return _history_reply(lambda: history.day(day))

        @app.route("/api/trips/frequent")
        def api_trips_frequent():
            return _history_reply(history.frequent)

        @app.route("/trips")
        def trips_page():
            tracker = viewer._tracker()
            trips = None
            if tracker is not None:
                try:
                    trips = tracker.list_trips(_TRIPS_PAGE_LIMIT)
                except Exception:
                    log.exception("Listing trips for /trips failed")
            refuels = None
            fuel = _fuel_log.get_fuel_log(viewer._event_bus)
            if fuel is not None:
                try:
                    intervals = fuel.stats().get("intervals") or {}
                    refuels = [x for x in (
                        _fuel_refuel_json({**r, "interval": intervals.get(r.get("id"))})
                        for r in fuel.list_refuels(_TRIPS_PAGE_LIMIT)) if x is not None]
                except Exception:
                    log.exception("Listing refuels for /trips failed")
            last = None
            if viewer._event_bus is not None:
                got = viewer._event_bus.get_last(_last_park.TOPIC)
                last = _last_park_summary(got[0] if got is not None else None)
            body = _render_trips_html(trips, viewer._gps_status_line(), refuels, last)
            resp = Response(body, status=200 if trips is not None else 503,
                            mimetype="text/html")
            resp.headers["Content-Security-Policy"] = _TRIPS_CSP
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Cache-Control"] = "no-store"
            return resp

        # --- Pilot WWW (src/dashboard/web_pilot.py) ---
        def _pilot_publish(topic, value):
            if viewer._event_bus is not None:
                viewer._event_bus.publish(topic, value)

        _web_pilot.register_routes(
            app, sock, settings=viewer._pilot_settings,
            pairing=viewer._pilot_pairing, vinput=viewer._pilot_input,
            publish=_pilot_publish,
            page_dir=os.path.join(viewer._web_dir, "pilot"),
            is_kiosk=lambda: _kiosk_request(request.remote_addr, request.host,
                                            request.headers.get("Origin")),
            origin_ok=lambda: _ws_origin_allowed(request.headers.get("Origin"),
                                                 request.host),
            is_running=lambda: viewer._running)

        # --- Local music API (src/dashboard/web_music.py): the kiosk, or a
        # phone paired with the pilot (Bearer token) ---
        def _music_authorized() -> bool:
            if _kiosk_request(request.remote_addr, request.host, request.headers.get("Origin")):
                return True
            pairing = viewer._pilot_pairing
            return pairing is not None and pairing.verify(
                _web_pilot._bearer(request.headers.get("Authorization"))) is not None

        _web_music.register_routes(app, service=viewer._music, authorized=_music_authorized)

        # --- WebSocket: real-time data stream ---

        @sock.route("/ws")
        def ws_data_handler(ws):
            # Same-origin check as /ws/input: a foreign page open in a
            # browser on the network must not read the dashboard stream
            # (position, caller, contacts on screen).
            origin = request.headers.get("Origin")
            if not _ws_origin_allowed(origin, request.host):
                log.debug("Rejected /ws from foreign Origin %r (host %r)",
                          origin, request.host)
                return
            log.info("WebSocket client connected (data)")
            # Send the initial full snapshot BEFORE registering for
            # broadcasts: simple-websocket's send() has no lock, so the
            # broadcast thread sending on the same socket at the same time
            # could interleave the two frames' bytes, and Chromium closes a
            # socket with a corrupt frame (onclose -> "DISCONNECTED").
            try:
                snapshot = json.dumps(viewer._get_dashboard_data(), default=str)
                ws.send(snapshot)
            except Exception:
                pass
            with viewer._ws_lock:
                viewer._ws_clients.append(ws)
            try:
                while viewer._running:
                    try:
                        # Keep connection alive — receive pings/pongs
                        msg = ws.receive(timeout=5)
                    except TimeoutError:
                        continue
                    except Exception:
                        break
                    if msg is None:
                        continue
            except Exception:
                pass
            finally:
                with viewer._ws_lock:
                    try:
                        viewer._ws_clients.remove(ws)
                    except ValueError:
                        pass
                log.info("WebSocket client disconnected (data)")

        # --- WebSocket: browser input ---

        @sock.route("/ws/input")
        def ws_input_handler(ws):
            origin = request.headers.get("Origin")
            if not _ws_origin_allowed(origin, request.host):
                # Returning closes the socket before a single message is read.
                log.debug("Rejected /ws/input from foreign Origin %r (host %r)",
                          origin, request.host)
                return
            ip = _client_ip(request.remote_addr)
            viewer._serve_input_ws(ws, local=ip is not None and ip.is_loopback)

        return app
