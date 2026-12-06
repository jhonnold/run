from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app import guardrail_limits
from run_app.api.adjustments import AdjustmentChangeBody, change_body
from run_app.errors import (
    DatabaseUnavailableError,
    DisruptionNotFoundError,
    DisruptionOverlapError,
    DisruptionRefusedError,
    InvalidDisruptionError,
)
from run_app.managers.sick import SickManager
from run_app.models import Disruption

router = APIRouter()


class SickBody(BaseModel):
    """A sick entry: `ends_on` is null while it is open, and `days` count to today."""

    id: int
    starts_on: date
    ends_on: date | None
    days: int
    eased: list[int]
    """The ids of the runs that its ramp eased: none while it is open."""


class SickLimitsBody(BaseModel):
    backdate_days: int
    """A sick entry starts today or up to this many days back."""
    ramp_days: int
    ramp_share: float
    """The runs of the ramp add up to at most this share of the week before the entry."""


class SickResponse(BaseModel):
    """The open sick entry, and the one that ended last: the days of its ramp follow it."""

    open: SickBody | None
    last: SickBody | None
    limits: SickLimitsBody


class StartBody(BaseModel):
    starts_on: date


class SkipsBody(BaseModel):
    """What logging sick skips now: the sessions of the days so far, today included."""

    changes: list[AdjustmentChangeBody]


class RampBody(BaseModel):
    """What well again writes besides the end of the entry today: each change of the ramp of
    the next days. `level_m` is the volume of the week before the entry; `ramp_m` what the runs
    of the ramp days add up to after the changes. `refused` is the sentence when the ramp would
    break a guardrail, and then there is no change."""

    level_m: float
    ramp_m: float
    changes: list[AdjustmentChangeBody]
    refused: str | None


class WellBody(BaseModel):
    sick: SickBody
    changed: int
    refused: str | None


LIMITS = SickLimitsBody(
    backdate_days=guardrail_limits.SICK_BACKDATE_DAYS,
    ramp_days=guardrail_limits.SICK_RAMP_DAYS,
    ramp_share=guardrail_limits.SICK_RAMP_SHARE,
)
NOT_SICK = "No sick entry is open."
ERRORS = (
    InvalidDisruptionError,
    DisruptionRefusedError,
    DisruptionNotFoundError,
    DatabaseUnavailableError,
)


def sick_manager(request: Request) -> SickManager:
    manager = request.app.state.sick_manager
    if not isinstance(manager, SickManager):
        msg = "SickManager is not configured"
        raise TypeError(msg)
    return manager


SickManagerDep = Annotated[SickManager, Depends(sick_manager)]


def _refused(error: Exception) -> HTTPException:
    """The status and the plain sentence of a refusal. A second open entry or a bad start date
    is unprocessable; an overlap with an ended entry or a refused change is a conflict."""
    if isinstance(error, DisruptionOverlapError | DisruptionRefusedError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, InvalidDisruptionError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    if isinstance(error, DisruptionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_SICK)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")


def _body(manager: SickManager, entry: Disruption) -> SickBody:
    return SickBody(
        id=entry.id or 0,
        starts_on=entry.starts_on,
        ends_on=entry.ends_on,
        days=manager.days(entry),
        eased=sorted(manager.eased(entry)) if entry.ends_on else [],
    )


@router.get("/sick")
def get_sick(manager: SickManagerDep) -> SickResponse:
    """The open sick entry and the one that ended last, null with none, and the limits."""
    try:
        entry, last = manager.current(), manager.last()
    except ERRORS as error:
        raise _refused(error) from error
    return SickResponse(
        open=None if entry is None else _body(manager, entry),
        last=None if last is None else _body(manager, last),
        limits=LIMITS,
    )


@router.post("/sick/preview")
def preview_sick(manager: SickManagerDep, body: StartBody) -> SkipsBody:
    """What logging sick from the date would skip now. It writes nothing."""
    try:
        changes = manager.preview(body.starts_on)
    except ERRORS as error:
        raise _refused(error) from error
    return SkipsBody(changes=[change_body(c) for c in changes])


@router.post("/sick", status_code=status.HTTP_201_CREATED)
def start_sick(manager: SickManagerDep, body: StartBody) -> SickBody:
    """Log sick from the date: the sessions of the days so far are skipped at once, and each
    later day's when it comes. No Claude call."""
    try:
        saved = manager.start(body.starts_on)
    except ERRORS as error:
        raise _refused(error) from error
    return _body(manager, saved.disruption)


@router.get("/sick/ramp")
def get_ramp(manager: SickManagerDep) -> RampBody:
    """What well again would write. It writes nothing."""
    try:
        ramp = manager.ramp()
    except ERRORS as error:
        raise _refused(error) from error
    return RampBody(
        level_m=ramp.level_m,
        ramp_m=ramp.ramp_m,
        changes=[change_body(c) for c in ramp.changes],
        refused=ramp.refused or None,
    )


@router.post("/sick/well")
def well_again(manager: SickManagerDep) -> WellBody:
    """End the open sick entry today, and ease the next days with the ramp. No Claude call."""
    try:
        well = manager.well()
    except ERRORS as error:
        raise _refused(error) from error
    return WellBody(
        sick=_body(manager, well.entry),
        changed=len(well.ramp.changes),
        refused=well.ramp.refused or None,
    )
