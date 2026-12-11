"""The fitness trend: the VDOT that the training runs of the last weeks point to, and the step
that the weekly review proposes toward it.

An easy run counts its speed per heartbeat; a threshold session counts the speed of its reps
that held heart rate zone 4. Each run is compared with the level of its kind when the most
recent result was run. A run as fast as that level gives the result's VDOT. A faster run gives
the VDOT at which the middle of its pace zone is that much faster.
"""

import statistics
from collections.abc import Collection, Sequence
from datetime import date, timedelta

from run_app.models import (
    Activity,
    ActivityType,
    FitnessTrend,
    HeartRateZones,
    PaceZoneName,
    Rep,
    Result,
    TrendKind,
    TrendRun,
    TrendWeek,
)
from run_app.pace_zones import ZONE_FRACTIONS, speed_at, vdot, vo2
from run_app.trigger_limits import (
    TREND_EASY_MIN_S,
    TREND_LEVEL_RUNS,
    TREND_MAX_STEP,
    TREND_MIN_RUNS,
    TREND_MIN_STEP,
    TREND_MIN_WEEKS,
    TREND_SHARE,
    TREND_WEEKS,
)

_ZONE_4 = 3
_ZONE_5 = 4


_ZONE = {TrendKind.EASY: PaceZoneName.EASY, TrendKind.THRESHOLD: PaceZoneName.THRESHOLD}


def easy_runs(
    activities: Sequence[Activity], hard: Collection[int], zones: HeartRateZones
) -> tuple[TrendRun, ...]:
    """The easy runs among `activities`: runs of at least `TREND_EASY_MIN_S` with an average
    heart rate under the floor of zone 4, that no hard session or race links. `hard` holds the
    Garmin ids that a hard session or a race links."""
    return tuple(
        TrendRun(
            a.started_at_local.date(),
            TrendKind.EASY,
            a.distance_m / a.duration_s * 60 / a.average_hr,
        )
        for a in activities
        if a.type is ActivityType.RUN
        and a.garmin_id not in hard
        and a.distance_m
        and a.average_hr
        and a.duration_s >= TREND_EASY_MIN_S
        and a.average_hr < zones.floors_bpm[_ZONE_4]
    )


def threshold_run(on: date, reps: Sequence[Rep], zones: HeartRateZones) -> TrendRun | None:
    """The threshold session on `on` from its reps: the speed of the reps whose average heart
    rate is in zone 4. None when no rep is."""
    held = [
        rep
        for rep in reps
        if rep.average_hr is not None
        and rep.timer_s > 0
        and zones.floors_bpm[_ZONE_4] <= rep.average_hr < zones.floors_bpm[_ZONE_5]
    ]
    if not held:
        return None
    speed = sum(rep.distance_m for rep in held) / sum(rep.timer_s for rep in held) * 60
    return TrendRun(on, TrendKind.THRESHOLD, speed)


def _middle(kind: TrendKind) -> float:
    slow, fast = ZONE_FRACTIONS[_ZONE[kind]]
    return (slow + fast) / 2


def implied_vdot(result_vdot: float, kind: TrendKind, ratio: float) -> float:
    """The VDOT at which the middle of the zone of `kind` runs `ratio` times as fast as at
    `result_vdot`."""
    middle = _middle(kind)
    return vo2(speed_at(middle * result_vdot) * ratio) / middle


def _faster_s_per_km(result_vdot: float, kind: TrendKind, ratio: float) -> float:
    speed = speed_at(_middle(kind) * result_vdot)
    return 60_000 / speed - 60_000 / (speed * ratio)


def level(runs: Sequence[TrendRun], kind: TrendKind, result_on: date) -> float | None:
    """The level of `kind` at the result: the median value of its runs in the `TREND_WEEKS`
    weeks up to `result_on`, with at least `TREND_LEVEL_RUNS` runs, else of the first
    `TREND_LEVEL_RUNS` runs after it. None with too few runs."""
    own = sorted((run for run in runs if run.kind is kind), key=lambda run: run.on)
    since = result_on - timedelta(weeks=TREND_WEEKS)
    before = [run.value for run in own if since < run.on <= result_on]
    if len(before) >= TREND_LEVEL_RUNS:
        return statistics.median(before)
    after = [run.value for run in own if run.on > result_on][:TREND_LEVEL_RUNS]
    return statistics.median(after) if len(after) == TREND_LEVEL_RUNS else None


def step_to(current_vdot: float, trend_vdot: float) -> float:
    """`TREND_SHARE` of the gap, at most `TREND_MAX_STEP`, rounded to `TREND_MIN_STEP`. 0 under
    it."""
    gap = (trend_vdot - current_vdot) * TREND_SHARE
    step = max(-TREND_MAX_STEP, min(TREND_MAX_STEP, gap))
    rounded = round(step / TREND_MIN_STEP) * TREND_MIN_STEP
    return round(rounded, 1) if abs(rounded) >= TREND_MIN_STEP else 0.0


def fitness_trend(
    runs: Sequence[TrendRun], result: Result, current_vdot: float, sunday: date
) -> FitnessTrend:
    """The fitness trend of the `TREND_WEEKS` weeks up to `sunday`, the last day of the reviewed
    week. Only runs after the result count in it: a new result restarts the trend."""
    result_vdot = vdot(result.distance_m, result.duration_s)
    levels = {kind: level(runs, kind, result.run_on) for kind in TrendKind}
    first = sunday - timedelta(weeks=TREND_WEEKS) + timedelta(days=1)
    implied: list[tuple[TrendRun, float]] = []
    for run in runs:
        base = levels[run.kind]
        if (
            base is not None
            and base > 0
            and max(first, result.run_on + timedelta(days=1)) <= run.on <= sunday
        ):
            implied.append((run, run.value / base))
    weeks = tuple(
        _week(first + timedelta(weeks=n), result_vdot, implied) for n in range(TREND_WEEKS)
    )
    faster = {
        kind: _faster_s_per_km(result_vdot, kind, statistics.median(ratios))
        if (ratios := [ratio for run, ratio in implied if run.kind is kind])
        else None
        for kind in TrendKind
    }
    trend = FitnessTrend(
        current_vdot,
        None,
        0.0,
        len(implied),
        weeks,
        faster[TrendKind.EASY],
        faster[TrendKind.THRESHOLD],
    )
    if len(implied) < TREND_MIN_RUNS or trend.run_weeks < TREND_MIN_WEEKS:
        return trend
    value = statistics.median(implied_vdot(result_vdot, run.kind, r) for run, r in implied)
    return FitnessTrend(
        current_vdot,
        value,
        step_to(current_vdot, value),
        trend.runs,
        weeks,
        trend.easy_faster_s_per_km,
        trend.threshold_faster_s_per_km,
    )


def _week(monday: date, result_vdot: float, implied: Sequence[tuple[TrendRun, float]]) -> TrendWeek:
    values = [
        implied_vdot(result_vdot, run.kind, ratio)
        for run, ratio in implied
        if monday <= run.on < monday + timedelta(weeks=1)
    ]
    return TrendWeek(monday, statistics.median(values) if values else None, len(values))
