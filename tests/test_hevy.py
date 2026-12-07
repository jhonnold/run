from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import get_args

import pytest

from run_app.hevy import (
    HEVY_TITLES,
    ROUTINE_NOTE,
    DoneExercise,
    DoneSet,
    Equipment,
    ExerciseType,
    HevyTemplate,
    HevyWorkout,
    MuscleGroup,
    RoutineSet,
    RoutineSlot,
    StoredHevyKey,
    custom_template,
    removed_title,
    routine_draft,
    routine_title,
    set_load_kg,
    set_weight_kg,
    slots,
)
from run_app.lifting import exercise_name
from run_app.models import EquipmentProfile, ExerciseKey, LiftExercise, LiftingSession, SessionState
from run_app.workouts import ExerciseResult, compare, done_at_load, load_floors

TUESDAY = date(2026, 12, 8)
_X = ExerciseKey
TEMPLATES = {key: HevyTemplate(f"T-{key}", HEVY_TITLES[key], custom=False) for key in ExerciseKey}


def _lift(session_id: int, on: date = TUESDAY, description: str = "Lift A") -> LiftingSession:
    exercises = (
        LiftExercise(_X.GOBLET_SQUAT, 3, 8, 22.6796, 90),
        LiftExercise(_X.SIDE_PLANK, 2, 30, 0, 45),
        LiftExercise(_X.PUSH_UP, 2, 10, 0),
    )
    return LiftingSession(on, exercises, description, id=session_id)


def test_two_lifts_on_one_date_take_slots_by_session_id() -> None:
    later, earlier, other = _lift(9), _lift(4), _lift(7, on=date(2026, 12, 10))

    found = slots([later, other, earlier])

    assert found == {
        RoutineSlot(TUESDAY, 0): earlier,
        RoutineSlot(TUESDAY, 1): later,
        RoutineSlot(date(2026, 12, 10), 0): other,
    }


def test_a_renumbered_copy_of_the_plan_keeps_the_slots() -> None:
    lifts = [_lift(4), _lift(9), _lift(7, on=date(2026, 12, 10))]
    renumbered = [replace(lift, id=lift.id + 100) for lift in lifts if lift.id is not None]

    assert slots(renumbered).keys() == slots(lifts).keys()
    assert [lift.id for lift in slots(renumbered).values()] == [104, 109, 107]


def test_the_title_holds_the_description_the_day_and_a_second_slot() -> None:
    assert routine_title(_lift(1), 0) == "RUN · Lift A · Tue Dec 8"
    assert routine_title(_lift(1), 1) == "RUN · Lift A · Tue Dec 8 (2)"
    assert routine_title(_lift(1, description=""), 0) == "RUN · Lifting · Tue Dec 8"
    assert removed_title(TUESDAY) == "RUN · not in the plan · Tue Dec 8"


def test_the_draft_keeps_the_order_and_writes_one_set_for_each_set() -> None:
    draft = routine_draft(_lift(1), 0, TEMPLATES, 42)

    assert draft is not None
    assert (draft.title, draft.notes, draft.folder_id) == (
        "RUN · Lift A · Tue Dec 8",
        ROUTINE_NOTE,
        42,
    )
    assert [e.template_id for e in draft.exercises] == [
        "T-goblet_squat",
        "T-side_plank",
        "T-push_up",
    ]
    squat, plank, push_up = draft.exercises
    assert squat.sets == (RoutineSet(reps=8, duration_s=None, weight_kg=22.68),) * 3
    assert plank.sets == (RoutineSet(reps=None, duration_s=30, weight_kg=None),) * 2
    assert push_up.sets == (RoutineSet(reps=10, duration_s=None, weight_kg=None),) * 2
    assert [e.rest_s for e in draft.exercises] == [90, 45, 60]


def test_the_weight_is_the_load_per_implement_and_none_for_body_weight() -> None:
    assert (set_weight_kg(0), set_weight_kg(22.6796)) == (None, 22.68)
    assert (set_load_kg(None), set_load_kg(22.68)) == (0, 22.68)


def test_an_exercise_with_no_template_gives_no_draft() -> None:
    templates = {k: t for k, t in TEMPLATES.items() if k != _X.SIDE_PLANK}

    assert routine_draft(_lift(1), 0, templates, 42) is None


def test_drafts_of_equal_lifts_are_equal_and_a_changed_load_or_rest_timer_differs() -> None:
    lift = _lift(1)
    heavier = replace(lift, exercises=(replace(lift.exercises[0], load_kg=30), *lift.exercises[1:]))
    longer = replace(lift, exercises=(replace(lift.exercises[0], rest_s=120), *lift.exercises[1:]))

    assert routine_draft(lift, 0, TEMPLATES, 42) == routine_draft(_lift(2), 0, TEMPLATES, 42)
    assert routine_draft(heavier, 0, TEMPLATES, 42) != routine_draft(lift, 0, TEMPLATES, 42)
    assert routine_draft(longer, 0, TEMPLATES, 42) != routine_draft(lift, 0, TEMPLATES, 42)


def test_every_exercise_has_a_hevy_title_and_a_valid_custom_template() -> None:
    assert HEVY_TITLES.keys() == set(ExerciseKey)
    for key in ExerciseKey:
        template = custom_template(key)
        assert template.title == exercise_name(key)
        assert template.exercise_type in get_args(ExerciseType.__value__)
        assert template.equipment in get_args(Equipment.__value__)
        assert template.muscle_group in get_args(MuscleGroup.__value__)


def test_the_custom_template_follows_the_gear_and_the_group() -> None:
    carry, plank, swing = (
        custom_template(k) for k in (_X.SUITCASE_CARRY, _X.SIDE_PLANK, _X.KETTLEBELL_SWING)
    )
    pallof, press, bridge = (
        custom_template(k) for k in (_X.PALLOF_PRESS, _X.LEG_PRESS, _X.SINGLE_LEG_GLUTE_BRIDGE)
    )

    assert (carry.exercise_type, carry.equipment, carry.muscle_group) == (
        "weight_duration",
        "dumbbell",
        "abdominals",
    )
    assert (plank.exercise_type, plank.equipment) == ("duration", "none")
    assert (swing.exercise_type, swing.equipment, swing.muscle_group) == (
        "weight_reps",
        "kettlebell",
        "quadriceps",
    )
    assert (pallof.exercise_type, pallof.equipment) == ("bodyweight_reps", "resistance_band")
    assert (press.exercise_type, press.equipment) == ("weight_reps", "machine")
    assert (bridge.exercise_type, bridge.equipment) == ("bodyweight_reps", "none")


def test_the_stored_key_is_not_in_its_repr() -> None:
    assert "secret-key" not in repr(StoredHevyKey("secret-key", "u1"))


KEYS = {template.id: key for key, template in TEMPLATES.items()}
AT = datetime(2026, 12, 9, 0, 30, tzinfo=UTC)


def _sets(*sets: tuple[int | None, float | None], kind: str = "normal") -> tuple[DoneSet, ...]:
    return tuple(DoneSet(kind, reps, None, weight) for reps, weight in sets)


def _done(*exercises: tuple[ExerciseKey | str, tuple[DoneSet, ...]]) -> HevyWorkout:
    done = tuple(
        DoneExercise(f"T-{key}", HEVY_TITLES[key], sets)
        if isinstance(key, ExerciseKey)
        else DoneExercise(key, "Bicep Curl", sets)
        for key, sets in exercises
    )
    return HevyWorkout("w1", "Lift A", None, AT, AT, AT, done, body="")


FULL = (
    (_X.GOBLET_SQUAT, _sets((10, 9.07), kind="warmup") + _sets((8, 22.68), (8, 22.68), (9, 23))),
    (_X.SIDE_PLANK, (DoneSet("normal", None, 30, None), DoneSet("normal", None, 35, None))),
    (_X.PUSH_UP, _sets((10, None), (12, 5))),
)


def _outcomes(results: tuple[ExerciseResult, ...]) -> list[tuple[str, str]]:
    return [(r.title, r.outcome) for r in results]


def test_a_lift_done_in_full_compares_each_exercise_in_plan_order_without_warm_ups() -> None:
    results = compare(_lift(1), _done(*reversed(FULL)), KEYS)

    assert _outcomes(results) == [
        ("Goblet squat", "in_full"),
        ("Side plank", "in_full"),
        ("Push-up", "in_full"),
    ]
    assert results[0].done == FULL[0][1][1:]
    assert results[0].planned == _lift(1).exercises[0]
    assert (results[0].timed, results[1].timed) == (False, True)


@pytest.mark.parametrize(
    "goblet",
    [
        _sets((8, 22.68), (8, 22.68)),
        _sets((8, 22.68), (8, 22.68), (7, 22.68)),
        _sets((8, 22.68), (8, 22.68), (8, 20)),
        _sets((8, 22.68), (8, 22.68)) + _sets((7, 22.68), kind="failure"),
    ],
    ids=["one set short", "reps short", "lighter", "a failed set"],
)
def test_a_set_short_light_or_failed_is_partial(goblet: tuple[DoneSet, ...]) -> None:
    results = compare(_lift(1), _done((_X.GOBLET_SQUAT, goblet), *FULL[1:]), KEYS)

    assert results[0].outcome == "partial"
    assert results[0].done == goblet


def test_a_timed_exercise_counts_seconds_and_body_weight_needs_no_load() -> None:
    short = (DoneSet("normal", None, 30, None), DoneSet("normal", 30, 20, None))

    results = compare(_lift(1), _done(FULL[0], (_X.SIDE_PLANK, short), FULL[2]), KEYS)

    assert _outcomes(results)[1:] == [("Side plank", "partial"), ("Push-up", "in_full")]


def test_an_exercise_done_in_place_of_a_planned_one_and_an_unknown_one_are_not_in_the_plan() -> (
    None
):
    lunges = _sets((10, None), (10, None))
    curls = _sets((12, 10))

    results = compare(_lift(1), _done(FULL[0], (_X.REVERSE_LUNGE, lunges), ("X-curl", curls)), KEYS)

    assert _outcomes(results) == [
        ("Goblet squat", "in_full"),
        ("Side plank", "not_done"),
        ("Push-up", "not_done"),
        (HEVY_TITLES[_X.REVERSE_LUNGE], "not_planned"),
        ("Bicep Curl", "not_planned"),
    ]
    assert [(r.exercise, r.planned, r.done) for r in results[3:]] == [
        (_X.REVERSE_LUNGE, None, lunges),
        (None, None, curls),
    ]


def test_a_load_in_pounds_sent_in_kilograms_counts_at_the_planned_load() -> None:
    forty_lb = LiftExercise(_X.ROMANIAN_DEADLIFT, 3, 8, 18.1437)
    sent = DoneSet("normal", 8, None, set_weight_kg(forty_lb.load_kg))

    assert sent.weight_kg == 18.14
    assert done_at_load(sent, forty_lb, timed=False)
    assert not done_at_load(DoneSet("normal", 8, None, 17.8), forty_lb, timed=False)
    assert not done_at_load(DoneSet("normal", None, None, 18.14), forty_lb, timed=False)


def _rdl(session_id: int, on: date, load_kg: float, **kwargs: object) -> LiftingSession:
    lift = LiftingSession(on, (LiftExercise(_X.ROMANIAN_DEADLIFT, 3, 8, load_kg),), id=session_id)
    return replace(lift, **kwargs)


def _rdl_done(lift: LiftingSession, *reps: int) -> tuple[ExerciseResult, ...]:
    workout = _done((_X.ROMANIAN_DEADLIFT, _sets(*((n, 18.14) for n in reps))))
    return compare(lift, workout, KEYS)


NEXT = date(2026, 12, 15)


def test_an_exercise_done_in_full_raises_the_later_planned_loads_to_its_planned_load() -> None:
    done = _rdl(1, TUESDAY, 18.1437, state=SessionState.COMPLETED)
    later, heavier = _rdl(2, NEXT, 13.6078), _rdl(3, NEXT + timedelta(days=7), 20)
    gym = _rdl(4, NEXT, 10, profile=EquipmentProfile.GYM)

    raised = load_floors([done, later, heavier, gym], {1: _rdl_done(done, 8, 8, 8)}, TUESDAY)

    assert raised == [_rdl(2, NEXT, 18.1437)]
    assert load_floors([done, *raised], {1: _rdl_done(done, 8, 8, 8)}, TUESDAY) == []


def test_a_partial_exercise_body_weight_or_a_lift_not_planned_or_past_keeps_its_load() -> None:
    full = _rdl(1, TUESDAY, 18.1437, state=SessionState.COMPLETED)
    partial = _rdl(2, TUESDAY + timedelta(days=2), 18.1437, state=SessionState.COMPLETED)
    results = {1: _rdl_done(full, 8, 8, 8), 2: _rdl_done(partial, 8, 8, 6)}
    others = [
        _rdl(3, NEXT, 0),
        _rdl(4, NEXT, 10, state=SessionState.SKIPPED),
        _rdl(5, NEXT, 10, state=SessionState.COMPLETED),
        _rdl(6, TUESDAY + timedelta(days=1), 10),
    ]

    assert load_floors([full, partial, _rdl(7, NEXT, 10)], results, TUESDAY) == []
    assert load_floors([full, *others], {1: results[1]}, NEXT) == []
