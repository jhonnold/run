"""A proposer that builds a plan or rebuilds a lifting session in code and calls no one.

Tests and end-to-end runs use it in place of Claude (`RUN_PROPOSER=fake` or `fake-retry`), with
a login probe that runs no CLI.
"""

from dataclasses import replace
from datetime import date, timedelta

from run_app.errors import InvalidProposalError
from run_app.guardrail_limits import LONG_RUN_SHARE_MAX, TAPER_WEEK_MAX, taper_weeks
from run_app.lifting import exercise
from run_app.models import (
    ClaudeLogin,
    Event,
    Exercise,
    ExerciseGroup,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
    LiftRequest,
    PaceZoneName,
    Phase,
    Proposal,
    ProposalRequest,
    RunSession,
    RunType,
    SkeletonWeek,
    Weekday,
)
from run_app.plan import DETAIL_WEEKS, ZONE_OF
from run_app.units import KG_PER_LB

WEEKLY_GROWTH = 1.08
TAPER_SHARE = 0.8
SAFETY = 0.95
"""The share of each limit that the plan uses, so that it passes with room to spare."""
BROKEN_LONG_RUN_SHARE = 0.4
FAKE_LOAD_LB = 25
"""The load of each exercise that needs gear."""
LEG_SETS = 3
LIGHT_LEG_SETS = 2
OTHER_SETS = 2
REPS = 10
TIMED_S = 30


class GeneratedProposer:
    """Build a proposal that passes the guardrails: +8% a week up to what the template allows,
    a long run of a third of the week, one threshold run a week, and a taper.

    It lifts on each lifting day: the first 2 legs, 1 core and 1 upper exercise of the exercise
    list. Legs get fewer sets on the day before a hard run or the long run, and every exercise
    gets 1 set in peak and taper weeks.

    With `retry`, a first try breaks only `long_run_share`, in one week past the detail window, so
    a build takes 2 tries.
    """

    def __init__(self, *, retry: bool = False) -> None:
        self._retry = retry

    def propose(self, request: ProposalRequest) -> Proposal:
        event = request.event
        if event is None:  # The maintenance plan comes in a later change of #20.
            msg = "The fake proposer builds event plans only."
            raise InvalidProposalError(msg)
        first = self._retry and request.previous is None and not request.failures
        broken = max(DETAIL_WEEKS, request.weeks // 2) + 1 if first else None
        weeks = _weeks(request, event, broken)
        sessions = [s for week in weeks[:DETAIL_WEEKS] for s in _sessions(request, week)]
        hard_or_long = {s.on for s in sessions if s.run_type != RunType.EASY}
        lifts = [_lifts(request, week, hard_or_long) for week in weeks]
        # The lifting load of each week is the sets of the lifts that it would hold.
        weeks = [
            replace(week, lift_sets=sum(e.sets for lift in week_lifts for e in lift.exercises))
            for week, week_lifts in zip(weeks, lifts, strict=True)
        ]
        detail = [lift for week_lifts in lifts[:DETAIL_WEEKS] for lift in week_lifts]
        return Proposal(tuple(weeks), tuple(sessions), tuple(detail))

    def propose_lift(self, request: LiftRequest) -> LiftingSession:
        """Rebuild the session slot by slot: the same group, sets and load, and the last exercise
        of the list in that group that the session does not hold yet.

        The gym-only exercises come last in the catalog, so a switch to the gym picks them. With
        `retry` too, the first try passes.
        """
        picked: list[LiftExercise] = []
        for old in request.session.exercises:
            group = exercise(old.exercise).group
            in_group = [e for e in request.exercises if e.group == group]
            used: set[ExerciseKey] = {e.exercise for e in picked}
            pool = [e for e in in_group if e.key not in used] or in_group
            if not pool:
                msg = f"The exercise list has no {group} exercise."
                raise InvalidProposalError(msg)
            pick = pool[-1]
            picked.append(
                LiftExercise(pick.key, old.sets, TIMED_S if pick.timed else REPS, old.load_kg)
            )
        return replace(request.session, exercises=tuple(picked), profile=request.profile)


def _meters(request: ProposalRequest, minutes: int, zone: PaceZoneName) -> float:
    slow = next(z.slow_s_per_km for z in request.zones.zones if z.name == zone)
    return minutes * 60 / slow * 1000 * SAFETY


def _other_days(request: ProposalRequest) -> list[Weekday]:
    template = request.template
    return [d for d in Weekday if d in template.run_days and d != template.long_run_day]


def _weeks(request: ProposalRequest, event: Event, broken: int | None) -> list[SkeletonWeek]:
    """The skeleton. The volume of week `broken` drops so that its long run is too long a share,
    and the weeks after it grow or taper from that volume, so that no other guardrail breaks.
    """
    template = request.template
    longest = _meters(request, template.max_long_run_min, PaceZoneName.EASY)
    session = _meters(request, template.max_session_min, PaceZoneName.EASY)
    # The other run days carry what the long run leaves: 2/3 of the week, or all above `longest`.
    others = len(_other_days(request)) * session
    most = min(others / (1 - LONG_RUN_SHARE_MAX), longest + others)
    taper = taper_weeks(event.distance_m)
    weeks: list[SkeletonWeek] = []
    volume = request.baseline.weekly_distance_m
    for number in range(1, request.weeks + 1):
        if number > request.weeks - taper:
            volume *= min(TAPER_SHARE, TAPER_WEEK_MAX)
            phase = Phase.TAPER
        else:
            volume = min(volume * WEEKLY_GROWTH, most)
            phase = Phase.BASE if number <= (request.weeks - taper) // 2 else Phase.BUILD
        # The long run of the event week is the event.
        last = number == request.weeks
        long_run = event.distance_m if last else min(volume / 3, longest)
        if number == broken:
            volume = long_run / BROKEN_LONG_RUN_SHARE
        starts_on = request.starts_on + timedelta(weeks=number - 1)
        weeks.append(SkeletonWeek(number, starts_on, phase, volume, long_run))
    return weeks


def _sessions(request: ProposalRequest, week: SkeletonWeek) -> list[RunSession]:
    days = _other_days(request)
    each = (week.volume_m - week.long_run_m) / len(days)
    hard = days[len(days) // 2] if len(days) > 1 else None

    def on(day: Weekday) -> RunSession:
        run_type = RunType.THRESHOLD if day == hard else RunType.EASY
        description = "Threshold run" if day == hard else ""
        date = week.starts_on + timedelta(days=list(Weekday).index(day))
        return RunSession(date, run_type, each, ZONE_OF[run_type], description)

    long_day = week.starts_on + timedelta(days=list(Weekday).index(request.template.long_run_day))
    long_run = RunSession(long_day, RunType.LONG, week.long_run_m, ZONE_OF[RunType.LONG])
    return sorted([*map(on, days), long_run], key=lambda s: s.on)


def _picks(exercises: tuple[Exercise, ...]) -> list[Exercise]:
    def first(group: ExerciseGroup, count: int) -> list[Exercise]:
        return [e for e in exercises if e.group == group][:count]

    return [
        *first(ExerciseGroup.LEGS, 2),
        *first(ExerciseGroup.CORE, 1),
        *first(ExerciseGroup.UPPER, 1),
    ]


def _lifts(
    request: ProposalRequest, week: SkeletonWeek, hard_or_long: set[date]
) -> list[LiftingSession]:
    picks = _picks(request.exercises)
    if not picks:
        return []
    drop = week.phase in {Phase.PEAK, Phase.TAPER}

    def on(day: Weekday) -> LiftingSession:
        date = week.starts_on + timedelta(days=list(Weekday).index(day))
        light = date + timedelta(days=1) in hard_or_long

        def sets(exercise: Exercise) -> int:
            if drop:
                return 1
            if exercise.group != ExerciseGroup.LEGS:
                return OTHER_SETS
            return LIGHT_LEG_SETS if light else LEG_SETS

        exercises = tuple(
            LiftExercise(
                e.key,
                sets(e),
                TIMED_S if e.timed else REPS,
                FAKE_LOAD_LB * KG_PER_LB if e.needs else 0,
            )
            for e in picks
        )
        return LiftingSession(date, exercises, "Light lifting" if light or drop else "Lifting")

    return [on(day) for day in Weekday if day in request.template.lifting_days]


class FakeLoginProbe:
    """Report a login without running the Claude CLI. It goes with the fake proposers."""

    def status(self) -> ClaudeLogin:
        return ClaudeLogin(logged_in=True, method="fake")
