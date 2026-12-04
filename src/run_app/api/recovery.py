from collections.abc import Generator
from contextlib import contextmanager
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import DatabaseUnavailableError
from run_app.managers.recovery import RecoveryManager

router = APIRouter()


class ResultEventBody(BaseModel):
    name: str
    distance_m: float
    run_on: date
    goal_s: float


class RaceActivityBody(BaseModel):
    """The run that finished the event."""

    garmin_id: int
    name: str
    distance_m: float | None
    duration_s: float
    average_hr: int | None


class EventResultBody(BaseModel):
    """The goal event of the last recovery block and its finish. With no `activity`, no run of
    about the event distance was found on its date, and `met` is None."""

    plan_id: int
    event: ResultEventBody
    activity: RaceActivityBody | None
    met: bool | None


def recovery_manager(request: Request) -> RecoveryManager:
    manager = request.app.state.recovery_manager
    if not isinstance(manager, RecoveryManager):
        msg = "RecoveryManager is not configured"
        raise TypeError(msg)
    return manager


RecoveryManagerDep = Annotated[RecoveryManager, Depends(recovery_manager)]


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error


@router.get("/event-result")
def get_event_result(manager: RecoveryManagerDep) -> EventResultBody | None:
    """The result of the goal event of the last recovery block, active or replaced. None before
    the first block."""
    with _http_errors():
        found = manager.event_result()
    if found is None:
        return None
    event, activity = found.event, found.activity
    return EventResultBody(
        plan_id=found.plan_id,
        event=ResultEventBody(
            name=event.name, distance_m=event.distance_m, run_on=event.run_on, goal_s=event.goal_s
        ),
        activity=None
        if activity is None
        else RaceActivityBody(
            garmin_id=activity.garmin_id,
            name=activity.name,
            distance_m=activity.distance_m,
            duration_s=activity.duration_s,
            average_hr=activity.average_hr,
        ),
        met=found.met,
    )
