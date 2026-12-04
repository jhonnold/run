"""A proposer that builds a plan from the request in code and calls no one.

Tests and end-to-end runs use it in place of Claude (`RUN_PROPOSER=fake` or `fake-retry`), with
a login probe that runs no CLI.
"""

from datetime import timedelta

from run_app.guardrail_limits import LONG_RUN_SHARE_MAX, TAPER_WEEK_MAX, taper_weeks
from run_app.models import (
    ClaudeLogin,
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

WEEKLY_GROWTH = 1.08
TAPER_SHARE = 0.8
SAFETY = 0.95
"""The share of each limit that the plan uses, so that it passes with room to spare."""
BROKEN_LONG_RUN_SHARE = 0.4


class GeneratedProposer:
    """Build a proposal that passes the guardrails: +8% a week up to what the template allows,
    a long run of a third of the week, one threshold run a week, and a taper.

    With `retry`, a first try breaks only `long_run_share`, in one week past the detail window, so
    a build takes 2 tries.
    """

    def __init__(self, *, retry: bool = False) -> None:
        self._retry = retry

    def propose(self, request: ProposalRequest) -> Proposal:
        first = self._retry and request.previous is None and not request.failures
        weeks = _weeks(request, max(DETAIL_WEEKS, request.weeks // 2) + 1 if first else None)
        sessions = [s for week in weeks[:DETAIL_WEEKS] for s in _sessions(request, week)]
        return Proposal(tuple(weeks), tuple(sessions))


def _meters(request: ProposalRequest, minutes: int, zone: PaceZoneName) -> float:
    slow = next(z.slow_s_per_km for z in request.zones.zones if z.name == zone)
    return minutes * 60 / slow * 1000 * SAFETY


def _other_days(request: ProposalRequest) -> list[Weekday]:
    template = request.template
    return [d for d in Weekday if d in template.run_days and d != template.long_run_day]


def _weeks(request: ProposalRequest, broken: int | None) -> list[SkeletonWeek]:
    """The skeleton. The volume of week `broken` drops so that its long run is too long a share,
    and the weeks after it grow or taper from that volume, so that no other guardrail breaks.
    """
    template = request.template
    longest = _meters(request, template.max_long_run_min, PaceZoneName.EASY)
    session = _meters(request, template.max_session_min, PaceZoneName.EASY)
    # The other run days carry what the long run leaves: 2/3 of the week, or all above `longest`.
    others = len(_other_days(request)) * session
    most = min(others / (1 - LONG_RUN_SHARE_MAX), longest + others)
    taper = taper_weeks(request.event.distance_m)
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
        long_run = request.event.distance_m if last else min(volume / 3, longest)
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


class FakeLoginProbe:
    """Report a login without running the Claude CLI. It goes with the fake proposers."""

    def status(self) -> ClaudeLogin:
        return ClaudeLogin(logged_in=True, method="fake")
