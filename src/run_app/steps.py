"""The steps of a hard session: their pace zones, their checks, and their fit to a new distance."""

from collections.abc import Sequence
from dataclasses import replace
from itertools import pairwise
from math import inf

from run_app.models import (
    DistanceUnit,
    Lap,
    LapMatching,
    LegKind,
    PaceZoneName,
    PaceZones,
    RunSession,
    RunStep,
    RunType,
    StepKind,
    StepLeg,
)
from run_app.units import meters_per

STEP_RUNS = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})
"""The run types that have steps: the hard sessions."""
STEP_TOLERANCE_M = 50.0
"""How far the steps of a session may add up from its distance, in meters."""
MATCH_MAX_MISS = 0.5
"""The laps do not fit a leg whose distance they miss by more than this share of it."""
MATCH_MAX_OFF_S_PER_KM = 20.0
"""The laps do not fit a leg whose pace is more than this far outside its pace zone."""
MATCH_PACE_SCALE_S_PER_KM = 15.0
"""In the cost of a matching, this far outside the zone weighs as much as missing a whole leg's
distance."""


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


def step_legs(session: RunSession) -> tuple[StepLeg, ...]:
    """The legs of a session's steps, in order: a work step with reps gives a leg for each rep
    and for each recovery between them."""
    legs: list[StepLeg] = []
    for step in session.steps:
        zone = step_zone(step, session)
        if step.kind is StepKind.WARMUP:
            legs.append(StepLeg(LegKind.WARMUP, step.distance_m, zone))
        elif step.kind is StepKind.COOLDOWN:
            legs.append(StepLeg(LegKind.COOLDOWN, step.distance_m, zone))
        else:
            for rep in range(step.reps):
                if rep > 0 and step.recovery_m > 0:
                    legs.append(StepLeg(LegKind.RECOVERY, step.recovery_m, PaceZoneName.EASY))
                legs.append(StepLeg(LegKind.REP, step.distance_m, zone))
    return tuple(legs)


def match_laps(
    laps: Sequence[Lap], legs: Sequence[StepLeg], zones: PaceZones | None
) -> LapMatching | None:
    """The split of the laps, in order, into one run of laps for each leg, whose laps best fit
    the distance and the pace zone of each leg. None with fewer laps than legs. The laps do not
    fit when a leg in the best split misses its distance by more than `MATCH_MAX_MISS` or runs
    more than `MATCH_MAX_OFF_S_PER_KM` outside its zone. With no pace zones, only the distances
    count."""
    if not legs or len(laps) < len(legs):
        return None
    fits = _LapFit(laps, zones)
    cuts = _best_cuts(fits, legs, len(laps))
    matching: list[int] = []
    fit = True
    for index, (leg, (start, end)) in enumerate(zip(legs, pairwise(cuts), strict=True)):
        miss, off = fits.fit(leg, start, end)
        fit = fit and miss <= MATCH_MAX_MISS and off <= MATCH_MAX_OFF_S_PER_KM
        matching += [index] * (end - start)
    return LapMatching(tuple(matching), fit)


class _LapFit:
    """How well a run of laps fits a leg."""

    def __init__(self, laps: Sequence[Lap], zones: PaceZones | None) -> None:
        self._zones = {z.name: z for z in zones.zones} if zones is not None else {}
        self._meters = [0.0]
        self._seconds = [0.0]
        for lap in laps:
            self._meters.append(self._meters[-1] + lap.distance_m)
            self._seconds.append(self._seconds[-1] + lap.timer_s)

    def fit(self, leg: StepLeg, start: int, end: int) -> tuple[float, float]:
        """How far laps `start` up to `end` miss the leg: the share of its distance, and the s/km
        outside its zone."""
        distance_m = self._meters[end] - self._meters[start]
        miss = abs(distance_m - leg.distance_m) / leg.distance_m if leg.distance_m > 0 else 0.0
        zone = self._zones.get(leg.zone)
        if zone is None or distance_m <= 0:
            return miss, 0.0
        pace = (self._seconds[end] - self._seconds[start]) * 1000 / distance_m
        return miss, max(zone.fast_s_per_km - pace, pace - zone.slow_s_per_km, 0.0)

    def cost(self, leg: StepLeg, start: int, end: int) -> float:
        miss, off = self.fit(leg, start, end)
        return miss + off / MATCH_PACE_SCALE_S_PER_KM


def _best_cuts(fits: _LapFit, legs: Sequence[StepLeg], laps: int) -> list[int]:
    """The lap where each leg starts, then the lap count: the split of the lowest total cost, with
    at least one lap in each leg."""
    legs_n = len(legs)
    # best[j][i]: the lowest cost of the first i laps split over the first j legs.
    best = [[inf] * (laps + 1) for _ in range(legs_n + 1)]
    cut = [[0] * (laps + 1) for _ in range(legs_n + 1)]
    best[0][0] = 0.0
    for j in range(1, legs_n + 1):
        for i in range(j, laps - (legs_n - j) + 1):
            for k in range(j - 1, i):
                total = best[j - 1][k] + fits.cost(legs[j - 1], k, i)
                if total < best[j][i]:
                    best[j][i], cut[j][i] = total, k
    cuts = [laps]
    for j in range(legs_n, 0, -1):
        cuts.append(cut[j][cuts[-1]])
    return cuts[::-1]


def matching_fits(matching: Sequence[int], laps: int, legs: int) -> bool:
    """Whether a matching gives each of `laps` laps a leg of `legs`, with the legs in order."""
    return (
        len(matching) == laps
        and all(0 <= leg < legs for leg in matching)
        and all(a <= b for a, b in pairwise(matching))
    )


def steps_key(steps: Sequence[RunStep]) -> str:
    """The steps as text, to tell whether they changed: kind, meters, reps and recovery."""
    return ";".join(
        f"{s.kind.value},{round(s.distance_m)},{s.reps},{round(s.recovery_m)}" for s in steps
    )
