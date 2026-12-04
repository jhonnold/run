"""The guardrail validator: it checks a proposal or a stored plan against the guardrails.

It never raises on a malformed proposal. It reports what it can check and skips the rest.
"""

from collections.abc import Callable
from datetime import date, timedelta

from run_app.guardrail_limits import (
    LONG_RUN_SHARE_MAX,
    MAX_HARD_DAYS_IN_A_ROW,
    REDUCED_RUN_MAX_MIN,
    TAPER_WEEK_MAX,
    WEEKLY_INCREASE_MAX,
    taper_weeks,
    within,
)
from run_app.models import (
    Disruption,
    DisruptionMode,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    PaceZones,
    Phase,
    Proposal,
    RunSession,
    RunType,
)
from run_app.plan import week_count, week_of

HARD_RUNS = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})
"""The run types of a hard session. A long run is not a hard session."""

Rule = Callable[[Proposal, GuardrailContext], list[GuardrailFailure]]


def _percent(share: float) -> str:
    return f"{share * 100:.0f}%"


def session_minutes(session: RunSession, zones: PaceZones) -> float | None:
    """The minutes of a run session at the slow end of its pace zone. None with no such zone."""
    for zone in zones.zones:
        if zone.name == session.pace_zone:
            return session.distance_m / 1000 * zone.slow_s_per_km / 60
    return None


def _weekly_increase(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures: list[GuardrailFailure] = []
    peak = context.baseline_weekly_m
    for week in sorted(proposal.weeks, key=lambda w: w.number):
        if peak > 0 and not within(week.volume_m, peak * (1 + WEEKLY_INCREASE_MAX)):
            failures.append(
                GuardrailFailure(
                    Guardrail.WEEKLY_INCREASE,
                    f"Week {week.number} is {_percent(week.volume_m / peak - 1)} above the highest "
                    f"earlier week (max +{_percent(WEEKLY_INCREASE_MAX)}).",
                    week.number,
                )
            )
        peak = max(peak, week.volume_m)
    return failures


def _long_run_share(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    event_week = week_count(context.starts_on, context.event.run_on)
    return [
        GuardrailFailure(
            Guardrail.LONG_RUN_SHARE,
            f"The long run of week {week.number} is {_percent(week.long_run_m / week.volume_m)} "
            f"of the week (max {_percent(LONG_RUN_SHARE_MAX)}).",
            week.number,
        )
        for week in proposal.weeks
        if week.number != event_week
        and week.volume_m > 0
        and not within(week.long_run_m, week.volume_m * LONG_RUN_SHARE_MAX)
    ]


def _hard_days(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures: list[GuardrailFailure] = []
    hard_days = sorted({s.on for s in proposal.sessions if s.run_type in HARD_RUNS})
    in_a_row = 0
    previous: date | None = None
    for day in hard_days:
        in_a_row = in_a_row + 1 if previous == day - timedelta(days=1) else 1
        if in_a_row == MAX_HARD_DAYS_IN_A_ROW + 1:
            failures.append(
                GuardrailFailure(
                    Guardrail.HARD_DAYS,
                    f"Hard sessions on consecutive days up to {day.strftime('%A')} {day}.",
                    week_of(context.starts_on, day),
                )
            )
        previous = day
    return failures


def _heavy_legs(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    hard_or_long = {s.on for s in proposal.sessions if s.run_type in HARD_RUNS | {RunType.LONG}}
    return [
        GuardrailFailure(
            Guardrail.HEAVY_LEGS,
            f"Heavy legs lifting on {lift.on.strftime('%A')} {lift.on}, the day before a hard "
            "session or a long run.",
            week_of(context.starts_on, lift.on),
        )
        for lift in context.lifts
        if lift.heavy_legs and lift.on + timedelta(days=1) in hard_or_long
    ]


def _taper(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures: list[GuardrailFailure] = []
    weeks = sorted(proposal.weeks, key=lambda w: w.number)
    count = taper_weeks(context.event.distance_m)
    for index in range(max(0, len(weeks) - count), len(weeks)):
        week = weeks[index]
        if week.phase != Phase.TAPER:
            failures.append(
                GuardrailFailure(
                    Guardrail.TAPER,
                    f"Week {week.number} must be a taper week: the last {count} weeks taper.",
                    week.number,
                )
            )
        before = weeks[index - 1] if index > 0 else None
        if (
            before is not None
            and before.volume_m > 0
            and not within(week.volume_m, before.volume_m * TAPER_WEEK_MAX)
        ):
            failures.append(
                GuardrailFailure(
                    Guardrail.TAPER,
                    f"Taper week {week.number} is {_percent(week.volume_m / before.volume_m)} of "
                    f"the week before (max {_percent(TAPER_WEEK_MAX)}).",
                    week.number,
                )
            )
    return failures


def _inside(disruption: Disruption, on: date) -> bool:
    return disruption.starts_on <= on and (disruption.ends_on is None or on <= disruption.ends_on)


def _disruptions(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures: list[GuardrailFailure] = []
    for disruption in context.disruptions:
        failures.extend(
            GuardrailFailure(
                Guardrail.DISRUPTIONS,
                f"A lifting session on {lift.on} is in the {disruption.mode} disruption.",
                week_of(context.starts_on, lift.on),
            )
            for lift in context.lifts
            if _inside(disruption, lift.on)
        )
        for session in proposal.sessions:
            if not _inside(disruption, session.on):
                continue
            minutes = session_minutes(session, context.zones)
            if disruption.mode != DisruptionMode.REDUCED:
                detail = f"A session on {session.on} is in the {disruption.mode} disruption."
            elif session.run_type != RunType.EASY or (
                minutes is not None and not within(minutes, REDUCED_RUN_MAX_MIN)
            ):
                detail = (
                    f"The run on {session.on} is in a reduced disruption: only easy runs of "
                    f"{REDUCED_RUN_MAX_MIN} min at most."
                )
            else:
                continue
            failures.append(
                GuardrailFailure(
                    Guardrail.DISRUPTIONS, detail, week_of(context.starts_on, session.on)
                )
            )
    return failures


GUARDRAILS: dict[Guardrail, Rule] = {
    Guardrail.WEEKLY_INCREASE: _weekly_increase,
    Guardrail.LONG_RUN_SHARE: _long_run_share,
    Guardrail.HARD_DAYS: _hard_days,
    Guardrail.HEAVY_LEGS: _heavy_legs,
    Guardrail.TAPER: _taper,
    Guardrail.DISRUPTIONS: _disruptions,
}
"""The guardrails of the specification."""


def check(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """The guardrails that the proposal breaks. An empty list means that it passes."""
    return [failure for rule in GUARDRAILS.values() for failure in rule(proposal, context)]
