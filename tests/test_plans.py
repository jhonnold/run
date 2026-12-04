import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from run_app.adapters.claude_prompt import parse_proposal
from run_app.errors import (
    BuildInProgressError,
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    GuardrailsFailedError,
    InvalidEventError,
    InvalidProposalError,
    InvalidTargetError,
    MissingPlanInputError,
    PlanNotFoundError,
    PlanNotPendingError,
)
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import NOT_LOGGED_IN, RESTARTED, UNEXPECTED, PlanManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    BaselineCorrections,
    BaselineValues,
    BuildState,
    BuildTry,
    DistanceUnit,
    EquipmentProfile,
    Event,
    ExerciseKey,
    GearKey,
    Guardrail,
    GuardrailFailure,
    HomeGym,
    LiftExercise,
    Plan,
    PlanKind,
    Plans,
    PlanState,
    Proposal,
    Result,
    RunType,
    Weekday,
    WeightUnit,
)
from tests.fakes import (
    FakeActivityLookup,
    FakePlanBuildStore,
    FakePlanStore,
    FakeProposer,
    FakeResultStore,
    FakeSettingsStore,
)
from tests.plans import (
    GEAR,
    HALF,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    allowed,
    day,
    design_plan,
    maintenance,
    maintenance_plan,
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
        self, *answers: Proposal | Exception, result: bool = True, baseline: bool = True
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
        self.manager = PlanManager(
            self.proposer,
            self.plans,
            self.builds,
            baseline=BaselineManager(FakeActivityLookup(), settings, lambda: TODAY),
            zones=PaceZoneManager(
                FakeResultStore(*results), FakeActivityLookup(), lambda: TODAY, lambda: NOW
            ),
            settings=SettingsManager(settings),
            today=lambda: self.today,
            now=lambda: NOW,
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


def test_a_retry_sends_the_failures_and_only_the_valid_proposal_is_stored() -> None:
    setup = Setup(INVALID, SHAPE, design_plan())

    setup.build()

    first, second, third = setup.proposer.requests
    assert first.failures == ()
    assert second.previous == INVALID
    assert {f.guardrail for f in second.failures} == {Guardrail.LONG_RUN_SHARE}
    assert third.previous == INVALID
    assert third.failures == (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(SHAPE)),)
    assert setup.plans.plans[-1].weeks == design_plan().weeks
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


def test_a_plan_that_fails_the_guardrails_now_is_never_active() -> None:
    setup = Setup(INVALID)
    setup.plans.plans = [_plan(1, PlanState.ACTIVE)]
    setup.manager.start(HALF)
    # A build stores only a plan that passes, so store the failing one as if the limits changed.
    plan = setup.plans.add_pending(1, INVALID, STARTS_ON, BASELINE.weekly_distance_m, NOW)
    # Week 7 fails, and an event plan counts it after it has started.
    setup.today = date(2027, 1, 30)

    with pytest.raises(GuardrailsFailedError) as error:
        setup.manager.approve(plan.id)

    assert {f.guardrail for f in error.value.failures} == {Guardrail.LONG_RUN_SHARE}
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
