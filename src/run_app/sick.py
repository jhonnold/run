"""What a sick entry does, by rule with no approval: while it is open, each day's sessions are
skipped when the day comes. A sick entry is a disruption in sick mode with no end date."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from math import floor

from run_app.disruptions import disrupted_day, eased_until, overlap
from run_app.errors import DisruptionOverlapError, InvalidDisruptionError
from run_app.guardrail_limits import SICK_BACKDATE_DAYS, SICK_RAMP_DAYS, SICK_RAMP_SHARE
from run_app.models import (
    AdjustedSession,
    Adjustment,
    AdjustmentStatus,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    LiftingSession,
    Plan,
    PlanSession,
    RunSession,
    RunType,
    SessionState,
    SkeletonWeek,
    TriggerKind,
)
from run_app.plan import ZONE_OF, week_of
from run_app.units import meters_per

FUTURE_START = "Pick a start date up to today."
OLD_START = f"Pick a start date in the last {SICK_BACKDATE_DAYS} days."
OPEN = "You are sick since {on}. Mark well again first."
WELL_TODAY = "You marked well again today. Log sick again from tomorrow."

RAMP_RUN = "Easy, to ramp back after sick"
"""The description of a hard session that the ramp made an easy run."""

_HARD = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})


def open_entry(disruptions: Sequence[Disruption]) -> Disruption | None:
    """The open sick entry, if any. There is one at most."""
    return next(
        (d for d in disruptions if d.mode is DisruptionMode.SICK and d.ends_on is None), None
    )


def check_sick(starts_on: date, others: Sequence[Disruption], today: date) -> Disruption:
    """The new sick entry from `starts_on`, open, with no reason. `others` holds the stored
    disruptions. Raise `InvalidDisruptionError` with the sentence of the first problem, and its
    subclass `DisruptionOverlapError` when it overlaps an ended sick entry, with its own sentence
    for one that ended today."""
    if starts_on > today:
        raise InvalidDisruptionError(FUTURE_START)
    if starts_on < today - timedelta(days=SICK_BACKDATE_DAYS):
        raise InvalidDisruptionError(OLD_START)
    if (sick := open_entry(others)) is not None:
        raise InvalidDisruptionError(OPEN.format(on=f"{sick.starts_on:%b} {sick.starts_on.day}"))
    if any(d.mode is DisruptionMode.SICK and d.ends_on == today for d in others):
        raise DisruptionOverlapError(WELL_TODAY)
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


def forced_sessions(log: Sequence[Adjustment]) -> frozenset[tuple[int | None, date]]:
    """The id and the day of each session that the runner moved by hand onto the day of the move
    itself. While a sick entry is open, that day is sick, so only a forced move does it. A move
    onto a later day is no choice to train while sick: that day was not sick yet."""
    return frozenset(
        (c.after.id, c.after.on)
        for row in log
        if row.trigger is TriggerKind.HAND_MOVE and row.status is AdjustmentStatus.APPLIED
        for c in row.changes
        if c.after is not None and c.after.on == row.at.astimezone().date()
    )


@dataclass(frozen=True)
class Ramp:
    """The changes of the ramp after a sick entry, the volume of the week before it, and what
    the runs of the ramp days add up to after the changes. Distances in meters. `refused` holds
    the sentence when the ramp would break a guardrail, and then there is no change."""

    changes: tuple[AdjustedSession, ...]
    level_m: float
    ramp_m: float
    refused: str = ""


def ramp_level(plan: Plan, entry: Disruption) -> float:
    """The skeleton volume of the plan week before the week that the sick entry started in, or
    the baseline weekly volume when that week is not in the plan."""
    return week_before(plan.weeks, plan.starts_on, plan.baseline_weekly_m, entry)


def week_before(
    weeks: Sequence[SkeletonWeek], starts_on: date, baseline_weekly_m: float, entry: Disruption
) -> float:
    """`ramp_level` of a plan that starts on `starts_on` with these skeleton weeks."""
    number = week_of(starts_on, entry.starts_on) - 1
    week = next((w for w in weeks if w.number == number), None)
    return baseline_weekly_m if week is None else week.volume_m


def ramp_runs(
    sessions: Sequence[RunSession], ended: Disruption, others: Sequence[Disruption]
) -> list[RunSession]:
    """The open runs of the ramp after the ended sick entry: planned with no link, not a race,
    from the day after its end to `eased_until`, and not on a day of the `others` disruptions."""
    last = eased_until(ended)
    if ended.ends_on is None or last is None:
        return []
    return [
        s
        for s in sessions
        if ended.ends_on < s.on <= last and skippable(s) and s.state is SessionState.PLANNED
        if not disrupted_day(s.on, others)
    ]


def ramp_changes(  # noqa: PLR0913 - the ramp reads each of them
    plan: Plan,
    ended: Disruption,
    others: Sequence[Disruption],
    unit: DistanceUnit,
    today: date,
    *,
    keep_until: date | None = None,
) -> Ramp:
    """The ramp of the `SICK_RAMP_DAYS` days after today, the end day of the sick entry `ended`.
    Each open run there, planned with no link and not a race nor on a day of the `others`
    disruptions, is scaled by one share: at most `SICK_RAMP_SHARE`, and so that the runs add up
    to at most that share of the week before the entry (`ramp_level`), less the races of those
    days, the runs that the ramp of an earlier sick entry eased and the runs before `keep_until`,
    which all stay as they are. Each distance is floored to 0.1 of the unit, and a run that floors
    to 0 is skipped. A hard session becomes an easy run. A long run stays a long run, shorter.
    With no open run there is no change."""
    runs = ramp_runs(plan.sessions, replace(ended, ends_on=today), others)
    kept = [
        s for s in runs if _ramped(s.on, others) or (keep_until is not None and s.on < keep_until)
    ]
    runs = [s for s in runs if s not in kept]
    kept_m = sum(s.distance_m for s in kept)
    level, planned = ramp_level(plan, ended), sum(s.distance_m for s in runs)
    if planned <= 0:
        return Ramp((), level, kept_m)
    last = today + timedelta(days=SICK_RAMP_DAYS)
    races = sum(
        s.distance_m
        for s in plan.sessions
        if s.run_type is RunType.RACE and s.state is SessionState.PLANNED and today < s.on <= last
    )
    budget = max(0.0, SICK_RAMP_SHARE * level - races - kept_m)
    share = SICK_RAMP_SHARE if level <= 0 else min(SICK_RAMP_SHARE, budget / planned)
    per = meters_per(unit)
    pairs: list[AdjustedSession] = []
    for s in sorted(runs, key=lambda s: s.on):
        after = s
        if s.run_type in _HARD:
            after = replace(
                s,
                run_type=RunType.EASY,
                pace_zone=ZONE_OF[RunType.EASY],
                description=RAMP_RUN,
                steps=(),
            )
        tenths = floor(s.distance_m * share / per * 10 + 1e-9)
        after = replace(after, distance_m=tenths / 10 * per)
        if tenths == 0:
            after = replace(after, distance_m=s.distance_m, state=SessionState.SKIPPED)
        pairs.append(AdjustedSession(s, after))
    ramp_m = sum(
        c.after.distance_m
        for c in pairs
        if isinstance(c.after, RunSession) and c.after.state is SessionState.PLANNED
    )
    return Ramp(tuple(pairs), level, ramp_m + kept_m)


def _ramped(on: date, others: Sequence[Disruption]) -> bool:
    """Whether the day is in the ramp of an earlier sick entry: its runs are eased already."""
    return any(
        o.ends_on < on <= last
        for o in others
        if o.mode is DisruptionMode.SICK and not o.still_open
        if o.ends_on is not None and (last := eased_until(o)) is not None
    )


def ramp_reason(ended: Disruption, ramp: Ramp) -> str:
    """The log text of the end of a sick entry and its ramp."""
    days = ((ended.ends_on or ended.starts_on) - ended.starts_on).days + 1
    return (
        f"Well again after {days} day(s) sick: {len(ramp.changes)} run(s) easier and shorter "
        f"for the next {SICK_RAMP_DAYS} days, at most {SICK_RAMP_SHARE:.0%} of the week before, "
        "by rule with no approval."
    )
