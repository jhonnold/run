from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app import guardrail_limits
from run_app.api.adjustments import AdjustmentRefBody
from run_app.errors import (
    DatabaseUnavailableError,
    DisruptionNotFoundError,
    DisruptionRefusedError,
    InvalidDisruptionError,
)
from run_app.managers.disruptions import DisruptionManager
from run_app.models import DisruptionMode, DisruptionState, DisruptionSummary

router = APIRouter()


class DisruptionBody(BaseModel):
    """A disruption. A range with no end (a later sick entry) has a null `ends_on`, and its
    `days` count to today. `shortened` and `skipped` count what its rules changed; `proposal` is
    its newest proposal for the weeks near it: poll a running one with
    `GET /api/adjustments/{id}`."""

    id: int
    starts_on: date
    ends_on: date | None
    mode: DisruptionMode
    reason: str
    revision: int
    days: int
    state: DisruptionState
    shortened: int
    skipped: int
    proposal: AdjustmentRefBody | None


class DisruptionLimitsBody(BaseModel):
    max_days: int
    max_ahead_days: int
    reason_max: int
    reduced_run_max_min: int
    proposal_min_days: int
    nearby_weeks: int


class DisruptionsResponse(BaseModel):
    disruptions: list[DisruptionBody]
    limits: DisruptionLimitsBody


LIMITS = DisruptionLimitsBody(
    max_days=guardrail_limits.DISRUPTION_MAX_DAYS,
    max_ahead_days=guardrail_limits.DISRUPTION_MAX_AHEAD_DAYS,
    reason_max=guardrail_limits.DISRUPTION_REASON_MAX,
    reduced_run_max_min=guardrail_limits.REDUCED_RUN_MAX_MIN,
    proposal_min_days=guardrail_limits.DISRUPTION_PROPOSAL_MIN_DAYS,
    nearby_weeks=guardrail_limits.DISRUPTION_NEARBY_WEEKS,
)
NOT_FOUND = "No such disruption."
ERRORS = (
    InvalidDisruptionError,
    DisruptionRefusedError,
    DisruptionNotFoundError,
    DatabaseUnavailableError,
)


def disruption_manager(request: Request) -> DisruptionManager:
    manager = request.app.state.disruption_manager
    if not isinstance(manager, DisruptionManager):
        msg = "DisruptionManager is not configured"
        raise TypeError(msg)
    return manager


DisruptionManagerDep = Annotated[DisruptionManager, Depends(disruption_manager)]


def _refused(error: Exception) -> HTTPException:
    """The status and the plain sentence of a refused disruption."""
    if isinstance(error, InvalidDisruptionError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    if isinstance(error, DisruptionRefusedError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, DisruptionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")


def _body(summary: DisruptionSummary) -> DisruptionBody:
    d, proposal = summary.disruption, summary.proposal
    return DisruptionBody(
        id=d.id or 0,
        starts_on=d.starts_on,
        ends_on=d.ends_on,
        mode=d.mode,
        reason=d.reason,
        revision=d.revision,
        days=summary.days,
        state=summary.state,
        shortened=summary.shortened,
        skipped=summary.skipped,
        proposal=None
        if proposal is None
        else AdjustmentRefBody(id=proposal.id, status=proposal.status, kind=proposal.kind),
    )


@router.get("/disruptions")
def get_disruptions(manager: DisruptionManagerDep) -> DisruptionsResponse:
    """Every disruption by start date, with its counts and proposal, and the limits."""
    try:
        summaries = manager.summaries()
    except ERRORS as error:
        raise _refused(error) from error
    return DisruptionsResponse(disruptions=[_body(s) for s in summaries], limits=LIMITS)
