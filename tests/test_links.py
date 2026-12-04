from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import permutations

import pytest

from run_app.links import link_sessions, rep_score, unplanned
from run_app.managers.links import LinkManager
from run_app.models import (
    Activity,
    ExerciseKey,
    HandMark,
    Lap,
    LiftExercise,
    LiftingSession,
    PaceZone,
    PaceZoneName,
    Plan,
    PlanKind,
    PlanState,
    RepScore,
    RepVerdict,
    RunSession,
    RunType,
    SessionState,
)
from run_app.plan import ZONE_OF
from tests.fakes import FakeActivityLookup, FakePlanBuildStore, FakePlanStore, a_run, a_strength
from tests.plans import HALF, MILE_M, STARTS_ON, day, design_plan, run

TODAY = day(1, 3)
"""Thursday of week 1."""
MON, TUE, WED = day(1, 0), day(1, 1), day(1, 2)
MARK = HandMark(38, datetime(2026, 12, 7, 19, tzinfo=UTC))


def ran(garmin_id: int, on: date, meters: float | None, hour: int = 6) -> Activity:
    """A run that started at `hour` local time, six hours behind UTC."""
    start = datetime.combine(on, time(hour))
    return replace(
        a_run(garmin_id, 1),
        started_at_local=start,
        started_at_utc=(start + timedelta(hours=6)).replace(tzinfo=UTC),
        distance_m=meters,
    )


def session(
    on: date, meters: float, run_type: RunType = RunType.EASY, text: str = ""
) -> RunSession:
    return RunSession(on, run_type, meters, ZONE_OF[run_type], text)


def lifting(on: date, sets: int, text: str = "") -> LiftingSession:
    """A lifting session of `sets` sets of goblet squats: 2.5 minutes a set."""
    return LiftingSession(on, (LiftExercise(ExerciseKey.GOBLET_SQUAT, sets, 8, 10),), text)


def links(
    runs: Sequence[RunSession],
    activities: Sequence[Activity],
    lifts: Sequence[LiftingSession] = (),
) -> set[tuple[int, date, float, str]]:
    """The links as (Garmin id, date, distance or 0, description). The result must be the same
    for every input order and with other session ids."""
    seen: list[set[tuple[int, date, float, str]]] = []
    for run_order in permutations(runs):
        for lift_order in permutations(lifts):
            for activity_order in permutations(activities):
                linked_runs, linked_lifts = link_sessions(
                    [replace(s, id=90 - i) for i, s in enumerate(run_order)],
                    [replace(s, id=50 - i) for i, s in enumerate(lift_order)],
                    activity_order,
                    TODAY,
                )
                seen.append(
                    {
                        (s.activity.garmin_id, s.on, s.distance_m, s.description)
                        for s in linked_runs
                        if s.activity is not None
                    }
                    | {
                        (s.activity.garmin_id, s.on, 0, s.description)
                        for s in linked_lifts
                        if s.activity is not None
                    }
                )
    assert all(found == seen[0] for found in seen)
    return seen[0]


def test_the_nearer_of_two_runs_links_and_the_other_is_unplanned() -> None:
    runs = [session(MON, 8000)]
    activities = [ran(1, MON, 7000), ran(2, MON, 8500)]
    assert links(runs, activities) == {(2, MON, 8000, "")}
    linked, lifts = link_sessions(runs, [], activities, TODAY)
    assert unplanned(activities, linked, lifts) == (activities[0],)


def test_the_nearer_of_two_sessions_gets_the_run() -> None:
    runs = [session(MON, 5000), session(MON, 8000, RunType.THRESHOLD)]
    assert links(runs, [ran(1, MON, 7500)]) == {(1, MON, 8000, "")}


def test_a_run_with_no_distance_links_last() -> None:
    runs = [session(MON, 8000)]
    assert links(runs, [ran(1, MON, None), ran(2, MON, 2000)]) == {(2, MON, 8000, "")}
    assert links(runs, [ran(1, MON, None)]) == {(1, MON, 8000, "")}


def test_a_tie_goes_to_the_earlier_run_then_the_lower_garmin_id() -> None:
    runs = [session(MON, 8000)]
    assert links(runs, [ran(1, MON, 8500, hour=18), ran(2, MON, 7500)]) == {(2, MON, 8000, "")}
    assert links(runs, [ran(3, MON, 8000), ran(4, MON, 8000)]) == {(3, MON, 8000, "")}


def test_a_tie_goes_to_the_longer_session_then_its_run_type_then_its_description() -> None:
    longer = [session(MON, 9000, RunType.THRESHOLD), session(MON, 7000)]
    assert links(longer, [ran(1, MON, 8000)]) == {(1, MON, 9000, "")}
    by_type = [session(MON, 8000, RunType.EASY, "z"), session(MON, 8000, RunType.THRESHOLD, "a")]
    assert links(by_type, [ran(1, MON, 8000)]) == {(1, MON, 8000, "z")}
    by_text = [session(MON, 8000, text="b"), session(MON, 8000, text="a")]
    assert links(by_text, [ran(1, MON, 8000)]) == {(1, MON, 8000, "a")}


def test_the_nearest_lifting_session_gets_the_strength_activity_and_a_tie_the_longer() -> None:
    lifts = [lifting(MON, 15, "a"), lifting(MON, 30, "b")]
    assert links([], [a_strength(1, MON, 35)], lifts) == {(1, MON, 0, "a")}
    tie = [lifting(MON, 12, "a"), lifting(MON, 20, "z")]
    assert links([], [a_strength(1, MON, 40)], tie) == {(1, MON, 0, "z")}
    by_text = [lifting(MON, 16, "b"), lifting(MON, 16, "a")]
    assert links([], [a_strength(1, MON, 40)], by_text) == {(1, MON, 0, "a")}


def test_a_run_links_to_the_run_session_and_a_strength_activity_to_the_lift() -> None:
    runs, lifts = [session(MON, 8000)], [lifting(MON, 10)]
    linked_runs, linked_lifts = link_sessions(runs, lifts, [ran(1, MON, 8000)], TODAY)
    assert linked_runs[0].activity is not None
    assert (linked_lifts[0].activity, linked_lifts[0].state) == (None, SessionState.MISSED)
    both = link_sessions(runs, lifts, [a_strength(2, MON, 20), ran(1, MON, 8000)], TODAY)
    assert [s.activity.garmin_id for s in (*both[0], *both[1]) if s.activity] == [1, 2]
    assert both[1][0].state is SessionState.COMPLETED


def test_a_strength_activity_never_links_to_a_run_and_a_run_never_to_a_lift() -> None:
    assert links([session(MON, 8000)], [a_strength(1, MON, 40)]) == set()
    assert links([], [ran(1, MON, 8000)], [lifting(MON, 10)]) == set()


def test_a_run_links_on_its_local_date() -> None:
    runs = [session(MON, 8000), session(TUE, 8000)]
    late = ran(1, MON, 8000, hour=22)
    assert late.started_at_utc.date() == TUE
    assert links(runs, [late]) == {(1, MON, 8000, "")}


def test_a_race_session_links_to_a_run() -> None:
    runs = [session(MON, 10_000, RunType.RACE, "City 10K")]
    assert links(runs, [ran(1, MON, 10_050)]) == {(1, MON, 10_000, "City 10K")}


def test_a_run_well_short_of_the_plan_is_partial() -> None:
    runs = [
        run(MON, RunType.LONG, 9),
        session(TUE, 10_000),
        session(WED, 10_000),
        session(TODAY, 10_000),
    ]
    activities = [ran(1, MON, 7.1 * MILE_M), ran(2, TUE, 8000), ran(3, WED, 7999)]
    activities.append(ran(4, TODAY, None))
    linked, _ = link_sessions(runs, [], activities, TODAY)
    assert [s.state for s in linked] == [
        SessionState.PARTIAL,
        SessionState.COMPLETED,
        SessionState.PARTIAL,
        SessionState.COMPLETED,
    ]


def test_a_session_with_no_activity_is_missed_after_its_day() -> None:
    runs = [session(WED, 8000), session(TODAY, 8000), session(TUE, 8000)]
    linked, _ = link_sessions(runs, [], [ran(1, TUE, 8000)], TODAY)
    assert [s.state for s in linked] == [
        SessionState.MISSED,
        SessionState.PLANNED,
        SessionState.COMPLETED,
    ]
    late, _ = link_sessions(linked, [], [ran(1, TUE, 8000), ran(2, WED, 8000)], TODAY)
    assert late[0].state is SessionState.COMPLETED


def test_a_link_or_state_that_a_session_holds_already_does_not_count() -> None:
    stale = replace(session(MON, 8000), state=SessionState.COMPLETED, activity=ran(1, MON, 8000))
    future = replace(session(TODAY, 8000), state=SessionState.COMPLETED)
    linked, _ = link_sessions([stale, future], [], [], TODAY)
    assert [(s.activity, s.state) for s in linked] == [
        (None, SessionState.MISSED),
        (None, SessionState.PLANNED),
    ]


def test_a_skipped_session_stays_skipped_until_an_activity_links() -> None:
    runs = [replace(session(day, 8000), state=SessionState.SKIPPED) for day in (MON, TUE, TODAY)]
    linked, _ = link_sessions(runs, [], [ran(1, TUE, 8000)], TODAY)
    assert [s.state for s in linked] == [
        SessionState.SKIPPED,
        SessionState.COMPLETED,
        SessionState.SKIPPED,
    ]


def test_a_marked_lift_takes_the_strength_activity_and_counts_once() -> None:
    marked = replace(lifting(MON, 10), state=SessionState.COMPLETED, mark=MARK)
    _, alone = link_sessions([], [marked], [], TODAY)
    assert (alone[0].state, alone[0].mark) == (SessionState.COMPLETED, MARK)
    strength = a_strength(1, MON, 40)
    runs, lifts = link_sessions([], [marked], [strength], TODAY)
    assert (lifts[0].activity, lifts[0].state, lifts[0].mark) == (
        strength,
        SessionState.COMPLETED,
        MARK,
    )
    assert unplanned([strength], runs, lifts) == ()


def test_a_run_on_a_day_with_no_session_is_unplanned() -> None:
    activities = [ran(1, MON, 8000), ran(2, TUE, 5000)]
    runs, lifts = link_sessions([session(MON, 8000)], [], activities, TODAY)
    assert unplanned(activities, runs, lifts) == (activities[1],)


def test_linking_its_own_output_again_changes_nothing() -> None:
    runs = [session(MON, 8000), session(TUE, 8000), session(TODAY, 5000)]
    lifts = [replace(lifting(MON, 10), mark=MARK), lifting(TUE, 10)]
    activities = [ran(1, MON, 6000), a_strength(2, MON, 25), ran(3, WED, 4000)]
    once = link_sessions(runs, lifts, activities, TODAY)
    assert link_sessions(*once, activities, TODAY) == once


def _store(state: PlanState = PlanState.ACTIVE) -> FakePlanStore:
    """The design plan with ids: runs from 100 and lifts from 150. Week 1 has runs from Tuesday
    to Thursday and on Saturday and Sunday, and lifts on Monday and Friday."""
    proposal = design_plan()
    runs = tuple(replace(s, id=100 + i) for i, s in enumerate(proposal.sessions))
    lifts = tuple(replace(s, id=150 + i) for i, s in enumerate(proposal.lifts))
    plan = Plan(1, PlanKind.EVENT, state, HALF, STARTS_ON, 0, proposal.weeks, runs, MARK.at)
    return FakePlanStore(FakePlanBuildStore(), replace(plan, lifts=lifts))


def _states(plans: FakePlanStore) -> list[SessionState]:
    plan = plans.get(1)
    assert plan is not None
    return [s.state for s in (*plan.sessions[:5], *plan.lifts)]


THRESHOLD = PaceZone(PaceZoneName.THRESHOLD, slow_s_per_km=280.0, fast_s_per_km=270.0)


@pytest.mark.parametrize(
    ("timer_s", "score"),
    [
        (270.0, RepScore(RepVerdict.IN_ZONE, 0.0)),
        (280.0, RepScore(RepVerdict.IN_ZONE, 0.0)),
        (269.0, RepScore(RepVerdict.FAST, 1.0)),
        (286.0, RepScore(RepVerdict.SLOW, 6.0)),
    ],
    ids=["fast bound", "slow bound", "1 s/km fast", "6 s/km slow"],
)
def test_a_rep_is_in_zone_from_bound_to_bound_and_otherwise_off_by_the_nearer_bound(
    timer_s: float, score: RepScore
) -> None:
    assert rep_score(Lap(timer_s, 1000.0), THRESHOLD) == score


def test_a_lap_with_no_distance_or_no_time_gets_no_score() -> None:
    assert rep_score(Lap(60.0, 0.0), THRESHOLD) is None
    assert rep_score(Lap(0.0, 1000.0), THRESHOLD) is None


def test_the_manager_links_and_saves_only_the_sessions_that_changed() -> None:
    plans = _store()
    # A run on Monday, a lifting day, does not take the lift. Wednesday's run is well short.
    activities = FakeActivityLookup(
        ran(1, MON, 8000), ran(2, TUE, 5 * MILE_M), ran(3, WED, 3 * MILE_M), a_strength(4, MON, 40)
    )
    manager = LinkManager(plans, activities, today=lambda: TODAY)

    manager.link()
    manager.link()

    planned, done = SessionState.PLANNED, SessionState.COMPLETED
    assert _states(plans) == [done, SessionState.PARTIAL, planned, planned, planned, done, planned]
    [(runs, lifts)] = plans.saved_links
    assert [s.id for s in (*runs, *lifts)] == [100, 101, 150]


def test_the_manager_does_nothing_with_no_active_plan() -> None:
    plans = _store(PlanState.PENDING)

    LinkManager(plans, FakeActivityLookup(ran(1, TUE, 8000)), today=lambda: TODAY).link()

    assert plans.saved_links == []


def test_after_downtime_one_link_misses_every_past_session() -> None:
    plans = _store()

    LinkManager(plans, FakeActivityLookup(), today=lambda: day(2, 0)).link()

    assert _states(plans) == [SessionState.MISSED] * 7
    assert len(plans.saved_links) == 1
