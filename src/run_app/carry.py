"""A carried run: a long run or hard session that a disruption took, which the runner puts in
place of an easy run just after it. The easy run takes the content of the lost run and keeps its
id, and nothing else in the plan changes. It is pure."""

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import date, timedelta
from math import fsum

from run_app.adjustments import carry_row, goal_week, logged
from run_app.disruptions import disrupted_day, eased_until
from run_app.guardrail_limits import CARRY_WEEK_OVER, DISRUPTION_CARRY_DAYS
from run_app.guardrails import HARD_RUNS
from run_app.links import PARTIAL_SHARE
from run_app.models import (
    AdjustedSession,
    Adjustment,
    CarryPreview,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    Plan,
    Proposal,
    RunSession,
    RunType,
    SessionState,
)
from run_app.plan import week_of
from run_app.units import meters_per

KEY_RUNS = HARD_RUNS | {RunType.LONG}
"""The run types that a runner can carry: a long run and a hard session."""

RUN_NAMES = {
    RunType.LONG: "long run",
    RunType.THRESHOLD: "threshold run",
    RunType.INTERVAL: "interval run",
    RunType.REPETITION: "repetition run",
}

COVERED = "Your run on {day} covered it."
CARRIED_BEFORE = "You carried this run once already."
NOT_A_TARGET = (
    f"Pick a planned easy run from today on, 1 to {DISRUPTION_CARRY_DAYS} days after the "
    "disruption."
)
TARGET_SICK = "Sick days or the ramp after them rule this day."
TARGET_DISRUPTED = "Another disruption rules this day."
TARGET_GOAL = "This day is in a taper week or the event week."
TARGET_HELD = "A waiting proposal holds this run. Approve or reject it first."
HARD_BESIDE = (
    "A hard session is on {day}, the day {side} the carried long run. Move it, or take care."
)
TWO_LONG = "The week of {day} then has two long runs."
OVER_WEEK = "The week of {day} then has {after}, {share} more than its planned {planned}."


def day_name(on: date) -> str:
    return f"{on:%a} {on:%b} {on.day}"


def lost_runs(rule_rows: Sequence[Adjustment]) -> tuple[RunSession, ...]:
    """The long runs and hard sessions that the rule changes of a disruption skipped or made
    easy, as they were before the rules, by date."""
    runs = (
        c.before
        for row in rule_rows
        for c in row.changes
        if isinstance(c.before, RunSession) and c.before.run_type in KEY_RUNS
    )
    return tuple(sorted(runs, key=lambda s: s.on))


def last_carry_day(disruption: Disruption) -> date:
    """The last day that a run of the disruption can be carried to."""
    ends_on = disruption.ends_on or disruption.starts_on
    return ends_on + timedelta(days=DISRUPTION_CARRY_DAYS)


def run_problem(run: RunSession, plans: Sequence[Plan]) -> str | None:
    """Why the lost run cannot be carried at all: a run linked on its day, in one of `plans`,
    covers it, as a completed run would, or it is a carried run itself."""
    if run.carried_from is not None:
        return CARRIED_BEFORE
    done = (
        s.activity.distance_m or 0.0
        for plan in plans
        for s in plan.sessions
        if s.on == run.on and s.activity is not None
    )
    covered = any(m >= PARTIAL_SHARE * run.distance_m for m in done)
    return COVERED.format(day=day_name(run.on)) if covered else None


def easy_runs(plan: Plan, disruption: Disruption, today: date) -> tuple[RunSession, ...]:
    """The planned easy runs with no link just after the disruption, from today on, by date."""
    ends_on = disruption.ends_on or disruption.starts_on
    runs = (
        s
        for s in plan.sessions
        if s.run_type is RunType.EASY and s.state is SessionState.PLANNED and s.activity is None
        if ends_on < s.on <= last_carry_day(disruption) and s.on >= today
    )
    return tuple(sorted(runs, key=lambda s: s.on))


def day_problem(
    plan: Plan, target: RunSession, others: Sequence[Disruption], held: Collection[int]
) -> str | None:
    """Why no run can be carried to the easy run `target`: its day is in another disruption, a
    sick entry or the ramp after it, or in a taper week or the event week, or a waiting proposal
    holds it (`held`)."""
    eased = [replace(d, ends_on=eased_until(d)) for d in others]
    if disrupted_day(target.on, [d for d in eased if d.mode is DisruptionMode.SICK]):
        return TARGET_SICK
    if disrupted_day(target.on, eased):
        return TARGET_DISRUPTED
    if goal_week(plan, target.on):
        return TARGET_GOAL
    return TARGET_HELD if target.id in held else None


def carry_change(run: RunSession, target: RunSession) -> AdjustedSession:
    """The easy run `target` before, and with the content of the lost run after."""
    before = logged(target)
    after = replace(
        logged(run),
        on=before.on,
        id=before.id,
        state=before.state,
        carried_from=run.on,
    )
    return AdjustedSession(before, after)


def carry_reason(change: AdjustedSession) -> str:
    """For example: You carried the long run of Sun Dec 27 to Mon Dec 28, in place of the easy
    run there."""
    after = change.after
    if not isinstance(after, RunSession) or after.carried_from is None:
        return ""
    name = RUN_NAMES.get(after.run_type, "run")
    return (
        f"You carried the {name} of {day_name(after.carried_from)} to {day_name(after.on)}, in "
        "place of the easy run there."
    )


def carry_preview(
    plan: Plan, after: Proposal, change: AdjustedSession, unit: DistanceUnit
) -> CarryPreview:
    """The carry `change`, which makes the plan `after`, with what the runner should know about
    the calendar week in which the run is run. It counts each run on its own day, and none that
    is skipped or missed."""
    run = change.after
    if not isinstance(run, RunSession):
        raise TypeError
    monday = run.on - timedelta(days=run.on.weekday())
    number = week_of(plan.starts_on, run.on)
    left_out = {SessionState.SKIPPED, SessionState.MISSED}

    def week(sessions: Sequence[RunSession]) -> list[RunSession]:
        return [
            s
            for s in sessions
            if week_of(plan.starts_on, s.on) == number and s.state not in left_out
        ]

    before_m = fsum(s.distance_m for s in week(plan.sessions))
    runs = week(after.sessions)
    after_m = fsum(s.distance_m for s in runs)
    warnings: list[str] = []
    if run.run_type is RunType.LONG:
        warnings += [
            HARD_BESIDE.format(day=day_name(s.on), side="before" if s.on < run.on else "after")
            for s in sorted(after.sessions, key=lambda s: s.on)
            if s.run_type in HARD_RUNS and abs((s.on - run.on).days) == 1
            if s.state not in left_out
        ]
        if sum(s.run_type is RunType.LONG for s in runs) > 1:
            warnings.append(TWO_LONG.format(day=day_name(monday)))
    planned = next((w.volume_m for w in plan.weeks if w.number == number), 0.0)
    if planned > 0 and after_m > planned * (1 + CARRY_WEEK_OVER):

        def text(meters: float) -> str:
            return f"{meters / meters_per(unit):.1f} {unit}"

        share = f"{after_m / planned - 1:.0%}"
        warnings.append(
            OVER_WEEK.format(
                day=day_name(monday), after=text(after_m), share=share, planned=text(planned)
            )
        )
    return CarryPreview(change, tuple(warnings), monday, before_m, after_m)


def carried_run(plan: Plan, row: Adjustment) -> RunSession | None:
    """The carried run of the log row `row` in the plan, as it is now. A later change, a roll and
    a rebuild that keeps its week all keep the day that it comes from. None once its week is
    dropped or built again."""
    after = row.changes[0].after
    if not isinstance(after, RunSession):
        return None
    return next((s for s in plan.sessions if s.carried_from == after.carried_from), None)


def carry_end(run: RunSession, row: Adjustment) -> AdjustedSession | None:
    """The easy run back in the place of the carried run `run` of the log row. None when the run
    is not as the carry left it: done, linked, or changed since."""
    before, after = row.changes[0].before, row.changes[0].after
    now = logged(run)
    if before is None or after is None or now != replace(after, id=run.id):
        return None
    return AdjustedSession(now, replace(before, id=run.id))


def easy_runs_before(plan: Plan, rows: Sequence[Adjustment]) -> dict[int, RunSession]:
    """The easy run from before the carry, by the id of each carried run of the plan, from the log
    rows, newest first. The easy run stands on the day on which the carried run is now."""
    before = {
        after.carried_from: change.before
        for row in reversed(rows)
        if carry_row(row)
        for change in row.changes
        if isinstance(after := change.after, RunSession) and isinstance(change.before, RunSession)
    }
    return {
        s.id: replace(easy, id=s.id, on=s.on)
        for s in plan.sessions
        if s.id is not None and s.carried_from is not None
        if (easy := before.get(s.carried_from)) is not None
    }
