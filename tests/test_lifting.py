from run_app.lifting import EXERCISES, GEAR_NAMES, MAX_UPPER, allows, suggest
from run_app.models import ExerciseGroup, ExerciseKey, GearKey

EVERYTHING = frozenset(GearKey)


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
    groups = [exercise.group for exercise in suggest(EVERYTHING)]

    assert groups == sorted(groups, key=list(ExerciseGroup).index)
    assert groups.count(ExerciseGroup.UPPER) == MAX_UPPER
    assert groups.count(ExerciseGroup.LEGS) > MAX_UPPER


def test_the_catalog_has_each_exercise_once_with_a_group_and_uses_all_gear() -> None:
    keys = [exercise.key for exercise in EXERCISES]

    assert sorted(keys) == sorted(ExerciseKey)
    assert {exercise.group for exercise in EXERCISES} == set(ExerciseGroup)
    used = {gear for exercise in EXERCISES for options in exercise.needs for gear in options}
    assert used == set(GearKey) == set(GEAR_NAMES)
