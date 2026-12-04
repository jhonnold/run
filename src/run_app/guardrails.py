"""The guardrail validator: it checks a proposal or a stored plan against the guardrails.

It never raises on a malformed proposal. It reports what it can check and skips the rest.
"""

from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta

from run_app.guardrail_limits import (
    LIFTING_DROP_MAX,
    LONG_RUN_MATCH,
    LONG_RUN_SHARE_MAX,
    MAX_HARD_DAYS_IN_A_ROW,
    MINUTES_PER_SET,
    REDUCED_RUN_MAX_MIN,
    TAPER_WEEK_MAX,
    VOLUME_MATCH,
    WEEKLY_INCREASE_MAX,
    taper_weeks,
    within,
)
from run_app.lifting import exercise_name, heavy_legs
from run_app.lifting import minutes as lift_minutes
from run_app.models import (
    Disruption,
    DisruptionMode,
    EquipmentProfile,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    PaceZoneName,
    PaceZones,
    Phase,
    Proposal,
    RunSession,
    RunType,
    SkeletonWeek,
    Weekday,
)
from run_app.plan import DETAIL_WEEKS, week_count, week_of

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
    """The minutes of a run session at the slow end of its pace zone. None with no such zone."""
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
        for lift in proposal.lifts
        if heavy_legs(lift) and lift.on + timedelta(days=1) in hard_or_long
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
            for lift in proposal.lifts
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
    count = week_count(context.starts_on, context.event.run_on)
    numbers = sorted(week.number for week in proposal.weeks)
    if numbers == list(range(1, count + 1)):
        return []
    return [
        GuardrailFailure(
            Guardrail.SKELETON_WEEKS,
            f"The skeleton must have weeks 1 to {count}, one each; it has {len(numbers)} weeks.",
        )
    ]


_WINDOW = range(1, DETAIL_WEEKS + 1)


def _sessions_by_week(proposal: Proposal, context: GuardrailContext) -> dict[int, list[RunSession]]:
    """The sessions of each week, with an empty list for each week of the detail window."""
    weeks: dict[int, list[RunSession]] = {number: [] for number in _WINDOW}
    for session in proposal.sessions:
        weeks.setdefault(week_of(context.starts_on, session.on), []).append(session)
    return weeks


def _detail_window(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures = [
        GuardrailFailure(
            Guardrail.DETAIL_WINDOW,
            f"Week {number} has no sessions."
            if number in _WINDOW
            else f"Week {number} has sessions: only weeks 1 to {DETAIL_WEEKS} have sessions.",
            number,
        )
        for number, sessions in sorted(_sessions_by_week(proposal, context).items())
        if (number in _WINDOW) != bool(sessions)
    ]
    failures.extend(
        GuardrailFailure(
            Guardrail.DETAIL_WINDOW,
            f"A lifting session in week {number}: only weeks 1 to {DETAIL_WEEKS} have sessions.",
            number,
        )
        for lift in proposal.lifts
        if (number := week_of(context.starts_on, lift.on)) not in _WINDOW
    )
    return failures


def _weekday(on: date) -> Weekday:
    return list(Weekday)[on.weekday()]


def _run_days(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    return [
        GuardrailFailure(
            Guardrail.RUN_DAYS,
            f"A run on {session.on.strftime('%A')} {session.on}, which is not a run day.",
            week_of(context.starts_on, session.on),
        )
        for session in proposal.sessions
        if _weekday(session.on) not in context.template.run_days
    ]


def _lifting_days(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    failures = [
        GuardrailFailure(
            Guardrail.LIFTING_DAYS,
            f"A lifting session on {lift.on.strftime('%A')} {lift.on}, which is not a lifting day.",
            week_of(context.starts_on, lift.on),
        )
        for lift in proposal.lifts
        if _weekday(lift.on) not in context.template.lifting_days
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
    day = context.template.long_run_day
    return [
        GuardrailFailure(
            Guardrail.LONG_RUN_DAY,
            f"Week {number} must have one long run, on {day.capitalize()}.",
            number,
        )
        for number, sessions in sorted(_sessions_by_week(proposal, context).items())
        if number in _WINDOW
        and [_weekday(s.on) for s in sessions if s.run_type == RunType.LONG] != [day]
    ]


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
        if (minutes := session_minutes(session, context.zones)) is not None
        and not within(
            minutes,
            limit := template.max_long_run_min
            if session.run_type == RunType.LONG
            else template.max_session_min,
        )
    ]
    event_week = week_count(context.starts_on, context.event.run_on)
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
        if not within(length := lift_minutes(lift), template.max_session_min)
    )
    return failures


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


def _volume_match(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    skeleton: dict[int, SkeletonWeek] = {week.number: week for week in proposal.weeks}
    failures: list[GuardrailFailure] = []
    for number, sessions in sorted(_sessions_by_week(proposal, context).items()):
        week = skeleton.get(number)
        if number not in _WINDOW or week is None or not sessions:
            continue
        if _off_by(sum(s.distance_m for s in sessions), week.volume_m, VOLUME_MATCH):
            failures.append(
                GuardrailFailure(
                    Guardrail.VOLUME_MATCH,
                    f"The sessions of week {number} must add up to its volume, "
                    f"±{_percent(VOLUME_MATCH)}.",
                    number,
                )
            )
        if any(
            _off_by(s.distance_m, week.long_run_m, LONG_RUN_MATCH)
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
    for number in _WINDOW:
        week = skeleton.get(number)
        if week is not None and _off_by(
            _lift_sets(proposal, context, number), week.lift_sets, VOLUME_MATCH
        ):
            failures.append(
                GuardrailFailure(
                    Guardrail.VOLUME_MATCH,
                    f"The sets of the lifting sessions of week {number} must add up to its "
                    f"lifting load, ±{_percent(VOLUME_MATCH)}.",
                    number,
                )
            )
    event_week = skeleton.get(week_count(context.starts_on, context.event.run_on))
    if event_week is not None and _off_by(
        event_week.long_run_m, context.event.distance_m, LONG_RUN_MATCH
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


GUARDRAILS: dict[Guardrail, Rule] = {
    Guardrail.WEEKLY_INCREASE: _weekly_increase,
    Guardrail.LONG_RUN_SHARE: _long_run_share,
    Guardrail.HARD_DAYS: _hard_days,
    Guardrail.HEAVY_LEGS: _heavy_legs,
    Guardrail.TAPER: _taper,
    Guardrail.DISRUPTIONS: _disruptions,
    Guardrail.EXERCISES: _exercises,
    Guardrail.LIFTING_LOAD: _lifting_load,
}
"""The guardrails of the specification."""

STRUCTURE_RULES: dict[Guardrail, Rule] = {
    Guardrail.SKELETON_WEEKS: _skeleton_weeks,
    Guardrail.DETAIL_WINDOW: _detail_window,
    Guardrail.RUN_DAYS: _run_days,
    Guardrail.LIFTING_DAYS: _lifting_days,
    Guardrail.LONG_RUN_DAY: _long_run_day,
    Guardrail.SESSION_LENGTH: _session_length,
    Guardrail.VOLUME_MATCH: _volume_match,
}
"""The rules on the shape of a plan: its weeks, its detail window and the weekly template.

`proposal_shape` is not here: the plan build sets it when Claude's answer does not fit the schema.
"""


def check(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    """The guardrails that the proposal breaks. An empty list means that it passes."""
    rules = [*GUARDRAILS.values(), *STRUCTURE_RULES.values()]
    return [failure for rule in rules for failure in rule(proposal, context)]
