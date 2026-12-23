from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Protocol

from run_app.adjustments import (
    added_failures,
    change_possible,
    later_change,
    movable_sessions,
    run_clash,
)
from run_app.carry import carried_run, carry_end, last_carry_day, lost_runs
from run_app.disruptions import (
    ENDED,
    as_of,
    check_draft,
    disrupted_day,
    kept_in_range,
    nearby,
    planned_again,
    proposes,
    restore_changes,
    rule_changes,
    rule_reason,
    standing_changes,
)
from run_app.errors import DisruptionNotFoundError, DisruptionRefusedError, PlanChangedError
from run_app.guardrails import check
from run_app.managers.adjustments import undo_later
from run_app.managers.originals import BY_HAND, rolled_chain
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
    BuildState,
    DeletedDisruption,
    Disruption,
    DisruptionMode,
    DisruptionPreview,
    DisruptionState,
    DisruptionSummary,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    PlanSession,
    Proposal,
    SavedDisruption,
    SessionState,
)
from run_app.niggles import niggled

PENDING = "A new plan waits for your approval. Approve or reject it first."
BUILDING = "A plan build is running. Try again when it ends."
NO_ZONES = "Log a race or time trial first. Your pace zones come from it."
CHANGED = "The plan changed while you edited. Nothing changed. Try again."
RESTORE_RUN_ON_RUN = "A run would go back to {day}, which has another run now. Nothing changed."
BREAKS = "The disruption would break {rule}{week}. Nothing changed."
RESTORE_BREAKS = "Putting the sessions back would break {rule}{week}. Nothing changed."
HAS_STARTED = "This disruption has started. Move its end date to end it early."
SICK_ENTRY = "Mark well again from the sick entry."
CARRY_CHANGED = "The carried run of this disruption changed since. {later}"
CARRY_DONE = "The carried run of this disruption is done or missed. Nothing changed."


@dataclass(frozen=True)
class _Ruled:
    """What a save writes: `writes` from the sessions as they are to `final`, and `logged` from
    before any rule to the rules, with the sessions in the range that stay. `moved` is false for
    an edit of the reason alone, which changes no session."""

    plan: Plan | None
    cleaned: Disruption
    moved: bool
    final: Plan | None = None
    writes: tuple[AdjustedSession, ...] = ()
    logged: tuple[AdjustedSession, ...] = ()
    kept: tuple[PlanSession, ...] = ()


class DisruptionStore(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, by start date."""
        ...

    def get(self, disruption_id: int) -> Disruption | None: ...

    def save_row(self, disruption: Disruption, at: datetime) -> Disruption:
        """Store the disruption alone, with no plan to change. Raise `InvalidDisruptionError`
        when it overlaps another one."""
        ...

    def rule_rows(self, disruption_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of its rule changes."""
        ...

    def proposal_of(self, disruption_id: int) -> Adjustment | None:
        """Its newest proposal row."""
        ...

    def carry_of(self, disruption_id: int) -> Adjustment | None:
        """The applied log row of its carried run. None with none, or once it is undone."""
        ...

    def later(self, adjustment_id: int) -> tuple[Adjustment, ...]:
        """The log rows after the row, newest first."""
        ...

    def save(  # noqa: PLR0913 - the disruption, its plan and writes, the log row and the time
        self,
        disruption: Disruption,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        logged: Sequence[AdjustedSession] | None = None,
        propose: bool,
        at: datetime,
    ) -> SavedDisruption:
        """Store the disruption, its rule changes and their log row (`logged`, by default
        `writes`) in one transaction, and with `propose` its running proposal row, unless one has
        its key. An edit of the dates or the mode undoes its old rule rows and the row of its
        carried run, and ends its waiting proposal. Raise `PlanChangedError`, and write nothing,
        when the plan or a session changed."""
        ...

    def delete(
        self, disruption_id: int, plan_id: int | None, writes: Sequence[AdjustedSession]
    ) -> None:
        """Delete the disruption, write `writes`, undo its rule rows and the row of its carried
        run, and end its waiting proposal, in one transaction. Raise `DisruptionNotFoundError`,
        or `PlanChangedError`."""
        ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...

    def get(self, plan_id: int) -> Plan | None: ...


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
        niggles: NiggleSource = NO_DISRUPTIONS,
    ) -> None:
        self._store = store
        self._plans = plans
        self._builds = builds
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now
        self._niggles = niggles

    def list(self) -> tuple[Disruption, ...]:
        return self._store.disruptions()

    def summaries(self) -> tuple[DisruptionSummary, ...]:
        """Each disruption, by start date, with its state, its counts and its newest proposal:
        the page reads them, and polls a running proposal through the adjustment log."""
        today = self._today()
        return tuple(_summary(d, today, self._store) for d in self._store.disruptions())

    def preview(self, draft: Disruption, editing_id: int | None = None) -> DisruptionPreview:
        """Each change that `add`, or `edit` of `editing_id`, would make, and the sessions in the
        range that stay. An edit shows each session from as it is now to as the new rules leave
        it, the sessions that come back included. It never writes and never calls Claude. Raise
        as `add` and `edit`."""
        r = self._ruled(draft, None if editing_id is None else self._stored(editing_id))
        proposes = r.moved and self._proposes(r.final, r.cleaned)
        empty = r.moved and not r.logged and not r.kept
        return DisruptionPreview(r.writes, r.kept, proposes, empty=empty)

    def add(self, draft: Disruption) -> SavedDisruption:
        """Save a new disruption and its rule changes, in one transaction.

        Raise `InvalidDisruptionError` with the sentence of the first problem of the draft, and
        `DisruptionRefusedError` while a new plan waits or a build runs, with no pace zones, when
        the changes would break a guardrail, or when the plan changed meanwhile. Then nothing
        is stored."""
        return self._save(self._ruled(draft, None))

    def edit(self, disruption_id: int, draft: Disruption) -> SavedDisruption:
        """Change a disruption, in one transaction. A new reason changes nothing else. New dates
        or a new mode put back the sessions that its rules changed, from today on, as `delete`
        does, then apply the new rules, take the next revision, end its waiting proposal and
        may start a new one. The past days of a started disruption stay as they are. Its carried
        run ends too: the easy run comes back first, so that one run is never in the plan twice.

        Raise `DisruptionNotFoundError`, and as `add`."""
        return self._save(self._ruled(draft, self._stored(disruption_id)))

    def delete(self, disruption_id: int) -> DeletedDisruption:
        """Delete a disruption that has not started, in one transaction: each session that its
        rules changed and that is still as they left it comes back as it was, the easy run comes
        back in the place of its carried run, and its waiting proposal ends. Claude's approved
        changes near it stay. It never calls Claude.

        Raise `DisruptionNotFoundError`, and `DisruptionRefusedError` for a started one, as
        `add` does, when a later change touched its carried run, or when putting the sessions
        back would break a guardrail."""
        stored, today = self._stored(disruption_id), self._today()
        if stored.ends_on is not None and stored.ends_on < today:
            raise DisruptionRefusedError(ENDED)
        if stored.starts_on <= today:
            raise DisruptionRefusedError(HAS_STARTED)
        plan, zones = ready(self._plans, self._builds, self._zones)
        if plan is None or zones is None:
            self._store.delete(disruption_id, None, ())
            return DeletedDisruption(0, 0)
        rows = self._store.rule_rows(disruption_id)
        restored, kept = restore_changes(
            plan, rows, stored, today, rolled_from=self._rolled_from(plan)
        )
        ended = self._carry_end(plan, stored)
        restored = (*restored, *ended)
        ruled = self._niggled(restored, zones)
        # A session that the limits of an open niggle leave as it is now stays as it is.
        kept, restored = kept + len(restored) - len(ruled), ruled
        others = as_of([d for d in self._store.disruptions() if d.id != disruption_id], today)
        _no_run_on_run(plan, restored)
        self._check(written(plan, ended), zones, restored, others, RESTORE_BREAKS, own=None)
        try:
            self._store.delete(disruption_id, plan.id, restored)
        except PlanChangedError:
            raise DisruptionRefusedError(CHANGED) from None
        return DeletedDisruption(len(restored), kept)

    def _stored(self, disruption_id: int) -> Disruption:
        """The stored disruption that the runner edits or deletes here. Raise
        `DisruptionNotFoundError`, and `DisruptionRefusedError` for one of another entry."""
        stored = self._store.get(disruption_id)
        if stored is None:
            raise DisruptionNotFoundError
        if not by_hand(stored):
            raise DisruptionRefusedError(SICK_ENTRY)
        return stored

    def _save(self, r: _Ruled) -> SavedDisruption:
        at = self._now()
        if r.plan is None or not r.moved:
            return SavedDisruption(self._store.save_row(r.cleaned, at), None, None)
        reason = rule_reason(r.cleaned, r.logged, len(r.kept))
        propose = self._proposes(r.final, r.cleaned)
        try:
            return self._store.save(
                r.cleaned, r.plan.id, r.writes, reason, logged=r.logged, propose=propose, at=at
            )
        except PlanChangedError:
            raise DisruptionRefusedError(CHANGED) from None

    def _rolled_from(self, plan: Plan) -> frozenset[int]:
        """The ids of the plans that the plan rolled from."""
        return frozenset(p.id for p in rolled_chain(plan, self._plans))

    def _proposes(self, plan: Plan | None, disruption: Disruption) -> bool:
        """Whether Claude proposes the weeks near the disruption after the save: it lasts long
        enough, the plan is not a recovery block, and a session near it can move or change.
        Then `AdjustmentManager.propose_near_disruption` runs the saved proposal row."""
        if plan is None or not proposes(disruption) or plan.kind is PlanKind.RECOVERY:
            return False
        today = self._today()
        ranges = as_of(
            (*(d for d in self._store.disruptions() if d.id != disruption.id), disruption), today
        )
        movable = nearby(movable_sessions(plan, today, None), disruption, ranges)
        return change_possible(movable, today)

    def _carry_end(self, plan: Plan, disruption: Disruption) -> tuple[AdjustedSession, ...]:
        """The easy run back in the place of the disruption's carried run, or none with no carried
        run in the plan. Raise `DisruptionRefusedError` when the carried run is done or a later
        change touched it, with the change to undo first."""
        row = self._store.carry_of(disruption.id or 0)
        run = None if row is None else carried_run(plan, row)
        if row is None or run is None:
            return ()
        back = carry_end(run, row)
        if back is not None:
            return (back,)
        carried = row.changes[0].after
        changed = {
            (plan_id, s.id)
            for plan_id, s in ((row.plan_id, carried), (plan.id, run))
            if s is not None and s.id is not None
        }
        blocker = later_change(changed, self._store.later(row.id))
        if blocker is None:
            raise DisruptionRefusedError(CARRY_DONE)
        later = undo_later(blocker, self._store.disruptions())
        raise DisruptionRefusedError(CARRY_CHANGED.format(later=later))

    def _ruled(self, draft: Disruption, editing: Disruption | None) -> _Ruled:
        """What saving the draft writes, after every check. An edit first puts back the sessions
        that the stored disruption's rules changed, from today or its start on."""
        today, active = self._today(), self._plans.active()
        others = [d for d in self._store.disruptions() if editing is None or d.id != editing.id]
        event = None if active is None else active.event
        cleaned = check_draft(draft, others, event, today, editing=editing)
        if editing is not None:
            cleaned = replace(cleaned, id=editing.id, revision=editing.revision)
        moved = editing is None or _moved(editing, cleaned)
        plan, zones = ready(self._plans, self._builds, self._zones)
        if plan is None or zones is None:
            return _Ruled(None, cleaned, moved)
        if not moved:
            kept = kept_in_range(plan, cleaned, today)
            return _Ruled(plan, cleaned, moved, final=plan, kept=kept)
        restored: tuple[AdjustedSession, ...] = ()
        ended: tuple[AdjustedSession, ...] = ()
        past: tuple[AdjustedSession, ...] = ()
        if editing is not None:
            rows = self._store.rule_rows(editing.id or 0)
            from_day = max(today, editing.starts_on)
            rolled_from = self._rolled_from(plan)
            restored, _ = restore_changes(plan, rows, editing, from_day, rolled_from=rolled_from)
            # A session that a sick entry skipped today stays skipped: the sick entry wins.
            sick = [d for d in as_of(others, today) if d.mode is DisruptionMode.SICK]
            restored = tuple(
                c
                for c in restored
                if c.before is None
                or c.before.state is not SessionState.SKIPPED
                or not disrupted_day(c.before.on, sick)
            )
            # Nothing writes the changes that still hold: a session linked or missed since stays.
            past = standing_changes(plan, rows, from_day, rolled_from=rolled_from)
            ended = self._carry_end(plan, editing)
            restored = (*restored, *ended)
        restored = self._niggled(restored, zones)
        base = written(plan, restored)
        unit = self._settings.units().distance
        new = rule_changes(base, cleaned, zones, unit, today)
        logged = (*past, *new)
        final = written(base, new)
        now = {s.id: s for s in (*plan.sessions, *plan.lifts)}
        writes = tuple(
            AdjustedSession(now[s.id], s)
            for s in sorted((*final.sessions, *final.lifts), key=lambda s: s.on)
            if s != now[s.id]
        )
        _no_run_on_run(plan, writes)
        self._check(written(plan, ended), zones, writes, as_of(others, today), BREAKS, own=cleaned)
        kept = kept_in_range(base, cleaned, today)
        return _Ruled(plan, cleaned, moved, final, writes, logged, kept)

    def _niggled(
        self, restored: Sequence[AdjustedSession], zones: PaceZones
    ) -> tuple[AdjustedSession, ...]:
        """The sessions that come back, each within the limits of the open niggles, as a build
        would rule them: the runner can always delete or edit a disruption. A session that the
        limits leave as it is now does not change."""
        niggles, unit = self._niggles.niggles(), self._settings.units().distance
        ruled = (
            replace(c, after=niggled(c.after, niggles, zones, unit)) if c.after else c
            for c in restored
        )
        return tuple(c for c in ruled if c.after != c.before)

    def _check(  # noqa: PLR0913 - the plan, its changes, the ranges and the sentence
        self,
        plan: Plan,
        zones: PaceZones,
        changes: Sequence[AdjustedSession],
        others: Sequence[Disruption],
        sentence: str,
        *,
        own: Disruption | None,
    ) -> None:
        """Refuse changes that add a guardrail failure (ADR 3), with the `others` disruptions
        and the saved one, `own`, in the context. A failure of a rule in a week that the plan
        already breaks without `own` is not the disruption's: its rules or their restore may
        only change its detail. `plan` has no carried run of the disruption: a week that needs
        it was short before the carry too. A new failure, for example of a session moved since
        next to one that comes back, still refuses."""
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        after = written(before, changes)
        context = stored_context(
            self._settings,
            plan,
            zones,
            disruptions=others if own is None else (*others, own),
            niggles=self._niggles.niggles(),
        )
        had = {
            (f.guardrail, f.week)
            for f in check(before, replace(context, disruptions=tuple(others)))
        }
        failures = [
            f
            for f in added_failures(before, after, context)
            if f.week is None or (f.guardrail, f.week) not in had
        ]
        if failures:
            failure = failures[0]
            week = "" if failure.week is None else f" in week {failure.week}"
            rule = failure.guardrail.replace("_", " ")
            raise DisruptionRefusedError(sentence.format(rule=rule, week=week))


def ready(
    plans: PlanSource, builds: BuildSource, zones: PaceZoneSource
) -> tuple[Plan | None, PaceZones | None]:
    """The active plan and the pace zones. Refuse a change while a new plan waits or a build
    runs, or with an active plan and no pace zones."""
    if plans.pending() is not None:
        raise DisruptionRefusedError(PENDING)
    build = builds.latest()
    if build is not None and build.state is BuildState.RUNNING:
        raise DisruptionRefusedError(BUILDING)
    plan = plans.active()
    if plan is None:
        return None, None
    current = zones.current()
    if current is None:
        raise DisruptionRefusedError(NO_ZONES)
    return plan, current


def _summary(d: Disruption, today: date, store: DisruptionStore) -> DisruptionSummary:
    ends_on = today if d.ends_on is None else d.ends_on
    state = DisruptionState.CURRENT
    if today < d.starts_on:
        state = DisruptionState.UPCOMING
    elif ends_on < today:
        state = DisruptionState.ENDED
    rows = store.rule_rows(d.id or 0)
    after = [c.after for row in rows for c in row.changes if c.after]
    skipped = sum(s.state is SessionState.SKIPPED for s in after)
    days = (ends_on - d.starts_on).days + 1
    lost = lost_runs(rows) if by_hand(d) else ()
    carried = store.carry_of(d.id or 0)
    return DisruptionSummary(
        d,
        days,
        state,
        len(after) - skipped,
        skipped,
        store.proposal_of(d.id or 0),
        lost,
        can_carry=bool(lost) and carried is None and today <= last_carry_day(d),
        carried=carried,
    )


def by_hand(disruption: Disruption) -> bool:
    """Whether the runner edits and deletes the disruption here, not from its own entry."""
    return disruption.mode in BY_HAND


def _moved(old: Disruption, new: Disruption) -> bool:
    """Whether the dates or the mode changed."""
    return (old.starts_on, old.ends_on, old.mode) != (new.starts_on, new.ends_on, new.mode)


def written[P: (Plan, Proposal)](plan: P, changes: Sequence[AdjustedSession]) -> P:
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


def _no_run_on_run(plan: Plan, writes: Sequence[AdjustedSession]) -> None:
    """Refuse a restore that puts a skipped run back on a day with another run now."""
    for change in planned_again(writes):
        if change.after is not None and run_clash(plan, (change,)):
            on = change.after.on
            raise DisruptionRefusedError(RESTORE_RUN_ON_RUN.format(day=f"{on:%a %b} {on.day}"))
