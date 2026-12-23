import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.baseline import effective_values
from run_app.disruptions import apply_rules, as_of, eased_until
from run_app.errors import (
    BuildInProgressError,
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    GuardrailsFailedError,
    InvalidEventError,
    InvalidProposalError,
    InvalidWeeklyTemplateError,
    MissingPlanInputError,
    PlanNotFoundError,
    PlanNotPendingError,
    PlanPendingError,
)
from run_app.fitness import current_fitness
from run_app.guardrail_limits import SICK_RAMP_SHARE, taper_weeks
from run_app.guardrails import HARD_RUNS, check
from run_app.lifting import GEAR_NAMES
from run_app.managers.originals import NO_ORIGINALS, OriginalSource, with_originals
from run_app.models import (
    Baseline,
    BaselineValues,
    BuildReason,
    BuildState,
    CurrentFitness,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    Event,
    Exercise,
    ExerciseChoice,
    GearKey,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    HomeGym,
    Niggle,
    PaceZones,
    Plan,
    PlanBuild,
    PlanChange,
    PlanKind,
    PlanLimits,
    Plans,
    PlanState,
    PlanType,
    PlanTypeOption,
    PlanTypeOptions,
    Proposal,
    ProposalRequest,
    RebuildOutcome,
    RestTimers,
    RunSession,
    TargetChange,
    TemplateChange,
    TuneUpRace,
    Units,
    WeeklyTemplate,
)
from run_app.niggles import apply_niggles, from_today
from run_app.plan import (
    EVENT_DISTANCE,
    MAINTENANCE_WEEKS,
    MAX_EVENT_M,
    MAX_PLAN_WEEKS,
    MAX_TARGET_M,
    MAX_TRIES,
    MIN_EVENT_M,
    MIN_PLAN_WEEKS,
    MIN_RUN_DAYS,
    MIN_TARGET_M,
    first_open_week,
    maintenance_weeks,
    merged,
    plan_start,
    replan_day,
    split_at,
    split_on,
    week_count,
    week_of,
    with_tune_ups,
)
from run_app.plan_types import PLAN_TYPES, plan_limits, reachable_long_run_m
from run_app.sick import ramp_changes, ramp_runs, week_before

MAX_EVENT_NAME = 60
NOT_LOGGED_IN = "Claude is not logged in on the host. Run `claude auth login` there."
RESTARTED = "The app restarted during the build."
UNEXPECTED = "Something went wrong during the build. Try again."
OUT_OF_DATE = "This plan is out of date. Build it again."

logger = logging.getLogger(__name__)


class Proposer(Protocol):
    def propose(self, request: ProposalRequest) -> Proposal:
        """Ask Claude for a proposal.

        Raise `InvalidProposalError` when the answer does not fit the proposal schema,
        `ClaudeNotLoggedInError` when the CLI has no login, and `ClaudeUnavailableError` when
        Claude cannot answer.
        """
        ...


class PlanStore(Protocol):
    def add_pending(  # noqa: PLR0913 - the plan's values, and its window by keyword
        self,
        build_id: int,
        proposal: Proposal,
        starts_on: date,
        baseline_weekly_m: float,
        at: datetime,
        *,
        detail_through: int | None = None,
    ) -> Plan:
        """Store the proposal as the build's pending plan, with the last week of its detail
        window: None for the default of its kind. Reject an older pending plan."""
        ...

    def get(self, plan_id: int) -> Plan | None: ...

    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...

    def approve(self, plan_id: int, at: datetime, proposal: Proposal | None = None) -> Plan:
        """Make the plan active. The active plan before it is replaced. With `proposal`, its
        weeks, sessions and lifts take the place of the plan's, in the same transaction."""
        ...

    def reject(self, plan_id: int) -> None: ...


class PlanBuildStore(Protocol):
    def start(  # noqa: PLR0913 - the build's values by keyword
        self,
        event: Event,
        at: datetime,
        base_plan_id: int | None = None,
        *,
        reason: BuildReason | None = None,
        replan_from: date | None = None,
        plan_type: PlanType | None = None,
    ) -> PlanBuild:
        """Store a running build with the event and its tune-up races, why it started, the first
        day of a replan, and the plan type. `base_plan_id` is the event plan that it rebuilds, if
        one. Raise `BuildInProgressError` when one is running."""
        ...

    def start_maintenance(
        self,
        weekly_target_m: float,
        base_plan_id: int | None,
        at: datetime,
        *,
        reason: BuildReason | None = None,
        replan_from: date | None = None,
    ) -> PlanBuild:
        """Store a running maintenance build. Raise `BuildInProgressError` when one is running."""
        ...

    def add_try(self, build_id: int, failures: Sequence[GuardrailFailure]) -> None:
        """Count one more call to Claude, and keep the failures of its proposal."""
        ...

    def finish(
        self,
        build_id: int,
        state: BuildState,
        at: datetime,
        plan_id: int | None = None,
        error: str | None = None,
    ) -> None: ...

    def get(self, build_id: int) -> PlanBuild | None: ...

    def of_plan(self, plan_id: int) -> PlanBuild | None:
        """The build that stored the plan."""
        ...

    def latest(self) -> PlanBuild | None: ...

    def abandon_running(self, at: datetime, error: str) -> None: ...


class BaselineSource(Protocol):
    def baseline(self) -> Baseline: ...


class PaceZoneSource(Protocol):
    def current(self) -> PaceZones | None: ...


class SettingsSource(Protocol):
    def units(self) -> Units: ...

    def weekly_template(self) -> WeeklyTemplate: ...

    def home_gym(self) -> HomeGym: ...

    def rest_timers(self) -> RestTimers: ...

    def exercise_list(self) -> list[ExerciseChoice]:
        """The exercises that the home gym gear allows, each with whether it is approved."""
        ...

    def gym_exercises(self) -> list[Exercise]:
        """The exercises that the gym profile allows."""
        ...

    def maintenance_target(self) -> float | None: ...

    def check_maintenance_target(self, weekly_m: float) -> None:
        """Raise `InvalidTargetError` for a target out of its limits."""
        ...

    def save_maintenance_target(self, weekly_m: float) -> float: ...

    def save_weekly_template(self, template: WeeklyTemplate) -> WeeklyTemplate:
        """Raise `InvalidWeeklyTemplateError` for a template that breaks a rule."""
        ...

    def check_weekly_template(self, template: WeeklyTemplate) -> None:
        """Raise `InvalidWeeklyTemplateError` for a template that breaks a rule."""
        ...


class NiggleSource(Protocol):
    def niggles(self) -> tuple[Niggle, ...]:
        """The open niggles, each from today at the latest (`from_today`)."""
        ...


class DisruptionSource(NiggleSource, Protocol):
    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, by start date."""
        ...


class _DisruptionRows(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]: ...


class _OpenNiggles(Protocol):
    def open(self) -> tuple[Niggle, ...]: ...


class _NoDisruptions:
    def disruptions(self) -> tuple[Disruption, ...]:
        return ()

    def niggles(self) -> tuple[Niggle, ...]:
        return ()


NO_DISRUPTIONS: DisruptionSource = _NoDisruptions()
"""The source of a manager that is given no disruptions and no niggles."""


class HardInputs:
    """The disruptions and niggles as every plan change reads them: an open sick entry ends today
    (`as_of`), so that its later days stay planned until they come, and an open niggle starts
    today at the latest (`from_today`). The stores keep them as they are."""

    def __init__(
        self,
        source: _DisruptionRows,
        today: Callable[[], date],
        niggles: _OpenNiggles,
    ) -> None:
        self._source = source
        self._today = today
        self._niggles = niggles

    def disruptions(self) -> tuple[Disruption, ...]:
        return as_of(self._source.disruptions(), self._today())

    def niggles(self) -> tuple[Niggle, ...]:
        return from_today(self._niggles.open(), self._today())


class PlanManager:
    """Build an event or a maintenance plan: Claude proposes, the guardrails check, 3 tries at
    most.

    A proposal that passes becomes the pending plan. Nothing else changes until the runner
    approves it, and a build that fails changes nothing.
    """

    def __init__(  # noqa: PLR0913 - the plan build reads from each of them
        self,
        proposer: Proposer,
        plans: PlanStore,
        builds: PlanBuildStore,
        *,
        baseline: BaselineSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
        disruptions: DisruptionSource = NO_DISRUPTIONS,
        originals: OriginalSource = NO_ORIGINALS,
    ) -> None:
        self._proposer = proposer
        self._plans = plans
        self._builds = builds
        self._baseline = baseline
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now
        self._disruptions = disruptions
        self._originals = originals

    def plan_types(self, distance_m: float, run_on: date) -> PlanTypeOptions:
        """The plan types for an event of `distance_m` on `run_on`, each with the longest long run
        that a plan from next Monday can reach with the runner's weekly template and baseline."""
        zones, values, _ = self._inputs()
        weeks = week_count(plan_start(self._today()), run_on)
        template = self._settings.weekly_template()
        baseline = values.weekly_distance_m
        return PlanTypeOptions(
            weeks,
            baseline,
            tuple(
                PlanTypeOption(t, reachable_long_run_m(t, template, zones, baseline, weeks))
                for t, spec in PLAN_TYPES.items()
                if abs(spec.distance_m - distance_m) <= 1
            ),
        )

    def start(self, event: Event, plan_type: PlanType | None = None) -> PlanBuild:
        """Store the event and a running build of a plan of the plan type. `run` does the
        build."""
        event = replace(event, name=event.name.strip())
        self._request(event)
        return self._builds.start(
            event, self._now(), reason=BuildReason.NEW_EVENT, plan_type=plan_type
        )

    def start_maintenance(
        self, weekly_target_m: float, *, reason: BuildReason = BuildReason.MAINTENANCE
    ) -> PlanBuild:
        """Store a running maintenance build, then save the weekly volume target. `run` does the
        build. A build that cannot start changes nothing.

        With an active maintenance plan, the build keeps its weeks that have started.
        """
        self._settings.check_maintenance_target(weekly_target_m)
        active = self._plans.active()
        base = active if active is not None and active.kind is PlanKind.MAINTENANCE else None
        self._maintenance_request(weekly_target_m, base)
        base_id = None if base is None else base.id
        build = self._builds.start_maintenance(weekly_target_m, base_id, self._now(), reason=reason)
        self._settings.save_maintenance_target(weekly_target_m)
        return build

    def start_after_recovery(self, recovery: Plan) -> PlanBuild:
        """Store a running maintenance build to follow the recovery block, from current fitness.
        It starts on the Monday after the block, or after downtime on the next Monday. The target
        is the saved weekly volume target, else current fitness's weekly volume within the target
        limits, and it is saved. `run` does the build. A build that cannot start changes nothing.
        """
        target = self._settings.maintenance_target()
        if target is None:
            zones, _, raw = self._inputs()
            weekly_m = _fitness(raw, zones).weekly_distance_m
            target = min(max(weekly_m, MIN_TARGET_M), MAX_TARGET_M)
        self._maintenance_request(target, None, starts_on=_after_recovery(self._today()))
        build = self._builds.start_maintenance(
            target, recovery.id, self._now(), reason=BuildReason.AFTER_RECOVERY
        )
        self._settings.save_maintenance_target(target)
        return build

    def maintenance_target(self) -> float | None:
        return self._settings.maintenance_target()

    def current_fitness(self) -> CurrentFitness:
        """The weekly volume and longest run of the last 4 full weeks of runs, or of the baseline
        with too little history, and the threshold pace of the pace zones."""
        zones, _, baseline = self._inputs()
        return _fitness(baseline, zones)

    def change_target(self, weekly_target_m: float) -> TargetChange:
        """Save a new weekly volume target, and rebuild the weeks of the active maintenance plan
        that have not started. The new plan waits for approval like any new plan.

        No rebuild starts for the target that the active maintenance plan was built for (with
        none, the saved target), with a pending plan, with no active maintenance plan or with a
        running build. The outcome says which.
        """
        active = self._plans.active()
        if active is not None and active.kind is not PlanKind.MAINTENANCE:
            active = None
        current = self._settings.maintenance_target() if active is None else active.weekly_target_m
        if weekly_target_m == current:
            outcome = RebuildOutcome.UNCHANGED
        elif self._plans.pending() is not None:
            outcome = RebuildOutcome.PLAN_PENDING
        elif active is None:
            outcome = RebuildOutcome.NO_MAINTENANCE_PLAN
        else:
            try:
                build = self.start_maintenance(weekly_target_m, reason=BuildReason.TARGET)
            except BuildInProgressError:
                outcome = RebuildOutcome.BUILD_RUNNING
            else:
                return TargetChange(weekly_target_m, RebuildOutcome.STARTED, build)
        self._settings.save_maintenance_target(weekly_target_m)
        return TargetChange(weekly_target_m, outcome)

    def change_template(self, template: WeeklyTemplate) -> TemplateChange:
        """Save a new weekly template, and replan the active plan from today. The new plan waits
        for approval like any new plan.

        No replan starts for the template that is saved already, with a pending plan, with no
        active plan or an event plan whose event has passed, during a recovery block or with a
        running build. The outcome says which. A template that the active maintenance plan cannot
        hold saves nothing.
        """
        active = self._plans.active()
        if (
            active is not None
            and active.kind is PlanKind.MAINTENANCE
            and len(template.run_days) < MIN_RUN_DAYS
        ):
            msg = f"A maintenance plan needs at least {MIN_RUN_DAYS} run days."
            raise InvalidWeeklyTemplateError(msg)
        unchanged = template == self._settings.weekly_template()
        template = self._settings.save_weekly_template(template)
        if unchanged:
            return TemplateChange(template, RebuildOutcome.UNCHANGED)
        if self._plans.pending() is not None:
            return TemplateChange(template, RebuildOutcome.PLAN_PENDING)
        if active is None or (
            active.event is not None and replan_day(active, self._today()) > active.event.run_on
        ):
            # With no plan, or once the event has passed, the next plan follows the template.
            return TemplateChange(template, RebuildOutcome.NO_PLAN)
        if active.kind is PlanKind.RECOVERY:
            return TemplateChange(template, RebuildOutcome.RECOVERY)
        try:
            build = self._replan(active, BuildReason.TEMPLATE, active.plan_type)
        except BuildInProgressError:
            return TemplateChange(template, RebuildOutcome.BUILD_RUNNING)
        return TemplateChange(template, RebuildOutcome.STARTED, build)

    def replan(self) -> PlanBuild:
        """Start the replan of the active plan from today again, for the reason of the latest
        replan, for example after one failed or was rejected. Again after a plan change, it
        takes the plan type of that change."""
        active = self._replannable()
        latest = self._builds.latest()
        if latest is not None and latest.reason is BuildReason.PLAN_CHANGE:
            return self._replan(active, BuildReason.PLAN_CHANGE, latest.plan_type)
        return self._replan(active, BuildReason.TEMPLATE, active.plan_type)

    def change_plan(self, change: PlanChange) -> PlanBuild:
        """Replan the active plan from today with the plan type of the change, and save its long
        run limits in the weekly template, for every plan. The new plan waits for approval like
        any new plan. `run` does the build, and reads the saved template then.

        A plan type is for an event plan of its distance, with its whole taper in weeks from the
        replan's first week. A change that cannot start saves nothing.
        """
        active = self._replannable()
        if change.plan_type is not None:
            _check_plan_type(change.plan_type, active, replan_day(active, self._today()))
        template = replace(
            self._settings.weekly_template(),
            long_run_share_max=change.long_run_share_max,
            long_run_max_m=change.long_run_max_m,
        )
        self._settings.check_weekly_template(template)
        build = self._replan(active, BuildReason.PLAN_CHANGE, change.plan_type)
        self._settings.save_weekly_template(template)
        return build

    def _replannable(self) -> Plan:
        """The active event or maintenance plan, with no plan that waits for approval."""
        active = self._plans.active()
        if active is None or active.kind is PlanKind.RECOVERY:
            msg = "There is no event or maintenance plan to replan."
            raise MissingPlanInputError(msg)
        if self._plans.pending() is not None:
            raise PlanPendingError
        return active

    def _replan(self, active: Plan, reason: BuildReason, plan_type: PlanType | None) -> PlanBuild:
        """Store a running replan of the active event or maintenance plan from today, or from
        tomorrow when a session of today stays. `run` does the build. A replan that cannot start
        changes nothing."""
        first_day = replan_day(active, self._today())
        if active.event is not None:
            self._event_rebuild_request(active.event, active, first_day)
            return self._builds.start(
                active.event,
                self._now(),
                base_plan_id=active.id,
                reason=reason,
                replan_from=first_day,
                plan_type=plan_type,
            )
        target = active.weekly_target_m or self._settings.maintenance_target() or 0
        self._maintenance_request(target, active, first_day=first_day)
        return self._builds.start_maintenance(
            target, active.id, self._now(), reason=reason, replan_from=first_day
        )

    def change_tune_ups(self, races: Sequence[TuneUpRace]) -> PlanBuild:
        """Save the tune-up races of the active event plan, and rebuild its weeks that have not
        started. The new plan waits for approval like any new plan. `run` does the build.

        Each race that the runner adds or removes is in a week that has not started, before the
        event week. A race that does not change stays as it is.
        """
        new = sorted((replace(r, name=r.name.strip()) for r in races), key=lambda r: r.run_on)
        active = self._plans.active()
        if active is None or active.event is None:
            msg = "Tune-up races need an event plan. Add a goal event first."
            raise MissingPlanInputError(msg)
        if self._plans.pending() is not None:
            raise PlanPendingError
        _check_tune_ups(new, active, active.event, self._today())
        event = replace(active.event, tune_ups=tuple(new))
        self._event_rebuild_request(event, active)
        return self._builds.start(
            event,
            self._now(),
            base_plan_id=active.id,
            reason=BuildReason.TUNE_UPS,
            plan_type=active.plan_type,
        )

    def change_event(self, event: Event) -> PlanBuild:
        """Save a new name, distance, date or goal time for the event of the active event plan,
        and rebuild its weeks that have not started. The tune-up races stay. The new plan waits
        for approval like any new plan, and the event plan stays active until then. `run` does the
        build.
        """
        event = replace(event, name=event.name.strip())
        active = self._plans.active()
        if active is None or active.event is None:
            msg = "Only an event plan has an event to change. Add a goal event first."
            raise MissingPlanInputError(msg)
        if self._plans.pending() is not None:
            raise PlanPendingError
        event = replace(event, tune_ups=active.event.tune_ups)
        _check_event_change(
            event, active, active.event, self._today(), plan_limits(active.plan_type)
        )
        self._event_rebuild_request(event, active)
        return self._builds.start(
            event,
            self._now(),
            base_plan_id=active.id,
            reason=BuildReason.EVENT_CHANGE,
            plan_type=active.plan_type,
        )

    def remove_event(self, weekly_target_m: float) -> PlanBuild:
        """Build a maintenance plan from current fitness in place of the active event plan, as
        `start_maintenance` does. It starts next Monday. The event plan stays active until the
        runner approves the new plan, and is then replaced: its weeks stay on it, the weeks that
        were run with their links."""
        active = self._plans.active()
        if active is None or active.event is None:
            msg = "There is no event to remove."
            raise MissingPlanInputError(msg)
        if self._plans.pending() is not None:
            raise PlanPendingError
        return self.start_maintenance(weekly_target_m, reason=BuildReason.EVENT_REMOVAL)

    def run(self, build_id: int) -> None:
        """Do the build. An unexpected error fails it, so that a new build can start."""
        try:
            self._run(build_id)
        except Exception:
            logger.exception("The plan build %s stopped on an unexpected error", build_id)
            self._builds.finish(build_id, BuildState.FAILED, self._now(), error=UNEXPECTED)

    def _run(self, build_id: int) -> None:
        build = self._builds.get(build_id)
        if build is None:
            return
        try:
            request = replace(
                self._build_request(build),
                limits=plan_limits(build.plan_type),
                plan_type=build.plan_type,
            )
        except (InvalidEventError, MissingPlanInputError) as error:
            self._builds.finish(build_id, BuildState.FAILED, self._now(), error=str(error))
            return
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        context = guardrail_context(
            self._settings,
            request.event,
            request.starts_on,
            request.baseline.weekly_distance_m,
            request.zones,
            weekly_target_m=request.weekly_target_m,
            first_week=request.first_week,
            detail_through=request.detail_through,
            disruptions=disruptions,
            niggles=niggles,
            limits=request.limits,
        )
        context = replace(context, first_day=request.first_day)
        for _ in range(MAX_TRIES):
            try:
                proposal = self._proposer.propose(request)
            except InvalidProposalError as error:
                failures = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(error)),)
            except (ClaudeNotLoggedInError, ClaudeUnavailableError) as error:
                self._builds.add_try(build_id, ())
                message = NOT_LOGGED_IN if isinstance(error, ClaudeNotLoggedInError) else str(error)
                self._builds.finish(build_id, BuildState.FAILED, self._now(), error=message)
                return
            else:
                # Code places the tune-up races and applies the rules of each disruption, then
                # the limits of each open niggle. `previous` stays Claude's own proposal.
                races = ruled(
                    with_tune_ups(
                        proposal,
                        request.event,
                        request.starts_on,
                        request.first_week,
                        request.first_day,
                    ),
                    disruptions,
                    niggles,
                    request.zones,
                    request.unit,
                )
                plan = _with_rows(
                    merged(request.kept, races), request.event, request.starts_on, request.first_day
                )
                failures = tuple(check(plan, context))
                if not failures:
                    self._store(build_id, request, plan)
                    return
                request = replace(request, previous=proposal)
            self._builds.add_try(build_id, failures)
            request = replace(request, failures=failures)
        message = f"No valid plan after {MAX_TRIES} tries."
        self._builds.finish(build_id, BuildState.FAILED, self._now(), error=message)

    def _store(self, build_id: int, request: ProposalRequest, proposal: Proposal) -> None:
        self._builds.add_try(build_id, ())
        at = self._now()
        baseline_m = request.baseline.weekly_distance_m
        plan = self._plans.add_pending(
            build_id,
            proposal,
            request.starts_on,
            baseline_m,
            at,
            detail_through=request.detail_through,
        )
        self._builds.finish(build_id, BuildState.READY, at, plan_id=plan.id)

    def latest_build(self) -> PlanBuild | None:
        return self._builds.latest()

    def plans(self) -> Plans:
        return with_originals(Plans(self._plans.active(), self._plans.pending()), self._originals)

    def approve(self, plan_id: int) -> Plan:
        """Check the pending plan with the guardrails again, then make it the active plan.

        The baseline and the weekly volume target are those of the build: the baseline window
        and the setting may have moved since. `_first_week_to_check` says which weeks count. A
        rebuild takes the weeks before it from the active plan as it is now, so that marks,
        profiles and weeks that started since the build stay. A plan that fails stays pending, and
        the active plan stays active. So does a rebuild whose tune-up races differ from the active
        plan's in those weeks: their race sessions would be missing or left over. So does a
        rebuild for a new event date or distance whose taper starts in a week that has started.
        """
        plan = self._pending(plan_id)
        active = self._plans.active()
        build = self._builds.of_plan(plan.id)
        if build is not None and build.replan_from is not None:
            return self._approve_replan(plan, active, build.base_plan_id, build.replan_from)
        first_week = self._first_week_to_check(plan, active)
        zones = self._zones.current()
        if zones is None:
            msg = "Log a race or time trial first. Your pace zones come from it."
            raise MissingPlanInputError(msg)
        context = guardrail_context(
            self._settings,
            plan.event,
            plan.starts_on,
            plan.baseline_weekly_m,
            zones,
            weekly_target_m=plan.weekly_target_m,
            first_week=first_week,
            detail_through=plan.detail_through,
            disruptions=self._disruptions.disruptions(),
            niggles=self._disruptions.niggles(),
            limits=plan_limits(plan.plan_type),
        )
        whole = Proposal(plan.weeks, plan.sessions, plan.lifts)
        rebuild = (
            None
            if first_week == 1 or active is None
            else merged(split_at(active, first_week)[0], split_at(plan, first_week)[1])
        )
        if (
            active is not None
            and rebuild is not None
            and _kept_races(plan, first_week) != _kept_races(active, first_week)
        ):
            raise MissingPlanInputError(OUT_OF_DATE)
        if (
            active is not None
            and rebuild is not None
            and plan.event is not None
            and active.event is not None
            and _moved(plan.event, active.event)
            and not _open_taper(plan.event, plan.starts_on, first_week, plan_limits(plan.plan_type))
        ):
            msg = (
                "This plan is out of date: its taper starts in a week that has started. Change "
                "the event again."
            )
            raise MissingPlanInputError(msg)
        candidate = whole if rebuild is None else rebuild
        ramped = _ramped(
            plan,
            candidate,
            context.disruptions,
            kept_until=plan.starts_on + timedelta(weeks=first_week - 1),
            unit=self._settings.units().distance,
            today=self._today(),
        )
        failures = check(ramped, context)
        if failures:
            raise GuardrailsFailedError(failures)
        return self._plans.approve(plan_id, self._now(), rebuild if ramped == candidate else ramped)

    def _approve_replan(
        self, plan: Plan, active: Plan | None, base_id: int | None, replan_from: date
    ) -> Plan:
        """Approve a replan. Its first day is the later of the build's and today's, so that the
        days that passed since the build, and a session of today that stays, come from the active
        plan as it is now; the replan gives every later day. A replan whose base plan is no
        longer active is out of date, and so is one whose kept tune-up races differ from the
        active plan's, or one that fails the guardrails once days passed since its build."""
        if active is None or active.id != base_id:
            raise MissingPlanInputError(OUT_OF_DATE)
        zones = self._zones.current()
        if zones is None:
            msg = "Log a race or time trial first. Your pace zones come from it."
            raise MissingPlanInputError(msg)
        today = self._today()
        first_day = max(replan_from, replan_day(active, today))

        def races(of: Plan) -> frozenset[TuneUpRace]:
            kept = () if of.event is None else of.event.tune_ups
            return frozenset(race for race in kept if race.run_on < first_day)

        if races(plan) != races(active):
            raise MissingPlanInputError(OUT_OF_DATE)
        first_week = week_of(plan.starts_on, first_day)
        context = guardrail_context(
            self._settings,
            plan.event,
            plan.starts_on,
            plan.baseline_weekly_m,
            zones,
            weekly_target_m=plan.weekly_target_m,
            first_week=first_week,
            detail_through=plan.detail_through,
            disruptions=self._disruptions.disruptions(),
            niggles=self._disruptions.niggles(),
            limits=plan_limits(plan.plan_type),
        )
        context = replace(context, first_day=first_day)
        candidate = _with_rows(
            merged(split_on(active, first_day)[0], split_on(plan, first_day)[1]),
            plan.event,
            plan.starts_on,
            first_day,
        )
        ramped = _ramped(
            plan,
            candidate,
            context.disruptions,
            kept_until=first_day,
            unit=self._settings.units().distance,
            today=today,
        )
        failures = check(ramped, context)
        if failures and first_day > replan_from:
            msg = "This plan is out of date: days passed since it was built. Build it again."
            raise MissingPlanInputError(msg)
        if failures:
            raise GuardrailsFailedError(failures)
        return self._plans.approve(plan.id, self._now(), ramped)

    def _first_week_to_check(self, plan: Plan, active: Plan | None) -> int:
        """The first week that approval checks. A plan with no base plan keeps no week, so all
        its weeks count. A rebuild on a base plan skips the weeks that have started: they come
        from the active plan. A build after all 4 weeks of the base plan started made a new plan
        from a later Monday, and a base plan that is no longer active gives no weeks: both keep
        nothing."""
        build = self._builds.of_plan(plan.id)
        if build is None or build.base_plan_id is None:
            return 1
        if active is None or active.id != build.base_plan_id or active.starts_on != plan.starts_on:
            return 1
        return first_open_week(plan.starts_on, self._today())

    def reject(self, plan_id: int) -> None:
        self._pending(plan_id)
        self._plans.reject(plan_id)

    def _pending(self, plan_id: int) -> Plan:
        plan = self._plans.get(plan_id)
        if plan is None:
            raise PlanNotFoundError
        if plan.state is not PlanState.PENDING:
            raise PlanNotPendingError
        return plan

    def abandon_running(self) -> None:
        """Fail a build that was running when the app stopped."""
        self._builds.abandon_running(self._now(), RESTARTED)

    def _build_request(self, build: PlanBuild) -> ProposalRequest:
        """The request for the build's kind: an event plan, or a maintenance plan. An event
        build on a base plan rebuilds it."""
        if build.event is not None and build.base_plan_id is not None:
            base = self._plans.get(build.base_plan_id)
            if base is None:
                msg = "The event plan to rebuild is gone."
                raise MissingPlanInputError(msg)
            return self._event_rebuild_request(build.event, base, build.replan_from)
        if build.event is not None:
            return self._request(build.event)
        if build.weekly_target_m is None:
            msg = "Enter a weekly volume target first."
            raise MissingPlanInputError(msg)
        base = None if build.base_plan_id is None else self._plans.get(build.base_plan_id)
        if base is not None and base.kind is PlanKind.RECOVERY:
            starts_on = _after_recovery(self._today())
            return self._maintenance_request(build.weekly_target_m, None, starts_on=starts_on)
        return self._maintenance_request(build.weekly_target_m, base, first_day=build.replan_from)

    def _request(self, event: Event) -> ProposalRequest:
        """An event plan from next Monday. With an active maintenance plan or recovery block, the
        baseline weekly volume and longest run are those of current fitness."""
        starts_on = plan_start(self._today())
        weeks = week_count(starts_on, event.run_on)
        _check_event(event, starts_on, weeks)
        zones, values, baseline = self._inputs()
        active = self._plans.active()
        if active is not None and active.kind in {PlanKind.MAINTENANCE, PlanKind.RECOVERY}:
            fitness = _fitness(baseline, zones)
            values = replace(
                values,
                weekly_distance_m=fitness.weekly_distance_m,
                longest_run_m=fitness.longest_run_m,
            )
        return self._runner_request(event, starts_on, weeks, zones, values)

    def _event_rebuild_request(
        self, event: Event, base: Plan, first_day: date | None = None
    ) -> ProposalRequest:
        """A rebuild of the `base` event plan's weeks that have not started, or a replan from
        `first_day`, with its start, its baseline weekly volume and its detail window. The plan
        length runs to the event's week, which an edit may move."""
        zones, values, _ = self._inputs()
        if first_day is not None:
            if first_day > event.run_on:
                msg = "The event has passed: there is nothing left to replan."
                raise MissingPlanInputError(msg)
            request = self._event_rebuild_request(event, base)
            first = week_of(base.starts_on, first_day)
            kept = split_on(base, first_day)[0]
            return replace(request, first_week=first, kept=kept, first_day=first_day)
        first = first_open_week(base.starts_on, self._today())
        values = replace(values, weekly_distance_m=base.baseline_weekly_m)
        weeks = week_count(base.starts_on, event.run_on)
        request = self._runner_request(event, base.starts_on, weeks, zones, values)
        kept = split_at(base, first)[0] if first > 1 else None
        # An edit that moves the event earlier shortens the plan, and the window with it.
        window = None if base.detail_through is None else min(base.detail_through, weeks)
        return replace(request, first_week=first, kept=kept, detail_through=window)

    def _maintenance_request(
        self,
        weekly_target_m: float,
        base: Plan | None,
        *,
        starts_on: date | None = None,
        first_day: date | None = None,
    ) -> ProposalRequest:
        """A new plan from next Monday, or from `starts_on`, or a rebuild of the `base` plan's
        weeks that have not started, or a replan of them from `first_day`, with its start and its
        baseline. With all 4 started, a new plan. A new plan in place of an event plan or a
        recovery block starts from current fitness; in place of a recovery block, on the day
        `_after_recovery` gives."""
        zones, baseline, raw = self._inputs()
        if len(self._settings.weekly_template().run_days) < MIN_RUN_DAYS:
            msg = f"A maintenance plan needs at least {MIN_RUN_DAYS} run days."
            raise MissingPlanInputError(msg)
        today = self._today()
        first = 1 if base is None else first_open_week(base.starts_on, today)
        if base is not None and first_day is not None:
            first = week_of(base.starts_on, first_day)
        active = self._plans.active()
        if (
            base is None
            and active is not None
            and active.kind in {PlanKind.EVENT, PlanKind.RECOVERY}
        ):
            fitness = _fitness(raw, zones)
            baseline = replace(
                baseline,
                weekly_distance_m=fitness.weekly_distance_m,
                longest_run_m=fitness.longest_run_m,
            )
        if base is None or first > MAINTENANCE_WEEKS:
            block = active is not None and active.kind is PlanKind.RECOVERY
            starts_on = starts_on or (_after_recovery(today) if block else plan_start(today))
            request = self._runner_request(None, starts_on, MAINTENANCE_WEEKS, zones, baseline)
            return replace(request, weekly_target_m=weekly_target_m)
        baseline = replace(baseline, weekly_distance_m=base.baseline_weekly_m)
        request = self._runner_request(None, base.starts_on, MAINTENANCE_WEEKS, zones, baseline)
        if first_day is not None:
            kept = split_on(base, first_day)[0]
            return replace(
                request,
                weekly_target_m=weekly_target_m,
                first_week=first,
                kept=kept,
                first_day=first_day,
            )
        kept = split_at(base, first)[0] if first > 1 else None
        return replace(request, weekly_target_m=weekly_target_m, first_week=first, kept=kept)

    def _inputs(self) -> tuple[PaceZones, BaselineValues, Baseline]:
        """The pace zones, the baseline with the runner's corrections, and the baseline."""
        zones = self._zones.current()
        if zones is None:
            msg = "Log a race or time trial first. Your pace zones come from it."
            raise MissingPlanInputError(msg)
        baseline = self._baseline.baseline()
        values = effective_values(baseline)
        if values is None:
            msg = "Enter your baseline first."
            raise MissingPlanInputError(msg)
        return zones, values, baseline

    def _runner_request(
        self,
        event: Event | None,
        starts_on: date,
        weeks: int,
        zones: PaceZones,
        baseline: BaselineValues,
    ) -> ProposalRequest:
        return runner_request(self._settings, event, starts_on, weeks, zones, baseline)


def runner_request(  # noqa: PLR0913, PLR0917 - the plan's values and the runner's settings
    settings: SettingsSource,
    event: Event | None,
    starts_on: date,
    weeks: int,
    zones: PaceZones,
    baseline: BaselineValues,
) -> ProposalRequest:
    """The request with the runner's units, weekly template, exercise list, gear and rest
    timers."""
    units = settings.units()
    return ProposalRequest(
        event,
        starts_on,
        weeks,
        units.distance,
        baseline,
        zones,
        settings.weekly_template(),
        weight=units.weight,
        exercises=home_exercises(settings),
        gear=gear_names(settings.home_gym()),
        rest_timers=settings.rest_timers(),
    )


def guardrail_context(  # noqa: PLR0913 - the plan's values that the guardrails check against
    settings: SettingsSource,
    event: Event | None,
    starts_on: date,
    baseline_weekly_m: float,
    zones: PaceZones,
    *,
    weekly_target_m: float | None = None,
    first_week: int = 1,
    detail_through: int | None = None,
    disruptions: Sequence[Disruption] = (),
    niggles: Sequence[Niggle] = (),
    limits: PlanLimits | None = None,
) -> GuardrailContext:
    """The context with the weekly template and the exercises that each equipment profile
    allows now. A stored plan passes its `detail_through`, the end of its detail window, and the
    limits of its plan type."""
    return GuardrailContext(
        event,
        starts_on,
        settings.weekly_template(),
        baseline_weekly_m,
        zones,
        frozenset(e.key for e in home_exercises(settings)),
        gym_exercises=frozenset(e.key for e in settings.gym_exercises()),
        weekly_target_m=weekly_target_m,
        first_week=first_week,
        detail_through=detail_through,
        disruptions=tuple(disruptions),
        niggles=tuple(niggles),
        limits=PlanLimits() if limits is None else limits,
    )


def ruled(
    proposal: Proposal,
    disruptions: Sequence[Disruption],
    niggles: Sequence[Niggle],
    zones: PaceZones,
    unit: DistanceUnit,
) -> Proposal:
    """The proposal with the rules of each disruption, then the limits of each open niggle."""
    return apply_niggles(apply_rules(proposal, disruptions, zones, unit), niggles, zones, unit)


def plan_context(  # noqa: PLR0913 - the hard inputs, or a snapshot of each
    settings: SettingsSource,
    plan: Plan,
    zones: PaceZones,
    source: DisruptionSource,
    disruptions: Sequence[Disruption] | None = None,
    *,
    niggles: Sequence[Niggle] | None = None,
) -> GuardrailContext:
    """The context of every check of a change to the active plan, with the hard inputs of
    `source`: its disruptions and its open niggles, or the snapshots `disruptions` and `niggles`
    of them. The adjustments and the suggestions read it alike."""
    return stored_context(
        settings,
        plan,
        zones,
        disruptions=source.disruptions() if disruptions is None else disruptions,
        niggles=source.niggles() if niggles is None else niggles,
    )


def stored_context(
    settings: SettingsSource,
    plan: Plan,
    zones: PaceZones,
    *,
    disruptions: Sequence[Disruption],
    niggles: Sequence[Niggle],
) -> GuardrailContext:
    """The context of a check of the stored `plan`, from its own values, with the hard inputs
    `disruptions` and `niggles`."""
    return guardrail_context(
        settings,
        plan.event,
        plan.starts_on,
        plan.baseline_weekly_m,
        zones,
        weekly_target_m=plan.weekly_target_m,
        detail_through=plan.detail_through,
        disruptions=disruptions,
        niggles=niggles,
        limits=plan_limits(plan.plan_type),
    )


def home_exercises(settings: SettingsSource) -> tuple[Exercise, ...]:
    """The approved exercises that the home gym gear allows."""
    return tuple(c.exercise for c in settings.exercise_list() if c.approved)


def gear_names(home_gym: HomeGym) -> tuple[str, ...]:
    """The names of the home gym gear, added gear included."""
    return (*(GEAR_NAMES[key] for key in GearKey if key in home_gym.gear), *home_gym.custom_gear)


def _with_rows(
    plan: Proposal, event: Event | None, starts_on: date, first_day: date | None
) -> Proposal:
    """A replan of a maintenance plan with the rows of its weeks from the week of `first_day`
    derived again, so that the row of that week counts the kept sessions too."""
    if event is not None or first_day is None:
        return plan
    first = week_of(starts_on, first_day)
    numbers = range(first, MAINTENANCE_WEEKS + 1)
    rows = maintenance_weeks(starts_on, numbers, plan.sessions, plan.lifts)
    return replace(plan, weeks=(*(w for w in plan.weeks if w.number < first), *rows))


def _kept_races(plan: Plan, first_week: int) -> frozenset[TuneUpRace]:
    """The tune-up races of the plan's event in the weeks before `first_week`."""
    races = () if plan.event is None else plan.event.tune_ups
    return frozenset(race for race in races if week_of(plan.starts_on, race.run_on) < first_week)


def _fitness(baseline: Baseline, zones: PaceZones) -> CurrentFitness:
    fitness = current_fitness(baseline, zones)
    if fitness is None:
        msg = "Enter your baseline first."
        raise MissingPlanInputError(msg)
    return fitness


def _check_name_and_distance(name: str, distance_m: float) -> None:
    if not 1 <= len(name.strip()) <= MAX_EVENT_NAME:
        msg = f"Enter a name of 1 to {MAX_EVENT_NAME} characters."
        raise InvalidEventError(msg)
    if not MIN_EVENT_M <= distance_m <= MAX_EVENT_M:
        raise InvalidEventError(EVENT_DISTANCE)


def _check_tune_ups(races: Sequence[TuneUpRace], plan: Plan, event: Event, today: date) -> None:
    """One race a day at most, and a change to the races. Each race that is added or removed is in
    a week of the plan that has not started, before the event week."""
    for race in races:
        _check_name_and_distance(race.name, race.distance_m)
    if len({race.run_on for race in races}) < len(races):
        msg = "Pick one tune-up race a day at most."
        raise InvalidEventError(msg)
    if set(races) == set(event.tune_ups):
        msg = "The tune-up races did not change."
        raise InvalidEventError(msg)
    first = plan.starts_on + timedelta(weeks=first_open_week(plan.starts_on, today) - 1)
    event_week = plan.starts_on + timedelta(weeks=week_count(plan.starts_on, event.run_on) - 1)
    if any(not first <= race.run_on < event_week for race in set(races) ^ set(event.tune_ups)):
        last = event_week - timedelta(days=1)
        msg = (
            f"Pick a date for the tune-up race from Monday {first:%B} {first.day} to Sunday "
            f"{last:%B} {last.day}: in a week that has not started, before the event week."
        )
        raise InvalidEventError(msg)


def _check_event(event: Event, starts_on: date, weeks: int) -> None:
    _check_name_and_distance(event.name, event.distance_m)
    if event.goal_s <= 0:
        msg = "Enter a goal time above zero."
        raise InvalidEventError(msg)
    if not MIN_PLAN_WEEKS <= weeks <= MAX_PLAN_WEEKS:
        msg = (
            f"Pick a date in week {MIN_PLAN_WEEKS} to {MAX_PLAN_WEEKS} of a plan that starts on "
            f"Monday {starts_on:%B} {starts_on.day}."
        )
        raise InvalidEventError(msg)


def _moved(event: Event, old: Event) -> bool:
    """Whether the event has a new date or distance, which moves its taper."""
    return (event.run_on, event.distance_m) != (old.run_on, old.distance_m)


def _check_plan_type(plan_type: PlanType, plan: Plan, first_day: date) -> None:
    """A plan type for the event plan: of the event's distance, with its phases in the plan's
    weeks and its whole taper in weeks from the week of `first_day`."""
    spec = PLAN_TYPES[plan_type]
    event = plan.event
    if event is None:
        msg = "A maintenance plan has no plan type."
        raise InvalidEventError(msg)
    if abs(spec.distance_m - event.distance_m) > 1:
        msg = f"{spec.name} is a plan for another distance."
        raise InvalidEventError(msg)
    if week_count(plan.starts_on, event.run_on) < spec.min_weeks:
        msg = f"{spec.name} needs at least {spec.min_weeks} weeks."
        raise InvalidEventError(msg)
    if not _open_taper(
        event, plan.starts_on, week_of(plan.starts_on, first_day), plan_limits(plan_type)
    ):
        msg = f"The taper of {spec.name} would start in a week that has started."
        raise InvalidEventError(msg)


def _open_taper(event: Event, starts_on: date, first_week: int, limits: PlanLimits) -> bool:
    """Whether the whole taper of the event is in weeks from `first_week`, which have not
    started."""
    taper = taper_weeks(event.distance_m, limits)
    return week_count(starts_on, event.run_on) - taper + 1 >= first_week


def _check_event_change(
    event: Event, plan: Plan, old: Event, today: date, limits: PlanLimits
) -> None:
    """The event in the plan limits from the plan's start, and a change to it. A new date or
    distance keeps the whole taper in weeks that have not started. Any other change needs an
    event week that has not started. Each tune-up race is before the event week."""
    weeks = week_count(plan.starts_on, event.run_on)
    _check_event(event, plan.starts_on, weeks)
    if event == old:
        msg = "The event and the goal did not change."
        raise InvalidEventError(msg)
    first = first_open_week(plan.starts_on, today)
    if _moved(event, old) and not _open_taper(event, plan.starts_on, first, limits):
        monday = plan.starts_on + timedelta(weeks=first + taper_weeks(event.distance_m, limits) - 2)
        msg = (
            f"Pick a date from Monday {monday:%B} {monday.day} on: the whole taper must be in "
            "weeks that have not started."
        )
        raise InvalidEventError(msg)
    if week_count(plan.starts_on, old.run_on) < first:
        msg = "The event week has started. The event and the goal can no longer change."
        raise InvalidEventError(msg)
    event_week = plan.starts_on + timedelta(weeks=weeks - 1)
    for race in event.tune_ups:
        if race.run_on >= event_week:
            msg = f"Remove the tune-up race {race.name} first: it is not before the new event week."
            raise InvalidEventError(msg)


def _after_recovery(today: date) -> date:
    """The first day of the maintenance plan after a recovery block: today on a Monday, the day
    after the block, else next Monday."""
    return today if today.weekday() == 0 else plan_start(today)


def _ramped(  # noqa: PLR0913 - the ramp reads each of them
    plan: Plan,
    proposal: Proposal,
    disruptions: Sequence[Disruption],
    *,
    kept_until: date,
    unit: DistanceUnit,
    today: date,
) -> Proposal:
    """The proposal with the ramp of each ended sick entry whose ramp days are not over and
    break it, as well again wrote it on the active plan: a plan built before well again is eased
    on approve, and one that keeps the ramp already stays as it is. The sessions before
    `kept_until` come from the active plan, eased already."""
    if plan.kind is PlanKind.RECOVERY:
        return proposal
    for ended in disruptions:
        last = eased_until(ended)
        if ended.mode is not DisruptionMode.SICK or ended.still_open or ended.ends_on is None:
            continue
        if last is None or last <= today:
            continue
        others = [d for d in disruptions if d is not ended]
        runs = ramp_runs(proposal.sessions, ended, others)
        level = week_before(proposal.weeks, plan.starts_on, plan.baseline_weekly_m, ended)
        over = level > 0 and sum(s.distance_m for s in runs) > SICK_RAMP_SHARE * level + 1
        if not over and not any(s.run_type in HARD_RUNS for s in runs):
            continue
        view = replace(plan, weeks=proposal.weeks, sessions=proposal.sessions, lifts=proposal.lifts)
        ramp = ramp_changes(view, ended, others, unit, ended.ends_on, keep_until=kept_until)
        after = {c.before: c.after for c in ramp.changes if isinstance(c.after, RunSession)}
        proposal = replace(proposal, sessions=tuple(after.get(s, s) for s in proposal.sessions))
    return proposal
