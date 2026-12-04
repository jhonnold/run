from collections.abc import Callable
from dataclasses import replace

import pytest

from run_app.guardrail_limits import taper_weeks
from run_app.guardrails import check
from run_app.models import Guardrail, GuardrailContext, LiftingSession, Proposal, RunType
from tests.plans import context, day, design_plan, run, with_run, with_week

Breaker = Callable[[Proposal, GuardrailContext], tuple[Proposal, GuardrailContext]]


def _plan(change: Callable[[Proposal], Proposal]) -> Breaker:
    return lambda proposal, context: (change(proposal), context)


def _context(change: Callable[[GuardrailContext], GuardrailContext]) -> Breaker:
    return lambda proposal, context: (proposal, change(context))


BREAKERS: dict[Guardrail, Breaker] = {
    # Week 4 at 34.5 mi is 15% over the 30 mi of week 3.
    Guardrail.WEEKLY_INCREASE: _plan(lambda p: with_week(p, 4, volume_mi=34.5)),
    # A 13 mi long run is 36% of the 36 mi of week 7.
    Guardrail.LONG_RUN_SHARE: _plan(lambda p: with_week(p, 7, long_run_mi=13)),
    # Thursday of week 1 turns to threshold, the day after Wednesday's threshold run.
    Guardrail.HARD_DAYS: _plan(lambda p: with_run(p, day(1, 3), RunType.THRESHOLD, 4)),
    # Heavy legs on Tuesday of week 2, the day before the intervals.
    Guardrail.HEAVY_LEGS: _context(
        lambda c: replace(c, lifts=(*c.lifts, LiftingSession(day(2, 1), heavy_legs=True)))
    ),
    # Week 15 at 30 mi is 94% of the 32 mi of week 14.
    Guardrail.TAPER: _plan(lambda p: with_week(p, 15, volume_mi=30)),
    # The Saturday run of the reduced weekend grows to 4 mi, 43 min. Thursday gives back 1.5 mi.
    Guardrail.DISRUPTIONS: _plan(
        lambda p: with_run(with_run(p, day(2, 5), RunType.EASY, 4), day(2, 3), RunType.EASY, 4)
    ),
    # Week 8 is missing.
    Guardrail.SKELETON_WEEKS: _plan(
        lambda p: replace(p, weeks=tuple(w for w in p.weeks if w.number != 8))
    ),
    # An easy run on Tuesday of week 3, past the detail window.
    Guardrail.DETAIL_WINDOW: _plan(
        lambda p: replace(p, sessions=(*p.sessions, run(day(3, 1), RunType.EASY, 4)))
    ),
    # Thursday's run of week 1 moves to Friday, which is not a run day.
    Guardrail.RUN_DAYS: _plan(
        lambda p: replace(
            p,
            sessions=tuple(
                replace(s, on=day(1, 4)) if s.on == day(1, 3) else s for s in p.sessions
            ),
        )
    ),
    # The long run of week 1 moves to Saturday, and Sunday takes the easy run.
    Guardrail.LONG_RUN_DAY: _plan(
        lambda p: with_run(with_run(p, day(1, 5), RunType.LONG, 8), day(1, 6), RunType.EASY, 4)
    ),
    # An 8 mi easy run takes 86 min at 10:42 per mile (max 75). Thursday gives back 3 mi.
    Guardrail.SESSION_LENGTH: _plan(
        lambda p: with_run(with_run(p, day(1, 1), RunType.EASY, 8), day(1, 3), RunType.EASY, 1)
    ),
    # Saturday of week 1 drops to 1 mi: the week adds up to 23 of 26 mi, 12% short.
    Guardrail.VOLUME_MATCH: _plan(lambda p: with_run(p, day(1, 5), RunType.EASY, 1)),
}


def test_the_design_plan_passes() -> None:
    assert check(design_plan(), context()) == []


@pytest.mark.parametrize("guardrail", list(BREAKERS))
def test_a_breaker_fails_only_its_guardrail(guardrail: Guardrail) -> None:
    proposal, broken_context = BREAKERS[guardrail](design_plan(), context())

    failures = check(proposal, broken_context)

    assert {failure.guardrail for failure in failures} == {guardrail}
    assert all(failure.detail for failure in failures)


def test_a_skeleton_long_run_past_the_longest_session_fails() -> None:
    template = replace(context().template, max_long_run_min=140)

    failures = check(design_plan(), replace(context(), template=template))

    # 14 mi at 10:42 per mile takes 150 min. The event week's 13.1 mi is the race itself.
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
