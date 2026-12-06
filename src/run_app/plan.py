"""The calendar of a plan, the week rows of a maintenance plan, and the pace zone of each run
type."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import date, timedelta

from run_app.models import (
    Event,
    LiftingSession,
    PaceZoneName,
    Phase,
    Plan,
    PlanSession,
    Proposal,
    RunSession,
    RunType,
    SessionState,
    SkeletonWeek,
)

DETAIL_WEEKS = 2
"""The weeks of the detail window of an event plan: weeks 1 to 2 when it starts, then the 2 weeks
after each weekly review."""
MAINTENANCE_WEEKS = 4
"""The weeks of a maintenance plan. Each of them has full sessions."""
MAX_TRIES = 3
"""The most proposals that one plan build asks Claude for."""
MIN_PLAN_WEEKS = 4
MAX_PLAN_WEEKS = 30
MIN_EVENT_M = 5000
MAX_EVENT_M = 42_195
EVENT_DISTANCE = "Enter a distance from 5K to the marathon."
"""The message for an event distance out of the limits."""
MIN_RUN_DAYS = 3
"""The fewest run days of a maintenance plan: the long run and the light quality session cannot
hold a week alone."""
MIN_TARGET_M = 8_000
MAX_TARGET_M = 160_000
"""The limits of the weekly volume target of a maintenance plan, in meters."""

ZONE_OF: dict[RunType, PaceZoneName] = {
    RunType.EASY: PaceZoneName.EASY,
    RunType.LONG: PaceZoneName.EASY,
    RunType.THRESHOLD: PaceZoneName.THRESHOLD,
    RunType.INTERVAL: PaceZoneName.INTERVAL,
    RunType.REPETITION: PaceZoneName.REPETITION,
    RunType.RACE: PaceZoneName.THRESHOLD,
}
"""The pace zone of each run type. Code sets it, Claude does not. A tune-up race of 10K to the
half marathon runs near threshold."""
CLAUDE_RUN_TYPES = tuple(run_type for run_type in RunType if run_type != RunType.RACE)
"""The run types that Claude may propose. Code places each tune-up race."""


def plan_start(today: date) -> date:
    """The first Monday after today. A plan starts on a full week."""
    return today + timedelta(days=7 - today.weekday())


def week_count(starts_on: date, event_on: date) -> int:
    """The weeks from the Monday `starts_on` to the week of the event, both included."""
    event_monday = event_on - timedelta(days=event_on.weekday())
    return (event_monday - starts_on).days // 7 + 1


def week_of(starts_on: date, on: date) -> int:
    """The number of the plan week that holds `on`. Week 1 starts on `starts_on`."""
    return (on - starts_on).days // 7 + 1


def first_open_week(starts_on: date, today: date) -> int:
    """The first week of the plan that has not started: its Monday is after today."""
    return max(1, week_of(starts_on, today) + 1)


def tune_up_sessions(
    event: Event, starts_on: date, first_week: int, first_day: date | None = None
) -> tuple[RunSession, ...]:
    """A fixed race session for each tune-up race from week `first_week`, or from the day
    `first_day` of a replan. A tune-up race is always before the event week."""
    first = first_day or starts_on + timedelta(weeks=first_week - 1)
    return tuple(
        RunSession(race.run_on, RunType.RACE, race.distance_m, ZONE_OF[RunType.RACE], race.name)
        for race in event.tune_ups
        if race.run_on >= first
    )


def with_tune_ups(
    proposal: Proposal,
    event: Event | None,
    starts_on: date,
    first_week: int,
    first_day: date | None = None,
) -> Proposal:
    """The proposal with the fixed sessions of the event's tune-up races from week `first_week`,
    or from the day `first_day` of a replan, in date order. Claude proposes none: code places
    them."""
    if event is None:
        return proposal
    races = tune_up_sessions(event, starts_on, first_week, first_day)
    return replace(
        proposal, sessions=tuple(sorted((*proposal.sessions, *races), key=lambda s: s.on))
    )


def plan_weeks(starts_on: date, event: Event | None) -> int:
    """The weeks of a plan: to the event week, or the weeks of a maintenance plan."""
    return MAINTENANCE_WEEKS if event is None else week_count(starts_on, event.run_on)


def detail_weeks(event: Event | None) -> int:
    """The weeks of the detail window of a new plan, from week 1. A maintenance plan has no
    skeleton."""
    return MAINTENANCE_WEEKS if event is None else DETAIL_WEEKS


def window_end(event: Event | None, detail_through: int | None) -> int:
    """The last week of a plan's detail window: the stored one, else that of a new plan. Weeks 1
    to it have full sessions, and later weeks none, apart from fixed sessions."""
    return detail_through or detail_weeks(event)


def split_at(plan: Plan, first_week: int) -> tuple[Proposal, Proposal]:
    """The weeks of the plan before `first_week`, and the weeks from it, with their sessions and
    lifts as they are."""

    def part(*, before: bool) -> Proposal:
        def keep(on: date) -> bool:
            return (week_of(plan.starts_on, on) < first_week) == before

        return Proposal(
            tuple(week for week in plan.weeks if (week.number < first_week) == before),
            tuple(s for s in plan.sessions if keep(s.on)),
            tuple(lift for lift in plan.lifts if keep(lift.on)),
        )

    return part(before=True), part(before=False)


def stays(session: PlanSession, today: date) -> bool:
    """Done, partial, skipped or missed, linked or marked, or its day has passed."""
    return (
        session.state is not SessionState.PLANNED
        or session.activity is not None
        or (isinstance(session, LiftingSession) and session.mark is not None)
        or session.on < today
    )


def replan_day(plan: Plan, today: date) -> date:
    """The first day that a replan of `plan` changes: today, or tomorrow when a session of today
    stays, and never before the plan starts."""
    held = any(s.on == today and stays(s, today) for s in (*plan.sessions, *plan.lifts))
    return max(plan.starts_on, today + timedelta(days=1) if held else today)


def split_on(plan: Plan, first_day: date) -> tuple[Proposal, Proposal]:
    """The plan before the day `first_day` of a replan, and the plan from it. The week rows
    before the week of `first_day` stay; the row of that week and the later rows go with the
    second part, for the replan proposes them again. Sessions and lifts split by their date."""
    first_week = week_of(plan.starts_on, first_day)

    def part(*, before: bool) -> Proposal:
        return Proposal(
            tuple(week for week in plan.weeks if (week.number < first_week) == before),
            tuple(s for s in plan.sessions if (s.on < first_day) == before),
            tuple(lift for lift in plan.lifts if (lift.on < first_day) == before),
        )

    return part(before=True), part(before=False)


def merged(kept: Proposal | None, proposal: Proposal) -> Proposal:
    """The kept weeks of a rebuild, then the weeks that Claude proposed."""
    if kept is None:
        return proposal
    return Proposal(
        (*kept.weeks, *proposal.weeks),
        (*kept.sessions, *proposal.sessions),
        (*kept.lifts, *proposal.lifts),
    )


def maintenance_weeks(
    starts_on: date,
    numbers: Iterable[int],
    sessions: Iterable[RunSession],
    lifts: Iterable[LiftingSession],
) -> tuple[SkeletonWeek, ...]:
    """The week rows of a maintenance plan, from its sessions: the run total, the long run and
    the sets of the lifting sessions. Every week is a base week."""
    runs = tuple(sessions)
    lifts = tuple(lifts)

    def week(number: int) -> SkeletonWeek:
        own = [s for s in runs if week_of(starts_on, s.on) == number]
        return SkeletonWeek(
            number,
            starts_on + timedelta(weeks=number - 1),
            Phase.BASE,
            sum(s.distance_m for s in own),
            max((s.distance_m for s in own if s.run_type == RunType.LONG), default=0),
            lift_sets=sum(
                e.sets
                for lift in lifts
                if week_of(starts_on, lift.on) == number
                for e in lift.exercises
            ),
        )

    return tuple(week(number) for number in numbers)
