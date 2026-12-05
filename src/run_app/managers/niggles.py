from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime
from typing import Protocol

from run_app.adjustments import added_failures
from run_app.errors import NiggleNotFoundError, NiggleRefusedError, PlanChangedError
from run_app.managers.disruptions import BUILDING, NO_ZONES, PENDING, written
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    DisruptionSource,
    PaceZoneSource,
    SettingsSource,
    guardrail_context,
)
from run_app.models import (
    AdjustedSession,
    BuildState,
    Niggle,
    NigglePreview,
    PaceZones,
    Plan,
    PlanBuild,
    PlanSession,
    Proposal,
    SavedNiggle,
)
from run_app.niggles import (
    check_niggle,
    from_today,
    kept_niggled,
    limit_lines,
    niggle_changes,
    niggle_reason,
)

BREAKS = "The niggle would break {rule}{week}. Nothing changed."
CHANGED = "The plan changed meanwhile. Nothing changed. Try again."


class NiggleStore(Protocol):
    def niggles(self) -> tuple[Niggle, ...]:
        """Every niggle, newest first."""
        ...

    def get(self, niggle_id: int) -> Niggle | None: ...

    def save(
        self,
        niggle: Niggle,
        plan_id: int | None = None,
        writes: Sequence[AdjustedSession] = (),
        reason: str = "",
        *,
        at: datetime,
    ) -> SavedNiggle:
        """Store the niggle, and with a plan its rule changes and their log row, in one
        transaction. Raise `InvalidNiggleError` or `PlanChangedError`, and write nothing."""
        ...

    def resolve(self, niggle_id: int, on: date, at: datetime) -> Niggle:
        """Mark the open niggle resolved. Raise `InvalidNiggleError` when it is resolved."""
        ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...


class BuildSource(Protocol):
    def latest(self) -> PlanBuild | None: ...


class NiggleManager:
    """Keep the runner's niggles, by rule with no approval and no Claude call. Logging a niggle,
    or changing its severity, applies the limits of every open niggle at once to each open
    session of the active plan from today on, and logs the changes as one adjustment. A lower
    severity and a resolve change no session back."""

    def __init__(  # noqa: PLR0913 - a save reads from each of them
        self,
        store: NiggleStore,
        plans: PlanSource,
        *,
        builds: BuildSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
        disruptions: DisruptionSource = NO_DISRUPTIONS,
    ) -> None:
        self._store = store
        self._plans = plans
        self._builds = builds
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now
        self._disruptions = disruptions

    def list(self) -> tuple[Niggle, ...]:
        """Every niggle, open and resolved, newest first."""
        return self._store.niggles()

    def days(self, niggle: Niggle) -> int:
        """The days of the niggle, to its resolve or to today while it is open."""
        return ((niggle.resolved_on or self._today()) - niggle.starts_on).days + 1

    def preview(self, draft: Niggle, editing_id: int | None = None) -> NigglePreview:
        """The limits of the open niggles with the draft, each change that `add`, or `update`
        of `editing_id`, would make, and the sessions that stay. It never writes. Raise as
        `add`."""
        editing = None if editing_id is None else self._stored(editing_id)
        niggle, _, changes, kept = self._ruled(draft, editing)
        limits = limit_lines(self._open(niggle))
        return NigglePreview(limits, changes, kept, empty=not changes and not kept)

    def add(self, draft: Niggle) -> SavedNiggle:
        """Log a new niggle and apply the limits, in one transaction.

        Raise `InvalidNiggleError` with the sentence of the first problem of the draft, and
        `NiggleRefusedError` while a new plan waits or a build runs, with no pace zones, when the
        changes would break a guardrail, or when the plan changed meanwhile. Then nothing is
        stored."""
        return self._save(*self._ruled(draft, None))

    def update(self, niggle_id: int, severity: int) -> SavedNiggle:
        """Change the severity of an open niggle, and apply the limits from today on. Raise
        `NiggleNotFoundError`, and as `add`."""
        stored = self._stored(niggle_id)
        return self._save(*self._ruled(replace(stored, severity=severity), stored))

    def resolve(self, niggle_id: int) -> Niggle:
        """Mark an open niggle resolved today. No session changes: later plan changes have only
        the limits of the other open niggles. Raise `NiggleNotFoundError`, and
        `InvalidNiggleError` for a resolved one."""
        self._stored(niggle_id)
        return self._store.resolve(niggle_id, self._today(), self._now())

    def _stored(self, niggle_id: int) -> Niggle:
        stored = self._store.get(niggle_id)
        if stored is None:
            raise NiggleNotFoundError
        return stored

    def _open(self, niggle: Niggle) -> tuple[Niggle, ...]:
        """The open niggles, with `niggle` in place of its stored self."""
        others = [n for n in self._store.niggles() if n.resolved_on is None]
        return (*(n for n in others if niggle.id is None or n.id != niggle.id), niggle)

    def _save(
        self,
        niggle: Niggle,
        plan: Plan | None,
        changes: tuple[AdjustedSession, ...],
        kept: tuple[PlanSession, ...],
    ) -> SavedNiggle:
        at = self._now()
        if plan is None:
            return self._store.save(niggle, at=at)
        reason = niggle_reason(niggle, changes, len(kept)) if changes else ""
        try:
            return self._store.save(niggle, plan.id, changes, reason, at=at)
        except PlanChangedError:
            raise NiggleRefusedError(CHANGED) from None

    def _ruled(
        self, draft: Niggle, editing: Niggle | None
    ) -> tuple[Niggle, Plan | None, tuple[AdjustedSession, ...], tuple[PlanSession, ...]]:
        """The checked niggle, the active plan, the changes that saving it writes and the
        sessions that stay, after every check."""
        today = self._today()
        niggle = check_niggle(draft, self._store.niggles(), today, editing=editing)
        plan, zones = self._ready()
        if plan is None or zones is None:
            return niggle, None, (), ()
        opened = self._open(niggle)
        unit = self._settings.units().distance
        changes = niggle_changes(plan, opened, zones, unit, today)
        self._check(plan, zones, changes, from_today(opened, today))
        return niggle, plan, changes, kept_niggled(plan, opened, zones, today)

    def _ready(self) -> tuple[Plan | None, PaceZones | None]:
        """The active plan and the pace zones. Refuse a change while a new plan waits or a build
        runs, or with an active plan and no pace zones."""
        if self._plans.pending() is not None:
            raise NiggleRefusedError(PENDING)
        build = self._builds.latest()
        if build is not None and build.state is BuildState.RUNNING:
            raise NiggleRefusedError(BUILDING)
        plan = self._plans.active()
        if plan is None:
            return None, None
        zones = self._zones.current()
        if zones is None:
            raise NiggleRefusedError(NO_ZONES)
        return plan, zones

    def _check(
        self,
        plan: Plan,
        zones: PaceZones,
        changes: Sequence[AdjustedSession],
        niggles: Sequence[Niggle],
    ) -> None:
        """Refuse changes that add a guardrail failure (ADR 3), with the open niggles and the
        disruptions in the context."""
        context = guardrail_context(
            self._settings,
            plan.event,
            plan.starts_on,
            plan.baseline_weekly_m,
            zones,
            weekly_target_m=plan.weekly_target_m,
            detail_through=plan.detail_through,
            disruptions=self._disruptions.disruptions(),
        )
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        failures = added_failures(
            before, written(before, changes), replace(context, niggles=tuple(niggles))
        )
        if failures:
            failure = failures[0]
            week = "" if failure.week is None else f" in week {failure.week}"
            rule = failure.guardrail.replace("_", " ")
            raise NiggleRefusedError(BREAKS.format(rule=rule, week=week))
