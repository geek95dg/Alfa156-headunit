"""Interface scale of the kiosk (``display.dashboard.ui_scale``).

The dashboard is sized in rem: the inline ``#bcm-adaptive-rem`` script in
``web/index.html`` sets the root font from the window size
(17 px * min(width / 1024, height / 600), clamped) and multiplies it by this
factor. Settings → Motyw → "Skala interfejsu" changes it live through
POST /api/config and it persists in config/local.yaml.

The value must already be known at the first paint: the kiosk's Chromium
profile (and with it localStorage) is wiped at every start, so the web viewer
writes it into ``<html data-ui-scale="…">`` when it serves index.html
(:func:`inject_into_html`). Only a validated float ever reaches the page.

The base config leaves the key out: then the main screen profile decides
(src/core/display_profile.py): 1.0 on the 7" 1024x600 (as before the
10.1" work), 1.1 on the 10.1" 1540x720 ("bigger buttons"). A value the owner
picks in Settings is saved to config/local.yaml and wins on any screen.
"""

from __future__ import annotations

import math
import re
from typing import Any

#: Range accepted from config/local.yaml and POST /api/config.
UI_SCALE_MIN = 0.8
UI_SCALE_MAX = 1.5
UI_SCALE_DEFAULT = 1.0
#: The steps offered in Settings (90 / 100 / 110 / 125 / 140 %).
UI_SCALE_PRESETS = (0.9, 1.0, 1.1, 1.25, 1.4)

CONFIG_KEY = "display.dashboard.ui_scale"

# The opening <html ...> tag of index.html (first one only).
_HTML_TAG_RE = re.compile(r"<html\b([^>]*)>", re.IGNORECASE)


def parse_ui_scale(value: Any) -> float | None:
    """``value`` as a scale (rounded to 0.01) if it is a finite number in
    [UI_SCALE_MIN, UI_SCALE_MAX], else None. ``bool`` is not a number here
    (True would be 1.0), and neither is text."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(number) or not UI_SCALE_MIN <= number <= UI_SCALE_MAX:
        return None
    return round(number, 2)


def profile_default(cfg: Any) -> float:
    """The main screen profile's scale (1.0 on 7", 1.1 on 10.1"). Never
    raises."""
    try:
        from src.core import display_profile
        parsed = parse_ui_scale(display_profile.default_for(cfg, "ui_scale"))
    except Exception:
        return UI_SCALE_DEFAULT
    return UI_SCALE_DEFAULT if parsed is None else parsed


def ui_scale_from_config(cfg: Any) -> float:
    """The configured scale; the screen profile's default for a missing /
    hand-edited bad value. Never raises."""
    if cfg is None:
        return UI_SCALE_DEFAULT
    try:
        value = cfg.get(CONFIG_KEY, None)
    except Exception:
        return UI_SCALE_DEFAULT
    parsed = parse_ui_scale(value)
    return profile_default(cfg) if parsed is None else parsed


def inject_into_html(html: str, scale: float) -> str:
    """``html`` with ``data-ui-scale="<scale>"`` on its <html> tag.

    ``scale`` is re-validated, so whatever the caller passes only a plain
    number like ``1.1`` can be written into the page. An existing
    ``data-ui-scale`` attribute is replaced, not duplicated.
    """
    parsed = parse_ui_scale(scale)
    if parsed is None:
        parsed = UI_SCALE_DEFAULT
    attr = f' data-ui-scale="{parsed:g}"'

    def _tag(match: re.Match) -> str:
        attrs = re.sub(r'\s+data-ui-scale="[^"]*"', "", match.group(1))
        return f"<html{attrs}{attr}>"

    return _HTML_TAG_RE.sub(_tag, html, count=1)
