from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, SecretStr

from run_app.api.activities import ActivitySessionBody, session_body
from run_app.api.links import (
    ActivityMoveBody,
    LinkBody,
    LinkChoiceBody,
    LinkChoicesBody,
    LinkManagerDep,
    SessionChangeBody,
)
from run_app.errors import (
    DatabaseUnavailableError,
    HevyBusyError,
    HevyKeyRejectedError,
    HevyNotProError,
    HevyRateLimitedError,
    HevySendRefusedError,
    HevyUnavailableError,
    HevyWorkoutNotFoundError,
    LinkNotChangeableError,
    SessionNotFoundError,
)
from run_app.hevy import (
    DoneSet,
    HevyConnection,
    HevyWorkout,
    RoutineStatus,
    WorkoutRead,
    set_load_kg,
)
from run_app.managers.hevy import HevyManager
from run_app.managers.hevy_workouts import HevyWorkoutManager
from run_app.models import EquipmentProfile, SessionState
from run_app.workout_links import WorkoutChoices, WorkoutPreview
from run_app.workouts import ExerciseResult, LiftReview, Outcome

router = APIRouter()


class HevyConnectionResponse(BaseModel):
    """Whether a Hevy key is stored, and when the workouts were last read and why that failed.
    It never holds the key."""

    connected: bool
    connected_at: datetime | None
    workouts_read_at: datetime | None
    workouts_error: str | None


class RoutineStatusResponse(BaseModel):
    """Whether the routine of one lifting session is in Hevy as the session is now."""

    session_id: int
    state: Literal["sent", "waiting", "failed"]
    sent_at: datetime | None
    error: str | None
    retry_at: datetime | None


class HevyRoutinesResponse(BaseModel):
    connected: bool
    routines: list[RoutineStatusResponse]


class HevyKeyRequest(BaseModel):
    api_key: SecretStr


class DoneSetResponse(BaseModel):
    """One set done in Hevy. The weight is in kilograms per implement; null is body weight."""

    kind: str
    reps: int | None
    duration_s: int | None
    weight_kg: float | None


class PlannedResponse(BaseModel):
    sets: int
    reps: int
    """Seconds for a timed exercise."""
    load_kg: float


class ExerciseResultResponse(BaseModel):
    """One exercise, planned against done. `planned` is null for an exercise not in the plan."""

    title: str
    exercise: str | None
    timed: bool
    planned: PlannedResponse | None
    done: list[DoneSetResponse]
    outcome: Outcome


class HevyWorkoutResponse(BaseModel):
    id: str
    title: str
    started_at: datetime
    ended_at: datetime


class LiftReviewResponse(BaseModel):
    """A lifting session with what recorded it: its Hevy workout, its Garmin strength activity
    (see `GET /api/plans`) or a hand mark, and the Hevy workouts of its week with no link."""

    session_id: int
    on: date
    description: str
    state: SessionState
    profile: EquipmentProfile
    workout: HevyWorkoutResponse | None
    garmin_id: int | None
    garmin_duration_s: float | None
    marked_at: datetime | None
    exercises: list[ExerciseResultResponse]
    unlinked: list[HevyWorkoutResponse]


def hevy_manager(request: Request) -> HevyManager:
    manager = request.app.state.hevy_manager
    if not isinstance(manager, HevyManager):
        msg = "HevyManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[HevyManager, Depends(hevy_manager)]


def hevy_workout_manager(request: Request) -> HevyWorkoutManager:
    manager = request.app.state.hevy_workout_manager
    if not isinstance(manager, HevyWorkoutManager):
        msg = "HevyWorkoutManager is not configured"
        raise TypeError(msg)
    return manager


Workouts = Annotated[HevyWorkoutManager, Depends(hevy_workout_manager)]


def _response(connection: HevyConnection, read: WorkoutRead) -> HevyConnectionResponse:
    return HevyConnectionResponse(
        connected=connection.connected,
        connected_at=connection.connected_at,
        workouts_read_at=read.read_at,
        workouts_error=read.error,
    )


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _busy() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Hevy is busy sending. Try again in a minute.",
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database unavailable",
    )


@router.get("/hevy/connection")
def get_connection(manager: Manager, workouts: Workouts) -> HevyConnectionResponse:
    try:
        return _response(manager.status(), workouts.status())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/hevy/connection")
def put_connection(
    body: HevyKeyRequest, manager: Manager, workouts: Workouts
) -> HevyConnectionResponse:
    api_key = body.api_key.get_secret_value().strip()
    if not api_key:
        detail = "Paste the Hevy API key."
        raise _unprocessable(detail)
    if not (api_key.isascii() and api_key.isprintable()) or any(c.isspace() for c in api_key):
        detail = "That does not look like a Hevy API key."  # never echo the key
        raise _unprocessable(detail)
    try:
        return _response(manager.connect(api_key), workouts.status())
    except HevyKeyRejectedError as error:
        detail = f"Hevy rejected this key ({error.status_code}). Check that you copied all of it."
        raise _unprocessable(detail) from error
    except HevyNotProError as error:
        detail = "This Hevy account has no Hevy Pro. The API key needs it."
        raise _unprocessable(detail) from error
    except (HevyUnavailableError, HevyRateLimitedError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Hevy is not reachable. Try again later.",
        ) from error
    except HevyBusyError as error:
        raise _busy() from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


def _routine(status: RoutineStatus) -> RoutineStatusResponse:
    return RoutineStatusResponse(
        session_id=status.session_id,
        state=status.state,
        sent_at=status.sent_at,
        error=status.error,
        retry_at=status.retry_at,
    )


@router.get("/hevy/routines")
def get_routines(manager: Manager) -> HevyRoutinesResponse:
    try:
        connected, routines = manager.routines()
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
    return HevyRoutinesResponse(connected=connected, routines=[_routine(r) for r in routines])


@router.post("/hevy/routines/{session_id}/send", status_code=status.HTTP_202_ACCEPTED)
def send_again(
    session_id: int, manager: Manager, background: BackgroundTasks
) -> HevyRoutinesResponse:
    """Send the routine of the lifting session now, in the background, even with the send job
    off. The answer holds the routines as they are before the send."""
    try:
        manager.send_again(session_id)
        connected, routines = manager.routines()
    except SessionNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This lifting session is not in the plan from today on.",
        ) from error
    except HevySendRefusedError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except HevyBusyError as error:
        raise _busy() from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
    background.add_task(manager.send)
    return HevyRoutinesResponse(connected=connected, routines=[_routine(r) for r in routines])


def _workout(workout: HevyWorkout) -> HevyWorkoutResponse:
    return HevyWorkoutResponse(
        id=workout.id, title=workout.title, started_at=workout.started_at, ended_at=workout.ended_at
    )


def _set(done: DoneSet) -> DoneSetResponse:
    """A done set; its weight is the load per implement, by the one conversion."""
    weight = None if done.weight_kg is None else set_load_kg(done.weight_kg)
    return DoneSetResponse(
        kind=done.kind, reps=done.reps, duration_s=done.duration_s, weight_kg=weight
    )


def _result(result: ExerciseResult) -> ExerciseResultResponse:
    planned = result.planned
    return ExerciseResultResponse(
        title=result.title,
        exercise=None if result.exercise is None else result.exercise.value,
        timed=result.timed,
        planned=None
        if planned is None
        else PlannedResponse(sets=planned.sets, reps=planned.reps, load_kg=planned.load_kg),
        done=[_set(one) for one in result.done],
        outcome=result.outcome,
    )


def _review(review: LiftReview) -> LiftReviewResponse:
    lift = review.lift
    return LiftReviewResponse(
        session_id=lift.id or 0,
        on=lift.on,
        description=lift.description,
        state=lift.state,
        profile=lift.profile,
        workout=None if review.workout is None else _workout(review.workout),
        garmin_id=None if lift.activity is None else lift.activity.garmin_id,
        garmin_duration_s=None if lift.activity is None else lift.activity.duration_s,
        marked_at=None if lift.mark is None else lift.mark.at,
        exercises=[_result(r) for r in review.results],
        unlinked=[_workout(w) for w in review.unlinked],
    )


@router.get("/hevy/lifts/{session_id}")
def get_lift(session_id: int, workouts: Workouts) -> LiftReviewResponse:
    """The lifting session's planned and done sets. Hevy is not called."""
    try:
        return _review(workouts.review(session_id))
    except SessionNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This lifting session is not in the plan any more.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


class WorkoutMoveBody(BaseModel):
    """A Hevy workout whose lifting session changes. No session: it becomes unplanned."""

    id: str
    title: str
    session: ActivitySessionBody | None


class WorkoutPreviewBody(BaseModel):
    """What a change of the link of a Hevy workout does, as the preview of an activity's link."""

    workouts: list[WorkoutMoveBody]
    activities: list[ActivityMoveBody]
    sessions: list[SessionChangeBody]


@contextmanager
def _link_errors() -> Generator[None]:
    try:
        yield
    except HevyWorkoutNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such Hevy workout."
        ) from error
    except SessionNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This session is not in the active plan.",
        ) from error
    except LinkNotChangeableError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


def _workout_choices(choices: WorkoutChoices) -> LinkChoicesBody:
    """The choices as an activity's: `activity_name` is the title of the lift's Hevy workout."""
    return LinkChoicesBody(
        week_starts_on=choices.week_starts_on,
        current_session_id=None if choices.current is None else choices.current.id,
        sessions=[
            LinkChoiceBody(
                session=session_body(lift),
                activity_name=None
                if lift.hevy_workout_id is None
                else choices.titles.get(lift.hevy_workout_id),
            )
            for lift in choices.lifts
        ],
    )


def _workout_preview(preview: WorkoutPreview) -> WorkoutPreviewBody:
    return WorkoutPreviewBody(
        workouts=[
            WorkoutMoveBody(
                id=move.workout.id,
                title=move.workout.title,
                session=None if move.session is None else session_body(move.session),
            )
            for move in preview.workouts
        ],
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
                activity_name=None if change.after.activity is None else change.after.activity.name,
            )
            for change in preview.sessions
        ],
    )


@router.get("/hevy/workouts/{workout_id}/link")
def get_workout_link_choices(workout_id: str, manager: LinkManagerDep) -> LinkChoicesBody:
    """The lifting sessions that the Hevy workout may link to; 409 when it is not in the active
    plan."""
    with _link_errors():
        return _workout_choices(manager.workout_choices(workout_id))


@router.get("/hevy/workouts/{workout_id}/link/preview")
def get_workout_link_preview(
    workout_id: str, manager: LinkManagerDep, session_id: int | None = None
) -> WorkoutPreviewBody:
    """What a manual link to the lifting session would change, or with no session a removal. It
    writes nothing."""
    with _link_errors():
        return _workout_preview(manager.preview_workout(workout_id, session_id))


@router.put("/hevy/workouts/{workout_id}/link")
def put_workout_link(
    workout_id: str, body: LinkBody, manager: LinkManagerDep
) -> WorkoutPreviewBody:
    """Link the Hevy workout by hand to the lifting session, or with null remove its link. Give
    what it changed. A manual link stays through later reads and links."""
    with _link_errors():
        return _workout_preview(manager.change_workout(workout_id, body.session_id))
