from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app import guardrail_limits, lifting
from run_app.api.settings import (
    WeeklyTemplateBody,
    settings_manager,
    template_body,
    weekly_template,
)
from run_app.errors import (
    BuildInProgressError,
    DatabaseUnavailableError,
    GuardrailsFailedError,
    InvalidEventError,
    InvalidTargetError,
    InvalidWeeklyTemplateError,
    MissingPlanInputError,
    PlanNotFoundError,
    PlanNotPendingError,
    PlanPendingError,
)
from run_app.managers.plans import MAX_EVENT_NAME, PlanManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Activity,
    BuildReason,
    BuildState,
    EquipmentProfile,
    Event,
    ExerciseGroup,
    ExerciseKey,
    FitnessSource,
    Guardrail,
    LiftExercise,
    LiftingSession,
    PaceZoneName,
    Phase,
    Plan,
    PlanBuild,
    PlanChange,
    PlanKind,
    Plans,
    PlanState,
    PlanType,
    RebuildOutcome,
    RunSession,
    RunType,
    SessionState,
    StepKind,
    TuneUpRace,
)
from run_app.plan import window_end
from run_app.plan_types import PLAN_TYPES, plan_limits
from run_app.steps import step_zone

router = APIRouter()


class EventBody(BaseModel):
    """A goal event: its name, distance, date and goal time. The server checks the limits."""

    name: str
    distance_m: float
    run_on: date
    goal_s: float


class NewEventBody(EventBody):
    """A goal event for a new plan, and the plan type that the plan follows, if one."""

    plan_type: PlanType | None = None


class PlanChangeBody(BaseModel):
    """A new plan type for the active event plan, and the runner's long run limits for every
    plan, a share as a fraction and a distance in meters. Each field is required: null clears
    it."""

    plan_type: PlanType | None
    long_run_share_max: float | None
    long_run_max_m: float | None


class PlanTypeBody(BaseModel):
    """A published plan for the event's distance, and the longest long run that the runner's
    plan can reach with it. Distances are in meters, and shares are fractions."""

    plan_type: PlanType
    name: str
    weeks: int
    min_weeks: int
    long_run_max_m: float
    peak_long_runs: int
    long_run_share_max: float
    taper_weeks: int
    hard_sessions: int
    start_m: float
    peak_m: float
    source: str
    reachable_long_run_m: float


class PlanTypesBody(BaseModel):
    """The plan types for an event, with the weeks of a plan from next Monday and the runner's
    baseline weekly volume in meters."""

    weeks: int
    baseline_weekly_m: float
    plan_types: list[PlanTypeBody]


MAX_TUNE_UPS = 20
"""The most tune-up races in one request."""


class TuneUpBody(BaseModel):
    """A tune-up race: its name, distance and date. The server checks the limits."""

    name: str = Field(max_length=MAX_EVENT_NAME)
    distance_m: float
    run_on: date


class PlanEventBody(EventBody):
    """The goal event of a plan or a build, with its tune-up races in date order."""

    tune_ups: list[TuneUpBody]


class TuneUpsUpdate(BaseModel):
    """The full list of tune-up races of the active event plan."""

    tune_ups: list[TuneUpBody] = Field(max_length=MAX_TUNE_UPS)


class FailureBody(BaseModel):
    guardrail: Guardrail
    detail: str
    week: int | None


class BuildTryBody(BaseModel):
    """A failed try of a build and the rules that its proposal broke."""

    number: int
    failures: list[FailureBody]


class PlanBuildBody(BaseModel):
    """A plan build. `tries` lists the failed tries; a ready build has the pending plan's id.

    An event build has an event; a maintenance build has a weekly volume target, in meters.
    """

    id: int
    kind: PlanKind
    event: PlanEventBody | None
    weekly_target_m: float | None
    state: BuildState
    tries: list[BuildTryBody]
    error: str | None
    plan_id: int | None
    started_at: datetime
    finished_at: datetime | None
    reason: BuildReason | None
    replan_from: date | None
    plan_type: PlanType | None


class SkeletonWeekBody(BaseModel):
    number: int
    starts_on: date
    phase: Phase
    volume_m: float
    long_run_m: float
    lift_sets: int
    """The lifting load: the sets of the lifting sessions of the week."""


class SessionActivityBody(BaseModel):
    """The activity linked to a session. A strength activity has no distance."""

    garmin_id: int
    name: str
    distance_m: float | None
    duration_s: float


class RunStepBody(BaseModel):
    """One step of a hard session. A work step runs `reps` times, with `recovery_m` of easy
    running between the reps. Code sets the pace zone."""

    kind: StepKind
    distance_m: float
    reps: int
    recovery_m: float
    pace_zone: PaceZoneName


class OriginalRunBody(BaseModel):
    """A run as it was before a disruption changed it."""

    run_type: RunType
    distance_m: float
    pace_zone: PaceZoneName
    description: str
    steps: list[RunStepBody]


class RunSessionBody(BaseModel):
    """A run session. The paces of its zone come from `GET /api/pace-zones`."""

    id: int | None
    on: date
    run_type: RunType
    distance_m: float
    pace_zone: PaceZoneName
    description: str
    state: SessionState
    activity: SessionActivityBody | None
    """The activity linked to the session. None: no link."""
    steps: list[RunStepBody]
    """The steps of a hard session, in order; none for any other run."""
    original: OriginalRunBody | None = None
    """The run from before a disruption made it short and easy. None: no disruption changed it,
    or the log does not know."""
    carried_from: date | None = None
    """The day of the original run, for a run carried over from a disruption."""


class LiftExerciseBody(BaseModel):
    """One exercise of a lifting session. The repetitions of a timed exercise are seconds.

    The load is in kilograms per dumbbell, kettlebell or bar; 0 is body weight.
    """

    exercise: ExerciseKey
    name: str
    group: ExerciseGroup
    timed: bool
    sets: int
    reps: int
    load_kg: float
    rest_s: int
    """The rest timer between sets, in seconds."""


class LiftingSessionBody(BaseModel):
    """A lifting session with its exercises in order. Code decides its minutes, its groups and
    whether it is heavy legs."""

    id: int | None
    on: date
    description: str
    minutes: float
    groups: list[ExerciseGroup]
    heavy_legs: bool
    state: SessionState
    profile: EquipmentProfile
    marked_at: datetime | None
    """When the runner marked the session completed by hand. None: no hand mark."""
    marked_min: int | None
    """The duration of the hand mark."""
    exercises: list[LiftExerciseBody]
    activity: SessionActivityBody | None
    """The activity linked to the session. None: no link."""
    hevy_workout_id: str | None
    """The Hevy workout linked to the session, by its Hevy id. None: no link."""


class MobilitySessionBody(BaseModel):
    """A mobility session of a recovery block: a duration and no distance. A hand mark completes
    it."""

    id: int | None
    on: date
    minutes: int
    description: str
    state: SessionState
    marked_at: datetime | None
    """When the runner marked the session completed by hand. None: no hand mark."""


class PlanBody(BaseModel):
    """An event plan has an event. A maintenance plan has a weekly volume target in meters, and
    4 weeks with full sessions. A recovery block has no event: `GET /api/event-result` gives
    it. Only a recovery block has mobility sessions."""

    id: int
    kind: PlanKind
    state: PlanState
    event: PlanEventBody | None
    weekly_target_m: float | None
    starts_on: date
    baseline_weekly_m: float
    weeks: list[SkeletonWeekBody]
    sessions: list[RunSessionBody]
    lifts: list[LiftingSessionBody]
    created_at: datetime
    approved_at: datetime | None
    mobility: list[MobilitySessionBody]
    detail_through: int
    """The last week with full sessions: of its stored detail window, or every week of a recovery
    block."""
    plan_type: PlanType | None = None
    plan_type_name: str | None = None
    """The name of the plan type, for example "Hal Higdon Intermediate 1"."""


class PlansBody(BaseModel):
    """The active plan, and the new plan that waits for approval."""

    active: PlanBody | None
    pending: PlanBody | None


class TaperWeeksBody(BaseModel):
    """The taper weeks of an event up to `max_distance_m`, the event week included."""

    max_distance_m: float
    weeks: int


class GuardrailLimitsBody(BaseModel):
    """The values of the guardrails. Shares are fractions: 0.1 is 10%."""

    weekly_increase_max: float
    start_volume_min: float
    """Week 1 of an event plan is at least this share of the baseline weekly volume."""
    long_run_share_max: float
    """The runner's long run share, or the default."""
    long_run_max_m: float | None
    """The runner's longest long run in meters, or null for none."""
    max_hard_days_in_a_row: int
    tune_up_easy_days: int
    """No hard session falls on this many days before a tune-up race."""
    taper_weeks: list[TaperWeeksBody]
    taper_week_max: float
    reduced_run_max_min: int
    heavy_leg_sets: int
    lifting_drop_max: float
    minutes_per_set: float
    weekly_target_match: float
    light_quality_share_max: float
    maintenance_lifts: int
    disruption_max_days: int
    disruption_max_ahead_days: int
    disruption_reason_max: int
    disruption_proposal_min_days: int
    """Claude proposes the weeks near a disruption of this many days or more."""
    disruption_nearby_weeks: int
    sick_ramp_days: int
    sick_ramp_share: float
    """After sick, the runs of the ramp days add up to at most this share of the week before."""
    niggle_hard_severity: int
    """From this severity, a niggle removes every hard session and caps every run."""
    niggle_long_run_max_min: int
    niggle_severe_run_max_min: int


class TargetBody(BaseModel):
    """The weekly volume target of a maintenance plan, in meters. Null before the first one."""

    weekly_target_m: float | None


class TargetUpdate(BaseModel):
    """A new weekly volume target in meters. The server checks the limits."""

    weekly_target_m: float


class TargetChangeBody(BaseModel):
    """The saved target, and whether a rebuild of the weeks that have not started began."""

    weekly_target_m: float
    rebuild: RebuildOutcome
    build: PlanBuildBody | None


class TemplateChangeBody(BaseModel):
    """The saved weekly template, and whether a replan of the active plan from today began."""

    template: WeeklyTemplateBody
    rebuild: RebuildOutcome
    build: PlanBuildBody | None


class FitnessBody(BaseModel):
    """Current fitness: the weekly volume and longest run in meters, from the last 4 full weeks
    of runs or from the baseline, and the threshold pace of the pace zones in seconds per km."""

    weekly_distance_m: float
    longest_run_m: float
    threshold_s_per_km: float
    source: FitnessSource


def plan_manager(request: Request) -> PlanManager:
    manager = request.app.state.plan_manager
    if not isinstance(manager, PlanManager):
        msg = "PlanManager is not configured"
        raise TypeError(msg)
    return manager


PlanManagerDep = Annotated[PlanManager, Depends(plan_manager)]


def _event_body(event: Event) -> PlanEventBody:
    return PlanEventBody(
        name=event.name,
        distance_m=event.distance_m,
        run_on=event.run_on,
        goal_s=event.goal_s,
        tune_ups=[
            TuneUpBody(name=r.name, distance_m=r.distance_m, run_on=r.run_on)
            for r in event.tune_ups
        ],
    )


def _lift_exercise_body(e: LiftExercise) -> LiftExerciseBody:
    exercise = lifting.exercise(e.exercise)
    return LiftExerciseBody(
        exercise=e.exercise,
        name=exercise.name,
        group=exercise.group,
        timed=exercise.timed,
        sets=e.sets,
        reps=e.reps,
        load_kg=e.load_kg,
        rest_s=e.rest_s,
    )


def _activity_body(activity: Activity | None) -> SessionActivityBody | None:
    if activity is None:
        return None
    return SessionActivityBody(
        garmin_id=activity.garmin_id,
        name=activity.name,
        distance_m=activity.distance_m,
        duration_s=activity.duration_s,
    )


def _lift_body(lift: LiftingSession) -> LiftingSessionBody:
    return LiftingSessionBody(
        id=lift.id,
        on=lift.on,
        description=lift.description,
        minutes=lifting.minutes(lift),
        groups=list(lifting.groups(lift)),
        heavy_legs=lifting.heavy_legs(lift),
        state=lift.state,
        profile=lift.profile,
        marked_at=None if lift.mark is None else lift.mark.at,
        marked_min=None if lift.mark is None else lift.mark.minutes,
        exercises=[_lift_exercise_body(e) for e in lift.exercises],
        activity=_activity_body(lift.activity),
        hevy_workout_id=lift.hevy_workout_id,
    )


def _steps_body(run: RunSession) -> list[RunStepBody]:
    return [
        RunStepBody(
            kind=t.kind,
            distance_m=t.distance_m,
            reps=t.reps,
            recovery_m=t.recovery_m,
            pace_zone=step_zone(t, run),
        )
        for t in run.steps
    ]


def original_body(run: RunSession) -> OriginalRunBody:
    return OriginalRunBody(
        run_type=run.run_type,
        distance_m=run.distance_m,
        pace_zone=run.pace_zone,
        description=run.description,
        steps=_steps_body(run),
    )


def _run_body(run: RunSession, original: RunSession | None) -> RunSessionBody:
    return RunSessionBody(
        id=run.id,
        on=run.on,
        run_type=run.run_type,
        distance_m=run.distance_m,
        pace_zone=run.pace_zone,
        description=run.description,
        state=run.state,
        activity=_activity_body(run.activity),
        steps=_steps_body(run),
        original=None if original is None else original_body(original),
        carried_from=run.carried_from,
    )


def _plan_body(plan: Plan | None, originals: Mapping[int, RunSession]) -> PlanBody | None:
    if plan is None:
        return None
    return PlanBody(
        id=plan.id,
        kind=plan.kind,
        state=plan.state,
        event=None if plan.event is None else _event_body(plan.event),
        weekly_target_m=plan.weekly_target_m,
        plan_type=plan.plan_type,
        plan_type_name=None if plan.plan_type is None else PLAN_TYPES[plan.plan_type].name,
        starts_on=plan.starts_on,
        baseline_weekly_m=plan.baseline_weekly_m,
        weeks=[
            SkeletonWeekBody(
                number=w.number,
                starts_on=w.starts_on,
                phase=w.phase,
                volume_m=w.volume_m,
                long_run_m=w.long_run_m,
                lift_sets=w.lift_sets,
            )
            for w in plan.weeks
        ],
        sessions=[_run_body(s, originals.get(s.id or 0)) for s in plan.sessions],
        lifts=[_lift_body(lift) for lift in plan.lifts],
        created_at=plan.created_at,
        approved_at=plan.approved_at,
        mobility=[
            MobilitySessionBody(
                id=m.id,
                on=m.on,
                minutes=m.minutes,
                description=m.description,
                state=m.state,
                marked_at=None if m.mark is None else m.mark.at,
            )
            for m in plan.mobility
        ],
        detail_through=len(plan.weeks)
        if plan.kind is PlanKind.RECOVERY
        else window_end(plan.event, plan.detail_through),
    )


def plans_body(plans: Plans) -> PlansBody:
    return PlansBody(
        active=_plan_body(plans.active, plans.originals), pending=_plan_body(plans.pending, {})
    )


def _build_body(build: PlanBuild) -> PlanBuildBody:
    return PlanBuildBody(
        id=build.id,
        kind=build.kind,
        event=None if build.event is None else _event_body(build.event),
        weekly_target_m=build.weekly_target_m,
        state=build.state,
        tries=[
            BuildTryBody(
                number=t.number,
                failures=[
                    FailureBody(guardrail=f.guardrail, detail=f.detail, week=f.week)
                    for f in t.failures
                ],
            )
            for t in build.tries
        ],
        error=build.error,
        plan_id=build.plan_id,
        started_at=build.started_at,
        finished_at=build.finished_at,
        reason=build.reason,
        replan_from=build.replan_from,
        plan_type=build.plan_type,
    )


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except (InvalidEventError, InvalidTargetError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except (MissingPlanInputError, GuardrailsFailedError) as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except PlanNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No plan has this id."
        ) from error
    except PlanNotPendingError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This plan is not waiting for approval."
        ) from error
    except PlanPendingError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A new plan waits for your approval. Approve or reject it first.",
        ) from error
    except BuildInProgressError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A plan build is already running."
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error


@router.post("/plan-builds", status_code=status.HTTP_202_ACCEPTED)
def post_plan_build(
    body: NewEventBody, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Start a plan build for the event. It runs in the background; poll the latest build."""
    with _http_errors():
        build = manager.start(
            Event(body.name, body.distance_m, body.run_on, body.goal_s), body.plan_type
        )
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.post("/plan-builds/tune-ups", status_code=status.HTTP_202_ACCEPTED)
def post_tune_up_build(
    body: TuneUpsUpdate, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Save the tune-up races of the active event plan and rebuild its weeks that have not
    started. It runs in the background; poll the latest build. 409 with no active event plan,
    with a pending plan or a running build."""
    races = [TuneUpRace(r.name, r.distance_m, r.run_on) for r in body.tune_ups]
    with _http_errors():
        build = manager.change_tune_ups(races)
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.post("/plan-builds/maintenance", status_code=status.HTTP_202_ACCEPTED)
def post_maintenance_build(
    body: TargetUpdate, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Save the weekly volume target and start a maintenance plan build. It runs in the
    background; poll the latest build."""
    with _http_errors():
        build = manager.start_maintenance(body.weekly_target_m)
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.get("/maintenance-target")
def get_maintenance_target(manager: PlanManagerDep) -> TargetBody:
    with _http_errors():
        return TargetBody(weekly_target_m=manager.maintenance_target())


@router.put("/maintenance-target")
def put_maintenance_target(
    body: TargetUpdate, manager: PlanManagerDep, tasks: BackgroundTasks
) -> TargetChangeBody:
    """Save the target. With an active maintenance plan, rebuild its weeks that have not
    started; the new plan waits for approval. `rebuild` says whether a build started."""
    with _http_errors():
        change = manager.change_target(body.weekly_target_m)
    if change.build is not None:
        tasks.add_task(manager.run, change.build.id)
    return TargetChangeBody(
        weekly_target_m=change.weekly_target_m,
        rebuild=change.outcome,
        build=None if change.build is None else _build_body(change.build),
    )


@router.put("/settings/weekly-template")
def put_weekly_template(
    body: WeeklyTemplateBody, manager: PlanManagerDep, tasks: BackgroundTasks
) -> TemplateChangeBody:
    """Save the weekly template. With an active event or maintenance plan, replan it from today;
    the new plan waits for approval. `rebuild` says whether a replan started."""
    try:
        with _http_errors():
            change = manager.change_template(weekly_template(body))
    except InvalidWeeklyTemplateError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    if change.build is not None:
        tasks.add_task(manager.run, change.build.id)
    return TemplateChangeBody(
        template=template_body(change.template),
        rebuild=change.outcome,
        build=None if change.build is None else _build_body(change.build),
    )


@router.post("/plan-builds/replan", status_code=status.HTTP_202_ACCEPTED)
def post_replan(manager: PlanManagerDep, tasks: BackgroundTasks) -> PlanBuildBody:
    """Start the replan of the active plan from today again, for example after a failed one.
    409 with no plan to replan, a pending plan or a running build."""
    with _http_errors():
        build = manager.replan()
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.post("/plan-builds/plan-change", status_code=status.HTTP_202_ACCEPTED)
def post_plan_change(
    body: PlanChangeBody, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Replan the active plan from today with a new plan type and long run limits; the new plan
    waits for approval. 422 for a plan type or limits that do not fit the plan, 409 with no plan
    to replan, a pending plan or a running build."""
    change = PlanChange(body.plan_type, body.long_run_share_max, body.long_run_max_m)
    try:
        with _http_errors():
            build = manager.change_plan(change)
    except InvalidWeeklyTemplateError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.get("/fitness")
def get_fitness(manager: PlanManagerDep) -> FitnessBody:
    """Current fitness, which an event plan added during maintenance starts from. 409 with no
    pace zones or no baseline."""
    with _http_errors():
        fitness = manager.current_fitness()
    return FitnessBody(
        weekly_distance_m=fitness.weekly_distance_m,
        longest_run_m=fitness.longest_run_m,
        threshold_s_per_km=fitness.threshold_s_per_km,
        source=fitness.source,
    )


@router.get("/plan-builds/latest")
def get_latest_plan_build(manager: PlanManagerDep) -> PlanBuildBody | None:
    """The latest plan build, or null before the first one."""
    with _http_errors():
        build = manager.latest_build()
    return None if build is None else _build_body(build)


@router.get("/plans")
def get_plans(manager: PlanManagerDep) -> PlansBody:
    """The active plan and the pending plan. Either is null when there is none."""
    with _http_errors():
        plans = manager.plans()
    return plans_body(plans)


@router.post("/plans/{plan_id}/approve")
def approve_plan(plan_id: int, manager: PlanManagerDep) -> PlansBody:
    """Make the pending plan active, if it still passes the guardrails. 409 if it does not."""
    with _http_errors():
        manager.approve(plan_id)
        plans = manager.plans()
    return plans_body(plans)


@router.post("/plans/{plan_id}/reject")
def reject_plan(plan_id: int, manager: PlanManagerDep) -> PlansBody:
    """Reject the pending plan. The active plan stays active."""
    with _http_errors():
        manager.reject(plan_id)
        plans = manager.plans()
    return plans_body(plans)


@router.get("/plan-types")
def get_plan_types(distance_m: float, run_on: date, manager: PlanManagerDep) -> PlanTypesBody:
    """The plan types for an event of the distance on the date."""
    with _http_errors():
        options = manager.plan_types(distance_m, run_on)
    bodies: list[PlanTypeBody] = []
    for option in options.options:
        spec = PLAN_TYPES[option.plan_type]
        bodies.append(
            PlanTypeBody(
                plan_type=option.plan_type,
                name=spec.name,
                weeks=spec.weeks,
                min_weeks=spec.min_weeks,
                long_run_max_m=spec.long_run_max_m,
                peak_long_runs=spec.peak_long_runs,
                long_run_share_max=spec.long_run_share_max,
                taper_weeks=spec.taper_weeks,
                hard_sessions=spec.hard_sessions,
                start_m=spec.start_m,
                peak_m=spec.peak_m,
                source=spec.source,
                reachable_long_run_m=option.reachable_long_run_m,
            )
        )
    return PlanTypesBody(
        weeks=options.weeks, baseline_weekly_m=options.baseline_weekly_m, plan_types=bodies
    )


@router.get("/guardrails")
def get_guardrails(
    settings: Annotated[SettingsManager, Depends(settings_manager)],
    manager: PlanManagerDep,
) -> GuardrailLimitsBody:
    """The values of the guardrails, as the validator uses them, with the long run limits of the
    runner and of the active plan's plan type."""
    with _http_errors():
        template = settings.weekly_template()
        active = manager.plans().active
    limits = plan_limits(None if active is None else active.plan_type)
    return GuardrailLimitsBody(
        weekly_increase_max=guardrail_limits.WEEKLY_INCREASE_MAX,
        start_volume_min=guardrail_limits.START_VOLUME_MIN,
        long_run_share_max=guardrail_limits.long_run_share_max(template, limits),
        long_run_max_m=guardrail_limits.long_run_max_m(template, limits),
        max_hard_days_in_a_row=guardrail_limits.MAX_HARD_DAYS_IN_A_ROW,
        tune_up_easy_days=guardrail_limits.TUNE_UP_EASY_DAYS,
        taper_weeks=[
            TaperWeeksBody(max_distance_m=most_m, weeks=weeks)
            for most_m, weeks in guardrail_limits.TAPER_WEEKS
        ],
        taper_week_max=guardrail_limits.taper_week_max(limits),
        reduced_run_max_min=guardrail_limits.REDUCED_RUN_MAX_MIN,
        heavy_leg_sets=guardrail_limits.HEAVY_LEG_SETS,
        lifting_drop_max=guardrail_limits.LIFTING_DROP_MAX,
        minutes_per_set=guardrail_limits.MINUTES_PER_SET,
        weekly_target_match=guardrail_limits.WEEKLY_TARGET_MATCH,
        light_quality_share_max=guardrail_limits.LIGHT_QUALITY_SHARE_MAX,
        maintenance_lifts=guardrail_limits.MAINTENANCE_LIFTS,
        disruption_max_days=guardrail_limits.DISRUPTION_MAX_DAYS,
        disruption_max_ahead_days=guardrail_limits.DISRUPTION_MAX_AHEAD_DAYS,
        disruption_reason_max=guardrail_limits.DISRUPTION_REASON_MAX,
        disruption_proposal_min_days=guardrail_limits.DISRUPTION_PROPOSAL_MIN_DAYS,
        disruption_nearby_weeks=guardrail_limits.DISRUPTION_NEARBY_WEEKS,
        sick_ramp_days=guardrail_limits.SICK_RAMP_DAYS,
        sick_ramp_share=guardrail_limits.SICK_RAMP_SHARE,
        niggle_hard_severity=guardrail_limits.NIGGLE_HARD_SEVERITY,
        niggle_long_run_max_min=guardrail_limits.NIGGLE_LONG_RUN_MAX_MIN,
        niggle_severe_run_max_min=guardrail_limits.NIGGLE_SEVERE_RUN_MAX_MIN,
    )


@router.post("/plan-builds/event-change", status_code=status.HTTP_202_ACCEPTED)
def post_event_change_build(
    body: EventBody, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Change the event or the goal of the active event plan, keep its tune-up races, and rebuild
    its weeks that have not started. It runs in the background; poll the latest build. 409 with
    no active event plan, with a pending plan or a running build. 422 for an unchanged event, an
    event out of its limits, a taper in a week that has started, a started event week or a
    tune-up race that is not before the new event week."""
    with _http_errors():
        build = manager.change_event(Event(body.name, body.distance_m, body.run_on, body.goal_s))
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.post("/plan-builds/event-removal", status_code=status.HTTP_202_ACCEPTED)
def post_event_removal_build(
    body: TargetUpdate, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Remove the event: save the weekly volume target and build a maintenance plan from current
    fitness. It runs in the background; poll the latest build. The event plan stays active until
    approval. 409 with no active event plan, with a pending plan or a running build. 422 for a
    target out of its limits."""
    with _http_errors():
        build = manager.remove_event(body.weekly_target_m)
    tasks.add_task(manager.run, build.id)
    return _build_body(build)
