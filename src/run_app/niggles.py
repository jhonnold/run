"""What an open niggle does to the sessions from today on, by rule with no approval and no Claude
call, and whether a niggle can be saved. The skeleton, races, done sessions and mobility stay."""

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta

from run_app.disruptions import easy_m, rulable
from run_app.errors import InvalidNiggleError
from run_app.guardrail_limits import (
    NIGGLE_BACKDATE_DAYS,
    NIGGLE_EXERCISES,
    NIGGLE_HARD_SEVERITY,
    NIGGLE_LONG_RUN_MAX_MIN,
    NIGGLE_SEVERE_RUN_MAX_MIN,
    NIGGLE_SEVERITY_MAX,
    NIGGLE_WORDS,
    within,
)
from run_app.lifting import exercise_name
from run_app.models import (
    AdjustedSession,
    BodyPart,
    DistanceUnit,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
    Niggle,
    PaceZoneName,
    PaceZones,
    Plan,
    PlanSession,
    Proposal,
    RunSession,
    RunType,
    SessionState,
    Side,
)
from run_app.plan import ZONE_OF
from run_app.steps import fit_steps
from run_app.units import METERS_PER_MILE

SEVERITY = f"Pick a severity from 1 to {NIGGLE_SEVERITY_MAX}."
FUTURE_START = "Pick a start date up to today."
OLD_START = f"Pick a start date in the last {NIGGLE_BACKDATE_DAYS} days."
OPEN = "Your {name} niggle is open since {on}. Update its severity instead."
RESOLVED = "This niggle is resolved. It can no longer change."

NIGGLE_RUN = "Flat and even, for the niggle"
"""The description of a run that a niggle changed: it holds no word of `NIGGLE_WORDS`."""
NIGGLE_LIFT = "{sets} fewer, for the niggle"
"""The description of a lifting session that lost exercises to a niggle, with the sets that they
held, for example "6 sets fewer, for the niggle". It is text for the runner only."""
_FLOOR_M = METERS_PER_MILE / 10
"""The most that `easy_m` floors a cap away: 0.1 of a mile."""

_STEMS = "|".join(w.removesuffix("e") for w in NIGGLE_WORDS)
_WORDS = re.compile(rf"\b(?:up|down)?(?:{_STEMS})\w*+(?!-free)", re.IGNORECASE)
"""A word of `NIGGLE_WORDS` by its stem ("Hilly", "Striding", "Downhill"), and not "hill-free"."""
_HARD = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})

_PARTS = {BodyPart.ACHILLES: "Achilles"}


def name(niggle: Niggle) -> str:
    """ "Left Achilles", "Right knee" or "Back (both sides)"."""
    text = _name(niggle)
    return text[0].upper() + text[1:]


def _name(niggle: Niggle) -> str:
    part = _PARTS.get(niggle.body_part, niggle.body_part.value)
    return f"{part} (both sides)" if niggle.side is Side.BOTH else f"{niggle.side} {part}"


def check_niggle(
    draft: Niggle, others: Sequence[Niggle], today: date, *, editing: Niggle | None = None
) -> Niggle:
    """The draft, checked. `others` holds the stored niggles, and `editing` the stored niggle
    whose severity the draft changes: its start date stays. Raise `InvalidNiggleError` with the
    sentence of the first problem."""
    if editing is not None and editing.resolved_on is not None:
        raise InvalidNiggleError(RESOLVED)
    if not 1 <= draft.severity <= NIGGLE_SEVERITY_MAX:
        raise InvalidNiggleError(SEVERITY)
    if editing is not None:
        return replace(editing, severity=draft.severity)
    if draft.starts_on > today:
        raise InvalidNiggleError(FUTURE_START)
    if draft.starts_on < today - timedelta(days=NIGGLE_BACKDATE_DAYS):
        raise InvalidNiggleError(OLD_START)
    if (problem := open_clash(draft, others)) is not None:
        raise InvalidNiggleError(problem)
    return replace(draft, id=None, resolved_on=None)


def open_clash(draft: Niggle, others: Sequence[Niggle]) -> str | None:
    """The sentence for an open niggle of `others` with the body part and side of the draft.
    None with none."""
    same = next(
        (
            o
            for o in others
            if o.resolved_on is None and (draft.id is None or o.id != draft.id)
            if (o.body_part, o.side) == (draft.body_part, draft.side)
        ),
        None,
    )
    if same is None:
        return None
    return OPEN.format(name=_name(same), on=f"{same.starts_on:%b} {same.starts_on.day}")


def banned(niggles: Sequence[Niggle]) -> frozenset[ExerciseKey]:
    """The lifting exercises that the niggles rule out: those that load each body part."""
    return frozenset(e for n in niggles for e in NIGGLE_EXERCISES[n.body_part])


def severe(niggles: Sequence[Niggle]) -> bool:
    """Whether a niggle is at `NIGGLE_HARD_SEVERITY` or more: no hard session, and short runs."""
    return any(n.severity >= NIGGLE_HARD_SEVERITY for n in niggles)


def limit_lines(niggles: Sequence[Niggle]) -> tuple[str, ...]:
    """The limits of the niggles together, one line each, for the form, the page and the log.
    None with no niggle."""
    if not niggles:
        return ()
    lines = ["No hills and no strides"]
    if severe(niggles):
        lines += ["No hard session", f"Each run at most {NIGGLE_SEVERE_RUN_MAX_MIN} min"]
    else:
        lines.append(f"Long run at most {NIGGLE_LONG_RUN_MAX_MIN} min")
    out = sorted(banned(niggles), key=list(ExerciseKey).index)
    if out:
        lines.append("No " + ", ".join(exercise_name(e) for e in out))
    return tuple(lines)


def from_today(niggles: Sequence[Niggle], today: date) -> tuple[Niggle, ...]:
    """The open niggles, each from today at the latest: the rules never change a past day. Every
    guardrail and rule reads them so, while the store keeps the start date."""
    return tuple(
        replace(n, starts_on=max(n.starts_on, today)) for n in niggles if n.resolved_on is None
    )


def niggled_week(starts_on: date, niggles: Sequence[Niggle], number: int) -> bool:
    """Whether an open niggle limits a day of week `number` of a plan that starts on
    `starts_on`: it starts on or before the week's Sunday."""
    sunday = starts_on + timedelta(weeks=number - 1, days=6)
    return any(n.resolved_on is None and n.starts_on <= sunday for n in niggles)


def _on(niggles: Sequence[Niggle], on: date) -> list[Niggle]:
    return [n for n in niggles if n.resolved_on is None and n.starts_on <= on]


def _cap_min(run: RunSession, niggles: Sequence[Niggle]) -> int | None:
    if severe(niggles):
        return NIGGLE_SEVERE_RUN_MAX_MIN
    return NIGGLE_LONG_RUN_MAX_MIN if run.run_type is RunType.LONG else None


def _easy_min(distance_m: float, zones: PaceZones) -> float:
    easy = next(z for z in zones.zones if z.name is PaceZoneName.EASY)
    return distance_m / 1000 * easy.slow_s_per_km / 60


def cap_m(run: RunSession, niggles: Sequence[Niggle], zones: PaceZones) -> float | None:
    """The distance of the cap of the niggles on the run's day at the slow end of the easy zone,
    before `easy_m` floors it. None when no cap limits the run."""
    limits = _on(niggles, run.on)
    cap = _cap_min(run, limits) if limits else None
    if cap is None:
        return None
    easy = next(z for z in zones.zones if z.name is PaceZoneName.EASY)
    return cap * 60 / easy.slow_s_per_km * 1000


def capped(run: RunSession, niggles: Sequence[Niggle], zones: PaceZones) -> bool:
    """Whether the run is at the cap of the niggles on its day, as `niggled` leaves a run that it
    shortens: from the cap floored by 0.1 of a mile up to the cap."""
    cap = cap_m(run, niggles, zones)
    return cap is not None and cap - _FLOOR_M <= run.distance_m and within(run.distance_m, cap)


def ruled_out_sets(lift: LiftingSession, niggles: Sequence[Niggle]) -> int:
    """The sets of the exercises that the rule took out of the lifting session and that the
    niggles on its day rule out: a week may hold fewer lift sets by these only. The description
    never counts."""
    out = banned(_on(niggles, lift.on))
    return sum(e.sets for e in lift.ruled_out if e.exercise in out)


def _fewer(ruled_out: Sequence[LiftExercise]) -> str:
    sets = sum(e.sets for e in ruled_out)
    return NIGGLE_LIFT.format(sets=f"{sets} set" if sets == 1 else f"{sets} sets")


def emptied(lift: LiftingSession, niggles: Sequence[Niggle]) -> bool:
    """Whether the lifting session is skipped because the niggles on its day rule out each of its
    exercises, as `niggled` leaves it."""
    out = banned(_on(niggles, lift.on))
    skipped = lift.state is SessionState.SKIPPED and bool(lift.exercises)
    return skipped and all(e.exercise in out for e in lift.exercises)


def _lift_problem(session: LiftingSession, limits: Sequence[Niggle]) -> str | None:
    out = banned(limits)
    hit = next((e.exercise for e in session.exercises if e.exercise in out), None)
    if hit is None:
        return None
    who = next(n for n in limits if hit in NIGGLE_EXERCISES[n.body_part])
    return (
        f"The lifting session on {session.on} has {exercise_name(hit)}, which the "
        f"{_name(who)} niggle rules out."
    )


def _problem(session: PlanSession, niggles: Sequence[Niggle], zones: PaceZones) -> str | None:
    """What in the content of the session breaks the niggles that limit its day, whatever its
    state."""
    limits = _on(niggles, session.on)
    if not limits:
        return None
    if isinstance(session, LiftingSession):
        return _lift_problem(session, limits)
    if severe(limits) and session.run_type in _HARD:
        return (
            f"The run on {session.on} is a hard session, which a niggle at "
            f"{NIGGLE_HARD_SEVERITY} of {NIGGLE_SEVERITY_MAX} or more rules out."
        )
    if _WORDS.search(session.description):
        return f"The run on {session.on} has hills or strides, which an open niggle rules out."
    cap = _cap_min(session, limits)
    if cap is not None and not within(_easy_min(session.distance_m, zones), cap):
        return (
            f"The run on {session.on} takes more than {cap} min at the slow end of the easy "
            "zone, the limit of an open niggle."
        )
    return None


def breaks(session: PlanSession, niggles: Sequence[Niggle], zones: PaceZones) -> str | None:
    """The sentence of the first limit that a planned session breaks, with no link and no hand
    mark and not a race, on a day of the niggles. None when it breaks none."""
    return _problem(session, niggles, zones) if rulable(session) else None


def niggled[S: RunSession | LiftingSession](
    session: S, niggles: Sequence[Niggle], zones: PaceZones, unit: DistanceUnit
) -> S:
    """The session as the niggles that limit its day leave it. A session that breaks none stays
    as it is, and so does a race or a done, linked, marked or skipped session.

    A lifting session loses the exercises that they rule out, and is skipped with its exercises
    when none is left. From `NIGGLE_HARD_SEVERITY` a hard session becomes an easy run. A run with
    hills or strides gets the flat description `NIGGLE_RUN`. A run longer than its cap becomes
    the cap, at the slow end of the easy zone, and keeps its distance and zone before the first
    cap in `uncapped_m` and `uncapped_zone`: a long run stays a long run."""
    if breaks(session, niggles, zones) is None:
        return session
    limits = _on(niggles, session.on)
    if isinstance(session, LiftingSession):
        out = banned(limits)
        left = tuple(e for e in session.exercises if e.exercise not in out)
        if not left:
            return replace(session, state=SessionState.SKIPPED)
        taken = (*session.ruled_out, *(e for e in session.exercises if e.exercise in out))
        return replace(session, exercises=left, ruled_out=taken, description=_fewer(taken))
    after = session
    if severe(limits) and after.run_type in _HARD:
        easy = RunType.EASY
        after = replace(
            after, run_type=easy, pace_zone=ZONE_OF[easy], description=NIGGLE_RUN, steps=()
        )
    if _WORDS.search(after.description):
        after = replace(after, description=NIGGLE_RUN)
    cap = _cap_min(after, limits)
    if cap is not None and not within(_easy_min(after.distance_m, zones), cap):
        first = session.uncapped_m is None
        kept = session.distance_m if first else session.uncapped_m
        zone = session.pace_zone if first else session.uncapped_zone
        shorter = min(after.distance_m, easy_m(cap, zones, unit))
        after = replace(
            after,
            distance_m=shorter,
            uncapped_m=kept,
            uncapped_zone=zone,
            steps=fit_steps(after.steps, shorter, unit),
        )
    return after


def niggle_changes(
    plan: Plan, niggles: Sequence[Niggle], zones: PaceZones, unit: DistanceUnit, today: date
) -> tuple[AdjustedSession, ...]:
    """Each session from today on that the open niggles change, before and after, by date. Pass
    every open niggle: a new one or a new severity together with the others."""
    limits = from_today(niggles, today)
    pairs = [
        AdjustedSession(s, after)
        for s in (*plan.sessions, *plan.lifts)
        if (after := niggled(s, limits, zones, unit)) != s
    ]
    return tuple(sorted(pairs, key=lambda c: c.before.on if c.before else date.max))


def kept_niggled(
    plan: Plan, niggles: Sequence[Niggle], zones: PaceZones, today: date
) -> tuple[PlanSession, ...]:
    """The sessions from today on that break the open niggles and stay as they are: a race, or a
    done, linked or marked session, by date. The runner decides."""
    limits = from_today(niggles, today)
    kept = [
        s
        for s in (*plan.sessions, *plan.lifts)
        if s.state is not SessionState.SKIPPED and not rulable(s)
        if _problem(s, limits, zones) is not None
    ]
    return tuple(sorted(kept, key=lambda s: s.on))


def apply_niggles(
    proposal: Proposal, niggles: Sequence[Niggle], zones: PaceZones, unit: DistanceUnit
) -> Proposal:
    """The proposal with the limits of the niggles applied: for a build, a recovery block, the
    weeks that a weekly review adds and a lift switch, after `apply_rules`. Pass the niggles
    through `from_today`. The skeleton and mobility stay."""
    return replace(
        proposal,
        sessions=tuple(niggled(s, niggles, zones, unit) for s in proposal.sessions),
        lifts=tuple(niggled(s, niggles, zones, unit) for s in proposal.lifts),
    )


def niggle_reason(niggle: Niggle, changes: Sequence[AdjustedSession], kept: int) -> str:
    """The log text of the changes that saving the niggle made."""
    pairs = [(c.before, c.after) for c in changes if c.before is not None and c.after is not None]
    runs = [(b, a) for b, a in pairs if isinstance(b, RunSession) and isinstance(a, RunSession)]
    lifts = [(b, a) for b, a in pairs if isinstance(b, LiftingSession)]
    counts = (
        (
            sum(b.run_type in _HARD and a.run_type is RunType.EASY for b, a in runs),
            "hard session(s) made easy",
        ),
        (
            sum(bool(_WORDS.search(b.description)) for b, _ in runs),
            "run(s) without hills or strides",
        ),
        (sum(a.distance_m < b.distance_m for b, a in runs), "run(s) shorter"),
        (
            sum(a.state is SessionState.PLANNED for _, a in lifts),
            "lifting session(s) with fewer exercises",
        ),
        (sum(a.state is SessionState.SKIPPED for _, a in lifts), "lifting session(s) skipped"),
    )
    parts = ", ".join(f"{n} {text}" for n, text in counts if n)
    text = f"{name(niggle)} niggle at {niggle.severity} of {NIGGLE_SEVERITY_MAX}: {parts}"
    text += ", by rule with no approval."
    return text + (f" {kept} session(s) stay as they are." if kept else "")
