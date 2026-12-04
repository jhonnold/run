"""Moves of sessions inside their plan week, and the kind of an adjustment. It is pure.

A minor adjustment only moves open sessions to a later day of their own week. The type,
distance, description, exercises and link of each session stay as they are. The trigger's own
missed session may move too: that reschedules it, and it becomes planned. Code, not
Claude, classifies the result; anything that is not such a move is major.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta

from run_app.errors import InvalidProposalError
from run_app.guardrails import check
from run_app.models import (
    AdjustedSession,
    AdjustmentKind,
    AdjustmentProposal,
    GuardrailContext,
    GuardrailFailure,
    LiftingSession,
    Plan,
    PlanSession,
    Proposal,
    RunSession,
    RunType,
    SessionState,
    Trigger,
    Weekday,
)
from run_app.plan import week_of

DAYS = list(Weekday)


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


def _rescheduled(session: PlanSession, today: date, trigger: Trigger) -> bool:
    """The trigger's own missed session, when its week has a day after today."""
    return (
        session.state is SessionState.MISSED
        and session.id == trigger.session.id
        and _monday(session.on) + timedelta(days=6) > today
    )


def movable_sessions(plan: Plan, today: date, trigger: Trigger) -> tuple[PlanSession, ...]:
    """The sessions that an adjustment may move, in date order, runs first on a day. A completed,
    partial or skipped session, a linked or marked one, a race, and every other session before
    today stay where they are. Of the missed sessions, only the trigger's own may move."""
    sessions: list[PlanSession] = [*plan.sessions, *plan.lifts]
    return tuple(
        sorted(
            (s for s in sessions if _open(s, today) or _rescheduled(s, today, trigger)),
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
    already had, for example after the weekly template changed, does not count."""
    added = Counter(check(after, context)) - Counter(check(before, context))
    return tuple(added.elements())
