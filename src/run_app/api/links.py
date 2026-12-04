from collections.abc import Generator
from contextlib import contextmanager
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.api.activities import ActivitySessionBody, session_body
from run_app.errors import (
    ActivityNotFoundError,
    DatabaseUnavailableError,
    LinkNotChangeableError,
    SessionNotFoundError,
)
from run_app.managers.links import LinkManager
from run_app.models import LinkChoices, LinkPreview, PlanSession, SessionState

router = APIRouter()


class LinkChoiceBody(BaseModel):
    session: ActivitySessionBody
    activity_name: str | None
    """The name of the activity that the session links to now."""


class LinkChoicesBody(BaseModel):
    """The sessions that the activity may link to: those of its type in its week, by date."""

    week_starts_on: date
    current_session_id: int | None
    sessions: list[LinkChoiceBody]


class ActivityMoveBody(BaseModel):
    """An activity whose session changes. No session: it becomes unplanned."""

    garmin_id: int
    name: str
    session: ActivitySessionBody | None


class SessionChangeBody(BaseModel):
    """A session whose link, state or manual flag changes: its state before, and after."""

    before: SessionState
    session: ActivitySessionBody
    activity_name: str | None
    """The name of the activity that the session links to after the change."""


class LinkPreviewBody(BaseModel):
    activities: list[ActivityMoveBody]
    sessions: list[SessionChangeBody]


class MissedSessionsBody(BaseModel):
    """The missed sessions of the active plan, by date."""

    sessions: list[ActivitySessionBody]


class LinkBody(BaseModel):
    """The session to link the activity to by hand. Null removes the link."""

    session_id: int | None


def link_manager(request: Request) -> LinkManager:
    manager = request.app.state.link_manager
    if not isinstance(manager, LinkManager):
        msg = "LinkManager is not configured"
        raise TypeError(msg)
    return manager


LinkManagerDep = Annotated[LinkManager, Depends(link_manager)]


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except ActivityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such activity."
        ) from error
    except SessionNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This session is not in the active plan.",
        ) from error
    except LinkNotChangeableError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error


def _activity_name(session: PlanSession) -> str | None:
    return None if session.activity is None else session.activity.name


def _choices(choices: LinkChoices) -> LinkChoicesBody:
    return LinkChoicesBody(
        week_starts_on=choices.week_starts_on,
        current_session_id=None if choices.current is None else choices.current.id,
        sessions=[
            LinkChoiceBody(session=session_body(s), activity_name=_activity_name(s))
            for s in choices.sessions
        ],
    )


def _preview(preview: LinkPreview) -> LinkPreviewBody:
    return LinkPreviewBody(
        activities=[
            ActivityMoveBody(
                garmin_id=move.activity.garmin_id,
                name=move.activity.name,
                session=None if move.session is None else session_body(move.session),
            )
            for move in preview.activities
        ],
        sessions=[
            SessionChangeBody(
                before=change.before.state,
                session=session_body(change.after),
                activity_name=_activity_name(change.after),
            )
            for change in preview.sessions
        ],
    )


@router.get("/activities/{garmin_id}/link")
def get_link_choices(garmin_id: int, manager: LinkManagerDep) -> LinkChoicesBody:
    """The sessions that the activity may link to; 409 when it is not in the active plan."""
    with _http_errors():
        return _choices(manager.choices(garmin_id))


@router.get("/activities/{garmin_id}/link/preview")
def get_link_preview(
    garmin_id: int, manager: LinkManagerDep, session_id: int | None = None
) -> LinkPreviewBody:
    """What a manual link to the session would change, or with no session a removal. It writes
    nothing."""
    with _http_errors():
        return _preview(manager.preview(garmin_id, session_id))


@router.get("/sessions/missed")
def get_missed_sessions(manager: LinkManagerDep, since: date | None = None) -> MissedSessionsBody:
    """The missed sessions of the active plan on or after `since`, or all of them."""
    with _http_errors():
        return MissedSessionsBody(sessions=[session_body(s) for s in manager.missed(since)])


@router.put("/activities/{garmin_id}/link")
def put_link(garmin_id: int, body: LinkBody, manager: LinkManagerDep) -> LinkPreviewBody:
    """Link the activity by hand to the session, or with null remove its link. Give what it
    changed: every session and activity is linked again at once."""
    with _http_errors():
        return _preview(manager.change(garmin_id, body.session_id))
