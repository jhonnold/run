from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app.errors import DatabaseUnavailableError, InvalidWeeklyTemplateError
from run_app.managers.settings import SettingsManager
from run_app.models import DistanceUnit, Units, Weekday, WeeklyTemplate, WeightUnit

router = APIRouter()

MIN_SESSION_MIN = 15
MAX_SESSION_MIN = 300


class UnitsBody(BaseModel):
    distance: DistanceUnit
    weight: WeightUnit


class WeeklyTemplateBody(BaseModel):
    run_days: list[Weekday]
    long_run_day: Weekday
    lifting_days: list[Weekday]
    max_session_min: int = Field(ge=MIN_SESSION_MIN, le=MAX_SESSION_MIN)
    max_long_run_min: int = Field(ge=MIN_SESSION_MIN, le=MAX_SESSION_MIN)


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
