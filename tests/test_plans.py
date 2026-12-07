import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from run_app.adapters.claude_prompt import parse_proposal
from run_app.disruptions import inside
from run_app.errors import (
    BuildInProgressError,
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    GuardrailsFailedError,
    InvalidEventError,
    InvalidProposalError,
    InvalidTargetError,
    InvalidWeeklyTemplateError,
    MissingPlanInputError,
    PlanNotFoundError,
    PlanNotPendingError,
    PlanPendingError,
)
from run_app.guardrails import HARD_RUNS, check
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import (
    NOT_LOGGED_IN,
    RESTARTED,
    UNEXPECTED,
    HardInputs,
    PlanManager,
)
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Activity,
    BaselineCorrections,
    BaselineValues,
    BodyPart,
    BuildReason,
    BuildState,
    BuildTry,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    EquipmentProfile,
    Event,
    ExerciseKey,
    GearKey,
    Guardrail,
    GuardrailFailure,
    HandMark,
    HomeGym,
    LiftExercise,
    Niggle,
    PaceZoneName,
    Phase,
    Plan,
    PlanChange,
    PlanKind,
    Plans,
    PlanState,
    PlanType,
    Proposal,
    RebuildOutcome,
    Result,
    RunSession,
    RunType,
    SessionState,
    Side,
    TemplateChange,
    TuneUpRace,
    Weekday,
    WeightUnit,
)
from run_app.plan import MAX_TARGET_M, maintenance_weeks, split_on, week_of, with_tune_ups
from run_app.plan_types import plan_limits
from run_app.sick import RAMP_RUN, ramp_changes
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentStore,
    FakeDisruptionStore,
    FakeNiggles,
    FakePlanBuildStore,
    FakePlanStore,
    FakeProposer,
    FakeResultStore,
    FakeSettingsStore,
    a_run,
    a_strength,
)
from tests.plans import (
    GEAR,
    HALF,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    RACE_B,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    allowed,
    context,
    day,
    design_plan,
    maintenance,
    maintenance_plan,
    race,
    with_run,
)

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
BASELINE = BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8)
INVALID = parse_proposal(
    json.loads((Path(__file__).parent / "fixtures" / "proposal-invalid.json").read_text()),
    STARTS_ON,
    DistanceUnit.MILES,
    WeightUnit.POUNDS,
)
SHAPE = InvalidProposalError("weeks: Field required")
TARGET_M = 24 * MILE_M


def _plan(plan_id: int, state: PlanState) -> Plan:
    weeks, sessions, lifts = design_plan().weeks, design_plan().sessions, design_plan().lifts
    return Plan(
        plan_id, PlanKind.EVENT, state, HALF, STARTS_ON, 0, weeks, sessions, NOW, lifts=lifts
    )


class Setup:
    """A runner with a result, a baseline and a weekly template, and the given answers."""

    def __init__(
        self,
        *answers: Proposal | Exception,
        result: bool = True,
        baseline: bool = True,
        activities: Sequence[Activity] = (),
    ) -> None:
        self.proposer = FakeProposer(*answers)
        self.builds = FakePlanBuildStore()
        self.plans = FakePlanStore(
            self.builds, _plan(1, PlanState.ACTIVE), _plan(2, PlanState.PENDING)
        )
        self.settings = settings = FakeSettingsStore()
        settings.template = TEMPLATE
        settings.home_gym = HomeGym(GEAR, ("Sandbag",))
        settings.baseline = (
            BaselineCorrections(24 * MILE_M, 5, 10 * MILE_M, 372.8) if baseline else None
        )
        results = [Result(21_097.5, 6300, date(2026, 11, 1), "Half")] if result else []
        self.today = TODAY
        self.disruptions = FakeDisruptionStore(self.plans, FakeAdjustmentStore(self.plans))
        self.niggles = FakeNiggles()
        self.manager = PlanManager(
            self.proposer,
            self.plans,
            self.builds,
            baseline=BaselineManager(FakeActivityLookup(*activities), settings, lambda: TODAY),
            zones=PaceZoneManager(
                FakeResultStore(*results), FakeActivityLookup(), lambda: TODAY, lambda: NOW
            ),
            settings=SettingsManager(settings),
            today=lambda: self.today,
            now=lambda: NOW,
            disruptions=HardInputs(self.disruptions, lambda: self.today, self.niggles),
        )

    def build(self, event: Event = HALF) -> int:
        build_id = self.manager.start(event).id
        self.manager.run(build_id)
        return build_id

    def build_maintenance(self, target_m: float = TARGET_M) -> int:
        """A maintenance build with the template of the maintenance plan."""
        self.settings.template = MAINTENANCE_TEMPLATE
        build_id = self.manager.start_maintenance(target_m).id
        self.manager.run(build_id)
        return build_id


def test_a_valid_proposal_waits_for_approval() -> None:
    setup = Setup(design_plan())
    old = list(setup.plans.plans)

    build_id = setup.build()

    [request] = setup.proposer.requests
    assert (request.starts_on, request.weeks, request.unit) == (STARTS_ON, 16, DistanceUnit.MILES)
    assert (request.baseline, request.zones, request.template) == (BASELINE, ZONES, TEMPLATE)
    assert (request.previous, request.failures) == (None, ())
    assert request.weight == WeightUnit.POUNDS
    assert {e.key for e in request.exercises} == allowed(GEAR)
    assert request.gear == ("Dumbbells", "Kettlebell", "Flat bench", "Sandbag")
    active, rejected, pending = setup.plans.plans
    assert active == old[0]
    assert rejected == replace(old[1], state=PlanState.REJECTED)
    assert (pending.state, pending.weeks, pending.sessions, pending.lifts) == (
        PlanState.PENDING,
        design_plan().weeks,
        design_plan().sessions,
        design_plan().lifts,
    )
    assert pending.baseline_weekly_m == BASELINE.weekly_distance_m
    build = setup.manager.latest_build()
    assert build is not None
    assert (build.id, build.state, build.plan_id, build.tries) == (
        build_id,
        BuildState.READY,
        pending.id,
        (),
    )


def test_a_build_over_a_disruption_applies_its_rules_and_approve_checks_them() -> None:
    setup = Setup(design_plan())
    off = Disruption(day(1, 2), day(1, 3), DisruptionMode.OFF, 1, "Travel")
    setup.disruptions.rows[1] = off
    off_context = replace(context(), disruptions=(off,))
    assert Guardrail.DISRUPTIONS in {f.guardrail for f in check(design_plan(), off_context)}

    setup.build()

    pending = setup.plans.plans[-1]
    assert len(setup.proposer.requests) == 1
    planned = [*design_plan().sessions, *design_plan().lifts]
    after = [*pending.sessions, *pending.lifts]
    assert [s.state for s in after if inside(off, s.on)] == [SessionState.SKIPPED] * 2
    assert [replace(s, state=SessionState.PLANNED) for s in after] == planned
    assert setup.manager.approve(pending.id).state is PlanState.ACTIVE
    # An open sick entry holds the days up to today only: the plan's days stay planned.
    sick = Setup(design_plan())
    sick.disruptions.rows[2] = Disruption(date(2026, 12, 3), None, DisruptionMode.SICK, 2)
    sick.build()
    built = sick.plans.plans[-1]
    assert {s.state for s in (*built.sessions, *built.lifts)} == {SessionState.PLANNED}
    assert sick.manager.approve(built.id).state is PlanState.ACTIVE
    # Well again before the approve: the approve eases the ramp days, as well again did.
    ramp = Setup(design_plan())
    ramp.disruptions.rows[2] = Disruption(date(2026, 12, 2), TODAY, DisruptionMode.SICK, 2)
    ramp.build()
    approved = ramp.manager.approve(ramp.plans.plans[-1].id)
    eased = [s for s in approved.sessions if TODAY < s.on <= TODAY + timedelta(days=7)]
    assert [s.run_type for s in eased] == [RunType.EASY] * len(eased)
    # The threshold run of Wednesday is an easy run now.
    assert [s.description for s in eased if s.on == date(2026, 12, 9)] == [RAMP_RUN]
    # A plan that keeps the ramp already is approved as it is: no run is eased twice.
    sessions = tuple(replace(s, id=None) for s in approved.sessions)
    kept = Setup(Proposal(design_plan().weeks, sessions, design_plan().lifts))
    kept.disruptions.rows[2] = ramp.disruptions.rows[2]
    kept.build()
    pending = kept.plans.plans[-1]
    assert kept.manager.approve(pending.id).sessions == pending.sessions
    # A plan built before the disruption was saved is refused on approve.
    late = Setup(design_plan())
    late.build()
    late.disruptions.rows[1] = off
    with pytest.raises(GuardrailsFailedError) as refused:
        late.manager.approve(late.plans.plans[-1].id)
    assert Guardrail.DISRUPTIONS in {f.guardrail for f in refused.value.failures}


ACHILLES_7 = Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 7, 1)


def test_a_build_rules_the_open_niggles_approve_checks_them_and_a_resolved_one_limits_nothing() -> (
    None
):
    setup = Setup(design_plan())
    setup.niggles.rows.append(ACHILLES_7)

    setup.build()

    pending = setup.plans.plans[-1]
    assert not [s for s in pending.sessions if s.run_type in HARD_RUNS]
    assert setup.manager.approve(pending.id).state is PlanState.ACTIVE
    # A plan built before the niggle was saved is refused on approve, by the niggle's rule.
    late = Setup(design_plan())
    late.build()
    late.niggles.rows.append(ACHILLES_7)
    with pytest.raises(GuardrailsFailedError) as refused:
        late.manager.approve(late.plans.plans[-1].id)
    details = " ".join(f.detail for f in refused.value.failures)
    assert "The run on 2026-12-09 is a hard session, which a niggle at 6 of 10" in details
    # A resolved niggle limits no build: the plan is Claude's, hard sessions and all.
    resolved = Setup(design_plan())
    resolved.niggles.rows.append(replace(ACHILLES_7, resolved_on=TODAY))
    resolved.build()
    built = resolved.plans.plans[-1]
    assert [*built.sessions, *built.lifts] == [*design_plan().sessions, *design_plan().lifts]
    # Every build reads the open niggles from today at the latest, so a backdated one never
    # rules a day before today. A build's days all come after today, so read them directly.
    backdated = replace(ACHILLES_7, starts_on=date(2026, 11, 20))
    resolved.niggles.rows[:] = [backdated, replace(ACHILLES_7, id=2, resolved_on=TODAY)]
    inputs = HardInputs(resolved.disruptions, lambda: TODAY, resolved.niggles)
    assert inputs.niggles() == (replace(backdated, starts_on=TODAY),)


def test_a_retry_sends_the_failures_and_only_the_valid_proposal_is_stored() -> None:
    setup = Setup(INVALID, SHAPE, design_plan())

    setup.build(replace(HALF, tune_ups=(RACE_B,)))

    first, second, third = setup.proposer.requests
    assert first.failures == ()
    assert second.previous == INVALID
    assert {f.guardrail for f in second.failures} == {Guardrail.LONG_RUN_SHARE}
    assert third.previous == INVALID
    assert third.failures == (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(SHAPE)),)
    assert setup.plans.plans[-1].weeks == design_plan().weeks
    # Code places the tune-up race in the stored plan, and the retry shows Claude only its own.
    assert setup.plans.plans[-1].sessions == (*design_plan().sessions, race(RACE_B))
    build = setup.manager.latest_build()
    assert build is not None
    assert build.state is BuildState.READY
    assert [t.number for t in build.tries] == [1, 2]
    assert setup.builds.calls[build.id] == 3


def test_after_3_failed_tries_nothing_changes() -> None:
    setup = Setup(INVALID, SHAPE, INVALID)
    old = list(setup.plans.plans)

    setup.build()

    assert setup.plans.plans == old
    build = setup.manager.latest_build()
    assert build is not None
    assert (build.state, build.plan_id, build.error) == (
        BuildState.FAILED,
        None,
        "No valid plan after 3 tries.",
    )
    shape = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(SHAPE)),)
    assert build.tries[1] == BuildTry(2, shape)
    assert [t.number for t in build.tries] == [1, 2, 3]
    assert all(t.failures for t in build.tries)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ClaudeNotLoggedInError(), NOT_LOGGED_IN),
        (ClaudeUnavailableError("The Claude CLI was not found."), "The Claude CLI was not found."),
    ],
)
def test_a_claude_error_ends_the_build_at_once(error: Exception, message: str) -> None:
    setup = Setup(error)
    old = list(setup.plans.plans)

    build_id = setup.build()

    assert len(setup.proposer.requests) == 1
    assert setup.builds.calls[build_id] == 1
    assert setup.plans.plans == old
    build = setup.builds.builds[build_id]
    assert (build.state, build.error, build.tries) == (BuildState.FAILED, message, ())


def test_an_unexpected_error_fails_the_build_and_a_new_one_can_start() -> None:
    setup = Setup(RuntimeError("database is locked"), design_plan())

    failed = setup.build()

    assert setup.builds.builds[failed].state is BuildState.FAILED
    assert setup.builds.builds[failed].error == UNEXPECTED
    assert setup.builds.builds[setup.build()].state is BuildState.READY


def test_one_build_at_a_time_and_a_restart_ends_it() -> None:
    setup = Setup()
    build = setup.manager.start(replace(HALF, name=" Spring Half "))
    assert (build.event, build.state, build.started_at) == (HALF, BuildState.RUNNING, NOW)
    assert setup.manager.latest_build() == build

    with pytest.raises(BuildInProgressError):
        setup.manager.start(HALF)
    setup.manager.abandon_running()

    assert setup.manager.latest_build() == replace(
        build, state=BuildState.FAILED, error=RESTARTED, finished_at=NOW
    )
    setup.manager.start(HALF)


@pytest.mark.parametrize("maintenance", [False, True])
@pytest.mark.parametrize(("result", "baseline"), [(False, True), (True, False)])
def test_a_build_needs_pace_zones_and_a_baseline(
    *, result: bool, baseline: bool, maintenance: bool
) -> None:
    setup = Setup(result=result, baseline=baseline)

    start = setup.build_maintenance if maintenance else lambda: setup.build(HALF)

    with pytest.raises(MissingPlanInputError):
        start()
    assert setup.builds.builds == {}
    assert setup.settings.maintenance_target is None


def test_a_maintenance_build_waits_for_approval_with_4_full_weeks() -> None:
    setup = Setup(maintenance_plan())

    build_id = setup.build_maintenance()

    [request] = setup.proposer.requests
    assert (request.event, request.starts_on, request.weeks) == (None, STARTS_ON, 4)
    assert (request.weekly_target_m, request.first_week, request.kept) == (TARGET_M, 1, None)
    assert (request.baseline, request.template) == (BASELINE, MAINTENANCE_TEMPLATE)
    build = setup.builds.builds[build_id]
    assert (build.kind, build.event, build.weekly_target_m) == (
        PlanKind.MAINTENANCE,
        None,
        TARGET_M,
    )
    assert (build.state, build.tries) == (BuildState.READY, ())
    pending = setup.plans.plans[-1]
    assert (pending.id, pending.kind, pending.state) == (
        build.plan_id,
        PlanKind.MAINTENANCE,
        PlanState.PENDING,
    )
    assert (pending.weekly_target_m, pending.weeks) == (TARGET_M, maintenance_plan().weeks)
    assert setup.settings.maintenance_target == TARGET_M


def test_a_maintenance_build_that_cannot_start_changes_nothing() -> None:
    setup = Setup()
    setup.settings.template = replace(
        MAINTENANCE_TEMPLATE, run_days=frozenset({Weekday.WEDNESDAY, Weekday.SUNDAY})
    )
    with pytest.raises(MissingPlanInputError, match="at least 3 run days"):
        setup.manager.start_maintenance(TARGET_M)
    setup.settings.template = MAINTENANCE_TEMPLATE
    with pytest.raises(InvalidTargetError):
        setup.manager.start_maintenance(7_999)
    running = setup.manager.start(HALF)

    with pytest.raises(BuildInProgressError):
        setup.manager.start_maintenance(TARGET_M)

    assert list(setup.builds.builds.values()) == [running]
    assert setup.settings.maintenance_target is None


@pytest.mark.parametrize(
    "event",
    [
        replace(HALF, name=" "),
        replace(HALF, name="x" * 61),
        replace(HALF, distance_m=4999),
        replace(HALF, distance_m=42_196),
        replace(HALF, goal_s=0),
        replace(HALF, run_on=date(2026, 12, 27)),
        replace(HALF, run_on=date(2027, 7, 5)),
    ],
)
def test_an_event_out_of_range_is_invalid(event: Event) -> None:
    setup = Setup()

    with pytest.raises(InvalidEventError):
        setup.manager.start(event)
    assert setup.builds.builds == {}


def test_no_plan_is_active_until_the_runner_approves_it() -> None:
    setup = Setup(design_plan())
    setup.plans.plans = []
    setup.build()
    pending = setup.manager.plans().pending
    assert pending is not None
    assert setup.manager.plans().active is None

    active = setup.manager.approve(pending.id)

    assert (active.state, active.approved_at) == (PlanState.ACTIVE, NOW)
    assert setup.manager.plans() == Plans(active, None)


def test_approval_checks_a_maintenance_plan_against_its_own_target_and_baseline() -> None:
    # Week 1 has an interval run, of 3.7 mi as its threshold run. The plan ramps from its own
    # baseline of 18 mi to 24 mi.
    volumes = [19.8, 21.8, 24, 24]
    plan = maintenance(with_run(maintenance_plan(volumes), day(1, 2), RunType.INTERVAL, 3.7125))
    setup = Setup()
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.settings.maintenance_target = 12 * MILE_M
    setup.today = STARTS_ON

    def store(base_plan_id: int | None) -> Plan:
        """Store the plan as if today had moved: a build stores only a plan that passes."""
        build = setup.builds.start_maintenance(TARGET_M, base_plan_id, NOW)
        stored = setup.plans.add_pending(build.id, plan, STARTS_ON, 18 * MILE_M, NOW)
        setup.builds.finish(build.id, BuildState.READY, NOW, plan_id=stored.id)
        return stored

    # A first plan keeps no week: week 1 counts though it has started.
    with pytest.raises(GuardrailsFailedError) as error:
        setup.manager.approve(store(None).id)
    assert {(f.guardrail, f.week) for f in error.value.failures} == {(Guardrail.LIGHT_QUALITY, 1)}
    # A base plan that is no longer active gives no weeks: week 1 counts.
    with pytest.raises(GuardrailsFailedError) as error:
        setup.manager.approve(store(2).id)
    assert {(f.guardrail, f.week) for f in error.value.failures} == {(Guardrail.LIGHT_QUALITY, 1)}
    # A rebuild on a base plan skips the weeks that have started.
    pending = store(1)

    active = setup.manager.approve(pending.id)

    # An approved maintenance plan replaces the active event plan.
    assert (active.id, active.kind, active.state) == (
        pending.id,
        PlanKind.MAINTENANCE,
        PlanState.ACTIVE,
    )
    assert setup.plans.plans[0].state is PlanState.REPLACED


def test_an_approved_plan_replaces_the_active_plan() -> None:
    setup = Setup()
    # Monday's lift of the pending plan goes to the gym, for a back squat.
    monday = setup.plans.plans[1].lifts[0]
    squat = (LiftExercise(ExerciseKey.BACK_SQUAT, 3, 8, 25), *monday.exercises[1:])
    gym = replace(monday, exercises=squat, profile=EquipmentProfile.GYM)
    setup.plans.plans[1] = replace(
        setup.plans.plans[1], lifts=(gym, *setup.plans.plans[1].lifts[1:])
    )

    setup.manager.approve(2)

    old, new = setup.plans.plans
    assert (old.state, new.state) == (PlanState.REPLACED, PlanState.ACTIVE)


@pytest.mark.parametrize(
    ("proposal", "baseline_mi", "guardrail"),
    [
        # Week 7 fails, and an event plan counts it after it has started.
        (INVALID, 24, Guardrail.LONG_RUN_SHARE),
        # Approval checks against the stored baseline: week 1 at 26 mi is 72% of 36 mi.
        (design_plan(), 36, Guardrail.START_VOLUME),
    ],
)
def test_a_plan_that_fails_the_guardrails_now_is_never_active(
    proposal: Proposal, baseline_mi: float, guardrail: Guardrail
) -> None:
    setup = Setup(INVALID)
    setup.plans.plans = [_plan(1, PlanState.ACTIVE)]
    setup.manager.start(HALF)
    # A build stores only a plan that passes, so store the failing one as if the limits changed.
    plan = setup.plans.add_pending(1, proposal, STARTS_ON, baseline_mi * MILE_M, NOW)
    setup.today = date(2027, 1, 30)

    with pytest.raises(GuardrailsFailedError) as error:
        setup.manager.approve(plan.id)

    assert {f.guardrail for f in error.value.failures} == {guardrail}
    assert setup.manager.plans() == Plans(_plan(1, PlanState.ACTIVE), plan)


def test_the_request_holds_only_approved_exercises_that_the_gear_allows() -> None:
    setup = Setup(design_plan(), design_plan(), design_plan())
    setup.settings.home_gym = HomeGym(frozenset({GearKey.DUMBBELLS}))
    setup.settings.approved = frozenset({ExerciseKey.GOBLET_SQUAT, ExerciseKey.KETTLEBELL_SWING})

    setup.build()

    request = setup.proposer.requests[0]
    assert [e.key for e in request.exercises] == [ExerciseKey.GOBLET_SQUAT]
    assert request.gear == ("Dumbbells",)
    build = setup.manager.latest_build()
    assert build is not None
    assert {f.guardrail for t in build.tries for f in t.failures} == {Guardrail.EXERCISES}


def test_approval_fails_when_the_runner_unapproved_an_exercise_since_the_build() -> None:
    setup = Setup()
    setup.settings.approved = allowed(GEAR) - {ExerciseKey.GOBLET_SQUAT}

    with pytest.raises(GuardrailsFailedError) as error:
        setup.manager.approve(2)

    assert {f.guardrail for f in error.value.failures} == {Guardrail.EXERCISES}
    assert setup.plans.plans[1].state is PlanState.PENDING


def test_approval_checks_the_detail_window_that_the_plan_stores() -> None:
    setup = Setup()
    setup.plans.plans[1] = replace(setup.plans.plans[1], detail_through=1)

    with pytest.raises(GuardrailsFailedError) as error:
        setup.manager.approve(2)

    assert {(f.guardrail, f.week) for f in error.value.failures} == {(Guardrail.DETAIL_WINDOW, 2)}


def test_a_rejected_plan_leaves_the_active_plan() -> None:
    setup = Setup()

    setup.manager.reject(2)

    assert setup.manager.plans() == Plans(_plan(1, PlanState.ACTIVE), None)
    assert setup.plans.plans[1].state is PlanState.REJECTED


@pytest.mark.parametrize(
    ("plan_id", "error"),
    [(1, PlanNotPendingError), (3, PlanNotFoundError)],
)
def test_only_a_pending_plan_can_be_approved_or_rejected(
    plan_id: int, error: type[Exception]
) -> None:
    setup = Setup()
    old = list(setup.plans.plans)

    with pytest.raises(error):
        setup.manager.approve(plan_id)
    with pytest.raises(error):
        setup.manager.reject(plan_id)
    assert setup.plans.plans == old


def _maintenance_plan(plan_id: int) -> Plan:
    """The active maintenance plan at 24 mi from Monday 2026-12-07, on a 20 mi baseline. Its first
    lift is marked by hand, and its second goes to the gym."""
    proposal = maintenance_plan()
    runs = tuple(replace(s, id=100 + i) for i, s in enumerate(proposal.sessions))
    first, second, *others = (replace(s, id=200 + i) for i, s in enumerate(proposal.lifts))
    lifts = (
        replace(first, state=SessionState.COMPLETED, mark=HandMark(40, NOW)),
        replace(second, profile=EquipmentProfile.GYM),
        *others,
    )
    return Plan(
        plan_id,
        PlanKind.MAINTENANCE,
        PlanState.ACTIVE,
        None,
        STARTS_ON,
        20 * MILE_M,
        proposal.weeks,
        runs,
        NOW,
        NOW,
        lifts,
        TARGET_M,
    )


def _from(proposal: Proposal, first_week: int) -> Proposal:
    """The weeks of the proposal from `first_week`, as Claude proposes them in a rebuild."""
    sessions = tuple(s for s in proposal.sessions if week_of(STARTS_ON, s.on) >= first_week)
    lifts = tuple(lift for lift in proposal.lifts if week_of(STARTS_ON, lift.on) >= first_week)
    weeks = maintenance_weeks(STARTS_ON, range(first_week, 5), sessions, lifts)
    return Proposal(weeks, sessions, lifts)


@pytest.mark.parametrize(
    ("today", "first_week"),
    [
        pytest.param(TODAY, 1, id="before week 1"),
        pytest.param(date(2026, 12, 14), 3, id="Monday of week 2"),
        pytest.param(date(2026, 12, 16), 3, id="Wednesday of week 2"),
        pytest.param(date(2026, 12, 20), 3, id="Sunday of week 2"),
        pytest.param(date(2026, 12, 21), 4, id="Monday of week 3"),
    ],
)
def test_a_new_target_rebuilds_the_weeks_that_have_not_started(
    today: date, first_week: int
) -> None:
    lower = maintenance_plan([20] * 4)
    # The first try has an interval run in week 4.
    broken = maintenance(with_run(lower, day(4, 2), RunType.INTERVAL, 3))
    setup = Setup(_from(broken, first_week), _from(lower, first_week))
    setup.settings.template = MAINTENANCE_TEMPLATE
    # A target change while another plan waited saved the new target. The plan is at 24 mi.
    setup.settings.maintenance_target = 20 * MILE_M
    base = _maintenance_plan(1)
    setup.plans.plans = [base]
    setup.today = today

    change = setup.manager.change_target(20 * MILE_M)

    assert (change.weekly_target_m, change.outcome) == (20 * MILE_M, RebuildOutcome.STARTED)
    assert change.build is not None
    assert (change.build.base_plan_id, change.build.weekly_target_m) == (1, 20 * MILE_M)
    assert change.build.reason is BuildReason.TARGET
    assert setup.settings.maintenance_target == 20 * MILE_M
    setup.manager.run(change.build.id)
    first, second = setup.proposer.requests
    assert (first.starts_on, first.first_week) == (STARTS_ON, first_week)
    assert first.baseline == replace(BASELINE, weekly_distance_m=20 * MILE_M)
    kept = (
        None
        if first_week == 1
        else Proposal(
            base.weeks[: first_week - 1],
            tuple(s for s in base.sessions if week_of(STARTS_ON, s.on) < first_week),
            tuple(lift for lift in base.lifts if week_of(STARTS_ON, lift.on) < first_week),
        )
    )
    assert first.kept == kept
    # The retry shows Claude its own weeks, not the kept ones.
    assert second.previous == _from(broken, first_week)
    assert {(f.guardrail, f.week) for f in second.failures} == {(Guardrail.LIGHT_QUALITY, 4)}
    active, pending = setup.plans.plans
    assert active == base
    assert (pending.state, pending.starts_on, pending.baseline_weekly_m) == (
        PlanState.PENDING,
        STARTS_ON,
        20 * MILE_M,
    )
    # The manager passes the weeks that have started on as they are, marks and profiles too. The
    # store adds them as new rows. The kept weeks are over the new target, and their failures do
    # not count.
    assert pending.weeks == (*base.weeks[: first_week - 1], *_from(lower, first_week).weeks)
    assert pending.sessions == (
        *(kept.sessions if kept else ()),
        *_from(lower, first_week).sessions,
    )
    assert pending.lifts == (*(kept.lifts if kept else ()), *_from(lower, first_week).lifts)
    # Week 1 links after the build: a run well short, and a strength activity on the marked lift.
    run, lift = base.sessions[0], base.lifts[0]
    links = [replace(run, state=SessionState.PARTIAL, activity=a_run(1, 30), manual_link=True)]
    setup.plans.save_links(1, links, [replace(lift, activity=a_strength(2, lift.on, 40))])
    setup.manager.approve(pending.id)
    replaced, active = setup.plans.plans
    assert [replaced.state, active.state] == [PlanState.REPLACED, PlanState.ACTIVE]
    if first_week > 1:
        # The kept weeks hold the links, states and marks, under new ids.
        assert active.sessions[0] == replace(replaced.sessions[0], id=active.sessions[0].id)
        assert active.sessions[0].manual_link
        assert active.lifts[0] == replace(replaced.lifts[0], id=active.lifts[0].id)
        assert (active.sessions[0].id, active.lifts[0].id) != (run.id, lift.id)
        assert active.lifts[0].activity is not None
        assert active.lifts[0].mark is not None


@pytest.mark.parametrize("today", [date(2026, 12, 28), date(2027, 1, 3)])
def test_with_all_4_weeks_started_a_new_target_builds_a_new_plan_from_next_monday(
    today: date,
) -> None:
    later = maintenance_plan([20] * 4)
    sessions = tuple(replace(s, on=s.on + timedelta(weeks=4)) for s in later.sessions)
    lifts = tuple(replace(lift, on=lift.on + timedelta(weeks=4)) for lift in later.lifts)
    weeks = maintenance_weeks(date(2027, 1, 4), range(1, 5), sessions, lifts)
    setup = Setup(Proposal(weeks, sessions, lifts))
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.plans.plans = [_maintenance_plan(1)]
    setup.today = today

    change = setup.manager.change_target(20 * MILE_M)

    assert change.build is not None
    setup.manager.run(change.build.id)
    [request] = setup.proposer.requests
    assert (request.starts_on, request.first_week, request.kept) == (date(2027, 1, 4), 1, None)
    assert request.baseline == BASELINE
    # Approved once the new plan has started, it keeps no week of the old plan.
    pending = setup.plans.pending()
    assert pending is not None
    setup.today = date(2027, 1, 6)
    active = setup.manager.approve(pending.id)
    assert (active.weeks, active.sessions, active.lifts) == (weeks, sessions, lifts)


@pytest.mark.parametrize(
    ("target_m", "plans", "outcome"),
    [
        (TARGET_M, [_maintenance_plan(1)], RebuildOutcome.UNCHANGED),
        (
            20 * MILE_M,
            [replace(_maintenance_plan(1), weekly_target_m=20 * MILE_M)],
            RebuildOutcome.UNCHANGED,
        ),
        (
            20 * MILE_M,
            [replace(_maintenance_plan(1), state=PlanState.PENDING)],
            RebuildOutcome.PLAN_PENDING,
        ),
        (20 * MILE_M, [], RebuildOutcome.NO_MAINTENANCE_PLAN),
        (20 * MILE_M, [_plan(1, PlanState.ACTIVE)], RebuildOutcome.NO_MAINTENANCE_PLAN),
        (
            20 * MILE_M,
            [_maintenance_plan(1), _plan(2, PlanState.PENDING)],
            RebuildOutcome.PLAN_PENDING,
        ),
        (20 * MILE_M, [_maintenance_plan(1)], RebuildOutcome.BUILD_RUNNING),
    ],
)
def test_a_target_change_with_no_rebuild_saves_the_target(
    target_m: float, plans: list[Plan], outcome: RebuildOutcome
) -> None:
    setup = Setup()
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.settings.maintenance_target = TARGET_M
    setup.plans.plans = list(plans)
    if outcome is RebuildOutcome.BUILD_RUNNING:
        setup.manager.start(HALF)
    builds = dict(setup.builds.builds)

    change = setup.manager.change_target(target_m)

    assert (change.weekly_target_m, change.outcome, change.build) == (target_m, outcome, None)
    assert setup.settings.maintenance_target == target_m
    assert (setup.builds.builds, setup.plans.plans) == (builds, plans)
    assert setup.proposer.requests == []
    with pytest.raises(InvalidTargetError):
        setup.manager.change_target(7_999)
    assert setup.manager.maintenance_target() == target_m


def test_approval_takes_the_weeks_that_have_started_from_the_active_plan() -> None:
    """A rebuild on Sunday of week 2, approved on Wednesday of week 3 after a lift of week 2 was
    marked: weeks 1 to 3 are those of the active plan at approval, and week 4 is rebuilt."""
    lower = maintenance_plan([20] * 4)
    setup = Setup(_from(lower, 3))
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.settings.maintenance_target = TARGET_M
    setup.plans.plans = [_maintenance_plan(1)]
    setup.today = date(2026, 12, 20)
    change = setup.manager.change_target(20 * MILE_M)
    assert change.build is not None
    setup.manager.run(change.build.id)
    pending = setup.plans.pending()
    assert pending is not None
    lift = next(lift for lift in setup.plans.plans[0].lifts if week_of(STARTS_ON, lift.on) == 2)
    marked = setup.plans.save_lift(
        replace(lift, state=SessionState.COMPLETED, mark=HandMark(30, NOW))
    )
    setup.today = date(2026, 12, 23)

    active = setup.manager.approve(pending.id)

    base = setup.plans.plans[0]

    def by_week(plan: Plan, *, before: bool) -> tuple[object, ...]:
        """The weeks before week 4 or from it. The sessions and lifts get new ids."""

        def keep(on: date) -> bool:
            return (week_of(STARTS_ON, on) < 4) == before

        return (
            tuple(w for w in plan.weeks if (w.number < 4) == before),
            tuple(replace(s, id=None) for s in plan.sessions if keep(s.on)),
            tuple(replace(lift, id=None) for lift in plan.lifts if keep(lift.on)),
        )

    assert by_week(active, before=True) == by_week(base, before=True)
    assert by_week(active, before=False) == by_week(pending, before=False)
    assert marked.mark in [lift.mark for lift in active.lifts]


def test_an_event_rebuild_keeps_the_weeks_that_have_started() -> None:
    """On Wednesday of week 2, a rebuild of the active event plan with a tune-up race in week 12:
    weeks 1 and 2 stay, and Claude proposes the skeleton from week 3."""
    setup = Setup(Proposal(design_plan().weeks[2:], (), ()))
    setup.manager.reject(2)
    active = replace(setup.plans.plans[0], baseline_weekly_m=20 * MILE_M, detail_through=2)
    base = setup.plans.plans[0] = active
    setup.today = day(2, 2)
    event = replace(HALF, tune_ups=(RACE_B,))
    gone = setup.builds.start(event, NOW, base_plan_id=99).id
    setup.manager.run(gone)

    setup.manager.run(setup.builds.start(event, NOW, base_plan_id=base.id).id)
    # A link made after the build stays: approval takes the started weeks as they are now.
    short = replace(
        base.sessions[0], state=SessionState.PARTIAL, activity=a_run(1, 30), manual_link=True
    )
    linked = setup.plans.plans[0] = replace(base, sessions=(short, *base.sessions[1:]))

    assert setup.builds.builds[gone].error == "The event plan to rebuild is gone."
    [request] = setup.proposer.requests
    assert (request.event, request.starts_on, request.weeks) == (event, STARTS_ON, 16)
    assert request.baseline == replace(BASELINE, weekly_distance_m=20 * MILE_M)
    assert (request.first_week, request.detail_through) == (3, 2)
    assert request.kept == Proposal(design_plan().weeks[:2], base.sessions, base.lifts)
    pending = setup.plans.pending()
    assert pending is not None
    assert (pending.starts_on, pending.baseline_weekly_m) == (STARTS_ON, 20 * MILE_M)
    assert pending.detail_through == 2
    assert pending.weeks == design_plan().weeks
    assert pending.sessions == (*base.sessions, race(RACE_B))
    assert pending.lifts == base.lifts
    # Approved on Monday of week 12, week 12 would come from the active plan, with no race B.
    setup.today = day(12, 0)
    with pytest.raises(MissingPlanInputError, match="out of date"):
        setup.manager.approve(pending.id)
    setup.today = day(2, 2)
    active = setup.manager.approve(pending.id)
    assert (active.id, active.state) == (pending.id, PlanState.ACTIVE)
    assert [replace(s, id=None) for s in active.sessions] == [*linked.sessions, race(RACE_B)]
    assert active.sessions[0].activity is not None
    assert active.sessions[0].manual_link


def test_a_rebuild_while_sick_approved_after_well_again_eases_its_ramp_days_once() -> None:
    """Sick from Monday of week 1, the rebuild runs on Wednesday; well again the same day eases
    the active plan, and the approve keeps week 1 from it and eases week 2's ramp days."""
    plan = design_plan()
    open_weeks = Proposal(
        plan.weeks[1:],
        tuple(s for s in plan.sessions if s.on >= day(2, 0)),
        tuple(s for s in plan.lifts if s.on >= day(2, 0)),
    )
    setup = Setup(open_weeks)
    setup.manager.reject(2)
    setup.today = day(1, 2)
    setup.disruptions.rows[2] = Disruption(day(1, 0), None, DisruptionMode.SICK, 2)
    build_id = setup.builds.start(HALF, NOW, base_plan_id=1).id
    setup.manager.run(build_id)
    pending = setup.plans.plans[-1]
    ended = Disruption(day(1, 0), day(1, 2), DisruptionMode.SICK, 2)
    setup.disruptions.rows[2] = ended
    active = setup.plans.plans[0]
    ramp = ramp_changes(active, ended, (), DistanceUnit.MILES, day(1, 2))
    after = {c.before: c.after for c in ramp.changes if isinstance(c.after, RunSession)}
    setup.plans.plans[0] = replace(active, sessions=tuple(after.get(s, s) for s in active.sessions))
    eased = setup.plans.plans[0]

    approved = setup.manager.approve(pending.id)

    def week(plan: Plan, number: int) -> list[RunSession]:
        return [
            replace(s, id=None)
            for s in plan.sessions
            if day(number, 0) <= s.on < day(number + 1, 0)
        ]

    assert week(approved, 1) == week(eased, 1)
    ramp_days = [s for s in week(approved, 2) if s.on <= day(2, 2)]
    assert ramp_days
    assert not [s for s in ramp_days if s.run_type in HARD_RUNS]
    # Eased once: each run of the ramp days is at most 70% of the rebuild's own.
    own = {s.on: s.distance_m for s in pending.sessions}
    assert all(s.distance_m <= 0.7 * own[s.on] + 1 for s in ramp_days)


def test_an_event_rebuild_asks_for_the_open_weeks_of_the_plan_s_detail_window() -> None:
    """The window of the active plan ends at week 4. On Wednesday of week 2, a rebuild needs
    sessions in weeks 3 and 4: a skeleton alone fails."""
    skeleton = Proposal(design_plan().weeks[2:], (), ())
    setup = Setup(skeleton, skeleton, skeleton)
    setup.manager.reject(2)
    base = setup.plans.plans[0] = replace(setup.plans.plans[0], detail_through=4)
    setup.today = day(2, 2)

    build_id = setup.builds.start(HALF, NOW, base_plan_id=base.id).id
    setup.manager.run(build_id)

    assert [r.detail_through for r in setup.proposer.requests] == [4, 4, 4]
    build = setup.builds.builds[build_id]
    assert build.state is BuildState.FAILED
    windows = {f.week for f in build.tries[0].failures if f.guardrail is Guardrail.DETAIL_WINDOW}
    assert windows == {3, 4}


def test_an_event_moved_before_the_end_of_the_detail_window_caps_the_window() -> None:
    """The window of the active plan ends at its event, in week 16. The event moves a week
    earlier, so the rebuild has 15 weeks and its window ends at week 15."""
    skeleton = Proposal(design_plan().weeks[2:15], (), ())
    setup = Setup(skeleton, skeleton, skeleton)
    setup.manager.reject(2)
    base = setup.plans.plans[0] = replace(setup.plans.plans[0], detail_through=16)
    setup.today = day(2, 2)
    earlier = replace(HALF, run_on=HALF.run_on - timedelta(days=7))

    setup.manager.run(setup.builds.start(earlier, NOW, base_plan_id=base.id).id)

    assert (setup.proposer.requests[0].weeks, setup.proposer.requests[0].detail_through) == (15, 15)


RACE_A2 = TuneUpRace("Spring 10K", 10_000, day(6, 5))


def _races(plan: Plan) -> list[tuple[date, float, str]]:
    return [
        (s.on, s.distance_m, s.description) for s in plan.sessions if s.run_type is RunType.RACE
    ]


def _event_plan_setup(*answers: Proposal | Exception) -> Setup:
    """The design plan is active, with a baseline of 24 mi, and nothing waits."""
    setup = Setup(*answers)
    setup.manager.reject(2)
    setup.plans.plans[0] = replace(setup.plans.plans[0], baseline_weekly_m=24 * MILE_M)
    return setup


def _rest(base: Plan, first_day: date) -> Proposal:
    """The base plan's own weeks and sessions from the first day of a replan, as its answer."""
    return split_on(base, first_day)[1]


def test_a_new_weekly_template_replans_the_event_plan_from_today() -> None:
    # A plan type with no base weeks, and the peak and taper weeks of the design plan.
    higdon = PlanType.HIGDON_MARATHON_INTERMEDIATE_1
    plan = _plan(1, PlanState.ACTIVE)
    weeks = tuple(replace(w, phase=Phase.BUILD) if w.phase is Phase.BASE else w for w in plan.weeks)
    setup = _event_plan_setup(_rest(replace(plan, weeks=weeks), day(1, 3)))
    setup.plans.plans[0] = replace(setup.plans.plans[0], weeks=weeks, plan_type=higdon)
    base = setup.plans.active()
    assert base is not None
    setup.today = day(1, 3)
    longer = replace(TEMPLATE, max_session_min=90)

    assert setup.manager.change_template(TEMPLATE).outcome is RebuildOutcome.UNCHANGED
    change = setup.manager.change_template(longer)

    assert (change.template, change.outcome) == (longer, RebuildOutcome.STARTED)
    assert setup.settings.template == longer
    assert change.build is not None
    assert (change.build.reason, change.build.replan_from) == (BuildReason.TEMPLATE, day(1, 3))
    # The replan follows the plan type of the active plan, with its limits.
    assert change.build.plan_type is higdon
    setup.manager.run(change.build.id)
    [request] = setup.proposer.requests
    assert (request.first_week, request.first_day, request.template) == (1, day(1, 3), longer)
    assert (request.plan_type, request.limits) == (higdon, plan_limits(higdon))
    assert request.kept is not None
    assert {s.on for s in request.kept.sessions} == {day(1, 1), day(1, 2)}
    assert setup.manager.change_template(TEMPLATE).outcome is RebuildOutcome.PLAN_PENDING
    setup.manager.change_template(longer)
    pending = setup.plans.pending()
    assert pending is not None
    # Thursday's run is done by the time of approval: it stays, and the replan gives Friday on.
    sessions = tuple(
        replace(s, activity=a_run(1, 30)) if s.on == day(1, 3) else s for s in base.sessions
    )
    setup.plans.plans[0] = replace(base, sessions=sessions)
    active = setup.manager.approve(pending.id)
    assert (active.state, active.plan_type) == (PlanState.ACTIVE, higdon)
    assert next(s for s in active.sessions if s.on == day(1, 3)).activity is not None
    assert len(active.sessions) == len(base.sessions)


def test_a_plan_change_replans_with_its_plan_type_and_saves_the_long_run_limits() -> None:
    higdon = PlanType.HIGDON_HALF_INTERMEDIATE_1
    plan = _plan(1, PlanState.ACTIVE)
    setup = _event_plan_setup(_rest(plan, day(1, 3)))
    setup.today = day(1, 3)
    change = PlanChange(higdon, 0.4, 14 * MILE_M)

    # A plan type of another distance or a long run limit out of its limits saves nothing.
    marathon = replace(change, plan_type=PlanType.HIGDON_MARATHON_INTERMEDIATE_1)
    with pytest.raises(InvalidEventError, match="another distance"):
        setup.manager.change_plan(marathon)
    with pytest.raises(InvalidWeeklyTemplateError, match="longest long run"):
        setup.manager.change_plan(replace(change, long_run_max_m=MILE_M))
    assert (setup.settings.template, setup.builds.latest()) == (TEMPLATE, None)
    build = setup.manager.change_plan(change)

    assert (build.reason, build.replan_from) == (BuildReason.PLAN_CHANGE, day(1, 3))
    assert build.plan_type is higdon
    saved = replace(TEMPLATE, long_run_share_max=0.4, long_run_max_m=14 * MILE_M)
    assert setup.settings.template == saved
    setup.manager.run(build.id)
    request = setup.proposer.requests[0]
    assert (request.plan_type, request.limits, request.template) == (
        higdon,
        plan_limits(higdon),
        saved,
    )
    # Again, the replan takes the plan type of the change, not the active plan's.
    assert setup.plans.pending() is None
    again = setup.manager.replan()
    assert (again.reason, again.plan_type) == (BuildReason.PLAN_CHANGE, higdon)


def test_a_plan_change_keeps_the_taper_of_its_plan_type_in_weeks_that_have_not_started() -> None:
    setup = _event_plan_setup()
    # The event is on Sunday of week 16: its week is the only one that has not started.
    setup.today = day(16, 0)
    hansons = PlanChange(PlanType.HANSONS_HALF_BEGINNER, None, None)

    with pytest.raises(InvalidEventError, match="taper of Hansons"):
        setup.manager.change_plan(hansons)
    # A plan type with a 1-week taper fits.
    novice = replace(hansons, plan_type=PlanType.HIGDON_HALF_NOVICE_1)
    assert setup.manager.change_plan(novice).plan_type is PlanType.HIGDON_HALF_NOVICE_1
    with pytest.raises(BuildInProgressError):
        setup.manager.change_plan(novice)


def test_a_maintenance_plan_change_has_no_plan_type() -> None:
    setup = Setup()
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.plans.plans = [_maintenance_plan(1)]
    setup.today = day(2, 2)

    with pytest.raises(InvalidEventError, match="maintenance plan has no plan type"):
        setup.manager.change_plan(PlanChange(PlanType.HIGDON_HALF_NOVICE_1, None, None))
    build = setup.manager.change_plan(PlanChange(None, 0.45, None))
    assert (build.kind, build.reason) == (PlanKind.MAINTENANCE, BuildReason.PLAN_CHANGE)
    assert setup.settings.template.long_run_share_max == 0.45


def test_a_replan_is_out_of_date_once_another_plan_is_active() -> None:
    setup = _event_plan_setup(_rest(_plan(1, PlanState.ACTIVE), day(1, 3)))
    base = setup.plans.active()
    assert base is not None
    setup.today = day(1, 3)
    change = setup.manager.change_template(replace(TEMPLATE, max_session_min=90))
    assert change.build is not None
    setup.manager.run(change.build.id)
    pending = setup.plans.pending()
    assert pending is not None
    setup.plans.plans[0] = replace(base, id=99)

    with pytest.raises(MissingPlanInputError, match="out of date"):
        setup.manager.approve(pending.id)


def test_a_replan_that_fails_once_days_passed_since_its_build_is_out_of_date() -> None:
    setup = _event_plan_setup(_rest(_plan(1, PlanState.ACTIVE), day(1, 3)))
    setup.today = day(1, 3)
    change = setup.manager.change_template(replace(TEMPLATE, max_session_min=90))
    assert change.build is not None
    setup.manager.run(change.build.id)
    pending = setup.plans.pending()
    base = setup.plans.active()
    assert pending is not None
    assert base is not None
    # By Friday the runner made Thursday a threshold run, and the replan has one on Friday.
    hard = {day(1, 1): RunType.EASY, day(1, 3): RunType.THRESHOLD}
    setup.plans.plans[0] = replace(
        base,
        sessions=tuple(replace(s, run_type=hard.get(s.on, s.run_type)) for s in base.sessions),
    )
    friday = RunSession(day(1, 4), RunType.THRESHOLD, 8000, PaceZoneName.THRESHOLD)
    index = setup.plans.plans.index(pending)
    setup.plans.plans[index] = replace(
        pending, sessions=tuple(sorted((*pending.sessions, friday), key=lambda s: s.on))
    )
    setup.today = day(1, 4)

    with pytest.raises(MissingPlanInputError, match="days passed since it was built"):
        setup.manager.approve(pending.id)


EARLY_RACE = TuneUpRace("Winter 5K", 5000, day(3, 4))
"""A tune-up race on Friday of week 3."""


def test_a_replan_keeps_a_tune_up_race_before_its_first_day_and_places_the_later_one() -> None:
    event = replace(HALF, tune_ups=(EARLY_RACE, RACE_A2))
    raced = with_tune_ups(design_plan(), event, STARTS_ON, 1)
    base = replace(_plan(1, PlanState.ACTIVE), event=event, sessions=raced.sessions)
    answer = split_on(_plan(1, PlanState.ACTIVE), day(3, 5))[1]
    setup = _event_plan_setup(answer)
    setup.plans.plans[0] = replace(base, baseline_weekly_m=24 * MILE_M)
    setup.today = day(3, 5)

    change = setup.manager.change_template(replace(TEMPLATE, max_session_min=90))
    assert change.build is not None
    setup.manager.run(change.build.id)
    pending = setup.plans.pending()
    assert pending is not None
    active = setup.manager.approve(pending.id)

    assert [(on, name) for on, _, name in _races(active)] == [
        (EARLY_RACE.run_on, "Winter 5K"),
        (RACE_A2.run_on, "Spring 10K"),
    ]


def test_a_replan_in_the_event_week_runs_to_the_event_and_none_starts_after_the_event() -> None:
    weeks = week_of(STARTS_ON, HALF.run_on)
    setup = _event_plan_setup(_rest(_plan(1, PlanState.ACTIVE), day(weeks, 2)))
    setup.today = day(weeks, 2)

    change = setup.manager.change_template(replace(TEMPLATE, max_session_min=90))

    assert change.build is not None
    setup.manager.run(change.build.id)
    [request] = setup.proposer.requests
    assert (request.first_week, request.first_day) == (weeks, day(weeks, 2))
    pending = setup.plans.pending()
    assert pending is not None
    setup.manager.reject(pending.id)
    # The day after the event, before the recovery block starts, nothing is left to replan.
    setup.today = HALF.run_on + timedelta(days=1)
    after = setup.manager.change_template(TEMPLATE)
    assert after == TemplateChange(TEMPLATE, RebuildOutcome.NO_PLAN)
    assert setup.settings.template == TEMPLATE


def test_a_new_weekly_template_replans_the_maintenance_plan_and_needs_3_run_days() -> None:
    base = _maintenance_plan(1)
    setup = Setup(_rest(base, day(2, 2)))
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.plans.plans = [base]
    setup.today = day(2, 2)
    two_days = replace(MAINTENANCE_TEMPLATE, run_days=frozenset({Weekday.TUESDAY, Weekday.SUNDAY}))

    with pytest.raises(InvalidWeeklyTemplateError, match="at least 3 run days"):
        setup.manager.change_template(two_days)
    assert setup.settings.template == MAINTENANCE_TEMPLATE
    change = setup.manager.change_template(replace(MAINTENANCE_TEMPLATE, max_session_min=90))
    assert change.build is not None
    assert (change.build.kind, change.build.replan_from) == (PlanKind.MAINTENANCE, day(2, 2))
    setup.manager.run(change.build.id)
    pending = setup.plans.pending()
    assert pending is not None
    assert pending.weeks == base.weeks
    assert setup.manager.approve(pending.id).weeks == base.weeks


def test_a_new_weekly_template_with_no_plan_to_replan_only_saves() -> None:
    setup = Setup()
    setup.plans.plans = []
    longer = replace(TEMPLATE, max_session_min=90)

    assert setup.manager.change_template(longer) == TemplateChange(longer, RebuildOutcome.NO_PLAN)
    assert setup.settings.template == longer


def test_a_change_to_the_tune_up_races_rebuilds_the_event_plan() -> None:
    setup = _event_plan_setup(design_plan(), design_plan(), design_plan())

    def change(*races: TuneUpRace) -> Plan:
        active = setup.plans.active()
        assert active is not None
        build = setup.manager.change_tune_ups(races)
        assert (build.base_plan_id, build.reason) == (active.id, BuildReason.TUNE_UPS)
        setup.manager.run(build.id)
        pending = setup.plans.pending()
        assert pending is not None
        return setup.manager.approve(pending.id)

    # The race is a fixed session on its date.
    first = change(replace(RACE_B, name=" Winter Half "))
    assert first.event == replace(HALF, tune_ups=(RACE_B,))
    assert _races(first) == [(RACE_B.run_on, RACE_B.distance_m, "Winter Half")]
    # A second change keeps the race, and the races are in date order.
    second = change(RACE_B, RACE_A2)
    assert second.event is not None
    assert second.event.tune_ups == (RACE_A2, RACE_B)
    assert _races(second) == [
        (RACE_A2.run_on, 10_000, "Spring 10K"),
        (RACE_B.run_on, RACE_B.distance_m, "Winter Half"),
    ]
    # The runner removes a race.
    third = change(RACE_A2)
    assert _races(third) == [(RACE_A2.run_on, 10_000, "Spring 10K")]
    assert [r.event for r in setup.proposer.requests] == [first.event, second.event, third.event]


RACE_WEEK_2 = TuneUpRace("Parkrun", 5000, day(2, 5))
"""A race in week 2, which has started on Wednesday of week 2."""


@pytest.mark.parametrize(
    ("plans", "races", "error"),
    [
        pytest.param("none", [RACE_B], MissingPlanInputError, id="no plan"),
        pytest.param("maintenance", [RACE_B], MissingPlanInputError, id="maintenance"),
        pytest.param("pending", [RACE_B], PlanPendingError, id="pending"),
        pytest.param("running", [RACE_B], BuildInProgressError, id="running build"),
        pytest.param("event", [replace(RACE_B, name=" ")], InvalidEventError, id="no name"),
        pytest.param("event", [replace(RACE_B, distance_m=4000)], InvalidEventError, id="4 km"),
        pytest.param(
            "event", [RACE_B, replace(RACE_B, name="Other")], InvalidEventError, id="same day"
        ),
        pytest.param("event", [RACE_WEEK_2], InvalidEventError, id="added in a started week"),
        pytest.param("kept", [], InvalidEventError, id="removed in a started week"),
        pytest.param("kept", [RACE_WEEK_2], InvalidEventError, id="unchanged"),
        pytest.param("event", [], InvalidEventError, id="still no race"),
        pytest.param(
            "event", [replace(RACE_B, run_on=day(16, 5))], InvalidEventError, id="event week"
        ),
        pytest.param("kept", [RACE_WEEK_2, RACE_B], None, id="kept race stays"),
    ],
)
def test_a_change_to_the_tune_up_races_needs_an_event_plan_and_open_weeks(
    plans: str, races: list[TuneUpRace], error: type[Exception] | None
) -> None:
    """On Wednesday of week 2, with the design plan active."""
    setup = Setup() if plans == "pending" else _event_plan_setup()
    setup.today = day(2, 2)
    active = setup.plans.plans[0]
    if plans == "none":
        setup.plans.plans = []
    elif plans == "maintenance":
        setup.plans.plans = [_maintenance_plan(1)]
    elif plans == "running":
        setup.builds.start(HALF, NOW)
    elif plans == "kept":
        assert active.event is not None
        setup.plans.plans[0] = replace(active, event=replace(active.event, tune_ups=(RACE_WEEK_2,)))
    builds = dict(setup.builds.builds)

    if error is not None:
        with pytest.raises(error):
            setup.manager.change_tune_ups(races)
        assert setup.builds.builds == builds
    else:
        build = setup.manager.change_tune_ups(races)
        assert build.event is not None
        assert build.event.tune_ups == (RACE_WEEK_2, RACE_B)


def _with_race_b(setup: Setup) -> Plan:
    """The active design plan with the tune-up race B, and ids."""
    active = setup.plans.plans[0]
    runs = (*active.sessions, race(RACE_B))
    setup.plans.plans[0] = replace(
        active,
        event=replace(HALF, tune_ups=(RACE_B,)),
        sessions=tuple(replace(s, id=100 + i) for i, s in enumerate(runs)),
        lifts=tuple(replace(lift, id=200 + i) for i, lift in enumerate(active.lifts)),
    )
    return setup.plans.plans[0]


def test_a_change_to_the_goal_rebuilds_the_event_plan() -> None:
    """On Wednesday of week 2, the goal moves from 1:45:00 to 1:42:00. Claude proposes the
    skeleton from week 3, and weeks 1 and 2 stay."""
    later = Proposal(design_plan().weeks[2:], (), ())
    setup = _event_plan_setup(later, later)
    setup.today = day(2, 2)
    old = _with_race_b(setup)
    edited = replace(HALF, name=" Spring Half ", goal_s=6120)
    expected = replace(HALF, goal_s=6120, tune_ups=(RACE_B,))

    rejected = setup.manager.change_event(edited)
    setup.manager.run(rejected.id)

    assert (rejected.event, rejected.base_plan_id) == (expected, old.id)
    [request] = setup.proposer.requests
    assert (request.event, request.weeks, request.first_week) == (expected, 16, 3)
    assert request.kept == Proposal(design_plan().weeks[:2], old.sessions[:-1], old.lifts)
    pending = setup.plans.pending()
    assert pending is not None
    assert pending.event == expected
    # The event plan and its goal stay active until approval, and after a reject.
    assert setup.manager.plans() == Plans(old, pending)
    setup.manager.reject(pending.id)
    assert setup.manager.plans() == Plans(old, None)
    setup.manager.run(setup.manager.change_event(edited).id)
    pending = setup.plans.pending()
    assert pending is not None
    # Week 1 links after the build: a run well short, and a strength activity on a marked lift.
    run, lift = old.sessions[0], old.lifts[0]
    setup.plans.save_links(
        old.id,
        [replace(run, state=SessionState.PARTIAL, activity=a_run(1, 30), manual_link=True)],
        [replace(lift, activity=a_strength(2, lift.on, 40))],
    )
    marked = setup.plans.save_lift(
        replace(setup.plans.plans[0].lifts[0], state=SessionState.COMPLETED, mark=HandMark(40, NOW))
    )

    active = setup.manager.approve(pending.id)

    assert active.event == expected
    linked = setup.plans.plans[0]
    assert linked.state is PlanState.REPLACED
    assert active.sessions[0] == replace(linked.sessions[0], id=active.sessions[0].id)
    assert (active.sessions[0].activity, active.sessions[0].manual_link) == (a_run(1, 30), True)
    assert active.lifts[0] == replace(marked, id=active.lifts[0].id)
    assert active.lifts[0].activity is not None
    assert _races(active) == [(RACE_B.run_on, RACE_B.distance_m, RACE_B.name)]


@pytest.mark.parametrize(
    ("run_on", "distance_m", "weeks"),
    [
        pytest.param(day(13, 6), HALF.distance_m, 13, id="earlier"),
        pytest.param(day(20, 6), HALF.distance_m, 20, id="later"),
        pytest.param(HALF.run_on, 10_000, 16, id="10K"),
    ],
)
def test_a_new_date_or_distance_asks_for_the_new_plan_length(
    run_on: date, distance_m: float, weeks: int
) -> None:
    setup = _event_plan_setup(SHAPE, SHAPE, SHAPE)
    setup.today = day(2, 2)
    old = _with_race_b(setup)
    edited = replace(HALF, run_on=run_on, distance_m=distance_m)

    setup.manager.run(setup.manager.change_event(edited).id)

    request = setup.proposer.requests[0]
    assert request.event == replace(edited, tune_ups=(RACE_B,))
    assert (request.starts_on, request.weeks, request.first_week) == (STARTS_ON, weeks, 3)
    assert request.kept == Proposal(design_plan().weeks[:2], old.sessions[:-1], old.lifts)


@pytest.mark.parametrize(
    ("plans", "today", "event", "error"),
    [
        pytest.param("none", day(2, 2), replace(HALF, goal_s=6120), MissingPlanInputError),
        pytest.param("maintenance", day(2, 2), replace(HALF, goal_s=6120), MissingPlanInputError),
        pytest.param("pending", day(2, 2), replace(HALF, goal_s=6120), PlanPendingError),
        pytest.param("running", day(2, 2), replace(HALF, goal_s=6120), BuildInProgressError),
        pytest.param("event", day(2, 2), replace(HALF, name=" Spring Half "), InvalidEventError),
        pytest.param("event", day(2, 2), replace(HALF, goal_s=0), InvalidEventError),
        pytest.param("event", day(2, 2), replace(HALF, distance_m=4000), InvalidEventError),
        pytest.param("event", day(2, 2), replace(HALF, run_on=day(31, 6)), InvalidEventError),
        # The taper of 3 weeks would start in week 2, which has started.
        pytest.param("event", day(2, 2), replace(HALF, run_on=day(4, 6)), InvalidEventError),
        pytest.param("event", day(2, 2), replace(HALF, run_on=day(5, 6)), None, id="earliest"),
        # The tune-up race B on Friday of week 12 is in the new event week.
        pytest.param("races", day(2, 2), replace(HALF, run_on=day(12, 6)), InvalidEventError),
        # A 10K tapers for 2 weeks, so its taper is open.
        pytest.param("event", day(2, 2), replace(HALF, distance_m=10_000, run_on=day(4, 6)), None),
        pytest.param("races", day(14, 0), replace(HALF, goal_s=6120), None, id="in the taper"),
        pytest.param("event", day(16, 0), replace(HALF, goal_s=6120), InvalidEventError),
    ],
)
def test_a_change_to_the_event_needs_an_event_plan_and_open_weeks(
    plans: str, today: date, event: Event, error: type[Exception] | None
) -> None:
    """With the design plan active, with the tune-up race B for `races`."""
    setup = Setup() if plans == "pending" else _event_plan_setup()
    setup.today = today
    races = (RACE_B,) if plans == "races" else ()
    if races:
        _with_race_b(setup)
    if plans == "none":
        setup.plans.plans = []
    elif plans == "maintenance":
        setup.plans.plans = [_maintenance_plan(1)]
    elif plans == "running":
        setup.builds.start(HALF, NOW)
    builds = dict(setup.builds.builds)

    if error is not None:
        with pytest.raises(error):
            setup.manager.change_event(event)
        assert setup.builds.builds == builds
    else:
        build = setup.manager.change_event(event)
        assert build.event == replace(event, tune_ups=races)


@pytest.mark.parametrize(
    ("edited", "weeks", "built_on", "approved_on", "error"),
    [
        # The taper of the event in week 5 starts in week 3.
        pytest.param(
            replace(HALF, run_on=day(5, 6)),
            5,
            day(2, 6),
            day(3, 0),
            "taper starts in a week that has started",
            id="moved",
        ),
        pytest.param(replace(HALF, goal_s=6120), 16, day(14, 0), day(14, 1), None, id="goal"),
    ],
)
def test_an_edited_event_whose_taper_has_started_since_the_build_is_out_of_date(
    edited: Event, weeks: int, built_on: date, approved_on: date, error: str | None
) -> None:
    """A new date or distance whose taper starts in a week that started after the build is out
    of date. A new goal keeps the taper, so it is approved in the taper."""
    setup = _event_plan_setup()
    setup.today = built_on
    active = setup.plans.plans[0]
    build = setup.builds.start(edited, NOW, base_plan_id=active.id)
    end = day(weeks + 1, 0)
    short = Proposal(
        design_plan().weeks[:weeks],
        tuple(s for s in active.sessions if s.on < end),
        tuple(lift for lift in active.lifts if lift.on < end),
    )
    pending = setup.plans.add_pending(build.id, short, STARTS_ON, 24 * MILE_M, NOW)
    setup.builds.finish(build.id, BuildState.READY, NOW, plan_id=pending.id)
    setup.today = approved_on

    if error is not None:
        with pytest.raises(MissingPlanInputError, match=error):
            setup.manager.approve(pending.id)
        assert setup.manager.plans() == Plans(active, pending)
    else:
        setup.manager.approve(pending.id)
        plans = setup.manager.plans()
        assert plans.pending is None
        assert plans.active is not None
        assert plans.active.event == edited


def _weeks_of_runs(easy_mi: float) -> tuple[Activity, ...]:
    """The 4 full weeks before this week, from Monday, November 2: 4 easy runs and a 10 mi long
    run each week."""
    return tuple(
        replace(a_run(10 * monday + d, monday + d), distance_m=(10 if d == 6 else easy_mi) * MILE_M)
        for monday in (2, 9, 16, 23)
        for d in (1, 2, 3, 4, 6)
    )


def _during_maintenance(
    easy_mi: float, kind: PlanKind = PlanKind.MAINTENANCE
) -> tuple[Setup, Plan]:
    """A 20 mi baseline, 4 full weeks of runs and an active maintenance plan, or recovery block."""
    setup = Setup(design_plan(), design_plan(), design_plan(), activities=_weeks_of_runs(easy_mi))
    setup.settings.baseline = BaselineCorrections(20 * MILE_M, 5, 8 * MILE_M, 372.8)
    maintenance = replace(_maintenance_plan(1), kind=kind)
    setup.plans.plans = [maintenance]
    return setup, maintenance


@pytest.mark.parametrize("kind", [PlanKind.MAINTENANCE, PlanKind.RECOVERY])
def test_an_event_plan_added_during_maintenance_starts_from_current_fitness(kind: PlanKind) -> None:
    setup, maintenance = _during_maintenance(5, kind)

    setup.build()

    # Week 1 of the design plan at 26 mi passes from 30 mi. From the 20 mi baseline, it would
    # break the weekly increase.
    [request] = setup.proposer.requests
    assert request.baseline == BaselineValues(30 * MILE_M, 5, 10 * MILE_M, 372.8)
    # The maintenance plan is active until approval, and the event plan waits.
    pending = setup.manager.plans().pending
    assert pending is not None
    assert (pending.kind, pending.baseline_weekly_m) == (PlanKind.EVENT, 30 * MILE_M)
    assert setup.manager.plans() == Plans(maintenance, pending)

    active = setup.manager.approve(pending.id)

    # After approval, only the event plan is active, with no week of the maintenance plan.
    assert setup.manager.plans() == Plans(active, None)
    assert (active.weeks, active.sessions, active.lifts) == (
        design_plan().weeks,
        design_plan().sessions,
        design_plan().lifts,
    )
    assert setup.plans.plans[0] == replace(maintenance, state=PlanState.REPLACED)


def test_an_event_plan_far_below_the_recent_weekly_miles_fails() -> None:
    setup, maintenance = _during_maintenance(6.5)

    build_id = setup.build()

    # From 36 mi, week 1 at 26 mi is 72%.
    assert setup.proposer.requests[0].baseline.weekly_distance_m == 36 * MILE_M
    build = setup.builds.builds[build_id]
    assert build.state is BuildState.FAILED
    assert {(f.guardrail, f.week) for t in build.tries for f in t.failures} == {
        (Guardrail.START_VOLUME, 1)
    }
    assert setup.manager.plans() == Plans(maintenance, None)


def test_current_fitness_needs_pace_zones_and_a_baseline() -> None:
    assert Setup(activities=_weeks_of_runs(5)).manager.current_fitness().weekly_distance_m == (
        pytest.approx(30 * MILE_M)
    )
    for setup in (Setup(result=False), Setup(baseline=False)):
        with pytest.raises(MissingPlanInputError):
            setup.manager.current_fitness()


def test_removing_the_event_builds_a_maintenance_plan_from_current_fitness() -> None:
    """A 20 mi baseline, 4 full weeks of 30 mi and the active event plan."""
    setup = Setup(maintenance_plan(), activities=_weeks_of_runs(5))
    setup.settings.baseline = BaselineCorrections(20 * MILE_M, 5, 8 * MILE_M, 372.8)
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.manager.reject(2)
    event_plan = setup.plans.plans[0]

    build = setup.manager.remove_event(TARGET_M)
    setup.manager.run(build.id)

    assert (build.kind, build.event, build.base_plan_id) == (PlanKind.MAINTENANCE, None, None)
    assert setup.settings.maintenance_target == TARGET_M
    [request] = setup.proposer.requests
    assert (request.starts_on, request.first_week, request.kept) == (STARTS_ON, 1, None)
    assert request.baseline == BaselineValues(30 * MILE_M, 5, 10 * MILE_M, 372.8)
    pending = setup.manager.plans().pending
    assert pending is not None
    assert (pending.kind, pending.baseline_weekly_m) == (PlanKind.MAINTENANCE, 30 * MILE_M)
    # The event plan stays active until approval.
    assert setup.manager.plans() == Plans(event_plan, pending)

    active = setup.manager.approve(pending.id)

    assert (active.kind, active.starts_on, active.weekly_target_m) == (
        PlanKind.MAINTENANCE,
        STARTS_ON,
        TARGET_M,
    )
    assert setup.manager.plans() == Plans(active, None)
    assert setup.plans.plans[0] == replace(event_plan, state=PlanState.REPLACED)


@pytest.mark.parametrize(
    ("plans", "target_m", "error"),
    [
        ("none", TARGET_M, MissingPlanInputError),
        ("maintenance", TARGET_M, MissingPlanInputError),
        ("pending", TARGET_M, PlanPendingError),
        ("running", TARGET_M, BuildInProgressError),
        ("event", 5000, InvalidTargetError),
    ],
)
def test_removing_the_event_needs_an_event_plan_and_nothing_waiting(
    plans: str, target_m: float, error: type[Exception]
) -> None:
    setup = Setup() if plans == "pending" else _event_plan_setup()
    if plans == "none":
        setup.plans.plans = []
    elif plans == "maintenance":
        setup.plans.plans = [_maintenance_plan(1)]
    elif plans == "running":
        setup.builds.start(HALF, NOW)
    builds, before = dict(setup.builds.builds), list(setup.plans.plans)

    with pytest.raises(error):
        setup.manager.remove_event(target_m)

    assert (setup.builds.builds, setup.plans.plans) == (builds, before)
    assert setup.settings.maintenance_target is None


@pytest.mark.parametrize(
    ("saved", "easy_mi", "today", "starts_on", "target_m", "runner"),
    [
        (TARGET_M, 5, STARTS_ON, STARTS_ON, TARGET_M, False),
        (None, 5, date(2026, 12, 9), date(2026, 12, 14), 30 * MILE_M, False),
        (None, 30, STARTS_ON, STARTS_ON, MAX_TARGET_M, False),
        (TARGET_M, 5, STARTS_ON, STARTS_ON, TARGET_M, True),
    ],
)
def test_after_a_recovery_block_a_maintenance_plan_starts_from_current_fitness(  # noqa: PLR0913
    saved: float | None,
    easy_mi: float,
    today: date,
    starts_on: date,
    target_m: float,
    *,
    runner: bool,
) -> None:
    """A block that ended on Sunday, December 6, 4 full weeks of runs and a 20 mi baseline. The
    runner's "Try again" starts on the same day as code's build; its plan has no base plan, so it
    waits for the runner."""
    setup = Setup(maintenance_plan(), activities=_weeks_of_runs(easy_mi))
    setup.settings.baseline = BaselineCorrections(20 * MILE_M, 5, 8 * MILE_M, 372.8)
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.settings.maintenance_target = saved
    block = replace(_maintenance_plan(1), kind=PlanKind.RECOVERY, starts_on=date(2026, 11, 23))
    setup.plans.plans = [block]
    setup.today = today

    if runner:
        build = setup.manager.start_maintenance(target_m)
    else:
        build = setup.manager.start_after_recovery(block)
    setup.manager.run(build.id)

    assert (build.kind, build.base_plan_id, build.weekly_target_m) == (
        PlanKind.MAINTENANCE,
        None if runner else block.id,
        target_m,
    )
    assert setup.settings.maintenance_target == target_m
    request = setup.proposer.requests[0]
    assert (request.starts_on, request.first_week, request.kept) == (starts_on, 1, None)
    fitness_mi = 4 * easy_mi + 10
    assert request.baseline.weekly_distance_m == pytest.approx(fitness_mi * MILE_M)
    if starts_on != STARTS_ON or target_m != TARGET_M:
        return
    pending = setup.manager.plans().pending
    assert pending is not None

    active = setup.manager.approve(pending.id)

    assert (active.kind, active.starts_on) == (PlanKind.MAINTENANCE, STARTS_ON)
    assert setup.plans.plans[0] == replace(block, state=PlanState.REPLACED)
