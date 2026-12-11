from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import (
    DatabaseUnavailableError,
    NextWeekNotFoundError,
    NextWeekNotWaitingError,
    PlanChangedError,
)
from run_app.managers.weekly_review import WeeklyReviewManager
from run_app.models import (
    LiftingSession,
    NextWeek,
    NextWeekPreview,
    NextWeekStatus,
    PaceZoneName,
    RunSession,
    RunType,
)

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


def weekly_review_job_on(request: Request) -> bool:
    return request.app.state.weekly_review_job_on is True


@router.get("/weekly-review")
def get_weekly_review(
    manager: Annotated[WeeklyReviewManager, Depends(weekly_review_manager)],
    job_on: Annotated[bool, Depends(weekly_review_job_on)],
) -> WeeklyReviewBody:
    """When the weekly review runs next: never with the job off. It never calls Claude."""
    try:
        waiting, next_at = manager.waiting_for_plan(), manager.next_review_at()
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    # The manager's time is naive local time, which `astimezone` reads as local.
    return WeeklyReviewBody(
        next_at=None if next_at is None or not job_on else next_at.astimezone(UTC),
        waiting_for_plan=waiting,
    )


class TrendWeekBody(BaseModel):
    monday: date
    vdot: float | None
    runs: int


class TrendBody(BaseModel):
    """The fitness trend: `vdot` is null with too few runs, and `step` is 0 with no step."""

    current_vdot: float
    vdot: float | None
    step: float
    runs: int
    run_weeks: int
    weeks: list[TrendWeekBody]
    easy_faster_s_per_km: float | None
    threshold_faster_s_per_km: float | None


class ZoneChangeBody(BaseModel):
    name: PaceZoneName
    slow_s_per_km: float
    fast_s_per_km: float
    next_slow_s_per_km: float
    next_fast_s_per_km: float


class PredictionChangeBody(BaseModel):
    """The centre of the predicted range of a race distance, before and after the step."""

    distance_m: float
    time_s: float
    next_time_s: float


class LastWeekBody(BaseModel):
    """The score of the reviewed week: distances in meters."""

    planned_m: float
    done_m: float | None
    sessions: int | None
    completed: int | None


class WeekSessionBody(BaseModel):
    """A session of the proposed week. A lift has no run type, distance or pace zone."""

    on: date
    kind: Literal["run", "lift"]
    run_type: RunType | None
    distance_m: float | None
    pace_zone: PaceZoneName | None
    description: str


class NextWeekBody(BaseModel):
    """A next week proposal of the weekly review. `starts_on` is the day from which it holds,
    `sessions` the count of sessions and `weeks` the plan weeks that its approval adds."""

    id: int
    status: NextWeekStatus
    starts_on: date
    reason: str
    sessions: int
    weeks: list[int]
    vdot: float
    next_vdot: float
    trend: TrendBody | None
    zones: list[ZoneChangeBody]
    predictions: list[PredictionChangeBody]
    last_week: LastWeekBody | None
    week: list[WeekSessionBody]


WeeklyReviewManagerDep = Annotated[WeeklyReviewManager, Depends(weekly_review_manager)]


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except NextWeekNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such next week proposal."
        ) from error
    except NextWeekNotWaitingError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This proposal no longer waits: it was approved, kept or expired.",
        ) from error
    except PlanChangedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The plan changed since the weekly review. Nothing changed.",
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error


def _body(manager: WeeklyReviewManager, next_week: NextWeek) -> NextWeekBody | None:
    preview = manager.preview(next_week)
    return None if preview is None else _preview_body(preview)


def _preview_body(preview: NextWeekPreview) -> NextWeekBody:
    next_week, trend = preview.next_week, preview.next_week.trend
    added = next_week.change.added
    weeks = sorted({w.number for w in added.weeks}) if added.weeks else []
    if not weeks and next_week.change.detail_through is not None:
        first = next_week.change.first_week or next_week.change.detail_through
        weeks = list(range(first, next_week.change.detail_through + 1))
    return NextWeekBody(
        id=next_week.adjustment_id,
        status=next_week.status,
        starts_on=next_week.starts_on,
        reason=next_week.reason,
        sessions=len(added.sessions) + len(added.lifts),
        weeks=weeks,
        vdot=preview.before.vdot,
        next_vdot=preview.after.vdot,
        trend=None
        if trend is None
        else TrendBody(
            current_vdot=trend.current_vdot,
            vdot=trend.vdot,
            step=trend.step,
            runs=trend.runs,
            run_weeks=trend.run_weeks,
            weeks=[TrendWeekBody(monday=w.monday, vdot=w.vdot, runs=w.runs) for w in trend.weeks],
            easy_faster_s_per_km=trend.easy_faster_s_per_km,
            threshold_faster_s_per_km=trend.threshold_faster_s_per_km,
        ),
        zones=[
            ZoneChangeBody(
                name=now.name,
                slow_s_per_km=now.slow_s_per_km,
                fast_s_per_km=now.fast_s_per_km,
                next_slow_s_per_km=then.slow_s_per_km,
                next_fast_s_per_km=then.fast_s_per_km,
            )
            for now, then in zip(preview.before.zones, preview.after.zones, strict=True)
        ],
        predictions=[
            PredictionChangeBody(
                distance_m=p.distance_m, time_s=p.before.time_s, next_time_s=p.after.time_s
            )
            for p in preview.predictions
        ],
        last_week=None
        if preview.facts is None
        else LastWeekBody(
            planned_m=preview.facts.planned_m,
            done_m=preview.facts.done_m,
            sessions=preview.facts.sessions,
            completed=preview.facts.completed,
        ),
        week=[_session_body(s) for s in preview.sessions],
    )


def _session_body(session: RunSession | LiftingSession) -> WeekSessionBody:
    if isinstance(session, RunSession):
        return WeekSessionBody(
            on=session.on,
            kind="run",
            run_type=session.run_type,
            distance_m=session.distance_m,
            pace_zone=session.pace_zone,
            description=session.description,
        )
    return WeekSessionBody(
        on=session.on,
        kind="lift",
        run_type=None,
        distance_m=None,
        pace_zone=None,
        description=session.description,
    )


@router.get("/next-week")
def get_next_week(manager: WeeklyReviewManagerDep) -> NextWeekBody | None:
    """The next week proposal that waits for approval. Null with none."""
    with _http_errors():
        waiting = manager.waiting()
        return None if waiting is None else _body(manager, waiting)


@router.post("/next-week/{proposal_id}/approve")
def approve_next_week(proposal_id: int, manager: WeeklyReviewManagerDep) -> NextWeekBody | None:
    """Write the proposal to the plan and take its trend step."""
    with _http_errors():
        return _body(manager, manager.approve(proposal_id))


@router.post("/next-week/{proposal_id}/decline")
def decline_next_week(proposal_id: int, manager: WeeklyReviewManagerDep) -> NextWeekBody | None:
    """Keep the current plan: the proposal ends and nothing changes."""
    with _http_errors():
        return _body(manager, manager.decline(proposal_id))
