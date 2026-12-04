"""The design plan: a half marathon in 16 weeks that passes every guardrail, and its context."""

from dataclasses import replace
from datetime import date, timedelta

from run_app.models import (
    Disruption,
    DisruptionMode,
    Event,
    GuardrailContext,
    LiftingSession,
    Phase,
    Proposal,
    Result,
    RunSession,
    RunType,
    SkeletonWeek,
    Weekday,
    WeeklyTemplate,
)
from run_app.pace_zones import pace_zones
from run_app.plan import ZONE_OF

MILE_M = 1609.344
STARTS_ON = date(2026, 12, 7)
"""The Monday after Friday 2026-12-04."""
HALF = Event(name="Spring Half", distance_m=21_097.5, run_on=date(2027, 3, 28), goal_s=6300)
TEMPLATE = WeeklyTemplate(
    run_days=frozenset(
        {Weekday.TUESDAY, Weekday.WEDNESDAY, Weekday.THURSDAY, Weekday.SATURDAY, Weekday.SUNDAY}
    ),
    long_run_day=Weekday.SUNDAY,
    lifting_days=frozenset({Weekday.MONDAY, Weekday.FRIDAY}),
    max_session_min=75,
    max_long_run_min=180,
)
ZONES = pace_zones(Result(21_097.5, 6300, date(2026, 11, 1), "Half"))
"""VDOT 42.6: the easy zone is 8:57 to 10:42 per mile."""

_PHASES = [Phase.BASE] * 5 + [Phase.BUILD] * 5 + [Phase.PEAK] * 3 + [Phase.TAPER] * 3
_VOLUMES_MI = [26, 28, 30, 33, 28, 34, 36, 30, 38, 40, 33, 42, 40, 32, 26, 18]
_LONG_RUNS_MI = [8, 9, 9, 10, 8, 11, 12, 9, 12, 13, 10, 14, 12, 10, 8, 13.1]
_SESSIONS = [
    (1, 1, RunType.EASY, 5, ""),
    (1, 2, RunType.THRESHOLD, 5, "2 x 2 mi at threshold"),
    (1, 3, RunType.EASY, 4, ""),
    (1, 5, RunType.EASY, 4, ""),
    (1, 6, RunType.LONG, 8, ""),
    (2, 1, RunType.EASY, 5, ""),
    (2, 2, RunType.INTERVAL, 6, "6 x 800 m"),
    (2, 3, RunType.EASY, 5.5, ""),
    (2, 5, RunType.EASY, 2.5, ""),
    (2, 6, RunType.LONG, 9, ""),
]
"""(week, day after Monday, run type, miles, description). No run on Monday or Friday."""


def day(week: int, weekday: int) -> date:
    return STARTS_ON + timedelta(weeks=week - 1, days=weekday)


def run(on: date, run_type: RunType, miles: float, description: str = "") -> RunSession:
    return RunSession(on, run_type, miles * MILE_M, ZONE_OF[run_type], description)


def design_plan() -> Proposal:
    weeks = tuple(
        SkeletonWeek(n, day(n, 0), phase, volume * MILE_M, long_run * MILE_M)
        for n, (phase, volume, long_run) in enumerate(
            zip(_PHASES, _VOLUMES_MI, _LONG_RUNS_MI, strict=True), start=1
        )
    )
    sessions = tuple(run(day(w, d), t, mi, text) for w, d, t, mi, text in _SESSIONS)
    return Proposal(weeks, sessions)


def context() -> GuardrailContext:
    """A heavy legs lift two days before a hard session, an off day and a reduced weekend."""
    return GuardrailContext(
        event=HALF,
        starts_on=STARTS_ON,
        template=TEMPLATE,
        baseline_weekly_m=24 * MILE_M,
        zones=ZONES,
        lifts=(
            LiftingSession(day(1, 0), heavy_legs=True),
            LiftingSession(day(1, 4), heavy_legs=False),
        ),
        disruptions=(
            Disruption(day(2, 0), day(2, 0), DisruptionMode.OFF),
            Disruption(day(2, 4), day(2, 5), DisruptionMode.REDUCED),
        ),
    )


def with_week(
    proposal: Proposal,
    number: int,
    *,
    volume_mi: float | None = None,
    long_run_mi: float | None = None,
) -> Proposal:
    """The proposal with the volume or the long run of week `number` changed, in miles."""
    weeks = tuple(
        replace(
            week,
            volume_m=week.volume_m if volume_mi is None else volume_mi * MILE_M,
            long_run_m=week.long_run_m if long_run_mi is None else long_run_mi * MILE_M,
        )
        if week.number == number
        else week
        for week in proposal.weeks
    )
    return replace(proposal, weeks=weeks)


def with_run(proposal: Proposal, on: date, run_type: RunType, miles: float) -> Proposal:
    """The proposal with the session on `on` replaced by a run."""
    sessions = tuple(run(on, run_type, miles) if s.on == on else s for s in proposal.sessions)
    return replace(proposal, sessions=sessions)
