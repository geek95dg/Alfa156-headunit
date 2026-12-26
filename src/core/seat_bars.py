"""Side bars with the seat controls (heating / ventilation) on the kiosk.

The 10.1" panel is much wider than Android Auto's 16:9 picture (1520x720
against 1280x720), so the spare width becomes two permanent bars: the left
one for the left seat, the right one for the right seat. Their width is
derived from the panel so that what is left between them is exactly 16:9 —
the AA frame is then shown 1:1, without margins or scaling. The 7" panel has
no spare width: there the bars slide in over the picture together with the
NavBar (swipe up from the bottom edge) and take nothing.

``display.seat_bars``: ``auto`` (default: the above), ``fixed`` or ``slide``.
Without modules.seat_climate there are no bars and nothing changes.

One place for both sides: the kiosk (web_viewer → ``seat_bars`` in the data
push, <html data-seat-bars>) and the AA geometry (openauto._aa_panel_size).
"""

from __future__ import annotations

import re
from typing import Any

from src.core import display_profile, modules_catalog

CONFIG_KEY = "display.seat_bars"
SETTINGS = ("auto", "fixed", "slide")
#: Bar width: a comfortable touch target .. no wider than useful (px).
MIN_WIDTH = 88
MAX_WIDTH = 140
#: Overlay bars take no space, so they can be comfortable on any panel.
SLIDE_WIDTH = 104

_OFF = {"mode": "off", "width": 0}
_HTML_TAG_RE = re.compile(r"<html([^>]*)>", re.IGNORECASE)


def setting(cfg: Any) -> str:
    """``display.seat_bars``, whitelisted; anything unknown is ``auto``."""
    value = cfg.get(CONFIG_KEY, "auto") if cfg is not None else "auto"
    return value if isinstance(value, str) and value in SETTINGS else "auto"


def fixed_width(panel_w: int, panel_h: int) -> int:
    """Width of one bar that leaves a 16:9 area between the two, clamped."""
    spare = (panel_w - round(panel_h * 16 / 9)) // 2
    return max(MIN_WIDTH, min(MAX_WIDTH, spare))


def layout(cfg: Any, running: bool = False) -> dict:
    """``{"mode": off|fixed|slide, "width": px of one bar}``. Never raises.
    ``running``: the module is alive, so the bars stay even when its toggle
    was just switched off (that needs a restart; the seat may be warm)."""
    try:
        if cfg is None or not (running or modules_catalog.is_enabled(cfg, "seat_climate")):
            return dict(_OFF)
        w, h = display_profile.panel_size(cfg)
        mode = setting(cfg)
        if mode == "auto":
            mode = "fixed" if w / h >= display_profile.WIDE_ASPECT else "slide"
        return {"mode": mode, "width": fixed_width(w, h) if mode == "fixed" else SLIDE_WIDTH}
    except Exception:
        return dict(_OFF)


def content_size(cfg: Any, width: int, height: int) -> tuple[int, int]:
    """The panel area left for the screens (and AA) between fixed bars."""
    bars = layout(cfg)
    if bars["mode"] != "fixed":
        return width, height
    return width - 2 * bars["width"], height


def inject_into_html(html: str, bars: dict) -> str:
    """``data-seat-bars`` / ``-w`` on <html>, so the first paint is already
    laid out between the bars. Only a known mode and an int are written."""
    mode = bars.get("mode")
    if mode not in ("fixed", "slide"):
        return html
    attrs = f' data-seat-bars="{mode}" data-seat-bars-w="{int(bars["width"])}"'
    return _HTML_TAG_RE.sub(lambda m: f"<html{m.group(1)}{attrs}>", html, count=1)
