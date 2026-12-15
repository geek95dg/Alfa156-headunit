"""Order of the A-screens on the kiosk (``display.screen_order``).

The swipe / pull-down cycle and the bottom NavBar walk the A-screens in this
order. The screens keep their internal ids (``a1`` .. ``a8``) whatever the
order is: the APIs, the saved "last screen", the call auto-navigation
(``a8`` = phone) and the docs all name screens by id. Only the "An:" prefix
of a screen title on the kiosk follows the position (app.js
``screenTitle``), so the phone shows as "A3: TELEFON" when it is third.

Default: the phone right after Android Auto — the owner found it wrong that
the phone was the LAST screen of the swipe cycle (it used to follow the id
order, a1..a8, while the NavBar already had it next to AA).

The value comes from config/bcm_config.yaml or config/local.yaml and is sent
to the kiosk through GET /api/config. :func:`normalize` never raises: unknown
ids, duplicates and non-strings are dropped and every missing id is appended
in the default order, so a typo can never hide a screen.
"""

from __future__ import annotations

from typing import Any

CONFIG_KEY = "display.screen_order"

#: Every A-screen id the kiosk has (web/js/app.js NAV_SCREENS).
SCREEN_IDS = ("a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8")

#: a1 main, a2 Android Auto, a8 phone, a3 trip, a4 weather, a5 service,
#: a6 DVR, a7 performance.
DEFAULT_ORDER = ("a1", "a2", "a8", "a3", "a4", "a5", "a6", "a7")

# A list longer than this is not a screen order (and is not walked).
_MAX_ITEMS = 64


def normalize(value: Any) -> list[str]:
    """``value`` (a list from the config) as a full screen order: the known
    ids in the given order (first occurrence wins), then the missing ones in
    :data:`DEFAULT_ORDER`. Anything that is not a list/tuple gives the
    default order."""
    order: list[str] = []
    if isinstance(value, (list, tuple)):
        for item in value[:_MAX_ITEMS]:
            if isinstance(item, str):
                sid = item.strip().lower()
                if sid in SCREEN_IDS and sid not in order:
                    order.append(sid)
    for sid in DEFAULT_ORDER:
        if sid not in order:
            order.append(sid)
    return order


def screen_order_from_config(cfg: Any) -> list[str]:
    """The screen order in effect for ``cfg`` (None = the default). Never
    raises: a broken config gives the default order."""
    if cfg is None:
        return list(DEFAULT_ORDER)
    try:
        return normalize(cfg.get(CONFIG_KEY))
    except Exception:
        return list(DEFAULT_ORDER)
