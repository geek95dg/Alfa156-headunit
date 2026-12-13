"""Main screen profile: the 7" 1024x600 panel or the 10.1" 1540x720 one.

The car still runs the 7" 1024x600 touch panel; the 10.1" 1540x720 panel
(with the second button panel and its volume knob) comes later. The SAME
code has to work on both after a ``git pull``, without hand edits, so the
main screen size is DETECTED at runtime instead of being hard-coded in
config/bcm_config.yaml, and everything that depends on it is derived from
it here (one place):

* the panel area Android Auto is laid out for (``openauto._aa_panel_size``)
  and, through ``openauto.aa_geometry``, the margins / crop / DPI;
* the default interface scale (``display.dashboard.ui_scale``), AA fit mode
  (``multimedia.aa_fit``) and AA DPI (``multimedia.aa_dpi``) — each used only
  while the owner has not set that key himself (config/local.yaml);
* what Settings → "Ekran" shows ("1024×600 (7") — wykryto automatycznie").

``display.profile`` (config, Settings → "Ekran"):

* ``auto`` (default): the detected size. A legacy config/local.yaml with
  ``display.dashboard.width/height`` (or ``display.multimedia.*``) set is
  only a hint: it wins when nothing is detected, or when it is not a
  profile's nominal size (1024x600 / 1540x720) and the detected panel is of
  the same class (see :func:`_explicit_wins_in_auto`).
* ``7`` / ``10``: the profile is forced. Its nominal size (1024x600 /
  1540x720) is used unless the detected size is of the same profile
  (e.g. a 1520x720 panel under ``10``), legacy width/height are ignored.
* ``custom``: the explicit width/height (else the detected size), with the
  defaults of whatever profile that size looks like.

Where the size comes from, first hit wins (see :func:`detect`):

1. ``kiosk`` — the main kiosk window reports its viewport
   (``POST /api/display/viewport``, loopback only): the size the dashboard
   really has. Kept in memory only (never in local.yaml).
2. ``xinitrc`` — the kiosk start script writes the mode xrandr actually set
   (``/tmp/bcm-display.env``, ``BCM_DISPLAY_STATE`` overrides the path;
   config/scripts/bcm-main-display.sh). Only after setup-x86.sh was re-run;
   older ``~/.xinitrc`` files do not write it, which is fine.
3. ``drm`` — the preferred (EDID) mode of a connected connector from
   ``/sys/class/drm`` (``BCM_DRM_ROOT``): known before X starts, so also at
   boot, before the kiosk exists. With two screens the 6.86" 1280x480 one
   (``display.small``) is skipped; ``display.main_output`` (xrandr name,
   e.g. ``HDMI-2``) picks the main one when there is a doubt.
4. nothing: 1024x600 (the 7" panel, the old code default).

Nothing here raises: a missing file, junk in it or a missing /sys simply
means "not detected".
"""

from __future__ import annotations

import glob
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

#: Config keys.
PROFILE_KEY = "display.profile"
MAIN_OUTPUT_KEY = "display.main_output"

#: ``display.profile`` values (Settings offers all four).
PROFILE_SETTINGS = ("auto", "7", "10", "custom")
#: Other spellings accepted from a hand-edited config.
_PROFILE_ALIASES = {
    "": "auto", "automat": "auto", "main_7": "7", "7in": "7", '7"': "7", "7.0": "7",
    "main_10": "10", "10.1": "10", "10,1": "10", '10.1"': "10", '10,1"': "10", "101": "10",
}

#: Kiosk state file written by the xinitrc (config/scripts/bcm-main-display.sh).
DEFAULT_STATE_FILE = "/tmp/bcm-display.env"
DEFAULT_DRM_ROOT = "/sys/class/drm"

#: Sane range of a panel dimension (anything else is junk / a typo).
DIM_MIN = 200
DIM_MAX = 16384
#: The old code default and what applies when nothing is known.
DEFAULT_SIZE = (1024, 600)
#: Width / height at or above which a panel counts as "wide" (10.1" class):
#: 1540x720 = 2.14, 1520x720 = 2.11, 1920x720 = 2.67; 16:9 = 1.78,
#: 1024x600 = 1.71, 1280x800 = 1.6.
WIDE_ASPECT = 1.95
#: How far a size may be from 1024x600 to still count as the 7" panel.
_SEVEN_TOLERANCE = 32
#: Detection from file / sysfs is cached this long (aa_geometry is read for
#: every AA touch event).
CACHE_S = 5.0


@dataclass(frozen=True)
class Profile:
    """Nominal size and the defaults of one panel class."""
    name: str
    size: tuple[int, int]
    ui_scale: float
    aa_fit: str
    aa_dpi: int
    label: str


#: The two panels. The 7" values are exactly what the car ran with before
#: the 10.1" work (config 1024x600, no ui_scale → 1.0, no aa_fit → stretch,
#: no aa_dpi → 140): the same openauto.ini (Resolution 720p, ScreenDPI 140,
#: margins 0, Xvfb 1024x600).
PROFILES = {
    "7": Profile("7", (1024, 600), 1.0, "stretch", 140, '7"'),
    "10": Profile("10", (1540, 720), 1.1, "widescreen", 160, '10,1"'),
}
#: Defaults of a size that is neither (custom): neutral scale, the AA DPI of
#: the code, the fit by aspect ratio (see :func:`profile_defaults`).
CUSTOM_UI_SCALE = 1.0
CUSTOM_AA_DPI = 140

_NAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,32}")
_MODE_RE = re.compile(r"(\d{2,5})x(\d{2,5})")

_lock = threading.Lock()
_report: Optional[dict] = None
_cache: dict = {"at": None, "value": None, "key": None}


# ── helpers ────────────────────────────────────────────────────────────────


def _cfg_get(cfg: Any, key: str, default: Any = None) -> Any:
    if cfg is None:
        return default
    try:
        return cfg.get(key, default)
    except Exception:
        return default


def _dim(value: Any) -> Optional[int]:
    """A panel dimension from config / a file, or None (bool, text, range)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int) or not DIM_MIN <= value <= DIM_MAX:
        return None
    return value


def valid_size(w: Any, h: Any) -> Optional[tuple[int, int]]:
    """``(w, h)`` as ints if both are sane panel dimensions, else None."""
    w, h = _dim(w), _dim(h)
    return (w, h) if w is not None and h is not None else None


def normalize_setting(value: Any) -> str:
    """A ``display.profile`` value → 'auto' / '7' / '10' / 'custom'.
    Anything not understood is 'auto' (never crashes, never guesses a
    forced profile)."""
    if isinstance(value, bool) or value is None:
        return "auto"
    if isinstance(value, (int, float)):
        value = {7: "7", 10: "10", 10.1: "10"}.get(value, "")
    name = str(value).strip().lower()
    name = _PROFILE_ALIASES.get(name, name)
    return name if name in PROFILE_SETTINGS else "auto"


def profile_setting(cfg: Any) -> str:
    return normalize_setting(_cfg_get(cfg, PROFILE_KEY, "auto"))


def classify(width: int, height: int) -> Optional[str]:
    """'10' for a wide panel (aspect >= 1.95), '7' for ~1024x600, else
    None (custom: e.g. a 1920x1080 bench monitor or a 1280x800 panel)."""
    if width <= 0 or height <= 0:
        return None
    if width / height >= WIDE_ASPECT:
        return "10"
    if abs(width - DEFAULT_SIZE[0]) <= _SEVEN_TOLERANCE and \
            abs(height - DEFAULT_SIZE[1]) <= _SEVEN_TOLERANCE:
        return "7"
    return None


def explicit_size(cfg: Any) -> Optional[tuple[int, int]]:
    """``display.multimedia.{width,height}`` (the AA area), else
    ``display.dashboard.{width,height}`` — set only by an owner's
    config/local.yaml (or the bench config) now; the base config has none.
    Each block counts only with BOTH dimensions valid."""
    for block in ("display.multimedia", "display.dashboard"):
        size = valid_size(_cfg_get(cfg, f"{block}.width"), _cfg_get(cfg, f"{block}.height"))
        if size is not None:
            return size
    return None


def drm_name(xrandr_name: str) -> str:
    """xrandr output name → DRM connector name (HDMI-2 → HDMI-A-2; DP-1
    and the rest are the same), as setup-x86.sh's drm_name()."""
    m = re.fullmatch(r"HDMI-(\d+)", xrandr_name or "")
    return f"HDMI-A-{m.group(1)}" if m else (xrandr_name or "")


# ── sources ────────────────────────────────────────────────────────────────


def report_viewport(width: Any, height: Any, dpr: Any = 1) -> Optional[tuple[int, int]]:
    """The kiosk's window size (CSS px x devicePixelRatio). Returns the
    stored size, or None if the values were refused (nothing changes)."""
    global _report
    try:
        ratio = float(dpr)
    except (TypeError, ValueError):
        return None
    if isinstance(dpr, bool) or not 0.5 <= ratio <= 4.0:
        return None
    w, h = _dim(width), _dim(height)
    if w is None or h is None:
        return None
    size = valid_size(round(w * ratio), round(h * ratio))
    if size is None:
        return None
    with _lock:
        _report = {"width": size[0], "height": size[1], "at": time.time()}
    return size


def kiosk_report() -> Optional[dict]:
    with _lock:
        return dict(_report) if _report else None


def reset() -> None:
    """Forget the kiosk report and the cache (tests, BCM restart)."""
    global _report
    with _lock:
        _report = None
        _cache.update(at=None, value=None, key=None)
        _warned.clear()


def _boot_id() -> str:
    """This boot's id (/proc/sys/kernel/random/boot_id), '' if unknown."""
    try:
        with open(os.environ.get("BCM_BOOT_ID_FILE") or "/proc/sys/kernel/random/boot_id",
                  encoding="ascii") as fh:
            return fh.read(64).strip()
    except OSError:
        return ""


def _boot_time() -> Optional[float]:
    try:
        with open("/proc/uptime", encoding="ascii") as fh:
            return time.time() - float(fh.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def read_state_file(path: Optional[str] = None) -> Optional[dict]:
    """The xinitrc's ``MAIN_OUTPUT=…/MAIN_W=…/MAIN_H=…/SOURCE=…`` file, or
    None (missing, junk, written before this boot)."""
    path = path or os.environ.get("BCM_DISPLAY_STATE") or DEFAULT_STATE_FILE
    try:
        if os.path.getsize(path) > 4096:
            return None
        mtime = os.path.getmtime(path)
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() in ("MAIN_OUTPUT", "MAIN_W", "MAIN_H", "SOURCE", "PROFILE",
                                   "BOOT_ID"):
            values[key.strip()] = value.strip().strip('"').strip("'")
    # Written this boot? The BOOT_ID line (newer scripts) is immune to the
    # wall clock moving (bcm-timesync can shift it by hours after X start);
    # files without it fall back to comparing the mtime with the boot time.
    file_boot = values.get("BOOT_ID", "")
    this_boot = _boot_id() if file_boot else ""
    if file_boot and this_boot:
        if file_boot != this_boot:
            return None                    # left over from an earlier boot
    else:
        boot = _boot_time()
        if boot is not None and mtime < boot - 60:
            return None                    # left over from an earlier boot
    size = valid_size(values.get("MAIN_W"), values.get("MAIN_H"))
    if size is None:
        return None
    output = values.get("MAIN_OUTPUT", "")
    source = values.get("SOURCE", "")
    return {"width": size[0], "height": size[1],
            "output": output if _NAME_RE.fullmatch(output) else "",
            "mode_source": source if _NAME_RE.fullmatch(source) else ""}


def read_drm(cfg: Any = None, root: Optional[str] = None,
             main_output: str = "") -> Optional[dict]:
    """The preferred mode of the main connected connector in /sys/class/drm.

    ``main_output`` (xrandr name) wins when that connector is connected;
    otherwise the 6.86" small panel (``display.small`` size, 1280x480) is
    skipped and the first remaining connector (sorted by name) is used."""
    root = root or os.environ.get("BCM_DRM_ROOT") or DEFAULT_DRM_ROOT
    found: list[tuple[str, tuple[int, int]]] = []
    try:
        paths = sorted(glob.glob(os.path.join(root, "card*-*")))
    except Exception:
        return None
    for path in paths:
        name = os.path.basename(path).split("-", 1)[-1]
        try:
            with open(os.path.join(path, "status"), encoding="ascii", errors="replace") as fh:
                if fh.read(64).strip() != "connected":
                    continue
            with open(os.path.join(path, "modes"), encoding="ascii", errors="replace") as fh:
                first = fh.readline(64).strip()
        except OSError:
            continue
        m = _MODE_RE.match(first)
        size = valid_size(m.group(1), m.group(2)) if m else None
        if size is not None and _NAME_RE.fullmatch(name):
            found.append((name, size))
    if not found:
        return None
    wanted = drm_name(main_output) if main_output else ""
    for name, size in found:
        if wanted and name == wanted:
            return {"width": size[0], "height": size[1], "output": name}
    small = valid_size(_cfg_get(cfg, "display.small.width", 1280),
                       _cfg_get(cfg, "display.small.height", 480)) or (1280, 480)
    rest = [(n, s) for n, s in found if s != small] or found
    name, size = rest[0]
    return {"width": size[0], "height": size[1], "output": name,
            "ambiguous": len(rest) > 1}


def detect(cfg: Any = None) -> Optional[dict]:
    """The detected main screen ``{"width", "height", "source", ...}`` or
    None. Sources in order: kiosk report, xinitrc state file, DRM."""
    rep = kiosk_report()
    if rep:
        return {"width": rep["width"], "height": rep["height"], "source": "kiosk"}
    main_output = str(_cfg_get(cfg, MAIN_OUTPUT_KEY, "") or "")
    if not _NAME_RE.fullmatch(main_output):
        main_output = ""
    key = (main_output, os.environ.get("BCM_DISPLAY_STATE"), os.environ.get("BCM_DRM_ROOT"),
           _cfg_get(cfg, "display.small.width"), _cfg_get(cfg, "display.small.height"))
    now = time.monotonic()
    with _lock:
        if _cache["at"] is not None and _cache["key"] == key and 0 <= now - _cache["at"] < CACHE_S:
            value = _cache["value"]
            return dict(value) if value else None
    state = read_state_file()
    if state:
        value = {"width": state["width"], "height": state["height"], "source": "xinitrc",
                 "output": state["output"]}
    else:
        drm = read_drm(cfg, main_output=main_output)
        value = None
        if drm:
            value = {"width": drm["width"], "height": drm["height"], "source": "drm",
                     "output": drm["output"]}
    with _lock:
        _cache.update(at=now, value=value, key=key)
    return dict(value) if value else None


# ── resolution ─────────────────────────────────────────────────────────────


def profile_defaults(profile: Optional[str], size: tuple[int, int]) -> dict:
    """``{"ui_scale", "aa_fit", "aa_dpi"}`` for a profile name (or None =
    custom: the fit by aspect ratio — widescreen margins only for a panel
    clearly wider than the 16:9 AA frame)."""
    prof = PROFILES.get(profile or "")
    if prof is not None:
        return {"ui_scale": prof.ui_scale, "aa_fit": prof.aa_fit, "aa_dpi": prof.aa_dpi}
    w, h = size
    wide = h > 0 and w / h >= WIDE_ASPECT
    return {"ui_scale": CUSTOM_UI_SCALE, "aa_fit": "widescreen" if wide else "stretch",
            "aa_dpi": CUSTOM_AA_DPI}


def _explicit_wins_in_auto(explicit: tuple[int, int],
                           det_size: Optional[tuple[int, int]]) -> bool:
    """Under ``auto`` a width/height from an old config/local.yaml is only a
    hint. It wins when nothing is detected, or when it is NOT a profile's
    nominal size (1024x600 / 1540x720 — the profile reproduces those
    anyway) and the detected panel is of the same class. So the old
    "7\" workaround" (1024x600 in local.yaml) never keeps the 7\" profile
    on the 10.1\" panel after the swap."""
    if det_size is None:
        return True
    if explicit in {p.size for p in PROFILES.values()}:
        return False
    return classify(*explicit) == classify(*det_size)


_warned: set = set()


def _warn_ignored(explicit: tuple[int, int], det_size: Optional[tuple[int, int]]) -> None:
    key = (explicit, det_size)
    if key in _warned:
        return
    _warned.add(key)
    try:
        from src.core.logger import get_logger
        get_logger("display").warning(
            "display: width/height %dx%d in config ignored (profile auto, detected %s) "
            "— Ustawienia → Ekran → Przywróć domyślne removes it",
            explicit[0], explicit[1],
            f"{det_size[0]}x{det_size[1]}" if det_size else "nothing")
    except Exception:
        pass


def resolve(cfg: Any = None) -> dict:
    """Everything about the main screen, from one place.

    ``setting`` — display.profile as configured; ``profile`` — in effect
    ('7', '10' or 'custom'); ``width``/``height`` — the size everything is
    laid out for; ``source`` — where it came from (kiosk, xinitrc, drm,
    config, profile, default); ``detected`` — what the detection saw (or
    None); ``explicit`` — an explicit width/height is in the config;
    ``defaults`` — ui_scale / aa_fit / aa_dpi of the profile."""
    setting = profile_setting(cfg)
    explicit = explicit_size(cfg)
    detected = detect(cfg)
    det_size = (detected["width"], detected["height"]) if detected else None
    if setting in PROFILES:
        prof = PROFILES[setting]
        if det_size and classify(*det_size) == setting:
            size, source = det_size, detected["source"]
        else:
            size, source = prof.size, "profile"
        effective = setting
        defaults = profile_defaults(setting, size)
    else:
        if explicit and (setting == "custom" or
                         (setting == "auto" and _explicit_wins_in_auto(explicit, det_size))):
            size, source = explicit, "config"
        elif det_size:
            size, source = det_size, detected["source"]
        else:
            size, source = DEFAULT_SIZE, "default"
        cls = classify(*size)
        effective = "custom" if setting == "custom" else (cls or "custom")
        defaults = profile_defaults(cls, size)
    label = PROFILES[effective].label if effective in PROFILES else ""
    ignored = bool(explicit) and setting == "auto" and source != "config"
    if ignored:
        _warn_ignored(explicit, det_size)
    return {"setting": setting, "profile": effective, "width": size[0], "height": size[1],
            "source": source, "detected": detected, "explicit": explicit is not None,
            "explicit_size": list(explicit) if explicit else None,
            "explicit_ignored": ignored,
            "defaults": defaults, "label": label}


def panel_size(cfg: Any = None) -> tuple[int, int]:
    """(width, height) of the main screen in effect."""
    info = resolve(cfg)
    return info["width"], info["height"]


def default_for(cfg: Any, key: str) -> Any:
    """The profile default of 'ui_scale', 'aa_fit' or 'aa_dpi'."""
    return resolve(cfg)["defaults"][key]

