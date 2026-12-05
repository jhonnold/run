from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time
from itertools import permutations
from zoneinfo import ZoneInfo

from run_app.hevy import HevyWorkout, RoutineSlot
from run_app.links import link_key, link_sessions, workout_preview
from run_app.models import (
    Activity,
    ExerciseKey,
    HandMark,
    LiftExercise,
    LiftingSession,
    SessionState,
)
from run_app.workout_links import choose_workout, link_workouts, local_date
from tests.fakes import a_strength, a_workout
from tests.plans import STARTS_ON, day

CHICAGO = ZoneInfo("America/Chicago")
TODAY = day(1, 3)
"""Thursday of week 1."""
TUE, WED, FRI = day(1, 1), day(1, 2), day(1, 4)


def lifting(on: date, sets: int, text: str = "", session_id: int | None = None) -> LiftingSession:
    """A lifting session of `sets` sets of goblet squats: 2.5 minutes a set."""
    squat = LiftExercise(ExerciseKey.GOBLET_SQUAT, sets, 8, 10)
    return LiftingSession(on, (squat,), text, session_id)


def done(
    workout_id: str, on: date, minutes: int, routine_id: str | None = None, hour: int = 18
) -> HevyWorkout:
    """A Hevy workout that started at `hour` in Chicago on the date."""
    start = datetime.combine(on, time(hour), tzinfo=CHICAGO).astimezone(UTC)
    return a_workout(workout_id, start, minutes, routine_id)


def linked(
    lifts: Sequence[LiftingSession],
    workouts: Sequence[HevyWorkout],
    routines: dict[str, RoutineSlot] | None = None,
    unplanned: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """The description of each lift with a Hevy workout, by the workout's id."""
    found = link_workouts(
        lifts, workouts, routines or {}, unplanned, starts_on=STARTS_ON, tz=CHICAGO
    )
    return {s.hevy_workout_id: s.description for s in found if s.hevy_workout_id is not None}


def by_date(lifts: Sequence[LiftingSession], workouts: Sequence[HevyWorkout]) -> dict[str, str]:
    """The links with no routine. They must be the same for every input order and session ids."""
    seen = [
        linked([replace(s, id=50 - i) for i, s in enumerate(order)], list(workout_order))
        for order in permutations(lifts)
        for workout_order in permutations(workouts)
    ]
    assert all(found == seen[0] for found in seen)
    return seen[0]


def test_a_workout_links_to_the_lift_of_its_date_with_the_nearest_duration() -> None:
    lifts = [lifting(TUE, 8, "long"), lifting(TUE, 16, "longer"), lifting(WED, 8, "wed")]

    assert by_date(lifts, [done("w1", TUE, 38)]) == {"w1": "longer"}
    assert by_date(lifts, [done("w1", TUE, 38), done("w2", TUE, 21)]) == {
        "w1": "longer",
        "w2": "long",
    }


def test_of_two_workouts_for_one_lift_the_nearer_in_duration_links_then_the_earlier() -> None:
    lifts = [lifting(TUE, 8, "lift")]

    assert by_date(lifts, [done("w1", TUE, 60), done("w2", TUE, 25)]) == {"w2": "lift"}
    assert by_date(lifts, [done("w2", TUE, 20, hour=19), done("w1", TUE, 20)]) == {"w1": "lift"}


def test_a_workout_with_no_lift_on_its_date_and_no_routine_links_to_nothing() -> None:
    assert by_date([lifting(TUE, 8, "lift")], [done("w1", WED, 20)]) == {}


def test_the_local_date_of_a_workout_is_in_the_servers_time_zone() -> None:
    """23:30 in Chicago on Tuesday is Wednesday in UTC."""
    late = done("w1", TUE, 20, hour=23)
    late = replace(late, started_at=late.started_at.replace(minute=30))

    assert late.started_at.astimezone(UTC).date() == WED
    assert local_date(late, CHICAGO) == TUE
    assert by_date([lifting(TUE, 8, "tue"), lifting(WED, 8, "wed")], [late]) == {"w1": "tue"}


def test_a_workout_from_a_routine_links_to_the_lift_of_its_slot_before_the_date_rule() -> None:
    """Two lifts on Tuesday: slot 0 is the lower session id. The routine of slot 1 wins over
    the nearer duration of slot 0."""
    lifts = [lifting(TUE, 8, "first", 1), lifting(TUE, 16, "second", 2)]
    routines = {"r1": RoutineSlot(TUE, 1)}

    assert linked(lifts, [done("w1", TUE, 20, "r1")], routines) == {"w1": "second"}
    # Done a day late, in the same plan week: still its routine's lift.
    assert linked(lifts, [done("w1", WED, 20, "r1")], routines) == {"w1": "second"}
    # Two workouts of one routine: the nearer in duration, then the date rule for the other.
    two = [done("w1", TUE, 20, "r1"), done("w2", TUE, 40, "r1", hour=19)]
    assert linked(lifts, two, routines) == {"w2": "second", "w1": "first"}


def test_a_routine_done_in_the_next_plan_week_links_by_date() -> None:
    routines = {"r1": RoutineSlot(FRI, 0)}
    monday = day(2, 0)
    lifts = [lifting(FRI, 8, "fri", 1), lifting(monday, 8, "next mon", 2)]

    assert linked(lifts, [done("w1", monday, 20, "r1")], routines) == {"w1": "next mon"}
    assert linked(lifts[:1], [done("w1", monday, 20, "r1")], routines) == {}


def test_a_manual_link_stays_until_its_workout_is_deleted_and_an_unplanned_one_takes_none() -> None:
    near, far = done("w1", TUE, 20), done("w2", TUE, 60)
    lift = replace(lifting(TUE, 8, "lift", 1), hevy_workout_id="w2", hevy_manual_link=True)

    (kept,) = link_workouts([lift], [near, far], {}, frozenset(), starts_on=STARTS_ON, tz=CHICAGO)
    assert (kept.hevy_workout_id, kept.hevy_manual_link) == ("w2", True)
    (dropped,) = link_workouts([lift], [near], {}, frozenset(), starts_on=STARTS_ON, tz=CHICAGO)
    assert (dropped.hevy_workout_id, dropped.hevy_manual_link) == ("w1", False)
    routines = {"r1": RoutineSlot(TUE, 0)}
    unplanned = frozenset({"w1", "w3"})
    workouts = [near, done("w3", TUE, 20, "r1")]
    assert linked([lifting(TUE, 8, "lift", 1)], workouts, routines, unplanned) == {}


def _linked_states(
    lifts: Sequence[LiftingSession], workouts: Sequence[HevyWorkout]
) -> tuple[LiftingSession, ...]:
    """The Hevy link, then the Garmin link and the states, with Monday and Tuesday excused."""
    hevy = link_workouts(lifts, workouts, {}, frozenset(), starts_on=STARTS_ON, tz=CHICAGO)
    return link_sessions([], hevy, [a_strength(9, FRI, 20)], TODAY, excused_through=TUE)[1]


def test_a_hevy_workout_completes_a_planned_missed_or_skipped_lift_and_its_loss_reopens_it() -> (
    None
):
    """AC1. A lift skipped by a recovery block, a disruption or a sick entry comes in skipped:
    a link completes it, as a Garmin link does. When the link goes, an excused day is skipped
    again; any other past lift is missed, even one stored as skipped before its link: the stored
    skip is not kept, as with Garmin. The manager's `_excused` skips a disruption's days again."""
    mon = replace(lifting(day(1, 0), 8, "skipped"), state=SessionState.SKIPPED)
    wed = replace(lifting(WED, 16, "skipped wed"), state=SessionState.SKIPPED)
    lifts = [mon, lifting(TUE, 8, "excused"), lifting(WED, 8, "missed"), wed, lifting(day(1, 5), 8)]
    workouts = [
        done("w0", day(1, 0), 20),
        done("w2", WED, 20),
        done("w3", WED, 40),
        done("w5", day(1, 5), 20),
    ]

    found = _linked_states(lifts, workouts)

    assert [(s.description, s.hevy_workout_id, s.state) for s in found] == [
        ("skipped", "w0", SessionState.COMPLETED),
        ("excused", None, SessionState.SKIPPED),
        ("missed", "w2", SessionState.COMPLETED),
        ("skipped wed", "w3", SessionState.COMPLETED),
        ("", "w5", SessionState.COMPLETED),
    ]
    # The workouts are deleted in Hevy: each lift goes back to skipped, missed or planned.
    assert [s.state for s in _linked_states(found, [])] == [
        SessionState.SKIPPED,
        SessionState.SKIPPED,
        SessionState.MISSED,
        SessionState.MISSED,
        SessionState.PLANNED,
    ]


def test_a_marked_lift_or_one_with_a_strength_activity_takes_the_workout_and_counts_once() -> None:
    """One lift, a hand mark, a Garmin strength activity and a Hevy workout of its day: both
    records link to the one session, which is completed one time."""
    mark = HandMark(40, datetime(2026, 12, 11, 23, tzinfo=UTC))
    marked = replace(lifting(FRI, 8, "marked"), mark=mark, state=SessionState.COMPLETED)

    (lift,) = _linked_states([marked], [done("w1", FRI, 20)])

    assert (lift.activity, lift.hevy_workout_id, lift.state) == (
        a_strength(9, FRI, 20),
        "w1",
        SessionState.COMPLETED,
    )


def test_a_change_of_hevy_link_alone_is_a_change_to_store() -> None:
    lift = replace(lifting(TUE, 8), state=SessionState.COMPLETED)

    assert link_key(replace(lift, hevy_workout_id="w1")) != link_key(lift)
    assert link_key(replace(lift, hevy_manual_link=True)) != link_key(lift)


def _both(
    lifts: Sequence[LiftingSession],
    workouts: Sequence[HevyWorkout],
    activities: Sequence[Activity],
    removed: frozenset[int] = frozenset(),
) -> dict[str, tuple[str | None, int | None]]:
    """The Hevy workout and the Garmin id of each lift, by description, the same for every
    order of the lifts and the activities, and every session id."""
    seen: list[dict[str, tuple[str | None, int | None]]] = []
    for order in permutations(lifts):
        for activity_order in permutations(activities):
            numbered = [replace(s, id=50 - i) for i, s in enumerate(order)]
            hevy = link_workouts(
                numbered, workouts, {}, frozenset(), starts_on=STARTS_ON, tz=CHICAGO
            )
            _, found = link_sessions([], hevy, activity_order, TODAY, removed, workouts=workouts)
            seen.append(
                {
                    s.description: (
                        s.hevy_workout_id,
                        None if s.activity is None else s.activity.garmin_id,
                    )
                    for s in found
                }
            )
    assert all(found == seen[0] for found in seen)
    return seen[0]


SHORT, LONG = lifting(FRI, 8, "short"), lifting(FRI, 16, "long")
"""Twenty and forty minutes on Friday."""
GARMIN = a_strength(9, FRI, 40)
"""Friday 23:00 to 23:40 UTC, which suits the long lift."""


def test_a_strength_activity_at_the_time_of_a_hevy_workout_links_to_its_lift() -> None:
    """AC2. Garmin and Hevy record one session at 17:00 in Chicago (23:00 UTC): both link to
    the short lift, which counts once, and the long lift stays planned."""
    found = _both([SHORT, LONG], [done("w1", FRI, 20, hour=17)], [GARMIN])

    assert found == {"short": ("w1", 9), "long": (None, None)}


def test_a_strength_activity_at_another_time_of_the_day_is_another_session() -> None:
    found = _both([SHORT, LONG], [done("w1", FRI, 20, hour=8)], [GARMIN])

    assert found == {"short": ("w1", None), "long": (None, 9)}


def test_a_hevy_workout_follows_a_manual_garmin_link_of_its_time_and_a_removed_one_wins() -> None:
    """The runner linked the Garmin activity of the session to the long lift by hand: the Hevy
    workout of the same time takes that lift too, so the session completes one lift, not two."""
    workouts = [done("w1", FRI, 20, hour=17)]
    manual = replace(LONG, activity=GARMIN, manual_link=True)

    assert _both([SHORT, manual], workouts, [GARMIN]) == {
        "short": (None, None),
        "long": ("w1", 9),
    }
    assert _both([SHORT, LONG], workouts, [GARMIN], frozenset({9})) == {
        "short": ("w1", None),
        "long": (None, None),
    }
    # The workout is from the routine of the short lift: the hand link still wins.
    lifts = [replace(SHORT, id=1), replace(manual, id=2)]
    routine = [done("w1", FRI, 20, "r1", hour=17)]
    slot = {"r1": RoutineSlot(FRI, 0)}
    hevy = link_workouts(lifts, routine, slot, frozenset(), starts_on=STARTS_ON, tz=CHICAGO)
    found = link_sessions([], hevy, [GARMIN], FRI, workouts=routine)[1]
    assert [(s.hevy_workout_id, s.state) for s in found] == [
        (None, SessionState.PLANNED),
        ("w1", SessionState.COMPLETED),
    ]


def test_a_choice_by_hand_links_the_workout_manually_and_a_removal_unplans_it() -> None:
    """The chosen lift lets its own workout go back to the automatic link."""
    tue = replace(lifting(TUE, 4, session_id=1), hevy_workout_id="w1")
    fri = replace(lifting(FRI, 4, session_id=2), hevy_workout_id="w2")

    moved, unplanned = choose_workout((tue, fri), "w1", 2, {"w1", "w9"})
    removed, gone = choose_workout(moved, "w1", None, unplanned)

    assert [(s.hevy_workout_id, s.hevy_manual_link) for s in moved] == [
        (None, False),
        ("w1", True),
    ]
    assert unplanned == {"w9"}
    assert [(s.hevy_workout_id, s.hevy_manual_link) for s in removed] == [(None, False)] * 2
    assert gone == {"w1", "w9"}


def test_the_preview_of_a_hevy_link_lists_the_chosen_workout_first_then_the_lifts() -> None:
    w1, w2 = done("w1", TUE, 40), done("w2", FRI, 40)
    done_state = SessionState.COMPLETED
    tue = replace(lifting(TUE, 4, session_id=1), hevy_workout_id="w1", state=done_state)
    fri = replace(lifting(FRI, 4, session_id=2), hevy_workout_id="w2", state=done_state)
    after = (replace(tue, hevy_workout_id="w2"), replace(fri, hevy_workout_id="w1"))

    preview = workout_preview((), (tue, fri), (), after, w2, workouts={"w1": w1})
    same = workout_preview((), (tue, fri), (), (tue, fri), w1, workouts={"w2": w2})

    assert [(m.workout, m.session) for m in preview.workouts] == [(w2, after[0]), (w1, after[1])]
    assert [(c.before, c.after) for c in preview.sessions] == [(tue, after[0]), (fri, after[1])]
    assert (same.workouts, same.activities, same.sessions) == ((), (), ())
