import math
from collections.abc import Sequence

from run_app.managers.route import pace_at
from run_app.managers.splits import METERS_PER_MILE
from run_app.models import ChartPoint, HrZoneTime, Sample

CHART_SPACING_M = 10.0
MAX_CHART_POINTS = 1000
STOPPED_S_PER_M = 20 * 60 / METERS_PER_MILE
"""A pace slower than 20:00/mi is a stop, and the pace chart leaves a gap there."""


def chart_points(samples: Sequence[Sample]) -> tuple[ChartPoint, ...]:
    """Pace, heart rate and altitude along the run, about every 10 m of distance."""
    moving = [s for s in samples if s.distance_m is not None]
    distances = [s.distance_m or 0.0 for s in moving]
    if not moving or distances[-1] <= distances[0]:
        return ()
    timers = [s.timer_s for s in moving]
    spacing = max(CHART_SPACING_M, (distances[-1] - distances[0]) / MAX_CHART_POINTS)
    kept = [0]
    for i in range(1, len(moving) - 1):
        if distances[i] - distances[kept[-1]] >= spacing:
            kept.append(i)
    kept.append(len(moving) - 1)
    points: list[ChartPoint] = []
    for i in kept:
        pace = pace_at(distances, timers, distances[i])
        points.append(
            ChartPoint(
                distance_m=distances[i],
                pace_s_per_m=pace if pace <= STOPPED_S_PER_M else None,
                heart_rate=moving[i].heart_rate,
                altitude_m=moving[i].altitude_m,
            )
        )
    return tuple(points)


def time_in_hr_zones(
    samples: Sequence[Sample],
    floors_bpm: tuple[int, int, int, int, int],
    duration_s: float,
) -> tuple[HrZoneTime, ...] | None:
    """The time in each heart rate zone. The times add up to the activity time.

    Each sample holds from the sample before it. A sample with no heart rate keeps the last
    one, the time before the first heart rate takes the first, and the time after the last
    sample up to `duration_s` takes the last.
    """
    known = [s.heart_rate for s in samples if s.heart_rate is not None]
    if not known:
        return None
    seconds = [0.0] * len(floors_bpm)
    hr = known[0]
    start = 0.0
    for sample in samples:
        if sample.heart_rate is not None:
            hr = sample.heart_rate
        end = min(sample.timer_s, duration_s)
        if end > start:
            seconds[_zone_index(hr, floors_bpm)] += end - start
            start = end
    if duration_s > start:
        seconds[_zone_index(hr, floors_bpm)] += duration_s - start
    # Half a second rounds up, as the app rounds the activity time it shows.
    whole = _largest_remainder(seconds, math.floor(duration_s + 0.5))
    bounds = [None, *floors_bpm[1:], None]
    return tuple(
        HrZoneTime(number=i + 1, floor_bpm=bounds[i], ceiling_bpm=bounds[i + 1], time_s=time_s)
        for i, time_s in enumerate(whole)
    )


def _zone_index(hr: int, floors_bpm: Sequence[int]) -> int:
    """Zone 1 holds every heart rate below the floor of zone 2."""
    return sum(1 for floor in floors_bpm[1:] if hr >= floor)


def _largest_remainder(values: Sequence[float], total: int) -> list[int]:
    """Whole numbers that add up to `total`, each rounded down or up by its remainder."""
    whole = [math.floor(v) for v in values]
    by_remainder = sorted(range(len(values)), key=lambda i: values[i] - whole[i], reverse=True)
    for i in by_remainder[: max(0, total - sum(whole))]:
        whole[i] += 1
    return whole
