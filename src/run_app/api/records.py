from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.api.activities import ActivityResponse, activity_response
from run_app.errors import BestEffortNotFoundError, DatabaseUnavailableError
from run_app.managers.efforts import EFFORT_METERS
from run_app.managers.records import RecordsManager
from run_app.models import DistanceTotal, EffortDistance, EffortRecord, Records

router = APIRouter()


class EffortBody(BaseModel):
    activity: ActivityResponse
    elapsed_s: float
    """The elapsed time over the distance, pauses included."""


class EffortRecordsBody(BaseModel):
    distance: EffortDistance
    distance_m: float
    top: list[EffortBody]
    """The fastest 10, fastest first."""
    excluded: list[EffortBody]


class DistanceTotalBody(BaseModel):
    starts_on: date
    distance_m: float
    runs: int


class RecordsResponse(BaseModel):
    efforts: list[EffortRecordsBody]
    longest_by_distance: list[ActivityResponse]
    longest_by_duration: list[ActivityResponse]
    weeks: list[DistanceTotalBody]
    months: list[DistanceTotalBody]
    years: list[DistanceTotalBody]
    scanned_runs: int
    """The runs whose best efforts are found, of `runs`. Fewer while the first scan runs."""
    runs: int


def records_manager(request: Request) -> RecordsManager:
    manager = request.app.state.records_manager
    if not isinstance(manager, RecordsManager):
        msg = "RecordsManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[RecordsManager, Depends(records_manager)]


@router.get("/records")
def get_records(manager: Manager) -> RecordsResponse:
    try:
        return _records_response(manager.records())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/records/efforts/{garmin_id}/{distance}/excluded")
def exclude_effort(garmin_id: int, distance: EffortDistance, manager: Manager) -> RecordsResponse:
    """Leave a best effort out of the records, for example a GPS glitch."""
    return _set_excluded(manager, garmin_id, distance, excluded=True)


@router.delete("/records/efforts/{garmin_id}/{distance}/excluded")
def restore_effort(garmin_id: int, distance: EffortDistance, manager: Manager) -> RecordsResponse:
    return _set_excluded(manager, garmin_id, distance, excluded=False)


def _set_excluded(
    manager: RecordsManager, garmin_id: int, distance: EffortDistance, *, excluded: bool
) -> RecordsResponse:
    try:
        manager.exclude(garmin_id, distance, excluded=excluded)
        return _records_response(manager.records())
    except BestEffortNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Best effort not found"
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


def _records_response(records: Records) -> RecordsResponse:
    return RecordsResponse(
        efforts=[
            EffortRecordsBody(
                distance=each.distance,
                distance_m=EFFORT_METERS[each.distance],
                top=[_effort(e) for e in each.top],
                excluded=[_effort(e) for e in each.excluded],
            )
            for each in records.efforts
        ],
        longest_by_distance=[activity_response(a) for a in records.longest_by_distance],
        longest_by_duration=[activity_response(a) for a in records.longest_by_duration],
        weeks=[_total(t) for t in records.weeks],
        months=[_total(t) for t in records.months],
        years=[_total(t) for t in records.years],
        scanned_runs=records.scanned_runs,
        runs=records.runs,
    )


def _effort(record: EffortRecord) -> EffortBody:
    return EffortBody(activity=activity_response(record.activity), elapsed_s=record.elapsed_s)


def _total(total: DistanceTotal) -> DistanceTotalBody:
    return DistanceTotalBody(
        starts_on=total.starts_on, distance_m=total.distance_m, runs=total.runs
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
    )
