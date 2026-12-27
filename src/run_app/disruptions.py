"""What a disruption does to the sessions in its range, by rule with no approval, and whether a
draft of one can be saved. The skeleton and every session outside the range stay as they are."""

import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import date, timedelta
from math import floor

from run_app.errors import DisruptionOverlapError, InvalidDisruptionError
from run_app.guardrail_limits import (
    DISRUPTION_MAX_AHEAD_DAYS,
    DISRUPTION_MAX_DAYS,
    DISRUPTION_NEARBY_WEEKS,
    DISRUPTION_PROPOSAL_MIN_DAYS,
    DISRUPTION_REASON_MAX,
    REDUCED_RUN_MAX_MIN,
    SICK_RAMP_DAYS,
)
from run_app.models import (
    AdjustedSession,
    Adjustment,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    Event,
    LiftingSession,
    PaceZoneName,
    PaceZones,
    Plan,
    PlanSession,
    Proposal,
    RunSession,
    RunType,
    SessionState,
    WeekRules,
)
from run_app.plan import ZONE_OF
from run_app.units import meters_per

NO_END = "Pick an end date."
END_BEFORE_START = "The end date is before the start date."
SICK = "Log sick from the sick entry."
REASON = f"Enter a reason of 1 to {DISRUPTION_REASON_MAX} characters."
PAST_START = "Pick a start date from today on."
STARTED = "This disruption has started. Its start date stays {on}."
ENDED = "This disruption has ended. It can no longer change."
PAST_END = "Pick an end date from yesterday on."
TOO_LONG = f"A disruption lasts {DISRUPTION_MAX_DAYS} days at most."
TOO_FAR = "Pick a start date within a year."
OVERLAP = "This range overlaps the disruption of {range}."
TUNE_UP = "The tune-up race {name} is on {on}. Pick other dates, or remove the race first."
GOAL_EVENT = "The goal event is on {on}. Pick dates before it."

REDUCED_RUN = "Short and easy for the disruption"
"""The description of a run that a reduced disruption made short and easy."""

WAITING_ENDED = "A disruption changed these sessions. Nothing changed."
"""The reason of a waiting proposal that a saved disruption ended."""
PROPOSAL_ENDED = "The disruption changed. Nothing changed."
"""The reason of the waiting proposal of a disruption whose dates or mode changed."""
REMOVED = "The disruption was removed. Nothing changed."
"""The reason of the waiting proposal of a deleted disruption."""


def inside(disruption: Disruption, on: date) -> bool:
    """Whether the day is in the range. A range with no end date is open."""
    ends_on = disruption.ends_on
    return disruption.starts_on <= on and (ends_on is None or on <= ends_on)


def disrupted_day(on: date, disruptions: Sequence[Disruption]) -> bool:
    """Whether the day is in a disruption. A session on it is ruled by the disruption: no
    adjustment moves or edits it, a hand move included."""
    return any(inside(d, on) for d in disruptions)


def forced_sessions(
    moves: Sequence[Adjustment], disruptions: Sequence[Disruption]
) -> frozenset[tuple[int | None, date]]:
    """The id and the day of each session that the runner forced onto a day in a disruption, from
    the log rows of the moves by hand. The rules of a disruption skipped a session that was there
    before it, so a session still open there was forced. A sick day comes one at a time: only a
    move on the day itself is forced, as a move onto a later day found it not sick yet."""
    return frozenset(
        (s.id, s.on)
        for row in moves
        for s in (c.after for c in row.changes)
        if s is not None
        and (ranges := [d for d in disruptions if inside(d, s.on)])
        and all(
            d.mode is not DisruptionMode.SICK or s.on == row.at.astimezone().date() for d in ranges
        )
    )


def proposal_key(disruption: Disruption) -> str:
    """The key of the one proposal of the disruption at its revision: a double submit starts
    one, and an edit of its dates or mode a new one."""
    return f"disruption:{disruption.id}:{disruption.revision}"


def proposes(disruption: Disruption) -> bool:
    """Whether the disruption lasts long enough for Claude to propose the weeks near it."""
    ends_on = disruption.ends_on or disruption.starts_on
    return (ends_on - disruption.starts_on).days + 1 >= DISRUPTION_PROPOSAL_MIN_DAYS


def nearby[S: RunSession | LiftingSession](
    sessions: Sequence[S], disruption: Disruption, disruptions: Sequence[Disruption]
) -> tuple[S, ...]:
    """The sessions of the weeks near the disruption, from `DISRUPTION_NEARBY_WEEKS` weeks
    before its first week to as many after its last week, on a day in no disruption."""
    ends_on = disruption.ends_on or disruption.starts_on
    weeks = timedelta(weeks=DISRUPTION_NEARBY_WEEKS)
    first = disruption.starts_on - timedelta(days=disruption.starts_on.weekday()) - weeks
    last = ends_on + timedelta(days=6 - ends_on.weekday()) + weeks
    return tuple(
        s for s in sessions if first <= s.on <= last and not disrupted_day(s.on, disruptions)
    )


def eased_until(disruption: Disruption) -> date | None:
    """The last day that the disruption eases: its end, or for a sick entry the last day of the
    ramp after it. None while a sick entry is open."""
    ends_on = disruption.ends_on
    if ends_on is None or not _sick(disruption):
        return ends_on
    return ends_on + timedelta(days=SICK_RAMP_DAYS)


def disrupted_week(starts_on: date, disruptions: Sequence[Disruption], number: int) -> bool:
    """Whether week `number` of a plan that starts on `starts_on` has a day in a disruption, or
    in the ramp after a sick entry (`eased_until`)."""
    monday = starts_on + timedelta(weeks=number - 1)
    week = Disruption(monday, monday + timedelta(days=6))
    return any(_overlap(week, replace(d, ends_on=eased_until(d))) for d in disruptions)


def clean_reason(reason: str) -> str:
    """The reason on one line: control characters and line breaks become spaces, runs of spaces
    one, with no space at the ends. Raise `InvalidDisruptionError` when it is blank or too long."""
    text = "".join(" " if unicodedata.category(c).startswith("C") else c for c in reason)
    text = " ".join(text.split())
    if not text or len(text) > DISRUPTION_REASON_MAX:
        raise InvalidDisruptionError(REASON)
    return text


def _day(on: date) -> str:
    return f"{on:%b} {on.day}"


def _range(d: Disruption) -> str:
    if d.ends_on is None:
        return f"{_day(d.starts_on)} on"
    return f"{_day(d.starts_on)} to {_day(d.ends_on)}"


def overlap(draft: Disruption, others: Sequence[Disruption]) -> str | None:
    """The sentence for the first of `others` that the draft overlaps. None with none. A sick
    entry may overlap a disruption of another mode, and wins on its days: you fall ill on a
    trip. Two sick entries may never overlap."""
    other = next(
        (o for o in others if _overlap(draft, o) and _sick(draft) is _sick(o)),
        None,
    )
    return None if other is None else OVERLAP.format(range=_range(other))


def _sick(d: Disruption) -> bool:
    return d.mode is DisruptionMode.SICK


def as_of(disruptions: Sequence[Disruption], today: date) -> tuple[Disruption, ...]:
    """The disruptions with an open sick entry ending today: its later days are not sick yet.
    Every guardrail and manager reads them so, while the store keeps the open end."""
    return tuple(
        replace(d, ends_on=today, still_open=True) if _sick(d) and d.ends_on is None else d
        for d in disruptions
    )


def _overlap(a: Disruption, b: Disruption) -> bool:
    return (a.ends_on is None or b.starts_on <= a.ends_on) and (
        b.ends_on is None or a.starts_on <= b.ends_on
    )


def check_draft(
    draft: Disruption,
    others: Sequence[Disruption],
    event: Event | None,
    today: date,
    *,
    editing: Disruption | None = None,
) -> Disruption:
    """The draft with its reason cleaned. `others` holds the stored disruptions, `event` the goal
    event of the active plan, and `editing` the stored disruption that the draft changes.

    Raise `InvalidDisruptionError` with the sentence of the first problem, and its subclass
    `DisruptionOverlapError` for an overlap."""
    rest = [o for o in others if editing is None or o.id != editing.id]
    problem = _shape(draft) or _dates(draft, editing, today)
    if problem is None and (clash := overlap(draft, rest)) is not None:
        raise DisruptionOverlapError(clash)
    problem = problem or _clash(draft, event)
    if problem is not None:
        raise InvalidDisruptionError(problem)
    return replace(draft, reason=clean_reason(draft.reason))


def _shape(draft: Disruption) -> str | None:
    if draft.ends_on is None:
        return NO_END
    if draft.ends_on < draft.starts_on:
        return END_BEFORE_START
    if draft.mode is DisruptionMode.SICK:
        return SICK
    try:
        clean_reason(draft.reason)
    except InvalidDisruptionError:
        return REASON
    return None


def _dates(draft: Disruption, editing: Disruption | None, today: date) -> str | None:
    """The problem with the dates of a draft that `_shape` passed."""
    ends_on = draft.ends_on or draft.starts_on
    started = editing is not None and editing.starts_on <= today
    if editing is not None and editing.ends_on is not None and editing.ends_on < today:
        return ENDED
    if editing is not None and started and draft.starts_on != editing.starts_on:
        return STARTED.format(on=_day(editing.starts_on))
    if not started and draft.starts_on < today:
        return PAST_START
    if started and ends_on < today - timedelta(days=1):
        return PAST_END
    if (ends_on - draft.starts_on).days + 1 > DISRUPTION_MAX_DAYS:
        return TOO_LONG
    return TOO_FAR if draft.starts_on > today + timedelta(days=DISRUPTION_MAX_AHEAD_DAYS) else None


def _clash(draft: Disruption, event: Event | None) -> str | None:
    """The first tune-up race or goal event day in the range."""
    if event is None:
        return None
    for race in event.tune_ups:
        if inside(draft, race.run_on):
            return TUNE_UP.format(name=race.name, on=_day(race.run_on))
    return GOAL_EVENT.format(on=_day(event.run_on)) if inside(draft, event.run_on) else None


def _reduced_m(zones: PaceZones, unit: DistanceUnit) -> float:
    """The distance of `REDUCED_RUN_MAX_MIN` minutes at the slow end of the easy zone, floored to
    0.1 of the runner's unit."""
    return easy_m(REDUCED_RUN_MAX_MIN, zones, unit)


def easy_m(minutes: float, zones: PaceZones, unit: DistanceUnit) -> float:
    """The distance of `minutes` at the slow end of the easy zone, floored to 0.1 of the unit."""
    easy = next(z for z in zones.zones if z.name is PaceZoneName.EASY)
    per = meters_per(unit)
    tenths = floor(minutes * 60 / easy.slow_s_per_km * 1000 / per * 10 + 1e-9)
    return tenths / 10 * per


def skips(session: RunSession | LiftingSession, disruption: Disruption) -> bool:
    """Whether the rules of the disruption skip the session: a lifting session, and a run other
    than a race in off or sick mode."""
    if isinstance(session, RunSession) and session.run_type is RunType.RACE:
        return False
    return isinstance(session, LiftingSession) or disruption.mode is not DisruptionMode.REDUCED


def ruled[S: RunSession | LiftingSession](
    session: S, disruption: Disruption, zones: PaceZones, unit: DistanceUnit
) -> S:
    """The session as the mode of the disruption leaves it. A lifting session is skipped, and so
    is a run in off mode. A run in reduced mode becomes easy, and no longer than the limit: an
    easy run within it stays as it is."""
    if isinstance(session, LiftingSession) or disruption.mode is not DisruptionMode.REDUCED:
        return replace(session, state=SessionState.SKIPPED)
    easy, most = RunType.EASY, _reduced_m(zones, unit)
    if session.run_type is easy and session.distance_m <= most:
        return session
    return replace(
        session,
        run_type=easy,
        pace_zone=ZONE_OF[easy],
        description=REDUCED_RUN,
        distance_m=min(session.distance_m, most),
        steps=(),
    )


def rulable(session: PlanSession) -> bool:
    """A planned session with no link and no hand mark, and not a race."""
    if isinstance(session, RunSession) and session.run_type is RunType.RACE:
        return False
    marked = isinstance(session, LiftingSession) and session.mark is not None
    return session.state is SessionState.PLANNED and session.activity is None and not marked


def rule_changes(
    plan: Plan, disruption: Disruption, zones: PaceZones, unit: DistanceUnit, today: date
) -> tuple[AdjustedSession, ...]:
    """Each open session in the range, from today on, before and after the rules, by date. A
    completed, partial, missed, skipped, linked or marked session stays, and so do races and
    mobility sessions."""
    pairs = [
        AdjustedSession(s, after)
        for s in (*plan.sessions, *plan.lifts)
        if inside(disruption, s.on) and s.on >= today and rulable(s)
        if (after := ruled(s, disruption, zones, unit)) != s
    ]
    return tuple(sorted(pairs, key=lambda c: c.before.on if c.before else date.max))


def kept_in_range(plan: Plan, disruption: Disruption, today: date) -> tuple[PlanSession, ...]:
    """The sessions in the range that the rules leave as they are: done, linked, marked or past,
    by date. A skipped session is not among them."""
    kept = [
        s
        for s in (*plan.sessions, *plan.lifts)
        if inside(disruption, s.on) and s.state is not SessionState.SKIPPED
        if not (s.on >= today and rulable(s))
    ]
    return tuple(sorted(kept, key=lambda s: s.on))


def rule_reason(disruption: Disruption, changes: Sequence[AdjustedSession], kept: int) -> str:
    """The log text of the rule changes, with the count of the sessions in the range that stay."""
    after = [c.after for c in changes if c.after is not None]
    shorter = sum(isinstance(s, RunSession) and s.state is SessionState.PLANNED for s in after)
    runs = sum(isinstance(s, RunSession) and s.state is SessionState.SKIPPED for s in after)
    lifts = sum(isinstance(s, LiftingSession) for s in after)
    parts = [
        f"{n} {text}"
        for n, text in (
            (shorter, "run(s) made short and easy"),
            (runs, "run(s) skipped"),
            (lifts, "lifting session(s) skipped"),
        )
        if n
    ]
    text = f"{disruption.mode.value.capitalize()} disruption {_range(disruption)}: "
    text += ", ".join(parts) + ", by rule with no approval."
    return text + (f" {kept} session(s) in the range stay as they are." if kept else "")


def apply_rules(
    proposal: Proposal, disruptions: Sequence[Disruption], zones: PaceZones, unit: DistanceUnit
) -> Proposal:
    """The proposal with the rules of each disruption applied to its sessions in a range: for a
    build, a recovery block or the weeks that a weekly review adds. The skeleton stays."""

    # A sick entry wins on its days.
    ordered = sorted(disruptions, key=lambda d: not _sick(d))

    def at[S: RunSession | LiftingSession](s: S) -> S:
        d = next((d for d in ordered if inside(d, s.on)), None)
        return s if d is None or not rulable(s) else ruled(s, d, zones, unit)

    return replace(
        proposal,
        sessions=tuple(at(s) for s in proposal.sessions),
        lifts=tuple(at(s) for s in proposal.lifts),
    )


def week_rules(
    added: Proposal,
    final: Proposal,
    disruptions: Sequence[Disruption],
    zones: PaceZones,
    unit: DistanceUnit,
) -> tuple[WeekRules, ...]:
    """The changes that the rules of each reduced or off disruption make to the sessions that a
    weekly review adds. `added` holds the sessions before any rule, and `final` the same ones as
    the plan takes them. A sick entry has none: its days are past."""
    pairs = (
        *zip(added.sessions, final.sessions, strict=True),
        *zip(added.lifts, final.lifts, strict=True),
    )
    found: list[WeekRules] = []
    for d in disruptions:
        if _sick(d):
            continue
        changes = tuple(
            AdjustedSession(before, after)
            for before, after in sorted(pairs, key=lambda p: p[0].on)
            if inside(d, before.on) and rulable(before) and ruled(before, d, zones, unit) != before
        )
        if changes:
            found.append(WeekRules(d, changes, rule_reason(d, changes, 0)))
    return tuple(found)


def _logged[S: RunSession | LiftingSession](session: S) -> S:
    """The session as the log keeps it: no link and no hand mark."""
    session = replace(session, activity=None, manual_link=False)
    return replace(session, mark=None) if isinstance(session, LiftingSession) else session


def _found(
    sessions: Sequence[PlanSession],
    after: PlanSession,
    taken: set[int | None],
    *,
    rolled: bool,
) -> PlanSession | None:
    """The session that a rule change left as `after`: by id in its own plan, or by its date,
    kind and ruled content in a plan that a roll copied it into, with new ids."""
    if not rolled:
        return next((s for s in sessions if s.id == after.id and type(s) is type(after)), None)
    return next(
        (
            s
            for s in sessions
            if s.id not in taken
            and type(s) is type(after)
            and _logged(s) == replace(after, id=s.id)
        ),
        None,
    )


def _ruled_session(
    plan: Plan,
    row: Adjustment,
    after: PlanSession,
    taken: Collection[int | None],
    rolled_from: Collection[int],
) -> PlanSession | None:
    """The session of the plan that a rule change of `row` left as `after`, as `_found` finds it.
    A link, a hand mark, a done or missed state or a past day does not hide it."""
    own = row.plan_id == plan.id
    if not own and row.plan_id not in rolled_from:
        return None
    sessions: list[PlanSession] = [*plan.sessions, *plan.lifts]
    return next(
        (
            s
            for s in sessions
            if type(s) is type(after) and s.id not in taken
            if (
                s.id == after.id
                if own
                else replace(_logged(s), id=after.id, state=after.state) == after
            )
        ),
        None,
    )


def originals(
    plan: Plan, rule_rows: Sequence[Adjustment], *, rolled_from: Collection[int]
) -> dict[int, RunSession]:
    """The run before the rules, by the id of each run of the plan that the rule changes
    (`rule_rows`) made another run. `rolled_from` holds the plans that `plan` rolled from. A
    skipped run keeps its content, so it has none, and neither has a run of a rebuilt plan."""
    found: dict[int, RunSession] = {}
    for row in rule_rows:
        for change in row.changes:
            before, after = change.before, change.after
            if not isinstance(before, RunSession) or not isinstance(after, RunSession):
                continue
            if replace(before, state=after.state) == after:
                continue
            run = _ruled_session(plan, row, after, found.keys(), rolled_from)
            if run is not None and run.id is not None:
                found[run.id] = before
    return found


def standing_changes(
    plan: Plan,
    rule_rows: Sequence[Adjustment],
    from_day: date,
    *,
    rolled_from: Collection[int],
) -> tuple[AdjustedSession, ...]:
    """The rule changes that an edit from `from_day` leaves alone: those of the days before it,
    and of a session done or missed since. They still hold, so the new rule row logs them again,
    with the ids of the plan as it is now."""
    standing: list[AdjustedSession] = []
    taken: set[int | None] = set()
    for row in rule_rows:
        for change in row.changes:
            before, after = change.before, change.after
            if before is None or after is None:
                continue
            session = _ruled_session(plan, row, after, taken, rolled_from)
            done = session is not None and (
                not _open(session) or session.state is SessionState.MISSED
            )
            if after.on >= from_day and not done:
                continue
            if session is None:
                standing.append(change)
                continue
            taken.add(session.id)
            standing.append(
                AdjustedSession(replace(before, id=session.id), replace(after, id=session.id))
            )
    return tuple(standing)


def restore_changes(
    plan: Plan,
    rule_rows: Sequence[Adjustment],
    disruption: Disruption,
    from_day: date,
    *,
    rolled_from: Collection[int],
) -> tuple[tuple[AdjustedSession, ...], int]:
    """The sessions in the range of the disruption, from `from_day` on, that its rule changes
    (`rule_rows`) left, each back to its before and planned, by date, and the count of those
    that stay as they are. A session stays when it is linked, marked, moved, done or changed by
    a later adjustment. A rule row of an earlier plan counts only when a roll copied its sessions
    into `plan`: `rolled_from` holds the plans that `plan` rolled from. After a rebuild or a
    recovery block a reduced run cannot be restored, and stays. A skipped session in the range
    with no rule change, which the rules of a build skipped, is planned again: its content never
    changed."""
    sessions: list[PlanSession] = [*plan.sessions, *plan.lifts]
    taken: set[int | None] = set()
    pairs: list[AdjustedSession] = []
    missing: list[PlanSession] = []
    kept = 0
    for row in rule_rows:
        rolled = row.plan_id in rolled_from
        for change in row.changes:
            before, after = change.before, change.after
            if before is None or after is None or after.on < from_day:
                continue
            if not inside(disruption, after.on):
                continue
            if row.plan_id != plan.id and not rolled:
                missing.append(after)
                continue
            found = _found(sessions, after, taken, rolled=rolled)
            taken.add(None if found is None else found.id)
            if found is None or not _open(found) or _logged(found) != replace(after, id=found.id):
                kept += 1
                continue
            pairs.append(
                AdjustedSession(found, replace(before, id=found.id, state=SessionState.PLANNED))
            )
    pairs.extend(
        AdjustedSession(s, replace(s, state=SessionState.PLANNED))
        for s in sessions
        if s.id not in taken and s.state is SessionState.SKIPPED and _open(s)
        if inside(disruption, s.on) and s.on >= from_day
    )
    # A change of another plan stays, unless that plan's own skipped session on its day came back.
    back = {(type(c.before), c.before.on) for c in pairs if c.before is not None}
    kept += sum((type(a), a.on) not in back for a in missing)
    return tuple(sorted(pairs, key=lambda c: c.before.on if c.before else date.max)), kept


def planned_again(writes: Sequence[AdjustedSession]) -> tuple[AdjustedSession, ...]:
    """The runs that a restore puts back from skipped to planned. Each must find its day free of
    any other run, as a move does (`run_clash`)."""
    return tuple(
        c
        for c in writes
        if isinstance(c.after, RunSession)
        and c.before is not None
        and c.before.state is SessionState.SKIPPED
        and c.after.state is SessionState.PLANNED
    )


def _open(session: PlanSession) -> bool:
    """No link and no hand mark."""
    marked = isinstance(session, LiftingSession) and session.mark is not None
    return session.activity is None and not marked
