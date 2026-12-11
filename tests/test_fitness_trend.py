from datetime import UTC, date, datetime, timedelta

import pytest

from run_app.fitness_trend import (
    easy_runs,
    fitness_trend,
    implied_vdot,
    level,
    step_to,
    threshold_run,
)
from run_app.models import Activity, ActivityType, HeartRateZones, Rep, Result, TrendKind, TrendRun
from run_app.pace_zones import vdot

RESULT = Result(10_000, 2650, date(2026, 10, 4), "10K")
RESULT_VDOT = vdot(RESULT.distance_m, RESULT.duration_s)
SUNDAY = date(2026, 12, 13)
ZONES = HeartRateZones("RUNNING", (100, 120, 140, 160, 175), datetime(2026, 12, 1, tzinfo=UTC))
EASY = 0.08
"""Meters per minute per beat at the result."""
TEMPO = 270.0
"""Meters per minute at the result."""


def _run(on: date, ratio: float = 1.0, kind: TrendKind = TrendKind.EASY) -> TrendRun:
    return TrendRun(on, kind, (EASY if kind is TrendKind.EASY else TEMPO) * ratio)


def _level() -> list[TrendRun]:
    """Three easy runs and three threshold sessions in the weeks before the result."""
    return [
        _run(RESULT.run_on - timedelta(days=d), kind=kind)
        for d in (3, 10, 17)
        for kind in TrendKind
    ]


def _weeks(ratio: float, weeks: int = 6, per_week: int = 2) -> list[TrendRun]:
    """Runs at `ratio` of the level in the last `weeks` weeks up to SUNDAY."""
    return [
        _run(SUNDAY - timedelta(weeks=w, days=d), ratio)
        for w in range(weeks)
        for d in range(1, per_week + 1)
    ]


def _activity(
    garmin_id: int = 1,
    *,
    minutes: float = 40,
    hr: int | None = 130,
    distance_m: float | None = 8000,
    type_: ActivityType = ActivityType.RUN,
) -> Activity:
    start = datetime(2026, 12, 8, 7)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id,
        type_,
        "Run",
        start,
        datetime(2026, 12, 8, 14, tzinfo=UTC),
        minutes * 60,
        distance_m,
        hr,
    )


def test_an_easy_run_counts_its_speed_per_beat() -> None:
    (run,) = easy_runs([_activity()], (), ZONES)

    assert run == TrendRun(date(2026, 12, 8), TrendKind.EASY, 8000 / 40 / 130)


@pytest.mark.parametrize(
    "activity",
    [
        _activity(hr=None),
        _activity(hr=160),
        _activity(minutes=19),
        _activity(distance_m=None),
        _activity(type_=ActivityType.STRENGTH),
        _activity(garmin_id=7),
    ],
)
def test_runs_that_are_not_easy_runs_do_not_count(activity: Activity) -> None:
    assert easy_runs([activity], {7}, ZONES) == ()


def test_a_threshold_session_counts_only_its_reps_in_zone_4() -> None:
    reps = [Rep(1600, 360, 165), Rep(1600, 350, 178), Rep(1600, 370, 150), Rep(800, 180, None)]

    run = threshold_run(SUNDAY, reps, ZONES)

    assert run == TrendRun(SUNDAY, TrendKind.THRESHOLD, 1600 / 360 * 60)
    assert threshold_run(SUNDAY, reps[1:], ZONES) is None


def test_the_implied_vdot_is_the_result_at_the_level_and_grows_with_speed() -> None:
    for kind in TrendKind:
        assert implied_vdot(RESULT_VDOT, kind, 1.0) == pytest.approx(RESULT_VDOT)
        assert implied_vdot(RESULT_VDOT, kind, 1.02) > RESULT_VDOT
        assert implied_vdot(RESULT_VDOT, kind, 0.98) < RESULT_VDOT


def test_the_level_comes_from_before_the_result_else_from_the_first_runs_after() -> None:
    before = _level()
    after = [_run(RESULT.run_on + timedelta(days=d), 1.1) for d in (1, 2, 3, 4)]

    assert level(before + after, TrendKind.EASY, RESULT.run_on) == pytest.approx(EASY)
    assert level(before[:2] + after, TrendKind.EASY, RESULT.run_on) == pytest.approx(EASY * 1.1)
    assert level(after[:2], TrendKind.EASY, RESULT.run_on) is None


@pytest.mark.parametrize(
    ("current", "trend", "step"),
    [
        (47.0, 48.2, 0.6),
        (47.0, 50.0, 1.0),
        (47.0, 44.0, -1.0),
        (47.0, 47.08, 0.0),
        (47.0, 47.44, 0.2),
    ],
)
def test_a_step_takes_half_the_gap_at_most_one_point(
    current: float, trend: float, step: float
) -> None:
    assert step_to(current, trend) == pytest.approx(step)


def test_faster_runs_over_the_weeks_step_the_vdot_up() -> None:
    trend = fitness_trend([*_level(), *_weeks(1.03)], RESULT, RESULT_VDOT, SUNDAY)

    assert trend.runs == 12
    assert trend.run_weeks == 6
    assert trend.vdot is not None
    assert trend.vdot > RESULT_VDOT
    assert 0 < trend.step <= 1
    assert trend.easy_faster_s_per_km is not None
    assert trend.easy_faster_s_per_km > 0
    assert trend.threshold_faster_s_per_km is None
    assert [week.monday for week in trend.weeks] == [
        SUNDAY - timedelta(days=6, weeks=5 - n) for n in range(6)
    ]


def test_slower_runs_step_the_vdot_down() -> None:
    trend = fitness_trend([*_level(), *_weeks(0.97)], RESULT, RESULT_VDOT, SUNDAY)

    assert trend.step < 0


def test_a_step_already_taken_counts_toward_the_trend() -> None:
    runs = [*_level(), *_weeks(1.03)]
    first = fitness_trend(runs, RESULT, RESULT_VDOT, SUNDAY)
    assert first.vdot is not None

    again = fitness_trend(runs, RESULT, first.vdot, SUNDAY)

    assert again.step == 0


@pytest.mark.parametrize(
    "runs",
    [
        _weeks(1.03, weeks=2, per_week=4),
        _weeks(1.03, weeks=5, per_week=1),
    ],
    ids=["two weeks", "five runs"],
)
def test_too_few_runs_or_weeks_make_no_step(runs: list[TrendRun]) -> None:
    trend = fitness_trend([*_level(), *runs], RESULT, RESULT_VDOT, SUNDAY)

    assert trend.vdot is None
    assert trend.step == 0


def test_runs_before_the_result_and_kinds_with_no_level_do_not_count() -> None:
    result = Result(5000, 1200, SUNDAY - timedelta(days=10), "5K")
    runs = [
        *_weeks(1.03),
        *(_run(SUNDAY - timedelta(days=d), kind=TrendKind.THRESHOLD) for d in (1, 2)),
    ]

    trend = fitness_trend(runs, result, vdot(5000, 1200), SUNDAY)

    # Six easy runs before the result give its level, and the four after count.
    assert trend.runs == 4
    assert trend.threshold_faster_s_per_km is None
