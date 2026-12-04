"""The recovery block: the easy weeks that code builds after a goal event, with no Claude call,
and the run that finished the event.

The block comes from the weekly template: easy runs only, no hard session, no long run and no
lifting session, and mobility on the lifting days of week 1. Every session of week 1 is
optional. The guardrails check the block with the rules of its kind.
"""

from collections.abc import Sequence
from datetime import date, timedelta

from run_app.models import (
    Activity,
    ActivityType,
    Event,
    MobilitySession,
    PaceZoneName,
    PaceZones,
    Phase,
    Plan,
    PlanKind,
    Proposal,
    RecoveryLength,
    RunSession,
    RunType,
    SessionState,
    SkeletonWeek,
    Weekday,
    WeeklyTemplate,
)
from run_app.plan import ZONE_OF

ONE_WEEK_MAX_M = 10_000
"""By distance, an event up to this distance gives a block of 1 week, and a longer one 2."""
WEEK_SHARES: dict[int, tuple[float, ...]] = {1: (0.6,), 2: (0.4, 0.7)}
"""The volume of each week of a block of 1 or 2 weeks, as a share of the event plan's highest
skeleton week."""
WEEK_RUNS = (3, 4)
"""The most runs in week 1 and in week 2."""
FIRST_RUN_DAY = Weekday.WEDNESDAY
"""Week 1 runs only from this day on, so that a Sunday event has 2 rest days after it. With no
run day from this day on, every run day counts."""
MOBILITY_MIN = 20
"""The duration of a mobility session."""
MOBILITY_TEXT = "Mobility: hips, calves and ankles"
RESULT_SHARE = (0.95, 1.10)
"""A run finishes the event when its distance is within these shares of the event distance,
both included."""
RESULT_DAYS = 28
"""How many days after the event code still looks for its run, also after the maintenance plan
has replaced the block: a sync or an upload can come late. The longest block, of 2 weeks after a
Monday event, ends 20 days after it, and a week more allows for downtime."""
_TEXTS = ("Optional · easy, by feel", "Easy")
"""The description of the runs of week 1 and of week 2."""
_DAYS = list(Weekday)


def block_weeks(length: RecoveryLength, distance_m: float) -> int:
    """The weeks of the block for the length in Settings and the event distance."""
    if length is RecoveryLength.ONE_WEEK:
        return 1
    if length is RecoveryLength.TWO_WEEKS:
        return 2
    return 1 if distance_m <= ONE_WEEK_MAX_M else 2


def block_start(run_on: date) -> date:
    """The Monday after the week of the event."""
    return run_on - timedelta(days=run_on.weekday()) + timedelta(weeks=1)


def block_end(plan: Plan) -> date:
    """The last day of the block: the Sunday of its last week."""
    return plan.starts_on + timedelta(weeks=len(plan.weeks), days=-1)


def optional_through(plan: Plan) -> date | None:
    """The last day of week 1 of a recovery block, whose sessions are optional. None for any
    other plan."""
    return plan.starts_on + timedelta(days=6) if plan.kind is PlanKind.RECOVERY else None


def _state(on: date, today: date) -> SessionState:
    """A session of a day before today, when the block is made, is one the runner never saw."""
    return SessionState.SKIPPED if on < today else SessionState.PLANNED


def _run_days(template: WeeklyTemplate, number: int) -> list[Weekday]:
    """The run days of week `number`, spread across the week, in week order."""
    days = sorted(template.run_days, key=_DAYS.index)
    if number == 1:
        days = [d for d in days if _DAYS.index(d) >= _DAYS.index(FIRST_RUN_DAY)] or days
    k = min(WEEK_RUNS[number - 1], len(days))
    return [days[(2 * i * len(days) + k) // (2 * k)] for i in range(k)]


def recovery_block(  # noqa: PLR0913 - the block's dates and the runner's inputs
    starts_on: date,
    weeks: int,
    template: WeeklyTemplate,
    zones: PaceZones,
    peak_m: float,
    *,
    today: date,
) -> Proposal:
    """The block of `weeks` weeks from the Monday `starts_on`. `peak_m` is the event plan's
    highest skeleton week. Each run is at most `max_session_min` at the slow end of the easy
    zone, and floored to 100 m. A session before `today` is skipped."""
    easy = next(zone for zone in zones.zones if zone.name is PaceZoneName.EASY)
    cap_m = template.max_session_min * 60 / easy.slow_s_per_km * 1000
    skeleton: list[SkeletonWeek] = []
    runs: list[RunSession] = []
    mobility: list[MobilitySession] = []
    for number, share in enumerate(WEEK_SHARES[weeks], start=1):
        monday = starts_on + timedelta(weeks=number - 1)
        days = _run_days(template, number)
        distance = min(share * peak_m / max(len(days), 1), cap_m) // 100 * 100
        own = [
            RunSession(
                on,
                RunType.EASY,
                distance,
                ZONE_OF[RunType.EASY],
                _TEXTS[number - 1],
                state=_state(on, today),
            )
            for on in (monday + timedelta(days=_DAYS.index(d)) for d in days)
        ]
        runs.extend(own)
        skeleton.append(SkeletonWeek(number, monday, Phase.BASE, sum(r.distance_m for r in own), 0))
        if number == 1:
            mobility.extend(
                MobilitySession(on, MOBILITY_MIN, MOBILITY_TEXT, state=_state(on, today))
                for on in (
                    monday + timedelta(days=_DAYS.index(d))
                    for d in sorted(template.lifting_days, key=_DAYS.index)
                )
            )
    return Proposal(tuple(skeleton), tuple(runs), mobility=tuple(mobility))


def event_activity(activities: Sequence[Activity], event: Event) -> Activity | None:
    """The run that finished the event: on its date, within `RESULT_SHARE` of its distance. The
    nearest distance wins, then the earlier start, then the lower Garmin id. None when no run
    fits, for example after a run that ended well short."""
    low, high = (share * event.distance_m for share in RESULT_SHARE)
    fits = [
        (abs(a.distance_m - event.distance_m), a.started_at_local, a.garmin_id, a)
        for a in activities
        if a.type is ActivityType.RUN
        and a.distance_m is not None
        and a.started_at_local.date() == event.run_on
        and low <= a.distance_m <= high
    ]
    best = min(fits, key=lambda fit: fit[:3], default=None)
    return None if best is None else best[-1]
