from dataclasses import replace
from datetime import date, timedelta

import pytest

from run_app.models import PaceZoneName, RunType, SessionState
from run_app.plan import (
    plan_start,
    replan_day,
    split_on,
    tune_up_sessions,
    week_count,
    week_of,
    with_tune_ups,
)
from tests.plans import RACE_A, RACE_B, STARTS_ON, active, day, design_plan, race, tune_up_context


@pytest.mark.parametrize(
    ("today", "start"),
    [
        (date(2026, 12, 4), date(2026, 12, 7)),
        (date(2026, 12, 6), date(2026, 12, 7)),
        (date(2026, 12, 7), date(2026, 12, 14)),
    ],
)
def test_a_plan_starts_the_next_monday(today: date, start: date) -> None:
    assert plan_start(today) == start


@pytest.mark.parametrize("today", [date(2026, 12, 4), date(2026, 12, 7)])
def test_an_event_16_weeks_away_gives_16_weeks(today: date) -> None:
    starts_on = plan_start(today)

    assert week_count(starts_on, today + timedelta(weeks=16)) == 16


def test_the_event_week_is_the_last_week() -> None:
    starts_on = date(2026, 12, 7)
    sunday = date(2027, 3, 28)

    assert week_count(starts_on, sunday) == 16
    assert week_count(starts_on, sunday - timedelta(days=6)) == 16
    assert week_of(starts_on, sunday) == 16
    assert week_of(starts_on, starts_on) == 1


def test_the_tune_up_races_are_fixed_sessions_from_the_first_week() -> None:
    event = tune_up_context().event
    assert event is not None

    sessions = with_tune_ups(design_plan(), event, STARTS_ON, 2).sessions

    [race_b] = [s for s in sessions if s.run_type == RunType.RACE]
    assert (race_b, race_b.pace_zone) == (race(RACE_B), PaceZoneName.THRESHOLD)
    assert [s.on for s in sessions] == sorted(s.on for s in sessions)
    assert len(tune_up_sessions(event, STARTS_ON, 1)) == 2
    assert with_tune_ups(design_plan(), None, STARTS_ON, 1) == design_plan()
    # A replan places the races from its first day, the day of race A included.
    assert tune_up_sessions(event, STARTS_ON, 1, RACE_A.run_on) == tuple(
        sorted((race(RACE_A), race(RACE_B)), key=lambda s: s.on)
    )
    assert tune_up_sessions(event, STARTS_ON, 1, RACE_B.run_on + timedelta(days=1)) == ()


def test_a_replan_starts_today_unless_a_session_of_today_stays() -> None:
    plan = active(design_plan())
    thursday = day(1, 3)

    assert replan_day(plan, thursday) == thursday
    assert replan_day(plan, STARTS_ON - timedelta(days=3)) == STARTS_ON
    done = tuple(
        replace(s, state=SessionState.COMPLETED) if s.on == thursday else s for s in plan.sessions
    )
    assert replan_day(replace(plan, sessions=done), thursday) == thursday + timedelta(days=1)


def test_a_replan_keeps_the_days_before_its_first_day_and_the_weeks_before_its_week() -> None:
    plan = active(design_plan())
    kept, rest = split_on(plan, day(2, 3))

    assert [w.number for w in kept.weeks] == [1]
    assert [w.number for w in rest.weeks] == list(range(2, 17))
    assert max(s.on for s in kept.sessions) == day(2, 2)
    assert min(s.on for s in rest.sessions) == day(2, 3)
    assert len(kept.sessions) + len(rest.sessions) == len(plan.sessions)
    assert kept.lifts == plan.lifts
