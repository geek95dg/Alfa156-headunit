"""One recording session of the MES overlay: cable, clicks and MES values.

The overlay (tools/mes_overlay.py, Windows) writes everything to one text
file, a JSON object per line. The same file read later, on the BCM or
anywhere else, gives the same report, so nothing depends on the laptop.

Lines, all with ``t`` (epoch seconds):
    {"typ": "kabel", "dev": "1.5", "rx": true, "hex": "82 01 ..."}
    {"typ": "wartosc", "param": "Temperatura silnika", "tekst": "85", "skad": "okno"}
    {"typ": "klik", "tekst": "..."}      a click inside the MES window
    {"typ": "wybor", "param": "..."}     the parameter chosen in the overlay
"""

import json
import threading
from pathlib import Path
from typing import Any

from src.obd import pid_match
from src.obd.frames import GAP_S, SID_NAMES, PassiveDecoder, decode_capture
from src.obd.mes_screen import NAMES
from src.obd.usb_capture import Chunk

LIVE_S = 4.0            # a request older than this is not "asked now"
MAX_POINTS = 600        # per parameter, thinned out evenly


class Recorder:
    """Writes the session and keeps what the window needs to show.

    Called from several threads (cable, screen, clicks, window).
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._file = open(path, "a", encoding="utf-8")
        self.points: dict[str, list[tuple[float, str]]] = {}
        # A cable without echo shows MES's requests only on the sending side
        self._decoders: dict[tuple[str, bool], PassiveDecoder] = {}

    def _write(self, when: float, kind: str, **fields: Any) -> None:
        if not self._file.closed:
            self._file.write(json.dumps({"t": round(when, 3), "typ": kind, **fields},
                                        ensure_ascii=False) + "\n")
            self._file.flush()

    def cable(self, dev: str, chunk: Chunk) -> None:
        with self._lock:
            self._write(chunk.time, "kabel", dev=dev, rx=chunk.incoming, hex=chunk.data.hex(" "))
            for both in (False, True):
                if not (chunk.incoming or both):
                    continue
                decoder = self._decoders.get((dev, both))
                if decoder is None:
                    decoder = self._decoders[dev, both] = PassiveDecoder()
                    decoder.samples = {}
                if chunk.time - decoder.now > GAP_S:
                    decoder.idle()
                decoder.now = chunk.time
                decoder.feed(chunk.data)

    def value(self, when: float, name: str, text: str, source: str) -> None:
        with self._lock:
            self._write(when, "wartosc", param=name, tekst=text, skad=source)
            self.points.setdefault(name, []).append((when, text))

    def forget(self, when: float, name: str) -> None:
        """Drop the values of one parameter (typed wrongly)."""
        with self._lock:
            self._write(when, "kasuj", param=name)
            self.points.pop(name, None)

    def note(self, when: float, kind: str, **fields: Any) -> None:
        with self._lock:
            self._write(when, kind, **fields)

    def samples(self) -> pid_match.Samples:
        with self._lock:
            return {k: list(v) for k, v in _best(self._decoders.values()).items()}

    def asked_now(self, now: float) -> list[tuple[bytes, bytes]]:
        """(request, newest answer) of what MES is reading at the moment."""
        return [(request, answers[-1][1]) for request, answers in sorted(self.samples().items())
                if now - answers[-1][0] <= LIVE_S and request[0] in (0x21, 0x22, 0x23)]

    def find(self, name: str) -> pid_match.Found:
        with self._lock:
            points = _thin(self.points.get(name, []))
        return pid_match.match_points(self.samples(), name, points)

    def close(self) -> None:
        with self._lock:
            self._file.close()


def _thin(points: list) -> list:
    if len(points) <= MAX_POINTS:
        return list(points)
    return [points[i * len(points) // MAX_POINTS] for i in range(MAX_POINTS)]


def _best(decoders) -> pid_match.Samples:
    """The decoder that made sense of the most answers."""
    return max((d.samples for d in decoders),
               key=lambda s: sum(map(len, s.values())), default={})


class Session:
    """A session file read back."""

    def __init__(self, path: str) -> None:
        self.points: dict[str, list[tuple[float, str]]] = {}
        self.clicks: list[tuple[float, str]] = []
        chunks: dict[str, list[Chunk]] = {}
        self.damaged = 0
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    self._take(json.loads(line), chunks)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.damaged += 1       # e.g. the last line after a flat battery
        decoders = []
        for heard in chunks.values():
            decoders.append(decode_capture([c for c in heard if c.incoming])[0])
            decoders.append(decode_capture(heard)[0])
        self.samples = _best(decoders)

    def _take(self, event: dict, chunks: dict[str, list[Chunk]]) -> None:
        when, kind = float(event["t"]), event["typ"]
        if kind == "kabel":
            chunks.setdefault(event["dev"], []).append(
                Chunk(when, event["rx"] is True, bytes.fromhex(event["hex"])))
        elif kind == "wartosc":
            self.points.setdefault(event["param"], []).append((when, str(event["tekst"])))
        elif kind == "kasuj":
            self.points.pop(event["param"], None)
        elif kind == "klik":
            self.clicks.append((when, str(event["tekst"])))


def _order(name: str) -> tuple[int, str]:
    return (NAMES.index(name) if name in NAMES else len(NAMES), name)


def _states(samples: pid_match.Samples, request: bytes,
            points: list[tuple[float, str]]) -> str:
    """'ZAŁ' = 01, 'WYŁ' = 00: the newest answer at each text."""
    seen: dict[str, str] = {}
    for when, text in points:
        older = [v for t, v in samples[request] if t <= when]
        if older:
            seen[text] = older[-1].hex(" ")
    return ", ".join(f"„{text}” = {raw}" for text, raw in list(seen.items())[:8])


def report(samples: pid_match.Samples,
           points: dict[str, list[tuple[float, str]]]) -> tuple[list[str], list[str]]:
    """→ (report lines, obd.pids lines for config/local.yaml)."""
    lines, yaml, missing = [f"PARAMETRY ({len(points)})"], [], []
    for name in sorted(points, key=_order):
        found = pid_match.match_points(samples, name, _thin(points[name]))
        if found.match:
            lines.append(f"  {'PEWNE   ' if found.sure else 'SPRAWDŹ '} {name} | "
                         f"{pid_match.describe(found.match)} | wartości: {len(points[name])}"
                         + (f" | {found.note}" if found.note else ""))
            yaml += filter(None, [pid_match.yaml_line(found.match, found.sure)])
        elif len(found.requests) == 1:
            lines.append(f"  SAMO PYTANIE {name} | {found.requests[0].hex(' ')} | {found.note}"
                         f" | {_states(samples, found.requests[0], points[name])}")
        else:
            missing.append(f"  BRAK {name}: {found.note}" + (
                f" (pytań naraz: {len(found.requests)}, zaznacz w MES tylko ten parametr)"
                if len(found.requests) > 1 else ""))
    lines += missing
    others = sorted(k for k in samples if k[0] not in (0x21, 0x22, 0x23, 0x3E))
    if others:
        lines += ["", "INNE POLECENIA MES (testy, błędy, sesja), tylko do wglądu:"]
        lines += [f"  {k.hex(' ')} | {SID_NAMES.get(k[0], 'nieznane')}"
                  f" | odpowiedź: {samples[k][-1][1].hex(' ') or 'pusta'}" for k in others]
    asked = sorted(k for k in samples if k[0] in (0x21, 0x22, 0x23))
    lines += ["", "WSZYSTKIE ODCZYTY (zapytanie | ile razy | ostatnia odpowiedź):"]
    lines += [f"  {k.hex(' ')} | {len(samples[k])} | {samples[k][-1][1].hex(' ')}" for k in asked]
    return lines, yaml


def report_text(samples: pid_match.Samples,
                points: dict[str, list[tuple[float, str]]]) -> str:
    lines, yaml = report(samples, points)
    if yaml:
        lines += ["", "Do config/local.yaml, do istniejącego bloku obd: (wiersze z # sprawdź i odkomentuj):",
                  "  pids:", *(y[2:] for y in yaml)]
    return "\n".join(lines) + "\n"
