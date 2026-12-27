from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import permutations

import pytest

from run_app.errors import (
    ActivityNotFoundError,
    HevyWorkoutNotFoundError,
    LinkNotChangeableError,
    SessionNotFoundError,
)
from run_app.guardrails import check
from run_app.hevy import DoneExercise, DoneSet, HevyTemplate, HevyWorkout, RoutineSlot
from run_app.links import (
    choose_link,
    link_preview,
    link_sessions,
    plan_week,
    rep_score,
    unplanned,
)
from run_app.managers.links import LinkManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Activity,
    ActivityMove,
    AdjustedSession,
    BodyPart,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    ExerciseKey,
    HandMark,
    Lap,
    LiftExercise,
    LiftingSession,
    LinkChoices,
    LinkPreview,
    Niggle,
    PaceZone,
    PaceZoneName,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    RepScore,
    RepVerdict,
    RunSession,
    RunType,
    SessionChange,
    SessionState,
    Side,
)
from run_app.niggles import niggled
from run_app.plan import ZONE_OF
from run_app.recovery import recovery_block
from run_app.workout_links import WorkoutChoices
from run_app.workouts import compare
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentStore,
    FakeDisruptions,
    FakeHevyWorkouts,
    FakeNiggles,
    FakePlanBuildStore,
    FakePlanStore,
    FakeReplacedMeanwhilePlanStore,
    FakeResultStore,
    FakeSettingsStore,
    FakeSickStore,
    a_run,
    a_strength,
    a_workout,
)
from tests.plans import (
    HALF,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    STARTS_ON,
    ZONES,
    context,
    day,
    design_plan,
    run,
)
from tests.test_disruptions import HALF_RESULT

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


@pytest.mark.parametrize(
    ("excused_through", "wednesday"),
    [
        (None, SessionState.MISSED),
        (WED, SessionState.SKIPPED),
        (TUE, SessionState.MISSED),
        (day(1, 6), SessionState.SKIPPED),
    ],
    ids=["not excused", "excused through its day", "excused the day before", "excused ahead"],
)
def test_a_session_with_no_activity_is_missed_after_its_day_unless_excused(
    excused_through: date | None, wednesday: SessionState
) -> None:
    runs = [session(WED, 8000), session(TODAY, 8000), session(TUE, 8000)]
    linked, _ = link_sessions(runs, [], [ran(1, TUE, 8000)], TODAY, excused_through=excused_through)
    assert [s.state for s in linked] == [wednesday, SessionState.PLANNED, SessionState.COMPLETED]
    # A run that syncs late completes it, skipped or missed.
    late, _ = link_sessions(
        linked, [], [ran(1, TUE, 8000), ran(2, WED, 8000)], TODAY, excused_through=excused_through
    )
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
    manual = replace(session(WED, 9000), activity=ran(4, WED, 3000), manual_link=True)
    runs = [session(MON, 8000), session(TUE, 8000), session(TODAY, 5000), manual]
    lifts = [replace(lifting(MON, 10), mark=MARK), lifting(TUE, 10)]
    activities = [ran(1, MON, 6000), a_strength(2, MON, 25), ran(3, WED, 4000), ran(4, WED, 3000)]
    activities.append(ran(5, TUE, 8000))
    once = link_sessions(runs, lifts, activities, TODAY, {5})
    assert link_sessions(*once, activities, TODAY, {5}) == once
    assert [(s.manual_link, s.state) for s in once[0][1:]] == [
        (False, SessionState.MISSED),
        (False, SessionState.PLANNED),
        (True, SessionState.PARTIAL),
    ]


def manual(s: RunSession, activity: Activity) -> RunSession:
    return replace(s, activity=activity, manual_link=True)


def test_a_manual_link_keeps_a_farther_run_and_the_nearer_one_links_elsewhere_or_not() -> None:
    far, near = ran(1, MON, 5000), ran(2, MON, 8000)
    runs = [manual(session(MON, 8000), far), session(MON, 5000)]
    assert links(runs, [far, near]) == {(1, MON, 8000, ""), (2, MON, 5000, "")}
    alone, _ = link_sessions(runs[:1], [], [far, near], TODAY)
    assert (alone[0].activity, alone[0].manual_link) == (far, True)
    assert unplanned([far, near], alone, []) == (near,)


def test_a_manual_link_takes_its_activity_again_from_the_synced_activities() -> None:
    runs = [manual(session(MON, 10_000), ran(1, MON, 7000))]
    linked, _ = link_sessions(runs, [], [ran(1, MON, 9000)], TODAY)
    assert linked[0].activity == ran(1, MON, 9000)
    assert linked[0].state is SessionState.COMPLETED
    kept, _ = link_sessions(runs, [], [], TODAY)
    assert (kept[0].activity, kept[0].state) == (ran(1, MON, 7000), SessionState.PARTIAL)


def test_a_manual_session_whose_activity_is_gone_links_automatically() -> None:
    runs = [replace(session(MON, 8000), manual_link=True)]
    linked, _ = link_sessions(runs, [], [ran(1, MON, 8000)], TODAY)
    assert (linked[0].activity, linked[0].manual_link) == (ran(1, MON, 8000), False)
    alone, _ = link_sessions(runs, [], [], TODAY)
    assert (alone[0].activity, alone[0].manual_link) == (None, False)


def test_a_removed_run_stays_unplanned_and_its_session_takes_another_run_of_its_day() -> None:
    runs = [session(MON, 8000)]
    alone, _ = link_sessions(runs, [], [ran(1, MON, 8000)], TODAY, {1})
    assert (alone[0].activity, alone[0].state) == (None, SessionState.MISSED)
    other, _ = link_sessions(runs, [], [ran(1, MON, 8000), ran(2, MON, 3000)], TODAY, {1})
    assert other[0].activity == ran(2, MON, 3000)
    kept, _ = link_sessions(
        [manual(runs[0], ran(1, MON, 8000))], [], [ran(1, MON, 8000)], TODAY, {1}
    )
    assert kept[0].activity == ran(1, MON, 8000)


def test_a_manual_link_fixes_the_greedy_pairing_of_two_runs_on_one_day() -> None:
    short, long = replace(session(MON, 5 * MILE_M), id=1), replace(session(MON, 10 * MILE_M), id=2)
    activities = [ran(1, MON, 7.6 * MILE_M), ran(2, MON, 12.6 * MILE_M)]
    greedy, _ = link_sessions([short, long], [], activities, TODAY)
    assert [(s.activity, s.state) for s in greedy] == [
        (activities[1], SessionState.COMPLETED),
        (activities[0], SessionState.PARTIAL),
    ]
    runs, lifts, removed = choose_link(greedy, [], activities[0], 1, frozenset())
    fixed, _ = link_sessions(runs, lifts, activities, TODAY, removed)
    assert [(s.activity, s.state, s.manual_link) for s in fixed] == [
        (activities[0], SessionState.COMPLETED, True),
        (activities[1], SessionState.COMPLETED, False),
    ]


def relink(
    runs: Sequence[RunSession],
    lifts: Sequence[LiftingSession],
    activities: Sequence[Activity],
    choice: tuple[int, int | None],
    removed: frozenset[int] = frozenset(),
) -> tuple[tuple[RunSession, ...], tuple[LiftingSession, ...], frozenset[int]]:
    """Link the sessions, apply the runner's choice (Garmin id, session id or None), and link
    them again."""
    garmin_id, session_id = choice
    activity = next(a for a in activities if a.garmin_id == garmin_id)
    linked = link_sessions(runs, lifts, activities, TODAY, removed)
    chosen_runs, chosen_lifts, chosen = choose_link(*linked, activity, session_id, removed)
    return (*link_sessions(chosen_runs, chosen_lifts, activities, TODAY, chosen), chosen)


def test_a_removed_link_makes_the_session_missed_after_its_day_and_planned_until_then() -> None:
    runs = [replace(session(WED, 8000), id=1), replace(session(TODAY, 8000), id=2)]
    activities = [ran(1, WED, 8000), ran(2, TODAY, 8000)]
    linked, _, removed = relink(runs, [], activities, (1, None))
    assert [(s.activity, s.state) for s in linked] == [
        (None, SessionState.MISSED),
        (activities[1], SessionState.COMPLETED),
    ]
    assert removed == {1}
    linked, _, removed = relink(runs, [], activities, (2, None), removed)
    assert [s.state for s in linked] == [SessionState.MISSED, SessionState.PLANNED]
    assert removed == {1, 2}
    linked, _, removed = relink(runs, [], activities, (1, 1), removed)
    assert (linked[0].activity, linked[0].manual_link, removed) == (activities[0], True, {2})


def test_a_removed_link_on_a_marked_lift_keeps_it_completed() -> None:
    lifts = [replace(lifting(MON, 10), id=1, mark=MARK)]
    strength = a_strength(1, MON, 25)
    _, linked, _ = relink([], lifts, [strength], (1, None))
    assert (linked[0].activity, linked[0].state) == (None, SessionState.COMPLETED)


def test_the_preview_of_a_removal_lists_the_unplanned_activity_and_the_missed_session() -> None:
    runs = [replace(session(WED, 8000), id=1)]
    activity = ran(1, WED, 8000)
    before, _ = link_sessions(runs, [], [activity], TODAY)
    after, _, _ = relink(runs, [], [activity], (1, None))
    assert link_preview(before, [], after, [], activity) == LinkPreview(
        (ActivityMove(activity, None),), (SessionChange(before[0], after[0]),)
    )
    assert after[0].state is SessionState.MISSED


def test_the_preview_of_a_move_to_a_held_session_lists_the_displaced_activity() -> None:
    runs = [replace(session(MON, 5000), id=1), replace(session(MON, 8000), id=2)]
    five, eight, other = ran(5, MON, 5000), ran(8, MON, 8000), ran(9, MON, 4000)
    before, _ = link_sessions(runs, [], [five, eight], TODAY)
    after, _, _ = relink(runs, [], [five, eight], (5, 2))
    back, _, _ = relink(after, [], [five, eight], (5, 1))
    assert [(s.activity, s.manual_link) for s in back] == [(five, True), (eight, False)]
    assert link_preview(before, [], after, [], five) == LinkPreview(
        (ActivityMove(five, after[1]), ActivityMove(eight, after[0])),
        (SessionChange(before[0], after[0]), SessionChange(before[1], after[1])),
    )
    alone = [runs[1]]
    before, _ = link_sessions(alone, [], [eight, other], TODAY)
    after, _, _ = relink(alone, [], [eight, other], (9, 2))
    preview = link_preview(before, [], after, [], other)
    assert preview.activities == (ActivityMove(other, after[0]), ActivityMove(eight, None))


def test_an_unchanged_choice_gives_an_empty_preview() -> None:
    runs = [replace(session(MON, 8000), id=1)]
    activities = [ran(1, MON, 8000), ran(2, TUE, 8000)]
    once, _, removed = relink(runs, [], activities, (1, 1))
    again, _, _ = relink(once, [], activities, (1, 1), removed)
    assert link_preview(once, [], again, [], activities[0]) == LinkPreview((), ())
    unplanned_once, _, removed = relink(runs, [], activities, (2, None))
    unplanned_again, _, _ = relink(unplanned_once, [], activities, (2, None), removed)
    assert link_preview(unplanned_once, [], unplanned_again, [], activities[1]) == LinkPreview(
        (), ()
    )


def test_the_plan_week_of_an_activity_is_by_its_local_date() -> None:
    assert plan_week(STARTS_ON, ran(1, day(2, 6), 8000, hour=22)) == 2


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
    manager = LinkManager(plans, activities, today=lambda: TODAY, now=lambda: MARK.at)

    manager.link()
    manager.link()

    planned, done = SessionState.PLANNED, SessionState.COMPLETED
    assert _states(plans) == [done, SessionState.PARTIAL, planned, planned, planned, done, planned]
    [(runs, lifts)] = plans.saved_links
    assert [s.id for s in (*runs, *lifts)] == [100, 101, 150]


def test_the_manager_stores_the_hevy_workout_of_a_lift_once_and_a_deletion_reopens_it() -> None:
    """Friday's routine, done on Monday of its week, links to Friday's lift."""
    plans = _store()
    hevy = FakeHevyWorkouts(a_workout("w1", datetime.combine(MON, time(18), UTC), 40, "r1"))
    hevy.slots = {"r1": RoutineSlot(day(1, 4), 0)}
    manager = LinkManager(
        plans, FakeActivityLookup(), today=lambda: TODAY, now=lambda: MARK.at, workouts=hevy, tz=UTC
    )

    manager.link()
    manager.link()

    def lifts() -> list[tuple[str | None, SessionState]]:
        plan = plans.get(1)
        assert plan is not None
        return [(s.hevy_workout_id, s.state) for s in plan.lifts[:2]]

    assert lifts() == [(None, SessionState.MISSED), ("w1", SessionState.COMPLETED)]
    assert len(plans.saved_links) == 1
    hevy.known = []
    manager.link()
    assert lifts() == [(None, SessionState.MISSED), (None, SessionState.PLANNED)]


def _hevy_manager(
    plans: FakePlanStore, *starts: date, activities: Sequence[Activity] = ()
) -> tuple[LinkManager, FakeHevyWorkouts]:
    """A link manager with a 40-minute Hevy workout `w<n>` at 18:00 UTC on each date."""
    hevy = FakeHevyWorkouts(
        *(
            a_workout(f"w{i}", datetime.combine(on, time(18), UTC), 40)
            for i, on in enumerate(starts)
        )
    )
    hevy.unplanned = plans.unplanned_workouts.keys()  # the removals that the plan store holds
    lookup = FakeActivityLookup(*activities)
    manager = LinkManager(
        plans, lookup, today=lambda: TODAY, now=lambda: MARK.at, workouts=hevy, tz=UTC
    )
    return manager, hevy


def test_a_hevy_workout_of_a_strength_activity_linked_by_hand_moves_only_with_it() -> None:
    """Monday's strength activity is linked by hand to Monday's lift: the Hevy workout of the
    same session may not go to Friday's lift, or the one session would complete two."""
    plans = _store()
    plan = plans.get(1)
    assert plan is not None
    held = replace(plan.lifts[0], activity=a_strength(9, MON, 40), manual_link=True)
    plans.plans[0] = replace(plan, lifts=(held, *plan.lifts[1:]))
    manager, hevy = _hevy_manager(plans)
    hevy.known = [a_workout("w0", datetime.combine(MON, time(23), UTC), 40)]
    manager.link()

    with pytest.raises(LinkNotChangeableError, match=r"linked to Monday's session\. Change"):
        manager.change_workout("w0", 151)
    manager.change_workout("w0", 150)
    assert _hevy_lifts(plans)[0] == ("w0", DONE, True)


def test_a_strength_activity_of_a_hevy_workout_linked_by_hand_moves_only_with_it() -> None:
    """The reverse: Monday's Hevy workout is linked by hand to Friday's lift, so the strength
    activity of the same session may not go to Monday's lift. The preview refuses too."""
    plans = _store()
    manager, hevy = _hevy_manager(plans, activities=[a_strength(9, MON, 40)])
    hevy.known = [a_workout("w0", datetime.combine(MON, time(23), UTC), 40)]
    manager.change_workout("w0", 151)
    saved = (len(plans.saved_links), plans.get(1))

    for attempt in (manager.preview, manager.change):
        with pytest.raises(LinkNotChangeableError, match=r"Hevy workout is linked to Friday's"):
            attempt(9, 150)
    assert (len(plans.saved_links), plans.get(1)) == saved


def _hevy_lifts(plans: FakePlanStore) -> list[tuple[str | None, SessionState, bool]]:
    plan = plans.get(1)
    assert plan is not None
    return [(s.hevy_workout_id, s.state, s.hevy_manual_link) for s in plan.lifts[:2]]


def test_a_hevy_workout_linked_by_hand_stays_through_later_links() -> None:
    """Monday's workout links by date to Monday's lift; the runner moves it to Friday's."""
    plans = _store()
    manager, _ = _hevy_manager(plans, MON)
    manager.link()

    preview = manager.change_workout("w0", 151)
    saves = len(plans.saved_links)
    manager.link()
    manager.link()

    assert [(m.workout.id, m.session and m.session.id) for m in preview.workouts] == [("w0", 151)]
    assert [(c.after.id, c.after.state) for c in preview.sessions] == [
        (150, SessionState.MISSED),
        (151, SessionState.COMPLETED),
    ]
    assert len(plans.saved_links) == saves
    assert _hevy_lifts(plans) == [(None, MISSED, False), ("w0", DONE, True)]


def test_a_removed_hevy_link_stays_removed_until_the_runner_links_it_again() -> None:
    plans = _store()
    manager, _ = _hevy_manager(plans, MON)
    manager.link()

    preview = manager.change_workout("w0", None)
    manager.link()  # the fake Hevy store reads the removal from the plan store

    assert [(m.workout.id, m.session) for m in preview.workouts] == [("w0", None)]
    assert plans.unplanned_workouts == {"w0": MARK.at}
    assert _hevy_lifts(plans) == [(None, MISSED, False), (None, PLANNED, False)]
    manager.change_workout("w0", 150)
    assert (plans.unplanned_workouts, _hevy_lifts(plans)[0]) == ({}, ("w0", DONE, True))


@pytest.mark.parametrize("by", ["hand", "job"])
def test_a_lift_planned_again_inside_an_open_niggle_comes_back_without_its_banned_exercises(
    by: str,
) -> None:
    """Friday's routine, done on Monday, completes Friday's lift. When the workout's link is
    removed by hand, or the workout is deleted in Hevy, the lift is planned again without the
    exercises that the open Achilles niggle bans."""
    plans = _store()
    hevy = FakeHevyWorkouts(a_workout("w1", datetime.combine(MON, time(18), UTC), 40, "r1"))
    hevy.slots = {"r1": RoutineSlot(day(1, 4), 0)}
    hevy.unplanned = plans.unplanned_workouts.keys()
    achilles = Niggle(MON, BodyPart.ACHILLES, Side.LEFT, 3, 1)
    manager = LinkManager(
        plans,
        FakeActivityLookup(),
        today=lambda: TODAY,
        now=lambda: MARK.at,
        workouts=hevy,
        tz=UTC,
        niggles=HardInputs(FakeDisruptions(), lambda: TODAY, FakeNiggles(achilles)),
        zones=PaceZoneManager(
            FakeResultStore(HALF_RESULT), FakeActivityLookup(), lambda: TODAY, lambda: MARK.at
        ),
        settings=SettingsManager(FakeSettingsStore()),
    )
    manager.link()
    assert _hevy_lifts(plans)[1] == ("w1", DONE, False)

    if by == "hand":
        manager.change_workout("w1", None)
    else:
        hevy.known = []
        manager.link()

    plan = plans.get(1)
    assert plan is not None
    friday = plan.lifts[1]
    assert (friday.state, friday.hevy_workout_id) == (PLANNED, None)
    assert [e.exercise for e in friday.exercises] == [
        ExerciseKey.SIDE_PLANK,
        ExerciseKey.DUMBBELL_ROW,
    ]
    assert {e.exercise for e in friday.ruled_out} == {
        ExerciseKey.REVERSE_LUNGE,
        ExerciseKey.SINGLE_LEG_CALF_RAISE,
    }


def _sick_monday(
    plans: FakePlanStore, workout_on: date, *activities: Activity
) -> tuple[LinkManager, FakeHevyWorkouts]:
    """Sick since Monday and still sick: Monday's lift is stored skipped, as the daily skip left
    it. The manager reads the sick entry as every plan change does, up to today. `w0` is a Hevy
    workout on `workout_on`."""
    plan = plans.get(1)
    assert plan is not None
    plans.plans[0] = replace(
        plan, lifts=(replace(plan.lifts[0], state=SessionState.SKIPPED), *plan.lifts[1:])
    )
    sick = HardInputs(
        FakeDisruptions(Disruption(MON, None, DisruptionMode.SICK)), lambda: TODAY, FakeNiggles()
    )
    _, hevy = _hevy_manager(plans, workout_on)
    manager = LinkManager(
        plans,
        FakeActivityLookup(*activities),
        today=lambda: TODAY,
        now=lambda: MARK.at,
        disruptions=sick,
        workouts=hevy,
        tz=UTC,
    )
    return manager, hevy


def test_a_lift_of_a_sick_day_done_in_hevy_completes_and_is_skipped_again_without_it() -> None:
    """The open sick entry excuses Monday, so a lost link leaves the lift skipped, not missed."""
    plans = _store()
    manager, hevy = _sick_monday(plans, MON)

    manager.link()
    assert _hevy_lifts(plans)[0] == ("w0", DONE, False)
    hevy.known = []  # deleted in Hevy
    manager.link()
    assert _hevy_lifts(plans)[0] == (None, SessionState.SKIPPED, False)

    plans = _store()
    manager, _ = _sick_monday(plans, MON)
    manager.link()
    manager.change_workout("w0", None)  # the link removed by hand
    assert _hevy_lifts(plans)[0] == (None, SessionState.SKIPPED, False)


@pytest.mark.parametrize("mode", [DisruptionMode.OFF, DisruptionMode.REDUCED])
def test_a_lift_forced_into_a_disruption_stays_planned_until_it_loses_a_link(
    mode: DisruptionMode,
) -> None:
    plans = _store()
    plan = plans.plans[0]
    lift = plan.lifts[0]
    trip = FakeDisruptions(Disruption(lift.on, lift.on, mode, 1, "Trip"))
    log = FakeAdjustmentStore(plans)
    moves = FakeSickStore(plans, log)
    hevy = FakeHevyWorkouts()

    def link() -> SessionState:
        LinkManager(
            plans,
            FakeActivityLookup(),
            today=lambda: lift.on,
            now=lambda: MARK.at,
            disruptions=trip,
            moves=moves,
            workouts=hevy,
        ).link()
        return plans.plans[0].lifts[0].state

    # The runner forces the lift from the day before.
    before = replace(lift, on=lift.on - timedelta(days=1))
    plans.plans[0] = replace(plan, lifts=(before, *plan.lifts[1:]))
    log.move(1, AdjustedSession(before, lift), "Forced", MARK.at)
    assert link() is PLANNED
    # A range that is saved after the move may hold a done lift: without its link it is skipped.
    done = replace(lift, state=DONE, hevy_workout_id="gone")
    plans.plans[0] = replace(plans.plans[0], lifts=(done, *plan.lifts[1:]))
    assert link() is SessionState.SKIPPED


def test_a_hand_link_to_a_lift_of_a_sick_day_is_allowed_for_hevy_as_for_garmin() -> None:
    """Tuesday's strength activity and Hevy workout link to no lift on their own. By hand, each
    completes Monday's skipped lift of a sick day, and its removal skips the lift again."""
    garmin = _store()
    manager, _ = _sick_monday(garmin, TUE, a_strength(9, TUE, 40))
    manager.link()
    manager.change(9, 150)
    plan = garmin.get(1)
    assert plan is not None
    assert (plan.lifts[0].state, plan.lifts[0].manual_link) == (DONE, True)
    manager.change(9, None)
    plan = garmin.get(1)
    assert plan is not None
    assert plan.lifts[0].state is SessionState.SKIPPED

    hevy = _store()
    manager, _ = _sick_monday(hevy, TUE)
    manager.link()
    assert _hevy_lifts(hevy)[0] == (None, SessionState.SKIPPED, False)
    manager.change_workout("w0", 150)
    assert _hevy_lifts(hevy)[0] == ("w0", DONE, True)
    manager.change_workout("w0", None)
    assert _hevy_lifts(hevy)[0] == (None, SessionState.SKIPPED, False)


def test_the_preview_of_a_hevy_link_is_what_the_change_stores_and_writes_nothing() -> None:
    plans = _store()
    manager, _ = _hevy_manager(plans, MON, day(1, 4))
    manager.link()
    before, saves = plans.get(1), len(plans.saved_links)

    preview = manager.preview_workout("w0", 151)

    assert (plans.get(1), len(plans.saved_links), plans.unplanned_workouts) == (before, saves, {})
    # Friday's own workout goes back to the automatic link, and no other lift is on its date.
    assert [(m.workout.id, m.session and m.session.id) for m in preview.workouts] == [
        ("w0", 151),
        ("w1", None),
    ]
    assert preview == manager.change_workout("w0", 151)


@pytest.mark.parametrize(
    ("start", "session_id", "error"),
    [
        (day(2, 0), 150, LinkNotChangeableError("Pick a session in the week")),
        (MON, 100, LinkNotChangeableError("A Hevy workout links to a lifting session")),
        (STARTS_ON - timedelta(days=1), None, LinkNotChangeableError("not in the active plan")),
        (MON, 999, SessionNotFoundError()),
    ],
    ids=["other week", "run", "before", "no session"],
)
def test_a_hevy_link_change_that_does_not_fit_is_refused_and_writes_nothing(
    start: date, session_id: int | None, error: Exception
) -> None:
    plans = _store()
    manager, _ = _hevy_manager(plans, start)
    before = plans.get(1)

    with pytest.raises(type(error), match=str(error) or None):
        manager.preview_workout("w0", session_id)
    with pytest.raises(type(error), match=str(error) or None):
        manager.change_workout("w0", session_id)
    with pytest.raises(HevyWorkoutNotFoundError):
        manager.change_workout("w9", 150)

    assert (plans.get(1), plans.saved_links, plans.unplanned_workouts) == (before, [], {})


def test_the_choices_of_a_hevy_workout_are_the_lifts_of_its_week() -> None:
    plans = _store()
    manager, _ = _hevy_manager(plans, MON)
    manager.link()
    plan = plans.get(1)
    assert plan is not None

    assert manager.workout_choices("w0") == WorkoutChoices(
        STARTS_ON, plan.lifts[:2], plan.lifts[0], {"w0": "Lift"}
    )
    with pytest.raises(LinkNotChangeableError, match="not in the active plan"):
        _hevy_manager(_store(PlanState.PENDING), MON)[0].workout_choices("w0")


def test_the_manager_does_nothing_with_no_active_plan() -> None:
    plans = _store(PlanState.PENDING)

    LinkManager(
        plans, FakeActivityLookup(ran(1, TUE, 8000)), today=lambda: TODAY, now=lambda: MARK.at
    ).link()

    assert plans.saved_links == []


def test_after_downtime_one_link_misses_every_past_session() -> None:
    plans = _store()

    LinkManager(plans, FakeActivityLookup(), today=lambda: day(2, 0), now=lambda: MARK.at).link()

    assert _states(plans) == [SessionState.MISSED] * 7
    assert len(plans.saved_links) == 1


def test_week_1_of_a_recovery_block_is_skipped_not_missed_and_week_2_is_missed() -> None:
    # Runs Wed, Thu and Sun of week 1, then Tue, Wed, Sat and Sun; mobility Tue and Thu.
    block = recovery_block(STARTS_ON, 2, MAINTENANCE_TEMPLATE, ZONES, 40 * MILE_M, today=STARTS_ON)
    runs = tuple(replace(s, id=100 + i) for i, s in enumerate(block.sessions))
    tuesday, thursday = (replace(m, id=200 + i) for i, m in enumerate(block.mobility))
    plan = Plan(
        1,
        PlanKind.RECOVERY,
        PlanState.ACTIVE,
        None,
        STARTS_ON,
        40 * MILE_M,
        block.weeks,
        runs,
        MARK.at,
        mobility=(replace(tuesday, mark=MARK), thursday),
    )
    plans = FakePlanStore(FakePlanBuildStore(), plan)
    manager = LinkManager(
        plans,
        FakeActivityLookup(ran(1, day(1, 3), 11_200)),
        today=lambda: day(2, 4),
        now=lambda: MARK.at,
    )

    manager.link()
    manager.link()

    linked = plans.get(1)
    assert linked is not None
    skipped = SessionState.SKIPPED
    assert [s.state for s in linked.sessions] == [
        *[skipped, DONE, skipped],
        *[MISSED, MISSED, PLANNED, PLANNED],
    ]
    assert [m.state for m in linked.mobility] == [DONE, skipped]
    assert len(plans.saved_links) == 1
    # A mobility session alone that changes is saved too.
    plans.plans[0] = replace(linked, mobility=(linked.mobility[0], thursday))
    manager.link()
    assert plans.plans[0] == linked


def _manager(plans: FakePlanStore, *activities: Activity) -> LinkManager:
    return LinkManager(
        plans, FakeActivityLookup(*activities), today=lambda: TODAY, now=lambda: MARK.at
    )


def _runs(plans: FakePlanStore) -> list[tuple[int | None, SessionState, bool]]:
    """The Garmin id, state and manual flag of the runs of week 1, from Tuesday to Sunday."""
    plan = plans.get(1)
    assert plan is not None
    return [
        (None if s.activity is None else s.activity.garmin_id, s.state, s.manual_link)
        for s in plan.sessions[:5]
    ]


PLANNED, DONE, PARTIAL, MISSED = (
    SessionState.PLANNED,
    SessionState.COMPLETED,
    SessionState.PARTIAL,
    SessionState.MISSED,
)


def test_a_manual_link_stays_through_later_links_and_a_nearer_activity() -> None:
    plans = _store()
    tuesday = ran(1, TUE, 3 * MILE_M)
    manager = _manager(plans, tuesday)
    manager.link()

    manager.change(1, 101)
    saves = len(plans.saved_links)
    manager.link()
    manager.link()

    assert len(plans.saved_links) == saves
    assert _runs(plans)[:2] == [(None, MISSED, False), (1, PARTIAL, True)]
    _manager(plans, tuesday, ran(2, TUE, 5 * MILE_M)).link()
    assert _runs(plans)[:2] == [(2, DONE, False), (1, PARTIAL, True)]


def test_a_manual_link_to_the_session_of_the_automatic_link_is_stored() -> None:
    plans = _store()
    manager = _manager(plans, ran(1, TUE, 3 * MILE_M))
    manager.link()

    preview = manager.change(1, 100)

    assert _runs(plans)[0] == (1, PARTIAL, True)
    assert [(c.before.manual_link, c.after.manual_link) for c in preview.sessions] == [
        (False, True)
    ]
    _manager(plans, ran(1, TUE, 3 * MILE_M), ran(2, TUE, 5 * MILE_M)).link()
    assert _runs(plans)[0] == (1, PARTIAL, True)


def test_a_removal_leaves_the_activity_unplanned_and_the_session_missed_or_planned() -> None:
    plans = _store()
    manager = _manager(plans, ran(2, WED, 5 * MILE_M), ran(3, TODAY, 4 * MILE_M))
    manager.link()

    manager.change(2, None)
    manager.change(3, None)
    manager.link()

    assert plans.unplanned == {2: MARK.at, 3: MARK.at}
    assert _runs(plans)[1:3] == [(None, MISSED, False), (None, PLANNED, False)]
    manager.change(3, 102)
    assert (plans.unplanned_by_hand(), _runs(plans)[2]) == ({2}, (3, DONE, True))


def test_the_preview_is_what_the_change_then_stores_and_writes_nothing() -> None:
    plans = _store()
    manager = _manager(plans, ran(1, TUE, 5 * MILE_M), ran(2, WED, 5 * MILE_M))
    manager.link()
    before, saves = plans.get(1), len(plans.saved_links)

    preview = manager.preview(1, None)

    assert (plans.get(1), len(plans.saved_links), plans.unplanned) == (before, saves, {})
    assert preview == manager.change(1, None)
    assert [m.session for m in preview.activities] == [None]
    assert [c.after.state for c in preview.sessions] == [MISSED]


def test_a_move_to_a_held_session_unplans_the_activity_that_it_held() -> None:
    plans = _store()
    tuesday, wednesday = ran(1, TUE, 5 * MILE_M), ran(2, WED, 5 * MILE_M)
    manager = _manager(plans, tuesday, wednesday)
    manager.link()

    preview = manager.change(2, 100)

    assert [(m.activity, m.session and m.session.id) for m in preview.activities] == [
        (wednesday, 100),
        (tuesday, None),
    ]
    assert _runs(plans)[:2] == [(2, DONE, True), (None, MISSED, False)]
    manager.link()
    assert plans.unplanned == {}
    assert _runs(plans)[:2] == [(2, DONE, True), (None, MISSED, False)]


def test_a_move_to_a_held_session_links_the_activity_that_it_held_to_the_freed_session() -> None:
    plan = _store().plans[0]
    tuesday = (
        replace(plan.sessions[0], distance_m=5 * MILE_M),
        replace(plan.sessions[1], on=TUE, distance_m=8 * MILE_M),
    )
    plans = FakePlanStore(FakePlanBuildStore(), replace(plan, sessions=tuesday))
    five, eight = ran(1, TUE, 5 * MILE_M), ran(2, TUE, 8 * MILE_M)
    manager = _manager(plans, five, eight)
    manager.link()

    preview = manager.change(1, 101)

    assert [(m.activity, m.session and m.session.id) for m in preview.activities] == [
        (five, 101),
        (eight, 100),
    ]
    assert _runs(plans) == [(2, DONE, False), (1, PARTIAL, True)]
    manager.link()
    assert _runs(plans) == [(2, DONE, False), (1, PARTIAL, True)]


@pytest.mark.parametrize(
    ("activity", "session_id", "error"),
    [
        (ran(1, TUE, 8000), 105, LinkNotChangeableError("Pick a session in the week")),
        (ran(1, TUE, 8000), 150, LinkNotChangeableError("A run links to a run session")),
        (a_strength(1, MON, 30), 100, LinkNotChangeableError("A run links to a run session")),
        (ran(1, STARTS_ON - timedelta(days=1), 8000), None, LinkNotChangeableError("not in the")),
        (ran(1, day(17, 0), 8000), None, LinkNotChangeableError("not in the active plan")),
        (ran(1, TUE, 8000), 999, SessionNotFoundError()),
        (ran(2, TUE, 8000), None, ActivityNotFoundError()),
    ],
    ids=["other week", "lift", "strength", "before", "after", "no session", "no activity"],
)
def test_a_change_that_does_not_fit_is_refused_and_writes_nothing(
    activity: Activity, session_id: int | None, error: Exception
) -> None:
    plans = _store()
    manager = _manager(plans, replace(activity, garmin_id=1))
    before = plans.get(1)

    with pytest.raises(type(error), match=str(error) or None):
        manager.preview(activity.garmin_id, session_id)
    with pytest.raises(type(error), match=str(error) or None):
        manager.change(activity.garmin_id, session_id)

    assert (plans.get(1), plans.saved_links, plans.unplanned) == (before, [], {})


def test_a_change_with_no_active_plan_is_refused() -> None:
    manager = _manager(_store(PlanState.PENDING), ran(1, TUE, 8000))
    with pytest.raises(LinkNotChangeableError, match="not in the active plan"):
        manager.choices(1)
    with pytest.raises(LinkNotChangeableError, match="not in the active plan"):
        manager.change(1, None)


def test_a_change_to_a_plan_replaced_meanwhile_is_refused() -> None:
    plan = _store(PlanState.REPLACED).plans[0]
    plans = FakeReplacedMeanwhilePlanStore(FakePlanBuildStore(), plan)

    with pytest.raises(LinkNotChangeableError, match="The plan changed"):
        _manager(plans, ran(1, TUE, 8000)).change(1, None)

    assert plans.unplanned == {}


def test_the_choices_are_the_sessions_of_the_week_that_fit_by_date() -> None:
    plans = _store()
    manager = _manager(plans, ran(1, WED, 5 * MILE_M), a_strength(2, day(1, 4), 30))
    manager.link()
    plan = plans.get(1)
    assert plan is not None

    runs = manager.choices(1)
    lifts = manager.choices(2)

    assert runs == LinkChoices(STARTS_ON, plan.sessions[:5], plan.sessions[1])
    assert lifts == LinkChoices(STARTS_ON, plan.lifts[:2], plan.lifts[1])
    assert [s.on for s in runs.sessions] == sorted(s.on for s in runs.sessions)


def test_the_missed_sessions_are_those_of_the_active_plan_from_a_day_by_date() -> None:
    plans = _store()
    manager = _manager(plans)
    manager.link()
    plan = plans.get(1)
    assert plan is not None

    assert manager.missed() == (plan.lifts[0], plan.sessions[0], plan.sessions[1])
    assert manager.missed(WED) == (plan.sessions[1],)
    # A late upload completes Tuesday's run, and the next link takes it out of the missed ones.
    late = _manager(plans, ran(1, TUE, 5 * MILE_M))
    late.link()
    assert [s.on for s in late.missed()] == [MON, WED]
    assert _manager(_store(PlanState.PENDING)).missed() == ()


def test_a_lift_done_in_full_in_hevy_raises_next_weeks_lower_load_once() -> None:
    """AC4: Monday's Romanian deadlift at 25 lb, done in full, lifts next Monday's 15 lb."""
    plans = _store()
    plan = plans.get(1)
    assert plan is not None
    monday = plan.lifts[0]
    rdl = monday.exercises[1]
    lower = replace(rdl, load_kg=15 * 0.45359237)
    next_week = replace(monday, on=day(2, 0), id=160, exercises=(monday.exercises[0], lower))
    plans.plans[0] = replace(plan, lifts=(*plan.lifts, next_week))
    sets = tuple(DoneSet("normal", 8, None, round(rdl.load_kg, 2)) for _ in range(3))
    workout = replace(
        a_workout("w1", datetime.combine(MON, time(18), UTC), 40),
        exercises=(DoneExercise("t-rdl", "Romanian Deadlift (Dumbbell)", sets),),
    )
    hevy = FakeHevyWorkouts(workout)
    hevy.known_templates = {
        ExerciseKey.ROMANIAN_DEADLIFT: HevyTemplate("t-rdl", "Romanian Deadlift", custom=False)
    }
    manager = LinkManager(
        plans, FakeActivityLookup(), today=lambda: TODAY, now=lambda: MARK.at, workouts=hevy, tz=UTC
    )

    manager.link()
    manager.link()

    assert hevy.reads == 2  # once a link pass
    linked = plans.get(1)
    assert linked is not None
    assert linked.lifts[0].hevy_workout_id == "w1"
    assert linked.lifts[-1].exercises == (monday.exercises[0], rdl)
    assert len(plans.saved_links) == 1


@pytest.mark.parametrize("ends_on", [None, WED], ids=["sick today", "ramp day today"])
def test_the_load_rule_raises_no_lift_that_a_disruption_rules_and_keeps_the_ramp(
    ends_on: date | None,
) -> None:
    """Copies of Monday's lift with a lower RDL today and on next week's off Monday. A sick
    entry open from Wednesday skips today's, and the off day skips Monday's: neither rises. A
    sick entry that ended yesterday rules runs only, so today's lift, on a ramp day, rises, and
    the guardrails find what they found before."""
    plans = _store()
    plan = plans.get(1)
    assert plan is not None
    monday = plan.lifts[0]
    rdl = monday.exercises[1]
    lower = (monday.exercises[0], replace(rdl, load_kg=15 * 0.45359237))
    copies = tuple(
        replace(monday, on=on, id=160 + i, exercises=lower)
        for i, on in enumerate((TODAY, day(2, 0)))
    )
    plans.plans[0] = replace(plan, lifts=(*plan.lifts, *copies))
    sets = tuple(DoneSet("normal", 8, None, round(rdl.load_kg, 2)) for _ in range(3))
    workout = replace(
        a_workout("w1", datetime.combine(MON, time(18), UTC), 40),
        exercises=(DoneExercise("t-rdl", "Romanian Deadlift (Dumbbell)", sets),),
    )
    hevy = FakeHevyWorkouts(workout)
    hevy.known_templates = {
        ExerciseKey.ROMANIAN_DEADLIFT: HevyTemplate("t-rdl", "Romanian Deadlift", custom=False)
    }
    sick = Disruption(WED, ends_on, DisruptionMode.SICK)
    stored = (*context().disruptions, sick)  # the off day is next week's Monday
    disruptions = HardInputs(FakeDisruptions(*stored), lambda: TODAY, FakeNiggles())
    manager = LinkManager(
        plans,
        FakeActivityLookup(),
        today=lambda: TODAY,
        now=lambda: MARK.at,
        disruptions=disruptions,
        workouts=hevy,
        tz=UTC,
    )

    manager.link()

    linked = plans.get(1)
    assert linked is not None
    today, off = linked.lifts[-2:]
    skipped, planned = SessionState.SKIPPED, SessionState.PLANNED
    assert (off.state, off.exercises) == (skipped, lower)
    if ends_on is None:
        assert (today.state, today.exercises) == (skipped, lower)
        return
    assert (today.state, today.exercises) == (planned, (monday.exercises[0], rdl))
    ctx = replace(context(), disruptions=disruptions.disruptions())
    before = replace(linked, lifts=(*linked.lifts[:-2], replace(today, exercises=lower), off))
    assert check(_proposal(linked), ctx) == check(_proposal(before), ctx)


def _done_in_full(*planned: LiftExercise) -> DoneExercise:
    """`planned` done in full in Hevy, under the template id `t-<exercise>`."""
    one = planned[0]
    sets = tuple(DoneSet("normal", one.reps, None, round(one.load_kg, 2)) for _ in range(one.sets))
    return DoneExercise(f"t-{one.exercise}", str(one.exercise), sets)


def _niggled_lift(lift: LiftingSession, part: BodyPart) -> LiftingSession:
    """The lift as an open niggle of the body part at 3 left it when it was saved."""
    return niggled(lift, (Niggle(MON, part, Side.LEFT, 3, 1),), ZONES, DistanceUnit.MILES)


def _templates(hevy: FakeHevyWorkouts, *keys: ExerciseKey) -> dict[str, ExerciseKey]:
    hevy.known_templates = {k: HevyTemplate(f"t-{k}", str(k), custom=False) for k in keys}
    return {f"t-{k}": k for k in keys}


def test_the_load_rule_raises_no_exercise_that_an_open_niggle_rules_out() -> None:
    """Monday's goblet squat and RDL are done in full. Next Monday's copy at half the loads lost
    its goblet squat to a knee niggle, and a copy with the goblet squat alone is skipped: only
    the RDL rises, the goblet squat stays out at its lower load, and the skipped lift stays."""
    plans = _store()
    plan = plans.get(1)
    assert plan is not None
    monday = plan.lifts[0]
    squat, rdl = monday.exercises[:2]
    half = tuple(replace(e, load_kg=e.load_kg / 2) for e in monday.exercises)
    thinned = _niggled_lift(replace(monday, on=day(2, 0), id=160, exercises=half), BodyPart.KNEE)
    skipped = _niggled_lift(
        replace(monday, on=day(2, 2), id=161, exercises=half[:1]), BodyPart.KNEE
    )
    assert (thinned.ruled_out, skipped.state) == (half[:1], SessionState.SKIPPED)
    plans.plans[0] = replace(plan, lifts=(*plan.lifts, thinned, skipped))
    workout = replace(
        a_workout("w1", datetime.combine(MON, time(18), UTC), 40),
        exercises=(_done_in_full(squat), _done_in_full(rdl)),
    )
    hevy = FakeHevyWorkouts(workout)
    _templates(hevy, squat.exercise, rdl.exercise)
    manager = LinkManager(
        plans, FakeActivityLookup(), today=lambda: TODAY, now=lambda: MARK.at, workouts=hevy, tz=UTC
    )

    manager.link()

    linked = plans.get(1)
    assert linked is not None
    assert linked.lifts[-2:] == (replace(thinned, exercises=(rdl, *half[2:])), skipped)


def _friday_with_a_lunge(plans: FakePlanStore) -> tuple[LiftingSession, HevyWorkout]:
    """Friday's lift as an open Achilles niggle left it, and its routine's workout, done on
    Monday with the reverse lunge that the niggle bans."""
    plan = plans.get(1)
    assert plan is not None
    friday = _niggled_lift(plan.lifts[1], BodyPart.ACHILLES)
    plans.plans[0] = replace(plan, lifts=(plan.lifts[0], friday, *plan.lifts[2:]))
    lunge = plan.lifts[1].exercises[0]
    assert friday.ruled_out[0] == lunge
    start = datetime.combine(MON, time(18), UTC)
    return friday, replace(a_workout("w1", start, 40, "r1"), exercises=(_done_in_full(lunge),))


def test_a_hevy_workout_with_an_exercise_that_an_open_niggle_bans_still_completes_its_lift() -> (
    None
):
    """The runner did the reverse lunge anyway: the link pass checks no guardrail."""
    plans = _store()
    _, workout = _friday_with_a_lunge(plans)
    hevy = FakeHevyWorkouts(workout)
    hevy.slots = {"r1": RoutineSlot(day(1, 4), 0)}

    LinkManager(
        plans, FakeActivityLookup(), today=lambda: TODAY, now=lambda: MARK.at, workouts=hevy, tz=UTC
    ).link()

    assert _hevy_lifts(plans)[1] == ("w1", DONE, False)


def test_a_lift_thinned_by_a_niggle_compares_with_its_thinned_plan() -> None:
    """The exercises that the niggle took out are not missing, and a banned exercise done
    anyway is not in the plan."""
    friday, workout = _friday_with_a_lunge(_store())
    lunge = friday.ruled_out[0].exercise

    results = compare(friday, workout, _templates(FakeHevyWorkouts(), lunge))

    assert [(r.exercise, r.outcome) for r in results] == [
        *((e.exercise, "not_done") for e in friday.exercises),
        (lunge, "not_planned"),
    ]


def _proposal(plan: Plan) -> Proposal:
    return Proposal(plan.weeks, plan.sessions, plan.lifts)
