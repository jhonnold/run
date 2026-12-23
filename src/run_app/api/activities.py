from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.api.pace_zones import PaceZoneBody
from run_app.errors import (
    ActivityNotFoundError,
    DatabaseUnavailableError,
    GarminNotConnectedError,
    LapMatchingError,
    SyncInProgressError,
)
from run_app.managers.efforts import EFFORT_METERS
from run_app.managers.review import ReviewManager
from run_app.managers.sync import SyncManager
from run_app.models import (
    Activity,
    ChartPoint,
    EffortDistance,
    HrZoneTime,
    LapSteps,
    LiftingSession,
    ListedActivity,
    PaceZoneName,
    RepScore,
    Route,
    RunEffort,
    RunReview,
    RunSession,
    RunType,
    SessionState,
    Split,
    SyncStatus,
)

router = APIRouter()


class ActivityResponse(BaseModel):
    garmin_id: int
    type: Literal["run", "strength"]
    name: str
    started_at: datetime
    """Local time where the activity took place, with no offset."""
    duration_s: float
    distance_m: float | None
    average_hr: int | None


class ActivitySessionBody(BaseModel):
    """The session that an activity links to. A lifting session has no run type or distance."""

    id: int | None
    on: date
    kind: Literal["run", "lift"]
    run_type: RunType | None
    description: str
    distance_m: float | None
    state: SessionState
    manual_link: bool
    """The runner set the link by hand."""


class ListedActivityResponse(ActivityResponse):
    thumbnail: list[tuple[float, float]] | None
    """About 48 [latitude, longitude] points along the route. None before the file is read."""
    session: ActivitySessionBody | None
    """The linked session: in the active plan, else in the replaced plan approved last."""
    unplanned: bool
    """No session links to the activity, and it started on or after the first plan day."""


class ActivitiesResponse(BaseModel):
    activities: list[ListedActivityResponse]


class RepScoreBody(BaseModel):
    verdict: Literal["in_zone", "fast", "slow"]
    off_s_per_km: float
    """The distance to the nearer bound of the zone. 0 in the zone."""


class LapResponse(BaseModel):
    name: str
    distance_m: float
    timer_s: float
    average_hr: int | None
    score: RepScoreBody | None
    """Only for a rep of an activity linked to a hard session."""


class SplitResponse(BaseModel):
    distance_m: float
    timer_s: float
    average_hr: int | None
    elevation_change_m: float | None


class TotalsResponse(BaseModel):
    max_hr: int | None
    ascent_m: float | None
    cadence_spm: int | None


class RouteResponse(BaseModel):
    points: list[tuple[float, float, int]]
    """Latitude, longitude and pace band (0 slow, 1 middle, 2 fast) of each point in order."""
    pace_bounds_s_per_m: tuple[float, float] | None
    """The paces between the bands, faster first. None means an even pace: one band."""


class HrZoneResponse(BaseModel):
    zone: int
    floor_bpm: int | None
    """None for zone 1, which holds every heart rate below zone 2."""
    ceiling_bpm: int | None
    """None for zone 5."""
    time_s: int


class ReviewStepBody(BaseModel):
    kind: Literal["warmup", "rep", "recovery", "cooldown"]
    name: str
    planned_m: float
    zone: PaceZoneName
    laps: list[int]
    """The positions of its laps in `laps`, from 0."""
    distance_m: float
    timer_s: float
    average_hr: int | None
    score: RepScoreBody | None
    """Only for a rep, with pace zones."""


class LapStepsBody(BaseModel):
    match: Literal["automatic", "manual", "none"]
    """Manual: the runner matched the laps. None: the laps clearly do not fit the steps, and no
    step has laps."""
    steps: list[ReviewStepBody]
    matching: list[int]
    """The step of each lap from the split nearest the steps, also with no match. Empty with
    fewer laps than steps."""


class RunEffortBody(BaseModel):
    distance: EffortDistance
    distance_m: float
    elapsed_s: float
    """The elapsed time over the distance, pauses included."""
    excluded: bool
    """The runner left it out of the records."""
    rank: int | None
    """Its place in the top 10 of the distance. None outside it, or when excluded."""


class RunReviewResponse(BaseModel):
    activity: ActivityResponse
    file: Literal["read", "none", "unavailable"]
    """Whether the laps could be read from the activity file. Unavailable tries again later."""
    totals: TotalsResponse | None
    laps: list[LapResponse]
    splits: list[SplitResponse]
    km_splits: list[SplitResponse]
    route: RouteResponse | None
    """None when the activity file holds no GPS positions."""
    chart: list[tuple[float, float | None, int | None, float | None]]
    """Distance in meters, pace in seconds per meter, heart rate and altitude in meters."""
    hr_zones: list[HrZoneResponse] | None
    """The time in each heart rate zone. None with no heart rate or no zones from Garmin."""
    session: ActivitySessionBody | None
    """The linked session: in the active plan, else in the replaced plan approved last."""
    unplanned: bool
    """No session links to the activity, and it started on or after the first plan day."""
    rep_zone: PaceZoneBody | None
    """The pace zone that the reps are scored against. None when no lap has a score."""
    linkable: bool
    """The activity is in a week of the active plan, so the runner can change its link."""
    lap_steps: LapStepsBody | None
    """The laps matched to the steps of a linked hard session. None for a run with no steps, or
    laps from a workout on the watch."""
    efforts: list[RunEffortBody]
    """The best efforts of the run, shortest distance first. Empty with no GPS track, or before
    the run is scanned."""


class SyncStatusResponse(BaseModel):
    last_synced_at: datetime | None
    last_attempt_at: datetime | None
    failed: bool
    error: str | None
    next_sync_at: datetime | None


def sync_manager(request: Request) -> SyncManager:
    manager = request.app.state.sync_manager
    if not isinstance(manager, SyncManager):
        msg = "SyncManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[SyncManager, Depends(sync_manager)]


def review_manager(request: Request) -> ReviewManager:
    manager = request.app.state.review_manager
    if not isinstance(manager, ReviewManager):
        msg = "ReviewManager is not configured"
        raise TypeError(msg)
    return manager


Reviews = Annotated[ReviewManager, Depends(review_manager)]


def activity_response(activity: Activity) -> ActivityResponse:
    return ActivityResponse(
        garmin_id=activity.garmin_id,
        type=activity.type.value,
        name=activity.name,
        started_at=activity.started_at_local,
        duration_s=activity.duration_s,
        distance_m=activity.distance_m,
        average_hr=activity.average_hr,
    )


def _session_body(session: RunSession | LiftingSession | None) -> ActivitySessionBody | None:
    return None if session is None else session_body(session)


def session_body(session: RunSession | LiftingSession) -> ActivitySessionBody:
    run = session if isinstance(session, RunSession) else None
    return ActivitySessionBody(
        id=session.id,
        on=session.on,
        kind="lift" if run is None else "run",
        run_type=None if run is None else run.run_type,
        description=session.description,
        distance_m=None if run is None else run.distance_m,
        state=session.state,
        manual_link=session.manual_link,
    )


def _listed(listed: ListedActivity) -> ListedActivityResponse:
    activity = listed.activity
    thumbnail = listed.thumbnail
    return ListedActivityResponse(
        garmin_id=activity.garmin_id,
        type=activity.type.value,
        name=activity.name,
        started_at=activity.started_at_local,
        duration_s=activity.duration_s,
        distance_m=activity.distance_m,
        average_hr=activity.average_hr,
        thumbnail=[(round(p.lat, 5), round(p.lon, 5)) for p in thumbnail]
        if thumbnail is not None
        else None,
        session=_session_body(listed.session),
        unplanned=listed.unplanned,
    )


def _review(review: RunReview) -> RunReviewResponse:
    totals = review.totals
    return RunReviewResponse(
        activity=activity_response(review.activity),
        file=review.file.value,
        totals=TotalsResponse(
            max_hr=totals.max_hr,
            ascent_m=totals.ascent_m,
            cadence_spm=totals.cadence_spm,
        )
        if totals is not None
        else None,
        laps=[
            LapResponse(
                name=lap.name,
                distance_m=lap.distance_m,
                timer_s=lap.timer_s,
                average_hr=lap.average_hr,
                score=_score(lap.score),
            )
            for lap in review.laps
        ],
        splits=[_split(split) for split in review.splits],
        km_splits=[_split(split) for split in review.km_splits],
        route=_route(review.route) if review.route is not None else None,
        chart=[_chart_point(p) for p in review.chart],
        hr_zones=[_hr_zone(z) for z in review.hr_zones] if review.hr_zones is not None else None,
        session=_session_body(review.session),
        unplanned=review.unplanned,
        linkable=review.linkable,
        rep_zone=PaceZoneBody(
            name=zone.name,
            slow_s_per_km=zone.slow_s_per_km,
            fast_s_per_km=zone.fast_s_per_km,
        )
        if (zone := review.rep_zone) is not None
        else None,
        lap_steps=_lap_steps(review.lap_steps),
        efforts=[_effort(e) for e in review.efforts],
    )


def _effort(effort: RunEffort) -> RunEffortBody:
    return RunEffortBody(
        distance=effort.distance,
        distance_m=EFFORT_METERS[effort.distance],
        elapsed_s=effort.elapsed_s,
        excluded=effort.excluded,
        rank=effort.rank,
    )


def _lap_steps(lap_steps: LapSteps | None) -> LapStepsBody | None:
    if lap_steps is None:
        return None
    return LapStepsBody(
        match=lap_steps.match.value,
        steps=[
            ReviewStepBody(
                kind=step.kind.value,
                name=step.name,
                planned_m=step.planned_m,
                zone=step.zone,
                laps=list(step.laps),
                distance_m=step.distance_m,
                timer_s=step.timer_s,
                average_hr=step.average_hr,
                score=_score(step.score),
            )
            for step in lap_steps.steps
        ],
        matching=list(lap_steps.matching),
    )


def _score(score: RepScore | None) -> RepScoreBody | None:
    if score is None:
        return None
    return RepScoreBody(verdict=score.verdict.value, off_s_per_km=score.off_s_per_km)


def _split(split: Split) -> SplitResponse:
    return SplitResponse(
        distance_m=split.distance_m,
        timer_s=split.timer_s,
        average_hr=split.average_hr,
        elevation_change_m=split.elevation_change_m,
    )


def _chart_point(point: ChartPoint) -> tuple[float, float | None, int | None, float | None]:
    pace = point.pace_s_per_m
    altitude = point.altitude_m
    return (
        round(point.distance_m, 1),
        round(pace, 4) if pace is not None else None,
        point.heart_rate,
        round(altitude, 1) if altitude is not None else None,
    )


def _hr_zone(zone: HrZoneTime) -> HrZoneResponse:
    return HrZoneResponse(
        zone=zone.number,
        floor_bpm=zone.floor_bpm,
        ceiling_bpm=zone.ceiling_bpm,
        time_s=zone.time_s,
    )


def _route(route: Route) -> RouteResponse:
    return RouteResponse(
        points=[
            (round(p.position.lat, 6), round(p.position.lon, 6), p.band.value) for p in route.points
        ],
        pace_bounds_s_per_m=route.bounds,
    )


def _status(sync: SyncStatus) -> SyncStatusResponse:
    return SyncStatusResponse(
        last_synced_at=sync.last_synced_at,
        last_attempt_at=sync.last_attempt_at,
        failed=sync.failed,
        error=sync.error,
        next_sync_at=sync.next_sync_at,
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database unavailable",
    )


@router.get("/activities")
def get_activities(manager: Manager, since: date | None = None) -> ActivitiesResponse:
    try:
        activities = manager.activities(since)
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
    return ActivitiesResponse(activities=[_listed(a) for a in activities])


@router.get("/activities/{garmin_id}")
def get_run_review(reviews: Reviews, garmin_id: int) -> RunReviewResponse:
    """The activity with the laps and the mile and kilometer splits from its activity file."""
    try:
        return _review(reviews.review(garmin_id))
    except ActivityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such activity.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


class LapMatchingBody(BaseModel):
    matching: list[int]
    """The step of each lap, by its position in the review's steps, in lap order."""


@router.put("/activities/{garmin_id}/lap-steps")
def put_lap_steps(reviews: Reviews, garmin_id: int, body: LapMatchingBody) -> RunReviewResponse:
    """Match the laps of a run to the steps of its hard session by hand."""
    return _lap_change(lambda: reviews.match_laps(garmin_id, body.matching))


@router.delete("/activities/{garmin_id}/lap-steps")
def delete_lap_steps(reviews: Reviews, garmin_id: int) -> RunReviewResponse:
    """Drop the matching by hand, so that the laps match the steps automatically."""
    return _lap_change(lambda: reviews.reset_laps(garmin_id))


def _lap_change(change: Callable[[], RunReview]) -> RunReviewResponse:
    try:
        return _review(change())
    except ActivityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such activity.",
        ) from error
    except LapMatchingError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Give each lap a step, with the steps in order.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.get("/garmin/sync")
def get_sync(manager: Manager) -> SyncStatusResponse:
    try:
        return _status(manager.status())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.post("/garmin/sync")
def post_sync(manager: Manager) -> SyncStatusResponse:
    """Sync now. A Garmin failure is a normal response with `failed` set."""
    try:
        return _status(manager.sync())
    except GarminNotConnectedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Connect Garmin first.",
        ) from error
    except SyncInProgressError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sync is already running.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
