from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app import links, trigger_limits
from run_app.api.activities import ActivitySessionBody, session_body
from run_app.api.plans import BuildTryBody, FailureBody
from run_app.errors import DatabaseUnavailableError
from run_app.managers.adjustments import AdjustmentManager
from run_app.models import (
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    PaceZoneName,
    RepVerdict,
    RunType,
    TriggerFacts,
    TriggerKind,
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
    """What the trigger measured, in SI units: the web shows it in the runner's unit."""

    planned_m: float
    done_m: float | None
    pace: PaceFactsBody | None
    heart_rate: HeartRateFactsBody | None


class AdjustmentBody(BaseModel):
    """One row of the log. `kind` is null with no result; `tries` counts the calls to Claude, and
    `failures` lists the failed tries with the guardrails that each broke."""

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


class TriggerLimitsBody(BaseModel):
    """The limits of the triggers. A pace limit is in seconds per kilometer."""

    late_upload_hour: int
    lookback_days: int
    partial_share: float
    easy_fast_limit_s_per_km: float
    rep_limit_s_per_km: float
    hr_limit_bpm: int


class AdjustmentsResponse(BaseModel):
    """The last 100 adjustments, newest first, the calls to Claude in the last 7 days (the
    number that Settings shows), the limits of the triggers, and whether the job checks them."""

    adjustments: list[AdjustmentBody]
    calls_7_days: int
    limits: TriggerLimitsBody
    job_on: bool


LIMITS = TriggerLimitsBody(
    late_upload_hour=trigger_limits.LATE_UPLOAD_HOUR,
    lookback_days=trigger_limits.LOOKBACK_DAYS,
    partial_share=links.PARTIAL_SHARE,
    easy_fast_limit_s_per_km=trigger_limits.EASY_FAST_LIMIT_S_PER_KM,
    rep_limit_s_per_km=trigger_limits.REP_LIMIT_S_PER_KM,
    hr_limit_bpm=trigger_limits.HR_LIMIT_BPM,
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
        log = manager.log()
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    return AdjustmentsResponse(
        adjustments=[_adjustment(a) for a in log.adjustments],
        calls_7_days=log.calls_7_days,
        limits=LIMITS,
        job_on=job_on,
    )


def _adjustment(adjustment: Adjustment) -> AdjustmentBody:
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
        changes=[_change(c) for c in adjustment.changes],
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
    )


def _facts(facts: TriggerFacts) -> TriggerFactsBody:
    pace, heart_rate = facts.pace, facts.heart_rate
    return TriggerFactsBody(
        planned_m=facts.planned_m,
        done_m=facts.done_m,
        pace=None
        if pace is None
        else PaceFactsBody(
            basis=pace.basis,
            zone=pace.zone,
            pace_s_per_km=pace.pace_s_per_km,
            off_s_per_km=pace.off_s_per_km,
            direction=pace.direction,
            limit_s_per_km=pace.limit_s_per_km,
            fired=pace.fired,
        ),
        heart_rate=None
        if heart_rate is None
        else HeartRateFactsBody(
            average_bpm=heart_rate.average_bpm,
            ceiling_bpm=heart_rate.ceiling_bpm,
            over_bpm=heart_rate.over_bpm,
            limit_bpm=heart_rate.limit_bpm,
            fired=heart_rate.fired,
        ),
    )


def _change(change: AdjustedSession) -> AdjustmentChangeBody:
    before, after = change.before, change.after
    return AdjustmentChangeBody(
        before=None if before is None else session_body(before),
        after=None if after is None else session_body(after),
    )
