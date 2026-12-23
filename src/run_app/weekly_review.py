"""The weekly review in code: the week that it reviews, the score of that week, the weeks that
enter the detail window of an event plan, and the roll of a maintenance plan.

Times are naive local time, as `datetime.now()` gives them.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from run_app.adjustments import added_failures
from run_app.disruptions import disrupted_week
from run_app.guardrail_limits import weekly_aims
from run_app.guardrails import received_weeks
from run_app.models import (
    Activity,
    ActivityType,
    Disruption,
    GuardrailContext,
    GuardrailFailure,
    LiftingSession,
    PaceZones,
    Plan,
    Proposal,
    ProposalRequest,
    RunSession,
    RunType,
    SessionState,
    Weekday,
    WeeklyTemplate,
)
from run_app.plan import (
    DETAIL_WEEKS,
    MAINTENANCE_WEEKS,
    maintenance_weeks,
    merged,
    plan_weeks,
    split_at,
    week_of,
    window_end,
)
from run_app.steps import scale_steps, steps_minutes

REVIEW_HOUR = 20
"""The weekly review runs each Sunday at 20:00 local time."""
_SUNDAY = 6


@dataclass(frozen=True)
class WeekScore:
    """The score of one plan week, as plain counts.

    `sessions` counts its run sessions, tune-up races included, and its lifting sessions, and
    `completed` those that are completed. `planned_m` is the distance of its run sessions, and
    `done_m` the distance of every run activity of the week, unplanned runs included. A skipped
    session counts in none of them.
    """

    week: int
    monday: date
    sessions: int
    completed: int
    planned_m: float
    done_m: float


@dataclass(frozen=True)
class WindowProposal:
    """The run sessions and lifting sessions that Claude adds to the weeks that enter the detail
    window, and the reason for the runner."""

    sessions: tuple[RunSession, ...]
    lifts: tuple[LiftingSession, ...]
    reason: str


@dataclass(frozen=True)
class WindowRequest:
    """What Claude needs to add the sessions of `weeks` to an event plan: the runner's values in
    `runner`, the plan as it is, and the score of the week that ended. A retry holds the previous
    proposal and its failures."""

    runner: ProposalRequest
    plan: Plan
    weeks: tuple[int, ...]
    score: WeekScore
    previous: WindowProposal | None = None
    failures: tuple[GuardrailFailure, ...] = ()


def _review_on(monday: date) -> datetime:
    return datetime.combine(monday + timedelta(days=_SUNDAY), time(REVIEW_HOUR))


def reviewed_monday(local_now: datetime) -> date:
    """The Monday of the week whose Sunday 20:00 is the latest at or before `local_now`. After
    downtime, it is the latest week only."""
    monday = local_now.date() - timedelta(days=local_now.weekday())
    return monday if local_now >= _review_on(monday) else monday - timedelta(weeks=1)


def sunday_done(plan: Plan, sunday: date) -> bool:
    """Whether each run session of `sunday` that is not skipped is completed, with at least one:
    the review of its week can run before 20:00."""
    runs = [s for s in plan.sessions if s.on == sunday and s.state is not SessionState.SKIPPED]
    return bool(runs) and all(s.state is SessionState.COMPLETED for s in runs)


def week_started(plan: Plan, starts_on: date, today: date, added: Proposal) -> bool:
    """Whether the week of a next week proposal that holds from `starts_on` has started: its
    first session from that day that is not skipped, in the plan or among the sessions that the
    proposal adds, is completed, or its day has passed. With no session, once the week has
    passed."""
    end = starts_on - timedelta(days=starts_on.weekday()) + timedelta(weeks=1)
    week = [
        s
        for s in (*plan.sessions, *plan.lifts, *added.sessions, *added.lifts)
        if starts_on <= s.on < end and s.state is not SessionState.SKIPPED
    ]
    if not week:
        return today >= end
    first = min(s.on for s in week)
    done = any(s.on == first and s.state is SessionState.COMPLETED for s in week)
    return done or today > first


def next_review(local_now: datetime) -> datetime:
    """The first Sunday 20:00 after `local_now`."""
    review = _review_on(local_now.date() - timedelta(days=local_now.weekday()))
    return review if review > local_now else review + timedelta(weeks=1)


def review_key(monday: date) -> str:
    """The key of the review of the week from `monday`: one review a week, by its date, never by
    a plan id."""
    return f"review:{monday.isoformat()}"


def entering_weeks(plan: Plan, week: int) -> range:
    """The weeks that enter the detail window at the review of plan week `week`: those after the
    window, up to `DETAIL_WEEKS` after the reviewed week and to the event week. Weeks that have
    passed never enter. Empty before the plan starts and when the window holds every week."""
    first = max(window_end(plan.event, plan.detail_through), week) + 1
    return range(first, min(week + DETAIL_WEEKS, plan_weeks(plan.starts_on, plan.event)) + 1)


def week_score(plan: Plan, monday: date, activities: Sequence[Activity]) -> WeekScore:
    """The score of the plan week from `monday`. An activity counts on its local date. A
    skipped session counts neither as planned nor as done."""
    week = week_of(plan.starts_on, monday)

    def counts(s: RunSession | LiftingSession) -> bool:
        return week_of(plan.starts_on, s.on) == week and s.state is not SessionState.SKIPPED

    runs = [s for s in plan.sessions if counts(s)]
    lifts = [lift for lift in plan.lifts if counts(lift)]
    done = (
        a.distance_m or 0.0
        for a in activities
        if a.type is ActivityType.RUN
        and monday <= a.started_at_local.date() < monday + timedelta(weeks=1)
    )
    event = plan.event
    in_week = event is not None and monday <= event.run_on < monday + timedelta(weeks=1)
    return WeekScore(
        week,
        monday,
        len(runs) + len(lifts),
        sum(s.state is SessionState.COMPLETED for s in (*runs, *lifts)),
        sum(s.distance_m for s in runs) + (event.distance_m if event and in_week else 0.0),
        sum(done),
    )


def roll_by(plan: Plan, monday: date) -> int:
    """The weeks that a maintenance plan drops at the review of the week from `monday`: every
    week before it."""
    return week_of(plan.starts_on, monday) - 1


@dataclass(frozen=True)
class RolledPlan:
    """A maintenance plan after a roll: it starts on `starts_on` and holds 4 weeks. `kept` holds
    the weeks that it keeps, numbered from 1, with their sessions as they are, and `added` the
    weeks that code adds after them. `baseline_m` folds in the weeks that the roll drops."""

    starts_on: date
    baseline_m: float
    kept: Proposal
    added: Proposal


def shifted(plan: Plan, by: int) -> Proposal:
    """The weeks of the plan after week `by`, numbered from 1, with their sessions and lifts as
    they are."""
    _, rest = split_at(plan, by + 1)
    weeks = tuple(replace(week, number=week.number - by) for week in rest.weeks)
    return Proposal(weeks, rest.sessions, rest.lifts)


def _longest_m(session: RunSession, template: WeeklyTemplate, zones: PaceZones) -> float:
    """The longest run of the session's type at the slow end of its pace zone, as the session
    length guardrail measures it."""
    minutes = (
        template.max_long_run_min if session.run_type is RunType.LONG else template.max_session_min
    )
    took = steps_minutes(session, zones, slow=True)
    if took is not None and took > 0:
        return session.distance_m * minutes / took
    slow = next(z.slow_s_per_km for z in zones.zones if z.name == session.pace_zone)
    return minutes * 60 / slow * 1000


_WEEKDAYS = tuple(Weekday)


def _free(on: date, days: Collection[Weekday], taken: Collection[date]) -> date | None:
    """The first of `days`, in week order, in the week of `on` that is not in `taken`."""
    monday = on - timedelta(days=on.weekday())
    week = (monday + timedelta(days=index) for index, day in enumerate(_WEEKDAYS) if day in days)
    return next((day for day in week if day not in taken), None)


def _run_on_template(
    run: RunSession, runs: Sequence[RunSession], template: WeeklyTemplate
) -> RunSession:
    """A copy of a run that the runner moved by hand, back on the weekly template: a long run on
    the long run day, any other run on the first run day that is not the long run day. It stays
    when no such day is free of runs."""
    weekday = _WEEKDAYS[run.on.weekday()]
    long = run.run_type is RunType.LONG
    if run.run_type is RunType.RACE or (
        weekday == template.long_run_day if long else weekday in template.run_days
    ):
        return run
    days = {template.long_run_day} if long else template.run_days - {template.long_run_day}
    on = _free(run.on, days, {other.on for other in runs})
    return run if on is None else replace(run, on=on)


def _lift_on_template(
    lift: LiftingSession, lifts: Sequence[LiftingSession], template: WeeklyTemplate
) -> LiftingSession:
    """A copy of a lift that the runner moved by hand, back on the first free lifting day."""
    if _WEEKDAYS[lift.on.weekday()] in template.lifting_days:
        return lift
    on = _free(lift.on, template.lifting_days, {other.on for other in lifts})
    return lift if on is None else replace(lift, on=on)


def next_week(  # noqa: PLR0913 - the plan so far and the values of the guardrails
    proposal: Proposal,
    starts_on: date,
    *,
    baseline_m: float,
    target_m: float,
    template: WeeklyTemplate,
    zones: PaceZones,
    moved: Collection[int] = (),
    model: int | None = None,
) -> Proposal:
    """The week after the last week of `proposal`, a plan from `starts_on`: a copy of the last
    week, or of week `model`, as many weeks later, planned, with no link, mark or id. Every run
    grows or shrinks by the same share, the aim of the new week from `weekly_aims` over the
    copied week's volume, so that the
    long run share and the light quality share stay. The share is lower when a run would pass
    its session length: the week then falls short of its aim. The copy of a session whose id is
    in `moved`, one that the runner moved by hand, goes back to the days of the template."""
    last = max(proposal.weeks, key=lambda week: week.number)
    number = last.number + 1
    volumes = [(week.number, week.volume_m) for week in proposal.weeks]
    aim = weekly_aims(baseline_m, target_m, [*volumes, (number, 0.0)], number)[number]
    copy = last if model is None else next(w for w in proposal.weeks if w.number == model)
    week = timedelta(weeks=number - copy.number)

    def copied(on: date) -> bool:
        return week_of(starts_on, on) == copy.number

    sources = [s for s in proposal.sessions if copied(s.on)]
    scale = min(
        [
            aim / copy.volume_m if copy.volume_m > 0 else 1.0,
            *(_longest_m(s, template, zones) / s.distance_m for s in sources if s.distance_m > 0),
        ]
    )
    runs = [
        RunSession(
            s.on + week,
            s.run_type,
            s.distance_m * scale,
            s.pace_zone,
            s.description,
            steps=scale_steps(s.steps, scale),
        )
        for s in sources
    ]
    for index, source in enumerate(sources):
        if source.id in moved:
            runs[index] = _run_on_template(runs[index], runs, template)
    lift_sources = [lift for lift in proposal.lifts if copied(lift.on)]
    lifts = [
        LiftingSession(lift.on + week, lift.exercises, lift.description, profile=lift.profile)
        for lift in lift_sources
    ]
    for index, source in enumerate(lift_sources):
        if source.id in moved:
            lifts[index] = _lift_on_template(lifts[index], lifts, template)
    return Proposal(maintenance_weeks(starts_on, (number,), runs, lifts), tuple(runs), tuple(lifts))


def rolled(  # noqa: PLR0913 - the plan, the weeks that passed and what the copies follow
    plan: Plan,
    by: int,
    template: WeeklyTemplate,
    zones: PaceZones,
    moved: Collection[int] = (),
    *,
    disruptions: Sequence[Disruption] = (),
    easy: Mapping[int, RunSession] | None = None,
) -> RolledPlan | None:
    """The maintenance plan from week `by` + 1: it drops the `by` weeks before, keeps the rest,
    and adds `by` weeks with `next_week`, so that it holds 4 weeks again. Each added week copies
    the latest week with no day in a disruption, whose sessions the rules left as planned, and
    with no carried run of another week; with none, the latest with no day in a disruption, and
    else the last week. A copy never holds a carried run: it has the easy run from before the
    carry, from `easy` by the id of the carried run. `moved` holds the ids of the sessions that
    the runner moved by hand. None when no week is left to keep, or with no weekly volume target."""
    target = plan.weekly_target_m
    if by >= MAINTENANCE_WEEKS or target is None:
        return None
    starts_on = plan.starts_on + timedelta(weeks=by)
    dropped = (week.volume_m for week in plan.weeks if week.number <= by)
    baseline_m = max([plan.baseline_weekly_m, *dropped])
    kept = shifted(plan, by)
    weeks, added = kept, Proposal((), ())
    easy = easy or {}
    for _ in range(by):
        plain = [
            w.number for w in weeks.weeks if not disrupted_week(starts_on, disruptions, w.number)
        ]
        received = received_weeks(weeks.sessions, starts_on)
        model = max([n for n in plain if n not in received] or plain, default=None)
        week = next_week(
            replace(weeks, sessions=tuple(easy.get(s.id or 0, s) for s in weeks.sessions)),
            starts_on,
            baseline_m=baseline_m,
            target_m=target,
            template=template,
            zones=zones,
            moved=moved,
            model=model,
        )
        weeks, added = merged(weeks, week), merged(added, week)
    return RolledPlan(starts_on, baseline_m, kept, added)


def roll_failures(roll: RolledPlan, context: GuardrailContext) -> tuple[GuardrailFailure, ...]:
    """The guardrail failures that the added weeks bring, each added week checked from its own
    number, as `next_week` aims: the weeks before it count by their volume only, so that a plan
    at the most its template holds keeps rolling. `_hard_days` records a hard day across the
    boundary in the later week. `context` holds the template, the exercises, the zones and the
    weekly volume target; the start and the baseline come from the roll. An empty result means
    that the roll passes."""
    context = replace(
        context,
        event=None,
        starts_on=roll.starts_on,
        baseline_weekly_m=roll.baseline_m,
        recovery_weeks=None,
        detail_through=None,
    )
    whole = merged(roll.kept, roll.added)
    first = len(roll.kept.weeks) + 1
    return tuple(
        failure
        for number in range(first, len(whole.weeks) + 1)
        for failure in added_failures(roll.kept, whole, replace(context, first_week=number))
        if failure.week == number or (failure.week is None and number == first)
    )
