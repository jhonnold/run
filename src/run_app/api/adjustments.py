from collections.abc import Mapping
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from run_app import guardrail_limits, links, trigger_limits
from run_app.adjustments import undoable
from run_app.api.activities import ActivitySessionBody, session_body
from run_app.api.plans import BuildTryBody, FailureBody, PlanManagerDep, PlansBody, plans_body
from run_app.errors import (
    ActivityNotFoundError,
    AdjustmentNotFoundError,
    AdjustmentNotRunningError,
    AdjustmentNotUndoableError,
    AdjustmentNotWaitingError,
    DatabaseUnavailableError,
    HandMoveRefusedError,
    InvalidNoteError,
    InvalidRequestError,
    ProposalNotAppliedError,
    RequestRefusedError,
    RequestRunningError,
    SessionNotFoundError,
    UndoRefusedError,
)
from run_app.managers.adjustments import (
    NOTE_MAX,
    REQUEST_MAX,
    AdjustmentManager,
    first_changed_day,
)
from run_app.models import (
    ActivityCheck,
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    DisruptionMode,
    HeartRateCheck,
    MajorRule,
    NoCheck,
    PaceCheck,
    PaceZoneName,
    RepVerdict,
    RunType,
    TriggerFacts,
    TriggerKind,
    WeekChange,
)

router = APIRouter()


class AdjustmentChangeBody(BaseModel):
    """A session before and after an adjustment, with no id and the state planned."""

    before: ActivitySessionBody | None
    after: ActivitySessionBody | None


class PaceFactsBody(BaseModel):
    basis: Literal["average", "reps"]
    zone: PaceZoneName
    pace_s_per_km: float
    off_s_per_km: float
    direction: RepVerdict
    limit_s_per_km: float
    fired: bool


class HeartRateFactsBody(BaseModel):
    average_bpm: int
    ceiling_bpm: int
    over_bpm: int
    limit_bpm: int
    fired: bool


class TriggerFactsBody(BaseModel):
    """What the trigger measured, in SI units: the web shows it in the runner's unit. A weekly
    review has the sessions of the week and the completed ones; other triggers have null."""

    planned_m: float
    done_m: float | None
    pace: PaceFactsBody | None
    heart_rate: HeartRateFactsBody | None
    sessions: int | None
    completed: int | None


class WeekChangeBody(BaseModel):
    """A skeleton week before and after an adjustment, in meters."""

    number: int
    volume_before_m: float
    volume_after_m: float
    long_run_before_m: float
    long_run_after_m: float


class DisruptionSummaryBody(BaseModel):
    """A disruption as a log row or a card names it. A range with no end has a null `ends_on`."""

    starts_on: date
    ends_on: date | None
    mode: DisruptionMode
    reason: str


class AdjustmentBody(BaseModel):
    """One row of the log. `kind` is null with no result; `tries` counts the calls to Claude, and
    `failures` lists the failed tries with the guardrails that each broke. A major adjustment has
    the skeleton `weeks` it changes and the `rules` that make it major. `note` is the runner's
    note that it answers, after `follows_id` was rejected; `reject_note` the note sent with its
    own reject. A waiting proposal expires on `expires_on`, its first changed day. An undo row
    has `undoes_id`, the adjustment that it puts back; `undoable` says whether the runner may
    try to undo this one, and only the log sets it."""

    id: int
    at: datetime
    kind: AdjustmentKind | None
    trigger: TriggerKind
    trigger_on: date | None
    trigger_run_type: RunType | None
    facts: TriggerFactsBody | None
    status: AdjustmentStatus
    reason: str
    tries: int
    sessions_changed: int
    changes: list[AdjustmentChangeBody]
    failures: list[BuildTryBody]
    weeks: list[WeekChangeBody]
    rules: list[MajorRule]
    note: str | None
    follows_id: int | None
    reject_note: str | None
    expires_on: date | None
    undoes_id: int | None
    undoable: bool
    disruption: DisruptionSummaryBody | None = None
    """The disruption of a disruption row, while it exists: the card's title."""


class TriggerLimitsBody(BaseModel):
    """The limits of the triggers. A pace limit is in seconds per kilometer."""

    late_upload_hour: int
    lookback_days: int
    partial_share: float
    easy_fast_limit_s_per_km: float
    rep_limit_s_per_km: float
    hr_limit_bpm: int
    disruption_proposal_min_days: int
    disruption_nearby_weeks: int
    suggestion_days: int
    """A health signal off its normal range this many days in a row causes a suggestion."""
    suggestion_shorter_share: float
    """The share of its distance that a suggested hard session keeps, when it is not easy."""


class AdjustmentsResponse(BaseModel):
    """The last 100 adjustments, newest first, the calls to Claude in the last 7 days (the
    number that Settings shows), the limits of the triggers, and whether the job checks them."""

    adjustments: list[AdjustmentBody]
    calls_7_days: int
    limits: TriggerLimitsBody
    job_on: bool


class AdjustmentRefBody(BaseModel):
    id: int
    status: AdjustmentStatus
    kind: AdjustmentKind | None


class ActivityCheckBody(BaseModel):
    """The trigger check of one activity, with the trigger job's code and limits. `not_checked`
    says why there is no check; `over_limit` lists what is over its limit; `fired` is the trigger
    that fires now, null outside the last 7 days; `adjustment` is the adjustment of the
    activity, once code has handled it. `job_on` says whether the job checks the triggers."""

    not_checked: NoCheck | None
    partial: bool
    pace: PaceFactsBody | None
    pace_not_checked: NoCheck | None
    heart_rate: HeartRateFactsBody | None
    heart_rate_not_checked: NoCheck | None
    over_limit: list[TriggerKind]
    fired: TriggerKind | None
    adjustment: AdjustmentRefBody | None
    job_on: bool


LIMITS = TriggerLimitsBody(
    late_upload_hour=trigger_limits.LATE_UPLOAD_HOUR,
    lookback_days=trigger_limits.LOOKBACK_DAYS,
    partial_share=links.PARTIAL_SHARE,
    easy_fast_limit_s_per_km=trigger_limits.EASY_FAST_LIMIT_S_PER_KM,
    rep_limit_s_per_km=trigger_limits.REP_LIMIT_S_PER_KM,
    hr_limit_bpm=trigger_limits.HR_LIMIT_BPM,
    disruption_proposal_min_days=guardrail_limits.DISRUPTION_PROPOSAL_MIN_DAYS,
    suggestion_days=trigger_limits.SUGGESTION_DAYS,
    suggestion_shorter_share=trigger_limits.SUGGESTION_SHORTER_SHARE,
    disruption_nearby_weeks=guardrail_limits.DISRUPTION_NEARBY_WEEKS,
)


def adjustment_manager(request: Request) -> AdjustmentManager:
    manager = request.app.state.adjustment_manager
    if not isinstance(manager, AdjustmentManager):
        msg = "AdjustmentManager is not configured"
        raise TypeError(msg)
    return manager


def adjust_job_on(request: Request) -> bool:
    return request.app.state.adjust_job_on is True


@router.get("/adjustments")
def get_adjustments(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)],
    job_on: Annotated[bool, Depends(adjust_job_on)],
) -> AdjustmentsResponse:
    """The adjustment log, the calls to Claude this week and the trigger limits. It never calls
    Claude."""
    try:
        log, named = manager.log(), _named(manager)
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    return AdjustmentsResponse(
        adjustments=[
            _adjustment(a, undoable=undoable(a) and a.plan_id == log.plan_id, named=named)
            for a in log.adjustments
        ],
        calls_7_days=log.calls_7_days,
        limits=LIMITS,
        job_on=job_on,
    )


@router.get("/adjustments/activities/{garmin_id}")
def get_activity_check(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)],
    job_on: Annotated[bool, Depends(adjust_job_on)],
    garmin_id: int,
) -> ActivityCheckBody:
    """Whether a trigger fired for the activity, and why or why not. It never calls Claude."""
    try:
        found = manager.activity_check(garmin_id)
    except ActivityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such activity."
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    return _activity_check(found, job_on=job_on)


def _activity_check(found: ActivityCheck, *, job_on: bool) -> ActivityCheckBody:
    check, adjustment = found.check, found.adjustment
    return ActivityCheckBody(
        not_checked=found.not_checked,
        partial=check is not None and check.partial,
        pace=None if check is None else _pace(check.pace),
        pace_not_checked=found.pace_not_checked,
        heart_rate=None if check is None else _heart_rate(check.heart_rate),
        heart_rate_not_checked=found.heart_rate_not_checked,
        over_limit=[] if check is None else list(check.fired),
        fired=found.fired,
        adjustment=None
        if adjustment is None
        else AdjustmentRefBody(id=adjustment.id, status=adjustment.status, kind=adjustment.kind),
        job_on=job_on,
    )


def _named(manager: AdjustmentManager) -> dict[int, DisruptionSummaryBody]:
    """The summary of each disruption, by id."""
    return {
        d.id: DisruptionSummaryBody(
            starts_on=d.starts_on, ends_on=d.ends_on, mode=d.mode, reason=d.reason
        )
        for d in manager.disruptions()
        if d.id is not None
    }


def _adjustment(
    adjustment: Adjustment,
    *,
    undoable: bool = False,
    named: Mapping[int, DisruptionSummaryBody] | None = None,
) -> AdjustmentBody:
    disruption_id = adjustment.disruption_id
    return AdjustmentBody(
        id=adjustment.id,
        at=adjustment.at,
        kind=adjustment.kind,
        trigger=adjustment.trigger,
        trigger_on=adjustment.trigger_on,
        trigger_run_type=adjustment.trigger_run_type,
        facts=None if adjustment.facts is None else _facts(adjustment.facts),
        status=adjustment.status,
        reason=adjustment.reason,
        tries=adjustment.tries,
        sessions_changed=len(adjustment.changes),
        changes=[change_body(c) for c in adjustment.changes],
        failures=[
            BuildTryBody(
                number=t.number,
                failures=[
                    FailureBody(guardrail=f.guardrail, detail=f.detail, week=f.week)
                    for f in t.failures
                ],
            )
            for t in adjustment.failures
        ],
        weeks=[_week(w) for w in sorted(adjustment.weeks, key=lambda w: w.number)],
        rules=[rule for rule in MajorRule if rule in adjustment.rules],
        note=adjustment.note,
        follows_id=adjustment.follows_id,
        reject_note=adjustment.reject_note,
        expires_on=_expires_on(adjustment),
        undoes_id=adjustment.undoes_id,
        undoable=undoable,
        disruption=None if named is None or disruption_id is None else named.get(disruption_id),
    )


def _facts(facts: TriggerFacts) -> TriggerFactsBody:
    return TriggerFactsBody(
        planned_m=facts.planned_m,
        done_m=facts.done_m,
        pace=_pace(facts.pace),
        heart_rate=_heart_rate(facts.heart_rate),
        sessions=facts.sessions,
        completed=facts.completed,
    )


def _pace(pace: PaceCheck | None) -> PaceFactsBody | None:
    return (
        None
        if pace is None
        else PaceFactsBody(
            basis=pace.basis,
            zone=pace.zone,
            pace_s_per_km=pace.pace_s_per_km,
            off_s_per_km=pace.off_s_per_km,
            direction=pace.direction,
            limit_s_per_km=pace.limit_s_per_km,
            fired=pace.fired,
        )
    )


def _heart_rate(heart_rate: HeartRateCheck | None) -> HeartRateFactsBody | None:
    return (
        None
        if heart_rate is None
        else HeartRateFactsBody(
            average_bpm=heart_rate.average_bpm,
            ceiling_bpm=heart_rate.ceiling_bpm,
            over_bpm=heart_rate.over_bpm,
            limit_bpm=heart_rate.limit_bpm,
            fired=heart_rate.fired,
        )
    )


def change_body(change: AdjustedSession) -> AdjustmentChangeBody:
    before, after = change.before, change.after
    return AdjustmentChangeBody(
        before=None if before is None else session_body(before),
        after=None if after is None else session_body(after),
    )


def _week(week: WeekChange) -> WeekChangeBody:
    return WeekChangeBody(
        number=week.number,
        volume_before_m=week.volume_before_m,
        volume_after_m=week.volume_after_m,
        long_run_before_m=week.long_run_before_m,
        long_run_after_m=week.long_run_after_m,
    )


class WaitingResponse(BaseModel):
    """The proposals of the active plan that wait for approval, oldest first."""

    adjustments: list[AdjustmentBody]


class RejectBody(BaseModel):
    """The runner's note, if any. A note asks Claude for one new proposal that reads it. The
    manager cleans it and then allows `NOTE_MAX` characters. A body far over that is refused
    before cleaning."""

    note: str | None = Field(default=None, max_length=4 * NOTE_MAX)


class RejectResponse(BaseModel):
    """The rejected proposal, and the id of the new one that its note started, or null."""

    rejected: AdjustmentBody
    follow_up_id: int | None


class AskBody(BaseModel):
    """The runner's request in plain text. The manager cleans it and then allows `REQUEST_MAX`
    characters. A text far over that is refused before cleaning, with no echo of it."""

    text: str


class AskResponse(BaseModel):
    """The id of the request's adjustment: poll it until it is no longer running."""

    id: int


INVALID_REQUEST = f"Type a request of at most {REQUEST_MAX} characters."
REQUEST_RUNNING = "A request is already running. Wait for it, or cancel it."
REQUEST_ENDED = "The request has ended."


def _expires_on(adjustment: Adjustment) -> date | None:
    """The first changed day of a waiting proposal, on which it expires, or None."""
    first = first_changed_day(adjustment)
    waits = adjustment.status is AdjustmentStatus.WAITING
    return first if waits and first != date.max else None


def _refused(error: Exception) -> HTTPException:
    """The status and the plain sentence of a decision that the manager refused."""
    if isinstance(error, AdjustmentNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such adjustment.")
    if isinstance(error, CONFLICTS):
        detail = SENTENCES.get(type(error), str(error))
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    if isinstance(error, InvalidNoteError | InvalidRequestError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=SENTENCES.get(type(error), INVALID_REQUEST),
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
    )


CONFLICTS = (
    AdjustmentNotWaitingError,
    ProposalNotAppliedError,
    RequestRefusedError,
    RequestRunningError,
    AdjustmentNotRunningError,
    AdjustmentNotUndoableError,
    UndoRefusedError,
)
SENTENCES: dict[type[Exception], str] = {
    RequestRunningError: REQUEST_RUNNING,
    AdjustmentNotRunningError: REQUEST_ENDED,
    InvalidNoteError: f"A note may hold {NOTE_MAX} characters at most.",
}
"""The sentences of the errors that hold none."""


DECISION_ERRORS = (
    AdjustmentNotFoundError,
    AdjustmentNotWaitingError,
    ProposalNotAppliedError,
    InvalidNoteError,
    AdjustmentNotUndoableError,
    UndoRefusedError,
    RequestRefusedError,
    RequestRunningError,
    AdjustmentNotRunningError,
    InvalidRequestError,
    DatabaseUnavailableError,
)


@router.get("/adjustments/waiting")
def get_waiting(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)],
) -> WaitingResponse:
    """The proposals that wait for approval: the cards and the count of the badge. It never
    calls Claude."""
    try:
        waiting, named = manager.waiting(), _named(manager)
    except DatabaseUnavailableError as error:
        raise _refused(error) from error
    return WaitingResponse(adjustments=[_adjustment(a, named=named) for a in waiting])


@router.post("/adjustments/requests", status_code=status.HTTP_202_ACCEPTED)
def ask_for_adjustment(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)],
    body: AskBody,
    tasks: BackgroundTasks,
) -> AskResponse:
    """Store the runner's request and give its id at once: Claude answers in the background.
    Refused with no row and no call when the plan cannot take a request now, or while another
    request runs."""
    if len(body.text) > 4 * REQUEST_MAX:
        raise _refused(InvalidRequestError())
    try:
        adjustment_id = manager.ask(body.text)
    except DECISION_ERRORS as error:
        raise _refused(error) from error
    tasks.add_task(manager.run_request, adjustment_id)
    return AskResponse(id=adjustment_id)


@router.get("/adjustments/{adjustment_id}")
def get_adjustment(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)], adjustment_id: int
) -> AdjustmentBody:
    """One adjustment: the web polls a running request with it. It never calls Claude."""
    try:
        return _adjustment(manager.get(adjustment_id), named=_named(manager))
    except DECISION_ERRORS as error:
        raise _refused(error) from error


@router.post("/adjustments/{adjustment_id}/cancel")
def cancel_request(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)], adjustment_id: int
) -> AdjustmentBody:
    """Cancel a running request: nothing changes. A call to Claude that has started still
    counts, and its answer is discarded."""
    try:
        return _adjustment(manager.cancel(adjustment_id))
    except DECISION_ERRORS as error:
        raise _refused(error) from error


@router.post("/adjustments/{adjustment_id}/approve")
def approve_adjustment(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)], adjustment_id: int
) -> AdjustmentBody:
    """Apply exactly the changes of a waiting proposal. It never calls Claude."""
    try:
        approved = manager.approve(adjustment_id)
    except DECISION_ERRORS as error:
        raise _refused(error) from error
    return _adjustment(approved)


@router.post("/adjustments/{adjustment_id}/reject")
def reject_adjustment(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)],
    adjustment_id: int,
    body: RejectBody,
    tasks: BackgroundTasks,
) -> RejectResponse:
    """Reject a waiting proposal; the plan stays as it was. A note starts one new proposal in
    the background: the answer comes before Claude does."""
    try:
        outcome = manager.reject(adjustment_id, body.note)
    except DECISION_ERRORS as error:
        raise _refused(error) from error
    if outcome.follow_up_id is not None:
        tasks.add_task(manager.propose_again, outcome.follow_up_id)
    return RejectResponse(rejected=_adjustment(outcome.rejected), follow_up_id=outcome.follow_up_id)


@router.post("/adjustments/{adjustment_id}/undo")
def undo_adjustment(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)], adjustment_id: int
) -> AdjustmentBody:
    """Put the sessions of an applied or approved adjustment back as they were, and give the
    undo's own row. It never calls Claude. A refusal changes nothing and gives the sentence."""
    try:
        undone = manager.undo(adjustment_id)
    except DECISION_ERRORS as error:
        raise _refused(error) from error
    return _adjustment(undone)


class MoveBody(BaseModel):
    """The session's day as the page showed it, and its new day: another day of its own week,
    from today on."""

    from_on: date
    on: date


MOVE_ERRORS = (SessionNotFoundError, HandMoveRefusedError, DatabaseUnavailableError)


def _move_refused(error: Exception) -> HTTPException:
    """The status and the plain sentence of a move by hand that the manager refused."""
    if isinstance(error, SessionNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such session in the active plan."
        )
    if isinstance(error, HandMoveRefusedError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
    )


@router.post("/sessions/{session_id}/move")
def move_session(
    manager: Annotated[AdjustmentManager, Depends(adjustment_manager)],
    plans: PlanManagerDep,
    session_id: int,
    body: MoveBody,
) -> PlansBody:
    """Move a run or lift of the active plan by hand to another day of its own week, and give
    the plans. The log shows the move as "Your change". It never calls Claude. A refusal changes
    nothing and gives the sentence that names the rule or the guardrail."""
    try:
        manager.move(session_id, body.from_on, body.on)
        current = plans.plans()
    except MOVE_ERRORS as error:
        raise _move_refused(error) from error
    return plans_body(current)
