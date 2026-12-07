"""What the app sends to Hevy for each lifting session: one routine, built from the session.

"Routine", "routine folder" and "exercise template" are Hevy's own words. They name Hevy's records
only; the app's own records stay lifting sessions and exercises.

Identity: a routine belongs to a slot, never to a session id. A slot is the date of a lifting
session and its position among the active plan's lifts on that date, ordered by session id. An
approve re-inserts the session rows with new ids, but a rebuild, a profile switch, a hand mark or a
new plan keeps the slot, so the same routine is updated and no second one is made.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from run_app.lifting import exercise
from run_app.models import ExerciseGroup, ExerciseKey, GearKey, LiftingSession

FOLDER_TITLE = "RUN"
"""The title of the Hevy routine folder that holds the app's routines."""

ROUTINE_NOTE = "Planned by run. Changes here are replaced when the plan changes."
REMOVED_NOTE = "This session is no longer in the plan. You can delete this routine."

type ExerciseType = Literal[
    "weight_reps",
    "reps_only",
    "bodyweight_reps",
    "bodyweight_assisted_reps",
    "duration",
    "weight_duration",
    "distance_duration",
    "short_distance_weight",
]
type Equipment = Literal[
    "none",
    "barbell",
    "dumbbell",
    "kettlebell",
    "machine",
    "plate",
    "resistance_band",
    "suspension",
    "other",
]
type MuscleGroup = Literal["quadriceps", "abdominals", "upper_back"]
"""The muscle groups of Hevy that the app uses: one for each exercise group."""


@dataclass(frozen=True)
class StoredHevyKey:
    """The Hevy API key on the server, and the id of the Hevy user it belongs to."""

    api_key: str = field(repr=False)
    user_id: str


@dataclass(frozen=True)
class HevyConnection:
    """Whether a Hevy key is stored, and when it was. The key itself never leaves the server."""

    connected: bool
    connected_at: datetime | None = None


@dataclass(frozen=True)
class HevyUser:
    id: str
    is_pro: bool


@dataclass(frozen=True)
class HevyTemplate:
    """A Hevy exercise template: a built-in one, or a custom one of the account."""

    id: str
    title: str
    custom: bool


@dataclass(frozen=True)
class CustomTemplate:
    """A custom exercise template for Hevy to make."""

    title: str
    exercise_type: ExerciseType
    equipment: Equipment
    muscle_group: MuscleGroup


@dataclass(frozen=True)
class HevyFolder:
    id: int
    title: str


@dataclass(frozen=True)
class RoutineSet:
    """One set: repetitions, or seconds for a timed exercise. The load is per implement."""

    reps: int | None
    duration_s: int | None
    weight_kg: float | None


@dataclass(frozen=True)
class RoutineExercise:
    """`rest_s` is the rest timer between sets. A draft stored before rest timers has None, so it
    differs from the session's draft and the routine is sent again."""

    template_id: str
    sets: tuple[RoutineSet, ...]
    rest_s: int | None = None


@dataclass(frozen=True)
class RoutineDraft:
    """The routine for one lifting session. Two drafts are equal when nothing to send changed."""

    title: str
    notes: str
    folder_id: int | None
    exercises: tuple[RoutineExercise, ...]


@dataclass(frozen=True)
class HevyRoutine:
    """A routine as Hevy lists it."""

    id: str
    title: str
    folder_id: int | None


@dataclass(frozen=True, order=True)
class RoutineSlot:
    """The date of a lifting session and its 0-based position among the lifts on that date."""

    on: date
    slot: int


class RoutineState(StrEnum):
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    REMOVED = "removed"
    """The session left the plan. Its routine is retitled and can be reused for another slot."""


@dataclass(frozen=True)
class RoutineRecord:
    """What the app knows of the routine of one slot. Times are UTC."""

    slot: RoutineSlot
    routine_id: str | None
    title: str
    state: RoutineState
    draft: RoutineDraft | None
    sent_at: datetime | None = None
    error: str | None = None
    retry_at: datetime | None = None


@dataclass(frozen=True)
class RoutineStatus:
    """What the app shows for one lifting session."""

    session_id: int
    state: Literal["sent", "waiting", "failed"]
    sent_at: datetime | None = None
    error: str | None = None
    retry_at: datetime | None = None


@dataclass(frozen=True)
class DoneSet:
    """One set as the runner logged it in Hevy. `kind` is Hevy's set type: normal, warmup,
    dropset or failure."""

    kind: str
    reps: int | None
    duration_s: int | None
    weight_kg: float | None


@dataclass(frozen=True)
class DoneExercise:
    template_id: str
    title: str
    sets: tuple[DoneSet, ...]


@dataclass(frozen=True)
class HevyWorkout:
    """A Hevy workout: what the runner did in Hevy, from a routine or not. Times are UTC.

    `body` is the workout as the app keeps it, so that it can be read again later.
    """

    id: str
    title: str
    routine_id: str | None
    started_at: datetime
    ended_at: datetime
    updated_at: datetime
    exercises: tuple[DoneExercise, ...]
    body: str = field(repr=False)


@dataclass(frozen=True)
class DeletedWorkout:
    """A Hevy workout that the runner deleted in Hevy."""

    id: str
    deleted_at: datetime | None


def event_at(event: HevyWorkout | DeletedWorkout) -> datetime | None:
    """The time of a workout event, which `since` filters on: the workout's `updated_at`, or
    the time of the delete when Hevy gives it. ASSUMED, as the names are."""
    return event.updated_at if isinstance(event, HevyWorkout) else event.deleted_at


@dataclass(frozen=True)
class WorkoutRead:
    """Where the next read of the Hevy workouts starts, when the last read ran, and why it
    failed. Times are UTC. A read that failed keeps `since`, so nothing is skipped."""

    since: datetime | None = None
    read_at: datetime | None = None
    error: str | None = None


_K = ExerciseKey
HEVY_TITLES: dict[ExerciseKey, str] = {
    _K.GOBLET_SQUAT: "Goblet Squat",
    _K.ROMANIAN_DEADLIFT: "Romanian Deadlift (Dumbbell)",
    _K.BULGARIAN_SPLIT_SQUAT: "Bulgarian Split Squat",
    _K.REVERSE_LUNGE: "Reverse Lunge",
    _K.STEP_UP: "Step Up",
    _K.SINGLE_LEG_CALF_RAISE: "Single Leg Standing Calf Raise",
    _K.SINGLE_LEG_GLUTE_BRIDGE: "Single Leg Glute Bridge",
    _K.KETTLEBELL_SWING: "Kettlebell Swing",
    _K.BOX_JUMP: "Box Jump",
    _K.BANDED_LATERAL_WALK: "Lateral Band Walks",
    _K.BACK_SQUAT: "Squat (Barbell)",
    _K.LEG_PRESS: "Leg Press (Machine)",
    _K.DEAD_BUG: "Dead Bug",
    _K.SIDE_PLANK: "Side Plank",
    _K.BIRD_DOG: "Bird Dog",
    _K.COPENHAGEN_PLANK: "Copenhagen Plank",
    _K.SUITCASE_CARRY: "Suitcase Carry",
    _K.HANGING_KNEE_RAISE: "Hanging Knee Raise",
    _K.PALLOF_PRESS: "Pallof Press",
    _K.PUSH_UP: "Push Up",
    _K.DUMBBELL_ROW: "Dumbbell Row",
    _K.BAND_PULL_APART: "Band Pullaparts",
    _K.PULL_UP: "Pull Up",
    _K.DUMBBELL_BENCH_PRESS: "Bench Press (Dumbbell)",
    _K.OVERHEAD_PRESS: "Overhead Press (Dumbbell)",
    _K.CABLE_ROW: "Seated Cable Row - V Grip (Cable)",
}
"""The titles of Hevy's built-in exercise templates to try first. ASSUMED: not read from Hevy.
A wrong title only means that the app makes a custom template with the catalog name."""

_EQUIPMENT: tuple[tuple[GearKey, Equipment], ...] = (
    (GearKey.DUMBBELLS, "dumbbell"),
    (GearKey.KETTLEBELL, "kettlebell"),
    (GearKey.BARBELL, "barbell"),
    (GearKey.RESISTANCE_BANDS, "resistance_band"),
    (GearKey.LEG_PRESS, "machine"),
    (GearKey.CABLE_MACHINE, "machine"),
)
"""The gear that gives a custom template its equipment, the first match winning."""
_LOADED: frozenset[Equipment] = frozenset({"dumbbell", "kettlebell", "barbell", "machine"})
_MUSCLES: dict[ExerciseGroup, MuscleGroup] = {
    ExerciseGroup.LEGS: "quadriceps",
    ExerciseGroup.CORE: "abdominals",
    ExerciseGroup.UPPER: "upper_back",
}


def _equipment(gear: frozenset[GearKey]) -> Equipment:
    for key, equipment in _EQUIPMENT:
        if key in gear:
            return equipment
    return "none"


def custom_template(key: ExerciseKey) -> CustomTemplate:
    """The custom template for an exercise that Hevy has no built-in template for."""
    item = exercise(key)
    equipment = _equipment(frozenset[GearKey]().union(*item.needs))
    loaded = equipment in _LOADED
    exercise_type: ExerciseType
    if item.timed:
        exercise_type = "weight_duration" if loaded else "duration"
    else:
        exercise_type = "weight_reps" if loaded else "bodyweight_reps"
    return CustomTemplate(item.name, exercise_type, equipment, _MUSCLES[item.group])


def slots(lifts: Iterable[LiftingSession]) -> dict[RoutineSlot, LiftingSession]:
    """Each lift by its slot: its date, and its position on that date by session id."""
    found: dict[RoutineSlot, LiftingSession] = {}
    counts: dict[date, int] = {}
    for lift in sorted(lifts, key=lambda lift: (lift.on, lift.id or 0)):
        slot = counts.get(lift.on, 0)
        counts[lift.on] = slot + 1
        found[RoutineSlot(lift.on, slot)] = lift
    return found


def day_title(on: date) -> str:
    """The date in a routine title, for example "Tue Dec 8"."""
    return f"{on:%a %b} {on.day}"


def routine_title(lift: LiftingSession, slot: int) -> str:
    """For example "RUN · Lift A · Tue Dec 8". The date and slot make each title unique."""
    title = f"{FOLDER_TITLE} · {lift.description or 'Lifting'} · {day_title(lift.on)}"
    return f"{title} ({slot + 1})" if slot > 0 else title


def removed_title(on: date) -> str:
    return f"{FOLDER_TITLE} · not in the plan · {day_title(on)}"


def set_weight_kg(load_kg: float) -> float | None:
    """The weight of one set: the load per implement, ASSUMED to be what Hevy expects.
    Body weight sends no weight."""
    return None if load_kg == 0 else round(load_kg, 2)


def set_load_kg(weight_kg: float | None) -> float:
    """The load per implement of a set that Hevy holds: the reverse of `set_weight_kg`, and the
    one place to change if Hevy's weight turns out to be the total of both implements. No weight
    is body weight."""
    return 0.0 if weight_kg is None else weight_kg


def routine_draft(
    lift: LiftingSession,
    slot: int,
    templates: Mapping[ExerciseKey, HevyTemplate],
    folder_id: int | None,
) -> RoutineDraft | None:
    """The routine of a lifting session, or None while an exercise has no template yet."""
    exercises: list[RoutineExercise] = []
    for planned in lift.exercises:
        template = templates.get(planned.exercise)
        if template is None:
            return None
        timed = exercise(planned.exercise).timed
        one = RoutineSet(
            reps=None if timed else planned.reps,
            duration_s=planned.reps if timed else None,
            weight_kg=set_weight_kg(planned.load_kg),
        )
        exercises.append(RoutineExercise(template.id, (one,) * planned.sets, planned.rest_s))
    return RoutineDraft(routine_title(lift, slot), ROUTINE_NOTE, folder_id, tuple(exercises))
