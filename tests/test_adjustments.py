from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, time
from itertools import count

import pytest

from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adjustments import (
    added_failures,
    apply_moves,
    changed_sessions,
    classify,
    movable_sessions,
    move_possible,
)
from run_app.errors import InvalidProposalError
from run_app.models import (
    Activity,
    ActivityType,
    AdjustedSession,
    AdjustmentKind,
    AdjustmentProposal,
    AdjustmentRequest,
    DistanceUnit,
    Guardrail,
    HandMark,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    RunSession,
    RunType,
    SessionMove,
    SessionState,
    Trigger,
    TriggerKind,
    Weekday,
)
from run_app.plan import ZONE_OF, maintenance_weeks
from tests.plans import (
    HALF,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    active,
    context,
    day,
    design_plan,
    maintenance_context,
    run,
    with_week,
)

AT = datetime(2026, 12, 4, 18, tzinfo=UTC)
MILES, FRI = DistanceUnit.MILES, Weekday.FRIDAY
TODAY = day(1, 2)
"""Wednesday of week 1."""


def _plan(proposal: Proposal | None = None) -> Plan:
    """The design plan, active, with session ids."""
    p = proposal or design_plan()
    ids = count(1)
    return Plan(
        1,
        PlanKind.EVENT,
        PlanState.ACTIVE,
        HALF,
        STARTS_ON,
        24 * MILE_M,
        p.weeks,
        tuple(replace(s, id=next(ids)) for s in p.sessions),
        AT,
        AT,
        tuple(replace(s, id=next(ids)) for s in p.lifts),
    )


def _proposal(plan: Plan) -> Proposal:
    return Proposal(plan.weeks, plan.sessions, plan.lifts)


def _week_1(plan: Plan) -> Plan:
    """Week 1 as on Wednesday: Tuesday missed, Wednesday's threshold run done, Friday's lift
    marked, Saturday's easy run skipped, and a race in week 2."""
    tue, wed, thu, sat, sun, *rest = plan.sessions
    start = datetime.combine(TODAY, time(6))
    done = Activity(9, ActivityType.RUN, "Run", start, start.replace(tzinfo=UTC), 2400, 8000)
    race = replace(run(day(2, 4), RunType.RACE, 6.2), id=99)
    return replace(
        plan,
        sessions=(
            replace(tue, state=SessionState.MISSED),
            replace(wed, state=SessionState.COMPLETED, activity=done),
            thu,
            replace(sat, state=SessionState.SKIPPED),
            sun,
            *rest,
            race,
        ),
        lifts=(plan.lifts[0], replace(plan.lifts[1], mark=HandMark(30, AT))),
    )


def _pace(plan: Plan) -> Trigger:
    """A pace trigger on Wednesday's completed threshold run."""
    return Trigger(TriggerKind.PACE, "activity:9", plan.sessions[1])


def _missed(plan: Plan) -> Trigger:
    """The trigger of Tuesday's missed run."""
    return Trigger(TriggerKind.MISSED, "missed:tuesday", plan.sessions[0])


def test_only_open_sessions_from_today_on_may_move() -> None:
    week_1 = _week_1(_plan())
    plan = replace(week_1, lifts=(replace(week_1.lifts[0], on=day(1, 1)), week_1.lifts[1]))

    movable = movable_sessions(plan, TODAY, _pace(plan))

    assert movable == (plan.sessions[2], plan.sessions[4], *plan.sessions[5:10])
    assert [s.on for s in movable] == sorted(s.on for s in movable)


def test_only_the_missed_session_of_the_trigger_may_move_and_only_inside_its_week() -> None:
    week_1 = _week_1(_plan())
    plan = replace(
        week_1, lifts=(replace(week_1.lifts[0], state=SessionState.MISSED), week_1.lifts[1])
    )
    tuesday = plan.sessions[0]

    movable = movable_sessions(plan, TODAY, _missed(plan))

    assert movable == (tuesday, *movable_sessions(plan, TODAY, _pace(plan)))
    assert tuesday not in movable_sessions(plan, day(1, 6), _missed(plan))


def test_a_moved_missed_session_is_planned_on_a_later_day_of_its_week() -> None:
    plan = _week_1(_plan())
    tuesday = plan.sessions[0]
    movable = movable_sessions(plan, TODAY, _missed(plan))

    after = apply_moves(
        plan, movable, AdjustmentProposal((SessionMove(1, Weekday.FRIDAY),), "-"), TODAY
    )

    assert after.sessions[0] == replace(tuesday, on=day(1, 4), state=SessionState.PLANNED)
    assert after.sessions[1:] == plan.sessions[1:]
    assert classify(plan, after) is AdjustmentKind.MINOR
    assert changed_sessions(plan, after) == (AdjustedSession(tuesday, after.sessions[0]),)


@pytest.mark.parametrize("weekday", [Weekday.MONDAY, Weekday.TUESDAY], ids=["earlier", "own day"])
def test_a_missed_session_cannot_move_to_its_own_day_or_earlier(weekday: Weekday) -> None:
    plan = _week_1(_plan())
    proposal = AdjustmentProposal((SessionMove(1, weekday),), "-")

    with pytest.raises(InvalidProposalError, match="after today"):
        apply_moves(plan, movable_sessions(plan, TODAY, _missed(plan)), proposal, TODAY)


def test_a_move_keeps_the_session_and_its_id_on_another_day_of_its_week() -> None:
    plan = _week_1(_plan())
    movable = movable_sessions(plan, TODAY, _pace(plan))
    thursday = movable[0]
    assert thursday == plan.sessions[THU]

    after = apply_moves(
        plan, movable, AdjustmentProposal((SessionMove(1, Weekday.FRIDAY),), "-"), TODAY
    )

    assert after.sessions[2] == replace(thursday, on=day(1, 4))
    assert (after.weeks, after.lifts) == (plan.weeks, plan.lifts)
    assert after.sessions[:2] + after.sessions[3:] == plan.sessions[:2] + plan.sessions[3:]
    assert classify(plan, after) is AdjustmentKind.MINOR
    assert changed_sessions(plan, after) == (AdjustedSession(thursday, after.sessions[2]),)


@pytest.mark.parametrize(
    ("moves", "message"),
    [
        pytest.param([(0, Weekday.FRIDAY)], "Session 0 is not a number", id="index 0"),
        pytest.param([(8, Weekday.FRIDAY)], "Session 8 is not a number", id="index over"),
        pytest.param([(1, Weekday.FRIDAY), (1, Weekday.SATURDAY)], "moved twice", id="twice"),
        pytest.param([(1, Weekday.TUESDAY)], "after today", id="before today"),
        pytest.param([(1, Weekday.WEDNESDAY)], "after today", id="today"),
        pytest.param([(1, Weekday.THURSDAY)], "already on thursday", id="own day"),
        pytest.param([], "at least one move", id="no move"),
        pytest.param([(1, Weekday.SATURDAY)], "Saturday already has a run", id="on a run"),
        pytest.param([(1, Weekday.SUNDAY)], "Sunday already has a run", id="on the long run"),
        pytest.param([(5, Weekday.FRIDAY)], "Friday already has a run", id="on a race"),
    ],
)
def test_a_move_that_breaks_a_rule_is_refused(
    moves: list[tuple[int, Weekday]], message: str
) -> None:
    plan = _week_1(_plan())
    proposal = AdjustmentProposal(tuple(SessionMove(i, d) for i, d in moves), "-")

    with pytest.raises(InvalidProposalError, match=message):
        apply_moves(plan, movable_sessions(plan, TODAY, _pace(plan)), proposal, TODAY)


def test_two_runs_may_swap_days() -> None:
    plan = _week_1(_plan())
    moves = (SessionMove(1, Weekday.SUNDAY), SessionMove(2, Weekday.THURSDAY))
    movable = movable_sessions(plan, TODAY, _pace(plan))
    after = apply_moves(plan, movable, AdjustmentProposal(moves, "-"), TODAY)
    assert [s.on for s in after.sessions[2:5]] == [day(1, 6), day(1, 5), day(1, 3)]


def test_a_move_is_possible_only_to_a_later_day_of_the_week() -> None:
    sunday = _plan().sessions[4]
    thursday = _plan().sessions[2]

    assert not move_possible([sunday], day(1, 6))
    assert not move_possible([sunday], day(1, 5))
    assert move_possible([thursday], TODAY)
    assert not move_possible([], TODAY)


def _swap(proposal: Proposal, session: RunSession) -> Proposal:
    """The proposal with `session` in place of the session with its id."""
    sessions = tuple(session if s.id == session.id else s for s in proposal.sessions)
    return replace(proposal, sessions=sessions)


THU = 2
"""The position of Thursday's easy run of week 1."""


def _no_exercises(proposal: Proposal) -> Proposal:
    lift, *rest = proposal.lifts
    return replace(proposal, lifts=(replace(lift, exercises=()), *rest))


Change = Callable[[Proposal], Proposal]
CHANGES: dict[str, Change] = {
    "removed": lambda p: replace(p, sessions=p.sessions[1:]),
    "distance": lambda p: _swap(p, replace(p.sessions[THU], distance_m=1)),
    "type": lambda p: _swap(p, replace(p.sessions[THU], run_type=RunType.INTERVAL)),
    "text": lambda p: _swap(p, replace(p.sessions[THU], description="Hills")),
    "other week": lambda p: _swap(p, replace(p.sessions[THU], on=day(2, 4))),
    "skeleton": lambda p: with_week(p, 1, volume_mi=40),
    "exercises": _no_exercises,
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES.keys())
def test_any_change_but_a_move_inside_the_week_is_major(change: Change) -> None:
    plan = _plan()

    assert classify(plan, change(_proposal(plan))) is AdjustmentKind.MAJOR


def test_only_the_failures_that_a_move_adds_count() -> None:
    plan = _proposal(_plan())
    sunday_long = _swap(plan, replace(plan.sessions[4], on=day(1, 5)))
    # With Saturday as the long run day, the plan already fails every week.
    saturday = replace(context(), template=replace(TEMPLATE, long_run_day=Weekday.SATURDAY))

    assert added_failures(plan, plan, context()) == ()
    assert [f.guardrail for f in added_failures(plan, sunday_long, context())] == [
        Guardrail.LONG_RUN_DAY
    ]
    assert added_failures(plan, sunday_long, saturday) == ()


SEED_TEMPLATE = replace(
    TEMPLATE,
    run_days=frozenset({Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
    long_run_day=Weekday.SATURDAY,
    lifting_days=frozenset(),
)
SEED_TODAY = day(2, 2)


def _seed_plan() -> Plan:
    """The shape of the e2e seed: a maintenance plan whose week 1 has a missed easy run, a missed
    threshold run and a long run, week 2 empty, and weeks 3 and 4 with an easy run on Monday, a
    threshold run on Wednesday and a long run on Saturday. Friday is a free run day."""
    week = [(0, RunType.EASY, 5_000.0), (2, RunType.THRESHOLD, 8_000.0), (5, RunType.LONG, 16e3)]
    sessions = tuple(
        RunSession(day(w, d), t, m, ZONE_OF[t], "Hill reps" if t is RunType.THRESHOLD else "")
        for w in (1, 3, 4)
        for d, t, m in week
    )
    missed = SessionState.MISSED
    sessions = (
        replace(sessions[0], state=missed),
        replace(sessions[1], state=missed),
        *sessions[2:],
    )
    weeks = maintenance_weeks(STARTS_ON, range(1, 5), sessions, ())
    return replace(active(Proposal(weeks, sessions)), kind=PlanKind.MAINTENANCE, event=None)


def _seed_request(proposer: GeneratedProposer) -> tuple[Plan, Proposal, AdjustmentRequest]:
    plan = _seed_plan()
    trigger = Trigger(TriggerKind.MISSED, "missed:threshold", plan.sessions[1])
    movable = movable_sessions(plan, SEED_TODAY, trigger)
    request = AdjustmentRequest(plan, trigger, movable, SEED_TODAY, MILES, SEED_TEMPLATE)
    return (
        plan,
        apply_moves(plan, movable, proposer.propose_adjustment(request), SEED_TODAY),
        request,
    )


def test_the_fake_moves_an_easy_run_to_a_free_run_day_and_adds_no_failure() -> None:
    plan, after, _ = _seed_request(GeneratedProposer())
    seed = replace(maintenance_context(), template=SEED_TEMPLATE)

    assert added_failures(_proposal(plan), after, seed) == ()
    assert changed_sessions(plan, after) == (
        AdjustedSession(plan.sessions[3], replace(plan.sessions[3], on=day(3, 4))),
    )

    week_1 = replace(context(), template=replace(TEMPLATE, run_days=TEMPLATE.run_days | {FRI}))
    design = _plan()
    trigger = Trigger(TriggerKind.PACE, "activity:9", design.sessions[1])
    movable = movable_sessions(design, TODAY, trigger)
    request = AdjustmentRequest(design, trigger, movable, TODAY, MILES, week_1.template)
    moves = GeneratedProposer(retry=True).propose_adjustment(request)
    moved = apply_moves(design, movable, moves, TODAY)

    assert moves.reason == (
        "Moved Thursday's easy run to Friday to keep the week balanced after the threshold run "
        "off its pace."
    )
    assert added_failures(_proposal(design), moved, week_1) == ()


def test_the_fake_retry_first_breaks_the_run_days_then_passes() -> None:
    proposer = GeneratedProposer(retry=True)
    plan, first, request = _seed_request(proposer)
    seed = replace(maintenance_context(), template=SEED_TEMPLATE)

    failures = added_failures(_proposal(plan), first, seed)
    assert [f.guardrail for f in failures] == [Guardrail.RUN_DAYS]
    assert first.sessions[3].on == day(3, 1)

    answer = proposer.propose_adjustment(replace(request, failures=failures))
    second = apply_moves(plan, request.movable, answer, SEED_TODAY)
    assert added_failures(_proposal(plan), second, seed) == ()


def test_the_fake_with_no_free_run_day_has_no_answer() -> None:
    plan = _plan()
    trigger = _pace(plan)
    movable = movable_sessions(plan, TODAY, trigger)
    request = AdjustmentRequest(plan, trigger, movable, TODAY, MILES, TEMPLATE)

    with pytest.raises(InvalidProposalError, match="No easy run can move"):
        GeneratedProposer().propose_adjustment(request)
