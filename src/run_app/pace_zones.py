"""The pace zones from a result, with the Daniels VDOT method.

Daniels VDOT (Daniels & Gilbert 1979; Daniels' Running Formula). The VDOT of a result is the
oxygen cost of its speed, divided by the share of the maximum that a runner can hold for its
time. Each zone is a range of shares of the VDOT, turned back into a pace.

The predicted range of an event uses the Daniels VDOT equivalent time: the time at which a run of
the event distance has the same VDOT as the result. The equivalent time assumes endurance for the
distance, so a longest run that is short for the distance makes the prediction slower.
"""

import math
from collections.abc import Iterable

from run_app.models import BaselineValues, PaceZone, PaceZoneName, PaceZones, Prediction, Result

METHOD = "Daniels VDOT"
PREDICTION_METHOD = "Daniels VDOT equivalent time"
MIN_DISTANCE_M = 1500
MAX_DISTANCE_M = 42_195

RANGE_SPREAD = 0.02
"""The range is the centre time ±2%: course, weather and form on the day move a race this much."""
MAX_SLOWDOWN = 0.08
"""The most that a short longest run slows the prediction: 8% with no long run at all."""
LONG_RUN_SHARE = 0.75
"""A longest run of this share of the event distance gives no slowdown."""
LONG_RUN_CAP_M = 32_000
"""A longest run of this distance gives no slowdown at any event distance."""

_MIN_TIME_S = 60.0
_MAX_TIME_S = 12 * 3600.0
_TIME_TOLERANCE_S = 0.01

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


def pace_zones(result: Result, value: float | None = None) -> PaceZones:
    """The pace zones at `value`, the VDOT of `result` by default. A fitness trend step moves
    the VDOT from the result's."""
    if value is None:
        value = vdot(result.distance_m, result.duration_s)
    zones = tuple(
        PaceZone(name, _pace_s_per_km(slow * value), _pace_s_per_km(fast * value))
        for name, (slow, fast) in ZONE_FRACTIONS.items()
    )
    return PaceZones(result, value, zones)


def equivalent_time(vdot_value: float, distance_m: float) -> float:
    """The time in seconds of a run of `distance_m` at `vdot_value`: `vdot` inverted for the time.

    It has no closed form. The VDOT falls as the time grows, so a bisection finds it.
    """
    fast, slow = _MIN_TIME_S, _MAX_TIME_S
    while slow - fast >= _TIME_TOLERANCE_S:
        middle = (fast + slow) / 2
        if vdot(distance_m, middle) > vdot_value:
            fast = middle
        else:
            slow = middle
    return (fast + slow) / 2


def predict(
    result: Result, baseline: BaselineValues, distance_m: float, value: float | None = None
) -> Prediction:
    """The predicted range for an event of `distance_m` from a result and the baseline, at
    `value`, the VDOT of the result by default."""
    if value is None:
        value = vdot(result.distance_m, result.duration_s)
    time_s = equivalent_time(value, distance_m)
    need_m = min(LONG_RUN_SHARE * distance_m, LONG_RUN_CAP_M)
    shortfall = max(0.0, 1 - baseline.longest_run_m / need_m)
    centre_s = time_s * (1 + MAX_SLOWDOWN * shortfall)
    fast_s = round(centre_s * (1 - RANGE_SPREAD))
    slow_s = round(centre_s * (1 + RANGE_SPREAD))
    return Prediction(
        distance_m,
        centre_s,
        fast_s,
        slow_s,
        _in_range_goal(fast_s, slow_s),
        result,
        baseline.longest_run_m,
    )


def _in_range_goal(fast_s: int, slow_s: int) -> int:
    """A round goal in the range: the fast end up to the minute, else up to the next 10 s."""
    goal_s = math.ceil(fast_s / 60) * 60
    return goal_s if goal_s <= slow_s else math.ceil(fast_s / 10) * 10


def latest(results: Iterable[Result]) -> Result | None:
    """The result with the latest date. Pass results oldest-logged first: a tie goes to the last."""
    found: Result | None = None
    for result in results:
        if found is None or result.run_on >= found.run_on:
            found = result
    return found
