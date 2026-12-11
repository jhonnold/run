from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from run_app.fitness_trend import (
    easy_runs,
    fitness_trend,
    implied_vdot,
    level,
    step_to,
    threshold_run,
)
from run_app.managers.fitness_trend import FitnessTrendManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.models import (
    Activity,
    ActivityType,
    HeartRateZones,
    PaceZoneName,
    Plan,
    Rep,
    Result,
    RunSession,
    RunType,
    SessionState,
    TrendKind,
    TrendRun,
)
from run_app.pace_zones import vdot
from tests.fakes import FakeActivityLookup, FakeResultStore
from tests.plans import active, design_plan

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


# The manager: the runs that it reads.


class _Plans:
    def __init__(self, plan: Plan | None) -> None:
        self.plan = plan

    def active(self) -> Plan | None:
        return self.plan


class _Reps:
    def __init__(self, zones: HeartRateZones | None, reps: tuple[Rep, ...]) -> None:
        self.zones = zones
        self.reps = reps
        self.asked: list[date] = []

    def trend_reps(self, session: RunSession) -> tuple[Rep, ...] | None:
        self.asked.append(session.on)
        return self.reps

    def run_hr_zones(self) -> HeartRateZones | None:
        return self.zones


def _easy(garmin_id: int, on: date, ratio: float) -> Activity:
    """A 40 minute run at 130 bpm whose speed per beat is `ratio` of EASY."""
    start = datetime.combine(on, time(7))
    meters = EASY * ratio * 130 * 40
    return Activity(
        garmin_id, ActivityType.RUN, "Run", start, start.replace(tzinfo=UTC), 2400, meters, 130
    )


def _trend_manager(
    activities: list[Activity], plan: Plan | None, reps: _Reps
) -> FitnessTrendManager:
    results = FakeResultStore(RESULT)
    zones = PaceZoneManager(results, FakeActivityLookup(), lambda: SUNDAY, lambda: NOW)
    return FitnessTrendManager(FakeActivityLookup(*activities), _Plans(plan), zones, reps)


NOW = datetime(2026, 12, 13, 20, tzinfo=UTC)
_PLAN = active(design_plan())


def _threshold(on: date, garmin_id: int) -> RunSession:
    return RunSession(
        on,
        RunType.THRESHOLD,
        8000,
        PaceZoneName.THRESHOLD,
        "Tempo",
        state=SessionState.COMPLETED,
        activity=_easy(garmin_id, on, 1.0),
    )


def test_the_manager_reads_easy_runs_and_threshold_reps_up_to_the_sunday() -> None:
    before = [_easy(n, RESULT.run_on - timedelta(days=n), 1.0) for n in (2, 9, 16)]
    after = [_easy(100 + n, SUNDAY - timedelta(days=3 * n + 1), 1.03) for n in range(12)]
    late = _easy(999, SUNDAY + timedelta(days=1), 2.0)
    sessions = (
        *(_threshold(RESULT.run_on - timedelta(days=d), 200 + d) for d in (3, 10, 17)),
        _threshold(SUNDAY - timedelta(days=2), 300),
    )
    plan = replace(_PLAN, sessions=sessions)
    reps = _Reps(ZONES, (Rep(1600, 1600 / TEMPO * 60, 165),))

    trend = _trend_manager([*before, *after, late], plan, reps).trend(SUNDAY)

    assert trend is not None
    # The threshold sessions' activities are not easy runs, and the run after Sunday is late.
    assert trend.runs == 12 + 1
    assert trend.step > 0
    assert trend.current_vdot == pytest.approx(RESULT_VDOT)
    assert trend.threshold_faster_s_per_km == pytest.approx(0)
    assert sorted(reps.asked) == sorted(s.on for s in sessions)


def test_the_manager_reads_no_trend_with_no_heart_rate_zones() -> None:
    manager = _trend_manager([_easy(1, SUNDAY, 1.0)], None, _Reps(None, ()))

    assert manager.trend(SUNDAY) is None
