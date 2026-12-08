"""The steps of a hard session: their pace zones, their checks, and their fit to a new distance."""

from collections.abc import Sequence
from dataclasses import replace

from run_app.models import (
    DistanceUnit,
    PaceZoneName,
    PaceZones,
    RunSession,
    RunStep,
    RunType,
    StepKind,
)
from run_app.units import meters_per

STEP_RUNS = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})
"""The run types that have steps: the hard sessions."""
STEP_TOLERANCE_M = 50.0
"""How far the steps of a session may add up from its distance, in meters."""


def step_zone(step: RunStep, session: RunSession) -> PaceZoneName:
    """The pace zone of a step: the session's zone for a work step, easy for the rest."""
    return session.pace_zone if step.kind is StepKind.WORK else PaceZoneName.EASY


def steps_m(steps: Sequence[RunStep]) -> float:
    """The distance of the steps, the recoveries between reps included."""
    return sum(step.length_m for step in steps)


def step_problem(session: RunSession) -> str | None:
    """What is wrong with the steps of a run session, or None. A hard session may have no steps:
    a session from before steps. Any other run has none."""
    steps = session.steps
    if session.run_type not in STEP_RUNS:
        return None if not steps else f"A {session.run_type} run has no steps."
    if not steps:
        return None
    order = _order_problem(steps)
    if order is not None:
        return order
    total = steps_m(steps)
    if abs(total - session.distance_m) > STEP_TOLERANCE_M:
        return (
            f"The steps add up to {total / 1000:.2f} km; the session is "
            f"{session.distance_m / 1000:.2f} km."
        )
    return None


def _order_problem(steps: Sequence[RunStep]) -> str | None:
    """At least one work step, a warm-up only first and a cool-down only last, and each step a
    distance."""
    if not any(step.kind is StepKind.WORK for step in steps):
        return "A hard session needs at least one work step."
    last = len(steps) - 1
    for index, step in enumerate(steps):
        if step.kind is StepKind.WARMUP and index != 0:
            return "Only the first step may be a warm-up."
        if step.kind is StepKind.COOLDOWN and index != last:
            return "Only the last step may be a cool-down."
        if step.distance_m <= 0 or step.reps < 1 or step.recovery_m < 0:
            return "Each step needs a distance, at least 1 rep and no negative recovery."
    return None


def fit_steps(
    steps: Sequence[RunStep], distance_m: float, unit: DistanceUnit
) -> tuple[RunStep, ...]:
    """The steps for a session of `distance_m`: the warm-up and cool-down take the change, the
    warm-up to 0.1 of the unit and the cool-down the rest. When they cannot, every step scales."""
    total = steps_m(steps)
    if not steps or abs(total - distance_m) < 1:
        return tuple(steps)
    easy = [s for s in steps if s.kind is not StepKind.WORK]
    easy_m = sum(s.distance_m for s in easy)
    left = easy_m + distance_m - total
    per = meters_per(unit)
    if easy and left > 0:
        warm = next((s for s in easy if s.kind is StepKind.WARMUP), None)
        cool = next((s for s in easy if s.kind is StepKind.COOLDOWN), None)
        if warm is None or cool is None:
            warm_m = cool_m = left
        else:
            warm_m = round(warm.distance_m * left / easy_m / per, 1) * per
            cool_m = left - warm_m
        if (warm is None or warm_m > 0) and (cool is None or cool_m > 0):
            sizes = {StepKind.WARMUP: warm_m, StepKind.COOLDOWN: cool_m}
            return tuple(
                s if s.kind is StepKind.WORK else replace(s, distance_m=sizes[s.kind])
                for s in steps
            )
    return scale_steps(steps, distance_m / total)


def scale_steps(steps: Sequence[RunStep], scale: float) -> tuple[RunStep, ...]:
    """Every step and recovery `scale` times as long."""
    return tuple(
        replace(s, distance_m=s.distance_m * scale, recovery_m=s.recovery_m * scale) for s in steps
    )


def steps_minutes(session: RunSession, zones: PaceZones, *, slow: bool) -> float | None:
    """The minutes of a session's steps, each at its zone's slow end or middle. None with no
    steps or a missing zone."""
    paces = {
        z.name: z.slow_s_per_km if slow else (z.slow_s_per_km + z.fast_s_per_km) / 2
        for z in zones.zones
    }
    seconds = 0.0
    for step in session.steps:
        zone = step_zone(step, session)
        if zone not in paces or PaceZoneName.EASY not in paces:
            return None
        work_m = step.reps * step.distance_m
        recovery_m = (step.reps - 1) * step.recovery_m
        seconds += work_m / 1000 * paces[zone] + recovery_m / 1000 * paces[PaceZoneName.EASY]
    return seconds / 60 if session.steps else None
