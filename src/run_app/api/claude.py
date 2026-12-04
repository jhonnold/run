from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import ClaudeUnavailableError, DatabaseUnavailableError
from run_app.managers.claude import ClaudeManager

router = APIRouter()


class ClaudeBody(BaseModel):
    """The login of the Claude CLI on the host. It never holds the account's email or org."""

    logged_in: bool
    method: str | None
    expires_at: datetime | None
    calls_7_days: int


def claude_manager(request: Request) -> ClaudeManager:
    manager = request.app.state.claude_manager
    if not isinstance(manager, ClaudeManager):
        msg = "ClaudeManager is not configured"
        raise TypeError(msg)
    return manager


@router.get("/claude")
def get_claude(manager: Annotated[ClaudeManager, Depends(claude_manager)]) -> ClaudeBody:
    """Whether the Claude CLI has a login, and the calls to Claude in the last 7 days."""
    try:
        found = manager.status()
    except ClaudeUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    login = found.login
    return ClaudeBody(
        logged_in=login.logged_in,
        method=login.method,
        expires_at=login.expires_at,
        calls_7_days=found.calls_7_days,
    )
