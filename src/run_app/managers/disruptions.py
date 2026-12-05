from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime
from typing import Protocol

from run_app.adjustments import added_failures, change_possible, movable_sessions
from run_app.disruptions import (
    check_draft,
    kept_in_range,
    nearby,
    proposes,
    rule_changes,
    rule_reason,
)
from run_app.errors import DisruptionRefusedError, PlanChangedError
from run_app.managers.plans import PaceZoneSource, SettingsSource, guardrail_context
from run_app.models import (
    AdjustedSession,
    BuildState,
    Disruption,
    DisruptionPreview,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    PlanSession,
    Proposal,
    SavedDisruption,
)

PENDING = "A new plan waits for your approval. Approve or reject it first."
BUILDING = "A plan build is running. Try again when it ends."
NO_ZONES = "Log a race or time trial first. Your pace zones come from it."
CHANGED = "The plan changed while you edited. Nothing changed. Try again."
BREAKS = "The disruption would break {rule}{week}. Nothing changed."


class DisruptionStore(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, by start date."""
        ...

    def get(self, disruption_id: int) -> Disruption | None: ...

    def save_row(self, disruption: Disruption, at: datetime) -> Disruption:
        """Store the disruption alone, with no plan to change. Raise `InvalidDisruptionError`
        when it overlaps another one."""
        ...

    def save(  # noqa: PLR0913 - the disruption, its plan and writes, the log row and the time
        self,
        disruption: Disruption,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        propose: bool,
        at: datetime,
    ) -> SavedDisruption:
        """Store the disruption, its rule changes and their log row in one transaction, and with
        `propose` its running proposal row, unless one has its key. Raise
        `PlanChangedError`, and write nothing, when the plan or a session changed."""
        ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...


class BuildSource(Protocol):
    def latest(self) -> PlanBuild | None: ...


class DisruptionManager:
    """Keep the runner's disruptions. Saving one applies its mode at once, by rule with no
    approval, to each open session of the active plan in its range, and logs the changes as one
    adjustment. With no active plan it changes nothing: the next build reads it."""

    def __init__(  # noqa: PLR0913 - a save reads from each of them
        self,
        store: DisruptionStore,
        plans: PlanSource,
        *,
        builds: BuildSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._plans = plans
        self._builds = builds
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now

    def list(self) -> tuple[Disruption, ...]:
        return self._store.disruptions()

    def preview(self, draft: Disruption) -> DisruptionPreview:
        """Each change that `add` would make, and the sessions in the range that stay. It never
        writes and never calls Claude. Raise as `add`."""
        plan, cleaned, changes, kept = self._ruled(draft)
        proposes = plan is not None and self._proposes(plan, cleaned)
        return DisruptionPreview(changes, kept, proposes, empty=not changes and not kept)

    def add(self, draft: Disruption) -> SavedDisruption:
        """Save a new disruption and its rule changes, in one transaction.

        Raise `InvalidDisruptionError` with the sentence of the first problem of the draft, and
        `DisruptionRefusedError` while a new plan waits or a build runs, with no pace zones, when
        the changes would break a guardrail, or when the plan changed meanwhile. Then nothing
        is stored."""
        plan, cleaned, changes, kept = self._ruled(draft)
        at = self._now()
        if plan is None:
            return SavedDisruption(self._store.save_row(cleaned, at), None, None)
        reason = rule_reason(cleaned, changes, len(kept))
        propose = self._proposes(plan, cleaned)
        try:
            return self._store.save(cleaned, plan.id, changes, reason, propose=propose, at=at)
        except PlanChangedError:
            raise DisruptionRefusedError(CHANGED) from None

    def _proposes(self, plan: Plan, disruption: Disruption) -> bool:
        """Whether Claude proposes the weeks near the disruption after the save: it lasts long
        enough, the plan is not a recovery block, and a session near it can move or change.
        Then `AdjustmentManager.propose_near_disruption` runs the saved proposal row."""
        if not proposes(disruption) or plan.kind is PlanKind.RECOVERY:
            return False
        today, ranges = self._today(), (*self._store.disruptions(), disruption)
        movable = nearby(movable_sessions(plan, today, None), disruption, ranges)
        return change_possible(movable, today)

    def _ruled(
        self, draft: Disruption
    ) -> tuple[Plan | None, Disruption, tuple[AdjustedSession, ...], tuple[PlanSession, ...]]:
        """The active plan, the cleaned draft, its rule changes from today on and the sessions
        in the range that stay, after every check."""
        today, plan = self._today(), self._plans.active()
        others = self._store.disruptions()
        cleaned = check_draft(draft, others, None if plan is None else plan.event, today)
        if self._plans.pending() is not None:
            raise DisruptionRefusedError(PENDING)
        build = self._builds.latest()
        if build is not None and build.state is BuildState.RUNNING:
            raise DisruptionRefusedError(BUILDING)
        if plan is None:
            return None, cleaned, (), ()
        zones = self._zones.current()
        if zones is None:
            raise DisruptionRefusedError(NO_ZONES)
        unit = self._settings.units().distance
        changes = rule_changes(plan, cleaned, zones, unit, today)
        self._check(plan, zones, changes, (*others, cleaned))
        return plan, cleaned, changes, kept_in_range(plan, cleaned, today)

    def _check(
        self,
        plan: Plan,
        zones: PaceZones,
        changes: Sequence[AdjustedSession],
        disruptions: Sequence[Disruption],
    ) -> None:
        """Refuse changes that add a guardrail failure (ADR 3). The rules only take load away,
        so this guards against a bug, not against the runner."""
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        after = _written(before, changes)
        context = guardrail_context(
            self._settings,
            plan.event,
            plan.starts_on,
            plan.baseline_weekly_m,
            zones,
            weekly_target_m=plan.weekly_target_m,
            detail_through=plan.detail_through,
            disruptions=disruptions,
        )
        failures = added_failures(before, after, context)
        if failures:
            failure = failures[0]
            week = "" if failure.week is None else f" in week {failure.week}"
            rule = failure.guardrail.replace("_", " ")
            raise DisruptionRefusedError(BREAKS.format(rule=rule, week=week))


def _written(plan: Proposal, changes: Sequence[AdjustedSession]) -> Proposal:
    """The plan with each session of `changes` in its after, by id."""
    after = {c.after.id: c.after for c in changes if c.after is not None}

    def at[S: PlanSession](s: S) -> S:
        new = after.get(s.id)
        return new if isinstance(new, type(s)) else s

    return replace(
        plan,
        sessions=tuple(at(s) for s in plan.sessions),
        lifts=tuple(at(s) for s in plan.lifts),
    )
