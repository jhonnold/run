from collections.abc import Generator
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator

from run_app.errors import ActivityNotFoundError, DatabaseUnavailableError, InvalidResultError
from run_app.managers.heart_rate_zones import HeartRateZoneManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.models import HeartRateTarget, PaceZoneName, PaceZones, Result
from run_app.pace_zones import METHOD

router = APIRouter()

MAX_RESULT_NAME = 60


class ResultBody(BaseModel):
    """A result: a Garmin run, or a distance, time, date and name entered by hand.

    With a Garmin id, the server reads the result from the stored activity and ignores the rest.
    """

    garmin_id: int | None = None
    distance_m: Annotated[float, Field(gt=0)] | None = None
    duration_s: Annotated[float, Field(gt=0)] | None = None
    run_on: date | None = None
    name: Annotated[str, Field(min_length=1, max_length=MAX_RESULT_NAME)] | None = None

    @model_validator(mode="after")
    def _garmin_id_or_hand_entry(self) -> Self:
        if self.garmin_id is None and _hand_result(self) is None:
            msg = "Pick a Garmin activity, or enter the distance, time, date and name."
            raise ValueError(msg)
        return self


class ResultResponse(BaseModel):
    name: str
    distance_m: float
    duration_s: float
    run_on: date
    garmin_id: int | None


class HeartRateTargetBody(BaseModel):
    """The heart rate zones that a pace zone aims at. A null bpm has no bound on that side."""

    low_zone: int
    high_zone: int
    low_bpm: int | None
    high_bpm: int | None


class PaceZoneBody(BaseModel):
    """A pace zone, with its heart rate target: null for repetition, or with no heart rate zones
    from Garmin."""

    name: PaceZoneName
    slow_s_per_km: float
    fast_s_per_km: float
    heart_rate: HeartRateTargetBody | None = None


class PaceZonesBody(BaseModel):
    """The pace zones from `result` with `method`, easy first and the fastest zone last."""

    method: str
    vdot: float
    result: ResultResponse
    zones: list[PaceZoneBody]


def pace_zone_manager(request: Request) -> PaceZoneManager:
    manager = request.app.state.pace_zone_manager
    if not isinstance(manager, PaceZoneManager):
        msg = "PaceZoneManager is not configured"
        raise TypeError(msg)
    return manager


PaceZoneManagerDep = Annotated[PaceZoneManager, Depends(pace_zone_manager)]


def heart_rate_zone_manager(request: Request) -> HeartRateZoneManager:
    manager = request.app.state.heart_rate_zone_manager
    if not isinstance(manager, HeartRateZoneManager):
        msg = "HeartRateZoneManager is not configured"
        raise TypeError(msg)
    return manager


HeartRateZoneManagerDep = Annotated[HeartRateZoneManager, Depends(heart_rate_zone_manager)]


def _hand_result(body: ResultBody) -> Result | None:
    if body.distance_m is None or body.duration_s is None or body.run_on is None or not body.name:
        return None
    return Result(body.distance_m, body.duration_s, body.run_on, body.name)


def _result(body: ResultBody, manager: PaceZoneManager) -> Result:
    if body.garmin_id is not None:
        return manager.from_activity(body.garmin_id)
    result = _hand_result(body)
    if result is None:
        msg = "The validator requires a Garmin id or a hand entry"
        raise TypeError(msg)
    return result


def _target_body(target: HeartRateTarget | None) -> HeartRateTargetBody | None:
    if target is None:
        return None
    return HeartRateTargetBody(
        low_zone=target.low_zone,
        high_zone=target.high_zone,
        low_bpm=target.low_bpm,
        high_bpm=target.high_bpm,
    )


def _zones_body(zones: PaceZones, hr: HeartRateZoneManager) -> PaceZonesBody:
    targets = {t.pace_zone: t for t in hr.targets() or ()}
    result = zones.result
    return PaceZonesBody(
        method=METHOD,
        vdot=zones.vdot,
        result=ResultResponse(
            name=result.name,
            distance_m=result.distance_m,
            duration_s=result.duration_s,
            run_on=result.run_on,
            garmin_id=result.garmin_id,
        ),
        zones=[
            PaceZoneBody(
                name=zone.name,
                slow_s_per_km=zone.slow_s_per_km,
                fast_s_per_km=zone.fast_s_per_km,
                heart_rate=_target_body(targets.get(zone.name)),
            )
            for zone in zones.zones
        ],
    )


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except InvalidResultError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except ActivityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such activity.",
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from error


@router.get("/pace-zones")
def get_pace_zones(
    manager: PaceZoneManagerDep, hr: HeartRateZoneManagerDep
) -> PaceZonesBody | None:
    """The pace zones from the most recent result, or null before the first result."""
    with _http_errors():
        zones = manager.current()
        return _zones_body(zones, hr) if zones is not None else None


@router.post("/pace-zones/preview")
def post_preview(
    body: ResultBody, manager: PaceZoneManagerDep, hr: HeartRateZoneManagerDep
) -> PaceZonesBody:
    """The pace zones as they would be after the result is logged. Nothing is saved."""
    with _http_errors():
        return _zones_body(manager.preview(_result(body, manager)), hr)


@router.post("/results", status_code=status.HTTP_201_CREATED)
def post_result(
    body: ResultBody, manager: PaceZoneManagerDep, hr: HeartRateZoneManagerDep
) -> PaceZonesBody:
    """Log the result and return the pace zones, which come from the most recent result."""
    with _http_errors():
        return _zones_body(manager.log(_result(body, manager)), hr)
