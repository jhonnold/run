import logging
from collections.abc import Callable, Collection, Sequence
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.adjustments import (
    added_failures,
    apply_proposal,
    changed_sessions,
    changed_weeks,
    first_changed_day,
    held_ids,
    major_rules,
)
from run_app.errors import InvalidProposalError
from run_app.health_signals import NORMAL_RANGE_DAYS, HealthSyncHistory, HealthValue
from run_app.managers.adjustments import REPLACED
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    DisruptionSource,
    PaceZoneSource,
    SettingsSource,
    plan_context,
)
from run_app.models import (
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentProposal,
    AdjustmentStatus,
    BuildState,
    MajorRule,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    Proposal,
    RunSession,
    Trigger,
    TriggerKind,
    WeekChange,
)
from run_app.suggestions import candidates, causes, suggestion_key, suggestion_reason, target

UNEXPECTED = "Something went wrong during the suggestion. Nothing changed."

logger = logging.getLogger(__name__)


class SuggestionStore(Protocol):
    def start(self, trigger: Trigger, plan_id: int, at: datetime) -> int | None: ...

    def wait(
        self,
        adjustment_id: int,
        changes: Sequence[AdjustedSession],
        weeks: Sequence[WeekChange],
        rules: Collection[MajorRule],
        reason: str,
    ) -> None: ...

    def finish(
        self,
        adjustment_id: int,
        status: AdjustmentStatus,
        reason: str,
        kind: AdjustmentKind | None = None,
    ) -> None: ...

    def taken(self, keys: Collection[str]) -> frozenset[str]: ...

    def waiting(self) -> tuple[Adjustment, ...]: ...

    def by_key(self, key: str) -> Adjustment | None: ...


class HealthValueSource(Protocol):
    def values(self, start: date, end: date) -> list[HealthValue]: ...

    def history(self) -> HealthSyncHistory: ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...

    def get(self, plan_id: int) -> Plan | None: ...


class BuildSource(Protocol):
    def latest(self) -> PlanBuild | None: ...


class SuggestionManager:
    """Suggest an easier session in place of tomorrow's hard session when health signals are
    poor. Code makes the change and calls no Claude. The suggestion is a waiting adjustment: it
    never changes the plan, and the runner accepts it with an approve or dismisses it with a
    reject. Each session gets one suggestion at most."""

    def __init__(  # noqa: PLR0913 - a suggestion reads from each of them
        self,
        store: SuggestionStore,
        health: HealthValueSource,
        plans: PlanSource,
        *,
        builds: BuildSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        local_now: Callable[[], datetime],
        now: Callable[[], datetime],
        disruptions: DisruptionSource = NO_DISRUPTIONS,
    ) -> None:
        self._store = store
        self._health = health
        self._plans = plans
        self._builds = builds
        self._zones = zones
        self._settings = settings
        self._local_now = local_now
        self._now = now
        self._disruptions = disruptions
        self._started = False
        self._read: datetime | None = None
        self._day: date | None = None
        self._plan_id: int | None = None

    def suggest_if_due(self) -> None:
        """Suggest at the first call, after each new good health read, at the first call of
        each local day, and when another plan becomes active, as when the weekly review rolls it.
        The adjustment job calls it every minute, after the trigger check: when none is due, it
        reads only the history of the reads and the active plan. A check that fails is due again
        at the next call; the unique key of a suggestion keeps a second one from being written."""
        last = self._health.history().last_success
        read = None if last is None else last.finished_at
        day = self._local_now().date()
        plan = self._plans.active()
        plan_id = None if plan is None else plan.id
        if self._started and (read, day, plan_id) == (self._read, self._day, self._plan_id):
            return
        self.suggest()
        self._started, self._read, self._day, self._plan_id = True, read, day, plan_id

    def suggest(self) -> int | None:
        """Store a suggestion for tomorrow's hard session, by the local clock, and give its id.
        None, with nothing written, when none is due: no active plan, a recovery block, a pending
        plan, a running build or no pace zones; no session to change, as when a hard input rules
        or eases it (`target`); a waiting suggestion of the plan; a suggestion of the session
        already; normal signals; or no change that passes the guardrails."""
        ready = self._ready()
        if ready is None:
            return None
        plan, zones = ready
        today = self._local_now().date()
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        waiting = self._store.waiting()
        session = target(plan, today, held_ids(waiting, plan.id), disruptions, niggles)
        if session is None or any(
            r.plan_id == plan.id
            and r.trigger is TriggerKind.HEALTH
            and first_changed_day(r) > today
            for r in waiting
        ):
            return None
        key = suggestion_key(session)
        if self._store.taken([key, *self._rolled_keys(plan, session)]):
            return None
        start = today - timedelta(days=NORMAL_RANGE_DAYS - 1)
        found = causes(self._health.values(start, today), today)
        if not found:
            return None
        unit = self._settings.units().distance
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        context = plan_context(
            self._settings, plan, zones, self._disruptions, disruptions, niggles=niggles
        )
        for edit in candidates(session, unit):
            reason = suggestion_reason(found, session, easy=edit.easy)
            proposal = AdjustmentProposal((), reason, (edit,))
            try:
                after = apply_proposal(plan, (session,), proposal, today, unit)
            except InvalidProposalError:
                continue
            if not added_failures(before, after, context):
                return self._wait(plan, after, Trigger(TriggerKind.HEALTH, key, session), reason)
        logger.info("No easier session passes the guardrails for %s", session.on)
        return None

    def _rolled_keys(self, plan: Plan, session: RunSession) -> list[str]:
        """The keys of the same run on the plan that a weekly roll copied the plan from: the
        roll gives each session a new id, and a dismissed suggestion must not come again. A
        suggestion that the roll ended before the runner decided it does not count."""
        older = None if plan.rolled_from_id is None else self._plans.get(plan.rolled_from_id)
        return [
            suggestion_key(s)
            for s in (() if older is None else older.sessions)
            if (s.on, s.run_type) == (session.on, session.run_type)
            and not _rolled_away(self._store.by_key(suggestion_key(s)))
        ]

    def _ready(self) -> tuple[Plan, PaceZones] | None:
        """The active plan and the pace zones, while a change of the plan may wait for the
        runner."""
        plan, zones, build = self._plans.active(), self._zones.current(), self._builds.latest()
        busy = self._plans.pending() is not None or (
            build is not None and build.state is BuildState.RUNNING
        )
        if plan is None or zones is None or plan.kind is PlanKind.RECOVERY or busy:
            return None
        return plan, zones

    def _wait(self, plan: Plan, after: Proposal, trigger: Trigger, reason: str) -> int | None:
        """Store the change as waiting. An error fails the row, so that none stays running."""
        adjustment_id = self._store.start(trigger, plan.id, self._now())
        if adjustment_id is None:
            return None
        changes, weeks = changed_sessions(plan, after), changed_weeks(plan, after)
        try:
            self._store.wait(adjustment_id, changes, weeks, major_rules(plan, after), reason)
        except Exception as error:  # noqa: BLE001 - it logs the type only: no value or reason
            failed = type(error).__name__
        else:
            return adjustment_id
        # Outside the except: an error of `finish` must not chain the error of `wait`, whose
        # database text can hold the reason's values.
        logger.error("The suggestion %s stopped on an unexpected error: %s", adjustment_id, failed)
        self._store.finish(adjustment_id, AdjustmentStatus.FAILED, UNEXPECTED)
        return None


def _rolled_away(row: Adjustment | None) -> bool:
    """Whether a suggestion of the plan before the roll still waits, or another plan becoming
    active ended it: the runner never accepted, dismissed or let it expire."""
    return row is not None and (
        row.status is AdjustmentStatus.WAITING
        or (row.status is AdjustmentStatus.FAILED and row.reason == REPLACED)
    )
