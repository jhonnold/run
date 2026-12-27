import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta, tzinfo
from typing import Protocol

from run_app.disruptions import forced_sessions, inside, skips
from run_app.errors import (
    ActivityNotFoundError,
    HevyWorkoutNotFoundError,
    LinkNotChangeableError,
    SessionNotFoundError,
)
from run_app.hevy import HevyTemplate, HevyWorkout, RoutineSlot
from run_app.links import (
    choose_link,
    link_key,
    link_preview,
    link_sessions,
    mobility_state,
    plan_week,
    workout_preview,
)
from run_app.models import (
    Activity,
    ActivityType,
    AdjustedSession,
    Adjustment,
    Disruption,
    ExerciseKey,
    LiftingSession,
    LinkChoices,
    LinkPreview,
    MobilitySession,
    Niggle,
    PaceZones,
    Plan,
    PlanSession,
    RunSession,
    SessionState,
    SkeletonWeek,
    Units,
)
from run_app.niggles import niggled
from run_app.plan import week_of
from run_app.recovery import optional_through
from run_app.workout_links import (
    WorkoutChoices,
    WorkoutPreview,
    choose_workout,
    held_by_hand,
    held_by_workout,
    link_workouts,
    local_date,
)
from run_app.workouts import compare, load_floors

NOT_IN_PLAN = "This activity is not in the active plan."
OTHER_WEEK = "Pick a session in the week of the activity."
WRONG_TYPE = "A run links to a run session, and a strength activity to a lifting session."
PLAN_CHANGED = "The plan changed. Open the link again."
WORKOUT_NOT_IN_PLAN = "This Hevy workout is not in the active plan."
NOT_A_LIFT = "A Hevy workout links to a lifting session."
FIRST = "Change that link first."


class LinkStore(Protocol):
    def active(self) -> Plan | None: ...

    def save_links(  # noqa: PLR0913 - the rule changes are a keyword
        self,
        plan_id: int,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        mobility: Sequence[MobilitySession] = (),
        *,
        loads: Sequence[LiftingSession] = (),
        ruled: Sequence[AdjustedSession] = (),
    ) -> None:
        """Store the linked activity and the state of each session, by its id, and the state of
        each mobility session. Only the active plan changes, and a session with a hand mark stays
        completed. In the same transaction, write the niggle rule changes `ruled` and raise the
        loads of `loads`, planned lifts only. A rule change whose session changed meanwhile
        writes nothing at all."""
        ...

    def unplanned_by_hand(self) -> frozenset[int]:
        """The Garmin ids of the activities whose link the runner removed."""
        ...

    def save_change(  # noqa: PLR0913 - the rule changes are a keyword
        self,
        plan_id: int,
        garmin_id: int,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        *,
        removed_at: datetime | None,
        ruled: Sequence[AdjustedSession] = (),
    ) -> bool:
        """Store the sessions and `ruled` as `save_links` does, and with `removed_at` the
        activity as unplanned by hand, else not, in one transaction. False when the plan is not
        active or a rule change's session changed meanwhile."""
        ...

    def save_workout_change(  # noqa: PLR0913 - the rule changes are a keyword
        self,
        plan_id: int,
        workout_id: str,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        *,
        removed_at: datetime | None,
        ruled: Sequence[AdjustedSession] = (),
    ) -> bool:
        """Store the sessions and `ruled` as `save_links` does, and with `removed_at` the Hevy
        workout as unplanned by hand, else not, in one transaction. False, and nothing changes,
        when the plan is not active, the workout is not stored or is deleted, or a rule change's
        session changed meanwhile."""
        ...


class SessionLookup(Protocol):
    def sessions_of(self, garmin_ids: Sequence[int]) -> dict[int, RunSession | LiftingSession]:
        """The session that each activity links to: in the active plan, else in the replaced
        plan approved last. An activity with no link is left out."""
        ...

    def first_plan_day(self) -> date | None:
        """The first day of any active or replaced plan. None before the first approve."""
        ...

    def active_weeks(self) -> tuple[date, date] | None:
        """The first day of the active plan, and the day after its last week. None with no
        active plan."""
        ...


class ActivityList(Protocol):
    def list(self, since: date | None = None) -> list[Activity]: ...

    def get(self, garmin_id: int) -> Activity | None: ...


class DisruptionList(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]: ...


class HandMoveList(Protocol):
    def hand_moves(self, plan_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of the plan's moves by hand, oldest first."""
        ...


class NiggleList(Protocol):
    def niggles(self) -> tuple[Niggle, ...]: ...


class ZoneSource(Protocol):
    def current(self) -> PaceZones | None: ...


class UnitSource(Protocol):
    def units(self) -> Units: ...


class HevyWorkouts(Protocol):
    def workouts(self, since: date) -> list[HevyWorkout]:
        """The Hevy workouts not deleted that started from `since` on, UTC."""
        ...

    def routine_slots(self) -> dict[str, RoutineSlot]:
        """The slot of each routine that Hevy holds, by routine id, past slots too."""
        ...

    def unplanned_workouts(self) -> frozenset[str]:
        """The Hevy ids of the workouts whose link the runner removed."""
        ...

    def templates(self) -> dict[ExerciseKey, HevyTemplate]:
        """The Hevy template of each exercise."""
        ...


class LinkManager:
    """Link the activities to the sessions of the active plan, again from the start each time.

    So a second run writes nothing, and a run after downtime or a late upload catches up. The
    runner's changes of link go through the same recompute, under the same lock.
    """

    def __init__(  # noqa: PLR0913 - the optional sources are keywords
        self,
        plans: LinkStore,
        activities: ActivityList,
        *,
        today: Callable[[], date],
        now: Callable[[], datetime],
        disruptions: DisruptionList | None = None,
        moves: HandMoveList | None = None,
        workouts: HevyWorkouts | None = None,
        tz: tzinfo | None = None,
        niggles: NiggleList | None = None,
        zones: ZoneSource | None = None,
        settings: UnitSource | None = None,
    ) -> None:
        """`tz` gives the local date of a Hevy workout; None is the server's time zone. A
        session that loses its link inside an open niggle of `niggles` comes back within its
        limits, which need the pace `zones` and the distance unit of `settings`. A session that
        a move of `moves` forced into a disruption is not skipped."""
        self._niggles = niggles
        self._zones = zones
        self._settings = settings
        self._workouts = workouts
        self._tz = tz
        self._plans = plans
        self._activities = activities
        self._disruptions = disruptions
        self._moves = moves
        self._today = today
        self._now = now
        self._lock = threading.Lock()

    def link(self) -> None:
        """Store the links and states of the sessions that changed. With none, write nothing."""
        with self._lock:
            plan = self._plans.active()
            if plan is None:
                return
            workouts = self._read_workouts(plan)
            runs, lifts, ruled = self._recompute(
                plan, plan.sessions, plan.lifts, self._plans.unplanned_by_hand(), workouts
            )
            changed_runs, changed_lifts = _changed(plan.sessions, runs), _changed(plan.lifts, lifts)
            excused = optional_through(plan)
            mobility = [
                replace(m, state=state)
                for m in plan.mobility
                if (state := mobility_state(m, self._today(), excused)) is not m.state
            ]
            loads = self._loads(lifts, workouts or [])
            if changed_runs or changed_lifts or mobility or loads:
                self._plans.save_links(
                    plan.id, changed_runs, changed_lifts, mobility, loads=loads, ruled=ruled
                )

    def _read_workouts(self, plan: Plan) -> list[HevyWorkout] | None:
        """The Hevy workouts of the plan, read once a link pass; None with no Hevy store."""
        since = plan.starts_on - timedelta(days=1)
        return None if self._workouts is None else self._workouts.workouts(since)

    def _loads(
        self, lifts: Sequence[LiftingSession], read: Sequence[HevyWorkout]
    ) -> list[LiftingSession]:
        """The planned lifts whose loads rise after the exercises done in full in Hevy."""
        if self._workouts is None or not any(lift.hevy_workout_id for lift in lifts):
            return []
        workouts = {w.id: w for w in read}
        keys = {t.id: key for key, t in self._workouts.templates().items()}
        results = {
            lift.id: compare(lift, workouts[lift.hevy_workout_id], keys)
            for lift in lifts
            if lift.id is not None and lift.hevy_workout_id in workouts
        }
        return load_floors(lifts, results, self._today())

    def choices(self, garmin_id: int) -> LinkChoices:
        """The sessions of the activity's plan week that fit its type, by date, and its session
        now."""
        plan, activity = self._read(garmin_id)
        week = _week(plan, activity)
        sessions = sorted(
            (
                s
                for s in (*plan.sessions, *plan.lifts)
                if week_of(plan.starts_on, s.on) == week.number and _fits(activity, s)
            ),
            key=lambda s: s.on,
        )
        current = next(
            (
                s
                for s in (*plan.sessions, *plan.lifts)
                if s.activity is not None and s.activity.garmin_id == garmin_id
            ),
            None,
        )
        return LinkChoices(week.starts_on, tuple(sessions), current)

    def missed(self, since: date | None = None) -> tuple[PlanSession, ...]:
        """The missed runs and lifts of the active plan on or after `since`, by date. It reads
        the stored states, so a session that a late upload completes leaves at the next link."""
        plan = self._plans.active()
        if plan is None:
            return ()
        return tuple(
            sorted(
                (
                    s
                    for s in (*plan.sessions, *plan.lifts)
                    if s.state is SessionState.MISSED and (since is None or s.on >= since)
                ),
                key=lambda s: s.on,
            )
        )

    def preview(self, garmin_id: int, session_id: int | None) -> LinkPreview:
        """What a manual link to the session, or with None a removal, would change. It writes
        nothing."""
        with self._lock:
            plan, activity, runs, lifts, _ = self._apply(garmin_id, session_id)
            return link_preview(plan.sessions, plan.lifts, runs, lifts, activity)

    def change(self, garmin_id: int, session_id: int | None) -> LinkPreview:
        """Link the activity by hand to the session, or with None remove its link, and store the
        full recompute that follows. Give what it changed."""
        with self._lock:
            plan, activity, runs, lifts, ruled = self._apply(garmin_id, session_id)
            saved = self._plans.save_change(
                plan.id,
                garmin_id,
                _changed(plan.sessions, runs),
                _changed(plan.lifts, lifts),
                removed_at=self._now() if session_id is None else None,
                ruled=ruled,
            )
            if not saved:
                raise LinkNotChangeableError(PLAN_CHANGED)
            return link_preview(plan.sessions, plan.lifts, runs, lifts, activity)

    def workout_choices(self, workout_id: str) -> WorkoutChoices:
        """The lifts of the Hevy workout's plan week, by date, and its lift now."""
        plan, workout, workouts = self._read_workout(workout_id)
        week = self._workout_week(plan, workout)
        lifts = sorted(
            (s for s in plan.lifts if week_of(plan.starts_on, s.on) == week.number),
            key=lambda s: s.on,
        )
        current = next((s for s in plan.lifts if s.hevy_workout_id == workout_id), None)
        titles = {w.id: w.title for w in workouts}
        return WorkoutChoices(week.starts_on, tuple(lifts), current, titles)

    def preview_workout(self, workout_id: str, session_id: int | None) -> WorkoutPreview:
        """What a manual link of the Hevy workout to the lift, or with None a removal, would
        change. It writes nothing."""
        with self._lock:
            return self._apply_workout(workout_id, session_id)[1]

    def change_workout(self, workout_id: str, session_id: int | None) -> WorkoutPreview:
        """Link the Hevy workout by hand to the lift, or with None remove its link, and store the
        full recompute that follows. A refused change stores nothing. Give what it changed."""
        with self._lock:
            plan, preview, runs, lifts, ruled = self._apply_workout(workout_id, session_id)
            saved = self._plans.save_workout_change(
                plan.id,
                workout_id,
                _changed(plan.sessions, runs),
                _changed(plan.lifts, lifts),
                removed_at=self._now() if session_id is None else None,
                ruled=ruled,
            )
            if not saved:
                raise LinkNotChangeableError(PLAN_CHANGED)
            return preview

    def _read_workout(self, workout_id: str) -> tuple[Plan, HevyWorkout, list[HevyWorkout]]:
        if self._workouts is None:
            raise HevyWorkoutNotFoundError
        plan = self._plans.active()
        if plan is None:
            raise LinkNotChangeableError(WORKOUT_NOT_IN_PLAN)
        workouts = self._workouts.workouts(plan.starts_on - timedelta(days=1))
        workout = next((w for w in workouts if w.id == workout_id), None)
        if workout is None:
            raise HevyWorkoutNotFoundError
        return plan, workout, workouts

    def _workout_week(self, plan: Plan, workout: HevyWorkout) -> SkeletonWeek:
        number = week_of(plan.starts_on, local_date(workout, self._tz))
        week = next((w for w in plan.weeks if w.number == number), None)
        if week is None:
            raise LinkNotChangeableError(WORKOUT_NOT_IN_PLAN)
        return week

    def _apply_workout(
        self, workout_id: str, session_id: int | None
    ) -> tuple[
        Plan,
        WorkoutPreview,
        tuple[RunSession, ...],
        tuple[LiftingSession, ...],
        tuple[AdjustedSession, ...],
    ]:
        """The runner's choice for the Hevy workout, checked, then the full recompute."""
        plan, workout, workouts = self._read_workout(workout_id)
        week = self._workout_week(plan, workout)
        if session_id is not None:
            session = next((s for s in (*plan.sessions, *plan.lifts) if s.id == session_id), None)
            if session is None:
                raise SessionNotFoundError
            if not isinstance(session, LiftingSession):
                raise LinkNotChangeableError(NOT_A_LIFT)
            if week_of(plan.starts_on, session.on) != week.number:
                raise LinkNotChangeableError(OTHER_WEEK)
            held = held_by_hand(plan.lifts, workout)
            if held is not None and held.id != session_id:  # one session completes one lift
                message = f"Its Garmin activity is linked to {held.on:%A}'s session. {FIRST}"
                raise LinkNotChangeableError(message)
        unplanned = self._workouts.unplanned_workouts() if self._workouts else frozenset[str]()
        lifts, unplanned = choose_workout(plan.lifts, workout_id, session_id, unplanned)
        runs, lifts, ruled = self._recompute(
            plan, plan.sessions, lifts, self._plans.unplanned_by_hand(), unplanned=unplanned
        )
        by_id = {w.id: w for w in workouts}
        preview = workout_preview(plan.sessions, plan.lifts, runs, lifts, workout, workouts=by_id)
        return plan, preview, runs, lifts, ruled

    def _read(self, garmin_id: int) -> tuple[Plan, Activity]:
        activity = self._activities.get(garmin_id)
        if activity is None:
            raise ActivityNotFoundError
        plan = self._plans.active()
        if plan is None:
            raise LinkNotChangeableError(NOT_IN_PLAN)
        return plan, activity

    def _apply(
        self, garmin_id: int, session_id: int | None
    ) -> tuple[
        Plan,
        Activity,
        tuple[RunSession, ...],
        tuple[LiftingSession, ...],
        tuple[AdjustedSession, ...],
    ]:
        """The runner's choice, checked, then the full recompute of the active plan."""
        plan, activity = self._read(garmin_id)
        _choice(plan, activity, session_id)
        read = self._read_workouts(plan)
        held = None if read is None else held_by_workout(plan.lifts, activity, read)
        if held is not None and session_id is not None and held.id != session_id:
            message = f"Its Hevy workout is linked to {held.on:%A}'s session. {FIRST}"
            raise LinkNotChangeableError(message)  # one session completes one lift
        runs, lifts, removed = choose_link(
            plan.sessions, plan.lifts, activity, session_id, self._plans.unplanned_by_hand()
        )
        return (plan, activity, *self._recompute(plan, runs, lifts, removed, read))

    def _recompute(  # noqa: PLR0913 - the Hevy workouts read and the unplanned set are optional
        self,
        plan: Plan,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        removed: frozenset[int],
        read: list[HevyWorkout] | None = None,
        *,
        unplanned: frozenset[str] | None = None,
    ) -> tuple[tuple[RunSession, ...], tuple[LiftingSession, ...], tuple[AdjustedSession, ...]]:
        """The link function over the activities of the plan. It takes no lock. Week 1 of a
        recovery block is optional. A session that a disruption skips stays skipped when it
        loses its link, but one that the runner forced there stays planned. One that is planned
        again comes back within the limits of the open niggles, which the third item gives as
        rule changes. `read` are the Hevy workouts when the caller has read them; `unplanned`
        replaces the stored unplanned Hevy workouts."""
        activities = self._activities.list(since=plan.starts_on)
        workouts: list[HevyWorkout] = []
        if self._workouts is not None:  # The Hevy link first: link_sessions keeps it.
            workouts = (self._read_workouts(plan) or []) if read is None else read
            routines = self._workouts.routine_slots()
            if unplanned is None:
                unplanned = self._workouts.unplanned_workouts()
            lifts = link_workouts(
                lifts, workouts, routines, unplanned, starts_on=plan.starts_on, tz=self._tz
            )
        runs, lifts = link_sessions(
            runs,
            lifts,
            activities,
            self._today(),
            removed,
            excused_through=optional_through(plan),
            workouts=workouts,
        )
        ds = () if self._disruptions is None else self._disruptions.disruptions()
        moves = () if self._moves is None or not ds else self._moves.hand_moves(plan.id)
        forced = forced_sessions(moves, ds)
        # One that loses its link is skipped all the same: a range saved after its move may hold it.
        forced -= {(s.id, s.on) for s in (*plan.sessions, *plan.lifts) if _linked(s)}
        runs = [s if (s.id, s.on) in forced else _excused(s, ds) for s in runs]
        lifts = [s if (s.id, s.on) in forced else _excused(s, ds) for s in lifts]
        ruled_runs, ruled_lifts = self._ruled(plan.sessions, runs), self._ruled(plan.lifts, lifts)
        pairs = zip((*runs, *lifts), (*ruled_runs, *ruled_lifts), strict=True)
        return ruled_runs, ruled_lifts, tuple(AdjustedSession(b, a) for b, a in pairs if b != a)

    def _ruled[S: RunSession | LiftingSession](
        self, old: Sequence[S], new: Sequence[S]
    ) -> tuple[S, ...]:
        """`new`, with each session that loses its link and is planned again within the limits
        of the open niggles, as a build would rule it. No log row, as for a disruption's
        restore."""
        niggles = () if self._niggles is None else self._niggles.niggles()
        zones = None if self._zones is None or not niggles else self._zones.current()
        if zones is None or self._settings is None:
            return tuple(new)
        unit = self._settings.units().distance
        return tuple(
            niggled(n, niggles, zones, unit) if _linked(o) and not _linked(n) else n
            for o, n in zip(old, new, strict=True)
        )


def _excused[S: RunSession | LiftingSession](s: S, disruptions: Sequence[Disruption]) -> S:
    """A session with no link in a range whose rules skip it is skipped, never missed or
    planned."""
    unlinked = s.state in {SessionState.PLANNED, SessionState.MISSED}
    if unlinked and any(inside(d, s.on) and skips(s, d) for d in disruptions):
        return replace(s, state=SessionState.SKIPPED)
    return s


def _linked(s: PlanSession) -> bool:
    return s.activity is not None or (
        isinstance(s, LiftingSession) and s.hevy_workout_id is not None
    )


def _changed[S: RunSession | LiftingSession](old: Sequence[S], new: Sequence[S]) -> list[S]:
    return [n for o, n in zip(old, new, strict=True) if link_key(o) != link_key(n)]


def _week(plan: Plan, activity: Activity) -> SkeletonWeek:
    """The plan week of the activity. Raise when the activity is not in the plan."""
    number = plan_week(plan.starts_on, activity)
    week = next((w for w in plan.weeks if w.number == number), None)
    if week is None:  # Also before the first day: its week number is 0 or less.
        raise LinkNotChangeableError(NOT_IN_PLAN)
    return week


def _fits(activity: Activity, session: PlanSession) -> bool:
    if isinstance(session, RunSession):
        return activity.type is ActivityType.RUN
    return activity.type is ActivityType.STRENGTH


def _choice(plan: Plan, activity: Activity, session_id: int | None) -> None:
    """Raise when the activity, or the session with the id, cannot take the link."""
    week = _week(plan, activity)
    if session_id is None:
        return
    session = next((s for s in (*plan.sessions, *plan.lifts) if s.id == session_id), None)
    if session is None:
        raise SessionNotFoundError
    if week_of(plan.starts_on, session.on) != week.number:
        raise LinkNotChangeableError(OTHER_WEEK)
    if not _fits(activity, session):
        raise LinkNotChangeableError(WRONG_TYPE)
