"""The link function: it pairs activities with the sessions of a plan and sets the session states.

An activity can link to a session on its local date: a run to a run session, a strength
activity to a lifting session. On that day the nearest session wins, by distance for a run and
by duration for a lift, however far off it is. Each activity links to one session at most and
each session to one activity at most. The matching never looks at session ids or at the order
of the input, because the ids change each time a plan is approved.

A manual link, which the runner set by hand, takes priority: its session keeps its activity, and
neither takes part in the matching. An activity whose link the runner removed takes no
automatic link; the session that it left is free for another activity of its day.

A lifting session can also link to one Hevy workout, which `workout_links` links first.

A session with no activity and no hand mark is missed after its day, unless a day up to
`excused_through` excuses it: the first week of a recovery block is optional, so its sessions
become skipped. A mobility session links to no activity: only a hand mark completes it.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import date
from math import inf

from run_app.hevy import HevyWorkout
from run_app.lifting import minutes
from run_app.models import (
    Activity,
    ActivityMove,
    ActivityType,
    Lap,
    LiftingSession,
    LinkPreview,
    MobilitySession,
    PaceZone,
    PlanSession,
    RepScore,
    RepVerdict,
    RunSession,
    SessionChange,
    SessionState,
)
from run_app.plan import week_of
from run_app.workout_links import WorkoutMove, WorkoutPreview, overlaps

PARTIAL_SHARE = 0.8
"""A run session is partial when its activity covers less than this share of the planned
distance. An activity with no distance is never partial."""


def run_state(run: RunSession, today: date, excused_through: date | None = None) -> SessionState:
    """Completed or partial when linked. Otherwise skipped stays, a past day is missed, or
    skipped up to `excused_through`, and a day from today on is planned."""
    if run.activity is not None:
        distance = run.activity.distance_m
        if distance is not None and distance < PARTIAL_SHARE * run.distance_m:
            return SessionState.PARTIAL
        return SessionState.COMPLETED
    return _unlinked(run.state, run.on, today, excused_through)


def lift_state(
    lift: LiftingSession, today: date, excused_through: date | None = None
) -> SessionState:
    """Completed when linked to an activity or a Hevy workout, or marked by hand. Otherwise as
    `run_state`."""
    if lift.activity is not None or lift.mark is not None or lift.hevy_workout_id is not None:
        return SessionState.COMPLETED
    return _unlinked(lift.state, lift.on, today, excused_through)


def mobility_state(
    mobility: MobilitySession, today: date, excused_through: date | None = None
) -> SessionState:
    """Completed when marked by hand. Otherwise as `run_state`."""
    if mobility.mark is not None:
        return SessionState.COMPLETED
    return _unlinked(mobility.state, mobility.on, today, excused_through)


def _unlinked(
    state: SessionState, on: date, today: date, excused_through: date | None
) -> SessionState:
    if state is SessionState.SKIPPED:
        return SessionState.SKIPPED
    if on < today:
        excused = excused_through is not None and on <= excused_through
        return SessionState.SKIPPED if excused else SessionState.MISSED
    return SessionState.PLANNED


def link_sessions(  # noqa: PLR0913 - the excuse is a keyword of the recovery block
    runs: Sequence[RunSession],
    lifts: Sequence[LiftingSession],
    activities: Sequence[Activity],
    today: date,
    removed: Collection[int] = frozenset(),
    *,
    excused_through: date | None = None,
    workouts: Sequence[HevyWorkout] = (),
) -> tuple[tuple[RunSession, ...], tuple[LiftingSession, ...]]:
    """Every session in its input order, with its linked activity, or None, and its state.

    The links come again from the start: a link or state that a session holds already does not
    count, apart from a manual link, a skipped state and a hand mark. A manual link keeps its
    activity, taken again from `activities` when it is there. The activities in `removed` take
    no automatic link. A session up to `excused_through` is skipped, not missed. A strength
    activity that overlaps the Hevy workout of a lift, among `workouts`, links to that lift
    before the pairing by cost.
    """
    run_links = _links(
        runs,
        [a for a in activities if a.type is ActivityType.RUN],
        removed,
        lambda a, s: inf if a.distance_m is None else abs(a.distance_m - s.distance_m),
        lambda s: (-s.distance_m, s.run_type.value, s.description),
    )
    lift_links = _links(
        lifts,
        [a for a in activities if a.type is ActivityType.STRENGTH],
        removed,
        lambda a, s: abs(a.duration_s - minutes(s) * 60),
        lambda s: (-minutes(s), "", s.description),
        first=lambda free, left: overlaps(free, left, workouts),
    )
    linked_runs = (_linked(s, run_links.get(i)) for i, s in enumerate(runs))
    linked_lifts = (_linked(s, lift_links.get(i)) for i, s in enumerate(lifts))
    return (
        tuple(replace(s, state=run_state(s, today, excused_through)) for s in linked_runs),
        tuple(replace(s, state=lift_state(s, today, excused_through)) for s in linked_lifts),
    )


def _linked[S: RunSession | LiftingSession](s: S, link: tuple[Activity, bool] | None) -> S:
    if link is None:
        return replace(s, activity=None, manual_link=False)
    return replace(s, activity=link[0], manual_link=link[1])


def _links[S: RunSession | LiftingSession](  # noqa: PLR0913 - `first` is the Hevy overlap
    sessions: Sequence[S],
    activities: Sequence[Activity],
    removed: Collection[int],
    cost: Callable[[Activity, S], float],
    content: Callable[[S], tuple[float, str, str]],
    *,
    first: Callable[[list[S], list[Activity]], dict[int, Activity]] | None = None,
) -> dict[int, tuple[Activity, bool]]:
    """The activity of each linked session, and whether the link is manual, by its position.
    `first` pairs some of the free sessions and activities before the pairing by cost."""
    by_id = {a.garmin_id: a for a in activities}
    manual = {
        i: by_id.get(s.activity.garmin_id, s.activity)
        for i, s in enumerate(sessions)
        if s.manual_link and s.activity is not None
    }
    taken = {a.garmin_id for a in manual.values()}
    left = [a for a in activities if a.garmin_id not in taken and a.garmin_id not in removed]
    others = [i for i in range(len(sessions)) if i not in manual]
    paired = {} if first is None else first([sessions[i] for i in others], left)
    early = {others[j]: a for j, a in paired.items()}
    used = {a.garmin_id for a in early.values()}
    free = [i for i in others if i not in early]
    automatic = _assign(
        [sessions[i] for i in free],
        [a for a in left if a.garmin_id not in used],
        cost,
        content,
    )
    return (
        {i: (a, True) for i, a in manual.items()}
        | {i: (a, False) for i, a in early.items()}
        | {free[j]: (a, False) for j, a in automatic.items()}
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


def choose_link(
    runs: Sequence[RunSession],
    lifts: Sequence[LiftingSession],
    activity: Activity,
    session_id: int | None,
    removed: Collection[int],
) -> tuple[tuple[RunSession, ...], tuple[LiftingSession, ...], frozenset[int]]:
    """Apply the runner's choice for the activity: a manual link to the session with the id, or
    with None no session. The session that held the activity lets it go. An activity that the
    chosen session held goes back to the automatic link. The id only names the runner's choice.

    Give the sessions, and the removed activities, that `link_sessions` then links again.
    """

    def chosen[S: RunSession | LiftingSession](s: S) -> S:
        if session_id is not None and s.id == session_id:
            return replace(s, activity=activity, manual_link=True)
        if s.activity is not None and s.activity.garmin_id == activity.garmin_id:
            return replace(s, activity=None, manual_link=False)
        return s

    ids = frozenset(removed)
    return (
        tuple(chosen(s) for s in runs),
        tuple(chosen(s) for s in lifts),
        ids | {activity.garmin_id} if session_id is None else ids - {activity.garmin_id},
    )


def link_preview(
    before_runs: Sequence[RunSession],
    before_lifts: Sequence[LiftingSession],
    after_runs: Sequence[RunSession],
    after_lifts: Sequence[LiftingSession],
    activity: Activity | None,
) -> LinkPreview:
    """What a change of link does, from the sessions before and after it, in the same order.

    The sessions whose link, state or manual flag changes, by date. The activities whose session
    changes: `activity` first, then the others by Garmin id. With None, all by Garmin id.
    """
    before: list[PlanSession] = [*before_runs, *before_lifts]
    after: list[PlanSession] = [*after_runs, *after_lifts]
    changes = sorted(
        (
            SessionChange(b, a)
            for b, a in zip(before, after, strict=True)
            if link_key(b) != link_key(a)
        ),
        key=lambda change: change.after.on,
    )
    activities = {
        s.activity.garmin_id: s.activity for s in (*before, *after) if s.activity is not None
    }
    first = None if activity is None else activity.garmin_id
    if activity is not None:
        activities[activity.garmin_id] = activity
    was = _positions(before)
    now = _positions(after)
    moves = [
        ActivityMove(a, None if now.get(i) is None else after[now[i]])
        for i, a in sorted(activities.items(), key=lambda item: (item[0] != first, item[0]))
        if was.get(i) != now.get(i)
    ]
    return LinkPreview(tuple(moves), tuple(changes))


def workout_preview(  # noqa: PLR0913 - the sessions before and after, as `link_preview`
    before_runs: Sequence[RunSession],
    before_lifts: Sequence[LiftingSession],
    after_runs: Sequence[RunSession],
    after_lifts: Sequence[LiftingSession],
    workout: HevyWorkout,
    *,
    workouts: Mapping[str, HevyWorkout],
) -> WorkoutPreview:
    """What a change of the link of `workout` does, as `link_preview`. The Hevy workouts whose
    lift changes: `workout` first, then the others by Hevy id. `workouts` are the known ones."""
    garmin = link_preview(before_runs, before_lifts, after_runs, after_lifts, None)
    was = {s.hevy_workout_id: i for i, s in enumerate(before_lifts) if s.hevy_workout_id}
    now = {s.hevy_workout_id: i for i, s in enumerate(after_lifts) if s.hevy_workout_id}
    known = {**workouts, workout.id: workout}
    ids = sorted({*was, *now, workout.id}, key=lambda i: (i != workout.id, i))
    moves = tuple(
        WorkoutMove(known[i], None if (at := now.get(i)) is None else after_lifts[at])
        for i in ids
        if i in known and was.get(i) != now.get(i)
    )
    return WorkoutPreview(moves, garmin.activities, garmin.sessions)


def link_key(s: PlanSession) -> tuple[int | None, SessionState, bool, str | None, bool]:
    """What a recompute or a change of link stores for a session."""
    garmin_id = None if s.activity is None else s.activity.garmin_id
    if isinstance(s, LiftingSession):
        return (garmin_id, s.state, s.manual_link, s.hevy_workout_id, s.hevy_manual_link)
    return (garmin_id, s.state, s.manual_link, None, False)


def _positions(sessions: Sequence[PlanSession]) -> dict[int, int]:
    """The position of the session that each activity links to, by Garmin id."""
    return {s.activity.garmin_id: i for i, s in enumerate(sessions) if s.activity is not None}


def plan_week(plan_starts_on: date, activity: Activity) -> int:
    """The number of the plan week that holds the activity's local date."""
    return week_of(plan_starts_on, activity.started_at_local.date())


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
