from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest

from run_app.guardrail_limits import taper_weeks
from run_app.guardrails import check
from run_app.models import (
    EquipmentProfile,
    ExerciseKey,
    GearKey,
    Guardrail,
    GuardrailContext,
    LiftExercise,
    LiftingSession,
    Phase,
    Proposal,
    RunType,
    Weekday,
)
from run_app.plan import week_of
from tests.plans import (
    GEAR,
    LB_KG,
    STARTS_ON,
    allowed,
    context,
    day,
    design_plan,
    run,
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
    **changes: date | tuple[LiftExercise, ...] | EquipmentProfile,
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
    # A 13 mi long run is 36% of the 36 mi of week 7.
    Guardrail.LONG_RUN_SHARE: [_plan(lambda p: with_week(p, 7, long_run_mi=13))],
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
        # Week 2 has a lifting load of 4 sets and no lifts.
        _plan(lambda p: _lift_sets(p, 2, 4)),
    ],
}
CASES = [
    pytest.param(guardrail, breaker, id=f"{guardrail}-{index}")
    for guardrail, breakers in BREAKERS.items()
    for index, breaker in enumerate(breakers)
]


def test_the_design_plan_passes() -> None:
    assert check(design_plan(), context()) == []
    assert check(without_lifts(design_plan()), context()) == []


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


@pytest.mark.parametrize(("guardrail", "breaker"), CASES)
def test_a_breaker_fails_only_its_guardrail(guardrail: Guardrail, breaker: Breaker) -> None:
    proposal, broken_context = breaker(design_plan(), context())

    failures = check(proposal, broken_context)

    assert {failure.guardrail for failure in failures} == {guardrail}
    assert all(failure.detail for failure in failures)


def test_a_skeleton_long_run_past_the_longest_session_fails() -> None:
    template = replace(context().template, max_long_run_min=139)

    failures = check(design_plan(), replace(context(), template=template))

    # 14 mi at 10:42 per mile takes 150 min. The event week's 13.1 mi (140 min) is the race itself.
    assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.SESSION_LENGTH, 12)]


def test_the_taper_weeks_grow_with_the_distance() -> None:
    assert [taper_weeks(m) for m in (5000, 10_000, 21_097.5, 42_195)] == [2, 2, 3, 4]


def test_an_empty_proposal_fails_the_structure_rules() -> None:
    failures = check(Proposal(weeks=(), sessions=()), context())

    assert {failure.guardrail for failure in failures} == {
        Guardrail.SKELETON_WEEKS,
        Guardrail.DETAIL_WINDOW,
        Guardrail.LONG_RUN_DAY,
    }
