from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from run_app.adapters.claude_fake import GeneratedProposer
from run_app.errors import (
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    InvalidHandMarkError,
    InvalidProposalError,
    LiftNotChangeableError,
    LiftRebuildFailedError,
    SessionNotFoundError,
)
from run_app.guardrail_limits import NIGGLE_EXERCISES
from run_app.guardrails import check
from run_app.lifting import FULL_GYM, exercise
from run_app.managers.lifts import LiftManager, LiftProposer
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs
from run_app.managers.settings import SettingsManager
from run_app.models import (
    BodyPart,
    EquipmentProfile,
    ExerciseGroup,
    ExerciseKey,
    Guardrail,
    GuardrailFailure,
    HandMark,
    HomeGym,
    LiftExercise,
    LiftingSession,
    MobilitySession,
    Niggle,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    RestTimers,
    Result,
    RunType,
    SessionState,
    Side,
    WeightUnit,
)
from run_app.plan import MAINTENANCE_WEEKS
from run_app.recovery import recovery_block
from tests.fakes import (
    FakeActivityLookup,
    FakeDisruptions,
    FakeLiftProposer,
    FakeNiggles,
    FakePlanBuildStore,
    FakePlanStore,
    FakeResultStore,
    FakeSettingsStore,
    a_strength,
)
from tests.plans import (
    GEAR,
    HALF,
    LB_KG,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    allowed,
    context,
    day,
    design_plan,
    maintenance_plan,
    with_run,
)

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
MONDAY, FRIDAY = 150, 151
"""The lifting sessions of week 1 in the active plan. Those of the new plan are 250 and 251."""
TUESDAY_RUN = 100
GYM = EquipmentProfile.GYM
HOME = EquipmentProfile.HOME
_X = ExerciseKey
GYM_ANSWER = (
    LiftExercise(_X.BACK_SQUAT, 3, 5, 95 * LB_KG),
    LiftExercise(_X.LEG_PRESS, 3, 10, 0),
    LiftExercise(_X.DEAD_BUG, 2, 10, 0),
    LiftExercise(_X.PUSH_UP, 2, 10, 0),
)


def _plan(plan_id: int, state: PlanState, proposal: Proposal) -> Plan:
    """The proposal as a stored plan. Runs have ids from `plan_id`00 and lifts from `plan_id`50.

    A proposal of 4 weeks is a maintenance plan at 24 mi.
    """
    weeks = proposal.weeks
    runs = tuple(replace(s, id=plan_id * 100 + i) for i, s in enumerate(proposal.sessions))
    lifts = tuple(replace(s, id=plan_id * 100 + 50 + i) for i, s in enumerate(proposal.lifts))
    plan = Plan(plan_id, PlanKind.EVENT, state, HALF, STARTS_ON, 0, weeks, runs, NOW, lifts=lifts)
    if len(weeks) == MAINTENANCE_WEEKS:
        return replace(plan, kind=PlanKind.MAINTENANCE, event=None, weekly_target_m=24 * MILE_M)
    return plan


class Setup:
    """An active and a new plan from the proposal, and the home gym gear of the design plan."""

    def __init__(
        self,
        proposer: LiftProposer | None = None,
        proposal: Proposal | None = None,
        today: date = TODAY,
    ) -> None:
        proposal = proposal or design_plan()
        self.proposer = proposer or GeneratedProposer()
        self.plans = FakePlanStore(
            FakePlanBuildStore(),
            _plan(1, PlanState.ACTIVE, proposal),
            _plan(2, PlanState.PENDING, proposal),
        )
        self.before = list(self.plans.plans)
        settings = FakeSettingsStore()
        settings.template = TEMPLATE
        settings.home_gym = HomeGym(GEAR)
        settings.rest_timers = RestTimers(legs_s=90, core_s=45, upper_s=60)
        results = FakeResultStore(Result(21_097.5, 6300, date(2026, 11, 1), "Half"))
        self.niggles = FakeNiggles()
        self.manager = LiftManager(
            self.proposer,
            self.plans,
            zones=PaceZoneManager(results, FakeActivityLookup(), lambda: today, lambda: NOW),
            settings=SettingsManager(settings),
            today=lambda: today,
            now=lambda: NOW,
            disruptions=HardInputs(FakeDisruptions(), lambda: today, self.niggles),
        )

    def lift(self, session_id: int) -> LiftingSession:
        plan = self.plans.plan_of_session(session_id)
        assert plan is not None
        return next(s for s in plan.lifts if s.id == session_id)


def _keys(lift: LiftingSession) -> set[ExerciseKey]:
    return {e.exercise for e in lift.exercises}


_RUNS = design_plan().sessions
HAND_MOVED = replace(
    design_plan(), sessions=(*_RUNS[:2], replace(_RUNS[2], on=day(1, 4)), *_RUNS[3:])
)
"""The design plan with Thursday's easy run moved by hand to Friday, which is not a run day."""


@pytest.mark.parametrize(
    "proposal",
    [design_plan(), maintenance_plan(), HAND_MOVED],
    ids=["event", "maintenance", "a run moved by hand"],
)
@pytest.mark.parametrize("session_id", [MONDAY, 250])
def test_switch_to_gym_changes_that_session_only(session_id: int, proposal: Proposal) -> None:
    setup = Setup(proposal=proposal)
    old = setup.lift(session_id)

    plans = setup.manager.switch_profile(session_id, GYM)

    new = setup.lift(session_id)
    assert (new.id, new.on, new.profile, new.state) == (session_id, old.on, GYM, old.state)
    assert {_X.LEG_PRESS, _X.BACK_SQUAT} <= _keys(new)
    assert [e.sets for e in new.exercises] == [e.sets for e in old.exercises]
    # The rest timers come from Settings: legs 90 s, core 45 s, upper 60 s.
    rest = {ExerciseGroup.LEGS: 90, ExerciseGroup.CORE: 45, ExerciseGroup.UPPER: 60}
    assert [e.rest_s for e in new.exercises] == [
        rest[exercise(e.exercise).group] for e in new.exercises
    ]
    # Nothing else changes: not the weeks, the runs, the other lifts or the other plan.
    assert setup.plans.plans == [
        replace(plan, lifts=tuple(new if s.id == session_id else s for s in plan.lifts))
        for plan in setup.before
    ]
    assert (plans.active, plans.pending) == (setup.plans.active(), setup.plans.pending())
    assert setup.plans.rebuilds == [(session_id, 1, NOW)]


def test_switch_back_to_home_gym_uses_home_exercises() -> None:
    setup = Setup()
    setup.manager.switch_profile(MONDAY, GYM)
    gym = setup.lift(MONDAY)

    plans = setup.manager.switch_profile(MONDAY, HOME)

    home = setup.lift(MONDAY)
    assert home.profile == HOME
    assert _keys(home) <= allowed(GEAR)
    assert _keys(home).isdisjoint(_keys(gym))
    assert plans.active is not None
    lifts = plans.active.lifts
    assert check(Proposal(plans.active.weeks, plans.active.sessions, lifts), context()) == []
    # The rule checks the profile of each session: the gym exercises are not allowed at home.
    at_home = tuple(replace(gym, profile=HOME) if s.id == MONDAY else s for s in lifts)
    failures = check(Proposal(plans.active.weeks, plans.active.sessions, at_home), context())
    assert {f.guardrail for f in failures} == {Guardrail.EXERCISES}
    assert setup.plans.rebuilds == [(MONDAY, 1, NOW), (MONDAY, 1, NOW)]


def test_a_heavy_legs_answer_before_a_hard_run_is_retried_then_nothing_changes() -> None:
    # The threshold run moves to Saturday, the day after Friday's light lifting session.
    proposal = with_run(design_plan(), day(1, 2), RunType.EASY, 5)
    proposal = with_run(proposal, day(1, 5), RunType.THRESHOLD, 4)
    heavy = LiftingSession(day(1, 4), design_plan().lifts[0].exercises, "Heavy legs")
    setup = Setup(FakeLiftProposer(heavy, heavy), proposal)

    with pytest.raises(LiftRebuildFailedError, match="after 2 tries") as raised:
        setup.manager.switch_profile(FRIDAY, GYM)

    assert "Heavy legs lifting on Friday 2026-12-11" in str(raised.value)
    assert isinstance(setup.proposer, FakeLiftProposer)
    first, second = setup.proposer.requests
    assert (first.profile, first.sets, first.heavy_legs) == (GYM, 10, False)
    assert {e.key for e in first.exercises} == allowed(FULL_GYM)
    assert first.gear == ("Dumbbells", "Kettlebell", "Flat bench")
    assert (first.max_session_min, first.weight) == (75, WeightUnit.POUNDS)
    assert (first.previous, first.failures) == (None, ())
    assert second.previous is not None
    assert second.previous.exercises == heavy.exercises
    assert [f.guardrail for f in second.failures] == [Guardrail.HEAVY_LEGS]
    assert setup.plans.plans == setup.before
    assert setup.plans.rebuilds == [(FRIDAY, 2, NOW)]


def test_an_invalid_answer_counts_as_a_try() -> None:
    answer = replace(design_plan().lifts[0], exercises=GYM_ANSWER, description="Gym legs")
    setup = Setup(FakeLiftProposer(InvalidProposalError("exercises: too short"), answer))

    setup.manager.switch_profile(MONDAY, GYM)

    assert isinstance(setup.proposer, FakeLiftProposer)
    _, second = setup.proposer.requests
    shape = GuardrailFailure(Guardrail.PROPOSAL_SHAPE, "exercises: too short")
    assert (second.previous, second.failures) == (None, (shape,))
    saved = setup.lift(MONDAY)
    assert (saved.exercises, saved.description, saved.profile) == (GYM_ANSWER, "Gym legs", GYM)
    assert setup.plans.rebuilds == [(MONDAY, 2, NOW)]


@pytest.mark.parametrize("error", [ClaudeNotLoggedInError(), ClaudeUnavailableError("timeout")])
def test_a_claude_error_stops_the_switch_at_once(error: Exception) -> None:
    setup = Setup(FakeLiftProposer(error))

    with pytest.raises(type(error)):
        setup.manager.switch_profile(MONDAY, GYM)

    assert setup.plans.plans == setup.before
    assert setup.plans.rebuilds == [(MONDAY, 1, NOW)]


def test_only_a_planned_lift_from_today_on_in_the_active_or_new_plan_can_switch() -> None:
    setup = Setup(FakeLiftProposer())
    setup.manager.switch_profile(MONDAY, HOME)  # The profile that it has: no call.
    for session_id in (999, TUESDAY_RUN):
        with pytest.raises(SessionNotFoundError):
            setup.manager.switch_profile(session_id, GYM)
    for state, sentence in [
        (SessionState.SKIPPED, "skipped for a disruption"),
        (SessionState.COMPLETED, "completed"),
    ]:
        setup.plans.plans[0] = replace(
            setup.plans.plans[0],
            lifts=tuple(replace(s, state=state) for s in setup.before[0].lifts),
        )
        with pytest.raises(LiftNotChangeableError, match=sentence):
            setup.manager.switch_profile(MONDAY, GYM)
    with pytest.raises(LiftNotChangeableError, match="completed"):
        setup.manager.switch_profile(MONDAY, GYM)
    setup.plans.plans[1] = replace(setup.plans.plans[1], state=PlanState.REJECTED)
    with pytest.raises(LiftNotChangeableError, match="not in the active or the new plan"):
        setup.manager.switch_profile(250, GYM)
    past = Setup(FakeLiftProposer(), today=day(1, 1))
    with pytest.raises(LiftNotChangeableError, match="in the past"):
        past.manager.switch_profile(MONDAY, GYM)

    assert isinstance(setup.proposer, FakeLiftProposer)
    assert setup.proposer.requests == []
    assert setup.plans.rebuilds == []


def test_a_mark_made_while_claude_answers_stays_and_the_switch_is_refused() -> None:
    answer = replace(design_plan().lifts[0], exercises=GYM_ANSWER)
    setup = Setup(FakeLiftProposer(answer))
    assert isinstance(setup.proposer, FakeLiftProposer)
    setup.proposer.while_answering = lambda: setup.manager.mark(MONDAY, 40)

    with pytest.raises(LiftNotChangeableError, match="completed during the rebuild"):
        setup.manager.switch_profile(MONDAY, GYM)

    old = setup.before[0].lifts[0]
    assert setup.lift(MONDAY) == replace(old, state=SessionState.COMPLETED, mark=HandMark(40, NOW))
    assert setup.plans.rebuilds == [(MONDAY, 1, NOW)]
    # A disruption saved meanwhile skips it instead.
    skipped = Setup(FakeLiftProposer(answer))
    assert isinstance(skipped.proposer, FakeLiftProposer)
    lift = replace(skipped.lift(MONDAY), state=SessionState.SKIPPED)
    skipped.proposer.while_answering = lambda: skipped.plans.save_lift(lift)
    with pytest.raises(LiftNotChangeableError, match="skipped for a disruption"):
        skipped.manager.switch_profile(MONDAY, GYM)
    assert skipped.lift(MONDAY) == lift


def test_mark() -> None:
    setup = Setup()

    plans = setup.manager.mark(FRIDAY, 40)

    old, marked = setup.before[0], setup.lift(FRIDAY)
    assert (marked.state, marked.mark) == (SessionState.COMPLETED, HandMark(40, NOW))
    assert marked == replace(old.lifts[1], state=SessionState.COMPLETED, mark=HandMark(40, NOW))
    assert plans.active == replace(old, lifts=(old.lifts[0], marked))
    # A lift that became missed can still be marked.
    late = Setup(today=day(2, 0))
    late.plans.save_links(1, [], [replace(late.lift(FRIDAY), state=SessionState.MISSED)])
    late.manager.mark(FRIDAY, 40)
    assert late.lift(FRIDAY).state is SessionState.COMPLETED


def test_unmark() -> None:
    setup = Setup()
    setup.manager.mark(FRIDAY, 40)

    plans = setup.manager.unmark(FRIDAY)

    assert setup.lift(FRIDAY) == setup.before[0].lifts[1]
    assert setup.plans.plans == setup.before
    assert plans.active == setup.before[0]
    # After its day, the lift is missed. A strength activity that linked after the mark keeps it
    # completed.
    late = Setup(today=day(2, 0))
    late.manager.mark(FRIDAY, 40)
    late.manager.unmark(FRIDAY)
    assert late.lift(FRIDAY).state is SessionState.MISSED
    late.manager.mark(FRIDAY, 40)
    strength = a_strength(1, day(1, 4), 40)
    late.plans.save_links(1, [], [replace(late.lift(FRIDAY), activity=strength)])
    late.manager.unmark(FRIDAY)
    unmarked = late.lift(FRIDAY)
    assert (unmarked.state, unmarked.mark, unmarked.activity) == (
        SessionState.COMPLETED,
        None,
        strength,
    )
    # So does a Hevy workout.
    hevy = Setup(today=day(2, 0))
    hevy.manager.mark(FRIDAY, 40)
    hevy.plans.save_links(1, [], [replace(hevy.lift(FRIDAY), hevy_workout_id="w1")])
    hevy.manager.unmark(FRIDAY)
    assert (hevy.lift(FRIDAY).state, hevy.lift(FRIDAY).hevy_workout_id) == (
        SessionState.COMPLETED,
        "w1",
    )


def test_a_switch_and_an_unmark_leave_no_exercise_that_an_open_niggle_rules_out() -> None:
    setup = Setup()
    knee = Niggle(TODAY, BodyPart.KNEE, Side.RIGHT, 3, 1)
    setup.niggles.rows.append(knee)

    setup.manager.switch_profile(MONDAY, GYM)

    # Claude's gym session has a leg press and a back squat: code removes them, as a build does.
    switched = setup.lift(MONDAY)
    assert switched.profile == GYM
    assert switched.exercises
    assert _keys(switched).isdisjoint(NIGGLE_EXERCISES[BodyPart.KNEE])
    assert switched.description.endswith("fewer, for the niggle")
    # A lift marked before the niggle and unmarked after it is planned with its limits.
    marked = Setup()
    marked.manager.mark(FRIDAY, 40)
    marked.niggles.rows.append(replace(knee, body_part=BodyPart.ACHILLES))
    answer = marked.manager.unmark(FRIDAY)
    unmarked = marked.lift(FRIDAY)
    assert unmarked.state is SessionState.PLANNED
    # The answer carries the lift as the limits left it, so the runner sees the change.
    assert answer.active is not None
    assert unmarked in answer.active.lifts
    assert unmarked.description.endswith("fewer, for the niggle")
    assert {_X.REVERSE_LUNGE, _X.SINGLE_LEG_CALF_RAISE} <= _keys(setup.before[0].lifts[1])
    assert _keys(unmarked).isdisjoint(NIGGLE_EXERCISES[BodyPart.ACHILLES])


def test_only_a_planned_lift_of_the_active_plan_can_be_marked() -> None:
    setup = Setup()
    for minutes in (0, 301):
        with pytest.raises(InvalidHandMarkError, match="1 to 300 min"):
            setup.manager.mark(FRIDAY, minutes)
    with pytest.raises(LiftNotChangeableError, match="active plan"):
        setup.manager.mark(251, 40)
    with pytest.raises(LiftNotChangeableError, match="no hand mark"):
        setup.manager.unmark(FRIDAY)
    setup.manager.mark(FRIDAY, 300)
    with pytest.raises(LiftNotChangeableError, match="already completed"):
        setup.manager.mark(FRIDAY, 40)
    # A lift that a strength activity completed needs no mark.
    strength = a_strength(1, day(1, 0), 40)
    linked = replace(setup.lift(MONDAY), state=SessionState.COMPLETED, activity=strength)
    setup.plans.save_links(1, [], [linked])
    with pytest.raises(LiftNotChangeableError, match="already completed"):
        setup.manager.mark(MONDAY, 40)
    for session_id in (999, TUESDAY_RUN):
        with pytest.raises(SessionNotFoundError):
            setup.manager.mark(session_id, 40)
        with pytest.raises(SessionNotFoundError):
            setup.manager.unmark(session_id)


MOBILITY_MONDAY, MOBILITY_FRIDAY, MOBILITY_WEEK_2 = 160, 161, 162
"""The mobility sessions of the recovery block: Monday and Friday of week 1, Friday of week 2."""


def _block(today: date) -> Setup:
    """An active recovery block of 2 weeks from `STARTS_ON`. The template has no mobility in week
    2, so that one is added by hand."""
    setup = Setup(today=today)
    block = recovery_block(STARTS_ON, 2, TEMPLATE, ZONES, 64_000, today=STARTS_ON)
    runs = tuple(replace(s, id=100 + i) for i, s in enumerate(block.sessions))
    week_2 = MobilitySession(day(2, 4), 20, "Mobility")
    mobility = tuple(replace(m, id=160 + i) for i, m in enumerate((*block.mobility, week_2)))
    setup.plans.plans = [
        Plan(
            1,
            PlanKind.RECOVERY,
            PlanState.ACTIVE,
            None,
            STARTS_ON,
            64_000,
            block.weeks,
            runs,
            NOW,
            mobility=mobility,
        )
    ]
    return setup


def _mobility(setup: Setup, session_id: int) -> MobilitySession:
    plan = setup.plans.plan_of_session(session_id)
    assert plan is not None
    return next(m for m in plan.mobility if m.id == session_id)


@pytest.mark.parametrize("state", [SessionState.PLANNED, SessionState.SKIPPED, SessionState.MISSED])
def test_mark_mobility(state: SessionState) -> None:
    setup = _block(day(2, 0))
    setup.plans.save_mobility(replace(_mobility(setup, MOBILITY_MONDAY), state=state))

    plans = setup.manager.mark_mobility(MOBILITY_MONDAY)

    marked = _mobility(setup, MOBILITY_MONDAY)
    assert (marked.state, marked.mark) == (SessionState.COMPLETED, HandMark(20, NOW))
    assert plans.active is not None
    assert plans.active.mobility[0] == marked
    assert plans.active.mobility[1:] == setup.plans.plans[0].mobility[1:]


@pytest.mark.parametrize(
    ("session_id", "today", "state"),
    [
        (MOBILITY_MONDAY, TODAY, SessionState.PLANNED),
        (MOBILITY_MONDAY, day(1, 0), SessionState.PLANNED),
        (MOBILITY_MONDAY, day(1, 1), SessionState.SKIPPED),
        (MOBILITY_FRIDAY, day(2, 0), SessionState.SKIPPED),
        (MOBILITY_WEEK_2, day(2, 4), SessionState.PLANNED),
        (MOBILITY_WEEK_2, day(2, 4) + timedelta(days=1), SessionState.MISSED),
    ],
)
def test_unmark_mobility(session_id: int, today: date, state: SessionState) -> None:
    """A past session of week 1 is optional, so it is skipped, not missed."""
    setup = _block(today)
    setup.manager.mark_mobility(session_id)

    setup.manager.unmark_mobility(session_id)

    unmarked = _mobility(setup, session_id)
    assert (unmarked.state, unmarked.mark) == (state, None)


def test_only_a_mobility_session_of_the_active_plan_can_be_marked() -> None:
    setup = _block(TODAY)
    with pytest.raises(LiftNotChangeableError, match="no hand mark"):
        setup.manager.unmark_mobility(MOBILITY_MONDAY)
    setup.manager.mark_mobility(MOBILITY_MONDAY)
    with pytest.raises(LiftNotChangeableError, match="already done"):
        setup.manager.mark_mobility(MOBILITY_MONDAY)
    for session_id in (999, 100):
        with pytest.raises(SessionNotFoundError):
            setup.manager.mark_mobility(session_id)
        with pytest.raises(SessionNotFoundError):
            setup.manager.unmark_mobility(session_id)
    active = setup.plans.plans[0]
    pending = replace(
        active,
        id=2,
        state=PlanState.PENDING,
        mobility=tuple(replace(m, id=m.id and m.id + 100) for m in active.mobility),
    )
    setup.plans.plans.append(pending)
    with pytest.raises(LiftNotChangeableError, match="active plan"):
        setup.manager.mark_mobility(MOBILITY_FRIDAY + 100)
