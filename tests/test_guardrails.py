import itertools
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date

import pytest

from run_app.disruptions import apply_rules, as_of
from run_app.guardrail_limits import taper_weeks
from run_app.guardrails import check
from run_app.models import (
    AdjustedSession,
    BodyPart,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    EquipmentProfile,
    ExerciseKey,
    GearKey,
    Guardrail,
    GuardrailContext,
    LiftExercise,
    LiftingSession,
    Niggle,
    PaceZoneName,
    Phase,
    Plan,
    PlanLimits,
    Proposal,
    RunSession,
    RunType,
    SessionState,
    Side,
    TuneUpRace,
    Weekday,
)
from run_app.niggles import apply_niggles
from run_app.plan import week_of
from run_app.recovery import recovery_block
from run_app.sick import ramp_changes, sick_changes
from tests.plans import (
    GEAR,
    HALF,
    LB_KG,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    RACE_A,
    RACE_B,
    STARTS_ON,
    ZONES,
    active,
    allowed,
    context,
    day,
    design_plan,
    lift,
    maintenance,
    maintenance_context,
    maintenance_plan,
    race,
    run,
    tune_up_context,
    tune_up_plan,
    with_run,
    with_week,
    without_lifts,
)

Breaker = Callable[[Proposal, GuardrailContext], tuple[Proposal, GuardrailContext]]


def _plan(change: Callable[[Proposal], Proposal]) -> Breaker:
    return lambda proposal, context: (change(proposal), context)


def _context(change: Callable[[GuardrailContext], GuardrailContext]) -> Breaker:
    return lambda proposal, context: (proposal, change(context))


def _lift_sets(proposal: Proposal, number: int, sets: int) -> Proposal:
    """The proposal with the lifting load of week `number` changed."""
    weeks = tuple(replace(w, lift_sets=sets) if w.number == number else w for w in proposal.weeks)
    return replace(proposal, weeks=weeks)


def _exercise(
    proposal: Proposal, day_of: date, key: ExerciseKey, **changes: ExerciseKey | int
) -> Proposal:
    """The proposal with the exercise `key` of the lift on `day_of` changed."""
    lift = next(lift for lift in proposal.lifts if lift.on == day_of)
    exercises = tuple(replace(e, **changes) if e.exercise == key else e for e in lift.exercises)
    return _lifts(proposal, day_of, exercises=exercises)


def _with_lift(proposal: Proposal, lift: LiftingSession) -> Proposal:
    """The proposal with one more lift, whose sets add to the lifting load of its week."""
    number, sets = week_of(STARTS_ON, lift.on), sum(e.sets for e in lift.exercises)
    weeks = tuple(
        replace(w, lift_sets=w.lift_sets + sets) if w.number == number else w
        for w in proposal.weeks
    )
    return replace(proposal, weeks=weeks, lifts=(*proposal.lifts, lift))


def _lifts(
    proposal: Proposal,
    day_of: date,
    **changes: date | tuple[LiftExercise, ...] | EquipmentProfile | SessionState | str,
) -> Proposal:
    """The proposal with the lift on `day_of` changed."""
    lifts = tuple(
        replace(lift, **changes) if lift.on == day_of else lift for lift in proposal.lifts
    )
    return replace(proposal, lifts=lifts)


def _heavy_friday(proposal: Proposal) -> Proposal:
    """Friday's lift of week 1 with 25 lb on its 6 sets of legs, and a threshold run on Saturday."""
    legs = {ExerciseKey.REVERSE_LUNGE, ExerciseKey.SINGLE_LEG_CALF_RAISE}
    friday = next(lift for lift in proposal.lifts if lift.on == day(1, 4))
    exercises = tuple(
        replace(e, load_kg=25 * LB_KG) if e.exercise in legs else e for e in friday.exercises
    )
    proposal = _lifts(proposal, day(1, 4), exercises=exercises)
    return with_run(proposal, day(1, 5), RunType.THRESHOLD, 4)


def _heavy_saturday(
    proposal: Proposal, context: GuardrailContext
) -> tuple[Proposal, GuardrailContext]:
    """Saturday is a lifting day, and Monday's heavy lift of week 1 moves to it."""
    lifting_days = context.template.lifting_days | {Weekday.SATURDAY}
    return (
        _lifts(proposal, day(1, 0), on=day(1, 5)),
        replace(context, template=replace(context.template, lifting_days=lifting_days)),
    )


def _off_day_run(
    proposal: Proposal, context: GuardrailContext
) -> tuple[Proposal, GuardrailContext]:
    """A run on Monday of week 2, the off day, with Monday made a run day."""
    run_days = context.template.run_days | {Weekday.MONDAY}
    return (
        replace(proposal, sessions=(*proposal.sessions, run(day(2, 0), RunType.EASY, 1))),
        replace(context, template=replace(context.template, run_days=run_days)),
    )


BREAKERS: dict[Guardrail, list[Breaker]] = {
    Guardrail.WEEKLY_INCREASE: [
        # Week 4 at 34.5 mi is 15% over the 30 mi of week 3.
        _plan(lambda p: with_week(p, 4, volume_mi=34.5)),
        # Week 1 at 27 mi is 12% over the baseline of 24 mi.
        _plan(lambda p: with_week(p, 1, volume_mi=27)),
    ],
    # The first week of the event plan is near the recent weekly miles, not near zero: from a 36 mi
    # baseline, week 1 at 26 mi is 72% (min 75%), and 74% just fails.
    Guardrail.START_VOLUME: [
        _context(lambda c: replace(c, baseline_weekly_m=36 * MILE_M)),
        _context(lambda c: replace(c, baseline_weekly_m=26 / 0.74 * MILE_M)),
    ],
    Guardrail.LONG_RUN_SHARE: [
        # A 13 mi long run is 36% of the 36 mi of week 7.
        _plan(lambda p: with_week(p, 7, long_run_mi=13)),
        # The runner's long run share of 25% is under the design plan's long runs.
        _context(lambda c: replace(c, template=replace(c.template, long_run_share_max=0.25))),
        # So is a plan type's long run share of 25%.
        _context(lambda c: replace(c, limits=PlanLimits(long_run_share_max=0.25))),
    ],
    Guardrail.LONG_RUN_MAX: [
        # The runner's longest long run of 7 mi is under the 8 mi long run of week 1, and the
        # skeleton long runs after it.
        _context(lambda c: replace(c, template=replace(c.template, long_run_max_m=7 * MILE_M))),
        # So is a plan type's longest long run of 7 mi.
        _context(lambda c: replace(c, limits=PlanLimits(long_run_max_m=7 * MILE_M))),
    ],
    # Thursday of week 1 turns to threshold, the day after Wednesday's threshold run.
    Guardrail.HARD_DAYS: [_plan(lambda p: with_run(p, day(1, 3), RunType.THRESHOLD, 4))],
    Guardrail.HEAVY_LEGS: [
        # Heavy legs on Friday of week 1, the day before a threshold run.
        _plan(_heavy_friday),
        # Heavy legs on Saturday of week 1, the day before the long run.
        _heavy_saturday,
    ],
    Guardrail.TAPER: [
        # Week 15 at 30 mi is 94% of the 32 mi of week 14.
        _plan(lambda p: with_week(p, 15, volume_mi=30)),
        # Week 14 is a peak week, but the last 3 weeks taper.
        _plan(
            lambda p: replace(
                p,
                weeks=tuple(replace(w, phase=Phase.PEAK) if w.number == 14 else w for w in p.weeks),
            )
        ),
        # A plan type with a 4 week taper: week 13 is a peak week.
        _context(lambda c: replace(c, limits=PlanLimits(taper_weeks=4))),
        # A plan type whose taper weeks drop to at most 50% of the week before.
        _context(lambda c: replace(c, limits=PlanLimits(taper_week_max=0.5))),
    ],
    Guardrail.PHASES: [
        # A plan type with no base or peak weeks: weeks 1 to 5 must be build weeks.
        _context(lambda c: replace(c, limits=PlanLimits(phases=(0, 13, 0, 3)))),
        # A plan type with a 10 week peak and a 10 week taper needs 21 weeks.
        _context(lambda c: replace(c, limits=PlanLimits(phases=(0, 1, 10, 10)))),
    ],
    Guardrail.DISRUPTIONS: [
        # The Saturday run of the reduced weekend grows to 4 mi, 43 min. Thursday gives back 1.5 mi.
        _plan(
            lambda p: with_run(with_run(p, day(2, 5), RunType.EASY, 4), day(2, 3), RunType.EASY, 4)
        ),
        # Friday's lift of week 1 comes again on Friday of week 2, in the reduced weekend.
        _plan(lambda p: _with_lift(p, replace(p.lifts[1], on=day(2, 4)))),
        _off_day_run,
        # The Saturday run of the reduced weekend is a 2 mi threshold run.
        _plan(lambda p: with_run(p, day(2, 5), RunType.THRESHOLD, 2)),
    ],
    Guardrail.EXERCISES: [
        # A back squat, which the gear does not allow and the list does not hold.
        _plan(
            lambda p: _exercise(
                p, day(1, 0), ExerciseKey.GOBLET_SQUAT, exercise=ExerciseKey.BACK_SQUAT
            )
        ),
        # The dumbbells leave the home gym, so it no longer allows Friday's dumbbell row.
        _context(lambda c: replace(c, exercises=allowed(GEAR - {GearKey.DUMBBELLS}))),
        # Monday's lift goes to the gym, but the runner turned down its goblet squat.
        lambda p, c: (
            _lifts(p, day(1, 0), profile=EquipmentProfile.GYM),
            replace(c, gym_exercises=c.gym_exercises - {ExerciseKey.GOBLET_SQUAT}),
        ),
    ],
    Guardrail.LIFTING_LOAD: [
        # Peak week 11 at 16 sets is over 75% of the 20 sets of the build weeks.
        _plan(lambda p: _lift_sets(p, 11, 16)),
        # Taper week 14 at 20 sets is equal to the lowest build week.
        _plan(lambda p: _lift_sets(p, 14, 20)),
        # Build week 6 drops to 14 sets: the 12 sets of the peak and taper weeks are over 75%.
        _plan(lambda p: _lift_sets(p, 6, 14)),
    ],
    Guardrail.SKELETON_WEEKS: [
        # Week 8 is missing.
        _plan(lambda p: replace(p, weeks=tuple(w for w in p.weeks if w.number != 8))),
    ],
    # An easy run on Tuesday of week 3, past the detail window.
    Guardrail.DETAIL_WINDOW: [
        _plan(lambda p: replace(p, sessions=(*p.sessions, run(day(3, 1), RunType.EASY, 4)))),
        # Friday's lift of week 1 comes again on Friday of week 3.
        _plan(lambda p: replace(p, lifts=(*p.lifts, replace(p.lifts[1], on=day(3, 4))))),
        # The plan's detail window ends at week 1, and week 2 has sessions.
        _context(lambda c: replace(c, detail_through=1)),
    ],
    # Thursday's run of week 1 moves to Friday, which is not a run day.
    Guardrail.RUN_DAYS: [
        _plan(
            lambda p: replace(
                p,
                sessions=tuple(
                    replace(s, on=day(1, 4)) if s.on == day(1, 3) else s for s in p.sessions
                ),
            )
        )
    ],
    Guardrail.LIFTING_DAYS: [
        # Friday's lift of week 1 moves to Tuesday, which is not a lifting day.
        _plan(lambda p: _lifts(p, day(1, 4), on=day(1, 1))),
        # Friday's lift of week 1 moves to Monday, which then holds 2 lifts.
        _plan(lambda p: _lifts(p, day(1, 4), on=day(1, 0))),
    ],
    # The long run of week 1 moves to Saturday, and Sunday takes the easy run.
    Guardrail.LONG_RUN_DAY: [
        _plan(
            lambda p: with_run(with_run(p, day(1, 5), RunType.LONG, 8), day(1, 6), RunType.EASY, 4)
        )
    ],
    # An 8 mi easy run takes 86 min at 10:42 per mile (max 75). Thursday gives back 3 mi.
    Guardrail.SESSION_LENGTH: [
        _plan(
            lambda p: with_run(with_run(p, day(1, 1), RunType.EASY, 8), day(1, 3), RunType.EASY, 1)
        ),
        # Monday's lift of week 1 grows to 31 sets: 77.5 min at 2.5 min a set (max 75).
        _plan(lambda p: _lift_sets(_exercise(p, day(1, 0), ExerciseKey.DEAD_BUG, sets=23), 1, 41)),
    ],
    Guardrail.VOLUME_MATCH: [
        # Saturday of week 1 drops to 1 mi: the week adds up to 23 of 26 mi, 12% short.
        _plan(lambda p: with_run(p, day(1, 5), RunType.EASY, 1)),
        # The long run of week 1 is 9 mi, not 8. Thursday gives back 1 mi.
        _plan(
            lambda p: with_run(with_run(p, day(1, 6), RunType.LONG, 9), day(1, 3), RunType.EASY, 3)
        ),
        # The long run of the event week is 30 mi, not the 13.1 mi of the half.
        _plan(lambda p: with_week(p, 16, long_run_mi=30)),
        # The lifting load of week 1 is 26 sets, 30% over the 20 sets of its lifts.
        _plan(lambda p: _lift_sets(p, 1, 26)),
        # Week 2, with no disruption, has a lifting load of 4 sets and no lifts.
        lambda p, c: (_lift_sets(p, 2, 4), replace(c, disruptions=())),
    ],
}


def _maintenance(change: Callable[[Proposal], Proposal]) -> Breaker:
    """A change to the sessions of a maintenance plan, with its week rows derived again."""
    return _plan(lambda p: maintenance(change(p)))


def _target(target_mi: float, baseline_mi: float, volumes_mi: list[float] | None = None) -> Breaker:
    """A weekly volume target and a baseline, and the weekly volumes of the plan if given."""

    def breaker(proposal: Proposal, context: GuardrailContext) -> tuple[Proposal, GuardrailContext]:
        return (
            proposal if volumes_mi is None else maintenance_plan(volumes_mi),
            replace(
                context, weekly_target_m=target_mi * MILE_M, baseline_weekly_m=baseline_mi * MILE_M
            ),
        )

    return breaker


def _no_lifts(proposal: Proposal, number: int, weekday: int | None = None) -> Proposal:
    """The proposal without the lifts of week `number`, or only the one on `weekday`."""
    lifts = tuple(
        lift
        for lift in proposal.lifts
        if week_of(STARTS_ON, lift.on) != number or weekday not in {None, lift.on.weekday()}
    )
    return replace(proposal, lifts=lifts)


def _reduced_tuesday(
    proposal: Proposal, context: GuardrailContext
) -> tuple[Proposal, GuardrailContext]:
    """A reduced disruption on Tuesday of week 2. Its run is short, and Saturday's is longer."""
    proposal = with_run(
        with_run(proposal, day(2, 1), RunType.EASY, 2.5), day(2, 5), RunType.EASY, 5
    )
    return proposal, replace(context, disruptions=(Disruption(day(2, 1), day(2, 1)),))


def _lifting_days(*days: Weekday) -> Callable[[GuardrailContext], GuardrailContext]:
    return lambda c: replace(c, template=replace(c.template, lifting_days=frozenset(days)))


MAINTENANCE_BREAKERS: dict[Guardrail, list[Breaker]] = {
    # A 24 mi target from 20 mi: week 3 at 26.4 mi is 22% over the 21.6 mi of week 2.
    Guardrail.WEEKLY_INCREASE: [_target(24, 20, [20, 21.6, 26.4, 26.4])],
    # Tuesday's lift of week 2 takes Thursday's heavy legs, the day before the threshold run.
    Guardrail.HEAVY_LEGS: [
        _plan(
            lambda p: _lifts(
                p, day(2, 1), exercises=next(x for x in p.lifts if x.on == day(2, 3)).exercises
            )
        )
    ],
    # Thursday's easy run of week 2 moves to Friday, which is not a run day.
    Guardrail.RUN_DAYS: [
        _plan(
            lambda p: replace(
                p,
                sessions=tuple(
                    replace(s, on=day(2, 4)) if s.on == day(2, 3) else s for s in p.sessions
                ),
            )
        )
    ],
    Guardrail.WEEKLY_TARGET: [
        # A 20 mi target: 24 mi is over 22 mi, the target + 10%.
        _target(20, 24),
        # A 30 mi target from a 24 mi baseline: week 2 aims at 29 mi and stays at 24.
        _target(30, 24),
        # A 30 mi target with no baseline: week 1 aims at 30 mi.
        _target(30, 0, [20, 22, 24.2, 26.6]),
        # A 25 mi target from 18 mi: flat at 19.8 mi falls behind the ramp in week 3.
        _target(25, 18, [19.8] * 4),
    ],
    Guardrail.LIGHT_QUALITY: [
        # Wednesday of week 2 is an easy run: no hard session.
        _maintenance(lambda p: with_run(p, day(2, 2), RunType.EASY, 4.5)),
        # Saturday of week 2 is a threshold run too: 2 hard sessions.
        _maintenance(lambda p: with_run(p, day(2, 5), RunType.THRESHOLD, 2.5)),
        # Wednesday of week 2 is an interval run.
        _maintenance(lambda p: with_run(p, day(2, 2), RunType.INTERVAL, 4.5)),
        # The threshold run of week 2 is 6 of 24 mi, 25%. Thursday gives back 1.5 mi.
        _maintenance(
            lambda p: with_run(
                with_run(p, day(2, 2), RunType.THRESHOLD, 6), day(2, 3), RunType.EASY, 3
            )
        ),
    ],
    Guardrail.LIFTING_SESSIONS: [
        # Week 2 has 1 lift.
        _maintenance(lambda p: _no_lifts(p, 2, weekday=3)),
        # Monday is a lifting day, and week 2 has 3 lifts.
        lambda p, c: (
            maintenance(replace(p, lifts=(*p.lifts, replace(p.lifts[0], on=day(2, 0))))),
            _lifting_days(Weekday.MONDAY, Weekday.TUESDAY, Weekday.THURSDAY)(c),
        ),
        # No exercise is approved, but the lifts go to the gym.
        lambda p, c: (
            replace(
                p, lifts=tuple(replace(lift, profile=EquipmentProfile.GYM) for lift in p.lifts)
            ),
            replace(c, exercises=frozenset()),
        ),
        # Tuesday of week 2 is reduced, so its 1 lifting day is Thursday, and week 2 has no lift.
        lambda p, c: _reduced_tuesday(maintenance(_no_lifts(p, 2)), c),
    ],
    # The long run of week 3 is on Saturday, and Sunday takes the easy run.
    Guardrail.LONG_RUN_DAY: [
        _maintenance(
            lambda p: with_run(
                with_run(p, day(3, 5), RunType.LONG, 7.5), day(3, 6), RunType.EASY, 2.5
            )
        )
    ],
    # An easy run in week 5, past the 4 weeks.
    Guardrail.DETAIL_WINDOW: [
        _plan(lambda p: replace(p, sessions=(*p.sessions, run(day(5, 1), RunType.EASY, 4))))
    ],
    # Week 4 has no week row.
    Guardrail.SKELETON_WEEKS: [
        _plan(lambda p: replace(p, weeks=tuple(w for w in p.weeks if w.number != 4)))
    ],
}
"""Each changes one week of the maintenance plan, or its context."""


def _without(proposal: Proposal, on: date) -> Proposal:
    return replace(proposal, sessions=tuple(s for s in proposal.sessions if s.on != on))


def _with(proposal: Proposal, session: RunSession) -> Proposal:
    return replace(proposal, sessions=(*proposal.sessions, session))


TUNE_UP_BREAKERS: dict[Guardrail, list[Breaker]] = {
    Guardrail.TUNE_UP: [
        # Race B moves to Saturday.
        _plan(
            lambda p: _with(_without(p, RACE_B.run_on), race(replace(RACE_B, run_on=day(12, 5))))
        ),
        # Race B's session is a 10K on its date.
        _plan(
            lambda p: _with(_without(p, RACE_B.run_on), race(replace(RACE_B, distance_m=10_000)))
        ),
        # Race B has no session.
        _plan(lambda p: _without(p, RACE_B.run_on)),
        # Saturday of week 1, the day before race A, is a threshold run.
        _plan(lambda p: with_run(p, day(1, 5), RunType.THRESHOLD, 4)),
        # An easy mile on Sunday of week 1, the day of race A.
        _plan(lambda p: _with(p, run(RACE_A.run_on, RunType.EASY, 1))),
        # Sunday is a lifting day, and Friday's lift of week 1 comes again on it, the day of race A.
        lambda p, c: (
            _with_lift(p, replace(p.lifts[1], on=RACE_A.run_on)),
            _lifting_days(Weekday.MONDAY, Weekday.FRIDAY, Weekday.SUNDAY)(c),
        ),
        # A 5K race session on Tuesday of week 3, which is no tune-up race.
        _plan(lambda p: _with(p, race(replace(RACE_A, distance_m=5000, run_on=day(3, 1))))),
    ],
}
"""Each changes one tune-up race of the design plan with races A and B."""


def _recovery_plan() -> Proposal:
    """A block of 2 weeks after a 40 mi peak: easy runs Wed, Thu and Sun, then Tue, Wed, Sat and
    Sun, and mobility on Tuesday and Thursday of week 1."""
    return recovery_block(STARTS_ON, 2, MAINTENANCE_TEMPLATE, ZONES, 40 * MILE_M, today=STARTS_ON)


def _recovery_context() -> GuardrailContext:
    return GuardrailContext(
        None, STARTS_ON, MAINTENANCE_TEMPLATE, 40 * MILE_M, ZONES, allowed(GEAR), recovery_weeks=2
    )


def _sunday_long_run(proposal: Proposal) -> Proposal:
    """Week 2's Sunday run is a long run, and the skeleton has it."""
    sunday = next(s for s in proposal.sessions if s.on == day(2, 6))
    long_run = replace(sunday, run_type=RunType.LONG)
    return replace(
        _with(_without(proposal, sunday.on), long_run),
        weeks=tuple(
            replace(w, long_run_m=long_run.distance_m) if w.number == 2 else w
            for w in proposal.weeks
        ),
    )


def _week_1_lift(proposal: Proposal) -> Proposal:
    """A body weight lift on Tuesday of week 1, a lifting day, and the skeleton has its sets."""
    return replace(
        proposal,
        lifts=(lift(day(1, 1), "Legs", [(ExerciseKey.REVERSE_LUNGE, 3, 10, 0)]),),
        weeks=tuple(replace(w, lift_sets=3) if w.number == 1 else w for w in proposal.weeks),
    )


RECOVERY_BREAKERS: dict[Guardrail, list[Breaker]] = {
    Guardrail.RECOVERY: [
        # Wednesday of week 2 is a threshold run of the same distance.
        _plan(
            lambda p: _with(
                _without(p, day(2, 2)),
                replace(
                    next(s for s in p.sessions if s.on == day(2, 2)),
                    run_type=RunType.THRESHOLD,
                    pace_zone=PaceZoneName.THRESHOLD,
                ),
            )
        ),
        _plan(_sunday_long_run),
        _plan(_week_1_lift),
        # Wednesday of week 2 stays an easy run, in the threshold zone.
        _plan(
            lambda p: _with(
                _without(p, day(2, 2)),
                replace(
                    next(s for s in p.sessions if s.on == day(2, 2)),
                    pace_zone=PaceZoneName.THRESHOLD,
                ),
            )
        ),
    ],
    # The skeleton has a week 3, a copy of week 2, for a block of 2 weeks.
    Guardrail.SKELETON_WEEKS: [
        _plan(lambda p: replace(p, weeks=(*p.weeks, replace(p.weeks[1], number=3))))
    ],
}
"""Each changes one session or week of a recovery block of 2 weeks."""


def _event_week_plan() -> Proposal:
    """The design plan with no lifting load in event week 16, which has no session yet."""
    return _lift_sets(design_plan(), 16, 0)


def _event_week_context() -> GuardrailContext:
    """The detail window runs to the event week, and only the event week counts."""
    return replace(context(), detail_through=16, first_week=16)


def _easy_runs(*runs: tuple[int, float]) -> Callable[[Proposal], Proposal]:
    """Easy runs in event week 16, each on its day after Monday with its miles."""

    def change(proposal: Proposal) -> Proposal:
        for weekday, miles in runs:
            proposal = _with(proposal, run(day(16, weekday), RunType.EASY, miles))
        return proposal

    return change


def _hard_thursday(proposal: Proposal) -> Proposal:
    """An easy run on Tuesday and intervals on Thursday, 3 days before the event."""
    return _with(_easy_runs((1, 2))(proposal), run(day(16, 3), RunType.INTERVAL, 2))


def _saturday_event(context: GuardrailContext) -> GuardrailContext:
    return replace(context, event=replace(HALF, run_on=day(16, 5)))


EVENT_WEEK_BREAKERS: dict[Guardrail, list[Breaker]] = {
    Guardrail.DETAIL_WINDOW: [
        # An easy run on Sunday, the event day.
        _plan(lambda p: _with(p, run(HALF.run_on, RunType.EASY, 2))),
        # The event on Saturday, and a lift on Sunday, a lifting day, after it.
        lambda p, c: (
            _with_lift(p, replace(p.lifts[1], on=day(16, 6))),
            _lifting_days(Weekday.MONDAY, Weekday.FRIDAY, Weekday.SUNDAY)(_saturday_event(c)),
        ),
    ],
    # Runs of 6.9 mi and the 13.1 mi event are 111% of the 18 mi of week 16.
    Guardrail.VOLUME_MATCH: [_plan(_easy_runs((1, 3.45), (3, 3.45)))],
    # A 3 mi long run on Thursday: the event is the long run of its week.
    Guardrail.LONG_RUN_DAY: [_plan(lambda p: _with(p, run(day(16, 3), RunType.LONG, 3)))],
    # 1.5 mi of intervals on Saturday, the day before the event.
    Guardrail.HARD_DAYS: [_plan(lambda p: _with(p, run(day(16, 5), RunType.INTERVAL, 1.5)))],
}
"""Each adds a session to the event week of the design plan, in its detail window."""

CASES = (
    [
        pytest.param(design_plan, context, guardrail, breaker, id=f"{guardrail}-{index}")
        for guardrail, breakers in BREAKERS.items()
        for index, breaker in enumerate(breakers)
    ]
    + [
        pytest.param(
            maintenance_plan,
            maintenance_context,
            guardrail,
            breaker,
            id=f"maintenance-{guardrail}-{index}",
        )
        for guardrail, breakers in MAINTENANCE_BREAKERS.items()
        for index, breaker in enumerate(breakers)
    ]
    + [
        pytest.param(tune_up_plan, tune_up_context, guardrail, breaker, id=f"{guardrail}-{index}")
        for guardrail, breakers in TUNE_UP_BREAKERS.items()
        for index, breaker in enumerate(breakers)
    ]
    + [
        pytest.param(
            _event_week_plan,
            _event_week_context,
            guardrail,
            breaker,
            id=f"event-week-{guardrail}-{index}",
        )
        for guardrail, breakers in EVENT_WEEK_BREAKERS.items()
        for index, breaker in enumerate(breakers)
    ]
    + [
        pytest.param(
            _recovery_plan,
            _recovery_context,
            guardrail,
            breaker,
            id=f"recovery-{guardrail}-{index}",
        )
        for guardrail, breakers in RECOVERY_BREAKERS.items()
        for index, breaker in enumerate(breakers)
    ]
)


def test_the_design_plan_passes() -> None:
    assert check(design_plan(), context()) == []
    assert check(without_lifts(design_plan()), context()) == []
    # Week 1 at 26 mi is 75% of the baseline.
    assert check(design_plan(), replace(context(), baseline_weekly_m=26 / 0.75 * MILE_M)) == []
    # Race A takes the place of the long run, and race B is on a skeleton week's Friday with no
    # run, longer than the maximum session length.
    assert check(tune_up_plan(), tune_up_context()) == []
    # With the runner's long run share of 40%, a 13 mi long run in the 36 mi of week 7 passes,
    # and so do the long runs of a longest long run of 14 mi, the design plan's peak.
    limits = replace(context().template, long_run_share_max=0.4, long_run_max_m=14 * MILE_M)
    longer = with_week(design_plan(), 7, long_run_mi=13)
    assert check(longer, replace(context(), template=limits)) == []
    # The runner's limits win over a plan type's, and a plan type's limits apply on their own.
    plan_type = PlanLimits(long_run_share_max=0.25, long_run_max_m=7 * MILE_M)
    assert check(longer, replace(context(), template=limits, limits=plan_type)) == []
    plan_type = PlanLimits(0.4, 14 * MILE_M, taper_weeks=3, phases=(5, 5, 3, 3))
    assert check(longer, replace(context(), limits=plan_type)) == []
    # A recovery block has no long run and no lifting, and weeks 1 and 2 only.
    assert check(_recovery_plan(), _recovery_context()) == []


@pytest.mark.parametrize(
    ("proposal", "guardrail_context"),
    [
        pytest.param(maintenance_plan(), maintenance_context(), id="24 mi"),
        # 24 mi is within 10% of a 22 mi target, below the baseline.
        pytest.param(maintenance_plan(), maintenance_context(22, 24), id="below the baseline"),
        # Each week 10% over the one before, up to the target.
        pytest.param(
            maintenance_plan([19.8, 21.7, 23.8, 25]), maintenance_context(25, 18), id="ramp"
        ),
        pytest.param(maintenance_plan(), maintenance_context(24, 0), id="no baseline"),
        pytest.param(
            maintenance(Proposal((), maintenance_plan().sessions)),
            replace(maintenance_context(), exercises=frozenset()),
            id="no exercises, no lifts",
        ),
        pytest.param(
            maintenance_plan(),
            _lifting_days(Weekday.MONDAY, Weekday.TUESDAY, Weekday.THURSDAY)(maintenance_context()),
            id="3 lifting days",
        ),
        pytest.param(
            maintenance(replace(maintenance_plan(), lifts=maintenance_plan().lifts[1::2])),
            _lifting_days(Weekday.THURSDAY)(maintenance_context()),
            id="1 lifting day",
        ),
        pytest.param(
            *_reduced_tuesday(
                maintenance(_no_lifts(maintenance_plan(), 2, 1)), maintenance_context()
            ),
            id="1 lifting day outside a disruption",
        ),
    ],
)
def test_a_maintenance_plan_passes(proposal: Proposal, guardrail_context: GuardrailContext) -> None:
    assert check(proposal, guardrail_context) == []


def test_the_detail_window_ends_at_the_week_that_the_plan_stores() -> None:
    window = replace(context(), detail_through=4)
    week_5 = _with(design_plan(), run(day(5, 1), RunType.EASY, 4))

    def failed(proposal: Proposal, plan_context: GuardrailContext = window) -> set[int | None]:
        failures = check(proposal, plan_context)
        return {f.week for f in failures if f.guardrail == Guardrail.DETAIL_WINDOW}

    # Weeks 3 and 4 are in the window and have no sessions. Week 5 is past it.
    assert failed(design_plan()) == {3, 4}
    assert failed(week_5) == {3, 4, 5}
    # With no stored window, weeks 1 to 2 have sessions, as for a new plan.
    assert failed(replace(design_plan(), sessions=design_plan().sessions[:5]), context()) == {2}


@pytest.mark.parametrize(
    ("change", "volume_mi"),
    [
        # The event week may have no session.
        pytest.param(_easy_runs(), 18, id="empty"),
        # Easy runs on Tuesday and Thursday, no long run: 18.1 of 18 mi with the event.
        pytest.param(_easy_runs((1, 3), (3, 2)), 18, id="runs before the event"),
        # 14.1 of 18 mi with the event, 22% under: there is no lower bound.
        pytest.param(_easy_runs((2, 1)), 18, id="under"),
        # Intervals on Thursday, 3 days before the event.
        pytest.param(_hard_thursday, 18, id="a hard run 3 days before"),
        # A light event week of 11 mi that the event alone passes.
        pytest.param(_easy_runs(), 11, id="the event over the volume"),
    ],
)
def test_the_event_week_in_the_detail_window_holds_sessions_before_the_event_only(
    change: Callable[[Proposal], Proposal], volume_mi: float
) -> None:
    plan = change(with_week(_event_week_plan(), 16, volume_mi=volume_mi))

    assert check(plan, _event_week_context()) == []
    # A lift on the Friday before the event fits too, with its sets in the lifting load.
    friday = _with_lift(plan, replace(plan.lifts[1], on=day(16, 4)))
    assert check(friday, _event_week_context()) == []


def test_a_maintenance_plan_has_sessions_in_all_4_weeks() -> None:
    plan = maintenance_plan()
    no_week_4 = replace(plan, sessions=tuple(s for s in plan.sessions if s.on < day(4, 0)))

    failures = check(no_week_4, maintenance_context())

    assert (Guardrail.DETAIL_WINDOW, 4) in [(f.guardrail, f.week) for f in failures]
    assert Guardrail.TAPER not in {f.guardrail for f in failures}


def test_failures_before_the_first_week_do_not_count() -> None:
    # Week 1 has an interval run, and weeks 1 and 2 are kept at 16 mi, below the 24 mi baseline.
    plan = maintenance_plan([16, 16, 26.4, 29])
    broken = maintenance(with_run(plan, day(1, 2), RunType.INTERVAL, 3))
    rebuild = replace(maintenance_context(30, 24), first_week=3)

    assert {(f.guardrail, f.week) for f in check(broken, maintenance_context(30, 24))} == {
        (Guardrail.LIGHT_QUALITY, 1),
        (Guardrail.WEEKLY_TARGET, 1),
        (Guardrail.WEEKLY_TARGET, 2),
        (Guardrail.WEEKLY_TARGET, 3),
    }
    # From week 3, the aim ramps from the baseline: 26.4 mi, then 29 mi.
    assert check(broken, rebuild) == []
    failures = check(maintenance_plan([16, 16, 23, 26.4]), rebuild)
    assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.WEEKLY_TARGET, 3)]
    # Kept weeks above an 18 mi baseline raise the aim of week 3 to 23.9 mi.
    rebuild = replace(maintenance_context(30, 18), first_week=3)
    failures = check(maintenance_plan([19.8, 21.7, 20, 23.9]), rebuild)
    assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.WEEKLY_TARGET, 3)]
    # A kept heavy lift on Sunday of week 2 fails with a threshold run on Monday of week 3.
    plan = maintenance_plan()
    heavy = next(lift for lift in plan.lifts if lift.on == day(2, 3))
    seam = replace(
        plan,
        sessions=(*plan.sessions, run(day(3, 0), RunType.THRESHOLD, 3)),
        lifts=(*plan.lifts, replace(heavy, on=day(2, 6))),
    )
    failures = check(maintenance(seam), replace(maintenance_context(), first_week=3))
    assert (Guardrail.HEAVY_LEGS, 3) in {(f.guardrail, f.week) for f in failures}
    # A kept threshold run on Sunday of week 2 fails in week 2 with a tune-up race on Monday of
    # week 3, so it does not count from week 3.
    monday = TuneUpRace("Monday 5K", 5000, day(3, 0))
    seam = _with(with_run(design_plan(), day(2, 6), RunType.THRESHOLD, 4), race(monday))
    races = replace(context(), event=replace(HALF, tune_ups=(monday,)))
    tune_up = {f.week for f in check(seam, races) if f.guardrail == Guardrail.TUNE_UP}
    assert tune_up == {2}
    rebuild = check(seam, replace(races, first_week=3))
    assert Guardrail.TUNE_UP not in {f.guardrail for f in rebuild}


def test_failures_before_the_first_day_of_a_replan_do_not_count() -> None:
    # A new template: no run on Tuesday, and the long run on Saturday.
    template = replace(
        context().template,
        run_days=context().template.run_days - {Weekday.TUESDAY},
        long_run_day=Weekday.SATURDAY,
    )
    moved = replace(context(), template=template)
    days = {Guardrail.RUN_DAYS, Guardrail.LONG_RUN_DAY}

    def found(
        proposal: Proposal, guardrail_context: GuardrailContext
    ) -> set[tuple[Guardrail, int]]:
        failures = check(proposal, guardrail_context)
        return {(f.guardrail, f.week or 0) for f in failures if f.guardrail in days}

    assert found(design_plan(), moved) == {
        (Guardrail.RUN_DAYS, 1),
        (Guardrail.RUN_DAYS, 2),
        (Guardrail.LONG_RUN_DAY, 1),
        (Guardrail.LONG_RUN_DAY, 2),
    }
    # From Sunday of week 1, Tuesday's run stays, and week 1 may have no long run: Saturday has
    # passed. Week 2 keeps every rule.
    replan = replace(moved, first_day=day(1, 6))
    assert found(_without(design_plan(), day(1, 6)), replan) == {
        (Guardrail.RUN_DAYS, 2),
        (Guardrail.LONG_RUN_DAY, 2),
    }
    # A long run before the first day stays as the week's long run, on any day.
    plan = design_plan()
    friday = tuple(replace(s, on=day(1, 4)) if s.on == day(1, 6) else s for s in plan.sessions)
    assert found(replace(plan, sessions=friday), replace(moved, first_day=day(1, 5))) == {
        (Guardrail.RUN_DAYS, 2),
        (Guardrail.LONG_RUN_DAY, 2),
    }


def test_each_lift_has_the_exercises_of_its_own_equipment_profile() -> None:
    squat = _exercise(
        design_plan(), day(1, 0), ExerciseKey.GOBLET_SQUAT, exercise=ExerciseKey.BACK_SQUAT
    )

    # The gym allows a back squat. The home gym gear does not.
    assert check(_lifts(squat, day(1, 0), profile=EquipmentProfile.GYM), context()) == []
    [failure] = check(squat, context())
    assert failure.guardrail == Guardrail.EXERCISES
    assert "not an approved exercise that the home gym gear allows" in failure.detail


def test_build_weeks_without_lifting_do_not_set_the_lifting_load() -> None:
    weeks = tuple(
        replace(w, phase=Phase.BASE) if w.phase == Phase.BUILD else w for w in design_plan().weeks
    )

    # Build week 7 has no lifting, so the lowest build week with lifting is 20 sets.
    assert check(_lift_sets(design_plan(), 7, 0), context()) == []
    # With no build weeks, any lifting load passes.
    assert check(_lift_sets(replace(design_plan(), weeks=weeks), 11, 20), context()) == []


@pytest.mark.parametrize(("plan", "plan_context", "guardrail", "breaker"), CASES)
def test_a_breaker_fails_only_its_guardrail(
    plan: Callable[[], Proposal],
    plan_context: Callable[[], GuardrailContext],
    guardrail: Guardrail,
    breaker: Breaker,
) -> None:
    proposal, broken_context = breaker(plan(), plan_context())

    failures = check(proposal, broken_context)

    assert {failure.guardrail for failure in failures} == {guardrail}
    assert all(failure.detail for failure in failures)


def test_a_skeleton_long_run_past_the_longest_session_fails() -> None:
    template = replace(context().template, max_long_run_min=139)

    failures = check(design_plan(), replace(context(), template=template))

    # 14 mi at 10:42 per mile takes 150 min. The event week's 13.1 mi (140 min) is the race itself.
    assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.SESSION_LENGTH, 12)]


def test_the_taper_weeks_grow_with_the_distance() -> None:
    assert [taper_weeks(m, PlanLimits()) for m in (5000, 10_000, 21_097.5, 42_195)] == [2, 2, 3, 4]
    assert taper_weeks(42_195, PlanLimits(taper_weeks=2)) == 2


def test_an_empty_proposal_fails_the_structure_rules() -> None:
    failures = check(Proposal(weeks=(), sessions=()), context())

    assert {failure.guardrail for failure in failures} == {
        Guardrail.SKELETON_WEEKS,
        Guardrail.DETAIL_WINDOW,
        Guardrail.LONG_RUN_DAY,
    }


def test_a_skipped_or_done_session_in_a_disruption_is_no_failure() -> None:
    # Monday of week 2 is off, and its Friday and Saturday reduced.
    lift = replace(design_plan().lifts[0], on=day(2, 0), state=SessionState.SKIPPED)
    done = replace(run(day(2, 5), RunType.THRESHOLD, 4), state=SessionState.COMPLETED)
    proposal = _with_lift(_with(_without(design_plan(), day(2, 5)), done), lift)

    assert check(proposal, context()) == []
    planned = _with_lift(design_plan(), replace(lift, state=SessionState.PLANNED))
    assert {f.guardrail for f in check(planned, context())} == {Guardrail.DISRUPTIONS}


@pytest.mark.parametrize("mode", [DisruptionMode.REDUCED, DisruptionMode.OFF])
@pytest.mark.parametrize(
    ("proposal", "guardrail_context", "disruption"),
    [
        # Lifts on Monday and Friday, the threshold run on Wednesday, the long run on Sunday.
        pytest.param(design_plan(), context(), Disruption(day(1, 0), day(1, 6)), id="event"),
        pytest.param(design_plan(), context(), Disruption(day(1, 2), day(2, 1)), id="2 weeks"),
        # Lifts on Tuesday and Thursday, the threshold run on Wednesday, the long run on Sunday.
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            Disruption(day(2, 1), day(2, 6)),
            id="maintenance",
        ),
        # Only the long run: the threshold run stays in a week of less volume.
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            Disruption(day(2, 6), day(2, 6)),
            id="long run only",
        ),
    ],
)
def test_the_rules_of_a_disruption_pass_every_guardrail(
    proposal: Proposal,
    guardrail_context: GuardrailContext,
    disruption: Disruption,
    mode: DisruptionMode,
) -> None:
    disrupted = replace(guardrail_context, disruptions=(replace(disruption, mode=mode),))

    ruled = apply_rules(proposal, disrupted.disruptions, ZONES, DistanceUnit.MILES)

    assert check(ruled, disrupted) == []
    # Unruled, the sessions in the range break the disruption.
    assert Guardrail.DISRUPTIONS in {f.guardrail for f in check(proposal, disrupted)}


def _carried(proposal: Proposal, lost: date, target: date) -> Proposal:
    """The maintenance plan with the run of the day `lost` made easy by a disruption, and carried
    to the day `target`, in place of the easy run there."""
    ruled = apply_rules(proposal, (Disruption(lost, lost),), ZONES, DistanceUnit.MILES)
    run_ = next(s for s in proposal.sessions if s.on == lost)
    carried = replace(run_, on=target, carried_from=lost)
    return replace(ruled, sessions=tuple(carried if s.on == target else s for s in ruled.sessions))


@pytest.mark.parametrize(
    ("lost", "target"),
    [
        pytest.param(day(2, 6), day(3, 1), id="long run to the next week"),
        pytest.param(day(2, 2), day(2, 5), id="threshold run in its week"),
    ],
)
def test_a_carried_run_counts_in_the_week_that_it_comes_from(lost: date, target: date) -> None:
    disrupted = replace(maintenance_context(), disruptions=(Disruption(lost, lost),))
    carried = _carried(maintenance_plan(), lost, target)

    assert check(carried, disrupted) == []
    # The same run with no day that it comes from counts where it is run, and breaks a rule there
    # or leaves its own week with none.
    plain = replace(
        carried, sessions=tuple(replace(s, carried_from=None) for s in carried.sessions)
    )
    assert bool(check(plain, disrupted)) is (week_of(STARTS_ON, lost) != week_of(STARTS_ON, target))


def test_the_week_that_receives_a_carried_run_may_hold_less_but_never_more() -> None:
    lost, target = day(2, 6), day(3, 1)
    disrupted = replace(maintenance_context(), disruptions=(Disruption(lost, lost),))
    carried = _carried(maintenance_plan(), lost, target)

    longer = with_run(carried, day(3, 3), RunType.EASY, 12)

    assert Guardrail.VOLUME_MATCH in {f.guardrail for f in check(longer, disrupted)}


def test_a_carried_hard_session_counts_on_the_day_on_which_it_is_run() -> None:
    # Wednesday's threshold run of week 2 goes to Tuesday of week 3, the day before the next one.
    lost, target = day(2, 2), day(3, 1)
    disrupted = replace(maintenance_context(), disruptions=(Disruption(lost, lost),))

    failures = check(_carried(maintenance_plan(), lost, target), disrupted)

    assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.HARD_DAYS, 3)]


def test_a_disrupted_week_keeps_every_rule_but_three() -> None:
    disrupted = replace(context(), disruptions=(Disruption(day(1, 0), day(1, 1)),))
    ruled = apply_rules(design_plan(), disrupted.disruptions, ZONES, DistanceUnit.MILES)
    # Thursday's easy run becomes a threshold run, the day after Wednesday's.
    broken = with_run(ruled, day(1, 3), RunType.THRESHOLD, 4)

    assert [(f.guardrail, f.week) for f in check(broken, disrupted)] == [(Guardrail.HARD_DAYS, 1)]


@pytest.mark.parametrize(
    ("proposal", "guardrail_context", "monday", "guardrail"),
    [
        # Week 2 of the maintenance plan: easy runs Tuesday, Thursday and Saturday, the threshold
        # run on Wednesday, the long run on Sunday. Its Monday holds no session.
        pytest.param(
            with_run(maintenance_plan(), day(2, 5), RunType.INTERVAL, 2.5),
            maintenance_context(),
            day(2, 0),
            Guardrail.LIGHT_QUALITY,
            id="second hard session",
        ),
        pytest.param(
            with_run(maintenance_plan(), day(2, 5), RunType.LONG, 2.5),
            maintenance_context(),
            day(2, 0),
            Guardrail.LONG_RUN_DAY,
            id="second long run",
        ),
        pytest.param(
            with_run(maintenance_plan(), day(2, 3), RunType.EASY, 7),
            maintenance_context(),
            day(2, 0),
            Guardrail.VOLUME_MATCH,
            id="over the skeleton volume",
        ),
        # The event week's skeleton long run must be the event.
        pytest.param(
            with_week(design_plan(), 16, long_run_mi=12),
            context(),
            day(16, 0),
            Guardrail.VOLUME_MATCH,
            id="event week",
        ),
    ],
)
def test_a_disrupted_week_may_hold_less_than_its_skeleton_but_never_more(
    proposal: Proposal, guardrail_context: GuardrailContext, monday: date, guardrail: Guardrail
) -> None:
    disrupted = replace(guardrail_context, disruptions=(Disruption(monday, monday),))

    failures = {f.guardrail for f in check(proposal, disrupted)}

    assert guardrail in failures
    assert failures == {f.guardrail for f in check(proposal, guardrail_context)}


def _written(plan: Plan, changes: Sequence[AdjustedSession]) -> Plan:
    after = {c.after.id: c.after for c in changes if c.after is not None}
    runs = tuple(a if isinstance(a := after.get(s.id), RunSession) else s for s in plan.sessions)
    lifts = tuple(a if isinstance(a := after.get(s.id), LiftingSession) else s for s in plan.lifts)
    return replace(plan, sessions=runs, lifts=lifts)


def _proposal(plan: Plan) -> Proposal:
    return Proposal(plan.weeks, plan.sessions, plan.lifts)


def _states(proposal: Proposal, ons: set[date], state: SessionState) -> Proposal:
    def at[S: RunSession | LiftingSession](s: S) -> S:
        return replace(s, state=state) if s.on in ons else s

    return replace(
        proposal,
        sessions=tuple(at(s) for s in proposal.sessions),
        lifts=tuple(at(s) for s in proposal.lifts),
    )


@pytest.mark.parametrize(
    ("proposal", "guardrail_context", "lost"),
    [
        # Sick Monday and Tuesday of week 1: the ramp eases Wednesday to Tuesday of week 2.
        pytest.param(design_plan(), context(), {Guardrail.VOLUME_MATCH}, id="event"),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            {Guardrail.VOLUME_MATCH, Guardrail.LIGHT_QUALITY},
            id="maintenance",
        ),
    ],
)
def test_the_ramp_after_sick_passes_every_guardrail_in_its_eased_weeks(
    proposal: Proposal, guardrail_context: GuardrailContext, lost: set[Guardrail]
) -> None:
    ended = Disruption(day(1, 0), day(1, 1), DisruptionMode.SICK)
    plan = active(proposal)
    others = guardrail_context.disruptions
    sick = sick_changes(plan, ended, day(1, 1))
    ramp = ramp_changes(_written(plan, sick), ended, others, DistanceUnit.MILES, day(1, 1))
    eased = replace(guardrail_context, disruptions=(*others, ended))
    skipped = _proposal(_written(plan, sick))

    ramped = _proposal(_written(plan, (*sick, *ramp.changes)))

    # Before the ramp, the days after the entry break it; a sick entry still open has none yet.
    ramp_rules = [
        "The run on 2026-12-09 is in the ramp after sick: only easy runs.",
        (
            "The runs of the ramp after sick from 2026-12-09 add up to more than 70% of the week "
            "before it."
        ),
    ]
    assert [f.detail for f in check(skipped, eased)][-2:] == ramp_rules
    still_open = as_of((*others, replace(ended, ends_on=None)), day(1, 1))
    assert check(skipped, replace(guardrail_context, disruptions=still_open)) == []
    assert check(ramped, eased) == []
    # The ramp days take no hard session, and no more volume.
    hard = tuple(
        replace(s, run_type=RunType.THRESHOLD) if s.on == day(1, 3) else s for s in ramped.sessions
    )
    assert [f.detail for f in check(replace(ramped, sessions=hard), eased)] == [
        "The run on 2026-12-10 is in the ramp after sick: only easy runs."
    ]
    more = with_run(ramped, day(1, 3), RunType.EASY, 6)
    assert [f.detail for f in check(more, eased)] == ramp_rules[1:]
    # With no sick entry, the ramp breaks the volume match and a light quality session.
    plain = {f.guardrail for f in check(skipped, guardrail_context)}
    assert {f.guardrail for f in check(ramped, guardrail_context)} - plain == lost
    # A long run longer than its skeleton long run still fails in an eased week, and here it
    # breaks the ramp too.
    longer = with_run(ramped, day(1, 6), RunType.LONG, 9)
    assert [f.guardrail for f in check(longer, eased)] == [
        Guardrail.DISRUPTIONS,
        Guardrail.VOLUME_MATCH,
    ]


def test_a_race_on_a_ramp_day_never_counts_against_the_ramp() -> None:
    # A light week before: 70% of 8 mi is less than race A, the 10K on Sunday.
    eight = 8 * MILE_M
    ended = Disruption(day(1, 0), day(1, 1), DisruptionMode.SICK)
    plan = replace(active(tune_up_plan()), baseline_weekly_m=eight)
    ramp = ramp_changes(plan, ended, (), DistanceUnit.MILES, day(1, 1))
    ramped = _proposal(_written(plan, ramp.changes))
    eased = replace(tune_up_context(), baseline_weekly_m=eight, disruptions=(ended,))

    # The race stays, every other run of the ramp is skipped, and the ramp passes.
    assert [replace(s, id=None) for s in ramped.sessions if s.on == day(1, 6)] == [race(RACE_A)]
    assert not [f for f in check(ramped, eased) if "ramp after sick" in f.detail]


def test_an_open_sick_entry_rules_up_to_today_and_never_a_race() -> None:
    open_entry = Disruption(day(1, 3), None, DisruptionMode.SICK)
    today = day(1, 6)
    raw = replace(tune_up_context(), disruptions=(*context().disruptions, open_entry))
    up_to_today = replace(raw, disruptions=as_of(raw.disruptions, today))
    # Thursday to Saturday are skipped; Sunday, today, holds race A, which stays planned.
    proposal = _states(tune_up_plan(), {day(1, 3), day(1, 4), day(1, 5)}, SessionState.SKIPPED)

    assert check(proposal, up_to_today) == []
    # A planned run on a sick day fails. Read raw, every later day would fail too.
    planned = _states(proposal, {day(1, 5)}, SessionState.PLANNED)
    assert [(f.guardrail, f.week) for f in check(planned, up_to_today)] == [
        (Guardrail.DISRUPTIONS, 1)
    ]
    assert {f.week for f in check(proposal, raw) if f.guardrail is Guardrail.DISRUPTIONS} == {2}
    # Only a sick entry spares the race: an off or reduced day still rules it.
    for mode in (DisruptionMode.OFF, DisruptionMode.REDUCED):
        ranged = (*context().disruptions, Disruption(today, today, mode))
        failures = check(tune_up_plan(), replace(tune_up_context(), disruptions=ranged))
        assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.DISRUPTIONS, 1)]


_ACHILLES_3 = Niggle(day(1, 0), BodyPart.ACHILLES, Side.LEFT, 3)
_MILES = DistanceUnit.MILES


def _niggled(
    proposal: Proposal, guardrail_context: GuardrailContext, *niggles: Niggle
) -> tuple[Proposal, GuardrailContext]:
    """The proposal with the rules of its disruptions, then the niggles, and its context."""
    limited = replace(guardrail_context, niggles=niggles)
    ruled = apply_rules(proposal, guardrail_context.disruptions, ZONES, _MILES)
    return apply_niggles(ruled, niggles, ZONES, _MILES), limited


@pytest.mark.parametrize("week", [1, 2])
@pytest.mark.parametrize("severity", [1, 3, 6, 7, 10])
@pytest.mark.parametrize("part", list(BodyPart))
@pytest.mark.parametrize("kind", ["event", "races", "maintenance"])
def test_the_rules_of_each_niggle_pass_every_guardrail(
    kind: str, part: BodyPart, severity: int, week: int
) -> None:
    plans: dict[str, tuple[Proposal, GuardrailContext]] = {
        "event": (design_plan(), context()),
        "races": (tune_up_plan(), tune_up_context()),
        "maintenance": (maintenance_plan(), maintenance_context()),
    }
    proposal, guardrail_context = plans[kind]
    niggle = Niggle(day(week, 0), part, Side.LEFT, severity)

    assert check(*_niggled(proposal, guardrail_context, niggle)) == []


@pytest.mark.parametrize(
    ("proposal", "guardrail_context", "niggle"),
    [
        pytest.param(design_plan(), context(), _ACHILLES_3, id="event at 3"),
        pytest.param(design_plan(), context(), replace(_ACHILLES_3, severity=7), id="event at 7"),
        pytest.param(
            tune_up_plan(), tune_up_context(), replace(_ACHILLES_3, severity=7), id="races at 7"
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 3),
            id="maintenance at 3",
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            Niggle(day(1, 0), BodyPart.BACK, Side.BOTH, 7),
            id="maintenance at 7",
        ),
        # The capped long run takes the threshold run of 4.9 mi over 20% of the runs left: its
        # share counts from what the cap took back.
        pytest.param(
            maintenance(
                with_run(
                    with_run(maintenance_plan(), day(2, 2), RunType.THRESHOLD, 4.9),
                    day(2, 6),
                    RunType.LONG,
                    8.3,
                )
            ),
            maintenance_context(26, 26),
            Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 3),
            id="threshold near its share",
        ),
    ],
)
def test_the_rules_of_an_open_niggle_pass_every_guardrail(
    proposal: Proposal, guardrail_context: GuardrailContext, niggle: Niggle
) -> None:
    ruled, limited = _niggled(proposal, guardrail_context, niggle)

    assert check(ruled, limited) == []
    # Unruled, the plan breaks the niggle: a long run over the cap, at 7 a hard session.
    failures = check(apply_rules(proposal, limited.disruptions, ZONES, _MILES), limited)
    assert Guardrail.DISRUPTIONS in {f.guardrail for f in failures}
    # A resolved niggle is not in the context, and limits nothing.
    resolved = replace(limited, niggles=(replace(niggle, resolved_on=day(1, 0)),))
    assert not [f for f in check(proposal, resolved) if "niggle" in f.detail]


def test_a_session_that_breaks_an_open_niggle_fails_the_disruptions_guardrail() -> None:
    ruled, limited = _niggled(maintenance_plan(), maintenance_context(), _ACHILLES_3)
    severe = replace(limited, niggles=(replace(_ACHILLES_3, severity=7),))
    calf = LiftExercise(ExerciseKey.SINGLE_LEG_CALF_RAISE, 3, 12, 0)
    lifted = _lifts(ruled, day(1, 3), exercises=(*ruled.lifts[1].exercises, calf))
    strides = tuple(
        replace(s, description="Easy with strides") if s.on == day(1, 1) else s
        for s in ruled.sessions
    )

    assert [f.detail for f in check(maintenance_plan(), limited)][:2] == [
        (
            "The run on 2026-12-13 takes more than 75 min at the slow end of the easy zone, "
            "the limit of an open niggle."
        ),
        (
            "The run on 2026-12-20 takes more than 75 min at the slow end of the easy zone, "
            "the limit of an open niggle."
        ),
    ]
    assert "The lifting session on 2026-12-08 has Reverse lunge, which the left Achilles " in (
        "".join(f.detail for f in check(maintenance_plan(), limited))
    )
    assert [f.guardrail for f in check(replace(ruled, sessions=strides), limited)] == [
        Guardrail.DISRUPTIONS
    ]
    assert {f.guardrail for f in check(lifted, limited)} == {Guardrail.DISRUPTIONS}
    hard = [f.detail for f in check(ruled, severe) if "hard session" in f.detail]
    assert (
        hard[0]
        == "The run on 2026-12-09 is a hard session, which a niggle at 6 of 10 or more rules out."
    )


def _change(change: Callable[[Proposal], Proposal]) -> Callable[[Proposal], Proposal]:
    return change


def _skipped_lift(proposal: Proposal) -> Proposal:
    lifts = tuple(
        replace(lift, state=SessionState.SKIPPED) if lift.on == day(2, 3) else lift
        for lift in proposal.lifts
    )
    return replace(proposal, lifts=lifts)


@pytest.mark.parametrize(
    ("change", "lost"),
    [
        # Each holds less than the skeleton, which no rule of a mild hip niggle does: the threshold
        # run made easy, a long run below the cap, a lift skipped with exercises left, and fewer
        # lift sets with no exercise removed, even when the lift's description says so.
        (_change(lambda p: with_run(p, day(2, 2), RunType.EASY, 4.5)), {Guardrail.LIGHT_QUALITY}),
        # The shorter long run also makes the threshold run over 20% of the week's runs.
        (
            _change(lambda p: with_run(p, day(2, 6), RunType.LONG, 2)),
            {Guardrail.VOLUME_MATCH, Guardrail.LIGHT_QUALITY},
        ),
        (_skipped_lift, {Guardrail.LIFTING_SESSIONS}),
        (
            _change(lambda p: _lifts(p, day(2, 3), exercises=p.lifts[3].exercises[2:])),
            {Guardrail.VOLUME_MATCH},
        ),
        (
            _change(
                lambda p: _lifts(
                    p,
                    day(2, 3),
                    exercises=p.lifts[3].exercises[2:],
                    description="40 sets fewer, for the niggle",
                )
            ),
            {Guardrail.VOLUME_MATCH},
        ),
    ],
)
@pytest.mark.parametrize("severity", [1, 3])
def test_a_niggle_week_holds_less_only_where_the_niggle_s_rule_takes_it_away(
    change: Callable[[Proposal], Proposal], lost: set[Guardrail], severity: int
) -> None:
    hip = Niggle(day(2, 0), BodyPart.HIP, Side.LEFT, severity)
    less, limited = _niggled(change(maintenance_plan()), maintenance_context(), hip)

    assert {f.guardrail for f in check(less, limited)} == lost
    plain = check(change(maintenance_plan()), maintenance_context())
    assert {f.guardrail for f in plain} == lost


def test_a_niggle_week_holds_less_where_the_rule_capped_removed_or_skipped() -> None:
    # The rule's own output passes: the long run capped at 75 min, and a lift that lost exercises.
    knee = Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 3)
    ruled, limited = _niggled(maintenance_plan(), maintenance_context(), knee)
    assert check(ruled, limited) == []
    assert {lift.description for lift in ruled.lifts if lift.on == day(2, 3)} == {
        "3 sets fewer, for the niggle"
    }
    # The capped long run gives back no other run: with no Saturday run, the week and the share
    # of its threshold run count from the runs and what the cap took from the long run only.
    no_saturday = tuple(s for s in ruled.sessions if s.on != day(2, 5))
    failures = check(replace(ruled, sessions=no_saturday), limited)
    assert {f.guardrail for f in failures} == {Guardrail.LIGHT_QUALITY, Guardrail.VOLUME_MATCH}
    # The plan keeps the exercises that the rule took out: they count only while a niggle rules
    # them out.
    resolved = check(ruled, replace(limited, niggles=()))
    assert any("sets of the lifting sessions of week 2" in f.detail for f in resolved)
    # A second niggle takes more out: the lift keeps what each took, and the week still passes.
    calf = Niggle(day(2, 0), BodyPart.CALF, Side.LEFT, 3)
    both, more = _niggled(ruled, limited, knee, calf)
    assert check(both, more) == []
    # A lift with every exercise ruled out is skipped, and the week may then hold one lift less.
    out = tuple(LiftExercise(k, 5, 8, 0) for k in (ExerciseKey.GOBLET_SQUAT, ExerciseKey.STEP_UP))
    emptied = _niggled(_lifts(maintenance_plan(), day(2, 3), exercises=out), limited, knee)[0]
    assert [lift.state for lift in emptied.lifts if lift.on == day(2, 3)] == [SessionState.SKIPPED]
    assert check(emptied, limited) == []


@pytest.mark.parametrize("severity", [6, 7, 10])
@pytest.mark.parametrize(
    ("hard", "miles", "easy", "minutes"),
    [
        (RunType.THRESHOLD, 9, 6.5, 75),
        (RunType.INTERVAL, 8, 5.5, 60),
        (RunType.INTERVAL, 8, 5.5, 75),
    ],
)
def test_a_hard_run_made_easy_and_capped_gives_back_its_distance_at_its_own_zone(
    hard: RunType, miles: float, easy: float, minutes: int, severity: int
) -> None:
    # A week that passes with no niggle: its hard run is longer than the maximum session length
    # at an easy pace, but not at its own zone, where the week before the cap is timed.
    plan, long = design_plan(), 12 + (easy == 6.5)
    week = [run(day(2, d), RunType.EASY, easy) for d in (1, 3, 5)]
    week += [run(day(2, 2), hard, miles), run(day(2, 6), RunType.LONG, long)]
    others = tuple(s for s in plan.sessions if s.on not in {w.on for w in week})
    plan = with_week(
        replace(plan, sessions=(*others, *week)),
        2,
        volume_mi=3 * easy + miles + long,
        long_run_mi=long,
    )
    plain = replace(context(), disruptions=(), baseline_weekly_m=40 * MILE_M)
    plain = replace(plain, template=replace(plain.template, max_session_min=minutes))
    assert [f for f in check(plan, plain) if f.week == 2] == []
    knee = Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, severity)
    ruled, limited = _niggled(plan, plain, knee)
    assert [f for f in check(ruled, limited) if f.week == 2] == []


@pytest.mark.parametrize("minutes", [60, 120])
def test_a_capped_run_gives_back_only_what_its_cap_took(minutes: int) -> None:
    # At 7 the threshold run becomes easy and the week may hold no hard session.
    knee = Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 7)
    context = maintenance_context()
    context = replace(context, template=replace(context.template, max_session_min=minutes))
    capped, limited = _niggled(maintenance_plan(), context, knee)
    assert check(capped, limited) == []
    # A capped run is no licence to drop the others: each drop of 1, 2 or 3 runs fails.
    days = [day(2, d) for d in (1, 2, 3, 5)]
    for k in (1, 2, 3):
        for gone in itertools.combinations(days, k):
            dropped = tuple(s for s in capped.sessions if s.on not in gone)
            failures = check(replace(capped, sessions=dropped), limited)
            assert Guardrail.VOLUME_MATCH in {f.guardrail for f in failures}, gone
    # A kept distance counts only on a run that an open niggle caps, and never above any run the
    # rule can have capped: neither gives back Wednesday's dropped run.
    no_wednesday = [s for s in capped.sessions if s.on != day(2, 2)]
    for on, kept in ((day(2, 5), 8 * MILE_M), (day(2, 1), 40 * MILE_M)):
        stale = tuple(replace(s, uncapped_m=kept) if s.on == on else s for s in no_wednesday)
        assert check(replace(capped, sessions=stale), limited) != []
    # Claude's over-long Saturday run, capped by the rule, gives back no dropped Tuesday run: its
    # kept distance breaks the session length, or the week before the cap its volume.
    long_saturday = tuple(
        replace(s, distance_m=s.distance_m * 4) if s.on == day(2, 5) else s
        for s in maintenance_plan().sessions
        if s.on != day(2, 1)
    )
    ruled = _niggled(replace(maintenance_plan(), sessions=long_saturday), context, knee)[0]
    assert check(ruled, limited) != []
    # At 3 the easy runs are capped no more: what the rule kept with them counts no more.
    lower = replace(limited, niggles=(replace(knee, severity=3),))
    assert Guardrail.VOLUME_MATCH in {f.guardrail for f in check(capped, lower)}


def test_a_lift_that_a_disruption_skipped_is_never_one_that_the_niggle_emptied() -> None:
    # The knee niggle rules out each exercise of Tuesday's lift, but the day off skipped it: the
    # week still needs its Thursday lift.
    off = Disruption(day(2, 1), day(2, 1), DisruptionMode.OFF)
    knee = Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 3)
    out = tuple(LiftExercise(k, 5, 8, 0) for k in (ExerciseKey.GOBLET_SQUAT, ExerciseKey.STEP_UP))
    plan = _lifts(maintenance_plan(), day(2, 1), exercises=out)
    ruled, limited = _niggled(plan, replace(maintenance_context(), disruptions=(off,)), knee)
    assert check(ruled, limited) == []

    no_thursday = _lifts(ruled, day(2, 3), state=SessionState.SKIPPED)
    assert {f.guardrail for f in check(no_thursday, limited)} == {Guardrail.LIFTING_SESSIONS}


@pytest.mark.parametrize(
    ("proposal", "guardrail_context", "change", "guardrails"),
    [
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            _change(lambda p: with_run(p, day(2, 5), RunType.INTERVAL, 2.5)),
            {Guardrail.LIGHT_QUALITY},
            id="second hard session",
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            _change(lambda p: with_run(p, day(2, 5), RunType.LONG, 2.5)),
            {Guardrail.LONG_RUN_DAY, Guardrail.VOLUME_MATCH},
            id="second long run",
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            _change(lambda p: replace(p, lifts=(*p.lifts, replace(p.lifts[3], on=day(2, 5))))),
            {
                Guardrail.LIFTING_SESSIONS,
                Guardrail.LIFTING_DAYS,
                Guardrail.HEAVY_LEGS,
                Guardrail.VOLUME_MATCH,
            },
            id="an extra lift",
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            _change(lambda p: with_run(p, day(2, 6), RunType.EASY, 7)),
            {Guardrail.LONG_RUN_DAY},
            id="no long run",
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            _change(lambda p: with_run(p, day(2, 5), RunType.EASY, 6)),
            {Guardrail.VOLUME_MATCH},
            id="over the skeleton volume",
        ),
        pytest.param(
            maintenance_plan(),
            maintenance_context(),
            _change(lambda p: _lift_sets(p, 2, 10)),
            {Guardrail.VOLUME_MATCH},
            id="over the skeleton lift sets",
        ),
        pytest.param(
            design_plan(),
            context(),
            _change(lambda p: with_week(p, 16, long_run_mi=12)),
            {Guardrail.VOLUME_MATCH},
            id="event week",
        ),
        pytest.param(
            tune_up_plan(),
            tune_up_context(),
            _change(lambda p: with_run(p, day(1, 5), RunType.THRESHOLD, 4)),
            {Guardrail.TUNE_UP},
            id="hard session before a race",
        ),
        pytest.param(
            design_plan(),
            context(),
            _change(lambda p: with_run(p, day(2, 5), RunType.EASY, 4)),
            {Guardrail.DISRUPTIONS},
            id="long run in a reduced disruption",
        ),
    ],
)
def test_a_niggle_week_never_holds_more_and_keeps_every_other_rule(
    proposal: Proposal,
    guardrail_context: GuardrailContext,
    change: Callable[[Proposal], Proposal],
    guardrails: set[Guardrail],
) -> None:
    ruled, limited = _niggled(proposal, guardrail_context, _ACHILLES_3)

    assert check(ruled, limited) == []
    assert {f.guardrail for f in check(change(ruled), limited)} == guardrails


def test_the_ramp_after_sick_holds_in_a_niggle_week() -> None:
    ended = Disruption(day(1, 0), day(1, 1), DisruptionMode.SICK)
    plan = active(maintenance_plan())
    ramp = ramp_changes(plan, ended, (), _MILES, day(1, 1))
    ramped, limited = _niggled(
        _proposal(_written(plan, ramp.changes)),
        replace(maintenance_context(), disruptions=(ended,)),
        _ACHILLES_3,
    )

    assert check(ramped, limited) == []
    hard = with_run(ramped, day(1, 3), RunType.THRESHOLD, 2)
    assert [f.detail for f in check(hard, limited)] == [
        "The run on 2026-12-10 is in the ramp after sick: only easy runs."
    ]
