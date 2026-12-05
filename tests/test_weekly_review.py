from dataclasses import replace
from datetime import UTC, date, datetime, time

import pytest

from run_app.models import Activity, ActivityType, Plan, SessionState
from run_app.plan import week_of
from run_app.weekly_review import (
    WeekScore,
    entering_weeks,
    next_review,
    review_key,
    reviewed_monday,
    roll_by,
    week_score,
)
from tests.plans import MILE_M, STARTS_ON, active, day, design_plan, maintenance_plan


def _at(on: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(on, time(hour, minute))


@pytest.mark.parametrize(
    ("local_now", "monday"),
    [
        # Sunday of week 2: 19:59 reviews week 1, and 20:00 week 2.
        (_at(day(2, 6), 19, 59), day(1, 0)),
        (_at(day(2, 6), 20), day(2, 0)),
        # Monday 00:00 and Saturday 23:59 of week 3 still review week 2.
        (_at(day(3, 0), 0), day(2, 0)),
        (_at(day(3, 5), 23, 59), day(2, 0)),
        # After downtime, on Tuesday of week 6: the latest Sunday only.
        (_at(day(6, 1), 9), day(5, 0)),
        # Sunday 2027-03-14, the day that clocks change in the US: local time has no offset.
        (_at(date(2027, 3, 14), 20), date(2027, 3, 8)),
        (_at(date(2027, 3, 15), 1, 30), date(2027, 3, 8)),
    ],
)
def test_the_review_is_of_the_week_of_the_latest_sunday_at_8_pm(
    local_now: datetime, monday: date
) -> None:
    assert reviewed_monday(local_now) == monday


def test_the_next_review_is_the_next_sunday_at_8_pm() -> None:
    assert next_review(_at(day(2, 6), 19, 59)) == _at(day(2, 6), 20)
    assert next_review(_at(day(2, 6), 20)) == _at(day(3, 6), 20)
    assert next_review(_at(day(3, 0), 0)) == _at(day(3, 6), 20)


def test_the_key_of_a_review_is_its_week_s_monday() -> None:
    assert review_key(day(2, 0)) == "review:2026-12-14"


def _event_plan(detail_through: int | None) -> Plan:
    """The design plan of 16 weeks, active, with its detail window to `detail_through`."""
    return replace(active(design_plan()), detail_through=detail_through)


@pytest.mark.parametrize(
    ("detail_through", "week", "weeks"),
    [
        # A new plan's window ends at week 2. The review of week 1 enters week 3.
        (None, 1, [3]),
        (3, 2, [4]),
        # After a failed review, two weeks enter.
        (3, 3, [4, 5]),
        # After downtime, the weeks after the reviewed week, never weeks that have passed.
        (2, 6, [7, 8]),
        # Near the event, only the event week enters, and then none.
        (15, 15, [16]),
        (16, 15, []),
        (16, 16, []),
        # The plan has not started: week 0 of a plan that starts next Monday.
        (None, 0, []),
    ],
)
def test_the_weeks_after_the_window_enter_it_up_to_2_weeks_after_the_review(
    detail_through: int | None, week: int, weeks: list[int]
) -> None:
    assert list(entering_weeks(_event_plan(detail_through), week)) == weeks


def test_a_plan_that_starts_next_monday_has_no_week_to_review_yet() -> None:
    plan = replace(_event_plan(None), starts_on=day(3, 0))
    monday = reviewed_monday(_at(day(2, 6), 20, 5))

    assert week_of(plan.starts_on, monday) == 0
    assert list(entering_weeks(plan, week_of(plan.starts_on, monday))) == []
    # The manager skips a plan that has not started before it rolls one.
    assert roll_by(plan, monday) == -1


def test_no_week_enters_the_window_of_a_maintenance_plan() -> None:
    plan = replace(active(maintenance_plan()), event=None)

    assert list(entering_weeks(plan, 1)) == []
    assert list(entering_weeks(plan, 3)) == []


def _run(garmin_id: int, at: datetime, miles: float | None) -> Activity:
    meters = None if miles is None else miles * MILE_M
    return Activity(garmin_id, ActivityType.RUN, "Run", at, at.replace(tzinfo=UTC), 1800, meters)


def test_the_score_counts_the_sessions_completed_and_every_run_of_the_week() -> None:
    plan = active(design_plan())
    states = {
        day(1, 1): SessionState.COMPLETED,
        day(1, 2): SessionState.PARTIAL,
        day(1, 3): SessionState.MISSED,
    }
    plan = replace(
        plan,
        sessions=tuple(replace(s, state=states.get(s.on, s.state)) for s in plan.sessions),
        lifts=(replace(plan.lifts[0], state=SessionState.COMPLETED), *plan.lifts[1:]),
    )
    activities = [
        _run(1, _at(day(1, 1), 7), 5),
        _run(2, _at(day(1, 2), 7), 3),
        # An unplanned run on Friday, and a late run on Sunday night.
        _run(3, _at(day(1, 4), 7), 2),
        _run(4, _at(day(1, 6), 23, 30), 1.5),
        # A run with no distance, a strength activity, and runs of other weeks.
        _run(5, _at(day(1, 5), 7), None),
        replace(_run(6, _at(day(1, 0), 18), 4), type=ActivityType.STRENGTH),
        _run(7, _at(day(2, 0), 0, 10), 6),
        _run(8, _at(day(0, 6), 21), 6),
    ]

    score = week_score(plan, day(1, 0), activities)

    # Week 1 has 5 runs of 26 mi and 2 lifts. A partial run is not completed.
    assert replace(score, planned_m=0, done_m=0) == WeekScore(1, day(1, 0), 7, 2, 0, 0)
    assert score.planned_m == pytest.approx(26 * MILE_M)
    assert score.done_m == pytest.approx(11.5 * MILE_M)
    # Week 3 has only its skeleton row.
    assert week_score(plan, day(3, 0), activities) == WeekScore(3, day(3, 0), 0, 0, 0, 0)
    # The event has no session, but its run counts as done, so it counts as planned too.
    assert week_score(plan, day(16, 0), []).planned_m == pytest.approx(21_097.5)


def test_a_maintenance_plan_rolls_by_the_weeks_before_the_reviewed_week() -> None:
    plan = replace(active(maintenance_plan()), event=None)

    assert [roll_by(plan, day(n, 0)) for n in (1, 2, 3, 5)] == [0, 1, 2, 4]
    assert roll_by(plan, STARTS_ON) == 0
