"""The Hevy link: it pairs the Hevy workouts with the lifting sessions of a plan.

It runs before `links.link_sessions`, which keeps the Hevy link of each lift and sets its state:
a Hevy workout completes its lift. A lifting session links to one Hevy workout at most, and a
Hevy workout to one lifting session at most. The rules, in order:

1. A manual link, which the runner set by hand, stays while its Hevy workout is not deleted.
2. A workout done from the routine of a lift links to that lift, when the workout's local date
   is in the lift's plan week. A routine belongs to a slot (see `hevy`), so this rule reads the
   lifts by slot, which orders the lifts of one date by session id. It is the one rule that
   depends on session ids, as the routines were sent by them.
3. A workout that overlaps in time the strength activity the runner linked by hand to a lift
   links to that lift, so that one session completes one lift.
4. Any other workout links to a lift on its local date, the nearest in duration.
5. The rest stays unplanned, and so does a workout whose link the runner removed.

A Garmin strength activity that overlaps in time the Hevy workout of a lift records the same
session: `overlaps` gives it to that lift before the Garmin link pairs by cost.

Hevy gives UTC times only, so the local date of a workout is its start in the server's time
zone, or `tz` when given.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, tzinfo

from run_app.hevy import HevyWorkout, RoutineSlot, slots
from run_app.lifting import minutes
from run_app.models import Activity, ActivityMove, ActivityType, LiftingSession, SessionChange
from run_app.plan import week_of


@dataclass(frozen=True)
class WorkoutChoices:
    """The lifting sessions that a Hevy workout may link to: those of its plan week, by date.
    `current` is the lift that it links to now, and `titles` the title of each Hevy workout by
    its id."""

    week_starts_on: date
    lifts: tuple[LiftingSession, ...]
    current: LiftingSession | None
    titles: Mapping[str, str]


@dataclass(frozen=True)
class WorkoutMove:
    """A Hevy workout whose lifting session a change of link changes. None: it becomes
    unplanned."""

    workout: HevyWorkout
    session: LiftingSession | None


@dataclass(frozen=True)
class WorkoutPreview:
    """What a change of the link of a Hevy workout does: the Hevy workouts and the Garmin
    activities whose session changes, then the sessions whose link or state changes."""

    workouts: tuple[WorkoutMove, ...]
    activities: tuple[ActivityMove, ...]
    sessions: tuple[SessionChange, ...]


def local_date(workout: HevyWorkout, tz: tzinfo | None = None) -> date:
    """The date of the workout's start in `tz`, or in the server's time zone with None."""
    return workout.started_at.astimezone(tz).date()


def _cost(workout: HevyWorkout, lift: LiftingSession) -> float:
    return abs((workout.ended_at - workout.started_at).total_seconds() - minutes(lift) * 60)


def link_workouts(  # noqa: PLR0913 - the plan's first day and the time zone are keywords
    lifts: Sequence[LiftingSession],
    workouts: Sequence[HevyWorkout],
    routine_slots: Mapping[str, RoutineSlot],
    unplanned: Collection[str],
    *,
    starts_on: date,
    tz: tzinfo | None = None,
) -> tuple[LiftingSession, ...]:
    """Every lift in its input order, with the id of its Hevy workout, or None.

    `lifts` are every lift of the plan that starts on `starts_on`; `workouts` the Hevy workouts
    that are not deleted; `routine_slots` the slot of each routine by its id, past slots too;
    `unplanned` the ids of the workouts whose link the runner removed. The links come again
    from the start, apart from a manual link.
    """
    known = {w.id for w in workouts}
    links: dict[int, tuple[str, bool]] = {
        i: (lift.hevy_workout_id, True)
        for i, lift in enumerate(lifts)
        if lift.hevy_manual_link and lift.hevy_workout_id in known
    }
    taken = {workout_id for workout_id, _ in links.values()}
    free = [w for w in workouts if w.id not in taken and w.id not in unplanned]
    position = {id(lift): i for i, lift in enumerate(lifts)}
    by_slot = {slot: position[id(lift)] for slot, lift in slots(lifts).items()}
    by_routine: list[tuple[float, datetime, str, int]] = []
    for w in free:
        slot = None if w.routine_id is None else routine_slots.get(w.routine_id)
        i = None if slot is None else by_slot.get(slot)
        if i is not None and week_of(starts_on, local_date(w, tz)) == week_of(
            starts_on, lifts[i].on
        ):
            by_routine.append((_cost(w, lifts[i]), w.started_at, w.id, i))
    by_hand = sorted(
        (_cost(w, lift), w.started_at, w.id, i)
        for w in free
        for i, lift in enumerate(lifts)
        if lift.manual_link and lift.activity is not None and _overlap(lift.activity, w)
    )
    by_date = sorted(
        (_cost(w, lift), w.started_at, w.id, -minutes(lift), lift.description, i)
        for w in free
        for i, lift in enumerate(lifts)
        if lift.on == local_date(w, tz)
    )
    for pairs in (by_hand, sorted(by_routine), by_date):
        for _, _, workout_id, *_, i in pairs:
            if i not in links and workout_id not in taken:
                links[i] = (workout_id, False)
                taken.add(workout_id)
    return tuple(
        replace(
            lift,
            hevy_workout_id=links[i][0] if i in links else None,
            hevy_manual_link=links[i][1] if i in links else False,
        )
        for i, lift in enumerate(lifts)
    )


def held_by_hand(lifts: Sequence[LiftingSession], workout: HevyWorkout) -> LiftingSession | None:
    """The lift with the strength activity that the runner linked by hand at the time of the
    workout: the session the workout records."""
    return next(
        (s for s in lifts if s.manual_link and s.activity and _overlap(s.activity, workout)), None
    )


def held_by_workout(
    lifts: Sequence[LiftingSession], activity: Activity, workouts: Sequence[HevyWorkout]
) -> LiftingSession | None:
    """The lift with the Hevy workout that the runner linked by hand at the time of the strength
    activity: the session the activity records."""
    by_id = {w.id: w for w in workouts}
    return next(
        (
            s
            for s in lifts
            if activity.type is ActivityType.STRENGTH
            and s.hevy_manual_link
            and (w := by_id.get(s.hevy_workout_id or ""))
            and _overlap(activity, w)
        ),
        None,
    )


def _overlap(activity: Activity, workout: HevyWorkout) -> bool:
    end = activity.started_at_utc + timedelta(seconds=activity.duration_s)
    return activity.started_at_utc < workout.ended_at and workout.started_at < end


def overlaps(
    lifts: Sequence[LiftingSession], activities: Sequence[Activity], workouts: Sequence[HevyWorkout]
) -> dict[int, Activity]:
    """The strength activity of each lift that overlaps in time the lift's Hevy workout, by the
    lift's position. Each lift and each activity pairs once: the earlier workout first, then the
    earlier activity. The order never depends on session ids or input order."""
    by_id = {w.id: w for w in workouts}
    pairs = sorted(
        (
            (w.started_at, w.id, a.started_at_utc, a.garmin_id, i, a)
            for i, lift in enumerate(lifts)
            if lift.hevy_workout_id is not None and (w := by_id.get(lift.hevy_workout_id))
            for a in activities
            if a.type is ActivityType.STRENGTH and _overlap(a, w)
        ),
        key=lambda pair: pair[:4],
    )
    found: dict[int, Activity] = {}
    used: set[int] = set()
    for *_, i, activity in pairs:
        if i not in found and activity.garmin_id not in used:
            found[i] = activity
            used.add(activity.garmin_id)
    return found


def choose_workout(
    lifts: Sequence[LiftingSession],
    workout_id: str,
    session_id: int | None,
    unplanned: Collection[str],
) -> tuple[tuple[LiftingSession, ...], frozenset[str]]:
    """Apply the runner's choice for the Hevy workout: a manual link to the lift with the id, or
    with None no lift. The lift that held the workout lets it go. A workout that the chosen lift
    held goes back to the automatic link.

    Give the lifts, and the unplanned workouts, that `link_workouts` then links again.
    """

    def chosen(lift: LiftingSession) -> LiftingSession:
        if session_id is not None and lift.id == session_id:
            return replace(lift, hevy_workout_id=workout_id, hevy_manual_link=True)
        if lift.hevy_workout_id == workout_id:
            return replace(lift, hevy_workout_id=None, hevy_manual_link=False)
        return lift

    ids = frozenset(unplanned)
    return (
        tuple(chosen(lift) for lift in lifts),
        ids | {workout_id} if session_id is None else ids - {workout_id},
    )
