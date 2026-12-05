"""What a sick entry does, by rule with no approval: while it is open, each day's sessions are
skipped when the day comes. A sick entry is a disruption in sick mode with no end date."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta

from run_app.disruptions import overlap
from run_app.errors import DisruptionOverlapError, InvalidDisruptionError
from run_app.guardrail_limits import SICK_BACKDATE_DAYS
from run_app.models import (
    AdjustedSession,
    Disruption,
    DisruptionMode,
    LiftingSession,
    Plan,
    PlanSession,
    RunSession,
    RunType,
    SessionState,
)

FUTURE_START = "Pick a start date up to today."
OLD_START = f"Pick a start date in the last {SICK_BACKDATE_DAYS} days."
OPEN = "You are sick since {on}. Mark well again first."


def open_entry(disruptions: Sequence[Disruption]) -> Disruption | None:
    """The open sick entry, if any. There is one at most."""
    return next(
        (d for d in disruptions if d.mode is DisruptionMode.SICK and d.ends_on is None), None
    )


def check_sick(starts_on: date, others: Sequence[Disruption], today: date) -> Disruption:
    """The new sick entry from `starts_on`, open, with no reason. `others` holds the stored
    disruptions. Raise `InvalidDisruptionError` with the sentence of the first problem, and its
    subclass `DisruptionOverlapError` when it overlaps an ended sick entry."""
    if starts_on > today:
        raise InvalidDisruptionError(FUTURE_START)
    if starts_on < today - timedelta(days=SICK_BACKDATE_DAYS):
        raise InvalidDisruptionError(OLD_START)
    if (sick := open_entry(others)) is not None:
        raise InvalidDisruptionError(OPEN.format(on=f"{sick.starts_on:%b} {sick.starts_on.day}"))
    entry = Disruption(starts_on, None, DisruptionMode.SICK)
    if (problem := overlap(entry, others)) is not None:
        raise DisruptionOverlapError(problem)
    return entry


def skippable(session: PlanSession) -> bool:
    """A planned or missed run or lifting session with no link and no hand mark, and not a race."""
    if isinstance(session, RunSession) and session.run_type is RunType.RACE:
        return False
    marked = isinstance(session, LiftingSession) and session.mark is not None
    undone = session.state in {SessionState.PLANNED, SessionState.MISSED}
    return undone and session.activity is None and not marked


def sick_changes(plan: Plan, entry: Disruption, today: date) -> tuple[AdjustedSession, ...]:
    """Each run and lifting session from the start of the sick entry to today, or to its end,
    that is skippable, skipped with its content as it is, by date. A later session stays
    planned until its day comes. A missed one since the start is skipped too: a sick day counts
    neither as planned nor as missed."""
    last = today if entry.ends_on is None else min(today, entry.ends_on)
    pairs = [
        AdjustedSession(s, replace(s, state=SessionState.SKIPPED))
        for s in (*plan.sessions, *plan.lifts)
        if entry.starts_on <= s.on <= last and skippable(s)
    ]
    return tuple(sorted(pairs, key=lambda c: c.before.on if c.before else date.max))
