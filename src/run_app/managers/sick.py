import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Protocol

from run_app.adjustments import added_failures
from run_app.disruptions import as_of, rule_reason
from run_app.errors import DisruptionNotFoundError, DisruptionRefusedError, PlanChangedError
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    NiggleSource,
    PaceZoneSource,
    SettingsSource,
    stored_context,
)
from run_app.models import (
    AdjustedSession,
    Adjustment,
    Disruption,
    DisruptionMode,
    LiftingSession,
    Plan,
    PlanKind,
    Proposal,
    RunSession,
    SavedDisruption,
    SessionState,
)
from run_app.niggles import niggled
from run_app.sick import (
    Ramp,
    check_sick,
    forced_sessions,
    open_entry,
    ramp_changes,
    ramp_level,
    ramp_reason,
    sick_changes,
)

SICK_BREAKS = "Logging sick would break {rule}{week}. Nothing changed."
RAMP_BREAKS = "The ramp would break {rule}{week}, so well again eases no run."
SICK_CHANGED = "The plan changed meanwhile. Nothing changed. Try again."
RAMP_RECOVERY = "A recovery block is a ramp already, so well again eases no run."
RAMP_NO_ZONES = "Log a race or time trial first: with no pace zones, well again eases no run."
SICK = DisruptionMode.SICK

logger = logging.getLogger(__name__)


class SickStore(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, sick entries included, by start date."""
        ...

    def start_sick(  # noqa: PLR0913 - as the database store
        self,
        entry: Disruption,
        plan_id: int | None,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> SavedDisruption:
        """Store the open entry, its skips and their rule row in one transaction. Raise
        `DisruptionOverlapError` when another sick entry is open, or `PlanChangedError`."""
        ...

    def skip_sick(  # noqa: PLR0913 - as the database store
        self,
        disruption_id: int,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> int | None:
        """Store a day's skips and their rule row. Raise `PlanChangedError` when the entry has
        ended or the plan changed."""
        ...

    def end_sick(  # noqa: PLR0913 - as the database store
        self,
        disruption_id: int,
        plan_id: int | None,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> SavedDisruption:
        """End the entry today, and store the ramp and its rule row. Raise `PlanChangedError`
        when the entry has ended or the plan changed."""
        ...

    def rule_rows(self, disruption_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of its rule changes: its skips and its ramp."""
        ...

    def later(self, adjustment_id: int) -> tuple[Adjustment, ...]:
        """The log rows after the row, newest first."""
        ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...


@dataclass(frozen=True)
class WellAgain:
    """The sick entry, ended today, and the ramp that the end wrote."""

    entry: Disruption
    ramp: Ramp


class SickManager:
    """Keep the runner's sick entry, by rule with no approval and no Claude call. Logging sick
    skips the sessions of the days so far, the daily job each later day's when it comes, and well
    again ends the entry today and eases the next days with the ramp."""

    def __init__(  # noqa: PLR0913 - a change reads from each of them
        self,
        store: SickStore,
        plans: PlanSource,
        *,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
        niggles: NiggleSource = NO_DISRUPTIONS,
    ) -> None:
        self._store = store
        self._plans = plans
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now
        self._niggles = niggles

    def current(self) -> Disruption | None:
        """The open sick entry, if any."""
        return open_entry(self._store.disruptions())

    def last(self) -> Disruption | None:
        """The sick entry that ended last, if any: its ramp days follow its end. Two sick
        entries never overlap, so the one that started last ended last."""
        ended = [d for d in self._store.disruptions() if d.mode is SICK and d.ends_on]
        return max(ended, key=lambda d: d.starts_on, default=None)

    def eased(self, entry: Disruption) -> frozenset[int]:
        """The ids of the runs that the ramp after the entry eased and left planned."""
        return frozenset(
            c.after.id
            for row in self._store.rule_rows(entry.id or 0)
            for c in row.changes
            if c.before is not None and c.after is not None and c.after.id is not None
            if c.before.state is SessionState.PLANNED and c.after.state is SessionState.PLANNED
        )

    def days(self, entry: Disruption) -> int:
        """The days of the sick entry, to its end or to today while it is open."""
        return ((entry.ends_on or self._today()) - entry.starts_on).days + 1

    def preview(self, starts_on: date) -> tuple[AdjustedSession, ...]:
        """What `start` would skip now. It never writes. Raise as `start`."""
        return self._skips(starts_on, self._today())[2]

    def start(self, starts_on: date) -> SavedDisruption:
        """Log sick from `starts_on`, and skip the open sessions from then to today, in one
        transaction. A new plan that waits or a running build does not stop it.

        Raise `InvalidDisruptionError` with the sentence of the first problem, and
        `DisruptionRefusedError` when the skips would break a guardrail or the plan changed
        meanwhile. Then nothing is stored."""
        today = self._today()
        entry, plan, changes = self._skips(starts_on, today)
        if plan is None:
            return self._store.start_sick(entry, None, (), "", today=today, at=self._now())
        reason = rule_reason(entry, changes, 0) if changes else ""
        try:
            return self._store.start_sick(
                entry, plan.id, changes, reason, today=today, at=self._now()
            )
        except PlanChangedError:
            raise DisruptionRefusedError(SICK_CHANGED) from None

    def skip_days(self) -> None:
        """Skip the open sessions of the open sick entry up to today, the days of a downtime
        included. With nothing to skip it writes nothing, so a second run the same day changes
        nothing. A session that the runner forced onto a sick day stays. A refusal is logged, and
        the next run tries again."""
        today, disruptions = self._today(), self._store.disruptions()
        entry, plan = open_entry(disruptions), self._plans.active()
        if entry is None or entry.id is None or plan is None:
            return
        changes = sick_changes(plan, entry, today)
        if changes:
            forced = forced_sessions(self._store.later(0))
            changes = tuple(
                c for c in changes if c.before and (c.before.id, c.before.on) not in forced
            )
        if not changes:
            return
        try:
            self._check(plan, changes, as_of(disruptions, today), SICK_BREAKS)
            self._store.skip_sick(
                entry.id,
                plan.id,
                changes,
                rule_reason(entry, changes, 0),
                today=today,
                at=self._now(),
            )
        except (DisruptionRefusedError, PlanChangedError) as error:
            logger.warning("The sick days were not skipped: %s", error or "the plan changed")

    def ramp(self) -> Ramp:
        """What `well` would write: the ramp of the next days. It never writes. Raise as
        `well`."""
        return self._ramp(self._open(), self._today())[1]

    def well(self) -> WellAgain:
        """End the open sick entry today, and write the ramp, in one transaction. There is no
        ramp in a recovery block, which is a ramp already, with no active plan or no pace zones,
        or with no open run in the next days. When the ramp would break a guardrail, there is no
        ramp either, and `Ramp.refused` says why.

        Raise `DisruptionNotFoundError` with no open entry, and `DisruptionRefusedError` when the
        plan changed meanwhile."""
        entry, today = self._open(), self._today()
        plan, ramp = self._ramp(entry, today)
        ended = replace(entry, ends_on=today)
        reason = ramp_reason(ended, ramp) if ramp.changes else ""
        try:
            saved = self._store.end_sick(
                entry.id or 0,
                None if plan is None else plan.id,
                ramp.changes,
                reason,
                today=today,
                at=self._now(),
            )
        except PlanChangedError:
            raise DisruptionRefusedError(SICK_CHANGED) from None
        return WellAgain(saved.disruption, ramp)

    def _skips(
        self, starts_on: date, today: date
    ) -> tuple[Disruption, Plan | None, tuple[AdjustedSession, ...]]:
        """The new entry, the active plan and the skips of the days so far, checked."""
        others = self._store.disruptions()
        entry = check_sick(starts_on, others, today)
        plan = self._plans.active()
        if plan is None:
            return entry, None, ()
        changes = sick_changes(plan, entry, today)
        self._check(plan, changes, as_of((*others, entry), today), SICK_BREAKS)
        return entry, plan, changes

    def _open(self) -> Disruption:
        entry = self.current()
        if entry is None:
            raise DisruptionNotFoundError
        return entry

    def _ramp(self, entry: Disruption, today: date) -> tuple[Plan | None, Ramp]:
        """The active plan and the ramp after the entry ends today, checked."""
        plan, ended = self._plans.active(), replace(entry, ends_on=today)
        if plan is None:
            return None, Ramp((), 0.0, 0.0)
        zones = self._zones.current()
        if plan.kind is PlanKind.RECOVERY or zones is None:
            refused = RAMP_RECOVERY if plan.kind is PlanKind.RECOVERY else RAMP_NO_ZONES
            return plan, Ramp((), ramp_level(plan, ended), 0.0, refused=refused)
        others = as_of([d for d in self._store.disruptions() if d.id != entry.id], today)
        unit = self._settings.units().distance
        ramp = ramp_changes(plan, ended, others, unit, today)
        # Each eased run also holds the limits of the open niggles.
        niggles = self._niggles.niggles()
        eased = (
            replace(c, after=c.after and niggled(c.after, niggles, zones, unit))
            for c in ramp.changes
        )
        ramp = replace(ramp, changes=tuple(eased))
        try:
            self._check(plan, ramp.changes, (*others, ended), RAMP_BREAKS)
        except DisruptionRefusedError as error:
            # The runner can always mark well again: the entry ends with no ramp.
            logger.warning("Well again writes no ramp: %s", error)
            return plan, Ramp((), ramp.level_m, 0.0, refused=str(error))
        return plan, ramp

    def _check(
        self,
        plan: Plan,
        changes: Sequence[AdjustedSession],
        disruptions: Sequence[Disruption],
        sentence: str,
    ) -> None:
        """Refuse changes that add a guardrail failure (ADR 3), with the disruptions as of
        today in the context. With no pace zones there is no check."""
        zones = self._zones.current()
        if zones is None or not changes:
            return
        context = stored_context(
            self._settings,
            plan,
            zones,
            disruptions=disruptions,
            niggles=self._niggles.niggles(),
        )
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        failures = added_failures(before, _written(before, changes), context)
        if failures:
            failure = failures[0]
            week = "" if failure.week is None else f" in week {failure.week}"
            rule = failure.guardrail.replace("_", " ")
            raise DisruptionRefusedError(sentence.format(rule=rule, week=week))


def _written(proposal: Proposal, changes: Sequence[AdjustedSession]) -> Proposal:
    """The proposal with each session of `changes` in its after, by id."""
    after = {c.after.id: c.after for c in changes if c.after is not None}
    runs = tuple(
        a if isinstance(a := after.get(s.id), RunSession) else s for s in proposal.sessions
    )
    lifts = tuple(
        a if isinstance(a := after.get(s.id), LiftingSession) else s for s in proposal.lifts
    )
    return replace(proposal, sessions=runs, lifts=lifts)
