from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app import guardrail_limits
from run_app.api.activities import ActivitySessionBody, session_body
from run_app.api.adjustments import (
    AdjustmentChangeBody,
    AdjustmentRefBody,
    adjustment_manager,
    change_body,
)
from run_app.api.plans import OriginalRunBody, original_body
from run_app.errors import (
    DatabaseUnavailableError,
    DisruptionNotFoundError,
    DisruptionOverlapError,
    DisruptionRefusedError,
    InvalidDisruptionError,
    PlanChangedError,
)
from run_app.managers.adjustments import AdjustmentManager
from run_app.managers.disruptions import CHANGED, DisruptionManager
from run_app.models import (
    Disruption,
    DisruptionMode,
    DisruptionState,
    DisruptionSummary,
    RunSession,
    SavedDisruption,
)

router = APIRouter()


class LostRunBody(OriginalRunBody):
    """A long run or hard session that a disruption took, as it was."""

    on: date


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
    lost: list[LostRunBody]
    """The long runs and hard sessions that its rules took, by date."""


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


class DraftBody(BaseModel):
    """A disruption that the runner adds or edits. The manager checks the dates and cleans the
    reason. A reason far over its limit is refused before cleaning."""

    starts_on: date
    ends_on: date
    mode: Literal["reduced", "off"] = "reduced"
    reason: str = Field(max_length=4 * guardrail_limits.DISRUPTION_REASON_MAX)


class PreviewRequestBody(DraftBody):
    """The draft, and the id of the disruption it edits, if any."""

    editing_id: int | None = None


class PreviewBody(BaseModel):
    """Each session change a save would make, the sessions in the range that stay, whether
    Claude would then propose the weeks near it, and whether the range holds no session yet."""

    changes: list[AdjustmentChangeBody]
    kept: list[ActivitySessionBody]
    proposes: bool
    empty: bool


class SavedBody(BaseModel):
    """The saved disruption, its rule row and its running proposal, null with none."""

    id: int
    revision: int
    rule_row_id: int | None
    proposal_id: int | None


class DeletedBody(BaseModel):
    """The sessions that came back, and those that changed since and stay."""

    restored: int
    kept: int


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
    PlanChangedError,
    DatabaseUnavailableError,
)


def disruption_manager(request: Request) -> DisruptionManager:
    manager = request.app.state.disruption_manager
    if not isinstance(manager, DisruptionManager):
        msg = "DisruptionManager is not configured"
        raise TypeError(msg)
    return manager


DisruptionManagerDep = Annotated[DisruptionManager, Depends(disruption_manager)]
AdjustmentManagerDep = Annotated[AdjustmentManager, Depends(adjustment_manager)]


def _refused(error: Exception) -> HTTPException:
    """The status and the plain sentence of a refused disruption."""
    if isinstance(error, DisruptionOverlapError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, InvalidDisruptionError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    if isinstance(error, DisruptionRefusedError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, DisruptionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    if isinstance(error, PlanChangedError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=CHANGED)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")


def _draft(body: DraftBody, disruption_id: int | None = None) -> Disruption:
    mode = DisruptionMode(body.mode)
    return Disruption(body.starts_on, body.ends_on, mode, disruption_id, body.reason)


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
        lost=[_lost(s) for s in summary.lost],
    )


def _lost(run: RunSession) -> LostRunBody:
    return LostRunBody(on=run.on, **original_body(run).model_dump())


def _saved(
    saved: SavedDisruption, adjustments: AdjustmentManager, tasks: BackgroundTasks
) -> SavedBody:
    """Start Claude's proposal for the weeks near it in the background, if the save stored
    one: the answer comes first."""
    if saved.proposal_row_id is not None:
        tasks.add_task(adjustments.propose_near_disruption, saved.proposal_row_id)
    return SavedBody(
        id=saved.disruption.id or 0,
        revision=saved.disruption.revision,
        rule_row_id=saved.rule_row_id,
        proposal_id=saved.proposal_row_id,
    )


@router.get("/disruptions")
def get_disruptions(manager: DisruptionManagerDep) -> DisruptionsResponse:
    """Every disruption by start date, with its counts and proposal, and the limits."""
    try:
        summaries = manager.summaries()
    except ERRORS as error:
        raise _refused(error) from error
    return DisruptionsResponse(disruptions=[_body(s) for s in summaries], limits=LIMITS)


@router.post("/disruptions/preview")
def preview_disruption(manager: DisruptionManagerDep, body: PreviewRequestBody) -> PreviewBody:
    """What saving the draft would change. It writes nothing and never calls Claude."""
    try:
        preview = manager.preview(_draft(body), body.editing_id)
    except ERRORS as error:
        raise _refused(error) from error
    return PreviewBody(
        changes=[change_body(c) for c in preview.changes],
        kept=[session_body(s) for s in preview.kept],
        proposes=preview.proposes,
        empty=preview.empty,
    )


@router.post("/disruptions", status_code=status.HTTP_201_CREATED)
def add_disruption(
    manager: DisruptionManagerDep,
    adjustments: AdjustmentManagerDep,
    body: DraftBody,
    tasks: BackgroundTasks,
) -> SavedBody:
    """Save a disruption: its rules apply at once with no approval."""
    try:
        saved = manager.add(_draft(body))
    except ERRORS as error:
        raise _refused(error) from error
    return _saved(saved, adjustments, tasks)


@router.put("/disruptions/{disruption_id}")
def edit_disruption(
    manager: DisruptionManagerDep,
    adjustments: AdjustmentManagerDep,
    disruption_id: int,
    body: DraftBody,
    tasks: BackgroundTasks,
) -> SavedBody:
    """Change a disruption: new dates or a new mode put its sessions back, then apply again."""
    try:
        saved = manager.edit(disruption_id, _draft(body, disruption_id))
    except ERRORS as error:
        raise _refused(error) from error
    return _saved(saved, adjustments, tasks)


@router.delete("/disruptions/{disruption_id}")
def delete_disruption(manager: DisruptionManagerDep, disruption_id: int) -> DeletedBody:
    """Delete a disruption that has not started, and put its sessions back. No Claude call."""
    try:
        deleted = manager.delete(disruption_id)
    except ERRORS as error:
        raise _refused(error) from error
    return DeletedBody(restored=deleted.restored, kept=deleted.kept)
