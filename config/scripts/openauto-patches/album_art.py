#!/usr/bin/env python3
"""BCM patch for openDsh autoapp: hand the AA album art to BCM.

Android Auto sends the cover of the playing track inside
MediaInfoChannelMetadataData (``optional bytes album_art = 4``); stock
autoapp only logs the track name. This patch makes
``MediaStatusService::onMetadataUpdate`` write the cover to the file named
by the environment variable ``BCM_AA_ART_PATH`` (set by BCM,
src/multimedia/openauto.py) and log one line BCM reacts to:

    [MediaStatusService] BCM album art: <n> bytes
    [MediaStatusService] BCM album art: cleared

* written to ``<path>.tmp`` and renamed: BCM never reads half a picture;
* a metadata update without art for ANOTHER track removes the file (no
  stale cover under the next song); one for the same track keeps it (apps
  send the art in a later update);
* at most 4 MiB; without the variable autoapp behaves as upstream.

Usage (install-openauto.sh):  python3 album_art.py <openauto source dir>
Idempotent (marker ``BCM_AA_ART_PATH``); exits non-zero when upstream
changed and the anchors are gone, so the build never goes on half-patched.
"""

import sys
from pathlib import Path

MARKER = "BCM_AA_ART_PATH"
REL = Path("openauto/Service/MediaStatusService.cpp")

INCLUDE_ANCHOR = '#include "openauto/Service/MediaStatusService.hpp"\n'
INCLUDES = "#include <cstdio>\n#include <cstdlib>\n#include <fstream>\n#include <string>\n"

# The call that forwards metadata; the BCM block goes right before it,
# inside onMetadataUpdate (the only function that touches ``metadata``).
CALL_ANCHOR = "        aa_interface_->mediaMetadataUpdate(metadata);\n"
IF_ANCHOR = "    if(aa_interface_ != NULL)\n    {\n" + CALL_ANCHOR

BLOCK = r'''    /* BCM_AA_ART_PATH: album art for the BCM dashboard (config/scripts/openauto-patches/album_art.py) */
    {
        static std::string bcmArtTrack;
        const char* bcmArtPath = std::getenv("BCM_AA_ART_PATH");
        if(bcmArtPath != nullptr && *bcmArtPath != '\0')
        {
            const std::string path(bcmArtPath);
            const std::string tmp = path + ".tmp";
            if(metadata.has_album_art() && !metadata.album_art().empty()
               && metadata.album_art().size() <= 4u * 1024u * 1024u)
            {
                bool ok = false;
                {
                    std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
                    out.write(metadata.album_art().data(),
                              static_cast<std::streamsize>(metadata.album_art().size()));
                    out.close();
                    ok = static_cast<bool>(out);
                }
                if(ok && std::rename(tmp.c_str(), path.c_str()) == 0)
                {
                    bcmArtTrack = metadata.track_name();
                    OPENAUTO_LOG(info) << "[MediaStatusService] BCM album art: "
                                       << metadata.album_art().size() << " bytes";
                }
                else
                {
                    std::remove(tmp.c_str());
                }
            }
            else if(metadata.track_name() != bcmArtTrack)
            {
                bcmArtTrack.clear();
                if(std::remove(path.c_str()) == 0)
                {
                    OPENAUTO_LOG(info) << "[MediaStatusService] BCM album art: cleared";
                }
            }
        }
    }
'''


def patch_text(text: str) -> str:
    """The patched source; raises ValueError when an anchor is missing."""
    if MARKER in text:
        return text
    if text.count(INCLUDE_ANCHOR) != 1:
        raise ValueError("include anchor not found exactly once")
    start = text.find("MediaStatusService::onMetadataUpdate(")
    if start < 0:
        raise ValueError("onMetadataUpdate not found")
    pos = text.find(IF_ANCHOR, start)
    nxt = text.find("MediaStatusService::onPlaybackUpdate(", start)
    if pos < 0 or (0 <= nxt < pos):
        raise ValueError("mediaMetadataUpdate call not found in onMetadataUpdate")
    text = text[:pos] + BLOCK + text[pos:]
    return text.replace(INCLUDE_ANCHOR, INCLUDE_ANCHOR + INCLUDES, 1)


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("usage: album_art.py <openauto source dir>", file=sys.stderr)
        return 2
    path = Path(argv[1]) / REL
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"album_art: cannot read {path}: {e}", file=sys.stderr)
        return 1
    if MARKER in text:
        print(f"album_art: already applied ({path})")
        return 0
    try:
        new = patch_text(text)
    except ValueError as e:
        print(f"album_art: upstream changed, patch NOT applied ({path}): {e}", file=sys.stderr)
        return 1
    path.write_text(new, encoding="utf-8")
    print(f"album_art: applied ({path})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
