"""The guardrail validator: it checks a proposal or a stored plan against the guardrails.

It never raises on a malformed proposal. It reports what it can check and skips the rest.
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, timedelta

from run_app.disruptions import disrupted_week, inside
from run_app.guardrail_limits import (
    LIFTING_DROP_MAX,
    LIGHT_QUALITY_SHARE_MAX,
    LONG_RUN_MATCH,
    MAINTENANCE_LIFTS,
    MAX_HARD_DAYS_IN_A_ROW,
    MINUTES_PER_SET,
    REDUCED_RUN_MAX_MIN,
    SICK_RAMP_SHARE,
    START_VOLUME_MIN,
    TUNE_UP_EASY_DAYS,
    VOLUME_MATCH,
    WEEKLY_INCREASE_MAX,
    WEEKLY_TARGET_MATCH,
    long_run_max_m,
    long_run_share_max,
    phase_layout,
    taper_week_max,
    taper_weeks,
    weekly_aims,
    within,
)
from run_app.lifting import exercise_name, heavy_legs
from run_app.lifting import minutes as lift_minutes
from run_app.models import (
    DisruptionMode,
    EquipmentProfile,
    Event,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    LiftingSession,
    PaceZoneName,
    PaceZones,
    Phase,
    PlanLimits,
    Proposal,
    RunSession,
    RunType,
    SessionState,
    SkeletonWeek,
    Weekday,
)
from run_app.niggles import (
    breaks,
    cap_m,
    capped,
    emptied,
    niggled_week,
    ruled_out_sets,
    severe,
)
from run_app.plan import plan_weeks, week_count, week_of, window_end
from run_app.sick import ramp_runs, week_before
from run_app.steps import step_problem, steps_minutes

HARD_RUNS = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})
"""The run types of a hard session. A long run is not a hard session."""

Rule = Callable[[Proposal, GuardrailContext], list[GuardrailFailure]]


def _percent(share: float) -> str:
    return f"{share * 100:.0f}%"


def _minutes(distance_m: float, zone_name: PaceZoneName, zones: PaceZones) -> float | None:
    for zone in zones.zones:
        if zone.name == zone_name:
            return distance_m / 1000 * zone.slow_s_per_km / 60
    return None


def session_minutes(session: RunSession, zones: PaceZones) -> float | None:
    """The minutes of a run session at the slow end of its pace zone, or of each step's zone for a
    session with steps. None with no such zone."""
    if session.steps:
        return steps_minutes(session, zones, slow=True)
    return _minutes(session.distance_m, session.pace_zone, zones)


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


def _start_volume(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Week 1 of an event plan starts near the baseline. None with no baseline."""
    baseline = context.baseline_weekly_m
    least = baseline * START_VOLUME_MIN
    return [
        GuardrailFailure(
            Guardrail.START_VOLUME,
            f"Week 1 is {_percent(week.volume_m / baseline)} of the baseline weekly volume "
            f"(min {_percent(START_VOLUME_MIN)}).",
            week.number,
        )
        for week in proposal.weeks
        if week.number == 1 and baseline > 0 and not within(least, week.volume_m)
    ]


def _event_week(context: GuardrailContext) -> int | None:
    """The week of the event, which some rules exempt. A maintenance plan has none."""
    event = context.event
    return None if event is None else week_count(context.starts_on, event.run_on)


def _long_run_share(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    event_week = _event_week(context)
    share = long_run_share_max(context.template, context.limits)
    return [
        GuardrailFailure(
            Guardrail.LONG_RUN_SHARE,
            f"The long run of week {week.number} is {_percent(week.long_run_m / week.volume_m)} "
            f"of the week (max {_percent(share)}).",
            week.number,
        )
        for week in proposal.weeks
        if week.number != event_week
        and week.volume_m > 0
        and not within(week.long_run_m, week.volume_m * share)
    ]


def _long_run_max(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """No long run is longer than the longest long run, when the runner or the plan type sets one.
    The event week is exempt: its long run is the event."""
    most = long_run_max_m(context.template, context.limits)
    if most is None:
        return []
    event_week = _event_week(context)
    failures = [
        GuardrailFailure(
            Guardrail.LONG_RUN_MAX,
            f"The long run of week {week.number} is {_percent(week.long_run_m / most)} of the "
            "longest long run.",
            week.number,
        )
        for week in proposal.weeks
        if week.number != event_week and not within(week.long_run_m, most)
    ]
    failures.extend(
        GuardrailFailure(
            Guardrail.LONG_RUN_MAX,
            f"The long run on {session.on} is {_percent(session.distance_m / most)} of the "
            "longest long run.",
            week_of(context.starts_on, session.on),
        )
        for session in proposal.sessions
        if session.run_type is RunType.LONG
        and _open(session.on, context)
        and not within(session.distance_m, most)
    )
    return failures


def _hard_days(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures: list[GuardrailFailure] = []
    hard_days = sorted({s.on for s in proposal.sessions if s.run_type in HARD_RUNS})
    in_a_row = 0
    previous: date | None = None
    for day in hard_days:
        in_a_row = in_a_row + 1 if previous == day - timedelta(days=1) else 1
        if in_a_row == MAX_HARD_DAYS_IN_A_ROW + 1 and _open(day, context):
            failures.append(
                GuardrailFailure(
                    Guardrail.HARD_DAYS,
                    f"Hard sessions on consecutive days up to {day.strftime('%A')} {day}.",
                    week_of(context.starts_on, day),
                )
            )
        previous = day
    event = context.event
    if event is not None and _event_week(context) in _window(context):
        # The goal event, as a tune-up race, has no hard session in the days before it.
        failures.extend(
            GuardrailFailure(
                Guardrail.HARD_DAYS,
                f"A hard session on {s.on.strftime('%A')} {s.on}, before the event {event.name} "
                f"on {event.run_on}.",
                week_of(context.starts_on, s.on),
            )
            for s in proposal.sessions
            if s.run_type in HARD_RUNS and 0 < (event.run_on - s.on).days <= TUNE_UP_EASY_DAYS
        )
    return failures


def _heavy_legs(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    hard_or_long = {s.on for s in proposal.sessions if s.run_type in HARD_RUNS | {RunType.LONG}}
    return [
        GuardrailFailure(
            Guardrail.HEAVY_LEGS,
            f"Heavy legs lifting on {lift.on.strftime('%A')} {lift.on}, the day before a hard "
            "session or a long run.",
            week_of(context.starts_on, lift.on + timedelta(days=1)),
        )
        for lift in proposal.lifts
        if heavy_legs(lift)
        and lift.on + timedelta(days=1) in hard_or_long
        and _open(lift.on + timedelta(days=1), context)
    ]


def _tune_up(proposal: Proposal, context: GuardrailContext, event: Event) -> list[GuardrailFailure]:
    """Each tune-up race is one race session on its date with its distance, alone on its day, and
    with no hard session in the `TUNE_UP_EASY_DAYS` before it. Every race session is a tune-up
    race. A hard session before a race fails in its own week."""
    failures: list[GuardrailFailure] = []

    def fail(detail: str, on: date) -> None:
        failures.append(GuardrailFailure(Guardrail.TUNE_UP, detail, week_of(context.starts_on, on)))

    races = [s for s in proposal.sessions if s.run_type == RunType.RACE]
    for race in event.tune_ups:
        same = [
            s for s in races if s.on == race.run_on and abs(s.distance_m - race.distance_m) <= 1
        ]
        if len(same) != 1:
            fail(
                f"The tune-up race {race.name} must be one fixed session on {race.run_on}.",
                race.run_on,
            )
        if any(
            s.on == race.run_on and s.run_type != RunType.RACE for s in proposal.sessions
        ) or any(lift.on == race.run_on for lift in proposal.lifts):
            fail(
                f"Another session on {race.run_on}, the day of the tune-up race {race.name}.",
                race.run_on,
            )
        for s in proposal.sessions:
            if s.run_type in HARD_RUNS and 0 < (race.run_on - s.on).days <= TUNE_UP_EASY_DAYS:
                fail(
                    f"A hard session on {s.on.strftime('%A')} {s.on}, before the tune-up race "
                    f"{race.name} on {race.run_on}.",
                    s.on,
                )
    dates = {(race.run_on, race.distance_m) for race in event.tune_ups}
    for s in races:
        if not any(on == s.on and abs(s.distance_m - m) <= 1 for on, m in dates):
            fail(f"A race session on {s.on} that is not a tune-up race.", s.on)
    return failures


def _taper(proposal: Proposal, event: Event, limits: PlanLimits) -> list[GuardrailFailure]:
    failures: list[GuardrailFailure] = []
    weeks = sorted(proposal.weeks, key=lambda w: w.number)
    count = taper_weeks(event.distance_m, limits)
    most = taper_week_max(limits)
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
            and not within(week.volume_m, before.volume_m * most)
        ):
            failures.append(
                GuardrailFailure(
                    Guardrail.TAPER,
                    f"Taper week {week.number} is {_percent(week.volume_m / before.volume_m)} of "
                    f"the week before (max {_percent(most)}).",
                    week.number,
                )
            )
    return failures


def _phases(proposal: Proposal, context: GuardrailContext, event: Event) -> list[GuardrailFailure]:
    """Each skeleton week has the phase of the plan type's layout, when the plan has a plan
    type."""
    phases = context.limits.phases
    if phases is None:
        return []
    layout = phase_layout(phases, week_count(context.starts_on, event.run_on))
    if layout is None:
        least = phases[2] + phases[3] + 1
        return [GuardrailFailure(Guardrail.PHASES, f"The plan type needs at least {least} weeks.")]
    return [
        GuardrailFailure(
            Guardrail.PHASES,
            f"Week {week.number} must be a {layout[week.number - 1]} week, not {week.phase}: the "
            "plan type has its phases.",
            week.number,
        )
        for week in proposal.weeks
        if 0 < week.number <= len(layout) and week.phase != layout[week.number - 1]
    ]


def _disruptions(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Only a planned session counts: a skipped, done or missed one in a range is no failure."""
    failures: list[GuardrailFailure] = []
    for disruption in context.disruptions:
        failures.extend(
            GuardrailFailure(
                Guardrail.DISRUPTIONS,
                f"A lifting session on {lift.on} is in the {disruption.mode} disruption.",
                week_of(context.starts_on, lift.on),
            )
            for lift in proposal.lifts
            if inside(disruption, lift.on) and lift.state is SessionState.PLANNED
        )
        for session in proposal.sessions:
            if not inside(disruption, session.on) or session.state is not SessionState.PLANNED:
                continue
            # A race on a sick day is a fixed session: the runner decides.
            if session.run_type is RunType.RACE and disruption.mode is DisruptionMode.SICK:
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
    return [*failures, *_ramps(proposal, context), *_niggles(proposal, context)]


def _niggles(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Each planned session from the start of an open niggle holds its limits (`breaks`). A
    race, and a done, linked or marked session, is the runner's to decide."""
    return [
        GuardrailFailure(Guardrail.DISRUPTIONS, detail, week_of(context.starts_on, s.on))
        for s in (*proposal.sessions, *proposal.lifts)
        if (detail := breaks(s, context.niggles, context.zones)) is not None
    ]


def _ramps(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """The ramp after an ended sick entry holds easy runs only, and they add up to at most
    `SICK_RAMP_SHARE` of the week before the entry, as well again wrote it. A sick entry that is
    still open has no ramp yet."""
    failures: list[GuardrailFailure] = []
    for ended in context.disruptions:
        if ended.mode is not DisruptionMode.SICK or ended.still_open or ended.ends_on is None:
            continue
        others = [d for d in context.disruptions if d is not ended]
        runs = ramp_runs(proposal.sessions, ended, others)
        failures.extend(
            GuardrailFailure(
                Guardrail.DISRUPTIONS,
                f"The run on {s.on} is in the ramp after sick: only easy runs.",
                week_of(context.starts_on, s.on),
            )
            for s in runs
            if s.run_type in HARD_RUNS
        )
        level = week_before(proposal.weeks, context.starts_on, context.baseline_weekly_m, ended)
        first = ended.ends_on + timedelta(days=1)
        if level > 0 and sum(s.distance_m for s in runs) > SICK_RAMP_SHARE * level + 1:
            failures.append(
                GuardrailFailure(
                    Guardrail.DISRUPTIONS,
                    f"The runs of the ramp after sick from {first} add up to more than "
                    f"{SICK_RAMP_SHARE:.0%} of the week before it.",
                    week_of(context.starts_on, first),
                )
            )
    return failures


_NOT_ALLOWED = {
    EquipmentProfile.HOME: "an approved exercise that the home gym gear allows",
    EquipmentProfile.GYM: "an exercise that the gym profile allows",
}


def _exercises(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Each lifting session against the exercises that its own equipment profile allows."""
    allowed = {
        EquipmentProfile.HOME: context.exercises,
        EquipmentProfile.GYM: context.gym_exercises,
    }
    return [
        GuardrailFailure(
            Guardrail.EXERCISES,
            f"The lifting session on {lift.on} has {exercise_name(e.exercise)}, which is not "
            f"{_NOT_ALLOWED[lift.profile]}.",
            week_of(context.starts_on, lift.on),
        )
        for lift in proposal.lifts
        for e in lift.exercises
        if e.exercise not in allowed[lift.profile]
    ]


def _lifting_load(proposal: Proposal, _: GuardrailContext) -> list[GuardrailFailure]:
    build = [w.lift_sets for w in proposal.weeks if w.phase == Phase.BUILD and w.lift_sets > 0]
    if not build:
        return []
    lowest = min(build)
    return [
        GuardrailFailure(
            Guardrail.LIFTING_LOAD,
            f"The lifting load of {week.phase} week {week.number} is {week.lift_sets} sets (max "
            f"{_percent(LIFTING_DROP_MAX)} of the lowest build week with lifting, {lowest} sets).",
            week.number,
        )
        for week in sorted(proposal.weeks, key=lambda w: w.number)
        if week.phase in {Phase.PEAK, Phase.TAPER}
        and not within(week.lift_sets, lowest * LIFTING_DROP_MAX)
    ]


def _skeleton_weeks(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    count = context.recovery_weeks or plan_weeks(context.starts_on, context.event)
    numbers = sorted(week.number for week in proposal.weeks)
    if numbers == list(range(1, count + 1)):
        return []
    return [
        GuardrailFailure(
            Guardrail.SKELETON_WEEKS,
            f"The skeleton must have weeks 1 to {count}, one each; it has {len(numbers)} weeks.",
        )
    ]


def _window(context: GuardrailContext) -> range:
    """The week numbers of the detail window: to the plan's stored end, else that of a new plan.
    Every week of a recovery block has sessions."""
    end = window_end(context.event, context.detail_through)
    return range(1, (context.recovery_weeks or end) + 1)


def _sessions_by_week(proposal: Proposal, context: GuardrailContext) -> dict[int, list[RunSession]]:
    """The sessions of each week, with an empty list for each week of the detail window."""
    weeks: dict[int, list[RunSession]] = {number: [] for number in _window(context)}
    for session in proposal.sessions:
        weeks.setdefault(week_of(context.starts_on, session.on), []).append(session)
    return weeks


def _home_weeks(proposal: Proposal, context: GuardrailContext) -> dict[int, list[RunSession]]:
    """The sessions of each week as the rules about a week count them, with `home_runs`. The rules
    about a day read the day on which a carried run is run."""
    return _sessions_by_week(replace(proposal, sessions=home_runs(proposal.sessions)), context)


def home_runs(sessions: Sequence[RunSession]) -> tuple[RunSession, ...]:
    """The runs with each carried run on the day that it comes from, in place of the short run
    there. With no carried run, the runs as they are."""
    homes = {s.carried_from for s in sessions}
    return tuple(
        s if s.carried_from is None else replace(s, on=s.carried_from)
        for s in sessions
        if s.carried_from is not None or s.run_type is RunType.RACE or s.on not in homes
    )


def _received(proposal: Proposal, context: GuardrailContext) -> frozenset[int]:
    """The weeks that gave up an easy run for a carried run of another week. Such a week may hold
    less than its skeleton, never more."""
    return frozenset(received_weeks(proposal.sessions, context.starts_on))


def received_weeks(sessions: Sequence[RunSession], starts_on: date) -> set[int]:
    """The weeks of a plan from `starts_on` in which a carried run of another week is run."""
    return {
        week_of(starts_on, s.on)
        for s in sessions
        if s.carried_from is not None
        and week_of(starts_on, s.carried_from) != week_of(starts_on, s.on)
    }


def _detail_window(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Tune-up races are fixed sessions: they may fall in any week, and do not fill a week.

    The event week in the window has sessions only before the event day, and may have none.
    """
    window = _window(context)
    event_week = _event_week(context)
    proposal = replace(
        proposal, sessions=tuple(s for s in proposal.sessions if s.run_type != RunType.RACE)
    )
    failures = [
        GuardrailFailure(
            Guardrail.DETAIL_WINDOW,
            f"Week {number} has no sessions."
            if number in window
            else f"Week {number} has sessions: only weeks 1 to {window[-1]} have sessions.",
            number,
        )
        for number, sessions in sorted(_sessions_by_week(proposal, context).items())
        if (number in window) != bool(sessions) and not (number == event_week and number in window)
    ]
    failures.extend(
        GuardrailFailure(
            Guardrail.DETAIL_WINDOW,
            f"A lifting session in week {number}: only weeks 1 to {window[-1]} have sessions.",
            number,
        )
        for lift in proposal.lifts
        if (number := week_of(context.starts_on, lift.on)) not in window
    )
    event = context.event
    if (
        event is not None
        and event_week in window
        and any(
            week_of(context.starts_on, s.on) == event_week and s.on >= event.run_on
            for s in (*proposal.sessions, *proposal.lifts)
        )
    ):
        failures.append(
            GuardrailFailure(
                Guardrail.DETAIL_WINDOW,
                f"Week {event_week} is the event week: no session on or after the event day.",
                event_week,
            )
        )
    return failures


def _weekday(on: date) -> Weekday:
    return list(Weekday)[on.weekday()]


def _open(on: date, context: GuardrailContext) -> bool:
    """Whether a session on `on` is the plan's to answer for: in a replan, the sessions before
    its first day stay as they were, so a rule on one of them alone does not count."""
    return context.first_day is None or on >= context.first_day


def _run_days(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    return [
        GuardrailFailure(
            Guardrail.RUN_DAYS,
            f"A run on {session.on.strftime('%A')} {session.on}, which is not a run day.",
            week_of(context.starts_on, session.on),
        )
        for session in proposal.sessions
        if session.run_type != RunType.RACE
        and _open(session.on, context)
        and _weekday(session.on) not in context.template.run_days
    ]


def _lifting_days(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures = [
        GuardrailFailure(
            Guardrail.LIFTING_DAYS,
            f"A lifting session on {lift.on.strftime('%A')} {lift.on}, which is not a lifting day.",
            week_of(context.starts_on, lift.on),
        )
        for lift in proposal.lifts
        if _open(lift.on, context) and _weekday(lift.on) not in context.template.lifting_days
    ]
    failures.extend(
        GuardrailFailure(
            Guardrail.LIFTING_DAYS,
            f"{count} lifting sessions on {on}: one a day at most.",
            week_of(context.starts_on, on),
        )
        for on, count in sorted(Counter(lift.on for lift in proposal.lifts).items())
        if count > 1
    )
    return failures


def _long_run_day(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """A week with a tune-up race may have no long run. The event is the long run of its week,
    which has no long run session."""
    day = context.template.long_run_day
    event_week = _event_week(context)
    weeks = _home_weeks(proposal, context)
    failures: list[GuardrailFailure] = []
    if event_week in _window(context) and any(
        s.run_type == RunType.LONG for s in weeks.get(event_week or 0, [])
    ):
        failures.append(
            GuardrailFailure(
                Guardrail.LONG_RUN_DAY,
                f"Week {event_week} is the event week: the event is its long run, so it has no "
                "long run session.",
                event_week,
            )
        )
    return failures + [
        GuardrailFailure(
            Guardrail.LONG_RUN_DAY,
            f"Week {number} must have one long run, on {day.capitalize()}.",
            number,
        )
        for number, sessions in sorted(weeks.items())
        if number in _window(context)
        and number != event_week
        and list(map(_weekday, longs := _long_days(sessions))) != [day]
        and not (longs == [] and any(s.run_type == RunType.RACE for s in sessions))
        and not (longs == [] and _disrupted(context, number))
        and not _replanned_long_run(longs, number, context)
    ]


def _long_days(sessions: list[RunSession]) -> list[date]:
    return [s.on for s in sessions if s.run_type == RunType.LONG]


def _replanned_long_run(longs: list[date], number: int, context: GuardrailContext) -> bool:
    """In the week of a replan's first day, a long run before that day stays as the week's long
    run on any day; with the long run day before it, the week may have none."""
    first = context.first_day
    if first is None or week_of(context.starts_on, first) != number:
        return False
    if longs == []:
        monday = context.starts_on + timedelta(weeks=number - 1)
        return monday + timedelta(days=list(Weekday).index(context.template.long_run_day)) < first
    return len(longs) == 1 and longs[0] < first


def _session_length(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    template = context.template
    failures = [
        GuardrailFailure(
            Guardrail.SESSION_LENGTH,
            f"The run on {session.on} takes {minutes:.0f} min at the slow end of its pace zone "
            f"(max {limit} min).",
            week_of(context.starts_on, session.on),
        )
        for session in proposal.sessions
        if session.run_type != RunType.RACE
        and _open(session.on, context)
        and (minutes := session_minutes(session, context.zones)) is not None
        and not within(
            minutes,
            limit := template.max_long_run_min
            if session.run_type == RunType.LONG
            else template.max_session_min,
        )
    ]
    event_week = _event_week(context)
    failures.extend(
        GuardrailFailure(
            Guardrail.SESSION_LENGTH,
            f"The long run of week {week.number} takes {minutes:.0f} min at an easy pace "
            f"(max {template.max_long_run_min} min).",
            week.number,
        )
        for week in proposal.weeks
        if week.number != event_week
        and (minutes := _minutes(week.long_run_m, PaceZoneName.EASY, context.zones)) is not None
        and not within(minutes, template.max_long_run_min)
    )
    failures.extend(
        GuardrailFailure(
            Guardrail.SESSION_LENGTH,
            f"The lifting session on {lift.on} takes {length:.0f} min at "
            f"{MINUTES_PER_SET} min a set (max {template.max_session_min} min).",
            week_of(context.starts_on, lift.on),
        )
        for lift in proposal.lifts
        if _open(lift.on, context)
        and not within(length := lift_minutes(lift), template.max_session_min)
    )
    return failures


def _steps(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Each hard session's steps are in order and add up to its distance; no other run has
    steps."""
    return [
        GuardrailFailure(
            Guardrail.STEPS,
            f"The {session.run_type} run on {session.on}: {problem}",
            week_of(context.starts_on, session.on),
        )
        for session in proposal.sessions
        if _open(session.on, context) and (problem := step_problem(session)) is not None
    ]


def _off_by(value: float, target: float, share: float) -> bool:
    return not within(abs(value - target), target * share)


def _lift_sets(proposal: Proposal, context: GuardrailContext, number: int) -> int:
    """The sets of the lifting sessions of week `number`."""
    return sum(
        e.sets
        for lift in proposal.lifts
        if week_of(context.starts_on, lift.on) == number
        for e in lift.exercises
    )


def _event_week_volume(
    week: SkeletonWeek, sessions: list[RunSession], event: Event
) -> list[GuardrailFailure]:
    """The runs of the event week and the event are at most its volume, +`VOLUME_MATCH`. There
    is no lower bound: the days before the event may hold less."""
    if within(
        sum(s.distance_m for s in sessions) + event.distance_m, week.volume_m * (1 + VOLUME_MATCH)
    ):
        return []
    return [
        GuardrailFailure(
            Guardrail.VOLUME_MATCH,
            f"The runs of event week {week.number} and the event must add up to at most its "
            f"volume, +{_percent(VOLUME_MATCH)}.",
            week.number,
        )
    ]


def _volume_match(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """The sessions of each week of the detail window against its skeleton week. The event week
    has an upper bound only, as `_event_week_volume` says."""
    skeleton: dict[int, SkeletonWeek] = {week.number: week for week in proposal.weeks}
    received = _received(proposal, context)
    failures: list[GuardrailFailure] = []
    for number, sessions in sorted(_home_weeks(proposal, context).items()):
        week = skeleton.get(number)
        if number not in _window(context) or week is None or not sessions:
            continue
        if context.event is not None and number == _event_week(context):
            failures.extend(_event_week_volume(week, sessions, context.event))
            continue
        total = sum(s.distance_m for s in sessions)
        # A disruption shortens the runs of its week, and so does a niggle that caps a run, and a
        # carried run takes an easy run from its week: only the upper bound holds there.
        cut = min(total + _cut_m(sessions, week, context), week.volume_m)
        less = total < week.volume_m and (
            _disrupted(context, number)
            or number in received
            or not _off_by(cut, week.volume_m, VOLUME_MATCH)
        )
        if _off_by(total, week.volume_m, VOLUME_MATCH) and not less:
            failures.append(
                GuardrailFailure(
                    Guardrail.VOLUME_MATCH,
                    f"The sessions of week {number} must add up to its volume, "
                    f"±{_percent(VOLUME_MATCH)}.",
                    number,
                )
            )
        # The ramp after a sick entry shortens the long run of its week: never longer, then. A
        # carried run was as long as its week planned it, and only a later ramp shortens it.
        sick = [d for d in context.disruptions if d.mode is DisruptionMode.SICK]
        eased = disrupted_week(context.starts_on, sick, number)
        if any(
            _off_by(s.distance_m, week.long_run_m, LONG_RUN_MATCH)
            and not (
                s.distance_m < week.long_run_m
                and (eased or s.carried_from is not None or _long_capped(s, week, context))
            )
            for s in sessions
            if s.run_type == RunType.LONG
        ):
            failures.append(
                GuardrailFailure(
                    Guardrail.VOLUME_MATCH,
                    f"The long run of week {number} must match its skeleton long run, "
                    f"±{_percent(LONG_RUN_MATCH)}.",
                    number,
                )
            )
    for number in _window(context):
        week = skeleton.get(number)
        sets = _lift_sets(proposal, context, number)
        # A niggle removes exercises: the week may hold fewer sets by those sets only.
        removed = sum(
            ruled_out_sets(lift, context.niggles)
            for lift in proposal.lifts
            if week_of(context.starts_on, lift.on) == number
        )
        fewer = (
            week is not None
            and sets < week.lift_sets
            and not _off_by(min(sets + removed, week.lift_sets), week.lift_sets, VOLUME_MATCH)
        )
        if week is not None and _off_by(sets, week.lift_sets, VOLUME_MATCH) and not fewer:
            failures.append(
                GuardrailFailure(
                    Guardrail.VOLUME_MATCH,
                    f"The sets of the lifting sessions of week {number} must add up to its "
                    f"lifting load, ±{_percent(VOLUME_MATCH)}.",
                    number,
                )
            )
    event = context.event
    event_week = skeleton.get(_event_week(context) or 0)
    if (
        event is not None
        and event_week is not None
        and _off_by(event_week.long_run_m, event.distance_m, LONG_RUN_MATCH)
    ):
        failures.append(
            GuardrailFailure(
                Guardrail.VOLUME_MATCH,
                f"The long run of week {event_week.number} is the event: it must match its "
                f"distance, ±{_percent(LONG_RUN_MATCH)}.",
                event_week.number,
            )
        )
    return failures


def _weekly_target(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Each week from `first_week` against its aim from `weekly_aims`."""
    target = context.weekly_target_m
    if target is None:
        return [GuardrailFailure(Guardrail.WEEKLY_TARGET, "The plan has no weekly volume target.")]
    failures: list[GuardrailFailure] = []
    volumes = [(week.number, week.volume_m) for week in proposal.weeks]
    aims = weekly_aims(context.baseline_weekly_m, target, volumes, context.first_week)
    for week in sorted(proposal.weeks, key=lambda w: w.number):
        if (aim := aims.get(week.number)) is None:
            continue
        if not within(aim * (1 - WEEKLY_TARGET_MATCH), week.volume_m) or not within(
            week.volume_m, target * (1 + WEEKLY_TARGET_MATCH)
        ):
            failures.append(
                GuardrailFailure(
                    Guardrail.WEEKLY_TARGET,
                    f"Week {week.number} is {_percent(week.volume_m / aim)} of its aim (from "
                    f"{_percent(1 - WEEKLY_TARGET_MATCH)} of the aim to "
                    f"{_percent(1 + WEEKLY_TARGET_MATCH)} of the weekly volume target).",
                    week.number,
                )
            )
    return failures


def _light_quality(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Each week has one hard session: a threshold run of at most its share of the week. A week
    with a day in a disruption may have none, and its share counts from its skeleton volume at
    least, which the rules of the disruption never lower. So does the share of a week that gave up
    an easy run for a carried run. In a week of an open niggle the share
    counts from its runs and what the niggle's caps can have taken (`_cut_m`) at most."""
    failures: list[GuardrailFailure] = []
    weeks = _home_weeks(proposal, context)
    received = _received(proposal, context)
    skeleton = {week.number: week for week in proposal.weeks}
    for number in _window(context):
        sessions = weeks[number]
        hard = [s for s in sessions if s.run_type in HARD_RUNS]
        volume = sum(s.distance_m for s in sessions)
        disrupted = _disrupted(context, number)
        if (week := skeleton.get(number)) is not None:
            whole = disrupted or number in received
            cut = week.volume_m if whole else volume + _cut_m(sessions, week, context)
            volume = max(volume, min(cut, week.volume_m))
        if not hard and (disrupted or _severe(context, number)):
            continue
        if [s.run_type for s in hard] != [RunType.THRESHOLD]:
            detail = (
                f"Week {number} must have one light quality session, a threshold run, and no "
                f"other hard session. It has {', '.join(s.run_type for s in hard) or 'none'}."
            )
        elif not within(hard[0].distance_m, volume * LIGHT_QUALITY_SHARE_MAX):
            detail = (
                f"The threshold run of week {number} is {_percent(hard[0].distance_m / volume)} "
                f"of the week (max {_percent(LIGHT_QUALITY_SHARE_MAX)})."
            )
        else:
            continue
        failures.append(GuardrailFailure(Guardrail.LIGHT_QUALITY, detail, number))
    return failures


def _lifting_sessions(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """Each week has `MAINTENANCE_LIFTS` lifts, or one on each lifting day outside a disruption
    when it has fewer. None with no approved exercises. A skipped lift does not count."""
    failures: list[GuardrailFailure] = []
    for number in _window(context):
        monday = context.starts_on + timedelta(weeks=number - 1)
        days = [
            on
            for on in (monday + timedelta(days=d) for d in range(7))
            if _weekday(on) in context.template.lifting_days
            and _open(on, context)
            and not any(inside(disruption, on) for disruption in context.disruptions)
        ]
        own = [
            lift
            for lift in proposal.lifts
            if week_of(context.starts_on, lift.on) == number
            and lift.state is not SessionState.SKIPPED
        ]
        # In a replan, the lifts before its first day stay, on any day.
        kept = sum(not _open(lift.on, context) for lift in own)
        expected = min(MAINTENANCE_LIFTS, kept + len(days)) if context.exercises else 0
        count = len(own)
        # An open niggle may skip a lift with no exercise left, never add one. A lift on a day of
        # a disruption or a sick entry is never the niggle's.
        emptied_lifts = sum(
            week_of(context.starts_on, lift.on) == number
            and emptied(lift, context.niggles)
            and not any(inside(disruption, lift.on) for disruption in context.disruptions)
            for lift in proposal.lifts
        )
        if count != expected and not (count < expected <= count + emptied_lifts):
            failures.append(
                GuardrailFailure(
                    Guardrail.LIFTING_SESSIONS,
                    f"Week {number} must have {expected} lifting sessions; it has {count}.",
                    number,
                )
            )
    return failures


def _recovery(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """A recovery block has easy runs in the easy zone only, and mobility in place of lifting in
    week 1."""
    failures = [
        GuardrailFailure(
            Guardrail.RECOVERY,
            f"A {s.run_type} run in the {s.pace_zone} zone on {s.on}: a recovery block has easy "
            "runs in the easy zone only.",
            week_of(context.starts_on, s.on),
        )
        for s in proposal.sessions
        if s.run_type is not RunType.EASY or s.pace_zone is not PaceZoneName.EASY
    ]
    failures.extend(
        GuardrailFailure(
            Guardrail.RECOVERY,
            f"A lifting session on {lift.on}: week 1 of a recovery block has mobility in place of "
            "lifting.",
            1,
        )
        for lift in proposal.lifts
        if week_of(context.starts_on, lift.on) == 1
    )
    return failures


def _no_failures(_: Proposal, __: GuardrailContext) -> list[GuardrailFailure]:
    return []


GUARDRAILS: dict[Guardrail, Rule] = {
    Guardrail.WEEKLY_INCREASE: _weekly_increase,
    Guardrail.LONG_RUN_SHARE: _long_run_share,
    Guardrail.LONG_RUN_MAX: _long_run_max,
    Guardrail.HARD_DAYS: _hard_days,
    Guardrail.HEAVY_LEGS: _heavy_legs,
    Guardrail.DISRUPTIONS: _disruptions,
    Guardrail.EXERCISES: _exercises,
}
"""The guardrails of the specification for every plan. `_kind_rules` adds those of its kind."""

STRUCTURE_RULES: dict[Guardrail, Rule] = {
    Guardrail.SKELETON_WEEKS: _skeleton_weeks,
    Guardrail.DETAIL_WINDOW: _detail_window,
    Guardrail.RUN_DAYS: _run_days,
    Guardrail.LIFTING_DAYS: _lifting_days,
    Guardrail.LONG_RUN_DAY: _long_run_day,
    Guardrail.SESSION_LENGTH: _session_length,
    Guardrail.STEPS: _steps,
    Guardrail.VOLUME_MATCH: _volume_match,
}
"""The rules on the shape of a plan: its weeks, its detail window and the weekly template.

`proposal_shape` is not here: the plan build sets it when Claude's answer does not fit the schema.
"""


def _kind_rules(context: GuardrailContext) -> dict[Guardrail, Rule]:
    """The rules of the plan's kind. This is the one place that picks rules by kind.

    An event plan starts near the baseline, holds its tune-up races, tapers and lowers its
    lifting load in the peak and taper weeks. A maintenance plan, with no event, holds its weekly
    volume target, one light quality session and its lifting sessions each week. A recovery
    block, with `recovery_weeks` and no event, has easy runs only, no lifting session in week 1,
    and no long run.
    """
    if context.recovery_weeks is not None:
        return {Guardrail.RECOVERY: _recovery, Guardrail.LONG_RUN_DAY: _no_failures}
    event = context.event
    if event is None:
        return {
            Guardrail.WEEKLY_TARGET: _weekly_target,
            Guardrail.LIGHT_QUALITY: _light_quality,
            Guardrail.LIFTING_SESSIONS: _lifting_sessions,
        }
    return {
        Guardrail.START_VOLUME: _start_volume,
        Guardrail.TUNE_UP: lambda proposal, context: _tune_up(proposal, context, event),
        Guardrail.TAPER: lambda proposal, context: _taper(proposal, event, context.limits),
        Guardrail.PHASES: lambda proposal, context: _phases(proposal, context, event),
        Guardrail.LIFTING_LOAD: _lifting_load,
    }


def _disrupted(context: GuardrailContext, number: int) -> bool:
    """Whether week `number` has a day in a disruption. The rules of a disruption skip and
    shorten its sessions, so such a week may hold less than its skeleton: less volume, no hard
    session, and no long run (a shorter one only in a week of a sick entry or its ramp). It may
    never hold more, and every other rule applies to it. The ramp after a sick entry counts as
    its days."""
    return disrupted_week(context.starts_on, context.disruptions, number)


def _cut_m(sessions: list[RunSession], week: SkeletonWeek, context: GuardrailContext) -> float:
    """What the caps of open niggles took from the runs of the week: each run that an open niggle
    caps, from the distance that the rule kept with it (`uncapped_m`). A missing run, or one with
    no kept distance, takes nothing away. The week before the caps must pass too: a kept distance
    counts only while an open niggle caps the run, and only when it passes `_session_length` in
    the zone that the rule kept with it (a long run: its skeleton long run), and none counts when
    the runs with them add up to more than the week's volume allows."""

    def kept(s: RunSession) -> bool:
        if s.run_type is RunType.LONG:
            return within(s.uncapped_m or 0, week.long_run_m * (1 + LONG_RUN_MATCH))
        minutes = _minutes(s.uncapped_m or 0, s.uncapped_zone or s.pace_zone, context.zones)
        return minutes is not None and within(minutes, context.template.max_session_min)

    cut = sum(
        s.uncapped_m - s.distance_m
        for s in sessions
        if s.uncapped_m is not None and s.distance_m < s.uncapped_m and kept(s)
        if capped(s, context.niggles, context.zones)
    )
    total = sum(s.distance_m for s in sessions) + cut
    return 0.0 if total > week.volume_m and _off_by(total, week.volume_m, VOLUME_MATCH) else cut


def _long_capped(run: RunSession, week: SkeletonWeek, context: GuardrailContext) -> bool:
    """Whether an open niggle capped the long run: its skeleton long run is over the cap, and the
    run is at the cap."""
    cap = cap_m(run, context.niggles, context.zones)
    return cap is not None and week.long_run_m > cap and capped(run, context.niggles, context.zones)


def _severe(context: GuardrailContext, number: int) -> bool:
    """Whether a niggle at `NIGGLE_HARD_SEVERITY` or more limits week `number`: it removes every
    hard session."""
    return severe([n for n in context.niggles if niggled_week(context.starts_on, (n,), number)])


def _counts(failure: GuardrailFailure, context: GuardrailContext) -> bool:
    week = failure.week
    return week is None or week >= context.first_week


def check(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """The guardrails that the proposal breaks. An empty list means that it passes.

    Failures in a week before `context.first_week` do not count. A week with a day in a
    disruption may hold less than its skeleton (`_disrupted`).
    """
    rules = {**GUARDRAILS, **STRUCTURE_RULES, **_kind_rules(context)}
    run = _without_excused(proposal, context)
    return [
        failure
        for guardrail in Guardrail
        if (rule := rules.get(guardrail)) is not None
        for failure in rule(run if guardrail in EXCUSED_RULES else proposal, context)
        if _counts(failure, context)
    ]


EXCUSED_RULES = frozenset(
    {Guardrail.HARD_DAYS, Guardrail.HEAVY_LEGS, Guardrail.SESSION_LENGTH, Guardrail.LIGHT_QUALITY}
)
"""The rules on hard sessions and session length. They leave out a session that a disruption
skipped: it will not be run. The volume and shape rules still count it as planned."""


def _without_excused(proposal: Proposal, context: GuardrailContext) -> Proposal:
    """The proposal with no session that is skipped on a day in a disruption."""

    def excused(s: RunSession | LiftingSession) -> bool:
        return s.state is SessionState.SKIPPED and any(inside(d, s.on) for d in context.disruptions)

    return replace(
        proposal,
        sessions=tuple(s for s in proposal.sessions if not excused(s)),
        lifts=tuple(s for s in proposal.lifts if not excused(s)),
    )
