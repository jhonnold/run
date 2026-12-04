from datetime import date

from run_app.lifting import (
    EXERCISES,
    FULL_GYM,
    GEAR_NAMES,
    MAX_UPPER,
    allows,
    groups,
    gym_exercises,
    heavy_legs,
    minutes,
    suggest,
)
from run_app.models import (
    ExerciseChoice,
    ExerciseGroup,
    ExerciseKey,
    GearKey,
    LiftExercise,
    LiftingSession,
)


def test_an_exercise_that_needs_gear_that_is_not_selected_is_not_suggested() -> None:
    keys = {exercise.key for exercise in suggest(frozenset({GearKey.DUMBBELLS}))}

    assert ExerciseKey.GOBLET_SQUAT in keys
    assert ExerciseKey.KETTLEBELL_SWING not in keys
    assert ExerciseKey.BACK_SQUAT not in keys
    assert ExerciseKey.BULGARIAN_SPLIT_SQUAT not in keys


def test_with_no_gear_only_bodyweight_exercises_are_suggested() -> None:
    suggested = suggest(frozenset())

    assert suggested
    assert all(exercise.needs == () for exercise in suggested)


def test_one_item_of_each_set_of_gear_is_enough() -> None:
    goblet_squat = next(e for e in EXERCISES if e.key == ExerciseKey.GOBLET_SQUAT)
    split_squat = next(e for e in EXERCISES if e.key == ExerciseKey.BULGARIAN_SPLIT_SQUAT)

    assert allows(frozenset({GearKey.KETTLEBELL}), goblet_squat)
    assert not allows(frozenset({GearKey.BENCH}), split_squat)
    assert allows(frozenset({GearKey.BENCH, GearKey.DUMBBELLS}), split_squat)


def test_legs_come_first_then_core_then_a_few_upper() -> None:
    groups = [exercise.group for exercise in suggest(FULL_GYM)]

    assert groups == sorted(groups, key=list(ExerciseGroup).index)
    assert groups.count(ExerciseGroup.UPPER) == MAX_UPPER
    assert groups.count(ExerciseGroup.LEGS) > MAX_UPPER


def test_the_catalog_has_each_exercise_once_with_a_group_and_uses_all_gear() -> None:
    keys = [exercise.key for exercise in EXERCISES]

    assert sorted(keys) == sorted(ExerciseKey)
    assert {exercise.group for exercise in EXERCISES} == set(ExerciseGroup)
    used = {gear for exercise in EXERCISES for options in exercise.needs for gear in options}
    assert used == set(GearKey) == set(GEAR_NAMES)


def test_the_gym_allows_full_gear_less_the_home_exercises_that_were_turned_down() -> None:
    home = [
        ExerciseChoice(e, approved=e.key != ExerciseKey.GOBLET_SQUAT)
        for e in suggest(frozenset({GearKey.DUMBBELLS}))
    ]

    keys = [exercise.key for exercise in gym_exercises(home)]

    assert ExerciseKey.BACK_SQUAT in keys
    assert ExerciseKey.LEG_PRESS in keys
    assert ExerciseKey.ROMANIAN_DEADLIFT in keys
    assert ExerciseKey.GOBLET_SQUAT not in keys
    assert keys == [e.key for e in suggest(FULL_GYM) if e.key != ExerciseKey.GOBLET_SQUAT]


def _session(*exercises: tuple[ExerciseKey, int, float]) -> LiftingSession:
    return LiftingSession(
        date(2026, 12, 7), tuple(LiftExercise(k, n, 8, kg) for k, n, kg in exercises)
    )


def test_heavy_legs_takes_6_sets_of_legs_under_load() -> None:
    squat, lunge = ExerciseKey.GOBLET_SQUAT, ExerciseKey.REVERSE_LUNGE

    assert not heavy_legs(_session((squat, 3, 12), (lunge, 2, 10)))
    assert heavy_legs(_session((squat, 3, 12), (lunge, 3, 10)))
    # Body weight legs and loaded core do not count.
    assert not heavy_legs(
        _session((squat, 3, 12), (lunge, 3, 0), (ExerciseKey.SUITCASE_CARRY, 3, 16))
    )


def test_a_session_takes_minutes_by_its_sets_and_lists_its_groups_in_order() -> None:
    session = _session(
        (ExerciseKey.PUSH_UP, 2, 0), (ExerciseKey.DEAD_BUG, 4, 0), (ExerciseKey.STEP_UP, 10, 0)
    )

    assert minutes(session) == 40
    assert groups(session) == (ExerciseGroup.LEGS, ExerciseGroup.CORE, ExerciseGroup.UPPER)
    assert groups(_session((ExerciseKey.DEAD_BUG, 2, 0))) == (ExerciseGroup.CORE,)
