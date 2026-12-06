"""Planned against done: the sets of a lifting session against the sets of its Hevy workout.

Loads are kilograms per implement, as the plan keeps them. The Settings unit applies only where
a load is shown.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from run_app.hevy import DoneSet, HevyWorkout, set_load_kg
from run_app.lifting import exercise, exercise_name
from run_app.models import ExerciseKey, LiftExercise, LiftingSession

LOAD_TOLERANCE_KG = 0.25
"""How much lighter than planned a done set may be and still count at the planned load: a load
in pounds, rounded to kilograms, comes back a little lighter."""
WARM_UP = "warmup"

type Outcome = Literal["in_full", "partial", "not_done", "not_planned"]


@dataclass(frozen=True)
class ExerciseResult:
    """One exercise of the session or of the workout. `planned` is None for an exercise done
    in Hevy and not in the plan; `done` holds the sets done, warm-ups left out."""

    title: str
    exercise: ExerciseKey | None
    planned: LiftExercise | None
    timed: bool
    done: tuple[DoneSet, ...]
    outcome: Outcome


def done_at_load(done: DoneSet, planned: LiftExercise, *, timed: bool) -> bool:
    """Whether a done set meets one planned set: the reps, or the seconds of a timed exercise,
    and the load within LOAD_TOLERANCE_KG. A body weight exercise needs no load."""
    amount = done.duration_s if timed else done.reps
    if amount is None or amount < planned.reps:
        return False
    return (
        planned.load_kg == 0 or set_load_kg(done.weight_kg) >= planned.load_kg - LOAD_TOLERANCE_KG
    )


def _outcome(planned: LiftExercise, done: tuple[DoneSet, ...], *, timed: bool) -> Outcome:
    if not done:
        return "not_done"
    met = sum(done_at_load(one, planned, timed=timed) for one in done)
    return "in_full" if met >= planned.sets else "partial"


def compare(
    lift: LiftingSession, workout: HevyWorkout, keys: Mapping[str, ExerciseKey]
) -> tuple[ExerciseResult, ...]:
    """One row per planned exercise, in plan order, with the sets of the first exercise of the
    workout that is the same exercise. Then one row per exercise of the workout that matches
    none, such as an exercise done in place of a planned one. `keys` gives the exercise of each
    Hevy template id."""
    left = list(workout.exercises)
    results: list[ExerciseResult] = []
    for planned in lift.exercises:
        timed = exercise(planned.exercise).timed
        match = next((e for e in left if keys.get(e.template_id) == planned.exercise), None)
        done: tuple[DoneSet, ...] = ()
        if match is not None:
            left.remove(match)
            done = tuple(one for one in match.sets if one.kind != WARM_UP)
        outcome = _outcome(planned, done, timed=timed)
        name = exercise_name(planned.exercise)
        results.append(ExerciseResult(name, planned.exercise, planned, timed, done, outcome))
    for extra in left:
        key = keys.get(extra.template_id)
        timed = key is not None and exercise(key).timed
        done = tuple(one for one in extra.sets if one.kind != WARM_UP)
        results.append(ExerciseResult(extra.title, key, None, timed, done, "not_planned"))
    return tuple(results)
