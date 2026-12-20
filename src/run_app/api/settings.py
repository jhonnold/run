from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app.errors import (
    DatabaseUnavailableError,
    InvalidBaselineError,
    InvalidHomeGymError,
)
from run_app.lifting import GEAR_NAMES
from run_app.managers.baseline import BaselineManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    MAX_REST_S,
    Baseline,
    BaselineCorrections,
    DistanceUnit,
    ExerciseChoice,
    ExerciseGroup,
    ExerciseKey,
    GearKey,
    HomeGym,
    RecoveryLength,
    RestTimers,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)

router = APIRouter()

MIN_SESSION_MIN = 15
MAX_SESSION_MIN = 300
MAX_GEAR_NAME = 60
MAX_CUSTOM_GEAR = 50
MAX_WEEKLY_DISTANCE_M = 500_000
MAX_RUNS_PER_WEEK = 21
MAX_LONGEST_RUN_M = 200_000
MIN_PACE_S_PER_KM = 120
MAX_PACE_S_PER_KM = 1200


class UnitsBody(BaseModel):
    distance: DistanceUnit
    weight: WeightUnit


class WeeklyTemplateBody(BaseModel):
    run_days: list[Weekday]
    long_run_day: Weekday
    lifting_days: list[Weekday]
    max_session_min: int = Field(ge=MIN_SESSION_MIN, le=MAX_SESSION_MIN)
    max_long_run_min: int = Field(ge=MIN_SESSION_MIN, le=MAX_SESSION_MIN)
    long_run_share_max: float | None = None
    """The runner's limit on the long run's share of its week; null keeps the default."""
    long_run_max_m: float | None = None
    """The runner's longest long run in meters; null sets none."""


class GearBody(BaseModel):
    key: GearKey
    name: str


class HomeGymBody(BaseModel):
    """The home gym. `catalog` lists every gear item that the runner can select."""

    catalog: list[GearBody]
    gear: list[GearKey]
    custom_gear: list[str]


class HomeGymUpdate(BaseModel):
    gear: list[GearKey]
    custom_gear: list[Annotated[str, Field(max_length=MAX_GEAR_NAME)]] = Field(
        max_length=MAX_CUSTOM_GEAR,
    )


class ExerciseBody(BaseModel):
    """A suggested exercise. Each inner list of `needs` names gear of which one item is enough."""

    key: ExerciseKey
    name: str
    group: ExerciseGroup
    needs: list[list[str]]
    approved: bool


class ExerciseListBody(BaseModel):
    exercises: list[ExerciseBody]


class ApprovedExercisesBody(BaseModel):
    approved: list[ExerciseKey]


class WeekBody(BaseModel):
    """The run distance of the week that starts on the Monday `start`."""

    start: date
    meters: float


class ProposalBody(BaseModel):
    """The proposed baseline. Distances are in meters and the pace in seconds per kilometer.

    The longest run was on `longest_run_on`. The easy pace is the median of `easy_runs` runs.
    """

    weekly_distance_m: float
    runs_per_week: float
    longest_run_m: float
    easy_pace_s_per_km: float
    longest_run_on: date
    easy_runs: int


class CorrectionsBody(BaseModel):
    """The values that the runner entered. Null keeps the proposed value."""

    weekly_distance_m: Annotated[float, Field(gt=0, le=MAX_WEEKLY_DISTANCE_M)] | None = None
    runs_per_week: Annotated[float, Field(gt=0, le=MAX_RUNS_PER_WEEK)] | None = None
    longest_run_m: Annotated[float, Field(gt=0, le=MAX_LONGEST_RUN_M)] | None = None
    easy_pace_s_per_km: (
        Annotated[float, Field(ge=MIN_PACE_S_PER_KM, le=MAX_PACE_S_PER_KM)] | None
    ) = None


class BaselineBody(BaseModel):
    """The weekly distances of the chart, this week last, the proposal and the corrections.

    `proposed` is null with fewer than 4 full weeks of runs (`history_weeks`).
    """

    weeks: list[WeekBody]
    history_weeks: int
    proposed: ProposalBody | None
    corrections: CorrectionsBody


def settings_manager(request: Request) -> SettingsManager:
    manager = request.app.state.settings_manager
    if not isinstance(manager, SettingsManager):
        msg = "SettingsManager is not configured"
        raise TypeError(msg)
    return manager


def baseline_manager(request: Request) -> BaselineManager:
    manager = request.app.state.baseline_manager
    if not isinstance(manager, BaselineManager):
        msg = "BaselineManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[SettingsManager, Depends(settings_manager)]
Baselines = Annotated[BaselineManager, Depends(baseline_manager)]


def _units_body(units: Units) -> UnitsBody:
    return UnitsBody(distance=units.distance, weight=units.weight)


def _days(days: frozenset[Weekday]) -> list[Weekday]:
    """The days from Monday to Sunday."""
    return [day for day in Weekday if day in days]


def weekly_template(body: WeeklyTemplateBody) -> WeeklyTemplate:
    return WeeklyTemplate(
        run_days=frozenset(body.run_days),
        long_run_day=body.long_run_day,
        lifting_days=frozenset(body.lifting_days),
        max_session_min=body.max_session_min,
        max_long_run_min=body.max_long_run_min,
        long_run_share_max=body.long_run_share_max,
        long_run_max_m=body.long_run_max_m,
    )


def template_body(template: WeeklyTemplate) -> WeeklyTemplateBody:
    return WeeklyTemplateBody(
        run_days=_days(template.run_days),
        long_run_day=template.long_run_day,
        lifting_days=_days(template.lifting_days),
        max_session_min=template.max_session_min,
        max_long_run_min=template.max_long_run_min,
        long_run_share_max=template.long_run_share_max,
        long_run_max_m=template.long_run_max_m,
    )


def _home_gym_body(home_gym: HomeGym) -> HomeGymBody:
    return HomeGymBody(
        catalog=[GearBody(key=key, name=name) for key, name in GEAR_NAMES.items()],
        gear=[key for key in GearKey if key in home_gym.gear],
        custom_gear=list(home_gym.custom_gear),
    )


def _exercise_list_body(choices: list[ExerciseChoice]) -> ExerciseListBody:
    return ExerciseListBody(
        exercises=[
            ExerciseBody(
                key=choice.exercise.key,
                name=choice.exercise.name,
                group=choice.exercise.group,
                needs=[
                    [name for key, name in GEAR_NAMES.items() if key in options]
                    for options in choice.exercise.needs
                ],
                approved=choice.approved,
            )
            for choice in choices
        ],
    )


def _baseline_body(baseline: Baseline) -> BaselineBody:
    proposed = baseline.proposed
    proposal = proposed.proposal
    corrections = baseline.corrections
    return BaselineBody(
        weeks=[WeekBody(start=week.start, meters=week.meters) for week in proposed.weeks],
        history_weeks=proposed.history_weeks,
        proposed=None
        if proposal is None
        else ProposalBody(
            weekly_distance_m=proposal.values.weekly_distance_m,
            runs_per_week=proposal.values.runs_per_week,
            longest_run_m=proposal.values.longest_run_m,
            easy_pace_s_per_km=proposal.values.easy_pace_s_per_km,
            longest_run_on=proposal.longest_run_on,
            easy_runs=proposal.easy_runs,
        ),
        corrections=CorrectionsBody(
            weekly_distance_m=corrections.weekly_distance_m,
            runs_per_week=corrections.runs_per_week,
            longest_run_m=corrections.longest_run_m,
            easy_pace_s_per_km=corrections.easy_pace_s_per_km,
        ),
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database unavailable",
    )


@router.get("/settings/units")
def get_units(manager: Manager) -> UnitsBody:
    try:
        return _units_body(manager.units())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/units")
def put_units(body: UnitsBody, manager: Manager) -> UnitsBody:
    try:
        return _units_body(manager.save_units(Units(distance=body.distance, weight=body.weight)))
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.get("/settings/weekly-template")
def get_weekly_template(manager: Manager) -> WeeklyTemplateBody:
    try:
        return template_body(manager.weekly_template())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.get("/settings/home-gym")
def get_home_gym(manager: Manager) -> HomeGymBody:
    try:
        return _home_gym_body(manager.home_gym())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/home-gym")
def put_home_gym(body: HomeGymUpdate, manager: Manager) -> HomeGymBody:
    home_gym = HomeGym(gear=frozenset(body.gear), custom_gear=tuple(body.custom_gear))
    try:
        return _home_gym_body(manager.save_home_gym(home_gym))
    except InvalidHomeGymError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.get("/settings/exercises")
def get_exercises(manager: Manager) -> ExerciseListBody:
    try:
        return _exercise_list_body(manager.exercise_list())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/exercises")
def put_exercises(body: ApprovedExercisesBody, manager: Manager) -> ExerciseListBody:
    try:
        return _exercise_list_body(manager.save_approved_exercises(frozenset(body.approved)))
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.get("/settings/baseline")
def get_baseline(baselines: Baselines) -> BaselineBody:
    try:
        return _baseline_body(baselines.baseline())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/baseline")
def put_baseline(body: CorrectionsBody, baselines: Baselines) -> BaselineBody:
    corrections = BaselineCorrections(
        weekly_distance_m=body.weekly_distance_m,
        runs_per_week=body.runs_per_week,
        longest_run_m=body.longest_run_m,
        easy_pace_s_per_km=body.easy_pace_s_per_km,
    )
    try:
        return _baseline_body(baselines.save_corrections(corrections))
    except InvalidBaselineError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


class RecoveryLengthBody(BaseModel):
    length: RecoveryLength


@router.get("/settings/recovery-length")
def get_recovery_length(manager: Manager) -> RecoveryLengthBody:
    try:
        return RecoveryLengthBody(length=manager.recovery_length())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/recovery-length")
def put_recovery_length(body: RecoveryLengthBody, manager: Manager) -> RecoveryLengthBody:
    try:
        return RecoveryLengthBody(length=manager.save_recovery_length(body.length))
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


class WeekStartBody(BaseModel):
    day: Weekday
    """The first day of a week of the Records page."""


@router.get("/settings/week-start")
def get_week_start(manager: Manager) -> WeekStartBody:
    try:
        return WeekStartBody(day=manager.week_start())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/week-start")
def put_week_start(body: WeekStartBody, manager: Manager) -> WeekStartBody:
    try:
        return WeekStartBody(day=manager.save_week_start(body.day))
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


class RestTimersBody(BaseModel):
    """The rest timer between sets of each exercise group, in seconds."""

    legs_s: int = Field(ge=0, le=MAX_REST_S)
    core_s: int = Field(ge=0, le=MAX_REST_S)
    upper_s: int = Field(ge=0, le=MAX_REST_S)


def _rest_timers_body(timers: RestTimers) -> RestTimersBody:
    return RestTimersBody(legs_s=timers.legs_s, core_s=timers.core_s, upper_s=timers.upper_s)


@router.get("/settings/rest-timers")
def get_rest_timers(manager: Manager) -> RestTimersBody:
    try:
        return _rest_timers_body(manager.rest_timers())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/rest-timers")
def put_rest_timers(body: RestTimersBody, manager: Manager) -> RestTimersBody:
    timers = RestTimers(legs_s=body.legs_s, core_s=body.core_s, upper_s=body.upper_s)
    try:
        return _rest_timers_body(manager.save_rest_timers(timers))
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
