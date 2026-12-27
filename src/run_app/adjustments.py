"""Moves of sessions inside their plan week, and the kind of an adjustment. It is pure.

A minor adjustment only moves open sessions to a later day of their own week. The type,
distance, description, exercises and link of each session stay as they are. The trigger's own
missed session may move too: that reschedules it, and it becomes planned. Code, not
Claude, classifies the result; anything that is not such a move is major. `major_rules` says
which rules of the specification make it major. An undo puts the open sessions of an
adjustment back from the before that the log keeps.
"""

import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import date, timedelta
from math import fsum

from run_app.errors import (
    InvalidMoveError,
    InvalidProposalError,
    InvalidUndoError,
    PlanChangedError,
    SessionNotFoundError,
)
from run_app.guardrails import HARD_RUNS, check, home_runs
from run_app.models import (
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentProposal,
    AdjustmentStatus,
    DistanceUnit,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    LiftingSession,
    MajorRule,
    MoveProblem,
    Phase,
    Plan,
    PlanSession,
    Proposal,
    RunSession,
    RunType,
    SessionEdit,
    SessionState,
    SkeletonWeek,
    Trigger,
    TriggerKind,
    Undo,
    UndoProblem,
    WeekChange,
    Weekday,
)
from run_app.plan import ZONE_OF, stays, week_of
from run_app.steps import fit_steps
from run_app.units import meters_per

DAYS = list(Weekday)

SAME_DISTANCE_M = 1.0
"""Two distances at most this far apart, in meters, are the same: the difference is float noise,
for example from a round trip through miles. A larger change of a week's run distance, a long run
or a hard session counts for the rules of a major adjustment."""

NUMBER_RULES = frozenset(
    {
        Guardrail.WEEKLY_INCREASE,
        Guardrail.START_VOLUME,
        Guardrail.LONG_RUN_SHARE,
        Guardrail.LONG_RUN_MAX,
        Guardrail.TAPER,
        Guardrail.LIFTING_LOAD,
        Guardrail.SESSION_LENGTH,
        Guardrail.VOLUME_MATCH,
        Guardrail.WEEKLY_TARGET,
        Guardrail.LIGHT_QUALITY,
    }
)
"""The guardrails whose texts hold a percentage or minutes, which a change of distance changes."""

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_NUMBERS = re.compile(r"-?\d+(?:\.\d+)?(?:%| min\b)")


def _monday(on: date) -> date:
    """The first day of the plan week of `on`. A plan starts on a Monday."""
    return on - timedelta(days=on.weekday())


def _open(session: PlanSession, today: date) -> bool:
    """A planned session from today on, with no hand mark, and not a race. A planned session has
    no link: a link completes it."""
    if session.state is not SessionState.PLANNED or session.on < today:
        return False
    if isinstance(session, LiftingSession):
        return session.mark is None
    return session.run_type is not RunType.RACE


def _rescheduled(session: PlanSession, today: date, trigger: Trigger | None) -> bool:
    """The trigger's own missed session, when its week has a day after today. A request has no
    trigger session."""
    return (
        trigger is not None
        and session.state is SessionState.MISSED
        and session.id == trigger.session.id
        and _monday(session.on) + timedelta(days=6) > today
    )


def movable_sessions(
    plan: Plan, today: date, trigger: Trigger | None, held: Collection[int] = frozenset()
) -> tuple[PlanSession, ...]:
    """The sessions that an adjustment may move, in date order, runs first on a day. A completed,
    partial or skipped session, a linked or marked one, a race, and every other session before
    today stay where they are, and so does a carried run: the runner put it there. Of the missed
    sessions, only the trigger's own may move: with no trigger, a request, none. The sessions
    with an id in `held`, which a waiting proposal changes, stay too."""
    sessions: list[PlanSession] = [*plan.sessions, *plan.lifts]
    return tuple(
        sorted(
            (
                s
                for s in sessions
                if (_open(s, today) or _rescheduled(s, today, trigger)) and s.id not in held
                if not (isinstance(s, RunSession) and s.carried_from is not None)
            ),
            key=lambda s: s.on,
        )
    )


def move_possible(movable: Sequence[PlanSession], today: date) -> bool:
    """Whether some session has another day of its week after today to move to."""
    return any(
        day > today and day != s.on
        for s in movable
        for day in (_monday(s.on) + timedelta(days=n) for n in range(7))
    )


def change_possible(movable: Sequence[PlanSession], today: date) -> bool:
    """Whether some session can move, or some run session after today can get shorter. The
    trigger's own missed session is before today, so it may only move."""
    return move_possible(movable, today) or any(
        isinstance(s, RunSession) and s.on > today for s in movable
    )


def apply_moves(
    plan: Plan, movable: Sequence[PlanSession], proposal: AdjustmentProposal, today: date
) -> Proposal:
    """The whole plan with the moved sessions, in the plan's order. Each session moves to the
    day of its own week, and a moved missed session becomes planned. Raise
    `InvalidProposalError`, with a sentence for Claude, with no move, a number out of range, a
    session named twice, a day not after today or its own, or a run moved onto another run."""
    if not proposal.moves:
        msg = "Give at least one move."
        raise InvalidProposalError(msg)
    moved: dict[int, date] = {}
    for move in proposal.moves:
        if not 1 <= move.index <= len(movable):
            msg = f"Session {move.index} is not a number from the list."
            raise InvalidProposalError(msg)
        session = movable[move.index - 1]
        if session.id in moved:
            msg = f"Session {move.index} is moved twice."
            raise InvalidProposalError(msg)
        on = _monday(session.on) + timedelta(days=DAYS.index(move.day))
        if on <= today:
            msg = f"Session {move.index} must move to a day after today."
            raise InvalidProposalError(msg)
        if on == session.on:
            msg = f"Session {move.index} is already on {move.day}."
            raise InvalidProposalError(msg)
        moved[session.id or 0] = on

    def at[S: RunSession | LiftingSession](s: S) -> S:
        on = moved.get(s.id or 0)
        return s if on is None else replace(s, on=on, state=SessionState.PLANNED)

    sessions = tuple(at(s) for s in plan.sessions)
    for s in sessions:
        if (s.id or 0) in moved and sum(r.on == s.on for r in sessions) > 1:
            msg = f"{s.on:%A} already has a run. Move that run too, or pick a day with no run."
            raise InvalidProposalError(msg)
    return Proposal(plan.weeks, sessions, tuple(at(s) for s in plan.lifts))


def apply_proposal(
    plan: Plan,
    movable: Sequence[PlanSession],
    proposal: AdjustmentProposal,
    today: date,
    unit: DistanceUnit,
) -> Proposal:
    """The whole plan with the moves, then the edits, and the skeleton weeks that follow them.

    An edit may only make a run session after today shorter, at the one decimal of the runner's
    unit and to 1 unit at least, or make a hard session an easy run. A lift and the trigger's
    missed session may only move. Raise `InvalidProposalError`, with a sentence for Claude, on
    any other edit."""
    if not proposal.moves and not proposal.edits:
        msg = "Give at least one change."
        raise InvalidProposalError(msg)
    moved = (
        apply_moves(plan, movable, proposal, today)
        if proposal.moves
        else Proposal(plan.weeks, plan.sessions, plan.lifts)
    )
    edited: dict[int, RunSession] = {}
    for edit in proposal.edits:
        if not 1 <= edit.index <= len(movable):
            msg = f"Session {edit.index} is not a number from the list."
            raise InvalidProposalError(msg)
        session = movable[edit.index - 1]
        if (session.id or 0) in edited:
            msg = f"Session {edit.index} is changed twice."
            raise InvalidProposalError(msg)
        now = next((s for s in moved.sessions if s.id == session.id), None)
        edited[session.id or 0] = _edit(session, now, edit, today, unit)
    sessions = tuple(edited.get(s.id or 0, s) for s in moved.sessions)
    return follow_weeks(plan, Proposal(moved.weeks, sessions, moved.lifts))


def _edit(
    session: PlanSession,
    now: RunSession | None,
    edit: SessionEdit,
    today: date,
    unit: DistanceUnit,
) -> RunSession:
    """The session as it is after the moves, `now`, with the edit."""
    n = edit.index
    if isinstance(session, LiftingSession) or now is None:
        msg = f"Session {n} is a lifting session: it may only move."
        raise InvalidProposalError(msg)
    if session.state is SessionState.MISSED:
        msg = f"Session {n} was missed: it may only move."
        raise InvalidProposalError(msg)
    if session.on <= today:
        msg = f"Session {n} is today: only a session after today may change."
        raise InvalidProposalError(msg)
    per = meters_per(unit)
    old, new = round(session.distance_m / per, 1), round(edit.distance_m / per, 1)
    if new > old:
        msg = f"Session {n} may only get shorter."
        raise InvalidProposalError(msg)
    if edit.distance_m < per:
        msg = f"Session {n} may not get shorter than 1 {unit}."
        raise InvalidProposalError(msg)
    if edit.easy and session.run_type not in HARD_RUNS:
        msg = f"Session {n} is not a hard session: only a hard session can become easy."
        raise InvalidProposalError(msg)
    if new == old and not edit.easy:
        msg = f"Session {n} does not change."
        raise InvalidProposalError(msg)
    distance = session.distance_m if new == old else edit.distance_m
    if not edit.easy:
        return replace(now, distance_m=distance, steps=fit_steps(now.steps, distance, unit))
    easy = RunType.EASY
    return replace(
        now, distance_m=distance, run_type=easy, pace_zone=ZONE_OF[easy], description="", steps=()
    )


def follow_weeks(plan: Plan, after: Proposal) -> Proposal:
    """`after` with each skeleton week whose run distance changed following its sessions. Its
    volume scales with the run distance of the week, so the gap between the sessions and the
    volume keeps its share and `volume_match` stays as it was. As there, a carried run counts in
    the week that it comes from. Its long run becomes the distance of its long run when that
    changed. No other week and no other field changes."""
    old = _run_volume(plan, home_runs(plan.sessions))
    new = _run_volume(plan, home_runs(after.sessions))
    longs = {
        week_of(plan.starts_on, a.on): a.distance_m
        for b, a in zip(plan.sessions, after.sessions, strict=True)
        if a.run_type is RunType.LONG and a.distance_m != b.distance_m and a.carried_from is None
    }

    def follow(week: SkeletonWeek) -> SkeletonWeek:
        before, now = old.get(week.number, 0.0), new.get(week.number, 0.0)
        if before <= 0 or now == before:
            return week
        volume = week.volume_m * now / before
        return replace(week, volume_m=volume, long_run_m=longs.get(week.number, week.long_run_m))

    return replace(after, weeks=tuple(follow(w) for w in after.weeks))


def classify(before: Plan, after: Proposal) -> AdjustmentKind:
    """Minor when the skeleton and the number of sessions stay, and each session keeps all its
    content apart from a date in its own plan week. A missed session that moved becomes planned.
    Major otherwise. Sessions pair by position."""
    pairs = _pairs(before, after)
    if before.weeks != after.weeks or pairs is None:
        return AdjustmentKind.MAJOR
    minor = all(
        a == replace(b, on=a.on, state=_state_after_move(b, a.on))
        and week_of(before.starts_on, a.on) == week_of(before.starts_on, b.on)
        for b, a in pairs
    )
    return AdjustmentKind.MINOR if minor else AdjustmentKind.MAJOR


def _state_after_move(before: PlanSession, on: date) -> SessionState:
    if before.state is SessionState.MISSED and on != before.on:
        return SessionState.PLANNED
    return before.state


def changed_sessions(before: Plan, after: Proposal) -> tuple[AdjustedSession, ...]:
    """The sessions that the adjustment changed, before and after, by their date before."""
    pairs = _pairs(before, after) or ()
    changes = (AdjustedSession(b, a) for b, a in pairs if b != a)
    return tuple(sorted(changes, key=lambda c: c.before.on if c.before else date.max))


def _pairs(before: Plan, after: Proposal) -> list[tuple[PlanSession, PlanSession]] | None:
    if len(before.sessions) != len(after.sessions) or len(before.lifts) != len(after.lifts):
        return None
    return [
        *zip(before.sessions, after.sessions, strict=True),
        *zip(before.lifts, after.lifts, strict=True),
    ]


def added_failures(
    before: Proposal, after: Proposal, context: GuardrailContext
) -> tuple[GuardrailFailure, ...]:
    """The guardrail failures that `after` has and `before` has not. A failure that the plan
    already had, for example after the weekly template changed, does not count.

    A failure of `NUMBER_RULES` in a week counts as the one that the plan had when only its
    percentages and minutes differ: a shorter run changes them, and the week broke the rule
    before. Its dates still count, so a move behaves as with whole failures. The date of an
    exercise that a lift may not have does not count: the lift had it on its old day too. Each
    failure of `before` covers one failure of `after`.
    """
    old = Counter(_key(f) for f in check(before, context))
    added: list[GuardrailFailure] = []
    for failure in check(after, context):
        key = _key(failure)
        if old[key] > 0:
            old[key] -= 1
        else:
            added.append(failure)
    return tuple(added)


def _key(failure: GuardrailFailure) -> GuardrailFailure:
    if failure.guardrail in NUMBER_RULES and failure.week is not None:
        return replace(failure, detail=_NUMBERS.sub("#", failure.detail))
    if failure.guardrail is Guardrail.EXERCISES:
        return replace(failure, detail=_DATE.sub("#", failure.detail))
    return failure


def major_rules(before: Plan, after: Proposal) -> frozenset[MajorRule]:
    """The rules that make the change from `before` to `after` major, by the plan week of each
    session's date. Weekly volume: a week's run distance or its skeleton volume changes. The long
    run progression: a long run or a week's skeleton long run changes. The chance of the goal: a
    hard session gets shorter or changes its type, or, in an event plan, a session changes its
    distance, type or week in a taper week or the event week. A distance changes by more than
    `SAME_DISTANCE_M`. A move inside the week fires no rule."""
    weeks = {w.number: w for w in before.weeks}
    later = {w.number: w for w in after.weeks}
    skeleton = [(weeks.get(n), later.get(n)) for n in weeks.keys() | later.keys()]
    old, new = _run_volume(before, before.sessions), _run_volume(before, after.sessions)
    runs = [
        (b, a)
        for b, a in _pairs(before, after) or []
        if isinstance(b, RunSession) and isinstance(a, RunSession)
    ]
    rules: set[MajorRule] = set()
    if any(_differ(old.get(n, 0), new.get(n, 0)) for n in old.keys() | new.keys()) or any(
        b is None or a is None or _differ(b.volume_m, a.volume_m) for b, a in skeleton
    ):
        rules.add(MajorRule.VOLUME)
    if any(
        RunType.LONG in {b.run_type, a.run_type} and _content_changed(before, b, a) for b, a in runs
    ) or any(b is None or a is None or _differ(b.long_run_m, a.long_run_m) for b, a in skeleton):
        rules.add(MajorRule.LONG_RUN)
    if any(_goal(before, b, a) for b, a in runs):
        rules.add(MajorRule.GOAL)
    return frozenset(rules)


def _differ(a: float, b: float) -> bool:
    return abs(a - b) > SAME_DISTANCE_M


def _run_volume(plan: Plan, sessions: Sequence[RunSession]) -> dict[int, float]:
    """The run distance of each plan week. `fsum` rounds once, so the limit is exact."""
    weeks: dict[int, list[float]] = {}
    for s in sessions:
        weeks.setdefault(week_of(plan.starts_on, s.on), []).append(s.distance_m)
    return {number: fsum(distances) for number, distances in weeks.items()}


def _content_changed(plan: Plan, b: RunSession, a: RunSession) -> bool:
    """Its distance, type or plan week changes."""
    return (
        b.run_type != a.run_type
        or _differ(b.distance_m, a.distance_m)
        or week_of(plan.starts_on, b.on) != week_of(plan.starts_on, a.on)
    )


def _goal(plan: Plan, b: RunSession, a: RunSession) -> bool:
    if b.run_type in HARD_RUNS and (
        a.run_type != b.run_type or b.distance_m - a.distance_m > SAME_DISTANCE_M
    ):
        return True
    return _content_changed(plan, b, a) and (goal_week(plan, b.on) or goal_week(plan, a.on))


def goal_week(plan: Plan, on: date) -> bool:
    """A taper week or the event week of an event plan."""
    if plan.event is None:
        return False
    number = week_of(plan.starts_on, on)
    phases = {w.number: w.phase for w in plan.weeks}
    return number == week_of(plan.starts_on, plan.event.run_on) or phases.get(number) is Phase.TAPER


def changed_weeks(before: Plan, after: Proposal) -> tuple[WeekChange, ...]:
    """The skeleton weeks whose volume or long run differs, by number."""
    later = {w.number: w for w in after.weeks}
    return tuple(
        WeekChange(w.number, w.volume_m, a.volume_m, w.long_run_m, a.long_run_m)
        for w in sorted(before.weeks, key=lambda w: w.number)
        if (a := later.get(w.number)) is not None
        and (a.volume_m, a.long_run_m) != (w.volume_m, w.long_run_m)
    )


def replay(plan: Plan, changes: Sequence[AdjustedSession], weeks: Sequence[WeekChange]) -> Proposal:
    """The plan with the stored change of a waiting proposal in place: each session after, by
    its id, and each skeleton week after. Raise `PlanChangedError` when a session no longer
    equals its stored before, has a link or a hand mark, or is not planned or missed, or when a
    week's volume or long run is not its stored before. The store checks the same."""
    now = {s.id: s for s in (*plan.sessions, *plan.lifts) if s.id is not None}
    after: dict[int, PlanSession] = {}
    for change in changes:
        before, new = change.before, change.after
        session = None if before is None else now.get(before.id or 0)
        if (
            session is None
            or new is None
            or type(new) is not type(session)
            or session.state not in {SessionState.PLANNED, SessionState.MISSED}
            or session.activity is not None
            or (isinstance(session, LiftingSession) and session.mark is not None)
            or logged(session) != before
        ):
            raise PlanChangedError
        after[session.id or 0] = new
    skeleton = {w.number: w for w in plan.weeks}
    for week in weeks:
        current = skeleton.get(week.number)
        if current is None or (current.volume_m, current.long_run_m) != (
            week.volume_before_m,
            week.long_run_before_m,
        ):
            raise PlanChangedError
        skeleton[week.number] = replace(
            current, volume_m=week.volume_after_m, long_run_m=week.long_run_after_m
        )

    def at[S: RunSession | LiftingSession](s: S) -> S:
        new = after.get(s.id or 0)
        return new if isinstance(new, type(s)) else s

    return Proposal(
        tuple(skeleton[w.number] for w in plan.weeks),
        tuple(at(s) for s in plan.sessions),
        tuple(at(s) for s in plan.lifts),
    )


def logged[S: RunSession | LiftingSession](session: S) -> S:
    """The session as the log keeps it: no link and no hand mark."""
    session = replace(session, activity=None, manual_link=False)
    return replace(session, mark=None) if isinstance(session, LiftingSession) else session


UNDOABLE = frozenset({AdjustmentStatus.APPLIED, AdjustmentStatus.APPROVED})


def first_changed_day(adjustment: Adjustment) -> date:
    """The first day that the adjustment changes: the earliest date of its sessions after."""
    return min((c.after.on for c in adjustment.changes if c.after is not None), default=date.max)


def held_ids(waiting: Sequence[Adjustment], plan_id: int) -> frozenset[int]:
    """The ids of the sessions that a waiting row of the plan changes: no other change touches
    them."""
    return frozenset(
        s.id
        for row in waiting
        if row.plan_id == plan_id
        for change in row.changes
        for s in (change.before, change.after)
        if s is not None and s.id is not None
    )


def rule_row(row: Adjustment) -> bool:
    """Whether the row holds the rule changes of a disruption or a niggle. Its proposals only
    ever wait and are approved, so an applied row of a disruption that is not an undo is its rule
    changes. A niggle has no proposal."""
    return (
        row.trigger in {TriggerKind.DISRUPTION, TriggerKind.NIGGLE}
        and row.status is AdjustmentStatus.APPLIED
        and row.undoes_id is None
    )


def carry_row(row: Adjustment) -> bool:
    """Whether the row holds a run that the runner carried over from a disruption. The row of its
    undo names no disruption."""
    return row.trigger is TriggerKind.HAND_MOVE and row.disruption_id is not None


def undoable(row: Adjustment) -> bool:
    """Whether the runner may undo the adjustment: it is applied or approved, it is not an undo
    itself, and each change keeps the session before and after with its id. A row from before
    the ids were stored, and a change that adds or removes a session, cannot be undone. Nor can
    the rule changes of a disruption: the runner edits or deletes the disruption instead."""
    return (
        row.status in UNDOABLE
        and row.undoes_id is None
        and not rule_row(row)
        and bool(row.changes)
        and all(
            c.before is not None
            and c.after is not None
            and c.before.id is not None
            and c.before.id == c.after.id
            for c in row.changes
        )
    )


def _ids(row: Adjustment) -> frozenset[int]:
    return frozenset(
        s.id for c in row.changes for s in (c.before, c.after) if s is not None and s.id is not None
    )


def undo_blocker(
    row: Adjustment, later: Sequence[Adjustment], waiting: Sequence[Adjustment]
) -> Adjustment | None:
    """The adjustment that stops the undo of `row`: a later applied or approved one of its plan
    that changed one of its sessions, or else a waiting proposal that holds one. An undone
    adjustment and an undo do not count: their sessions are back where they found them."""
    ids = _ids(row)
    applied = [r for r in later if r.id > row.id and r.status in UNDOABLE and r.undoes_id is None]
    return next(
        (r for r in (*applied, *waiting) if r.plan_id == row.plan_id and _ids(r) & ids), None
    )


def later_change(
    changed: Collection[tuple[int, int]], later: Sequence[Adjustment]
) -> Adjustment | None:
    """The first of `later` that holds an applied or approved change of one of the sessions in
    `changed`, each the id of its plan and its own. An undone adjustment and an undo do not
    count, as in `undo_blocker`."""
    return next(
        (
            r
            for r in later
            if r.status in UNDOABLE and r.undoes_id is None
            if any(
                r.plan_id == plan_id and session_id in _ids(r) for plan_id, session_id in changed
            )
        ),
        None,
    )


def _as_left(plan: Plan, row: Adjustment) -> list[tuple[PlanSession, PlanSession]]:
    """Each session of the row before it, and as the plan holds it now. Raise `PlanChangedError`
    when a session is gone, or its content is not its stored after any more."""
    now = {s.id: s for s in (*plan.sessions, *plan.lifts) if s.id is not None}
    found: list[tuple[PlanSession, PlanSession]] = []
    for change in row.changes:
        before, after = change.before, change.after
        current = None if after is None or after.id is None else now.get(after.id)
        if (
            before is None
            or after is None
            or current is None
            or type(current) is not type(after)
            or replace(logged(current), state=after.state) != after
        ):
            raise PlanChangedError
        found.append((before, current))
    return found


def undo_of(plan: Plan, row: Adjustment, today: date) -> Undo:
    """The undo of an adjustment of the plan: each changed session that is still open goes back
    to its stored before, with its date, state and content. A session that is done, linked or
    marked since, or whose day has passed, stays as it is. A skeleton week goes back to its
    stored before when each change of that week goes back; any other week follows its sessions.
    A carry never changed the skeleton, so its undo does not either.

    Raise `PlanChangedError` when a session is gone, or its content is not its stored after any
    more. Raise `InvalidUndoError` when an open session would go back to a day before today,
    unless it was missed there, when a run would go back to a day that has another run now, or
    when every session stays."""
    found = _as_left(plan, row)
    changes: list[AdjustedSession] = []
    stayed: set[int] = set()
    for before, current in found:
        if stays(current, today):
            stayed |= {week_of(plan.starts_on, before.on), week_of(plan.starts_on, current.on)}
        elif before.on < today and before.state is not SessionState.MISSED:
            raise InvalidUndoError(UndoProblem.PAST_DAY)
        else:
            changes.append(AdjustedSession(logged(current), before))
    if not changes:
        raise InvalidUndoError(UndoProblem.NOTHING_LEFT)
    if run_clash(plan, changes):
        raise InvalidUndoError(UndoProblem.RUN_ON_RUN)
    kept = len(found) - len(changes)
    if carry_row(row):
        return Undo(tuple(changes), (), kept)
    undone = follow_weeks(plan, replay(plan, changes, ()))
    stored = {w.number: w for w in row.weeks if w.number not in stayed}

    def back(week: SkeletonWeek, followed: SkeletonWeek) -> SkeletonWeek:
        w = stored.get(week.number)
        if w is None or (week.volume_m, week.long_run_m) != (w.volume_after_m, w.long_run_after_m):
            return followed
        return replace(week, volume_m=w.volume_before_m, long_run_m=w.long_run_before_m)

    weeks = tuple(back(w, f) for w, f in zip(plan.weeks, undone.weeks, strict=True))
    return Undo(tuple(changes), changed_weeks(plan, replace(undone, weeks=weeks)), kept)


def run_clash(plan: Plan, changes: Sequence[AdjustedSession]) -> bool:
    """Whether a run of the changes lands on a day that already has another run of the plan, one
    that the changes do not move. An undo and an approve check it, as a move does."""
    ids = {c.after.id for c in changes if c.after is not None}
    days = {s.on for s in plan.sessions if s.id not in ids}
    return any(isinstance(c.after, RunSession) and c.after.on in days for c in changes)


def hand_move(plan: Plan, session_id: int, on: date, today: date) -> AdjustedSession:
    """The runner's move of a run or lift of the plan to the day `on` of its own plan week, as
    the log keeps it: before and after with its id, and only the date changes.

    Raise `SessionNotFoundError` when no run or lift of the plan has the id. Raise
    `InvalidMoveError`, first problem first: a race; a session that is not planned, or is linked
    or marked; a session before today; a day before today; a day in another plan week; its own
    day; a run onto a day with another run. A move from today or to today is allowed."""
    session = next((s for s in (*plan.sessions, *plan.lifts) if s.id == session_id), None)
    if session is None:
        raise SessionNotFoundError
    if isinstance(session, RunSession) and session.run_type is RunType.RACE:
        problem = MoveProblem.RACE
    elif (
        session.state is not SessionState.PLANNED
        or session.activity is not None
        or (isinstance(session, LiftingSession) and session.mark is not None)
    ):
        problem = MoveProblem.DONE
    elif session.on < today:
        problem = MoveProblem.PAST_SESSION
    elif on < today:
        problem = MoveProblem.PAST_DAY
    elif week_of(plan.starts_on, on) != week_of(plan.starts_on, session.on):
        problem = MoveProblem.OTHER_WEEK
    elif on == session.on:
        problem = MoveProblem.SAME_DAY
    elif isinstance(session, RunSession) and any(
        s.on == on for s in plan.sessions if s.id != session.id
    ):
        problem = MoveProblem.RUN_ON_RUN
    else:
        before = logged(session)
        return AdjustedSession(before, replace(before, on=on))
    raise InvalidMoveError(problem)


def moved_plan(plan: Plan, change: AdjustedSession) -> Proposal:
    """The whole plan with the move by hand in place."""
    return replay(plan, (change,), ())


def hand_context(context: GuardrailContext, changes: Sequence[AdjustedSession]) -> GuardrailContext:
    """The context of the check of a move by hand or an undo: the day of each session after skips
    the weekly template for its weekday, as the runner chose it or the plan held it. A run's
    weekday becomes a run day, and a long run's the long run day; a lift's weekday becomes a
    lifting day. Every other guardrail stays, "one lift a day" too. The check compares the plan
    before and after in the same context, so the wider template only hides the failures of a
    session on such a weekday."""
    template = context.template
    for session in (c.after for c in changes):
        if session is None:
            continue
        weekday = DAYS[session.on.weekday()]
        if isinstance(session, LiftingSession):
            template = replace(template, lifting_days=template.lifting_days | {weekday})
        else:
            template = replace(template, run_days=template.run_days | {weekday})
            if session.run_type is RunType.LONG:
                template = replace(template, long_run_day=weekday)
    return replace(context, template=template)
