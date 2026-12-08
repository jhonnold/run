"""A proposer that builds a plan, rebuilds a lifting session or adjusts the plan in code and calls
no one.

Tests and end-to-end runs use it in place of Claude (`RUN_PROPOSER=fake` or `fake-retry`), with
a login probe that runs no CLI.
"""

import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import date, timedelta

from run_app.errors import InvalidProposalError
from run_app.guardrail_limits import (
    LIFTING_DROP_MAX,
    LIGHT_QUALITY_SHARE_MAX,
    MAINTENANCE_LIFTS,
    WEEKLY_INCREASE_MAX,
    long_run_max_m,
    long_run_share_max,
    phase_layout,
    taper_week_max,
    taper_weeks,
)
from run_app.lifting import exercise
from run_app.models import (
    AdjustmentProposal,
    AdjustmentRequest,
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
    RunStep,
    RunType,
    SessionEdit,
    SessionMove,
    SkeletonWeek,
    StepKind,
    StepsRequest,
    Trigger,
    TriggerKind,
    TuneUpRace,
    Weekday,
)
from run_app.plan import (
    MAINTENANCE_WEEKS,
    ZONE_OF,
    maintenance_weeks,
    week_count,
    week_of,
    window_end,
)
from run_app.units import KG_PER_LB
from run_app.weekly_review import WindowProposal, WindowRequest

WEEKLY_GROWTH = 1.08
TAPER_SHARE = 0.8
SAFETY = 0.95
"""The share of each limit that the plan uses, so that it passes with room to spare."""
BROKEN_LONG_RUN_SHARE = 0.4
BROKEN_WEEK_SHARE = 0.8
"""The share of its volume that the last week of a maintenance plan keeps on a first `retry` try:
below 90% of its aim."""
FAKE_LOAD_LB = 25
"""The load of each exercise that needs gear."""
LEG_SETS = 3
LIGHT_LEG_SETS = 2
OTHER_SETS = 2
REPS = 10
TIMED_S = 30
HOLD_SHARE = 0.1
"""The share of its distance that the next long run loses after a partial long run."""


class GeneratedProposer:
    """Build a proposal that passes the guardrails: +8% a week up to what the template allows,
    a long run of the long run share of the week, one threshold run a week, and a taper.

    A tune-up race takes its day and its distance from the run sessions of its week, as
    `_sessions` says, and its day's lift in the detail window.

    It lifts on each lifting day: the first 2 legs, 1 core and 1 upper exercise of the exercise
    list. Legs get fewer sets on the day before a hard run or the long run, and every exercise
    gets 1 set in peak and taper weeks.

    A rebuild of an event plan gives the weeks from `first_week`, which grow from the volume of
    the kept weeks. For a base plan that it built itself, they are the weeks that a new plan from
    the base plan's baseline would hold.

    A maintenance plan has the weeks from `first_week` to 4 in full. Each week takes its aim,
    which ramps toward the target as the weekly target guardrail does, up to what the template
    allows. It lifts on the first `MAINTENANCE_LIFTS` lifting days of each week.

    With `retry`, a first try breaks only one guardrail, so a build takes 2 tries: for an event
    plan `long_run_share`, in one week past the detail window; for a maintenance plan
    `weekly_target`, in week 4.

    The detail window runs to `request.detail_through` for a rebuild of a plan that stores one.
    In it, the event week has easy runs before the event day only, and no lift on or after it.

    An adjustment moves an easy run, or holds the long run progression after a partial long run.
    A runner's request reads its text: "nothing" gives no change, "less" shortens a long run (a
    major adjustment), and any other text moves an easy run (a minor one).

    With `delay_s`, each adjustment answer comes after that many seconds, as a slow call to
    Claude does: the end-to-end tests cancel a request during it.
    """

    def __init__(
        self,
        *,
        retry: bool = False,
        delay_s: float = 0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._retry = retry
        self._delay_s = delay_s
        self._sleep = sleep

    def propose(self, request: ProposalRequest) -> Proposal:
        event = request.event
        first = self._retry and request.previous is None and not request.failures
        if event is None:
            return _replanned(request, _maintenance(request, broken=first))
        last = window_end(event, request.detail_through)
        broken = max(last, request.weeks // 2) + 1 if first else None
        weeks = _weeks(request, event, broken)
        # The sessions of every week, so that the lifting load of a week past the detail window
        # is the sets of the lifts that a weekly review adds to it later.
        every = [_week_runs(request, week, event) for week in weeks]
        sessions = [s for runs in every[:last] for s in runs]
        hard_or_long = {s.on for runs in every for s in runs if s.run_type != RunType.EASY}
        lifts = [_lifts(request, week, hard_or_long, _race_days(event)) for week in weeks]
        # A build week that lost a lift to a tune-up race lowers the most of a peak or taper week.
        build = [
            _sets(w) for week, w in zip(weeks, lifts, strict=True) if week.phase == Phase.BUILD
        ]
        most = int(min([s for s in build if s > 0], default=0) * LIFTING_DROP_MAX)
        lifts = [
            _trimmed(w, most) if most and week.phase in {Phase.PEAK, Phase.TAPER} else w
            for week, w in zip(weeks, lifts, strict=True)
        ]
        # The lifting load of each week is the sets of the lifts that it would hold.
        weeks = [
            replace(week, lift_sets=sum(e.sets for lift in week_lifts for e in lift.exercises))
            for week, week_lifts in zip(weeks, lifts, strict=True)
        ]
        detail = [lift for week_lifts in lifts[:last] for lift in week_lifts]
        # A rebuild gives the weeks from `first_week` only.
        first = request.first_week

        def open_week(on: date) -> bool:
            return week_of(request.starts_on, on) >= first

        return _replanned(
            request,
            Proposal(
                tuple(week for week in weeks if week.number >= first),
                tuple(s for s in sessions if open_week(s.on)),
                tuple(lift for lift in detail if open_week(lift.on)),
            ),
        )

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
                LiftExercise(
                    pick.key,
                    old.sets,
                    TIMED_S if pick.timed else REPS,
                    old.load_kg,
                    request.rest_timers.for_group(group),
                )
            )
        return replace(request.session, exercises=tuple(picked), profile=request.profile)

    def propose_adjustment(self, request: AdjustmentRequest) -> AdjustmentProposal:
        """Move the first movable easy run whose week has a free run day after today, a run day
        of the template with no run, to the earliest such day. An easy run moved to a free run
        day breaks no guardrail.

        With `retry`, the first try moves it to the first day after today in its week that is
        not a run day and has no run, which breaks only `run_days`. With no such day, the first
        try is the valid one.

        After a partial long run it holds the long run progression instead: see `_hold`.

        A request, with no trigger, reads its text, "nothing" first: with "nothing" it gives no
        move and no edit; with "less" it shortens the first long run after today, as `_hold`;
        any other text moves an easy run as above.
        """
        if self._delay_s:
            self._sleep(self._delay_s)
        first = self._retry and request.previous is None and not request.failures
        if request.disruption is not None:
            return _after_disruption(request, first=first)
        trigger = request.trigger
        ask = (request.ask or "").lower()
        if trigger is None and "nothing" in ask:
            return AdjustmentProposal((), "No allowed change answers your request.")
        if trigger is None and "less" in ask:
            return _hold(request, first=first, why="after your request, for less load")
        if (
            trigger is not None
            and trigger.kind is TriggerKind.PARTIAL
            and trigger.session.run_type is RunType.LONG
        ):
            return _hold(request, first=first)
        run_dates = {s.on for s in request.plan.sessions}
        for number, session in enumerate(request.movable, start=1):
            if not isinstance(session, RunSession) or session.run_type is not RunType.EASY:
                continue
            monday = session.on - timedelta(days=session.on.weekday())
            later = [
                (day, monday + timedelta(days=n))
                for n, day in enumerate(Weekday)
                if monday + timedelta(days=n) > request.today
            ]
            open_days = [(day, on) for day, on in later if on not in run_dates]
            free = [day for day, _ in open_days if day in request.template.run_days]
            if not free:
                continue
            off = [day for day, _ in open_days if day not in request.template.run_days]
            day = off[0] if first and off else free[0]
            reason = (
                f"Moved {session.on:%A}'s easy run to {day.capitalize()} to keep the week "
                f"balanced after the {_trigger_name(request.trigger)}."
            )
            return AdjustmentProposal((SessionMove(number, day),), reason)
        msg = "No easy run can move inside its week."
        raise InvalidProposalError(msg)

    def propose_steps(self, request: StepsRequest) -> tuple[RunSession, ...]:
        """A quarter warm-up, half work and a quarter cool-down for each session."""
        return tuple(replace(s, steps=threshold_steps(s.distance_m)) for s in request.sessions)

    def propose_window(self, request: WindowRequest) -> WindowProposal:
        """The sessions of the weeks that enter the detail window, as the build would have given
        them for the stored skeleton: the same runs, and lifts that fit the week's lifting load.
        The hard and long days come from the runs of these weeks and of the week after.

        With `retry`, the first try moves the first easy run to a day that is not a run day,
        which breaks only `run_days`. With no such day, the first try is the valid one.
        """
        plan, runner, weeks = request.plan, request.runner, request.weeks
        event = plan.event
        if event is None:
            msg = "Only an event plan has a detail window that slides."
            raise InvalidProposalError(msg)
        stored = {week.number: week for week in plan.weeks}
        computed = {
            number: _week_runs(runner, stored[number], event)
            for number in (*weeks, weeks[-1] + 1)
            if number in stored
        }
        hard_or_long = {
            s.on for runs in computed.values() for s in runs if s.run_type != RunType.EASY
        }
        runs = [s for number in weeks for s in computed[number]]
        lifts = [
            lift
            for number in weeks
            for lift in _trimmed(
                _lifts(runner, stored[number], hard_or_long, _race_days(event)),
                stored[number].lift_sets,
            )
        ]
        if self._retry and request.previous is None and not request.failures:
            runs = _off_day(runs, request, event)
        reason = (
            f"Added the sessions of {_window_weeks(weeks)}: {len(runs)} runs and {len(lifts)} "
            "lifting sessions."
        )
        return WindowProposal(tuple(runs), tuple(lifts), reason)


def _off_day(runs: list[RunSession], request: WindowRequest, event: Event) -> list[RunSession]:
    """The runs with the first easy run moved to the first day of its week before the event that
    is not a run day and holds no session, which breaks only `run_days`. The runs as they are
    with no such day."""
    taken = {s.on for s in (*runs, *request.plan.sessions)}
    for index, run in enumerate(runs):
        if run.run_type is not RunType.EASY:
            continue
        monday = run.on - timedelta(days=run.on.weekday())
        free = [
            on
            for on in (monday + timedelta(days=n) for n in range(7))
            if list(Weekday)[on.weekday()] not in request.runner.template.run_days
            and on not in taken
            and on < event.run_on
        ]
        if free:
            return [*runs[:index], replace(run, on=free[0]), *runs[index + 1 :]]
    return runs


def _week_runs(request: ProposalRequest, week: SkeletonWeek, event: Event) -> list[RunSession]:
    """The runs of a week of an event plan. The day before the event is easy too, as before a
    tune-up race."""
    if week.number == week_count(request.starts_on, event.run_on):
        return _event_week(request, week, event)
    return _sessions(request, week, (*event.tune_ups, TuneUpRace(event.name, 0, event.run_on)))


def _sets(lifts: Sequence[LiftingSession]) -> int:
    return sum(e.sets for lift in lifts for e in lift.exercises)


def _trimmed(lifts: list[LiftingSession], most: int) -> list[LiftingSession]:
    """The lifts of a week without the last ones, until their sets are at most `most`."""
    while lifts and _sets(lifts) > most:
        lifts = lifts[:-1]
    return lifts


def _race_days(event: Event) -> set[date]:
    """No lift on a race day, nor on or after the event day."""
    return {race.run_on for race in event.tune_ups} | {
        event.run_on + timedelta(days=n) for n in range(7)
    }


def _window_weeks(weeks: Sequence[int]) -> str:
    return f"week {weeks[0]}" if len(weeks) == 1 else f"weeks {weeks[0]} to {weeks[-1]}"


def _hold(
    request: AdjustmentRequest,
    *,
    first: bool,
    why: str = "after the partial long run, to hold the long run progression",
) -> AdjustmentProposal:
    """Shorten the first long run after today, other than the partial one, by a tenth: a major
    adjustment that waits for approval. With `retry`, the first try makes it a tenth longer,
    which code refuses."""
    trigger = request.trigger
    exclude = None if trigger is None else trigger.session.id
    for number, session in enumerate(request.movable, start=1):
        if (
            isinstance(session, RunSession)
            and session.run_type is RunType.LONG
            and session.on > request.today
            and session.id != exclude
        ):
            share = 1 + HOLD_SHARE if first else 1 - HOLD_SHARE
            reason = f"Shortened {session.on:%A %b} {session.on.day}'s long run by a tenth {why}."
            return AdjustmentProposal(
                (), reason, (SessionEdit(number, session.distance_m * share),)
            )
    msg = "No long run after today can get shorter."
    raise InvalidProposalError(msg)


def _after_disruption(request: AdjustmentRequest, *, first: bool) -> AdjustmentProposal:
    """Shorten the first movable long run of the week after the disruption's last week by a
    tenth, as `_hold`; with none, no change. It never adds a session or makes one longer, so
    the weeks after the range make up nothing. With `retry`, the first try makes it a tenth
    longer, which code refuses."""
    d = request.disruption
    end = request.today if d is None else d.ends_on or d.starts_on
    monday = end - timedelta(days=end.weekday()) + timedelta(weeks=1)
    for number, session in enumerate(request.movable, start=1):
        if (
            isinstance(session, RunSession)
            and session.run_type is RunType.LONG
            and monday <= session.on < monday + timedelta(weeks=1)
        ):
            share = 1 + HOLD_SHARE if first else 1 - HOLD_SHARE
            reason = (
                f"Shortened {session.on:%A %b} {session.on.day}'s long run by a tenth, to return "
                "on a ramp after the disruption."
            )
            return AdjustmentProposal(
                (), reason, (SessionEdit(number, session.distance_m * share),)
            )
    return AdjustmentProposal((), "The weeks near the disruption need no change.")


def _trigger_name(trigger: Trigger | None) -> str:
    if trigger is None:
        return "your request"
    run = f"{trigger.session.run_type} run"
    names = {
        TriggerKind.MISSED: f"missed {run}",
        TriggerKind.PARTIAL: f"partial {run}",
        TriggerKind.PACE: f"{run} off its pace",
        TriggerKind.HEART_RATE: f"{run} with a high heart rate",
        TriggerKind.REQUEST: "your request",
        TriggerKind.DISRUPTION: "new disruption",
        TriggerKind.NIGGLE: "new niggle",
    }
    return names[trigger.kind]


def _replanned(request: ProposalRequest, proposal: Proposal) -> Proposal:
    """A replan gives no session before its first day. The row of that day's week counts the
    kept sessions in place of the ones that it drops: their volume, their long run and the sets
    of their lifts."""
    first = request.first_day
    if first is None:
        return proposal
    number = week_of(request.starts_on, first)
    kept = request.kept or Proposal((), ())

    def own(on: date) -> bool:
        return week_of(request.starts_on, on) == number

    dropped = [s for s in proposal.sessions if s.on < first]
    held = [s for s in kept.sessions if own(s.on)]
    sets = sum(e.sets for lift in proposal.lifts if lift.on < first for e in lift.exercises)
    kept_sets = sum(e.sets for lift in kept.lifts if own(lift.on) for e in lift.exercises)
    longs = [s.distance_m for s in held if s.run_type == RunType.LONG]

    def row(week: SkeletonWeek) -> SkeletonWeek:
        if week.number != number:
            return week
        volume = sum(s.distance_m for s in held) - sum(s.distance_m for s in dropped)
        return replace(
            week,
            volume_m=week.volume_m + volume,
            long_run_m=longs[0] if longs else week.long_run_m,
            lift_sets=week.lift_sets - sets + kept_sets,
        )

    return Proposal(
        tuple(map(row, proposal.weeks)),
        tuple(s for s in proposal.sessions if s.on >= first),
        tuple(lift for lift in proposal.lifts if lift.on >= first),
    )


def _meters(
    request: ProposalRequest, minutes: int, zone: PaceZoneName, safety: float = SAFETY
) -> float:
    slow = next(z.slow_s_per_km for z in request.zones.zones if z.name == zone)
    return minutes * 60 / slow * 1000 * safety


def _longest(request: ProposalRequest, safety: float = SAFETY) -> float:
    """The longest long run: within the time limit at the slow end of the easy zone, and no longer
    than the longest long run."""
    template = request.template
    longest = _meters(request, template.max_long_run_min, PaceZoneName.EASY, safety)
    most = long_run_max_m(template, request.limits)
    return longest if most is None else min(longest, most)


def _other_days(request: ProposalRequest) -> list[Weekday]:
    template = request.template
    return [d for d in Weekday if d in template.run_days and d != template.long_run_day]


def _weeks(request: ProposalRequest, event: Event, broken: int | None) -> list[SkeletonWeek]:
    """The skeleton. The volume of week `broken` drops so that its long run is too long a share,
    and the weeks after it grow or taper from that volume, so that no other guardrail breaks.
    """
    template = request.template
    longest = _longest(request)
    session = _meters(request, template.max_session_min, PaceZoneName.EASY)
    share = long_run_share_max(template, request.limits)
    # The other run days carry what the long run leaves, or all above `longest`.
    others = len(_other_days(request)) * session
    most = min(others / (1 - share), longest + others)
    taper = taper_weeks(event.distance_m, request.limits)
    phases = request.limits.phases
    layout = None if phases is None else phase_layout(phases, request.weeks)
    kept = {} if request.kept is None else {w.number: w.volume_m for w in request.kept.weeks}
    weeks: list[SkeletonWeek] = []
    volume = request.baseline.weekly_distance_m
    for number in range(1, request.weeks + 1):
        if number > request.weeks - taper:
            volume *= min(TAPER_SHARE, taper_week_max(request.limits))
            phase = Phase.TAPER
        else:
            volume = min(volume * WEEKLY_GROWTH, most)
            phase = Phase.BASE if number <= (request.weeks - taper) // 2 else Phase.BUILD
        if layout is not None:
            phase = layout[number - 1]
        # The week after a kept week grows from the kept week's volume.
        volume = kept.get(number, volume)
        # The long run of the event week is the event.
        last = number == request.weeks
        long_run = event.distance_m if last else min(volume * share, longest)
        if number == broken:
            volume = long_run / BROKEN_LONG_RUN_SHARE
        starts_on = request.starts_on + timedelta(weeks=number - 1)
        weeks.append(SkeletonWeek(number, starts_on, phase, volume, long_run))
    return weeks


def _sessions(
    request: ProposalRequest, week: SkeletonWeek, races: Sequence[TuneUpRace]
) -> list[RunSession]:
    """The long run, one threshold run and easy runs that share the rest of the week's volume.

    A tune-up race takes its day: the run of that day goes, the long run too on the long run
    day, and the race's distance comes off the rest. The threshold run on the day before any
    tune-up race is easy. A race that leaves the other runs past the session length is not
    supported.
    """

    def on_day(day: Weekday) -> date:
        return week.starts_on + timedelta(days=list(Weekday).index(day))

    race_days = {race.run_on for race in races}
    all_days = _other_days(request)
    hard = all_days[len(all_days) // 2] if len(all_days) > 1 else None
    days = [d for d in all_days if on_day(d) not in race_days]
    long_day = on_day(request.template.long_run_day)
    long_m = 0 if long_day in race_days else week.long_run_m
    race_m = sum(r.distance_m for r in races if week_of(week.starts_on, r.run_on) == 1)
    each = (week.volume_m - long_m - race_m) / len(days)

    def on(day: Weekday) -> RunSession:
        threshold = day == hard and on_day(day) + timedelta(days=1) not in race_days
        run_type = RunType.THRESHOLD if threshold else RunType.EASY
        description = "Threshold run" if threshold else ""
        steps = threshold_steps(each) if threshold else ()
        return RunSession(on_day(day), run_type, each, ZONE_OF[run_type], description, steps=steps)

    runs = list(map(on, days))
    if long_m:
        runs.append(RunSession(long_day, RunType.LONG, long_m, ZONE_OF[RunType.LONG]))
    return sorted(runs, key=lambda s: s.on)


def _event_week(request: ProposalRequest, week: SkeletonWeek, event: Event) -> list[RunSession]:
    """Easy runs on the run days before the event day. They share the week's volume less the
    event, each within the session length; none when the event fills the week."""
    days = [
        on
        for on in (week.starts_on + timedelta(days=n) for n in range(7))
        if on < event.run_on and list(Weekday)[on.weekday()] in request.template.run_days
    ]
    left = week.volume_m - event.distance_m
    if not days or left <= 0:
        return []
    each = min(
        left / len(days), _meters(request, request.template.max_session_min, PaceZoneName.EASY)
    )
    return [RunSession(on, RunType.EASY, each, ZONE_OF[RunType.EASY]) for on in days]


def _maintenance(request: ProposalRequest, *, broken: bool) -> Proposal:
    """The weeks from `first_week` to 4. The ramp starts from the baseline and the kept weeks."""
    target = request.weekly_target_m
    if target is None:
        msg = "A maintenance plan needs a weekly volume target."
        raise InvalidProposalError(msg)
    kept = () if request.kept is None else request.kept.weeks
    level = max([request.baseline.weekly_distance_m, *(week.volume_m for week in kept)])
    template = request.template
    # Each limit in full: the guardrails allow a little more, so the plan passes on the limit.
    longest = _longest(request, 1)
    session = _meters(request, template.max_session_min, PaceZoneName.EASY, 1)
    # The threshold run's steps run half easy and half at threshold (`threshold_steps`).
    threshold = _meters(request, template.max_session_min, PaceZoneName.THRESHOLD, 1)
    quality = 2 / (1 / session + 1 / threshold)
    most = _most(request, longest, session, quality)
    weeks = [
        SkeletonWeek(n, request.starts_on + timedelta(weeks=n - 1), Phase.BASE, 0, 0)
        for n in range(request.first_week, MAINTENANCE_WEEKS + 1)
    ]
    sessions: list[RunSession] = []
    for week in weeks:
        aim = target if level <= 0 else min(target, level * (1 + WEEKLY_INCREASE_MAX))
        volume = min(aim, most)
        level = max(level, volume, aim)
        if broken and week.number == MAINTENANCE_WEEKS:
            volume *= BROKEN_WEEK_SHARE
        sessions.extend(_maintenance_runs(request, week.starts_on, volume, longest, quality))
    hard_or_long = {s.on for s in sessions if s.run_type != RunType.EASY}
    lifts = [
        lift for week in weeks for lift in _lifts(request, week, hard_or_long)[:MAINTENANCE_LIFTS]
    ]
    numbers = [week.number for week in weeks]
    return Proposal(
        maintenance_weeks(request.starts_on, numbers, sessions, lifts),
        tuple(sessions),
        tuple(lifts),
    )


def _most(request: ProposalRequest, longest: float, session: float, quality: float) -> float:
    """The most volume a week can hold: a long run of the long run share at most, a threshold run of
    `LIGHT_QUALITY_SHARE_MAX` at most, and each easy run within the session length."""
    easy = max(len(_other_days(request)) - 1, 0) * session
    share = long_run_share_max(request.template, request.limits)
    return min(
        easy / (1 - share - LIGHT_QUALITY_SHARE_MAX),
        (easy + longest) / (1 - LIGHT_QUALITY_SHARE_MAX),
        (easy + quality) / (1 - share),
        easy + longest + quality,
    )


def threshold_steps(distance_m: float) -> tuple[RunStep, ...]:
    """A quarter warm-up, half at threshold and a quarter cool-down."""
    return (
        RunStep(StepKind.WARMUP, distance_m / 4),
        RunStep(StepKind.WORK, distance_m / 2),
        RunStep(StepKind.COOLDOWN, distance_m / 4),
    )


def _maintenance_runs(
    request: ProposalRequest, monday: date, volume: float, longest: float, quality: float
) -> list[RunSession]:
    """The long run, one threshold run and easy runs that share the rest of the volume."""
    days = _other_days(request)
    hard = days[len(days) // 2] if days else None
    easy_days = [d for d in days if d != hard]
    long_run = min(volume * long_run_share_max(request.template, request.limits), longest)
    threshold = min(volume * LIGHT_QUALITY_SHARE_MAX, quality) if hard else 0
    each = (volume - long_run - threshold) / len(easy_days) if easy_days else 0

    def on(day: Weekday) -> date:
        return monday + timedelta(days=list(Weekday).index(day))

    runs = [RunSession(on(d), RunType.EASY, each, ZONE_OF[RunType.EASY]) for d in easy_days]
    if hard is not None:
        runs.append(
            RunSession(
                on(hard),
                RunType.THRESHOLD,
                threshold,
                ZONE_OF[RunType.THRESHOLD],
                "Threshold run",
                steps=threshold_steps(threshold),
            )
        )
    long_day = on(request.template.long_run_day)
    runs.append(RunSession(long_day, RunType.LONG, long_run, ZONE_OF[RunType.LONG]))
    return sorted(runs, key=lambda s: s.on)


def _picks(exercises: tuple[Exercise, ...]) -> list[Exercise]:
    def first(group: ExerciseGroup, count: int) -> list[Exercise]:
        return [e for e in exercises if e.group == group][:count]

    return [
        *first(ExerciseGroup.LEGS, 2),
        *first(ExerciseGroup.CORE, 1),
        *first(ExerciseGroup.UPPER, 1),
    ]


def _lifts(
    request: ProposalRequest,
    week: SkeletonWeek,
    hard_or_long: set[date],
    race_days: Collection[date] = (),
) -> list[LiftingSession]:
    """One lift on each lifting day, but none on the day of a tune-up race in `race_days`."""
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
                request.rest_timers.for_group(e.group),
            )
            for e in picks
        )
        return LiftingSession(date, exercises, "Light lifting" if light or drop else "Lifting")

    lifts = [on(day) for day in Weekday if day in request.template.lifting_days]
    return [lift for lift in lifts if lift.on not in race_days]


class FakeLoginProbe:
    """Report a login without running the Claude CLI. It goes with the fake proposers."""

    def status(self) -> ClaudeLogin:
        return ClaudeLogin(logged_in=True, method="fake")
