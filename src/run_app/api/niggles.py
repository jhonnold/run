from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app import guardrail_limits
from run_app.api.activities import ActivitySessionBody, session_body
from run_app.api.adjustments import AdjustmentChangeBody, change_body
from run_app.errors import (
    DatabaseUnavailableError,
    InvalidNiggleError,
    NiggleNotFoundError,
    NiggleRefusedError,
)
from run_app.lifting import exercise_name
from run_app.managers.niggles import NiggleManager
from run_app.models import BodyPart, ExerciseKey, Niggle, SavedNiggle, Side
from run_app.niggles import limit_lines, name

router = APIRouter()

BodyPartName = Literal[
    "foot", "ankle", "achilles", "calf", "shin", "knee", "hamstring", "quad", "hip", "back"
]
SideName = Literal["left", "right", "both"]


class NiggleBody(BaseModel):
    """A niggle: `resolved_on` is null while it is open, and `days` count from its start to its
    resolve, or to today while it is open. `limits` are its own limit lines."""

    id: int
    name: str
    body_part: BodyPartName
    side: SideName
    severity: int
    starts_on: date
    resolved_on: date | None
    days: int
    limits: list[str]


class NiggleExercisesBody(BaseModel):
    body_part: BodyPartName
    names: list[str]
    """The lifting exercises that a niggle of the body part rules out, in catalog order."""


class NiggleLimitsBody(BaseModel):
    severity_max: int
    hard_severity: int
    """From this severity, no hard session, and each run lasts at most `severe_run_max_min`."""
    long_run_max_min: int
    severe_run_max_min: int
    backdate_days: int
    words: list[str]
    exercises: list[NiggleExercisesBody]


class NigglesResponse(BaseModel):
    """Every niggle, open and resolved, newest first, and the limits."""

    niggles: list[NiggleBody]
    limits: NiggleLimitsBody


class DraftBody(BaseModel):
    body_part: BodyPartName
    side: SideName
    severity: int = Field(ge=1, le=guardrail_limits.NIGGLE_SEVERITY_MAX)
    starts_on: date


class PreviewRequestBody(DraftBody):
    """The draft, and the id of the niggle whose severity it changes, if any."""

    editing_id: int | None = None


class SeverityBody(BaseModel):
    severity: int = Field(ge=1, le=guardrail_limits.NIGGLE_SEVERITY_MAX)


class PreviewBody(BaseModel):
    """The limits of the open niggles with the draft, each session change a save would make,
    the sessions that break the limits and stay, and whether nothing changes or stays."""

    limits: list[str]
    changes: list[AdjustmentChangeBody]
    kept: list[ActivitySessionBody]
    empty: bool


class SavedBody(BaseModel):
    """The saved niggle, and the log row of its rule changes, null with no change."""

    niggle: NiggleBody
    rule_row_id: int | None


def _catalog(keys: frozenset[ExerciseKey]) -> list[str]:
    return [exercise_name(k) for k in ExerciseKey if k in keys]


LIMITS = NiggleLimitsBody(
    severity_max=guardrail_limits.NIGGLE_SEVERITY_MAX,
    hard_severity=guardrail_limits.NIGGLE_HARD_SEVERITY,
    long_run_max_min=guardrail_limits.NIGGLE_LONG_RUN_MAX_MIN,
    severe_run_max_min=guardrail_limits.NIGGLE_SEVERE_RUN_MAX_MIN,
    backdate_days=guardrail_limits.NIGGLE_BACKDATE_DAYS,
    words=list(guardrail_limits.NIGGLE_WORDS),
    exercises=[
        NiggleExercisesBody(body_part=part.value, names=_catalog(keys))
        for part, keys in guardrail_limits.NIGGLE_EXERCISES.items()
    ],
)
NOT_FOUND = "No such niggle."
ERRORS = (InvalidNiggleError, NiggleRefusedError, NiggleNotFoundError, DatabaseUnavailableError)


def niggle_manager(request: Request) -> NiggleManager:
    manager = request.app.state.niggle_manager
    if not isinstance(manager, NiggleManager):
        msg = "NiggleManager is not configured"
        raise TypeError(msg)
    return manager


NiggleManagerDep = Annotated[NiggleManager, Depends(niggle_manager)]


def _refused(error: Exception) -> HTTPException:
    """The status and the plain sentence of a refused niggle."""
    if isinstance(error, InvalidNiggleError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    if isinstance(error, NiggleRefusedError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, NiggleNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")


def _draft(body: DraftBody) -> Niggle:
    return Niggle(body.starts_on, BodyPart(body.body_part), Side(body.side), body.severity)


def _body(manager: NiggleManager, niggle: Niggle) -> NiggleBody:
    return NiggleBody(
        id=niggle.id or 0,
        name=name(niggle),
        body_part=niggle.body_part.value,
        side=niggle.side.value,
        severity=niggle.severity,
        starts_on=niggle.starts_on,
        resolved_on=niggle.resolved_on,
        days=manager.days(niggle),
        limits=list(limit_lines((niggle,))),
    )


def _saved(manager: NiggleManager, saved: SavedNiggle) -> SavedBody:
    return SavedBody(niggle=_body(manager, saved.niggle), rule_row_id=saved.rule_row_id)


@router.get("/niggles")
def get_niggles(manager: NiggleManagerDep) -> NigglesResponse:
    """Every niggle, newest first, with its day count and limits, and the limit values."""
    try:
        niggles = [_body(manager, n) for n in manager.list()]
    except ERRORS as error:
        raise _refused(error) from error
    return NigglesResponse(niggles=niggles, limits=LIMITS)


@router.post("/niggles/preview")
def preview_niggle(manager: NiggleManagerDep, body: PreviewRequestBody) -> PreviewBody:
    """What saving the draft would change. It writes nothing and never calls Claude."""
    try:
        preview = manager.preview(_draft(body), body.editing_id)
    except ERRORS as error:
        raise _refused(error) from error
    return PreviewBody(
        limits=list(preview.limits),
        changes=[change_body(c) for c in preview.changes],
        kept=[session_body(s) for s in preview.kept],
        empty=preview.empty,
    )


@router.post("/niggles", status_code=status.HTTP_201_CREATED)
def add_niggle(manager: NiggleManagerDep, body: DraftBody) -> SavedBody:
    """Log a niggle: its limits apply at once from today on, by rule with no approval and no
    Claude call."""
    try:
        return _saved(manager, manager.add(_draft(body)))
    except ERRORS as error:
        raise _refused(error) from error


@router.put("/niggles/{niggle_id}")
def update_niggle(manager: NiggleManagerDep, niggle_id: int, body: SeverityBody) -> SavedBody:
    """Change the severity of an open niggle. The limits apply again from today on; a lower
    severity puts no session back."""
    try:
        return _saved(manager, manager.update(niggle_id, body.severity))
    except ERRORS as error:
        raise _refused(error) from error


@router.post("/niggles/{niggle_id}/resolve")
def resolve_niggle(manager: NiggleManagerDep, niggle_id: int) -> NiggleBody:
    """Mark an open niggle resolved today. No session changes."""
    try:
        return _body(manager, manager.resolve(niggle_id))
    except ERRORS as error:
        raise _refused(error) from error
