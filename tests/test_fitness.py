from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import pytest

from run_app.baseline import propose_baseline
from run_app.fitness import current_fitness
from run_app.models import (
    Activity,
    ActivityType,
    Baseline,
    BaselineCorrections,
    FitnessSource,
    PaceZone,
    PaceZoneName,
    PaceZones,
    Result,
)
from tests.plans import MILE_M

TODAY = date(2026, 12, 4)
"""A Friday. The last 4 full weeks run from Monday, November 2 to Sunday, November 29."""
ZONES = PaceZones(
    Result(10_000, 2650, date(2026, 11, 1), "10K"),
    42.6,
    (
        PaceZone(PaceZoneName.EASY, 400, 340),
        PaceZone(PaceZoneName.THRESHOLD, 269.0, 262.8),
    ),
)
"""The threshold zone is 7:03 to 7:13 per mile: its middle is 7:08 per mile."""
THRESHOLD_S_PER_KM = 265.9
CORRECTIONS = BaselineCorrections(22 * MILE_M, 5, 8 * MILE_M, 372.8)


def _run(
    day: date, miles: float, garmin_id: int, kind: ActivityType = ActivityType.RUN
) -> Activity:
    start = datetime(day.year, day.month, day.day, 7)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id=garmin_id,
        type=kind,
        name="Run",
        started_at_local=start,
        started_at_utc=start.replace(tzinfo=UTC),
        duration_s=miles * 600,
        distance_m=miles * MILE_M,
    )


def _weeks(first_monday: date, weeks: Sequence[Sequence[float]]) -> list[Activity]:
    """The runs of each week from `first_monday`, in miles, one a day from Tuesday."""
    return [
        _run(first_monday + timedelta(weeks=w, days=1 + d), miles, 100 * w + d)
        for w, runs in enumerate(weeks)
        for d, miles in enumerate(runs)
    ]


def _fitness(
    activities: Sequence[Activity],
    today: date = TODAY,
    corrections: BaselineCorrections = CORRECTIONS,
) -> tuple[float, float, float, FitnessSource] | None:
    """Current fitness in miles, and the threshold pace in seconds per kilometer."""
    fitness = current_fitness(Baseline(propose_baseline(activities, today), corrections), ZONES)
    if fitness is None:
        return None
    return (
        round(fitness.weekly_distance_m / MILE_M, 3),
        round(fitness.longest_run_m / MILE_M, 3),
        round(fitness.threshold_s_per_km, 3),
        fitness.source,
    )


NOVEMBER = [[5, 4.6, 6, 9], [6, 5.3, 6, 8], [5, 5.1, 6, 8], [6, 6, 6, 8]]
"""24.6, 25.3, 24.1 and 26.0 mi: 25.0 mi a week, and a longest run of 9 mi."""


def test_current_fitness_comes_from_the_last_4_full_weeks_of_runs() -> None:
    runs = _weeks(date(2026, 11, 2), NOVEMBER)
    # A strength activity in the weeks and a long run this week do not count.
    strength = _run(date(2026, 11, 20), 30, 1, ActivityType.STRENGTH)
    this_week = _run(date(2026, 12, 1), 20, 2)

    assert _fitness([*runs, strength, this_week]) == (
        25.0,
        9,
        THRESHOLD_S_PER_KM,
        FitnessSource.RUNS,
    )


def test_a_week_with_no_runs_counts_as_zero() -> None:
    # 6 weeks of history, and none in the second week of the 4: (24.6 + 24.1 + 26) / 4.
    runs = _weeks(date(2026, 10, 19), [[5, 5], [5], *NOVEMBER[:1], [], *NOVEMBER[2:]])

    assert _fitness(runs) == (18.675, 9, THRESHOLD_S_PER_KM, FitnessSource.RUNS)


@pytest.mark.parametrize(
    "today",
    [
        pytest.param(date(2026, 11, 30), id="Monday"),
        pytest.param(date(2026, 12, 6), id="Sunday"),
    ],
)
def test_the_last_full_week_ends_on_the_sunday_before_this_week(today: date) -> None:
    # A run on Sunday, November 29 counts. Today's run, from Monday to Sunday, does not.
    runs = _weeks(date(2026, 11, 2), [*NOVEMBER[:3], [6, 6, 6]])
    sunday = _run(date(2026, 11, 29), 8, 1)
    todays = _run(today, 20, 2)

    assert _fitness([*runs, sunday, todays], today) == (
        25.0,
        9,
        THRESHOLD_S_PER_KM,
        FitnessSource.RUNS,
    )


@pytest.mark.parametrize(
    "weeks",
    [
        # 3 full weeks of runs: too little history.
        pytest.param([NOVEMBER[1], NOVEMBER[2], NOVEMBER[3]], id="3 weeks"),
        # 4 empty weeks after a break.
        pytest.param([*NOVEMBER, [], [], [], []], id="a break"),
    ],
)
def test_with_too_little_history_current_fitness_is_the_corrected_baseline(
    weeks: list[list[float]],
) -> None:
    first_monday = date(2026, 11, 30) - timedelta(weeks=len(weeks))

    assert _fitness(_weeks(first_monday, weeks)) == (
        22,
        8,
        THRESHOLD_S_PER_KM,
        FitnessSource.BASELINE,
    )


def test_with_no_baseline_there_is_no_current_fitness() -> None:
    assert _fitness([], corrections=BaselineCorrections()) is None
