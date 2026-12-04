from bisect import bisect_left
from collections.abc import Sequence
from itertools import pairwise

from run_app.models import Sample, Split

METERS_PER_MILE = 1609.344
METERS_PER_KM = 1000.0


def distance_splits(
    samples: Sequence[Sample], distance_m: float, duration_s: float, split_m: float
) -> tuple[Split, ...]:
    """Split a run into whole splits of `split_m` meters and the part split at the end.

    The splits end at the activity's distance and time, so they add up to both.
    """
    points = [s for s in samples if s.distance_m is not None]
    if not points or distance_m <= 0:
        return ()
    distances = [s.distance_m or 0.0 for s in points]
    timers = [s.timer_s for s in points]
    full_splits = int(distance_m // split_m)
    edges = [(0.0, 0.0)]
    edges += [
        (n * split_m, interpolate(distances, timers, n * split_m))
        for n in range(1, full_splits + 1)
    ]
    if distance_m > full_splits * split_m:
        edges.append((distance_m, duration_s))
    else:
        edges[-1] = (distance_m, duration_s)
    altitudes = [s for s in samples if s.altitude_m is not None]
    return tuple(
        Split(
            distance_m=end_m - start_m,
            timer_s=end_s - start_s,
            average_hr=_average_hr(samples, start_s, end_s),
            elevation_change_m=_elevation_change(altitudes, start_s, end_s),
        )
        for (start_m, start_s), (end_m, end_s) in pairwise(edges)
    )


def interpolate(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """The y at x on the line through the points, held flat past either end."""
    i = bisect_left(xs, x)
    if i == 0:
        return ys[0]
    if i == len(xs):
        return ys[-1]
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _average_hr(samples: Sequence[Sample], start_s: float, end_s: float) -> int | None:
    """The heart rate averaged over time. Each sample holds from the sample before it."""
    total = 0.0
    seconds = 0.0
    for before, sample in pairwise(samples):
        if sample.heart_rate is None:
            continue
        overlap = min(sample.timer_s, end_s) - max(before.timer_s, start_s)
        if overlap > 0:
            total += sample.heart_rate * overlap
            seconds += overlap
    return round(total / seconds) if seconds > 0 else None


def _elevation_change(altitudes: Sequence[Sample], start_s: float, end_s: float) -> float | None:
    if not altitudes:
        return None
    timers = [s.timer_s for s in altitudes]
    heights = [s.altitude_m or 0.0 for s in altitudes]
    return interpolate(timers, heights, end_s) - interpolate(timers, heights, start_s)
