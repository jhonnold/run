from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app.errors import (
    DatabaseUnavailableError,
    InvalidHomeGymError,
    InvalidWeeklyTemplateError,
)
from run_app.lifting import GEAR_NAMES
from run_app.managers.settings import SettingsManager
from run_app.models import (
    DistanceUnit,
    ExerciseChoice,
    ExerciseGroup,
    ExerciseKey,
    GearKey,
    HomeGym,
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


class UnitsBody(BaseModel):
    distance: DistanceUnit
    weight: WeightUnit


class WeeklyTemplateBody(BaseModel):
    run_days: list[Weekday]
    long_run_day: Weekday
    lifting_days: list[Weekday]
    max_session_min: int = Field(ge=MIN_SESSION_MIN, le=MAX_SESSION_MIN)
    max_long_run_min: int = Field(ge=MIN_SESSION_MIN, le=MAX_SESSION_MIN)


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


def settings_manager(request: Request) -> SettingsManager:
    manager = request.app.state.settings_manager
    if not isinstance(manager, SettingsManager):
        msg = "SettingsManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[SettingsManager, Depends(settings_manager)]


def _units_body(units: Units) -> UnitsBody:
    return UnitsBody(distance=units.distance, weight=units.weight)


def _days(days: frozenset[Weekday]) -> list[Weekday]:
    """The days from Monday to Sunday."""
    return [day for day in Weekday if day in days]


def _template_body(template: WeeklyTemplate) -> WeeklyTemplateBody:
    return WeeklyTemplateBody(
        run_days=_days(template.run_days),
        long_run_day=template.long_run_day,
        lifting_days=_days(template.lifting_days),
        max_session_min=template.max_session_min,
        max_long_run_min=template.max_long_run_min,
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
        return _template_body(manager.weekly_template())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/settings/weekly-template")
def put_weekly_template(body: WeeklyTemplateBody, manager: Manager) -> WeeklyTemplateBody:
    template = WeeklyTemplate(
        run_days=frozenset(body.run_days),
        long_run_day=body.long_run_day,
        lifting_days=frozenset(body.lifting_days),
        max_session_min=body.max_session_min,
        max_long_run_min=body.max_long_run_min,
    )
    try:
        return _template_body(manager.save_weekly_template(template))
    except InvalidWeeklyTemplateError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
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
