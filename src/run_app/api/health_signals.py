from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import DatabaseUnavailableError
from run_app.health_signals import RANGE_DAYS, HealthSeries, HealthSignal, HealthSyncState
from run_app.managers.health_signals import HealthSignalsManager, HealthSignalsView

router = APIRouter()


class HealthValueBody(BaseModel):
    day: date
    value: float


class NormalRangeBody(BaseModel):
    low: float
    high: float


class HealthPointBody(BaseModel):
    """One day. A null value or average is a gap, never 0."""

    day: date
    value: float | None
    average: float | None


class HealthSeriesBody(BaseModel):
    """One signal, in SI units: sleep in s, HRV in ms, weight in kg."""

    signal: HealthSignal
    latest: HealthValueBody | None
    normal_range: NormalRangeBody | None
    points: list[HealthPointBody]


class HealthSyncBody(BaseModel):
    state: HealthSyncState
    last_synced_at: datetime | None
    error: str | None


class HealthSignalsBody(BaseModel):
    today: date
    days: int
    sync: HealthSyncBody
    signals: list[HealthSeriesBody]


def health_signals_manager(request: Request) -> HealthSignalsManager:
    manager = request.app.state.health_signals_manager
    if not isinstance(manager, HealthSignalsManager):
        msg = "HealthSignalsManager is not configured"
        raise TypeError(msg)
    return manager


HealthSignalsManagerDep = Annotated[HealthSignalsManager, Depends(health_signals_manager)]


def _series(series: HealthSeries) -> HealthSeriesBody:
    latest = series.latest
    normal = series.normal_range
    return HealthSeriesBody(
        signal=series.signal,
        latest=HealthValueBody(day=latest.day, value=latest.value) if latest else None,
        normal_range=NormalRangeBody(low=normal.low, high=normal.high) if normal else None,
        points=[
            HealthPointBody(day=point.day, value=point.value, average=point.average)
            for point in series.points
        ],
    )


def _body(view: HealthSignalsView) -> HealthSignalsBody:
    return HealthSignalsBody(
        today=view.today,
        days=view.days,
        sync=HealthSyncBody(
            state=view.sync.state,
            last_synced_at=view.sync.last_synced_at,
            error=view.sync.error,
        ),
        signals=[_series(series) for series in view.series],
    )


@router.get("/health-signals")
def get_health_signals(
    manager: HealthSignalsManagerDep,
    days: int = 90,
) -> HealthSignalsBody:
    """Every health signal over `days` days that end today, from the stored values. 422 unless
    `days` is one of the ranges of the Health page."""
    if days not in RANGE_DAYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The range is 14, 30, 90 or 365 days.",
        )
    try:
        return _body(manager.view(days))
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
