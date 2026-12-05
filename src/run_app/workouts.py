"""Planned against done: the sets of a lifting session against the sets of its Hevy workout.

Loads are kilograms per implement, as the plan keeps them. The Settings unit applies only where
a load is shown.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from run_app.hevy import DoneSet, HevyWorkout, set_load_kg
from run_app.lifting import exercise, exercise_name
from run_app.models import ExerciseKey, LiftExercise, LiftingSession, SessionState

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


@dataclass(frozen=True)
class LiftReview:
    """A lifting session with its Hevy workout, if any, the comparison of the two, and the Hevy
    workouts of its plan week that link to no lifting session."""

    lift: LiftingSession
    workout: HevyWorkout | None
    results: tuple[ExerciseResult, ...]
    unlinked: tuple[HevyWorkout, ...]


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


def load_floors(
    lifts: Sequence[LiftingSession],
    results: Mapping[int, tuple[ExerciseResult, ...]],
    today: date,
) -> list[LiftingSession]:
    """The planned lifts from `today` on whose loads rise, with the raised loads.

    `results` holds the comparison of each lift with a Hevy workout, by session id. For each
    exercise of a planned lift, the latest earlier lift with a workout, with the same equipment
    profile and the same exercise, decides: when every planned set of it was done at the planned
    load, that planned load is a floor. A load never falls, and a body weight exercise has none.
    The floor is the planned load, not the done weight, so a weight that Hevy counts in another
    way never doubles a load.
    """
    done = sorted(
        (lift for lift in lifts if lift.id is not None and lift.id in results),
        key=lambda lift: (lift.on, lift.id or 0),
    )
    raised: list[LiftingSession] = []
    for lift in lifts:
        if lift.state is not SessionState.PLANNED or lift.on < today:
            continue
        earlier = [d for d in done if d.on < lift.on and d.profile is lift.profile]
        exercises = tuple(_floor(planned, earlier, results) for planned in lift.exercises)
        if exercises != lift.exercises:
            raised.append(replace(lift, exercises=exercises))
    return raised


def _floor(
    planned: LiftExercise,
    earlier: Sequence[LiftingSession],
    results: Mapping[int, tuple[ExerciseResult, ...]],
) -> LiftExercise:
    if planned.load_kg == 0:
        return planned
    for lift in reversed(earlier):
        result = next(
            (r for r in results[lift.id or 0] if r.exercise is planned.exercise),
            None,
        )
        if result is not None and result.planned is not None:
            floor = result.planned.load_kg if result.outcome == "in_full" else 0
            return replace(planned, load_kg=max(planned.load_kg, floor))
    return planned
