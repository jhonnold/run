"""The catalog of gear and exercises, the exercises that each equipment profile allows, and
what code decides about a lifting session from its exercises."""

from collections.abc import Sequence

from run_app.guardrail_limits import HEAVY_LEG_SETS, MINUTES_PER_SET
from run_app.models import (
    Exercise,
    ExerciseChoice,
    ExerciseGroup,
    ExerciseKey,
    GearKey,
    LiftingSession,
)

GEAR_NAMES: dict[GearKey, str] = {
    GearKey.DUMBBELLS: "Dumbbells",
    GearKey.KETTLEBELL: "Kettlebell",
    GearKey.BENCH: "Flat bench",
    GearKey.PULL_UP_BAR: "Pull-up bar",
    GearKey.RESISTANCE_BANDS: "Resistance bands",
    GearKey.PLYO_BOX: "Plyo box",
    GearKey.BARBELL: "Barbell + plates",
    GearKey.SQUAT_RACK: "Squat rack",
    GearKey.CABLE_MACHINE: "Cable machine",
    GearKey.LEG_PRESS: "Leg press",
}

FULL_GYM = frozenset(GearKey)
"""The gear of the gym profile: every gear in the catalog."""

MAX_UPPER = 3
"""The most upper body exercises that the app suggests."""

_G = GearKey
_LEGS = ExerciseGroup.LEGS
_CORE = ExerciseGroup.CORE
_UPPER = ExerciseGroup.UPPER


def _any(*gear: GearKey) -> frozenset[GearKey]:
    return frozenset(gear)


EXERCISES: tuple[Exercise, ...] = (
    Exercise(ExerciseKey.GOBLET_SQUAT, "Goblet squat", _LEGS, (_any(_G.DUMBBELLS, _G.KETTLEBELL),)),
    Exercise(
        ExerciseKey.ROMANIAN_DEADLIFT,
        "Romanian deadlift",
        _LEGS,
        (_any(_G.DUMBBELLS, _G.KETTLEBELL, _G.BARBELL),),
    ),
    Exercise(
        ExerciseKey.BULGARIAN_SPLIT_SQUAT,
        "Bulgarian split squat",
        _LEGS,
        (_any(_G.BENCH), _any(_G.DUMBBELLS)),
    ),
    Exercise(ExerciseKey.REVERSE_LUNGE, "Reverse lunge", _LEGS),
    Exercise(ExerciseKey.STEP_UP, "Step-up", _LEGS, (_any(_G.PLYO_BOX, _G.BENCH),)),
    Exercise(ExerciseKey.SINGLE_LEG_CALF_RAISE, "Single-leg calf raise", _LEGS),
    Exercise(ExerciseKey.SINGLE_LEG_GLUTE_BRIDGE, "Single-leg glute bridge", _LEGS),
    Exercise(ExerciseKey.KETTLEBELL_SWING, "Kettlebell swing", _LEGS, (_any(_G.KETTLEBELL),)),
    Exercise(ExerciseKey.BOX_JUMP, "Box jump", _LEGS, (_any(_G.PLYO_BOX),)),
    Exercise(
        ExerciseKey.BANDED_LATERAL_WALK,
        "Banded lateral walk",
        _LEGS,
        (_any(_G.RESISTANCE_BANDS),),
    ),
    Exercise(ExerciseKey.BACK_SQUAT, "Back squat", _LEGS, (_any(_G.BARBELL), _any(_G.SQUAT_RACK))),
    Exercise(ExerciseKey.LEG_PRESS, "Leg press", _LEGS, (_any(_G.LEG_PRESS),)),
    Exercise(ExerciseKey.DEAD_BUG, "Dead bug", _CORE),
    Exercise(ExerciseKey.SIDE_PLANK, "Side plank", _CORE, timed=True),
    Exercise(ExerciseKey.BIRD_DOG, "Bird dog", _CORE),
    Exercise(
        ExerciseKey.COPENHAGEN_PLANK, "Copenhagen plank", _CORE, (_any(_G.BENCH),), timed=True
    ),
    Exercise(
        ExerciseKey.SUITCASE_CARRY,
        "Suitcase carry",
        _CORE,
        (_any(_G.DUMBBELLS, _G.KETTLEBELL),),
        timed=True,
    ),
    Exercise(
        ExerciseKey.HANGING_KNEE_RAISE,
        "Hanging knee raise",
        _CORE,
        (_any(_G.PULL_UP_BAR),),
    ),
    Exercise(
        ExerciseKey.PALLOF_PRESS,
        "Pallof press",
        _CORE,
        (_any(_G.RESISTANCE_BANDS, _G.CABLE_MACHINE),),
    ),
    Exercise(ExerciseKey.PUSH_UP, "Push-up", _UPPER),
    Exercise(ExerciseKey.DUMBBELL_ROW, "Single-arm dumbbell row", _UPPER, (_any(_G.DUMBBELLS),)),
    Exercise(
        ExerciseKey.BAND_PULL_APART,
        "Band pull-apart",
        _UPPER,
        (_any(_G.RESISTANCE_BANDS),),
    ),
    Exercise(ExerciseKey.PULL_UP, "Pull-up", _UPPER, (_any(_G.PULL_UP_BAR),)),
    Exercise(
        ExerciseKey.DUMBBELL_BENCH_PRESS,
        "Dumbbell bench press",
        _UPPER,
        (_any(_G.BENCH), _any(_G.DUMBBELLS)),
    ),
    Exercise(
        ExerciseKey.OVERHEAD_PRESS,
        "Overhead press",
        _UPPER,
        (_any(_G.DUMBBELLS, _G.KETTLEBELL, _G.BARBELL),),
    ),
    Exercise(ExerciseKey.CABLE_ROW, "Cable row", _UPPER, (_any(_G.CABLE_MACHINE),)),
)

_GROUP_ORDER = (ExerciseGroup.LEGS, ExerciseGroup.CORE, ExerciseGroup.UPPER)
_BY_KEY: dict[ExerciseKey, Exercise] = {exercise.key: exercise for exercise in EXERCISES}


def exercise_name(key: ExerciseKey) -> str:
    """The name of the exercise in the catalog."""
    return _BY_KEY[key].name


def exercise(key: ExerciseKey) -> Exercise:
    """The exercise of the catalog with this key."""
    return _BY_KEY[key]


def allows(gear: frozenset[GearKey], exercise: Exercise) -> bool:
    """Whether the gear holds at least one item of each set that the exercise needs."""
    return all(options & gear for options in exercise.needs)


def suggest(gear: frozenset[GearKey]) -> list[Exercise]:
    """The exercises that the gear allows: legs, then core, then at most `MAX_UPPER` upper."""
    allowed = [exercise for exercise in EXERCISES if allows(gear, exercise)]
    suggested: list[Exercise] = []
    for group in _GROUP_ORDER:
        in_group = [exercise for exercise in allowed if exercise.group == group]
        suggested.extend(in_group[:MAX_UPPER] if group == ExerciseGroup.UPPER else in_group)
    return suggested


def gym_exercises(home: Sequence[ExerciseChoice]) -> list[Exercise]:
    """The exercises that full gear allows, less the home exercises that the runner turned down."""
    turned_down = {choice.exercise.key for choice in home if not choice.approved}
    return [exercise for exercise in suggest(FULL_GYM) if exercise.key not in turned_down]


def heavy_legs(session: LiftingSession) -> bool:
    """Whether the session holds at least `HEAVY_LEG_SETS` sets of legs exercises under load."""
    loaded = sum(
        e.sets
        for e in session.exercises
        if e.load_kg > 0 and _BY_KEY[e.exercise].group == ExerciseGroup.LEGS
    )
    return loaded >= HEAVY_LEG_SETS


def minutes(session: LiftingSession) -> float:
    """The length of the session: `MINUTES_PER_SET` for each set."""
    return sum(e.sets for e in session.exercises) * MINUTES_PER_SET


def groups(session: LiftingSession) -> tuple[ExerciseGroup, ...]:
    """The groups of the exercises of the session: legs, then core, then upper."""
    present = {_BY_KEY[e.exercise].group for e in session.exercises}
    return tuple(group for group in _GROUP_ORDER if group in present)
