from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from run_app.managers.splits import interpolate
from run_app.models import LatLon, PaceBand, Route, RoutePoint, Sample
from run_app.units import METERS_PER_MILE

PACE_WINDOW_M = 100.0
"""Pace at a point is the time over this distance around it, so GPS noise does not show."""
POINT_SPACING_M = 10.0
MAX_POINTS = 2000
THUMBNAIL_POINTS = 48
EVEN_PACE_S_PER_M = 5 / METERS_PER_MILE
"""Bounds closer than 5 s/mi make one pace band: the run was at an even pace."""
TIE_S_PER_M = 1e-6
"""A pace this close to a bound is on it, so rounding does not flip a point between bands."""


@dataclass(frozen=True)
class _Fix:
    """A sample with both a distance and a position."""

    distance_m: float
    position: LatLon


def route(samples: Sequence[Sample]) -> Route | None:
    """The positions of a run with the pace band of each. None when it has no GPS."""
    fixes = _fixes(samples)
    if not fixes:
        return None
    distances = [s.distance_m for s in samples if s.distance_m is not None]
    timers = [s.timer_s for s in samples if s.distance_m is not None]
    kept = _every(fixes, max(POINT_SPACING_M, _span(fixes) / MAX_POINTS))
    paces = [pace_at(distances, timers, fix.distance_m) for fix in kept]
    weights = [0.0] + [after.distance_m - before.distance_m for before, after in pairwise(kept)]
    faster = _quantile(paces, weights, 1 / 3)
    slower = _quantile(paces, weights, 2 / 3)
    if slower - faster < EVEN_PACE_S_PER_M:
        return Route(tuple(RoutePoint(fix.position, PaceBand.MIDDLE) for fix in kept), None)
    points = tuple(
        RoutePoint(fix.position, _band(pace, faster, slower))
        for fix, pace in zip(kept, paces, strict=True)
    )
    return Route(points, (faster, slower))


def thumbnail(samples: Sequence[Sample]) -> tuple[LatLon, ...] | None:
    """About 48 positions evenly spread along the route, for a small drawing of it."""
    fixes = _fixes(samples)
    if not fixes:
        return None
    return tuple(fix.position for fix in _every(fixes, _span(fixes) / (THUMBNAIL_POINTS - 1)))


def _fixes(samples: Sequence[Sample]) -> list[_Fix]:
    """The samples with a position, or none when they do not make a line."""
    fixes = [
        _Fix(s.distance_m, s.position)
        for s in samples
        if s.position is not None and s.distance_m is not None
    ]
    return fixes if fixes and _span(fixes) > 0 else []


def _span(fixes: Sequence[_Fix]) -> float:
    return fixes[-1].distance_m - fixes[0].distance_m


def _every(fixes: Sequence[_Fix], spacing_m: float) -> list[_Fix]:
    """The first fix, each fix at least `spacing_m` past the last one kept, and the last fix."""
    kept = [fixes[0]]
    for fix in fixes[1:-1]:
        if fix.distance_m - kept[-1].distance_m >= spacing_m:
            kept.append(fix)
    kept.append(fixes[-1])
    return kept


def pace_at(distances: Sequence[float], timers: Sequence[float], at_m: float) -> float:
    """Seconds per meter over the window around `at_m`, cut short at the ends of the run."""
    start = max(distances[0], at_m - PACE_WINDOW_M / 2)
    end = min(distances[-1], at_m + PACE_WINDOW_M / 2)
    return (interpolate(distances, timers, end) - interpolate(distances, timers, start)) / (
        end - start
    )


def _quantile(values: Sequence[float], weights: Sequence[float], q: float) -> float:
    """The value below which the share `q` of the weight lies."""
    ordered = sorted(zip(values, weights, strict=True))
    target = q * sum(weights)
    total = 0.0
    for value, weight in ordered:
        total += weight
        if total >= target:
            return value
    return ordered[-1][0]


def _band(pace: float, faster: float, slower: float) -> PaceBand:
    if pace < faster - TIE_S_PER_M:
        return PaceBand.FAST
    if pace > slower + TIE_S_PER_M:
        return PaceBand.SLOW
    return PaceBand.MIDDLE
