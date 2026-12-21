#!/usr/bin/env python3
"""BCM patch for openDsh autoapp: hand Android Auto turn-by-turn to BCM.

Android Auto sends the head unit its own navigation channel (the one OEM
instrument clusters use): NavigationStatus (active / inactive / rerouting),
NavigationTurnEvent (street name, maneuver type and side, roundabout exit
number and angle) and NavigationDistanceEvent (metres and seconds to the
maneuver). Stock autoapp receives all three in
``openauto/Service/NavigationStatusService.cpp`` and only logs them in a
human format that cannot be parsed safely (the street name is free text).

This patch adds one machine-readable line per event, which BCM reads from
autoapp's stdout (src/multimedia/aa_nav.py):

    [NavigationStatusService] BCM nav status: 1
    [NavigationStatusService] BCM nav turn: {"street":"...","type":4,"dir":2,"exit":0,"angle":0}
    [NavigationStatusService] BCM nav distance: {"m":350,"s":40,"unit":1,"shown":350000}

* numbers are the raw aasdk enum values (ManeuverType, ManeuverDirection,
  NavigationStatus, DistanceUnit) — BCM maps them, autoapp stays dumb;
* the street name is JSON-escaped (quote, backslash, control characters)
  and capped at 200 bytes, so a hostile or broken name can never break the
  line or inject another one;
* nothing else changes: the events still go to aa_interface_ as upstream.

Usage (install-openauto.sh):  python3 nav_events.py <openauto source dir>
Idempotent (marker ``BCM_AA_NAV``); exits non-zero when upstream changed and
an anchor is gone, so the build never goes on half-patched.
"""

import sys
from pathlib import Path

MARKER = "BCM_AA_NAV"
REL = Path("openauto/Service/NavigationStatusService.cpp")

INCLUDE_ANCHOR = '#include "openauto/Service/IAndroidAutoInterface.hpp"\n'

HELPER = r'''#include <cstdio>
#include <string>

namespace
{
/* BCM_AA_NAV: turn-by-turn for BCM (config/scripts/openauto-patches/nav_events.py).
 * JSON string body of a street name: quote, backslash and control
 * characters escaped, at most 200 bytes (a name, not a payload). */
std::string bcmNavJson(const std::string& text)
{
    std::string out;
    out.reserve(text.size() + 8);
    std::size_t count = 0;
    for(const char ch : text)
    {
        if(++count > 200)
        {
            break;
        }
        const unsigned char c = static_cast<unsigned char>(ch);
        if(c == '"' || c == '\\')
        {
            out += '\\';
            out += ch;
        }
        else if(c < 0x20 || c == 0x7f)
        {
            char buf[8];
            std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned int>(c));
            out += buf;
        }
        else
        {
            out += ch;
        }
    }
    return out;
}
}
'''

# (function signature that opens the body, upstream forward call, BCM line)
SITES = (
    ("NavigationStatusService::onStatusUpdate(",
     "        aa_interface_->navigationStatusUpdate(navStatus);\n",
     '    OPENAUTO_LOG(info) << "[NavigationStatusService] BCM nav status: "\n'
     '                       << static_cast<int>(navStatus.status());\n'),
    ("NavigationStatusService::onTurnEvent(",
     "        aa_interface_->navigationTurnEvent(turnEvent);\n",
     '    OPENAUTO_LOG(info) << "[NavigationStatusService] BCM nav turn: {\\"street\\":\\""\n'
     '                       << bcmNavJson(turnEvent.street_name())\n'
     '                       << "\\",\\"type\\":" << static_cast<int>(turnEvent.maneuvertype())\n'
     '                       << ",\\"dir\\":" << static_cast<int>(turnEvent.maneuverdirection())\n'
     '                       << ",\\"exit\\":" << turnEvent.roundaboutexitnumber()\n'
     '                       << ",\\"angle\\":" << turnEvent.roundaboutexitangle() << "}";\n'),
    ("NavigationStatusService::onDistanceEvent(",
     "        aa_interface_->navigationDistanceEvent(distanceEvent);\n",
     '    OPENAUTO_LOG(info) << "[NavigationStatusService] BCM nav distance: {\\"m\\":"\n'
     '                       << distanceEvent.meters()\n'
     '                       << ",\\"s\\":" << distanceEvent.timetostepseconds()\n'
     '                       << ",\\"unit\\":" << static_cast<int>(distanceEvent.distanceunit())\n'
     '                       << ",\\"shown\\":" << distanceEvent.distancetostepmillis() << "}";\n'),
)


def patch_text(text: str) -> str:
    """The patched source; raises ValueError when an anchor is missing."""
    if MARKER in text:
        return text
    if text.count(INCLUDE_ANCHOR) != 1:
        raise ValueError("include anchor not found exactly once")
    for signature, call, line in SITES:
        start = text.find(signature)
        if start < 0:
            raise ValueError(f"{signature} not found")
        guard = "    if(aa_interface_ != NULL)\n    {\n" + call
        pos = text.find(guard, start)
        # The forward call must belong to THIS function, not a later one.
        nxt = text.find("NavigationStatusService::", start + len(signature))
        if pos < 0 or (0 <= nxt < pos):
            raise ValueError(f"forward call not found in {signature}")
        text = text[:pos] + line + text[pos:]
    return text.replace(INCLUDE_ANCHOR, INCLUDE_ANCHOR + HELPER, 1)


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("usage: nav_events.py <openauto source dir>", file=sys.stderr)
        return 2
    path = Path(argv[1]) / REL
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"nav_events: cannot read {path}: {e}", file=sys.stderr)
        return 1
    if MARKER in text:
        print(f"nav_events: already applied ({path})")
        return 0
    try:
        new = patch_text(text)
    except ValueError as e:
        print(f"nav_events: upstream changed, patch NOT applied ({path}): {e}", file=sys.stderr)
        return 1
    path.write_text(new, encoding="utf-8")
    print(f"nav_events: applied ({path})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
