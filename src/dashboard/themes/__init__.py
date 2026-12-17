"""Dashboard themes — switchable UI styles.

v7.1: Heritage, Modern, Autodelta card-based themes.
v8.0: Removed legacy gauge-based themes (ClassicAlfa, ModernDark, OEMDigital).
"""

from .theme_base import ThemeBase
from .heritage import HeritageTheme
from .modern import ModernTheme
from .autodelta import AutodeltaTheme

THEMES = {
    "heritage": HeritageTheme,
    "modern": ModernTheme,
    "autodelta": AutodeltaTheme,
}

# Skins (web dashboard only): new screen layouts on top of a base palette.
# The pygame renderer and every screen without its own layout for a skin
# use the base theme (web/js/app.js SKIN_BASE is the same table).
SKIN_BASE = {
    "cannocchiale": "heritage",
    "studio": "modern",
    "corsa": "autodelta",
}


def base_theme(name: str) -> str:
    """The base palette of a theme or skin name ("heritage" for anything unknown)."""
    if name in THEMES:
        return name
    return SKIN_BASE.get(name, "heritage")


# Instantiated theme list for settings screen iteration
ALL_THEMES = [cls() for cls in THEMES.values()]

__all__ = [
    "ThemeBase",
    "HeritageTheme", "ModernTheme", "AutodeltaTheme",
    "THEMES", "ALL_THEMES", "SKIN_BASE", "base_theme",
]
