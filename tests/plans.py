"""The design plan: a half marathon in 16 weeks that passes every guardrail, and its context.
Also a maintenance plan of 4 weeks at 24 mi that passes, and its context."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import count

from run_app.lifting import FULL_GYM, suggest
from run_app.models import (
    Disruption,
    DisruptionMode,
    Event,
    ExerciseKey,
    GearKey,
    GuardrailContext,
    LiftExercise,
    LiftingSession,
    Phase,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    Result,
    RunSession,
    RunStep,
    RunType,
    SkeletonWeek,
    StepKind,
    TuneUpRace,
    Weekday,
    WeeklyTemplate,
)
from run_app.pace_zones import pace_zones
from run_app.plan import MAINTENANCE_WEEKS, ZONE_OF, maintenance_weeks

MILE_M = 1609.344
LB_KG = 0.45359237
STARTS_ON = date(2026, 12, 7)
"""The Monday after Friday 2026-12-04."""
HALF = Event(name="Spring Half", distance_m=21_097.5, run_on=date(2027, 3, 28), goal_s=6300)
TEMPLATE = WeeklyTemplate(
    run_days=frozenset(
        {Weekday.TUESDAY, Weekday.WEDNESDAY, Weekday.THURSDAY, Weekday.SATURDAY, Weekday.SUNDAY}
    ),
    long_run_day=Weekday.SUNDAY,
    lifting_days=frozenset({Weekday.MONDAY, Weekday.FRIDAY}),
    max_session_min=75,
    max_long_run_min=180,
)
GEAR = frozenset({GearKey.DUMBBELLS, GearKey.KETTLEBELL, GearKey.BENCH})
ZONES = pace_zones(Result(21_097.5, 6300, date(2026, 11, 1), "Half"))
"""VDOT 42.6: the easy zone is 8:57 to 10:42 per mile."""

_PHASES = [Phase.BASE] * 5 + [Phase.BUILD] * 5 + [Phase.PEAK] * 3 + [Phase.TAPER] * 3
_VOLUMES_MI = [26, 28, 30, 33, 28, 34, 36, 30, 38, 40, 33, 42, 40, 32, 26, 18]
_LONG_RUNS_MI = [8, 9, 9, 10, 8, 11, 12, 9, 12, 13, 10, 14, 12, 10, 8, 13.1]
_LIFT_SETS = [20, 0, 20, 20, 20, 20, 20, 20, 20, 20, 12, 12, 12, 12, 12, 12]
"""Week 1 is the sum of its lifts. Week 2 has none: its Monday is off and its Friday reduced."""
_SESSIONS = [
    (1, 1, RunType.EASY, 5, ""),
    (1, 2, RunType.THRESHOLD, 5, "2 x 2 mi at threshold"),
    (1, 3, RunType.EASY, 4, ""),
    (1, 5, RunType.EASY, 4, ""),
    (1, 6, RunType.LONG, 8, ""),
    (2, 1, RunType.EASY, 5, ""),
    (2, 2, RunType.INTERVAL, 6, "6 x 800 m"),
    (2, 3, RunType.EASY, 5.5, ""),
    (2, 5, RunType.EASY, 2.5, ""),
    (2, 6, RunType.LONG, 9, ""),
]
"""(week, day after Monday, run type, miles, description). No run on Monday or Friday."""
_STEPS_MI = {
    (1, 2): (
        (StepKind.WARMUP, 0.5, 1, 0),
        (StepKind.WORK, 2, 2, 0.25),
        (StepKind.COOLDOWN, 0.25, 1, 0),
    ),
    (2, 2): (
        (StepKind.WARMUP, 1.5, 1, 0),
        (StepKind.WORK, 0.5, 6, 0.25),
        (StepKind.COOLDOWN, 0.25, 1, 0),
    ),
}
"""The steps of the hard sessions of `_SESSIONS`: (kind, miles, reps, recovery miles)."""
_X = ExerciseKey
_LIFTS = [
    (
        0,
        "Legs + core",
        [
            (_X.GOBLET_SQUAT, 3, 8, 25),
            (_X.ROMANIAN_DEADLIFT, 3, 8, 25),
            (_X.DEAD_BUG, 2, 10, 0),
            (_X.PUSH_UP, 2, 10, 0),
        ],
    ),
    (
        4,
        "Light legs + core",
        [
            (_X.REVERSE_LUNGE, 3, 10, 0),
            (_X.SINGLE_LEG_CALF_RAISE, 3, 12, 0),
            (_X.SIDE_PLANK, 2, 30, 0),
            (_X.DUMBBELL_ROW, 2, 10, 20),
        ],
    ),
]
"""(day after Monday, description, [(exercise, sets, reps, pounds)]) in week 1. Monday's lift is
heavy legs, two days before the threshold run. Friday's is body weight legs."""


def day(week: int, weekday: int) -> date:
    return STARTS_ON + timedelta(weeks=week - 1, days=weekday)


def run(
    on: date,
    run_type: RunType,
    miles: float,
    description: str = "",
    steps: Sequence[tuple[StepKind, float, int, float]] = (),
) -> RunSession:
    """A run session; its steps are (kind, miles, reps, recovery miles)."""
    return RunSession(
        on,
        run_type,
        miles * MILE_M,
        ZONE_OF[run_type],
        description,
        steps=tuple(RunStep(k, mi * MILE_M, reps, rec * MILE_M) for k, mi, reps, rec in steps),
    )


def lift(
    on: date, description: str, exercises: Sequence[tuple[ExerciseKey, int, int, float]]
) -> LiftingSession:
    """A lifting session with loads in pounds."""
    return LiftingSession(
        on,
        tuple(LiftExercise(key, sets, reps, lb * LB_KG) for key, sets, reps, lb in exercises),
        description,
    )


def allowed(gear: frozenset[GearKey]) -> frozenset[ExerciseKey]:
    """The suggested exercises for the gear, all approved."""
    return frozenset(exercise.key for exercise in suggest(gear))


def design_plan() -> Proposal:
    weeks = tuple(
        SkeletonWeek(n, day(n, 0), phase, volume * MILE_M, long_run * MILE_M, lift_sets=sets)
        for n, (phase, volume, long_run, sets) in enumerate(
            zip(_PHASES, _VOLUMES_MI, _LONG_RUNS_MI, _LIFT_SETS, strict=True), start=1
        )
    )
    sessions = tuple(
        run(day(w, d), t, mi, text, _STEPS_MI.get((w, d), ())) for w, d, t, mi, text in _SESSIONS
    )
    lifts = tuple(lift(day(1, d), text, exercises) for d, text, exercises in _LIFTS)
    return Proposal(weeks, sessions, lifts)


def active(proposal: Proposal, first_id: int = 1) -> Plan:
    """The proposal as the active half marathon plan, with session ids from `first_id`."""
    ids = count(first_id)
    at = datetime(2026, 12, 4, 18, tzinfo=UTC)
    return Plan(
        1,
        PlanKind.EVENT,
        PlanState.ACTIVE,
        HALF,
        STARTS_ON,
        24 * MILE_M,
        proposal.weeks,
        tuple(replace(s, id=next(ids)) for s in proposal.sessions),
        at,
        at,
        tuple(replace(s, id=next(ids)) for s in proposal.lifts),
    )


def without_lifts(proposal: Proposal) -> Proposal:
    """The proposal with no lifting sessions and no lifting load."""
    weeks = tuple(replace(week, lift_sets=0) for week in proposal.weeks)
    return Proposal(weeks, proposal.sessions)


def context() -> GuardrailContext:
    """The exercises for the home gym gear and for full gear, an off day and a reduced weekend."""
    return GuardrailContext(
        event=HALF,
        starts_on=STARTS_ON,
        template=TEMPLATE,
        baseline_weekly_m=24 * MILE_M,
        zones=ZONES,
        exercises=allowed(GEAR),
        disruptions=(
            Disruption(day(2, 0), day(2, 0), DisruptionMode.OFF),
            Disruption(day(2, 4), day(2, 5), DisruptionMode.REDUCED),
        ),
        gym_exercises=allowed(FULL_GYM),
    )


RACE_A = TuneUpRace("City 10K", 10_000, day(1, 6))
"""A 10K on Sunday of week 1, the long run day."""
RACE_B = TuneUpRace("Winter Half", 21_097.5, day(12, 4))
"""A half marathon on Friday of week 12: a skeleton week, a day with no run, and longer than the
maximum session length."""


def race(tune_up: TuneUpRace) -> RunSession:
    return RunSession(
        tune_up.run_on, RunType.RACE, tune_up.distance_m, ZONE_OF[RunType.RACE], tune_up.name
    )


def tune_up_plan() -> Proposal:
    """The design plan with race A in place of the 8 mi long run of week 1, which falls to 24.2 mi
    and has no long run, and race B in week 12."""
    plan = design_plan()
    sessions = tuple(s for s in plan.sessions if s.on != RACE_A.run_on)
    return replace(plan, sessions=(*sessions, race(RACE_A), race(RACE_B)))


def tune_up_context() -> GuardrailContext:
    return replace(context(), event=replace(HALF, tune_ups=(RACE_A, RACE_B)))


def with_week(
    proposal: Proposal,
    number: int,
    *,
    volume_mi: float | None = None,
    long_run_mi: float | None = None,
) -> Proposal:
    """The proposal with the volume or the long run of week `number` changed, in miles."""
    weeks = tuple(
        replace(
            week,
            volume_m=week.volume_m if volume_mi is None else volume_mi * MILE_M,
            long_run_m=week.long_run_m if long_run_mi is None else long_run_mi * MILE_M,
        )
        if week.number == number
        else week
        for week in proposal.weeks
    )
    return replace(proposal, weeks=weeks)


def with_run(proposal: Proposal, on: date, run_type: RunType, miles: float) -> Proposal:
    """The proposal with the session on `on` replaced by a run."""
    sessions = tuple(run(on, run_type, miles) if s.on == on else s for s in proposal.sessions)
    return replace(proposal, sessions=sessions)


MAINTENANCE_TEMPLATE = replace(
    TEMPLATE, lifting_days=frozenset({Weekday.TUESDAY, Weekday.THURSDAY})
)
_MAINTENANCE_WEEK = [
    (1, RunType.EASY, 5),
    (2, RunType.THRESHOLD, 4.5),
    (3, RunType.EASY, 4.5),
    (5, RunType.EASY, 2.5),
    (6, RunType.LONG, 7.5),
]
"""(day after Monday, run type, miles) of a 24 mi week, with a threshold run on Wednesday."""
_MAINTENANCE_LIFTS = [(1, _LIFTS[1][1], _LIFTS[1][2]), (3, _LIFTS[0][1], _LIFTS[0][2])]
"""Body weight legs on Tuesday, the day before the threshold run, and heavy legs on Thursday."""


def maintenance(proposal: Proposal) -> Proposal:
    """The proposal with its week rows derived again from its sessions, for weeks 1 to 4."""
    weeks = maintenance_weeks(
        STARTS_ON, range(1, MAINTENANCE_WEEKS + 1), proposal.sessions, proposal.lifts
    )
    return replace(proposal, weeks=weeks)


def _quality_steps(
    run_type: RunType, miles: float
) -> tuple[tuple[StepKind, float, int, float], ...]:
    """1 mi warm-up, the rest at threshold less a 1 mi cool-down; none for any other run."""
    if run_type is not RunType.THRESHOLD:
        return ()
    return (
        (StepKind.WARMUP, 1, 1, 0),
        (StepKind.WORK, miles - 2, 1, 0),
        (StepKind.COOLDOWN, 1, 1, 0),
    )


def maintenance_plan(volumes_mi: Sequence[float] = (24, 24, 24, 24)) -> Proposal:
    """4 full weeks: each run scaled to its week's volume, and lifts on Tuesday and Thursday."""
    sessions = tuple(
        run(day(w, d), t, mi * volume / 24, steps=_quality_steps(t, mi * volume / 24))
        for w, volume in enumerate(volumes_mi, start=1)
        for d, t, mi in _MAINTENANCE_WEEK
    )
    lifts = tuple(
        lift(day(w, d), text, exercises)
        for w in range(1, MAINTENANCE_WEEKS + 1)
        for d, text, exercises in _MAINTENANCE_LIFTS
    )
    return maintenance(Proposal((), sessions, lifts))


def maintenance_context(target_mi: float = 24, baseline_mi: float = 24) -> GuardrailContext:
    """No event, a weekly volume target, and lifting on Tuesday and Thursday."""
    return GuardrailContext(
        event=None,
        starts_on=STARTS_ON,
        template=MAINTENANCE_TEMPLATE,
        baseline_weekly_m=baseline_mi * MILE_M,
        zones=ZONES,
        exercises=allowed(GEAR),
        gym_exercises=allowed(FULL_GYM),
        weekly_target_m=target_mi * MILE_M,
    )
