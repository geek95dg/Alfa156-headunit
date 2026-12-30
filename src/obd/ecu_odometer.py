"""Kilometres driven, from the odometer of the EDC15C7 (``obd.odometer``).

The number is a sawtooth. Recorded in the car on 2026-12-27, on the move and
with correct checksums: 262207.9 km, and 0.1 km later 262204.0. The part below
4 km starts over, but the rest of the number stays what it was, and catches up
only later (most likely with the next ignition). Counting just the rises loses
the road at every such step and counts it again once the number catches up.

:class:`EcuOdometer` therefore keeps its own position: of all the values that
the reading can stand for (itself plus a multiple of 4 km) it takes the one
nearest to where the car already was.
"""

from __future__ import annotations

from typing import Optional

#: The reading falls behind by this much at a time.
WRAP_KM = 4.0
#: A larger difference is not a journey: another ECU or a broken reading.
MAX_STEP_KM = 2000.0


class EcuOdometer:
    """Turns consecutive readings into the road between them."""

    def __init__(self) -> None:
        self._position: Optional[float] = None

    def step(self, reading: float) -> float:
        """km driven since the previous reading (0 for the first one)."""
        before = self._position
        if before is None or abs(reading - before) > MAX_STEP_KM:
            self._position = reading
            return 0.0
        behind = max(0, round((before - reading) / WRAP_KM))
        self._position = reading + behind * WRAP_KM
        return max(0.0, self._position - before)
