#!/usr/bin/env python3
"""Which words of the offline commands the installed speech model lacks.

    python3 tools/voice_vocabulary.py [libvosk.so] [model directory]

Run after adding a phrase to src/assistant/phrases.py. A word listed here
needs a spelling in SPELLINGS made of words the model does know.
"""

import ctypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.assistant import phrases  # noqa: E402
from src.assistant.listener import DEFAULT_LIBRARY, DEFAULT_MODEL  # noqa: E402
from src.assistant.worker import Vosk  # noqa: E402


def main() -> int:
    library, model = (sys.argv[1:] + [DEFAULT_LIBRARY, DEFAULT_MODEL][len(sys.argv) - 1:])[:2]
    vosk = Vosk(library, model)
    find = vosk.lib.vosk_model_find_word
    find.argtypes, find.restype = [ctypes.c_void_p, ctypes.c_char_p], ctypes.c_int
    words = {w for p in phrases.grammar() for w in p.split()} - {"[unk]"}
    missing = sorted(w for w in words if find(vosk.model, w.encode()) < 0)
    print("Missing: " + ", ".join(missing) if missing else f"All {len(words)} words are known.")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
