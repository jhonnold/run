"""Move the plans on after a goal event, with no action from the runner.

`advance` runs again and again, every minute. Each step reads the stored state again, so a second
call writes nothing, and a call after downtime catches up.
"""

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.errors import BuildInProgressError, GuardrailsFailedError, MissingPlanInputError
from run_app.guardrails import check
from run_app.managers.plans import NO_DISRUPTIONS, DisruptionSource, ruled
from run_app.models import (
    Activity,
    BuildState,
    EventResult,
    GuardrailContext,
    GuardrailFailure,
    LiftingSession,
    MobilitySession,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    Proposal,
    RecoveryLength,
    Result,
    RunSession,
    SessionState,
    Units,
    WeeklyTemplate,
)
from run_app.recovery import (
    RESULT_DAYS,
    block_end,
    block_start,
    block_weeks,
    event_activity,
    recovery_block,
)

logger = logging.getLogger(__name__)

RETRY = timedelta(hours=24)
"""How long after a failed maintenance build the next one starts. So one build, of 3 Claude calls
at most, a day."""
_OPEN = frozenset({SessionState.PLANNED, SessionState.MISSED})
"""The states of a session that the runner did not do: a hand mark completes it."""


class RecoveryStore(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...

    def save_links(
        self,
        plan_id: int,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        mobility: Sequence[MobilitySession] = (),
    ) -> None:
        """Store the state of each session, by its id. Only the active plan changes."""
        ...

    def add_recovery(
        self,
        event_plan_id: int,
        proposal: Proposal,
        starts_on: date,
        baseline_weekly_m: float,
        at: datetime,
    ) -> Plan | None:
        """Replace the active event plan with the recovery block in one transaction, and reject a
        pending rebuild of it. None, and nothing written, when that plan is no longer the active
        event plan."""
        ...

    def save_event_activity(self, plan_id: int, garmin_id: int) -> None: ...

    def event_result(self) -> EventResult | None:
        """The goal event of the recovery block approved last, active or replaced, and its run."""
        ...


class BuildLookup(Protocol):
    def latest(self) -> PlanBuild | None: ...

    def get(self, build_id: int) -> PlanBuild | None: ...

    def of_plan(self, plan_id: int) -> PlanBuild | None:
        """The build that stored the plan."""
        ...

    def latest_on(self, base_plan_id: int) -> PlanBuild | None:
        """The latest build that rebuilds or follows the plan with the id."""
        ...


class ResultBook(Protocol):
    def current(self) -> PaceZones | None: ...

    def log(self, result: Result) -> PaceZones: ...


class RecoverySettings(Protocol):
    def weekly_template(self) -> WeeklyTemplate: ...

    def units(self) -> Units: ...

    def recovery_length(self) -> RecoveryLength: ...


class ActivityList(Protocol):
    def list(self, since: date | None = None) -> list[Activity]: ...


class MaintenanceBuilder(Protocol):
    def start_after_recovery(self, recovery: Plan) -> PlanBuild:
        """Store a running maintenance build to follow the block. Raise `MissingPlanInputError`
        for a missing input and `BuildInProgressError` with a build running."""
        ...

    def run(self, build_id: int) -> None: ...

    def approve(self, plan_id: int) -> Plan:
        """Raise `GuardrailsFailedError` or `MissingPlanInputError` when the plan cannot be
        active."""
        ...


class RecoveryManager:
    """Start the recovery block when the goal event has passed, and record the event result.

    The block starts on the first call on a local date after the event day. Its weeks run from
    the Monday after the event week, whenever the call comes, and a session of a day before the
    call is skipped. `checker` checks the block with the guardrails before it is stored.
    """

    def __init__(  # noqa: PLR0913 - the steps read from each of them
        self,
        plans: RecoveryStore,
        builds: BuildLookup,
        *,
        results: ResultBook,
        settings: RecoverySettings,
        activities: ActivityList,
        maintenance: MaintenanceBuilder,
        today: Callable[[], date],
        now: Callable[[], datetime],
        checker: Callable[[Proposal, GuardrailContext], list[GuardrailFailure]] = check,
        disruptions: DisruptionSource = NO_DISRUPTIONS,
    ) -> None:
        self._plans = plans
        self._builds = builds
        self._results = results
        self._settings = settings
        self._activities = activities
        self._maintenance = maintenance
        self._today = today
        self._now = now
        self._checker = checker
        self._disruptions = disruptions
        self._lock = threading.Lock()
        self._logged: set[int] = set()
        """The plans whose next plan could not start, each logged once."""
        self._approved: set[int] = set()
        """The maintenance plans that code tried to approve, each once."""

    def advance(self) -> None:
        """Start the block after the event day, record the event result, then start the
        maintenance plan after the block."""
        with self._lock:
            today = self._today()
            self._start_block(today)
            self._record_result(today)
            self._follow_block(today)

    def event_result(self) -> EventResult | None:
        return self._plans.event_result()

    def _start_block(self, today: date) -> None:
        """Replace the active event plan with its recovery block once the event day has ended.

        It waits for a running build, which may be a rebuild of the event plan. The store rejects
        a pending rebuild: it would bring back an event that has passed. Any other pending plan
        stays for the runner. The sessions of the event plan after the event day that were not
        done become skipped.
        """
        plan = self._plans.active()
        # Only an event plan has an event: a maintenance plan or a block has none.
        if plan is None or plan.event is None:
            return
        event = plan.event
        if today <= event.run_on:
            return
        latest = self._builds.latest()
        if latest is not None and latest.state is BuildState.RUNNING:
            return
        zones = self._results.current()
        if zones is None:
            self._log_once(plan.id, "No pace zones for the recovery block of plan %s")
            return
        template = self._settings.weekly_template()
        weeks = block_weeks(self._settings.recovery_length(), event.distance_m)
        starts_on = block_start(event.run_on)
        peak_m = max((w.volume_m for w in plan.weeks), default=0) or plan.baseline_weekly_m
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        unit = self._settings.units().distance
        block = ruled(
            recovery_block(starts_on, weeks, template, zones, peak_m, today=today),
            disruptions,
            niggles,
            zones,
            unit,
        )
        context = GuardrailContext(
            None,
            starts_on,
            template,
            peak_m,
            zones,
            disruptions=disruptions,
            recovery_weeks=weeks,
            niggles=niggles,
        )
        failures = self._checker(block, context)
        if failures:
            self._log_once(plan.id, "The recovery block of plan %s fails %s", failures)
            return
        self._skip_after(plan, event.run_on)
        self._plans.add_recovery(plan.id, block, starts_on, peak_m, self._now())

    def _skip_after(self, plan: Plan, run_on: date) -> None:
        """Store each session and lift after the event day with no activity and no mark as
        skipped. The weeks before stay as they are."""
        runs = [
            replace(s, state=SessionState.SKIPPED)
            for s in plan.sessions
            if s.on > run_on and s.activity is None and s.state in _OPEN
        ]
        lifts = [
            replace(lift, state=SessionState.SKIPPED)
            for lift in plan.lifts
            if lift.on > run_on and lift.activity is None and lift.state in _OPEN
        ]
        if runs or lifts:
            self._plans.save_links(plan.id, runs, lifts)

    def _record_result(self, today: date) -> None:
        """Log the run that finished the goal event of the last block as a result at the event
        distance, then store it on the block. A block that has its run logs nothing.

        It looks for `RESULT_DAYS` after the event, also once the block has been replaced, so a
        late sync still counts. Until the run is found, each call also lists every activity since
        the event. After that time, or once the run is found, it costs one read a call.
        """
        found = self._plans.event_result()
        if (
            found is None
            or found.activity is not None
            or today > found.event.run_on + timedelta(days=RESULT_DAYS)
        ):
            return
        event = found.event
        activity = event_activity(self._activities.list(since=event.run_on), event)
        if activity is None:
            return
        result = Result(
            event.distance_m, activity.duration_s, event.run_on, event.name, activity.garmin_id
        )
        # The result first: the store updates the result of the same activity, so a stop between
        # the two writes is safe.
        self._results.log(result)
        self._plans.save_event_activity(found.plan_id, activity.garmin_id)

    def _follow_block(self, today: date) -> None:
        """Build the maintenance plan once the active block has ended, and approve it.

        A running build or any pending plan waits: the runner's own plan wins. A pending plan of
        this build after a restart is approved. A failed build is tried again after `RETRY`, and
        the ended block stays active meanwhile.
        """
        block = self._plans.active()
        if block is None or block.kind is not PlanKind.RECOVERY or today <= block_end(block):
            return
        latest = self._builds.latest()
        if latest is not None and latest.state is BuildState.RUNNING:
            return
        pending = self._plans.pending()
        if pending is not None:
            build = self._builds.of_plan(pending.id)
            if build is not None and build.base_plan_id == block.id:
                self._approve(pending.id)
            return
        last = self._builds.latest_on(block.id)
        if last is not None and (
            last.state is not BuildState.FAILED or self._now() - last.started_at < RETRY
        ):
            return
        try:
            build = self._maintenance.start_after_recovery(block)
        except (BuildInProgressError, MissingPlanInputError) as error:
            self._log_once(block.id, "No maintenance plan after the block %s: %s", error)
            return
        self._maintenance.run(build.id)
        done = self._builds.get(build.id)
        if done is not None and done.state is BuildState.READY and done.plan_id is not None:
            self._approve(done.plan_id)

    def _approve(self, plan_id: int) -> None:
        """Approve the maintenance plan once. One that fails stays pending for the runner."""
        if plan_id in self._approved:
            return
        self._approved.add(plan_id)
        try:
            self._maintenance.approve(plan_id)
        except (GuardrailsFailedError, MissingPlanInputError) as error:
            logger.warning("The maintenance plan %s stays pending: %s", plan_id, error)

    def _log_once(self, plan_id: int, message: str, *args: object) -> None:
        if plan_id not in self._logged:
            self._logged.add(plan_id)
            logger.error(message, plan_id, *args)
