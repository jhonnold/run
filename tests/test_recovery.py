from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from run_app.guardrails import check
from run_app.models import (
    Activity,
    ActivityType,
    EventResult,
    GuardrailContext,
    PaceZoneName,
    Plan,
    PlanKind,
    PlanState,
    RecoveryLength,
    RunType,
    SessionState,
    Weekday,
    WeeklyTemplate,
)
from run_app.recovery import (
    MOBILITY_MIN,
    RESULT_SHARE,
    WEEK_SHARES,
    block_end,
    block_start,
    block_weeks,
    event_activity,
    optional_through,
    recovery_block,
)
from tests.plans import HALF, MAINTENANCE_TEMPLATE, STARTS_ON, TEMPLATE, ZONES, day

W = Weekday
DISTANCES = {5000: 30_000, 10_000: 40_000, 21_097.5: 55_000, 42_195: 90_000}
"""Each event distance, and the event plan's highest skeleton week in meters."""
TEMPLATES = {
    "links": WeeklyTemplate(
        frozenset({W.TUESDAY, W.THURSDAY, W.FRIDAY, W.SATURDAY}),
        W.SATURDAY,
        frozenset({W.TUESDAY}),
        75,
        150,
    ),
    "tue-sun": replace(MAINTENANCE_TEMPLATE, run_days=frozenset(list(W)[1:])),
    "mon-wed-fri": WeeklyTemplate(
        frozenset({W.MONDAY, W.WEDNESDAY, W.FRIDAY}),
        W.FRIDAY,
        frozenset({W.TUESDAY, W.THURSDAY}),
        60,
        120,
    ),
    "mon-tue": WeeklyTemplate(frozenset({W.MONDAY, W.TUESDAY}), W.TUESDAY, frozenset(), 45, 90),
}
EASY_SLOW = next(zone.slow_s_per_km for zone in ZONES.zones if zone.name == "easy")


def _block_plan(weeks: int, kind: PlanKind = PlanKind.RECOVERY) -> Plan:
    block = recovery_block(STARTS_ON, weeks, TEMPLATE, ZONES, 40_000, today=STARTS_ON)
    return Plan(
        1,
        kind,
        PlanState.ACTIVE,
        None,
        STARTS_ON,
        40_000,
        block.weeks,
        block.sessions,
        datetime(2026, 12, 7, tzinfo=UTC),
        mobility=block.mobility,
    )


@pytest.mark.parametrize("template", TEMPLATES.values(), ids=list(TEMPLATES))
@pytest.mark.parametrize("length", list(RecoveryLength))
@pytest.mark.parametrize("distance_m", list(DISTANCES))
def test_a_block_has_easy_runs_mobility_in_week_1_and_passes_the_guardrails(
    distance_m: float, length: RecoveryLength, template: WeeklyTemplate
) -> None:
    peak = DISTANCES[distance_m]
    weeks = block_weeks(length, distance_m)
    block = recovery_block(STARTS_ON, weeks, template, ZONES, peak, today=STARTS_ON)
    context = GuardrailContext(None, STARTS_ON, template, peak, ZONES, recovery_weeks=weeks)

    assert check(block, context) == []
    assert block == recovery_block(STARTS_ON, weeks, template, ZONES, peak, today=STARTS_ON)
    assert {s.run_type for s in block.sessions} == {RunType.EASY}
    assert {s.pace_zone for s in block.sessions} == {PaceZoneName.EASY}
    assert block.lifts == ()
    assert [m.on for m in block.mobility] == [
        day(1, list(W).index(d)) for d in W if d in template.lifting_days
    ]
    assert all(m.minutes == MOBILITY_MIN for m in block.mobility)
    cap = template.max_session_min * 60 / EASY_SLOW * 1000
    for week, share in zip(block.weeks, WEEK_SHARES[weeks], strict=True):
        runs = [
            s for s in block.sessions if s.on in {week.starts_on + timedelta(d) for d in range(7)}
        ]
        expected = min(share * peak / len(runs), cap) // 100 * 100
        assert [s.distance_m for s in runs] == [expected] * len(runs)
        assert week.volume_m == sum(s.distance_m for s in runs)
        assert (week.long_run_m, week.lift_sets) == (0, 0)


def test_some_runs_reach_the_longest_session_and_others_do_not() -> None:
    # 75 min at 10:42 per mile is 11.2 km: week 2 of a marathon at 63 km in 4 runs reaches it.
    marathon = recovery_block(STARTS_ON, 2, TEMPLATES["tue-sun"], ZONES, 90_000, today=STARTS_ON)
    assert [s.distance_m for s in marathon.sessions] == [11_200] * 7
    five_k = recovery_block(STARTS_ON, 1, TEMPLATES["tue-sun"], ZONES, 30_000, today=STARTS_ON)
    assert [s.distance_m for s in five_k.sessions] == [6000] * 3


def test_by_distance_a_half_marathon_gives_a_longer_block_than_a_5k() -> None:
    assert block_weeks(RecoveryLength.BY_DISTANCE, 21_097.5) == 2
    assert block_weeks(RecoveryLength.BY_DISTANCE, 5000) == 1
    assert block_weeks(RecoveryLength.BY_DISTANCE, 10_000) == 1
    assert block_weeks(RecoveryLength.BY_DISTANCE, 10_001) == 2
    assert block_weeks(RecoveryLength.ONE_WEEK, 42_195) == 1
    assert block_weeks(RecoveryLength.TWO_WEEKS, 5000) == 2


def test_week_1_runs_from_wednesday_and_spreads_its_runs() -> None:
    block = recovery_block(STARTS_ON, 2, TEMPLATES["tue-sun"], ZONES, 40_000, today=STARTS_ON)

    assert [s.on.strftime("%a") for s in block.sessions] == [
        *["Wed", "Fri", "Sat"],
        *["Tue", "Thu", "Fri", "Sun"],
    ]
    assert {s.description for s in block.sessions if s.on < day(2, 0)} == {
        "Optional · easy, by feel"
    }
    # With no run day from Wednesday on, every run day counts.
    mon_tue = recovery_block(STARTS_ON, 1, TEMPLATES["mon-tue"], ZONES, 30_000, today=STARTS_ON)
    assert [s.on for s in mon_tue.sessions] == [day(1, 0), day(1, 1)]


def test_after_downtime_the_sessions_before_today_are_skipped() -> None:
    today = day(2, 2)
    block = recovery_block(STARTS_ON, 2, MAINTENANCE_TEMPLATE, ZONES, 40_000, today=today)

    states = [(s.on, s.state) for s in (*block.sessions, *block.mobility)]
    assert states == [
        (on, SessionState.SKIPPED if on < today else SessionState.PLANNED) for on, _ in states
    ]
    assert {state for _, state in states} == {SessionState.SKIPPED, SessionState.PLANNED}
    assert {m.state for m in block.mobility} == {SessionState.SKIPPED}


@pytest.mark.parametrize(
    "run_on", [date(2027, 3, 27), date(2027, 3, 28), date(2027, 3, 24), date(2027, 3, 22)]
)
def test_the_block_starts_on_the_monday_after_the_event_week(run_on: date) -> None:
    """An event on a Monday is followed by six days with nothing."""
    assert block_start(run_on) == date(2027, 3, 29)


def test_week_1_of_a_recovery_block_is_optional() -> None:
    assert block_end(_block_plan(2)) == day(2, 6)
    assert block_end(_block_plan(1)) == day(1, 6)
    assert optional_through(_block_plan(2)) == day(1, 6)
    assert optional_through(_block_plan(2, PlanKind.MAINTENANCE)) is None


def _run(
    garmin_id: int, distance_m: float | None, on: date = HALF.run_on, hour: int = 8
) -> Activity:
    start = datetime(on.year, on.month, on.day, hour)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id, ActivityType.RUN, "Race", start, start.replace(tzinfo=UTC), 5922, distance_m
    )


def test_the_run_nearest_the_event_distance_on_its_date_finishes_it() -> None:
    low, high = (share * HALF.distance_m for share in RESULT_SHARE)

    assert event_activity([_run(1, 21_300), _run(2, 21_000)], HALF) == _run(2, 21_000)
    assert event_activity([_run(1, low), _run(2, high)], HALF) == _run(1, low)
    assert event_activity([_run(2, high)], HALF) == _run(2, high)
    assert event_activity([_run(1, 0.94 * HALF.distance_m), _run(2, 1.11 * 21_097.5)], HALF) is None
    strength = replace(_run(1, 21_097.5), type=ActivityType.STRENGTH)
    other_day = _run(2, 21_097.5, HALF.run_on - timedelta(days=1))
    assert event_activity([strength, other_day, _run(3, None)], HALF) is None
    # A tie goes to the earlier start, then the lower Garmin id.
    assert event_activity([_run(5, 21_000, hour=9), _run(6, 21_195, hour=8)], HALF) == _run(
        6, 21_195, hour=8
    )
    assert event_activity([_run(8, 21_000), _run(7, 21_000)], HALF) == _run(7, 21_000)


def test_an_event_result_is_met_at_the_goal_or_faster() -> None:
    event = replace(HALF, goal_s=5940)

    assert EventResult(1, event, replace(_run(1, 21_300), duration_s=5940)).met is True
    assert EventResult(1, event, replace(_run(1, 21_300), duration_s=6000)).met is False
    assert EventResult(1, event, None).met is None
