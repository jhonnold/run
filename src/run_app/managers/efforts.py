from collections.abc import Sequence

from run_app.managers.splits import interpolate
from run_app.models import BestEffort, EffortDistance, Sample
from run_app.units import METERS_PER_KM, METERS_PER_MILE

EFFORT_METERS = {
    EffortDistance.QUARTER_MILE: METERS_PER_MILE / 4,
    EffortDistance.HALF_MILE: METERS_PER_MILE / 2,
    EffortDistance.MILE: METERS_PER_MILE,
    EffortDistance.TWO_MILES: 2 * METERS_PER_MILE,
    EffortDistance.FIVE_K: 5 * METERS_PER_KM,
    EffortDistance.EIGHT_K: 8 * METERS_PER_KM,
    EffortDistance.TEN_K: 10 * METERS_PER_KM,
    EffortDistance.FIFTEEN_K: 15 * METERS_PER_KM,
    EffortDistance.HALF_MARATHON: 21097.5,
    EffortDistance.MARATHON: 42195.0,
}

WORLD_RECORD_S = {
    EffortDistance.QUARTER_MILE: 43.03 * (METERS_PER_MILE / 4) / 400,
    EffortDistance.HALF_MILE: 100.91 * (METERS_PER_MILE / 2) / 800,
    EffortDistance.MILE: 222.66,
    EffortDistance.TWO_MILES: 474.10,
    EffortDistance.FIVE_K: 755.36,
    EffortDistance.EIGHT_K: 755.36 * 8 / 5,
    EffortDistance.TEN_K: 1571.00,
    EffortDistance.FIFTEEN_K: 3402.0 * 15000 / 21097.5,
    EffortDistance.HALF_MARATHON: 3402.0,
    EffortDistance.MARATHON: 7170.0,
}
"""The men's world record of each distance. A stretch faster than it is a GPS glitch and is
not a best effort. ¼ and ½ mile scale the 400 m and 800 m records; 8K and 15K take the pace of the
5000 m and the half marathon, the faster record near each."""


def best_efforts(samples: Sequence[Sample]) -> tuple[BestEffort, ...]:
    """The best effort of each standard distance that a run with a GPS track covers.

    Each effort starts at a sample and ends where the run reaches the distance past it, between
    samples by interpolation. Times are elapsed times, so a pause within an effort counts.
    """
    if not any(s.position is not None for s in samples):
        return ()
    distances: list[float] = []
    times: list[float] = []
    for s in samples:
        if s.distance_m is None or s.elapsed_s is None:
            continue
        distances.append(max(s.distance_m, distances[-1]) if distances else s.distance_m)
        times.append(s.elapsed_s)
    efforts: list[BestEffort] = []
    for distance, meters in EFFORT_METERS.items():
        best = _fastest(distances, times, meters, WORLD_RECORD_S[distance])
        if best is not None:
            efforts.append(BestEffort(distance, best))
    return tuple(efforts)


def _fastest(
    distances: Sequence[float], times: Sequence[float], meters: float, floor_s: float
) -> float | None:
    """The shortest time over `meters` that is not shorter than `floor_s`."""
    best: float | None = None
    for start_m, start_s in zip(distances, times, strict=True):
        end_m = start_m + meters
        if end_m > distances[-1]:
            break
        elapsed = interpolate(distances, times, end_m) - start_s
        if elapsed >= floor_s and (best is None or elapsed < best):
            best = elapsed
    return best
