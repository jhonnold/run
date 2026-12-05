from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import DatabaseUnavailableError
from run_app.managers.weekly_review import WeeklyReviewManager

router = APIRouter()


class WeeklyReviewBody(BaseModel):
    """The time of the next weekly review, in UTC, or None when no review will run, and whether
    the review of the latest week waits until the runner approves or rejects the plan that
    waits."""

    next_at: datetime | None
    waiting_for_plan: bool


def weekly_review_manager(request: Request) -> WeeklyReviewManager:
    manager = request.app.state.weekly_review_manager
    if not isinstance(manager, WeeklyReviewManager):
        msg = "WeeklyReviewManager is not configured"
        raise TypeError(msg)
    return manager


@router.get("/weekly-review")
def get_weekly_review(
    manager: Annotated[WeeklyReviewManager, Depends(weekly_review_manager)],
) -> WeeklyReviewBody:
    """When the weekly review runs next. It never calls Claude."""
    try:
        waiting, next_at = manager.waiting_for_plan(), manager.next_review_at()
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    # The manager's time is naive local time, which `astimezone` reads as local.
    return WeeklyReviewBody(
        next_at=None if next_at is None else next_at.astimezone(UTC), waiting_for_plan=waiting
    )
