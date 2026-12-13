"""Is the second button panel (the one with the volume knob) there?

The panel comes together with the 10.1" screen: a resistor ladder on the Pro
Micro's A6 (firmware ``FEATURE_PANEL``, ladder #2). On the 7" car it is not
connected yet, and then the panel-only hints in the UI ("Stuknij nazwę lub
wartość, by kręcić nią pokrętłem", screens/audio.js) only confuse — the knob
rows still work, the steering-wheel VOL+/VOL- move a focused slider.

``arduino.promicro.panel`` (config): ``auto`` (default) | ``true`` | ``false``.

``auto`` = present when BOTH:

* the Pro Micro reported ``FEAT: … PANEL …`` (answer to ``VER?``, which
  src/input/promicro_serial.py sends on every connect → bus topic
  ``promicro.features``). That only says the ladder is COMPILED IN — it is
  in the default firmware — not that a panel is wired: with A6 on its
  pull-up and nothing connected the board is simply silent;
* and either the main screen is the 10.1" one (src/core/display_profile.py:
  the panel ships with it) or a panel key was actually pressed since BCM
  started (``PANEL: VOL+`` … diagnostics → ``promicro.panel_seen``).

No Pro Micro, an old firmware without the FEAT line, or the 7" screen with
no panel key pressed → not present. Nothing here raises.
"""

from __future__ import annotations

from typing import Any, Optional

CONFIG_KEY = "arduino.promicro.panel"
SETTINGS = ("auto", "true", "false")

#: Bus topics published by src/input/promicro_serial.py.
TOPIC_FEATURES = "promicro.features"
TOPIC_PANEL_SEEN = "promicro.panel_seen"


def panel_setting(cfg: Any) -> str:
    """'auto', 'true' or 'false' (YAML booleans and their spellings)."""
    try:
        value = cfg.get(CONFIG_KEY, "auto") if cfg is not None else "auto"
    except Exception:
        value = "auto"
    if value is True:
        return "true"
    if value is False:
        return "false"
    name = str(value or "").strip().lower()
    if name in ("true", "yes", "on", "1", "tak"):
        return "true"
    if name in ("false", "no", "off", "0", "nie"):
        return "false"
    return "auto"


def _last(bus: Any, topic: str) -> Any:
    if bus is None:
        return None
    try:
        last = bus.get_last(topic)
    except Exception:
        return None
    return last[0] if last else None


def features(bus: Any) -> Optional[list]:
    """The Pro Micro feature list (``["SWC", "PANEL", …]``) or None when the
    board never answered."""
    value = _last(bus, TOPIC_FEATURES)
    if not isinstance(value, (list, tuple)):
        return None
    return [str(f) for f in value if isinstance(f, str)]


def state(cfg: Any, bus: Any, display_profile: Optional[str] = None) -> dict:
    """``{"present": bool, "setting", "reason", "features"}``.

    ``display_profile`` is the main screen profile in effect ('7', '10',
    'custom'; src/core/display_profile.resolve)."""
    setting = panel_setting(cfg)
    feats = features(bus)
    if setting == "true":
        return {"present": True, "setting": setting, "reason": "config", "features": feats}
    if setting == "false":
        return {"present": False, "setting": setting, "reason": "config", "features": feats}
    if feats is None:
        return {"present": False, "setting": setting, "reason": "no_promicro", "features": None}
    if "PANEL" not in feats:
        return {"present": False, "setting": setting, "reason": "no_feature", "features": feats}
    if _last(bus, TOPIC_PANEL_SEEN) is True:
        return {"present": True, "setting": setting, "reason": "pressed", "features": feats}
    if display_profile == "10":
        return {"present": True, "setting": setting, "reason": "screen_10", "features": feats}
    return {"present": False, "setting": setting, "reason": "not_seen", "features": feats}
