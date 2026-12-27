import json
import threading
from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import count

from run_app.adapters.db import NIGGLE_ENDED
from run_app.adapters.hevy import parse_workout
from run_app.adjustments import carry_row, held_ids, run_clash, undo_blocker, undoable
from run_app.disruptions import (
    PROPOSAL_ENDED,
    REMOVED,
    WAITING_ENDED,
    eased_until,
    inside,
    overlap,
    planned_again,
    proposal_key,
)
from run_app.errors import (
    AdjustmentNotFoundError,
    AdjustmentNotRunningError,
    AdjustmentNotUndoableError,
    AdjustmentNotWaitingError,
    BuildInProgressError,
    DatabaseUnavailableError,
    DisruptionNotFoundError,
    DisruptionOverlapError,
    GarminKeyRejectedError,
    InvalidNiggleError,
    NiggleNotFoundError,
    PlanChangedError,
    RequestRunningError,
    SessionNotFoundError,
)
from run_app.health_signals import HealthFetch, HealthSignal, HealthSyncHistory, HealthValue
from run_app.hevy import (
    CustomTemplate,
    DeletedWorkout,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    HevyWorkout,
    RoutineDraft,
    RoutineSlot,
    event_at,
)
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityRoute,
    ActivityType,
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentProposal,
    AdjustmentRequest,
    AdjustmentStatus,
    BaselineCorrections,
    BuildReason,
    BuildState,
    BuildTry,
    ClaudeLogin,
    Disruption,
    DisruptionMode,
    Event,
    EventResult,
    ExerciseKey,
    GarminFetch,
    GarminResponse,
    GuardrailFailure,
    HeartRateZoneFetch,
    HeartRateZones,
    HomeGym,
    LiftExercise,
    LiftingSession,
    LiftRequest,
    MajorRule,
    MobilitySession,
    NextWeek,
    NextWeekStatus,
    Niggle,
    Plan,
    PlanBuild,
    PlanKind,
    PlanState,
    PlanType,
    Proposal,
    ProposalRequest,
    Recording,
    RecoveryLength,
    RestTimers,
    Result,
    ReviewLap,
    RunEffort,
    RunSession,
    RunType,
    SavedDisruption,
    SavedLapMatching,
    SavedNiggle,
    SessionState,
    StoredGarminKey,
    SyncAttempt,
    SyncHistory,
    Trigger,
    TriggerFacts,
    TriggerKind,
    Undo,
    Units,
    WeekChange,
    Weekday,
    WeeklyTemplate,
    WeekRules,
)
from run_app.niggles import RESOLVED, open_clash
from run_app.plan import DETAIL_WEEKS, week_of
from run_app.weekly_review import WindowProposal, WindowRequest, shifted


class FakeGarminKeyChecker:
    """Accept the given keys. Reject any other key, or raise a given error for every key."""

    def __init__(self, valid_keys: set[str], error: Exception | None = None) -> None:
        self._valid_keys = valid_keys
        self._error = error
        self.checked: list[str] = []

    def check(self, api_key: str) -> None:
        self.checked.append(api_key)
        if self._error is not None:
            raise self._error
        if api_key not in self._valid_keys:
            raise GarminKeyRejectedError(401)


class FakeGarminKeyStore:
    def __init__(self, key: StoredGarminKey | None = None) -> None:
        self.key = key

    def load(self) -> StoredGarminKey | None:
        return self.key

    def save(self, key: StoredGarminKey) -> None:
        self.key = key


class FakeSettingsStore:
    def __init__(self) -> None:
        self.units: Units | None = None
        self.template: WeeklyTemplate | None = None
        self.home_gym: HomeGym | None = None
        self.approved: frozenset[ExerciseKey] | None = None
        self.baseline: BaselineCorrections | None = None
        self.maintenance_target: float | None = None
        self.recovery_length: RecoveryLength | None = None
        self.rest_timers: RestTimers | None = None
        self.week_start: Weekday | None = None

    def load_units(self) -> Units | None:
        return self.units

    def save_units(self, units: Units) -> None:
        self.units = units

    def load_weekly_template(self) -> WeeklyTemplate | None:
        return self.template

    def save_weekly_template(self, template: WeeklyTemplate) -> None:
        self.template = template

    def load_home_gym(self) -> HomeGym | None:
        return self.home_gym

    def save_home_gym(self, home_gym: HomeGym) -> None:
        self.home_gym = home_gym

    def load_approved_exercises(self) -> frozenset[ExerciseKey] | None:
        return self.approved

    def save_approved_exercises(self, approved: frozenset[ExerciseKey]) -> None:
        self.approved = approved

    def load_baseline(self) -> BaselineCorrections | None:
        return self.baseline

    def save_baseline(self, corrections: BaselineCorrections) -> None:
        self.baseline = corrections

    def load_maintenance_target(self) -> float | None:
        return self.maintenance_target

    def save_maintenance_target(self, weekly_m: float) -> None:
        self.maintenance_target = weekly_m

    def load_recovery_length(self) -> RecoveryLength | None:
        return self.recovery_length

    def save_recovery_length(self, length: RecoveryLength) -> None:
        self.recovery_length = length

    def load_week_start(self) -> Weekday | None:
        return self.week_start

    def save_week_start(self, day: Weekday) -> None:
        self.week_start = day

    def load_rest_timers(self) -> RestTimers | None:
        return self.rest_timers

    def save_rest_timers(self, timers: RestTimers) -> None:
        self.rest_timers = timers


class FakeActivitySource:
    """Return the given activities in one raw response, or raise the given error."""

    def __init__(
        self, activities: tuple[Activity, ...] = (), error: Exception | None = None
    ) -> None:
        self.activities = activities
        self.error = error
        self.windows: list[tuple[date, date]] = []

    def fetch(self, api_key: str, start: date, end: date) -> GarminFetch:
        self.windows.append((start, end))
        if self.error is not None:
            raise self.error
        del api_key
        response = GarminResponse("/search", FakeClock.START, "[]")
        return GarminFetch(responses=(response,), activities=self.activities)


class FakeHeartRateZoneSource:
    """Return the given zones in one raw response, or raise the given error."""

    def __init__(
        self, zones: tuple[HeartRateZones, ...] = (), error: Exception | None = None
    ) -> None:
        self.zones = zones
        self.error = error

    def fetch(self, api_key: str) -> HeartRateZoneFetch:
        del api_key
        if self.error is not None:
            raise self.error
        response = GarminResponse("/heartRateZones", FakeClock.START, "[]")
        return HeartRateZoneFetch(response=response, zones=self.zones)


class FakeHeartRateZoneStore:
    def __init__(self, *zones: HeartRateZones) -> None:
        self.zones = {z.sport: z for z in zones}

    def get(self, sport: str) -> HeartRateZones | None:
        return self.zones.get(sport)

    def upsert(self, zones: Sequence[HeartRateZones]) -> None:
        self.zones.update({z.sport: z for z in zones})


class FakeActivityLookup:
    def __init__(self, *activities: Activity) -> None:
        self._activities = {activity.garmin_id: activity for activity in activities}

    def get(self, garmin_id: int) -> Activity | None:
        return self._activities.get(garmin_id)

    def list(self, since: date | None = None) -> list[Activity]:
        return [
            activity
            for activity in self._activities.values()
            if since is None or activity.started_at_local.date() >= since
        ]


class FakeResultStore:
    def __init__(self, *results: Result) -> None:
        self.results = list(results)

    def list(self) -> list[Result]:
        return list(self.results)

    def save(self, result: Result, logged_at: datetime) -> None:
        """Add the result last, in place of one from the same Garmin activity, as the store does."""
        del logged_at
        self.results = [
            stored
            for stored in self.results
            if result.garmin_id is None or stored.garmin_id != result.garmin_id
        ]
        self.results.append(result)


class FakeActivityFileStore:
    def __init__(self) -> None:
        self.files: dict[int, ActivityFile] = {}

    def get(self, garmin_id: int) -> ActivityFile | None:
        return self.files.get(garmin_id)

    def add(self, file: ActivityFile) -> None:
        self.files[file.garmin_id] = file


class FakeLapMatchingStore:
    def __init__(self) -> None:
        self.matchings: dict[int, SavedLapMatching] = {}

    def get(self, garmin_id: int) -> SavedLapMatching | None:
        return self.matchings.get(garmin_id)

    def save(self, matching: SavedLapMatching) -> None:
        self.matchings[matching.garmin_id] = matching

    def delete(self, garmin_id: int) -> None:
        self.matchings.pop(garmin_id, None)


class FakeRunEfforts:
    def __init__(self, efforts: dict[int, list[RunEffort]] | None = None) -> None:
        self.efforts = efforts or {}

    def of_run(self, garmin_id: int, ranks: int) -> list[RunEffort]:
        return [
            e if e.rank is None or e.rank <= ranks else replace(e, rank=None)
            for e in self.efforts.get(garmin_id, [])
        ]


class FakeActivityRouteStore:
    """`runs` are the Garmin ids of the runs, newest first."""

    def __init__(self, runs: Sequence[int] = ()) -> None:
        self.routes: dict[int, ActivityRoute] = {}
        self.runs = list(runs)

    def get(self, garmin_id: int) -> ActivityRoute | None:
        return self.routes.get(garmin_id)

    def upsert(self, route: ActivityRoute) -> None:
        self.routes[route.garmin_id] = route

    def missing_runs(self, limit: int) -> list[int]:
        return [garmin_id for garmin_id in self.runs if garmin_id not in self.routes][:limit]


class FakeRouteRecorder:
    def __init__(self) -> None:
        self.limits: list[int] = []

    def record_missing_routes(self, limit: int) -> None:
        self.limits.append(limit)


class FakeLinker:
    """Count the calls, add "link" to the `order` list, if given, and raise the error on each
    one, if given. With a lock, note at each call whether the lock is held."""

    def __init__(
        self,
        error: Exception | None = None,
        order: list[str] | None = None,
        lock: threading.Lock | None = None,
    ) -> None:
        self.calls = 0
        self.error = error
        self.order = order
        self.lock = lock
        self.held: list[bool] = []

    def link(self) -> None:
        self.calls += 1
        if self.order is not None:
            self.order.append("link")
        self.held.append(self.lock is not None and self.lock.locked())
        if self.error is not None:
            raise self.error


class FakeSyncHistory:
    """The last successful sync, which a test sets."""

    def __init__(self) -> None:
        self.last_success: SyncAttempt | None = None

    def history(self) -> SyncHistory:
        return SyncHistory(self.last_success, self.last_success)


class FakeRepSource:
    """Give the same stored reps for every session, or None for no stored file. Record each
    session asked for."""

    def __init__(self, reps: tuple[ReviewLap, ...] | None = None) -> None:
        self.reps = reps
        self.sessions: list[RunSession] = []

    def stored_reps(self, session: RunSession) -> tuple[ReviewLap, ...] | None:
        self.sessions.append(session)
        return self.reps


class FakeActivityFileSource:
    """Return the given content for every activity, or raise the given error."""

    def __init__(self, content: bytes | None = b"zip", error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.downloads: list[int] = []

    def download(self, api_key: str, garmin_id: int) -> bytes | None:
        del api_key
        self.downloads.append(garmin_id)
        if self.error is not None:
            raise self.error
        return self.content


class FakeRecordingReader:
    def __init__(self, recording: Recording | None) -> None:
        self.recording = recording

    def read(self, content: bytes) -> Recording | None:
        del content
        return self.recording


class FakeClock:
    START = datetime(2026, 11, 29, 16, 12, tzinfo=UTC)

    def __init__(self) -> None:
        self.moment = self.START

    def now(self) -> datetime:
        return self.moment

    def advance(self, minutes: int) -> None:
        self.moment += timedelta(minutes=minutes)


def a_run(garmin_id: int, day: int, name: str = "Easy run") -> Activity:
    return Activity(
        garmin_id=garmin_id,
        type=ActivityType.RUN,
        name=name,
        started_at_local=datetime(2026, 11, day, 6, 30),  # noqa: DTZ001 - local time, no offset
        started_at_utc=datetime(2026, 11, day, 12, 30, tzinfo=UTC),
        duration_s=2227.0,
        distance_m=6470.0,
        average_hr=138,
    )


def a_strength(garmin_id: int, on: date, minutes: int) -> Activity:
    """A strength activity at 18:00 local time on the date."""
    return Activity(
        garmin_id=garmin_id,
        type=ActivityType.STRENGTH,
        name="Strength",
        started_at_local=datetime.combine(on, time(18)),
        started_at_utc=datetime.combine(on, time(23), tzinfo=UTC),
        duration_s=minutes * 60.0,
    )


def a_workout(
    workout_id: str,
    start: datetime,
    minutes: int,
    routine_id: str | None = None,
    updated_at: datetime | None = None,
) -> HevyWorkout:
    """A Hevy workout with no exercises, read as the Hevy adapter reads one (ASSUMED names)."""
    end = start + timedelta(minutes=minutes)
    body: dict[str, str | list[str] | None] = {
        "id": workout_id,
        "title": "Lift",
        "routine_id": routine_id,
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "updated_at": (updated_at or end).isoformat(),
        "exercises": [],
    }
    return parse_workout(json.dumps(body))


class FakeProposer:
    """Give the answers in order: a proposal, or an error to raise. Record each request."""

    def __init__(self, *answers: Proposal | Exception) -> None:
        self._answers = list(answers)
        self.requests: list[ProposalRequest] = []

    def propose(self, request: ProposalRequest) -> Proposal:
        self.requests.append(request)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeAnsweringProposer(FakeProposer):
    """Answer each request with `answer`, and record it."""

    def __init__(self, answer: Callable[[ProposalRequest], Proposal]) -> None:
        super().__init__()
        self._answer = answer

    def propose(self, request: ProposalRequest) -> Proposal:
        self.requests.append(request)
        return self._answer(request)


class FakeLiftProposer:
    """Give the answers in order: a lifting session, or an error to raise. Record each request."""

    def __init__(self, *answers: LiftingSession | Exception) -> None:
        self._answers = list(answers)
        self.requests: list[LiftRequest] = []
        self.while_answering: Callable[[], object] | None = None

    def propose_lift(self, request: LiftRequest) -> LiftingSession:
        self.requests.append(request)
        if self.while_answering is not None:
            self.while_answering()
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeAdjustmentProposer:
    """Give the answers in order: moves, an error to raise, or a function to call for the
    answer, for something that happens while Claude answers. Record each request."""

    def __init__(
        self, *answers: AdjustmentProposal | Exception | Callable[[], AdjustmentProposal]
    ) -> None:
        self._answers = list(answers)
        self.requests: list[AdjustmentRequest] = []

    def propose_adjustment(self, request: AdjustmentRequest) -> AdjustmentProposal:
        self.requests.append(request)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, AdjustmentProposal) else answer()


class FakeWindowProposer:
    """Give the answers in order: the sessions of the entering weeks, or an error to raise.
    Record each request."""

    def __init__(self, *answers: WindowProposal | Exception) -> None:
        self._answers = list(answers)
        self.requests: list[WindowRequest] = []

    def propose_window(self, request: WindowRequest) -> WindowProposal:
        self.requests.append(request)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeDuringWindowProposer(FakeWindowProposer):
    """Run `during` at each call before the answer, as if it happened while Claude answers."""

    def __init__(self, during: Callable[[], object], *answers: WindowProposal | Exception) -> None:
        super().__init__(*answers)
        self._during = during

    def propose_window(self, request: WindowRequest) -> WindowProposal:
        self._during()
        return super().propose_window(request)


class FakePlanBuildStore:
    def __init__(self) -> None:
        self.builds: dict[int, PlanBuild] = {}
        self.calls: dict[int, int] = {}

    def start(  # noqa: PLR0913 - the build's values by keyword
        self,
        event: Event,
        at: datetime,
        base_plan_id: int | None = None,
        *,
        reason: BuildReason | None = None,
        replan_from: date | None = None,
        plan_type: PlanType | None = None,
    ) -> PlanBuild:
        build = PlanBuild(0, event, BuildState.RUNNING, (), None, None, at, None)
        return self._start(
            replace(
                build,
                base_plan_id=base_plan_id,
                reason=reason,
                replan_from=replan_from,
                plan_type=plan_type,
            )
        )

    def start_maintenance(
        self,
        weekly_target_m: float,
        base_plan_id: int | None,
        at: datetime,
        *,
        reason: BuildReason | None = None,
        replan_from: date | None = None,
    ) -> PlanBuild:
        build = PlanBuild(0, None, BuildState.RUNNING, (), None, None, at, None)
        return self._start(
            replace(
                build,
                kind=PlanKind.MAINTENANCE,
                weekly_target_m=weekly_target_m,
                base_plan_id=base_plan_id,
                reason=reason,
                replan_from=replan_from,
            )
        )

    def _start(self, build: PlanBuild) -> PlanBuild:
        if any(build.state is BuildState.RUNNING for build in self.builds.values()):
            raise BuildInProgressError
        build = replace(build, id=len(self.builds) + 1)
        self.builds[build.id] = build
        self.calls[build.id] = 0
        return build

    def add_try(self, build_id: int, failures: Sequence[GuardrailFailure]) -> None:
        self.calls[build_id] += 1
        if failures:
            build = self.builds[build_id]
            tries = (*build.tries, BuildTry(self.calls[build_id], tuple(failures)))
            self.builds[build_id] = replace(build, tries=tries)

    def finish(
        self,
        build_id: int,
        state: BuildState,
        at: datetime,
        plan_id: int | None = None,
        error: str | None = None,
    ) -> None:
        build = self.builds[build_id]
        self.builds[build_id] = replace(
            build, state=state, finished_at=at, plan_id=plan_id, error=error
        )

    def get(self, build_id: int) -> PlanBuild | None:
        return self.builds.get(build_id)

    def of_plan(self, plan_id: int) -> PlanBuild | None:
        return next((b for b in self.builds.values() if b.plan_id == plan_id), None)

    def latest(self) -> PlanBuild | None:
        return self.builds[max(self.builds)] if self.builds else None

    def latest_on(self, base_plan_id: int) -> PlanBuild | None:
        return next(
            (b for b in reversed(self.builds.values()) if b.base_plan_id == base_plan_id), None
        )

    def abandon_running(self, at: datetime, error: str) -> None:
        for build in list(self.builds.values()):
            if build.state is BuildState.RUNNING:
                self.finish(build.id, BuildState.FAILED, at, error=error)


def _raised(old: LiftExercise, new: LiftExercise) -> LiftExercise:
    if old.exercise is not new.exercise:
        return old
    return replace(old, load_kg=max(old.load_kg, new.load_kg))


class FakePlanStore:
    """Keep plans in a list. A new plan takes the kind, event and target of its build from
    `builds`.

    `rebuilds` holds the session id, tries and time of each lift rebuild, and `saved_links` the
    sessions of each `save_links` that changed a plan. `unplanned` holds the Garmin ids of the
    activities that the runner unplanned, with the time.
    """

    def __init__(self, builds: FakePlanBuildStore, *plans: Plan) -> None:
        self._builds = builds
        self.plans = list(plans)
        self.rebuilds: list[tuple[int, int, datetime]] = []
        self.saved_links: list[tuple[tuple[RunSession, ...], tuple[LiftingSession, ...]]] = []
        self.unplanned: dict[int, datetime] = {}
        self.unplanned_workouts: dict[str, datetime] = {}
        """The Hevy workouts whose link the runner removed, with the time."""
        self.events: dict[int, Event] = {}
        """The goal event of each recovery block, by its plan id."""
        self.event_activities: dict[int, int] = {}
        self.activities: dict[int, Activity] = {}
        """The stored activities that an event result can read, by Garmin id."""

    def add_pending(  # noqa: PLR0913 - the plan's values, and its window by keyword
        self,
        build_id: int,
        proposal: Proposal,
        starts_on: date,
        baseline_weekly_m: float,
        at: datetime,
        *,
        detail_through: int | None = None,
    ) -> Plan:
        self.plans = [
            replace(p, state=PlanState.REJECTED) if p.state is PlanState.PENDING else p
            for p in self.plans
        ]
        build = self._builds.builds[build_id]
        plan = Plan(
            len(self.plans) + 1,
            build.kind,
            PlanState.PENDING,
            build.event,
            starts_on,
            baseline_weekly_m,
            proposal.weeks,
            proposal.sessions,
            at,
            lifts=proposal.lifts,
            weekly_target_m=build.weekly_target_m,
            detail_through=detail_through,
            plan_type=build.plan_type,
        )
        self.plans.append(plan)
        return plan

    def get(self, plan_id: int) -> Plan | None:
        return next((p for p in self.plans if p.id == plan_id), None)

    def active(self) -> Plan | None:
        return next((p for p in self.plans if p.state is PlanState.ACTIVE), None)

    def pending(self) -> Plan | None:
        return next((p for p in self.plans if p.state is PlanState.PENDING), None)

    def approve(self, plan_id: int, at: datetime, proposal: Proposal | None = None) -> Plan:
        if proposal is not None:
            # Like the database, the sessions and lifts of the proposal get new ids.
            plan = self.get(plan_id)
            assert plan is not None
            old = [s.id or 0 for p in self.plans for s in (*p.sessions, *p.lifts)]
            ids = count(max(old, default=0) + 1)
            self.plans[self.plans.index(plan)] = replace(
                plan,
                weeks=proposal.weeks,
                sessions=tuple(replace(s, id=next(ids)) for s in proposal.sessions),
                lifts=tuple(replace(lift, id=next(ids)) for lift in proposal.lifts),
            )
        self.plans = [
            replace(p, state=PlanState.REPLACED) if p.state is PlanState.ACTIVE else p
            for p in self.plans
        ]
        return self._set(plan_id, state=PlanState.ACTIVE, approved_at=at)

    def reject(self, plan_id: int) -> None:
        self._set(plan_id, state=PlanState.REJECTED)

    def plan_of_session(self, session_id: int) -> Plan | None:
        return next(
            (
                p
                for p in self.plans
                if session_id in {s.id for s in (*p.sessions, *p.lifts, *p.mobility)}
            ),
            None,
        )

    def save_lift(self, lift: LiftingSession) -> LiftingSession:
        plan = None if lift.id is None else self.plan_of_session(lift.id)
        if plan is None or all(old.id != lift.id for old in plan.lifts):
            raise SessionNotFoundError
        saved = replace(lift, on=next(old.on for old in plan.lifts if old.id == lift.id))
        lifts = tuple(saved if old.id == lift.id else old for old in plan.lifts)
        self.plans[self.plans.index(plan)] = replace(plan, lifts=lifts)
        return saved

    def save_steps(self, plan_id: int, sessions: Sequence[RunSession]) -> int:
        """Like the database: only a run of the plan that is as the session that asked."""
        plan = next((p for p in self.plans if p.id == plan_id), None)
        if plan is None:
            return 0
        wanted = {s.id: s for s in sessions}
        saved = [
            wanted[old.id]
            for old in plan.sessions
            if old.id in wanted and replace(wanted[old.id], steps=()) == old
        ]
        done = {s.id: s for s in saved}
        runs = tuple(done.get(old.id, old) for old in plan.sessions)
        self.plans[self.plans.index(plan)] = replace(plan, sessions=runs)
        return len(saved)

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
        """Like the database: only an active plan, unknown ids skipped, a marked lift completed.

        The plan is found by its id, not by session ids: a pending plan here keeps the ids of
        the weeks that it copied. It does not re-check the Hevy workouts that the lifts link to,
        as the database's `_workouts_hold` does: that check is tested on SQL only, in
        `test_hevy_links_round_trip_and_survive_an_approve_while_their_workouts_hold`."""
        self._save_links(plan_id, runs, lifts, mobility, loads=loads, ruled=ruled)

    def _save_links(  # noqa: PLR0913 - as save_links
        self,
        plan_id: int,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        mobility: Sequence[MobilitySession] = (),
        *,
        loads: Sequence[LiftingSession] = (),
        ruled: Sequence[AdjustedSession] = (),
    ) -> bool:
        """`save_links`; False, and nothing written, when a rule change's session changed."""
        plan = self.get(plan_id)
        if plan is None or plan.state is not PlanState.ACTIVE:
            return False
        new = {s.id: s for s in (*runs, *lifts) if s.id is not None}

        def linked[S: RunSession | LiftingSession](old: S) -> S:
            s = None if old.id is None else new.get(old.id)
            if s is None:
                return old
            keep = isinstance(old, LiftingSession) and old.mark is not None
            # A stale snapshot does not plan a skipped session again; a link completes it.
            keep = keep or (old.state is SessionState.SKIPPED and s.activity is None)
            state = old.state if keep and s.state is not SessionState.COMPLETED else s.state
            old = replace(old, activity=s.activity, state=state, manual_link=s.manual_link)
            if isinstance(old, LiftingSession) and isinstance(s, LiftingSession):
                old = replace(
                    old, hevy_workout_id=s.hevy_workout_id, hevy_manual_link=s.hevy_manual_link
                )
            return old

        raised = {lift.id: lift.exercises for lift in loads}

        def loaded(old: LiftingSession) -> LiftingSession:
            """Like the database: each load at its position, same exercise only, never lower."""
            new = raised.get(old.id) or ()
            if old.state is not SessionState.PLANNED:
                return old
            return replace(
                old,
                exercises=tuple(map(_raised, old.exercises, (*new, *old.exercises[len(new) :]))),
            )

        after = {c.after.id: c for c in ruled if c.after is not None}

        def rule[S: RunSession | LiftingSession](old: S) -> S:
            return _rule_write(old, after.get(old.id))

        try:
            sessions = tuple(rule(linked(s)) for s in plan.sessions)
            new_lifts = tuple(loaded(rule(linked(lift))) for lift in plan.lifts)
        except PlanChangedError:
            return False
        self.saved_links.append((tuple(runs), tuple(lifts)))
        self.plans[self.plans.index(plan)] = replace(
            plan,
            sessions=sessions,
            lifts=new_lifts,
            mobility=tuple(_mobility_state(m, mobility) for m in plan.mobility),
        )
        return True

    def unplanned_by_hand(self) -> frozenset[int]:
        return frozenset(self.unplanned)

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
        """Like the database: nothing changes, and False, unless the plan is active and each
        ruled session is as it was."""
        if not self._save_links(plan_id, runs, lifts, ruled=ruled):
            return False
        if removed_at is None:
            self.unplanned.pop(garmin_id, None)
        else:
            self.unplanned.setdefault(garmin_id, removed_at)
        return True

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
        """Like the database, apart from the check of the stored workout: nothing changes, and
        False, unless the plan is active and each ruled session is as it was.
        `unplanned_workouts` holds the removals."""
        if not self._save_links(plan_id, runs, lifts, ruled=ruled):
            return False
        if removed_at is None:
            self.unplanned_workouts.pop(workout_id, None)
        else:
            self.unplanned_workouts.setdefault(workout_id, removed_at)
        return True

    def sessions_of(self, garmin_ids: Sequence[int]) -> dict[int, RunSession | LiftingSession]:
        """Like the database: the active plan, else the replaced plan approved last, before the
        first day of the active plan."""
        active = self.active()
        kept = [p for p in self.plans if p.state in {PlanState.ACTIVE, PlanState.REPLACED}]
        kept.sort(
            key=lambda p: (
                p.state is PlanState.ACTIVE,
                p.approved_at or datetime.min.replace(tzinfo=UTC),
            )
        )
        return {
            s.activity.garmin_id: s
            for p in kept
            for s in (*p.sessions, *p.lifts)
            if s.activity is not None
            and s.activity.garmin_id in garmin_ids
            and (p is active or active is None or s.on < active.starts_on)
        }

    def first_plan_day(self) -> date | None:
        kept = [p for p in self.plans if p.state in {PlanState.ACTIVE, PlanState.REPLACED}]
        return min((p.starts_on for p in kept), default=None)

    def active_weeks(self) -> tuple[date, date] | None:
        plan = self.active()
        if plan is None or not plan.weeks:
            return None
        return plan.starts_on, max(w.starts_on for w in plan.weeks) + timedelta(weeks=1)

    def add_rebuild(self, session_id: int, tries: int, at: datetime) -> None:
        self.rebuilds.append((session_id, tries, at))

    def add_recovery(
        self,
        event_plan_id: int,
        proposal: Proposal,
        starts_on: date,
        baseline_weekly_m: float,
        at: datetime,
    ) -> Plan | None:
        """Like the database: None unless the event plan is the active event plan. A pending
        rebuild of it is rejected. The sessions get new ids."""
        event_plan = self.get(event_plan_id)
        if (
            event_plan is None
            or event_plan.state is not PlanState.ACTIVE
            or event_plan.kind is not PlanKind.EVENT
            or event_plan.event is None
        ):
            return None
        self._set(event_plan_id, state=PlanState.REPLACED)
        for p in self.plans:
            build = self._builds.of_plan(p.id)
            if p.state is PlanState.PENDING and build and build.base_plan_id == event_plan_id:
                self._set(p.id, state=PlanState.REJECTED)
        old = [s.id or 0 for p in self.plans for s in (*p.sessions, *p.lifts, *p.mobility)]
        ids = count(max(old, default=0) + 1)
        plan = Plan(
            len(self.plans) + 1,
            PlanKind.RECOVERY,
            PlanState.ACTIVE,
            None,
            starts_on,
            baseline_weekly_m,
            proposal.weeks,
            tuple(replace(s, id=next(ids)) for s in proposal.sessions),
            at,
            approved_at=at,
            mobility=tuple(replace(m, id=next(ids)) for m in proposal.mobility),
        )
        self.plans.append(plan)
        self.events[plan.id] = event_plan.event
        return plan

    def save_event_activity(self, plan_id: int, garmin_id: int) -> None:
        self.event_activities[plan_id] = garmin_id

    def event_result(self) -> EventResult | None:
        """Like the database: the recovery block approved last, active or replaced."""
        blocks = [
            p
            for p in self.plans
            if p.kind is PlanKind.RECOVERY and p.state in {PlanState.ACTIVE, PlanState.REPLACED}
        ]
        if not blocks:
            return None
        block = max(blocks, key=lambda p: (p.approved_at or p.created_at, p.id))
        garmin_id = self.event_activities.get(block.id)
        activity = None if garmin_id is None else self.activities.get(garmin_id)
        return EventResult(block.id, self.events[block.id], activity)

    def save_mobility(self, mobility: MobilitySession) -> MobilitySession:
        plan = next((p for p in self.plans if mobility.id in {m.id for m in p.mobility}), None)
        if plan is None or mobility.id is None:
            raise SessionNotFoundError
        saved = replace(mobility, on=next(m.on for m in plan.mobility if m.id == mobility.id))
        own = tuple(saved if m.id == mobility.id else m for m in plan.mobility)
        self.plans[self.plans.index(plan)] = replace(plan, mobility=own)
        return saved

    def _set(self, plan_id: int, **changes: PlanState | datetime) -> Plan:
        index = next(i for i, p in enumerate(self.plans) if p.id == plan_id)
        self.plans[index] = replace(self.plans[index], **changes)
        return self.plans[index]


class FakeAdjustmentStore:
    """Keep the adjustment log in a dict, and move sessions of the plans of `plans`.

    Like the database: a cause starts once, and an apply checks the plan and each session first.
    The plan is found by its id first, then the session by its id inside it, because a pending
    plan here keeps the session ids of the weeks that it copied.
    """

    def __init__(self, plans: FakePlanStore) -> None:
        self._plans = plans
        self.rows: dict[int, Adjustment] = {}
        self._keys: dict[int, str | None] = {}
        self.stale_undo = False
        """When set, `undo` raises `PlanChangedError`, as when the plan changed after the checks
        of the manager."""
        self.approves = 0
        """The calls of `approve`."""

    @property
    def calls(self) -> int:
        return sum(row.tries for row in self.rows.values())

    def calls_since(self, at: datetime) -> int:
        return sum(row.tries for row in self.rows.values() if row.at >= at)

    def start(self, trigger: Trigger, plan_id: int, at: datetime) -> int | None:
        if trigger.key in self._keys.values():
            return None
        adjustment_id = len(self.rows) + 1
        session = trigger.session
        self.rows[adjustment_id] = Adjustment(
            adjustment_id,
            at,
            plan_id,
            trigger.kind,
            session.on,
            session.run_type,
            None,
            AdjustmentStatus.RUNNING,
            "",
            0,
            (),
            (),
            trigger.facts,
        )
        self._keys[adjustment_id] = trigger.key
        return adjustment_id

    def start_request(self, plan_id: int, on: date, text: str, at: datetime) -> int:
        """Like the database: one running request at a time."""
        if any(
            r.trigger is TriggerKind.REQUEST and r.status is AdjustmentStatus.RUNNING
            for r in self.rows.values()
        ):
            raise RequestRunningError
        adjustment_id = len(self.rows) + 1
        self.rows[adjustment_id] = Adjustment(
            adjustment_id,
            at,
            plan_id,
            TriggerKind.REQUEST,
            on,
            None,
            None,
            AdjustmentStatus.RUNNING,
            "",
            0,
            (),
            (),
            note=text,
        )
        self._keys[adjustment_id] = None
        return adjustment_id

    def end_running(self, adjustment_id: int, status: AdjustmentStatus, reason: str) -> bool:
        row = self.rows.get(adjustment_id)
        if row is None or row.status is not AdjustmentStatus.RUNNING:
            return False
        self.rows[adjustment_id] = replace(row, status=status, reason=reason)
        return True

    def _running(self, adjustment_id: int) -> Adjustment:
        row = self.rows[adjustment_id]
        if row.status is not AdjustmentStatus.RUNNING:
            raise AdjustmentNotRunningError
        return row

    def taken(self, keys: Collection[str]) -> frozenset[str]:
        return frozenset(key for key in self._keys.values() if key is not None and key in keys)

    def add_try(self, adjustment_id: int, failures: Sequence[GuardrailFailure]) -> None:
        row = self.rows[adjustment_id]
        tries = row.tries + 1
        found = (*row.failures, BuildTry(tries, tuple(failures))) if failures else row.failures
        self.rows[adjustment_id] = replace(row, tries=tries, failures=found)

    def finish(
        self,
        adjustment_id: int,
        status: AdjustmentStatus,
        reason: str,
        kind: AdjustmentKind | None = None,
    ) -> None:
        row = self.rows[adjustment_id]
        if row.status is not AdjustmentStatus.RUNNING:
            return
        self.rows[adjustment_id] = replace(row, status=status, reason=reason, kind=kind)

    def by_key(self, key: str) -> Adjustment | None:
        return next((self.rows[i] for i, k in self._keys.items() if k == key), None)

    def key_of(self, adjustment_id: int) -> str | None:
        return self._keys.get(adjustment_id)

    def list(self) -> tuple[Adjustment, ...]:
        return tuple(sorted(self.rows.values(), key=lambda a: (a.at, a.id), reverse=True))

    def wait(
        self,
        adjustment_id: int,
        changes: Sequence[AdjustedSession],
        weeks: Sequence[WeekChange],
        rules: Collection[MajorRule],
        reason: str,
    ) -> None:
        content = tuple(AdjustedSession(_content(c.before), _content(c.after)) for c in changes)
        self.rows[adjustment_id] = replace(
            self._running(adjustment_id),
            status=AdjustmentStatus.WAITING,
            kind=AdjustmentKind.MAJOR,
            reason=reason,
            changes=content,
            weeks=tuple(weeks),
            rules=frozenset(rules),
        )

    def waiting(self) -> tuple[Adjustment, ...]:
        rows = [row for row in self.rows.values() if row.status is AdjustmentStatus.WAITING]
        return tuple(sorted(rows, key=lambda a: (a.at, a.id)))

    def active_waiting(self) -> tuple[Adjustment, ...]:
        active = self._plans.active()
        return tuple(r for r in self.waiting() if active is not None and r.plan_id == active.id)

    def get(self, adjustment_id: int) -> Adjustment | None:
        return self.rows.get(adjustment_id)

    def approve(self, adjustment_id: int) -> None:
        """Like the database: the stored after, or `PlanChangedError` and nothing written."""
        self.approves += 1
        row = self._waiting(adjustment_id)
        plan = self._plans.get(row.plan_id)
        if plan is None or plan.state is not PlanState.ACTIVE or run_clash(plan, row.changes):
            raise PlanChangedError
        after: dict[int, RunSession | LiftingSession] = {}
        for change in row.changes:
            before = change.before
            now = next(
                (s for s in (*plan.sessions, *plan.lifts) if before and s.id == before.id), None
            )
            if (
                now is None
                or change.after is None
                or now.activity is not None
                or (isinstance(now, LiftingSession) and now.mark is not None)
                or now.state not in {SessionState.PLANNED, SessionState.MISSED}
                or _content(now) != before
            ):
                raise PlanChangedError
            after[now.id or 0] = change.after
        weeks = {w.number: w for w in plan.weeks}
        for week in row.weeks:
            now_week = weeks.get(week.number)
            if now_week is None or (now_week.volume_m, now_week.long_run_m) != (
                week.volume_before_m,
                week.long_run_before_m,
            ):
                raise PlanChangedError
            weeks[week.number] = replace(
                now_week, volume_m=week.volume_after_m, long_run_m=week.long_run_after_m
            )

        def written[S: RunSession | LiftingSession](s: S) -> S:
            new = after.get(s.id or 0)
            if new is None:
                return s
            if isinstance(s, RunSession) and isinstance(new, RunSession):
                return replace(
                    s,
                    on=new.on,
                    state=SessionState.PLANNED,
                    run_type=new.run_type,
                    distance_m=new.distance_m,
                    pace_zone=new.pace_zone,
                    description=new.description,
                    uncapped_m=new.uncapped_m,
                    uncapped_zone=new.uncapped_zone,
                    carried_from=new.carried_from,
                    steps=new.steps,
                )
            return replace(s, on=new.on, state=SessionState.PLANNED)

        self._plans.plans[self._plans.plans.index(plan)] = replace(
            plan,
            weeks=tuple(weeks[w.number] for w in plan.weeks),
            sessions=tuple(written(s) for s in plan.sessions),
            lifts=tuple(written(s) for s in plan.lifts),
        )
        self.rows[adjustment_id] = replace(row, status=AdjustmentStatus.APPROVED)

    def end_waiting(self, adjustment_id: int, status: AdjustmentStatus, reason: str) -> bool:
        row = self.rows.get(adjustment_id)
        if row is None or row.status is not AdjustmentStatus.WAITING:
            return False
        self.rows[adjustment_id] = replace(row, status=status, reason=reason)
        return True

    def reject(self, adjustment_id: int, note: str | None, at: datetime, busy: str) -> int | None:
        row = self._waiting(adjustment_id)
        self.rows[adjustment_id] = replace(row, status=AdjustmentStatus.REJECTED, reject_note=note)
        if note is None:
            return None
        held = row.trigger is TriggerKind.REQUEST and any(
            r.trigger is TriggerKind.REQUEST and r.status is AdjustmentStatus.RUNNING
            for r in self.rows.values()
        )
        follow_up = len(self.rows) + 1
        self.rows[follow_up] = Adjustment(
            follow_up,
            at,
            row.plan_id,
            row.trigger,
            row.trigger_on,
            row.trigger_run_type,
            None,
            AdjustmentStatus.SKIPPED if held else AdjustmentStatus.RUNNING,
            busy if held else "",
            0,
            (),
            (),
            row.facts,
            note=note,
            follows_id=adjustment_id,
            disruption_id=row.disruption_id,
        )
        self._keys[follow_up] = None
        return follow_up

    def _waiting(self, adjustment_id: int) -> Adjustment:
        row = self.rows.get(adjustment_id)
        if row is None:
            raise AdjustmentNotFoundError
        if row.status is not AdjustmentStatus.WAITING:
            raise AdjustmentNotWaitingError
        return row

    def undo(self, adjustment_id: int, undo: Undo, reason: str, at: datetime, today: date) -> int:
        """Like the database: every check first, then each session back with its state, each
        week, the undone row and the undo's own row."""
        if self.stale_undo:
            raise PlanChangedError
        target = self.rows.get(adjustment_id)
        if target is None:
            raise AdjustmentNotFoundError
        if not undoable(target):
            raise AdjustmentNotUndoableError
        plan = self._plans.get(target.plan_id)
        if plan is None or plan.state is not PlanState.ACTIVE:
            raise PlanChangedError
        others = [r for r in self.rows.values() if r.id != target.id]
        waiting = [r for r in others if r.status is AdjustmentStatus.WAITING]
        if undo_blocker(target, others, waiting) is not None or run_clash(plan, undo.changes):
            raise PlanChangedError
        back = _undone_sessions(plan, undo, today)
        weeks = {w.number: w for w in plan.weeks}
        for week in undo.weeks:
            now_week = weeks.get(week.number)
            if now_week is None or (now_week.volume_m, now_week.long_run_m) != (
                week.volume_before_m,
                week.long_run_before_m,
            ):
                raise PlanChangedError
            weeks[week.number] = replace(
                now_week, volume_m=week.volume_after_m, long_run_m=week.long_run_after_m
            )

        def written[S: RunSession | LiftingSession](s: S) -> S:
            new = back.get(s.id or 0)
            if isinstance(s, RunSession) and isinstance(new, RunSession):
                return replace(
                    s,
                    on=new.on,
                    state=new.state,
                    run_type=new.run_type,
                    distance_m=new.distance_m,
                    pace_zone=new.pace_zone,
                    description=new.description,
                    uncapped_m=new.uncapped_m,
                    uncapped_zone=new.uncapped_zone,
                    carried_from=new.carried_from,
                    steps=new.steps,
                )
            return s if new is None else replace(s, on=new.on, state=new.state)

        self._plans.plans[self._plans.plans.index(plan)] = replace(
            plan,
            weeks=tuple(weeks[w.number] for w in plan.weeks),
            sessions=tuple(written(s) for s in plan.sessions),
            lifts=tuple(written(s) for s in plan.lifts),
        )
        self.rows[adjustment_id] = replace(target, status=AdjustmentStatus.UNDONE)
        undo_id = len(self.rows) + 1
        self.rows[undo_id] = Adjustment(
            undo_id,
            at,
            target.plan_id,
            target.trigger,
            target.trigger_on,
            target.trigger_run_type,
            target.kind,
            AdjustmentStatus.APPLIED,
            reason,
            0,
            (),
            tuple(AdjustedSession(_content(c.before), _content(c.after)) for c in undo.changes),
            weeks=tuple(undo.weeks),
            undoes_id=adjustment_id,
        )
        self._keys[undo_id] = None
        return undo_id

    def add(  # noqa: PLR0913 - the row of a disruption, as the database's save writes it
        self,
        disruption: Disruption,
        plan_id: int,
        *,
        at: datetime,
        status: AdjustmentStatus,
        reason: str,
        changes: tuple[AdjustedSession, ...],
        key: str | None,
        niggle_id: int | None = None,
    ) -> int:
        """The row of a disruption, or with `niggle_id` the rule row of that niggle."""
        adjustment_id = len(self.rows) + 1
        kind = AdjustmentKind.MAJOR if status is AdjustmentStatus.APPLIED else None
        niggled = niggle_id is not None
        self.rows[adjustment_id] = Adjustment(
            adjustment_id,
            at,
            plan_id,
            TriggerKind.NIGGLE if niggled else TriggerKind.DISRUPTION,
            disruption.starts_on,
            None,
            kind,
            status,
            reason,
            0,
            (),
            changes,
            disruption_id=None if niggled else disruption.id,
            niggle_id=niggle_id,
        )
        self._keys[adjustment_id] = key
        return adjustment_id

    def abandon_running(self, error: str) -> None:
        for row in list(self.rows.values()):
            if row.status is AdjustmentStatus.RUNNING:
                self.finish(row.id, AdjustmentStatus.FAILED, error)

    def apply(
        self,
        adjustment_id: int,
        plan_id: int,
        changes: Sequence[AdjustedSession],
        kind: AdjustmentKind,
        reason: str,
    ) -> None:
        self._running(adjustment_id)
        plan = self._plans.get(plan_id)
        if plan is None or plan.state is not PlanState.ACTIVE:
            raise PlanChangedError
        moved: dict[int, date] = {}
        for change in changes:
            before, after = change.before, change.after
            now = next(
                (s for s in (*plan.sessions, *plan.lifts) if before and s.id == before.id), None
            )
            if (
                now is None
                or before is None
                or after is None
                or now.activity is not None
                or (isinstance(now, LiftingSession) and now.mark is not None)
                or before.state not in {SessionState.PLANNED, SessionState.MISSED}
                or now.state is not before.state
                or now.on != before.on
            ):
                raise PlanChangedError
            moved[before.id or 0] = after.on

        def at[S: RunSession | LiftingSession](s: S) -> S:
            on = moved.get(s.id or 0)
            return s if on is None else replace(s, on=on, state=SessionState.PLANNED)

        self._plans.plans[self._plans.plans.index(plan)] = replace(
            plan,
            sessions=tuple(at(s) for s in plan.sessions),
            lifts=tuple(at(s) for s in plan.lifts),
        )
        content = tuple(AdjustedSession(_content(c.before), _content(c.after)) for c in changes)
        row = self.rows[adjustment_id]
        self.rows[adjustment_id] = replace(
            row, status=AdjustmentStatus.APPLIED, kind=kind, reason=reason, changes=content
        )

    def move(self, plan_id: int, change: AdjustedSession, reason: str, at: datetime) -> int:
        """Like the database: the plan active, the session exactly as before and planned, not
        held by a waiting proposal, and no other run on a run's new day; then the move and its
        own applied row, or `PlanChangedError` and nothing written."""
        plan = self._plans.get(plan_id)
        before, after = change.before, change.after
        if plan is None or plan.state is not PlanState.ACTIVE or before is None or after is None:
            raise PlanChangedError
        now = next((s for s in (*plan.sessions, *plan.lifts) if s.id == before.id), None)
        held = {
            s.id
            for row in self.waiting()
            if row.plan_id == plan_id
            for c in row.changes
            for s in (c.before, c.after)
            if s is not None
        }
        if (
            now is None
            or now.activity is not None
            or (isinstance(now, LiftingSession) and now.mark is not None)
            or now.state is not SessionState.PLANNED
            or _content(now) != before
            or before.id in held
            or (
                isinstance(after, RunSession)
                and any(s.on == after.on and s.id != before.id for s in plan.sessions)
            )
        ):
            raise PlanChangedError

        def at_day[S: RunSession | LiftingSession](s: S) -> S:
            return replace(s, on=after.on) if s.id == before.id else s

        self._plans.plans[self._plans.plans.index(plan)] = replace(
            plan,
            sessions=tuple(at_day(s) for s in plan.sessions),
            lifts=tuple(at_day(s) for s in plan.lifts),
        )
        move_id = len(self.rows) + 1
        run_type = before.run_type if isinstance(before, RunSession) else None
        self.rows[move_id] = Adjustment(
            move_id,
            at,
            plan_id,
            TriggerKind.HAND_MOVE,
            before.on,
            run_type,
            AdjustmentKind.MINOR,
            AdjustmentStatus.APPLIED,
            reason,
            0,
            (),
            (AdjustedSession(_content(before), _content(after)),),
        )
        self._keys[move_id] = None
        return move_id


class FakeStaleMoveStore(FakeAdjustmentStore):
    """`move` finds the plan changed, as when a session changes after the manager's check and
    before the store's transaction."""

    def move(self, plan_id: int, change: AdjustedSession, reason: str, at: datetime) -> int:
        del plan_id, change, reason, at
        raise PlanChangedError


class FakeDisruptionStore:
    """Keep the disruptions in a dict, like the database: an overlap is refused, and a change of
    the dates or the mode takes the next revision. `save` writes the plans of `plans` and the
    log of `adjustments`."""

    def __init__(self, plans: FakePlanStore, adjustments: FakeAdjustmentStore) -> None:
        self._plans = plans
        self._adjustments = adjustments
        self.rows: dict[int, Disruption] = {}

    def disruptions(self) -> tuple[Disruption, ...]:
        return tuple(sorted(self.rows.values(), key=lambda d: (d.starts_on, d.id or 0)))

    def get(self, disruption_id: int) -> Disruption | None:
        return self.rows.get(disruption_id)

    def save_row(self, disruption: Disruption, at: datetime) -> Disruption:
        del at
        problem = overlap(disruption, [d for d in self.rows.values() if d.id != disruption.id])
        if problem is not None:
            raise DisruptionOverlapError(problem)
        old = None if disruption.id is None else self.rows.get(disruption.id)
        if disruption.id is not None and old is None:
            raise DisruptionNotFoundError
        if old is None:
            saved = replace(disruption, id=max(self.rows, default=0) + 1, revision=1)
        else:
            moved = (old.starts_on, old.ends_on, old.mode) != (
                disruption.starts_on,
                disruption.ends_on,
                disruption.mode,
            )
            saved = replace(disruption, revision=old.revision + moved)
        self.rows[saved.id or 0] = saved
        return saved

    def rule_rows(self, disruption_id: int) -> tuple[Adjustment, ...]:
        log = self._adjustments
        return tuple(
            row
            for row in sorted(log.rows.values(), key=lambda a: a.id)
            if row.disruption_id == disruption_id and row.status is AdjustmentStatus.APPLIED
            if log.key_of(row.id) is None and row.follows_id is None and row.undoes_id is None
            if not carry_row(row)
        )

    def carry_of(self, disruption_id: int) -> Adjustment | None:
        return next(
            (
                row
                for row in self._adjustments.rows.values()
                if row.disruption_id == disruption_id and carry_row(row)
                if row.status is AdjustmentStatus.APPLIED
            ),
            None,
        )

    def later(self, adjustment_id: int) -> tuple[Adjustment, ...]:
        rows = self._adjustments.rows.values()
        return tuple(sorted((r for r in rows if r.id > adjustment_id), key=lambda r: -r.id))

    def waiting(self, plan_id: int) -> tuple[Adjustment, ...]:
        return tuple(r for r in self._adjustments.waiting() if r.plan_id == plan_id)

    def carry(  # noqa: PLR0913 - as the database store
        self,
        disruption: Disruption,
        plan_id: int,
        change: AdjustedSession,
        *,
        rules: frozenset[MajorRule],
        reason: str,
        at: datetime,
    ) -> int:
        """Like the database: every check first, then the run and the log."""
        before = change.before
        if (
            before is None
            or before.state is not SessionState.PLANNED
            or before.id in held_ids(self.waiting(plan_id), plan_id)
            or self.rows.get(disruption.id or 0) != disruption
            or self.carry_of(disruption.id or 0) is not None
        ):
            raise PlanChangedError
        self.write(plan_id, (change,))
        log = self._adjustments
        row_id = log.add(
            disruption,
            plan_id,
            at=at,
            status=AdjustmentStatus.APPLIED,
            reason=reason,
            changes=(change,),
            key=None,
        )
        log.rows[row_id] = replace(
            log.rows[row_id], trigger=TriggerKind.HAND_MOVE, trigger_on=before.on, rules=rules
        )
        return row_id

    def proposal_of(self, disruption_id: int) -> Adjustment | None:
        log = self._adjustments
        return next(
            (
                row
                for row in sorted(log.rows.values(), key=lambda a: a.id, reverse=True)
                if row.disruption_id == disruption_id
                if log.key_of(row.id) is not None or row.follows_id is not None
            ),
            None,
        )

    def _end(self, disruption_id: int | None, reason: str) -> None:
        """Undo the rule rows of the disruption and the row of its carried run, and fail its
        waiting proposals."""
        log = self._adjustments
        carry = self.carry_of(disruption_id or 0)
        for row in (*self.rule_rows(disruption_id or 0), *([] if carry is None else [carry])):
            log.rows[row.id] = replace(row, status=AdjustmentStatus.UNDONE)
        for row in log.waiting():
            if row.disruption_id == disruption_id:
                log.rows[row.id] = replace(row, status=AdjustmentStatus.FAILED, reason=reason)

    def delete(
        self, disruption_id: int, plan_id: int | None, writes: Sequence[AdjustedSession]
    ) -> None:
        """Like the database: every check first, then the sessions, the log and the row."""
        if disruption_id not in self.rows:
            raise DisruptionNotFoundError
        if plan_id is not None:
            self.write(plan_id, writes)
        self._end(disruption_id, REMOVED)
        del self.rows[disruption_id]

    def write(self, plan_id: int, writes: Sequence[AdjustedSession]) -> None:
        """Check every write against the plan, then write them all."""
        plan = self._plans.get(plan_id)
        if plan is None or plan.state is not PlanState.ACTIVE:
            raise PlanChangedError
        now = {s.id: s for s in (*plan.sessions, *plan.lifts)}
        for c in writes:
            s = None if c.before is None else now.get(c.before.id)
            marked = isinstance(s, LiftingSession) and s.mark is not None
            if s is None or s.activity or marked or _content(s) != c.before or not c.after:
                raise PlanChangedError
        if run_clash(plan, planned_again(writes)):
            raise PlanChangedError
        after = {c.after.id: c.after for c in writes if c.after}

        def written[S: RunSession | LiftingSession](s: S) -> S:
            new = after.get(s.id)
            if isinstance(s, RunSession) and isinstance(new, RunSession):
                return replace(
                    s,
                    state=new.state,
                    run_type=new.run_type,
                    distance_m=new.distance_m,
                    pace_zone=new.pace_zone,
                    description=new.description,
                    uncapped_m=new.uncapped_m,
                    uncapped_zone=new.uncapped_zone,
                    carried_from=new.carried_from,
                    steps=new.steps,
                )
            if isinstance(s, LiftingSession) and isinstance(new, LiftingSession):
                return replace(
                    s,
                    state=new.state,
                    exercises=new.exercises,
                    description=new.description,
                    ruled_out=new.ruled_out,
                )
            return s if new is None else replace(s, state=new.state)

        self._plans.plans[self._plans.plans.index(plan)] = replace(
            plan,
            sessions=tuple(written(s) for s in plan.sessions),
            lifts=tuple(written(s) for s in plan.lifts),
        )

    def save(  # noqa: PLR0913 - as the database store
        self,
        disruption: Disruption,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        logged: Sequence[AdjustedSession] | None = None,
        propose: bool,
        at: datetime,
    ) -> SavedDisruption:
        """Like the database: every check first, then the row, the sessions and the log."""
        problem = overlap(disruption, [d for d in self.rows.values() if d.id != disruption.id])
        if problem is not None:
            raise DisruptionOverlapError(problem)
        old = None if disruption.id is None else self.rows.get(disruption.id)
        if disruption.id is not None and old is None:
            raise DisruptionNotFoundError
        self.write(plan_id, writes)
        saved = self.save_row(disruption, at)
        log = self._adjustments
        for row in log.waiting():
            days = {s.on for c in row.changes for s in (c.before, c.after) if s}
            ranges = [d for d in (old, saved) if d is not None]
            if row.plan_id == plan_id and any(inside(d, on) for d in ranges for on in days):
                log.rows[row.id] = replace(
                    row, status=AdjustmentStatus.FAILED, reason=WAITING_ENDED
                )
        if old is not None and old.revision != saved.revision:
            self._end(saved.id, PROPOSAL_ENDED)
        logged = writes if logged is None else logged
        rule_id = None
        if logged:
            content = tuple(AdjustedSession(_content(c.before), _content(c.after)) for c in logged)
            rule_id = log.add(
                saved,
                plan_id,
                at=at,
                status=AdjustmentStatus.APPLIED,
                reason=reason,
                changes=content,
                key=None,
            )
        proposal_id = None
        if propose and log.by_key(proposal_key(saved)) is None:
            proposal_id = log.add(
                saved,
                plan_id,
                at=at,
                status=AdjustmentStatus.RUNNING,
                reason="",
                changes=(),
                key=proposal_key(saved),
            )
        return SavedDisruption(saved, rule_id, proposal_id)


class FakeChangedDisruptionStore(FakeDisruptionStore):
    """The plan changes between each read and the save: every save and delete is refused."""

    def save(self, *_: object, **__: object) -> SavedDisruption:
        raise PlanChangedError

    def delete(self, *_: object, **__: object) -> None:
        raise PlanChangedError


class FakeSickStore(FakeDisruptionStore):
    """Keep the sick entries as the database does: every check first, then the row, the
    sessions and the log."""

    def open_sick(self) -> Disruption | None:
        sick = DisruptionMode.SICK
        return next((d for d in self.disruptions() if d.mode is sick and not d.ends_on), None)

    def start_sick(  # noqa: PLR0913 - as the database store
        self,
        entry: Disruption,
        plan_id: int | None,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> SavedDisruption:
        problem = overlap(entry, list(self.rows.values()))
        if problem is not None:
            raise DisruptionOverlapError(problem)
        if plan_id is not None:
            self.write(plan_id, writes)
        saved = self.save_row(entry, at)
        if plan_id is None:
            return SavedDisruption(saved, None, None)
        ends = replace(saved, ends_on=today)
        return SavedDisruption(
            saved, self._log(saved, plan_id, writes, ends=ends, reason=reason, at=at), None
        )

    def hand_moves(self, plan_id: int) -> tuple[Adjustment, ...]:
        return tuple(
            row
            for row in sorted(self._adjustments.rows.values(), key=lambda a: a.id)
            if row.plan_id == plan_id and row.trigger is TriggerKind.HAND_MOVE
            if row.status is AdjustmentStatus.APPLIED
        )

    def skip_sick(  # noqa: PLR0913 - as the database store
        self,
        disruption_id: int,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> int | None:
        entry = self._open(disruption_id)
        self.write(plan_id, writes)
        return self._log(
            entry, plan_id, writes, ends=replace(entry, ends_on=today), reason=reason, at=at
        )

    def end_sick(  # noqa: PLR0913 - as the database store
        self,
        disruption_id: int,
        plan_id: int | None,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> SavedDisruption:
        entry = self._open(disruption_id)
        if plan_id is not None:
            self.write(plan_id, writes)
        ended = self.save_row(replace(entry, ends_on=today), at)
        if plan_id is None:
            return SavedDisruption(ended, None, None)
        eased = replace(ended, ends_on=eased_until(ended))
        return SavedDisruption(
            ended, self._log(ended, plan_id, writes, ends=eased, reason=reason, at=at), None
        )

    def _open(self, disruption_id: int) -> Disruption:
        entry = self.rows.get(disruption_id)
        if entry is None or entry.mode is not DisruptionMode.SICK or entry.ends_on is not None:
            raise PlanChangedError
        return entry

    def _log(  # noqa: PLR0913 - the rule row, as the database writes it
        self,
        entry: Disruption,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        *,
        ends: Disruption,
        reason: str,
        at: datetime,
    ) -> int | None:
        """End each waiting proposal with a day in `ends`, and add the rule row."""
        log = self._adjustments
        for row in log.waiting():
            days = {s.on for c in row.changes for s in (c.before, c.after) if s}
            if row.plan_id == plan_id and any(inside(ends, on) for on in days):
                log.rows[row.id] = replace(
                    row, status=AdjustmentStatus.FAILED, reason=WAITING_ENDED
                )
        if not writes:
            return None
        content = tuple(AdjustedSession(_content(c.before), _content(c.after)) for c in writes)
        applied = AdjustmentStatus.APPLIED
        return log.add(
            entry, plan_id, at=at, status=applied, reason=reason, changes=content, key=None
        )


class FakeNiggleStore:
    """Keep the niggles in a dict, as the database does: every check first, then the row, the
    sessions of `plans` and the log of `adjustments`."""

    def __init__(self, plans: FakePlanStore, adjustments: FakeAdjustmentStore) -> None:
        self._sessions = FakeDisruptionStore(plans, adjustments)
        self._adjustments = adjustments
        self.rows: dict[int, Niggle] = {}

    def niggles(self) -> tuple[Niggle, ...]:
        rows = self.rows.values()
        return tuple(sorted(rows, key=lambda n: (n.starts_on, n.id or 0), reverse=True))

    def open(self) -> tuple[Niggle, ...]:
        return tuple(n for n in self.niggles() if n.resolved_on is None)

    def get(self, niggle_id: int) -> Niggle | None:
        return self.rows.get(niggle_id)

    def save(
        self,
        niggle: Niggle,
        plan_id: int | None = None,
        writes: Sequence[AdjustedSession] = (),
        reason: str = "",
        *,
        at: datetime,
    ) -> SavedNiggle:
        if niggle.id is not None:
            saved = replace(self._open(niggle.id), severity=niggle.severity)
        elif (problem := open_clash(niggle, list(self.rows.values()))) is not None:
            raise InvalidNiggleError(problem)
        else:
            saved = replace(niggle, id=max(self.rows, default=0) + 1, resolved_on=None)
        if plan_id is not None:
            self._sessions.write(plan_id, writes)
        self.rows[saved.id or 0] = saved
        if plan_id is None:
            return SavedNiggle(saved, None)
        log = self._adjustments
        days = {s.on for c in writes for s in (c.before, c.after) if s}
        for row in log.waiting():
            held = {s.on for c in row.changes for s in (c.before, c.after) if s}
            if row.plan_id == plan_id and held & days:
                log.rows[row.id] = replace(row, status=AdjustmentStatus.FAILED, reason=NIGGLE_ENDED)
        if not writes:
            return SavedNiggle(saved, None)
        content = tuple(AdjustedSession(_content(c.before), _content(c.after)) for c in writes)
        first = min(days)
        rule_id = log.add(
            Disruption(first, first),
            plan_id,
            at=at,
            status=AdjustmentStatus.APPLIED,
            reason=reason,
            changes=content,
            key=None,
            niggle_id=saved.id,
        )
        return SavedNiggle(saved, rule_id)

    def resolve(self, niggle_id: int, on: date, at: datetime) -> Niggle:
        del at
        resolved = replace(self._open(niggle_id), resolved_on=on)
        self.rows[niggle_id] = resolved
        return resolved

    def _open(self, niggle_id: int) -> Niggle:
        stored = self.rows.get(niggle_id)
        if stored is None:
            raise NiggleNotFoundError
        if stored.resolved_on is not None:
            raise InvalidNiggleError(RESOLVED)
        return stored


def _rule_write[S: RunSession | LiftingSession](old: S, change: AdjustedSession | None) -> S:
    """Like the database's `_write_ruled`: the session just linked must be the rule change's
    before, with its state, else `PlanChangedError`."""
    if change is None or change.before is None or not isinstance(change.after, type(old)):
        return old
    before = replace(change.before, state=change.after.state, manual_link=False)
    if replace(old, manual_link=False) != before:
        raise PlanChangedError
    return change.after


class FakeNiggles:
    """The niggles in `rows`, open and resolved, for `HardInputs`."""

    def __init__(self, *rows: Niggle) -> None:
        self.rows = list(rows)

    def open(self) -> tuple[Niggle, ...]:
        return tuple(n for n in self.rows if n.resolved_on is None)


class FakeDisruptions:
    """Give the disruptions in `rows`, for a manager that only reads them."""

    def __init__(self, *rows: Disruption) -> None:
        self.rows = list(rows)

    def disruptions(self) -> tuple[Disruption, ...]:
        return tuple(self.rows)


class FakeStaleAdjustmentStore(FakeAdjustmentStore):
    """`approve` finds the plan changed, as when a session changes after the manager's check and
    before the store's transaction."""

    def approve(self, adjustment_id: int) -> None:
        del adjustment_id
        raise PlanChangedError


class FakeWeeklyReviewStore(FakeAdjustmentStore):
    """The adjustment log of the weekly review, with the same checks as the database, and its
    next week proposals by the id of their row."""

    def __init__(self, plans: FakePlanStore) -> None:
        super().__init__(plans)
        self.weeks: dict[int, NextWeek] = {}

    def open(  # noqa: PLR0913 - as the database store
        self,
        kind: TriggerKind,
        key: str,
        plan_id: int,
        at: datetime,
        *,
        on: date | None = None,
        facts: TriggerFacts | None = None,
    ) -> int | None:
        if key in self._keys.values():
            return None
        adjustment_id = len(self.rows) + 1
        running = AdjustmentStatus.RUNNING
        self.rows[adjustment_id] = Adjustment(
            adjustment_id, at, plan_id, kind, on, None, None, running, "", 0, (), (), facts
        )
        self._keys[adjustment_id] = key
        return adjustment_id

    def extend(  # noqa: PLR0913 - as the database store
        self,
        adjustment_id: int,
        plan_id: int,
        detail_through_before: int | None,
        detail_through: int,
        *,
        added: Proposal,
        reason: str,
        first_week: int | None = None,
        at: datetime | None = None,
        rules: Sequence[WeekRules] = (),
    ) -> None:
        plan = self._plans.get(plan_id)
        row = self.rows.get(adjustment_id)
        if (
            plan is None
            or plan.state is not PlanState.ACTIVE
            or plan.kind is not PlanKind.EVENT
            or (plan.detail_through or DETAIL_WEEKS) != (detail_through_before or DETAIL_WEEKS)
            or row is None
            or row.status not in _REVIEWING
        ):
            raise PlanChangedError
        first = max(first_week or 0, (plan.detail_through or DETAIL_WEEKS) + 1)
        entering = range(first, detail_through + 1)

        def entered(s: RunSession | LiftingSession) -> bool:
            return week_of(plan.starts_on, s.on) in entering

        held = [s for s in plan.sessions if s.run_type is not RunType.RACE] + list(plan.lifts)
        if (
            any(map(entered, held))
            or any(s.run_type is RunType.RACE for s in added.sessions)
            or not all(map(entered, (*added.sessions, *added.lifts)))
        ):
            raise PlanChangedError
        self._approve_next_week(adjustment_id)
        ids = count(max((s.id or 0 for s in (*plan.sessions, *plan.lifts)), default=0) + 1)
        runs = tuple(replace(s, id=next(ids)) for s in added.sessions)
        lifts = tuple(replace(s, id=next(ids)) for s in added.lifts)
        self._plans.plans[self._plans.plans.index(plan)] = replace(
            plan,
            sessions=tuple(sorted((*plan.sessions, *runs), key=lambda s: s.on)),
            lifts=tuple(sorted((*plan.lifts, *lifts), key=lambda s: s.on)),
            detail_through=detail_through,
        )
        changes = tuple(AdjustedSession(None, _content(s)) for s in (*added.sessions, *added.lifts))
        self.rows[adjustment_id] = replace(
            row,
            status=AdjustmentStatus.APPLIED,
            kind=AdjustmentKind.MINOR,
            reason=reason,
            changes=changes,
        )
        self._log_rules(plan_id, (*runs, *lifts), rules, at or row.at)

    def roll(  # noqa: PLR0913 - as the database store
        self,
        adjustment_id: int,
        plan_id: int,
        by: int,
        *,
        added: Proposal,
        baseline_m: float,
        reason: str,
        at: datetime,
        rules: Sequence[WeekRules] = (),
    ) -> Plan:
        """Like the database, apart from a running build, which this store cannot see. The kept
        weeks come from the plan as it is at the call."""
        plan = self._plans.get(plan_id)
        row = self.rows.get(adjustment_id)
        starts_on = None if plan is None else plan.starts_on + timedelta(weeks=by)
        numbers = {w.number for w in added.weeks}
        if (
            plan is None
            or starts_on is None
            or plan.state is not PlanState.ACTIVE
            or plan.kind is not PlanKind.MAINTENANCE
            or self._plans.pending() is not None
            or row is None
            or row.status not in _REVIEWING
            or any(week_of(starts_on, s.on) not in numbers for s in (*added.sessions, *added.lifts))
        ):
            raise PlanChangedError
        self._approve_next_week(adjustment_id)
        kept = shifted(plan, by)
        old = [s.id or 0 for p in self._plans.plans for s in (*p.sessions, *p.lifts)]
        ids = count(max(old, default=0) + 1)
        new = Plan(
            max(p.id for p in self._plans.plans) + 1,
            PlanKind.MAINTENANCE,
            PlanState.ACTIVE,
            None,
            starts_on,
            baseline_m,
            (*kept.weeks, *added.weeks),
            tuple(replace(s, id=next(ids)) for s in (*kept.sessions, *added.sessions)),
            at,
            at,
            tuple(replace(s, id=next(ids)) for s in (*kept.lifts, *added.lifts)),
            weekly_target_m=plan.weekly_target_m,
            rolled_from_id=plan.id,
        )
        self._plans.plans[self._plans.plans.index(plan)] = replace(plan, state=PlanState.REPLACED)
        self._plans.plans.append(new)
        changes = tuple(AdjustedSession(None, _content(s)) for s in (*added.sessions, *added.lifts))
        self.rows[adjustment_id] = replace(
            row,
            status=AdjustmentStatus.APPLIED,
            kind=AdjustmentKind.MINOR,
            reason=reason,
            changes=changes,
        )
        self._log_rules(new.id, (*new.sessions, *new.lifts), rules, at)
        return new

    def _log_rules(
        self,
        plan_id: int,
        sessions: Sequence[RunSession | LiftingSession],
        rules: Sequence[WeekRules],
        at: datetime,
    ) -> None:
        """Log the rule changes of each disruption with the ids of the added sessions."""
        ids = {(type(s), s.on): s.id for s in sessions}
        for one in rules:
            changes = tuple(
                AdjustedSession(
                    replace(c.before, id=ids[type(c.after), c.after.on]),
                    replace(c.after, id=ids[type(c.after), c.after.on]),
                )
                for c in one.changes
                if c.before is not None and c.after is not None
            )
            self.add(
                one.disruption,
                plan_id,
                at=at,
                status=AdjustmentStatus.APPLIED,
                reason=one.reason,
                changes=changes,
                key=None,
            )

    def stage(self, next_week: NextWeek) -> None:
        row = self.rows.get(next_week.adjustment_id)
        if row is None or row.status is not AdjustmentStatus.RUNNING:
            raise PlanChangedError
        added = next_week.change.added
        self.rows[row.id] = replace(
            row,
            status=AdjustmentStatus.PROPOSED,
            kind=AdjustmentKind.MINOR,
            reason=next_week.reason,
            changes=tuple(
                AdjustedSession(None, _content(s)) for s in (*added.sessions, *added.lifts)
            ),
        )
        self.weeks[row.id] = replace(next_week, status=NextWeekStatus.WAITING)

    def next_weeks(self) -> tuple[NextWeek, ...]:
        return tuple(self.weeks[key] for key in sorted(self.weeks, reverse=True))

    def approved_step(self, result: Result) -> float:
        return sum(
            week.step
            for week in self.weeks.values()
            if week.status is NextWeekStatus.APPROVED and week.result == result
        )

    def approve_step(self, adjustment_id: int, at: datetime) -> None:
        del at
        row = self.rows.get(adjustment_id)
        if row is None or row.status is not AdjustmentStatus.PROPOSED:
            raise PlanChangedError
        self._approve_next_week(adjustment_id)
        self.rows[adjustment_id] = replace(row, status=AdjustmentStatus.APPLIED)

    def end_next_week(
        self, adjustment_id: int, status: NextWeekStatus, reason: str, at: datetime
    ) -> bool:
        del at
        week = self.weeks.get(adjustment_id)
        row = self.rows.get(adjustment_id)
        if (
            week is None
            or row is None
            or week.status is not NextWeekStatus.WAITING
            or row.status is not AdjustmentStatus.PROPOSED
        ):
            return False
        self.weeks[adjustment_id] = replace(week, status=status, reason=reason)
        declined = status is NextWeekStatus.DECLINED
        ended = AdjustmentStatus.REJECTED if declined else AdjustmentStatus.FAILED
        self.rows[adjustment_id] = replace(row, status=ended, reason=reason)
        return True

    def _approve_next_week(self, adjustment_id: int) -> None:
        week = self.weeks.get(adjustment_id)
        if week is None:
            return
        if week.status is not NextWeekStatus.WAITING:
            raise PlanChangedError
        self.weeks[adjustment_id] = replace(week, status=NextWeekStatus.APPROVED)


_REVIEWING = (AdjustmentStatus.RUNNING, AdjustmentStatus.PROPOSED)


class FakeStaleWeeklyReviewStore(FakeWeeklyReviewStore):
    """`taken` gives no key, as when another review stores its row between `taken` and `open`."""

    def taken(self, keys: Collection[str]) -> frozenset[str]:
        del keys
        return frozenset()


class FakeRacingAdjustmentStore(FakeAdjustmentStore):
    """`taken` and `start` disagree, as when another run takes a cause between them. With
    `taken_first`, `taken` gives every key and `start` still starts. Otherwise `taken` gives
    none and `start` gives None."""

    def __init__(self, plans: FakePlanStore, *, taken_first: bool) -> None:
        super().__init__(plans)
        self.taken_first = taken_first

    def taken(self, keys: Collection[str]) -> frozenset[str]:
        return frozenset(keys) if self.taken_first else frozenset()

    def start(self, trigger: Trigger, plan_id: int, at: datetime) -> int | None:
        return super().start(trigger, plan_id, at) if self.taken_first else None


def _undone_sessions(plan: Plan, undo: Undo, today: date) -> dict[int, RunSession | LiftingSession]:
    """Each session of the undo by its id, with its after. Like the database, raise
    `PlanChangedError` when a session is not as the undo found it, or is on a past day or would
    go back to one where it was not missed."""
    back: dict[int, RunSession | LiftingSession] = {}
    for change in undo.changes:
        before, after = change.before, change.after
        now = next((s for s in (*plan.sessions, *plan.lifts) if before and s.id == before.id), None)
        if (
            now is None
            or before is None
            or after is None
            or before.on < today
            or (after.on < today and after.state is not SessionState.MISSED)
            or now.activity is not None
            or (isinstance(now, LiftingSession) and now.mark is not None)
            or now.state not in {SessionState.PLANNED, SessionState.MISSED}
            or _content(now) != before
        ):
            raise PlanChangedError
        back[now.id or 0] = after
    return back


def _content[S: RunSession | LiftingSession](s: S | None) -> S | None:
    """The content of a session as the log keeps it, with its id and state: no link or hand
    mark."""
    if s is None:
        return None
    s = replace(s, activity=None, manual_link=False)
    return replace(s, mark=None) if isinstance(s, LiftingSession) else s


def _mobility_state(old: MobilitySession, new: Sequence[MobilitySession]) -> MobilitySession:
    """The new state of the mobility session, as `save_links` stores it: a marked one stays
    completed, and only a marked one becomes completed."""
    s = next((m for m in new if m.id is not None and m.id == old.id), None)
    if s is None or (old.mark is None) is (s.state is SessionState.COMPLETED):
        return old
    return replace(old, state=s.state)


class FakeReplacedMeanwhilePlanStore(FakePlanStore):
    """`active` gives the first plan as active, though it is not: an approve replaced it after
    the read, so a save finds it replaced."""

    def active(self) -> Plan | None:
        return next((replace(p, state=PlanState.ACTIVE) for p in self.plans), None)


class StubLoginProbe:
    """Give the login, or raise the error."""

    def __init__(self, answer: ClaudeLogin | Exception) -> None:
        self._answer = answer

    def status(self) -> ClaudeLogin:
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


class FakeHevyClient:
    """Hevy in memory, on one page each. It records each call as (method, args), raises the error
    in `fail` by method name, and gives routine ids r1, r2, …"""

    def __init__(self, user: HevyUser | None = None) -> None:
        self.user_of = user or HevyUser("u1", is_pro=True)
        self.known_templates: list[HevyTemplate] = []
        self.known_folders: list[HevyFolder] = []
        self.known_routines: list[HevyRoutine] = []
        self.routines_per_page = 0
        """0 lists every routine on one page."""
        self.known_events: list[HevyWorkout | DeletedWorkout] = []
        self.events_per_page = 0
        """0 lists every workout event on one page."""
        self.fail: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self._ids = count(1)
        self._routine_ids = count(1)

    def _call(self, method: str, *args: object) -> None:
        self.calls.append((method, args))
        if method in self.fail:
            raise self.fail[method]

    def user(self, api_key: str) -> HevyUser:
        self._call("user", api_key)
        return self.user_of

    def templates(self, api_key: str, page: int) -> tuple[list[HevyTemplate], int]:
        self._call("templates", api_key, page)
        return list(self.known_templates), 1

    def create_template(self, api_key: str, template: CustomTemplate) -> str:
        self._call("create_template", api_key, template)
        created = HevyTemplate(f"t{next(self._ids)}", template.title, custom=True)
        self.known_templates.append(created)
        return created.id

    def folders(self, api_key: str, page: int) -> tuple[list[HevyFolder], int]:
        self._call("folders", api_key, page)
        return list(self.known_folders), 1

    def create_folder(self, api_key: str, title: str) -> int:
        self._call("create_folder", api_key, title)
        created = HevyFolder(next(self._ids), title)
        self.known_folders.append(created)
        return created.id

    def routines(self, api_key: str, page: int) -> tuple[list[HevyRoutine], int]:
        self._call("routines", api_key, page)
        size = self.routines_per_page or max(len(self.known_routines), 1)
        pages = max(-(-len(self.known_routines) // size), 1)
        return self.known_routines[(page - 1) * size : page * size], pages

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str:
        self._call("create_routine", api_key, draft)
        created = HevyRoutine(f"r{next(self._routine_ids)}", draft.title, draft.folder_id)
        self.known_routines.append(created)
        return created.id

    def update_routine(self, api_key: str, routine_id: str, draft: RoutineDraft) -> None:
        self._call("update_routine", api_key, routine_id, draft)
        self.known_routines = [
            HevyRoutine(r.id, draft.title, draft.folder_id) if r.id == routine_id else r
            for r in self.known_routines
        ]

    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[HevyWorkout | DeletedWorkout], int]:
        self._call("workout_events", api_key, since, page)
        known = [e for e in self.known_events if (at := event_at(e)) is None or at >= since]
        size = self.events_per_page or max(len(known), 1)
        pages = max(-(-len(known) // size), 1)
        return known[(page - 1) * size : page * size], pages


class FakeHevyWorkouts:
    """The Hevy workouts, the slot of each routine and the unplanned workouts, as given."""

    def __init__(self, *workouts: HevyWorkout) -> None:
        self.known = list(workouts)
        self.slots: dict[str, RoutineSlot] = {}
        self.unplanned: Collection[str] = set()
        self.known_templates: dict[ExerciseKey, HevyTemplate] = {}
        self.reads = 0

    def workouts(self, since: date) -> list[HevyWorkout]:
        self.reads += 1
        return [w for w in self.known if w.started_at.date() >= since]

    def routine_slots(self) -> dict[str, RoutineSlot]:
        return dict(self.slots)

    def unplanned_workouts(self) -> frozenset[str]:
        return frozenset(self.unplanned)

    def templates(self) -> dict[ExerciseKey, HevyTemplate]:
        return dict(self.known_templates)


class FakeStoredActivities:
    """The activities of a `FakePlanStore`, listed as the activity store lists them. So a late
    upload reaches both the list and the event result."""

    def __init__(self, plans: FakePlanStore) -> None:
        self._plans = plans

    def list(self, since: date | None = None) -> list[Activity]:
        return [
            activity
            for activity in self._plans.activities.values()
            if since is None or activity.started_at_local.date() >= since
        ]


class FakeResultLog(FakeResultStore):
    """A result store that also keeps each result that it was asked to save."""

    def __init__(self, *results: Result) -> None:
        super().__init__(*results)
        self.saved: list[Result] = []

    def save(self, result: Result, logged_at: datetime) -> None:
        self.saved.append(result)
        super().save(result, logged_at)


class FakeHealthSignalSource:
    """Return the given values in one raw response, or raise the given error."""

    def __init__(
        self, values: tuple[HealthValue, ...] = (), error: Exception | None = None
    ) -> None:
        self.values = values
        self.error = error
        self.windows: list[tuple[date, date]] = []
        self.unread: tuple[tuple[HealthSignal, str], ...] = ()

    def fetch(self, api_key: str, start: date, end: date) -> HealthFetch:
        self.windows.append((start, end))
        if self.error is not None:
            raise self.error
        del api_key
        response = GarminResponse("/health", FakeClock.START, "{}")
        return HealthFetch((response,), self.values, self.unread)


class FakeHealthValues:
    """Give the stored health values and the history of the reads. `reads` counts the calls of
    `values`, and `values` raises `error` when it is set."""

    def __init__(self, *values: HealthValue, history: HealthSyncHistory | None = None) -> None:
        self.rows = list(values)
        self.last = history or HealthSyncHistory()
        self.reads = 0
        self.error: Exception | None = None

    def values(self, start: date, end: date) -> list[HealthValue]:
        self.reads += 1
        if self.error is not None:
            raise self.error
        return [value for value in self.rows if start <= value.day <= end]

    def history(self) -> HealthSyncHistory:
        return self.last


class FakeFailingWaitStore(FakeAdjustmentStore):
    """An adjustment store whose `wait` fails, as a database that goes down."""

    def wait(
        self,
        adjustment_id: int,
        changes: Sequence[AdjustedSession],
        weeks: Sequence[WeekChange],
        rules: Collection[MajorRule],
        reason: str,
    ) -> None:
        del adjustment_id, changes, weeks, rules, reason
        raise DatabaseUnavailableError


class UnavailableResponseLog:
    """A response log whose database is down."""

    def add_responses(self, responses: Sequence[GarminResponse]) -> None:
        del responses
        raise DatabaseUnavailableError
