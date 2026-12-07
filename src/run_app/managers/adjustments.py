import logging
import threading
import unicodedata
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import NoReturn, Protocol

from run_app.adjustments import (
    added_failures,
    apply_proposal,
    change_possible,
    changed_sessions,
    changed_weeks,
    classify,
    first_changed_day,
    hand_context,
    hand_move,
    held_ids,
    major_rules,
    movable_sessions,
    moved_plan,
    replay,
    rule_row,
    run_clash,
    undo_blocker,
    undo_of,
    undoable,
)
from run_app.disruptions import disrupted_day, nearby, proposal_key
from run_app.errors import (
    ActivityNotFoundError,
    AdjustmentNotFoundError,
    AdjustmentNotRunningError,
    AdjustmentNotUndoableError,
    AdjustmentNotWaitingError,
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    HandMoveRefusedError,
    InvalidMoveError,
    InvalidNoteError,
    InvalidProposalError,
    InvalidRequestError,
    InvalidUndoError,
    PlanChangedError,
    ProposalNotAppliedError,
    RequestRefusedError,
    UndoRefusedError,
)
from run_app.managers.claude import CALLS_WINDOW, CallCounter
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    NOT_LOGGED_IN,
    DisruptionSource,
    PaceZoneSource,
    SettingsSource,
    plan_context,
)
from run_app.managers.review import RUN_SPORTS, ActivityLookup, HeartRateZoneLookup
from run_app.models import (
    ActivityCheck,
    ActivityType,
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentLog,
    AdjustmentProposal,
    AdjustmentRequest,
    AdjustmentStatus,
    BuildState,
    Disruption,
    DisruptionMode,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    MajorRule,
    MoveProblem,
    Niggle,
    NoCheck,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    PlanSession,
    Proposal,
    RejectOutcome,
    ReviewLap,
    RunSession,
    RunType,
    SessionCheck,
    SyncHistory,
    Trigger,
    TriggerKind,
    Undo,
    UndoProblem,
    WeekChange,
)
from run_app.plan import MAX_TRIES
from run_app.trigger_limits import LATE_UPLOAD_HOUR, LOOKBACK_DAYS
from run_app.triggers import (
    AVERAGE_RUNS,
    activity_key,
    fired_triggers,
    not_measured,
    session_check,
)

NOTHING_MOVES = "No session can move or change after today."
HELD = "A waiting proposal holds the sessions that could change."
NO_VALID = f"No valid adjustment after {MAX_TRIES} tries. The plan did not change."
PLAN_CHANGED = "The plan changed while Claude answered. Nothing changed."
REPLACED = "Another plan became active. Nothing changed."
EXPIRED = "The proposal waited past its first changed day. Nothing changed."
SUGGESTION_EXPIRED = "The suggestion was not accepted before its day. Nothing changed."
SUGGESTION_NOTE = "A suggestion takes no note. Dismiss it, or accept it."
STALE = "The plan changed since the proposal. Nothing changed."
NO_ZONES = "No pace zones. Nothing changed."
NOTE_MAX = 300
"""The most characters of the runner's note with a reject."""
RESTARTED = "The app restarted during the adjustment."
UNEXPECTED = "Something went wrong during the adjustment. Nothing changed."
UNDO_REPLACED = "Another plan is active since this adjustment. Nothing changed."
UNDO_HELD = "A waiting proposal holds these sessions. Approve or reject it first."
UNDO_STALE = "The plan changed since the adjustment. Nothing changed."
UNDO_DISRUPTION = "A disruption changed the same sessions. Edit or delete it first."
UNDO_SICK = "Sick days changed the same sessions."
UNDO_NIGGLE = "A niggle changed the same sessions. Update or resolve the niggle instead."
UNDO_PROBLEMS = {
    UndoProblem.PAST_DAY: "A session would go back to a day that has passed. Nothing changed.",
    UndoProblem.NOTHING_LEFT: (
        "Each session of this adjustment is done or its day has passed. Nothing changed."
    ),
    UndoProblem.RUN_ON_RUN: (
        "A run would go back to a day that has another run now. Nothing changed."
    ),
}
BUSY = "Another request was running, so the note started no new proposal. Ask again when it ends."
REQUEST_MAX = 300
"""The most characters of the runner's request, as of a note."""
NO_PLAN = "There is no active plan to adjust."
RECOVERY = "A recovery block takes no adjustment."
PENDING = "A new plan waits for your approval. Approve or reject it first."
BUILDING = "A plan build is running. Ask again when it ends."
NO_CHANGE = (
    "Claude made no change: {reason} To change the shape of the plan, for example longer long "
    "runs, use Change plan on the Plan page."
)
CANCELLED_TEXT = "You cancelled the request. Nothing changed."
NOT_A_REQUEST = "Only a request can be cancelled."
WAITS = "The proposal waits for your approval. Reject it if you do not want it."
MOVE_NO_PLAN = "The plan has no session that can move."
MOVE_DISRUPTED = (
    "A disruption rules this session, so it cannot move. Edit or delete the disruption first."
)
MOVE_SICK = "Sick days rule this session, so it cannot move."
MOVE_HELD = "A waiting proposal holds this session. Approve or reject it first."
MOVE_STALE = "The plan changed since the page loaded. Nothing changed."
MOVE_PROBLEMS = {
    MoveProblem.RACE: "A tune-up race is a fixed session. It cannot move.",
    MoveProblem.DONE: "Only a planned session can move. A done, missed or skipped one stays.",
    MoveProblem.PAST_SESSION: "A session before today cannot move.",
    MoveProblem.PAST_DAY: "A session cannot move to a day before today.",
    MoveProblem.OTHER_WEEK: "A session can only move to another day of its own week.",
    MoveProblem.SAME_DAY: "The session is already on that day.",
    MoveProblem.RUN_ON_RUN: "{day} already has a run.",
}
"""The sentence of each refused move by hand. `{day}` is the weekday of the new day."""
DISRUPTION_GONE = "The disruption changed or was removed. Nothing changed."

logger = logging.getLogger(__name__)


class AdjustmentProposer(Protocol):
    def propose_adjustment(self, request: AdjustmentRequest) -> AdjustmentProposal:
        """Ask Claude for moves of the numbered sessions.

        Raise `InvalidProposalError` when the answer does not fit the schema,
        `ClaudeNotLoggedInError` when the CLI has no login, and `ClaudeUnavailableError` when
        Claude cannot answer.
        """
        ...


class AdjustmentStore(Protocol):
    def start(self, trigger: Trigger, plan_id: int, at: datetime) -> int | None:
        """Store a running adjustment for the trigger's cause. None when the cause has one."""
        ...

    def start_request(self, plan_id: int, on: date, text: str, at: datetime) -> int:
        """Store the runner's request as a running adjustment, with the text as its note. Raise
        `RequestRunningError`, and write nothing, while a request runs."""
        ...

    def end_running(self, adjustment_id: int, status: AdjustmentStatus, reason: str) -> bool:
        """End the adjustment only while it runs. False when it no longer runs."""
        ...

    def taken(self, keys: Collection[str]) -> frozenset[str]: ...

    def add_try(self, adjustment_id: int, failures: Sequence[GuardrailFailure]) -> None:
        """Count one more call to Claude, and keep the failures of its answer."""
        ...

    def finish(
        self,
        adjustment_id: int,
        status: AdjustmentStatus,
        reason: str,
        kind: AdjustmentKind | None = None,
    ) -> None: ...

    def apply(
        self,
        adjustment_id: int,
        plan_id: int,
        changes: Sequence[AdjustedSession],
        kind: AdjustmentKind,
        reason: str,
    ) -> None:
        """Move the sessions in place and mark the adjustment applied, in one transaction.
        Raise `PlanChangedError`, and write nothing, when the plan or a session changed."""
        ...

    def wait(
        self,
        adjustment_id: int,
        changes: Sequence[AdjustedSession],
        weeks: Sequence[WeekChange],
        rules: Collection[MajorRule],
        reason: str,
    ) -> None:
        """Log a major result as waiting for approval. It never writes a session or a week."""
        ...

    def waiting(self) -> tuple[Adjustment, ...]:
        """The waiting adjustments of every plan, oldest first."""
        ...

    def active_waiting(self) -> tuple[Adjustment, ...]:
        """The waiting adjustments of the active plan, oldest first."""
        ...

    def end_waiting(self, adjustment_id: int, status: AdjustmentStatus, reason: str) -> bool:
        """End the adjustment only while it waits. False when it no longer waits."""
        ...

    def get(self, adjustment_id: int) -> Adjustment | None: ...

    def approve(self, adjustment_id: int) -> None:
        """Write the stored change of a waiting adjustment in place, and mark it approved, in one
        transaction. Raise `PlanChangedError`, and write nothing, when the plan, a session or a
        week is not as the change stored it; `AdjustmentNotWaitingError` when it no longer
        waits."""
        ...

    def reject(self, adjustment_id: int, note: str | None, at: datetime, busy: str) -> int | None:
        """Log a waiting adjustment as rejected with the note, and with a note start the one
        adjustment that answers it, running. Give its id. While a request runs, the follow-up of
        a request is skipped at once, with `busy`. Raise `AdjustmentNotFoundError` or
        `AdjustmentNotWaitingError`. The plan never changes."""
        ...

    def undo(self, adjustment_id: int, undo: Undo, reason: str, at: datetime, today: date) -> int:
        """Write the undo in place, log the adjustment as undone and add the undo's own row, in
        one transaction, and give its id. Raise `AdjustmentNotFoundError`,
        `AdjustmentNotUndoableError`, or `PlanChangedError`, and write nothing, when a check of
        the undo fails in the transaction."""
        ...

    def move(self, plan_id: int, change: AdjustedSession, reason: str, at: datetime) -> int:
        """Move one session by hand and log the move as its own applied minor row, in one
        transaction, and give its id. Raise `PlanChangedError`, and write nothing, when the plan
        is not active, the session is not as before, a waiting proposal holds it, or another
        run is on a run's new day."""
        ...

    def list(self) -> tuple[Adjustment, ...]: ...

    def by_key(self, key: str) -> Adjustment | None: ...

    def abandon_running(self, error: str) -> None: ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...


class BuildSource(Protocol):
    def latest(self) -> PlanBuild | None: ...


class SyncHistorySource(Protocol):
    def history(self) -> SyncHistory: ...


class RepSource(Protocol):
    def stored_reps(self, session: RunSession) -> tuple[ReviewLap, ...] | None:
        """The scored reps of the session's stored activity file. None with no stored file. It
        never downloads."""
        ...


class AdjustmentManager:
    """Check the triggers of the active plan, and adjust it when one fires.

    Each cause starts one adjustment at most: its row is stored before the first call to Claude,
    and a cause with a row never fires again. Claude proposes moves and edits, 3 tries at most. A
    minor result that adds no guardrail failure applies at once, with no approval. A major one
    waits for the runner, and no other adjustment changes its sessions meanwhile. Any failure
    leaves the plan as it was, and the log shows why.
    """

    def __init__(  # noqa: PLR0913 - a check reads from each of them
        self,
        proposer: AdjustmentProposer,
        store: AdjustmentStore,
        plans: PlanSource,
        *,
        builds: BuildSource,
        syncs: SyncHistorySource,
        reps: RepSource,
        activities: ActivityLookup,
        hr_zones: HeartRateZoneLookup,
        zones: PaceZoneSource,
        settings: SettingsSource,
        calls: CallCounter,
        local_now: Callable[[], datetime],
        now: Callable[[], datetime],
        disruptions: DisruptionSource = NO_DISRUPTIONS,
    ) -> None:
        self._proposer = proposer
        self._store = store
        self._plans = plans
        self._builds = builds
        self._syncs = syncs
        self._reps = reps
        self._activities = activities
        self._hr_zones = hr_zones
        self._zones = zones
        self._settings = settings
        self._calls = calls
        self._local_now = local_now
        self._now = now
        self._disruptions = disruptions
        self._lock = threading.Lock()
        self._started = False
        self._synced: datetime | None = None
        self._day_checked: date | None = None

    def disruptions(self) -> tuple[Disruption, ...]:
        """The disruptions, to name the disruption of a row in the log and on its card."""
        return self._disruptions.disruptions()

    def log(self) -> AdjustmentLog:
        """The adjustments, newest first, and the calls to Claude in the last 7 days."""
        calls = self._calls.calls_since(self._now() - CALLS_WINDOW)
        plan = self._plans.active()
        return AdjustmentLog(self._store.list(), calls, None if plan is None else plan.id)

    def waiting(self) -> tuple[Adjustment, ...]:
        """The proposals of the active plan that wait for approval, oldest first, from one
        query. A proposal whose first changed day has come is left out: approve refuses it, and
        the next check ends it."""
        today = self._local_now().date()
        return tuple(r for r in self._store.active_waiting() if first_changed_day(r) > today)

    def get(self, adjustment_id: int) -> Adjustment:
        """One adjustment, for the runner's request that the web polls. It never calls Claude.

        Raise `AdjustmentNotFoundError`."""
        row = self._store.get(adjustment_id)
        if row is None:
            raise AdjustmentNotFoundError
        return row

    def approve(self, adjustment_id: int) -> Adjustment:
        """Apply exactly the changes of a waiting proposal, after the runner's approval. It does
        not wait for a check, which holds the lock during calls to Claude: the store's
        transaction checks each session and week again.

        Raise `AdjustmentNotFoundError`, `AdjustmentNotWaitingError`, or
        `ProposalNotAppliedError` with a sentence for the runner when another plan is active,
        the first changed day has come, the plan changed since, or a guardrail now fails. Then
        the proposal ends as failed, and the plan stays as it was. With no pace zones it is
        refused the same way but keeps waiting.
        """
        row = self._store.get(adjustment_id)
        if row is None:
            raise AdjustmentNotFoundError
        if row.status is not AdjustmentStatus.WAITING:
            raise AdjustmentNotWaitingError
        plan, zones = self._plans.active(), self._zones.current()
        if plan is None or plan.id != row.plan_id:
            self._refuse(row, REPLACED)
        if first_changed_day(row) <= self._local_now().date():
            self._refuse(row, _expired(row))
        if zones is None:
            # The runner can set the zones and approve again.
            raise ProposalNotAppliedError(NO_ZONES)
        try:
            after = replay(plan, row.changes, row.weeks)
        except PlanChangedError:
            self._refuse(row, STALE)
        if run_clash(plan, row.changes):
            self._refuse(row, STALE)
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        failures = added_failures(before, after, self._context(plan, zones))
        if failures:
            self._refuse(row, _breaks(failures[0]))
        try:
            self._store.approve(adjustment_id)
        except PlanChangedError:
            self._refuse(row, STALE)
        approved = self._store.get(adjustment_id)
        return replace(row, status=AdjustmentStatus.APPROVED) if approved is None else approved

    def reject(self, adjustment_id: int, note: str | None) -> RejectOutcome:
        """Reject a waiting proposal: the plan stays as it was. A note, cleaned, starts one new
        proposal that reads it: run `propose_again` with the follow-up id. Each note starts one,
        so a double submit starts one. It does not wait for a check.

        Raise `AdjustmentNotFoundError`, `AdjustmentNotWaitingError`, `InvalidNoteError` for
        a note over `NOTE_MAX` characters, or `ProposalNotAppliedError`, as `approve`, when
        another plan is active or the first changed day has come: then the proposal ends as
        failed and no new one starts. A suggestion is dismissed with no note: a note gives
        `RequestRefusedError`, and it keeps waiting."""
        cleaned = clean_note(note)
        row = self._store.get(adjustment_id)
        if row is None:
            raise AdjustmentNotFoundError
        if row.status is not AdjustmentStatus.WAITING:
            raise AdjustmentNotWaitingError
        if row.trigger is TriggerKind.HEALTH and cleaned is not None:
            # A note would ask Claude for a new proposal: a suggestion never calls Claude.
            raise RequestRefusedError(SUGGESTION_NOTE)
        plan = self._plans.active()
        if plan is None or plan.id != row.plan_id:
            self._refuse(row, REPLACED)
        if first_changed_day(row) <= self._local_now().date():
            self._refuse(row, _expired(row))
        follow_up_id = self._store.reject(adjustment_id, cleaned, self._now(), BUSY)
        rejected = self._store.get(adjustment_id)
        if rejected is None:
            raise AdjustmentNotFoundError
        return RejectOutcome(rejected, follow_up_id)

    def undo(self, adjustment_id: int) -> Adjustment:
        """Put the sessions of an applied or approved adjustment back as they were before it,
        and give the undo's own row. A session done, linked or marked since, or whose day has
        passed, stays. The guardrails check the result, and the weekly template does not block
        a day that a session goes back to. It calls no Claude and, as `approve`,
        does not wait for a check: the store's transaction checks again.

        Raise `AdjustmentNotFoundError`, `AdjustmentNotUndoableError`, or `UndoRefusedError`
        with a sentence for the runner. A refused undo changes nothing and logs nothing."""
        row = self._store.get(adjustment_id)
        if row is None:
            raise AdjustmentNotFoundError
        if not undoable(row):
            raise AdjustmentNotUndoableError
        plan, undo, today = self._undo_of(row)
        zones = self._zones.current()
        if zones is None:
            raise UndoRefusedError(NO_ZONES)
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        after = replay(plan, undo.changes, undo.weeks)
        # An undo puts back days that the plan held: the weekly template does not block them.
        context = hand_context(self._context(plan, zones), undo.changes)
        failures = added_failures(before, after, context)
        if failures:
            raise UndoRefusedError(_undo_breaks(failures[0]))
        try:
            undo_id = self._store.undo(row.id, undo, _undo_reason(undo), self._now(), today)
        except PlanChangedError:
            raise UndoRefusedError(UNDO_STALE) from None
        undone = self._store.get(undo_id)
        if undone is None:
            raise AdjustmentNotFoundError
        return undone

    def move(self, session_id: int, from_on: date, on: date) -> Adjustment:
        """Move a run or lift of the active plan by hand from the day `from_on`, as the page
        showed it, to the day `on` of its own week, and give the log's row of the move: "Your
        change", applied and minor. A session that is no longer on `from_on` gives `MOVE_STALE`.
        The runner's choice of day skips the weekly template for that session; every other
        guardrail checks the result, the disruptions too. A session on a day in a disruption
        never moves: the disruption rules it.
        It calls no Claude and, as `approve`, does not wait for a check: the store's transaction
        checks again.

        Raise `SessionNotFoundError` when the plan has no such run or lift, or
        `HandMoveRefusedError` with a sentence for the runner. A refused move changes nothing
        and logs nothing."""
        plan = self._plans.active()
        if plan is None or plan.kind is PlanKind.RECOVERY:
            raise HandMoveRefusedError(MOVE_NO_PLAN)
        shown = next((s for s in (*plan.sessions, *plan.lifts) if s.id == session_id), None)
        if shown is not None and shown.on != from_on:
            raise HandMoveRefusedError(MOVE_STALE)
        disruptions = self._disruptions.disruptions()
        if shown is not None and disrupted_day(shown.on, disruptions):
            sick = [d for d in disruptions if d.mode is DisruptionMode.SICK]
            raise HandMoveRefusedError(
                MOVE_SICK if disrupted_day(shown.on, sick) else MOVE_DISRUPTED
            )
        try:
            change = hand_move(plan, session_id, on, self._local_now().date())
        except InvalidMoveError as error:
            sentence = MOVE_PROBLEMS[error.problem].format(day=f"{on:%A}")
            raise HandMoveRefusedError(sentence) from None
        if session_id in self._held(plan):
            raise HandMoveRefusedError(MOVE_HELD)
        zones = self._zones.current()
        if zones is None:
            raise HandMoveRefusedError(NO_ZONES)
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        context = hand_context(self._context(plan, zones, disruptions), (change,))
        failures = added_failures(before, moved_plan(plan, change), context)
        if failures:
            # A disruption is a hard input: its rule is the one to name.
            first = min(failures, key=lambda f: f.guardrail is not Guardrail.DISRUPTIONS)
            raise HandMoveRefusedError(_move_breaks(first))
        try:
            move_id = self._store.move(plan.id, change, _move_reason(change), self._now())
        except PlanChangedError:
            raise HandMoveRefusedError(MOVE_STALE) from None
        moved = self._store.get(move_id)
        if moved is None:
            raise AdjustmentNotFoundError
        return moved

    def _undo_of(self, row: Adjustment) -> tuple[Plan, Undo, date]:
        """The active plan, the undo of the row, and today. Raise `UndoRefusedError` when
        another plan is active, a later adjustment or a waiting proposal changed the same
        sessions, or the undo cannot put a session back."""
        plan = self._plans.active()
        if plan is None or plan.id != row.plan_id:
            raise UndoRefusedError(UNDO_REPLACED)
        later = [r for r in self._store.list() if r.id > row.id]
        blocker = undo_blocker(row, later, self._store.active_waiting())
        if blocker is not None:
            held = blocker.status is AdjustmentStatus.WAITING
            sentence = UNDO_HELD if held else _undo_later(blocker, self._disruptions.disruptions())
            raise UndoRefusedError(sentence)
        today = self._local_now().date()
        try:
            return plan, undo_of(plan, row, today), today
        except PlanChangedError:
            raise UndoRefusedError(UNDO_STALE) from None
        except InvalidUndoError as error:
            raise UndoRefusedError(UNDO_PROBLEMS[error.problem]) from None

    def propose_again(self, follow_up_id: int) -> None:
        """Ask Claude for one new proposal after a reject with a note, 3 tries at most, as for a
        trigger: a minor result applies, a major one waits. It runs in the background, beside no
        check. It never raises: an error fails the adjustment."""
        with self._lock:
            try:
                self._propose_again(follow_up_id)
            except Exception as error:  # noqa: BLE001 - it never raises, and logs no text
                _unexpected(follow_up_id, error)
                self._store.finish(follow_up_id, AdjustmentStatus.FAILED, UNEXPECTED)

    def _propose_again(self, follow_up_id: int) -> None:
        """A follow-up of a request has no trigger session: its prompt shows the root request,
        then the rejected changes and the note."""
        today = self._local_now().date()
        self._sweep(today)
        row = self._store.get(follow_up_id)
        if row is None or row.status is not AdjustmentStatus.RUNNING:
            return
        parent = None if row.follows_id is None else self._store.get(row.follows_id)
        plan, zones = self._plans.active(), self._zones.current()
        if plan is None or plan.id != row.plan_id:
            self._store.finish(follow_up_id, AdjustmentStatus.FAILED, REPLACED)
            return
        if zones is None:
            self._store.finish(follow_up_id, AdjustmentStatus.FAILED, NO_ZONES)
            return
        rejected = () if parent is None else parent.changes
        if row.disruption_id is not None:
            self._near_disruption(row, plan, zones, today, rejected=rejected)
            return
        if row.trigger is TriggerKind.REQUEST:
            trigger, ask = None, self._asked(row)
            missing = ask is None
        else:
            trigger, ask = _trigger_of(row, plan), None
            missing = trigger is None
        if missing:
            self._store.finish(follow_up_id, AdjustmentStatus.FAILED, STALE)
            return
        self._propose(
            follow_up_id, plan, trigger, zones, today, note=row.note, rejected=rejected, ask=ask
        )

    def _asked(self, row: Adjustment) -> str | None:
        """The text of the request that a follow-up answers: the note of the first adjustment
        of its chain of rejects."""
        root = self._root(row)
        return None if root is None else root.note

    def _root(self, row: Adjustment) -> Adjustment | None:
        """The first adjustment of the row's chain of rejects. None when one is gone."""
        while row.follows_id is not None:
            parent = self._store.get(row.follows_id)
            if parent is None:
                return None
            row = parent
        return row

    def propose_near_disruption(self, adjustment_id: int) -> None:
        """Ask Claude for changes to the weeks near a new disruption, 3 tries at most, for the
        running row that the save of the disruption stored. The proposal always waits for the
        runner's approval, whatever it changes; a reject leaves the rule changes in the range.
        It waits for a running check, and runs in the background. It never raises: an error
        fails the adjustment, and the plan and the rule changes stay."""
        with self._lock:
            try:
                today = self._local_now().date()
                self._sweep(today)
                row = self._store.get(adjustment_id)
                if row is None or row.status is not AdjustmentStatus.RUNNING:
                    return
                plan, zones = self._plans.active(), self._zones.current()
                if plan is None or plan.id != row.plan_id:
                    self._store.finish(adjustment_id, AdjustmentStatus.FAILED, REPLACED)
                elif zones is None:
                    self._store.finish(adjustment_id, AdjustmentStatus.FAILED, NO_ZONES)
                else:
                    self._near_disruption(row, plan, zones, today)
            except Exception as error:  # noqa: BLE001 - it never raises
                _unexpected(adjustment_id, error)
                self._store.finish(adjustment_id, AdjustmentStatus.FAILED, UNEXPECTED)

    def _near_disruption(
        self,
        row: Adjustment,
        plan: Plan,
        zones: PaceZones,
        today: date,
        *,
        rejected: tuple[AdjustedSession, ...] = (),
    ) -> None:
        """Propose for the row's disruption, only while it is at the revision that started the
        row's chain: an edit of its dates or mode, or a delete, fails the row."""
        d = next((d for d in self._disruptions.disruptions() if d.id == row.disruption_id), None)
        root = self._root(row)
        started = None if d is None else self._store.by_key(proposal_key(d))
        if d is None or root is None or started is None or started.id != root.id:
            self._store.finish(row.id, AdjustmentStatus.FAILED, DISRUPTION_GONE)
            return
        self._propose(
            row.id, plan, None, zones, today, note=row.note, rejected=rejected, disruption=d
        )

    def ask(self, text: str) -> int:
        """Store the runner's request, cleaned, as a running adjustment, and give its id: run
        `run_request` with it. It takes no lock and calls no Claude.

        Raise `InvalidRequestError` for a blank text or one over `REQUEST_MAX` characters,
        `RequestRefusedError` with a sentence when there is no active plan, during a recovery
        block, while a new plan waits or a build runs, or with no pace zones, and
        `RequestRunningError` while another request runs. Then no row is stored."""
        cleaned = clean_request(text)
        plan, build = self._plans.active(), self._builds.latest()
        if plan is None:
            raise RequestRefusedError(NO_PLAN)
        if plan.kind is PlanKind.RECOVERY:
            raise RequestRefusedError(RECOVERY)
        if self._plans.pending() is not None:
            raise RequestRefusedError(PENDING)
        if build is not None and build.state is BuildState.RUNNING:
            raise RequestRefusedError(BUILDING)
        if self._zones.current() is None:
            raise RequestRefusedError(NO_ZONES)
        return self._store.start_request(plan.id, self._local_now().date(), cleaned, self._now())

    def run_request(self, adjustment_id: int) -> None:
        """Ask Claude for a proposal that answers the runner's request, 3 tries at most, as for
        a trigger: a minor result applies, a major one waits. It waits for a running check, and
        runs in the background. It never raises: an error fails the adjustment. The text is
        never logged."""
        with self._lock:
            try:
                self._run_request(adjustment_id)
            except Exception as error:  # noqa: BLE001 - it never raises, and logs no text
                _unexpected(adjustment_id, error)
                self._store.finish(adjustment_id, AdjustmentStatus.FAILED, UNEXPECTED)

    def cancel(self, adjustment_id: int) -> Adjustment:
        """Cancel a running request, and give it cancelled. It takes no lock: `run_request`
        holds it during the calls to Claude. A call in flight still counts, and its answer is
        discarded: the store writes nothing to a cancelled row, and no next try starts.

        Raise `AdjustmentNotFoundError`, `RequestRefusedError` for an adjustment that is not a
        request or a proposal that waits for approval, and `AdjustmentNotRunningError` for a
        request that has ended."""
        row = self._store.get(adjustment_id)
        if row is None:
            raise AdjustmentNotFoundError
        if row.trigger is not TriggerKind.REQUEST:
            raise RequestRefusedError(NOT_A_REQUEST)
        cancelled = AdjustmentStatus.CANCELLED
        if not self._store.end_running(adjustment_id, cancelled, CANCELLED_TEXT):
            ended = self._store.get(adjustment_id)
            if ended is not None and ended.status is AdjustmentStatus.WAITING:
                raise RequestRefusedError(WAITS)
            raise AdjustmentNotRunningError
        ended = self._store.get(adjustment_id)
        return replace(row, status=cancelled, reason=CANCELLED_TEXT) if ended is None else ended

    def _run_request(self, adjustment_id: int) -> None:
        today = self._local_now().date()
        self._sweep(today)
        row = self._store.get(adjustment_id)
        if row is None or row.status is not AdjustmentStatus.RUNNING:
            return
        if row.note is None:
            self._store.finish(adjustment_id, AdjustmentStatus.FAILED, UNEXPECTED)
            return
        plan, zones = self._plans.active(), self._zones.current()
        if plan is None or plan.id != row.plan_id:
            self._store.finish(adjustment_id, AdjustmentStatus.FAILED, REPLACED)
            return
        if zones is None:
            self._store.finish(adjustment_id, AdjustmentStatus.FAILED, NO_ZONES)
            return
        self._propose(adjustment_id, plan, None, zones, today, ask=row.note)

    def _refuse(self, row: Adjustment, reason: str) -> NoReturn:
        """End the waiting proposal as failed, with the reason. Another decision or the sweep may
        have ended it first."""
        if not self._store.end_waiting(row.id, AdjustmentStatus.FAILED, reason):
            raise AdjustmentNotWaitingError
        raise ProposalNotAppliedError(reason)

    def abandon_running(self) -> None:
        """Fail an adjustment that was running when the app stopped. Its cause stays taken."""
        self._store.abandon_running(RESTARTED)

    def check_if_due(self) -> None:
        """Check the triggers at the first call, after each new successful sync, and at the first
        call from 06:00 each day. The job calls it every minute."""
        with self._lock:
            local_now = self._local_now()
            last = self._syncs.history().last_success
            synced = None if last is None else last.finished_at
            morning = local_now.time() >= time(LATE_UPLOAD_HOUR)
            day_due = morning and self._day_checked != local_now.date()
            if self._started and synced == self._synced and not day_due:
                return
            self._started, self._synced = True, synced
            if morning:
                self._day_checked = local_now.date()
            self._check(local_now)

    def check(self) -> None:
        """Find the triggers that fire now, and adjust the plan for each new cause, in order."""
        with self._lock:
            self._check(self._local_now())

    def _check(self, local_now: datetime) -> None:
        """Wait, with no cause taken, while a plan waits for approval, a build runs, or there are
        no pace zones: a later check handles the causes. A recovery block gets no adjustment."""
        self._sweep(local_now.date())
        plan, zones = self._plans.active(), self._zones.current()
        build = self._builds.latest()
        if plan is None or zones is None or self._plans.pending() is not None:
            return
        if plan.kind is PlanKind.RECOVERY:
            return
        if build is not None and build.state is BuildState.RUNNING:
            return
        checks = self._checks(plan, zones, local_now.date())
        triggers = fired_triggers(plan, local_now, checks)
        taken = self._store.taken([t.key for t in triggers])
        for trigger in triggers:
            if trigger.key in taken:
                continue
            # The adjustment before may have moved sessions.
            plan = self._plans.active()
            if plan is None:
                return
            if not self._adjust(plan, trigger, zones, local_now.date()):
                # Claude is out: the other causes wait, with no row and no call, for a later check.
                return

    def _sweep(self, today: date) -> None:
        """End each waiting proposal that can no longer apply: another plan is active, or its
        first changed day has come."""
        plan = self._plans.active()
        for row in self._store.waiting():
            if plan is None or row.plan_id != plan.id:
                self._store.end_waiting(row.id, AdjustmentStatus.FAILED, REPLACED)
            elif first_changed_day(row) <= today:
                self._store.end_waiting(row.id, AdjustmentStatus.FAILED, _expired(row))

    def _held(self, plan: Plan) -> frozenset[int]:
        """The ids of the sessions that a waiting proposal of the plan changes."""
        return held_ids(self._store.waiting(), plan.id)

    def activity_check(self, garmin_id: int) -> ActivityCheck:
        """Whether a trigger fires for the activity, and why or why not, with the job's code and
        limits. It never calls Claude, never starts an adjustment and never downloads a file."""
        activity = self._activities.get(garmin_id)
        if activity is None:
            raise ActivityNotFoundError
        adjustment = self._store.by_key(activity_key(garmin_id))
        plan, zones = self._plans.active(), self._zones.current()
        sessions = () if plan is None else plan.sessions
        session = next(
            (s for s in sessions if s.activity and s.activity.garmin_id == garmin_id), None
        )
        reason = None
        if activity.type is not ActivityType.RUN:
            reason = NoCheck.STRENGTH
        elif session is None:
            reason = NoCheck.UNLINKED
        elif plan is not None and plan.kind is PlanKind.RECOVERY:
            reason = NoCheck.RECOVERY
        elif session.run_type is RunType.RACE:
            reason = NoCheck.RACE
        elif zones is None:
            reason = NoCheck.NO_PACE_ZONES
        if reason is not None or plan is None or session is None or zones is None:
            return ActivityCheck(reason, adjustment=adjustment)
        floors, reps = self._floors(), self._stored_reps(session)
        check = session_check(session, reps, zones, floors)
        pace, heart_rate = not_measured(session, reps, zones, floors, check)
        triggers = fired_triggers(plan, self._local_now(), {garmin_id: check})
        fired = next((t.kind for t in triggers if t.key == activity_key(garmin_id)), None)
        return ActivityCheck(None, check, pace, heart_rate, fired, adjustment)

    def _floors(self) -> tuple[int, ...] | None:
        """The heart rate zone floors of a run."""
        return next(
            (z.floors_bpm for sport in RUN_SPORTS if (z := self._hr_zones.get(sport))), None
        )

    def _stored_reps(self, session: RunSession) -> tuple[ReviewLap, ...] | None:
        """Only a hard session reads its stored reps."""
        return None if session.run_type in AVERAGE_RUNS else self._reps.stored_reps(session)

    def _checks(self, plan: Plan, zones: PaceZones, today: date) -> dict[int, SessionCheck]:
        """The check of each linked run of the last 7 days."""
        since = today - timedelta(days=LOOKBACK_DAYS)
        floors = self._floors()
        checks: dict[int, SessionCheck] = {}
        for s in plan.sessions:
            if s.activity is not None and s.on >= since:
                checks[s.activity.garmin_id] = session_check(s, self._stored_reps(s), zones, floors)
        return checks

    def _adjust(self, plan: Plan, trigger: Trigger, zones: PaceZones, today: date) -> bool:
        """Adjust the plan for the trigger. False when Claude could not answer."""
        adjustment_id = self._store.start(trigger, plan.id, self._now())
        if adjustment_id is None:
            return True
        try:
            return self._propose(adjustment_id, plan, trigger, zones, today)
        except Exception:
            logger.exception("The adjustment %s stopped on an unexpected error", adjustment_id)
            self._store.finish(adjustment_id, AdjustmentStatus.FAILED, UNEXPECTED)
            return True

    def _propose(  # noqa: PLR0913 - a follow-up proposal adds the note and the rejected changes
        self,
        adjustment_id: int,
        plan: Plan,
        trigger: Trigger | None,
        zones: PaceZones,
        today: date,
        *,
        note: str | None = None,
        rejected: tuple[AdjustedSession, ...] = (),
        ask: str | None = None,
        disruption: Disruption | None = None,
    ) -> bool:
        """False when Claude could not answer. With no trigger, the runner's request `ask`: an
        answer with no change is valid, and skips the adjustment after one call. A session in a
        disruption never moves or changes. The disruptions stay as at the start: a save during
        the calls fails the adjustment."""
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        held = self._held(plan)
        movable = _allowed(movable_sessions(plan, today, trigger, held), disruptions, disruption)
        if not change_possible(movable, today):
            free = _allowed(movable_sessions(plan, today, trigger), disruptions, disruption)
            reason = HELD if change_possible(free, today) else NOTHING_MOVES
            self._store.finish(adjustment_id, AdjustmentStatus.SKIPPED, reason)
            return True
        settings = self._settings
        context = self._context(plan, zones, disruptions)
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        unit, template = settings.units().distance, settings.weekly_template()
        request = AdjustmentRequest(
            plan,
            trigger,
            movable,
            today,
            unit,
            template,
            note=note,
            rejected=rejected,
            ask=ask,
            disruption=disruption,
        )
        for _ in self._tries(adjustment_id):
            try:
                answer = self._proposer.propose_adjustment(request)
            except InvalidProposalError as error:
                failures = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(error)),)
            except (ClaudeNotLoggedInError, ClaudeUnavailableError) as error:
                # No retry: an outage must not call again for the same cause.
                self._store.add_try(adjustment_id, ())
                message = NOT_LOGGED_IN if isinstance(error, ClaudeNotLoggedInError) else str(error)
                self._store.finish(adjustment_id, AdjustmentStatus.FAILED, message)
                return False
            else:
                if trigger is None and not answer.moves and not answer.edits:
                    self._store.add_try(adjustment_id, ())
                    reason = NO_CHANGE.format(reason=answer.reason)
                    self._store.finish(adjustment_id, AdjustmentStatus.SKIPPED, reason)
                    return True
                try:
                    after = apply_proposal(plan, movable, answer, today, unit)
                except InvalidProposalError as error:
                    failures = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(error)),)
                else:
                    failures = added_failures(before, after, context)
                    if not failures:
                        self._store.add_try(adjustment_id, ())
                        wait = disruption is not None
                        self._apply(
                            adjustment_id,
                            plan,
                            after,
                            answer.reason,
                            disruptions,
                            wait=wait,
                            niggles=niggles,
                        )
                        return True
                request = replace(request, previous=answer)
            self._store.add_try(adjustment_id, failures)
            request = replace(request, failures=failures)
        self._store.finish(adjustment_id, AdjustmentStatus.FAILED, NO_VALID)
        return True

    def _tries(self, adjustment_id: int) -> Iterator[int]:
        """The numbers of the tries, `MAX_TRIES` at most, while the adjustment runs: after the
        runner cancels a request, no next call starts, and the end of `_propose` writes
        nothing."""
        for number in range(1, MAX_TRIES + 1):
            row = self._store.get(adjustment_id)
            if row is None or row.status is not AdjustmentStatus.RUNNING:
                return
            yield number

    def _context(
        self, plan: Plan, zones: PaceZones, disruptions: Sequence[Disruption] | None = None
    ) -> GuardrailContext:
        """The context of every check of a change to the active plan, with the stored
        disruptions: triggers, approve, a follow-up after a reject, undo, the runner's request,
        and the runner's hand move (#29), which must check through it too."""
        return plan_context(self._settings, plan, zones, self._disruptions, disruptions)

    def _apply(  # noqa: PLR0913 - the result, the disruptions it saw, and whether it waits
        self,
        adjustment_id: int,
        plan: Plan,
        after: Proposal,
        reason: str,
        disruptions: Sequence[Disruption],
        *,
        wait: bool = False,
        niggles: Sequence[Niggle],
    ) -> None:
        """Apply a minor result at once. A major one waits for approval, and the plan stays, and
        so does any result with `wait`: a proposal near a disruption. A request cancelled during
        the call keeps its cancel: the answer is discarded. A disruption saved during the calls
        fails the adjustment: the result did not see it, and so does a niggle saved, updated or
        resolved."""
        if (self._disruptions.disruptions(), self._disruptions.niggles()) != (
            tuple(disruptions),
            tuple(niggles),
        ):
            self._store.end_running(adjustment_id, AdjustmentStatus.FAILED, PLAN_CHANGED)
            return
        kind = classify(plan, after)
        changes = changed_sessions(plan, after)
        try:
            if kind is AdjustmentKind.MAJOR or wait:
                weeks, rules = changed_weeks(plan, after), major_rules(plan, after)
                self._store.wait(adjustment_id, changes, weeks, rules, reason)
                return
            self._store.apply(adjustment_id, plan.id, changes, kind, reason)
        except AdjustmentNotRunningError:
            return
        except PlanChangedError:
            self._store.finish(adjustment_id, AdjustmentStatus.FAILED, PLAN_CHANGED)


def _allowed(
    movable: Sequence[PlanSession],
    disruptions: Sequence[Disruption],
    disruption: Disruption | None,
) -> tuple[PlanSession, ...]:
    """The sessions on a day in no disruption; for a proposal near `disruption`, only those of
    the weeks near it."""
    outside = tuple(s for s in movable if not disrupted_day(s.on, disruptions))
    return outside if disruption is None else nearby(outside, disruption, disruptions)


def _expired(row: Adjustment) -> str:
    """The reason of a waiting row whose first changed day has come."""
    return SUGGESTION_EXPIRED if row.trigger is TriggerKind.HEALTH else EXPIRED


def _breaks(failure: GuardrailFailure) -> str:
    rule = failure.guardrail.replace("_", " ")
    week = "" if failure.week is None else f" in week {failure.week}"
    return f"The plan changed since the proposal, and it now breaks {rule}{week}. Nothing changed."


def _undo_breaks(failure: GuardrailFailure) -> str:
    rule = failure.guardrail.replace("_", " ")
    week = "" if failure.week is None else f" in week {failure.week}"
    return f"The undo would break {rule}{week}. Nothing changed."


def _move_breaks(failure: GuardrailFailure) -> str:
    rule = failure.guardrail.replace("_", " ")
    week = "" if failure.week is None else f" in week {failure.week}"
    return f"The move breaks {rule}{week}: {failure.detail} Nothing changed."


def _move_reason(change: AdjustedSession) -> str:
    """For example: You moved this session from Thu Dec 10 to Fri Dec 11."""
    days = [f"{s.on:%a} {s.on:%b} {s.on.day}" for s in (change.before, change.after) if s]
    return f"You moved this session from {days[0]} to {days[-1]}."


def _undo_later(blocker: Adjustment, disruptions: Sequence[Disruption]) -> str:
    """The day of the later adjustment is its local day, as the log shows it and as the local
    clock of the manager counts days. The rule changes of a sick entry cannot be edited."""
    if rule_row(blocker) and blocker.trigger is TriggerKind.NIGGLE:
        return UNDO_NIGGLE
    if rule_row(blocker):
        d = next((d for d in disruptions if d.id == blocker.disruption_id), None)
        return UNDO_SICK if d is not None and d.mode is DisruptionMode.SICK else UNDO_DISRUPTION
    at = blocker.at.astimezone()
    on = f"{at:%b} {at.day}"
    return f"A later adjustment of {on} changed the same sessions. Undo it first."


def _undo_reason(undo: Undo) -> str:
    reason = f"Put back {len(undo.changes)} session(s) as they were before the adjustment."
    if undo.kept:
        reason += f" {undo.kept} session(s) done since stay as they are."
    return reason


def _one_line(text: str) -> str:
    """Control and format characters and line breaks become spaces, runs of spaces one, with
    no space at the ends."""
    text = "".join(" " if unicodedata.category(c).startswith("C") else c for c in text)
    return " ".join(text.split())


def clean_note(note: str | None) -> str | None:
    """The runner's note as one line (`_one_line`). None for a blank note. Raise
    `InvalidNoteError` when it is longer than `NOTE_MAX`."""
    if note is None:
        return None
    text = _one_line(note)
    if len(text) > NOTE_MAX:
        raise InvalidNoteError
    return text or None


def clean_request(text: str) -> str:
    """The runner's request as one line (`_one_line`). Raise `InvalidRequestError` when it is
    blank or longer than `REQUEST_MAX`."""
    cleaned = _one_line(text)
    if not cleaned or len(cleaned) > REQUEST_MAX:
        raise InvalidRequestError
    return cleaned


def _unexpected(adjustment_id: int, error: Exception) -> None:
    """Log an unexpected error of an adjustment by its id and the error's type only: a message
    or a traceback could hold the runner's request or note."""
    logger.error(
        "The adjustment %s stopped on an unexpected error: %s", adjustment_id, type(error).__name__
    )


def _trigger_of(row: Adjustment, plan: Plan) -> Trigger | None:
    """The trigger of a follow-up adjustment, rebuilt from its row: the plan's run session of
    its date and type, and the facts that it measured. None when the plan has no such session.
    Its key is not used: the row exists."""
    session = next(
        (s for s in plan.sessions if (s.on, s.run_type) == (row.trigger_on, row.trigger_run_type)),
        None,
    )
    if session is None:
        return None
    facts = row.facts
    check = (
        None
        if facts is None
        else SessionCheck(row.trigger is TriggerKind.PARTIAL, facts.pace, facts.heart_rate)
    )
    return Trigger(row.trigger, "", session, check)
