"""The link function: it pairs activities with the sessions of a plan and sets the session states.

An activity can link to a session on its local date: a run to a run session, a strength
activity to a lifting session. On that day the nearest session wins, by distance for a run and
by duration for a lift, however far off it is. Each activity links to one session at most and
each session to one activity at most. The matching never looks at session ids or at the order
of the input, because the ids change each time a plan is approved.
"""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from math import inf

from run_app.lifting import minutes
from run_app.models import (
    Activity,
    ActivityType,
    Lap,
    LiftingSession,
    PaceZone,
    RepScore,
    RepVerdict,
    RunSession,
    SessionState,
)

PARTIAL_SHARE = 0.8
"""A run session is partial when its activity covers less than this share of the planned
distance. An activity with no distance is never partial."""


def run_state(run: RunSession, today: date) -> SessionState:
    """Completed or partial when linked. Otherwise skipped stays, a past day is missed, and a
    day from today on is planned."""
    if run.activity is not None:
        distance = run.activity.distance_m
        if distance is not None and distance < PARTIAL_SHARE * run.distance_m:
            return SessionState.PARTIAL
        return SessionState.COMPLETED
    return _unlinked(run.state, run.on, today)


def lift_state(lift: LiftingSession, today: date) -> SessionState:
    """Completed when linked or marked by hand. Otherwise as `run_state`."""
    if lift.activity is not None or lift.mark is not None:
        return SessionState.COMPLETED
    return _unlinked(lift.state, lift.on, today)


def _unlinked(state: SessionState, on: date, today: date) -> SessionState:
    if state is SessionState.SKIPPED:
        return SessionState.SKIPPED
    if on < today:
        return SessionState.MISSED
    return SessionState.PLANNED


def link_sessions(
    runs: Sequence[RunSession],
    lifts: Sequence[LiftingSession],
    activities: Sequence[Activity],
    today: date,
) -> tuple[tuple[RunSession, ...], tuple[LiftingSession, ...]]:
    """Every session in its input order, with its linked activity, or None, and its state.

    The links come again from the start: a link or state that a session holds already does not
    count, apart from a skipped state and a hand mark.
    """
    run_links = _assign(
        runs,
        [a for a in activities if a.type is ActivityType.RUN],
        lambda a, s: inf if a.distance_m is None else abs(a.distance_m - s.distance_m),
        lambda s: (-s.distance_m, s.run_type.value, s.description),
    )
    lift_links = _assign(
        lifts,
        [a for a in activities if a.type is ActivityType.STRENGTH],
        lambda a, s: abs(a.duration_s - minutes(s) * 60),
        lambda s: (-minutes(s), "", s.description),
    )
    linked_runs = (replace(s, activity=run_links.get(i)) for i, s in enumerate(runs))
    linked_lifts = (replace(s, activity=lift_links.get(i)) for i, s in enumerate(lifts))
    return (
        tuple(replace(s, state=run_state(s, today)) for s in linked_runs),
        tuple(replace(s, state=lift_state(s, today)) for s in linked_lifts),
    )


def _assign[S: RunSession | LiftingSession](
    sessions: Sequence[S],
    activities: Sequence[Activity],
    cost: Callable[[Activity, S], float],
    content: Callable[[S], tuple[float, str, str]],
) -> dict[int, Activity]:
    """The activity of each linked session, by its position in `sessions`.

    The pairs go in order of cost, then the earlier activity, then the Garmin id, then the
    longer session and its type and description. A pair is taken when neither side is linked.
    """
    pairs = sorted(
        (
            (cost(a, s), a.started_at_local, a.garmin_id, content(s), i, a)
            for a in activities
            for i, s in enumerate(sessions)
            if s.on == a.started_at_local.date()
        ),
        key=lambda pair: pair[:4],
    )
    links: dict[int, Activity] = {}
    used: set[int] = set()
    for *_, i, activity in pairs:
        if i not in links and activity.garmin_id not in used:
            links[i] = activity
            used.add(activity.garmin_id)
    return links


def shows_unplanned(
    activity: Activity, session: RunSession | LiftingSession | None, first_plan_day: date | None
) -> bool:
    """Whether the activity shows as unplanned: no session links to it, and it started on or
    after the first day of any approved plan. An activity from before the first plan is not."""
    return (
        session is None
        and first_plan_day is not None
        and activity.started_at_local.date() >= first_plan_day
    )


def unplanned(
    activities: Sequence[Activity],
    runs: Sequence[RunSession],
    lifts: Sequence[LiftingSession],
) -> tuple[Activity, ...]:
    """The activities that no session links to, in their input order."""
    linked = {s.activity.garmin_id for s in (*runs, *lifts) if s.activity is not None}
    return tuple(a for a in activities if a.garmin_id not in linked)


def rep_score(lap: Lap, zone: PaceZone) -> RepScore | None:
    """Score a rep against the pace zone of its hard session.

    A pace from the fast bound to the slow bound, both included, is in the zone. There is no
    tolerance: the zone is already a range. Off the zone, `off_s_per_km` is the distance to the
    nearer bound. A lap with no distance or no time gets no score.
    """
    if lap.distance_m <= 0 or lap.timer_s <= 0:
        return None
    pace = lap.timer_s * 1000 / lap.distance_m
    if pace < zone.fast_s_per_km:
        return RepScore(RepVerdict.FAST, zone.fast_s_per_km - pace)
    if pace > zone.slow_s_per_km:
        return RepScore(RepVerdict.SLOW, pace - zone.slow_s_per_km)
    return RepScore(RepVerdict.IN_ZONE, 0.0)
