from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app.api.plans import PlansBody, plans_body
from run_app.errors import (
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    DatabaseUnavailableError,
    InvalidHandMarkError,
    LiftNotChangeableError,
    LiftRebuildFailedError,
    MissingPlanInputError,
    SessionNotFoundError,
)
from run_app.managers.lifts import MAX_MARK_MIN, LiftManager
from run_app.managers.plans import NOT_LOGGED_IN
from run_app.models import EquipmentProfile

router = APIRouter()


class ProfileBody(BaseModel):
    profile: EquipmentProfile


class HandMarkBody(BaseModel):
    """The duration of the lifting session, in whole minutes."""

    minutes: int = Field(ge=1, le=MAX_MARK_MIN)


def lift_manager(request: Request) -> LiftManager:
    manager = request.app.state.lift_manager
    if not isinstance(manager, LiftManager):
        msg = "LiftManager is not configured"
        raise TypeError(msg)
    return manager


LiftManagerDep = Annotated[LiftManager, Depends(lift_manager)]


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except SessionNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No lifting session has this id."
        ) from error
    except InvalidHandMarkError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except (LiftNotChangeableError, LiftRebuildFailedError, MissingPlanInputError) as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except ClaudeNotLoggedInError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=NOT_LOGGED_IN
        ) from error
    except ClaudeUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error


@router.put("/lifting-sessions/{session_id}/profile")
def put_profile(session_id: int, body: ProfileBody, manager: LiftManagerDep) -> PlansBody:
    """Switch the session to the equipment profile. Claude rebuilds its exercises, which takes
    seconds; 409 when no rebuilt session passes, and the session stays as it was."""
    with _http_errors():
        plans = manager.switch_profile(session_id, body.profile)
    return plans_body(plans)


@router.post("/lifting-sessions/{session_id}/mark")
def post_mark(session_id: int, body: HandMarkBody, manager: LiftManagerDep) -> PlansBody:
    """Mark a planned lifting session of the active plan completed, with its duration."""
    with _http_errors():
        plans = manager.mark(session_id, body.minutes)
    return plans_body(plans)


@router.delete("/lifting-sessions/{session_id}/mark")
def delete_mark(session_id: int, manager: LiftManagerDep) -> PlansBody:
    """Undo the hand mark: the session is planned again."""
    with _http_errors():
        plans = manager.unmark(session_id)
    return plans_body(plans)


@contextmanager
def _mobility_errors() -> Generator[None]:
    with _http_errors():
        try:
            yield
        except SessionNotFoundError as error:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No mobility session has this id."
            ) from error


@router.post("/mobility-sessions/{session_id}/mark")
def post_mobility_mark(session_id: int, manager: LiftManagerDep) -> PlansBody:
    """Mark a mobility session of the active plan done, with its planned minutes."""
    with _mobility_errors():
        plans = manager.mark_mobility(session_id)
    return plans_body(plans)


@router.delete("/mobility-sessions/{session_id}/mark")
def delete_mobility_mark(session_id: int, manager: LiftManagerDep) -> PlansBody:
    """Undo the hand mark of a mobility session."""
    with _mobility_errors():
        plans = manager.unmark_mobility(session_id)
    return plans_body(plans)
