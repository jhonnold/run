from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import DatabaseUnavailableError, GarminNotConnectedError, SyncInProgressError
from run_app.managers.sync import SyncManager
from run_app.models import Activity, SyncStatus

router = APIRouter()


class ActivityResponse(BaseModel):
    garmin_id: int
    type: Literal["run", "strength"]
    name: str
    started_at: datetime
    """Local time where the activity took place, with no offset."""
    duration_s: float
    distance_m: float | None
    average_hr: int | None


class ActivitiesResponse(BaseModel):
    activities: list[ActivityResponse]


class SyncStatusResponse(BaseModel):
    last_synced_at: datetime | None
    last_attempt_at: datetime | None
    failed: bool
    error: str | None
    next_sync_at: datetime | None


def sync_manager(request: Request) -> SyncManager:
    manager = request.app.state.sync_manager
    if not isinstance(manager, SyncManager):
        msg = "SyncManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[SyncManager, Depends(sync_manager)]


def _activity(activity: Activity) -> ActivityResponse:
    return ActivityResponse(
        garmin_id=activity.garmin_id,
        type=activity.type.value,
        name=activity.name,
        started_at=activity.started_at_local,
        duration_s=activity.duration_s,
        distance_m=activity.distance_m,
        average_hr=activity.average_hr,
    )


def _status(sync: SyncStatus) -> SyncStatusResponse:
    return SyncStatusResponse(
        last_synced_at=sync.last_synced_at,
        last_attempt_at=sync.last_attempt_at,
        failed=sync.failed,
        error=sync.error,
        next_sync_at=sync.next_sync_at,
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database unavailable",
    )


@router.get("/activities")
def get_activities(manager: Manager, since: date | None = None) -> ActivitiesResponse:
    try:
        activities = manager.activities(since)
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
    return ActivitiesResponse(activities=[_activity(a) for a in activities])


@router.get("/garmin/sync")
def get_sync(manager: Manager) -> SyncStatusResponse:
    try:
        return _status(manager.status())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.post("/garmin/sync")
def post_sync(manager: Manager) -> SyncStatusResponse:
    """Sync now. A Garmin failure is a normal response with `failed` set."""
    try:
        return _status(manager.sync())
    except GarminNotConnectedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Connect Garmin first.",
        ) from error
    except SyncInProgressError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sync is already running.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
