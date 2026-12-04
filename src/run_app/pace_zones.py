"""The pace zones from a result, with the Daniels VDOT method.

Daniels VDOT (Daniels & Gilbert 1979; Daniels' Running Formula). The VDOT of a result is the
oxygen cost of its speed, divided by the share of the maximum that a runner can hold for its
time. Each zone is a range of shares of the VDOT, turned back into a pace.
"""

import math
from collections.abc import Iterable

from run_app.models import PaceZone, PaceZoneName, PaceZones, Result

METHOD = "Daniels VDOT"
MIN_DISTANCE_M = 1500
MAX_DISTANCE_M = 42_195

ZONE_FRACTIONS: dict[PaceZoneName, tuple[float, float]] = {
    PaceZoneName.EASY: (0.59, 0.74),
    PaceZoneName.THRESHOLD: (0.83, 0.88),
    PaceZoneName.INTERVAL: (0.95, 1.00),
    PaceZoneName.REPETITION: (1.05, 1.10),
}
"""The share of the VDOT at the slow and the fast end of each zone, easy first."""

_A = 0.000104
_B = 0.182258
_C = -4.60


def vo2(speed_m_per_min: float) -> float:
    """The oxygen cost in ml/kg/min of running at a speed in meters per minute."""
    return _C + _B * speed_m_per_min + _A * speed_m_per_min**2


def fraction_of_max(minutes: float) -> float:
    """The share of the maximum oxygen uptake that a runner can hold for `minutes`."""
    return (
        0.8 + 0.1894393 * math.exp(-0.012778 * minutes) + 0.2989558 * math.exp(-0.1932605 * minutes)
    )


def vdot(distance_m: float, duration_s: float) -> float:
    minutes = duration_s / 60
    return vo2(distance_m / minutes) / fraction_of_max(minutes)


def speed_at(vo2_value: float) -> float:
    """The speed in meters per minute at which running costs `vo2_value`: `vo2` inverted."""
    return (-_B + math.sqrt(_B**2 + 4 * _A * (vo2_value - _C))) / (2 * _A)


def _pace_s_per_km(vo2_value: float) -> float:
    return 60_000 / speed_at(vo2_value)


def pace_zones(result: Result) -> PaceZones:
    value = vdot(result.distance_m, result.duration_s)
    zones = tuple(
        PaceZone(name, _pace_s_per_km(slow * value), _pace_s_per_km(fast * value))
        for name, (slow, fast) in ZONE_FRACTIONS.items()
    )
    return PaceZones(result, value, zones)


def latest(results: Iterable[Result]) -> Result | None:
    """The result with the latest date. Pass results oldest-logged first: a tie goes to the last."""
    found: Result | None = None
    for result in results:
        if found is None or result.run_on >= found.run_on:
            found = result
    return found
