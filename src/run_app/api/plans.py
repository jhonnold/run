from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import (
    BuildInProgressError,
    DatabaseUnavailableError,
    InvalidEventError,
    MissingPlanInputError,
)
from run_app.managers.plans import PlanManager
from run_app.models import BuildState, Event, Guardrail, PlanBuild

router = APIRouter()


class EventBody(BaseModel):
    """A goal event: its name, distance, date and goal time. The server checks the limits."""

    name: str
    distance_m: float
    run_on: date
    goal_s: float


class FailureBody(BaseModel):
    guardrail: Guardrail
    detail: str
    week: int | None


class BuildTryBody(BaseModel):
    """A failed try of a build and the rules that its proposal broke."""

    number: int
    failures: list[FailureBody]


class PlanBuildBody(BaseModel):
    """A plan build. `tries` lists the failed tries; a ready build has the pending plan's id."""

    id: int
    event: EventBody
    state: BuildState
    tries: list[BuildTryBody]
    error: str | None
    plan_id: int | None
    started_at: datetime
    finished_at: datetime | None


def plan_manager(request: Request) -> PlanManager:
    manager = request.app.state.plan_manager
    if not isinstance(manager, PlanManager):
        msg = "PlanManager is not configured"
        raise TypeError(msg)
    return manager


PlanManagerDep = Annotated[PlanManager, Depends(plan_manager)]


def _build_body(build: PlanBuild) -> PlanBuildBody:
    event = build.event
    return PlanBuildBody(
        id=build.id,
        event=EventBody(
            name=event.name, distance_m=event.distance_m, run_on=event.run_on, goal_s=event.goal_s
        ),
        state=build.state,
        tries=[
            BuildTryBody(
                number=t.number,
                failures=[
                    FailureBody(guardrail=f.guardrail, detail=f.detail, week=f.week)
                    for f in t.failures
                ],
            )
            for t in build.tries
        ],
        error=build.error,
        plan_id=build.plan_id,
        started_at=build.started_at,
        finished_at=build.finished_at,
    )


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except InvalidEventError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except MissingPlanInputError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except BuildInProgressError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A plan build is already running."
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error


@router.post("/plan-builds", status_code=status.HTTP_202_ACCEPTED)
def post_plan_build(
    body: EventBody, manager: PlanManagerDep, tasks: BackgroundTasks
) -> PlanBuildBody:
    """Start a plan build for the event. It runs in the background; poll the latest build."""
    with _http_errors():
        build = manager.start(Event(body.name, body.distance_m, body.run_on, body.goal_s))
    tasks.add_task(manager.run, build.id)
    return _build_body(build)


@router.get("/plan-builds/latest")
def get_latest_plan_build(manager: PlanManagerDep) -> PlanBuildBody | None:
    """The latest plan build, or null before the first one."""
    with _http_errors():
        build = manager.latest_build()
    return None if build is None else _build_body(build)
