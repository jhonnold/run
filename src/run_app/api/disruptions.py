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
from run_app.managers.carry import CarryManager
from run_app.managers.disruptions import CHANGED, DisruptionManager
from run_app.models import (
    Adjustment,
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


class CarriedRunBody(OriginalRunBody):
    """The run that the runner carried over: the day on which it is run, the day that it comes
    from, and its row in the adjustment log, which can undo it."""

    on: date
    carried_from: date
    adjustment_id: int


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
    can_carry: bool
    """Whether the runner can still carry one of them over."""
    carried: CarriedRunBody | None
    """Its carried run, null with none."""


class DisruptionLimitsBody(BaseModel):
    max_days: int
    max_ahead_days: int
    reason_max: int
    reduced_run_max_min: int
    proposal_min_days: int
    nearby_weeks: int
    carry_days: int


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


class CarryOptionBody(BaseModel):
    """A run that the disruption took, and the easy runs that it can take the place of. With
    none, `reason` says why."""

    run: LostRunBody
    targets: list[ActivitySessionBody]
    reason: str | None


class CarryOptionsBody(BaseModel):
    """What the runner can carry over. With no run, `reason` says why."""

    runs: list[CarryOptionBody]
    reason: str | None


class CarryBody(BaseModel):
    """The run to carry, by the day that the disruption took it from, and the easy run that it
    takes the place of."""

    lost_on: date
    session_id: int


class CarryPreviewBody(BaseModel):
    """The easy run before and the carried run after, what to know first, and the run distance of
    that calendar week before and after."""

    change: AdjustmentChangeBody
    warnings: list[str]
    week_starts_on: date
    before_m: float
    after_m: float


class SavedCarryBody(BaseModel):
    """The row of the carry in the adjustment log."""

    adjustment_id: int


LIMITS = DisruptionLimitsBody(
    max_days=guardrail_limits.DISRUPTION_MAX_DAYS,
    max_ahead_days=guardrail_limits.DISRUPTION_MAX_AHEAD_DAYS,
    reason_max=guardrail_limits.DISRUPTION_REASON_MAX,
    reduced_run_max_min=guardrail_limits.REDUCED_RUN_MAX_MIN,
    proposal_min_days=guardrail_limits.DISRUPTION_PROPOSAL_MIN_DAYS,
    nearby_weeks=guardrail_limits.DISRUPTION_NEARBY_WEEKS,
    carry_days=guardrail_limits.DISRUPTION_CARRY_DAYS,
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


def carry_manager(request: Request) -> CarryManager:
    manager = request.app.state.carry_manager
    if not isinstance(manager, CarryManager):
        msg = "CarryManager is not configured"
        raise TypeError(msg)
    return manager


CarryManagerDep = Annotated[CarryManager, Depends(carry_manager)]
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
        can_carry=summary.can_carry,
        carried=None if summary.carried is None else _carried(summary.carried),
    )


def _carried(row: Adjustment) -> CarriedRunBody | None:
    run = row.changes[0].after
    if not isinstance(run, RunSession) or run.carried_from is None:
        return None
    return CarriedRunBody(
        on=run.on,
        carried_from=run.carried_from,
        adjustment_id=row.id,
        run_type=run.run_type,
        distance_m=run.distance_m,
        pace_zone=run.pace_zone,
        description=run.description,
        steps=original_body(run).steps,
    )


def _lost(run: RunSession) -> LostRunBody:
    return LostRunBody(
        on=run.on,
        run_type=run.run_type,
        distance_m=run.distance_m,
        pace_zone=run.pace_zone,
        description=run.description,
        steps=original_body(run).steps,
    )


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


@router.get("/disruptions/{disruption_id}/carry")
def get_carry_options(manager: CarryManagerDep, disruption_id: int) -> CarryOptionsBody:
    """The runs that the disruption took, each with the days that can take it now."""
    try:
        options = manager.options(disruption_id)
    except ERRORS as error:
        raise _refused(error) from error
    return CarryOptionsBody(
        runs=[
            CarryOptionBody(
                run=_lost(o.run), targets=[session_body(t) for t in o.targets], reason=o.reason
            )
            for o in options.runs
        ],
        reason=options.reason,
    )


@router.post("/disruptions/{disruption_id}/carry/preview")
def preview_carry(
    manager: CarryManagerDep, disruption_id: int, body: CarryBody
) -> CarryPreviewBody:
    """What the carry would change, with its warnings. It writes nothing."""
    try:
        preview = manager.preview(disruption_id, body.lost_on, body.session_id)
    except ERRORS as error:
        raise _refused(error) from error
    return CarryPreviewBody(
        change=change_body(preview.change),
        warnings=list(preview.warnings),
        week_starts_on=preview.week_starts_on,
        before_m=preview.before_m,
        after_m=preview.after_m,
    )


@router.post("/disruptions/{disruption_id}/carry", status_code=status.HTTP_201_CREATED)
def carry_run(manager: CarryManagerDep, disruption_id: int, body: CarryBody) -> SavedCarryBody:
    """Carry a run over: it applies at once with no approval and no Claude call."""
    try:
        adjustment_id = manager.carry(disruption_id, body.lost_on, body.session_id)
    except ERRORS as error:
        raise _refused(error) from error
    return SavedCarryBody(adjustment_id=adjustment_id)
